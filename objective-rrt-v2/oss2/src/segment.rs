//! Unified `BoundaryKey` + `Segment` Algebra and decoupled `RoutePolicy`.
//!
//! This module cleanly separates three layers that were previously tangled:
//! 1. **Atlas (`Tree`)** — local physical bucketing and declarative `BoundaryKey`
//!    projection (`Tree::boundary_key`), completely agnostic to global visit order.
//! 2. **Segment Algebra (`PortState`, `Segment`, `RngPolicy`)** — STRIPS-style
//!    edges between normalized boundary ports with exact modular `gt_mod64`
//!    (`gGlobalTimer & 63`) transition arithmetic and 64-bit survival masks.
//! 3. **Route Graph / Policy (`RoutePolicy`, `GroupStage`, `GoalMode`)** — high-level
//!    routing constraints (floor-grouped partial orders, candidate 16★ pools,
//!    precedence DAGs, allowed transitions) that prune the `120!` combinatorial
//!    explosion while reusing the exact same Atlas untouched.

use std::cmp::Ordering;
use std::collections::{BTreeMap, BinaryHeap, HashMap, HashSet};
use std::path::Path;
use std::sync::OnceLock;

use anyhow::{Context, Result, bail};
use obrrt_core::St;
use serde::Deserialize;
use sm64_binds::GamePad;

use crate::archive::Entry;
use crate::objective::Tree;

// ---------------------------------------------------------------------------
// Star bitset helpers (exact match to `St::collected() -> [u8; 26]`)
// ---------------------------------------------------------------------------

pub type StarMask = [u8; 26];

/// Sets a single star bit in a 26-byte SM64 `collected()` mask.
/// `byte_idx` is `0..25` for `course_stars[0..25]` (bit `0..6`, bit 6 = 100c),
/// or `25` for Castle Secret Stars (`save_flags >> 24`: bits `0..5`).
#[inline]
pub fn set_star_bit(mask: &mut StarMask, byte_idx: usize, bit: u8) {
    if byte_idx < 26 && bit < 7 {
        mask[byte_idx] |= 1u8 << bit;
    }
}

/// Returns a `StarMask` with a single star bit set.
#[inline]
pub fn single_star(byte_idx: usize, bit: u8) -> StarMask {
    let mut m = [0u8; 26];
    set_star_bit(&mut m, byte_idx, bit);
    m
}

/// True iff `a` and `b` share no collected star bits.
#[inline]
pub fn star_bits_disjoint(a: &StarMask, b: &StarMask) -> bool {
    a.iter().zip(b.iter()).all(|(&x, &y)| (x & y) == 0)
}

/// True iff `have` contains every star bit set in `want`.
#[inline]
pub fn star_bits_superset(have: &StarMask, want: &StarMask) -> bool {
    have.iter().zip(want.iter()).all(|(&h, &w)| (h & w) == w)
}

/// Bitwise union of two `StarMask`s.
#[inline]
pub fn star_bits_union(a: &StarMask, b: &StarMask) -> StarMask {
    let mut out = [0u8; 26];
    for i in 0..26 {
        out[i] = a[i] | b[i];
    }
    out
}

/// Number of stars set in `mask`.
#[inline]
pub fn star_bits_count(mask: &StarMask) -> u16 {
    mask.iter().map(|b| (b & 0x7f).count_ones() as u16).sum()
}

/// Maps a course prefix from visit labels (e.g. `"BOB"`, `"WF"`, `"VCUTM"`) to
/// its 0-based `course_stars` byte index (`0..24`).
pub fn course_byte_index(prefix: &str) -> Option<usize> {
    match prefix {
        "BOB" => Some(0),
        "WF" => Some(1),
        "JRB" => Some(2),
        "CCM" => Some(3),
        "BBH" => Some(4),
        "HMC" => Some(5),
        "LLL" => Some(6),
        "SSL" => Some(7),
        "DDD" => Some(8),
        "SL" => Some(9),
        "WDW" => Some(10),
        "TTM" => Some(11),
        "THI" => Some(12),
        "TTC" => Some(13),
        "RR" => Some(14),
        "BITDW" => Some(15),
        "BITFS" => Some(16),
        "BITS" => Some(17),
        "PSS" => Some(18),
        "COTMC" => Some(19),
        "TOTWC" => Some(20),
        "VCUTM" => Some(21),
        "WMOTR" => Some(22),
        "SA" => Some(23),
        _ => None,
    }
}

/// Parses a visit label like `"WF:S4+WF:100c"`, `"BOB:S1"`, or `"VCUTM:S1"`
/// into its exact SM64 `StarMask` and star count.
pub fn parse_visit_stars(label: &str) -> Result<(StarMask, u16)> {
    let mut mask = [0u8; 26];
    let mut count = 0u16;
    for part in label.split('+') {
        let part = part.trim();
        let Some((course, star)) = part.split_once(':') else {
            bail!("invalid visit star token `{part}` in `{label}`");
        };
        let byte_idx = course_byte_index(course)
            .ok_or_else(|| anyhow::anyhow!("unknown course prefix `{course}` in `{label}`"))?;
        let bit: u8 = if star.eq_ignore_ascii_case("100c") {
            6
        } else if let Some(rest) = star.strip_prefix('S').or_else(|| star.strip_prefix('s')) {
            let n: u8 = rest
                .parse()
                .with_context(|| format!("invalid star number `{star}` in `{label}`"))?;
            if !(1..=6).contains(&n) {
                bail!("star number out of 1..=6 in `{label}`");
            }
            n - 1
        } else {
            bail!("unsupported star suffix `{star}` in `{label}`");
        };
        if (mask[byte_idx] & (1u8 << bit)) == 0 {
            set_star_bit(&mut mask, byte_idx, bit);
            count += 1;
        }
    }
    Ok((mask, count))
}

// ---------------------------------------------------------------------------
// Fast exact SM64 `gRandomSeed16` advance over the 65,114-cycle
// ---------------------------------------------------------------------------

struct RngCycle {
    seq: Vec<u16>,
    pos: Vec<u32>,
}

fn rng_cycle() -> &'static RngCycle {
    static CYCLE: OnceLock<RngCycle> = OnceLock::new();
    CYCLE.get_or_init(|| {
        let mut pos = vec![u32::MAX; 65536];
        let mut seq = Vec::with_capacity(65114);
        let mut s = 0u16;
        while pos[s as usize] == u32::MAX {
            pos[s as usize] = seq.len() as u32;
            seq.push(s);
            s = obrrt_core::rng::random_u16(s);
        }
        RngCycle { seq, pos }
    })
}

/// Advances SM64's `gRandomSeed16` by `steps` calls to `random_u16` in O(1)
/// for all 65,114 main-cycle seeds (with exact direct stepping fallback for the
/// 422 off-cycle seeds).
pub fn advance_rng(mut seed: u16, steps: u16) -> u16 {
    if steps == 0 {
        return seed;
    }
    let c = rng_cycle();
    let idx = c.pos[seed as usize];
    if idx != u32::MAX {
        let next_idx = (idx as usize + steps as usize) % c.seq.len();
        return c.seq[next_idx];
    }
    for _ in 0..steps {
        seed = obrrt_core::rng::random_u16(seed);
    }
    seed
}

// ---------------------------------------------------------------------------
// Core Boundary + Segment Algebra
// ---------------------------------------------------------------------------

/// Packs `(level, area)` into the canonical OSS2 `zone` u32.
#[inline]
pub const fn pack_zone(level: u16, area: u8) -> u32 {
    ((level as u32) << 8) | (area as u32)
}

/// Normalized boundary node between segments.
///
/// Crucially tracks modular `gt_mod64` (`0..=63`) instead of absolute frame
/// count or `global_timer`, so segments remain reusable across reorderings and
/// upstream speedups.
#[derive(Clone, Debug, PartialEq, Eq, Hash)]
pub struct PortState {
    pub zone: u32,
    pub boundary_key: Vec<Entry>,
    pub caps: u8,
    pub keys: u8,
    pub ttc_speed: u8,
    /// Exact modular `gGlobalTimer & 63` (`0..=63`) — NEVER absolute `gt`!
    pub gt_mod64: u8,
    pub rng_seed: u16,
    pub star_count: u16,
    pub star_bits: StarMask,
}

impl PortState {
    pub fn new(zone: u32, gt_mod64: u8, rng_seed: u16) -> Self {
        Self {
            zone,
            boundary_key: Vec::new(),
            caps: 0,
            keys: 0,
            ttc_speed: 0,
            gt_mod64: gt_mod64 & 63,
            rng_seed,
            star_count: 0,
            star_bits: [0u8; 26],
        }
    }

    /// Projects a live SM64 `St` onto a normalized `PortState` using `Tree::boundary_key`.
    pub fn from_st(st: &St, tree: &Tree) -> Self {
        let star_bits = st.collected();
        Self {
            zone: pack_zone(st.level, st.area),
            boundary_key: tree.boundary_key(st),
            caps: (st.save_flags & 0x0E) as u8,
            keys: st.keys,
            ttc_speed: st.ttc_speed,
            gt_mod64: (st.global_timer & 63) as u8,
            rng_seed: st.rng_seed,
            star_count: st.stars.max(0) as u16,
            star_bits,
        }
    }
}

