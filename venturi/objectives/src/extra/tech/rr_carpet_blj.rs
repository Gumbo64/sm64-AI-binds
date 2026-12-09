//! `Tech::RrCarpetBlj`: Rainbow Ride Star #2 (`RR:S2`, "The Big House in the Sky")
//! rising-carpet BLJ on `obj[118]` (`bhvPlatformOnTrack`) pinned at the wall corner
//! `(-1576.0, y, -70.82)` -> `PU(-2,-2)` Big House roof -> `PU(0,0)` Big House Star #107.
//!
//! Encodes the four exact SM64 engine constraints verified live on US `7310M`:
//! 1. Wall corner pin at `x = -1576.0, z ≈ -70.82` with `yaw ∈ [13800..15800]`.
//! 2. Trap-1 guard: avoid `h ∈ [1,645..2,450]` (side floor at `x = -2086..-2187`) AND wait
//!    until `y >= 2051.0` (`ceilH = 2211.0 - 160.0`) before jumping from `h_pre ∈ [1634..1642]`
//!    directly to `h >= 2454.0`.
//! 3. Trap-2 guard: avoid OOB floor catch at `h ∈ [25,000..26,464]` via 1-frame `0x2000`
//!    non-zero stick (`0.98×`) trim.
//! 4. Deterministic high-speed dialing (`0x2000` `(0,0)` = `1.00×` vs non-zero stick = `0.98×`)
//!    to hit GA-selectable terminal speed `h ∈ [880k..1.05M]` (covering both `7310M`'s `986k`
//!    2-decel line and the `-4f..-6f` zero-decel `735k..758k` 1-frame return line).

use std::sync::Arc;

use obrrt_core::buttons::{A_BUTTON, R_TRIG, Z_TRIG};
use obrrt_core::layout::{ACT_FLAG_AIR, LEVEL_RR};
use obrrt_core::{DenseKeep, Eta, GaBudget, GamePad, Mem, Objective, PadOverlay, Precision, St, frames_for};

use crate::inverse::{exact_stick_for_yaw, intended_yaw_for_stick};

pub const RR_COURSE: i16 = 15;
pub const RR_STAR2_INDEX: u8 = 1; // bit 0x02 ("The Big House in the Sky")

pub const WALL_X: f32 = -1576.0;
pub const WALL_Z: f32 = -70.82;
pub const WALL_PIN_X: f32 = -1575.5;

pub const TRAP1_PRE_MIN: f32 = 1634.0;
pub const TRAP1_PRE_MAX: f32 = 1642.0;
pub const TRAP1_CLEAR_MIN: f32 = 2454.0;
pub const TRAP1_CEIL_Y: f32 = 2051.0;

pub const TRAP2_LO: f32 = 25_000.0;
pub const TRAP2_HI: f32 = 26_464.0;

pub const TARGET_H_LO: f32 = 880_000.0;
pub const TARGET_H_NOMINAL: f32 = 986_020.0;
pub const TARGET_H_HI: f32 = 1_050_000.0;

pub const LAUNCH_YAW_NOMINAL: i16 = 8105;
/// Maximum wall-pin yaw that still reaches `LAUNCH_YAW_NOMINAL` in 3 × 2048 turn frames
/// (`8105 + 3 * 2048 = 14,249`), saving a guaranteed `-1f` vs `7310M`'s 4-turn `15,784` wall yaw.
pub const WALL_START_YAW_3TURN_MAX: i16 = LAUNCH_YAW_NOMINAL + 3 * 2048;
pub const RETURN_YAW_NOMINAL: i16 = -24604;
pub const BIG_HOUSE_STAR: [f32; 3] = [-4200.0, 6700.0, -4450.0];

const ACT_WALKING: u32 = 0x0400_0440;
const ACT_JUMP_LAND: u32 = 0x0400_0470;
const ACT_FREEFALL_LAND: u32 = 0x0400_0471;
const ACT_DOUBLE_JUMP_LAND: u32 = 0x0400_0472;
const ACT_LONG_JUMP_LAND: u32 = 0x0000_0479;
const ACT_LONG_JUMP: u32 = 0x0300_0888;
const ACT_GROUND_POUND: u32 = 0x0080_08A9;

/// Returns `(hops_needed, friction_098_ticks)` to dial from `cur_h` to `target_h`
/// using the exact SM64 `0x2000` landing-frame friction toggle:
/// - `(0x2000, 0, 0)` -> `1.50×` on the next hop (`1.00×` landing),
/// - `(0x2000, sx, sy)` (non-zero stick) -> `1.47×` on the next hop (`0.98×` landing).
pub fn dial_098_plan(cur_h: f32, target_h: f32) -> (u32, u32) {
    if cur_h <= 0.0 || target_h <= cur_h {
        return (0, 0);
    }
    let mut hops = 1u32;
    let mut raw = cur_h * 1.5;
    while raw < target_h && hops < 40 {
        hops += 1;
        raw *= 1.5;
    }
    let ratio = (target_h / raw).clamp(1e-6, 1.0);
    let ticks = (ratio.ln() / 0.98_f32.ln()).round().max(0.0) as u32;
    (hops, ticks.min(hops))
}

/// True when a hop landing speed falls inside (or dangerously close to) Trap 2's
/// OOB floor catch window `[25,000 .. 26,464]`.
pub fn near_trap2(h: f32) -> bool {
    (24_800.0..=26_700.0).contains(&h)
}

/// True when Mario is on the Big House / PU roof plane (`y > 6000`).
pub fn in_pu_high(s: &St) -> bool {
    s.pos[1] > 6000.0
}

/// True when Mario is in an outer parallel universe (`PU(-2,-2)` / `PU(-1,-1)`).
pub fn in_outer_pu(s: &St) -> bool {
    in_pu_high(s) && (s.pos[0].abs() > 16_000.0 || s.pos[2].abs() > 16_000.0)
}

/// True when Mario is on the `PU(0,0)` Big House roof (`y > 6000`, `|x|,|z| <= 16000`).
pub fn on_big_house(s: &St) -> bool {
    in_pu_high(s) && !in_outer_pu(s)
}

