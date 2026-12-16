//! `Tech::VcutmBasementSblj` (`vcutmsblj`): pure SM64 decomp physics directive for
//! entering Castle Basement (`L6 A3`) through the **undrained** Basement Moat Door
//! (`(3235, -511, -2950)`, `y = -511 < water_level = -81`) via Vanish Cap Under the Moat
//! (`L18 A1`) SBLJ `slideVel` conservation + Parallel Universe dry-moat 2-hop entry.
//!
//! Works identically on **US and JP** ROMs (zero hardcoded replay inputs):
//!
//! 1. **Phase 1 (`L18 A1` VCutM — `vcutm-sblj`)**:
//!    - Approach the SE rising platform corner `(1287.7, y, -6503.0)` (`oVelY = +10/f`).
//!    - Crouch-slide + BLJ facing `yaw = -1036` into the SE corner stall; unbuffered 2-frame
//!      `A+Z` / `Z` re-jumps climb `x1.498` per 2f to `|fv| ∈ [950k, 1.35M]` (`~1.112M`).
//!    - Settle `ACT_LONG_JUMP_LAND` (6f neutral stick), then turn in `ACT_WALKING` (handling
//!      4f `ACT_FREEFALL_LAND` rises with neutral stick) to diagonal `yaw = -24576` (`-135°`).
//!    - `ACT_WALKING` writes `m->slideVelX/Z ≈ (+786k, +786k)` and hops `(+12 PU, +12 PU)`
//!      off the PU elevator into the VCutM void/water warp -> arrives in Castle Grounds
//!      (`L16 A1`) with `stored_speed = hypot(slideVelX, slideVelZ) ≈ 1.11M` intact!
//!
//! 2. **Phase 2 (`L16 A1` Castle Grounds — `grounds-pu-door`)**:
//!    - **2A (Underwater bank Z-exit)**: Swim from VCutM exit `(-3799, -1201, -5804)` up
//!      the shallow NW moat bank `(-5130, -145, -6055)` until `pos.y >= water_level - 80`
//!      (`-161`). On exiting water onto the bank, press `Z_TRIG` -> `ACT_CROUCH_SLIDE` ->
//!      `update_sliding` restores `slideVelX/Z` straight into `forwardVel ≈ -1.11M` and
//!      launches Mario onto dry PU ground `(+4 PU, +4 PU)` (`water_level == -11000` in PUs!).
//!    - **2B (Analytical Isosceles-Triangle PU Hop)**: Standing on PU1 `P1` at speed `s1`:
//!      Each `ACT_FREEFALL_LAND` friction frame multiplies `s1 *= 0.98`, and `ACT_JUMP`
//!      sets `s2 = 0.8 * s1`, so 1 air Q-step AND 1 ground Q-step both have radius
//!      `R = 0.25 * s2 = 0.20 * s1`. We solve the exact circle-circle intersection
//!      `P2` at distance `R` from BOTH `P1` and `DOOR = (3235, -511, -2950)` whose
//!      wrapped Main-Universe coordinate `(wrap_pu(P2.x), wrap_pu(P2.z))` lies on dry
//!      moat floor `y = -511.0`, turn to `jump_yaw(P1 -> P2)`, and jump onto dry PU2!
//!    - **2C (1-Frame Q-Step Into Undrained Basement Moat Door)**: Standing on dry PU2
//!      at `y = -511.0`, settle `ACT_JUMP_LAND` (4f neutral stick), turn in `ACT_WALKING`
//!      to exact `door_yaw(P2 -> DOOR)` -> 1 ground Q-step lands Mario in Main Universe
//!      `(3235, -511, -2950)` in grounded `ACT_DECELERATING` -> next frame
//!      `mario_process_interactions` fires `ACT_PULLING_DOOR` (`0x1321`) BEFORE water
//!      plunge -> warps directly into **Basement `L6 A3`**!

use std::sync::{Arc, OnceLock};

use obrrt_core::buttons::{A_BUTTON, B_BUTTON, Z_TRIG};
use obrrt_core::layout::{
    ACT_FLAG_AIR, ACT_FLAG_SWIMMING, LEVEL_CASTLE, LEVEL_CASTLE_GROUNDS, LEVEL_VCUTM,
};
use obrrt_core::{DenseKeep, Eta, GaBudget, GamePad, Mem, Objective, PadOverlay, Precision, St};

use super::blj::{self, ACT_CROUCH_SLIDE, ACT_LONG_JUMP, ACT_LONG_JUMP_LAND, long_jumping};

const BASEMENT_AREA: u8 = 3;
const SAVE_FLAG_MOAT_DRAINED: u32 = 0x0200;

const ACT_IDLE: u32 = 0x0C40_0201;
const ACT_WALKING: u32 = 0x0400_0440;
const ACT_BRAKING: u32 = 0x0400_0445;
const ACT_DECELERATING: u32 = 0x0400_044A;
const ACT_JUMP_LAND: u32 = 0x0400_0470;
const ACT_FREEFALL_LAND: u32 = 0x0400_0471;
const ACT_JUMP_LAND_STOP: u32 = 0x0C00_0230;
const ACT_DOUBLE_JUMP_LAND_STOP: u32 = 0x0C00_0231;
const ACT_FREEFALL_LAND_STOP: u32 = 0x0C00_0232;
const ACT_LONG_JUMP_LAND_STOP: u32 = 0x0800_023B;
const ACT_WATER_PLUNGE: u32 = 0x3000_22C2;
const ACT_BREASTSTROKE: u32 = 0x3000_24D0;
const ACT_SWIMMING_END: u32 = 0x3000_24D1;
const ACT_FLUTTER_KICK: u32 = 0x3000_24D2;
const ACT_WATER_PUNCH: u32 = 0x3000_24E1;
const ACT_PULLING_DOOR: u32 = 0x0000_1321;

fn is_land_stop(act: u32) -> bool {
    matches!(
        act,
        ACT_JUMP_LAND_STOP
            | ACT_DOUBLE_JUMP_LAND_STOP
            | ACT_FREEFALL_LAND_STOP
            | ACT_LONG_JUMP_LAND_STOP
    )
}

/// Deep underwater waypoint west of the VCutM exit (under the +25 u/f +Z moat current),
/// leading directly into the steep 68° NW underwater bank where `ACT_WATER_PUNCH` climbs
/// past SM64's `water_level - 80` (`-161`) swim clamp.
const DEEP_SWIM_WP: [f32; 3] = [-4720.0, -960.0, -5825.0];
const DEEP_SLOPE_ENTRY: [f32; 3] = [-4890.0, -940.0, -5825.0];

/// True when `slideVel` has >= 500k speed AND points tightly along the `(+X, +Z)` diagonal
/// (`|slideVelX - slideVelZ| < 12_000`, as produced by exact `SE_EXIT_YAW = -24576`), so
/// `PU=(+1,+1) -> PU=(+4,+4)` lands on wide-open flat lawn `(x≈3200..3900, z≈1300..1600, y=-70)`
/// instead of bonking the eastern hillside wall.
pub fn has_diagonal_stored_speed(s: &St) -> bool {
    s.stored_speed() >= STORED_SPEED_MIN
        && s.slide_vel[0] >= 350_000.0
        && s.slide_vel[1] >= 350_000.0
        && (s.slide_vel[0] - s.slide_vel[1]).abs() < 12_000.0
}

