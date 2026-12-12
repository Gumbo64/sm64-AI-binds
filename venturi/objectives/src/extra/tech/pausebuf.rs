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
const ACT_WALKING: u32 = 0x0400_0440;
const ACT_JUMP_LAND: u32 = 0x0400_0470;
const ACT_DOUBLE_JUMP_LAND: u32 = 0x0400_0472;
const ACT_AIR_HIT_WALL: u32 = 0x0000_08A7;
const ACT_SOFT_BONK: u32 = 0x0102_08B6;

/// The frames after a buffered BLJ press (press + START): Z, Z + START
/// (unpause), Z. Verified in run/examples/moatwarp_lab.rs `pause`.
pub const TAIL: [u16; 3] = [Z_TRIG, Z_TRIG | START_BUTTON, Z_TRIG];

/// The 3-frame unpause tail after a non-BLJ buffered press (no Z held so air
/// states do not trigger ground pound): release A, START (unpause), release.
pub const TAIL_NOZ: [u16; 3] = [0, START_BUTTON, 0];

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
    *M.get_or_init(|| match obrrt_core::flags::var("OBRRT_PAUSE_BUF").ok().as_deref() {
        Some("1") | Some("always") | Some("true") => Mode::Always,
        Some("0") | Some("off") | Some("false") => Mode::Off,
        _ => Mode::Auto,
    })
}

pub fn on() -> bool {
    mode() == Mode::Always
}

/// Next button in an open pause sequence: returns `Some(btn)` from [`TAIL`]
/// (if the initiating press held `Z_TRIG`, i.e. BLJ) or [`TAIL_NOZ`] (non-BLJ).
fn open_seq(played: &[GamePad]) -> Option<u16> {
    let j = played.iter().rposition(|p| p.button & (A_BUTTON | START_BUTTON) == A_BUTTON | START_BUTTON)?;
    let tail = if played[j].button & Z_TRIG != 0 { TAIL } else { TAIL_NOZ };
    let k = played.len() - 1 - j;
    (k < tail.len() && played[j + 1..].iter().zip(tail).all(|(p, t)| p.button == t)).then(|| tail[k])
}

/// Non-BLJ states where pause-buffering an `A` press re-arms `INPUT_A_PRESSED`
/// on the very next game frame: wall-hit/bonk windows and high-speed (`|fv| > 80`)
/// `ACT_WALKING` / `ACT_JUMP_LAND` / `ACT_DOUBLE_JUMP_LAND` jumps (e.g. TTC
/// `V094-V097` hyperspeed pinball double-jump resets off moving platforms).
fn wallkick_eligible(s: &St, pad: GamePad) -> bool {
    s.play_mode == 0
        && pad.button & A_BUTTON != 0
        && (matches!(s.action, ACT_AIR_HIT_WALL | ACT_SOFT_BONK)
            || (matches!(s.action, ACT_WALKING | ACT_JUMP_LAND | ACT_DOUBLE_JUMP_LAND)
                && s.forward_vel.abs() > 80.0))
}

/// The backward speed from which a chain press is buffered
/// (`OBRRT_PAUSE_BUF_MIN`, default 200): a ground frame then moves Mario at
/// least that far, off most BLJ spots (the JRB dock's TAS chain buffers
/// from -246, the moat bank's from -539).
fn min_speed() -> f32 {
    static V: OnceLock<f32> = OnceLock::new();
    *V.get_or_init(|| obrrt_core::flags::var("OBRRT_PAUSE_BUF_MIN").ok().and_then(|v| v.parse().ok()).unwrap_or(200.0))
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
        if let Some(btn) = open_seq(played) {
            return (GamePad::new(btn, 0, 0), false);
        }
        let (pad, key) = inner.pad_keyed(traj, played, genome);
        let Some(s) = traj.last() else {
            return (pad, key);
        };
        let press = pad.button & A_BUTTON != 0 && s.action == ACT_LONG_JUMP_LAND && s.play_mode == 0;
        let want = match m {
            Mode::Always => true,
            Mode::Auto => genome.button & B_BUTTON != 0,
            Mode::Off => false,
        };
        if press && want && -s.forward_vel >= min_spd && !stalled(traj) {
            return (GamePad::new((pad.button & !B_BUTTON) | START_BUTTON, pad.stick_x, pad.stick_y), key);
        }
        // In Auto mode, also allow genome-selected (`B_BUTTON`) non-BLJ pause-buffered
        // consecutive `A`-press resets on wall hits / high-speed wall jumps.
        if m == Mode::Auto && genome.button & B_BUTTON != 0 && wallkick_eligible(s, pad) {
            return (
                GamePad::new((pad.button & !(B_BUTTON | Z_TRIG)) | START_BUTTON, pad.stick_x, pad.stick_y),
                key,
            );
        }
        (pad, key)
    })
}

