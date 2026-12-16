//! `Swim::Breaststroke` (`swimfast`) & optimal `27.55 u/f` underwater breaststroke overlay.
//!
//! SM64's optimal underwater breaststroke cadence (`mario_actions_submerged.c`):
//! - `ACT_BREASTSTROKE` (`0x300024D0`): hold `A_BUTTON` while `action_timer < 7`
//!   (7 frames, no rising-edge `INPUT_A_PRESSED` during frames 2..5 that would reset
//!   `sSwimStrength` to 160), then release `A_BUTTON` when `action_timer >= 7` (6+1 frames)
//!   so on frame 14 (`ACT_FLUTTER_KICK`, `action_timer == 0`), `!INPUT_A_DOWN` increments
//!   `sSwimStrength += 10` (up to `280` = `28.0 u/f`) and enters `ACT_SWIMMING_END`.
//! - `ACT_SWIMMING_END` (`0x300024D1`): keep `A_BUTTON` released while `action_timer < 7`
//!   (7 frames), then press fresh `A_BUTTON` when `action_timer >= 7` so `act_swimming_end`
//!   increments `sSwimStrength += 10` (at `action_timer == 7`) and immediately re-enters
//!   `ACT_BREASTSTROKE` (`actionArg = 1`).
//! - `ACT_WATER_IDLE` / `ACT_WATER_ACTION_END` (and other non-stroke swimming actions):
//!   press fresh rising-edge `A_BUTTON` (`!prev_a_held`) to start `ACT_BREASTSTROKE` at once.
//!
//! The stick `(stick_x, stick_y)` is left untouched so the GA / genome steers pitch and yaw
//! freely (escaping `WATER_STEP_CANCELLED` walls, clipping cage seams, banking tight turns).

use std::f32::consts::TAU;
use std::sync::Arc;
use std::sync::atomic::{AtomicBool, Ordering};

use obrrt_core::buttons::A_BUTTON;
use obrrt_core::layout::{ACT_FLAG_AIR, ACT_FLAG_SWIMMING, INTERACT_STAR_OR_KEY};
use obrrt_core::{DenseKeep, Eta, GaBudget, GamePad, Mem, Objective, PadOverlay, Precision, St, dist};

/// Global speed-mode toggle set when `--load-m64` route speedup is active,
/// switching `Swim::Breaststroke` from explore-mode pass/fail thresholds to
/// continuous frames-to-plane (`dt - traveled / 27.55`) ranking.
static SWIM_SPEED_MODE: AtomicBool = AtomicBool::new(false);

pub fn set_speed_mode(on: bool) {
    SWIM_SPEED_MODE.store(on, Ordering::Relaxed);
}

#[inline]
pub fn speed_mode() -> bool {
    SWIM_SPEED_MODE.load(Ordering::Relaxed)
}

/// SM64 `update_swimming_yaw` constants (`mario_actions_submerged.c`):
/// yaw rate `angle_vel[1]` ramps by `0x10` (16) per frame² up to `0x280` (640) per frame.
pub const SWIM_YAW_ACCEL: f64 = 16.0;
pub const SWIM_YAW_MAX_VEL: f64 = 640.0;

/// Exact frames for Mario's swimming yaw to rotate through signed angle `dyaw`
/// (SM64 angle units, `65536 == 360°`) from initial yaw velocity `angle_vel_yaw`,
/// under SM64's `16/f²` ramp and `640/f` velocity cap.
pub fn swim_turn_frames_raw(dyaw: f64, angle_vel_yaw: i16) -> f64 {
    let mag = dyaw.abs();
    if mag <= 512.0 {
        return 0.0;
    }
    let dir = dyaw.signum();
    let v_cur = (angle_vel_yaw as f64 * dir).clamp(-SWIM_YAW_MAX_VEL, SWIM_YAW_MAX_VEL);
    let (t_brake, rem, v0) = if v_cur < 0.0 {
        let tb = -v_cur / SWIM_YAW_ACCEL;
        let overshoot = 0.5 * v_cur * v_cur / SWIM_YAW_ACCEL;
        (tb, mag + overshoot, 0.0)
    } else {
        (0.0, mag, v_cur)
    };
    let t_acc = (SWIM_YAW_MAX_VEL - v0) / SWIM_YAW_ACCEL;
    let d_acc = 0.5 * (v0 + SWIM_YAW_MAX_VEL) * t_acc;
    let t_turn = if rem <= d_acc {
        (-v0 + (v0 * v0 + 2.0 * SWIM_YAW_ACCEL * rem).sqrt()) / SWIM_YAW_ACCEL
    } else {
        t_acc + (rem - d_acc) / SWIM_YAW_MAX_VEL
    };
    t_brake + t_turn
}

/// Turn-aware swimming ETA overhead (in frames) from `(s.yaw, s.angle_vel[1])`
/// toward `target`. Uses SM64's real `16/f²` yaw ramp + `640/f` cap so the GA
/// strictly distinguishes pre-turned `angle_vel[1]` states from un-turned states.
pub fn swim_turn_eta(s: &St, target: [f32; 3]) -> f64 {
    if !is_swimming_unarmored(s) {
        return 0.0;
    }
    let dx = target[0] - s.pos[0];
    let dz = target[2] - s.pos[2];
    if dx.hypot(dz) < 40.0 {
        return 0.0;
    }
    let tyaw = dx.atan2(dz) * (65536.0 / TAU);
    let dyaw = (tyaw.round() as i32 - s.yaw as i32) as i16 as f64;
    0.20 * swim_turn_frames_raw(dyaw, s.angle_vel[1])
}

