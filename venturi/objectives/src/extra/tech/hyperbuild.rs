//! Wall-pin negative-speed builders & carry/redirect directives exploiting exact
//! audited SM64 C-source mechanics (`mario.c`, `mario_actions_moving.c`,
//! `mario_actions_airborne.c`):
//!
//! - `Tech::HyperCrawl` (`hypercrawl`, `ACT_CRAWLING` `0x0400_8448`): holds `Z` +
//!   uphill stick on non-sliding slopes (shallow water or sub-slip slope where
//!   `slopeAccel * steepness > 1.1f`, e.g. WF `SURFACE_SLIPPERY` `0x14` `ny=0.8289`
//!   -> `-0.410 u/f²`), exploits `GROUND_STEP_HIT_WALL` clamping only `fv > 10.0f`
//!   (never negative) to build unbounded negative `forwardVel`.
//! - `Tech::HyperWalkBuild` (`hyperwalkbuild`, `ACT_WALKING` `0x0400_0440`) &
//!   `Tech::HyperHoldWalk` (`hyperholdwalk`, `ACT_HOLD_WALKING` / `ACT_HOLD_HEAVY_WALKING`):
//!   exploits `update_walking_speed()` missing negative clamp (`> 48.0f` only) +
//!   asymmetric wall-hit clamps (`> 6.0f` / `> 16.0f` / `> 10.0f` only).
//! - `Tech::HyperShell` (`hypershell`, `ACT_RIDING_SHELL_GROUND` `0x2081_0446`):
//!   exploits `update_shell_speed()` having NO `should_begin_sliding()` check (works
//!   even on `TERRAIN_SLIDE`!) and only clamping `fv > 64.0f` while avoiding wall
//!   dismount (`GROUND_STEP_HIT_WALL` -> `ACT_BACKWARD_GROUND_KB`).
//! - `Tech::SlopeCarryRedirect` (`slopecarry`): speed-carry & corner-redirect overlay
//!   exploiting `common_landing_action` (zero friction on any slope + wall-hit preserves
//!   `fv`, with `ACT_*_LAND_STOP` cancellation), `act_decelerating` (`C-Up` bypass +
//!   `VERY_SLIPPERY` wall bounce), `act_turning_around` / `act_finish_turning_around`
//!   (ignores `GROUND_STEP_HIT_WALL`), and `act_crouch_slide -> ACT_SLIDE_KICK`
//!   (preserves uncapped positive `forwardVel` into `+370.5u` `g=-2.0` bounce).

use std::f32::consts::{PI, TAU};
use std::sync::Arc;

use obrrt_core::buttons::{A_BUTTON, B_BUTTON, U_CBUTTONS, Z_TRIG};
use obrrt_core::layout::ACT_FLAG_SWIMMING;
use obrrt_core::{DenseKeep, Eta, GaBudget, GamePad, Mem, Objective, PadOverlay, Precision, St};

use super::cupbraking::{
    BrakingBypass, FloorClass, classify_braking_bypass, crawl_floor_class, floor_class,
    is_shallow_water_state, is_slippery, is_slope, slope_accel_coef,
};
use crate::moves::slide::slide_zone;

// SM64 action IDs (include/sm64.h).
pub const ACT_IDLE: u32 = 0x0C40_0201;
pub const ACT_HOLD_IDLE: u32 = 0x0800_0207;
pub const ACT_HOLD_HEAVY_IDLE: u32 = 0x0800_0208;
pub const ACT_CROUCHING: u32 = 0x0C00_8220;
pub const ACT_START_CRAWLING: u32 = 0x0C00_8223;
pub const ACT_STOP_CRAWLING: u32 = 0x0C00_8224;
pub const ACT_JUMP_LAND_STOP: u32 = 0x0C00_0230;
pub const ACT_DOUBLE_JUMP_LAND_STOP: u32 = 0x0C00_0231;
pub const ACT_FREEFALL_LAND_STOP: u32 = 0x0C00_0232;
pub const ACT_LONG_JUMP_LAND_STOP: u32 = 0x0800_023B;

pub const ACT_WALKING: u32 = 0x0400_0440;
pub const ACT_HOLD_WALKING: u32 = 0x0000_0442;
pub const ACT_TURNING_AROUND: u32 = 0x0000_0443;
pub const ACT_FINISH_TURNING_AROUND: u32 = 0x0000_0444;
pub const ACT_BRAKING: u32 = 0x0400_0445;
pub const ACT_RIDING_SHELL_GROUND: u32 = 0x2081_0446;
pub const ACT_HOLD_HEAVY_WALKING: u32 = 0x0000_0447;
pub const ACT_CRAWLING: u32 = 0x0400_8448;
pub const ACT_DECELERATING: u32 = 0x0400_044A;
pub const ACT_BUTT_SLIDE: u32 = 0x0084_0452;
pub const ACT_STOMACH_SLIDE: u32 = 0x008C_0453;
pub const ACT_CROUCH_SLIDE: u32 = 0x0480_8459;
pub const ACT_JUMP_LAND: u32 = 0x0400_0470;
pub const ACT_FREEFALL_LAND: u32 = 0x0400_0471;
pub const ACT_DOUBLE_JUMP_LAND: u32 = 0x0400_0472;
pub const ACT_LONG_JUMP_LAND: u32 = 0x0000_0479;
pub const ACT_FREEFALL: u32 = 0x0100_088C;
pub const ACT_BUTT_SLIDE_AIR: u32 = 0x0300_088E;
pub const ACT_RIDING_SHELL_JUMP: u32 = 0x0281_089A;
pub const ACT_RIDING_SHELL_FALL: u32 = 0x0081_089B;
pub const ACT_SLIDE_KICK: u32 = 0x0180_08AA;

/// Backward walking / crawling / shell positive recovery per frame (`update_walking_speed` / `update_shell_speed`).
pub const WALK_BACKWARD_ACCEL: f32 = 1.1;

/// Default hyperspeed build target (`|fv| >= 150` hands off cleanly to `Tech::HyperWalk`).
const TARGET_BUILD_SPD: f32 = 150.0;
const MIN_CARRY_SPD: f32 = 60.0;

/// Exact net per-frame negative acceleration (`< 0.0`) for `ACT_CRAWLING` facing uphill.
/// Respects `mario.c:427` (`Default` with `ny > 0.5` downgrades to `NotSlippery`) and
/// requires `should_begin_sliding()` to be bypassed via `SubSlipNeutral` or `ShallowWater`
/// (`C-Up` exits `ACT_CRAWLING` via `ACT_STOP_CRAWLING`).
pub fn crawl_net_dv(
    floor_type: i16,
    normal: [f32; 3],
    slide_terrain: bool,
    shallow_water: bool,
) -> Option<f32> {
    let ny = normal[1];
    if ny <= 0.01 || ny >= 1.0 {
        return None;
    }
    let class = crawl_floor_class(floor_type, ny, slide_terrain);
    if !is_slope(ny, class, slide_terrain) {
        return None;
    }
    let slippery = is_slippery(ny, class, slide_terrain);
    if slippery && !shallow_water {
        return None;
    }
    let steepness = normal[0].hypot(normal[2]);
    let slope_acc = slope_accel_coef(class) * steepness;
    let dv = WALK_BACKWARD_ACCEL - slope_acc;
    (dv < 0.0).then_some(dv)
}

