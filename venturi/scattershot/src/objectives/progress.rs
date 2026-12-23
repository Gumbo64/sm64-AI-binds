//! The coarse layers: overall progress, and one stage of the route.

use std::collections::BTreeMap;

use obrrt_core::{ACT_JUMBO_STAR_CUTSCENE, St};
use serde::{Deserialize, Serialize};

use super::util::pack_pos;
use crate::objective::{Cx, LaneRole, Objective, discrete_fields};
use crate::trick_pool::ResolvedStageTrick;

fn lookup_directive_weight(map: &BTreeMap<String, f64>, kind: &str) -> Option<f64> {
    if map.is_empty() {
        return None;
    }
    if let Some(&w) = map.get(kind) {
        return Some(w);
    }
    // Support prefix wildcards like "Star::*" or "Bowser::*".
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

/// Level (level * 256 + area), keys, stars and a coarse position; then
/// optionally progress/state bits (`red_coins`, `holding`, `ddd_sub`,
/// `save_mask`, `course_stars`), then every child.
#[derive(Deserialize)]
pub struct Root {
    #[serde(default = "ten")]
    pub grid_log2: u32,
    #[serde(default)]
    pub key_red_coins: bool,
    #[serde(default)]
    pub key_holding: bool,
    /// Key whether DDD Star 1 (Board Bowser's Sub, course index 8 bit 0) is collected
    /// (moves the DDD painting back to reveal the BitFS warp).
    #[serde(default)]
    pub key_ddd_sub: bool,
    /// Optional bitmask over `st.save_flags` to include in every BucketKey.
    #[serde(default)]
    pub key_save_mask: u32,
    /// Optional compact hash of `st.course_stars` (when exact star-set identity matters).
    #[serde(default)]
    pub key_course_stars: bool,
    /// Optional default `OBRRT_TECH` spec for speedup mode (e.g. `"all,-moatwarp"`).
    #[serde(default)]
    pub tech: Option<String>,
    /// Optional default `OBRRT_TECH` spec for explore mode.
    #[serde(default)]
    pub tech_explore: Option<String>,
    /// Optional global directive exclusions (replaces hardcoded `OBRRT_EXCLUDE_KINDS`).
    #[serde(default)]
    pub exclude_directives: Vec<String>,
    /// Optional `[max_eta, weight]` near-star boost (e.g. `[28.0, 12.0]`).
    #[serde(default)]
    pub near_star_boost: Option<[f64; 2]>,
    /// Optional global default directive weight multipliers (exact kind, `"Prefix::*"`, or `"*"`).
    #[serde(default)]
    pub directive_weights: BTreeMap<String, f64>,
}

fn default_true() -> bool {
    true
}

fn default_axis_weight() -> i32 {
    3
}

fn default_spline_max_off() -> f32 {
    1800.0
}

fn default_spline_step() -> f32 {
    1200.0
}

fn default_spline_weight() -> i32 {
    4
}

fn ten() -> u32 {
    10
}

/// One spatial/key threshold step inside [`StageProgress::Thresholds`].
#[derive(Debug, Clone, Deserialize, Serialize, PartialEq)]
pub struct ProgressThreshold {
    #[serde(default)]
    pub min_x: Option<f32>,
    #[serde(default)]
    pub max_x: Option<f32>,
    #[serde(default)]
    pub min_y: Option<f32>,
    #[serde(default)]
    pub max_y: Option<f32>,
    #[serde(default)]
    pub min_z: Option<f32>,
    #[serde(default)]
    pub max_z: Option<f32>,
    #[serde(default)]
    pub min_keys: Option<u8>,
    pub bonus: i32,
}

impl ProgressThreshold {
    pub fn matches(&self, pos: [f32; 3], keys: u8) -> bool {
        self.min_x.is_none_or(|v| pos[0] >= v)
            && self.max_x.is_none_or(|v| pos[0] <= v)
            && self.min_y.is_none_or(|v| pos[1] >= v)
            && self.max_y.is_none_or(|v| pos[1] <= v)
            && self.min_z.is_none_or(|v| pos[2] >= v)
            && self.max_z.is_none_or(|v| pos[2] <= v)
            && self.min_keys.is_none_or(|k| keys >= k)
    }
}

/// Declarative intra-stage progress shaping and optional Milestone Lane
/// partitioning for a [`Stage`].
#[derive(Debug, Clone, Deserialize, Serialize, PartialEq)]
#[serde(tag = "kind", rename_all = "snake_case")]
pub enum StageProgress {
    /// Explicitly disables intra-stage progress bonus and lane partitioning.
    None,
    /// Linear coordinate-axis progress: `bin = floor((pos[axis] + offset) / step).max(0)`,
    /// `bonus = bin * weight`. When `lane_bin == true`, also partitions Milestone Lanes by `bin`.
    Axis {
        axis: char,
        #[serde(default)]
        offset: f32,
        step: f32,
        #[serde(default = "default_axis_weight")]
        weight: i32,
        #[serde(default = "default_true")]
        no_lava: bool,
        #[serde(default)]
        lane_bin: bool,
    },
    /// Progress along a named 3D polyline spline (e.g. `"bitdw"`, `"bitfs"`, `"bits"`),
    /// resolved by the consumer against its course/slide paths.
    Spline {
        name: String,
        #[serde(default = "default_spline_max_off")]
        max_off: f32,
        #[serde(default = "default_spline_step")]
        step: f32,
        #[serde(default = "default_spline_weight")]
        weight: i32,
        #[serde(default = "default_true")]
        no_lava: bool,
        #[serde(default = "default_true")]
        lane_bin: bool,
    },
    /// Spatial/key threshold ladder returning the highest matching `bonus` (or `0`).
    Thresholds {
        steps: Vec<ProgressThreshold>,
        #[serde(default = "default_true")]
        no_lava: bool,
        #[serde(default = "default_true")]
        lane_bin: bool,
    },
}

impl StageProgress {
    /// Evaluates `(bonus, optional_lane_bin)` for `(pos, keys, lava_boost)`.
    /// `resolve_spline(name, pos)` returns `Some((off_path_dist, along_dist))` for `Spline` variants.
    pub fn eval_with_spline(
        &self,
        pos: [f32; 3],
        keys: u8,
        lava_boost: bool,
        resolve_spline: impl FnOnce(&str, [f32; 3]) -> Option<(f32, f32)>,
    ) -> (i32, Option<i32>) {
        match self {
            StageProgress::None => (0, None),
            StageProgress::Axis { axis, offset, step, weight, no_lava, lane_bin } => {
                if (*no_lava && lava_boost) || *step <= 0.0 {
                    return (0, None);
                }
                let idx = match axis.to_ascii_lowercase() {
                    'x' => 0,
                    'y' => 1,
                    'z' => 2,
                    _ => return (0, None),
                };
                let bin = ((pos[idx] + *offset) / *step).floor().max(0.0) as i32;
                (bin * *weight, lane_bin.then_some(bin))
            }
            StageProgress::Spline { name, max_off, step, weight, no_lava, lane_bin } => {
                if (*no_lava && lava_boost) || *step <= 0.0 {
                    return (0, None);
                }
                let Some((off, along)) = resolve_spline(name, pos) else {
                    return (0, None);
                };
                if off <= *max_off {
                    let bin = (along.max(0.0) / *step).floor() as i32 + 1;
                    (bin * *weight, lane_bin.then_some(bin))
                } else {
                    (0, lane_bin.then_some(0))
                }
            }
            StageProgress::Thresholds { steps, no_lava, lane_bin } => {
                if *no_lava && lava_boost {
                    return (0, None);
                }
                let best = steps
                    .iter()
                    .filter(|t| t.matches(pos, keys))
                    .map(|t| t.bonus)
                    .max()
                    .unwrap_or(0);
                (best, lane_bin.then_some(best))
            }
        }
    }

    /// Evaluates the intra-stage progress bonus for non-spline variants (`Axis`, `Thresholds`, `None`).
    pub fn eval_bonus(&self, pos: [f32; 3], keys: u8, lava_boost: bool) -> i32 {
        self.eval_with_spline(pos, keys, lava_boost, |_, _| None).0
    }

    /// Evaluates the optional Milestone Lane discriminator for non-spline variants.
    pub fn lane_bin(&self, pos: [f32; 3], keys: u8, lava_boost: bool) -> Option<i32> {
        self.eval_with_spline(pos, keys, lava_boost, |_, _| None).1
    }
}

fn hash_course_stars(cs: &[u8; 25]) -> i32 {
    let mut h: u32 = 2166136261;
    for &b in cs {
        h ^= b as u32;
        h = h.wrapping_mul(16777619);
    }
    h as i32
}

/// Sparse Root field for the 120-star grab. Keep earlier Root field IDs stable.
pub const ROOT_GRAND_STAR: u8 = 9;
/// Sparse Root field tagged by `venturi::Archive` when `--trial-goal` pins `req_stars`
/// and the state satisfies every required course bitmask, preventing faster wrong-star
/// cells from sharing a bucket with or evicting `req_stars`-satisfying cells.
pub const ROOT_TRIAL_REQ_STARS: u8 = 10;

impl Objective for Root {
    fn fields(&self) -> &[&'static str] {
        &["level", "keys", "stars", "pos", "red_coins", "holding", "ddd_sub", "save_bits", "star_set", "grand_star", "req_stars"]
    }

    fn pos_grid(&self) -> Option<u32> {
        Some(self.grid_log2)
    }

    fn tracks_red_coins(&self, _st: &St) -> bool {
        self.key_red_coins
    }

    fn directive_weight(&self, _st: &St, kind: &str) -> Option<f64> {
        lookup_directive_weight(&self.directive_weights, kind)
    }

    fn tech_spec(&self, speedup: bool) -> Option<&str> {
        if speedup {
            self.tech.as_deref()
        } else {
            self.tech_explore.as_deref().or(self.tech.as_deref())
        }
    }

    fn exclude_directives(&self) -> &[String] {
        &self.exclude_directives
    }

    fn near_star_boost(&self) -> Option<(f64, f64)> {
        self.near_star_boost.map(|[e, w]| (e, w))
    }

    fn eval(&self, st: &St, cx: &mut Cx) {
        cx.put(0, st.level as i32 * 256 + st.area as i32);
        cx.put(1, st.keys as i32);
        cx.put(2, st.stars as i32);
        cx.put(3, pack_pos(st.pos, self.grid_log2));
        if self.key_red_coins && st.red_coins > 0 {
            cx.put(4, st.red_coins as i32);
        }
        if self.key_holding && st.holding {
            cx.put(5, 1);
        }
        if self.key_ddd_sub {
            // Course 9 (DDD) is index 8 in `course_stars` (0-based: BoB=0..RR=14); bit 0 = Board Bowser's Sub.
            cx.put(6, ((st.course_stars[8] & 1) != 0) as i32);
        }
        if self.key_save_mask != 0 {
            cx.put(7, (st.save_flags & self.key_save_mask) as i32);
        }
        if self.key_course_stars {
            cx.put(8, hash_course_stars(&st.course_stars));
        }
        // The grab can otherwise alias an earlier busy state in the same position bucket.
        if st.stars >= 120 && st.level == 34 && st.area == 1 && st.action == ACT_JUMBO_STAR_CUTSCENE {
            cx.put(ROOT_GRAND_STAR.into(), 1);
        }
        cx.all_children();
    }
}

const DEFAULT_BOSS_BHVS: &[&str] = &[
    "bhvGhostHuntBigBoo",
    "bhvBalconyBigBoo",
    "bhvMerryGoRoundBigBoo",
    "bhvBowser",
    "bhvKingBobomb",
    "bhvWhompKingBoss",
    "bhvBigBully",
    "bhvBigBullyWithMinions",
    "bhvBigChillBully",
    "bhvWigglerHead",
    "bhvEyerokBoss",
];

/// Current live boss HP from `st.objects` (`0` when objects are loaded and the boss
/// has `oHealth <= 0` or has already been defeated and deleted; `None` if objects were not read).
pub fn boss_hp(st: &St, boss_bhv: Option<&str>) -> Option<i32> {
    let objs = st.objects.as_deref()?;
    let hp = objs
        .iter()
        .filter(|o| match boss_bhv {
            Some(name) => obrrt_core::bhv_addr(name) == Some(o.bhv) || o.bhv_name() == name,
            None => DEFAULT_BOSS_BHVS.contains(&o.bhv_name()),
        })
        .map(|o| o.health.max(0))
        .max()
        .unwrap_or(0);
    Some(hp)
}

#[inline]
fn matches_boss_hp(st: &St, min_hp: Option<i32>, max_hp: Option<i32>, boss_bhv: Option<&str>) -> bool {
    if min_hp.is_none() && max_hp.is_none() {
        return true;
    }
    let Some(hp) = boss_hp(st, boss_bhv) else {
        return false;
    };
    min_hp.is_none_or(|lo| hp >= lo) && max_hp.is_none_or(|hi| hp <= hi)
}

/// Conditional spatial/state directive-weight rule inside a [`Stage`].
#[derive(Serialize, Deserialize, Clone, Debug, Default)]
pub struct DirectiveRule {
    #[serde(default)]
    pub min_x: Option<f32>,
    #[serde(default)]
    pub max_x: Option<f32>,
    #[serde(default)]
    pub min_y: Option<f32>,
    #[serde(default)]
    pub max_y: Option<f32>,
    #[serde(default)]
    pub min_z: Option<f32>,
    #[serde(default)]
    pub max_z: Option<f32>,
    #[serde(default)]
    pub holding: Option<bool>,
    #[serde(default)]
    pub min_stars: Option<i16>,
    #[serde(default)]
    pub max_stars: Option<i16>,
    /// Match whether the current main course (`1..=15`) already owns its 100-coin star (index 6).
    #[serde(default)]
    pub has_100c: Option<bool>,
    #[serde(default)]
    pub min_coins: Option<i16>,
    #[serde(default)]
    pub max_coins: Option<i16>,
    #[serde(default)]
    pub min_boss_hp: Option<i32>,
    #[serde(default)]
    pub max_boss_hp: Option<i32>,
    #[serde(default)]
    pub boss_bhv: Option<String>,
    /// v105: matches only when ALL listed 1-based `COURSE:BIT` stars are collected
    /// (e.g. `["THI:3"]`: the Koopa race is done, so `WarpHole::Enter` is dead weight).
    #[serde(default, skip_serializing_if = "Vec::is_empty")]
    pub has_stars: Vec<super::gate::StarRef>,
    /// v105: matches only when ALL listed stars are still missing (e.g. `["SL:5", "SL:7"]`
    /// pins an Area-1 red-coin + 100c leg, so igloo `WarpHole`/`Teleporter` entries leak).
    #[serde(default, skip_serializing_if = "Vec::is_empty")]
    pub missing_stars: Vec<super::gate::StarRef>,
    #[serde(default)]
    pub weights: BTreeMap<String, f64>,
}

impl DirectiveRule {
    pub fn matches(&self, st: &St) -> bool {
        self.min_x.is_none_or(|v| st.pos[0] >= v)
            && self.max_x.is_none_or(|v| st.pos[0] <= v)
            && self.min_y.is_none_or(|v| st.pos[1] >= v)
            && self.max_y.is_none_or(|v| st.pos[1] <= v)
            && self.min_z.is_none_or(|v| st.pos[2] >= v)
            && self.max_z.is_none_or(|v| st.pos[2] <= v)
            && self.holding.is_none_or(|h| st.holding == h)
            && self.min_stars.is_none_or(|s| st.stars >= s)
            && self.max_stars.is_none_or(|s| st.stars <= s)
            && self.has_100c.is_none_or(|want| {
                let got = (1..=15).contains(&st.course) && st.has_star(st.course, 6);
                got == want
            })
            && self.min_coins.is_none_or(|c| st.coins >= c)
            && self.max_coins.is_none_or(|c| st.coins <= c)
            && matches_boss_hp(st, self.min_boss_hp, self.max_boss_hp, self.boss_bhv.as_deref())
            && self.has_stars.iter().all(|s| s.collected(st))
            && self.missing_stars.iter().all(|s| !s.collected(st))
    }
}

/// Active in one level (and area), optionally gated by key count, star count,
/// boss HP, or DDD-sub state: a finer position if `grid_log2` is given, then every child.
#[derive(Deserialize)]
pub struct Stage {
    pub level: u16,
    pub area: Option<u8>,
    /// Optional 1-based act filter for this Stage.
    #[serde(default)]
    pub act: Option<u8>,
    pub min_keys: Option<u8>,
    pub max_keys: Option<u8>,
    #[serde(default)]
    pub min_stars: Option<i16>,
    #[serde(default)]
    pub max_stars: Option<i16>,
    #[serde(default)]
    pub min_coins: Option<i16>,
    #[serde(default)]
    pub max_coins: Option<i16>,
    #[serde(default)]
    pub min_boss_hp: Option<i32>,
    #[serde(default)]
    pub max_boss_hp: Option<i32>,
    #[serde(default)]
    pub boss_bhv: Option<String>,
    #[serde(default)]
    pub require_ddd_sub: Option<bool>,
    pub grid_log2: Option<u32>,
    /// Optional separate vertical Y grid (e.g. `y_grid_log2: 8` with `grid_log2: 7`
    /// prevents jump arcs from oscillating across Y boundaries while compressing state space).
    #[serde(default)]
    pub y_grid_log2: Option<u32>,
    /// Above this height inherit Root spacing and omit the airborne split.
    /// Useful when a vertical precision section opens into a long traversal.
    #[serde(default)]
    pub detail_max_y: Option<f32>,
    /// Key rising (1) vs falling (2) when airborne so jump/wall-kick arcs never loop on Y boundaries.
    #[serde(default)]
    pub key_vy_sign: bool,
    /// Optional 4-quadrant yaw when moving/airborne (for turnaround corridors).
    #[serde(default)]
    pub key_yaw_quad: bool,
    /// Key world horizontal velocity quadrant (0=stationary, 1..4=NE/SE/SW/NW)
    /// paired with `forward_vel` sign (`>=0` vs `<0`), giving 8 non-aliasing
    /// moving states so opposite bounce legs and opposite bounce parities never
    /// overwrite each other in the same spatial voxel.
    #[serde(default)]
    pub key_vel_dir_and_fvel_sign: bool,
    /// Keep distinct approaches to a moving sub-lava Bully in BitFS.
    #[serde(default)]
    pub key_bitfs_orbit: bool,
    /// Optional Mario health wedges (0..8), useful in lava stages where consecutive
    /// lava boosts revisit the same platform at lower health.
    #[serde(default)]
    pub key_health: bool,
    /// Key `st.red_coins` (1..8) ONLY inside this Stage (gated on `red_coin_star`
    /// being uncollected and optional `red_coin_acts`).
    #[serde(default)]
    pub key_red_coins: bool,
    /// Key a deterministic hash of the remaining `bhvRedCoin` subset whenever
    /// `key_red_coins` is active and `1 <= red_coins <= 7` (default `true`).
    #[serde(default = "default_true")]
    pub key_red_coin_mask: bool,
    /// Red-coin subset keying mode: `"unordered"` (default when `key_red_coin_mask`
    /// is true — keys remaining subset), `"ordered"` (collapses to `st.red_coins`
    /// count only, omitting field 6), or `"dag"` (canonical `u8` mask + `red_prereqs`).
    #[serde(default)]
    pub red_coin_mode: Option<String>,
    /// Optional per-coin DAG prerequisite bitmasks (`red_prereqs[i]` is bitmask of
    /// canonical coin indices `0..8` that precede coin `i`).
    #[serde(default)]
    pub red_prereqs: [u8; 8],
    /// 0-based star index in `st.course` for the red-coin star (e.g. `2` for LLL
    /// Star 3). When set, red coins stop keying as soon as that star is owned.
    #[serde(default)]
    pub red_coin_star: Option<u8>,
    /// Optional 1-based act allowlist for keying red coins.
    #[serde(default)]
    pub red_coin_acts: Option<Vec<u8>>,
    /// Key `st.coins` ONLY inside this Stage while the course's 100-coin star
    /// (index 6) is uncollected (and optional `coin_acts` matches).
    #[serde(default)]
    pub key_coins: bool,
    /// Marks a 100-coin Stage for bounded Pareto `(coins, frames)` retention in
    /// `venturi::archive` (emits field 9 `coin_pareto` = exact `st.coins` while the
    /// course's 100-coin star is uncollected).
    #[serde(default)]
    pub key_coin_pareto: bool,
    /// When true, emits field 10 (`supply_sig`: `u16` macro coin-cluster depletion
    /// bitmask) and enables `objects` reading for live area coin supply tracking.
    #[serde(default)]
    pub key_supply_sig: bool,
    /// When true, enforces strict 100-coin-star-first ordering in this Stage:
    /// while `!has_star(course, 6)`, suppresses non-100c `Star::Collect` and truncates
    /// rollouts that accidentally collect a course-exiting regular star before 100c.
    #[serde(default)]
    pub require_100c_first: bool,
    /// Optional quantization step for `key_coins` (default 1).
    #[serde(default)]
    pub coin_step: Option<i16>,
    /// Optional 1-based act allowlist for keying yellow coins.
    #[serde(default)]
    pub coin_acts: Option<Vec<u8>>,
    /// Key `st.ttc_speed` (`gTTCSpeedSetting`, 0..=3) in field 7 (`ttc_speed`).
    #[serde(default)]
    pub key_ttc_speed: bool,
    /// Key quantized `st.water_level.div_euclid(step)` in field 8 (`water_level`)
    /// when `step > 0` and `st.water_level > -10000` (e.g. WDW water height).
    #[serde(default)]
    pub key_water_step: Option<i16>,
    /// Key 1-bit `delayed_warp = i32::from(st.delayed_warp_op != 0)` (`sDelayedWarpOp`)
    /// in field 11 (`delayed_warp`) to preserve death-warp-armed states (e.g. `TTM:S2`).
    #[serde(default)]
    pub key_delayed_warp: bool,
    /// Declarative per-Stage directive weight multipliers (exact kind, `"Prefix::*"`, or `"*"`).
    /// Setting `0.0` excludes a directive inside this Stage.
    #[serde(default)]
    pub directive_weights: BTreeMap<String, f64>,
    /// Eligible kinds with a minimum share after frame-cost allocation.
    #[serde(default)]
    pub rare_directives: Vec<String>,
    /// Ordered conditional spatial/state directive rules checked before `directive_weights`.
    #[serde(default)]
    pub directive_rules: Vec<DirectiveRule>,
    /// Optional speedup `ReachRoute` share override for this Stage (0..=1).
    #[serde(default)]
    pub route_share: Option<f64>,
    /// Optional explicit frontier stage progression bonus for this Stage.
    #[serde(default)]
    pub stage_bonus: Option<i32>,
    /// Optional cumulative Frame-0 lower bound for this Stage (states with
    /// `st.frame < min_frames` do not match this Stage, preventing earlier
    /// seed frames from starving or evicting micro-segment starting cells).
    #[serde(default)]
    pub min_frames: Option<u32>,
    /// Optional cumulative Frame-0 time barrier for this Stage (states with
    /// `frames > max_frames` are pruned/not merged during search).
    #[serde(default)]
    pub max_frames: Option<u32>,
    /// Optional per-zone duration barrier for this Stage (states with
    /// `frames - entry_frames > max_zone_frames` are pruned/not merged during search).
    #[serde(default)]
    pub max_zone_frames: Option<u32>,
    /// Optional declarative intra-stage progress shaping and Milestone Lane partitioning.
    #[serde(default)]
    pub progress: Option<StageProgress>,
    /// Optional explicit trick IDs from the universal trick pool to attach to this Stage.
    #[serde(default)]
    pub tricks: Option<Vec<String>>,
    /// Optional trick IDs to exclude from auto-attachment on this Stage.
    #[serde(default)]
    pub exclude_tricks: Vec<String>,
    /// Optional per-Stage override for global `config.tricks.auto_attach`.
    #[serde(default)]
    pub auto_tricks: Option<bool>,
    /// Internal resolved trick entries populated by `attach_tricks_to_atlas`.
    #[serde(default, rename = "_resolved_tricks")]
    pub attached_tricks: Vec<ResolvedStageTrick>,
}

fn pack_pos_y(p: [f32; 3], xz_log2: u32, y_log2: u32) -> i32 {
    let qx = (p[0] / (1u32 << xz_log2) as f32).floor() as i32 & 0x3FF;
    let qy = (p[1] / (1u32 << y_log2) as f32).floor() as i32 & 0x3FF;
    let qz = (p[2] / (1u32 << xz_log2) as f32).floor() as i32 & 0x3FF;
    (qx << 20) | (qy << 10) | qz
}

/// Deterministic positive 31-bit hash of the remaining `bhvRedCoin` subset
/// (by rounded `o.home` coordinates), emitted only when `1 <= remaining <= 7`.
fn hash_red_coin_subset(st: &St) -> Option<i32> {
    let objs = st.objects.as_deref()?;
    let mut rem: Vec<(i32, i32, i32)> = objs
        .iter()
        .filter(|o| o.bhv_name() == "bhvRedCoin")
        .map(|o| (o.home[0].round() as i32, o.home[2].round() as i32, o.home[1].round() as i32))
        .collect();
    if rem.is_empty() || rem.len() >= 8 {
        return None;
    }
    rem.sort_unstable();
    let mut h: u32 = 2166136261;
    for (x, z, y) in rem {
        for v in [x, z, y] {
            for b in v.to_le_bytes() {
                h ^= b as u32;
                h = h.wrapping_mul(16777619);
            }
        }
    }
    let pos = (h & 0x7FFF_FFFF) as i32;
    Some(if pos == 0 { 1 } else { pos })
}

impl Stage {
    fn inside(&self, st: &St) -> bool {
        st.level == self.level
            && self.area.is_none_or(|a| a == st.area)
            && self.act.is_none_or(|a| a == st.act)
            && self.min_keys.is_none_or(|k| st.keys >= k)
            && self.max_keys.is_none_or(|k| st.keys <= k)
            && self.min_stars.is_none_or(|s| st.stars >= s)
            && self.max_stars.is_none_or(|s| st.stars <= s)
            && self.min_coins.is_none_or(|c| st.coins >= c)
            && self.max_coins.is_none_or(|c| st.coins <= c)
            && self.require_ddd_sub.is_none_or(|req| ((st.course_stars[8] & 1) != 0) == req)
            && matches_boss_hp(st, self.min_boss_hp, self.max_boss_hp, self.boss_bhv.as_deref())
            && self.min_frames.is_none_or(|f| st.frame >= f)
    }

    fn wants_red_coins(&self, st: &St) -> bool {
        self.key_red_coins
            && self.red_coin_star.is_none_or(|i| !st.has_star(st.course, i))
            && self.red_coin_acts.as_ref().is_none_or(|acts| acts.contains(&st.act))
    }

    fn wants_red_coin_mask(&self) -> bool {
        self.key_red_coin_mask && self.red_coin_mode.as_deref() != Some("ordered")
    }

    fn wants_coins(&self, st: &St) -> bool {
        (self.key_coins || self.key_coin_pareto)
            && (1..=15).contains(&st.course)
            && !st.has_star(st.course, 6)
            && self.coin_acts.as_ref().is_none_or(|acts| acts.contains(&st.act))
    }
}

impl Objective for Stage {
    fn is_group(&self) -> bool {
        true
    }

    fn in_group(&self, st: &St) -> bool {
        self.inside(st)
    }

    fn fields(&self) -> &[&'static str] {
        &[
            "pos",
            "vy_dir",
            "yaw_q",
            "health",
            "red_coins",
            "coins",
            "red_coin_mask",
            "ttc_speed",
            "water_level",
            "coin_pareto",
            "supply_sig",
            "delayed_warp",
            "bully_orbit",
            "vel_dir_fvel_sign",
        ]
    }

    fn pos_grid(&self) -> Option<u32> {
        self.grid_log2
    }

    fn needs_objects(&self) -> bool {
        self.key_bitfs_orbit || (self.key_red_coins && self.wants_red_coin_mask())
            || self.key_supply_sig
            || self.min_boss_hp.is_some()
            || self.max_boss_hp.is_some()
            || self
                .directive_rules
                .iter()
                .any(|r| r.min_boss_hp.is_some() || r.max_boss_hp.is_some())
            || self
                .attached_tricks
                .iter()
                .any(|t| !t.requires.require_objects.is_empty())
    }

    fn tracks_coins_anywhere(&self) -> bool {
        self.key_coins || self.key_coin_pareto || self.key_supply_sig
    }

    fn red_prereqs(&self, st: &St) -> Option<[u8; 8]> {
        if self.red_coin_mode.as_deref() == Some("dag")
            && self.red_prereqs != [0; 8]
            && self.wants_red_coins(st)
        {
            Some(self.red_prereqs)
        } else {
            None
        }
    }

    fn tracks_red_coins(&self, st: &St) -> bool {
        self.inside(st) && self.wants_red_coins(st)
    }

    fn tracks_coins(&self, st: &St) -> bool {
        self.inside(st) && self.wants_coins(st)
    }

    fn require_100c_first(&self, st: &St) -> bool {
        self.require_100c_first && self.inside(st)
    }

    fn rare_directives(&self) -> &[String] {
        &self.rare_directives
    }

    fn directive_weight(&self, st: &St, kind: &str) -> Option<f64> {
        if !self.inside(st) {
            return None;
        }
        for rule in &self.directive_rules {
            if rule.matches(st)
                && let Some(w) = lookup_directive_weight(&rule.weights, kind)
            {
                return Some(w);
            }
        }
        if let Some(w) = lookup_directive_weight(&self.directive_weights, kind) {
            return Some(w);
        }
        for trick in &self.attached_tricks {
            if trick.requires.matches_state(st) && trick.trigger_region.contains(st.pos) {
                for rule in &trick.directive_rules {
                    if rule.matches(st)
                        && let Some(w) = lookup_directive_weight(&rule.weights, kind)
                    {
                        return Some(w);
                    }
                }
                if let Some(w) = lookup_directive_weight(&trick.directive_weights, kind) {
                    return Some(w);
                }
            }
        }
        None
    }

    fn route_share(&self, st: &St) -> Option<f64> {
        self.inside(st).then_some(self.route_share).flatten()
    }

    fn stage_bonus(&self, st: &St) -> Option<i32> {
        self.inside(st).then_some(self.stage_bonus).flatten()
    }

    fn stage_min_frames(&self) -> Option<u32> {
        self.min_frames
    }

    fn stage_max_frames(&self) -> Option<u32> {
        self.max_frames
    }

    fn stage_max_zone_frames(&self) -> Option<u32> {
        self.max_zone_frames
    }

    fn stage_progress(&self) -> Option<&StageProgress> {
        self.progress.as_ref()
    }

    fn eval(&self, st: &St, cx: &mut Cx) {
        if !self.inside(st) {
            return;
        }
        let detailed = self.detail_max_y.is_none_or(|y| st.pos[1] <= y);
        if let Some(k) = self.grid_log2.filter(|_| detailed) {
            let v = match self.y_grid_log2 {
                Some(yk) => pack_pos_y(st.pos, k, yk),
                None => pack_pos(st.pos, k),
            };
            cx.put(0, v);
        }
        if detailed && self.key_vy_sign && (st.action & 0x800) != 0 {
            let vd = if st.vel[1] > 1.0 { 1 } else if st.vel[1] < -1.0 { 2 } else { 0 };
            if vd != 0 {
                cx.put(1, vd);
            }
        }
        if self.key_bitfs_orbit && let Some(orbit) = super::bitfs::orbit_key(st) {
            cx.put(12, orbit);
        }
        if self.key_yaw_quad {
            cx.put(2, ((st.yaw as u16 as u32 * 4) >> 16) as i32);
        }
        if self.key_vel_dir_and_fvel_sign {
            let fv_sign = if st.forward_vel > 1.0 {
                1
            } else if st.forward_vel < -1.0 {
                2
            } else {
                0
            };
            let vel_quad = if st.vel[0] * st.vel[0] + st.vel[2] * st.vel[2] > 1.0 {
                let ang = st.vel[0].atan2(st.vel[2]);
                ((ang / std::f32::consts::FRAC_PI_2).floor() as i32).rem_euclid(4) + 1
            } else {
                0
            };
            cx.put(13, vel_quad * 3 + fv_sign);
        }
        if self.key_health {
            cx.put(3, (st.health >> 8) as i32);
        }
        if self.wants_red_coins(st) {
            if self.wants_red_coin_mask() {
                warm_red_coin_homes(st);
            }
            if st.red_coins > 0 {
                cx.put(4, st.red_coins as i32);
                if self.wants_red_coin_mask() && st.red_coins < 8 {
                    let mask = if self.red_coin_mode.as_deref() == Some("dag") {
                        canonical_red_coin_mask(st)
                            .map(|m| m as i32)
                            .or_else(|| hash_red_coin_subset(st))
                    } else {
                        canonical_red_coin_mask(st)
                            .map(|m| m as i32)
                            .or_else(|| hash_red_coin_subset(st))
                    };
                    if let Some(mask) = mask {
                        cx.put(6, mask);
                    }
                }
            }
        }
        if self.wants_coins(st) {
            if st.coins > 0 {
                if self.key_coin_pareto {
                    cx.put(9, st.coins as i32);
                } else {
                    let step = self.coin_step.unwrap_or(1).max(1) as i32;
                    cx.put(5, st.coins as i32 / step);
                }
            }
            if self.key_supply_sig || self.key_coin_pareto {
                let sig = crate::objectives::coin_clusters::area_supply_sig(st);
                if sig != 0 {
                    cx.put(10, sig as i32);
                }
            }
        }
        if self.key_ttc_speed {
            cx.put(7, st.ttc_speed as i32);
        }
        if let Some(step) = self.key_water_step
            && step > 0
            && st.water_level > -10000
        {
            cx.put(8, (st.water_level as i32).div_euclid(step as i32));
        }
        if self.key_delayed_warp {
            cx.put(11, i32::from(st.delayed_warp_op != 0));
        }
        cx.all_children();
    }
    fn lane_role(&self) -> LaneRole {
        LaneRole::Stage
    }
    fn milestone_mask(&self) -> u32 {
        discrete_fields(self.fields(), &["health", "coin_pareto", "supply_sig", "bully_orbit"])
    }
}

#[cfg(test)]
mod tests {
    use crate::objective::Tree;
    use crate::testutil::st;

    #[test]
    fn stage_red_coins_and_coins_are_star_gated() {
        let json = r#"{
            "kind": "Root",
            "params": { "grid_log2": 10, "key_red_coins": false },
            "children": [
                { "kind": "Stage", "name": "BoB", "params": { "level": 9, "grid_log2": 8 } },
                { "kind": "Stage", "name": "LLL", "params": { "level": 22, "grid_log2": 8, "key_red_coins": true, "red_coin_star": 2 } },
                { "kind": "Stage", "name": "WF100", "params": { "level": 24, "grid_log2": 8, "key_coins": true, "coin_step": 10 } }
            ]
        }"#;
        let tree = Tree::load(json).unwrap();

        // BoB does NOT key red coins: red_coins=0 and red_coins=5 map to identical BucketKey.
        let mut s0 = st([100.0, 0.0, 100.0], 0.0, 9, 1, 0);
        s0.course = 1;
        let mut s5 = s0.clone();
        s5.red_coins = 5;
        assert_eq!(tree.key(&s0), tree.key(&s5));
        assert!(!tree.tracks_red_coins(&s0));

        // LLL DOES key red coins while star index 2 (Star 3) is uncollected.
        let mut l0 = st([100.0, 0.0, 100.0], 0.0, 22, 1, 1);
        l0.course = 7;
        let mut l5 = l0.clone();
        l5.red_coins = 5;
        assert_ne!(tree.key(&l0), tree.key(&l5));
        assert!(tree.tracks_red_coins(&l0));

        // Once LLL Star 3 (bit 2 of course_stars[6]) is owned, red coins stop splitting buckets.
        l0.course_stars[6] |= 1 << 2;
        l5.course_stars[6] |= 1 << 2;
        assert_eq!(tree.key(&l0), tree.key(&l5));
        assert!(!tree.tracks_red_coins(&l0));

        // WF100 keys coins while 100-coin star (index 6) is uncollected, then stops.
        let mut w10 = st([100.0, 0.0, 100.0], 0.0, 24, 1, 0);
        w10.course = 2;
        w10.coins = 10;
        let mut w20 = w10.clone();
        w20.coins = 20;
        assert_ne!(tree.key(&w10), tree.key(&w20));
        assert!(tree.tracks_coins(&w10));
        w10.course_stars[1] |= 1 << 6;
        w20.course_stars[1] |= 1 << 6;
        assert_eq!(tree.key(&w10), tree.key(&w20));
        assert!(!tree.tracks_coins(&w10));
    }

    #[test]
    fn directive_rules_coin_phases_and_require_100c_first() {
        let json = r#"{
            "kind": "Root",
            "params": { "grid_log2": 10 },
            "children": [
                {
                    "kind": "Stage",
                    "name": "WF100",
                    "params": {
                        "level": 24,
                        "grid_log2": 8,
                        "key_coin_pareto": true,
                        "require_100c_first": true,
                        "directive_rules": [
                            { "has_100c": false, "max_coins": 99, "weights": { "Star::Collect": 0.0, "Coins::ClusterTour": 32.0 } },
                            { "has_100c": false, "min_coins": 100, "weights": { "Star::Collect": 40.0 } },
                            { "has_100c": true, "weights": { "Star::Collect": 28.0, "Mission::ReachRedCoinStar": 24.0 } }
                        ]
                    }
                }
            ]
        }"#;
        let tree = Tree::load(json).unwrap();
        let mut s = st([100.0, 0.0, 100.0], 0.0, 24, 1, 0);
        s.course = 2;
        s.coins = 50;
        assert!(tree.require_100c_first(&s));
        assert_eq!(tree.directive_weight(&s, "Star::Collect"), Some(0.0));
        assert_eq!(tree.directive_weight(&s, "Coins::ClusterTour"), Some(32.0));

        // At 100 coins before grabbing the 100c star: phase 2 fires!
        s.coins = 100;
        assert_eq!(tree.directive_weight(&s, "Star::Collect"), Some(40.0));

        // After collecting the 100c star (course 2, index 6): phase 3 fires!
        s.course_stars[1] |= 1 << 6;
        assert_eq!(tree.directive_weight(&s, "Star::Collect"), Some(28.0));
        assert_eq!(tree.directive_weight(&s, "Mission::ReachRedCoinStar"), Some(24.0));
    }

    #[test]
    fn atlas_config_weights_rules_route_share_and_stage_bonus() {
        let json = r#"{
            "name": "TestSplitRun",
            "config": {
                "tech": "all,-moatwarp",
                "tech_explore": "all,-movement,safeland",
                "exclude_directives": ["Sign::Read"],
                "near_star_boost": [28.0, 12.0],
                "directive_weights": { "Star::*": 4.5, "Coin::Collect": 0.08 }
            },
            "atlas": {
                "kind": "Root",
                "params": { "grid_log2": 10 },
                "children": [
                    {
                        "kind": "Stage",
                        "name": "Grounds",
                        "params": {
                            "level": 16, "area": 1, "max_stars": 0, "grid_log2": 8, "stage_bonus": 1,
                            "directive_rules": [
                                { "min_z": -1200.0, "weights": { "Tech::LakituSkip": 24.0, "Lakitu::Intro": 0.0, "*": 0.05 } }
                            ],
                            "directive_weights": { "Door::Enter": 24.0, "*": 0.05 }
                        }
                    },
                    {
                        "kind": "Stage",
                        "name": "Bowser1",
                        "params": { "level": 30, "grid_log2": 8, "stage_bonus": 14 },
                        "children": [
                            { "kind": "Boss", "name": "B1", "params": { "bhv": "bhvBowser" } }
                        ]
                    }
                ]
            }
        }"#;
        let tree = Tree::load(json).unwrap();
        assert_eq!(tree.tech_spec(true), Some("all,-moatwarp"));
        assert_eq!(tree.tech_spec(false), Some("all,-movement,safeland"));
        assert_eq!(tree.exclude_directives(), &["Sign::Read"]);
        assert_eq!(tree.near_star_boost(), Some((28.0, 12.0)));

        // Spatial rule on Grounds (z >= -1200) vs default Grounds (z < -1200).
        let g_far = st([0.0, 0.0, -500.0], 0.0, 16, 1, 0);
        assert_eq!(tree.directive_weight(&g_far, "Tech::LakituSkip"), Some(24.0));
        assert_eq!(tree.directive_weight(&g_far, "Lakitu::Intro"), Some(0.0));
        assert_eq!(tree.directive_weight(&g_far, "Mario::PosDist"), Some(0.05));
        let g_door = st([0.0, 0.0, -2500.0], 0.0, 16, 1, 0);
        assert_eq!(tree.directive_weight(&g_door, "Door::Enter"), Some(24.0));

        // Root wildcard fallback in a stage without directive_weights.
        let b1 = st([0.0, 0.0, 0.0], 0.0, 30, 1, 0);
        assert_eq!(tree.directive_weight(&b1, "Star::Collect"), Some(4.5));
        assert_eq!(tree.directive_weight(&b1, "Coin::Collect"), Some(0.08));
        assert_eq!(tree.directive_weight(&b1, "Unknown::Kind"), None);

        // Auto-detected Boss stage route_share = 0.25 and explicit stage_bonus = 14.
        let b1_g = tree.group(&b1) as usize;
        assert_eq!(tree.group_route_share(b1_g), Some(0.25));
        assert_eq!(tree.route_share(&b1), Some(0.25));
        assert_eq!(tree.group_stage_bonus(b1_g), Some(14));
        assert_eq!(tree.stage_bonus(&b1), Some(14));
        // Stages without time barriers default to None.
        assert_eq!(tree.group_max_frames(0), None);
        assert_eq!(tree.group_max_zone_frames(0), None);
        assert_eq!(tree.group_max_frames(b1_g), None);
        assert_eq!(tree.group_max_zone_frames(b1_g), None);
        assert_eq!(tree.stage_max_frames(&b1), None);
        assert_eq!(tree.stage_max_zone_frames(&b1), None);
    }

    #[test]
    fn stage_time_barriers_opt_in() {
        let json = r#"{
            "kind": "Root",
            "params": { "grid_log2": 10 },
            "children": [
                { "kind": "Stage", "name": "Unbounded", "params": { "level": 16, "area": 1, "grid_log2": 8 } },
                { "kind": "Stage", "name": "Capped", "params": { "level": 9, "area": 1, "grid_log2": 8, "max_frames": 2400, "max_zone_frames": 900 } },
                { "kind": "Stage", "name": "ZoneOnly", "params": { "level": 22, "area": 1, "grid_log2": 8, "max_zone_frames": 600 } }
            ]
        }"#;
        let tree = Tree::load(json).unwrap();

        let s_unb = st([0.0, 0.0, 0.0], 0.0, 16, 1, 0);
        let g_unb = tree.group(&s_unb) as usize;
        assert_eq!(tree.group_max_frames(g_unb), None);
        assert_eq!(tree.group_max_zone_frames(g_unb), None);
        assert_eq!(tree.stage_max_frames(&s_unb), None);
        assert_eq!(tree.stage_max_zone_frames(&s_unb), None);
        assert_eq!(tree.insts[g_unb].obj.stage_max_frames(), None);
        assert_eq!(tree.insts[g_unb].obj.stage_max_zone_frames(), None);

        let s_cap = st([0.0, 0.0, 0.0], 0.0, 9, 1, 0);
        let g_cap = tree.group(&s_cap) as usize;
        assert_eq!(tree.group_max_frames(g_cap), Some(2400));
        assert_eq!(tree.group_max_zone_frames(g_cap), Some(900));
        assert_eq!(tree.stage_max_frames(&s_cap), Some(2400));
        assert_eq!(tree.stage_max_zone_frames(&s_cap), Some(900));
        assert_eq!(tree.insts[g_cap].obj.stage_max_frames(), Some(2400));
        assert_eq!(tree.insts[g_cap].obj.stage_max_zone_frames(), Some(900));

        let s_zone = st([0.0, 0.0, 0.0], 0.0, 22, 1, 0);
        let g_zone = tree.group(&s_zone) as usize;
        assert_eq!(tree.group_max_frames(g_zone), None);
        assert_eq!(tree.group_max_zone_frames(g_zone), Some(600));
        assert_eq!(tree.stage_max_frames(&s_zone), None);
        assert_eq!(tree.stage_max_zone_frames(&s_zone), Some(600));

        // Root / out-of-range group returns None.
        assert_eq!(tree.group_max_frames(0), None);
        assert_eq!(tree.group_max_zone_frames(0), None);
        assert_eq!(tree.group_max_frames(999), None);
        assert_eq!(tree.group_max_zone_frames(999), None);
    }

    #[test]
    fn stage_min_frames_skips_earlier_frames_and_matches_at_or_after() {
        let json = r#"{
            "kind": "Root",
            "params": { "grid_log2": 10 },
            "children": [
                {
                    "kind": "Stage",
                    "name": "PostCutscene",
                    "params": {
                        "level": 4,
                        "area": 1,
                        "grid_log2": 7,
                        "min_frames": 31162,
                        "max_frames": 31240,
                        "stage_bonus": 200
                    }
                }
            ]
        }"#;
        let tree = Tree::load(json).unwrap();
        assert_eq!(tree.group_min_frames(1), Some(31162));
        assert_eq!(tree.group_max_frames(1), Some(31240));

        // Pre-window frame (e.g. f=31043 before time_stop=0x4a) must NOT match PostCutscene!
        let mut early = st([1300.0, 0.0, 1000.0], 0.0, 4, 1, 26);
        early.frame = 31043;
        assert_eq!(tree.group(&early), 0, "frames < min_frames must fall through to Root");
        assert_eq!(tree.stage_min_frames(&early), None);

        // At and after min_frames (f=31162): matches PostCutscene Stage cleanly!
        let mut at_min = early.clone();
        at_min.frame = 31162;
        assert_eq!(tree.group(&at_min), 1, "frame == min_frames must match Stage");
        assert_eq!(tree.stage_min_frames(&at_min), Some(31162));
        assert_eq!(tree.stage_max_frames(&at_min), Some(31240));
    }

    #[test]
    fn stage_red_coin_mask_separates_subsets() {
        use crate::testutil::{obj, with_objects};

        let json = r#"{
            "kind": "Root",
            "params": { "grid_log2": 10 },
            "children": [
                { "kind": "Stage", "name": "LLL", "params": { "level": 22, "grid_log2": 8, "key_red_coins": true, "red_coin_star": 2 } },
                { "kind": "Stage", "name": "LLL_NoMask", "params": { "level": 23, "grid_log2": 8, "key_red_coins": true, "key_red_coin_mask": false } }
            ]
        }"#;
        let tree = Tree::load(json).unwrap();
        assert!(tree.objects, "Stage with key_red_coins + key_red_coin_mask must request objects");

        let mk_coin = |slot: u16, home: [f32; 3], pos: [f32; 3]| {
            let mut o = obj("bhvRedCoin", slot, pos);
            o.home = home;
            o
        };
        let homes: [[f32; 3]; 8] = [
            [-4000.0, 100.0, -500.0],
            [-3600.0, 100.0, -500.0],
            [-3200.0, 100.0, -500.0],
            [-3200.0, 100.0, 0.0],
            [-3200.0, 100.0, 500.0],
            [-3600.0, 100.0, 500.0],
            [-4000.0, 100.0, 500.0],
            [-4000.0, 100.0, 0.0],
        ];
        let mut base = st([-3600.0, 100.0, 0.0], 0.0, 22, 1, 1);
        base.course = 7;
        base.red_coins = 3;

        // Subset A: coins 0,1,2 collected -> remaining {3,4,5,6,7}
        let rem_a: Vec<_> = (3..8).map(|i| mk_coin(i as u16, homes[i], homes[i])).collect();
        let sa = with_objects(base.clone(), rem_a);
        // Same subset A in reversed pool order and with minor pos wobble (same home).
        let rem_a_reordered: Vec<_> = (3..8)
            .rev()
            .map(|i| {
                let mut p = homes[i];
                p[1] += 15.0;
                mk_coin(20 + i as u16, homes[i], p)
            })
            .collect();
        let sa_reordered = with_objects(base.clone(), rem_a_reordered);

        // Subset B: coins 5,6,7 collected -> remaining {0,1,2,3,4} (same pos, same red_coins=3!)
        let rem_b: Vec<_> = (0..5).map(|i| mk_coin(i as u16, homes[i], homes[i])).collect();
        let sb = with_objects(base.clone(), rem_b);

        let ka = tree.key(&sa);
        let ka_re = tree.key(&sa_reordered);
        let kb = tree.key(&sb);

        assert_eq!(ka, ka_re, "same remaining subset with different order/pos wobble must share key");
        assert_ne!(ka, kb, "different 3-coin subsets at same pos and red_coins=3 must separate");
        let mask_a = ka.iter().find(|e| e.0 == 1 && e.1 == 6).map(|e| e.2);
        let mask_b = kb.iter().find(|e| e.0 == 1 && e.1 == 6).map(|e| e.2);
        assert!(mask_a.is_some_and(|m| m > 0));
        assert!(mask_b.is_some_and(|m| m > 0));
        assert_ne!(mask_a, mask_b);

        // At 0 red coins (8 remaining) or 8 red coins (0 remaining), field 6 is omitted.
        let mut s0 = base.clone();
        s0.red_coins = 0;
        let all8: Vec<_> = (0..8).map(|i| mk_coin(i as u16, homes[i], homes[i])).collect();
        let k0 = tree.key(&with_objects(s0, all8));
        assert!(!k0.iter().any(|e| e.0 == 1 && e.1 == 6));

        let mut s8 = base.clone();
        s8.red_coins = 8;
        let k8 = tree.key(&with_objects(s8, vec![]));
        assert!(!k8.iter().any(|e| e.0 == 1 && e.1 == 6));

        // Explicit key_red_coin_mask: false omits field 6.
        let mut nm = st([-3600.0, 100.0, 0.0], 0.0, 23, 1, 1);
        nm.red_coins = 3;
        let rem_nm: Vec<_> = (3..8).map(|i| mk_coin(i as u16, homes[i], homes[i])).collect();
        let knm = tree.key(&with_objects(nm, rem_nm));
        assert!(!knm.iter().any(|e| e.0 == 2 && e.1 == 6));
    }

    #[test]
    fn stage_progress_serde_and_evaluation() {
        use super::{ProgressThreshold, StageProgress};

        let json = r#"{
            "kind": "Root",
            "params": { "grid_log2": 10 },
            "children": [
                {
                    "kind": "Stage",
                    "name": "BitFS",
                    "params": {
                        "level": 19,
                        "grid_log2": 8,
                        "progress": { "kind": "axis", "axis": "y", "offset": 5000.0, "step": 512.0, "weight": 3, "lane_bin": true }
                    }
                },
                {
                    "kind": "Stage",
                    "name": "Volcano",
                    "params": {
                        "level": 22, "area": 2,
                        "grid_log2": 8,
                        "progress": { "kind": "axis", "axis": "y", "step": 400.0 }
                    }
                },
                {
                    "kind": "Stage",
                    "name": "Upstairs",
                    "params": {
                        "level": 6, "area": 2, "min_keys": 2,
                        "grid_log2": 8,
                        "progress": {
                            "kind": "thresholds",
                            "steps": [
                                { "min_y": 4600.0, "max_z": -2200.0, "min_keys": 2, "bonus": 60 },
                                { "min_y": 3050.0, "max_z": 3650.0, "min_keys": 2, "bonus": 45 },
                                { "min_y": 3050.0, "min_keys": 2, "bonus": 35 },
                                { "min_y": 2150.0, "min_z": 4950.0, "min_keys": 2, "bonus": 20 }
                            ]
                        }
                    }
                },
                {
                    "kind": "Stage",
                    "name": "BitDW",
                    "params": {
                        "level": 17,
                        "grid_log2": 8,
                        "progress": { "kind": "spline", "name": "bitdw" }
                    }
                },
                {
                    "kind": "Stage",
                    "name": "Disabled",
                    "params": {
                        "level": 9,
                        "grid_log2": 8,
                        "progress": { "kind": "none" }
                    }
                }
            ]
        }"#;
        let tree = Tree::load(json).unwrap();
        let all = tree.stage_progresses();
        assert_eq!(all.len(), tree.insts.len());
        assert_eq!(tree.stage_progress(0), None);

        // Axis with lane_bin: true & no_lava default true.
        let p_bitfs = tree.stage_progress(1).expect("BitFS progress");
        assert_eq!(p_bitfs.eval_bonus([0.0, 2000.0, 0.0], 1, false), 13 * 3);
        assert_eq!(p_bitfs.lane_bin([0.0, 2000.0, 0.0], 1, false), Some(13));
        assert_eq!(p_bitfs.eval_bonus([0.0, 2000.0, 0.0], 1, true), 0);
        assert_eq!(p_bitfs.lane_bin([0.0, 2000.0, 0.0], 1, true), None);
        assert_eq!(p_bitfs.eval_bonus([0.0, -6000.0, 0.0], 1, false), 0);

        // Axis with default offset=0, weight=3, lane_bin=false.
        let p_volc = tree.stage_progress(2).expect("Volcano progress");
        assert_eq!(p_volc.eval_bonus([0.0, 2400.0, 0.0], 1, false), 6 * 3);
        assert_eq!(p_volc.lane_bin([0.0, 2400.0, 0.0], 1, false), None);
        assert_eq!(p_volc.eval_bonus([0.0, 2400.0, 0.0], 1, true), 0);

        // Thresholds: returns highest matching bonus and respects min_keys & no_lava.
        let p_up = tree.stage_progress(3).expect("Upstairs progress");
        assert_eq!(p_up.eval_bonus([0.0, 4700.0, -2500.0], 2, false), 60);
        assert_eq!(p_up.lane_bin([0.0, 4700.0, -2500.0], 2, false), Some(60));
        assert_eq!(p_up.eval_bonus([0.0, 3200.0, 1000.0], 2, false), 45);
        assert_eq!(p_up.eval_bonus([0.0, 3200.0, 4000.0], 2, false), 35);
        assert_eq!(p_up.eval_bonus([0.0, 2200.0, 5100.0], 2, false), 20);
        assert_eq!(p_up.eval_bonus([0.0, 1000.0, 0.0], 2, false), 0);
        assert_eq!(p_up.eval_bonus([0.0, 4700.0, -2500.0], 1, false), 0);
        assert_eq!(p_up.eval_bonus([0.0, 4700.0, -2500.0], 2, true), 0);

        // Spline defaults & evaluation via resolver.
        let p_bitdw = tree.stage_progress(4).expect("BitDW progress");
        assert_eq!(
            p_bitdw.eval_with_spline([0.0; 3], 0, false, |name, _| {
                assert_eq!(name, "bitdw");
                Some((500.0, 2500.0))
            }),
            (3 * 4, Some(3))
        );
        assert_eq!(
            p_bitdw.eval_with_spline([0.0; 3], 0, false, |_, _| Some((2500.0, 2500.0))),
            (0, Some(0))
        );

        // None explicitly disables bonus & lane bin, and round-trips through JSON.
        let p_none = tree.stage_progress(5).expect("Disabled progress");
        assert_eq!(p_none, &StageProgress::None);
        assert_eq!(p_none.eval_bonus([1000.0, 5000.0, 1000.0], 2, false), 0);
        assert_eq!(p_none.lane_bin([1000.0, 5000.0, 1000.0], 2, false), None);

        let rt_in = StageProgress::Thresholds {
            steps: vec![ProgressThreshold {
                min_x: Some(-10.0),
                max_x: None,
                min_y: Some(100.0),
                max_y: None,
                min_z: None,
                max_z: Some(50.0),
                min_keys: Some(1),
                bonus: 25,
            }],
            no_lava: false,
            lane_bin: true,
        };
        let s = serde_json::to_string(&rt_in).unwrap();
        let rt_out: StageProgress = serde_json::from_str(&s).unwrap();
        assert_eq!(rt_in, rt_out);
        assert_eq!(rt_out.eval_bonus([0.0, 200.0, 0.0], 1, true), 25);
    }

    #[test]
    fn stage_ttc_speed_water_step_red_coin_mode_and_coin_pareto() {
        use crate::testutil::{obj, with_objects};

        let json = r#"{
            "kind": "Root",
            "params": { "grid_log2": 10 },
            "children": [
                {
                    "kind": "Stage",
                    "name": "TTC",
                    "params": {
                        "level": 14, "grid_log2": 8,
                        "key_ttc_speed": true,
                        "key_red_coins": true,
                        "red_coin_mode": "ordered",
                        "key_coin_pareto": true
                    }
                },
                {
                    "kind": "Stage",
                    "name": "WDW",
                    "params": {
                        "level": 11, "grid_log2": 8,
                        "key_water_step": 512
                    }
                }
            ]
        }"#;
        let tree = Tree::load(json).unwrap();
        // Ordered red_coin_mode should not require objects by itself.
        assert!(!tree.objects);

        let mut ttc = st([0.0; 3], 0.0, 14, 1, 1);
        ttc.course = 14;
        ttc.ttc_speed = 3; // STOPPED
        ttc.red_coins = 3;
        ttc.coins = 47;
        let mut rc_obj = obj("bhvRedCoin", 1, [100.0, 0.0, 0.0]);
        rc_obj.home = [100.0, 0.0, 0.0];
        let ttc = with_objects(ttc, vec![rc_obj]);
        let k_ttc = tree.key(&ttc);
        assert_eq!(k_ttc.iter().find(|e| e.0 == 1 && e.1 == 4).map(|e| e.2), Some(3));
        assert!(!k_ttc.iter().any(|e| e.0 == 1 && e.1 == 6), "ordered red_coin_mode omits field 6");
        assert_eq!(k_ttc.iter().find(|e| e.0 == 1 && e.1 == 7).map(|e| e.2), Some(3));
        assert_eq!(k_ttc.iter().find(|e| e.0 == 1 && e.1 == 9).map(|e| e.2), Some(47));
        assert!(!k_ttc.iter().any(|e| e.0 == 1 && e.1 == 5), "key_coin_pareto emits field 9 instead of field 5");
        assert!(tree.tracks_coins(&ttc));

        // Once 100c star (bit 6) is owned, coin_pareto stops emitting.
        let mut ttc_done = ttc.clone();
        ttc_done.course_stars[13] |= 1 << 6;
        assert!(!tree.key(&ttc_done).iter().any(|e| e.0 == 1 && e.1 == 9));

        // WDW water level step: emits div_euclid when water_level > -10000, omits at -11000.
        let mut wdw = st([0.0; 3], 0.0, 11, 1, 1);
        wdw.water_level = 1024;
        assert_eq!(tree.key(&wdw).iter().find(|e| e.0 == 2 && e.1 == 8).map(|e| e.2), Some(2));
        wdw.water_level = -256;
        assert_eq!(tree.key(&wdw).iter().find(|e| e.0 == 2 && e.1 == 8).map(|e| e.2), Some(-1));
        wdw.water_level = -11000;
        assert!(!tree.key(&wdw).iter().any(|e| e.0 == 2 && e.1 == 8));
    }

    #[test]
    fn stage_key_delayed_warp_separates_death_warp_armed_from_unarmed() {
        let json = r#"{
            "kind": "Root",
            "params": { "grid_log2": 10 },
            "children": [
                { "kind": "Stage", "name": "Course_TTM", "params": { "level": 36, "area": 1, "grid_log2": 8, "key_delayed_warp": true } },
                { "kind": "Stage", "name": "Course_BoB", "params": { "level": 9, "area": 1, "grid_log2": 8 } }
            ]
        }"#;
        let tree = Tree::load(json).unwrap();
        assert!(!tree.objects, "key_delayed_warp reads sDelayedWarpOp without object scanning");

        let mut unarmed = st([2886.0, 1536.0, 785.0], 0.0, 36, 1, 75);
        unarmed.delayed_warp_op = 0;
        let mut armed = unarmed.clone();
        armed.delayed_warp_op = 0x12; // WARP_OP_DEATH

        let k_un = tree.key(&unarmed);
        let k_ar = tree.key(&armed);
        assert_eq!(k_un.iter().find(|e| e.0 == 1 && e.1 == 11).map(|e| e.2), Some(0));
        assert_eq!(k_ar.iter().find(|e| e.0 == 1 && e.1 == 11).map(|e| e.2), Some(1));
        assert_ne!(k_un, k_ar, "death-warp-armed state must not collide with unarmed state");

        // Default key_delayed_warp=false on other stages omits field 11 (zero bloat).
        let mut bob_armed = st([0.0; 3], 0.0, 9, 1, 1);
        bob_armed.delayed_warp_op = 0x12;
        assert!(!tree.key(&bob_armed).iter().any(|e| e.0 == 2 && e.1 == 11));
    }

    #[test]
    fn stage_canonical_red_mask_dag_and_supply_sig() {
        use crate::testutil::{obj, with_objects};

        let json = r#"{
            "kind": "Root",
            "params": { "grid_log2": 10 },
            "children": [
                {
                    "kind": "Stage",
                    "name": "WF",
                    "params": {
                        "level": 24, "grid_log2": 8,
                        "key_red_coins": true,
                        "red_coin_mode": "dag",
                        "red_prereqs": [0, 1, 2, 0, 0, 0, 0, 0],
                        "key_coin_pareto": true,
                        "key_supply_sig": true
                    }
                }
            ]
        }"#;
        let tree = Tree::load(json).unwrap();
        assert!(tree.objects);
        assert!(tree.tracks_coins_anywhere());

        let homes = [
            [100.0, 0.0, 0.0],
            [200.0, 0.0, 0.0],
            [300.0, 0.0, 0.0],
            [400.0, 0.0, 0.0],
            [500.0, 0.0, 0.0],
            [600.0, 0.0, 0.0],
            [700.0, 0.0, 0.0],
            [800.0, 0.0, 0.0],
        ];
        let mk_rc = |p: [f32; 3]| {
            let mut o = obj("bhvRedCoin", 0, p);
            o.home = p;
            o
        };
        let all8: Vec<_> = homes.iter().copied().map(mk_rc).collect();
        let mut s0 = st([0.0; 3], 0.0, 24, 1, 1);
        s0.course = 2;
        assert_eq!(tree.red_prereqs(&s0), Some([0, 1, 2, 0, 0, 0, 0, 0]));
        let s0 = with_objects(s0, all8);
        // Warm cache at red_coins=0, verify field 10 supply_sig is also emitted (all non-repeatable WF clusters empty except red coins!).
        let k0 = tree.key(&s0);
        assert!(!k0.iter().any(|e| e.0 == 1 && e.1 == 6));
        assert!(k0.iter().any(|e| e.0 == 1 && e.1 == 10));

        // Collect coin 0 and coin 2 -> remaining canonical u8 mask is 0b1111_1010 = 0xFA (250).
        let rem6: Vec<_> = homes
            .iter()
            .enumerate()
            .filter(|&(i, _)| i != 0 && i != 2)
            .map(|(_, &p)| mk_rc(p))
            .collect();
        let mut s2 = st([0.0; 3], 0.0, 24, 1, 1);
        s2.course = 2;
        s2.red_coins = 2;
        let s2 = with_objects(s2, rem6);
        let k2 = tree.key(&s2);
        assert_eq!(k2.iter().find(|e| e.0 == 1 && e.1 == 6).map(|e| e.2), Some(0xFA));
    }

    #[test]
    fn stage_min_max_coins_filters_micro_stages() {
        let json = r#"{
            "kind": "Root",
            "params": { "grid_log2": 10 },
            "children": [
                { "kind": "Stage", "name": "EarlyCoins", "params": { "level": 22, "min_coins": 0, "max_coins": 49, "stage_bonus": 10 } },
                { "kind": "Stage", "name": "LateCoins", "params": { "level": 22, "min_coins": 50, "max_coins": 99, "stage_bonus": 20 } }
            ]
        }"#;
        let tree = Tree::load(json).unwrap();
        let mut s_early = st([0.0; 3], 0.0, 22, 1, 1);
        s_early.coins = 35;
        let mut s_late = s_early.clone();
        s_late.coins = 62;
        let mut s_done = s_early.clone();
        s_done.coins = 100;

        assert_eq!(tree.stage_bonus(&s_early), Some(10));
        assert_eq!(tree.stage_bonus(&s_late), Some(20));
        assert_eq!(tree.stage_bonus(&s_done), None);
    }

    #[test]
    fn stage_and_directive_rule_boss_hp_gating_separates_fight_from_climb() {
        let json = r#"{
            "kind": "Root",
            "children": [
                {
                    "kind": "Stage",
                    "name": "BBH_Fight",
                    "params": {
                        "level": 4,
                        "area": 1,
                        "min_stars": 26,
                        "max_stars": 26,
                        "min_boss_hp": 1,
                        "stage_bonus": 100,
                        "directive_weights": { "BigBoo::Hit": 24.0, "Inverse::GoTo": 0.0 }
                    }
                },
                {
                    "kind": "Stage",
                    "name": "BBH_Climb",
                    "params": {
                        "level": 4,
                        "area": 1,
                        "min_stars": 26,
                        "max_stars": 26,
                        "max_boss_hp": 0,
                        "stage_bonus": 150,
                        "directive_rules": [
                            { "max_boss_hp": 0, "weights": { "WallKick::Climb": 32.0, "Inverse::GoTo": 16.0 } }
                        ]
                    }
                }
            ]
        }"#;
        let tree = Tree::load(json).unwrap();
        assert!(tree.objects, "boss_hp-gated stages must automatically enable object reading");

        let mut base = st([1000.0, 0.0, 1200.0], 0.0, 4, 1, 0);
        base.stars = 26;
        let mut big_boo = crate::testutil::obj("bhvGhostHuntBigBoo", 80, [1100.0, 200.0, 1200.0]);
        big_boo.health = 1;
        let s_alive = crate::testutil::with_objects(base.clone(), vec![big_boo.clone()]);
        assert_eq!(tree.stage_bonus(&s_alive), Some(100));
        assert_eq!(tree.directive_weight(&s_alive, "BigBoo::Hit"), Some(24.0));
        assert_eq!(tree.directive_weight(&s_alive, "Inverse::GoTo"), Some(0.0));

        // Big Boo HP drops to 0 -> transitions cleanly to BBH_Climb!
        big_boo.health = 0;
        let s_dead = crate::testutil::with_objects(base.clone(), vec![big_boo]);
        assert_eq!(tree.stage_bonus(&s_dead), Some(150));
        assert_eq!(tree.directive_weight(&s_dead, "WallKick::Climb"), Some(32.0));
        assert_eq!(tree.directive_weight(&s_dead, "Inverse::GoTo"), Some(16.0));

        // Big Boo deleted after spawning star -> boss_hp == 0 -> stays in BBH_Climb!
        let s_deleted = crate::testutil::with_objects(base, vec![]);
        assert_eq!(tree.stage_bonus(&s_deleted), Some(150));
        assert_eq!(tree.directive_weight(&s_deleted, "WallKick::Climb"), Some(32.0));
    }

    #[test]
    fn stage_key_vel_dir_and_fvel_sign_separates_all_four_states() {
        let cfg = r#"{
            "kind": "Root", "name": "R", "params": {},
            "children": [
                {
                    "kind": "Stage", "name": "Slide",
                    "params": {
                        "level": 27, "area": 1, "grid_log2": 8,
                        "key_vel_dir_and_fvel_sign": true
                    }
                }
            ]
        }"#;
        let tree = crate::objective::Tree::load(cfg).unwrap();
        let mk = |vx: f32, vz: f32, fv: f32| {
            let mut s = crate::testutil::st([950.0, -2370.0, -5600.0], fv, 27, 1, 0);
            s.vel = [vx, 0.0, vz];
            tree.key(&s)
        };
        let nw_neg = mk(-250.0, 140.0, -292.0);
        let nw_pos = mk(-250.0, 140.0, 292.0);
        let nw_zero = mk(-250.0, 140.0, 0.0);
        let se_pos = mk(250.0, -140.0, 292.0);
        let se_neg = mk(250.0, -140.0, -292.0);
        let all = [nw_neg, nw_pos, nw_zero, se_pos, se_neg];
        for i in 0..all.len() {
            for j in (i + 1)..all.len() {
                assert_ne!(all[i], all[j], "states {i} and {j} must not alias");
            }
        }
    }
}

