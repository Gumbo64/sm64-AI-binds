//! 3-Level Nested SCC Condensation DAG (`CourseScc -> FloorScc -> MacroDag`),
//! Tarjan SCC engine, concrete [`RoutePolicy`] implementations, and JSON-loadable
//! [`RouteGraphSpec`].
//!
//! Hierarchy:
//! - **Level 0 (`MacroDag`)**: Irreversible progression milestones (Doors, Keys, Caps,
//!   Star thresholds) condensed via Tarjan's algorithm into a topological DAG with
//!   downstream RNG canonicalization and demand-driven EV guidance.
//! - **Level 1 (`FloorScc`)**: Course-level SCCs inside a castle floor (freely
//!   reorderable courses within the same progression tier), solved by exact
//!   `2^m × m × 64` Subset-DP with pairwise `ExitFromLevel` hub walks and 2D Pareto
//!   `HubDial` composition. Supports both `GoalMode::StarBitset` (120★) and
//!   `GoalMode::StarCount` (16★ cross-map swaps).
//! - **Level 2 (`CourseScc`)**: Same-course painting-loop SCCs (`SL`, `CCM`, `JRB`, ...),
//!   solved by exact `2^k × 64` Held-Karp DP over `(visited_mask, gt_mod64)` with
//!   explicit `GtPhaseSpec` & `RngTransition` feasibility checking and floor-safe
//!   `>= 10f` act-selector minimum dwell.

use std::collections::{BTreeMap, BTreeSet, HashMap, HashSet};
use std::path::Path;

use anyhow::{Context, Result, bail};
use serde::{Deserialize, Serialize};

use crate::segment::{
    CastleFloor, GoalMode, GroupStage, GtPhaseSpec, HubDial, MIN_ACT_SELECTOR_DWELL,
    PaintingLoopMeta, PortState, RawPhaseCache, RawVisit, RngAcceptance, RngTransition,
    RoutePolicy, Segment, StarMask, course_level_id, parse_hex_u16, parse_hex_u64,
    parse_visit_stars, star_bits_union, visit_course_prefix,
};

// ---------------------------------------------------------------------------
// Generic Tarjan Strongly Connected Components + Condensation DAG
// ---------------------------------------------------------------------------

/// Condensed DAG produced by Tarjan's SCC algorithm over a directed graph `0..n`.
#[derive(Clone, Debug, PartialEq, Eq, Serialize, Deserialize)]
pub struct CondensationDag {
    /// Strongly connected components in canonical **topological order** (sources first).
    pub sccs: Vec<Vec<usize>>,
    /// Maps each original node `v in 0..n` to its topological SCC index `0..sccs.len()`.
    pub node_to_scc: Vec<usize>,
    /// Deduplicated, sorted outgoing DAG edges between SCC indices (`u < v` always holds).
    pub dag_edges: Vec<Vec<usize>>,
    /// Canonical topological order `0..sccs.len()`.
    pub topo_order: Vec<usize>,
}

impl CondensationDag {
    /// Computes Tarjan SCCs and the resulting acyclic condensation DAG in O(V + E).
    pub fn from_adj(n: usize, adj: &[Vec<usize>]) -> Self {
        struct Tarjan<'a> {
            adj: &'a [Vec<usize>],
            index: usize,
            indices: Vec<Option<usize>>,
            lowlink: Vec<usize>,
            on_stack: Vec<bool>,
            stack: Vec<usize>,
            raw_sccs: Vec<Vec<usize>>,
        }

        impl<'a> Tarjan<'a> {
            fn strongconnect(&mut self, v: usize) {
                self.indices[v] = Some(self.index);
                self.lowlink[v] = self.index;
                self.index += 1;
                self.stack.push(v);
                self.on_stack[v] = true;

                for &w in &self.adj[v] {
                    if w >= self.indices.len() {
                        continue;
                    }
                    if self.indices[w].is_none() {
                        self.strongconnect(w);
                        self.lowlink[v] = self.lowlink[v].min(self.lowlink[w]);
                    } else if self.on_stack[w] {
                        self.lowlink[v] = self.lowlink[v].min(self.indices[w].unwrap());
                    }
                }

                if self.lowlink[v] == self.indices[v].unwrap() {
                    let mut comp = Vec::new();
                    while let Some(w) = self.stack.pop() {
                        self.on_stack[w] = false;
                        comp.push(w);
                        if w == v {
                            break;
                        }
                    }
                    comp.sort_unstable();
                    self.raw_sccs.push(comp);
                }
            }
        }

        let mut t = Tarjan {
            adj,
            index: 0,
            indices: vec![None; n],
            lowlink: vec![0; n],
            on_stack: vec![false; n],
            stack: Vec::new(),
            raw_sccs: Vec::new(),
        };
        for v in 0..n {
            if t.indices[v].is_none() {
                t.strongconnect(v);
            }
        }

        // Tarjan emits SCCs in reverse topological order; reverse for sources-first order.
        let mut sccs = t.raw_sccs;
        sccs.reverse();

        let num_sccs = sccs.len();
        let mut node_to_scc = vec![0usize; n];
        for (sid, comp) in sccs.iter().enumerate() {
            for &v in comp {
                node_to_scc[v] = sid;
            }
        }

        let mut dag_sets: Vec<BTreeSet<usize>> = vec![BTreeSet::new(); num_sccs];
        for (u, nbrs) in adj.iter().enumerate().take(n) {
            let su = node_to_scc[u];
            for &v in nbrs {
                if v < n {
                    let sv = node_to_scc[v];
                    if su != sv {
                        dag_sets[su].insert(sv);
                    }
                }
            }
        }
        let dag_edges: Vec<Vec<usize>> =
            dag_sets.into_iter().map(|s| s.into_iter().collect()).collect();
        let topo_order: Vec<usize> = (0..num_sccs).collect();

        Self { sccs, node_to_scc, dag_edges, topo_order }
    }

    /// True iff every condensation edge strictly advances topological index (`u < v`).
    pub fn is_valid_topological_dag(&self) -> bool {
        self.dag_edges
            .iter()
            .enumerate()
            .all(|(u, outs)| outs.iter().all(|&v| u < v))
    }
}

// ---------------------------------------------------------------------------
// Level 2: Same-Course Painting-Loop SCC (`CourseScc` + Held-Karp `2^k × 64`)
// ---------------------------------------------------------------------------

/// One visit (star or star+100c) inside a course's shared painting-loop SCC.
#[derive(Clone, Debug, Serialize, Deserialize)]
pub struct CourseVisit {
    pub visit_idx: usize,
    pub name: String,
    pub level: u16,
    pub duration: u32,
    pub entry_gt_mod64: u8,
    pub ref_exit_gt_mod64: u8,
    pub entry_rng: u16,
    pub ref_exit_rng: u16,
    pub gt_phase: GtPhaseSpec,
    pub rng_in: RngAcceptance,
    pub rng_out: RngTransition,
    pub rng_pass_32: u8,
    pub adds_bits: StarMask,
    pub adds_stars: u16,
    #[serde(default)]
    pub hub_dial: Option<HubDial>,
}

/// One optimal internal permutation of a course for a specific `entry_gt_mod64`.
#[derive(Clone, Debug, PartialEq, Eq, Serialize, Deserialize)]
pub struct CoursePhaseOption {
    pub entry_gt_mod64: u8,
    pub exit_gt_mod64: u8,
    pub total_frames: u32,
    pub extra_pad_frames: u32,
    pub dial_count: u8,
    pub visit_order: Vec<usize>,
    pub visit_names: Vec<String>,
}

/// Reachable `mod 64` entry-phase shift for a course's tightest pinned visit
/// (e.g. `SL:S5+SL:100c` 1/64, `CCM:S2` 1/64, `JRB:S4+JRB:100c` 32/64).
#[derive(Clone, Debug, PartialEq, Eq, Serialize, Deserialize)]
pub struct PhaseShiftEntry {
    /// Upstream speedup `Δf mod 64` (`0..=63`) absorbed at 0 frame cost by this permutation.
    pub upstream_save_mod64: u8,
    /// Resulting shift applied to the pinned visit's entry `gt` (`(new - ref) mod 64`, signed in `-63..=0`).
    pub carrier_shift_signed: i8,
    /// Course entry `gt_mod64` that activates this ordering.
    pub course_entry_gt: u8,
    /// Visits placed BEFORE the pinned target visit.
    pub before_visits: Vec<String>,
    /// Full course visit order.
    pub full_order: Vec<String>,
    /// Whether this ordering also preserves strict RNG adjacency around RNG-pinned visits.
    pub rng_strict_ok: bool,
}

/// Course Super-Edge Pareto table emitted by Level-2 Held-Karp Subset-DP.
#[derive(Clone, Debug, Serialize, Deserialize)]
pub struct CourseSuperEdge {
    pub course: String,
    pub level: u16,
    pub floor: CastleFloor,
    pub loop_frames: u32,
    pub min_selector_dwell: u32,
    pub baseline_duration: u32,
    pub baseline_entry_gt: u8,
    pub baseline_exit_gt: u8,
    pub adds_bits: StarMask,
    pub adds_stars: u16,
    pub has_rng_pinned: bool,
    pub gt_sensitive_visits: usize,
    /// Level-2 internal Tarjan SCC condensation over the course's visits.
    pub internal_scc: CondensationDag,
    /// Best course plan indexed by `entry_gt_mod64` (`0..64`).
    pub by_entry_gt: Vec<Option<CoursePhaseOption>>,
    /// Number of `entry_gt in 0..64` feasible with 0 extra menu-pad frames.
    pub reachable_zero_pad_count: usize,
    /// Name of the tightest GT/RNG pinned visit in this course (if any).
    pub anchor_visit: Option<String>,
    /// Exact reachable `mod 64` phase-shift table for `anchor_visit`.
    pub phase_shifts: Vec<PhaseShiftEntry>,
}

/// Level-2 Same-Course Painting-Loop SCC.
#[derive(Clone, Debug, Serialize, Deserialize)]
pub struct CourseScc {
    pub course: String,
    pub level: u16,
    pub floor: CastleFloor,
    pub painting_loop: PaintingLoopMeta,
    pub visits: Vec<CourseVisit>,
    /// Optional intra-course precedence pairs `(before_local_idx, after_local_idx)`.
    #[serde(default)]
    pub internal_precedence: Vec<(usize, usize)>,
}

impl CourseScc {
    /// Builds the Level-2 internal condensation DAG over this course's visits.
    pub fn build_internal_scc(&self) -> CondensationDag {
        let n = self.visits.len();
        if n <= 1 {
            return CondensationDag::from_adj(n, &vec![Vec::new(); n]);
        }
        // Without internal precedence, all visits sharing the same painting loop form
        // one bidirectional clique (a single strongly connected component).
        // With precedence `(a, b)`, drop reverse edges `(b -> a)` so Tarjan splits the SCC cleanly.
        let blocked: HashSet<(usize, usize)> =
            self.internal_precedence.iter().map(|&(a, b)| (b, a)).collect();
        let mut adj = vec![Vec::new(); n];
        for i in 0..n {
            for j in 0..n {
                if i != j && !blocked.contains(&(i, j)) {
                    adj[i].push(j);
                }
            }
        }
        CondensationDag::from_adj(n, &adj)
    }

    /// Baseline duration using the reference order and shared `loop_frames` between visits.
    pub fn baseline_duration(&self) -> u32 {
        if self.visits.is_empty() {
            return 0;
        }
        let visit_sum: u32 = self.visits.iter().map(|v| v.duration).sum();
        visit_sum + (self.visits.len().saturating_sub(1) as u32) * self.painting_loop.loop_frames
    }

