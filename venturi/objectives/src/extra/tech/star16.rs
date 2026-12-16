//! 16-Star Skip Directives (`star16`):
//!   1. `Tech::Door30Blj`      — Basement 30-star door stair BLJ (`L6 A3`: riser (-1278,-1074,1588) -> past x=307)
//!   2. `Tech::MipsClip`       — MIPS clip through the 30-star door (`L6 A3`, 15+ stars, holding MIPS -> past x=307)
//!   3. `Tech::Door50Blj`      — Upstairs 2F->3F stair BLJ past the 50-star door (`L6 A2`: z=1558 -> z>5050, y>=2200)
//!   4. `Tech::Climb3F`        — 3F climb from 50-star door room up to the unlocked Endless-Stairs door (`(-200, 3174, 3850)`)
//!   5. `Tech::EndlessStairsBlj` — 3F Endless Stairs BLJ (`L6 A2`: (-210, 3174, 3100) -> past loop to BitS warp / L21)
//!
//! Also exposes `behind_door30(s)` and `at_bits_top(s)` so `warps.rs` (`bitfs`, `bits`) and
//! `painting.rs` (`ddd`) unlock cleanly once Mario is physically past the respective locked door!

use std::sync::Arc;

use obrrt_core::buttons::{A_BUTTON, B_BUTTON, Z_TRIG};
use obrrt_core::layout::{ACT_FLAG_AIR, ACT_PULLING_DOOR, ACT_PUSHING_DOOR, LEVEL_BITS, LEVEL_CASTLE};
use obrrt_core::{Eta, GaBudget, GamePad, Mem, Objective, PadOverlay, Precision, St, frames_for};

use super::{blj, enabled};

/// Physically behind the 30-star door in the castle basement (`L6 A3`, east of x = 307 in the DDD/BitFS hall).
pub fn behind_door30(s: &St) -> bool {
    s.level as u32 == LEVEL_CASTLE
        && s.area == 3
        && s.pos[0] > 335.0
        && (1200.0..2800.0).contains(&s.pos[2])
        && s.pos[1] > -1500.0
}

/// Physically past the 50-star door in the 3F room (`L6 A2`, z > 5020, y >= 2150).
pub fn in_3f_room(s: &St) -> bool {
    s.level as u32 == LEVEL_CASTLE && s.area == 2 && s.pos[2] > 5020.0 && s.pos[1] >= 2150.0
}

/// Physically at the top landing of the Endless Stairs right in front of the BitS warp (`L6 A2`).
pub fn at_bits_top(s: &St) -> bool {
    s.level as u32 == LEVEL_CASTLE && s.area == 2 && s.pos[1] >= 4600.0 && s.pos[2] < -2200.0
}

fn pre_point(start: [f32; 3], yaw: i32, run_up: f32) -> [f32; 3] {
    let r = yaw as f32 * std::f32::consts::TAU / 65536.0;
    [start[0] - run_up * r.sin(), start[1], start[2] - run_up * r.cos()]
}

fn hdist_pts(a: [f32; 3], b: [f32; 3]) -> f32 {
    (a[0] - b[0]).hypot(a[2] - b[2])
}

/// Quarter-step door/wall clip ETA for a backward BLJ chain (`|fv| > 16`):
/// projects backward speed onto the clip axis (`target_yaw`), counts exact
/// `×1.498` BLJ pumps needed for each 1/4-frame quarter-step to span the
/// door/wall collision plane (`v_perp >= v_clip`), and adds axis travel +
/// angle-alignment frames.
fn qstep_clip_eta(rem_axis: f32, yaw: i32, target_yaw: i32, fvel: f32, v_clip: f32) -> Option<f64> {
    let err = ((yaw - target_yaw) as i16).unsigned_abs();
    if err >= 0x2000 || fvel >= -16.0 {
        return None;
    }
    let cos_align = ((err as f32) * std::f32::consts::TAU / 65536.0).cos().max(0.25);
    let v_perp = (-fvel) * cos_align;
    let pumps = if v_perp >= v_clip {
        0.0
    } else {
        ((v_clip / v_perp).ln() / 1.498f32.ln()).max(0.0) as f64
    };
    let travel = (rem_axis.max(0.0) / v_perp.max(v_clip)) as f64;
    let yaw_pen = (err as f64) / 900.0;
    Some(2.0 * pumps + travel + yaw_pen)
}

pub fn generate_level(b: &St, out: &mut Vec<Arc<dyn Objective>>) {
    if !enabled("star16") {
        return;
    }
    if Door30Blj::applies(b) {
        out.push(Arc::new(Door30Blj));
    }
    if MipsDoor1Clip::applies(b) {
        out.push(Arc::new(MipsDoor1Clip));
    }
    if MipsClip::applies(b) {
        out.push(Arc::new(MipsClip));
    }
    if Door50Blj::applies(b) {
        out.push(Arc::new(Door50Blj::for_state(b)));
    }
    if Climb3F::applies(b) {
        out.push(Arc::new(Climb3F));
    }
    if EndlessStairsBlj::applies(b) {
        out.push(Arc::new(EndlessStairsBlj));
    }
}

// ---------------------------------------------------------------- 1. Door30Blj (SBLJ)

const D30_START: [f32; 3] = [-1170.0, -1074.0, 1301.0];
const D30_RISER: [f32; 3] = [-1278.0, -1074.0, 1588.0];
const D30_GOAL: [f32; 3] = [900.0, -1074.0, 2000.0];
const D30_YAW: i32 = -16404; // facing -X downhill toward basement single-step riser

pub struct Door30Blj;

impl Door30Blj {
    fn applies(s: &St) -> bool {
        s.level as u32 == LEVEL_CASTLE
            && s.area == 3
            && s.stars < 30
            && !behind_door30(s)
            && s.controllable()
            && s.hdist(D30_START) < 2000.0
    }
}

impl Objective for Door30Blj {
    fn dense_keep(&self) -> obrrt_core::DenseKeep {
        obrrt_core::DenseKeep::Every { n: 2, air: true }
    }
    fn kind(&self) -> &'static str { "Tech::Door30Blj" }
    fn key(&self) -> String { "Tech::Door30Blj".into() }
    fn obj_weight(&self, b: &St) -> f64 {
        if Self::applies(b) { if b.stars >= 15 { 24.0 } else { 8.0 } } else { 0.0 }
    }
    fn base_criteria(&self, s: &St) -> bool { Self::applies(s) }
    fn ga_budget(&self) -> Option<GaBudget> {
        Some(GaBudget { population: 24, generations: 6, horizon: 220 })
    }
    fn precision(&self) -> Precision { Precision::Precise }
    fn kinship(&self) -> u32 { 10 }
    fn success_value(&self) -> f64 { 12.0 }
    fn eta(&self, s: &St, _start: &St, mem: &mut Mem) -> Eta {
        if behind_door30(s) && s.alive() {
            return Eta::Done;
        }
        if s.level as u32 != LEVEL_CASTLE || s.area != 3 || !s.alive() {
            return Eta::Lost;
        }
        let sp = blj::chain_step(s, mem);
        let pre = pre_point(D30_START, D30_YAW, 40.0);
        if blj::long_jumping(s) {
            if let Some(q_eta) = qstep_clip_eta(420.0 - s.pos[0], s.yaw as i32, D30_YAW, s.forward_vel, 300.0) {
                let bonus = if sp >= 180.0 && s.pos[0] > -1200.0 { 0.0 } else { 10.0 };
                return Eta::Frames(q_eta + bonus);
            }
        }
        Eta::Frames(blj::build_eta(s, Some(pre), 300.0) + 15.0)
    }
    fn pad_overlay(&self) -> Option<PadOverlay> {
        // Single-step riser BLJ at (-1278,-1074,1588) launched from (-1170,-1074,1301).
        Some(blj::staged_overlay_custom(D30_START, D30_YAW, 40.0, Some(D30_RISER), 420.0, true))
    }
    fn steer_target(&self, s: &St) -> Option<[f32; 3]> {
        let pre = pre_point(D30_START, D30_YAW, 40.0);
        if !blj::long_jumping(s) && s.forward_vel > -100.0 && s.hdist(pre) > 80.0 {
            return Some(pre);
        }
        Some(blj::steer(s, D30_GOAL))
    }
    fn steer_button(&self, s: &St) -> u16 { blj::button(s) }
}

