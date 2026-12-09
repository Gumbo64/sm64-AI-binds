//! Universal per-Lens telemetry & flicker diagnostics for `atlas_audit tas`
//! and `atlas_search` summaries.
//!
//! Tracks EVERY non-root Lens instance in an atlas (`RngLens`, `ObjSlotLens`,
//! `HolpLens`, `Lens`, `PhaseLens`, `DelayedWarp`, `CloneHoldLens`,
//! `BlueSwitchLens`, `SquishState`, `Cannon*`, `Boss*`, `Platform*`, etc.)
//! during reference TAS replays to surface:
//! - `[DEAD]` lenses (`active_frames == 0`, with nearest-miss distance, Mario
//!   coordinates, and star/coin mismatch hints for spatial lenses),
//! - `[FLICKER]` lenses (`flickers >= 2`: re-entering the same lens after
//!   `1..=20` controllable off-frames on the same `(level, area)`),
//! - `short_bursts` (`<= 3f` active runs), `off_gap_frames`, and `distinct_keys`
//!   (catching collapsed constant-value lenses),
//! - Full `RngLens` breakdown (`distinct_rng`, `distinct_gt`, `target_hits`),
//! - Aggregate counts by Lens `kind`.

use std::collections::{BTreeMap, HashMap, HashSet};

use obrrt_core::St;
use serde_json::{Value, json};

use crate::archive::{Archive, Entry};
use crate::objective::Tree;

/// Maximum controllable off-frames on the same `(level, area)` between an exit
/// and re-entry to count as a flicker (e.g. grazing the edge of a TTC box).
pub const FLICKER_MAX_OFF_CTRL_FRAMES: u32 = 20;

/// Active run duration (frames) at or below which a visit counts as a short burst.
pub const SHORT_BURST_MAX_FRAMES: u32 = 3;

#[derive(Clone, Debug)]
enum SpatialGeom {
    Sphere { center: [f32; 3], radius: f32 },
    Box { min: [f32; 3], max: [f32; 3] },
}

impl SpatialGeom {
    fn from_params(p: &Value) -> Option<Self> {
        let vec3 = |v: &Value| -> Option<[f32; 3]> {
            let a = v.as_array()?;
            if a.len() != 3 {
                return None;
            }
            Some([a[0].as_f64()? as f32, a[1].as_f64()? as f32, a[2].as_f64()? as f32])
        };
        if let (Some(c), Some(r)) = (p.get("center").and_then(vec3), p.get("radius").and_then(Value::as_f64)) {
            return Some(Self::Sphere { center: c, radius: r as f32 });
        }
        if let (Some(lo), Some(hi)) = (p.get("min").and_then(vec3), p.get("max").and_then(vec3)) {
            return Some(Self::Box { min: lo, max: hi });
        }
        if let Some(tb) = p.get("target_box").and_then(Value::as_array)
            && tb.len() == 2
            && let (Some(lo), Some(hi)) = (vec3(&tb[0]), vec3(&tb[1]))
        {
            return Some(Self::Box { min: lo, max: hi });
        }
        None
    }

    fn dist_outside(&self, pos: [f32; 3]) -> f32 {
        match *self {
            Self::Sphere { center, radius } => {
                let dx = pos[0] - center[0];
                let dy = pos[1] - center[1];
                let dz = pos[2] - center[2];
                ((dx * dx + dy * dy + dz * dz).sqrt() - radius).max(0.0)
            }
            Self::Box { min, max } => {
                let dx = (min[0] - pos[0]).max(0.0).max(pos[0] - max[0]);
                let dy = (min[1] - pos[1]).max(0.0).max(pos[1] - max[1]);
                let dz = (min[2] - pos[2]).max(0.0).max(pos[2] - max[2]);
                (dx * dx + dy * dy + dz * dz).sqrt()
            }
        }
    }
}

#[derive(Clone, Debug)]
pub struct NearestMiss {
    pub conds_matched: bool,
    pub dist_u: f32,
    pub frame: u32,
    pub pos: [f32; 3],
    pub stars: i16,
    pub coins: i16,
}

#[derive(Clone, Debug)]
pub struct LensStats {
    pub id: u16,
    pub kind: String,
    pub name: String,
    pub is_stage: bool,
    pub is_rng_lens: bool,
    /// Pure gate lens (writes no key fields of its own, e.g. `Near`): active iff any child emits.
    pub is_gate: bool,
    child_indices: Vec<usize>,
    pub level: Option<u16>,
    pub area: Option<u8>,
    pub min_stars: Option<i16>,
    pub max_stars: Option<i16>,
    pub min_coins: Option<i16>,
    pub max_coins: Option<i16>,
    pub ttc_speed: Option<u8>,
    pub gt_mod: u32,
    pub gt_step: u32,
    geom: Option<SpatialGeom>,

