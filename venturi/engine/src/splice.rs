//! Unified **Bucket-as-DAG-Node** Atlas extensions (v116, purely additive).
//!
//! Any Atlas JSON may declare, next to the existing `version` / `config` /
//! `atlas` keys:
//!
//! ```json
//! {
//!   "version": "us",
//!   "cache": {
//!     "remote": "gdrive:sm64_rclone/hashmaps",
//!     "dag_index": "runs/gpu_gates/dag_us.sqlite",
//!     "pack_dir": "runs/gpu_gates/packs/us",
//!     "gpu_sidecar": "127.0.0.1:18099"
//!   },
//!   "route_graph": { "path": "routes/star120_us.json" },
//!   "atlas": { "kind": "Root", "children": [
//!     { "kind": "Stage", "name": "Course_SL", "params": {
//!         "level": 10, "area": 1,
//!         "splice": "absorb",
//!         "portal": { "visit_id": "V081", "local_clock": true, "gt_period": 64,
//!                     "zero_drift_modes": ["snow_cam", "walkdust"] } } }
//!   ] }
//! }
//! ```
//!
//! - `cache` ([`CacheSpec`]): where this atlas' buckets live outside the process
//!   (Drive remote, Replay-DAG sqlite index, per-visit `.pack` dir, GPU sidecar).
//! - `route_graph` ([`RouteGraphRef`]): a path (`"x.json"` or `{"path": "x.json"}`)
//!   to, or an inline, [`RouteGraphSpec`].
//! - per-`Stage` `splice` ([`SpliceMode`]): how a segment found in this Stage is
//!   joined to its downstream bucket: `"prefix"` (replace the prefix and replay
//!   the suffix verbatim), `"absorb"` (Class-C: absorb the `gt`/RNG delta
//!   in-place with a zero-drift perturbation) or `"exact"` (the full boundary
//!   key must match bit-for-bit).
//! - per-`Stage` `portal` ([`PortalSpec`]): the Replay-DAG node this Stage is
//!   (`visit_id`), whether its lenses run on the visit-local clock
//!   (`local_clock`), the true `global_timer` period of the visit (`gt_period`,
//!   one of `1|2|4|8|16|32|64`) and the zero-drift RNG dial modes allowed in it
//!   (`zero_drift_modes`: `snow_cam`, `walkdust`, `stick1`, `wiggle2`, `btn`).
//!
//! `splice` / `portal` are canonically written inside the Stage's `params`
//! (`Spec.params` is an opaque `Value`, so they survive a `Spec` round trip);
//! the node level (sibling of `kind` / `params`) is accepted as an alias.
//!
//! Every field is optional and `#[serde(default)]`: `Tree::load`, the `Stage`
//! params struct and `AtlasFile` are all unknown-key tolerant, so an atlas
//! without these keys loads exactly as before and one with them builds the
//! identical lens tree. [`AtlasExt::load`] reads them; [`check_atlas_ext`]
//! (called by `validate::validate_atlas_str`) lints them.

use anyhow::{Context, Result};
use serde::{Deserialize, Serialize};
use serde_json::Value;

use crate::route_graph::RouteGraphSpec;
use crate::validate::{Finding, Severity};

/// Valid `portal.gt_period` values (`global_timer` moduli, powers of two up to 64).
pub const GT_PERIODS: [u8; 7] = [1, 2, 4, 8, 16, 32, 64];
/// Valid `splice` mode names.
pub const SPLICE_MODES: [&str; 3] = ["prefix", "absorb", "exact"];
/// Valid `portal.zero_drift_modes` names.
pub const ZERO_DRIFT_MODES: [&str; 5] = ["snow_cam", "walkdust", "stick1", "wiggle2", "btn"];

/// How a segment found in a `Stage` is joined to its downstream bucket.
#[derive(Clone, Copy, Debug, PartialEq, Eq, Hash, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum SpliceMode {
    /// Replace the prefix, replay the downstream suffix verbatim.
    Prefix,
    /// Absorb the `gt` / RNG delta in-place (Class-C absorber, zero-drift dial).
    Absorb,
    /// The full boundary key must match exactly.
    Exact,
}

