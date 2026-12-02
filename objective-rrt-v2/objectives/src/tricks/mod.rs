//! Universal Locational Trick & Facet Pool (`tricks/sm64_tricks.json`,
//! `schema_version: 2`, backward-compatible with `schema_version: 1`) and
//! free-form quarter-step BLJ objectives (`Trick::BljClip::<id>`,
//! `Trick::BljFlight::<id>`).
//!
//! Loaded once via [`TrickPool::global`] from `OBRRT_TRICKS` if set, else the
//! embedded `tricks/sm64_tricks.json` file. Parsed directly via
//! `serde_json::Value` so `obrrt-objectives` requires no extra dependencies.

pub mod qstep;

use std::collections::HashMap;
use std::sync::{Arc, OnceLock};

use obrrt_core::geo::static_floors;
use obrrt_core::{DenseKeep, Eta, GaBudget, Mem, Objective, PadOverlay, Precision, St, Version, frames_for};
use serde_json::Value;

use crate::extra::tech::blj;
use qstep::{FreeformBljCfg, aabb_center, freeform_blj_overlay, freeform_blj_setup_eta, in_aabb, qstep_clip_eta};

const EMBEDDED_TRICKS_JSON: &str = include_str!("../../../tricks/sm64_tricks.json");

/// `MARIO_VANISH_CAP` (include/sm64.h).
pub const MARIO_VANISH_CAP: u32 = 0x02;
/// `MARIO_METAL_CAP` (include/sm64.h).
pub const MARIO_METAL_CAP: u32 = 0x04;
/// `MARIO_WING_CAP` (include/sm64.h).
pub const MARIO_WING_CAP: u32 = 0x08;

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum TrickKind {
    BljClip,
    BljFlight,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum LaunchMode {
    ContinuousStairs,
    Riser,
    Elevator,
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct ObjectReq {
    pub bhv: String,
    pub min_count: usize,
}

#[derive(Debug, Clone, Default, PartialEq, Eq)]
pub struct TrickRequirements {
    pub versions: Vec<Version>,
    pub acts: Option<Vec<u8>>,
    pub min_stars: Option<i16>,
    pub max_stars: Option<i16>,
    pub min_keys: Option<u8>,
    pub max_keys: Option<u8>,
    pub require_key_1: Option<bool>,
    pub require_key_2: Option<bool>,
    pub require_ddd_sub: Option<bool>,
    pub missing_any_stars: Vec<(i16, u8)>,
    pub require_all_stars: Vec<(i16, u8)>,
    pub save_flags_all: u32,
    pub save_flags_none: u32,
    pub caps_all: u32,
    pub caps_none: u32,
    pub min_health: Option<i16>,
    pub holding: Option<bool>,
    pub require_objects: Vec<ObjectReq>,
    pub not_past_goal: bool,
}

impl TrickRequirements {
    /// Checks all state-level requirements against `s` (everything except
    /// zone/trigger_region/not_past_goal).
    pub fn matches(&self, s: &St) -> bool {
        if !obrrt_core::version::applies(&self.versions) {
            return false;
        }
        if let Some(ref acts) = self.acts {
            if !acts.contains(&s.act) {
                return false;
            }
        }
        if let Some(min_s) = self.min_stars {
            if s.stars < min_s {
                return false;
            }
        }
        if let Some(max_s) = self.max_stars {
            if s.stars > max_s {
                return false;
            }
        }
        if let Some(min_k) = self.min_keys {
            if s.keys < min_k {
                return false;
            }
        }
        if let Some(max_k) = self.max_keys {
            if s.keys > max_k {
                return false;
            }
        }
        if let Some(req) = self.require_key_1 {
            if s.has_key_1() != req {
                return false;
            }
        }
        if let Some(req) = self.require_key_2 {
            if s.has_key_2() != req {
                return false;
            }
        }
        if let Some(req) = self.require_ddd_sub {
            let has_ddd_sub = (s.course_stars[8] & 1) != 0;
            if has_ddd_sub != req {
                return false;
            }
        }
        if !self.missing_any_stars.is_empty()
            && !self
                .missing_any_stars
                .iter()
                .any(|&(c, idx)| !s.has_star(c, idx))
        {
            return false;
        }
        if !self
            .require_all_stars
            .iter()
            .all(|&(c, idx)| s.has_star(c, idx))
        {
            return false;
        }
        if (s.save_flags & self.save_flags_all) != self.save_flags_all {
            return false;
        }
        if (s.save_flags & self.save_flags_none) != 0 {
            return false;
        }
        if (s.mario_flags & self.caps_all) != self.caps_all {
            return false;
        }
        if (s.mario_flags & self.caps_none) != 0 {
            return false;
        }
        if let Some(min_h) = self.min_health {
            if s.health < min_h {
                return false;
            }
        }
        if let Some(req_hold) = self.holding {
            if s.holding != req_hold {
                return false;
            }
        }
        if !self.require_objects.is_empty() {
            let objs = s.objects();
            for req in &self.require_objects {
                let count = objs
                    .iter()
                    .filter(|o| o.bhv_name() == req.bhv.as_str())
                    .count();
                if count < req.min_count {
                    return false;
                }
            }
        }
        true
    }
}

#[derive(Debug, Clone, Copy, PartialEq)]
pub enum TriggerRegion {
    WholeZone,
    Sphere { center: [f32; 3], radius: f32 },
    Aabb { min: [f32; 3], max: [f32; 3] },
}

impl TriggerRegion {
    pub fn contains(&self, pos: [f32; 3]) -> bool {
        match *self {
            TriggerRegion::WholeZone => true,
            TriggerRegion::Sphere { center, radius } => {
                let dx = pos[0] - center[0];
                let dy = pos[1] - center[1];
                let dz = pos[2] - center[2];
                dx * dx + dy * dy + dz * dz <= radius * radius
            }
            TriggerRegion::Aabb { min, max } => in_aabb(pos, min, max),
        }
    }
}

#[derive(Debug, Clone, PartialEq)]
pub struct LaunchSpec {
    pub mode: LaunchMode,
    pub zone_min: [f32; 3],
    pub zone_max: [f32; 3],
    pub target_yaw: i32,
    pub yaw_tol: u16,
    pub z_max_fv: f32,
    pub riser: Option<[f32; 3]>,
    pub platform_bhv: Option<String>,
    pub approach_hint: Option<[f32; 3]>,
    pub pause_buf_min: f32,
}

#[derive(Debug, Clone, PartialEq)]
pub enum GoalSpec {
    PassPlane {
        /// 0 = x, 1 = y, 2 = z.
        axis: usize,
        /// +1.0 or -1.0.
        dir: f32,
        value: f32,
        bounds: Option<([f32; 3], [f32; 3])>,
        region_tag: Option<String>,
        dest_level: Option<u16>,
    },
    ReachRegion {
        center: [f32; 3],
        radius: f32,
        min_y: Option<f32>,
        region_tag: Option<String>,
        dest_level: Option<u16>,
    },
}

impl GoalSpec {
    pub fn region_tag(&self) -> Option<&str> {
        match self {
            GoalSpec::PassPlane { region_tag, .. } | GoalSpec::ReachRegion { region_tag, .. } => {
                region_tag.as_deref()
            }
        }
    }

    pub fn dest_level(&self) -> Option<u16> {
        match self {
            GoalSpec::PassPlane { dest_level, .. } | GoalSpec::ReachRegion { dest_level, .. } => {
                *dest_level
            }
        }
    }

    /// Whether `pos` (in the trick's zone) satisfies the spatial goal condition.
    pub fn pos_reached(&self, pos: [f32; 3]) -> bool {
        match self {
            GoalSpec::PassPlane { axis, dir, value, bounds, .. } => {
                let past = if *dir >= 0.0 {
                    pos[*axis] > *value
                } else {
                    pos[*axis] < *value
                };
                if !past {
                    return false;
                }
                bounds.is_none_or(|(min, max)| in_aabb(pos, min, max))
            }
            GoalSpec::ReachRegion { center, radius, min_y, .. } => {
                if let Some(my) = min_y {
                    if pos[1] < *my {
                        return false;
                    }
                }
                let dx = pos[0] - center[0];
                let dy = pos[1] - center[1];
                let dz = pos[2] - center[2];
                dx * dx + dy * dy + dz * dz <= radius * radius
            }
        }
    }

    /// Reference target point for steering / distance estimates.
    pub fn aim_point(&self, launch_center: [f32; 3]) -> [f32; 3] {
        match self {
            GoalSpec::PassPlane { axis, dir, value, bounds, .. } => {
                let mut p = bounds.map_or(launch_center, |(min, max)| aabb_center(min, max));
                p[*axis] = *value + 250.0 * *dir;
                p
            }
            GoalSpec::ReachRegion { center, .. } => *center,
        }
    }
}

#[derive(Debug, Clone, Copy, PartialEq)]
pub struct TrickParams {
    pub v_clip: f32,
    pub stop_speed: f32,
    pub free_exit: bool,
    pub weight: f64,
    pub success_value: f64,
    pub ga_budget: GaBudget,
}

#[derive(Debug, Clone)]
pub struct BljExecution {
    pub kind: TrickKind,
    /// Precomputed `"Trick::BljClip::<id>"` or `"Trick::BljFlight::<id>"`.
    pub kind_name: String,
    pub legacy_kind: Option<String>,
    pub launch: LaunchSpec,
    pub goal: GoalSpec,
    pub params: TrickParams,
}

#[derive(Debug, Clone)]
pub enum TrickExecution {
    Blj(BljExecution),
    Native {
        tech_flags: Vec<String>,
        directives: Vec<String>,
        env_flags: HashMap<String, String>,
    },
    FacetOnly,
}

#[derive(Debug, Clone)]
pub struct TrickSpec {
    pub id: String,
    pub name: String,
    pub category: String,
    pub enabled_by_default: bool,
    pub tags: Vec<String>,
    pub level: u16,
    pub area: Option<u8>,
    pub requires: TrickRequirements,
    pub trigger_region: TriggerRegion,
    pub execution: TrickExecution,
    pub directive_weights: HashMap<String, f64>,
}

impl TrickSpec {
    pub fn blj(&self) -> Option<&BljExecution> {
        match &self.execution {
            TrickExecution::Blj(b) => Some(b),
            _ => None,
        }
    }

    pub fn zone_matches(&self, level: u16, area: u8) -> bool {
        self.level == level && self.area.is_none_or(|a| a == area)
    }

    /// Whether `s` is physically in the trick's goal region (within its zone).
    pub fn in_goal_region(&self, s: &St) -> bool {
        let Some(blj) = self.blj() else {
            return false;
        };
        self.zone_matches(s.level, s.area) && blj.goal.pos_reached(s.pos)
    }

    /// Whether the trick's objective is complete at `s` (either reached the
    /// spatial goal in-zone while alive, or warped to `dest_level`).
    pub fn goal_met(&self, s: &St) -> bool {
        let Some(blj) = self.blj() else {
            return false;
        };
        if let Some(dl) = blj.goal.dest_level() {
            if s.level == dl {
                return true;
            }
        }
        s.alive() && self.in_goal_region(s)
    }

    /// Whether `s` is an eligible base state for this trick.
    pub fn applies(&self, s: &St) -> bool {
        if !self.zone_matches(s.level, s.area) || !s.controllable() || !s.alive() {
            return false;
        }
        if !self.requires.matches(s) {
            return false;
        }
        if self.requires.not_past_goal && self.in_goal_region(s) {
            return false;
        }
        self.trigger_region.contains(s.pos)
    }
}

impl BljExecution {
    pub fn freeform_cfg(&self) -> FreeformBljCfg {
        FreeformBljCfg {
            zone_min: self.launch.zone_min,
            zone_max: self.launch.zone_max,
            target_yaw: self.launch.target_yaw,
            yaw_tol: self.launch.yaw_tol,
            z_max_fv: self.launch.z_max_fv,
            riser: self.launch.riser,
            stop_speed: self.params.stop_speed,
            free_exit: self.params.free_exit,
            pause_buf_min: self.launch.pause_buf_min,
            elevator_only: self.launch.mode == LaunchMode::Elevator,
        }
    }

    fn steer_point(&self, s: &St) -> [f32; 3] {
        let launch_center = self
            .launch
            .approach_hint
            .unwrap_or_else(|| aabb_center(self.launch.zone_min, self.launch.zone_max));
        let goal_pt = self.goal.aim_point(launch_center);

        if blj::long_jumping(s) {
            return blj::steer(s, goal_pt);
        }
        if s.forward_vel <= -100.0 {
            return goal_pt;
        }
        if in_aabb(s.pos, self.launch.zone_min, self.launch.zone_max) {
            let rad = self.launch.target_yaw as f32 * std::f32::consts::TAU / 65536.0;
            return [
                s.pos[0] + 300.0 * rad.sin(),
                s.pos[1],
                s.pos[2] + 300.0 * rad.cos(),
            ];
        }
        if let Some(ref bhv) = self.launch.platform_bhv {
            if let Some(o) = s
                .objects()
                .iter()
                .filter(|o| o.bhv_name() == bhv.as_str())
                .min_by(|a, b| {
                    obrrt_core::dist(a.pos, launch_center)
                        .total_cmp(&obrrt_core::dist(b.pos, launch_center))
                })
            {
                return o.pos;
            }
        }
        launch_center
    }
}

/// Indexed pool of standalone SM64 locational tricks & skips.
pub struct TrickPool {
    tricks: Vec<TrickSpec>,
    by_zone: HashMap<(u16, u8), Vec<usize>>,
    by_level_any_area: HashMap<u16, Vec<usize>>,
    by_region_tag: HashMap<String, Vec<usize>>,
}

impl TrickPool {
    /// Global singleton loaded from `OBRRT_TRICKS` if set, else the embedded
    /// `tricks/sm64_tricks.json`.
    pub fn global() -> &'static TrickPool {
        static POOL: OnceLock<TrickPool> = OnceLock::new();
        POOL.get_or_init(|| {
            let text = match std::env::var("OBRRT_TRICKS") {
                Ok(path) if !path.trim().is_empty() => std::fs::read_to_string(&path)
                    .unwrap_or_else(|e| panic!("failed to read OBRRT_TRICKS={path:?}: {e}")),
                _ => EMBEDDED_TRICKS_JSON.to_string(),
            };
            TrickPool::parse_json(&text)
                .unwrap_or_else(|e| panic!("failed to parse sm64_tricks.json: {e}"))
        })
    }

    pub fn parse_json(text: &str) -> Result<TrickPool, String> {
        let root: Value =
            serde_json::from_str(text).map_err(|e| format!("invalid JSON: {e}"))?;
        let ver = root
            .get("schema_version")
            .and_then(Value::as_u64)
            .ok_or_else(|| "missing integer schema_version".to_string())?;
        if ver != 1 && ver != 2 {
            return Err(format!("unsupported schema_version {ver} (expected 1 or 2)"));
        }
        let arr = root
            .get("tricks")
            .and_then(Value::as_array)
            .ok_or_else(|| "missing tricks array".to_string())?;

        let mut tricks = Vec::with_capacity(arr.len());
        let mut by_zone: HashMap<(u16, u8), Vec<usize>> = HashMap::new();
        let mut by_level_any_area: HashMap<u16, Vec<usize>> = HashMap::new();
        let mut by_region_tag: HashMap<String, Vec<usize>> = HashMap::new();

        for (i, item) in arr.iter().enumerate() {
            let spec = if ver == 1 {
                parse_trick_v1(item)
            } else {
                parse_trick_v2(item)
            }
            .map_err(|e| format!("tricks[{i}]: {e}"))?;
            let idx = tricks.len();
            match spec.area {
                Some(area) => by_zone.entry((spec.level, area)).or_default().push(idx),
                None => by_level_any_area.entry(spec.level).or_default().push(idx),
            }
            if let Some(tag) = spec.blj().and_then(|b| b.goal.region_tag()) {
                by_region_tag.entry(tag.to_string()).or_default().push(idx);
            }
            tricks.push(spec);
        }

        Ok(TrickPool {
            tricks,
            by_zone,
            by_level_any_area,
            by_region_tag,
        })
    }

    pub fn tricks(&self) -> &[TrickSpec] {
        &self.tricks
    }

    pub fn for_zone(&self, level: u16, area: u8) -> impl Iterator<Item = &TrickSpec> {
        let exact = self
            .by_zone
            .get(&(level, area))
            .into_iter()
            .flat_map(|idxs| idxs.iter().map(|&i| &self.tricks[i]));
        let any_area = self
            .by_level_any_area
            .get(&level)
            .into_iter()
            .flat_map(|idxs| idxs.iter().map(|&i| &self.tricks[i]));
        exact.chain(any_area)
    }

    pub fn region_reached(&self, tag: &str, s: &St) -> bool {
        self.by_region_tag
            .get(tag)
            .is_some_and(|idxs| idxs.iter().any(|&i| self.tricks[i].in_goal_region(s)))
    }
}

/// Whether `s` is physically inside any trick goal tagged `tag` (e.g.
/// `"behind_jrb_door3"`, `"in_3f_room"`).
pub fn region_reached(tag: &str, s: &St) -> bool {
    TrickPool::global().region_reached(tag, s)
}

fn include_disabled_tricks() -> bool {
    static ALL: OnceLock<bool> = OnceLock::new();
    *ALL.get_or_init(|| std::env::var("OBRRT_TRICKS_ALL").is_ok_and(|v| v == "1"))
}

/// Generates data-driven BLJ trick objectives for `b`'s zone from [`TrickPool::global`].
/// Native and facet-only entries are skipped here so they do not duplicate
/// compiled `extra::tech` directives.
pub fn generate_level(b: &St, out: &mut Vec<Arc<dyn Objective>>) {
    obrrt_core::geo::want_static_floors();
    let all = include_disabled_tricks();
    for spec in TrickPool::global().for_zone(b.level, b.area) {
        let Some(blj) = spec.blj() else {
            continue;
        };
        if !all && !spec.enabled_by_default {
            continue;
        }
        if !spec.applies(b) {
            continue;
        }
        match blj.kind {
            TrickKind::BljClip => out.push(Arc::new(BljClipObj { spec, blj })),
            TrickKind::BljFlight => out.push(Arc::new(BljFlightObj { spec, blj })),
        }
    }
}

// ---------------------------------------------------------------- Objectives

/// Free-form BLJ door/wall clip objective (`"Trick::BljClip::<id>"`).
pub struct BljClipObj {
    spec: &'static TrickSpec,
    blj: &'static BljExecution,
}

impl BljClipObj {
    fn axis_and_lateral(&self, s: &St) -> (f32, f32) {
        let launch_center = self
            .blj
            .launch
            .approach_hint
            .unwrap_or_else(|| aabb_center(self.blj.launch.zone_min, self.blj.launch.zone_max));
        match &self.blj.goal {
            GoalSpec::PassPlane { axis, dir, value, .. } => {
                let rem = ((*value - s.pos[*axis]) * *dir).max(0.0);
                let lat = match *axis {
                    0 => (s.pos[2] - launch_center[2]).abs(),
                    2 => (s.pos[0] - launch_center[0]).abs(),
                    _ => s.hdist(launch_center),
                };
                (rem, lat)
            }
            GoalSpec::ReachRegion { center, radius, .. } => {
                ((s.dist(*center) - *radius).max(0.0), 0.0)
            }
        }
    }
}

impl Objective for BljClipObj {
    fn dense_keep(&self) -> DenseKeep {
        DenseKeep::Every { n: 2, air: true }
    }
    fn kind(&self) -> &'static str {
        &self.blj.kind_name
    }
    fn key(&self) -> String {
        self.blj.kind_name.clone()
    }
    fn needs_objects(&self) -> bool {
        self.blj.launch.platform_bhv.is_some() || !self.spec.requires.require_objects.is_empty()
    }
    fn obj_weight(&self, b: &St) -> f64 {
        if self.spec.applies(b) {
            self.blj.params.weight
        } else {
            0.0
        }
    }
    fn base_criteria(&self, s: &St) -> bool {
        self.spec.applies(s)
    }
    fn ga_budget(&self) -> Option<GaBudget> {
        Some(self.blj.params.ga_budget)
    }
    fn precision(&self) -> Precision {
        Precision::Precise
    }
    fn kinship(&self) -> u32 {
        10
    }
    fn success_value(&self) -> f64 {
        self.blj.params.success_value
    }
    fn versions(&self) -> &[Version] {
        &self.spec.requires.versions
    }
    fn eta(&self, s: &St, _start: &St, mem: &mut Mem) -> Eta {
        if self.spec.goal_met(s) {
            return Eta::Done;
        }
        if !self.spec.zone_matches(s.level, s.area) || !s.alive() {
            return Eta::Lost;
        }
        let sp = blj::chain_step(s, mem);
        let (rem_axis, lateral_err) = self.axis_and_lateral(s);

        if blj::long_jumping(s) && s.forward_vel <= -16.0 {
            let e = qstep_clip_eta(
                rem_axis,
                lateral_err,
                s.yaw as i32,
                self.blj.launch.target_yaw,
                s.forward_vel,
                self.blj.params.v_clip,
            );
            return Eta::Frames(e);
        }

        if sp >= self.blj.params.v_clip * 0.6 && s.forward_vel.abs() >= 60.0 {
            let glide = (rem_axis / s.forward_vel.abs().max(30.0)) as f64
                + (lateral_err / 40.0) as f64;
            return Eta::Frames(glide);
        }

        let chain_at_m16 = qstep_clip_eta(
            rem_axis,
            lateral_err,
            self.blj.launch.target_yaw,
            self.blj.launch.target_yaw,
            -16.0,
            self.blj.params.v_clip,
        );
        let floors = static_floors((s.level, s.area));
        let slice = floors.as_deref().unwrap_or(&[]);
        Eta::Frames(freeform_blj_setup_eta(
            s,
            self.blj.launch.zone_min,
            self.blj.launch.zone_max,
            self.blj.launch.target_yaw,
            slice,
            chain_at_m16,
        ))
    }
    fn pad_overlay(&self) -> Option<PadOverlay> {
        Some(freeform_blj_overlay(self.blj.freeform_cfg()))
    }
    fn steer_target(&self, s: &St) -> Option<[f32; 3]> {
        Some(self.blj.steer_point(s))
    }
    fn steer_button(&self, s: &St) -> u16 {
        blj::button(s)
    }
}