    pub active_frames: u32,
    pub ctrl_active_frames: u32,
    pub entries: u32,
    pub exits: u32,
    pub flickers: u32,
    pub short_bursts: u32,
    pub off_gap_frames: u32,
    distinct_key_hashes: HashSet<u64>,

    // RngLens extras
    distinct_rng: HashSet<u16>,
    distinct_gt: HashSet<u32>,
    pub target_hits: u32,

    // Nearest miss when dead (or spatial miss on same level/area)
    pub nearest_miss: Option<NearestMiss>,
    pub same_level_ctrl_frames: u32,
    pub cond_matched_ctrl_frames: u32,

    // Live edge state
    was_active: bool,
    cur_burst: u32,
    last_active_zone: Option<(u16, u8)>,
    off_ctrl_since_exit: u32,
}

impl LensStats {
    pub fn distinct_keys(&self) -> usize {
        self.distinct_key_hashes.len()
    }

    pub fn distinct_rng_count(&self) -> usize {
        self.distinct_rng.len()
    }

    pub fn distinct_gt_count(&self) -> usize {
        self.distinct_gt.len()
    }

    pub fn is_dead(&self) -> bool {
        self.active_frames == 0
    }

    pub fn is_flickering(&self) -> bool {
        self.flickers >= 2
    }

    fn non_spatial_conds_match(&self, st: &St) -> bool {
        if self.min_stars.is_some_and(|n| st.stars < n) || self.max_stars.is_some_and(|n| st.stars > n) {
            return false;
        }
        if self.min_coins.is_some_and(|n| st.coins < n) || self.max_coins.is_some_and(|n| st.coins > n) {
            return false;
        }
        if self.ttc_speed.is_some_and(|ts| st.ttc_speed != ts) {
            return false;
        }
        true
    }

    fn update_nearest_miss(&mut self, st: &St) {
        if !st.controllable() {
            return;
        }
        if self.level.is_some_and(|l| st.level != l) || self.area.is_some_and(|a| st.area != a) {
            return;
        }
        self.same_level_ctrl_frames += 1;
        let conds_matched = self.non_spatial_conds_match(st);
        if conds_matched {
            self.cond_matched_ctrl_frames += 1;
        }
        let Some(ref geom) = self.geom else {
            return;
        };
        let dist_u = geom.dist_outside(st.pos);
        let better = match &self.nearest_miss {
            None => true,
            Some(prev) => {
                (conds_matched && !prev.conds_matched)
                    || (conds_matched == prev.conds_matched && dist_u < prev.dist_u)
            }
        };
        if better {
            self.nearest_miss = Some(NearestMiss {
                conds_matched,
                dist_u,
                frame: st.frame,
                pos: st.pos,
                stars: st.stars,
                coins: st.coins,
            });
        }
    }

    fn miss_hint(&self) -> String {
        if let Some(m) = &self.nearest_miss {
            let cond_note = if m.conds_matched {
                String::new()
            } else {
                let mut parts = Vec::new();
                if self.min_stars.is_some() || self.max_stars.is_some() {
                    parts.push(format!(
                        "stars={} vs {:?}..{:?}",
                        m.stars, self.min_stars, self.max_stars
                    ));
                }
                if self.min_coins.is_some() || self.max_coins.is_some() {
                    parts.push(format!(
                        "coins={} vs {:?}..{:?}",
                        m.coins, self.min_coins, self.max_coins
                    ));
                }
                if parts.is_empty() {
                    " [cond mismatch]".into()
                } else {
                    format!(" [{}]", parts.join(", "))
                }
            };
            format!(
                "nearest_miss={:.1}u @ f{} pos=[{:.0},{:.0},{:.0}] ({}* {}c){}",
                m.dist_u, m.frame, m.pos[0], m.pos[1], m.pos[2], m.stars, m.coins, cond_note
            )
        } else if self.same_level_ctrl_frames == 0 && self.level.is_some() {
            format!("level={:?}/area={:?} never visited", self.level, self.area)
        } else if self.cond_matched_ctrl_frames == 0 && (self.min_stars.is_some() || self.min_coins.is_some()) {
            format!(
                "filter never met (stars {:?}..{:?}, coins {:?}..{:?})",
                self.min_stars, self.max_stars, self.min_coins, self.max_coins
            )
        } else {
            "0 active frames".into()
        }
    }
}