/// A zero-drift RNG dial mode (position-preserving perturbation family).
#[derive(Clone, Copy, Debug, PartialEq, Eq, Hash, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum ZeroDriftMode {
    /// 1f `C`/`R`/`L` camera taps in snow courses (`envfx_snow.c`), `cf & 4` kept.
    SnowCam,
    /// Exact-yaw stick magnitude toggle across the walk-dust threshold.
    Walkdust,
    /// 1f `+-1..+-8` stick micro-nudge.
    Stick1,
    /// 2f zero-net-impulse stick wiggle.
    Wiggle2,
    /// 1f `A`/`B`/`Z` tap.
    Btn,
}

/// The Replay-DAG node a `Stage` stands for.
#[derive(Clone, Debug, Default, PartialEq, Eq, Serialize, Deserialize)]
pub struct PortalSpec {
    /// Replay-DAG visit id (`"V081"`).
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub visit_id: Option<String>,
    /// Lenses of this Stage run on the visit-local clock (frames since entry).
    #[serde(default, skip_serializing_if = "std::ops::Not::not")]
    pub local_clock: bool,
    /// True `global_timer` period of the visit (`1|2|4|8|16|32|64`).
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub gt_period: Option<u8>,
    /// Zero-drift RNG dial modes allowed in this visit.
    #[serde(default, skip_serializing_if = "Vec::is_empty")]
    pub zero_drift_modes: Vec<ZeroDriftMode>,
}

impl PortalSpec {
    /// `gt_period` is unset or one of [`GT_PERIODS`].
    pub fn gt_period_valid(&self) -> bool {
        self.gt_period.is_none_or(|p| GT_PERIODS.contains(&p))
    }
}

/// Where an atlas' buckets live outside the process.
#[derive(Clone, Debug, Default, PartialEq, Eq, Serialize, Deserialize)]
pub struct CacheSpec {
    /// rclone remote (`gdrive:sm64_rclone/hashmaps`).
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub remote: Option<String>,
    /// Full-Game Replay DAG sqlite (`runs/gpu_gates/dag_us.sqlite`).
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub dag_index: Option<String>,
    /// Per-visit `.pack` chunk directory.
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub pack_dir: Option<String>,
    /// GPU sidecar address (`127.0.0.1:18099`).
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub gpu_sidecar: Option<String>,
}

/// Top-level `route_graph`: a path to, or an inline, [`RouteGraphSpec`].
#[derive(Clone, Debug, Serialize, Deserialize)]
#[serde(untagged)]
pub enum RouteGraphRef {
    /// `"route_graph": "routes/star120_us.json"`.
    Path(String),
    /// `"route_graph": {"path": "routes/star120_us.json"}`.
    File { path: String },
    /// `"route_graph": { "name": ..., "goal": ..., "floors": [...] }`.
    Inline(Box<RouteGraphSpec>),
}

impl PartialEq for RouteGraphRef {
    fn eq(&self, other: &Self) -> bool {
        // `RouteGraphSpec` has no `PartialEq`: compare the canonical JSON.
        serde_json::to_value(self).ok() == serde_json::to_value(other).ok()
    }
}

impl RouteGraphRef {
    /// The referenced file, if this is not an inline spec.
    pub fn path(&self) -> Option<&str> {
        match self {
            RouteGraphRef::Path(p) | RouteGraphRef::File { path: p } => Some(p),
            RouteGraphRef::Inline(_) => None,
        }
    }

    /// The spec: inline, or loaded from the path (relative to `atlas_dir`).
    pub fn resolve(&self, atlas_dir: &std::path::Path) -> Result<RouteGraphSpec> {
        match self {
            RouteGraphRef::Inline(s) => Ok((**s).clone()),
            RouteGraphRef::Path(p) | RouteGraphRef::File { path: p } => {
                let p = std::path::Path::new(p);
                let full = if p.is_absolute() { p.to_path_buf() } else { atlas_dir.join(p) };
                RouteGraphSpec::from_json_file(&full)
            }
        }
    }
}

