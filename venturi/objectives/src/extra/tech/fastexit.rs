//! `Tech::FastExit` (technique `fastexit`, on with `OBRRT_FASTEXIT=1`):
//! grab a star while a death warp is already pending, so the course is left
//! by the death exit instead of the star dance, the star-exit warp, the
//! kick-out and the save menu (catalogue G13, "death-fade star grab").
//!
//! The mechanics (sm64-port src/game):
//! - A normal grab: `interact_star_or_key` (interaction.c) saves the star at
//!   once (`save_file_collect_star_or_key`) and starts ACT_STAR_DANCE_EXIT
//!   (ACT_FALL_AFTER_STAR_GRAB in the air, then the dance on landing). The
//!   dance calls `level_trigger_warp(WARP_OP_STAR_EXIT)` on its 80th frame
//!   (general_star_dance_handler, mario_actions_cutscene.c), the warp fires
//!   32 frames later (level_update.c), Mario is kicked out of the painting
//!   (ACT_EXIT_AIRBORNE, then ACT_EXIT_LAND_SAVE_DIALOG) and the save menu
//!   must be answered.
//! - `level_trigger_warp` does nothing while another warp is pending
//!   (`sDelayedWarpOp != WARP_OP_NONE`). So a star touched with a death warp
//!   queued is saved, the dance starts, its STAR_EXIT is ignored, and the
//!   death warp fires on its own timer: the castle arrival is the death
//!   exit (ACT_DEATH_EXIT / ACT_FALLING_DEATH_EXIT, one life lost, no save
//!   menu; act_death_exit decrements the lives).
//! - Death warps that leave Mario in control while they count down:
//!   - over a SURFACE_DEATH_PLANE floor, below its height + 2048
//!     (`check_death_barrier`, from `mario_handle_special_floors`, which
//!     skips cutscene actions): WARP_OP_WARP_FLOOR, 20 frames;
//!   - no floor under him (out of bounds; `update_mario_geometry_inputs`,
//!     mario.c, every action): WARP_OP_DEATH, 48 frames.
//!   Both are queued in `execute_mario_action` before the frame's
//!   interactions, from the position the previous frame ended at, so a
//!   state that ends a frame doomed (and not in a cutscene action) has the
//!   warp queued by the next frame's star touch. With 0 lives either warp
//!   is a game over, so the trick needs a spare life.
//! - "Star dance in the sky" (a star grabbed above a pit) is not a fast
//!   exit: ACT_FALL_AFTER_STAR_GRAB is a cutscene action, so the death plane
//!   never triggers during the fall; Mario lands on it and dances, then the
//!   normal star exit runs, after the extra fall.
//!
//! Where it applies: a star within a few hundred units (20 frames of free
//! fall and air steering) of a point below a death plane's line, or a star
//! reachable right after an out-of-bounds frame (BoB's star 6 through the
//! gate, `gateclip`, which with Star::Collect already gets it in the window
//! from the doomed nodes). `run/examples/fastexit_lab.rs scan` lists, per
//! level, the death planes near each star; [`SPOTS`] are the rough drop
//! regions found that way (rough-location rule: a region to drop from, the
//! GA finds the run-up and the fall). Anywhere else the objective is also
//! offered from a state that is already over a death plane near a star.
//!
//! Progress requires the trick: a trajectory scores in tiers, doomed (then
//! closeness to the star within the warp's frames) above over a death plane
//! (then height over its line and distance to the star) above neither (then,
//! at a known spot, distance to the drop region only). Success is the star
//! with a doomed state before the grab; a plain grab is no success.

use std::sync::Arc;

use obrrt_core::layout::{ACT_GROUP_CUTSCENE, ACT_GROUP_MASK};
use obrrt_core::{Eta, Mem, Obj, ObjId, Objective, St, dist, frames_for};

use crate::star::{rest_pos, spawned_star, star_blocked, star_of};

/// `SURFACE_DEATH_PLANE` (`surface_terrains.h:10`) and `SURFACE_VERTICAL_WIND`
/// (`surface_terrains.h:45`): both invoke `check_death_barrier(m)` in
/// `interaction.c:1896-1899`.
const SURFACE_DEATH_PLANE: i16 = 0x0A;
const SURFACE_VERTICAL_WIND: i16 = 0x38;

fn is_death_plane(floor_type: i16) -> bool {
    matches!(floor_type, SURFACE_DEATH_PLANE | SURFACE_VERTICAL_WIND)
}
/// `check_death_barrier`: the warp is queued below the plane's height + this.
const LINE: f32 = 2048.0;
/// Frames between the queue and the warp (level_update.c, level_trigger_warp).
const PLANE_FRAMES: usize = 20;
const OOB_FRAMES: usize = 48;
/// Ordinary approach radius. An armed warp or a fast PU return can reach
/// stars beyond both this radius and the registry's nearby-object window.
const RADIUS: f32 = 2500.0;
const WARP_OP_WARP_FLOOR: i16 = 19;

