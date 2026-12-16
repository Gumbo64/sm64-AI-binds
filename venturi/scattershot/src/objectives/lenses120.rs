//! Opt-in 120-star Lenses: TTC clock-hand phase, timed cap state, and active
//! object counts for multi-object stars.

use obrrt_core::{St, bhv_addr};
use serde::Deserialize;

use super::util::dist;
use crate::objective::{Cx, LaneRole, Objective};

fn default_clock_center() -> [f32; 3] {
    [-205.0, 2500.0, 7000.0]
}
fn default_clock_radius() -> f32 {
    1000.0
}
fn default_sub_sectors() -> u32 {
    8
}
fn default_timer_step() -> u16 {
    150
}

/// Maps `bhvClockMinuteHand`'s `oFaceAngleRoll` (`u16`) to SM64's exact
/// `gTTCSpeedSetting` (`clock_arm.inc.c`):
/// - `0` = `TTC_SPEED_SLOW` (3 o'clock, `0x954C..0xF546`)
/// - `1` = `TTC_SPEED_FAST` (9 o'clock, `0x0AAA..0x6AA4`)
/// - `2` = `TTC_SPEED_RANDOM` (6 o'clock, `0x6AA4..0x954C`)
/// - `3` = `TTC_SPEED_STOPPED` (12 o'clock, `< 0x0AAA` or `>= 0xF546`)
pub fn clock_roll_to_ttc_speed(roll: u16) -> i32 {
    if roll < 0x0AAA || roll >= 0xF546 {
        3
    } else if roll < 0x6AA4 {
        1
    } else if roll < 0x954C {
        2
    } else {
        0
    }
}

/// Passive TTC clock-face lens for Castle Upstairs (`L6 A2`).
///
/// Active only within `radius` of `center` (defaults to the TTC clock face
/// `[-205, 2500, 7000]`, radius `1000`). Reads `bhvClockMinuteHand`'s
/// `Obj::value` (`oFaceAngleRoll`), emitting SM64's exact 4 TTC speed sectors
/// (`speed`) and optional angular subdivisions (`phase`, default 8) so `venturi`
/// keys the exact clock-hand entry phase without `PhaseLens` drift or
/// `sub_prog` inflation.
#[derive(Deserialize)]
pub struct ClockHand {
    #[serde(default = "default_clock_center")]
    pub center: [f32; 3],
    #[serde(default = "default_clock_radius")]
    pub radius: f32,
    /// Optional fine angular bins around the 360-degree clock face (default 8; 0 disables `phase`).
    #[serde(default = "default_sub_sectors")]
    pub sub_sectors: u32,
}

impl Objective for ClockHand {
    fn fields(&self) -> &[&'static str] {
        &["speed", "phase"]
    }

    fn needs_objects(&self) -> bool {
        true
    }

    fn eval(&self, st: &St, cx: &mut Cx) {
        if dist(st.pos, self.center) >= self.radius {
            return;
        }
        let Some(bhv) = bhv_addr("bhvClockMinuteHand") else {
            return;
        };
        let Some(hand) = st.objects().iter().find(|o| o.bhv == bhv) else {
            return;
        };
        let roll = hand.value as u16;
        cx.put(0, clock_roll_to_ttc_speed(roll));
        if self.sub_sectors > 0 {
            let phase = ((roll as u32 * self.sub_sectors) >> 16) as i32;
            cx.put(1, phase);
        }
        cx.all_children();
    }
    /// The hands turn by themselves: no milestones.
    fn milestone_mask(&self) -> u32 {
        0
    }
}

/// Active timed-cap state: emits `(st.mario_flags & 0x0E)` (Wing / Metal / Vanish)
/// plus an optional coarse `cap_timer / timer_step` bin (default `150`, disabled
/// if `0`). Emits nothing while no timed cap is active.
///
/// v90 anti-bloat knobs (`WMotRCap` took `219,448` cells / `12v` because a Wing
/// Cap is worn in every WMotR cell and `1800 / 150` timer bins multiplied them):
/// - `level`/`area`: silent elsewhere;
/// - `expiring_below`: silent while `cap_timer > expiring_below` (only the
///   run-out window, where the timer actually matters, is split);
/// - `max_tiers`: clamps the timer bin to `0..max_tiers`.
#[derive(Deserialize)]
pub struct CapState {
    #[serde(default = "default_timer_step")]
    pub timer_step: u16,
    #[serde(default)]
    pub level: Option<u16>,
    #[serde(default)]
    pub area: Option<u8>,
    #[serde(default)]
    pub expiring_below: Option<u16>,
    #[serde(default)]
    pub max_tiers: Option<u16>,
}

impl Objective for CapState {
    fn fields(&self) -> &[&'static str] {
        &["caps", "timer"]
    }

    fn eval(&self, st: &St, cx: &mut Cx) {
        let caps = (st.mario_flags & 0x0E) as i32;
        if caps == 0
            || self.level.is_some_and(|l| st.level != l)
            || self.area.is_some_and(|a| st.area != a)
            || self.expiring_below.is_some_and(|t| st.cap_timer > t)
        {
            return;
        }
        cx.put(0, caps);
        if self.timer_step > 0 {
            let mut bin = (st.cap_timer / self.timer_step) as i32;
            if let Some(m) = self.max_tiers {
                bin = bin.min(m.max(1) as i32 - 1);
            }
            cx.put(1, bin);
        }
        cx.all_children();
    }
}

/// Counts active objects matching any behaviour in `bhv` (optionally filtered
/// to within `radius` of `center`, or within `radius` of Mario when `center`
/// is omitted), clamped to `max_count` if set. Useful for multi-object stars
/// (Boos in BBH, Piranhas in THI, Pillars in SSL, Exclamation Boxes in WDW).
/// Optional `level`/`area` gate the lens to a specific place, and
/// `star_missing` (`[course, index]`) silences it once that star is collected.
#[derive(Deserialize)]
pub struct ObjectCount {
    pub bhv: Vec<String>,
    #[serde(default)]
    pub max_count: Option<i32>,
    #[serde(default)]
    pub radius: Option<f32>,
    #[serde(default)]
    pub center: Option<[f32; 3]>,
    #[serde(default)]
    pub level: Option<u16>,
    #[serde(default)]
    pub area: Option<u8>,
    /// `[course, star_index]` (1-based index as in SM64 star naming); silent when collected.
    #[serde(default)]
    pub star_missing: Option<[i16; 2]>,
    /// Behaviours whose ACTIVE presence (`oAction >= 1`) silences the Lens
    /// (e.g. once `bhvGhostHuntBigBoo` is active the BBH:S1 boo hunt is over,
    /// so the boo count stops holding 92% of the cells).
    #[serde(default)]
    pub silent_when_active: Vec<String>,
}

impl Objective for ObjectCount {
    fn fields(&self) -> &[&'static str] {
        &["count"]
    }

    fn needs_objects(&self) -> bool {
        true
    }

    fn eval(&self, st: &St, cx: &mut Cx) {
        if let Some(level) = self.level {
            if st.level != level {
                return;
            }
        }
        if let Some(area) = self.area {
            if st.area != area {
                return;
            }
        }
        if let Some([course, idx]) = self.star_missing {
            if st.has_star(course, (idx.max(1) - 1) as u8) {
                return;
            }
        }
        let Some(objs) = st.objects.as_deref() else {
            return;
        };
        if !self.silent_when_active.is_empty() {
            let active: Vec<u32> = self.silent_when_active.iter().filter_map(|name| bhv_addr(name)).collect();
            if objs.iter().any(|o| active.contains(&o.bhv) && o.action >= 1) {
                return;
            }
        }
        let target_bhvs: Vec<u32> = self.bhv.iter().filter_map(|name| bhv_addr(name)).collect();
        let origin = self.center.unwrap_or(st.pos);
        let mut count = 0i32;
        for o in objs {
            if !target_bhvs.contains(&o.bhv) {
                continue;
            }
            if let Some(r) = self.radius
                && dist(o.pos, origin) > r
            {
                continue;
            }
            count += 1;
        }
        if let Some(max_c) = self.max_count {
            count = count.min(max_c.max(0));
        }
        cx.put(0, count);
        cx.all_children();
    }
    fn lane_role(&self) -> LaneRole {
        LaneRole::Countdown { max: self.max_count.unwrap_or(8).clamp(1, 32) }
    }
}

/// A loose, moving coin worth `value` (default 5: the blue coin a Huge Goomba
/// or Mr. I drops; `bhv_coin_init` switches it to `bhvYellowCoin` and gives it
/// a random yaw and forward speed) measured against a fixed `point`.
///
/// Built for the THI 100-coin + Koopa overlap: US 7310M walks Mario into the
/// Goomba's sliding coin on the input the Koopa-the-Quick dialog locks him
/// (READING_NPC_DIALOG is intangible), so the coin pays out on the first
/// tangible input, which is also the input Koopa spawns the reward. Both star
/// cutscenes then run at once. Without this lens every launch direction
/// shares one archive cell and the search cannot keep the few launches that
/// slide toward Koopa's stop point.
///
/// Fields (only while Mario's coins are in `min_coins..=max_coins`, inside the
/// optional `level`/`area`, and a matching coin is loaded):
/// - `coin_dist`: xz distance from the coin nearest `point` to `point`, in
///   buckets of `step`, capped at `max_bucket`;
/// - `mario_coin`: xz distance Mario -> that coin in buckets of `near_step`,
///   capped at `near_max`; written only while Mario is within `near_gate` of
///   `point` (anti-bloat).
///
/// `{"kind":"LooseCoin","params":{"point":[7292,-1535,-6530],"level":13,"area":1,"min_coins":85,"max_coins":99}}`
#[derive(Deserialize)]
pub struct LooseCoin {
    pub point: [f32; 3],
    #[serde(default = "default_loose_value")]
    pub value: i32,
    #[serde(default = "default_loose_step")]
    pub step: f32,
    #[serde(default = "default_loose_max_bucket")]
    pub max_bucket: i32,
    #[serde(default = "default_loose_near_step")]
    pub near_step: f32,
    #[serde(default = "default_loose_near_max")]
    pub near_max: i32,
    #[serde(default = "default_loose_near_gate")]
    pub near_gate: f32,
    /// Distance cap (XZ) for anti-bloat silence: silent when the coin is `> max_dist` from `point`
    /// OR Mario is `> max_dist` from both `point` and the coin (`<= 0` disables).
    #[serde(default = "default_loose_max_dist")]
    pub max_dist: Option<f32>,
    #[serde(default)]
    pub min_coins: i16,
    #[serde(default = "default_loose_max_coins")]
    pub max_coins: i16,
    #[serde(default)]
    pub level: Option<u16>,
    #[serde(default)]
    pub area: Option<u8>,
}

fn default_loose_value() -> i32 {
    5
}
fn default_loose_step() -> f32 {
    300.0
}
fn default_loose_max_bucket() -> i32 {
    3
}
fn default_loose_near_step() -> f32 {
    150.0
}
fn default_loose_near_max() -> i32 {
    1
}
fn default_loose_near_gate() -> f32 {
    700.0
}
fn default_loose_max_dist() -> Option<f32> {
    Some(2000.0)
}
fn default_loose_max_coins() -> i16 {
    99
}

fn xz(a: [f32; 3], b: [f32; 3]) -> f32 {
    ((a[0] - b[0]).powi(2) + (a[2] - b[2]).powi(2)).sqrt()
}

impl Objective for LooseCoin {
    fn fields(&self) -> &[&'static str] {
        &["coin_dist", "mario_coin"]
    }

    fn needs_objects(&self) -> bool {
        true
    }

    fn eval(&self, st: &St, cx: &mut Cx) {
        if self.level.is_some_and(|l| l != st.level) || self.area.is_some_and(|a| a != st.area) {
            return;
        }
        if st.coins >= 100
            || st.coins < self.min_coins
            || st.coins > self.max_coins
            || ((1..=15).contains(&st.course) && st.has_star(st.course, 6))
        {
            return;
        }
        let Some(objs) = st.objects.as_deref() else {
            return;
        };
        let Some(yellow) = bhv_addr("bhvYellowCoin") else {
            return;
        };
        let Some(coin) = objs
            .iter()
            .filter(|o| o.bhv == yellow && o.value == self.value)
            .min_by(|a, b| xz(a.pos, self.point).total_cmp(&xz(b.pos, self.point)))
        else {
            return;
        };
        let d = xz(coin.pos, self.point);
        if let Some(md) = self.max_dist && md > 0.0 {
            if d > md || (xz(st.pos, self.point) > md && xz(st.pos, coin.pos) > md) {
                return;
            }
        }
        // Anti-bloat cap (`<= 12v` mathematically): 4 coin_dist tiers (`0..=3`) when far,
        // plus `4 * 2 = 8` (coin_dist x mario_coin `0..=1`) when Mario is within `near_gate`.
        let max_b = self.max_bucket.clamp(0, 3);
        let near_m = self.near_max.clamp(0, 1);
        cx.put(0, ((d / self.step).floor() as i32).clamp(0, max_b));
        if xz(st.pos, self.point) <= self.near_gate {
            cx.put(1, ((xz(st.pos, coin.pos) / self.near_step).floor() as i32).clamp(0, near_m));
        }
        cx.all_children();
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::objective::Tree;
    use crate::testutil::{obj, st, with_objects};

    #[test]
    fn clock_hand_maps_exact_sm64_ttc_speeds_and_is_region_gated() {
        let json = r#"{
            "kind": "Root",
            "params": { "grid_log2": 10 },
            "children": [
                { "kind": "ClockHand", "name": "TTCClock", "params": {} }
            ]
        }"#;
        let tree = Tree::load(json).unwrap();
        assert!(tree.objects);

        let mk_clock = |pos: [f32; 3], roll: u16| {
            let mut hand = obj("bhvClockMinuteHand", 5, [-205.0, 2500.0, 7000.0]);
            hand.value = roll as i32;
            with_objects(st(pos, 0.0, 6, 2, 1), vec![hand])
        };

        let speed_and_phase = |s: &St| {
            let k = tree.key(s);
            let sp = k.iter().find(|e| e.0 == 1 && e.1 == 0).map(|e| e.2);
            let ph = k.iter().find(|e| e.0 == 1 && e.1 == 1).map(|e| e.2);
            (sp, ph)
        };

        // 12 o'clock (STOPPED = 3), 9 o'clock (FAST = 1), 6 o'clock (RANDOM = 2), 3 o'clock (SLOW = 0).
        assert_eq!(speed_and_phase(&mk_clock([-205.0, 2500.0, 6800.0], 0x0000)), (Some(3), Some(0)));
        assert_eq!(speed_and_phase(&mk_clock([-205.0, 2500.0, 6800.0], 0xFF00)), (Some(3), Some(7)));
        assert_eq!(speed_and_phase(&mk_clock([-205.0, 2500.0, 6800.0], 0x4000)), (Some(1), Some(2)));
        assert_eq!(speed_and_phase(&mk_clock([-205.0, 2500.0, 6800.0], 0x8000)), (Some(2), Some(4)));
        assert_eq!(speed_and_phase(&mk_clock([-205.0, 2500.0, 6800.0], 0xC000)), (Some(0), Some(6)));

        // Outside radius: emits nothing.
        assert_eq!(speed_and_phase(&mk_clock([3000.0, 2500.0, 7000.0], 0x4000)), (None, None));
    }

    #[test]
    fn cap_state_emits_only_when_timed_cap_active() {
        let json = r#"{
            "kind": "Root",
            "params": { "grid_log2": 10 },
            "children": [
                { "kind": "CapState", "name": "Cap", "params": { "timer_step": 150 } }
            ]
        }"#;
        let tree = Tree::load(json).unwrap();
        assert!(!tree.objects);

        let mut normal = st([0.0; 3], 0.0, 9, 1, 0);
        normal.mario_flags = 0x01; // normal cap only
        normal.cap_timer = 0;
        assert!(!tree.key(&normal).iter().any(|e| e.0 == 1));

        let mut wing = normal.clone();
        wing.mario_flags = 0x09; // normal + wing (0x08)
        wing.cap_timer = 460; // 460 / 150 = 3
        let kw = tree.key(&wing);
        assert_eq!(kw.iter().find(|e| e.0 == 1 && e.1 == 0).map(|e| e.2), Some(0x08));
        assert_eq!(kw.iter().find(|e| e.0 == 1 && e.1 == 1).map(|e| e.2), Some(3));
    }

    #[test]
    fn object_count_counts_and_clamps_matching_objects() {
        let json = r#"{
            "kind": "Root",
            "params": { "grid_log2": 10 },
            "children": [
                {
                    "kind": "ObjectCount",
                    "name": "Boos",
                    "params": {
                        "bhv": ["bhvGhostHuntBoo", "bhvBoo"],
                        "max_count": 5,
                        "center": [0.0, 0.0, 0.0],
                        "radius": 2000.0
                    }
                }
            ]
        }"#;
        let tree = Tree::load(json).unwrap();
        assert!(tree.objects);

        let objs = vec![
            obj("bhvGhostHuntBoo", 1, [100.0, 0.0, 100.0]),
            obj("bhvGhostHuntBoo", 2, [200.0, 0.0, 100.0]),
            obj("bhvBoo", 3, [300.0, 0.0, 100.0]),
            obj("bhvBoo", 4, [5000.0, 0.0, 0.0]), // outside radius
            obj("bhvYellowCoin", 5, [0.0, 0.0, 0.0]), // non-matching bhv
        ];
        let s = with_objects(st([0.0; 3], 0.0, 4, 1, 0), objs);
        let k = tree.key(&s);
        assert_eq!(k.iter().find(|e| e.0 == 1 && e.1 == 0).map(|e| e.2), Some(3));

        let many: Vec<_> = (0..8).map(|i| obj("bhvBoo", i, [i as f32 * 10.0, 0.0, 0.0])).collect();
        let s_many = with_objects(st([0.0; 3], 0.0, 4, 1, 0), many);
        let k_many = tree.key(&s_many);
        assert_eq!(k_many.iter().find(|e| e.0 == 1 && e.1 == 0).map(|e| e.2), Some(5));
    }

    #[test]
    fn object_count_silences_once_big_boo_is_active() {
        let json = r#"{
            "kind": "Root",
            "params": { "grid_log2": 10 },
            "children": [
                {
                    "kind": "ObjectCount",
                    "name": "BBHBoos",
                    "params": {
                        "bhv": ["bhvGhostHuntBoo", "bhvBoo"],
                        "max_count": 14,
                        "silent_when_active": ["bhvGhostHuntBigBoo"]
                    }
                }
            ]
        }"#;
        let tree = Tree::load(json).unwrap();
        let mut big = obj("bhvGhostHuntBigBoo", 9, [0.0, 0.0, 0.0]);
        let boos = vec![obj("bhvGhostHuntBoo", 1, [100.0, 0.0, 0.0])];
        // Big Boo still dormant (oAction 0): the boo count is keyed.
        let dormant = with_objects(st([0.0; 3], 0.0, 4, 1, 0), [boos.clone(), vec![big.clone()]].concat());
        assert!(tree.key(&dormant).iter().any(|e| e.0 == 1 && e.1 == 0));
        // Big Boo active (oAction >= 1): silent.
        big.action = 1;
        let active = with_objects(st([0.0; 3], 0.0, 4, 1, 0), [boos, vec![big]].concat());
        assert!(!tree.key(&active).iter().any(|e| e.0 == 1), "BBHBoos must be silent once Big Boo is active");
    }

    #[test]
    fn object_count_silences_on_wrong_level_area_or_collected_star() {
        let json = r#"{
            "kind": "Root",
            "params": { "grid_log2": 10 },
            "children": [
                {
                    "kind": "ObjectCount",
                    "name": "THIPiranhas",
                    "params": {
                        "bhv": ["bhvFirePiranhaPlant"],
                        "max_count": 5,
                        "level": 13,
                        "area": 2,
                        "star_missing": [13, 1]
                    }
                }
            ]
        }"#;
        let tree = Tree::load(json).unwrap();
        let plants: Vec<_> = (0..5).map(|i| obj("bhvFirePiranhaPlant", i, [i as f32 * 50.0, 0.0, 0.0])).collect();

        // Huge Island L13A2, S1 missing -> active.
        let huge = with_objects(st([0.0; 3], 0.0, 13, 2, 0), plants.clone());
        let k_huge = tree.key(&huge);
        assert_eq!(k_huge.iter().find(|e| e.0 == 1 && e.1 == 0).map(|e| e.2), Some(5));

        // Tiny Island L13A1 -> silent (wrong area).
        let tiny = with_objects(st([0.0; 3], 0.0, 13, 1, 0), plants.clone());
        assert!(!tree.key(&tiny).iter().any(|e| e.0 == 1), "THIPiranhas must be silent in L13A1");

        // Wrong level -> silent.
        let other = with_objects(st([0.0; 3], 0.0, 9, 2, 0), plants.clone());
        assert!(!tree.key(&other).iter().any(|e| e.0 == 1));

        // S1 collected (THI is course 13 -> course_stars index 12, bit 0 = star 1) -> silent.
        let mut done = st([0.0; 3], 0.0, 13, 2, 0);
        done.course_stars[12] |= 1 << 0; // S1 collected
        let done = with_objects(done, plants);
        assert!(!tree.key(&done).iter().any(|e| e.0 == 1), "THIPiranhas must be silent after S1 collected");
    }

    #[test]
    fn blue_switch_lens_keys_window_only() {
        let json = r#"{"kind":"BlueSwitchLens","params":{"level":4,"area":1}}"#;
        let tree = crate::objective::Tree::load(json).unwrap();
        // Inactive switch & hidden coins -> emits nothing.
        let inactive = with_objects(
            st([0.0; 3], 0.0, 4, 1, 0),
            vec![
                obj("bhvBlueCoinSwitch", 0, [0.0, 0.0, 0.0]),
                obj("bhvHiddenBlueCoin", 0, [100.0, 0.0, 0.0]),
            ],
        );
        assert!(tree.key(&inactive).is_empty());

        let mk_obj = |bhv: &str, slot: u16, act: i32, pos: [f32; 3]| {
            let mut o = obj(bhv, slot, pos);
            o.action = act;
            o
        };

        // Active ticking switch with 2 vs 1 visible hidden blue coins -> distinct keys.
        let active2 = with_objects(
            st([0.0; 3], 0.0, 4, 1, 0),
            vec![
                mk_obj("bhvBlueCoinSwitch", 0, 2, [0.0, 0.0, 0.0]),
                mk_obj("bhvHiddenBlueCoin", 1, 2, [100.0, 0.0, 0.0]),
                mk_obj("bhvHiddenBlueCoin", 2, 2, [300.0, 0.0, 200.0]),
            ],
        );
        let active1 = with_objects(
            st([0.0; 3], 0.0, 4, 1, 0),
            vec![
                mk_obj("bhvBlueCoinSwitch", 0, 2, [0.0, 0.0, 0.0]),
                mk_obj("bhvHiddenBlueCoin", 2, 2, [300.0, 0.0, 200.0]),
            ],
        );
        let k2 = tree.key(&active2);
        let k1 = tree.key(&active1);
        assert_eq!(k2.iter().find(|e| e.1 == 0).map(|e| e.2), Some(2));
        assert_ne!(
            k2.iter().find(|e| e.1 == 1).map(|e| e.2),
            k1.iter().find(|e| e.1 == 1).map(|e| e.2),
        );
    }

    #[test]
    fn moneybag_and_corkbox_dupe_lenses() {
        let mb_json = r#"{"kind":"MoneybagDupeLens","params":{"level":10,"area":1,"pos":[-2550.0,1150.0,-3900.0],"radius":800.0}}"#;
        let mb_tree = crate::objective::Tree::load(mb_json).unwrap();
        let far = with_objects(
            st([0.0, 0.0, 0.0], 0.0, 10, 1, 0),
            vec![obj("bhvMoneybag", 0, [-2550.0, 1150.0, -3900.0])],
        );
        assert!(mb_tree.key(&far).is_empty());

        let mut bag = obj("bhvMoneybag", 0, [-2550.0, 1150.0, -3900.0]);
        bag.action = 3;
        let near = with_objects(
            st([-2500.0, 1150.0, -3850.0], 0.0, 10, 1, 0),
            vec![bag.clone(), obj("bhvYellowCoin", 1, [-2510.0, 1150.0, -3860.0])],
        );
        let km = mb_tree.key(&near);
        assert_eq!(km.iter().find(|e| e.1 == 0).map(|e| e.2), Some(3));
        assert_eq!(km.iter().find(|e| e.1 == 1).map(|e| e.2), Some(1));
        assert_eq!(km.iter().find(|e| e.1 == 2).map(|e| e.2), Some(1));

        // Silent once 100 coins reached or 100c star collected, or with no nearby Moneybag.
        let mut at100 = near.clone();
        at100.coins = 100;
        assert!(mb_tree.key(&at100).is_empty(), "MoneybagDupeLens must be silent at >= 100 coins");
        let mut has100 = near.clone();
        has100.course = 10;
        has100.course_stars[9] |= 1 << 6;
        assert!(mb_tree.key(&has100).is_empty(), "MoneybagDupeLens must be silent after 100c star");
        let coins_only = with_objects(
            st([-2500.0, 1150.0, -3850.0], 0.0, 10, 1, 0),
            vec![obj("bhvYellowCoin", 1, [-2510.0, 1150.0, -3860.0])],
        );
        assert!(mb_tree.key(&coins_only).is_empty(), "MoneybagDupeLens must be silent with 0 live moneybags");

        // `max_awake_bags` silences the dupe lens once all meadow bags are awake.
        let mb_capped_json = r#"{"kind":"MoneybagDupeLens","params":{"level":10,"area":1,"pos":[-2550.0,1150.0,-3900.0],"radius":900.0,"max_awake_bags":20}}"#;
        let mb_capped = crate::objective::Tree::load(mb_capped_json).unwrap();
        let make_bags = |awake: usize, popping: usize| {
            let mut v = Vec::new();
            for i in 0..awake {
                let mut b = obj("bhvMoneybag", i as u16, [-2400.0, 1177.0, -4200.0]);
                b.action = 2;
                v.push(b);
            }
            for i in 0..popping {
                let mut b = obj("bhvMoneybag", (awake + i) as u16, [-2400.0, 1177.0, -4200.0]);
                b.action = 0;
                v.push(b);
            }
            with_objects(st([-2350.0, 1170.0, -4100.0], 0.0, 10, 1, 0), v)
        };
        assert!(!mb_capped.key(&make_bags(19, 10)).is_empty(), "active below max_awake_bags even with 10 popping");
        assert!(mb_capped.key(&make_bags(20, 0)).is_empty(), "silent once awake bags >= max_awake_bags");

        // Exhaustive sweep across phases, bag counts, and coin counts MUST stay <= 16v (never 196v!).
        let mut distinct = std::collections::HashSet::new();
        for act in 0..=7 {
            for nbags in 1..=5 {
                for ncoins in 0..=10 {
                    let mut objs_v = Vec::new();
                    for bi in 0..nbags {
                        let mut b = obj("bhvMoneybag", bi as u16, [-2550.0, 1150.0, -3900.0]);
                        b.action = act;
                        objs_v.push(b);
                    }
                    for ci in 0..ncoins {
                        objs_v.push(obj("bhvYellowCoin", (10 + ci) as u16, [-2510.0, 1150.0, -3860.0]));
                    }
                    let s = with_objects(st([-2500.0, 1150.0, -3850.0], 0.0, 10, 1, 0), objs_v);
                    let k = mb_tree.key(&s);
                    if !k.is_empty() {
                        distinct.insert(k);
                    }
                }
            }
        }
        assert!(distinct.len() <= 16, "MoneybagDupeLens must emit <= 16 distinct values, got {}", distinct.len());

        let cb_json = r#"{"kind":"CorkBoxDupeLens","params":{"level":12,"area":1}}"#;
        let cb_tree = crate::objective::Tree::load(cb_json).unwrap();
        let mut bx = obj("bhvBreakableBox", 7, [10.0, 0.0, 10.0]);
        bx.action = 1;
        let mut s_cb = with_objects(
            st([0.0, 0.0, 0.0], 0.0, 12, 1, 0),
            vec![bx, obj("bhvYellowCoin", 8, [20.0, 0.0, 20.0])],
        );
        s_cb.held_slot = Some(7);
        let kc = cb_tree.key(&s_cb);
        assert_eq!(kc.iter().find(|e| e.1 == 0).map(|e| e.2), Some((1 << 2) | 1));
        assert_eq!(kc.iter().find(|e| e.1 == 1).map(|e| e.2), Some(1));
    }

    #[test]
    fn clone_hold_lens_tracks_held_and_clones() {
        let json = r#"{"kind":"CloneHoldLens","params":{"level":14,"area":1,"bhv":"bhvBobomb"}}"#;
        let tree = crate::objective::Tree::load(json).unwrap();
        let mut b1 = obj("bhvBobomb", 3, [0.0, 0.0, 0.0]);
        b1.action = 2;
        let b2 = obj("bhvBobomb", 4, [50.0, 0.0, 0.0]);
        let mut s = with_objects(st([0.0; 3], 0.0, 14, 1, 0), vec![b1, b2]);
        s.held_slot = Some(3);
        let k = tree.key(&s);
        assert_eq!(k.iter().find(|e| e.1 == 0).map(|e| e.2), Some(1));
        assert_eq!(k.iter().find(|e| e.1 == 1).map(|e| e.2), Some(2));
        assert_eq!(k.iter().find(|e| e.1 == 2).map(|e| e.2), Some(2));
    }

    #[test]
    fn clone_hold_lens_gates_child_lens_only_while_holding_or_cloning() {
        let json = r#"{
            "kind": "Root",
            "params": { "grid_log2": 10 },
            "children": [{
                "kind": "CloneHoldLens",
                "name": "HoldBabyGate",
                "params": { "level": 5, "area": 1, "bhv": "bhvSmallPenguin" },
                "children": [{
                    "kind": "Lens",
                    "name": "MotherPenguinLens",
                    "params": {
                        "center": [3310.0, -4653.0, 4731.0],
                        "radius": 600.0,
                        "grid_log2": 6,
                        "speed_step": 10
                    }
                }]
            }]
        }"#;
        let tree = crate::objective::Tree::load(json).unwrap();
        let baby = obj("bhvSmallPenguin", 5, [3200.0, -4653.0, 4650.0]);

        // Empty-handed Mario inside MotherPenguinLens -> CloneHoldLens is inactive and
        // gates the child Lens off (0 child entries, preventing empty-handed bloat!).
        let empty = with_objects(st([3200.0, -4653.0, 4650.0], 25.0, 5, 1, 0), vec![baby.clone()]);
        let k_empty = tree.key(&empty);
        assert!(!k_empty.iter().any(|e| e.0 == 1), "empty-handed must not fire CloneHoldLens");
        assert!(!k_empty.iter().any(|e| e.0 == 2), "empty-handed must not populate child Lens");

        // Holding Baby Penguin inside MotherPenguinLens -> BOTH CloneHoldLens and child Lens fire!
        let mut holding = empty.clone();
        holding.holding = true;
        holding.held_slot = Some(5);
        let k_hold = tree.key(&holding);
        assert!(k_hold.iter().any(|e| e.0 == 1 && e.1 == 0 && e.2 == 1), "CloneHoldLens must fire when holding");
        assert!(k_hold.iter().any(|e| e.0 == 2), "CloneHoldLens must forward to child Lens when active");
    }
}