/// The `splice` / `portal` pair of one `Stage`.
#[derive(Clone, Debug, Default, PartialEq, Eq, Serialize, Deserialize)]
pub struct StageSplice {
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub splice: Option<SpliceMode>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub portal: Option<PortalSpec>,
}

impl StageSplice {
    pub fn is_empty(&self) -> bool {
        self.splice.is_none() && self.portal.is_none()
    }
}

/// Every Bucket-as-DAG-Node extension an atlas declares (all optional).
#[derive(Clone, Debug, Default, PartialEq, Serialize, Deserialize)]
pub struct AtlasExt {
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub cache: Option<CacheSpec>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub route_graph: Option<RouteGraphRef>,
    /// `(Stage name, splice/portal)` in atlas pre-order; only Stages that
    /// declare at least one of the two.
    #[serde(default, skip_serializing_if = "Vec::is_empty")]
    pub stages: Vec<(String, StageSplice)>,
}

/// `splice` / `portal` raw values of a node: `params.<k>` first, node-level alias second.
fn node_field<'a>(node: &'a Value, k: &str) -> Option<&'a Value> {
    node.get("params").and_then(|p| p.get(k)).or_else(|| node.get(k)).filter(|v| !v.is_null())
}

fn walk_stages<'a>(node: &'a Value, out: &mut Vec<&'a Value>) {
    out.push(node);
    if let Some(ch) = node.get("children").and_then(Value::as_array) {
        for c in ch {
            walk_stages(c, out);
        }
    }
}

fn node_label(node: &Value, i: usize) -> String {
    node.get("name").and_then(Value::as_str).map_or_else(|| format!("node#{i}"), str::to_string)
}

impl AtlasExt {
    /// Read the extensions of an atlas JSON (split `{"atlas": ...}` file or a bare root node).
    pub fn load(json: &str) -> Result<AtlasExt> {
        let raw: Value = serde_json::from_str(json).context("parsing atlas JSON")?;
        Self::from_value(&raw)
    }

    pub fn from_value(raw: &Value) -> Result<AtlasExt> {
        let get = |k: &str| raw.get(k).filter(|v| !v.is_null());
        let cache = get("cache").map(|v| serde_json::from_value(v.clone()).context("cache")).transpose()?;
        let route_graph =
            get("route_graph").map(|v| serde_json::from_value(v.clone()).context("route_graph")).transpose()?;
        let mut nodes = Vec::new();
        walk_stages(raw.get("atlas").unwrap_or(raw), &mut nodes);
        let mut stages = Vec::new();
        for (i, n) in nodes.iter().enumerate() {
            if n.get("kind").and_then(Value::as_str) != Some("Stage") {
                continue;
            }
            let name = node_label(n, i);
            let s = StageSplice {
                splice: node_field(n, "splice")
                    .map(|v| serde_json::from_value(v.clone()).with_context(|| format!("{name}.splice")))
                    .transpose()?,
                portal: node_field(n, "portal")
                    .map(|v| serde_json::from_value(v.clone()).with_context(|| format!("{name}.portal")))
                    .transpose()?,
            };
            if let Some(p) = &s.portal
                && !p.gt_period_valid()
            {
                anyhow::bail!("{name}.portal.gt_period: {:?} is not one of {GT_PERIODS:?}", p.gt_period);
            }
            if !s.is_empty() {
                stages.push((name, s));
            }
        }
        Ok(AtlasExt { cache, route_graph, stages })
    }

    pub fn is_empty(&self) -> bool {
        self.cache.is_none() && self.route_graph.is_none() && self.stages.is_empty()
    }

    /// The `splice` / `portal` of the Stage called `name`.
    pub fn stage(&self, name: &str) -> Option<&StageSplice> {
        self.stages.iter().find(|(n, _)| n == name).map(|(_, s)| s)
    }

