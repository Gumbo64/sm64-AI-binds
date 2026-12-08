//! `WallKick::Climb` and `TripleJumpWallKick::Climb`: reach a place high
//! above where Mario stands, higher than a jump can take him, which is what
//! wall kicks make reachable (techniques `wallkick` and `tjwk`).
//!
//! The mechanism (decomp, mario_actions_airborne.c / mario.c / mario_step.c):
//! - An airborne action that runs into a wall within ±45° of Mario's facing
//!   with `forwardVel > 16` turns him round and enters `ACT_AIR_HIT_WALL`
//!   (common_air_action_step). Because of act_air_hit_wall's missing return
//!   it runs twice on that frame, so A pressed on the contact frame itself
//!   kicks at once (a "firstie"). Otherwise the next frame sets
//!   `wallKickTimer = 5` and Mario soft-bonks (or, at `forwardVel >= 38`,
//!   is knocked back), and a fresh A press in those 5 frames still kicks
//!   (check_wall_kick in act_soft_bonk / act_backward_air_kb /
//!   act_forward_air_kb).
//! - `ACT_WALL_KICK_AIR` starts at vertical speed 62 (gravity 4/frame, so
//!   about 480 units of rise), with forward speed at least 24, and it can
//!   ledge-grab. Kicks chain between facing walls.
//! - A triple jump (vertical speed 69, about 595 units) can't ledge-grab;
//!   kicking off a wall out of it adds another ~480: about 1,075 in all.
//!
//! What a jump reaches without a kick, landing or ledge-grabbing (a ledge
//! grab lifts Mario to a floor up to 160 above him, mario_step.c
//! check_ledge_grab): a double jump (52) about 340 + 160 = 500, a side flip
//! (62) about 480 + 160 = 640, a triple jump (no grab) about 595. So a gain
//! of [`NO_KICK_MAX`] or more needs a wall kick (or a climb some other way,
//! which is just as good: success is the new height, by any means). Below
//! that the objective also asks for a kick in the trajectory, which keeps
//! it apart from `Mario::PosDist` (whose targets sit up to 900 above b but
//! accept any way there).
//!
//! Targets. Walls aren't in `St`, so the high places come from the loaded
//! objects: an object whose spawn point (`oHome`) sits well above b and
//! near it marks a floor or platform top up there (coins, enemies, boxes,
//! stars are placed on or just above the geometry). Mario runs at it, which
//! takes him into the face below it; the GA chooses the jump and kick
//! timing. With no such object, one generic target straight ahead of b.
//!
//! Success: Mario supported (on a floor or a ledge, not airborne, swimming,
//! on a pole or hanging), alive and in control, within [`REACH`] of b
//! horizontally, at least the target's gain above b. That's a new place for
//! the dedupe; a kick alone (which comes back down) isn't.
//!
//! Three more objectives (TAS catalogue G09 / G10), each its own technique:
//!
//! - `wksideflip`, `WallKick::SideFlip`: a side-flip wall kick (WF fortress
//!   and cage walls in the TAS). Run at the wall, reverse the stick about
//!   200 from it (ACT_TURNING_AROUND at 16+), A with the stick back at the
//!   wall: the side flip (62 up, 8 forward, facing the stick on the press
//!   frame, mario.c), stick on (+1.15 a frame in the air), A on contact
//!   (TAS f16065-16083: +500 in 18 frames).
//!   Same targets and success as `WallKick::Climb` (gain 350-1150), plus a
//!   wall target (+650) from b's `wall_normal` when b stands at a wall.
//! - `wkredirect`, `WallKick::Redirect`: a kick as a 180° turn. A kick
//!   keeps `forwardVel` (at least 24; a contact-frame kick keeps it all),
//!   so a fast Mario into a wall comes back out fast. From b at a wall
//!   (`wall_normal`), a goal 1000 back out along the normal; success a few
//!   frames after a kick at >= 0.9x the speed before contact (and >= 32)
//!   with the goal distance falling.
//! - `wkchain`, `WallKick::Chain`: corridor, chimney and concave-corner
//!   chains. Success: +N (700 or 1500) over 3+ kicks, with two horizontal
//!   wall normals at least 60° apart (opposite: a corridor or chimney;
//!   perpendicular: a corner) seen within [`CHAIN_WINDOW`] frames of each
//!   other in the trajectory; supported, or still on the walls (kicking or
//!   in the kick window), so a chain can go on from the success. Made from
//!   any b at a wall.
//!
//! All three force a fresh A press on every kick-window frame (pad
//! overlay); the steering holds A through a kick's rise (steer.rs).

use std::sync::Arc;

use obrrt_core::buttons::A_BUTTON;
use obrrt_core::layout::{ACT_FLAG_AIR, ACT_FLAG_HANGING, ACT_FLAG_ON_POLE, ACT_FLAG_SWIMMING, ACT_WALL_KICK_AIR};
use obrrt_core::{Eta, GamePad, Mem, Objective, PadOverlay, Precision, St, frames_for};

const ACT_SIDE_FLIP: u32 = 0x0100_0887;
const ACT_TURNING_AROUND: u32 = 0x0000_0443;
const ACT_FINISH_TURNING_AROUND: u32 = 0x0000_0444;
const ACT_TRIPLE_JUMP: u32 = 0x0100_0882;
const ACT_AIR_HIT_WALL: u32 = 0x0000_08A7;
const ACT_SOFT_BONK: u32 = 0x0102_08B6;
const ACT_BACKWARD_AIR_KB: u32 = 0x0102_08B0;
const ACT_FORWARD_AIR_KB: u32 = 0x0102_08B1;
const ACT_JUMP_LAND: u32 = 0x0400_0470;
const ACT_DOUBLE_JUMP_LAND: u32 = 0x0400_0472;

/// Gains below this are within a jump's reach (side flip + ledge grab), so
/// they count only with a wall kick in the trajectory.
pub const NO_KICK_MAX: f32 = 650.0;
/// The smallest gain offered: above a double jump plus a ledge grab.
const MIN_GAIN: f32 = 350.0;
/// The most a wall-kick climb is asked for (chimney chains in the TAS
/// climb 2,500-2,800).
const MAX_GAIN_WK: f32 = 3000.0;
/// A side-flip wall kick: the kick comes ~500 up the flip and rises ~480
/// more (TAS WF fortress: 2560 -> 3064 kick -> 3540), +160 with a ledge grab.
const MAX_GAIN_SF: f32 = 1150.0;
/// The side flip's turn: within this of the wall (TAS: 200), and not
/// closer than the second.
const SF_TURN_DIST: f32 = 350.0;
const SF_MIN_DIST: f32 = 100.0;
/// `forwardVel` that turns a reversed stick into ACT_TURNING_AROUND.
const SF_TURN_FV: f32 = 16.0;
/// The fastest b a side flip starts from (TAS: 10-40).
const SF_MAX_FV: f32 = 40.0;
/// Redirect: the goal's distance back out from the wall, the slowest
/// contact that counts, and the speed kept.
const RD_DIST: f32 = 1000.0;
const RD_MIN_FV: f32 = 32.0;
const RD_KEEP: f32 = 0.9;
/// Proactive pre-wall redirect approach thresholds (before `wall_normal` contact).
const RD_PROACTIVE_MIN_FV: f32 = 20.0;
const RD_PROACTIVE_DIST: f32 = 350.0;
/// cos 65°: wall normal must face Mario's heading within ±65°.
const RD_APPROACH_COS: f32 = 0.4226;
/// cos 45°: SM64's wall-kick contact cone (±45°).
const RD_KICK_CONE_COS: f32 = 0.7071;
/// Chain: the heights asked for, the kicks they need, how far apart (in
/// frames) the two walls' normals may be seen, and how far from b (and
/// from the first wall) the chain may go.
const CHAIN_GAINS: [f32; 2] = [700.0, 1500.0];
const CHAIN_MIN_KICKS: u32 = 3;
const CHAIN_WINDOW: usize = 60;
const CHAIN_REACH: f32 = 1200.0;
/// Proactive pre-wall chain corridor/corner detection radii.
const CHAIN_PROACTIVE_DIST: f32 = 350.0;
const CHAIN_SECOND_WALL_DIST: f32 = 800.0;
/// Two horizontal normals this far apart in direction (cos) are two walls.
const CHAIN_COS: f32 = 0.5;
/// A wall normal with |y| under this is a wall, not a slope.
const WALL_NY: f32 = 0.35;
/// ETA phase estimates (frames), rough, to be calibrated from runs:
/// a wall kick's rise: 62 up at gravity 4 peaks after ~15 frames, plus the
/// window and contact: ~20 frames per kick, ~480 units each.
const KICK_FRAMES: f64 = 20.0;
const KICK_RISE: f32 = 480.0;
/// A triple jump's setup: a single and a double jump with their landings
/// (~15 frames each) before it.
const TRIPLE_SETUP_FRAMES: f64 = 30.0;
/// A side flip's setup: the turn-around at 16+ before the A (~6 frames).
const FLIP_SETUP_FRAMES: f64 = 6.0;
/// A chain's kicks come every ~12 frames between close walls (TAS corridor
/// and chimney chains), climbing ~250 net each (TAS chains: 100-320 a kick, net).
const CHAIN_KICK_FRAMES: f64 = 12.0;
const CHAIN_RISE: f32 = 250.0;
/// Redirect: frames from the wall contact to the kick (the window), and
/// the frames after the kick the check is made at (v1: kick + 3).
const RD_WINDOW_FRAMES: f64 = 2.0;
const RD_AFTER: usize = 3;
// OBRRT_FREE_SETUP=1: the setups in phases (TRIPLE_SETUP_FRAMES and
// FLIP_SETUP_FRAMES by the action Mario is in).
/// One jump of the triple's first two with its landing (the 30 above, per
/// jump).
const TJ_JUMP_FRAMES: f64 = 15.0;
/// act_double_jump_land triples only above 20 (set_triple_jump_action).
const TJ_FV: f32 = 20.0;
const ACT_JUMP: u32 = 0x0300_0880;
const ACT_DOUBLE_JUMP: u32 = 0x0300_0881;

