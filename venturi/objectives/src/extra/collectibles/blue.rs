//! The blue coin switch and the blue coins it reveals (blue_coin.inc.c).
//!
//! `BlueCoinSwitch::Press`: the switch (bhvBlueCoinSwitch) only reacts to
//! Mario standing on it in ACT_GROUND_POUND_LAND; it then recedes
//! (action 1) and ticks (action 2) for 240 frames, during which its
//! bhvHiddenBlueCoins are tangible (action 2), each worth 5 coins.
//!
//! `HiddenBlueCoin::Collect`: one of those coins, attempted only from states
//! where it is out (`Coin::Collect` would also chase it while it is still
//! invisible and intangible, action 1).

use obrrt_core::buttons::{A_BUTTON, Z_TRIG};
use obrrt_core::layout::ACT_FLAG_AIR;
use obrrt_core::{Eta, GaBudget, Mem, Obj, ObjId, Objective, St, frames_for};

use super::common::{find, gone};

/// object_constants.h.
pub const BLUE_COIN_SWITCH_ACT_IDLE: i32 = 0;
pub const HIDDEN_BLUE_COIN_ACT_ACTIVE: i32 = 2;

/// sm64.h.
const ACT_GROUND_POUND: u32 = 0x008008A9;
const ACT_GROUND_POUND_LAND: u32 = 0x0080023C;

/// Horizontal distance within which Mario counts as over the switch (its
/// collision is a ~100-unit-wide square once scaled 3x).
const OVER: f32 = 90.0;

/// Next to the switch to the pound landing on it: a jump (~10), the
/// pound's 10-frame spin and the drop (act_ground_pound).
const POUND_FRAMES: f64 = 25.0;
/// Mid-pound over it to the landing (the rest of the spin, the drop).
const POUND_FALL_FRAMES: f64 = 8.0;

pub struct Press {
    id: ObjId,
    zone: (u16, u8),
    pos: [f32; 3],
}

impl Press {
    pub fn new(b: &St, o: &Obj) -> Press {
        Press { id: o.id, zone: b.zone(), pos: o.pos }
    }

    fn idle<'a>(&self, s: &'a St) -> Option<&'a Obj> {
        find(s, self.zone, self.id).filter(|o| o.action == BLUE_COIN_SWITCH_ACT_IDLE)
    }
}

impl Objective for Press {
    /// Dense adds (`OBRRT_DENSE_EVERY=obj`): collecting and fighting: a state every 15 frames, none mid-arc.
    fn dense_keep(&self) -> obrrt_core::DenseKeep {
        obrrt_core::DenseKeep::Every { n: 15, air: false }
    }
    fn kind(&self) -> &'static str {
        "BlueCoinSwitch::Press"
    }
    fn key(&self) -> String {
        format!("BlueSwitch {:?} {}", self.zone, self.id)
    }
    fn obj_weight(&self, _b: &St) -> f64 {
        5.0
    }
    fn base_criteria(&self, s: &St) -> bool {
        self.idle(s).is_some()
    }
    fn ga_budget(&self) -> Option<GaBudget> {
        Some(GaBudget { population: 16, generations: 5, horizon: 150 })
    }
    fn eta(&self, s: &St, _start: &St, _mem: &mut Mem) -> Eta {
        if s.zone() != self.zone {
            return Eta::Lost;
        }
        // Receding or ticking, or already deleted after its timer.
        if s.alive() && (gone(s, self.zone, self.id) || find(s, self.zone, self.id).is_some_and(|o| o.action > BLUE_COIN_SWITCH_ACT_IDLE)) {
            return Eta::Done;
        }
        // Pounding while over it (v1's progress bonus), else the approach and
        // a whole pound.
        if matches!(s.action, ACT_GROUND_POUND | ACT_GROUND_POUND_LAND) && s.hdist(self.pos) < OVER * 1.5 {
            return Eta::Frames(POUND_FALL_FRAMES);
        }
        Eta::Frames(frames_for(s.dist(self.pos)) + POUND_FRAMES)
    }
    fn success_value(&self) -> f64 {
        3.0
    }
    fn needs_objects(&self) -> bool {
        true
    }
    fn arrival(&self, _s: &St) -> obrrt_core::Arrival {
        obrrt_core::Arrival::Stop
    }
    fn steer_target(&self, s: &St) -> Option<[f32; 3]> {
        Some(self.idle(s).map_or(self.pos, |o| o.pos))
    }
    fn steer_button(&self, s: &St) -> u16 {
        let Some(o) = self.idle(s) else { return 0 };
        if s.hdist(o.pos) > OVER {
            return 0;
        }
        // Over it: jump if standing, pound if in the air above it.
        if s.action_has(ACT_FLAG_AIR) {
            if s.pos[1] > o.pos[1] { Z_TRIG } else { 0 }
        } else {
            A_BUTTON
        }
    }
    fn exists_in(&self, s: &St) -> bool {
        self.base_criteria(s)
    }
}

