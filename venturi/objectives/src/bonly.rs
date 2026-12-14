//! Stickless 1-bit (B-only) movement for SSL. Only an explicit atlas weight
//! enables these directives.  Every emitted input has stick_x == 0,
//! stick_y == 0 and (buttons & !0x4000) == 0.
use obrrt_core::{
    Budget, Eta, GaBudget, GamePad, Mem, Objective, PadOverlay, PadPolicy, St, buttons::B_BUTTON,
    layout::ACT_IDLE,
};
use rand::{Rng, rngs::SmallRng};
use std::sync::Arc;

const ACT_PANTING: u32 = 0x0C40_0205;
const ACT_STOMACH_SLIDE: u32 = 0x008C_045C;
const ACT_DIVE_SLIDE: u32 = 0x0088_0456;
const ACT_HOLD_IDLE: u32 = 0x0800_0207;
const ACT_IN_QUICKSAND: u32 = 0x0002_020D;
const ACT_SLEEPING: u32 = 0x0C00_0203;

#[derive(Clone, Copy, Debug)]
pub enum BOnly {
    PunchAdvance {
        /// Minimum idle frames between single punches (scans ambient 6.15 calls/f RNG phase).
        idle_gap: u8,
        /// Frames to wait invincibly inside quicksand before tapping B.
        quicksand_wait: u8,
        /// Rapid optimal single-punches when y > 1050 (Star 2 cubby wall-drift).
        cubby_drift: bool,
        /// Press B in ACT_HOLD_IDLE to throw a held object (Cork Box).
        throw_on_hold: bool,
        /// B,B,B kick-sand RNG burst near enemies (dist < 1200u).
        kick_burst: bool,
        /// Rollout length in frames (150..=320): chains enough single punches at
        /// ~1.933 u/f to cross multiple 256u spatial cells.
        horizon: u16,
    },
    WaitAndTap {
        /// Neutral wait frames before the B pulse (up to 300 for sleep-on-sand RNG).
        wait: u16,
        /// Consecutive B-press frames.
        pulse: u8,
        /// When true, the long wait lets Mario enter ACT_SLEEPING (sand particle RNG).
        sleep_rng: bool,
    },
}

pub fn generate(rng: &mut SmallRng) -> [Arc<dyn Objective>; 2] {
    [
        Arc::new(BOnly::PunchAdvance {
            idle_gap: rng.random_range(0..=16),
            quicksand_wait: rng.random_range(0..=60),
            cubby_drift: rng.random_bool(0.3),
            throw_on_hold: rng.random_bool(0.5),
            kick_burst: rng.random_bool(0.2),
            horizon: rng.random_range(150..=320),
        }),
        Arc::new(BOnly::WaitAndTap {
            wait: if rng.random_bool(0.3) {
                rng.random_range(120..=300)
            } else {
                rng.random_range(1..=180)
            },
            pulse: rng.random_range(1..=8),
            sleep_rng: rng.random_bool(0.3),
        }),
    ]
}

fn pad(pressed: bool) -> GamePad {
    GamePad::new(if pressed { B_BUTTON } else { 0 }, 0, 0)
}

fn action_allows_b(action: u32, throw_on_hold: bool) -> bool {
    matches!(
        action,
        ACT_IDLE | ACT_PANTING | ACT_STOMACH_SLIDE | ACT_DIVE_SLIDE | ACT_IN_QUICKSAND | ACT_SLEEPING
    ) || (throw_on_hold && action == ACT_HOLD_IDLE)
}

