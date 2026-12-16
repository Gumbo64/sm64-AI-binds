//! Complement FastExit's predicted drop regions with the actual warp latch.
//! Generate at level scope so a carry can start beyond the local object radius.
//!
//! Ground and air steps reject a NULL floor (mario_step.c), so only a position
//! change outside them can arm op 18. An enlarged Bob-omb supplies it: held
//! 100 ahead with radius 117, it shoves Mario 49 a frame
//! (push_mario_out_of_object) onto a steep skirt whose floor is out of reach
//! on the next lookup. Three kinds chain: grow the Bob-omb, carry it to the
//! entry, then arm and touch the star.
use std::f32::consts::{FRAC_PI_2, PI};
use std::sync::Arc;

use obrrt_core::buttons::{A_BUTTON as A, B_BUTTON as B, Z_TRIG as Z};
use obrrt_core::layout::{ACT_FLAG_AIR, INTERACT_STAR_OR_KEY};
use obrrt_core::{DenseKeep, Eta, GaBudget, GamePad, Mem, Obj, ObjId, Objective, PadOverlay, PadPolicy, St};

use super::bombclip::{self, Wall, fetchable, is_bobomb};
use super::{chasegrow, pushcarry};
use crate::moves::{camera_stick, slide::ACT_HOLD_BUTT_SLIDE, stick_dir};
use crate::star::{spawning, star_of};

// Reachable in 45 frames at 40 u/f, including approaches from behind the star.
const APPROACH: f32 = 1800.;
const HORIZON: usize = 45;
/// Fetch, air throw, flight and regrab (bombclip's SETUP_FRAMES plus the walk).
const GROW_HORIZON: usize = 110;
/// Run to the Bob-omb's range, its chase into the box, and the punch.
const BAIT_HORIZON: usize = 75;
/// It lights about here from SSL's entry.
const BAIT_LIT: usize = 24;
const BAIT_STAND: usize = 30;
/// bombclip's fetch rule steers to Bob-ombs this near, on Mario's level.
const FETCH: f32 = 1200.;
const FETCH_DY: f32 = 150.;
/// Radius of a push: 117 enlarged, 65 plain (97 from Mario's centre, and held
/// 100 away, so a plain one never pushes). King Bob-omb is exactly 100.
const ENLARGED: f32 = 100.;
/// The shove a frame: 117 + 37 - 5 - 100.
pub(super) const PUSH: f32 = 49.;

/// Carrying a Bob-omb from SSL's entry up the pyramid's face.
const CLIMB_HORIZON: usize = 190;