// ---------------------------------------------------------------- 2. MipsClip

// ---------------------------------------------------------------- 2a. MipsDoor1Clip

/// Wooden door separating North Basement (MIPS hall) from the South Basement
/// corridor leading to the 30-star door: `[-3097, -1279, 1434]`.
///
/// Exact SM64 physics (verified against 16-star TAS f16838-16855):
/// 1. Carry MIPS into the north face of the wooden door (`x ~ -3145, z = 1354`).
/// 2. Press `Z_TRIG` (NOT `B_BUTTON`!) while pushing forward: Mario drops MIPS
///    at his own exact position (`z = 1354`) and crouches (`ACT_CROUCHING`).
/// 3. On the very next frame, MIPS's hitbox shoves Mario +80u into the door
///    plane (`z = 1434`, `ACT_CROUCH_SLIDE`).
/// 4. Release `Z_TRIG`, turn stick back toward MIPS (`z = 1354`), and press
///    `B_BUTTON` (`ACT_MOVE_PUNCHING`) to grab MIPS through the door:
///    `ACT_PICKING_UP` shoves Mario +101u past the door (`z = 1535`) while
///    holding MIPS (`s.holding == true`)!
const WOOD_DOOR_SEAM: [f32; 3] = [-3145.0, -1279.0, 1354.0];
const WOOD_DOOR_PAST: [f32; 3] = [-3094.0, -1279.0, 1580.0];
const ACT_CROUCHING: u32 = 0x0c00_8220;
const ACT_CROUCH_SLIDE_DOOR: u32 = 0x0c00_8222;
const ACT_STOP_CROUCHING: u32 = 0x0c40_0201;
const ACT_PICKING_UP: u32 = 0x0000_0383;
const ACT_MOVE_PUNCHING: u32 = 0x0080_0457;
const ACT_HOLD_IDLE_DOOR: u32 = 0x0800_0207;
const ACT_HOLD_WALKING_DOOR: u32 = 0x0000_0442;

fn yaw_to_pt(a: [f32; 3], b: [f32; 3]) -> i32 {
    ((b[0] - a[0]).atan2(b[2] - a[2]) * 32768.0 / std::f32::consts::PI) as i32
}

fn stick_tilt_yaw(s: &St, yaw: i32, tilt: f32) -> (i8, i8) {
    let rel = (yaw - s.cam_yaw as i32) as f32 * std::f32::consts::TAU / 65536.0;
    let t = (tilt - 6.0).max(0.0);
    let raw = |v: f32| if v.abs() < 0.5 { 0 } else { (v + 6.0 * v.signum()).round().clamp(-127.0, 127.0) as i8 };
    (raw(t * rel.sin()), raw(-t * rel.cos()))
}

fn mips_door1_rule(traj: &[St], played: &[GamePad], g: GamePad) -> (GamePad, bool) {
    let s = traj.last().unwrap();
    if s.in_dialog() {
        // Dismiss MIPS's first-catch star dialog immediately inside the clip rollout!
        let a = if s.frame % 2 == 0 { A_BUTTON } else { 0 };
        return (GamePad::new(a, 0, 0), false);
    }
    if !s.controllable() {
        return (g, false);
    }
    let mips_pos = s.objects().iter().find(|o| o.bhv_name() == "bhvMips").map(|o| o.pos);
    let air = s.action & ACT_FLAG_AIR != 0;
    let b_recent = played.iter().rev().take(4).any(|p| p.button & B_BUTTON != 0);
    let z_last = played.last().is_some_and(|p| p.button & Z_TRIG != 0);
    let turn_small = g.stick_x as i32 * 0x1000 / 127; // ±22.5°

    if s.holding {
        // Already past the door (`z > 1490`) while holding MIPS!
        if s.pos[2] > 1490.0 {
            let (sx, sy) = stick_tilt_yaw(s, yaw_to_pt(s.pos, WOOD_DOOR_PAST), 127.0);
            return (GamePad::new(0, sx, sy), false);
        }
        // Holding MIPS INSIDE the door plane (`z = 1400..1490`):
        // Once `ACT_PICKING_UP` finishes, turn Mario to face SOUTH-EAST (`push_yaw ~ +2500`,
        // toward `WOOD_DOOR_PAST`). Because `push_mario_out_of_object` pushes along `m->faceAngle[1]`
        // when `distance == 0`, pressing `Z_TRIG` once facing south shoves Mario +82u straight out
        // to `(-3103, 1516)` completely past the door, where he immediately re-grabs MIPS free!
        if s.pos[2] > 1400.0 {
            let push_yaw = yaw_to_pt(s.pos, WOOD_DOOR_PAST) + turn_small;
            let (sx, sy) = stick_tilt_yaw(s, push_yaw, 127.0);
            let facing_south = ((s.yaw as i32 - push_yaw) as i16).unsigned_abs() < 0x1600;
            let z_drop = !air
                && matches!(s.action, ACT_HOLD_IDLE_DOOR | ACT_HOLD_WALKING_DOOR)
                && facing_south
                && s.pos[2] >= 1434.0
                && !z_last;
            return (GamePad::new(if z_drop { Z_TRIG } else { 0 }, sx, sy), true);
        }
        // Phase 2: pressed against the north face of the wooden door -> Z-drop!
        let at_door = (1344.0..=1385.0).contains(&s.pos[2]) && s.pos[0] > -3230.0 && s.pos[0] < -2980.0;
        if at_door && !air {
            let push_yaw = yaw_to_pt(s.pos, [-3145.0, -1279.0, 1460.0]) + turn_small;
            let facing_door = ((s.yaw as i32 - push_yaw) as i16).unsigned_abs() < 0x2000;
            let drop = facing_door && ((g.button & Z_TRIG != 0 && !z_last) || (s.pos[2] >= 1350.0 && !z_last));
            let (sx, sy) = stick_tilt_yaw(s, push_yaw, 127.0);
            return (GamePad::new(if drop { Z_TRIG } else { 0 }, sx, sy), true);
        }
        // Phase 1: carry MIPS along `mips_north` right into the north face of the door.
        let target = if s.hdist(WOOD_DOOR_SEAM) < 420.0 {
            WOOD_DOOR_SEAM
        } else {
            crate::extra::slides::mips_north().ahead(s.pos, 450.0)
        };
        let to = yaw_to_pt(s.pos, target) + turn_small;
        let (sx, sy) = stick_tilt_yaw(s, to, 127.0);
        // Never press B or Z while carrying MIPS on the approach (would throw/drop him!).
        let a = if s.hdist(WOOD_DOOR_SEAM) > 220.0 { g.button & A_BUTTON } else { 0 };
        return (GamePad::new(a, sx, sy), s.hdist(WOOD_DOOR_SEAM) < 250.0);
    }

    // Not holding MIPS:
    // Phase 4 (MIPS already deposited on the south side of the wooden door, `mips_z > 1470`!):
    // Walk through the unlocked wooden door normally (`ACT_PUSHING_DOOR`) and re-grab MIPS on the south side!
    if let Some(mp) = mips_pos.filter(|mp| mp[2] > 1470.0) {
        if s.pos[2] < 1470.0 {
            // Walk straight into the wooden door center (`-3097, 1434`) to open it!
            let to_door = yaw_to_pt(s.pos, [-3097.0, -1279.0, 1540.0]);
            let (sx, sy) = stick_tilt_yaw(s, to_door, 127.0);
            return (GamePad::new(0, sx, sy), false);
        }
        // On the south side with MIPS: walk to MIPS and punch-grab!
        let d = s.hdist(mp);
        let to = yaw_to_pt(s.pos, mp);
        let press_b = !air && d < 130.0 && !b_recent;
        let (sx, sy) = stick_tilt_yaw(s, to, if press_b { 35.0 } else { 127.0 });
        return (GamePad::new(if press_b { B_BUTTON } else { 0 }, sx, sy), false);
    }

    // Phase 4b (Mario free on south side, MIPS inside door `z > 1400`): turn north and grab MIPS!
    if s.pos[2] > 1485.0 {
        let back_target = mips_pos.unwrap_or([-3123.0, -1279.0, 1435.0]);
        let to_mips = yaw_to_pt(s.pos, back_target) + turn_small;
        if matches!(s.action, ACT_CROUCHING | ACT_CROUCH_SLIDE_DOOR) {
            let (sx, sy) = stick_tilt_yaw(s, to_mips, 127.0);
            return (GamePad::new(0, sx, sy), true);
        }
        let d = s.hdist(back_target);
        let press_b = !air && !b_recent && (s.action == ACT_STOP_CROUCHING || d < 125.0);
        let (sx, sy) = stick_tilt_yaw(s, to_mips, if press_b { 45.0 } else { 100.0 });
        return (GamePad::new(if press_b { B_BUTTON } else { 0 }, sx, sy), true);
    }

    // Phase 3: clipped inside the door plane (`z = 1390..1485`) -> wait out crouch, turn back to MIPS, punch-grab!
    if s.pos[2] >= 1390.0 && s.pos[2] <= 1485.0 {
        let back_target = mips_pos.unwrap_or(WOOD_DOOR_SEAM);
        let turn_punch = g.stick_x as i32 * 0x1a00 / 127; // ±36°
        // Center punch angle near -24377 (west door jamb wall-bounce + MIPS grab) blended with MIPS yaw!
        let to_mips = yaw_to_pt(s.pos, back_target) + 0x1000 + turn_punch;
        if matches!(s.action, ACT_CROUCHING | ACT_CROUCH_SLIDE_DOOR) {
            let (sx, sy) = stick_tilt_yaw(s, to_mips, 127.0);
            return (GamePad::new(0, sx, sy), true);
        }
        if s.action == ACT_STOP_CROUCHING {
            let (sx, sy) = stick_tilt_yaw(s, to_mips, 127.0);
            return (GamePad::new(B_BUTTON, sx, sy), true);
        }
        if s.action == ACT_MOVE_PUNCHING || s.action == ACT_PICKING_UP {
            let (sx, sy) = stick_tilt_yaw(s, to_mips, 127.0);
            return (GamePad::new(0, sx, sy), true);
        }
        let press_b = !air && !b_recent;
        let (sx, sy) = stick_tilt_yaw(s, to_mips, if press_b { 70.0 } else { 100.0 });
        return (GamePad::new(if press_b { B_BUTTON } else { 0 }, sx, sy), true);
    }

    // Just Z-dropped at the door (`z < 1390`): push forward while crouching so MIPS shoves Mario in!
    if matches!(s.action, ACT_CROUCHING | ACT_CROUCH_SLIDE_DOOR) && s.pos[2] >= 1330.0 {
        let (sx, sy) = stick_tilt_yaw(s, yaw_to_pt(s.pos, [-3145.0, -1279.0, 1460.0]), 127.0);
        return (GamePad::new(0, sx, sy), true);
    }

    // Otherwise walk back to MIPS and punch-grab him.
    if let Some(mp) = mips_pos {
        let d = s.hdist(mp);
        let to = yaw_to_pt(s.pos, mp);
        let press_b = !air && d < 130.0 && !b_recent;
        let (sx, sy) = stick_tilt_yaw(s, to, if press_b { 35.0 } else { 127.0 });
        return (GamePad::new(if press_b { B_BUTTON } else { 0 }, sx, sy), false);
    }
    (g, false)
}