/// Pre-plunge entry-yaw ETA overhead (in frames) for water / OOB clip entries
/// (e.g. `DDD:S6` NE corner `z <= -4000`, `y = +215.3` ramp where entering at
/// `yaw = -28,658` forces `39f` of `16/f²` underwater turning to `-17,098`).
/// Because `ACT_WATER_PLUNGE` zeroes `angleVel[1]`, Mario's entry `s.yaw`
/// directly determines the underwater turn frames owed after plunging.
pub fn pre_plunge_entry_yaw_eta(s: &St, target: [f32; 3]) -> f64 {
    let dx = target[0] - s.pos[0];
    let dz = target[2] - s.pos[2];
    if dx.hypot(dz) < 40.0 {
        return 0.0;
    }
    let tyaw = dx.atan2(dz) * (65536.0 / TAU);
    let dyaw = (tyaw.round() as i32 - s.yaw as i32) as i16 as f64;
    0.35 * swim_turn_frames_raw(dyaw, 0)
}

/// True when Mario is unarmored, right above a real water surface (airborne or
/// ramp-exiting within `[water_level - 40, water_level + 420]`), and about to
/// plunge toward a submerged star/target.
#[inline]
pub fn is_pre_plunge_above_water(s: &St) -> bool {
    if is_swimming_unarmored(s) || (s.mario_flags & MARIO_METAL_CAP) != 0 || !s.alive() || !s.controllable() {
        return false;
    }
    if s.water_level <= -10000 {
        return false;
    }
    let wl = s.water_level as f32;
    let in_band = s.pos[1] >= wl - 40.0 && s.pos[1] <= wl + 420.0;
    let plunging_or_ramp = (s.action & ACT_FLAG_AIR) != 0 || s.floor_y <= wl + 260.0;
    in_band && plunging_or_ramp
}

/// SM64 underwater actions (`include/sm64.h`).
pub const ACT_WATER_IDLE: u32 = 0x3800_22C0;
pub const ACT_HOLD_WATER_IDLE: u32 = 0x3800_22C1;
pub const ACT_WATER_ACTION_END: u32 = 0x3000_22C2;
pub const ACT_HOLD_WATER_ACTION_END: u32 = 0x3000_22C3;
pub const ACT_BREASTSTROKE: u32 = 0x3000_24D0;
pub const ACT_SWIMMING_END: u32 = 0x3000_24D1;
pub const ACT_FLUTTER_KICK: u32 = 0x3000_24D2;
pub const ACT_HOLD_BREASTSTROKE: u32 = 0x3000_24D3;
pub const ACT_HOLD_SWIMMING_END: u32 = 0x3000_24D4;
pub const ACT_HOLD_FLUTTER_KICK: u32 = 0x3000_24D5;

const MARIO_METAL_CAP: u32 = 0x0000_0004;

/// Optimal underwater breaststroke mean speed (u/frame).
const OPTIMAL_SWIM_SPEED: f32 = 27.55;

/// True when Mario is actively swimming (and NOT walking underwater with Metal Cap).
#[inline]
pub fn is_swimming_unarmored(s: &St) -> bool {
    (s.action & ACT_FLAG_SWIMMING) != 0 && (s.mario_flags & MARIO_METAL_CAP) == 0
}

/// Desired `A_BUTTON` state for SM64's optimal `27.55 u/f` breaststroke cadence.
/// Returns `None` outside unarmored swimming (passthrough).
#[inline]
pub fn breaststroke_want_a(s: &St, prev_a_held: bool) -> Option<bool> {
    if !is_swimming_unarmored(s) {
        return None;
    }
    let want = match s.action {
        ACT_BREASTSTROKE | ACT_HOLD_BREASTSTROKE => s.action_timer < 7,
        ACT_FLUTTER_KICK | ACT_HOLD_FLUTTER_KICK => false,
        ACT_SWIMMING_END | ACT_HOLD_SWIMMING_END => s.action_timer >= 7,
        // ACT_WATER_IDLE, ACT_WATER_ACTION_END, ACT_WATER_PLUNGE, etc.:
        // toggle A off for 1f if already held so INPUT_A_PRESSED fires immediately.
        _ => !prev_a_held,
    };
    Some(want)
}

/// Apply the optimal breaststroke `A_BUTTON` cadence to `g`, leaving stick pitch/yaw
/// and non-A buttons intact so the GA steers freely. Returns `(pad, is_key_frame)`.
#[inline]
pub fn breaststroke_pad(s: &St, prev_a_held: bool, g: GamePad) -> (GamePad, bool) {
    let Some(want_a) = breaststroke_want_a(s, prev_a_held) else {
        return (g, false);
    };
    let button = (g.button & !A_BUTTON) | if want_a { A_BUTTON } else { 0 };
    (GamePad::new(button, g.stick_x, g.stick_y), true)
}