#[inline]
fn dist_sq_3(a: [f32; 3], b: [f32; 3]) -> f32 {
    let dx = a[0] - b[0];
    let dy = a[1] - b[1];
    let dz = a[2] - b[2];
    dx * dx + dy * dy + dz * dz
}

/// Keys the active blue coin switch timer phase and remaining visible blue coins
/// ONLY during the ~240f switch window (`bhvBlueCoinSwitch.action > 0` or any
/// `bhvHiddenBlueCoin.action == 2`). Zero key overhead outside the window.
#[derive(Debug, Clone, Deserialize)]
pub struct BlueSwitchLens {
    #[serde(default)]
    pub level: Option<u16>,
    #[serde(default)]
    pub area: Option<u8>,
    /// v112 compact mode (opt-in): emit ONE field `switch_act * coin_tiers +
    /// coin_tier` (`<= 4 * coin_tiers` values, e.g. `3` -> `<= 12v`) where
    /// `coin_tier = min(ceil(active_blue_coins / coin_step), coin_tiers - 1)`,
    /// instead of the 24-bit positional `active_blue_mask` (v111 JP
    /// `run2_v111_wf100c_bomp_bypass`: `WFBlueSwitch` 32v / 12,413 cells).
    #[serde(default)]
    pub coin_tiers: Option<i32>,
    #[serde(default = "default_blue_coin_step")]
    pub coin_step: i32,
}

fn default_blue_coin_step() -> i32 {
    2
}

impl Objective for BlueSwitchLens {
    fn fields(&self) -> &[&'static str] {
        &["switch_act", "active_blue_mask"]
    }

    fn needs_objects(&self) -> bool {
        true
    }

    fn eval(&self, st: &St, cx: &mut Cx) {
        if self.level.is_some_and(|l| st.level != l) || self.area.is_some_and(|a| st.area != a) {
            return;
        }
        let objs = st.objects.as_deref().map(|v| v.as_slice()).unwrap_or(&[]);
        let sw_bhv = obrrt_core::bhv_addr("bhvBlueCoinSwitch");
        let coin_bhv = obrrt_core::bhv_addr("bhvHiddenBlueCoin");

        let mut switch_act = 0i32;
        let mut active_mask = 0u32;
        let mut any_active_coin = false;
        let mut n_active = 0i32;
        for o in objs {
            if Some(o.bhv) == sw_bhv && o.action > 0 {
                switch_act = switch_act.max(o.action);
            } else if Some(o.bhv) == coin_bhv && o.action == 2 {
                any_active_coin = true;
                n_active += 1;
                let h = (o.pos[0].round() as i32).wrapping_mul(73856093)
                    ^ (o.pos[1].round() as i32).wrapping_mul(19349663)
                    ^ (o.pos[2].round() as i32).wrapping_mul(83492791);
                let bit = (h as u32) % 24;
                active_mask |= 1u32 << bit;
            }
        }
        if switch_act > 0 || any_active_coin {
            if let Some(tiers) = self.coin_tiers {
                let tiers = tiers.max(1);
                let step = self.coin_step.max(1);
                let tier = ((n_active + step - 1) / step).min(tiers - 1);
                cx.put(0, switch_act.clamp(0, 3) * tiers + tier);
                return;
            }
            cx.put(0, switch_act.clamp(0, 3));
            cx.put(1, active_mask as i32);
        }
    }
}

/// Keys moneybag dupe phase, remaining live moneybags, and nearby spawned yellow
/// coins (e.g. SL 100c moneybag dupe).
#[derive(Debug, Clone, Deserialize)]
pub struct MoneybagDupeLens {
    #[serde(default)]
    pub level: Option<u16>,
    #[serde(default)]
    pub area: Option<u8>,
    #[serde(default)]
    pub pos: Option<[f32; 3]>,
    #[serde(default)]
    pub radius: Option<f32>,
    /// Silent once at least this many awake `bhvMoneybag` instances (`o.action > 0`) exist.
    #[serde(default)]
    pub max_awake_bags: Option<i32>,
}

impl Objective for MoneybagDupeLens {
    fn fields(&self) -> &[&'static str] {
        &["moneybag_phase", "live_bags", "nearby_coins"]
    }

    fn needs_objects(&self) -> bool {
        true
    }

    fn eval(&self, st: &St, cx: &mut Cx) {
        if self.level.is_some_and(|l| st.level != l) || self.area.is_some_and(|a| st.area != a) {
            return;
        }
        // Silent once 100 coins reached or 100c star collected.
        if st.coins >= 100 || ((1..=15).contains(&st.course) && st.has_star(st.course, 6)) {
            return;
        }
        if let (Some(p), Some(r)) = (self.pos, self.radius)
            && dist_sq_3(st.pos, p) > r * r
        {
            return;
        }
        let objs = st.objects.as_deref().map(|v| v.as_slice()).unwrap_or(&[]);
        let bag_bhv = obrrt_core::bhv_addr("bhvMoneybag");
        let hidden_bhv = obrrt_core::bhv_addr("bhvMoneybagHidden");
        let yc_bhv = obrrt_core::bhv_addr("bhvYellowCoin");
        let myc_bhv = obrrt_core::bhv_addr("bhvMovingYellowCoin");

        let mut phase = 0i32;
        let mut live_bags = 0i32;
        let mut awake_bags = 0i32;
        let mut bag_near_mario = false;
        let mut has_nearby_coins = false;
        for o in objs {
            if Some(o.bhv) == bag_bhv || Some(o.bhv) == hidden_bhv {
                if let (Some(p), Some(r)) = (self.pos, self.radius)
                    && dist_sq_3(o.pos, p) > (r * 1.5) * (r * 1.5)
                {
                    continue;
                }
                live_bags += 1;
                if Some(o.bhv) == bag_bhv && o.action > 0 {
                    awake_bags += 1;
                }
                if dist_sq_3(o.pos, st.pos) <= 750.0 * 750.0 {
                    bag_near_mario = true;
                }
                if o.action > 0 {
                    phase = phase.max(o.action);
                }
            } else if !has_nearby_coins
                && (Some(o.bhv) == yc_bhv || Some(o.bhv) == myc_bhv)
                && dist_sq_3(o.pos, st.pos) <= 600.0 * 600.0
            {
                has_nearby_coins = true;
            }
        }
        if self.max_awake_bags.is_some_and(|m| awake_bags >= m) {
            return;
        }
        // Anti-bloat cap: fire ONLY near a live Moneybag, with <= 4 * 2 * 2 = 16 distinct values!
        if live_bags > 0 && bag_near_mario {
            cx.put(0, phase.clamp(0, 3));
            cx.put(1, live_bags.min(2));
            cx.put(2, has_nearby_coins as i32);
        }
    }
}

/// Keys cork box breakable dupe state (held / action + nearby spawned coins),
/// capped to <= 16 distinct values (`2 held * 4 act * 2 coins`).
#[derive(Debug, Clone, Deserialize)]
pub struct CorkBoxDupeLens {
    #[serde(default)]
    pub level: Option<u16>,
    #[serde(default)]
    pub area: Option<u8>,
    #[serde(default)]
    pub pos: Option<[f32; 3]>,
    #[serde(default)]
    pub radius: Option<f32>,
}

impl Objective for CorkBoxDupeLens {
    fn fields(&self) -> &[&'static str] {
        &["cork_state", "nearby_coins"]
    }

    fn needs_objects(&self) -> bool {
        true
    }

    fn eval(&self, st: &St, cx: &mut Cx) {
        if self.level.is_some_and(|l| st.level != l) || self.area.is_some_and(|a| st.area != a) {
            return;
        }
        if st.coins >= 100 || ((1..=15).contains(&st.course) && st.has_star(st.course, 6)) {
            return;
        }
        if let (Some(p), Some(r)) = (self.pos, self.radius)
            && dist_sq_3(st.pos, p) > r * r
        {
            return;
        }
        let objs = st.objects.as_deref().map(|v| v.as_slice()).unwrap_or(&[]);
        let box_bhv = obrrt_core::bhv_addr("bhvBreakableBox");
        let small_bhv = obrrt_core::bhv_addr("bhvBreakableBoxSmall");
        let yc_bhv = obrrt_core::bhv_addr("bhvYellowCoin");
        let myc_bhv = obrrt_core::bhv_addr("bhvMovingYellowCoin");

        let mut held = false;
        let mut max_act = 0i32;
        let mut has_nearby_coins = false;
        for o in objs {
            if Some(o.bhv) == box_bhv || Some(o.bhv) == small_bhv {
                let is_held = Some(o.slot) == st.held_slot;
                if is_held || dist_sq_3(o.pos, st.pos) <= 600.0 * 600.0 {
                    held |= is_held;
                    max_act = max_act.max(o.action);
                }
            } else if !has_nearby_coins
                && (Some(o.bhv) == yc_bhv || Some(o.bhv) == myc_bhv)
                && dist_sq_3(o.pos, st.pos) <= 600.0 * 600.0
            {
                has_nearby_coins = true;
            }
        }
        if held || max_act > 0 {
            cx.put(0, ((held as i32) << 2) | max_act.clamp(0, 3));
            cx.put(1, has_nearby_coins as i32);
        }
    }
}

/// Keys object holding & cloning windows (e.g. Bob-omb cloning in TTC / TTM).
#[derive(Debug, Clone, Deserialize)]
pub struct CloneHoldLens {
    #[serde(default)]
    pub level: Option<u16>,
    #[serde(default)]
    pub area: Option<u8>,
    #[serde(default)]
    pub bhv: Option<String>,
}

impl Objective for CloneHoldLens {
    fn fields(&self) -> &[&'static str] {
        &["holding", "held_action", "clone_count"]
    }

    fn needs_objects(&self) -> bool {
        true
    }

    fn eval(&self, st: &St, cx: &mut Cx) {
        if self.level.is_some_and(|l| st.level != l) || self.area.is_some_and(|a| st.area != a) {
            return;
        }
        let objs = st.objects.as_deref().map(|v| v.as_slice()).unwrap_or(&[]);
        let target_bhv = self.bhv.as_deref().and_then(obrrt_core::bhv_addr);
        let held_obj = st
            .held_slot
            .and_then(|hs| objs.iter().find(|o| o.slot == hs && target_bhv.map_or(true, |b| o.bhv == b)));
        let count_bhv = target_bhv
            .or_else(|| held_obj.map(|o| o.bhv))
            .or_else(|| obrrt_core::bhv_addr("bhvBobomb"));
        let clone_count = count_bhv
            .map(|b| objs.iter().filter(|o| o.bhv == b).count() as i32)
            .unwrap_or(0);

        if held_obj.is_some() || (target_bhv.is_some() && clone_count > 1) {
            cx.put(0, held_obj.is_some() as i32);
            cx.put(1, held_obj.map(|o| o.action.clamp(0, 7)).unwrap_or(0));
            cx.put(2, clone_count.min(8));
            cx.all_children();
        }
    }
}

/// Classifies Mario's squish state into at most 4 discrete anti-bloat bins:
/// - `0`: normal (not squished, `squish_timer == 0`, did not just exit `ACT_SQUISHED`)
/// - `1`: active squish (`action == ACT_SQUISHED`)
/// - `2`: squish-timer penalty (`squish_timer > 0 && action != ACT_SQUISHED`, e.g. 30f pancake)
/// - `3`: just squish-canceled (`action != ACT_SQUISHED && prev_action == ACT_SQUISHED && squish_timer == 0`)
pub fn squish_state_bin(st: &St) -> i32 {
    if st.action == obrrt_core::ACT_SQUISHED {
        1
    } else if st.squish_timer > 0 {
        2
    } else if st.prev_action == obrrt_core::ACT_SQUISHED {
        3
    } else {
        0
    }
}

/// Compact anti-bloat lens (`SquishState`, alias `SquishCancel`) that stays
/// completely silent on normal frames (`bin == 0`) and failed pancake-penalty
/// frames (`bin == 2`), emitting ONLY active squish (`1 = ACT_SQUISHED`) and
/// instant squish-cancel (`3 = prev_action == ACT_SQUISHED && squish_timer == 0`)
/// so it never multiplies normal course cells.
#[derive(Debug, Clone, Default, Deserialize)]
pub struct SquishState {
    #[serde(default)]
    pub level: Option<u16>,
    #[serde(default)]
    pub area: Option<u8>,
    #[serde(default)]
    pub center: Option<[f32; 3]>,
    #[serde(default)]
    pub radius: Option<f32>,
}

impl Objective for SquishState {
    fn fields(&self) -> &[&'static str] {
        &["squish"]
    }

    fn eval(&self, st: &St, cx: &mut Cx) {
        if self.level.is_some_and(|l| st.level != l) || self.area.is_some_and(|a| st.area != a) {
            return;
        }
        if let (Some(c), Some(r)) = (self.center, self.radius)
            && dist(st.pos, c) > r
        {
            return;
        }
        let bin = squish_state_bin(st);
        if bin == 0 || bin == 2 {
            return;
        }
        cx.put(0, bin);
        cx.all_children();
    }
}

#[cfg(test)]
mod squish_state_tests {
    use super::*;
    use crate::objective::Tree;
    use crate::testutil::st;
    use obrrt_core::ACT_SQUISHED;
    use obrrt_core::layout::ACT_IDLE;

    #[test]
    fn squish_state_buckets_all_four_bins_and_alias_parses() {
        for kind in ["SquishState", "SquishCancel"] {
            let json = format!(
                r#"{{"kind":"Root","params":{{"grid_log2":10}},"children":[
                    {{"kind":"{kind}","name":"Squish","params":{{"level":14,"area":1}}}}
                ]}}"#
            );
            let tree = Tree::load(&json).unwrap();
            assert!(!tree.objects, "{kind} must not require objects");

            let bin_of = |s: &St| tree.key(s).iter().find(|e| e.0 == 1 && e.1 == 0).map(|e| e.2);

            // 0 = normal: silent (anti-bloat: never emits on non-squish frames!)
            let normal = st([0.0; 3], 0.0, 14, 1, 0);
            assert_eq!(squish_state_bin(&normal), 0);
            assert_eq!(bin_of(&normal), None);

            // 1 = active_squish (ACT_SQUISHED)
            let mut active = normal.clone();
            active.action = ACT_SQUISHED;
            active.squish_timer = 0xFF;
            assert_eq!(squish_state_bin(&active), 1);
            assert_eq!(bin_of(&active), Some(1));

            // 2 = squish_timer_penalty (squish_timer > 0 && !ACT_SQUISHED):
            // squish_state_bin still classifies it as 2 (never 3!), while SquishState stays
            // silent so failed pancake rollouts never duplicate normal spatial cells.
            let mut penalty = normal.clone();
            penalty.action = ACT_IDLE;
            penalty.prev_action = ACT_SQUISHED;
            penalty.squish_timer = 30;
            assert_eq!(squish_state_bin(&penalty), 2);
            assert_eq!(bin_of(&penalty), None);

            // 3 = just_squish_canceled (ACT_SQUISHED -> IDLE with squish_timer == 0)
            let mut canceled = normal.clone();
            canceled.action = ACT_IDLE;
            canceled.prev_action = ACT_SQUISHED;
            canceled.squish_timer = 0;
            assert_eq!(squish_state_bin(&canceled), 3);
            assert_eq!(bin_of(&canceled), Some(3));

            // Wrong level: scoped out (emits nothing for anti-bloat).
            let mut other = active.clone();
            other.level = 9;
            assert_eq!(bin_of(&other), None);
        }
    }

    #[test]
    fn squish_state_spatial_scope_guards_bloat() {
        let json = r#"{
            "kind": "Root",
            "params": { "grid_log2": 10 },
            "children": [
                { "kind": "SquishState", "params": { "center": [760.0, -4500.0, -860.0], "radius": 300.0 } }
            ]
        }"#;
        let tree = Tree::load(json).unwrap();
        let bin_of = |s: &St| tree.key(s).iter().find(|e| e.0 == 1 && e.1 == 0).map(|e| e.2);

        let inside_normal = st([761.0, -4496.0, -856.0], 0.0, 14, 1, 0);
        assert_eq!(bin_of(&inside_normal), None);
        let mut inside_squished = inside_normal.clone();
        inside_squished.action = ACT_SQUISHED;
        inside_squished.squish_timer = 0xFF;
        assert_eq!(bin_of(&inside_squished), Some(1));
        let mut outside = inside_squished.clone();
        outside.pos = [2000.0, -4496.0, -856.0];
        assert_eq!(bin_of(&outside), None);
    }
}

#[cfg(test)]
mod loose_coin_tests {
    use super::*;
    use crate::objective::Tree;
    use crate::testutil::{obj, st, with_objects};

    #[test]
    fn loose_coin_tracks_five_value_coin_against_point() {
        let json = r#"{
            "kind": "Root",
            "params": { "grid_log2": 10 },
            "children": [
                { "kind": "LooseCoin", "name": "KoopaCoin",
                  "params": { "point": [7292.0, -1535.0, -6530.0], "level": 13, "area": 1,
                              "min_coins": 85, "max_coins": 99 } }
            ]
        }"#;
        let tree = Tree::load(json).unwrap();
        assert!(tree.objects);
        let mk = |mario: [f32; 3], coins: i16, level: u16| {
            let mut blue = obj("bhvYellowCoin", 125, [7300.0, -1535.0, -6100.0]); // 430 from point
            blue.value = 5;
            let mut yellow = obj("bhvYellowCoin", 7, [7292.0, -1535.0, -6500.0]); // value 1: ignored
            yellow.value = 1;
            let mut s = with_objects(st(mario, 0.0, level, 1, 0), vec![yellow, blue]);
            s.coins = coins;
            s
        };
        let fields = |s: &St| {
            let k = tree.key(s);
            (
                k.iter().find(|e| e.0 == 1 && e.1 == 0).map(|e| e.2),
                k.iter().find(|e| e.0 == 1 && e.1 == 1).map(|e| e.2),
            )
        };
        // Within max_dist (2000u) but outside near_gate (700u): coin distance only (430 / 300 = 1).
        assert_eq!(fields(&mk([6300.0, -1535.0, -5600.0], 95, 13)), (Some(1), None));
        // Far outside max_dist (> 2000u from point and coin): silent!
        assert_eq!(fields(&mk([2000.0, -1535.0, -1000.0], 95, 13)), (None, None));
        // Near the point: Mario -> coin 100 units -> bucket 0 of 150; 200 units -> bucket 1.
        assert_eq!(fields(&mk([7300.0, -1535.0, -6200.0], 95, 13)), (Some(1), Some(0)));
        assert_eq!(fields(&mk([7300.0, -1535.0, -6300.0], 95, 13)), (Some(1), Some(1)));
        // Outside the coin window, after 100c star collected, or wrong level: nothing.
        assert_eq!(fields(&mk([7300.0, -1535.0, -6200.0], 100, 13)), (None, None));
        assert_eq!(fields(&mk([7300.0, -1535.0, -6200.0], 95, 12)), (None, None));
        let mut got_100c = mk([7300.0, -1535.0, -6200.0], 95, 13);
        got_100c.course = 13;
        got_100c.course_stars[12] |= 1 << 6;
        assert_eq!(fields(&got_100c), (None, None));

        // Exhaustive sweep across coin & Mario positions: strictly <= 12 distinct values!
        let mut seen = std::collections::BTreeSet::new();
        for cd in (0..=2400).step_by(120) {
            for md in (0..=2400).step_by(120) {
                let mut blue = obj("bhvYellowCoin", 125, [7292.0, -1535.0, -6530.0 + cd as f32]);
                blue.value = 5;
                let mut s = with_objects(
                    st([7292.0 + md as f32, -1535.0, -6530.0], 0.0, 13, 1, 0),
                    vec![blue],
                );
                s.coins = 95;
                let k = fields(&s);
                if k != (None, None) {
                    seen.insert(k);
                }
            }
        }
        assert!(seen.len() <= 12, "LooseCoin must emit <= 12 distinct values, got {}", seen.len());
    }
}

/// Default behaviours tracked by [`BooDialogMerge`].
fn default_boo_merge_bhvs() -> Vec<String> {
    vec!["bhvGhostHuntBoo".into(), "bhvMerryGoRoundBoo".into()]
}

/// Buckets the dying-to-dialog timer gap between two Boos (`oAction == 3` / `4`).
/// `gap <= 1` shares bucket `0` because `OBJ_MOVE_HIT_WALL` can end one Boo's
/// `boo_update_during_death` flight 1 frame early (`boo.inc.c:276`), so both
/// `gap == 0` and `gap == 1` merge `DIALOG_107` into a single cutscene.
#[inline]
pub fn boo_dying_gap_bin(gap: i32) -> i32 {
    match gap.abs() {
        0..=1 => 0,
        2 => 1,
        3..=5 => 2,
        6..=10 => 3,
        11..=16 => 4,
        _ => 5,
    }
}

/// Buckets Mario's height / airborne status when a Boo death dialog opens
/// (`!BUGFIX_DIALOG_TIME_STOP` ledge-preservation dimension):
/// - `0`: grounded (`!ACT_FLAG_AIR` and `rel_y < 60`)
/// - `1`: low airborne / mid-jump (`60 <= rel_y <= 250` or airborne with `rel_y < 250`)
/// - `2`: high airborne / upper ledge (`rel_y > 250`)
#[inline]
pub fn boo_dialog_air_bin(st: &St, floor_y_ref: Option<f32>) -> i32 {
    let base_y = floor_y_ref.unwrap_or(st.floor_y);
    let rel_y = st.pos[1] - base_y;
    let airborne = (st.action & obrrt_core::layout::ACT_FLAG_AIR) != 0;
    if rel_y > 250.0 {
        2
    } else if airborne || rel_y >= 60.0 {
        1
    } else {
        0
    }
}

/// Lens tracking Boo dialog merges (`!BUGFIX_DIALOG_TIME_STOP`: two Boos
/// reaching `oAction == 4` simultaneously so their `DIALOG_107`s merge, cutting
/// `-51f` to `-100f+`) while separating Mario's airborne/ledge height so a
/// grounded merge cannot evict an airborne/ledge merge.
///
/// Anti-bloat guardrail: emits **zero** keys unless at least one tracked Boo
/// is currently dying (`oAction == 3`) or in its death dialog (`oAction == 4`).
#[derive(Debug, Clone, Deserialize)]
pub struct BooDialogMerge {
    #[serde(default)]
    pub level: Option<u16>,
    #[serde(default)]
    pub area: Option<u8>,
    #[serde(default = "default_boo_merge_bhvs")]
    pub bhv: Vec<String>,
    /// Optional reference floor height (e.g. BBH lobby floor `0.0`); defaults to `st.floor_y`.
    #[serde(default)]
    pub floor_y_ref: Option<f32>,
    /// Optional coarse X-position bucket step (e.g. `50.0` for slope run-off recovery)
    /// emitted ONLY while `>= 2` Boos are dying/in-dialog. `None` / `<= 0.0` disables it.
    #[serde(default)]
    pub x_step: Option<f32>,
    /// Optional (course, bit) star filter; silent once collected.
    #[serde(default)]
    pub star: Option<[i32; 2]>,
}

impl Default for BooDialogMerge {
    fn default() -> Self {
        Self {
            level: None,
            area: None,
            bhv: default_boo_merge_bhvs(),
            floor_y_ref: None,
            x_step: None,
            star: None,
        }
    }
}

impl Objective for BooDialogMerge {
    fn fields(&self) -> &[&'static str] {
        &["act4_pair", "dying_gap", "air_height", "x_bin"]
    }

    fn needs_objects(&self) -> bool {
        true
    }

    fn eval(&self, st: &St, cx: &mut Cx) {
        if self.level.is_some_and(|l| st.level != l) || self.area.is_some_and(|a| st.area != a) {
            return;
        }
        if let Some([course, bit]) = self.star {
            let c = course as usize;
            let b = bit as u8;
            if c < st.course_stars.len() && (st.course_stars[c] & (1u8 << b)) != 0 {
                return;
            }
        }
        let objs = st.objects.as_deref().map(|v| v.as_slice()).unwrap_or(&[]);
        if objs.is_empty() {
            return;
        }
        let bhv_addrs: Vec<u32> = self
            .bhv
            .iter()
            .filter_map(|name| obrrt_core::bhv_addr(name))
            .collect();
        if bhv_addrs.is_empty() {
            return;
        }

        let mut act4_count = 0i32;
        // `oTimer` of each `act == 4` Boo. JP `!BUGFIX_DIALOG_TIME_STOP`: only Boos that run
        // `boo_act_4` on the SAME frame get `ACTIVE_FLAG_INITIATED_TIME_STOP`; a Boo entering
        // act 4 one frame later is frozen with `oTimer == 0` while the first keeps counting,
        // and fires a 2nd DIALOG_107. So "2 Boos in act 4" is NOT a merge; equal timers is.
        let mut act4_timers: Vec<i32> = Vec::with_capacity(4);
        // Remaining frames until `oAction == 4` for dying (`act == 3`) and `act == 4` Boos.
        // Full flight finishes when `oTimer > 30` (31f); `oAction == 4` has `0` remaining.
        let mut rems: Vec<i32> = Vec::with_capacity(6);
        for o in objs {
            if !bhv_addrs.contains(&o.bhv) {
                continue;
            }
            if o.action != 3 && o.action != 4 {
                continue;
            }
            if o.action == 4 {
                act4_count += 1;
                act4_timers.push(o.value);
                rems.push(0);
            } else if o.action == 3 {
                let rem = (31 - o.value.clamp(0, 31)).max(0);
                rems.push(rem);
            }
        }
        // Zero-bloat gate: outside any Boo death window, emit nothing!
        if rems.is_empty() {
            return;
        }

        let gap_bin = if act4_count >= 2 {
            act4_timers.sort_unstable();
            let min_gap = act4_timers
                .windows(2)
                .map(|w| (w[1] - w[0]).abs())
                .min()
                .unwrap_or(31);
            // Equal act-4 timers => true same-frame merge (0); desynced (frozen) => real gap bin.
            if min_gap == 0 { 0 } else { boo_dying_gap_bin(min_gap).max(1) }
        } else if rems.len() >= 2 {
            rems.sort_unstable();
            let min_gap = rems.windows(2).map(|w| (w[1] - w[0]).abs()).min().unwrap_or(31);
            boo_dying_gap_bin(min_gap)
        } else {
            // Single Boo dying/in-dialog: encourages hitting a second Boo during the window.
            6
        };

        let air_bin = if act4_count > 0 || st.dialog >= 0 || rems.len() >= 2 {
            boo_dialog_air_bin(st, self.floor_y_ref)
        } else {
            0
        };

        cx.put(0, act4_count.min(3));
        cx.put(1, gap_bin);
        cx.put(2, air_bin);
        if let Some(step) = self.x_step
            && step > 0.0
            && rems.len() >= 2
        {
            cx.put(3, (st.pos[0] / step).floor() as i32);
        }
        cx.all_children();
    }
}

#[cfg(test)]
mod boo_dialog_merge_tests {
    use super::*;
    use crate::objective::Tree;
    use crate::testutil::{obj, st, with_objects};
    use obrrt_core::layout::{ACT_FLAG_AIR, ACT_IDLE};

    #[test]
    fn boo_dialog_merge_zero_bloat_and_separates_merge_gap_and_airborne() {
        let json = r#"{
            "kind": "Root",
            "params": { "grid_log2": 10 },
            "children": [
                {
                    "kind": "BooDialogMerge",
                    "name": "BBHMerge",
                    "params": { "level": 4, "area": 1, "floor_y_ref": 0.0, "x_step": 50.0 }
                }
            ]
        }"#;
        let tree = Tree::load(json).unwrap();
        assert!(tree.objects, "BooDialogMerge must require objects");

