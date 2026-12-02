//! The coarse layers: overall progress, and one stage of the route.

use std::collections::BTreeMap;

use obrrt_core::St;
use serde::{Deserialize, Serialize};

use super::util::pack_pos;
use crate::objective::{Cx, Objective};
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

fn ten() -> u32 {
    10
}

fn hash_course_stars(cs: &[u8; 25]) -> i32 {
    let mut h: u32 = 2166136261;
    for &b in cs {
        h ^= b as u32;
        h = h.wrapping_mul(16777619);
    }
    h as i32
}

impl Objective for Root {
    fn fields(&self) -> &[&'static str] {
        &["level", "keys", "stars", "pos", "red_coins", "holding", "ddd_sub", "save_bits", "star_set"]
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
        cx.all_children();
    }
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
    }
}

/// Active in one level (and area), optionally gated by key count, star count,
/// or DDD-sub state: a finer position if `grid_log2` is given, then every child.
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
    pub require_ddd_sub: Option<bool>,
    pub grid_log2: Option<u32>,
    /// Optional separate vertical Y grid (e.g. `y_grid_log2: 8` with `grid_log2: 7`
    /// prevents jump arcs from oscillating across Y boundaries while compressing state space).
    #[serde(default)]
    pub y_grid_log2: Option<u32>,
    /// Key rising (1) vs falling (2) when airborne so jump/wall-kick arcs never loop on Y boundaries.
    #[serde(default)]
    pub key_vy_sign: bool,
    /// Optional 4-quadrant yaw when moving/airborne (for turnaround corridors).
    #[serde(default)]
    pub key_yaw_quad: bool,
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
    /// Optional quantization step for `key_coins` (default 1).
    #[serde(default)]
    pub coin_step: Option<i16>,
    /// Optional 1-based act allowlist for keying yellow coins.
    #[serde(default)]
    pub coin_acts: Option<Vec<u8>>,
    /// Declarative per-Stage directive weight multipliers (exact kind, `"Prefix::*"`, or `"*"`).
    /// Setting `0.0` excludes a directive inside this Stage.
    #[serde(default)]
    pub directive_weights: BTreeMap<String, f64>,
    /// Ordered conditional spatial/state directive rules checked before `directive_weights`.
    #[serde(default)]
    pub directive_rules: Vec<DirectiveRule>,
    /// Optional speedup `ReachRoute` share override for this Stage (0..=1).
    #[serde(default)]
    pub route_share: Option<f64>,
    /// Optional explicit frontier stage progression bonus for this Stage.
    #[serde(default)]
    pub stage_bonus: Option<i32>,
    /// Optional cumulative Frame-0 time barrier for this Stage (states with
    /// `frames > max_frames` are pruned/not merged during search).
    #[serde(default)]
    pub max_frames: Option<u32>,
    /// Optional per-zone duration barrier for this Stage (states with
    /// `frames - entry_frames > max_zone_frames` are pruned/not merged during search).
    #[serde(default)]
    pub max_zone_frames: Option<u32>,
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
            && self.require_ddd_sub.is_none_or(|req| ((st.course_stars[8] & 1) != 0) == req)
    }

    fn wants_red_coins(&self, st: &St) -> bool {
        self.key_red_coins
            && self.red_coin_star.is_none_or(|i| !st.has_star(st.course, i))
            && self.red_coin_acts.as_ref().is_none_or(|acts| acts.contains(&st.act))
    }

    fn wants_coins(&self, st: &St) -> bool {
        self.key_coins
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
        &["pos", "vy_dir", "yaw_q", "health", "red_coins", "coins", "red_coin_mask"]
    }

    fn pos_grid(&self) -> Option<u32> {
        self.grid_log2
    }

    fn needs_objects(&self) -> bool {
        (self.key_red_coins && self.key_red_coin_mask)
            || self
                .attached_tricks
                .iter()
                .any(|t| !t.requires.require_objects.is_empty())
    }

    fn tracks_red_coins(&self, st: &St) -> bool {
        self.inside(st) && self.wants_red_coins(st)
    }

    fn tracks_coins(&self, st: &St) -> bool {
        self.inside(st) && self.wants_coins(st)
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

    fn stage_max_frames(&self) -> Option<u32> {
        self.max_frames
    }

    fn stage_max_zone_frames(&self) -> Option<u32> {
        self.max_zone_frames
    }

    fn eval(&self, st: &St, cx: &mut Cx) {
        if !self.inside(st) {
            return;
        }
        if let Some(k) = self.grid_log2 {
            let v = match self.y_grid_log2 {
                Some(yk) => pack_pos_y(st.pos, k, yk),
                None => pack_pos(st.pos, k),
            };
            cx.put(0, v);
        }
        if self.key_vy_sign && (st.action & 0x800) != 0 {
            let vd = if st.vel[1] > 1.0 { 1 } else if st.vel[1] < -1.0 { 2 } else { 0 };
            if vd != 0 {
                cx.put(1, vd);
            }
        }
        if self.key_yaw_quad {
            cx.put(2, ((st.yaw as u16 as u32 * 4) >> 16) as i32);
        }
        if self.key_health {
            cx.put(3, (st.health >> 8) as i32);
        }
        if self.wants_red_coins(st) && st.red_coins > 0 {
            cx.put(4, st.red_coins as i32);
            if self.key_red_coin_mask
                && st.red_coins < 8
                && let Some(mask) = hash_red_coin_subset(st)
            {
                cx.put(6, mask);
            }
        }
        if self.wants_coins(st) && st.coins > 0 {
            let step = self.coin_step.unwrap_or(1).max(1) as i32;
            cx.put(5, st.coins as i32 / step);
        }
        cx.all_children();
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
}