/// Reusable `PadOverlay` locking `A_BUTTON` to SM64's `27.55 u/f` breaststroke cadence
/// whenever Mario is swimming (`ACT_FLAG_SWIMMING` without Metal Cap), and acting as a
/// zero-effect passthrough everywhere else.
pub fn breaststroke_overlay() -> PadOverlay {
    PadOverlay::keyed(|traj, played, g| {
        let Some(s) = traj.last() else {
            return (g, false);
        };
        let prev_a_held = played.last().is_some_and(|p| p.button & A_BUTTON != 0);
        breaststroke_pad(s, prev_a_held, g)
    })
}

/// Steering mode for `Swim::Breaststroke`:
/// - `StarApproach`: swim toward an unblocked submerged star.
/// - `DepthDive`: star is below a solid floor/roof beneath Mario (`star_y < floor_y - 40`);
///   swim laterally off the roof and dive into deeper open water instead of ramming the roof!
/// - `OpenWater`: free-direction heading / obstacle-bypass travel at `27.55 u/f` (rewards
///   any net 3D displacement + sustained breaststroke velocity so GA curves freely around walls).
/// - `PrePlunge`: airborne or ramp-exiting above water toward a submerged star; shapes
///   entry yaw closer to the underwater target heading while crossing the water/OOB boundary,
///   then seamlessly transitions into `27.55 u/f` breaststroke upon plunge.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum SwimMode {
    StarApproach,
    DepthDive { start_floor_y: i32 },
    OpenWater,
    PrePlunge,
}

/// Lightweight water-travel directive using `breaststroke_overlay()` so unguided
/// water searches (`DDD:S6`, `JRB`, `WDW`, `HMC`, `SA`, `SSL`, `TTM`) swim at
/// `27.55 u/f` instead of random GA's `~18 u/f`.
pub struct Breaststroke {
    zone: (u16, u8),
    mode: SwimMode,
    target: [f32; 3],
    /// Associated `(course, index)` star for `StarApproach` / `DepthDive` so `req_stars`
    /// trial-goal filtering gates off wrong underwater stars (e.g. DDD:0x01 during DDD:0x20).
    star: Option<(i16, u8)>,
    start_pos: [f32; 3],
    start_frame: u32,
    speed_mode: bool,
    key: String,
}

impl Breaststroke {
    fn submerged_stars(b: &St) -> Vec<([f32; 3], Option<(i16, u8)>, f32)> {
        let wl = b.water_level as f32;
        let mut stars: Vec<([f32; 3], Option<(i16, u8)>, f32)> = b
            .objects()
            .iter()
            .filter(|o| {
                (o.interact_type & INTERACT_STAR_OR_KEY) != 0
                    && o.pos[1] < wl
                    && crate::star::star_of(b, o).is_none_or(|(c, i)| !b.has_star(c, i))
            })
            .filter_map(|o| {
                let d = dist(b.pos, o.pos);
                (220.0..=7500.0).contains(&d).then_some((o.pos, crate::star::star_of(b, o), d))
            })
            .collect();
        stars.sort_by(|a, b| a.2.total_cmp(&b.2));
        stars.truncate(4);
        stars
    }

    fn nearest_submerged_star(b: &St) -> Option<([f32; 3], Option<(i16, u8)>)> {
        Self::submerged_stars(b).into_iter().next().map(|(p, st, _)| (p, st))
    }

    /// True when a solid floor/roof sits directly between Mario and a deeper star
    /// (e.g. swimming above the submerged Vanish Cap cage roof in DDD:S6).
    fn roof_blocks_star(b: &St, star_pos: [f32; 3]) -> bool {
        b.floor_y > -10000.0 && star_pos[1] < b.floor_y - 40.0
    }

    fn heading_target(b: &St, step: f32, dive_bias: f32) -> [f32; 3] {
        let wl = b.water_level as f32;
        let yaw = b.yaw as f32 * TAU / 65536.0;
        let pitch = b.pitch as f32 * TAU / 65536.0;
        let ch = pitch.cos().max(0.35);
        let dy = (step * pitch.sin() - dive_bias).clamp(-step, step * 0.5);
        [
            b.pos[0] + step * ch * yaw.sin(),
            (b.pos[1] + dy).min(wl - 90.0),
            b.pos[2] + step * ch * yaw.cos(),
        ]
    }

    pub fn open_water(b: &St) -> Self {
        let wl = b.water_level as f32;
        // Gently bias downward when near the surface so open-water exploration enters deeper lanes.
        let dive_bias = if b.pos[1] > wl - 300.0 { 220.0 } else { 0.0 };
        let target = Self::heading_target(b, 900.0, dive_bias);
        let q = |v: f32| (v / 256.0).round() as i32 * 256;
        let key = format!("Swim::Breaststroke open ({},{},{})", q(target[0]), q(target[1]), q(target[2]));
        Breaststroke {
            zone: b.zone(),
            mode: SwimMode::OpenWater,
            target,
            star: None,
            start_pos: b.pos,
            start_frame: b.frame,
            speed_mode: speed_mode(),
            key,
        }
    }

    pub fn depth_dive(b: &St) -> Self {
        Self::depth_dive_for(b, None)
    }