        let read = |s: &St| {
            let k = tree.key(s);
            (
                k.iter().find(|e| e.0 == 1 && e.1 == 0).map(|e| e.2),
                k.iter().find(|e| e.0 == 1 && e.1 == 1).map(|e| e.2),
                k.iter().find(|e| e.0 == 1 && e.1 == 2).map(|e| e.2),
                k.iter().find(|e| e.0 == 1 && e.1 == 3).map(|e| e.2),
            )
        };

        // 1. No dying Boos -> zero keys emitted (anti-bloat).
        let mut b1 = obj("bhvGhostHuntBoo", 10, [-1400.0, 100.0, 200.0]);
        let mut b2 = obj("bhvGhostHuntBoo", 11, [-1500.0, 100.0, 250.0]);
        b1.action = 1;
        b2.action = 1;
        let s_idle = with_objects(st([-1480.0, 0.0, 200.0], 0.0, 4, 1, 0), vec![b1.clone(), b2.clone()]);
        assert_eq!(read(&s_idle), (None, None, None, None));

        // 2. Two Boos dying with gap=1 (e.g. wall-hit / near-same-frame merge) -> gap_bin == 0!
        let mut d1 = b1.clone();
        let mut d2 = b2.clone();
        d1.action = 3;
        d1.value = 16;
        d2.action = 3;
        d2.value = 17;
        let mut s_gap1 = with_objects(st([-1480.0, 120.0, 200.0], 0.0, 4, 1, 0), vec![d1, d2]);
        s_gap1.action = ACT_FLAG_AIR;
        assert_eq!(read(&s_gap1), (Some(0), Some(0), Some(1), Some(-30)));

        // 3. Incumbent gap=2 -> gap_bin == 1 (distinct from gap_bin == 0!).
        let mut i1 = b1.clone();
        let mut i2 = b2.clone();
        i1.action = 3;
        i1.value = 15;
        i2.action = 3;
        i2.value = 17;
        let s_gap2 = with_objects(st([-1480.0, 0.0, 200.0], 0.0, 4, 1, 0), vec![i1, i2]);
        assert_eq!(read(&s_gap2), (Some(0), Some(1), Some(0), Some(-30)));

        // 4. Merged on ground vs merged high on ledge (y=480) MUST get distinct keys!
        let mut m1 = b1.clone();
        let mut m2 = b2.clone();
        m1.action = 4;
        m2.action = 4;
        let mut s_ground = with_objects(st([-1480.0, 10.0, 200.0], 0.0, 4, 1, 0), vec![m1.clone(), m2.clone()]);
        s_ground.action = ACT_IDLE;
        s_ground.dialog = 107;
        let mut s_ledge = with_objects(st([-1480.0, 480.0, 200.0], 0.0, 4, 1, 0), vec![m1, m2]);
        s_ledge.action = ACT_FLAG_AIR;
        s_ledge.dialog = 107;
        assert_eq!(read(&s_ground), (Some(2), Some(0), Some(0), Some(-30)));
        assert_eq!(read(&s_ledge), (Some(2), Some(0), Some(2), Some(-30)));
        assert_ne!(tree.key(&s_ground), tree.key(&s_ledge));

        // 5. Generalizes to bhvMerryGoRoundBoo too!
        let mut mgr1 = obj("bhvMerryGoRoundBoo", 20, [-1100.0, -2372.0, 1100.0]);
        let mut mgr2 = obj("bhvMerryGoRoundBoo", 21, [-1000.0, -2372.0, 1100.0]);
        mgr1.action = 4;
        mgr2.action = 4;
        let s_mgr = with_objects(st([-1050.0, 0.0, 1100.0], 0.0, 4, 1, 0), vec![mgr1, mgr2]);
        assert_eq!(read(&s_mgr).0, Some(2));

        // 6. Wrong level emits nothing.
        let s_wrong = with_objects(st([0.0; 3], 0.0, 9, 1, 0), vec![obj("bhvGhostHuntBoo", 1, [0.0; 3])]);
        assert_eq!(read(&s_wrong), (None, None, None, None));

        // 7. Wide-separation BBH pairs: Pair B (1,914u) and cross-mansion #76+#79 (4,268u) both bucket cleanly.
        let mut b78 = obj("bhvGhostHuntBoo", 78, [3150.0, 100.0, 398.0]);
        let mut b76 = obj("bhvGhostHuntBoo", 76, [2851.0, 100.0, 2289.0]);
        b78.action = 4;
        b76.action = 4;
        let s_pair_b = with_objects(st([3000.0, 120.0, 1200.0], 0.0, 4, 1, 0), vec![b78, b76.clone()]);
        assert_eq!(read(&s_pair_b).0, Some(2));
        assert_eq!(read(&s_pair_b).1, Some(0));

        let mut b79 = obj("bhvGhostHuntBoo", 79, [20.0, 100.0, -908.0]);
        b79.action = 3;
        b79.value = 19; // rem=12 vs #76 rem=0 -> gap=12 -> gap_bin=4
        let s_76_79 = with_objects(st([20.0, 0.0, -908.0], 0.0, 4, 1, 0), vec![b76.clone(), b79.clone()]);
        assert_eq!(read(&s_76_79).0, Some(1));
        assert_eq!(read(&s_76_79).1, Some(4));
        b79.action = 4; // wall-hit merge at 4,268u separation -> act4_pair=2, gap_bin=0!
        b79.value = 0; // oTimer resets on action change; same-frame act 4 => equal timers
        let s_76_79_merged = with_objects(st([20.0, 120.0, -908.0], 0.0, 4, 1, 0), vec![b76, b79]);
        assert_eq!(read(&s_76_79_merged).0, Some(2));
        assert_eq!(read(&s_76_79_merged).1, Some(0));

        // 8. JP master f30392 near-miss: #77 entered act 4 at 30391 (oTimer=1), #75 at 30392 and is
        //    FROZEN by time stop (oTimer stuck at 0) -> 2nd DIALOG_107. Must NOT read as merged.
        let mut n77 = obj("bhvGhostHuntBoo", 77, [-1224.5, 246.9, -228.9]);
        let mut n75 = obj("bhvGhostHuntBoo", 75, [-1253.5, 179.3, -229.1]);
        n77.action = 4;
        n77.value = 1;
        n75.action = 4;
        n75.value = 0;
        let s_near = with_objects(st([-921.0, 173.5, -12.6], 0.0, 4, 1, 0), vec![n77.clone(), n75.clone()]);
        assert_eq!(read(&s_near).0, Some(2));
        assert_eq!(read(&s_near).1, Some(1), "desynced act-4 timers are a 2-dialog near-miss, not a merge");
        n77.value = 0; // same-frame boo_act_4 -> both INITIATED_TIME_STOP -> single dialog
        let s_true = with_objects(st([-921.0, 173.5, -12.6], 0.0, 4, 1, 0), vec![n77, n75]);
        assert_eq!(read(&s_true).1, Some(0));
        assert_ne!(tree.key(&s_near), tree.key(&s_true));
    }
}

fn default_koopa_fast_yaw_max() -> i32 {
    59_750
}

fn default_koopa_yaw_step() -> i32 {
    2048
}

/// Zero-bloat opt-in lens for Koopa the Quick (BoB `level=9` by default, or
/// THI `level=13`): keys `(koopa_yaw_bucket, wp_flags)` while `bhvKoopa` is
/// active before/during the race (`action != 6`), separating fast-Koopa yaw
/// (`<= 59,750`, `-49f`!) from slower yaw so fast-Koopa cells survive `DIALOG_005`.
#[derive(Debug, Clone, Deserialize)]
pub struct KoopaRace {
    #[serde(default)]
    pub level: Option<u16>,
    #[serde(default)]
    pub area: Option<u8>,
    /// Unsigned 16-bit yaw threshold separating fast-Koopa cells (`bucket 0`)
    /// from slower turns (default `59_750`).
    #[serde(default = "default_koopa_fast_yaw_max")]
    pub fast_yaw_max: i32,
    /// Step size for slower yaw bins above `fast_yaw_max` (default `2048`).
    #[serde(default = "default_koopa_yaw_step")]
    pub yaw_step: i32,
}

impl Default for KoopaRace {
    fn default() -> Self {
        Self {
            level: None,
            area: None,
            fast_yaw_max: default_koopa_fast_yaw_max(),
            yaw_step: default_koopa_yaw_step(),
        }
    }
}

impl Objective for KoopaRace {
    fn fields(&self) -> &[&'static str] {
        &["koopa_yaw_bucket", "wp_flags"]
    }

    fn needs_objects(&self) -> bool {
        true
    }

    fn eval(&self, st: &St, cx: &mut Cx) {
        let want_level = self.level.unwrap_or(9); // BoB by default
        if st.level != want_level || self.area.is_some_and(|a| st.area != a) {
            return;
        }
        let objs = st.objects.as_deref().map(|v| v.as_slice()).unwrap_or(&[]);
        let Some(koopa_bhv) = obrrt_core::bhv_addr("bhvKoopa") else {
            return;
        };
        // Find active Koopa the Quick (`beh_params` byte 1 is 2 in BoB / 3 in THI;
        // also accept `beh_params == 0` in synthetic unit tests), excluding post-race `action == 6`.
        let Some(koopa) = objs.iter().find(|o| {
            o.bhv == koopa_bhv
                && o.action != 6
                && (matches!((o.beh_params >> 16) & 0xFF, 2 | 3) || o.beh_params == 0)
        }) else {
            return;
        };
        let u16_yaw = (koopa.yaw as u16) as i32;
        let yaw_bucket = if u16_yaw <= self.fast_yaw_max {
            0
        } else {
            let step = self.yaw_step.max(1);
            1 + ((u16_yaw - self.fast_yaw_max - 1) / step).min(4)
        };
        let wp_flags = if koopa.value < 0 { -1 } else { koopa.value & 0xFFFF };
        cx.put(0, yaw_bucket);
        cx.put(1, wp_flags);
        cx.all_children();
    }
}

fn default_big_boo_bhvs() -> Vec<String> {
    vec!["bhvBalconyBigBoo".into(), "bhvGhostHuntBigBoo".into()]
}

fn default_big_boo_z_split() -> f32 {
    1300.0
}

fn default_big_boo_hp_min() -> i32 { 1 }
fn default_big_boo_hp_max() -> i32 { 1 }

/// Zero-bloat Big Boo position/HP lens.
///
/// Default mode (backward compat): 2-bin (`Z < z_split` vs `>=`) active ONLY when
/// Big Boo has `hit_count == 2` (`oHealth == 1`, `oAction != 4`).
///
/// Extended mode (`hp_min`/`hp_max`, optional `z_split_hi`): emits `(hp, zone)` while
/// `hp_min <= oHealth <= hp_max` and alive (`action != 4`). `z_split_hi` gives a 3rd
/// zone (`< z_split` = 0, `< z_split_hi` = 1, else 2) for kill-zone shaping (e.g.
/// south/open-air, center, north-wall-bad). Optional `star` makes it silent after the
/// star is collected.
#[derive(Debug, Clone, Deserialize)]
pub struct BigBooHitPos {
    #[serde(default)]
    pub level: Option<u16>,
    #[serde(default)]
    pub area: Option<u8>,
    #[serde(default = "default_big_boo_bhvs")]
    pub bhv: Vec<String>,
    #[serde(default = "default_big_boo_z_split")]
    pub z_split: f32,
    /// Optional upper Z split; when set, zone has 3 bins instead of 2.
    #[serde(default)]
    pub z_split_hi: Option<f32>,
    /// Minimum active Big Boo health (inclusive). Default 1.
    #[serde(default = "default_big_boo_hp_min")]
    pub hp_min: i32,
    /// Maximum active Big Boo health (inclusive). Default 1.
    #[serde(default = "default_big_boo_hp_max")]
    pub hp_max: i32,
    /// Optional (course, bit) star filter; silent once collected.
    #[serde(default)]
    pub star: Option<[i32; 2]>,
}

impl Default for BigBooHitPos {
    fn default() -> Self {
        Self {
            level: None,
            area: None,
            bhv: default_big_boo_bhvs(),
            z_split: default_big_boo_z_split(),
            z_split_hi: None,
            hp_min: default_big_boo_hp_min(),
            hp_max: default_big_boo_hp_max(),
            star: None,
        }
    }
}

impl Objective for BigBooHitPos {
    fn fields(&self) -> &[&'static str] {
        if self.hp_min == 1 && self.hp_max == 1 && self.z_split_hi.is_none() && self.star.is_none() {
            &["big_boo_z_bin"]
        } else {
            &["big_boo_hp", "big_boo_z_bin"]
        }
    }

    fn needs_objects(&self) -> bool {
        true
    }

    fn eval(&self, st: &St, cx: &mut Cx) {
        if self.level.is_some_and(|l| st.level != l) || self.area.is_some_and(|a| st.area != a) {
            return;
        }
        if let Some([course, bit]) = self.star {
            let c = course as usize;
            let b = bit as u8;
            if c < st.course_stars.len() && (st.course_stars[c] & (1u8 << b)) != 0 {
                return;
            }
        }
        let objs = st.objects.as_deref().map(|v| v.as_slice()).unwrap_or(&[]);
        if objs.is_empty() {
            return;
        }
        let addrs: Vec<u32> = self.bhv.iter().filter_map(|n| obrrt_core::bhv_addr(n)).collect();
        if addrs.is_empty() {
            return;
        }
        let hp_min = self.hp_min.min(self.hp_max);
        let hp_max = self.hp_min.max(self.hp_max);
        // Big Boo spawns at oHealth = 3; active fight means alive (action != 0 and != 4) and in requested HP range.
        let Some(boo) = objs
            .iter()
            .find(|o| addrs.contains(&o.bhv) && o.action != 0 && o.action != 4 && o.health >= hp_min && o.health <= hp_max)
        else {
            return;
        };
        let z_bin = if boo.pos[2] < self.z_split {
            0
        } else if self.z_split_hi.is_some_and(|hi| boo.pos[2] < hi) {
            1
        } else if self.z_split_hi.is_some() {
            2
        } else {
            1
        };
        let extended = !(self.hp_min == 1 && self.hp_max == 1 && self.z_split_hi.is_none() && self.star.is_none());
        if extended {
            cx.put(0, boo.health);
            cx.put(1, z_bin);
        } else {
            // Backward-compat: single-field z_bin (active only at hp==1 per default hp_min/max).
            cx.put(0, z_bin);
        }
        cx.all_children();
    }
}

fn default_ttm_red_pos() -> [f32; 3] {
    [-1600.0, -1650.0, -2500.0]
}
fn default_ttm_red_radius() -> f32 {
    350.0
}
fn default_ttm_loot_radius() -> f32 {
    450.0
}
fn default_ttm_min_coins() -> i16 {
    95
}

/// `TTMCoinOrder`: tiny 3-value lens separating whether TTM's red coin near
/// `red_pos` (default `(-1600, -1650, -2500)`) was collected before the
/// Bob-omb loot coin near Mario, while TTM 100c (`TTM:7`) and the red-coin
/// star (`TTM:3`) are BOTH uncollected and `coins >= 95`. Keeps the grounded
/// red-before-loot cutscene-overlap basin alive.
///
/// Values (v97, stateless): `0 = neither/approaching` (both coins present, both
/// gone, or red present with no loot coin yet and `coins <= min_coins + 2`:
/// before the Bob-omb explodes Mario holds `97`),
/// `1 = red_collected_first` (red coin gone, loot coin still there: `99c`),
/// `2 = loot_collected_first` (red coin still there, no loot coin, and
/// `coins >= min_coins + 3`: the `98`th coin can only be the loot coin).
///
/// The loot coin is `bhvMovingYellowCoin` (US `0x7fa2f0`; the Bob-omb's
/// dropped coin on the master line), with `bhvYellowCoin` /
/// `bhvSingleCoinGetsSpawned` as fallbacks. (v96 only checked the fallbacks,
/// so `1` never fired live: `TTMRedVsLootCoinOrder:12430c/2v`.)
///
/// ```json
/// {"kind": "TTMCoinOrder", "params": {"min_coins": 95}}
/// ```
#[derive(Debug, Clone, Deserialize)]
pub struct TTMCoinOrder {
    #[serde(default = "default_ttm_level")]
    pub level: u16,
    #[serde(default = "default_ttm_area")]
    pub area: u8,
    #[serde(default = "default_ttm_min_coins")]
    pub min_coins: i16,
    /// `(course, bit)` of the 100-coin star; silent once collected.
    #[serde(default = "default_ttm_100c_star")]
    pub star_100c: [i16; 2],
    /// `(course, bit)` of the red-coin star; silent once collected.
    #[serde(default = "default_ttm_red_star")]
    pub star_red: [i16; 2],
    #[serde(default = "default_ttm_red_pos")]
    pub red_pos: [f32; 3],
    #[serde(default = "default_ttm_red_radius")]
    pub red_radius: f32,
    #[serde(default = "default_ttm_loot_radius")]
    pub loot_radius: f32,
}

/// TTM Bob-omb loot coin behaviours (`bhvMovingYellowCoin` first: the real drop).
const TTM_LOOT_COIN_BHVS: [&str; 3] = ["bhvMovingYellowCoin", "bhvYellowCoin", "bhvSingleCoinGetsSpawned"];

fn default_ttm_level() -> u16 {
    36
}
fn default_ttm_area() -> u8 {
    1
}
fn default_ttm_100c_star() -> [i16; 2] {
    [12, 6]
}
fn default_ttm_red_star() -> [i16; 2] {
    [12, 3]
}

impl Objective for TTMCoinOrder {
    fn fields(&self) -> &[&'static str] {
        &["ttm_coin_order"]
    }

    fn needs_objects(&self) -> bool {
        true
    }

    fn eval(&self, st: &St, cx: &mut Cx) {
        if st.level != self.level || st.area != self.area || st.coins < self.min_coins {
            return;
        }
        if st.has_star(self.star_100c[0], self.star_100c[1] as u8)
            || st.has_star(self.star_red[0], self.star_red[1] as u8)
        {
            return;
        }
        let objs = st.objects();
        let red_present = bhv_addr("bhvRedCoin").is_some_and(|a| {
            objs.iter().any(|o| o.bhv == a && dist(o.pos, self.red_pos) <= self.red_radius)
        });
        let loot_present = TTM_LOOT_COIN_BHVS.iter().filter_map(|n| bhv_addr(n)).any(|a| {
            objs.iter().any(|o| o.bhv == a && dist(o.pos, st.pos) <= self.loot_radius)
        });
        // 0 = neither/approaching (incl. pre-explosion), 1 = red collected first,
        // 2 = loot collected first (red still there and the extra coin counted).
        let loot_counted = st.coins >= self.min_coins.saturating_add(3);
        cx.put(
            0,
            match (red_present, loot_present) {
                (false, true) => 1,
                (true, false) if loot_counted => 2,
                _ => 0,
            },
        );
        cx.all_children();
    }
}

fn default_sl_level() -> u16 {
    10
}
fn default_one_u8() -> u8 {
    1
}
fn default_sl_100c_star() -> [i16; 2] {
    [10, 6]
}
fn default_meadow_min() -> [f32; 2] {
    [-3800.0, -5400.0]
}
fn default_meadow_max() -> [f32; 2] {
    [-800.0, -2400.0]
}
fn default_meadow_reach() -> f32 {
    3000.0
}

/// `SLMeadowHarvest` (v96): route-independent loaded-object outcome lens for
/// SL:100c's Moneybag-dupe meadow harvest. `<= 12v`, ZERO spatial grid, no
/// seeds / `gt` phases, so it works for any entry RNG and while optimising the
/// pre-cloning approach.
///
/// Value `= harvest_tier * 3 + coin_tier`:
/// - `harvest_tier`: `0` pre-dupe (`< 10` copies), `1` duping (`10..24`),
///   `2` active harvest (`>= 25` copies or `>= 15` live meadow coins),
///   `3` post-harvest (`>= 85` coins, or `>= 70` coins and east of the meadow).
///   Copies = live Moneybags + live loose yellow coins in the meadow box.
/// - `coin_tier`: `0 < 35c`, `1 35..69c`, `2 70..99c`.
///
/// 100% silent outside `level/area` (L10A1), once SL:7 (`star_100c`, 0-based
/// bit 6) is collected or `coins >= 100`, and unless Mario is in the meadow
/// box (xz) or (`>= 2` Moneybags / `>= 8` live meadow coins exist and Mario is
/// within `reach` of the meadow centre).
///
/// v99 debloat (v98 live: 69% of cells unguided / 53% guided): also silent while
/// fewer than [`SL_MEADOW_MIN_MOVING_COINS`] live `bhvMovingYellowCoin` (the
/// Moneybag-dupe loot cloud) exist, and the coin tier is 2-way (`< 60c` /
/// `>= 60c`): value `= harvest_tier * 2 + coin_tier`, at most 8v (7 reachable:
/// harvest tier 3 implies `>= 70c`).
///
/// `potential_tiers` (community SL 100c meadow brute-forcer,
/// `sm64_us_gfxtest_260125`): `coins_potential = banked + active
/// bhvMovingYellowCoin` in the meadow box, bucketed `<60` / `60..139` /
/// `>=140`. Value `= harvest_tier * 3 + potential_tier` (`<= 12v`).
/// Retains early intangible-window states (10..29 coins) by potential alone.
///
/// ```json
/// {"kind": "SLMeadowHarvest", "params": {}}
/// ```
#[derive(Debug, Clone, Deserialize)]
pub struct SLMeadowHarvest {
    #[serde(default = "default_sl_level")]
    pub level: u16,
    #[serde(default = "default_one_u8")]
    pub area: u8,
    #[serde(default = "default_sl_100c_star")]
    pub star_100c: [i16; 2],
    /// Meadow xz box `[x, z]` min / max.
    #[serde(default = "default_meadow_min")]
    pub min_xz: [f32; 2],
    #[serde(default = "default_meadow_max")]
    pub max_xz: [f32; 2],
    /// Max xz distance from the meadow centre while object-gated (outside the box).
    #[serde(default = "default_meadow_reach")]
    pub reach: f32,
    /// v107: `false` drops the `<60c / >=60c` split (value = `harvest_tier`, `<= 4v`).
    /// `Course_SL` already keys coins (`key_coins`, `coin_step: 10`, Pareto), so the
    /// split only doubled meadow cells (`lens_bloat SLMeadowHarvest 43-60%`).
    #[serde(default = "default_true_meadow")]
    pub coin_tier: bool,
    /// v108: silent below this many coins (the harvest cannot have started).
    /// `Course_SL`'s S2/S4/S6 visits spend their early frames at a few coins
    /// and were bucketed as "harvest" anyway.
    #[serde(default = "default_meadow_min_coins")]
    pub min_coins: i16,
    /// Require a shell ride when the lens is used for the shell sweep.
    #[serde(default)]
    pub shell_only: bool,
    /// v127: `true` keys loose meadow coin supply (`<20 / 20..54 / 55..84 / >=85`
    /// or `coins >= 75`, strictly `<= 4v`), so fast 1-bag drive-bys never overwrite
    /// 15-bag cluster pops across `c=10..84`.
    #[serde(default)]
    pub pop_tiers: bool,
    /// Replace the coin-count split with three moving-coin spread tiers (4 x 3).
    #[serde(default)]
    pub cloud_tightness: bool,
    /// Community SL 100c meadow brute-forcer (`sm64_us_gfxtest_260125`)
    /// `coins_potential = banked_coins + active bhvMovingYellowCoin` in the
    /// meadow box, bucketed as `<60` / `60..139` / `>=140` (3 tiers).
    /// Combined with `harvest_tier`: `harvest * 3 + potential_tier` (`<= 12v`).
    /// Lowers activation to `min_coins: 10` so early intangible-window states
    /// are retained by potential alone.
    #[serde(default)]
    pub potential_tiers: bool,
    /// Compact 4-value `coins_potential` mode (`<60` / `60..109` / `110..139` / `>=140`)
    /// without multiplying by `harvest_tier` (`<= 4v` max, prevents `4*3=12v` bloat).
    #[serde(default)]
    pub compact_potential: bool,
    /// Replace supply tiers after 69c with a west-side alignment bit.
    #[serde(default)]
    pub west_return: bool,
}

fn default_true_meadow() -> bool {
    true
}

fn default_meadow_min_coins() -> i16 {
    0
}

impl SLMeadowHarvest {
    fn in_meadow(&self, p: [f32; 3]) -> bool {
        p[0] >= self.min_xz[0] && p[0] <= self.max_xz[0] && p[2] >= self.min_xz[1] && p[2] <= self.max_xz[1]
    }

    /// v99: `(harvest_tier * 2 + coin_tier)`, or `None` when silent.
    pub fn value(&self, st: &St) -> Option<i32> {
        if st.level != self.level || st.area != self.area || st.coins >= 100 || st.coins < self.min_coins {
            return None;
        }
        if st.has_star(self.star_100c[0], self.star_100c[1] as u8) {
            return None;
        }
        if self.shell_only && !st.action_has(obrrt_core::layout::ACT_FLAG_RIDING_SHELL) {
            return None;
        }
        let bag = [bhv_addr("bhvMoneybag"), bhv_addr("bhvMoneybagHidden")];
        let coin = [bhv_addr("bhvSingleCoinGetsSpawned"), bhv_addr("bhvYellowCoin"), bhv_addr("bhvMovingYellowCoin")];
        let myc = bhv_addr("bhvMovingYellowCoin");
        if st.objects().iter().filter(|o| Some(o.bhv) == myc).count() < SL_MEADOW_MIN_MOVING_COINS {
            return None;
        }
        let (mut bags, mut coins, mut moving_in_meadow) = (0usize, 0usize, 0usize);
        for o in st.objects() {
            if !self.in_meadow(o.pos) {
                continue;
            }
            if bag.contains(&Some(o.bhv)) {
                bags += 1;
            } else if coin.contains(&Some(o.bhv)) {
                coins += 1;
                if Some(o.bhv) == myc {
                    moving_in_meadow += 1;
                }
            }
        }
        let centre = [
            (self.min_xz[0] + self.max_xz[0]) * 0.5,
            (self.min_xz[1] + self.max_xz[1]) * 0.5,
        ];
        let (dx, dz) = (st.pos[0] - centre[0], st.pos[2] - centre[1]);
        let near = (dx * dx + dz * dz).sqrt() <= self.reach;
        if !self.in_meadow(st.pos) && !((bags >= 2 || coins >= 8) && near) {
            return None;
        }
        if self.west_return && st.coins >= 70 {
            if st.pos[0] > MEADOW_HANDOFF_X || moving_in_meadow < SL_MEADOW_MIN_MOVING_COINS {
                return None;
            }
            // Keep both states live across the turn. No yaw grid and no
            // cross product with the earlier supply tiers.
            return Some(4 + i32::from(aligned_with_red(st, st.sl_meadow_exit()?)));
        }
        let harvest = if self.pop_tiers {
            if st.coins >= 85 || (st.coins >= 70 && st.pos[0] > self.max_xz[0]) || coins >= 85 || st.coins >= 75 {
                3
            } else if coins >= 55 {
                2
            } else if coins >= 20 {
                1
            } else {
                0
            }
        } else {
            let copies = bags + coins;
            if st.coins >= 85 || (st.coins >= 70 && st.pos[0] > self.max_xz[0]) {
                3
            } else if copies >= 25 || coins >= 15 {
                2
            } else if copies >= 10 {
                1
            } else {
                0
            }
        };
        if self.compact_potential {
            let cp = st.coins as usize + moving_in_meadow;
            let tier = i32::from(cp >= 60) + i32::from(cp >= 110) + i32::from(cp >= 140);
            return Some(tier);
        }
        if self.potential_tiers {
            let cp = st.coins as usize + moving_in_meadow;
            let pt = i32::from(cp >= 60) + i32::from(cp >= 140);
            return Some(harvest * 3 + pt);
        }
        if self.cloud_tightness {
            // Horizontal spread ignores the vertical bounce phase of the drops.
            let moving = || st.objects().iter().filter(|o| Some(o.bhv) == myc && self.in_meadow(o.pos));
            let (mut x, mut z, mut count) = (0., 0., 0usize);
            for o in moving() {
                x += o.pos[0];
                z += o.pos[2];
                count += 1;
            }
            if count < SL_MEADOW_MIN_MOVING_COINS {
                return None;
            }
            x /= count as f32;
            z /= count as f32;
            let radius = moving().map(|o| (o.pos[0] - x).hypot(o.pos[2] - z)).sum::<f32>() / count as f32;
            let spread = i32::from(radius >= 100.) + i32::from(radius >= 250.);
            return Some(harvest * 3 + spread);
        }
        if !self.coin_tier {
            return Some(harvest);
        }
        let coin_tier = (st.coins >= 60) as i32;
        Some(harvest * 2 + coin_tier)
    }
}

/// v99: `SLMeadowHarvest` is silent below this many live `bhvMovingYellowCoin`.
pub const SL_MEADOW_MIN_MOVING_COINS: usize = 4;

impl Objective for SLMeadowHarvest {
    fn fields(&self) -> &[&'static str] {
        &["sl_meadow_harvest"]
    }

    fn needs_objects(&self) -> bool {
        true
    }

    fn eval(&self, st: &St, cx: &mut Cx) {
        if let Some(v) = self.value(st) {
            cx.put(0, v);
            cx.all_children();
        }
    }
}

const MEADOW_HANDOFF_X: f32 = -2000.0;

fn aligned_with_red(st: &St, red: [f32; 3]) -> bool {
    let (dx, dz) = (red[0] - st.pos[0], red[2] - st.pos[2]);
    let (x, z) = (st.yaw as f32 * std::f32::consts::TAU / 65536.0).sin_cos();
    st.forward_vel > 0.0 && dx * x + dz * z > 0.5 * dx.hypot(dz)
}