/// The triple jump's setup from `s`: both jumps still to do, the second, or
/// only the press on the double jump's landing; plus the run-up to 20 the
/// triple needs, on the ground before the first jump.
fn triple_setup(s: &St) -> f64 {
    match s.action {
        ACT_DOUBLE_JUMP_LAND => 1.0,
        ACT_DOUBLE_JUMP => TJ_JUMP_FRAMES / 2.0,
        ACT_JUMP_LAND => TJ_JUMP_FRAMES / 2.0 + 1.0,
        ACT_JUMP => 1.5 * TJ_JUMP_FRAMES,
        _ if s.action & ACT_FLAG_AIR != 0 => 2.0 * TJ_JUMP_FRAMES,
        _ => 2.0 * TJ_JUMP_FRAMES + super::freesetup::speed_frames(s.forward_vel, TJ_FV),
    }
}

/// The side flip's setup from `s`: the turn-around needs 16+ towards the
/// wall (the run-up to it), then the reversed stick's frame and the A.
fn flip_setup(s: &St) -> f64 {
    match s.action {
        ACT_TURNING_AROUND | ACT_FINISH_TURNING_AROUND => 1.0,
        _ if s.action & ACT_FLAG_AIR != 0 => FLIP_SETUP_FRAMES,
        _ => 2.0 + super::freesetup::speed_frames(s.forward_vel, SF_TURN_FV),
    }
}

/// A triple jump wall kick: up to about 1,075.
const MIN_GAIN_TJ: f32 = 650.0;
const MAX_GAIN_TJ: f32 = 1150.0;
/// A marker object this far below its spawn point is a floor top: coins
/// and the like float a little above the ground.
const MARKER_DROP: f32 = 120.0;
/// A star hovers higher over its ledge: CCM's "Wall Kicks Will Work" star
/// is placed at y -2200 over an ice platform whose top is y -2518 (318 under
/// it, levels/ccm/areas/1/collision.inc.c, script.c), so with
/// [`MARKER_DROP`] the success height (-2320) lay above the platform and
/// the climb could never be met. Stars are placed up to ~400 over their
/// floor, so a star marker's floor is taken that far down.
const STAR_DROP: f32 = 380.0;

/// How far under a marker object its floor top is taken to be.
fn marker_drop(o: &obrrt_core::Obj) -> f32 {
    if o.bhv_name().contains("Star") { STAR_DROP } else { MARKER_DROP }
}
/// How far from b (horizontally) the marker and the success may be.
const MARKER_RADIUS: f32 = 1500.0;
const REACH: f32 = 1800.0;
/// Starts this close to b horizontally, and no higher than this above it.
const START_RADIUS: f32 = 700.0;
const START_ABOVE: f32 = 100.0;
/// Marker targets per b, per technique.
const PER_B: usize = 2;

#[derive(Clone, Copy, PartialEq, Eq, Debug)]
pub enum Mode {
    /// Any number of wall kicks.
    WallKick,
    /// A triple jump, then a wall kick.
    Tjwk,
    /// A side flip off the ground, then a wall kick.
    SideFlip,
}

/// b's wall, if it has one: the horizontal unit normal (pointing away from
/// the wall, towards Mario).
fn wall_dir(s: &St) -> Option<[f32; 2]> {
    let n = s.wall_normal?;
    let l = (n[0] * n[0] + n[2] * n[2]).sqrt();
    (n[1].abs() < WALL_NY && l > 0.5).then(|| [n[0] / l, n[2] / l])
}

fn facing(s: &St) -> [f32; 2] {
    let a = s.yaw as f32 * std::f32::consts::TAU / 65536.0;
    [a.sin(), a.cos()]
}

/// The raw stick that makes `intendedYaw` = `yaw` (camera-relative, full
/// tilt; adjust_analog_stick's ±6 added back, as blj.rs's stick_tilt).
fn stick_toward(s: &St, yaw: i32) -> (i8, i8) {
    let rel = (yaw - s.cam_yaw as i32) as f32 * std::f32::consts::TAU / 65536.0;
    let t = 121.0;
    let raw = |v: f32| if v.abs() < 0.5 { 0 } else { (v + 6.0 * v.signum()).round().clamp(-127.0, 127.0) as i8 };
    (raw(t * rel.sin()), raw(-t * rel.cos()))
}

fn dot2(a: [f32; 2], b: [f32; 2]) -> f32 {
    a[0] * b[0] + a[1] * b[1]
}

/// The octant of a horizontal direction, for keys.
fn octant(d: [f32; 2]) -> i32 {
    ((d[0].atan2(d[1]) / std::f32::consts::FRAC_PI_4).round() as i32).rem_euclid(8)
}

fn cell(v: f32) -> i32 {
    (v / 400.0).round() as i32
}

/// A fresh A press on every kick-window frame (A_PRESSED needs A up the
/// frame before, so it alternates while the window lasts). The genome
/// keeps the rest, including A during a kick's rise: held, it keeps the
/// full rise (a corridor); let go, A can be pressed again on the next
/// contact frame (a corner, where contacts come 1-2 frames apart).
fn kick_overlay() -> PadOverlay {
    kick_rule(None)
}

/// [`kick_overlay`], and in ACT_TURNING_AROUND / ACT_FINISH_TURNING_AROUND
/// a fresh A with the stick at `target` (the side flip faces the stick on
/// the press frame, mario.c); on a frame A can't be pressed (held), the
/// stick stays back so the turn goes on.
fn side_flip_overlay(target: [f32; 3]) -> PadOverlay {
    kick_rule(Some(target))
}

fn kick_rule(flip_at: Option<[f32; 3]>) -> PadOverlay {
    PadOverlay::new(move |traj: &[St], played: &[GamePad], g: GamePad| {
        let Some(s) = traj.last() else { return g };
        let mut pad = g;
        let held = played.last().is_some_and(|p| p.button & A_BUTTON != 0);
        if kick_window(s) {
            pad.button = if held { pad.button & !A_BUTTON } else { pad.button | A_BUTTON };
        } else if let Some(t) = flip_at
            && matches!(s.action, ACT_TURNING_AROUND | ACT_FINISH_TURNING_AROUND)
        {
            let to = (t[0] - s.pos[0]).atan2(t[2] - s.pos[2]) * 65536.0 / std::f32::consts::TAU;
            let to = to.round() as i32;
            let (yaw, button) = if held { (to + 0x8000, pad.button & !A_BUTTON) } else { (to, pad.button | A_BUTTON) };
            let (x, y) = stick_toward(s, yaw);
            pad = GamePad::new(button, x, y);
        }
        pad
    })
}