    pub fn depth_dive_for(b: &St, star: Option<(i16, u8)>) -> Self {
        // Swim laterally off the blocking roof/ledge along Mario's heading while diving below `floor_y`.
        let target = Self::heading_target(b, 750.0, 650.0);
        let q = |v: f32| (v / 256.0).round() as i32 * 256;
        let suffix = star.map_or_else(String::new, |(c, i)| format!(" {c}-{i}"));
        let key = format!("Swim::Breaststroke dive ({},{},{}){suffix}", q(target[0]), q(target[1]), q(target[2]));
        Breaststroke {
            zone: b.zone(),
            mode: SwimMode::DepthDive { start_floor_y: b.floor_y.round() as i32 },
            target,
            star,
            start_pos: b.pos,
            start_frame: b.frame,
            speed_mode: speed_mode(),
            key,
        }
    }

    pub fn star_approach(b: &St, star_pos: [f32; 3]) -> Self {
        Self::star_approach_for(b, star_pos, None)
    }

    pub fn star_approach_for(b: &St, star_pos: [f32; 3], star: Option<(i16, u8)>) -> Self {
        let wl = b.water_level as f32;
        let d = dist(b.pos, star_pos);
        let target = if d <= 1200.0 {
            star_pos
        } else {
            let frac = 1200.0 / d;
            [
                b.pos[0] + (star_pos[0] - b.pos[0]) * frac,
                (b.pos[1] + (star_pos[1] - b.pos[1]) * frac).min(wl - 90.0),
                b.pos[2] + (star_pos[2] - b.pos[2]) * frac,
            ]
        };
        let q = |v: f32| (v / 256.0).round() as i32 * 256;
        let suffix = star.map_or_else(String::new, |(c, i)| format!(" {c}-{i}"));
        let key = format!("Swim::Breaststroke ({},{},{}){suffix}", q(target[0]), q(target[1]), q(target[2]));
        Breaststroke {
            zone: b.zone(),
            mode: SwimMode::StarApproach,
            target,
            star,
            start_pos: b.pos,
            start_frame: b.frame,
            speed_mode: speed_mode(),
            key,
        }
    }

    pub fn pre_plunge_for(b: &St, star_pos: [f32; 3], star: Option<(i16, u8)>) -> Self {
        let q = |v: f32| (v / 256.0).round() as i32 * 256;
        let suffix = star.map_or_else(String::new, |(c, i)| format!(" {c}-{i}"));
        let key = format!(
            "Swim::Breaststroke plunge ({},{},{}){suffix}",
            q(star_pos[0]),
            q(star_pos[1]),
            q(star_pos[2])
        );
        Breaststroke {
            zone: b.zone(),
            mode: SwimMode::PrePlunge,
            target: star_pos,
            star,
            start_pos: b.pos,
            start_frame: b.frame,
            speed_mode: speed_mode(),
            key,
        }
    }

    pub fn with_speed_mode(mut self, on: bool) -> Self {
        self.speed_mode = on;
        self
    }

    pub fn new(b: &St) -> Self {
        if let Some((p, star)) = Self::nearest_submerged_star(b) {
            if Self::roof_blocks_star(b, p) {
                return Self::depth_dive_for(b, star);
            }
            return Self::star_approach_for(b, p, star);
        }
        Self::open_water(b)
    }

    pub fn mode(&self) -> SwimMode {
        self.mode
    }
}

