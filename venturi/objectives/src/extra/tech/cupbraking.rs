//! `Tech::BrakingHsg` (`cupbraking` / `brakinghsg`, alias `Tech::CUpBrakingHsg`):
//! generalized level-agnostic `act_braking` hyperspeed-generation (HSG) directive
//! supporting all 3 exact SM64 `should_begin_sliding()` / `INPUT_ABOVE_SLIDE` bypasses.
//!
//! Mechanism (decomp `mario.c`, `mario_actions_moving.c`, `mario_step.c`):
//! `act_braking` calls `apply_slope_decel(m, 2.0f)` followed by `apply_slope_accel(m)`
//! with NO speed cap whenever `slopeAccel * steepness > braking_decel`:
//!   - `SURFACE_CLASS_VERY_SLIPPERY`: `5.3 * sin(slope) > 0.4` (`ny < 0.9971`)
//!   - `SURFACE_CLASS_SLIPPERY`:      `2.7 * sin(slope) > 1.4` (`ny < 0.8551`)
//!
//! All 3 legal bypasses preventing `ACT_BRAKING` from exiting into `ACT_BEGIN_SLIDING`:
//! 1. **`CUp`** (`INPUT_FIRST_PERSON`, `U_CBUTTONS`): `act_braking:1050` skips
//!    `check_common_action_exits(m)` (including `INPUT_ABOVE_SLIDE`).
//! 2. **`ShallowWater`**: `floor_height < water_level`, `water_level - floor_height <= 120`,
//!    and `pos[1] <= water_level - 40` (`mario.c:1346` clears `INPUT_ABOVE_SLIDE` while
//!    Mario stays grounded) -> NO `C-Up` needed! Neutral stick in `ACT_BRAKING`.
//! 3. **`SubSlipNeutral`**: non-slide terrain where `mario_floor_is_slope()` is true yet
//!    `mario_floor_is_slippery()` is false AND `slopeAccel * steepness > braking_decel`
//!    (e.g. `5°..10°` `VerySlippery` ice: `0.9848 < ny <= 0.9962`) -> NO `C-Up` and NO water!
//!
//! Pinned at a convex 90-degree outside corner (where `lowerWall` `r=24` pushes Mario
//! outside both wall boxes before `upperWall` `r=50` runs, so `upperWall == NULL` and
//! `slide_bonk` never fires), `|fv|` grows until a quarter-step exceeds `48u`
//! (`|fv| * ny / 4 > 48`, e.g. `|fv| ~ 272.90` at PSS Arch3-W) and Mario auto-clips into
//! `ACT_FREEFALL` at full hyperspeed — handing off to `Tech::HyperWalk`!

use std::collections::HashMap;
use std::f32::consts::TAU;
use std::sync::{Arc, OnceLock, RwLock};

use obrrt_core::buttons::{A_BUTTON, B_BUTTON, U_CBUTTONS, Z_TRIG};
use obrrt_core::geo::{EnvBox, Tri};
use obrrt_core::layout::ACT_FLAG_SWIMMING;
use obrrt_core::{DenseKeep, Eta, GaBudget, GamePad, Mem, Objective, PadOverlay, Precision, St};

use crate::moves::slide::slide_zone;

const ACT_WALKING: u32 = 0x0400_0440;
const ACT_TURNING_AROUND: u32 = 0x0000_0443;
const ACT_DECELERATING: u32 = 0x0400_044A;
const ACT_BRAKING: u32 = 0x0400_0445;
const ACT_CROUCH_SLIDE: u32 = 0x0480_8459;
const ACT_MOVE_PUNCHING: u32 = 0x0080_0457;
const ACT_JUMP_KICK: u32 = 0x0180_08AC;
const ACT_FREEFALL: u32 = 0x0100_088C;
const ACT_FREEFALL_LAND: u32 = 0x0400_0471;

/// `mario_floor_is_slope` / `mario_floor_is_slippery` threshold on `TERRAIN_SLIDE` (~cos(1 deg)).
pub const TERRAIN_SLIDE_NY: f32 = 0.9998477;
/// Target hyperspeed threshold for handing off to `Tech::HyperWalk`.
const TARGET_HSG_SPD: f32 = 150.0;
/// Minimum negative BLJ exit speed for flat-ground C-Up speed reversal (`<= -80`).
const FLAT_BLJ_MIN_FV: f32 = -80.0;
/// Minimum preserved positive speed during flat-ground C-Up reversal combo.
const FLAT_REV_MIN_POS: f32 = 60.0;
/// Minimum negative speed for backward `C_UP` uphill deceleration (`ACT_DECELERATING`:
/// loses only 1 u/f instead of 4 u/f, ignores uphill slope decel, exits cleanly off ledges).
const UPHILL_DECEL_MIN_FV: f32 = -16.0;

/// Claim 1.3 Closed-Form Inverse (`act_decelerating` -> `update_decelerating_speed`):
/// given horizontal uphill `dist > 0` and slope `floor_ny` (`0 < floor_ny <= 1`),
/// solves `D_eff = |fv_0| * T - T * (T + 1) / 2` (since `update_decelerating_speed`
/// subtracts `1.0` before `perform_ground_step` steps `fv * floor_ny` each frame).
/// Returns `(frames_T, min_entry_negative_fv)` minimizing `|fv_0|` within `1..=max_frames`.
pub fn solve_backward_cup_uphill_inverse(
    dist: f32,
    floor_ny: f32,
    max_frames: u32,
) -> Option<(u32, f32)> {
    if dist <= 0.0 || floor_ny <= 0.01 || max_frames == 0 {
        return None;
    }
    let d_eff = dist / floor_ny;
    let mut best: Option<(u32, f32)> = None;
    for t in 1..=max_frames {
        let tf = t as f32;
        let need_abs_fv0 = d_eff / tf + (tf + 1.0) * 0.5;
        // Must stay non-zero through frame t (`|fv_0| - t >= 0`, last step >= 0).
        if need_abs_fv0 < tf {
            continue;
        }
        if best.is_none_or(|(_, b_fv)| need_abs_fv0 < b_fv.abs()) {
            best = Some((t, -need_abs_fv0));
        }
    }
    best
}
/// Flat floor threshold (`ny >= 0.9971` cannot build `VerySlippery` braking HSG).
const FLAT_NY: f32 = 0.9971;
/// Minimum normal.y for proactive static slope discovery (rejects >69° floor-classified
/// vertical moldings/risers while keeping all real standable HSG slopes).
const MIN_PROACTIVE_SLOPE_NY: f32 = 0.35;
/// Proactive pre-slope discovery horizontal / vertical radii and candidate cap.
const PROACTIVE_SLOPE_HDIST: f32 = 500.0;
const PROACTIVE_SLOPE_VDIST: f32 = 250.0;
const PROACTIVE_SLOPE_LIMIT: usize = 2;

