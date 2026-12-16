//! `Tech::ThiBlj` (`thiblj`): Tiny-Huge Island Huge Island (`LEVEL_THI`, area 1)
//! BLJs decoded from `tasvideos-7310M-120star.m64` (~54:56, `V077 THI:100c+S3` and
//! `V079 THI:S5`), working identically on both US and JP ROMs:
//!
//! 1. **Site 1 — Hillside Two-Stage Slope -> Red Coin Cave (`L13A3` `(400, -511, 760)`)**:
//!    Used twice in `7310M` (`V077` BLJ #1, peak `-250.3`; `V079` BLJ #4, peak `-373.4`):
//!    - **`thi-beach-hillside` (Stage A — Beach Steep Slope)**:
//!      `(-2600, -3150, 5475)`, facing `yaw = -6680`, floor normal `(-0.12, 0.44, 0.89)`.
//!      Pause-buffered BLJ (`START` on `ACT_LONG_JUMP_LAND` press frames while on the
//!      steep beach slope `ny < 0.72` at `-14..-95`) builds `-16 -> -23 -> -34 -> -50 -> -71`
//!      without sliding off the narrow beach face, leaping onto the mid-hill grass slope,
//!      where unbuffered 2-frame `A+Z` / `Z` chaining immediately rockets to `-250..-373`
//!      and straight into Red Coin Cave (`L13A3`).
//!    - **`thi-midhill-cave` (Stage B — Mid-Hill Grass Slope, zero pause)**:
//!      `(-1500, -2850, 4150)`, facing `yaw = -6680`, floor normal `(-0.03, 0.92, 0.39)`.
//!      Starts directly on the grass slope for archive cells already up the hill; pure
//!      2-frame alternating `A+Z` / `Z` builds `-76 -> -113 -> -169 -> -251 -> -373`
//!      in 7 frames directly to Red Coin Cave (`L13A3`).
//!
//! 2. **Site 2 — Low-Ceiling Overhang -> Island-Wide HyperWalk (`V077` BLJ #2, peak `-385.0`)**:
//!    - **`thi-overhang`**: right outside the Red Coin Cave exit ledge at
//!      `(-2340, -511, 4745)`, facing `yaw = +13262` on flat ground under the low
//!      overhang ceiling (`vy` bonks immediately on frame 1 of each long jump).
//!      Pure NO-PAUSE 2-frame `A+Z` / `Z` builds `-2.6 -> -385.0` in 25 frames, exiting
//!      into `ACT_WALKING` (`fv = -376`) for an island-wide `Tech::HyperWalk` around
//!      Huge Island (`(-4270, -511, 4072) -> (-2377, -619, -4815) -> (7015, -1535, -4591)`).
//!
//! 3. **Site 3 — East Ramp -> Koopa the Quick Flag (`V077` BLJ #3, peak `-128.3`)**:
//!    - **`thi-koopa-ramp`**: on the gentle `7°` east ramp at `(5735, -2047, -640)`,
//!      facing `yaw = -10` (facing `+z`, moving `-z` up the ramp, `fn = (0, 0.99, 0.12)`).
//!      Pure NO-PAUSE 2-frame `A+Z` / `Z` builds `-15 -> -128.3` straight into Koopa
//!      the Quick's Flag at `(7208, -1535, -6046)`.

use std::sync::Arc;

use obrrt_core::buttons::{A_BUTTON, B_BUTTON, R_TRIG, START_BUTTON, Z_TRIG};
use obrrt_core::layout::LEVEL_THI;
use obrrt_core::{DenseKeep, Eta, GaBudget, GamePad, Mem, Objective, PadOverlay, PadPolicy, Precision, St};

use crate::inverse::{exact_stick_for_yaw, rotate_pad_for_cam_yaw, stick_for_yaw_and_mag};

use super::blj::{
    self, ACT_CROUCH_SLIDE, ACT_LONG_JUMP, ACT_LONG_JUMP_LAND, CHAIN_BUILT, M_ON, M_SEEN,
    aligned_ok, build_eta, button, is_start, long_jumping, staged_overlay_custom, steer,
};
use super::pausebuf;

const ACT_WALKING: u32 = 0x0400_0440;
const ACT_BRAKING: u32 = 0x0400_0445;
const ACT_DECELERATING: u32 = 0x0400_044a;
/// Site-2 overhang launch crouch-slide coordinate on the `-511` ledge seam.
const OVERHANG_LAUNCH: [f32; 3] = [-2309.9, -511.0, 4751.0];
const OVERHANG_YAW: i32 = 13262;
/// Live JP WASM proved seam-aligned yaws in `[13240, 13570]` (specifically `13534..13553`)
/// chain `-40 -> -267` with `0.0u` X-slip, whereas forcing `13262` drifted `-175u` west.
const OVERHANG_YAW_MIN: i32 = 13240;
const OVERHANG_YAW_MAX: i32 = 13570;

#[inline]
fn overhang_target_yaw(cur_yaw: i16) -> i32 {
    let y = cur_yaw as i32;
    if (OVERHANG_YAW_MIN..=OVERHANG_YAW_MAX).contains(&y) {
        y
    } else {
        OVERHANG_YAW
    }
}

/// North edge of the `y = -511` THI Huge Island ledge (`(-4607, 4096) -> (-1023, 5120)`),
/// along which Site 2's exposed seam clamps `vel[1]` on frame 1 of each long jump.
#[inline]
pub fn overhang_z_edge(x: f32) -> f32 {
    5120.0 + (2.0 / 7.0) * (x + 1023.0)
}

#[inline]
fn yaw_to(a: [f32; 3], b: [f32; 3]) -> i32 {
    ((b[0] - a[0]).atan2(b[2] - a[2]) * 32768.0 / std::f32::consts::PI).round() as i32
}

#[inline]
fn yaw_err(a: i32, b: i32) -> u16 {
    ((a - b) as i16).unsigned_abs()
}

/// Exact discrete N64 stick for world `target_yaw` and desired SM64 `intendedMag`
/// (`r_scale` in `0..=32`, where `>= 31.5` maps to full-tilt via `exact_stick_for_yaw`,
/// and smaller values solve the quadratic SM64 stick curve via `stick_for_yaw_and_mag`).
fn stick_for_yaw_mag(target_yaw: i32, cam_yaw: i16, r_scale: f32) -> (i8, i8) {
    if r_scale >= 31.5 {
        let (rx, ry, _) = exact_stick_for_yaw(target_yaw as i16, cam_yaw, 31.5);
        return (rx, ry);
    }
    stick_for_yaw_and_mag(target_yaw as i16, cam_yaw, r_scale)
}

/// Huge Island area index inside `LEVEL_THI`.
pub const THI_HUGE_AREA: u8 = 1;
/// Red Coin Cave area index inside `LEVEL_THI`.
pub const THI_CAVE_AREA: u8 = 3;

/// One decoded Tiny-Huge Island BLJ site.
#[derive(Clone, Copy)]
pub struct ThiSpot {
    pub name: &'static str,
    /// Launch region center and activation radius.
    pub start: [f32; 3],
    pub start_radius: f32,
    /// Facing yaw for the BLJ (Mario faces downhill / away from travel direction).
    pub yaw: i32,
    /// Short run-up distance before `start` against `yaw`.
    pub run_up: f32,
    /// Exit destination (and optional area warp such as Red Coin Cave `L13A3`).
    pub goal: [f32; 3],
    pub goal_radius: f32,
    pub dest_area: Option<u8>,
    /// Backwards speed target for clean `Tech::HyperWalk` handoff.
    pub handoff: f32,
    /// Max speed to keep pressing `A` before releasing into free exit.
    pub stop_speed: f32,
    /// Rollout horizon (frames).
    pub horizon: usize,
    /// Auto-pause-buffer steep-slope (`ny < 0.72`) low-speed presses (`-14..-95`)
    /// so Mario doesn't slide off the narrow beach slope before leaping to Stage B.
    pub steep_pause: bool,
}

pub const THI_SPOTS: &[ThiSpot] = &[
    // Site 1 Stage A: Beach Steep Slope -> Stage B Mid-Hill -> Red Coin Cave (L13A3).
    ThiSpot {
        name: "thi-beach-hillside",
        start: [-2600.0, -3150.0, 5475.0],
        start_radius: 1200.0,
        yaw: -6680,
        run_up: 45.0,
        goal: [400.0, -511.0, 760.0],
        goal_radius: 450.0,
        dest_area: Some(THI_CAVE_AREA),
        handoff: 220.0,
        stop_speed: 400.0,
        horizon: 220,
        steep_pause: true,
    },
    // Site 1 Stage B: Mid-Hill Grass Slope -> Red Coin Cave (L13A3), zero pause.
    ThiSpot {
        name: "thi-midhill-cave",
        start: [-1500.0, -2850.0, 4150.0],
        start_radius: 1000.0,
        yaw: -6680,
        run_up: 45.0,
        goal: [400.0, -511.0, 760.0],
        goal_radius: 450.0,
        dest_area: Some(THI_CAVE_AREA),
        handoff: 220.0,
        stop_speed: 400.0,
        horizon: 180,
        steep_pause: false,
    },
    // Site 2: Ledge-Seam Overhang outside Red Coin Cave -> Island-Wide HyperWalk (-386).
    ThiSpot {
        name: "thi-overhang",
        start: OVERHANG_LAUNCH,
        start_radius: 900.0,
        yaw: OVERHANG_YAW,
        run_up: 45.0,
        goal: [-4270.0, -511.0, 4072.0],
        goal_radius: 500.0,
        dest_area: None,
        handoff: 350.0,
        stop_speed: 390.0,
        horizon: 90,
        steep_pause: false,
    },
    // Site 3: Gentle 7-deg East Ramp -> Koopa the Quick Flag (7208, -1535, -6046).
    ThiSpot {
        name: "thi-koopa-ramp",
        start: [5735.0, -2047.0, -640.0],
        start_radius: 1000.0,
        yaw: -10,
        run_up: 50.0,
        goal: [7208.0, -1535.0, -6046.0],
        goal_radius: 550.0,
        dest_area: None,
        handoff: 110.0,
        stop_speed: 220.0,
        horizon: 180,
        steep_pause: false,
    },
];

/// Setup point `run_up` before `spot.start` against `spot.yaw`.
fn pre_point(spot: &ThiSpot) -> [f32; 3] {
    let r = spot.yaw as f32 * std::f32::consts::TAU / 65536.0;
    [
        spot.start[0] - spot.run_up * r.sin(),
        spot.start[1],
        spot.start[2] - spot.run_up * r.cos(),
    ]
}