/// HMC and TTM have known plane drops even when the current floor in a PU
/// is ordinary. Other courses can qualify via a live plane or armed warp.
pub(super) fn long_range(s: &St) -> bool {
    s.delayed_warp_op == WARP_OP_WARP_FLOOR
        || (s.forward_vel.abs() >= 50_000.0
            && (matches!(s.level, 7 | 36) || is_death_plane(s.floor_type)))
}

/// Within this of a spot's drop point, steer at the star.
const DROP_REACH: f32 = 250.0;
/// From a spot's drop region: the run-up and jump over the edge and the fall
/// to the death line (the TTM TAS: ~30 frames from the pit's edge).
const DROP_FRAMES: f64 = 30.0;
/// Neither doomed, over a plane nor at a spot: finding a death plane near the
/// star again is a long shot (v1 scored these states below every other);
/// a few seconds' worth.
const OFF_PLANE_FRAMES: f64 = 120.0;
/// `mem.flags`: a doomed state was seen (strictly before the current one);
/// `mem.f[0]` the frames left of its warp.
const DOOMED: u32 = 1;

/// Controlled by `OBRRT_TECH` / Atlas `tech_explore` (`fastexit`).
pub fn on() -> bool {
    crate::extra::tech::enabled("fastexit")
}

/// A rough drop region for one star: from about `drop`, fall past the death
/// line and reach the star within the 20 frames.
struct Spot {
    level: u16,
    area: u8,
    /// Course star index (behaviour param byte 0).
    index: u8,
    drop: [f32; 3],
}

/// Known 120-star `7310M` death-exit spots:
/// - BoB S6 (`LEVEL_BOB=9`, index 5): OOB clip at the Chain Chomp gate (`[1550, 1150, 500]`).
/// - HMC S3-S6 (`LEVEL_HMC=7`, indices 2..=5): death-plane exits around HMC stars 3-6.
/// - TTM S2 (`LEVEL_TTM=36`, index 1): pit death-plane / vertical wind by the pool
///   (`[2545, -4000, 890]`, TAS f87270-87319).
const SPOTS: &[Spot] = &[
    Spot { level: 9, area: 1, index: 5, drop: [1550.0, 1150.0, 500.0] },
    Spot { level: 7, area: 1, index: 2, drop: [6200.0, -4400.0, 2300.0] },
    Spot { level: 7, area: 1, index: 3, drop: [-2100.0, 2100.0, -7550.0] },
    Spot { level: 7, area: 1, index: 4, drop: [-6500.0, 2700.0, -1600.0] },
    Spot { level: 7, area: 1, index: 5, drop: [-5000.0, 3050.0, -6700.0] },
    Spot { level: 36, area: 1, index: 1, drop: [2545.0, -4000.0, 890.0] },
];

/// Whether the frame after `s` has a death warp queued that leaves Mario in
/// control, and the warp's frames: None if not (or if it would leave < 1 life
/// post-exit, or isn't a course).
pub fn doom(s: &St) -> Option<usize> {
    if !(1..=24).contains(&s.course) || s.lives < 2 || s.play_mode != 0 || s.action == 0 {
        return None;
    }
    if s.action & ACT_GROUP_MASK == ACT_GROUP_CUTSCENE {
        return None;
    }
    if s.delayed_warp_op == WARP_OP_WARP_FLOOR
        || (is_death_plane(s.floor_type) && s.pos[1] < s.floor_y + LINE)
    {
        Some(PLANE_FRAMES)
    } else if s.floor_type == -1 {
        Some(OOB_FRAMES)
    } else {
        None
    }
}

fn over_plane(s: &St) -> bool {
    is_death_plane(s.floor_type) && s.action & ACT_GROUP_MASK != ACT_GROUP_CUTSCENE
}

/// How far above the death line a star can be and still be touched once
/// doomed: Mario is falling by then (star hitbox height 50 plus Mario's 160
/// hurtbox, and a little of a jump's rise left).
const ABOVE_LINE: f32 = 300.0;

/// Over a death plane whose line is close enough under `star` for the
/// trick (a star 3500 above the line, WF's, would take 45+ frames of fall).
fn plane_near(s: &St, star: [f32; 3]) -> bool {
    over_plane(s) && star[1] < s.floor_y + LINE + ABOVE_LINE
}