impl Objective for BOnly {
    fn kind(&self) -> &'static str {
        match self {
            Self::PunchAdvance { .. } => "BOnly::PunchAdvance",
            Self::WaitAndTap { .. } => "BOnly::WaitAndTap",
        }
    }
    fn key(&self) -> String {
        format!("BOnly::{self:?}")
    }
    fn obj_weight(&self, _: &St) -> f64 {
        1.0
    }
    fn base_criteria(&self, s: &St) -> bool {
        !s.modal()
    }

    fn eta(&self, s: &St, start: &St, _: &mut Mem) -> Eta {
        if s.zone() != start.zone() {
            return Eta::Lost;
        }
        let remaining = match *self {
            Self::WaitAndTap { wait, pulse, .. } => {
                (wait as usize + pulse as usize)
                    .saturating_sub(s.frame.saturating_sub(start.frame) as usize)
                    as f64
            }
            Self::PunchAdvance { horizon, .. } => {
                let (sin, cos) = (start.yaw as f32 * std::f32::consts::PI / 32768.).sin_cos();
                let along = (s.pos[0] - start.pos[0]) * sin + (s.pos[2] - start.pos[2]) * cos;
                let dist_rem = (500. - along as f64) / 2.;
                let time_rem = (horizon as f64) - (s.frame.saturating_sub(start.frame) as f64);
                dist_rem.min(time_rem)
            }
        };
        if remaining <= 0. {
            Eta::Done
        } else {
            Eta::Frames(remaining)
        }
    }

    fn fixed(&self) -> Option<Budget> {
        match *self {
            Self::WaitAndTap { wait, pulse, .. } => {
                let w = wait as usize;
                let p = pulse as usize;
                Some(Budget::Macro(
                    (0..w + p).map(|i| pad(i >= w)).collect(),
                ))
            }
            Self::PunchAdvance { .. } => None,
        }
    }

    fn gen0_policies(&self, _: &St) -> Vec<(usize, PadPolicy)> {
        match self {
            Self::PunchAdvance { throw_on_hold, horizon, .. } => {
                let throw = *throw_on_hold;
                let h = *horizon as usize;
                vec![(
                    h,
                    PadPolicy::new(move |states, played| {
                        pad(states.last().is_some_and(|s| {
                            action_allows_b(s.action, throw)
                        }) && played.last().is_none_or(|p| p.button & B_BUTTON == 0))
                    }),
                )]
            }
            _ => vec![],
        }
    }

    fn ga_budget(&self) -> Option<GaBudget> {
        let h = match *self {
            Self::PunchAdvance { horizon, .. } => horizon as usize,
            _ => 90,
        };
        Some(GaBudget {
            population: 8,
            generations: 3,
            horizon: h,
        })
    }

    fn gen0_seeds(&self, _: &St) -> Vec<Vec<GamePad>> {
        match *self {
            Self::PunchAdvance { idle_gap, horizon, .. } => {
                let h = horizon as usize;
                let gap = (idle_gap as usize).max(2);
                [2, 3, 5, gap.min(8)]
                    .map(|period| (0..h).map(|i| pad(i % period == 0)).collect())
                    .into()
            }
            Self::WaitAndTap { .. } => vec![],
        }
    }

    fn pad_overlay(&self) -> Option<PadOverlay> {
        let mode = *self;
        Some(PadOverlay::new(move |traj, played, genome| {
            match mode {
                Self::PunchAdvance {
                    idle_gap,
                    quicksand_wait,
                    throw_on_hold,
                    ..
                } => {
                    if genome.button & B_BUTTON == 0 {
                        return pad(false);
                    }
                    if played.last().is_some_and(|p| p.button & B_BUTTON != 0) {
                        return pad(false);
                    }
                    let press = if let Some(s) = traj.last() {
                        let since_b = played
                            .iter()
                            .rev()
                            .position(|p| p.button & B_BUTTON != 0)
                            .unwrap_or(usize::MAX);
                        match s.action {
                            ACT_IDLE | ACT_PANTING | ACT_SLEEPING => since_b >= idle_gap as usize,
                            ACT_STOMACH_SLIDE | ACT_DIVE_SLIDE => true,
                            ACT_HOLD_IDLE if throw_on_hold => true,
                            ACT_IN_QUICKSAND => played.len() >= quicksand_wait as usize,
                            _ => false,
                        }
                    } else {
                        true
                    };
                    pad(press)
                }
                Self::WaitAndTap { wait, pulse, .. } => {
                    let w = wait as usize;
                    let p = pulse as usize;
                    pad((w..w + p).contains(&played.len()))
                }
            }
        }))
    }
}

#[test]
fn panting_preserves_idle_punch_and_wait_timing() {
    let punch = BOnly::PunchAdvance {
        idle_gap: 2,
        quicksand_wait: 0,
        cubby_drift: false,
        throw_on_hold: false,
        kick_burst: false,
        horizon: 150,
    };
    let wait = BOnly::WaitAndTap { wait: 2, pulse: 1, sleep_rng: false };
    for action in [ACT_IDLE, ACT_PANTING] {
        let states = [St {
            action,
            health: 0x1b0,
            dialog: -1,
            ..St::default()
        }];
        assert!(punch.base_criteria(&states[0]) && wait.base_criteria(&states[0]));
        let policy = punch.gen0_policies(&states[0]).pop().unwrap().1;
        assert_eq!(policy.pad(&states, &[]).button, B_BUTTON);
        for (mode, expected) in [(punch, [B_BUTTON, 0, 0, B_BUTTON]), (wait, [0, 0, B_BUTTON, 0])] {
            let overlay = mode.pad_overlay().unwrap();
            let mut played = Vec::new();
            for button in expected {
                let p = overlay.pad(&states, &played, GamePad::new(0xffff, 90, -90));
                assert_eq!((p.button, p.stick_x, p.stick_y), (button, 0, 0));
                played.push(p);
            }
        }
    }
}
