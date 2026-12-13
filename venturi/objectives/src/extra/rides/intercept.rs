//! Closed-form boarding of a moving ride: where to run to meet it (lead pursuit), when
//! to jump to land on its top, and how to stay on it while it carries Mario.
//!
//! `Platform::Board` / `Platform::Ride` used to give the GA only a point to steer at (the
//! ride's top *now*) and a distance for an ETA, and left the rest to random inputs: 19%
//! and 10% met over 5,286 tries in the 150 most recent runs, the worst of the directives
//! with real volume. Three things were left to chance that have exact answers:
//!
//! 1. **Where it will be.** A ride at `P` moving at `v` is met by a runner of speed `u`
//!    from `M` at the smallest `t ≥ 0` with `|P + v·t − M| = u·t`, the root of
//!    `(v·v − u²)·t² + 2·(P−M)·v·t + |P−M|² = 0` ([`intercept_time`]). Steering at
//!    `P + v·t` instead of `P` removes the pursuit curve. A ride is boarded at its edge,
//!    not its middle, so the controller solves `|P + v·t − M| = u·t + r` for the footprint
//!    radius `r` ([`intercept_time_within`]). `v` is what the ride did over the last frame
//!    of the rollout itself ([`observed_velocity`]): no table of behaviours, so every ride
//!    is covered, including ones nobody has modelled.
//! 2. **When to jump.** A held single jump leaves the ground at `vy = 42 + fv/4` and loses
//!    4 a frame (`set_mario_y_vel_based_on_fspeed(m, 42.0f, 0.25f)` in `mario_actions_airborne.c`,
//!    `apply_gravity` in `mario_step.c`), so it is at height `h` at
//!    `t = (vy ∓ √(vy² − 8h)) / 4` ([`jump_times`]). Jumping when the edge is as far as
//!    Mario travels by the *later* root lands him on the top on the way down; a top above
//!    `vy²/8` can't be reached by one jump at all.
//! 3. **Staying on.** Once aboard, the ride moves Mario with it
//!    (`apply_mario_platform_displacement`): the inputs that finish a `Ride` are "stand in
//!    the middle", which random inputs almost never produce for 60+ frames in a row.
//!
//! [`policy`] turns these into a closed-loop gen-0 individual (`Objective::gen0_policies`):
//! the GA starts from a rollout that already boards and rides, and spends its budget
//! improving it. [`lead_eta_frames`] gives the matching ETA.

use obrrt_core::buttons::A_BUTTON;
use obrrt_core::layout::ACT_FLAG_AIR;
use obrrt_core::{GamePad, PACE, PadPolicy, St};

/// How far ahead a constant-velocity forecast is trusted: rides reverse, turn corners
/// and stop (the forecast is redone every frame, so a wrong one is corrected as the
/// rollout approaches).
pub const MAX_LEAD_FRAMES: f32 = 45.0;
/// A step longer than this in one frame is a respawn or a warp, not motion (the fastest
/// ride, WDW's express elevator, moves 20 a frame).
pub const MAX_RIDE_STEP: f32 = 60.0;
/// A top this far above Mario's feet is walked onto; higher needs a jump.
pub const STEP_UP: f32 = 60.0;
/// The share of a ride's half-width counted as its footprint when forecasting where
/// Mario reaches it (its corners are further out than its sides; the middle is safest).
pub const FOOTPRINT: f32 = 0.8;
/// Jump velocity at rest and per unit of forward speed, and gravity per frame while A is held.
pub const JUMP_VY: f32 = 42.0;
pub const JUMP_VY_PER_SPEED: f32 = 0.25;
pub const GRAVITY: f32 = 4.0;
/// The running speeds the forecast assumes: Mario's own, within these.
const RUN_MIN: f32 = 16.0;
const RUN_MAX: f32 = 48.0;