fn wrap_wallkick_mode(inner: PadOverlay, m: Mode) -> PadOverlay {
    PadOverlay::keyed(move |traj, played, genome| {
        if let Some(btn) = open_seq(played) {
            return (GamePad::new(btn, 0, 0), false);
        }
        let (pad, key) = inner.pad_keyed(traj, played, genome);
        let Some(s) = traj.last() else {
            return (pad, key);
        };
        let want = match m {
            Mode::Always => true,
            Mode::Auto => genome.button & B_BUTTON != 0,
            Mode::Off => false,
        };
        if want && wallkick_eligible(s, pad) {
            return (
                GamePad::new((pad.button & !(B_BUTTON | Z_TRIG)) | START_BUTTON, pad.stick_x, pad.stick_y),
                key,
            );
        }
        (pad, key)
    })
}

/// Wraps `inner` with non-BLJ pause-buffered consecutive `A`-press resets on
/// `ACT_AIR_HIT_WALL | ACT_SOFT_BONK` and high-speed (`|fv| > 80`) `ACT_WALKING`
/// wall jumps (`OBRRT_PAUSE_BUF=auto` default: genome sets `B_BUTTON`; `1` forced; `0` off).
pub fn wrap_wallkick(inner: PadOverlay) -> PadOverlay {
    let m = mode();
    if m == Mode::Off { inner } else { wrap_wallkick_mode(inner, m) }
}

/// Minimum backward speed for narrow-stair / selective pause-buffered BLJ presses.
/// Below this (`-14.0`) Mario has not yet reached the `-16` first-long-jump chain speed.
pub const PAUSE_BLJ_MIN_SPEED: f32 = 14.0;

/// Wraps `inner` with deterministic pause-buffered BLJ presses (`A+Z+START`,
/// then 3-frame [`TAIL`] `[Z, Z+START, Z]`) from `min_spd` downward, unless
/// explicitly disabled via `OBRRT_PAUSE_BUF=0`. Used for narrow steep-stair
/// BLJ windows (e.g. `BitS BLJ2`) where an unpaused ground frame carries Mario
/// off the step at `-48..-72`.
pub fn wrap_pause_blj(inner: PadOverlay, min_spd: f32) -> PadOverlay {
    if mode() == Mode::Off {
        inner
    } else {
        wrap_mode(inner, min_spd, Mode::Always)
    }
}

