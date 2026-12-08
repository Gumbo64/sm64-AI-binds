//! `WaterRing::SwimThrough(spawner)`: swim through one of the rings a
//! spawner makes (water_ring.inc.c). Five in a row, each the next index
//! after the last collected, give the spawner's star:
//! - DDD's manta ray (`bhvMantaRay`, behParam 0x04, manta_ray.inc.c) leaves
//!   `bhvMantaRayWaterRing`s behind it: star 5.
//! - DDD's jet stream (`bhvJetStreamRingSpawner`, behParam 0x03) sends
//!   `bhvJetStreamWaterRing`s up the stream every 50 frames: star 4.
//! A ring is collected (oAction 0 -> WATER_RING_ACT_COLLECTED = 1) when
//! Mario's position + 80 crosses its plane within (scale + 0.2) * 120 of its
//! centre. Rings are short-lived and have no home, so the objective belongs
//! to the spawner and rings are told apart by pool slot.
//!
//! Consecutive-index tracking (from `water_ring.inc.c`):
//! - Each ring exposes `oWaterRingIndex` (`0x110`) in `Obj::value`.
//! - Each spawner (`bhvJetStreamRingSpawner`, `bhvMantaRay`) exposes
//!   `oWaterRingSpawnerRingsCollected` (`0x1AC`) in `Obj::raw_1ac` (little-endian `i32`).
//! - The ring manager (`bhvJetStreamRingSpawner` itself, or `bhvMantaRayRingManager` for
//!   the manta ray) exposes `oWaterRingMgrLastRingCollected` (`0xF8`) in `Obj::value`.
//! - When `collected > 0`, Mario MUST swim through `oWaterRingIndex == last + 1` (any other
//!   index resets `oWaterRingSpawnerRingsCollected` to 0!). When `collected == 0`, prefer the
//!   oldest still-reachable ring (lowest index within reach) so chains start early (e.g.
//!   `index=1` in DDD:S4) instead of skipping to a newer ring.

use std::sync::Arc;

use obrrt_core::{Eta, GaBudget, Mem, Obj, Objective, PadOverlay, St, course_of_level, dist, frames_for};

use super::common::Ident;

/// No ring out: the jet stream sends one every 50 frames (half that on
/// average); the manta leaves one behind it about as often.
const RING_SPAWN_FRAMES: f64 = 25.0;

/// Maximum horizontal/3D distance for considering an oldest ring reachable before despawn
/// when starting a fresh chain (`collected == 0`).
const OLDEST_REACHABLE_DIST: f32 = 2600.0;

/// Decode `oWaterRingSpawnerRingsCollected` (SM64 `OBJECT_FIELD_S32(0x49)` at `0x1AC`)
/// from `Obj::raw_1ac` (little-endian two `i16` halves).
#[inline]
pub fn spawner_rings_collected(spawner: &Obj) -> i32 {
    (spawner.raw_1ac[0] as u16 as i32) | ((spawner.raw_1ac[1] as i32) << 16)
}

pub fn generate(b: &St, o: &Obj, out: &mut Vec<Arc<dyn Objective>>) {
    let (ring, manager_bhv, moving) = match o.bhv_name() {
        "bhvMantaRay" => ("bhvMantaRayWaterRing", Some("bhvMantaRayRingManager"), true),
        "bhvJetStreamRingSpawner" => ("bhvJetStreamWaterRing", None, false),
        _ => return,
    };
    // The star the spawner gives is its behParam byte 0 (spawn_default_star
    // copies the spawner's oBehParams).
    let star = (course_of_level(b.level as u32), ((o.beh_params >> 24) & 0xFF) as u8);
    if b.has_star(star.0, star.1) {
        return;
    }
    let underwater = crate::extra::tech::swim::is_swimming_unarmored(b);
    out.push(Arc::new(SwimThrough {
        spawner: Ident::of(o, moving),
        ring,
        manager_bhv,
        zone: b.zone(),
        star,
        underwater,
    }));
}

pub struct SwimThrough {
    spawner: Ident,
    ring: &'static str,
    manager_bhv: Option<&'static str>,
    zone: (u16, u8),
    star: (i16, u8),
    underwater: bool,
}

