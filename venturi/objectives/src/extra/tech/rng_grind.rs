//! `Rng::Toggle` (`OBRRT_TECH` name `rnggrind`, `Tag::Movement`):
//! Generalized movement-preserving RNG branching directive usable anywhere in
//! the game (mid-TTC, mid-100c, castle hub, or approaching any `RngLens` choke
//! point — collapsing `x * y * z -> x + y + z + c`).
//!
//! Tracks forward travel along Mario's heading while injecting minimal `0f` /
//! `1–3f` universal SM64 RNG micro-toggles:
//! - In castle hubs (`L6`/`L16`/`L26`): ground/slide dust wiggle, hop/dive-rollout
//!   dust burst, and water splash jitter.
//! - Inside non-hub courses (`!is_hub_level(level)`): `MidLevelZeroF` `0f`-preserving
//!   perturbations via `midlevel_zero_f_overlay()`, calibrated to empirical mid-level
//!   telemetry (`runs/gpu_gates/midlevel_0f_survey.json`):
//!   * **`stick_micro_1_3u`** (`±1..±3u` 1f micro-nudge — 71.6% preserved, #1 cleanest
//!     universal shift across all courses) + **`stick_wiggle_2f`** (`+d, -d` zero-net
//!     2f wiggle — #1 overall mid-level + exit shift yield),
//!   * **snow-zone 1-frame camera taps** (`L_CBUTTONS`, `R_CBUTTONS`, `D_CBUTTONS`, safe
//!     `U_CBUTTONS` when `!ACT_FLAG_ALLOW_FIRST_PERSON`, and safe `R_TRIG` only when
//!     `cam_selection & 0x0004 != 0`) gated onto snow zones (`L5A1` CCM & `L10A1` SL,
//!     where snow-particle camera shifts fire, avoiding wasted taps in non-snow courses),
//!   * safe star-dance / cutscene button taps that burn/shift RNG without altering
//!     Mario's trajectory.
//!
//! Optional `atlas_search --rng-targets <hex,hex,...>` (or decimal) prioritizes hitting
//! exact target `gRandomSeed16` values (e.g. GPU Op-8 top seeds).

use std::sync::Arc;

use obrrt_core::layout::{ACT_FLAG_AIR, ACT_FLAG_SWIMMING};
use obrrt_core::{Eta, GaBudget, GamePad, Mem, Objective, PadOverlay, St, buttons};

/// `Mem::flags` bit: an `--rng-targets` seed was hit on some frame after the start (v105 latch).
const RNG_TARGET_HIT: u32 = 1 << 0;

/// v105: latches (in `mem`) whether any frame after `start` sat on one of `targets`.
fn latch_target_hit(targets: &[u16], s: &St, start: &St, mem: &mut Mem) -> bool {
    if s.frame > start.frame && targets.contains(&s.rng_seed) {
        mem.flags |= RNG_TARGET_HIT;
    }
    mem.flags & RNG_TARGET_HIT != 0
}
const ACT_WALKING: u32 = 0x0400_0440;
const ACT_TURNING_AROUND: u32 = 0x0000_0443;
const ACT_DECELERATING: u32 = 0x0400_044A;
const ACT_BUTT_SLIDE: u32 = 0x0084_0452;
const ACT_DIVE_SLIDE: u32 = 0x0088_0456;
const ACT_CROUCH_SLIDE: u32 = 0x0480_8459;
const ACT_STAR_DANCE_EXIT: u32 = 0x0000_1302;
const ACT_STAR_DANCE_NO_EXIT: u32 = 0x0000_1303;
const ACT_STAR_DANCE_WATER: u32 = 0x0000_1307;
const ACT_FALL_AFTER_STAR_GRAB: u32 = 0x0000_1904;
const ACT_FLAG_ALLOW_FIRST_PERSON: u32 = 0x0400_0000;

const CAM_TAP_MASK: u16 = buttons::L_CBUTTONS
    | buttons::R_CBUTTONS
    | buttons::D_CBUTTONS
    | buttons::U_CBUTTONS
    | buttons::R_TRIG;

const HORIZON: usize = 36;
const MIN_FORWARD_TRAVEL: f32 = 110.0;

/// True for Castle hub levels (`L6` Inside Castle, `L16` Castle Grounds, `L26` Castle Courtyard).
#[inline]
pub fn is_hub_level(level: u16) -> bool {
    matches!(level, 6 | 16 | 26)
}