/// VCutM SE rising platform setup point & corner wall stall.
pub const SE_SETUP: [f32; 3] = [1365.0, -1770.0, -5970.0];
pub const SE_STALL: [f32; 3] = [1287.7, -1400.0, -6503.0];
/// Facing yaw for the SE corner rising-platform BLJ.
pub const SE_BLJ_YAW: i32 = -1036;
/// Diagonal facing yaw (`-135°`) so `-yaw` launches `(+12 PU, +12 PU)` off the elevator.
pub const SE_EXIT_YAW: i32 = -24576;
/// Minimum SBLJ speed before settling and turning to `SE_EXIT_YAW`.
/// Must be >= 1,085,000 so `0.25 * (spd / sqrt(2))` lands near `3.00` PUs (`196,608u`)
/// for `PU=(+1,+1) -> PU=(+4,+4)` dry flat lawn in Castle Grounds!
pub const SBLJ_MIN_SPEED: f32 = 1_085_000.0;
/// Upper edge of the `3.00`-PU sweet spot (`[1_085_000, 1_135_000]`).
const SBLJ_MAX_SPEED: f32 = 1_135_000.0;
/// Optimal SBLJ speed (`12 * 65536 * sqrt(2) ≈ 1_112_183`).
pub const SBLJ_TARGET_SPEED: f32 = 1_112_350.0;
/// Minimum conserved `slideVel` magnitude required to bridge `L18 -> L16 -> L6 A3`.
pub const STORED_SPEED_MIN: f32 = 500_000.0;

/// Shallow NW moat bank in `L16 A1` where swimming up reaches `pos.y >= water_level - 80`.
pub const BANK_EXIT: [f32; 3] = [-5130.0, -145.0, -6055.0];
/// Undrained Basement Moat Door hitbox center in `L16 A1`.
pub const BASEMENT_DOOR: [f32; 3] = [3235.0, -511.0, -2950.0];
const PU_SIZE: f32 = 65536.0;
const WALK_TURN_CAP: i32 = 0x800;

fn grounds_floors() -> Option<&'static [obrrt_core::geo::Tri]> {
    static FLOORS: OnceLock<Arc<[obrrt_core::geo::Tri]>> = OnceLock::new();
    if let Some(tris) = FLOORS.get() {
        return Some(tris.as_ref());
    }
    obrrt_core::geo::want_static_floors();
    let tris = obrrt_core::geo::static_floors((LEVEL_CASTLE_GROUNDS as u16, 1))?;
    let _ = FLOORS.set(tris);
    FLOORS.get().map(|t| t.as_ref())
}

pub fn wrap_pu(v: f32) -> f32 {
    v - (v / PU_SIZE).round() * PU_SIZE
}

fn wrap_s16(d: i32) -> i32 {
    (d as i16) as i32
}

fn yaw_to(a: [f32; 3], b: [f32; 3]) -> i32 {
    ((b[0] - a[0]).atan2(b[2] - a[2]) * 32768.0 / std::f32::consts::PI).round() as i32
}

/// Facing yaw so negative forward velocity (`-fv`) travels from `from` to `to`.
pub fn backward_yaw(from: [f32; 3], to: [f32; 3]) -> i32 {
    ((from[0] - to[0]).atan2(from[2] - to[2]) * 32768.0 / std::f32::consts::PI).round() as i32
}

fn stick_tilt(s: &St, yaw: i32, tilt: f32) -> (i8, i8) {
    let rel = (yaw - s.cam_yaw as i32) as f32 * std::f32::consts::TAU / 65536.0;
    let t = tilt - 6.0;
    let raw = |v: f32| {
        if v.abs() < 0.5 {
            0
        } else {
            (v + 6.0 * v.signum()).round().clamp(-127.0, 127.0) as i8
        }
    };
    (raw(t * rel.sin()), raw(-t * rel.cos()))
}

fn stick_along(s: &St, yaw: i32) -> (i8, i8) {
    stick_tilt(s, yaw, 127.0)
}

/// High-precision stick angle solver for PU-radius (~208k) Q-steps where a single
/// 16-unit SM64 trig LUT tick shifts landing position by ~320u. Searches integer
/// stick coordinates across multiple radii so `atan2s(-sy, sx) + cam_yaw` matches
/// `yaw` to within `< 6` s16 units (< 120u miss at 208k radius!).
fn stick_exact_yaw(s: &St, yaw: i32) -> (i8, i8) {
    let want = wrap_s16(yaw - s.cam_yaw as i32);
    let mut best = stick_along(s, yaw);
    let mut best_err = i32::MAX;
    for &r in &[127.0_f32, 112.0, 96.0, 82.0, 70.0] {
        let (bx, by) = stick_tilt(s, yaw, r);
        for dx in -2i8..=2 {
            for dy in -2i8..=2 {
                let x = bx.saturating_add(dx);
                let y = by.saturating_add(dy);
                // SM64 deadzone subtraction (radius 6) before atan2s.
                let ax = if x > 6 { (x - 6) as f32 } else if x < -6 { (x + 6) as f32 } else { 0.0 };
                let ay = if y > 6 { (y - 6) as f32 } else if y < -6 { (y + 6) as f32 } else { 0.0 };
                if ax * ax + ay * ay < 100.0 {
                    continue;
                }
                let got = (ax.atan2(-ay) * 32768.0 / std::f32::consts::PI).round() as i32;
                let err = wrap_s16(got - want).abs();
                if err < best_err {
                    best_err = err;
                    best = (x, y);
                }
            }
        }
    }
    best
}

/// Exact SM64 Mario-relative swimming pad (`mario_actions_submerged.c`) using the 28 u/f
/// `hold_a` breaststroke cadence (`moves/modes.rs::hold_a`), which beats Castle Grounds'
/// `+25 u/f` `+Z` moat current:
/// - `stickX`: right (`> 0`) turns yaw down (`targetYawVel = -10 * stickX`), Mario-relative.
/// - `stickY`: down (`< 0`) pitches nose UP (`targetPitch = -252 * stickY`), up (`> 0`) dives.
fn swim_pad(s: &St, target: [f32; 3], frame: usize) -> GamePad {
    let dx = target[0] - s.pos[0];
    let dz = target[2] - s.pos[2];
    let hd = dx.hypot(dz).max(1.0);
    let dy = target[1] - s.pos[1];
    let desired_pitch = ((dy.atan2(hd) * 32768.0 / std::f32::consts::PI).round() as i32)
        .clamp(-0x3F00, 0x3F00);
    let sy = (-(desired_pitch as f32) / 252.0).clamp(-56.0, 64.0);
    let yaw_err = wrap_s16(yaw_to(s.pos, target) - s.yaw as i32);
    let sx = if hd < 20.0 { 0.0 } else { (-(yaw_err as f32) / 30.0).clamp(-64.0, 64.0) };
    let raw = |v: f32| {
        if v.abs() < 0.5 {
            0
        } else {
            (v * 2.0).round().clamp(-127.0, 127.0) as i8
        }
    };
    // Exact 28 u/f breaststroke cadence: release A during BREASTSTROKE/FLUTTER_KICK,
    // hold A through SWIMMING_END, and pulse A on idle only once turned within 50°!
    let a = match s.action {
        ACT_BREASTSTROKE | ACT_FLUTTER_KICK => false,
        ACT_SWIMMING_END => true,
        _ => frame % 2 == 0 && yaw_err.unsigned_abs() < 0x2400,
    };
    GamePad::new(if a { A_BUTTON } else { 0 }, raw(sx), raw(sy))
}

/// Analytical solution for the 2-hop Parallel Universe transfer:
/// `P1 (dry PU1) --[ACT_JUMP, 1 Q-step]--> P2 (dry PU2 at y = -511) --[ACT_WALKING, 1 Q-step]--> DOOR`.
#[derive(Debug, Clone, Copy)]
pub struct PuHopPlan {
    /// Number of `0.98x` landing-friction frames to take on PU1 before turning/jumping.
    pub friction_frames: u32,
    /// Post-friction speed on PU1 before `ACT_JUMP`.
    pub speed_pu1: f32,
    /// Intermediate dry PU2 landing coordinate `(x, -511.0, z)`.
    pub pu2: [f32; 3],
    /// Facing yaw on PU1 for the 1-Q-step `ACT_JUMP` onto `pu2`.
    pub jump_yaw: i32,
    /// Facing yaw on PU2 for the 1-Q-step `ACT_WALKING` entry into `BASEMENT_DOOR`.
    pub door_yaw: i32,
    /// Predicted horizontal miss at `BASEMENT_DOOR` after quantized SM64 trig (units).
    pub door_miss: f32,
}