/// Overlay for `WallKick::Redirect`: steers pre-wall approaches into the ±45°
/// wall-kick cone (letting genome `stick_x` perturb ±20°) and forces a fresh A
/// press on contact-frame / kick-window frames.
fn redirect_overlay(wall: [f32; 3], n: [f32; 2]) -> PadOverlay {
    let into_yaw = ((-n[0]).atan2(-n[1]) * 65536.0 / std::f32::consts::TAU).round() as i32;
    PadOverlay::keyed(move |traj: &[St], played: &[GamePad], g: GamePad| {
        let Some(s) = traj.last() else {
            return (g, false);
        };
        let held = played.last().is_some_and(|p| p.button & A_BUTTON != 0);
        if kick_window(s) {
            let mut pad = g;
            pad.button = if held { pad.button & !A_BUTTON } else { pad.button | A_BUTTON };
            return (pad, true);
        }
        let d = hdist(s.pos, wall);
        let f = facing(s);
        let cos_into = dot2(f, [-n[0], -n[1]]);
        // Before rebound: steer approaches outside the ±45° cone smoothly into it.
        if s.action != ACT_WALL_KICK_AIR && d <= RD_PROACTIVE_DIST + 80.0 && cos_into >= -0.2 && cos_into < RD_KICK_CONE_COS {
            let delta = ((g.stick_x as f32 / 127.0) * 3640.0).round() as i32; // ±20 deg
            let (sx, sy) = stick_toward(s, into_yaw + delta);
            return (GamePad::new(g.button, sx, sy), true);
        }
        // Key frame near contact for contact-frame firstie timing.
        let near_contact = s.action & ACT_FLAG_AIR != 0 && s.action != ACT_WALL_KICK_AIR && d <= 120.0 && cos_into >= RD_KICK_CONE_COS;
        (g, near_contact)
    })
}

/// Whether Mario stands on something (a floor, a ledge he holds), not in
/// the air, the water, on a pole or hanging.
fn supported(s: &St) -> bool {
    s.action & (ACT_FLAG_AIR | ACT_FLAG_SWIMMING | ACT_FLAG_ON_POLE | ACT_FLAG_HANGING) == 0
}

/// States from which A starts a wall kick (in the window after contact).
fn kick_window(s: &St) -> bool {
    matches!(s.action, ACT_AIR_HIT_WALL | ACT_SOFT_BONK | ACT_BACKWARD_AIR_KB | ACT_FORWARD_AIR_KB)
}

fn hdist(a: [f32; 3], b: [f32; 3]) -> f32 {
    ((a[0] - b[0]).powi(2) + (a[2] - b[2]).powi(2)).sqrt()
}

/// Kicks seen so far along a rollout (for `Tjwk`, only kicks after a
/// triple jump), folded state by state through [`Mem`]: `f[0]` kicks,
/// `f[1]` the previous action (0 before the start, as v1's), `f[2]` the
/// index; `flags` [`SEEN_TRIPLE`], [`SEEN_FLIP`].
const SEEN_TRIPLE: u32 = 1;
const SEEN_FLIP: u32 = 2;

struct Seen {
    triple: bool,
    flip: bool,
    kicks: u32,
    /// The index of this state in the rollout.
    i: usize,
}

impl Seen {
    fn step(mem: &mut Mem, mode: Mode, s: &St) -> Seen {
        if s.action == ACT_TRIPLE_JUMP {
            mem.flags |= SEEN_TRIPLE;
        }
        if s.action == ACT_SIDE_FLIP {
            mem.flags |= SEEN_FLIP;
        }
        let triple = mem.flags & SEEN_TRIPLE != 0;
        if s.action == ACT_WALL_KICK_AIR && mem.f[1] as u32 != ACT_WALL_KICK_AIR && (mode != Mode::Tjwk || triple) {
            mem.f[0] += 1.0;
        }
        mem.f[1] = s.action as f64;
        let i = mem.f[2] as usize;
        mem.f[2] += 1.0;
        Seen { triple, flip: mem.flags & SEEN_FLIP != 0, kicks: mem.f[0] as u32, i }
    }
}

pub struct Climb {
    mode: Mode,
    zone: (u16, u8),
    /// b's position: where the climb starts from.
    anchor: [f32; 3],
    /// The high place to run at (x, z), and its height.
    target: [f32; 3],
    /// Success at or above this height.
    goal_y: f32,
    /// Whether the target came from an object (else straight ahead of b).
    marked: bool,
    /// Optional explicit Atlas `bound_directives` target volume and weight.
    /// Steers straight at the bound volume's `(x, y, z)` and requires arriving
    /// in or near that volume so Mario climbs the intended target wall rather
    /// than random nearby walls.
    bound: Option<(obrrt_core::target::Volume, f64)>,
}

impl Climb {
    /// Construct a stage-bound `WallKick::Climb` targeting an explicit Atlas
    /// `bound_directives` volume (e.g. `{ "kind": "Box", ... }` on a 2F ledge).
    pub fn bound(b: &St, vol: obrrt_core::target::Volume, weight: f64) -> Option<Climb> {
        if !b.controllable() || !b.alive() || vol.contains(b.pos) {
            return None;
        }
        let center = vol.center();
        let vol_min_y = match vol {
            obrrt_core::target::Volume::Box { center, axes, half } => {
                let hy = (axes[0][1] * half[0]).abs() + (axes[1][1] * half[1]).abs() + (axes[2][1] * half[2]).abs();
                center[1] - hy
            }
            obrrt_core::target::Volume::Cylinder { center, half_y, .. } => center[1] - half_y,
            obrrt_core::target::Volume::Floor { .. } => center[1],
        };
        let goal_y = vol_min_y.max(b.pos[1] + Self::MIN_LAND_GAIN);
        if b.pos[1] > center[1] + 80.0 {
            return None;
        }
        Some(Climb {
            mode: Mode::WallKick,
            zone: b.zone(),
            anchor: b.pos,
            target: [center[0], goal_y, center[2]],
            goal_y,
            marked: true,
            bound: Some((vol, weight)),
        })
    }
    /// Climbs from `b` (in control, standing) for `mode`: towards the
    /// nearest objects that sit high enough above b, or one straight ahead
    /// if none does.
    pub fn generate(b: &St, mode: Mode, out: &mut Vec<Arc<dyn Objective>>) {
        if !b.controllable() || !b.alive() || !supported(b) || b.action & ACT_FLAG_AIR != 0 {
            return;
        }
        if mode == Mode::SideFlip && b.forward_vel.abs() > SF_MAX_FV {
            return;
        }
        let (lo, hi) = match mode {
            Mode::WallKick => (MIN_GAIN, MAX_GAIN_WK),
            Mode::Tjwk => (MIN_GAIN_TJ, MAX_GAIN_TJ),
            Mode::SideFlip => (MIN_GAIN, MAX_GAIN_SF),
        };
        let mut marks: Vec<([f32; 3], f32, f32)> = b
            .objects()
            .iter()
            .filter(|o| o.home != [0.0; 3] && Some(o.slot) != b.held_slot)
            .filter_map(|o| {
                let gain = o.home[1] - marker_drop(o) - b.pos[1];
                let d = hdist(o.home, b.pos);
                (gain >= lo && gain <= hi && d >= 100.0 && d <= MARKER_RADIUS).then_some((o.home, d, marker_drop(o)))
            })
            .collect();
        marks.sort_by(|a, b| a.1.total_cmp(&b.1));
        let mut cells: Vec<[i32; 2]> = Vec::new();
        for (p, _, drop) in marks {
            let cell = [(p[0] / 400.0).round() as i32, (p[2] / 400.0).round() as i32];
            if cells.contains(&cell) {
                continue;
            }
            cells.push(cell);
            let goal_y = p[1] - drop;
            out.push(Arc::new(Climb { mode, zone: b.zone(), anchor: b.pos, target: [p[0], goal_y, p[2]], goal_y, marked: true, bound: None }));
            if cells.len() == PER_B {
                return;
            }
        }
        if mode == Mode::SideFlip {
            // b at a wall: the face behind its normal, high enough to need
            // the kick (with or without marker targets). Else, with no
            // marker, straight ahead as for the climb.
            if let Some(n) = wall_dir(b) {
                let goal_y = b.pos[1] + NO_KICK_MAX;
                let target = [b.pos[0] - 100.0 * n[0], goal_y, b.pos[2] - 100.0 * n[1]];
                out.push(Arc::new(Climb { mode, zone: b.zone(), anchor: b.pos, target, goal_y, marked: false, bound: None }));
                return;
            }
        }
        if cells.is_empty() {
            // Straight ahead: a face in front of b, high enough to need a kick.
            let (d, gain) = match mode {
                Mode::Tjwk => (900.0, 800.0),
                _ => (400.0, NO_KICK_MAX),
            };
            let a = b.yaw as f32 * std::f32::consts::TAU / 65536.0;
            let goal_y = b.pos[1] + gain;
            let target = [b.pos[0] + d * a.sin(), goal_y, b.pos[2] + d * a.cos()];
            out.push(Arc::new(Climb { mode, zone: b.zone(), anchor: b.pos, target, goal_y, marked: false, bound: None }));
        }
    }