impl SwimThrough {
    fn rings<'a>(&self, s: &'a St) -> impl Iterator<Item = &'a Obj> + 'a {
        let ring = self.ring;
        let here = s.zone() == self.zone;
        s.objects().iter().filter(move |o| here && o.bhv_name() == ring)
    }

    /// `(rings_collected, last_ring_index)` read from the spawner and its ring manager.
    fn chain_state(&self, s: &St) -> Option<(i32, i32)> {
        let sp = self.spawner.find(s)?;
        let collected = spawner_rings_collected(sp);
        let last = match self.manager_bhv {
            Some(mbhv) => s.objects().iter().find(|o| o.bhv_name() == mbhv).map_or(sp.value, |m| m.value),
            None => sp.value,
        };
        Some((collected, last))
    }

    /// Where the ring check measures Mario from (water_ring_calc_mario_dist).
    fn probe(s: &St) -> [f32; 3] {
        [s.pos[0], s.pos[1] + 80.0, s.pos[2]]
    }

    /// The exact target uncollected ring for consecutive chain progress:
    /// - When `collected > 0`: strictly `oWaterRingIndex == last + 1`.
    /// - When `collected == 0`: oldest still-reachable ring (lowest `oWaterRingIndex`
    ///   within `OLDEST_REACHABLE_DIST`), falling back to nearest open ring.
    fn target_ring<'a>(&self, s: &'a St) -> Option<(&'a Obj, f32)> {
        let p = Self::probe(s);
        let open: Vec<(&'a Obj, f32)> = self
            .rings(s)
            .filter(|o| o.action == 0)
            .map(|o| (o, dist(o.pos, p)))
            .collect();
        if open.is_empty() {
            return None;
        }
        if let Some((collected, last)) = self.chain_state(s) {
            if collected > 0 {
                let want_idx = last + 1;
                return open
                    .into_iter()
                    .filter(|(o, _)| o.value == want_idx)
                    .min_by(|a, b| a.1.total_cmp(&b.1));
            }
            // Fresh chain (`collected == 0`): pick the oldest (lowest-index) still-reachable ring.
            if let Some(oldest) = open
                .iter()
                .copied()
                .filter(|(_, d)| *d <= OLDEST_REACHABLE_DIST)
                .min_by(|a, b| a.0.value.cmp(&b.0.value).then_with(|| a.1.total_cmp(&b.1)))
            {
                return Some(oldest);
            }
        }
        open.into_iter().min_by(|a, b| a.1.total_cmp(&b.1))
    }
}

