//! Static linter & validator for Venturi Atlas JSON schemas (`--validate-atlas` /
//! `atlas_audit validate`).
//!
//! Catches the failure modes that silently break search or waste compute:
//! - Invalid JSON syntax or unknown Lens `kind`s (`Tree::load` errors)
//! - Unknown / mistyped Directive names in `directive_weights`, `directive_rules`,
//!   or `exclude_directives` (with nearest-prefix typo suggestions)
//! - `Stage` nodes missing `level`, with impossible `min_* > max_*` ranges, or
//!   shadowed (unreachable) by an earlier sibling `Stage`
//! - Mixed explicit/implicit `stage_bonus` (an unannotated stage counts as 0) or
//!   duplicate lens names

use std::collections::{BTreeMap, HashSet};

use anyhow::Result;
use obrrt_core::St;
use serde::Serialize;
use serde_json::Value;

use crate::objective::Tree;

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize)]
#[serde(rename_all = "lowercase")]
pub enum Severity {
    Error,
    Warning,
}

#[derive(Debug, Clone, Serialize)]
pub struct Finding {
    pub severity: Severity,
    pub code: &'static str,
    pub path: String,
    pub message: String,
    pub hint: String,
}

#[derive(Debug, Clone, Serialize)]
pub struct ValidationReport {
    pub atlas_path: String,
    pub ok: bool,
    pub version: Option<String>,
    pub lens_count: usize,
    pub stage_count: usize,
    pub needs_objects: bool,
    pub errors: usize,
    pub warnings: usize,
    pub findings: Vec<Finding>,
}

impl ValidationReport {
    pub fn print_human(&self) {
        let status = if self.ok { "PASS" } else { "FAIL" };
        println!("=== ATLAS VALIDATION ({status}): {} ===", self.atlas_path);
        println!(
            "Version: {} | Lenses: {} | Stages: {} | Objects: {} | Errors: {} | Warnings: {}",
            self.version.as_deref().unwrap_or("us (default)"),
            self.lens_count,
            self.stage_count,
            self.needs_objects,
            self.errors,
            self.warnings
        );
        for f in &self.findings {
            let tag = match f.severity {
                Severity::Error => "ERROR",
                Severity::Warning => "WARN ",
            };
            println!("  [{tag}] {} ({}): {}", f.code, f.path, f.message);
            if !f.hint.is_empty() {
                println!("          hint: {}", f.hint);
            }
        }
        if self.findings.is_empty() {
            println!("  All checks passed with zero errors and zero warnings.");
        }
    }
}

/// All directive prefixes registered in `obrrt-objectives` (plus legacy/spec aliases).
const KNOWN_DIRECTIVE_PREFIXES: &[&str] = &[
    "BBH",
    "BbhEntrance",
    "BigBoo",
    "BigBully",
    "BitFS",
    "Block",
    "BlueCoinSwitch",
    "Bobomb",
    "Boo",
    "Book",
    "Boss",
    "Bowser",
    "BowserStage",
    "Bully",
    "Cannon",
    "Inverse",
    "Cap",
    "CapSwitch",
    "Ccm",
    "Chest",
    "Chuckya",
    "Coin",
    "CoinFormation",
    "Coins",
    "CrazyBox",
    "DddPole",
    "Dialog",
    "Door",
    "Eel",
    "Enemy",
    "Eyerok",
    "FirePiranha",
    "Fly",
    "Heart",
    "HiddenBlueCoin",
    "Hmc",
    "Hoot",
    "IslandHop",
    "IslandTop",
    "Jrb",
    "KeyDoor",
    "Klepto",
    "KoopaRace",
    "Lakitu",
    "Lll",
    "Mario",
    "Menu",
    "MerryGoRound",
    "Mips",
    "Mission",
    "Moat",
    "Moneybag",
    "MrBlizzard",
    "MrI",
    "Npc",
    "Object",
    "OneUp",
    "OneUpTrigger",
    "Opener",
    "Owlless",
    "Painting",
    "Pause",
    "PenguinRace",
    "Pillar",
    "Pipe",
    "PiranhaPlant",
    "Platform",
    "Pole",
    "Post",
    "PurpleSwitch",
    "Pyramid",
    "PyramidPillar",
    "RedCoin",
    "RedCoins",
    "Rng",
    "Road",
    "RrCarpet",
    "RrSwing",
    "RrTriangles",
    "SecretEntrance",
    "SecretTrigger",
    "Secrets",
    "Seesaw",
    "Shell",
    "Sign",
    "SlHead",
    "Snowman",
    "Speed",
    "Star",
    "StarDoor",
    "SunSpot",
    "Swim",
    "Tech",
    "Teleporter",
    "Tornado",
    "Trick",
    "TripleJumpWallKick",
    "TtcClock",
    "Tuxie",
    "TwoStar",
    "Ukiki",
    "WallKick",
    "Warp",
    "WarpFloor",
    "WarpHole",
    "WarpPipe",
    "WaterDiamond",
    "WaterLevel",
    "WaterRing",
    "WdwDrop",
    "WdwRed",
    "WdwRide",
    "WdwWater",
    "Wf",
    "Whomp",
    "WhompKing",
    "Wiggler",
    "WingRed",
    "Yoshi",
    "Zone",
];

fn levenshtein(a: &str, b: &str) -> usize {
    let a: Vec<char> = a.chars().collect();
    let b: Vec<char> = b.chars().collect();
    let mut prev: Vec<usize> = (0..=b.len()).collect();
    let mut curr = vec![0; b.len() + 1];
    for (i, &ca) in a.iter().enumerate() {
        curr[0] = i + 1;
        for (j, &cb) in b.iter().enumerate() {
            let cost = usize::from(ca != cb);
            curr[j + 1] = (prev[j + 1] + 1).min(curr[j] + 1).min(prev[j] + cost);
        }
        std::mem::swap(&mut prev, &mut curr);
    }
    prev[b.len()]
}

fn suggest_prefix(bad: &str) -> Option<&'static str> {
    let bad_l = bad.to_ascii_lowercase();
    KNOWN_DIRECTIVE_PREFIXES
        .iter()
        .copied()
        .min_by_key(|p| levenshtein(&bad_l, &p.to_ascii_lowercase()))
        .filter(|p| levenshtein(&bad_l, &p.to_ascii_lowercase()) <= 4)
}

fn check_directive_pattern(pat: &str, path: &str, findings: &mut Vec<Finding>) {
    if pat == "*" {
        return;
    }
    let Some((prefix, suffix)) = pat.split_once("::") else {
        findings.push(Finding {
            severity: Severity::Error,
            code: "unknown_directive",
            path: path.to_string(),
            message: format!("directive pattern `{pat}` is missing `::` separator"),
            hint: "Use `Prefix::Name`, `Prefix::*`, or `*` (e.g. `Star::Collect`, `Bowser::*`).".into(),
        });
        return;
    };
    if suffix.is_empty() {
        findings.push(Finding {
            severity: Severity::Error,
            code: "unknown_directive",
            path: path.to_string(),
            message: format!("directive pattern `{pat}` has empty suffix after `::`"),
            hint: format!("Did you mean `{prefix}::*`?"),
        });
        return;
    }
    if !KNOWN_DIRECTIVE_PREFIXES.contains(&prefix) {
        let hint = match suggest_prefix(prefix) {
            Some(s) => format!("Did you mean `{s}::{suffix}`?"),
            None => "Check `obrrt-objectives` for valid Directive prefixes (e.g. `Star::`, `Coins::`, `Tech::`, `RedCoin::`, `Mission::`).".into(),
        };
        findings.push(Finding {
            severity: Severity::Warning,
            code: "unknown_directive_prefix",
            path: path.to_string(),
            message: format!("unrecognized directive prefix `{prefix}` in `{pat}`"),
            hint,
        });
    }
}

/// Core directives that are almost always a silent bug when disabled globally at
/// `config` or `Root` scope (e.g. `"Star::Collect": 0.0` silently preventing star grabs
/// on later stages).
const ROOT_CORE_DIRECTIVES: &[&str] = &["Star::Collect", "Star::*", "Speed::ReachRoute"];

fn check_root_core_disabled_weights(obj: &serde_json::Map<String, Value>, path: &str, findings: &mut Vec<Finding>) {
    for (k, v) in obj {
        if ROOT_CORE_DIRECTIVES.contains(&k.as_str()) && v.as_f64() == Some(0.0) {
            findings.push(Finding {
                severity: Severity::Warning,
                code: "root_core_directive_disabled",
                path: format!("{path}.{k}"),
                message: format!("core directive `{k}` is set to 0.0 at root/config scope"),
                hint: format!(
                    "Disabling `{k}` globally blocks it on all stages unless explicitly overridden; restrict `0.0` to a specific Stage's `params.directive_weights` if intended."
                ),
            });
        }
    }
}

fn check_root_core_excluded(arr: &[Value], path: &str, findings: &mut Vec<Finding>) {
    for (i, v) in arr.iter().enumerate() {
        if let Some(s) = v.as_str()
            && ROOT_CORE_DIRECTIVES.contains(&s)
        {
            findings.push(Finding {
                severity: Severity::Warning,
                code: "root_core_directive_disabled",
                path: format!("{path}[{i}]"),
                message: format!("core directive `{s}` is listed in root/config `exclude_directives`"),
                hint: format!(
                    "Excluding `{s}` globally prevents GA from ever proposing it; remove it from `exclude_directives` or suppress it per-Stage."
                ),
            });
        }
    }
}

fn check_weights_map(obj: &serde_json::Map<String, Value>, path: &str, findings: &mut Vec<Finding>) {
    for (k, v) in obj {
        check_directive_pattern(k, path, findings);
        match v.as_f64() {
            Some(w) if w.is_finite() && w >= 0.0 => {}
            Some(w) => findings.push(Finding {
                severity: Severity::Error,
                code: "invalid_weight",
                path: format!("{path}.{k}"),
                message: format!("directive weight `{w}` must be finite and >= 0.0"),
                hint: "Use `0.0` to disable a directive, or a positive number like `24.0` to boost it.".into(),
            }),
            None => findings.push(Finding {
                severity: Severity::Error,
                code: "invalid_weight",
                path: format!("{path}.{k}"),
                message: format!("directive weight for `{k}` is not a number"),
                hint: "Provide a JSON number (e.g. `0.0`, `16.0`, `32.0`).".into(),
            }),
        }
    }
}