pub struct MipsDoor1Clip;

impl MipsDoor1Clip {
    fn applies(s: &St) -> bool {
        s.level as u32 == LEVEL_CASTLE
            && s.area == 3
            && s.stars >= 15
            && s.stars < 30
            && !behind_door30(s)
            && s.pos[2] < 1485.0
            && s.controllable()
            && (s.holding || s.hdist(WOOD_DOOR_SEAM) < 380.0)
    }
}

impl Objective for MipsDoor1Clip {
    fn dense_keep(&self) -> obrrt_core::DenseKeep {
        obrrt_core::DenseKeep::Every { n: 2, air: true }
    }
    fn kind(&self) -> &'static str { "Tech::MipsDoor1Clip" }
    fn stay_in_lane_on_snap(&self, _red_coins: bool) -> bool {
        true
    }
    fn key(&self) -> String { "Tech::MipsDoor1Clip".into() }
    fn obj_weight(&self, b: &St) -> f64 {
        if Self::applies(b) { if b.holding { 32.0 } else { 20.0 } } else { 0.0 }
    }
    fn base_criteria(&self, s: &St) -> bool { Self::applies(s) }
    fn ga_budget(&self) -> Option<GaBudget> {
        Some(GaBudget { population: 24, generations: 6, horizon: 380 })
    }
    fn precision(&self) -> Precision { Precision::Precise }
    fn needs_objects(&self) -> bool { true }
    fn kinship(&self) -> u32 { 10 }
    fn success_value(&self) -> f64 { 15.0 }
    fn pad_overlay(&self) -> Option<PadOverlay> {
        Some(PadOverlay::keyed(mips_door1_rule))
    }
    fn eta(&self, s: &St, _start: &St, _mem: &mut Mem) -> Eta {
        let mips_pos = s.objects().iter().find(|o| o.bhv_name() == "bhvMips").map(|o| o.pos);
        let mips_south = mips_pos.is_some_and(|mp| mp[2] > 1470.0);
        if s.level as u32 == LEVEL_CASTLE
            && s.area == 3
            && s.alive()
            && s.pos[2] > 1480.0
            && s.holding
        {
            return Eta::Done;
        }
        // Never open the wooden door BEFORE MIPS is deposited on the south side!
        if s.level as u32 != LEVEL_CASTLE
            || s.area != 3
            || !s.alive()
            || (!mips_south && matches!(s.action, ACT_PULLING_DOOR | ACT_PUSHING_DOOR))
        {
            return Eta::Lost;
        }
        if mips_south {
            // MIPS is already on the south side of the wooden door (`z > 1470`)!
            // Reward walking through the wooden door and grabbing MIPS (strictly < 5.5f so
            // depositing MIPS on the south side is always an immediate ETA win!).
            if s.pos[2] >= 1470.0 {
                let d_mp = mips_pos.map_or(0.0, |mp| s.hdist(mp));
                return Eta::Frames(0.15 * frames_for(d_mp) + 0.5);
            }
            let door_bonus = if matches!(s.action, ACT_PULLING_DOOR | ACT_PUSHING_DOOR) { 1.8 } else { 2.5 };
            return Eta::Frames(0.25 * frames_for((1535.0 - s.pos[2]).max(0.0)) + door_bonus);
        }
        if s.pos[2] > 1490.0 && !s.holding && s.action != ACT_PICKING_UP {
            if let Some(mp) = mips_pos.filter(|mp| mp[2] > 1400.0) {
                return Eta::Frames(frames_for(s.hdist(mp)) + 1.5);
            }
            return Eta::Lost;
        }
        let d_seam = s.hdist(WOOD_DOOR_SEAM);
        if s.holding {
            if s.pos[2] >= 1400.0 {
                Eta::Frames(frames_for((1535.0 - s.pos[2]).max(0.0)) + 2.5)
            } else if d_seam < 420.0 {
                Eta::Frames(frames_for(d_seam) + 20.0)
            } else {
                let pr = crate::extra::slides::mips_north().progress(s.pos);
                Eta::Frames(frames_for(pr.remaining + 1.5 * pr.off) + 20.0)
            }
        } else if s.pos[2] >= 1390.0 {
            let bonus = if s.action == ACT_PICKING_UP { 3.5 } else { 9.0 };
            Eta::Frames(frames_for((1535.0 - s.pos[2]).max(0.0)) + bonus)
        } else if d_seam < 380.0 {
            Eta::Frames(frames_for((1535.0 - s.pos[2]).max(0.0)) + 16.0)
        } else {
            let pr = crate::extra::slides::mips_north().progress(s.pos);
            Eta::Frames(frames_for(pr.remaining + 1.5 * pr.off) + 80.0)
        }
    }
    fn steer_target(&self, s: &St) -> Option<[f32; 3]> {
        if s.holding {
            if s.hdist(WOOD_DOOR_SEAM) < 420.0 {
                Some(WOOD_DOOR_SEAM)
            } else {
                Some(crate::extra::slides::mips_north().ahead(s.pos, 450.0))
            }
        } else {
            Some(WOOD_DOOR_PAST)
        }
    }
    fn steer_button(&self, s: &St) -> u16 {
        if s.holding && s.pos[2] >= 1344.0 {
            Z_TRIG
        } else if !s.holding && s.pos[2] >= 1390.0 {
            B_BUTTON
        } else {
            0
        }
    }
}