/// Universal per-Lens telemetry tracker over an entire `Tree`.
pub struct LensTelemetry {
    pub lenses: Vec<LensStats>,
    /// Map `oid -> index in self.lenses` (`usize::MAX` for Root `oid == 0`).
    oid_to_idx: Vec<usize>,
    /// Reusable per-frame scratch buffer indexed by `self.lenses` index.
    active_hashes: Vec<Option<(u64, bool)>>,
}

impl LensTelemetry {
    fn param_level(p: &Value) -> Option<u16> {
        if let Some(l) = p.get("level").and_then(Value::as_u64) {
            return Some(l as u16);
        }
        if let Some(arr) = p.get("levels").and_then(Value::as_array)
            && arr.len() == 1
        {
            return arr[0].as_u64().map(|v| v as u16);
        }
        None
    }

    pub fn new(tree: &Tree) -> Self {
        let mut parent_of = vec![None; tree.insts.len()];
        for inst in &tree.insts {
            for &cid in &inst.children {
                if cid < parent_of.len() {
                    parent_of[cid] = Some(inst.id);
                }
            }
        }
        let mut lenses = Vec::with_capacity(tree.insts.len().saturating_sub(1));
        let mut oid_to_idx = vec![usize::MAX; tree.insts.len()];
        for inst in &tree.insts {
            if inst.id == 0 {
                continue;
            }
            let p = &inst.params;
            let idx = lenses.len();
            oid_to_idx[inst.id as usize] = idx;
            // Inherit level/area from enclosing Stage/parent when omitted on a child lens,
            // so nearest_miss only measures frames in the lens's actual zone.
            let mut level = Self::param_level(p);
            let mut area = p.get("area").and_then(Value::as_u64).map(|v| v as u8);
            let mut cur = parent_of[inst.id];
            while let Some(pid) = cur {
                if level.is_some() && area.is_some() {
                    break;
                }
                let pp = &tree.insts[pid].params;
                if level.is_none() {
                    level = Self::param_level(pp);
                }
                if area.is_none() {
                    area = pp.get("area").and_then(Value::as_u64).map(|v| v as u8);
                }
                cur = parent_of[pid];
            }
            lenses.push(LensStats {
                id: inst.id as u16,
                kind: inst.kind.clone(),
                name: inst
                    .name
                    .clone()
                    .unwrap_or_else(|| format!("{}#{}", inst.kind, inst.id)),
                is_stage: inst.kind == "Stage",
                is_rng_lens: inst.kind == "RngLens",
                is_gate: inst.fields.is_empty(),
                child_indices: Vec::new(),
                level,
                area,
                min_stars: p.get("min_stars").and_then(Value::as_i64).map(|v| v as i16),
                max_stars: p.get("max_stars").and_then(Value::as_i64).map(|v| v as i16),
                min_coins: p.get("min_coins").and_then(Value::as_i64).map(|v| v as i16),
                max_coins: p.get("max_coins").and_then(Value::as_i64).map(|v| v as i16),
                ttc_speed: p.get("ttc_speed").and_then(Value::as_u64).map(|v| v as u8),
                gt_mod: p.get("gt_mod").and_then(Value::as_u64).unwrap_or(0) as u32,
                gt_step: p.get("gt_step").and_then(Value::as_u64).unwrap_or(1).max(1) as u32,
                geom: SpatialGeom::from_params(p),
                active_frames: 0,
                ctrl_active_frames: 0,
                entries: 0,
                exits: 0,
                flickers: 0,
                short_bursts: 0,
                off_gap_frames: 0,
                distinct_key_hashes: HashSet::new(),
                distinct_rng: HashSet::new(),
                distinct_gt: HashSet::new(),
                target_hits: 0,
                nearest_miss: None,
                same_level_ctrl_frames: 0,
                cond_matched_ctrl_frames: 0,
                was_active: false,
                cur_burst: 0,
                last_active_zone: None,
                off_ctrl_since_exit: 0,
            });
        }
        for inst in &tree.insts {
            let idx = oid_to_idx[inst.id];
            if idx == usize::MAX {
                continue;
            }
            lenses[idx].child_indices = inst
                .children
                .iter()
                .filter_map(|&cid| oid_to_idx.get(cid).copied().filter(|&i| i != usize::MAX))
                .collect();
        }
        let n = lenses.len();
        Self {
            lenses,
            oid_to_idx,
            active_hashes: vec![None; n],
        }
    }