    /// Exact Level-2 Held-Karp Subset-DP (`2^k × 64`) over `(visited_mask, gt_mod64)`
    /// with explicit `GtPhaseSpec` & `RngTransition` feasibility checking!
    ///
    /// - `max_pad_per_visit`: maximum synthetic menu-pad frames permitted before any visit (`0` = exact 0-pad).
    /// - `strict_rng_pairs`: if `true`, any two consecutive RNG-sensitive visits in the reference order
    ///   (e.g. `SL:S5+SL:100c -> SL:S6`) remain locked adjacent unless a `HubDial` explicitly bridges them.
    pub fn solve_super_edge(
        &self,
        max_pad_per_visit: u32,
        strict_rng_pairs: bool,
    ) -> CourseSuperEdge {
        let k = self.visits.len();
        let loop_f = self.painting_loop.loop_frames;
        let baseline_dur = self.baseline_duration();
        let baseline_entry_gt = self.visits.first().map_or(0, |v| v.entry_gt_mod64);
        let baseline_exit_gt = ((baseline_entry_gt as u32 + baseline_dur) % 64) as u8;
        let mut adds_bits = [0u8; 26];
        let mut adds_stars = 0u16;
        for v in &self.visits {
            adds_bits = star_bits_union(&adds_bits, &v.adds_bits);
            adds_stars = adds_stars.saturating_add(v.adds_stars);
        }
        let has_rng_pinned = self.visits.iter().any(|v| v.rng_in.is_pinned());
        let gt_sensitive_visits = self.visits.iter().filter(|v| v.gt_phase.is_sensitive()).count();
        let internal_scc = self.build_internal_scc();

        // Build precedence bitmask per visit (`prereq_mask[j]` must be subset of `mask`).
        let mut prereq_mask = vec![0usize; k];
        for &(a, b) in &self.internal_precedence {
            if a < k && b < k {
                prereq_mask[b] |= 1usize << a;
            }
        }

        // Strict RNG adjacency: if visit `i` and visit `i+1` are both RNG-sensitive and
        // visit `i+1` has no HubDial, keep `i` before `i+1` so RNG dependency is preserved.
        let mut strict_rng_prereq = prereq_mask.clone();
        if strict_rng_pairs {
            for i in 0..k.saturating_sub(1) {
                if self.visits[i].rng_in.is_pinned()
                    && self.visits[i + 1].rng_in.is_pinned()
                    && self.visits[i + 1].hub_dial.is_none()
                {
                    strict_rng_prereq[i + 1] |= 1usize << i;
                }
            }
        }

        let mut by_entry_gt: Vec<Option<CoursePhaseOption>> = vec![None; 64];

        if k == 0 {
            for g in 0..64u8 {
                by_entry_gt[g as usize] = Some(CoursePhaseOption {
                    entry_gt_mod64: g,
                    exit_gt_mod64: g,
                    total_frames: 0,
                    extra_pad_frames: 0,
                    dial_count: 0,
                    visit_order: Vec::new(),
                    visit_names: Vec::new(),
                });
            }
        } else if k <= 10 {
            let num_masks = 1usize << k;
            let max_pad = max_pad_per_visit.min(63);
            let active_prereqs = if strict_rng_pairs {
                &strict_rng_prereq
            } else {
                &prereq_mask
            };

            for start_gt in 0..64u8 {
                // DP table: dp[mask][gt] = best (extra_pad_frames, dial_count, prev_mask, prev_gt, chosen_visit).
                const INF: u32 = u32::MAX / 4;
                let mut best_pad = vec![[INF; 64]; num_masks];
                let mut best_dials = vec![[u8::MAX; 64]; num_masks];
                let mut parent: Vec<[(usize, u8, usize); 64]> =
                    vec![[(0, 0, usize::MAX); 64]; num_masks];

                best_pad[0][start_gt as usize] = 0;
                best_dials[0][start_gt as usize] = 0;

                for mask in 0..num_masks {
                    let placed = mask.count_ones();
                    for cur_gt in 0..64usize {
                        let cur_pad = best_pad[mask][cur_gt];
                        if cur_pad >= INF {
                            continue;
                        }
                        let cur_dials = best_dials[mask][cur_gt];
                        let pre_loop = if placed == 0 { 0 } else { loop_f };
                        let arrived_gt = ((cur_gt as u32 + pre_loop) % 64) as u8;

                        for nxt in 0..k {
                            if ((mask >> nxt) & 1) != 0 {
                                continue;
                            }
                            if (mask & active_prereqs[nxt]) != active_prereqs[nxt] {
                                continue;
                            }
                            let v = &self.visits[nxt];
                            let next_mask = mask | (1usize << nxt);

                            // Check whether entering `v` after an Opaque predecessor requires a HubDial.
                            let needs_dial = placed > 0
                                && v.rng_in.is_pinned()
                                && self.visits.iter().enumerate().any(|(pi, pv)| {
                                    ((mask >> pi) & 1) != 0
                                        && matches!(pv.rng_out, RngTransition::Opaque { .. })
                                });

                            // Option A: Direct entry or minimal menu-pad `p in 0..=max_pad`.
                            if !needs_dial || v.hub_dial.is_none() {
                                // When strict_rng_pairs is false, or no dial table is attached,
                                // check direct + menu-pad feasibility over gt_phase.
                                // If `needs_dial` is true and `strict_rng_pairs` is true and the
                                // previous visit wasn't the reference predecessor, account for dial_count + 1.
                                let dial_inc = u8::from(needs_dial);
                                for p in 0..=max_pad {
                                    let eff_gt = ((arrived_gt as u32 + p) % 64) as u8;
                                    if v.gt_phase.admits(eff_gt) {
                                        let exit_gt = ((eff_gt as u32 + v.duration) % 64) as usize;
                                        let new_pad = cur_pad.saturating_add(p);
                                        let new_dials = cur_dials.saturating_add(dial_inc);
                                        if (new_pad, new_dials)
                                            < (best_pad[next_mask][exit_gt], best_dials[next_mask][exit_gt])
                                        {
                                            best_pad[next_mask][exit_gt] = new_pad;
                                            best_dials[next_mask][exit_gt] = new_dials;
                                            parent[next_mask][exit_gt] = (mask, cur_gt as u8, nxt);
                                        }
                                        // Minimal pad p for this transition found if no further gt_mod64 matters
                                        // (keep searching only when max_pad > 0 if downstream needs a specific exit_gt).
                                        if max_pad == 0 {
                                            break;
                                        }
                                    }
                                }
                            }

                            // Option B: 2D Pareto HubDial options on visit `v`.
                            if let Some(dial) = &v.hub_dial {
                                for pt in &dial.points {
                                    if !v.rng_in.accepts(pt.target_rng, true) {
                                        continue;
                                    }
                                    let eff_gt = ((arrived_gt as u16 + pt.dgt_mod64 as u16) % 64) as u8;
                                    if !v.gt_phase.admits(eff_gt) {
                                        continue;
                                    }
                                    let exit_gt = ((eff_gt as u32 + v.duration) % 64) as usize;
                                    let new_pad = cur_pad.saturating_add(pt.pad_frames);
                                    let new_dials = cur_dials.saturating_add(1);
                                    if (new_pad, new_dials)
                                        < (best_pad[next_mask][exit_gt], best_dials[next_mask][exit_gt])
                                    {
                                        best_pad[next_mask][exit_gt] = new_pad;
                                        best_dials[next_mask][exit_gt] = new_dials;
                                        parent[next_mask][exit_gt] = (mask, cur_gt as u8, nxt);
                                    }
                                }
                            }
                        }
                    }
                }

                // Extract best full-mask solution for `start_gt`.
                let full_mask = num_masks - 1;
                let mut best_exit: Option<(usize, u32, u8)> = None;
                for exit_gt in 0..64usize {
                    let p = best_pad[full_mask][exit_gt];
                    if p >= INF {
                        continue;
                    }
                    let d = best_dials[full_mask][exit_gt];
                    if best_exit.is_none_or(|(_, bp, bd)| (p, d) < (bp, bd)) {
                        best_exit = Some((exit_gt, p, d));
                    }
                }
                if let Some((exit_gt, extra_pad, dial_count)) = best_exit {
                    let mut order = Vec::with_capacity(k);
                    let mut m = full_mask;
                    let mut g = exit_gt as u8;
                    while m != 0 {
                        let (pm, pg, chosen) = parent[m][g as usize];
                        order.push(chosen);
                        m = pm;
                        g = pg;
                    }
                    order.reverse();
                    let visit_names: Vec<String> =
                        order.iter().map(|&idx| self.visits[idx].name.clone()).collect();
                    by_entry_gt[start_gt as usize] = Some(CoursePhaseOption {
                        entry_gt_mod64: start_gt,
                        exit_gt_mod64: exit_gt as u8,
                        total_frames: baseline_dur.saturating_add(extra_pad),
                        extra_pad_frames: extra_pad,
                        dial_count,
                        visit_order: order,
                        visit_names,
                    });
                }
            }
        }

        let reachable_zero_pad_count = by_entry_gt
            .iter()
            .filter(|o| o.as_ref().is_some_and(|x| x.extra_pad_frames == 0))
            .count();

        // Identify the tightest phase-pinned (or RNG-pinned) anchor visit and build its shift table.
        let anchor_local = self
            .visits
            .iter()
            .enumerate()
            .filter(|(_, v)| v.gt_phase.is_sensitive() || v.rng_in.is_pinned())
            .min_by_key(|(_, v)| (v.gt_phase.pass_count(), v.rng_pass_32))
            .map(|(i, _)| i);

        let anchor_visit = anchor_local.map(|i| self.visits[i].name.clone());
        let mut phase_shifts = Vec::new();
        if let Some(aidx) = anchor_local {
            let ref_before_dur: u32 = self.visits[..aidx]
                .iter()
                .map(|v| v.duration + loop_f)
                .sum();
            let ref_before_mod64 = (ref_before_dur % 64) as i32;

            for opt in by_entry_gt.iter().flatten() {
                if opt.extra_pad_frames != 0 {
                    continue;
                }
                let Some(pos) = opt.visit_order.iter().position(|&x| x == aidx) else {
                    continue;
                };
                let before_dur: u32 = opt.visit_order[..pos]
                    .iter()
                    .map(|&idx| self.visits[idx].duration + loop_f)
                    .sum();
                let before_mod64 = (before_dur % 64) as i32;
                let shift_pos = (before_mod64 - ref_before_mod64).rem_euclid(64);
                let carrier_signed = if shift_pos == 0 {
                    0i8
                } else {
                    (shift_pos - 64) as i8
                };
                let upstream_save =
                    ((baseline_entry_gt as i32 - opt.entry_gt_mod64 as i32).rem_euclid(64)) as u8;
                let before_visits: Vec<String> = opt.visit_order[..pos]
                    .iter()
                    .map(|&idx| self.visits[idx].name.clone())
                    .collect();
                // Check strict RNG adjacency: no later RNG-sensitive visit moved ahead of `aidx`.
                let rng_strict_ok = opt.visit_order[..pos]
                    .iter()
                    .all(|&idx| !self.visits[idx].rng_in.is_pinned() || idx < aidx);

                phase_shifts.push(PhaseShiftEntry {
                    upstream_save_mod64: upstream_save,
                    carrier_shift_signed: carrier_signed,
                    course_entry_gt: opt.entry_gt_mod64,
                    before_visits,
                    full_order: opt.visit_names.clone(),
                    rng_strict_ok,
                });
            }
            phase_shifts.sort_by_key(|e| (e.upstream_save_mod64, e.course_entry_gt));
        }

        CourseSuperEdge {
            course: self.course.clone(),
            level: self.level,
            floor: self.floor,
            loop_frames: loop_f,
            min_selector_dwell: self.painting_loop.min_selector_dwell.max(MIN_ACT_SELECTOR_DWELL),
            baseline_duration: baseline_dur,
            baseline_entry_gt,
            baseline_exit_gt,
            adds_bits,
            adds_stars,
            has_rng_pinned,
            gt_sensitive_visits,
            internal_scc,
            by_entry_gt,
            reachable_zero_pad_count,
            anchor_visit,
            phase_shifts,
        }
    }
}

// ---------------------------------------------------------------------------
// Level 1: Floor-Level Course SCC (`FloorScc` + `2^m × m × 64` Subset-DP)
// ---------------------------------------------------------------------------

/// Pairwise hub walk connector between exiting `from_level` and entering `to_level`.
#[derive(Clone, Debug, Serialize, Deserialize)]
pub struct HubConnector {
    /// `0` means entering the floor from the floor's entry port / previous floor.
    pub from_level: u16,
    pub to_level: u16,
    pub duration: u32,
    #[serde(default)]
    pub hub_dial: Option<HubDial>,
}

/// Optimal floor plan for a specific `entry_gt_mod64`.
#[derive(Clone, Debug, PartialEq, Eq, Serialize, Deserialize)]
pub struct FloorPhaseOption {
    pub entry_gt_mod64: u8,
    pub exit_gt_mod64: u8,
    pub total_frames: u32,
    pub extra_pad_frames: u32,
    pub stars_collected: u16,
    pub course_order: Vec<String>,
    pub visit_order: Vec<String>,
}

