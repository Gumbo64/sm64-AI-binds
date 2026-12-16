//! `Tech::SquishCancel` (technique `squishcancel`): discover and exploit SM64
//! squish cancels — both steep-surface instant un-squish and 1-frame
//! space-release action-lag cancels — while avoiding the 30-frame `squishTimer`
//! pancake penalty and crush damage.
//!
//! Decomp facts (`mario_actions_cutscene.c::act_squished`, `mario.c`):
//! - `update_mario_geometry_inputs()` sets `INPUT_SQUISHED` when either the
//!   floor or ceiling has `SURFACE_FLAG_DYNAMIC` (`floor_obj` or `ceil_obj`)
//!   and `0.0 <= ceilHeight - floorHeight <= 150.0`.
//! - Entering `ACT_SQUISHED` (`0x0002_0339`, in `ACT_GROUP_CUTSCENE`) immediately
//!   cancels any stationary/moving/airborne/object lag action (dive slide,
//!   stomach slide, ground-pound land, hard-fall knockback, Bully battery).
//! - Inside `act_squished`:
//!   1. **Space-release instant cancel (`actionState == 0` & `spaceUnderCeil > 160.0`)**:
//!      sets `m->squishTimer = 0` and returns `set_mario_action(m, ACT_IDLE, 0)`
//!      (`TRUE`), so `execute_mario_action` loops **on the same frame** into
//!      `act_idle` — allowing immediate `ACT_WALKING` / `ACT_JUMP` on the exact
//!      cancel frame (since `update_mario_button_inputs` still reads `A_BUTTON`
//!      and `update_mario_joystick_inputs` still sets `INPUT_NONZERO_ANALOG` even
//!      while `squishTimer != 0`!).
//!   2. **Steep-surface instant un-squish (`floor->normal.y < 0.5` or `ceil->normal.y > -0.5`)**:
//!      pushes Mario `10.0` units along `surfAngle = atan2s(normal.z, normal.x)`;
//!      if `perform_ground_step(m) == GROUND_STEP_LEFT_GROUND`, sets
//!      `m->squishTimer = 0; set_mario_action(m, ACT_IDLE, 0); return FALSE;`.
//!   3. **Failure mode (`spaceUnderCeil < 10.1`)**: deals 3–4.5 wedges of crush
//!      damage, advances `actionState = 1 -> 2`, waits 15 frames, and exits with
//!      `m->squishTimer = 30` (30 frames of blocked `B`/`Z`, disabled double
//!      jump, and quartered stick speed!).

use std::f32::consts::TAU;
use std::sync::Arc;

use obrrt_core::buttons::{A_BUTTON, B_BUTTON, Z_TRIG};
use obrrt_core::layout::{ACT_FLAG_AIR, ACT_IDLE};
use obrrt_core::{ACT_SQUISHED, DenseKeep, Eta, GaBudget, GamePad, Mem, Objective, PadOverlay, Precision, St, dist};

use crate::inverse::{bullyfst, dyngeo, quarter_step};
use crate::inverse::lipsquish::{self, Carry, LipCtx, LipTarget, PYRAMID2_PIVOT, SURFACE_BURNING};

const ACT_DISAPPEARED: u32 = 0x0000_1300;
const ACT_WALKING: u32 = 0x0400_0440;
const ACT_CROUCH_SLIDE: u32 = 0x0480_8459;
const ACT_SLIDE_KICK: u32 = 0x0180_08AA;
const ACT_FREEFALL: u32 = 0x0100_088C;
const ACT_FORWARD_ROLLOUT: u32 = 0x0100_08A6;
const ACT_BACKWARD_ROLLOUT: u32 = 0x0100_08AD;
const ACT_DIVE: u32 = 0x0188_088A;
const ACT_GROUND_POUND: u32 = 0x0080_08A9;
const ACT_GROUND_POUND_LAND: u32 = 0x0080_023C;
const ACT_DIVE_SLIDE: u32 = 0x0088_0456;
const ACT_STOMACH_SLIDE: u32 = 0x008C_0453;
const ACT_STOMACH_SLIDE_STOP: u32 = 0x0000_0386;
const ACT_BUTT_SLIDE: u32 = 0x0084_0452;
const ACT_BUTT_SLIDE_STOP: u32 = 0x0C00_033E;
const ACT_SLIDE_KICK_SLIDE: u32 = 0x0080_045A;
const ACT_SLIDE_KICK_SLIDE_STOP: u32 = 0x0800_0225;
const ACT_JUMP_LAND_STOP: u32 = 0x0C00_0230;
const ACT_DOUBLE_JUMP_LAND_STOP: u32 = 0x0C00_0231;
const ACT_FREEFALL_LAND_STOP: u32 = 0x0C00_0232;
const ACT_LONG_JUMP_LAND_STOP: u32 = 0x0800_023B;

/// `Mem::flags` bit: the rollout has entered (or started in) `ACT_SQUISHED`.
const MEM_SEEN_SQUISH: u32 = 1 << 0;

/// Clearance threshold (units) for pre-pinch activation (`INPUT_SQUISHED` fires at `<= 150.0`).
const PINCH_ACTIVATION_GAP: f32 = 180.0;
/// Proactive Phase-0 overhead clearance gate when under a dynamic `ceil_obj`.
const PROACTIVE_CEIL_GAP: f32 = 450.0;
/// Proactive Phase-0 horizontal/3D proximity gate for `SQUISHER_BHVS` objects.
const PROACTIVE_SQUISHER_DIST: f32 = 750.0;
/// Maximum squisher tracking distance for Phase-0 ETA gradient.
const APPROACH_TRACK_DIST: f32 = 1100.0;

/// Behaviours that commonly produce dynamic squish pinches (TTC blocks/hands,
/// WF Whomps/Thwomps, SSL Grindel/Spindel/ToxBox, LLL/BitFS Bullies, elevators).
const SQUISHER_BHVS: &[&str] = &[
    "bhvBitfsTiltingInvertedPyramid",
    "bhvPlatformOnTrack",
    "bhvThwomp",
    "bhvThwomp2",
    "bhvGrindel",
    "bhvSpindel",
    "bhvSmallWhomp",
    "bhvWhompKingBoss",
    "bhvSmallBully",
    "bhvBigBully",
    "bhvBigBullyWithMinions",
    "bhvSmallChillBully",
    "bhvBigChillBully",
    "bhvTTCRotatingSolid",
    "bhvTTCMovingBar",
    "bhvTTCTreadmill",
    "bhvTTCPendulum",
    "bhvTTCCog",
    "bhvTTCPitBlock",
    "bhvTTCElevator",
    "bhvTTC2DRotator",
    "bhvTTCSpinner",
    "bhvMovingYellowPlatform",
    "bhvElevator",
    "bhvWfSolidTowerPlatform",
    "bhvWfElevatorTowerPlatform",
    "bhvWfSlidingPlatform",
    "bhvCoffin",
    "bhvToxBox",
];

fn has_valid_normal(n: [f32; 3]) -> bool {
    n[0] * n[0] + n[1] * n[1] + n[2] * n[2] > 0.01
}

/// Whether Mario's current floor or ceiling triggers `act_squished`'s
/// `underSteepSurf` 10 u/f push (`floor->normal.y < 0.5` or `ceil->normal.y > -0.5`).
pub fn under_steep_surface(s: &St) -> bool {
    let steep_floor = has_valid_normal(s.floor_normal) && s.floor_normal[1] < 0.5;
    let steep_ceil = has_valid_normal(s.ceil_normal) && s.ceil_normal[1] > -0.5;
    steep_floor || steep_ceil
}

/// Horizontal escape direction `(nx, nz)` matching `act_squished`'s `surfAngle`
/// priority (steep ceiling overrides steep floor, `mario_actions_cutscene.c:1574-1582`).
fn steep_escape_xz(s: &St) -> Option<(f32, f32)> {
    if has_valid_normal(s.ceil_normal) && s.ceil_normal[1] > -0.5 {
        let len = s.ceil_normal[0].hypot(s.ceil_normal[2]);
        if len > 0.05 {
            return Some((s.ceil_normal[0] / len, s.ceil_normal[2] / len));
        }
    }
    if has_valid_normal(s.floor_normal) && s.floor_normal[1] < 0.5 {
        let len = s.floor_normal[0].hypot(s.floor_normal[2]);
        if len > 0.05 {
            return Some((s.floor_normal[0] / len, s.floor_normal[2] / len));
        }
    }
    None
}

/// Slow / laggy / hard-fall / knockback actions where entering and instantly
/// canceling `ACT_SQUISHED` recovers faster into `ACT_IDLE`.
pub fn is_laggy_or_cancelable_action(s: &St) -> bool {
    matches!(
        s.action,
        ACT_DIVE_SLIDE
            | ACT_STOMACH_SLIDE
            | ACT_STOMACH_SLIDE_STOP
            | ACT_BUTT_SLIDE
            | ACT_BUTT_SLIDE_STOP
            | ACT_SLIDE_KICK_SLIDE
            | ACT_SLIDE_KICK_SLIDE_STOP
            | ACT_GROUND_POUND
            | ACT_GROUND_POUND_LAND
            | ACT_DIVE
            | ACT_JUMP_LAND_STOP
            | ACT_DOUBLE_JUMP_LAND_STOP
            | ACT_FREEFALL_LAND_STOP
            | ACT_LONG_JUMP_LAND_STOP
            | 0x0002_0460 // ACT_HARD_BACKWARD_GROUND_KB
            | 0x0002_0461 // ACT_HARD_FORWARD_GROUND_KB
            | 0x0002_0462 // ACT_BACKWARD_GROUND_KB
            | 0x0002_0463 // ACT_FORWARD_GROUND_KB
            | 0x0002_0464 // ACT_SOFT_BACKWARD_GROUND_KB
            | 0x0002_0465 // ACT_SOFT_FORWARD_GROUND_KB
            | 0x0002_0466 // ACT_GROUND_BONK
            | 0x0000_08A7 // ACT_AIR_HIT_WALL
            | 0x0102_08B0 // ACT_BACKWARD_AIR_KB
            | 0x0102_08B1 // ACT_FORWARD_AIR_KB
            | 0x0102_08B2 // ACT_HARD_FORWARD_AIR_KB
            | 0x0102_08B3 // ACT_HARD_BACKWARD_AIR_KB
            | 0x0102_08AD // ACT_THROWN_BACKWARD
            | 0x0102_08AE // ACT_THROWN_FORWARD
    ) || (s.action == ACT_FREEFALL && s.vel[1] <= -35.0)
}

/// Fast movement, diving, falling, or laggy actions eligible for Phase-0 proactive
/// squish approach within [`PROACTIVE_SQUISHER_DIST`] of a dynamic squisher.
pub fn is_proactive_approach_action(s: &St) -> bool {
    is_laggy_or_cancelable_action(s)
        || s.forward_vel.abs() >= 16.0
        || s.vel[0].hypot(s.vel[2]) >= 16.0
        || (s.action & ACT_FLAG_AIR != 0 && s.vel[1] <= -5.0)
}

fn nearest_squisher(s: &St, max_dist: f32) -> Option<([f32; 3], f32)> {
    let mut best: Option<([f32; 3], f32)> = None;
    for o in s.objects() {
        if !SQUISHER_BHVS.contains(&o.bhv_name()) {
            continue;
        }
        let d = dist(s.pos, o.pos);
        if d <= max_dist && best.is_none_or(|(_, bd)| d < bd) {
            best = Some((o.pos, d));
        }
    }
    best
}

fn world_yaw(dx: f32, dz: f32) -> i16 {
    (dx.atan2(dz) * (65536.0 / TAU)).round() as i32 as i16
}

fn stick_along(s: &St, yaw: i16) -> (i8, i8) {
    let rel = (yaw.wrapping_sub(s.cam_yaw) as f32) * TAU / 65536.0;
    let t = 121.0;
    let raw = |v: f32| {
        if v.abs() < 0.5 {
            0
        } else {
            (v + 6.0 * v.signum()).round().clamp(-127.0, 127.0) as i8
        }
    };
    (raw(t * rel.sin()), raw(-t * rel.cos()))
}

pub struct SquishCancel;

/// Hand-off tilt for the BitFS lip mode: `PyramidOscillate` builds the
/// `+X`-heavy load (`nx + nz >= 0.69`), and `SquishCancel` stays broadly
/// eligible across diagonal load -> west-corner slide-kick traverse ->
/// Track-carry staging so it never starves while `nx` trades into `nz`.
const LIP_HANDOFF_NX: f32 = 0.15;
const LIP_HANDOFF_NZ: f32 = 0.15;
const LIP_HANDOFF_SUM: f32 = 0.45;
/// Rider ticks the zero-A crossing from the `+X` load point to the Track
/// staging box takes (live JP, `engine/tests/bitfs_0xa_squish.rs`).
const CROSS_FRAMES: f32 = 25.0;

/// Largest top-face rise per unit of travel a zero-A slide kick still leaves
/// the ground on (live JP: launches at 0.29 land at once, 0.19 fly).
const KICK_MAX_RISE: f32 = 0.30;

/// Return pass: Track-centre offset east of the window's west end that the
/// crossing is timed for (boards on the f3795/f3796-phase poses, the last
/// two clean return ticks, which need the least `-x` tilt).
const RETURN_BOARD_LEAD: f32 = 28.0;

/// Rise of the tilted top face per unit travelled along world yaw `yaw`
/// (positive: uphill) for the raw pyramid normal `n`.
fn heading_rise(n: [f32; 3], yaw: i16) -> f32 {
    let a = yaw as f32 * TAU / 65536.0;
    -(a.sin() * n[0] + a.cos() * n[2]) / n[1].max(0.1)
}

/// Whether Mario is riding Pyramid 2 or airborne directly over it (e.g., mid
/// `ACT_SLIDE_KICK` crossing toward the raised west corner).
fn over_pyramid2(s: &St, ctx: &LipCtx) -> bool {
    ctx.on_pyramid
        || (s.pos[1] > lipsquish::LAVA_Y
            && (s.pos[0] - PYRAMID2_PIVOT[0]).abs() < 420.0
            && (s.pos[2] - PYRAMID2_PIVOT[2]).abs() < 450.0
            && s.action & ACT_FLAG_AIR != 0)
}

// ---------------------------------------------------------------------------
// v22->v28: BitFS Pyramid 1 open-air stomp-squish mode (raised-rim + underside window)
// ---------------------------------------------------------------------------

/// Pyramid 1 pivot (slot 84) in BitFS area 1.
const PYRAMID1_PIVOT: [f32; 3] = [-1945.0, -3225.0, -715.0];

const SLOT83_PIVOT: [f32; 3] = [-2866., -3225., -715.];

/// Align the raised rim with the controller's first axis. Swapping X and Z
/// is its own inverse. Collision queries always use the original world frame.
#[derive(Clone, Copy, Debug)]
struct Rim {
    pivot: [f32; 3],
    along_z: bool,
}

impl Rim {
    fn axes(self, [x,y,z]: [f32; 3]) -> [f32; 3] {
        if self.along_z { [z,y,x] } else { [x,y,z] }
    }

    fn yaw(self, dx: f32, dz: f32) -> i16 {
        if self.along_z { world_yaw(dz, dx) } else { world_yaw(dx, dz) }
    }
}

fn valid_pyramid_normal([x, y, z]: [f32; 3]) -> bool {
    (0.1..=1.01).contains(&y) && x.hypot(z) <= 1.0
}

/// Phase-1 steep tilt target before committing an uphill rim transit.
pub const STEEP_PRE_RIM_NX: f32 = 0.52;

/// Maximum smooth single-frame yaw delta (in SM64 angle units) when walking
/// fast (`fv > 12`) so SM64 never triggers `ACT_TURNING_AROUND`.
const MAX_WALK_TURN: i16 = 0x1400;

/// Airborne non-attacking actions that trigger `INT_HIT_FROM_ABOVE` (`invincTimer = 0`)
/// and do not enter `ACT_BACKWARD_AIR_KB` on `AIR_STEP_HIT_WALL`.
pub fn is_freefall_stomp_action(action: u32) -> bool {
    matches!(action, ACT_FREEFALL | ACT_FORWARD_ROLLOUT | ACT_BACKWARD_ROLLOUT)
}

