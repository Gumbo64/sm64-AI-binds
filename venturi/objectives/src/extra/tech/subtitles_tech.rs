//! Subtitle-mined ABC & Engine-Exploit Techniques (`SUBTITLE_CLAIMS_AUDIT.md`):
//!
//! 1. **`Tech::StarDanceClip` (`stardanceclip`, Claim #7 / 2.4 — ABC Part 4 / WF Tower 0xA):**
//!    Mario cannot ledge-grab out of `ACT_FORWARD_ROLLOUT`, **but** touching a star switches
//!    Mario into `ACT_FALL_AFTER_STAR_GRAB` (`0x0000_1904`), which *does* allow ledge grabs
//!    (up to `+180u`), snapping Mario onto higher platforms with `0` A-presses.
//!
//! 2. **`Tech::TurnAroundAirWalk` (`turnairwalk`, Claim #12b / 2.9 — *Unopenable Door*):**
//!    In `act_turning_around()` (`mario_actions_moving.c`), leaving the ground sets `ACT_FREEFALL`,
//!    **then** completing the turn later in the same function overwrites Mario's action back to
//!    `ACT_WALKING` (`0x0400_0440`) — granting **1 frame of airborne `ACT_WALKING`** over a ledge/OOB!

use std::f32::consts::TAU;
use std::sync::Arc;

use obrrt_core::buttons::{A_BUTTON, B_BUTTON};
use obrrt_core::target::Point;
use obrrt_core::{DenseKeep, Eta, GaBudget, GamePad, Mem, Obj, Objective, PadOverlay, Precision, St};

const ACT_WALKING: u32 = 0x0400_0440;
const ACT_TURNING_AROUND: u32 = 0x0000_0443;
const ACT_FINISH_TURNING_AROUND: u32 = 0x0000_0444;
const ACT_DIVE: u32 = 0x0188_088A;
const ACT_DIVE_SLIDE: u32 = 0x0088_0456;
const ACT_FORWARD_ROLLOUT: u32 = 0x0100_08A6;
const ACT_LEDGE_GRAB: u32 = 0x0800_034B;
const ACT_FALL_AFTER_STAR_GRAB: u32 = 0x0000_1904;
const ACT_STAR_DANCE_EXIT: u32 = 0x0000_1302;
const ACT_STAR_DANCE_NO_EXIT: u32 = 0x0000_1307;

fn stick_toward(s: &St, target: [f32; 3]) -> (i8, i8) {
    let yaw = ((target[0] - s.pos[0]).atan2(target[2] - s.pos[2]) * 32768.0 / std::f32::consts::PI) as i32;
    stick_along_yaw(s, yaw)
}

fn stick_along_yaw(s: &St, yaw: i32) -> (i8, i8) {
    let rel = (yaw - s.cam_yaw as i32) as f32 * TAU / 65536.0;
    let raw = |v: f32| {
        if v.abs() < 0.5 {
            0
        } else {
            (v + 6.0 * v.signum()).round().clamp(-127.0, 127.0) as i8
        }
    };
    (raw(121.0 * rel.sin()), raw(-121.0 * rel.cos()))
}

/// `Tech::StarDanceClip`: rollout into a nearby airborne star beside an elevated ledge so
/// `ACT_FALL_AFTER_STAR_GRAB` enables ledge-grabbing onto the higher platform (`0xA` legal!).
pub struct StarDanceClip {
    zone: (u16, u8),
    star_pos: [f32; 3],
    target_y: f32,
}

impl Objective for StarDanceClip {
    fn dense_keep(&self) -> DenseKeep {
        DenseKeep::Every { n: 2, air: true }
    }