/// Free-form BLJ flight/elevator launch objective (`"Trick::BljFlight::<id>"`).
pub struct BljFlightObj {
    spec: &'static TrickSpec,
    blj: &'static BljExecution,
}

impl BljFlightObj {
    fn rem_dist(&self, s: &St) -> f32 {
        match &self.blj.goal {
            GoalSpec::ReachRegion { center, radius, min_y, .. } => {
                let d3 = (s.dist(*center) - *radius).max(0.0);
                let dy = min_y.map_or(0.0, |my| (my - s.pos[1]).max(0.0));
                d3.max(dy)
            }
            GoalSpec::PassPlane { axis, dir, value, .. } => {
                ((*value - s.pos[*axis]) * *dir).max(0.0)
            }
        }
    }
}

impl Objective for BljFlightObj {
    fn dense_keep(&self) -> DenseKeep {
        DenseKeep::Every { n: 2, air: true }
    }
    fn kind(&self) -> &'static str {
        &self.blj.kind_name
    }
    fn key(&self) -> String {
        self.blj.kind_name.clone()
    }
    fn needs_objects(&self) -> bool {
        self.blj.launch.platform_bhv.is_some() || !self.spec.requires.require_objects.is_empty()
    }
    fn obj_weight(&self, b: &St) -> f64 {
        if self.spec.applies(b) {
            self.blj.params.weight
        } else {
            0.0
        }
    }
    fn base_criteria(&self, s: &St) -> bool {
        self.spec.applies(s)
    }
    fn ga_budget(&self) -> Option<GaBudget> {
        Some(self.blj.params.ga_budget)
    }
    fn precision(&self) -> Precision {
        Precision::Precise
    }
    fn kinship(&self) -> u32 {
        10
    }
    fn success_value(&self) -> f64 {
        self.blj.params.success_value
    }
    fn versions(&self) -> &[Version] {
        &self.spec.requires.versions
    }
    fn eta(&self, s: &St, _start: &St, mem: &mut Mem) -> Eta {
        if self.spec.goal_met(s) {
            return Eta::Done;
        }
        if !self.spec.zone_matches(s.level, s.area) || !s.alive() {
            return Eta::Lost;
        }
        let sp = blj::chain_step(s, mem);
        let rem = self.rem_dist(s);

        if blj::long_jumping(s) && s.forward_vel <= -16.0 {
            let e = qstep_clip_eta(
                rem,
                0.0,
                s.yaw as i32,
                self.blj.launch.target_yaw,
                s.forward_vel,
                self.blj.params.v_clip,
            );
            return Eta::Frames(e);
        }

        if sp >= 100.0 {
            let speed = s.forward_vel.abs().max(30.0);
            let glide = (rem / speed) as f64;
            return Eta::Frames(glide.min(frames_for(rem)));
        }

        let chain_at_m16 = qstep_clip_eta(
            rem,
            0.0,
            self.blj.launch.target_yaw,
            self.blj.launch.target_yaw,
            -16.0,
            self.blj.params.v_clip,
        );
        let floors = static_floors((s.level, s.area));
        let slice = floors.as_deref().unwrap_or(&[]);
        Eta::Frames(freeform_blj_setup_eta(
            s,
            self.blj.launch.zone_min,
            self.blj.launch.zone_max,
            self.blj.launch.target_yaw,
            slice,
            chain_at_m16,
        ))
    }
    fn pad_overlay(&self) -> Option<PadOverlay> {
        Some(freeform_blj_overlay(self.blj.freeform_cfg()))
    }
    fn steer_target(&self, s: &St) -> Option<[f32; 3]> {
        Some(self.blj.steer_point(s))
    }
    fn steer_button(&self, s: &St) -> u16 {
        blj::button(s)
    }
}