/// From SSL's entry: the saddle between the two dunes, the valley floor, the
/// side and top of the pyramid's south ramp, the west edge of the trough in
/// its platform (pushcarry's throw), then the alcove up the face.
const PYRAMID_PATH: &[[f32; 3]] = &[
    [950., 130., 5450.],
    [560., 290., 5200.],
    [290., 100., 4580.],
    [-1300., 0., 2560.],
    [-1890., 0., 2080.],
    [-1970., 90., 1700.],
    [-2221., 256., 450.],
    [-1960., 1103., -590.],
];
/// Turns of that line by frame from the hold, (until, x, y, buttons): over the
/// first dune, down it, over the second and up the ramp, then the throw's hop,
/// the drift out of the trough and the climb (engine/src/tests/death_exit.rs
/// replays them from v135's entries).
const PYRAMID_LINES: [&[(u8, i8, i8, u16)]; 2] = [
    &[
        (29, -39, 0, 0), (37, 30, 0, A), (45, 90, 0, A), (56, -30, 0, A), (75, -40, 0, A), (88, -43, 0, 0),
        (101, -90, 0, 0), (104, 0, 90, 0), (112, 80, 90, 0), (115, 40, 90, 0), (124, -60, 90, 0),
        (190, 0, 0, 0),
    ],
    &[
        (29, -39, 0, 0), (37, 30, 0, A), (45, 90, 0, A), (56, -30, 0, A), (75, -40, 0, A), (88, -43, 0, 0),
        (101, -112, 0, 0), (104, 0, 90, 0), (110, 80, 90, 0), (115, 40, 90, 0), (124, -80, 90, 0),
        (190, 0, 0, 0),
    ],
];
/// Where the static collision has no floor within a step of walkable ground,
/// by zone and star index: SSL's pillar (inside the skirt's south face) for
/// the dropped star, the pyramid alcove's back wall for star 2. Then the way
/// there for a carry, when it isn't straight.
type NullEntry = ((u16, u8), u8, [f32; 3], &'static [[f32; 3]]);
const NULL_ENTRIES: &[NullEntry] = &[
    ((8, 1), 0, [-5880., 100., -2400.], &[]),
    ((8, 1), 1, [-2040., 1150., -650.], PYRAMID_PATH),
    ((9, 1), 5, [1958., 1484., 483.], &[]),
];

#[derive(Clone, Copy, Debug, PartialEq)]
enum Mode {
    Arm,
    /// Held slot, and whether bombclip's carry rule plays the line.
    Carry(u16, bool),
    Grow,
    /// The lit Bob-omb sets itself off and is caught enlarged (chasegrow).
    Bait,
}

struct DeathExit {
    mode: Mode,
    zone: (u16, u8),
    star: (i16, u8),
    id: ObjId,
    target: [f32; 3],
    /// The NULL floor to arm on, once the star itself is out.
    entry: Option<[f32; 3]>,
    /// The carry's way to `entry` (or the bird).
    path: Vec<[f32; 3]>,
    /// Plane through the goal facing the start, for bombclip's rules.
    wall: Wall,
}

fn playable(s: &St) -> bool {
    matches!(s.zone(), (4 | 7 | 8 | 9 | 36, 1))
        && s.alive()
        && s.lives >= 2
        && s.controllable()
        && (s.delayed_warp_op == 0 || s.death_warp_armed())
}

fn target(s: &St, o: &Obj) -> Option<(i16, u8)> {
    // Before the drop there is no star object. Only the Bob-omb modes may
    // aim at the bird, and only while it carries the unowned star.
    if s.delayed_warp_op == 0
        && s.zone() == (8, 1)
        && s.course == 8
        && o.bhv_name() == "bhvKlepto"
        && matches!(o.action, 0 | 1)
        && (o.beh_params >> 16) & 0xff == 1
        && !s.has_star(8, 0)
    {
        return Some((8, 0));
    }
    if o.interact_type != INTERACT_STAR_OR_KEY
        || o.intangible_timer != 0
        || spawning(o)
        || o.bhv_name() == "bhvSpawnedStarNoLevelExit"
    {
        return None;
    }
    star_of(s, o).filter(|&(c, i)| i < 6 && !s.has_star(c, i))
}

fn enlarged(s: &St) -> bool {
    s.holding && s.held_slot.is_some() && s.held_radius > ENLARGED
}

/// Zones whose Bob-ombs reach one of `NULL_ENTRIES`.
fn has_entry(s: &St) -> bool {
    NULL_ENTRIES.iter().any(|e| e.0 == s.zone())
}

/// A Bob-omb to set off: held plain, or free and near with hands empty.
fn growable(s: &St) -> bool {
    if !has_entry(s) || s.delayed_warp_op != 0 {
        return false;
    }
    if s.holding {
        return s.held_radius <= ENLARGED && s.held().is_some_and(is_bobomb);
    }
    s.objects()
        .iter()
        .any(|o| fetchable(o) && s.hdist(o.pos) < FETCH && (o.pos[1] - s.pos[1]).abs() < FETCH_DY)
}

/// A Bob-omb to bait into a box beside it: hands empty, both in reach.
fn baitable(s: &St) -> bool {
    has_entry(s)
        && s.delayed_warp_op == 0
        && !s.holding
        && chasegrow::pair(s).is_some_and(|(o, _)| s.hdist(o.pos) < FETCH && (o.pos[1] - s.pos[1]).abs() < FETCH_DY)
}

pub(super) fn generate_level(s: &St, out: &mut Vec<Arc<dyn Objective>>) {
    if !playable(s) {
        return;
    }
    for o in s.objects() {
        let Some(star) = target(s, o) else { continue };
        let live = o.interact_type == INTERACT_STAR_OR_KEY;
        let null = NULL_ENTRIES.iter().find(|e| live && e.0 == s.zone() && e.1 == star.1);
        let entry = null.map(|e| e.2);
        let path = null.map_or(&[][..], |e| e.3);
        let goal = entry.unwrap_or(o.pos);
        let (dx, dz) = (s.pos[0] - goal[0], s.pos[2] - goal[2]);
        let d = dx.hypot(dz).max(1.);
        let wall = Wall { p: goal, n: [dx / d, dz / d] };
        let mut emit = |mode| {
            out.push(Arc::new(DeathExit {
                mode,
                zone: s.zone(),
                star,
                id: o.id,
                target: o.pos,
                entry,
                path: if path.is_empty() { vec![goal] } else { path.to_vec() },
                wall,
            }))
        };
        // Also resume a retained armed cell for the final touch.
        if live && s.hdist(o.pos) <= APPROACH {
            emit(Mode::Arm);
        }
        if s.delayed_warp_op == 0
            && enlarged(s)
            && let Some(slot) = s.held_slot
        {
            emit(Mode::Carry(slot, true));
            emit(Mode::Carry(slot, false));
        }
        // Elsewhere only a star with an entry: BoB has five others out.
        let worth = s.zone() == (8, 1) || entry.is_some();
        if worth && growable(s) {
            emit(Mode::Grow);
        }
        if worth && baitable(s) {
            emit(Mode::Bait);
        }
    }
}

impl DeathExit {
    fn horizon(&self) -> usize {
        match self.mode {
            Mode::Grow => GROW_HORIZON,
            Mode::Bait => BAIT_HORIZON,
            Mode::Carry(_, true) if self.path.len() > 1 => CLIMB_HORIZON,
            _ => HORIZON,
        }
    }
    /// Lines for the rules: bombclip's and pushcarry's read the stick's x as a
    /// turn off their own line.
    fn dials(&self) -> Vec<Vec<GamePad>> {
        let turn = |x| vec![GamePad::new(0, x, 0); self.horizon()];
        match self.mode {
            Mode::Arm | Mode::Carry(_, false) => Vec::new(),
            Mode::Carry(..) if self.path.len() > 1 => {
                let mut lines = [0, -60, 60].map(turn).to_vec();
                lines.extend(PYRAMID_LINES.map(|line| {
                    let at = |i| line.iter().find(|l| i < l.0 as usize).unwrap();
                    (0..CLIMB_HORIZON).map(at).map(|&(_, x, y, b)| GamePad::new(b, x, y)).collect()
                }));
                lines
            }
            Mode::Grow | Mode::Carry(..) => [0, -60, 60, -90, 90].map(turn).to_vec(),
            // The rule's dials before and after the light, then as the chase
            // nears the box (live sweeps from v135's entry picked them; where
            // he stands sets where the pickup's shoves leave him), and a
            // neutral line.
            Mode::Bait => [
                ((32, 60), (-12, -45), (-36, -45)),
                ((16, 40), (0, -60), (0, -60)),
                ((20, 60), (30, -120), (30, -120)),
                ((30, 60), (15, -90), (15, -90)),
                ((0, 0), (0, 0), (0, 0)),
            ]
            .map(|(run, hop, stand)| {
                (0..BAIT_HORIZON)
                    .map(|i| if i < BAIT_LIT { run } else if i < BAIT_STAND { hop } else { stand })
                    .map(|(x, y)| GamePad::new(0, x, y))
                    .collect()
            })
            .to_vec(),
        }
    }
    /// The entry until the warp is live, then the star.
    fn goal(&self, s: &St) -> [f32; 3] {
        self.entry.filter(|_| !s.death_warp_armed()).unwrap_or(self.target)
    }
    /// Frames from `s` through the entry to the star at the push's pace.
    fn travel(&self, s: &St) -> f64 {
        if matches!(self.mode, Mode::Carry(..)) && self.entry.is_some() {
            return (pushcarry::left(&self.path, s) / PUSH) as f64;
        }
        let goal = self.goal(s);
        let [x, y, z] = [0, 1, 2].map(|i| goal[i] - self.target[i]);
        ((s.dist(goal) + (x * x + y * y + z * z).sqrt()) / PUSH) as f64
    }
}

impl Objective for DeathExit {
    fn kind(&self) -> &'static str {
        match self.mode {
            Mode::Arm => "Tech::ArmDeathWarp",
            Mode::Carry(..) => "Tech::HeldCarryStar",
            Mode::Grow | Mode::Bait => "Tech::GrowHeldBobomb",
        }
    }
    fn allows_spatial_snap(&self) -> bool {
        false
    }
    fn key(&self) -> String {
        format!(
            "{} {:?} {:?} {} {:?}",
            self.kind(),
            self.zone,
            self.star,
            self.id,
            self.mode
        )
    }
    fn target_star(&self) -> Option<(i16, u8)> {
        Some(self.star)
    }
    fn obj_weight(&self, s: &St) -> f64 {
        // Without the push an unarmed start has no way onto a NULL floor.
        match self.mode {
            _ if s.death_warp_armed() || enlarged(s) => 48.,
            Mode::Grow => 24.,
            Mode::Bait => 48.,
            _ => 4.,
        }
    }
    fn exists_in(&self, s: &St) -> bool {
        s.zone() == self.zone && s.find(self.id).and_then(|o| target(s, o)) == Some(self.star)
    }
    fn base_criteria(&self, s: &St) -> bool {
        playable(s)
            && self.exists_in(s)
            && match self.mode {
                Mode::Arm => s.hdist(self.target) <= APPROACH,
                Mode::Carry(slot, _) => {
                    s.delayed_warp_op == 0 && enlarged(s) && s.held_slot == Some(slot)
                }
                Mode::Grow => growable(s),
                Mode::Bait => baitable(s),
            }
    }
    /// The Bob-omb rules and the bird milestone read the list on every frame.
    fn needs_objects(&self) -> bool {
        true
    }
    fn ga_budget(&self) -> Option<GaBudget> {
        Some(GaBudget {
            population: 12,
            generations: 3,
            horizon: self.horizon(),
        })
    }
    fn success_value(&self) -> f64 {
        50.
    }
    fn dense_keep(&self) -> DenseKeep {
        DenseKeep::Every { n: 6, air: true }
    }
    fn steer_target(&self, s: &St) -> Option<[f32; 3]> {
        match self.mode {
            Mode::Grow => bombclip::steer_target(&self.wall, s),
            Mode::Bait => chasegrow::pair(s).map(|(o, _)| o.pos),
            _ => Some(self.goal(s)),
        }
    }

    fn eta(&self, s: &St, start: &St, mem: &mut Mem) -> Eta {
        if !s.alive() || s.zone() != self.zone || s.lives < 2 {
            return Eta::Lost;
        }
        if s.has_star(self.star.0, self.star.1) {
            return if s.death_warp_armed() {
                Eta::Done
            } else {
                Eta::Lost
            };
        }
        if s.stars != start.stars || !s.controllable() {
            return Eta::Lost;
        }
        let distance = s.dist(self.target) as f64;
        if matches!(self.mode, Mode::Grow | Mode::Bait) {
            return if enlarged(s) {
                Eta::Done
            } else if s.delayed_warp_op != 0 {
                Eta::Lost
            } else if self.mode == Mode::Bait {
                // The grow line's carry, so the two compare.
                chasegrow::eta(s, |p| 11. + ((p[0] - self.wall.p[0]).hypot(p[2] - self.wall.p[2]) / PUSH) as f64)
            } else {
                bombclip::eta(&self.wall, self.zone, s, mem)
            };
        }
        if s.death_warp_armed() {
            // Keep a live warp strictly ahead of every unarmed setup.
            return Eta::Frames(1. + (distance / 48.).min(47.));
        }
        if s.delayed_warp_op != 0 {
            return Eta::Lost;
        }
        // Carried to the bird: its star coming out is the milestone.
        if self.entry.is_none()
            && s.zone() == (8, 1)
            && self.star == (8, 0)
            && s.objects().iter().any(|o| {
                o.interact_type == INTERACT_STAR_OR_KEY && star_of(s, o) == Some(self.star)
            })
            && !start.objects().iter().any(|o| {
                o.interact_type == INTERACT_STAR_OR_KEY && star_of(start, o) == Some(self.star)
            })
        {
            return if enlarged(s) { Eta::Done } else { Eta::Lost };
        }
        let mut setup = 0.;
        match self.mode {
            Mode::Arm => {
                // Reward the reversal and wall contact before the floor disappears.
                if s.forward_vel >= 0. {
                    setup += 6.;
                }
                if s.wall_normal.is_none() && s.floor_type != -1 {
                    setup += 5.;
                }
            }
            Mode::Grow | Mode::Bait => {}
            Mode::Carry(slot, _) => {
                if s.holding && s.held_slot == Some(slot) {
                    mem.flags = 0;
                    if s.held_radius <= ENLARGED {
                        setup += 10.;
                    }
                    if s.action == ACT_HOLD_BUTT_SLIDE && s.forward_vel.abs() < 32. {
                        setup += 8.;
                    }
                } else {
                    // A short release can produce a push or a re-grab. A sustained
                    // drop or a different object must not score as carry progress.
                    if s.holding || mem.flags >= 8 {
                        return Eta::Lost;
                    }
                    mem.flags += 1;
                    setup += 24. + mem.flags as f64;
                }
            }
        }
        Eta::Frames(49. + self.travel(s) + setup)
    }

    fn gen0_seeds(&self, s: &St) -> Vec<Vec<GamePad>> {
        if matches!(self.mode, Mode::Grow | Mode::Bait | Mode::Carry(_, true)) {
            return Vec::new(); // gen0_policies
        }
        let goal = self.goal(s);
        let [x, _, z] = goal;
        let toward = (x - s.pos[0]).atan2(z - s.pos[2]);
        let reverse = s.yaw as f32 * PI / 32768. + PI;
        let push = s.wall_normal.map_or(toward, |n| (-n[0]).atan2(-n[2]));
        let lines = match self.mode {
            Mode::Arm => [
                (reverse, 0),
                (reverse, Z),
                (toward + FRAC_PI_2, B),
                (toward - FRAC_PI_2, A),
                (push, Z | B),
            ],
            // An enlarged Bob-omb pushes opposite Mario's facing. Compare
            // backward slides and hops against ordinary forward steering.
            _ => [
                (toward + PI, 0),
                (toward + PI, A),
                (toward + PI - 0.35, A),
                (toward + PI + 0.35, A),
                (toward, A),
            ],
        };
        lines
            .into_iter()
            .map(|(yaw, button)| {
                let (x, y) = stick_dir(s, yaw);
                let (tx, ty) = camera_stick(s, goal);
                (0..HORIZON)
                    .map(|i| {
                        if self.mode == Mode::Arm && i >= 8 {
                            GamePad::new(0, tx, ty)
                        } else {
                            GamePad::new(if i % 12 < 4 { button } else { 0 }, x, y)
                        }
                    })
                    .collect()
            })
            .collect()
    }

    /// The rules read their genome as dials, and a seed's pads are played raw,
    /// so their lines go through the rule here.
    fn gen0_policies(&self, _s: &St) -> Vec<(usize, PadPolicy)> {
        let Some(overlay) = self.pad_overlay() else { return Vec::new() };
        self.dials()
            .into_iter()
            .map(|line| {
                let overlay = overlay.clone();
                let policy = move |states: &[St], pads: &[GamePad]| {
                    let dial = line.get(pads.len()).or(line.last()).copied().unwrap_or_default();
                    overlay.pad(states, pads, dial)
                };
                (self.horizon(), PadPolicy::new(policy))
            })
            .collect()
    }

    fn pad_overlay(&self) -> Option<PadOverlay> {
        let mode = self.mode;
        let target = self.target;
        let entry = self.entry;
        let wall = self.wall;
        let path = self.path.clone();
        Some(PadOverlay::keyed(move |traj, played, g| {
            let Some(s) = traj.last() else {
                return (g, false);
            };
            if !s.controllable() {
                return (g, false);
            }
            if s.death_warp_armed() {
                let (x, y) = camera_stick(s, target);
                let jump = target[1] > s.pos[1] + 150. && s.prev_button & A == 0;
                return (GamePad::new(if jump { A } else { 0 }, x, y), true);
            }
            if mode == Mode::Grow {
                // The regrab ends the rule: no carry or release from here.
                return if enlarged(s) { (g, false) } else { bombclip::rule(&wall, traj, played, g) };
            }
            if mode == Mode::Bait {
                return if enlarged(s) { (g, false) } else { chasegrow::rule(s, played, g) };
            }
            // Near the goal its rule would stand and throw; the genome plays that.
            if matches!(mode, Mode::Carry(_, true)) && enlarged(s) && (path.len() > 1 || wall.depth(s.pos) < -250.) {
                return pushcarry::rule(&path, s, played, g);
            }
            let target = entry.unwrap_or(target);
            if mode == Mode::Arm {
                return (g, s.wall_normal.is_some() || s.forward_vel < 0.);
            }
            let air = s.action & ACT_FLAG_AIR != 0;
            let hop = !air
                && s.forward_vel.abs() < 32.
                && (s.action == ACT_HOLD_BUTT_SLIDE
                    || s.floor_normal[1] < 0.9
                    || (s.hdist(target) < 600. && target[1] > s.pos[1] + 150.));
            let mut buttons = g.button & A;
            if !s.holding {
                if s.prev_button & B == 0 {
                    buttons |= B;
                }
            } else if hop {
                buttons = if s.prev_button & A == 0 { A } else { 0 };
            } else if air && s.vel[1] < 0. {
                buttons = 0; // release A for the next landing
            } else if g.button & (A | B) == (A | B) && s.prev_button & B == 0 {
                buttons |= B; // explicit release proposal, never a stray B
            }
            (
                GamePad::new(buttons, g.stick_x, g.stick_y),
                hop || !s.holding,
            )
        }))
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::extra::testkit::{obj, st};
    use obrrt_core::{WARP_OP_DEATH, WARP_OP_DEATH_FALL, start_eta};

    fn fixture(distance: f32) -> St {
        let mut star = obj("bhvStar", 1, [0., 100., distance], 0, 0);
        star.interact_type = INTERACT_STAR_OR_KEY;
        star.beh_params = 2 << 24;
        let mut s = st(8, [0.; 3], vec![star, obj("bhvBobomb", 2, [0.; 3], 3, 0)]);
        s.course = 8;
        s
    }
    fn offered(s: &St) -> Vec<Arc<dyn Objective>> {
        let mut out = Vec::new();
        generate_level(s, &mut out);
        for o in &out {
            assert!(o.needs_objects(), "a GA state without objects is Lost");
            assert!(o.base_criteria(s) && start_eta(o.as_ref(), s).is_finite());
            assert_eq!(o.target_star(), Some((8, 2)));
            let cap = if o.kind() == "Tech::GrowHeldBobomb" { GROW_HORIZON } else { 45 };
            assert!(o.ga_budget().unwrap().horizon <= cap);
            assert!(o.gen0_seeds(s).iter().all(|line| line.len() <= cap));
        }
        out
    }
    #[test]
    fn only_carry_tracks_the_bird_before_the_drop() {
        let mut bird = obj("bhvKlepto", 2, [100.; 3], 1, 0);
        bird.beh_params = 1 << 16;
        let mut s = st(8, [0.; 3], vec![bird]);
        s.course = 8;
        let mut out = Vec::new();
        generate_level(&s, &mut out);
        assert!(out.is_empty());
        s.holding = true;
        s.held_slot = Some(3);
        generate_level(&s, &mut out);
        assert!(out.is_empty(), "a plain object has no push");
        s.held_radius = 117.;
        generate_level(&s, &mut out);
        assert_eq!(out.len(), 2);
        assert_eq!(out[0].kind(), "Tech::HeldCarryStar");
        assert_eq!(out[0].target_star(), Some((8, 0)));
        assert!(out[0].base_criteria(&s));
        Arc::make_mut(s.objects.as_mut().unwrap())[0].action = 6;
        assert!(!out[0].base_criteria(&s));
    }
    #[test]
    fn gates_zone_life_range_and_collectability() {
        let s = fixture(APPROACH);
        let arm = offered(&s).pop().unwrap();
        assert_eq!(arm.kind(), "Tech::ArmDeathWarp");
        for i in 0..11 {
            let mut t = s.clone();
            let star = &mut Arc::make_mut(t.objects.as_mut().unwrap())[0];
            match i {
                0 => t.health = 0xff,
                1 => t.lives = 1,
                2 => t.level = 6,
                3 => t.area = 2,
                4 => t.course_stars[7] = 4,
                5 => t.delayed_warp_op = 17,
                6 => star.intangible_timer = -1,
                7 => star.beh_params = 6 << 24,
                8 => star.interact_type = 0,
                9 => t.pos[2] = -1.,
                _ => star.bhv = obrrt_core::bhv_addr("bhvSpawnedStar").unwrap(),
            }
            assert!(offered(&t).is_empty() && !arm.base_criteria(&t), "gate {i}");
        }
    }
    #[test]
    fn reversal_then_live_warp_then_exact_grab() {
        let s = fixture(1000.);
        let arm = offered(&s).pop().unwrap();
        let eta = |t: &St| arm.eta(t, &s, &mut Mem::default());
        let mut t = s.clone();
        t.forward_vel = -12.;
        assert!(eta(&t).frames() < eta(&s).frames());
        let reversal = eta(&t).frames();
        for op in [WARP_OP_DEATH, WARP_OP_DEATH_FALL] {
            let mut t = t.clone();
            t.delayed_warp_op = op;
            assert_eq!(offered(&t).len(), 1);
            assert!(eta(&t).frames() < reversal);
            let far = eta(&t).frames();
            t.pos[2] = 900.;
            assert!(eta(&t).frames() < far);
            t.action = 0x1904;
            t.stars += 1;
            t.course_stars[7] = 1;
            assert_eq!(eta(&t), Eta::Lost);
            t.course_stars[7] = 4;
            assert_eq!(eta(&t), Eta::Done);
            t.health = 0xff;
            assert_eq!(eta(&t), Eta::Lost);
            t.health = 0x100;
            t.delayed_warp_op = 0;
            assert_eq!(eta(&t), Eta::Lost);
        }
    }
    #[test]
    fn distant_carry_hops_and_only_briefly_tolerates_a_drop() {
        let mut s = fixture(8300.);
        assert!(offered(&s).is_empty());
        s.holding = true;
        s.held_slot = Some(2);
        s.held_radius = 117.;
        let carry = offered(&s).pop().unwrap();
        assert_eq!(carry.kind(), "Tech::HeldCarryStar");
        let mut mem = Mem::default();
        let mut eta = |t: &St| carry.eta(t, &s, &mut mem);
        let mut t = s.clone();
        t.pos[2] = 1500.;
        assert!(eta(&t).frames() < eta(&s).frames());
        let enlarged = eta(&t).frames();
        t.held_radius = 65.;
        assert!(eta(&t).frames() > enlarged);
        t.held_radius = 117.;
        let overlay = carry.pad_overlay().unwrap();
        let pad = |t: &St, b| {
            overlay
                .pad(std::slice::from_ref(t), &[], GamePad::new(b, 30, 40))
                .button
        };
        assert_eq!(pad(&t, B | Z), 0);
        assert_eq!(pad(&t, A | B), A | B);
        t.action = ACT_HOLD_BUTT_SLIDE;
        assert_eq!(pad(&t, B | Z), A);
        t.prev_button = A;
        assert_eq!(pad(&t, A), 0);
        t.holding = false;
        t.held_slot = None;
        assert_eq!(pad(&t, A), A | B);
        assert!(!carry.base_criteria(&t));
        for _ in 0..8 {
            assert!(eta(&t).frames().is_finite());
        }
        assert_eq!(eta(&s).frames(), start_eta(carry.as_ref(), &s));
        for _ in 0..8 {
            assert!(eta(&t).frames().is_finite());
        }
        assert_eq!(eta(&t), Eta::Lost);
    }

    #[test]
    fn grows_a_fetchable_bobomb_and_stops_at_the_regrab() {
        let mut s = fixture(5000.);
        let bomb = |s: &mut St, action| Arc::make_mut(s.objects.as_mut().unwrap())[1].action = action;
        assert!(offered(&s).is_empty(), "already exploding");
        bomb(&mut s, 2);
        let grow = offered(&s).pop().unwrap();
        assert_eq!(grow.kind(), "Tech::GrowHeldBobomb");
        assert_eq!(grow.ga_budget().unwrap().horizon, GROW_HORIZON);
        for i in 0..4 {
            let mut t = s.clone();
            match i {
                0 => t.level = 36,
                1 => t.pos[0] = FETCH,
                2 => t.pos[1] = FETCH_DY,
                _ => t.delayed_warp_op = WARP_OP_DEATH,
            }
            assert!(!grow.base_criteria(&t), "gate {i}");
        }
        let eta = |t: &St| grow.eta(t, &s, &mut Mem::default());
        let mut t = s.clone();
        t.holding = true;
        t.held_slot = Some(2);
        t.held_radius = 65.;
        assert!(grow.base_criteria(&t) && eta(&t).frames() < eta(&s).frames());
        bomb(&mut t, 3);
        t.held_radius = 117.;
        assert_eq!(eta(&t), Eta::Done);
        // The carry rule would hold-jump from here; the grow line is over.
        let g = GamePad::new(0, 30, 40);
        assert_eq!(grow.pad_overlay().unwrap().pad(std::slice::from_ref(&t), &[], g), g);
    }
    #[test]
    fn a_known_null_floor_is_the_goal_until_the_warp_is_live() {
        let mut s = fixture(0.);
        s.pos = [-5880., 100., -1400.];
        let star = &mut Arc::make_mut(s.objects.as_mut().unwrap())[0];
        (star.beh_params, star.pos) = (0, [-5738., 300., -910.]);
        s.holding = true;
        s.held_slot = Some(2);
        s.held_radius = 117.;
        let mut out = Vec::new();
        generate_level(&s, &mut out);
        assert_eq!(out.len(), 3);
        for o in &out {
            let eta = |t: &St| o.eta(t, &s, &mut Mem::default()).frames();
            assert_eq!(o.steer_target(&s), Some(NULL_ENTRIES[0].2));
            let mut at_star = s.clone();
            at_star.pos = [-5738., 300., -910.];
            let mut at_entry = s.clone();
            at_entry.pos = [-5880., 100., -2300.];
            assert!(eta(&at_entry) < eta(&s) && eta(&s) < eta(&at_star));
            let unarmed = eta(&at_entry);
            at_entry.delayed_warp_op = WARP_OP_DEATH;
            assert!(eta(&at_entry) < unarmed);
            assert_eq!(o.steer_target(&at_entry), Some(at_star.pos));
        }
    }
    #[test]
    fn bob_grows_a_bobomb_only_for_the_gate_star() {
        let mut s = fixture(300.);
        (s.level, s.course) = (9, 1);
        let objects = Arc::make_mut(s.objects.as_mut().unwrap());
        (objects[0].beh_params, objects[1].action) = (5 << 24, 2);
        let grown = |s: &St| {
            let mut out = Vec::new();
            generate_level(s, &mut out);
            out.into_iter().filter(|o| o.kind() == "Tech::GrowHeldBobomb").collect::<Vec<_>>()
        };
        let grow = grown(&s);
        assert_eq!(grow.len(), 1);
        assert_eq!(grow[0].target_star(), Some((1, 5)));
        assert!(grow[0].base_criteria(&s));
        Arc::make_mut(s.objects.as_mut().unwrap())[0].beh_params = 2 << 24;
        assert!(grown(&s).is_empty(), "no entry for that star");
        // Enlarged, the carry heads for the gate's far side.
        Arc::make_mut(s.objects.as_mut().unwrap())[0].beh_params = 5 << 24;
        (s.holding, s.held_slot, s.held_radius) = (true, Some(2), 117.);
        let mut out = Vec::new();
        generate_level(&s, &mut out);
        let carry = out.iter().find(|o| o.kind() == "Tech::HeldCarryStar").unwrap();
        assert_eq!(carry.steer_target(&s), Some([1958., 1484., 483.]));
    }
    #[test]
    fn the_pyramid_carry_gets_the_whole_climb() {
        let mut s = fixture(0.);
        s.pos = [1360., 0., 6530.];
        Arc::make_mut(s.objects.as_mut().unwrap())[0].beh_params = 1 << 24;
        s.holding = true;
        s.held_slot = Some(2);
        s.held_radius = 117.;
        let mut out = Vec::new();
        generate_level(&s, &mut out);
        let [line, hops] = &out[..] else { panic!("{}", out.len()) };
        // The engine plays seeds raw, so dials may only go out as policies.
        assert!(line.gen0_seeds(&s).is_empty() && hops.gen0_policies(&s).is_empty());
        let lines = line.gen0_policies(&s);
        assert!((3..=line.ga_budget().unwrap().population).contains(&lines.len()));
        assert!(lines.iter().all(|l| l.0 == CLIMB_HORIZON) && line.ga_budget().unwrap().horizon == CLIMB_HORIZON);
        assert_eq!(hops.ga_budget().unwrap().horizon, HORIZON);
        for l in PYRAMID_LINES {
            assert!(l.is_sorted_by_key(|l| l.0) && l.last().unwrap().0 as usize == CLIMB_HORIZON);
        }
        let mut up = s.clone();
        up.pos = [-1970., 600., 160.];
        let eta = |t: &St| line.eta(t, &s, &mut Mem::default()).frames();
        assert!(eta(&up) < eta(&s));
    }
    #[test]
    fn the_bird_carry_ends_when_its_star_comes_out() {
        let mut bird = obj("bhvKlepto", 1, [0., 800., 900.], 1, 0);
        bird.beh_params = 1 << 16;
        let mut s = fixture(900.);
        s.holding = true;
        s.held_slot = Some(2);
        s.held_radius = 117.;
        Arc::make_mut(s.objects.as_mut().unwrap())[0] = bird;
        let mut out = Vec::new();
        generate_level(&s, &mut out);
        assert!(!out.is_empty() && out.iter().all(|o| o.kind() == "Tech::HeldCarryStar"));
        let mut t = s.clone();
        let mut star = obj("bhvStar", 5, [-5550., 300., -930.], 3, 0);
        star.interact_type = INTERACT_STAR_OR_KEY;
        Arc::make_mut(t.objects.as_mut().unwrap()).push(star);
        assert_eq!(out[0].eta(&t, &s, &mut Mem::default()), Eta::Done);
        t.held_radius = 0.;
        assert_eq!(out[0].eta(&t, &s, &mut Mem::default()), Eta::Lost);
    }
}