/// Floor Super-Edge table emitted by Level-1 Course-SCC Subset-DP.
#[derive(Clone, Debug, Serialize, Deserialize)]
pub struct FloorSuperEdge {
    pub floor_name: String,
    pub floor: CastleFloor,
    pub course_scc: CondensationDag,
    pub course_names: Vec<String>,
    pub baseline_duration: u32,
    pub has_rng_pinned: bool,
    pub by_entry_gt: Vec<Option<FloorPhaseOption>>,
    pub reachable_count: usize,
}

/// Level-1 Floor SCC containing freely reorderable courses sharing a castle floor.
#[derive(Clone, Debug, Serialize, Deserialize)]
pub struct FloorScc {
    pub floor_name: String,
    pub floor: CastleFloor,
    pub courses: Vec<CourseSuperEdge>,
    /// Pairwise hub connectors keyed by `(from_level, to_level)` (with `from_level = 0` for floor entry).
    pub hub_walks: BTreeMap<(u16, u16), HubConnector>,
    /// Default fallback hub walk frames when a specific `(from_level, to_level)` pair isn't measured.
    pub default_hub_walk: u32,
    /// Optional intra-floor course precedence `(before_course_idx, after_course_idx)`.
    #[serde(default)]
    pub course_precedence: Vec<(usize, usize)>,
}

impl FloorScc {
    /// Builds the Level-1 Course-Level condensation DAG inside this floor.
    pub fn build_course_scc(&self) -> CondensationDag {
        let m = self.courses.len();
        if m <= 1 {
            return CondensationDag::from_adj(m, &vec![Vec::new(); m]);
        }
        let blocked: HashSet<(usize, usize)> =
            self.course_precedence.iter().map(|&(a, b)| (b, a)).collect();
        let mut adj = vec![Vec::new(); m];
        for i in 0..m {
            for j in 0..m {
                if i != j && !blocked.contains(&(i, j)) {
                    adj[i].push(j);
                }
            }
        }
        CondensationDag::from_adj(m, &adj)
    }

    fn hub_walk_duration(&self, from_level: u16, to_level: u16) -> (u32, Option<&HubDial>) {
        if let Some(conn) = self.hub_walks.get(&(from_level, to_level)) {
            (conn.duration, conn.hub_dial.as_ref())
        } else {
            (self.default_hub_walk, None)
        }
    }

    /// Exact Level-1 Subset-DP (`2^m × m × 64`) over `(visited_courses, last_course, gt_mod64)`.
    ///
    /// - `goal_stars`: `None` => `StarBitset` mode (visit ALL courses in this floor SCC, 120★).
    ///                 `Some(target)` => `StarCount` mode (pick any subset reaching `>= target` stars, 16★!).
    pub fn solve_super_edge(&self, goal_stars: Option<u16>) -> FloorSuperEdge {
        let m = self.courses.len();
        let course_scc = self.build_course_scc();
        let course_names: Vec<String> = self.courses.iter().map(|c| c.course.clone()).collect();
        let has_rng_pinned = self.courses.iter().any(|c| c.has_rng_pinned);

        // Compute baseline duration in authored order.
        let mut baseline_dur = 0u32;
        let mut prev_lv = 0u16;
        for c in &self.courses {
            let (walk, _) = self.hub_walk_duration(prev_lv, c.level);
            baseline_dur = baseline_dur.saturating_add(walk).saturating_add(c.baseline_duration);
            prev_lv = c.level;
        }

        let mut prereq = vec![0usize; m];
        for &(a, b) in &self.course_precedence {
            if a < m && b < m {
                prereq[b] |= 1usize << a;
            }
        }

        let mut by_entry_gt: Vec<Option<FloorPhaseOption>> = vec![None; 64];
        if m == 0 {
            for g in 0..64u8 {
                by_entry_gt[g as usize] = Some(FloorPhaseOption {
                    entry_gt_mod64: g,
                    exit_gt_mod64: g,
                    total_frames: 0,
                    extra_pad_frames: 0,
                    stars_collected: 0,
                    course_order: Vec::new(),
                    visit_order: Vec::new(),
                });
            }
            return FloorSuperEdge {
                floor_name: self.floor_name.clone(),
                floor: self.floor,
                course_scc,
                course_names,
                baseline_duration: 0,
                has_rng_pinned: false,
                by_entry_gt,
                reachable_count: 64,
            };
        }

        // Exact Held-Karp DP for `m <= 8`; sequential fallback for huge synthetic floors.
        if m <= 8 {
            let num_masks = 1usize << m;
            const INF: u32 = u32::MAX / 4;

            // Precompute star counts per mask for StarCount goal checks.
            let mut mask_stars = vec![0u16; num_masks];
            for mask in 1..num_masks {
                let lsb = mask.trailing_zeros() as usize;
                mask_stars[mask] =
                    mask_stars[mask ^ (1 << lsb)].saturating_add(self.courses[lsb].adds_stars);
            }

            for start_gt in 0..64u8 {
                // State: (mask, last_idx_plus_1, gt) where last_idx_plus_1 == 0 means empty mask.
                // Flatten `(last, gt)` into `last * 64 + gt` where `last in 0..=m`.
                let stride = (m + 1) * 64;
                let mut dist = vec![vec![INF; stride]; num_masks];
                let mut extra_pad_tbl = vec![vec![0u32; stride]; num_masks];
                // parent: (prev_mask, prev_last, prev_gt, course_entry_gt)
                let mut parent = vec![vec![(0usize, 0usize, 0u8, 0u8); stride]; num_masks];

                dist[0][start_gt as usize] = 0;

                for mask in 0..num_masks {
                    // In StarCount mode, stop expanding states that already satisfied target stars.
                    if let Some(target) = goal_stars
                        && mask_stars[mask] >= target
                    {
                        continue;
                    }
                    let last_range = if mask == 0 { 0..=0 } else { 1..=m };
                    for last in last_range {
                        if last > 0 && ((mask >> (last - 1)) & 1) == 0 {
                            continue;
                        }
                        let from_lv = if last == 0 { 0 } else { self.courses[last - 1].level };
                        for cur_gt in 0..64usize {
                            let cur_cost = dist[mask][last * 64 + cur_gt];
                            if cur_cost >= INF {
                                continue;
                            }
                            let cur_pad = extra_pad_tbl[mask][last * 64 + cur_gt];

                            for nxt in 0..m {
                                if ((mask >> nxt) & 1) != 0 {
                                    continue;
                                }
                                if (mask & prereq[nxt]) != prereq[nxt] {
                                    continue;
                                }
                                let course = &self.courses[nxt];
                                let (walk_dur, dial_opt) = self.hub_walk_duration(from_lv, course.level);
                                let arrived_gt = ((cur_gt as u32 + walk_dur) % 64) as u8;
                                let next_mask = mask | (1usize << nxt);
                                let next_last = nxt + 1;

                                // Collect candidate (dial_pad, course_entry_gt) transitions.
                                let mut cands: Vec<(u32, u8)> = vec![(0, arrived_gt)];
                                if let Some(dial) = dial_opt {
                                    for pt in &dial.points {
                                        let g = ((arrived_gt as u16 + pt.dgt_mod64 as u16) % 64) as u8;
                                        cands.push((pt.pad_frames, g));
                                    }
                                }

                                for (dial_pad, c_entry_gt) in cands {
                                    let Some(c_opt) = &course.by_entry_gt[c_entry_gt as usize] else {
                                        continue;
                                    };
                                    let step_cost = walk_dur
                                        .saturating_add(dial_pad)
                                        .saturating_add(c_opt.total_frames);
                                    let next_cost = cur_cost.saturating_add(step_cost);
                                    let next_pad = cur_pad
                                        .saturating_add(dial_pad)
                                        .saturating_add(c_opt.extra_pad_frames);
                                    let slot = next_last * 64 + c_opt.exit_gt_mod64 as usize;
                                    if next_cost < dist[next_mask][slot] {
                                        dist[next_mask][slot] = next_cost;
                                        extra_pad_tbl[next_mask][slot] = next_pad;
                                        parent[next_mask][slot] =
                                            (mask, last, cur_gt as u8, c_entry_gt);
                                    }
                                }
                            }
                        }
                    }
                }

                // Pick best terminal state across valid masks.
                let mut best: Option<(u32, usize, usize, u8)> = None;
                for mask in 1..num_masks {
                    let ok = match goal_stars {
                        Some(target) => mask_stars[mask] >= target,
                        None => mask == num_masks - 1,
                    };
                    if !ok {
                        continue;
                    }
                    for last in 1..=m {
                        if ((mask >> (last - 1)) & 1) == 0 {
                            continue;
                        }
                        for exit_gt in 0..64u8 {
                            let c = dist[mask][last * 64 + exit_gt as usize];
                            if c < INF && best.is_none_or(|(bc, _, _, _)| c < bc) {
                                best = Some((c, mask, last, exit_gt));
                            }
                        }
                    }
                }

                if let Some((total_frames, end_mask, end_last, exit_gt)) = best {
                    let total_pad = extra_pad_tbl[end_mask][end_last * 64 + exit_gt as usize];
                    let mut c_seq = Vec::new();
                    let mut cm = end_mask;
                    let mut cl = end_last;
                    let mut cg = exit_gt;
                    while cm != 0 {
                        let (pm, pl, pg, c_entry_gt) = parent[cm][cl * 64 + cg as usize];
                        c_seq.push((cl - 1, c_entry_gt));
                        cm = pm;
                        cl = pl;
                        cg = pg;
                    }
                    c_seq.reverse();
                    let mut course_order = Vec::with_capacity(c_seq.len());
                    let mut visit_order = Vec::new();
                    for (ci, c_gt) in c_seq {
                        course_order.push(self.courses[ci].course.clone());
                        if let Some(opt) = &self.courses[ci].by_entry_gt[c_gt as usize] {
                            visit_order.extend(opt.visit_names.iter().cloned());
                        }
                    }
                    by_entry_gt[start_gt as usize] = Some(FloorPhaseOption {
                        entry_gt_mod64: start_gt,
                        exit_gt_mod64: exit_gt,
                        total_frames,
                        extra_pad_frames: total_pad,
                        stars_collected: mask_stars[end_mask],
                        course_order,
                        visit_order,
                    });
                }
            }
        } else {
            // Large floor fallback: compose in authored order.
            for start_gt in 0..64u8 {
                let mut cur_gt = start_gt;
                let mut total = 0u32;
                let mut pad = 0u32;
                let mut prev_lv = 0u16;
                let mut stars = 0u16;
                let mut c_order = Vec::new();
                let mut v_order = Vec::new();
                let mut ok = true;
                for c in &self.courses {
                    let (walk, _) = self.hub_walk_duration(prev_lv, c.level);
                    let arrived_gt = ((cur_gt as u32 + walk) % 64) as u8;
                    let Some(opt) = &c.by_entry_gt[arrived_gt as usize] else {
                        ok = false;
                        break;
                    };
                    total = total.saturating_add(walk).saturating_add(opt.total_frames);
                    pad = pad.saturating_add(opt.extra_pad_frames);
                    cur_gt = opt.exit_gt_mod64;
                    stars = stars.saturating_add(c.adds_stars);
                    c_order.push(c.course.clone());
                    v_order.extend(opt.visit_names.iter().cloned());
                    prev_lv = c.level;
                }
                if ok {
                    by_entry_gt[start_gt as usize] = Some(FloorPhaseOption {
                        entry_gt_mod64: start_gt,
                        exit_gt_mod64: cur_gt,
                        total_frames: total,
                        extra_pad_frames: pad,
                        stars_collected: stars,
                        course_order: c_order,
                        visit_order: v_order,
                    });
                }
            }
        }

        let reachable_count = by_entry_gt.iter().filter(|o| o.is_some()).count();
        FloorSuperEdge {
            floor_name: self.floor_name.clone(),
            floor: self.floor,
            course_scc,
            course_names,
            baseline_duration: baseline_dur,
            has_rng_pinned,
            by_entry_gt,
            reachable_count,
        }
    }
}

// ---------------------------------------------------------------------------
// Level 0: Macro-Floor / Milestone Condensation DAG (`NestedSccDag`)
// ---------------------------------------------------------------------------

