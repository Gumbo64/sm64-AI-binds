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

use crate::inverse::lipsquish::{self, LipCtx, LipTarget, PYRAMID2_PIVOT, SURFACE_BURNING};

const ACT_DISAPPEARED: u32 = 0x0000_1300;
const ACT_FREEFALL: u32 = 0x0100_088C;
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

/// Hand-off tilt for the BitFS lip mode: `PyramidOscillate` builds to its
/// departure target, `SquishCancel` takes over once both components are
/// at least this large (the entry census minimum at the earliest phase).
const LIP_HANDOFF_NX: f32 = 0.27;
const LIP_HANDOFF_NZ: f32 = 0.38;

/// **BitFS Track-lip mode** (`inverse::lipsquish`): Pyramid 2 is loaded and
/// Mario is either riding it with a usable two-component tilt, or standing on
/// the Track near the lip strip. Returns the live context and lip target.
pub fn lip_mode(s: &St) -> Option<(LipCtx, LipTarget)> {
    let ctx = LipCtx::read(s)?;
    if lipsquish::on_lava(s) {
        return None;
    }
    let mut t = LipTarget::for_state(ctx.normal, PYRAMID2_PIVOT, s.pos[0]);
    let [lx, lz] = t.lip_point(PYRAMID2_PIVOT);
    let near_lip = (s.pos[0] - lx).hypot(s.pos[2] - lz) < 700.0;
    let loaded = t.side * ctx.normal[0] >= LIP_HANDOFF_NX && ctx.normal[2] >= LIP_HANDOFF_NZ;
    if (ctx.on_pyramid && loaded) || (ctx.on_track(s) && near_lip && (s.pos[2] + 306.0).abs() < 260.0) {
        t.nx_min = LIP_HANDOFF_NX;
        t.nz_min = LIP_HANDOFF_NZ;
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
    let (lo, hi) = t.track_window();
    let at = c[0] + lipsquish::TRACK_STEP_NEAR_PYRAMID2[0] * travel;
    // Waiting for a Track that has not arrived costs frames; a Track that
    // already passed the window is (nearly) unrecoverable this lap.
    if at < lo { (lo - at) / 8.0 } else if at > hi { 30.0 + (at - hi) / 8.0 } else { 0.0 }
}

/// BitFS Phase-0/1 ETA toward a clean Track-lip cancel (22.5..74 frames,
/// or 1.5..11 frames once Mario rides the Track under the raised corner).
fn lip_eta(s: &St, ctx: &LipCtx, t: &LipTarget) -> f64 {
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
    let [lx, lz] = t.lip_point(PYRAMID2_PIVOT);
    let travel = (s.pos[0] - lx).hypot(s.pos[2] - lz) / s.forward_vel.abs().max(16.0);
    // Tilt builds only while riding; afterwards it decays 0.01 per tick.
    let tilt = if t.met(ctx.normal) {
        0.0
    } else if ctx.on_pyramid {
        t.deficit_frames(ctx.normal)
    } else {
        40.0
    };
    let phase = lip_phase_frames(ctx, t, travel);
    f64::from(22.5 + travel.max(tilt) + phase).clamp(22.5, 74.0)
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
        if is_proactive_approach_action(s) && nearest_squisher(s, PROACTIVE_SQUISHER_DIST).is_some() {
            return true;
        }
        false
    }
}

