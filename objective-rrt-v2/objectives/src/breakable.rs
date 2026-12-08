//! `Object::Break(id)`: break a box. Breakable boxes (`INTERACT_BREAKABLE`)
//! break to a punch, kick or ground pound; `!` boxes (`bhvExclamationBox`) to
//! a hit from below or a ground pound, and hold coins, caps or stars.

use obrrt_core::layout::{INT_STATUS_INTERACTED, INTERACT_COIN};
use obrrt_core::{Eta, Mem, Obj, ObjId, Objective, St, dist, frames_for};

/// Radius within which uncollected loose coins take priority over smashing
/// non-star/non-cap crates or coin `!` boxes (prevents `Object::Break` from
/// hijacking GA rollouts on 100-coin courses like `WDW:100c` and abandoning
/// coins spawned by just-broken crates).
const NEAR_LOOSE_COIN_RADIUS: f32 = 400.0;
const NEAR_LOOSE_COIN_MIN: usize = 2;

fn has_nearby_loose_coins(s: &St) -> bool {
    let mut count = 0usize;
    for o in s.objects() {
        if (o.interact_type & INTERACT_COIN) == 0 {
            continue;
        }
        if (o.interact_status & INT_STATUS_INTERACTED) != 0 {
            continue;
        }
        // Hidden blue coins are intangible until the Blue Coin Switch activates them (action 2).
        if o.bhv_name() == "bhvHiddenBlueCoin" && o.action != 2 {
            continue;
        }
        if dist(s.pos, o.pos) <= NEAR_LOOSE_COIN_RADIUS {
            count += 1;
            if count >= NEAR_LOOSE_COIN_MIN {
                return true;
            }
        }
    }
    false
}

pub struct Break {
    id: ObjId,
    zone: (u16, u8),
    weight: f64,
    exclamation: bool,
    /// True for star `!` boxes (`(beh_params >> 16) & 0xFF` in `8 | 10..=14`),
    /// which must never defer to nearby loose coins.
    star_box: bool,
    /// For cap `!` boxes (`(beh_params >> 16) & 0xFF` in `0..=2`): the Mario cap flag
    /// (`0x08` Wing, `0x04` Metal, `0x02` Vanish) and spawned cap behavior name.
    /// `Eta::Done` waits until Mario actually equips the cap so `CapState` changes
    /// and the post-break cell isn't dominated by the pre-break cell at the same voxel.
    cap: Option<(u32, &'static str)>,
}

/// What a `!` box holds, from its second behaviour-parameter byte
/// (exclamation_box.inc.c sExclamationBoxContents): 0-2 caps (wing, metal,
/// vanish), 8 and 10-14 stars (indices 0-5); 9 is a 1-up that runs away
/// (it weighed 30 and the star box of index 5, Rainbow Ride's, weighed 2,
/// until 2026-11-09).
pub fn exclamation_weight(o: &Obj) -> f64 {
    match (o.beh_params >> 16) & 0xFF {
        8 | 10..=14 => 30.0,
        0..=2 => 12.0,
        _ => 2.0,
    }
}

fn cap_box_info(o: &Obj) -> Option<(u32, &'static str)> {
    if o.bhv_name() != "bhvExclamationBox" {
        return None;
    }
    match (o.beh_params >> 16) & 0xFF {
        0 => Some((0x08, "bhvWingCap")),
        1 => Some((0x04, "bhvMetalCap")),
        2 => Some((0x02, "bhvVanishCap")),
        _ => None,
    }
}

impl Break {
    pub fn new(b: &St, o: &Obj, weight: f64) -> Break {
        let exclamation = o.bhv_name() == "bhvExclamationBox";
        let star_box = exclamation && matches!((o.beh_params >> 16) & 0xFF, 8 | 10..=14);
        Break {
            id: o.id,
            zone: b.zone(),
            weight,
            exclamation,
            star_box,
            cap: cap_box_info(o),
        }
    }

    fn obj<'a>(&self, s: &'a St) -> Option<&'a Obj> {
        s.find(self.id)
    }

    fn nearest_cap<'a>(&self, s: &'a St, bhv: &str) -> Option<&'a Obj> {
        s.objects()
            .iter()
            .filter(|o| o.bhv_name() == bhv)
            .min_by(|a, b| dist(s.pos, a.pos).total_cmp(&dist(s.pos, b.pos)))
    }
}