/// A qualifying static HSG slope target discovered ahead of Mario.
#[derive(Debug, Clone, Copy)]
pub struct SlopeTarget {
    /// Point safely inside the qualifying floor triangle.
    pub pos: [f32; 3],
    /// Downhill yaw (s16 as i32) along the floor normal.
    pub down_yaw: i32,
    /// Best legal `act_braking` bypass at `pos`.
    pub bypass: BrakingBypass,
    /// Net braking acceleration `slopeAccel * sin(slope) - braking_decel` (> 0).
    pub net_accel: f32,
}

fn zone_hsg_tris(zone: (u16, u8)) -> Option<Arc<[Tri]>> {
    static CACHE: OnceLock<RwLock<HashMap<(u16, u8), (usize, Arc<[Tri]>)>>> = OnceLock::new();
    let cache = CACHE.get_or_init(|| RwLock::new(HashMap::new()));
    let geo_gen = obrrt_core::geo::static_geo_gen();
    if let Some((g, tris)) = cache.read().unwrap().get(&zone)
        && *g == geo_gen
    {
        return Some(tris.clone());
    }
    let floors = obrrt_core::geo::static_floors(zone)?;
    let slide = slide_zone(zone);
    let filtered: Arc<[Tri]> = floors
        .iter()
        .filter(|t| t.n[1] >= MIN_PROACTIVE_SLOPE_NY && t.n[1] < FLAT_NY && net_braking_accel(t.kind, t.n, slide) > 0.0)
        .cloned()
        .collect::<Vec<_>>()
        .into();
    cache.write().unwrap().insert(zone, (geo_gen, filtered.clone()));
    Some(filtered)
}

/// Finds up to `limit` nearest deduplicated qualifying HSG slope triangles within
/// `max_hdist` horizontally and `max_vdist` vertically of `pos`.
pub fn nearby_hsg_slopes(
    tris: &[Tri],
    water: &[EnvBox],
    slide_terrain: bool,
    pos: [f32; 3],
    max_hdist: f32,
    max_vdist: f32,
    limit: usize,
) -> Vec<SlopeTarget> {
    let mut hits: Vec<(f32, SlopeTarget)> = Vec::new();
    for t in tris {
        if t.n[1] < MIN_PROACTIVE_SLOPE_NY || t.n[1] >= FLAT_NY {
            continue;
        }
        if net_braking_accel(t.kind, t.n, slide_terrain) <= 0.0 {
            continue;
        }
        // Quick AABB rejection before exact closest-point projection.
        let x_min = t.v[0][0].min(t.v[1][0]).min(t.v[2][0]);
        let x_max = t.v[0][0].max(t.v[1][0]).max(t.v[2][0]);
        let y_min = t.v[0][1].min(t.v[1][1]).min(t.v[2][1]);
        let y_max = t.v[0][1].max(t.v[1][1]).max(t.v[2][1]);
        let z_min = t.v[0][2].min(t.v[1][2]).min(t.v[2][2]);
        let z_max = t.v[0][2].max(t.v[1][2]).max(t.v[2][2]);
        if pos[0] < x_min - max_hdist
            || pos[0] > x_max + max_hdist
            || pos[2] < z_min - max_hdist
            || pos[2] > z_max + max_hdist
            || pos[1] < y_min - max_vdist
            || pos[1] > y_max + max_vdist
        {
            continue;
        }
        let closest = obrrt_core::geo::closest_point_on_tri(pos, t.v[0], t.v[1], t.v[2]);
        let c = [
            (t.v[0][0] + t.v[1][0] + t.v[2][0]) / 3.0,
            (t.v[0][1] + t.v[1][1] + t.v[2][1]) / 3.0,
            (t.v[0][2] + t.v[1][2] + t.v[2][2]) / 3.0,
        ];
        // Pull 20% inward toward centroid so the target sits cleanly inside the slope triangle.
        let q = [
            closest[0] + 0.2 * (c[0] - closest[0]),
            closest[1] + 0.2 * (c[1] - closest[1]),
            closest[2] + 0.2 * (c[2] - closest[2]),
        ];
        let hd = (pos[0] - q[0]).hypot(pos[2] - q[2]);
        if hd > max_hdist || (pos[1] - q[1]).abs() > max_vdist {
            continue;
        }
        let shallow = water
            .iter()
            .find(|wb| wb.is_water() && wb.contains(q[0], q[2]))
            .is_some_and(|wb| q[1] < wb.y && (wb.y - q[1]) <= 120.0 && (wb.y - q[1]) >= 40.0);
        let Some((bypass, net_accel)) = classify_braking_bypass(t.kind, t.n, slide_terrain, shallow) else {
            continue;
        };
        let down_yaw = (t.n[0].atan2(t.n[2]) * 32768.0 / std::f32::consts::PI) as i32;
        hits.push((hd, SlopeTarget { pos: q, down_yaw, bypass, net_accel }));
    }
    hits.sort_by(|a, b| a.0.total_cmp(&b.0));
    let mut out = Vec::with_capacity(limit);
    let mut seen_cells: Vec<[i32; 2]> = Vec::with_capacity(limit);
    for (_, target) in hits {
        let cell = [(target.pos[0] / 400.0).floor() as i32, (target.pos[2] / 400.0).floor() as i32];
        if seen_cells.contains(&cell) {
            continue;
        }
        seen_cells.push(cell);
        out.push(target);
        if out.len() >= limit {
            break;
        }
    }
    out
}

/// Exact SM64 floor slipperiness classes (`mario_get_floor_class` in `mario.c:390-432`).
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum FloorClass {
    VerySlippery,
    Slippery,
    Default,
    NotSlippery,
}

/// Exact 3-way `should_begin_sliding()` / `INPUT_ABOVE_SLIDE` bypasses for `ACT_BRAKING`.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum BrakingBypass {
    /// `INPUT_FIRST_PERSON` (`U_CBUTTONS`) skips `check_common_action_exits()`.
    CUp,
    /// `floor_y < water_level`, `water_level - floor_y <= 120`, `pos[1] <= water_level - 40`:
    /// `INPUT_ABOVE_SLIDE` is cleared -> NO `C-Up` needed! Neutral stick in `ACT_BRAKING`.
    ShallowWater,
    /// Non-slide terrain with `mario_floor_is_slope()` true and `mario_floor_is_slippery()` false
    /// yet `slopeAccel * steepness > braking_decel` -> NO `C-Up` and NO water needed!
    SubSlipNeutral,
}