/// Solves for the best 2-hop isosceles-triangle PU path from `pos` at speed `speed = |fv|`.
/// Uses real Castle Grounds static floor triangles when loaded (falling back to the
/// known moat basin bounds in headless unit tests).
pub fn solve_pu_hop(
    pos: [f32; 3],
    speed: f32,
    floors: Option<&[obrrt_core::geo::Tri]>,
) -> Option<PuHopPlan> {
    if speed < STORED_SPEED_MIN {
        return None;
    }
    let dx = BASEMENT_DOOR[0] - pos[0];
    let dz = BASEMENT_DOOR[2] - pos[2];
    let d = dx.hypot(dz);
    if d < 10_000.0 {
        return None;
    }
    let mx = 0.5 * (pos[0] + BASEMENT_DOOR[0]);
    let mz = 0.5 * (pos[2] + BASEMENT_DOOR[2]);
    let ux = -dz / d;
    let uz = dx / d;
    let half_d = 0.5 * d;

    let mut best: Option<(f32, PuHopPlan)> = None;
    // ACT_FREEFALL_LAND / ACT_JUMP_LAND provides at most 3 frames of 0.98x landing friction
    // before transitioning to ACT_*_LAND_STOP on frame 4.
    for k in 0..=3u32 {
        let s1 = speed * 0.98_f32.powi(k as i32);
        let s2 = 0.8 * s1;
        let r = 0.25 * s2;
        if r <= half_d + 50.0 {
            continue;
        }
        let h = (r * r - half_d * half_d).sqrt();
        for sign in [-1.0_f32, 1.0_f32] {
            let p2x = mx + sign * h * ux;
            let p2z = mz + sign * h * uz;
            // Must remain in a Parallel Universe so water_level == -11000 (dry!).
            if p2x.abs() <= 8192.0 && p2z.abs() <= 8192.0 {
                continue;
            }
            let wx = wrap_pu(p2x);
            let wz = wrap_pu(p2z);
            if wx.abs() >= 8000.0 || wz.abs() >= 8000.0 {
                continue;
            }
            // Check wrapped Main-Universe coordinate lands on the y = -511.0 moat floor.
            let floor_ok = match floors {
                Some(tris) => obrrt_core::geo::floor_below(tris, wx, wz, -400.0)
                    .is_some_and(|fy| (-530.0..=-490.0).contains(&fy)),
                None => (1500.0..=3800.0).contains(&wx) && (-3500.0..=-500.0).contains(&wz),
            };
            if !floor_ok {
                continue;
            }
            let raw_jump = backward_yaw(pos, [p2x, -511.0, p2z]);
            // Search neighboring SM64 4096-entry trig LUT ticks (step 16 = 0.088°, ~320u at 208k)
            // so quantized 1-Q-step jump + 1-Q-step walk nails BASEMENT_DOOR within < 100u!
            let base_qj = ((raw_jump as u16) & !15) as i32;
            for dj in [-16i32, 0, 16] {
                let qj = (base_qj + dj) as i16;
                let rj = (qj as f32) * std::f32::consts::TAU / 65536.0;
                let p2_sim = [pos[0] - r * rj.sin(), -511.0, pos[2] - r * rj.cos()];
                let (wx_s, wz_s) = (wrap_pu(p2_sim[0]), wrap_pu(p2_sim[2]));
                let sim_ok = match floors {
                    Some(tris) => obrrt_core::geo::floor_below(tris, wx_s, wz_s, -400.0)
                        .is_some_and(|fy| (-530.0..=-490.0).contains(&fy)),
                    None => (1500.0..=3800.0).contains(&wx_s) && (-3500.0..=-500.0).contains(&wz_s),
                };
                if !sim_ok {
                    continue;
                }
                let raw_door = backward_yaw(p2_sim, BASEMENT_DOOR);
                let base_qd = ((raw_door as u16) & !15) as i32;
                for dd in [-16i32, 0, 16] {
                    let qd = (base_qd + dd) as i16;
                    let rd = (qd as f32) * std::f32::consts::TAU / 65536.0;
                    let d_sim_x = p2_sim[0] - r * rd.sin();
                    let d_sim_z = p2_sim[2] - r * rd.cos();
                    let door_miss = (d_sim_x - BASEMENT_DOOR[0]).hypot(d_sim_z - BASEMENT_DOOR[2]);

                    let score = door_miss + 15.0 * k as f32;
                    let plan = PuHopPlan {
                        friction_frames: k,
                        speed_pu1: s1,
                        pu2: p2_sim,
                        jump_yaw: qj as i32,
                        door_yaw: qd as i32,
                        door_miss,
                    };
                    if best.is_none_or(|(bs, _)| score < bs) {
                        best = Some((score, plan));
                    }
                }
            }
        }
    }
    best.map(|(_, p)| p)
}

#[derive(Clone, Copy, PartialEq, Eq)]
enum Phase {
    /// `L18 A1`: SE rising platform SBLJ -> `slideVel` storage -> pit exit to `L16 A1`.
    VcutmSblj,
    /// `L16 A1`: Underwater bank Z-exit -> dry PU1 -> dry PU2 (`y=-511`) -> undrained Moat Door -> `L6 A3`.
    GroundsPuDoor,
}

pub struct VcutmBasementSblj {
    phase: Phase,
}

impl VcutmBasementSblj {
    pub fn generate(b: &St, out: &mut Vec<Arc<dyn Objective>>) {
        // Only needed while the castle moat is still undrained.
        if b.save_flags & SAVE_FLAG_MOAT_DRAINED != 0 {
            return;
        }
        if b.level as u32 == LEVEL_VCUTM && b.area == 1 && b.controllable() && !b.holding {
            obrrt_core::geo::want_static_floors();
            out.push(Arc::new(VcutmBasementSblj { phase: Phase::VcutmSblj }));
        } else if b.level as u32 == LEVEL_CASTLE_GROUNDS
            && b.area == 1
            && b.controllable()
            && !b.holding
            && (b.stored_speed() >= STORED_SPEED_MIN
                || b.forward_vel.abs() >= 200_000.0)
        {
            obrrt_core::geo::want_static_floors();
            out.push(Arc::new(VcutmBasementSblj { phase: Phase::GroundsPuDoor }));
        }
    }