impl Objective for SwimThrough {
    /// Dense adds (`OBRRT_DENSE_EVERY=obj`): collecting and fighting: a state every 15 frames, none mid-arc.
    fn dense_keep(&self) -> obrrt_core::DenseKeep {
        obrrt_core::DenseKeep::Every { n: 15, air: false }
    }
    fn kind(&self) -> &'static str {
        "WaterRing::SwimThrough"
    }
    fn key(&self) -> String {
        format!("Rings {:?} {}", self.zone, self.spawner.key())
    }
    fn obj_weight(&self, _b: &St) -> f64 {
        8.0
    }
    fn base_criteria(&self, s: &St) -> bool {
        s.zone() == self.zone && !s.has_star(self.star.0, self.star.1) && self.target_ring(s).is_some()
    }
    fn eta(&self, s: &St, start: &St, _mem: &mut Mem) -> Eta {
        if s.zone() != self.zone {
            return Eta::Lost;
        }
        if s.has_star(self.star.0, self.star.1) {
            return Eta::Done;
        }
        if let (Some((c0, _)), Some((c1, _))) = (self.chain_state(start), self.chain_state(s)) {
            if c1 > c0 {
                return Eta::Done;
            }
            if c0 > 0 && c1 < c0 {
                // Out-of-order ring reset the consecutive chain back to 0!
                return Eta::Lost;
            }
        } else {
            // Fallback when spawner object is absent: any open ring at start now collected.
            let open: Vec<u16> = self.rings(start).filter(|o| o.action == 0).map(|o| o.slot).collect();
            if self.rings(s).any(|o| o.action == 1 && open.contains(&o.slot)) {
                return Eta::Done;
            }
        }
        match self.target_ring(s) {
            Some((o, d)) => {
                let tgt = [o.pos[0], o.pos[1] - 80.0, o.pos[2]];
                Eta::Frames(frames_for(d) + crate::extra::tech::swim::swim_turn_eta(s, tgt))
            }
            None => Eta::Frames(RING_SPAWN_FRAMES),
        }
    }
    fn success_value(&self) -> f64 {
        2.0
    }
    fn ga_budget(&self) -> Option<GaBudget> {
        Some(GaBudget { population: 16, generations: 5, horizon: 200 })
    }
    fn needs_objects(&self) -> bool {
        true
    }
    fn steer_target(&self, s: &St) -> Option<[f32; 3]> {
        self.target_ring(s).map(|(o, _)| [o.pos[0], o.pos[1] - 80.0, o.pos[2]])
    }
    fn pad_overlay(&self) -> Option<PadOverlay> {
        self.underwater.then(crate::extra::tech::swim::breaststroke_overlay)
    }
    fn target_star(&self) -> Option<(i16, u8)> {
        Some(self.star)
    }
    fn exists_in(&self, s: &St) -> bool {
        s.zone() == self.zone && self.spawner.find(s).is_some()
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::extra::tech::swim::ACT_BREASTSTROKE;
    use crate::extra::testkit::{obj, st};
    use obrrt_core::layout::LEVEL_DDD;

    fn mk_spawner(collected: i32, last_idx: i32) -> Obj {
        let mut sp = obj("bhvJetStreamRingSpawner", 1, [0.0, -3000.0, 0.0], 0, 0);
        sp.beh_params = 3 << 24; // DDD S4 (index 3)
        sp.value = last_idx;
        sp.raw_1ac[0] = (collected & 0xFFFF) as i16;
        sp.raw_1ac[1] = ((collected >> 16) & 0xFFFF) as i16;
        sp
    }

    fn mk_ring(slot: u16, pos: [f32; 3], idx: i32, action: i32) -> Obj {
        let mut r = obj("bhvJetStreamWaterRing", slot, pos, action, 0);
        r.value = idx;
        r
    }

    #[test]
    fn water_ring_targets_oldest_when_zero_and_strictly_next_consecutive_when_active() {
        // 1. collected == 0: ring #1 (older, farther at d=900u) vs ring #2 (newer, closer at d=300u).
        //    Must target oldest reachable ring #1 instead of skipping it for newer ring #2!
        let sp0 = mk_spawner(0, 0);
        let r1 = mk_ring(10, [0.0, -2100.0, 0.0], 1, 0);
        let r2 = mk_ring(11, [0.0, -2700.0, 0.0], 2, 0);
        let mut s0 = st(LEVEL_DDD, [0.0, -3000.0, 0.0], vec![sp0.clone(), r1.clone(), r2.clone()]);
        s0.action = ACT_BREASTSTROKE;
        s0.water_level = 0;

        let mut out = Vec::new();
        generate(&s0, &sp0, &mut out);
        assert_eq!(out.len(), 1);
        let dir = &out[0];
        assert_eq!(dir.target_star(), Some((9, 3)));
        assert!(dir.pad_overlay().is_some(), "underwater WaterRing::SwimThrough must attach breaststroke overlay");
        assert_eq!(
            dir.steer_target(&s0),
            Some([0.0, -2180.0, 0.0]),
            "collected=0 must prefer oldest reachable ring #1 over closer newer ring #2"
        );

        // 2. collected == 1, last == 1: ring #2 (farther) and ring #3 (closer!).
        //    MUST target strictly index == last + 1 == 2, NEVER ring #3!
        let sp1 = mk_spawner(1, 1);
        let r2_far = mk_ring(11, [0.0, -1800.0, 0.0], 2, 0);
        let r3_near = mk_ring(12, [0.0, -2800.0, 0.0], 3, 0);
        let mut s1 = st(LEVEL_DDD, [0.0, -3000.0, 0.0], vec![sp1, r2_far.clone(), r3_near.clone()]);
        s1.action = ACT_BREASTSTROKE;
        s1.water_level = 0;
        assert_eq!(
            dir.steer_target(&s1),
            Some([0.0, -1880.0, 0.0]),
            "collected=1, last=1 must strictly target ring #2 (last+1), not closer ring #3"
        );

        // Collecting ring #2 increments collected 1 -> 2 => Eta::Done!
        let sp2 = mk_spawner(2, 2);
        let mut s2 = st(LEVEL_DDD, [0.0, -1880.0, 0.0], vec![sp2, mk_ring(11, [0.0, -1800.0, 0.0], 2, 1), r3_near.clone()]);
        s2.action = ACT_BREASTSTROKE;
        assert_eq!(dir.eta(&s2, &s1, &mut Mem::default()), Eta::Done);

        // Taking ring #3 out of order resets collected 1 -> 0 => Eta::Lost!
        let sp_reset = mk_spawner(0, 1);
        let mut s_bad = st(LEVEL_DDD, [0.0, -2880.0, 0.0], vec![sp_reset, r2_far, mk_ring(12, [0.0, -2800.0, 0.0], 3, 1)]);
        s_bad.action = ACT_BREASTSTROKE;
        assert_eq!(dir.eta(&s_bad, &s1, &mut Mem::default()), Eta::Lost);
    }
}