    /// Observe one frame `(st, key)` during TAS replay.
    pub fn observe(&mut self, st: &St, key: &[Entry]) {
        self.active_hashes.fill(None);
        for &(oid, fld, val) in key {
            let Some(&idx) = self.oid_to_idx.get(oid as usize) else {
                continue;
            };
            if idx == usize::MAX {
                continue;
            }
            let (mut h, mut hit) = self.active_hashes[idx].unwrap_or((0xcbf2_9ce4_8422_2325u64, false));
            h ^= u64::from(fld);
            h = h.wrapping_mul(0x0000_0100_0000_01b3);
            h ^= (val as u32) as u64;
            h = h.wrapping_mul(0x0000_0100_0000_01b3);
            if fld == 2 && val == 1 {
                hit = true;
            }
            self.active_hashes[idx] = Some((h, hit));
        }

        // Propagate child activity bottom-up to gate-only lenses (`is_gate`, e.g. `Near`)
        // that write no key fields of their own. Pre-order DFS guarantees children have higher
        // indices than their parent, so one reverse pass handles arbitrarily nested gates.
        for idx in (0..self.lenses.len()).rev() {
            if self.lenses[idx].is_gate && self.active_hashes[idx].is_none() {
                let mut h = 0xcbf2_9ce4_8422_2325u64;
                let mut any_child = false;
                for &cidx in &self.lenses[idx].child_indices {
                    if let Some((ch, _)) = self.active_hashes[cidx] {
                        any_child = true;
                        h ^= ch;
                        h = h.wrapping_mul(0x0000_0100_0000_01b3);
                    }
                }
                if any_child {
                    self.active_hashes[idx] = Some((h, false));
                }
            }
        }

        let ctrl = st.controllable();
        let zone = (st.level, st.area);
        for (idx, lens) in self.lenses.iter_mut().enumerate() {
            if let Some((kh, rng_hit)) = self.active_hashes[idx] {
                lens.active_frames += 1;
                if ctrl {
                    lens.ctrl_active_frames += 1;
                }
                lens.distinct_key_hashes.insert(kh);
                if lens.is_rng_lens {
                    lens.distinct_rng.insert(st.rng_seed);
                    if lens.gt_mod > 0 {
                        lens.distinct_gt.insert((st.global_timer / lens.gt_step) % lens.gt_mod);
                    }
                    if rng_hit {
                        lens.target_hits += 1;
                    }
                }
                if !lens.was_active {
                    lens.entries += 1;
                    lens.cur_burst = 1;
                    if lens.last_active_zone == Some(zone)
                        && lens.off_ctrl_since_exit >= 1
                        && lens.off_ctrl_since_exit <= FLICKER_MAX_OFF_CTRL_FRAMES
                    {
                        lens.flickers += 1;
                        lens.off_gap_frames += lens.off_ctrl_since_exit;
                    }
                    lens.was_active = true;
                    lens.off_ctrl_since_exit = 0;
                } else {
                    lens.cur_burst += 1;
                }
                lens.last_active_zone = Some(zone);
            } else {
                if lens.was_active {
                    lens.exits += 1;
                    if lens.cur_burst <= SHORT_BURST_MAX_FRAMES {
                        lens.short_bursts += 1;
                    }
                    lens.cur_burst = 0;
                    lens.was_active = false;
                    lens.off_ctrl_since_exit = 0;
                }
                if lens.last_active_zone == Some(zone) {
                    if ctrl {
                        lens.off_ctrl_since_exit = lens.off_ctrl_since_exit.saturating_add(1);
                    }
                } else if lens.last_active_zone.is_some() {
                    lens.last_active_zone = None;
                    lens.off_ctrl_since_exit = 0;
                }
                if lens.active_frames == 0 {
                    lens.update_nearest_miss(st);
                }
            }
        }
    }

    /// Finalize open bursts at the end of a replay.
    pub fn finish(&mut self) {
        for lens in &mut self.lenses {
            if lens.was_active {
                if lens.cur_burst <= SHORT_BURST_MAX_FRAMES {
                    lens.short_bursts += 1;
                }
                lens.was_active = false;
                lens.cur_burst = 0;
            }
        }
    }

    pub fn dead_rng_lenses(&self) -> Vec<&LensStats> {
        self.lenses.iter().filter(|l| l.is_rng_lens && l.is_dead()).collect()
    }