/// Separate a committed return from a crossing in the wrong direction.
/// Position only gates the lens. The key has three pickup milestones and
/// one approach bit relative to the live red, independent of world yaw.
///
/// v148 / Fable #18: when `parity_above` is set, coins `>= parity_above`
/// replace the alignment bit with a parity bit (`coins & 1`), so an
/// odd-parity 93c approach (single-cutscene `dt=+4` merge) can never be
/// overwritten by an even-parity 92c state that happens to reach the same
/// spatial cell faster. Total value range stays at 6v.
#[derive(Deserialize)]
pub struct SLMeadowRed6Exit {
    #[serde(default)]
    pub parity_above: Option<i16>,
}

impl Objective for SLMeadowRed6Exit {
    fn fields(&self) -> &[&'static str] {
        &["sl_meadow_red6_exit"]
    }

    fn needs_objects(&self) -> bool {
        true
    }

    fn eval(&self, st: &St, cx: &mut Cx) {
        if st.coins < 70 || st.pos[0] <= MEADOW_HANDOFF_X {
            return;
        }
        let Some(red) = st.sl_meadow_exit() else { return };
        let aligned = aligned_with_red(st, red);
        let tier = i32::from(st.coins >= 85) + i32::from(st.coins >= 93);
        let second = if self.parity_above.is_some_and(|t| st.coins >= t) {
            (st.coins & 1) as i32
        } else {
            i32::from(aligned)
        };
        cx.put(0, tier * 2 + second);
        cx.all_children();
    }
}

/// v109: `SLMeadowLastCoin` — red-coin-aware endgame coin tier for `SL:100c`.
///
/// The v108 JP report showed the last leg's cell space was ambiguous: a fast
/// `5/8`-red west-meadow 100c branch and an `8/8`-red east-meadow branch landed
/// in the SAME coin bucket, so the search could not tell "I still owe red coins"
/// from "I only owe coins" (and on US the final `85c -> 100c` conversion had no
/// fine endgame tier at all). This lens splits exactly that endgame:
///
/// - `coins_rem_tier` (4): `>= 10` left (`80..=90c`), `4..=9` (`91..=96c`),
///   `2..=3` (`97..=98c`), `1` (`99c`).
/// - `red_done_bucket` (3): `0` (`< 6` reds), `1` (`6..=7`), `2` (`>= 8`, the
///   full red-coin set is already banked).
///
/// Value `= coins_rem_tier * 3 + red_done_bucket`, so at most **12v** (never a
/// spatial grid: `grid_log2` stays `0`, every field is a plain state tier).
/// 100% silent outside `level`/`area` (L10A1), outside `min_coins..=max_coins`
/// (`80..=99c` by default, i.e. never before the last 20 coins and never at
/// `100c`, where the star dance takes over) and once `SL:7` (`star_100c`) is
/// collected.
///
/// ```json
/// {"kind": "SLMeadowLastCoin", "params": {}}
/// ```
#[derive(Debug, Clone, Deserialize)]
pub struct SLMeadowLastCoin {
    #[serde(default = "default_sl_level")]
    pub level: u16,
    #[serde(default = "default_one_u8")]
    pub area: u8,
    #[serde(default = "default_sl_100c_star")]
    pub star_100c: [i16; 2],
    /// Lowest coin count that opens the lens (default 80: the last 20 coins).
    #[serde(default = "default_last_coin_min")]
    pub min_coins: i16,
    /// Highest coin count that opens the lens (default 99: `100c` is the dance).
    #[serde(default = "default_last_coin_max")]
    pub max_coins: i16,
    /// v116: coin tiers. `8` (default, v110): `>= 8` left, then one tier per
    /// coin `93..=99c`. `4` (coarse): `>= 8` left / `4..=7` (`93..=96c`) /
    /// `2..=3` (`97..=98c`) / `1` (`99c`). Anything else is clamped to `8`.
    #[serde(default = "default_last_coin_tiers")]
    pub coin_tiers: u8,
    /// v116: red-coin buckets. `3` (default, v109): `< 6 / 6..=7 / >= 8`.
    /// `2`: `< 7 / >= 7` ("at most the 100th-coin red left" — with the v116
    /// pre-100c last-red guard the 8th red is only taken at `>= 98c`).
    #[serde(default = "default_last_coin_red_buckets")]
    pub red_buckets: u8,
}

fn default_last_coin_tiers() -> u8 {
    8
}
fn default_last_coin_red_buckets() -> u8 {
    3
}

/// v116: coarse 4-tier variant of [`last_coin_rem_tier`]
/// (`>= 8` left / `4..=7` / `2..=3` / `1`).
pub fn last_coin_rem_tier4(coins: i16) -> i32 {
    match (100 - coins).clamp(1, 20) {
        r if r >= 8 => 0,
        4..=7 => 1,
        2..=3 => 2,
        _ => 3,
    }
}

/// v127: 5-tier variant separating 97c / 98c / 99c so `(c=98, rc=7)` (double-cutscene
/// trap) never merges with `(c=97, rc=7)` (`5 * 3 = 15v <= 16v`).
pub fn last_coin_rem_tier5(coins: i16) -> i32 {
    match coins {
        c if c >= 99 => 4,
        98 => 3,
        97 => 2,
        95..=96 => 1,
        _ => 0,
    }
}

/// v148 / Fable #18: 6-tier parity-aware variant separating 93c (ODD, single-cutscene
/// `dt=+4` merge at Red #8) from 94c (EVEN, `dt=0` double-cutscene `+115f` trap).
///
/// Credit to the community SL 100c brute-forcer `sm64_us_gfxtest_260125` for the
/// meadow shell-routing framework that exposed the parity-critical `93c -> Red #6`
/// transition.
///
/// Exact Cutscene Merge Law (Neon #2 `b3c1ac1`): collecting Red #8 at `F_red8` sets
/// `RedStarCtrl[s62]` to `oAction=1, oTimer=0`; it needs 4 un-stopped ticks before
/// spawning `RedStar`. If `dt = F_100c - F_red8 ∈ {0,1,2,3}` (even parity: 98c on
/// Red #8 = dt=0), `100cStar` freezes `RedStarCtrl` for 101f, then `RedStar` plays
/// a second 115f cutscene (total +115f penalty). ONLY `dt=+4` (odd parity: 97c on
/// Red #8, then +1 Spindrift coin 4 frames later) merges both into a single 101f
/// cutscene.
///
/// Tiers (`6 * 3 = 18v <= 24v`):
/// - `0`: 91..92c or 94c (even parity at Red #6, or pre-critical)
/// - `1`: 93c (ODD → Red #6=95 → Red #7=97 → Red #8=99 → `dt=+4` single cutscene!)
/// - `2`: 95..96c (past Red #6 corridor entry)
/// - `3`: 97c (odd)
/// - `4`: 98c (EVEN double-cutscene trap at Red #8!)
/// - `5`: 99c (odd)
pub fn last_coin_rem_tier6_parity(coins: i16) -> i32 {
    match coins {
        c if c >= 99 => 5,
        98 => 4,
        97 => 3,
        95..=96 => 2,
        93 => 1,
        _ => 0,
    }
}

/// v116: 2-bucket variant of [`last_coin_red_bucket`] (`< 7 / >= 7` reds).
pub fn last_coin_red_bucket2(reds: i16) -> i32 {
    (reds >= 7) as i32
}

fn default_last_coin_min() -> i16 {
    80
}
fn default_last_coin_max() -> i16 {
    99
}

/// v110: coins left in `SL:100c` -> 8 tiers (`>=8` = 80..=92c, then per-coin 93..=99c -> 1..=7).
/// Gives a 1-coin-per-bucket gradient across the critical 93..=99c endgame (`8 * 3 = 24v <= 24v`).
pub fn last_coin_rem_tier(coins: i16) -> i32 {
    match (100 - coins).clamp(1, 20) {
        r if r >= 8 => 0,
        r => (8 - r) as i32,
    }
}

/// v109: red coins collected (`0..=8`) -> 3 tiers (`<6 / 6..=7 / >=8`).
pub fn last_coin_red_bucket(reds: i16) -> i32 {
    match reds {
        r if r >= 8 => 2,
        6..=7 => 1,
        _ => 0,
    }
}

impl SLMeadowLastCoin {
    /// `coins_rem_tier * 3 + red_done_bucket` (`0..12`), or `None` when silent.
    pub fn value(&self, st: &St) -> Option<i32> {
        if st.level != self.level
            || st.area != self.area
            || st.coins < self.min_coins
            || st.coins > self.max_coins
            || st.has_star(self.star_100c[0], self.star_100c[1] as u8)
        {
            return None;
        }
        let tier = match self.coin_tiers {
            4 => last_coin_rem_tier4(st.coins),
            5 => last_coin_rem_tier5(st.coins),
            6 => last_coin_rem_tier6_parity(st.coins),
            _ => last_coin_rem_tier(st.coins),
        };
        let (buckets, red) = if self.red_buckets == 2 {
            (2, last_coin_red_bucket2(st.red_coins))
        } else {
            (3, last_coin_red_bucket(st.red_coins))
        };
        Some(tier * buckets + red)
    }
}

impl Objective for SLMeadowLastCoin {
    fn fields(&self) -> &[&'static str] {
        &["sl_last_coin"]
    }

    fn eval(&self, st: &St, cx: &mut Cx) {
        if let Some(v) = self.value(st) {
            cx.put(0, v);
            cx.all_children();
        }
    }
}

/// v111: `SLPost100cStarApproach` — the post-`SL:7` finish-leg ladder.
///
/// v110 JP run 1 (seed `jp_v109_m74_sl7_105154`, `c=100`, `SL=0x4f`) ran 10 min
/// with `Dialog:7c` as its ONLY live lens: every SL lens (`SLMeadowLastCoin`,
/// `SLShell`, `SLMeadowHarvest`) is correctly gated off once `SL:7` is owned,
/// so the ~6,000u west-meadow -> red-coin-star dash had nothing but the
/// `Course_SL` stage grid. This lens fills exactly that gap:
///
/// - **100% silent** unless `level`/`area` match (L10A1), `star_100c` (`SL:7`)
///   is owned, and at least one of `targets` (default `SL:1`, `SL:5`) is still
///   unowned.
/// - Value = 1D distance tier `min(d / step, tiers - 1)` (default `700u`, `12`
///   tiers -> `<= 12v`), zero spatial grid, no seeds/gt.
/// - `d` = distance to the nearest *unowned* collectible star object
///   (`bhvStar`/`bhvSpawnedStar*`/`bhvStarSpawnCoordinates`, owned ones skipped
///   via `beh_params >> 24`); else, while `st.red_coins < red_total` and a live
///   `bhvRedCoin` exists, to the nearest red coin (v111 RAM probe: the JP v109
///   `SL:7 @ f105,154` seed holds only **6/8** reds, so `SL:5` cannot spawn yet);
///   else to the fixed red-coin-star `anchor` (`[5080, 1024, -60]`: JP `SL:5`
///   and US `SL:1/SL:5` all land within 40u). The `Course_SL` stage already keys
///   `red_coins`, so the 1D tier never has to encode which target it is.
///
/// ```json
/// {"kind": "SLPost100cStarApproach", "params": {}}
/// ```
#[derive(Debug, Clone, Deserialize)]
pub struct SLPost100cStarApproach {
    /// When set, key only the final approach to a tangible spawned star.
    /// Omitted by JP, which still needs the missing-red and anchor ladders.
    #[serde(default)]
    pub max_dist: Option<f32>,
    #[serde(default = "default_sl_level")]
    pub level: u16,
    #[serde(default = "default_one_u8")]
    pub area: u8,
    #[serde(default = "default_sl_100c_star")]
    pub star_100c: [i16; 2],
    /// `[course, 0-based index]` stars this leg is racing to; silent once all are owned.
    #[serde(default = "default_post100c_targets")]
    pub targets: Vec<[i16; 2]>,
    #[serde(default = "default_post100c_anchor")]
    pub anchor: [f32; 3],
    #[serde(default = "default_post100c_step")]
    pub step: f32,
    #[serde(default = "default_post100c_tiers")]
    pub tiers: i32,
    #[serde(default = "default_post100c_star_bhvs")]
    pub star_bhvs: Vec<String>,
    /// Red coins needed before the red-coin star spawns (0 disables the red-coin target).
    #[serde(default = "default_post100c_red_total")]
    pub red_total: i16,
    /// v112: `[course, 0-based index]` of the red-coin star (default `SL:5`). While it
    /// is unowned and `red_coins < red_total` the lens is a red-coin-only ladder.
    #[serde(default = "default_post100c_red_star")]
    pub red_star: [i16; 2],
    /// v112: red-coin ladder step (default `400u`).
    #[serde(default = "default_post100c_red_step")]
    pub red_step: f32,
    /// v112: red-coin ladder tiers (default `8` -> `0..=7`, shares the `<= 12v` field).
    #[serde(default = "default_post100c_red_tiers")]
    pub red_tiers: i32,
}

fn default_post100c_red_total() -> i16 {
    8
}
fn default_post100c_red_star() -> [i16; 2] {
    [10, 4]
}
fn default_post100c_red_step() -> f32 {
    400.0
}
fn default_post100c_red_tiers() -> i32 {
    8
}

fn default_post100c_targets() -> Vec<[i16; 2]> {
    vec![[10, 0], [10, 4]]
}
fn default_post100c_anchor() -> [f32; 3] {
    [5080.0, 1024.0, -60.0]
}
fn default_post100c_step() -> f32 {
    700.0
}
fn default_post100c_tiers() -> i32 {
    12
}
fn default_post100c_star_bhvs() -> Vec<String> {
    ["bhvStar", "bhvSpawnedStar", "bhvSpawnedStarNoLevelExit", "bhvStarSpawnCoordinates"]
        .map(String::from)
        .to_vec()
}

impl SLPost100cStarApproach {
    // One field, at most five tiers per leg. SL:7 ownership switches targets
    // even when both stars spawned during the same cutscene.
    fn spawned_value(&self, st: &St, radius: f32) -> Option<i32> {
        if !st.controllable() || st.coins < 100 {
            return None;
        }
        let post = st.has_star(self.star_100c[0], self.star_100c[1] as u8);
        let target = if post { self.red_star } else { self.star_100c };
        if st.has_star(target[0], target[1] as u8) || (post && st.red_coins < self.red_total) {
            return None;
        }
        let d = st.objects().iter()
            .filter(|o| o.action > 0 && o.intangible_timer == 0 && (o.beh_params >> 24) as i16 == target[1])
            .filter(|o| self.star_bhvs.iter().any(|name| bhv_addr(name) == Some(o.bhv)))
            .map(|o| dist(st.pos, o.pos))
            .filter(|&d| d < radius)
            .min_by(f32::total_cmp)?;
        let tiers = self.tiers.clamp(1, 5);
        Some(i32::from(post) * tiers + ((d / self.step.max(1.0)) as i32).min(tiers - 1))
    }

    pub fn value(&self, st: &St) -> Option<i32> {
        if st.level != self.level || st.area != self.area {
            return None;
        }
        if let Some(radius) = self.max_dist {
            return self.spawned_value(st, radius);
        }
        if !st.has_star(self.star_100c[0], self.star_100c[1] as u8)
            || self.targets.iter().all(|t| st.has_star(t[0], t[1] as u8))
        {
            return None;
        }
        let bhvs: Vec<u32> = self.star_bhvs.iter().filter_map(|n| bhv_addr(n)).collect();
        let course = self.star_100c[0];
        let star = st
            .objects()
            .iter()
            .filter(|o| bhvs.contains(&o.bhv))
            .filter(|o| {
                let idx = (o.beh_params >> 24) as u8;
                idx > 6 || !st.has_star(course, idx)
            })
            .map(|o| dist(st.pos, o.pos))
            .min_by(|a, b| a.total_cmp(b));
        // v112: while the red-coin star (`SL:5`) is still missing and reds < 8, the
        // ladder is red-coins-only: `min(d_red / red_step, red_tiers - 1)` to the
        // nearest live `bhvRedCoin`, else SILENT. It never falls back to the anchor
        // (v111 JP run1/run1b alternated 1,230u reds <-> 5,650u anchor at 6/8 reds
        // and collected 0 reds in 4,800f).
        let red_star = self.red_star;
        if self.red_total > 0
            && st.red_coins < self.red_total
            && red_star[1] >= 0
            && !st.has_star(red_star[0], red_star[1] as u8)
        {
            let rb = bhv_addr("bhvRedCoin")?;
            let d_red = (st.objects().iter())
                .filter(|o| o.bhv == rb)
                .map(|o| dist(st.pos, o.pos))
                .min_by(|a, b| a.total_cmp(b))?;
            let rt = self.red_tiers.max(1);
            return Some(((d_red / self.red_step.max(1.0)) as i32).clamp(0, rt - 1));
        }
        let d = star.unwrap_or_else(|| dist(st.pos, self.anchor));
        let tiers = self.tiers.max(1);
        Some(((d / self.step.max(1.0)) as i32).clamp(0, tiers - 1))
    }
}

impl Objective for SLPost100cStarApproach {
    fn fields(&self) -> &[&'static str] {
        &["sl_post100c_star", "red_star_ready"]
    }

    fn needs_objects(&self) -> bool {
        true
    }

    fn eval(&self, st: &St, cx: &mut Cx) {
        if let Some(v) = self.value(st) {
            cx.put(0, v);
            if self.max_dist.is_some() {
                cx.all_children();
                return;
            }
            // v116 cutscene-overlap lane (Fable W2): keep the branch where the
            // 8-red-coin star (`SL:5`) ALREADY spawned overlapping the 100c star
            // cutscene separate from the sequential branch (+45f slower to SL:7
            // but -115f faster to SL:5!). Only emits 1 when a live uncollected
            // star object is present while SL:5 is still uncollected.
            let red_star = self.red_star;
            if red_star[1] >= 0 && !st.has_star(red_star[0], red_star[1] as u8) {
                let bhvs: Vec<u32> = self.star_bhvs.iter().filter_map(|n| bhv_addr(n)).collect();
                let course = self.star_100c[0];
                let ready = st.objects().iter().any(|o| {
                    bhvs.contains(&o.bhv) && {
                        let idx = (o.beh_params >> 24) as u8;
                        idx == red_star[1] as u8 || (idx > 6 && !st.has_star(course, red_star[1] as u8))
                    }
                });
                if ready {
                    cx.put(1, 1);
                }
            }
            cx.all_children();
        }
    }
}

#[cfg(test)]
mod v111_sl_post100c_tests {
    use std::collections::HashSet;

    use super::SLPost100cStarApproach;
    use crate::testutil::{obj, st, with_objects};

    fn lens() -> SLPost100cStarApproach {
        serde_json::from_str("{}").unwrap()
    }

    fn sl(pos: [f32; 3], sl_bits: u8) -> obrrt_core::St {
        let mut s = st(pos, 0.0, 10, 1, 0);
        s.course = 10;
        s.coins = 100;
        s.course_stars[9] = sl_bits;
        // v112: the anchor/star ladder only runs once all 8 reds are in (or SL:5 owned).
        s.red_coins = 8;
        s
    }

    #[test]
    fn v111_post100c_silent_pre_sl7_and_outside_l10a1() {
        let l = lens();
        // SL:7 not yet owned -> silent (SLMeadowLastCoin owns that leg).
        assert_eq!(l.value(&sl([0.0, 1024.0, 0.0], 0x0f)), None);
        // Wrong area (igloo L10A2) / wrong level -> silent.
        let mut igloo = sl([0.0, 1024.0, 0.0], 0x4f);
        igloo.area = 2;
        assert_eq!(l.value(&igloo), None);
        let mut other = sl([0.0, 1024.0, 0.0], 0x4f);
        other.level = 9;
        assert_eq!(l.value(&other), None);
        // Every target (SL:1 + SL:5) owned -> silent.
        assert_eq!(l.value(&sl([0.0, 1024.0, 0.0], 0x51)), None);
        // SL:7 owned, SL:5 open -> live.
        assert!(l.value(&sl([0.0, 1024.0, 0.0], 0x4f)).is_some());
    }

    #[test]
    fn v111_post100c_is_1d_and_at_most_12v() {
        let l = lens();
        let mut seen = HashSet::new();
        for x in (-8000..=8000).step_by(250) {
            for z in (-7000..=2000).step_by(500) {
                seen.insert(l.value(&sl([x as f32, 1024.0, z as f32], 0x4f)).unwrap());
            }
        }
        assert!(seen.len() <= 12, "SLPost100cStarApproach must be <= 12v: {seen:?}");
        assert!(seen.iter().all(|v| (0..12).contains(v)));
        // Non-spatial: two points at the same anchor distance share one value.
        let a = l.value(&sl([5080.0 + 1500.0, 1024.0, -60.0], 0x4f));
        let b = l.value(&sl([5080.0, 1024.0, -60.0 - 1500.0], 0x4f));
        assert_eq!(a, b);
        // Monotone ladder: west meadow (~6,000u) is far, star-side is tier 0.
        assert_eq!(l.value(&sl([5080.0, 1024.0, -60.0], 0x4f)), Some(0));
        assert!(l.value(&sl([-491.6, 1194.4, -5340.1], 0x4f)).unwrap() >= 10);
    }

    #[test]
    fn v111_post100c_prefers_unowned_spawned_star_over_anchor() {
        let l = lens();
        let pos = [0.0, 1024.0, 0.0];
        // Unowned spawned red-coin star (bparam index 4 = SL:5) 300u away -> tier 0.
        let mut red = obj("bhvStarSpawnCoordinates", 5, [300.0, 1024.0, 0.0]);
        red.beh_params = 4 << 24;
        assert_eq!(l.value(&with_objects(sl(pos, 0x4f), vec![red])), Some(0));
        // An already-owned star (index 1 = SL:2) is ignored -> anchor fallback.
        let mut owned = obj("bhvStar", 6, [300.0, 1024.0, 0.0]);
        owned.beh_params = 1 << 24;
        let far = l.value(&with_objects(sl(pos, 0x4f), vec![owned])).unwrap();
        assert_eq!(Some(far), l.value(&sl(pos, 0x4f)));
        assert!(far >= 7);
    }

    #[test]
    fn v111_post100c_chases_missing_reds_before_anchor() {
        let l = lens();
        let pos = [0.0, 1024.0, 0.0];
        let coin = obj("bhvRedCoin", 7, [200.0, 1024.0, 0.0]);
        // 6/8 reds (JP v109 seed at SL:7): nearest red coin wins -> tier 0.
        let mut six = with_objects(sl(pos, 0x4f), vec![coin.clone()]);
        six.red_coins = 6;
        assert_eq!(l.value(&six), Some(0));
        // 8/8 reds: red coins are ignored -> anchor tier.
        let mut eight = with_objects(sl(pos, 0x4f), vec![coin]);
        eight.red_coins = 8;
        assert_eq!(l.value(&eight), l.value(&sl(pos, 0x4f)));
        assert!(l.value(&eight).unwrap() >= 7);
    }

    #[test]
    fn v112_post100c_red_leg_never_falls_back_to_anchor() {
        let l = lens();
        // JP run1/run1b: 6/8 reds, SL:5 missing, Mario ~1,230u from the last reds.
        let pos = [0.0, 1024.0, 0.0];
        let mut no_red = sl(pos, 0x4f);
        no_red.red_coins = 6;
        // No live bhvRedCoin (unloaded / flicker) -> SILENT, never the 5,650u anchor.
        assert_eq!(l.value(&no_red), None);
        // Even with an unowned star object loaded, the red leg stays red-only.
        let mut star = obj("bhvStar", 5, [100.0, 1024.0, 0.0]);
        star.beh_params = 5 << 24;
        assert_eq!(l.value(&with_objects(no_red.clone(), vec![star])), None);
        // Live red coin: min(d / 400u, 7) -> 1,230u = tier 3, far reds cap at 7.
        let near = obj("bhvRedCoin", 7, [1230.0, 1024.0, 0.0]);
        assert_eq!(l.value(&with_objects(no_red.clone(), vec![near.clone()])), Some(3));
        let far = obj("bhvRedCoin", 8, [9000.0, 1024.0, 0.0]);
        assert_eq!(l.value(&with_objects(no_red.clone(), vec![far.clone()])), Some(7));
        // Nearest of several reds wins.
        assert_eq!(l.value(&with_objects(no_red.clone(), vec![far, near])), Some(3));
        // SL:5 already owned (e.g. US SL:1 target) -> red count is irrelevant, star/anchor ladder.
        let mut us = sl(pos, 0x5e); // SL:2..5 + SL:7 owned, SL:1 open
        us.red_coins = 3;
        let coin = obj("bhvRedCoin", 9, [100.0, 1024.0, 0.0]);
        let v = l.value(&with_objects(us, vec![coin])).unwrap();
        assert!(v >= 7, "SL:5 owned -> anchor ladder, not the red coin: {v}");
        // Value space across red + star legs stays <= 12v.
        let mut seen = HashSet::new();
        for x in (-9000..=9000).step_by(150) {
            let mut r = with_objects(sl(pos, 0x4f), vec![obj("bhvRedCoin", 7, [x as f32, 1024.0, 0.0])]);
            r.red_coins = 6;
            seen.insert(l.value(&r).unwrap());
            seen.insert(l.value(&sl([x as f32, 1024.0, -60.0], 0x4f)).unwrap());
        }
        assert!(seen.len() <= 12, "v112 SLPost100cStarApproach must be <= 12v: {seen:?}");
    }
}

#[cfg(test)]
mod v112_blue_switch_tests {
    use std::collections::HashSet;

    use crate::objective::Tree;
    use crate::testutil::{obj, st, with_objects};