/// Demand-driven guidance: highest-EV missing phase variant whose discovery
/// unlocks the biggest global Grand-Star frame drop.
#[derive(Clone, Debug, PartialEq, Eq, Serialize, Deserialize)]
pub struct MissingEdgeOpportunity {
    pub floor_name: String,
    pub course: String,
    pub segment_name: String,
    pub target_gt_mod64: u8,
    pub current_pass_count: u32,
    pub potential_savings_frames: u32,
}

/// Complete solution returned by solving the 3-level [`NestedSccDag`].
#[derive(Clone, Debug, Serialize, Deserialize)]
pub struct MacroPlan {
    pub start_gt_mod64: u8,
    pub end_gt_mod64: u8,
    pub total_frames: u32,
    pub baseline_frames: u32,
    pub saved_frames: i32,
    pub total_extra_pad_frames: u32,
    pub rng_canonicalized_from_floor: Option<usize>,
    pub floor_orders: Vec<(String, Vec<String>)>,
    pub full_visit_order: Vec<String>,
}

/// Full 3-Level Nested SCC Condensation DAG:
/// - Level 0: `macro_dag` (Tarjan SCC condensation over progression tiers / floors)
/// - Level 1: `floors` (`FloorScc` -> `FloorSuperEdge` course-level SCCs inside each floor)
/// - Level 2: `courses` inside each floor (`CourseScc` -> `CourseSuperEdge` painting-loop SCCs)
#[derive(Clone, Debug, Serialize, Deserialize)]
pub struct NestedSccDag {
    pub macro_dag: CondensationDag,
    pub floors: Vec<FloorScc>,
    /// Transition cost (hub/door/key walk) between consecutive macro floors.
    pub inter_floor_walks: BTreeMap<(usize, usize), u32>,
    pub intro_frames: u32,
    pub start_gt_mod64: u8,
}

impl NestedSccDag {
    /// Builds a 3-Level Nested SCC Condensation DAG directly from `full_120star_phase_rng_cache.json`!
    ///
    /// Automatically detects:
    /// - Level-2 same-course painting-loop SCCs (consecutive runs of visits to the same course)
    /// - Level-1 floor-tier course SCCs grouped by irreversible progression milestones
    ///   (Lobby / Basement / JRB-SA / Upstairs / Tippy / BitS)
    /// - Level-0 macro condensation DAG via Tarjan's SCC algorithm!
    pub fn from_phase_rng_cache_str(
        raw: &str,
        max_pad_per_visit: u32,
        strict_rng_pairs: bool,
    ) -> Result<(Self, Vec<CourseSuperEdge>)> {
        let parsed: RawPhaseCache =
            serde_json::from_str(raw).context("parsing phase_rng_cache JSON")?;
        if parsed.visits.is_empty() {
            bail!("phase_rng_cache has 0 visits");
        }

        let first = &parsed.visits[0];
        let start_gt =
            ((first.entry_gt_mod64 as i32 - (first.entry_f % 64) as i32).rem_euclid(64)) as u8;

        // 1. Group consecutive visits of the same course into Level-2 CourseSccs.
        let mut course_runs: Vec<(String, u16, Vec<usize>)> = Vec::new();
        for (i, v) in parsed.visits.iter().enumerate() {
            let cname = visit_course_prefix(&v.name).to_string();
            if let Some(last) = course_runs.last_mut()
                && last.0 == cname
                && last.1 == v.level
            {
                last.2.push(i);
            } else {
                course_runs.push((cname, v.level, vec![i]));
            }
        }

        let mut course_super_edges = Vec::with_capacity(course_runs.len());
        let mut run_entry_f = Vec::with_capacity(course_runs.len());
        let mut run_exit_f = Vec::with_capacity(course_runs.len());

        for (cname, level, idxs) in &course_runs {
            let mut loop_frames = 0u32;
            if idxs.len() > 1 {
                loop_frames = idxs
                    .windows(2)
                    .filter_map(|w| parsed.visits[w[1]].entry_f.checked_sub(parsed.visits[w[0]].exit_f))
                    .min()
                    .unwrap_or(251);
            }
            let mut visits = Vec::with_capacity(idxs.len());
            for &vi in idxs {
                let rv: &RawVisit = &parsed.visits[vi];
                let entry_rng = parse_hex_u16(&rv.entry_rng)?;
                let exit_rng = parse_hex_u16(&rv.ref_exit_rng)?;
                let rel_mask = parse_hex_u64(&rv.gt_pass_mask_hex)?;
                let gt_phase =
                    GtPhaseSpec::from_relative(rv.entry_gt_mod64, rv.gt_pass_period, rel_mask);
                let (adds_bits, adds_stars) = parse_visit_stars(&rv.name)?;
                let mut out_by_in = BTreeMap::new();
                out_by_in.insert((entry_rng, rv.entry_gt_mod64), exit_rng);
                let (rng_in, rng_out) = if rv.rng_pass_32 == 32 {
                    if rv.rng_burn_commutative
                        && let Some(b) = rv.ref_rng_burn
                        && b <= u16::MAX as u32
                    {
                        (RngAcceptance::Any, RngTransition::FixedBurn { burn: b as u16 })
                    } else {
                        (RngAcceptance::Any, RngTransition::Opaque { out_by_in })
                    }
                } else {
                    (
                        RngAcceptance::pinned(entry_rng),
                        RngTransition::Table {
                            out_by_in,
                            default_exit: Some(exit_rng),
                        },
                    )
                };
                visits.push(CourseVisit {
                    visit_idx: rv.idx,
                    name: rv.name.clone(),
                    level: rv.level,
                    duration: rv.duration,
                    entry_gt_mod64: rv.entry_gt_mod64,
                    ref_exit_gt_mod64: rv.ref_exit_gt_mod64,
                    entry_rng,
                    ref_exit_rng: exit_rng,
                    gt_phase,
                    rng_in,
                    rng_out,
                    rng_pass_32: rv.rng_pass_32,
                    adds_bits,
                    adds_stars,
                    hub_dial: None,
                });
            }

            let floor = CastleFloor::for_course_level(*level);
            let cscc = CourseScc {
                course: cname.clone(),
                level: *level,
                floor,
                painting_loop: PaintingLoopMeta::new(*level, loop_frames),
                visits,
                internal_precedence: Vec::new(),
            };
            let super_edge = cscc.solve_super_edge(max_pad_per_visit, strict_rng_pairs);
            course_super_edges.push(super_edge);
            run_entry_f.push(parsed.visits[idxs[0]].entry_f);
            run_exit_f.push(parsed.visits[*idxs.last().unwrap()].exit_f);
        }

        // 2. Partition course runs into contiguous progression-tier Level-1 FloorSccs
        //    (splitting whenever coarse CastleFloor changes or crossing a Bowser key/cap gate).
        let mut floors: Vec<FloorScc> = Vec::new();
        let mut floor_run_ranges: Vec<(usize, usize)> = Vec::new();
        let mut cur_start = 0usize;

        while cur_start < course_super_edges.len() {
            let start_floor = course_super_edges[cur_start].floor;
            let mut end = cur_start + 1;
            while end < course_super_edges.len() {
                let prev_c = course_super_edges[end - 1].course.as_str();
                let cur_c = course_super_edges[end].course.as_str();
                let is_gate = matches!(
                    prev_c,
                    "BITDW" | "BITFS" | "BITS" | "VCUTM" | "TOTWC" | "COTMC" | "DDD"
                ) || matches!(cur_c, "BITS" | "BITFS" | "BITDW");
                if course_super_edges[end].floor != start_floor || is_gate {
                    break;
                }
                end += 1;
            }
            let tier_idx = floors.len();
            let slice = course_super_edges[cur_start..end].to_vec();
            let mut hub_walks = BTreeMap::new();
            let mut sum_w = 0u32;
            let mut cnt_w = 0u32;
            // Floor entry walk = 0 for any first course in this tier (counted in inter_floor_walks / intro_frames).
            for c in &slice {
                hub_walks.insert(
                    (0, c.level),
                    HubConnector {
                        from_level: 0,
                        to_level: c.level,
                        duration: 0,
                        hub_dial: None,
                    },
                );
            }
            for ri in cur_start..(end - 1) {
                let gap = run_entry_f[ri + 1].saturating_sub(run_exit_f[ri]);
                let flv = course_super_edges[ri].level;
                let tlv = course_super_edges[ri + 1].level;
                hub_walks.insert(
                    (flv, tlv),
                    HubConnector { from_level: flv, to_level: tlv, duration: gap, hub_dial: None },
                );
                sum_w = sum_w.saturating_add(gap);
                cnt_w += 1;
            }
            let default_hub_walk = if cnt_w > 0 { sum_w / cnt_w } else { 300 };
            let names_preview: Vec<&str> = slice.iter().map(|c| c.course.as_str()).collect();
            let floor_name = format!("T{:02}_{:?}({})", tier_idx, start_floor, names_preview.join(","));
            floors.push(FloorScc {
                floor_name,
                floor: start_floor,
                courses: slice,
                hub_walks,
                default_hub_walk,
                course_precedence: Vec::new(),
            });
            floor_run_ranges.push((cur_start, end));
            cur_start = end;
        }

        // 3. Build Level-0 Macro Condensation DAG (irreversible tier chain).
        let nf = floors.len();
        let mut adj = vec![Vec::new(); nf];
        let mut inter_floor_walks = BTreeMap::new();
        for f in 0..nf.saturating_sub(1) {
            adj[f].push(f + 1);
            let prev_last_run = floor_run_ranges[f].1 - 1;
            let next_first_run = floor_run_ranges[f + 1].0;
            let gap = run_entry_f[next_first_run].saturating_sub(run_exit_f[prev_last_run]);
            inter_floor_walks.insert((f, f + 1), gap);
        }
        let macro_dag = CondensationDag::from_adj(nf, &adj);

        let dag = NestedSccDag {
            macro_dag,
            floors,
            inter_floor_walks,
            intro_frames: first.entry_f,
            start_gt_mod64: start_gt,
        };
        Ok((dag, course_super_edges))
    }

    pub fn from_phase_rng_cache_file(
        path: impl AsRef<Path>,
        max_pad_per_visit: u32,
        strict_rng_pairs: bool,
    ) -> Result<(Self, Vec<CourseSuperEdge>)> {
        let raw = std::fs::read_to_string(path.as_ref())
            .with_context(|| format!("reading {}", path.as_ref().display()))?;
        Self::from_phase_rng_cache_str(&raw, max_pad_per_visit, strict_rng_pairs)
    }

    /// Computes the first floor index from which NO downstream floor has any RNG-pinned visit,
    /// enabling automatic RNG canonicalization (`rng_seed = 0`).
    pub fn rng_canonicalization_floor(&self) -> Option<usize> {
        let nf = self.floors.len();
        let mut last_pinned: Option<usize> = None;
        for (i, fl) in self.floors.iter().enumerate() {
            if fl.courses.iter().any(|c| c.has_rng_pinned) {
                last_pinned = Some(i);
            }
        }
        match last_pinned {
            None => Some(0),
            Some(idx) if idx + 1 < nf => Some(idx + 1),
            Some(_) => None,
        }
    }