/// The earliest `t ≥ 0` (frames) at which a runner of `speed` starting at the origin of
/// the horizontal plane meets a point now at `rel` moving at `vel` per frame; `None` if
/// it never can (the point is at least as fast and not coming closer).
pub fn intercept_time(rel: [f32; 2], vel: [f32; 2], speed: f32) -> Option<f32> {
    intercept_time_within(rel, vel, speed, 0.0)
}

/// [`intercept_time`] for a target with a footprint: the earliest `t ≥ 0` at which the
/// runner is within `reach` of the moving point, the root of
/// `(v·v − u²)·t² + 2·(rel·v − u·reach)·t + |rel|² − reach² = 0`.
pub fn intercept_time_within(rel: [f32; 2], vel: [f32; 2], speed: f32, reach: f32) -> Option<f32> {
    let c = rel[0] * rel[0] + rel[1] * rel[1] - reach * reach;
    if c <= 1e-6 {
        return Some(0.0);
    }
    let a = vel[0] * vel[0] + vel[1] * vel[1] - speed * speed;
    let b = 2.0 * (rel[0] * vel[0] + rel[1] * vel[1] - speed * reach);
    if a.abs() <= 1e-6 {
        // Equal speeds: only a point that is coming closer is met.
        return (b < -1e-6).then(|| -c / b);
    }
    let disc = b * b - 4.0 * a * c;
    if disc < 0.0 {
        return None;
    }
    let r = disc.sqrt();
    let (t1, t2) = ((-b - r) / (2.0 * a), (-b + r) / (2.0 * a));
    [t1.min(t2), t1.max(t2)].into_iter().find(|t| *t >= 0.0)
}

/// What a ride did over one frame (`now − prev`); zero for a step no ride takes.
pub fn observed_velocity(prev: [f32; 3], now: [f32; 3]) -> [f32; 3] {
    let v = [now[0] - prev[0], now[1] - prev[1], now[2] - prev[2]];
    if (v[0] * v[0] + v[1] * v[1] + v[2] * v[2]).sqrt() > MAX_RIDE_STEP { [0.0; 3] } else { v }
}

/// Where to head to meet the ride, and in how many frames.
#[derive(Debug, Clone, Copy, PartialEq)]
pub struct Lead {
    pub point: [f32; 3],
    pub frames: f32,
}

/// Where the top of a ride now at `top` moving at `vel` will be when Mario, at `mario`
/// running at `speed`, first comes within `reach` of it: the [`intercept_time_within`]
/// forecast, at most `max_frames` ahead (a ride that can't be caught, or only later, is
/// chased at the horizon instead).
pub fn lead(mario: [f32; 3], top: [f32; 3], vel: [f32; 3], speed: f32, reach: f32, max_frames: f32) -> Lead {
    let rel = [top[0] - mario[0], top[2] - mario[2]];
    let t = intercept_time_within(rel, [vel[0], vel[2]], speed, reach).map_or(max_frames, |t| t.min(max_frames));
    Lead { point: [top[0] + vel[0] * t, top[1] + vel[1] * t, top[2] + vel[2] * t], frames: t }
}

/// Frames to meet the ride at Mario's pace ([`PACE`], the unit of every ETA): the
/// intercept when there is one within the horizon, else the plain distance now. For a
/// ride at rest this is `frames_for(dist(mario, top))` to the bit, the ETA from before.
pub fn lead_eta_frames(mario: [f32; 3], top: [f32; 3], vel: [f32; 3]) -> f64 {
    if vel == [0.0; 3] {
        return obrrt_core::frames_for(obrrt_core::dist(mario, top));
    }
    let rel = [top[0] - mario[0], top[2] - mario[2]];
    let flat = (rel[0] as f64).hypot(rel[1] as f64);
    let dy = (top[1] - mario[1]) as f64;
    let now = flat.hypot(dy) / PACE;
    match intercept_time(rel, [vel[0], vel[2]], PACE as f32) {
        // The climb is paid at the meeting point's height.
        Some(t) if t <= MAX_LEAD_FRAMES => {
            let rise = dy + (vel[1] * t) as f64;
            ((t as f64 * PACE).hypot(rise)) / PACE
        }
        _ => now,
    }
}