/// True for snow-particle zones (`L5A1` CCM exterior & `L10A1` SL exterior) where
/// 1-frame camera taps empirically shift snow-particle RNG (`12` shifts in `88f` on
/// `L10A1` vs `0` shifts in non-snow courses `WF`/`SSL`/`HMC`).
#[inline]
pub fn is_snow_zone(level: u16, area: u8) -> bool {
    (level == 5 && area == 1) || (level == 10 && area == 1)
}

/// True during star-dance or non-modal cutscene actions where trajectory is locked
/// and safe camera/button taps can shift RNG at guaranteed `0f` cost.
#[inline]
pub fn is_star_dance_or_cutscene(s: &St) -> bool {
    !s.modal()
        && (matches!(
            s.action,
            ACT_STAR_DANCE_EXIT
                | ACT_STAR_DANCE_NO_EXIT
                | ACT_STAR_DANCE_WATER
                | ACT_FALL_AFTER_STAR_GRAB
        ) || !s.controllable())
}

/// Chooses a safe 1-frame camera tap (`0` if any camera button was held on `prev_btn`).
/// Never presses `START_BUTTON`, never presses `U_CBUTTONS` during `ACT_FLAG_ALLOW_FIRST_PERSON`,
/// and never presses `R_TRIG` under `cf=0x0` (`cam_selection & 0x0004 == 0`).
#[inline]
pub fn safe_midlevel_cam_tap(s: &St, prev_btn: u16, phase: usize) -> u16 {
    if (prev_btn & CAM_TAP_MASK) != 0 {
        return 0;
    }
    let allow_c_up = (s.action & ACT_FLAG_ALLOW_FIRST_PERSON) == 0 || is_star_dance_or_cutscene(s);
    let allow_r_trig = (s.cam_selection & 0x0004) != 0;
    match phase % 5 {
        0 => buttons::L_CBUTTONS,
        1 => buttons::R_CBUTTONS,
        2 => buttons::D_CBUTTONS,
        3 => {
            if allow_c_up {
                buttons::U_CBUTTONS
            } else {
                buttons::L_CBUTTONS
            }
        }
        _ => {
            if allow_r_trig {
                buttons::R_TRIG
            } else {
                buttons::R_CBUTTONS
            }
        }
    }
}

/// Applies a zero-net-drift stick micro-perturbation on controllable grounded/skid/water/air
/// frames (leaving stick untouched on star-dance/cutscene frames):
/// - Primary (`step_idx % 10 < 6`): `stick_micro_1_3u` (`±1..±3u` paired micro-nudges,
///   71.6% preservation across courses).
/// - Secondary (`step_idx % 10 >= 6`): `stick_wiggle_2f` (`+d, -d` zero-net 2f wiggles
///   `±8u` / `±12u`, #1 mid-level + exit shift yield & Class C `gt-1` absorber).
#[inline]
pub fn midlevel_stick_micro_wiggle(s: &St, step_idx: usize, g: GamePad) -> (i8, i8) {
    if !s.controllable() || is_star_dance_or_cutscene(s) {
        return (g.stick_x, g.stick_y);
    }
    const DELTAS: [(i8, i8); 10] = [
        (1, 0),
        (-1, 0),
        (0, 2),
        (0, -2),
        (3, -1),
        (-3, 1),
        (8, 0),
        (-8, 0),
        (0, 12),
        (0, -12),
    ];
    let (dx, dy) = DELTAS[step_idx % DELTAS.len()];
    (g.stick_x.saturating_add(dx), g.stick_y.saturating_add(dy))
}

/// Mid-level `0f`-preserving RNG perturbation step:
/// - Strips `START_BUTTON` (never flips `cam_bit2`).
/// - Applies `stick_micro_1_3u` + `stick_wiggle_2f` on all controllable non-hub frames.
/// - Gates 1-frame camera taps (`L_CBUTTONS`/`R_CBUTTONS`/`D_CBUTTONS`/safe `U_CBUTTONS`/safe `R_TRIG`)
///   strictly onto snow zones (`L5A1` CCM, `L10A1` SL) and trajectory-locked star-dance/cutscene frames.
pub fn midlevel_zero_f_pad(s: &St, prev_btn: u16, step_idx: usize, g: GamePad) -> (GamePad, bool) {
    let (sx, sy) = midlevel_stick_micro_wiggle(s, step_idx, g);
    let mut btn = g.button & !buttons::START_BUTTON;
    let in_dance = !s.controllable() || is_star_dance_or_cutscene(s);
    let cam_allowed = in_dance || is_snow_zone(s.level, s.area);
    let tap_due = cam_allowed
        && if in_dance || s.action_has(ACT_FLAG_AIR) {
            step_idx % 3 == 1
        } else {
            step_idx % 4 == 1
        };
    let tap = if tap_due {
        safe_midlevel_cam_tap(s, prev_btn, (s.frame as usize).wrapping_add(step_idx))
    } else {
        0
    };
    btn |= tap;
    let changed = tap != 0 || sx != g.stick_x || sy != g.stick_y;
    (GamePad::new(btn, sx, sy), changed)
}