    /// Solves the full 3-level Nested SCC Condensation DAG in topological order over `gt_mod64`.
    pub fn solve_macro_plan(&self, goal_stars_per_floor: Option<&[Option<u16>]>) -> Option<MacroPlan> {
        let nf = self.floors.len();
        if nf == 0 {
            return Some(MacroPlan {
                start_gt_mod64: self.start_gt_mod64,
                end_gt_mod64: self.start_gt_mod64,
                total_frames: self.intro_frames,
                baseline_frames: self.intro_frames,
                saved_frames: 0,
                total_extra_pad_frames: 0,
                rng_canonicalized_from_floor: Some(0),
                floor_orders: Vec::new(),
                full_visit_order: Vec::new(),
            });
        }

        let floor_edges: Vec<FloorSuperEdge> = self
            .floors
            .iter()
            .enumerate()
            .map(|(i, fl)| {
                let gs = goal_stars_per_floor.and_then(|s| s.get(i).copied().flatten());
                fl.solve_super_edge(gs)
            })
            .collect();

        let mut baseline_frames = self.intro_frames;
        for (i, fe) in floor_edges.iter().enumerate() {
            baseline_frames = baseline_frames.saturating_add(fe.baseline_duration);
            if i + 1 < nf {
                let walk = self.inter_floor_walks.get(&(i, i + 1)).copied().unwrap_or(0);
                baseline_frames = baseline_frames.saturating_add(walk);
            }
        }

        // Topological DP over `(floor_idx, gt_mod64)`.
        const INF: u32 = u32::MAX / 4;
        let mut dp = vec![[INF; 64]; nf + 1];
        let mut pad_dp = vec![[0u32; 64]; nf + 1];
        let mut parent = vec![[(0u8, 0u8); 64]; nf + 1];

        let first_gt = ((self.start_gt_mod64 as u32 + self.intro_frames) % 64) as usize;
        dp[0][first_gt] = self.intro_frames;

        for f in 0..nf {
            let fe = &floor_edges[f];
            let walk_after = if f + 1 < nf {
                self.inter_floor_walks.get(&(f, f + 1)).copied().unwrap_or(0)
            } else {
                0
            };
            for in_gt in 0..64usize {
                if dp[f][in_gt] >= INF {
                    continue;
                }
                let Some(opt) = &fe.by_entry_gt[in_gt] else {
                    continue;
                };
                let next_cost = dp[f][in_gt]
                    .saturating_add(opt.total_frames)
                    .saturating_add(walk_after);
                let next_pad = pad_dp[f][in_gt].saturating_add(opt.extra_pad_frames);
                let out_gt = ((opt.exit_gt_mod64 as u32 + walk_after) % 64) as usize;
                if next_cost < dp[f + 1][out_gt] {
                    dp[f + 1][out_gt] = next_cost;
                    pad_dp[f + 1][out_gt] = next_pad;
                    parent[f + 1][out_gt] = (in_gt as u8, opt.exit_gt_mod64);
                }
            }
        }

        let (end_gt, &total_frames) = dp[nf]
            .iter()
            .enumerate()
            .filter(|(_, c)| **c < INF)
            .min_by_key(|(_, c)| **c)?;
        let total_extra_pad_frames = pad_dp[nf][end_gt];

        let mut chosen_in_gts = vec![0u8; nf];
        let mut cur_gt = end_gt as u8;
        for f in (0..nf).rev() {
            let (in_gt, _) = parent[f + 1][cur_gt as usize];
            chosen_in_gts[f] = in_gt;
            cur_gt = in_gt;
        }

        let mut floor_orders = Vec::with_capacity(nf);
        let mut full_visit_order = Vec::new();
        for f in 0..nf {
            if let Some(opt) = &floor_edges[f].by_entry_gt[chosen_in_gts[f] as usize] {
                floor_orders.push((floor_edges[f].floor_name.clone(), opt.course_order.clone()));
                full_visit_order.extend(opt.visit_order.iter().cloned());
            }
        }

        Some(MacroPlan {
            start_gt_mod64: self.start_gt_mod64,
            end_gt_mod64: end_gt as u8,
            total_frames,
            baseline_frames,
            saved_frames: baseline_frames as i32 - total_frames as i32,
            total_extra_pad_frames,
            rng_canonicalized_from_floor: self.rng_canonicalization_floor(),
            floor_orders,
            full_visit_order,
        })
    }

    /// Demand-driven guidance: finds the highest-EV missing phase variant whose discovery
    /// unlocks the biggest frame drop given a candidate upstream speedup `upstream_save_frames`.
    pub fn highest_ev_missing_edge(
        &self,
        upstream_save_frames: u32,
    ) -> Option<MissingEdgeOpportunity> {
        let mut best: Option<MissingEdgeOpportunity> = None;
        for fl in &self.floors {
            for c in &fl.courses {
                if c.reachable_zero_pad_count >= 64 {
                    continue;
                }
                let target_gt =
                    ((c.baseline_entry_gt as i32 - (upstream_save_frames % 64) as i32).rem_euclid(64))
                        as u8;
                let already_zero_pad = c.by_entry_gt[target_gt as usize]
                    .as_ref()
                    .is_some_and(|o| o.extra_pad_frames == 0);
                if already_zero_pad {
                    continue;
                }
                // Compute cheapest menu-pad fallback to measure exact EV of discovering this variant.
                let min_pad = (1..64u8)
                    .find(|&p| {
                        let g = (target_gt + p) & 63;
                        c.by_entry_gt[g as usize]
                            .as_ref()
                            .is_some_and(|o| o.extra_pad_frames == 0)
                    })
                    .unwrap_or(63) as u32;
                let savings = upstream_save_frames.min(min_pad);
                let cand = MissingEdgeOpportunity {
                    floor_name: fl.floor_name.clone(),
                    course: c.course.clone(),
                    segment_name: c
                        .anchor_visit
                        .clone()
                        .unwrap_or_else(|| c.course.clone()),
                    target_gt_mod64: target_gt,
                    current_pass_count: c.reachable_zero_pad_count as u32,
                    potential_savings_frames: savings,
                };
                if best.as_ref().is_none_or(|b| {
                    (cand.potential_savings_frames, 64 - cand.current_pass_count)
                        > (b.potential_savings_frames, 64 - b.current_pass_count)
                }) {
                    best = Some(cand);
                }
            }
        }
        best
    }
}

// ---------------------------------------------------------------------------
// Concrete RoutePolicy Implementations + JSON-loadable RouteGraphSpec
// ---------------------------------------------------------------------------

/// Unconstrained policy admitting every port and segment.
#[derive(Clone, Debug, Default, Serialize, Deserialize)]
pub struct AllowAll {
    #[serde(default)]
    pub max_menu_pad_frames: u32,
}

impl AllowAll {
    pub fn new() -> Self {
        Self { max_menu_pad_frames: 0 }
    }

    pub fn with_max_menu_pad(mut self, max_frames: u32) -> Self {
        self.max_menu_pad_frames = max_frames;
        self
    }
}

impl RoutePolicy for AllowAll {
    fn name(&self) -> &str {
        "AllowAll"
    }

    fn admits_segment(
        &self,
        _cur: &PortState,
        _last_seg_id: Option<&str>,
        _seg: &Segment,
        _prec_index: &HashMap<String, usize>,
        _completed_prec_mask: u64,
    ) -> bool {
        true
    }

    fn max_menu_pad(&self, port: &PortState) -> u32 {
        if port.boundary_key.is_empty() {
            self.max_menu_pad_frames
        } else {
            0
        }
    }
}

/// Strict linear-order policy: only admits exact transitions along `order`.
#[derive(Clone, Debug, Serialize, Deserialize)]
pub struct FixedOrder {
    pub order: Vec<String>,
    #[serde(default)]
    pub max_menu_pad_frames: u32,
    #[serde(skip)]
    next_map: HashMap<String, String>,
}

impl FixedOrder {
    pub fn new<I, S>(order: I) -> Self
    where
        I: IntoIterator<Item = S>,
        S: Into<String>,
    {
        let order: Vec<String> = order.into_iter().map(Into::into).collect();
        let mut next_map = HashMap::new();
        if let Some(first) = order.first() {
            next_map.insert(String::new(), first.clone());
        }
        for w in order.windows(2) {
            next_map.insert(w[0].clone(), w[1].clone());
        }
        Self { order, max_menu_pad_frames: 0, next_map }
    }

    pub fn with_max_menu_pad(mut self, max_frames: u32) -> Self {
        self.max_menu_pad_frames = max_frames;
        self
    }
}

impl RoutePolicy for FixedOrder {
    fn name(&self) -> &str {
        "FixedOrder"
    }

    fn admits_segment(
        &self,
        _cur: &PortState,
        last_seg_id: Option<&str>,
        seg: &Segment,
        _prec_index: &HashMap<String, usize>,
        _completed_prec_mask: u64,
    ) -> bool {
        let key = last_seg_id.unwrap_or("");
        self.next_map.get(key).is_some_and(|expected| expected == &seg.id)
    }

    fn max_menu_pad(&self, port: &PortState) -> u32 {
        if port.boundary_key.is_empty() {
            self.max_menu_pad_frames
        } else {
            0
        }
    }

    fn tracks_last_segment(&self) -> bool {
        true
    }
}

/// Flexible floor-grouped / candidate-subset / precedence-DAG policy.
///
/// Decouples 16★ star-swap pools, 120★ floor-ordered groups, explicit precedence DAGs,
/// and `Archive` frontier progress scoring from the stateless Atlas.
#[derive(Clone, Debug, Default, Serialize, Deserialize)]
pub struct AllowedSubsets {
    #[serde(default)]
    pub allowed_segments: Option<HashSet<String>>,
    #[serde(default)]
    pub ordered_groups: Vec<GroupStage>,
    #[serde(default)]
    pub precedence: Vec<(String, String)>,
    #[serde(default)]
    pub allowed_transitions: Option<HashMap<String, HashSet<String>>>,
    #[serde(default)]
    pub max_menu_pad_frames: u32,
    #[serde(default)]
    pub menu_pad_zones: Option<HashSet<u32>>,
    /// Optional zone whitelist for `Archive::insert` port admission.
    #[serde(default)]
    pub allowed_zones: Option<HashSet<u32>>,
    /// Optional explicit per-zone progress bonus overriding legacy 16★ `stage_bonus`.
    #[serde(default)]
    pub zone_progress_bonus: HashMap<u32, i32>,
    /// When `true`, `route_progress` computes clean `keys * 1000 + stars * 20 + bonus`
    /// without the legacy 16★ `stars.min(15)` clamp!
    #[serde(default)]
    pub override_archive_progress: bool,
}

impl AllowedSubsets {
    pub fn unconstrained() -> Self {
        Self::default()
    }

    pub fn with_max_menu_pad(mut self, max_frames: u32) -> Self {
        self.max_menu_pad_frames = max_frames;
        self
    }

    pub fn with_allowed_segments<I, S>(mut self, ids: I) -> Self
    where
        I: IntoIterator<Item = S>,
        S: Into<String>,
    {
        self.allowed_segments = Some(ids.into_iter().map(Into::into).collect());
        self
    }

    pub fn with_ordered_groups(mut self, groups: Vec<GroupStage>) -> Self {
        self.ordered_groups = groups;
        self
    }

    pub fn with_precedence<I, A, B>(mut self, edges: I) -> Self
    where
        I: IntoIterator<Item = (A, B)>,
        A: Into<String>,
        B: Into<String>,
    {
        self.precedence = edges.into_iter().map(|(a, b)| (a.into(), b.into())).collect();
        self
    }

    pub fn with_allowed_transitions(mut self, edges: HashMap<String, HashSet<String>>) -> Self {
        self.allowed_transitions = Some(edges);
        self
    }

    pub fn with_allowed_zones(mut self, zones: impl IntoIterator<Item = u32>) -> Self {
        self.allowed_zones = Some(zones.into_iter().collect());
        self
    }

    pub fn with_archive_progress_override(mut self, zone_bonus: HashMap<u32, i32>) -> Self {
        self.zone_progress_bonus = zone_bonus;
        self.override_archive_progress = true;
        self
    }

    pub fn active_group_stage(&self, port: &PortState) -> Option<&str> {
        self.ordered_groups
            .iter()
            .find(|g| !g.is_complete(port))
            .map(|g| g.group.as_str())
    }
}

impl RoutePolicy for AllowedSubsets {
    fn name(&self) -> &str {
        "AllowedSubsets"
    }

    fn admits_port(&self, port: &PortState) -> bool {
        self.allowed_zones
            .as_ref()
            .is_none_or(|zs| zs.contains(&port.zone))
    }

    fn route_progress(&self, port: &PortState) -> Option<i32> {
        if !self.override_archive_progress {
            return None;
        }
        let group_idx = if self.ordered_groups.is_empty() {
            0i32
        } else {
            self.ordered_groups
                .iter()
                .position(|g| !g.is_complete(port))
                .unwrap_or(self.ordered_groups.len()) as i32
        };
        let bonus = self.zone_progress_bonus.get(&port.zone).copied().unwrap_or(0);
        // Clean monotonic score: NEVER clamps `stars.min(15)`!
        Some(
            (port.keys as i32) * 1000
                + (port.star_count as i32) * 20
                + i32::from(port.ddd_sub) * 10
                + group_idx * 50
                + bonus,
        )
    }