/// Live JP WASM-verified off-rim Bully 27 X-offset relative to `PYRAMID1_PIVOT[0]`
/// for the `4.132x` (`192 u/f`) steep-ceiling release window (`b_y ≈ -2943`).
///
/// Probed live on `sm64_headless.jp.wasm`: `[268..272]` at `|nx|=0.35`,
/// `[257..260]` at `0.38`, `[241..244]` at `0.42`, `[218..222]` at `0.48`,
/// `[203..207]` at `0.52`, `[191..195]` at `0.55` ->
/// `±(259 - 395 * (|nx| - 0.38))` (East for `nx < 0`, West for `nx > 0`).
pub fn off_rim_bully_dx(nx: f32) -> f32 {
    let raised_sx = if nx < 0.0 { 1.0f32 } else { -1.0f32 };
    let dist = (259.0 - 395.0 * (nx.abs() - 0.38)).clamp(180.0, 290.0);
    raised_sx * dist
}

/// World X coordinate of Pyramid 1's raised top-face rim (`X_local = ±307`)
/// at surface normal `normal`.
pub fn raised_rim_x(normal: [f32; 3]) -> f32 {
    raised_rim_at(PYRAMID1_PIVOT[0], normal)
}

fn raised_rim_at(origin: f32, normal: [f32; 3]) -> f32 {
    let raised_sx = if normal[0] < 0.0 { 1.0f32 } else { -1.0f32 };
    let ny = normal[1].max(0.1);
    let edge_dx = (307.0 * ny - 307.0 * normal[0].abs()).max(70.0);
    origin + raised_sx * edge_dx
}

/// Minimum Bully 27 `oForwardVel` for zero-OOB-hold Pyramid-Top Pull-Through `3×`
/// (`55.0 -> 163.97 u/f` in 3 dry frames; `65.47 -> 195.33` across 24 pockets).
pub const PULLTHROUGH_MIN_BULLY_FV: f32 = bullyfst::PULLTHROUGH_CRIT_FV;
pub const PULLTHROUGH_BULLY_DX_MIN: f32 = 80.0;
pub const PULLTHROUGH_BULLY_DX_MAX: f32 = 160.0;
pub const PULLTHROUGH_MARIO_DX_MIN: f32 = 137.0;
pub const PULLTHROUGH_MARIO_DX_MAX: f32 = 168.0;
pub const PULLTHROUGH_MARIO_Y_MIN: f32 = -2955.0;
pub const PULLTHROUGH_MARIO_Y_MAX: f32 = -2935.0;

/// Live context for the Pyramid 1 open-air stomp-squish and Pull-Through `3×` modes.
#[derive(Clone, Copy, Debug)]
pub struct StompSquishCtx {
    rim: Rim,
    pub pyramid_slot: u16,
    pub pyramid_normal: [f32; 3],
    pub bully_slot: u16,
    pub bully_pos: [f32; 3],
    pub bully_action: i32,
    pub bully_timer: i32,
    pub bully_yaw: i32,
    /// Steep (`ceil_ny > -0.5`) underside squish pocket (`CRUSH_GAP <= ceil - LAVA_Y <= 150`)
    /// on Pyramid 1's raised side, verified via `lipsquish::Ceilings` + `quarter_step`.
    pub underside_pocket: Option<[f32; 3]>,
    /// Live Pyramid-Top Pull-Through `3×` pocket (`m_dx ∈ [137..168]`, `m_y ∈ [-2955..-2935]`)
    /// when Bully 27 is on the raised top face (`b_dx ∈ [80..160]`) heading inward.
    pub pullthrough_pocket: Option<[f32; 3]>,
}

// World yaw 95 degrees gives the push vector. Stand west of B27 so
// contact sends it east, then face against the push
// before the cancel. North is -Z in the course coordinate system.
const EAST_PUSH: i16 = 17_294;
const WEST_FACE: i16 = EAST_PUSH.wrapping_add(i16::MIN);

fn west_facing(yaw: i16) -> bool {
    (32768..=54613).contains(&(yaw as u16))
}

impl StompSquishCtx {
    fn north_contact(&self, s: &St) -> Option<[f32; 3]> {
        if self.pyramid_slot != 84 || !self.rim.along_z || self.pyramid_normal[2] <= 0.
            || !s.objects().iter().any(|o| o.slot == 85 && o.bhv_name() == "bhvPlatformOnTrack")
        {
            return None;
        }
        let a = EAST_PUSH as f32 * TAU / 65536.;
        let [x, y, z] = self.bully_pos;
        Some([x - 55. * a.sin(), y.max(-2943.), z - 55. * a.cos()])
    }
}

/// B27 can orbit just under the lava for thousands of frames. It cannot
/// be stomped there. Load the dipping side from a dry spot until the
/// pyramid can lift it out. Match the v39 squish-site tilt and radius.
fn extraction_aim(s: &St) -> Option<[f32; 3]> {
    if s.zone() != (19, 1) || lipsquish::on_lava(s) || !matches!(s.floor_obj, Some(83 | 84)) {
        return None;
    }
    let p = s.objects().iter().find(|p| Some(p.slot) == s.floor_obj
        && p.bhv_name() == "bhvBitfsTiltingInvertedPyramid"
        && p.pos == if p.slot == 84 { PYRAMID1_PIVOT } else { SLOT83_PIVOT })?;
    let [nx, _, nz] = p.pyramid_normal;
    if !valid_pyramid_normal(p.pyramid_normal) || nx.abs() + nz.abs() < 0.30 || s.dist(p.pos) > 309. {
        return None;
    }
    let b = s.objects().iter().find(|b| b.slot == 27 && b.bhv_name() == "bhvSmallBully"
        && b.action == bullyfst::BULLY_ACT_KNOCKBACK && bullyfst::is_oob_battery(b)
        && s.hdist(b.pos) <= 500.)?;
    let (dx, dz) = (b.pos[0] - p.pos[0], b.pos[2] - p.pos[2]);
    let r = dx.hypot(dz);
    if !(180.0..=500.0).contains(&r) || nx * dx + nz * dz <= 0. {
        return None;
    }
    let off = dyngeo::pyramid_top_offset(p.pyramid_normal, [180. * dx / r, 180. * dz / r]);
    let target = [p.pos[0] + off[0], p.pos[1] + off[1], p.pos[2] + off[2]];
    (target[1] > lipsquish::LAVA_Y).then_some(target)
}

/// Whether Bully 27 is on Pyramid 1's raised top-face corridor
/// (`raised_sx * b_dx ∈ [80..160]`) in knockback and heading INWARD
/// (`raised_sx * sin(yaw) < -0.5`), the exact Pull-Through `3×` setup.
pub fn is_pullthrough_bully_window(normal: [f32; 3], bully: &obrrt_core::Obj) -> bool {
    let rim = Rim { pivot: PYRAMID1_PIVOT, along_z: false };
    pullthrough_window(rim, normal, bully)
}

fn pullthrough_window(rim: Rim, normal: [f32; 3], bully: &obrrt_core::Obj) -> bool {
    let nx = rim.axes(normal)[0];
    let dx = rim.axes(bully.pos)[0] - rim.axes(rim.pivot)[0];
    let yaw = bully.yaw as i16 as f32 * TAU / 65536.0;
    let velocity = if rim.along_z { yaw.cos() } else { yaw.sin() };
    (0.27..=0.42).contains(&nx.abs())
        && bully.action == bullyfst::BULLY_ACT_KNOCKBACK && bully.pos[1] >= -2960.
        && (PULLTHROUGH_BULLY_DX_MIN..=PULLTHROUGH_BULLY_DX_MAX).contains(&(-nx.signum() * dx))
        && nx.signum() * velocity > 0.5
}

/// Optimal Pull-Through `3×` underside pocket (`raised_sx * m_dx ∈ [137..168]`,
/// `m_y ∈ [-2955..-2935]`, outward of Bully 27 so `push_mario_out_of_object` pushes
/// Mario outward while `4.132 * V` launches Mario inward through Bully 27).
pub fn pullthrough_pocket_target(normal: [f32; 3], bully_pos: [f32; 3]) -> Option<[f32; 3]> {
    pullthrough_target(Rim { pivot: PYRAMID1_PIVOT, along_z: false }, normal, bully_pos)
}

fn pullthrough_target(rim: Rim, normal: [f32; 3], bully_pos: [f32; 3]) -> Option<[f32; 3]> {
    let normal = rim.axes(normal);
    let bully_pos = rim.axes(bully_pos);
    let pivot = rim.axes(rim.pivot);
    let nx = normal[0];
    if !(0.27..=0.42).contains(&nx.abs()) {
        return None;
    }
    let raised_sx = if nx < 0.0 { 1.0f32 } else { -1.0f32 };
    let b_dx = raised_sx * (bully_pos[0] - pivot[0]);
    if !(PULLTHROUGH_BULLY_DX_MIN..=PULLTHROUGH_BULLY_DX_MAX).contains(&b_dx) {
        return None;
    }
    let m_dx = (b_dx + 60.0).clamp(PULLTHROUGH_MARIO_DX_MIN, PULLTHROUGH_MARIO_DX_MAX);
    let m_y = if nx.abs() <= 0.31 { -2940.0f32 } else { -2938.0f32 }
        .clamp(PULLTHROUGH_MARIO_Y_MIN, PULLTHROUGH_MARIO_Y_MAX);
    let cand = rim.axes([pivot[0] + raised_sx * m_dx, m_y, bully_pos[2]]);
    quarter_step::in_collision_cells(cand).then_some(cand)
}

/// Estimates Bully 27's horizontal frame speed from consecutive trajectory states.
pub fn traj_bully_speed(traj: &[St], bully_slot: u16) -> Option<f32> {
    let [prev, curr] = traj.last_chunk::<2>()?;
    if curr.frame != prev.frame + 1 {
        return None;
    }
    let b0 = prev.objects().iter().find(|o| o.slot == bully_slot)?;
    let b1 = curr.objects().iter().find(|o| o.slot == bully_slot)?;
    Some((b1.pos[0] - b0.pos[0]).hypot(b1.pos[2] - b0.pos[2]))
}

/// Whether `(s, ctx, bully_fv)` satisfies the live-proven Pyramid-Top Pull-Through `3×`
/// configuration (`V >= 55 u/f`, `b_dx ∈ [80..160]` inward, `m_dx ∈ [137..168]` outward of Bully).
pub fn is_pullthrough_3x_ready(s: &St, ctx: &StompSquishCtx, bully_fv: Option<f32>) -> bool {
    let Some(pocket) = ctx.pullthrough_pocket.map(|p| ctx.rim.axes(p)) else {
        return false;
    };
    if bully_fv.is_some_and(|v| v.abs() < PULLTHROUGH_MIN_BULLY_FV) {
        return false;
    }
    let normal = ctx.rim.axes(ctx.pyramid_normal);
    let pivot = ctx.rim.axes(ctx.rim.pivot);
    let pos = ctx.rim.axes(s.pos);
    let bully_pos = ctx.rim.axes(ctx.bully_pos);
    let nx = normal[0];
    let raised_sx = if nx < 0.0 { 1.0f32 } else { -1.0f32 };
    let m_dx = raised_sx * (pos[0] - pivot[0]);
    let b_dx = raised_sx * (bully_pos[0] - pivot[0]);
    m_dx > b_dx
        && (PULLTHROUGH_MARIO_DX_MIN - 15.0..=PULLTHROUGH_MARIO_DX_MAX + 25.0).contains(&m_dx)
        && (pos[2] - pocket[2]).abs() <= 109.0
}

/// Computes the steep-ceiling (`cny > -0.5`) underside squish pocket (`CRUSH_GAP <= ceil - lava <= 150`)
/// on Pyramid 1's raised side using exact SM64 pyramid surfaces (`lipsquish::Ceilings`)
/// and quarter-step collision bounds (`quarter_step::in_collision_cells`).
pub fn find_underside_squish_pocket(normal: [f32; 3], bully_pos: [f32; 3]) -> Option<[f32; 3]> {
    underside_at(PYRAMID1_PIVOT, normal, bully_pos)
}

fn underside_at(pivot: [f32; 3], normal: [f32; 3], bully_pos: [f32; 3]) -> Option<[f32; 3]> {
    let ceils = lipsquish::Ceilings::new(normal, pivot);
    let raised_sx = if normal[0] != 0.0 { -normal[0].signum() } else { 1.0 };
    let raised_sz = if normal[2].abs() > 0.05 { -normal[2].signum() } else { 0.0 };
    let bully_dx = (bully_pos[0] - pivot[0]).clamp(-220.0, 220.0);
    let bully_dz = (bully_pos[2] - pivot[2]).clamp(-220.0, 220.0);

    let mut best: Option<([f32; 3], f32)> = None;
    let mut consider = |px: f32, pz: f32| {
        let cand = [px, lipsquish::LAVA_Y + 100.0, pz];
        if !quarter_step::in_collision_cells(cand) {
            return;
        }
        if let Some((ceil_y, cn)) = ceils.ceil_surf(px, lipsquish::LAVA_Y + 80.0, pz) {
            let gap = ceil_y - lipsquish::LAVA_Y;
            if cn[1] > bullyfst::STEEP_CEIL_NY_THRESHOLD
                && (lipsquish::CRUSH_GAP..=dyngeo::SQUISH_MAX_GAP).contains(&gap)
            {
                let d = (px - bully_pos[0]).hypot(pz - bully_pos[2]);
                let headroom_pen = if gap >= 95.0 { 0.0 } else { (95.0 - gap) * 2.0 };
                let score = d + headroom_pen;
                let y = (ceil_y - 25.0).max(lipsquish::LAVA_Y + 101.0);
                if best.is_none_or(|(_, bs)| score < bs) {
                    best = Some(([px, y, pz], score));
                }
            }
        }
    };

    for d in [95.0f32, 115.0, 125.0, 135.0, 150.0, 170.0] {
        let px = pivot[0] + raised_sx * d;
        for dz in [0.0f32, bully_dz * 0.4, bully_dz * 0.75, raised_sz * 60.0] {
            consider(px, pivot[2] + dz);
        }
    }
    if normal[2].abs() >= bullyfst::UPHILL_DIVE_MIN_TILT_NX && raised_sz != 0.0 {
        for d in [95.0f32, 115.0, 130.0, 150.0] {
            let pz = pivot[2] + raised_sz * d;
            for dx in [0.0f32, bully_dx * 0.4, raised_sx * 60.0] {
                consider(pivot[0] + dx, pz);
            }
        }
    }
    best.map(|(pt, _)| pt)
}

/// Pick the nearest usable pyramid and the raised side facing Bully 27.
/// Prefer the north edge on P84, otherwise the larger raised projection.
pub fn stomp_squish_mode(s: &St) -> Option<StompSquishCtx> {
    if s.zone() != (19, 1) || !s.alive() || (lipsquish::on_lava(s) && s.action != ACT_SQUISHED)
        || !s.pos.into_iter().all(f32::is_finite) || s.pos[1] < lipsquish::LAVA_Y
    {
        return None;
    }
    let bully = s.objects().iter().find(|o|
        o.slot == 27 && o.bhv_name() == "bhvSmallBully"
            && (0..bullyfst::BULLY_ACT_LAVA_DEATH).contains(&o.action)
            && (-3075.0..=-2600.0).contains(&o.pos[1])
    )?;
    let (pyr, rim) = s.objects().iter().filter_map(|p| {
        let pivot = match p.slot {
            84 => PYRAMID1_PIVOT,
            83 => SLOT83_PIVOT,
            _ => return None,
        };
        let n = p.pyramid_normal;
        if p.bhv_name() != "bhvBitfsTiltingInvertedPyramid" || p.pos != pivot
            || !valid_pyramid_normal(n) || dist(s.pos, pivot) > 650.
            || dist(bully.pos, pivot) > 600.
        {
            return None;
        }
        let raised = |i: usize| {
            let continuing = matches!(s.action, ACT_DIVE | ACT_DIVE_SLIDE)
                || (is_freefall_stomp_action(s.action) && n[i] * (s.pos[i] - pivot[i]) < 0.)
                || (bully.action == bullyfst::BULLY_ACT_KNOCKBACK && bully.timer <= 12);
            // Allow the approach before full dive tilt, but only on the
            // rim with B27 nearby. Preserve the established transit gate.
            let near_rim = s.hdist(bully.pos) <= 500.
                && (bully.pos[i] - pivot[i]).abs() >= 80.
                && (s.pos[i] - pivot[i]).abs() <= 360.;
            let threshold = if continuing || near_rim { 0.18 } else { bullyfst::UPHILL_DIVE_MIN_TILT_NX };
            n[i].abs() >= threshold && n[i] * (bully.pos[i] - pivot[i]) < 0.
        };
        let axis = if p.slot == 84 && n[2] > 0. && raised(2) {
            2
        } else {
            [0, 2].into_iter().filter(|&i| raised(i))
                .max_by(|&i, &j| (n[i] * (bully.pos[i] - pivot[i])).abs()
                    .total_cmp(&(n[j] * (bully.pos[j] - pivot[j])).abs()))?
        };
        Some((p, Rim { pivot, along_z: axis == 2 }))
    }).min_by(|(a,_), (b,_)| dist(s.pos, a.pos).total_cmp(&dist(s.pos, b.pos)))?;
    let normal = pyr.pyramid_normal;
    let underside_pocket = underside_at(pyr.pos, normal, bully.pos);
    let pullthrough_pocket = if pullthrough_window(rim, normal, bully) {
        pullthrough_target(rim, normal, bully.pos)
    } else { None };
    Some(StompSquishCtx {
        rim,
        pyramid_slot: pyr.slot,
        pyramid_normal: normal,
        bully_slot: bully.slot,
        bully_pos: bully.pos,
        bully_action: bully.action,
        bully_timer: bully.timer,
        bully_yaw: bully.yaw,
        underside_pocket,
        pullthrough_pocket,
    })
}