    fn tree(params: &str) -> Tree {
        Tree::load(&format!(
            r#"{{"kind": "Root", "params": {{}}, "children": [
                {{"kind": "BlueSwitchLens", "name": "WFBlueSwitch", "params": {params}}}]}}"#
        ))
        .unwrap()
    }

    fn scene(sw_act: i32, n_coins: usize) -> obrrt_core::St {
        let mut objs = Vec::new();
        let mut sw = obj("bhvBlueCoinSwitch", 1, [-2500.0, 384.0, -250.0]);
        sw.action = sw_act;
        objs.push(sw);
        for i in 0..n_coins {
            let mut c = obj("bhvHiddenBlueCoin", 2 + i as u16, [i as f32 * 137.0, 300.0, -(i as f32) * 91.0]);
            c.action = 2;
            objs.push(c);
        }
        with_objects(st([0.0, 300.0, 0.0], 0.0, 24, 1, 0), objs)
    }

    #[test]
    fn v112_blue_switch_compact_is_single_field_and_at_most_12v() {
        let t = tree(r#"{"level": 24, "area": 1, "coin_tiers": 3}"#);
        let mut seen = HashSet::new();
        for act in 0..6 {
            for n in 0..9 {
                for e in t.key(&scene(act, n)).iter().filter(|e| e.0 == 1) {
                    assert_eq!(e.1, 0, "compact mode must emit a single field");
                    seen.insert(e.2);
                }
            }
        }
        assert!(!seen.is_empty() && seen.len() <= 12, "WFBlueSwitch compact must be <= 12v: {seen:?}");
        // Idle switch + no active coins -> silent; wrong level -> silent.
        assert!(!t.key(&scene(0, 0)).iter().any(|e| e.0 == 1));
        let mut other = scene(2, 3);
        other.level = 9;
        assert!(!t.key(&other).iter().any(|e| e.0 == 1));
        // Legacy (no coin_tiers) keeps the positional mask -> many more values.
        let legacy = tree(r#"{"level": 24, "area": 1}"#);
        let lv: HashSet<_> = (0..9).map(|n| legacy.key(&scene(2, n)).iter().filter(|e| e.0 == 1 && e.1 == 1).map(|e| e.2).collect::<Vec<_>>()).collect();
        assert!(lv.len() > 3);
    }
}

#[cfg(test)]
mod sl_meadow_harvest_tests {
    use std::collections::HashSet;

    use crate::objective::Tree;
    use crate::testutil::{obj, st, with_objects};

    fn tree() -> Tree {
        Tree::load(
            r#"{
                "kind": "Root",
                "params": { "grid_log2": 10 },
                "children": [
                    { "kind": "SLMeadowHarvest", "name": "SLMeadowHarvest", "params": {} }
                ]
            }"#,
        )
        .unwrap()
    }

    fn key(t: &Tree, s: &obrrt_core::St) -> Option<i32> {
        t.key(s).iter().find(|e| e.0 == 1 && e.1 == 0).map(|e| e.2)
    }

    fn sl(pos: [f32; 3], coins: i16, bags: usize, loose: usize) -> obrrt_core::St {
        let mut objs = Vec::new();
        for i in 0..bags {
            objs.push(obj("bhvMoneybag", i as u16, [-2500.0 + i as f32, 1150.0, -3900.0]));
        }
        // v99: the dupe loot cloud is `bhvMovingYellowCoin` (JP `0x7f7b70`).
        for i in 0..loose {
            objs.push(obj("bhvMovingYellowCoin", 40 + i as u16, [-2400.0 + i as f32, 1150.0, -4100.0]));
        }
        let mut s = with_objects(st(pos, 0.0, 10, 1, 0), objs);
        s.course = 10;
        s.coins = coins;
        s
    }

    #[test]
    fn sl_cloud_tightness_is_opt_in_and_bounded() {
        let json = r#"{"kind":"Root","params":{},"children":[
            {"kind":"SLMeadowHarvest","params":{"pop_tiers":true}}]}"#;
        let old = Tree::load(json).unwrap();
        let load = |enabled| Tree::load(&json.replace(r#""pop_tiers""#,
            &format!(r#""cloud_tightness":{enabled},"pop_tiers""#))).unwrap();
        let (off, on) = (load(false), load(true));
        let mut seen = HashSet::new();
        for coins in [10, 15, 60, 84] {
            for count in [4, 20, 56, 86] {
                for (tier, r) in [50., 100., 250.].into_iter().enumerate() {
                    let mut s = sl([-2400., 1150., -4100.], coins, 0, count);
                    for (i, o) in std::sync::Arc::make_mut(s.objects.as_mut().unwrap()).iter_mut().enumerate() {
                        o.pos[0] = -2400. + if i % 2 == 0 { r } else { -r };
                    }
                    assert_eq!(key(&old, &s), key(&off, &s));
                    let v = key(&on, &s).unwrap();
                    assert_eq!(v % 3, tier as i32);
                    seen.insert(v);
                }
            }
        }
        assert_eq!(seen, (0..12).collect::<std::collections::HashSet<_>>());
    }

    #[test]
    fn v107_sl_meadow_harvest_without_coin_tier_is_4v() {
        let t = Tree::load(
            r#"{"kind":"Root","params":{"grid_log2":10},"children":[
                {"kind":"SLMeadowHarvest","name":"SLMeadowHarvest","params":{"coin_tier":false}}]}"#,
        )
        .unwrap();
        let meadow = [-2400.0, 1177.0, -4200.0];
        let mut seen = HashSet::new();
        for coins in (0..=99i16).step_by(3) {
            for bags in [0usize, 2, 12, 30] {
                for loose in [4usize, 8, 15, 40] {
                    if let Some(v) = key(&t, &sl(meadow, coins, bags, loose)) {
                        seen.insert(v);
                    }
                }
            }
        }
        assert!(seen.len() <= 4 && seen.iter().all(|v| (0..4).contains(v)), "{seen:?}");
        assert_eq!(key(&t, &sl(meadow, 40, 4, 20)), Some(2));
        assert_eq!(key(&t, &sl(meadow, 65, 4, 20)), Some(2), "no 60c split");
        assert_eq!(key(&t, &sl(meadow, 90, 0, 5)), Some(3));
    }

    #[test]
    fn v127_sl_meadow_harvest_pop_tiers_and_last_coin_5_tiers() {
        let t = Tree::load(
            r#"{"kind":"Root","params":{"grid_log2":10},"children":[
                {"kind":"SLMeadowHarvest","name":"SLMeadowHarvest","params":{"coin_tier":false,"pop_tiers":true,"min_coins":10}}]}"#,
        )
        .unwrap();
        let meadow = [-2400.0, 1177.0, -4200.0];
        // Distinguishes 1-bag pop (5 loose) vs 6-bag pop (30) vs 13-bag pop (65) vs 18-bag pop (90).
        assert_eq!(key(&t, &sl(meadow, 10, 28, 5)), Some(0));
        assert_eq!(key(&t, &sl(meadow, 15, 22, 30)), Some(1));
        assert_eq!(key(&t, &sl(meadow, 25, 15, 65)), Some(2));
        assert_eq!(key(&t, &sl(meadow, 35, 10, 90)), Some(3));

        // SLMeadowLastCoin coin_tiers=5 x red_buckets=3 separates (97,7), (98,7), (99,8).
        let t2 = Tree::load(
            r#"{"kind":"Root","params":{"grid_log2":10},"children":[
                {"kind":"SLMeadowLastCoin","name":"SLMeadowLastCoin","params":{"min_coins":85,"max_coins":99,"coin_tiers":5,"red_buckets":3}}]}"#,
        )
        .unwrap();
        let mk = |c: i16, rc: i16| {
            let mut s = st(meadow, 0.0, 10, 1, 0);
            s.course = 10;
            s.coins = c;
            s.red_coins = rc;
            key(&t2, &s)
        };
        let k97_7 = mk(97, 7);
        let k98_7 = mk(98, 7);
        let k99_8 = mk(99, 8);
        assert!(k97_7.is_some() && k98_7.is_some() && k99_8.is_some());
        assert_ne!(k97_7, k98_7, "97c and 98c must never merge");
        assert_ne!(k98_7, k99_8, "98c and 99c must never merge");
    }

    #[test]
    fn sl_meadow_harvest_is_8v_and_silent_off_scope() {
        let t = tree();
        let meadow = [-2400.0, 1177.0, -4200.0];
        // Broad sweep: positions in/near/far, coins, bags, loose coins.
        let mut seen = HashSet::new();
        for pos in [meadow, [-1000.0, 1177.0, -3000.0], [0.0, 1177.0, -4000.0], [3000.0, 1300.0, -4900.0], [700.0, 3800.0, 690.0]] {
            for coins in (0..=105i16).step_by(5) {
                for bags in [0usize, 1, 2, 5, 12, 30] {
                    for loose in [0usize, 3, 8, 15, 40, 104] {
                        if let Some(v) = key(&t, &sl(pos, coins, bags, loose)) {
                            assert!((0..8).contains(&v), "value {v} out of range");
                            assert!(loose >= 4, "silent with < 4 moving coins");
                            seen.insert(v);
                        }
                    }
                }
            }
        }
        assert!(seen.len() <= 8, "SLMeadowHarvest must stay <= 8v, got {seen:?}");
        assert!(seen.len() >= 5, "should separate harvest phases, got {seen:?}");

        // Phases (value = harvest_tier * 2 + (coins >= 60)).
        assert_eq!(key(&t, &sl(meadow, 10, 1, 4)), Some(0));
        assert_eq!(key(&t, &sl(meadow, 10, 6, 6)), Some(2));
        assert_eq!(key(&t, &sl(meadow, 40, 4, 20)), Some(4));
        assert_eq!(key(&t, &sl(meadow, 65, 4, 20)), Some(5));
        assert_eq!(key(&t, &sl(meadow, 90, 0, 5)), Some(7));
        // Heading east with >= 70 coins while the coin cloud is still loaded.
        assert_eq!(key(&t, &sl([-500.0, 1177.0, -3900.0], 72, 0, 20)), Some(7));
        // v99: < 4 live bhvMovingYellowCoin -> silent, even in the meadow with bags
        // and other (non-moving) coin objects around.
        assert_eq!(key(&t, &sl(meadow, 40, 12, 3)), None, "silent with 3 moving coins");
        assert_eq!(key(&t, &sl(meadow, 10, 1, 0)), None, "silent before the dupe cloud");
        let mut s = sl(meadow, 40, 4, 3);
        let extra: Vec<_> = (0..20).map(|i| obj("bhvSingleCoinGetsSpawned", 90 + i, [-2400.0, 1150.0, -4000.0])).collect();
        std::sync::Arc::make_mut(s.objects.as_mut().unwrap()).extend(extra);
        assert_eq!(key(&t, &s), None, "non-moving coins never open the gate");

        // Silent: 100c collected, 100 coins, wrong level/area, far away / no meadow objects.
        let mut s = sl(meadow, 40, 4, 20);
        s.course_stars[9] |= 1 << 6;
        assert_eq!(key(&t, &s), None, "silent after SL:7");
        assert_eq!(key(&t, &sl(meadow, 100, 4, 20)), None, "silent at 100 coins");
        let mut s = sl(meadow, 40, 4, 20);
        s.area = 2;
        assert_eq!(key(&t, &s), None, "silent in the igloo");
        let mut s = sl(meadow, 40, 4, 20);
        s.level = 9;
        assert_eq!(key(&t, &s), None, "silent outside SL");
        assert_eq!(key(&t, &sl([3000.0, 1300.0, -4900.0], 40, 0, 0)), None, "silent off-meadow, no objects");
        assert_eq!(key(&t, &sl([3000.0, 1300.0, -4900.0], 40, 4, 20)), None, "silent beyond reach");
        assert_eq!(key(&t, &sl([700.0, 3800.0, 690.0], 40, 4, 20)), None, "silent at the snowman");
    }

    /// v108: `min_coins` keeps the lens off during the early frames of a
    /// non-100c visit; the generic `silent_if_star` gate still works on top.
    #[test]
    fn v108_sl_meadow_harvest_min_coins_and_silent_star() {
        let t = Tree::load(
            r#"{"kind":"Root","params":{"grid_log2":10},"children":[
                {"kind":"SLMeadowHarvest","name":"SLMeadowHarvest","params":{"min_coins":20,"silent_if_star":["SL:7"]}}]}"#,
        )
        .unwrap();
        let meadow = [-2400.0, 1177.0, -4200.0];
        assert_eq!(key(&t, &sl(meadow, 19, 4, 20)), None, "silent below min_coins");
        assert!(key(&t, &sl(meadow, 20, 4, 20)).is_some(), "active at min_coins");
        let mut s = sl(meadow, 40, 4, 20);
        s.course_stars[9] |= 1 << 6;
        assert_eq!(key(&t, &s), None, "silent once SL:7 is owned");
    }

    #[test]
    fn potential_tiers_12v_and_distinguishes_buckets() {
        let t = Tree::load(
            r#"{"kind":"Root","params":{},"children":[
                {"kind":"SLMeadowHarvest","params":{"pop_tiers":true,"potential_tiers":true,"coin_tier":false,"min_coins":10}}]}"#,
        )
        .unwrap();
        let meadow = [-2400.0, 1177.0, -4200.0];
        let mut seen = HashSet::new();
        for coins in [10, 15, 25, 35, 55, 68] {
            for loose in [4, 20, 55, 90, 140] {
                if let Some(v) = key(&t, &sl(meadow, coins, 0, loose)) {
                    seen.insert(v);
                }
            }
        }
        assert!(seen.len() <= 12, "potential_tiers must stay <= 12v, got {seen:?}");
        assert!(seen.iter().all(|&v| (0..12).contains(&v)), "out of range: {seen:?}");

        // coins=15, loose=40: potential = 55, tier 0
        assert_eq!(key(&t, &sl(meadow, 15, 0, 40)).unwrap() % 3, 0);
        // coins=15, loose=55: potential = 70, tier 1
        assert_eq!(key(&t, &sl(meadow, 15, 0, 55)).unwrap() % 3, 1);
        // coins=15, loose=140: potential = 155, tier 2
        assert_eq!(key(&t, &sl(meadow, 15, 0, 140)).unwrap() % 3, 2);

        // All three tiers reachable before 30 banked coins.
        let early: HashSet<_> = [
            key(&t, &sl(meadow, 15, 0, 40)).unwrap() % 3,
            key(&t, &sl(meadow, 15, 0, 55)).unwrap() % 3,
            key(&t, &sl(meadow, 15, 0, 140)).unwrap() % 3,
        ]
        .into();
        assert_eq!(early, [0, 1, 2].into_iter().collect::<HashSet<_>>());

        // Silent below min_coins.
        assert_eq!(key(&t, &sl(meadow, 9, 0, 20)), None);
        // Active at min_coins.
        assert!(key(&t, &sl(meadow, 10, 0, 20)).is_some());
    }

    #[test]
    fn compact_potential_stays_at_most_4v() {
        let t = Tree::load(
            r#"{"kind":"Root","params":{},"children":[
                {"kind":"SLMeadowHarvest","params":{"compact_potential":true,"min_coins":10}}]}"#,
        )
        .unwrap();
        let meadow = [-2400.0, 1177.0, -4200.0];
        let mut seen = HashSet::new();
        for coins in [10, 15, 25, 35, 55, 68] {
            for loose in [4, 20, 55, 95, 130] {
                if let Some(v) = key(&t, &sl(meadow, coins, 0, loose)) {
                    seen.insert(v);
                }
            }
        }
        assert!(seen.len() <= 4 && seen.iter().all(|v| (0..4).contains(v)), "got {seen:?}");
        assert_eq!(key(&t, &sl(meadow, 10, 0, 40)), Some(0));
        assert_eq!(key(&t, &sl(meadow, 10, 0, 55)), Some(1));
        assert_eq!(key(&t, &sl(meadow, 15, 0, 100)), Some(2));
        assert_eq!(key(&t, &sl(meadow, 15, 0, 130)), Some(3));
    }
}

/// v109: `SLMeadowLastCoin` — the red-coin-aware endgame tier (`<= 12v`).
#[cfg(test)]
mod sl_meadow_last_coin_tests {
    use std::collections::BTreeSet;

    use crate::objective::Tree;
    use crate::testutil::st;

    fn tree() -> Tree {
        Tree::load(
            r#"{
                "kind": "Root",
                "params": { "grid_log2": 10 },
                "children": [
                    { "kind": "SLMeadowLastCoin", "name": "SLMeadowLastCoin", "params": {} }
                ]
            }"#,
        )
        .unwrap()
    }

    fn key(t: &Tree, s: &obrrt_core::St) -> Option<i32> {
        t.key(s).iter().find(|e| e.0 == 1 && e.1 == 0).map(|e| e.2)
    }

    fn sl(coins: i16, reds: i16) -> obrrt_core::St {
        let mut s = st([-2400.0, 1177.0, -4200.0], 0.0, 10, 1, 0);
        s.course = 10;
        s.coins = coins;
        s.red_coins = reds;
        s
    }

    #[test]
    fn v109_sl_meadow_last_coin_is_24v_per_coin_and_silent_outside_scope() {
        let t = tree();
        let mut seen = BTreeSet::new();
        for coins in -5..=105i16 {
            for reds in 0..=8i16 {
                for (lvl, area) in [(10u16, 1u8), (9, 1), (10, 2)] {
                    let mut s = sl(coins, reds);
                    s.level = lvl;
                    s.area = area;
                    if let Some(v) = key(&t, &s) {
                        assert_eq!((lvl, area), (10, 1), "silent outside L10A1");
                        assert!((0..24).contains(&v), "value {v} out of 0..24");
                        seen.insert(v);
                    }
                }
            }
        }
        assert_eq!(seen.len(), 24, "must be exactly 24v: {seen:?}");
        // Silent before the last 20 coins and at 100c (dance takes over).
        assert_eq!(key(&t, &sl(79, 8)), None, "silent < 80c");
        assert_eq!(key(&t, &sl(100, 8)), None, "silent at 100c");
        assert!(key(&t, &sl(80, 0)).is_some(), "active at min_coins");
        assert!(key(&t, &sl(99, 0)).is_some(), "active at 99c");
        // Silent once SL:7 is owned.
        let mut s = sl(85, 8);
        s.course_stars[9] |= 1 << 6;
        assert_eq!(key(&t, &s), None, "silent after SL:7");
        // v110 per-coin gradient over 93..=99c (80..=92 -> 0, 93..=99 -> 1..=7).
        assert_eq!(key(&t, &sl(85, 0)), Some(0));
        assert_eq!(key(&t, &sl(92, 0)), Some(0));
        for (i, c) in (93..=99i16).enumerate() {
            assert_eq!(key(&t, &sl(c, 0)), Some(((i + 1) * 3) as i32), "coin {c}");
        }
        // Zero spatial grid: moving Mario changes nothing.
        let a = key(&t, &sl(90, 4));
        let mut b = sl(90, 4);
        b.pos = [6000.0, -5000.0, 6000.0];
        assert_eq!(key(&t, &b), a, "SLMeadowLastCoin must be non-spatial");
    }

    /// v116: `coin_tiers: 4` + `red_buckets: 2` + `min_coins: 85` -> `<= 8v`
    /// (the v115 live runs flagged the 24v lens at 82-92% of all cells).
    #[test]
    fn v116_sl_meadow_last_coin_coarse_is_8v_and_silent_below_85c() {
        let t = Tree::load(
            r#"{"kind":"Root","params":{"grid_log2":10},"children":[
                {"kind":"SLMeadowLastCoin","name":"SLMeadowLastCoin",
                 "params":{"min_coins":85,"coin_tiers":4,"red_buckets":2}}]}"#,
        )
        .unwrap();
        let mut seen = BTreeSet::new();
        for coins in -5..=105i16 {
            for reds in 0..=8i16 {
                if let Some(v) = key(&t, &sl(coins, reds)) {
                    assert!((85..=99).contains(&coins), "silent outside 85..=99c, got {coins}c");
                    seen.insert(v);
                }
            }
        }
        assert_eq!(seen, (0..8).collect::<BTreeSet<i32>>(), "exactly 8v");
        // Tiers: 85..=92c / 93..=96c / 97..=98c / 99c; reds `< 7 / >= 7`.
        for (c, tier) in [(85, 0), (92, 0), (93, 1), (96, 1), (97, 2), (98, 2), (99, 3)] {
            assert_eq!(key(&t, &sl(c, 0)), Some(tier * 2), "{c}c, 0 reds");
            assert_eq!(key(&t, &sl(c, 6)), Some(tier * 2), "{c}c, 6 reds");
            assert_eq!(key(&t, &sl(c, 7)), Some(tier * 2 + 1), "{c}c, 7 reds");
            assert_eq!(key(&t, &sl(c, 8)), Some(tier * 2 + 1), "{c}c, 8 reds");
        }
        assert_eq!(key(&t, &sl(84, 7)), None, "silent at 84c");
        assert_eq!(key(&t, &sl(100, 7)), None, "silent at 100c");
        let mut s = sl(90, 7);
        s.course_stars[9] |= 1 << 6;
        assert_eq!(key(&t, &s), None, "silent after SL:7");
    }

    #[test]
    fn v109_sl_meadow_last_coin_separates_5_of_8_vs_8_of_8_reds() {
        let t = tree();
        // Same coins (85c), different red progress: must not share a bucket.
        assert_eq!(key(&t, &sl(85, 5)), Some(0));
        assert_eq!(key(&t, &sl(85, 8)), Some(2));
        assert_ne!(t.key(&sl(85, 5)), t.key(&sl(85, 8)), "5/8 vs 8/8 must split");
        // 6..=7 reds is its own middle tier.
        assert_eq!(key(&t, &sl(85, 6)), Some(1));
        assert_eq!(key(&t, &sl(85, 7)), Some(1));
        assert_eq!(t.key(&sl(85, 6)), t.key(&sl(85, 7)));
        assert_ne!(t.key(&sl(85, 6)), t.key(&sl(85, 5)));
    }
}

#[cfg(test)]
mod koopa_and_big_boo_lens_tests {
    use super::*;
    use crate::objective::Tree;
    use crate::testutil::{obj, st, with_objects};

    #[test]
    fn koopa_race_separates_fast_yaw_and_tracks_wp_flags_zero_bloat() {
        let json = r#"{
            "kind": "Root",
            "params": { "grid_log2": 10 },
            "children": [
                { "kind": "KoopaRace", "name": "BoBKoopa", "params": { "level": 9, "area": 1 } }
            ]
        }"#;
        let tree = Tree::load(json).unwrap();
        assert!(tree.objects, "KoopaRace must require objects");
        let read = |s: &St| {
            let k = tree.key(s);
            (
                k.iter().find(|e| e.0 == 1 && e.1 == 0).map(|e| e.2),
                k.iter().find(|e| e.0 == 1 && e.1 == 1).map(|e| e.2),
            )
        };

        // Fast Koopa (yaw <= 59,750) vs slow Koopa (yaw = 62,000) get distinct buckets!
        let mut k_fast = obj("bhvKoopa", 15, [0.0, 0.0, 0.0]);
        k_fast.beh_params = 2u32 << 16;
        k_fast.action = 1; // DIALOG_005 / pre-race
        k_fast.yaw = 59_500;
        k_fast.value = 0x8000;
        let mut k_slow = k_fast.clone();
        k_slow.yaw = 62_000;

        let s_fast = with_objects(st([0.0; 3], 0.0, 9, 1, 0), vec![k_fast.clone()]);
        let s_slow = with_objects(st([0.0; 3], 0.0, 9, 1, 0), vec![k_slow]);
        assert_eq!(read(&s_fast), (Some(0), Some(0x8000)));
        assert_eq!(read(&s_slow).0, Some(2));
        assert_ne!(tree.key(&s_fast), tree.key(&s_slow));

        // After race (action == 6) or wrong level -> emits nothing (zero bloat).
        k_fast.action = 6;
        let s_done = with_objects(st([0.0; 3], 0.0, 9, 1, 0), vec![k_fast]);
        assert_eq!(read(&s_done), (None, None));
        let s_wrong = with_objects(st([0.0; 3], 0.0, 4, 1, 0), vec![]);
        assert_eq!(read(&s_wrong), (None, None));
    }

    #[test]
    fn big_boo_hit_pos_extended_hp_zone_and_star_silent() {
        let json = r#"{
            "kind": "Root",
            "params": { "grid_log2": 10 },
            "children": [
                { "kind": "BigBooHitPos", "name": "BBHGhostHuntBigBooPos", "params": {
                    "level": 4, "area": 1, "bhv": ["bhvGhostHuntBigBoo"],
                    "z_split": 1300.0, "z_split_hi": 1700.0, "hp_min": 1, "hp_max": 3, "star": [5,0]
                }}
            ]
        }"#;
        let tree = Tree::load(json).unwrap();
        let read = |s: &St| {
            let k = tree.key(s);
            (
                k.iter().find(|e| e.0 == 1 && e.1 == 0).map(|e| e.2),
                k.iter().find(|e| e.0 == 1 && e.1 == 1).map(|e| e.2),
            )
        };
        let mut boo = obj("bhvGhostHuntBigBoo", 20, [700.0, 2200.0, 1100.0]);
        boo.action = 1;
        // hp=3 south/open-air
        boo.health = 3; boo.pos[2] = 1100.0;
        let s = with_objects(st([700.0, 2200.0, 1200.0], 0.0, 4, 1, 0), vec![boo.clone()]);
        assert_eq!(read(&s), (Some(3), Some(0)));
        // hp=2 center
        boo.health = 2; boo.pos[2] = 1500.0;
        let s = with_objects(st([700.0, 2200.0, 1200.0], 0.0, 4, 1, 0), vec![boo.clone()]);
        assert_eq!(read(&s), (Some(2), Some(1)));
        // hp=1 north wall bad
        boo.health = 1; boo.pos[2] = 1900.0;
        let s = with_objects(st([700.0, 2200.0, 1200.0], 0.0, 4, 1, 0), vec![boo.clone()]);
        assert_eq!(read(&s), (Some(1), Some(2)));
        // silent when dead (action 4)
        boo.action = 4;
        let s = with_objects(st([700.0, 2200.0, 1200.0], 0.0, 4, 1, 0), vec![boo.clone()]);
        assert_eq!(read(&s), (None, None));
        // silent when star collected
        boo.action = 1; boo.health = 2; boo.pos[2] = 1100.0;
        let mut got = with_objects(st([700.0, 2200.0, 1200.0], 0.0, 4, 1, 0), vec![boo.clone()]);
        got.course = 5;
        got.course_stars[5] |= 1 << 0; // BBH star 1 bit 0
        assert_eq!(read(&got), (None, None));
        // silent wrong level / unspawned
        let s = with_objects(st([700.0, 2200.0, 1200.0], 0.0, 9, 1, 0), vec![boo.clone()]);
        assert_eq!(read(&s), (None, None));
        // Distinct value count bound: 3 hp * 3 zones = 9.
        let mut seen = std::collections::BTreeSet::new();
        for hp in 1..=3 { for z in [900.0, 1500.0, 1900.0] {
            let mut b = obj("bhvGhostHuntBigBoo", 20, [700.0, 2200.0, z]); b.action=1; b.health=hp;
            let s = with_objects(st([700.0, 2200.0, 1200.0], 0.0, 4, 1, 0), vec![b]);
            seen.insert(read(&s));
        }}
        assert_eq!(seen.len(), 9);
    }

    #[test]
    fn big_boo_hit_pos_separates_south_vs_north_only_at_hit_count_2() {
        let json = r#"{
            "kind": "Root",
            "params": { "grid_log2": 10 },
            "children": [
                { "kind": "BigBooHitPos", "name": "BalconyBooZ", "params": { "level": 4, "area": 1 } }
            ]
        }"#;
        let tree = Tree::load(json).unwrap();
        assert!(tree.objects, "BigBooHitPos must require objects");
        let bin = |s: &St| tree.key(s).iter().find(|e| e.0 == 1 && e.1 == 0).map(|e| e.2);

        // Before Hit #2 (health == 3 or 2) -> zero keys (zero bloat).
        let mut boo = obj("bhvBalconyBigBoo", 20, [700.0, 2200.0, 1100.0]);
        boo.action = 1;
        boo.health = 2;
        let s_h1 = with_objects(st([700.0, 2200.0, 1200.0], 0.0, 4, 1, 0), vec![boo.clone()]);
        assert_eq!(bin(&s_h1), None);

        // At hit_count == 2 (health == 1): Z < 1300 (South open-air) -> 0; Z >= 1300 (North wall) -> 1!
        boo.health = 1;
        boo.pos[2] = 1150.0;
        let s_south = with_objects(st([700.0, 2200.0, 1200.0], 0.0, 4, 1, 0), vec![boo.clone()]);
        boo.pos[2] = 1420.0;
        let s_north = with_objects(st([700.0, 2200.0, 1200.0], 0.0, 4, 1, 0), vec![boo.clone()]);
        assert_eq!(bin(&s_south), Some(0));
        assert_eq!(bin(&s_north), Some(1));
        assert_ne!(tree.key(&s_south), tree.key(&s_north));

        // Works for bhvGhostHuntBigBoo too, and emits nothing once dead (action == 4).
        let mut gh = obj("bhvGhostHuntBigBoo", 21, [980.0, 1100.0, 900.0]);
        gh.health = 1;
        gh.action = 3;
        let s_gh = with_objects(st([980.0, 1100.0, 900.0], 0.0, 4, 1, 0), vec![gh.clone()]);
        assert_eq!(bin(&s_gh), Some(0));
        gh.action = 4;
        let s_dead = with_objects(st([980.0, 1100.0, 900.0], 0.0, 4, 1, 0), vec![gh]);
        assert_eq!(bin(&s_dead), None);
    }
}

/// Live death warp before/after pickup (1/2). An enlarged hold, in any action
/// (hands free too), with an unowned exit star out (3), and within 1800 of it
/// (4). The hold is slower to any cell than running there bare, so without its
/// own key it is replaced.
#[derive(Debug, Deserialize)]
pub struct DeathWarp {
    pub zones: Vec<(u16, u8)>,
}

impl Objective for DeathWarp {
    fn fields(&self) -> &[&'static str] {
        &["phase"]
    }

    fn needs_objects(&self) -> bool {
        true
    }

    fn eval(&self, st: &St, cx: &mut Cx) {
        let carry = st.delayed_warp_op == 0
            && st.holding && st.held_slot.is_some() && st.held_radius > 100.0; // King Bob-omb is 100
        if !(st.death_warp_armed() || carry) || !st.alive() || !self.zones.contains(&st.zone()) {
            return;
        }
        let phase = if carry {
            let course = obrrt_core::course_of_level(st.level as u32);
            let nearest = st.objects().iter().filter(|o| {
                let index = (o.beh_params >> 24) as u8;
                o.interact_type == obrrt_core::layout::INTERACT_STAR_OR_KEY
                    && o.intangible_timer == 0 && index < 6 && !st.has_star(course, index)
                    && o.bhv_name() != "bhvSpawnedStarNoLevelExit"
            }).map(|o| st.dist(o.pos)).fold(f32::INFINITY, f32::min);
            if !nearest.is_finite() || !st.controllable() {
                return;
            }
            3 + i32::from(nearest <= 1800.0)
        } else {
            1 + i32::from(st.death_warp_star_grabbed())
        };
        cx.put(0, phase);
        cx.all_children();
    }
    fn lane_role(&self) -> LaneRole {
        LaneRole::DeathWarp
    }
}

/// Zero-bloat 1-bit death-warp / delayed-warp preservation lens (`sDelayedWarpOp != 0`).
///
/// On death-warp stars (e.g. `TTM:S2`), unarmed states grab the star earlier and
/// would otherwise evict death-warp-armed states before losing `+114f` in
/// `STAR_DANCE_EXIT` (vs 3f death-warp exit!). Emits `armed = 1` ONLY when
/// `st.delayed_warp_op != 0` inside the matching course/area (0 entries when unarmed).
#[derive(Debug, Clone, Default, Deserialize)]
pub struct DelayedWarp {
    #[serde(default)]
    pub level: Option<u16>,
    #[serde(default)]
    pub area: Option<u8>,
}

impl Objective for DelayedWarp {
    fn fields(&self) -> &[&'static str] {
        &["armed"]
    }

    fn eval(&self, st: &St, cx: &mut Cx) {
        if let Some(lv) = self.level {
            if st.level != lv {
                return;
            }
        } else if obrrt_core::is_hub_level(st.level) {
            return;
        }
        if self.area.is_some_and(|a| st.area != a) {
            return;
        }
        if st.delayed_warp_op != 0 {
            cx.put(0, 1);
            cx.all_children();
        }
    }
}

#[cfg(test)]
mod delayed_warp_lens_tests {
    use crate::objective::Tree;
    use crate::testutil::st;

    #[test]
    fn delayed_warp_lens_separates_armed_vs_unarmed_zero_bloat() {
        let json = r#"{
            "kind": "Root",
            "params": { "grid_log2": 10 },
            "children": [
                { "kind": "DelayedWarp", "name": "DeathWarpArmed", "params": { "level": 36 } }
            ]
        }"#;
        let tree = Tree::load(json).unwrap();
        assert!(!tree.objects, "DelayedWarp reads sDelayedWarpOp directly without object scanning");

        let mut unarmed = st([2886.0, 1536.0, 785.0], 0.0, 36, 1, 75);
        unarmed.delayed_warp_op = 0;
        let mut armed = unarmed.clone();
        armed.delayed_warp_op = 0x12; // WARP_OP_DEATH