    /// The side flip's steering point for state `s` (TAS, WF fortress
    /// f16062: running at the wall at 32, stick back 200 from it, A with the
    /// stick at the wall on the first ACT_TURNING_AROUND frame). Run at the
    /// wall; within [`SF_TURN_DIST`] at 16+, reverse the stick; the A press
    /// and the stick back at the wall on that frame are the overlay's
    /// ([`side_flip_overlay`]: the controller's alternate-frame buttons
    /// can't set the stick with the press). Ground points sit at Mario's
    /// height so the controller doesn't jump.
    fn side_flip(&self, s: &St) -> [f32; 3] {
        let up = [self.target[0], self.goal_y + 200.0, self.target[2]];
        let d = hdist(s.pos, self.target);
        if s.action & ACT_FLAG_AIR != 0 || d < 1.0 {
            return up;
        }
        let w = [(self.target[0] - s.pos[0]) / d, (self.target[2] - s.pos[2]) / d];
        let toward = dot2(facing(s), w) > 0.5;
        let away = [s.pos[0] - 400.0 * w[0], s.pos[1], s.pos[2] - 400.0 * w[1]];
        let turning = matches!(s.action, ACT_TURNING_AROUND | ACT_FINISH_TURNING_AROUND);
        if turning || (toward && d <= SF_TURN_DIST && s.forward_vel >= SF_TURN_FV) || d < SF_MIN_DIST {
            away
        } else {
            [self.target[0], s.pos[1], self.target[2]]
        }
    }

    /// Minimum real elevation gain when landing/ledge-grabbing after a wall kick
    /// so climbs onto intermediate balconies/ledges (e.g. BBH 2F at +819u when a
    /// marker sits higher on 3F) register as `met` instead of auto-cooling to 0.02x.
    const MIN_LAND_GAIN: f32 = 120.0;
    /// Minimum mid-air elevation gain for a clean upward `ACT_WALL_KICK_AIR` apex
    /// to register as `met` once the upward rise + ledge-grab window is captured.
    const MIN_AIR_APEX_GAIN: f32 = 250.0;

    fn met(&self, s: &St, seen: &Seen) -> bool {
        let kicked = match self.mode {
            // A kick always (audit: 7 of 24 gains >= NO_KICK_MAX had none).
            Mode::WallKick | Mode::Tjwk | Mode::SideFlip => seen.kicks > 0,
        };
        if !(kicked && s.zone() == self.zone && s.alive()) {
            return false;
        }
        let dy = s.pos[1] - self.anchor[1];
        if let Some((ref vol, _)) = self.bound {
            if vol.contains(s.pos) {
                return true;
            }
            let near_target = hdist(s.pos, self.target) <= 450.0;
            if s.controllable() && supported(s) && s.pos[1] >= self.goal_y && near_target {
                return true;
            }
            let closer = hdist(s.pos, self.target) <= hdist(self.anchor, self.target) + 150.0;
            return s.action == ACT_WALL_KICK_AIR
                && dy >= Self::MIN_AIR_APEX_GAIN
                && closer
                && (s.pos[1] >= self.goal_y || s.vel[1] <= -16.0);
        }
        if hdist(s.pos, self.anchor) > REACH {
            return false;
        }
        // 1. Landed / ledge-grabbed cleanly at goal height or with real upward climb gain.
        let land_min = match self.mode {
            Mode::Tjwk => (self.goal_y - self.anchor[1]).min(450.0).max(Self::MIN_LAND_GAIN),
            Mode::WallKick | Mode::SideFlip => Self::MIN_LAND_GAIN,
        };
        if s.controllable() && supported(s) && (s.pos[1] >= self.goal_y || dy >= land_min) {
            return true;
        }
        // 2. Clean upward wall-kick climb reaching goal height or capturing its high air apex
        //    (past apex `vel[1] <= -16.0` so landing/ledge-grab gets first priority).
        self.mode == Mode::WallKick
            && s.action == ACT_WALL_KICK_AIR
            && dy >= Self::MIN_AIR_APEX_GAIN
            && (s.pos[1] >= self.goal_y || s.vel[1] <= -16.0)
    }
}

impl Objective for Climb {
    /// Dense adds (`OBRRT_DENSE_EVERY=obj`): technique setups are frame-precise: every state, mid-air too.
    fn dense_keep(&self) -> obrrt_core::DenseKeep {
        obrrt_core::DenseKeep::Every { n: 1, air: true }
    }
    fn kind(&self) -> &'static str {
        match self.mode {
            Mode::WallKick => "WallKick::Climb",
            Mode::Tjwk => "TripleJumpWallKick::Climb",
            Mode::SideFlip => "WallKick::SideFlip",
        }
    }
    fn key(&self) -> String {
        let c = |v: f32| (v / 400.0).round() as i32;
        if self.bound.is_some() {
            return format!(
                "{} {:?} bound to {},{},{}",
                self.kind(),
                self.zone,
                c(self.target[0]),
                (self.goal_y / 200.0).round() as i32,
                c(self.target[2])
            );
        }
        format!(
            "{} {:?} from {},{},{} to {},{},{}",
            self.kind(),
            self.zone,
            c(self.anchor[0]),
            (self.anchor[1] / 200.0).round() as i32,
            c(self.anchor[2]),
            c(self.target[0]),
            (self.goal_y / 200.0).round() as i32,
            c(self.target[2])
        )
    }
    fn obj_weight(&self, _b: &St) -> f64 {
        if let Some((_, w)) = self.bound {
            return w;
        }
        let w = match self.mode {
            Mode::WallKick => 1.0,
            Mode::Tjwk => 0.7,
            Mode::SideFlip => 0.8,
        };
        super::kicks::move_weight(if self.marked { w } else { w * 0.4 })
    }
    fn base_criteria(&self, s: &St) -> bool {
        if let Some((ref vol, _)) = self.bound {
            return s.zone() == self.zone
                && s.alive()
                && s.controllable()
                && !vol.contains(s.pos)
                && s.pos[1] <= vol.center()[1] + 80.0;
        }
        s.zone() == self.zone
            && s.alive()
            && s.controllable()
            && supported(s)
            && s.pos[1] <= self.anchor[1] + START_ABOVE
            && s.pos[1] >= self.anchor[1] - 400.0
            && hdist(s.pos, self.anchor) <= START_RADIUS
            && (self.mode != Mode::SideFlip || s.forward_vel.abs() <= SF_MAX_FV)
    }
    /// `Done` where v1's success held (supported at the goal height with
    /// a kick, after the start). Else: the run to the target, the kicks
    /// the height still needs (at least one if none yet) at
    /// [`KICK_FRAMES`] each, and the triple jump's / side flip's setup if
    /// it hasn't happened.
    fn ga_budget(&self) -> Option<obrrt_core::GaBudget> {
        let kicks = ((self.goal_y - self.anchor[1]) / 480.0).ceil().max(1.0) as usize;
        let horizon = match self.mode {
            Mode::WallKick => (90 + 35 * kicks).min(MAX_HORIZON),
            Mode::Tjwk => 180,
            Mode::SideFlip => 120,
        };
        Some(obrrt_core::GaBudget { population: 16, generations: 5, horizon })
    }
    fn eta(&self, s: &St, _start: &St, mem: &mut Mem) -> Eta {
        let seen = Seen::step(mem, self.mode, s);
        if s.zone() != self.zone {
            return Eta::Lost;
        }
        if seen.i > 0 && self.met(s, &seen) {
            return Eta::Done;
        }
        let height_rem = ((self.goal_y - s.pos[1]).max(0.0) as f64) * (KICK_FRAMES / KICK_RISE as f64);
        let kick_rem = if seen.kicks == 0 { KICK_FRAMES } else { 0.0 };
        let setup = match self.mode {
            Mode::Tjwk if !seen.triple && super::freesetup::on() => triple_setup(s),
            Mode::SideFlip if !seen.flip && super::freesetup::on() => flip_setup(s),
            Mode::Tjwk if !seen.triple => TRIPLE_SETUP_FRAMES,
            Mode::SideFlip if !seen.flip => FLIP_SETUP_FRAMES,
            _ => 0.0,
        };
        Eta::Frames(frames_for(hdist(s.pos, self.target)) + height_rem.max(kick_rem) + setup)
    }
    fn precision(&self) -> Precision {
        Precision::Precise
    }
    fn steer_target(&self, s: &St) -> Option<[f32; 3]> {
        // Above the target: run at it, jump while it's higher, and hold A
        // through a kick (steer.rs's kick mode).
        if s.zone() != self.zone {
            return None;
        }
        if self.mode == Mode::SideFlip {
            return Some(self.side_flip(s));
        }
        Some([self.target[0], self.goal_y + 200.0, self.target[2]])
    }
    fn steer_button(&self, s: &St) -> u16 {
        // A (on alternate frames) in the kick window after wall contact;
        // for the triple jump also on the landings of the first two jumps.
        if self.mode == Mode::SideFlip {
            return if kick_window(s) { A_BUTTON } else { 0 };
        }
        let jump_land = self.mode == Mode::Tjwk && matches!(s.action, ACT_JUMP_LAND | ACT_DOUBLE_JUMP_LAND);
        if kick_window(s) || jump_land { A_BUTTON } else { 0 }
    }
    fn pad_overlay(&self) -> Option<PadOverlay> {
        match self.mode {
            Mode::SideFlip => Some(side_flip_overlay(self.target)),
            Mode::WallKick | Mode::Tjwk => Some(kick_overlay()),
        }
    }
    fn exists_in(&self, s: &St) -> bool {
        s.zone() == self.zone
    }
}

