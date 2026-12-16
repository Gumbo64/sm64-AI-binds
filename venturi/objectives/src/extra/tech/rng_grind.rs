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
    obrrt_core::is_hub_level(level)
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

/// v116 `SnowCam`: buttons a zero-drift snow-zone camera tap may use. No
/// `L_CBUTTONS` / `R_CBUTTONS`: those rotate the camera, i.e. the stick frame
/// (`intendedYaw`), and Mario's line drifts with it.
pub const SNOW_CAM_TAP_MASK: u16 = buttons::D_CBUTTONS | buttons::U_CBUTTONS | buttons::R_TRIG | buttons::L_TRIG;

/// v116: `SnowCam` is offered only in snow zones (`L5A1` CCM / `L10A1` SL, where
/// `envfx_snow.c` particles are respawned from the camera pose with RNG) while
/// Mario cam is selected (`cf & 4 == 4`: the Console/VI-safe track, and the
/// only state in which an `R` tap keeps `cf & 4`).
#[inline]
pub fn snow_cam_allowed(s: &St) -> bool {
    is_snow_zone(s.level, s.area) && (s.cam_selection & 0x0004) != 0 && !s.modal()
}

/// v116: the 1-frame zoom/shoulder tap for `phase` (`0` when a camera button
/// was already down on `prev_btn`, so every tap is a fresh press, or outside
/// [`snow_cam_allowed`]). Cycle: `C_D`, `R`, `C_U` (never while
/// `ACT_FLAG_ALLOW_FIRST_PERSON` could open the first-person view), `L`.
#[inline]
pub fn snow_cam_tap(s: &St, prev_btn: u16, phase: usize) -> u16 {
    if !snow_cam_allowed(s) || (prev_btn & CAM_TAP_MASK) != 0 || (prev_btn & buttons::L_TRIG) != 0 {
        return 0;
    }
    let allow_c_up = (s.action & ACT_FLAG_ALLOW_FIRST_PERSON) == 0 || is_star_dance_or_cutscene(s);
    match phase % 4 {
        0 => buttons::D_CBUTTONS,
        1 => buttons::R_TRIG,
        2 if allow_c_up => buttons::U_CBUTTONS,
        2 => buttons::D_CBUTTONS,
        _ => buttons::L_TRIG,
    }
}

/// v116 `SnowCam` pad: the genome's stick is passed through **bit-exact** (no
/// micro-nudge, so the overlay itself adds `0.000u` of stick drift), `START`
/// and the camera-rotating `C_L` / `C_R` are stripped, and every other frame a
/// fresh [`snow_cam_tap`] is OR-ed in. `tap_phase` picks which tap comes first.
pub fn snow_cam_pad(s: &St, prev_btn: u16, step_idx: usize, tap_phase: usize, g: GamePad) -> (GamePad, bool) {
    let mut btn = g.button & !(buttons::START_BUTTON | buttons::L_CBUTTONS | buttons::R_CBUTTONS);
    // Keep taps 1 frame long: drop any tap button the genome would hold over.
    btn &= !(prev_btn & SNOW_CAM_TAP_MASK);
    let tap = if step_idx % 2 == 0 { snow_cam_tap(s, prev_btn, tap_phase + step_idx / 2) } else { 0 };
    btn |= tap;
    (GamePad::new(btn, g.stick_x, g.stick_y), tap != 0)
}

/// Reusable `PadOverlay` for the zero-drift `SnowCam` `Rng::Toggle` rollouts.
pub fn snow_cam_overlay(tap_phase: usize) -> PadOverlay {
    PadOverlay::keyed(move |traj, played, g| {
        let Some(s) = traj.last() else {
            return (g, false);
        };
        let prev_btn = played.last().map_or(s.prev_button, |p| p.button);
        snow_cam_pad(s, prev_btn, played.len(), tap_phase, g)
    })
}

/// v116 `WalkDust`: `act_walking` sets `PARTICLE_DUST` (RNG calls in the dust
/// spawner) exactly when `intendedMag - forwardVel > 16`.
pub const WALK_DUST_THRESHOLD: f32 = 16.0;

/// `adjust_analog_stick`: raw stick byte -> dead-zoned component (`|raw| < 8 -> 0`, else `raw -/+ 6`).
#[inline]
pub fn stick_deadzone(raw: i8) -> i32 {
    let r = raw as i32;
    if r <= -8 {
        r + 6
    } else if r >= 8 {
        r - 6
    } else {
        0
    }
}

