//! US random-speed TTC, fast opening with zero delay. Keep the ordinary
//! draw validator as the authority for timing, bob state and ladder parity.
use crate::inverse::{dynamic, dyngeo::pendulum_draw, rng_inv};
use obrrt_core::{
    Eta, Mem, Objective, PadOverlay, PadPolicy, Precision, St,
    buttons::{A_BUTTON, B_BUTTON, Z_TRIG},
    rng,
    target::{BoundDirective, TargetVolume},
};
use std::sync::{Arc, OnceLock};

use dynamic::{FAST_PASS as PASS, FAST_RETURN as RETURN};
const PIN: i32 = PASS - 26;
const SLIDE: u32 = 0x0480_8459;
const FORWARD_ROLLOUT: u32 = 0x0100_08a6;
const LONG_JUMP: u32 = 0x0300_0888;

fn bob(s: &St, slot: u16) -> Option<&obrrt_core::Obj> {
    s.objects()
        .iter()
        .find(|o| o.slot == slot && o.bhv_name() == "bhvTTCPendulum")
}

pub(super) fn bind(s: &St, b: &BoundDirective) -> Option<Box<dyn Objective>> {
    let inner = rng_inv::bind(s, b)?;
    let TargetVolume::TtcFastDraw { slot } = b.target else {
        return Some(inner);
    };
    if !dynamic::fast_return(bob(s, slot)?, s) {
        return Some(inner);
    }
    if s.cam_selection & 4 == 0 {
        return None;
    }
    Some(Box::new(ReturnPin {
        inner,
        slot,
        profile: Arc::default(),
    }))
}

// Calibrate against a pinned trajectory within this one bound objective.
// Store only call counts, never pads or a reference RNG. Variable draws
// by other objects can invalidate a prediction, so it only guides proposals.
#[derive(Default)]
struct Profile {
    remaining: OnceLock<Vec<(i32, u32)>>,
    before_bob: OnceLock<u32>,
}

impl Profile {
    fn observe(&self, states: &[St], slot: u16) {
        let end = states.last().unwrap();
        if self.remaining.get().is_some()
            || !dynamic::on_pin(end)
            || !dynamic::pedro_ready(end, (PASS - RETURN + 1) as u32)
        {
            return;
        }
        self.remaining.get_or_init(|| {
            states
                .iter()
                .filter_map(|s| {
                    Some((
                        bob(s, slot)?.timer,
                        rng::calls_between(s.rng_seed, end.rng_seed)?,
                    ))
                })
                .collect()
        });
    }

    fn delta(&self, t: i32, seed: u16) -> Option<i32> {
        let &(_, left) = self
            .remaining
            .get()?
            .iter()
            .find(|(timer, _)| *timer == t)?;
        let calls = left + *self.before_bob.get()?;
        // Bound the pullback to the micro-adjustment window on either side.
        let mut first = seed;
        for _ in 0..calls.saturating_sub(8) {
            first = rng::random_u16(first);
        }
        for _ in calls..8 {
            first = rng::previous(first).find(|&p| rng::cycle_index(p).is_some())?;
        }
        let mut best = None;
        for ds in -8i32..=8 {
            let d = pendulum_draw(first);
            if (d.accel, d.delay) == (13, 5) && best.is_none_or(|b: i32| ds.abs() < b.abs()) {
                best = Some(ds);
            }
            first = rng::random_u16(first);
        }
        best
    }
}

// Infer intervening object calls only if the observed acceleration and
// delay uniquely identify the draw inside this update.
fn pre_calls(mut seed: u16, end: u16, value: i32) -> Option<u32> {
    let n = rng::calls_between(seed, end)?;
    let mut found = None;
    if n > 32 {
        return None;
    }
    for i in 0..n {
        let d = pendulum_draw(seed);
        if i + u32::from(d.calls) <= n
            && i32::from(d.accel) + 100 * i32::from(d.delay) == value.abs() % 10000
        {
            if found.is_some() {
                return None;
            }
            found = Some(i);
        }
        seed = rng::random_u16(seed);
    }
    found
}