impl Objective for Break {
    /// Dense adds (`OBRRT_DENSE_EVERY=obj`): collecting and fighting: a state every 15 frames, none mid-arc.
    fn dense_keep(&self) -> obrrt_core::DenseKeep {
        obrrt_core::DenseKeep::Every { n: 15, air: false }
    }
    fn kind(&self) -> &'static str {
        "Object::Break"
    }
    fn key(&self) -> String {
        format!("Break {:?} {}", self.zone, self.id)
    }
    fn obj_weight(&self, _b: &St) -> f64 {
        self.weight
    }
    fn base_criteria(&self, s: &St) -> bool {
        // A ! box is only breakable while solid (action 2); action 1 is the
        // outline before its cap switch is pressed, 5 hidden until it respawns.
        // Skip cap ! boxes if Mario is already wearing that cap.
        if let Some((flag, _)) = self.cap
            && (s.mario_flags & flag) != 0
        {
            return false;
        }
        // Defer non-star/non-cap crates and coin `!` boxes to `Coin::Collect` while
        // loose collectible coins are already sitting right next to Mario (`<= 400u`).
        if !self.star_box && self.cap.is_none() && has_nearby_loose_coins(s) {
            return false;
        }
        s.zone() == self.zone && self.obj(s).is_some_and(|o| !self.exclamation || o.action == 2)
    }
    fn ga_budget(&self) -> Option<obrrt_core::GaBudget> {
        let horizon = if self.cap.is_some() { 200 } else { 150 };
        Some(obrrt_core::GaBudget { population: 16, generations: 5, horizon })
    }
    fn eta(&self, s: &St, start: &St, _mem: &mut Mem) -> Eta {
        // v1 judged the break against the box's action at the start.
        let Some(a0) = self.obj(start).map(|o| o.action) else { return Eta::Lost };
        if s.zone() != self.zone {
            return Eta::Lost;
        }
        if let Some((flag, bhv)) = self.cap {
            if (s.mario_flags & flag) != 0 {
                return Eta::Done;
            }
            let broken = match self.obj(s) {
                None => true,
                Some(o) => o.action != a0 && o.action >= 3,
            };
            if broken {
                if let Some(cap) = self.nearest_cap(s, bhv) {
                    return Eta::Frames(frames_for(dist(s.pos, cap.pos)));
                }
                // Shaking (action 3..4) before cap spawns: stay right by the box.
                let target = self.obj(s).or_else(|| self.obj(start)).map_or(s.pos, |o| o.pos);
                return Eta::Frames(frames_for(dist(s.pos, target)) + 10.0);
            }
            return match self.obj(s) {
                Some(o) => Eta::Frames(frames_for(dist(s.pos, o.pos)) + 25.0),
                None => Eta::Lost,
            };
        }
        // Gone, or (for ! boxes, which shake during action 3 and spawn their
        // star/contents during action 4 before entering action 5) wait until
        // action >= 5 so the spawned star actually exists in the archive state!
        match self.obj(s) {
            None => Eta::Done,
            Some(o) if o.action != a0 && ((self.exclamation && o.action >= 5) || (!self.exclamation && o.action >= 3)) => Eta::Done,
            Some(o) => Eta::Frames(frames_for(dist(s.pos, o.pos))),
        }
    }
    fn success_value(&self) -> f64 {
        self.weight
    }
    fn needs_objects(&self) -> bool {
        true
    }
    fn steer_target(&self, s: &St) -> Option<[f32; 3]> {
        if let Some((_, bhv)) = self.cap
            && self.obj(s).is_none_or(|o| o.action >= 3)
            && let Some(cap) = self.nearest_cap(s, bhv)
        {
            return Some(cap.pos);
        }
        self.obj(s).map(|o| o.pos)
    }
    fn exists_in(&self, s: &St) -> bool {
        self.base_criteria(s)
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::extra::testkit::{obj, st};
    use obrrt_core::layout::LEVEL_WMOTR;

    #[test]
    fn cap_exclamation_box_waits_for_cap_pickup_and_skips_when_worn() {
        let mut bx = obj("bhvExclamationBox", 1, [0.0, 200.0, 0.0], 2, 0);
        bx.beh_params = 0 << 16; // Wing Cap box
        assert_eq!(exclamation_weight(&bx), 12.0);
        let start = st(LEVEL_WMOTR, [100.0, 0.0, 0.0], vec![bx.clone()]);
        let brk = Break::new(&start, &bx, exclamation_weight(&bx));
        assert!(brk.base_criteria(&start));

        // After box enters action 5 and spawns bhvWingCap, still NOT Done until mario_flags & 0x08!
        let mut bx_broken = bx.clone();
        bx_broken.action = 5;
        let cap = obj("bhvWingCap", 2, [30.0, 100.0, 0.0], 0, 0);
        let after_break = st(LEVEL_WMOTR, [0.0, 0.0, 0.0], vec![bx_broken.clone(), cap]);
        assert!(matches!(brk.eta(&after_break, &start, &mut Mem::default()), Eta::Frames(_)));
        assert_eq!(brk.steer_target(&after_break), Some([30.0, 100.0, 0.0]));
        let e0 = brk.eta(&start, &start, &mut Mem::default()).frames();
        let e1 = brk.eta(&after_break, &start, &mut Mem::default()).frames();
        assert!(e1 < e0, "breaking cap box should reduce ETA toward spawned cap: {e0} -> {e1}");

        // Wearing Wing Cap -> Done, and base_criteria is false so it isn't re-targeted.
        let mut worn = after_break;
        worn.mario_flags = 0x08;
        assert_eq!(brk.eta(&worn, &start, &mut Mem::default()), Eta::Done);
        let mut worn_solid = start.clone();
        worn_solid.mario_flags = 0x08;
        assert!(!brk.base_criteria(&worn_solid));
    }

    #[test]
    fn break_defers_to_nearby_loose_coins_except_for_star_and_cap_boxes() {
        use obrrt_core::layout::LEVEL_WDW;

        let crate_obj = obj("bhvBreakableBox", 1, [300.0, 0.0, 0.0], 0, 0);
        let mut coin_box = obj("bhvExclamationBox", 2, [250.0, 120.0, 0.0], 2, 0);
        coin_box.beh_params = 4 << 16; // 3 yellow coins `!` box
        let mut star_box = obj("bhvExclamationBox", 3, [250.0, 120.0, 0.0], 2, 0);
        star_box.beh_params = 8 << 16; // star `!` box
        let mut cap_box = obj("bhvExclamationBox", 4, [250.0, 120.0, 0.0], 2, 0);
        cap_box.beh_params = 0 << 16; // wing cap `!` box

        let mut c1 = obj("bhvYellowCoin", 10, [100.0, 0.0, 0.0], 0, 0);
        c1.interact_type = INTERACT_COIN;
        let mut c2 = obj("bhvYellowCoin", 11, [260.0, 0.0, 0.0], 0, 0);
        c2.interact_type = INTERACT_COIN;
        let mut c_far = obj("bhvYellowCoin", 12, [650.0, 0.0, 0.0], 0, 0);
        c_far.interact_type = INTERACT_COIN;
        let mut c_hidden = obj("bhvHiddenBlueCoin", 13, [80.0, 0.0, 0.0], 0, 0);
        c_hidden.interact_type = INTERACT_COIN;
        let mut c_collected = obj("bhvYellowCoin", 14, [90.0, 0.0, 0.0], 0, 0);
        c_collected.interact_type = INTERACT_COIN;
        c_collected.interact_status = INT_STATUS_INTERACTED;

        // 1. No nearby live loose coins (only far, inactive hidden blue, or already collected):
        // intact crate & coin `!` box stay eligible!
        let s_clean = st(
            LEVEL_WDW,
            [0.0, 0.0, 0.0],
            vec![
                crate_obj.clone(),
                coin_box.clone(),
                star_box.clone(),
                cap_box.clone(),
                c1.clone(), // only 1 nearby loose coin (< 2)
                c_far.clone(),
                c_hidden.clone(),
                c_collected.clone(),
            ],
        );
        let b_crate = Break::new(&s_clean, &crate_obj, 1.0);
        let b_coin_box = Break::new(&s_clean, &coin_box, exclamation_weight(&coin_box));
        let b_star_box = Break::new(&s_clean, &star_box, exclamation_weight(&star_box));
        let b_cap_box = Break::new(&s_clean, &cap_box, exclamation_weight(&cap_box));

        assert!(b_crate.base_criteria(&s_clean), "crate should be eligible with <2 loose coins nearby");
        assert!(b_coin_box.base_criteria(&s_clean), "coin ! box should be eligible with <2 loose coins nearby");

        // 2. Two live loose coins within 400u (e.g. spawned by a smashed crate):
        // crate & coin `!` box defer to Coin::Collect, while star & cap `!` boxes stay eligible!
        let s_loose = st(
            LEVEL_WDW,
            [0.0, 0.0, 0.0],
            vec![
                crate_obj,
                coin_box,
                star_box,
                cap_box,
                c1,
                c2,
            ],
        );
        assert!(!b_crate.base_criteria(&s_loose), "crate must defer when >=2 loose coins are within 400u");
        assert!(!b_coin_box.base_criteria(&s_loose), "coin ! box must defer when >=2 loose coins are within 400u");
        assert!(b_star_box.base_criteria(&s_loose), "star ! box must never defer to loose coins");
        assert!(b_cap_box.base_criteria(&s_loose), "cap ! box must never defer to loose coins");
    }
}