/// Inverse of [`stick_deadzone`] (`None` for the unreachable `|adj| == 1` or out of `i8`).
#[inline]
fn stick_raw(adj: i32) -> Option<i8> {
    match adj {
        0 => Some(0),
        a if a.abs() == 1 => None,
        a => i8::try_from(a + 6 * a.signum()).ok(),
    }
}

/// `m->intendedMag` of a raw stick on normal ground (`(mag / 64)^2 * 64 / 2`, `mag` capped at 64).
#[inline]
pub fn stick_intended_mag(raw_x: i8, raw_y: i8) -> f32 {
    let (x, y) = (stick_deadzone(raw_x) as f32, stick_deadzone(raw_y) as f32);
    let mag = (x * x + y * y).sqrt().min(64.0);
    mag * mag / 128.0
}

/// Whether `act_walking` would raise `PARTICLE_DUST` for this stick at `forward_vel`.
#[inline]
pub fn walk_dust_on(forward_vel: f32, raw_x: i8, raw_y: i8) -> bool {
    stick_intended_mag(raw_x, raw_y) - forward_vel > WALK_DUST_THRESHOLD
}

fn gcd(a: i32, b: i32) -> i32 {
    if b == 0 { a.abs() } else { gcd(b, a % b) }
}

/// v116 exact-stick walk-dust toggle. Returns a raw stick whose dead-zoned
/// vector is an exact integer multiple of the same primitive direction as
/// `(raw_x, raw_y)` (identical `atan2s` input ratio -> identical
/// `intendedYaw`) and whose `intendedMag` sits on the OTHER side of the
/// `intendedMag - forwardVel > 16` dust threshold. Both the old and the new
/// `intendedMag` stay `>= forward_vel`, so `update_walking_speed` takes the
/// same `forwardVel <= targetSpeed` branch (`+= 1.1 - forwardVel / 43`) and
/// Mario's speed and position are unchanged (`0.000u` drift); only the dust
/// particle (and its RNG calls) flips. `None` when no such stick exists
/// (neutral stick, decelerating, `forward_vel >= 16` with dust off, or a
/// primitive direction with no usable integer multiple). Among valid sticks
/// the one whose magnitude is closest to the original is returned.
pub fn walk_dust_exact_stick(forward_vel: f32, raw_x: i8, raw_y: i8) -> Option<(i8, i8)> {
    let (ax, ay) = (stick_deadzone(raw_x), stick_deadzone(raw_y));
    let g = gcd(ax, ay);
    if g == 0 || forward_vel < 0.0 {
        return None;
    }
    let cur = stick_intended_mag(raw_x, raw_y);
    if cur < forward_vel {
        return None;
    }
    let was_on = cur - forward_vel > WALK_DUST_THRESHOLD;
    let (px, py) = (ax / g, ay / g);
    let mut best: Option<(i32, (i8, i8))> = None;
    for k in 1..=121 {
        if k == g {
            continue;
        }
        let (Some(rx), Some(ry)) = (stick_raw(px * k), stick_raw(py * k)) else {
            continue;
        };
        // Past the 64-unit cap the game rescales the stick with floats: stay inside it.
        if (px * k) * (px * k) + (py * k) * (py * k) > 64 * 64 {
            break;
        }
        let m = stick_intended_mag(rx, ry);
        if m < forward_vel || m <= 0.0 || (m - forward_vel > WALK_DUST_THRESHOLD) == was_on {
            continue;
        }
        let d = (k - g).abs();
        if best.is_none_or(|(bd, _)| d < bd) {
            best = Some((d, (rx, ry)));
        }
    }
    best.map(|(_, xy)| xy)
}

/// v116 `WalkDust` pad: on `ACT_WALKING` frames picked by the `phase` pattern
/// the genome stick is replaced by [`walk_dust_exact_stick`]; buttons are
/// untouched except `START` (never pause) — no camera button is ever added, so
/// `cf` cannot change.
pub fn walk_dust_pad(s: &St, step_idx: usize, phase: usize, g: GamePad) -> (GamePad, bool) {
    let btn = g.button & !buttons::START_BUTTON;
    let due = (step_idx + phase) % 4 < 1 + phase % 3;
    if due
        && s.controllable()
        && s.action == ACT_WALKING
        && let Some((x, y)) = walk_dust_exact_stick(s.forward_vel, g.stick_x, g.stick_y)
    {
        return (GamePad::new(btn, x, y), true);
    }
    (GamePad::new(btn, g.stick_x, g.stick_y), false)
}