/// Exact net per-frame negative acceleration (`< 0.0`) for `ACT_WALKING`, `ACT_HOLD_WALKING`,
/// and `ACT_HOLD_HEAVY_WALKING` facing uphill (`update_walking_speed`, no `ACT_CRAWLING`
/// floor-class downgrade). Requires `should_begin_sliding()` bypassed (`!slippery || shallow_water`).
pub fn walk_build_net_dv(
    floor_type: i16,
    normal: [f32; 3],
    slide_terrain: bool,
    shallow_water: bool,
) -> Option<f32> {
    let ny = normal[1];
    if ny <= 0.01 || ny >= 1.0 {
        return None;
    }
    let class = floor_class(floor_type, slide_terrain);
    if !is_slope(ny, class, slide_terrain) {
        return None;
    }
    let slippery = is_slippery(ny, class, slide_terrain);
    if slippery && !shallow_water {
        return None;
    }
    let steepness = normal[0].hypot(normal[2]);
    let slope_acc = slope_accel_coef(class) * steepness;
    let dv = WALK_BACKWARD_ACCEL - slope_acc;
    (dv < 0.0).then_some(dv)
}

/// Exact net per-frame negative acceleration (`< 0.0`) for `ACT_RIDING_SHELL_GROUND`
/// facing uphill (`update_shell_speed`). Has NO `should_begin_sliding()` check (works on
/// `TERRAIN_SLIDE` too!), but requires `above_water` (`floor_y >= water_level`) because
/// shells flatten onto `gWaterSurfacePseudoFloor` over water.
pub fn shell_net_dv(
    floor_type: i16,
    normal: [f32; 3],
    slide_terrain: bool,
    above_water: bool,
) -> Option<f32> {
    if !above_water {
        return None;
    }
    let ny = normal[1];
    if ny <= 0.01 || ny >= 1.0 {
        return None;
    }
    let class = floor_class(floor_type, slide_terrain);
    if !is_slope(ny, class, slide_terrain) {
        return None;
    }
    let steepness = normal[0].hypot(normal[2]);
    let slope_acc = slope_accel_coef(class) * steepness;
    let dv = WALK_BACKWARD_ACCEL - slope_acc;
    (dv < 0.0).then_some(dv)
}

fn downhill_yaw(normal: [f32; 3]) -> i16 {
    (normal[0].atan2(normal[2]) * 32768.0 / PI).round() as i32 as i16
}

fn uphill_yaw(normal: [f32; 3]) -> i16 {
    downhill_yaw(normal).wrapping_add(i16::MIN)
}

fn facing_uphill(yaw: i16, normal: [f32; 3]) -> bool {
    let down = downhill_yaw(normal);
    down.wrapping_sub(yaw).unsigned_abs() >= 0x4000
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

fn genome_stick_yaw(s: &St, g: GamePad) -> Option<i16> {
    let (x, y) = (g.stick_x as f32, g.stick_y as f32);
    if x * x + y * y < 30.0 * 30.0 {
        return None;
    }
    let rel = (x.atan2(-y) * 32768.0 / PI).round() as i32 as i16;
    Some(s.cam_yaw.wrapping_add(rel))
}

/// Perturb `base_yaw` toward the genome stick direction, clamped within `±max_offset`
/// so GA can fine-tune wall-pin alignment without leaving the uphill hemisphere.
fn aimed_uphill_stick(s: &St, g: GamePad, base_yaw: i16, max_offset: i16) -> (i8, i8) {
    let yaw = match genome_stick_yaw(s, g) {
        Some(gy) => {
            let delta = gy.wrapping_sub(base_yaw).clamp(-max_offset, max_offset);
            base_yaw.wrapping_add(delta)
        }
        None => base_yaw,
    };
    stick_along(s, yaw)
}

fn cell_of(pos: [f32; 3]) -> [i32; 3] {
    [
        (pos[0] / 500.0).floor() as i32,
        (pos[1] / 500.0).floor() as i32,
        (pos[2] / 500.0).floor() as i32,
    ]
}

// ===========================================================================
// 1. Tech::HyperCrawl (ACT_CRAWLING, 0x0400_8448)
// ===========================================================================

pub struct HyperCrawl {
    zone: (u16, u8),
    cell: [i32; 3],
    target_spd: f32,
}

impl HyperCrawl {
    pub fn generate(b: &St, out: &mut Vec<Arc<dyn Objective>>) {
        if !b.alive() || !b.controllable() || b.holding || b.action & ACT_FLAG_SWIMMING != 0 {
            return;
        }
        let slide = slide_zone(b.zone());
        let shallow = is_shallow_water_state(b);
        if crawl_net_dv(b.floor_type, b.floor_normal, slide, shallow).is_none() {
            return;
        }
        let target_spd = if b.forward_vel <= -(TARGET_BUILD_SPD - 10.0) {
            260.0
        } else {
            TARGET_BUILD_SPD
        };
        out.push(Arc::new(Self {
            zone: b.zone(),
            cell: cell_of(b.pos),
            target_spd,
        }));
    }
}

impl Objective for HyperCrawl {
    fn kind(&self) -> &'static str {
        "Tech::HyperCrawl"
    }
    fn allows_spatial_snap(&self) -> bool {
        false
    }

    fn key(&self) -> String {
        format!(
            "hypercrawl:{}_{}:{},{},{}:{}",
            self.zone.0, self.zone.1, self.cell[0], self.cell[1], self.cell[2], self.target_spd as i32
        )
    }

    fn obj_weight(&self, _: &St) -> f64 {
        22.0
    }

    fn base_criteria(&self, s: &St) -> bool {
        if s.zone() != self.zone || !s.alive() || !s.controllable() || s.holding || s.action & ACT_FLAG_SWIMMING != 0 {
            return false;
        }
        let slide = slide_zone(s.zone());
        let shallow = is_shallow_water_state(s);
        crawl_net_dv(s.floor_type, s.floor_normal, slide, shallow).is_some()
    }

    fn dense_keep(&self) -> DenseKeep {
        DenseKeep::Every { n: 2, air: true }
    }

    fn precision(&self) -> Precision {
        Precision::Precise
    }

    fn ga_budget(&self) -> Option<GaBudget> {
        Some(GaBudget {
            population: 32,
            generations: 8,
            horizon: 260,
        })
    }

    fn pad_overlay(&self) -> Option<PadOverlay> {
        let target_spd = self.target_spd;
        Some(PadOverlay::new(move |traj, _played, g| {
            let Some(s) = traj.last() else {
                return g;
            };
            let up = uphill_yaw(s.floor_normal);
            if s.forward_vel <= -target_spd {
                // Reached target negative speed: release Z and let genome steer turn/escape!
                let (sx, sy) = genome_stick_yaw(s, g)
                    .map(|y| stick_along(s, y))
                    .unwrap_or_else(|| stick_along(s, up));
                return GamePad::new(0, sx, sy);
            }
            // Hold Z + non-zero uphill stick (never C-Up, never neutral stick, never A/B).
            let (sx, sy) = aimed_uphill_stick(s, g, up, 0x2000);
            GamePad::new(Z_TRIG, sx, sy)
        }))
    }

    fn eta(&self, s: &St, start: &St, _mem: &mut Mem) -> Eta {
        if s.zone() != self.zone
            || !s.alive()
            || s.holding
            || s.action & ACT_FLAG_SWIMMING != 0
            || matches!(s.action, ACT_BUTT_SLIDE | ACT_STOMACH_SLIDE)
        {
            return Eta::Lost;
        }
        let neg_spd = (-s.forward_vel).max(0.0);
        if (s.action == ACT_CRAWLING && neg_spd >= self.target_spd)
            || (matches!(s.action, ACT_STOP_CRAWLING | ACT_WALKING | ACT_FREEFALL)
                && neg_spd >= (self.target_spd - 5.0).max(80.0)
                && start.forward_vel > -(self.target_spd - 15.0))
        {
            return Eta::Done;
        }
        let slide = slide_zone(s.zone());
        let shallow = is_shallow_water_state(s);
        let rate = crawl_net_dv(s.floor_type, s.floor_normal, slide, shallow)
            .map(|dv| (-dv).max(0.1))
            .unwrap_or(0.25);
        let base_frames = (self.target_spd / rate) as f64;
        if s.action == ACT_CRAWLING {
            if s.forward_vel < 0.0 && facing_uphill(s.yaw, s.floor_normal) {
                let rem = (self.target_spd - neg_spd).max(0.0);
                return Eta::Frames((rem / rate) as f64 + 1.0);
            }
            let yaw_pen = if facing_uphill(s.yaw, s.floor_normal) { 0.0 } else { 8.0 };
            return Eta::Frames(base_frames + 6.0 + yaw_pen + s.forward_vel.max(0.0) as f64 * 0.5);
        }
        if matches!(s.action, ACT_START_CRAWLING | ACT_CROUCHING) {
            return Eta::Frames(base_frames + 16.0);
        }
        Eta::Frames(base_frames + 24.0)
    }
}