pub struct Collect {
    id: ObjId,
    zone: (u16, u8),
    pos: [f32; 3],
}

impl Collect {
    pub fn new(b: &St, o: &Obj) -> Collect {
        Collect { id: o.id, zone: b.zone(), pos: o.pos }
    }
}

impl Objective for Collect {
    /// Dense adds (`OBRRT_DENSE_EVERY=obj`): collecting and fighting: a state every 15 frames, none mid-arc.
    fn dense_keep(&self) -> obrrt_core::DenseKeep {
        obrrt_core::DenseKeep::Every { n: 15, air: false }
    }
    fn kind(&self) -> &'static str {
        "HiddenBlueCoin::Collect"
    }
    fn key(&self) -> String {
        format!("HiddenBlue {:?} {}", self.zone, self.id)
    }
    fn obj_weight(&self, _b: &St) -> f64 {
        4.0
    }
    fn base_criteria(&self, s: &St) -> bool {
        find(s, self.zone, self.id).is_some_and(|o| o.action == HIDDEN_BLUE_COIN_ACT_ACTIVE)
    }
    fn ga_budget(&self) -> Option<GaBudget> {
        // The coins blink out 240 frames after the press.
        Some(GaBudget { population: 16, generations: 5, horizon: 120 })
    }
    fn eta(&self, s: &St, start: &St, _mem: &mut Mem) -> Eta {
        if s.zone() != self.zone {
            return Eta::Lost;
        }
        // Gone with the coin count up; it also vanishes when the switch's
        // timer runs out, without the coins.
        if gone(s, self.zone, self.id) {
            return if s.coins > start.coins { Eta::Done } else { Eta::Lost };
        }
        Eta::Frames(frames_for(s.dist(self.pos)))
    }
    fn success_value(&self) -> f64 {
        2.0
    }
    fn needs_objects(&self) -> bool {
        true
    }
    fn steer_target(&self, _s: &St) -> Option<[f32; 3]> {
        Some(self.pos)
    }
    fn exists_in(&self, s: &St) -> bool {
        self.base_criteria(s)
    }
}

/// `BlueCoinSwitch::Run` (with `OBRRT_TWOSTAR=1`, in a course whose 100-coin star is missing): every blue coin a
/// pressed switch has out, in one go. The switch gives them 240 frames (blue_coin.inc.c) and then deletes both, so
/// a press that gets some of the coins loses the others for good: JRB's blue switch (six coins, 30 of a total
/// of 101 for the 100-coin star) was pressed in t1's leg 5 and 4 of 6 coins taken, the star then out of reach
/// (t1 steps 535-547, 94 coins). `Collect` goes for one coin at a time; this one's ETA is the walk through all of
/// them (nearest first), `Done` when all are in, `Lost` when one is gone without its coins.
pub struct Run {
    zone: (u16, u8),
    n: usize,
}

fn out_coins(s: &St) -> Vec<[f32; 3]> {
    s.objects().iter().filter(|o| o.bhv_name() == "bhvHiddenBlueCoin" && o.action == HIDDEN_BLUE_COIN_ACT_ACTIVE).map(|o| o.pos).collect()
}

impl Run {
    pub fn new(b: &St) -> Option<Run> {
        if !crate::extra::missions::twostar::goal_on(b) || b.objects.is_none() {
            return None;
        }
        let n = out_coins(b).len();
        (n > 0).then_some(Run { zone: b.zone(), n })
    }
}

