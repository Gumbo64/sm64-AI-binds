//! Objectives and the tree that composes them.
//!
//! A schema file is a JSON tree of objective instances:
//! `{"kind": "Lens", "name": "LobbyBLJ", "doc": "...", "params": {...}, "children": [...]}`.
//! Ids are assigned in pre-order DFS (a node, then its children in order).
//!
//! An objective writes key entries through [`Cx`]; the core stamps each one
//! with the writing objective's id, so the key is `(obj_id, field, value)`.
//! Writing nothing means the objective is inactive. A child is evaluated
//! only when its parent calls [`Cx::child`].

use std::collections::BTreeMap;

use anyhow::{Result, bail};
use obrrt_core::{RamFingerprint, SpliceLevel, St};
use serde::{Deserialize, Serialize};
use serde_json::Value;

pub use crate::port::{
    CastleFloor, DEFAULT_SOFT_BRIDGE_FRAMES, PortField, PortFieldValue, PortKey,
    PortProjectContext, PortSpec, StitchMode, pack_zone, water_step_from_st,
};

pub type Key = Vec<(u16, u8, i32)>;

/// Optional RNG matching strictness on a declarative soft stitch anchor.
#[derive(Clone, Copy, Debug, PartialEq, Eq, Default, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum RngMatch {
    #[default]
    Any,
    Bucket,
    Exact,
}

fn default_stitch_bridge_frames() -> u32 {
    24
}

/// Optional declarative soft mid-zone stitch configuration on a lens (e.g. `RngLens`).
/// Strictly optional — never a hard barrier or dominance ceiling.
#[derive(Clone, Copy, Debug, PartialEq, Serialize, Deserialize)]
pub struct StitchSpec {
    /// Maximum GA bridge horizon (frames) when direct camera-carry fails to align at this anchor.
    #[serde(default = "default_stitch_bridge_frames")]
    pub bridge_frames: u32,
    /// Optional RNG matching policy (`"any"`, `"bucket"`, or `"exact"`).
    #[serde(default)]
    pub rng_match: RngMatch,
    /// Optional explicit arrival match radius in world units (defaults to lens's own region radius / 450u).
    #[serde(default)]
    pub radius: Option<f32>,
}

impl Default for StitchSpec {
    fn default() -> Self {
        Self { bridge_frames: default_stitch_bridge_frames(), rng_match: RngMatch::Any, radius: None }
    }
}

/// What a lens's key entries mean to the archive, which turns them into Milestone Lanes
/// (which states get their own sampling lane) and lane progress (which lanes lead).
#[derive(Clone, Copy, Debug, Default, PartialEq, Eq)]
pub enum LaneRole {
    #[default]
    Ordinary,
    /// A route stage: field 4 counts red coins, 5 coin buckets, 9 exact coins
    /// (`key_coin_pareto`).
    Stage,
    /// Field 4 set: the lens's trick paid off (e.g. Mario left a BLJ with its speed).
    Payoff,
    /// Field 1 up to 2: standing next to an uncollected star.
    StarCollect,
    /// Field 2 set: the switch is pressed.
    Switch,
    /// Field 0 is the kind of busy state (6 = falling to a star dance, 7 = in a cannon).
    Busy,
    /// Field 4 is the boss's hit points; field 10 set: its key or star is out.
    Boss,
    /// Field 0 is a boss's hit points, at most `max`.
    HpBoss { max: i32 },
    /// Field 0 is how many objects are left, at most `max`.
    Countdown { max: i32 },
    /// Field 0 is a speed tier; a higher one is progress.
    SpeedTier,
    /// Field 0 is a tier left with, which outranks every [`LaneRole::SpeedTier`].
    ExitTier,
    /// Field 0 names a place: it breaks ties between equal tiers.
    Site,
    /// Any field at 1 or 2: a death warp is armed or running.
    DeathWarp,
}

/// Fields that only say where Mario or an object is, or hold a continuous quantity:
/// they split cells, never Milestone Lanes.
const CONTINUOUS_FIELDS: &[&str] = &[
    "pos", "dist", "boss_pos", "npc_pos", "epos", "yaw", "boss_yaw", "eyaw", "spin", "hspeed", "vspeed", "dy", "approach",
    "orbit", "action", "boss_action", "npc_action", "eaction", "maction", "vy_dir", "yaw_q", "mario_goal", "lead", "remaining",
    "body_site", "mario_site", "near", "next", "key_y", "speed", "body_action", "busy", "behind", "phase", "rng", "gt", "side",
];

/// Bit `i` set: `fields[i]` is discrete, i.e. neither continuous nor in `except`.
pub fn discrete_fields(fields: &[&str], except: &[&str]) -> u32 {
    let discrete = |f: &str| !CONTINUOUS_FIELDS.contains(&f) && !except.contains(&f);
    fields.iter().take(32).enumerate().fold(0, |mask, (i, f)| mask | (discrete(f) as u32) << i)
}

/// What the archive knows about one lens ([`Tree::lens_meta`]).
#[derive(Clone, Copy, Debug, Default, PartialEq, Eq)]
pub struct LensMeta {
    pub milestone_mask: u32,
    pub held_field: Option<u8>,
    pub role: LaneRole,
    pub stage_bonus: Option<i32>,
}