/// Category goal specification decoupled from the Atlas.
#[derive(Clone, Debug, PartialEq, Eq)]
pub enum GoalMode {
    /// Any-order star count target (e.g. 16★, 70★) — allows cross-map star swaps!
    StarCount {
        target_stars: u16,
        required_keys: u8,
        required_caps: u8,
        required_zone: Option<u32>,
    },
    /// Exact star bitset target (e.g. 120★) — every specified star bit must be collected!
    StarBitset {
        target_bits: StarMask,
        required_keys: u8,
        required_caps: u8,
        required_zone: Option<u32>,
    },
}

impl GoalMode {
    pub fn star_count(target_stars: u16) -> Self {
        Self::StarCount {
            target_stars,
            required_keys: 0,
            required_caps: 0,
            required_zone: None,
        }
    }

    pub fn star_bitset(target_bits: StarMask) -> Self {
        Self::StarBitset {
            target_bits,
            required_keys: 0,
            required_caps: 0,
            required_zone: None,
        }
    }

    pub fn satisfied(&self, port: &PortState) -> bool {
        match self {
            GoalMode::StarCount {
                target_stars,
                required_keys,
                required_caps,
                required_zone,
            } => {
                port.star_count >= *target_stars
                    && port.keys >= *required_keys
                    && (port.caps & *required_caps) == *required_caps
                    && required_zone.is_none_or(|z| port.zone == z)
            }
            GoalMode::StarBitset {
                target_bits,
                required_keys,
                required_caps,
                required_zone,
            } => {
                star_bits_superset(&port.star_bits, target_bits)
                    && port.keys >= *required_keys
                    && (port.caps & *required_caps) == *required_caps
                    && required_zone.is_none_or(|z| port.zone == z)
            }
        }
    }
}

/// How a segment depends on and transforms `gRandomSeed16`.
#[derive(Clone, Debug, PartialEq, Eq)]
pub enum RngPolicy {
    /// Segment succeeds for any entry `rng_seed`.
    /// If `burn` is `Some(k)`, exit RNG is `advance_rng(entry_rng, k)`.
    /// If `burn` is `None`, exit RNG is preserved (or opaque).
    Invariant { burn: Option<u16> },
    /// Segment requires `entry_rng` to be listed in `accepted_seeds`.
    /// `exit_map` maps `(entry_rng, entry_gt_mod64) -> exit_rng`, falling back to
    /// `default_exit_rng` or `entry_rng`.
    Pinned {
        accepted_seeds: Vec<u16>,
        exit_map: BTreeMap<(u16, u8), u16>,
        default_exit_rng: Option<u16>,
    },
    /// Entry RNG can be dialed in the castle hub before painting entry at an
    /// added frame cost up to `max_cost` (0 if `cur.rng_seed == target_seed`).
    HubDialable {
        target_seed: u16,
        max_cost: u32,
        exit_rng: u16,
    },
}

/// STRIPS-style edge between normalized [`PortState`]s.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct Segment {
    pub id: String,
    /// Optional logical group / floor name used by [`RoutePolicy`] (never touches the Atlas).
    pub group: Option<String>,
    pub entry_zone: u32,
    pub exit_zone: u32,
    /// Required entry `BoundaryKey` (empty for standard zone-entry ports; non-empty for mid-course `SoftFacet` ports).
    pub entry_boundary_key: Vec<Entry>,
    /// Output `BoundaryKey` produced at the end of this segment.
    pub exit_boundary_key: Vec<Entry>,
    pub requires_caps: u8,
    pub requires_keys: u8,
    pub requires_star_count: u16,
    /// Optional TTC clock speed precondition (`Some(s)` enforces `cur.ttc_speed == s`).
    pub requires_ttc_speed: Option<u8>,
    /// Optional TTC clock speed postcondition (`Some(s)` updates `next.ttc_speed = s`).
    pub sets_ttc_speed: Option<u8>,
    /// Stars that must NOT already be owned before executing this segment.
    pub requires_absent_bits: StarMask,
    /// Stars collected by this segment.
    pub adds_bits: StarMask,
    /// Number of stars added by this segment.
    pub adds_stars: u16,
    pub adds_caps: u8,
    pub adds_keys: u8,
    /// Segment duration `Δf` in frames (`exit_gt_mod64 = (entry_gt_mod64 + duration) % 64`).
    pub duration: u32,
    /// Minimal period `P` dividing 64 (`1, 2, 4, 8, 16, 32, 64`).
    pub gt_period: u8,
    /// 64-bit survival bitmask indexed by ABSOLUTE `entry_gt_mod64` (`0..=63`).
    pub gt_pass_mask: u64,
    pub rng_policy: RngPolicy,
    /// Optional controller inputs for WASM replay / spliced `.m64` export.
    pub inputs: Vec<GamePad>,
}

impl Segment {
    /// Builder for a standard zone-to-zone invariant segment with sensible defaults.
    pub fn simple(id: impl Into<String>, entry_zone: u32, exit_zone: u32, duration: u32) -> Self {
        Self {
            id: id.into(),
            group: None,
            entry_zone,
            exit_zone,
            entry_boundary_key: Vec::new(),
            exit_boundary_key: Vec::new(),
            requires_caps: 0,
            requires_keys: 0,
            requires_star_count: 0,
            requires_ttc_speed: None,
            sets_ttc_speed: None,
            requires_absent_bits: [0u8; 26],
            adds_bits: [0u8; 26],
            adds_stars: 0,
            adds_caps: 0,
            adds_keys: 0,
            duration,
            gt_period: 1,
            gt_pass_mask: u64::MAX,
            rng_policy: RngPolicy::Invariant { burn: None },
            inputs: Vec::new(),
        }
    }

    /// Sets this segment's collected star bitset (also sets `requires_absent_bits` and `adds_stars`).
    pub fn with_stars(mut self, bits: StarMask) -> Self {
        self.requires_absent_bits = bits;
        self.adds_bits = bits;
        self.adds_stars = star_bits_count(&bits);
        self
    }

    pub fn with_group(mut self, group: impl Into<String>) -> Self {
        self.group = Some(group.into());
        self
    }

    pub fn with_gt_mask(mut self, period: u8, abs_mask: u64) -> Self {
        self.gt_period = period;
        self.gt_pass_mask = abs_mask;
        self
    }

    pub fn with_rng_policy(mut self, policy: RngPolicy) -> Self {
        self.rng_policy = policy;
        self
    }

    pub fn with_boundary_keys(mut self, entry: Vec<Entry>, exit: Vec<Entry>) -> Self {
        self.entry_boundary_key = entry;
        self.exit_boundary_key = exit;
        self
    }

    /// Checks whether `gt_mod64` is admitted by `self.gt_pass_mask`.
    #[inline]
    pub fn admits_gt(&self, gt_mod64: u8) -> bool {
        ((self.gt_pass_mask >> (gt_mod64 & 63)) & 1) != 0
    }

    /// Checks all structural, monotonic, `BoundaryKey`, `gt_pass_mask`, and `RngPolicy`
    /// preconditions against `cur`.
    pub fn can_apply(&self, cur: &PortState) -> bool {
        self.apply_with_cost(cur).is_some()
    }

    /// Applies this segment to `cur`, returning the resulting `PortState` if all
    /// preconditions pass.
    pub fn apply(&self, cur: &PortState) -> Option<PortState> {
        self.apply_with_cost(cur).map(|(next, _)| next)
    }