/// When a held single jump started at forward speed `fv` is at height `h` above the
/// take-off: on the way up and on the way down (frames). `None` above its apex.
pub fn jump_times(fv: f32, h: f32) -> Option<(f32, f32)> {
    let vy = JUMP_VY + JUMP_VY_PER_SPEED * fv.max(0.0);
    // y(t) = vy·t − (GRAVITY/2)·t²
    let disc = vy * vy - 2.0 * GRAVITY * h;
    if disc < 0.0 {
        return None;
    }
    let r = disc.sqrt();
    Some(((vy - r) / GRAVITY, (vy + r) / GRAVITY))
}

/// A ride as the controller sees it on one frame.
#[derive(Debug, Clone, Copy)]
pub struct Target {
    /// The middle of its top.
    pub top: [f32; 3],
    /// Mario stands on it.
    pub on: bool,
    /// Half its narrower side.
    pub half: f32,
    /// Horizontal distance from Mario to its footprint (0 over it).
    pub edge: f32,
}

fn yaw_to(dx: f32, dz: f32) -> i16 {
    (dx.atan2(dz) * 32768.0 / std::f32::consts::PI) as i32 as i16
}

fn stick(yaw: i16, cam_yaw: i16, mag: f32, button: u16) -> GamePad {
    let (x, y) = if mag >= 31.5 {
        let (x, y, _) = crate::inverse::exact_stick_for_yaw(yaw, cam_yaw, 28.0);
        (x, y)
    } else {
        crate::inverse::stick_for_yaw_and_mag(yaw, cam_yaw, mag)
    };
    GamePad::new(button, x, y)
}

/// One frame of the board-and-hold controller: Mario in `s`, the ride `t` moving at `vel`.
pub fn board_pad(s: &St, t: &Target, vel: [f32; 3]) -> GamePad {
    let rel = [t.top[0] - s.pos[0], t.top[2] - s.pos[2]];
    let d = rel[0].hypot(rel[1]);
    if t.on {
        // Aboard: the ride carries Mario. Stand in the middle; walk back gently if he drifts.
        let slack = (t.half * 0.35).max(30.0);
        if d <= slack {
            return GamePad::default();
        }
        return stick(yaw_to(rel[0], rel[1]), s.cam_yaw, ((d - slack) / 8.0).clamp(4.0, 16.0), 0);
    }
    let speed = s.forward_vel.abs().clamp(RUN_MIN, RUN_MAX);
    let l = lead(s.pos, t.top, vel, speed, t.half * FOOTPRINT, MAX_LEAD_FRAMES);
    let aim = [l.point[0] - s.pos[0], l.point[2] - s.pos[2]];
    let rise = l.point[1] - s.pos[1];
    let (mut button, mut mag) = (0, 32.0);
    if s.action_has(ACT_FLAG_AIR) {
        // Rising: hold A for the full height. Over the top: come down on the middle.
        if s.vel[1] > 0.0 {
            button = A_BUTTON;
        }
        if t.edge <= 0.0 && s.pos[1] >= t.top[1] {
            mag = (d / 6.0).clamp(0.0, 32.0);
        }
    } else if rise > STEP_UP {
        match jump_times(s.forward_vel, rise) {
            // Leave the ground when the edge is as far as the jump carries by the time it
            // comes back down to the top's height (A must be a new press to jump).
            Some((_, down)) => {
                if t.edge <= speed * down - 20.0 && s.prev_button & A_BUTTON == 0 {
                    button = A_BUTTON;
                }
            }
            // Above one jump's apex. A ride that moves vertically comes to Mario: wait beside it.
            None => {
                if vel[1].abs() > 0.5 && t.edge < 120.0 {
                    return GamePad::default();
                }
            }
        }
    }
    if aim[0].hypot(aim[1]) < 1.0 || mag < 0.5 {
        return GamePad::new(button, 0, 0);
    }
    stick(yaw_to(aim[0], aim[1]), s.cam_yaw, mag, button)
}