pub trait Objective: Send + Sync {
    fn fields(&self) -> &[&'static str];
    fn eval(&self, st: &St, cx: &mut Cx);
    /// Whether `eval` looks at `st.objects` (read once per frame if any does).
    fn needs_objects(&self) -> bool {
        false
    }
    /// The grid of its packed "pos" field, if it has one: written into
    /// objectives.json's params as "grid_log2" for the GUI.
    fn pos_grid(&self) -> Option<u32> {
        None
    }
    /// Whether this objective is a sampling group (a stage of the route): cells
    /// are sampled within their group, and groups compete by their progress.
    fn is_group(&self) -> bool {
        false
    }
    /// For a group: whether `st` is in it.
    fn in_group(&self, _st: &St) -> bool {
        false
    }
    /// Whether `st` only needs time to pass: a door animation, an open dialog
    /// or menu. Rollouts from such a state press through (see `Tree::busy`)
    /// instead of using random inputs.
    fn busy(&self, _st: &St) -> bool {
        false
    }
    /// Whether [`Objective::busy`] can ever be true. A lens that overrides `busy` MUST
    /// return true here: [`Tree::busy`] only asks the lenses that do (it runs on every
    /// simulated frame; debug builds check it against asking all of them).
    fn can_be_busy(&self) -> bool {
        false
    }
    /// Whether this lens tracks red coins for `st` (e.g. a stage pursuing a
    /// red-coin star). Used to gate red-coin directives so non-red-coin stages
    /// never chase stray red coins.
    fn tracks_red_coins(&self, _st: &St) -> bool {
        false
    }
    /// Whether this lens tracks regular coins for `st` (100-coin stars).
    fn tracks_coins(&self, _st: &St) -> bool {
        false
    }
    /// Whether this lens can track regular coins on any stage. A lens whose
    /// [`Objective::tracks_coins`] can be true MUST return true here: [`Tree::tracks_coins`]
    /// only asks the lenses that do (debug builds check it against asking all of them).
    fn tracks_coins_anywhere(&self) -> bool {
        false
    }
    /// Whether this Stage enforces strict 100-coin-star-first ordering (blocking
    /// course-exiting regular stars until `has_star(course, 6)` is collected).
    fn require_100c_first(&self, _st: &St) -> bool {
        false
    }
    /// Optional 8-red-coin DAG prerequisite bitmasks (`red_prereqs[i]`).
    fn red_prereqs(&self, _st: &St) -> Option<[u8; 8]> {
        None
    }
    /// Declarative per-stage directive weight override for `(st, kind)`.
    /// `Some(0.0)` excludes the directive; `Some(w)` sets its stage weight multiplier.
    fn directive_weight(&self, _st: &St, _kind: &str) -> Option<f64> {
        None
    }
    /// Exact directive kinds protected from starvation in this stage.
    fn rare_directives(&self) -> &[String] {
        &[]
    }
    /// Optional default `OBRRT_TECH` spec declared on Root (`speedup` vs explore).
    fn tech_spec(&self, _speedup: bool) -> Option<&str> {
        None
    }
    /// Optional global directive kind exclusions declared on Root.
    fn exclude_directives(&self) -> &[String] {
        &[]
    }
    /// Optional `[max_eta, weight]` near-star boost declared on Root.
    fn near_star_boost(&self) -> Option<(f64, f64)> {
        None
    }
    /// Optional speedup `ReachRoute` vs Directive GA share declared on Stage.
    fn route_share(&self, _st: &St) -> Option<f64> {
        None
    }
    /// Optional explicit frontier stage progression bonus declared on Stage.
    fn stage_bonus(&self, _st: &St) -> Option<i32> {
        None
    }
    /// Optional cumulative Frame-0 lower bound declared on Stage (states with `frame < min_frames` do not match).
    fn stage_min_frames(&self) -> Option<u32> {
        None
    }
    /// Optional cumulative Frame-0 time barrier declared on Stage (`frames > max_frames` pruned).
    fn stage_max_frames(&self) -> Option<u32> {
        None
    }
    /// Optional per-zone duration barrier declared on Stage (`frames - entry_frames > max_zone_frames` pruned).
    fn stage_max_zone_frames(&self) -> Option<u32> {
        None
    }
    /// Optional declarative intra-stage progress & Milestone Lane partitioning config on Stage.
    fn stage_progress(&self) -> Option<&crate::objectives::progress::StageProgress> {
        None
    }
    /// The game versions this lens applies to (empty, the default: every
    /// version); on another version it is never evaluated (writes nothing).
    fn versions(&self) -> &[obrrt_core::Version] {
        &[]
    }
    /// Optional declarative soft mid-zone stitch configuration (e.g. `RngLens` with `stitch: {...}`).
    fn stitch_spec(&self) -> Option<StitchSpec> {
        None
    }
    /// Whether `st` currently activates this soft stitch lens (inside its 3D choke + conditions).
    fn stitch_active(&self, _st: &St) -> bool {
        false
    }
    /// Whether `st` is inside or within `margin` world units of an active `RngLens` choke point
    /// (used to spatially scope `Rng::Toggle` GA rollouts).
    fn rng_lens_near(&self, _st: &St, _margin: f32) -> bool {
        false
    }
    /// Optional dynamic splice classification (e.g. `RamEquiv` comparing live
    /// masked gameplay RAM against `ref_fp`). `None` = neutral (never vetoes).
    fn splice_level(&self, _st: &St, _ref_fp: Option<&RamFingerprint>) -> Option<SpliceLevel> {
        None
    }
    // A wrapper lens must forward the three below (see `gate::Gated`).
    /// What this lens's fields mean to the archive.
    fn lane_role(&self) -> LaneRole {
        LaneRole::Ordinary
    }
    /// The fields (bit `i` = field `i`) whose value puts a state in its own Milestone Lane.
    fn milestone_mask(&self) -> u32 {
        discrete_fields(self.fields(), &[])
    }
    /// The field that is positive while Mario holds something.
    fn held_field(&self) -> Option<u8> {
        self.fields().iter().position(|f| matches!(*f, "held" | "carrying")).map(|i| i as u8)
    }
}

/// One schema node as written in the file.
#[derive(Serialize, Deserialize, Clone)]
pub struct Spec {
    pub kind: String,
    #[serde(default)]
    pub name: Option<String>,
    #[serde(default)]
    pub doc: Option<String>,
    /// Declarative bucket splice contract (`"prefix"` | `"absorb"` | `"exact"`).
    /// Omitted (`None`) is neutral; among active lenses, strictest wins
    /// (`Prefix > Absorb > Exact`). `RamEquiv` lenses decide this dynamically.
    #[serde(default)]
    pub splice: Option<SpliceLevel>,
    /// Legacy alias marking this lens as a declarative segment boundary so its key
    /// entries are projected by [`Tree::boundary_key`]. Prefer `stitch_mode` + `port_fields`.
    #[serde(default)]
    pub boundary: bool,
    /// Declarative Markov stitchability contract (`"hard"` | `"soft"` | `{"soft": {"max_bridge_frames": N}}`).
    /// When omitted: `Stage` groups default to `Hard`, `stitch`-enabled lenses (e.g. `RngLens`)
    /// default to `Soft`, and regular internal lenses are non-ports (`None`).
    #[serde(default)]
    pub stitch_mode: Option<StitchMode>,
    /// Optional explicit subset of [`PortField`]s projected at this lens boundary.
    /// When empty, `Hard` ports default to hub/course warp fields and `Soft` ports anchor on `SoftLens(id)`.
    #[serde(default)]
    pub port_fields: Vec<PortField>,
    #[serde(default)]
    pub params: Value,
    #[serde(default)]
    pub children: Vec<Spec>,
}

/// One objective instance in the arena; `objectives.json` is a list of these.
#[derive(Serialize)]
pub struct Inst {
    pub id: usize,
    pub kind: String,
    pub name: Option<String>,
    pub doc: Option<String>,
    /// Explicit `"splice"` declared on this lens (`None` = neutral).
    #[serde(skip_serializing_if = "Option::is_none")]
    pub splice: Option<SpliceLevel>,
    /// Effective boundary flag (`spec.boundary || stitch_mode.is_some() || !port_fields.is_empty()`).
    pub boundary: bool,
    /// Explicit `"boundary": true` authored in the JSON spec (for validation/linting).
    #[serde(skip)]
    pub boundary_explicit: bool,
    /// Effective stitchability mode for this lens (`None` for ordinary internal lenses).
    #[serde(skip_serializing_if = "Option::is_none")]
    pub stitch_mode: Option<StitchMode>,
    /// Explicit `"stitch_mode"` authored in the JSON spec (for validation/linting).
    #[serde(skip)]
    pub stitch_mode_explicit: Option<StitchMode>,
    /// Optional explicit `port_fields` authored on this lens.
    #[serde(skip_serializing_if = "Vec::is_empty")]
    pub port_fields: Vec<PortField>,
    pub params: Value,
    pub children: Vec<usize>,
    pub fields: Vec<&'static str>,
    /// Ids `id..end` are this instance's subtree.
    #[serde(skip)]
    pub end: usize,
    #[serde(skip)]
    pub obj: Box<dyn Objective>,
}

/// Top-level run-type directive/tech config separated from the bucketing `atlas`.
#[derive(Serialize, Deserialize, Clone, Default)]
pub struct RunConfig {
    /// Store global modal state in the reserved root fields 251..255.
    /// A local Busy lens still takes priority when present.
    #[serde(default)]
    pub root_busy: bool,
    #[serde(default)]
    pub tech: Option<String>,
    #[serde(default)]
    pub tech_explore: Option<String>,
    #[serde(default)]
    pub exclude_directives: Vec<String>,
    #[serde(default)]
    pub near_star_boost: Option<[f64; 2]>,
    #[serde(default)]
    pub directive_weights: BTreeMap<String, f64>,
    #[serde(default)]
    pub trick_pool: Option<String>,
    #[serde(default)]
    pub tricks: Option<crate::trick_pool::TrickFilter>,
}

/// Optional split file wrapper: `{"name": "...", "doc": "...", "version": "us", "config": {...}, "atlas": {...}}`.
#[derive(Deserialize)]
struct AtlasFile {
    /// The game version the atlas was made for ("us"/"jp"; missing = US).
    #[serde(default)]
    version: Option<String>,
    #[serde(default)]
    config: RunConfig,
    atlas: Spec,
}

/// The weight `map` gives `kind`: its exact entry, else a `Prefix*` one, else `*`.
pub fn lookup_weight(map: &BTreeMap<String, f64>, kind: &str) -> Option<f64> {
    if map.is_empty() {
        return None;
    }
    if let Some(&w) = map.get(kind) {
        return Some(w);
    }
    for (pat, &w) in map {
        if let Some(prefix) = pat.strip_suffix('*')
            && !prefix.is_empty()
            && kind.starts_with(prefix)
        {
            return Some(w);
        }
    }
    map.get("*").copied()
}

pub struct Tree {
    /// Parsed once. Lenses still emit only key fields.
    pub bindings: Vec<(usize, Vec<obrrt_core::target::BoundDirective>)>,
    pub insts: Vec<Inst>,
    pub objects: bool,
    /// Ids of the group objectives, in route (pre-order) order.
    pub groups: Vec<usize>,
    /// Precomputed ids of lenses declaring declarative soft `stitch` anchors.
    pub stitch_ids: Vec<(usize, StitchSpec)>,
    /// Precomputed ids of `RngLens` lenses for O(1) spatial scoping of `Rng::Toggle`.
    pub rng_lens_ids: Vec<usize>,
    /// Precomputed ids of `RamEquiv` lenses for O(1) dynamic splice classification.
    pub ram_equiv_ids: Vec<usize>,
    /// Precomputed ids of `Busy` lenses so `Tree::key_with_zone_frames` can detect
    /// when `self.busy(st)` is true without an active `Busy` lens in the current branch.
    pub busy_ids: Vec<u16>,
    /// Precomputed ids of the lenses whose `busy` can be true ([`Objective::can_be_busy`]):
    /// all [`Tree::busy`] asks, instead of every lens on every simulated frame.
    pub busy_scan: Vec<u32>,
    /// Precomputed ids of the lenses that can track coins
    /// ([`Objective::tracks_coins_anywhere`]): all [`Tree::tracks_coins`] asks.
    pub coin_scan: Vec<u32>,
    /// Precomputed per-objective boundary mask (`inst.boundary`) for O(1) `boundary_key` projection.
    pub boundary_ids: Vec<bool>,
    /// Fast-path flag: true iff any lens explicitly declared `stitch_mode` or `port_fields`.
    pub has_custom_ports: bool,
    /// Top-level run config (populated from `"config"` when using split atlas files).
    pub config: RunConfig,
    /// The atlas file's `"version"` (None: unstamped, US).
    pub version: Option<String>,
}

pub fn parse_bindings(raw: &Value) -> Result<Vec<obrrt_core::target::BoundDirective>> {
    raw.as_array()
        .ok_or_else(|| anyhow::anyhow!("expected an array"))?
        .iter()
        .enumerate()
        .map(|(i, v)| {
            let b: obrrt_core::target::BoundDirective =
                serde_json::from_value(v.clone()).map_err(|e| anyhow::anyhow!("[{i}]: {e}"))?;
            b.validate().map_err(|e| anyhow::anyhow!("[{i}]: {e}"))?;
            Ok(b)
        })
        .collect()
}

impl Tree {
    pub fn from_atlas_file(path: impl AsRef<std::path::Path>) -> Result<Tree> {
        let json = std::fs::read_to_string(path)?;
        Tree::load(&json)
    }