    /// Applies this segment to `cur`, returning `(next_port, total_step_cost_frames)`
    /// (which equals `self.duration` plus any `HubDialable` RNG dial cost).
    pub fn apply_with_cost(&self, cur: &PortState) -> Option<(PortState, u32)> {
        if cur.zone != self.entry_zone {
            return None;
        }
        if cur.boundary_key != self.entry_boundary_key {
            return None;
        }
        if (cur.caps & self.requires_caps) != self.requires_caps {
            return None;
        }
        if cur.keys < self.requires_keys {
            return None;
        }
        if cur.star_count < self.requires_star_count {
            return None;
        }
        if let Some(req_ttc) = self.requires_ttc_speed
            && cur.ttc_speed != req_ttc
        {
            return None;
        }
        if !star_bits_disjoint(&cur.star_bits, &self.requires_absent_bits) {
            return None;
        }

        // Resolve RNG policy & effective entry `gt_mod64` (accounting for optional hub dialing).
        let (dial_cost, eff_entry_gt, next_rng) = match &self.rng_policy {
            RngPolicy::Invariant { burn } => {
                let g = cur.gt_mod64 & 63;
                if !self.admits_gt(g) {
                    return None;
                }
                let out_rng = match burn {
                    Some(steps) => advance_rng(cur.rng_seed, *steps),
                    None => cur.rng_seed,
                };
                (0u32, g, out_rng)
            }
            RngPolicy::Pinned {
                accepted_seeds,
                exit_map,
                default_exit_rng,
            } => {
                let g = cur.gt_mod64 & 63;
                if !self.admits_gt(g) {
                    return None;
                }
                if !accepted_seeds.contains(&cur.rng_seed) {
                    return None;
                }
                let out_rng = exit_map
                    .get(&(cur.rng_seed, g))
                    .copied()
                    .or(*default_exit_rng)
                    .unwrap_or(cur.rng_seed);
                (0u32, g, out_rng)
            }
            RngPolicy::HubDialable {
                target_seed,
                max_cost,
                exit_rng,
            } => {
                let cost = if cur.rng_seed == *target_seed { 0 } else { *max_cost };
                let g = ((cur.gt_mod64 as u32 + cost) % 64) as u8;
                if !self.admits_gt(g) {
                    return None;
                }
                (cost, g, *exit_rng)
            }
        };

        let next_gt = ((eff_entry_gt as u32 + self.duration) % 64) as u8;
        let next_bits = star_bits_union(&cur.star_bits, &self.adds_bits);
        let next_stars = cur.star_count.saturating_add(self.adds_stars);
        let next = PortState {
            zone: self.exit_zone,
            boundary_key: self.exit_boundary_key.clone(),
            caps: cur.caps | self.adds_caps,
            keys: cur.keys.saturating_add(self.adds_keys),
            ttc_speed: self.sets_ttc_speed.unwrap_or(cur.ttc_speed),
            gt_mod64: next_gt,
            rng_seed: next_rng,
            star_count: next_stars,
            star_bits: next_bits,
        };
        Some((next, self.duration.saturating_add(dial_cost)))
    }
}

// ---------------------------------------------------------------------------
// Decoupled Route Graph / Policy (`RoutePolicy`)
// ---------------------------------------------------------------------------

/// One floor or phase in a floor-grouped [`RoutePolicy`].
///
/// Segments belonging to `group` may be freely reordered within this stage,
/// while segments from later stages remain locked until this stage's completion
/// predicate is met — turning `120!` into independent small floor permutations
/// without touching the Atlas.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct GroupStage {
    pub group: String,
    pub min_stars_to_advance: u16,
    pub required_bits_to_advance: StarMask,
    pub required_keys_to_advance: u8,
}

impl GroupStage {
    pub fn by_stars(group: impl Into<String>, min_stars_to_advance: u16) -> Self {
        Self {
            group: group.into(),
            min_stars_to_advance,
            required_bits_to_advance: [0u8; 26],
            required_keys_to_advance: 0,
        }
    }

    pub fn by_bits(group: impl Into<String>, required_bits_to_advance: StarMask) -> Self {
        Self {
            group: group.into(),
            min_stars_to_advance: 0,
            required_bits_to_advance,
            required_keys_to_advance: 0,
        }
    }

    pub fn is_complete(&self, port: &PortState) -> bool {
        port.star_count >= self.min_stars_to_advance
            && port.keys >= self.required_keys_to_advance
            && star_bits_superset(&port.star_bits, &self.required_bits_to_advance)
    }
}

/// High-level routing policy separated cleanly from the stateless Atlas.
#[derive(Clone, Debug, Default)]
pub struct RoutePolicy {
    /// Optional whitelist of candidate segment IDs (e.g. candidate 16★ star swap pool).
    pub allowed_segments: Option<HashSet<String>>,
    /// Ordered sequence of floor/phase groups. Only the first incomplete stage
    /// (plus ungrouped connector segments) is admitted at any point.
    pub ordered_groups: Vec<GroupStage>,
    /// Explicit partial-order DAG edges `(before_seg_id, after_seg_id)`.
    pub precedence: Vec<(String, String)>,
    /// Optional explicit directed transition graph (`from_seg_id -> {to_seg_id}`).
    /// Use `""` (empty string) as the key for segments allowed from the initial port.
    pub allowed_transitions: Option<HashMap<String, HashSet<String>>>,
    /// Maximum synthetic menu/hub wait frames allowed per port to align `gt_mod64`
    /// (`0` disables synthetic menu padding).
    pub max_menu_pad_frames: u32,
    /// Optional set of zones where pause-menu waiting is legal (`None` = any zone with empty `boundary_key`).
    pub menu_pad_zones: Option<HashSet<u32>>,
}

impl RoutePolicy {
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

    /// Returns the index of the currently active [`GroupStage`] (the first incomplete stage).
    pub fn active_group_stage(&self, port: &PortState) -> Option<&str> {
        self.ordered_groups
            .iter()
            .find(|g| !g.is_complete(port))
            .map(|g| g.group.as_str())
    }

    /// Whether pause-menu padding is permitted at `port`.
    pub fn can_menu_pad(&self, port: &PortState) -> bool {
        if self.max_menu_pad_frames == 0 || !port.boundary_key.is_empty() {
            return false;
        }
        self.menu_pad_zones
            .as_ref()
            .is_none_or(|zs| zs.contains(&port.zone))
    }

    /// Whether `seg` is admitted from `(cur, last_seg_id, completed_prec_mask)` under this policy.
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
                // Once all ordered groups are complete, allow only segments in the final group.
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
}

// ---------------------------------------------------------------------------
// SegmentGraph & Shortest-Plan Dijkstra / Modular-Time DP
// ---------------------------------------------------------------------------

#[derive(Clone, Debug, PartialEq, Eq)]
pub enum PlanStep {
    Segment {
        seg_idx: usize,
        id: String,
        duration: u32,
        dial_cost: u32,
    },
    MenuPad {
        frames: u32,
    },
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub struct Plan {
    pub total_frames: u32,
    pub steps: Vec<PlanStep>,
    pub final_port: PortState,
    /// Number of Dijkstra states popped (useful to measure `RoutePolicy` pruning).
    pub states_expanded: usize,
}

impl Plan {
    pub fn segment_ids(&self) -> Vec<&str> {
        self.steps
            .iter()
            .filter_map(|s| match s {
                PlanStep::Segment { id, .. } => Some(id.as_str()),
                PlanStep::MenuPad { .. } => None,
            })
            .collect()
    }

    pub fn total_menu_pad(&self) -> u32 {
        self.steps
            .iter()
            .map(|s| match s {
                PlanStep::MenuPad { frames } => *frames,
                PlanStep::Segment { .. } => 0,
            })
            .sum()
    }
}

/// Collection of STRIPS-style segments indexed by `entry_zone` for fast planning.
#[derive(Clone, Debug, Default)]
pub struct SegmentGraph {
    pub segments: Vec<Segment>,
    by_entry_zone: HashMap<u32, Vec<usize>>,
}

#[derive(Clone, Debug, PartialEq, Eq, Hash)]
struct SearchState {
    port: PortState,
    /// Only populated when `RoutePolicy::allowed_transitions` is active.
    last_seg: Option<usize>,
    /// Bitmask of completed prerequisite segments mentioned in `RoutePolicy::precedence`.
    prec_mask: u64,
}

#[derive(Clone, Debug, Eq, PartialEq)]
struct HeapItem {
    cost: u32,
    state_id: usize,
}

impl Ord for HeapItem {
    fn cmp(&self, other: &Self) -> Ordering {
        other.cost.cmp(&self.cost).then_with(|| other.state_id.cmp(&self.state_id))
    }
}

impl PartialOrd for HeapItem {
    fn partial_cmp(&self, other: &Self) -> Option<Ordering> {
        Some(self.cmp(other))
    }
}

impl SegmentGraph {
    pub fn new() -> Self {
        Self::default()
    }

    pub fn add_segment(&mut self, seg: Segment) -> usize {
        let idx = self.segments.len();
        self.by_entry_zone.entry(seg.entry_zone).or_default().push(idx);
        self.segments.push(seg);
        idx
    }

    pub fn len(&self) -> usize {
        self.segments.len()
    }

    pub fn is_empty(&self) -> bool {
        self.segments.is_empty()
    }

    /// Verifies and composes an explicit ordered sequence of segment indices starting
    /// from `start`, returning the final `PortState` and total frame cost.
    pub fn compose_sequence(&self, start: &PortState, seq: &[usize]) -> Result<(PortState, u32)> {
        let mut cur = start.clone();
        let mut total = 0u32;
        for (step, &idx) in seq.iter().enumerate() {
            let seg = self
                .segments
                .get(idx)
                .ok_or_else(|| anyhow::anyhow!("step {step}: invalid segment index {idx}"))?;
            let Some((next, cost)) = seg.apply_with_cost(&cur) else {
                bail!(
                    "step {step} (`{}`): precondition failed at zone={:#x} gt={} rng={:#06x} stars={}",
                    seg.id,
                    cur.zone,
                    cur.gt_mod64,
                    cur.rng_seed,
                    cur.star_count
                );
            };
            cur = next;
            total = total.saturating_add(cost);
        }
        Ok((cur, total))
    }