/// The controller as a gen-0 policy. `find` reads the ride out of a state (`None` when it
/// is gone: neutral inputs); its velocity is taken from the last two states of the rollout.
pub fn policy(find: impl Fn(&St) -> Option<Target> + Send + Sync + 'static) -> PadPolicy {
    PadPolicy::new(move |traj, _| {
        let Some(s) = traj.last() else { return GamePad::default() };
        let Some(t) = find(s) else { return GamePad::default() };
        let vel = (traj.len() >= 2)
            .then(|| find(&traj[traj.len() - 2]))
            .flatten()
            .map_or([0.0; 3], |prev| observed_velocity(prev.top, t.top));
        board_pad(s, &t, vel)
    })
}

#[cfg(test)]
mod tests {
    use super::*;

    const ACT_WALKING: u32 = 0x0400_0440;
    const ACT_JUMP: u32 = 0x0300_0880;

    fn mario(pos: [f32; 3], fv: f32, action: u32) -> St {
        St { pos, forward_vel: fv, action, lives: 4, health: 0x880, ..Default::default() }
    }

    fn close(a: f32, b: f32, tol: f32) -> bool {
        (a - b).abs() <= tol
    }

    #[test]
    fn intercept_time_is_the_exact_meeting_time() {
        // A ride crossing ahead of Mario: at the root, both are at the same point.
        for &(rel, vel, speed) in &[
            ([600.0f32, 0.0f32], [0.0f32, 10.0f32], 30.0f32),
            ([0.0, 900.0], [10.0, 0.0], 32.0),
            ([-400.0, 300.0], [6.0, -8.0], 24.0),
            ([250.0, 250.0], [-10.0, -10.0], 16.0),
            ([1200.0, -50.0], [-20.0, 0.0], 30.0),
        ] {
            let t = intercept_time(rel, vel, speed).expect("a faster runner always meets it");
            let meet = [rel[0] + vel[0] * t, rel[1] + vel[1] * t];
            assert!(t >= 0.0);
            assert!(close(meet[0].hypot(meet[1]), speed * t, 0.05), "rel={rel:?} vel={vel:?} t={t}");
        }
        // A ride at rest: plain distance over speed. Already there: now.
        assert!(close(intercept_time([300.0, 400.0], [0.0, 0.0], 25.0).unwrap(), 20.0, 1e-3));
        assert_eq!(intercept_time([0.0, 0.0], [10.0, 0.0], 30.0), Some(0.0));
        // Running away at least as fast as Mario: never. Coming towards him: sooner than at rest.
        assert_eq!(intercept_time([500.0, 0.0], [30.0, 0.0], 30.0), None);
        assert_eq!(intercept_time([500.0, 0.0], [40.0, 0.0], 30.0), None);
        assert!(close(intercept_time([500.0, 0.0], [-30.0, 0.0], 30.0).unwrap(), 500.0 / 60.0, 1e-3));
        assert!(intercept_time([500.0, 0.0], [-10.0, 0.0], 30.0).unwrap() < 500.0 / 30.0);
        // A faster ride that passes in front can still be cut off (the earlier root).
        let t = intercept_time([400.0, -400.0], [0.0, 40.0], 30.0).expect("cut off");
        assert!(close([400.0f32, -400.0 + 40.0 * t][0].hypot(-400.0 + 40.0 * t), 30.0 * t, 0.05));
    }