// ---------------------------------------------------------------- JSON helpers

fn req_str<'a>(v: &'a Value, key: &str) -> Result<&'a str, String> {
    v.get(key)
        .and_then(Value::as_str)
        .ok_or_else(|| format!("missing string field {key:?}"))
}

fn opt_str(v: &Value, key: &str) -> Option<String> {
    v.get(key).and_then(Value::as_str).map(ToString::to_string)
}

fn req_f32(v: &Value, key: &str) -> Result<f32, String> {
    v.get(key)
        .and_then(Value::as_f64)
        .map(|x| x as f32)
        .ok_or_else(|| format!("missing number field {key:?}"))
}

fn req_f64(v: &Value, key: &str) -> Result<f64, String> {
    v.get(key)
        .and_then(Value::as_f64)
        .ok_or_else(|| format!("missing number field {key:?}"))
}

fn req_i64(v: &Value, key: &str) -> Result<i64, String> {
    v.get(key)
        .and_then(Value::as_i64)
        .ok_or_else(|| format!("missing integer field {key:?}"))
}

fn req_vec3(v: &Value, key: &str) -> Result<[f32; 3], String> {
    let arr = v
        .get(key)
        .and_then(Value::as_array)
        .ok_or_else(|| format!("missing [x,y,z] field {key:?}"))?;
    if arr.len() != 3 {
        return Err(format!("field {key:?} must have length 3"));
    }
    let f = |i: usize| {
        arr[i]
            .as_f64()
            .map(|x| x as f32)
            .ok_or_else(|| format!("field {key:?}[{i}] is not a number"))
    };
    Ok([f(0)?, f(1)?, f(2)?])
}