/// Stomp-squish ETA (v28 3-phase gradient):
/// - Phase 1 (contour steep-tilt `|nx| -> 0.52` & speed `fv -> 29`): `26.0..75.0`
/// - Phase 2 (rim transit `ACT_DIVE` -> `ACT_DIVE_SLIDE` -> rim positioning): `15.0..28.0`
/// - Phase 3 (`ACT_FREEFALL` / rollout inward stomp over `[b_dx-80..b_dx-30]`): `3.5..14.0`
fn stomp_squish_eta(s: &St, ctx: &StompSquishCtx) -> f64 {
    if let Some(contact) = ctx.north_contact(s) {
        let west = if west_facing(s.yaw) { 0. } else { 3. };
        let push = if ctx.bully_action == bullyfst::BULLY_ACT_KNOCKBACK {
            f64::from((ctx.bully_yaw as i16).wrapping_sub(EAST_PUSH).unsigned_abs()) / 8192.
        } else { 2. };
        let phase = if is_freefall_stomp_action(s.action) { 3.5 } else { 12. };
        return phase + west + push + f64::from(s.hdist(contact) / 32.);
    }
    let normal = ctx.rim.axes(ctx.pyramid_normal);
    let pivot = ctx.rim.axes(ctx.rim.pivot);
    let pos = ctx.rim.axes(s.pos);
    let bully_pos = ctx.rim.axes(ctx.bully_pos);
    let nx = normal[0];
    let raised_sx = if nx < 0.0 { 1.0f32 } else { -1.0f32 };
    let mario_dx = pos[0] - pivot[0];
    let bully_dx = bully_pos[0] - pivot[0];

    if let Some(pocket) = ctx.pullthrough_pocket.map(|p| ctx.rim.axes(p)) {
        if s.action == bullyfst::ACT_FREEFALL_LAND && s.forward_vel.abs() > 64.0 {
            return 1.2;
        }
        let d_pt = (pos[0] - pocket[0]).hypot(pos[2] - pocket[2]);
        if is_pullthrough_3x_ready(s, ctx, None) {
            return (2.5 + f64::from(d_pt / 40.0)).clamp(2.5, 10.0);
        }
        return (4.0 + f64::from(d_pt / 35.0)).clamp(4.0, 14.0);
    }

    let off_rim_x = pivot[0] + off_rim_bully_dx(nx);
    let stomp_x = if ctx.bully_action == bullyfst::BULLY_ACT_KNOCKBACK
        || raised_sx * bully_dx > 130.0
    {
        bully_pos[0] - raised_sx * 55.0
    } else {
        off_rim_x - raised_sx * 55.0
    };
    let d_stomp = (pos[0] - stomp_x).hypot(pos[2] - bully_pos[2]);
    let d_bully = (pos[0] - bully_pos[0]).hypot(pos[2] - bully_pos[2]);

    if is_freefall_stomp_action(s.action) {
        let inward_yaw = ctx.rim.yaw(nx.signum(), 0.);
        let yaw_pen = (inward_yaw.wrapping_sub(s.yaw).unsigned_abs() as f64) / 8192.0 * 2.5;
        let desc_bonus = if s.vel[1] < 0.0 && s.pos[1] > bully_pos[1] { 0.0 } else { 2.0 };
        return (3.5 + f64::from(d_stomp / 30.0) + yaw_pen + desc_bonus).clamp(3.5, 14.0);
    }
    if ctx.bully_action == bullyfst::BULLY_ACT_KNOCKBACK {
        let d_pocket = ctx
            .underside_pocket.map(|p| ctx.rim.axes(p))
            .map_or(d_bully, |p| (pos[0] - p[0]).hypot(pos[2] - p[2]));
        return (12.0 + f64::from(d_pocket / 40.0)).clamp(12.0, 22.0);
    }
    if matches!(s.action, ACT_DIVE | ACT_DIVE_SLIDE) {
        let rim_x = raised_rim_at(pivot[0], normal);
        let d_rim = (pos[0] - rim_x).hypot(pos[2] - pivot[2]);
        return (14.5 + f64::from(d_rim / 42.0)).clamp(14.5, 25.0);
    }
    let nx_def = ((STEEP_PRE_RIM_NX - nx.abs()).max(0.0) / 0.02) * 0.4;
    if s.forward_vel >= 29.0 || raised_sx * mario_dx >= 40.0 {
        return (16.0 + f64::from(d_bully / 40.0) + f64::from(nx_def).min(6.0)).clamp(16.0, 42.0);
    }
    let speed_def = (29.0 - s.forward_vel.max(0.0)) * 0.45;
    (26.0 + f64::from(speed_def) + f64::from(d_bully / 45.0) + f64::from(nx_def).min(12.0)).clamp(26.0, 75.0)
}

/// **BitFS Track-lip mode** (`inverse::lipsquish`): Pyramid 2 is loaded and
/// Mario is either riding/crossing it with a usable two-component diagonal
/// tilt (`nx >= 0.15, nz >= 0.15, nx + nz >= 0.45`), or standing on the Track
/// near the lip strip. Returns the live context and lip target.
pub fn lip_mode(s: &St) -> Option<(LipCtx, LipTarget)> {
    let ctx = LipCtx::read(s)?;
    if lipsquish::on_lava(s) || ctx.pyramid_slot != 84 || !valid_pyramid_normal(ctx.normal)
        || dist(s.pos, PYRAMID2_PIVOT) > 800. || ctx.normal[0].abs() + ctx.normal[2].abs() < 0.30
    {
        return None;
    }
    let mut t = LipTarget::for_ctx(&ctx);
    let [lx, lz] = ctx.carry_aim(&t);
    let near_lip = (s.pos[0] - lx).hypot(s.pos[2] - lz) < 750.0;
    let snx = t.side * ctx.normal[0];
    let loaded = snx >= LIP_HANDOFF_NX && ctx.normal[2] >= LIP_HANDOFF_NZ && snx + ctx.normal[2] >= LIP_HANDOFF_SUM;
    if (over_pyramid2(s, &ctx) && loaded) || (ctx.on_track(s) && near_lip && (s.pos[2] + 306.0).abs() < 260.0) {
        t.nx_min = 0.28;
        t.nz_min = 0.34;
        return Some((ctx, t));
    }
    None
}

/// Frames for the Track (moving `+8` x per tick near Pyramid 2) to bring its
/// centre into the lip phase window, given Mario arrives in `travel` frames.
fn lip_phase_frames(ctx: &LipCtx, t: &LipTarget, travel: f32) -> f32 {
    let Some((_, c)) = ctx.track else {
        return 20.0;
    };
    if t.pass == lipsquish::TrackPass::Return {
        // The Track comes back from the east; exact path timing to the
        // latest clean boarding pose (lowest `|nx|` needed).
        return match ctx.frames_until_return_x(t.track_window().0 + RETURN_BOARD_LEAD) {
            Some(f) => (f as f32 - travel).max(0.0),
            None => 30.0,
        };
    }
    let (lo, hi) = t.track_window();
    let at = c[0] + lipsquish::TRACK_STEP_NEAR_PYRAMID2[0] * travel;
    // Waiting for a Track that has not arrived costs frames; a Track that
    // already passed the window is (nearly) unrecoverable this lap.
    if at < lo { (lo - at) / 8.0 } else if at > hi { 30.0 + (at - hi) / 8.0 } else { 0.0 }
}

/// Euclidean distance from `(x, z)` to a [`lipsquish::StagingBox`] (0 inside).
fn dist_to_box(x: f32, z: f32, sb: &lipsquish::StagingBox) -> f32 {
    let dx = (sb.x.0 - x).max(0.0).max(x - sb.x.1);
    let dz = (sb.z.0 - z).max(0.0).max(z - sb.z.1);
    dx.hypot(dz)
}

/// BitFS Phase-0/1 ETA toward a clean Track-carry / Track-lip cancel:
/// - `1.5..2.5` frames when standing in a clean Track-carry pixel (`Carry::Clean`
///   or direct next-tick `clean_cancel`),
/// - `3.5..11.5` frames when on the Track approaching the live `StagingBox` or
///   under the raised corner ceiling,
/// - `12.5..74.0` frames while diagonal-loading / crossing Pyramid 2 toward
///   the Track-carry staging box.
fn lip_eta(s: &St, ctx: &LipCtx, t: &LipTarget) -> f64 {
    if let Some(cf) = ctx.carry(s)
        && let Carry::Clean { entry, .. } = cf.outcome
    {
        return (1.0 + 0.5 * f64::from(entry)).min(3.0);
    }
    if let Some(f) = ctx.next_tick(s) {
        if f.clean_cancel() {
            return 1.5;
        }
        if let Some(g) = f.entry.gap() {
            // Under the raised corner: distance of the gap from the window.
            let miss = if g < lipsquish::CRUSH_GAP { lipsquish::CRUSH_GAP - g } else { (g - 150.0).max(0.0) };
            return (4.0 + f64::from(miss) / 10.0).min(11.0);
        }
    }
    if ctx.on_track(s)
        && let Some(sb) = ctx.staging_box()
    {
        let d_box = dist_to_box(s.pos[0], s.pos[2], &sb);
        if d_box < 80.0 {
            return (3.5 + f64::from(d_box) / 10.0).min(11.5);
        }
    }
    let [lx, lz] = ctx.carry_aim(t);
    let dist_stage = (s.pos[0] - lx).hypot(s.pos[2] - lz);
    let travel = dist_stage / s.forward_vel.abs().max(24.0);
    // On Pyramid 2, nx + nz is conserved during the +Z-rim traverse (nx trades
    // 1-for-1 into nz while ny drops), so score the diagonal sum deficit as
    // well as component floors.
    let snx = t.side * ctx.normal[0];
    let sum_def = ((0.69 - (snx + ctx.normal[2])).max(0.0) / 0.01).min(30.0);
    let tilt = if over_pyramid2(s, ctx) {
        let on_load_half = t.side * (s.pos[0] - PYRAMID2_PIVOT[0]) > 40.0;
        if on_load_half {
            sum_def.max(((0.38 - snx).max(0.0) / 0.01).min(25.0))
        } else {
            sum_def.max(((0.26 - snx).max(0.0) / 0.01).min(25.0))
                .max(((0.37 - ctx.normal[2]).max(0.0) / 0.01).min(25.0))
        }
    } else if ctx.staging_box().is_some() {
        0.0
    } else {
        35.0
    };
    let phase = lip_phase_frames(ctx, t, travel);
    f64::from(12.5 + travel.max(tilt) + phase).clamp(12.5, 74.0)
}

impl SquishCancel {
    /// Eligibility gate:
    /// - **(a)** Already in `ACT_SQUISHED` (`0x0002_0339`, note `ACT_GROUP_CUTSCENE`
    ///   so `s.controllable()` is false!) while instant un-squish is still reachable
    ///   (`action_state == 0` or under a steep floor/ceiling).
    /// - **(b)** Controllable and near a squish-capable pinch: either a dynamic
    ///   low-ceiling pinch (`0 <= ceil_gap <= 180.0`) or within range of a moving
    ///   crusher/ceiling (`bhvThwomp`, `bhvSmallWhomp`, `bhvGrindel`, `bhvTTC*`,
    ///   `bhv*Bully*`, etc.) while executing a cancelable/laggy action or under a
    ///   dynamic ceiling (`ceil_gap <= 320.0`).
    pub fn applies(s: &St) -> bool {
        if !s.alive() || s.modal() || s.play_mode != 0 {
            return false;
        }
        // (a) Already in ACT_SQUISHED: steer escape / exact cancel frame.
        if s.action == ACT_SQUISHED {
            return s.action_state == 0 || under_steep_surface(s);
        }
        if !s.controllable() || s.squish_timer > 0 {
            return false;
        }
        let gap = s.ceil_gap();
        let has_dynamic_surf = s.floor_obj.is_some() || s.ceil_obj.is_some();
        // (b4) BitFS Pyramid-2 Track-lip mode: eligible at any speed (the tilt
        // is built standing still, which (b3) never saw: 25 tries / 0 met).
        if lip_mode(s).is_some() {
            return true;
        }
        // (b5) BitFS Pyramid-1 open-air stomp-squish mode (v22): eligible
        // when pyramid tilt and bully positioning satisfy the steep-ceiling
        // stomp-squish prerequisites (prevents the v21 472/0 broken directive).
        if stomp_squish_mode(s).is_some() || extraction_aim(s).is_some() {
            return true;
        }
        // The ordinary moving-object approach is too permissive on the lower
        // deck. A flat pyramid, invalid normal or missing contact must not
        // re-enter through the generic fast-walk or low-ceiling fallback.
        if s.zone() == (19, 1) && (s.pos[1] < -2000.
            || matches!(s.floor_obj, Some(83 | 84)) || matches!(s.ceil_obj, Some(83 | 84)))
        {
            return false;
        }
        // (b1) Low-ceiling dynamic pinch (INPUT_SQUISHED triggers at <= 150u).
        if (0.0..=PINCH_ACTIVATION_GAP).contains(&gap)
            && (has_dynamic_surf || nearest_squisher(s, 900.0).is_some())
        {
            return true;
        }
        // (b2) Phase-0 proactive gate: under a dynamic overhead ceiling within 450u.
        if s.ceil_obj.is_some() && (0.0..=PROACTIVE_CEIL_GAP).contains(&gap) {
            return true;
        }
        // (b3) Phase-0 proactive approach: fast movement / diving / falling / laggy action
        // within 750u of any dynamic squisher (TTC solids/hands, Thwomps, Whomps, Bullies, etc.).
        if is_proactive_approach_action(s)
            && nearest_squisher(s, PROACTIVE_SQUISHER_DIST).is_some()
        {
            return true;
        }
        false
    }
}