impl BrakingBypass {
    pub const fn tag(self) -> &'static str {
        match self {
            Self::CUp => "cup",
            Self::ShallowWater => "water",
            Self::SubSlipNeutral => "subslip",
        }
    }
}

/// Exact mirror of `mario_get_floor_class()` (`mario.c:390-424`, excluding crawling downgrade).
pub fn floor_class(floor_type: i16, slide_terrain: bool) -> FloorClass {
    match floor_type {
        0x15 | 0x37 | 0x7A => FloorClass::NotSlippery,
        0x14 | 0x2A | 0x35 | 0x79 => FloorClass::Slippery,
        0x13 | 0x2E | 0x36 | 0x73 | 0x74 | 0x75 | 0x78 => FloorClass::VerySlippery,
        _ if slide_terrain => FloorClass::VerySlippery,
        _ => FloorClass::Default,
    }
}

/// `mario_get_floor_class()` when `m->action == ACT_CRAWLING` (`mario.c:427`:
/// downgrades `Default` floors with `ny > 0.5` to `NotSlippery`).
pub fn crawl_floor_class(floor_type: i16, ny: f32, slide_terrain: bool) -> FloorClass {
    let base = floor_class(floor_type, slide_terrain);
    if base == FloorClass::Default && ny > 0.5 {
        FloorClass::NotSlippery
    } else {
        base
    }
}

/// `mario_floor_is_slope()` normal.y thresholds (`mario.c:606-633`).
pub fn slope_threshold(class: FloorClass) -> f32 {
    match class {
        FloorClass::VerySlippery => 0.9961947, // ~cos(5 deg)
        FloorClass::Slippery => 0.9848077,     // ~cos(10 deg)
        FloorClass::Default => 0.9659258,      // ~cos(15 deg)
        FloorClass::NotSlippery => 0.9396926,  // ~cos(20 deg)
    }
}

/// `mario_floor_is_slippery()` normal.y thresholds (`mario.c:575-601`).
pub fn slippery_threshold(class: FloorClass) -> f32 {
    match class {
        FloorClass::VerySlippery => 0.9848077, // ~cos(10 deg)
        FloorClass::Slippery => 0.9396926,     // ~cos(20 deg)
        FloorClass::Default => 0.7880108,      // ~cos(38 deg)
        FloorClass::NotSlippery => 0.0,
    }
}

/// `apply_slope_accel()` slope acceleration coefficient (`mario_actions_moving.c:302-315`).
pub fn slope_accel_coef(class: FloorClass) -> f32 {
    match class {
        FloorClass::VerySlippery => 5.3,
        FloorClass::Slippery => 2.7,
        FloorClass::Default => 1.7,
        FloorClass::NotSlippery => 0.0,
    }
}

/// `apply_slope_decel(m, 2.0f)` braking friction (`mario_actions_moving.c:400-413`).
pub fn braking_decel(class: FloorClass) -> f32 {
    match class {
        FloorClass::VerySlippery => 0.4,
        FloorClass::Slippery => 1.4,
        FloorClass::Default => 4.0,
        FloorClass::NotSlippery => 6.0,
    }
}

/// Exact `mario_floor_is_slope()`.
pub fn is_slope(ny: f32, class: FloorClass, slide_terrain: bool) -> bool {
    (slide_terrain && ny < TERRAIN_SLIDE_NY) || ny <= slope_threshold(class)
}

/// Exact `mario_floor_is_slippery()`.
pub fn is_slippery(ny: f32, class: FloorClass, slide_terrain: bool) -> bool {
    (slide_terrain && ny < TERRAIN_SLIDE_NY) || ny <= slippery_threshold(class)
}

/// Shallow-water `INPUT_ABOVE_SLIDE` bypass (`mario.c:1346`):
/// `floor_height < water_level`, `water_level - floor_height <= 120` (grounded, not plunged),
/// and `pos[1] <= water_level - 40` (`INPUT_ABOVE_SLIDE` cleared).
pub fn is_shallow_water_state(s: &St) -> bool {
    if s.action & ACT_FLAG_SWIMMING != 0 {
        return false;
    }
    let wl = s.water_level as f32;
    s.floor_y < wl
        && (wl - s.floor_y) <= 120.0
        && s.pos[1] <= wl - 40.0
        && (wl - s.pos[1]) <= 120.0
}

/// Net per-frame braking acceleration `slopeAccel * steepness - braking_decel` (> 0 builds HSG).
pub fn net_braking_accel(floor_type: i16, normal: [f32; 3], slide_terrain: bool) -> f32 {
    let ny = normal[1];
    if ny <= 0.01 || ny >= 1.0 {
        return 0.0;
    }
    let class = floor_class(floor_type, slide_terrain);
    if !is_slope(ny, class, slide_terrain) {
        return 0.0;
    }
    let steepness = normal[0].hypot(normal[2]);
    slope_accel_coef(class) * steepness - braking_decel(class)
}

/// Classify the preferred `act_braking` HSG bypass and exact net accel `dv/f` (> 0).
/// Prefers button-free bypasses (`SubSlipNeutral` > `ShallowWater` > `CUp`) so runs
/// under `--forbid-buttons C-UP` automatically select button-free speed building.
pub fn classify_braking_bypass(
    floor_type: i16,
    normal: [f32; 3],
    slide_terrain: bool,
    shallow_water: bool,
) -> Option<(BrakingBypass, f32)> {
    let net = net_braking_accel(floor_type, normal, slide_terrain);
    if net <= 0.0 {
        return None;
    }
    let class = floor_class(floor_type, slide_terrain);
    let bypass = if !is_slippery(normal[1], class, slide_terrain) {
        BrakingBypass::SubSlipNeutral
    } else if shallow_water {
        BrakingBypass::ShallowWater
    } else {
        BrakingBypass::CUp
    };
    Some((bypass, net))
}

/// Enumerate all legal `act_braking` HSG bypasses available on a floor triangle.
pub fn all_braking_bypasses(
    floor_type: i16,
    normal: [f32; 3],
    slide_terrain: bool,
    in_shallow_water: bool,
    has_dry_portion: bool,
) -> Vec<(BrakingBypass, f32)> {
    let net = net_braking_accel(floor_type, normal, slide_terrain);
    if net <= 0.0 {
        return Vec::new();
    }
    let class = floor_class(floor_type, slide_terrain);
    if !is_slippery(normal[1], class, slide_terrain) {
        return vec![(BrakingBypass::SubSlipNeutral, net)];
    }
    let mut out = Vec::new();
    if in_shallow_water {
        out.push((BrakingBypass::ShallowWater, net));
    }
    if has_dry_portion {
        out.push((BrakingBypass::CUp, net));
    }
    out
}