/// Re-jump detector extending `blj::rejump` to also recognize same-frame low-ceiling
/// overhang landings (`ACT_LONG_JUMP_LAND -> ACT_LONG_JUMP_LAND` where the ceiling
/// clamps `vy` to `<= 0` on frame 1 while `forward_vel` still jumps `~1.5x`).
fn thi_rejump(pa: u32, pfv: f32, s: &St) -> bool {
    if pa != ACT_LONG_JUMP_LAND || !long_jumping(s) || pfv >= -1.0 {
        return false;
    }
    let ratio_ok = (s.forward_vel - 1.5 * pfv).abs() <= 6.0 && s.forward_vel < pfv - 1.2;
    if !ratio_ok {
        return false;
    }
    // Either airborne / rising (normal slope/ramp BLJ) or same-frame ceiling-bonk landing.
    s.action == ACT_LONG_JUMP || s.vel[1] > 20.0 || s.action == ACT_LONG_JUMP_LAND
}

/// Per-frame BLJ chain tracker (mirrors `blj::chain_step`, using [`thi_rejump`] so
/// Site 2's same-frame ceiling-bonk re-jumps are credited cleanly).
pub fn thi_chain_step(s: &St, mem: &mut Mem) -> f32 {
    if mem.flags & M_SEEN != 0 {
        if thi_rejump(mem.f[0] as u32, mem.f[1] as f32, s) {
            mem.flags |= M_ON;
        }
        if mem.flags & M_ON != 0 && long_jumping(s) {
            mem.f[2] = mem.f[2].max(-s.forward_vel as f64);
        }
    }
    mem.flags |= M_SEEN;
    mem.f[0] = s.action as f64;
    mem.f[1] = s.forward_vel as f64;
    mem.f[2] as f32
}

/// Steep-slope auto pause-buffer wrapper for Site 1 Stage A (`thi-beach-hillside`):
/// - Respects `OBRRT_PAUSE_BUF=0` (disabled if explicitly turned off).
/// - On `ACT_LONG_JUMP_LAND` press frames when `floor_normal[1] < 0.72` (steep beach
///   slope) and `14.0 <= -forward_vel < 95.0` (not wall-stalled), automatically injects
///   `START_BUTTON` + 3-frame `pausebuf::TAIL` so Mario holds the narrow slope without
///   needing 4 consecutive lucky genome `B_BUTTON` rolls.
/// - Once Mario leaps onto Stage B (`ny >= 0.72`, mid-hill grass slope), automatically
///   reverts to fast unbuffered 2-frame `A+Z` / `Z` chaining (still allowing genome
///   `B_BUTTON` selective buffering via `pausebuf::maybe_min(..., 14.0)`).
fn wrap_thi_pause(inner: PadOverlay, steep_pause: bool) -> PadOverlay {
    let base = pausebuf::maybe_min(inner, 14.0);
    if !steep_pause || obrrt_core::flags::var("OBRRT_PAUSE_BUF").ok().as_deref() == Some("0") {
        return base;
    }
    PadOverlay::keyed(move |traj, played, genome| {
        // Check if an auto steep-slope pause sequence is already mid-tail.
        if let Some(j) = played
            .iter()
            .rposition(|p| p.button & (A_BUTTON | START_BUTTON) == A_BUTTON | START_BUTTON)
        {
            let tail = pausebuf::TAIL;
            let k = played.len() - 1 - j;
            if k < tail.len() && played[j + 1..].iter().zip(tail).all(|(p, t)| p.button == t) {
                return (GamePad::new(tail[k], 0, 0), false);
            }
        }
        let (pad, key) = base.pad_keyed(traj, played, genome);
        let Some(s) = traj.last() else {
            return (pad, key);
        };
        let stalled = traj.len() >= 2
            && traj[traj.len() - 2].play_mode == 0
            && s.action == ACT_LONG_JUMP_LAND
            && {
                let a = traj[traj.len() - 2].pos;
                let b = s.pos;
                (a[0] - b[0]).abs() + (a[2] - b[2]).abs() < 1.0
            };
        let on_steep_beach = s.play_mode == 0
            && s.action == ACT_LONG_JUMP_LAND
            && pad.button & A_BUTTON != 0
            && pad.button & START_BUTTON == 0
            && s.floor_normal[1] < 0.72
            && (-s.forward_vel >= 14.0 && -s.forward_vel < 95.0)
            && !stalled;
        if on_steep_beach {
            return (
                GamePad::new((pad.button & !B_BUTTON) | START_BUTTON, pad.stick_x, pad.stick_y),
                key,
            );
        }
        (pad, key)
    })
}

/// Decoded 30-frame Site-2 ledge-seam BLJ chain `(button, stick_x, stick_y, ref_cam_yaw)`
/// from `(-2309.9, -511.0, 4751.0)` (`ACT_CROUCH_SLIDE`, `yaw=13262`, `fv~=13.0`) to
/// `fv=-386.33` (`ACT_LONG_JUMP_LAND` -> `Tech::HyperWalk` exit). Rotated live by
/// `rotate_pad_for_cam_yaw(..., ref_cam_yaw, s.cam_yaw)` so it works from any camera yaw
/// on both US and JP ROMs, with small GA stick perturbations around each frame!
const OVERHANG_CHAIN: &[(u16, i8, i8, i16)] = &[
    (0xa000, -66,  33, 5054),
    (0x2000, -57,  45, 5022),
    (0x2000, -60,  63, 5038),
    (0x2000,-102,  81, 5038),
    (0xa000,-127, 127, 5038),
    (0x2000, -59,  32, 5022),
    (0x2000, -50,  77, 5038),
    (0xa000,-113, 103, 5054),
    (0x2000, -68,  49, 5038),
    (0x2000, -82,  95, 5070),
    (0xa000, -69,  82, 5086),
    (0x2000, -69, 123, 5070),
    (0xa000, -98,  67, 5086),
    (0x2000, -56,  48, 5070),
    (0x2000,   0,   0, 5117),
    (0xa000, -70,  46, 5181),
    (0x2000,-127, 124, 5165),
    (0xa000,-121,  82, 5235),
    (0x2000, -63,  34, 5235),
    (0xa000,-124,  51, 5235),
    (0x2000, -66,  26, 5235),
    (0xa000,  -4, -29, 5375),
    (0x2000,-127, 117, 5360),
    (0xa000, -50,  11, 5360),
    (0x2000, -38,  -9, 5360),
    (0xa000,   5,-123, 5360),
    (0x2000,  28,-127, 5360),
    (0xa000, -15,-126, 5804),
    (0x2000,-126,  13, 5790),
    (0x8000,   0,   0, 5775),
];

/// Centered deadzone mapping `v in -127..=127` to `0` inside `|v| <= dead` and
/// `(v - dead*sign) / div` outside, so Gen 0 frequently samples the exact nominal
/// `OVERHANG_CHAIN` while mutations still smoothly perturb any frame!
#[inline]
fn dz(v: i32, dead: i32, div: i32) -> i32 {
    if v.abs() <= dead {
        0
    } else {
        (v - dead * v.signum()) / div
    }
}

/// Raw stick tilt helper matching SM64's `±6` deadzone offset (`tilt` in `0..=127`).
#[inline]
fn stick_tilt_yaw(target_yaw: i32, cam_yaw: i16, tilt: f32) -> (i8, i8) {
    let rel = (target_yaw as i16).wrapping_sub(cam_yaw) as f32 * std::f32::consts::TAU / 65536.0;
    let t = (tilt - 6.0).max(0.0);
    let raw = |v: f32| {
        if v.abs() < 0.5 {
            0i8
        } else {
            (v + 6.0 * v.signum()).round().clamp(-127.0, 127.0) as i8
        }
    };
    (raw(t * rel.sin()), raw(-t * rel.cos()))
}

/// Analytical closed-form stick solver for Site 2's exposed cliff-edge seam BLJ:
///
/// On `ACT_LONG_JUMP` / `ACT_LONG_JUMP_LAND`, SM64 executes 4 quarter-steps along
/// `vel = fv * (sin(yaw), cos(yaw)) + sw * (cos(yaw), -sin(yaw))` where
/// `sw = 10.0 * sin(intendedYaw - yaw) * (intendedMag / 32.0)`.
/// To freeze on Quarter-Step 1 against the `z = overhang_z_edge(x)` seam (`y = -511, vy = -2`),
/// Quarter-Step 1 must land at `dz_1 ~= +0.85` north of the edge. Solving
/// `dz_now + 0.25 * (fv_next * (cos(y) - 2/7*sin(y)) - sw * (sin(y) + 2/7*cos(y))) = target_dz`
/// for `sw` centers the GA right inside the narrow seam-bonk window at EVERY speed rung from
/// `-2.6` all the way to `-386.33`!
/// - `genome.stick_x` perturbs `sw` around `sw_center` by `±4.8` (covering the entire seam band).
/// - `genome.stick_y >= 0` selects the Back-NW branch (`cos < 0`, speed-preserving);
///   `genome.stick_y < 0` selects the Front-NE branch (`cos > 0`, needed at `-121..-386`!).
#[inline]
fn overhang_seam_stick(s: &St, fv_next: f32, sw_gene: i32, front_branch: bool) -> (i8, i8) {
    let r = s.yaw as f32 * std::f32::consts::TAU / 65536.0;
    let (sy, cy) = (r.sin(), r.cos());
    let dz_now = s.pos[2] - overhang_z_edge(s.pos[0]);
    let denom = (0.25 * (sy + (2.0 / 7.0) * cy)).max(0.1);
    let target_dz = if s.action == ACT_LONG_JUMP && fv_next <= -40.0 {
        0.45
    } else if fv_next <= -40.0 {
        0.65
    } else if fv_next <= -20.0 {
        0.35
    } else {
        0.85
    };
    let sw_center = (0.25 * fv_next * (cy - (2.0 / 7.0) * sy) + dz_now - target_dz) / denom;
    let sw = (sw_center + (sw_gene as f32 / 127.0) * 7.5).clamp(-9.95, 9.95);
    // Allow half/quarter-tilt pure-sideways sticks (matching TAS OVERHANG_CHAIN mag=7..17
    // starting at sb=2->3 `fv_next <= -20.0`) with genome modulation between `min_r` and
    // full-tilt `32.0` on both Back-NW and Front-NE branches so small `sw` does not inject
    // ±1.5 u/f of unintended cos(rel) fv drift while full-tilt remains reachable.
    let min_r = (sw.abs() * 3.2).clamp(6.0, 32.0);
    let r_scale = if fv_next <= -20.0 {
        let frac = ((sw_gene.abs() as f32) / 127.0).clamp(0.0, 1.0);
        (min_r + frac * (32.0 - min_r)).clamp(6.0, 32.0)
    } else {
        32.0
    };
    let theta = (sw / (10.0 * (r_scale / 32.0))).clamp(-0.995, 0.995).asin();
    let theta_u = (theta * 32768.0 / std::f32::consts::PI).round() as i32;
    let wyaw = if !front_branch {
        // Back-NW branch: sin(PI - theta) = +sin(theta) = sw/10, cos <= 0.
        (s.yaw as i32).wrapping_add(32768).wrapping_sub(theta_u)
    } else {
        // Front-NE branch: sin(theta) = sw/10, cos >= 0.
        (s.yaw as i32).wrapping_add(theta_u)
    };
    stick_for_yaw_mag(wyaw, s.cam_yaw, r_scale)
}

