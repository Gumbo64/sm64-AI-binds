//! Route-independent RNG feedback. Deltas describe the current stream, not a
//! promise about how many calls a particle effect will consume.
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

fn fast() -> &'static Basin {
    static FAST: OnceLock<Basin> = OnceLock::new();
    FAST.get_or_init(|| {
        Basin::new((0..=u16::MAX).filter(|&s| {
            let d = pendulum_draw(s);
            d.accel == 42 && d.delay == 0
        }))
    })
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
    slot: Option<u16>,
    zone: (u16, u8),
    weight: f64,
}
impl RngSteer {
    fn draw(self, s: &St) -> Option<(i32, i32)> {
        let slot = self.slot?;
        let o = s
            .objects()
            .iter()
            .find(|o| o.slot == slot && o.bhv_name() == "bhvTTCPendulum")?;
        Some((o.timer, o.value.abs() % 10000))
    }
    fn delta(self, s: &St) -> Option<i32> {
        if self.zone != s.zone() {
            return None;
        }
        if self.slot.is_some() && (s.ttc_speed != TTC_SPEED_RANDOM || self.draw(s)?.0 >= 64) {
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
        slot: None,
        zone: s.zone(),
        weight,
        basin: CLI.get_or_init(|| Basin::new(seeds.iter().copied())),
    };
    obj.base_criteria(s)
        .then(|| Box::new(obj) as Box<dyn Objective>)
}

pub(super) fn bind(s: &St, b: &BoundDirective) -> Option<Box<dyn Objective>> {
    let (slot, basin) = match b.target {
        TargetVolume::TtcFastDraw { slot } if s.level == 14 && s.area == 1 && s.coins == 0 => {
            (Some(slot), fast())
        }
        TargetVolume::RuntimeRng => return runtime(s, b.weight),
        _ => return None,
    };
    let obj = RngSteer {
        slot,
        basin,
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
    fn key(&self) -> String {
        format!("{}:{:?}:{:?}", self.kind(), self.zone, self.slot)
    }
    fn obj_weight(&self, _: &St) -> f64 {
        self.weight
    }
    fn needs_objects(&self) -> bool {
        self.slot.is_some()
    }
    fn base_criteria(&self, s: &St) -> bool {
        s.controllable() && self.delta(s).is_some_and(|d| self.slot.is_some() || d != 0)
    }
    fn eta(&self, s: &St, start: &St, _: &mut Mem) -> Eta {
        if s.zone() != self.zone || (s.cam_selection ^ start.cam_selection) & 4 != 0 {
            return Eta::Lost;
        }
        if self.slot.is_some() {
            let Some((timer, draw)) = self.draw(s) else {
                return Eta::Lost;
            };
            if timer >= 64 {
                return if timer == 64 && draw == 42 {
                    Eta::Done
                } else {
                    Eta::Lost
                };
            }
            return self.delta(s).map_or(Eta::Lost, |d| {
                Eta::Frames((64 - timer) as f64 + f64::from(d.abs()).ln_1p())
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
            let Some(d) = obj.delta(s).filter(|&d| d != 0) else {
                return (g, false);
            };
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
        let limit = self
            .draw(s)
            .map_or(12, |(t, _)| (64 - t).clamp(1, 64) as usize);
        levers
            .into_iter()
            .map(|lever| {
                (
                    limit,
                    PadPolicy::new(move |states, played| {
                        let n = played.len();
                        let st = states.last().unwrap();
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
            assert_eq!(fast().delta(s) == Some(0), d.accel == 42 && d.delay == 0);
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
            (542, 4, Eta::Lost),
            (42, 0, Eta::Lost),
        ] {
            bob.value = value;
            after.cam_selection = cf;
            after.objects = Some(std::sync::Arc::new(vec![bob.clone()]));
            assert!(bind(&after, &b).is_none());
            assert_eq!(plan.eta(&after, &s, &mut Mem::default()), expected);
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
            slot: None,
            basin: fast(),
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