/// Not in the water, on a pole or hanging: where a kick can happen.
fn free(s: &St) -> bool {
    s.action & (ACT_FLAG_SWIMMING | ACT_FLAG_ON_POLE | ACT_FLAG_HANGING) == 0
}

/// `WallKick::Redirect` (`wkredirect`): a wall kick as a 180° turn that
/// keeps the speed. See the module doc.
pub struct Redirect {
    zone: (u16, u8),
    /// b's position (at the wall) and the wall's horizontal normal.
    anchor: [f32; 3],
    n: [f32; 2],
    /// The goal, [`RD_DIST`] back out along the normal.
    goal: [f32; 3],
}

/// [`Mem`] of a redirect: `f[0]` the speed on the last airborne frame
/// before a contact, `f[1]` the previous action, `f[2]` the index, `f[3]`
/// the goal distance at the kick; `flags` [`RD_KICKED`] and, above bit 8,
/// the kick's index.
const RD_KICKED: u32 = 1;

impl Redirect {
    pub fn generate(b: &St, out: &mut Vec<Arc<dyn Objective>>) {
        if !b.controllable() || !b.alive() || !free(b) {
            return;
        }
        obrrt_core::geo::want_static_floors();
        if let Some(n) = wall_dir(b) {
            let goal = [b.pos[0] + RD_DIST * n[0], b.pos[1], b.pos[2] + RD_DIST * n[1]];
            out.push(Arc::new(Redirect { zone: b.zone(), anchor: b.pos, n, goal }));
            return;
        }
        // Proactive pre-wall approach: moving at fv >= 20 within 350u of a static wall
        // facing Mario's heading within ±65°.
        if b.forward_vel < RD_PROACTIVE_MIN_FV || kick_window(b) || b.action == ACT_WALL_KICK_AIR {
            return;
        }
        let Some(walls) = obrrt_core::geo::static_walls(b.zone()) else {
            return;
        };
        let f = facing(b);
        let hits = obrrt_core::geo::nearby_walls(&walls, b.pos, RD_PROACTIVE_DIST, -60.0, 220.0);
        let Some(hit) = hits.into_iter().find(|h| {
            if dot2(f, h.normal) > -RD_APPROACH_COS {
                return false;
            }
            // Per-ROM corner-wall check: skip a target wall if touching it puts Mario in a
            // concave corner where a *different* last-colliding wall steals m->wall and bonks (>135°).
            let contact = [h.point[0] + 40.0 * h.normal[0], b.pos[1], h.point[2] + 40.0 * h.normal[1]];
            !obrrt_core::geo::air_hit_wall_risk(&walls, contact, b.yaw)
                .is_some_and(|r| r.hits_wall && dot2(h.normal, r.wall_normal) < 0.7)
        }) else {
            return;
        };
        let n = hit.normal;
        let anchor = [hit.point[0] + 40.0 * n[0], b.pos[1], hit.point[2] + 40.0 * n[1]];
        let goal = [anchor[0] + RD_DIST * n[0], anchor[1], anchor[2] + RD_DIST * n[1]];
        out.push(Arc::new(Redirect { zone: b.zone(), anchor, n, goal }));
    }

    /// The wall point to run (or jump) at.
    fn wall(&self) -> [f32; 3] {
        [self.anchor[0] - 60.0 * self.n[0], self.anchor[1], self.anchor[2] - 60.0 * self.n[1]]
    }
}

impl Objective for Redirect {
    /// Dense adds (`OBRRT_DENSE_EVERY=obj`): technique setups are frame-precise: every state, mid-air too.
    fn dense_keep(&self) -> obrrt_core::DenseKeep {
        obrrt_core::DenseKeep::Every { n: 1, air: true }
    }
    fn kind(&self) -> &'static str {
        "WallKick::Redirect"
    }
    fn key(&self) -> String {
        format!(
            "WallKick::Redirect {:?} {},{},{} {}",
            self.zone,
            cell(self.anchor[0]),
            (self.anchor[1] / 200.0).round() as i32,
            cell(self.anchor[2]),
            octant(self.n)
        )
    }
    fn obj_weight(&self, _b: &St) -> f64 {
        super::kicks::move_weight(0.4)
    }
    fn base_criteria(&self, s: &St) -> bool {
        // Near the wall, facing into it (within ±65°), moving at >= 20u/f.
        s.zone() == self.zone
            && s.alive()
            && s.controllable()
            && free(s)
            && !kick_window(s)
            && s.action != ACT_WALL_KICK_AIR
            && s.forward_vel >= RD_PROACTIVE_MIN_FV
            && dot2(facing(s), self.n) <= -RD_APPROACH_COS
            && hdist(s.pos, self.anchor) <= 600.0
            && (s.pos[1] - self.anchor[1]).abs() <= 300.0
    }
    /// As v1: the first kick decides. Below the required pre-contact speed, or
    /// keeping under [`RD_KEEP`] of that speed, `Lost`; [`RD_AFTER`] frames
    /// later `Done` if the goal distance fell 30+, else `Lost`. Before the
    /// kick: smooth Phase-0 approach + ±45° alignment -> contact-frame window
    /// -> high-speed rebound.
    fn ga_budget(&self) -> Option<obrrt_core::GaBudget> {
        Some(obrrt_core::GaBudget { population: 16, generations: 4, horizon: 90 })
    }
    fn eta(&self, s: &St, start: &St, mem: &mut Mem) -> Eta {
        let i = mem.f[2] as usize;
        mem.f[2] += 1.0;
        let prev = mem.f[1] as u32;
        mem.f[1] = s.action as f64;
        let min_kick_fv = if start.forward_vel >= RD_MIN_FV { RD_MIN_FV } else { 24.0 };
        if mem.flags & RD_KICKED == 0 {
            if s.action == ACT_WALL_KICK_AIR && i > 0 && prev != ACT_WALL_KICK_AIR {
                let before = mem.f[0] as f32;
                if before < min_kick_fv || s.forward_vel < RD_KEEP * before {
                    return Eta::Lost;
                }
                mem.flags = RD_KICKED | ((i as u32) << 8);
                mem.f[3] = hdist(s.pos, self.goal) as f64;
            } else if s.action & ACT_FLAG_AIR != 0 && !kick_window(s) && s.action != ACT_WALL_KICK_AIR {
                mem.f[0] = s.forward_vel as f64;
            }
        }
        if s.zone() != self.zone {
            return Eta::Lost;
        }
        if mem.flags & RD_KICKED == 0 {
            if kick_window(s) {
                return Eta::Frames(RD_WINDOW_FRAMES + RD_AFTER as f64 - 0.5);
            }
            let d_wall = hdist(s.pos, self.wall());
            let cos_into = dot2(facing(s), [-self.n[0], -self.n[1]]);
            let align = if cos_into < RD_KICK_CONE_COS {
                (RD_KICK_CONE_COS - cos_into) as f64 * 10.0 + 0.6
            } else {
                (1.0 - cos_into).max(0.0) as f64 * 2.0
            };
            let spd_term = if s.action & ACT_FLAG_AIR == 0 && s.forward_vel < RD_MIN_FV {
                super::freesetup::speed_frames(s.forward_vel, RD_MIN_FV) * 0.35
            } else {
                0.0
            };
            return Eta::Frames(frames_for(d_wall) + align + spd_term + RD_WINDOW_FRAMES + RD_AFTER as f64);
        }
        let at = (mem.flags >> 8) as usize + RD_AFTER;
        if i < at {
            return Eta::Frames((at - i) as f64);
        }
        if i == at && s.alive() && (hdist(s.pos, self.goal) as f64) < mem.f[3] - 30.0 {
            return Eta::Done;
        }
        Eta::Lost
    }
    fn precision(&self) -> Precision {
        Precision::Precise
    }
    fn steer_target(&self, s: &St) -> Option<[f32; 3]> {
        // At the wall (a little above, so the controller jumps: a long or
        // double jump into it), then out to the goal once turned.
        if s.zone() != self.zone {
            return None;
        }
        let out = s.action & ACT_FLAG_AIR != 0 && !kick_window(s) && dot2(facing(s), self.n) > 0.3;
        let w = self.wall();
        Some(if out { self.goal } else { [w[0], s.pos[1] + 150.0, w[2]] })
    }
    fn steer_button(&self, s: &St) -> u16 {
        if kick_window(s) { A_BUTTON } else { 0 }
    }
    fn pad_overlay(&self) -> Option<PadOverlay> {
        Some(redirect_overlay(self.wall(), self.n))
    }
    fn exists_in(&self, s: &St) -> bool {
        s.zone() == self.zone
    }
}