// At integer X = -1027 - 7n the floor edge is Z = 5119 - 2n
// plus 1/7. The underside extends that far only when the separation
// of the two edges covers 1/7, up to its west vertex at X = -2578.
fn seam_index(x: f32) -> Option<f32> {
    let n = ((-1027.5 - x) / 7.0).round();
    (111.0..=221.0).contains(&n).then_some(n)
}

/// Enter the lip on the second quarter-step. The first step must
/// advance, then the low underside stops ascent at y = -503.5.
fn launch_bonk(s: &St) -> Option<(i8, i8)> {
    let angle = (s.yaw & !15) as f32 * std::f32::consts::TAU / 65536.0;
    let (sy, cy) = angle.sin_cos();
    let base = 1.5 * s.forward_vel - 0.35;
    let n = seam_index(s.pos[0] + 0.5 * base * sy)?;
    // Leave clearance inside the near corner for stick quantization.
    let dx = -1027.94 - 7.0 * n - s.pos[0];
    let dz = 5119.06 - 2.0 * n - s.pos[2];
    let side = (dx * cy - dz * sy) * 0.2;
    let along = (2. * (dx * sy + dz * cy) - base) / 1.5;
    if side.hypot(along) > 1. {
        return None;
    }
    let yaw = s.yaw as i32 + (side.atan2(along) * 32768.0 / std::f32::consts::PI).round() as i32;
    Some(stick_for_yaw_mag(yaw, s.cam_yaw, 32. * side.hypot(along)))
}

/// The ledge and the underside have slightly different gradients (2/7 vs
/// 444/1555). After s16 truncation their overlap is one unit wide every
/// seven units of X. Aim a quarter-step into the nearest such square.
/// A bonk cancels translation, so use the *live* position on every hop.
fn seam_pin(s: &St, launch: bool) -> Option<(i8, i8)> {
    if s.forward_vel > -16.0 || s.pos[1] != -511.0 || yaw_err(s.yaw as i32, OVERHANG_YAW) > 800 {
        return None;
    }
    let angle = (s.yaw & !15) as f32 * std::f32::consts::TAU / 65536.0;
    let (sy, cy) = angle.sin_cos();
    // update_air_without_turn: drag and the backwards soft cap.
    let base = s.forward_vel * if launch { 1.5 } else { 1.0 } + 2.35;
    if !launch && base < -240.0 && base > -300.0 {
        // Let the penultimate landing advance along the ledge. Brake
        // longitudinally to leave space for the final west-edge bonk.
        let sw = (s.pos[2] - overhang_z_edge(s.pos[0]) - 0.80 + 0.25 * (base + 1.5) * (cy - sy * 2.0 / 7.0)) * 4.0
            / (sy + cy * 2.0 / 7.0);
        let turn = (sw / 10.0).clamp(-1., 1.).asin();
        return Some(stick_for_yaw_mag(
            s.yaw as i32 + (turn * 32768.0 / std::f32::consts::PI) as i32,
            s.cam_yaw,
            32.0,
        ));
    }
    let x = s.pos[0] + base * sy * 0.25;
    let z = s.pos[2] + base * cy * 0.25;
    let n = seam_index(x)?;
    // Use the eastern side of the square on the penultimate launch:
    // excess speed here overshoots the finite ceiling on the final hop.
    let bias = if launch && base < -240.0 && base > -300.0 {
        0.44
    } else {
        0.0
    };
    let tx = -1027.5 - 7.0 * n + bias;
    let tz = 5119.5 - 2.0 * n + bias;

    // Invert the longitudinal (1.5) and transverse (10) accelerations.
    let side = ((tx - x) * cy - (tz - z) * sy) * 0.4;
    let along = ((tx - x) * sy + (tz - z) * cy) * (4.0 / 1.5);
    let limit = (1.0 - side * side).max(0.0).sqrt();
    let f = along.clamp(-limit, limit);
    if side.abs() > 1.0 || (along - f).abs() > 1.2 {
        return None;
    }
    let yaw = s.yaw as i32 + (side.atan2(f) * 32768.0 / std::f32::consts::PI).round() as i32;
    Some(stick_for_yaw_mag(yaw, s.cam_yaw, 32.0 * f.hypot(side)))
}

// The Goomba shelf is outside the local setup radius. Only extend the
// rollout for a live unfinished rematch, never during the other THI stars.
fn race_approach(s: &St) -> bool {
    s.cam_selection & 4 != 0
        && !s.has_star(s.course, 2)
        && !s.has_star(s.course, 6)
        && (-4100.0..=-1400.0).contains(&s.pos[0])
        && (2100.0..=4650.0).contains(&s.pos[2])
        && (-525.0..=-200.0).contains(&s.pos[1])
        && s.objects()
            .iter()
            .any(|o| o.bhv_name() == "bhvKoopa" && o.action == 3 && (o.beh_params >> 16) & 255 == 3)
        && s.objects()
            .iter()
            .any(|o| o.bhv_name() == "bhvKoopaRaceEndpoint" && o.value == 0)
}

/// Route via the live giant pair and their blue drops. Stick mutations
/// trim the approach, while B with full stick permits a manual dive.
fn approach_pad(traj: &[St], genome: GamePad) -> GamePad {
    let s = traj.last().unwrap();
    if genome.button & B_BUTTON != 0 && genome.stick_y.unsigned_abs() > 100 {
        return GamePad::new(
            genome.button & (A_BUTTON | B_BUTTON | Z_TRIG),
            genome.stick_x,
            genome.stick_y,
        );
    }
    let steer = |target, button| {
        let (x, y) = stick_tilt_yaw(
            yaw_to(s.pos, target) + dz(genome.stick_x as i32, 48, 1) * 6,
            s.cam_yaw,
            127.,
        );
        GamePad::new(button, x, y)
    };
    let blue = s
        .objects()
        .iter()
        .filter(|o| o.interact_type == obrrt_core::layout::INTERACT_COIN && o.value == 5 && s.dist(o.pos) < 700.)
        .min_by(|a, b| s.dist(a.pos).total_cmp(&s.dist(b.pos)));
    if let Some(o) = blue {
        return steer(o.pos, 0);
    }
    const DIVE_SLIDE: u32 = 0x0088_0456;
    const POUND: u32 = 0x0080_08a9;
    const TURN: u32 = 0x0000_0443;
    if s.pos[2] < 3300. && !traj.iter().any(|t| t.action == POUND) {
        let mut center = [0.; 3];
        let mut count = 0;
        for o in s.objects().iter().filter(|o| {
            o.bhv_name() == "bhvGoomba"
                && (o.beh_params >> 16) & 255 == 1
                && o.intangible_timer == 0
                && o.pos[0] < -2600.
                && (2000.0..3300.0).contains(&o.pos[2])
        }) {
            center[0] += o.pos[0];
            center[2] += o.pos[2];
            count += 1;
        }
        if count > 0 {
            center[0] /= count as f32;
            center[2] /= count as f32;
            // Clear the wall tip before cutting back into the pair. Carry
            // the dialogue exit speed through a slide and jump kick.
            if s.pos[0] > -2950. && s.forward_vel > 48. {
                let tip = [-2950., -511., 2950.];
                let buttons = match s.action {
                    obrrt_core::layout::ACT_IDLE | ACT_CROUCH_SLIDE => Z_TRIG | obrrt_core::buttons::U_CBUTTONS,
                    _ => A_BUTTON | B_BUTTON,
                };
                return steer(tip, buttons);
            }
            if s.action == TURN || s.hdist(center) < 110. {
                return GamePad::new(A_BUTTON | Z_TRIG, 0, 0);
            }
            if s.hdist(center) < 165. && s.forward_vel > 16. {
                return steer([2. * s.pos[0] - center[0], 0., 2. * s.pos[2] - center[2]], 0);
            }
            return steer(center, 0);
        }
    }
    let line = [-2460., -511., 4650.];
    let button = if s.action == ACT_WALKING
        && s.forward_vel >= 29.
        && yaw_err(s.yaw as i32, yaw_to(s.pos, line)) < 300
        && s.hdist(line) > 1250.
    {
        B_BUTTON
    } else if s.action == DIVE_SLIDE {
        A_BUTTON
    } else {
        0
    };
    steer(line, button)
}