    /// Shortest-path Dijkstra / DP over `(PortState, route_cursor)` supporting both
    /// `GoalMode::StarCount` (16★) and `GoalMode::StarBitset` (120★), exact modular
    /// `gt_mod64` arithmetic, optional `MenuPad` wait edges, and decoupled `RoutePolicy`.
    pub fn shortest_plan(
        &self,
        start: &PortState,
        goal: &GoalMode,
        policy: &RoutePolicy,
    ) -> Option<Plan> {
        let track_last = policy.allowed_transitions.is_some();
        let mut prec_index: HashMap<String, usize> = HashMap::new();
        for (before, _) in &policy.precedence {
            let next_bit = prec_index.len();
            if next_bit < 64 {
                prec_index.entry(before.clone()).or_insert(next_bit);
            }
        }

        let init_state = SearchState {
            port: start.clone(),
            last_seg: None,
            prec_mask: 0,
        };

        let mut state_ids: HashMap<SearchState, usize> = HashMap::new();
        let mut states: Vec<SearchState> = Vec::new();
        let mut dist: Vec<u32> = Vec::new();
        let mut parent: Vec<Option<(usize, PlanStep)>> = Vec::new();

        state_ids.insert(init_state.clone(), 0);
        states.push(init_state);
        dist.push(0);
        parent.push(None);

        let mut heap = BinaryHeap::new();
        heap.push(HeapItem { cost: 0, state_id: 0 });

        let mut expanded = 0usize;

        while let Some(HeapItem { cost, state_id }) = heap.pop() {
            if cost > dist[state_id] {
                continue;
            }
            expanded += 1;

            let cur_state = states[state_id].clone();
            if goal.satisfied(&cur_state.port) {
                let mut steps = Vec::new();
                let mut trace = state_id;
                while let Some((prev_id, step)) = &parent[trace] {
                    steps.push(step.clone());
                    trace = *prev_id;
                }
                steps.reverse();
                return Some(Plan {
                    total_frames: cost,
                    steps,
                    final_port: cur_state.port,
                    states_expanded: expanded,
                });
            }

            let last_seg_id = cur_state.last_seg.map(|i| self.segments[i].id.as_str());
            let Some(cand_idxs) = self.by_entry_zone.get(&cur_state.port.zone) else {
                continue;
            };

            let allow_pad = policy.can_menu_pad(&cur_state.port);
            let max_pad = if allow_pad {
                policy.max_menu_pad_frames.min(63)
            } else {
                0
            };

            for &seg_idx in cand_idxs {
                let seg = &self.segments[seg_idx];
                if !policy.admits_segment(
                    &cur_state.port,
                    last_seg_id,
                    seg,
                    &prec_index,
                    cur_state.prec_mask,
                ) {
                    continue;
                }

                // 1. Direct transition (0 menu-pad frames).
                if let Some((next_port, step_cost)) = seg.apply_with_cost(&cur_state.port) {
                    let next_prec = match prec_index.get(&seg.id) {
                        Some(&bit) => cur_state.prec_mask | (1u64 << bit),
                        None => cur_state.prec_mask,
                    };
                    let next_state = SearchState {
                        port: next_port,
                        last_seg: track_last.then_some(seg_idx),
                        prec_mask: next_prec,
                    };
                    let next_cost = cost.saturating_add(step_cost);
                    let dial_cost = step_cost.saturating_sub(seg.duration);
                    let step = PlanStep::Segment {
                        seg_idx,
                        id: seg.id.clone(),
                        duration: seg.duration,
                        dial_cost,
                    };
                    push_relax(
                        next_state,
                        next_cost,
                        state_id,
                        step,
                        &mut state_ids,
                        &mut states,
                        &mut dist,
                        &mut parent,
                        &mut heap,
                    );
                } else if max_pad > 0 {
                    // 2. If direct entry failed ONLY because of `gt_pass_mask`, find the
                    //    minimal pause-menu wait `k in 1..=max_pad` that aligns `gt_mod64`.
                    //    (Pause menu advances `gt_mod64` by `+k mod 64` while keeping `rng_seed` unchanged.)
                    for k in 1..=max_pad {
                        let mut padded = cur_state.port.clone();
                        padded.gt_mod64 = ((padded.gt_mod64 as u32 + k) % 64) as u8;
                        if seg.apply_with_cost(&padded).is_some() {
                            let pad_state = SearchState {
                                port: padded,
                                last_seg: cur_state.last_seg,
                                prec_mask: cur_state.prec_mask,
                            };
                            let pad_cost = cost.saturating_add(k);
                            push_relax(
                                pad_state,
                                pad_cost,
                                state_id,
                                PlanStep::MenuPad { frames: k },
                                &mut state_ids,
                                &mut states,
                                &mut dist,
                                &mut parent,
                                &mut heap,
                            );
                            break;
                        }
                    }
                }
            }
        }
        None
    }
}

#[allow(clippy::too_many_arguments)]
fn push_relax(
    next_state: SearchState,
    next_cost: u32,
    prev_id: usize,
    step: PlanStep,
    state_ids: &mut HashMap<SearchState, usize>,
    states: &mut Vec<SearchState>,
    dist: &mut Vec<u32>,
    parent: &mut Vec<Option<(usize, PlanStep)>>,
    heap: &mut BinaryHeap<HeapItem>,
) {
    if let Some(&nid) = state_ids.get(&next_state) {
        if next_cost < dist[nid] {
            dist[nid] = next_cost;
            parent[nid] = Some((prev_id, step));
            heap.push(HeapItem { cost: next_cost, state_id: nid });
        }
    } else {
        let nid = states.len();
        state_ids.insert(next_state.clone(), nid);
        states.push(next_state);
        dist.push(next_cost);
        parent.push(Some((prev_id, step)));
        heap.push(HeapItem { cost: next_cost, state_id: nid });
    }
}

// ---------------------------------------------------------------------------
// Extraction from real SM64 state traces (`&[St]` + `&[GamePad]` + `&Tree`)
// ---------------------------------------------------------------------------

/// Splits a continuous replay trace (`states[0..=N]`, `inputs[0..N]`) at every
/// zone change OR declarative `Tree::boundary_key` transition into STRIPS-style
/// [`Segment`]s preserving exact `gt_mod64`, `star_bits`, `caps`, `keys`, and `inputs`.
pub fn extract_segments_from_trace(
    states: &[St],
    inputs: &[GamePad],
    tree: &Tree,
    prefix: &str,
) -> Result<Vec<Segment>> {
    if states.len() < 2 {
        return Ok(Vec::new());
    }
    if inputs.len() + 1 < states.len() {
        bail!(
            "extract_segments_from_trace: need at least {} inputs for {} states (got {})",
            states.len() - 1,
            states.len(),
            inputs.len()
        );
    }
    let mut ports: Vec<PortState> = states.iter().map(|s| PortState::from_st(s, tree)).collect();
    let mut cuts = vec![0usize];
    for i in 1..ports.len() - 1 {
        let prev = &ports[i - 1];
        let cur = &ports[i];
        let boundary_changed = cur.zone != prev.zone
            || cur.boundary_key != prev.boundary_key
            || cur.star_bits != prev.star_bits
            || cur.keys != prev.keys
            || cur.caps != prev.caps;
        if boundary_changed && *cuts.last().unwrap() != i {
            cuts.push(i);
        }
    }
    if *cuts.last().unwrap() != ports.len() - 1 {
        cuts.push(ports.len() - 1);
    }

    let mut out = Vec::with_capacity(cuts.len().saturating_sub(1));
    for (k, w) in cuts.windows(2).enumerate() {
        let (a, b) = (w[0], w[1]);
        let start = &ports[a];
        let end = &ports[b];
        let mut adds_bits = [0u8; 26];
        for i in 0..26 {
            adds_bits[i] = end.star_bits[i] & !start.star_bits[i];
        }
        let adds_stars = end.star_count.saturating_sub(start.star_count);
        let duration = (b - a) as u32;
        let mut exit_map = BTreeMap::new();
        exit_map.insert((start.rng_seed, start.gt_mod64), end.rng_seed);
        out.push(Segment {
            id: format!("{prefix}_seg{k}"),
            group: None,
            entry_zone: start.zone,
            exit_zone: end.zone,
            entry_boundary_key: start.boundary_key.clone(),
            exit_boundary_key: end.boundary_key.clone(),
            requires_caps: start.caps,
            requires_keys: start.keys,
            requires_star_count: start.star_count,
            requires_ttc_speed: (start.zone >> 8 == 14).then_some(start.ttc_speed),
            sets_ttc_speed: Some(end.ttc_speed),
            requires_absent_bits: adds_bits,
            adds_bits,
            adds_stars,
            adds_caps: end.caps & !start.caps,
            adds_keys: end.keys.saturating_sub(start.keys),
            duration,
            gt_period: 64,
            gt_pass_mask: 1u64 << (start.gt_mod64 & 63),
            rng_policy: RngPolicy::Pinned {
                accepted_seeds: vec![start.rng_seed],
                exit_map,
                default_exit_rng: Some(end.rng_seed),
            },
            inputs: inputs[a..b].to_vec(),
        });
    }
    // Keep `ports` alive until extraction finishes.
    ports.clear();
    Ok(out)
}

// ---------------------------------------------------------------------------
// Loader for real `full_120star_phase_rng_cache.json` (100 real visits!)
// ---------------------------------------------------------------------------

#[derive(Deserialize)]
struct RawPhaseCache {
    inputs: u32,
    visits: Vec<RawVisit>,
}

#[derive(Deserialize)]
struct RawVisit {
    idx: usize,
    name: String,
    level: u16,
    entry_f: u32,
    exit_f: u32,
    duration: u32,
    stars_range: [u16; 2],
    entry_gt_mod64: u8,
    entry_rng: String,
    ref_exit_gt_mod64: u8,
    ref_exit_rng: String,
    ref_rng_burn: Option<u32>,
    gt_pass_count: u8,
    gt_pass_period: u8,
    gt_pass_mask_hex: String,
    rng_pass_32: u8,
    rng_burn_commutative: bool,
    gt_phases: serde_json::Value,
}

/// Diagnostic summary returned when loading `full_120star_phase_rng_cache.json`.
#[derive(Clone, Debug)]
pub struct PhaseCacheSummary {
    pub total_inputs: u32,
    pub num_visits: usize,
    pub num_hub_connectors: usize,
    pub gt_sensitive_visits: usize,
    pub rng_sensitive_visits: usize,
    pub commutative_rng_invariant_visits: usize,
    pub non_commutative_rng_invariant_visits: usize,
    pub visit_seq_indices: Vec<usize>,
}

fn parse_hex_u16(s: &str) -> Result<u16> {
    let trimmed = s.trim().trim_start_matches("0x").trim_start_matches("0X");
    u16::from_str_radix(trimmed, 16).with_context(|| format!("invalid hex u16 `{s}`"))
}

fn parse_hex_u64(s: &str) -> Result<u64> {
    let trimmed = s.trim().trim_start_matches("0x").trim_start_matches("0X");
    u64::from_str_radix(trimmed, 16).with_context(|| format!("invalid hex u64 `{s}`"))
}

/// Loads `full_120star_phase_rng_cache.json` into a [`SegmentGraph`] containing:
/// - 1 intro segment (`frame 0 -> visit[0].entry_f`)
/// - all 100 real course visits (converting relative `dgt` `gt_pass_mask_hex`
///   to absolute `gt_mod64` via `rel_mask.rotate_left(entry_gt_mod64 as u32)`)
/// - all 99 hub connector segments (including the 5 Castle Secret Stars earned
///   in the castle hub: Toads 1–3 and MIPS 1–2!)
///
/// Returns `(graph, start_port, goal_120, sequential_policy, summary)`.
pub fn load_phase_rng_cache_str(
    raw: &str,
) -> Result<(SegmentGraph, PortState, GoalMode, RoutePolicy, PhaseCacheSummary)> {
    let parsed: RawPhaseCache = serde_json::from_str(raw).context("parsing phase_rng_cache JSON")?;
    if parsed.visits.is_empty() {
        bail!("phase_rng_cache has 0 visits");
    }

    let mut graph = SegmentGraph::new();
    let mut seq = Vec::with_capacity(parsed.visits.len() * 2);
    let mut transitions: HashMap<String, HashSet<String>> = HashMap::new();

    // Canonical hub port zone (castle interior). Note: the cache JSON records
    // course entry `level` (`v.level`) but not the specific castle hub area
    // (6.1/6.2/6.3/16.1); we normalize hub ports to `pack_zone(6, 1)`.
    const HUB_ZONE: u32 = pack_zone(6, 1);

    let first = &parsed.visits[0];
    let first_entry_rng = parse_hex_u16(&first.entry_rng)?;
    let start_gt = ((first.entry_gt_mod64 as i32 - (first.entry_f % 64) as i32).rem_euclid(64)) as u8;
    let start_port = PortState::new(HUB_ZONE, start_gt, 0);

    // Intro segment: frame 0 -> visit[0].entry_f.
    let intro_id = "INTRO".to_string();
    let intro_seg = Segment {
        id: intro_id.clone(),
        group: Some("INTRO".into()),
        entry_zone: HUB_ZONE,
        exit_zone: pack_zone(first.level, 1),
        entry_boundary_key: Vec::new(),
        exit_boundary_key: Vec::new(),
        requires_caps: 0,
        requires_keys: 0,
        requires_star_count: 0,
        requires_ttc_speed: None,
        sets_ttc_speed: None,
        requires_absent_bits: [0u8; 26],
        adds_bits: [0u8; 26],
        adds_stars: 0,
        adds_caps: 0,
        adds_keys: 0,
        duration: first.entry_f,
        gt_period: 1,
        gt_pass_mask: u64::MAX,
        rng_policy: RngPolicy::Pinned {
            accepted_seeds: vec![0],
            exit_map: BTreeMap::from([((0, start_gt), first_entry_rng)]),
            default_exit_rng: Some(first_entry_rng),
        },
        inputs: Vec::new(),
    };
    let intro_idx = graph.add_segment(intro_seg);
    seq.push(intro_idx);
    transitions.entry(String::new()).or_default().insert(intro_id.clone());

    let mut prev_id = intro_id;
    let mut gt_sensitive = 0usize;
    let mut rng_sensitive = 0usize;
    let mut comm_inv = 0usize;
    let mut non_comm_inv = 0usize;
    let mut castle_secret_bit = 0u8;
    let mut all_goal_bits = [0u8; 26];

    for (i, v) in parsed.visits.iter().enumerate() {
        let entry_rng = parse_hex_u16(&v.entry_rng)?;
        let exit_rng = parse_hex_u16(&v.ref_exit_rng)?;
        let rel_mask = parse_hex_u64(&v.gt_pass_mask_hex)?;
        // CRITICAL: `gt_pass_mask_hex` in the phase cache is indexed by relative
        // `dgt = (gt - entry_gt_mod64) % 64`. Rotating left by `entry_gt_mod64`
        // converts it to absolute `gt_mod64` indexing!
        let abs_mask = rel_mask.rotate_left(v.entry_gt_mod64 as u32);

        if v.gt_pass_count < 64 {
            gt_sensitive += 1;
        }
        if v.rng_pass_32 < 32 {
            rng_sensitive += 1;
        } else if v.rng_burn_commutative {
            comm_inv += 1;
        } else {
            non_comm_inv += 1;
        }

        let (adds_bits, adds_stars) = parse_visit_stars(&v.name)?;
        all_goal_bits = star_bits_union(&all_goal_bits, &adds_bits);

        let mut exit_map = BTreeMap::new();
        exit_map.insert((entry_rng, v.entry_gt_mod64), exit_rng);
        if let Some(obj) = v.gt_phases.as_object() {
            for (dgt_str, entry) in obj {
                if entry.get("ok").and_then(|x| x.as_bool()) == Some(true)
                    && let Ok(dgt) = dgt_str.parse::<u8>()
                    && let Some(xr_s) = entry.get("exit_rng").and_then(|x| x.as_str())
                    && let Ok(xr) = parse_hex_u16(xr_s)
                {
                    let abs_gt = (v.entry_gt_mod64 + dgt) & 63;
                    exit_map.insert((entry_rng, abs_gt), xr);
                }
            }
        }

        let rng_policy = if v.rng_pass_32 == 32 && v.ref_rng_burn.is_some_and(|b| b <= u16::MAX as u32) {
            RngPolicy::Invariant {
                burn: v.ref_rng_burn.map(|b| b as u16),
            }
        } else {
            RngPolicy::Pinned {
                accepted_seeds: vec![entry_rng],
                exit_map,
                default_exit_rng: Some(exit_rng),
            }
        };

        let visit_id = format!("V{:03}_{}", v.idx, v.name);
        let seg = Segment {
            id: visit_id.clone(),
            group: Some(format!("L{}", v.level)),
            entry_zone: pack_zone(v.level, 1),
            exit_zone: HUB_ZONE,
            entry_boundary_key: Vec::new(),
            exit_boundary_key: Vec::new(),
            requires_caps: 0,
            requires_keys: 0,
            requires_star_count: v.stars_range[0],
            requires_ttc_speed: None,
            sets_ttc_speed: None,
            requires_absent_bits: adds_bits,
            adds_bits,
            adds_stars,
            adds_caps: 0,
            adds_keys: 0,
            duration: v.duration,
            gt_period: v.gt_pass_period,
            gt_pass_mask: abs_mask,
            rng_policy,
            inputs: Vec::new(),
        };
        let v_idx = graph.add_segment(seg);
        seq.push(v_idx);
        transitions.entry(prev_id).or_default().insert(visit_id.clone());
        prev_id = visit_id;

        // Add hub connector segment between visit[i] and visit[i + 1].
        if let Some(next_v) = parsed.visits.get(i + 1) {
            let hub_dur = next_v.entry_f.checked_sub(v.exit_f).ok_or_else(|| {
                anyhow::anyhow!(
                    "overlapping visit frames between {} (exit {}) and {} (entry {})",
                    v.name,
                    v.exit_f,
                    next_v.name,
                    next_v.entry_f
                )
            })?;
            let hub_stars = next_v.stars_range[0].saturating_sub(v.stars_range[1]);
            let mut hub_bits = [0u8; 26];
            for _ in 0..hub_stars {
                set_star_bit(&mut hub_bits, 25, castle_secret_bit);
                castle_secret_bit += 1;
            }
            all_goal_bits = star_bits_union(&all_goal_bits, &hub_bits);

            let next_entry_rng = parse_hex_u16(&next_v.entry_rng)?;
            let hub_id = format!("HUB_{:03}_to_{:03}", v.idx, next_v.idx);
            let hub_seg = Segment {
                id: hub_id.clone(),
                group: Some("HUB".into()),
                entry_zone: HUB_ZONE,
                exit_zone: pack_zone(next_v.level, 1),
                entry_boundary_key: Vec::new(),
                exit_boundary_key: Vec::new(),
                requires_caps: 0,
                requires_keys: 0,
                requires_star_count: v.stars_range[1],
                requires_ttc_speed: None,
                sets_ttc_speed: None,
                requires_absent_bits: hub_bits,
                adds_bits: hub_bits,
                adds_stars: hub_stars,
                adds_caps: 0,
                adds_keys: 0,
                duration: hub_dur,
                gt_period: 1,
                gt_pass_mask: u64::MAX,
                rng_policy: RngPolicy::Pinned {
                    accepted_seeds: vec![exit_rng],
                    exit_map: BTreeMap::from([((exit_rng, v.ref_exit_gt_mod64), next_entry_rng)]),
                    default_exit_rng: Some(next_entry_rng),
                },
                inputs: Vec::new(),
            };
            let h_idx = graph.add_segment(hub_seg);
            seq.push(h_idx);
            transitions.entry(prev_id).or_default().insert(hub_id.clone());
            prev_id = hub_id;
        }
    }

    let goal = GoalMode::StarBitset {
        target_bits: all_goal_bits,
        required_keys: 0,
        required_caps: 0,
        required_zone: Some(HUB_ZONE),
    };
    let policy = RoutePolicy::default().with_allowed_transitions(transitions);
    let summary = PhaseCacheSummary {
        total_inputs: parsed.inputs,
        num_visits: parsed.visits.len(),
        num_hub_connectors: parsed.visits.len().saturating_sub(1),
        gt_sensitive_visits: gt_sensitive,
        rng_sensitive_visits: rng_sensitive,
        commutative_rng_invariant_visits: comm_inv,
        non_commutative_rng_invariant_visits: non_comm_inv,
        visit_seq_indices: seq,
    };
    Ok((graph, start_port, goal, policy, summary))
}

pub fn load_phase_rng_cache_file(
    path: impl AsRef<Path>,
) -> Result<(SegmentGraph, PortState, GoalMode, RoutePolicy, PhaseCacheSummary)> {
    let raw = std::fs::read_to_string(path.as_ref())
        .with_context(|| format!("reading {}", path.as_ref().display()))?;
    load_phase_rng_cache_str(&raw)
}

// ---------------------------------------------------------------------------
// Stress Tests covering all 4 real scenarios + RoutePolicy separation
// ---------------------------------------------------------------------------

#[cfg(test)]
mod tests {
    use super::*;