/// Wraps `inner` for standard BLJ overlays:
/// - `Mode::Auto` (default): stays 100% unpaused unless the GA genome sets `B_BUTTON`
///   on a press frame, and allows selective pause-buffering down to [`PAUSE_BLJ_MIN_SPEED`]
///   (`14.0`) without adding frozen frames to wide-stair BLJs.
/// - `Mode::Always` (`OBRRT_PAUSE_BUF=1`): forces pause buffering above [`min_speed`].
/// - `Mode::Off` (`OBRRT_PAUSE_BUF=0`): passes `inner` through unchanged.
pub fn maybe_blj(inner: PadOverlay) -> PadOverlay {
    match mode() {
        Mode::Off => inner,
        Mode::Auto => wrap_mode(inner, PAUSE_BLJ_MIN_SPEED, Mode::Auto),
        Mode::Always => wrap_mode(inner, min_speed(), Mode::Always),
    }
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

#[cfg(test)]
mod tests {
    use super::*;
    use crate::extra::tech::testkit::st;
    use obrrt_core::layout::LEVEL_BOB;

    #[test]
    fn v117_wallkick_eligible_includes_hyperspeed_jump_land() {
        let mut s = st(LEVEL_BOB, 1, [0.0; 3], ACT_JUMP_LAND);
        s.forward_vel = 467.9;
        assert!(wallkick_eligible(&s, GamePad::new(A_BUTTON, 0, 0)));
        s.action = ACT_DOUBLE_JUMP_LAND;
        assert!(wallkick_eligible(&s, GamePad::new(A_BUTTON, 0, 0)));
        s.forward_vel = 32.0;
        assert!(!wallkick_eligible(&s, GamePad::new(A_BUTTON, 0, 0)));
    }

    fn passthrough() -> PadOverlay {
        PadOverlay::new(|_, _, g| g)
    }

    #[test]
    fn wallkick_pause_buffer_rearms_a_press() {
        let ov = wrap_wallkick_mode(passthrough(), Mode::Auto);

        // 1. ACT_AIR_HIT_WALL without B: no START injected.
        let hit = st(LEVEL_BOB, 1, [0.0, 200.0, 0.0], ACT_AIR_HIT_WALL);
        let p_no_b = ov.pad(&[hit.clone()], &[], GamePad::new(A_BUTTON, 0, -127));
        assert_eq!(p_no_b.button, A_BUTTON);

        // 2. ACT_AIR_HIT_WALL with B in Auto mode: injects START + 3-frame TAIL_NOZ.
        let p0 = ov.pad(&[hit.clone()], &[], GamePad::new(A_BUTTON | B_BUTTON, 12, -120));
        assert_eq!(p0.button, A_BUTTON | START_BUTTON);
        assert_eq!((p0.stick_x, p0.stick_y), (12, -120));

        let mut played = vec![p0];
        let traj = vec![hit.clone()];
        for expected in TAIL_NOZ {
            let p = ov.pad(&traj, &played, GamePad::new(A_BUTTON | B_BUTTON, 50, 50));
            assert_eq!(p.button, expected);
            assert_eq!((p.stick_x, p.stick_y), (0, 0));
            played.push(p);
        }
        // Frame 4 (first live game frame after unpause): A was released on frame 3,
        // so inner runs cleanly and INPUT_A_PRESSED re-arms!
        assert_eq!(played.last().unwrap().button & A_BUTTON, 0);
        let p4 = ov.pad(&traj, &played, GamePad::new(A_BUTTON, 0, -127));
        assert_eq!(p4.button, A_BUTTON);

        // 3. ACT_SOFT_BONK also triggers when genome sets B.
        let bonk = st(LEVEL_BOB, 1, [0.0, 200.0, 0.0], ACT_SOFT_BONK);
        let pb = ov.pad(&[bonk], &[], GamePad::new(A_BUTTON | B_BUTTON, 0, 0));
        assert_eq!(pb.button, A_BUTTON | START_BUTTON);

        // 4. High-speed ACT_WALKING (|fv| > 80) jumping into a wall triggers; slow walking does not.
        let mut fast_walk = st(LEVEL_BOB, 1, [0.0; 3], ACT_WALKING);
        fast_walk.forward_vel = 110.0;
        let pf = ov.pad(&[fast_walk], &[], GamePad::new(A_BUTTON | B_BUTTON, 0, -127));
        assert_eq!(pf.button, A_BUTTON | START_BUTTON);

        let mut slow_walk = st(LEVEL_BOB, 1, [0.0; 3], ACT_WALKING);
        slow_walk.forward_vel = 30.0;
        let ps = ov.pad(&[slow_walk], &[], GamePad::new(A_BUTTON | B_BUTTON, 0, -127));
        assert_eq!(ps.button, A_BUTTON | B_BUTTON);
    }

    #[test]
    fn blj_tail_keeps_z_and_auto_supports_wallkick() {
        let ov = wrap_mode(passthrough(), 200.0, Mode::Auto);

        // BLJ press on ACT_LONG_JUMP_LAND keeps Z_TRIG through the 3-frame TAIL.
        let mut blj = st(LEVEL_BOB, 1, [0.0; 3], ACT_LONG_JUMP_LAND);
        blj.forward_vel = -250.0;
        let p0 = ov.pad(&[blj.clone()], &[], GamePad::new(Z_TRIG | A_BUTTON | B_BUTTON, 0, 127));
        assert_eq!(p0.button, Z_TRIG | A_BUTTON | START_BUTTON);

        let mut played = vec![p0];
        let traj = vec![blj];
        for expected in TAIL {
            let p = ov.pad(&traj, &played, GamePad::new(Z_TRIG | A_BUTTON, 0, 127));
            assert_eq!(p.button, expected);
            played.push(p);
        }

        // Same overlay in Auto mode also buffers ACT_AIR_HIT_WALL with TAIL_NOZ.
        let hit = st(LEVEL_BOB, 1, [0.0, 200.0, 0.0], ACT_AIR_HIT_WALL);
        let pw0 = ov.pad(&[hit.clone()], &[], GamePad::new(A_BUTTON | B_BUTTON, 0, -127));
        assert_eq!(pw0.button, A_BUTTON | START_BUTTON);
        let pw1 = ov.pad(&[hit], &[pw0], GamePad::new(A_BUTTON, 0, -127));
        assert_eq!(pw1.button, TAIL_NOZ[0]);
    }
}