    fn kind(&self) -> &'static str {
        "Tech::StarDanceClip"
    }

    fn key(&self) -> String {
        format!(
            "stardanceclip:{}_{}:{},{},{}",
            self.zone.0,
            self.zone.1,
            (self.star_pos[0] / 250.0).floor() as i32,
            (self.star_pos[1] / 250.0).floor() as i32,
            (self.star_pos[2] / 250.0).floor() as i32,
        )
    }

    fn obj_weight(&self, _: &St) -> f64 {
        16.0
    }

    fn base_criteria(&self, s: &St) -> bool {
        s.zone() == self.zone
            && s.alive()
            && s.hdist(self.star_pos) <= 900.0
            && (s.pos[1] - self.star_pos[1]).abs() <= 350.0
    }

    fn steer_target(&self, s: &St) -> Option<[f32; 3]> {
        (s.zone() == self.zone).then_some(self.star_pos)
    }

    fn precision(&self) -> Precision {
        Precision::Precise
    }

    fn ga_budget(&self) -> Option<GaBudget> {
        Some(GaBudget { population: 24, generations: 6, horizon: 120 })
    }

    fn pad_overlay(&self) -> Option<PadOverlay> {
        let star_pos = self.star_pos;
        Some(PadOverlay::keyed(move |traj, _pads, g| {
            if let Some(s) = traj.last() {
                let (sx, sy) = stick_toward(s, star_pos);
                let hd = s.hdist(star_pos);
                if s.action == ACT_DIVE_SLIDE && hd <= 360.0 {
                    // Rollout (B is 0xA-legal, A also allowed if not forbidden by CLI mask)
                    return (GamePad::new(g.button | B_BUTTON, sx, sy), false);
                }
                if s.action == ACT_WALKING && s.forward_vel >= 29.0 && hd <= 450.0 && hd >= 120.0 {
                    return (GamePad::new(B_BUTTON, sx, sy), false);
                }
                if matches!(s.action, ACT_FALL_AFTER_STAR_GRAB | ACT_FORWARD_ROLLOUT | ACT_DIVE) {
                    return (GamePad::new(0, sx, sy), false);
                }
            }
            (g, false)
        }))
    }

    fn eta(&self, s: &St, start: &St, _mem: &mut Mem) -> Eta {
        if s.zone() != self.zone || !s.alive() {
            return Eta::Lost;
        }
        // Done: grabbed higher ledge or landed in star dance on higher floor!
        if (s.action == ACT_LEDGE_GRAB && s.pos[1] >= self.target_y - 30.0)
            || (matches!(s.action, ACT_STAR_DANCE_EXIT | ACT_STAR_DANCE_NO_EXIT)
                && s.floor_y >= self.target_y - 20.0)
            || (s.stars > start.stars && s.pos[1] >= self.target_y - 20.0)
        {
            return Eta::Done;
        }
        if s.action == ACT_FALL_AFTER_STAR_GRAB {
            let dy = (self.target_y - s.pos[1]).max(0.0);
            return Eta::Frames(3.0 + dy as f64 * 0.04);
        }
        let d = s.dist(self.star_pos);
        let boost = if matches!(s.action, ACT_DIVE | ACT_DIVE_SLIDE | ACT_FORWARD_ROLLOUT) {
            0.0
        } else {
            6.0
        };
        Eta::Frames((d / 32.0) as f64 + boost + 5.0)
    }
}

/// `Tech::TurnAroundAirWalk`: triggers `ACT_TURNING_AROUND` right at a drop/ledge edge so
/// `act_turning_around()` sets `ACT_FREEFALL` when stepping off ground and immediately
/// overwrites it to **1f midair `ACT_WALKING`** on turn completion (Unopenable Door exploit).
pub struct TurnAroundAirWalk {
    zone: (u16, u8),
    cell: [i32; 3],
    start_y: f32,
}

impl Objective for TurnAroundAirWalk {
    fn dense_keep(&self) -> DenseKeep {
        DenseKeep::Every { n: 1, air: true }
    }