impl Objective for SquishCancel {
    fn needs_objects(&self) -> bool {
        true
    }
    fn dense_keep(&self) -> DenseKeep {
        DenseKeep::Every { n: 2, air: true }
    }
    fn precision(&self) -> Precision {
        Precision::Precise
    }
    fn kind(&self) -> &'static str {
        "Tech::SquishCancel"
    }
    fn allows_spatial_snap(&self) -> bool {
        false
    }
    fn opt_in_only(&self) -> bool {
        true
    }
    fn key(&self) -> String {
        "Tech::SquishCancel".to_string()
    }
    fn obj_weight(&self, _b: &St) -> f64 {
        10.0
    }
    fn base_criteria(&self, s: &St) -> bool {
        Self::applies(s)
    }
    fn ga_budget(&self) -> Option<GaBudget> {
        Some(GaBudget { population: 16, generations: 5, horizon: 75 })
    }
    fn eta(&self, s: &St, start: &St, mem: &mut Mem) -> Eta {
        if !s.alive() || s.zone() != start.zone() || s.action == ACT_DISAPPEARED {
            return Eta::Lost;
        }
        // No damage budget: the old one-wedge BitFS allowance let a lava
        // squish (burning floor, boost) look like a clean cancel before the
        // hurt counter landed. Burning contact itself is a loss in BitFS,
        // EXCEPT an airborne steep-squish release (`ACT_IDLE`, `prev == ACT_SQUISHED`,
        // `pos[1] > floor_y + 10.0`) whose `ACT_IDLE` lacks `ACT_FLAG_AIR` before
        // snapping onto Pyramid 1's top face (DIAG 1 t3 -> t4).
        if start.health.saturating_sub(s.health) > 0 {
            return Eta::Lost;
        }
        let midair_above_lava = s.pos[1] > s.floor_y + 10.0
            && (s.action == ACT_SQUISHED || s.prev_action == ACT_SQUISHED)
            && s.action != obrrt_core::ACT_LAVA_BOOST;
        let released_midair = s.prev_action == ACT_SQUISHED && midair_above_lava;
        if start.level == 19 && lipsquish::on_lava(s) && !midair_above_lava {
            return Eta::Lost;
        }
        // Exited squish with pancake penalty (`squishTimer > 0`, e.g. 30 frames).
        if s.action != ACT_SQUISHED && s.squish_timer > 0 {
            return Eta::Lost;
        }
        // Already crushed into post-damage recovery with no steep-surface escape.
        if s.action == ACT_SQUISHED && s.action_state >= 2 && !under_steep_surface(s) {
            return Eta::Lost;
        }

        if start.action == ACT_SQUISHED || s.action == ACT_SQUISHED || s.prev_action == ACT_SQUISHED {
            mem.flags |= MEM_SEEN_SQUISH;
        }

        let advanced = s.frame > start.frame
            || s.action != start.action
            || (s.prev_action == ACT_SQUISHED && start.prev_action != ACT_SQUISHED);

        // Success: transitioned ACT_SQUISHED -> non-ACT_SQUISHED with squish_timer == 0
        // and damage within budget (covers steep-surface instant un-squish, 1-frame space-release
        // cancel into ACT_IDLE / ACT_WALKING / ACT_JUMP, and same-frame laggy -> ACT_IDLE).
        if advanced
            && (mem.flags & MEM_SEEN_SQUISH != 0)
            && s.action != ACT_SQUISHED
            && s.squish_timer == 0
            && s.controllable()
            && s.floor_type != SURFACE_BURNING
        {
            return Eta::Done;
        }

        // Phase 2: Inside ACT_SQUISHED (1.5..10.0 frames).
        if s.action == ACT_SQUISHED {
            let gap = s.ceil_gap().clamp(0.0, 160.0);
            if under_steep_surface(s) {
                let rem = (160.0 - gap) as f64 / 80.0;
                return Eta::Frames((1.5 + rem).clamp(1.5, 4.0));
            }
            let need = (160.0 - gap) as f64;
            return Eta::Frames((1.5 + need / 20.0).clamp(1.5, 10.0));
        }

        // Steep-squish midair release frame (t3 over lava): 1 frame away from
        // snapping safely onto solid top-face geometry (t4 -> Eta::Done).
        if released_midair && (mem.flags & MEM_SEEN_SQUISH != 0) && s.floor_type == SURFACE_BURNING {
            return Eta::Frames(1.5);
        }

        // BitFS Track-lip mode when physically on Track 85 takes priority over
        // Pyramid 1 stomp-squish; otherwise Pyramid 1 stomp-squish owns Bully 27.
        let lip = lip_mode(s);
        if let Some((ctx, t)) = lip
            && ctx.on_track(s)
        {
            return Eta::Frames(lip_eta(s, &ctx, &t));
        }

        // v22->v25: BitFS Pyramid 1 raised-rim stomp-squish mode.
        if let Some(ctx) = stomp_squish_mode(s) {
            return Eta::Frames(stomp_squish_eta(s, &ctx));
        }
        if let Some(target) = extraction_aim(s) {
            return Eta::Frames(30. + f64::from(s.hdist(target) / 24.));
        }

        // BitFS Track-lip mode (Pyramid 2 underside over the Track lip).
        if let Some((ctx, t)) = lip {
            return Eta::Frames(lip_eta(s, &ctx, &t));
        }

        // Phase 1: Inside dynamic pinch zone (0..180u clearance -> 11.0..22.0 frames).
        let gap = s.ceil_gap().max(0.0);
        let has_dynamic_surf = s.floor_obj.is_some() || s.ceil_obj.is_some();
        if has_dynamic_surf && gap <= PINCH_ACTIVATION_GAP {
            // Aim for the safe squish window (~50..145u) without bottoming out (< 15u).
            let excess = (gap - 145.0).max(0.0) as f64;
            let crush_pen = if gap < 15.0 { (15.0 - gap) as f64 * 0.5 } else { 0.0 };
            return Eta::Frames((11.0 + excess / 5.0 + crush_pen).clamp(11.0, 22.0));
        }

        // Phase 0a: Under a closing dynamic ceiling/floor (180..600u -> 22.5..55.0 frames).
        if has_dynamic_surf && gap <= 600.0 {
            let gap_term = ((gap - PINCH_ACTIVATION_GAP).max(0.0) / 18.0) as f64;
            let sq_bias = nearest_squisher(s, PROACTIVE_SQUISHER_DIST)
                .map(|(pos, _)| (s.hdist(pos) / 250.0).min(3.0) as f64)
                .unwrap_or(0.0);
            return Eta::Frames((22.5 + gap_term + sq_bias).clamp(22.5, 55.0));
        }

        // Phase 0b: Proactive approach toward a nearby dynamic squisher (26.0..74.0 frames).
        if let Some((sq_pos, _)) = nearest_squisher(s, APPROACH_TRACK_DIST) {
            let aim_yaw = super::freesetup::yaw_to(s.pos, sq_pos);
            let handoff = super::freesetup::handoff_frames(s, sq_pos, aim_yaw, 20.0);
            let dy = (s.pos[1] - sq_pos[1]).abs() as f64 / 60.0;
            return Eta::Frames((26.0 + handoff + dy).clamp(26.0, 74.0));
        }

        Eta::Frames(75.0)
    }
    fn success_value(&self) -> f64 {
        8.0
    }
    fn steer_target(&self, s: &St) -> Option<[f32; 3]> {
        if s.action != ACT_SQUISHED {
            let lip = lip_mode(s);
            if let Some((ctx, t)) = lip
                && ctx.on_track(s)
            {
                let [x, z] = ctx.carry_aim(&t);
                return Some([x, s.pos[1], z]);
            }
            if let Some(ctx) = stomp_squish_mode(s) {
                if let Some(contact) = ctx.north_contact(s) {
                    return Some(contact);
                }
                if let Some(pocket) = ctx.pullthrough_pocket {
                    return Some(pocket);
                }
                let normal = ctx.rim.axes(ctx.pyramid_normal);
                let pivot = ctx.rim.axes(ctx.rim.pivot);
                let pos = ctx.rim.axes(s.pos);
                let bully_pos = ctx.rim.axes(ctx.bully_pos);
                let nx = normal[0];
                let raised_sx = if nx < 0.0 { 1.0f32 } else { -1.0f32 };
                let mario_dx = pos[0] - pivot[0];
                let mario_dz = pos[2] - pivot[2];
                let bully_dx = bully_pos[0] - pivot[0];
                let bully_dz = bully_pos[2] - pivot[2];
                if is_freefall_stomp_action(s.action) {
                    if ctx.bully_action == bullyfst::BULLY_ACT_KNOCKBACK {
                        return Some(ctx.rim.axes([pos[0] - raised_sx * 120.0, s.pos[1], bully_pos[2]]));
                    }
                    let target_bdx = if raised_sx * bully_dx > 130.0 {
                        bully_dx
                    } else {
                        off_rim_bully_dx(nx)
                    };
                    let stomp_x = pivot[0] + target_bdx - raised_sx * 55.0;
                    return Some(ctx.rim.axes([stomp_x, bully_pos[1].max(-2943.0), bully_pos[2]]));
                }
                if s.forward_vel >= 29.0
                    || matches!(s.action, ACT_DIVE | ACT_DIVE_SLIDE)
                    || raised_sx * mario_dx >= 40.0
                {
                    let rim_z = if (bully_dx - mario_dx) * raised_sx > 0.0
                        && (bully_dz - mario_dz).abs() < 200.0
                        && (bully_pos[0] - pos[0]).hypot(bully_pos[2] - pos[2]) <= 230.0
                    {
                        if bully_dz >= 0.0 { -130.0 } else { 130.0 }
                    } else {
                        (mario_dz * 0.5).clamp(-140.0, 140.0)
                    };
                    return Some(ctx.rim.axes([
                        raised_rim_at(pivot[0], normal),
                        s.pos[1].max(-2940.0),
                        pivot[2] + rim_z,
                    ]));
                }
                let load_side = -raised_sx;
                return Some(ctx.rim.axes([
                    pivot[0] + load_side * 180.0,
                    pivot[1] + 300.0,
                    pivot[2] + if bully_dz >= 0.0 { 70.0 } else { -70.0 },
                ]));
            }
            if let Some(target) = extraction_aim(s) {
                return Some(target);
            }
            if let Some((ctx, t)) = lip {
                let [x, z] = ctx.carry_aim(&t);
                return Some([x, s.pos[1], z]);
            }
        }
        if s.action == ACT_SQUISHED || s.ceil_gap() <= PINCH_ACTIVATION_GAP {
            if let Some((nx, nz)) = steep_escape_xz(s) {
                return Some([s.pos[0] + nx * 300.0, s.pos[1], s.pos[2] + nz * 300.0]);
            }
            let yaw = s.yaw as f32 * TAU / 65536.0;
            return Some([s.pos[0] + yaw.sin() * 200.0, s.pos[1], s.pos[2] + yaw.cos() * 200.0]);
        }
        nearest_squisher(s, 900.0).map(|(pos, _)| pos)
    }
    fn steer_button(&self, s: &St) -> u16 {
        if s.action == ACT_SQUISHED && stomp_squish_mode(s).is_some_and(|ctx| ctx.north_contact(s).is_some()) {
            return 0;
        }
        if s.action == ACT_SQUISHED && s.ceil_gap() > 135.0 {
            // A_BUTTON is read even while squishTimer != 0 and fires on the exact
            // 1-frame space-release cancel loop into act_idle.
            return A_BUTTON;
        }
        if s.action == ACT_IDLE
            && s.prev_action == ACT_SQUISHED
            && s.squish_timer == 0
            && s.forward_vel.abs() <= 64.0
        {
            return A_BUTTON;
        }
        0
    }
    fn pad_overlay_with_buttons(&self, buttons: obrrt_core::ButtonConstraints) -> Option<PadOverlay> {
        let base = self.pad_overlay()?;
        if buttons.forbid & A_BUTTON == 0 {
            return Some(base);
        }
        Some(PadOverlay::keyed(move |traj, played, genome| {
            let (mut pad, key) = base.pad_keyed(traj, played, genome);
            if let Some(s) = traj.last()
                && SquishCancel.steer_button(s) == A_BUTTON
            {
                // Keep a directional escape even when squishTimer blocks B/Z.
                if pad.stick_x.unsigned_abs().max(pad.stick_y.unsigned_abs()) < 8 {
                    let yaw = steep_escape_xz(s).map_or(s.yaw, |(x, z)| world_yaw(x, z));
                    (pad.stick_x, pad.stick_y) = stick_along(s, yaw);
                }
                pad.button &= !buttons.forbid;
                if pad.button & (B_BUTTON | Z_TRIG) == 0 {
                    // Release B between taps so a multi-frame squeeze can
                    // still yield a fresh press on the first actionable frame.
                    let held_b = played.last().is_some_and(|p| p.button & B_BUTTON != 0);
                    pad.button |= if !held_b && buttons.forbid & B_BUTTON == 0 { B_BUTTON } else { Z_TRIG };
                }
            }
            (buttons.apply(pad), key)
        }))
    }
    fn pad_overlay(&self) -> Option<PadOverlay> {
        Some(PadOverlay::keyed(|traj, _played, genome| {
            let Some(s) = traj.last() else {
                return (genome, false);
            };
            if s.action == ACT_SQUISHED {
                if stomp_squish_mode(s).is_some_and(|ctx| ctx.north_contact(s).is_some()) {
                    let (x, y) = stick_along(s, WEST_FACE);
                    return (GamePad::new(0, x, y), true);
                }
                // On the imminent space-release cancel frame, mark key so the GA can
                // choose immediate jump (A), walk (stick), or neutral IDLE cleanly.
                if s.ceil_gap() > 135.0 {
                    return (genome, true);
                }
                // Under a steep floor/ceiling, bias stick along the escape normal while
                // allowing genome yaw perturbation & A/B/Z timing on key frames.
                if let Some((nx, nz)) = steep_escape_xz(s) {
                    let base = world_yaw(nx, nz);
                    let delta = ((genome.stick_x as i32) * 32) as i16;
                    let (sx, sy) = stick_along(s, base.wrapping_add(delta));
                    let btn = genome.button & (A_BUTTON | B_BUTTON | Z_TRIG);
                    return (GamePad::new(btn, sx, sy), true);
                }
                return (genome, true);
            }
            // First post-cancel IDLE frame: if already launched at unclamped steep-release
            // speed (> 64 u/f, e.g. 192 u/f BitFS 4.132x), hold neutral so B_BUTTON does
            // not clamp forwardVel down to 44 u/f via act_dive; otherwise mark key for A/B/Z.
            if s.action == ACT_IDLE && s.prev_action == ACT_SQUISHED && s.squish_timer == 0 {
                if s.forward_vel.abs() > 64.0 {
                    return (GamePad::default(), true);
                }
                return (genome, true);
            }
            // Pull-Through 3x / OOB-hold t2 (`ACT_FREEFALL_LAND` at 4.132 * V > 64 u/f):
            // hold neutral so Q-step re-collides cleanly with Bully 27 without ACT_DIVE clamping.
            if s.action == bullyfst::ACT_FREEFALL_LAND && s.forward_vel.abs() > 64.0 {
                return (GamePad::default(), true);
            }
            // BitFS Track-lip mode when on Track 85, else Pyramid 1 stomp-squish,
            // else Pyramid 2 Track-lip crossing.
            let lip = lip_mode(s);
            if let Some((ctx, t)) = lip
                && ctx.on_track(s)
            {
                return lip_pad(s, &ctx, &t, genome);
            }
            if let Some(ctx) = stomp_squish_mode(s) {
                let bully_fv = traj_bully_speed(traj, ctx.bully_slot);
                return stomp_squish_pad_with_fv(s, &ctx, genome, bully_fv);
            }
            if let Some(target) = extraction_aim(s) {
                let (x, y) = super::bitfs_pyramid::stick_toward(s, target);
                return (GamePad::new(0, x, y), true);
            }
            if let Some((ctx, t)) = lip {
                return lip_pad(s, &ctx, &t, genome);
            }
            // Approaching / inside the low-ceiling pinch or closing dynamic ceiling: mark key.
            let near_pinch = s.ceil_gap() <= PINCH_ACTIVATION_GAP
                || (s.ceil_obj.is_some() && s.ceil_gap() <= 260.0);
            (genome, near_pinch)
        }))
    }
    fn exists_in(&self, s: &St) -> bool {
        s.alive()
    }
    fn kinship(&self) -> u32 {
        8
    }
}

pub fn generate_level(b: &St, out: &mut Vec<Arc<dyn Objective>>) {
    if SquishCancel::applies(b) {
        out.push(Arc::new(SquishCancel));
    }
}

/// Clamp per-frame walk steering turns while moving fast so SM64 does not
/// enter `ACT_TURNING_AROUND` and destroy forward velocity before an uphill dive.
fn zero_skid_yaw(s: &St, aim_yaw: i16) -> i16 {
    if s.action == ACT_WALKING && s.forward_vel > 12.0 {
        let d = aim_yaw.wrapping_sub(s.yaw);
        if d > MAX_WALK_TURN {
            return s.yaw.wrapping_add(MAX_WALK_TURN);
        }
        if d < -MAX_WALK_TURN {
            return s.yaw.wrapping_sub(MAX_WALK_TURN);
        }
    }
    aim_yaw
}

/// Raised-rim 3-phase inward freefall stomp-squish pad controller (v28): zero A, zero Z_TRIG.
/// - **Phase 1 (loaded-side contour orbit)**: builds `fv -> 31 u/f` & steep `|nx| >= 0.52`
///   without triggering `ACT_TURNING_AROUND` (`zero_skid_yaw`).
/// - **Phase 2 (`ACT_DIVE` -> `ACT_DIVE_SLIDE` -> `ACT_FREEFALL`)**: uses uphill `ACT_DIVE`
///   (`B_BUTTON`) strictly when `d_bully > 130.0` (dodging Bully's Z corridor) to transit onto
///   the raised rim -> slide off edge -> `ACT_FREEFALL (0x0100088C)`, holding `btn = 0` throughout.
/// - **Phase 3 (`ACT_FREEFALL` / rollouts)**: zero buttons; steers over the off-rim stomp window
///   `b_dx - [30..80]` (`off_rim_bully_dx`) and pulls inward (`inward_yaw`) once Bully enters
///   `BULLY_ACT_KNOCKBACK` (`invincTimer = 0` -> `ACT_SQUISHED` -> `4.132x` `192 u/f` release).
/// Pyramid 1 stomp-squish & Pyramid-Top Pull-Through `3×` pad controller.
pub fn stomp_squish_pad(s: &St, ctx: &StompSquishCtx, genome: GamePad) -> (GamePad, bool) {
    stomp_squish_pad_with_fv(s, ctx, genome, None)
}

