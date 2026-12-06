//! Static linter & validator for OSS2 Atlas JSON schemas (`--validate-atlas` /
//! `atlas_audit validate`).
//!
//! Catches the failure modes that silently break search or waste compute:
//! - Invalid JSON syntax or unknown Facet `kind`s (`Tree::load` errors)
//! - Unknown / mistyped Directive names in `directive_weights`, `directive_rules`,
//!   or `exclude_directives` (with nearest-prefix typo suggestions)
//! - `Stage` nodes missing `level`, with impossible `min_* > max_*` ranges, or
//!   shadowed (unreachable) by an earlier sibling `Stage`
//! - Mixed explicit/implicit `stage_bonus` (which causes legacy 16-star bonus
//!   heuristics to fire on unannotated stages) or duplicate facet names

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
    pub facet_count: usize,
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
            "Version: {} | Facets: {} | Stages: {} | Objects: {} | Errors: {} | Warnings: {}",
            self.version.as_deref().unwrap_or("us (default)"),
            self.facet_count,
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
    "BbhEntrance",
    "BigBoo",
    "BigBully",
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
    "Star",
    "StarDoor",
    "SunSpot",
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
    "require_ddd_sub",
    "grid_log2",
    "y_grid_log2",
    "key_vy_sign",
    "key_yaw_quad",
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
    "bound_directives",
    "directive_weights",
    "directive_rules",
    "route_share",
    "stage_bonus",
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
];

#[derive(Debug, Clone)]
struct StageFilter {
    name: String,
    level: u16,
    area: Option<u8>,
    min_stars: i16,
    max_stars: i16,
    min_keys: u8,
    max_keys: u8,
    /// `None` = don't care; `Some(b)` = DDD sub star (course_stars[8] bit 0) must equal `b`.
    require_ddd_sub: Option<bool>,
}

impl StageFilter {
    /// True if every `(level, area, stars, keys)` matched by `other` is ALREADY
    /// matched by `self` (so `other` is completely shadowed if it comes later).
    fn subsumes(&self, other: &StageFilter) -> bool {
        if self.level != other.level {
            return false;
        }
        if let Some(a) = self.area {
            if other.area != Some(a) {
                return false;
            }
        }
        if let Some(r) = self.require_ddd_sub {
            if other.require_ddd_sub != Some(r) {
                return false;
            }
        }
        self.min_stars <= other.min_stars
            && self.max_stars >= other.max_stars
            && self.min_keys <= other.min_keys
            && self.max_keys >= other.max_keys
    }
}

/// Collects the `name` of every facet node (object with a `kind`) written in the atlas JSON.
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