    fn admits_segment(
        &self,
        cur: &PortState,
        last_seg_id: Option<&str>,
        seg: &Segment,
        prec_index: &HashMap<String, usize>,
        completed_prec_mask: u64,
    ) -> bool {
        if let Some(wl) = &self.allowed_segments
            && !wl.contains(&seg.id)
        {
            return false;
        }
        if !self.ordered_groups.is_empty()
            && let Some(seg_group) = seg.group.as_deref()
        {
            match self.active_group_stage(cur) {
                Some(active) if active == seg_group => {}
                None if self.ordered_groups.last().is_some_and(|g| g.group == seg_group) => {}
                _ => return false,
            }
        }
        if let Some(trans) = &self.allowed_transitions {
            let key = last_seg_id.unwrap_or("");
            let Some(nexts) = trans.get(key) else {
                return false;
            };
            if !nexts.contains(&seg.id) {
                return false;
            }
        }
        for (before, after) in &self.precedence {
            if after == &seg.id
                && let Some(&bit) = prec_index.get(before)
                && ((completed_prec_mask >> bit) & 1) == 0
            {
                return false;
            }
        }
        true
    }

    fn max_menu_pad(&self, port: &PortState) -> u32 {
        if self.max_menu_pad_frames == 0 || !port.boundary_key.is_empty() {
            return 0;
        }
        if self
            .menu_pad_zones
            .as_ref()
            .is_none_or(|zs| zs.contains(&port.zone))
        {
            self.max_menu_pad_frames
        } else {
            0
        }
    }

    fn precedence_edges(&self) -> &[(String, String)] {
        &self.precedence
    }

    fn tracks_last_segment(&self) -> bool {
        self.allowed_transitions.is_some()
    }
}

/// Admits arbitrary reorderings WITHIN each course's painting-loop SCC while keeping
/// the macro course order strictly fixed.
#[derive(Clone, Debug, Serialize, Deserialize)]
pub struct CourseSccsOnly {
    /// Ordered sequence of `(course_name, required_bits_to_complete_course)`.
    pub course_stages: Vec<(String, StarMask)>,
    #[serde(default)]
    pub max_menu_pad_frames: u32,
}

impl CourseSccsOnly {
    pub fn new(course_stages: Vec<(String, StarMask)>) -> Self {
        Self { course_stages, max_menu_pad_frames: 0 }
    }

    pub fn with_max_menu_pad(mut self, max_frames: u32) -> Self {
        self.max_menu_pad_frames = max_frames;
        self
    }

    pub fn active_course(&self, port: &PortState) -> Option<&str> {
        self.course_stages
            .iter()
            .find(|(_, mask)| !crate::segment::star_bits_superset(&port.star_bits, mask))
            .map(|(c, _)| c.as_str())
    }
}

impl RoutePolicy for CourseSccsOnly {
    fn name(&self) -> &str {
        "CourseSccsOnly"
    }

    fn admits_segment(
        &self,
        cur: &PortState,
        _last_seg_id: Option<&str>,
        seg: &Segment,
        _prec_index: &HashMap<String, usize>,
        _completed_prec_mask: u64,
    ) -> bool {
        let Some(seg_course) = seg.course.as_deref() else {
            return true;
        };
        match self.active_course(cur) {
            Some(active) => active == seg_course,
            None => self.course_stages.last().is_some_and(|(c, _)| c == seg_course),
        }
    }

    fn max_menu_pad(&self, port: &PortState) -> u32 {
        if port.boundary_key.is_empty() {
            self.max_menu_pad_frames
        } else {
            0
        }
    }
}

/// JSON-loadable declarative route graph specification (cleanly decoupled from any Atlas JSON!).
#[derive(Clone, Debug, Serialize, Deserialize)]
pub struct RouteGraphSpec {
    pub name: String,
    pub goal: GoalMode,
    #[serde(default)]
    pub start_gt_mod64: u8,
    #[serde(default)]
    pub intro_frames: u32,
    #[serde(default)]
    pub floors: Vec<FloorSpecJson>,
    #[serde(default)]
    pub policy: AllowedSubsets,
}

#[derive(Clone, Debug, Serialize, Deserialize)]
pub struct FloorSpecJson {
    pub name: String,
    pub floor: CastleFloor,
    #[serde(default)]
    pub courses: Vec<CourseSpecJson>,
    #[serde(default = "default_hub_walk_frames")]
    pub default_hub_walk: u32,
    #[serde(default)]
    pub hub_walks: Vec<HubConnector>,
    #[serde(default)]
    pub course_precedence: Vec<(usize, usize)>,
}

fn default_hub_walk_frames() -> u32 {
    250
}

#[derive(Clone, Debug, Serialize, Deserialize)]
pub struct CourseSpecJson {
    pub course: String,
    #[serde(default)]
    pub level: Option<u16>,
    #[serde(default = "default_painting_loop_frames")]
    pub loop_frames: u32,
    pub visits: Vec<VisitSpecJson>,
    #[serde(default)]
    pub internal_precedence: Vec<(usize, usize)>,
}

fn default_painting_loop_frames() -> u32 {
    251
}

#[derive(Clone, Debug, Serialize, Deserialize)]
pub struct VisitSpecJson {
    pub name: String,
    pub duration: u32,
    #[serde(default)]
    pub entry_gt_mod64: u8,
    #[serde(default = "default_gt_period")]
    pub gt_period: u8,
    #[serde(default = "default_gt_mask")]
    pub gt_pass_mask: u64,
    #[serde(default)]
    pub rng_in: RngAcceptance,
    #[serde(default)]
    pub rng_out: RngTransition,
    #[serde(default)]
    pub hub_dial: Option<HubDial>,
}

fn default_gt_period() -> u8 {
    1
}

fn default_gt_mask() -> u64 {
    u64::MAX
}

impl RouteGraphSpec {
    pub fn from_json_str(raw: &str) -> Result<Self> {
        serde_json::from_str(raw).context("parsing RouteGraphSpec JSON")
    }

    pub fn from_json_file(path: impl AsRef<Path>) -> Result<Self> {
        let raw = std::fs::read_to_string(path.as_ref())
            .with_context(|| format!("reading {}", path.as_ref().display()))?;
        Self::from_json_str(&raw)
    }

    /// Compiles this declarative JSON spec into a solvable 3-Level [`NestedSccDag`].
    pub fn to_nested_scc_dag(
        &self,
        max_pad_per_visit: u32,
        strict_rng_pairs: bool,
    ) -> Result<NestedSccDag> {
        let mut floors = Vec::with_capacity(self.floors.len());
        for fl in &self.floors {
            let mut courses = Vec::with_capacity(fl.courses.len());
            for c in &fl.courses {
                let level = c
                    .level
                    .or_else(|| course_level_id(&c.course))
                    .unwrap_or(6);
                let mut visits = Vec::with_capacity(c.visits.len());
                for (vi, v) in c.visits.iter().enumerate() {
                    let (adds_bits, adds_stars) = parse_visit_stars(&v.name)
                        .unwrap_or(([0u8; 26], 1));
                    let entry_rng = v
                        .rng_in
                        .accepted_slice()
                        .and_then(|s| s.first().copied())
                        .unwrap_or(0);
                    visits.push(CourseVisit {
                        visit_idx: vi,
                        name: v.name.clone(),
                        level,
                        duration: v.duration,
                        entry_gt_mod64: v.entry_gt_mod64 & 63,
                        ref_exit_gt_mod64: ((v.entry_gt_mod64 as u32 + v.duration) % 64) as u8,
                        entry_rng,
                        ref_exit_rng: entry_rng,
                        gt_phase: GtPhaseSpec::new(v.gt_period, v.gt_pass_mask),
                        rng_in: v.rng_in.clone(),
                        rng_out: v.rng_out.clone(),
                        rng_pass_32: if v.rng_in.is_pinned() { 1 } else { 32 },
                        adds_bits,
                        adds_stars,
                        hub_dial: v.hub_dial.clone(),
                    });
                }
                let cscc = CourseScc {
                    course: c.course.clone(),
                    level,
                    floor: fl.floor,
                    painting_loop: PaintingLoopMeta::new(level, c.loop_frames),
                    visits,
                    internal_precedence: c.internal_precedence.clone(),
                };
                courses.push(cscc.solve_super_edge(max_pad_per_visit, strict_rng_pairs));
            }
            let mut hub_walks = BTreeMap::new();
            for hw in &fl.hub_walks {
                hub_walks.insert((hw.from_level, hw.to_level), hw.clone());
            }
            floors.push(FloorScc {
                floor_name: fl.name.clone(),
                floor: fl.floor,
                courses,
                hub_walks,
                default_hub_walk: fl.default_hub_walk,
                course_precedence: fl.course_precedence.clone(),
            });
        }
        let nf = floors.len();
        let mut adj = vec![Vec::new(); nf];
        for f in 0..nf.saturating_sub(1) {
            adj[f].push(f + 1);
        }
        Ok(NestedSccDag {
            macro_dag: CondensationDag::from_adj(nf, &adj),
            floors,
            inter_floor_walks: BTreeMap::new(),
            intro_frames: self.intro_frames,
            start_gt_mod64: self.start_gt_mod64 & 63,
        })
    }
}

impl RoutePolicy for RouteGraphSpec {
    fn name(&self) -> &str {
        &self.name
    }

    fn admits_port(&self, port: &PortState) -> bool {
        self.policy.admits_port(port)
    }

    fn route_progress(&self, port: &PortState) -> Option<i32> {
        self.policy.route_progress(port)
    }

    fn admits_segment(
        &self,
        cur: &PortState,
        last_seg_id: Option<&str>,
        seg: &Segment,
        prec_index: &HashMap<String, usize>,
        completed_prec_mask: u64,
    ) -> bool {
        self.policy
            .admits_segment(cur, last_seg_id, seg, prec_index, completed_prec_mask)
    }

    fn max_menu_pad(&self, port: &PortState) -> u32 {
        self.policy.max_menu_pad(port)
    }

    fn precedence_edges(&self) -> &[(String, String)] {
        self.policy.precedence_edges()
    }

    fn tracks_last_segment(&self) -> bool {
        self.policy.tracks_last_segment()
    }
}

// ---------------------------------------------------------------------------
// Comprehensive Unit & Stress Tests
// ---------------------------------------------------------------------------

#[cfg(test)]
mod tests {
    use super::*;
    use crate::objective::Tree;
    use crate::segment::{
        DialPoint, PortKey, SegmentGraph, extract_segments_from_trace, load_phase_rng_cache_file,
        pack_zone, single_star,
    };
    use obrrt_core::St;
    use sm64_binds::GamePad;

    const CASTLE_LOBBY: u32 = pack_zone(6, 1);
    const COURSE_WF: u32 = pack_zone(24, 1);
    const COURSE_BOB: u32 = pack_zone(9, 1);
    const COURSE_JRB: u32 = pack_zone(12, 1);
    const COURSE_THI: u32 = pack_zone(13, 1);
    const COURSE_SL: u32 = pack_zone(10, 1);
    const COURSE_WDW: u32 = pack_zone(11, 1);

    fn find_real_phase_cache() -> Option<std::path::PathBuf> {
        let candidates = [
            concat!(
                env!("CARGO_MANIFEST_DIR"),
                "/../runs/ds_swarm/shared_notes/phase_tails/full_120star_phase_rng_cache.json"
            ),
            concat!(
                env!("CARGO_MANIFEST_DIR"),
                "/../../../runs/ds_swarm/shared_notes/phase_tails/full_120star_phase_rng_cache.json"
            ),
            "/workspaces/sm64-combined/sm64-AI-binds/venturi/runs/ds_swarm/shared_notes/phase_tails/full_120star_phase_rng_cache.json",
        ];
        candidates
            .iter()
            .map(Path::new)
            .find(|p| p.exists())
            .map(|p| p.to_path_buf())
    }

    #[test]
    fn tarjan_scc_and_condensation_dag_is_topologically_valid() {
        // 0 <-> 1 (SCC A), 2 <-> 3 <-> 4 (SCC B), 5 (SCC C), edges A -> B -> C and A -> C.
        let adj = vec![
            vec![1, 2],    // 0
            vec![0, 5],    // 1
            vec![3],       // 2
            vec![4],       // 3
            vec![2, 5],    // 4
            vec![],        // 5
        ];
        let dag = CondensationDag::from_adj(6, &adj);
        assert_eq!(dag.sccs.len(), 3);
        assert_eq!(dag.sccs[0], vec![0, 1]);
        assert_eq!(dag.sccs[1], vec![2, 3, 4]);
        assert_eq!(dag.sccs[2], vec![5]);
        assert_eq!(dag.dag_edges[0], vec![1, 2]);
        assert_eq!(dag.dag_edges[1], vec![2]);
        assert!(dag.dag_edges[2].is_empty());
        assert!(dag.is_valid_topological_dag());
    }

