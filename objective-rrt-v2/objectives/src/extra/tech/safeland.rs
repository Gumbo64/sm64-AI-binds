//! `Tech::SafeLand` (technique `safeland`): cancel fall damage and the
//! 82-frame `ACT_HARD_BACKWARD_GROUND_KB` faceplant stun when falling fast
//! toward solid ground.
//!
//! Decomp facts (`mario_actions_airborne.c`, measured in `moves/arcs.rs`):
//! - `check_fall_damage` fires on landing when `vel.y < -55` and
//!   `peakHeight - y > 1150` (2 wedges) or `> 3000` (4 wedges + 82-frame
//!   `ACT_HARD_BACKWARD_GROUND_KB`).
//! - A ground pound does **not** avoid fall damage (its spin raises
//!   `peakHeight` first and `act_ground_pound` still checks fall damage).
//! - Pressing `B` in midair cancels fall damage cleanly in two ways:
//!   1. **Air kick (`ACT_JUMP_KICK`, when `fv <= 28` in a jump action):**
//!      sets `vel.y = +20`, resetting `peakHeight = pos.y`. Triggered within
//!      ~380u of the floor, Mario lands with `vel.y > -55` and zero damage.
//!   2. **Air dive (`ACT_DIVE`, when `fv > 28` or in `ACT_FREEFALL`):**
//!      lands directly in `ACT_DIVE_SLIDE`, which **never** checks fall
//!      damage from any height; pressing `A` rolls out immediately.
//! - Wall kicks (`ACT_WALL_KICK_AIR`) and ledge grabs (`ACT_LEDGE_GRAB`)
//!   also cancel fall damage cleanly.

use std::f32::consts::TAU;
use std::sync::Arc;

use obrrt_core::buttons::{A_BUTTON, B_BUTTON};
use obrrt_core::layout::ACT_FLAG_AIR;
use obrrt_core::{Eta, GaBudget, Mem, Objective, Precision, St};

const ACT_FREEFALL: u32 = 0x0100_088C;
const ACT_DIVE: u32 = 0x0188_088A;
const ACT_JUMP_KICK: u32 = 0x0180_08AC;
const ACT_GROUND_POUND: u32 = 0x0080_08A9;
const ACT_WALL_KICK_AIR: u32 = 0x0300_0886;
const ACT_AIR_HIT_WALL: u32 = 0x0000_08A7;
const ACT_LEDGE_GRAB: u32 = 0x0800_034B;
const ACT_DIVE_SLIDE: u32 = 0x0088_0456;
const ACT_STOMACH_SLIDE: u32 = 0x008C_0453;
const ACT_TWIRLING: u32 = 0x1080_08A4;
const ACT_FLYING: u32 = 0x1088_0899;
const ACT_RIDING_HOOT: u32 = 0x0080_08A8;

/// Fall-damage and bonk knockback actions (`Lost` for SafeLand).
fn is_kb(a: u32) -> bool {
    matches!(
        a,
        0x0002_0460 // ACT_HARD_BACKWARD_GROUND_KB
            | 0x0002_0461 // ACT_HARD_FORWARD_GROUND_KB
            | 0x0002_0462 // ACT_BACKWARD_GROUND_KB
            | 0x0002_0463 // ACT_FORWARD_GROUND_KB
            | 0x0002_0464 // ACT_SOFT_BACKWARD_GROUND_KB
            | 0x0002_0465 // ACT_SOFT_FORWARD_GROUND_KB
            | 0x0002_0466 // ACT_GROUND_BONK
            | 0x0102_08B0 // ACT_BACKWARD_AIR_KB
            | 0x0102_08B1 // ACT_FORWARD_AIR_KB
            | 0x0102_08B2 // ACT_HARD_FORWARD_AIR_KB
            | 0x0102_08B3 // ACT_HARD_BACKWARD_AIR_KB
    )
}

fn already_safe_air(a: u32) -> bool {
    matches!(a, ACT_DIVE | ACT_TWIRLING | ACT_FLYING | ACT_RIDING_HOOT)
}

pub struct SafeLand;

impl SafeLand {
    pub fn applies(s: &St) -> bool {
        if !s.alive() || !s.controllable() || (s.action & ACT_FLAG_AIR == 0) || already_safe_air(s.action) {
            return false;
        }
        let h = s.pos[1] - s.floor_y;
        s.vel[1] <= -35.0
            && h >= 120.0
            && s.floor_y > -10500.0
            && s.floor_y > s.water_level as f32 + 40.0
    }
}

