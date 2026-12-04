//! Universal Locational Trick & Facet Pool loader and atlas auto-attachment
//! (`tricks/sm64_tricks.json`, `schema_version: 2`).
//!
//! Resolves locational tricks by `(level, area)` against `Stage` nodes during
//! [`Tree::load`](crate::objective::Tree::load), deduplicating attached child
//! facets (`Lens`, `Side`, `BossHit`, `MipsCatch`, `WhompKingPound`, etc.) by
//! `name` and attaching dynamic [`ResolvedStageTrick`] weight/rule entries to
//! each matching `Stage`.

use std::collections::{BTreeMap, HashMap, HashSet};
use std::sync::OnceLock;

use obrrt_core::St;
use serde::{Deserialize, Serialize};
use serde_json::Value;

use crate::objective::{RunConfig, Spec};
use crate::objectives::progress::DirectiveRule;

pub const EMBEDDED_TRICKS_JSON: &str = include_str!("../../tricks/sm64_tricks.json");

/// `MARIO_VANISH_CAP` (include/sm64.h).
pub const MARIO_VANISH_CAP: u32 = 0x02;
/// `MARIO_METAL_CAP` (include/sm64.h).
pub const MARIO_METAL_CAP: u32 = 0x04;
/// `MARIO_WING_CAP` (include/sm64.h).
pub const MARIO_WING_CAP: u32 = 0x08;

/// Opt-in filter on [`RunConfig::tricks`]. `auto_attach` defaults to `false` so
/// existing atlases remain 100% unchanged unless they opt in.
#[derive(Serialize, Deserialize, Clone, Debug, Default, PartialEq, Eq)]
pub struct TrickFilter {
    #[serde(default)]
    pub auto_attach: bool,
    #[serde(default)]
    pub include_tags: Vec<String>,
    #[serde(default)]
    pub exclude_tags: Vec<String>,
    #[serde(default)]
    pub include_ids: Vec<String>,
    #[serde(default)]
    pub exclude_ids: Vec<String>,
}

#[derive(Serialize, Deserialize, Clone, Debug, PartialEq, Eq)]
pub struct TrickZone {
    pub level: u16,
    #[serde(default)]
    pub area: Option<u8>,
}

impl TrickZone {
    pub fn matches_stage(&self, level: u16, area: Option<u8>) -> bool {
        self.level == level
            && match (self.area, area) {
                (Some(ta), Some(sa)) => ta == sa,
                _ => true,
            }
    }
}

fn default_one() -> usize {
    1
}

#[derive(Serialize, Deserialize, Clone, Debug, PartialEq, Eq)]
pub struct ObjectReq {
    pub bhv: String,
    #[serde(default = "default_one")]
    pub min_count: usize,
}

#[derive(Serialize, Deserialize, Clone, Debug, Default, PartialEq, Eq)]
pub struct TrickRequirements {
    #[serde(default)]
    pub versions: Vec<String>,
    #[serde(default)]
    pub acts: Option<Vec<u8>>,
    #[serde(default)]
    pub min_stars: Option<i16>,
    #[serde(default)]
    pub max_stars: Option<i16>,
    #[serde(default)]
    pub min_keys: Option<u8>,
    #[serde(default)]
    pub max_keys: Option<u8>,
    #[serde(default)]
    pub require_key_1: Option<bool>,
    #[serde(default)]
    pub require_key_2: Option<bool>,
    #[serde(default)]
    pub require_ddd_sub: Option<bool>,
    #[serde(default)]
    pub missing_any_stars: Vec<[i16; 2]>,
    #[serde(default)]
    pub require_all_stars: Vec<[i16; 2]>,
    #[serde(default)]
    pub save_flags_all: u32,
    #[serde(default)]
    pub save_flags_none: u32,
    #[serde(default)]
    pub caps_all: Vec<String>,
    #[serde(default)]
    pub caps_none: Vec<String>,
    #[serde(default)]
    pub min_health: Option<i16>,
    #[serde(default)]
    pub holding: Option<bool>,
    #[serde(default)]
    pub require_objects: Vec<ObjectReq>,
    #[serde(default)]
    pub not_past_goal: bool,
}

