//! Route-independent RNG feedback. Deltas describe the current stream, not a
//! promise about how many calls a particle effect will consume.
use super::dynamic::{pedro_ready, pedro_setup};
use super::dyngeo::{TTC_SPEED_RANDOM, pendulum_draw};
use crate::extra::tech::rng_grind as dust;
use obrrt_core::{
    Eta, GamePad, Mem, Objective, PadOverlay, PadPolicy, St, buttons,
    rng::{self, RNG_CYCLE_LEN},
    target::{BoundDirective, TargetVolume},
};
use std::sync::OnceLock;

/// Sorted cycle indices let a large predicate basin use two neighbors per tick.
#[derive(Debug)]
struct Basin(Vec<u32>);
impl Basin {
    fn new(seeds: impl IntoIterator<Item = u16>) -> Self {
        let mut indices: Vec<_> = seeds.into_iter().filter_map(rng::cycle_index).collect();
        indices.sort_unstable();
        indices.dedup();
        Self(indices)
    }
    fn delta(&self, seed: u16) -> Option<i32> {
        let i = rng::cycle_index(seed)?;
        let n = self.0.len();
        if n == 0 {
            return None;
        }
        let k = self.0.partition_point(|&j| j < i);
        let forward = (self.0[k % n] + RNG_CYCLE_LEN - i) % RNG_CYCLE_LEN;
        let back = (i + RNG_CYCLE_LEN - self.0[(k + n - 1) % n]) % RNG_CYCLE_LEN;
        Some(if forward <= back {
            forward as i32
        } else {
            -(back as i32)
        })
    }
}

pub fn signed_delta(seed: u16, targets: &[u16]) -> Option<i32> {
    Basin::new(targets.iter().copied()).delta(seed)
}

// The object timer is one ahead of the area frame. The fast swing
// takes 36 updates and the slow return takes 18 more to the pass.
const OPEN: i32 = 64;
const RETURN: i32 = OPEN + 36;
const PASS: i32 = RETURN + 5 + 18;
const PIN: i32 = PASS - 26;

#[derive(Clone, Copy, Debug, PartialEq)]
enum Draw {
    Opening,
    Return(i32), // original opening delay, even after it has counted down
}

impl Draw {
    fn timer(self) -> i32 {
        match self {
            Self::Opening => OPEN,
            Self::Return(d1) => RETURN + d1,
        }
    }

    fn accepts(self, accel: i32, delay: i32) -> bool {
        match self {
            Self::Opening => accel == 42 && matches!(delay, 0 | 5),
            Self::Return(d1) => accel == 13 && delay + d1 == 5,
        }
    }

    fn basin(self) -> &'static Basin {
        static OPENING: OnceLock<Basin> = OnceLock::new();
        static DELAYED: OnceLock<Basin> = OnceLock::new();
        static IMMEDIATE: OnceLock<Basin> = OnceLock::new();
        let cell = match self {
            Self::Opening => &OPENING,
            Self::Return(0) => &DELAYED,
            Self::Return(_) => &IMMEDIATE,
        };
        cell.get_or_init(|| {
            Basin::new((0..=u16::MAX).filter(|&s| {
                let d = pendulum_draw(s);
                self.accepts(d.accel.into(), d.delay.into())
            }))
        })
    }

    fn pending(o: &obrrt_core::Obj) -> Option<Self> {
        if o.timer < OPEN {
            return Some(Self::Opening);
        }
        if o.timer >= RETURN || o.value % 100 != 42 {
            return None;
        }
        // Velocity rises by 42 for 18 updates then falls symmetrically.
        // The sign of the roll disambiguates the two halves of the swing.
        let speed = o.value / 10000;
        let moving = if o.pitch_roll[1] > 0 {
            36 - speed
        } else {
            speed
        };
        let d1 = o.timer - OPEN - moving + o.value / 100 % 100;
        matches!(d1, 0 | 5).then_some(Self::Return(d1))
    }
}

fn bob(s: &St, slot: u16) -> Option<&obrrt_core::Obj> {
    s.objects()
        .iter()
        .find(|o| o.slot == slot && o.bhv_name() == "bhvTTCPendulum")
}