    fn kind(&self) -> &'static str {
        "Tech::TurnAroundAirWalk"
    }

    fn key(&self) -> String {
        format!(
            "turnairwalk:{}_{}:{},{},{}",
            self.zone.0, self.zone.1, self.cell[0], self.cell[1], self.cell[2]
        )
    }

    fn obj_weight(&self, _: &St) -> f64 {
        10.0
    }

    fn base_criteria(&self, s: &St) -> bool {
        s.zone() == self.zone && s.alive() && s.controllable()
    }

    fn precision(&self) -> Precision {
        Precision::Precise
    }

    fn ga_budget(&self) -> Option<GaBudget> {
        Some(GaBudget { population: 24, generations: 6, horizon: 60 })
    }

    fn pad_overlay(&self) -> Option<PadOverlay> {
        Some(PadOverlay::keyed(move |traj, _pads, g| {
            if let Some(s) = traj.last() {
                if s.action == ACT_WALKING && s.forward_vel >= 16.0 {
                    // Sharp 180-deg stick reversal triggers ACT_TURNING_AROUND near ledge!
                    let (sx, sy) = stick_along_yaw(s, s.yaw as i32 + 0x8000);
                    if g.button & A_BUTTON == 0 {
                        return (GamePad::new(0, sx, sy), false);
                    }
                } else if matches!(s.action, ACT_TURNING_AROUND | ACT_FINISH_TURNING_AROUND) {
                    let (sx, sy) = stick_along_yaw(s, s.yaw as i32 + 0x8000);
                    return (GamePad::new(0, sx, sy), false);
                }
            }
            (g, false)
        }))
    }

    fn eta(&self, s: &St, _start: &St, _mem: &mut Mem) -> Eta {
        if s.zone() != self.zone || !s.alive() {
            return Eta::Lost;
        }
        // Success: airborne ACT_WALKING! Mario's y is strictly above floor_y while action == ACT_WALKING!
        if s.action == ACT_WALKING && s.pos[1] > s.floor_y + 1.0 {
            return Eta::Done;
        }
        if matches!(s.action, ACT_TURNING_AROUND | ACT_FINISH_TURNING_AROUND) {
            let edge_bonus = if s.pos[1] > s.floor_y + 0.5 { 1.0 } else { 4.0 };
            return Eta::Frames(edge_bonus);
        }
        let spd_pen = (16.0 - s.forward_vel).max(0.0) as f64 * 0.5;
        let dy_pen = (s.pos[1] - self.start_y).abs().min(200.0) as f64 * 0.02;
        Eta::Frames(12.0 + spd_pen + dy_pen)
    }
}

pub fn generate_star_dance_clip(b: &St, out: &mut Vec<Arc<dyn Objective>>) {
    if !b.alive() || !b.controllable() {
        return;
    }
    let Some(objs) = b.objects.as_ref() else { return };
    for o in objs.iter() {
        let name = obrrt_core::bhv_name(o.bhv).unwrap_or("");
        if !matches!(name, "bhvStar" | "bhvSpawnedStar" | "bhvSpawnedStarNoLevelExit") {
            continue;
        }
        let hd = b.hdist(o.pos);
        let dy = o.pos[1] - b.pos[1];
        if hd <= 700.0 && (30.0..=280.0).contains(&dy) {
            out.push(Arc::new(StarDanceClip {
                zone: b.zone(),
                star_pos: o.pos,
                target_y: o.pos[1] + 80.0,
            }));
            break;
        }
    }
}

pub fn generate_turn_air_walk(b: &St, out: &mut Vec<Arc<dyn Objective>>) {
    if !b.alive() || !b.controllable() {
        return;
    }
    if matches!(b.action, ACT_WALKING | ACT_TURNING_AROUND | ACT_FINISH_TURNING_AROUND)
        && b.forward_vel >= 14.0
    {
        let cell = [
            (b.pos[0] / 400.0).floor() as i32,
            (b.pos[1] / 400.0).floor() as i32,
            (b.pos[2] / 400.0).floor() as i32,
        ];
        out.push(Arc::new(TurnAroundAirWalk {
            zone: b.zone(),
            cell,
            start_y: b.pos[1],
        }));
    }
}

/// Quarter-step exact entry plan for Claim 2.9 ("Unopenable Door" Airborne `ACT_WALKING`).
#[derive(Clone, Copy, Debug, PartialEq)]
pub struct TurnAroundAirWalkPlan {
    /// Entry coordinate along the cliff-normal axis before starting `ACT_TURNING_AROUND`.
    pub entry_x: f32,
    /// Required `forwardVel` on turnaround entry (`> 0` before reversal).
    pub entry_fv: f32,
    /// Quarter-step `q ∈ 0..=3` of `perform_ground_step` on the `is_anim_at_end` frame
    /// that crosses `x_cliff` (unlocking all 4 sub-frame windows!).
    pub hit_q: u8,
    /// Total frames spent in `ACT_TURNING_AROUND` before `ACT_WALKING` triggers midair.
    pub frames: u32,
}

