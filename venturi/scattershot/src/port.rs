//! Generalized Projected `Port` algebra (`PortField`, `StitchMode`, `PortSpec`, `PortKey`).
//!
//! An engine `zone` is just one hardcoded projection `π(K) = (level, area)`.
//! Generalizing it to any subset of structured state fields unifies:
//! - Hard engine zones (`Hub <-> Course` warps, painting transitions)
//! - Castle-floor & pairwise `ExitFromLevel` banking ports
//! - Soft mid-course stitch facets (`RngLens`, `THI 95c -> Koopa`, etc.)
//! - Modular `GtMod(P)` (`P ∈ {1, 2, 4, 8, 16, 32, 64}`) phase ports
//!
//! Intentionally EXCLUDES noisy kinematics (`pos_voxel`, `vel`, `yaw_quad`, `health`)
//! unless explicitly carried by a `Soft` bridge lens (`SoftLens(facet_id)`).

use std::collections::BTreeMap;

use obrrt_core::St;
use serde::{Deserialize, Deserializer, Serialize, Serializer};

/// Default maximum GA bridge frames for declarative `"stitch_mode": "soft"`.
pub const DEFAULT_SOFT_BRIDGE_FRAMES: u16 = 24;

/// Coarse castle floor / hub macro-region for Level-0/Level-1 SCC grouping.
#[derive(Clone, Copy, Debug, PartialEq, Eq, PartialOrd, Ord, Hash, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
#[repr(u8)]
pub enum CastleFloor {
    Outside = 0,
    Lobby = 1,
    Basement = 2,
    Upstairs = 3,
    Tippy = 4,
    Course = 5,
}

impl CastleFloor {
    /// Classifies an SM64 `(level, area)` into its coarse castle floor / hub tier.
    #[inline]
    pub const fn from_level_area(level: u16, area: u8) -> Self {
        match (level, area) {
            (16, _) | (26, _) => Self::Outside,
            (6, 1) => Self::Lobby,
            (6, 3) => Self::Basement,
            (6, 2) => Self::Upstairs,
            _ => Self::Course,
        }
    }

    /// Classifies an SM64 course `level` into the castle floor whose painting enters it.
    #[inline]
    pub const fn for_course_level(level: u16) -> Self {
        match level {
            // Lobby & Grounds courses: BoB(9), WF(24), JRB(12), CCM(5), PSS(27), SA(20), TotWC(29), BitDW(17), Bowser1(30), VCutM(18), BBH(4)
            4 | 5 | 9 | 12 | 17 | 18 | 20 | 24 | 27 | 29 | 30 => Self::Lobby,
            // Basement courses: HMC(7), LLL(22), SSL(8), DDD(23), CotMC(28), BitFS(19), Bowser2(33)
            7 | 8 | 19 | 22 | 23 | 28 | 33 => Self::Basement,
            // Upstairs (2nd floor): SL(10), WDW(11), TTM(36), THI(13)
            10 | 11 | 13 | 36 => Self::Upstairs,
            // Tippy (3rd floor): TTC(14), RR(15), WMotR(31), BitS(21), Bowser3(34)
            14 | 15 | 21 | 31 | 34 => Self::Tippy,
            6 => Self::Lobby,
            16 | 26 => Self::Outside,
            _ => Self::Course,
        }
    }
}

/// Packs `(level, area)` into the canonical Venturi `zone` u32.
#[inline]
pub const fn pack_zone(level: u16, area: u8) -> u32 {
    ((level as u32) << 8) | (area as u32)
}

/// Computes the coarse WDW water-height band (`0..=3`) from `st.water_level`.
#[inline]
pub fn water_step_from_st(st: &St) -> u8 {
    if st.level != 11 {
        return 0;
    }
    let wl = st.water_level;
    if wl < 400 {
        0
    } else if wl < 1400 {
        1
    } else if wl < 2300 {
        2
    } else {
        3
    }
}

