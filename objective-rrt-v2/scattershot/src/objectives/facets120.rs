//! Opt-in 120-star Facets: TTC clock-hand phase, timed cap state, and active
//! object counts for multi-object stars.

use obrrt_core::{St, bhv_addr};
use serde::Deserialize;

use super::util::dist;
use crate::objective::{Cx, Objective};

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

/// Passive TTC clock-face facet for Castle Upstairs (`L6 A2`).
///
/// Active only within `radius` of `center` (defaults to the TTC clock face
/// `[-205, 2500, 7000]`, radius `1000`). Reads `bhvClockMinuteHand`'s
/// `Obj::value` (`oFaceAngleRoll`), emitting SM64's exact 4 TTC speed sectors
/// (`speed`) and optional angular subdivisions (`phase`, default 8) so `oss2`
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
}

/// Active timed-cap state: emits `(st.mario_flags & 0x0E)` (Wing / Metal / Vanish)
/// plus an optional coarse `cap_timer / timer_step` bin (default `150`, disabled
/// if `0`). Emits nothing while no timed cap is active.
#[derive(Deserialize)]
pub struct CapState {
    #[serde(default = "default_timer_step")]
    pub timer_step: u16,
}

impl Objective for CapState {
    fn fields(&self) -> &[&'static str] {
        &["caps", "timer"]
    }

    fn eval(&self, st: &St, cx: &mut Cx) {
        let caps = (st.mario_flags & 0x0E) as i32;
        if caps == 0 {
            return;
        }
        cx.put(0, caps);
        if self.timer_step > 0 {
            cx.put(1, (st.cap_timer / self.timer_step) as i32);
        }
        cx.all_children();
    }
}

/// Counts active objects matching any behaviour in `bhv` (optionally filtered
/// to within `radius` of `center`, or within `radius` of Mario when `center`
/// is omitted), clamped to `max_count` if set. Useful for multi-object stars
/// (Boos in BBH, Piranhas in THI, Pillars in SSL, Exclamation Boxes in WDW).
#[derive(Deserialize)]
pub struct ObjectCount {
    pub bhv: Vec<String>,
    #[serde(default)]
    pub max_count: Option<i32>,
    #[serde(default)]
    pub radius: Option<f32>,
    #[serde(default)]
    pub center: Option<[f32; 3]>,
}

impl Objective for ObjectCount {
    fn fields(&self) -> &[&'static str] {
        &["count"]
    }

    fn needs_objects(&self) -> bool {
        true
    }