// ---------------------------------------------------------------- 2b. MipsClip

const MIPS_DOOR_SEAM: [f32; 3] = [213.0, -1074.0, 2149.0];
const MIPS_DOOR_PAST: [f32; 3] = [520.0, -1074.0, 2090.0];

pub struct MipsClip;

impl MipsClip {
    fn applies(s: &St) -> bool {
        s.level as u32 == LEVEL_CASTLE
            && s.area == 3
            && s.stars >= 15
            && s.stars < 30
            && !behind_door30(s)
            && s.pos[2] > 1440.0
            && s.controllable()
            && (s.holding || s.hdist(MIPS_DOOR_SEAM) < 450.0)
    }
}

impl Objective for MipsClip {
    fn dense_keep(&self) -> obrrt_core::DenseKeep {
        obrrt_core::DenseKeep::Every { n: 2, air: true }
    }
    fn kind(&self) -> &'static str { "Tech::MipsClip" }
    fn stay_in_lane_on_snap(&self, _red_coins: bool) -> bool {
        true
    }
    fn key(&self) -> String { "Tech::MipsClip".into() }
    fn obj_weight(&self, b: &St) -> f64 {
        if Self::applies(b) { if b.holding { 30.0 } else { 18.0 } } else { 0.0 }
    }
    fn base_criteria(&self, s: &St) -> bool { Self::applies(s) }
    fn ga_budget(&self) -> Option<GaBudget> {
        Some(GaBudget { population: 24, generations: 6, horizon: 240 })
    }
    fn precision(&self) -> Precision { Precision::Precise }
    fn kinship(&self) -> u32 { 10 }
    fn success_value(&self) -> f64 { 15.0 }
    fn eta(&self, s: &St, _start: &St, _mem: &mut Mem) -> Eta {
        if behind_door30(s) && s.alive() {
            return Eta::Done;
        }
        if s.level as u32 != LEVEL_CASTLE || s.area != 3 || !s.alive() {
            return Eta::Lost;
        }
        let d_seam = s.hdist(MIPS_DOOR_SEAM);
        if s.holding {
            if d_seam < 450.0 {
                Eta::Frames(frames_for(d_seam) + 18.0)
            } else {
                let pr = crate::extra::slides::mips_clip().progress(s.pos);
                Eta::Frames(frames_for(pr.remaining + 1.5 * pr.off) + 18.0)
            }
        } else if d_seam < 380.0 {
            Eta::Frames(frames_for((420.0 - s.pos[0]).max(0.0)))
        } else {
            let pr = crate::extra::slides::mips_clip().progress(s.pos);
            Eta::Frames(frames_for(pr.remaining + 1.5 * pr.off) + 80.0)
        }
    }
    fn steer_target(&self, s: &St) -> Option<[f32; 3]> {
        if s.holding {
            let d_seam = s.hdist(MIPS_DOOR_SEAM);
            if d_seam < 450.0 {
                if s.pos[0] >= 180.0 {
                    Some(MIPS_DOOR_PAST)
                } else {
                    Some(MIPS_DOOR_SEAM)
                }
            } else {
                Some(crate::extra::slides::mips_clip().ahead(s.pos, 650.0))
            }
        } else {
            Some(MIPS_DOOR_PAST)
        }
    }
    fn steer_button(&self, s: &St) -> u16 {
        if s.holding && s.hdist(MIPS_DOOR_SEAM) < 140.0 {
            B_BUTTON
        } else if !s.holding && s.pos[0] > 120.0 && s.pos[0] < 380.0 {
            Z_TRIG | A_BUTTON
        } else {
            0
        }
    }
}

// ---------------------------------------------------------------- 3. Door50Blj

/// West balcony ledge at the top of the Castle 2F spiral stairs (y=1050, reachable via
/// Jump->Double-Jump from 2F entry `(-946, 512, 2721)` in ~33f, matching 120-star TAS).
const D50_LEDGE: [f32; 3] = [-1285.0, 1050.0, 2140.0];
/// Top of the final 5 steps up to the stairwell upper landing (`y=1203`) aligned with the 2F hub door.
const D50_TOP: [f32; 3] = [-1015.0, 1203.0, 1500.0];
/// Just past the unlocked 2F wooden door (`(-997, 1203, 1269 -> 877)`) into the upstairs castle hub.
const D50_DOOR_OUT: [f32; 3] = [-997.0, 1203.0, 860.0];
/// Open 2F hub waypoint turning east-south toward the 50-star staircase.
const D50_APPROACH: [f32; 3] = [-650.0, 1203.0, 920.0];
const D50_START: [f32; 3] = [-300.0, 1203.0, 1800.0];
const D50_GOAL: [f32; 3] = [-240.0, 2253.0, 5400.0];
const D50_YAW: i32 = 32361; // exact TAS yaw facing -Z downhill on 2F->3F stairs (16★/70★/BitS line)
const D50_GOAL_TOAD: [f32; 3] = [-1584.0, 2253.0, 7157.0]; // 3F Toad #3 position (120★ diagonal line)
const D50_YAW_TOAD: i32 = 30933; // US/JP 120-star TAS yaw angling directly toward 3F Toad #3

/// True on 120-star 2F->3F visits where 3F Toad Star #3 is still uncollected
/// (`stars >= 70 && !has_toad_star_3`), so the stair BLJ angles diagonally to Toad.
pub fn wants_toad_3(s: &St) -> bool {
    s.stars >= 70 && !s.has_toad_star_3()
}

pub struct Door50Blj {
    pub toad_line: bool,
}

impl Door50Blj {
    pub fn for_state(s: &St) -> Self {
        Self { toad_line: wants_toad_3(s) }
    }

    pub fn target_yaw(&self) -> i32 {
        if self.toad_line { D50_YAW_TOAD } else { D50_YAW }
    }

    pub fn target_goal(&self) -> [f32; 3] {
        if self.toad_line { D50_GOAL_TOAD } else { D50_GOAL }
    }

    pub fn applies(s: &St) -> bool {
        let in_stairs_corridor =
            (-600.0..=300.0).contains(&s.pos[0]) && s.pos[2] >= 1650.0;
        let in_2f_approach = s.hdist(D50_START) < 2800.0
            && (-1500.0..=1200.0).contains(&s.pos[0])
            && s.pos[2] >= 0.0;
        s.level as u32 == LEVEL_CASTLE
            && s.area == 2
            && s.has_key_2()
            && !in_3f_room(s)
            && !at_bits_top(s)
            && s.pos[1] < 2400.0
            && s.pos[2] < 4950.0
            && s.controllable()
            && (in_stairs_corridor || in_2f_approach)
    }
}