fn caps_bitmask(caps: &[String]) -> u32 {
    let mut m = 0u32;
    for c in caps {
        match c.to_ascii_lowercase().as_str() {
            "wing" => m |= MARIO_WING_CAP,
            "metal" => m |= MARIO_METAL_CAP,
            "vanish" => m |= MARIO_VANISH_CAP,
            _ => {}
        }
    }
    m
}

impl TrickRequirements {
    /// Static compatibility check at `Tree::load` time so facets are only
    /// attached to stages whose static bounds overlap this trick's requirements.
    #[allow(clippy::too_many_arguments)]
    pub fn compatible_with_stage(
        &self,
        _level: u16,
        _area: Option<u8>,
        min_stars: Option<i16>,
        max_stars: Option<i16>,
        min_keys: Option<u8>,
        max_keys: Option<u8>,
        version: Option<&str>,
    ) -> bool {
        if !self.versions.is_empty() {
            let v = version.unwrap_or("us");
            if !self.versions.iter().any(|allowed| allowed.eq_ignore_ascii_case(v)) {
                return false;
            }
        }
        if let (Some(req_min), Some(st_max)) = (self.min_stars, max_stars) {
            if req_min > st_max {
                return false;
            }
        }
        if let (Some(req_max), Some(st_min)) = (self.max_stars, min_stars) {
            if req_max < st_min {
                return false;
            }
        }
        if let (Some(req_min), Some(st_max)) = (self.min_keys, max_keys) {
            if req_min > st_max {
                return false;
            }
        }
        if let (Some(req_max), Some(st_min)) = (self.max_keys, min_keys) {
            if req_max < st_min {
                return false;
            }
        }
        if (self.require_key_1 == Some(true) || self.require_key_2 == Some(true))
            && max_keys == Some(0)
        {
            return false;
        }
        if self.require_key_1 == Some(true)
            && self.require_key_2 == Some(true)
            && max_keys.is_some_and(|k| k < 2)
        {
            return false;
        }
        if self.require_key_1 == Some(false)
            && self.require_key_2 == Some(false)
            && min_keys.is_some_and(|k| k >= 1)
        {
            return false;
        }
        true
    }