pub struct FastExit {
    id: ObjId,
    pos: [f32; 3],
    zone: (u16, u8),
    star: (i16, u8),
    drop: Option<[f32; 3]>,
}

impl FastExit {
    fn new(b: &St, o: &Obj) -> Option<FastExit> {
        let star = star_of(b, o)?;
        let exit = o.interact_type == obrrt_core::layout::INTERACT_STAR_OR_KEY || spawned_star(o);
        // The 100-coin star (and secret stars) don't exit anyway.
        if !exit || o.bhv_name() == "bhvSpawnedStarNoLevelExit" {
            return None;
        }
        let (level, area) = b.zone();
        let drop = SPOTS.iter().find(|p| p.level == level && p.area == area && p.index == star.1).map(|p| p.drop);
        Some(FastExit { id: o.id, pos: rest_pos(o), zone: b.zone(), star, drop })
    }

    fn in_range(&self, s: &St) -> bool {
        long_range(s) || (s.dist(self.pos) < RADIUS
            && (self.drop.is_some() || plane_near(s, self.pos) || doom(s) == Some(OOB_FRAMES)))
    }

    fn here(&self, s: &St) -> bool {
        s.find(self.id).is_some()
    }
}

/// From `tech::generate`, per object near `b`.
pub fn generate(b: &St, o: &Obj, out: &mut Vec<Arc<dyn Objective>>) {
    if !on() {
        return;
    }
    if let Some(x) = FastExit::new(b, o) {
        if x.in_range(b) {
            out.push(Arc::new(x));
        }
    }
}