fn walk_directives(node: &Value, path: &str, findings: &mut Vec<Finding>) {
    if let Some(p) = node.get("params").and_then(Value::as_object) {
        if let Some(raw) = p.get("bound_directives")
            && let Err(e) = objective_scattershot::objective::parse_bindings(raw) {
            findings.push(Finding { severity: Severity::Error, code: "invalid_bound_directive",
                path: format!("{path}.params.bound_directives"), message: e.to_string(),
                hint: "Supply an array of {kind, target, weight} bindings. Movement bindings may include an explicit next_target.".into() });
        }
        if let Some(dw) = p.get("directive_weights").and_then(Value::as_object) {
            check_weights_map(dw, &format!("{path}.params.directive_weights"), findings);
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
                        path: rpath,
                        message: format!("directive rule has min_coins={lo} > max_coins={hi}"),
                        hint: "Ensure min_coins <= max_coins so the rule can fire.".into(),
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
        }
        if let Some(ex) = cfg.get("exclude_directives").and_then(Value::as_array) {
            for (i, v) in ex.iter().enumerate() {
                if let Some(s) = v.as_str() {
                    check_directive_pattern(s, &format!("config.exclude_directives[{i}]"), &mut findings);
                }
            }
        }
    }
    let root_val = val.get("atlas").unwrap_or(&val);
    let root_label = root_val.get("name").and_then(Value::as_str).unwrap_or("atlas");
    walk_directives(root_val, root_label, &mut findings);

    let tree = match Tree::load(raw) {
        Ok(t) => t,
        Err(e) => {
            findings.push(Finding {
                severity: Severity::Error,
                code: "tree_load",
                path: atlas_path.to_string(),
                message: format!("failed to build Atlas tree: {e}"),
                hint: "Check facet `kind` spelling (Root, Stage, Lens, PhaseLens, RngLens, HolpLens, Side, Busy, Boss, ClockHand, CapState, ObjectCount, BlueSwitchFacet, MoneybagDupeFacet, CorkBoxDupeFacet, CloneHoldFacet, Tech*, ...) and parameter types.".into(),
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

    // Duplicate facet names check. Only names AUTHORED in the JSON are checked:
    // `Tree::load` auto-attaches trick-pool facets per Stage (deduped by name within
    // each Stage), so the same trick facet legitimately appears under several Stages.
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
                    message: format!("duplicate facet name `{n}`"),
                    hint: "Give every Facet a unique `name` so `atlas_audit` and viewer logs are unambiguous.".into(),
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
                    message: "Root facet marked `boundary: true` includes global stars/pos in BoundaryKey".into(),
                    hint: "Remove `boundary: true` from Root; `Stage` entries and `stitch`-enabled facets are included automatically.".into(),
                });
            } else if inst.fields.is_empty() {
                findings.push(Finding {
                    severity: Severity::Warning,
                    code: "boundary_empty_fields",
                    path: label.clone(),
                    message: format!("facet `{}` marked `boundary: true` emits zero key fields", inst.kind),
                    hint: "Only mark facets that write key fields (e.g. RngLens, Stage, Side, CapState) as `boundary: true`.".into(),
                });
            }
        }
        if let Some(sm) = inst.stitch_mode_explicit {
            if inst.kind == "Root" {
                findings.push(Finding {
                    severity: Severity::Warning,
                    code: "stitch_mode_on_root",
                    path: label.clone(),
                    message: "Root facet declares explicit `stitch_mode`".into(),
                    hint: "Declare `stitch_mode` on `Stage` (`\"hard\"`) or mid-course choke facets like `RngLens` (`\"soft\"`), not `Root`.".into(),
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
    }

    // Inspect all Stage nodes: missing level, impossible bounds, shadowing, stage_bonus consistency, and self-match.
    let mut stages: Vec<StageFilter> = Vec::new();
    let mut with_bonus = 0usize;
    let mut without_bonus = Vec::new();
    let mut bonus_by_level: BTreeMap<(u16, Option<u8>), Vec<(String, Option<i32>)>> = BTreeMap::new();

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
                        format!("`{k}` is a top-level facet field (sibling of `kind`/`params`), not inside `params` — move `\"{k}\"` up one level.")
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
        let min_stars = p.get("min_stars").and_then(Value::as_i64).unwrap_or(0) as i16;
        let max_stars = p.get("max_stars").and_then(Value::as_i64).unwrap_or(120) as i16;
        let min_keys = p.get("min_keys").and_then(Value::as_u64).unwrap_or(0) as u8;
        let max_keys = p.get("max_keys").and_then(Value::as_u64).unwrap_or(2) as u8;
        let require_ddd_sub = p.get("require_ddd_sub").and_then(Value::as_bool);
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
        bonus_by_level.entry((level, area)).or_default().push((name.clone(), stage_bonus));

        let sf = StageFilter {
            name: name.clone(),
            level,
            area,
            min_stars,
            max_stars,
            min_keys,
            max_keys,
            require_ddd_sub,
        };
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
                    "Move `{name}` BEFORE `{}` in `atlas.children`, or narrow `{}`'s star/key/area filter so the two stages are disjoint.",
                    prev.name, prev.name
                ),
            });
        } else if min_stars <= max_stars && min_keys <= max_keys {
            // Probe Tree::group() with a synthetic state at the stage's lower bound.
            let mut probe = St::default();
            probe.level = level;
            probe.area = area.unwrap_or(1);
            probe.stars = min_stars;
            probe.keys = min_keys;
            if require_ddd_sub == Some(true) {
                probe.course_stars[8] |= 1;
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
            hint: "Declare explicit `stage_bonus` on EVERY Stage in a declarative atlas so legacy 16-star bonus rules never fire unexpectedly.".into(),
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
    facet_count: usize,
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
        facet_count,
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
}
