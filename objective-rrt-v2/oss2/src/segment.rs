//! Unified Projected-`Port`, STRIPS `Segment` Algebra, 2D Pareto `HubDial`,
//! and decoupled `RoutePolicy` trait.
//!
//! Cleanly separates three layers:
//! 1. **Category Atlas (`Tree`)** — local physical bucketing, `StitchMode::{Hard, Soft}`,
//!    and projected `PortKey` (`PortField` subset), completely agnostic to global visit order.
//! 2. **Segment Algebra (`PortState`, `Segment`, `GtPhaseSpec`, `RngAcceptance`,
//!    `RngTransition`, `HubDial`)** — STRIPS-style edges between normalized boundary
//!    ports with exact modular `gt_mod64` (`gGlobalTimer & 63`), `ExitFromLevel`
//!    pairwise hub tracking, `Opaque` non-commutative RNG modeling, and 2D Pareto
//!    `(pad_frames, dgt_mod64, target_rng)` hub dialing.
//! 3. **Route Policy & Nested SCC Condensation DAG (`RoutePolicy`, `route_graph`)** —
//!    high-level legal-route constraints and exact 3-level SCC planning.

use std::cmp::Ordering;
use std::collections::{BTreeMap, BinaryHeap, HashMap, HashSet};
use std::path::Path;
use std::sync::OnceLock;

use anyhow::{Context, Result, bail};
use obrrt_core::St;
use serde::{Deserialize, Serialize};
use sm64_binds::GamePad;

use crate::archive::Entry;
use crate::objective::Tree;

pub use crate::objective::{
    CastleFloor, DEFAULT_SOFT_BRIDGE_FRAMES, PortField, PortFieldValue, PortKey,
    PortProjectContext, PortSpec, StitchMode, pack_zone, water_step_from_st,
};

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

/// Maps a course prefix to its canonical SM64 `level` id.
pub fn course_level_id(prefix: &str) -> Option<u16> {
    match prefix {
        "BBH" => Some(4),
        "CCM" => Some(5),
        "HMC" => Some(7),
        "SSL" => Some(8),
        "BOB" => Some(9),
        "SL" => Some(10),
        "WDW" => Some(11),
        "JRB" => Some(12),
        "THI" => Some(13),
        "TTC" => Some(14),
        "RR" => Some(15),
        "BITDW" => Some(17),
        "VCUTM" => Some(18),
        "BITFS" => Some(19),
        "SA" => Some(20),
        "BITS" => Some(21),
        "LLL" => Some(22),
        "DDD" => Some(23),
        "WF" => Some(24),
        "PSS" => Some(27),
        "COTMC" => Some(28),
        "TOTWC" => Some(29),
        "BOWSER1" => Some(30),
        "WMOTR" => Some(31),
        "BOWSER2" => Some(33),
        "BOWSER3" => Some(34),
        "TTM" => Some(36),
        _ => None,
    }
}