/// Dedicated deterministic-nominal + GA-perturbation overlay for Site 2 (`thi-overhang`):
/// 1. Ensures Mario camera parity (`sSelectionFlags` bit 0 == 0 via `R_TRIG` if needed).
/// 2. Approaches `OVERHANG_LAUNCH` (`(-2309.9, -511.0, 4751.0)`), decelerating smoothly
///    without ever dipping below `fv = 12` near the cliff edge (avoiding `ACT_LEDGE_CLIMB_DOWN`),
///    and triggers `Z_TRIG` right before the seam facing `yaw ~= 13262`.
/// 3. From `ACT_CROUCH_SLIDE` onward, plays the camera-rotated `OVERHANG_CHAIN` nominal
///    with focused GA stick perturbations; when resuming a mid-chain archive cell (`mid_chain`),
///    gives the GA full 360° raw stick authority on every `ACT_LONG_JUMP` / `ACT_LONG_JUMP_LAND`
///    frame (handling both the `-15000` NW pull and `+5400` NE seam-wedge angles across all 11
///    speed rungs!) while managing `A+Z` / `Z` timing deterministically until `fv <= -stop_speed`.
fn overhang_overlay(stop_speed: f32) -> PadOverlay {
    PadOverlay::keyed(move |traj, played, genome| {
        let s = traj.last().unwrap();
        let prev_btn = played.last().map_or(s.prev_button, |p| p.button);
        let held_a = prev_btn & A_BUTTON != 0;
        let held_z = prev_btn & Z_TRIG != 0;
        let held_r = prev_btn & R_TRIG != 0;
        let mid_chain = long_jumping(&traj[0]) && traj[0].forward_vel < 0.0;
        let seam_crouch = |t: &St| -> bool {
            if t.action != ACT_CROUCH_SLIDE {
                return false;
            }
            let dz = t.pos[2] - overhang_z_edge(t.pos[0]);
            (-3.5..=1.5).contains(&dz)
                && yaw_err(t.yaw as i32, overhang_target_yaw(t.yaw)) <= 800
                && (-2480.0..=-2250.0).contains(&t.pos[0])
        };
        let cs_idx = traj.iter().position(seam_crouch);
        let begun = mid_chain
            || cs_idx.is_some()
            || traj.iter().any(|t| {
                long_jumping(t) && (t.forward_vel < 0.0 || (t.pos[1] <= -490.0 && t.vel[1] <= 0.0))
            });

        let gsx = genome.stick_x as i32;
        let gsy = genome.stick_y as i32;

        // Phase 2a: from ACT_CROUCH_SLIDE, play the full camera-rotated 30-frame OVERHANG_CHAIN
        // when starting right on OVERHANG_LAUNCH (deterministically reaching -386.33!), or just
        // the initial 6-frame launch before handing off to the adaptive closed-form seam solver.
        if let Some(c0) = cs_idx
            && (s.action == ACT_CROUCH_SLIDE || long_jumping(s))
        {
            if s.action == ACT_LONG_JUMP_LAND && -s.forward_vel >= stop_speed {
                return (GamePad::new(0, 0, 0), true);
            }
            let dz_c0 = traj[c0].pos[2] - overhang_z_edge(traj[c0].pos[0]);
            let exact_nominal = traj[c0].hdist(OVERHANG_LAUNCH) < 6.0
                && (-1.45..=-1.15).contains(&dz_c0)
                && yaw_err(traj[c0].yaw as i32, OVERHANG_YAW) <= 150
                && (12.0..=14.2).contains(&traj[c0].forward_vel);
            let bonked_qs1 = traj.get(c0 + 1).is_some_and(|t| {
                t.action == ACT_LONG_JUMP && t.pos[1] <= -500.0 && t.vel[1] <= 0.0
            });
            let cam_ok = ((traj[c0].cam_yaw as i32 - OVERHANG_CHAIN[0].3 as i32) as i16).unsigned_abs() <= 600;
            if !exact_nominal
                && s.action == ACT_CROUCH_SLIDE
                && !held_a
                && gsx.abs() < 96
                && gsy.abs() < 96
                && let Some((x, y)) = launch_bonk(s)
            {
                return (GamePad::new(A_BUTTON | Z_TRIG, x, y), true);
            }
            let near_nominal = (exact_nominal && cam_ok) || bonked_qs1;
            let idx = traj.len() - 1 - c0;
            let use_chain = if near_nominal && (exact_nominal || s.forward_vel > -80.0) {
                idx < OVERHANG_CHAIN.len()
            } else {
                idx < 6 && s.forward_vel >= -1.0
            };
            if use_chain {
                let (mut btn, rx, ry, rcam) = OVERHANG_CHAIN[idx];
                if s.action == ACT_CROUCH_SLIDE {
                    btn = Z_TRIG | if held_a { 0 } else { A_BUTTON };
                } else if s.action == ACT_LONG_JUMP {
                    btn = Z_TRIG;
                } else if s.action == ACT_LONG_JUMP_LAND {
                    if exact_nominal && (idx == 14 || idx == OVERHANG_CHAIN.len() - 1) {
                        btn = if idx == 14 { Z_TRIG } else { 0 };
                    } else if s.forward_vel < 0.0 && !held_a {
                        btn = A_BUTTON | Z_TRIG;
                    } else {
                        btn = Z_TRIG;
                    }
                }
                let rot = rotate_pad_for_cam_yaw(GamePad::new(btn, rx, ry), rcam, s.cam_yaw);
                let (sx, sy) = if rx == 0 && ry == 0 {
                    (0, 0)
                } else {
                    let cam_diff = ((s.cam_yaw as i32 - rcam as i32) as i16).unsigned_abs();
                    let (dead, div) = if cam_diff > 256 && idx == 0 {
                        (16, 4)
                    } else if exact_nominal {
                        (40, 12)
                    } else {
                        (24, 6)
                    };
                    let dx = dz(gsx, dead, div);
                    let dy = dz(gsy, dead, div);
                    (
                        (rot.stick_x as i32 + dx).clamp(-127, 127) as i8,
                        (rot.stick_y as i32 + dy).clamp(-127, 127) as i8,
                    )
                };
                return (GamePad::new(btn, sx, sy), true);
            }
        }

        // Phase 2b: mid-chain archive cell resume (or beyond OVERHANG_CHAIN).
        // Full 360° raw genome stick authority on every jump/air frame with deterministic A+Z / Z
        // chaining so the GA freely hits both NW seam-pull (~240-260°) and NE wedge (~10-50°) windows!
        if seam_crouch(s) {
            let syaw = -15741 + gsx * 32;
            let (sx, sy) = stick_for_yaw_mag(syaw, s.cam_yaw, 32.0);
            let btn = Z_TRIG | if held_a { 0 } else { A_BUTTON };
            return (GamePad::new(btn, sx, sy), true);
        }
        if begun && long_jumping(s) {
            if s.action == ACT_LONG_JUMP_LAND && -s.forward_vel >= stop_speed {
                return (GamePad::new(0, 0, 0), true);
            }
            if gsx.abs() < 96
                && gsy.abs() < 96
                && genome.button & B_BUTTON == 0
                && (s.action == ACT_LONG_JUMP || !held_a)
                && let Some((x, y)) = seam_pin(s, s.action == ACT_LONG_JUMP_LAND)
            {
                let button = if s.action == ACT_LONG_JUMP {
                    Z_TRIG
                } else {
                    Z_TRIG | A_BUTTON
                };
                return (GamePad::new(button, x, y), true);
            }
            let front_thresh = if s.pos[0] < -2415.0 { -40.0 } else { -70.0 };
            if s.action == ACT_LONG_JUMP {
                // Air frame uses `gsy` (zero-centered, decoupled); even-symmetric `gsx.abs() > 55`
                // flips branch without correlating with `sign(gsx)` on the launch frame!
                let front = (s.forward_vel <= front_thresh) ^ (gsx.abs() > 55 || (genome.button & A_BUTTON) != 0);
                let (sx, sy) = overhang_seam_stick(s, s.forward_vel, gsy, front);
                return (GamePad::new(Z_TRIG, sx, sy), true);
            }
            // ACT_LONG_JUMP_LAND
            if s.forward_vel < 0.0 && !held_a {
                // Allow optional 1-frame neutral floor slide (like TAS f=97418 at fv=-27) via B
                // to shift off dead integer coordinates along the seam.
                if (genome.button & B_BUTTON) != 0
                    && s.forward_vel < -12.0
                    && s.forward_vel > -100.0
                    && s.action_timer < 2
                {
                    return (GamePad::new(Z_TRIG, 0, 0), true);
                }
                let front = (s.forward_vel <= front_thresh) ^ (gsy.abs() > 55 || (genome.button & B_BUTTON) != 0);
                let (sx, sy) = overhang_seam_stick(s, 1.5 * s.forward_vel, gsx, front);
                return (GamePad::new(A_BUTTON | Z_TRIG, sx, sy), true);
            }
            return (GamePad::new(Z_TRIG, 0, 0), true);
        }

        // Phase 2c: exited long jump after chain began -> hand off to genome (HyperWalk exit).
        if begun {
            return (genome, true);
        }

        // Phase 1: fast 18-frame cross-track PD lock onto the exact 13262 ray through OVERHANG_LAUNCH!
        let r_btn = if s.cam_selection != 0 && (s.cam_selection & 1) != 0 && !held_r {
            R_TRIG
        } else {
            0
        };
        let gx = dz(gsx, 36, 1);
        let gy = dz(gsy, 36, 1);
        let dx = gx as f32 * 0.04;
        let tx = OVERHANG_LAUNCH[0] + dx;
        // Aim ACT_WALKING -0.30u south of OVERHANG_LAUNCH[2] (dz_before_cs ≈ -1.60) so
        // pressing Z_TRIG (+0.30u north step) lands ACT_CROUCH_SLIDE dead-center at dz ≈ -1.30
        // for the exact US/JP Frame-1 ceiling bonk (y = -503.5) with zero 45f pop-up!
        let tz = (OVERHANG_LAUNCH[2] - 0.30) + dx * (2.0 / 7.0) + gy as f32 * 0.008;
        let target = [tx, OVERHANG_LAUNCH[1], tz];
        let aim_yaw = overhang_target_yaw(s.yaw);
        if s.action == ACT_CROUCH_SLIDE {
            // Unaligned/distant crouch-slide (e.g. cell arriving from Goomba blue coins at dz=-26,
            // yaw=9844): never fire open-air A+Z off the cliff; steer away from the seam to recover
            // onto ACT_WALKING safely on the -511 ledge!
            let (sx, sy) = stick_tilt_yaw(aim_yaw + 10000 + gx * 8, s.cam_yaw, 127.0);
            return (GamePad::new(r_btn, sx, sy), false);
        }
        let r = aim_yaw as f32 * std::f32::consts::TAU / 65536.0;
        let (sin13, cos13) = (r.sin(), r.cos());
        let slope13 = cos13 / sin13;
        let pre = [tx - 150.0 * sin13, OVERHANG_LAUNCH[1], tz - 150.0 * cos13 - 2.0];
        // Bleed excess dive speed before the turn. Braking once on the
        // launch ray leaves too little room to turn at 0x800 per frame.
        if s.forward_vel > 19.0
            && s.hdist(pre) > 75.
            && s.hdist(target) < 400.
            && yaw_err(s.yaw as i32, yaw_to(s.pos, pre)) < 1400
        {
            return (GamePad::new(r_btn, 0, 0), false);
        }
        let d_t = s.hdist(target);

        if d_t > 205.0
            || s.pos[0] > tx + 10.0
            || (s.pos[0] > pre[0] && yaw_err(s.yaw as i32, aim_yaw) > 4000 && s.pos[2] > tz)
        {
            let ty = yaw_to(s.pos, pre) + gx * 4;
            let (sx, sy) = stick_tilt_yaw(ty, s.cam_yaw, 127.0);
            (GamePad::new(r_btn, sx, sy), false)
        } else {
            let z_ray = tz + slope13 * (s.pos[0] - tx);
            let err_z = s.pos[2] - z_ray;
            let rad = std::f32::consts::TAU / 65536.0;
            // Far approach (`d_t >= 80`): wider steering range for the dive exit; final settling (`d_t < 80`):
            // exact SM64 discrete-time `tau = 1.5f` damping so `err_z` decays smoothly
            // onto `z_ray` with zero zig-zag overshoot before `x = tx`.
            let (err_gain, err_clamp) = if d_t < 80.0 {
                (sin13 / (1.5 * s.forward_vel.max(10.0) * rad), 2200.0)
            } else {
                (380.0, 6400.0)
            };
            let ty = aim_yaw + (err_z * err_gain).clamp(-err_clamp, err_clamp) as i32 + gx * 4;
            // Exact SM64 ground deceleration with neutral `(0, 0)` is -4.0 u/f -> stopping distance `(fv^2 - 169)/8`.
            let d_coast = ((s.forward_vel * s.forward_vel - 169.0) / 8.0).max(0.0);
            if s.forward_vel > 14.6 && d_t > 12.0 {
                if yaw_err(s.yaw as i32, ty) > 1200
                    || (d_t > d_coast + 25.0
                        && (err_z.abs() > 1.0 || yaw_err(s.yaw as i32, aim_yaw) > 300))
                {
                    let (sx, sy) = stick_tilt_yaw(ty, s.cam_yaw, 38.0);
                    (GamePad::new(r_btn, sx, sy), d_t <= 60.0)
                } else {
                    (GamePad::new(r_btn, 0, 0), d_t <= 60.0)
                }
            } else {
                let tilt = if s.forward_vel > 13.8 {
                    36.0
                } else if s.forward_vel > 13.0 {
                    48.0
                } else if s.forward_vel > 12.2 {
                    60.0
                } else {
                    95.0
                };
                let dz_edge = s.pos[2] - overhang_z_edge(s.pos[0]);
                let x_after_cs = s.pos[0] + (s.forward_vel - 0.9).max(0.0) * sin13;
                let ye = yaw_err(s.yaw as i32, aim_yaw);
                let tight_ok = x_after_cs >= tx - 0.5
                    && x_after_cs <= tx + 12.0
                    && ye <= 35
                    && (12.7..=13.3).contains(&s.forward_vel);
                let edge_fallback = x_after_cs >= tx - 0.5
                    && x_after_cs <= tx + 24.0
                    && ye <= 250
                    && (10.5..=17.0).contains(&s.forward_vel);
                let will_hit = matches!(s.action, ACT_WALKING | ACT_BRAKING | ACT_DECELERATING)
                    && (-1.95..=-1.35).contains(&dz_edge)
                    && (tight_ok || edge_fallback)
                    && !held_z;
                if will_hit {
                    let (sx, sy) = stick_tilt_yaw(aim_yaw + gx * 6, s.cam_yaw, 55.0);
                    (GamePad::new(r_btn | Z_TRIG, sx, sy), true)
                } else {
                    let (sx, sy) = stick_tilt_yaw(ty, s.cam_yaw, tilt);
                    (GamePad::new(r_btn, sx, sy), d_t <= 60.0)
                }
            }
        }
    })
}

