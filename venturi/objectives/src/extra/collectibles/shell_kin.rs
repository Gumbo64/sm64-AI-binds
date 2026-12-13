//! Exact Koopa-shell riding kinematics and the Dubins feasibility tests that
//! `Coins::ShellMeadowSweep` steers its speed with.
//!
//! Sources: `update_shell_speed` / `act_riding_shell_ground`
//! (mario_actions_moving.c), `update_air_without_turn` / `act_riding_shell_air`
//! (mario_actions_airborne.c), `adjust_analog_stick` (game_init.c),
//! `update_mario_joystick_inputs` (mario.c), `detect_object_hitbox_overlap`
//! (object_collision.c).
//!
//! What the game allows (flat floor, no wind):
//!
//! - **Turning** is `0x800` (11.25 deg) a frame towards the stick, at any
//!   speed and any non-zero stick magnitude. A neutral stick does not turn.
//!   So the turn radius is `R_min = v / 0.19635`.
//! - **Ground speed** chases `target = clamp(stickMag^2 / 64, 24, 64)`:
//!   below it `v += 1.1 - v / 58`, above it `v -= 1` (only where the floor's
//!   `normal.y >= 0.95`). The floor of 24 means the ground can never brake
//!   below 24 (`R_min >= 122`), and below 24 the shell always accelerates,
//!   whatever the stick does. Stick direction never brakes: a backward stick
//!   on the ground is just a U-turn.
//! - **Air speed** (shell jump or fall) has no floor: `v` approaches 0 by
//!   0.35, the stick adds `1.5 cos(dyaw) mag`, and above 32 another 1 comes
//!   off. A full backward stick is `-1.85` a frame (`-2.85` above 32). The
//!   shell cannot turn in the air, but strafes `10 sin(dyaw) mag` a frame.
//!   This is the only way to ride slower than 24.
//!
//! A Moneybag is hit when the two hitbox cylinders overlap: horizontally
//! within `37 + 120 = 157` ([`BAG_CONTACT`]). A max-rate turn stays inside
//! that disc for as long as `R_min <= 157`, that is `v <= 30.83`
//! ([`ORBIT_SPEED`]). Faster, the shell leaves the disc after one crossing
//! and needs a teardrop loop of radius `> 157` to return. Aiming straight
//! at a stack, the loop back is a full circle through it, which stays in
//! the disc only if `2 R_min <= 157`: `v <= 15.4` ([`PURSUIT_SPEED`]). The
//! WR's sweep rides its first 50 frames at 2 to 15 u/f.
//!
//! The speed steps are the model the overlay's tests are checked against
//! (their vectors are read from the real game); the overlay itself only
//! needs the radii, the hole test and the stick conversions.
#![allow(dead_code)]

use std::f32::consts::TAU;

/// Yaw change a frame while riding on the ground (`approach_s32(.., 0x800, 0x800)`).
pub const TURN_RATE: i32 = 0x800;
/// [`TURN_RATE`] in radians.
pub const OMEGA: f32 = TURN_RATE as f32 * TAU / 65536.0;
/// `update_shell_speed`: the target speed is never below this.
pub const MIN_TARGET: f32 = 24.0;
/// `update_shell_speed`: target and hard cap off `SURFACE_SLOW`.
pub const MAX_SPEED: f32 = 64.0;
/// Mario's hitbox radius (37) plus `sMoneybagHitbox.radius` (120).
pub const BAG_CONTACT: f32 = 157.0;
/// Mario's hitbox radius (37) plus a yellow coin's (100).
pub const COIN_CONTACT: f32 = 137.0;
/// Is a pickup ahead on the segment to the exit? Allow a lateral sweep
/// of two pickup diameters, narrowing to a single contact near the red.
pub(super) fn on_return(pos: [f32; 3], exit: [f32; 3], p: [f32; 3]) -> bool {
    let (dx, dz) = (exit[0] - pos[0], exit[2] - pos[2]);
    let (x, z) = (p[0] - pos[0], p[2] - pos[2]);
    let length = dx.hypot(dz);
    let along = x * dx + z * dz;
    let width = (length * 0.5).clamp(COIN_CONTACT, 4.0 * COIN_CONTACT);
    along > 0.0 && along < length * length && (x * dz - z * dx).abs() <= width * length
}