/// All recognized `Stage.params` keys (mirrors `scattershot::objectives::progress::Stage`).
const KNOWN_STAGE_PARAMS: &[&str] = &[
    "level",
    "area",
    "act",
    "min_keys",
    "max_keys",
    "min_stars",
    "max_stars",
    "min_coins",
    "max_coins",
    "min_boss_hp",
    "max_boss_hp",
    "boss_bhv",
    "require_ddd_sub",
    "grid_log2",
    "y_grid_log2",
    "detail_max_y",
    "key_vy_sign",
    "key_yaw_quad",
    "key_bitfs_orbit",
    "key_health",
    "key_red_coins",
    "key_red_coin_mask",
    "red_coin_mode",
    "red_prereqs",
    "red_coin_star",
    "red_coin_acts",
    "key_coins",
    "key_coin_pareto",
    "key_supply_sig",
    "require_100c_first",
    "coin_step",
    "coin_acts",
    "key_ttc_speed",
    "key_water_step",
    "key_delayed_warp",
    "bound_directives",
    "directive_weights",
    "directive_rules",
    "rare_directives",
    "route_share",
    "stage_bonus",
    "min_frames",
    "max_frames",
    "max_zone_frames",
    "progress",
    // Trick-pool fields (`scattershot::objectives::progress::Stage`). `_resolved_tricks`
    // is injected by `trick_pool::attach_tricks_to_atlas` during `Tree::load` and is
    // read by `Stage::directive_weight` / `Stage::needs_objects`, so it is NOT unknown.
    "tricks",
    "exclude_tricks",
    "auto_tricks",
    "_resolved_tricks",
    // v116 Bucket-as-DAG-Node hooks (`crate::splice`): read by `AtlasExt::load`,
    // linted by `splice::check_atlas_ext`, ignored by the `Stage` lens itself.
    "splice",
    "portal",
];

#[derive(Debug, Clone)]
struct StageFilter {
    name: String,
    level: u16,
    area: Option<u8>,
    act: Option<u8>,
    min_stars: i16,
    max_stars: i16,
    min_keys: u8,
    max_keys: u8,
    min_coins: i16,
    max_coins: i16,
    min_boss_hp: i32,
    max_boss_hp: i32,
    /// Only set when the Stage filters on boss HP.
    boss_bhv: Option<String>,
    /// `None` = don't care; `Some(b)` = DDD sub star (course_stars[8] bit 0) must equal `b`.
    require_ddd_sub: Option<bool>,
    min_frames: Option<u32>,
    max_frames: Option<u32>,
}

impl StageFilter {
    /// True if every state `other` can use is ALREADY taken by `self` (so `other` is
    /// completely shadowed if it comes later). A tighter `max_frames` is no shadow: it
    /// prunes late states, which `stage_max_frames_overlap` reports with its own fix.
    fn subsumes(&self, other: &StageFilter) -> bool {
        if self.level != other.level {
            return false;
        }
        if let Some(a) = self.area {
            if other.area != Some(a) {
                return false;
            }
        }
        // A filter `self` sets must be set alike in `other`.
        if (self.require_ddd_sub.is_some() && self.require_ddd_sub != other.require_ddd_sub)
            || (self.act.is_some() && self.act != other.act)
            || (self.boss_bhv.is_some() && self.boss_bhv != other.boss_bhv)
        {
            return false;
        }
        self.min_stars <= other.min_stars
            && self.max_stars >= other.max_stars
            && self.min_keys <= other.min_keys
            && self.max_keys >= other.max_keys
            && self.min_coins <= other.min_coins
            && self.max_coins >= other.max_coins
            && self.min_boss_hp <= other.min_boss_hp
            && self.max_boss_hp >= other.max_boss_hp
            && self.min_frames.unwrap_or(0) <= other.min_frames.unwrap_or(0)
            && self.max_frames.unwrap_or(u32::MAX) >= other.max_frames.unwrap_or(u32::MAX)
    }

    /// True if there exists at least one `(level, area, stars, keys, coins, boss_hp)` matched by both.
    fn overlaps(&self, other: &StageFilter) -> bool {
        if self.level != other.level {
            return false;
        }
        if let (Some(a), Some(b)) = (self.area, other.area)
            && a != b
        {
            return false;
        }
        if let (Some(a), Some(b)) = (self.act, other.act)
            && a != b
        {
            return false;
        }
        if let (Some(a), Some(b)) = (self.require_ddd_sub, other.require_ddd_sub)
            && a != b
        {
            return false;
        }
        self.min_stars <= other.max_stars
            && other.min_stars <= self.max_stars
            && self.min_keys <= other.max_keys
            && other.min_keys <= self.max_keys
            && self.min_coins <= other.max_coins
            && other.min_coins <= self.max_coins
            && self.min_boss_hp <= other.max_boss_hp
            && other.min_boss_hp <= self.max_boss_hp
    }
}

/// Collects the `name` of every lens node (object with a `kind`) written in the atlas JSON.
fn collect_authored_names(node: &Value, out: &mut Vec<String>) {
    match node {
        Value::Object(obj) => {
            if obj.contains_key("kind") {
                if let Some(n) = obj.get("name").and_then(Value::as_str) {
                    out.push(n.to_string());
                }
            }
            for (k, v) in obj {
                if k != "params" {
                    collect_authored_names(v, out);
                }
            }
        }
        Value::Array(arr) => arr.iter().for_each(|v| collect_authored_names(v, out)),
        _ => {}
    }
}

/// Warns about a Stage's `rare_directives` and `bound_directives` that can never run:
/// excluded for the whole atlas, or weighted `<= 0` with no rule of the Stage raising them.
fn check_protected_directives(tree: &Tree, params: &Value, stage: &str, findings: &mut Vec<Finding>) {
    use crate::ga::matches_directive_entry;
    use objective_scattershot::objective::lookup_weight;
    let weights = |v: Option<&Value>| -> BTreeMap<String, f64> {
        let map = v.and_then(Value::as_object).into_iter().flatten();
        map.filter_map(|(k, w)| Some((k.clone(), w.as_f64()?))).collect()
    };
    let stage_weights = weights(params.get("directive_weights"));
    let rules: Vec<_> = params.get("directive_rules").and_then(Value::as_array).into_iter().flatten()
        .map(|r| weights(r.get("weights"))).collect();
    let root_weights = weights(tree.insts[0].params.get("directive_weights"));
    for list in ["rare_directives", "bound_directives"] {
        for (i, item) in params.get(list).and_then(Value::as_array).into_iter().flatten().enumerate() {
            let Some(kind) = item.as_str().or_else(|| item.get("kind")?.as_str()) else { continue };
            let reason = if let Some(pat) = tree.exclude_directives().iter().find(|pat| matches_directive_entry(pat, kind)) {
                format!("`exclude_directives` entry `{pat}` drops it")
            } else {
                let weight = [&stage_weights, &tree.config.directive_weights, &root_weights]
                    .into_iter()
                    .find_map(|m| lookup_weight(m, kind));
                let Some(w) = weight.filter(|&w| w <= 0.0) else { continue };
                if rules.iter().any(|r| lookup_weight(r, kind).is_some_and(|w| w > 0.0)) {
                    continue;
                }
                format!("its effective weight is {w}")
            };
            findings.push(Finding {
                severity: Severity::Warning,
                code: "protected_directive_disabled",
                path: format!("{stage}.params.{list}[{i}]"),
                message: format!("`{kind}` can never run in Stage `{stage}`: {reason}"),
                hint: format!("Remove `{kind}` from `{list}`, or give it a positive weight and no exclusion."),
            });
        }
    }
}

fn walk_directives(node: &Value, path: &str, findings: &mut Vec<Finding>) {
    if let Some(p) = node.get("params").and_then(Value::as_object) {
        if node.get("kind").and_then(Value::as_str) == Some("DynPlatformRide") {
            use objective_scattershot::objectives::dyn_platform::DynPlatformRide;
            let spatial = ["grid_log2", "boss_grid_log2", "y_grid_log2", "yaw_sectors", "sectors"]
                .iter().any(|key| p.get(*key).is_some_and(|v| v.as_u64() != Some(0)));
            if spatial || DynPlatformRide::VALUES > 12 || p.get("phase_bins").is_some_and(|v|
                !matches!(v.as_u64(), Some(2..=4))) {
                findings.push(Finding { severity: Severity::Error, code: "dyn_platform_bloat",
                    path: format!("{path}.params"), message: "DynPlatformRide requires zero grid and at most 12 values".into(),
                    hint: "Remove spatial and sector grids and use phase_bins 2..4.".into() });
            }
        }
        if let Some(raw) = p.get("bound_directives")
            && let Err(e) = objective_scattershot::objective::parse_bindings(raw) {
            findings.push(Finding { severity: Severity::Error, code: "invalid_bound_directive",
                path: format!("{path}.params.bound_directives"), message: e.to_string(),
                hint: "Supply an array of {kind, target, weight} bindings. Movement bindings may include an explicit next_target.".into() });
        }
        if let Some(dw) = p.get("directive_weights").and_then(Value::as_object) {
            check_weights_map(dw, &format!("{path}.params.directive_weights"), findings);
        }
        if let Some(rare) = p.get("rare_directives").and_then(Value::as_array) {
            for (i, kind) in rare.iter().enumerate() {
                if let Some(k) = kind.as_str() {
                    let item = format!("{path}.params.rare_directives[{i}]");
                    if k.contains('*') {
                        findings.push(Finding {
                            severity: Severity::Error, code: "rare_directive_wildcard", path: item,
                            message: "Rare directives must be exact kinds".into(),
                            hint: "List individual kinds such as Tech::SquishCancel.".into(),
                        });
                    } else {
                        check_directive_pattern(k, &item, findings);
                    }
                }
            }
        }
        if let Some(rules) = p.get("directive_rules").and_then(Value::as_array) {
            for (ri, r) in rules.iter().enumerate() {
                let rpath = format!("{path}.params.directive_rules[{ri}]");
                if let Some(w) = r.get("weights").and_then(Value::as_object) {
                    check_weights_map(w, &format!("{rpath}.weights"), findings);
                }
                let min_s = r.get("min_stars").and_then(Value::as_i64);
                let max_s = r.get("max_stars").and_then(Value::as_i64);
                if let (Some(lo), Some(hi)) = (min_s, max_s)
                    && lo > hi
                {
                    findings.push(Finding {
                        severity: Severity::Error,
                        code: "impossible_rule_range",
                        path: rpath.clone(),
                        message: format!("directive rule has min_stars={lo} > max_stars={hi}"),
                        hint: "Ensure min_stars <= max_stars so the rule can fire.".into(),
                    });
                }
                let min_c = r.get("min_coins").and_then(Value::as_i64);
                let max_c = r.get("max_coins").and_then(Value::as_i64);
                if let (Some(lo), Some(hi)) = (min_c, max_c)
                    && lo > hi
                {
                    findings.push(Finding {
                        severity: Severity::Error,
                        code: "impossible_rule_range",
                        path: rpath.clone(),
                        message: format!("directive rule has min_coins={lo} > max_coins={hi}"),
                        hint: "Ensure min_coins <= max_coins so the rule can fire.".into(),
                    });
                }
                let min_bhp = r.get("min_boss_hp").and_then(Value::as_i64);
                let max_bhp = r.get("max_boss_hp").and_then(Value::as_i64);
                if let (Some(lo), Some(hi)) = (min_bhp, max_bhp)
                    && lo > hi
                {
                    findings.push(Finding {
                        severity: Severity::Error,
                        code: "impossible_rule_range",
                        path: rpath,
                        message: format!("directive rule has min_boss_hp={lo} > max_boss_hp={hi}"),
                        hint: "Ensure min_boss_hp <= max_boss_hp so the rule can fire.".into(),
                    });
                }
            }
        }
        if let Some(ex) = p.get("exclude_directives").and_then(Value::as_array) {
            for (ei, v) in ex.iter().enumerate() {
                if let Some(s) = v.as_str() {
                    check_directive_pattern(s, &format!("{path}.params.exclude_directives[{ei}]"), findings);
                }
            }
        }
    }
    if let Some(cs) = node.get("children").and_then(Value::as_array) {
        for (ci, c) in cs.iter().enumerate() {
            let label = c
                .get("name")
                .and_then(Value::as_str)
                .map(|n| format!("{path}.{n}"))
                .unwrap_or_else(|| format!("{path}.children[{ci}]"));
            walk_directives(c, &label, findings);
        }
    }
}