    #[test]
    fn intercept_time_within_stops_at_the_footprint() {
        for &(rel, vel, speed, reach) in &[
            ([600.0f32, 0.0f32], [0.0f32, 10.0f32], 30.0f32, 150.0f32),
            ([-400.0, 300.0], [6.0, -8.0], 24.0, 100.0),
            ([800.0, 0.0], [0.0, 22.0], 30.0, 120.0),
            ([1200.0, -50.0], [-20.0, 0.0], 30.0, 240.0),
        ] {
            let t = intercept_time_within(rel, vel, speed, reach).expect("a faster runner always meets it");
            let meet = [rel[0] + vel[0] * t, rel[1] + vel[1] * t];
            // The runner has covered speed·t and is exactly `reach` short of the point.
            assert!(close(meet[0].hypot(meet[1]), speed * t + reach, 0.05), "rel={rel:?} vel={vel:?} t={t}");
            assert!(t < intercept_time(rel, vel, speed).unwrap(), "the footprint is reached before the middle");
        }
        // Already inside it: now. No footprint: the point intercept.
        assert_eq!(intercept_time_within([100.0, 0.0], [0.0, 30.0], 30.0, 150.0), Some(0.0));
        assert_eq!(intercept_time_within([600.0, 0.0], [0.0, 10.0], 30.0, 0.0), intercept_time([600.0, 0.0], [0.0, 10.0], 30.0));
        // At rest: the distance to the footprint over the speed.
        assert!(close(intercept_time_within([300.0, 400.0], [0.0, 0.0], 25.0, 100.0).unwrap(), 16.0, 1e-3));
    }

    #[test]
    fn lead_aims_ahead_of_a_moving_ride_and_is_capped() {
        let m = [0.0, 0.0, 0.0];
        // At rest: the top itself.
        let rest = lead(m, [300.0, 50.0, 0.0], [0.0; 3], 30.0, 0.0, MAX_LEAD_FRAMES);
        assert_eq!(rest.point, [300.0, 50.0, 0.0]);
        assert!(close(rest.frames, 10.0, 1e-3));
        // Crossing at 10 u/f: ahead of it along its motion, by exactly the meeting time.
        let l = lead(m, [600.0, 0.0, 0.0], [0.0, 0.0, 10.0], 30.0, 0.0, MAX_LEAD_FRAMES);
        assert!(l.point[2] > 150.0 && close(l.point[2], 10.0 * l.frames, 1e-2), "{l:?}");
        assert!(close(l.point[0].hypot(l.point[2]), 30.0 * l.frames, 0.05));
        // A rising elevator is met higher.
        let up = lead(m, [300.0, 0.0, 0.0], [0.0, 6.0, 0.0], 30.0, 0.0, MAX_LEAD_FRAMES);
        assert!(close(up.point[1], 60.0, 1e-2), "{up:?}");
        // Uncatchable, or too far to trust the forecast: chased at the horizon.
        let far = lead(m, [500.0, 0.0, 0.0], [40.0, 0.0, 0.0], 30.0, 0.0, MAX_LEAD_FRAMES);
        assert_eq!(far.frames, MAX_LEAD_FRAMES);
        assert!(close(far.point[0], 500.0 + 40.0 * MAX_LEAD_FRAMES, 1e-2));
        assert_eq!(lead(m, [9000.0, 0.0, 0.0], [0.0, 0.0, 10.0], 30.0, 0.0, MAX_LEAD_FRAMES).frames, MAX_LEAD_FRAMES);
    }

    #[test]
    fn lead_eta_is_the_static_eta_at_rest_and_honest_for_moving_rides() {
        let m = [0.0, 0.0, 0.0];
        let top = [600.0, 0.0, 0.0];
        let rest = lead_eta_frames(m, top, [0.0; 3]);
        assert_eq!(rest, obrrt_core::frames_for(obrrt_core::dist(m, top)), "bit-identical to the old ETA");
        assert!((rest - 20.0).abs() < 1e-6, "{rest}");
        // Approaching: sooner. Receding: later. Uncatchable: the plain distance.
        assert!(lead_eta_frames(m, top, [-10.0, 0.0, 0.0]) < rest - 4.0);
        assert!(lead_eta_frames(m, top, [10.0, 0.0, 0.0]) > rest + 4.0);
        assert!((lead_eta_frames(m, top, [40.0, 0.0, 0.0]) - rest).abs() < 1e-6);
        // Height counts as before.
        let high = lead_eta_frames(m, [300.0, 400.0, 0.0], [0.0; 3]);
        assert!((high - 500.0 / PACE).abs() < 1e-6, "{high}");
    }