#[derive(Clone, Copy, Debug)]
enum Lever {
    WalkDust,
    Wiggle2,
    DustKick,
    Skid,
    CrouchSlide,
    Snow,
}
fn perturb(s: &St, mut pad: GamePad, lever: Lever, delta: i32, n: usize) -> GamePad {
    if !s.controllable() {
        return pad;
    }
    let sign = delta.signum() as i8;
    match lever {
        Lever::WalkDust if dust::walk_dust_allowed(s) => {
            // Prefer the smallest threshold crossing within the micro-stick budget.
            let on = delta > 0;
            if dust::walk_dust_on(s.forward_vel, pad.stick_x, pad.stick_y) != on {
                for k in 1..=8 {
                    for (dx, dy) in [(k, 0), (-k, 0), (0, k), (0, -k)] {
                        let x = pad.stick_x.saturating_add(dx);
                        let y = pad.stick_y.saturating_add(dy);
                        if dust::walk_dust_on(s.forward_vel, x, y) == on {
                            return GamePad::new(pad.button, x, y);
                        }
                    }
                }
                pad.stick_x = pad.stick_x.saturating_add(sign);
            }
        }
        Lever::Wiggle2 => {
            pad.stick_x = pad
                .stick_x
                .saturating_add(sign * if n % 2 == 0 { 4 } else { -4 })
        }
        Lever::Snow if n % 2 == 0 => {
            pad.button |= dust::snow_cam_tap(s, s.prev_button, usize::from(delta < 0))
        }
        Lever::DustKick if n % 4 == 0 => pad.button |= buttons::B_BUTTON,
        Lever::CrouchSlide if n % 4 == 0 => pad.button |= buttons::Z_TRIG,
        Lever::Skid if n % 4 == 0 => {
            pad.stick_x = pad.stick_x.saturating_neg();
            pad.stick_y = pad.stick_y.saturating_neg();
        }
        _ => (),
    }
    pad
}

#[derive(Clone, Copy)]
struct RngSteer {
    basin: &'static Basin,
    ttc: Option<(u16, Draw)>,
    zone: (u16, u8),
    weight: f64,
}
impl RngSteer {
    fn setup(self, s: &St) -> Option<GamePad> {
        let (slot, draw @ Draw::Return(_)) = self.ttc? else {
            return None;
        };
        let timer = bob(s, slot)?.timer;
        if !(PIN - 1..draw.timer()).contains(&timer) {
            return None;
        }
        pedro_setup(s, (PASS - timer) as u32)
    }

    fn delta(self, s: &St) -> Option<i32> {
        if self.zone != s.zone() {
            return None;
        }
        if let Some((slot, draw)) = self.ttc
            && (s.ttc_speed != TTC_SPEED_RANDOM
                || s.coins != 0
                || Draw::pending(bob(s, slot)?) != Some(draw))
        {
            return None;
        }
        self.basin.delta(s.rng_seed)
    }
}
/// Runtime targets apply even to stages without an explicit RNG binding.
pub fn runtime(s: &St, weight: f64) -> Option<Box<dyn Objective>> {
    static CLI: OnceLock<Basin> = OnceLock::new();
    let seeds = rng::runtime_rng_targets();
    if seeds.is_empty() {
        return None;
    }
    let obj = RngSteer {
        ttc: None,
        zone: s.zone(),
        weight,
        basin: CLI.get_or_init(|| Basin::new(seeds.iter().copied())),
    };
    obj.base_criteria(s)
        .then(|| Box::new(obj) as Box<dyn Objective>)
}