impl Objective for FastExit {
    fn precision(&self) -> obrrt_core::Precision {
        obrrt_core::Precision::Precise
    }
    fn kind(&self) -> &'static str {
        "Tech::FastExit"
    }
    fn key(&self) -> String {
        format!("Tech::FastExit {:?} {}", self.zone, self.id)
    }
    fn obj_weight(&self, b: &St) -> f64 {
        // A known spot, or Mario already over the pit: worth a star's exit
        // (~160 frames); else a long shot.
        if self.drop.is_some() || plane_near(b, self.pos) { 12.0 } else { 3.0 }
    }
    fn base_criteria(&self, s: &St) -> bool {
        let (c, i) = self.star;
        s.zone() == self.zone
            && self.here(s)
            && !s.has_star(c, i)
            && !star_blocked(s, c, i)
            && s.lives >= 2
            && s.alive()
            && s.controllable()
            && self.in_range(s)
    }
    fn ga_budget(&self) -> Option<obrrt_core::GaBudget> {
        Some(obrrt_core::GaBudget { population: 24, generations: 6, horizon: 240 })
    }
    fn eta(&self, s: &St, start: &St, mem: &mut Mem) -> Eta {
        let (c, i) = self.star;
        // Strictly gated on actually gaining the star (`s.stars > start.stars && s.has_star(c, i)`)
        // with at least 1 life remaining post-exit so it NEVER suicides without a star.
        if mem.flags & DOOMED != 0 {
            if s.stars > start.stars && s.has_star(c, i) && s.lives >= 1 {
                return Eta::Done;
            }
            mem.f[0] -= 1.0;
            // The warp fired (or is about to) without the star.
            if s.zone() != self.zone || mem.f[0] < 0.0 {
                return Eta::Lost;
            }
            return Eta::Frames(frames_for(dist(s.pos, self.pos)));
        }
        if s.zone() != self.zone {
            return Eta::Lost;
        }
        // A plain grab (the star had with no doom before it): the trick can't
        // follow (the dance is a cutscene action, never doomed).
        if s.has_star(c, i) {
            return Eta::Lost;
        }
        if let Some(w) = doom(s) {
            mem.flags |= DOOMED;
            mem.f[0] = w as f64;
            return Eta::Frames(frames_for(dist(s.pos, self.pos)));
        }
        if over_plane(s) {
            // Fall to the line, then to the star from where the fall crosses it.
            let line = s.floor_y + LINE;
            let at_line = [s.pos[0], s.pos[1].min(line), s.pos[2]];
            return Eta::Frames(frames_for((s.pos[1] - line).max(0.0)) + frames_for(dist(at_line, self.pos)));
        }
        Eta::Frames(match self.drop {
            Some(d) => frames_for(dist(s.pos, d)) + DROP_FRAMES,
            None => frames_for(dist(s.pos, self.pos)) + OFF_PLANE_FRAMES,
        })
    }
    fn done_frames(&self, _s: &St, mem: &Mem) -> f64 {
        // v1 ranked successes by when the death warp fires (the castle
        // arrival), not the grab: the doom's countdown still left.
        if mem.flags & DOOMED != 0 { mem.f[0].max(0.0) } else { 0.0 }
    }
    fn success_value(&self) -> f64 {
        50.0
    }
    fn steer_target(&self, s: &St) -> Option<[f32; 3]> {
        // Doomed: the star. Over the plane, above its line: straight down.
        // Else a spot's drop region, then the star.
        if doom(s).is_some() {
            return Some(self.pos);
        }
        if over_plane(s) {
            return Some([s.pos[0], s.floor_y + LINE - 200.0, s.pos[2]]);
        }
        match self.drop {
            Some(d) if s.hdist(d) > DROP_REACH => Some(d),
            _ => Some(self.pos),
        }
    }
    fn exists_in(&self, s: &St) -> bool {
        s.zone() == self.zone && self.here(s)
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::extra::tech::testkit::{ACT_WALKING, obj, st, with};
    use obrrt_core::fold;

    #[test]
    fn registry_offers_distant_pu_stars_only_with_a_return_or_pending_warp() {
        use obrrt_core::Generator;
        use rand::{SeedableRng, rngs::SmallRng};
        let mut star = obj("bhvStar", 4, [0.; 3], 0, 0);
        star.interact_type = obrrt_core::layout::INTERACT_STAR_OR_KEY;
        star.beh_params = 2 << 24;
        let mut s = with(st(7, 1, [-131_072., 0., -131_072.], ACT_WALKING), vec![star.clone()]);
        let eligible = |s: &St| crate::Registry.generate(s, &mut SmallRng::seed_from_u64(27))
            .into_iter().filter(|o| o.kind() == "Tech::FastExit" && o.base_criteria(s)).count();
        s.forward_vel = -49_999.;
        assert_eq!(eligible(&s), 0);
        s.forward_vel = -50_000.;
        assert_eq!(eligible(&s), 1);
        s.pos = [589_824., 0., -458_752.];
        s.forward_vel = 500_000.;
        assert_eq!(eligible(&s), 1);
        s.forward_vel = 0.;
        s.delayed_warp_op = WARP_OP_WARP_FLOOR;
        assert_eq!(eligible(&s), 1);
        let fe = FastExit::new(&s, &star).unwrap();
        let mut grabbed = s.clone();
        grabbed.stars = 1;
        grabbed.course_stars[s.course as usize - 1] = 1 << 2;
        assert_eq!(fold(&fe, &[s.clone(), grabbed.clone()]).0, Some(1));
        assert!(!fe.base_criteria(&grabbed));
        s.lives = 1;
        assert!(!fe.base_criteria(&s));
        let mut bob = st(9, 1, [100_000., 0., 0.], ACT_WALKING);
        bob.forward_vel = 500_000.;
        assert!(!long_range(&bob));
    }

    #[test]
    fn vertical_wind_and_life_star_safety_gates() {
        let mut star = obj("bhvStar", 4, [2500.0, -4200.0, 900.0], 0, 0);
        star.interact_type = obrrt_core::layout::INTERACT_STAR_OR_KEY;
        star.beh_params = 1 << 24; // TTM star 2 (index 1)

        let mut s0 = with(st(36, 1, [2545.0, -4200.0, 890.0], ACT_WALKING), vec![star.clone()]);
        s0.lives = 2;
        s0.floor_type = SURFACE_VERTICAL_WIND;
        s0.floor_y = -6143.0;
        assert_eq!(doom(&s0), Some(PLANE_FRAMES), "SURFACE_VERTICAL_WIND must trigger death-plane doom");

        // With only 1 life, doom refuses to suicide (would leave 0 lives / game over).
        let mut low_lives = s0.clone();
        low_lives.lives = 1;
        assert_eq!(doom(&low_lives), None);

        let fe = FastExit::new(&s0, &star).expect("TTM S2 spot");
        assert!(fe.drop.is_some());
        assert!(fe.base_criteria(&s0));
        assert!(!fe.base_criteria(&low_lives));

        // Doomed -> grab star (stars increases) -> Done!
        let mut s_grab = s0.clone();
        s_grab.stars = 1;
        s_grab.course_stars[11] = 1 << 1;
        let (met, _) = fold(&fe, &[s0.clone(), s_grab]);
        assert_eq!(met, Some(1));

        // Doomed -> exits zone WITHOUT gaining a star -> Lost (never suicides without a star!).
        let mut s_suicide = s0.clone();
        s_suicide.level = 6;
        s_suicide.area = 2;
        let (met_bad, etas_bad) = fold(&fe, &[s0, s_suicide]);
        assert_eq!(met_bad, None);
        assert_eq!(etas_bad[1], Eta::Lost);
    }
}