    #[test]
    fn observed_velocity_ignores_respawns() {
        assert_eq!(observed_velocity([0.0, 0.0, 0.0], [10.0, -6.0, 0.0]), [10.0, -6.0, 0.0]);
        assert_eq!(observed_velocity([0.0, 0.0, 0.0], [0.0, -20.0, 0.0]), [0.0, -20.0, 0.0]);
        assert_eq!(observed_velocity([0.0, 0.0, 0.0], [0.0, 900.0, 0.0]), [0.0; 3]);
    }

    #[test]
    fn jump_times_follow_the_decomp_arc() {
        // Integrating the game's own update (vel then position, 4 off per frame) from
        // vy = 42 + fv/4 reaches the same heights at the same frames, within a frame.
        for fv in [0.0f32, 16.0, 32.0] {
            let vy0 = JUMP_VY + JUMP_VY_PER_SPEED * fv;
            let (mut y, mut vy, mut apex) = (0.0f32, vy0, 0.0f32);
            let mut ys = vec![0.0f32];
            for _ in 0..40 {
                y += vy;
                vy -= GRAVITY;
                apex = apex.max(y);
                ys.push(y);
            }
            for h in [60.0f32, 120.0, 200.0] {
                let (up, down) = jump_times(fv, h).expect("below the apex");
                let first = ys.iter().position(|&y| y >= h).unwrap() as f32;
                let last = ys.iter().rposition(|&y| y >= h).unwrap() as f32;
                assert!((up - first).abs() <= 1.0, "fv={fv} h={h}: up {up} vs {first}");
                assert!((down - last).abs() <= 1.5, "fv={fv} h={h}: down {down} vs {last}");
                assert!(up < down);
            }
            assert!(jump_times(fv, apex + 30.0).is_none(), "above the apex at fv={fv}");
            assert!(jump_times(fv, apex - 30.0).is_some());
        }
    }