fn facing_downhill(s: &St) -> bool {
    let down_yaw =
        (s.floor_normal[0].atan2(s.floor_normal[2]) * 32768.0 / std::f32::consts::PI) as i32;
    ((s.yaw as i32 - down_yaw) as i16).unsigned_abs() < 0x3800
}

fn stick_along(s: &St, yaw: i32) -> (i8, i8) {
    let rel = (yaw - s.cam_yaw as i32) as f32 * TAU / 65536.0;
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

/// Generalized 3-way `act_braking` HSG objective (`Tech::BrakingHsg`, alias `Tech::CUpBrakingHsg`).
pub struct BrakingHsg {
    zone: (u16, u8),
    cell: [i32; 3],
    target_spd: f32,
    bypass: BrakingBypass,
    /// Flat-ground hyperspeed BLJ exit speed reversal (`fv <= -80` -> `Z + C-Up`
    /// -> positive `CROUCH_SLIDE` -> `BRAKING` -> `B` / `A+B` `JUMP_KICK`).
    flat_reverse: bool,
    /// Backward `C_UP` uphill coast (`ACT_DECELERATING`: `-1 u/f`, ignores uphill slope decel,
    /// exits instantly on ledge drop — Bismuth 120★ Stars 2-8 CCM S2/100c claim).
    uphill_decel: bool,
    /// Optional proactive pre-slope approach target discovered via static floor geometry.
    approach: Option<SlopeTarget>,
}

/// Backwards-compatible type alias for existing callers.
pub type CUpBrakingHsg = BrakingHsg;

impl BrakingHsg {
    pub fn bypass(&self) -> BrakingBypass {
        self.bypass
    }
}

impl Objective for BrakingHsg {
    fn dense_keep(&self) -> DenseKeep {
        DenseKeep::Every { n: 2, air: true }
    }

    fn kind(&self) -> &'static str {
        "Tech::BrakingHsg"
    }
    fn allows_spatial_snap(&self) -> bool {
        false
    }

    fn key(&self) -> String {
        if self.uphill_decel {
            format!(
                "cupbraking:uphill_decel:{}_{}:{},{},{}",
                self.zone.0, self.zone.1, self.cell[0], self.cell[1], self.cell[2]
            )
        } else if self.flat_reverse {
            format!(
                "cupbraking:flat:{}_{}:{},{},{}:{}",
                self.zone.0,
                self.zone.1,
                self.cell[0],
                self.cell[1],
                self.cell[2],
                self.target_spd as i32
            )
        } else {
            format!(
                "brakinghsg:{}:{}_{}:{},{},{}:{}",
                self.bypass.tag(),
                self.zone.0,
                self.zone.1,
                self.cell[0],
                self.cell[1],
                self.cell[2],
                self.target_spd as i32
            )
        }
    }

    fn obj_weight(&self, _: &St) -> f64 {
        22.0
    }

    fn base_criteria(&self, s: &St) -> bool {
        if s.zone() != self.zone || !s.alive() || !s.controllable() || s.action & ACT_FLAG_SWIMMING != 0 {
            return false;
        }
        let ny = s.floor_normal[1];
        if self.uphill_decel {
            return ny > 0.01
                && ny < FLAT_NY
                && (s.forward_vel <= UPHILL_DECEL_MIN_FV || s.action == ACT_DECELERATING)
                && facing_downhill(s);
        }
        if self.flat_reverse {
            return ny >= FLAT_NY
                && (s.forward_vel <= FLAT_BLJ_MIN_FV
                    || (matches!(s.action, ACT_CROUCH_SLIDE | ACT_BRAKING | ACT_MOVE_PUNCHING)
                        && s.forward_vel >= FLAT_REV_MIN_POS));
        }
        let slide = slide_zone(s.zone());
        let shallow = is_shallow_water_state(s);
        let on_hsg_slope = classify_braking_bypass(s.floor_type, s.floor_normal, slide, shallow).is_some();
        let in_setup = matches!(
            s.action,
            ACT_BRAKING | ACT_CROUCH_SLIDE | ACT_FREEFALL_LAND | ACT_TURNING_AROUND
        );
        if on_hsg_slope || (in_setup && ny > 0.01 && ny < FLAT_NY) {
            return true;
        }
        if let Some(t) = self.approach {
            return s.hdist(t.pos) <= PROACTIVE_SLOPE_HDIST + 50.0
                && (s.pos[1] - t.pos[1]).abs() <= PROACTIVE_SLOPE_VDIST + 25.0;
        }
        false
    }

    fn steer_target(&self, s: &St) -> Option<[f32; 3]> {
        if let Some(t) = self.approach
            && s.zone() == self.zone
            && net_braking_accel(s.floor_type, s.floor_normal, slide_zone(s.zone())) <= 0.0
        {
            return Some(t.pos);
        }
        None
    }

    fn precision(&self) -> Precision {
        Precision::Precise
    }

    fn ga_budget(&self) -> Option<GaBudget> {
        Some(GaBudget {
            population: 32,
            generations: 8,
            horizon: 220,
        })
    }

    fn pad_overlay(&self) -> Option<PadOverlay> {
        let target_spd = self.target_spd;
        let flat_reverse = self.flat_reverse;
        let uphill_decel = self.uphill_decel;
        let planned_bypass = self.bypass;
        Some(PadOverlay::keyed(move |traj, pads, g| {
            if let Some(s) = traj.last() {
                let ny = s.floor_normal[1];
                let spd = s.forward_vel.abs();
                let held_b = pads.last().is_some_and(|p| p.button & B_BUTTON != 0);
                if uphill_decel {
                    // Backward C_UP uphill coast: holding U_CBUTTONS with neutral stick while
                    // moving backward uphill enters ACT_DECELERATING (-1 u/f, ignores uphill
                    // slope deceleration) and exits cleanly into ACT_FREEFALL at ledge drop.
                    if s.action == ACT_FREEFALL {
                        return (g, false);
                    }
                    if ny < FLAT_NY && (s.forward_vel <= UPHILL_DECEL_MIN_FV || s.action == ACT_DECELERATING) {
                        return (GamePad::new(U_CBUTTONS, 0, 0), false);
                    }
                    return (g, false);
                }
                if flat_reverse {
                    // Flat-ground BLJ exit speed reversal (50-star door TAS combo):
                    // Z + C-Up (aimed by genome stick) -> positive CROUCH_SLIDE ->
                    // C-Up -> BRAKING -> B / A+B -> JUMP_KICK.
                    if s.action == ACT_MOVE_PUNCHING && s.forward_vel >= FLAT_REV_MIN_POS {
                        return (GamePad::new(A_BUTTON, g.stick_x, g.stick_y), false);
                    }
                    if s.action == ACT_BRAKING && s.forward_vel >= FLAT_REV_MIN_POS {
                        if !held_b {
                            return (GamePad::new(A_BUTTON | B_BUTTON, g.stick_x, g.stick_y), true);
                        }
                        return (GamePad::new(U_CBUTTONS, 0, 0), false);
                    }
                    if s.action == ACT_CROUCH_SLIDE && s.forward_vel >= FLAT_REV_MIN_POS {
                        return (GamePad::new(U_CBUTTONS, 0, 0), false);
                    }
                    if s.forward_vel <= FLAT_BLJ_MIN_FV && ny >= FLAT_NY {
                        return (GamePad::new(Z_TRIG | U_CBUTTONS, g.stick_x, g.stick_y), true);
                    }
                    return (g, false);
                }

                let slide = slide_zone(s.zone());
                let shallow = is_shallow_water_state(s);
                let live_bypass = classify_braking_bypass(s.floor_type, s.floor_normal, slide, shallow)
                    .map(|(b, _)| b)
                    .unwrap_or(planned_bypass);
                let needs_cup = matches!(live_bypass, BrakingBypass::CUp);
                let brake_hold_btn = if needs_cup { U_CBUTTONS } else { 0 };

                // High-speed jump-kick exit (`B -> MOVE_PUNCHING -> A+B JUMP_KICK`, CATALOGUE G14):
                if s.action == ACT_MOVE_PUNCHING && spd >= 80.0 {
                    return (GamePad::new(A_BUTTON, g.stick_x, g.stick_y), false);
                }
                if s.action == ACT_BRAKING && spd >= 2.0 && net_braking_accel(s.floor_type, s.floor_normal, slide) > 0.0 {
                    // Exit into jump-kick / move-punch if speed built and genome presses B.
                    if spd >= (target_spd - 10.0).max(80.0) && !held_b && g.button & B_BUTTON != 0 {
                        return (GamePad::new(A_BUTTON | B_BUTTON, 0, 0), false);
                    }
                    // CUp holds U_CBUTTONS + neutral; ShallowWater / SubSlipNeutral need ONLY neutral stick!
                    return (GamePad::new(brake_hold_btn, 0, 0), false);
                }
                // In ACT_TURNING_AROUND on a button-free bypass, neutral stick transitions directly
                // into ACT_BRAKING (`act_turning_around:981`) with zero C-Up!
                if s.action == ACT_TURNING_AROUND && !needs_cup && net_braking_accel(s.floor_type, s.floor_normal, slide) > 0.0 {
                    return (GamePad::new(0, 0, 0), false);
                }
                // Positive-speed braking entry on HSG slopes:
                if matches!(s.action, ACT_WALKING | ACT_DECELERATING)
                    && s.forward_vel >= 16.0
                    && net_braking_accel(s.floor_type, s.floor_normal, slide) > 0.0
                    && facing_downhill(s)
                {
                    if needs_cup {
                        return (GamePad::new(U_CBUTTONS, 0, 0), false);
                    } else if s.action == ACT_WALKING {
                        // Button-free entry: hold stick opposite facing -> ACT_TURNING_AROUND -> neutral -> ACT_BRAKING.
                        let (sx, sy) = stick_along(s, s.yaw as i32 + 0x8000);
                        return (GamePad::new(0, sx, sy), false);
                    } else {
                        return (GamePad::new(0, 0, 0), false);
                    }
                }
                // In ACT_CROUCH_SLIDE on a steep slope with negative speed, press C-Up to enter ACT_BRAKING.
                if s.action == ACT_CROUCH_SLIDE
                    && s.forward_vel < -4.0
                    && net_braking_accel(s.floor_type, s.floor_normal, slide) > 0.0
                {
                    return (GamePad::new(U_CBUTTONS, 0, 0), false);
                }
                // On ACT_FREEFALL_LAND with negative speed: neutral for frames 1..3, fresh Z + stick on frame 4.
                if s.action == ACT_FREEFALL_LAND && s.forward_vel < -0.5 {
                    let ff_frames = traj
                        .iter()
                        .rev()
                        .take_while(|st| st.action == ACT_FREEFALL_LAND)
                        .count();
                    if ff_frames >= 4 {
                        return (GamePad::new(g.button | Z_TRIG, g.stick_x, g.stick_y), false);
                    } else {
                        return (GamePad::new(0, 0, 0), false);
                    }
                }
            }
            (g, false)
        }))
    }

    fn eta(&self, s: &St, start: &St, _mem: &mut Mem) -> Eta {
        if s.zone() != self.zone || !s.alive() || s.action & ACT_FLAG_SWIMMING != 0 {
            return Eta::Lost;
        }
        let spd = s.forward_vel.abs();
        if self.uphill_decel {
            // Done once Mario coasts off the uphill ledge/crest into ACT_FREEFALL keeping speed
            // or gains substantial elevation uphill via ACT_DECELERATING.
            if (s.action == ACT_FREEFALL && spd >= 12.0 && s.pos[1] > start.pos[1] + 20.0)
                || (s.pos[1] > start.pos[1] + 180.0 && spd >= 10.0)
            {
                return Eta::Done;
            }
            let dy_rem = (start.pos[1] + 180.0 - s.pos[1]).max(0.0);
            if s.action == ACT_DECELERATING && spd > 4.0 {
                return Eta::Frames((dy_rem / (spd * 0.25).max(2.0)) as f64 + 1.0);
            }
            return Eta::Frames((dy_rem / 6.0) as f64 + 8.0);
        }
        if self.flat_reverse {
            let need_pos = (start.forward_vel.abs() * 0.65).max(FLAT_REV_MIN_POS);
            if s.action == ACT_JUMP_KICK && s.forward_vel >= need_pos {
                return Eta::Done;
            }
            if s.action == ACT_MOVE_PUNCHING && s.forward_vel >= FLAT_REV_MIN_POS {
                return Eta::Frames(1.0);
            }
            if s.action == ACT_BRAKING && s.forward_vel >= FLAT_REV_MIN_POS {
                return Eta::Frames(2.0);
            }
            if s.action == ACT_CROUCH_SLIDE && s.forward_vel >= FLAT_REV_MIN_POS {
                return Eta::Frames(3.0);
            }
            if s.action == ACT_CROUCH_SLIDE && s.forward_vel <= FLAT_BLJ_MIN_FV {
                return Eta::Frames(5.0);
            }
            if s.forward_vel <= FLAT_BLJ_MIN_FV {
                return Eta::Frames(6.0);
            }
            return Eta::Frames(40.0 + (80.0 - spd).max(0.0) as f64 * 0.5);
        }

        // Success: reached target hyperspeed in ACT_BRAKING, or exited into FREEFALL / JUMP_KICK at speed!
        if (s.action == ACT_BRAKING && spd >= self.target_spd)
            || (matches!(s.action, ACT_FREEFALL | ACT_JUMP_KICK | ACT_MOVE_PUNCHING)
                && spd >= 120.0
                && start.forward_vel.abs() < 110.0)
        {
            return Eta::Done;
        }

        let slide = slide_zone(s.zone());
        let a_net = net_braking_accel(s.floor_type, s.floor_normal, slide);

        // Phase 2: Actively building speed in ACT_BRAKING using decomp exact per-class net slope accel.
        if s.action == ACT_BRAKING && spd > 2.0 {
            let rem = (self.target_spd - spd).max(0.0);
            let rate = a_net.max(0.15);
            return Eta::Frames(((rem / rate) as f64 + 2.0).max(1.0));
        }

        // Phase 1c: Turning around on a button-free HSG slope (1 frame to ACT_BRAKING).
        if s.action == ACT_TURNING_AROUND && a_net > 0.0 {
            let rem = (self.target_spd - spd).max(0.0);
            return Eta::Frames(((rem / a_net.max(0.15)) as f64 + 3.5).max(3.0));
        }

        // Phase 1b: Positive-speed WALKING / DECELERATING facing downhill on an HSG slope.
        if matches!(s.action, ACT_WALKING | ACT_DECELERATING)
            && s.forward_vel >= 16.0
            && a_net > 0.0
            && facing_downhill(s)
        {
            let rem = (self.target_spd - spd).max(0.0);
            return Eta::Frames(((rem / a_net.max(0.15)) as f64 + 5.0).max(4.0));
        }

        // Phase 1a: In negative ACT_CROUCH_SLIDE or ACT_FREEFALL_LAND approaching a slope.
        if s.action == ACT_CROUCH_SLIDE && s.forward_vel < -1.0 {
            return Eta::Frames((60.0 - (-s.forward_vel).min(40.0) as f64 * 0.5).max(35.0));
        }
        if s.action == ACT_FREEFALL_LAND && s.forward_vel < -0.5 {
            return Eta::Frames(65.0);
        }

        // Phase 1d: Already on an HSG slope, aligning downhill and building run-up to >= 16u/f.
        if a_net > 0.0 {
            let down_yaw =
                (s.floor_normal[0].atan2(s.floor_normal[2]) * 32768.0 / std::f32::consts::PI) as i32;
            let rem = (self.target_spd - spd).max(0.0);
            let turn = super::freesetup::turn_frames(s, down_yaw) * 0.25;
            let spd_up = super::freesetup::speed_frames(s.forward_vel, 16.0) * 0.25;
            return Eta::Frames(((rem / a_net.max(0.15)) as f64 + 6.0 + turn + spd_up).max(5.5));
        }

        // Phase 0: Proactive approach toward a nearby static HSG slope (handoff + downhill align).
        if let Some(t) = self.approach {
            let base_slope = ((self.target_spd - 16.0).max(0.0) / t.net_accel.max(0.15)) as f64 + 12.0;
            let handoff = super::freesetup::handoff_frames(s, t.pos, t.down_yaw, 20.0);
            let dy = (s.pos[1] - t.pos[1]).abs() as f64 / 40.0;
            return Eta::Frames(base_slope + handoff + dy);
        }

        Eta::Frames(85.0)
    }
}