/// Structural state dimensions that may participate in a projected [`PortKey`].
#[derive(Clone, Debug, PartialEq, Eq, PartialOrd, Ord, Hash)]
pub enum PortField {
    /// Traditional engine zone: `(level << 8) | area`.
    Zone,
    /// Coarse castle floor (Lobby / Basement / Upstairs / Tippy / Outside).
    CastleFloor,
    /// Shared course painting loop id (level id when inside or re-entering a course).
    CoursePainting,
    /// Which painting/door Mario exited into the hub (0 if unknown / initial).
    ExitFromLevel,
    /// Total star count (`st.stars`, used by 16★ `StarCount` goals & star doors).
    Stars,
    /// Exact 26-byte SM64 `collected()` star bitmask (used by 120★ `StarBitset` goals).
    StarBits,
    /// Bowser keys count/flags (`0..=2`).
    Keys,
    /// Wing / Metal / Vanish cap save_flags (`save_flags & 0x0E`).
    Caps,
    /// DDD sub star / sub moved back (`(course_stars[8] & 1) != 0` or `save_flags & 0x100`).
    DddSub,
    /// Exact `gGlobalTimer % P`, `P ∈ {1, 2, 4, 8, 16, 32, 64}`.
    GtMod(u8),
    /// `gRandomSeed16` (canonicalized to 0 when no future edge is RNG-pinned).
    RngSeed,
    /// Tick Tock Clock speed setting (`gTTCSpeedSetting`, 0..=3).
    TtcSpeed,
    /// WDW water-level band (`0..=3`).
    WaterStep,
    /// Red coins collected in the current course.
    RedCoins,
    /// Regular coins collected in the current course.
    Coins,
    /// Mid-course declarative soft stitch facet id (e.g. `RngLens` choke).
    SoftLens(u16),
    /// Extensible user/atlas custom tag field.
    Custom(String),
}

impl PortField {
    /// Returns `true` if `GtMod(p)` uses a valid SM64 power-of-two modulus dividing 64.
    #[inline]
    pub const fn is_valid_gt_mod(p: u8) -> bool {
        matches!(p, 1 | 2 | 4 | 8 | 16 | 32 | 64)
    }

    /// Validates this `PortField` (primarily checking `GtMod(p)`).
    pub fn validate(&self) -> Result<(), String> {
        match self {
            PortField::GtMod(p) if !Self::is_valid_gt_mod(*p) => Err(format!(
                "invalid GtMod({p}): modulus must be a power of 2 in {{1, 2, 4, 8, 16, 32, 64}}"
            )),
            PortField::Custom(s) if s.is_empty() => {
                Err("Custom port field name must not be empty".to_string())
            }
            _ => Ok(()),
        }
    }
}

impl Serialize for PortField {
    fn serialize<S: Serializer>(&self, serializer: S) -> Result<S::Ok, S::Error> {
        match self {
            PortField::Zone => serializer.serialize_str("zone"),
            PortField::CastleFloor => serializer.serialize_str("castle_floor"),
            PortField::CoursePainting => serializer.serialize_str("course_painting"),
            PortField::ExitFromLevel => serializer.serialize_str("exit_from_level"),
            PortField::Stars => serializer.serialize_str("stars"),
            PortField::StarBits => serializer.serialize_str("star_bits"),
            PortField::Keys => serializer.serialize_str("keys"),
            PortField::Caps => serializer.serialize_str("caps"),
            PortField::DddSub => serializer.serialize_str("ddd_sub"),
            PortField::GtMod(p) => serializer.serialize_str(&format!("gt_mod:{p}")),
            PortField::RngSeed => serializer.serialize_str("rng_seed"),
            PortField::TtcSpeed => serializer.serialize_str("ttc_speed"),
            PortField::WaterStep => serializer.serialize_str("water_step"),
            PortField::RedCoins => serializer.serialize_str("red_coins"),
            PortField::Coins => serializer.serialize_str("coins"),
            PortField::SoftLens(id) => serializer.serialize_str(&format!("soft_lens:{id}")),
            PortField::Custom(name) => serializer.serialize_str(&format!("custom:{name}")),
        }
    }
}

#[derive(Deserialize)]
#[serde(untagged)]
enum PortFieldRepr {
    Str(String),
    Obj(PortFieldObj),
}

#[derive(Deserialize)]
#[serde(rename_all = "snake_case")]
enum PortFieldObj {
    GtMod(u8),
    SoftLens(u16),
    Custom(String),
}