impl Objective for Door50Blj {
    fn dense_keep(&self) -> obrrt_core::DenseKeep {
        obrrt_core::DenseKeep::Every { n: 2, air: true }
    }
    fn kind(&self) -> &'static str { "Tech::Door50Blj" }
    fn key(&self) -> String { "Tech::Door50Blj".into() }
    fn obj_weight(&self, b: &St) -> f64 {
        if Self::applies(b) { 30.0 } else { 0.0 }
    }
    fn base_criteria(&self, s: &St) -> bool { Self::applies(s) }
    fn ga_budget(&self) -> Option<GaBudget> {
        Some(GaBudget { population: 28, generations: 8, horizon: 380 })
    }
    fn precision(&self) -> Precision { Precision::Precise }
    fn kinship(&self) -> u32 { 10 }
    fn success_value(&self) -> f64 { 15.0 }
    fn eta(&self, s: &St, _start: &St, mem: &mut Mem) -> Eta {
        if self.toad_line {
            if s.alive()
                && (s.has_toad_star_3()
                    || (in_3f_room(s) && s.hdist(D50_GOAL_TOAD) <= 300.0))
            {
                return Eta::Done;
            }
            if s.level as u32 != LEVEL_CASTLE || s.area != 2 || !s.alive() {
                return Eta::Lost;
            }
            if in_3f_room(s) {
                return Eta::Frames(frames_for(s.hdist(D50_GOAL_TOAD)));
            }
        } else {
            if s.level as u32 == LEVEL_BITS || ((in_3f_room(s) || at_bits_top(s)) && s.alive()) {
                return Eta::Done;
            }
            if s.level as u32 != LEVEL_CASTLE || s.area != 2 || !s.alive() {
                return Eta::Lost;
            }
        }
        let target_yaw = self.target_yaw();
        let goal = self.target_goal();
        let sp = blj::chain_step(s, mem);
        let pre = pre_point(D50_START, target_yaw, 40.0);
        // Gate the BLJ-chain / quarter-step clip branches strictly on actually being in the
        // 50-star stairs region (upper balcony / stairs, not 2F entry foyer) or already at hyperspeed.
        let in_stairs_region =
            (s.pos[0] > -500.0 && s.pos[0] < 250.0 && s.pos[1] >= 1150.0 && s.pos[2] >= 1650.0)
                || sp >= 60.0
                || s.forward_vel <= -60.0;
        if in_stairs_region && blj::long_jumping(s) {
            let rem_axis = if self.toad_line {
                s.hdist(goal)
            } else {
                5150.0 - s.pos[2]
            };
            if let Some(q_eta) = qstep_clip_eta(rem_axis, s.yaw as i32, target_yaw, s.forward_vel, 320.0) {
                let bonus = if sp >= 180.0 && s.pos[2] > 1800.0 { 0.0 } else { 10.0 };
                let align_pen = if self.toad_line {
                    // Reward lateral alignment toward D50_GOAL_TOAD so Mario lands near Toad, not x=-240.
                    let dz = (D50_GOAL_TOAD[2] - D50_START[2]).max(1.0);
                    let t = ((s.pos[2] - D50_START[2]) / dz).clamp(0.0, 1.0);
                    let expected_x = D50_START[0] + t * (D50_GOAL_TOAD[0] - D50_START[0]);
                    ((s.pos[0] - expected_x).abs() as f64) / 250.0
                } else {
                    0.0
                };
                return Eta::Frames(q_eta + bonus + align_pen);
            }
        }
        if !in_stairs_region {
            let dy = (1203.0 - s.pos[1]).max(0.0) as f64 / 18.0;
            let in_stairwell = s.pos[0] < -780.0 && s.pos[2] > 940.0;
            let d_path = if s.pos[1] < 1020.0 {
                s.hdist(D50_LEDGE)
                    + hdist_pts(D50_LEDGE, D50_TOP)
                    + hdist_pts(D50_TOP, D50_DOOR_OUT)
                    + hdist_pts(D50_DOOR_OUT, D50_APPROACH)
                    + hdist_pts(D50_APPROACH, pre)
            } else if in_stairwell && (s.pos[1] < 1185.0 || s.pos[2] > 1520.0) {
                s.hdist(D50_TOP)
                    + hdist_pts(D50_TOP, D50_DOOR_OUT)
                    + hdist_pts(D50_DOOR_OUT, D50_APPROACH)
                    + hdist_pts(D50_APPROACH, pre)
            } else if in_stairwell {
                s.hdist(D50_DOOR_OUT)
                    + hdist_pts(D50_DOOR_OUT, D50_APPROACH)
                    + hdist_pts(D50_APPROACH, pre)
            } else if s.pos[0] < -650.0 {
                s.hdist(D50_APPROACH) + hdist_pts(D50_APPROACH, pre)
            } else {
                s.hdist(pre)
            };
            return Eta::Frames(frames_for(d_path) + dy + 60.0);
        }
        Eta::Frames(blj::build_eta(s, Some(pre), 320.0) + 15.0)
    }
    fn pad_overlay(&self) -> Option<PadOverlay> {
        // Continuous 2F->3F staircase: spot=None so every rising step presses Z+A, and
        // free_exit=false so the first long jump holds stick strictly BACK (+Z) onto the stairs!
        Some(blj::staged_overlay_custom(D50_START, self.target_yaw(), 40.0, None, 460.0, false))
    }
    fn steer_target(&self, s: &St) -> Option<[f32; 3]> {
        let pre = pre_point(D50_START, self.target_yaw(), 40.0);
        if !blj::long_jumping(s) && s.forward_vel > -100.0 {
            let in_stairwell = s.pos[0] < -780.0 && s.pos[2] > 940.0;
            if s.pos[1] < 1020.0 {
                return Some(D50_LEDGE);
            }
            if in_stairwell && (s.pos[1] < 1185.0 || s.pos[2] > 1520.0) {
                return Some(D50_TOP);
            }
            if in_stairwell {
                return Some(D50_DOOR_OUT);
            }
            if s.pos[0] < -650.0 {
                return Some(D50_APPROACH);
            }
            if s.hdist(pre) > 80.0 {
                return Some(pre);
            }
        }
        Some(blj::steer(s, self.target_goal()))
    }
    fn steer_button(&self, s: &St) -> u16 { blj::button(s) }
}

// ---------------------------------------------------------------- 4. Climb3F (50-star room -> Endless Stairs door)

const RAMP_CORNER: [f32; 3] = [-420.0, 2900.0, 5450.0];
const DOOR70_LANDING: [f32; 3] = [-200.0, 3174.0, 3920.0];

pub struct Climb3F;

impl Climb3F {
    pub fn applies(s: &St) -> bool {
        let in_lower_side_wing =
            (s.pos[0] > 1400.0 || s.pos[0] < -1600.0) && s.pos[1] < 2850.0;
        s.level as u32 == LEVEL_CASTLE
            && s.area == 2
            && s.has_key_2()
            && !at_bits_top(s)
            && !in_lower_side_wing
            && s.pos[2] > 4200.0
            && s.pos[1] >= 2150.0
            && s.pos[1] < 3120.0
            && s.controllable()
    }
}

impl Objective for Climb3F {
    fn kind(&self) -> &'static str { "Tech::Climb3F" }
    fn key(&self) -> String { "Tech::Climb3F".into() }
    fn target_level(&self) -> Option<u16> { Some(LEVEL_BITS as u16) }
    fn obj_weight(&self, b: &St) -> f64 { if Self::applies(b) { 25.0 } else { 0.0 } }
    fn base_criteria(&self, s: &St) -> bool { Self::applies(s) }
    fn ga_budget(&self) -> Option<GaBudget> {
        Some(GaBudget { population: 20, generations: 6, horizon: 240 })
    }
    fn precision(&self) -> Precision { Precision::Explore }
    fn eta(&self, s: &St, _start: &St, _mem: &mut Mem) -> Eta {
        if s.level as u32 == LEVEL_BITS {
            return Eta::Done;
        }
        if s.level as u32 != LEVEL_CASTLE || s.area != 2 || !s.alive() {
            return Eta::Lost;
        }
        if s.pos[1] >= 3120.0 && s.hdist(DOOR70_LANDING) < 500.0 {
            return Eta::Done;
        }
        let dy = (3174.0 - s.pos[1]).max(0.0) as f64;
        // Piecewise continuous path ETA via the 3F spiral ramp corner so walking away from z=3920 still decreases ETA!
        let path_d = if s.pos[1] < 2850.0 && s.pos[2] > 4800.0 {
            s.hdist(RAMP_CORNER) + hdist_pts(RAMP_CORNER, DOOR70_LANDING)
        } else {
            s.hdist(DOOR70_LANDING)
        };
        Eta::Frames(frames_for(path_d) + dy / 14.0)
    }
    fn steer_target(&self, s: &St) -> Option<[f32; 3]> {
        if s.pos[1] < 2850.0 && s.pos[2] > 4800.0 {
            Some(RAMP_CORNER)
        } else {
            Some(DOOR70_LANDING)
        }
    }
    fn steer_button(&self, _s: &St) -> u16 { 0 }
}

