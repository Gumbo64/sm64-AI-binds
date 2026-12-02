//! Pause buffering for BLJ chains (`OBRRT_PAUSE_BUF=1`, default off): a
//! structured overlay on a chain overlay, not a genome bit.
//!
//! Mechanism (game_init.c read_controller_inputs: `buttonPressed = button &
//! (button ^ buttonDown)`, polled every frame, paused or not): a chain press
//! that lands in its own jump frame leaves Mario in ACT_LONG_JUMP_LAND with
//! A held, so the next game frame can't press A again (no fresh press); it
//! is a ground frame that moves him the full |fv| (common_landing_action ->
//! perform_ground_step) and adds a frame to the cycle. Pressing START on the
//! press frame pauses the game at the end of that frame (play_mode_normal);
//! during the pause A is released, START (or A) unpauses, and the first game
//! frame after sees a fresh A: one press per game frame, no ground frame
//! between. Each pause costs real frames (the TAS's pattern, 2026 120-star
//! f1804-1808 / f1810-1814: press+START, Z(+L), Z+START(+L), Z, press: 3
//! frozen frames per buffered press), so it is slower in real time than the
//! 2-frame cycle (4 frames vs 2 per x1.5); it pays only where the ground
//! frame's travel would carry Mario off the spot that ends each jump early
//! (a short slope, a ledge before a wall stall). Our clocks are emulator
//! frames, so the frozen frames count, as they do in the real game.
//!
//! [`wrap`]: on a chain press (A on ACT_LONG_JUMP_LAND) at a backward speed
//! of at least [`min_speed`] when Mario isn't wall-stalled, add START; then
//! play [`TAIL`] while paused; then hand back to the chain overlay, which
//! sees A released and presses at once.

use std::sync::OnceLock;

use obrrt_core::buttons::{A_BUTTON, B_BUTTON, START_BUTTON, Z_TRIG};
use obrrt_core::{GamePad, PadOverlay, St};

const ACT_LONG_JUMP_LAND: u32 = 0x0000_0479;

/// The frames after a buffered press (press + START): Z, Z + START
/// (unpause), Z. Verified in run/examples/moatwarp_lab.rs `pause`.
pub const TAIL: [u16; 3] = [Z_TRIG, Z_TRIG | START_BUTTON, Z_TRIG];

#[derive(Clone, Copy, PartialEq, Eq)]
enum Mode {
    /// Disabled (`OBRRT_PAUSE_BUF=0`).
    Off,
    /// Genome-selectable (`OBRRT_PAUSE_BUF` unset or `auto`): buffers a BLJ press
    /// when `genome.button & B_BUTTON != 0` (`B` is unused on `ACT_LONG_JUMP_LAND`
    /// press frames, so the GA can selectively pause-buffer tight slopes/risers
    /// without paying +3 frozen frames on long staircases!).
    Auto,
    /// Forced (`OBRRT_PAUSE_BUF=1`): deterministically buffers every eligible press.
    Always,
}

fn mode() -> Mode {
    static M: OnceLock<Mode> = OnceLock::new();
    *M.get_or_init(|| match std::env::var("OBRRT_PAUSE_BUF").ok().as_deref() {
        Some("1") | Some("always") | Some("true") => Mode::Always,
        Some("0") | Some("off") | Some("false") => Mode::Off,
        _ => Mode::Auto,
    })
}

pub fn on() -> bool {
    mode() == Mode::Always
}

/// Position in an open pause sequence: `Some(k)` if the next pad is TAIL[k].
fn open_seq(played: &[GamePad]) -> Option<usize> {
    let j = played.iter().rposition(|p| p.button & (A_BUTTON | START_BUTTON) == A_BUTTON | START_BUTTON)?;
    let k = played.len() - 1 - j;
    (k < TAIL.len() && played[j + 1..].iter().zip(TAIL).all(|(p, t)| p.button == t)).then_some(k)
}

/// The backward speed from which a chain press is buffered
/// (`OBRRT_PAUSE_BUF_MIN`, default 200): a ground frame then moves Mario at
/// least that far, off most BLJ spots (the JRB dock's TAS chain buffers
/// from -246, the moat bank's from -539).
fn min_speed() -> f32 {
    static V: OnceLock<f32> = OnceLock::new();
    *V.get_or_init(|| std::env::var("OBRRT_PAUSE_BUF_MIN").ok().and_then(|v| v.parse().ok()).unwrap_or(200.0))
}

/// Whether Mario is wall-stalled: his last frame (a landing, or a jump that
/// came straight down) didn't move him (a
/// ground frame there costs no distance, so no buffer: the TAS's moat-bank
/// stall re-jumps unbuffered, f1814-1820).
fn stalled(traj: &[St]) -> bool {
    let n = traj.len();
    // Paused / unpausing frames repeat the state: not a stall.
    n >= 2 && traj[n - 2].play_mode == 0 && traj[n - 1].action == ACT_LONG_JUMP_LAND && {
        let (a, b) = (traj[n - 2].pos, traj[n - 1].pos);
        (a[0] - b[0]).abs() + (a[2] - b[2]).abs() < 1.0
    }
}

/// `inner` with pause-buffered presses (always on above `min_spd`).
pub fn wrap_min(inner: PadOverlay, min_spd: f32) -> PadOverlay {
    wrap_mode(inner, min_spd, Mode::Always)
}

/// `inner` with pause-buffered presses (always on above default [`min_speed`]).
pub fn wrap(inner: PadOverlay) -> PadOverlay {
    wrap_mode(inner, min_speed(), Mode::Always)
}

fn wrap_mode(inner: PadOverlay, min_spd: f32, m: Mode) -> PadOverlay {
    PadOverlay::keyed(move |traj, played, genome| {
        if let Some(k) = open_seq(played) {
            return (GamePad::new(TAIL[k], 0, 0), false);
        }
        let (pad, key) = inner.pad_keyed(traj, played, genome);
        let s = traj.last().unwrap();
        let press = pad.button & A_BUTTON != 0 && s.action == ACT_LONG_JUMP_LAND && s.play_mode == 0;
        let want = match m {
            Mode::Always => true,
            Mode::Auto => genome.button & B_BUTTON != 0,
            Mode::Off => false,
        };
        if press && want && -s.forward_vel >= min_spd && !stalled(traj) {
            return (GamePad::new((pad.button & !B_BUTTON) | START_BUTTON, pad.stick_x, pad.stick_y), key);
        }
        (pad, key)
    })
}

/// Wraps `inner` with pause buffering above `min_spd` (`OBRRT_PAUSE_BUF=1` forced,
/// default `auto` genome-selectable via `B` on BLJ press frames, `0` off).
pub fn maybe_min(inner: PadOverlay, min_spd: f32) -> PadOverlay {
    let m = mode();
    if m == Mode::Off { inner } else { wrap_mode(inner, min_spd, m) }
}

/// [`maybe_min`] with the default [`min_speed`].
pub fn maybe(inner: PadOverlay) -> PadOverlay {
    maybe_min(inner, min_speed())
}