pub(super) fn bind(s: &St, b: &BoundDirective) -> Option<Box<dyn Objective>> {
    let (slot, draw) = match b.target {
        TargetVolume::TtcFastDraw { slot } if s.level == 14 && s.area == 1 && s.coins == 0 => {
            let o = bob(s, slot)?;
            // A +97 start needs a ladder already in progress. An earlier
            // rollout has to establish its own pin by +96.
            if o.timer > PIN + 1 || (o.timer >= PIN && !pedro_ready(s, (PASS - o.timer) as u32)) {
                return None;
            }
            (slot, Draw::pending(o)?)
        }
        TargetVolume::RuntimeRng => return runtime(s, b.weight),
        _ => return None,
    };
    let obj = RngSteer {
        ttc: Some((slot, draw)),
        basin: draw.basin(),
        zone: s.zone(),
        weight: b.weight,
    };
    obj.base_criteria(s)
        .then(|| Box::new(obj) as Box<dyn Objective>)
}
impl Objective for RngSteer {
    fn kind(&self) -> &'static str {
        "Inverse::RngSteer"
    }
    fn allows_spatial_snap(&self) -> bool {
        false
    }
    fn key(&self) -> String {
        format!("{}:{:?}:{:?}", self.kind(), self.zone, self.ttc)
    }
    fn obj_weight(&self, _: &St) -> f64 {
        self.weight
    }
    fn needs_objects(&self) -> bool {
        self.ttc.is_some()
    }
    fn base_criteria(&self, s: &St) -> bool {
        s.controllable() && self.delta(s).is_some_and(|d| self.ttc.is_some() || d != 0)
    }
    fn eta(&self, s: &St, start: &St, mem: &mut Mem) -> Eta {
        if s.zone() != self.zone || (s.cam_selection ^ start.cam_selection) & 4 != 0 {
            return Eta::Lost;
        }
        if let Some((slot, draw)) = self.ttc {
            let Some(o) = bob(s, slot) else {
                return Eta::Lost;
            };
            if s.ttc_speed != TTC_SPEED_RANDOM || s.coins != 0 {
                return Eta::Lost;
            }
            if o.timer < RETURN && o.timer < draw.timer() && Draw::pending(o) != Some(draw) {
                return Eta::Lost;
            }
            if matches!(draw, Draw::Return(_)) && o.timer >= PIN {
                // Require the actual pin by +96 and a feasible ladder all the
                // way through the redraw. Never reward an off-route RNG hit.
                if o.timer > draw.timer() || !pedro_ready(s, (PASS - o.timer) as u32) {
                    return Eta::Lost;
                }
                if o.timer == PIN || (o.timer == PIN + 1 && s.frame == start.frame) {
                    mem.flags = 1;
                }
                if mem.flags == 0 {
                    return Eta::Lost;
                }
            }
            let left = draw.timer() - o.timer;
            if left <= 0 {
                let value = o.value.abs();
                return if left == 0 && draw.accepts(value % 100, value / 100 % 100) {
                    Eta::Done
                } else {
                    Eta::Lost
                };
            }
            // Keep the timing gradient dominant. Once the ladder starts,
            // maintaining the pin is the only useful control.
            if o.timer >= PIN {
                return Eta::Frames(left as f64);
            }
            return self.basin.delta(s.rng_seed).map_or(Eta::Lost, |d| {
                let distance = f64::from(d.abs());
                Eta::Frames(left as f64 + distance / (1. + distance))
            });
        }
        match self.delta(s) {
            Some(0) => Eta::Done,
            Some(d) => Eta::Frames(f64::from(d.abs()).ln_1p()),
            None => Eta::Lost,
        }
    }
    fn pad_overlay(&self) -> Option<PadOverlay> {
        let obj = *self;
        Some(PadOverlay::keyed(move |states, played, g| {
            let s = states.last().unwrap();
            if let Some(pad) = obj.setup(s) {
                return (pad, false);
            }
            let Some(d) = obj.delta(s).filter(|&d| d != 0) else {
                return (g, false);
            };
            if obj.ttc.is_some()
                && dust::walk_dust_allowed(s)
                && dust::walk_dust_on(s.forward_vel, g.stick_x, g.stick_y) != (d > 0)
                && let Some((x, y)) =
                    dust::walk_dust_exact_stick(s.forward_vel, g.stick_x, g.stick_y)
            {
                return (GamePad::new(g.button, x, y), true);
            }
            // The approach can consist entirely of dives and slides. Give
            // the GA a one-unit steering change on a crouched slide exit
            // and mark jump/dive edges for timing mutations. Keep buttons
            // intact so the input still starts the intended action.
            if matches!(obj.ttc, Some((_, Draw::Return(_)))) && s.controllable() {
                const DIVE_SLIDE: u32 = 0x0088_0456;
                if s.action == DIVE_SLIDE && s.action_timer == 0 && g.button & buttons::Z_TRIG != 0
                {
                    let x = g.stick_x.saturating_add(d.signum() as i8);
                    return (GamePad::new(g.button, x, g.stick_y), true);
                }
                if (g.button ^ s.prev_button)
                    & (buttons::A_BUTTON | buttons::B_BUTTON | buttons::Z_TRIG)
                    != 0
                    && !dust::walk_dust_allowed(s)
                {
                    return (g, true);
                }
            }
            let lever = if dust::snow_cam_allowed(s) {
                Lever::Snow
            } else {
                Lever::WalkDust
            };
            let pad = perturb(s, g, lever, d, played.len());
            (pad, pad != g)
        }))
    }
    fn gen0_policies(&self, s: &St) -> Vec<(usize, PadPolicy)> {
        let mut levers = vec![Lever::WalkDust, Lever::Wiggle2];
        if dust::is_hub_level(s.level) {
            levers.extend([Lever::DustKick, Lever::Skid, Lever::CrouchSlide]);
        }
        if dust::snow_cam_allowed(s) {
            levers.push(Lever::Snow);
        }
        let obj = *self;
        let (x, y, _) = super::exact_stick_for_yaw(s.yaw, s.cam_yaw, 32.);
        let base = GamePad::new(0, x.clamp(-123, 123), y);
        let limit = self.ttc.map_or(12, |(slot, draw)| {
            bob(s, slot).map_or(0, |o| (draw.timer() - o.timer).max(0) as usize)
        });
        levers
            .into_iter()
            .map(|lever| {
                (
                    limit,
                    PadPolicy::new(move |states, played| {
                        let n = played.len();
                        let st = states.last().unwrap();
                        if let Some(pad) = obj.setup(st) {
                            return pad;
                        }
                        // Complete each pair with the exact opposite raw delta, even when
                        // the first frame moved the RNG to the opposite side of the basin.
                        if matches!(lever, Lever::Wiggle2) {
                            if n % 2 == 1 {
                                return GamePad::new(
                                    0,
                                    base.stick_x - (played[n - 1].stick_x - base.stick_x),
                                    base.stick_y,
                                );
                            }
                            if n + 1 == limit {
                                return base;
                            }
                        }
                        let base =
                            if matches!(lever, Lever::WalkDust) && dust::walk_dust_allowed(st) {
                                // Seed at the dust threshold. The overlay instead uses
                                // the genome's actual stick as its unmodified input.
                                let (x, y) = super::stick_for_yaw_and_mag(
                                    st.yaw,
                                    st.cam_yaw,
                                    st.forward_vel + dust::WALK_DUST_THRESHOLD,
                                );
                                GamePad::new(0, x, y)
                            } else {
                                base
                            };
                        match obj.delta(st) {
                            Some(d) if d != 0 => perturb(st, base, lever, d, n),
                            _ => base,
                        }
                    }),
                )
            })
            .collect()
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn cycle_neighbors_wrap_and_ignore_tails() {
        let a = rng::random_u16(0);
        let b = rng::random_u16(a);
        assert_eq!(signed_delta(a, &[0]), Some(-1));
        assert_eq!(signed_delta(a, &[0, b]), Some(1));
        assert_eq!(signed_delta(0, &[22026]), None);
        assert_eq!(signed_delta(22026, &[0]), None);
        let mut s = 0;
        for _ in 0..RNG_CYCLE_LEN {
            let d = pendulum_draw(s);
            assert_eq!(
                Draw::Opening.basin().delta(s) == Some(0),
                d.accel == 42 && matches!(d.delay, 0 | 5)
            );
            let next = rng::random_u16(s);
            assert_eq!(signed_delta(s, &[next]), Some(1));
            assert_eq!(signed_delta(next, &[s]), Some(-1));
            s = next;
        }
    }
    #[test]
    fn draw_uses_the_actual_first_reversal_and_preserves_camera_mode() {
        use crate::extra::tech::testkit::{ACT_WALKING, obj, st};
        let mut s = st(14, 1, [0.; 3], ACT_WALKING);
        s.ttc_speed = TTC_SPEED_RANDOM;
        s.cam_selection = 4;
        let mut bob = obj("bhvTTCPendulum", 11, [0.; 3], 0, 1);
        bob.pitch_roll[1] = -6812;
        bob.timer = 63;
        bob.value = 13;
        s.objects = Some(std::sync::Arc::new(vec![bob.clone()]));
        let b: BoundDirective = serde_json::from_str(
            r#"{"kind":"Inverse::RngSteer","weight":1,"target":{"kind":"TtcFastDraw","slot":11}}"#,
        )
        .unwrap();
        let plan = bind(&s, &b).unwrap();
        assert!(matches!(
            plan.eta(&s, &s, &mut Mem::default()),
            Eta::Frames(_)
        ));
        let mut after = s.clone();
        bob.timer = 64;
        for (value, cf, expected) in [
            (42, 5, Eta::Done),
            (13, 4, Eta::Lost),
            (542, 4, Eta::Done),
            (42, 0, Eta::Lost),
        ] {
            bob.value = value;
            after.cam_selection = cf;
            after.objects = Some(std::sync::Arc::new(vec![bob.clone()]));
            assert_eq!(bind(&after, &b).is_some(), matches!(value, 42 | 542));
            assert_eq!(plan.eta(&after, &s, &mut Mem::default()), expected);
        }
    }
    #[test]
    fn return_delay_is_recovered_on_both_halves_of_the_swing() {
        use crate::extra::tech::testkit::obj;
        let mut o = obj("bhvTTCPendulum", 11, [0.; 3], 0, 1);
        for d1 in [0, 5, 6, 12, 34] {
            for elapsed in 0..=34 {
                o.timer = OPEN + elapsed;
                let moving = (elapsed - d1).max(0);
                o.pitch_roll[1] = if moving >= 18 { 1 } else { -1 };
                o.value = 42 + (d1 - elapsed).max(0) * 100 + moving.min(36 - moving) * 10000;
                assert_eq!(Draw::pending(&o), (d1 <= 5).then_some(Draw::Return(d1)));
            }
        }
        for d1 in [0, 5] {
            let draw = Draw::Return(d1);
            assert_eq!(draw.timer() + 5 - d1 + 18, PASS);
            for seed in 0..=u16::MAX {
                let d = pendulum_draw(seed);
                assert_eq!(
                    draw.basin().delta(seed) == Some(0),
                    rng::cycle_index(seed).is_some()
                        && d.accel == 13
                        && i32::from(d.delay) == 5 - d1
                );
            }
        }
    }

    #[test]
    fn threshold_taps_and_hub_edges_follow_live_feedback() {
        let s = St {
            level: 6,
            area: 1,
            action: 0x0400_0440,
            forward_vel: 8.,
            dialog: -1,
            menu_mode: -1,
            ..Default::default()
        };
        let g = GamePad::new(0, 0, -61);
        let on = perturb(&s, g, Lever::WalkDust, 1, 0);
        let off = perturb(&s, on, Lever::WalkDust, -1, 0);
        assert!(dust::walk_dust_on(8., on.stick_x, on.stick_y));
        assert!(!dust::walk_dust_on(8., off.stick_x, off.stick_y));
        assert!(on.stick_y.abs_diff(off.stick_y) <= 8);
        assert_eq!(
            perturb(&s, g, Lever::DustKick, 1, 0).button,
            buttons::B_BUTTON
        );
        assert_eq!(perturb(&s, g, Lever::Skid, 1, 0).stick_y, 61);
        assert_eq!(
            perturb(&s, g, Lever::CrouchSlide, 1, 0).button,
            buttons::Z_TRIG
        );
    }
    #[test]
    fn policies_keep_pairs_balanced_and_gate_camera() {
        let mut s = St {
            level: 5,
            area: 1,
            action: 0x04000440,
            cam_selection: 4,
            menu_mode: -1,
            dialog: -1,
            ..Default::default()
        };
        let obj = RngSteer {
            ttc: None,
            basin: Draw::Opening.basin(),
            weight: 1.,
            zone: s.zone(),
        };
        while obj.delta(&s) == Some(0) {
            s.rng_seed = rng::random_u16(s.rng_seed)
        }
        let policies = obj.gen0_policies(&s);
        assert_eq!(policies.len(), 3);
        let states = std::slice::from_ref(&s);
        let a = policies[1].1.pad(states, &[]);
        let b = policies[1].1.pad(states, &[a]);
        assert_eq!(a.stick_x.abs_diff(b.stick_x), 8);
        assert_eq!(a.stick_x as i16 + b.stick_x as i16, 0);
        assert_ne!(policies[2].1.pad(states, &[]).button, 0);
        s.cam_selection = 0;
        assert_eq!(obj.gen0_policies(&s).len(), 2);
        assert_eq!(perturb(&s, GamePad::default(), Lever::Snow, 1, 0).button, 0);
        s.level = 6;
        assert_eq!(obj.gen0_policies(&s).len(), 5);
        let mask = obrrt_core::ButtonConstraints::new(0x8000, 0).unwrap();
        for (n, policy) in obj.gen0_policies_with_buttons(&s, mask) {
            let mut played = vec![];
            for _ in 0..n {
                let pad = policy.pad(std::slice::from_ref(&s), &played);
                assert_eq!(pad.button & mask.forbid, 0);
                played.push(pad);
            }
        }
    }
}