pub struct RrCarpetBlj;

impl RrCarpetBlj {
    pub fn applies(s: &St) -> bool {
        if s.level as u32 != LEVEL_RR
            || s.area != 1
            || s.has_star(RR_COURSE, RR_STAR2_INDEX)
            || !s.alive()
            || !s.controllable()
        {
            return false;
        }
        let near_carpet = (-1650.0..=-800.0).contains(&s.pos[0])
            && (1650.0..=2400.0).contains(&s.pos[1])
            && (-300.0..=150.0).contains(&s.pos[2]);
        near_carpet || in_pu_high(s)
    }

    pub fn generate(b: &St, out: &mut Vec<Arc<dyn Objective>>) {
        if Self::applies(b) {
            out.push(Arc::new(Self));
        }
    }
}

/// Computes the next intended-yaw target during the Phase 4B `PU(-2,-2)` 180° return turn.
///
/// On the 0-decel line (`h >= 680k`), a full `±2048/f` spin from `yaw ≈ 8105` lands on
/// `yaw ≈ -87` (CW, clipping a stray floor in `PU(-2,-5)` at `|-742k|/4 ≈ 3×65536`) or
/// `yaw ≈ +16297` (CCW, clipping `PU(-5,-2)`). A single 1-frame `±1000` AU dodge when
/// `yaw ∈ [1500..=2300]` (CW) or `yaw ∈ [14084..=14884]` (CCW) cleanly straddles both
/// cardinal floor traps so Mario warps directly from `PU(-2,-2)` to Big House roof.
pub fn pu_return_step_yaw(yaw: i16, target_ret_yaw: i16, h: f32) -> i16 {
    let ret_err = target_ret_yaw.wrapping_sub(yaw);
    if h >= 680_000.0 && ret_err < 0 && (1500..=2300).contains(&yaw) {
        return yaw.wrapping_sub(1000);
    }
    if h >= 680_000.0 && ret_err > 0 && (14_084..=14_884).contains(&yaw) {
        return yaw.wrapping_add(1000);
    }
    if ret_err.unsigned_abs() > 4096 {
        yaw.wrapping_add(if ret_err > 0 { 4096 } else { -4096 })
    } else if ret_err.unsigned_abs() > 2048 {
        target_ret_yaw.wrapping_sub(if ret_err > 0 { 2048 } else { -2048 })
    } else if ret_err.unsigned_abs() >= 2000 {
        yaw.wrapping_add(if ret_err > 0 { 4096 } else { -4096 })
    } else {
        target_ret_yaw
    }
}

/// Decoupled Phase 4A wall-launch parameters:
/// - `g.stick_x` dials `launch_yaw` (`8105 ± 1000`) independently of speed,
/// - `g.stick_y` dials `target_launch_h` (`947k ± 64k`, clamped `[860k..1.01M]`) independently of yaw.
pub fn phase4a_launch_params(g: GamePad) -> (i16, f32) {
    let yaw_off = ((g.stick_x as i32) * 8).clamp(-1000, 1000) as i16;
    let target_launch_yaw = LAUNCH_YAW_NOMINAL.wrapping_add(yaw_off);
    let target_launch_h = (947_000.0 + (g.stick_y as f32) * 500.0).clamp(860_000.0, 1_010_000.0);
    (target_launch_yaw, target_launch_h)
}

fn yaw_to(from: [f32; 3], to: [f32; 3]) -> i16 {
    let rad = (to[0] - from[0]).atan2(to[2] - from[2]);
    (rad * (65536.0 / std::f32::consts::TAU)).round() as i32 as i16
}

/// Deadzone-compensated exact N64 stick for PU return yaw precision (within ~2 AU instead of
/// missing by ~6 raw units near the ±8 deadzone when `sin_r` or `cos_r` is small).
fn exact_pu_stick(desired_yaw: i16, cam_yaw: i16) -> (i8, i8) {
    let rel = desired_yaw.wrapping_sub(cam_yaw) as f32 * (std::f32::consts::TAU / 65536.0);
    let (sin_r, cos_r) = rel.sin_cos();
    let mut best = (0i8, -127i8, u16::MAX);
    let add_dz = |v: f32| -> i32 {
        let r = v.round() as i32;
        if r > 0 { r + 6 } else if r < 0 { r - 6 } else { 0 }
    };
    for r in 32..=120 {
        let rf = r as f32;
        let x0 = add_dz(rf * sin_r);
        let y0 = add_dz(-rf * cos_r);
        for dx in -2..=2 {
            let rx = (x0 + dx).clamp(-128, 127) as i8;
            for dy in -2..=2 {
                let ry = (y0 + dy).clamp(-128, 127) as i8;
                let Some((iyaw, imag)) = intended_yaw_for_stick(rx, ry, cam_yaw) else {
                    continue;
                };
                if imag < 8.0 {
                    continue;
                }
                let err = iyaw.wrapping_sub(desired_yaw).unsigned_abs();
                if err < best.2 {
                    best = (rx, ry, err);
                }
            }
        }
    }
    if best.2 == u16::MAX {
        let (sx, sy, _) = exact_stick_for_yaw(desired_yaw, cam_yaw, 31.5);
        (sx, sy)
    } else {
        (best.0, best.1)
    }
}