/// `WallKick::Chain` (`wkchain`): kicks between two walls (a corridor, a
/// chimney, a concave corner). See the module doc.
pub struct Chain {
    zone: (u16, u8),
    /// b's position (at the first wall) and that wall's normal.
    anchor: [f32; 3],
    n: [f32; 2],
    gain: f32,
}

/// Kicks and two-wall evidence along a rollout, folded through [`Mem`]:
/// `f[0]` = index × 2^32 + previous action; `f[1..4]` up to three distinct
/// horizontal wall normals, each `(frame last seen) × 65536 + yaw + 1` (0
/// empty); `flags` bit 0 two walls seen, bits 1.. the kick count.
///
/// v1 kept every distinct normal seen in the last [`CHAIN_WINDOW`] frames;
/// here at most three (the oldest is evicted), and the normal is kept as a
/// yaw (1/65536 turn): the same unless a fourth distinct wall shows up
/// within the window.
const CHAIN_TWO: u32 = 1;

struct ChainSeen {
    i: usize,
    kicks: u32,
    two: bool,
}

fn yaw_dir(yaw: u32) -> [f32; 2] {
    let a = yaw as f32 * std::f32::consts::TAU / 65536.0;
    [a.sin(), a.cos()]
}

impl ChainSeen {
    fn step(mem: &mut Mem, s: &St) -> ChainSeen {
        let packed = mem.f[0] as u64;
        let (i, prev) = ((packed >> 32) as usize, packed as u32);
        mem.f[0] = (((i as u64 + 1) << 32) | s.action as u64) as f64;
        let mut kicks = mem.flags >> 1;
        if s.action == ACT_WALL_KICK_AIR && prev != ACT_WALL_KICK_AIR {
            kicks += 1;
        }
        let mut two = mem.flags & CHAIN_TWO != 0;
        if let Some(n) = wall_dir(s) {
            let unpack = |v: f64| {
                let v = v as u64;
                (v != 0).then(|| ((v - 1) & 0xFFFF, (v - 1) >> 16))
            };
            let mut walls: Vec<(u32, usize)> = mem.f[1..4]
                .iter()
                .filter_map(|&v| unpack(v))
                .map(|(y, f)| (y as u32, f as usize))
                .filter(|w| i - w.1 <= CHAIN_WINDOW)
                .collect();
            if walls.iter().any(|w| dot2(yaw_dir(w.0), n) < CHAIN_COS) {
                two = true;
            }
            let yaw = ((n[0].atan2(n[1]) * 65536.0 / std::f32::consts::TAU).round() as i64).rem_euclid(65536) as u32;
            match walls.iter_mut().find(|w| dot2(yaw_dir(w.0), n) > 0.95) {
                Some(w) => w.1 = i,
                None => {
                    if walls.len() == 3 {
                        walls.sort_by_key(|w| w.1);
                        walls.remove(0);
                    }
                    walls.push((yaw, i));
                }
            }
            for k in 0..3 {
                mem.f[1 + k] = walls.get(k).map_or(0.0, |w| ((w.1 as u64) * 65536 + w.0 as u64 + 1) as f64);
            }
        }
        mem.flags = (kicks << 1) | u32::from(two);
        ChainSeen { i, kicks, two }
    }
}

impl Chain {
    pub fn generate(b: &St, out: &mut Vec<Arc<dyn Objective>>) {
        if !b.controllable() || !b.alive() || !free(b) {
            return;
        }
        obrrt_core::geo::want_static_floors();
        if let Some(n) = wall_dir(b) {
            for gain in CHAIN_GAINS {
                out.push(Arc::new(Chain { zone: b.zone(), anchor: b.pos, n, gain }));
            }
            return;
        }
        // Proactive pre-wall chain discovery in corridors, chimneys, and concave corners:
        // require a nearby static wall (<= 350u) AND a second mutually-facing static wall
        // (>= 60° apart) within 800u horizontally.
        let Some(walls) = obrrt_core::geo::static_walls(b.zone()) else {
            return;
        };
        let near1 = obrrt_core::geo::nearby_walls(&walls, b.pos, CHAIN_PROACTIVE_DIST, -60.0, 300.0);
        if near1.is_empty() {
            return;
        }
        let near2 = obrrt_core::geo::nearby_walls(&walls, b.pos, CHAIN_SECOND_WALL_DIST, -100.0, 700.0);
        let found = near1.iter().find(|w1| {
            let contact = [w1.point[0] + 40.0 * w1.normal[0], b.pos[1], w1.point[2] + 40.0 * w1.normal[1]];
            if obrrt_core::geo::air_hit_wall_risk(&walls, contact, b.yaw)
                .is_some_and(|r| r.hits_wall && dot2(w1.normal, r.wall_normal) < 0.7)
            {
                return false;
            }
            near2.iter().any(|w2| {
                dot2(w1.normal, w2.normal) < CHAIN_COS
                    && dot2([w2.center[0] - w1.point[0], w2.center[2] - w1.point[2]], w1.normal) > 20.0
                    && dot2([w1.center[0] - w2.point[0], w1.center[2] - w2.point[2]], w2.normal) > 20.0
            })
        });
        let Some(w1) = found else {
            return;
        };
        let n = w1.normal;
        let anchor = [w1.point[0] + 40.0 * n[0], b.pos[1], w1.point[2] + 40.0 * n[1]];
        for gain in CHAIN_GAINS {
            out.push(Arc::new(Chain { zone: b.zone(), anchor, n, gain }));
        }
    }

    fn near(&self, s: &St) -> bool {
        s.zone() == self.zone && s.alive() && hdist(s.pos, self.anchor) <= CHAIN_REACH
    }
}

impl Objective for Chain {
    /// Dense adds (`OBRRT_DENSE_EVERY=obj`): technique setups are frame-precise: every state, mid-air too.
    fn dense_keep(&self) -> obrrt_core::DenseKeep {
        obrrt_core::DenseKeep::Every { n: 1, air: true }
    }
    fn kind(&self) -> &'static str {
        "WallKick::Chain"
    }
    fn key(&self) -> String {
        format!(
            "WallKick::Chain {:?} {},{},{} {} +{}",
            self.zone,
            cell(self.anchor[0]),
            (self.anchor[1] / 200.0).round() as i32,
            cell(self.anchor[2]),
            octant(self.n),
            self.gain as i32
        )
    }
    fn obj_weight(&self, _b: &St) -> f64 {
        super::kicks::move_weight(if self.gain <= CHAIN_GAINS[0] { 0.5 } else { 0.35 })
    }
    fn base_criteria(&self, s: &St) -> bool {
        // Near the wall, standing or in the air (a chain under way).
        s.zone() == self.zone
            && s.alive()
            && s.controllable()
            && free(s)
            && hdist(s.pos, self.anchor) <= 500.0
            && s.pos[1] <= self.anchor[1] + 200.0
            && s.pos[1] >= self.anchor[1] - 300.0
    }
    /// `Done` where v1's success held (two walls, 3+ kicks, at the height,
    /// on the walls or supported, within reach). Else the kicks still
    /// needed (by count and by height at [`CHAIN_RISE`], one more if the
    /// second wall is still unseen) at [`CHAIN_KICK_FRAMES`] each, plus the
    /// way back into reach.
    fn ga_budget(&self) -> Option<obrrt_core::GaBudget> {
        // TAS chains climb 100-320 a kick, net.
        let kicks = ((self.gain / 250.0).ceil() as u32).max(CHAIN_MIN_KICKS);
        let horizon = (90 + 30 * kicks as usize).min(MAX_HORIZON);
        Some(obrrt_core::GaBudget { population: 16, generations: 5, horizon })
    }
    fn eta(&self, s: &St, _start: &St, mem: &mut Mem) -> Eta {
        let c = ChainSeen::step(mem, s);
        if s.zone() != self.zone {
            return Eta::Lost;
        }
        let goal = self.anchor[1] + self.gain;
        let on = (supported(s) && s.controllable()) || s.action == ACT_WALL_KICK_AIR || kick_window(s);
        if c.i > 0 && c.two && c.kicks >= CHAIN_MIN_KICKS && on && s.pos[1] >= goal && self.near(s) {
            return Eta::Done;
        }
        let by_height = ((goal - s.pos[1]).max(0.0) / CHAIN_RISE).ceil() as u32;
        let left = CHAIN_MIN_KICKS.saturating_sub(c.kicks).max(by_height).max(u32::from(!c.two));
        let back = frames_for((hdist(s.pos, self.anchor) - CHAIN_REACH).max(0.0));
        let approach = if c.kicks == 0 {
            frames_for(hdist(s.pos, self.anchor).min(500.0)) * 0.5
        } else {
            0.0
        };
        Eta::Frames(CHAIN_KICK_FRAMES * left as f64 + back + approach)
    }
    fn precision(&self) -> Precision {
        Precision::Precise
    }
    fn steer_target(&self, s: &St) -> Option<[f32; 3]> {
        // Standing: at the wall (jump into it). In the air: straight on in
        // the facing (after a kick that's at the other wall, or the other
        // face of the corner), up; in the kick window, the way the kick
        // will face. Holding A through the rise is steer.rs's kick mode.
        if s.zone() != self.zone {
            return None;
        }
        if s.action & ACT_FLAG_AIR == 0 {
            return Some([self.anchor[0] - 80.0 * self.n[0], s.pos[1] + 400.0, self.anchor[2] - 80.0 * self.n[1]]);
        }
        let f = facing(s);
        let f = if kick_window(s) { [-f[0], -f[1]] } else { f };
        Some([s.pos[0] + 300.0 * f[0], s.pos[1] + 400.0, s.pos[2] + 300.0 * f[1]])
    }
    fn steer_button(&self, s: &St) -> u16 {
        if kick_window(s) { A_BUTTON } else { 0 }
    }
    fn pad_overlay(&self) -> Option<PadOverlay> {
        Some(kick_overlay())
    }
    fn exists_in(&self, s: &St) -> bool {
        s.zone() == self.zone
    }
}