// ---------------------------------------------------------------- 5. EndlessStairsBlj (-> BitS!)

const ENDLESS_START: [f32; 3] = [-210.0, 3174.0, 2450.0];
const ENDLESS_TARGET_FV: f32 = 670.0;
const BITS_WARP: [f32; 3] = [-230.0, 4813.0, -3352.0];
const ENDLESS_YAW: i32 = 0; // facing +Z downhill on the Endless Stairs

// Area 2 collision: the warp floor is 205 units square, 205 below the runway.
fn in_bits_shaft([x, _, z]: [f32; 3]) -> bool {
    (-332.0..=-127.0).contains(&x) && (-3453.0..=-3248.0).contains(&z)
}

const BITS_LIP_Z: f32 = -3096.0; // front wall at -3146, ground collision radius 50
const BITS_RUNWAY_Y: f32 = 5018.0;
const BITS_FAST_FALL_Y: f32 = BITS_WARP[1] + 75.0; // one terminal-velocity step left

// A normal jump starts with vy = 42 + fv/4. To warp on the second
// frame we must drop to 4888 on the first, requiring at least 688 speed.
const BITS_FAST_SPEED: f32 = 4.0 * (BITS_RUNWAY_Y + 42.0 - BITS_FAST_FALL_Y);

// A further long jump starts with positive vy and sails over the opening.
fn bits_release(s: &St, genome: GamePad) -> Option<GamePad> {
    if s.stars < 70 || s.level as u32 != LEVEL_CASTLE || s.area != 2
        || s.forward_vel > -600.0 || s.pos[1] < 3900.0 || s.pos[2] > 1100.0
        || s.pos[2] < BITS_LIP_Z - 5.0
    {
        return None;
    }
    if s.action == blj::ACT_LONG_JUMP_LAND {
        // Each moving-stick landing costs 2%. Reserve another 1.1
        // per walking turn so a fast chain can still clear the drop.
        if s.action_timer < 5 {
            let can_brake = -s.forward_vel * 0.98 >= BITS_FAST_SPEED + 2.0 * 1.1;
            return Some(if can_brake && genome.stick_y > 80 {
                GamePad::new(Z_TRIG, genome.stick_x, genome.stick_y)
            } else {
                GamePad::new(Z_TRIG, 0, 0)
            });
        }
    } else if s.action != super::hyperbuild::ACT_WALKING {
        return None;
    }
    let jump = s.pos[2] <= BITS_LIP_Z + 24.0 && (s.pos[0] - BITS_WARP[0]).abs() <= 160.0;
    // Face away from the shaft while walking backwards. Keep a small
    // lateral adjustment for quarter-step wall contacts on either side.
    let mut target = BITS_WARP;
    target[0] += genome.stick_x as f32 * 0.5;
    // On the jump the facing is fixed, but the air stick can still
    // steer sideways. Aim the first quarter-step back into the shaft.
    let yaw = if jump { blj::yaw_to(s.pos, target) } else { blj::yaw_to(target, s.pos) };
    let (x, y) = blj::stick_along(s, yaw);
    Some(GamePad::new(if jump { A_BUTTON | Z_TRIG } else { Z_TRIG }, x, y))
}

fn bits_entry_eta(s: &St) -> Eta {
    if in_bits_shaft(s.pos) && s.pos[1] < BITS_RUNWAY_Y {
        if s.action == 0x0000_1300 { // ACT_DISAPPEARED on the warp floor
            return Eta::Done;
        }
        let drop = (s.pos[1] - BITS_WARP[1]).max(0.0);
        return Eta::Frames(1.0 + (drop / 75.0).ceil() as f64);
    }
    let speed = (-s.forward_vel).max(0.0);
    let travel = (s.pos[2] - BITS_LIP_Z).abs() / speed.max(32.0);
    let launch_y = BITS_RUNWAY_Y + 42.0 - speed * 0.25;
    let miss = (s.pos[0] - BITS_WARP[0]).abs();
    let penalty = (launch_y - BITS_FAST_FALL_Y).max(0.0) / 25.0
        + (miss - 100.0).max(0.0) / 100.0 + (s.pos[1] - BITS_RUNWAY_Y).abs() / 50.0;
    Eta::Frames(5.0 + (travel + penalty) as f64)
}

pub struct EndlessStairsBlj;

impl EndlessStairsBlj {
    pub fn applies(s: &St) -> bool {
        s.level as u32 == LEVEL_CASTLE
            && s.area == 2
            && s.has_key_2()
            && (!at_bits_top(s) || (s.stars >= 70 && s.forward_vel < -100.0))
            && (-900.0..=500.0).contains(&s.pos[0])
            && s.pos[1] >= 3050.0
            && s.pos[2] < 3650.0
            && s.pos[2] > if s.stars >= 70 { BITS_LIP_Z - 5.0 } else { -2400.0 }
            && s.controllable()
    }
}

#[cfg(test)]
mod endless_stairs_tests {
    use super::*;
    use crate::extra::tech::testkit::{ACT_WALKING, st};

    #[test]
    fn endless_stairs_blj_applies_at_119_stars_and_stays_inside_stairs_room() {
        let mut s = st(LEVEL_CASTLE, 2, [-210.0, 3174.0, 3100.0], ACT_WALKING);
        s.stars = 119;
        s.save_flags = obrrt_core::layout::SAVE_FLAG_UNLOCKED_UPSTAIRS_DOOR;
        assert!(
            EndlessStairsBlj::applies(&s),
            "Tech::EndlessStairsBlj must also fire for 120-star speedruns (stars >= 70) on the Endless Stairs"
        );

        // Outside the Endless Stairs room (e.g. RR/TTC/3F landing): must NOT fire!
        let mut outside_z = s.clone();
        outside_z.pos[2] = 4200.0;
        assert!(!EndlessStairsBlj::applies(&outside_z));

        let mut outside_x = s.clone();
        outside_x.pos[0] = 1800.0;
        assert!(!EndlessStairsBlj::applies(&outside_x));

        let mut lower_3f = s.clone();
        lower_3f.pos[1] = 2560.0;
        assert!(!EndlessStairsBlj::applies(&lower_3f));

        // Already at BitS top landing: must NOT fire!
        let mut top = s.clone();
        top.pos = [-230.0, 4813.0, -3000.0];
        assert!(!EndlessStairsBlj::applies(&top));
    }

    #[test]
    fn endless_stairs_blj_starts_on_bottom_steps_and_rewards_pumping_to_670() {
        let mut s = st(LEVEL_CASTLE, 2, [-210.0, 3174.0, 3100.0], ACT_WALKING);
        s.stars = 119;
        s.save_flags = obrrt_core::layout::SAVE_FLAG_UNLOCKED_UPSTAIRS_DOOR;
        let pre = EndlessStairsBlj.steer_target(&s).expect("steer_target on approach");
        assert!(
            (pre[2] - 2410.0).abs() <= 50.0,
            "EndlessStairsBlj approach target must aim at bottom steps (~2450), got {pre:?}"
        );

        let mut lj_420 = s.clone();
        lj_420.pos = [-210.0, 3260.0, 2200.0];
        lj_420.action = 0x0300_0888; // ACT_LONG_JUMP
        lj_420.yaw = ENDLESS_YAW as i16;
        lj_420.forward_vel = -420.0;
        let mut lj_670 = lj_420.clone();
        lj_670.forward_vel = -670.0;
        let (Eta::Frames(e420), Eta::Frames(e670)) = (
            EndlessStairsBlj.eta(&lj_420, &s, &mut Mem::default()),
            EndlessStairsBlj.eta(&lj_670, &s, &mut Mem::default()),
        ) else {
            panic!("expected finite ETAs during Endless Stairs BLJ");
        };
        assert!(
            e670 < e420 - 2.0,
            "pumping to fv=-670 ({e670:.2}) must strictly beat fv=-420 ({e420:.2})"
        );
    }