/// Mario's hitbox height (`bhvMario`: `SET_HITBOX(37, 160)`).
pub const MARIO_HEIGHT: f32 = 160.0;
/// `sMoneybagHitbox.height`.
pub const BAG_HEIGHT: f32 = 60.0;
/// Fastest speed whose max-rate turn circle fits in a bag's contact disc.
pub const ORBIT_SPEED: f32 = BAG_CONTACT * OMEGA;
/// Fastest speed whose whole turn circle stays within a contact disc it
/// passes through the middle of (`2 R_min <= 157`): at or under it, steering
/// straight at a stack never leaves the stack. The ground cannot brake this
/// low ([`MIN_TARGET`]); only a shell jump's air brake gets here.
pub const PURSUIT_SPEED: f32 = ORBIT_SPEED / 2.0;
/// Largest processed stick magnitude whose target is still [`MIN_TARGET`]
/// (`39^2 / 64 = 23.8`): the strongest ground brake that still steers.
pub const BRAKE_MAG: f32 = 38.0;
/// Frames between two bursts on a stack of bags in contact, measured on the
/// US 120-star WR's SL sweep (27 bursts in 72 frames): Mario interacts with
/// one `INTERACT_BOUNCE_TOP` object a frame, and a dying bag keeps its
/// collision slot until it bursts two frames later.
pub const POP_CADENCE: f32 = 2.7;

/// `adjust_analog_stick`: the raw stick with the dead zone taken off each
/// axis, capped at magnitude 64. Returns `(x, y, mag)`.
pub fn processed_stick(x: i8, y: i8) -> (f32, f32, f32) {
    let dz = |v: i8| -> f32 {
        let v = v as i32;
        if v <= -8 {
            (v + 6) as f32
        } else if v >= 8 {
            (v - 6) as f32
        } else {
            0.0
        }
    };
    let (mut sx, mut sy) = (dz(x), dz(y));
    let mut mag = sx.hypot(sy);
    if mag > 64.0 {
        sx *= 64.0 / mag;
        sy *= 64.0 / mag;
        mag = 64.0;
    }
    (sx, sy, mag)
}

/// `m->intendedMag` on the ground or in the air, unsquished: `mag^2 / 128`.
pub fn intended_mag(x: i8, y: i8) -> f32 {
    let mag = processed_stick(x, y).2;
    mag * mag / 128.0
}

/// `update_shell_speed`'s target for a raw stick (floors that are not `SURFACE_SLOW`).
pub fn target_speed(x: i8, y: i8) -> f32 {
    (2.0 * intended_mag(x, y)).clamp(MIN_TARGET, MAX_SPEED)
}

/// One frame of `update_shell_speed` on a floor without slope acceleration;
/// `flat` is `floor->normal.y >= 0.95` (the brake works only there).
pub fn ground_step(v: f32, target: f32, flat: bool) -> f32 {
    let v = if v <= 0.0 {
        v + 1.1
    } else if v <= target {
        v + 1.1 - v / 58.0
    } else if flat {
        v - 1.0
    } else {
        v
    };
    v.min(MAX_SPEED)
}

/// One frame of `update_air_without_turn`'s forward speed: `cos_dyaw` is the
/// cosine of the stick's angle off Mario's facing, `mag` is `intendedMag / 32`
/// (0 to 1).
pub fn air_step(v: f32, cos_dyaw: f32, mag: f32) -> f32 {
    let mut v = if v > 0.35 {
        v - 0.35
    } else if v < -0.35 {
        v + 0.35
    } else {
        0.0
    };
    v += 1.5 * cos_dyaw * mag;
    if v > 32.0 {
        v -= 1.0;
    }
    if v < -16.0 {
        v += 2.0;
    }
    v
}