fn opt_vec3(v: &Value, key: &str) -> Result<Option<[f32; 3]>, String> {
    match v.get(key) {
        None | Some(Value::Null) => Ok(None),
        Some(_) => req_vec3(v, key).map(Some),
    }
}

fn req_aabb(v: &Value, key: &str) -> Result<([f32; 3], [f32; 3]), String> {
    let obj = v
        .get(key)
        .ok_or_else(|| format!("missing aabb field {key:?}"))?;
    Ok((req_vec3(obj, "min")?, req_vec3(obj, "max")?))
}

fn parse_string_vec(v: &Value, key: &str) -> Vec<String> {
    v.get(key)
        .and_then(Value::as_array)
        .map(|a| {
            a.iter()
                .filter_map(Value::as_str)
                .map(ToString::to_string)
                .collect()
        })
        .unwrap_or_default()
}

fn parse_versions(v: Option<&Value>) -> Result<Vec<Version>, String> {
    let mut versions = Vec::new();
    if let Some(arr) = v.and_then(Value::as_array) {
        for item in arr {
            let s = item
                .as_str()
                .ok_or_else(|| "version entry must be string".to_string())?;
            let ver = Version::parse(s).ok_or_else(|| format!("unknown version {s:?}"))?;
            versions.push(ver);
        }
    }
    Ok(versions)
}

fn parse_cap_mask(v: &Value, key: &str) -> Result<u32, String> {
    let mut mask = 0u32;
    if let Some(arr) = v.get(key).and_then(Value::as_array) {
        for item in arr {
            let s = item
                .as_str()
                .ok_or_else(|| format!("{key} entry must be string"))?;
            mask |= match s.to_ascii_lowercase().as_str() {
                "wing" => MARIO_WING_CAP,
                "metal" => MARIO_METAL_CAP,
                "vanish" => MARIO_VANISH_CAP,
                other => return Err(format!("unknown cap {other:?} in {key}")),
            };
        }
    }
    Ok(mask)
}

fn parse_star_pairs(v: &Value, key: &str) -> Result<Vec<(i16, u8)>, String> {
    let mut out = Vec::new();
    if let Some(arr) = v.get(key).and_then(Value::as_array) {
        for (i, item) in arr.iter().enumerate() {
            let pair = item
                .as_array()
                .ok_or_else(|| format!("{key}[{i}] must be [course, star_idx]"))?;
            if pair.len() != 2 {
                return Err(format!("{key}[{i}] must have length 2"));
            }
            let c = pair[0]
                .as_i64()
                .ok_or_else(|| format!("{key}[{i}][0] must be integer"))? as i16;
            let idx = pair[1]
                .as_u64()
                .ok_or_else(|| format!("{key}[{i}][1] must be non-negative integer"))?
                as u8;
            out.push((c, idx));
        }
    }
    Ok(out)
}