/// Claim 2.9 Quarter-Step Exact Inverse (`mario_actions_moving.c:971-1021`):
/// during `ACT_TURNING_AROUND`, Mario decelerates by `floor_decel` (`4.0 u/f` default)
/// while `fv >= 18.0`, then steps `MARIO_ANIM_TURNING_PART2` (`anim_len_part2` frames)
/// at `fv = 8.0` (or remaining decelerating speed) after `begin_walking_action(m, 8.0f, ...)`.
/// Enumerates quarter-step cliff crossings `q ∈ 0..=3` on the exact `is_anim_at_end` frame
/// so `perform_ground_step` sets `ACT_FREEFALL` and `begin_walking_action` immediately
/// overwrites `m->action` back to `ACT_WALKING` over the drop (`target_over_lip`).
pub fn solve_turnaround_airwalk_inverse(
    x_cliff: f32,
    target_over_lip: f32,
    anim_len_part2: u32,
    entry_fv: f32,
    floor_ny: f32,
    floor_decel: f32,
) -> Vec<TurnAroundAirWalkPlan> {
    let mut out = Vec::new();
    if entry_fv <= 0.0 || floor_ny <= 0.01 || anim_len_part2 == 0 {
        return out;
    }
    // Simulate forward from x=0 to measure total displacement up to the PART2 end frame,
    // then shift by (x_cliff + target_over_lip - x_at_q)!
    let mut fv = entry_fv;
    let mut x = 0.0f32;
    let mut part2_ticks = 0u32;
    let mut frames = 0u32;
    while part2_ticks < anim_len_part2 && frames < 120 {
        frames += 1;
        fv = (fv - floor_decel).max(0.0);
        let step = if fv == 0.0 { 8.0 } else { fv };
        let prev_x = x;
        if fv < 18.0 {
            part2_ticks += 1;
        }
        if part2_ticks == anim_len_part2 {
            // On the exact is_anim_at_end frame, any quarter-step q ∈ 0..=3 that crosses
            // x_cliff triggers GROUND_STEP_LEFT_GROUND -> airborne ACT_WALKING!
            for q in 0..4u8 {
                let x_at_q = prev_x + (q as f32 + 1.0) * 0.25 * step * floor_ny;
                let entry_x = x_cliff + target_over_lip - x_at_q;
                out.push(TurnAroundAirWalkPlan { entry_x, entry_fv, hit_q: q, frames });
            }
            break;
        }
        x += step * floor_ny;
    }
    out
}

/// Claim 1.11 (`capswitch.inc.c:29-50`): 6-frame Cap-Switch Textbox Skip reachability.
#[derive(Clone, Copy, Debug, PartialEq)]
pub struct CapSwitchSkipPlan {
    pub frames: u32,
    pub min_horiz_speed: f32,
    pub min_vy: f32,
    pub feasible_standard_move: bool,
}

/// Closed-form `<= max_frames` (`6f` default: `oTimer = 0..4` scale + frame 5 dialog gate)
/// switch-to-star reachability check for TotWC / CotMC / VCutM Cap-Switch Textbox Skip.
pub fn solve_cap_switch_skip_reachability(
    switch_pos: Point,
    star_pos: Point,
    star_grab_radius: f32,
    max_frames: u32,
) -> Option<CapSwitchSkipPlan> {
    if max_frames == 0 {
        return None;
    }
    let hd = ((star_pos[0] - switch_pos[0]).hypot(star_pos[2] - switch_pos[2]) - star_grab_radius).max(0.0);
    let dy = star_pos[1] - switch_pos[1];
    let t = max_frames as f32;
    let min_horiz_speed = hd / t;
    // y(t) = y0 + v0*t - 0.5 * 4 * t*(t-1)  =>  v0 >= (dy + 2*t*(t-1)) / t
    let min_vy = (dy + 2.0 * t * (t - 1.0)) / t;
    Some(CapSwitchSkipPlan {
        frames: max_frames,
        min_horiz_speed,
        min_vy,
        feasible_standard_move: min_horiz_speed <= 48.0 && min_vy <= 65.0,
    })
}

/// Claim 2.1 (`rendering_graph_node.c:927-981`): Behind Camera Anywhere (BCA) frustum result.
#[derive(Clone, Copy, Debug, PartialEq)]
pub struct BcaFrustumTarget {
    pub culled: bool,
    /// Camera-space forward depth (`< -100 + r` and `> -20000 - r` to be in view).
    pub z_cam: f32,
    /// Camera-space horizontal offset from center.
    pub x_cam: f32,
    /// Horizontal half-frustum edge `-z_cam * tan(halfFov)` at `z_cam`.
    pub h_screen_edge: f32,
    /// Nearest world position guaranteed to fail `obj_is_in_view` (behind camera plane).
    pub nearest_offscreen_pos: Point,
}