/// The longest GA horizon a climb or chain gets (v1).
const MAX_HORIZON: usize = 300;

#[cfg(test)]
mod tests {
    use super::*;
    use crate::extra::tech::testkit::{ACT_WALKING, st};
    use obrrt_core::fold;
    use obrrt_core::geo::Tri;

    fn wall_quad_x(x: f32, z0: f32, z1: f32, y0: f32, y1: f32, nx: f32) -> Tri {
        Tri {
            v: [[x, y0, z0], [x, y1, z0], [x, y1, z1]],
            n: [nx, 0.0, 0.0],
            kind: 0,
            room: 0,
        }
    }

    fn wall_quad_z(z: f32, x0: f32, x1: f32, y0: f32, y1: f32, nz: f32) -> Tri {
        Tri {
            v: [[x0, y0, z], [x0, y1, z], [x1, y1, z]],
            n: [0.0, 0.0, nz],
            kind: 0,
            room: 0,
        }
    }

    #[test]
    fn redirect_preserves_wall_normal_and_activates_proactively_before_contact() {
        // 1. Existing b.wall_normal behavior preserved (zone 992, 1 has no static walls).
        let mut at_wall = st(992, 1, [0.0, 0.0, 0.0], ACT_WALKING);
        at_wall.wall_normal = Some([0.0, 0.0, -1.0]);
        at_wall.forward_vel = 36.0;
        at_wall.yaw = 0; // facing +Z into -Z normal wall
        let mut out = Vec::new();
        Redirect::generate(&at_wall, &mut out);
        assert_eq!(out.len(), 1);
        assert!(out[0].base_criteria(&at_wall));

        // 2. Proactive pre-wall activation using static wall at z=250 facing -Z (zone 992, 2).
        let walls = vec![wall_quad_z(250.0, -400.0, 400.0, -100.0, 500.0, -1.0)];
        obrrt_core::geo::insert_static_surfaces((992, 2), vec![], walls, vec![]);

        // Approaching at fv=24, 250u away, angled 55° off normal (inside ±65°): activates!
        let mut pre = st(992, 2, [0.0, 0.0, 0.0], ACT_WALKING);
        pre.forward_vel = 24.0;
        pre.yaw = (55.0f32 / 360.0 * 65536.0) as i16;
        out.clear();
        Redirect::generate(&pre, &mut out);
        assert_eq!(out.len(), 1, "proactive Redirect must fire at fv=24, 250u, 55°");
        assert!(out[0].base_criteria(&pre));

        // Slow walk (fv=10 < 20): must NOT fire!
        let mut slow = pre.clone();
        slow.forward_vel = 10.0;
        out.clear();
        Redirect::generate(&slow, &mut out);
        assert!(out.is_empty());

        // Facing 80° away from wall (> ±65°): must NOT fire!
        let mut angled_away = pre.clone();
        angled_away.yaw = (80.0f32 / 360.0 * 65536.0) as i16;
        out.clear();
        Redirect::generate(&angled_away, &mut out);
        assert!(out.is_empty());

        // Far from wall (z=-200 -> 450u > 350u): must NOT fire!
        let mut far = pre.clone();
        far.pos[2] = -200.0;
        out.clear();
        Redirect::generate(&far, &mut out);
        assert!(out.is_empty());

        // Overlay steers 55° pre-wall approach into the ±45° wall-kick cone and presses A on contact!
        let obj = {
            out.clear();
            Redirect::generate(&pre, &mut out);
            out.pop().unwrap()
        };
        let ov = obj.pad_overlay().unwrap();
        let (p_steer, k_steer) = ov.pad_keyed(&[pre.clone()], &[], GamePad::default());
        assert!(k_steer, "overlay should mark pre-wall cone-steering frame as key");
        assert!(p_steer.stick_x != 0 || p_steer.stick_y != 0, "overlay should steer into ±45° cone");

        let mut hit = pre.clone();
        hit.action = ACT_AIR_HIT_WALL;
        let (p_hit, k_hit) = ov.pad_keyed(&[hit], &[], GamePad::default());
        assert!(k_hit);
        assert_ne!(p_hit.button & A_BUTTON, 0);
    }

    #[test]
    fn redirect_phase0_to_contact_to_rebound_eta_strictly_decreases() {
        let walls = vec![wall_quad_z(250.0, -400.0, 400.0, -100.0, 500.0, -1.0)];
        obrrt_core::geo::insert_static_surfaces((992, 3), vec![], walls, vec![]);

        let mut s0 = st(992, 3, [0.0, 0.0, 0.0], ACT_WALKING);
        s0.forward_vel = 24.0;
        s0.yaw = (55.0f32 / 360.0 * 65536.0) as i16; // angled 55° off wall

        let mut out = Vec::new();
        Redirect::generate(&s0, &mut out);
        assert_eq!(out.len(), 1);
        let obj = &out[0];

        // Step 1: closer (z=140), aligned straight into wall (yaw=0), airborne at fv=34.
        let mut s1 = s0.clone();
        s1.pos = [0.0, 60.0, 140.0];
        s1.action = ACT_JUMP;
        s1.forward_vel = 34.0;
        s1.yaw = 0;

        // Step 2: contact frame (ACT_AIR_HIT_WALL).
        let mut s2 = s1.clone();
        s2.pos = [0.0, 80.0, 230.0];
        s2.action = ACT_AIR_HIT_WALL;

        // Step 3: wall kick frame (rebounding toward -Z at fv=34).
        let mut s3 = s2.clone();
        s3.pos = [0.0, 140.0, 200.0];
        s3.action = ACT_WALL_KICK_AIR;
        s3.forward_vel = 34.0;
        s3.yaw = i16::MIN;

        // Steps 4..6: 3 frames rebounding out along normal (-Z) -> Done on step 6!
        let mut s4 = s3.clone();
        s4.pos = [0.0, 190.0, 166.0];
        let mut s5 = s4.clone();
        s5.pos = [0.0, 230.0, 132.0];
        let mut s6 = s5.clone();
        s6.pos = [0.0, 260.0, 98.0];

        let (met, etas) = fold(obj.as_ref(), &[s0, s1, s2, s3, s4, s5, s6]);
        assert_eq!(met, Some(6), "{etas:?}");
        for w in etas[..6].windows(2) {
            assert!(w[1].frames() < w[0].frames(), "Redirect ETA not strictly decreasing: {etas:?}");
        }
        assert_eq!(etas[6], Eta::Done);
    }