fn parse_trigger_region(v: &Value) -> Result<TriggerRegion, String> {
    let Some(tr) = v.get("trigger_region") else {
        return Ok(TriggerRegion::WholeZone);
    };
    if tr.is_null() {
        return Ok(TriggerRegion::WholeZone);
    }
    match req_str(tr, "type")? {
        "whole_zone" => Ok(TriggerRegion::WholeZone),
        "sphere" => Ok(TriggerRegion::Sphere {
            center: req_vec3(tr, "center")?,
            radius: req_f32(tr, "radius")?,
        }),
        "aabb" => Ok(TriggerRegion::Aabb {
            min: req_vec3(tr, "min")?,
            max: req_vec3(tr, "max")?,
        }),
        other => Err(format!("unknown trigger_region type {other:?}")),
    }
}

fn parse_blj_execution(id: &str, v: &Value, exec_mode_fallback: Option<&str>) -> Result<BljExecution, String> {
    let kind = match req_str(v, "kind")? {
        "blj_clip" => TrickKind::BljClip,
        "blj_flight" => TrickKind::BljFlight,
        other => return Err(format!("unknown blj kind {other:?}")),
    };
    let kind_name = match kind {
        TrickKind::BljClip => format!("Trick::BljClip::{id}"),
        TrickKind::BljFlight => format!("Trick::BljFlight::{id}"),
    };
    let legacy_kind = opt_str(v, "legacy_kind");

    let ln = v.get("launch").ok_or_else(|| "missing launch".to_string())?;
    let mode_str = ln
        .get("mode")
        .and_then(Value::as_str)
        .or(exec_mode_fallback)
        .ok_or_else(|| "missing string field \"mode\"".to_string())?;
    let mode = match mode_str {
        "continuous_stairs" => LaunchMode::ContinuousStairs,
        "riser" => LaunchMode::Riser,
        "elevator" => LaunchMode::Elevator,
        other => return Err(format!("unknown launch mode {other:?}")),
    };
    let (zone_min, zone_max) = req_aabb(ln, "zone_aabb")?;
    let launch = LaunchSpec {
        mode,
        zone_min,
        zone_max,
        target_yaw: req_i64(ln, "target_yaw")? as i32,
        yaw_tol: req_i64(ln, "yaw_tol")? as u16,
        z_max_fv: req_f32(ln, "z_max_fv")?,
        riser: opt_vec3(ln, "riser")?,
        platform_bhv: opt_str(ln, "platform_bhv"),
        approach_hint: opt_vec3(ln, "approach_hint")?,
        pause_buf_min: ln
            .get("pause_buf_min")
            .and_then(Value::as_f64)
            .map_or(180.0, |x| x as f32),
    };

    let gl = v.get("goal").ok_or_else(|| "missing goal".to_string())?;
    let goal = match req_str(gl, "type")? {
        "pass_plane" => {
            let axis = match req_str(gl, "axis")? {
                "x" | "X" => 0,
                "y" | "Y" => 1,
                "z" | "Z" => 2,
                other => return Err(format!("unknown axis {other:?}")),
            };
            let dir = req_f32(gl, "dir")?;
            let value = req_f32(gl, "value")?;
            let bounds = match gl.get("bounds") {
                None | Some(Value::Null) => None,
                Some(_) => Some(req_aabb(gl, "bounds")?),
            };
            GoalSpec::PassPlane {
                axis,
                dir,
                value,
                bounds,
                region_tag: opt_str(gl, "region_tag"),
                dest_level: gl.get("dest_level").and_then(Value::as_u64).map(|x| x as u16),
            }
        }
        "reach_region" => GoalSpec::ReachRegion {
            center: req_vec3(gl, "center")?,
            radius: req_f32(gl, "radius")?,
            min_y: gl.get("min_y").and_then(Value::as_f64).map(|x| x as f32),
            region_tag: opt_str(gl, "region_tag"),
            dest_level: gl.get("dest_level").and_then(Value::as_u64).map(|x| x as u16),
        },
        other => return Err(format!("unknown goal type {other:?}")),
    };

    let pm = v.get("params").ok_or_else(|| "missing params".to_string())?;
    let gb = pm
        .get("ga_budget")
        .ok_or_else(|| "missing params.ga_budget".to_string())?;
    let params = TrickParams {
        v_clip: req_f32(pm, "v_clip")?,
        stop_speed: req_f32(pm, "stop_speed")?,
        free_exit: pm
            .get("free_exit")
            .and_then(Value::as_bool)
            .unwrap_or(true),
        weight: req_f64(pm, "weight")?,
        success_value: req_f64(pm, "success_value")?,
        ga_budget: GaBudget {
            population: req_i64(gb, "population")? as usize,
            generations: req_i64(gb, "generations")? as usize,
            horizon: req_i64(gb, "horizon")? as usize,
        },
    };

    Ok(BljExecution {
        kind,
        kind_name,
        legacy_kind,
        launch,
        goal,
        params,
    })
}

fn parse_requirements_v2(v: &Value, default_not_past_goal: bool) -> Result<TrickRequirements, String> {
    let Some(rq) = v.get("requires") else {
        return Ok(TrickRequirements {
            not_past_goal: default_not_past_goal,
            ..Default::default()
        });
    };
    if rq.is_null() {
        return Ok(TrickRequirements {
            not_past_goal: default_not_past_goal,
            ..Default::default()
        });
    }
    let versions = parse_versions(rq.get("versions"))?;
    let acts = match rq.get("acts") {
        None | Some(Value::Null) => None,
        Some(Value::Array(arr)) => {
            let mut out = Vec::with_capacity(arr.len());
            for item in arr {
                out.push(
                    item.as_u64()
                        .ok_or_else(|| "acts entry must be integer".to_string())?
                        as u8,
                );
            }
            Some(out)
        }
        Some(_) => return Err("acts must be array or null".to_string()),
    };
    let mut require_objects = Vec::new();
    if let Some(arr) = rq.get("require_objects").and_then(Value::as_array) {
        for (i, item) in arr.iter().enumerate() {
            let bhv = req_str(item, "bhv")
                .map_err(|e| format!("require_objects[{i}]: {e}"))?
                .to_string();
            let min_count = item
                .get("min_count")
                .and_then(Value::as_u64)
                .map_or(1, |n| n as usize);
            require_objects.push(ObjectReq { bhv, min_count });
        }
    }
    Ok(TrickRequirements {
        versions,
        acts,
        min_stars: rq.get("min_stars").and_then(Value::as_i64).map(|x| x as i16),
        max_stars: rq.get("max_stars").and_then(Value::as_i64).map(|x| x as i16),
        min_keys: rq.get("min_keys").and_then(Value::as_u64).map(|x| x as u8),
        max_keys: rq.get("max_keys").and_then(Value::as_u64).map(|x| x as u8),
        require_key_1: rq.get("require_key_1").and_then(Value::as_bool),
        require_key_2: rq.get("require_key_2").and_then(Value::as_bool),
        require_ddd_sub: rq.get("require_ddd_sub").and_then(Value::as_bool),
        missing_any_stars: parse_star_pairs(rq, "missing_any_stars")?,
        require_all_stars: parse_star_pairs(rq, "require_all_stars")?,
        save_flags_all: rq
            .get("save_flags_all")
            .and_then(Value::as_u64)
            .unwrap_or(0) as u32,
        save_flags_none: rq
            .get("save_flags_none")
            .and_then(Value::as_u64)
            .unwrap_or(0) as u32,
        caps_all: parse_cap_mask(rq, "caps_all")?,
        caps_none: parse_cap_mask(rq, "caps_none")?,
        min_health: rq
            .get("min_health")
            .and_then(Value::as_i64)
            .map(|x| x as i16),
        holding: rq.get("holding").and_then(Value::as_bool),
        require_objects,
        not_past_goal: rq
            .get("not_past_goal")
            .and_then(Value::as_bool)
            .unwrap_or(default_not_past_goal),
    })
}