    pub fn load(json: &str) -> Result<Tree> {
        let raw: Value = serde_json::from_str(json)?;
        let (config, mut spec, version): (RunConfig, Spec, Option<String>) = if raw.get("atlas").is_some() {
            let f: AtlasFile = serde_json::from_value(raw)?;
            (f.config, f.atlas, f.version)
        } else {
            (RunConfig::default(), serde_json::from_value(raw)?, None)
        };
        crate::trick_pool::attach_tricks_to_atlas(&config, &mut spec, version.as_deref())
            .map_err(|e| anyhow::anyhow!("trick pool attachment failed: {e}"))?;
        let mut insts = Vec::new();
        add(&spec, &mut insts)?;
        let objects = insts.iter().any(|i| i.obj.needs_objects());
        let groups = insts.iter().filter(|i| i.obj.is_group()).map(|i| i.id).collect();
        let stitch_ids = insts.iter().filter_map(|i| i.obj.stitch_spec().map(|sp| (i.id, sp))).collect();
        let rng_lens_ids = insts.iter().filter(|i| i.kind == "RngLens").map(|i| i.id).collect();
        let ram_equiv_ids = insts.iter().filter(|i| i.kind == "RamEquiv").map(|i| i.id).collect();
        let busy_ids = insts.iter().filter(|i| i.obj.lane_role() == LaneRole::Busy).map(|i| i.id as u16).collect();
        let busy_scan = insts.iter().filter(|i| i.obj.can_be_busy()).map(|i| i.id as u32).collect();
        let coin_scan = insts.iter().filter(|i| i.obj.tracks_coins_anywhere()).map(|i| i.id as u32).collect();
        let boundary_ids = insts.iter().map(|i| i.boundary).collect();
        let has_custom_ports = insts
            .iter()
            .any(|i| i.stitch_mode_explicit.is_some() || !i.port_fields.is_empty());
        let mut bindings = Vec::new();
        for inst in &insts {
            if let Some(raw) = inst.params.get("bound_directives") {
                let directives = parse_bindings(raw).map_err(|e| anyhow::anyhow!("{} bound_directives: {e}", inst.name.as_deref().unwrap_or(&inst.kind)))?;
                if !directives.is_empty() { bindings.push((inst.id, directives)); }
            }
        }
        Ok(Tree { bindings, insts, objects, groups, stitch_ids, rng_lens_ids, ram_equiv_ids, busy_ids, busy_scan, coin_scan, boundary_ids, has_custom_ports, config, version })
    }