    /// Dynamic per-state check for directive weights and rules inside a `Stage`.
    pub fn matches_state(&self, st: &St) -> bool {
        if !self.versions.is_empty() {
            let parsed: Vec<obrrt_core::Version> = self
                .versions
                .iter()
                .filter_map(|v| obrrt_core::Version::parse(v))
                .collect();
            if !parsed.is_empty() && !obrrt_core::version::applies(&parsed) {
                return false;
            }
        }
        if let Some(ref acts) = self.acts {
            if !acts.contains(&st.act) {
                return false;
            }
        }
        if let Some(min_s) = self.min_stars {
            if st.stars < min_s {
                return false;
            }
        }
        if let Some(max_s) = self.max_stars {
            if st.stars > max_s {
                return false;
            }
        }
        if let Some(min_k) = self.min_keys {
            if st.keys < min_k {
                return false;
            }
        }
        if let Some(max_k) = self.max_keys {
            if st.keys > max_k {
                return false;
            }
        }
        if let Some(req) = self.require_key_1 {
            if st.has_key_1() != req {
                return false;
            }
        }
        if let Some(req) = self.require_key_2 {
            if st.has_key_2() != req {
                return false;
            }
        }
        if let Some(req) = self.require_ddd_sub {
            let has_ddd_sub = (st.course_stars[8] & 1) != 0;
            if has_ddd_sub != req {
                return false;
            }
        }
        if !self.missing_any_stars.is_empty()
            && !self
                .missing_any_stars
                .iter()
                .any(|&[c, idx]| !st.has_star(c, idx as u8))
        {
            return false;
        }
        if !self
            .require_all_stars
            .iter()
            .all(|&[c, idx]| st.has_star(c, idx as u8))
        {
            return false;
        }
        if (st.save_flags & self.save_flags_all) != self.save_flags_all {
            return false;
        }
        if (st.save_flags & self.save_flags_none) != 0 {
            return false;
        }
        let all_caps = caps_bitmask(&self.caps_all);
        if (st.mario_flags & all_caps) != all_caps {
            return false;
        }
        let none_caps = caps_bitmask(&self.caps_none);
        if (st.mario_flags & none_caps) != 0 {
            return false;
        }
        if let Some(min_h) = self.min_health {
            if st.health < min_h {
                return false;
            }
        }
        if let Some(req_hold) = self.holding {
            if st.holding != req_hold {
                return false;
            }
        }
        if !self.require_objects.is_empty() {
            let objs = st.objects();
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

#[derive(Serialize, Deserialize, Clone, Debug, Default, PartialEq)]
#[serde(tag = "type", rename_all = "snake_case")]
pub enum TriggerRegion {
    #[default]
    WholeZone,
    Sphere {
        center: [f32; 3],
        radius: f32,
    },
    Aabb {
        min: [f32; 3],
        max: [f32; 3],
    },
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
            TriggerRegion::Aabb { min, max } => {
                pos[0] >= min[0]
                    && pos[0] <= max[0]
                    && pos[1] >= min[1]
                    && pos[1] <= max[1]
                    && pos[2] >= min[2]
                    && pos[2] <= max[2]
            }
        }
    }
}

#[derive(Serialize, Deserialize, Clone, Debug, Default)]
pub struct ExecutionMeta {
    #[serde(rename = "type", default)]
    pub exec_type: String,
    #[serde(default)]
    pub tech_flags: Vec<String>,
    #[serde(default)]
    pub directives: Vec<String>,
    #[serde(default)]
    pub env_flags: BTreeMap<String, String>,
}

fn default_true() -> bool {
    true
}

#[derive(Serialize, Deserialize, Clone)]
pub struct TrickEntry {
    pub id: String,
    #[serde(default)]
    pub name: String,
    #[serde(default)]
    pub category: String,
    #[serde(default = "default_true")]
    pub enabled_by_default: bool,
    #[serde(default)]
    pub tags: Vec<String>,
    pub zone: TrickZone,
    #[serde(default)]
    pub requires: TrickRequirements,
    #[serde(default)]
    pub trigger_region: TriggerRegion,
    #[serde(default)]
    pub execution: ExecutionMeta,
    #[serde(default)]
    pub directive_weights: BTreeMap<String, f64>,
    #[serde(default)]
    pub directive_rules: Vec<DirectiveRule>,
    #[serde(default)]
    pub facets: Vec<Spec>,
}

/// Lightweight runtime entry attached to a `Stage` for dynamic directive
/// weighting and rule evaluation.
#[derive(Serialize, Deserialize, Clone, Debug)]
pub struct ResolvedStageTrick {
    pub id: String,
    #[serde(default)]
    pub requires: TrickRequirements,
    #[serde(default)]
    pub trigger_region: TriggerRegion,
    #[serde(default)]
    pub directive_weights: BTreeMap<String, f64>,
    #[serde(default)]
    pub directive_rules: Vec<DirectiveRule>,
    #[serde(default)]
    pub tech_flags: Vec<String>,
    #[serde(default)]
    pub env_flags: BTreeMap<String, String>,
}

impl TrickEntry {
    pub fn to_resolved(&self) -> ResolvedStageTrick {
        ResolvedStageTrick {
            id: self.id.clone(),
            requires: self.requires.clone(),
            trigger_region: self.trigger_region.clone(),
            directive_weights: self.directive_weights.clone(),
            directive_rules: self.directive_rules.clone(),
            tech_flags: self.execution.tech_flags.clone(),
            env_flags: self.execution.env_flags.clone(),
        }
    }
}

#[derive(Deserialize)]
struct TrickPoolFile {
    schema_version: u64,
    tricks: Vec<TrickEntry>,
}

/// Parsed universal locational trick & facet pool.
#[derive(Clone)]
pub struct TrickPool {
    tricks: Vec<TrickEntry>,
    by_id: HashMap<String, usize>,
    by_level: HashMap<u16, Vec<usize>>,
}

impl TrickPool {
    /// Embedded builtin pool parsed once from `tricks/sm64_tricks.json`.
    pub fn builtin() -> &'static TrickPool {
        static BUILTIN: OnceLock<TrickPool> = OnceLock::new();
        BUILTIN.get_or_init(|| {
            TrickPool::parse_json(EMBEDDED_TRICKS_JSON)
                .unwrap_or_else(|e| panic!("failed to parse embedded sm64_tricks.json: {e}"))
        })
    }