    fn vcutm_overlay() -> PadOverlay {
        PadOverlay::keyed(move |traj, played, genome| {
            let Some(s) = traj.last() else {
                return (genome, false);
            };
            if s.level as u32 != LEVEL_VCUTM {
                return (GamePad::new(0, 0, 0), false);
            }
            let held_a = played.last().is_some_and(|p| p.button & A_BUTTON != 0);
            let held_z = played.last().is_some_and(|p| p.button & Z_TRIG != 0);
            let spd = -s.forward_vel;

            // Already launched into PU / void plunge with conserved slideVel: ride the warp!
            if s.in_pu() && s.stored_speed() >= STORED_SPEED_MIN {
                if s.action == ACT_WATER_PLUNGE || s.action & ACT_FLAG_SWIMMING != 0 {
                    return (GamePad::new(0, 0, 0), false);
                }
                // Step straight off the PU elevator edge into the void.
                let (x, y) = stick_along(s, SE_EXIT_YAW);
                return (GamePad::new(0, x, y), false);
            }

            // Stage 1C: Target speed reached (>= 1,085k)! Trim any overshoot (> 1,135k) right into
            // the 3-PU sweet spot [1,085k..1,135k], turn to exact SE_EXIT_YAW (-24576), and drop
            // into the void (preserving slideVel = (+786k, +786k), |vx - vz| < 12k)!
            if spd >= SBLJ_MIN_SPEED {
                if s.action == ACT_LONG_JUMP_LAND {
                    // sLongJumpLandAction.numFrames == 6: on action_timer >= 5, SM64 transitions
                    // to ACT_LONG_JUMP_LAND_STOP on THIS SAME FRAME -> non-zero stick (no Z) enters
                    // ACT_WALKING with 100% speed preserved!
                    if s.action_timer < 5 {
                        // If speed overshot 1,135k:
                        // - If 0.8x (one ACT_JUMP) would still exceed 1,125k (e.g. > 1,406k), or if
                        //   spd is in (1,135k..1,280k] (reachable by 0.98^k alone), apply 0.98x
                        //   landing friction by tilting stick (without Z, so no BLJ).
                        let need_fric = (spd > SBLJ_MAX_SPEED && spd <= 1_280_000.0)
                            || (spd * 0.8 > 1_125_000.0);
                        if need_fric {
                            let (x, y) = stick_along(s, SE_EXIT_YAW);
                            return (GamePad::new(0, x, y), false);
                        }
                        return (GamePad::new(Z_TRIG, 0, 0), false);
                    }
                    let (x, y) = stick_along(s, SE_EXIT_YAW);
                    return (GamePad::new(0, x, y), true);
                }
                if matches!(s.action, ACT_FREEFALL_LAND | ACT_JUMP_LAND) {
                    // numFrames == 4: on action_timer >= 3, SM64 executes ACT_*_LAND_STOP on THIS
                    // SAME FRAME -> non-zero stick enters ACT_WALKING with 100% speed preserved!
                    if s.action_timer < 3 {
                        if spd > SBLJ_MAX_SPEED {
                            let (x, y) = stick_along(s, SE_EXIT_YAW);
                            return (GamePad::new(0, x, y), false);
                        }
                        return (GamePad::new(0, 0, 0), false);
                    }
                    let (x, y) = stick_along(s, SE_EXIT_YAW);
                    return (GamePad::new(0, x, y), false);
                }
                if is_land_stop(s.action)
                    || matches!(s.action, ACT_WALKING | ACT_DECELERATING | ACT_BRAKING)
                {
                    // Overshot > 1,240k (e.g. 1.42M from a 948k * 1.5x BLJ)? While still on the
                    // elevator (or before void drop), press A_BUTTON (ACT_JUMP, fv *= 0.8) so speed
                    // drops cleanly into the [1,085k..1,135k] 3-PU band!
                    if !is_land_stop(s.action) && spd > 1_240_000.0 && !held_a {
                        let (x, y) = stick_along(s, SE_EXIT_YAW);
                        return (GamePad::new(A_BUTTON, x, y), true);
                    }
                    // Already snapped to exact SE_EXIT_YAW (-24576) with tightly diagonal slideVel,
                    // and the rising elevator has moved past Mario (floor_y < pos.y - 200): press
                    // A_BUTTON to drop immediately into the void while preserving slideVel!
                    let diff = wrap_s16(SE_EXIT_YAW - s.yaw as i32);
                    if !is_land_stop(s.action)
                        && diff.abs() <= 0x100
                        && has_diagonal_stored_speed(s)
                        && s.floor_y < s.pos[1] - 200.0
                        && !held_a
                    {
                        return (GamePad::new(A_BUTTON, 0, 0), true);
                    }
                    // CRITICAL: On ACT_*_LAND_STOP (0x0C000232 / 0x0800023B), a non-zero stick
                    // cancels directly into ACT_WALKING preserving 100% speed; neutral stick would
                    // run landing_step() and zero forwardVel immediately!
                    // Tight GA polish (±63 yaw units ≈ ±0.35°) around exact SE_EXIT_YAW (-24576)
                    // so slideVel stays tightly diagonal (|vx - vz| < 12k) for PU=(+1,+1) -> (+4,+4)!
                    let target = if !is_land_stop(s.action) && diff.abs() <= WALK_TURN_CAP {
                        SE_EXIT_YAW + (genome.stick_x as i32) / 2
                    } else {
                        SE_EXIT_YAW
                    };
                    let (x, y) = stick_along(s, target);
                    return (GamePad::new(0, x, y), diff.abs() <= WALK_TURN_CAP);
                }
                return (GamePad::new(0, 0, 0), false);
            }

            // Stage 1B: Active BLJ chain on SE rising platform!
            if s.action == ACT_LONG_JUMP_LAND && s.forward_vel < 0.0 {
                if !held_a {
                    // Key frame: press Z+A with stick aimed backward (GA fine-steers into SE corner).
                    let back = stick_along(s, SE_BLJ_YAW + 0x8000);
                    let (sx, sy) = if spd < 300.0 && (genome.stick_x != 0 || genome.stick_y != 0) {
                        (genome.stick_x, genome.stick_y)
                    } else {
                        back
                    };
                    return (GamePad::new(Z_TRIG | A_BUTTON, sx, sy), true);
                }
                return (GamePad::new(Z_TRIG, 0, 0), false);
            }
            if s.action == ACT_LONG_JUMP {
                let (x, y) = stick_along(s, yaw_to(s.pos, SE_STALL));
                return (GamePad::new(Z_TRIG, x, y), false);
            }
            if s.action == ACT_CROUCH_SLIDE {
                let (x, y) = stick_along(s, yaw_to(s.pos, SE_STALL));
                return (GamePad::new(Z_TRIG | if held_a { 0 } else { A_BUTTON }, x, y), true);
            }

            // Stage 1A: Navigate to SE rising platform and initiate crouch-slide facing SE_BLJ_YAW.
            let near_se = s.hdist(SE_SETUP) < 350.0 && s.pos[1] < -600.0 && s.pos[1] > -2100.0;
            if near_se && s.action & ACT_FLAG_AIR == 0 {
                let lined = wrap_s16(s.yaw as i32 - SE_BLJ_YAW).abs() < 0x1000;
                if lined && s.action == ACT_WALKING && s.forward_vel >= 10.5 && !held_z {
                    let (x, y) = stick_along(s, SE_BLJ_YAW);
                    return (GamePad::new(Z_TRIG, x, y), true);
                }
                if !lined && s.action != ACT_IDLE && s.forward_vel > 4.0 {
                    return (GamePad::new(0, 0, 0), false);
                }
                let (x, y) = stick_along(s, SE_BLJ_YAW);
                return (GamePad::new(0, x, y), false);
            }

            // Still approaching SE rising platform from VCutM spawn: let GA navigate/drop cleanly.
            (genome, false)
        })
    }