    const CASTLE_LOBBY: u32 = pack_zone(6, 1);
    const COURSE_WF: u32 = pack_zone(24, 1);
    const COURSE_BOB: u32 = pack_zone(9, 1);
    const COURSE_JRB: u32 = pack_zone(12, 1);
    const COURSE_THI: u32 = pack_zone(13, 1);
    const COURSE_SL: u32 = pack_zone(10, 1);
    const COURSE_WDW: u32 = pack_zone(11, 1);

    /// Scenario 1: 16★ cross-map star swap using `GoalMode::StarCount` + decoupled `RoutePolicy`.
    ///
    /// Start with a baseline route using `WF:S1` (717f); add a faster alternative `BOB:S1` (600f)
    /// on a completely different map (`level 9` vs `level 24`), reusing the exact same Atlas untouched.
    /// Verify `SegmentGraph` swaps `WF:S1` out for `BOB:S1`, saves 117f, never reintroduces `WF:S1`,
    /// and never double-counts `BOB:S1`!
    #[test]
    fn scenario1_16star_cross_map_star_swap_never_reintroduces_replaced_star() {
        let wf_s1_bit = single_star(1, 0); // WF:S1
        let wf_s2_bit = single_star(1, 1); // WF:S2
        let bob_s1_bit = single_star(0, 0); // BOB:S1

        let mut g = SegmentGraph::new();
        // Lobby -> WF -> Lobby (baseline route: WF:S1 = 717f total, WF:S2 = 500f total).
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
        let baseline_policy = RoutePolicy::default()
            .with_ordered_groups(vec![GroupStage::by_stars("Floor1", 2)])
            .with_allowed_segments(["Enter_WF", "WF:S1", "WF:S2"]);

        let base_plan = g.shortest_plan(&start, &goal, &baseline_policy).expect("baseline plan");
        // WF:S1 (80+637=717) + WF:S2 (80+420=500) = 1217f.
        assert_eq!(base_plan.total_frames, 1217);
        assert!(base_plan.segment_ids().contains(&"WF:S1"));
        assert!(base_plan.segment_ids().contains(&"WF:S2"));

        // Now add a faster cross-map alternative: BOB:S1 (Enter_BOB 70f + BOB:S1 530f = 600f total).
        g.add_segment(
            Segment::simple("Enter_BOB", CASTLE_LOBBY, COURSE_BOB, 70).with_group("Floor1"),
        );
        g.add_segment(
            Segment::simple("BOB:S1", COURSE_BOB, CASTLE_LOBBY, 530)
                .with_stars(bob_s1_bit)
                .with_group("Floor1"),
        );

        // Expand ONLY the decoupled RoutePolicy candidate pool (same Atlas untouched!).
        let swap_policy = RoutePolicy::default()
            .with_ordered_groups(vec![GroupStage::by_stars("Floor1", 2)])
            .with_allowed_segments(["Enter_WF", "WF:S1", "WF:S2", "Enter_BOB", "BOB:S1"]);

        let swapped_plan = g.shortest_plan(&start, &goal, &swap_policy).expect("swapped plan");
        // Expected: BOB:S1 (600f) + WF:S2 (500f) = 1100f (-117f exact savings!).
        assert_eq!(swapped_plan.total_frames, 1100);
        let ids = swapped_plan.segment_ids();
        assert!(ids.contains(&"BOB:S1"), "must pick faster BOB:S1: {ids:?}");
        assert!(ids.contains(&"WF:S2"), "must keep WF:S2: {ids:?}");
        assert!(!ids.contains(&"WF:S1"), "must NEVER reintroduce WF:S1: {ids:?}");
        assert_eq!(
            ids.iter().filter(|&&x| x == "BOB:S1").count(),
            1,
            "requires_absent_bits must prevent double-collecting BOB:S1"
        );
        assert_eq!(swapped_plan.final_port.star_count, 2);
        assert_eq!(
            swapped_plan.final_port.gt_mod64,
            ((10 + 1100) % 64) as u8,
            "exact modular gt_mod64 arithmetic"
        );
    }