    #[test]
    fn hub_dial_2d_pareto_frontier_prunes_dominated_and_composes_cleanly() {
        let mut dial = HubDial::new();
        // Zero-frame RNG dial to 0x3F3E (dgt=0) and a +4f phase-shifting dial to 0x3F3E (dgt=4).
        assert!(dial.insert_pareto(DialPoint::with_dgt(0, 0, 0x3F3E)));
        assert!(dial.insert_pareto(DialPoint::with_dgt(4, 4, 0x3F3E)));
        // Dominated: +64f gives same dgt=0 & same 0x3F3E -> must be rejected!
        assert!(!dial.insert_pareto(DialPoint::with_dgt(64, 0, 0x3F3E)));
        assert_eq!(dial.len(), 2);
        // Better dial at +2f for dgt=4 replaces +4f!
        assert!(dial.insert_pareto(DialPoint::with_dgt(2, 4, 0x3F3E)));
        assert_eq!(dial.len(), 2);
        assert_eq!(dial.zero_frame_options(0x1111, true, 0x3F3E).len(), 1);

        // Compose two relative dials cleanly without explosion.
        let d1 = HubDial::from_points([
            DialPoint::relative(0, 10),
            DialPoint::relative(2, 10), // different dgt (2 vs 0), both non-dominated
        ]);
        let d2 = HubDial::from_points([
            DialPoint::relative(0, 5),
            DialPoint::relative(4, 5),
        ]);
        let composed = d1.compose(&d2);
        // (0,0), (2,2), (4,4), (6,6) -> all 4 distinct dgt_mod64 values, each with rng_delta=15.
        assert_eq!(composed.len(), 4);
        assert!(composed.points.iter().all(|p| p.rng_delta == Some(15)));

        // Floor-safe menu pad enforces >= 10f act-selector minimum dwell (prevents 60-vs-50 JRB trap!).
        let pads = HubDial::floor_safe_menu_pads(20, 5, 16, 0);
        // 16f dwell with 10f floor => max trim is -6f (NOT -16f!).
        assert_eq!(pads.first().unwrap().0, -6);
        assert_eq!(pads.last().unwrap().0, 5);
    }

    #[test]
    fn opaque_rng_transition_blocks_downstream_pinned_without_hub_dial() {
        let mut g = SegmentGraph::new();
        let s1 = single_star(9, 0); // SL:S1
        let s5 = single_star(9, 4); // SL:S5
        let goal_bits = star_bits_union(&s1, &s5);

        // Non-commutative Opaque visit: cache only knows (0x1111, gt=0) -> 0x2222.
        // Starting from 0x9999 (miss!) marks `rng_known = false`!
        let mut cache = BTreeMap::new();
        cache.insert((0x1111, 0), 0x2222);
        g.add_segment(
            Segment::simple("SL_S1_opaque", CASTLE_LOBBY, CASTLE_LOBBY, 386)
                .with_stars(s1)
                .with_rng(RngAcceptance::Any, RngTransition::Opaque { out_by_in: cache }),
        );
        // Downstream RNG-pinned segment (needs 0x3F3E) with NO HubDial -> MUST FAIL after Opaque miss!
        g.add_segment(
            Segment::simple("SL_S5_pinned_no_dial", CASTLE_LOBBY, CASTLE_LOBBY, 1442)
                .with_stars(s5)
                .with_rng(RngAcceptance::pinned(0x3F3E), RngTransition::Invariant),
        );

        let start = PortState::new(CASTLE_LOBBY, 0, 0x9999);
        let goal = GoalMode::star_bitset(goal_bits);
        assert!(
            g.shortest_plan(&start, &goal, &AllowAll::new()).is_none(),
            "Opaque RNG miss must block downstream RNG-pinned segment when no HubDial is present"
        );

        // Now attach a 2D Pareto HubDial reaching 0x3F3E at +3f -> plan immediately succeeds!
        let dial = HubDial::from_points([DialPoint::absolute(3, 0x3F3E)]);
        g.add_segment(
            Segment::simple("SL_S5_pinned_with_dial", CASTLE_LOBBY, CASTLE_LOBBY, 1442)
                .with_stars(s5)
                .with_rng(RngAcceptance::pinned(0x3F3E), RngTransition::Invariant)
                .with_hub_dial(dial),
        );
        let plan = g
            .shortest_plan(&start, &goal, &AllowAll::new())
            .expect("HubDial must bridge Opaque -> Pinned");
        assert_eq!(plan.total_frames, 386 + 1442 + 3);
        assert_eq!(plan.total_dial_cost(), 3);
        assert_eq!(plan.segment_ids(), vec!["SL_S1_opaque", "SL_S5_pinned_with_dial"]);
    }

    #[test]
    fn scenario1_16star_cross_map_star_swap_never_reintroduces_replaced_star() {
        let wf_s1_bit = single_star(1, 0);
        let wf_s2_bit = single_star(1, 1);
        let bob_s1_bit = single_star(0, 0);

        let mut g = SegmentGraph::new();
        g.add_segment(
            Segment::simple("Enter_WF", CASTLE_LOBBY, COURSE_WF, 80).with_group("Floor1"),
        );
        g.add_segment(
            Segment::simple("WF:S1", COURSE_WF, CASTLE_LOBBY, 637)
                .with_stars(wf_s1_bit)
                .with_group("Floor1"),
        );
        g.add_segment(
            Segment::simple("WF:S2", COURSE_WF, CASTLE_LOBBY, 420)
                .with_stars(wf_s2_bit)
                .with_group("Floor1"),
        );

        let start = PortState::new(CASTLE_LOBBY, 10, 0x1234);
        let goal = GoalMode::StarCount {
            target_stars: 2,
            required_keys: 0,
            required_caps: 0,
            required_zone: Some(CASTLE_LOBBY),
        };
        let baseline_policy = AllowedSubsets::default()
            .with_ordered_groups(vec![GroupStage::by_stars("Floor1", 2)])
            .with_allowed_segments(["Enter_WF", "WF:S1", "WF:S2"]);

        let base_plan = g.shortest_plan(&start, &goal, &baseline_policy).expect("baseline");
        assert_eq!(base_plan.total_frames, 1217);

        g.add_segment(
            Segment::simple("Enter_BOB", CASTLE_LOBBY, COURSE_BOB, 70).with_group("Floor1"),
        );
        g.add_segment(
            Segment::simple("BOB:S1", COURSE_BOB, CASTLE_LOBBY, 530)
                .with_stars(bob_s1_bit)
                .with_group("Floor1"),
        );

        let swap_policy = AllowedSubsets::default()
            .with_ordered_groups(vec![GroupStage::by_stars("Floor1", 2)])
            .with_allowed_segments(["Enter_WF", "WF:S1", "WF:S2", "Enter_BOB", "BOB:S1"]);

        let swapped_plan = g.shortest_plan(&start, &goal, &swap_policy).expect("swapped");
        assert_eq!(swapped_plan.total_frames, 1100);
        let ids = swapped_plan.segment_ids();
        assert!(ids.contains(&"BOB:S1") && ids.contains(&"WF:S2") && !ids.contains(&"WF:S1"));
        assert_eq!(swapped_plan.final_port.gt_mod64, ((10 + 1100) % 64) as u8);
    }

    #[test]
    fn scenario2_120star_phase_tail_swap_unlocks_60f_without_menu_pad() {
        let z1_bit = single_star(21, 0);
        let jrb_bit = single_star(2, 6);
        let sl_bit = single_star(9, 6);
        let goal_bits = star_bits_union(&star_bits_union(&z1_bit, &jrb_bit), &sl_bit);

        let mut g = SegmentGraph::new();
        g.add_segment(
            Segment::simple("Zone1_base", CASTLE_LOBBY, COURSE_JRB, 1000)
                .with_stars(z1_bit)
                .with_group("Phase1"),
        );
        g.add_segment(
            Segment::simple("Zone1_fast", CASTLE_LOBBY, COURSE_JRB, 940)
                .with_stars(z1_bit)
                .with_group("Phase1"),
        );
        g.add_segment(
            Segment::simple("JRB_100c", COURSE_JRB, COURSE_SL, 503)
                .with_stars(jrb_bit)
                .with_group("Phase2")
                .with_gt_mask(2, 0x5555_5555_5555_5555)
                .with_rng(
                    RngAcceptance::pinned(0x1000),
                    RngTransition::Table {
                        out_by_in: BTreeMap::new(),
                        default_exit: Some(0x3F3E),
                    },
                ),
        );
        g.add_segment(
            Segment::simple("SL_100c_v0", COURSE_SL, CASTLE_LOBBY, 1442)
                .with_stars(sl_bit)
                .with_group("Phase3")
                .with_gt_mask(64, 1u64 << 31)
                .with_rng(
                    RngAcceptance::pinned(0x3F3E),
                    RngTransition::Table {
                        out_by_in: BTreeMap::from([((0x3F3E, 31), 0xFA24)]),
                        default_exit: Some(0xFA24),
                    },
                ),
        );

        let start = PortState::new(CASTLE_LOBBY, 0, 0x1000);
        let goal = GoalMode::StarBitset {
            target_bits: goal_bits,
            required_keys: 0,
            required_caps: 0,
            required_zone: Some(CASTLE_LOBBY),
        };
        let policy = AllowedSubsets::default()
            .with_ordered_groups(vec![
                GroupStage::by_bits("Phase1", z1_bit),
                GroupStage::by_bits("Phase2", star_bits_union(&z1_bit, &jrb_bit)),
                GroupStage::by_bits("Phase3", goal_bits),
            ])
            .with_max_menu_pad(63);

        let plan_a = g.shortest_plan(&start, &goal, &policy).expect("plan A");
        assert_eq!(plan_a.total_frames, 2945);

        g.add_segment(
            Segment::simple("SL_100c_dgt4", COURSE_SL, CASTLE_LOBBY, 1442)
                .with_stars(sl_bit)
                .with_group("Phase3")
                .with_gt_mask(64, 1u64 << 35)
                .with_rng(
                    RngAcceptance::pinned(0x3F3E),
                    RngTransition::Table {
                        out_by_in: BTreeMap::from([((0x3F3E, 35), 0xFA24)]),
                        default_exit: Some(0xFA24),
                    },
                ),
        );
        let plan_b = g.shortest_plan(&start, &goal, &policy).expect("plan B");
        assert_eq!(plan_b.total_frames, 2885);
        assert_eq!(plan_b.total_menu_pad(), 0);
        assert_eq!(plan_b.segment_ids(), vec!["Zone1_fast", "JRB_100c", "SL_100c_dgt4"]);
    }

    #[test]
    fn scenario3_mid_level_soft_lens_subsegment_splice() {
        let atlas_json = r#"{
            "kind": "Root",
            "params": { "grid_log2": 10 },
            "children": [
                {
                    "kind": "Stage",
                    "name": "Course_THI_Huge",
                    "params": { "level": 13, "area": 1 },
                    "children": [
                        {
                            "kind": "RngLens",
                            "name": "THI_95c_KoopaSplit",
                            "stitch_mode": "soft",
                            "params": {
                                "level": 13,
                                "area": 1,
                                "center": [-1200.0, 1024.0, 400.0],
                                "radius": 450.0,
                                "rng_buckets": 16,
                                "min_coins": 90,
                                "stitch": { "bridge_frames": 24, "rng_match": "bucket" }
                            }
                        }
                    ]
                }
            ]
        }"#;
        let tree = Tree::load(atlas_json).unwrap();
        let mut mid_st = St::default();
        mid_st.level = 13;
        mid_st.area = 1;
        mid_st.pos = [-1200.0, 1024.0, 400.0];
        mid_st.coins = 95;
        mid_st.rng_seed = 0x8A22;
        mid_st.global_timer = 13 + 1800;

        let (pk_ok, mode_ok) = tree.port_key(&mid_st, 0);
        assert!(mode_ok.is_soft());
        let mut bad_st = mid_st.clone();
        bad_st.rng_seed = 0x0001;
        let (pk_bad, _) = tree.port_key(&bad_st, 0);
        assert_ne!(pk_ok, pk_bad);