/// Reusable `PadOverlay` for non-hub `MidLevelZeroF` `Rng::Toggle` rollouts.
pub fn midlevel_zero_f_overlay() -> PadOverlay {
    PadOverlay::keyed(|traj, played, g| {
        let Some(s) = traj.last() else {
            return (g, false);
        };
        let prev_btn = played.last().map_or(s.prev_button, |p| p.button);
        midlevel_zero_f_pad(s, prev_btn, played.len(), g)
    })
}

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
    obrrt_core::rng::set_runtime_rng_targets(targets)
}

fn rng_targets() -> &'static [u16] {
    obrrt_core::rng::runtime_rng_targets()
}

/// Whether `seed` is one of the configured `--rng-targets`.
pub fn is_rng_target(seed: u16) -> bool {
    rng_targets().contains(&seed)
}

/// Returns `true` when explicit `--rng-targets` seeds were configured for this process.
pub fn has_rng_targets() -> bool {
    !rng_targets().is_empty()
}

/// v102: exact minimum LFSR forward step distance from `seed` to the runtime
/// `--rng-targets` (`None` when no targets are set or none is reachable).
pub fn rng_target_dist(seed: u16) -> Option<u32> {
    obrrt_core::rng::min_lfsr_forward_dist(seed, rng_targets())
}