        let k_un = tree.key(&unarmed);
        let k_ar = tree.key(&armed);
        assert!(!k_un.iter().any(|e| e.0 == 1), "unarmed state must emit zero lens entries (zero bloat)");
        assert_eq!(k_ar.iter().find(|e| e.0 == 1 && e.1 == 0).map(|e| e.2), Some(1));
        assert_ne!(k_un, k_ar, "armed and unarmed states must land in distinct buckets");

        // Wrong level (e.g. Castle L6) stays silent even if delayed_warp_op != 0.
        let mut castle = armed.clone();
        castle.level = 6;
        assert!(!tree.key(&castle).iter().any(|e| e.0 == 1));
    }
}

fn default_obj_slot_key_active_state() -> bool {
    true
}

#[inline]
fn is_spawned_star_obj(o: &obrrt_core::Obj) -> bool {
    (o.interact_type & obrrt_core::layout::INTERACT_STAR_OR_KEY) != 0
        || matches!(
            o.bhv_name(),
            "bhvStarSpawnCoordinates" | "bhvStar" | "bhvSpawnedStar" | "bhvSpawnedStarNoLevelExit"
        )
}

/// General SM64 object-slot state Lens for slot-manipulation tricks (e.g.
/// `TTM:100c` `obj[60]` Bob-omb -> Red Coin Star slot-teleport where waiting
/// ~10f frees slot 60 on Red Coin #8 spawn, teleporting `TTM:S3` ~1,900u closer).
///
/// Zero-bloat when `st.red_coins < min_red_coins` (emits nothing / inactive).
/// When active:
/// - `slot_state` (field 0, when `key_active_state` is true):
///   - `0`: `objects[slot]` is freed (inactive / absent from pool),
///   - `1 + o.action.clamp(0, 15)`: `objects[slot]` is active (non-star),
///   - `100 + o.action.clamp(0, 15)`: `objects[slot]` has been reallocated to a star.
/// - `red_star_dist` (field 1, when `key_red_star_dist_bin` is `Some(bin)` > 0):
///   distance bin of the spawned red-coin star (preferring `bhvStarSpawnCoordinates`
///   or a star occupying `slot`) to Mario, or `-1` if no star is spawned yet.
#[derive(Debug, Clone, Deserialize)]
pub struct ObjSlotLens {
    /// Object pool slot index (`0..240`, e.g. `60` for `TTM:100c` Bob-omb).
    pub slot: usize,
    #[serde(default)]
    pub level: Option<u16>,
    #[serde(default)]
    pub area: Option<u8>,
    /// Minimum `st.red_coins` required to activate (zero bloat before red-coin end).
    #[serde(default)]
    pub min_red_coins: Option<u8>,
    /// Bucket `objects[slot]` freed (`0`) vs active (`1 + oAction`) vs star-reallocated (`100 + oAction`).
    #[serde(default = "default_obj_slot_key_active_state")]
    pub key_active_state: bool,
    /// Optional distance bin (world units) of the spawned red-coin star to Mario.
    #[serde(default)]
    pub key_red_star_dist_bin: Option<f32>,
}

impl Objective for ObjSlotLens {
    fn fields(&self) -> &[&'static str] {
        &["slot_state", "red_star_dist"]
    }

    fn needs_objects(&self) -> bool {
        true
    }

    fn eval(&self, st: &St, cx: &mut Cx) {
        if self.level.is_some_and(|l| st.level != l) || self.area.is_some_and(|a| st.area != a) {
            return;
        }
        if self.min_red_coins.is_some_and(|m| st.red_coins < m as i16) {
            return;
        }
        let objs = st.objects.as_deref().map(|v| v.as_slice()).unwrap_or(&[]);
        let slot_obj = objs.iter().find(|o| o.slot as usize == self.slot);
        let mut emitted = false;
        if self.key_active_state {
            let state = match slot_obj {
                None => 0,
                Some(o) if is_spawned_star_obj(o) => 100 + o.action.clamp(0, 15),
                Some(o) => 1 + o.action.clamp(0, 15),
            };
            cx.put(0, state);
            emitted = true;
        }
        if let Some(bin) = self.key_red_star_dist_bin
            && bin.is_finite()
            && bin > 0.0
        {
            let star = slot_obj
                .filter(|o| is_spawned_star_obj(o))
                .or_else(|| objs.iter().find(|o| o.bhv_name() == "bhvStarSpawnCoordinates"))
                .or_else(|| {
                    objs.iter()
                        .filter(|o| is_spawned_star_obj(o))
                        .min_by(|a, b| dist(st.pos, a.pos).total_cmp(&dist(st.pos, b.pos)))
                });
            let d_bin = match star {
                Some(o) => ((dist(st.pos, o.pos) / bin).floor() as i32).clamp(0, 64),
                None => -1,
            };
            cx.put(1, d_bin);
            emitted = true;
        }
        if emitted {
            cx.all_children();
        }
    }
}

#[cfg(test)]
mod obj_slot_lens_tests {
    use crate::objective::Tree;
    use crate::testutil::{obj, st, with_objects};

    #[test]
    fn obj_slot_lens_separates_active_vs_freed_slot_and_zero_bloats_below_min_red_coins() {
        let json = r#"{
            "kind": "Root",
            "params": { "grid_log2": 10 },
            "children": [
                {
                    "kind": "ObjSlotLens",
                    "name": "TTMSlot60",
                    "params": {
                        "level": 36,
                        "area": 1,
                        "slot": 60,
                        "min_red_coins": 6,
                        "key_active_state": true,
                        "key_red_star_dist_bin": 500.0
                    }
                }
            ]
        }"#;
        let tree = Tree::load(json).unwrap();
        assert!(tree.objects, "ObjSlotLens must request object scanning");

        let mut bobomb = obj("bhvBobomb", 60, [-1603.0, -1657.0, -2716.0]);
        bobomb.action = 2; // BOBOMB_ACT_CHASE_MARIO

        // red_coins < 6 -> emits nothing (zero bloat).
        let mut s_early = with_objects(st([-1600.0, -1650.0, -2700.0], 0.0, 36, 1, 76), vec![bobomb.clone()]);
        s_early.red_coins = 5;
        assert!(
            !tree.key(&s_early).iter().any(|e| e.0 == 1),
            "ObjSlotLens must stay silent below min_red_coins=6"
        );

        // red_coins >= 6 with active Bob-omb in slot 60 vs freed slot 60 -> distinct buckets!
        let mut s_active = s_early.clone();
        s_active.red_coins = 6;
        let mut s_freed = with_objects(st([-1600.0, -1650.0, -2700.0], 0.0, 36, 1, 76), vec![]);
        s_freed.red_coins = 6;

        let k_active = tree.key(&s_active);
        let k_freed = tree.key(&s_freed);
        assert_eq!(k_active.iter().find(|e| e.0 == 1 && e.1 == 0).map(|e| e.2), Some(3));
        assert_eq!(k_freed.iter().find(|e| e.0 == 1 && e.1 == 0).map(|e| e.2), Some(0));
        assert_ne!(k_active, k_freed, "active vs freed slot 60 must occupy distinct buckets");

        // Star reallocated into slot 60 (teleport ~1,900u closer) vs distant non-teleported star -> distinct!
        let mut star_close = obj("bhvStarSpawnCoordinates", 60, [-1603.0, -1657.0, -2716.0]);
        star_close.interact_type = obrrt_core::layout::INTERACT_STAR_OR_KEY;
        star_close.action = 1;
        let mut star_far = obj("bhvStarSpawnCoordinates", 95, [-3250.0, -2500.0, -3700.0]);
        star_far.interact_type = obrrt_core::layout::INTERACT_STAR_OR_KEY;
        star_far.action = 1;

        let mut s_tp = with_objects(st([-1600.0, -1650.0, -2700.0], 0.0, 36, 1, 76), vec![star_close]);
        s_tp.red_coins = 8;
        let mut s_notp = with_objects(st([-1600.0, -1650.0, -2700.0], 0.0, 36, 1, 76), vec![bobomb, star_far]);
        s_notp.red_coins = 8;

        let k_tp = tree.key(&s_tp);
        let k_notp = tree.key(&s_notp);
        assert_eq!(k_tp.iter().find(|e| e.0 == 1 && e.1 == 0).map(|e| e.2), Some(101));
        assert_eq!(k_tp.iter().find(|e| e.0 == 1 && e.1 == 1).map(|e| e.2), Some(0));
        assert_eq!(k_notp.iter().find(|e| e.0 == 1 && e.1 == 0).map(|e| e.2), Some(3));
        assert!(k_notp.iter().find(|e| e.0 == 1 && e.1 == 1).map(|e| e.2).unwrap() >= 4);
        assert_ne!(k_tp, k_notp, "slot-teleported star must stay in distinct bucket from non-teleported star");
    }
}

fn default_pendulum_level() -> u16 {
    14
}
fn default_pendulum_area() -> u8 {
    1
}
fn default_pendulum_max_dist() -> f32 {
    1500.0
}

/// TTC pendulum swing-accel Lens (`bhvTTCPendulum`, `oTTCPendulumAngleAccel` at
/// `0x100`, ttc_pendulum.inc.c; exposed packed in `Obj::value`, see `core/src/read.rs`).
///
/// The 2026 TTC ILs all open by diving onto a pendulum (`obj[11]`) whose random
/// swing accel drew `42.0` (fast) instead of `13.0` (slow). This lens keys that
/// loaded object outcome only (route-independent; no seeds, no grids):
/// - `accel` = `1` slow (`< 27.5`), `2` fast (`>= 27.5`).
/// - `launch` (only with `launch_step`): the tier of the **predicted launch frame**
///   ([`pendulum_launch_timer`]), i.e. the pendulum `oTimer` at which the bob has swung back
///   to `roll <= reflect_roll` on its first return swing. Measured on the US WR and the four
///   2026 ILs (8/8): the pedro-spot BLJ ladder must launch exactly then, because the bob is the
///   reflector that turns the `fv -630` launch into the `+598` ascent
///   (`launch = 118 + delay1 + delay2` when the swings draw `42.0` then `13.0`). The accel
///   alone (the old 2 values) cannot tell a `launch 118` seed from a `launch 126` one.
///
/// Silent (zero bloat) outside `level`/`area` (default TTC `L14 A1`), when no
/// pendulum (or the `slot` one) is within `max_dist` (default `1500u`) of
/// Mario, when `st.coins > max_coins` (if set), or when the pendulum is stopped
/// (`accel == 0`, `TTC_SPEED_STOPPED`). The `launch` field is silent outside the pendulum
/// `oTimer` window `launch_min_timer..=launch_max_timer` (the opening only; later swings never key).
#[derive(Debug, Clone, Deserialize)]
pub struct TTCPendulumAccel {
    #[serde(default = "default_pendulum_level")]
    pub level: u16,
    #[serde(default = "default_pendulum_area")]
    pub area: u8,
    #[serde(default = "default_pendulum_max_dist")]
    pub max_dist: f32,
    /// Restrict to one object-pool slot (e.g. `11`); otherwise the nearest pendulum.
    #[serde(default)]
    pub slot: Option<u16>,
    /// Silent once `st.coins > max_coins` (e.g. `0`: opening only, before the first coin;
    /// keeps the lens off mid-level pendulum passes that graze `max_dist`).
    #[serde(default)]
    pub max_coins: Option<i16>,
    /// Gate the entire lens (including children) to the launch timer window.
    /// Leave false for acceleration tracking across multiple swings.
    #[serde(default)]
    pub opening_only: bool,
    /// Frames per `launch` tier (e.g. `1`). Unset: no `launch` field (the v86 2-value lens).
    #[serde(default)]
    pub launch_step: Option<u8>,
    /// Launch `oTimer` of tier 0 (default `116`: anything at or below it is one tier).
    #[serde(default = "default_pendulum_launch_base")]
    pub launch_base: i32,
    /// Last tier; later launches clamp to it (default `8` => at most 9 values).
    #[serde(default = "default_pendulum_launch_max_tier")]
    pub launch_max_tier: u8,
    /// The bob reflects the launch once its roll is back to this (default `4600`; measured `4573`).
    #[serde(default = "default_pendulum_reflect_roll")]
    pub reflect_roll: f32,
    /// The `launch` field is silent once the pendulum's `oTimer` exceeds this (default `140`).
    #[serde(default = "default_pendulum_launch_max_timer")]
    pub launch_max_timer: i32,
    /// ... and before this (default `64`, the first redraw): the spawn swing is the same for
    /// every state (`13.0` from roll `6500`), so it carries no information.
    #[serde(default = "default_pendulum_launch_min_timer")]
    pub launch_min_timer: i32,
}

fn default_pendulum_launch_min_timer() -> i32 {
    64
}

fn default_pendulum_launch_base() -> i32 {
    116
}
fn default_pendulum_launch_max_tier() -> u8 {
    8
}
fn default_pendulum_reflect_roll() -> f32 {
    4600.0
}
fn default_pendulum_launch_max_timer() -> i32 {
    140
}

/// Unpack `Obj::value` of a `bhvTTCPendulum` (`core/src/read.rs`): `(accel, delay, vel)`.
pub fn pendulum_unpack(value: i32) -> (f32, i32, f32) {
    let mag = value.abs();
    let accel = (mag % 100) as f32;
    let n = (mag / 10_000) as f32;
    (accel, (mag / 100) % 100, if value < 0 { -n * accel } else { n * accel })
}

/// Frames until a TTC pendulum has swung back to `angle <= reflect` on a descending positive
/// swing, by stepping `bhv_ttc_pendulum_update` (ttc_pendulum.inc.c) exactly: a pending
/// `delay` burns one frame each; otherwise the bob accelerates towards `angle == 0`, and
/// whenever its velocity returns to exactly `0` (an extreme) the game redraws accel and delay.
/// A redraw that has not happened yet is unknowable, so it is assumed to be the outcome the
/// opening needs (`42.0`/no delay at the negative extreme, `13.0`/no delay at the positive one)
/// and the result is flagged inexact. `None` if stopped or not reached within 400 frames.
pub fn pendulum_launch_eta(angle: f32, vel: f32, accel: f32, delay: i32, reflect: f32) -> Option<(i32, bool)> {
    if accel <= 0.0 {
        return None;
    }
    let (mut a, mut v, mut acc, mut d, mut exact) = (angle, vel, accel, delay, true);
    for k in 0..400 {
        if a > 0.0 && v < 0.0 && a <= reflect {
            return Some((k, exact));
        }
        if d != 0 {
            d -= 1;
            continue;
        }
        v += if a > 0.0 { -acc } else { acc };
        if v == 0.0 {
            acc = if a > 0.0 { 13.0 } else { 42.0 };
            exact = false;
        }
        a += v;
    }
    None
}

/// The pendulum `oTimer` at which the pedro-spot BLJ ladder can launch (see [`TTCPendulumAccel`]).
pub fn pendulum_launch_timer(timer: i32, roll: i32, value: i32, reflect: f32) -> Option<(i32, bool)> {
    let (accel, delay, vel) = pendulum_unpack(value);
    pendulum_launch_eta(roll as f32, vel, accel, delay, reflect).map(|(k, exact)| (timer + k, exact))
}

impl Objective for TTCPendulumAccel {
    fn fields(&self) -> &[&'static str] {
        if self.launch_step.is_some() { &["accel", "launch"] } else { &["accel"] }
    }

    fn needs_objects(&self) -> bool {
        true
    }

    fn eval(&self, st: &St, cx: &mut Cx) {
        if st.level != self.level || st.area != self.area || self.max_coins.is_some_and(|m| st.coins > m) {
            return;
        }
        let Some(bhv) = bhv_addr("bhvTTCPendulum") else {
            return;
        };
        let objs = st.objects.as_deref().map(|v| v.as_slice()).unwrap_or(&[]);
        let Some(p) = objs
            .iter()
            .filter(|o| o.bhv == bhv && self.slot.is_none_or(|s| o.slot == s))
            .filter(|o| dist(st.pos, o.pos) <= self.max_dist)
            .min_by(|a, b| dist(st.pos, a.pos).total_cmp(&dist(st.pos, b.pos)))
        else {
            return;
        };
        let in_window = (self.launch_min_timer..=self.launch_max_timer).contains(&p.timer);
        if self.opening_only && !in_window {
            return;
        }
        let accel = p.value.abs() % 100;
        if accel == 0 {
            return;
        }
        cx.put(0, if accel >= 28 { 2 } else { 1 });
        if let Some(step) = self.launch_step
            && in_window
            && let Some((launch, _)) = pendulum_launch_timer(p.timer, p.pitch_roll[1], p.value, self.reflect_roll)
        {
            let tier = (launch - self.launch_base).max(0) / i32::from(step.max(1));
            cx.put(1, tier.min(i32::from(self.launch_max_tier)));
        }
        cx.all_children();
    }
}

#[cfg(test)]
mod ttc_pendulum_accel_tests {
    use crate::objective::Tree;
    use crate::testutil::{obj, st, with_objects};

    #[test]
    fn ttc_pendulum_accel_splits_slow_vs_fast_and_is_silent_far_or_outside_ttc() {
        let json = r#"{
            "kind": "Root",
            "params": { "grid_log2": 10 },
            "children": [
                { "kind": "TTCPendulumAccel", "name": "TTCPendulumOpening",
                  "params": { "level": 14, "area": 1, "max_dist": 1500.0 } }
            ]
        }"#;
        let tree = Tree::load(json).unwrap();
        assert!(tree.objects, "TTCPendulumAccel must request object scanning");
        let lens = |s: &obrrt_core::St| tree.key(s).iter().find(|e| e.0 == 1 && e.1 == 0).map(|e| e.2);

        let pend = |accel: i32| {
            let mut o = obj("bhvTTCPendulum", 11, [1200.0, -4000.0, 0.0]);
            o.value = accel;
            o
        };
        let near = [1000.0, -4000.0, 300.0];
        let slow = with_objects(st(near, 0.0, 14, 1, 0), vec![pend(13)]);
        let fast = with_objects(st(near, 0.0, 14, 1, 0), vec![pend(42)]);
        assert_eq!(lens(&slow), Some(1));
        assert_eq!(lens(&fast), Some(2));
        assert_ne!(tree.key(&slow), tree.key(&fast), "13.0 vs 42.0 draws must split cells");

        // Silent: far away, stopped, no pendulum, or outside TTC.
        let far = with_objects(st([1200.0, -4000.0, 3000.0], 0.0, 14, 1, 0), vec![pend(42)]);
        assert_eq!(lens(&far), None);
        assert_eq!(lens(&with_objects(st(near, 0.0, 14, 1, 0), vec![pend(0)])), None);
        assert_eq!(lens(&with_objects(st(near, 0.0, 14, 1, 0), vec![])), None);
        assert_eq!(lens(&with_objects(st(near, 0.0, 6, 2, 0), vec![pend(42)])), None);