    fn grounds_overlay() -> PadOverlay {
        PadOverlay::keyed(move |traj, played, genome| {
            let Some(s) = traj.last() else {
                return (genome, false);
            };
            if s.level as u32 != LEVEL_CASTLE_GROUNDS {
                return (GamePad::new(0, 0, 0), false);
            }
            let held_a = played.last().is_some_and(|p| p.button & A_BUTTON != 0);
            let held_z = played.last().is_some_and(|p| p.button & Z_TRIG != 0);

            // Already opening the door or back in Main Universe right in front of the door: neutral!
            if s.action == ACT_PULLING_DOOR
                || (!s.in_pu()
                    && s.action & ACT_FLAG_SWIMMING == 0
                    && s.dist(BASEMENT_DOOR) < 300.0)
            {
                return (GamePad::new(0, 0, 0), false);
            }

            // Stage 2C: On dry PU2 (y ≈ -511.0) within 1 Q-step of BASEMENT_DOOR -> settle, turn, enter!
            if s.in_pu()
                && (-545.0..=-475.0).contains(&s.pos[1])
                && s.forward_vel.abs() >= 200_000.0
                && (s.hdist(BASEMENT_DOOR) - 0.25 * s.forward_vel.abs()).abs() < 12_000.0
            {
                let raw_d_yaw = backward_yaw(s.pos, BASEMENT_DOOR);
                // SM64's 4096-entry trig LUT indexes by (yaw as u16) >> 4 (floor, not round!).
                // Round to nearest LUT tick and aim at the center (+8) of that tick so stick
                // quantization never falls 1 tick below and misses BASEMENT_DOOR by ~300u!
                let d_yaw = wrap_s16((((raw_d_yaw + 8) as u16) & !15).wrapping_add(8) as i32);
                if matches!(s.action, ACT_JUMP_LAND | ACT_FREEFALL_LAND) {
                    // numFrames == 4: on action_timer >= 3, SM64 transitions to ACT_*_LAND_STOP on
                    // THIS SAME FRAME, so we MUST emit non-zero stick to enter ACT_WALKING with
                    // 100% speed preserved (zero friction!). While action_timer < 3, tilt only if
                    // we need 0.98x friction to shrink Q-step radius to dist(pos, BASEMENT_DOOR).
                    if s.action_timer >= 3 {
                        let (x, y) = stick_along(s, d_yaw);
                        return (GamePad::new(0, x, y), true);
                    }
                    let need_r = s.hdist(BASEMENT_DOOR);
                    let cur_r = 0.25 * s.forward_vel.abs();
                    if cur_r > need_r * 1.015 {
                        let (x, y) = stick_along(s, d_yaw);
                        return (GamePad::new(0, x, y), false);
                    }
                    return (GamePad::new(0, 0, 0), false);
                }
                if is_land_stop(s.action)
                    || matches!(s.action, ACT_WALKING | ACT_DECELERATING | ACT_BRAKING)
                {
                    let diff = wrap_s16(d_yaw - s.yaw as i32);
                    // Once already snapped onto exact door_yaw in ACT_WALKING, neutral stick enters
                    // ACT_DECELERATING and takes 1 clean Q-step straight onto BASEMENT_DOOR!
                    if !is_land_stop(s.action) && diff.abs() <= 0x20 {
                        return (GamePad::new(0, 0, 0), true);
                    }
                    // On ACT_*_LAND_STOP, non-zero stick immediately cancels into ACT_WALKING
                    // preserving 100% forwardVel (neutral stick would zero forwardVel!).
                    // On final snap frame (|diff| <= 0x800), allow tiny GA polish (±63 yaw units).
                    let target = if !is_land_stop(s.action) && diff.abs() <= WALK_TURN_CAP {
                        d_yaw + (genome.stick_x as i32) / 2
                    } else {
                        d_yaw
                    };
                    let (x, y) = if diff.abs() <= WALK_TURN_CAP {
                        stick_exact_yaw(s, target)
                    } else {
                        stick_along(s, target)
                    };
                    return (GamePad::new(0, x, y), diff.abs() <= WALK_TURN_CAP);
                }
                return (GamePad::new(0, 0, 0), false);
            }

            // Stage 2B: In PU (flying or landed on dry PU1) -> let GA steer air into (+4,+4) dry land,
            // then solve analytical 2-hop plan -> friction -> turn -> ACT_JUMP onto dry PU2 (y = -511)!
            if s.in_pu() && s.forward_vel.abs() >= STORED_SPEED_MIN {
                if s.action & ACT_FLAG_AIR != 0 {
                    // Airborne in PU (e.g. (+1,+1) -> (+4,+4)): let GA fine-steer stick (no Z/A)!
                    return (GamePad::new(0, genome.stick_x, genome.stick_y), true);
                }
                let plan = solve_pu_hop(s.pos, s.forward_vel.abs(), grounds_floors());
                if s.action == ACT_FREEFALL_LAND || s.action == ACT_JUMP_LAND {
                    // numFrames == 4: on action_timer >= 3, SM64 transitions to ACT_*_LAND_STOP on
                    // THIS SAME FRAME, so non-zero stick MUST be emitted to enter ACT_WALKING with
                    // 100% forwardVel preserved (neutral stick zeros forwardVel!).
                    if s.action_timer >= 3 {
                        let aim = plan.map_or_else(|| backward_yaw(s.pos, BASEMENT_DOOR), |p| p.jump_yaw);
                        let (x, y) = stick_along(s, aim);
                        return (GamePad::new(0, x, y), true);
                    }
                    if let Some(p) = plan {
                        if p.friction_frames > 0 {
                            // Apply 0.98x landing friction toward target speed!
                            let (x, y) = stick_along(s, p.jump_yaw);
                            return (GamePad::new(0, x, y), true);
                        }
                        // Exact speed reached: neutral stick preserves fv until action_timer == 3!
                        return (GamePad::new(0, 0, 0), false);
                    }
                    return (GamePad::new(0, 0, 0), false);
                }
                if is_land_stop(s.action) {
                    // CRITICAL: On ACT_FREEFALL_LAND_STOP / ACT_JUMP_LAND_STOP, immediately tilt
                    // stick toward jump_yaw so check_common_landing_cancels enters ACT_WALKING
                    // with 100% forwardVel preserved (neutral stick calls landing_step -> fv = 0!).
                    let aim = plan.map_or_else(|| backward_yaw(s.pos, BASEMENT_DOOR), |p| p.jump_yaw);
                    let (x, y) = stick_along(s, aim);
                    return (GamePad::new(0, x, y), true);
                }
                if matches!(s.action, ACT_WALKING | ACT_DECELERATING | ACT_BRAKING) {
                    if let Some(p) = plan {
                        let diff = wrap_s16(p.jump_yaw - s.yaw as i32);
                        if diff.abs() <= 0x100 && !held_a {
                            // Aligned! Jump (`ACT_JUMP`, fv *= 0.8) onto dry PU2 `y = -511`!
                            let (x, y) = stick_along(s, p.jump_yaw);
                            return (GamePad::new(A_BUTTON, x, y), true);
                        }
                        // CRITICAL PU=(+4,+4) TURN SAFETY: When turning by -0x800/frame toward
                        // jump_yaw (~12921), NEVER land within ±450 of cardinal 0x4000 (+16384),
                        // because -0.25*|fv| along +16384 steps (-4 PU, 0 PU) onto valid ground
                        // at PU=(0,+4) and launches Mario off PU=(+4,+4) mid-turn! Straddle 16384
                        // cleanly (e.g. pause at 17050 -> 15002 -> 12954) just like V029!
                        let step_yaw = s.yaw as i32 + diff.clamp(-WALK_TURN_CAP, WALK_TURN_CAP);
                        let aim = if wrap_s16(step_yaw - 0x4000).abs() < 450 {
                            if diff < 0 { 0x4000 + 640 } else { 0x4000 - 640 }
                        } else {
                            p.jump_yaw
                        };
                        let (x, y) = stick_along(s, aim);
                        return (GamePad::new(0, x, y), diff.abs() <= WALK_TURN_CAP);
                    }
                    let back_yaw = backward_yaw(s.pos, BASEMENT_DOOR);
                    let (x, y) = stick_along(s, back_yaw);
                    return (GamePad::new(0, x, y), false);
                }
                return (GamePad::new(0, 0, 0), false);
            }

            // Stage 2A: Underwater in Main Universe with conserved `slideVel` (>= 500k)!
            // 1. Deep-water 28 u/f swim (`hold_a`) under the +Z current to the steep NW slope.
            // 2. Press `B_BUTTON` -> `ACT_WATER_PUNCH` (0x3000_24E1) to climb straight up the
            //    68° underwater slope PAST SM64's `water_level - 80` (`-161`) swim clamp!
            // 3. Once `pos.y > water_level - 80` in `ACT_WATER_PUNCH` (or strictly grounded
            //    walking — NEVER in `ACT_FLAG_AIR` like `ACT_WATER_JUMP`!), press `Z_TRIG`
            //    with stick aligned along facing (so SM64 enters `ACT_CROUCH_SLIDE` instead of
            //    `ACT_TURNING_AROUND` or `ACT_CROUCHING`) to restore `slideVel -> forwardVel`!
            if !s.in_pu() && s.stored_speed() >= STORED_SPEED_MIN {
                let surface_y = (s.water_level as f32) - 80.0;
                // Strictly grounded (not swimming AND not airborne — avoids ACT_WATER_JUMP GP!).
                let grounded_walk = s.action & (ACT_FLAG_SWIMMING | ACT_FLAG_AIR) == 0;
                if grounded_walk {
                    let stored_yaw =
                        ((-s.slide_vel[0]).atan2(-s.slide_vel[1]) * 32768.0 / std::f32::consts::PI)
                            .round() as i32;
                    let (x, y) = stick_tilt(s, stored_yaw, 90.0);
                    let z = if s.action == ACT_WALKING && s.forward_vel >= 10.5 && !held_z {
                        Z_TRIG
                    } else {
                        0
                    };
                    return (GamePad::new(z, x, y), true);
                }
                // Airborne (e.g. accidental ACT_WATER_JUMP): NEVER press Z (would ground-pound!).
                if s.action & ACT_FLAG_AIR != 0 {
                    let (x, y) = stick_along(s, yaw_to(s.pos, BANK_EXIT));
                    return (GamePad::new(0, x, y), false);
                }
                // Climbed past -145.5 in ACT_WATER_PUNCH: clears SM64's 78u step-up threshold
                // onto the y = -69.9 dry flat lawn in PU=(+4,+4) (-69.9 - 78 = -147.9) AND
                // clears the PU=(+1,+1) embankment cleanly!
                if s.action == ACT_WATER_PUNCH && s.pos[1] > -145.5_f32.max(surface_y + 1.0) {
                    // CRITICAL V029 PHYSICS: Aim intendedYaw ~5000 yaw units (-27.5°) WEST of
                    // Mario's current facing (~-23953 -> -28953) at tilt ~72! In ACT_CROUCH_SLIDE,
                    // update_sliding pulls Q-step 1 WEST onto PU=(+1,+1) (wrap ≈ +1994, +3955)
                    // and trims speed from -1,112k -> -1,109k, while faceAngle[1] turns by its
                    // 0x200 (-512) cap from -23953 -> -24465 (+111 east of -24576), so the next
                    // ACT_FREEFALL Q-step swings back EAST straight onto PU=(+4,+4) dry flat lawn
                    // (wrap ≈ +3240, +1590, y = -69.9, ny = 0.989)!
                    let fine = s.yaw as i32 - 5100 + (genome.stick_y as i32) * 8;
                    let (x, y) = stick_tilt(s, fine, 68.0);
                    return (GamePad::new(if !held_z { Z_TRIG } else { 0 }, x, y), true);
                }
                // Climbing steep NW underwater bank in ACT_WATER_PUNCH: align yaw around
                // stored_opp + 540 so Mario exits water_level - 80 right at yaw ≈ -23953
                // (matching V029's exact (-5130, -145, -6055) bank exit!).
                if s.action == ACT_WATER_PUNCH {
                    let stored_opp =
                        ((-s.slide_vel[0]).atan2(-s.slide_vel[1]) * 32768.0 / std::f32::consts::PI)
                            .round() as i32;
                    let target_yaw = stored_opp + 540 + (genome.stick_x as i32) * 4;
                    let yerr = wrap_s16(target_yaw - s.yaw as i32);
                    let sx = (-(yerr as f32) / 25.0).clamp(-64.0, 64.0);
                    let raw_x = if sx.abs() < 0.5 { 0 } else { (sx * 2.0).round().clamp(-127.0, 127.0) as i8 };
                    // Release A near the top (y > -195) just before Z_TRIG; hold A while climbing.
                    let btn = if s.pos[1] < -195.0 { A_BUTTON } else { 0 };
                    return (GamePad::new(btn, raw_x, 0), s.pos[1] > -350.0);
                }
                // Hit steep NW underwater bank at deep water (z < -5845 puts Mario on the
                // exact (-5130, -145, -6055) bank triangle -> PU(+1,+1) (1994, 3955) ->
                // PU(+4,+4) dry flat lawn (3240, 1590, y=-70)!): press B_BUTTON -> ACT_WATER_PUNCH!
                if s.pos[0] < -4780.0
                    && s.pos[2] < -5795.0
                    && s.floor_y > -1150.0
                    && (s.pos[1] - s.floor_y).abs() < 95.0
                    && s.forward_vel >= 22.0
                {
                    return (GamePad::new(B_BUTTON, 0, 0), true);
                }
                // Deep 28 u/f breaststroke swim under the +Z current to the NW slope entry.
                let wp = if s.pos[0] > -4650.0 { DEEP_SWIM_WP } else { DEEP_SLOPE_ENTRY };
                return (swim_pad(s, wp, traj.len()), false);
            }

            (genome, false)
        })
    }
}