    /// The group `st` is in: the first group objective that holds it, else 0
    /// (the root).
    pub fn group(&self, st: &St) -> u16 {
        self.groups.iter().find(|&&i| self.insts[i].obj.in_group(st)).map_or(0, |&i| i as u16)
    }

    /// Whether any objective says `st` is busy (a door animation, a dialog, a menu),
    /// or Mario is frozen in a pure SM64 `TIME_STOP_ENABLED | TIME_STOP_MARIO_AND_DOORS`
    /// cutscene (e.g. `0x4a` star-spawn / boss-death / switch cutscene).
    pub fn busy(&self, st: &St) -> bool {
        let lens = self.busy_scan.iter().any(|&i| self.insts[i as usize].obj.busy(st));
        debug_assert_eq!(
            lens,
            self.insts.iter().any(|i| i.obj.busy(st)),
            "a lens overrides `busy` without `can_be_busy`"
        );
        lens || (self.config.root_busy && !matches!(crate::objectives::busy::busy_kind(st), 0 | 7))
            || crate::objectives::busy::is_pure_time_stop_cutscene(st)
            || st.action == obrrt_core::layout::ACT_FALL_AFTER_STAR_GRAB
    }

    /// Whether any active lens in the atlas tracks red coins for `st`.
    pub fn tracks_red_coins(&self, st: &St) -> bool {
        self.insts.iter().any(|i| i.obj.tracks_red_coins(st))
    }

    /// Whether any active lens in the atlas tracks regular coins for `st`.
    pub fn tracks_coins(&self, st: &St) -> bool {
        let lens = self.coin_scan.iter().any(|&i| self.insts[i as usize].obj.tracks_coins(st));
        debug_assert_eq!(
            lens,
            self.insts.iter().any(|i| i.obj.tracks_coins(st)),
            "a lens tracks coins without `tracks_coins_anywhere`"
        );
        lens
    }

