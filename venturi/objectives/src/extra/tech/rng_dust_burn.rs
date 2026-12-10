//! `Rng::DustBurn` (`OBRRT_TECH` name `rngdustburn`, `Tag::Movement`):
//! deliberate, bounded RNG-call burner for hub stitching.
//!
//! `Rng::Toggle` only twiddles tiny stick/neutral tweaks; it went `20/0` trying
//! to burn `+24..+32` calls in the `L26` BBH courtyard. `Rng::DustBurn` instead
//! commits to a short (`2..8f`) dust-producing burst — a 180° braking skid
//! (`ACT_BRAKING`/`ACT_TURNING_AROUND`), a `Z` crouch slide (`ACT_CROUCH_SLIDE`),
//! or a short-hop landing (`ACT_JUMP_LAND`) — while staying on a leash around
//! where it started (the painting / cage approach), and completes once
//! `gRandomSeed16` advanced `>= MIN_BURN_CALLS` calls along the RNG cycle, or
//! hits one of the `--rng-targets` seeds.
//!
//! Generated only when `--rng-targets` is active, or in the castle hubs where
//! entry RNG is decided (`L6` Inside Castle, `L26` Courtyard). Pair it with the
//! `HubDustLane` lens so the slower dust-burning walks keep their own cells.

use std::sync::Arc;

use obrrt_core::layout::{ACT_FLAG_AIR, ACT_FLAG_SWIMMING};
use obrrt_core::rng::calls_between;
use obrrt_core::{Eta, GaBudget, Mem, Objective, St, buttons};

use super::rng_grind::{has_rng_targets, lfsr_ladder_pen, rng_target_dist};

const ACT_WALKING: u32 = 0x0400_0440;

/// RNG calls a burst must burn before it counts as done (`+12` is ~2 dust puffs).
pub const MIN_BURN_CALLS: u32 = 12;
/// Leash radius around the start position (stay in range of the painting/cage).
pub const LEASH: f32 = 450.0;
const HORIZON: usize = 24;

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum BurnMode {
    /// 180° stick reversal at speed -> `ACT_TURNING_AROUND`/`ACT_BRAKING` skid dust.
    Skid,
    /// `Z` while walking -> `ACT_CROUCH_SLIDE` dust.
    CrouchSlide,
    /// `A` tap -> short hop -> `ACT_JUMP_LAND` landing dust.
    HopLand,
}

/// Hubs where entry RNG is decided before the painting/cage fade.
#[inline]
pub fn is_dust_burn_hub(level: u16) -> bool {
    matches!(level, 6 | 26)
}

pub struct RngDustBurn {
    zone: (u16, u8),
    anchor: [f32; 3],
    yaw: i16,
    start_rng: u16,
    mode: BurnMode,
}

impl RngDustBurn {
    pub fn generate_level(b: &St, out: &mut Vec<Arc<dyn Objective>>) {
        if !(has_rng_targets() || is_dust_burn_hub(b.level)) {
            return;
        }
        if b.modal() || !b.alive() || !b.controllable() || b.action_has(ACT_FLAG_AIR) || b.action_has(ACT_FLAG_SWIMMING) {
            return;
        }
        let mode = if b.forward_vel >= 16.0 {
            BurnMode::Skid
        } else if b.forward_vel >= 6.0 {
            BurnMode::CrouchSlide
        } else {
            BurnMode::HopLand
        };
        out.push(Arc::new(RngDustBurn::new(b, mode)));
    }

    pub fn new(b: &St, mode: BurnMode) -> Self {
        RngDustBurn { zone: b.zone(), anchor: b.pos, yaw: b.yaw, start_rng: b.rng_seed, mode }
    }

    pub fn mode(&self) -> BurnMode {
        self.mode
    }

    /// RNG calls burned since the start (`0` when off-cycle and unchanged).
    pub fn burned(&self, s: &St) -> u32 {
        calls_between(self.start_rng, s.rng_seed).unwrap_or((s.rng_seed != self.start_rng) as u32)
    }

    /// v102 LFSR ladder (runtime `--rng-targets` active): `Done` on an exact
    /// target hit, or after `>= MIN_BURN_CALLS` burned that moved strictly closer
    /// to the nearest target without overshooting it; `Lost` once a burst
    /// overshoots every target (the forward distance wraps to `~65k`). The ETA
    /// decreases monotonically with the exact forward LFSR distance.
    fn ladder_eta(&self, rng: u16, burned: u32, leash: f32, leash_pen: f64) -> Eta {
        let d0 = rng_target_dist(self.start_rng);
        let d = rng_target_dist(rng);
        let on_leash = leash <= LEASH;
        if d == Some(0) && on_leash {
            return Eta::Done;
        }
        if let (Some(d0), Some(d)) = (d0, d) {
            let overshoot = burned > d0;
            if overshoot {
                return Eta::Lost;
            }
            if burned >= MIN_BURN_CALLS && d < d0 && on_leash {
                return Eta::Done;
            }
        }
        let rem = MIN_BURN_CALLS.saturating_sub(burned) as f64 / 2.0;
        Eta::Frames(rem.min(4.0) + lfsr_ladder_pen(d, 30.0) + leash_pen + 1.0)
    }