impl Objective for VcutmBasementSblj {
    fn dense_keep(&self) -> DenseKeep {
        DenseKeep::Every { n: 1, air: true }
    }

    fn kind(&self) -> &'static str {
        "Tech::VcutmBasementSblj"
    }
    fn allows_spatial_snap(&self) -> bool {
        false
    }

    fn key(&self) -> String {
        match self.phase {
            Phase::VcutmSblj => "Tech::VcutmBasementSblj vcutm-sblj".to_string(),
            Phase::GroundsPuDoor => "Tech::VcutmBasementSblj grounds-pu-door".to_string(),
        }
    }

    fn obj_weight(&self, b: &St) -> f64 {
        if self.base_criteria(b) { 12.0 } else { 0.0 }
    }

    fn base_criteria(&self, s: &St) -> bool {
        if s.save_flags & SAVE_FLAG_MOAT_DRAINED != 0 || !s.controllable() || s.holding {
            return false;
        }
        match self.phase {
            Phase::VcutmSblj => s.level as u32 == LEVEL_VCUTM && s.area == 1,
            Phase::GroundsPuDoor => {
                s.level as u32 == LEVEL_CASTLE_GROUNDS
                    && s.area == 1
                    && (s.stored_speed() >= STORED_SPEED_MIN || s.forward_vel.abs() >= 200_000.0)
            }
        }
    }

    fn ga_budget(&self) -> Option<GaBudget> {
        Some(match self.phase {
            Phase::VcutmSblj => GaBudget { population: 48, generations: 8, horizon: 300 },
            Phase::GroundsPuDoor => GaBudget { population: 48, generations: 8, horizon: 260 },
        })
    }

    fn eta(&self, s: &St, _start: &St, _mem: &mut Mem) -> Eta {
        if !s.alive() {
            return Eta::Lost;
        }
        match self.phase {
            Phase::VcutmSblj => {
                if s.level as u32 == LEVEL_CASTLE_GROUNDS && has_diagonal_stored_speed(s) {
                    return Eta::Done;
                }
                if s.level as u32 != LEVEL_VCUTM {
                    return Eta::Lost;
                }
                if s.in_pu() && has_diagonal_stored_speed(s) {
                    return Eta::Frames(if s.action == ACT_WATER_PLUNGE { 3.0 } else { 8.0 });
                }
                let spd = -s.forward_vel;
                if spd >= SBLJ_MIN_SPEED {
                    let yaw_diff = wrap_s16(SE_EXIT_YAW - s.yaw as i32).unsigned_abs() as f64;
                    return Eta::Frames(12.0 + (yaw_diff / WALK_TURN_CAP as f64) * 2.5);
                }
                if long_jumping(s) && spd >= 16.0 {
                    return Eta::Frames(45.0 + blj::chain_frames(spd, SBLJ_TARGET_SPEED));
                }
                let d_se = s.dist(SE_SETUP) as f64;
                Eta::Frames(120.0 + d_se / 32.0)
            }
            Phase::GroundsPuDoor => {
                if s.level as u32 == LEVEL_CASTLE && s.area == BASEMENT_AREA {
                    return Eta::Done;
                }
                if s.level as u32 == LEVEL_CASTLE_GROUNDS
                    && s.action == ACT_PULLING_DOOR
                    && s.dist(BASEMENT_DOOR) < 300.0
                {
                    return Eta::Done;
                }
                if s.level as u32 != LEVEL_CASTLE_GROUNDS {
                    return Eta::Lost;
                }
                // Lost conserved speed (either in Main Universe or after bonking in a PU): Lost!
                if s.in_pu()
                    && s.forward_vel.abs() < 200_000.0
                    && s.stored_speed() < STORED_SPEED_MIN
                {
                    return Eta::Lost;
                }
                if !s.in_pu()
                    && s.stored_speed() < STORED_SPEED_MIN
                    && s.forward_vel.abs() < STORED_SPEED_MIN
                    && s.dist(BASEMENT_DOOR) > 350.0
                {
                    return Eta::Lost;
                }
                // Back in Main Universe grounded (non-swimming, non-airborne) right at the undrained Moat Door!
                if !s.in_pu()
                    && s.action & (ACT_FLAG_SWIMMING | ACT_FLAG_AIR) == 0
                    && s.dist(BASEMENT_DOOR) < 350.0
                {
                    return Eta::Frames(1.0);
                }
                // Dry PU2 (y ≈ -511) genuinely within 1 Q-step of BASEMENT_DOOR: turning to door_yaw!
                if s.in_pu()
                    && (-545.0..=-475.0).contains(&s.pos[1])
                    && s.forward_vel.abs() >= 200_000.0
                    && (s.hdist(BASEMENT_DOOR) - 0.25 * s.forward_vel.abs()).abs() < 12_000.0
                {
                    let raw_d_yaw = backward_yaw(s.pos, BASEMENT_DOOR);
                // SM64's 4096-entry trig LUT indexes by (yaw as u16) >> 4 (floor, not round!).
                // Round to nearest LUT tick and aim at the center (+8) of that tick so stick
                // quantization never falls 1 tick below and misses BASEMENT_DOOR by ~300u!
                let d_yaw = wrap_s16((((raw_d_yaw + 8) as u16) & !15).wrapping_add(8) as i32);
                    let diff = wrap_s16(d_yaw - s.yaw as i32).unsigned_abs() as f64;
                    return Eta::Frames(3.0 + (diff / WALK_TURN_CAP as f64));
                }
                // Dry PU1 (or airborne PU): strongly reward landing in a 2-hop-solvable PU (<= 2*R)!
                if s.in_pu() && s.forward_vel.abs() >= STORED_SPEED_MIN {
                    if s.action & ACT_FLAG_AIR == 0 {
                        if let Some(p) = solve_pu_hop(s.pos, s.forward_vel.abs(), grounds_floors())
                        {
                            let diff = wrap_s16(p.jump_yaw - s.yaw as i32).unsigned_abs() as f64;
                            return Eta::Frames(
                                15.0 + p.friction_frames as f64 + (diff / WALK_TURN_CAP as f64),
                            );
                        }
                    }
                    // Airborne or far PU: monotonically penalize distance from BASEMENT_DOOR so
                    // GA prefers landing at (+4,+4) rather than flying away to (+169,+169)!
                    let d_pu = s.hdist(BASEMENT_DOOR) as f64;
                    return Eta::Frames(32.0 + d_pu / 200_000.0);
                }
                // Climbing steep NW underwater bank via ACT_WATER_PUNCH toward y > -161!
                if s.action == ACT_WATER_PUNCH {
                    let dy = (-140.0 - s.pos[1]).max(0.0) as f64;
                    return Eta::Frames(40.0 + dy / 50.0);
                }
                // Deep-water swim under +Z current toward NW underwater slope entry.
                let d_slope = s.dist(DEEP_SLOPE_ENTRY) as f64;
                Eta::Frames(65.0 + d_slope / 24.0)
            }
        }
    }

    fn precision(&self) -> Precision {
        Precision::Precise
    }

    fn success_value(&self) -> f64 {
        5.0
    }

    fn steer_target(&self, s: &St) -> Option<[f32; 3]> {
        match self.phase {
            Phase::VcutmSblj => Some(if long_jumping(s) { SE_STALL } else { SE_SETUP }),
            Phase::GroundsPuDoor => Some(if s.in_pu() { BASEMENT_DOOR } else { BANK_EXIT }),
        }
    }

    fn pad_overlay(&self) -> Option<PadOverlay> {
        Some(match self.phase {
            Phase::VcutmSblj => Self::vcutm_overlay(),
            Phase::GroundsPuDoor => Self::grounds_overlay(),
        })
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::extra::tech::testkit::{ACT_WALKING, st};

    #[test]
    fn analytical_pu_hop_solver_recovers_exact_isosceles_geometry() {
        // Exact PU1 landing from V029 (f39750): (+4 PU, +4 PU) at speed 1,109,064.4.
        let p1 = [265383.6, -69.9, 263734.2];
        let plan = solve_pu_hop(p1, 1_109_064.4, None).expect("PU hop plan must exist");
        // Must stay in a dry PU (outside Main Universe) and land right at BASEMENT_DOOR!
        assert!(plan.pu2[0].abs() > 8192.0 || plan.pu2[2].abs() > 8192.0);
        assert!(
            plan.door_miss < 120.0,
            "expected quantized door miss < 120u, got {:.1}u (plan={plan:?})",
            plan.door_miss
        );
        // Verify the friction_frames = 3 solution is right near (+1 PU, +3 PU) (68078, -511, 195520).
        let p_k3 = solve_pu_hop(p1, 1_043_842.0, None).expect("plan at post-friction speed");
        assert_eq!(p_k3.friction_frames, 0);
        assert!(p_k3.door_miss < 120.0);
        let err_p2 = (p_k3.pu2[0] - 68077.8).hypot(p_k3.pu2[2] - 195520.5);
        assert!(
            err_p2 < 250.0,
            "analytical PU2 ({:.1},{:.1}) should match V029 (68078,195520), err={err_p2:.1}",
            p_k3.pu2[0],
            p_k3.pu2[2]
        );
        assert!(wrap_s16(p_k3.jump_yaw - 12921).abs() < 64);
        assert!(wrap_s16(p_k3.door_yaw - 3305).abs() < 64);
    }

    #[test]
    fn generates_only_when_moat_undrained_and_tracks_both_phases() {
        // Phase 1 in VCutM (L18A1) when moat undrained.
        let vcutm = st(LEVEL_VCUTM, 1, SE_SETUP, ACT_WALKING);
        let mut out = Vec::new();
        VcutmBasementSblj::generate(&vcutm, &mut out);
        assert_eq!(out.len(), 1);
        assert_eq!(out[0].key(), "Tech::VcutmBasementSblj vcutm-sblj");

        // Silent once moat is drained.
        let mut drained = vcutm.clone();
        drained.save_flags |= SAVE_FLAG_MOAT_DRAINED;
        out.clear();
        VcutmBasementSblj::generate(&drained, &mut out);
        assert!(out.is_empty());

        // Phase 2 in Castle Grounds (L16A1) silent without stored_speed, active WITH stored_speed!
        let grounds_zero = st(LEVEL_CASTLE_GROUNDS, 1, [-3799.0, -1201.0, -5804.0], 0x3800_22C0);
        out.clear();
        VcutmBasementSblj::generate(&grounds_zero, &mut out);
        assert!(out.is_empty());

        let mut grounds_fast = grounds_zero.clone();
        grounds_fast.slide_vel = [786_552.0, 786_552.0];
        VcutmBasementSblj::generate(&grounds_fast, &mut out);
        assert_eq!(out.len(), 1);
        assert_eq!(out[0].key(), "Tech::VcutmBasementSblj grounds-pu-door");

        // Phase 1 ETA reaches Done upon warping to L16A1 with stored_speed >= 500k.
        let p1 = VcutmBasementSblj { phase: Phase::VcutmSblj };
        let mut mem = Mem::default();
        assert!(matches!(p1.eta(&grounds_fast, &vcutm, &mut mem), Eta::Done));

        // Phase 2 ETA decreases monotonically from swim -> PU1 -> PU2 -> Pulling Door -> Done.
        let p2 = VcutmBasementSblj { phase: Phase::GroundsPuDoor };
        let Eta::Frames(e_swim) = p2.eta(&grounds_fast, &grounds_fast, &mut mem) else {
            panic!("expected swim frames");
        };
        let mut pu1 = st(LEVEL_CASTLE_GROUNDS, 1, [265383.6, -69.9, 263734.2], ACT_WALKING);
        pu1.forward_vel = -1_043_842.0;
        let Eta::Frames(e_pu1) = p2.eta(&pu1, &grounds_fast, &mut mem) else {
            panic!("expected pu1 frames");
        };
        let mut pu2 = st(LEVEL_CASTLE_GROUNDS, 1, [68077.8, -511.0, 195520.5], ACT_WALKING);
        pu2.forward_vel = -835_053.0;
        pu2.yaw = 3305;
        let Eta::Frames(e_pu2) = p2.eta(&pu2, &grounds_fast, &mut mem) else {
            panic!("expected pu2 frames");
        };
        assert!(e_pu2 < e_pu1 && e_pu1 < e_swim);

        let door = st(LEVEL_CASTLE_GROUNDS, 1, BASEMENT_DOOR, ACT_PULLING_DOOR);
        assert!(matches!(p2.eta(&door, &grounds_fast, &mut mem), Eta::Done));

        let basement = st(LEVEL_CASTLE, BASEMENT_AREA, [8185.0, -1586.0, -511.0], ACT_WALKING);
        assert!(matches!(p2.eta(&basement, &grounds_fast, &mut mem), Eta::Done));
    }

    #[test]
    fn phase2a_water_jump_never_presses_z_and_water_punch_exits_above_surface() {
        let ov = VcutmBasementSblj::grounds_overlay();

        // 1. Midair ACT_WATER_JUMP (ACT_FLAG_AIR): MUST NOT press Z_TRIG (no ground-pound!).
        let mut wj = st(LEVEL_CASTLE_GROUNDS, 1, [-4553.0, -47.0, -3014.0], 0x0100_0889);
        wj.water_level = -81;
        wj.slide_vel = [786_552.0, 786_552.0];
        let p_wj = ov.pad(&[wj], &[], GamePad::new(0, 0, 0));
        assert_eq!(p_wj.button & Z_TRIG, 0, "must never press Z during airborne ACT_WATER_JUMP");

        // 2. Deep underwater hitting NW slope: presses B_BUTTON -> ACT_WATER_PUNCH!
        let mut slope_hit = st(LEVEL_CASTLE_GROUNDS, 1, [-4850.0, -1022.0, -5856.0], ACT_BREASTSTROKE);
        slope_hit.water_level = -81;
        slope_hit.floor_y = -1023.0;
        slope_hit.forward_vel = 27.0;
        slope_hit.slide_vel = [786_552.0, 786_552.0];
        let p_b = ov.pad(&[slope_hit], &[], GamePad::new(0, 0, 0));
        assert_eq!(p_b.button, B_BUTTON);

        // 3. ACT_WATER_PUNCH climbed past water_level - 80 (-161): presses Z_TRIG with stick!
        let mut top = st(LEVEL_CASTLE_GROUNDS, 1, [-5130.0, -144.8, -6055.5], ACT_WATER_PUNCH);
        top.water_level = -81;
        top.floor_y = -144.8;
        top.yaw = -23953;
        top.slide_vel = [786_552.0, 786_552.0];
        let p_z = ov.pad(&[top], &[], GamePad::new(0, 0, 0));
        assert_eq!(p_z.button, Z_TRIG);
        assert!(p_z.stick_x != 0 || p_z.stick_y != 0, "Z exit needs non-zero stick for ACT_CROUCH_SLIDE");
    }

    #[test]
    fn dead_zero_speed_pu_is_lost_and_off_diagonal_slide_vel_is_rejected() {
        // Dead 0-speed PU cell (after hillside bonk): must NOT generate, fails base_criteria,
        // and returns Eta::Lost!
        let dead_pu = st(LEVEL_CASTLE_GROUNDS, 1, [70005.0, -139.0, 67374.0], ACT_WALKING);
        let mut out = Vec::new();
        VcutmBasementSblj::generate(&dead_pu, &mut out);
        assert!(out.is_empty(), "dead 0-speed PU must not generate GroundsPuDoor");
        let p2 = VcutmBasementSblj { phase: Phase::GroundsPuDoor };
        assert!(!p2.base_criteria(&dead_pu));
        let mut mem = Mem::default();
        assert!(matches!(p2.eta(&dead_pu, &dead_pu, &mut mem), Eta::Lost));

        // Diagonal symmetry gate: |vx - vz| = 18.4k (+0.7 deg east drift) is rejected;
        // tightly diagonal (786k, 786k) passes.
        let mut asym = st(LEVEL_CASTLE_GROUNDS, 1, [-3799.0, -1201.0, -5804.0], 0x3800_22C0);
        asym.slide_vel = [795_071.0, 776_681.0];
        assert!(!has_diagonal_stored_speed(&asym));
        let mut diag = asym.clone();
        diag.slide_vel = [786_552.0, 786_552.0];
        assert!(has_diagonal_stored_speed(&diag));

        // ACT_*_LAND_STOP in PU1, PU2, and VCutM MUST emit non-zero stick (never neutral!),
        // otherwise SM64's landing_step() zeros forwardVel immediately.
        let ov_g = VcutmBasementSblj::grounds_overlay();
        let mut pu1_stop = st(LEVEL_CASTLE_GROUNDS, 1, [267944.0, -114.0, 262622.0], ACT_FREEFALL_LAND_STOP);
        pu1_stop.forward_vel = -1_043_842.0;
        pu1_stop.yaw = -24466;
        let p_pu1 = ov_g.pad(&[pu1_stop], &[], GamePad::new(0, 0, 0));
        assert!(p_pu1.stick_x != 0 || p_pu1.stick_y != 0, "PU1 ACT_FREEFALL_LAND_STOP must emit non-zero stick");

        let mut pu2_stop = st(LEVEL_CASTLE_GROUNDS, 1, [68077.8, -511.0, 195520.5], ACT_JUMP_LAND_STOP);
        pu2_stop.forward_vel = -835_053.0;
        pu2_stop.yaw = 12921;
        let p_pu2 = ov_g.pad(&[pu2_stop], &[], GamePad::new(0, 0, 0));
        assert!(p_pu2.stick_x != 0 || p_pu2.stick_y != 0, "PU2 ACT_JUMP_LAND_STOP must emit non-zero stick");

        let ov_v = VcutmBasementSblj::vcutm_overlay();
        let mut v_stop = st(LEVEL_VCUTM, 1, SE_STALL, ACT_LONG_JUMP_LAND_STOP);
        v_stop.forward_vel = -1_112_350.0;
        v_stop.yaw = SE_BLJ_YAW as i16;
        let p_v = ov_v.pad(&[v_stop], &[], GamePad::new(0, 0, 0));
        assert!(p_v.stick_x != 0 || p_v.stick_y != 0, "VCutM ACT_LONG_JUMP_LAND_STOP must emit non-zero stick");
    }
}