// ===========================================================================
// 2. Tech::HyperWalkBuild (ACT_WALKING) & Tech::HyperHoldWalk (ACT_HOLD_*WALKING)
// ===========================================================================

pub struct HyperWalkBuild {
    zone: (u16, u8),
    cell: [i32; 3],
    target_spd: f32,
}

impl HyperWalkBuild {
    pub fn generate(b: &St, out: &mut Vec<Arc<dyn Objective>>) {
        if !b.alive() || !b.controllable() || b.holding || b.action & ACT_FLAG_SWIMMING != 0 {
            return;
        }
        let slide = slide_zone(b.zone());
        let shallow = is_shallow_water_state(b);
        if walk_build_net_dv(b.floor_type, b.floor_normal, slide, shallow).is_none() {
            return;
        }
        let target_spd = if b.forward_vel <= -(TARGET_BUILD_SPD - 10.0) {
            260.0
        } else {
            TARGET_BUILD_SPD
        };
        out.push(Arc::new(Self {
            zone: b.zone(),
            cell: cell_of(b.pos),
            target_spd,
        }));
    }
}

impl Objective for HyperWalkBuild {
    fn kind(&self) -> &'static str {
        "Tech::HyperWalkBuild"
    }
    fn allows_spatial_snap(&self) -> bool {
        false
    }

    fn key(&self) -> String {
        format!(
            "hyperwalkbuild:{}_{}:{},{},{}:{}",
            self.zone.0, self.zone.1, self.cell[0], self.cell[1], self.cell[2], self.target_spd as i32
        )
    }

    fn obj_weight(&self, _: &St) -> f64 {
        22.0
    }

    fn base_criteria(&self, s: &St) -> bool {
        if s.zone() != self.zone || !s.alive() || !s.controllable() || s.holding || s.action & ACT_FLAG_SWIMMING != 0 {
            return false;
        }
        let slide = slide_zone(s.zone());
        let shallow = is_shallow_water_state(s);
        walk_build_net_dv(s.floor_type, s.floor_normal, slide, shallow).is_some()
    }

    fn dense_keep(&self) -> DenseKeep {
        DenseKeep::Every { n: 2, air: true }
    }

    fn precision(&self) -> Precision {
        Precision::Precise
    }

    fn ga_budget(&self) -> Option<GaBudget> {
        Some(GaBudget {
            population: 32,
            generations: 8,
            horizon: 260,
        })
    }

    fn pad_overlay(&self) -> Option<PadOverlay> {
        let target_spd = self.target_spd;
        Some(PadOverlay::new(move |traj, _played, g| {
            let Some(s) = traj.last() else {
                return g;
            };
            let up = uphill_yaw(s.floor_normal);
            if s.forward_vel <= -target_spd {
                // Reached target negative speed: steer toward genome release heading.
                let (sx, sy) = genome_stick_yaw(s, g)
                    .map(|y| stick_along(s, y))
                    .unwrap_or_else(|| stick_along(s, up));
                return GamePad::new(0, sx, sy);
            }
            // Hold uphill stick with zero buttons so update_walking_speed + push_or_sidle_wall
            // (> 6.0f positive-only clamp) builds unbounded negative forwardVel!
            let (sx, sy) = aimed_uphill_stick(s, g, up, 0x2000);
            GamePad::new(0, sx, sy)
        }))
    }

    fn eta(&self, s: &St, start: &St, _mem: &mut Mem) -> Eta {
        if s.zone() != self.zone
            || !s.alive()
            || s.holding
            || s.action & ACT_FLAG_SWIMMING != 0
            || matches!(s.action, ACT_BUTT_SLIDE | ACT_STOMACH_SLIDE)
        {
            return Eta::Lost;
        }
        let neg_spd = (-s.forward_vel).max(0.0);
        if (s.action == ACT_WALKING && neg_spd >= self.target_spd)
            || (s.action == ACT_FREEFALL
                && neg_spd >= (self.target_spd - 5.0).max(80.0)
                && start.forward_vel > -(self.target_spd - 15.0))
        {
            return Eta::Done;
        }
        let slide = slide_zone(s.zone());
        let shallow = is_shallow_water_state(s);
        let rate = walk_build_net_dv(s.floor_type, s.floor_normal, slide, shallow)
            .map(|dv| (-dv).max(0.1))
            .unwrap_or(0.25);
        let base_frames = (self.target_spd / rate) as f64;
        if s.action == ACT_WALKING {
            if s.forward_vel < 0.0 && facing_uphill(s.yaw, s.floor_normal) {
                let rem = (self.target_spd - neg_spd).max(0.0);
                return Eta::Frames((rem / rate) as f64 + 1.0);
            }
            let yaw_pen = if facing_uphill(s.yaw, s.floor_normal) { 0.0 } else { 8.0 };
            return Eta::Frames(base_frames + 6.0 + yaw_pen + s.forward_vel.max(0.0) as f64 * 0.5);
        }
        Eta::Frames(base_frames + 20.0)
    }
}