/// v102: smooth monotone RNG-ladder penalty in `[0, cap]` for an LFSR forward
/// distance (`0` on an exact hit, `~log2(1 + d)` scaled, capped at `cap`).
pub fn lfsr_ladder_pen(d: Option<u32>, cap: f64) -> f64 {
    match d {
        Some(0) => 0.0,
        Some(d) => (2.0 + 1.5 * ((1 + d) as f64).log2()).min(cap),
        None => cap,
    }
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
enum ToggleMode {
    /// Ground/slide stick micro-wiggle + dust trigger (0f–1f cost, castle hub).
    DustWiggle,
    /// Brief hop/dive-rollout dust burst (+2..6 RNG calls, 1–2f cost).
    JumpDust,
    /// Water splash / swim stroke jitter.
    WaterSplash,
    /// Non-hub `0f`-preserving mid-level perturbations: safe 1-frame camera taps,
    /// `±1..±3` stick micro-wiggles, and safe airborne/star-dance/cutscene button taps.
    MidLevelZeroF,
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
        if b.modal() || b.level == 1 || !b.alive() {
            return;
        }
        let rad = b.yaw as f32 * std::f32::consts::TAU / 65536.0;
        let heading = [rad.sin(), rad.cos()];

        if !is_hub_level(b.level) {
            if !b.controllable() && !is_star_dance_or_cutscene(b) {
                return;
            }
            if b.controllable() && !b.action_has(ACT_FLAG_SWIMMING) && !b.action_has(ACT_FLAG_AIR) && b.forward_vel >= 16.0 {
                // Keep 2 directives on fast non-hub ground: JumpDust + primary MidLevelZeroF.
                out.push(Arc::new(RngToggle {
                    zone: b.zone(),
                    start_pos: b.pos,
                    heading,
                    start_rng: b.rng_seed,
                    mode: ToggleMode::JumpDust,
                }));
            }
            out.push(Arc::new(RngToggle {
                zone: b.zone(),
                start_pos: b.pos,
                heading,
                start_rng: b.rng_seed,
                mode: ToggleMode::MidLevelZeroF,
            }));
            return;
        }

        if !b.controllable() {
            return;
        }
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

    /// v105: with `--rng-targets`, a target hit is LATCHED in `mem` (any frame after
    /// the start). In-level RNG burns every frame (THI shallow-water splash, snow,
    /// enemies), so the seed equals a target only transiently; the old
    /// same-frame check (`rng_seed` on target AND forward travel done on that very
    /// frame) almost never held: THI:100c `--rng-targets <14>` went `20/0`.
    fn rng_mutated(&self, s: &St, start: &St, mem: &mut Mem) -> bool {
        let targets = rng_targets();
        if !targets.is_empty() { latch_target_hit(targets, s, start, mem) } else { s.rng_seed != self.start_rng }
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
            ToggleMode::MidLevelZeroF => "mid0f",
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
        if s.zone() != self.zone || s.modal() || !s.alive() {
            return false;
        }
        match self.mode {
            ToggleMode::MidLevelZeroF => s.controllable() || is_star_dance_or_cutscene(s),
            _ => s.controllable(),
        }
    }

    fn pad_overlay(&self) -> Option<PadOverlay> {
        match self.mode {
            ToggleMode::MidLevelZeroF => Some(midlevel_zero_f_overlay()),
            _ => None,
        }
    }

    fn ga_budget(&self) -> Option<GaBudget> {
        Some(GaBudget { population: 12, generations: 3, horizon: HORIZON })
    }

    fn eta(&self, s: &St, start: &St, mem: &mut Mem) -> Eta {
        if s.zone() != self.zone || !s.alive() {
            return Eta::Lost;
        }
        let mutated = self.rng_mutated(s, start, mem);
        // During trajectory-locked star-dance / cutscene frames, any RNG shift is guaranteed 0f cost.
        if self.mode == ToggleMode::MidLevelZeroF && !s.controllable() && is_star_dance_or_cutscene(s) {
            return if mutated { Eta::Done } else { Eta::Frames(12.0) };
        }
        let fwd = self.forward_progress(s);
        let moving = s.forward_vel >= 14.0 || s.action_has(ACT_FLAG_SWIMMING) || s.action_has(ACT_FLAG_AIR);
        let elapsed = s.frame.saturating_sub(start.frame);
        if mutated && (fwd >= MIN_FORWARD_TRAVEL || (elapsed >= 6 && moving && fwd >= 40.0)) {
            return Eta::Done;
        }
        // v105: an exact `--rng-targets` hit is the goal itself; only require that
        // Mario kept moving (no standing-still toggles), not 160u of straight travel
        // (swimming/circling in THI shallow water rarely nets forward progress).
        if mutated && has_rng_targets() && moving && elapsed >= 1 {
            return Eta::Done;
        }
        // Smooth distance-to-goal: strongly rewards mutating RNG while advancing
        // forward (penalizing standing still so GA finds 0f / 1-2f micro-toggles).
        let rem_fwd = (MIN_FORWARD_TRAVEL - fwd).max(0.0) / 32.0;
        // v102: with runtime `--rng-targets`, a monotone LFSR-distance ladder
        // (exact forward step distance) instead of a flat 25-frame cliff.
        let rng_pen = if mutated {
            0.0
        } else if has_rng_targets() {
            lfsr_ladder_pen(rng_target_dist(s.rng_seed), 25.0) as f32
        } else {
            25.0
        };
        let stall_pen = if !moving && elapsed > 4 { 10.0 } else { 0.0 };
        Eta::Frames((rem_fwd + rng_pen + stall_pen) as f64)
    }

    fn steer_target(&self, s: &St) -> Option<[f32; 3]> {
        let base_yaw = self.heading[0].atan2(self.heading[1]);
        // Hub modes use wider dust wiggle; MidLevelZeroF preserves near-straight heading
        // (±0.03 rad) while its overlay applies ±1..±3 stick micro-wiggles + 1f cam taps.
        let jitter = match self.mode {
            ToggleMode::DustWiggle => if (s.frame / 4) % 2 == 0 { 0.45 } else { -0.45 },
            ToggleMode::JumpDust => if (s.frame / 6) % 2 == 0 { 0.25 } else { -0.25 },
            ToggleMode::WaterSplash => if (s.frame / 5) % 2 == 0 { 0.35 } else { -0.35 },
            ToggleMode::MidLevelZeroF => if (s.frame / 2) % 2 == 0 { 0.03 } else { -0.03 },
        };
        let a = base_yaw + jitter;
        Some([s.pos[0] + 600.0 * a.sin(), s.pos[1], s.pos[2] + 600.0 * a.cos()])
    }

    fn steer_button(&self, s: &St) -> u16 {
        match self.mode {
            ToggleMode::JumpDust if s.action == ACT_WALKING && (s.frame % 10 == 0) => buttons::A_BUTTON,
            ToggleMode::WaterSplash if s.action_has(ACT_FLAG_SWIMMING) && (s.frame % 6 == 0) => buttons::A_BUTTON,
            ToggleMode::MidLevelZeroF
                if s.frame % 4 == 1 && (is_snow_zone(s.level, s.area) || is_star_dance_or_cutscene(s)) =>
            {
                safe_midlevel_cam_tap(s, s.prev_button, s.frame as usize)
            }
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
        assert_eq!(out.len(), 2, "ground moving emits JumpDust + MidLevelZeroF");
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

    #[test]
    fn v105_rng_toggle_latches_transient_target_hits() {
        // THI shallow water: the seed burns every frame, so it sits on a target for one
        // frame only; the latch must keep that hit for the rest of the trajectory.
        let targets = [0x6850u16, 0x3f3e];
        let mut s0 = st(13, [0.0, 0.0, 0.0], vec![]);
        s0.rng_seed = 0x6850;
        let mut mem = Mem::default();
        assert!(!latch_target_hit(&targets, &s0, &s0, &mut mem), "the start frame itself never counts");
        let mut s1 = s0.clone();
        s1.frame = s0.frame + 3;
        s1.rng_seed = 0x1111;
        assert!(!latch_target_hit(&targets, &s1, &s0, &mut mem));
        let mut hit = s1.clone();
        hit.frame = s0.frame + 4;
        hit.rng_seed = 0x3f3e;
        assert!(latch_target_hit(&targets, &hit, &s0, &mut mem));
        let mut later = hit.clone();
        later.frame = s0.frame + 9;
        later.rng_seed = 0x2222;
        assert!(latch_target_hit(&targets, &later, &s0, &mut mem), "transient hit stays latched");
        assert!(!latch_target_hit(&targets, &later, &s0, &mut Mem::default()));
    }

    #[test]
    fn midlevel_zero_f_emits_safe_cam_taps_micro_wiggles_and_star_dance_taps() {
        // 1. Non-hub course (L14 TTC) emits MidLevelZeroF with pad_overlay; hub (L6) keeps DustWiggle.
        let mut course_air = st(14, [0.0, 500.0, 0.0], vec![]);
        course_air.action = 0x0300_0880; // ACT_JUMP (airborne, !ACT_FLAG_ALLOW_FIRST_PERSON)
        course_air.cam_selection = 0x0000; // cf=0x0 (Lakitu Stop: R_TRIG unsafe!)
        course_air.rng_seed = 0x1111;
        let mut out_air = Vec::new();
        RngToggle::generate_level(&course_air, &mut out_air);
        assert_eq!(out_air.len(), 1);
        assert!(out_air[0].key().contains("mid0f"));
        assert!(out_air[0].pad_overlay().is_some());

        let mut hub = st(6, [0.0, 0.0, 0.0], vec![]);
        hub.action = ACT_WALKING;
        hub.forward_vel = 32.0;
        let mut out_hub = Vec::new();
        RngToggle::generate_level(&hub, &mut out_hub);
        assert_eq!(out_hub.len(), 2);
        assert!(out_hub.iter().all(|o| !o.key().contains("mid0f")));

        // 2. Non-snow course (L9 BoB / L24 WF): applies stick_micro_1_3u (±1..3) + stick_wiggle_2f (±8/±12)
        //    with ZERO wasted camera taps and strips START!
        let mut nonsnow = st(24, [0.0, 0.0, 0.0], vec![]);
        nonsnow.action = ACT_WALKING;
        nonsnow.cam_selection = 0x0004;
        let base_pad = GamePad::new(buttons::START_BUTTON, 40, 80);
        for step in 0..10usize {
            nonsnow.frame = step as u32;
            let (p, changed) = midlevel_zero_f_pad(&nonsnow, 0, step, base_pad);
            assert!(changed);
            assert_eq!(p.button & buttons::START_BUTTON, 0, "must never press START");
            assert_eq!(p.button & CAM_TAP_MASK, 0, "non-snow controllable course must NOT waste camera taps");
            let dx = (p.stick_x as i32 - 40).abs();
            let dy = (p.stick_y as i32 - 80).abs();
            let mag = dx.max(dy);
            if step < 6 {
                assert!((1..=3).contains(&mag), "stick_micro_1_3u must be ±1..±3, got ({dx},{dy})");
            } else {
                assert!(mag == 8 || mag == 12, "stick_wiggle_2f must be ±8 or ±12, got ({dx},{dy})");
            }
        }
        // Adjacent pairs in stick_micro_1_3u & stick_wiggle_2f cancel to exact zero net impulse!
        for pair in (0..10usize).step_by(2) {
            let (p0, _) = midlevel_zero_f_pad(&nonsnow, 0, pair, GamePad::new(0, 40, 80));
            let (p1, _) = midlevel_zero_f_pad(&nonsnow, 0, pair + 1, GamePad::new(0, 40, 80));
            assert_eq!((p0.stick_x as i32 - 40) + (p1.stick_x as i32 - 40), 0);
            assert_eq!((p0.stick_y as i32 - 80) + (p1.stick_y as i32 - 80), 0);
        }

        // 3. Snow zone (L10A1 SL): emits BOTH stick micro-wiggles AND safe 1f camera taps
        //    (respecting !ACT_FLAG_ALLOW_FIRST_PERSON for U_CBUTTONS and cf!=0x0 for R_TRIG)!
        let mut snow = st(10, [0.0, 0.0, 0.0], vec![]);
        snow.area = 1;
        snow.action = ACT_WALKING; // has ACT_FLAG_ALLOW_FIRST_PERSON (0x0400_0000)
        snow.cam_selection = 0x0000; // cf=0x0 -> R_TRIG must NOT be emitted!
        for phase in 0..10usize {
            snow.frame = phase as u32;
            let (p, changed) = midlevel_zero_f_pad(&snow, 0, 1, base_pad);
            assert!(changed);
            assert_eq!(p.button & buttons::START_BUTTON, 0, "must never press START");
            assert_eq!(p.button & buttons::U_CBUTTONS, 0, "must not press U_CBUTTONS on ACT_WALKING");
            assert_eq!(p.button & buttons::R_TRIG, 0, "must not press R_TRIG under cf=0x0");
            assert_ne!(p.button & (buttons::L_CBUTTONS | buttons::R_CBUTTONS | buttons::D_CBUTTONS), 0);
        }

        // Under cf=0x4 (cam_selection & 0x0004 != 0) & airborne (!ACT_FLAG_ALLOW_FIRST_PERSON):
        // both safe U_CBUTTONS (phase%5==3) and safe R_TRIG (phase%5==4) are allowed!
        course_air.cam_selection = 0x0004;
        assert_eq!(safe_midlevel_cam_tap(&course_air, 0, 3), buttons::U_CBUTTONS);
        assert_eq!(safe_midlevel_cam_tap(&course_air, 0, 4), buttons::R_TRIG);
        // Consecutive-frame guard: no double tap when previous frame already tapped a cam button!
        assert_eq!(safe_midlevel_cam_tap(&course_air, buttons::L_CBUTTONS, 0), 0);

        // 4. Star-dance cutscene in non-hub course: generates MidLevelZeroF, keeps stick untouched,
        //    emits safe camera tap, and completes immediately on RNG mutation!
        let mut dance = st(14, [0.0, 500.0, 0.0], vec![]);
        dance.action = ACT_STAR_DANCE_EXIT;
        dance.rng_seed = 0x2222;
        let mut out_dance = Vec::new();
        RngToggle::generate_level(&dance, &mut out_dance);
        assert_eq!(out_dance.len(), 1);
        assert!(out_dance[0].key().contains("mid0f"));

        let (p_dance, ch) = midlevel_zero_f_pad(&dance, 0, 1, GamePad::new(0, 0, 0));
        assert!(ch);
        assert_eq!((p_dance.stick_x, p_dance.stick_y), (0, 0), "star-dance must leave stick untouched");
        assert_ne!(p_dance.button & CAM_TAP_MASK, 0, "star-dance must emit safe 1f camera tap");

        let mut mem = Mem::default();
        assert!(matches!(out_dance[0].eta(&dance, &dance, &mut mem), Eta::Frames(_)));
        let mut dance_mut = dance.clone();
        dance_mut.rng_seed = 0x3333;
        assert_eq!(out_dance[0].eta(&dance_mut, &dance, &mut mem), Eta::Done);
    }
}