impl<'de> Deserialize<'de> for PortField {
    fn deserialize<D: Deserializer<'de>>(deserializer: D) -> Result<Self, D::Error> {
        match PortFieldRepr::deserialize(deserializer)? {
            PortFieldRepr::Obj(PortFieldObj::GtMod(p)) => Ok(PortField::GtMod(p)),
            PortFieldRepr::Obj(PortFieldObj::SoftLens(id)) => Ok(PortField::SoftLens(id)),
            PortFieldRepr::Obj(PortFieldObj::Custom(s)) => Ok(PortField::Custom(s)),
            PortFieldRepr::Str(s) => {
                let norm = s.trim();
                match norm {
                    "zone" | "level_area" => Ok(PortField::Zone),
                    "castle_floor" => Ok(PortField::CastleFloor),
                    "course_painting" => Ok(PortField::CoursePainting),
                    "exit_from_level" => Ok(PortField::ExitFromLevel),
                    "stars" | "star_count" => Ok(PortField::Stars),
                    "star_bits" => Ok(PortField::StarBits),
                    "keys" => Ok(PortField::Keys),
                    "caps" => Ok(PortField::Caps),
                    "ddd_sub" => Ok(PortField::DddSub),
                    "rng_seed" | "rng" => Ok(PortField::RngSeed),
                    "ttc_speed" => Ok(PortField::TtcSpeed),
                    "water_step" => Ok(PortField::WaterStep),
                    "red_coins" => Ok(PortField::RedCoins),
                    "coins" => Ok(PortField::Coins),
                    _ => {
                        if let Some(rest) = norm.strip_prefix("gt_mod:") {
                            let p: u8 = rest.parse().map_err(|_| {
                                serde::de::Error::custom(format!("invalid gt_mod value `{rest}`"))
                            })?;
                            Ok(PortField::GtMod(p))
                        } else if let Some(rest) = norm.strip_prefix("soft_lens:") {
                            let id: u16 = rest.parse().map_err(|_| {
                                serde::de::Error::custom(format!("invalid soft_lens id `{rest}`"))
                            })?;
                            Ok(PortField::SoftLens(id))
                        } else if let Some(rest) = norm.strip_prefix("custom:") {
                            Ok(PortField::Custom(rest.to_string()))
                        } else {
                            Err(serde::de::Error::custom(format!(
                                "unknown PortField `{norm}`; expected one of zone, castle_floor, \
                                 course_painting, exit_from_level, stars, star_bits, keys, caps, \
                                 ddd_sub, gt_mod:<P>, rng_seed, ttc_speed, water_step, red_coins, \
                                 coins, soft_lens:<id>, custom:<name>"
                            )))
                        }
                    }
                }
            }
        }
    }
}

/// Markov / stitchability contract: what happens to state fields NOT projected into a Port?
#[derive(Clone, Copy, Debug, PartialEq, Eq, PartialOrd, Ord, Hash)]
pub enum StitchMode {
    /// Game engine resets all dropped kinematics/objects (painting/warp transitions).
    /// Raw inputs splice verbatim once Port fields match.
    Hard,
    /// Dropped kinematics/objects persist across the cut (mid-course checkpoints).
    /// Splicing ALWAYS runs `InverseRefFollow` (`try_analytical_rejoin` -> `ReachRoute`).
    Soft { max_bridge_frames: u16 },
}

impl StitchMode {
    #[inline]
    pub const fn soft_default() -> Self {
        Self::Soft { max_bridge_frames: DEFAULT_SOFT_BRIDGE_FRAMES }
    }

    #[inline]
    pub const fn is_hard(self) -> bool {
        matches!(self, Self::Hard)
    }

    #[inline]
    pub const fn is_soft(self) -> bool {
        matches!(self, Self::Soft { .. })
    }
}

impl Serialize for StitchMode {
    fn serialize<S: Serializer>(&self, serializer: S) -> Result<S::Ok, S::Error> {
        match *self {
            StitchMode::Hard => serializer.serialize_str("hard"),
            StitchMode::Soft { max_bridge_frames }
                if max_bridge_frames == DEFAULT_SOFT_BRIDGE_FRAMES =>
            {
                serializer.serialize_str("soft")
            }
            StitchMode::Soft { max_bridge_frames } => {
                #[derive(Serialize)]
                struct SoftObj {
                    soft: SoftInner,
                }
                #[derive(Serialize)]
                struct SoftInner {
                    max_bridge_frames: u16,
                }
                SoftObj { soft: SoftInner { max_bridge_frames } }.serialize(serializer)
            }
        }
    }
}

#[derive(Deserialize)]
#[serde(untagged)]
enum StitchModeRepr {
    Str(String),
    Obj(StitchModeObj),
}

#[derive(Deserialize)]
#[serde(rename_all = "snake_case")]
enum StitchModeObj {
    Hard {},
    Soft {
        #[serde(default = "default_soft_bridge_frames_fn")]
        max_bridge_frames: u16,
    },
}