    /// Whether any lens in the atlas tracks coins on any stage (100c / coin pareto / supply_sig).
    pub fn tracks_coins_anywhere(&self) -> bool {
        self.insts.iter().any(|i| i.obj.tracks_coins_anywhere())
    }

    /// Whether the active Stage for `st` enforces strict 100-coin-star-first ordering.
    pub fn require_100c_first(&self, st: &St) -> bool {
        let g = self.group(st) as usize;
        g > 0 && self.insts[g].obj.require_100c_first(st)
    }

    /// Optional active red-coin DAG prerequisites (`red_prereqs[i]`) for `st`.
    pub fn red_prereqs(&self, st: &St) -> Option<[u8; 8]> {
        self.insts.iter().find_map(|i| i.obj.red_prereqs(st))
    }

    pub fn rare_directives(&self, st: &St) -> &[String] {
        self.insts[self.group(st) as usize].obj.rare_directives()
    }

    /// Declarative per-stage directive weight override from the active Stage ONLY
    /// (excluding top-level `config.directive_weights` / Root fallback).
    pub fn stage_directive_weight(&self, st: &St, kind: &str) -> Option<f64> {
        let g = self.group(st) as usize;
        if g > 0 {
            self.insts[g].obj.directive_weight(st, kind)
        } else {
            None
        }
    }

    /// Declarative per-stage directive weight override from the active Stage,
    /// falling back to top-level `config.directive_weights` (or legacy Root params).
    pub fn directive_weight(&self, st: &St, kind: &str) -> Option<f64> {
        if let Some(w) = self.stage_directive_weight(st, kind) {
            return Some(w);
        }
        lookup_weight(&self.config.directive_weights, kind).or_else(|| self.insts[0].obj.directive_weight(st, kind))
    }

    /// Default `OBRRT_TECH` spec declared on top-level `config` (or legacy Root params).
    pub fn tech_spec(&self, speedup: bool) -> Option<&str> {
        let cfg = if speedup {
            self.config.tech.as_deref()
        } else {
            self.config.tech_explore.as_deref().or(self.config.tech.as_deref())
        };
        cfg.or_else(|| self.insts[0].obj.tech_spec(speedup))
    }

    /// Global directive kind exclusions declared on top-level `config` (or legacy Root params).
    pub fn exclude_directives(&self) -> &[String] {
        if !self.config.exclude_directives.is_empty() {
            &self.config.exclude_directives
        } else {
            self.insts[0].obj.exclude_directives()
        }
    }

    /// Optional near-star `(max_eta, weight)` boost declared on top-level `config` (or legacy Root params).
    pub fn near_star_boost(&self) -> Option<(f64, f64)> {
        self.config
            .near_star_boost
            .map(|[e, w]| (e, w))
            .or_else(|| self.insts[0].obj.near_star_boost())
    }

    /// Speedup `ReachRoute` share for `st`: explicit Stage `route_share`, else
    /// auto-detected `0.25` for any Stage containing a `Boss` child lens.
    pub fn route_share(&self, st: &St) -> Option<f64> {
        let g = self.group(st) as usize;
        if g > 0 {
            if let Some(p) = self.insts[g].obj.route_share(st) {
                return Some(p);
            }
            let end = self.insts[g].end;
            if self.insts[g..end].iter().any(|i| i.obj.lane_role() == LaneRole::Boss) {
                return Some(0.25);
            }
        }
        self.insts[0].obj.route_share(st)
    }

    /// Explicit frontier stage progression bonus for `st` (from active Stage).
    pub fn stage_bonus(&self, st: &St) -> Option<i32> {
        let g = self.group(st) as usize;
        if g > 0 {
            self.insts[g].obj.stage_bonus(st)
        } else {
            None
        }
    }

    /// Static stage progression bonus configured on group id `group` (for key-only callers).
    pub fn group_stage_bonus(&self, group: usize) -> Option<i32> {
        self.insts.get(group).and_then(|inst| inst.params.get("stage_bonus").and_then(|v| v.as_i64()).map(|v| v as i32))
    }

    /// What the archive needs to know about each lens, by id.
    pub fn lens_meta(&self) -> Vec<LensMeta> {
        (self.insts.iter())
            .map(|i| LensMeta {
                milestone_mask: i.obj.milestone_mask(),
                held_field: i.obj.held_field(),
                role: i.obj.lane_role(),
                stage_bonus: self.group_stage_bonus(i.id),
            })
            .collect()
    }

    /// The first lens with `role`.
    pub fn lens_with_role(&self, role: LaneRole) -> Option<u16> {
        self.insts.iter().find(|i| i.obj.lane_role() == role).map(|i| i.id as u16)
    }

    /// Cumulative Frame-0 lower bound for `st` (from active Stage).
    pub fn stage_min_frames(&self, st: &St) -> Option<u32> {
        let g = self.group(st) as usize;
        if g > 0 {
            self.insts[g].obj.stage_min_frames()
        } else {
            None
        }
    }

    /// Cumulative Frame-0 time barrier for `st` (from active Stage).
    pub fn stage_max_frames(&self, st: &St) -> Option<u32> {
        let g = self.group(st) as usize;
        if g > 0 {
            self.insts[g].obj.stage_max_frames()
        } else {
            None
        }
    }

    /// Per-zone duration barrier for `st` (from active Stage).
    pub fn stage_max_zone_frames(&self, st: &St) -> Option<u32> {
        let g = self.group(st) as usize;
        if g > 0 {
            self.insts[g].obj.stage_max_zone_frames()
        } else {
            None
        }
    }

    /// Static cumulative Frame-0 lower bound configured on group id `group`.
    pub fn group_min_frames(&self, group: usize) -> Option<u32> {
        self.insts.get(group).and_then(|inst| inst.obj.stage_min_frames())
    }

    /// Static cumulative Frame-0 time barrier configured on group id `group`.
    pub fn group_max_frames(&self, group: usize) -> Option<u32> {
        self.insts.get(group).and_then(|inst| inst.obj.stage_max_frames())
    }