/// Variant of [`stomp_squish_pad`] using observed `bully_fv` (`>= 55.0 u/f` for Pull-Through `3×`).
pub fn stomp_squish_pad_with_fv(
    s: &St,
    ctx: &StompSquishCtx,
    genome: GamePad,
    bully_fv: Option<f32>,
) -> (GamePad, bool) {
    let normal = ctx.rim.axes(ctx.pyramid_normal);
    let pivot = ctx.rim.axes(ctx.rim.pivot);
    let pos = ctx.rim.axes(s.pos);
    let bully_pos = ctx.rim.axes(ctx.bully_pos);
    let nx = normal[0];
    let ny = normal[1].max(0.1);
    let raised_sx = if nx < 0.0 { 1.0f32 } else { -1.0f32 };
    let load_side = -raised_sx;
    let inward_yaw = ctx.rim.yaw(nx.signum(), 0.);

    let mario_dx = pos[0] - pivot[0];
    let mario_dz = pos[2] - pivot[2];
    let bully_dx = bully_pos[0] - pivot[0];
    let bully_dz = bully_pos[2] - pivot[2];
    let d_bully = (bully_pos[0] - pos[0]).hypot(bully_pos[2] - pos[2]);
    let edge_dx = (307.0 * ny - 307.0 * nx.abs()).max(90.0);
    let yaw_nudge = (genome.stick_x as i32 * 16) as i16;

    // Preserve t2 ACT_FREEFALL_LAND pull-through / OOB-hold momentum untouched.
    if s.action == bullyfst::ACT_FREEFALL_LAND && s.forward_vel.abs() > 64.0 {
        return (GamePad::default(), true);
    }

    if let Some(contact) = ctx.north_contact(s) {
        let yaw = if s.hdist(contact) < 45. || ctx.bully_action == bullyfst::BULLY_ACT_KNOCKBACK {
            WEST_FACE
        } else {
            world_yaw(contact[0] - s.pos[0], contact[2] - s.pos[2])
        };
        let (x, y) = stick_along(s, zero_skid_yaw(s, yaw.wrapping_add(yaw_nudge)));
        return (GamePad::new(0, x, y), true);
    }

    // Pull-Through 3x mode (v30): zero A, zero B into Bully; align into raised steep
    // underside pocket m_dx ∈ [137..168] outward of inward-moving Bully (V >= 55 u/f).
    if let Some(pocket) = ctx.pullthrough_pocket.map(|p| ctx.rim.axes(p))
        && bully_fv.is_none_or(|v| v.abs() >= PULLTHROUGH_MIN_BULLY_FV)
    {
        if is_pullthrough_3x_ready(s, ctx, bully_fv) {
            if is_freefall_stomp_action(s.action) {
                return (GamePad::default(), true);
            }
            let d_p = (pocket[0] - pos[0]).hypot(pocket[2] - pos[2]);
            let aim = if d_p > 8.0 {
                ctx.rim.yaw(pocket[0] - pos[0], pocket[2] - pos[2])
            } else {
                inward_yaw
            }
            .wrapping_add(yaw_nudge);
            let (sx, sy) = stick_along(s, zero_skid_yaw(s, aim));
            return (GamePad::new(0, sx, sy), true);
        }
        let aim = ctx.rim.yaw(pocket[0] - pos[0], pocket[2] - pos[2]).wrapping_add(yaw_nudge);
        let (sx, sy) = stick_along(s, zero_skid_yaw(s, aim));
        return (GamePad::new(0, sx, sy), true);
    }

    // Phase 3: ACT_FREEFALL / rollouts -> zero buttons, align over off-rim Bully & steer inward.
    if is_freefall_stomp_action(s.action) {
        if ctx.bully_action == bullyfst::BULLY_ACT_KNOCKBACK {
            let (sx, sy) = stick_along(s, inward_yaw.wrapping_add(yaw_nudge));
            return (GamePad::new(0, sx, sy), true);
        }
        let target_bdx = if raised_sx * bully_dx > 130.0 {
            bully_dx
        } else {
            off_rim_bully_dx(nx)
        };
        let stomp_x = pivot[0] + target_bdx - raised_sx * 55.0;
        let stomp_z = bully_pos[2];
        let d_stomp = (stomp_x - pos[0]).hypot(stomp_z - pos[2]);
        if d_stomp < 12.0 && genome.stick_x == 0 && genome.stick_y == 0 {
            // Avoid ACT_FREEFALL's 10*sin(dYaw) sideways drift when already centered.
            return (GamePad::default(), true);
        }
        let aim = ctx.rim.yaw(stomp_x - pos[0], stomp_z - pos[2]).wrapping_add(yaw_nudge);
        let (sx, sy) = stick_along(s, aim);
        return (GamePad::new(0, sx, sy), true);
    }

    // Phase 2b: ACT_DIVE / ACT_DIVE_SLIDE -> zero B, slide across raised rim into ACT_FREEFALL.
    if matches!(s.action, ACT_DIVE | ACT_DIVE_SLIDE) {
        let rim_x = pivot[0] + raised_sx * (edge_dx + 20.0);
        let rim_z = pivot[2] + (mario_dz * 0.5).clamp(-140.0, 140.0);
        let pocket_aim = if d_bully < 85.0
            && ctx.bully_action == bullyfst::BULLY_ACT_KNOCKBACK
            && let Some(p) = ctx.underside_pocket.map(|p| ctx.rim.axes(p))
        {
            ctx.rim.yaw(p[0] - pos[0], p[2] - pos[2])
        } else {
            ctx.rim.yaw(rim_x - pos[0], rim_z - pos[2])
        }
        .wrapping_add(yaw_nudge);
        let (sx, sy) = stick_along(s, pocket_aim);
        return (GamePad::new(0, sx, sy), true);
    }

    // Phase 2c: Stopped or walking slow on the raised rim -> turn inward & step off into ACT_FREEFALL.
    if matches!(s.action, ACT_IDLE | ACT_STOMACH_SLIDE_STOP | ACT_WALKING)
        && raised_sx * mario_dx >= 40.0
        && s.forward_vel < 29.0
    {
        let rim_x = pivot[0] + raised_sx * (edge_dx - 15.0);
        let aim = if (pos[0] - rim_x).abs() < 35.0 {
            inward_yaw
        } else {
            let rim_z = pivot[2] + (mario_dz * 0.5).clamp(-140.0, 140.0);
            ctx.rim.yaw(rim_x - pos[0], rim_z - pos[2])
        }
        .wrapping_add(yaw_nudge);
        let steer_yaw = zero_skid_yaw(s, aim);
        let (sx, sy) = stick_along(s, steer_yaw);
        return (GamePad::new(0, sx, sy), true);
    }

    // Phase 2a: WALKING at fv >= 29 and steep tilt -> uphill ACT_DIVE onto raised rim (never directly into Bully!).
    if s.action == ACT_WALKING
        && s.forward_vel >= 29.0
        && nx.abs() >= bullyfst::UPHILL_DIVE_MIN_TILT_NX
    {
        let rim_x = pivot[0] + raised_sx * edge_dx;
        let aim_z_rel = if d_bully <= 230.0
            && (bully_dx - mario_dx) * raised_sx > 0.0
            && (bully_dz - mario_dz).abs() < 200.0
        {
            if bully_dz >= 0.0 { -130.0 } else { 130.0 }
        } else {
            (if d_bully > 230.0 { bully_dz } else { mario_dz * 0.5 }).clamp(-140.0, 140.0)
        };
        let aim_target = ctx.rim.yaw(
            rim_x - pos[0],
            pivot[2] + aim_z_rel - pos[2],
        )
        .wrapping_add(yaw_nudge);
        let yaw_err = aim_target.wrapping_sub(s.yaw).unsigned_abs();
        let steer_yaw = zero_skid_yaw(s, aim_target);
        let (sx, sy) = stick_along(s, steer_yaw);
        let btn = if yaw_err < 0x1800 && d_bully > 130.0 && d_bully < 600.0 {
            let a = (steer_yaw as f32) * TAU / 65536.0;
            let vel = [44.0 * a.sin(), 20.0, 44.0 * a.cos()];
            let qs_ok = quarter_step::quarters(s.pos, vel)
                .into_iter()
                .skip(1)
                .all(quarter_step::in_collision_cells);
            if qs_ok { B_BUTTON } else { 0 }
        } else {
            0
        };
        return (GamePad::new(btn, sx, sy), d_bully < 600.0 || raised_sx * mario_dx > -300.0);
    }

    // Phase 1: loaded-side contour tangent orbit (`cx = load_side * 180`, `r = 125`, zero buttons).
    let cx_rel = load_side * 180.0;
    let cz_rel = (if bully_dz >= 0.0 { 70.0 } else { -70.0 })
        + (genome.stick_y as f32 / 127.0) * 35.0;
    let (rx, rz) = (mario_dx - cx_rel, mario_dz - cz_rel);
    let r = rx.hypot(rz).max(1.0);
    let (tx_a, tz_a) = (-rz / r, rx / r);
    let (tx_b, tz_b) = (rz / r, -rx / r);
    let ya = ctx.rim.yaw(tx_a, tz_a);
    let yb = ctx.rim.yaw(tx_b, tz_b);
    let pick_a = ya.wrapping_sub(s.yaw).unsigned_abs() <= yb.wrapping_sub(s.yaw).unsigned_abs();
    let rad_corr = (125.0 - r) * 0.025;
    let ax = (if pick_a { tx_a } else { tx_b }) + rad_corr * (rx / r);
    let az = (if pick_a { tz_a } else { tz_b }) + rad_corr * (rz / r);
    let aim_contour = ctx.rim.yaw(ax, az).wrapping_add(yaw_nudge);
    let steer_yaw = zero_skid_yaw(s, aim_contour);
    let (sx, sy) = stick_along(s, steer_yaw);
    (
        GamePad::new(0, sx, sy),
        d_bully < 520.0 || s.forward_vel >= 16.0 || ctx.underside_pocket.is_some(),
    )
}

