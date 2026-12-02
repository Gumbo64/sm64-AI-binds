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
}