/// The max-rate turn radius at speed `v`.
pub fn r_min(v: f32) -> f32 {
    v.abs() / OMEGA
}

/// Whether point `p` (x, z) lies in the hole of a turning circle: Mario at
/// `pos` (x, z) facing `yaw` at speed `v` cannot bring it within `contact`
/// by turning at the max rate either way, however long he holds the turn.
/// Only braking (a smaller circle) or a loop out and back reaches it.
pub fn in_turn_hole(pos: [f32; 2], yaw: i16, v: f32, p: [f32; 2], contact: f32) -> bool {
    let r = r_min(v);
    if r <= contact {
        return false;
    }
    let a = yaw as f32 * TAU / 65536.0;
    // Forward is (sin, cos) in (x, z); the circle centres sit r to each side.
    let side = [a.cos(), -a.sin()];
    [1.0f32, -1.0].iter().any(|k| {
        let c = [pos[0] + k * r * side[0], pos[1] + k * r * side[1]];
        (p[0] - c[0]).hypot(p[1] - c[1]) < r - contact
    })
}

/// The speed at which drifting straight through a contact disc (no turning,
/// as in the air) stays in it long enough to burst `bags` stacked bags.
pub fn dwell_speed(bags: usize) -> f32 {
    2.0 * BAG_CONTACT / (bags.max(1) as f32 * POP_CADENCE)
}

/// A raw stick of processed magnitude `mag` pointing along world yaw `yaw`
/// (radians), for a camera at `cam_yaw`: the inverse of
/// `intendedYaw = atan2s(-stickY, stickX) + camera->yaw`.
pub fn stick_towards(yaw: f32, cam_yaw: i16, mag: f32) -> (i8, i8) {
    let rel = yaw - cam_yaw as f32 * TAU / 65536.0;
    raw_stick(mag * rel.sin(), -mag * rel.cos())
}

/// The raw stick whose processed value is `(x, y)`: the dead zone's 6 added
/// back per axis (components below 2 are lost in it).
pub fn raw_stick(x: f32, y: f32) -> (i8, i8) {
    let raw = |v: f32| -> i8 {
        let v = v.round();
        if v.abs() < 2.0 { 0 } else { (v + 6.0 * v.signum()).clamp(-128.0, 127.0) as i8 }
    };
    (raw(x), raw(y))
}

/// The raw stick rescaled to processed magnitude at most `mag`, direction
/// kept (to the stick's resolution).
pub fn limit_stick(x: i8, y: i8, mag: f32) -> (i8, i8) {
    let (sx, sy, m) = processed_stick(x, y);
    if m <= mag {
        return (x, y);
    }
    raw_stick(sx * mag / m, sy * mag / m)
}

/// Unobstructed shell launch (mario.c, set_mario_y_vel_based_on_fspeed).
pub fn jump_vy(speed: f32, squished_or_in_quicksand: bool) -> f32 {
    (42.0 + 0.25 * speed) * if squished_or_in_quicksand { 0.5 } else { 1.0 }
}

/// Moneybag object_step subtracts 3 BEFORE moving. A normal launch sets
/// oVelY to 40 after object_step, so the first measured rise is 37.
/// Choose the first frame at the maximum, including a possible flat top.
pub fn bag_apex(y: f32, vy: f32) -> (u32, f32) {
    let n = ((vy / 3.0).ceil() - 1.0).max(0.0);
    (n as u32, y + n * (vy - 1.5 * (n + 1.0)))
}

/// Mario moves BEFORE apply_gravity. For a release after h held inputs,
/// the release frame still moves at full speed, then quarters the next
/// velocity instead of subtracting 4. Below the cutoff A has no effect.
fn jump_rise(vy: f32, frames: u32, held: u32) -> f32 {
    let advance = |v: f32, n: f32| n * (v - 2.0 * (n - 1.0));
    let v = vy - 4.0 * held as f32;
    if held >= frames || v <= 20.0 {
        return advance(vy, frames as f32);
    }
    advance(vy, (held + 1) as f32) + advance(v * 0.25, (frames - held - 1) as f32)
}