    pub fn print_human(&self) {
        let non_stage: Vec<&LensStats> = self.lenses.iter().filter(|l| !l.is_stage).collect();
        let dead_non_stage: Vec<&LensStats> = non_stage.iter().copied().filter(|l| l.is_dead()).collect();
        let mut flickering: Vec<&LensStats> = non_stage.iter().copied().filter(|l| l.is_flickering()).collect();
        flickering.sort_by(|a, b| b.flickers.cmp(&a.flickers).then(b.off_gap_frames.cmp(&a.off_gap_frames)));

        println!(
            "\n=== CRITICAL LENS TELEMETRY ({} non-Stage lenses | {} [DEAD] | {} [FLICKER]) ===",
            non_stage.len(),
            dead_non_stage.len(),
            flickering.len()
        );

        // 1. Summary by Lens kind
        let mut by_kind: BTreeMap<&str, (usize, usize, usize, u64)> = BTreeMap::new();
        for l in &non_stage {
            let e = by_kind.entry(l.kind.as_str()).or_default();
            e.0 += 1;
            if l.is_dead() {
                e.1 += 1;
            }
            if l.is_flickering() {
                e.2 += 1;
            }
            e.3 += u64::from(l.flickers);
        }
        println!("\nSummary by Lens kind (kind | total | dead | flickering | avg_flickers):");
        for (kind, (tot, dead, flk, flk_sum)) in &by_kind {
            let avg = *flk_sum as f64 / (*tot).max(1) as f64;
            println!("  {kind:24} | total={tot:3} | dead={dead:3} | flickering={flk:3} | avg_flickers={avg:.2}");
        }

        // 2. All [DEAD] non-Stage lenses grouped by kind
        if !dead_non_stage.is_empty() {
            println!("\n[DEAD] Lenses (active_frames == 0, count={}):", dead_non_stage.len());
            let mut dead_by_kind: BTreeMap<&str, Vec<&LensStats>> = BTreeMap::new();
            for l in &dead_non_stage {
                dead_by_kind.entry(l.kind.as_str()).or_default().push(l);
            }
            for (kind, list) in dead_by_kind {
                for l in list {
                    println!("  [DEAD] {kind:18} {:32} | {}", l.name, l.miss_hint());
                }
            }
        } else {
            println!("\n[DEAD] Lenses: 0 (every non-Stage lens fired!)");
        }

        // 3. All [FLICKER] non-Stage lenses (flickers >= 2), sorted desc
        if !flickering.is_empty() {
            println!(
                "\n[FLICKER] Lenses (flickers >= 2, count={}, showing top 30):",
                flickering.len()
            );
            for l in flickering.iter().take(30) {
                println!(
                    "  [FLICKER] {:18} {:30} | active={:5}f entries={:3} flickers={:3} short={:3} off_gap={:4}f keys={:4}",
                    l.kind,
                    l.name,
                    l.active_frames,
                    l.entries,
                    l.flickers,
                    l.short_bursts,
                    l.off_gap_frames,
                    l.distinct_keys()
                );
            }
        } else {
            println!("\n[FLICKER] Lenses: 0");
        }

        // 4. Full RngLens breakdown
        let rng_lenses: Vec<&LensStats> = self.lenses.iter().filter(|l| l.is_rng_lens).collect();
        if !rng_lenses.is_empty() {
            let rng_dead = rng_lenses.iter().filter(|l| l.is_dead()).count();
            let rng_flk = rng_lenses.iter().filter(|l| l.is_flickering()).count();
            println!(
                "\nRNG LENS TELEMETRY ({} RngLens | {} [DEAD] | {} [FLICKER]):",
                rng_lenses.len(),
                rng_dead,
                rng_flk
            );
            for l in &rng_lenses {
                let status = if l.is_dead() {
                    "[DEAD]"
                } else if l.is_flickering() {
                    "[FLICKER]"
                } else {
                    "[OK]"
                };
                if l.is_dead() {
                    println!("  {status:9} {:34} | {}", l.name, l.miss_hint());
                } else {
                    println!(
                        "  {status:9} {:34} | active={:5}f (ctrl={:5}f) entries={:3} flickers={:2} off_gap={:3}f rng={:4} gt={:2} hits={:4}",
                        l.name,
                        l.active_frames,
                        l.ctrl_active_frames,
                        l.entries,
                        l.flickers,
                        l.off_gap_frames,
                        l.distinct_rng_count(),
                        l.distinct_gt_count(),
                        l.target_hits
                    );
                }
            }
        }
    }