impl Objective for Breaststroke {
    fn kind(&self) -> &'static str {
        "Swim::Breaststroke"
    }
    fn allows_spatial_snap(&self) -> bool {
        false
    }
    fn key(&self) -> String {
        self.key.clone()
    }
    fn obj_weight(&self, _b: &St) -> f64 {
        match self.mode {
            SwimMode::StarApproach => 14.0,
            SwimMode::DepthDive { .. } => 15.0,
            SwimMode::OpenWater => 12.0,
            SwimMode::PrePlunge => 10.0,
        }
    }
    fn base_criteria(&self, s: &St) -> bool {
        if s.zone() != self.zone || !s.alive() || !s.controllable() {
            return false;
        }
        match self.mode {
            SwimMode::PrePlunge => is_pre_plunge_above_water(s) || is_swimming_unarmored(s),
            _ => is_swimming_unarmored(s),
        }
    }
    fn eta(&self, s: &St, start: &St, _mem: &mut Mem) -> Eta {
        if s.zone() != self.zone || !s.alive() {
            return Eta::Lost;
        }
        if self.mode == SwimMode::PrePlunge {
            let wl = s.water_level as f32;
            let d = dist(s.pos, self.target);
            let dt = s.frame.saturating_sub(start.frame) as f32;
            if is_swimming_unarmored(s) {
                if d <= 150.0 {
                    return Eta::Done;
                }
                let start_d = dist(start.pos, self.target);
                let traveled = (start_d - d).max(0.0);
                let turn_eta = swim_turn_eta(s, self.target);
                let speed_pen = if s.forward_vel < 24.0 {
                    ((24.0 - s.forward_vel.max(0.0)) as f64) * 0.18
                } else {
                    0.0
                };
                if !self.speed_mode && s.pos[1] < wl - 80.0 && traveled >= 350.0 {
                    return Eta::Done;
                }
                let plane_lag = if self.speed_mode {
                    (dt as f64 - (traveled as f64) / (OPTIMAL_SWIM_SPEED as f64)).max(0.0)
                } else {
                    0.0
                };
                return Eta::Frames((d / OPTIMAL_SWIM_SPEED) as f64 + plane_lag + turn_eta + speed_pen);
            }
            if (s.mario_flags & MARIO_METAL_CAP) != 0 || s.water_level <= -10000 || s.pos[1] > wl + 600.0 {
                return Eta::Lost;
            }
            let above_water = (s.pos[1] - wl).max(0.0);
            let entry_yaw_pen = pre_plunge_entry_yaw_eta(s, self.target);
            return Eta::Frames(
                (above_water / 30.0) as f64 + (d / OPTIMAL_SWIM_SPEED) as f64 + entry_yaw_pen,
            );
        }
        if !is_swimming_unarmored(s) {
            return Eta::Lost;
        }
        let d = dist(s.pos, self.target);
        let disp = dist(s.pos, start.pos);
        let dt = s.frame.saturating_sub(start.frame) as f32;
        let turn_eta = swim_turn_eta(s, self.target);
        let speed_pen = if s.forward_vel < 24.0 {
            ((24.0 - s.forward_vel.max(0.0)) as f64) * 0.18
        } else {
            0.0
        };
        match self.mode {
            SwimMode::StarApproach => {
                if d <= 150.0 {
                    return Eta::Done;
                }
                let start_d = dist(start.pos, self.target);
                let traveled = (start_d - d).max(0.0);
                if self.speed_mode {
                    let plane_lag = (dt as f64 - (traveled as f64) / (OPTIMAL_SWIM_SPEED as f64)).max(0.0);
                    return Eta::Frames((d / OPTIMAL_SWIM_SPEED) as f64 + plane_lag + turn_eta + speed_pen);
                }
                if traveled >= 450.0 && dt <= traveled / 23.0 + 12.0 {
                    return Eta::Done;
                }
                Eta::Frames((d / OPTIMAL_SWIM_SPEED) as f64 + turn_eta + speed_pen)
            }
            SwimMode::DepthDive { start_floor_y } => {
                let roof_y = start_floor_y as f32;
                let cleared_depth = (roof_y - s.pos[1]).max(0.0);
                if cleared_depth >= 250.0 || (!self.speed_mode && disp >= 650.0 && dt <= disp / 22.5 + 12.0) {
                    return Eta::Done;
                }
                // Reward dropping below the blocking roof AND horizontal escape displacement at 27.55 u/f.
                let depth_rem = (250.0 - cleared_depth).max(0.0);
                let esc_rem = (650.0 - disp).max(0.0);
                let prog = (depth_rem * 0.65 + esc_rem * 0.35) / OPTIMAL_SWIM_SPEED;
                let plane_lag = if self.speed_mode {
                    (dt as f64 - (disp as f64) / (OPTIMAL_SWIM_SPEED as f64)).max(0.0)
                } else {
                    0.0
                };
                Eta::Frames(prog as f64 + plane_lag + turn_eta + speed_pen)
            }
            SwimMode::OpenWater => {
                // Free-direction / obstacle-bypass travel: in speed mode rank continuously by
                // frames-to-plane `(dt - disp / 27.55)` so 27.5 u/f beats 23 u/f; in explore mode
                // complete on fast 3D displacement in ANY open-water direction.
                if d <= 150.0 {
                    return Eta::Done;
                }
                if self.speed_mode {
                    if disp >= 900.0 {
                        return Eta::Done;
                    }
                    let plane_lag = (dt as f64 - (disp as f64) / (OPTIMAL_SWIM_SPEED as f64)).max(0.0);
                    let disp_rem = (900.0 - disp).max(0.0);
                    return Eta::Frames((disp_rem / OPTIMAL_SWIM_SPEED) as f64 + plane_lag + turn_eta + speed_pen);
                }
                if disp >= 600.0 && dt <= disp / 22.5 + 12.0 {
                    return Eta::Done;
                }
                let disp_rem = (600.0 - disp).max(0.0);
                let eff = (disp_rem * 0.75 + d.min(900.0) * 0.25) / OPTIMAL_SWIM_SPEED;
                Eta::Frames(eff as f64 + turn_eta + speed_pen)
            }
            SwimMode::PrePlunge => unreachable!("handled above"),
        }
    }
    fn done_frames(&self, s: &St, _mem: &Mem) -> f64 {
        if !self.speed_mode {
            return 0.0;
        }
        let dt = s.frame.saturating_sub(self.start_frame) as f64;
        let traveled = match self.mode {
            SwimMode::StarApproach | SwimMode::PrePlunge => {
                (dist(self.start_pos, self.target) - dist(s.pos, self.target)).max(0.0) as f64
            }
            SwimMode::DepthDive { .. } | SwimMode::OpenWater => dist(s.pos, self.start_pos) as f64,
        };
        (dt - traveled / (OPTIMAL_SWIM_SPEED as f64)).max(0.0)
    }
    fn steer_target(&self, _s: &St) -> Option<[f32; 3]> {
        Some(self.target)
    }
    fn pad_overlay(&self) -> Option<PadOverlay> {
        Some(breaststroke_overlay())
    }
    fn ga_budget(&self) -> Option<GaBudget> {
        Some(GaBudget { population: 20, generations: 6, horizon: 120 })
    }
    fn dense_keep(&self) -> DenseKeep {
        DenseKeep::Every { n: 10, air: true }
    }
    fn precision(&self) -> Precision {
        Precision::Precise
    }
    fn kinship(&self) -> u32 {
        16
    }
    fn target_star(&self) -> Option<(i16, u8)> {
        self.star
    }
}