/// Invert the discrete arc at the bag's apex. Choose the achievable
/// release closest to concentric hitboxes, preferring earlier release on ties.
pub fn apex_hold(vy: f32, frames: u32, target_rise: f32) -> u32 {
    let last = frames.min(((vy - 20.0) / 4.0).ceil() as u32);
    let error = |h| (jump_rise(vy, frames, h) - target_rise).abs();
    (0..=last).min_by(|&a, &b| error(a).total_cmp(&error(b))).unwrap_or(0)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn inverse_jump_matches_discrete_updates() {
        assert_eq!(jump_vy(8.0, true), 22.0);
        assert_eq!(bag_apex(0.0, 40.0), (13, 247.0));
        assert_eq!(bag_apex(37.0, 37.0), (12, 247.0));
        assert_eq!(bag_apex(10.0, 6.0), (1, 13.0));
        assert_eq!(bag_apex(10.0, -2.0), (0, 10.0));
        for speed in [0.0, 8.0, 11.25, 50.0] {
            let initial = jump_vy(speed, false);
            for held in 0..=10 {
                let (mut y, mut v) = (0.0, initial);
                for t in 0..=13 {
                    assert_eq!(jump_rise(initial, t, held), y);
                    assert_eq!(jump_rise(initial, t, apex_hold(initial, t, y)), y);
                    y += v;
                    v = if t >= held && v > 20.0 { v / 4.0 } else { v - 4.0 };
                }
            }
        }
    }

    /// Speeds read from the real game (US ROM, headless WASM) on the 120-star
    /// WR's SL shell sweep: ground frames 101,650..=101,654 (full stick, flat
    /// snow) and 101,700..=101,704.
    #[test]
    fn ground_step_matches_the_game() {
        for seq in [&[2.10f32, 3.16, 4.21, 5.24, 6.25][..], &[28.16, 28.78, 29.38, 29.98, 30.56][..]] {
            for w in seq.windows(2) {
                let got = ground_step(w[0], target_speed(-3, -98), true);
                assert!((got - w[1]).abs() < 0.02, "{} -> {got}, game {}", w[0], w[1]);
            }
        }
        // The same stick is full throttle; the equilibrium is 1.1 * 58.
        assert_eq!(target_speed(-3, -98), MAX_SPEED);
        let mut v = 0.0;
        for _ in 0..2000 {
            v = ground_step(v, MAX_SPEED, true);
        }
        assert!((v - 63.8).abs() < 0.01, "{v}");
    }

    /// Air frames 101,645..=101,649 of the same movie: stick (-3, -98) at
    /// 166..157 deg off the facing, `intendedMag` 32.
    #[test]
    fn air_step_matches_the_game() {
        let game = [(10.86f32, -166.0f32), (9.07, -164.0), (7.30, -162.0), (5.54, -160.0), (3.81, -157.0), (2.10, 0.0)];
        for w in game.windows(2) {
            let got = air_step(w[0].0, w[0].1.to_radians().cos(), intended_mag(-3, -98) / 32.0);
            assert!((got - w[1].0).abs() < 0.03, "{} -> {got}, game {}", w[0].0, w[1].0);
        }
        // Full back: -1.85 a frame, -2.85 above 32; no floor at 24.
        assert!((air_step(20.0, -1.0, 1.0) - 18.15).abs() < 1e-4);
        assert!((air_step(40.0, -1.0, 1.0) - 37.15).abs() < 1e-4);
        assert!(air_step(10.0, -1.0, 1.0) < MIN_TARGET);
    }

    #[test]
    fn brake_floor_and_stick_magnitude() {
        // Dead zone and cap.
        assert_eq!(processed_stick(7, -7), (0.0, 0.0, 0.0));
        assert_eq!(processed_stick(8, 0), (2.0, 0.0, 2.0));
        assert_eq!(processed_stick(127, 0).2, 64.0);
        // Any stick up to processed 39 brakes as hard as neutral, and still steers.
        assert_eq!(target_speed(0, 0), MIN_TARGET);
        assert_eq!(target_speed(44, 0), MIN_TARGET);
        assert!(target_speed(46, 0) > MIN_TARGET);
        assert!(BRAKE_MAG * BRAKE_MAG / 64.0 < MIN_TARGET);
        // Braking is 1 a frame on flat floors only, down to 24; below it the
        // shell speeds up again whatever the stick.
        assert_eq!(ground_step(50.0, MIN_TARGET, true), 49.0);
        assert_eq!(ground_step(50.0, MIN_TARGET, false), 50.0);
        assert!(ground_step(24.5, MIN_TARGET, true) < 24.0);
        assert!(ground_step(23.5, MIN_TARGET, true) > 23.5);
        assert!(ground_step(10.0, target_speed(0, 0), true) > 10.0);
        // The brake stick keeps its direction and lands in the brake band.
        let (x, y) = limit_stick(90, -90, BRAKE_MAG);
        assert_eq!(target_speed(x, y), MIN_TARGET);
        let (sx, sy, m) = processed_stick(x, y);
        assert!((m - BRAKE_MAG).abs() < 1.0 && (sx + sy).abs() < 1.0, "{sx} {sy}");
        assert_eq!(limit_stick(20, 10, BRAKE_MAG), (20, 10));
    }

    #[test]
    fn turn_radius_and_hole() {
        assert!((OMEGA - 0.19635).abs() < 1e-5);
        assert!((r_min(14.0) - 71.3).abs() < 0.1);
        assert!((r_min(50.0) - 254.6).abs() < 0.1);
        assert!((ORBIT_SPEED - 30.83).abs() < 0.01);
        assert!((2.0 * r_min(PURSUIT_SPEED) - BAG_CONTACT).abs() < 1e-3);
        assert!(PURSUIT_SPEED < MIN_TARGET, "the ground brake alone cannot reach it");
        // Facing +z at 50: circle centres at (+-254.6, 0); the hole's radius is 97.6.
        let hole = |v: f32, p: [f32; 2]| in_turn_hole([0.0; 2], 0, v, p, BAG_CONTACT);
        assert!(hole(50.0, [254.6, 0.0]));
        assert!(hole(50.0, [-254.6, 60.0]));
        assert!(!hole(50.0, [254.6, 120.0]));
        assert!(!hole(50.0, [0.0, 300.0]), "straight ahead is never in a hole");
        assert!(!hole(50.0, [120.0, 0.0]), "within contact of the path");
        // Braking closes the hole: at the orbit speed nothing is out of reach.
        for v in [24.0, 30.8] {
            assert!(!hole(v, [r_min(v), 0.0]));
        }
        assert!(hole(31.5, [r_min(31.5), 0.0]));
        // Yaw rotates it: facing +x, the centres sit at (0, -+r).
        assert!(in_turn_hole([0.0; 2], 0x4000, 50.0, [0.0, -254.6], BAG_CONTACT));
        assert!(!in_turn_hole([0.0; 2], 0x4000, 50.0, [254.6, 0.0], BAG_CONTACT));
    }

    #[test]
    fn dwell_and_stick_inverse() {
        // 24 stacked bags need ~65 frames in contact: under 5 u/f through the disc.
        assert!((dwell_speed(24) - 4.85).abs() < 0.05);
        assert!(dwell_speed(2) > MAX_SPEED * 0.9);
        // World yaw 0 with the camera at 0 is stick down (-y); +90 deg is +x.
        assert_eq!(stick_towards(0.0, 0, 64.0), (0, -70));
        assert_eq!(stick_towards(TAU / 4.0, 0, 64.0), (70, 0));
        // The camera's yaw comes off.
        assert_eq!(stick_towards(TAU / 4.0, 0x4000, 64.0), (0, -70));
    }
}