/// Exact `obj_is_in_view` frustum inverse (`rendering_graph_node.c:942-980`):
/// checks whether `mario_pos` is culled (so `geo_process_held_object` never fires and
/// HOLP stays preserved!) and returns the nearest behind-camera off-screen target.
pub fn solve_bca_behind_camera(
    cam_pos: Point,
    cam_focus: Point,
    culling_radius: f32,
    mario_pos: Point,
) -> BcaFrustumTarget {
    let fwd_raw = [
        cam_focus[0] - cam_pos[0],
        cam_focus[1] - cam_pos[1],
        cam_focus[2] - cam_pos[2],
    ];
    let flen = (fwd_raw[0] * fwd_raw[0] + fwd_raw[1] * fwd_raw[1] + fwd_raw[2] * fwd_raw[2]).sqrt().max(1e-6);
    let fwd = [fwd_raw[0] / flen, fwd_raw[1] / flen, fwd_raw[2] / flen];
    // Camera right vector = normalize(cross(fwd, up))
    let rx = -fwd[2];
    let rz = fwd[0];
    let rlen = rx.hypot(rz).max(1e-6);
    let right = [rx / rlen, 0.0, rz / rlen];

    let rel = [mario_pos[0] - cam_pos[0], mario_pos[1] - cam_pos[1], mario_pos[2] - cam_pos[2]];
    let depth = rel[0] * fwd[0] + rel[1] * fwd[1] + rel[2] * fwd[2];
    // OpenGL/N64 camera space: -Z is forward, so matrix[3][2] = -depth.
    let z_cam = -depth;
    let x_cam = rel[0] * right[0] + rel[2] * right[2];

    // halfFov = ((45/2 + 1) * 32768 / 180 + 0.5) = 4278 (s16), tan(23.5 deg) ~ 0.4348
    let half_fov_rad = (45.0f32 / 2.0 + 1.0) * std::f32::consts::PI / 180.0;
    let h_screen_edge = -z_cam * half_fov_rad.tan();
    let culled = z_cam > -100.0 + culling_radius
        || z_cam < -20000.0 - culling_radius
        || x_cam > h_screen_edge + culling_radius
        || x_cam < -h_screen_edge - culling_radius;

    // Nearest point behind the near-clip threshold (depth <= 100 - culling_radius - 5).
    let target_depth = 100.0 - culling_radius - 5.0;
    let nearest_offscreen_pos = if culled {
        mario_pos
    } else {
        [
            cam_pos[0] + fwd[0] * target_depth + right[0] * x_cam,
            mario_pos[1],
            cam_pos[2] + fwd[2] * target_depth + right[2] * x_cam,
        ]
    };
    BcaFrustumTarget { culled, z_cam, x_cam, h_screen_edge, nearest_offscreen_pos }
}

/// Claim 3.3 (`obj_behaviors_2.c:572-583`, `interaction.c:306`):
/// forward Transport Cloning lateral midpoint after `hops` steps (`factor = pusher_r / (clone_r + pusher_r)`):
/// `P_k = P_pusher + (HOLP - P_pusher) * factor^k` (`0.5^k` when `clone_r == pusher_r`).
pub fn transport_clone_forward(
    holp_xz: [f32; 2],
    pusher_xz: [f32; 2],
    clone_r: f32,
    pusher_r: f32,
    hops: u32,
) -> [f32; 2] {
    let factor = (pusher_r / (clone_r + pusher_r).max(1e-6)).powi(hops as i32);
    [
        pusher_xz[0] + (holp_xz[0] - pusher_xz[0]) * factor,
        pusher_xz[1] + (holp_xz[1] - pusher_xz[1]) * factor,
    ]
}

/// Claim 3.3 Closed-Form Inverse: given desired `goal_xz`, `pusher_xz`, and `hops`,
/// solves `P_k = P_pusher + (HOLP - P_pusher) * factor^k` for the exact required `HOLP`.
pub fn solve_transport_clone_inverse(
    goal_xz: [f32; 2],
    pusher_xz: [f32; 2],
    clone_r: f32,
    pusher_r: f32,
    hops: u32,
) -> [f32; 2] {
    let factor = (pusher_r / (clone_r + pusher_r).max(1e-6)).powi(hops as i32);
    let inv = if factor.abs() > 1e-12 { 1.0 / factor } else { 0.0 };
    [
        pusher_xz[0] + (goal_xz[0] - pusher_xz[0]) * inv,
        pusher_xz[1] + (goal_xz[1] - pusher_xz[1]) * inv,
    ]
}