    /// The Stage that is the Replay-DAG node `visit_id`.
    pub fn stage_for_visit(&self, visit_id: &str) -> Option<(&str, &StageSplice)> {
        self.stages
            .iter()
            .find(|(_, s)| s.portal.as_ref().is_some_and(|p| p.visit_id.as_deref() == Some(visit_id)))
            .map(|(n, s)| (n.as_str(), s))
    }
}

fn err(code: &'static str, path: String, message: String, hint: &str) -> Finding {
    Finding { severity: Severity::Error, code, path, message, hint: hint.to_string() }
}

fn warn(code: &'static str, path: String, message: String, hint: &str) -> Finding {
    Finding { severity: Severity::Warning, code, path, message, hint: hint.to_string() }
}

/// Lint the `cache` / `route_graph` / `splice` / `portal` keys of a raw atlas
/// `Value` (the whole file, not only its `atlas` node). Atlases that declare
/// none of them produce no finding.
pub fn check_atlas_ext(val: &Value, findings: &mut Vec<Finding>) {
    if let Some(c) = val.get("cache").filter(|v| !v.is_null()) {
        match c.as_object() {
            None => findings.push(err(
                "invalid_cache",
                "cache".into(),
                "`cache` must be an object".into(),
                "Use `\"cache\": {\"remote\": ..., \"dag_index\": ..., \"pack_dir\": ..., \"gpu_sidecar\": ...}` (all optional strings).",
            )),
            Some(o) => {
                for (k, v) in o {
                    if !matches!(k.as_str(), "remote" | "dag_index" | "pack_dir" | "gpu_sidecar") {
                        findings.push(warn(
                            "unknown_cache_key",
                            format!("cache.{k}"),
                            format!("unknown `cache` key `{k}`"),
                            "Known keys: `remote`, `dag_index`, `pack_dir`, `gpu_sidecar`.",
                        ));
                    } else if !(v.is_string() || v.is_null()) {
                        findings.push(err(
                            "invalid_cache",
                            format!("cache.{k}"),
                            format!("`cache.{k}` must be a string"),
                            "Every `cache` field is an optional string (path, rclone remote or host:port).",
                        ));
                    }
                }
            }
        }
    }
    if let Some(rg) = val.get("route_graph").filter(|v| !v.is_null()) {
        let path_only = rg.as_object().is_some_and(|o| o.len() == 1 && o.get("path").is_some_and(Value::is_string));
        if !(rg.is_string() || path_only)
            && let Err(e) = serde_json::from_value::<RouteGraphSpec>(rg.clone())
        {
            findings.push(err(
                "invalid_route_graph",
                "route_graph".into(),
                format!("`route_graph` is neither a path nor a RouteGraphSpec: {e}"),
                "Use `\"route_graph\": \"file.json\"`, `{\"path\": \"file.json\"}` or an inline RouteGraphSpec (`name`, `goal`, `floors`).",
            ));
        }
    }
    let mut nodes = Vec::new();
    walk_stages(val.get("atlas").unwrap_or(val), &mut nodes);
    for (i, n) in nodes.iter().enumerate() {
        let name = node_label(n, i);
        let is_stage = n.get("kind").and_then(Value::as_str) == Some("Stage");
        for k in ["splice", "portal"] {
            let (in_params, at_node) =
                (n.get("params").and_then(|p| p.get(k)).is_some(), n.get(k).is_some());
            if !(in_params || at_node) {
                continue;
            }
            if !is_stage {
                findings.push(warn(
                    "splice_non_stage",
                    format!("{name}.{k}"),
                    format!("`{k}` is only read on `Stage` nodes"),
                    "Move it into the owning Stage's `params` (a Stage is the bucket / DAG node).",
                ));
            } else if in_params && at_node {
                findings.push(warn(
                    "splice_duplicate",
                    format!("{name}.{k}"),
                    format!("`{k}` is declared both in `params` and at node level (`params.{k}` wins)"),
                    "Keep only `params.<key>`.",
                ));
            }
        }
        if !is_stage {
            continue;
        }
        if let Some(s) = node_field(n, "splice")
            && serde_json::from_value::<SpliceMode>(s.clone()).is_err()
        {
            findings.push(err(
                "invalid_splice",
                format!("{name}.params.splice"),
                format!("invalid `splice` mode {s}"),
                "Use one of `\"prefix\"`, `\"absorb\"`, `\"exact\"`.",
            ));
        }
        let Some(p) = node_field(n, "portal") else { continue };
        let Some(po) = p.as_object() else {
            findings.push(err(
                "invalid_portal",
                format!("{name}.params.portal"),
                "`portal` must be an object".into(),
                "Use `{\"visit_id\": \"V081\", \"local_clock\": true, \"gt_period\": 64, \"zero_drift_modes\": [\"snow_cam\"]}`.",
            ));
            continue;
        };
        for (k, v) in po {
            let path = format!("{name}.params.portal.{k}");
            match k.as_str() {
                "visit_id" if !(v.is_string() || v.is_null()) => findings.push(err(
                    "invalid_portal",
                    path,
                    "`visit_id` must be a string".into(),
                    "Use the Replay-DAG visit id, e.g. `\"V081\"` (`venturi_cli.py status --visit`).",
                )),
                "local_clock" if !v.is_boolean() => findings.push(err(
                    "invalid_portal",
                    path,
                    "`local_clock` must be a boolean".into(),
                    "`true`: lenses run on the visit-local clock; `false` (default): global timer.",
                )),
                "gt_period" if !v.is_null() => {
                    if !v.as_u64().is_some_and(|g| g <= 64 && GT_PERIODS.contains(&(g as u8))) {
                        findings.push(err(
                            "invalid_gt_period",
                            path,
                            format!("invalid `gt_period` {v}"),
                            "`gt_period` must be one of 1, 2, 4, 8, 16, 32, 64 (the visit's true `global_timer` modulus).",
                        ));
                    }
                }
                "zero_drift_modes" => match v.as_array() {
                    None => findings.push(err(
                        "invalid_zero_drift_mode",
                        path,
                        "`zero_drift_modes` must be an array".into(),
                        "Use a list of `snow_cam`, `walkdust`, `stick1`, `wiggle2`, `btn`.",
                    )),
                    Some(a) => {
                        for (j, m) in a.iter().enumerate() {
                            if !m.as_str().is_some_and(|s| ZERO_DRIFT_MODES.contains(&s)) {
                                findings.push(err(
                                    "invalid_zero_drift_mode",
                                    format!("{path}[{j}]"),
                                    format!("unknown zero-drift mode {m}"),
                                    "Use one of `snow_cam`, `walkdust`, `stick1`, `wiggle2`, `btn`.",
                                ));
                            }
                        }
                    }
                },
                "visit_id" | "local_clock" | "gt_period" => {}
                _ => findings.push(warn(
                    "unknown_portal_key",
                    path,
                    format!("unknown `portal` key `{k}`"),
                    "Known keys: `visit_id`, `local_clock`, `gt_period`, `zero_drift_modes`.",
                )),
            }
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::objective::Tree;
    use crate::validate::{validate_atlas_file, validate_atlas_str};

    const EXT_CODES: [&str; 10] = [
        "invalid_cache",
        "unknown_cache_key",
        "invalid_route_graph",
        "splice_non_stage",
        "splice_duplicate",
        "invalid_splice",
        "invalid_portal",
        "invalid_gt_period",
        "invalid_zero_drift_mode",
        "unknown_portal_key",
    ];

    fn ext_findings(raw: &str) -> Vec<(&'static str, String)> {
        validate_atlas_str("t.json", raw)
            .findings
            .iter()
            .filter(|f| EXT_CODES.contains(&f.code) || f.code == "unknown_stage_param" || f.code == "tree_load")
            .map(|f| (f.code, f.path.clone()))
            .collect()
    }

    const FULL: &str = r#"{
      "version": "us",
      "cache": { "remote": "gdrive:sm64_rclone/hashmaps", "dag_index": "runs/gpu_gates/dag_us.sqlite",
                 "pack_dir": "runs/gpu_gates/packs/us", "gpu_sidecar": "127.0.0.1:18099" },
      "route_graph": { "name": "mini", "goal": { "mode": "star_count", "target_stars": 16 } },
      "atlas": { "kind": "Root", "children": [
        { "kind": "Stage", "name": "Course_SL", "params": { "level": 10, "area": 1, "stage_bonus": 1,
            "splice": "absorb",
            "portal": { "visit_id": "V081", "local_clock": true, "gt_period": 64,
                        "zero_drift_modes": ["snow_cam", "walkdust", "stick1", "wiggle2", "btn"] } } },
        { "kind": "Stage", "name": "Course_LLL", "params": { "level": 22, "area": 1, "stage_bonus": 2,
            "splice": "exact", "portal": { "gt_period": 8 } } },
        { "kind": "Stage", "name": "Course_HMC", "splice": "prefix",
          "params": { "level": 7, "area": 1, "stage_bonus": 3 } },
        { "kind": "Stage", "name": "Plain", "params": { "level": 9, "area": 1, "stage_bonus": 4 } }
      ] }
    }"#;

    /// (a) The shipped 120-star atlases declare none of the new keys: they load,
    /// validate with zero findings from the new checks, and `AtlasExt` is empty.
    #[test]
    fn splice_schema_shipped_atlases_unchanged_and_default_to_none() {
        for rom in ["us", "jp"] {
            let path = format!("{}/atlases/star120_{rom}.json", env!("CARGO_MANIFEST_DIR"));
            let raw = std::fs::read_to_string(&path).unwrap();
            let ext = AtlasExt::load(&raw).unwrap();
            assert!(ext.is_empty(), "{rom}: {ext:?}");
            assert_eq!((ext.cache.clone(), ext.route_graph.clone(), ext.stages.len()), (None, None, 0), "{rom}");
            assert!(ext.stage("Course_SL").is_none(), "{rom}");
            let rep = validate_atlas_file(&path).unwrap();
            assert_eq!(rep.errors, 0, "{rom}: {:?}", rep.findings);
            let new: Vec<_> = rep.findings.iter().filter(|f| EXT_CODES.contains(&f.code)).collect();
            assert!(new.is_empty(), "{rom}: {new:?}");
        }
    }

    /// (a') Adding the new keys never changes the lens tree an atlas builds.
    #[test]
    fn splice_schema_keys_do_not_change_the_tree() {
        let mut v: Value = serde_json::from_str(FULL).unwrap();
        let with = Tree::load(FULL).unwrap();
        let o = v.as_object_mut().unwrap();
        o.remove("cache");
        o.remove("route_graph");
        for st in v["atlas"]["children"].as_array_mut().unwrap() {
            st.as_object_mut().unwrap().remove("splice");
            let p = st["params"].as_object_mut().unwrap();
            p.remove("splice");
            p.remove("portal");
        }
        let stripped = serde_json::to_string(&v).unwrap();
        assert!(AtlasExt::load(&stripped).unwrap().is_empty());
        let without = Tree::load(&stripped).unwrap();
        let shape = |t: &Tree| {
            (
                t.insts.iter().map(|i| (i.id, i.kind.clone(), i.name.clone())).collect::<Vec<_>>(),
                t.groups.clone(),
                t.version.clone(),
                t.objects,
            )
        };
        assert_eq!(shape(&with), shape(&without));
        let st = crate::testutil::st([0.0, 0.0, 0.0], 0.0, 10, 1, 2);
        assert_eq!(with.key(&st), without.key(&st));
        assert_eq!(with.group(&st), without.group(&st));
    }

    /// (b) An atlas with every new field parses, validates clean and round-trips.
    #[test]
    fn splice_schema_all_fields_validate_and_round_trip() {
        assert_eq!(ext_findings(FULL), vec![], "new fields must lint clean");
        let rep = validate_atlas_str("full.json", FULL);
        assert_eq!(rep.errors, 0, "{:?}", rep.findings);
        assert_eq!(rep.stage_count, 4);

        let ext = AtlasExt::load(FULL).unwrap();
        let cache = ext.cache.as_ref().unwrap();
        assert_eq!(cache.remote.as_deref(), Some("gdrive:sm64_rclone/hashmaps"));
        assert_eq!(cache.dag_index.as_deref(), Some("runs/gpu_gates/dag_us.sqlite"));
        assert_eq!(cache.pack_dir.as_deref(), Some("runs/gpu_gates/packs/us"));
        assert_eq!(cache.gpu_sidecar.as_deref(), Some("127.0.0.1:18099"));
        let Some(RouteGraphRef::Inline(rg)) = &ext.route_graph else { panic!("{:?}", ext.route_graph) };
        assert_eq!(rg.name, "mini");
        assert_eq!(ext.route_graph.as_ref().unwrap().resolve(std::path::Path::new(".")).unwrap().name, "mini");

        assert_eq!(ext.stages.len(), 3, "Plain declares nothing");
        let sl = ext.stage("Course_SL").unwrap();
        assert_eq!(sl.splice, Some(SpliceMode::Absorb));
        let p = sl.portal.as_ref().unwrap();
        assert_eq!((p.visit_id.as_deref(), p.local_clock, p.gt_period), (Some("V081"), true, Some(64)));
        assert_eq!(
            p.zero_drift_modes,
            vec![
                ZeroDriftMode::SnowCam,
                ZeroDriftMode::Walkdust,
                ZeroDriftMode::Stick1,
                ZeroDriftMode::Wiggle2,
                ZeroDriftMode::Btn
            ]
        );
        assert_eq!(ext.stage_for_visit("V081").unwrap().0, "Course_SL");
        let lll = ext.stage("Course_LLL").unwrap();
        assert_eq!((lll.splice, lll.portal.as_ref().unwrap().gt_period), (Some(SpliceMode::Exact), Some(8)));
        assert!(!lll.portal.as_ref().unwrap().local_clock);
        // Node-level alias.
        assert_eq!(ext.stage("Course_HMC").unwrap().splice, Some(SpliceMode::Prefix));
        assert!(ext.stage("Plain").is_none());

        // parse -> serialize -> parse is the identity, for the whole extension...
        let json = serde_json::to_string(&ext).unwrap();
        let back: AtlasExt = serde_json::from_str(&json).unwrap();
        assert_eq!(back, ext);
        assert_eq!(serde_json::to_string(&back).unwrap(), json);
        // ...for each part, and unset fields are not serialized.
        for (_, s) in &ext.stages {
            let j = serde_json::to_value(s).unwrap();
            assert_eq!(&serde_json::from_value::<StageSplice>(j).unwrap(), s);
        }
        assert_eq!(serde_json::to_string(&StageSplice::default()).unwrap(), "{}");
        assert_eq!(serde_json::to_string(&PortalSpec::default()).unwrap(), "{}");
        assert_eq!(serde_json::to_string(&CacheSpec::default()).unwrap(), "{}");
        assert_eq!(serde_json::to_string(&AtlasExt::default()).unwrap(), "{}");
        assert_eq!(serde_json::from_str::<AtlasExt>("{}").unwrap(), AtlasExt::default());

        // `params.splice` / `params.portal` survive a `Spec` round trip.
        let v: Value = serde_json::from_str(FULL).unwrap();
        let spec: crate::objective::Spec = serde_json::from_value(v["atlas"].clone()).unwrap();
        let again = serde_json::to_value(&spec).unwrap();
        assert_eq!(again["children"][0]["params"]["splice"], serde_json::json!("absorb"));
        assert_eq!(again["children"][0]["params"]["portal"], v["atlas"]["children"][0]["params"]["portal"]);

        // Path forms of `route_graph`.
        for rg in [r#""routes/x.json""#, r#"{"path": "routes/x.json"}"#] {
            let raw = format!(r#"{{"route_graph": {rg}, "atlas": {{"kind": "Root"}}}}"#);
            assert_eq!(ext_findings(&raw), vec![], "{rg}");
            let e = AtlasExt::load(&raw).unwrap();
            assert_eq!(e.route_graph.as_ref().unwrap().path(), Some("routes/x.json"), "{rg}");
            let back: AtlasExt = serde_json::from_str(&serde_json::to_string(&e).unwrap()).unwrap();
            assert_eq!(back, e, "{rg}");
        }
    }

    /// (c) Bad values are rejected by the validator and by `AtlasExt::load`.
    #[test]
    fn splice_schema_rejects_bad_gt_period_splice_and_modes() {
        let atlas = |params: &str| {
            format!(
                r#"{{"atlas": {{"kind": "Root", "children": [
                    {{"kind": "Stage", "name": "S", "params": {{"level": 10, "stage_bonus": 1, {params}}}}}]}}}}"#
            )
        };
        let codes = |raw: &str| ext_findings(raw).into_iter().map(|(c, _)| c).collect::<Vec<_>>();
        for g in ["3", "0", "128", "-8", "\"8\"", "6"] {
            let raw = atlas(&format!(r#""portal": {{"gt_period": {g}}}"#));
            assert_eq!(codes(&raw), vec!["invalid_gt_period"], "gt_period {g}");
            assert!(!validate_atlas_str("t.json", &raw).ok, "gt_period {g} must fail validation");
            assert!(AtlasExt::load(&raw).is_err(), "gt_period {g} must not load");
        }
        for g in GT_PERIODS {
            let raw = atlas(&format!(r#""portal": {{"gt_period": {g}}}"#));
            assert_eq!(codes(&raw), Vec::<&str>::new(), "gt_period {g}");
            assert_eq!(AtlasExt::load(&raw).unwrap().stage("S").unwrap().portal.as_ref().unwrap().gt_period, Some(g));
        }
        for s in ["\"foo\"", "\"Prefix\"", "1", "[\"exact\"]"] {
            let raw = atlas(&format!(r#""splice": {s}"#));
            assert_eq!(codes(&raw), vec!["invalid_splice"], "splice {s}");
            assert!(!validate_atlas_str("t.json", &raw).ok, "splice {s} must fail validation");
            assert!(AtlasExt::load(&raw).is_err(), "splice {s} must not load");
        }
        for s in SPLICE_MODES {
            assert_eq!(codes(&atlas(&format!(r#""splice": "{s}""#))), Vec::<&str>::new(), "splice {s}");
        }
        let raw = atlas(r#""portal": {"zero_drift_modes": ["snow_cam", "teleport"]}"#);
        assert_eq!(ext_findings(&raw), vec![("invalid_zero_drift_mode", "S.params.portal.zero_drift_modes[1]".into())]);
        assert!(AtlasExt::load(&raw).is_err());
        assert_eq!(codes(&atlas(r#""portal": 5"#)), vec!["invalid_portal"]);
        assert_eq!(codes(&atlas(r#""portal": {"local_clock": 1}"#)), vec!["invalid_portal"]);
        assert_eq!(codes(&atlas(r#""portal": {"visit": "V081"}"#)), vec!["unknown_portal_key"]);

        // Top level.
        let top = |extra: &str| format!(r#"{{{extra}, "atlas": {{"kind": "Root"}}}}"#);
        assert_eq!(codes(&top(r#""cache": {"remote": 5}"#)), vec!["invalid_cache"]);
        assert_eq!(codes(&top(r#""cache": "x""#)), vec!["invalid_cache"]);
        assert_eq!(codes(&top(r#""cache": {"bucket": "x"}"#)), vec!["unknown_cache_key"]);
        assert_eq!(codes(&top(r#""route_graph": {"floors": 3}"#)), vec!["invalid_route_graph"]);
        // A non-Stage node carrying `splice` only warns (it is ignored).
        let raw = r#"{"atlas": {"kind": "Root", "splice": "exact"}}"#;
        assert_eq!(codes(raw), vec!["splice_non_stage"]);
        assert!(validate_atlas_str("t.json", raw).ok);
        assert!(AtlasExt::load(raw).unwrap().is_empty());
    }
}