impl Objective for SquishCancel {
    fn dense_keep(&self) -> DenseKeep {
        DenseKeep::Every { n: 2, air: true }
    }
    fn precision(&self) -> Precision {
        Precision::Precise
    }
    fn kind(&self) -> &'static str {
        "Tech::SquishCancel"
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
        // hurt counter landed. Burning contact itself is a loss in BitFS.
        if start.health.saturating_sub(s.health) > 0 {
            return Eta::Lost;
        }
        if start.level == 19 && lipsquish::on_lava(s) {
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

        // BitFS Track-lip mode (Pyramid 2 underside over the Track lip).
        if let Some((ctx, t)) = lip_mode(s) {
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
        if s.action != ACT_SQUISHED
            && let Some((_, t)) = lip_mode(s)
        {
            // The raised corner of the +z edge over the Track lip, not the
            // pyramid pivot (which sits under the pyramid, above the lava).
            let [x, z] = t.lip_point(PYRAMID2_PIVOT);
            return Some([x, s.pos[1], z]);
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
        if s.action == ACT_SQUISHED && s.ceil_gap() > 135.0 {
            // A_BUTTON is read even while squishTimer != 0 and fires on the exact
            // 1-frame space-release cancel loop into act_idle.
            return A_BUTTON;
        }
        if s.action == ACT_IDLE && s.prev_action == ACT_SQUISHED && s.squish_timer == 0 {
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
            // First post-cancel IDLE frame: mark key so GA immediately chains A/B/Z.
            if s.action == ACT_IDLE && s.prev_action == ACT_SQUISHED && s.squish_timer == 0 {
                return (genome, true);
            }
            // BitFS Track-lip mode: walk the +z edge to the raised corner,
            // then stand still on the lip and let the Track carry Mario under it.
            if let Some((ctx, t)) = lip_mode(s) {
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

/// Lip-mode stick (zero A, the genome's B/Z only far from the lip):
/// 1. On Pyramid 2 while the Track is still early: keep loading the corner
///    (`PyramidOscillate`'s aim), so the tilt keeps growing instead of decaying.
/// 2. Then traverse the `+z` edge to the raised `-side` top-face corner,
///    staying on the pyramid (its rider keeps `nz` loaded).
/// 3. Step off onto the Track lip at `lip_point`, and stand still there: the
///    Track's `+8` carry brings Mario under the raised corner.
///
/// The genome rotates the heading by up to ~22 degrees.
pub fn lip_pad(s: &St, ctx: &LipCtx, t: &LipTarget, genome: GamePad) -> (GamePad, bool) {
    let [lx, lz] = t.lip_point(PYRAMID2_PIVOT);
    let d = (lx - s.pos[0]).hypot(lz - s.pos[2]);
    if ctx.on_track(s) && d < 24.0 {
        return (GamePad::default(), true);
    }
    let mut aim = [lx, s.pos[1], lz];
    if ctx.on_pyramid
        && let Some(o) = s.objects().iter().find(|o| o.slot == ctx.pyramid_slot)
    {
        // Waypoints on the top face: across the middle at local z 150 (the
        // +z edge middle is below the lava sheet at this tilt), then out to
        // the raised -side corner, which stays above it.
        let top = |l: [f32; 2]| {
            let off = crate::inverse::dyngeo::pyramid_top_offset(ctx.normal, l);
            [o.pos[0] + off[0], o.pos[1] + off[1], o.pos[2] + off[2]]
        };
        let mid = top([-t.side * 200.0, 150.0]);
        let corner = top([-t.side * 285.0, 285.0]);
        let to_mid = s.hdist(mid);
        let travel = (to_mid + dist(mid, corner) + 60.0) / 24.0;
        // Only an early Track is worth waiting for; a late one gets the best
        // effort now (the next lap is ~80 s away).
        let early = ctx.track.is_some_and(|(_, c)| {
            c[0] + lipsquish::TRACK_STEP_NEAR_PYRAMID2[0] * travel < t.track_window().0
        });
        if early {
            let (x, y) = super::bitfs_pyramid::stick_toward(s, super::bitfs_pyramid::load_aim(o, genome));
            return (GamePad::new(0, x, y), false);
        }
        if t.side * (s.pos[0] - mid[0]) > 20.0 {
            aim = mid;
        } else if s.hdist(corner) > 30.0 {
            aim = corner;
        }
    }
    let (dx, dz) = (aim[0] - s.pos[0], aim[2] - s.pos[2]);
    let yaw = world_yaw(dx, dz).wrapping_add((genome.stick_x as i32 * 32) as i16);
    // A walking/decelerating Mario turns at most 0x800 per frame while still
    // accelerating along his old heading (downhill into the lava here); only
    // ACT_IDLE snaps faceAngle to the stick. Stop fully first, then turn.
    if yaw.wrapping_sub(s.yaw).unsigned_abs() > 0x3000 && s.action != ACT_IDLE && !s.action_has(ACT_FLAG_AIR) {
        return (GamePad::default(), d < 160.0);
    }
    let (sx, sy) = if ctx.on_pyramid {
        // Same slope-safe speed control as the load (the top is ~30 degrees).
        super::bitfs_pyramid::stick_toward(s, aim)
    } else {
        stick_along(s, yaw)
    };
    let btn = if d > 150.0 { genome.button & (B_BUTTON | Z_TRIG) } else { 0 };
    (GamePad::new(btn, sx, sy), d < 160.0)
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
        // Idle on Pyramid 2 with a +x/+z load: eligible, target = -x corner lip.
        let loaded = bitfs_lip_state([0.30, 0.85, 0.42], [-1700., -3040., -480.], false);
        assert!(SquishCancel::applies(&loaded));
        let tgt = SquishCancel.steer_target(&loaded).unwrap();
        assert!((tgt[0] - (PYRAMID2_PIVOT[0] - 240.)).abs() < 1. && (tgt[2] + 305.5).abs() < 1., "{tgt:?}");
        // The old target was the pyramid object position.
        assert!(dist(tgt, PYRAMID2_PIVOT) > 400.);
        // nz-only tilt (v9 lip landings): not handed off yet.
        let nz_only = bitfs_lip_state([0.06, 0.85, 0.447], [-1700., -3040., -480.], false);
        assert!(lip_mode(&nz_only).is_none());
        // The lip ETA counts the tilt deficit and the Track phase.
        let mut m = Mem::default();
        let e_loaded = SquishCancel.eta(&loaded, &loaded, &mut m).frames();
        assert!((22.5..=74.0).contains(&e_loaded), "{e_loaded}");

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
