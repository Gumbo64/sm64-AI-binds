//! ABC contact progress. Only a live actor can contribute a phase.
//! No position, yaw, timer or actor identity is stored in the key.
use super::util::in_box;
use crate::objective::{Cx, Objective};
use obrrt_core::{St, dist};
use serde::Deserialize;

#[derive(Deserialize, Clone, Copy)]
#[serde(tag = "mechanic")]
enum Mechanic {
    Chuckya {
        east_x: f32,
        wall_z: f32,
    },
    HeaveHo {
        z_tiers: [f32; 2],
        y_tiers: [f32; 2],
    },
    Bookend {
        y_tiers: [f32; 2],
    },
    Mole {
        y_tiers: [f32; 3],
    },
}

#[derive(Deserialize)]
pub struct AscentLens {
    min: [f32; 3],
    max: [f32; 3],
    #[serde(flatten)]
    mechanic: Mechanic,
    max_dist: f32,
}

impl Objective for AscentLens {
    fn needs_objects(&self) -> bool {
        true
    }
    fn fields(&self) -> &[&'static str] {
        &["phase"]
    }
    fn eval(&self, s: &St, cx: &mut Cx) {
        use Mechanic::*;
        if !in_box(s.pos, self.min, self.max) {
            return;
        }
        let name = match self.mechanic {
            Chuckya { .. } => "bhvChuckya",
            HeaveHo { .. } => "bhvHeaveHo",
            Bookend { .. } => "bhvFlyingBookend",
            Mole { .. } => "bhvMontyMole",
        };
        let nearby = s
            .objects()
            .iter()
            .filter(|o| o.bhv_name() == name && dist(o.pos, s.pos) <= self.max_dist);
        let mut active = nearby.clone().filter(|o| o.action != 0);
        let Some(o) = active
            .clone()
            .min_by(|a, b| s.hdist(a.pos).total_cmp(&s.hdist(b.pos)))
        else {
            return;
        };
        let [x, y, z] = s.pos;
        let phase = match self.mechanic {
            Chuckya { east_x, wall_z } => {
                // Four contact phases on either side of the east approach.
                let contact = if s.action == 0x20370 {
                    3
                } else if o.held_state != 0 {
                    2
                } else if x > east_x {
                    1
                } else {
                    0
                };
                contact + 4 * i32::from(z < wall_z)
            }
            HeaveHo { z_tiers, y_tiers } => {
                let advance = if o.pos[2] > z_tiers[1] {
                    0
                } else if o.pos[2] > z_tiers[0] {
                    1
                } else {
                    2
                };
                advance
                    + 3 * if y >= y_tiers[1] {
                        2
                    } else if y > y_tiers[0] {
                        1
                    } else {
                        0
                    }
            }
            Bookend { y_tiers } => {
                let wake = if nearby.count() == 1 {
                    2
                } else if active.count() >= 2 {
                    1
                } else {
                    0
                };
                wake + 3 * if y >= y_tiers[1] {
                    2
                } else if y >= y_tiers[0] {
                    1
                } else {
                    0
                }
            }
            Mole { y_tiers } => {
                let jump = i32::from(active.any(|a| a.action == 7));
                if y < y_tiers[0] {
                    2 * i32::from(s.rng_seed >> 14) + jump
                } else if y < y_tiers[1] {
                    8 + jump
                } else if y < y_tiers[2] {
                    10
                } else {
                    11
                }
            }
        };
        cx.put(0, phase);
    }
}