fn red_coin_homes_cache() -> &'static std::sync::Mutex<std::collections::HashMap<(u16, u8), Vec<[i32; 3]>>> {
    static CACHE: std::sync::OnceLock<
        std::sync::Mutex<std::collections::HashMap<(u16, u8), Vec<[i32; 3]>>>,
    > = std::sync::OnceLock::new();
    CACHE.get_or_init(|| std::sync::Mutex::new(std::collections::HashMap::new()))
}

fn quant_red_coin_homes(st: &St) -> Vec<[i32; 3]> {
    let Some(objs) = st.objects.as_deref() else {
        return Vec::new();
    };
    let rc_bhv = obrrt_core::bhv_addr("bhvRedCoin");
    let mut homes: Vec<[i32; 3]> = objs
        .iter()
        .filter(|o| Some(o.bhv) == rc_bhv)
        .map(|o| {
            let p = if o.home != [0.0; 3] { o.home } else { o.pos };
            [p[0].round() as i32, p[1].round() as i32, p[2].round() as i32]
        })
        .collect();
    homes.sort_unstable();
    homes.dedup();
    homes
}

fn warm_red_coin_homes(st: &St) {
    let homes = quant_red_coin_homes(st);
    if homes.len() == 8 {
        if let Ok(mut g) = red_coin_homes_cache().lock() {
            g.entry((st.level, st.area)).or_insert(homes);
        }
    }
}

pub fn canonical_red_coin_mask(st: &St) -> Option<u8> {
    let homes = quant_red_coin_homes(st);
    if homes.is_empty() {
        return None;
    }
    let guard = red_coin_homes_cache().lock().ok()?;
    let canon = guard.get(&(st.level, st.area))?;
    if canon.len() != 8 {
        return None;
    }
    let mut mask = 0u8;
    for h in &homes {
        if let Ok(idx) = canon.binary_search(h) {
            mask |= 1u8 << idx;
        } else {
            return None;
        }
    }
    Some(mask)
}