/// Lip-mode Track-carry controller (zero A; uses a zero-A `Z` -> `Z|B` slide
/// kick mid-pyramid; live JP crossing: 25 rider ticks, boarding f3515):
/// 1. On the Track: if already in a clean Track-carry pixel (`Carry::Clean` or
///    next-tick `clean_cancel`), hold neutral so Track's `(+8, +6, 0)` carries
///    Mario under the overhanging corner into `gap > 78` `ACT_SQUISHED`.
///    Otherwise nudge carefully toward the live `StagingBox` centre without
///    stepping north off the Track lip into the lava.
/// 2. On Pyramid 2 while still parked and the Track is early: keep parking
///    on the `+X`-heavy load point (`PyramidOscillate::load_aim`).
/// 3. `CROSS_FRAMES` ticks before the first above-lava Track tick (f3515):
///    leave the load point, **committed** (no re-parking once moving), run
///    the level contour to `fv ~ 22`, turn toward the west corner on a
///    heading the slide kick can still fly on (`KICK_MAX_RISE`), launch the
///    zero-A slide kick (`Z` -> `Z|B`) mid-pyramid and slide off the `+Z`
///    edge onto the Track as it surfaces.
///
/// Live JP (`engine/tests/bitfs_0xa_squish.rs`): boards f3515 with
/// `N = (0.239, 0.788, 0.445)`, `carry_shortfall` 0.05, about 70 units east
/// of the staging box. `lipsquish::cross_budget` shows why this cannot be
/// closed by steering alone: a clean boarding needs a mean 29+ u/f.
///
/// The genome rotates the crossing heading by up to ~22 degrees and nudges the
/// departure timing / load point.
pub fn lip_pad(s: &St, ctx: &LipCtx, t: &LipTarget, genome: GamePad) -> (GamePad, bool) {
    let [lx, lz] = ctx.carry_aim(t);
    let d = (lx - s.pos[0]).hypot(lz - s.pos[2]);
    if ctx.on_track(s) && s.action & ACT_FLAG_AIR == 0 {
        if ctx.carry(s).is_some_and(|cf| cf.outcome.clean())
            || ctx.next_tick(s).is_some_and(|f| f.clean_cancel())
            || (d < 10.0 && s.pos[2] <= -304.0)
        {
            return (GamePad::default(), true);
        }
        // Track-safe approach to the staging box (clamp inside the Track
        // footprint so Mario never steps/slides north or west off the Track
        // edge into the lava). If sliding fast near the west edge, brake pure
        // east toward the Track centre so Mario never slides off into lava.
        let min_x = ctx
            .track
            .map_or(lx, |(_, c)| c[0] + lipsquish::TRACK_LOCAL_MIN + 40.0);
        let max_x = ctx
            .track
            .map_or(lx, |(_, c)| c[0] + lipsquish::TRACK_LOCAL_MAX - 40.0);
        let safe_aim = [lx.clamp(min_x, max_x), s.pos[1], lz.max(-306.4)];
        let sliding_on_track = matches!(s.action, ACT_SLIDE_KICK_SLIDE | ACT_DIVE_SLIDE);
        let (sx, sy) = if sliding_on_track && t.pass != lipsquish::TrackPass::Return && s.pos[0] < min_x + 120.0 {
            stick_along(s, world_yaw(1.0, 0.0))
        } else if sliding_on_track && t.pass == lipsquish::TrackPass::Return && s.pos[0] > max_x - 120.0 {
            // Mirror: arriving eastbound on the return pass, brake west.
            stick_along(s, world_yaw(-1.0, 0.0))
        } else {
            super::bitfs_pyramid::stick_toward(s, safe_aim)
        };
        return (GamePad::new(0, sx, sy), true);
    }
    let mut aim = [lx, s.pos[1], lz];
    if ctx.on_pyramid
        && let Some(o) = s.objects().iter().find(|o| o.slot == ctx.pyramid_slot)
    {
        // Departure is decided once, while still parked on the load point
        // (within 40 units, slower than 10 u/f): the crossing from the
        // `+X` load takes about `CROSS_FRAMES` rider ticks, and boarding
        // must land on the first above-lava Track tick. Once Mario has
        // left the load point the crossing is committed; re-parking there
        // (the old per-frame re-check) braked on the slope into the lava.
        let park = super::bitfs_pyramid::load_aim_for(t, o, genome);
        let parked = (park[0] - s.pos[0]).hypot(park[2] - s.pos[2]) < 40.0 && s.forward_vel < 10.0;
        if parked {
            // Genome stick_y shifts departure by +/-4 frames.
            let timing_nudge = (genome.stick_y as f32 / 32.0).clamp(-4.0, 4.0);
            let travel = CROSS_FRAMES + timing_nudge;
            // Only an early Track is worth waiting for; if the Track has
            // already moved east past the west corner, do not step off
            // into empty lava.
            let returning = t.pass == lipsquish::TrackPass::Return;
            let until = ctx.frames_until_return_x(t.track_window().0 + RETURN_BOARD_LEAD);
            let early = if returning {
                until.is_some_and(|f| f as f32 > travel)
            } else {
                ctx.track.is_some_and(|(_, c)| {
                    c[0] + lipsquish::TRACK_STEP_NEAR_PYRAMID2[0] * travel < t.track_window().0
                })
            };
            let track_passed = if returning {
                until.is_none()
            } else {
                ctx.track.is_some_and(|(_, c)| {
                    c[0] + lipsquish::TRACK_STEP_NEAR_PYRAMID2[0] * travel + lipsquish::TRACK_LOCAL_MIN > lx - 20.0
                })
            };
            if early || track_passed || ctx.track.is_none() {
                let (x, y) = super::bitfs_pyramid::stick_toward(s, park);
                return (GamePad::new(0, x, y), false);
            }
        }
        // Aim slightly north of the Track lip while crossing Pyramid 2 so Mario
        // crosses the middle cleanly and compensates for +Z slide gravity near
        // the west corner without slipping off the +Z edge early.
        if t.side * (s.pos[0] - (lx + t.side * 40.0)) > 0.0 {
            let lead_z = if matches!(s.action, ACT_SLIDE_KICK_SLIDE) { 80.0 } else { 32.0 };
            aim = [lx, s.pos[1], lz - lead_z];
        }
    }
    let (dx, dz) = (aim[0] - s.pos[0], aim[2] - s.pos[2]);
    let mut aim_yaw = world_yaw(dx, dz).wrapping_add((genome.stick_x as i32 * 32) as i16);
    let sliding = matches!(s.action, ACT_SLIDE_KICK | ACT_SLIDE_KICK_SLIDE | ACT_CROUCH_SLIDE);
    // The slide kick only flies (7 ticks at 32 u/f) when the top face rises
    // less than its 12 u/f launch along the heading; on a steeper heading it
    // lands on its first quarter step and the ground slide (x0.92..0.94 per
    // tick, 3.7 u/f^2 downhill) curls into the lava mid-pyramid. Before the
    // launch, rotate the walking heading toward the `+z` contour until the
    // rise along it is at most `KICK_MAX_RISE` per unit.
    if ctx.on_pyramid && !sliding && !matches!(s.action, ACT_DIVE | ACT_DIVE_SLIDE) {
        let mut k = 0;
        while k < 32 && heading_rise(ctx.normal, aim_yaw) > KICK_MAX_RISE {
            aim_yaw = aim_yaw.wrapping_add((t.side * 256.0) as i16);
            k += 1;
        }
    }
    let aim_yaw_err = aim_yaw.wrapping_sub(s.yaw).unsigned_abs();
    // On a 30-degree tilted pyramid, walking straight uphill from rest stalls
    // at fv ~ 8..12, whereas running along the exact level contour
    // (-side * nz, |nx|) keeps y constant above lava while building fv >= 22
    // (or >= 29 for a zero-A uphill ACT_DIVE when runway permits), then firing
    // Z -> Z|B slide kick across the western half to the Track-carry box.
    let seg_d = dx.hypot(dz).max(1.0);
    let uphill = -(dx * ctx.normal[0] + dz * ctx.normal[2]) / seg_d;
    let building_speed = ctx.on_pyramid
        && !sliding
        && !matches!(s.action, ACT_DIVE | ACT_DIVE_SLIDE)
        && s.forward_vel < 22.0
        && d > 360.0
        && uphill > 0.22
        && s.pos[1] > lipsquish::LAVA_Y + 6.0
        && s.pos[2] < -465.0;
    let yaw = if building_speed {
        world_yaw(-t.side * ctx.normal[2], ctx.normal[0].abs())
    } else {
        aim_yaw
    };
    let yaw_err = yaw.wrapping_sub(s.yaw).unsigned_abs();
    // On the tilted pyramid, turning sharply while not in ACT_IDLE walks
    // downhill into lava; only ACT_IDLE snaps faceAngle to the stick.
    if ctx.on_pyramid && !sliding && !matches!(s.action, ACT_DIVE | ACT_DIVE_SLIDE)
        && yaw_err > 0x3000 && s.action != ACT_IDLE
    {
        return (GamePad::default(), d < 200.0);
    }
    let (sx, sy) = stick_along(s, yaw);
    // Fast zero-A traverse across Pyramid 2:
    // - If fv >= 29.0 and aligned: zero-A uphill ACT_DIVE (B_BUTTON -> 44+ u/f!).
    // - Otherwise from mid-pyramid: Z -> Z|B slide kick (32+ u/f), launched
    //   early enough to settle into ACT_SLIDE_KICK_SLIDE before the west corner
    //   so Mario snaps down onto the Track instead of sailing past its west edge.
    let near_mid = t.side * (s.pos[0] - (PYRAMID2_PIVOT[0] + t.side * 135.0)) <= 0.0;
    let btn = if ctx.on_pyramid
        && s.action == ACT_WALKING
        && s.forward_vel >= 29.0
        && aim_yaw_err < 0x1800
        && d > 160.0
    {
        B_BUTTON
    } else if ctx.on_pyramid && s.action == ACT_CROUCH_SLIDE && d > 110.0 {
        Z_TRIG | B_BUTTON
    } else if ctx.on_pyramid
        && s.action == ACT_WALKING
        && near_mid
        && aim_yaw_err < 0x1000
        && s.forward_vel >= 11.0
        && d > 150.0
    {
        Z_TRIG
    } else if d > 150.0 && !sliding && !matches!(s.action, ACT_DIVE | ACT_DIVE_SLIDE) {
        genome.button & (B_BUTTON | Z_TRIG)
    } else {
        0
    };
    (GamePad::new(btn, sx, sy), d < 260.0 || sliding || matches!(s.action, ACT_DIVE | ACT_DIVE_SLIDE))
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::extra::tech::testkit::{ACT_WALKING, obj, st, with};
    use obrrt_core::fold;

    #[test]
    fn bitfs_squishers_escape_and_damage_budget() {
        for bhv in ["bhvBitfsTiltingInvertedPyramid", "bhvPlatformOnTrack"] {
            let mut s = st(19, 1, [0.; 3], ACT_WALKING);
            s.forward_vel = 32.;
            assert!(SquishCancel::applies(&with(s, vec![obj(bhv, 84, [0., 0., 500.], 0, 0)])));
        }
        let mut start = st(19, 1, [0.; 3], ACT_SQUISHED);
        start.ceil_y = 165.;
        start.floor_y = 0.;
        for (forbid, expected) in [(A_BUTTON, B_BUTTON), (A_BUTTON | B_BUTTON, Z_TRIG),
                                   (A_BUTTON | B_BUTTON | Z_TRIG, 0)] {
            let ov = SquishCancel.pad_overlay_with_buttons(obrrt_core::ButtonConstraints::new(forbid, 0).unwrap()).unwrap();
            let (pad, key) = ov.pad_keyed(std::slice::from_ref(&start), &[], GamePad::new(A_BUTTON, 0, 0));
            assert!(key);
            assert_eq!(pad.button, expected);
            assert_ne!((pad.stick_x, pad.stick_y), (0, 0));
            if expected == B_BUTTON {
                let next = ov.pad(std::slice::from_ref(&start), &[pad], GamePad::default());
                assert_eq!(next.button, Z_TRIG);
            }
        }
        // No BitFS damage allowance any more (a lava squish is never clean).
        for (level, damage, expected) in [(19, 0, Eta::Done), (19, 0x100, Eta::Lost), (14, 1, Eta::Lost)] {
            start.level = level;
            let mut exit = start.clone();
            exit.frame += 1;
            exit.prev_action = ACT_SQUISHED;
            exit.action = ACT_IDLE;
            exit.health -= damage;
            assert_eq!(SquishCancel.eta(&exit, &start, &mut Mem::default()), expected);
        }
    }

    fn bitfs_lip_state(normal: [f32; 3], pos: [f32; 3], on_track: bool) -> St {
        let mut pyr = obj("bhvBitfsTiltingInvertedPyramid", 84, PYRAMID2_PIVOT, 0, 0);
        pyr.pyramid_normal = normal;
        pyr.pyramid_mario_on_platform = i32::from(!on_track);
        let track = obj("bhvPlatformOnTrack", 85, [-1951.6484375, -3263.736328125, 0.0], 2, 0);
        let mut s = st(19, 1, pos, ACT_IDLE);
        s.floor_obj = Some(if on_track { 85 } else { 84 });
        s.floor_y = pos[1];
        with(s, vec![pyr, track])
    }

    /// The lip mode fires while standing still (old (b3) needed fv >= 16),
    /// aims at the raised corner over the Track lip instead of the pyramid
    /// pivot, turns lava into a loss and scores the exact next-tick squish.
    #[test]
    fn bitfs_track_lip_mode() {
        // Idle on Pyramid 2 with a +x/+z diagonal load: eligible, target =
        // west-corner Track-carry staging box (not the pyramid pivot).
        let loaded = bitfs_lip_state([0.38, 0.84, 0.34], [-1780., -3040., -580.], false);
        assert!(SquishCancel::applies(&loaded));
        let tgt = SquishCancel.steer_target(&loaded).unwrap();
        assert!((tgt[0] - (PYRAMID2_PIVOT[0] - 246.)).abs() < 20. && (tgt[2] + 306.5).abs() < 2., "{tgt:?}");
        // The old target was the pyramid object position.
        assert!(dist(tgt, PYRAMID2_PIVOT) > 400.);
        // Crossing transient (nx decaying as nz grows) stays eligible!
        let crossing = bitfs_lip_state([0.24, 0.78, 0.38], [-2100., -2990., -350.], false);
        assert!(lip_mode(&crossing).is_some());
        // nz-only tilt (v9 lip landings): not handed off yet.
        let nz_only = bitfs_lip_state([0.06, 0.85, 0.447], [-1700., -3040., -480.], false);
        assert!(lip_mode(&nz_only).is_none());
        // The lip ETA counts the diagonal sum, travel and Track phase.
        let mut m = Mem::default();
        let e_loaded = SquishCancel.eta(&loaded, &loaded, &mut m).frames();
        assert!((12.5..=74.0).contains(&e_loaded), "{e_loaded}");

        // Standing in the f3516 Track-carry staging box (-2186.5, -306.5):
        // Carry::Clean fires and ETA collapses to 1.5 with neutral hold.
        let mut carry_board = bitfs_lip_state([0.32, 0.80, 0.42], [-2186.5, -3064., -306.5], true);
        Arc::make_mut(carry_board.objects.as_mut().unwrap())[1].pos = lipsquish::track_center_at(3516);
        // Outbound: `oHome` trails the Track to the west.
        Arc::make_mut(carry_board.objects.as_mut().unwrap())[1].home = lipsquish::track_center_at(3506);
        let (c_ctx, c_t) = lip_mode(&carry_board).expect("carry staging on Track");
        assert!(c_ctx.carry(&carry_board).unwrap().outcome.clean());
        assert_eq!(SquishCancel.eta(&carry_board, &carry_board, &mut Mem::default()), Eta::Frames(1.5));
        let (c_pad, c_key) = lip_pad(&carry_board, &c_ctx, &c_t, GamePad::new(B_BUTTON, 40, 40));
        assert!(c_key && c_pad == GamePad::default());

        // Standing on the Track lip one tick before the JP diagnostic squish:
        // the forecast is the exact clean cancel, ETA collapses to 1.5.
        let pre = bitfs_lip_state([-0.50, 0.70, 0.42], [-1846., -3058., -306.], true);
        let (ctx, t) = lip_mode(&pre).expect("lip mode on the Track");
        assert_eq!(t.side, -1.0);
        assert!(ctx.next_tick(&pre).unwrap().clean_cancel());
        assert_eq!(SquishCancel.eta(&pre, &pre, &mut Mem::default()), Eta::Frames(1.5));
        let (pad, key) = lip_pad(&pre, &ctx, &t, GamePad::new(B_BUTTON, 0, 0));
        assert!(key && pad.button == 0);

        // Touching the burning sheet is a loss, never a clean cancel.
        let mut lava = loaded.clone();
        lava.floor_obj = None;
        lava.floor_type = SURFACE_BURNING;
        lava.pos[1] = -3071.;
        lava.floor_y = -3071.;
        assert_eq!(SquishCancel.eta(&lava, &loaded, &mut Mem::default()), Eta::Lost);
        // A squish released onto the burning floor is not Done either.
        let mut sq = loaded.clone();
        sq.action = ACT_SQUISHED;
        let mut out = sq.clone();
        out.frame += 1;
        out.action = ACT_IDLE;
        out.prev_action = ACT_SQUISHED;
        out.floor_type = SURFACE_BURNING;
        out.pos[1] = out.floor_y + 30.;
        assert_ne!(SquishCancel.eta(&out, &sq, &mut Mem::default()), Eta::Done);
    }

    /// Return pass (`lipsquish::TrackPass::Return`): with the Track coming
    /// back (`oHome` trailing to the east) the lip target flips to a `-x`
    /// load and the staging point to the east corner; standing in the census
    /// board of the f3796 pose is a clean `-8` carry scored at 1.5 frames.
    #[test]
    fn bitfs_return_pass_lip_mode() {
        let tick = lipsquish::track_lap(300).into_iter().find(|t| t.frame == 3796).unwrap();
        assert!(tick.returning());
        let mut s = bitfs_lip_state([-0.30, 0.74, 0.40], [-1711.5, tick.top(), -305.5], true);
        {
            let track = &mut Arc::make_mut(s.objects.as_mut().unwrap())[1];
            track.pos = tick.center;
            track.home = [tick.center[0] + 80.0, tick.center[1] + 60.0, 0.0];
        }
        let (ctx, t) = lip_mode(&s).expect("return-pass lip mode on the Track");
        assert_eq!((ctx.track_dir, t.side, t.pass), (-1.0, -1.0, lipsquish::TrackPass::Return));
        assert_eq!(ctx.track_step(), [-8.0, -6.0, 0.0]);
        assert!(ctx.carry(&s).unwrap().outcome.clean(), "{:?}", ctx.carry(&s));
        assert_eq!(SquishCancel.eta(&s, &s, &mut Mem::default()), Eta::Frames(1.5));
        let (pad, key) = lip_pad(&s, &ctx, &t, GamePad::new(B_BUTTON, 40, 40));
        assert!(key && pad == GamePad::default());
        // The aim is east of the pivot, on the lip.
        let [ax, az] = ctx.carry_aim(&t);
        assert!(ax > PYRAMID2_PIVOT[0] + 150.0 && (az + 306.5).abs() < 2.0, "{ax} {az}");
        // Riding Pyramid 2 with the mirrored load while the Track is still
        // heading east past the outbound window: already staged for the return.
        let mut early = bitfs_lip_state([-0.40, 0.84, 0.30], [-2110., -3040., -600.], false);
        {
            let track = &mut Arc::make_mut(early.objects.as_mut().unwrap())[1];
            track.pos = [-1400.0, -3072.0, 0.0];
            track.home = [-1500.0, -3072.0, 0.0];
        }
        let (ctx, t) = lip_mode(&early).expect("mirrored load is eligible");
        assert_eq!((ctx.track_dir, t.pass), (1.0, lipsquish::TrackPass::Return));
        // 20 flat legs out to x = -608 and back: about 220 ticks away.
        let until = ctx.frames_until_return_x(-1946.0).unwrap();
        assert!((200..=240).contains(&until), "{until}");
        // The same `-x` load on the outbound pass keeps the legacy target.
        let out = bitfs_lip_state([-0.40, 0.84, 0.30], [-2110., -3040., -600.], false);
        assert_eq!(lip_mode(&out).map(|(_, t)| t.pass), Some(lipsquish::TrackPass::Outbound));
    }

    // -----------------------------------------------------------------------
    // v22: stomp-squish eligibility gate
    // -----------------------------------------------------------------------

    fn bitfs_stomp_state(nx: f32, nz: f32, bully_action: i32, mario_pos: [f32; 3]) -> St {
        let mut pyr = obj("bhvBitfsTiltingInvertedPyramid", 84, [-1945.0, -3225.0, -715.0], 0, 0);
        pyr.pyramid_normal = [nx, 0.85, nz];
        let bully = obj("bhvSmallBully", 27, [-1830.0, -3071.0, -600.0], bully_action, 0);
        let mut s = st(19, 1, mario_pos, ACT_WALKING);
        s.forward_vel = 32.0;
        with(s, vec![pyr, bully])
    }

    /// v22: stomp-squish mode fires when Pyramid 1 tilt |nx| >= 0.263 and
    /// Bully 27 is alive near the pyramid. Rejects flat tilts (the v21 472/0 fix).
    #[test]
    fn both_pyramids_support_four_raised_rims_and_reject_bad_geometry() {
        for (slot, pivot) in [(84, PYRAMID1_PIVOT), (83, SLOT83_PIVOT)] {
            for (axis, sign) in [(0, 1.), (0, -1.), (2, 1.), (2, -1.)] {
                let mut pyr = obj("bhvBitfsTiltingInvertedPyramid", slot, pivot, 0, 0);
                pyr.pyramid_normal = [0., 0.925, 0.];
                pyr.pyramid_normal[axis] = -0.38 * sign;
                let mut b = obj("bhvSmallBully", 27, pivot, 1, 0);
                b.pos[axis] += sign * 220.;
                b.pos[1] = -2943.;
                let mut s = st(19, 1, pivot, ACT_FREEFALL);
                s.pos[1] = -2920.;
                s.forward_vel = 32.;
                s.floor_obj = Some(slot);
                let mut s = with(s, vec![pyr, b]);
                let ctx = stomp_squish_mode(&s).unwrap();
                assert_eq!(ctx.pyramid_slot, slot);
                assert!(SquishCancel::applies(&s));
                let target = SquishCancel.steer_target(&s).unwrap();
                assert_eq!(target[axis] - pivot[axis], 165. * sign);
                assert_eq!(target[2 - axis], pivot[2 - axis]);
                let (pad, keyed) = stomp_squish_pad(&s, &ctx, GamePad::default());
                assert!(keyed && pad.button == 0);
                assert!(SquishCancel.eta(&s, &s, &mut Mem::default()).frames().is_finite());
                let mut far = s.clone();
                far.pos[0] += 1000.;
                assert!(!SquishCancel::applies(&far));
                for n in [[0., 1., 0.], [0.4, 0., 0.], [f32::NAN, 0.9, -0.4]] {
                    Arc::make_mut(s.objects.as_mut().unwrap())[0].pyramid_normal = n;
                    assert!(!SquishCancel::applies(&s));
                }
            }
        }
    }

    #[test]
    fn both_pyramids_offer_all_corners_early_only_with_nearby_b27() {
        for (slot, pivot) in [(84, PYRAMID1_PIVOT), (83, SLOT83_PIVOT)] {
            for (x, z) in [(1., 1.), (-1., 1.), (1., -1.), (-1., -1.)] {
                let mut p = obj("bhvBitfsTiltingInvertedPyramid", slot, pivot, 0, 0);
                p.pyramid_normal = [-x * 0.21, 0.96, -z * 0.20];
                let b = obj("bhvSmallBully", 27, [pivot[0]+220.*x, -2943., pivot[2]+190.*z], 1, 0);
                let mut s = st(19, 1, [b.pos[0]-500.*x, -2920., b.pos[2]], ACT_WALKING);
                s.floor_obj = Some(slot);
                let mut s = with(s, vec![p, b]);
                let ctx = stomp_squish_mode(&s).unwrap();
                assert_eq!(ctx.pyramid_slot, slot);
                assert!(SquishCancel::applies(&s));
                assert_eq!(stomp_squish_pad(&s, &ctx, GamePad::default()).0.button & A_BUTTON, 0);
                s.pos[0] -= x;
                assert!(!SquishCancel::applies(&s));
                s.pos[0] += x;
                Arc::make_mut(s.objects.as_mut().unwrap()).pop();
                assert!(!SquishCancel::applies(&s));
            }
        }
    }

    #[test]
    fn orbit_setup_loads_a_dry_rim_without_attempting_an_under_lava_stomp() {
        assert!(SquishCancel.needs_objects());
        for (slot, pivot) in [(84, PYRAMID1_PIVOT), (83, SLOT83_PIVOT)] {
            let mut p = obj("bhvBitfsTiltingInvertedPyramid", slot, pivot, 0, 0);
            p.pyramid_normal = [-0.11, 0.94, 0.31];
            let b = obj("bhvSmallBully", 27, [pivot[0]+45., -3161., pivot[2]+378.],
                bullyfst::BULLY_ACT_KNOCKBACK, 0);
            let mut s = st(19, 1, [pivot[0] - 60.9, -2940.3, pivot[2] + 102.9], ACT_WALKING);
            s.floor_obj = Some(slot);
            let mut s = with(s, vec![p, b]);
            assert!(stomp_squish_mode(&s).is_none());
            assert!(SquishCancel::applies(&s));
            let aim = extraction_aim(&s).unwrap();
            assert!(aim[1] > lipsquish::LAVA_Y);
            assert_eq!(SquishCancel.steer_target(&s), Some(aim));
            Arc::make_mut(s.objects.as_mut().unwrap())[0].pyramid_normal = [0., 1., 0.];
            assert!(!SquishCancel::applies(&s));
        }
    }

    #[test]
    fn north_track_contact_pushes_east_and_preserves_negative_release() {
        let mut s = bitfs_stomp_state(-0.38, 0.3, 1, [-1830., -2940., -895.]);
        let objects = Arc::make_mut(s.objects.as_mut().unwrap());
        objects[1].pos = [-1775., -2943., -900.];
        objects.push(obj("bhvPlatformOnTrack", 85, [-1920., -3071., 0.], 1, 0));
        s.cam_yaw = 8192;
        s.action = ACT_FREEFALL;
        let ctx = stomp_squish_mode(&s).unwrap();
        assert!(ctx.rim.along_z);
        let p = SquishCancel.steer_target(&s).unwrap();
        let push = world_yaw(ctx.bully_pos[0]-p[0], ctx.bully_pos[2]-p[2]);
        assert!(push.wrapping_sub(EAST_PUSH).unsigned_abs() < 2);
        s.yaw = EAST_PUSH;
        let east = stomp_squish_eta(&s, &ctx);
        s.yaw = WEST_FACE;
        assert!(stomp_squish_eta(&s, &ctx) < east);
        assert!(west_facing(i16::MIN) && west_facing(54613u16 as i16));
        assert!(!west_facing(EAST_PUSH) && !west_facing(54614u16 as i16));
        let ov = SquishCancel.pad_overlay_with_buttons(obrrt_core::ButtonConstraints::new(A_BUTTON, 0).unwrap()).unwrap();
        let genome = GamePad::new(A_BUTTON | B_BUTTON, 0, 0);
        for action in [ACT_FREEFALL, ACT_SQUISHED] {
            s.action = action;
            s.ceil_y = s.floor_y + 145.;
            let pad = ov.pad(std::slice::from_ref(&s), &[], genome);
            assert_eq!(pad.button, 0);
            let yaw = crate::inverse::intended_yaw_for_stick(pad.stick_x, pad.stick_y, s.cam_yaw).unwrap().0;
            assert!(west_facing(yaw));
        }
        s.prev_action = ACT_SQUISHED;
        s.forward_vel = -176.;
        for action in [ACT_IDLE, bullyfst::ACT_FREEFALL_LAND] {
            s.action = action;
            assert_eq!(ov.pad(std::slice::from_ref(&s), &[], genome), GamePad::default());
        }
    }

    #[test]
    fn stomp_squish_eligibility_gate() {
        // Steep tilt + live bully: eligible.
        let steep = bitfs_stomp_state(-0.34, -0.42, 1, [-1800.0, -2950.0, -650.0]);
        assert!(stomp_squish_mode(&steep).is_some(), "steep tilt + live bully should be eligible");
        assert!(SquishCancel::applies(&steep), "SquishCancel should apply for stomp-squish");

        // Flat tilt (|nx| = 0.10 < 0.263): NOT eligible.
        let flat = bitfs_stomp_state(0.10, -0.05, 1, [-1800.0, -2950.0, -650.0]);
        assert!(stomp_squish_mode(&flat).is_none(), "|nx|=0.10 too flat for stomp-squish");

        // Dead bully (action = 100): NOT eligible.
        let dead = bitfs_stomp_state(-0.34, -0.42, 100, [-1800.0, -2950.0, -650.0]);
        assert!(stomp_squish_mode(&dead).is_none(), "dead bully should block stomp-squish");

        // Bully too far from pyramid: NOT eligible.
        let mut far_bully = bitfs_stomp_state(-0.34, -0.42, 1, [-1800.0, -2950.0, -650.0]);
        Arc::make_mut(far_bully.objects.as_mut().unwrap())[1].pos = [0.0, -2900.0, 0.0];
        assert!(stomp_squish_mode(&far_bully).is_none(), "bully 2000u away should block stomp-squish");

        // Lowered-rim bully (nx * bully_dx >= 0): MUST be rejected (prevents lava dunk!).
        let lowered = bitfs_stomp_state(0.38, -0.10, 1, [-1900.0, -2950.0, -700.0]);
        assert!(stomp_squish_mode(&lowered).is_none(), "lowered East bully with nx=+0.38 must be rejected");

        // Mirror raised West bully (nx=+0.38, bully_dx=-115): eligible!
        let mut raised_west = bitfs_stomp_state(0.38, -0.10, 1, [-2050.0, -2950.0, -700.0]);
        Arc::make_mut(raised_west.objects.as_mut().unwrap())[1].pos = [-2060.0, -2950.0, -715.0];
        let ctx_w = stomp_squish_mode(&raised_west).expect("raised West bully with nx=+0.38 must be eligible");
        assert!(ctx_w.underside_pocket.is_some(), "expected steep West underside squish pocket");
    }

    #[test]
    fn stomp_squish_rejects_oob_bully_and_uses_two_step_contour_dive_no_zb() {
        let mut oob = bitfs_stomp_state(-0.34, -0.42, 2, [-1850.0, -2950.0, -650.0]);
        Arc::make_mut(oob.objects.as_mut().unwrap())[1].pos[1] = -3161.0;
        assert!(stomp_squish_mode(&oob).is_none(), "OOB bully at y=-3161 cannot be stomped");

        // Step 1 (fv = 15 < 29): smooth loaded-side contour speed-build (NO Z_TRIG!).
        let mut slow = bitfs_stomp_state(-0.38, -0.10, 1, [-2100.0, -2990.0, -700.0]);
        slow.forward_vel = 15.0;
        let ctx = stomp_squish_mode(&slow).expect("raised-rim East bully eligible");
        assert!(ctx.underside_pocket.is_some(), "expected steep East underside pocket at nx=-0.38");
        let (pad_walk, key_walk) = stomp_squish_pad(&slow, &ctx, GamePad::default());
        assert!(key_walk);
        assert_eq!(pad_walk.button & (A_BUTTON | Z_TRIG | B_BUTTON), 0, "Step 1 builds contour speed cleanly with 0 buttons");

        // Step 2 (fv = 32 >= 29, aligned with Bully on raised East rim): launches ACT_DIVE via B_BUTTON (zero A/Z).
        slow.forward_vel = 32.0;
        slow.yaw = world_yaw(ctx.bully_pos[0] - slow.pos[0], ctx.bully_pos[2] - slow.pos[2]);
        let (pad_dive, key_dive) = stomp_squish_pad(&slow, &ctx, GamePad::default());
        assert!(key_dive);
        assert_eq!(pad_dive.button, B_BUTTON, "Step 2 launches uphill ACT_DIVE with B_BUTTON only");
    }

    #[test]
    fn stomp_squish_eta_keeps_diag1_steep_release_alive() {
        // Reproduces DIAG 1 t2 -> t3 -> t4: ACT_SQUISHED -> ACT_IDLE over lava (105u above) -> ACT_FREEFALL_LAND!
        let mut t2 = bitfs_stomp_state(-0.35, 0.0, 2, [-1800.0, -2966.0, -715.0]);
        t2.frame = 3;
        t2.action = ACT_SQUISHED;
        t2.prev_action = ACT_FREEFALL;
        t2.squish_timer = 0xFF;
        t2.floor_y = -3071.0;
        t2.ceil_y = -2922.7;
        t2.ceil_normal = [0.90, -0.432, 0.0];
        t2.floor_type = SURFACE_BURNING;

        let mut t3 = t2.clone();
        t3.frame = 4;
        t3.action = ACT_IDLE; // 0x0c400201 (lacks ACT_FLAG_AIR!)
        t3.prev_action = ACT_SQUISHED;
        t3.squish_timer = 0;
        t3.forward_vel = 192.0;
        t3.pos = [-1890.4, -2966.0, -715.0];

        let mut t4 = t3.clone();
        t4.frame = 5;
        t4.action = bullyfst::ACT_FREEFALL_LAND;
        t4.prev_action = ACT_IDLE;
        t4.floor_type = 0;
        t4.pos = [-1938.1, -2898.1, -715.0];
        t4.floor_y = -2898.1;
        t4.ceil_y = 20000.0;

        let (met, etas) = fold(&SquishCancel, &[t2, t3, t4]);
        assert_eq!(met, Some(2), "DIAG 1 t3 must not abort as Lost; t4 should reach Done: {etas:?}");
        assert_ne!(etas[1], Eta::Lost, "t3 airborne steep release must stay alive");
        assert_eq!(etas[2], Eta::Done);
    }

    #[test]
    fn v28_off_rim_bully_dx_and_freefall_stomp_guards() {
        // Live JP WASM steep-ceiling off-rim windows: 259 - 395*(|nx| - 0.38).
        assert!((off_rim_bully_dx(-0.35) - 270.85).abs() < 0.2);
        assert!((off_rim_bully_dx(-0.38) - 259.0).abs() < 0.2);
        assert!((off_rim_bully_dx(-0.48) - 219.5).abs() < 0.2);
        assert!((off_rim_bully_dx(-0.55) - 191.85).abs() < 0.2);
        assert!((off_rim_bully_dx(0.38) + 259.0).abs() < 0.2);

        // Phase 2: NEVER press B directly into Bully 27 when d_bully <= 130 (INT_FAST_ATTACK_OR_SHELL)!
        let mut close = bitfs_stomp_state(-0.38, 0.0, 1, [-1805.0, -2900.0, -715.0]);
        Arc::make_mut(close.objects.as_mut().unwrap())[1].pos = [-1705.0, -2943.0, -715.0]; // d_bully = 100 <= 130
        close.forward_vel = 32.0;
        close.yaw = 16384;
        let ctx_c = stomp_squish_mode(&close).unwrap();
        let (pad_close, _) = stomp_squish_pad(&close, &ctx_c, GamePad::default());
        assert_eq!(pad_close.button, 0, "must forbid direct B dive into Bully within 130u");

        // Phase 3: ACT_FREEFALL over raised rim keeps mode active and emits 0 buttons.
        let mut ff = bitfs_stomp_state(-0.38, 0.0, 1, [-1745.0, -2935.0, -715.0]);
        ff.action = ACT_FREEFALL;
        ff.vel[1] = -12.0;
        ff.yaw = -16384;
        Arc::make_mut(ff.objects.as_mut().unwrap())[1].pos = [-1686.0, -2943.0, -715.0]; // b_dx = +259
        let ctx_ff = stomp_squish_mode(&ff).expect("ACT_FREEFALL over raised East rim must keep mode active");
        let (pad_ff, key_ff) = stomp_squish_pad(&ff, &ctx_ff, GamePad::new(A_BUTTON | B_BUTTON | Z_TRIG, 0, 0));
        assert!(key_ff);
        assert_eq!(pad_ff.button, 0, "Phase 3 ACT_FREEFALL must hold 0 buttons");
        let eta_ff = SquishCancel.eta(&ff, &ff, &mut Mem::default()).frames();
        assert!((3.5..=14.0).contains(&eta_ff), "Phase 3 ACT_FREEFALL ETA should dominate Phase 1/2: {eta_ff}");

        // Full fold: ACT_FREEFALL -> midair ACT_SQUISHED over lava -> ACT_IDLE (4.132x) -> ACT_FREEFALL_LAND!
        let mut t0 = ff.clone();
        t0.frame = 100;
        t0.floor_y = -3071.0;
        t0.floor_type = SURFACE_BURNING;
        let mut t1 = t0.clone();
        t1.frame = 101;
        let mut t2 = t1.clone();
        t2.frame = 102;
        t2.action = ACT_SQUISHED;
        t2.prev_action = ACT_FREEFALL;
        t2.squish_timer = 0xFF;
        t2.pos = [-1801.0, -2966.0, -715.0];
        t2.ceil_y = -2922.7;
        t2.ceil_normal = [0.90, -0.432, 0.0];
        let mut t3 = t2.clone();
        t3.frame = 103;
        t3.action = ACT_IDLE;
        t3.prev_action = ACT_SQUISHED;
        t3.squish_timer = 0;
        t3.forward_vel = 192.0;
        t3.pos = [-1890.4, -2966.0, -715.0];
        let mut t4 = t3.clone();
        t4.frame = 104;
        t4.action = bullyfst::ACT_FREEFALL_LAND;
        t4.prev_action = ACT_IDLE;
        t4.floor_type = 0;
        t4.pos = [-1938.1, -2898.1, -715.0];
        t4.floor_y = -2898.1;
        t4.ceil_y = 20000.0;
        let (met, etas) = fold(&SquishCancel, &[t0, t1, t2, t3, t4]);
        assert_eq!(met, Some(4), "v28 fold must stay alive through midair ACT_SQUISHED over lava: {etas:?}");
    }

    /// v30: Pyramid-Top Pull-Through 3x geometry (`b_dx in [80..160]` inward,
    /// `m_dx in [137..168]`, `V >= 55.0 u/f`, t2 ACT_FREEFALL_LAND neutral guard).
    #[test]
    fn v30_pullthrough_3x_mode_and_neutral_t2_guard() {
        let mut pyr = obj("bhvBitfsTiltingInvertedPyramid", 84, PYRAMID1_PIVOT, 0, 0);
        pyr.pyramid_normal = [-0.30, 0.954, 0.0];
        let mut b = obj("bhvSmallBully", 27, [PYRAMID1_PIVOT[0] + 100.0, -2877.0, PYRAMID1_PIVOT[2]], bullyfst::BULLY_ACT_KNOCKBACK, 0);
        b.yaw = -16384; // moving inward (-X)

        // Single-frame setup with Bully inward on raised top face (b_dx=+100) and Mario under steep East pocket (m_dx=+160).
        let mut s = st(19, 1, [PYRAMID1_PIVOT[0] + 160.0, -2940.0, PYRAMID1_PIVOT[2]], ACT_FREEFALL);
        s.frame = 10;
        let s_with = with(s.clone(), vec![pyr.clone(), b.clone()]);
        let ctx = stomp_squish_mode(&s_with).expect("pullthrough mode must activate");
        let pocket = ctx.pullthrough_pocket.expect("pullthrough pocket must be computed");
        assert!((pocket[0] - (PYRAMID1_PIVOT[0] + 160.0)).abs() < 1e-2);
        assert!(is_pullthrough_3x_ready(&s_with, &ctx, Some(65.47)));
        assert!(!is_pullthrough_3x_ready(&s_with, &ctx, Some(46.47)), "V < 55.0 must not pass Pull-Through threshold");
        assert_eq!(SquishCancel.steer_target(&s_with), Some(pocket));

        // Trajectory speed estimation via traj_bully_speed: 65.47 >= 55 passes, 46.47 < 55 suppressed.
        let mut b_prev = b.clone();
        b_prev.pos[0] += 65.47;
        let mut s_prev = s.clone();
        s_prev.frame = 9;
        let traj_fast = vec![with(s_prev.clone(), vec![pyr.clone(), b_prev.clone()]), s_with.clone()];
        assert!((traj_bully_speed(&traj_fast, 27).unwrap() - 65.47).abs() < 0.01);

        let ov = SquishCancel.pad_overlay_with_buttons(obrrt_core::ButtonConstraints::new(A_BUTTON, 0).unwrap()).unwrap();
        let (pad_fast, key_fast) = ov.pad_keyed(&traj_fast, &[], GamePad::new(B_BUTTON | A_BUTTON, 40, 40));
        assert!(key_fast && pad_fast.button == 0, "Pull-Through must forbid A and B");

        // t2 ACT_FREEFALL_LAND at > 64 u/f MUST hold strict neutral so 2.984x re-collision hits cleanly.
        let mut t2 = s_with.clone();
        t2.action = bullyfst::ACT_FREEFALL_LAND;
        t2.prev_action = ACT_IDLE;
        t2.forward_vel = 269.2;
        let (pad_t2, key_t2) = ov.pad_keyed(&[t2], &[], GamePad::new(B_BUTTON | Z_TRIG, 127, 127));
        assert!(key_t2 && pad_t2 == GamePad::default(), "t2 ACT_FREEFALL_LAND > 64 u/f must hold strict neutral");
    }

    /// v22: the near_pyramid1_without_stomp guard prevents 472/0 spam.
    /// When near Pyramid 1 with flat tilt and no bully, the generic (b3)
    /// proactive approach must NOT fire.
    #[test]
    fn pyramid1_flat_tilt_blocks_proactive_approach() {
        // Flat Pyramid 1 (|nx| = 0.08), no bully: (b3) must NOT fire.
        let pyr = obj("bhvBitfsTiltingInvertedPyramid", 84, [-1945.0, -3225.0, -715.0], 0, 0);
        let mut s = st(19, 1, [-1900.0, -2950.0, -650.0], ACT_WALKING);
        s.forward_vel = 32.0;
        let flat_no_bully = with(s, vec![pyr]);
        assert!(!SquishCancel::applies(&flat_no_bully),
            "flat Pyramid 1 with no bully must NOT trigger SquishCancel");

        // Steep Pyramid 1 + live bully: SHOULD fire (via stomp-squish b5).
        let steep = bitfs_stomp_state(-0.34, -0.42, 1, [-1800.0, -2950.0, -650.0]);
        assert!(SquishCancel::applies(&steep));
    }

    /// v22: stomp-squish ETA is finite and in a reasonable range.
    #[test]
    fn stomp_squish_eta_range() {
        let s = bitfs_stomp_state(-0.34, -0.42, 1, [-1800.0, -2950.0, -650.0]);
        let ctx = stomp_squish_mode(&s).expect("should be eligible");
        let eta = stomp_squish_eta(&s, &ctx);
        assert!((15.0..=90.0).contains(&eta), "stomp-squish ETA = {eta}");
    }

    #[test]
    fn applies_in_squished_and_low_ceiling_pinch_not_open_field() {
        // Normal walking in open field: must NOT apply.
        let open = st(14, 1, [0.0, 0.0, 0.0], ACT_WALKING);
        assert!(!SquishCancel::applies(&open));

        // Branch (a): already in ACT_SQUISHED (action_state == 0).
        // Note: ACT_SQUISHED is in ACT_GROUP_CUTSCENE so controllable() is false!
        let mut sq = st(14, 1, [761.0, -4496.0, -856.0], ACT_SQUISHED);
        sq.squish_timer = 0xFF;
        sq.floor_y = -4510.0;
        sq.ceil_y = -4424.2;
        sq.ceil_normal = [0.64, -0.46, -0.62];
        assert!(!sq.controllable());
        assert!(SquishCancel::applies(&sq));

        // Already pancaked into action_state == 2 on flat surface: must NOT apply.
        let mut flat_pancake = st(14, 1, [0.0, 0.0, 0.0], ACT_SQUISHED);
        flat_pancake.action_state = 2;
        flat_pancake.floor_normal = [0.0, 1.0, 0.0];
        flat_pancake.ceil_normal = [0.0, -1.0, 0.0];
        assert!(!SquishCancel::applies(&flat_pancake));

        // Branch (b1): low-ceiling dynamic pinch (like TTC f=121104, gap=162.6).
        let mut pinch = st(14, 1, [761.0, -4525.0, -856.0], ACT_DIVE_SLIDE);
        pinch.floor_y = -4525.0;
        pinch.ceil_y = -4362.4;
        pinch.floor_obj = Some(10);
        pinch.ceil_obj = Some(11);
        assert!(SquishCancel::applies(&pinch));

        // Branch (b2): laggy action near a crusher (e.g. WF Thwomp/Whomp).
        let mut near_thwomp = st(24, 1, [100.0, 0.0, 100.0], ACT_GROUND_POUND_LAND);
        near_thwomp = with(near_thwomp, vec![obj("bhvThwomp", 5, [120.0, 150.0, 100.0], 0, 0)]);
        assert!(SquishCancel::applies(&near_thwomp));

        // Already suffering squish_timer penalty outside ACT_SQUISHED: must NOT apply.
        let mut pen = pinch.clone();
        pen.squish_timer = 30;
        assert!(!SquishCancel::applies(&pen));
    }

    #[test]
    fn eta_met_on_instant_cancel_and_lost_on_squish_timer_penalty() {
        let mut start = st(14, 1, [761.0, -4496.0, -856.0], ACT_SQUISHED);
        start.frame = 100;
        start.squish_timer = 0xFF;
        start.floor_y = -4510.0;
        start.ceil_y = -4424.0;

        let o = SquishCancel;
        let mut mem = Mem::default();

        // Start state itself is finite (not Done, not Lost).
        let e0 = o.eta(&start, &start, &mut mem);
        assert!(matches!(e0, Eta::Frames(f) if f.is_finite() && f > 0.0));

        // Instant squish cancel: ACT_SQUISHED -> ACT_IDLE with squish_timer == 0 -> Done!
        let mut ok_idle = start.clone();
        ok_idle.frame = 101;
        ok_idle.action = ACT_IDLE;
        ok_idle.prev_action = ACT_SQUISHED;
        ok_idle.squish_timer = 0;
        ok_idle.ceil_y = 20000.0;
        assert_eq!(o.eta(&ok_idle, &start, &mut mem), Eta::Done);

        // 1-frame space-release cancel straight into ACT_WALKING (like TTC f=121105->121106): Done!
        let mut mem_walk = Mem::default();
        assert!(matches!(o.eta(&start, &start, &mut mem_walk), Eta::Frames(_)));
        let mut ok_walk = start.clone();
        ok_walk.frame = 101;
        ok_walk.action = ACT_WALKING;
        ok_walk.prev_action = ACT_IDLE;
        ok_walk.squish_timer = 0;
        ok_walk.ceil_y = 20000.0;
        assert_eq!(o.eta(&ok_walk, &start, &mut mem_walk), Eta::Done);

        // Failed squish exit: squish_timer == 30 -> Lost (NOT met)!
        let mut mem_pen = Mem::default();
        let mut bad_pen = start.clone();
        bad_pen.frame = 120;
        bad_pen.action = ACT_IDLE;
        bad_pen.prev_action = ACT_SQUISHED;
        bad_pen.squish_timer = 30;
        assert_eq!(o.eta(&bad_pen, &start, &mut mem_pen), Eta::Lost);

        // Damaged during squish -> Lost!
        let mut mem_dmg = Mem::default();
        let mut bad_dmg = ok_idle.clone();
        bad_dmg.health = start.health - 0x300;
        assert_eq!(o.eta(&bad_dmg, &start, &mut mem_dmg), Eta::Lost);
    }

    #[test]
    fn fold_tracks_pre_pinch_through_squish_to_cancel_and_same_frame_cancel() {
        // Multi-frame trajectory: DIVE_SLIDE pinch -> ACT_SQUISHED -> ACT_WALKING (squish_timer=0).
        let mut s0 = st(14, 1, [761.0, -4525.0, -856.0], ACT_DIVE_SLIDE);
        s0.frame = 121104;
        s0.floor_y = -4525.0;
        s0.ceil_y = -4362.4;
        s0.floor_obj = Some(10);
        s0.ceil_obj = Some(11);

        let mut s1 = s0.clone();
        s1.frame = 121105;
        s1.action = ACT_SQUISHED;
        s1.prev_action = ACT_DIVE_SLIDE;
        s1.squish_timer = 0xFF;
        s1.ceil_y = -4439.2;
        s1.ceil_normal = [0.64, -0.46, -0.62];

        let mut s2 = s1.clone();
        s2.frame = 121106;
        s2.action = ACT_WALKING;
        s2.prev_action = ACT_IDLE;
        s2.squish_timer = 0;
        s2.ceil_y = 3663.0;

        let (met, etas) = fold(&SquishCancel, &[s0.clone(), s1, s2]);
        assert_eq!(met, Some(2));
        // Strictly decreasing ETA from pinch -> ACT_SQUISHED -> Done.
        assert!(etas[0].frames() > etas[1].frames());
        assert_eq!(etas[2], Eta::Done);

        // Same-frame cancel (never ends a frame in ACT_SQUISHED, prev_action == ACT_SQUISHED).
        let mut sf1 = s0.clone();
        sf1.frame = 121105;
        sf1.action = ACT_IDLE;
        sf1.prev_action = ACT_SQUISHED;
        sf1.squish_timer = 0;
        sf1.ceil_y = 2000.0;
        let (met_sf, _) = fold(&SquishCancel, &[s0, sf1]);
        assert_eq!(met_sf, Some(1));
    }

    #[test]
    fn overlay_and_steer_follow_steep_surface_escape() {
        let mut sq = st(14, 1, [761.0, -4496.0, -856.0], ACT_SQUISHED);
        sq.squish_timer = 0xFF;
        sq.floor_y = -4510.0;
        sq.ceil_y = -4424.0;
        sq.ceil_normal = [0.64, -0.46, -0.62];

        let target = SquishCancel.steer_target(&sq).expect("steep escape target");
        assert!(target[0] > sq.pos[0], "escape target should move along +ceil_normal.x");
        assert!(target[2] < sq.pos[2], "escape target should move along -ceil_normal.z");

        let ov = SquishCancel.pad_overlay().expect("overlay");
        let (pad, key) = ov.pad_keyed(&[sq.clone()], &[], GamePad::new(A_BUTTON, 0, 0));
        assert!(key);
        assert_eq!(pad.button, A_BUTTON);
        assert!(pad.stick_x != 0 || pad.stick_y != 0);

        // Imminent space-release (> 135u): steer_button suggests A_BUTTON.
        sq.ceil_y = sq.floor_y + 145.0;
        assert_eq!(SquishCancel.steer_button(&sq), A_BUTTON);
    }

    #[test]
    fn proactive_phase0_approach_and_non_spam_guards() {
        // Open field fast walking (no squisher, no dynamic ceil_obj): must NOT apply.
        let mut fast_open = st(14, 1, [0.0, 0.0, 0.0], ACT_WALKING);
        fast_open.forward_vel = 32.0;
        assert!(!SquishCancel::applies(&fast_open));

        // Squisher too far away (900u > 750u): must NOT apply.
        let far_sq = with(fast_open.clone(), vec![obj("bhvTTCRotatingSolid", 5, [0.0, 0.0, 900.0], 0, 0)]);
        assert!(!SquishCancel::applies(&far_sq));

        // Idle (fv=0) far from squisher (600u) with no dynamic ceiling: must NOT apply.
        let idle_near = with(
            st(14, 1, [0.0, 0.0, 0.0], ACT_IDLE),
            vec![obj("bhvTTCRotatingSolid", 5, [0.0, 0.0, 600.0], 0, 0)],
        );
        assert!(!SquishCancel::applies(&idle_near));

        // Static ceiling (ceil_obj == None) at 350u: must NOT apply.
        let mut static_ceil = fast_open.clone();
        static_ceil.ceil_y = 350.0;
        assert!(!SquishCancel::applies(&static_ceil));

        // Phase-0 proactive (b3): fast normal movement within 750u of squisher -> applies!
        let near_sq = with(fast_open.clone(), vec![obj("bhvTTCRotatingSolid", 5, [0.0, 0.0, 650.0], 0, 0)]);
        assert!(SquishCancel::applies(&near_sq));

        // Phase-0 proactive (b3): falling near a Bully/Thwomp within 750u -> applies!
        let mut falling_near = st(24, 1, [0.0, 300.0, 0.0], ACT_FREEFALL);
        falling_near.vel[1] = -15.0;
        falling_near = with(falling_near, vec![obj("bhvThwomp", 5, [0.0, 100.0, 500.0], 0, 0)]);
        assert!(SquishCancel::applies(&falling_near));

        // Phase-0 proactive (b2): under dynamic ceil_obj with 0 <= gap <= 450u -> applies!
        let mut under_dyn = st(14, 1, [0.0, 0.0, 0.0], ACT_WALKING);
        under_dyn.floor_y = 0.0;
        under_dyn.ceil_y = 380.0;
        under_dyn.ceil_obj = Some(11);
        assert!(SquishCancel::applies(&under_dyn));

        // Dense keep & widened horizon.
        assert_eq!(SquishCancel.dense_keep(), DenseKeep::Every { n: 2, air: true });
        assert!(SquishCancel.ga_budget().unwrap().horizon >= 75);
    }

    #[test]
    fn phase0_to_phase1_to_phase2_to_done_eta_is_strictly_decreasing() {
        let sq = obj("bhvTTCRotatingSolid", 5, [0.0, 0.0, 600.0], 0, 0);
        // Step 0: Phase-0b approaching squisher at 600u.
        let mut s0 = with(st(14, 1, [0.0, 0.0, 0.0], ACT_WALKING), vec![sq.clone()]);
        s0.frame = 10;
        s0.forward_vel = 32.0;

        // Step 1: Phase-0b closer to squisher (200u).
        let mut s1 = s0.clone();
        s1.frame = 20;
        s1.pos = [0.0, 0.0, 400.0];

        // Step 2: Phase-0a under closing dynamic ceiling (gap = 320u).
        let mut s2 = s1.clone();
        s2.frame = 28;
        s2.pos = [0.0, 0.0, 560.0];
        s2.ceil_obj = Some(5);
        s2.ceil_y = 320.0;

        // Step 3: Phase-1 inside pinch zone (gap = 160u).
        let mut s3 = s2.clone();
        s3.frame = 34;
        s3.ceil_y = 160.0;

        // Step 4: Phase-2 inside ACT_SQUISHED (gap = 90u).
        let mut s4 = s3.clone();
        s4.frame = 35;
        s4.action = ACT_SQUISHED;
        s4.prev_action = ACT_WALKING;
        s4.squish_timer = 0xFF;
        s4.ceil_y = 90.0;

        // Step 5: Done! Instant cancel into ACT_IDLE with squish_timer == 0.
        let mut s5 = s4.clone();
        s5.frame = 36;
        s5.action = ACT_IDLE;
        s5.prev_action = ACT_SQUISHED;
        s5.squish_timer = 0;
        s5.ceil_y = 20000.0;

        let (met, etas) = fold(&SquishCancel, &[s0, s1, s2, s3, s4, s5]);
        assert_eq!(met, Some(5), "{etas:?}");
        for w in etas[..5].windows(2) {
            assert!(w[1].frames() < w[0].frames(), "ETA not strictly decreasing: {etas:?}");
        }
        assert_eq!(etas[5], Eta::Done);
    }
}