/// Validate an Atlas JSON string in-memory (used by CLI `--validate-atlas`,
/// `atlas_audit validate`, and unit tests).
pub fn validate_atlas_str(atlas_path: &str, raw: &str) -> ValidationReport {
    let mut findings = Vec::new();
    let val: Value = match serde_json::from_str(raw) {
        Ok(v) => v,
        Err(e) => {
            findings.push(Finding {
                severity: Severity::Error,
                code: "json_syntax",
                path: atlas_path.to_string(),
                message: format!("invalid JSON: {e}"),
                hint: "Fix trailing commas, quotes, or brackets at the reported line/column.".into(),
            });
            return finish(atlas_path, None, 0, 0, false, findings);
        }
    };

    // Check top-level config directive weights & exclude_directives if present.
    if let Some(cfg) = val.get("config").and_then(Value::as_object) {
        if let Some(dw) = cfg.get("directive_weights").and_then(Value::as_object) {
            check_weights_map(dw, "config.directive_weights", &mut findings);
            check_root_core_disabled_weights(dw, "config.directive_weights", &mut findings);
        }
        if let Some(ex) = cfg.get("exclude_directives").and_then(Value::as_array) {
            for (i, v) in ex.iter().enumerate() {
                if let Some(s) = v.as_str() {
                    check_directive_pattern(s, &format!("config.exclude_directives[{i}]"), &mut findings);
                }
            }
            check_root_core_excluded(ex, "config.exclude_directives", &mut findings);
        }
    }
    let root_val = val.get("atlas").unwrap_or(&val);
    let root_label = root_val.get("name").and_then(Value::as_str).unwrap_or("atlas");
    if let Some(p) = root_val.get("params").and_then(Value::as_object) {
        if let Some(dw) = p.get("directive_weights").and_then(Value::as_object) {
            check_root_core_disabled_weights(dw, &format!("{root_label}.params.directive_weights"), &mut findings);
        }
        if let Some(ex) = p.get("exclude_directives").and_then(Value::as_array) {
            check_root_core_excluded(ex, &format!("{root_label}.params.exclude_directives"), &mut findings);
        }
    }
    walk_directives(root_val, root_label, &mut findings);
    // v116: optional `cache` / `route_graph` / per-Stage `splice` + `portal`.
    crate::splice::check_atlas_ext(&val, &mut findings);

    let tree = match Tree::load(raw) {
        Ok(t) => t,
        Err(e) => {
            findings.push(Finding {
                severity: Severity::Error,
                code: "tree_load",
                path: atlas_path.to_string(),
                message: format!("failed to build Atlas tree: {e}"),
                hint: "Check lens `kind` spelling (Root, Stage, Lens, PhaseLens, PauseGtLens, HolpFreezeLens, RngLens, HolpLens, Side, Busy, Boss, ClockHand, CapState, ObjectCount, BlueSwitchLens, MoneybagDupeLens, CorkBoxDupeLens, CloneHoldLens, SquishState, SquishCancel, BooDialogMerge, KoopaRace, BigBooHitPos, DeathWarp, DelayedWarp, ObjSlotLens, BljSpeedTier, BitFSPyramidTilt, BitFSBullySpeedTier, BitFSSquishSite, BitFSDryTiltExit, TTCPendulumAccel, Tech*, ...) and parameter types.".into(),
            });
            return finish(atlas_path, None, 0, 0, false, findings);
        }
    };

    if let Some(v) = tree.version.as_deref() {
        if !matches!(v, "us" | "jp") {
            findings.push(Finding {
                severity: Severity::Error,
                code: "invalid_version",
                path: "version".into(),
                message: format!("unknown ROM version `{v}`"),
                hint: "Set top-level `\"version\": \"jp\"` or `\"us\"`.".into(),
            });
        }
    }

    // Duplicate lens names check. Only names AUTHORED in the JSON are checked:
    // `Tree::load` auto-attaches trick-pool lenses per Stage (deduped by name within
    // each Stage), so the same trick lens legitimately appears under several Stages.
    let mut authored_names = Vec::new();
    collect_authored_names(root_val, &mut authored_names);
    let mut seen_names = HashSet::new();
    for n in &authored_names {
        {
            if !seen_names.insert(n.clone()) {
                findings.push(Finding {
                    severity: Severity::Warning,
                    code: "duplicate_name",
                    path: n.clone(),
                    message: format!("duplicate lens name `{n}`"),
                    hint: "Give every Lens a unique `name` so `atlas_audit` and viewer logs are unambiguous.".into(),
                });
            }
        }
    }

    // Validate explicit `"boundary": true`, `"stitch_mode"`, and `"port_fields"` annotations.
    for inst in &tree.insts {
        let label = inst.name.clone().unwrap_or_else(|| format!("{}#{}", inst.kind, inst.id));
        if inst.boundary_explicit {
            if inst.kind == "Root" {
                findings.push(Finding {
                    severity: Severity::Warning,
                    code: "boundary_on_root",
                    path: label.clone(),
                    message: "Root lens marked `boundary: true` includes global stars/pos in BoundaryKey".into(),
                    hint: "Remove `boundary: true` from Root; `Stage` entries and `stitch`-enabled lenses are included automatically.".into(),
                });
            } else if inst.fields.is_empty() {
                findings.push(Finding {
                    severity: Severity::Warning,
                    code: "boundary_empty_fields",
                    path: label.clone(),
                    message: format!("lens `{}` marked `boundary: true` emits zero key fields", inst.kind),
                    hint: "Only mark lenses that write key fields (e.g. RngLens, Stage, Side, CapState) as `boundary: true`.".into(),
                });
            }
        }
        if let Some(sm) = inst.stitch_mode_explicit {
            if inst.kind == "Root" {
                findings.push(Finding {
                    severity: Severity::Warning,
                    code: "stitch_mode_on_root",
                    path: label.clone(),
                    message: "Root lens declares explicit `stitch_mode`".into(),
                    hint: "Declare `stitch_mode` on `Stage` (`\"hard\"`) or mid-course choke lenses like `RngLens` (`\"soft\"`), not `Root`.".into(),
                });
            } else if inst.kind == "RngLens" && sm.is_hard() {
                findings.push(Finding {
                    severity: Severity::Warning,
                    code: "hard_stitch_on_rng_lens",
                    path: label.clone(),
                    message: "mid-course `RngLens` declares `stitch_mode: \"hard\"`".into(),
                    hint: "Mid-course checkpoints keep kinematics/objects across the cut; use `stitch_mode: \"soft\"`.".into(),
                });
            }
        }
        if !inst.port_fields.is_empty() {
            let mut seen_pf = HashSet::new();
            for pf in &inst.port_fields {
                if let Err(msg) = pf.validate() {
                    findings.push(Finding {
                        severity: Severity::Error,
                        code: "invalid_port_field",
                        path: format!("{label}.port_fields"),
                        message: msg,
                        hint: "Use valid `PortField` entries (e.g. `gt_mod:64`, `zone`, `exit_from_level`, `rng_seed`, `caps`, `keys`).".into(),
                    });
                }
                if !seen_pf.insert(pf.clone()) {
                    findings.push(Finding {
                        severity: Severity::Warning,
                        code: "duplicate_port_field",
                        path: format!("{label}.port_fields"),
                        message: format!("duplicate `PortField` `{pf:?}` in `port_fields`"),
                        hint: "Remove duplicate entries from `port_fields`.".into(),
                    });
                }
            }
        }
        if matches!(inst.kind.as_str(), "PauseGtLens" | "HolpFreezeLens") {
            let p = &inst.params;
            let bad_grid = ["grid_log2", "y_grid_log2", "boss_grid_log2", "yaw_sectors", "sectors", "rel_sectors"]
                .iter().any(|k| p.get(*k).is_some_and(|v| v.as_u64() != Some(0)));
            let bad_mod = inst.kind == "PauseGtLens"
                && !matches!(p["gt_mod"].as_u64(), Some(2..=16));
            let bad_scope = p["center"].is_null() != p["radius"].is_null()
                || p["radius"].as_f64().is_some_and(|r| r <= 0.);
            if bad_grid || bad_mod || bad_scope {
                findings.push(Finding {
                    severity: Severity::Error,
                    code: "pause_lens_params",
                    path: format!("{label}.params"),
                    message: format!("Invalid {} scope, phase count or spatial grid", inst.kind),
                    hint: "Pair center with a positive radius, use gt_mod 2..16 for PauseGtLens and omit grids and sectors.".into(),
                });
            }
        }
        if inst.kind == "RngLens" {
            let lv = inst.params.get("level").and_then(Value::as_u64);
            let has_targets = inst
                .params
                .get("target_seeds")
                .and_then(Value::as_array)
                .is_some_and(|a| !a.is_empty());
            let has_gt_targets = inst
                .params
                .get("target_gt_mods")
                .and_then(Value::as_array)
                .is_some_and(|a| !a.is_empty());
            let gt_mod = inst.params.get("gt_mod").and_then(Value::as_u64).unwrap_or(0);
            if has_gt_targets && gt_mod == 0 {
                findings.push(Finding {
                    severity: Severity::Warning,
                    code: "target_gt_mods_without_gt_mod",
                    path: label.clone(),
                    message: format!(
                        "RngLens `{label}` sets `target_gt_mods` without a positive `gt_mod`"
                    ),
                    hint: "Set `\"gt_mod\": <N>` (> 0) so `target_gt_mods` can match `(gGlobalTimer / gt_step) % gt_mod`.".into(),
                });
            }
            let ctrl_only = inst
                .params
                .get("controllable_only")
                .and_then(Value::as_bool)
                .unwrap_or(false);
            if lv.is_some_and(obrrt_core::is_hub_level) && (has_targets || has_gt_targets) && !ctrl_only {
                findings.push(Finding {
                    severity: Severity::Warning,
                    code: "hub_rng_lens_not_controllable_only",
                    path: label.clone(),
                    message: format!(
                        "hub RngLens `{label}` (level={}) sets `target_seeds`/`target_gt_mods` without `controllable_only: true`",
                        lv.unwrap()
                    ),
                    hint: "Set `\"controllable_only\": true` on hub Rngspatial Lenses so `target_seeds` only match after `ACT_EXIT_AIRBORNE` / exit sparkles finish and Mario regains control.".into(),
                });
            }
            let rng_buckets = inst
                .params
                .get("rng_buckets")
                .and_then(Value::as_u64)
                .unwrap_or(16);
            let effective_states = rng_buckets.saturating_mul(gt_mod.max(1));
            let is_hub = lv.is_some_and(obrrt_core::is_hub_level);
            let span_u = {
                let box_span = match (
                    inst.params.get("min").and_then(Value::as_array),
                    inst.params.get("max").and_then(Value::as_array),
                ) {
                    (Some(lo), Some(hi)) if lo.len() == 3 && hi.len() == 3 => {
                        let mut m = 0.0f64;
                        for i in 0..3 {
                            if let (Some(a), Some(b)) = (lo[i].as_f64(), hi[i].as_f64()) {
                                m = m.max((b - a).abs());
                            }
                        }
                        Some(m)
                    }
                    _ => None,
                };
                let sphere_span = inst
                    .params
                    .get("radius")
                    .and_then(Value::as_f64)
                    .map(|r| 2.0 * r.abs());
                match (box_span, sphere_span) {
                    (Some(a), Some(b)) => a.max(b),
                    (Some(a), None) => a,
                    (None, Some(b)) => b,
                    (None, None) => f64::INFINITY,
                }
            };
            let min_span = if is_hub { 2000.0 } else { 800.0 };
            if span_u >= min_span && effective_states > 24 {
                findings.push(Finding {
                    severity: Severity::Warning,
                    code: "wide_rng_lens_high_buckets",
                    path: label.clone(),
                    message: format!(
                        "wide RngLens `{label}` (span={span_u:.0}u >= {min_span:.0}u) produces {effective_states} states (`rng_buckets={rng_buckets}` * `gt_mod={}` > 24)",
                        gt_mod.max(1)
                    ),
                    hint: "High `rng_buckets * max(1, gt_mod)` on an in-course/wide RngLens multiplies every spatial cell in the region and starves search frontiers; keep `rng_buckets * max(1, gt_mod) <= 16` (or narrow radius < 400u).".into(),
                });
            }
        }
        // Proactive anti-bloat guard: warn on ANY non-Stage / non-Root lens that sets
        // fine/multiplicative spatial grids (`grid_log2 > 0` or `boss_grid_log2 > 0`) or
        // high yaw/angle sector products (`yaw_sectors > 4` or `sectors * max(1, rel_sectors) > 8`),
        // unless explicitly opted in with `"allow_spatial_grid": true`!
        if inst.kind != "Root" && inst.kind != "Stage" {
            let allow_opt_in = inst
                .params
                .get("allow_spatial_grid")
                .and_then(Value::as_bool)
                .unwrap_or(false);
            let gl = inst.params.get("grid_log2").and_then(Value::as_u64).unwrap_or(0);
            let bgl = inst.params.get("boss_grid_log2").and_then(Value::as_u64).unwrap_or(0);
            let ys = inst.params.get("yaw_sectors").and_then(Value::as_u64).unwrap_or(0);
            let sec = inst.params.get("sectors").and_then(Value::as_u64).unwrap_or(0);
            let rsec = inst.params.get("rel_sectors").and_then(Value::as_u64).unwrap_or(0);
            let is_tech_or_phase = inst.kind == "PhaseLens"
                || inst.kind.starts_with("Tech")
                || inst.kind.contains("Blj")
                || inst.kind.contains("HyperWalk");
            let bad_yaw = if inst.kind == "CannonFire" {
                ys > 8
            } else if is_tech_or_phase {
                ys > 0
            } else {
                ys > 4
            };
            let bad_sec = sec * rsec.max(1) > 8;
            if !allow_opt_in && (gl > 0 || bgl > 0 || bad_yaw || bad_sec) {
                let label = inst.name.clone().unwrap_or_else(|| format!("{}#{}", inst.kind, inst.id));
                let code = if inst.kind == "PhaseLens" {
                    "phase_lens_fine_grid"
                } else if is_tech_or_phase {
                    "tech_lens_spatial_bloat"
                } else {
                    "lens_spatial_bloat"
                };
                findings.push(Finding {
                    severity: Severity::Warning,
                    code,
                    path: label.clone(),
                    message: format!(
                        "{} `{label}` sets multiplicative spatial/yaw binning (`grid_log2={gl}`, `boss_grid_log2={bgl}`, `yaw_sectors={ys}`, `sectors={sec}`, `rel_sectors={rsec}`)",
                        inst.kind
                    ),
                    hint: "Set `grid_log2: 0`, `boss_grid_log2: 0`, and keep `yaw_sectors`/`sectors` small (`<= 4` / `<= 8`) so the lens inherits the enclosing Stage's spatial grid and stays <= 24v (pass `\"allow_spatial_grid\": true` only for intentional opt-in).".into(),
                });
            }
        }
    }

    // Inspect all Stage nodes: missing level, impossible bounds, shadowing, stage_bonus consistency, and self-match.
    let mut stages: Vec<StageFilter> = Vec::new();
    let mut with_bonus = 0usize;
    let mut without_bonus = Vec::new();

    for inst in &tree.insts {
        if inst.kind != "Stage" {
            continue;
        }
        let name = inst.name.clone().unwrap_or_else(|| format!("Stage#{}", inst.id));
        let p = &inst.params;
        if let Some(obj) = p.as_object() {
            for k in obj.keys() {
                if !KNOWN_STAGE_PARAMS.contains(&k.as_str()) {
                    let hint = if matches!(k.as_str(), "boundary" | "stitch_mode" | "port_fields") {
                        format!("`{k}` is a top-level lens field (sibling of `kind`/`params`), not inside `params` — move `\"{k}\"` up one level.")
                    } else if k.contains("::") {
                        format!("`{k}` looks like a Directive name — move it inside `params.directive_weights` so serde doesn't silently ignore it!")
                    } else {
                        format!("Check spelling against `scattershot::objectives::progress::Stage` fields (unknown Stage param `{k}` is silently ignored by serde).")
                    };
                    findings.push(Finding {
                        severity: Severity::Warning,
                        code: "unknown_stage_param",
                        path: format!("{name}.params.{k}"),
                        message: format!("unknown Stage param key `{k}`"),
                        hint,
                    });
                }
            }
        }
        let level_opt = p.get("level").and_then(Value::as_u64).map(|v| v as u16);
        let Some(level) = level_opt else {
            findings.push(Finding {
                severity: Severity::Error,
                code: "stage_missing_level",
                path: name.clone(),
                message: format!("Stage `{name}` omits `params.level`"),
                hint: "Set `\"level\": <sm64_level_id>` (e.g. 6=Castle, 9=BoB, 16=Grounds) so this Stage doesn't swallow every level.".into(),
            });
            continue;
        };
        let area = p.get("area").and_then(Value::as_u64).map(|v| v as u8);
        let act = p.get("act").and_then(Value::as_u64).map(|v| v as u8);
        let min_stars = p.get("min_stars").and_then(Value::as_i64).unwrap_or(0) as i16;
        let max_stars = p.get("max_stars").and_then(Value::as_i64).unwrap_or(120) as i16;
        let min_keys = p.get("min_keys").and_then(Value::as_u64).unwrap_or(0) as u8;
        let max_keys = p.get("max_keys").and_then(Value::as_u64).unwrap_or(2) as u8;
        let min_coins = p.get("min_coins").and_then(Value::as_i64).unwrap_or(i16::MIN as i64) as i16;
        let max_coins = p.get("max_coins").and_then(Value::as_i64).unwrap_or(i16::MAX as i64) as i16;
        let min_boss_hp_opt = p.get("min_boss_hp").and_then(Value::as_i64).map(|v| v as i32);
        let max_boss_hp_opt = p.get("max_boss_hp").and_then(Value::as_i64).map(|v| v as i32);
        let min_boss_hp = min_boss_hp_opt.unwrap_or(0);
        let max_boss_hp = max_boss_hp_opt.unwrap_or(i32::MAX);
        let boss_bhv = p.get("boss_bhv").and_then(Value::as_str);
        let require_ddd_sub = p.get("require_ddd_sub").and_then(Value::as_bool);
        let min_frames = p.get("min_frames").and_then(Value::as_u64).map(|v| v as u32);
        let max_frames = p.get("max_frames").and_then(Value::as_u64).map(|v| v as u32);
        let stage_bonus = tree.group_stage_bonus(inst.id);

        if min_stars > max_stars {
            findings.push(Finding {
                severity: Severity::Error,
                code: "stage_impossible_range",
                path: name.clone(),
                message: format!("Stage `{name}` has min_stars={min_stars} > max_stars={max_stars}"),
                hint: "Ensure min_stars <= max_stars.".into(),
            });
        }
        if min_keys > max_keys {
            findings.push(Finding {
                severity: Severity::Error,
                code: "stage_impossible_range",
                path: name.clone(),
                message: format!("Stage `{name}` has min_keys={min_keys} > max_keys={max_keys}"),
                hint: "Ensure min_keys <= max_keys (SM64 keys are 0..=2).".into(),
            });
        }
        if min_coins > max_coins {
            findings.push(Finding {
                severity: Severity::Error,
                code: "stage_impossible_range",
                path: name.clone(),
                message: format!("Stage `{name}` has min_coins={min_coins} > max_coins={max_coins}"),
                hint: "Ensure min_coins <= max_coins.".into(),
            });
        }
        if min_boss_hp > max_boss_hp {
            findings.push(Finding {
                severity: Severity::Error,
                code: "stage_impossible_range",
                path: name.clone(),
                message: format!("Stage `{name}` has min_boss_hp={min_boss_hp} > max_boss_hp={max_boss_hp}"),
                hint: "Ensure min_boss_hp <= max_boss_hp.".into(),
            });
        }
        if let (Some(lo), Some(hi)) = (min_frames, max_frames)
            && lo > hi
        {
            findings.push(Finding {
                severity: Severity::Error,
                code: "stage_impossible_range",
                path: name.clone(),
                message: format!("Stage `{name}` has min_frames={lo} > max_frames={hi}"),
                hint: "Ensure min_frames <= max_frames.".into(),
            });
        }
        if let Some(b) = stage_bonus {
            with_bonus += 1;
            if b < 0 {
                findings.push(Finding {
                    severity: Severity::Warning,
                    code: "negative_stage_bonus",
                    path: name.clone(),
                    message: format!("Stage `{name}` has negative stage_bonus={b}"),
                    hint: "Use non-negative monotonically increasing `stage_bonus` values along the intended route.".into(),
                });
            }
        } else {
            without_bonus.push(name.clone());
        }

        check_protected_directives(&tree, p, &name, &mut findings);

        let sf = StageFilter {
            name: name.clone(),
            level,
            area,
            act,
            min_stars,
            max_stars,
            min_keys,
            max_keys,
            min_coins,
            max_coins,
            min_boss_hp,
            max_boss_hp,
            boss_bhv: boss_bhv.filter(|_| min_boss_hp_opt.or(max_boss_hp_opt).is_some()).map(str::to_string),
            require_ddd_sub,
            min_frames,
            max_frames,
        };
        if let Some(prev) = stages.iter().find(|prev| prev.max_frames.is_some() && prev.overlaps(&sf)) {
            let mf = prev.max_frames.unwrap();
            findings.push(Finding {
                severity: Severity::Warning,
                code: "stage_max_frames_overlap",
                path: name.clone(),
                message: format!(
                    "Stage `{name}` overlaps earlier sibling Stage `{}` which sets `max_frames={mf}`; `max_frames` prunes frames instead of falling through to `{name}`",
                    prev.name
                ),
                hint: format!(
                    "Separate `{}` and `{name}` by state filters (e.g. `min_stars`/`max_stars`, `min_coins`/`max_coins`, or `min_boss_hp`/`max_boss_hp`) instead of relying on `max_frames` for stage handoff.",
                    prev.name
                ),
            });
        }
        if let Some(prev) = stages.iter().find(|prev| prev.subsumes(&sf)) {
            findings.push(Finding {
                severity: Severity::Error,
                code: "stage_shadowed",
                path: name.clone(),
                message: format!(
                    "Stage `{name}` (L{level} A{:?} stars={}..={} keys={}..={}) is completely shadowed by earlier Stage `{}`",
                    area, min_stars, max_stars, min_keys, max_keys, prev.name
                ),
                hint: format!(
                    "Move `{name}` BEFORE `{}` in `atlas.children`, or narrow `{}`'s star/key/area/boss_hp filter so the two stages are disjoint.",
                    prev.name, prev.name
                ),
            });
        } else if min_stars <= max_stars
            && min_keys <= max_keys
            && min_coins <= max_coins
            && min_boss_hp <= max_boss_hp
            && min_frames.unwrap_or(0) <= max_frames.unwrap_or(u32::MAX)
        {
            // Probe Tree::group() with a synthetic state at the stage's lower bound.
            let mut probe = St::default();
            probe.level = level;
            probe.area = area.unwrap_or(1);
            probe.act = act.unwrap_or(0);
            probe.stars = min_stars;
            probe.keys = min_keys;
            probe.coins = min_coins.max(0);
            probe.frame = min_frames.unwrap_or(0);
            if require_ddd_sub == Some(true) {
                probe.course_stars[8] |= 1;
            }
            if min_boss_hp_opt.is_some() || max_boss_hp_opt.is_some() {
                let mut objs = Vec::new();
                if min_boss_hp > 0 {
                    let bname = boss_bhv.unwrap_or("bhvGhostHuntBigBoo");
                    if let Some(bhv) = obrrt_core::bhv_addr(bname) {
                        objs.push(obrrt_core::Obj {
                            id: obrrt_core::ObjId { bhv, home: [0, 0, 0] },
                            slot: 1,
                            bhv,
                            pos: [0.0; 3],
                            home: [0.0; 3],
                            interact_type: 0,
                            interact_status: 0,
                            action: 1,
                            health: min_boss_hp,
                            value: 0,
                            loot_coins: 0,
                            beh_params: 0,
                            held_state: 0,
                            intangible_timer: 0, timer: 0,
                            yaw: 0,
                            pitch_roll: [0; 2],
                            pyramid_normal: [0., 1., 0.], pyramid_mario_on_platform: 0, forward_vel: 0.,
                            raw_1ac: [0; 4],
                        });
                    }
                }
                probe.objects = Some(std::sync::Arc::new(objs));
            }
            let matched = tree.group(&probe) as usize;
            if matched != inst.id {
                let winner = tree
                    .insts
                    .get(matched)
                    .and_then(|i| i.name.as_deref())
                    .unwrap_or("<root>");
                findings.push(Finding {
                    severity: Severity::Warning,
                    code: "stage_overlap",
                    path: name.clone(),
                    message: format!(
                        "probe state (L{level} A{} {min_stars}* {min_keys}k) for Stage `{name}` matched earlier Stage `{winner}` instead",
                        probe.area
                    ),
                    hint: format!("Make `{name}` and `{winner}` star/key/area ranges disjoint so states don't silently route into `{winner}`."),
                });
            }
        }
        stages.push(sf);
    }

    if with_bonus > 0 && !without_bonus.is_empty() {
        findings.push(Finding {
            severity: Severity::Warning,
            code: "stage_bonus_mixed",
            path: "atlas.children".into(),
            message: format!(
                "{} stage(s) declare `stage_bonus` while {} omit it ({})",
                with_bonus,
                without_bonus.len(),
                without_bonus.iter().take(5).cloned().collect::<Vec<_>>().join(", ")
            ),
            hint: "Declare explicit `stage_bonus` on EVERY Stage in a declarative atlas so the frontier orders them: a Stage without one counts as 0.".into(),
        });
    }

    finish(
        atlas_path,
        tree.version.clone(),
        tree.insts.len(),
        stages.len(),
        tree.objects,
        findings,
    )
}