pub struct ThiBlj {
    spot: &'static ThiSpot,
    /// True when generated from an active backwards long-jump archive cell:
    /// shrinks horizon to focus GA density on the 2-frame seam re-jump cycles!
    mid_chain: bool,
    approach: bool,
}

impl ThiBlj {
    pub fn generate(b: &St, out: &mut Vec<Arc<dyn Objective>>) {
        if b.level as u32 != LEVEL_THI || b.area != THI_HUGE_AREA {
            return;
        }
        let mid_chain = long_jumping(b) && b.forward_vel < -1.0;
        for spot in THI_SPOTS {
            let approach = spot.name == "thi-overhang"
                && !mid_chain
                && b.dist(spot.start) >= spot.start_radius;
            let o = ThiBlj {
                spot,
                mid_chain,
                approach,
            };
            if o.start(b) {
                out.push(Arc::new(o));
            }
        }
    }

    fn is_overhang(&self) -> bool {
        self.spot.name == "thi-overhang"
    }

    fn in_area(&self, s: &St) -> bool {
        s.level as u32 == LEVEL_THI && s.area == THI_HUGE_AREA
    }

    fn start(&self, s: &St) -> bool {
        // Active near the launch site when controllable, not holding, and not already
        // past the spot's full handoff speed (so mid-chain cells at -120..-260 keep chaining!).
        // Allow wider radius along the -511 ledge once already mid-chain at Site 2.
        let radius = if self.is_overhang() && long_jumping(s) && s.forward_vel < -16.0 {
            2200.0
        } else {
            self.spot.start_radius
        };
        self.in_area(s)
            && s.controllable()
            && !s.holding
            && s.forward_vel > -self.spot.handoff
            && if self.approach {
                race_approach(s)
            } else {
                s.dist(self.spot.start) < radius
            }
    }

    fn arrived(&self, s: &St) -> bool {
        if self
            .spot
            .dest_area
            .is_some_and(|a| s.level as u32 == LEVEL_THI && s.area == a)
        {
            return true;
        }
        self.in_area(s) && s.alive() && s.dist(self.spot.goal) < self.spot.goal_radius
    }
}

impl Objective for ThiBlj {
    fn needs_objects(&self) -> bool {
        self.approach
    }

    // Score the live controller once without random stick perturbations.
    // Raw gen-0 seeds bypass overlays, so use a policy for camera feedback.
    fn gen0_policies(&self, start: &St) -> Vec<(usize, PadPolicy)> {
        if !self.is_overhang() || !(self.approach || self.mid_chain) || !self.start(start) {
            return Vec::new();
        }
        let overlay = self.pad_overlay().unwrap();
        let policy = PadPolicy::new(move |traj, played| overlay.pad(traj, played, GamePad::new(0, 0, 0)));
        vec![(self.ga_budget().unwrap().horizon, policy)]
    }

    fn dense_keep(&self) -> DenseKeep {
        DenseKeep::Every { n: 1, air: true }
    }

    fn kind(&self) -> &'static str {
        "Tech::ThiBlj"
    }
    fn allows_spatial_snap(&self) -> bool {
        false
    }

    fn key(&self) -> String {
        format!("Tech::ThiBlj {}", self.spot.name)
    }

    fn obj_weight(&self, b: &St) -> f64 {
        if self.start(b) { 8.0 } else { 0.0 }
    }

    fn base_criteria(&self, s: &St) -> bool {
        self.start(s)
    }

    fn ga_budget(&self) -> Option<GaBudget> {
        if self.is_overhang() && self.mid_chain {
            return Some(GaBudget {
                population: 64,
                generations: 8,
                horizon: 24,
            });
        }
        Some(GaBudget {
            population: 48,
            generations: 7,
            horizon: if self.approach { 210 } else { self.spot.horizon },
        })
    }

    fn eta(&self, s: &St, start: &St, mem: &mut Mem) -> Eta {
        let first = is_start(mem);
        let sp = thi_chain_step(s, mem);
        let target = self.spot.handoff;
        let slow = start.forward_vel > -target;
        let built_min = target.min(CHAIN_BUILT);
        let built = sp >= built_min;
        let speed_ok = slow
            && !first
            && sp > 0.0
            && self.in_area(s)
            && s.alive()
            && long_jumping(s)
            && s.forward_vel <= -target
            && (!self.is_overhang() || (s.action == ACT_LONG_JUMP_LAND && s.pos[1] <= -509.0))
            && aligned_ok(s, self.spot.goal);
        let place_ok = built
            && (!self.is_overhang() || s.pos[1] <= -505.0)
            && (self.arrived(s) || s.stars > start.stars);
        if speed_ok || place_ok {
            return Eta::Done;
        }
        if !self.in_area(s) || !s.alive() {
            return Eta::Lost;
        }
        if self.is_overhang() {
            // Hard gate: falling below the -511 ledge OR drifting west past the x=-2559 seam
            // wall (where the cliff floor changes from -3170 to -1536 and seam BLJ ends)
            // before reaching target speed terminates dead rollouts immediately!
            if (s.pos[1] < -525.0 || (long_jumping(s) && s.pos[0] < -2650.0))
                && s.forward_vel > -target
            {
                return Eta::Lost;
            }
            // A race-start slide is still 2,000 units from the lip. Scoring
            // it as a setup crouch makes the first input beat the entire
            // approach. Reward the two blue drops without requiring them.
            if self.approach && !built && s.hdist(OVERHANG_LAUNCH) >= 400.0 {
                let missing = (10 - (s.coins - start.coins)).clamp(0, 10);
                return Eta::Frames(38.0 + obrrt_core::frames_for(s.hdist(OVERHANG_LAUNCH)) + 4.0 * f64::from(missing));
            }
            // Site 2 is a pure exposed-seam BLJ all the way from -2.6 to -386: every frame
            // must stay seam-bonked (y <= -488, vy <= 10) rather than popping into open air
            // (which flies off the narrow -511 ledge before chaining to -350).
            let open_air = !first
                && long_jumping(s)
                && s.forward_vel > -target
                && (s.pos[1] > -488.0 || s.vel[1] > 10.0);
            if open_air && self.mid_chain && s.pos[1] > -465.0 {
                return Eta::Lost;
            }
            let overhang_eta = if open_air {
                // Penalize open-air jumps smoothly above CROUCH_SLIDE (32..34) so seam bonks
                // (29 -> 0) ALWAYS win while still giving gradient toward the low ceiling!
                35.0 + (s.pos[1] + 503.5).max(0.0) as f64 * 0.2
            } else if long_jumping(s) && s.forward_vel <= -1.0 {
                let abs_fv = -s.forward_vel;
                let rem = ((target / abs_fv.max(1.0)).ln() / 1.5_f32.ln()) as f64 * 2.0;
                let dz_now = s.pos[2] - overhang_z_edge(s.pos[0]);
                // Staying in dz in [+0.45, +0.95] keeps Mario deep enough under the overhang lip
                // that the final fv=-263 -> -386 jump still fits within |sw| <= 10.
                let seam_bonus = if (0.45..=0.95).contains(&dz_now) {
                    0.40
                } else if (0.0..=1.2).contains(&dz_now) {
                    0.20
                } else {
                    0.0
                };
                let grounded = s.pos[1] >= -512.0 && s.pos[1] <= -509.0;
                let land_bonus = if s.action == ACT_LONG_JUMP_LAND && grounded { 0.6 } else { 0.0 };
                // West overhang edge ends at x = -2559: the -177 -> -263 pump slips -62.4u west
                // (QS1), so keep Mario at x >= -2406 while |fv| < 250 to land at x >= -2468.2
                // for the final -263 -> -385 ceiling bonk!
                let west_pen = if abs_fv < 250.0 {
                    (-2406.0 - s.pos[0]).max(0.0) as f64 * 0.12
                } else if abs_fv < 350.0 {
                    (-2468.0 - s.pos[0]).max(0.0) as f64 * 0.08
                } else {
                    0.0
                };
                let east_pin_bonus = if abs_fv < 250.0 {
                    ((s.pos[0] + 2468.0).clamp(0.0, 62.0) as f64 / 62.0) * 0.35
                } else {
                    0.0
                };
                (rem - land_bonus - seam_bonus - east_pin_bonus + west_pen).max(0.05)
            } else if long_jumping(s) {
                // Frame-1 seam bonk (vy <= 0, y <= -490) before velocity turns negative.
                29.0 + (s.forward_vel.max(0.0) / 10.0) as f64
            } else if s.action == ACT_CROUCH_SLIDE {
                let dz_e = (s.pos[2] - (overhang_z_edge(s.pos[0]) - 1.3)).abs() as f64;
                let ye = yaw_err(s.yaw as i32, overhang_target_yaw(s.yaw)) as f64 / 1000.0;
                32.0 + dz_e.min(20.0) * 0.5 + ye
            } else {
                38.0 + obrrt_core::frames_for(s.hdist(self.spot.start))
                    + yaw_err(s.yaw as i32, overhang_target_yaw(s.yaw)) as f64 / 6000.0
            };
            let place = if built {
                ((s.dist(self.spot.goal) - self.spot.goal_radius).max(0.0)
                    / (-s.forward_vel).max(obrrt_core::PACE as f32)) as f64
            } else {
                f64::INFINITY
            };
            return Eta::Frames(overhang_eta.min(place));
        }
        let pre = pre_point(self.spot);
        let speed = build_eta(s, Some(pre), target);
        let place = if built {
            ((s.dist(self.spot.goal) - self.spot.goal_radius).max(0.0)
                / (-s.forward_vel).max(obrrt_core::PACE as f32)) as f64
        } else {
            f64::INFINITY
        };
        Eta::Frames(speed.min(place))
    }

    fn precision(&self) -> Precision {
        Precision::Precise
    }

    fn success_value(&self) -> f64 {
        3.5
    }

    fn steer_target(&self, s: &St) -> Option<[f32; 3]> {
        // `thi-overhang` uses a deterministic-nominal + zero-centered-perturbation overlay;
        // returning `None` prevents the GA from slamming all Gen-0 genes to full-tilt `±127`.
        if self.is_overhang() {
            return None;
        }
        if s.forward_vel < -80.0 && !long_jumping(s) {
            return Some(self.spot.goal);
        }
        if long_jumping(s) {
            return Some(steer(s, self.spot.goal));
        }
        Some(pre_point(self.spot))
    }

    fn pad_overlay(&self) -> Option<PadOverlay> {
        if self.is_overhang() {
            let local = overhang_overlay(self.spot.stop_speed);
            if self.approach {
                return Some(PadOverlay::keyed(move |traj, played, gene| {
                    if let Some(i) = traj.iter().position(|t| t.hdist(OVERHANG_LAUNCH) < 400.) {
                        local.pad_keyed(&traj[i..], &played[i..], gene)
                    } else {
                        (approach_pad(traj, gene), false)
                    }
                }));
            }
            return Some(local);
        }
        let inner = staged_overlay_custom(
            self.spot.start,
            self.spot.yaw,
            self.spot.run_up,
            None,
            self.spot.stop_speed,
            true,
        );
        Some(wrap_thi_pause(inner, self.spot.steep_pause))
    }

    fn steer_button(&self, s: &St) -> u16 {
        button(s)
    }
}