fn carpet_blj_overlay() -> PadOverlay {
    PadOverlay::keyed(|traj, played, g| {
        let Some(s) = traj.last() else {
            return (g, false);
        };
        if s.level as u32 != LEVEL_RR || s.area != 1 || s.has_star(RR_COURSE, RR_STAR2_INDEX) {
            return (g, false);
        }
        let h = (-s.forward_vel).max(0.0);
        let prev_a = played.last().is_some_and(|p| (p.button & A_BUTTON) != 0);

        // Phase 4C: PU(0,0) Big House roof -> Ground Pound (`0xa000`) to immediately kill PU speed
        // (`h > 200`, so Mario NEVER rockets past Big House into `PU(+1,+1)`), then walk/jump
        // directly into Star #107!
        if on_big_house(s) {
            if h > 200.0 {
                if s.action == ACT_GROUND_POUND {
                    return (GamePad::new(0, 0, 0), false);
                }
                if (s.action & ACT_FLAG_AIR) == 0 {
                    return (GamePad::new(A_BUTTON | Z_TRIG, 0, 0), true);
                }
                return (GamePad::new(Z_TRIG, 0, 0), true);
            }
            let aim = yaw_to(s.pos, BIG_HOUSE_STAR);
            let (sx, sy, _) = exact_stick_for_yaw(aim, s.cam_yaw, 31.5);
            if s.hdist(BIG_HOUSE_STAR) <= 95.0 {
                if s.action == ACT_GROUND_POUND {
                    return (GamePad::new(0, 0, 0), false);
                }
                if (s.action & ACT_FLAG_AIR) != 0 {
                    // Hold A while airborne so Mario gets full jump height to touch Star #107!
                    return (GamePad::new(A_BUTTON, sx, sy), true);
                }
                if !prev_a {
                    return (GamePad::new(A_BUTTON, sx, sy), true);
                }
                return (GamePad::new(0, sx, sy), true);
            }
            return (GamePad::new(g.button & A_BUTTON, sx, sy), true);
        }

        // Phase 4B: Outer PU (`PU(-2,-2)` / `PU(-1,-1)`): GA-selectable decel hops ->
        // 180° turn (`±2048/f`) -> return jump/walk to Big House `(-4276, 6451, -4439)`.
        if in_outer_pu(s) {
            // GA gene selects decel-hop regime via `g.stick_y` terciles:
            //   stick_y >  42 -> 0 decel hops (direct 1-frame return line `735k..758k`, -5f..-6f)
            //   stick_y < -42 -> 1 decel hop  (exploratory `594k` line)
            //   otherwise     -> 2 decel hops (proven `7310M` `465k -> 372k` 2-frame return line)
            let return_h_lim = if g.stick_y > 42 {
                800_000.0
            } else if g.stick_y < -42 {
                610_000.0
            } else {
                480_000.0
            };
            let yaw_off = ((g.stick_x as i32) * 12).clamp(-1500, 1500) as i16;
            let target_ret_yaw = RETURN_YAW_NOMINAL.wrapping_add(yaw_off);
            let ret_err = target_ret_yaw.wrapping_sub(s.yaw);
            // Aim 4096 AU in the turn direction while `|err| > 4096` so N64 stick quantization
            // never falls short of SM64's exact `±2048/f` turn clamp, with the 0-decel `h >= 680k`
            // 1-frame `±1000` AU dodge around `yaw ≈ 0` / `+16384` to avoid `PU(-2,-5)` / `PU(-5,-2)`.
            let step_yaw = pu_return_step_yaw(s.yaw, target_ret_yaw, h);
            let is_land = matches!(s.action, ACT_JUMP_LAND | ACT_DOUBLE_JUMP_LAND | ACT_FREEFALL_LAND);
            if is_land {
                // Already facing `target_ret_yaw` (e.g. `f=116,006` after the `0x8010` return jump):
                // hold non-zero stick immediately so Mario slides out to `PU(-1,-1)` -> `PU(0,0)`!
                if ret_err.unsigned_abs() <= 512 {
                    let (sx, sy, _) = exact_stick_for_yaw(target_ret_yaw, s.cam_yaw, 31.5);
                    return (GamePad::new(R_TRIG, sx, sy), true);
                }
                if h > return_h_lim {
                    let (sx, sy, _) = exact_stick_for_yaw(s.yaw, s.cam_yaw, 31.5);
                    if !prev_a {
                        return (GamePad::new(A_BUTTON | R_TRIG, sx, sy), true);
                    }
                    // 1-frame `0.98×` spacing between decel hops (matches `7310M` `f=115,982`/`f=115,984`).
                    return (GamePad::new(R_TRIG, sx, sy), true);
                }
                // Count consecutive landing frames since the last `A` jump (NOT filtering on stick==0,
                // so once `consec_land >= land_hold` we keep holding turn stick until `ACT_WALKING` and never
                // accidentally reset to `(0,0)` and enter `ACT_IDLE` which zeroes `h`!).
                // `ACT_JUMP_LAND` holds 3 neutral frames (frames 0,1,2) and exits on frame 3 (`f=115,989` in 7310M)
                // with zero `0.98×` loss; other landing anims use conservative 2-frame hold.
                let consec_land = traj
                    .iter()
                    .rev()
                    .skip(1)
                    .zip(played.iter().rev())
                    .take_while(|(st, p)| {
                        matches!(st.action, ACT_JUMP_LAND | ACT_DOUBLE_JUMP_LAND | ACT_FREEFALL_LAND)
                            && (p.button & A_BUTTON) == 0
                    })
                    .count();
                let land_hold = if s.action == ACT_JUMP_LAND {
                    // On 0-decel with `h > 748k`, exiting `ACT_JUMP_LAND` 1 frame early applies a single
                    // `0.98×` trim (`757.5k -> 742.4k`, `-1f` faster AND lands dead-center on Big House roof!).
                    if return_h_lim >= 790_000.0 && h > 748_000.0 { 2 } else { 3 }
                } else {
                    2
                };
                if consec_land < land_hold {
                    return (GamePad::new(R_TRIG, 0, 0), true);
                }
                let (sx, sy, _) = exact_stick_for_yaw(step_yaw, s.cam_yaw, 31.5);
                return (GamePad::new(R_TRIG, sx, sy), true);
            }
            if s.action == ACT_WALKING {
                if ret_err.unsigned_abs() <= 128 {
                    let (sx, sy) = exact_pu_stick(target_ret_yaw, s.cam_yaw);
                    // On 0-decel (`h >= 680k`), let GA choose either 1-frame walk (`0x0010`) or jump (`0x8010`).
                    let btn = if h >= 680_000.0 {
                        (g.button & A_BUTTON) | R_TRIG
                    } else {
                        A_BUTTON | R_TRIG
                    };
                    return (GamePad::new(btn, sx, sy), true);
                }
                let (sx, sy) = exact_pu_stick(step_yaw, s.cam_yaw);
                return (GamePad::new(R_TRIG, sx, sy), true);
            }
            let (sx, sy, _) = exact_stick_for_yaw(s.yaw, s.cam_yaw, 31.5);
            return (GamePad::new(R_TRIG, sx, sy), false);
        }

        // Phases 1..4A on the rising carpet (`obj[118]`):
        let pinned = s.pos[0] <= WALL_PIN_X;
        // GA-tunable terminal speed in `[880k .. 1.05M]` via `g.stick_y` (decoupled from `g.stick_x` yaw!).
        let target_h = (TARGET_H_NOMINAL + (g.stick_y as f32) * 650.0).clamp(TARGET_H_LO, TARGET_H_HI);

        // Phase 4A: Terminal speed reached on wall -> cooldown release + `±2048/f` turn -> `0x8010` PU launch.
        // Note: previous BLJ hop is `target_h / 1.5 ≈ 0.67 * target_h`, so `0.90 * target_h` gives huge
        // hysteresis margin so 2-3 `0.98×` cooldown trims (`0.98^3 = 0.941`) never fall back to Phase 3!
        if pinned && (h >= target_h * 0.90 || (s.action == ACT_WALKING && h >= 700_000.0)) {
            let (target_launch_yaw, target_launch_h) = phase4a_launch_params(g);
            let launch_err = target_launch_yaw.wrapping_sub(s.yaw);
            let launch_step_yaw = if launch_err.unsigned_abs() > 2048 {
                s.yaw.wrapping_add(if launch_err > 0 { 4096 } else { -4096 })
            } else {
                target_launch_yaw
            };
            if s.action == ACT_LONG_JUMP_LAND {
                // Count consecutive wall cooldown frames (Z held, no A) since the final BLJ hop.
                // Hold `(Z_TRIG, 0, 0)` (1.00×) during the first frames so we don't bleed `0.98×`
                // every cooldown frame, apply `0.98×` trims on frames 3..4 if `h` exceeds desired
                // launch speed (~947k for `7310M` PU(-2,-2) landing, GA-tunable via `g.stick_y`),
                // then release Z with turn stick to enter `ACT_WALKING` with speed intact!
                let consec_cd = played
                    .iter()
                    .rev()
                    .take_while(|p| (p.button & A_BUTTON) == 0 && (p.button & Z_TRIG) != 0)
                    .count();
                // Apply only as many `0.98×` trims during cooldown frames 1..=4 as needed to land
                // at `target_launch_h` in zero extra frames (0..4 ticks -> 986k down to 909k).
                if consec_cd == 0 {
                    return (GamePad::new(Z_TRIG, 0, 0), true);
                }
                if consec_cd <= 3 {
                    let rem_after = (4 - consec_cd) as i32;
                    if h * 0.98_f32.powi(rem_after) > target_launch_h * 1.01 {
                        return (GamePad::new(Z_TRIG, 20, 0), true);
                    }
                    return (GamePad::new(Z_TRIG, 0, 0), true);
                }
                if consec_cd == 4 && h > target_launch_h * 1.01 {
                    return (GamePad::new(Z_TRIG, 20, 0), true);
                }
                let (sx, sy, _) = exact_stick_for_yaw(launch_step_yaw, s.cam_yaw, 31.5);
                return (GamePad::new(0, sx, sy), true);
            }
            if s.action == ACT_WALKING {
                if launch_err.unsigned_abs() <= 128 {
                    let (sx, sy, _) = exact_stick_for_yaw(target_launch_yaw, s.cam_yaw, 31.5);
                    return (GamePad::new(A_BUTTON | R_TRIG, sx, sy), true);
                }
                let (sx, sy, _) = exact_stick_for_yaw(launch_step_yaw, s.cam_yaw, 31.5);
                return (GamePad::new(0, sx, sy), true);
            }
        }

        // Phases 1..3: 2-frame BLJ cadence (`0xa000` / `0x2000`) with Trap-1, Trap-2 & `0.98×` dialing.
        if matches!(s.action, ACT_LONG_JUMP_LAND | ACT_LONG_JUMP) {
            let consec_z_only = played
                .iter()
                .rev()
                .take_while(|p| (p.button & A_BUTTON) == 0 && (p.button & Z_TRIG) != 0)
                .count();
            if prev_a {
                // `0x2000` landing frame: `(0, 0)` = `1.00×`, non-zero stick `(20, 0)` = `0.98×`!
                let need_098 = if !pinned {
                    false
                } else if h >= 100.0 && h < 1600.0 {
                    // Only apply coarse `0.98×` trim before Trap-1 if even full-forward stick
                    // (`-3.85/hop`) would still overshoot `1642.0`; fine control uses hop stick `u ∈ [-1, 1]`.
                    let mut raw_fwd = h * 1.50 - 6.20;
                    let mut hops = 1u32;
                    while raw_fwd < TRAP1_PRE_MIN && hops < 12 {
                        raw_fwd = raw_fwd * 1.50 - 6.20;
                        hops += 1;
                    }
                    raw_fwd > TRAP1_PRE_MAX
                } else if (10_000.0..TRAP2_LO).contains(&h) {
                    // Trap-2 guard: steer around `[25,000 .. 26,464]`.
                    near_trap2(h * 1.50) || near_trap2(h * 2.25)
                } else if h >= 27_000.0 && h < target_h {
                    // Deterministic `0.98^k` dialing onto GA-selected `target_h` (9+ hops -> full 16.6% span).
                    dial_098_plan(h, target_h).1 > 0
                } else {
                    false
                };
                if need_098 {
                    return (GamePad::new(Z_TRIG, 20, 0), true);
                }
                return (GamePad::new(Z_TRIG, 0, 0), true);
            }

            // `0xa000` hop frame: if approaching Trap-1 faster than the carpet rises (`y < 2051.0`),
            // stall safely on `ACT_LONG_JUMP_LAND` for up to 4 consecutive `Z`-only frames (`1.00×`)
            // once `h >= 480.0` (where Mario is Z-locked on the wall with zero south slide!)
            // so Mario reaches `y >= 2051.0` before crossing `1639 -> 2456`!
            if pinned && h >= 480.0 && h <= TRAP1_PRE_MAX && s.pos[1] < TRAP1_CEIL_Y && consec_z_only < 4 {
                let hops_to_cross = dial_098_plan(h, TRAP1_CLEAR_MIN).0 as f32;
                let est_y_at_cross = s.pos[1] + (hops_to_cross * 2.0) * 8.65;
                if est_y_at_cross < TRAP1_CEIL_Y + 24.0 || h >= 1500.0 {
                    return (GamePad::new(Z_TRIG, 0, 0), true);
                }
            }
            // Pull backward opposite Mario's yaw (`yaw + 0x8000`) to stay pinned at `x = -1576, z ≈ -70.82`.
            // Before Trap-1 (`h ∈ [150..1600]`), use closed-loop proportional stick projection `u ∈ [-1, 1]`
            // (which continuously steers `h_next` by ±1.5 u/f per hop) to land `h_pre` dead-center at `1639.5`!
            let back_yaw = s.yaw.wrapping_add(-0x8000_i16);
            let (aim_yaw, mag) = if pinned && (150.0..1600.0).contains(&h) {
                let mut raw = h * 1.50 - 4.70;
                let mut hops = 1i32;
                while raw < 1300.0 && hops < 12 {
                    raw = raw * 1.50 - 4.70;
                    hops += 1;
                }
                let gain = 1.5_f32.powi(hops - 1) * 1.5;
                let u = ((1639.5 - raw) / gain).clamp(-1.0, 1.0);
                if u >= 0.0 {
                    (back_yaw, u * 31.5)
                } else {
                    (s.yaw, (-u) * 31.5)
                }
            } else {
                (back_yaw, 31.5)
            };
            let (sx, sy, _) = exact_stick_for_yaw(aim_yaw, s.cam_yaw, mag);
            return (GamePad::new(A_BUTTON | Z_TRIG, sx, sy), true);
        }

        // Phase 1 entry (not yet in BLJ on carpet): default `desired_yaw = 14,050 <= 14,249`
        // (`WALL_START_YAW_3TURN_MAX`) so Phase 4A finishes its wall turn in 3 frames instead of 4
        // (`-1f` guaranteed wall-turn save), while still letting GA span `[12,800..15,800]`.
        let desired_yaw = (14_050 + ((g.stick_x as i32) * 14).clamp(-1250, 1750)) as i16;
        let yaw_err = desired_yaw.wrapping_sub(s.yaw);
        if yaw_err.unsigned_abs() > 400 {
            let (sx, sy, _) = exact_stick_for_yaw(desired_yaw, s.cam_yaw, 31.5);
            return (GamePad::new(0, sx, sy), true);
        }
        let back_yaw = s.yaw.wrapping_add(-0x8000_i16);
        let (sx, sy, _) = exact_stick_for_yaw(back_yaw, s.cam_yaw, 31.5);
        (GamePad::new(A_BUTTON | Z_TRIG, sx, sy), true)
    })
}