fn finish(
    atlas_path: &str,
    version: Option<String>,
    lens_count: usize,
    stage_count: usize,
    needs_objects: bool,
    findings: Vec<Finding>,
) -> ValidationReport {
    let errors = findings.iter().filter(|f| f.severity == Severity::Error).count();
    let warnings = findings.iter().filter(|f| f.severity == Severity::Warning).count();
    ValidationReport {
        atlas_path: atlas_path.to_string(),
        ok: errors == 0,
        version,
        lens_count,
        stage_count,
        needs_objects,
        errors,
        warnings,
        findings,
    }
}

pub fn validate_atlas_file(atlas_path: &str) -> Result<ValidationReport> {
    let raw = std::fs::read_to_string(atlas_path)
        .map_err(|e| anyhow::anyhow!("reading atlas {atlas_path}: {e}"))?;
    let dir = std::path::Path::new(atlas_path).parent().unwrap_or(std::path::Path::new("."));
    let raw = crate::rng_lut::expand_atlas(&raw, dir)?;
    Ok(validate_atlas_str(atlas_path, &raw))
}

#[cfg(test)]
mod tests {
    use super::*;

    /// Every shipped atlas must pass `atlas_audit validate` (same entry point:
    /// `validate_atlas_file`) with zero errors.
    #[test]
    fn validate_all_shipped_atlases_have_zero_errors() {
        let dir = concat!(env!("CARGO_MANIFEST_DIR"), "/atlases");
        let mut files: Vec<_> = std::fs::read_dir(dir)
            .unwrap_or_else(|e| panic!("reading {dir}: {e}"))
            .filter_map(|e| e.ok().map(|e| e.path()))
            .filter(|p| p.extension().is_some_and(|x| x == "json"))
            .collect();
        files.sort();
        assert!(!files.is_empty(), "no atlases found in {dir}");
        let mut failures = Vec::new();
        for path in &files {
            let p = path.to_string_lossy();
            let rep = validate_atlas_file(&p).unwrap_or_else(|e| panic!("{p}: {e}"));
            if rep.errors > 0 {
                let errs: Vec<String> = rep
                    .findings
                    .iter()
                    .filter(|f| f.severity == Severity::Error)
                    .map(|f| format!("    [{}] {}: {}", f.code, f.path, f.message))
                    .collect();
                failures.push(format!("{p} ({} error(s)):\n{}", rep.errors, errs.join("\n")));
            }
        }
        assert!(
            failures.is_empty(),
            "{}/{} atlas(es) fail validation:\n{}",
            failures.len(),
            files.len(),
            failures.join("\n")
        );
    }