    /// Loads from `path` (or builtin when `None` or `"builtin"`).
    pub fn load(path: Option<&str>) -> Result<TrickPool, String> {
        match path.map(str::trim) {
            None | Some("") | Some("builtin") => Ok(TrickPool::builtin().clone()),
            Some(p) => {
                let text = std::fs::read_to_string(p)
                    .map_err(|e| format!("failed to read trick_pool {p:?}: {e}"))?;
                TrickPool::parse_json(&text)
            }
        }
    }

    pub fn parse_json(text: &str) -> Result<TrickPool, String> {
        let file: TrickPoolFile =
            serde_json::from_str(text).map_err(|e| format!("invalid trick pool JSON: {e}"))?;
        if file.schema_version != 2 {
            return Err(format!(
                "unsupported trick pool schema_version {} (expected 2)",
                file.schema_version
            ));
        }
        let mut by_id = HashMap::with_capacity(file.tricks.len());
        let mut by_level: HashMap<u16, Vec<usize>> = HashMap::new();
        for (i, t) in file.tricks.iter().enumerate() {
            if by_id.insert(t.id.clone(), i).is_some() {
                return Err(format!("duplicate trick id {:?}", t.id));
            }
            by_level.entry(t.zone.level).or_default().push(i);
        }
        Ok(TrickPool {
            tricks: file.tricks,
            by_id,
            by_level,
        })
    }

    pub fn tricks(&self) -> &[TrickEntry] {
        &self.tricks
    }

    pub fn get(&self, id: &str) -> Option<&TrickEntry> {
        self.by_id.get(id).map(|&i| &self.tricks[i])
    }

    pub fn for_zone(&self, level: u16, area: Option<u8>) -> impl Iterator<Item = &TrickEntry> {
        self.by_level
            .get(&level)
            .into_iter()
            .flat_map(|idxs| idxs.iter().map(|&i| &self.tricks[i]))
            .filter(move |t| t.zone.matches_stage(level, area))
    }
}

#[derive(Clone, Debug, Default, PartialEq, Eq)]
pub struct AttachedPoolSummary {
    pub stages_modified: usize,
    pub tricks_attached: usize,
    pub facets_added: usize,
    pub facets_deduped: usize,
    pub attached_ids: Vec<String>,
}

fn any_stage_opts_in(spec: &Spec) -> bool {
    if spec.kind == "Stage" {
        if let Some(obj) = spec.params.as_object() {
            if obj.get("tricks").is_some_and(|v| v.as_array().is_some_and(|a| !a.is_empty()))
                || obj.get("auto_tricks").and_then(Value::as_bool) == Some(true)
            {
                return true;
            }
        }
    }
    spec.children.iter().any(any_stage_opts_in)
}

fn filter_allows_auto(trick: &TrickEntry, filter: Option<&TrickFilter>) -> bool {
    let Some(f) = filter else {
        return trick.enabled_by_default;
    };
    if f.exclude_ids.iter().any(|id| id == &trick.id) {
        return false;
    }
    if f.exclude_tags
        .iter()
        .any(|tag| trick.tags.iter().any(|t| t == tag))
    {
        return false;
    }
    let has_includes = !f.include_ids.is_empty() || !f.include_tags.is_empty();
    if has_includes {
        let id_match = f.include_ids.iter().any(|id| id == &trick.id);
        let tag_match = f
            .include_tags
            .iter()
            .any(|tag| trick.tags.iter().any(|t| t == tag));
        id_match || tag_match
    } else {
        trick.enabled_by_default
    }
}

#[derive(Deserialize, Default)]
struct StageMeta {
    level: u16,
    #[serde(default)]
    area: Option<u8>,
    #[serde(default)]
    act: Option<u8>,
    #[serde(default)]
    min_stars: Option<i16>,
    #[serde(default)]
    max_stars: Option<i16>,
    #[serde(default)]
    min_keys: Option<u8>,
    #[serde(default)]
    max_keys: Option<u8>,
    #[serde(default)]
    require_ddd_sub: Option<bool>,
    #[serde(default)]
    tricks: Option<Vec<String>>,
    #[serde(default)]
    exclude_tricks: Vec<String>,
    #[serde(default)]
    auto_tricks: Option<bool>,
}