pub struct HyperHoldWalk {
    zone: (u16, u8),
    cell: [i32; 3],
    target_spd: f32,
}

fn is_hold_walk_action(a: u32) -> bool {
    matches!(
        a,
        ACT_HOLD_WALKING | ACT_HOLD_HEAVY_WALKING | ACT_HOLD_IDLE | ACT_HOLD_HEAVY_IDLE
    )
}

impl HyperHoldWalk {
    pub fn generate(b: &St, out: &mut Vec<Arc<dyn Objective>>) {
        if !b.alive() || !b.controllable() || !b.holding || b.action & ACT_FLAG_SWIMMING != 0 {
            return;
        }
        if !is_hold_walk_action(b.action) {
            return;
        }
        let slide = slide_zone(b.zone());
        let shallow = is_shallow_water_state(b);
        if walk_build_net_dv(b.floor_type, b.floor_normal, slide, shallow).is_none() {
            return;
        }
        let target_spd = if b.forward_vel <= -(TARGET_BUILD_SPD - 10.0) {
            260.0
        } else {
            TARGET_BUILD_SPD
        };
        out.push(Arc::new(Self {
            zone: b.zone(),
            cell: cell_of(b.pos),
            target_spd,
        }));
    }
}

impl Objective for HyperHoldWalk {
    fn kind(&self) -> &'static str {
        "Tech::HyperHoldWalk"
    }
    fn allows_spatial_snap(&self) -> bool {
        false
    }

    fn key(&self) -> String {
        format!(
            "hyperholdwalk:{}_{}:{},{},{}:{}",
            self.zone.0, self.zone.1, self.cell[0], self.cell[1], self.cell[2], self.target_spd as i32
        )
    }

    fn obj_weight(&self, _: &St) -> f64 {
        22.0
    }

    fn base_criteria(&self, s: &St) -> bool {
        if s.zone() != self.zone
            || !s.alive()
            || !s.controllable()
            || !s.holding
            || !is_hold_walk_action(s.action)
            || s.action & ACT_FLAG_SWIMMING != 0
        {
            return false;
        }
        let slide = slide_zone(s.zone());
        let shallow = is_shallow_water_state(s);
        walk_build_net_dv(s.floor_type, s.floor_normal, slide, shallow).is_some()
    }

    fn dense_keep(&self) -> DenseKeep {
        DenseKeep::Every { n: 2, air: true }
    }

    fn precision(&self) -> Precision {
        Precision::Precise
    }

    fn ga_budget(&self) -> Option<GaBudget> {
        Some(GaBudget {
            population: 32,
            generations: 8,
            horizon: 260,
        })
    }

    fn pad_overlay(&self) -> Option<PadOverlay> {
        let target_spd = self.target_spd;
        Some(PadOverlay::new(move |traj, _played, g| {
            let Some(s) = traj.last() else {
                return g;
            };
            let up = uphill_yaw(s.floor_normal);
            if s.forward_vel <= -target_spd {
                // Keep zero buttons (never drop/throw held object!) and steer genome direction.
                let (sx, sy) = genome_stick_yaw(s, g)
                    .map(|y| stick_along(s, y))
                    .unwrap_or_else(|| stick_along(s, up));
                return GamePad::new(0, sx, sy);
            }
            // Zero buttons: B throws, Z drops, A jumps — only non-zero uphill stick!
            let (sx, sy) = aimed_uphill_stick(s, g, up, 0x2000);
            GamePad::new(0, sx, sy)
        }))
    }

    fn eta(&self, s: &St, _start: &St, _mem: &mut Mem) -> Eta {
        if s.zone() != self.zone
            || !s.alive()
            || !s.holding
            || s.action & ACT_FLAG_SWIMMING != 0
        {
            return Eta::Lost;
        }
        let neg_spd = (-s.forward_vel).max(0.0);
        if matches!(s.action, ACT_HOLD_WALKING | ACT_HOLD_HEAVY_WALKING) && neg_spd >= self.target_spd {
            return Eta::Done;
        }
        let slide = slide_zone(s.zone());
        let shallow = is_shallow_water_state(s);
        let rate = walk_build_net_dv(s.floor_type, s.floor_normal, slide, shallow)
            .map(|dv| (-dv).max(0.1))
            .unwrap_or(0.25);
        let base_frames = (self.target_spd / rate) as f64;
        if matches!(s.action, ACT_HOLD_WALKING | ACT_HOLD_HEAVY_WALKING) {
            if s.forward_vel < 0.0 && facing_uphill(s.yaw, s.floor_normal) {
                let rem = (self.target_spd - neg_spd).max(0.0);
                return Eta::Frames((rem / rate) as f64 + 1.0);
            }
            let yaw_pen = if facing_uphill(s.yaw, s.floor_normal) { 0.0 } else { 8.0 };
            return Eta::Frames(base_frames + 6.0 + yaw_pen + s.forward_vel.max(0.0) as f64 * 0.5);
        }
        Eta::Frames(base_frames + 18.0)
    }
}

// ===========================================================================
// 3. Tech::HyperShell (ACT_RIDING_SHELL_GROUND, 0x2081_0446)
// ===========================================================================

pub struct HyperShell {
    zone: (u16, u8),
    cell: [i32; 3],
    target_spd: f32,
}

fn is_shell_action(a: u32) -> bool {
    matches!(a, ACT_RIDING_SHELL_GROUND | ACT_RIDING_SHELL_JUMP | ACT_RIDING_SHELL_FALL)
}

impl HyperShell {
    pub fn generate(b: &St, out: &mut Vec<Arc<dyn Objective>>) {
        if !b.alive() || !b.controllable() || !is_shell_action(b.action) {
            return;
        }
        let above_water = b.floor_y >= b.water_level as f32;
        let slide = slide_zone(b.zone());
        if shell_net_dv(b.floor_type, b.floor_normal, slide, above_water).is_none()
            && b.forward_vel > -20.0
        {
            return;
        }
        let target_spd = if b.forward_vel <= -(TARGET_BUILD_SPD - 10.0) {
            260.0
        } else {
            TARGET_BUILD_SPD
        };
        out.push(Arc::new(Self {
            zone: b.zone(),
            cell: cell_of(b.pos),
            target_spd,
        }));
    }
}