struct ReturnPin {
    inner: Box<dyn Objective>,
    slot: u16,
    profile: Arc<Profile>,
}
impl Objective for ReturnPin {
    fn kind(&self) -> &'static str {
        self.inner.kind()
    }
    fn allows_spatial_snap(&self) -> bool {
        self.inner.allows_spatial_snap()
    }
    fn key(&self) -> String {
        self.inner.key()
    }
    fn obj_weight(&self, s: &St) -> f64 {
        self.inner.obj_weight(s)
    }
    fn needs_objects(&self) -> bool {
        true
    }
    fn precision(&self) -> Precision {
        Precision::Precise
    }
    fn base_criteria(&self, s: &St) -> bool {
        s.cam_selection & 4 != 0 && self.inner.base_criteria(s)
    }
    fn eta(&self, s: &St, start: &St, mem: &mut Mem) -> Eta {
        let Some(o) = bob(s, self.slot) else {
            return Eta::Lost;
        };
        let t = o.timer;
        if s.cam_selection & 4 == 0 || (t >= PIN && !dynamic::on_pin(s)) {
            return Eta::Lost;
        }
        let eta = self.inner.eta(s, start, mem);
        if t == RETURN - 1 && matches!(eta, Eta::Frames(_)) {
            mem.f[0] = 1. + f64::from(s.rng_seed);
        }
        if t == RETURN
            && mem.f[0] > 0.
            && let Some(n) = pre_calls((mem.f[0] - 1.) as u16, s.rng_seed, o.value)
        {
            let _ = self.profile.before_bob.set(n);
        }
        if !matches!(eta, Eta::Frames(_)) {
            return eta;
        }
        // Penalize missing the pin while the GA can still change the
        // approach. Keep both the draw and the deadline as hard gates.
        let distance = s.hdist(dynamic::PEDRO);
        let excess = (s.forward_vel.abs() - 16.).max(0.);
        let miss = (distance - 0.75).max(0.) + excess + (s.pos[1] - dynamic::PEDRO[1]).abs();
        let drift = self
            .profile
            .delta(t, s.rng_seed)
            .map_or(1., |d| f64::from(d.abs()) / 9.);
        Eta::Frames(f64::from(RETURN - t) + f64::from(miss / (miss + 16.)) + drift)
    }
    fn gen0_policies(&self, s: &St) -> Vec<(usize, PadPolicy)> {
        let slot = self.slot;
        if let Some(o) = bob(s, slot)
            && dynamic::recover_pin(s, (PASS - o.timer) as u32).is_some()
        {
            return vec![(
                (RETURN - o.timer) as usize,
                PadPolicy::new(move |states, _| {
                    let st = states.last().unwrap();
                    bob(st, slot)
                        .and_then(|o| dynamic::recover_pin(st, (PASS - o.timer) as u32))
                        .unwrap_or_default()
                }),
            )];
        }
        self.inner.gen0_policies(s)
    }
    fn pad_overlay(&self) -> Option<PadOverlay> {
        let slot = self.slot;
        let profile = self.profile.clone();
        Some(PadOverlay::keyed(move |states, _, mut g| {
            let s = states.last().unwrap();
            let Some(o) = bob(s, slot) else {
                return (g, false);
            };
            let t = o.timer;
            if !(64..RETURN).contains(&t) || s.cam_selection & 4 == 0 {
                return (g, false);
            }
            if t == RETURN - 1 {
                profile.observe(states, slot)
            }
            let ds = profile.delta(t, s.rng_seed).unwrap_or(0);
            // Preserve a viable approach on the calibration pass. A landing
            // correction belongs to the perturbed trajectory only.
            if (ds != 0 || s.action != LONG_JUMP || dynamic::on_pin(s))
                && let Some(p) = dynamic::recover_pin(s, (PASS - t) as u32)
            {
                return (p, false);
            }
            // A whole dust packet overshoots a small residual. Nudge
            // the descending rollout laterally near the ledge instead,
            // keeping the original buttons and exposing the edge to GA.
            if s.action == FORWARD_ROLLOUT && s.vel[1] < 0. {
                if ds != 0
                    && states.len() >= 2
                    && s.forward_vel.abs() < 1.
                    && s.vel[1] < -16.
                    && states[states.len() - 2].vel[1] >= -16.
                {
                    g.stick_x = g.stick_x.saturating_add(4 * ds.signum() as i8);
                }
                return (g, true);
            }
            // A sliding frame is a dust opportunity. Move the jump edge
            // by one frame when a four-call shift would reduce the miss.
            if s.action == SLIDE && g.button & Z_TRIG != 0 && s.prev_button & A_BUTTON == 0 {
                // Allow at least twelve updates for the jump and landing.
                if ds >= 3 && t + 13 < PIN && g.button & A_BUTTON != 0 {
                    g.button &= !A_BUTTON;
                } else if ds <= -3 && s.forward_vel > 10. {
                    g.button |= A_BUTTON;
                }
                return (g, true);
            }
            let edge = (g.button ^ s.prev_button) & (A_BUTTON | B_BUTTON | Z_TRIG) != 0;
            (g, edge || s.action == LONG_JUMP && s.vel[1] < 0.)
        }))
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn observed_update_offsets_and_earlier_call_pullback() {
        for (seed, end, value, before, ds) in
            [(0xe205, 0x14bc, 2613, 2, 1), (0x4046, 0x53f4, 2513, 3, 4)]
        {
            assert_eq!(pre_calls(seed, end, value), Some(before));
            let profile = Profile::default();
            profile.remaining.set(vec![(99, 0), (96, 10)]).unwrap();
            assert_eq!(profile.delta(99, seed), None);
            profile.before_bob.set(before).unwrap();
            assert_eq!(profile.delta(99, seed), Some(ds));
            let mut earlier = seed;
            for _ in 0..10 {
                earlier = rng::previous(earlier)
                    .find(|&p| rng::cycle_index(p).is_some())
                    .unwrap();
            }
            assert_eq!(profile.delta(96, earlier), Some(ds));
            for _ in 0..ds {
                earlier = rng::random_u16(earlier);
            }
            assert_eq!(profile.delta(96, earlier), Some(0));
            assert_eq!(profile.delta(96, rng::random_u16(earlier)), Some(-1));
        }
    }
}
