//! v105: generic, kind-agnostic lens gates.
//!
//! Any lens (any `kind`) may carry these optional params; [`super::build`]
//! strips them before the kind's own params are parsed and wraps the lens in
//! [`Gated`], which keeps the lens **100% silent** (writes no fields, keys no
//! children) whenever a gate fails:
//!
//! - `silent_if_star: ["THI:3", ...]` — 1-based `COURSE:BIT` (same notation as
//!   `--trial-goal`, `7` = 100c); silent once ANY listed star is collected
//!   (e.g. `THIKoopaRace` after the Koopa race star, `THI:3`).
//! - `require_star: ["THI:7", ...]` (v107) — silent until ALL listed stars are
//!   collected (e.g. `THIKoopaRace` in the 2-star `THI:100c` + `THI:3` visit V077:
//!   the race only matters once `THI:7` is held, so `stars:86+THI:7` trials no
//!   longer split 78% of their cells on an optional race).
//! - `gate_min_stars` / `gate_max_stars` — inclusive total-star window.
//! - `gate_min_coins` / `gate_max_coins` (v112) — inclusive course-coin window
//!   (e.g. `SLChillBully` `gate_max_coins: 20`: the US v111 `SL:7+SL:1` search
//!   at 64..79 coins was hijacked by the bully into grabbing `SL:2`).
//! - `gate_near_bhv` + `gate_near_radius` — silent unless an object with that
//!   behaviour is loaded within `radius` of Mario (`gate_near_live: true` also
//!   requires its `action != 0`, e.g. an unspawned/hidden Big Boo).
//!
//! Directive rules reuse [`StarRef`] for their `has_stars` / `missing_stars`.

use anyhow::{Result, anyhow, bail};
use obrrt_core::{St, bhv_addr};
use serde::{Deserialize, Deserializer, Serialize, Serializer};
use serde_json::Value;

use super::util::dist;
use crate::objective::{Cx, LaneRole, Objective, StitchSpec};

/// A single star as 1-based `COURSE:BIT` (`"THI:3"`, `"SL:7"`, `"13:3"`).
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct StarRef {
    /// Index into `St::course_stars` (course - 1).
    pub idx: usize,
    /// Bit index `0..=6` (1-based bit - 1).
    pub bit: u8,
}

fn course_idx(s: &str) -> Option<usize> {
    const NAMES: [&str; 25] = [
        "BOB", "WF", "JRB", "CCM", "BBH", "HMC", "LLL", "SSL", "DDD", "SL", "WDW", "TTM", "THI", "TTC", "RR",
        "BITDW", "BITFS", "BITS", "PSS", "COTMC", "TOTWC", "VCUTM", "WMOTR", "SA", "CAKE",
    ];
    let up = s.trim().to_ascii_uppercase();
    if let Some(i) = NAMES.iter().position(|n| *n == up) {
        return Some(i);
    }
    let n: usize = up.parse().ok()?;
    (1..=25).contains(&n).then(|| n - 1)
}

impl StarRef {
    pub fn parse(s: &str) -> Result<Self> {
        let (c, b) = s.split_once(':').ok_or_else(|| anyhow!("star ref '{s}' must be COURSE:BIT (e.g. THI:3)"))?;
        let idx = course_idx(c).ok_or_else(|| anyhow!("unknown course '{c}' in star ref '{s}'"))?;
        let bit: u8 = b.trim().parse().map_err(|_| anyhow!("bad bit '{b}' in star ref '{s}'"))?;
        if !(1..=7).contains(&bit) {
            bail!("star ref '{s}': BIT is 1-based 1..=7 (7 = 100c), never a hex mask");
        }
        Ok(Self { idx, bit: bit - 1 })
    }

    pub fn collected(&self, st: &St) -> bool {
        st.course_stars.get(self.idx).is_some_and(|m| m & (1 << self.bit) != 0)
    }
}

impl<'de> Deserialize<'de> for StarRef {
    fn deserialize<D: Deserializer<'de>>(d: D) -> std::result::Result<Self, D::Error> {
        let s = String::deserialize(d)?;
        StarRef::parse(&s).map_err(serde::de::Error::custom)
    }
}

impl Serialize for StarRef {
    fn serialize<S: Serializer>(&self, s: S) -> std::result::Result<S::Ok, S::Error> {
        s.serialize_str(&format!("{}:{}", self.idx + 1, self.bit + 1))
    }
}