    /// Scenario 2: 120★ `(gt % P, rng)` phase-tail swap & floor-grouped reordering.
    ///
    /// Chain: `Zone1 (-60f faster variant)` -> `JRB (mod 2)` -> `SL:100c (mod 64, 1 variant vs 2 variants)`.
    /// - With only 1 `SL:100c` variant (requires `gt_mod64 == 31`), taking the `-60f` faster `Zone1`
    ///   arrives at `gt_mod64 == (31 - 60) % 64 == 35` (`dgt = +4` mod 64), forcing `+60f` menu-pad
    ///   (zero net gain!).
    /// - Adding ONE `SL:100c` phase-tail variant at `dgt = +4` (`gt_mod64 == 35`) immediately unlocks
    ///   the full `-60f` timesave with `0` menu-pad frames and exact `(gt_in + Δf) % 64` arithmetic!
    #[test]
    fn scenario2_120star_phase_tail_swap_unlocks_60f_without_menu_pad() {
        let z1_bit = single_star(21, 0); // VCUTM:S1
        let jrb_bit = single_star(2, 6); // JRB:100c
        let sl_bit = single_star(9, 6); // SL:100c
        let goal_bits = star_bits_union(&star_bits_union(&z1_bit, &jrb_bit), &sl_bit);

        // Start at gt_mod64 = 0, rng = 0x1000.
        // Baseline Zone1 duration = 1000f -> exit gt_mod64 = 1000 % 64 = 40.
        // Fast Zone1 duration     =  940f (-60f!) -> exit gt_mod64 = 940 % 64 = 44 (dgt = +4!).
        // JRB (mod 2: accepts even gt_mod64, mask = 0x5555_5555_5555_5555) duration = 503f (503 % 64 = 55):
        //   From gt=40 -> (40 + 55) % 64 = 31!
        //   From gt=44 -> (44 + 55) % 64 = 35! (dgt = +4!)
        // SL:100c baseline accepts ONLY gt_mod64 == 31 (1 << 31) and RNG 0x3F3E, duration = 1442f.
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
                .with_rng_policy(RngPolicy::Pinned {
                    accepted_seeds: vec![0x1000],
                    exit_map: BTreeMap::new(),
                    default_exit_rng: Some(0x3F3E),
                }),
        );
        g.add_segment(
            Segment::simple("SL_100c_v0", COURSE_SL, CASTLE_LOBBY, 1442)
                .with_stars(sl_bit)
                .with_group("Phase3")
                .with_gt_mask(64, 1u64 << 31)
                .with_rng_policy(RngPolicy::Pinned {
                    accepted_seeds: vec![0x3F3E],
                    exit_map: BTreeMap::from([((0x3F3E, 31), 0xFA24)]),
                    default_exit_rng: Some(0xFA24),
                }),
        );