        // max_coins gate: silent after the first coin (opening only).
        let gated = Tree::load(&json.replace(r#""max_dist": 1500.0"#, r#""max_dist": 1500.0, "max_coins": 0"#)).unwrap();
        let glens = |s: &obrrt_core::St| gated.key(s).iter().find(|e| e.0 == 1 && e.1 == 0).map(|e| e.2);
        assert_eq!(glens(&fast), Some(2));
        let mut fast_coins = fast.clone();
        fast_coins.coins = 1;
        assert_eq!(glens(&fast_coins), None);
    }

    /// `Obj::value` as `core/src/read.rs` packs it.
    fn pack(accel: i32, delay: i32, n: i32) -> i32 {
        let mag = accel + 100 * delay + 10_000 * n.abs();
        if n < 0 { -mag } else { mag }
    }

    #[test]
    fn ttc_pendulum_launch_timer_matches_the_us_wr_and_the_2026_ils() {
        use super::{pendulum_launch_timer, pendulum_unpack};
        assert_eq!(pendulum_unpack(pack(42, 6, 0)), (42.0, 6, 0.0));
        assert_eq!(pendulum_unpack(pack(13, 0, -18)), (13.0, 0, -234.0));
        assert_eq!(pendulum_unpack(pack(42, 0, 7)), (42.0, 0, 294.0));
        assert_eq!(pendulum_unpack(13), (13.0, 0, 0.0), "the pre-v136 plain accel still decodes");

        // Live US WASM reads of obj[11] right after its return-swing redraw (roll 6796, vel 0), and the
        // oTimer of the last frame on the pedro spot (= launch) in the same replay:
        //   WR TTC:S4 f122,178 oTimer 100 13.0/delay 8 -> 126 | WR TTC:S1 13.0/delay 7 -> 125
        //   WR TTC:S2, S5 oTimer 106 13.0/delay 0 -> 124      | all four 2026 ILs oTimer 100 13.0/delay 5 -> 123
        assert_eq!(pendulum_launch_timer(100, 6796, pack(13, 8, 0), 4600.0), Some((126, true)));
        assert_eq!(pendulum_launch_timer(100, 6796, pack(13, 7, 0), 4600.0), Some((125, true)));
        assert_eq!(pendulum_launch_timer(106, 6796, pack(13, 0, 0), 4600.0), Some((124, true)));
        assert_eq!(pendulum_launch_timer(100, 6796, pack(13, 5, 0), 4600.0), Some((123, true)));
        // Mid return swing (WR TTC:S5 oTimer 123: roll 4807, vel -221 = -17 * 13): one frame to go.
        assert_eq!(pendulum_launch_timer(123, 4807, pack(13, 0, -17), 4600.0), Some((124, true)));
        assert_eq!(pendulum_launch_timer(124, 4573, pack(13, 0, -18), 4600.0), Some((124, true)));
        // The unexplored fast outcomes: 13.0/no delay launches at 118, a 42.0 return swing at 110 + delay.
        assert_eq!(pendulum_launch_timer(100, 6796, pack(13, 0, 0), 4600.0), Some((118, true)));
        assert_eq!(pendulum_launch_timer(100, 6796, pack(42, 0, 0), 4600.0), Some((110, true)));
        assert_eq!(pendulum_launch_timer(100, 6796, pack(42, 8, 0), 4600.0), Some((118, true)));
        // Before the return-swing redraw the prediction assumes 13.0/no delay and says so:
        // WR TTC:S4 oTimer 64 (first redraw: roll -6812, 42.0/delay 0) and TTC:S5 (42.0/delay 6).
        assert_eq!(pendulum_launch_timer(64, -6812, pack(42, 0, 0), 4600.0), Some((118, false)));
        assert_eq!(pendulum_launch_timer(64, -6812, pack(42, 6, 0), 4600.0), Some((124, false)));
        // The spawn swing (oTimer 1: roll 6487, vel -13) is already a descending positive swing, but it is
        // far above `reflect_roll`: it must predict the *first* pass, which is before the opening (oTimer 17).
        assert_eq!(pendulum_launch_timer(1, 6487, pack(13, 0, -1), 4600.0), Some((17, true)));
        assert_eq!(pendulum_launch_timer(0, 0, 0, 4600.0), None, "stopped clock");
    }

    #[test]
    fn opening_only_gates_both_fields_at_the_selected_bobs_timer_bounds() {
        let tree = Tree::load(r#"{
            "kind": "Root", "params": { "grid_log2": 10 },
            "children": [
                { "kind": "TTCPendulumAccel", "params": {
                    "slot": 11, "max_dist": 850, "max_coins": 0, "opening_only": true,
                    "launch_min_timer": 64, "launch_max_timer": 130, "launch_step": 2
                } }
            ]
        }"#).unwrap();
        let fields = |timer, distance, coins| {
            let mut other = obj("bhvTTCPendulum", 10, [0.0; 3]);
            other.timer = 100;
            other.value = 42;
            let mut bob = obj("bhvTTCPendulum", 11, [distance, 0.0, 0.0]);
            bob.timer = timer;
            bob.value = pack(13, 0, 0);
            bob.pitch_roll = [0, 6796];
            let mut s = with_objects(st([0.0; 3], 0.0, 14, 1, 0), vec![other, bob]);
            s.coins = coins;
            tree.key(&s).iter().filter(|e| e.0 == 1).count()
        };
        for t in [40, 63, 131, 200] {
            assert_eq!(fields(t, 700.0, 0), 0);
        }
        for t in [64, 100, 130] {
            assert_eq!(fields(t, 850.0, 0), 2);
        }
        assert_eq!(fields(100, 851.0, 0), 0);
        assert_eq!(fields(100, 700.0, 1), 0);
    }

    #[test]
    fn ttc_pendulum_launch_field_tiers_the_opening_and_then_goes_silent() {
        let json = r#"{
            "kind": "Root",
            "params": { "grid_log2": 10 },
            "children": [
                { "kind": "TTCPendulumAccel", "name": "TTCPendulumOpening",
                  "params": { "level": 14, "area": 1, "max_dist": 1500.0, "slot": 11, "launch_step": 1 } }
            ]
        }"#;
        let tree = Tree::load(json).unwrap();
        let field = |s: &obrrt_core::St, f: u8| tree.key(s).iter().find(|e| e.0 == 1 && e.1 == f).map(|e| e.2);
        let near = [1000.0, -4000.0, 300.0];
        let at = |timer: i32, roll: i32, value: i32| {
            let mut o = obj("bhvTTCPendulum", 11, [1200.0, -4000.0, 0.0]);
            (o.timer, o.pitch_roll, o.value) = (timer, [0, roll], value);
            with_objects(st(near, 0.0, 14, 1, 0), vec![o])
        };
        // launch_base 116, step 1, max tier 8: IL 123 -> 7, WR 124/125/126 -> 8 (clamped), 118 -> 2.
        assert_eq!(field(&at(100, 6796, pack(13, 5, 0)), 1), Some(7));
        assert_eq!(field(&at(106, 6796, pack(13, 0, 0)), 1), Some(8));
        assert_eq!(field(&at(100, 6796, pack(13, 8, 0)), 1), Some(8));
        assert_eq!(field(&at(100, 6796, pack(13, 0, 0)), 1), Some(2));
        assert_eq!(field(&at(100, 6796, pack(42, 0, 0)), 1), Some(0));
        // The tier is constant along one swing (it is the launch frame, not a countdown).
        assert_eq!(field(&at(110, 6081, pack(13, 0, -10)), 1), Some(2));
        assert_eq!(field(&at(100, 6796, pack(13, 0, 0)), 0), Some(1), "accel field unchanged");
        // Past `launch_max_timer` only the accel field is left; a slow first swing clamps.
        assert_eq!(field(&at(141, 6796, pack(13, 0, 0)), 1), None);
        assert_eq!(field(&at(141, 6796, pack(13, 0, 0)), 0), Some(1));
        assert_eq!(field(&at(64, -6812, pack(13, 0, 0)), 1), Some(8));
        assert_eq!(field(&at(64, -6812, pack(42, 0, 0)), 1), Some(2), "42.0/no delay first redraw: 118 if 13.0/0 follows");
        // The spawn swing (before the first redraw at oTimer 64) is the same for every state: silent.
        assert_eq!(field(&at(1, 6487, pack(13, 0, -1)), 1), None);
        assert_eq!(field(&at(63, -6812, pack(13, 0, -1)), 1), None);
        // Without `launch_step` the lens has the one v86 field.
        let plain = Tree::load(&json.replace(r#", "launch_step": 1"#, "")).unwrap();
        let s = at(100, 6796, pack(13, 5, 0));
        assert_eq!(plain.key(&s).iter().filter(|e| e.0 == 1).count(), 1);
    }
}

fn default_ascent_level() -> u16 {
    14
}
fn default_ascent_area() -> u8 {
    1
}
fn default_ascent_min_stars() -> i16 {
    117
}
fn default_ascent_star_course() -> i16 {
    14
}
fn default_ascent_star_index() -> u8 {
    4
}
fn default_ascent_min_y() -> f32 {
    -2500.0
}
fn default_ascent_max_y() -> f32 {
    1800.0
}
fn default_ascent_max_dist() -> f32 {
    3000.0
}
fn default_ascent_breaks() -> [f32; 3] {
    [-1400.0, -300.0, 700.0]
}

/// v100 `TTCAscentCog`: route-independent outcome Lens for the final TTC
/// `S5` ascent (`V097`) after the hyperspeed BLJ launch.
///
/// Motivated by the v93/v98 `V097 TTC:S5` runs: five clean searches tied
/// `+0f` with no RNG bloat because no Lens differentiated the ascent, where
/// the 2026 ILs are 1–2f faster by threading the `bhvTTC2DRotator` /
/// `bhvTTCCog` phase. This Lens keys only loaded-object outcomes and Mario's
/// climb state (no seeds, no spatial grids):
///
/// - `height` (4 tiers across `min_y..max_y`, `breaks` boundaries):
///   `< -1400`, `-1400..-300`, `-300..700`, `>= 700`.
/// - `cog` (2 tiers): `1` on a fast ascent (`vel.y >= 30 || |forward_vel| >= 60`)
///   or when the nearest loaded rotator/cog's facing is in an odd 4-sector;
///   `0` otherwise.
///
/// The emitted value is `height * 2 + cog` (`<= 8v`). Silent (zero bloat)
/// outside `level`/`area`, at `< min_stars` (unless TTC `S1..S4 + 100c` are
/// already set), once `S5` is owned, outside the vertical ascent band, and on
/// the ground (no vertical speed and `|forward_vel| < 60`).
#[derive(Debug, Clone, Deserialize)]
pub struct TTCAscentCog {
    #[serde(default = "default_ascent_level")]
    pub level: u16,
    #[serde(default = "default_ascent_area")]
    pub area: u8,
    #[serde(default = "default_ascent_min_stars")]
    pub min_stars: i16,
    /// Course/index (0-based) of the star whose ownership silences the Lens.
    #[serde(default = "default_ascent_star_course")]
    pub star_course: i16,
    #[serde(default = "default_ascent_star_index")]
    pub star_index: u8,
    #[serde(default = "default_ascent_min_y")]
    pub min_y: f32,
    #[serde(default = "default_ascent_max_y")]
    pub max_y: f32,
    #[serde(default = "default_ascent_max_dist")]
    pub max_dist: f32,
    /// The 3 height-tier boundaries (must be increasing inside `min_y..max_y`).
    #[serde(default = "default_ascent_breaks")]
    pub breaks: [f32; 3],
}

impl Objective for TTCAscentCog {
    fn fields(&self) -> &[&'static str] {
        &["ascent"]
    }

    fn needs_objects(&self) -> bool {
        true
    }

    fn eval(&self, st: &St, cx: &mut Cx) {
        if st.level != self.level || st.area != self.area {
            return;
        }
        if st.has_star(self.star_course, self.star_index) {
            return;
        }
        let ttc_bits = st
            .course_stars
            .get(self.star_course as usize - 1)
            .copied()
            .unwrap_or(0);
        // S1..S4 + 100c already banked: this is the S5 visit even before 117★.
        let s5_visit = (ttc_bits & 0x4F) == 0x4F;
        if st.stars < self.min_stars && !s5_visit {
            return;
        }
        let y = st.pos[1];
        if y < self.min_y || y > self.max_y {
            return;
        }
        let fast = st.vel[1] >= 30.0 || st.forward_vel.abs() >= 60.0;
        // Ground/pendulum opening: no vertical motion and no hyperspeed.
        if !fast && st.vel[1].abs() < 1.0 {
            return;
        }
        let height = self.breaks.iter().filter(|b| y >= **b).count() as i32;
        let cog_hi = st
            .objects
            .as_deref()
            .map(|v| v.as_slice())
            .unwrap_or(&[])
            .iter()
            .filter(|o| {
                Some(o.bhv) == bhv_addr("bhvTTC2DRotator") || Some(o.bhv) == bhv_addr("bhvTTCCog")
            })
            .filter(|o| dist(st.pos, o.pos) <= self.max_dist)
            .min_by(|a, b| dist(st.pos, a.pos).total_cmp(&dist(st.pos, b.pos)))
            .is_some_and(|o| ((o.yaw as u32 >> 14) & 1) == 1);
        let cog = i32::from(fast || cog_hi);
        cx.put(0, height * 2 + cog);
        cx.all_children();
    }
}

#[cfg(test)]
mod ttc_ascent_cog_tests {
    use crate::objective::Tree;
    use crate::testutil::{obj, st, with_objects};

    fn tree() -> Tree {
        Tree::load(
            r#"{
                "kind": "Root",
                "params": { "grid_log2": 10 },
                "children": [
                    { "kind": "TTCAscentCog", "name": "TTCAscent",
                      "params": { "level": 14, "area": 1, "min_stars": 117,
                                  "min_y": -2500.0, "max_y": 1800.0, "max_dist": 3000.0 } }
                ]
            }"#,
        )
        .unwrap()
    }

    fn lens(t: &Tree, s: &obrrt_core::St) -> Option<i32> {
        t.key(s).iter().find(|e| e.0 == 1 && e.1 == 0).map(|e| e.2)
    }

    /// A V097-ish ascent state: 117★, S5 not owned, inside L14A1.
    fn ascent(y: f32, fv: f32, vy: f32) -> obrrt_core::St {
        let mut s = st([1000.0, y, 0.0], fv, 14, 1, 0);
        s.stars = 117;
        s.vel[1] = vy;
        s
    }

    #[test]
    fn ttc_ascent_cog_is_8v_and_responsive_to_climb_and_cog() {
        let t = tree();
        assert!(t.objects, "TTCAscentCog must request object scanning");

        // Climb: 4 height tiers, all values <= 8.
        let ys = [-2400.0, -2000.0, -1000.0, 0.0, 1000.0, 1700.0];
        let vals: Vec<i32> = ys.iter().map(|&y| lens(&t, &ascent(y, 0.0, 40.0)).unwrap()).collect();
        assert_eq!(vals, vec![1, 1, 3, 5, 7, 7]);
        assert!(vals.iter().all(|&v| (0..8).contains(&v)));

        // Cog outcome: slow vertical motion (not "fast") keys the rotator sector.
        let cog = |angle: i32| {
            let mut o = obj("bhvTTC2DRotator", 53, [1000.0, -1000.0, 0.0]);
            o.yaw = angle;
            o
        };
        let slow_even = with_objects(ascent(-1000.0, 10.0, 5.0), vec![cog(0x0000)]);
        let slow_odd = with_objects(ascent(-1000.0, 10.0, 5.0), vec![cog(0x4000)]);
        assert_eq!(lens(&t, &slow_even), Some(2));
        assert_eq!(lens(&t, &slow_odd), Some(3));
        assert_ne!(lens(&t, &slow_even), lens(&t, &slow_odd), "cog phase must split cells");

        // Fast ascent overrides the cog tier to 1.
        let fast = with_objects(ascent(-1000.0, 300.0, 5.0), vec![cog(0x0000)]);
        assert_eq!(lens(&t, &fast), Some(3));

        // Full sweep stays <= 8 values.
        let mut seen = std::collections::HashSet::new();
        for y in (-2500..1800).step_by(50).map(|y| y as f32) {
            for &(fv, vy) in &[(0.0f32, 40.0f32), (10.0, 5.0), (300.0, 0.0)] {
                for angle in [0x0000, 0x4000] {
                    let mut o = obj("bhvTTCCog", 7, [1000.0, y, 0.0]);
                    o.yaw = angle;
                    let s = with_objects(ascent(y, fv, vy), vec![o]);
                    if let Some(v) = lens(&t, &s) {
                        assert!((0..8).contains(&v), "value {v} out of the 8v budget");
                        seen.insert(v);
                    }
                }
            }
        }
        assert!(seen.len() <= 8);
    }

    #[test]
    fn ttc_ascent_cog_is_silent_off_scope() {
        let t = tree();
        let base = ascent(-1000.0, 300.0, 40.0);
        assert!(lens(&t, &base).is_some());

        // Outside L14A1.
        let mut other = base.clone();
        other.level = 6;
        other.area = 2;
        assert_eq!(lens(&t, &other), None);
        // Too few stars (TTC S1..S4 + 100c not banked either).
        let mut few = base.clone();
        few.stars = 116;
        assert_eq!(lens(&t, &few), None);
        // S5 already owned: silent after the star grab.
        let mut owned = base.clone();
        owned.course_stars[13] |= 0x10;
        assert_eq!(lens(&t, &owned), None);
        // Outside the ascent vertical band (ground / pendulum opening / above).
        assert_eq!(lens(&t, &ascent(-2600.0, 300.0, 40.0)), None);
        assert_eq!(lens(&t, &ascent(1900.0, 300.0, 40.0)), None);
        // Ground: no vertical speed, no hyperspeed.
        assert_eq!(lens(&t, &ascent(-1000.0, 10.0, 0.0)), None);

        // The S1..S4 + 100c fallback activates the S5 visit below 117★.
        let mut prep = ascent(-1000.0, 300.0, 40.0);
        prep.stars = 100;
        prep.course_stars[13] = 0x4F;
        assert!(lens(&t, &prep).is_some());
        prep.course_stars[13] = 0x4E; // 100c missing
        assert_eq!(lens(&t, &prep), None);
    }
}

// ---------------------------------------------------------------------------
// v90 stitching lenses: HubDustLane (RNG-call-offset lane) + BBHStairAndBalcony
// ---------------------------------------------------------------------------

const ACT_WALKING_L: u32 = 0x0400_0440;
const ACT_BRAKING_L: u32 = 0x0400_0445;
const ACT_DIVE_SLIDE_L: u32 = 0x0088_0456;
const ACT_CROUCH_SLIDE_L: u32 = 0x0480_8459;
const ACT_JUMP_LAND_L: u32 = 0x0400_0470;
const ACT_FREEFALL_LAND_L: u32 = 0x0400_0471;
const ACT_LONG_JUMP_LAND_L: u32 = 0x0000_0479;
const ACT_GROUND_POUND_LAND_L: u32 = 0x0080_023C;

/// True while Mario is in an action that spawns dust (`spawn_dust_particles`/
/// `MARIO_DUST`, each puff burns RNG): braking skid, crouch/dive slide, jump /
/// freefall / long-jump / ground-pound landings, or fast walking (`fv >= 16`).
pub fn is_dust_action(st: &St) -> bool {
    matches!(
        st.action,
        ACT_BRAKING_L
            | ACT_CROUCH_SLIDE_L
            | ACT_DIVE_SLIDE_L
            | ACT_JUMP_LAND_L
            | ACT_FREEFALL_LAND_L
            | ACT_LONG_JUMP_LAND_L
            | ACT_GROUND_POUND_LAND_L
    ) || (st.action == ACT_WALKING_L && st.forward_vel >= 16.0)
}

/// Hard cap on `HubDustLane.rng_buckets` (`8` buckets x `2` dust states = `16v`).
pub const HUB_DUST_LANE_MAX_BUCKETS: u32 = 8;

fn default_hub_rng_buckets() -> u32 {
    8
}
fn default_hub_call_span() -> u32 {
    4
}
fn default_true() -> bool {
    true
}

/// `HubDustLane`: RNG-call-offset / dust-activity lane for hub stitching.
///
/// When dialing an exact downstream entry RNG (`0xba8d` in the `L26` BBH
/// courtyard, `0x8e54`/`0x3f3e` in `L6A2`), the archive otherwise keeps only the
/// fastest 0-dust hub walk per spatial cell and throws away the slower walks
/// that burned the needed `+N` calls. This lens keeps them apart:
/// - `rng`: `(cycle_index(gRandomSeed16) / call_span) % rng_buckets` — the
///   position on the RNG cycle, so walks `call_span..rng_buckets*call_span`
///   calls apart land in different cells (route-independent: no target seeds);
/// - `dust`: `1` while in a dust-generating action (`track_dust`, see
///   [`is_dust_action`]), else `0`.
///
/// 100% silent outside `(level, area)`, outside `radius` of `center`, or
/// outside `min_stars..=max_stars`. Zero spatial grid; `rng_buckets <= 8`
/// (enforced by [`HubDustLane::checked`]) so the lens is `<= 16v`.
#[derive(Debug, Clone, Deserialize)]
pub struct HubDustLane {
    pub level: u16,
    #[serde(default = "default_pendulum_area")]
    pub area: u8,
    #[serde(default)]
    pub center: Option<[f32; 3]>,
    #[serde(default)]
    pub radius: Option<f32>,
    #[serde(default)]
    pub min_stars: Option<i16>,
    #[serde(default)]
    pub max_stars: Option<i16>,
    #[serde(default = "default_hub_rng_buckets")]
    pub rng_buckets: u32,
    /// RNG calls per bucket (default `4`).
    #[serde(default = "default_hub_call_span")]
    pub call_span: u32,
    #[serde(default = "default_true")]
    pub track_dust: bool,
    /// Optional object gate: active only while an object with one of these
    /// behaviours (e.g. `bhvBooCage`, the released courtyard cage) is within
    /// `near_radius` of Mario. Keeps the lane to the pre-entry window, so the
    /// `rng_buckets * call_span` wrap cannot recur inside one spatial cell
    /// (audit loops) during the long hub walk.
    #[serde(default)]
    pub near_bhv: Option<Vec<String>>,
    #[serde(default = "default_hub_near_radius")]
    pub near_radius: f32,
}

fn default_hub_near_radius() -> f32 {
    800.0
}

impl HubDustLane {
    /// Rejects `rng_buckets` outside `1..=8` and `call_span == 0` (zero-bloat guardrail).
    pub fn checked(self) -> anyhow::Result<Self> {
        if self.rng_buckets == 0 || self.rng_buckets > HUB_DUST_LANE_MAX_BUCKETS {
            anyhow::bail!(
                "HubDustLane: rng_buckets {} must be 1..={HUB_DUST_LANE_MAX_BUCKETS} (<= 16v with the dust bit)",
                self.rng_buckets
            );
        }
        if self.call_span == 0 {
            anyhow::bail!("HubDustLane: call_span must be >= 1");
        }
        Ok(self)
    }

    fn active(&self, st: &St) -> bool {
        if st.level != self.level || st.area != self.area {
            return false;
        }
        if self.min_stars.is_some_and(|m| st.stars < m) || self.max_stars.is_some_and(|m| st.stars > m) {
            return false;
        }
        if let (Some(c), Some(r)) = (self.center, self.radius)
            && dist(st.pos, c) > r
        {
            return false;
        }
        if let Some(names) = &self.near_bhv {
            let bhvs: Vec<u32> = names.iter().filter_map(|n| bhv_addr(n)).collect();
            let objs = st.objects.as_deref().map(|v| v.as_slice()).unwrap_or(&[]);
            if !objs.iter().any(|o| bhvs.contains(&o.bhv) && dist(st.pos, o.pos) <= self.near_radius) {
                return false;
            }
        }
        true
    }
}

impl Objective for HubDustLane {
    fn fields(&self) -> &[&'static str] {
        &["rng", "dust"]
    }

    fn needs_objects(&self) -> bool {
        self.near_bhv.is_some()
    }

    fn eval(&self, st: &St, cx: &mut Cx) {
        self.eval_with_targets(st, cx, obrrt_core::rng::runtime_rng_targets());
    }
}

impl HubDustLane {
    /// [`Objective::eval`] against an explicit runtime `--rng-targets` set. v102: with
    /// runtime targets the `rng` field becomes the monotone LFSR-distance tier
    /// (`0..=8`) instead of the cycle-offset bucket; legacy key otherwise.
    pub(crate) fn eval_with_targets(&self, st: &St, cx: &mut Cx, runtime_targets: &[u16]) {
        if !self.active(st) {
            return;
        }
        if let Some(tier) = super::lens::hub_ladder_tier(Some(self.level), st.rng_seed, runtime_targets) {
            cx.put(0, tier);
        } else {
            let idx = obrrt_core::rng::cycle_index(st.rng_seed).unwrap_or(st.rng_seed as u32);
            let buckets = self.rng_buckets.clamp(1, HUB_DUST_LANE_MAX_BUCKETS);
            cx.put(0, ((idx / self.call_span.max(1)) % buckets) as i32);
        }
        if self.track_dust {
            cx.put(1, is_dust_action(st) as i32);
        }
        cx.all_children();
    }
}

fn default_bbh_ghost_boos() -> Vec<String> {
    vec!["bhvGhostHuntBoo".into()]
}
fn default_bbh_level() -> u16 {
    4
}
fn default_bbh_2f_y() -> f32 {
    800.0
}
fn default_bbh_stairs_y() -> f32 {
    400.0
}

/// `BBHStairAndBalcony` v97 freeze tier actions (v99: action only, the v97
/// `y >= 100` height loophole matched a plain single JUMP).
const BBH_ACT_DOUBLE_JUMP: u32 = 0x0300_0881;
const BBH_ACT_AIR_HIT_WALL: u32 = 0x0000_08A7;
const BBH_ACT_WALL_KICK_AIR: u32 = 0x0300_0886;

/// `BBHStairAndBalcony`: `BBH:S1` (Go on a Ghost Hunt) stitch + 2F-climb lens.
///
/// - `boos_2f`: chasing ghost-hunt Boos already on the 2F floor (`y >= y_2f`),
///   capped `0..=2` (whether they snap to 2F before the BLJ shifts `V027`
///   entry RNG by `~+80` calls);
/// - `mario_tier`: `0` 1F (`y < y_stairs`), `1` stairs, `2` 2F balcony
///   (`y >= y_2f`; being up there during Big Boo's `32f` death flight saves `~23f`),
///   `3` (v97, only while `time_stop != 0`, the star-spawn freeze) launched below 2F:
///   `DOUBLE_JUMP` / `AIR_HIT_WALL` / `WALL_KICK_AIR` (the pre-freeze DJ climb,
///   `-5f..-13f`), split from a Mario frozen on the 1F floor (`0`). v99: a plain
///   single JUMP at `y >= 100` is no longer tier 3.
///
/// `<= 12v`, zero spatial grid. 100% silent outside `level`/`area` (default `L4A1`)
/// or once `BBH:1` (`star: [5, 1]`) is collected.
#[derive(Debug, Clone, Deserialize)]
pub struct BBHStairAndBalcony {
    #[serde(default = "default_bbh_level")]
    pub level: u16,
    #[serde(default = "default_pendulum_area")]
    pub area: u8,
    #[serde(default = "default_bbh_ghost_boos")]
    pub bhv: Vec<String>,
    #[serde(default = "default_bbh_2f_y")]
    pub y_2f: f32,
    #[serde(default = "default_bbh_stairs_y")]
    pub y_stairs: f32,
    /// `[course, star_index]` (1-based); silent once collected. Default `BBH:1`.
    #[serde(default = "default_bbh_star")]
    pub star: [i16; 2],
}

fn default_bbh_star() -> [i16; 2] {
    [5, 1]
}

impl Objective for BBHStairAndBalcony {
    fn fields(&self) -> &[&'static str] {
        &["boos_2f", "mario_tier"]
    }

    fn needs_objects(&self) -> bool {
        true
    }

    fn eval(&self, st: &St, cx: &mut Cx) {
        if st.level != self.level || st.area != self.area {
            return;
        }
        let [course, idx] = self.star;
        if st.has_star(course, (idx.max(1) - 1) as u8) {
            return;
        }
        let bhvs: Vec<u32> = self.bhv.iter().filter_map(|n| bhv_addr(n)).collect();
        let objs = st.objects.as_deref().map(|v| v.as_slice()).unwrap_or(&[]);
        let boos_2f = objs.iter().filter(|o| bhvs.contains(&o.bhv) && o.pos[1] >= self.y_2f).count().min(2);
        // v97: tier 3 = launched (pre-freeze DJ / wall kick) when the star-spawn
        // freeze (`time_stop != 0`) hits; only on freeze frames. v99: by action
        // only (the `y >= 100` loophole matched a single JUMP).
        let launched = matches!(st.action, BBH_ACT_DOUBLE_JUMP | BBH_ACT_AIR_HIT_WALL | BBH_ACT_WALL_KICK_AIR);
        let tier = if st.pos[1] >= self.y_2f {
            2
        } else if st.time_stop != 0 && launched {
            3
        } else if st.pos[1] >= self.y_stairs {
            1
        } else {
            0
        };
        cx.put(0, boos_2f as i32);
        cx.put(1, tier);
        cx.all_children();
    }
}

#[cfg(test)]
mod v90_stitch_lens_tests {
    use std::collections::HashSet;

    use crate::objective::Tree;
    use crate::testutil::{obj, st, with_objects};

    const HUB: &str = r#"{
        "kind": "Root",
        "params": { "grid_log2": 10 },
        "children": [
            { "kind": "HubDustLane", "name": "BBHCourtyardRngLane",
              "params": { "level": 26, "area": 1, "min_stars": 26, "max_stars": 31,
                          "rng_buckets": 8, "call_span": 4, "track_dust": true } }
        ]
    }"#;

    fn lane(tree: &Tree, s: &obrrt_core::St) -> Option<(i32, i32)> {
        let k = tree.key(s);
        let r = k.iter().find(|e| e.0 == 1 && e.1 == 0).map(|e| e.2)?;
        let d = k.iter().find(|e| e.0 == 1 && e.1 == 1).map(|e| e.2)?;
        Some((r, d))
    }

    fn seed_after(calls: u32) -> u16 {
        let mut s = 0u16;
        for _ in 0..calls {
            s = obrrt_core::rng::random_u16(s);
        }
        s
    }

    #[test]
    fn hub_dust_lane_splits_rng_offsets_and_dust_and_is_silent_elsewhere() {
        let tree = Tree::load(HUB).unwrap();
        let mut s = st([0.0, 0.0, -1000.0], 0.0, 26, 1, 0);
        s.stars = 28;
        s.action = 0x0400_0440; // walking slowly -> no dust
        s.rng_seed = seed_after(1000);
        let base = lane(&tree, &s).expect("active in L26A1 at 28 stars");
        assert_eq!(base.1, 0);

        // +4 calls (one call_span) -> next bucket; +32 calls wraps back.
        let mut s4 = s.clone();
        s4.rng_seed = seed_after(1004);
        assert_eq!(lane(&tree, &s4).unwrap().0, (base.0 + 1) % 8);
        let mut s32 = s.clone();
        s32.rng_seed = seed_after(1032);
        assert_eq!(lane(&tree, &s32).unwrap().0, base.0);

        // Dust actions: braking skid, crouch slide, fast walking.
        for (act, fv) in [(0x0400_0445u32, 10.0f32), (0x0480_8459, 20.0), (0x0400_0440, 20.0), (0x0080_023C, 0.0)] {
            let mut d = s.clone();
            d.action = act;
            d.forward_vel = fv;
            assert_eq!(lane(&tree, &d).unwrap().1, 1, "action {act:#x} must be a dust state");
        }

        // Silent: wrong level, wrong area, stars outside 26..=31.
        let mut out = s.clone();
        out.level = 6;
        assert_eq!(lane(&tree, &out), None);
        let mut out = s.clone();
        out.area = 2;
        assert_eq!(lane(&tree, &out), None);
        for stars in [25, 32, 70] {
            let mut out = s.clone();
            out.stars = stars;
            assert!(tree.key(&out).iter().all(|e| e.0 != 1), "silent at {stars} stars");
        }

        // <= 16 distinct values over many seeds x both dust states.
        let mut seen = HashSet::new();
        for c in 0..600u32 {
            let mut v = s.clone();
            v.rng_seed = seed_after(c);
            v.forward_vel = if c % 2 == 0 { 20.0 } else { 0.0 };
            seen.insert(lane(&tree, &v).unwrap());
        }
        assert!(seen.len() <= 16, "HubDustLane must stay <= 16v, got {}", seen.len());
        assert_eq!(seen.len(), 16);
    }

    #[test]
    fn hub_dust_lane_near_bhv_gate_limits_to_pre_entry_window() {
        let json = HUB.replace(r#""track_dust": true"#, r#""track_dust": true, "near_bhv": ["bhvBooCage"], "near_radius": 800.0"#);
        let tree = Tree::load(&json).unwrap();
        assert!(tree.objects, "near_bhv gate must request object scanning");
        let mut s = st([0.0, 0.0, 0.0], 20.0, 26, 1, 0);
        s.stars = 27;
        assert_eq!(lane(&tree, &s), None, "no cage loaded -> silent");
        let near = with_objects(s.clone(), vec![obj("bhvBooCage", 5, [300.0, 0.0, 300.0])]);
        assert!(lane(&tree, &near).is_some(), "cage within 800u -> active");
        let far = with_objects(s, vec![obj("bhvBooCage", 5, [3000.0, 0.0, 0.0])]);
        assert_eq!(lane(&tree, &far), None, "cage beyond 800u -> silent");
    }

    #[test]
    fn hub_dust_lane_rejects_wide_buckets() {
        let bad = HUB.replace(r#""rng_buckets": 8"#, r#""rng_buckets": 12"#);
        assert!(Tree::load(&bad).is_err(), "rng_buckets > 8 must be rejected (<= 16v)");
    }

    #[test]
    fn bbh_stair_and_balcony_counts_2f_boos_and_mario_tier() {
        let json = r#"{
            "kind": "Root",
            "params": { "grid_log2": 10 },
            "children": [
                { "kind": "BBHStairAndBalcony", "name": "BBHStairSnapAnd2F", "params": {} }
            ]
        }"#;
        let tree = Tree::load(json).unwrap();
        assert!(tree.objects);
        let get = |s: &obrrt_core::St| {
            let k = tree.key(s);
            Some((
                k.iter().find(|e| e.0 == 1 && e.1 == 0).map(|e| e.2)?,
                k.iter().find(|e| e.0 == 1 && e.1 == 1).map(|e| e.2)?,
            ))
        };
        let boo = |slot: u16, y: f32| obj("bhvGhostHuntBoo", slot, [0.0, y, 0.0]);
        let s1 = with_objects(st([0.0, 0.0, 0.0], 0.0, 4, 1, 0), vec![boo(1, 0.0), boo(2, 900.0)]);
        assert_eq!(get(&s1), Some((1, 0)));
        let mut stairs = s1.clone();
        stairs.pos[1] = 500.0;
        assert_eq!(get(&stairs), Some((1, 1)));
        let mut top = with_objects(st([0.0, 850.0, 0.0], 0.0, 4, 1, 0), vec![boo(1, 815.0), boo(2, 900.0), boo(3, 1000.0)]);
        assert_eq!(get(&top), Some((2, 2)), "boos capped at 2, Mario on 2F");

        let mut seen = HashSet::new();
        for y in [0.0f32, 500.0, 900.0] {
            for n in 0..4u16 {
                let objs = (0..n).map(|i| boo(i + 1, 900.0)).collect();
                seen.insert(get(&with_objects(st([0.0, y, 0.0], 0.0, 4, 1, 0), objs)).unwrap());
            }
        }
        assert!(seen.len() <= 9);

        // Silent after BBH:1 or outside L4A1.
        top.course_stars[4] |= 1;
        assert!(top.has_star(5, 0));
        assert_eq!(get(&top), None);
        assert_eq!(get(&with_objects(st([0.0, 850.0, 0.0], 0.0, 4, 2, 0), vec![boo(1, 900.0)])), None);
        assert_eq!(get(&with_objects(st([0.0, 850.0, 0.0], 0.0, 26, 1, 0), vec![boo(1, 900.0)])), None);
    }
}

#[cfg(test)]
mod v90_cap_state_tests {
    use std::collections::HashSet;

    use crate::objective::Tree;
    use crate::testutil::st;

    #[test]
    fn wmotr_cap_is_silent_until_expiring_and_at_most_3v() {
        let json = r#"{
            "kind": "Root",
            "params": { "grid_log2": 10 },
            "children": [
                { "kind": "CapState", "name": "WMotRCap",
                  "params": { "level": 31, "timer_step": 150, "expiring_below": 450, "max_tiers": 3 } }
            ]
        }"#;
        let tree = Tree::load(json).unwrap();
        let get = |s: &obrrt_core::St| tree.key(s).iter().filter(|e| e.0 == 1).map(|e| (e.1, e.2)).collect::<Vec<_>>();
        let mut s = st([0.0; 3], 0.0, 31, 1, 0);
        s.mario_flags = 0x08; // wing cap
        let mut seen = HashSet::new();
        for t in (0..=1800u16).step_by(10) {
            s.cap_timer = t;
            let k = get(&s);
            if t > 450 {
                assert!(k.is_empty(), "silent with plenty of wing time (t={t})");
            } else {
                assert_eq!(k.len(), 2);
                seen.insert(k);
            }
        }
        assert!(seen.len() <= 3, "WMotRCap must stay <= 3v, got {}", seen.len());
        s.cap_timer = 100;
        s.level = 6;
        assert!(get(&s).is_empty(), "silent outside WMotR");
        s.level = 31;
        s.mario_flags = 0;
        assert!(get(&s).is_empty(), "silent without a cap");
    }
}

#[cfg(test)]
mod ttm_coin_order_tests {
    use std::collections::HashSet;

    use crate::objective::Tree;
    use crate::testutil::{obj, st, with_objects};

    fn tree() -> Tree {
        Tree::load(
            r#"{
                "kind": "Root",
                "params": { "grid_log2": 10 },
                "children": [
                    { "kind": "TTMCoinOrder", "name": "TTM:3/7 coin order", "params": {} }
                ]
            }"#,
        )
        .unwrap()
    }

    fn key(t: &Tree, s: &obrrt_core::St) -> Option<i32> {
        t.key(s).iter().find(|e| e.0 == 1 && e.1 == 0).map(|e| e.2)
    }

    fn ttm(coins: i16, objs: Vec<obrrt_core::Obj>) -> obrrt_core::St {
        let mut s = with_objects(st([0.0, 0.0, 0.0], 0.0, 36, 1, 0), objs);
        s.course = 12;
        s.coins = coins;
        s
    }

    #[test]
    fn ttm_coin_order_is_3v_and_silent_off_scope() {
        let t = tree();
        let red = || obj("bhvRedCoin", 1, [-1600.0, -1650.0, -2500.0]);
        let loot = || obj("bhvYellowCoin", 2, [150.0, 0.0, 0.0]);
        let mario = [0.0, 0.0, 0.0];

        // Both present: neither collected yet.
        assert_eq!(key(&t, &ttm(96, vec![red(), loot()])), Some(0));
        // Red gone, loot still there: red collected first.
        assert_eq!(key(&t, &ttm(96, vec![loot()])), Some(1));
        // Loot gone, red still there: loot collected first only once the coin counts
        // it (v97: `>= min_coins + 3`); at 96 it is still pre-explosion/approaching.
        assert_eq!(key(&t, &ttm(98, vec![red()])), Some(2));
        assert_eq!(key(&t, &ttm(96, vec![red()])), Some(0));
        // Both gone: no order left to tell.
        assert_eq!(key(&t, &ttm(96, vec![])), Some(0));

        // Every value over a broad sweep stays <= 3v.
        let mut seen = HashSet::new();
        for coins in [95i16, 96, 99, 100] {
            for objs in [vec![], vec![red()], vec![loot()], vec![red(), loot()]] {
                for dx in [-500.0f32, 0.0, 500.0] {
                    let mut s = ttm(coins, objs.clone());
                    s.pos = [mario[0] + dx, mario[1], mario[2]];
                    if let Some(v) = key(&t, &s) {
                        seen.insert(v);
                    }
                }
            }
        }
        assert!(seen.len() <= 3, "TTMCoinOrder must stay <= 3v, got {seen:?}");

        // Silent below 95 coins.
        assert_eq!(key(&t, &ttm(94, vec![red(), loot()])), None);
        // Silent outside L36A1 (wrong level / area).
        let mut wrong_area = ttm(96, vec![red(), loot()]);
        wrong_area.area = 2;
        assert_eq!(key(&t, &wrong_area), None);
        let mut wrong_level = ttm(96, vec![red(), loot()]);
        wrong_level.level = 4;
        assert_eq!(key(&t, &wrong_level), None);
        // Silent once TTM 100c (bit 6) or the red-coin star (bit 3) is collected.
        for bit in [6u8, 3u8] {
            let mut s = ttm(96, vec![red(), loot()]);
            s.course_stars[11] |= 1 << bit;
            assert_eq!(key(&t, &s), None, "silent after TTM star bit {bit}");
        }
    }
}