    fn leash_dist(&self, s: &St) -> f32 {
        let dx = s.pos[0] - self.anchor[0];
        let dz = s.pos[2] - self.anchor[2];
        (dx * dx + dz * dz).sqrt()
    }
}

impl Objective for RngDustBurn {
    fn kind(&self) -> &'static str {
        "Rng::DustBurn"
    }

    fn key(&self) -> String {
        format!("RngDustBurn {:?} {:?} {:04x}", self.zone, self.mode, self.start_rng)
    }

    fn obj_weight(&self, _b: &St) -> f64 {
        // Modest default; atlases boost it per hub window (`"Rng::DustBurn": 3.0`).
        if has_rng_targets() { 3.0 } else { 0.4 }
    }

    fn base_criteria(&self, s: &St) -> bool {
        s.zone() == self.zone && !s.modal() && s.alive() && s.controllable()
    }

    fn ga_budget(&self) -> Option<GaBudget> {
        Some(GaBudget { population: 10, generations: 3, horizon: HORIZON })
    }

    fn eta(&self, s: &St, _start: &St, _mem: &mut Mem) -> Eta {
        if s.zone() != self.zone || !s.alive() {
            return Eta::Lost;
        }
        let leash = self.leash_dist(s);
        if leash > 2.0 * LEASH {
            return Eta::Lost;
        }
        let burned = self.burned(s);
        let leash_pen = ((leash - LEASH).max(0.0) / 32.0) as f64;
        if has_rng_targets() {
            return self.ladder_eta(s.rng_seed, burned, leash, leash_pen);
        }
        if burned >= MIN_BURN_CALLS && leash <= LEASH {
            return Eta::Done;
        }
        let rem = MIN_BURN_CALLS.saturating_sub(burned) as f64 / 2.0;
        Eta::Frames(rem + leash_pen + 1.0)
    }

    fn steer_target(&self, s: &St) -> Option<[f32; 3]> {
        if self.leash_dist(s) > LEASH * 0.8 {
            return Some(self.anchor);
        }
        let ang = |yaw: i16| yaw as f32 * std::f32::consts::TAU / 65536.0;
        let a = match self.mode {
            // Reverse the stick against Mario's current facing: skid every time he turns.
            BurnMode::Skid => ang(s.yaw) + std::f32::consts::PI,
            BurnMode::CrouchSlide | BurnMode::HopLand => ang(self.yaw),
        };
        Some([s.pos[0] + 600.0 * a.sin(), s.pos[1], s.pos[2] + 600.0 * a.cos()])
    }

    fn steer_button(&self, s: &St) -> u16 {
        let grounded = !s.action_has(ACT_FLAG_AIR) && !s.action_has(ACT_FLAG_SWIMMING);
        match self.mode {
            BurnMode::CrouchSlide if grounded && s.action == ACT_WALKING && s.forward_vel >= 6.0 => buttons::Z_TRIG,
            BurnMode::HopLand if grounded && s.prev_button & buttons::A_BUTTON == 0 => buttons::A_BUTTON,
            _ => 0,
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::extra::testkit::st;
    use obrrt_core::rng::random_u16;

    fn advance(seed: u16, n: u32) -> u16 {
        (0..n).fold(seed, |s, _| random_u16(s))
    }

    fn hub(level: u16, fv: f32) -> St {
        let mut s = st(level as u32, [0.0, 0.0, 0.0], vec![]);
        s.action = ACT_WALKING;
        s.forward_vel = fv;
        s.rng_seed = advance(0, 500);
        s
    }

    #[test]
    fn dust_burn_is_selected_only_in_hubs_with_mode_by_speed() {
        for (fv, mode) in [(30.0, BurnMode::Skid), (10.0, BurnMode::CrouchSlide), (0.0, BurnMode::HopLand)] {
            let mut out = Vec::new();
            RngDustBurn::generate_level(&hub(26, fv), &mut out);
            assert_eq!(out.len(), 1);
            assert_eq!(out[0].kind(), "Rng::DustBurn");
            assert!(out[0].key().contains(&format!("{mode:?}")), "fv {fv} -> {mode:?}");
        }
        let mut out = Vec::new();
        RngDustBurn::generate_level(&hub(6, 30.0), &mut out);
        assert_eq!(out.len(), 1, "L6 inside castle is a hub");
        if !has_rng_targets() {
            let mut out = Vec::new();
            RngDustBurn::generate_level(&hub(14, 30.0), &mut out);
            assert!(out.is_empty(), "no DustBurn inside courses without --rng-targets");
        }
        // Not while airborne.
        let mut air = hub(26, 30.0);
        air.action = 0x0300_0880;
        let mut out = Vec::new();
        RngDustBurn::generate_level(&air, &mut out);
        assert!(out.is_empty());
    }

    #[test]
    fn dust_burn_steers_into_skid_crouch_slide_and_hop() {
        let s = hub(26, 30.0);
        let skid = RngDustBurn::new(&s, BurnMode::Skid);
        let t = skid.steer_target(&s).unwrap();
        assert!(t[2] < s.pos[2] - 500.0, "yaw 0 faces +z, skid steers to -z (180° reversal)");
        assert_eq!(skid.steer_button(&s), 0);

        let s10 = hub(26, 10.0);
        let crouch = RngDustBurn::new(&s10, BurnMode::CrouchSlide);
        assert_eq!(crouch.steer_button(&s10), buttons::Z_TRIG);

        let s0 = hub(26, 0.0);
        let hop = RngDustBurn::new(&s0, BurnMode::HopLand);
        assert_eq!(hop.steer_button(&s0), buttons::A_BUTTON);
        let mut held = s0.clone();
        held.prev_button = buttons::A_BUTTON;
        assert_eq!(hop.steer_button(&held), 0, "release A between hops");

        // Leash: beyond 0.8*LEASH it steers back to the anchor.
        let mut far = s.clone();
        far.pos = [LEASH, 0.0, 0.0];
        assert_eq!(skid.steer_target(&far), Some(s.pos));
    }

    #[test]
    fn dust_burn_completes_after_min_burn_calls_on_leash() {
        let s0 = hub(26, 30.0);
        let d = RngDustBurn::new(&s0, BurnMode::Skid);
        let mut mem = Mem::default();
        assert!(matches!(d.eta(&s0, &s0, &mut mem), Eta::Frames(_)));

        let mut few = s0.clone();
        few.rng_seed = advance(s0.rng_seed, 5);
        assert_eq!(d.burned(&few), 5);
        let (Eta::Frames(a), Eta::Frames(b)) = (d.eta(&s0, &s0, &mut mem), d.eta(&few, &s0, &mut mem)) else {
            panic!("not done after 5 calls");
        };
        assert!(b < a, "progress: burning calls lowers the eta");

        let mut enough = s0.clone();
        enough.rng_seed = advance(s0.rng_seed, MIN_BURN_CALLS);
        assert_eq!(d.eta(&enough, &s0, &mut mem), Eta::Done);

        // Burned enough but wandered off the leash: not done; far off: lost.
        let mut off = enough.clone();
        off.pos = [LEASH * 1.5, 0.0, 0.0];
        assert!(matches!(d.eta(&off, &s0, &mut mem), Eta::Frames(_)));
        off.pos = [LEASH * 3.0, 0.0, 0.0];
        assert_eq!(d.eta(&off, &s0, &mut mem), Eta::Lost);

        // Zone change: lost.
        let mut other = enough.clone();
        other.level = 6;
        assert_eq!(d.eta(&other, &s0, &mut mem), Eta::Lost);
    }

    #[test]
    fn dust_burn_ladder_eta_is_monotone_and_never_overshoots() {
        // Pure ladder helpers (the runtime target OnceLock is never set in unit tests).
        let target = 0xba8du16;
        let back = |n: u32| {
            // The seed `n` calls before `target`.
            let mut s = 0u16;
            let ti = obrrt_core::rng::cycle_index(target).unwrap();
            let want = (ti + obrrt_core::rng::RNG_CYCLE_LEN - n) % obrrt_core::rng::RNG_CYCLE_LEN;
            for _ in 0..want {
                s = random_u16(s);
            }
            s
        };
        let mut prev = f64::INFINITY;
        for d in [43u32, 27, 11, 3, 0] {
            let seed = back(d);
            let dist = obrrt_core::rng::min_lfsr_forward_dist(seed, &[target]);
            assert_eq!(dist, Some(d));
            let pen = lfsr_ladder_pen(dist, 30.0);
            assert!(pen < prev, "ladder pen strictly decreases: d={d} pen={pen} prev={prev}");
            prev = pen;
        }
        assert_eq!(lfsr_ladder_pen(Some(0), 30.0), 0.0);
        assert_eq!(obrrt_core::rng::lfsr_forward_dist(0x1f67, 0xba8d), Some(43));
    }

    #[test]
    fn dust_burn_generated_in_l6a2_and_l26a1() {
        for (level, area) in [(6u16, 2u8), (26, 1)] {
            let mut s = hub(level, 30.0);
            s.area = area;
            let mut out = Vec::new();
            RngDustBurn::generate_level(&s, &mut out);
            assert_eq!(out.len(), 1, "L{level}A{area}");
            assert!(out[0].base_criteria(&s));
            let mut mem = Mem::default();
            assert!(matches!(out[0].eta(&s, &s, &mut mem), Eta::Frames(_)));
        }
    }
}