    pub fn to_json(&self) -> Value {
        let mut by_kind: BTreeMap<&str, (usize, usize, usize, u64)> = BTreeMap::new();
        let mut dead = Vec::new();
        let mut flickering = Vec::new();
        let mut rng_rows = Vec::new();

        for l in &self.lenses {
            if l.is_stage {
                continue;
            }
            let e = by_kind.entry(l.kind.as_str()).or_default();
            e.0 += 1;
            if l.is_dead() {
                e.1 += 1;
                dead.push(json!({
                    "id": l.id,
                    "kind": l.kind,
                    "name": l.name,
                    "hint": l.miss_hint(),
                    "nearest_miss_u": l.nearest_miss.as_ref().map(|m| m.dist_u),
                    "nearest_pos": l.nearest_miss.as_ref().map(|m| m.pos),
                }));
            }
            if l.is_flickering() {
                e.2 += 1;
                flickering.push(json!({
                    "id": l.id,
                    "kind": l.kind,
                    "name": l.name,
                    "active_frames": l.active_frames,
                    "ctrl_active_frames": l.ctrl_active_frames,
                    "entries": l.entries,
                    "exits": l.exits,
                    "flickers": l.flickers,
                    "short_bursts": l.short_bursts,
                    "off_gap_frames": l.off_gap_frames,
                    "distinct_keys": l.distinct_keys(),
                }));
            }
            e.3 += u64::from(l.flickers);

            if l.is_rng_lens {
                rng_rows.push(json!({
                    "id": l.id,
                    "name": l.name,
                    "status": if l.is_dead() { "DEAD" } else if l.is_flickering() { "FLICKER" } else { "OK" },
                    "active_frames": l.active_frames,
                    "ctrl_active_frames": l.ctrl_active_frames,
                    "entries": l.entries,
                    "exits": l.exits,
                    "flickers": l.flickers,
                    "short_bursts": l.short_bursts,
                    "off_gap_frames": l.off_gap_frames,
                    "distinct_keys": l.distinct_keys(),
                    "distinct_rng": l.distinct_rng_count(),
                    "distinct_gt": l.distinct_gt_count(),
                    "target_hits": l.target_hits,
                    "nearest_miss_u": l.nearest_miss.as_ref().map(|m| m.dist_u),
                    "nearest_pos": l.nearest_miss.as_ref().map(|m| m.pos),
                }));
            }
        }

        let kind_summary: BTreeMap<&str, Value> = by_kind
            .into_iter()
            .map(|(k, (tot, d, f, fs))| {
                (
                    k,
                    json!({
                        "total": tot,
                        "dead": d,
                        "flickering": f,
                        "avg_flickers": fs as f64 / tot.max(1) as f64,
                    }),
                )
            })
            .collect();

        json!({
            "by_kind": kind_summary,
            "dead_count": dead.len(),
            "flickering_count": flickering.len(),
            "dead": dead,
            "flickering": flickering,
            "rng_lenses": rng_rows,
        })
    }
}