impl Objective for Run {
    fn dense_keep(&self) -> obrrt_core::DenseKeep {
        obrrt_core::DenseKeep::Every { n: 15, air: false }
    }
    fn kind(&self) -> &'static str {
        "BlueCoinSwitch::Run"
    }
    fn key(&self) -> String {
        format!("BlueRun {:?}", self.zone)
    }
    fn obj_weight(&self, _b: &St) -> f64 {
        8.0
    }
    fn base_criteria(&self, s: &St) -> bool {
        s.zone() == self.zone && !out_coins(s).is_empty()
    }
    fn ga_budget(&self) -> Option<GaBudget> {
        Some(GaBudget { population: 16, generations: 5, horizon: 240 })
    }
    fn eta(&self, s: &St, start: &St, _mem: &mut Mem) -> Eta {
        if s.zone() != self.zone || !s.alive() || s.objects.is_none() {
            return Eta::Lost;
        }
        let mut left = out_coins(s);
        if left.is_empty() {
            // All taken (5 coins each), else they ran out.
            return if s.coins >= start.coins + 5 * self.n as i16 { Eta::Done } else { Eta::Lost };
        }
        // A coin gone with no coins for it (the 240 frames ran out).
        if s.coins < start.coins + 5 * (self.n - left.len()) as i16 {
            return Eta::Lost;
        }
        let (mut at, mut d) = (s.pos, 0.0);
        while !left.is_empty() {
            let i = (0..left.len()).min_by(|&i, &j| obrrt_core::dist(at, left[i]).total_cmp(&obrrt_core::dist(at, left[j]))).unwrap();
            d += obrrt_core::dist(at, left[i]);
            at = left.swap_remove(i);
        }
        Eta::Frames(frames_for(d))
    }
    fn success_value(&self) -> f64 {
        4.0
    }
    fn needs_objects(&self) -> bool {
        true
    }
    fn steer_target(&self, s: &St) -> Option<[f32; 3]> {
        out_coins(s).into_iter().min_by(|a, b| s.dist(*a).total_cmp(&s.dist(*b)))
    }
    fn exists_in(&self, s: &St) -> bool {
        self.base_criteria(s)
    }
}

/// `BlueCoinSwitch::Chain`: unified 240-frame Press + greedy TSP sweep of ALL
/// `bhvHiddenBlueCoin`s revealed by an idle `bhvBlueCoinSwitch`, eliminating the
/// cold handoff between `BlueCoinSwitch::Press` and `HiddenBlueCoin::Collect`!
pub struct Chain {
    id: ObjId,
    zone: (u16, u8),
    pos: [f32; 3],
    n_blues: usize,
}

fn all_hidden_blues(s: &St) -> Vec<[f32; 3]> {
    s.objects()
        .iter()
        .filter(|o| o.bhv_name() == "bhvHiddenBlueCoin")
        .map(|o| o.pos)
        .collect()
}

fn tsp_dist(mut at: [f32; 3], mut pts: Vec<[f32; 3]>) -> f32 {
    let mut d = 0.0;
    while !pts.is_empty() {
        let i = (0..pts.len())
            .min_by(|&i, &j| obrrt_core::dist(at, pts[i]).total_cmp(&obrrt_core::dist(at, pts[j])))
            .unwrap();
        d += obrrt_core::dist(at, pts[i]);
        at = pts.swap_remove(i);
    }
    d
}

impl Chain {
    pub fn new(b: &St, o: &Obj) -> Option<Chain> {
        if o.action != BLUE_COIN_SWITCH_ACT_IDLE {
            return None;
        }
        if (1..=15).contains(&b.course) && b.has_star(b.course, 6) {
            return None;
        }
        let n_blues = all_hidden_blues(b).len();
        (n_blues > 0).then_some(Chain { id: o.id, zone: b.zone(), pos: o.pos, n_blues })
    }

    fn idle<'a>(&self, s: &'a St) -> Option<&'a Obj> {
        find(s, self.zone, self.id).filter(|o| o.action == BLUE_COIN_SWITCH_ACT_IDLE)
    }
}