fn parse_trick_v2(v: &Value) -> Result<TrickSpec, String> {
    let id = req_str(v, "id")?.to_string();
    let name = opt_str(v, "name").unwrap_or_else(|| id.clone());
    let category = req_str(v, "category")?.to_string();
    let enabled_by_default = v
        .get("enabled_by_default")
        .and_then(Value::as_bool)
        .unwrap_or(true);
    let tags = parse_string_vec(v, "tags");

    let zone = v.get("zone").ok_or_else(|| "missing zone".to_string())?;
    let level = req_i64(zone, "level")? as u16;
    let area = match zone.get("area") {
        None | Some(Value::Null) => None,
        Some(a) => Some(
            a.as_i64()
                .ok_or_else(|| "zone.area must be integer or null".to_string())?
                as u8,
        ),
    };

    let trigger_region = parse_trigger_region(v)?;

    let exec_val = v
        .get("execution")
        .ok_or_else(|| "missing execution".to_string())?;
    let exec_type = req_str(exec_val, "type")?;
    let execution = match exec_type {
        "blj" => {
            let mode_fb = exec_val.get("mode").and_then(Value::as_str);
            TrickExecution::Blj(parse_blj_execution(&id, exec_val, mode_fb)?)
        }
        "native" => {
            let tech_flags = parse_string_vec(exec_val, "tech_flags");
            let directives = parse_string_vec(exec_val, "directives");
            let mut env_flags = HashMap::new();
            if let Some(obj) = exec_val.get("env_flags").and_then(Value::as_object) {
                for (k, val) in obj {
                    if let Some(s) = val.as_str() {
                        env_flags.insert(k.clone(), s.to_string());
                    }
                }
            }
            TrickExecution::Native {
                tech_flags,
                directives,
                env_flags,
            }
        }
        "facet_only" => TrickExecution::FacetOnly,
        other => return Err(format!("unknown execution type {other:?}")),
    };

    let is_blj = matches!(execution, TrickExecution::Blj(_));
    let requires = parse_requirements_v2(v, is_blj)?;

    let mut directive_weights = HashMap::new();
    if let Some(obj) = v.get("directive_weights").and_then(Value::as_object) {
        for (k, val) in obj {
            if let Some(w) = val.as_f64() {
                directive_weights.insert(k.clone(), w);
            }
        }
    }

    Ok(TrickSpec {
        id,
        name,
        category,
        enabled_by_default,
        tags,
        level,
        area,
        requires,
        trigger_region,
        execution,
        directive_weights,
    })
}