fn stage_static_compatible(trick: &TrickEntry, st: &StageMeta, version: Option<&str>) -> bool {
    if !trick.zone.matches_stage(st.level, st.area) {
        return false;
    }
    if !trick.requires.compatible_with_stage(
        st.level,
        st.area,
        st.min_stars,
        st.max_stars,
        st.min_keys,
        st.max_keys,
        version,
    ) {
        return false;
    }
    if let (Some(stage_act), Some(req_acts)) = (st.act, &trick.requires.acts) {
        if !req_acts.contains(&stage_act) {
            return false;
        }
    }
    if let (Some(stage_ddd), Some(req_ddd)) = (st.require_ddd_sub, trick.requires.require_ddd_sub) {
        if stage_ddd != req_ddd {
            return false;
        }
    }
    true
}

fn attach_stage_recursive(
    pool: &TrickPool,
    config: &RunConfig,
    spec: &mut Spec,
    version: Option<&str>,
    summary: &mut AttachedPoolSummary,
) -> Result<(), String> {
    if spec.kind == "Stage" {
        let meta: StageMeta = serde_json::from_value(spec.params.clone())
            .map_err(|e| format!("failed to inspect Stage params: {e}"))?;
        let auto = meta
            .auto_tricks
            .unwrap_or_else(|| config.tricks.as_ref().is_some_and(|f| f.auto_attach));

        let mut selected: Vec<&TrickEntry> = Vec::new();
        let mut seen_ids: HashSet<String> = HashSet::new();

        if auto {
            for trick in pool.for_zone(meta.level, meta.area) {
                if meta.exclude_tricks.iter().any(|x| x == &trick.id) {
                    continue;
                }
                if !filter_allows_auto(trick, config.tricks.as_ref()) {
                    continue;
                }
                if !stage_static_compatible(trick, &meta, version) {
                    continue;
                }
                if seen_ids.insert(trick.id.clone()) {
                    selected.push(trick);
                }
            }
        }

        if let Some(ref explicit_ids) = meta.tricks {
            for id in explicit_ids {
                if meta.exclude_tricks.iter().any(|x| x == id) {
                    continue;
                }
                let trick = pool
                    .get(id)
                    .ok_or_else(|| format!("unknown trick id {id:?} on Stage {:?}", spec.name))?;
                if seen_ids.insert(trick.id.clone()) {
                    selected.push(trick);
                }
            }
        }

        if !selected.is_empty() {
            let mut existing_names: HashSet<String> = spec
                .children
                .iter()
                .filter_map(|c| c.name.clone())
                .collect();
            let mut resolved: Vec<ResolvedStageTrick> = Vec::with_capacity(selected.len());

            for trick in selected {
                for facet in &trick.facets {
                    if let Some(ref fname) = facet.name {
                        if !existing_names.insert(fname.clone()) {
                            summary.facets_deduped += 1;
                            continue;
                        }
                    }
                    spec.children.push(facet.clone());
                    summary.facets_added += 1;
                }
                summary.tricks_attached += 1;
                summary.attached_ids.push(trick.id.clone());
                resolved.push(trick.to_resolved());
            }

            if !spec.params.is_object() {
                spec.params = Value::Object(Default::default());
            }
            spec.params["_resolved_tricks"] = serde_json::to_value(&resolved)
                .map_err(|e| format!("failed to serialize _resolved_tricks: {e}"))?;
            summary.stages_modified += 1;
        }
    }

    for child in &mut spec.children {
        attach_stage_recursive(pool, config, child, version, summary)?;
    }
    Ok(())
}