    /// A flat-ground Mario: runs at 30 where the stick points (camera yaw 0), jumps on a
    /// new A press, falls 4 a frame; the ride moves at `vel`, reversing every `period`.
    fn simulate(
        lead_it: bool,
        ride0: [f32; 3],
        vel: [f32; 3],
        period: usize,
        half: f32,
        frames: usize,
    ) -> (Option<usize>, usize) {
        let mut s = mario([0.0, 0.0, 0.0], 30.0, ACT_WALKING);
        let (mut top, mut v) = (ride0, vel);
        let (mut boarded, mut aboard) = (None, 0);
        let mut prev_top = top;
        for f in 0..frames {
            let inside = (s.pos[0] - top[0]).abs() <= half && (s.pos[2] - top[2]).abs() <= half;
            let on = inside && (s.pos[1] - top[1]).abs() < 1.0 && !s.action_has(ACT_FLAG_AIR);
            if on {
                boarded.get_or_insert(f);
                aboard += 1;
            }
            let edge = ((s.pos[0] - top[0]).abs() - half).max(0.0).hypot(((s.pos[2] - top[2]).abs() - half).max(0.0));
            let t = Target { top, on, half, edge };
            let seen = if lead_it { observed_velocity(prev_top, top) } else { [0.0; 3] };
            let pad = board_pad(&s, &t, seen);
            // The ride moves, carrying Mario if he stands on it.
            prev_top = top;
            if period > 0 && f > 0 && f % period == 0 {
                v = [-v[0], -v[1], -v[2]];
            }
            for k in 0..3 {
                top[k] += v[k];
                if on {
                    s.pos[k] += v[k];
                }
            }
            // Mario moves.
            let mag = (pad.stick_x as f32).hypot(pad.stick_y as f32);
            let dir = if mag > 8.0 { Some((pad.stick_x as f32 / mag, pad.stick_y as f32 / mag)) } else { None };
            let run = if on { 30.0 * (mag / 80.0).min(1.0) * 0.5 } else { 30.0 };
            if let Some((sx, sy)) = dir {
                // Camera yaw 0: stick up (+y) is world −z ... as the game maps it: yaw = atan2(x, −y).
                s.pos[0] += sx * run;
                s.pos[2] += -sy * run;
            }
            s.forward_vel = if dir.is_some() { run } else { 0.0 };
            if s.action_has(ACT_FLAG_AIR) {
                s.pos[1] += s.vel[1];
                s.vel[1] -= GRAVITY;
                let over = (s.pos[0] - top[0]).abs() <= half && (s.pos[2] - top[2]).abs() <= half;
                let floor = if over && s.pos[1] - s.vel[1] >= top[1] - 8.0 { top[1] } else { 0.0 };
                if s.vel[1] <= 0.0 && s.pos[1] <= floor {
                    s.pos[1] = floor;
                    s.vel[1] = 0.0;
                    s.action = ACT_WALKING;
                }
            } else if pad.button & A_BUTTON != 0 && s.prev_button & A_BUTTON == 0 {
                s.vel[1] = JUMP_VY + JUMP_VY_PER_SPEED * s.forward_vel;
                s.action = ACT_JUMP;
            } else if !on && s.pos[1] > 0.0 {
                // Walked or was carried off the top.
                s.action = ACT_JUMP;
                s.vel[1] = 0.0;
            }
            s.prev_button = pad.button;
        }
        (boarded, aboard)
    }

    #[test]
    fn the_stick_points_at_the_meeting_point_in_the_games_convention() {
        // The toy simulator above reads the stick as yaw = atan2(x, −y); the real mapping
        // (`intended_yaw_for_stick`) must agree, or the simulated runs prove nothing.
        for &(dx, dz) in &[(1.0f32, 0.0f32), (0.0, 1.0), (-1.0, 0.0), (0.0, -1.0), (0.6, -0.8)] {
            let s = mario([0.0; 3], 30.0, ACT_WALKING);
            let t = Target { top: [dx * 2000.0, 0.0, dz * 2000.0], on: false, half: 200.0, edge: 1800.0 };
            let pad = board_pad(&s, &t, [0.0; 3]);
            let (yaw, mag) = crate::inverse::intended_yaw_for_stick(pad.stick_x, pad.stick_y, 0).expect("a pushed stick");
            let want = yaw_to(dx, dz);
            assert!(yaw.wrapping_sub(want).unsigned_abs() < 400, "({dx},{dz}): yaw {yaw} want {want}");
            assert!(mag >= 28.0, "full speed towards a far ride: {mag}");
            let m = (pad.stick_x as f32).hypot(pad.stick_y as f32);
            assert!(close(pad.stick_x as f32 / m, dx, 0.08) && close(-(pad.stick_y as f32) / m, dz, 0.08), "{pad:?}");
        }
    }

