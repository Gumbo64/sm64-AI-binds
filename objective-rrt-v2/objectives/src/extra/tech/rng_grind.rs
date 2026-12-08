//! `Rng::Toggle` (`OBRRT_TECH` name `rnggrind`, `Tag::Movement`):
//! Generalized movement-preserving RNG branching directive usable anywhere in
//! the game (mid-TTC, mid-100c, castle hub, or approaching any `RngLens` choke
//! point — collapsing `x * y * z -> x + y + z + c`).
//!
//! Tracks forward travel along Mario's heading while injecting minimal `0f` /
//! `1–3f` universal SM64 RNG micro-toggles:
//! - Ground/slide dust & stick-angle micro-wiggle (`PARTICLE_DUST`)
//! - Short jump / dive-rollout landing dust (`+2..6` RNG ticks)
//! - Swimming stroke / splash angle jitter (`PARTICLE_WATER_SPLASH`)
//!
//! Optional `atlas_search --rng-targets <hex,hex,...>` (or decimal) prioritizes hitting
//! exact target `gRandomSeed16` values (e.g. GPU Op-8 top seeds).

use std::sync::{Arc, OnceLock};

use obrrt_core::layout::{ACT_FLAG_AIR, ACT_FLAG_SWIMMING};
use obrrt_core::{Eta, GaBudget, Mem, Objective, St, buttons};

const ACT_WALKING: u32 = 0x0400_0440;
const ACT_TURNING_AROUND: u32 = 0x0000_0443;
const ACT_DECELERATING: u32 = 0x0400_044A;
const ACT_BUTT_SLIDE: u32 = 0x0084_0452;
const ACT_DIVE_SLIDE: u32 = 0x0088_0456;
const ACT_CROUCH_SLIDE: u32 = 0x0480_8459;

const HORIZON: usize = 36;
const MIN_FORWARD_TRAVEL: f32 = 110.0;

static RNG_TARGETS: OnceLock<Vec<u16>> = OnceLock::new();

/// Parses `0x89a8,0x6c64` (hex or decimal `gRandomSeed16` values). Strict: any
/// token that is not a u16 is an error (no silent drop of typos).
pub fn parse_rng_targets(s: &str) -> Result<Vec<u16>, String> {
    s.split(',')
        .map(str::trim)
        .filter(|t| !t.is_empty())
        .map(|t| {
            let r = if let Some(hex) = t.strip_prefix("0x").or_else(|| t.strip_prefix("0X")) {
                u16::from_str_radix(hex, 16)
            } else {
                t.parse::<u16>()
            };
            r.map_err(|e| format!("--rng-targets: {t:?} is not a u16 seed (hex 0x89a8 or decimal): {e}"))
        })
        .collect()
}

/// Installs the `--rng-targets` seeds prioritized by this directive (typed
/// replacement for the removed `OBRRT_RNG_TARGETS` env var). First call wins;
/// returns false if targets were already installed.
pub fn set_rng_targets(targets: Vec<u16>) -> bool {
    RNG_TARGETS.set(targets).is_ok()
}

fn rng_targets() -> &'static [u16] {
    RNG_TARGETS.get().map_or(&[], Vec::as_slice)
}

/// Returns `true` when explicit `--rng-targets` seeds were configured for this process.
pub fn has_rng_targets() -> bool {
    !rng_targets().is_empty()
}

#[derive(Clone, Copy, Debug)]
enum ToggleMode {
    /// Ground/slide stick micro-wiggle + dust trigger (0f–1f cost).
    DustWiggle,
    /// Brief hop/dive-rollout dust burst (+2..6 RNG calls, 1–2f cost).
    JumpDust,
    /// Water splash / swim stroke jitter.
    WaterSplash,
}

pub struct RngToggle {
    zone: (u16, u8),
    start_pos: [f32; 3],
    heading: [f32; 2],
    start_rng: u16,
    mode: ToggleMode,
}

impl RngToggle {
    pub fn generate_level(b: &St, out: &mut Vec<Arc<dyn Objective>>) {
        if !b.controllable() || b.modal() || b.level == 1 {
            return;
        }
        let rad = b.yaw as f32 * std::f32::consts::TAU / 65536.0;
        let heading = [rad.sin(), rad.cos()];
        let mode = if b.action_has(ACT_FLAG_SWIMMING) {
            ToggleMode::WaterSplash
        } else if matches!(b.action, ACT_CROUCH_SLIDE | ACT_BUTT_SLIDE | ACT_DIVE_SLIDE | ACT_DECELERATING | ACT_TURNING_AROUND) {
            ToggleMode::DustWiggle
        } else if !b.action_has(ACT_FLAG_AIR) && b.forward_vel >= 16.0 {
            // Emit DustWiggle (primary 0f-cost) + JumpDust when moving fast on ground.
            out.push(Arc::new(RngToggle {
                zone: b.zone(),
                start_pos: b.pos,
                heading,
                start_rng: b.rng_seed,
                mode: ToggleMode::JumpDust,
            }));
            ToggleMode::DustWiggle
        } else {
            ToggleMode::DustWiggle
        };
        out.push(Arc::new(RngToggle {
            zone: b.zone(),
            start_pos: b.pos,
            heading,
            start_rng: b.rng_seed,
            mode,
        }));
    }