/// Minimum hop count `k >= 1` for a given `HOLP` to pull within `goal_radius` of `pusher_xz`.
pub fn min_hops_for_transport_clone(
    holp_xz: [f32; 2],
    pusher_xz: [f32; 2],
    clone_r: f32,
    pusher_r: f32,
    goal_radius: f32,
) -> Option<u32> {
    let dist = (holp_xz[0] - pusher_xz[0]).hypot(holp_xz[1] - pusher_xz[1]);
    let factor = pusher_r / (clone_r + pusher_r).max(1e-6);
    if !(0.0 < factor && factor < 1.0) || goal_radius <= 0.0 {
        return None;
    }
    if dist <= goal_radius {
        return Some(0);
    }
    Some(((goal_radius / dist).ln() / factor.ln()).ceil().max(1.0) as u32)
}

/// Claim 3.6 (`goomba.inc.c:36-40, 114-125, 143-150`, `object_constants.h:611-615`):
/// exact Goomba population breakdown across SM64.
pub const GOOMBA_MEDIUM_SINGLETONS: usize = 23;
pub const GOOMBA_TINY_SINGLETONS: usize = 10;
pub const GOOMBA_HUGE_SINGLETONS: usize = 8;
pub const GOOMBA_TRIPLET_SPAWNERS: usize = 11;
pub const GOOMBA_TRIPLET_MEMBERS: usize = 33;

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum GoombaSize {
    Regular,
    Huge,
    Tiny,
}

/// Extracts `oGoombaSize` from `oBehParams2ndByte & GOOMBA_BP_SIZE_MASK` (`0x03`).
pub fn goomba_size(o: &Obj) -> Option<GoombaSize> {
    if obrrt_core::bhv_name(o.bhv) != Some("bhvGoomba") {
        return None;
    }
    match (o.beh_params >> 16) & 0x03 {
        0 => Some(GoombaSize::Regular),
        1 => Some(GoombaSize::Huge),
        2 => Some(GoombaSize::Tiny),
        _ => None,
    }
}

/// Claim 3.6 Singleton Filter (`goomba.inc.c:95, 143`): returns `true` iff `o` is a
/// singleton `bhvGoomba` (`(oBehParams2ndByte & GOOMBA_BP_TRIPLET_FLAG_MASK) == 0`,
/// where `GOOMBA_BP_TRIPLET_FLAG_MASK = 0xFC`).
pub fn is_singleton_goomba(o: &Obj) -> bool {
    goomba_size(o).is_some() && (((o.beh_params >> 16) & 0xFC) == 0)
}

/// Claim 3.6 Lava Check (`obj_behaviors_2.c:685, 708`, `object_helpers.c:1765`):
/// Goombas die immediately whenever `floor->type == SURFACE_BURNING` (`0x0001`),
/// regardless of height *above* the lava!
pub fn is_goomba_above_lava_death(o: &Obj, floor_type: i16) -> bool {
    goomba_size(o).is_some() && floor_type == 0x0001
}

