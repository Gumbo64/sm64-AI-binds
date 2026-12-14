//! Stickless movement. Only an explicit atlas weight enables these directives.
use obrrt_core::{
    Budget, Eta, GaBudget, GamePad, Mem, Objective, PadOverlay, PadPolicy, St, buttons::B_BUTTON,
    layout::ACT_IDLE,
};
use rand::{Rng, rngs::SmallRng};
use std::sync::Arc;

#[derive(Clone, Copy, Debug)]
pub enum BOnly {
    PunchAdvance,
    WaitAndTap { wait: usize, pulse: usize },
}

pub fn generate(rng: &mut SmallRng) -> [Arc<dyn Objective>; 2] {
    [
        Arc::new(BOnly::PunchAdvance),
        Arc::new(BOnly::WaitAndTap {
            wait: rng.random_range(1..=60),
            pulse: rng.random_range(1..=8),
        }),
    ]
}

fn pad(pressed: bool) -> GamePad {
    GamePad::new(if pressed { B_BUTTON } else { 0 }, 0, 0)
}

impl Objective for BOnly {
    fn kind(&self) -> &'static str {
        match self {
            Self::PunchAdvance => "BOnly::PunchAdvance",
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
            Self::WaitAndTap { wait, pulse } => {
                (wait + pulse).saturating_sub(s.frame.saturating_sub(start.frame) as usize) as f64
            }
            Self::PunchAdvance => {
                // Project onto the initial heading, so a knockback backwards cannot win.
                let (sin, cos) = (start.yaw as f32 * std::f32::consts::PI / 32768.).sin_cos();
                let along = (s.pos[0] - start.pos[0]) * sin + (s.pos[2] - start.pos[2]) * cos;
                (120. - along as f64) / 4.
            }
        };
        if remaining <= 0. {
            Eta::Done
        } else {
            Eta::Frames(remaining)
        }
    }

    fn fixed(&self) -> Option<Budget> {
        // All genomes would give the same timed pulse. Play the macro just once.
        match *self {
            Self::WaitAndTap { wait, pulse } => Some(Budget::Macro(
                (0..wait + pulse).map(|i| pad(i >= wait)).collect(),
            )),
            Self::PunchAdvance => None,
        }
    }

    fn gen0_policies(&self, _: &St) -> Vec<(usize, PadPolicy)> {
        if !matches!(self, Self::PunchAdvance) {
            return vec![];
        }
        // Restart the forward impulse immediately on returning to idle. The
        // other seeds can trade movement for a combo or a later recovery.
        const DIVE_SLIDE: u32 = 0x0088_0456;
        vec![(
            90,
            PadPolicy::new(|states, played| {
                pad(states
                    .last()
                    .is_some_and(|s| matches!(s.action, ACT_IDLE | DIVE_SLIDE))
                    && played.last().is_none_or(|p| p.button & B_BUTTON == 0))
            }),
        )]
    }

    fn ga_budget(&self) -> Option<GaBudget> {
        Some(GaBudget {
            population: 8,
            generations: 3,
            horizon: 90,
        })
    }

    fn gen0_seeds(&self, _: &St) -> Vec<Vec<GamePad>> {
        match *self {
            Self::PunchAdvance => [2, 3, 5, 8]
                .map(|period| (0..90).map(|i| pad(i % period == 0)).collect())
                .into(),
            Self::WaitAndTap { .. } => vec![],
        }
    }

    fn pad_overlay(&self) -> Option<PadOverlay> {
        let mode = *self;
        Some(PadOverlay::new(move |_, played, genome| {
            let t = played.len();
            pad(match mode {
                // B genes mark taps. A mandatory release rearms the next press.
                Self::PunchAdvance => {
                    genome.button & B_BUTTON != 0
                        && played.last().is_none_or(|p| p.button & B_BUTTON == 0)
                }
                Self::WaitAndTap { wait, pulse } => (wait..wait + pulse).contains(&t),
            })
        }))
    }
}