/// Reusable `PadOverlay` for the zero-drift `WalkDust` `Rng::Toggle` rollouts.
pub fn walk_dust_overlay(phase: usize) -> PadOverlay {
    PadOverlay::keyed(move |traj, played, g| {
        let Some(s) = traj.last() else {
            return (g, false);
        };
        walk_dust_pad(s, played.len(), phase, g)
    })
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
    /// v116 zero-drift snow dial (`CCM` / `SL`, `cf & 4 == 4`): 1-frame
    /// `C_D` / `C_U` / `R` / `L` taps only, genome stick bit-exact
    /// ([`snow_cam_pad`]); shifts the `envfx_snow.c` RNG stream.
    SnowCam,
    /// v116 zero-drift ground dial (hub / course ground, `ACT_WALKING` below
    /// 16 speed): exact-`intendedYaw` stick magnitude toggles across the
    /// `intendedMag - forwardVel > 16` dust threshold ([`walk_dust_exact_stick`]).
    WalkDust,
}

pub struct RngToggle {
    zone: (u16, u8),
    start_pos: [f32; 3],
    heading: [f32; 2],
    start_rng: u16,
    mode: ToggleMode,
}

/// v116: `WalkDust` only exists where the threshold can be crossed with an
/// unchanged speed update: controllable `ACT_WALKING` below 16 speed (above
/// it `intendedMag <= 32` can never exceed `forwardVel + 16`).
#[inline]
pub fn walk_dust_allowed(s: &St) -> bool {
    s.controllable() && s.action == ACT_WALKING && (0.0..WALK_DUST_THRESHOLD).contains(&s.forward_vel)
}