/// The gate params shared by every lens kind (see the module docs).
#[derive(Deserialize, Default, Debug)]
#[serde(deny_unknown_fields)]
pub struct LensGate {
    #[serde(default)]
    pub silent_if_star: Vec<StarRef>,
    #[serde(default)]
    pub require_star: Vec<StarRef>,
    #[serde(default)]
    pub gate_min_stars: Option<i16>,
    #[serde(default)]
    pub gate_max_stars: Option<i16>,
    #[serde(default)]
    pub gate_near_bhv: Option<String>,
    #[serde(default)]
    pub gate_near_radius: Option<f32>,
    #[serde(default)]
    pub gate_near_live: bool,
    #[serde(default)]
    pub gate_min_coins: Option<i16>,
    #[serde(default)]
    pub gate_max_coins: Option<i16>,
}

pub const GATE_KEYS: [&str; 9] = [
    "silent_if_star",
    "require_star",
    "gate_min_stars",
    "gate_max_stars",
    "gate_min_coins",
    "gate_max_coins",
    "gate_near_bhv",
    "gate_near_radius",
    "gate_near_live",
];

impl LensGate {
    /// Removes the gate keys from `params`; `None` when there are none.
    pub fn take(params: &mut Value) -> Result<Option<Self>> {
        let Some(map) = params.as_object_mut() else { return Ok(None) };
        let mut g = serde_json::Map::new();
        for k in GATE_KEYS {
            if let Some(v) = map.remove(k) {
                g.insert(k.to_string(), v);
            }
        }
        if g.is_empty() {
            return Ok(None);
        }
        let gate: LensGate = serde_json::from_value(Value::Object(g))?;
        if gate.gate_near_bhv.is_some() != gate.gate_near_radius.is_some() {
            bail!("gate_near_bhv and gate_near_radius must be given together");
        }
        Ok(Some(gate))
    }

    pub fn active(&self, st: &St) -> bool {
        if self.silent_if_star.iter().any(|s| s.collected(st)) {
            return false;
        }
        if !self.require_star.iter().all(|s| s.collected(st)) {
            return false;
        }
        if self.gate_min_stars.is_some_and(|m| st.stars < m) || self.gate_max_stars.is_some_and(|m| st.stars > m) {
            return false;
        }
        let coins = st.coins as i32;
        if self.gate_min_coins.is_some_and(|m| coins < m as i32) || self.gate_max_coins.is_some_and(|m| coins > m as i32) {
            return false;
        }
        if let (Some(name), Some(r)) = (&self.gate_near_bhv, self.gate_near_radius) {
            let Some(bhv) = bhv_addr(name) else { return false };
            let objs = st.objects.as_deref().map(|v| v.as_slice()).unwrap_or(&[]);
            return objs
                .iter()
                .any(|o| o.bhv == bhv && (!self.gate_near_live || o.action != 0) && dist(o.pos, st.pos) <= r);
        }
        true
    }
}

/// A lens wrapped in a [`LensGate`]: identical to the inner lens while the
/// gate holds, silent otherwise.
pub struct Gated {
    pub inner: Box<dyn Objective>,
    pub gate: LensGate,
}