    #[test]
    fn leading_boards_a_crossing_platform_sooner_than_chasing_it() {
        // Narrow platforms level with the ground, crossing Mario's path: chasing where
        // the ride is now bends into a stern chase; leading runs a straight line.
        for &(ride, vz, half, save) in &[([1500.0f32, 0.0f32, -900.0f32], 20.0f32, 120.0f32, 8usize), ([800.0, 0.0, 0.0], 22.0, 150.0, 8)] {
            let (lead_at, lead_aboard) = simulate(true, ride, [0.0, 0.0, vz], 0, half, 150);
            let (chase_at, _) = simulate(false, ride, [0.0, 0.0, vz], 0, half, 150);
            let (lead_at, chase_at) = (lead_at.expect("the lead boards"), chase_at.expect("the chase boards eventually"));
            assert!(lead_at + save <= chase_at, "{ride:?}: lead {lead_at} chase {chase_at}");
            // The straight line to the footprint: within a few frames of the closed form
            // (one frame to see the ride move, and the square's side beyond `FOOTPRINT`).
            let t = intercept_time_within([ride[0], ride[2]], [0.0, vz], 30.0, half * FOOTPRINT).unwrap();
            assert!((lead_at as f32) <= t + 4.0, "{ride:?}: boarded at {lead_at}, the footprint is met at {t:.1}");
            // And it stays aboard to the end, wherever the ride goes.
            assert!(lead_aboard >= 150 - lead_at - 2, "{ride:?}: aboard {lead_aboard} of {}", 150 - lead_at);
        }
        // Never slower than chasing by more than a frame or two on wide, slow rides either.
        for &(ride, vel, half) in &[([1200.0f32, 0.0f32, -300.0f32], [0.0f32, 0.0f32, 12.0f32], 250.0f32), ([1000.0, 0.0, 0.0], [0.0, 0.0, 16.0], 200.0), ([900.0, 0.0, 400.0], [-8.0, 0.0, 6.0], 300.0)] {
            let (lead_at, _) = simulate(true, ride, vel, 0, half, 150);
            let (chase_at, _) = simulate(false, ride, vel, 0, half, 150);
            assert!(lead_at.unwrap() <= chase_at.unwrap() + 3, "{ride:?}: lead {lead_at:?} chase {chase_at:?}");
        }
    }

    #[test]
    fn a_raised_platform_is_jumped_onto_and_held_through_reversals() {
        // 150 up (a jump, not a step), sliding back and forth every 40 frames.
        let (at, aboard) = simulate(true, [900.0, 150.0, 0.0], [0.0, 0.0, 8.0], 40, 200.0, 200);
        let at = at.expect("jumps onto it");
        assert!(at < 60, "boarded at {at}");
        assert!(aboard >= 200 - at - 4, "held through 3 reversals: aboard {aboard} of {}", 200 - at);
        // Out of one jump's reach and coming down: wait beside it instead of bonking.
        let s = mario([0.0, 0.0, 0.0], 0.0, ACT_WALKING);
        let waiting = Target { top: [150.0, 420.0, 0.0], on: false, half: 100.0, edge: 50.0 };
        assert_eq!(board_pad(&s, &waiting, [0.0, -10.0, 0.0]), GamePad::default());
        // Aboard and centred: no input at all.
        let centred = Target { top: [5.0, 0.0, 5.0], on: true, half: 200.0, edge: 0.0 };
        assert_eq!(board_pad(&s, &centred, [0.0, 0.0, 10.0]), GamePad::default());
    }

    #[test]
    fn the_policy_reads_velocity_from_the_rollout_and_is_neutral_without_a_ride() {
        let find = |s: &St| (s.frame < 100).then(|| Target { top: [600.0, 0.0, 10.0 * s.frame as f32], on: false, half: 200.0, edge: 400.0 });
        let p = policy(find);
        let at = |f: u32| St { frame: f, ..mario([0.0; 3], 30.0, ACT_WALKING) };
        // One state: no velocity yet, straight at the ride (+x).
        let first = p.pad(&[at(0)], &[]);
        assert!(first.stick_x > 60 && first.stick_y.abs() < 20, "{first:?}");
        // Two states: it moved +10 in z, so the aim leads it (stick_y < 0 is world +z).
        let second = p.pad(&[at(0), at(1)], &[first]);
        assert!(second.stick_x > 40 && second.stick_y < -15, "{second:?}");
        // Gone (despawned or another zone): neutral.
        assert_eq!(p.pad(&[at(200)], &[]), GamePad::default());
        assert_eq!(p.pad(&[], &[]), GamePad::default());
    }
}