impl Objective for Chain {
    fn dense_keep(&self) -> obrrt_core::DenseKeep {
        obrrt_core::DenseKeep::Every { n: 10, air: false }
    }
    fn precision(&self) -> obrrt_core::Precision {
        obrrt_core::Precision::Precise
    }
    fn kind(&self) -> &'static str {
        "BlueCoinSwitch::Chain"
    }
    fn key(&self) -> String {
        format!("BlueChain {:?} {}", self.zone, self.id)
    }
    fn obj_weight(&self, b: &St) -> f64 {
        if crate::extra::missions::twostar::goal_on(b) { 14.0 } else { 9.0 }
    }
    fn base_criteria(&self, s: &St) -> bool {
        self.idle(s).is_some()
    }
    fn ga_budget(&self) -> Option<GaBudget> {
        Some(GaBudget { population: 20, generations: 6, horizon: 240 })
    }
    fn eta(&self, s: &St, start: &St, _mem: &mut Mem) -> Eta {
        if s.zone() != self.zone || !s.alive() || s.objects.is_none() {
            return Eta::Lost;
        }
        let pressed = gone(s, self.zone, self.id)
            || find(s, self.zone, self.id).is_some_and(|o| o.action > BLUE_COIN_SWITCH_ACT_IDLE);
        let gained = (s.coins - start.coins).max(0);
        if pressed {
            let active = out_coins(s);
            if active.is_empty() {
                return if gained >= 5 * self.n_blues as i16 || s.coins >= 100 {
                    Eta::Done
                } else {
                    Eta::Lost
                };
            }
            let collected = self.n_blues.saturating_sub(active.len());
            if gained < 5 * collected as i16 && s.coins < 100 {
                return Eta::Lost;
            }
            return Eta::Frames(frames_for(tsp_dist(s.pos, active)));
        }
        let blues = all_hidden_blues(s);
        let sweep_eta = frames_for(tsp_dist(self.pos, blues));
        if matches!(s.action, ACT_GROUND_POUND | ACT_GROUND_POUND_LAND) && s.hdist(self.pos) < OVER * 1.5 {
            return Eta::Frames(POUND_FALL_FRAMES + sweep_eta);
        }
        Eta::Frames(frames_for(s.dist(self.pos)) + POUND_FRAMES + sweep_eta)
    }
    fn success_value(&self) -> f64 {
        6.0
    }
    fn needs_objects(&self) -> bool {
        true
    }
    fn steer_target(&self, s: &St) -> Option<[f32; 3]> {
        if let Some(sw) = self.idle(s) {
            return Some(sw.pos);
        }
        out_coins(s).into_iter().min_by(|a, b| s.dist(*a).total_cmp(&s.dist(*b)))
    }
    fn steer_button(&self, s: &St) -> u16 {
        let Some(o) = self.idle(s) else { return 0 };
        if s.hdist(o.pos) > OVER {
            return 0;
        }
        if s.action_has(ACT_FLAG_AIR) {
            if s.pos[1] > o.pos[1] { Z_TRIG } else { 0 }
        } else {
            A_BUTTON
        }
    }
    fn exists_in(&self, s: &St) -> bool {
        self.base_criteria(s)
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::extra::testkit::{obj, st};

    #[test]
    fn blue_switch_chain_sweeps_press_and_all_hidden_blues() {
        let sw = obj("bhvBlueCoinSwitch", 1, [100.0, 0.0, 0.0], BLUE_COIN_SWITCH_ACT_IDLE, 0);
        let b1 = obj("bhvHiddenBlueCoin", 2, [300.0, 0.0, 0.0], 1, 0);
        let b2 = obj("bhvHiddenBlueCoin", 3, [600.0, 0.0, 0.0], 1, 0);
        let mut s0 = st(obrrt_core::layout::LEVEL_WF, [0.0, 0.0, 0.0], vec![sw.clone(), b1, b2]);
        s0.course = 2;
        let ch = Chain::new(&s0, &sw).expect("chain should build for idle switch + 2 blues");
        let e0 = ch.eta(&s0, &s0, &mut Mem::default()).frames();

        let sw_act = obj("bhvBlueCoinSwitch", 1, [100.0, 0.0, 0.0], 2, 0);
        let b1_act = obj("bhvHiddenBlueCoin", 2, [300.0, 0.0, 0.0], HIDDEN_BLUE_COIN_ACT_ACTIVE, 0);
        let b2_act = obj("bhvHiddenBlueCoin", 3, [600.0, 0.0, 0.0], HIDDEN_BLUE_COIN_ACT_ACTIVE, 0);
        let mut s1 = st(obrrt_core::layout::LEVEL_WF, [100.0, 0.0, 0.0], vec![sw_act, b1_act, b2_act]);
        s1.course = 2;
        let e1 = ch.eta(&s1, &s0, &mut Mem::default()).frames();
        assert!(e1 < e0, "pressing switch must reduce Chain ETA: {e0} -> {e1}");

        let mut s_done = st(obrrt_core::layout::LEVEL_WF, [600.0, 0.0, 0.0], vec![]);
        s_done.course = 2;
        s_done.coins = 10;
        assert_eq!(ch.eta(&s_done, &s0, &mut Mem::default()), Eta::Done);
    }
}
