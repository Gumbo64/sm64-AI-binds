//! `Coin::Collect(id)`: touch a coin (`INTERACT_COIN`: yellow, red, blue and
//! spawned coins).

use obrrt_core::{Eta, Mem, Obj, ObjId, Objective, PadOverlay, St, frames_for};

/// A coin counts as this one's if Mario is this close when the count rises.
const TOUCH: f32 = 250.0;

pub struct Collect {
    id: ObjId,
    bhv: &'static str,
    pos: [f32; 3],
    zone: (u16, u8),
    underwater: bool,
}

impl Collect {
    pub fn new(b: &St, o: &Obj) -> Collect {
        let underwater = crate::extra::tech::swim::is_swimming_unarmored(b);
        Collect { id: o.id, bhv: o.bhv_name(), pos: o.pos, zone: b.zone(), underwater }
    }

    fn here(&self, s: &St) -> bool {
        s.find(self.id).is_some()
    }
}

impl Objective for Collect {
    /// Dense adds (`OBRRT_DENSE_EVERY=obj`): collecting and fighting: a state every 15 frames, none mid-arc.
    fn dense_keep(&self) -> obrrt_core::DenseKeep {
        obrrt_core::DenseKeep::Every { n: 15, air: false }
    }
    fn kind(&self) -> &'static str {
        "Coin::Collect"
    }
    fn is_per_object(&self) -> bool {
        true
    }
    fn key(&self) -> String {
        format!("Coin {:?} {}", self.zone, self.id)
    }
    fn obj_weight(&self, _b: &St) -> f64 {
        match self.bhv {
            "bhvRedCoin" => 6.0,
            "bhvBlueCoin" | "bhvMovingBlueCoin" => 4.0,
            _ => 2.0,
        }
    }
    fn base_criteria(&self, s: &St) -> bool {
        s.zone() == self.zone && self.here(s)
    }
    fn eta(&self, s: &St, start: &St, _mem: &mut Mem) -> Eta {
        if s.zone() != self.zone {
            return Eta::Lost;
        }
        if s.coins > start.coins && s.dist(self.pos) < TOUCH {
            return Eta::Done;
        }
        Eta::Frames(frames_for(s.dist(self.pos)) + crate::extra::tech::swim::swim_turn_eta(s, self.pos))
    }
    fn pad_overlay(&self) -> Option<PadOverlay> {
        self.underwater.then(crate::extra::tech::swim::breaststroke_overlay)
    }
    fn success_value(&self) -> f64 {
        if self.bhv == "bhvRedCoin" { 3.0 } else { 1.0 }
    }
    fn steer_target(&self, _s: &St) -> Option<[f32; 3]> {
        Some(self.pos)
    }
    fn exists_in(&self, s: &St) -> bool {
        s.zone() == self.zone && self.here(s)
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::extra::tech::swim::ACT_BREASTSTROKE;
    use crate::extra::testkit::{obj, st};
    use obrrt_core::layout::LEVEL_SA;

    #[test]
    fn coin_collect_attaches_breaststroke_overlay_only_when_swimming_unarmored() {
        let c = obj("bhvYellowCoin", 1, [300.0, -500.0, 0.0], 0, 0);
        let mut wet = st(LEVEL_SA, [0.0, -500.0, 0.0], vec![c.clone()]);
        wet.action = ACT_BREASTSTROKE;
        wet.water_level = 0;
        assert!(Collect::new(&wet, &c).pad_overlay().is_some());

        let dry = st(LEVEL_SA, [0.0, 200.0, 0.0], vec![c.clone()]);
        assert!(Collect::new(&dry, &c).pad_overlay().is_none());

        let mut metal = wet.clone();
        metal.mario_flags = 0x0000_0004;
        assert!(Collect::new(&metal, &c).pad_overlay().is_none());
    }
}