/// Claim 3.6 Two-Goomba Global Escort filter: two distinct singleton Goombas can
/// collide and reset each other's turn-back timers (`obj_resolve_object_collisions`)
/// without triplet unloading interference.
pub fn two_goomba_escort_feasible(a: &Obj, b: &Obj) -> bool {
    a.slot != b.slot && is_singleton_goomba(a) && is_singleton_goomba(b)
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::extra::tech::testkit::{obj, st, with};
    use obrrt_core::layout::LEVEL_WF;

    #[test]
    fn star_dance_clip_generates_near_elevated_star_and_finishes_on_ledge_grab() {
        let s0 = with(
            st(LEVEL_WF, 1, [0.0, 100.0, 0.0], ACT_WALKING),
            vec![obj("bhvSpawnedStar", 10, [200.0, 220.0, 0.0], 0, 0)],
        );
        let mut out = Vec::new();
        generate_star_dance_clip(&s0, &mut out);
        assert_eq!(out.len(), 1);
        assert_eq!(out[0].kind(), "Tech::StarDanceClip");
        let mut mem = Mem::default();
        let mut s_done = s0.clone();
        s_done.action = ACT_LEDGE_GRAB;
        s_done.pos[1] = 285.0;
        assert!(matches!(out[0].eta(&s_done, &s0, &mut mem), Eta::Done));
    }

    #[test]
    fn turnaround_air_walk_detects_midair_act_walking() {
        let mut s0 = st(LEVEL_WF, 1, [0.0, 100.0, 0.0], ACT_WALKING);
        s0.forward_vel = 24.0;
        let mut out = Vec::new();
        generate_turn_air_walk(&s0, &mut out);
        assert_eq!(out.len(), 1);
        assert_eq!(out[0].kind(), "Tech::TurnAroundAirWalk");
        let mut mem = Mem::default();
        let mut s_air = s0.clone();
        s_air.action = ACT_WALKING;
        s_air.pos[1] = 100.0;
        s_air.floor_y = 0.0;
        assert!(matches!(out[0].eta(&s_air, &s0, &mut mem), Eta::Done));
    }

    #[test]
    fn wave2_inverse_solvers_turnaround_capskip_bca_clone_and_goomba() {
        // 1. Turnaround Airborne ACT_WALKING inverse (q=0..3 unlocked!).
        let plans = solve_turnaround_airwalk_inverse(100.0, 1.0, 12, 24.0, 0.99, 4.0);
        assert!(!plans.is_empty(), "must find quarter-step turnaround airwalk windows");
        assert!(plans.iter().any(|p| p.hit_q <= 3));

        // 2. 6-frame Cap-Switch Textbox Skip reachability.
        let ok = solve_cap_switch_skip_reachability([0.0, 0.0, 0.0], [180.0, 40.0, 0.0], 80.0, 6)
            .expect("180u in 6f (30 u/f) should be reachable");
        assert!(ok.min_horiz_speed <= 30.5 && ok.frames <= 6);
        assert!(solve_cap_switch_skip_reachability([0.0, 0.0, 0.0], [500.0, 0.0, 0.0], 40.0, 6).unwrap().min_horiz_speed > 60.0);

        // 3. BCA Frustum-Behind check (rendering_graph_node.c:927-981).
        let behind = solve_bca_behind_camera([0.0, 100.0, 0.0], [0.0, 100.0, 1000.0], 300.0, [0.0, 100.0, -250.0]);
        assert!(behind.culled, "Mario behind camera (z_cam > -100 + 300 = +200) must be culled: {behind:?}");
        let in_front = solve_bca_behind_camera([0.0, 100.0, 0.0], [0.0, 100.0, 1000.0], 300.0, [0.0, 100.0, 600.0]);
        assert!(!in_front.culled);
        let recheck = solve_bca_behind_camera([0.0, 100.0, 0.0], [0.0, 100.0, 1000.0], 300.0, in_front.nearest_offscreen_pos);
        assert!(recheck.culled, "nearest_offscreen_pos must be culled: {recheck:?}");

        // 4. Transport Cloning Midpoint Inverse (1/2, 1/4, 1/8...).
        let holp = solve_transport_clone_inverse([100.0, 0.0], [0.0, 0.0], 72.0, 72.0, 3);
        assert!((holp[0] - 800.0).abs() < 1e-3, "800 / 2^3 = 100, got {holp:?}");
        let fwd = transport_clone_forward(holp, [0.0, 0.0], 72.0, 72.0, 3);
        assert!((fwd[0] - 100.0).abs() < 1e-3);
        assert_eq!(min_hops_for_transport_clone([800.0, 0.0], [0.0, 0.0], 72.0, 72.0, 105.0), Some(3));

        // 5. Goomba Singleton Filter & Lava Death Check (Claim 3.6).
        let mut g_single = obj("bhvGoomba", 1, [0.0; 3], 0, 0);
        g_single.beh_params = 0x0000_0000; // Regular singleton (bits 0xFC == 0)
        let mut g_triplet = obj("bhvGoomba", 2, [0.0; 3], 0, 0);
        g_triplet.beh_params = 0x0004_0000; // 2ndByte = 0x04 -> Triplet Goomba!
        let mut g_huge = obj("bhvGoomba", 3, [50.0, 0.0, 0.0], 0, 0);
        g_huge.beh_params = 0x0001_0000; // 2ndByte = 0x01 -> Huge singleton!
        assert!(is_singleton_goomba(&g_single));
        assert!(!is_singleton_goomba(&g_triplet));
        assert_eq!(goomba_size(&g_huge), Some(GoombaSize::Huge));
        assert!(two_goomba_escort_feasible(&g_single, &g_huge));
        assert!(!two_goomba_escort_feasible(&g_single, &g_triplet));
        assert!(is_goomba_above_lava_death(&g_single, 0x0001));
    }
}