        let thi_bits = parse_visit_stars("THI:S3+THI:100c").unwrap().0;
        let mut g = SegmentGraph::new();
        g.add_segment(
            Segment::simple("THI_entry_to_95c", COURSE_THI, COURSE_THI, 1800)
                .with_ports(PortKey::empty(), pk_ok.clone()),
        );
        g.add_segment(
            Segment::simple("THI_95c_to_Koopa_base", COURSE_THI, CASTLE_LOBBY, 854)
                .with_stars(thi_bits)
                .with_stitch_mode(mode_ok)
                .with_ports(pk_ok.clone(), PortKey::empty()),
        );
        g.add_segment(
            Segment::simple("THI_95c_to_Koopa_overlap", COURSE_THI, CASTLE_LOBBY, 587)
                .with_stars(thi_bits)
                .with_stitch_mode(mode_ok)
                .with_ports(pk_ok, PortKey::empty()),
        );
        g.add_segment(
            Segment::simple("THI_95c_to_Koopa_wrong_rng", COURSE_THI, CASTLE_LOBBY, 400)
                .with_stars(thi_bits)
                .with_stitch_mode(mode_ok)
                .with_ports(pk_bad, PortKey::empty()),
        );

        let start = PortState::new(COURSE_THI, 13, 0x8A22);
        let goal = GoalMode::StarBitset {
            target_bits: thi_bits,
            required_keys: 0,
            required_caps: 0,
            required_zone: Some(CASTLE_LOBBY),
        };
        let plan = g.shortest_plan(&start, &goal, &AllowAll::new()).expect("splice");
        assert_eq!(plan.segment_ids(), vec!["THI_entry_to_95c", "THI_95c_to_Koopa_overlap"]);
        assert_eq!(plan.total_frames, 2654 - 267);
    }

    #[test]
    fn scenario4_real_120star_phase_cache_and_3level_nested_scc_dag() {
        let Some(cache_path) = find_real_phase_cache() else {
            eprintln!("skipped: untracked full_120star_phase_rng_cache.json not present in worktree");
            return;
        };

        // 1. Exact 200-segment composition & FixedOrder planning on the real 129,788f master.
        let (graph, start, goal, transitions, summary) =
            load_phase_rng_cache_file(&cache_path).expect("load cache");
        assert_eq!(summary.num_visits, 100);
        assert_eq!(summary.total_inputs, 129_788);
        assert_eq!(summary.gt_sensitive_visits, 16);
        assert_eq!(summary.rng_sensitive_visits, 32);
        assert_eq!(summary.commutative_rng_invariant_visits, 5);
        assert_eq!(summary.non_commutative_rng_invariant_visits, 63);

        let (final_port, total_frames) = graph
            .compose_sequence(&start, &summary.visit_seq_indices)
            .expect("0-error composition");
        assert_eq!(total_frames, 129_788);
        assert_eq!(final_port.star_count, 120);
        assert_eq!(final_port.gt_mod64, 61);
        assert_eq!(final_port.rng_seed, 0xd235);

        let seq_policy = AllowedSubsets::default().with_allowed_transitions(transitions);
        let plan = graph
            .shortest_plan(&start, &goal, &seq_policy)
            .expect("dijkstra 120-star");
        assert_eq!(plan.total_frames, 129_788);
        assert_eq!(plan.steps.len(), 200);

        // 2. 3-Level Nested SCC Condensation DAG on the real 100-visit cache!
        let (dag, courses) = NestedSccDag::from_phase_rng_cache_file(&cache_path, 0, true)
            .expect("build 3-level NestedSccDag");
        assert!(dag.macro_dag.is_valid_topological_dag());

        // Verify SL exact phase shifts:
        // - Strict RNG pairs (SL:S6 after SL:S5+SL:100c): 14/64 exact phases,
        //   max upstream save -24f via ['SL:S4'] before SL:S5+SL:100c, and -23f / -41 carrier via []!
        let sl = courses.iter().find(|c| c.course == "SL").expect("SL course");
        assert_eq!(sl.loop_frames, 251);
        assert_eq!(sl.anchor_visit.as_deref(), Some("SL:S5+SL:100c"));
        let sl_strict: Vec<&PhaseShiftEntry> =
            sl.phase_shifts.iter().filter(|s| s.rng_strict_ok).collect();
        assert_eq!(sl_strict.len(), 14, "SL must have 14/64 strict-RNG exact phases");
        assert!(
            sl_strict.iter().any(|s| s.upstream_save_mod64 == 24 && s.before_visits == vec!["SL:S4"]),
            "SL must recover exact -24f save via ['SL:S4'] before SL:S5+SL:100c"
        );
        assert!(
            sl_strict.iter().any(|s| s.upstream_save_mod64 == 23
                && s.carrier_shift_signed == -41
                && s.before_visits.is_empty()),
            "SL must recover exact -41 carrier (-23f save) via SL:S5+SL:100c FIRST"
        );

        // Verify CCM has 15/64 strict-RNG (keeping CCM:S3+100c before CCM:S2) and 29/64 relaxed phases!
        let ccm = courses.iter().find(|c| c.course == "CCM").expect("CCM course");
        assert_eq!(ccm.anchor_visit.as_deref(), Some("CCM:S2"));
        assert_eq!(ccm.reachable_zero_pad_count, 15);
        let (_, courses_relaxed) = NestedSccDag::from_phase_rng_cache_file(&cache_path, 0, false)
            .expect("build relaxed NestedSccDag");
        let ccm_relaxed = courses_relaxed.iter().find(|c| c.course == "CCM").expect("CCM relaxed");
        assert_eq!(ccm_relaxed.reachable_zero_pad_count, 29);
        let sl_relaxed = courses_relaxed.iter().find(|c| c.course == "SL").expect("SL relaxed");
        assert_eq!(sl_relaxed.reachable_zero_pad_count, 24);

        // Verify JRB achieves 64/64 legal entry phases via parity-flipping visit reorderings!
        let jrb = courses.iter().find(|c| c.course == "JRB").expect("JRB course");
        assert_eq!(jrb.reachable_zero_pad_count, 64);

        // Solve full 3-level MacroPlan cleanly!
        let macro_plan = dag.solve_macro_plan(None).expect("macro plan");
        assert_eq!(macro_plan.full_visit_order.len(), 100);
        assert!(macro_plan.total_frames <= macro_plan.baseline_frames);

        // Demand-driven EV guidance identifies SL (or CCM) missing phase variant for a -10f upstream win!
        let ev = dag.highest_ev_missing_edge(10).expect("missing edge EV");
        assert!(ev.potential_savings_frames > 0);
    }

    #[test]
    fn route_graph_spec_json_round_trip_and_policies_work() {
        let json = r#"{
            "name": "Upstairs_Swap_Test",
            "goal": { "mode": "star_count", "target_stars": 2 },
            "start_gt_mod64": 0,
            "floors": [
                {
                    "name": "Lobby_Test",
                    "floor": "lobby",
                    "default_hub_walk": 75,
                    "courses": [
                        {
                            "course": "WF",
                            "loop_frames": 251,
                            "visits": [
                                { "name": "WF:S1", "duration": 637 },
                                { "name": "WF:S2", "duration": 420 }
                            ]
                        },
                        {
                            "course": "BOB",
                            "loop_frames": 251,
                            "visits": [
                                { "name": "BOB:S1", "duration": 530 },
                                { "name": "BOB:S2", "duration": 410 }
                            ]
                        }
                    ]
                }
            ]
        }"#;
        let spec = RouteGraphSpec::from_json_str(json).expect("parse RouteGraphSpec");
        let dag = spec.to_nested_scc_dag(0, false).expect("compile NestedSccDag");
        assert!(dag.macro_dag.is_valid_topological_dag());
        // StarCount(2): BOB (530 + 251 + 410 = 1191) beats WF (637 + 251 + 420 = 1308)!
        let plan = dag.solve_macro_plan(Some(&[Some(2)])).expect("star count floor plan");
        assert_eq!(plan.floor_orders[0].1, vec!["BOB"]);
        assert_eq!(plan.total_frames, 75 + 1191);

        // Verify FixedOrder and CourseSccsOnly concrete policies!
        let fo = FixedOrder::new(["A", "B"]);
        let dummy_port = PortState::new(CASTLE_LOBBY, 0, 0);
        let seg_a = Segment::simple("A", CASTLE_LOBBY, CASTLE_LOBBY, 100).with_course("SL");
        let seg_b = Segment::simple("B", CASTLE_LOBBY, CASTLE_LOBBY, 100).with_course("WDW");
        let empty_prec = HashMap::new();
        assert!(fo.admits_segment(&dummy_port, None, &seg_a, &empty_prec, 0));
        assert!(!fo.admits_segment(&dummy_port, None, &seg_b, &empty_prec, 0));
        assert!(fo.admits_segment(&dummy_port, Some("A"), &seg_b, &empty_prec, 0));

        let cscc_pol = CourseSccsOnly::new(vec![
            ("SL".into(), single_star(9, 0)),
            ("WDW".into(), single_star(10, 0)),
        ]);
        assert!(cscc_pol.admits_segment(&dummy_port, None, &seg_a, &empty_prec, 0));
        assert!(!cscc_pol.admits_segment(&dummy_port, None, &seg_b, &empty_prec, 0));
        let mut after_sl = dummy_port.clone();
        after_sl.star_bits = single_star(9, 0);
        assert!(cscc_pol.admits_segment(&after_sl, None, &seg_b, &empty_prec, 0));
    }

    #[test]
    fn extract_trace_tracks_exit_from_level_and_modular_gt() {
        let atlas_json = r#"{
            "kind": "Root",
            "params": { "grid_log2": 10 },
            "children": [
                { "kind": "Stage", "name": "Lobby", "params": { "level": 6, "area": 1 } },
                { "kind": "Stage", "name": "TTM", "params": { "level": 36, "area": 1 } }
            ]
        }"#;
        let tree = Tree::load(atlas_json).unwrap();

        let mut s0 = St::default();
        s0.level = 6;
        s0.area = 1;
        s0.global_timer = 62;
        s0.rng_seed = 0x1111;

        let mut s1 = s0.clone();
        s1.global_timer = 63;

        let mut s2 = s1.clone();
        s2.level = 36;
        s2.area = 1;
        s2.global_timer = 64;
        s2.rng_seed = 0x2222;

        let mut s3 = s2.clone();
        s3.level = 6;
        s3.area = 1;
        s3.global_timer = 65;
        s3.stars = 1;
        s3.course_stars[11] = 1;
        s3.rng_seed = 0x3333;

        let pads = vec![GamePad::new(0, 0, 0); 3];
        let segs = extract_segments_from_trace(&[s0.clone(), s1, s2, s3], &pads, &tree, "test").unwrap();
        assert_eq!(segs.len(), 2);
        assert_eq!(segs[1].sets_exit_from_level, Some(36));

        let mut g = SegmentGraph::new();
        for s in segs {
            g.add_segment(s);
        }
        // Downstream segment requires ExitFromLevel == 36 and uses 2D Pareto HubDial (+7f -> 0x9999).
        let wdw_bit = single_star(10, 0);
        g.add_segment(
            Segment::simple("WDW_from_TTM", CASTLE_LOBBY, COURSE_WDW, 400)
                .with_stars(wdw_bit)
                .with_exit_from(Some(36), Some(0))
                .with_gt_mask(64, 1u64 << 8)
                .with_rng(
                    RngAcceptance::pinned(0x9999),
                    RngTransition::Table {
                        out_by_in: BTreeMap::new(),
                        default_exit: Some(0xABCD),
                    },
                )
                .with_hub_dial(HubDial::from_points([DialPoint::absolute(7, 0x9999)])),
        );

        let start = PortState::from_st(&s0, &tree);
        let goal = GoalMode::StarCount {
            target_stars: 2,
            required_keys: 0,
            required_caps: 0,
            required_zone: Some(COURSE_WDW),
        };
        let plan = g.shortest_plan(&start, &goal, &AllowAll::new()).expect("dialed plan");
        assert_eq!(plan.total_frames, 410);
        assert_eq!(plan.final_port.gt_mod64, 24);
        assert_eq!(plan.final_port.rng_seed, 0xABCD);
    }
}