    /// Static per-zone duration barrier configured on group id `group`.
    pub fn group_max_zone_frames(&self, group: usize) -> Option<u32> {
        self.insts.get(group).and_then(|inst| inst.obj.stage_max_zone_frames())
    }

    /// Static intra-stage progress config configured on group id `group`.
    pub fn stage_progress(&self, group: usize) -> Option<&crate::objectives::progress::StageProgress> {
        self.insts.get(group).and_then(|inst| inst.obj.stage_progress())
    }

    /// Per-objective intra-stage progress configs indexed by objective id (for `Archive`).
    pub fn stage_progresses(&self) -> Vec<Option<crate::objectives::progress::StageProgress>> {
        self.insts.iter().map(|inst| inst.obj.stage_progress().cloned()).collect()
    }

    /// Whether group id `group` has a `Boss` child lens or explicit `route_share`.
    pub fn group_route_share(&self, group: usize) -> Option<f64> {
        let inst = self.insts.get(group)?;
        if let Some(p) = inst.params.get("route_share").and_then(|v| v.as_f64()) {
            return Some(p);
        }
        if group > 0 && self.insts[group..inst.end].iter().any(|i| i.obj.lane_role() == LaneRole::Boss) {
            return Some(0.25);
        }
        None
    }

    /// Route order by objective id: 0 for the root and anything not a group,
    /// 1.. for the groups in order.
    pub fn rank(&self) -> Vec<u16> {
        let mut rank = vec![0; self.insts.len()];
        for (r, &g) in self.groups.iter().enumerate() {
            rank[g] = r as u16 + 1;
        }
        rank
    }

    /// Active declarative soft stitch lenses for `st` (only checks lenses that
    /// opted into `stitch`, restricted to the active Stage subtree or Root).
    pub fn stitch_lenses(&self, st: &St) -> Vec<(u16, StitchSpec)> {
        if self.stitch_ids.is_empty() {
            return Vec::new();
        }
        let g = self.group(st) as usize;
        let g_end = self.insts.get(g).map_or(0, |i| i.end);
        let mut out = Vec::new();
        for &(id, spec) in &self.stitch_ids {
            let in_active_group = g == 0 || (id >= g && id < g_end);
            if in_active_group && self.insts[id].obj.stitch_active(st) {
                out.push((id as u16, spec));
            }
        }
        out
    }

    /// Whether the atlas declares any `RngLens` lens anywhere.
    pub fn has_any_rng_lens(&self) -> bool {
        !self.rng_lens_ids.is_empty()
    }

    /// Whether Stage `group` declares at least one `RngLens` child lens.
    pub fn stage_has_rng_lens(&self, group: usize) -> bool {
        let Some(inst) = self.insts.get(group) else { return false };
        let end = inst.end;
        self.rng_lens_ids.iter().any(|&id| id >= group && id < end)
    }

    /// Whether `st` is inside or within `margin` world units of any active `RngLens`
    /// in the active Stage (or Root).
    pub fn near_rng_lens(&self, st: &St, margin: f32) -> bool {
        if self.rng_lens_ids.is_empty() {
            return false;
        }
        let g = self.group(st) as usize;
        let g_end = self.insts.get(g).map_or(0, |i| i.end);
        self.rng_lens_ids.iter().any(|&id| {
            let in_scope = g == 0 || (id >= g && id < g_end);
            in_scope && self.insts[id].obj.rng_lens_near(st, margin)
        })
    }