fn parse_trick_v1(v: &Value) -> Result<TrickSpec, String> {
    let id = req_str(v, "id")?.to_string();
    let category = req_str(v, "kind")?.to_string();
    let enabled_by_default = v
        .get("enabled_by_default")
        .and_then(Value::as_bool)
        .unwrap_or(true);
    let tags = parse_string_vec(v, "tags");
    let versions = parse_versions(v.get("versions"))?;

    let zone = v.get("zone").ok_or_else(|| "missing zone".to_string())?;
    let level = req_i64(zone, "level")? as u16;
    let area = Some(req_i64(zone, "area")? as u8);

    let pr = v.get("prereqs").ok_or_else(|| "missing prereqs".to_string())?;
    let require_key_2 = match pr.get("require_key_2").and_then(Value::as_bool) {
        Some(true) => Some(true),
        _ => None,
    };
    let requires = TrickRequirements {
        versions,
        min_stars: pr.get("min_stars").and_then(Value::as_i64).map(|x| x as i16),
        max_stars: pr.get("max_stars").and_then(Value::as_i64).map(|x| x as i16),
        require_key_2,
        not_past_goal: pr
            .get("not_past_goal")
            .and_then(Value::as_bool)
            .unwrap_or(true),
        ..Default::default()
    };

    let trigger_region = parse_trigger_region(v)?;
    let blj_exec = parse_blj_execution(&id, v, None)?;

    Ok(TrickSpec {
        name: id.clone(),
        id,
        category,
        enabled_by_default,
        tags,
        level,
        area,
        requires,
        trigger_region,
        execution: TrickExecution::Blj(blj_exec),
        directive_weights: HashMap::new(),
    })
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::extra::tech::blj::{ACT_CROUCH_SLIDE, ACT_LONG_JUMP, ACT_LONG_JUMP_LAND};
    use crate::extra::tech::testkit::{ACT_WALKING, obj, st, with};
    use obrrt_core::GamePad;
    use obrrt_core::buttons::{A_BUTTON, Z_TRIG};
    use obrrt_core::geo::Tri;
    use obrrt_core::layout::{SAVE_FLAG_HAVE_KEY_1, SAVE_FLAG_HAVE_KEY_2};

    fn flat_quad(x0: f32, x1: f32, z0: f32, z1: f32, y: f32) -> [Tri; 2] {
        let n = [0.0, 1.0, 0.0];
        [
            Tri { v: [[x0, y, z0], [x1, y, z0], [x1, y, z1]], n, kind: 0, room: 0 },
            Tri { v: [[x0, y, z0], [x1, y, z1], [x0, y, z1]], n, kind: 0, room: 0 },
        ]
    }

    #[test]
    fn sm64_tricks_json_parses_cleanly() {
        let pool = TrickPool::parse_json(EMBEDDED_TRICKS_JSON).expect("embedded json must parse");
        assert!(
            pool.tricks().len() >= 30,
            "expected >= 30 tricks in v2 pool, got {}",
            pool.tricks().len()
        );
        for expected in [
            "grounds_lakitu_skip",
            "grounds_moat_warp_blj",
            "lobby_lblj_8star",
            "lobby_jrb_3star_blj",
            "lobby_east_step_blj",
            "lobby_steps_ccm_blj",
            "lobby_centre_wf_blj",
            "lobby_wf_room_bob_blj",
            "lobby_left_pss_blj",
            "lobby_seam_pss_blj",
            "basement_door30_sblj",
            "basement_mips_door1_clip",
            "basement_mips_door2_clip",
            "upstairs_door50_blj",
            "upstairs_climb_3f",
            "upstairs_endless_stairs_blj",
            "bob_opener",
            "bob_gate_clip",
            "bob_island_hop",
            "bob_king_grab_release",
            "bob_elevator_blj",
            "bob_slope_blj",
            "bob_speed_chain",
            "wf_opener",
            "wf_whomp_fast",
            "wf_cless_top",
            "wf_cless_below",
            "wf_top_kick",
            "wf_owlless_cage",
            "wf_stairs_wild_blue_blj",
            "jrb_pillar_cannonless",
            "jrb_pillar_hyper",
            "jrb_cave_clip",
            "ccm_slide_skip",
            "ccm_east_blj",
            "ccm_plateau_blj",
            "pss_abc_butt_bounce",
            "pss_abc_braking_hs",
            "lll_volcano_waterfall_shortcut",
            "bitdw_ferris_blj",
            "bitfs_elevator_blj",
            "bowser2_tilt_blj",
            "bits_ferris1_blj",
            "bits_ferris2_blj",
        ] {
            assert!(
                pool.tricks().iter().any(|t| t.id == expected),
                "missing expected trick {expected}"
            );
        }
        // upstairs_door50_blj must not duplicate star16::Door50Blj by default.
        let d50 = pool
            .tricks()
            .iter()
            .find(|t| t.id == "upstairs_door50_blj")
            .unwrap();
        assert!(!d50.enabled_by_default);

        // Lobby at 0 stars near east red stairs generates lobby_jrb_3star_blj
        // (and does NOT emit native tricks as BLJ objectives).
        let lobby = st(6, 1, [500.0, 120.0, -229.0], ACT_WALKING);
        let mut out = Vec::new();
        generate_level(&lobby, &mut out);
        assert!(
            out.iter().any(|o| o.kind() == "Trick::BljClip::lobby_jrb_3star_blj"),
            "expected lobby_jrb_3star_blj to generate at lobby east stairs"
        );
        assert_eq!(out.len(), 1, "native lobby tricks must not duplicate in generate_level");
    }

    #[test]
    fn trick_requirements_checks_all_fields() {
        let mut req = TrickRequirements {
            versions: vec![Version::Us, Version::Jp],
            acts: Some(vec![2, 3]),
            min_stars: Some(4),
            max_stars: Some(15),
            min_keys: Some(1),
            max_keys: Some(2),
            require_key_1: Some(true),
            require_key_2: Some(false),
            require_ddd_sub: Some(false),
            missing_any_stars: vec![(7, 4), (7, 5)],
            require_all_stars: vec![(2, 5)],
            save_flags_all: 0x0010,
            save_flags_none: 0x0020,
            caps_all: MARIO_METAL_CAP,
            caps_none: MARIO_WING_CAP | MARIO_VANISH_CAP,
            min_health: Some(0x700),
            holding: Some(true),
            require_objects: vec![ObjectReq { bhv: "bhvMips".into(), min_count: 1 }],
            not_past_goal: false,
        };

        let make_valid = || {
            let mut s = with(
                st(22, 2, [0.0, 100.0, -2600.0], ACT_WALKING),
                vec![obj("bhvMips", 0, [0.0, 100.0, -2600.0], 0, 0)],
            );
            s.act = 2;
            s.stars = 10;
            s.keys = 1;
            s.save_flags = SAVE_FLAG_HAVE_KEY_1 | 0x0010;
            s.course_stars[1] |= 1 << 5; // WF star 6 collected
            s.course_stars[6] |= 1 << 4; // LLL star 5 collected, star 6 still missing
            s.mario_flags = MARIO_METAL_CAP;
            s.health = 0x700;
            s.holding = true;
            s
        };

        assert!(req.matches(&make_valid()));

        // Act mismatch
        let mut s = make_valid();
        s.act = 1;
        assert!(!req.matches(&s));

        // Caps all / caps none
        let mut s = make_valid();
        s.mario_flags = 0;
        assert!(!req.matches(&s));
        s.mario_flags = MARIO_METAL_CAP | MARIO_WING_CAP;
        assert!(!req.matches(&s));

        // missing_any_stars fails once BOTH stars (7, 4) and (7, 5) are collected
        let mut s = make_valid();
        s.course_stars[6] |= (1 << 4) | (1 << 5);
        assert!(!req.matches(&s));

        // require_all_stars fails if (2, 5) is missing
        let mut s = make_valid();
        s.course_stars[1] = 0;
        assert!(!req.matches(&s));

        // min_health fails below 0x700
        let mut s = make_valid();
        s.health = 0x600;
        assert!(!req.matches(&s));

        // save_flags_all & save_flags_none
        let mut s = make_valid();
        s.save_flags &= !0x0010;
        assert!(!req.matches(&s));
        let mut s = make_valid();
        s.save_flags |= 0x0020;
        assert!(!req.matches(&s));

        // require_key_2 = Some(false) fails when key 2 present
        let mut s = make_valid();
        s.save_flags |= SAVE_FLAG_HAVE_KEY_2;
        assert!(!req.matches(&s));

        // holding mismatch
        let mut s = make_valid();
        s.holding = false;
        assert!(!req.matches(&s));

        // require_objects fails when bhvMips absent
        let mut s = make_valid();
        s.objects = Some(Arc::new(Vec::new()));
        assert!(!req.matches(&s));

        // TriggerRegion::WholeZone always contains any point
        assert!(TriggerRegion::WholeZone.contains([12345.0, -9999.0, 54321.0]));

        // require_ddd_sub check
        req.require_ddd_sub = Some(true);
        let mut s = make_valid();
        assert!(!req.matches(&s));
        s.course_stars[8] |= 1;
        assert!(req.matches(&s));
    }

    #[test]
    fn schema_v1_backward_compat_parses() {
        let v1_json = r#"{
          "schema_version": 1,
          "tricks": [
            {
              "id": "legacy_jrb_blj",
              "kind": "blj_clip",
              "legacy_kind": null,
              "enabled_by_default": true,
              "tags": ["blj"],
              "versions": ["us", "jp"],
              "zone": { "level": 6, "area": 1 },
              "prereqs": { "min_stars": null, "max_stars": 2, "require_key_2": false, "not_past_goal": true },
              "trigger_region": { "type": "sphere", "center": [600.0, 120.0, -229.0], "radius": 1800.0 },
              "launch": {
                "mode": "continuous_stairs",
                "zone_aabb": { "min": [280.0, -20.0, -520.0], "max": [980.0, 260.0, 60.0] },
                "target_yaw": -16384, "yaw_tol": 4096, "z_max_fv": 24.0,
                "riser": null, "platform_bhv": null, "approach_hint": [500.0, 120.0, -229.0], "pause_buf_min": 180.0
              },
              "goal": {
                "type": "pass_plane", "axis": "x", "dir": 1, "value": 1075.0,
                "bounds": { "min": [1075.0, -200.0, -1700.0], "max": [5500.0, 1500.0, 1300.0] },
                "region_tag": "behind_jrb_door3", "dest_level": 12
              },
              "params": {
                "v_clip": 260.0, "stop_speed": 420.0, "free_exit": true, "weight": 18.0, "success_value": 10.0,
                "ga_budget": { "population": 24, "generations": 6, "horizon": 220 }
              }
            }
          ]
        }"#;
        let pool = TrickPool::parse_json(v1_json).expect("v1 json must still parse");
        assert_eq!(pool.tricks().len(), 1);
        assert_eq!(pool.tricks()[0].id, "legacy_jrb_blj");
        assert_eq!(pool.for_zone(6, 1).count(), 1);
        let behind = st(6, 1, [1200.0, 205.0, -229.0], ACT_WALKING);
        assert!(pool.region_reached("behind_jrb_door3", &behind));
    }

    #[test]
    fn predict_first_lj_landing_monotonic_and_detects_stairs() {
        // Build a staircase rising in +X (Mario faces -X, yaw = -16384, so +X is behind him).
        let mut floors = Vec::new();
        floors.extend(flat_quad(0.0, 400.0, -500.0, 500.0, 0.0));
        for step in 0..8 {
            let x0 = 400.0 + step as f32 * 40.0;
            let y = (step + 1) as f32 * 26.0;
            floors.extend(flat_quad(x0, x0 + 40.0, -500.0, 500.0, y));
        }

        // Flat ground launch vs launch right in front of rising stairs.
        let flat_pred = qstep::predict_first_lj_landing([100.0, 0.0, 0.0], -16384, 16.0, &floors);
        let stair_pred = qstep::predict_first_lj_landing([380.0, 0.0, 0.0], -16384, 16.0, &floors);
        assert!(
            stair_pred.air_frames < flat_pred.air_frames,
            "stairs should cut first LJ air frames: stair={} vs flat={}",
            stair_pred.air_frames,
            flat_pred.air_frames
        );
        assert!(stair_pred.rising_behind, "stair landing should detect rising floor behind Mario");

        // Along a real ballistic first long jump on flat ground, air_frames drops strictly by 1 per frame.
        let mut pos = [100.0f32, 0.0, 0.0];
        let mut vy = 30.0f32;
        let mut fv = 16.0f32;
        let yaw = -16384i32;
        let mut prev_frames = u8::MAX;
        for _ in 0..25 {
            let pred = qstep::predict_lj_from_state(pos, vy, yaw, fv, &floors, 0.0);
            assert!(
                pred.air_frames < prev_frames,
                "air_frames must drop strictly: {} vs prev {}",
                pred.air_frames,
                prev_frames
            );
            prev_frames = pred.air_frames;
            // Step one frame of SM64 long-jump ballistics.
            if fv < -16.0 {
                fv += 2.0;
            }
            fv -= 1.5;
            pos[0] -= fv; // sin(-pi/2) = -1
            pos[1] += vy;
            vy = (vy - 2.0).max(-75.0);
            if pos[1] <= 0.0 {
                break;
            }
        }
    }

    #[test]
    fn freeform_blj_setup_eta_has_no_flat_plateau() {
        let zone_min = [280.0, -20.0, -520.0];
        let zone_max = [980.0, 260.0, 60.0];
        let target_yaw = -16384;
        let chain_at_m16 = qstep_clip_eta(500.0, 0.0, target_yaw, target_yaw, -16.0, 260.0);

        let mk = |pos: [f32; 3], yaw: i16, fv: f32, vy: f32, act: u32| {
            let mut s = st(6, 1, pos, act);
            s.yaw = yaw;
            s.forward_vel = fv;
            s.vel = [0.0, vy, 0.0];
            s.floor_y = 0.0;
            s
        };

        // 1. Approaching zone_aabb
        let e_far = freeform_blj_setup_eta(&mk([0.0, 0.0, -229.0], 0, 0.0, 0.0, ACT_WALKING), zone_min, zone_max, target_yaw, &[], chain_at_m16);
        let e_mid = freeform_blj_setup_eta(&mk([150.0, 0.0, -229.0], 0, 0.0, 0.0, ACT_WALKING), zone_min, zone_max, target_yaw, &[], chain_at_m16);
        // 2. Inside zone, turning toward target_yaw
        let e_turn0 = freeform_blj_setup_eta(&mk([500.0, 0.0, -229.0], 0, 2.0, 0.0, ACT_WALKING), zone_min, zone_max, target_yaw, &[], chain_at_m16);
        let e_turn1 = freeform_blj_setup_eta(&mk([500.0, 0.0, -229.0], -8192, 2.0, 0.0, ACT_WALKING), zone_min, zone_max, target_yaw, &[], chain_at_m16);
        // 3. Lined up, accelerating 0 -> 6 -> 11
        let e_acc0 = freeform_blj_setup_eta(&mk([500.0, 0.0, -229.0], target_yaw as i16, 0.0, 0.0, ACT_WALKING), zone_min, zone_max, target_yaw, &[], chain_at_m16);
        let e_acc1 = freeform_blj_setup_eta(&mk([500.0, 0.0, -229.0], target_yaw as i16, 6.0, 0.0, ACT_WALKING), zone_min, zone_max, target_yaw, &[], chain_at_m16);
        let e_acc2 = freeform_blj_setup_eta(&mk([500.0, 0.0, -229.0], target_yaw as i16, 11.0, 0.0, ACT_WALKING), zone_min, zone_max, target_yaw, &[], chain_at_m16);
        // 4. Crouch slide
        let e_cs = freeform_blj_setup_eta(&mk([500.0, 0.0, -229.0], target_yaw as i16, 11.0, 0.0, ACT_CROUCH_SLIDE), zone_min, zone_max, target_yaw, &[], chain_at_m16);
        // 5. First long jump air frames (early -> apex -> descending)
        let e_lj0 = freeform_blj_setup_eta(&mk([500.0, 30.0, -229.0], target_yaw as i16, 14.5, 28.0, ACT_LONG_JUMP), zone_min, zone_max, target_yaw, &[], chain_at_m16);
        let e_lj_mid = freeform_blj_setup_eta(&mk([500.0, 240.0, -229.0], target_yaw as i16, -6.5, 0.0, ACT_LONG_JUMP), zone_min, zone_max, target_yaw, &[], chain_at_m16);
        let e_lj_late = freeform_blj_setup_eta(&mk([500.0, 58.0, -229.0], target_yaw as i16, -16.0, -26.0, ACT_LONG_JUMP), zone_min, zone_max, target_yaw, &[], chain_at_m16);
        // 6. Landed at -16
        let e_land = freeform_blj_setup_eta(&mk([500.0, 0.0, -229.0], target_yaw as i16, -16.0, 0.0, ACT_LONG_JUMP_LAND), zone_min, zone_max, target_yaw, &[], chain_at_m16);

        let seq = [e_far, e_mid, e_turn0, e_turn1, e_acc0, e_acc1, e_acc2, e_cs, e_lj0, e_lj_mid, e_lj_late, e_land];
        for w in seq.windows(2) {
            assert!(w[1] < w[0], "ETA plateau or regression in sequence: {seq:?}");
        }
        assert!((e_land - chain_at_m16).abs() < 1e-6);
    }

    #[test]
    fn region_reached_behind_jrb_door3_and_3f_room() {
        let lobby_front = st(6, 1, [900.0, 205.0, -229.0], ACT_WALKING);
        let lobby_behind = st(6, 1, [1200.0, 205.0, -229.0], ACT_WALKING);
        let wrong_z = st(6, 1, [1200.0, 205.0, 1800.0], ACT_WALKING);
        let wrong_area = st(6, 2, [1200.0, 205.0, -229.0], ACT_WALKING);

        assert!(!region_reached("behind_jrb_door3", &lobby_front));
        assert!(region_reached("behind_jrb_door3", &lobby_behind));
        assert!(!region_reached("behind_jrb_door3", &wrong_z));
        assert!(!region_reached("behind_jrb_door3", &wrong_area));

        let in_3f = st(6, 2, [-200.0, 2253.0, 5200.0], ACT_WALKING);
        let before_50 = st(6, 2, [-200.0, 1500.0, 3000.0], ACT_WALKING);
        assert!(region_reached("in_3f_room", &in_3f));
        assert!(!region_reached("in_3f_room", &before_50));
    }

    #[test]
    fn freeform_overlay_keeps_mid_chain_and_triggers_z_on_the_fly() {
        let cfg = FreeformBljCfg {
            zone_min: [280.0, -20.0, -520.0],
            zone_max: [980.0, 260.0, 60.0],
            target_yaw: -16384,
            yaw_tol: 0x1000,
            z_max_fv: 24.0,
            riser: None,
            stop_speed: 420.0,
            free_exit: true,
            pause_buf_min: 180.0,
            elevator_only: false,
        };
        let ov = freeform_blj_overlay(cfg);

        // 1. Mid-chain archive cell on ACT_LONG_JUMP_LAND with fv = -60 must press Z+A immediately!
        let mut s_mid = st(6, 1, [600.0, 140.0, -229.0], ACT_LONG_JUMP_LAND);
        s_mid.forward_vel = -60.0;
        s_mid.yaw = -16384;
        let (pad, key) = ov.pad_keyed(&[s_mid], &[], GamePad::new(0, 0, 0));
        assert_eq!(pad.button & (Z_TRIG | A_BUTTON), Z_TRIG | A_BUTTON);
        assert!(key);

        // 2. Walking inside zone_aabb at fv = 14 facing target_yaw must fire Z immediately without ACT_IDLE stop!
        let mut s_walk = st(6, 1, [500.0, 120.0, -229.0], ACT_WALKING);
        s_walk.forward_vel = 14.0;
        s_walk.yaw = -16384;
        let (pad_z, key_z) = ov.pad_keyed(&[s_walk], &[], GamePad::new(0, 0, 0));
        assert_eq!(pad_z.button & Z_TRIG, Z_TRIG);
        assert!(key_z);
    }
}