fn default_soft_bridge_frames_fn() -> u16 {
    DEFAULT_SOFT_BRIDGE_FRAMES
}

impl<'de> Deserialize<'de> for StitchMode {
    fn deserialize<D: Deserializer<'de>>(deserializer: D) -> Result<Self, D::Error> {
        match StitchModeRepr::deserialize(deserializer)? {
            StitchModeRepr::Str(s) => match s.trim().to_ascii_lowercase().as_str() {
                "hard" => Ok(StitchMode::Hard),
                "soft" => Ok(StitchMode::soft_default()),
                other => Err(serde::de::Error::custom(format!(
                    "unknown stitch_mode `{other}`; expected `\"hard\"`, `\"soft\"`, or `{{\"soft\": {{\"max_bridge_frames\": N}}}}`"
                ))),
            },
            StitchModeRepr::Obj(StitchModeObj::Hard {}) => Ok(StitchMode::Hard),
            StitchModeRepr::Obj(StitchModeObj::Soft { max_bridge_frames }) => {
                Ok(StitchMode::Soft { max_bridge_frames })
            }
        }
    }
}

/// Declarative projection specification for a Port boundary.
#[derive(Clone, Debug, PartialEq, Eq, Hash, Serialize, Deserialize)]
pub struct PortSpec {
    pub fields: Vec<PortField>,
    pub stitch: StitchMode,
}

impl PortSpec {
    pub fn new(fields: Vec<PortField>, stitch: StitchMode) -> Self {
        Self { fields, stitch }
    }

    /// Standard Hard warp port inferred automatically at `Hub <-> Course` boundaries.
    pub fn default_hard_hub() -> Self {
        Self {
            fields: vec![
                PortField::Zone,
                PortField::ExitFromLevel,
                PortField::Caps,
                PortField::Keys,
                PortField::GtMod(64),
                PortField::RngSeed,
            ],
            stitch: StitchMode::Hard,
        }
    }

    /// Standard Hard course-entry port (zone + progression + modular GT + RNG).
    pub fn default_hard_course() -> Self {
        Self {
            fields: vec![
                PortField::Zone,
                PortField::CoursePainting,
                PortField::Caps,
                PortField::Keys,
                PortField::DddSub,
                PortField::GtMod(64),
                PortField::RngSeed,
            ],
            stitch: StitchMode::Hard,
        }
    }

    /// Standard Soft mid-course port anchored on a declarative lens facet id.
    pub fn soft_lens(facet_id: u16, max_bridge_frames: u16) -> Self {
        Self {
            fields: vec![PortField::Zone, PortField::SoftLens(facet_id)],
            stitch: StitchMode::Soft { max_bridge_frames },
        }
    }

    /// Projects a live SM64 [`St`] + optional context onto a canonical [`PortKey`].
    pub fn project(&self, st: &St, ctx: &PortProjectContext<'_>) -> PortKey {
        let mut entries = BTreeMap::new();
        for f in &self.fields {
            let val = project_field_from_st(f, st, ctx);
            entries.insert(f.clone(), val);
        }
        PortKey { entries }
    }
}

/// Extra projection context not directly stored inside a single `St` snapshot.
#[derive(Clone, Copy, Debug, Default)]
pub struct PortProjectContext<'a> {
    /// Level Mario most recently exited from into the castle hub (`0` if unknown).
    pub exit_from_level: u16,
    /// Optional evaluated facet entries `(obj_id, field, val)` for `SoftLens(id)`.
    pub facet_key: &'a [(u16, u8, i32)],
    /// Optional custom field values for `PortField::Custom(name)`.
    pub custom: Option<&'a BTreeMap<String, String>>,
    /// When `true`, canonicalizes `PortField::RngSeed` to `0` (when no downstream edge is RNG-pinned).
    pub canonicalize_rng: bool,
}

/// Typed value associated with one [`PortField`] inside a canonical [`PortKey`].
#[derive(Clone, Debug, PartialEq, Eq, PartialOrd, Ord, Hash, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum PortFieldValue {
    U32(u32),
    I32(i32),
    Bool(bool),
    StarBits([u8; 26]),
    FacetEntries(Vec<(u16, u8, i32)>),
    Text(String),
}