pub fn generate_level(b: &St, out: &mut Vec<Arc<dyn Objective>>) {
    if is_swimming_unarmored(b) && b.alive() && b.controllable() {
        let stars = Breaststroke::submerged_stars(b);
        if stars.is_empty() {
            out.push(Arc::new(Breaststroke::open_water(b)));
        } else {
            for (star_pos, star, _) in stars {
                if Breaststroke::roof_blocks_star(b, star_pos) {
                    out.push(Arc::new(Breaststroke::depth_dive_for(b, star)));
                } else {
                    out.push(Arc::new(Breaststroke::star_approach_for(b, star_pos, star)));
                }
            }
            out.push(Arc::new(Breaststroke::open_water(b)));
        }
    } else if is_pre_plunge_above_water(b) {
        for (star_pos, star, _) in Breaststroke::submerged_stars(b) {
            out.push(Arc::new(Breaststroke::pre_plunge_for(b, star_pos, star)));
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::extra::tech::testkit::{ACT_WALKING, st};
    use obrrt_core::buttons::B_BUTTON;
    use obrrt_core::layout::LEVEL_DDD;

    #[test]
    fn breaststroke_overlay_cadence_across_action_timer_transitions() {
        let ov = breaststroke_overlay();
        let genome_steer = GamePad::new(B_BUTTON, 42, -96);

        // 1. ACT_WATER_IDLE: fresh A press when prev A not held, release when prev A held.
        let mut s = st(LEVEL_DDD, 2, [2800.0, -500.0, -3900.0], ACT_WATER_IDLE);
        s.water_level = 0;
        let (p0, k0) = ov.pad_keyed(&[s.clone()], &[], genome_steer);
        assert!(k0);
        assert_ne!(p0.button & A_BUTTON, 0, "WATER_IDLE must press A when prev A released");
        assert_eq!((p0.stick_x, p0.stick_y), (42, -96), "stick steering must stay untouched");
        assert_ne!(p0.button & B_BUTTON, 0, "non-A buttons must stay untouched");

        let (p0_held, _) = ov.pad_keyed(&[s.clone()], &[GamePad::new(A_BUTTON, 0, 0)], genome_steer);
        assert_eq!(p0_held.button & A_BUTTON, 0, "WATER_IDLE must release A for 1f to arm rising edge");

        // ACT_WATER_ACTION_END behaves identically for starting a stroke.
        s.action = ACT_WATER_ACTION_END;
        let (p_end, _) = ov.pad_keyed(&[s.clone()], &[], genome_steer);
        assert_ne!(p_end.button & A_BUTTON, 0);

        // 2. ACT_BREASTSTROKE: hold A for action_timer 0..=6 (7 frames), release for 7..=13 (6+1 frames).
        s.action = ACT_BREASTSTROKE;
        let mut played = vec![GamePad::new(A_BUTTON, 0, 0)];
        for timer in 0..=13u16 {
            s.action_timer = timer;
            let (pad, key) = ov.pad_keyed(&[s.clone()], &played, genome_steer);
            assert!(key);
            assert_eq!((pad.stick_x, pad.stick_y), (42, -96));
            let a_down = (pad.button & A_BUTTON) != 0;
            assert_eq!(
                a_down,
                timer < 7,
                "ACT_BREASTSTROKE action_timer={timer} expected A={}",
                timer < 7
            );
            played.push(pad);
        }

        // 3. ACT_FLUTTER_KICK: always release A so Mario exits immediately to ACT_SWIMMING_END.
        s.action = ACT_FLUTTER_KICK;
        s.action_timer = 0;
        let (p_fk, _) = ov.pad_keyed(&[s.clone()], &played, GamePad::new(A_BUTTON, -30, 80));
        assert_eq!(p_fk.button & A_BUTTON, 0);
        assert_eq!((p_fk.stick_x, p_fk.stick_y), (-30, 80));

        // 4. ACT_SWIMMING_END: release A for action_timer 0..=6 (7 frames), press fresh A on >= 7.
        s.action = ACT_SWIMMING_END;
        for timer in 0..=10u16 {
            s.action_timer = timer;
            let (pad, key) = ov.pad_keyed(&[s.clone()], &played, genome_steer);
            assert!(key);
            assert_eq!((pad.stick_x, pad.stick_y), (42, -96));
            let a_down = (pad.button & A_BUTTON) != 0;
            assert_eq!(
                a_down,
                timer >= 7,
                "ACT_SWIMMING_END action_timer={timer} expected A={}",
                timer >= 7
            );
            played.push(pad);
        }

        // 5. Dry land or Metal Cap: pure passthrough (key=false, buttons untouched).
        let dry = st(LEVEL_DDD, 2, [0.0, 200.0, 0.0], ACT_WALKING);
        let (p_dry, k_dry) = ov.pad_keyed(&[dry], &played, GamePad::new(A_BUTTON, 10, 20));
        assert!(!k_dry);
        assert_eq!(p_dry, GamePad::new(A_BUTTON, 10, 20));

        let mut metal = s.clone();
        metal.mario_flags = MARIO_METAL_CAP;
        let (p_metal, k_metal) = ov.pad_keyed(&[metal], &played, GamePad::new(0, 10, 20));
        assert!(!k_metal);
        assert_eq!(p_metal, GamePad::new(0, 10, 20));
    }

    #[test]
    fn swim_breaststroke_directive_generates_only_in_water_and_tracks_fast_progress() {
        let dry = st(LEVEL_DDD, 2, [2800.0, 200.0, -3900.0], ACT_WALKING);
        let mut out = Vec::new();
        generate_level(&dry, &mut out);
        assert!(out.is_empty(), "must not generate on dry land");

        let mut wet = st(LEVEL_DDD, 2, [2800.0, -500.0, -3900.0], ACT_BREASTSTROKE);
        wet.water_level = 0;
        wet.forward_vel = 27.5;
        generate_level(&wet, &mut out);
        assert_eq!(out.len(), 1);
        let dir = &out[0];
        assert_eq!(dir.kind(), "Swim::Breaststroke");
        assert!(dir.pad_overlay().is_some());

        let tgt = dir.steer_target(&wet).unwrap();
        let mut mem = Mem::default();
        let e0 = dir.eta(&wet, &wet, &mut mem);
        assert!(matches!(e0, Eta::Frames(f) if f > 10.0), "got {e0:?}");

        let mut arrived = wet.clone();
        arrived.frame = 33;
        arrived.pos = tgt;
        assert_eq!(dir.eta(&arrived, &wet, &mut mem), Eta::Done);
    }

    #[test]
    fn swim_breaststroke_open_water_and_roof_bypass_mode() {
        use crate::extra::tech::testkit::{obj, with};

        // Mario swims above the submerged DDD:S6 cage roof (floor_y = -3200), star sits below roof at y = -3700!
        let mut star = obj("bhvStar", 1, [2030.0, -3700.0, -2780.0], 0, 0);
        star.interact_type = INTERACT_STAR_OR_KEY;
        star.beh_params = 5 << 24;
        let mut above_roof = with(st(LEVEL_DDD, 2, [2000.0, -2900.0, -2900.0], ACT_BREASTSTROKE), vec![star]);
        above_roof.water_level = 0;
        above_roof.floor_y = -3200.0;
        above_roof.forward_vel = 27.5;

        let mut out = Vec::new();
        generate_level(&above_roof, &mut out);
        assert_eq!(out.len(), 2, "roof-blocked water state must emit DepthDive + OpenWater");
        assert!(out[0].key().contains("dive"), "first directive must be DepthDive, got {}", out[0].key());
        assert!(out[1].key().contains("open"), "second directive must be OpenWater, got {}", out[1].key());

        // DepthDive rewards escaping horizontally off the roof and diving below floor_y (-3200 -> -3500)!
        let mut mem = Mem::default();
        let Eta::Frames(e_roof) = out[0].eta(&above_roof, &above_roof, &mut mem) else {
            panic!("expected finite ETA above roof");
        };
        let mut diving = above_roof.clone();
        diving.frame = 12;
        diving.pos = [1820.0, -3320.0, -3150.0];
        let Eta::Frames(e_div) = out[0].eta(&diving, &above_roof, &mut mem) else {
            panic!("expected finite ETA while diving");
        };
        assert!(e_div < e_roof, "diving below roof must strictly drop DepthDive ETA ({e_div:.2} < {e_roof:.2})");
        let mut cleared = diving.clone();
        cleared.frame = 20;
        cleared.pos = [1820.0, -3460.0, -3150.0];
        assert_eq!(out[0].eta(&cleared, &above_roof, &mut mem), Eta::Done);

        // OpenWater completes on fast lateral obstacle-bypass swim (>= 600u in ANY direction at >= 24 u/f)!
        let mut lateral = above_roof.clone();
        lateral.frame = 24;
        lateral.pos = [above_roof.pos[0] + 640.0, above_roof.pos[1] - 100.0, above_roof.pos[2]];
        assert_eq!(out[1].eta(&lateral, &above_roof, &mut mem), Eta::Done);
    }

    #[test]
    fn swim_speed_mode_ranks_by_plane_lag_and_turn_eta_uses_angle_vel_ramp() {
        // 1. Exact 16/f^2 ramp + 640/f cap yaw kinematics:
        //    From rest (angle_vel[1] = 0), 90° (16384u) takes 40f ramp (12800u) + 3584/640 = 45.6f.
        let t90_rest = swim_turn_frames_raw(16384.0, 0);
        assert!((t90_rest - 45.6).abs() < 0.05, "expected 45.6f for 90° from rest, got {t90_rest:.3}");
        //    Already pre-turned at +320/f toward target is strictly faster than rest, which beats turning away (-320/f).
        let t90_pre = swim_turn_frames_raw(16384.0, 320);
        let t90_opp = swim_turn_frames_raw(16384.0, -320);
        assert!(t90_pre < t90_rest - 10.0, "pre-turned ({t90_pre:.2}) must beat rest ({t90_rest:.2})");
        assert!(t90_opp > t90_rest + 20.0, "turning away ({t90_opp:.2}) must cost more than rest ({t90_rest:.2})");

        // 2. Speed mode on StarApproach: 27.55 u/f swimmer strictly beats 23.0 u/f swimmer instead of both tying Done!
        let star_pos = [0.0, -500.0, 1000.0];
        let mut start = st(LEVEL_DDD, 2, [0.0, -500.0, 0.0], ACT_BREASTSTROKE);
        start.water_level = 0;
        start.yaw = 0; // facing +Z toward star
        start.forward_vel = 27.55;
        let obj = Breaststroke::star_approach(&start, star_pos).with_speed_mode(true);
        let mut mem = Mem::default();

        // Both traveled 551u (above explore's 450u shortcut): optimal took 20f (27.55 u/f), slow took 24f (22.96 u/f).
        let mut fast = start.clone();
        fast.frame = 20;
        fast.pos = [0.0, -500.0, 551.0];
        let mut slow = fast.clone();
        slow.frame = 24;
        let (Eta::Frames(e_fast), Eta::Frames(e_slow)) =
            (obj.eta(&fast, &start, &mut mem), obj.eta(&slow, &start, &mut mem))
        else {
            panic!("speed mode must NOT short-circuit StarApproach at 450u/23u/f threshold");
        };
        assert!(e_slow - e_fast > 3.5, "27.55 u/f ({e_fast:.2}) must beat 23 u/f ({e_slow:.2}) by ~4f");

        // And when arriving at a 90° offset, a pre-turned state (angle_vel[1] > 0) beats un-turned state!
        let mut unturned = fast.clone();
        unturned.yaw = -16384; // facing -X, needs +90° turn toward +Z
        unturned.angle_vel[1] = 0;
        let mut preturned = unturned.clone();
        preturned.angle_vel[1] = 400;
        let (Eta::Frames(e_un), Eta::Frames(e_pre)) =
            (obj.eta(&unturned, &start, &mut mem), obj.eta(&preturned, &start, &mut mem))
        else {
            panic!("expected finite ETAs");
        };
        assert!(e_pre < e_un - 2.0, "pre-turned angle_vel[1]=400 ({e_pre:.2}) must beat un-turned ({e_un:.2})");

        // done_frames in speed mode penalizes slow arrival (dt - traveled/27.55) while optimal scores ~0.
        let mut arr_fast = start.clone();
        arr_fast.frame = 36;
        arr_fast.pos = star_pos;
        let mut arr_slow = arr_fast.clone();
        arr_slow.frame = 43;
        assert!(obj.done_frames(&arr_fast, &mem) < 0.5);
        assert!(obj.done_frames(&arr_slow, &mem) > 6.0);
    }

    #[test]
    fn swim_pre_plunge_entry_yaw_rewards_aligned_water_entry_for_ddd_s6() {
        use crate::extra::tech::testkit::{obj, with};

        // DDD:S6 NE corner ramp (y=+215.3, z=-4020, wl=0) plunging toward submerged cage star (-2030, -3700, -2780).
        // Target swim yaw from (2800, -4020) toward (0, -4095) is ~ -16,384 (-90 deg, -X).
        let mut star = obj("bhvStar", 1, [0.0, -3700.0, -4095.0], 0, 0);
        star.interact_type = INTERACT_STAR_OR_KEY;
        star.beh_params = 5 << 24;
        let mut ramp = with(st(LEVEL_DDD, 2, [2800.0, 215.0, -4020.0], ACT_WALKING), vec![star]);
        ramp.water_level = 0;
        ramp.floor_y = 215.0;
        ramp.yaw = -28_658; // 7310M awkward yaw requiring ~39f of 16/f^2 underwater turn

        let mut out = Vec::new();
        generate_level(&ramp, &mut out);
        assert_eq!(out.len(), 1, "pre-plunge ramp above water with submerged star must emit Swim::Breaststroke PrePlunge");
        let dir = &out[0];
        assert_eq!(dir.kind(), "Swim::Breaststroke");
        assert!(dir.key().contains("plunge"), "got {}", dir.key());

        let mut mem = Mem::default();
        let Eta::Frames(e_bad_yaw) = dir.eta(&ramp, &ramp, &mut mem) else {
            panic!("expected finite pre-plunge ETA");
        };

        // Same position/height, but entering closer to target swim yaw (-17,098) -> strictly better ETA!
        let mut better_yaw = ramp.clone();
        better_yaw.yaw = -17_098;
        let Eta::Frames(e_good_yaw) = dir.eta(&better_yaw, &ramp, &mut mem) else {
            panic!("expected finite pre-plunge ETA");
        };
        assert!(
            e_good_yaw < e_bad_yaw - 8.0,
            "aligned pre-plunge entry yaw ({e_good_yaw:.2}) must strictly beat -28,658 yaw ({e_bad_yaw:.2})"
        );

        // Seamless transition once submerged into breaststroke swimming toward star -> Eta::Done on arrival.
        let mut submerged = better_yaw.clone();
        submerged.action = ACT_BREASTSTROKE;
        submerged.pos = [0.0, -3700.0, -4095.0];
        assert_eq!(dir.eta(&submerged, &ramp, &mut mem), Eta::Done);
    }
}