/// Extracts the course prefix from a visit name such as `"SL:S5+SL:100c"` -> `"SL"`.
pub fn visit_course_prefix(label: &str) -> &str {
    label
        .split('+')
        .next()
        .and_then(|p| p.split(':').next())
        .unwrap_or(label)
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

pub const RNG_CYCLE_LEN: usize = 65_114;

struct RngCycle {
    seq: Vec<u16>,
    pos: Vec<u32>,
}

fn rng_cycle() -> &'static RngCycle {
    static CYCLE: OnceLock<RngCycle> = OnceLock::new();
    CYCLE.get_or_init(|| {
        let mut pos = vec![u32::MAX; 65536];
        let mut seq = Vec::with_capacity(RNG_CYCLE_LEN);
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

/// Forward RNG-call distance from `from` to `to` along the 65,114-cycle (`None` if off-cycle).
pub fn rng_distance(from: u16, to: u16) -> Option<u16> {
    let c = rng_cycle();
    let a = c.pos[from as usize];
    let b = c.pos[to as usize];
    if a == u32::MAX || b == u32::MAX {
        return None;
    }
    let d = if b >= a {
        b - a
    } else {
        (c.seq.len() as u32) - (a - b)
    };
    Some(d as u16)
}

// ---------------------------------------------------------------------------
// Normalized PortState + Projected PortKey Integration
// ---------------------------------------------------------------------------

/// Normalized boundary state between STRIPS segments.
///
/// Tracks exact modular `gt_mod64` (`0..=63`) instead of absolute `gGlobalTimer`,
/// `exit_from_level` for accurate pairwise hub connectors, `rng_known` so
/// `RngTransition::Opaque` never silently forges an RNG match, and a canonical
/// projected [`PortKey`] for arbitrary `PortField` subsets & soft lenses.
#[derive(Clone, Debug, PartialEq, Eq, Hash, Serialize, Deserialize)]
pub struct PortState {
    pub zone: u32,
    /// Which painting/door level Mario exited from into the castle hub (`0` = none/inside course).
    pub exit_from_level: u16,
    /// Optional projected [`PortKey`] (for custom `PortField`s and `Soft` bridge lenses).
    pub port_key: PortKey,
    /// Legacy `Tree::boundary_key` entries (empty for Hard warp ports; populated for soft lenses).
    pub boundary_key: Vec<Entry>,
    pub caps: u8,
    pub keys: u8,
    pub ddd_sub: bool,
    pub ttc_speed: u8,
    pub water_step: u8,
    /// Exact modular `gGlobalTimer & 63` (`0..=63`) — NEVER absolute `gt`!
    pub gt_mod64: u8,
    pub rng_seed: u16,
    /// `false` after an `RngTransition::Opaque` miss; forces a `HubDial` before any RNG-pinned edge.
    pub rng_known: bool,
    pub star_count: u16,
    pub star_bits: StarMask,
}

impl PortState {
    pub fn new(zone: u32, gt_mod64: u8, rng_seed: u16) -> Self {
        Self {
            zone,
            exit_from_level: 0,
            port_key: PortKey::empty(),
            boundary_key: Vec::new(),
            caps: 0,
            keys: 0,
            ddd_sub: false,
            ttc_speed: 0,
            water_step: 0,
            gt_mod64: gt_mod64 & 63,
            rng_seed,
            rng_known: true,
            star_count: 0,
            star_bits: [0u8; 26],
        }
    }

    pub fn with_exit_from_level(mut self, level: u16) -> Self {
        self.exit_from_level = level;
        self
    }

    pub fn with_port_key(mut self, port_key: PortKey) -> Self {
        self.port_key = port_key;
        self
    }

    /// Projects a live SM64 `St` onto a normalized `PortState` using `Tree`.
    pub fn from_st(st: &St, tree: &Tree) -> Self {
        Self::from_st_with_exit(st, tree, 0)
    }

    /// Projects a live SM64 `St` + `exit_from_level` onto a normalized `PortState`.
    pub fn from_st_with_exit(st: &St, tree: &Tree, exit_from_level: u16) -> Self {
        let star_bits = st.collected();
        let (port_key, _) = tree.port_key(st, exit_from_level);
        Self {
            zone: pack_zone(st.level, st.area),
            exit_from_level,
            port_key,
            boundary_key: tree.boundary_key(st),
            caps: (st.save_flags & 0x0E) as u8,
            keys: st.keys,
            ddd_sub: ((st.course_stars[8] & 1) != 0) || ((st.save_flags & 0x100) != 0),
            ttc_speed: st.ttc_speed,
            water_step: water_step_from_st(st),
            gt_mod64: (st.global_timer & 63) as u8,
            rng_seed: st.rng_seed,
            rng_known: true,
            star_count: st.stars.max(0) as u16,
            star_bits,
        }
    }

    /// Projects any subset of [`PortField`]s directly out of this `PortState`.
    pub fn project(&self, fields: &[PortField]) -> PortKey {
        let level = (self.zone >> 8) as u16;
        let area = (self.zone & 0xFF) as u8;
        let mut out = PortKey::empty();
        for f in fields {
            let v = match f {
                PortField::Zone => PortFieldValue::U32(self.zone),
                PortField::CastleFloor => {
                    PortFieldValue::U32(CastleFloor::from_level_area(level, area) as u32)
                }
                PortField::CoursePainting => {
                    let c = if matches!(level, 6 | 16 | 26) {
                        self.exit_from_level
                    } else {
                        level
                    };
                    PortFieldValue::U32(c as u32)
                }
                PortField::ExitFromLevel => PortFieldValue::U32(self.exit_from_level as u32),
                PortField::Stars => PortFieldValue::I32(self.star_count as i32),
                PortField::StarBits => PortFieldValue::StarBits(self.star_bits),
                PortField::Keys => PortFieldValue::U32(self.keys as u32),
                PortField::Caps => PortFieldValue::U32(self.caps as u32),
                PortField::DddSub => PortFieldValue::Bool(self.ddd_sub),
                PortField::GtMod(p) => {
                    let p_u8 = (*p).max(1);
                    PortFieldValue::U32((self.gt_mod64 % p_u8) as u32)
                }
                PortField::RngSeed => {
                    PortFieldValue::U32(if self.rng_known { self.rng_seed as u32 } else { u32::MAX })
                }
                PortField::TtcSpeed => PortFieldValue::U32(self.ttc_speed as u32),
                PortField::WaterStep => PortFieldValue::U32(self.water_step as u32),
                PortField::RedCoins => self
                    .port_key
                    .get(f)
                    .cloned()
                    .unwrap_or(PortFieldValue::I32(0)),
                PortField::Coins => self
                    .port_key
                    .get(f)
                    .cloned()
                    .unwrap_or(PortFieldValue::I32(0)),
                PortField::SoftLens(_) | PortField::Custom(_) => self
                    .port_key
                    .get(f)
                    .cloned()
                    .unwrap_or(PortFieldValue::FacetEntries(Vec::new())),
            };
            out.insert(f.clone(), v);
        }
        out
    }

    /// Canonicalizes RNG when no remaining downstream edge is RNG-pinned.
    /// Leaves explicit structural/soft-lens `port_key` contracts intact.
    #[inline]
    pub fn canonicalize_rng(&mut self) {
        self.rng_seed = 0;
        self.rng_known = true;
    }

    /// Coarse castle floor of this port.
    #[inline]
    pub fn floor(&self) -> CastleFloor {
        CastleFloor::from_level_area((self.zone >> 8) as u16, (self.zone & 0xFF) as u8)
    }
}

// ---------------------------------------------------------------------------
// GoalMode, Modular GT Phase, RNG Contracts, PaintingLoop & 2D Pareto HubDial
// ---------------------------------------------------------------------------

/// Category goal specification decoupled from the Atlas.
#[derive(Clone, Debug, PartialEq, Eq, Serialize, Deserialize)]
#[serde(tag = "mode", rename_all = "snake_case")]
pub enum GoalMode {
    /// Any-order star count target (e.g. 16★, 70★) — allows cross-map star swaps!
    StarCount {
        target_stars: u16,
        #[serde(default)]
        required_keys: u8,
        #[serde(default)]
        required_caps: u8,
        #[serde(default)]
        required_zone: Option<u32>,
    },
    /// Exact star bitset target (e.g. 120★) — every specified star bit must be collected!
    StarBitset {
        target_bits: StarMask,
        #[serde(default)]
        required_keys: u8,
        #[serde(default)]
        required_caps: u8,
        #[serde(default)]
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

/// Exact modular `gGlobalTimer % 64` acceptance contract for a segment.
#[derive(Clone, Copy, Debug, PartialEq, Eq, Hash, Serialize, Deserialize)]
pub struct GtPhaseSpec {
    /// Minimal period `P` dividing 64 (`1, 2, 4, 8, 16, 32, 64`).
    pub period: u8,
    /// 64-bit survival bitmask indexed by ABSOLUTE `entry_gt_mod64` (`0..=63`).
    pub pass_mask: u64,
}

impl Default for GtPhaseSpec {
    fn default() -> Self {
        Self::any()
    }
}

impl GtPhaseSpec {
    #[inline]
    pub const fn any() -> Self {
        Self { period: 1, pass_mask: u64::MAX }
    }

    #[inline]
    pub const fn exact(gt_mod64: u8) -> Self {
        Self {
            period: 64,
            pass_mask: 1u64 << (gt_mod64 & 63),
        }
    }

    #[inline]
    pub const fn new(period: u8, abs_mask: u64) -> Self {
        Self { period, pass_mask: abs_mask }
    }

    /// Rotates a relative `dgt = (gt - entry_gt_mod64) % 64` mask into absolute `gt_mod64` space.
    #[inline]
    pub const fn from_relative(entry_gt_mod64: u8, period: u8, rel_mask: u64) -> Self {
        Self {
            period,
            pass_mask: rel_mask.rotate_left((entry_gt_mod64 & 63) as u32),
        }
    }

    #[inline]
    pub const fn admits(&self, gt_mod64: u8) -> bool {
        ((self.pass_mask >> (gt_mod64 & 63)) & 1) != 0
    }

    #[inline]
    pub const fn pass_count(&self) -> u32 {
        self.pass_mask.count_ones()
    }

    #[inline]
    pub const fn is_sensitive(&self) -> bool {
        self.pass_mask != u64::MAX
    }
}

/// Which entry `gRandomSeed16` values a segment accepts.
#[derive(Clone, Debug, PartialEq, Eq, Default, Serialize, Deserialize)]
#[serde(tag = "kind", rename_all = "snake_case")]
pub enum RngAcceptance {
    /// Passes 100% of RNG seeds (verified 32/32).
    #[default]
    Any,
    /// Verified subset of passing seeds (handles both 1/32 pinned & partial 18/32 / 19/32 visits).
    Seeds { seeds: Vec<u16> },
}

impl RngAcceptance {
    pub fn pinned(seed: u16) -> Self {
        Self::Seeds { seeds: vec![seed] }
    }

    pub fn seeds(seeds: Vec<u16>) -> Self {
        Self::Seeds { seeds }
    }

    #[inline]
    pub fn is_pinned(&self) -> bool {
        matches!(self, Self::Seeds { .. })
    }

    #[inline]
    pub fn accepts(&self, rng_seed: u16, rng_known: bool) -> bool {
        match self {
            RngAcceptance::Any => true,
            RngAcceptance::Seeds { seeds } => rng_known && seeds.contains(&rng_seed),
        }
    }

    pub fn accepted_slice(&self) -> Option<&[u16]> {
        match self {
            RngAcceptance::Any => None,
            RngAcceptance::Seeds { seeds } => Some(seeds),
        }
    }
}

/// How a segment transforms `gRandomSeed16` from entry to exit.
#[derive(Clone, Debug, PartialEq, Eq, Default, Serialize, Deserialize)]
#[serde(tag = "kind", rename_all = "snake_case")]
pub enum RngTransition {
    /// Exit RNG is identical to entry RNG (e.g. pause-menu wait or zero-RNG transition).
    #[default]
    Invariant,
    /// Exact constant RNG-cycle step `advance_rng(entry_rng, burn)` (5/68 commutative visits).
    FixedBurn { burn: u16 },
    /// Exact measured `(entry_rng, entry_gt_mod64) -> exit_rng` table from WASM replay.
    Table {
        out_by_in: BTreeMap<(u16, u8), u16>,
        default_exit: Option<u16>,
    },
    /// Non-commutative RNG burn (63/68 invariant visits): uses exact cached `out_by_in`
    /// when `(entry_rng, entry_gt_mod64)` matches a measured trace, otherwise marks exit
    /// RNG as **unknown** (`rng_known = false`) so downstream RNG-pinned edges MUST pay a
    /// `HubDial` or live-verify.
    Opaque {
        #[serde(default)]
        out_by_in: BTreeMap<(u16, u8), u16>,
    },
}

impl RngTransition {
    /// Applies this transition to `(entry_rng, entry_rng_known, entry_gt_mod64)`,
    /// returning `(exit_rng, exit_rng_known)`.
    pub fn apply(&self, entry_rng: u16, entry_rng_known: bool, entry_gt_mod64: u8) -> (u16, bool) {
        let g = entry_gt_mod64 & 63;
        match self {
            RngTransition::Invariant => (entry_rng, entry_rng_known),
            RngTransition::FixedBurn { burn } => {
                if entry_rng_known {
                    (advance_rng(entry_rng, *burn), true)
                } else {
                    (0, false)
                }
            }
            RngTransition::Table { out_by_in, default_exit } => {
                if entry_rng_known
                    && let Some(&out) = out_by_in.get(&(entry_rng, g))
                {
                    return (out, true);
                }
                match default_exit {
                    Some(x) => (*x, true),
                    None => (0, false),
                }
            }
            RngTransition::Opaque { out_by_in } => {
                if entry_rng_known
                    && let Some(&out) = out_by_in.get(&(entry_rng, g))
                {
                    (out, true)
                } else {
                    (0, false)
                }
            }
        }
    }
}

/// Shared painting-loop metadata for same-course consecutive stars (`SL`, `CCM`, `JRB`, ...).
#[derive(Clone, Copy, Debug, PartialEq, Eq, Hash, Serialize, Deserialize)]
pub struct PaintingLoopMeta {
    /// Course SM64 level id whose painting is shared.
    pub course_level: u16,
    /// Shared `jump_out -> land -> jump_in` frame sequence duration (e.g. 251f in SL/CCM/JRB).
    pub loop_frames: u32,
    /// SM64 minimum act-selector dwell (`>= 10f`; prevents overcounting JRB-style slack).
    #[serde(default = "default_min_selector_dwell")]
    pub min_selector_dwell: u32,
}

pub const MIN_ACT_SELECTOR_DWELL: u32 = 10;

fn default_min_selector_dwell() -> u32 {
    MIN_ACT_SELECTOR_DWELL
}

impl PaintingLoopMeta {
    pub const fn new(course_level: u16, loop_frames: u32) -> Self {
        Self {
            course_level,
            loop_frames,
            min_selector_dwell: MIN_ACT_SELECTOR_DWELL,
        }
    }
}

/// One Pareto-optimal hub dial option shifting BOTH `(pad_frames, dgt_mod64)` and RNG.
#[derive(Clone, Copy, Debug, PartialEq, Eq, Hash, Serialize, Deserialize)]
pub struct DialPoint {
    /// Extra frames spent dialing in the castle hub (`0` for zero-frame RNG dials!).
    pub pad_frames: u32,
    /// Resulting `gGlobalTimer` phase shift modulo 64 (`0..=63`).
    pub dgt_mod64: u8,
    /// Resulting `gRandomSeed16` after the dial.
    pub target_rng: u16,
    /// Optional relative RNG-cycle advance delta (`Some(delta)` for commutative toggles).
    #[serde(default)]
    pub rng_delta: Option<u16>,
}

impl DialPoint {
    pub const fn absolute(pad_frames: u32, target_rng: u16) -> Self {
        Self {
            pad_frames,
            dgt_mod64: (pad_frames % 64) as u8,
            target_rng,
            rng_delta: None,
        }
    }

    pub const fn with_dgt(pad_frames: u32, dgt_mod64: u8, target_rng: u16) -> Self {
        Self {
            pad_frames,
            dgt_mod64: dgt_mod64 & 63,
            target_rng,
            rng_delta: None,
        }
    }

    pub const fn relative(pad_frames: u32, rng_delta: u16) -> Self {
        Self {
            pad_frames,
            dgt_mod64: (pad_frames % 64) as u8,
            target_rng: 0,
            rng_delta: Some(rng_delta),
        }
    }

    /// True iff `self` Pareto-dominates `other` (same RNG & `dgt_mod64` outcome at `<= pad_frames`).
    #[inline]
    pub const fn dominates(&self, other: &DialPoint) -> bool {
        self.dgt_mod64 == other.dgt_mod64
            && self.target_rng == other.target_rng
            && self.rng_delta_eq(other.rng_delta)
            && self.pad_frames <= other.pad_frames
    }

    #[inline]
    const fn rng_delta_eq(&self, other: Option<u16>) -> bool {
        match (self.rng_delta, other) {
            (None, None) => true,
            (Some(a), Some(b)) => a == b,
            _ => false,
        }
    }
}

/// 2D Pareto frontier over `(pad_frames, dgt_mod64, target_rng / rng_delta)` for hub dialing.
///
/// Keeps zero-frame RNG dials (`pad_frames == 0`) and minimal-pad phase dials cleanly
/// composable without exploding state space.
#[derive(Clone, Debug, Default, PartialEq, Eq, Serialize, Deserialize)]
pub struct HubDial {
    pub points: Vec<DialPoint>,
}

impl HubDial {
    pub fn new() -> Self {
        Self { points: Vec::new() }
    }

    pub fn from_points(pts: impl IntoIterator<Item = DialPoint>) -> Self {
        let mut d = Self::new();
        for p in pts {
            d.insert_pareto(p);
        }
        d
    }

    pub fn is_empty(&self) -> bool {
        self.points.is_empty()
    }

    pub fn len(&self) -> usize {
        self.points.len()
    }

    /// Inserts `pt` while maintaining exact 2D Pareto minimality.
    /// Returns `true` if `pt` was non-dominated and added.
    pub fn insert_pareto(&mut self, mut pt: DialPoint) -> bool {
        pt.dgt_mod64 &= 63;
        if self.points.iter().any(|existing| existing.dominates(&pt)) {
            return false;
        }
        self.points.retain(|existing| !pt.dominates(existing));
        self.points.push(pt);
        self.points.sort_by_key(|p| (p.pad_frames, p.dgt_mod64, p.target_rng, p.rng_delta));
        true
    }

    /// Composes two 2D Pareto hub-dial frontiers, pruning every dominated combination.
    pub fn compose(&self, other: &HubDial) -> HubDial {
        if self.is_empty() {
            return other.clone();
        }
        if other.is_empty() {
            return self.clone();
        }
        let mut out = HubDial::new();
        for a in &self.points {
            for b in &other.points {
                let pad_frames = a.pad_frames.saturating_add(b.pad_frames);
                let dgt_mod64 = ((a.dgt_mod64 as u16 + b.dgt_mod64 as u16) % 64) as u8;
                let (target_rng, rng_delta) = match (a.rng_delta, b.rng_delta) {
                    (Some(da), Some(db)) => {
                        let sum = ((da as usize + db as usize) % RNG_CYCLE_LEN) as u16;
                        (0, Some(sum))
                    }
                    (_, Some(db)) => (advance_rng(a.target_rng, db), None),
                    (_, None) => (b.target_rng, None),
                };
                out.insert_pareto(DialPoint {
                    pad_frames,
                    dgt_mod64,
                    target_rng,
                    rng_delta,
                });
            }
        }
        out
    }

    /// All Pareto-optimal `(pad_frames, dgt_mod64)` options yielding `target_rng` from `cur_rng`.
    pub fn options_for_target(&self, cur_rng: u16, cur_rng_known: bool, target_rng: u16) -> Vec<DialPoint> {
        let mut out = Vec::new();
        for &p in &self.points {
            let resolved_rng = match p.rng_delta {
                Some(delta) if cur_rng_known => advance_rng(cur_rng, delta),
                Some(_) => continue,
                None => p.target_rng,
            };
            if resolved_rng == target_rng {
                out.push(DialPoint {
                    pad_frames: p.pad_frames,
                    dgt_mod64: p.dgt_mod64,
                    target_rng: resolved_rng,
                    rng_delta: p.rng_delta,
                });
            }
        }
        out
    }

    /// Zero-frame RNG dial options (`pad_frames == 0`) reaching `target_rng`.
    pub fn zero_frame_options(&self, cur_rng: u16, cur_rng_known: bool, target_rng: u16) -> Vec<DialPoint> {
        self.options_for_target(cur_rng, cur_rng_known, target_rng)
            .into_iter()
            .filter(|p| p.pad_frames == 0)
            .collect()
    }

    /// Floor-safe act-selector / pause-menu wait options, enforcing SM64's `>= 10f`
    /// minimum act-selector dwell when computing legal trims and positive pads.
    ///
    /// Returns `(signed_frame_delta, resulting_gt_mod64)`.
    pub fn floor_safe_menu_pads(
        cur_gt_mod64: u8,
        max_add_pad: u32,
        current_selector_dwell: u32,
        min_selector_dwell: u32,
    ) -> Vec<(i32, u8)> {
        let floor_dwell = min_selector_dwell.max(MIN_ACT_SELECTOR_DWELL);
        let max_trim = current_selector_dwell.saturating_sub(floor_dwell) as i32;
        let max_add = max_add_pad.min(63) as i32;
        let mut out = Vec::with_capacity((max_trim + max_add + 1) as usize);
        for delta in -max_trim..=max_add {
            let gt = ((cur_gt_mod64 as i32 + delta).rem_euclid(64)) as u8;
            out.push((delta, gt));
        }
        out
    }
}

// ---------------------------------------------------------------------------
// STRIPS Segment
// ---------------------------------------------------------------------------

/// STRIPS-style edge between normalized [`PortState`]s.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct Segment {
    pub id: String,
    /// Optional logical floor/phase group name used by [`RoutePolicy`].
    pub group: Option<String>,
    /// Optional course tag (e.g. `"SL"`, `"CCM"`, `"JRB"`) for Level-2 SCC grouping.
    pub course: Option<String>,
    pub entry_zone: u32,
    pub exit_zone: u32,
    /// Required entry projected [`PortKey`] pattern (empty = wildcard).
    pub entry_port: PortKey,
    /// Output projected [`PortKey`] written upon completion (empty = inherit/clear).
    pub exit_port: PortKey,
    /// Markov stitchability contract on entry (`Hard` verbatim vs `Soft` bridge).
    pub stitch_in: StitchMode,
    /// Legacy required entry `BoundaryKey` (empty for standard Hard warp ports).
    pub entry_boundary_key: Vec<Entry>,
    /// Legacy output `BoundaryKey`.
    pub exit_boundary_key: Vec<Entry>,
    /// Optional required `ExitFromLevel` precondition when starting in a castle hub.
    pub requires_exit_from_level: Option<u16>,
    /// `ExitFromLevel` written into the resulting hub `PortState` (fixes pairwise hub walks!).
    pub sets_exit_from_level: Option<u16>,
    /// Optional shared painting-loop metadata (same-course star reordering).
    pub painting_loop: Option<PaintingLoopMeta>,
    // Monotonic STRIPS preconditions & effects:
    pub requires_caps: u8,
    pub requires_keys: u8,
    pub requires_star_count: u16,
    pub requires_ddd_sub: Option<bool>,
    pub requires_ttc_speed: Option<u8>,
    pub sets_ddd_sub: Option<bool>,
    pub sets_ttc_speed: Option<u8>,
    pub requires_absent_bits: StarMask,
    pub adds_bits: StarMask,
    pub adds_stars: u16,
    pub adds_caps: u8,
    pub adds_keys: u8,
    /// Segment duration `Δf` in frames (`exit_gt_mod64 = (entry_gt_mod64 + duration) % 64`).
    pub duration: u32,
    /// Exact modular `gGlobalTimer % 64` acceptance spec.
    pub gt_phase: GtPhaseSpec,
    /// Entry RNG acceptance contract (`Any` vs `Seeds`).
    pub rng_in: RngAcceptance,
    /// Exit RNG transition contract (`Invariant` / `FixedBurn` / `Table` / `Opaque`).
    pub rng_out: RngTransition,
    /// Optional 2D Pareto [`HubDial`] available right before entering this segment.
    pub hub_dial: Option<HubDial>,
    /// Optional controller inputs for WASM replay / spliced `.m64` export.
    pub inputs: Vec<GamePad>,
}

impl Segment {
    /// Builder for a standard Hard zone-to-zone invariant segment with sensible defaults.
    pub fn simple(id: impl Into<String>, entry_zone: u32, exit_zone: u32, duration: u32) -> Self {
        Self {
            id: id.into(),
            group: None,
            course: None,
            entry_zone,
            exit_zone,
            entry_port: PortKey::empty(),
            exit_port: PortKey::empty(),
            stitch_in: StitchMode::Hard,
            entry_boundary_key: Vec::new(),
            exit_boundary_key: Vec::new(),
            requires_exit_from_level: None,
            sets_exit_from_level: None,
            painting_loop: None,
            requires_caps: 0,
            requires_keys: 0,
            requires_star_count: 0,
            requires_ddd_sub: None,
            requires_ttc_speed: None,
            sets_ddd_sub: None,
            sets_ttc_speed: None,
            requires_absent_bits: [0u8; 26],
            adds_bits: [0u8; 26],
            adds_stars: 0,
            adds_caps: 0,
            adds_keys: 0,
            duration,
            gt_phase: GtPhaseSpec::any(),
            rng_in: RngAcceptance::Any,
            rng_out: RngTransition::Invariant,
            hub_dial: None,
            inputs: Vec::new(),
        }
    }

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

    pub fn with_course(mut self, course: impl Into<String>) -> Self {
        self.course = Some(course.into());
        self
    }

    pub fn with_stitch_mode(mut self, mode: StitchMode) -> Self {
        self.stitch_in = mode;
        self
    }

    pub fn with_ports(mut self, entry: PortKey, exit: PortKey) -> Self {
        self.entry_port = entry;
        self.exit_port = exit;
        self
    }

    pub fn with_exit_from(mut self, req: Option<u16>, sets: Option<u16>) -> Self {
        self.requires_exit_from_level = req;
        self.sets_exit_from_level = sets;
        self
    }

    pub fn with_painting_loop(mut self, meta: PaintingLoopMeta) -> Self {
        self.painting_loop = Some(meta);
        self
    }

    pub fn with_gt_mask(mut self, period: u8, abs_mask: u64) -> Self {
        self.gt_phase = GtPhaseSpec::new(period, abs_mask);
        self
    }

    pub fn with_gt_phase(mut self, phase: GtPhaseSpec) -> Self {
        self.gt_phase = phase;
        self
    }

    pub fn with_rng(mut self, rng_in: RngAcceptance, rng_out: RngTransition) -> Self {
        self.rng_in = rng_in;
        self.rng_out = rng_out;
        self
    }

    pub fn with_hub_dial(mut self, dial: HubDial) -> Self {
        self.hub_dial = Some(dial);
        self
    }

    pub fn with_boundary_keys(mut self, entry: Vec<Entry>, exit: Vec<Entry>) -> Self {
        self.entry_boundary_key = entry;
        self.exit_boundary_key = exit;
        self
    }

    #[inline]
    pub fn admits_gt(&self, gt_mod64: u8) -> bool {
        self.gt_phase.admits(gt_mod64)
    }

    #[inline]
    pub fn is_rng_pinned(&self) -> bool {
        self.rng_in.is_pinned()
    }

    fn structural_preconditions_met(&self, cur: &PortState) -> bool {
        if cur.zone != self.entry_zone {
            return false;
        }
        if let Some(req_exit) = self.requires_exit_from_level
            && cur.exit_from_level != req_exit
        {
            return false;
        }
        if !self.entry_port.is_empty() && !cur.port_key.matches_pattern(&self.entry_port) {
            return false;
        }
        if cur.boundary_key != self.entry_boundary_key {
            return false;
        }
        if (cur.caps & self.requires_caps) != self.requires_caps {
            return false;
        }
        if cur.keys < self.requires_keys {
            return false;
        }
        if cur.star_count < self.requires_star_count {
            return false;
        }
        if let Some(req_ddd) = self.requires_ddd_sub
            && cur.ddd_sub != req_ddd
        {
            return false;
        }
        if let Some(req_ttc) = self.requires_ttc_speed
            && cur.ttc_speed != req_ttc
        {
            return false;
        }
        star_bits_disjoint(&cur.star_bits, &self.requires_absent_bits)
    }

    fn build_next_port(
        &self,
        cur: &PortState,
        eff_entry_gt: u8,
        eff_entry_rng: u16,
        eff_rng_known: bool,
    ) -> PortState {
        let (next_rng, next_rng_known) =
            self.rng_out.apply(eff_entry_rng, eff_rng_known, eff_entry_gt);
        let next_gt = ((eff_entry_gt as u32 + self.duration) % 64) as u8;
        let next_bits = star_bits_union(&cur.star_bits, &self.adds_bits);
        let next_stars = cur.star_count.saturating_add(self.adds_stars);
        let exit_from_level = self.sets_exit_from_level.unwrap_or_else(|| {
            let entry_lv = (self.entry_zone >> 8) as u16;
            let exit_lv = (self.exit_zone >> 8) as u16;
            if matches!(exit_lv, 6 | 16 | 26) && !matches!(entry_lv, 6 | 16 | 26) {
                entry_lv
            } else if !matches!(exit_lv, 6 | 16 | 26) {
                0
            } else {
                cur.exit_from_level
            }
        });
        PortState {
            zone: self.exit_zone,
            exit_from_level,
            port_key: self.exit_port.clone(),
            boundary_key: self.exit_boundary_key.clone(),
            caps: cur.caps | self.adds_caps,
            keys: cur.keys.saturating_add(self.adds_keys),
            ddd_sub: self.sets_ddd_sub.unwrap_or(cur.ddd_sub),
            ttc_speed: self.sets_ttc_speed.unwrap_or(cur.ttc_speed),
            water_step: cur.water_step,
            gt_mod64: next_gt,
            rng_seed: next_rng,
            rng_known: next_rng_known,
            star_count: next_stars,
            star_bits: next_bits,
        }
    }

    /// Returns all Pareto-optimal `(next_port, total_step_cost, dial_cost)` transitions
    /// from `cur`, combining direct 0-dial execution with any 2D Pareto [`HubDial`] options.
    pub fn apply_options(&self, cur: &PortState) -> Vec<(PortState, u32, u32)> {
        if !self.structural_preconditions_met(cur) {
            return Vec::new();
        }
        let mut results: Vec<(PortState, u32, u32)> = Vec::new();

        // 1. Direct execution (0 dial frames).
        let g = cur.gt_mod64 & 63;
        if self.admits_gt(g) && self.rng_in.accepts(cur.rng_seed, cur.rng_known) {
            let next = self.build_next_port(cur, g, cur.rng_seed, cur.rng_known);
            results.push((next, self.duration, 0));
        }

        // 2. 2D Pareto HubDial options (simultaneous pad_frames, dgt_mod64, and RNG seed).
        if let Some(dial) = &self.hub_dial {
            for &pt in &dial.points {
                let eff_gt = ((cur.gt_mod64 as u16 + pt.dgt_mod64 as u16) % 64) as u8;
                if !self.admits_gt(eff_gt) {
                    continue;
                }
                let (eff_rng, eff_known) = match pt.rng_delta {
                    Some(delta) if cur.rng_known => (advance_rng(cur.rng_seed, delta), true),
                    Some(_) => continue,
                    None => (pt.target_rng, true),
                };
                if !self.rng_in.accepts(eff_rng, eff_known) {
                    continue;
                }
                let next = self.build_next_port(cur, eff_gt, eff_rng, eff_known);
                let step_cost = self.duration.saturating_add(pt.pad_frames);
                // Keep Pareto-best per resulting PortState.
                if let Some(prev) = results.iter_mut().find(|(p, _, _)| p == &next) {
                    if step_cost < prev.1 {
                        *prev = (next, step_cost, pt.pad_frames);
                    }
                } else {
                    results.push((next, step_cost, pt.pad_frames));
                }
            }
        }
        results.sort_by_key(|(_, cost, dial)| (*cost, *dial));
        results
    }

    pub fn can_apply(&self, cur: &PortState) -> bool {
        !self.apply_options(cur).is_empty()
    }

    /// Cheapest `(next_port, total_step_cost)` transition from `cur`.
    pub fn apply_with_cost(&self, cur: &PortState) -> Option<(PortState, u32)> {
        self.apply_options(cur)
            .into_iter()
            .next()
            .map(|(p, cost, _)| (p, cost))
    }

    pub fn apply(&self, cur: &PortState) -> Option<PortState> {
        self.apply_with_cost(cur).map(|(next, _)| next)
    }
}

// ---------------------------------------------------------------------------
// Decoupled RoutePolicy Trait (shared by SegmentGraph, NestedSccDag, & Archive)
// ---------------------------------------------------------------------------

/// Decoupled legal-route & progress policy trait.
///
/// Replaces hardcoded linear `min_stars`/`max_stars` atlas gates and legacy 16★
/// `stage_bonus` heuristics without coupling route ordering into the Atlas.
pub trait RoutePolicy: Send + Sync {
    /// Human-readable policy name for diagnostics/logs.
    fn name(&self) -> &str;

    /// Whether `port` is legally admitted by this route policy (used by `Archive::insert`
    /// and planners to prune illegal macro-states).
    fn admits_port(&self, _port: &PortState) -> bool {
        true
    }

    /// Optional monotonic frontier progress score for `Archive::add_cell`, cleanly
    /// overriding legacy 16★ hardcoded `stage_bonus` / `stars.min(15)` clamping.
    fn route_progress(&self, _port: &PortState) -> Option<i32> {
        None
    }

    /// Whether executing `seg` from `(cur, last_seg_id, completed_prec_mask)` is legal.
    fn admits_segment(
        &self,
        cur: &PortState,
        last_seg_id: Option<&str>,
        seg: &Segment,
        prec_index: &HashMap<String, usize>,
        completed_prec_mask: u64,
    ) -> bool;

    /// Maximum synthetic pause-menu pad frames allowed at `port` (`0` disables padding).
    fn max_menu_pad(&self, _port: &PortState) -> u32 {
        0
    }

    /// Optional precedence constraints `(before_seg_id, after_seg_id)`.
    fn precedence_edges(&self) -> &[(String, String)] {
        &[]
    }

    /// Whether the planner must track `last_seg_id` in search states.
    fn tracks_last_segment(&self) -> bool {
        false
    }
}

/// One floor or phase in a floor-grouped routing policy.
#[derive(Clone, Debug, PartialEq, Eq, Serialize, Deserialize)]
pub struct GroupStage {
    pub group: String,
    #[serde(default)]
    pub min_stars_to_advance: u16,
    #[serde(default)]
    pub required_bits_to_advance: StarMask,
    #[serde(default)]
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

// ---------------------------------------------------------------------------
// SegmentGraph & Shortest-Plan Dijkstra / Modular-Time DP
// ---------------------------------------------------------------------------

#[derive(Clone, Debug, PartialEq, Eq, Serialize, Deserialize)]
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

    pub fn total_dial_cost(&self) -> u32 {
        self.steps
            .iter()
            .map(|s| match s {
                PlanStep::Segment { dial_cost, .. } => *dial_cost,
                PlanStep::MenuPad { .. } => 0,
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
    last_seg: Option<usize>,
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

    /// True iff any segment whose stars are not yet collected requires a specific entry RNG seed.
    pub fn has_uncollected_rng_pinned(&self, collected_bits: &StarMask) -> bool {
        self.segments.iter().any(|s| {
            s.is_rng_pinned()
                && (s.adds_stars == 0 || star_bits_disjoint(collected_bits, &s.adds_bits))
        })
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
                    "step {step} (`{}`): precondition failed at zone={:#x} exit_from={} gt={} rng={:#06x} (known={}) stars={}",
                    seg.id,
                    cur.zone,
                    cur.exit_from_level,
                    cur.gt_mod64,
                    cur.rng_seed,
                    cur.rng_known,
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
    /// `gt_mod64` arithmetic, 2D Pareto `HubDial`, downstream RNG canonicalization,
    /// optional `MenuPad` wait edges, and any decoupled [`RoutePolicy`].
    pub fn shortest_plan(
        &self,
        start: &PortState,
        goal: &GoalMode,
        policy: &dyn RoutePolicy,
    ) -> Option<Plan> {
        let track_last = policy.tracks_last_segment();
        let mut prec_index: HashMap<String, usize> = HashMap::new();
        for (before, _) in policy.precedence_edges() {
            let next_bit = prec_index.len();
            if next_bit < 64 {
                prec_index.entry(before.clone()).or_insert(next_bit);
            }
        }

        let any_pinned_ever = self.segments.iter().any(|s| s.is_rng_pinned());

        let mut init_port = start.clone();
        if !any_pinned_ever {
            init_port.canonicalize_rng();
        }
        let init_state = SearchState {
            port: init_port,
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

            let max_pad = policy.max_menu_pad(&cur_state.port).min(63);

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

                let options = seg.apply_options(&cur_state.port);
                if !options.is_empty() {
                    let next_prec = match prec_index.get(&seg.id) {
                        Some(&bit) => cur_state.prec_mask | (1u64 << bit),
                        None => cur_state.prec_mask,
                    };
                    for (mut next_port, step_cost, dial_cost) in options {
                        if !policy.admits_port(&next_port) {
                            continue;
                        }
                        if !any_pinned_ever
                            || !self.has_uncollected_rng_pinned(&next_port.star_bits)
                        {
                            next_port.canonicalize_rng();
                        }
                        let next_state = SearchState {
                            port: next_port,
                            last_seg: track_last.then_some(seg_idx),
                            prec_mask: next_prec,
                        };
                        let next_cost = cost.saturating_add(step_cost);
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
                    }
                } else if max_pad > 0 {
                    // Pause menu advances `gt_mod64` by `+k mod 64` while keeping `rng_seed` unchanged.
                    for k in 1..=max_pad {
                        let mut padded = cur_state.port.clone();
                        padded.gt_mod64 = ((padded.gt_mod64 as u32 + k) % 64) as u8;
                        if seg.can_apply(&padded) && policy.admits_port(&padded) {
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
/// zone change OR declarative `PortKey`/`BoundaryKey` transition into STRIPS-style
/// [`Segment`]s preserving exact `gt_mod64`, `ExitFromLevel`, `star_bits`, `caps`,
/// `keys`, `ddd_sub`, and `inputs`.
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

    let mut ports = Vec::with_capacity(states.len());
    let mut last_exit_lv = 0u16;
    for (i, s) in states.iter().enumerate() {
        if i > 0 {
            let prev_lv = states[i - 1].level;
            if matches!(s.level, 6 | 16 | 26) && !matches!(prev_lv, 6 | 16 | 26) {
                last_exit_lv = prev_lv;
            } else if !matches!(s.level, 6 | 16 | 26) {
                last_exit_lv = 0;
            }
        }
        ports.push(PortState::from_st_with_exit(s, tree, last_exit_lv));
    }

    let mut cuts = vec![0usize];
    for i in 1..ports.len() - 1 {
        let prev = &ports[i - 1];
        let cur = &ports[i];
        let boundary_changed = cur.zone != prev.zone
            || cur.boundary_key != prev.boundary_key
            || cur.star_bits != prev.star_bits
            || cur.keys != prev.keys
            || cur.caps != prev.caps
            || cur.ddd_sub != prev.ddd_sub;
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
        let mut out_by_in = BTreeMap::new();
        out_by_in.insert((start.rng_seed, start.gt_mod64), end.rng_seed);
        let (_, stitch_in) = tree.port_key(&states[a], start.exit_from_level);
        out.push(Segment {
            id: format!("{prefix}_seg{k}"),
            group: None,
            course: None,
            entry_zone: start.zone,
            exit_zone: end.zone,
            entry_port: PortKey::empty(),
            exit_port: PortKey::empty(),
            stitch_in,
            entry_boundary_key: start.boundary_key.clone(),
            exit_boundary_key: end.boundary_key.clone(),
            requires_exit_from_level: (start.exit_from_level != 0).then_some(start.exit_from_level),
            sets_exit_from_level: (end.exit_from_level != 0).then_some(end.exit_from_level),
            painting_loop: None,
            requires_caps: start.caps,
            requires_keys: start.keys,
            requires_star_count: start.star_count,
            requires_ddd_sub: start.ddd_sub.then_some(true),
            requires_ttc_speed: (start.zone >> 8 == 14).then_some(start.ttc_speed),
            sets_ddd_sub: (end.ddd_sub != start.ddd_sub).then_some(end.ddd_sub),
            sets_ttc_speed: Some(end.ttc_speed),
            requires_absent_bits: adds_bits,
            adds_bits,
            adds_stars,
            adds_caps: end.caps & !start.caps,
            adds_keys: end.keys.saturating_sub(start.keys),
            duration,
            gt_phase: GtPhaseSpec::exact(start.gt_mod64),
            rng_in: RngAcceptance::pinned(start.rng_seed),
            rng_out: RngTransition::Table {
                out_by_in,
                default_exit: Some(end.rng_seed),
            },
            hub_dial: None,
            inputs: inputs[a..b].to_vec(),
        });
    }
    Ok(out)
}

// ---------------------------------------------------------------------------
// Loader for real `full_120star_phase_rng_cache.json` (100 real visits!)
// ---------------------------------------------------------------------------

#[derive(Deserialize)]
pub(crate) struct RawPhaseCache {
    pub inputs: u32,
    pub visits: Vec<RawVisit>,
}

#[derive(Clone, Deserialize)]
pub(crate) struct RawVisit {
    pub idx: usize,
    pub name: String,
    pub level: u16,
    pub entry_f: u32,
    pub exit_f: u32,
    pub duration: u32,
    pub stars_range: [u16; 2],
    pub entry_gt_mod64: u8,
    pub entry_rng: String,
    pub ref_exit_gt_mod64: u8,
    pub ref_exit_rng: String,
    pub ref_rng_burn: Option<u32>,
    pub gt_pass_count: u8,
    pub gt_pass_period: u8,
    pub gt_pass_mask_hex: String,
    pub rng_pass_32: u8,
    pub rng_burn_commutative: bool,
    pub gt_phases: serde_json::Value,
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

pub(crate) fn parse_hex_u16(s: &str) -> Result<u16> {
    let trimmed = s.trim().trim_start_matches("0x").trim_start_matches("0X");
    u16::from_str_radix(trimmed, 16).with_context(|| format!("invalid hex u16 `{s}`"))
}

pub(crate) fn parse_hex_u64(s: &str) -> Result<u64> {
    let trimmed = s.trim().trim_start_matches("0x").trim_start_matches("0X");
    u64::from_str_radix(trimmed, 16).with_context(|| format!("invalid hex u64 `{s}`"))
}

/// Loads `full_120star_phase_rng_cache.json` into a [`SegmentGraph`] with:
/// - exact `GtPhaseSpec::from_relative` masks
/// - `RngAcceptance::{Any, Seeds}` + `RngTransition::{FixedBurn, Opaque, Table}`
/// - `ExitFromLevel` metadata on every visit & hub connector
/// - `PaintingLoopMeta` on consecutive same-course visits (`SL`, `CCM`, `JRB`, ...)
///
/// Returns `(graph, start_port, goal_120, sequential_transitions, summary)`.
pub fn load_phase_rng_cache_str(
    raw: &str,
) -> Result<(
    SegmentGraph,
    PortState,
    GoalMode,
    HashMap<String, HashSet<String>>,
    PhaseCacheSummary,
)> {
    let parsed: RawPhaseCache = serde_json::from_str(raw).context("parsing phase_rng_cache JSON")?;
    if parsed.visits.is_empty() {
        bail!("phase_rng_cache has 0 visits");
    }

    let mut graph = SegmentGraph::new();
    let mut seq = Vec::with_capacity(parsed.visits.len() * 2);
    let mut transitions: HashMap<String, HashSet<String>> = HashMap::new();

    const HUB_ZONE: u32 = pack_zone(6, 1);

    let first = &parsed.visits[0];
    let first_entry_rng = parse_hex_u16(&first.entry_rng)?;
    let start_gt = ((first.entry_gt_mod64 as i32 - (first.entry_f % 64) as i32).rem_euclid(64)) as u8;
    let start_port = PortState::new(HUB_ZONE, start_gt, 0);

    // Pre-compute minimum intra-course painting loop frames per course level.
    let mut course_loop_min: HashMap<u16, u32> = HashMap::new();
    for w in parsed.visits.windows(2) {
        if w[0].level == w[1].level
            && let Some(gap) = w[1].entry_f.checked_sub(w[0].exit_f)
        {
            course_loop_min
                .entry(w[0].level)
                .and_modify(|m| *m = (*m).min(gap))
                .or_insert(gap);
        }
    }

    let intro_id = "INTRO".to_string();
    let mut intro_seg = Segment::simple(
        intro_id.clone(),
        HUB_ZONE,
        pack_zone(first.level, 1),
        first.entry_f,
    )
    .with_group("INTRO")
    .with_exit_from(Some(0), Some(0))
    .with_rng(
        RngAcceptance::pinned(0),
        RngTransition::Table {
            out_by_in: BTreeMap::from([((0, start_gt), first_entry_rng)]),
            default_exit: Some(first_entry_rng),
        },
    );
    intro_seg.course = Some("INTRO".into());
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
        let gt_phase = GtPhaseSpec::from_relative(v.entry_gt_mod64, v.gt_pass_period, rel_mask);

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

        let mut out_by_in = BTreeMap::new();
        out_by_in.insert((entry_rng, v.entry_gt_mod64), exit_rng);
        if let Some(obj) = v.gt_phases.as_object() {
            for (dgt_str, entry) in obj {
                if entry.get("ok").and_then(|x| x.as_bool()) == Some(true)
                    && let Ok(dgt) = dgt_str.parse::<u8>()
                    && let Some(xr_s) = entry.get("exit_rng").and_then(|x| x.as_str())
                    && let Ok(xr) = parse_hex_u16(xr_s)
                {
                    let abs_gt = (v.entry_gt_mod64 + dgt) & 63;
                    out_by_in.insert((entry_rng, abs_gt), xr);
                }
            }
        }

        let (rng_in, rng_out) = if v.rng_pass_32 == 32 {
            if v.rng_burn_commutative
                && let Some(b) = v.ref_rng_burn
                && b <= u16::MAX as u32
            {
                (RngAcceptance::Any, RngTransition::FixedBurn { burn: b as u16 })
            } else {
                // Non-commutative 63/68 invariant visits: Opaque with measured cache!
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

        let course_name = visit_course_prefix(&v.name).to_string();
        let visit_id = format!("V{:03}_{}", v.idx, v.name);
        let mut seg = Segment::simple(
            visit_id.clone(),
            pack_zone(v.level, 1),
            HUB_ZONE,
            v.duration,
        )
        .with_stars(adds_bits)
        .with_group(format!("{:?}", CastleFloor::for_course_level(v.level)))
        .with_course(course_name)
        .with_exit_from(None, Some(v.level))
        .with_gt_phase(gt_phase)
        .with_rng(rng_in, rng_out);
        seg.requires_star_count = v.stars_range[0];
        seg.adds_stars = adds_stars;
        if let Some(&loop_f) = course_loop_min.get(&v.level) {
            seg.painting_loop = Some(PaintingLoopMeta::new(v.level, loop_f));
        }

        let v_idx = graph.add_segment(seg);
        seq.push(v_idx);
        transitions.entry(prev_id).or_default().insert(visit_id.clone());
        prev_id = visit_id;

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
            let mut hub_seg = Segment::simple(
                hub_id.clone(),
                HUB_ZONE,
                pack_zone(next_v.level, 1),
                hub_dur,
            )
            .with_stars(hub_bits)
            .with_group("HUB")
            .with_exit_from(Some(v.level), Some(0))
            .with_rng(
                RngAcceptance::pinned(exit_rng),
                RngTransition::Table {
                    out_by_in: BTreeMap::from([((exit_rng, v.ref_exit_gt_mod64), next_entry_rng)]),
                    default_exit: Some(next_entry_rng),
                },
            );
            hub_seg.requires_star_count = v.stars_range[1];
            hub_seg.adds_stars = hub_stars;
            if v.level == next_v.level {
                hub_seg.painting_loop = Some(PaintingLoopMeta::new(v.level, hub_dur));
            }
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
    Ok((graph, start_port, goal, transitions, summary))
}

pub fn load_phase_rng_cache_file(
    path: impl AsRef<Path>,
) -> Result<(
    SegmentGraph,
    PortState,
    GoalMode,
    HashMap<String, HashSet<String>>,
    PhaseCacheSummary,
)> {
    let raw = std::fs::read_to_string(path.as_ref())
        .with_context(|| format!("reading {}", path.as_ref().display()))?;
    load_phase_rng_cache_str(&raw)
}