#[cfg(test)]
mod v97_live_telemetry_lens_tests {
    use std::collections::HashSet;

    use crate::objective::Tree;
    use crate::testutil::{obj, st, with_objects};

    fn one(json_kind: &str) -> Tree {
        Tree::load(&format!(
            r#"{{"kind": "Root", "params": {{ "grid_log2": 10 }}, "children": [ {{ "kind": "{json_kind}", "name": "x", "params": {{}} }} ]}}"#
        ))
        .unwrap()
    }

    fn field(t: &Tree, s: &obrrt_core::St, f: u8) -> Option<i32> {
        t.key(s).iter().find(|e| e.0 == 1 && e.1 == f).map(|e| e.2)
    }

    /// v97: live `bhvMovingYellowCoin` loot coin, stateless 97/98/99-coin order.
    #[test]
    fn ttm_coin_order_moving_yellow_coin_97_98_99() {
        let t = one("TTMCoinOrder");
        let red = || obj("bhvRedCoin", 42, [-1600.0, -1650.0, -2500.0]);
        let loot = || obj("bhvMovingYellowCoin", 207, [-1500.0, -1650.0, -2350.0]);
        let ttm = |coins: i16, objs: Vec<obrrt_core::Obj>| {
            let mut s = with_objects(st([-1450.0, -1650.0, -2450.0], 0.0, 36, 1, 0), objs);
            s.course = 12;
            s.coins = coins;
            s
        };
        // 97c approaching, Bob-omb not exploded yet (red present, no loot): 0.
        assert_eq!(field(&t, &ttm(97, vec![red()]), 0), Some(0));
        // Loot dropped, both present: 0.
        assert_eq!(field(&t, &ttm(97, vec![red(), loot()]), 0), Some(0));
        // 99c red first, bhvMovingYellowCoin still there: 1.
        assert_eq!(field(&t, &ttm(99, vec![loot()]), 0), Some(1));
        // 98c loot first, bhvRedCoin still there: 2.
        assert_eq!(field(&t, &ttm(98, vec![red()]), 0), Some(2));
        let mut seen = HashSet::new();
        for c in 95..=99i16 {
            for objs in [vec![], vec![red()], vec![loot()], vec![red(), loot()]] {
                seen.insert(field(&t, &ttm(c, objs), 0).unwrap());
            }
        }
        assert_eq!(seen, HashSet::from([0, 1, 2]));
    }

    /// v97: `BBHStairAndBalcony` 4th Mario tier at the star-spawn freeze
    /// separates grounded 1F (0) vs airborne pre-freeze DJ (3) vs 2F (2), <= 12v.
    #[test]
    fn bbh_stair_and_balcony_freeze_tier_separates_1f_dj_2f() {
        let t = one("BBHStairAndBalcony");
        let at = |pos: [f32; 3], action: u32, time_stop: u32| {
            let mut s = with_objects(st(pos, 0.0, 4, 1, 0), vec![]);
            s.action = action;
            s.time_stop = time_stop;
            s
        };
        const IDLE: u32 = 0x0C40_0201;
        const DJ: u32 = 0x0300_0881;
        const AIR_HIT_WALL: u32 = 0x0000_08A7;
        const WALL_KICK: u32 = 0x0300_0886;
        let freeze = 0x40;
        assert_eq!(field(&t, &at([1327.0, 0.0, 1400.0], IDLE, freeze), 1), Some(0), "grounded 1F at freeze");
        assert_eq!(field(&t, &at([1400.0, 60.0, 960.0], DJ, freeze), 1), Some(3), "DJ at freeze");
        assert_eq!(field(&t, &at([1560.0, 90.0, 700.0], AIR_HIT_WALL, freeze), 1), Some(3));
        assert_eq!(field(&t, &at([1500.0, 80.0, 760.0], WALL_KICK, freeze), 1), Some(3));
        // v99: y >= 100 alone (single JUMP / idle above the step) is NOT tier 3.
        assert_eq!(field(&t, &at([1450.0, 180.0, 900.0], IDLE, freeze), 1), Some(0), "y >= 100 at freeze is not launched");
        assert_eq!(field(&t, &at([1394.0, 150.0, 975.0], 0x0300_0880, freeze), 1), Some(0), "single JUMP y=150 at freeze");
        assert_eq!(field(&t, &at([1394.0, 150.0, 975.0], DJ, freeze), 1), Some(3), "DJ y=150 at freeze");
        assert_eq!(field(&t, &at([1327.0, 879.0, 446.0], IDLE, freeze), 1), Some(2), "2F at freeze");
        // Without the freeze a DJ on 1F is plain tier 0 (no extra values on normal frames).
        assert_eq!(field(&t, &at([1400.0, 60.0, 960.0], DJ, 0), 1), Some(0));
        let mut seen = HashSet::new();
        for y in [0.0f32, 60.0, 180.0, 500.0, 900.0] {
            for act in [IDLE, DJ] {
                for ts in [0, freeze] {
                    for n in 0..4u16 {
                        let objs = (0..n).map(|i| obj("bhvGhostHuntBoo", i + 1, [0.0, 900.0, 0.0])).collect();
                        let mut s = with_objects(st([1400.0, y, 960.0], 0.0, 4, 1, 0), objs);
                        s.action = act;
                        s.time_stop = ts;
                        seen.insert((field(&t, &s, 0).unwrap(), field(&t, &s, 1).unwrap()));
                    }
                }
            }
        }
        assert!(seen.len() <= 12, "BBHStairAndBalcony must stay <= 12v, got {}", seen.len());
        // Silent after BBH:1.
        let mut done = at([1400.0, 60.0, 960.0], DJ, freeze);
        done.course_stars[4] |= 1;
        assert_eq!(field(&t, &done, 1), None);
    }
}


/// v113/v114: `SSLPokeyBlueCoinImmune` — RNG-immune pickup window for the Pokey
/// value-5 coin loot in `SSL:100c` (`REPORT_v112_ssl_rng_immune_chunk.md`).
///
/// A dying Pokey body part (`bhvPokeyBodyPart`, `oAction == 101`) drops a
/// value-5 coin with a RANDOM yaw/forward speed. The reference grabs them ~185f
/// after spawn on a return pass, after the RNG heading has scattered them, so
/// 8/8 foreign seeds miss `20` coins. In its first `oTimer <= 15` frames the coin
/// has barely left its spawn point, so a grab then is RNG-immune.
///
/// v114 (`REPORT_v113_ssl_pokey_immune_chunk.md`): on JP/US the loot is
/// `bhvYellowCoin` (`coin_value=5`), whose `oAction` NEVER leaves `0` (measured
/// `oTimer=184`, `act=0` at `f72576`), so `oAction == 0` was an inert age clock
/// and labelled a 184f-old scattered coin "immune". The age clock is now the
/// coin's own `oTimer` ([`Obj::timer`]): fresh = `oAction == 0 && oTimer <= 15`
/// (the `oAction == 0` half keeps `bhvBlueCoinJumping`'s later actions, whose
/// `oTimer` restarts at 0, out of the window).
///
/// Value (`<= 2v`, zero spatial grid, no seeds/gt):
/// - `2` = a Pokey body part is dying (`oAction == 101`) within `radius`, or a
///   fresh value-5 coin is within `grab_radius` — immediate grab;
/// - `1` = a fresh value-5 coin is live within `radius` (immune window).
///
/// **100% silent** outside `level`/`area` (L8A1), once `star_100c` (`SSL:7`) is
/// owned, for aged (`oTimer > 15`, fragile) coins, or with neither a dying Pokey
/// part nor a fresh coin within `radius`.
#[derive(Deserialize, Debug, Clone)]
#[serde(deny_unknown_fields)]
pub struct SSLPokeyBlueCoinImmune {
    #[serde(default = "default_ssl_level")]
    pub level: u16,
    #[serde(default = "default_one_u8")]
    pub area: u8,
    /// `[course, 1-based star]`; silent once collected (default `SSL:7`).
    #[serde(default = "default_ssl_100c_star")]
    pub star_100c: [i16; 2],
    /// Scope around Mario (default `600u`).
    #[serde(default = "default_pokey_coin_radius")]
    pub radius: f32,
    /// Limit the transient dying body part independently of actual loot.
    #[serde(default)]
    pub part_radius: Option<f32>,
    /// "Immediate grab" distance for a fresh coin (default `150u`).
    #[serde(default = "default_pokey_coin_grab")]
    pub grab_radius: f32,
}

fn default_ssl_level() -> u16 {
    8
}

/// B-Only action state lane for SSL — preserves rare 1-bit milestones
/// (Cork Box bounce, burning, twirling, holding, knockback, quicksand).
///
/// `<= 6v`, zero spatial grid. 100% silent on normal actions (ACT_IDLE,
/// ACT_PUNCHING, etc.) and outside `level`/`area`. Gate with `silent_if_star`
/// in the atlas to silence after the target star.
#[derive(Deserialize, Debug, Clone)]
#[serde(deny_unknown_fields)]
pub struct BOnlyStateLane {
    #[serde(default = "default_ssl_level")]
    pub level: u16,
    #[serde(default = "default_one_u8")]
    pub area: u8,
}

impl Objective for BOnlyStateLane {
    fn fields(&self) -> &[&'static str] {
        &["bonly_state"]
    }

    fn eval(&self, st: &St, cx: &mut Cx) {
        if st.level != self.level || st.area != self.area {
            return;
        }
        let v = match st.action {
            0x0000_08AE => 1, // ACT_CRAZY_BOX_BOUNCE
            0x0002_0449 => 2, // ACT_BURNING_GROUND
            0x1080_08A4 => 3, // ACT_TWIRLING
            0x0800_0207 => 4, // ACT_HOLD_IDLE
            0x0002_0460 | 0x0002_0461 | 0x0002_0462 | 0x0002_0463
            | 0x0002_0464 | 0x0002_0465 => 5, // knockbacks
            0x0002_020D => 6, // ACT_IN_QUICKSAND
            _ => return,
        };
        cx.put(0, v);
    }
}
fn default_ssl_100c_star() -> [i16; 2] {
    [8, 7]
}
fn default_pokey_coin_radius() -> f32 {
    600.0
}
fn default_pokey_coin_grab() -> f32 {
    150.0
}

/// Pokey loot is `bhvYellowCoin` (value 5) on JP/US (`layout/{jp,us}.rs:142`);
/// the other names cover blue-coin loot classes and moving coins.
const POKEY_BLUE_COIN_BHVS: [&str; 4] = ["bhvBlueCoinJumping", "bhvMovingBlueCoin", "bhvYellowCoin", "bhvMovingYellowCoin"];
/// `bhvPokeyBodyPart` `oAction` while it dies and drops its coin.
const POKEY_PART_DYING: i32 = 101;
/// Last `oTimer` of the immune window (`bhv_blue_coin_jumping_loop`: `oTimer <= 15`).
pub const POKEY_COIN_FRESH_TIMER: i32 = 15;

impl SSLPokeyBlueCoinImmune {
    /// `0..=2`, or `None` when silent.
    pub fn value(&self, st: &St) -> Option<i32> {
        if st.level != self.level || st.area != self.area {
            return None;
        }
        let [c, b] = self.star_100c;
        if st.has_star(c, (b.max(1) - 1) as u8) {
            return None;
        }
        let objs = st.objects.as_deref()?;
        let part = bhv_addr("bhvPokeyBodyPart");
        let coins: Vec<u32> = POKEY_BLUE_COIN_BHVS.iter().filter_map(|n| bhv_addr(n)).collect();
        let mut best: Option<i32> = None;
        for o in objs.iter() {
            let d = dist(o.pos, st.pos);
            if d > self.radius {
                continue;
            }
            let v = if Some(o.bhv) == part {
                if o.action != POKEY_PART_DYING || self.part_radius.is_some_and(|r| d > r) {
                    continue;
                }
                2
            } else if o.value == 5 && coins.contains(&o.bhv) {
                if o.action != 0 || o.timer > POKEY_COIN_FRESH_TIMER {
                    continue; // aged / fragile: silent
                }
                if d <= self.grab_radius { 2 } else { 1 }
            } else {
                continue;
            };
            best = Some(best.map_or(v, |b| b.max(v)));
        }
        best
    }
}

impl Objective for SSLPokeyBlueCoinImmune {
    fn fields(&self) -> &[&'static str] {
        &["pokey_coin_immune"]
    }

    fn needs_objects(&self) -> bool {
        true
    }

    fn eval(&self, st: &St, cx: &mut Cx) {
        if let Some(v) = self.value(st) {
            cx.put(0, v);
            cx.all_children();
        }
    }
}

#[cfg(test)]
mod v113_ssl_pokey_blue_coin_tests {
    use super::*;
    use crate::objective::Tree;
    use crate::testutil::{obj, st, with_objects};

    fn lens() -> SSLPokeyBlueCoinImmune {
        serde_json::from_value(serde_json::json!({})).unwrap()
    }

    fn ssl(objs: Vec<obrrt_core::Obj>) -> St {
        let mut s = with_objects(st([0.0, 0.0, 0.0], 0.0, 8, 1, 2), objs);
        s.course = 8;
        s
    }

    fn coin(action: i32, pos: [f32; 3]) -> obrrt_core::Obj {
        let mut c = obj("bhvBlueCoinJumping", 40, pos);
        c.value = 5;
        c.action = action;
        c
    }

    /// JP/US Pokey loot: `bhvYellowCoin`, `coin_value=5`, `oAction` stuck at 0.
    fn loot(timer: i32, pos: [f32; 3]) -> obrrt_core::Obj {
        let mut c = obj("bhvYellowCoin", 113, pos);
        c.value = 5;
        c.action = 0;
        c.timer = timer;
        c
    }

    #[test]
    fn v114_pokey_yellow_coin_loot_gated_on_otimer() {
        let l = lens();
        for t in [0, 15] {
            assert_eq!(l.value(&ssl(vec![loot(t, [100.0, 0.0, 0.0])])), Some(2), "oTimer={t} <= 150u -> 2");
            assert_eq!(l.value(&ssl(vec![loot(t, [150.0, 0.0, 0.0])])), Some(2), "oTimer={t} at 150u -> 2");
            assert_eq!(l.value(&ssl(vec![loot(t, [400.0, 0.0, 0.0])])), Some(1), "oTimer={t} <= 600u -> 1");
            assert_eq!(l.value(&ssl(vec![loot(t, [600.0, 0.0, 0.0])])), Some(1), "oTimer={t} at 600u -> 1");
            assert_eq!(l.value(&ssl(vec![loot(t, [601.0, 0.0, 0.0])])), None, "oTimer={t} beyond 600u -> silent");
        }
        for t in [16, 40, 184] {
            for x in [0.0, 100.0, 148.2, 400.0] {
                assert_eq!(l.value(&ssl(vec![loot(t, [x, 0.0, 0.0])])), None, "oTimer={t} at {x}u -> silent");
            }
        }
        // The measured reference bug (`f72576`): 184f-old loot 148.2u from Mario, act=0.
        assert_eq!(l.value(&ssl(vec![loot(184, [148.2, 0.0, 0.0])])), None, "f72576 aged loot -> silent");
        // An aged coin next to a fresh one does not mask it.
        assert_eq!(l.value(&ssl(vec![loot(184, [50.0, 0.0, 0.0]), loot(3, [400.0, 0.0, 0.0])])), Some(1));
        // bhvBlueCoinJumping: later actions restart oTimer at 0 but are not fresh.
        let mut late = coin(1, [100.0, 0.0, 0.0]);
        late.timer = 0;
        assert_eq!(l.value(&ssl(vec![late])), None, "BlueCoinJumping act 1 timer 0 -> silent");
    }

    #[test]
    fn v113_pokey_coin_lens_values_at_most_3v() {
        let l = lens();
        assert_eq!(l.value(&ssl(vec![coin(2, [400.0, 0.0, 0.0])])), None, "aged coin -> silent");
        assert_eq!(l.value(&ssl(vec![coin(0, [400.0, 0.0, 0.0])])), Some(1), "fresh coin -> immune 1");
        assert_eq!(l.value(&ssl(vec![coin(0, [100.0, 0.0, 0.0])])), Some(2), "fresh coin <= 150u -> grab 2");
        let mut part = obj("bhvPokeyBodyPart", 30, [500.0, 0.0, 0.0]);
        part.action = 101;
        assert_eq!(l.value(&ssl(vec![part.clone(), coin(3, [10.0, 0.0, 0.0])])), Some(2), "dying Pokey part -> 2");
        let mut seen = std::collections::BTreeSet::new();
        for a in [0, 1, 2, 3, 4] {
            for x in [0.0, 100.0, 149.0, 151.0, 400.0, 599.0] {
                if let Some(v) = l.value(&ssl(vec![coin(a, [x, 0.0, 0.0])])) {
                    seen.insert(v);
                }
            }
        }
        assert!(seen.iter().all(|v| (1..=2).contains(v)) && seen.len() <= 2, "{seen:?}");
    }

    #[test]
    fn v113_pokey_coin_lens_silent_outside_scope() {
        let l = lens();
        assert_eq!(l.value(&ssl(vec![])), None, "no coin / Pokey -> silent");
        assert_eq!(l.value(&ssl(vec![coin(0, [700.0, 0.0, 0.0])])), None, "coin beyond 600u -> silent");
        let mut alive = obj("bhvPokeyBodyPart", 30, [100.0, 0.0, 0.0]);
        alive.action = 0;
        assert_eq!(l.value(&ssl(vec![alive])), None, "live (non-dying) Pokey part -> silent");
        let mut yellow = obj("bhvYellowCoin", 41, [100.0, 0.0, 0.0]);
        yellow.value = 1;
        assert_eq!(l.value(&ssl(vec![yellow])), None, "value-1 yellow coin -> silent");
        let mut got = ssl(vec![coin(0, [100.0, 0.0, 0.0])]);
        got.course_stars[7] = 0x40;
        assert_eq!(l.value(&got), None, "SSL:7 owned -> silent");
        let mut a2 = ssl(vec![coin(0, [100.0, 0.0, 0.0])]);
        a2.area = 2;
        assert_eq!(l.value(&a2), None, "pyramid (A2) -> silent");
        let mut other = ssl(vec![coin(0, [100.0, 0.0, 0.0])]);
        other.level = 10;
        assert_eq!(l.value(&other), None, "other level -> silent");
    }

    #[test]
    fn v113_pokey_coin_lens_zero_grid_single_field() {
        let json = r#"{"kind": "Root", "params": {}, "children": [
            {"kind": "SSLPokeyBlueCoinImmune", "name": "SSLPokeyBlueCoinImmune", "params": {}}
        ]}"#;
        let t = Tree::load(json).unwrap();
        assert!(t.objects, "SSLPokeyBlueCoinImmune must request objects");
        let inst = t.insts.iter().find(|i| i.name.as_deref() == Some("SSLPokeyBlueCoinImmune")).unwrap();
        assert_eq!(inst.obj.pos_grid(), None, "zero spatial grid");
        assert_eq!(inst.obj.fields().len(), 1, "single field");
        assert!(serde_json::from_value::<SSLPokeyBlueCoinImmune>(serde_json::json!({"grid_log2": 4})).is_err());
    }
}

/// Nearest BitFS pyramid, four magnitude tiers by four tilt quadrants.
#[derive(Debug, Clone, Deserialize)]
pub struct BitFSPyramidTilt {
    /// Reserve all four tiers for the approach to PyramidOscillate's 0.52 goal.
    #[serde(default)]
    pub extreme_only: bool,
    #[serde(default = "default_pyramid_range")]
    pub max_dist: f32,
    #[serde(default)]
    pub slot: Option<u16>,
    /// Additional accepted slots. All share the same sixteen tilt values.
    #[serde(default)]
    pub slots: Vec<u16>,
}

fn default_pyramid_range() -> f32 {
    800.
}

impl Objective for BitFSPyramidTilt {
    fn fields(&self) -> &[&'static str] {
        &["tilt"]
    }

    fn needs_objects(&self) -> bool {
        true
    }

    fn eval(&self, st: &St, cx: &mut Cx) {
        if (st.level, st.area) != (19, 1) {
            return;
        }
        let Some(bhv) = bhv_addr("bhvBitfsTiltingInvertedPyramid") else { return };
        let Some((_, p)) = st.objects().iter()
            .filter(|o| o.bhv == bhv && ((self.slot.is_none() && self.slots.is_empty())
                || self.slot == Some(o.slot) || self.slots.contains(&o.slot)))
            .map(|o| (dist(st.pos, o.pos), o))
            .filter(|(d, _)| *d <= self.max_dist)
            .min_by(|a, b| a.0.total_cmp(&b.0))
        else { return };
        let [x, _, z] = p.pyramid_normal;
        let magnitude = x.hypot(z);
        if !magnitude.is_finite() || magnitude < 0.05 {
            return;
        }
        let tier = if self.extreme_only {
            if magnitude < 0.30 {
                return;
            }
            [0.40, 0.48, 0.52].partition_point(|&edge| magnitude >= edge) as i32
        } else {
            (magnitude / 0.12).floor().min(3.) as i32
        };
        cx.put(0, tier * 4 + 2 * i32::from(x >= 0.) + i32::from(z >= 0.));
        cx.all_children();
    }
}

#[cfg(test)]
mod pyramid_tests {
    use crate::objective::Tree;
    use crate::testutil::{obj, st, with_objects};

    #[test]
    fn bitfs_extreme_tiers_separate_the_oscillation_goal() {
        let tree = Tree::load(r#"{"kind":"Root","params":{},"children":[{"kind":"BitFSPyramidTilt","params":{"extreme_only":true}}]}"#).unwrap();
        let key = |x| {
            let mut p = obj("bhvBitfsTiltingInvertedPyramid", 84, [0.; 3]);
            p.pyramid_normal = [x, 1., 0.];
            let s = with_objects(st([0.; 3], 0., 19, 1, 0), vec![p]);
            tree.key(&s).iter().find(|e| e.0 == 1).map(|e| e.2)
        };
        assert_eq!(key(0.29), None);
        assert_eq!([0.30, 0.40, 0.48, 0.52].map(key), [Some(3), Some(7), Some(11), Some(15)]);
    }

    #[test]
    fn bitfs_pyramid_tilt_scope_and_all_sixteen_values() {
        let json = r#"{"kind":"Root","params":{},"children":[{"kind":"BitFSPyramidTilt","params":{"slot":84}}]}"#;
        let tree = Tree::load(json).unwrap();
        assert!(tree.objects);
        let key = |level, area, slot, d, x, z| {
            let mut p = obj("bhvBitfsTiltingInvertedPyramid", slot, [0., d, 0.]);
            p.pyramid_normal = [x, 1., z];
            let s = with_objects(st([0.; 3], 0., level, area, 0), vec![p]);
            tree.key(&s).iter().find(|e| e.0 == 1).map(|e| e.2)
        };
        for (l, a, slot, d, x) in [(19, 1, 84, 801., 0.3), (19, 1, 83, 0., 0.3),
            (19, 2, 84, 0., 0.3), (6, 1, 84, 0., 0.3), (19, 1, 84, 0., 0.049)] {
            assert_eq!(key(l, a, slot, d, x, 0.), None);
        }
        let mut seen = std::collections::HashSet::new();
        for x in [0.05, 0.12, 0.26, 0.53] {
            for sign in [-1., 1.] {
                for z in [-0.001, 0.001] {
                    seen.insert(key(19, 1, 84, 800., sign * x, z).unwrap());
                }
            }
        }
        assert_eq!(seen, (0..16).collect::<std::collections::HashSet<_>>());
    }
}

/// Key the actual platform crossing, including the 50u wall clearance,
/// instead of a timer that keeps ticking even after a track reset.
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
pub struct BitFSTrackTransfer {}

impl Objective for BitFSTrackTransfer {
    fn fields(&self) -> &[&'static str] {
        &["contact"]
    }

    fn needs_objects(&self) -> bool {
        true
    }

    fn eval(&self, st: &St, cx: &mut Cx) {
        if st.zone() != (19, 1) || !st.alive() {
            return;
        }
        let Some(track) = bhv_addr("bhvPlatformOnTrack") else { return };
        let Some(p) = st.objects().iter().find(|o| {
            o.bhv == track && o.action == 2 && dist(st.pos, o.pos) <= 600.
        }) else { return };
        let [x, y, z] = st.pos;
        let [px, py, pz] = p.pos;
        let height = y - py;
        let contact = if st.floor_obj == Some(p.slot)
            && st.action & obrrt_core::layout::ACT_FLAG_AIR == 0
            && (height - 205.).abs() <= 10.
        {
            4 // riding
        } else if (-2550. ..= -1350.).contains(&x)
            && (x - px).abs() <= 357.
            && (-420. ..= -256.).contains(&(z - pz))
        {
            if st.action == obrrt_core::ACT_SQUISHED {
                2
            } else if st.prev_action == obrrt_core::ACT_SQUISHED && st.squish_timer == 0 {
                3
            } else if height >= 205. {
                1 // above the lip
            } else {
                0 // beside or under the lip
            }
        } else {
            return;
        };
        cx.put(0, contact);
        cx.all_children();
    }
}

#[test]
fn bitfs_transfer_requires_live_crossing_or_ride() {
    use crate::objective::Tree;
    use crate::testutil::{obj, st, with_objects};
    let tree = Tree::load(r#"{"kind":"Root","params":{},"children":[{"kind":"BitFSTrackTransfer","params":{}}]}"#).unwrap();
    assert!(tree.objects);
    let mut p = obj("bhvPlatformOnTrack", 93, [-1880., -3210., 0.]);
    p.action = 2;
    let key = |s: &St| tree.key(s).iter().find(|e| e.0 == 1).map(|e| e.2);
    let mut s = with_objects(st([-1703., -3071., -356.], 0., 19, 1, 0), vec![p.clone()]);
    assert_eq!(key(&s), Some(0));
    s.action = obrrt_core::ACT_SQUISHED;
    assert_eq!(key(&s), Some(2));
    s.prev_action = s.action;
    s.action = 0x0c40_0201;
    assert_eq!(key(&s), Some(3));
    s.squish_timer = 30;
    s.pos[1] = -3005.;
    assert_eq!(key(&s), Some(1));
    s.pos[2] = 0.;
    assert_eq!(key(&s), None);
    s.floor_obj = Some(93);
    assert_eq!(key(&s), Some(4));
    s.area = 2;
    assert_eq!(key(&s), None);
    s.area = 1;
    p.action = 0;
    assert_eq!(key(&with_objects(s, vec![p])), None);
}

/// Three pitch bands, two directions, low vs raised half. No clock or grid.
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
pub struct BitFSSeesaw {}

impl Objective for BitFSSeesaw {
    fn fields(&self) -> &[&'static str] {
        &["tilt"]
    }

    fn needs_objects(&self) -> bool {
        true
    }

    fn eval(&self, st: &St, cx: &mut Cx) {
        let Some(o) = st.bitfs_seesaw() else { return };
        let pitch = o.pitch_roll[0] as i16;
        let band = match pitch.unsigned_abs() {
            0..=2047 => return,
            2048..=5999 => 0,
            6000..=7199 => 1,
            _ => 2,
        };
        let raised = (st.pos[2] - o.pos[2]) * (pitch as f32) < 0.;
        cx.put(0, band + 3 * i32::from(pitch < 0) + 6 * i32::from(raised));
        cx.all_children();
    }
}

#[test]
fn bitfs_seesaw_contact_and_cardinality() {
    use crate::objective::Tree;
    use crate::testutil::{obj, st, with_objects};
    let tree = Tree::load(r#"{"kind":"Root","params":{},"children":[{"kind":"BitFSSeesaw","params":{}}]}"#).unwrap();
    let key = |s: &St| tree.key(s).iter().find(|e| e.0 == 1).map(|e| e.2);
    let mut o = obj("bhvSeesawPlatform", 73, [4454., -2226., 266.]);
    let mut s = st([4007., -2047., 347.], 0., 19, 1, 0);
    s.floor_y = s.pos[1];
    s.floor_obj = Some(73);
    assert_eq!(key(&with_objects(s.clone(), vec![o.clone()])), None);
    let mut values = std::collections::HashSet::new();
    for pitch in [-7500, -6600, -3000, 3000, 6600, 7500] {
        o.pitch_roll[0] = pitch;
        for z in [160., 347.] {
            s.pos[2] = z;
            values.insert(key(&with_objects(s.clone(), vec![o.clone()])).unwrap());
        }
    }
    assert_eq!(values.len(), 12);
    s.floor_obj = Some(72);
    assert_eq!(key(&with_objects(s.clone(), vec![o.clone()])), None);
    s.floor_obj = Some(73);
    s.action = obrrt_core::layout::ACT_TOP_OF_POLE;
    assert_eq!(key(&with_objects(s, vec![o])), None);
}
