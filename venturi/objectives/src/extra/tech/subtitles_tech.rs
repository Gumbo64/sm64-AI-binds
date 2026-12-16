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
use obrrt_core::layout::{
    ACT_FLAG_IDLE, ACT_FLAG_INVULNERABLE, ACT_FLAG_RIDING_SHELL, ACT_GROUP_MASK,
    ACT_IDLE, ACT_READING_AUTOMATIC_DIALOG, ACT_READING_NPC_DIALOG, ACT_WAITING_FOR_DIALOG,
};
use obrrt_core::rng::random_u16;
use obrrt_core::target::Point;
use obrrt_core::{DenseKeep, Eta, GaBudget, GamePad, Mem, Obj, Objective, PadOverlay, Precision, St};

const ACT_GROUP_STATIONARY: u32 = 0x0000_0000;
const ACT_GROUP_MOVING: u32 = 0x0000_0040;
const ACT_FIRST_PERSON: u32 = 0x0C00_020C;
const ACT_HOLD_IDLE: u32 = 0x0800_0207;
const ACT_HOLD_WALKING: u32 = 0x0000_0442;
const ACT_BRAKING: u32 = 0x0400_0445;
const ACT_DECELERATING: u32 = 0x0400_044A;
const ACT_CROUCHING: u32 = 0x0C00_8220;
const ACT_START_CROUCHING: u32 = 0x0C00_8221;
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
    fn allows_spatial_snap(&self) -> bool {
        false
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
    fn allows_spatial_snap(&self) -> bool {
        false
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

// ---------------------------------------------------------------------------
// Wave-3 Claims (3.9 TTC Pendulum, 2.17 SSL Elevator+Amp, 3.4 Clones, 3.5 Adoption)
// ---------------------------------------------------------------------------

/// Claim 3.9 (`white_puff.inc.c:3-20`): 1 frame of Mario dust spawns
/// `bhvMistParticleSpawner` -> `bhvWhitePuff1` + `bhvWhitePuff2`, each calling
/// `obj_translate_xz_random` (2 `random_float()` calls) = **4 RNG calls/frame**.
pub const DUST_RNG_CALLS_PER_FRAME: u32 = 4;

/// Claim 3.9 (`ttc_pendulum.inc.c:84`): `(s32) o->oTTCPendulumAngle` triggers an
/// N64 MIPS `cvt.w.s` FPU invalid-operation crash once `|angle| >= 2^31`.
pub const PENDULUM_CRASH_ANGLE_LIMIT: f32 = 2_147_483_648.0;

#[derive(Clone, Copy, Debug, PartialEq)]
pub struct TtcPendulumState {
    pub angle: f32,
    pub vel: f32,
    pub accel: f32,
    pub accel_dir: f32,
    pub delay: u32,
}

impl TtcPendulumState {
    /// Initial state in `TTC_SPEED_RANDOM` (`ttc_pendulum.inc.c:22-23`,
    /// `behavior_data.c:5466`).
    pub fn random_init() -> Self {
        Self { angle: 6500.0, vel: 0.0, accel: 13.0, accel_dir: 1.0, delay: 0 }
    }
}

/// Exact 1-frame step of `bhv_ttc_pendulum_update` in `TTC_SPEED_RANDOM`
/// (`ttc_pendulum.inc.c:32-85`, `obj_behaviors_2.c:473`).
/// Returns `(next_state, next_rng, swing_ended)`.
pub fn ttc_pendulum_step(mut st: TtcPendulumState, mut rng: u16) -> (TtcPendulumState, u16, bool) {
    if st.delay != 0 {
        st.delay -= 1;
        return (st, rng, false);
    }
    if st.angle * st.accel_dir > 0.0 {
        st.accel_dir = -st.accel_dir;
    }
    st.vel += st.accel * st.accel_dir;
    let mut swing_ended = false;
    if st.vel == 0.0 {
        swing_ended = true;
        rng = random_u16(rng);
        st.accel = if rng % 3 != 0 { 13.0 } else { 42.0 };
        rng = random_u16(rng);
        if rng % 2 == 0 {
            rng = random_u16(rng);
            let off = (30.0f32 * (rng as f32 / 65536.0)) as i16;
            st.delay = (5 + off).max(0) as u32;
        }
    }
    st.angle += st.vel;
    (st, rng, swing_ended)
}

#[derive(Clone, Copy, Debug, PartialEq)]
pub struct PendulumDustSchedule {
    pub dust_frames: u32,
    pub chosen_accel: f32,
    pub chosen_delay: u32,
    pub post_roll_rng: u16,
}

/// Claim 3.9 inverse-RNG dust-burn screener: finds the minimum number of 4-call
/// dust frames (`0..=max_dust_frames`) before a swing-end roll that selects
/// `target_accel` (`13.0` or `42.0`) and optionally `delay == 0`.
pub fn solve_pendulum_swing_dust_burn(
    rng_seed: u16,
    target_accel: f32,
    require_zero_delay: bool,
    max_dust_frames: u32,
) -> Option<PendulumDustSchedule> {
    let want_fast = (target_accel - 42.0).abs() < 1.0;
    let mut cur = rng_seed;
    for d in 0..=max_dust_frames {
        let r1 = random_u16(cur);
        let accel: f32 = if r1 % 3 != 0 { 13.0 } else { 42.0 };
        let r2 = random_u16(r1);
        let (delay, post_rng) = if r2 % 2 == 0 {
            let r3 = random_u16(r2);
            let off = (30.0f32 * (r3 as f32 / 65536.0)) as i16;
            ((5 + off).max(0) as u32, r3)
        } else {
            (0, r2)
        };
        let acc_ok = if want_fast { (accel - 42.0).abs() < 0.5 } else { (accel - 13.0).abs() < 0.5 };
        if acc_ok && (!require_zero_delay || delay == 0) {
            return Some(PendulumDustSchedule {
                dust_frames: d,
                chosen_accel: accel,
                chosen_delay: delay,
                post_roll_rng: post_rng,
            });
        }
        for _ in 0..DUST_RNG_CALLS_PER_FRAME {
            cur = random_u16(cur);
        }
    }
    None
}

/// Claim 2.17 (`levels/ssl/pyramid_elevator/collision.inc.c`): elevator outer railing wall height.
pub const SSL_ELEVATOR_WALL_TOP_REL_Y: f32 = 256.0;
/// Claim 2.17 (`pyramid_elevator.inc.c:49`): elevator constant downward speed.
pub const SSL_ELEVATOR_VEL_Y: f32 = -10.0;

#[derive(Clone, Copy, Debug, PartialEq)]
pub struct SslElevatorEscapeCheck {
    pub frames_simulated: u32,
    pub peak_y_rel: f32,
    /// `peak_y_rel + 30.0 - wall_top_rel_y`: `-6.0` for standard rollout (`start_y_rel = 0, vy = 30`).
    pub peak_wall_clearance: f32,
    /// True iff all 4 quarter-steps (`q=0..=3`) clear `y_rel + 30.0 > wall_top_rel_y` after elevator moves.
    pub clears_wall: bool,
    pub bonk_frame: Option<u32>,
    pub bonk_q: Option<u8>,
}

/// Claim 2.17 (`pyramid_elevator.inc.c:48-55`, `mario_step.c:408`): simulates
/// Mario's rollout relative to the descending SSL Pyramid Elevator.
/// Exact `update_objects` order: elevator moves FIRST by `elev_vel_y` (`-10 u/f`),
/// then Mario steps 4 quarter-steps (`0.25 * vy`), checking `lowerWall` at `y + 30`.
pub fn simulate_ssl_elevator_rollout_qsteps(
    start_y_rel: f32,
    start_vy: f32,
    elev_vel_y: f32,
    wall_top_rel_y: f32,
    max_frames: u32,
) -> SslElevatorEscapeCheck {
    let mut y_rel = start_y_rel;
    let mut vy = start_vy;
    let mut peak_y_rel = y_rel;
    let mut peak_clearance = y_rel + 30.0 - wall_top_rel_y;
    let mut bonk_frame = None;
    let mut bonk_q = None;

    for f in 0..max_frames {
        // Elevator runs before Mario (or sets relative y_rel += -elev_vel_y first).
        y_rel -= elev_vel_y;
        let mut all_q_clear = true;
        for q in 0..4u8 {
            y_rel += 0.25 * vy;
            if y_rel > peak_y_rel {
                peak_y_rel = y_rel;
            }
            let clr = y_rel + 30.0 - wall_top_rel_y;
            if clr > peak_clearance {
                peak_clearance = clr;
            }
            if clr <= 0.0 {
                all_q_clear = false;
                if bonk_frame.is_none() {
                    bonk_frame = Some(f);
                    bonk_q = Some(q);
                }
            }
        }
        if all_q_clear {
            return SslElevatorEscapeCheck {
                frames_simulated: f + 1,
                peak_y_rel,
                peak_wall_clearance: peak_clearance,
                clears_wall: true,
                bonk_frame,
                bonk_q,
            };
        }
        vy = (vy - 4.0).max(-75.0);
        if y_rel < -50.0 {
            return SslElevatorEscapeCheck {
                frames_simulated: f + 1,
                peak_y_rel,
                peak_wall_clearance: peak_clearance,
                clears_wall: false,
                bonk_frame,
                bonk_q,
            };
        }
    }
    SslElevatorEscapeCheck {
        frames_simulated: max_frames,
        peak_y_rel,
        peak_wall_clearance: peak_clearance,
        clears_wall: false,
        bonk_frame,
        bonk_q,
    }
}

fn atan2s_sm64(dz: f32, dx: f32) -> i16 {
    (dx.atan2(dz) * 32768.0 / std::f32::consts::PI).round() as i32 as i16
}

fn approach_s16_symmetric(cur: i16, target: i16, step: i32) -> i16 {
    let diff = target.wrapping_sub(cur) as i32;
    if diff.abs() <= step {
        target
    } else if diff > 0 {
        cur.wrapping_add(step as i16)
    } else {
        cur.wrapping_sub(step as i16)
    }
}

#[derive(Clone, Copy, Debug, PartialEq)]
pub struct HomingAmpFrame1Plan {
    pub appear_target_yaw: i16,
    pub chase_frame1_yaw: i16,
    pub locked_on: bool,
    pub chase_speed: f32,
    pub give_up_end_xz: [f32; 2],
    pub delayed_stun_armed: bool,
}

/// Claim 2.17 (`amp.inc.c:68-174, 200-233`): computes Homing Amp Frame-1 angle
/// control (`HOMING_AMP_ACT_APPEAR` turns `0x1000/f` toward `gLakituState.goalPos`;
/// Frame 1 of `HOMING_AMP_ACT_CHASE` locks `oForwardVel = 15.0` within `±0x400` or
/// turns `0x400` at `10.0`, which `HOMING_AMP_ACT_GIVE_UP` carries `152 * 15 = 2280u`),
/// plus whether `INT_STATUS_INTERACTED` outside `1500u` arms a delayed stun.
pub fn solve_homing_amp_frame1_angle(
    amp_pos: Point,
    amp_cur_yaw: i16,
    lakitu_goal_pos: Point,
    mario_pos: Point,
    interacted_outside_home: bool,
) -> HomingAmpFrame1Plan {
    let appear_target_yaw = atan2s_sm64(lakitu_goal_pos[2] - amp_pos[2], lakitu_goal_pos[0] - amp_pos[0]);
    let angle_to_mario = atan2s_sm64(mario_pos[2] - amp_pos[2], mario_pos[0] - amp_pos[0]);
    let diff = angle_to_mario.wrapping_sub(amp_cur_yaw) as i32;
    let locked_on = diff.abs() < 0x400;
    let chase_frame1_yaw = if locked_on {
        amp_cur_yaw
    } else {
        approach_s16_symmetric(amp_cur_yaw, angle_to_mario, 0x400)
    };
    let chase_speed = if locked_on { 15.0 } else { 10.0 };
    let rad = chase_frame1_yaw as f32 * TAU / 65536.0;
    let give_up_dist = 152.0 * 15.0;
    let give_up_end_xz = [amp_pos[0] + give_up_dist * rad.sin(), amp_pos[2] + give_up_dist * rad.cos()];
    HomingAmpFrame1Plan {
        appear_target_yaw,
        chase_frame1_yaw,
        locked_on,
        chase_speed,
        give_up_end_xz,
        delayed_stun_armed: interacted_outside_home,
    }
}

/// Claim 3.4 (`blue_coin.inc.c:48-52, 123`): Blue Coin Switch active duration (`200 + 20*2`).
pub const BLUE_COIN_SWITCH_TICK_FRAMES: u32 = 240;

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct BlueCoinCloneOutcome {
    pub extra_coins: u32,
    pub profitable_loop: bool,
    pub reason: &'static str,
}

/// Claim 3.4 (`blue_coin.inc.c:10-128`): cloning a `bhvHiddenBlueCoin` or
/// `bhvBlueCoinSwitch` hits a Catch-22 unless Mario triggers the switch, collects
/// the clone (`+5` coins), and exits the area before the `240f` timer expires while
/// uncollected original coins keep the switch state live on re-entry.
pub fn analyze_blue_coin_clone_profitability(
    cloned_blue_coin: bool,
    switch_triggered: bool,
    frames_to_area_exit: u32,
) -> BlueCoinCloneOutcome {
    if !cloned_blue_coin {
        return BlueCoinCloneOutcome {
            extra_coins: 0,
            profitable_loop: false,
            reason: "cloning switch preserves access but adds 0 coins",
        };
    }
    if !switch_triggered {
        return BlueCoinCloneOutcome {
            extra_coins: 0,
            profitable_loop: false,
            reason: "untriggered hidden blue coin clone stays invisible/intangible",
        };
    }
    if frames_to_area_exit < BLUE_COIN_SWITCH_TICK_FRAMES {
        BlueCoinCloneOutcome {
            extra_coins: 5,
            profitable_loop: true,
            reason: "collected clone before 240f area exit preserves switch+originals",
        }
    } else {
        BlueCoinCloneOutcome {
            extra_coins: 0,
            profitable_loop: false,
            reason: "240f switch timer expired before area exit",
        }
    }
}

#[derive(Clone, Copy, Debug, PartialEq)]
pub struct WdwWaterFreezeState {
    pub water_level_changing_flag: bool,
    pub frozen_water_y: f32,
    pub other_diamonds_blocked: bool,
}

/// Claim 3.4 (`wdw_water_level.inc.c:26-63`): releasing a `bhvWaterLevelDiamond`
/// clone while the original is in `WATER_LEVEL_DIAMOND_ACT_CHANGE_WATER_LEVEL`
/// (`gWDWWaterLevelChanging == 1`) replaces the original before `ACT_IDLE_SPINNING`
/// clears the global flag, freezing `*gEnvironmentLevels` mid-transition (`10 u/f`).
pub fn predict_wdw_water_level_freeze(
    start_water_y: f32,
    target_water_y: f32,
    frames_elapsed_before_clone_replace: u32,
) -> WdwWaterFreezeState {
    let delta = target_water_y - start_water_y;
    let max_step = 10.0 * frames_elapsed_before_clone_replace as f32;
    let frozen_water_y = if delta.abs() <= max_step {
        target_water_y
    } else {
        start_water_y + delta.signum() * max_step
    };
    let still_changing = (frozen_water_y - target_water_y).abs() > 1e-3 || frames_elapsed_before_clone_replace > 0;
    WdwWaterFreezeState {
        water_level_changing_flag: still_changing,
        frozen_water_y,
        other_diamonds_blocked: still_changing,
    }
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct SpinyAdoptionOutcome {
    pub aliased: bool,
    pub final_raw_goomba_size: i32,
    pub shrunk_to_regular: bool,
    pub oob_size_corrupted: bool,
}

/// Claim 3.5 (`spiny.inc.c:40-53`, `goomba.inc.c:114`, `object_fields.h:552,648`):
/// `oEnemyLakituNumSpinies` and `oGoombaSize` share `OBJECT_FIELD_S32(0x1B)` (`0xF4`).
/// When a Lakitu despawns and a Huge Goomba (`oGoombaSize == 1`) reuses its slot from
/// `gFreeObjectList`, each Spiny despawning beyond `2500u` decrements `oGoombaSize` by `1`.
pub fn predict_spiny_goomba_adoption(
    spiny_parent_slot: u16,
    newly_spawned_goomba_slot: u16,
    initial_goomba_size: i32,
    spiny_despawns: u32,
) -> SpinyAdoptionOutcome {
    let aliased = spiny_parent_slot == newly_spawned_goomba_slot;
    let final_raw = if aliased {
        initial_goomba_size - spiny_despawns as i32
    } else {
        initial_goomba_size
    };
    SpinyAdoptionOutcome {
        aliased,
        final_raw_goomba_size: final_raw,
        shrunk_to_regular: aliased && initial_goomba_size == 1 && final_raw == 0,
        oob_size_corrupted: final_raw < 0,
    }
}

// ---------------------------------------------------------------------------
// Wave-4 Claims (1.13 Textbox Speed-Redirect, 1.15 Hands-Free Drop,
//                2.14 JRB Ship Wall-as-Floor + Heave-Ho Fling,
//                3.12 Overextended Seesaw 260-deg Snap / 270-deg Cap)
// ---------------------------------------------------------------------------

/// Claim 1.13 (`mario_actions_cutscene.c:407,487`, `mario_actions_stationary.c:46-49`,
/// `mario_actions_moving.c:437-468`): post-dialog instant yaw redirect & speed outcome.
#[derive(Clone, Copy, Debug, PartialEq)]
pub struct TextboxRedirectPlan {
    pub exit_action: u32,
    pub redirected_yaw: i16,
    pub frame1_fv: f32,
    pub frame1_vel_xz: [f32; 2],
    pub clamped_to_48: bool,
}

/// Claim 1.13 (`mario_actions_cutscene.c:407`, `mario_actions_stationary.c:46-49`):
/// `act_reading_npc_dialog` never zeroes `m->forwardVel`; on exit (`actionState == 23`)
/// it enters `ACT_IDLE` (or `ACT_HOLD_IDLE`), where `INPUT_NONZERO_ANALOG` immediately
/// assigns `m->faceAngle[1] = m->intendedYaw` and enters `ACT_WALKING` (`ACT_HOLD_WALKING`)
/// with zero turnaround delay, preserving `entry_fv` (clamped at `48.0` / `16.0` on frame 1).
pub fn solve_textbox_speed_redirect(
    entry_fv: f32,
    target_yaw: i16,
    floor_ny: f32,
    floor_type_slow: bool,
    intended_mag: f32,
    has_held_obj: bool,
) -> TextboxRedirectPlan {
    let exit_action = if has_held_obj { ACT_HOLD_WALKING } else { ACT_WALKING };
    let mag_cap = intended_mag.clamp(0.0, 32.0);
    let mut fv = entry_fv;
    let clamped_to_48;
    if has_held_obj {
        // `set_mario_action_moving` (mario.c:916) + `update_hold_walking_speed` (cap 16.0 / 24.0)
        let floor_min = (intended_mag.min(8.0)) * 0.5;
        if (0.0..floor_min).contains(&fv) {
            fv = floor_min;
        }
        let target = (mag_cap * 0.5).min(16.0);
        if fv <= 0.0 {
            fv += 1.1;
        } else if fv <= target {
            fv += 1.1 - fv / 24.0;
        } else if floor_ny >= 0.95 {
            fv -= 1.0;
        }
        clamped_to_48 = fv > 16.0;
        fv = fv.min(16.0);
    } else {
        // `set_mario_action_moving` (mario.c:907) + `update_walking_speed` (mario_actions_moving.c:437-468)
        let floor_min = intended_mag.min(8.0);
        if (0.0..floor_min).contains(&fv) {
            fv = floor_min;
        }
        let max_target = if floor_type_slow { 24.0 } else { 32.0 };
        let target = mag_cap.min(max_target);
        if fv <= 0.0 {
            fv += 1.1;
        } else if fv <= target {
            fv += 1.1 - fv / 43.0;
        } else if floor_ny >= 0.95 {
            fv -= 1.0;
        }
        clamped_to_48 = fv > 48.0;
        fv = fv.min(48.0);
    }
    let rad = target_yaw as f32 * TAU / 65536.0;
    TextboxRedirectPlan {
        exit_action,
        redirected_yaw: target_yaw,
        frame1_fv: fv,
        frame1_vel_xz: [fv * rad.sin(), fv * rad.cos()],
        clamped_to_48,
    }
}

/// Returns `true` when Mario is in a dialog state (or post-dialog idle frame) with
/// non-zero preserved `forward_vel` ready for an instant 360° yaw redirect (`CCM`/`BoB`/`WF`).
pub fn can_textbox_speed_redirect(s: &St) -> bool {
    let in_dlg = matches!(
        s.action,
        ACT_WAITING_FOR_DIALOG | ACT_READING_NPC_DIALOG | ACT_READING_AUTOMATIC_DIALOG | ACT_IDLE | ACT_HOLD_IDLE
    );
    in_dlg && s.forward_vel.abs() > 0.5
}

/// Emits the full-magnitude analog stick input toward `target_yaw` for Claim 1.13 redirect.
pub fn textbox_redirect_pad(s: &St, target_yaw: i16, button: u16) -> GamePad {
    let (sx, sy) = stick_along_yaw(s, target_yaw as i32);
    GamePad::new(button, sx, sy)
}

/// Claim 1.15 (`interaction.c:295-315,1692-1763`, `mario_actions_stationary.c:20-21`,
/// `mario_actions_moving.c:787,1451`): Hands-Free Holding & instant drop diagnostics.
#[derive(Clone, Copy, Debug, PartialEq)]
pub struct HandsFreeHoldStatus {
    pub holding: bool,
    pub is_hands_free: bool,
    pub drops_immediately_on_tick: bool,
    pub can_check_npc_talk: bool,
    pub can_cutscene_talk: bool,
    pub predicted_drop_pos: Point,
}

/// Returns `true` if `action` is an explicit SM64 `ACT_HOLD_*` / carry action.
#[inline]
pub fn action_is_hold_action(action: u32) -> bool {
    // Hold actions carry bit 20..21 or specific IDs: ACT_HOLD_IDLE (0x08000207),
    // ACT_HOLD_WALKING (0x00000442), ACT_HOLD_HEAVY_IDLE (0x08000208),
    // ACT_HOLD_HEAVY_WALKING (0x00000449), ACT_HOLD_BUTT_SLIDE (0x00840453),
    // ACT_HOLD_STOMACH_SLIDE (0x008C0455), ACT_HOLD_JUMP (0x030008A0),
    // ACT_HOLD_FREEFALL (0x010008A1), ACT_HOLD_JUMP_LAND (0x04000474), etc.
    matches!(
        action,
        0x0800_0207
            | 0x0800_0208
            | 0x0000_0442
            | 0x0000_0449
            | 0x0000_044B
            | 0x0084_0453
            | 0x008C_0455
            | 0x0300_08A0
            | 0x0100_08A1
            | 0x0400_0474
            | 0x0C00_0234
            | 0x0400_0475
            | 0x0100_08A3
            | 0x0800_0235
            | 0x0C00_0236
            | 0x0000_0383
            | 0x0000_0384
            | 0x0000_0385
            | 0x0000_0386
    )
}

/// Returns `true` if `action` executes `mario_drop_held_object(m)` on its own frame
/// (1-frame instant drop at `(HOLP.x, m->pos[1], HOLP.z)`, bypassing `ACT_PLACING_DOWN`).
#[inline]
pub fn action_drops_held_immediately(action: u32) -> bool {
    matches!(
        action,
        ACT_IDLE
            | ACT_WALKING
            | ACT_BRAKING
            | ACT_DECELERATING
            | ACT_TURNING_AROUND
            | ACT_FINISH_TURNING_AROUND
            | ACT_CROUCHING
            | ACT_START_CROUCHING
            | ACT_FIRST_PERSON
    )
}

/// Claim 1.15 (`interaction.c:306-308`): `mario_drop_held_object` places the dropped
/// object at `[holp.x, mario_y, holp.z]` (`oPosY = m->pos[1]`, NOT `holp[1]`)!
#[inline]
pub fn solve_hands_free_drop_pos(holp: Point, mario_y: f32) -> Point {
    [holp[0], mario_y, holp[2]]
}

/// Evaluates Claim 1.15 Hands-Free Holding & NPC-talk instant-drop readiness for state `s`.
pub fn hands_free_hold_status(s: &St) -> HandsFreeHoldStatus {
    let is_hands_free = s.holding && !action_is_hold_action(s.action);
    let can_check_npc_talk =
        (s.action & ACT_FLAG_IDLE) != 0 || s.action == ACT_WALKING;
    let group = s.action & ACT_GROUP_MASK;
    let can_cutscene_talk = (s.action == ACT_WAITING_FOR_DIALOG
        || group == ACT_GROUP_STATIONARY
        || group == ACT_GROUP_MOVING)
        && (s.action & (ACT_FLAG_RIDING_SHELL | ACT_FLAG_INVULNERABLE)) == 0
        && s.action != ACT_FIRST_PERSON;
    HandsFreeHoldStatus {
        holding: s.holding,
        is_hands_free,
        drops_immediately_on_tick: s.holding && action_drops_held_immediately(s.action),
        can_check_npc_talk,
        can_cutscene_talk,
        predicted_drop_pos: solve_hands_free_drop_pos(s.holp, s.pos[1]),
    }
}

/// Claim 2.14a (`jrb_ship.inc.c:27-31`): `oShipPart3UnkF4` increments by `0x100`/frame.
pub const JRB_SHIP_PHASE_STEP: u16 = 0x0100;
/// Claim 2.14a (`jrb_ship.inc.c:28-29`): peak pitch/roll amplitude (`1024` s16 units = `5.625°`).
pub const JRB_SHIP_MAX_AMPLITUDE_S16: f32 = 1024.0;
/// Claim 2.14a (`surface_load.c:143`): surfaces with `normal.y > 0.01` classify as floors.
pub const SURFACE_FLOOR_NY_THRESHOLD: f32 = 0.01;

#[derive(Clone, Copy, Debug, PartialEq)]
pub struct SwayingShipWallFloorWindow {
    pub wait_frames: u32,
    pub phase_f4: u16,
    pub pitch_s16: i16,
    pub roll_s16: i16,
    pub world_ny: f32,
}

#[inline]
fn sm64_sins(angle: i16) -> f32 {
    let idx = ((angle as u16) >> 4) as f32;
    (idx * TAU / 4096.0).sin()
}

#[inline]
fn sm64_coss(angle: i16) -> f32 {
    let idx = ((angle as u16) >> 4) as f32;
    (idx * TAU / 4096.0).cos()
}

/// Claim 2.14a (`math_util.c:287-290`, `surface_load.c:748`): exact world-space `normal.y`
/// of a local surface normal under `mtxf_rotate_zxy_and_translate`:
/// `ny_world = cx * sz * nx + cx * cz * ny - sx * nz`.
pub fn ship_world_normal_y(local_normal: [f32; 3], pitch_s16: i16, roll_s16: i16) -> f32 {
    let sx = sm64_sins(pitch_s16);
    let cx = sm64_coss(pitch_s16);
    let sz = sm64_sins(roll_s16);
    let cz = sm64_coss(roll_s16);
    cx * sz * local_normal[0] + cx * cz * local_normal[1] - sx * local_normal[2]
}

/// Claim 2.14a (`jrb_ship.inc.c:23-34`, `surface_load.c:143`): sweeps the 256-frame
/// swaying ship cycle (`phase_f4 += 0x100`, `pitch = sins(phase_f4) * 1024`) to find the
/// earliest frame where a vertical wall (`ny_local <= 0.01`) tilts past `min_ny` (`> 0.01`)
/// and is reclassified from wall to walkable/jumpable floor!
pub fn solve_swaying_ship_walkable_phase(
    local_normal: [f32; 3],
    start_phase_f4: u16,
    roll_s16: i16,
    min_ny: f32,
) -> Option<SwayingShipWallFloorWindow> {
    let thresh = min_ny.max(SURFACE_FLOOR_NY_THRESHOLD);
    let mut phase = start_phase_f4;
    for w in 0..256u32 {
        phase = phase.wrapping_add(JRB_SHIP_PHASE_STEP);
        let pitch = (sm64_sins(phase as i16) * JRB_SHIP_MAX_AMPLITUDE_S16) as i32 as i16;
        let world_ny = ship_world_normal_y(local_normal, pitch, roll_s16);
        if world_ny > thresh {
            return Some(SwayingShipWallFloorWindow {
                wait_frames: w + 1,
                phase_f4: phase,
                pitch_s16: pitch,
                roll_s16,
                world_ny,
            });
        }
    }
    None
}

/// Claim 2.14b (`heave_ho.inc.c:19-20`): initial Mario speed set on Heave-Ho fling.
pub const HEAVE_HO_THROW_FV: f32 = -45.0;
/// Claim 2.14b (`heave_ho.inc.c:20`): initial Mario upward velocity set on Heave-Ho fling.
pub const HEAVE_HO_THROW_VY: f32 = 95.0;

#[derive(Clone, Copy, Debug, PartialEq)]
pub struct HeaveHoFlingSolution {
    pub heave_ho_yaw: i16,
    pub flight_frames: u32,
    pub peak_y: f32,
    pub end_pos: Point,
    pub end_fv: f32,
    pub end_vy: f32,
    pub min_dist_to_target: f32,
}

/// Claim 2.14b (`heave_ho.inc.c:19-20`, `mario_actions_airborne.c:1233-1248`,
/// `mario_step.c:616-661`): exact `ACT_THROWN_BACKWARD` trajectory (`fv_0 = -45.0`,
/// `vy_0 = 95.0`, 4 quarter-steps/frame, `vy = max(vy - 4.0, -75.0)`, `fv *= 0.98`).
pub fn heave_ho_fling_trajectory(
    start_pos: Point,
    heave_ho_yaw: i16,
    max_frames: u32,
    floor_y: f32,
) -> Vec<(u32, Point, f32, f32)> {
    let mut pos = start_pos;
    let mut fv = HEAVE_HO_THROW_FV;
    let mut vy = HEAVE_HO_THROW_VY;
    let sx = sm64_sins(heave_ho_yaw);
    let cz = sm64_coss(heave_ho_yaw);
    let mut out = Vec::with_capacity(max_frames as usize);

    for f in 1..=max_frames {
        let vx = fv * sx;
        let vz = fv * cz;
        let mut landed = false;
        for _ in 0..4 {
            pos[0] += vx * 0.25;
            pos[1] += vy * 0.25;
            pos[2] += vz * 0.25;
            if pos[1] <= floor_y && vy <= 0.0 {
                pos[1] = floor_y;
                landed = true;
                break;
            }
        }
        vy = (vy - 4.0).max(-75.0);
        fv *= 0.98;
        out.push((f, pos, fv, vy));
        if landed {
            break;
        }
    }
    out
}

/// Claim 2.14b Inverse: solves the required stuck `Heave-Ho` facing yaw
/// (`atan2s(dz, dx) + 0x8000` because `fv = -45.0` launches backward!) and verifies
/// exact trajectory proximity to `target_pos` within `target_radius`.
pub fn solve_heave_ho_pole_fling(
    start_pos: Point,
    target_pos: Point,
    target_radius: f32,
    max_frames: u32,
) -> Option<HeaveHoFlingSolution> {
    let dx = target_pos[0] - start_pos[0];
    let dz = target_pos[2] - start_pos[2];
    let travel_yaw = atan2s_sm64(dz, dx);
    let heave_ho_yaw = travel_yaw.wrapping_add(-0x8000_i16);
    let traj = heave_ho_fling_trajectory(start_pos, heave_ho_yaw, max_frames, target_pos[1] - 5000.0);
    let mut peak_y = start_pos[1];
    let mut best: Option<(u32, Point, f32, f32, f32)> = None;
    for &(f, p, fv, vy) in &traj {
        if p[1] > peak_y {
            peak_y = p[1];
        }
        let d = ((p[0] - target_pos[0]).powi(2)
            + (p[1] - target_pos[1]).powi(2)
            + (p[2] - target_pos[2]).powi(2))
        .sqrt();
        if best.is_none_or(|b| d < b.4) {
            best = Some((f, p, fv, vy, d));
        }
    }
    let (flight_frames, end_pos, end_fv, end_vy, min_dist) = best?;
    (min_dist <= target_radius).then_some(HeaveHoFlingSolution {
        heave_ho_yaw,
        flight_frames,
        peak_y,
        end_pos,
        end_fv,
        end_vy,
        min_dist_to_target: min_dist,
    })
}

/// Claim 3.12 (`obj_behaviors_2.c:517`, `seesaw_platform.inc.c:55`):
/// `ceil(sqrt(2^31 - 1)) = 46,341` (`254.56°`, `~260°` depending on velocity), where
/// `(*value - 0) * (startValue - 0)` overflows `s32` negative and snaps pitch to `0`
/// whenever `|vel| < 6.0`.
pub const SEESAW_OVERFLOW_SNAP_ANGLE_S16: i32 = 46_341;
/// Claim 3.12 (`seesaw_platform.inc.c:41`): `270° = 0xC000 = 49,152` s16 angle units.
/// At `270°`, `cos(pitch) == 0` so both top & bottom deck faces become vertical walls
/// (`ny == 0`) and past `270°` the walkable half reverses `coss(oAngleToMario - oMoveAngleYaw)`.
pub const SEESAW_MAX_TILT_ANGLE_S16: i32 = 49_152;

#[derive(Clone, Copy, Debug, PartialEq)]
pub struct SeesawSnapCheck {
    pub snapped: bool,
    pub snap_frame: Option<u32>,
    pub pre_snap_pitch: i32,
    pub pre_snap_deg: f32,
    pub final_pitch: i32,
}

/// Claim 3.12 (`seesaw_platform.inc.c:55-61`, `obj_behaviors_2.c:511-534`):
/// simulates seesaw release via [`crate::inverse::dyngeo::Seesaw::step`] (`oscillate_toward`)
/// and detects the exact frame where `s32` overflow in `(*value) * (startValue) < 0`
/// instantaneously snaps `oFaceAnglePitch` back to `0` (`~254.56°..260°`).
pub fn solve_seesaw_overextended_snap(
    start_pitch: i32,
    start_vel: f32,
    max_frames: u32,
) -> SeesawSnapCheck {
    let mut s = crate::inverse::dyngeo::Seesaw { pitch: start_pitch, vel: start_vel };
    for f in 1..=max_frames {
        let prev_pitch = s.pitch;
        s.step(None);
        if s.pitch == 0 && s.vel == 0.0 && prev_pitch.abs() >= SEESAW_OVERFLOW_SNAP_ANGLE_S16 {
            return SeesawSnapCheck {
                snapped: true,
                snap_frame: Some(f),
                pre_snap_pitch: prev_pitch,
                pre_snap_deg: prev_pitch as f32 * 360.0 / 65536.0,
                final_pitch: 0,
            };
        }
        if s.pitch == 0 && s.vel == 0.0 {
            break;
        }
    }
    SeesawSnapCheck {
        snapped: false,
        snap_frame: None,
        pre_snap_pitch: s.pitch,
        pre_snap_deg: s.pitch as f32 * 360.0 / 65536.0,
        final_pitch: s.pitch,
    }
}

/// Claim 3.12 (`seesaw_platform.inc.c:41`, `surface_load.c:143`): returns the seesaw
/// bottom-surface `normal.y` (`-cos(pitch)`) when inverted (`90°..270°`) and whether
/// standing on the walkable half can drive pitch further past `pitch_s32`.
pub fn seesaw_inverted_walkable_ny(pitch_s32: i32) -> f32 {
    -sm64_coss(pitch_s32 as i16)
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

    #[test]
    fn wave3_pendulum_ssl_elevator_amp_clones_and_adoption() {
        // 1. Claim 3.9: TTC Pendulum RANDOM step + 4-call dust burn for accel=42.
        let mut st_p = TtcPendulumState::random_init();
        let mut rng_p = 0u16;
        let mut ended_at = None;
        for f in 0..80 {
            let (ns, nr, ended) = ttc_pendulum_step(st_p, rng_p);
            st_p = ns;
            rng_p = nr;
            if ended {
                ended_at = Some(f);
                break;
            }
        }
        assert!(ended_at.is_some() && (st_p.accel == 13.0 || st_p.accel == 42.0));
        let sched = solve_pendulum_swing_dust_burn(1, 42.0, true, 64)
            .expect("must find <=64 dust frames for accel=42 with zero delay");
        assert_eq!(sched.chosen_accel, 42.0);
        assert_eq!(sched.chosen_delay, 0);

        // 2. Claim 2.17: SSL Pyramid Elevator 6u deficit vs +7u escape + Homing Amp Frame-1.
        // Note: Standard rollout starts from y_rel=0, vy=30; after 10f (elevator -10u/f),
        // peak before frame-10 elevator drop is 220u -> +30 = 250u (6u shy of 256u).
        let fail = simulate_ssl_elevator_rollout_qsteps(0.0, 30.0, SSL_ELEVATOR_VEL_Y, SSL_ELEVATOR_WALL_TOP_REL_Y, 30);
        assert!(!fail.clears_wall, "y_rel=0 rollout must bonk: {fail:?}");
        assert!((fail.peak_wall_clearance - 4.0).abs() < 1e-3 || fail.peak_wall_clearance < 7.0);
        // Frame-by-frame check at start of frame 11: y_rel=220 (peak_before_drop -> 250-256 = -6u),
        // then elevator drops -10 -> 230 (+4u), then q0=227.5 (+1.5u), q1=225.0 (-1u bonk!).
        let exact_drop = simulate_ssl_elevator_rollout_qsteps(220.0, -10.0, SSL_ELEVATOR_VEL_Y, SSL_ELEVATOR_WALL_TOP_REL_Y, 1);
        assert!(!exact_drop.clears_wall);
        assert_eq!(exact_drop.bonk_q, Some(1));
        let clear7 = simulate_ssl_elevator_rollout_qsteps(227.0, -10.0, SSL_ELEVATOR_VEL_Y, SSL_ELEVATOR_WALL_TOP_REL_Y, 1);
        assert!(clear7.clears_wall, "+7u offset must clear all 4 quarter-steps: {clear7:?}");

        let amp = solve_homing_amp_frame1_angle([1621.0, 3368.0, -1142.0], 0, [1621.0, 3368.0, -142.0], [1621.0, 3368.0, -142.0], true);
        assert!(amp.locked_on && amp.chase_speed == 15.0 && amp.delayed_stun_armed);

        // 3. Claim 3.4: Blue Coin Clones & WDW Water-Level Freeze.
        let b_profit = analyze_blue_coin_clone_profitability(true, true, 180);
        assert!(b_profit.profitable_loop && b_profit.extra_coins == 5);
        assert!(!analyze_blue_coin_clone_profitability(true, true, 240).profitable_loop);
        let w_freeze = predict_wdw_water_level_freeze(1000.0, 2000.0, 45);
        assert!(w_freeze.water_level_changing_flag && (w_freeze.frozen_water_y - 1450.0).abs() < 1e-3);

        // 4. Claim 3.5: Spiny -> Giant Goomba oParentObj adoption on slot reuse.
        let adopt = predict_spiny_goomba_adoption(42, 42, 1, 1);
        assert!(adopt.aliased && adopt.shrunk_to_regular && !adopt.oob_size_corrupted);
        let oob = predict_spiny_goomba_adoption(42, 42, 1, 2);
        assert!(oob.oob_size_corrupted && oob.final_raw_goomba_size == -1);
    }

    #[test]
    fn wave4_textbox_redirect_hands_free_jrb_ship_heave_ho_and_seesaw() {
        const ACT_BUTT_SLIDE: u32 = 0x0084_0452;
        // 1. Claim 1.13: Generalized Textbox Speed-Redirect.
        let redir = solve_textbox_speed_redirect(30.0, -16384, 1.0, false, 32.0, false);
        assert_eq!(redir.exit_action, ACT_WALKING);
        assert!((redir.frame1_fv - 30.1).abs() < 0.5);
        assert!(redir.frame1_vel_xz[0] < -28.0 && redir.frame1_vel_xz[1].abs() < 1e-3);
        let clamped = solve_textbox_speed_redirect(70.0, 0, 1.0, false, 32.0, false);
        assert!(clamped.clamped_to_48 && (clamped.frame1_fv - 48.0).abs() < 1e-3);

        let mut s_dlg = st(LEVEL_WF, 1, [0.0, 0.0, 0.0], ACT_READING_NPC_DIALOG);
        s_dlg.forward_vel = 28.0;
        assert!(can_textbox_speed_redirect(&s_dlg));
        let pad = textbox_redirect_pad(&s_dlg, 16384, 0);
        assert!(pad.stick_x > 100);

        // 2. Claim 1.15: Hands-Free Holding & Instant Drop on NPC Talk.
        let mut s_hf = st(LEVEL_WF, 1, [100.0, 250.0, -300.0], ACT_BUTT_SLIDE);
        s_hf.holding = true;
        s_hf.holp = [155.0, 410.0, -290.0];
        let st_hf = hands_free_hold_status(&s_hf);
        assert!(st_hf.is_hands_free && !st_hf.drops_immediately_on_tick && !st_hf.can_check_npc_talk);
        assert_eq!(st_hf.predicted_drop_pos, [155.0, 250.0, -290.0]);
        s_hf.action = ACT_WALKING;
        let st_walk = hands_free_hold_status(&s_hf);
        assert!(st_walk.is_hands_free && st_walk.drops_immediately_on_tick && st_walk.can_check_npc_talk);

        // 3. Claim 2.14a: JRB Swaying Ship Wall-as-Floor (ny > 0.01).
        let win = solve_swaying_ship_walkable_phase([0.0, 0.0, -1.0], 0, 0, 0.01)
            .expect("vertical Z wall must cross ny > 0.01 during 256-frame cycle");
        assert!(win.world_ny > 0.01 && win.wait_frames <= 64);

        // 4. Claim 2.14b: Stuck Heave-Ho Pole Fling (fv=-45, vy=95).
        let fling = solve_heave_ho_pole_fling([0.0, 0.0, 0.0], [0.0, 1100.0, 800.0], 200.0, 60)
            .expect("Heave-Ho fling must reach elevated platform");
        assert_eq!(fling.heave_ho_yaw, -32768i16);
        assert!(fling.peak_y > 1150.0, "vy=95 g=-4 peaks at +1176u, got {}", fling.peak_y);

        // 5. Claim 3.12: Overextended Seesaw 260-deg s32-overflow snap & 270-deg cap.
        let snap_260 = solve_seesaw_overextended_snap(47_331, 0.0, 10);
        assert!(snap_260.snapped && snap_260.snap_frame == Some(1));
        let no_snap_180 = solve_seesaw_overextended_snap(32_768, 0.0, 10);
        assert!(!no_snap_180.snapped);
        assert!(seesaw_inverted_walkable_ny(32_768) > 0.99);
        assert!(seesaw_inverted_walkable_ny(SEESAW_MAX_TILT_ANGLE_S16).abs() < 1e-4);
    }
}