impl Objective for RrCarpetBlj {
    fn dense_keep(&self) -> DenseKeep {
        DenseKeep::Every { n: 2, air: true }
    }
    fn kind(&self) -> &'static str {
        "Tech::RrCarpetBlj"
    }
    fn key(&self) -> String {
        "Tech::RrCarpetBlj".into()
    }
    fn target_star(&self) -> Option<(i16, u8)> {
        Some((RR_COURSE, RR_STAR2_INDEX))
    }
    fn obj_weight(&self, b: &St) -> f64 {
        if Self::applies(b) { 40.0 } else { 0.0 }
    }
    fn base_criteria(&self, s: &St) -> bool {
        Self::applies(s)
    }
    fn ga_budget(&self) -> Option<GaBudget> {
        Some(GaBudget { population: 28, generations: 8, horizon: 140 })
    }
    fn precision(&self) -> Precision {
        Precision::Precise
    }
    fn kinship(&self) -> u32 {
        10
    }
    fn success_value(&self) -> f64 {
        35.0
    }
    fn eta(&self, s: &St, _start: &St, _mem: &mut Mem) -> Eta {
        if s.has_star(RR_COURSE, RR_STAR2_INDEX) {
            return Eta::Done;
        }
        if s.level as u32 != LEVEL_RR || s.area != 1 || !s.alive() || s.pos[1] < 1500.0 {
            return Eta::Lost;
        }

        // Phase 4C: PU(0,0) Big House roof -> Ground Pound Star #107 (`1..11f`).
        if on_big_house(s) {
            return Eta::Frames(1.0 + frames_for(s.hdist(BIG_HOUSE_STAR)));
        }

        // Phase 4B: Outer PU (`PU(-2,-2)` / `PU(-1,-1)`) 180° return turn (`14..32f`).
        if in_outer_pu(s) {
            let yaw_err = RETURN_YAW_NOMINAL.wrapping_sub(s.yaw).unsigned_abs() as f64;
            let pu_steps = if s.pos[0].abs() > 90_000.0 { 2.0 } else { 1.0 };
            return Eta::Frames(12.0 + yaw_err / 2048.0 + pu_steps * 2.0);
        }

        let h = (-s.forward_vel).max(0.0);
        let pinned = s.pos[0] <= WALL_PIN_X;

        // Phase 4A: On carpet wall at terminal speed (`h >= 880k`), turning to `LAUNCH_YAW_NOMINAL` (`35..44f`).
        if pinned && h >= TARGET_H_LO {
            let yaw_err = LAUNCH_YAW_NOMINAL.wrapping_sub(s.yaw).unsigned_abs() as f64;
            let cd = if s.action == ACT_WALKING { 0.0 } else { 4.0 };
            return Eta::Frames(35.0 + cd + yaw_err / 2048.0);
        }

        // Phases 2..3: Pinned at `x = -1576.0`, ramping `h` exponentially (`45..98f`).
        if pinned {
            let log_hops = (TARGET_H_NOMINAL / h.max(20.0)).ln().max(0.0) / 1.5_f32.ln();
            let trap_pen = if (1643.0..=2453.0).contains(&h) || (TRAP2_LO..=TRAP2_HI).contains(&h) {
                20.0
            } else {
                0.0
            };
            return Eta::Frames(45.0 + (log_hops as f64) * 2.0 + trap_pen);
        }

        // Phase 1: Carpet approach toward wall pin `(-1576.0, y, -70.82)` (`> 100f`).
        let wall_d = (s.pos[0] - WALL_X).max(0.0) + (s.pos[2] - WALL_Z).abs() * 0.5;
        let h_bonus = (h.min(200.0) as f64) * 0.04;
        Eta::Frames(100.0 + frames_for(wall_d) - h_bonus)
    }
    fn pad_overlay(&self) -> Option<PadOverlay> {
        Some(carpet_blj_overlay())
    }
    fn steer_target(&self, s: &St) -> Option<[f32; 3]> {
        if on_big_house(s) {
            Some(BIG_HOUSE_STAR)
        } else {
            Some([WALL_X, s.pos[1], WALL_Z])
        }
    }
    fn steer_button(&self, s: &St) -> u16 {
        if on_big_house(s) && s.hdist(BIG_HOUSE_STAR) <= 260.0 {
            A_BUTTON | Z_TRIG
        } else if in_pu_high(s) {
            R_TRIG
        } else {
            Z_TRIG
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::extra::tech::testkit::st;

    fn mk_rr(pos: [f32; 3], action: u32, fv: f32, yaw: i16) -> St {
        let mut s = st(LEVEL_RR, 1, pos, action);
        s.forward_vel = fv;
        s.yaw = yaw;
        s
    }

    #[test]
    fn rr_carpet_blj_applies_and_monotonic_eta_across_all_four_phases() {
        // Phase 1: approaching wall on rising carpet (`seed_us_rr107_carpetblj_m8f_115913` state)
        let p1 = mk_rr([-1140.0, 1824.0, -64.9], ACT_LONG_JUMP_LAND, -46.4, 15784);
        assert!(RrCarpetBlj::applies(&p1));

        // Phase 2: pinned at wall, Trap-1 pre-clearance (`h = 1638`, `y = 2058`)
        let p2 = mk_rr([-1576.0, 2058.0, -70.82], ACT_LONG_JUMP_LAND, -1638.0, 15784);
        assert!(RrCarpetBlj::applies(&p2));

        // Phase 3: pinned at wall, exponential ramp past Trap-2 (`h = 62,571`)
        let p3 = mk_rr([-1576.0, 2205.0, -70.82], ACT_LONG_JUMP_LAND, -62_571.0, 15784);
        assert!(RrCarpetBlj::applies(&p3));

        // Phase 4A: terminal speed (`h = 946,970`), turning toward launch yaw 8105
        let p4a_start = mk_rr([-1576.0, 2326.0, -70.82], ACT_WALKING, -946_970.0, 15784);
        let p4a_aimed = mk_rr([-1576.0, 2326.0, -70.82], ACT_WALKING, -946_970.0, LAUNCH_YAW_NOMINAL);
        assert!(RrCarpetBlj::applies(&p4a_start));

        // Phase 4B: PU(-2,-2) Big House roof -> 180° return turn -> PU(-1,-1)
        let p4b_pu2 = mk_rr([-134_259.3, 6451.0, -135_219.2], ACT_WALKING, -757_574.0, LAUNCH_YAW_NOMINAL);
        let p4b_pu2_turned = mk_rr([-134_259.3, 6451.0, -135_219.2], ACT_WALKING, -465_628.0, RETURN_YAW_NOMINAL);
        let p4b_pu1 = mk_rr([-68_611.9, 6451.0, -69_167.8], ACT_WALKING, -365_052.0, RETURN_YAW_NOMINAL);
        assert!(RrCarpetBlj::applies(&p4b_pu2));

        // Phase 4C: PU(0,0) Big House roof -> Star #107 collected (`Eta::Done`)
        let p4c = mk_rr([-4276.2, 6451.0, -4439.3], ACT_FREEFALL_LAND, -365_050.0, RETURN_YAW_NOMINAL);
        assert!(RrCarpetBlj::applies(&p4c));

        let mut done = p4c.clone();
        done.course_stars[(RR_COURSE - 1) as usize] |= 1 << RR_STAR2_INDEX;
        assert!(!RrCarpetBlj::applies(&done), "must not apply once RR:S2 is already collected");

        // Outside carpet/PU region: must not apply.
        let spawn = mk_rr([2645.0, -1833.0, 2071.0], ACT_WALKING, 0.0, 0);
        assert!(!RrCarpetBlj::applies(&spawn));

        let eta_f = |s: &St| match RrCarpetBlj.eta(s, &p1, &mut Mem::default()) {
            Eta::Frames(f) => f,
            other => panic!("expected Eta::Frames, got {other:?}"),
        };
        let chain = [
            eta_f(&p1),
            eta_f(&p2),
            eta_f(&p3),
            eta_f(&p4a_start),
            eta_f(&p4a_aimed),
            eta_f(&p4b_pu2),
            eta_f(&p4b_pu2_turned),
            eta_f(&p4b_pu1),
            eta_f(&p4c),
        ];
        for w in chain.windows(2) {
            assert!(
                w[1] < w[0],
                "ETA must strictly decrease across all 4 Carpet BLJ phases: {chain:?}"
            );
        }
        assert!(matches!(RrCarpetBlj.eta(&done, &p1, &mut Mem::default()), Eta::Done));
    }

    #[test]
    fn rr_carpet_blj_098_dialing_math_and_trap_guards() {
        // From h=657,347 targeting 986,020 (`1.50×` exact): 1 hop, 0 ticks of `0.98×`.
        assert_eq!(dial_098_plan(657_347.0, 986_020.0), (1, 0));

        // From h=657,347 targeting 966,300 (`1.47×` = `1.50 * 0.98`): 1 hop, 1 tick of `0.98×`.
        assert_eq!(dial_098_plan(657_347.0, 966_300.0), (1, 1));

        // Multi-hop dialing right past Trap-2 (`h = 27,813`, 9 hops out) hits ANY target in [885k..1.05M] within <=1.2%!
        for &tgt in &[885_000.0_f32, 945_000.0, 965_000.0, 986_020.0, 1_040_000.0] {
            let (hops, ticks) = dial_098_plan(27_813.0, tgt);
            assert!(hops >= 1 && ticks <= hops);
            let dialed = 27_813.0 * 1.5_f32.powi(hops as i32) * 0.98_f32.powi(ticks as i32);
            let rel_err = ((dialed - tgt) / tgt).abs();
            assert!(
                rel_err <= 0.015,
                "dial_098_plan(27813, {tgt}) -> ({hops},{ticks}) gave {dialed:.0} (rel_err={rel_err:.4})"
            );
        }

        // Overlay Trap-1 ceiling guard: at h=1638 on wall with y=2040 (< 2051), must hold Z (not A+Z)!
        let ov = RrCarpetBlj.pad_overlay().expect("pad_overlay");
        let low_y = mk_rr([-1576.0, 2040.0, -70.82], ACT_LONG_JUMP_LAND, -1638.0, 15784);
        let (pad_low, _) = ov.pad_keyed(&[low_y], &[GamePad::new(Z_TRIG, 0, 0)], GamePad::default());
        assert_eq!(pad_low.button, Z_TRIG, "must hold Z without A when y < 2051.0 at Trap-1 threshold");

        // Once y=2058 (>= 2051.0), overlay fires A+Z (`0xa000`) cleanly past Trap-1!
        let ok_y = mk_rr([-1576.0, 2058.0, -70.82], ACT_LONG_JUMP_LAND, -1638.0, 15784);
        let (pad_ok, _) = ov.pad_keyed(&[ok_y], &[GamePad::new(Z_TRIG, 0, 0)], GamePad::default());
        assert_eq!(pad_ok.button, A_BUTTON | Z_TRIG, "must fire A+Z once y >= 2051.0");

        // Trap-2 guard: at h=17,000 (`17000 * 1.5 = 25,500` inside `[25k..26.5k]`), 0x2000 frame applies non-zero stick!
        let pre_t2 = mk_rr([-1576.0, 2170.0, -70.82], ACT_LONG_JUMP, -17_000.0, 15784);
        let (pad_t2, _) = ov.pad_keyed(&[pre_t2], &[GamePad::new(A_BUTTON | Z_TRIG, 0, 0)], GamePad::default());
        assert_eq!(pad_t2.button, Z_TRIG);
        assert_ne!((pad_t2.stick_x, pad_t2.stick_y), (0, 0), "Trap-2 guard must apply 0.98x non-zero stick");
    }

    #[test]
    fn rr_carpet_blj_pu_return_yaw_dodge_avoids_cardinal_floor_traps() {
        fn approach_s16(cur: i16, target: i16, inc: i16) -> i16 {
            let diff = target.wrapping_sub(cur);
            if diff > inc {
                cur.wrapping_add(inc)
            } else if diff < -inc {
                cur.wrapping_sub(inc)
            } else {
                target
            }
        }

        // CW 0-decel spin from yaw=8105 -> -24604 (`h=742k`): must dodge yaw≈-87 (PU(-2,-5) trap)
        // AND yaw≈-16471 cleanly via a single -1000 AU dodge at yaw=1961 -> 961 -> -1087.
        let mut yaw = LAUNCH_YAW_NOMINAL;
        let mut cw_path = vec![yaw];
        for _ in 0..24 {
            if RETURN_YAW_NOMINAL.wrapping_sub(yaw).unsigned_abs() <= 128 {
                break;
            }
            let step = pu_return_step_yaw(yaw, RETURN_YAW_NOMINAL, 742_000.0);
            yaw = approach_s16(yaw, step, 2048);
            cw_path.push(yaw);
        }
        assert!(
            RETURN_YAW_NOMINAL.wrapping_sub(yaw).unsigned_abs() <= 128,
            "CW 0-decel spin must reach RETURN_YAW_NOMINAL, ended at {yaw} (path={cw_path:?})"
        );
        assert!(
            cw_path.contains(&961),
            "CW 0-decel spin must execute 1961 -> 961 dodge (path={cw_path:?})"
        );
        for &y in &cw_path {
            assert!(
                y.wrapping_sub(0).unsigned_abs() >= 450,
                "CW 0-decel spin must stay clear of yaw=0 / -87 PU(-2,-5) floor trap (hit {y} in {cw_path:?})"
            );
            assert!(
                y.wrapping_sub(-16_384).unsigned_abs() >= 450,
                "CW 0-decel spin must stay clear of yaw=-16384 cardinal trap (hit {y} in {cw_path:?})"
            );
        }

        // CCW 0-decel spin from yaw=8105 -> -24665 (`ret_err = +32766 > 0`): must dodge yaw≈+16297
        // (PU(-5,-2) floor trap) via a single +1000 AU dodge at yaw=14249 -> 15249 -> 17297.
        let ccw_target: i16 = -24_665;
        let mut yaw_ccw = LAUNCH_YAW_NOMINAL;
        let mut ccw_path = vec![yaw_ccw];
        for _ in 0..24 {
            if ccw_target.wrapping_sub(yaw_ccw).unsigned_abs() <= 128 {
                break;
            }
            let step = pu_return_step_yaw(yaw_ccw, ccw_target, 742_000.0);
            yaw_ccw = approach_s16(yaw_ccw, step, 2048);
            ccw_path.push(yaw_ccw);
        }
        assert!(
            ccw_target.wrapping_sub(yaw_ccw).unsigned_abs() <= 128,
            "CCW 0-decel spin must reach ccw_target, ended at {yaw_ccw} (path={ccw_path:?})"
        );
        assert!(
            ccw_path.contains(&15_249),
            "CCW 0-decel spin must execute 14249 -> 15249 dodge (path={ccw_path:?})"
        );
        for &y in &ccw_path {
            assert!(
                y.wrapping_sub(16_384).unsigned_abs() >= 450,
                "CCW 0-decel spin must stay clear of yaw=+16384 / +16297 PU(-5,-2) floor trap (hit {y} in {ccw_path:?})"
            );
        }

        // 2-decel (`h=465k < 680k`) must NOT insert the extra dodge frame (stays exact 16-step 7310M spin).
        let mut yaw_2d = LAUNCH_YAW_NOMINAL;
        let mut steps_2d = 0usize;
        while RETURN_YAW_NOMINAL.wrapping_sub(yaw_2d).unsigned_abs() > 128 && steps_2d < 24 {
            let step = pu_return_step_yaw(yaw_2d, RETURN_YAW_NOMINAL, 465_000.0);
            yaw_2d = approach_s16(yaw_2d, step, 2048);
            steps_2d += 1;
        }
        assert_eq!(steps_2d, 16, "2-decel spin must keep exact 16-step turn without extra dodge frame");

        // End-to-end overlay check at yaw=1961, h=742k: pad intendedYaw must land near 961 (not -87).
        let ov = RrCarpetBlj.pad_overlay().expect("pad_overlay");
        let pu_cw = mk_rr([-134_259.3, 6451.0, -135_219.2], ACT_WALKING, -742_000.0, 1961);
        let (pad_cw, _) = ov.pad_keyed(&[pu_cw.clone()], &[], GamePad::new(0, 0, 60));
        let (iyaw, _) = intended_yaw_for_stick(pad_cw.stick_x, pad_cw.stick_y, pu_cw.cam_yaw).unwrap();
        assert!(
            iyaw.wrapping_sub(961).unsigned_abs() <= 16,
            "overlay at PU yaw=1961 (h=742k) must aim ~961, got intendedYaw={iyaw}"
        );
    }

    #[test]
    fn rr_carpet_blj_phase4a_decoupled_stick_and_3turn_wall_start() {
        // Bug B: `g.stick_x` controls launch_yaw independently of `g.stick_y` (target_launch_h).
        let (yaw_a, h_a) = phase4a_launch_params(GamePad::new(0, -60, 0));
        let (yaw_b, h_b) = phase4a_launch_params(GamePad::new(0, 60, 0));
        assert_ne!(yaw_a, yaw_b, "stick_x must vary launch_yaw");
        assert_eq!(h_a, h_b, "stick_x must NOT affect target_launch_h");

        let (yaw_c, h_c) = phase4a_launch_params(GamePad::new(0, 40, -60));
        let (yaw_d, h_d) = phase4a_launch_params(GamePad::new(0, 40, 60));
        assert_eq!(yaw_c, yaw_d, "stick_y must NOT affect launch_yaw");
        assert!(h_d > h_c + 50_000.0, "stick_y must independently dial target_launch_h ({h_c} vs {h_d})");

        // Live overlay Phase 4A cooldown check: at consec_cd=3 and h=965k with fixed stick_x=+40,
        // stick_y=-40 (target_launch_h=927k) applies 0.98x trim while stick_y=+60 (977k) keeps (0,0).
        let ov = RrCarpetBlj.pad_overlay().expect("pad_overlay");
        let wall_cd = mk_rr([-1576.0, 2320.0, -70.82], ACT_LONG_JUMP_LAND, -965_000.0, 14_249);
        let cd3 = vec![GamePad::new(Z_TRIG, 0, 0); 3];
        let (pad_trim, _) = ov.pad_keyed(&[wall_cd.clone()], &cd3, GamePad::new(0, 40, -40));
        let (pad_hold, _) = ov.pad_keyed(&[wall_cd], &cd3, GamePad::new(0, 40, 60));
        assert_eq!(pad_trim.button, Z_TRIG);
        assert_ne!((pad_trim.stick_x, pad_trim.stick_y), (0, 0), "low stick_y must trigger 0.98x cooldown trim");
        assert_eq!(pad_hold, GamePad::new(Z_TRIG, 0, 0), "high stick_y must hold neutral 1.00x cooldown");

        // Phase 1 entry allows immediate wall BLJ start at yaw <= 14,249 (`WALL_START_YAW_3TURN_MAX`)
        // for the guaranteed -1f (3-turn instead of 4-turn) Phase 4A wall turn.
        let start_3turn = mk_rr([-1140.0, 1824.0, -64.9], ACT_WALKING, 0.0, WALL_START_YAW_3TURN_MAX);
        let (pad_start, _) = ov.pad_keyed(&[start_3turn], &[], GamePad::default());
        assert_eq!(
            pad_start.button,
            A_BUTTON | Z_TRIG,
            "Phase 1 must start BLJ immediately at yaw=14249 (3-turn wall start)"
        );

        // Starting Phase 1 at 7310M's 15,784 turns down toward 14,050 (<= 14,249) on default gene.
        let start_4turn = mk_rr([-1140.0, 1824.0, -64.9], ACT_WALKING, 0.0, 15_784);
        let (pad_align, _) = ov.pad_keyed(&[start_4turn.clone()], &[], GamePad::default());
        assert_eq!(pad_align.button, 0, "Phase 1 at yaw=15784 should align into <=14249 window on default gene");
        let (align_yaw, _) = intended_yaw_for_stick(pad_align.stick_x, pad_align.stick_y, start_4turn.cam_yaw).unwrap();
        assert!(
            align_yaw <= WALL_START_YAW_3TURN_MAX,
            "Phase 1 alignment target must be <= 14249, got {align_yaw}"
        );

        // Verify 3-turn Phase 4A from yaw=14249 vs 4-turn from yaw=15784.
        let count_wall_turns = |mut yaw: i16| -> usize {
            let mut turns = 0usize;
            for _ in 0..8 {
                let s = mk_rr([-1576.0, 2326.0, -70.82], ACT_WALKING, -946_970.0, yaw);
                let (pad, _) = ov.pad_keyed(&[s.clone()], &[], GamePad::default());
                if (pad.button & A_BUTTON) != 0 {
                    break;
                }
                let (iy, _) = intended_yaw_for_stick(pad.stick_x, pad.stick_y, s.cam_yaw).unwrap();
                let diff = iy.wrapping_sub(yaw);
                yaw = yaw.wrapping_add(diff.clamp(-2048, 2048));
                turns += 1;
            }
            turns
        };
        assert_eq!(count_wall_turns(WALL_START_YAW_3TURN_MAX), 3, "yaw=14249 must launch in 3 wall turns");
        assert_eq!(count_wall_turns(15_784), 4, "yaw=15784 takes 4 wall turns");
    }
}