    #[test]
    fn open_stairs_reward_the_drop_and_require_the_warp() {
        let mut s = st(LEVEL_CASTLE, 2, [-324.0, 5018.0, -3096.0], ACT_WALKING);
        s.stars = 119;
        s.forward_vel = -657.0;
        s.save_flags = obrrt_core::layout::SAVE_FLAG_UNLOCKED_UPSTAIRS_DOOR;
        let eta = |p: &St| EndlessStairsBlj.eta(p, p, &mut Mem::default());
        assert!(EndlessStairsBlj::applies(&s));
        let lip = eta(&s).frames();
        s.pos = [-267.0, 4895.7, -3403.0];
        s.action = 0x0300_0880;
        let slow = eta(&s).frames();
        s.pos[1] = 4888.0;
        let fast = eta(&s).frames();
        assert!(lip > slow && slow > fast && fast > 0.0);
        s.pos[0] = -640.0;
        assert!(eta(&s).frames() > slow);
        s.pos = [-267.0, 4813.0, -3403.0];
        s.action = 0x0000_1300;
        assert_eq!(eta(&s), Eta::Done);
        s.pos = [-247.0, 5120.0, -3463.0];
        assert!(!eta(&s).done());
        s.stars = 16;
        assert_eq!(eta(&s), Eta::Done);
    }

    #[test]
    fn open_stairs_release_preserves_speed_then_turns_and_jumps() {
        let mut s = st(LEVEL_CASTLE, 2, [-359.0, 4019.0, 890.0], blj::ACT_LONG_JUMP_LAND);
        s.stars = 119;
        s.forward_vel = -690.0;
        let pad = |s: &St| bits_release(s, GamePad::new(0, 0, 0)).unwrap();
        assert_eq!(pad(&s).button, Z_TRIG);
        assert_eq!(pad(&s).stick_y, 0);
        s.action_timer = 5;
        s.pos = [-480.0, 5018.0, -1826.0];
        s.cam_yaw = 0;
        assert!(pad(&s).stick_x < 0);
        s.action = ACT_WALKING;
        s.pos = [-324.0, 5018.0, -3096.0];
        assert_eq!(pad(&s).button, A_BUTTON | Z_TRIG);
        s.stars = 16;
        assert!(bits_release(&s, GamePad::new(0, 0, 0)).is_none());
    }

    #[test]
    fn open_stairs_keep_two_turns_of_speed_in_reserve() {
        let mut s = st(LEVEL_CASTLE, 2, [-359.0, 4019.0, 889.0], blj::ACT_LONG_JUMP_LAND);
        s.stars = 119;
        let brake = GamePad::new(0, 0, 127);
        s.forward_vel = -690.4;
        assert_eq!(bits_release(&s, brake).unwrap().stick_y, 0);
        s.forward_vel = -710.0;
        assert_eq!(bits_release(&s, brake).unwrap().stick_y, 127);
    }

    #[test]
    fn slide_yaw_is_tunable_only_on_open_stairs() {
        let mut s = st(LEVEL_CASTLE, 2, [-210.0, 3174.0, 2580.0], ACT_WALKING);
        s.forward_vel = 11.0;
        s.cam_yaw = 0;
        s.yaw = 0;
        let overlay = EndlessStairsBlj.pad_overlay().unwrap();
        let launch = |s: &St, x| overlay.pad_keyed(std::slice::from_ref(s), &[], GamePad::new(0, x, 0));
        s.stars = 119;
        let (right, key) = launch(&s, 120);
        assert!(key && right.button == Z_TRIG && right.stick_x > 0);
        assert!(launch(&s, -120).0.stick_x < 0);
        s.stars = 16;
        assert_eq!(launch(&s, 120).0.stick_x, 0);
    }

    #[test]
    fn climb3f_targets_bits_and_gates_side_wings_and_floors() {
        assert_eq!(Climb3F.target_level(), Some(LEVEL_BITS as u16));
        assert_eq!(Climb3F.target_zone(), Some((LEVEL_BITS as u16, 1)));
        let mk = |pos: [f32; 3]| {
            let mut s = st(LEVEL_CASTLE, 2, pos, ACT_WALKING);
            s.stars = 118;
            s.save_flags = obrrt_core::layout::SAVE_FLAG_HAVE_KEY_2;
            s
        };
        // 3F 50-star door room (y=2253) -> eligible when climbing to 70-star BitS landing.
        assert!(Climb3F::applies(&mk([-240.0, 2253.0, 5400.0])));
        // Upper WMOTR exit ledge (y=2970) -> eligible to jump directly to 70-star BitS landing.
        assert!(Climb3F::applies(&mk([2396.0, 2970.0, 5886.0])));
        // Lower WMOTR east-wing approach (x=1707, y=2661) -> ineligible (side alcove, unreachable in 240f).
        assert!(!Climb3F::applies(&mk([1707.0, 2661.0, 6205.0])));
        // Lower RR west-wing approach (x=-2200, y=2600) -> ineligible.
        assert!(!Climb3F::applies(&mk([-2200.0, 2600.0, 5800.0])));
        // 2F floor (y=1203) and already at 70-star landing (y=3174) -> ineligible.
        assert!(!Climb3F::applies(&mk([-240.0, 1203.0, 5400.0])));
        assert!(!Climb3F::applies(&mk([-200.0, 3174.0, 3920.0])));
    }