/// Walks `Stage` nodes in `atlas`, attaching matching pool tricks' facets
/// (deduplicated by child `name`) and recording their dynamic
/// `directive_weights` / `directive_rules` in `Stage.params._resolved_tricks`.
///
/// No-op when `config.tricks` has `auto_attach == false` (or is `None`),
/// `config.trick_pool` is `None`, and no `Stage` opts in via `params.tricks` or
/// `params.auto_tricks`.
pub fn attach_tricks_to_atlas(
    config: &RunConfig,
    atlas: &mut Spec,
    version: Option<&str>,
) -> Result<AttachedPoolSummary, String> {
    let any_global_auto = config.tricks.as_ref().is_some_and(|f| f.auto_attach);
    let any_stage = any_stage_opts_in(atlas);
    if !any_global_auto && !any_stage {
        return Ok(AttachedPoolSummary::default());
    }
    let pool = TrickPool::load(config.trick_pool.as_deref())?;
    let mut summary = AttachedPoolSummary::default();
    attach_stage_recursive(&pool, config, atlas, version, &mut summary)?;
    Ok(summary)
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::objective::Tree;
    use crate::testutil::{obj, st, with_objects};

    #[test]
    fn embedded_pool_loads_and_all_facets_build_cleanly() {
        let pool = TrickPool::builtin();
        assert!(
            pool.tricks().len() >= 30,
            "expected >= 30 tricks in embedded v2 pool, got {}",
            pool.tricks().len()
        );
        let mut total_facets = 0usize;
        for trick in pool.tricks() {
            for facet in &trick.facets {
                crate::objectives::build(&facet.kind, &facet.params).unwrap_or_else(|e| {
                    panic!(
                        "trick {:?} facet {:?} (kind {:?}) failed to build: {e}",
                        trick.id, facet.name, facet.kind
                    )
                });
                total_facets += 1;
            }
        }
        assert!(total_facets >= 35, "expected rich facet library, got {total_facets}");
    }

    #[test]
    fn static_filtering_by_zone_stars_tags_ids_and_facet_dedup() {
        let json = r#"{
            "name": "PoolFilterTest",
            "version": "us",
            "config": {
                "tricks": {
                    "auto_attach": true,
                    "include_tags": ["star16", "crackhex"],
                    "exclude_tags": ["moatwarp"],
                    "exclude_ids": ["lobby_lblj_8star"]
                }
            },
            "atlas": {
                "kind": "Root",
                "params": { "grid_log2": 10 },
                "children": [
                    {
                        "kind": "Stage",
                        "name": "Lobby_LowStar",
                        "params": { "level": 6, "area": 1, "max_stars": 1, "grid_log2": 8 },
                        "children": [
                            { "kind": "Side", "name": "JrbDoor3", "params": { "point": [1075, 205, -229], "normal": [-1, 0, 0], "radius": 1600 } }
                        ]
                    },
                    {
                        "kind": "Stage",
                        "name": "Lobby_HighStar",
                        "params": { "level": 6, "area": 1, "min_stars": 10, "max_stars": 15, "grid_log2": 8 },
                        "children": []
                    },
                    {
                        "kind": "Stage",
                        "name": "Grounds_0Star",
                        "params": { "level": 16, "area": 1, "max_keys": 0, "max_stars": 0, "grid_log2": 8 },
                        "children": []
                    },
                    {
                        "kind": "Stage",
                        "name": "PSS_Explicit",
                        "params": { "level": 27, "area": 1, "grid_log2": 8, "auto_tricks": false, "tricks": ["pss_abc_butt_bounce"] },
                        "children": []
                    }
                ]
            }
        }"#;

        let raw: Value = serde_json::from_str(json).unwrap();
        let config: RunConfig = serde_json::from_value(raw["config"].clone()).unwrap();
        let mut atlas: Spec = serde_json::from_value(raw["atlas"].clone()).unwrap();
        let summary = attach_tricks_to_atlas(&config, &mut atlas, Some("us")).unwrap();

        // Lobby_LowStar (max_stars=1): gets lobby_jrb_3star_blj (NOT lobby_lblj_8star which is excluded!).
        // Its existing child named "JrbDoor3" is deduplicated rather than duplicated.
        let lobby_low = &atlas.children[0];
        let jrb_door_count = lobby_low
            .children
            .iter()
            .filter(|c| c.name.as_deref() == Some("JrbDoor3"))
            .count();
        assert_eq!(jrb_door_count, 1, "JrbDoor3 must be deduplicated by name");
        assert!(
            lobby_low
                .children
                .iter()
                .any(|c| c.name.as_deref() == Some("JrbStairsBLJ")),
            "JrbStairsBLJ lens should be attached to Lobby_LowStar"
        );
        assert!(
            !lobby_low
                .children
                .iter()
                .any(|c| c.name.as_deref() == Some("LobbyBLJ")),
            "excluded lobby_lblj_8star must not attach"
        );
        assert_eq!(summary.facets_deduped, 1);

        // Lobby_HighStar (min_stars=10): lobby_jrb_3star_blj has max_stars=2, so it must NOT attach!
        let lobby_high = &atlas.children[1];
        assert!(
            lobby_high.children.is_empty(),
            "Lobby_HighStar should not receive low-star BLJ facets"
        );

        // Grounds_0Star: gets grounds_lakitu_skip (CastleDoor Side), NOT grounds_moat_warp_blj (excluded tag "moatwarp").
        let grounds = &atlas.children[2];
        assert!(grounds.children.iter().any(|c| c.name.as_deref() == Some("CastleDoor")));
        assert!(!grounds.children.iter().any(|c| c.name.as_deref() == Some("MoatBankBLJ")));

        // PSS_Explicit: auto_tricks=false but explicit tricks=["pss_abc_butt_bounce"] attaches its lenses.
        let pss = &atlas.children[3];
        assert!(pss.children.iter().any(|c| c.name.as_deref() == Some("PSS_BottomBounceLens")));
        assert!(pss.children.iter().any(|c| c.name.as_deref() == Some("PSS_BoxRoomLens")));

        // Also test include_ids restriction in isolation.
        let mut cfg_ids = RunConfig::default();
        cfg_ids.tricks = Some(TrickFilter {
            auto_attach: true,
            include_ids: vec!["lll_volcano_waterfall_shortcut".into()],
            ..Default::default()
        });
        let mut lll_atlas: Spec = serde_json::from_str(r#"{
            "kind": "Root",
            "params": { "grid_log2": 10 },
            "children": [
                { "kind": "Stage", "name": "LLL_Volcano", "params": { "level": 22, "area": 2, "grid_log2": 8 }, "children": [] },
                { "kind": "Stage", "name": "WF", "params": { "level": 24, "area": 1, "grid_log2": 8 }, "children": [] }
            ]
        }"#).unwrap();
        let s2 = attach_tricks_to_atlas(&cfg_ids, &mut lll_atlas, Some("us")).unwrap();
        assert_eq!(s2.attached_ids, vec!["lll_volcano_waterfall_shortcut"]);
        assert_eq!(lll_atlas.children[0].children.len(), 1);
        assert!(lll_atlas.children[1].children.is_empty());
    }

    #[test]
    fn dynamic_stage_directive_weight_respects_requirements_region_and_precedence() {
        let json = r#"{
            "name": "DynamicWeightTest",
            "version": "us",
            "config": {
                "directive_weights": {
                    "Lll::VolcanoShortcut": 2.0,
                    "Star::*": 5.0
                },
                "tricks": {
                    "auto_attach": true
                }
            },
            "atlas": {
                "kind": "Root",
                "params": { "grid_log2": 10 },
                "children": [
                    {
                        "kind": "Stage",
                        "name": "LLL_Volcano",
                        "params": {
                            "level": 22, "area": 2, "grid_log2": 8,
                            "directive_weights": { "Star::Collect": 99.0 }
                        }
                    },
                    {
                        "kind": "Stage",
                        "name": "WF_ActTest",
                        "params": { "level": 24, "area": 1, "grid_log2": 8 }
                    },
                    {
                        "kind": "Stage",
                        "name": "BoB_CapTest",
                        "params": { "level": 9, "area": 1, "grid_log2": 8 }
                    }
                ]
            }
        }"#;

        let tree = Tree::load(json).unwrap();

        // 1. LLL Volcano shortcut: requires min_health=1792 (0x700), missing_any_stars=[[7,4],[7,5]],
        //    and AABB min=[-2000,-200,-3200] max=[1500,2400,0].
        let mut s_lll = st([85.0, 335.0, -2833.0], 0.0, 22, 2, 1);
        s_lll.health = 0x700;
        assert_eq!(
            tree.directive_weight(&s_lll, "Lll::VolcanoShortcut"),
            Some(24.0),
            "healthy Mario in volcano apron with missing stars gets trick weight 24.0"
        );
        // Explicit Stage directive_weights take precedence over attached tricks & Root.
        assert_eq!(tree.directive_weight(&s_lll, "Star::Collect"), Some(99.0));
        // Unmatched directive falls back to Root config wildcard.
        assert_eq!(tree.directive_weight(&s_lll, "Star::Spawn"), Some(5.0));

        // Low health (< 0x700) falls back to Root config weight 2.0.
        let mut s_low_hp = s_lll.clone();
        s_low_hp.health = 0x500;
        assert_eq!(tree.directive_weight(&s_low_hp, "Lll::VolcanoShortcut"), Some(2.0));

        // Outside trigger_region (y = 2500 > 2400) falls back to Root config weight 2.0.
        let mut s_high_y = s_lll.clone();
        s_high_y.pos[1] = 2500.0;
        assert_eq!(tree.directive_weight(&s_high_y, "Lll::VolcanoShortcut"), Some(2.0));

        // Both volcano stars collected ((7,4) and (7,5) => course_stars[6] bits 4 & 5) falls back to Root.
        let mut s_done = s_lll.clone();
        s_done.course_stars[6] |= (1 << 4) | (1 << 5);
        assert_eq!(tree.directive_weight(&s_done, "Lll::VolcanoShortcut"), Some(2.0));

        // 2. Acts check: wf_top_kick requires acts [2,3,4,5,6] and missing (2,1).
        let mut s_wf = st([0.0, 4200.0, 0.0], 0.0, 24, 1, 0);
        s_wf.act = 1;
        assert_eq!(tree.directive_weight(&s_wf, "Wf::TopKick"), None);
        s_wf.act = 2;
        assert_eq!(tree.directive_weight(&s_wf, "Wf::TopKick"), Some(20.0));

        // 3. Caps check: bob_island_hop requires caps_none=["wing"] (MARIO_WING_CAP = 0x08).
        let mut s_bob = st([3341.0, 3007.0, -1564.0], 0.0, 9, 1, 0);
        assert_eq!(tree.directive_weight(&s_bob, "IslandHop::Jump"), Some(20.0));
        s_bob.mario_flags |= MARIO_WING_CAP;
        assert_eq!(tree.directive_weight(&s_bob, "IslandHop::Jump"), None);

        // 4. Object requirement + caps_all check via custom trick requirement.
        let mut req = TrickRequirements {
            caps_all: vec!["metal".into()],
            require_objects: vec![ObjectReq { bhv: "bhvMips".into(), min_count: 1 }],
            ..Default::default()
        };
        let mut s_obj = st([0.0, 0.0, 0.0], 0.0, 6, 3, 1);
        assert!(!req.matches_state(&s_obj));
        s_obj.mario_flags |= MARIO_METAL_CAP;
        assert!(!req.matches_state(&s_obj));
        s_obj = with_objects(s_obj, vec![obj("bhvMips", 0, [0.0, 0.0, 0.0])]);
        assert!(req.matches_state(&s_obj));
        req.caps_all.push("vanish".into());
        assert!(!req.matches_state(&s_obj));
    }

    #[test]
    fn existing_atlas_without_tricks_config_is_completely_unaffected() {
        let json = r#"{
            "name": "LegacyAtlas",
            "version": "us",
            "config": {
                "directive_weights": { "Star::*": 4.5 }
            },
            "atlas": {
                "kind": "Root",
                "params": { "grid_log2": 10 },
                "children": [
                    {
                        "kind": "Stage",
                        "name": "LLL_Volcano",
                        "params": { "level": 22, "area": 2, "grid_log2": 8 },
                        "children": []
                    },
                    {
                        "kind": "Stage",
                        "name": "Grounds",
                        "params": { "level": 16, "area": 1, "max_stars": 0, "grid_log2": 8 },
                        "children": []
                    }
                ]
            }
        }"#;

        let tree = Tree::load(json).unwrap();
        // Root + 2 Stages = exactly 3 instances, zero auto-attached lenses or sides.
        assert_eq!(tree.insts.len(), 3);
        assert!(!tree.objects, "no object-requiring facets should be added");

        let mut s_lll = st([85.0, 335.0, -2833.0], 0.0, 22, 2, 1);
        s_lll.health = 0x880;
        assert_eq!(tree.directive_weight(&s_lll, "Lll::VolcanoShortcut"), None);
        assert_eq!(tree.directive_weight(&s_lll, "Star::Collect"), Some(4.5));
    }
}