impl Objective for HyperShell {
    fn kind(&self) -> &'static str {
        "Tech::HyperShell"
    }
    fn allows_spatial_snap(&self) -> bool {
        false
    }

    fn key(&self) -> String {
        format!(
            "hypershell:{}_{}:{},{},{}:{}",
            self.zone.0, self.zone.1, self.cell[0], self.cell[1], self.cell[2], self.target_spd as i32
        )
    }

    fn obj_weight(&self, _: &St) -> f64 {
        24.0
    }

    fn base_criteria(&self, s: &St) -> bool {
        if s.zone() != self.zone || !s.alive() || !s.controllable() || !is_shell_action(s.action) {
            return false;
        }
        let above_water = s.floor_y >= s.water_level as f32;
        if !above_water {
            return false;
        }
        let slide = slide_zone(s.zone());
        shell_net_dv(s.floor_type, s.floor_normal, slide, true).is_some() || s.forward_vel <= -20.0
    }

    fn dense_keep(&self) -> DenseKeep {
        DenseKeep::Every { n: 2, air: true }
    }

    fn precision(&self) -> Precision {
        Precision::Precise
    }

    fn ga_budget(&self) -> Option<GaBudget> {
        Some(GaBudget {
            population: 32,
            generations: 8,
            horizon: 240,
        })
    }

    fn pad_overlay(&self) -> Option<PadOverlay> {
        let target_spd = self.target_spd;
        Some(PadOverlay::new(move |traj, _played, g| {
            let Some(s) = traj.last() else {
                return g;
            };
            let up = uphill_yaw(s.floor_normal);
            // NEVER press Z (dismounts shell!). Avoid walls by steering tangent away from wall normal
            // while staying within the uphill hemisphere (|floorDYaw| >= 0x4000).
            let mut desired = up;
            if let Some(wn) = s.wall_normal {
                let wall_yaw = downhill_yaw(wn);
                // Motion is backwards (`yaw + 0x8000`); steering faceAngle opposite wall_normal
                // drives backwards motion along wall_normal (away from the wall!).
                let away_face = wall_yaw.wrapping_add(i16::MIN);
                let delta = away_face.wrapping_sub(up).clamp(-0x3000, 0x3000);
                desired = up.wrapping_add(delta);
            }
            if s.forward_vel <= -target_spd {
                let (sx, sy) = genome_stick_yaw(s, g)
                    .map(|y| stick_along(s, y))
                    .unwrap_or_else(|| stick_along(s, desired));
                return GamePad::new(g.button & A_BUTTON, sx, sy);
            }
            let (sx, sy) = aimed_uphill_stick(s, g, desired, 0x2800);
            GamePad::new(0, sx, sy)
        }))
    }

    fn eta(&self, s: &St, _start: &St, _mem: &mut Mem) -> Eta {
        if s.zone() != self.zone
            || !s.alive()
            || !is_shell_action(s.action)
            || s.floor_y < s.water_level as f32
        {
            return Eta::Lost;
        }
        let neg_spd = (-s.forward_vel).max(0.0);
        if neg_spd >= self.target_spd {
            return Eta::Done;
        }
        let slide = slide_zone(s.zone());
        let rate = shell_net_dv(s.floor_type, s.floor_normal, slide, true)
            .map(|dv| (-dv).max(0.2))
            .unwrap_or(0.5);
        let wall_pen = if s.wall_normal.is_some() { 10.0 } else { 0.0 };
        if s.action == ACT_RIDING_SHELL_GROUND && s.forward_vel < 0.0 && facing_uphill(s.yaw, s.floor_normal) {
            let rem = (self.target_spd - neg_spd).max(0.0);
            return Eta::Frames((rem / rate) as f64 + 1.0 + wall_pen);
        }
        let base_frames = (self.target_spd / rate) as f64;
        let yaw_pen = if facing_uphill(s.yaw, s.floor_normal) { 0.0 } else { 8.0 };
        Eta::Frames(base_frames + 6.0 + yaw_pen + wall_pen + s.forward_vel.max(0.0) as f64 * 0.4)
    }
}

// ===========================================================================
// 4. Tech::SlopeCarryRedirect (common_landing_action, act_decelerating,
//    act_turning_around/finish_turning_around, act_crouch_slide -> ACT_SLIDE_KICK)
// ===========================================================================

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum CarryMode {
    /// Zero-friction slope landing carry, C-Up decelerating wall-preserve,
    /// and wall-ignoring turnaround redirect.
    SlopeCarry,
    /// Uncapped `ACT_CROUCH_SLIDE -> ACT_SLIDE_KICK` (+370.5u `g=-2.0` bounce) launch.
    SlideKickBounce,
}

impl CarryMode {
    const fn tag(self) -> &'static str {
        match self {
            Self::SlopeCarry => "carry",
            Self::SlideKickBounce => "slidekick",
        }
    }
}

pub struct SlopeCarryRedirect {
    zone: (u16, u8),
    cell: [i32; 3],
    mode: CarryMode,
}

fn is_landing_action(a: u32) -> bool {
    matches!(
        a,
        ACT_JUMP_LAND | ACT_DOUBLE_JUMP_LAND | ACT_FREEFALL_LAND | ACT_LONG_JUMP_LAND
    )
}

fn is_land_stop_action(a: u32) -> bool {
    matches!(
        a,
        ACT_JUMP_LAND_STOP | ACT_DOUBLE_JUMP_LAND_STOP | ACT_FREEFALL_LAND_STOP | ACT_LONG_JUMP_LAND_STOP
    )
}

fn is_carry_action(a: u32) -> bool {
    is_landing_action(a)
        || is_land_stop_action(a)
        || matches!(
            a,
            ACT_DECELERATING
                | ACT_TURNING_AROUND
                | ACT_FINISH_TURNING_AROUND
                | ACT_CROUCH_SLIDE
                | ACT_SLIDE_KICK
                | ACT_WALKING
                | ACT_BRAKING
                | ACT_FREEFALL
                | ACT_BUTT_SLIDE_AIR
        )
}

impl SlopeCarryRedirect {
    pub fn generate(b: &St, out: &mut Vec<Arc<dyn Objective>>) {
        if !b.alive() || !b.controllable() || b.holding || b.action & ACT_FLAG_SWIMMING != 0 {
            return;
        }
        if b.forward_vel.abs() < MIN_CARRY_SPD || !is_carry_action(b.action) {
            return;
        }
        let cell = cell_of(b.pos);
        out.push(Arc::new(Self {
            zone: b.zone(),
            cell,
            mode: CarryMode::SlopeCarry,
        }));
        if b.forward_vel >= MIN_CARRY_SPD
            && matches!(b.action, ACT_CROUCH_SLIDE | ACT_SLIDE_KICK | ACT_WALKING | ACT_DECELERATING)
        {
            out.push(Arc::new(Self {
                zone: b.zone(),
                cell,
                mode: CarryMode::SlideKickBounce,
            }));
        }
    }
}