    /// Root and the selected Stage own bindings directly. A local lens is
    /// active when it or one of its children contributed to the evaluated key.
    pub fn active_bindings<'a>(
        &'a self,
        st: &St,
        group: usize,
        zone_frames: Option<u32>,
        key: &'a [(u16, u8, i32)],
    ) -> impl Iterator<Item = &'a obrrt_core::target::BoundDirective> {
        // A gate such as Near can have zero fields and zero children. Observe
        // its normal decision to open during a pure evaluation of this state.
        let mut open = Vec::new();
        if self
            .bindings
            .iter()
            .any(|(id, _)| *id != 0 && self.insts[*id].fields.is_empty())
        {
            let mut cx = Cx {
                insts: &self.insts,
                st,
                cur: 0,
                key: Vec::new(),
                absorbed: false,
                zone_frames,
                open: Some(&mut open),
            };
            self.insts[0].obj.eval(st, &mut cx);
        }
        // A stage can offer cannon steering without bucketing aim angles.
        let can_fire = st.action == obrrt_core::layout::ACT_IN_CANNON
            && st.action_state == 2
            && crate::objectives::warps::nearby_cannon_home(st).is_some();
        self.bindings
            .iter()
            .filter(move |(id, _)| {
                if *id == 0 || *id == group {
                    return true;
                }
                let inst = &self.insts[*id];
                let owner = self
                    .groups
                    .iter()
                    .rev()
                    .find(|&&stage| stage <= *id && *id < self.insts[stage].end);
                !inst.obj.is_group()
                    && owner.is_none_or(|&stage| stage == group)
                    && (open.contains(id)
                        || key
                            .iter()
                            .any(|&(lens, _, _)| (*id..inst.end).contains(&(lens as usize))))
            })
            .flat_map(|(_, bindings)| bindings)
            .filter(move |b| b.weight > 0.0 && (can_fire || !matches!(b.kind, obrrt_core::target::BoundKind::Cannon)))
    }

    /// Resolves the effective [`SpliceLevel`] for `st` given its evaluated bucket
    /// `key` and an optional comparison [`RamFingerprint`] `ref_fp`.
    ///
    /// Precedence:
    /// - Omitted (`None`) lenses are neutral (never veto).
    /// - Among explicit lens declarations (`inst.splice`) and dynamic RAM checks
    ///   (`RamEquiv::splice_level`), **strictest / safest wins**:
    ///   `Prefix` (veto) > `Absorb` > `Exact`.
    /// - If no active lens makes a claim, defaults to [`SpliceLevel::Prefix`].
    pub fn resolve_splice(
        &self,
        st: &St,
        key: &[(u16, u8, i32)],
        ref_fp: Option<&RamFingerprint>,
    ) -> SpliceLevel {
        let mut claims: Vec<Option<SpliceLevel>> = Vec::new();
        let mut seen_ids: Vec<usize> = Vec::new();
        let g = self.group(st) as usize;
        if g < self.insts.len() {
            seen_ids.push(g);
        }
        for &(id, _, _) in key {
            let uid = id as usize;
            if uid < self.insts.len() && !seen_ids.contains(&uid) {
                seen_ids.push(uid);
            }
        }
        for id in seen_ids {
            let inst = &self.insts[id];
            if inst.splice.is_some() {
                claims.push(inst.splice);
            }
            if let Some(dyn_lvl) = inst.obj.splice_level(st, ref_fp) {
                claims.push(Some(dyn_lvl));
            }
        }
        SpliceLevel::resolve(claims)
    }

    pub fn key(&self, st: &St) -> Key {
        self.key_with_zone_frames(st, None)
    }

    /// Whether objective `id` contributes to [`Tree::boundary_key`].
    #[inline]
    pub fn is_boundary(&self, id: usize) -> bool {
        self.boundary_ids.get(id).copied().unwrap_or(false)
    }

    /// Returns the effective [`StitchMode`] of objective `id` (`None` for non-port lenses).
    #[inline]
    pub fn stitch_mode(&self, id: usize) -> Option<StitchMode> {
        self.insts.get(id).and_then(|i| i.stitch_mode)
    }

    /// Builds the effective [`PortSpec`] for objective `id` (respecting explicit
    /// `stitch_mode` and `port_fields` when authored, with zero-boilerplate defaults).
    pub fn port_spec(&self, id: usize) -> PortSpec {
        let Some(inst) = self.insts.get(id) else {
            return PortSpec::default_hard_hub();
        };
        let stitch = inst.stitch_mode.unwrap_or(StitchMode::Hard);
        if !inst.port_fields.is_empty() {
            return PortSpec::new(inst.port_fields.clone(), stitch);
        }
        match stitch {
            StitchMode::Hard => {
                let is_hub = inst
                    .params
                    .get("level")
                    .and_then(|v| v.as_u64())
                    .is_some_and(obrrt_core::is_hub_level);
                if is_hub {
                    PortSpec::default_hard_hub()
                } else {
                    PortSpec::default_hard_course()
                }
            }
            StitchMode::Soft { max_bridge_frames } => {
                PortSpec::soft_lens(id as u16, max_bridge_frames)
            }
        }
    }

    /// Projects `st` onto a canonical [`PortKey`] for the active Stage (and any active
    /// `Soft` stitch lenses in its subtree).
    ///
    /// Fast path: when no active soft lenses exist and the active Stage uses default
    /// `Hard` port fields, projects directly without allocating intermediate lens keys.
    pub fn port_key(&self, st: &St, exit_from_level: u16) -> (PortKey, StitchMode) {
        let g = self.group(st) as usize;
        let active_soft = self.stitch_lenses(st);
        let spec = if g > 0 {
            self.port_spec(g)
        } else if obrrt_core::is_hub_level(st.level) {
            PortSpec::default_hard_hub()
        } else {
            PortSpec::default_hard_course()
        };

        // Also check for any explicitly marked `stitch_mode: soft` child inside the active group.
        let mut soft_ids: Vec<(u16, u16)> = active_soft
            .iter()
            .map(|&(id, sp)| (id, sp.bridge_frames.min(u16::MAX as u32) as u16))
            .collect();
        if self.has_custom_ports && g > 0 {
            let g_end = self.insts[g].end;
            for cid in (g + 1)..g_end {
                if let Some(StitchMode::Soft { max_bridge_frames }) = self.insts[cid].stitch_mode_explicit
                    && !soft_ids.iter().any(|&(id, _)| id == cid as u16)
                {
                    soft_ids.push((cid as u16, max_bridge_frames));
                }
            }
        }

        if soft_ids.is_empty() && !spec.fields.iter().any(|f| matches!(f, PortField::SoftLens(_))) {
            let ctx = PortProjectContext {
                exit_from_level,
                lens_key: &[],
                custom: None,
                canonicalize_rng: false,
            };
            return (spec.project(st, &ctx), spec.stitch);
        }

        let full_key = self.key(st);
        let ctx = PortProjectContext {
            exit_from_level,
            lens_key: &full_key,
            custom: None,
            canonicalize_rng: false,
        };
        let mut pk = spec.project(st, &ctx);
        let mut mode = spec.stitch;
        for &(sid, bridge) in &soft_ids {
            let entries: Vec<(u16, u8, i32)> = full_key
                .iter()
                .copied()
                .filter(|&(oid, _, _)| oid == sid)
                .collect();
            if !entries.is_empty() {
                pk.insert(PortField::SoftLens(sid), PortFieldValue::LensEntries(entries));
                mode = StitchMode::Soft { max_bridge_frames: bridge };
            }
        }
        (pk, mode)
    }

    /// Projects an already-evaluated full bucket `key` onto the exact subset of
    /// entries emitted by `boundary`-marked lenses (explicit `"boundary": true`,
    /// `stitch_mode` / `port_fields` lenses, `Stage` groups, and `stitch`-enabled lenses).
    pub fn boundary_key_from_key(&self, key: &[(u16, u8, i32)]) -> Key {
        key.iter().copied().filter(|&(id, _, _)| self.is_boundary(id as usize)).collect()
    }

    /// Computes the exact subset of [`Tree::key`] belonging to `boundary`-marked lenses.
    pub fn boundary_key(&self, st: &St) -> Key {
        self.boundary_key_with_zone_frames(st, None)
    }

    /// Computes [`Tree::boundary_key`] with an optional per-zone elapsed frame count.
    pub fn boundary_key_with_zone_frames(&self, st: &St, zone_frames: Option<u32>) -> Key {
        let full = self.key_with_zone_frames(st, zone_frames);
        self.boundary_key_from_key(&full)
    }

    /// Computes the key for `st` with an optional per-zone elapsed frame count
    /// (`frames - entry_frames`) exposed to phase-aware lenses via [`Cx::zone_frames`].
    pub fn key_with_zone_frames(&self, st: &St, zone_frames: Option<u32>) -> Key {
        let mut cx = Cx { insts: &self.insts, st, cur: 0, key: Vec::new(), absorbed: false, zone_frames, open: None };
        self.insts[0].obj.eval(st, &mut cx);
        // Never allow a `busy` state (e.g. `time_stop = 0x4a` star-spawn cutscene) to
        // alias and permanently dominate a later controllable `!busy` state at the same
        // `(x, y, z)` bucket when the active Stage has no `Busy` child (e.g. `Busy` was
        // only placed on a later Stage or omitted).
        // A cannon is interactive (not busy) but needs its own firing lane.
        if (self.config.root_busy || self.busy(st)) && !cx.key.iter().any(|(id, _, _)| self.busy_ids.contains(id)) {
            let bk = crate::objectives::busy::busy_kind(st);
            if bk != 0 {
                cx.key.push((0, 251, bk));
                if bk == 2 {
                    cx.key.push((0, 252, st.dialog as i32));
                }
                if bk == 6 {
                    cx.key.push((0, 254, crate::objectives::busy::star_fall_frames_for_state(st)));
                    cx.key.push((0, 255, crate::objectives::busy::star_fall_y_bin(st)));
                }
                if st.time_stop != 0 && matches!(bk, 1 | 2 | 5) {
                    cx.key.push((0, 253, crate::objectives::busy::pack_time_stop_pos(st.pos)));
                }
                cx.key.sort_unstable();
            }
        }
        cx.key
    }
}