    #[test]
    fn validate_require_ddd_sub_split_is_not_shadowed() {
        let raw = r#"{ "atlas": { "kind": "Root", "children": [
            { "kind": "Stage", "name": "PreSub", "params": { "level": 6, "area": 3, "min_stars": 15, "require_ddd_sub": false, "stage_bonus": 1 } },
            { "kind": "Stage", "name": "PostSub", "params": { "level": 6, "area": 3, "min_stars": 16, "require_ddd_sub": true, "stage_bonus": 2 } },
            { "kind": "Stage", "name": "Any", "params": { "level": 6, "area": 3, "min_stars": 16, "stage_bonus": 3 } },
            { "kind": "Stage", "name": "Dup", "params": { "level": 6, "area": 3, "min_stars": 17, "require_ddd_sub": true, "stage_bonus": 4 } }
        ] } }"#;
        let rep = validate_atlas_str("ddd.json", raw);
        let shadowed: Vec<&str> =
            rep.findings.iter().filter(|f| f.code == "stage_shadowed").map(|f| f.path.as_str()).collect();
        // PostSub is disjoint from PreSub; Any is NOT subsumed by PostSub (PostSub requires the sub);
        // Dup IS subsumed by PostSub.
        assert_eq!(shadowed, vec!["Dup"], "{:?}", rep.findings);
    }

    #[test]
    fn act_boss_and_frame_filters_keep_stages_apart() {
        let shadowed = |first: &str, second: &str| {
            let raw = format!(r#"{{ "atlas": {{ "kind": "Root", "children": [
                {{ "kind": "Stage", "name": "A", "params": {{ "level": 24, {first} "stage_bonus": 1 }} }},
                {{ "kind": "Stage", "name": "B", "params": {{ "level": 24, {second} "stage_bonus": 2 }} }}
            ] }} }}"#);
            let rep = validate_atlas_str("s.json", &raw);
            assert!(!rep.findings.iter().any(|f| f.path == "B" && f.code == "stage_overlap") || first != r#""act": 1,"#);
            rep.findings.iter().any(|f| f.code == "stage_shadowed")
        };
        assert!(shadowed("", r#""act": 2,"#), "setup: no filter takes everything");
        assert!(!shadowed(r#""act": 1,"#, r#""act": 2,"#));
        assert!(!shadowed(r#""act": 1,"#, ""));
        assert!(shadowed(r#""act": 1,"#, r#""act": 1,"#));
        assert!(!shadowed(r#""max_boss_hp": 2, "boss_bhv": "bhvWhompKingBoss","#, r#""max_boss_hp": 2, "boss_bhv": "bhvKingBobomb","#));
        assert!(shadowed(r#""max_boss_hp": 2, "boss_bhv": "bhvKingBobomb","#, r#""max_boss_hp": 1, "boss_bhv": "bhvKingBobomb","#));
        assert!(!shadowed(r#""max_frames": 1000,"#, ""));
        assert!(shadowed(r#""max_frames": 1000,"#, r#""max_frames": 900,"#));
    }

    #[test]
    fn protected_directives_that_can_never_run_are_reported() {
        let flagged = |config: &str, params: &str| {
            let raw = format!(r#"{{ "config": {{ {config} }}, "atlas": {{ "kind": "Root", "children": [
                {{ "kind": "Stage", "name": "S", "params": {{ "level": 19, "stage_bonus": 1, {params} }} }} ] }} }}"#);
            let rep = validate_atlas_str("p.json", &raw);
            rep.findings.iter().any(|f| f.code == "protected_directive_disabled")
        };
        let rare = r#""rare_directives": ["Tech::SquishCancel"]"#;
        assert!(!flagged("", rare));
        assert!(flagged(r#""exclude_directives": ["Tech::*"]"#, rare));
        assert!(flagged(r#""directive_weights": {"Tech::SquishCancel": 0.0}"#, rare));
        let off = format!(r#"{rare}, "directive_weights": {{"Tech::*": 0.0}}"#);
        assert!(flagged("", &off));
        assert!(!flagged("", &format!(r#"{off}, "directive_rules": [{{"min_stars": 3, "weights": {{"Tech::SquishCancel": 8.0}}}}]"#)));
        let bound = r#""bound_directives": [{"kind": "WallKick::Climb", "weight": 24.0, "target": {"kind": "Box", "min": [0, 0, 0], "max": [1, 1, 1]}}]"#;
        assert!(!flagged("", bound));
        assert!(flagged("", &format!(r#"{bound}, "directive_weights": {{"WallKick::Climb": 0.0}}"#)));
    }

    #[test]
    fn validate_resolved_tricks_is_a_known_stage_param() {
        let raw = r#"{ "atlas": { "kind": "Root", "children": [
            { "kind": "Stage", "name": "S", "params": { "level": 6, "_resolved_tricks": [], "tricks": [], "auto_tricks": false } }
        ] } }"#;
        let rep = validate_atlas_str("rt.json", raw);
        assert!(!rep.findings.iter().any(|f| f.code == "unknown_stage_param"), "{:?}", rep.findings);
    }

    #[test]
    fn validate_boundary_warnings() {
        let raw = r#"{ "atlas": { "kind": "Root", "boundary": true, "children": [
            { "kind": "Stage", "name": "S", "params": { "level": 6, "boundary": true } }
        ] } }"#;
        let rep = validate_atlas_str("bd.json", raw);
        let codes: Vec<&str> = rep.findings.iter().map(|f| f.code).collect();
        assert!(codes.contains(&"boundary_on_root"), "{:?}", rep.findings);
        assert!(codes.contains(&"unknown_stage_param"), "{:?}", rep.findings);
    }

    #[test]
    fn validate_stitch_mode_and_port_fields() {
        let ok_raw = r#"{ "atlas": { "kind": "Root", "children": [
            {
                "kind": "Stage",
                "name": "Hub",
                "stitch_mode": "hard",
                "port_fields": ["zone", "exit_from_level", "caps", "keys", "gt_mod:64", "rng_seed"],
                "params": { "level": 6, "area": 1 }
            }
        ] } }"#;
        let rep_ok = validate_atlas_str("ok_ports.json", ok_raw);
        assert!(rep_ok.ok, "{:?}", rep_ok.findings);
        assert_eq!(rep_ok.warnings, 0, "{:?}", rep_ok.findings);

        let bad_raw = r#"{ "atlas": { "kind": "Root", "stitch_mode": "hard", "children": [
            {
                "kind": "Stage",
                "name": "BadPort",
                "port_fields": ["zone", "zone", "gt_mod:15"],
                "params": { "level": 6, "stitch_mode": "hard" }
            }
        ] } }"#;
        let rep_bad = validate_atlas_str("bad_ports.json", bad_raw);
        assert!(!rep_bad.ok, "gt_mod:15 must be a validation error");
        let codes: Vec<&str> = rep_bad.findings.iter().map(|f| f.code).collect();
        assert!(codes.contains(&"invalid_port_field"), "{:?}", rep_bad.findings);
        assert!(codes.contains(&"duplicate_port_field"), "{:?}", rep_bad.findings);
        assert!(codes.contains(&"stitch_mode_on_root"), "{:?}", rep_bad.findings);
        assert!(codes.contains(&"unknown_stage_param"), "{:?}", rep_bad.findings);
    }

    #[test]
    fn validate_stage_min_max_coins_disjoint_and_impossible_range() {
        let ok_raw = r#"{ "atlas": { "kind": "Root", "children": [
            { "kind": "Stage", "name": "C0_49", "params": { "level": 22, "min_coins": 0, "max_coins": 49, "stage_bonus": 10 } },
            { "kind": "Stage", "name": "C50_99", "params": { "level": 22, "min_coins": 50, "max_coins": 99, "stage_bonus": 20 } }
        ] } }"#;
        let rep_ok = validate_atlas_str("coins_ok.json", ok_raw);
        assert!(rep_ok.ok, "{:?}", rep_ok.findings);
        assert_eq!(rep_ok.warnings, 0, "{:?}", rep_ok.findings);

        let bad_raw = r#"{ "atlas": { "kind": "Root", "children": [
            { "kind": "Stage", "name": "BadCoins", "params": { "level": 22, "min_coins": 80, "max_coins": 40, "stage_bonus": 10 } }
        ] } }"#;
        let rep_bad = validate_atlas_str("coins_bad.json", bad_raw);
        assert!(!rep_bad.ok, "min_coins > max_coins must fail validation");
        assert!(rep_bad.findings.iter().any(|f| f.code == "stage_impossible_range"));
    }

    #[test]
    fn validate_boss_hp_disjoint_and_max_frames_overlap_warning() {
        // 1. Disjoint min_boss_hp / max_boss_hp sibling Stages validate cleanly with zero errors/warnings!
        let ok_boss = r#"{ "atlas": { "kind": "Root", "children": [
            { "kind": "Stage", "name": "BigBooFight", "params": { "level": 4, "area": 1, "min_stars": 26, "max_stars": 26, "min_boss_hp": 1, "stage_bonus": 100 } },
            { "kind": "Stage", "name": "BigBooClimb", "params": { "level": 4, "area": 1, "min_stars": 26, "max_stars": 26, "max_boss_hp": 0, "stage_bonus": 150 } }
        ] } }"#;
        let rep_ok = validate_atlas_str("boss_ok.json", ok_boss);
        assert!(rep_ok.ok, "{:?}", rep_ok.findings);
        assert_eq!(rep_ok.warnings, 0, "{:?}", rep_ok.findings);

        // 2. Overlapping sibling Stages where Stage 1 relies on `max_frames` MUST emit `stage_max_frames_overlap` WARNING!
        let warn_raw = r#"{ "atlas": { "kind": "Root", "children": [
            { "kind": "Stage", "name": "Phase1", "params": { "level": 4, "area": 1, "min_stars": 26, "max_stars": 26, "max_frames": 30700, "stage_bonus": 100 } },
            { "kind": "Stage", "name": "Phase2", "params": { "level": 4, "area": 1, "min_stars": 26, "max_stars": 27, "stage_bonus": 150 } }
        ] } }"#;
        let rep_warn = validate_atlas_str("max_frames_overlap.json", warn_raw);
        assert!(
            rep_warn.findings.iter().any(|f| f.severity == Severity::Warning && f.code == "stage_max_frames_overlap"),
            "expected stage_max_frames_overlap warning: {:?}",
            rep_warn.findings
        );
    }

    #[test]
    fn validate_stage_min_frames_range_and_probe() {
        // 1. Valid min_frames <= max_frames passes validation with zero errors or warnings!
        let ok_raw = r#"{ "atlas": { "kind": "Root", "children": [
            { "kind": "Stage", "name": "PostTS", "params": { "level": 4, "area": 1, "min_stars": 26, "max_stars": 26, "min_frames": 31162, "max_frames": 31240, "stage_bonus": 150 } }
        ] } }"#;
        let rep_ok = validate_atlas_str("min_frames_ok.json", ok_raw);
        assert!(rep_ok.ok, "{:?}", rep_ok.findings);
        assert_eq!(rep_ok.warnings, 0, "{:?}", rep_ok.findings);

        // 2. min_frames > max_frames MUST emit `stage_impossible_range` error!
        let bad_raw = r#"{ "atlas": { "kind": "Root", "children": [
            { "kind": "Stage", "name": "BadFrames", "params": { "level": 4, "area": 1, "min_frames": 31250, "max_frames": 31200, "stage_bonus": 150 } }
        ] } }"#;
        let rep_bad = validate_atlas_str("min_frames_bad.json", bad_raw);
        assert!(!rep_bad.ok, "min_frames > max_frames must fail validation");
        assert!(
            rep_bad.findings.iter().any(|f| f.severity == Severity::Error && f.code == "stage_impossible_range"),
            "expected stage_impossible_range error: {:?}",
            rep_bad.findings
        );
    }

    #[test]
    fn abc_trials_stage_keys_and_exit_caps() {
        let tree = crate::objective::Tree::load(include_str!("../atlases/abc_trials_0xa.json")).unwrap();
        let mut st = obrrt_core::St {
            level: 9, area: 1, pos: [0., 2000., 0.], health: 0x880,
            action: 0x0100_088c, ..Default::default()
        };
        let initial = tree.key(&st);
        st.pos[0] += 256.;
        assert_ne!(initial, tree.key(&st));
        st.pos[0] = 0.;
        st.pos[1] += 128.;
        assert_ne!(initial, tree.key(&st));
        st.pos[1] = 2000.;
        st.health -= 256;
        assert_ne!(initial, tree.key(&st));
        st.vel[1] = 10.;
        let rising = tree.key(&st);
        st.vel[1] = -10.;
        assert_ne!(rising, tree.key(&st));
        st.pos[1] = 6000.;
        let upper = tree.key(&st);
        st.vel[1] = 10.;
        st.pos[0] += 256.;
        assert_eq!(upper, tree.key(&st));
        for (level, area) in [(16, 1), (26, 1), (6, 1), (6, 3)] {
            st.level = level;
            st.area = area;
            assert_ne!(tree.group(&st), 0);
            assert_eq!(tree.stage_max_frames(&st), Some(0));
        }
    }

    #[test]
    fn abc_trials_bind_all_ascents_and_prioritize_no_a_approaches() {
        let raw = include_str!("../atlases/abc_trials_0xa.json");
        let tree = crate::objective::Tree::load(raw).unwrap();
        let mut st = obrrt_core::St { level: 9, area: 1, ..Default::default() };
        let atlas: serde_json::Value = serde_json::from_str(raw).unwrap();
        let trials = atlas["atlas"]["children"].as_array().unwrap().iter()
            .find(|stage| stage["name"] == "Trials").unwrap();
        for i in 1..=64 {
            let name = format!("Ascent{i:02}");
            let lens = trials["children"].as_array().unwrap().iter()
                .find(|c| c["name"] == name).unwrap();
            let p = &lens["params"];
            for field in ["grid_log2", "yaw_sectors", "speed_step"] {
                assert_eq!(p[field], 0, "{name}");
            }
            let tiers = p["y_tiers"].as_array().unwrap().len() + 1;
            assert!(tiers * p["phase_bins"].as_u64().unwrap_or(1) as usize <= 16);
            assert!(p["bound_directives"].as_array().unwrap().iter()
                .any(|b| b["kind"] == "Inverse::GoTo"), "{name}");
        }
        for kind in ["WallKick::Chain", "Star::Collect", "RedCoin::Next", "Rng::Toggle", "Mission::ReachBox"] {
            assert_eq!(tree.directive_weight(&st, kind), Some(0.), "{kind}");
        }
        let opening = tree.directive_weight(&st, "Inverse::Arc").unwrap();
        st.pos = [-7056., 225., 6199.];
        let key = tree.key(&st);
        let active: Vec<_> = tree.active_bindings(&st, tree.group(&st) as usize, None, &key)
            .map(|b| b.kind.name()).collect();
        for kind in ["Inverse::Arc", "Inverse::SpeedBuild", "Inverse::GoTo"] {
            assert!(active.contains(&kind), "{kind}");
        }
        st.pos[1] = 11000.;
        assert_eq!(tree.directive_weight(&st, "Platform::ApexJump"), Some(0.));
        assert_eq!(tree.directive_weight(&st, "Platform::Board"), Some(10.));
        st.pos[1] = 24000.;
        assert!(tree.directive_weight(&st, "Inverse::Arc").unwrap() < opening);
        assert!(tree.directive_weight(&st, "Shell::Ride").unwrap() > 4.);
    }

    #[test]
    fn validate_wallkick_climb_bound_directive_and_eligibility() {
        use rand::SeedableRng;
        use rand::rngs::SmallRng;
        use std::collections::BTreeMap;
        use std::sync::Arc;

        let raw = r#"{ "atlas": { "kind": "Root", "children": [
            { "kind": "Stage", "name": "BBH_2F_Climb", "params": {
                "level": 4, "area": 1, "stage_bonus": 150,
                "directive_weights": { "WallKick::Climb": 24.0, "Inverse::GoTo": 8.0, "Inverse::Wallkick": 8.0 },
                "bound_directives": [
                    { "kind": "WallKick::Climb", "weight": 24.0, "target": { "kind": "Box", "min": [1480, 819, 1050], "max": [1700, 940, 1300] } },
                    { "kind": "Inverse::Wallkick", "weight": 8.0, "target": { "kind": "Box", "min": [1480, 819, 1050], "max": [1700, 940, 1300] } },
                    { "kind": "Inverse::GoTo", "weight": 8.0, "target": { "kind": "Box", "min": [1480, 819, 1050], "max": [1700, 940, 1300] } }
                ]
            } }
        ] } }"#;
        let rep = validate_atlas_str("wk_bound.json", raw);
        assert!(rep.ok, "WallKick::Climb in bound_directives must validate cleanly: {:?}", rep.findings);

        let tree = crate::objective::Tree::load(raw).unwrap();
        let st = obrrt_core::St {
            level: 4,
            area: 1,
            course: 5,
            action: 0x0400_0440,
            pos: [1186.0, 0.0, 1158.0],
            floor_y: 0.0,
            health: 0x880,
            lives: 4,
            dialog: -1,
            menu_mode: -1,
            ..Default::default()
        };
        let active: Vec<_> = tree
            .active_bindings(&st, 1, None, &tree.key(&st))
            .map(|b| b.kind.name())
            .collect();
        assert_eq!(active, ["WallKick::Climb", "Inverse::Wallkick", "Inverse::GoTo"]);

        // Bind WallKick::Climb directly and verify ga::eligible_with_bindings suppresses
        // unbound Registry WallKick::Climb and preserves strong eligibility alongside Inverse::GoTo!
        let vol = obrrt_core::target::TargetVolume::Box {
            min: [1480.0, 819.0, 1050.0],
            max: [1700.0, 940.0, 1300.0],
        }
        .explicit()
        .unwrap();
        let bound_wk: Arc<dyn obrrt_core::Objective> =
            Arc::new(obrrt_objectives::extra::tech::wallkick::Climb::bound(&st, vol, 24.0).unwrap());
        let mut rng = SmallRng::seed_from_u64(7);
        let cands = crate::ga::eligible_with_bindings(
            &st,
            &mut rng,
            Some(&BTreeMap::new()),
            None,
            Some(&tree),
            None,
            true,
            false,
            false,
            vec![bound_wk],
        );
        let wk_cands: Vec<_> = cands.iter().filter(|(o, _)| o.kind() == "WallKick::Climb").collect();
        assert_eq!(wk_cands.len(), 1, "bound WallKick::Climb must replace unbound Registry WallKick::Climb");
        assert!(wk_cands[0].0.key().contains("bound"));
        assert!(wk_cands[0].1 > 0.0);
    }

    #[test]
    fn validate_warns_on_root_disabled_core_directives_and_hub_rng_lens_without_controllable_only() {
        let bad = r#"{
            "version": "jp",
            "config": {
                "directive_weights": { "Star::Collect": 0.0 }
            },
            "atlas": {
                "kind": "Root",
                "name": "WarnRoot",
                "params": { "exclude_directives": ["Speed::ReachRoute"] },
                "children": [
                    {
                        "kind": "Stage",
                        "name": "HubStage",
                        "params": { "level": 6, "area": 2, "stage_bonus": 100 },
                        "children": [
                            {
                                "kind": "RngLens",
                                "name": "HubRngNoCtrl",
                                "params": { "level": 6, "area": 2, "target_seeds": [38207] }
                            }
                        ]
                    }
                ]
            }
        }"#;
        let rep = validate_atlas_str("warn_checks.json", bad);
        assert!(rep.ok, "warnings should not fail validation: {:?}", rep.findings);
        let codes: Vec<&str> = rep.findings.iter().map(|f| f.code).collect();
        assert_eq!(
            codes.iter().filter(|&&c| c == "root_core_directive_disabled").count(),
            2,
            "expected both config Star::Collect=0.0 and root exclude Speed::ReachRoute warnings: {codes:?}"
        );
        assert!(
            codes.contains(&"hub_rng_lens_not_controllable_only"),
            "expected hub_rng_lens_not_controllable_only warning: {codes:?}"
        );

        // Clean version: Stage-scoped Star::Collect=0.0 + hub RngLens with controllable_only=true -> 0 warnings!
        let clean = r#"{
            "version": "jp",
            "config": {
                "directive_weights": { "Star::Collect": 40.0 }
            },
            "atlas": {
                "kind": "Root",
                "name": "CleanRoot",
                "params": {},
                "children": [
                    {
                        "kind": "Stage",
                        "name": "HubStage",
                        "params": {
                            "level": 6,
                            "area": 2,
                            "stage_bonus": 100,
                            "directive_weights": { "Star::Collect": 0.0 }
                        },
                        "children": [
                            {
                                "kind": "RngLens",
                                "name": "HubRngCtrl",
                                "params": {
                                    "level": 6,
                                    "area": 2,
                                    "target_seeds": [38207],
                                    "controllable_only": true
                                }
                            }
                        ]
                    }
                ]
            }
        }"#;
        let rep_clean = validate_atlas_str("clean_checks.json", clean);
        assert!(rep_clean.ok && rep_clean.warnings == 0, "unexpected findings: {:?}", rep_clean.findings);

        // Wide RngLens (>2000u span) with rng_buckets=128 must warn, while rng_buckets=8 is clean.
        let bloat = r#"{
            "version": "jp",
            "atlas": {
                "kind": "Root",
                "name": "BloatRoot",
                "params": {},
                "children": [{
                    "kind": "Stage",
                    "name": "Course_TTC",
                    "params": { "level": 14, "area": 1, "stage_bonus": 100 },
                    "children": [{
                        "kind": "RngLens",
                        "name": "TTCLowerRng",
                        "params": {
                            "level": 14,
                            "area": 1,
                            "min": [-2400.0, -5500.0, -2400.0],
                            "max": [3000.0, -2500.0, 2800.0],
                            "rng_buckets": 128,
                            "ttc_speed": 2,
                            "controllable_only": true
                        }
                    }]
                }]
            }
        }"#;
        let rep_bloat = validate_atlas_str("bloat.json", bloat);
        assert!(
            rep_bloat.findings.iter().any(|f| f.code == "wide_rng_lens_high_buckets"),
            "expected wide_rng_lens_high_buckets warning: {:?}",
            rep_bloat.findings
        );
        let rep_ok = validate_atlas_str("bloat_fixed.json", &bloat.replace("128", "8"));
        assert!(
            rep_ok.ok && rep_ok.warnings == 0,
            "rng_buckets=8 should produce 0 warnings: {:?}",
            rep_ok.findings
        );

        // In-course RngLens with radius >= 400 (span >= 800u) and rng_buckets * gt_mod = 8*8 = 64 must ALSO warn!
        let jrb_bloat = r#"{
            "version": "jp",
            "atlas": {
                "kind": "Root",
                "name": "JrbRoot",
                "params": {},
                "children": [{
                    "kind": "Stage",
                    "name": "Course_JRB",
                    "params": { "level": 12, "area": 1, "stage_bonus": 100 },
                    "children": [{
                        "kind": "RngLens",
                        "name": "JRBPreBlueSwitchRng",
                        "params": {
                            "level": 12,
                            "area": 1,
                            "center": [0.0, 0.0, 0.0],
                            "radius": 750.0,
                            "rng_buckets": 8,
                            "gt_mod": 8,
                            "controllable_only": true
                        }
                    }]
                }]
            }
        }"#;
        let rep_jrb_bad = validate_atlas_str("jrb_bloat.json", jrb_bloat);
        assert!(
            rep_jrb_bad.findings.iter().any(|f| f.code == "wide_rng_lens_high_buckets"),
            "8x8=64 in-course RngLens (r=750) must warn: {:?}",
            rep_jrb_bad.findings
        );
        let rep_jrb_ok = validate_atlas_str("jrb_ok.json", &jrb_bloat.replace(": 8", ": 4"));
        assert!(
            rep_jrb_ok.ok && rep_jrb_ok.warnings == 0,
            "4x4=16 in-course RngLens should produce 0 warnings: {:?}",
            rep_jrb_ok.findings
        );

        // PhaseLens with fine grid_log2=6 must warn; omitting grid_log2 (default 0) must be clean!
        let pl_bad = r#"{
            "version": "jp",
            "atlas": {
                "kind": "Root",
                "name": "PlRoot",
                "params": {},
                "children": [{
                    "kind": "Stage",
                    "name": "Course_BitS",
                    "params": { "level": 21, "stage_bonus": 90 },
                    "children": [{
                        "kind": "PhaseLens",
                        "name": "BitSFerrisPlats",
                        "params": { "center": [2700, 5150, -1100], "radius": 1000, "grid_log2": 6, "phase_step": 30, "phase_bins": 8 }
                    }]
                }]
            }
        }"#;
        let rep_pl_bad = validate_atlas_str("pl_bad.json", pl_bad);
        assert!(
            rep_pl_bad.findings.iter().any(|f| f.code == "phase_lens_fine_grid"),
            "PhaseLens with grid_log2=6 must warn: {:?}",
            rep_pl_bad.findings
        );
        let rep_pl_ok = validate_atlas_str("pl_ok.json", &pl_bad.replace(r#""grid_log2": 6, "#, ""));
        assert!(
            rep_pl_ok.ok && rep_pl_ok.warnings == 0,
            "PhaseLens without grid_log2 must pass with 0 warnings: {:?}",
            rep_pl_ok.findings
        );

        // TechHyperWalk / TechThiBlj with grid_log2 > 0 or yaw_sectors > 0 must warn;
        // grid_log2=0 & yaw_sectors=0 (or explicit allow_spatial_grid=true) must pass cleanly!
        let tech_bad = r#"{
            "version": "jp",
            "atlas": {
                "kind": "Root",
                "name": "TechRoot",
                "params": {},
                "children": [{
                    "kind": "Stage",
                    "name": "Course_THI_Huge",
                    "params": { "level": 13, "area": 1, "stage_bonus": 90 },
                    "children": [
                        { "kind": "TechHyperWalk", "name": "THIHyperWalk", "params": { "min_speed": 100.0, "speed_step": 150.0, "grid_log2": 9, "yaw_sectors": 8 } },
                        { "kind": "TechThiBlj", "name": "THIBljSites", "params": { "grid_log2": 8 } }
                    ]
                }]
            }
        }"#;
        let rep_tech_bad = validate_atlas_str("tech_bad.json", tech_bad);
        let tech_warns = rep_tech_bad
            .findings
            .iter()
            .filter(|f| f.code == "tech_lens_spatial_bloat")
            .count();
        assert_eq!(
            tech_warns, 2,
            "Both TechHyperWalk(grid_log2=9,yaw=8) and TechThiBlj(grid_log2=8) must warn: {:?}",
            rep_tech_bad.findings
        );
        let tech_ok = tech_bad
            .replace(r#""grid_log2": 9, "yaw_sectors": 8"#, r#""grid_log2": 0, "yaw_sectors": 0"#)
            .replace(r#""grid_log2": 8"#, r#""grid_log2": 0"#);
        let rep_tech_ok = validate_atlas_str("tech_ok.json", &tech_ok);
        assert!(
            rep_tech_ok.ok && rep_tech_ok.warnings == 0,
            "TechHyperWalk & TechThiBlj with grid_log2=0, yaw_sectors=0 must pass with 0 warnings: {:?}",
            rep_tech_ok.findings
        );
        let tech_opt_in = tech_bad.replace(
            r#""grid_log2": 8"#,
            r#""grid_log2": 8, "allow_spatial_grid": true"#,
        );
        let rep_opt_in = validate_atlas_str("tech_opt_in.json", &tech_opt_in);
        assert_eq!(
            rep_opt_in
                .findings
                .iter()
                .filter(|f| f.code == "tech_lens_spatial_bloat")
                .count(),
            1,
            "allow_spatial_grid=true must opt out of tech_lens_spatial_bloat warning: {:?}",
            rep_opt_in.findings
        );

        // Plain `Lens` with fine grid_log2=6 (like pre-v84 WDWPaintingHeight) must warn via `lens_spatial_bloat`;
        // discrete y_tiers with grid_log2=0 & yaw_sectors=0 must pass with 0 warnings!
        let wdw_bad = r#"{
            "version": "jp",
            "atlas": {
                "kind": "Root",
                "name": "WdwRoot",
                "params": {},
                "children": [{
                    "kind": "Stage",
                    "name": "Upstairs_74to118",
                    "params": { "level": 6, "area": 2, "stage_bonus": 90 },
                    "children": [{
                        "kind": "Lens",
                        "name": "WDWPaintingHeight",
                        "params": { "center": [-660, 1612, -143], "radius": 700, "grid_log2": 6, "vspeed_step": 10.0, "yaw_sectors": 4, "actions": [] }
                    }]
                }]
            }
        }"#;
        let rep_wdw_bad = validate_atlas_str("wdw_bad.json", wdw_bad);
        assert!(
            rep_wdw_bad.findings.iter().any(|f| f.code == "lens_spatial_bloat"),
            "Lens with grid_log2=6 must warn via lens_spatial_bloat: {:?}",
            rep_wdw_bad.findings
        );
        let wdw_ok = wdw_bad.replace(r#""grid_log2": 6, "vspeed_step": 10.0, "yaw_sectors": 4"#, r#""grid_log2": 0, "yaw_sectors": 0, "y_tiers": [1730.0, 1930.0]"#);
        let rep_wdw_ok = validate_atlas_str("wdw_ok.json", &wdw_ok);
        assert!(
            rep_wdw_ok.ok && rep_wdw_ok.warnings == 0,
            "Discrete y_tiers Lens with grid_log2=0 must pass with 0 warnings: {:?}",
            rep_wdw_ok.findings
        );
    }

    #[test]
    fn bitfs_pyramid_tilt_validates() {
        let json = r#"{"version":"jp","atlas":{"kind":"Root","name":"Root","params":{},
            "children":[{"kind":"Stage","name":"BitFS","params":{"level":19,"area":1,"stage_bonus":1},
            "children":[{"kind":"BitFSPyramidTilt","name":"Tilt","params":{"slot":84}}]}]}}"#;
        let report = validate_atlas_str("bitfs.json", json);
        assert!(report.ok && report.warnings == 0, "{:?}", report.findings);
    }
}