        let start = PortState::new(CASTLE_LOBBY, 0, 0x1000);
        let goal = GoalMode::StarBitset {
            target_bits: goal_bits,
            required_keys: 0,
            required_caps: 0,
            required_zone: Some(CASTLE_LOBBY),
        };
        let policy = RoutePolicy::default()
            .with_ordered_groups(vec![
                GroupStage::by_bits("Phase1", z1_bit),
                GroupStage::by_bits("Phase2", star_bits_union(&z1_bit, &jrb_bit)),
                GroupStage::by_bits("Phase3", goal_bits),
            ])
            .with_max_menu_pad(63);

        // Case A: Only 1 SL:100c variant -> taking Zone1_fast (-60f) would need +60f menu-pad
        // (from gt=35 wrap to gt=31 = +60f), so total time CANNOT beat 1000 + 503 + 1442 = 2945f!
        let plan_a = g.shortest_plan(&start, &goal, &policy).expect("plan A");
        assert_eq!(plan_a.total_frames, 2945, "with 1 SL variant, net gain must be 0f");
        assert_eq!(plan_a.final_port.gt_mod64, (2945 % 64) as u8);

        // Even if we force Zone1_fast only, the planner MUST insert +60f menu-pad (zero net gain).
        let fast_only_policy = policy
            .clone()
            .with_allowed_segments(["Zone1_fast", "JRB_100c", "SL_100c_v0"]);
        let plan_forced = g.shortest_plan(&start, &goal, &fast_only_policy).expect("forced fast plan");
        assert_eq!(plan_forced.total_menu_pad(), 60, "must insert +60f menu-pad to wrap gt 35 -> 31");
        assert_eq!(plan_forced.total_frames, 2945, "zero net gain without phase-tail variant");

        // Case B: Add ONE SL:100c phase-tail variant at dgt=+4 (gt_mod64 == 35), same 1442f duration!
        g.add_segment(
            Segment::simple("SL_100c_dgt4", COURSE_SL, CASTLE_LOBBY, 1442)
                .with_stars(sl_bit)
                .with_group("Phase3")
                .with_gt_mask(64, 1u64 << 35)
                .with_rng_policy(RngPolicy::Pinned {
                    accepted_seeds: vec![0x3F3E],
                    exit_map: BTreeMap::from([((0x3F3E, 35), 0xFA24)]),
                    default_exit_rng: Some(0xFA24),
                }),
        );

        let plan_b = g.shortest_plan(&start, &goal, &policy).expect("plan B");
        assert_eq!(plan_b.total_frames, 2885, "adding 1 phase-tail variant immediately saves -60f!");
        assert_eq!(plan_b.total_menu_pad(), 0, "0 menu-pad frames needed");
        assert_eq!(plan_b.segment_ids(), vec!["Zone1_fast", "JRB_100c", "SL_100c_dgt4"]);
        assert_eq!(plan_b.final_port.gt_mod64, ((35 + 1442) % 64) as u8);
        assert_eq!(plan_b.final_port.rng_seed, 0xFA24);
    }

    /// Demonstrates decoupled `RoutePolicy::ordered_groups` pruning combinatorial state
    /// space on same-floor course reordering while reusing the exact same Atlas untouched.
    #[test]
    fn route_policy_floor_groups_prune_factorial_reordering_explosion() {
        let mut g = SegmentGraph::new();
        let floor1_stars = [single_star(1, 0), single_star(0, 0), single_star(3, 0)]; // WF, BOB, CCM
        let floor2_stars = [single_star(11, 0), single_star(9, 0), single_star(10, 0)]; // TTM, SL, WDW

        let f1_mask = star_bits_union(&star_bits_union(&floor1_stars[0], &floor1_stars[1]), &floor1_stars[2]);
        let f2_mask = star_bits_union(&star_bits_union(&floor2_stars[0], &floor2_stars[1]), &floor2_stars[2]);
        let all_mask = star_bits_union(&f1_mask, &f2_mask);

        // Floor 1 courses (all mod-1 invariant except CCM prefers even gt_mod64 -> reorders CCM first!).
        g.add_segment(
            Segment::simple("F1_WF", CASTLE_LOBBY, CASTLE_LOBBY, 501) // odd duration
                .with_stars(floor1_stars[0])
                .with_group("Floor1"),
        );
        g.add_segment(
            Segment::simple("F1_BOB", CASTLE_LOBBY, CASTLE_LOBBY, 400)
                .with_stars(floor1_stars[1])
                .with_group("Floor1"),
        );
        g.add_segment(
            Segment::simple("F1_CCM_even", CASTLE_LOBBY, CASTLE_LOBBY, 300)
                .with_stars(floor1_stars[2])
                .with_group("Floor1")
                .with_gt_mask(2, 0x5555_5555_5555_5555),
        );
        // Floor 2 courses.
        g.add_segment(
            Segment::simple("F2_TTM", CASTLE_LOBBY, CASTLE_LOBBY, 350)
                .with_stars(floor2_stars[0])
                .with_group("Floor2"),
        );
        g.add_segment(
            Segment::simple("F2_SL", CASTLE_LOBBY, CASTLE_LOBBY, 420)
                .with_stars(floor2_stars[1])
                .with_group("Floor2"),
        );
        g.add_segment(
            Segment::simple("F2_WDW", CASTLE_LOBBY, CASTLE_LOBBY, 380)
                .with_stars(floor2_stars[2])
                .with_group("Floor2"),
        );

        let start = PortState::new(CASTLE_LOBBY, 0, 0);
        let goal = GoalMode::star_bitset(all_mask);

        let unpruned = RoutePolicy::unconstrained().with_max_menu_pad(1);
        let floor_grouped = RoutePolicy::default()
            .with_ordered_groups(vec![
                GroupStage::by_bits("Floor1", f1_mask),
                GroupStage::by_bits("Floor2", all_mask),
            ])
            .with_max_menu_pad(1);

        let p_unpruned = g.shortest_plan(&start, &goal, &unpruned).expect("unpruned");
        let p_grouped = g.shortest_plan(&start, &goal, &floor_grouped).expect("grouped");

        // Both find the exact optimal 0-pad ordering (2351f), because CCM runs before WF's odd duration!
        assert_eq!(p_unpruned.total_frames, 2351);
        assert_eq!(p_grouped.total_frames, 2351);
        assert_eq!(p_grouped.total_menu_pad(), 0);
        // Floor grouping expands strictly fewer states than unconstrained 6! subset DP!
        assert!(
            p_grouped.states_expanded < p_unpruned.states_expanded,
            "floor-grouped policy must prune search space: grouped={} vs unpruned={}",
            p_grouped.states_expanded,
            p_unpruned.states_expanded
        );
        // Verify Floor 1 always completes strictly before any Floor 2 segment starts.
        let ids = p_grouped.segment_ids();
        let last_f1 = ids.iter().rposition(|s| s.starts_with("F1_")).unwrap();
        let first_f2 = ids.iter().position(|s| s.starts_with("F2_")).unwrap();
        assert!(last_f1 < first_f2, "Floor1 must finish before Floor2: {ids:?}");
    }