    #[test]
    fn chain_proactive_corridor_and_corner_vs_isolated_and_convex_non_spam() {
        // 1. Corridor (x=0 facing +X, x=400 facing -X): activates proactively!
        let corridor = vec![
            wall_quad_x(0.0, -500.0, 500.0, -100.0, 800.0, 1.0),
            wall_quad_x(400.0, -500.0, 500.0, -100.0, 800.0, -1.0),
        ];
        obrrt_core::geo::insert_static_surfaces((993, 1), vec![], corridor, vec![]);
        let mid = st(993, 1, [150.0, 0.0, 0.0], ACT_WALKING);
        let mut out = Vec::new();
        Chain::generate(&mid, &mut out);
        assert_eq!(out.len(), CHAIN_GAINS.len(), "corridor must proactively emit Chain");

        // 2. Concave corner (x=0 facing +X, z=0 facing +Z): activates proactively!
        let concave = vec![
            wall_quad_x(0.0, 0.0, 600.0, -100.0, 800.0, 1.0),
            wall_quad_z(0.0, 0.0, 600.0, -100.0, 800.0, 1.0),
        ];
        obrrt_core::geo::insert_static_surfaces((993, 2), vec![], concave, vec![]);
        let in_corner = st(993, 2, [150.0, 0.0, 150.0], ACT_WALKING);
        out.clear();
        Chain::generate(&in_corner, &mut out);
        assert_eq!(out.len(), CHAIN_GAINS.len(), "concave corner must proactively emit Chain");

        // 3. Single isolated wall: must NOT spam Chain!
        let single = vec![wall_quad_x(0.0, -500.0, 500.0, -100.0, 800.0, 1.0)];
        obrrt_core::geo::insert_static_surfaces((993, 3), vec![], single, vec![]);
        let by_one = st(993, 3, [150.0, 0.0, 0.0], ACT_WALKING);
        out.clear();
        Chain::generate(&by_one, &mut out);
        assert!(out.is_empty(), "isolated single wall must not trigger proactive Chain");

        // 4. Convex exterior pillar corner (x=0 facing -X, z=0 facing -Z; Mario at (-150, 0, -150)): must NOT spam!
        let convex = vec![
            wall_quad_x(0.0, 0.0, 600.0, -100.0, 800.0, -1.0),
            wall_quad_z(0.0, 0.0, 600.0, -100.0, 800.0, -1.0),
        ];
        obrrt_core::geo::insert_static_surfaces((993, 4), vec![], convex, vec![]);
        let outside_pillar = st(993, 4, [-150.0, 0.0, -150.0], ACT_WALKING);
        out.clear();
        Chain::generate(&outside_pillar, &mut out);
        assert!(out.is_empty(), "convex outside corner must not trigger proactive Chain");
    }

    #[test]
    fn wallkick_climb_registers_done_for_bbh_upward_climb_landing_and_apex() {
        use obrrt_core::layout::LEVEL_BBH;

        // BBH 1F East-Wall climb (`L4A1`, y=0) with a higher 3F marker (`goal_y = 1400`):
        let s0 = st(LEVEL_BBH, 1, [1186.0, 0.0, 1158.0], ACT_WALKING);
        let climb = Climb {
            mode: Mode::WallKick,
            zone: (LEVEL_BBH as u16, 1),
            anchor: s0.pos,
            target: [1200.0, 1400.0, 1158.0],
            goal_y: 1400.0,
            marked: true,
            bound: None,
        };
        assert!(climb.pad_overlay().is_some(), "WallKick::Climb should provide kick_overlay()");

        // 1. Wall-kick climb landing on BBH 2F balcony (`y=819`, dy=+819 >= 120u, even though < 1400): Done!
        let mut s_jump = s0.clone();
        s_jump.pos = [1200.0, 120.0, 1158.0];
        s_jump.action = ACT_JUMP;
        let mut s_wk = s0.clone();
        s_wk.pos = [1160.0, 420.0, 1158.0];
        s_wk.vel[1] = 28.0;
        s_wk.action = ACT_WALL_KICK_AIR;
        let mut s_land_2f = s0.clone();
        s_land_2f.pos = [1050.0, 819.0, 1158.0];
        s_land_2f.floor_y = 819.0;
        s_land_2f.action = ACT_WALKING;
        let (met_2f, etas_2f) = fold(&climb, &[s0.clone(), s_jump.clone(), s_wk.clone(), s_land_2f]);
        assert_eq!(met_2f, Some(3), "BBH 2F wall-kick landing must register as Done: {etas_2f:?}");

        // 2. Wall-kick climb landing back on 1F (`dy = 0 < 120u`): must NOT register as Done!
        let mut s_back_1f = s0.clone();
        s_back_1f.pos = [1100.0, 0.0, 1158.0];
        let (met_1f, _) = fold(&climb, &[s0.clone(), s_jump.clone(), s_wk.clone(), s_back_1f]);
        assert_eq!(met_1f, None, "falling back to start floor must NOT count as met");

        // 3. Clean high upward wall-kick capturing apex (`dy = +420u >= 250u`, past apex `vy = -20`): Done!
        let mut s_apex = s_wk.clone();
        s_apex.pos = [1120.0, 460.0, 1158.0];
        s_apex.vel[1] = -20.0;
        let (met_apex, etas_apex) = fold(&climb, &[s0, s_jump, s_wk, s_apex]);
        assert_eq!(met_apex, Some(3), "high upward wall-kick apex must register as Done: {etas_apex:?}");
    }

    #[test]
    fn bound_wallkick_climb_targets_bound_box_and_ignores_random_off_target_walls() {
        use obrrt_core::layout::LEVEL_BBH;
        use obrrt_core::target::TargetVolume;

        // BBH 1F -> East 2F balcony target box (`x=1480..1700, y=819..940, z=1050..1300`).
        let vol = TargetVolume::Box {
            min: [1480.0, 819.0, 1050.0],
            max: [1700.0, 940.0, 1300.0],
        }
        .explicit()
        .unwrap();
        let s0 = st(LEVEL_BBH, 1, [1186.0, 0.0, 1158.0], ACT_WALKING);
        let climb = Climb::bound(&s0, vol, 24.0).expect("Climb::bound must construct from 1F");
        assert_eq!(climb.kind(), "WallKick::Climb");
        assert_eq!(climb.obj_weight(&s0), 24.0);
        assert!(climb.key().contains("bound"));
        assert!(climb.base_criteria(&s0));

        // Steer target aims straight at the bound Box's `(x, z)` and above its floor `goal_y`.
        let steer = climb.steer_target(&s0).unwrap();
        assert!((steer[0] - 1590.0).abs() < 1.0 && (steer[2] - 1175.0).abs() < 1.0);
        assert!(steer[1] > 900.0);

        // Moving closer to the bound wall strictly reduces ETA.
        let mut s_near_wall = s0.clone();
        s_near_wall.pos = [1500.0, 0.0, 1175.0];
        let e_far = climb.eta(&s0, &s0, &mut Mem::default()).frames();
        let e_near = climb.eta(&s_near_wall, &s0, &mut Mem::default()).frames();
        assert!(e_near < e_far, "moving toward bound wall must lower ETA: {e_near} vs {e_far}");

        // Climbing a random opposite wall (`x = -200`, far from bound Box at `x = 1590`) must NOT register Done!
        let mut s_jump = s0.clone();
        s_jump.action = ACT_JUMP;
        let mut s_wk = s0.clone();
        s_wk.pos = [-180.0, 420.0, 1158.0];
        s_wk.action = ACT_WALL_KICK_AIR;
        let mut s_wrong_2f = s0.clone();
        s_wrong_2f.pos = [-200.0, 880.0, 1158.0];
        s_wrong_2f.floor_y = 880.0;
        s_wrong_2f.action = ACT_WALKING;
        let (met_wrong, _) = fold(&climb, &[s0.clone(), s_jump.clone(), s_wk.clone(), s_wrong_2f]);
        assert_eq!(met_wrong, None, "climbing an unrelated wall far from the bound box must NOT count as met");

        // Wall-kick landing inside the bound Box (`[1588, 879, 1175]`): registers Done immediately!
        let mut s_right_2f = s0.clone();
        s_right_2f.pos = [1588.0, 879.0, 1175.0];
        s_right_2f.floor_y = 879.0;
        s_right_2f.action = ACT_WALKING;
        let (met_right, _) = fold(&climb, &[s0, s_jump, s_wk, s_right_2f.clone()]);
        assert_eq!(met_right, Some(3), "landing in the bound box after a wall kick must register Done");

        // Once already inside the bound Box, base_criteria returns false (no redundant rollouts).
        assert!(!climb.base_criteria(&s_right_2f));
    }
}