    #[test]
    fn door50_blj_applies_at_103_stars_on_2f_stairs_and_guards_3f_and_side_wings() {
        let mk = |pos: [f32; 3], stars: i16| {
            let mut s = st(LEVEL_CASTLE, 2, pos, ACT_WALKING);
            s.stars = stars;
            s.save_flags = obrrt_core::layout::SAVE_FLAG_UNLOCKED_UPSTAIRS_DOOR;
            s
        };
        // 120-star V093 2F->3F stair BLJ start & upper stairs (stars == 103) -> eligible!
        let v093_start = mk([-260.0, 1203.0, 1729.0], 103);
        assert!(
            Door50Blj::applies(&v093_start),
            "Tech::Door50Blj must activate at stars=103 on the 2F->3F stairs"
        );
        assert!(
            Door50Blj::applies(&mk([-260.0, 2100.0, 4800.0], 103)),
            "Tech::Door50Blj must remain eligible on the upper 2F->3F stairs before z=4950"
        );
        // Classic 16-star 2F entry & approach still eligible.
        assert!(Door50Blj::applies(&mk([-946.0, 512.0, 2721.0], 16)));
        assert!(Door50Blj::applies(&mk([-650.0, 1203.0, 920.0], 103)));

        // Already in 3F (just past 50-star door or at Toad #3 z >= 7050): must NOT apply.
        let in_3f = mk([-240.0, 2253.0, 5400.0], 103);
        let at_toad3 = mk([-1500.0, 2253.0, 7157.0], 103);
        assert!(!Door50Blj::applies(&in_3f));
        assert!(!Door50Blj::applies(&at_toad3));

        // 120-star pre-Toad3 (stars >= 70 && !TOAD_STAR_3) selects Toad diagonal yaw=30933 & goal=[-1584, 2253, 7157],
        // whereas 16-star (stars < 50) and post-Toad3 (TOAD_STAR_3 set) preserve BitS yaw=32361 & goal=[-240, 2253, 5400]!
        let d50_toad = Door50Blj::for_state(&v093_start);
        assert!(d50_toad.toad_line);
        assert_eq!(d50_toad.target_yaw(), D50_YAW_TOAD);
        assert_eq!(d50_toad.target_goal(), D50_GOAL_TOAD);
        assert!(matches!(d50_toad.eta(&at_toad3, &v093_start, &mut Mem::default()), Eta::Done));
        // Landing at x=-240 (BitS center) in 3F is still finite (walking to Toad), NOT Done yet for Toad line:
        assert!(matches!(d50_toad.eta(&in_3f, &v093_start, &mut Mem::default()), Eta::Frames(_)));

        let s16 = mk([-946.0, 512.0, 2721.0], 16);
        let d50_16 = Door50Blj::for_state(&s16);
        assert!(!d50_16.toad_line);
        assert_eq!(d50_16.target_yaw(), D50_YAW);
        assert_eq!(d50_16.target_goal(), D50_GOAL);
        assert!(matches!(d50_16.eta(&in_3f, &s16, &mut Mem::default()), Eta::Done));

        let mut post_toad = v093_start.clone();
        post_toad.stars = 104;
        post_toad.save_flags |= obrrt_core::layout::SAVE_FLAG_COLLECTED_TOAD_STAR_3;
        let d50_post = Door50Blj::for_state(&post_toad);
        assert!(!d50_post.toad_line);
        assert_eq!(d50_post.target_yaw(), D50_YAW);
        assert_eq!(d50_post.target_goal(), D50_GOAL);
        assert!(matches!(d50_post.eta(&in_3f, &post_toad, &mut Mem::default()), Eta::Done));

        // 3F upper / Endless Stairs / BitS top: must NOT apply.
        assert!(!Door50Blj::applies(&mk([-210.0, 3174.0, 2450.0], 103)));
        assert!(!Door50Blj::applies(&mk([-230.0, 4813.0, -3000.0], 103)));

        // Deep 2F side wings (SL mirror room, WDW room, TTM/THI north wing): must NOT fire spuriously.
        assert!(!Door50Blj::applies(&mk([-2200.0, 1203.0, 1000.0], 103)));
        assert!(!Door50Blj::applies(&mk([2000.0, 1203.0, 1000.0], 103)));
        assert!(!Door50Blj::applies(&mk([-300.0, 1203.0, -500.0], 103)));

        // Active 103-star stair BLJ produces finite decreasing ETA as negative speed builds,
        // and Toad-yaw (30933) beats BitS-yaw (32361) on the Toad line!
        let mut blj_slow = v093_start.clone();
        blj_slow.pos = [-260.0, 1450.0, 2400.0];
        blj_slow.action = 0x0300_0888; // ACT_LONG_JUMP
        blj_slow.yaw = D50_YAW_TOAD as i16;
        blj_slow.forward_vel = -120.0;
        let mut blj_fast = blj_slow.clone();
        blj_fast.forward_vel = -500.0;
        let mut blj_bits_yaw = blj_fast.clone();
        blj_bits_yaw.yaw = D50_YAW as i16;
        let (Eta::Frames(e_slow), Eta::Frames(e_fast), Eta::Frames(e_wrong_yaw)) = (
            d50_toad.eta(&blj_slow, &v093_start, &mut Mem::default()),
            d50_toad.eta(&blj_fast, &v093_start, &mut Mem::default()),
            d50_toad.eta(&blj_bits_yaw, &v093_start, &mut Mem::default()),
        ) else {
            panic!("expected finite ETAs during 103-star 2F->3F stair BLJ");
        };
        assert!(e_fast < e_slow - 2.0, "faster BLJ ({e_fast:.2}) must beat slower BLJ ({e_slow:.2})");
        assert!(e_fast < e_wrong_yaw, "Toad yaw 30933 ({e_fast:.2}) must beat BitS yaw 32361 ({e_wrong_yaw:.2}) on Toad line");
    }
}

impl Objective for EndlessStairsBlj {
    fn dense_keep(&self) -> obrrt_core::DenseKeep {
        obrrt_core::DenseKeep::Every { n: 2, air: true }
    }
    fn kind(&self) -> &'static str { "Tech::EndlessStairsBlj" }
    fn key(&self) -> String { "Tech::EndlessStairsBlj".into() }
    fn target_level(&self) -> Option<u16> { Some(LEVEL_BITS as u16) }
    fn obj_weight(&self, b: &St) -> f64 { if Self::applies(b) { 35.0 } else { 0.0 } }
    fn base_criteria(&self, s: &St) -> bool { Self::applies(s) }
    fn ga_budget(&self) -> Option<GaBudget> {
        Some(GaBudget { population: 24, generations: 6, horizon: 220 })
    }
    fn precision(&self) -> Precision { Precision::Precise }
    fn kinship(&self) -> u32 { 10 }
    fn success_value(&self) -> f64 { 20.0 }
    fn eta(&self, s: &St, _start: &St, mem: &mut Mem) -> Eta {
        if s.level as u32 == LEVEL_BITS && s.alive() {
            return Eta::Done;
        }
        if s.level as u32 != LEVEL_CASTLE || s.area != 2 || !s.alive() {
            return Eta::Lost;
        }
        // A skip only needs to beat the stairs loop. On open stairs
        // continue through the runway until the actual pit warp.
        if at_bits_top(s) && s.stars < 70 {
            return Eta::Done;
        }
        if s.stars >= 70 && s.pos[1] >= 4600.0 && s.pos[2] < -1100.0 {
            return bits_entry_eta(s);
        }
        let sp = blj::chain_step(s, mem);
        if blj::long_jumping(s) {
            let end_z = if s.stars >= 70 { BITS_LIP_Z } else { -2500.0 };
            if let Some(q_eta) = qstep_clip_eta(s.pos[2] - end_z, s.yaw as i32, ENDLESS_YAW, s.forward_vel, ENDLESS_TARGET_FV) {
                let bonus = if sp >= 120.0 && s.pos[2] < 2600.0 { 0.0 } else { 12.0 };
                return Eta::Frames(q_eta + bonus + if s.stars >= 70 { 8.0 } else { 0.0 });
            }
        }
        let pre = pre_point(ENDLESS_START, ENDLESS_YAW, 40.0);
        Eta::Frames(blj::build_eta(s, Some(pre), ENDLESS_TARGET_FV) + 20.0)
    }
    fn pad_overlay(&self) -> Option<PadOverlay> {
        // Continuous Endless Stairs: spot=None so every backwards long jump presses A+Z immediately on the next step!
        let chain = blj::staged_overlay_custom(ENDLESS_START, ENDLESS_YAW, 40.0, None, ENDLESS_TARGET_FV, true);
        Some(PadOverlay::keyed(move |traj, played, genome| {
            if let Some(pad) = bits_release(traj.last().unwrap(), genome) {
                return (pad, true);
            }
            let (pad, key) = chain.pad_keyed(traj, played, genome);
            let s = traj.last().unwrap();
            // The initial slide sets yaw for the entire chain. Allow
            // one walking turn either side of downhill on open stairs.
            if s.stars >= 70 && s.action == super::hyperbuild::ACT_WALKING
                && pad.button == Z_TRIG && s.forward_vel >= 10.5
            {
                let yaw = ENDLESS_YAW + i32::from(genome.stick_x) * 16;
                let (x, y) = blj::stick_along(s, yaw);
                return (GamePad::new(Z_TRIG, x, y), true);
            }
            (pad, key)
        }))
    }
    fn steer_target(&self, s: &St) -> Option<[f32; 3]> {
        let pre = pre_point(ENDLESS_START, ENDLESS_YAW, 40.0);
        if !blj::long_jumping(s) && s.forward_vel > -100.0 && s.hdist(pre) > 80.0 {
            return Some(pre);
        }
        Some(blj::steer(s, BITS_WARP))
    }
    fn steer_button(&self, s: &St) -> u16 { blj::button(s) }
}