/// Lightweight zero-hot-loop archive summary for `atlas_search` periodic/final
/// reports: scans `archive.cells` once on demand and reports active `RngLens`
/// and critical non-Stage lenses (`name:cells/hits/vals`).
pub fn summarize_archive_lenses(tree: &Tree, archive: &Archive, max_items: usize) -> (Option<String>, Value) {
    let mut per_oid: HashMap<u16, (usize, usize, HashSet<u64>)> = HashMap::new();
    for cell in &archive.cells {
        let mut seen_on_cell: HashMap<u16, (u64, bool)> = HashMap::new();
        for &(oid, fld, val) in &cell.key {
            if oid == 0 {
                continue;
            }
            let Some(inst) = tree.insts.get(oid as usize) else {
                continue;
            };
            if inst.kind == "Stage" || inst.kind == "Busy" || inst.kind == "Root" {
                continue;
            }
            let e = seen_on_cell.entry(oid).or_insert((0xcbf2_9ce4_8422_2325u64, false));
            e.0 ^= u64::from(fld);
            e.0 = e.0.wrapping_mul(0x0000_0100_0000_01b3);
            e.0 ^= (val as u32) as u64;
            e.0 = e.0.wrapping_mul(0x0000_0100_0000_01b3);
            if inst.kind == "RngLens" && fld == 2 && val == 1 {
                e.1 = true;
            }
        }
        for (oid, (kh, hit)) in seen_on_cell {
            let entry = per_oid.entry(oid).or_insert_with(|| (0, 0, HashSet::new()));
            entry.0 += 1;
            if hit {
                entry.1 += 1;
            }
            entry.2.insert(kh);
        }
    }
    if per_oid.is_empty() {
        return (None, Value::Null);
    }
    let mut rows: Vec<(bool, usize, usize, usize, String, String)> = per_oid
        .into_iter()
        .map(|(oid, (cells, hits, vals))| {
            let inst = &tree.insts[oid as usize];
            let name = inst.name.clone().unwrap_or_else(|| format!("{}#{oid}", inst.kind));
            (inst.kind == "RngLens", hits, cells, vals.len(), inst.kind.clone(), name)
        })
        .collect();
    // Sort: RngLens first, then target_hits desc, then cells desc.
    rows.sort_by(|a, b| {
        b.0.cmp(&a.0)
            .then(b.1.cmp(&a.1))
            .then(b.2.cmp(&a.2))
            .then(a.5.cmp(&b.5))
    });
    let line = rows
        .iter()
        .take(max_items)
        .map(|(is_rng, hits, cells, vals, _, name)| {
            if *is_rng {
                format!("{name}:{cells}c/{hits}h/{vals}v")
            } else {
                format!("{name}:{cells}c/{vals}v")
            }
        })
        .collect::<Vec<_>>()
        .join(" ");
    let j: Vec<Value> = rows
        .iter()
        .take(32)
        .map(|(_, hits, cells, vals, kind, name)| {
            json!({"name": name, "kind": kind, "cells": cells, "target_hits": hits, "distinct_vals": vals})
        })
        .collect();
    (Some(line), Value::Array(j))
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::testutil::st;

    #[test]
    fn universal_lens_telemetry_detects_dead_flickers_short_bursts_and_rng_hits() {
        let json = r#"{
            "kind": "Root",
            "params": { "grid_log2": 10 },
            "children": [
                {
                    "kind": "RngLens",
                    "name": "FlickeringBox",
                    "params": {
                        "level": 14,
                        "area": 1,
                        "min": [-100.0, 0.0, -100.0],
                        "max": [100.0, 500.0, 100.0],
                        "rng_buckets": 16,
                        "gt_mod": 8,
                        "target_seeds": [4660]
                    }
                },
                {
                    "kind": "RngLens",
                    "name": "DeadStarMismatch",
                    "params": {
                        "level": 6,
                        "area": 1,
                        "center": [4251.0, 307.0, -230.0],
                        "radius": 200.0,
                        "min_stars": 68,
                        "max_stars": 68,
                        "target_seeds": [25756]
                    }
                },
                {
                    "kind": "DelayedWarp",
                    "name": "NeverArmed",
                    "params": { "level": 36 }
                }
            ]
        }"#;
        let tree = Tree::load(json).unwrap();
        let mut tel = LensTelemetry::new(&tree);

        let mut step = |frame: u32, lv: u16, ar: u8, pos: [f32; 3], stars: i16, rng: u16, gt: u32| {
            let mut s = st(pos, 20.0, lv, ar, 0);
            s.stars = stars;
            s.frame = frame;
            s.rng_seed = rng;
            s.global_timer = gt;
            let k = tree.key(&s);
            tel.observe(&s, &k);
        };

        // 1. Enter FlickeringBox for 2f (short burst!), exit for 4f (<= 20f), re-enter for 2f, exit for 5f, re-enter for 5f!
        step(1, 14, 1, [0.0, 100.0, 0.0], 112, 4660, 10); // active (target hit!)
        step(2, 14, 1, [0.0, 100.0, 0.0], 112, 4660, 11); // active (target hit!) -> burst=2 (short!)
        for f in 3..=6 {
            step(f, 14, 1, [150.0, 100.0, 0.0], 112, 100, 10 + f); // 4f off-gap
        }
        step(7, 14, 1, [0.0, 100.0, 0.0], 112, 200, 17); // flicker #1!
        step(8, 14, 1, [0.0, 100.0, 0.0], 112, 201, 18); // burst=2 (short!)
        for f in 9..=13 {
            step(f, 14, 1, [150.0, 100.0, 0.0], 112, 300, 10 + f); // 5f off-gap
        }
        for f in 14..=18 {
            step(f, 14, 1, [0.0, 100.0, 0.0], 112, 400 + f as u16, 10 + f); // flicker #2, burst=5 (not short)
        }
        // Leave level 14 -> visit L6A1 at 67* (1 star short of DeadStarMismatch's 68*!)
        step(19, 6, 1, [4251.0, 307.0, -230.0], 67, 25756, 29);
        // Re-enter L14A1 after level change -> must NOT count as flicker!
        step(20, 14, 1, [0.0, 100.0, 0.0], 112, 500, 30);
        tel.finish();

        let flk = tel.lenses.iter().find(|l| l.name == "FlickeringBox").unwrap();
        assert_eq!(flk.active_frames, 10);
        assert_eq!(flk.entries, 4);
        assert_eq!(flk.flickers, 2, "must count 2 same-zone short-gap re-entries, ignoring cross-level re-entry");
        assert_eq!(flk.off_gap_frames, 9, "4f + 5f = 9f off-gap");
        assert_eq!(flk.short_bursts, 3, "2f + 2f + final 1f burst");
        assert_eq!(flk.target_hits, 2);
        assert!(flk.distinct_rng_count() >= 5);
        assert!(flk.distinct_gt_count() >= 5);
        assert!(flk.is_flickering());
        assert!(!flk.is_dead());

        let dead_rng = tel.lenses.iter().find(|l| l.name == "DeadStarMismatch").unwrap();
        assert!(dead_rng.is_dead());
        let miss = dead_rng.nearest_miss.as_ref().expect("nearest miss recorded");
        assert!(!miss.conds_matched);
        assert!(miss.dist_u < 1.0);
        assert!(dead_rng.miss_hint().contains("stars=67"));

        let dead_dw = tel.lenses.iter().find(|l| l.name == "NeverArmed").unwrap();
        assert!(dead_dw.is_dead());

        let j = tel.to_json();
        assert_eq!(j["dead_count"], 2);
        assert_eq!(j["flickering_count"], 1);
    }

    #[test]
    fn gate_lens_propagates_child_activity_and_inherits_parent_stage_zone() {
        let json = r#"{
            "kind": "Root",
            "params": { "grid_log2": 10 },
            "children": [
                {
                    "kind": "Stage",
                    "name": "Course_HMC",
                    "params": { "level": 7, "area": 1 },
                    "children": [
                        {
                            "kind": "Near",
                            "name": "NearStarGate",
                            "params": { "bhv": ["bhvStar"], "radius": 1000.0 },
                            "children": [
                                {
                                    "kind": "PosDist",
                                    "name": "ChildPos",
                                    "params": { "point": [100.0, 0.0, 0.0], "step": 200.0 }
                                }
                            ]
                        },
                        {
                            "kind": "PhaseLens",
                            "name": "DeadHmcZone",
                            "params": { "center": [-4400.0, 1750.0, -6900.0], "radius": 500.0 }
                        }
                    ]
                }
            ]
        }"#;
        let tree = Tree::load(json).unwrap();
        let mut tel = LensTelemetry::new(&tree);

        // Visiting CCM (level 5) right at DeadHmcZone's coordinates must NOT pollute nearest_miss!
        let mut ccm = st([-4400.0, 1750.0, -6900.0], 20.0, 5, 1, 0);
        ccm.frame = 10;
        let k0 = tree.key(&ccm);
        tel.observe(&ccm, &k0);

        // Visiting HMC (level 7, area 1) near a bhvStar object activates Near -> ChildPos!
        let mut hmc = st([0.0, 0.0, 0.0], 20.0, 7, 1, 0);
        hmc.frame = 20;
        let star = crate::testutil::obj("bhvStar", 1, [200.0, 0.0, 0.0]);
        hmc.objects = Some(std::sync::Arc::new(vec![star]));
        let k1 = tree.key(&hmc);
        tel.observe(&hmc, &k1);
        tel.finish();

        let gate = tel.lenses.iter().find(|l| l.name == "NearStarGate").unwrap();
        assert!(gate.is_gate);
        assert_eq!(gate.active_frames, 1, "Near gate must reflect active child frames");
        assert!(!gate.is_dead(), "Active Near gate must NOT report as [DEAD]");

        let dead_hmc = tel.lenses.iter().find(|l| l.name == "DeadHmcZone").unwrap();
        assert!(dead_hmc.is_dead());
        let miss = dead_hmc.nearest_miss.as_ref().expect("HMC nearest_miss recorded");
        assert_eq!(miss.frame, 20, "nearest_miss must come from inherited HMC level 7, not CCM f10");
        assert!(miss.dist_u > 5000.0);
    }
}