impl Objective for SlopeCarryRedirect {
    fn kind(&self) -> &'static str {
        "Tech::SlopeCarryRedirect"
    }
    fn allows_spatial_snap(&self) -> bool {
        false
    }

    fn key(&self) -> String {
        format!(
            "slopecarry:{}:{}_{}:{},{},{}",
            self.mode.tag(),
            self.zone.0,
            self.zone.1,
            self.cell[0],
            self.cell[1],
            self.cell[2]
        )
    }

    fn obj_weight(&self, _: &St) -> f64 {
        24.0
    }

    fn base_criteria(&self, s: &St) -> bool {
        if s.zone() != self.zone
            || !s.alive()
            || !s.controllable()
            || s.holding
            || s.action & ACT_FLAG_SWIMMING != 0
            || !is_carry_action(s.action)
        {
            return false;
        }
        match self.mode {
            CarryMode::SlopeCarry => s.forward_vel.abs() >= MIN_CARRY_SPD,
            CarryMode::SlideKickBounce => s.forward_vel >= MIN_CARRY_SPD,
        }
    }

    fn dense_keep(&self) -> DenseKeep {
        DenseKeep::Every { n: 1, air: true }
    }

    fn precision(&self) -> Precision {
        Precision::Precise
    }

    fn ga_budget(&self) -> Option<GaBudget> {
        Some(GaBudget {
            population: 32,
            generations: 6,
            horizon: 160,
        })
    }

    fn pad_overlay(&self) -> Option<PadOverlay> {
        let mode = self.mode;
        Some(PadOverlay::new(move |traj, played, g| {
            let Some(s) = traj.last() else {
                return g;
            };
            let last_btn = played.last().map_or(0, |p| p.button);
            let fresh_b = last_btn & B_BUTTON == 0;
            let slide = slide_zone(s.zone());
            let shallow = is_shallow_water_state(s);
            let fclass = floor_class(s.floor_type, slide);
            let on_slope = is_slope(s.floor_normal[1], fclass, slide);
            let slippery = is_slippery(s.floor_normal[1], fclass, slide);
            let bypass = classify_braking_bypass(s.floor_type, s.floor_normal, slide, shallow)
                .map(|(b, _)| b);
            let needs_cup = slippery && !shallow && !matches!(bypass, Some(BrakingBypass::SubSlipNeutral));

            // Steer heading from genome or maintain Mario's current facing.
            let steer_yaw = genome_stick_yaw(s, g).unwrap_or(s.yaw);
            let steer_stick = stick_along(s, steer_yaw);

            // Mechanism 4: ACT_CROUCH_SLIDE -> ACT_SLIDE_KICK (uncapped forwardVel into +370.5u g=-2.0 bounce!)
            if mode == CarryMode::SlideKickBounce {
                if s.action == ACT_CROUCH_SLIDE && s.forward_vel >= MIN_CARRY_SPD && fresh_b {
                    return GamePad::new(B_BUTTON, steer_stick.0, steer_stick.1);
                }
                if s.action == ACT_SLIDE_KICK {
                    // Hold steering stick without canceling bounce (no A/B/Z).
                    return GamePad::new(0, steer_stick.0, steer_stick.1);
                }
                if matches!(s.action, ACT_WALKING | ACT_DECELERATING) && s.forward_vel >= MIN_CARRY_SPD {
                    // Enter ACT_CROUCH_SLIDE with fresh Z to arm SlideKick!
                    return GamePad::new(Z_TRIG, steer_stick.0, steer_stick.1);
                }
            }

            // Mechanism 1: common_landing_action (zero friction on ANY slope + wall-hit preserves fv!).
            // MUST guard against ACT_*_LAND_STOP same-frame zeroing trap (`venturi-directives-eta`):
            // cancel on `action_timer >= 5` (LONG_JUMP_LAND) / `>= 3` (JUMP/DOUBLE_JUMP/FREEFALL_LAND),
            // AND explicitly drive non-zero stick if already in `ACT_*_LAND_STOP`!
            if is_landing_action(s.action) {
                let cancel_at = if s.action == ACT_LONG_JUMP_LAND { 5 } else { 3 };
                let cup = if needs_cup && s.action != ACT_LONG_JUMP_LAND {
                    U_CBUTTONS
                } else {
                    0
                };
                if s.action_timer >= cancel_at {
                    return GamePad::new(cup, steer_stick.0, steer_stick.1);
                }
                if on_slope {
                    // On ANY slope, `apply_landing_accel(m, 0.98f)` skips 0.98 friction completely!
                    // Non-zero stick keeps zero friction AND prevents `apply_slope_decel` when fv >= 16!
                    return GamePad::new(cup, steer_stick.0, steer_stick.1);
                }
                // Flat landing: neutral stick skips 0.98 friction for fv < 16; steer on cancel frame.
                return GamePad::new(cup, 0, 0);
            }
            if is_land_stop_action(s.action) {
                // Emergency same-frame escape before landing_step zeroes forwardVel!
                return GamePad::new(0, steer_stick.0, steer_stick.1);
            }

            // Mechanism 2: act_decelerating (`C-Up` suppresses exits; preserves vel against VERY_SLIPPERY
            // walls via mario_bonk_reflection, whereas non-VERY_SLIPPERY walls zero fv -> exit to walking!).
            if s.action == ACT_DECELERATING {
                if s.wall_normal.is_some() && fclass != FloorClass::VerySlippery {
                    return GamePad::new(0, steer_stick.0, steer_stick.1);
                }
                if needs_cup {
                    return GamePad::new(U_CBUTTONS, 0, 0);
                }
                return GamePad::new(0, steer_stick.0, steer_stick.1);
            }

            // Mechanism 3: act_turning_around / act_finish_turning_around
            // (`update_walking_speed` + ignores `GROUND_STEP_HIT_WALL`!).
            if matches!(s.action, ACT_TURNING_AROUND | ACT_FINISH_TURNING_AROUND) {
                let btn = if g.button & A_BUTTON != 0 { A_BUTTON } else { 0 };
                return GamePad::new(btn, steer_stick.0, steer_stick.1);
            }

            // General hyperspeed slope carry: protect ACT_CROUCH_SLIDE -> B slidekick when positive & genome wants B.
            if s.action == ACT_CROUCH_SLIDE && s.forward_vel >= MIN_CARRY_SPD && fresh_b && g.button & B_BUTTON != 0 {
                return GamePad::new(B_BUTTON, steer_stick.0, steer_stick.1);
            }

            GamePad::new(g.button & (A_BUTTON | B_BUTTON | U_CBUTTONS), steer_stick.0, steer_stick.1)
        }))
    }

    fn eta(&self, s: &St, start: &St, mem: &mut Mem) -> Eta {
        if s.zone() != self.zone || !s.alive() || s.holding || s.action & ACT_FLAG_SWIMMING != 0 {
            return Eta::Lost;
        }
        let spd = s.forward_vel.abs();
        let start_spd = start.forward_vel.abs().max(MIN_CARRY_SPD);
        if mem.flags != 0 && spd < 35.0 {
            return Eta::Lost;
        }
        mem.flags = 1;

        match self.mode {
            CarryMode::SlideKickBounce => {
                let keep_spd = (start_spd * 0.75).max(MIN_CARRY_SPD);
                if s.action == ACT_SLIDE_KICK && s.forward_vel >= keep_spd {
                    let bounced = s.action_state == 1 && s.vel[1] > 0.0;
                    let carried = s.hdist(start.pos) >= 400.0 || s.pos[1] >= start.pos[1] + 150.0;
                    if bounced || carried {
                        return Eta::Done;
                    }
                    let rem_d = (400.0 - s.hdist(start.pos)).max(0.0);
                    return Eta::Frames((rem_d / s.forward_vel.max(40.0)) as f64 + 1.0);
                }
                if s.action == ACT_CROUCH_SLIDE && s.forward_vel >= keep_spd {
                    return Eta::Frames(12.0);
                }
                Eta::Frames(18.0 + (keep_spd - s.forward_vel).max(0.0) as f64 * 0.25)
            }
            CarryMode::SlopeCarry => {
                let keep_spd = (start_spd * 0.80).max(MIN_CARRY_SPD);
                let d = s.hdist(start.pos);
                let dyaw = s.yaw.wrapping_sub(start.yaw).unsigned_abs();
                if spd >= keep_spd && (d >= 600.0 || (dyaw >= 0x2000 && d >= 150.0)) {
                    return Eta::Done;
                }
                let rem_d = (600.0 - d).max(0.0);
                let spd_pen = (keep_spd - spd).max(0.0) * 0.3;
                Eta::Frames((rem_d / spd.max(40.0) + spd_pen) as f64 + 1.0)
            }
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::extra::tech::testkit::st;
    use obrrt_core::fold;
    use obrrt_core::layout::{LEVEL_CCM, LEVEL_PSS, LEVEL_WF};

    #[test]
    fn wf_surface_slippery_shallow_water_hypercrawl_exact_accel() {
        // WF SURFACE_SLIPPERY (0x14), ny = 0.8289:
        // steepness = sqrt(1 - 0.8289^2) = 0.559397, slope_accel = 2.7 * 0.559397 = 1.51037,
        // net dv = 1.1 - 1.51037 = -0.41037 u/f^2!
        let ny = 0.8289f32;
        let nz = (1.0 - ny * ny).sqrt();
        let normal = [0.0, ny, nz];

        // Dry (not shallow water): 0x14 at ny=0.8289 <= 0.9397 is slippery -> rejected!
        assert!(crawl_net_dv(0x14, normal, false, false).is_none());

        // Shallow water: INPUT_ABOVE_SLIDE cleared -> exact -0.410 u/f^2!
        let dv = crawl_net_dv(0x14, normal, false, true).unwrap();
        assert!((dv - (-0.41037)).abs() < 0.002, "expected ~ -0.410 u/f^2, got {dv}");

        // Default floor with ny=0.6 > 0.5 gets downgraded by mario.c:427 in ACT_CRAWLING -> None!
        assert!(crawl_net_dv(0x00, [0.0, 0.6, 0.8], false, true).is_none());
        // Default floor with ny=0.45 <= 0.5 does NOT get downgraded -> 1.1 - 1.7*0.893 = -0.418!
        let dv_steep_def = crawl_net_dv(0x00, [0.0, 0.45, (1.0f32 - 0.45 * 0.45).sqrt()], false, true).unwrap();
        assert!(dv_steep_def < -0.4);

        // Full HyperCrawl directive lifecycle: generate, overlay holds Z + uphill stick, monotonic ETA -> Done!
        let mut s0 = st(LEVEL_WF, 1, [100.0, 500.0, 100.0], ACT_CRAWLING);
        s0.floor_type = 0x14;
        s0.floor_normal = normal;
        s0.floor_y = 500.0;
        s0.water_level = 580; // shallow water: wl - floor_y = 80 <= 120, pos[1] = 500 <= 540
        s0.yaw = uphill_yaw(normal);
        s0.forward_vel = -20.0;

        let mut out = Vec::new();
        HyperCrawl::generate(&s0, &mut out);
        assert_eq!(out.len(), 1);
        let obj = &out[0];
        assert_eq!(obj.kind(), "Tech::HyperCrawl");
        assert!(obj.base_criteria(&s0));

        let ov = obj.pad_overlay().unwrap();
        let pad_build = ov.pad(&[s0.clone()], &[], GamePad::new(U_CBUTTONS, 0, 0));
        assert_eq!(pad_build.button, Z_TRIG, "HyperCrawl must hold Z and never press C-Up!");
        assert!(pad_build.stick_x != 0 || pad_build.stick_y != 0, "HyperCrawl must hold non-zero uphill stick!");

        let mut s1 = s0.clone();
        s1.forward_vel = -85.0;
        let mut s2 = s0.clone();
        s2.forward_vel = -155.0;
        let pad_release = ov.pad(&[s0.clone(), s1.clone(), s2.clone()], &[pad_build], GamePad::default());
        assert_eq!(pad_release.button, 0, "HyperCrawl releases Z at target speed!");

        let (met, etas) = fold(obj.as_ref(), &[s0, s1, s2]);
        assert_eq!(met, Some(2), "{etas:?}");
        assert!(etas[1].frames() < etas[0].frames());
    }

    #[test]
    fn hyperwalkbuild_and_hyperholdwalk_asymmetric_wall_pin() {
        // Default floor ny=0.70 (45.6 deg) in shallow water: 1.7 * sin(45.6) = 1.214 > 1.1 -> -0.114 u/f^2!
        let ny = 0.70f32;
        let normal = [0.0, ny, (1.0 - ny * ny).sqrt()];
        let dv = walk_build_net_dv(0x00, normal, false, true).unwrap();
        assert!(dv < -0.10 && dv > -0.15, "unexpected walk_build dv={dv}");

        // HyperWalkBuild (not holding)
        let mut sw = st(LEVEL_WF, 1, [0.0, 200.0, 0.0], ACT_WALKING);
        sw.floor_type = 0x14;
        sw.floor_normal = [0.0, 0.8289, (1.0f32 - 0.8289 * 0.8289).sqrt()];
        sw.floor_y = 200.0;
        sw.water_level = 270;
        sw.yaw = uphill_yaw(sw.floor_normal);
        sw.forward_vel = -10.0;

        let mut out = Vec::new();
        HyperWalkBuild::generate(&sw, &mut out);
        assert_eq!(out.len(), 1);
        assert_eq!(out[0].kind(), "Tech::HyperWalkBuild");
        let ov = out[0].pad_overlay().unwrap();
        let p = ov.pad(&[sw.clone()], &[], GamePad::new(A_BUTTON | B_BUTTON | Z_TRIG, 0, 0));
        assert_eq!(p.button, 0, "HyperWalkBuild must not press A/B/Z while charging");
        assert!(p.stick_x != 0 || p.stick_y != 0);

        let mut sw2 = sw.clone();
        sw2.forward_vel = -160.0;
        let (met, _) = fold(out[0].as_ref(), &[sw.clone(), sw2]);
        assert_eq!(met, Some(1));

        // HyperHoldWalk (holding object in ACT_HOLD_HEAVY_WALKING)
        let mut sh = sw.clone();
        sh.holding = true;
        sh.action = ACT_HOLD_HEAVY_WALKING;
        out.clear();
        HyperWalkBuild::generate(&sh, &mut out);
        assert!(out.is_empty(), "HyperWalkBuild must not fire when holding");
        HyperHoldWalk::generate(&sh, &mut out);
        assert_eq!(out.len(), 1);
        assert_eq!(out[0].kind(), "Tech::HyperHoldWalk");
        let ph = out[0].pad_overlay().unwrap().pad(&[sh.clone()], &[], GamePad::new(B_BUTTON | Z_TRIG, 0, 0));
        assert_eq!(ph.button, 0, "HyperHoldWalk must never press B (throw) or Z (drop)!");

        let mut sh_dropped = sh.clone();
        sh_dropped.holding = false;
        assert_eq!(out[0].eta(&sh_dropped, &sh, &mut Mem::default()), Eta::Lost);

        let mut sh_done = sh.clone();
        sh_done.forward_vel = -155.0;
        let (met_h, _) = fold(out[0].as_ref(), &[sh, sh_done]);
        assert_eq!(met_h, Some(1));
    }

    #[test]
    fn hypershell_works_on_terrain_slide_and_avoids_water_and_dismount() {
        // PSS (TERRAIN_SLIDE) with 25 deg slope: shell has NO should_begin_sliding() check!
        let sin25 = 25.0f32.to_radians().sin();
        let cos25 = 25.0f32.to_radians().cos();
        let normal = [0.0, cos25, sin25];
        let dv = shell_net_dv(0x00, normal, true, true).unwrap();
        assert!((dv - (1.1 - 5.3 * sin25)).abs() < 1e-4);
        assert!(shell_net_dv(0x00, normal, true, false).is_none(), "Water flattens shell!");

        let mut s0 = st(LEVEL_PSS, 1, [0.0, 500.0, 0.0], ACT_RIDING_SHELL_GROUND);
        s0.floor_normal = normal;
        s0.floor_y = 500.0;
        s0.water_level = -11000;
        s0.yaw = uphill_yaw(normal);
        s0.forward_vel = -30.0;

        let mut out = Vec::new();
        HyperShell::generate(&s0, &mut out);
        assert_eq!(out.len(), 1);
        let obj = &out[0];
        assert_eq!(obj.kind(), "Tech::HyperShell");

        let ov = obj.pad_overlay().unwrap();
        let pad = ov.pad(&[s0.clone()], &[], GamePad::new(Z_TRIG, 0, 0));
        assert_eq!(pad.button & Z_TRIG, 0, "HyperShell must never press Z (dismount)!");

        // Dismounting -> Eta::Lost
        let mut dismount = s0.clone();
        dismount.action = ACT_WALKING;
        assert_eq!(obj.eta(&dismount, &s0, &mut Mem::default()), Eta::Lost);

        // Reaching -155 -> Eta::Done
        let mut s1 = s0.clone();
        s1.forward_vel = -90.0;
        let mut s2 = s0.clone();
        s2.forward_vel = -155.0;
        let (met, etas) = fold(obj.as_ref(), &[s0, s1, s2]);
        assert_eq!(met, Some(2), "{etas:?}");
        assert!(etas[1].frames() < etas[0].frames());
    }

    #[test]
    fn slope_carry_redirect_covers_landing_stop_trap_decel_turn_and_slidekick() {
        // 1. common_landing_action cancel on frame 5 (LJ) / frame 3 (FF) + LAND_STOP escape!
        let mut lj = st(LEVEL_CCM, 1, [0.0, 500.0, 0.0], ACT_LONG_JUMP_LAND);
        lj.forward_vel = -180.0;
        lj.action_timer = 5;
        lj.floor_type = 0x13;
        lj.floor_normal = [0.0, 0.90, (1.0f32 - 0.81).sqrt()];

        let mut out = Vec::new();
        SlopeCarryRedirect::generate(&lj, &mut out);
        assert_eq!(out.len(), 1); // negative fv -> SlopeCarry only
        let carry = &out[0];
        assert_eq!(carry.kind(), "Tech::SlopeCarryRedirect");
        let ov = carry.pad_overlay().unwrap();
        let p_lj = ov.pad(&[lj.clone()], &[], GamePad::new(0, 0, -100));
        assert!(p_lj.stick_x != 0 || p_lj.stick_y != 0, "Must output non-zero stick on LJ land timer 5!");

        let mut land_stop = lj.clone();
        land_stop.action = ACT_FREEFALL_LAND_STOP;
        let p_stop = ov.pad(&[land_stop], &[], GamePad::default());
        assert!(p_stop.stick_x != 0 || p_stop.stick_y != 0, "Must escape LAND_STOP with non-zero stick!");

        // 2. act_decelerating with non-VERY_SLIPPERY wall exits to walking instead of bonking fv -> 0
        let mut decel = lj.clone();
        decel.action = ACT_DECELERATING;
        decel.floor_type = 0x00;
        decel.wall_normal = Some([1.0, 0.0, 0.0]);
        let p_dec = ov.pad(&[decel], &[], GamePad::new(U_CBUTTONS, 0, -100));
        assert_eq!(p_dec.button & U_CBUTTONS, 0);
        assert!(p_dec.stick_x != 0 || p_dec.stick_y != 0);

        // 3. ACT_CROUCH_SLIDE -> ACT_SLIDE_KICK uncapped speed bounce mode
        let mut cs = st(LEVEL_WF, 1, [0.0, 500.0, 0.0], ACT_CROUCH_SLIDE);
        cs.forward_vel = 140.0;
        out.clear();
        SlopeCarryRedirect::generate(&cs, &mut out);
        assert_eq!(out.len(), 2); // SlopeCarry + SlideKickBounce
        let sk_obj = &out[1];
        let sk_ov = sk_obj.pad_overlay().unwrap();
        let p_sk = sk_ov.pad(&[cs.clone()], &[], GamePad::default());
        assert_eq!(p_sk.button, B_BUTTON, "SlideKickBounce presses fresh B in ACT_CROUCH_SLIDE!");

        let mut sk_mid = cs.clone();
        sk_mid.action = ACT_SLIDE_KICK;
        sk_mid.forward_vel = 138.0;
        sk_mid.pos[0] = 180.0;
        let mut sk_done = sk_mid.clone();
        sk_done.action_state = 1;
        sk_done.vel[1] = 35.0; // bounced!
        let (met, etas) = fold(sk_obj.as_ref(), &[cs, sk_mid, sk_done]);
        assert_eq!(met, Some(2), "{etas:?}");
        assert!(etas[1].frames() < etas[0].frames());
    }
}