impl Objective for Gated {
    fn fields(&self) -> &[&'static str] {
        self.inner.fields()
    }
    fn eval(&self, st: &St, cx: &mut Cx) {
        if self.gate.active(st) {
            self.inner.eval(st, cx);
        }
    }
    fn needs_objects(&self) -> bool {
        self.inner.needs_objects() || self.gate.gate_near_bhv.is_some()
    }
    fn pos_grid(&self) -> Option<u32> {
        self.inner.pos_grid()
    }
    fn is_group(&self) -> bool {
        self.inner.is_group()
    }
    fn in_group(&self, st: &St) -> bool {
        self.gate.active(st) && self.inner.in_group(st)
    }
    fn busy(&self, st: &St) -> bool {
        self.inner.busy(st)
    }
    fn can_be_busy(&self) -> bool {
        self.inner.can_be_busy()
    }
    fn tracks_red_coins(&self, st: &St) -> bool {
        self.gate.active(st) && self.inner.tracks_red_coins(st)
    }
    fn tracks_coins(&self, st: &St) -> bool {
        self.gate.active(st) && self.inner.tracks_coins(st)
    }
    fn tracks_coins_anywhere(&self) -> bool {
        self.inner.tracks_coins_anywhere()
    }
    fn require_100c_first(&self, st: &St) -> bool {
        self.inner.require_100c_first(st)
    }
    fn red_prereqs(&self, st: &St) -> Option<[u8; 8]> {
        self.inner.red_prereqs(st)
    }
    fn rare_directives(&self) -> &[String] {
        self.inner.rare_directives()
    }
    fn directive_weight(&self, st: &St, kind: &str) -> Option<f64> {
        self.inner.directive_weight(st, kind)
    }
    fn tech_spec(&self, speedup: bool) -> Option<&str> {
        self.inner.tech_spec(speedup)
    }
    fn exclude_directives(&self) -> &[String] {
        self.inner.exclude_directives()
    }
    fn near_star_boost(&self) -> Option<(f64, f64)> {
        self.inner.near_star_boost()
    }
    fn route_share(&self, st: &St) -> Option<f64> {
        self.inner.route_share(st)
    }
    fn stage_bonus(&self, st: &St) -> Option<i32> {
        self.inner.stage_bonus(st)
    }
    fn stage_min_frames(&self) -> Option<u32> {
        self.inner.stage_min_frames()
    }
    fn stage_max_frames(&self) -> Option<u32> {
        self.inner.stage_max_frames()
    }
    fn stage_max_zone_frames(&self) -> Option<u32> {
        self.inner.stage_max_zone_frames()
    }
    fn stage_progress(&self) -> Option<&crate::objectives::progress::StageProgress> {
        self.inner.stage_progress()
    }
    fn versions(&self) -> &[obrrt_core::Version] {
        self.inner.versions()
    }
    fn stitch_spec(&self) -> Option<StitchSpec> {
        self.inner.stitch_spec()
    }
    fn stitch_active(&self, st: &St) -> bool {
        self.gate.active(st) && self.inner.stitch_active(st)
    }
    fn rng_lens_near(&self, st: &St, margin: f32) -> bool {
        self.gate.active(st) && self.inner.rng_lens_near(st, margin)
    }
    fn lane_role(&self) -> LaneRole {
        self.inner.lane_role()
    }
    fn milestone_mask(&self) -> u32 {
        self.inner.milestone_mask()
    }
    fn held_field(&self) -> Option<u8> {
        self.inner.held_field()
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    fn st_with(course_idx: usize, mask: u8, stars: i16) -> St {
        let mut st = St::default();
        st.course_stars[course_idx] = mask;
        st.stars = stars;
        st
    }

    #[test]
    fn v105_star_ref_parses_one_based_course_bits() {
        assert_eq!(StarRef::parse("THI:3").unwrap(), StarRef { idx: 12, bit: 2 });
        assert_eq!(StarRef::parse("sl:7").unwrap(), StarRef { idx: 9, bit: 6 });
        assert_eq!(StarRef::parse("13:3").unwrap(), StarRef { idx: 12, bit: 2 });
        assert!(StarRef::parse("SL:0x40").is_err());
        assert!(StarRef::parse("SL:0").is_err());
        assert!(StarRef::parse("XYZ:1").is_err());
        let r = StarRef::parse("THI:3").unwrap();
        let back: StarRef = serde_json::from_value(serde_json::to_value(r).unwrap()).unwrap();
        assert_eq!(back, r);
    }

    #[test]
    fn v105_gate_take_strips_keys_and_validates() {
        let mut p = json!({"step": 1600, "silent_if_star": ["THI:3"], "gate_max_stars": 90});
        let g = LensGate::take(&mut p).unwrap().unwrap();
        assert_eq!(p, json!({"step": 1600}));
        assert_eq!(g.silent_if_star, vec![StarRef { idx: 12, bit: 2 }]);
        let mut none = json!({"step": 1600});
        assert!(LensGate::take(&mut none).unwrap().is_none());
        let mut half = json!({"gate_near_bhv": "bhvMrI"});
        assert!(LensGate::take(&mut half).is_err());
    }

    #[test]
    fn v105_gate_silent_if_star_and_star_window() {
        let g = LensGate { silent_if_star: vec![StarRef::parse("THI:3").unwrap()], gate_max_stars: Some(90), ..Default::default() };
        assert!(g.active(&st_with(12, 0b0000_0011, 85)));
        assert!(!g.active(&st_with(12, 0b0000_0100, 85)), "THI:3 collected -> silent");
        assert!(!g.active(&st_with(12, 0, 91)), "over gate_max_stars -> silent");
    }

    #[test]
    fn v112_gate_coin_window_silences_chill_bully_after_20_coins() {
        let mut p = json!({"max_dist": 1500, "star": [10, 1], "gate_max_coins": 20});
        let g = LensGate::take(&mut p).unwrap().unwrap();
        assert_eq!(p, json!({"max_dist": 1500, "star": [10, 1]}));
        assert_eq!(g.gate_max_coins, Some(20));
        let mut st = st_with(9, 0b0000_0001, 60);
        for (c, live) in [(0, true), (19, true), (20, true), (21, false), (64, false), (79, false), (100, false)] {
            st.coins = c;
            assert_eq!(g.active(&st), live, "coins={c}");
        }
        let lo = LensGate { gate_min_coins: Some(30), ..Default::default() };
        st.coins = 29;
        assert!(!lo.active(&st));
        st.coins = 30;
        assert!(lo.active(&st));
    }

    #[test]
    fn v107_require_star_silences_until_all_collected() {
        // THI course idx 12: bit 6 = THI:7 (100c), bit 2 = THI:3 (Koopa rematch).
        let g = LensGate {
            require_star: vec![StarRef::parse("THI:7").unwrap()],
            silent_if_star: vec![StarRef::parse("THI:3").unwrap()],
            ..Default::default()
        };
        assert!(!g.active(&st_with(12, 0b0000_0011, 85)), "THI:100c trial (THI:7 missing) -> silent");
        assert!(g.active(&st_with(12, 0b0100_0011, 86)), "THI:7 held, race pending -> live");
        assert!(!g.active(&st_with(12, 0b0100_0111, 87)), "race star held -> silent");
        let lens = crate::objectives::build(
            "KoopaRaceReachFlag",
            &json!({"step": 1600, "require_star": ["THI:7"], "silent_if_star": ["THI:3"]}),
        )
        .unwrap();
        assert_eq!(lens.fields(), &["mario_goal", "lead", "won", "reward"]);
        assert!(crate::objectives::build("KoopaRaceReachFlag", &json!({"require_star": ["THI:0x40"]})).is_err());
    }

    #[test]
    fn v105_gated_koopa_race_is_silent_after_thi3() {
        let lens = crate::objectives::build(
            "KoopaRaceReachFlag",
            &json!({"step": 1600, "silent_if_star": ["THI:3"]}),
        )
        .unwrap();
        // Without objects the inner Race lens is silent anyway; the gate must not
        // break parsing and must report needs_objects from the inner lens.
        assert!(lens.needs_objects());
        assert_eq!(lens.fields(), &["mario_goal", "lead", "won", "reward"]);
        // Unknown gate-like key still fails loudly in the inner kind or gate.
        assert!(crate::objectives::build("KoopaRaceReachFlag", &json!({"silent_if_star": ["THI:0x4"]})).is_err());
    }

    #[test]
    fn v105_gate_near_requires_loaded_object_in_range() {
        let g = LensGate {
            gate_near_bhv: Some("bhvMrI".into()),
            gate_near_radius: Some(1500.0),
            ..Default::default()
        };
        // No objects loaded -> silent (the old LLLMrICount wrote count=0 on 100% of cells).
        assert!(!g.active(&St::default()));
        use crate::testutil::{obj, st, with_objects};
        let mario = st([0.0, 0.0, 0.0], 0.0, 22, 1, 0);
        let mut far = obj("bhvMrI", 3, [3000.0, 0.0, 0.0]);
        assert!(!g.active(&with_objects(mario.clone(), vec![far.clone()])), "MrI out of range -> silent");
        far.pos = [800.0, 0.0, 0.0];
        assert!(g.active(&with_objects(mario.clone(), vec![far.clone()])), "MrI in range -> active");
        let live = LensGate { gate_near_live: true, ..g };
        assert!(!live.active(&with_objects(mario.clone(), vec![far.clone()])), "action 0 (hidden) -> silent");
        far.action = 1;
        assert!(live.active(&with_objects(mario, vec![far])));
    }

    #[test]
    fn v105_directive_rule_has_and_missing_stars() {
        use crate::objectives::progress::DirectiveRule;
        let thi: DirectiveRule = serde_json::from_value(json!({
            "has_stars": ["THI:3"], "missing_stars": ["THI:7"], "weights": {"WarpHole::Enter": 0.0}
        }))
        .unwrap();
        assert!(!thi.matches(&st_with(12, 0b000_0000, 80)), "race not done -> rule off");
        assert!(thi.matches(&st_with(12, 0b000_0100, 86)), "race done, 100c missing -> gate WarpHole");
        assert!(!thi.matches(&st_with(12, 0b100_0100, 87)), "100c done -> rule off");
        let sl: DirectiveRule =
            serde_json::from_value(json!({"missing_stars": ["SL:5", "SL:7"], "weights": {}})).unwrap();
        assert!(sl.matches(&st_with(9, 0b000_1111, 94)));
        assert!(!sl.matches(&st_with(9, 0b001_1111, 95)), "SL:5 collected -> igloo allowed again");
        assert!(serde_json::from_value::<DirectiveRule>(json!({"has_stars": ["SL:0x40"]})).is_err());
    }
}