/// Silence unused import warning when `blj` helper functions evolve.
#[allow(dead_code)]
fn _keep_blj_ref() {
    let _ = blj::CHAIN_SPEED;
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::extra::tech::testkit::{ACT_WALKING, st};
    use obrrt_core::buttons::Z_TRIG;
    use obrrt_core::layout::LEVEL_BOB;
    use obrrt_core::version;

    #[test]
    fn generates_all_four_spots_version_agnostically() {
        // Unconditionally applies to both US and JP ROMs (empty version filter).
        assert!(version::applies(&[]));
        for spot in THI_SPOTS {
            let s = st(LEVEL_THI, THI_HUGE_AREA, spot.start, ACT_WALKING);
            let mut out = Vec::new();
            ThiBlj::generate(&s, &mut out);
            assert!(
                out.iter().any(|o| o.key() == format!("Tech::ThiBlj {}", spot.name)),
                "missing {}",
                spot.name
            );
        }
        // Does not fire in Tiny Island (area 2), Cave (area 3), or another level.
        let tiny = st(LEVEL_THI, 2, THI_SPOTS[0].start, ACT_WALKING);
        let mut out = Vec::new();
        ThiBlj::generate(&tiny, &mut out);
        assert!(out.is_empty());

        let bob = st(LEVEL_BOB, 1, THI_SPOTS[0].start, ACT_WALKING);
        ThiBlj::generate(&bob, &mut out);
        assert!(out.is_empty());
    }

    #[test]
    fn overhang_same_frame_ceiling_bonk_rejump_reaches_done() {
        let spot = THI_SPOTS.iter().find(|s| s.name == "thi-overhang").unwrap();
        let obj = ThiBlj { spot, mid_chain: false, approach: false };
        let start = st(LEVEL_THI, THI_HUGE_AREA, spot.start, ACT_WALKING);
        let mut mem = Mem::default();
        let e0 = obj.eta(&start, &start, &mut mem);
        assert!(matches!(e0, Eta::Frames(_)));

        // Simulate same-frame ceiling-bonk ACT_LONG_JUMP_LAND -> ACT_LONG_JUMP_LAND x1.5 chain.
        let mut prev_eta = match e0 {
            Eta::Frames(f) => f,
            _ => unreachable!(),
        };
        for fv in [-2.6f32, -5.1, -11.8, -16.0, -24.0, -36.0, -54.0, -81.0, -121.5, -182.2, -273.0, -360.0] {
            let mut s = st(LEVEL_THI, THI_HUGE_AREA, spot.start, ACT_LONG_JUMP_LAND);
            s.forward_vel = fv;
            s.vel[1] = -2.0; // seam-bonked on frame 1!
            let e = obj.eta(&s, &start, &mut mem);
            if fv <= -spot.handoff {
                assert!(matches!(e, Eta::Done), "expected Done at fv={fv}, got {e:?}");
            } else {
                let Eta::Frames(f) = e else {
                    panic!("expected Frames at fv={fv}, got {e:?}");
                };
                assert!(f < prev_eta, "ETA must decrease at fv={fv}: {f} vs {prev_eta}");
                prev_eta = f;
            }
        }

        // Open-air jump (y > -488 / vy > 10) must be penalized strictly worse than seam bonk (< 31),
        // and cliff fall (y < -525) must return Eta::Lost!
        let mut open_air = st(LEVEL_THI, THI_HUGE_AREA, [-2300.0, -470.0, 4755.0], ACT_LONG_JUMP);
        open_air.forward_vel = -15.0;
        open_air.vel[1] = 26.0;
        let Eta::Frames(open_eta) = obj.eta(&open_air, &start, &mut mem) else {
            panic!("expected penalized Frames for open_air");
        };
        assert!(open_eta >= 35.0, "open-air jump must be penalized >= 35, got {open_eta}");
        let mut fell = st(LEVEL_THI, THI_HUGE_AREA, [-2350.0, -540.0, 4750.0], ACT_LONG_JUMP);
        fell.forward_vel = -15.0;
        assert!(matches!(obj.eta(&fell, &start, &mut mem), Eta::Lost));
    }

    #[test]
    fn overhang_overlay_triggers_r_trig_for_cam_parity_and_chains_mid_blj() {
        let spot = THI_SPOTS.iter().find(|s| s.name == "thi-overhang").unwrap();
        let obj = ThiBlj { spot, mid_chain: false, approach: false };
        let ov = obj.pad_overlay().unwrap();

        // 1. Approaching from seed_ramp_sf0004 with sf=0x0005 emits R_TRIG to align camera mode.
        let mut approach = st(LEVEL_THI, THI_HUGE_AREA, [-2718.7, -511.0, 4464.7], ACT_WALKING);
        approach.forward_vel = 44.0;
        approach.cam_yaw = 13666;
        approach.cam_selection = 0x0005;
        let p0 = ov.pad(&[approach.clone()], &[], GamePad::new(0, 0, 0));
        assert_ne!(p0.button & R_TRIG, 0, "expected R_TRIG when cam_selection=0x0005");

        // Once sf=0x0004, no R_TRIG pulse.
        approach.cam_selection = 0x0004;
        let p1 = ov.pad(&[approach], &[], GamePad::new(0, 0, 0));
        assert_eq!(p1.button & R_TRIG, 0);

        // 2. Mid-chain archive cell at fv=-180 is STILL generated and presses A+Z on landing!
        let mut mid = st(LEVEL_THI, THI_HUGE_AREA, [-2405.8, -511.0, 4725.9], ACT_LONG_JUMP_LAND);
        mid.forward_vel = -180.0;
        mid.yaw = 13262;
        mid.cam_yaw = 5360;
        assert!(obj.base_criteria(&mid), "mid-chain cell at fv=-180 must remain eligible");
        let p_mid = ov.pad(&[mid], &[], GamePad::new(0, 0, 0));
        assert_eq!(p_mid.button, A_BUTTON | Z_TRIG);
    }

    #[test]
    fn hillside_cave_entry_and_koopa_ramp_handoff_succeed() {
        // 1. Hillside -> Red Coin Cave (L13A3) arrival after chain built.
        let hill = &THI_SPOTS[0];
        let obj = ThiBlj { spot: hill, mid_chain: false, approach: false };
        let start = st(LEVEL_THI, THI_HUGE_AREA, hill.start, ACT_WALKING);
        let mut mem = Mem::default();
        let _ = obj.eta(&start, &start, &mut mem);
        let mut l1 = st(LEVEL_THI, THI_HUGE_AREA, hill.start, ACT_LONG_JUMP_LAND);
        l1.forward_vel = -80.0;
        let _ = obj.eta(&l1, &start, &mut mem);
        let mut l2 = st(LEVEL_THI, THI_HUGE_AREA, [-1450.0, -2800.0, 4000.0], ACT_LONG_JUMP);
        l2.forward_vel = -120.0;
        let _ = obj.eta(&l2, &start, &mut mem);
        let cave = st(LEVEL_THI, THI_CAVE_AREA, [0.0, 0.0, 0.0], ACT_WALKING);
        assert!(matches!(obj.eta(&cave, &start, &mut mem), Eta::Done));

        // 2. Koopa Ramp hits Done at handoff (-110, matching 7310M's -128.3).
        let ramp = THI_SPOTS.iter().find(|s| s.name == "thi-koopa-ramp").unwrap();
        let obj = ThiBlj { spot: ramp, mid_chain: false, approach: false };
        let start = st(LEVEL_THI, THI_HUGE_AREA, ramp.start, ACT_WALKING);
        let mut mem = Mem::default();
        let _ = obj.eta(&start, &start, &mut mem);
        let mut r1 = st(LEVEL_THI, THI_HUGE_AREA, ramp.start, ACT_LONG_JUMP_LAND);
        r1.forward_vel = -80.0;
        let _ = obj.eta(&r1, &start, &mut mem);
        let mut r2 = st(LEVEL_THI, THI_HUGE_AREA, [5735.0, -1800.0, -2500.0], ACT_LONG_JUMP);
        r2.forward_vel = -120.0;
        assert!(matches!(obj.eta(&r2, &start, &mut mem), Eta::Done));
    }

    #[test]
    fn steep_beach_slope_auto_pause_buffers_and_midhill_stays_unbuffered() {
        let ov = wrap_thi_pause(
            PadOverlay::new(|_, _, _| GamePad::new(Z_TRIG | A_BUTTON, 0, -127)),
            true,
        );

        // Stage A steep beach slope (ny = 0.44 < 0.72, fv = -23): auto-injects START + TAIL!
        let mut beach = st(LEVEL_THI, THI_HUGE_AREA, THI_SPOTS[0].start, ACT_LONG_JUMP_LAND);
        beach.forward_vel = -23.0;
        beach.floor_normal = [-0.12, 0.44, 0.89];
        let p0 = ov.pad(&[beach.clone()], &[], GamePad::new(0, 0, 0));
        assert_eq!(p0.button, Z_TRIG | A_BUTTON | START_BUTTON);

        let mut played = vec![p0];
        for expected in pausebuf::TAIL {
            let p = ov.pad(&[beach.clone()], &played, GamePad::new(0, 0, 0));
            assert_eq!(p.button, expected);
            played.push(p);
        }

        // Stage B mid-hill grass slope (ny = 0.92 >= 0.72, fv = -113): NO pause unless genome sets B!
        let mut grass = st(LEVEL_THI, THI_HUGE_AREA, THI_SPOTS[1].start, ACT_LONG_JUMP_LAND);
        grass.forward_vel = -113.0;
        grass.floor_normal = [-0.03, 0.92, 0.39];
        let pg = ov.pad(&[grass], &[], GamePad::new(0, 0, 0));
        assert_eq!(pg.button, Z_TRIG | A_BUTTON);
    }

    #[test]
    fn overhang_phase1_symmetric_pd_steer_decel_and_decelerating_crouch() {
        let spot = THI_SPOTS.iter().find(|s| s.name == "thi-overhang").unwrap();
        let obj = ThiBlj { spot, mid_chain: false, approach: false };
        let ov = obj.pad_overlay().unwrap();

        // 1. Mid-speed off-ray approach (like seed_m1_97335: d_t=174 < 188, fv=24.7, err_z=-11.7):
        // must actively steer onto the ray instead of blind (0, 0) coasting.
        let mut m1 = st(LEVEL_THI, THI_HUGE_AREA, [-2472.5, -511.0, 4690.2], ACT_WALKING);
        m1.forward_vel = 24.7;
        m1.yaw = 13255;
        m1.cam_yaw = 1884;
        m1.cam_selection = 0x0004;
        let pm1 = ov.pad(&[m1], &[], GamePad::new(0, 0, 0));
        assert!(
            pm1.stick_x != 0 || pm1.stick_y != 0,
            "d_t=174, fv=24.7, err_z=-11.7 must steer onto ray instead of blind (0,0) coast"
        );

        // 2. Symmetric northward PD steering when south of z_ray (err_z = +3.0):
        // old +260 clamp capped ty at 13522; symmetric clamp steers strongly north (~14862).
        let mut south = st(LEVEL_THI, THI_HUGE_AREA, [-2360.0, -511.0, 4738.5], ACT_WALKING);
        south.forward_vel = 13.0;
        south.yaw = OVERHANG_YAW as i16;
        south.cam_yaw = 0;
        south.cam_selection = 0x0004;
        let ps = ov.pad(&[south], &[], GamePad::new(0, 0, 0));
        let steer_yaw = (ps.stick_x as f32).atan2(-(ps.stick_y as f32)) * 32768.0 / std::f32::consts::PI;
        assert!(
            steer_yaw > (OVERHANG_YAW + 500) as f32,
            "err_z > 0 must steer northward past old +260 clamp (got yaw={steer_yaw:.1})"
        );

        // 3. ACT_DECELERATING right before OVERHANG_LAUNCH still triggers Z_TRIG crouch-slide.
        let mut decel = st(LEVEL_THI, THI_HUGE_AREA, [-2321.5, -511.0, 4747.5], ACT_DECELERATING);
        decel.forward_vel = 13.2;
        decel.yaw = OVERHANG_YAW as i16;
        decel.cam_yaw = 5054;
        decel.cam_selection = 0x0004;
        let pd = ov.pad(&[decel], &[], GamePad::new(0, 0, 0));
        assert_ne!(pd.button & Z_TRIG, 0, "ACT_DECELERATING at launch must press Z_TRIG");
    }

    #[test]
    fn overhang_guards_airborne_place_ok_preserves_seam_yaw_and_penalizes_west_drift() {
        let spot = THI_SPOTS.iter().find(|s| s.name == "thi-overhang").unwrap();
        let obj = ThiBlj { spot, mid_chain: true, approach: false };

        // 1. Airborne cliff fly-off inside spot.goal radius (y = -481 > -505):
        // must NOT trigger false place_ok Eta::Done even after chain built >= 100!
        let mut s0 = st(LEVEL_THI, THI_HUGE_AREA, [-2320.0, -511.0, 4748.0], ACT_LONG_JUMP_LAND);
        s0.forward_vel = -120.0;
        let mut mem = Mem::default();
        let _ = obj.eta(&s0, &s0, &mut mem);
        let mut s1 = s0.clone();
        s1.forward_vel = -180.0; // triggers thi_chain_step -> sp = 180 >= built_min
        let _ = obj.eta(&s1, &s0, &mut mem);
        let mut air_flyoff = s0.clone();
        air_flyoff.action = ACT_LONG_JUMP;
        air_flyoff.pos = [-3200.0, -481.0, 4400.0]; // within 1200u of spot.goal (-4270, -511, 4072), airborne!
        air_flyoff.forward_vel = -395.0;
        assert!(
            !matches!(obj.eta(&air_flyoff, &s0, &mut mem), Eta::Done),
            "airborne cliff fly-off (y=-481 > -505) must NOT trigger place_ok Eta::Done"
        );

        // Grounded arrival at spot.goal (y = -511 <= -505) after built chain DOES trigger Eta::Done!
        let mut grounded_goal = air_flyoff.clone();
        grounded_goal.pos = [-4270.0, -511.0, 4072.0];
        assert!(
            matches!(obj.eta(&grounded_goal, &s0, &mut mem), Eta::Done),
            "grounded arrival at spot.goal (y=-511 <= -505) must trigger place_ok Eta::Done"
        );

        // 2. Existing seam-aligned yaw = 13550 in [13240, 13570] is preserved in Phase 1 & ETA!
        assert_eq!(overhang_target_yaw(13550), 13550);
        assert_eq!(overhang_target_yaw(13262), 13262);
        assert_eq!(overhang_target_yaw(12000), OVERHANG_YAW);
        let ov = ThiBlj { spot, mid_chain: false, approach: false }.pad_overlay().unwrap();
        let mut launch_13550 = st(LEVEL_THI, THI_HUGE_AREA, [-2321.5, -511.0, 4747.5], ACT_WALKING);
        launch_13550.forward_vel = 13.0;
        launch_13550.yaw = 13550;
        launch_13550.cam_yaw = 0;
        launch_13550.cam_selection = 0x0004;
        let p_yaw = ov.pad(&[launch_13550], &[], GamePad::new(0, 0, 0));
        assert_ne!(p_yaw.button & Z_TRIG, 0, "seam-aligned yaw=13550 must trigger Z_TRIG launch");
        let (steer_y, _) = crate::inverse::intended_yaw_for_stick(p_yaw.stick_x, p_yaw.stick_y, 0).unwrap();
        assert!(
            yaw_err(steer_y as i32, 13550) < 250,
            "Phase 1 must preserve seam-aligned yaw=13550 instead of forcing 13262 (got {steer_y})"
        );

        // 3. West drift x < -2406 while |fv| < 250 is penalized relative to x = -2406!
        let mk_chain = |x: f32| {
            let mut s = st(LEVEL_THI, THI_HUGE_AREA, [x, -511.0, overhang_z_edge(x) + 0.6], ACT_LONG_JUMP_LAND);
            s.forward_vel = -180.0;
            s
        };
        let e_east = obj.eta(&mk_chain(-2406.0), &s0, &mut Mem::default()).frames();
        let e_west = obj.eta(&mk_chain(-2446.0), &s0, &mut Mem::default()).frames();
        assert!(
            e_west > e_east + 4.0,
            "x=-2446 must be penalized vs x=-2406 at fv=-180: west={e_west:.3} vs east={e_east:.3}"
        );
    }

    #[test]
    fn overhang_phase1_precrouch_dz_window_blocks_popup_and_fires_in_bonk_band() {
        let spot = THI_SPOTS.iter().find(|s| s.name == "thi-overhang").unwrap();
        let ov = ThiBlj { spot, mid_chain: false, approach: false }.pad_overlay().unwrap();

        let mk_walk = |dz_edge: f32| {
            let x = -2321.5;
            let mut s = st(
                LEVEL_THI,
                THI_HUGE_AREA,
                [x, -511.0, overhang_z_edge(x) + dz_edge],
                ACT_WALKING,
            );
            s.forward_vel = 13.0;
            s.yaw = OVERHANG_YAW as i16;
            s.cam_yaw = 5054;
            s.cam_selection = 0x0004;
            s
        };

        // 1. Inside pre-crouch bonk band (-1.95..=-1.35): fires Z_TRIG (US 7310M dz=-1.50, JP REF dz=-1.59).
        assert_ne!(ov.pad(&[mk_walk(-1.50)], &[], GamePad::new(0, 0, 0)).button & Z_TRIG, 0);
        assert_ne!(ov.pad(&[mk_walk(-1.59)], &[], GamePad::new(0, 0, 0)).button & Z_TRIG, 0);

        // 2. Too far north (dz=-1.21, v10_c867 45f pop-up regression, or dz=-0.50): MUST NOT fire Z_TRIG!
        assert_eq!(ov.pad(&[mk_walk(-1.21)], &[], GamePad::new(0, 0, 0)).button & Z_TRIG, 0);
        assert_eq!(ov.pad(&[mk_walk(-0.50)], &[], GamePad::new(0, 0, 0)).button & Z_TRIG, 0);

        // 3. Too far south (dz=-2.10 < -1.95): MUST NOT fire Z_TRIG prematurely!
        assert_eq!(ov.pad(&[mk_walk(-2.10)], &[], GamePad::new(0, 0, 0)).button & Z_TRIG, 0);
    }

    #[test]
    fn overhang_halftilt_r_scale_upper_x_bound_and_prev_button_release() {
        // 1. Adaptive half/quarter-tilt `r_scale` at `fv_next <= -20.0` (including the critical
        //    sb=2->3 bridge `-27.0` / `-39.2` and high-speed `-85.0`) with small `sw`:
        //    must produce `intendedMag < 20.0` (avoiding full-tilt ±1.5 u/f cos(rel) fv drift),
        //    while genome modulation can still reach full-tilt `32.0` on both branches,
        //    and `fv_next > -20.0` keeps full-tilt `32.0`.
        let mut s = st(
            LEVEL_THI,
            THI_HUGE_AREA,
            [-2385.6, -511.0, overhang_z_edge(-2385.6) + 0.70],
            ACT_LONG_JUMP_LAND,
        );
        s.yaw = OVERHANG_YAW as i16;
        s.cam_yaw = 5235;
        s.forward_vel = -56.7;
        // Pick sw_gene so `sw` is small (~2.0..3.5): !front_branch must use half/quarter-tilt!
        let (sx_half, sy_half) = overhang_seam_stick(&s, -85.0, 20, false);
        let (_, mag_half) = crate::inverse::intended_yaw_for_stick(sx_half, sy_half, s.cam_yaw)
            .expect("half-tilt stick must be non-zero");
        assert!(
            (5.0..20.0).contains(&mag_half),
            "expected half/quarter-tilt intendedMag in [5, 20) at fv=-85 !front_branch, got {mag_half:.2} ({sx_half}, {sy_half})"
        );
        // Critical sb=2->3 bridge (`fv_next = -27.0` and `-39.2` at x=-2377) must use half-tilt (< 32.0)
        // and symmetrically cover the measured `dz ∈ [-0.50, +0.46]` ceiling-pin band!
        let mut s_bridge = st(
            LEVEL_THI,
            THI_HUGE_AREA,
            [-2377.0, -511.0, overhang_z_edge(-2377.0) + 0.113],
            ACT_LONG_JUMP_LAND,
        );
        s_bridge.yaw = 13271;
        s_bridge.cam_yaw = 5117;
        s_bridge.forward_vel = -27.046;
        for fv_bridge in [-27.0f32, -39.2f32] {
            let (bx, by) = overhang_seam_stick(&s_bridge, fv_bridge, 0, false);
            let (_, bmag) = crate::inverse::intended_yaw_for_stick(bx, by, s_bridge.cam_yaw)
                .expect("bridge half-tilt stick must be non-zero");
            assert!(
                (5.0..20.0).contains(&bmag),
                "expected half-tilt intendedMag in [5, 20) at fv_next={fv_bridge}, got {bmag:.2} ({bx}, {by})"
            );
        }
        // Verify Quarter-Step 1 `dz1` swept across `sw_gene ∈ [-127, 127]` at x=-2377 covers [-0.50, +0.46].
        let r = s_bridge.yaw as f32 * std::f32::consts::TAU / 65536.0;
        let (sy, cy) = (r.sin(), r.cos());
        let dz_now = s_bridge.pos[2] - overhang_z_edge(s_bridge.pos[0]);
        let mut min_dz1 = f32::INFINITY;
        let mut max_dz1 = f32::NEG_INFINITY;
        for gene in [-127, -64, 0, 64, 127] {
            let (gx, gy) = overhang_seam_stick(&s_bridge, -39.2, gene, false);
            let (iyaw, imag) = crate::inverse::intended_yaw_for_stick(gx, gy, s_bridge.cam_yaw).unwrap();
            let rel = (iyaw.wrapping_sub(s_bridge.yaw) as f32) * std::f32::consts::TAU / 65536.0;
            let sw = 10.0 * rel.sin() * (imag / 32.0);
            let dz1 = dz_now + 0.25 * (-39.2 * (cy - (2.0 / 7.0) * sy) - sw * (sy + (2.0 / 7.0) * cy));
            min_dz1 = min_dz1.min(dz1);
            max_dz1 = max_dz1.max(dz1);
        }
        assert!(
            min_dz1 <= -0.50 && max_dz1 >= 0.46,
            "sw_gene sweep at x=-2377 must cover dz1 in [-0.50, +0.46], got [{min_dz1:.3}, {max_dz1:.3}]"
        );
        // Both branches with high |sw_gene| modulate back up toward full-tilt 32.0.
        for front in [false, true] {
            let (sx_full, sy_full) = overhang_seam_stick(&s, -85.0, 127, front);
            let (_, mag_full) = crate::inverse::intended_yaw_for_stick(sx_full, sy_full, s.cam_yaw)
                .expect("full-tilt stick must be non-zero");
            assert!(
                mag_full >= 28.0,
                "front={front} with |sw_gene|=127 must remain able to reach full-tilt, got {mag_full:.2}"
            );
        }
        // Low-speed rung (`fv_next > -20.0`) preserves full-tilt 32.0.
        let (sx_low, sy_low) = overhang_seam_stick(&s, -15.0, 0, false);
        let (_, mag_low) = crate::inverse::intended_yaw_for_stick(sx_low, sy_low, s.cam_yaw)
            .expect("low-speed stick must be non-zero");
        assert!(mag_low >= 30.0, "fv_next > -20 must stay full-tilt, got {mag_low:.2}");

        // 2. Upper bound `x_after_cs <= tx + 12.0` blocks overshot east crouch-slides (e.g. x=-2274.6)!
        let spot = THI_SPOTS.iter().find(|sp| sp.name == "thi-overhang").unwrap();
        let ov = ThiBlj { spot, mid_chain: false, approach: false }.pad_overlay().unwrap();
        let mut overshot = st(
            LEVEL_THI,
            THI_HUGE_AREA,
            [-2285.0, -511.0, overhang_z_edge(-2285.0) - 1.55],
            ACT_WALKING,
        );
        overshot.forward_vel = 13.0;
        overshot.yaw = OVERHANG_YAW as i16;
        overshot.cam_yaw = 5054;
        overshot.cam_selection = 0x0004;
        assert_eq!(
            ov.pad(&[overshot], &[], GamePad::new(0, 0, 0)).button & Z_TRIG,
            0,
            "overshot x_after_cs > tx + 12.0 must NOT press Z_TRIG"
        );

        // 3. Resumed archive cell (`played.is_empty()`) respects `s.prev_button`:
        //    if previous frame held A_BUTTON on ACT_LONG_JUMP_LAND, release A on frame 0 so
        //    next frame registers INPUT_A_PRESSED cleanly; if A was not held, press A+Z immediately.
        let mut mid = st(LEVEL_THI, THI_HUGE_AREA, [-2405.8, -511.0, 4725.9], ACT_LONG_JUMP_LAND);
        mid.forward_vel = -180.0;
        mid.yaw = OVERHANG_YAW as i16;
        mid.cam_yaw = 5360;
        mid.prev_button = A_BUTTON | Z_TRIG;
        let p_rel = ov.pad(&[mid.clone()], &[], GamePad::new(0, 0, 0));
        assert_eq!(
            p_rel.button, Z_TRIG,
            "resumed cell with prev_button holding A must release A on frame 0"
        );
        mid.prev_button = Z_TRIG;
        let p_press = ov.pad(&[mid], &[], GamePad::new(0, 0, 0));
        assert_eq!(
            p_press.button,
            A_BUTTON | Z_TRIG,
            "resumed cell without A held must press A+Z on frame 0"
        );
    }

    #[test]
    fn overhang_ignores_distant_unaligned_crouch_slide_and_steers_safely() {
        let spot = THI_SPOTS.iter().find(|sp| sp.name == "thi-overhang").unwrap();
        let ov = ThiBlj { spot, mid_chain: false, approach: false }.pad_overlay().unwrap();

        // Distant unaligned ACT_CROUCH_SLIDE (dz=-26.2, yaw=9844): must NOT fire open-air A+Z!
        let mut distant = st(LEVEL_THI, THI_HUGE_AREA, [-2398.3, -511.0, 4700.8], ACT_CROUCH_SLIDE);
        distant.forward_vel = 15.5;
        distant.yaw = 9844;
        distant.cam_yaw = 499;
        distant.cam_selection = 0x0004;
        let p_dist = ov.pad(&[distant], &[], GamePad::new(0, 0, 0));
        assert_eq!(
            p_dist.button & (A_BUTTON | Z_TRIG),
            0,
            "distant unaligned ACT_CROUCH_SLIDE must not trigger open-air A+Z"
        );

        // Seam-aligned ACT_CROUCH_SLIDE at OVERHANG_LAUNCH STILL fires A+Z immediately!
        let mut aligned = st(LEVEL_THI, THI_HUGE_AREA, OVERHANG_LAUNCH, ACT_CROUCH_SLIDE);
        aligned.forward_vel = 13.0;
        aligned.yaw = OVERHANG_YAW as i16;
        aligned.cam_yaw = 5054;
        aligned.cam_selection = 0x0004;
        let p_ok = ov.pad(&[aligned], &[], GamePad::new(0, 0, 0));
        assert_eq!(
            p_ok.button,
            A_BUTTON | Z_TRIG,
            "seam-aligned ACT_CROUCH_SLIDE at OVERHANG_LAUNCH must fire A+Z"
        );

        // Close high-speed aligned approach (`d_t=27.3`, `fv=19.8`, `yaw=13550`) must coast (0,0)
        // down into the `[10.5, 17.0]` launch window instead of settling at `fv=18.8`!
        let mut fast_close = st(LEVEL_THI, THI_HUGE_AREA, [-2336.2, -511.0, 4743.1], ACT_BRAKING);
        fast_close.forward_vel = 19.8;
        fast_close.yaw = 13550;
        fast_close.cam_yaw = 400;
        fast_close.cam_selection = 0x0004;
        let p_coast = ov.pad(&[fast_close], &[], GamePad::new(0, 0, 0));
        assert_eq!(
            (p_coast.stick_x, p_coast.stick_y),
            (0, 0),
            "aligned fast close approach (d_t=27, fv=19.8) must coast (0,0) to hit launch speed"
        );
    }
}