impl Objective for SafeLand {
    fn precision(&self) -> Precision {
        Precision::Precise
    }
    fn kind(&self) -> &'static str {
        "Tech::SafeLand"
    }
    fn key(&self) -> String {
        "Tech::SafeLand".to_string()
    }
    fn obj_weight(&self, _b: &St) -> f64 {
        12.0
    }
    fn base_criteria(&self, s: &St) -> bool {
        Self::applies(s)
    }
    fn ga_budget(&self) -> Option<GaBudget> {
        Some(GaBudget { population: 16, generations: 4, horizon: 90 })
    }
    fn eta(&self, s: &St, start: &St, _mem: &mut Mem) -> Eta {
        if !s.alive() || s.zone() != start.zone() || s.health < start.health || is_kb(s.action) {
            return Eta::Lost;
        }
        let landed_clean = (s.action & ACT_FLAG_AIR == 0) && !is_kb(s.action);
        let caught_ledge = s.action == ACT_LEDGE_GRAB;
        let wall_kicked = s.action == ACT_WALL_KICK_AIR && s.vel[1] > 30.0;
        if landed_clean || caught_ledge || wall_kicked {
            return Eta::Done;
        }
        let h = (s.pos[1] - s.floor_y).max(0.0);
        let base = (h / 55.0) as f64;
        // Strongly reward entering an air-kick or dive before touchdown.
        let bonus = if matches!(s.action, ACT_DIVE | ACT_JUMP_KICK) { 8.0 } else { 0.0 };
        Eta::Frames((base - bonus).max(1.0))
    }
    fn success_value(&self) -> f64 {
        6.0
    }
    fn steer_target(&self, s: &St) -> Option<[f32; 3]> {
        let vh = (s.vel[0] * s.vel[0] + s.vel[2] * s.vel[2]).sqrt();
        let (dx, dz) = if vh > 4.0 {
            (s.vel[0] / vh, s.vel[2] / vh)
        } else {
            let yaw = s.yaw as f32 * TAU / 65536.0;
            (yaw.sin(), yaw.cos())
        };
        Some([s.pos[0] + dx * 300.0, s.floor_y, s.pos[2] + dz * 300.0])
    }
    fn steer_button(&self, s: &St) -> u16 {
        if matches!(s.action, ACT_DIVE_SLIDE | ACT_STOMACH_SLIDE) {
            return A_BUTTON;
        }
        if s.action == ACT_AIR_HIT_WALL {
            return A_BUTTON;
        }
        if s.action & ACT_FLAG_AIR != 0 && !matches!(s.action, ACT_DIVE | ACT_JUMP_KICK | ACT_GROUND_POUND) {
            let h = s.pos[1] - s.floor_y;
            if (s.action == ACT_FREEFALL && s.vel[1] <= -48.0 && h <= 650.0) || (s.vel[1] <= -40.0 && h <= 380.0) {
                return B_BUTTON;
            }
        }
        0
    }
    fn exists_in(&self, s: &St) -> bool {
        s.alive()
    }
    fn kinship(&self) -> u32 {
        8
    }
}

pub fn generate_level(b: &St, out: &mut Vec<Arc<dyn Objective>>) {
    if SafeLand::applies(b) {
        out.push(Arc::new(SafeLand));
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::extra::tech::testkit::{ACT_WALKING, st};

    #[test]
    fn applies_only_when_falling_high_over_solid_floor() {
        let mut s = st(24, 1, [0.0, 2000.0, 0.0], ACT_FREEFALL);
        s.floor_y = 0.0;
        s.vel[1] = -55.0;
        assert!(SafeLand::applies(&s));

        // Grounded: not offered.
        let g = st(24, 1, [0.0, 0.0, 0.0], ACT_WALKING);
        assert!(!SafeLand::applies(&g));

        // Already diving: not offered.
        let mut d = s.clone();
        d.action = ACT_DIVE;
        assert!(!SafeLand::applies(&d));

        // Over water: not offered.
        let mut w = s.clone();
        w.water_level = 100;
        assert!(!SafeLand::applies(&w));
    }

    #[test]
    fn eta_rewards_clean_land_and_rejects_fall_damage() {
        let mut start = st(24, 1, [0.0, 2000.0, 0.0], ACT_FREEFALL);
        start.floor_y = 0.0;
        start.vel[1] = -60.0;

        let mut mem = Mem::default();
        let o = SafeLand;

        // Clean landing in dive slide: Done!
        let mut ok = start.clone();
        ok.pos[1] = 0.0;
        ok.action = ACT_DIVE_SLIDE;
        assert!(matches!(o.eta(&ok, &start, &mut mem), Eta::Done));

        // Took fall damage: Lost!
        let mut hurt = start.clone();
        hurt.pos[1] = 0.0;
        hurt.action = 0x0002_0460;
        hurt.health = start.health - 0x400;
        assert!(matches!(o.eta(&hurt, &start, &mut mem), Eta::Lost));

        // B pressed near floor when falling fast.
        let mut low = start.clone();
        low.pos[1] = 300.0;
        assert_eq!(o.steer_button(&low), B_BUTTON);
    }
}