/// Canonical projected key over any subset of [`PortField`]s.
///
/// Backed by a `BTreeMap<PortField, PortFieldValue>` so `Hash`, `Eq`, `Ord`,
/// and `Serialize` are completely deterministic regardless of insertion order.
#[derive(Clone, Debug, Default, PartialEq, Eq, PartialOrd, Ord, Hash, Serialize, Deserialize)]
pub struct PortKey {
    pub entries: BTreeMap<PortField, PortFieldValue>,
}

impl PortKey {
    #[inline]
    pub fn empty() -> Self {
        Self { entries: BTreeMap::new() }
    }

    #[inline]
    pub fn is_empty(&self) -> bool {
        self.entries.is_empty()
    }

    #[inline]
    pub fn len(&self) -> usize {
        self.entries.len()
    }

    pub fn with(mut self, field: PortField, value: PortFieldValue) -> Self {
        self.entries.insert(field, value);
        self
    }

    pub fn insert(&mut self, field: PortField, value: PortFieldValue) {
        self.entries.insert(field, value);
    }

    pub fn get(&self, field: &PortField) -> Option<&PortFieldValue> {
        self.entries.get(field)
    }

    /// Returns a sub-projection containing only the fields listed in `mask`.
    pub fn project_mask(&self, mask: &[PortField]) -> Self {
        let mut out = BTreeMap::new();
        for f in mask {
            if let Some(v) = self.entries.get(f) {
                out.insert(f.clone(), v.clone());
            }
        }
        Self { entries: out }
    }

    /// Returns `true` iff every `(field, value)` required in `pattern` is present
    /// and equal in `self` (wildcard match on omitted fields!).
    pub fn matches_pattern(&self, pattern: &PortKey) -> bool {
        pattern
            .entries
            .iter()
            .all(|(k, v)| self.entries.get(k).is_some_and(|sv| sv == v))
    }

    /// Canonicalizes `PortField::RngSeed` to `0` (for downstream-invariant DAG states).
    pub fn canonicalize_rng(&mut self) {
        if let Some(v) = self.entries.get_mut(&PortField::RngSeed) {
            *v = PortFieldValue::U32(0);
        }
    }
}

fn project_field_from_st(field: &PortField, st: &St, ctx: &PortProjectContext<'_>) -> PortFieldValue {
    match field {
        PortField::Zone => PortFieldValue::U32(pack_zone(st.level, st.area)),
        PortField::CastleFloor => {
            PortFieldValue::U32(CastleFloor::from_level_area(st.level, st.area) as u32)
        }
        PortField::CoursePainting => {
            let course_lvl = if matches!(st.level, 6 | 16 | 26) {
                ctx.exit_from_level
            } else {
                st.level
            };
            PortFieldValue::U32(course_lvl as u32)
        }
        PortField::ExitFromLevel => PortFieldValue::U32(ctx.exit_from_level as u32),
        PortField::Stars => PortFieldValue::I32(st.stars as i32),
        PortField::StarBits => PortFieldValue::StarBits(st.collected()),
        PortField::Keys => PortFieldValue::U32(st.keys as u32),
        PortField::Caps => PortFieldValue::U32(st.save_flags & 0x0E),
        PortField::DddSub => {
            let sub = ((st.course_stars[8] & 1) != 0) || ((st.save_flags & 0x100) != 0);
            PortFieldValue::Bool(sub)
        }
        PortField::GtMod(p) => {
            let p_u32 = (*p).max(1) as u32;
            PortFieldValue::U32(st.global_timer % p_u32)
        }
        PortField::RngSeed => {
            let seed = if ctx.canonicalize_rng { 0 } else { st.rng_seed as u32 };
            PortFieldValue::U32(seed)
        }
        PortField::TtcSpeed => PortFieldValue::U32(st.ttc_speed as u32),
        PortField::WaterStep => PortFieldValue::U32(water_step_from_st(st) as u32),
        PortField::RedCoins => PortFieldValue::I32(st.red_coins as i32),
        PortField::Coins => PortFieldValue::I32(st.coins as i32),
        PortField::SoftLens(id) => {
            let entries: Vec<(u16, u8, i32)> =
                ctx.facet_key.iter().copied().filter(|&(oid, _, _)| oid == *id).collect();
            PortFieldValue::FacetEntries(entries)
        }
        PortField::Custom(name) => {
            let val = ctx
                .custom
                .and_then(|m| m.get(name))
                .cloned()
                .unwrap_or_default();
            PortFieldValue::Text(val)
        }
    }
}