    /// Scenario 3: Mid-level `SoftFacet` sub-segment splice using real `Tree::boundary_key`.
    ///
    /// Split a THI visit at a `boundary: true` `RngLens` mid-level facet (`THI 95c -> Koopa`),
    /// replace just the second sub-segment with a `-267f` overlap segment, and verify exact
    /// `BoundaryKey` chaining (and rejection when the RNG bucket mismatches!).
    #[test]
    fn scenario3_mid_level_soft_facet_subsegment_splice() {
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
                            "boundary": true,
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
        assert!(tree.is_boundary(2), "THI_95c_KoopaSplit must be a boundary facet");

        // Synthetic mid-level state right at THI 95c choke before Koopa finish.
        let mut mid_st = St::default();
        mid_st.level = 13;
        mid_st.area = 1;
        mid_st.pos = [-1200.0, 1024.0, 400.0];
        mid_st.coins = 95;
        mid_st.rng_seed = 0x8A22;
        mid_st.global_timer = 13 + 1800;

        let bkey_ok = tree.boundary_key(&mid_st);
        assert!(
            bkey_ok.iter().any(|e| e.0 == 2 && e.1 == 0),
            "BoundaryKey must include THI_95c_KoopaSplit rng bucket: {bkey_ok:?}"
        );

        // Also compute a mismatched BoundaryKey with a different RNG bucket.
        let mut bad_st = mid_st.clone();
        bad_st.rng_seed = 0x0001;
        let bkey_bad = tree.boundary_key(&bad_st);
        assert_ne!(bkey_ok, bkey_bad, "different RNG bucket must yield distinct BoundaryKey");

        let thi_bits = parse_visit_stars("THI:S3+THI:100c").unwrap().0;
        let mut g = SegmentGraph::new();

        // Sub-segment A: THI entry -> mid-level BoundaryKey (`bkey_ok`), 1800f.
        g.add_segment(
            Segment::simple("THI_entry_to_95c", COURSE_THI, COURSE_THI, 1800)
                .with_boundary_keys(Vec::new(), bkey_ok.clone()),
        );
        // Baseline Sub-segment B: mid-level BoundaryKey -> Castle exit, 854f (total 2654f).
        g.add_segment(
            Segment::simple("THI_95c_to_Koopa_base", COURSE_THI, CASTLE_LOBBY, 854)
                .with_stars(thi_bits)
                .with_boundary_keys(bkey_ok.clone(), Vec::new()),
        );
        // Faster overlap Sub-segment B' (-267f!): 587f (total 2387f), matching exact `bkey_ok`.
        g.add_segment(
            Segment::simple("THI_95c_to_Koopa_overlap", COURSE_THI, CASTLE_LOBBY, 587)
                .with_stars(thi_bits)
                .with_boundary_keys(bkey_ok.clone(), Vec::new()),
        );
        // Even faster decoy sub-segment B'' (400f) on WRONG BoundaryKey (`bkey_bad`) -> MUST be rejected!
        g.add_segment(
            Segment::simple("THI_95c_to_Koopa_wrong_rng", COURSE_THI, CASTLE_LOBBY, 400)
                .with_stars(thi_bits)
                .with_boundary_keys(bkey_bad, Vec::new()),
        );

        let start = PortState::new(COURSE_THI, 13, 0x8A22);
        let goal = GoalMode::StarBitset {
            target_bits: thi_bits,
            required_keys: 0,
            required_caps: 0,
            required_zone: Some(CASTLE_LOBBY),
        };
        let plan = g
            .shortest_plan(&start, &goal, &RoutePolicy::unconstrained())
            .expect("mid-level splice plan");

        assert_eq!(plan.segment_ids(), vec!["THI_entry_to_95c", "THI_95c_to_Koopa_overlap"]);
        assert_eq!(plan.total_frames, 2654 - 267);
        assert_eq!(plan.final_port.gt_mod64, ((13 + 2387) % 64) as u8);
        assert!(plan.final_port.boundary_key.is_empty());
    }

    /// Scenario 4: Real `full_120star_phase_rng_cache.json` load & end-to-end verification.
    ///
    /// Parses all 100 real visits (+ intro + 99 hub connectors = 129,788f master!)
    /// into `SegmentGraph` and verifies exact zero-error composition and Dijkstra planning.
    #[test]
    fn scenario4_real_120star_phase_rng_cache_composes_cleanly_at_zero_error() {
        // Locate the real cache JSON relative to either the worktree or main repo root.
        let candidates = [
            concat!(
                env!("CARGO_MANIFEST_DIR"),
                "/../runs/ds_swarm/shared_notes/phase_tails/full_120star_phase_rng_cache.json"
            ),
            concat!(
                env!("CARGO_MANIFEST_DIR"),
                "/../../../runs/ds_swarm/shared_notes/phase_tails/full_120star_phase_rng_cache.json"
            ),
            "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/runs/ds_swarm/shared_notes/phase_tails/full_120star_phase_rng_cache.json",
        ];
        let cache_path = candidates
            .iter()
            .map(Path::new)
            .find(|p| p.exists())
            .expect("full_120star_phase_rng_cache.json must exist for Scenario 4 stress test");

        let (graph, start, goal, policy, summary) =
            load_phase_rng_cache_file(cache_path).expect("load full_120star_phase_rng_cache.json");

        assert_eq!(summary.num_visits, 100);
        assert_eq!(summary.num_hub_connectors, 99);
        assert_eq!(summary.total_inputs, 129_788);
        assert_eq!(summary.gt_sensitive_visits, 16);
        assert_eq!(summary.rng_sensitive_visits, 32);
        // Real empirical discovery: only 5/68 RNG-invariant visits have commutative constant RNG burn!
        assert_eq!(summary.commutative_rng_invariant_visits, 5);
        assert_eq!(summary.non_commutative_rng_invariant_visits, 63);
        assert_eq!(graph.len(), 200); // 1 intro + 100 visits + 99 hub connectors

        // 1. Direct sequential composition of all 200 segments: ZERO error!
        let (final_port, total_frames) = graph
            .compose_sequence(&start, &summary.visit_seq_indices)
            .expect("all 100 real visits + 99 hubs must compose with 0 error");
        assert_eq!(total_frames, 129_788);
        assert_eq!(final_port.star_count, 120);
        assert_eq!(star_bits_count(&final_port.star_bits), 120);
        assert!(goal.satisfied(&final_port));
        // Last visit BITS:S1 exits at gt_mod64 = 61, rng = 0xd235.
        assert_eq!(final_port.gt_mod64, 61);
        assert_eq!(final_port.rng_seed, 0xd235);

        // 2. Dijkstra planner solves the entire 200-segment 120★ chain under `RoutePolicy` cleanly!
        let plan = graph
            .shortest_plan(&start, &goal, &policy)
            .expect("SegmentGraph::shortest_plan must solve real 120-star cache");
        assert_eq!(plan.total_frames, 129_788);
        assert_eq!(plan.steps.len(), 200);
        assert_eq!(plan.final_port, final_port);
    }

    /// Extra unit test: `extract_segments_from_trace` + `HubDialable` RNG dialing cost +
    /// modular `gt_mod64` wraparound across 64.
    #[test]
    fn extract_trace_and_hub_dialable_rng_cost_work_with_modular_gt() {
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
        s2.global_timer = 64; // wraps to gt_mod64 = 0!
        s2.rng_seed = 0x2222;

        let mut s3 = s2.clone();
        s3.level = 6;
        s3.area = 1;
        s3.global_timer = 65; // gt_mod64 = 1
        s3.stars = 1;
        s3.course_stars[11] = 1; // TTM:S1
        s3.rng_seed = 0x3333;

        let pads = vec![GamePad::new(0, 0, 0); 3];
        let segs = extract_segments_from_trace(&[s0.clone(), s1, s2, s3], &pads, &tree, "test").unwrap();
        assert_eq!(segs.len(), 2);
        assert_eq!(segs[0].duration, 2);
        assert_eq!(segs[1].duration, 1);
        assert_eq!(segs[1].adds_stars, 1);

        let mut g = SegmentGraph::new();
        for s in segs {
            g.add_segment(s);
        }
        // Add a HubDialable follow-up segment that needs target_seed 0x9999 (dial cost = 7f)
        // and requires gt_mod64 == (1 + 7) % 64 == 8!
        let wdw_bit = single_star(10, 0);
        g.add_segment(
            Segment::simple("WDW_dialed", CASTLE_LOBBY, COURSE_WDW, 400)
                .with_stars(wdw_bit)
                .with_gt_mask(64, 1u64 << 8)
                .with_rng_policy(RngPolicy::HubDialable {
                    target_seed: 0x9999,
                    max_cost: 7,
                    exit_rng: 0xABCD,
                }),
        );

        let start = PortState::from_st(&s0, &tree);
        let goal = GoalMode::StarCount {
            target_stars: 2,
            required_keys: 0,
            required_caps: 0,
            required_zone: Some(COURSE_WDW),
        };
        let plan = g
            .shortest_plan(&start, &goal, &RoutePolicy::unconstrained())
            .expect("dialed plan");
        // 2 + 1 + (7 dial + 400 seg) = 410f, gt_mod64 = (62 + 410) % 64 = 472 % 64 = 24.
        assert_eq!(plan.total_frames, 410);
        assert_eq!(plan.final_port.gt_mod64, 24);
        assert_eq!(plan.final_port.rng_seed, 0xABCD);
    }

    #[test]
    fn gt_mod64_preserves_all_power_of_two_moduli_that_div15_destroyed() {
        for gt in 0u32..512 {
            let m = (gt & 63) as u8;
            for p in [2u32, 4, 8, 16, 32, 64] {
                assert_eq!((m as u32) % p, gt % p, "gt={gt} modulus {p}");
            }
        }
        // Contrast: old `(gt / 15)` collapsed gt=0 and gt=1 into the same value (0),
        // destroying even mod 2 (JRB/BBH/TTM) and mod 8 (LLL).
        assert_ne!((0u32 & 63) as u8, (1u32 & 63) as u8);
    }
}