impl RngToggle {
    /// Per-directive pattern phase for the v116 overlays (varies with the seed).
    fn phase(&self) -> usize {
        (self.start_rng as usize) % 12
    }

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
            // v116: zero-drift dials next to the (drifting) stick micro-nudges.
            if snow_cam_allowed(b) {
                out.push(Arc::new(RngToggle {
                    zone: b.zone(),
                    start_pos: b.pos,
                    heading,
                    start_rng: b.rng_seed,
                    mode: ToggleMode::SnowCam,
                }));
            }
            if walk_dust_allowed(b) {
                out.push(Arc::new(RngToggle {
                    zone: b.zone(),
                    start_pos: b.pos,
                    heading,
                    start_rng: b.rng_seed,
                    mode: ToggleMode::WalkDust,
                }));
            }
            return;
        }

        if !b.controllable() {
            return;
        }
        if walk_dust_allowed(b) {
            out.push(Arc::new(RngToggle {
                zone: b.zone(),
                start_pos: b.pos,
                heading,
                start_rng: b.rng_seed,
                mode: ToggleMode::WalkDust,
            }));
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
            ToggleMode::SnowCam => "snowcam",
            ToggleMode::WalkDust => "walkdust",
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
            // Never leave Mario cam mid-rollout: an `R` tap under `cf & 4 == 0` would not be VI-safe.
            ToggleMode::SnowCam => (s.cam_selection & 0x0004) != 0 && (s.controllable() || is_star_dance_or_cutscene(s)),
            _ => s.controllable(),
        }
    }

    fn pad_overlay(&self) -> Option<PadOverlay> {
        match self.mode {
            ToggleMode::MidLevelZeroF => Some(midlevel_zero_f_overlay()),
            ToggleMode::SnowCam => Some(snow_cam_overlay(self.phase())),
            ToggleMode::WalkDust => Some(walk_dust_overlay(self.phase())),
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
        if matches!(self.mode, ToggleMode::MidLevelZeroF | ToggleMode::SnowCam) && !s.controllable() && is_star_dance_or_cutscene(s) {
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
            // v116 zero-drift modes: dead straight, the overlay is the only perturbation.
            ToggleMode::SnowCam | ToggleMode::WalkDust => 0.0,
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
            ToggleMode::SnowCam if s.frame % 2 == 0 => snow_cam_tap(s, s.prev_button, self.phase() + s.frame as usize / 2),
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

    /// v116 `SnowCam`: SL/CCM + `cf & 4` only, stick bit-exact, 1-frame
    /// `C_D`/`C_U`/`R`/`L` taps, never `C_L`/`C_R`/`START`, `cf & 4` gate.
    #[test]
    fn v116_snow_cam_mode_is_stick_exact_and_cf4_gated() {
        let mut snow = st(10, [0.0, 0.0, 0.0], vec![]);
        snow.action = 0x0300_0880; // ACT_JUMP: airborne, no first-person
        snow.cam_selection = 0x0004;
        snow.rng_seed = 0x2222;
        let mut out = Vec::new();
        RngToggle::generate_level(&snow, &mut out);
        let keys: Vec<String> = out.iter().map(|o| o.key()).collect();
        assert!(keys.iter().any(|k| k.contains("snowcam")), "SL + cf=0x4 offers SnowCam: {keys:?}");
        assert!(keys.iter().any(|k| k.contains("mid0f")), "MidLevelZeroF is kept: {keys:?}");
        let cam = out.iter().find(|o| o.key().contains("snowcam")).unwrap();
        assert_eq!(cam.kind(), "Rng::Toggle");
        assert!(cam.pad_overlay().is_some());
        assert!(cam.base_criteria(&snow));
        // Dead-straight steering: the target sits exactly on the start heading.
        let tgt = cam.steer_target(&snow).unwrap();
        assert!(tgt[0].abs() < 1e-3 && (tgt[2] - 600.0).abs() < 1e-3, "{tgt:?}");

        // cf=0x0 (Lakitu) / non-snow course / CCM slide area: no SnowCam.
        for (lvl, area, cf) in [(10u16, 1u8, 0x0000u16), (14, 1, 0x0004), (10, 2, 0x0004), (5, 2, 0x0004)] {
            let mut s = snow.clone();
            (s.level, s.area, s.cam_selection) = (lvl, area, cf);
            let mut o = Vec::new();
            RngToggle::generate_level(&s, &mut o);
            assert!(o.iter().all(|x| !x.key().contains("snowcam")), "L{lvl}A{area} cf={cf:#x}");
            assert_eq!(snow_cam_tap(&s, 0, 0), 0, "no tap at L{lvl}A{area} cf={cf:#x}");
        }
        let mut ccm = snow.clone();
        ccm.level = 5;
        assert!(snow_cam_allowed(&ccm));
        // Leaving Mario cam mid-rollout closes the directive.
        let mut lakitu = snow.clone();
        lakitu.cam_selection = 0x0000;
        assert!(!cam.base_criteria(&lakitu));

        // The pad: stick bit-exact on every frame, taps are 1 frame long, only
        // zoom/shoulder buttons are ever added, START / C_L / C_R are stripped.
        let genome = GamePad::new(buttons::A_BUTTON | buttons::START_BUTTON | buttons::L_CBUTTONS | buttons::R_CBUTTONS, 37, -91);
        let mut prev = 0u16;
        let mut seen = 0u16;
        let mut taps = 0;
        for i in 0..32 {
            let (p, key) = snow_cam_pad(&snow, prev, i, 0, genome);
            assert_eq!((p.stick_x, p.stick_y), (37, -91), "stick must be bit-exact at step {i}");
            assert_eq!(p.button & (buttons::START_BUTTON | buttons::L_CBUTTONS | buttons::R_CBUTTONS), 0);
            assert_ne!(p.button & buttons::A_BUTTON, 0, "gameplay buttons pass through");
            let tap = p.button & SNOW_CAM_TAP_MASK;
            assert_eq!(key, tap != 0);
            assert!(tap.count_ones() <= 1);
            assert_eq!(tap & prev, 0, "taps are fresh 1-frame presses (step {i})");
            taps += (tap != 0) as usize;
            seen |= tap;
            prev = p.button;
        }
        assert!(taps >= 12, "a tap every other frame, got {taps}");
        assert_eq!(seen, SNOW_CAM_TAP_MASK, "cycles C_D / R / C_U / L");
        // Standing (ALLOW_FIRST_PERSON): C_U is never pressed (no first-person view).
        let mut stand = snow.clone();
        stand.action = 0x0C40_0201; // ACT_IDLE
        for ph in 0..8 {
            assert_eq!(snow_cam_tap(&stand, 0, ph) & buttons::U_CBUTTONS, 0);
        }
        // A held camera button blocks the next tap.
        assert_eq!(snow_cam_tap(&snow, buttons::D_CBUTTONS, 1), 0);
    }

    /// v116 `WalkDust`: exact-yaw stick magnitude toggle across
    /// `intendedMag - forwardVel > 16` with an unchanged speed update.
    #[test]
    fn v116_walk_dust_exact_stick_crosses_threshold_with_exact_yaw() {
        // Dead zone / intendedMag model.
        assert_eq!((stick_deadzone(7), stick_deadzone(8), stick_deadzone(-8), stick_deadzone(70)), (0, 2, -2, 64));
        assert!((stick_intended_mag(0, 70) - 32.0).abs() < 1e-6);
        assert!((stick_intended_mag(0, 127) - 32.0).abs() < 1e-6, "capped at 64");
        assert!(walk_dust_on(10.0, 0, 70) && !walk_dust_on(16.0, 0, 70));

        let collinear = |a: (i8, i8), b: (i8, i8)| {
            let (ax, ay, bx, by) = (stick_deadzone(a.0), stick_deadzone(a.1), stick_deadzone(b.0), stick_deadzone(b.1));
            ax * by - ay * bx == 0 && ax * bx + ay * by > 0
        };
        let mut toggled = 0;
        for &(x, y) in &[(0i8, 70i8), (70, 0), (0, -70), (-38, 38), (38, 70), (22, -54), (0, 60), (-70, 0), (30, 30), (14, 38)] {
            for fv in [0.0f32, 3.5, 8.0, 12.0, 15.9] {
                let cur = stick_intended_mag(x, y);
                let Some((nx, ny)) = walk_dust_exact_stick(fv, x, y) else { continue };
                toggled += 1;
                assert!(collinear((x, y), (nx, ny)), "({x},{y}) -> ({nx},{ny}) must keep the exact direction");
                assert_ne!(walk_dust_on(fv, x, y), walk_dust_on(fv, nx, ny), "({x},{y}) fv={fv}: dust must flip");
                let new = stick_intended_mag(nx, ny);
                // Same `forwardVel <= targetSpeed` branch before and after -> same speed update.
                assert!(cur >= fv && new >= fv && new > 0.0, "({x},{y}) fv={fv}: {cur} -> {new}");
            }
        }
        assert!(toggled >= 30, "most simple-ratio sticks must be toggleable, got {toggled}");
        // Full stick up at 8 speed: dust on (32 - 8 > 16) -> lowered to <= 24 intendedMag, still >= 8.
        let (nx, ny) = walk_dust_exact_stick(8.0, 0, 70).unwrap();
        assert_eq!(nx, 0);
        let m = stick_intended_mag(nx, ny);
        assert!((8.0..=24.0).contains(&m), "{m}");
        // Dust off (intendedMag 18 at 8 speed) -> raised above 24.
        let (rx, ry) = (0i8, 54i8); // adj 48 -> 18.0
        assert!(!walk_dust_on(8.0, rx, ry));
        let (nx, ny) = walk_dust_exact_stick(8.0, rx, ry).unwrap();
        assert!(nx == 0 && stick_intended_mag(nx, ny) - 8.0 > WALK_DUST_THRESHOLD);
        // No toggle: neutral stick, >= 16 speed with dust off, decelerating (intendedMag < speed).
        assert_eq!(walk_dust_exact_stick(8.0, 0, 0), None);
        assert_eq!(walk_dust_exact_stick(20.0, 0, 70), None);
        assert_eq!(walk_dust_exact_stick(14.0, 0, 30), None);

        // Directive wiring: hub walking below 16 speed offers WalkDust, not at 32.
        let mut hub = st(6, [0.0, 0.0, 0.0], vec![]);
        hub.action = ACT_WALKING;
        hub.forward_vel = 9.0;
        hub.rng_seed = 0x0004;
        let mut out = Vec::new();
        RngToggle::generate_level(&hub, &mut out);
        let wd = out.iter().find(|o| o.key().contains("walkdust")).expect("hub WalkDust");
        assert!(wd.pad_overlay().is_some());
        assert_eq!(wd.steer_button(&hub), 0, "WalkDust never presses a button");
        let mut fast = hub.clone();
        fast.forward_vel = 32.0;
        let mut out_fast = Vec::new();
        RngToggle::generate_level(&fast, &mut out_fast);
        assert!(out_fast.iter().all(|o| !o.key().contains("walkdust")));
        // The pad only ever changes the stick (exactly collinear) on ACT_WALKING frames.
        let g = GamePad::new(buttons::B_BUTTON | buttons::START_BUTTON, 0, 70);
        let mut changed = 0;
        for i in 0..16 {
            let (p, key) = walk_dust_pad(&hub, i, 4, g);
            assert_eq!(p.button, buttons::B_BUTTON, "buttons untouched except START");
            assert_eq!(key, (p.stick_x, p.stick_y) != (0, 70));
            assert!(collinear((0, 70), (p.stick_x, p.stick_y)));
            changed += key as usize;
        }
        assert!((1..16).contains(&changed), "pattern toggles some frames, not all: {changed}");
        let mut air = hub.clone();
        air.action = 0x0300_0880;
        assert_eq!(walk_dust_pad(&air, 0, 0, g), (GamePad::new(buttons::B_BUTTON, 0, 70), false));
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