    fn eval(&self, st: &St, cx: &mut Cx) {
        let Some(objs) = st.objects.as_deref() else {
            return;
        };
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
}

/// A loose, moving coin worth `value` (default 5: the blue coin a Huge Goomba
/// or Mr. I drops; `bhv_coin_init` switches it to `bhvYellowCoin` and gives it
/// a random yaw and forward speed) measured against a fixed `point`.
///
/// Built for the THI 100-coin + Koopa overlap: US 7310M walks Mario into the
/// Goomba's sliding coin on the input the Koopa-the-Quick dialog locks him
/// (READING_NPC_DIALOG is intangible), so the coin pays out on the first
/// tangible input, which is also the input Koopa spawns the reward. Both star
/// cutscenes then run at once. Without this facet every launch direction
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
    200.0
}
fn default_loose_max_bucket() -> i32 {
    12
}
fn default_loose_near_step() -> f32 {
    80.0
}
fn default_loose_near_max() -> i32 {
    6
}
fn default_loose_near_gate() -> f32 {
    700.0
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
        if st.coins < self.min_coins || st.coins > self.max_coins {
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
        cx.put(0, ((d / self.step).floor() as i32).min(self.max_bucket));
        if xz(st.pos, self.point) <= self.near_gate {
            cx.put(1, ((xz(st.pos, coin.pos) / self.near_step).floor() as i32).min(self.near_max));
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
    fn blue_switch_facet_keys_window_only() {
        let json = r#"{"kind":"BlueSwitchFacet","params":{"level":4,"area":1}}"#;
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
    fn moneybag_and_corkbox_dupe_facets() {
        let mb_json = r#"{"kind":"MoneybagDupeFacet","params":{"level":10,"area":1,"pos":[-2550.0,1150.0,-3900.0],"radius":800.0}}"#;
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
            vec![bag, obj("bhvYellowCoin", 1, [-2510.0, 1150.0, -3860.0])],
        );
        let km = mb_tree.key(&near);
        assert_eq!(km.iter().find(|e| e.1 == 0).map(|e| e.2), Some(3));
        assert_eq!(km.iter().find(|e| e.1 == 1).map(|e| e.2), Some(1));
        assert_eq!(km.iter().find(|e| e.1 == 2).map(|e| e.2), Some(1));

        let cb_json = r#"{"kind":"CorkBoxDupeFacet","params":{"level":12,"area":1}}"#;
        let cb_tree = crate::objective::Tree::load(cb_json).unwrap();
        let mut bx = obj("bhvBreakableBox", 7, [10.0, 0.0, 10.0]);
        bx.action = 1;
        let mut s_cb = with_objects(
            st([0.0, 0.0, 0.0], 0.0, 12, 1, 0),
            vec![bx, obj("bhvYellowCoin", 8, [20.0, 0.0, 20.0])],
        );
        s_cb.held_slot = Some(7);
        let kc = cb_tree.key(&s_cb);
        assert_eq!(kc.iter().find(|e| e.1 == 0).map(|e| e.2), Some((1 << 3) | 1));
        assert_eq!(kc.iter().find(|e| e.1 == 1).map(|e| e.2), Some(1));
    }

    #[test]
    fn clone_hold_facet_tracks_held_and_clones() {
        let json = r#"{"kind":"CloneHoldFacet","params":{"level":14,"area":1,"bhv":"bhvBobomb"}}"#;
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
pub struct BlueSwitchFacet {
    #[serde(default)]
    pub level: Option<u16>,
    #[serde(default)]
    pub area: Option<u8>,
}

impl Objective for BlueSwitchFacet {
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
        for o in objs {
            if Some(o.bhv) == sw_bhv && o.action > 0 {
                switch_act = switch_act.max(o.action);
            } else if Some(o.bhv) == coin_bhv && o.action == 2 {
                any_active_coin = true;
                let h = (o.pos[0].round() as i32).wrapping_mul(73856093)
                    ^ (o.pos[1].round() as i32).wrapping_mul(19349663)
                    ^ (o.pos[2].round() as i32).wrapping_mul(83492791);
                let bit = (h as u32) % 24;
                active_mask |= 1u32 << bit;
            }
        }
        if switch_act > 0 || any_active_coin {
            cx.put(0, switch_act.clamp(0, 3));
            cx.put(1, active_mask as i32);
        }
    }
}

/// Keys moneybag dupe phase, remaining live moneybags, and nearby spawned yellow
/// coins (e.g. SL 100c moneybag dupe).
#[derive(Debug, Clone, Deserialize)]
pub struct MoneybagDupeFacet {
    #[serde(default)]
    pub level: Option<u16>,
    #[serde(default)]
    pub area: Option<u8>,
    #[serde(default)]
    pub pos: Option<[f32; 3]>,
    #[serde(default)]
    pub radius: Option<f32>,
}

impl Objective for MoneybagDupeFacet {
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
        let mut nearby_coins = 0i32;
        for o in objs {
            if Some(o.bhv) == bag_bhv || Some(o.bhv) == hidden_bhv {
                if let (Some(p), Some(r)) = (self.pos, self.radius)
                    && dist_sq_3(o.pos, p) > (r * 1.5) * (r * 1.5)
                {
                    continue;
                }
                live_bags += 1;
                if o.action > 0 {
                    phase = phase.max(o.action);
                }
            } else if (Some(o.bhv) == yc_bhv || Some(o.bhv) == myc_bhv)
                && dist_sq_3(o.pos, st.pos) <= 600.0 * 600.0
            {
                nearby_coins += 1;
            }
        }
        if live_bags > 0 || nearby_coins > 0 {
            cx.put(0, phase.clamp(0, 7));
            cx.put(1, live_bags.min(4));
            cx.put(2, nearby_coins.min(8));
        }
    }
}

/// Keys cork box breakable dupe state (held / action + nearby spawned coins).
#[derive(Debug, Clone, Deserialize)]
pub struct CorkBoxDupeFacet {
    #[serde(default)]
    pub level: Option<u16>,
    #[serde(default)]
    pub area: Option<u8>,
    #[serde(default)]
    pub pos: Option<[f32; 3]>,
    #[serde(default)]
    pub radius: Option<f32>,
}

impl Objective for CorkBoxDupeFacet {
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
        let mut nearby_coins = 0i32;
        for o in objs {
            if Some(o.bhv) == box_bhv || Some(o.bhv) == small_bhv {
                let is_held = Some(o.slot) == st.held_slot;
                if is_held || dist_sq_3(o.pos, st.pos) <= 600.0 * 600.0 {
                    held |= is_held;
                    max_act = max_act.max(o.action);
                }
            } else if (Some(o.bhv) == yc_bhv || Some(o.bhv) == myc_bhv)
                && dist_sq_3(o.pos, st.pos) <= 600.0 * 600.0
            {
                nearby_coins += 1;
            }
        }
        if held || max_act > 0 || nearby_coins > 0 {
            cx.put(0, ((held as i32) << 3) | (max_act & 7));
            cx.put(1, nearby_coins.min(8));
        }
    }
}

/// Keys object holding & cloning windows (e.g. Bob-omb cloning in TTC / TTM).
#[derive(Debug, Clone, Deserialize)]
pub struct CloneHoldFacet {
    #[serde(default)]
    pub level: Option<u16>,
    #[serde(default)]
    pub area: Option<u8>,
    #[serde(default)]
    pub bhv: Option<String>,
}

impl Objective for CloneHoldFacet {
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
        }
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
        // Far from the point: coin distance only (430 / 200 = 2).
        assert_eq!(fields(&mk([5000.0, -1535.0, -3000.0], 95, 13)), (Some(2), None));
        // Near the point: Mario -> coin 100 units -> bucket 1 of 80.
        assert_eq!(fields(&mk([7300.0, -1535.0, -6200.0], 95, 13)), (Some(2), Some(1)));
        // Outside the coin window or the level: nothing.
        assert_eq!(fields(&mk([7300.0, -1535.0, -6200.0], 100, 13)), (None, None));
        assert_eq!(fields(&mk([7300.0, -1535.0, -6200.0], 95, 12)), (None, None));
    }
}