fn add(spec: &Spec, insts: &mut Vec<Inst>) -> Result<usize> {
    let obj = crate::objectives::build(&spec.kind, &spec.params)?;
    let id = insts.len();
    let mut params = spec.params.clone();
    if let Some(g) = obj.pos_grid() {
        if !params.is_object() {
            params = Value::Object(Default::default());
        }
        params["grid_log2"] = g.into();
    }
    if id > u16::MAX as usize || obj.fields().len() > 256 {
        bail!("too many objectives or fields");
    }
    let boundary_explicit = spec.boundary;
    let stitch_mode_explicit = spec.stitch_mode;
    let stitch_mode = stitch_mode_explicit.or_else(|| {
        if let Some(sp) = obj.stitch_spec() {
            Some(StitchMode::Soft {
                max_bridge_frames: sp.bridge_frames.min(u16::MAX as u32) as u16,
            })
        } else if obj.is_group() {
            Some(StitchMode::Hard)
        } else {
            None
        }
    });
    let boundary = boundary_explicit
        || stitch_mode.is_some()
        || !spec.port_fields.is_empty();
    insts.push(Inst {
        id,
        kind: spec.kind.clone(),
        name: spec.name.clone(),
        doc: spec.doc.clone(),
        splice: spec.splice,
        boundary,
        boundary_explicit,
        stitch_mode,
        stitch_mode_explicit,
        port_fields: spec.port_fields.clone(),
        params,
        children: Vec::new(),
        fields: obj.fields().to_vec(),
        end: 0,
        obj,
    });
    for c in &spec.children {
        let cid = add(c, insts)?;
        insts[id].children.push(cid);
    }
    insts[id].end = insts.len();
    Ok(id)
}

/// What an objective writes to while it is evaluated.
pub struct Cx<'a> {
    insts: &'a [Inst],
    st: &'a St,
    cur: usize,
    key: Key,
    /// Set by [`Cx::absorb`]: nothing more is written.
    absorbed: bool,
    open: Option<&'a mut Vec<usize>>,
    /// Optional elapsed frames in the current zone (`frames - entry_frames`).
    pub zone_frames: Option<u32>,
}

impl Cx<'_> {
    /// Elapsed frames since entering the current zone, if supplied by the caller.
    pub fn zone_frames(&self) -> Option<u32> {
        self.zone_frames
    }
    /// Writes `field` (an index into `fields()`) of the current objective.
    pub fn put(&mut self, field: usize, v: i32) {
        if !self.absorbed {
            self.key.push((self.cur as u16, field as u8, v));
        }
    }

    /// Makes the whole key a single state: drops every position written so far
    /// (fields named `pos`, the ones that tell states apart by where they are),
    /// writes `field` = `v` of the current objective and ignores everything
    /// after, including the other objectives. What is left is the progress
    /// fields (level, keys, stars), so all such states share one cell.
    pub fn absorb(&mut self, field: usize, v: i32) {
        let insts = self.insts;
        self.key.retain(|&(o, f, _)| !insts[o as usize].fields[f as usize].ends_with("pos"));
        self.put(field, v);
        self.absorbed = true;
    }

    pub fn n_children(&self) -> usize {
        self.insts[self.cur].children.len()
    }

    /// Evaluates the current objective's `i`-th child.
    pub fn child(&mut self, i: usize) {
        if self.absorbed {
            return;
        }
        let insts = self.insts;
        let (parent, st) = (self.cur, self.st);
        self.cur = insts[parent].children[i];
        if obrrt_core::version::applies(insts[self.cur].obj.versions()) {
            insts[self.cur].obj.eval(st, self);
        }
        self.cur = parent;
    }

    pub fn all_children(&mut self) {
        if !self.absorbed && let Some(open) = &mut self.open {
            open.push(self.cur);
        }
        for i in 0..self.n_children() {
            self.child(i);
        }
    }
}