    fn forward_progress(&self, s: &St) -> f32 {
        let dx = s.pos[0] - self.start_pos[0];
        let dz = s.pos[2] - self.start_pos[2];
        dx * self.heading[0] + dz * self.heading[1]
    }

    fn rng_mutated(&self, s: &St) -> bool {
        let targets = rng_targets();
        if !targets.is_empty() {
            targets.contains(&s.rng_seed)
        } else {
            s.rng_seed != self.start_rng
        }
    }
}

impl Objective for RngToggle {
    fn kind(&self) -> &'static str {
        "Rng::Toggle"
    }

    fn key(&self) -> String {
        let m = match self.mode {
            ToggleMode::DustWiggle => "dust",
            ToggleMode::JumpDust => "jump",
            ToggleMode::WaterSplash => "swim",
        };
        format!("RngToggle {:?} {} {:04x}", self.zone, m, self.start_rng)
    }

    fn obj_weight(&self, _b: &St) -> f64 {
        // Lightweight default so it assists RNG branching at choke points
        // without drowning out primary Star/Coin/Boss directives; boost via
        // Atlas `directive_rules` (`"Rng::Toggle": 12.0`) inside RNG stages!
        if !rng_targets().is_empty() { 4.0 } else { 0.6 }
    }

    fn base_criteria(&self, s: &St) -> bool {
        s.zone() == self.zone && s.controllable() && !s.modal()
    }

    fn ga_budget(&self) -> Option<GaBudget> {
        Some(GaBudget { population: 12, generations: 3, horizon: HORIZON })
    }

    fn eta(&self, s: &St, start: &St, _mem: &mut Mem) -> Eta {
        if s.zone() != self.zone || !s.alive() {
            return Eta::Lost;
        }
        let fwd = self.forward_progress(s);
        let mutated = self.rng_mutated(s);
        let moving = s.forward_vel >= 14.0 || s.action_has(ACT_FLAG_SWIMMING);
        let elapsed = s.frame.saturating_sub(start.frame);
        if mutated && (fwd >= MIN_FORWARD_TRAVEL || (elapsed >= 6 && moving && fwd >= 40.0)) {
            return Eta::Done;
        }
        // Smooth distance-to-goal: strongly rewards mutating RNG while advancing
        // forward (penalizing standing still so GA finds 0f / 1-2f micro-toggles).
        let rem_fwd = (MIN_FORWARD_TRAVEL - fwd).max(0.0) / 32.0;
        let rng_pen = if mutated { 0.0 } else { 25.0 };
        let stall_pen = if !moving && elapsed > 4 { 10.0 } else { 0.0 };
        Eta::Frames((rem_fwd + rng_pen + stall_pen) as f64)
    }

    fn steer_target(&self, s: &St) -> Option<[f32; 3]> {
        let base_yaw = self.heading[0].atan2(self.heading[1]);
        // Alternate ±30° micro-offset every 4 frames to trigger dust/skid RNG
        // while preserving net forward travel along `heading`.
        let jitter = match self.mode {
            ToggleMode::DustWiggle => if (s.frame / 4) % 2 == 0 { 0.45 } else { -0.45 },
            ToggleMode::JumpDust => if (s.frame / 6) % 2 == 0 { 0.25 } else { -0.25 },
            ToggleMode::WaterSplash => if (s.frame / 5) % 2 == 0 { 0.35 } else { -0.35 },
        };
        let a = base_yaw + jitter;
        Some([s.pos[0] + 600.0 * a.sin(), s.pos[1], s.pos[2] + 600.0 * a.cos()])
    }

    fn steer_button(&self, s: &St) -> u16 {
        match self.mode {
            ToggleMode::JumpDust if s.action == ACT_WALKING && (s.frame % 10 == 0) => buttons::A_BUTTON,
            ToggleMode::WaterSplash if s.action_has(ACT_FLAG_SWIMMING) && (s.frame % 6 == 0) => buttons::A_BUTTON,
            _ => 0,
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::extra::testkit::st;

    #[test]
    fn rng_toggle_generates_and_completes_on_forward_rng_mutation() {
        let mut s0 = st(14, [0.0, 0.0, 0.0], vec![]);
        s0.action = ACT_WALKING;
        s0.forward_vel = 32.0;
        s0.rng_seed = 0x1234;
        let mut out = Vec::new();
        RngToggle::generate_level(&s0, &mut out);
        assert_eq!(out.len(), 2, "ground moving emits JumpDust + DustWiggle");
        let obj = &out[0];
        assert_eq!(obj.kind(), "Rng::Toggle");

        let mut mem = Mem::default();
        // Same RNG even after moving forward -> not done yet.
        let mut same_rng = s0.clone();
        same_rng.frame = 10;
        same_rng.pos[2] = 200.0;
        assert!(matches!(obj.eta(&same_rng, &s0, &mut mem), Eta::Frames(f) if f >= 20.0));

        // Mutated RNG + forward travel -> Eta::Done!
        let mut moved = same_rng;
        moved.rng_seed = 0x5678;
        assert!(matches!(obj.eta(&moved, &s0, &mut mem), Eta::Done));
    }
}