pub fn generate(b: &St, out: &mut Vec<Arc<dyn Objective>>) {
    if !b.alive() || !b.controllable() || b.action & ACT_FLAG_SWIMMING != 0 {
        return;
    }
    obrrt_core::geo::want_static_floors();
    let ny = b.floor_normal[1];
    let slide = slide_zone(b.zone());
    let shallow = is_shallow_water_state(b);
    let classified = classify_braking_bypass(b.floor_type, b.floor_normal, slide, shallow);
    let in_setup = matches!(
        b.action,
        ACT_BRAKING | ACT_CROUCH_SLIDE | ACT_FREEFALL_LAND | ACT_TURNING_AROUND
    ) && ny > 0.01
        && ny < FLAT_NY;
    let flat_blj = ny >= FLAT_NY && b.forward_vel <= FLAT_BLJ_MIN_FV;
    let uphill_back = ny > 0.01
        && ny < FLAT_NY
        && b.forward_vel <= UPHILL_DECEL_MIN_FV
        && facing_downhill(b);
    let cell = [
        (b.pos[0] / 500.0).floor() as i32,
        (b.pos[1] / 500.0).floor() as i32,
        (b.pos[2] / 500.0).floor() as i32,
    ];
    if uphill_back {
        out.push(Arc::new(BrakingHsg {
            zone: b.zone(),
            cell,
            target_spd: b.forward_vel.abs(),
            bypass: BrakingBypass::CUp,
            flat_reverse: false,
            uphill_decel: true,
            approach: None,
        }));
    }
    if let Some((bypass, _)) = classified {
        let target_spd = if b.forward_vel.abs() >= 140.0 {
            265.0
        } else {
            TARGET_HSG_SPD
        };
        out.push(Arc::new(BrakingHsg {
            zone: b.zone(),
            cell,
            target_spd,
            bypass,
            flat_reverse: false,
            uphill_decel: false,
            approach: None,
        }));
    } else if in_setup {
        let target_spd = if b.forward_vel.abs() >= 140.0 {
            265.0
        } else {
            TARGET_HSG_SPD
        };
        out.push(Arc::new(BrakingHsg {
            zone: b.zone(),
            cell,
            target_spd,
            bypass: if shallow {
                BrakingBypass::ShallowWater
            } else {
                BrakingBypass::CUp
            },
            flat_reverse: false,
            uphill_decel: false,
            approach: None,
        }));
    } else if !flat_blj
        && let Some(hsg_tris) = zone_hsg_tris(b.zone())
        && !hsg_tris.is_empty()
    {
        let water = obrrt_core::geo::static_water(b.zone()).unwrap_or_default();
        let slopes = nearby_hsg_slopes(
            &hsg_tris,
            &water,
            slide,
            b.pos,
            PROACTIVE_SLOPE_HDIST,
            PROACTIVE_SLOPE_VDIST,
            // An active uphill deceleration already uses one braking slot.
            PROACTIVE_SLOPE_LIMIT - usize::from(uphill_back),
        );
        for t in slopes {
            let slope_cell = [
                (t.pos[0] / 500.0).floor() as i32,
                (t.pos[1] / 500.0).floor() as i32,
                (t.pos[2] / 500.0).floor() as i32,
            ];
            out.push(Arc::new(BrakingHsg {
                zone: b.zone(),
                cell: slope_cell,
                target_spd: TARGET_HSG_SPD,
                bypass: t.bypass,
                flat_reverse: false,
                uphill_decel: false,
                approach: Some(t),
            }));
        }
    }
    if flat_blj {
        out.push(Arc::new(BrakingHsg {
            zone: b.zone(),
            cell,
            target_spd: (b.forward_vel.abs() * 0.75).max(FLAT_REV_MIN_POS),
            bypass: BrakingBypass::CUp,
            flat_reverse: true,
            uphill_decel: false,
            approach: None,
        }));
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::extra::tech::testkit::st;
    use obrrt_core::fold;
    use obrrt_core::layout::{LEVEL_CASTLE, LEVEL_CCM, LEVEL_WF};

    #[test]
    fn flat_ground_blj_reversal_combo() {
        let mut start = st(LEVEL_CASTLE, 2, [0.0, 1000.0, 0.0], ACT_WALKING);
        start.forward_vel = -150.0;

        let mut out = Vec::new();
        generate(&start, &mut out);
        assert_eq!(out.len(), 1);
        let obj = &out[0];
        assert_eq!(obj.kind(), "Tech::BrakingHsg");
        assert!(obj.base_criteria(&start));

        let ov = obj.pad_overlay().unwrap();
        let g = GamePad::new(0, 64, -90);
        // Step 1: flat ground fv <= -80 -> Z + U_CBUTTONS with genome stick.
        let p0 = ov.pad(&[start.clone()], &[], g);
        assert_eq!(p0.button, Z_TRIG | U_CBUTTONS);
        assert_eq!((p0.stick_x, p0.stick_y), (64, -90));

        // Step 2: positive CROUCH_SLIDE -> U_CBUTTONS to enter BRAKING.
        let mut cs = start.clone();
        cs.action = ACT_CROUCH_SLIDE;
        cs.forward_vel = 135.0;
        let p1 = ov.pad(&[start.clone(), cs.clone()], &[p0], g);
        assert_eq!(p1.button, U_CBUTTONS);

        // Step 3: positive BRAKING -> A + B to launch JUMP_KICK.
        let mut brk = start.clone();
        brk.action = ACT_BRAKING;
        brk.forward_vel = 130.0;
        let p2 = ov.pad(&[start.clone(), cs.clone(), brk.clone()], &[p0, p1], g);
        assert_eq!(p2.button, A_BUTTON | B_BUTTON);

        // Step 4: MOVE_PUNCHING -> A to finish JUMP_KICK.
        let mut mp = start.clone();
        mp.action = ACT_MOVE_PUNCHING;
        mp.forward_vel = 128.0;
        let p3 = ov.pad(&[start.clone(), cs.clone(), brk.clone(), mp.clone()], &[p0, p1, p2], g);
        assert_eq!(p3.button, A_BUTTON);

        // Step 5: JUMP_KICK at positive speed -> Done!
        let mut jk = start.clone();
        jk.action = ACT_JUMP_KICK;
        jk.forward_vel = 125.0;

        let traj = vec![start, cs, brk, mp, jk];
        let (met, etas) = fold(obj.as_ref(), &traj);
        assert_eq!(met, Some(4), "{etas:?}");
        let f: Vec<f64> = etas.iter().map(|e| e.frames()).collect();
        assert!(f.windows(2).all(|w| w[1] < w[0]), "ETA not strictly decreasing: {f:?}");
    }

    #[test]
    fn three_way_braking_bypasses_classify_and_drive_overlay() {
        // 1. CUp bypass on steep SURFACE_SLIPPERY (0x14, 40 deg: 2.7*sin(40)=1.736 > 1.4 -> net +0.336)
        let sin40 = 40.0f32.to_radians().sin();
        let cos40 = 40.0f32.to_radians().cos();
        let (b_cup, net_cup) =
            classify_braking_bypass(0x14, [0.0, cos40, sin40], false, false).unwrap();
        assert_eq!(b_cup, BrakingBypass::CUp);
        assert!((net_cup - (2.7 * sin40 - 1.4)).abs() < 1e-4);

        let mut s_cup = st(LEVEL_WF, 1, [0.0, 500.0, 0.0], ACT_BRAKING);
        s_cup.floor_type = 0x14;
        s_cup.floor_normal = [0.0, cos40, sin40];
        s_cup.forward_vel = 40.0;
        let mut out = Vec::new();
        generate(&s_cup, &mut out);
        assert_eq!(out.len(), 1);
        let pad_cup = out[0].pad_overlay().unwrap().pad(&[s_cup.clone()], &[], GamePad::default());
        assert_eq!(pad_cup, GamePad::new(U_CBUTTONS, 0, 0));

        // 2. ShallowWater bypass on steep SURFACE_SLIPPERY (0x14) in shallow water: NO C-Up needed!
        let mut s_water = s_cup.clone();
        s_water.water_level = 580;
        s_water.floor_y = 500.0; // wl - floor_y = 80 <= 120, pos[1] = 500 <= 540
        assert!(is_shallow_water_state(&s_water));
        let (b_w, _) = classify_braking_bypass(0x14, [0.0, cos40, sin40], false, true).unwrap();
        assert_eq!(b_w, BrakingBypass::ShallowWater);

        out.clear();
        generate(&s_water, &mut out);
        assert_eq!(out.len(), 1);
        let pad_water = out[0]
            .pad_overlay()
            .unwrap()
            .pad(&[s_water.clone()], &[], GamePad::new(U_CBUTTONS, 40, 40));
        assert_eq!(pad_water, GamePad::new(0, 0, 0), "ShallowWater must not require C-Up!");

        // Submerged below water_level - 120 is NOT shallow water!
        let mut s_deep = s_water.clone();
        s_deep.floor_y = 440.0;
        s_deep.pos[1] = 440.0;
        assert!(!is_shallow_water_state(&s_deep));

        // 3. SubSlipNeutral bypass: 7 deg VerySlippery ice (0x13) on non-slide terrain!
        // 0.9848 < cos(7 deg) = 0.9925 <= 0.9962 -> is_slope=true, is_slippery=false,
        // 5.3 * sin(7 deg) = 0.6459 > 0.4 -> net +0.2459 with NO C-Up and NO water!
        let sin7 = 7.0f32.to_radians().sin();
        let cos7 = 7.0f32.to_radians().cos();
        let (b_sub, net_sub) =
            classify_braking_bypass(0x13, [0.0, cos7, sin7], false, false).unwrap();
        assert_eq!(b_sub, BrakingBypass::SubSlipNeutral);
        assert!((net_sub - (5.3 * sin7 - 0.4)).abs() < 1e-4);

        let mut s_sub = st(LEVEL_CCM, 1, [0.0, 500.0, 0.0], ACT_BRAKING);
        s_sub.floor_type = 0x13;
        s_sub.floor_normal = [0.0, cos7, sin7];
        s_sub.forward_vel = 40.0;
        out.clear();
        generate(&s_sub, &mut out);
        assert_eq!(out.len(), 1);
        let pad_sub = out[0]
            .pad_overlay()
            .unwrap()
            .pad(&[s_sub.clone()], &[], GamePad::new(U_CBUTTONS, 50, -50));
        assert_eq!(pad_sub, GamePad::new(0, 0, 0), "SubSlipNeutral must not require C-Up!");

        // Verify strictly decreasing ETA across speed build to Done!
        let mut s_mid = s_sub.clone();
        s_mid.forward_vel = 95.0;
        let mut s_done = s_sub.clone();
        s_done.forward_vel = 155.0;
        let (met, etas) = fold(out[0].as_ref(), &[s_sub, s_mid, s_done]);
        assert_eq!(met, Some(2), "{etas:?}");
        assert!(etas[1].frames() < etas[0].frames());

        // Default floor (0x00) never satisfies braking HSG (1.7 * sin <= 1.7 < 4.0)
        assert!(classify_braking_bypass(0x00, [0.0, 0.5, 0.866], false, true).is_none());
    }

    #[test]
    fn proactive_pre_slope_discovery_bounded_and_phase0_eta_monotonic() {
        let sin25 = 25.0f32.to_radians().sin();
        let cos25 = 25.0f32.to_radians().cos();
        // Zone (994, 1): flat floor around origin, plus 3 VerySlippery (0x13) slopes at z=300, z=420, x=450
        // and one Default (0x00) non-qualifying steep slope at z=-150.
        let make_slope = |cx: f32, cy: f32, cz: f32, kind: i16| Tri {
            v: [
                [cx - 80.0, cy + 40.0, cz - 80.0],
                [cx + 80.0, cy + 40.0, cz - 80.0],
                [cx, cy - 40.0, cz + 80.0],
            ],
            n: [0.0, cos25, sin25],
            kind,
            room: 0,
        };
        let floors = vec![
            // Flat ground at y=0
            Tri { v: [[-800.0, 0.0, -800.0], [-800.0, 0.0, 200.0], [800.0, 0.0, 200.0]], n: [0.0, 1.0, 0.0], kind: 0x00, room: 0 },
            // Default steep slope (does NOT qualify for braking HSG!)
            make_slope(0.0, 0.0, -150.0, 0x00),
            // 3 qualifying VerySlippery slopes in distinct 400u cells
            make_slope(0.0, 0.0, 320.0, 0x13),
            make_slope(450.0, 0.0, 50.0, 0x13),
            make_slope(-450.0, 0.0, 50.0, 0x13),
        ];
        obrrt_core::geo::insert_static_surfaces((994, 1), floors, vec![], vec![]);

        // Mario walking on flat ground near the 3 slopes -> capped at <= 2 nearest slopes!
        let mut s0 = st(994, 1, [0.0, 0.0, 0.0], ACT_WALKING);
        s0.forward_vel = 24.0;
        let mut out = Vec::new();
        generate(&s0, &mut out);
        assert!(
            !out.is_empty() && out.len() <= PROACTIVE_SLOPE_LIMIT,
            "expected 1..=2 proactive slope objectives, got {}",
            out.len()
        );
        let obj = &out[0];
        assert!(obj.base_criteria(&s0));
        assert!(obj.steer_target(&s0).is_some(), "proactive BrakingHsg should steer onto target slope");

        // An uphill slide gets the active maneuver and one nearby slope.
        let mut uphill = s0.clone();
        uphill.floor_normal = [0., cos25, sin25];
        uphill.yaw = 0;
        uphill.forward_vel = -24.;
        let mut choices = Vec::new();
        generate(&uphill, &mut choices);
        assert_eq!(choices.len(), PROACTIVE_SLOPE_LIMIT);
        assert!(choices[0].key().starts_with("cupbraking:uphill_decel:"));
        assert!(choices[1].steer_target(&uphill).is_some());

        // Open flat area far from any qualifying slope -> 0 objectives (no spam!).
        let far_flat = st(994, 1, [0.0, 0.0, -2000.0], ACT_WALKING);
        let mut out_far = Vec::new();
        generate(&far_flat, &mut out_far);
        assert!(out_far.is_empty(), "must not emit BrakingHsg far from qualifying slopes");

        // Too far vertically (y=600 > 250u above slopes): 0 objectives!
        let high_flat = st(994, 1, [0.0, 600.0, 0.0], ACT_WALKING);
        let mut out_high = Vec::new();
        generate(&high_flat, &mut out_high);
        assert!(out_high.is_empty());

        // Smooth monotonic Phase-0 -> On-Slope -> Phase-1b -> Phase-1c -> Phase-2 -> Done ETA!
        let mut s1 = s0.clone();
        s1.pos = [0.0, 0.0, 180.0]; // closer to slope at z=320

        let mut s2 = s1.clone();
        s2.pos = [0.0, 0.0, 300.0];
        s2.floor_type = 0x13;
        s2.floor_normal = [0.0, cos25, sin25];
        s2.forward_vel = 10.0; // stepped onto slope, building up

        let mut s3 = s2.clone();
        s3.forward_vel = 24.0; // Phase 1b downhill walking >= 16

        let mut s4 = s3.clone();
        s4.action = ACT_TURNING_AROUND; // Phase 1c

        let mut s5 = s4.clone();
        s5.action = ACT_BRAKING; // Phase 2
        s5.forward_vel = 40.0;

        let mut s6 = s5.clone();
        s6.forward_vel = 155.0; // Done!

        let (met, etas) = fold(obj.as_ref(), &[s0, s1, s2, s3, s4, s5, s6]);
        assert_eq!(met, Some(6), "{etas:?}");
        for w in etas[..6].windows(2) {
            assert!(w[1].frames() < w[0].frames(), "BrakingHsg ETA not strictly decreasing: {etas:?}");
        }
        assert_eq!(etas[6], Eta::Done);
    }

    #[test]
    fn backward_cup_uphill_inverse_matches_exact_step_sum() {
        let (t, fv0) = solve_backward_cup_uphill_inverse(100.0, 0.9, 60).unwrap();
        assert!(fv0 < 0.0);
        let mut fv = fv0.abs();
        let mut traveled = 0.0f32;
        for _ in 0..t {
            fv = (fv - 1.0).max(0.0);
            traveled += fv * 0.9;
        }
        assert!((traveled - 100.0).abs() < 1e-3, "traveled={traveled} over {t}f from fv0={fv0}");
    }
}
