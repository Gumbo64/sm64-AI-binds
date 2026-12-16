//! Bind geometry inversions to a restored surface. Only live contact, pitch,
//! squish or reflection can finish an attempt.
use super::{
    dyngeo::*,
    resolve::{object_address, word},
};
use obrrt_core::{
    ButtonConstraints, Eta, GamePad, Mem, Obj, ObjId, Objective, St,
    buttons::{A_BUTTON, B_BUTTON, Z_TRIG},
    dist, frames_for,
    target::{BoundDirective, Point, TargetVolume, add, dot, scale, sub},
};

pub(super) const PEDRO: Point = [505., -4407., -721.];
#[derive(Clone, Copy, Debug)]
enum Goal {
    Tilt(TiltTarget, Option<Point>),
    Pitch(i32),
    Launch(u32),
    Ride(f32),
}
struct Dynamic {
    slot: u16,
    id: ObjId,
    goal: Goal,
    target: Point,
    frames: u32,
    weight: f64,
}

const LONG_JUMP: u32 = 0x0300_0888;
const LONG_JUMP_LAND: u32 = 0x0000_0479;
const FREEFALL: u32 = 0x0100_088C;
const DIVE: u32 = 0x0188_088A;
/// Speed of the last landing on the corner before the reflected launch.
const LAUNCH_SPEED: f32 = -629.6;
const IDLE: u32 = 0x0C40_0201;
/// Step-off headings in radians from the facing. Either side leaves the
/// corner on the same line; the camera differs for the frames after.
const RELEASES: [f32; 2] = [-2.1, 1.];
/// Dive heading in degrees from the facing when no stick reaches
/// [`DIVE_END`]. Measured on v135: below 99 degrees Mario passes the bob,
/// above 101.5 he is reflected without the squish.
const DIVE_HEADING: f32 = 100.;

/// One BLJ frame of `update_air_without_turn`. `back` is the stick share
/// along the reversed facing. A jump frame applies the long jump factor first.
fn rung(v: f32, jump: bool, back: f32) -> f32 {
    let v = if jump { 1.5 * v } else { v };
    let mut v = v - v.clamp(-0.35, 0.35) - 1.5 * back;
    if v < -16. {
        v += 2.;
    }
    v
}

/// The remaining ladder: `n` frames until the last landing on the corner.
/// Jump and landing frames alternate, so `n` is even exactly when Mario
/// is on the ground now.
#[derive(Clone, Copy, Debug, PartialEq)]
struct Ladder {
    v: f32,
    landed: bool,
    n: u32,
}
impl Ladder {
    fn step(self, back: f32) -> Self {
        Self {
            v: rung(self.v, self.landed, back),
            landed: !self.landed,
            n: self.n - 1,
        }
    }
    /// Final speed for a constant stick share. The last landing is full back.
    fn end(mut self, back: f32) -> f32 {
        while self.n > 0 {
            self = self.step(if self.n == 1 { 1. } else { back });
        }
        self.v
    }
    /// The constant stick share that lands at [`LAUNCH_SPEED`]. `None` when
    /// the parity is wrong or the speed is out of reach in `n` frames.
    fn back(self) -> Option<f32> {
        if self.n == 0 || (self.n % 2 == 0) != self.landed {
            return None;
        }
        // Full back is not always fastest: crossing -16 costs the 2-unit
        // drag once. Bracket the target on a grid, strongest share first.
        let grid = |i: i32| 1. - i as f32 * 0.05;
        let miss = |share: f32| self.end(share) - LAUNCH_SPEED;
        if (0..=40).all(|i| miss(grid(i)) > 0.5) {
            return None;
        }
        let Some(i) = (0..40).find(|&i| miss(grid(i)) <= 0. && miss(grid(i + 1)) > 0.) else {
            // No crossing: the last rungs leave the share little authority.
            return (0..=40).map(grid).find(|&share| miss(share).abs() <= 0.5);
        };
        let (mut hi, mut lo) = (grid(i), grid(i + 1));
        for _ in 0..20 {
            let mid = 0.5 * (lo + hi);
            if miss(mid) > 0. { lo = mid } else { hi = mid }
        }
        Some(0.5 * (lo + hi))
    }
    /// The stick share for this frame. Near zero speed only full back keeps
    /// Mario from walking forward off the corner.
    fn share(self) -> Option<f32> {
        let back = self.back()?;
        Some(if self.v > -1. || self.n == 1 {
            1.
        } else {
            back
        })
    }
}

/// Frames until the pass frame: the first roll at or below 4600 on the
/// descending positive swing. `None` once that frame has gone by. The flag
/// is set while the return swing has not drawn its delay yet.
fn pass(p: TtcPendulum) -> Option<(u32, bool)> {
    if p.reflect_ready(4600.) && p.angle - p.vel <= 4600. {
        return None;
    }
    let hit = pendulum_intercept(p, 4600., 0, &opening_draw, 64)?;
    Some((hit.event_frame, !hit.exact))
}

/// Frames until the last landing and the number of parity waits. Only a
/// launch on the pass frame is reflected and then squished onto the bob with
/// its speed intact. A launch one frame early is reflected too but keeps
/// falling at the knockback speed. Delay the parity wait until the penultimate
/// landing. Neutral at walking speed can carry Mario off the pin, while
/// the high-speed landing holds both position and velocity. Until the return
/// draw, plan for the earliest feasible delay (0 or 5..=12).
fn schedule(v: f32, landed: bool, (pass, pending): (u32, bool)) -> Option<(u32, u32)> {
    let delays = if pending { 12 } else { 0 };
    (0..=delays)
        .filter(|d| !(1..5).contains(d))
        .flat_map(|d| [(pass + d, 0), (pass + d, 1)])
        .find(|&(n, wait)| {
            (wait == 0 || n >= 3)
                && Ladder {
                    v,
                    landed,
                    n: n - wait,
                }
                .back()
                .is_some()
        })
}

/// Margin of the corner pin for one BLJ frame, or `None` when Mario leaves.
/// Every quarter step starts from the same point while pinned, so only the
/// first endpoint matters. Its truncated cell must stay on the lattice
/// diagonal through the corner: one cell south-west is the lower step, one
/// cell north-east is open air. Returns the distance to the nearest cell edge.
fn pin_margin(s: &St, speed: f32, sideways: f32) -> Option<f32> {
    use crate::moves::cannon::{coss, sins};
    let (yaw, side) = (i32::from(s.yaw), i32::from(s.yaw) + 0x4000);
    let x = s.pos[0] + (speed * sins(yaw) + sideways * sins(side)) / 4.;
    let z = s.pos[2] + (speed * coss(yaw) + sideways * coss(side)) / 4.;
    let diagonal = |x: f32, z: f32| x.trunc() as i32 + z.trunc() as i32;
    (diagonal(x, z) == diagonal(s.pos[0], s.pos[2])).then(|| {
        let edge = |v: f32| v.fract().abs().min(1. - v.fract().abs());
        edge(x).min(edge(z))
    })
}

/// The integer stick for one pinned BLJ frame: the stick share along the
/// reversed facing closest to `back` whose endpoint keeps the pin.
fn pin_stick(s: &St, jump: bool, back: f32, min_margin: f32) -> (i8, i8) {
    use crate::moves::cannon::{coss, sins};
    let rad = std::f32::consts::TAU / 65536.;
    let rel = (s.yaw.wrapping_add(i16::MIN).wrapping_sub(s.cam_yaw)) as f32 * rad;
    let raw = |v: f32| (v + 6f32.copysign(v)).round().clamp(-127., 127.) as i8;
    let mut best = (
        (raw(127. * rel.sin()), raw(-127. * rel.cos())),
        f32::INFINITY,
    );
    // A small change of share recentres the endpoint in its cell when the
    // sideways window alone is thin.
    for offset in [
        0., 0.03, -0.03, 0.06, -0.06, 0.1, -0.1, 0.15, -0.15, 0.2, -0.2, 0.3, -0.3,
    ] {
        let want = (back + offset).clamp(-1., 1.);
        for step in -40..=40 {
            let lateral = step as f32 * 0.01;
            let r = 64. * want.hypot(lateral).min(1.).sqrt();
            let at = rel + lateral.atan2(want);
            let (x, y) = (raw(r * at.sin()), raw(-r * at.cos()));
            let (along, sideways) = super::solver::intended_yaw_for_stick(x, y, s.cam_yaw).map_or(
                (0., 0.),
                |(yaw, mag)| {
                    let d = i32::from(yaw.wrapping_sub(s.yaw));
                    (mag / 32. * coss(d), mag / 32. * sins(d) * 10.)
                },
            );
            let speed = rung(s.forward_vel, jump, -along);
            let Some(margin) = pin_margin(s, speed, sideways) else {
                continue;
            };
            // Stay close to the requested share. A thin margin risks the
            // game's angle table rounding the endpoint into the next cell.
            let cost = (along + back).abs() + 10. * (min_margin - margin).max(0.);
            if cost < best.1 {
                best = ((x, y), cost);
            }
        }
    }
    best.0
}

/// Where the dive must end for the reflection to keep its speed. The bob
/// knocks Mario back from `z <= -1247.75`, but squishes him into the
/// speed-keeping idle only from the lattice cell `(1049, -1247)` with
/// `x < 1049.02`: outside the cell he falls at -16, and a higher `x` kills
/// the speed in a real squish.
const DIVE_END: [f32; 2] = [1049.013, -1247.8];
/// Reflected speed of every v135 visit.
const REFLECTED_SPEED: f32 = 598.;

/// Where a dive started from freefall `s` with this stick ends: the dive
/// adds 15, then one airborne frame of four free quarter steps.
fn dive_end(s: &St, x: i8, y: i8) -> [f32; 2] {
    use crate::moves::cannon::{coss, sins};
    let (along, sideways) =
        super::solver::intended_yaw_for_stick(x, y, s.cam_yaw).map_or((0., 0.), |(yaw, mag)| {
            let d = i32::from(yaw.wrapping_sub(s.yaw));
            (mag / 32. * coss(d), mag / 32. * sins(d) * 10.)
        });
    let speed = rung(s.forward_vel + 15., false, -along);
    let (yaw, side) = (i32::from(s.yaw), i32::from(s.yaw) + 0x4000);
    let vx = speed * sins(yaw) + sideways * sins(side);
    let vz = speed * coss(yaw) + sideways * coss(side);
    let (mut px, mut pz) = (s.pos[0], s.pos[2]);
    for _ in 0..4 {
        px += vx / 4.;
        pz += vz / 4.;
    }
    [px, pz]
}

/// The integer stick whose dive ends nearest the centre of the window.
fn dive_stick(s: &St) -> Option<(i8, i8)> {
    let mut best = (None, f32::INFINITY);
    for x in i8::MIN..=i8::MAX {
        for y in i8::MIN..=i8::MAX {
            let [px, pz] = dive_end(s, x, y);
            if !(1049.002..=1049.0235).contains(&px) || !(-1247.99..=-1247.75).contains(&pz) {
                continue;
            }
            // `x` has 0.01 to spare on either side; inside that, match `z`.
            let cost = ((px - DIVE_END[0]).abs() - 0.006).max(0.) + 0.05 * (pz - DIVE_END[1]).abs();
            if cost < best.1 {
                best = (Some((x, y)), cost);
            }
        }
    }
    best.0
}

/// A parity wait can leave the last landing a few hundredths of a unit
/// beyond the reach of any dive stick. Project the step off (one ground
/// quarter-step, 2% drag) and trim the last rung if necessary. The camera
/// normally pans by -282 on release. The dive itself uses the live camera.
fn final_pin(s: &St) -> (i8, i8) {
    use crate::moves::cannon::{coss, sins};
    let full = pin_stick(s, false, 1., 0.05);
    let mut fall = s.clone();
    fall.cam_yaw = s.cam_yaw.wrapping_sub(282);
    let yaw = i32::from(s.yaw);
    for i in 0..=3 {
        let (x, y) = if i == 0 {
            full
        } else {
            pin_stick(s, false, 1. - 0.03 * (i - 1) as f32, 0.005)
        };
        let Some((angle, mag)) = super::solver::intended_yaw_for_stick(x, y, s.cam_yaw) else {
            continue;
        };
        let along = mag / 32. * coss(i32::from(angle.wrapping_sub(s.yaw)));
        let speed = rung(s.forward_vel, false, -along);
        fall.forward_vel = speed * 0.98;
        fall.pos[0] = s.pos[0] + speed * sins(yaw) / 4.;
        fall.pos[2] = s.pos[2] + speed * coss(yaw) / 4.;
        if dive_stick(&fall).is_some() {
            return (x, y);
        }
    }
    full
}

/// Where the pinned ladder must stand for the dive to reach [`DIVE_END`].
const PIN: [f32; 2] = [504.94, -720.955];

/// How far from [`PIN`] one landed frame of backing up ends. A held stick
/// steps at the current speed; a neutral stick below 16 repeats the last
/// frame's velocity, about 2% longer. Quarter steps stop at the corner cell.
fn walk_in(s: &St, held: bool) -> f32 {
    use crate::moves::cannon::{coss, sins};
    let yaw = i32::from(s.yaw);
    let (vx, vz) = if held {
        (s.forward_vel * sins(yaw), s.forward_vel * coss(yaw))
    } else {
        (s.vel[0], s.vel[2])
    };
    let (mut x, mut z) = (s.pos[0], s.pos[2]);
    for _ in 0..4 {
        let (nx, nz) = (x + vx / 4., z + vz / 4.);
        if nx >= PEDRO[0] || nz <= PEDRO[2] {
            break;
        }
        (x, z) = (nx, nz);
    }
    (x - PIN[0]).hypot(z - PIN[1])
}

/// What the launch does from one state.
fn launch_pad(s: &St, pass: Option<(u32, bool)>, angle: f32) -> GamePad {
    let yaw = s.yaw as f32 * std::f32::consts::TAU / 65536.;
    let exit = |angle: f32, button| {
        let (x, y) = crate::moves::stick_dir(s, yaw + angle);
        GamePad::new(button, x, y)
    };
    let hold = exit(std::f32::consts::PI, Z_TRIG);
    if s.hdist(PEDRO) > 24. || (s.pos[1] - PEDRO[1]).abs() > 1. {
        // Off the corner: dive into the bob on the first airborne frame.
        let heading = |degrees: f32| s.yaw.wrapping_add((degrees * 65536. / 360.) as i32 as i16);
        return match s.action {
            FREEFALL => {
                let (x, y) = dive_stick(s).unwrap_or_else(|| {
                    let (x, y, _) =
                        super::solver::exact_stick_for_yaw(heading(DIVE_HEADING), s.cam_yaw, 32.);
                    (x, y)
                });
                GamePad::new(Z_TRIG | B_BUTTON, x, y)
            }
            // The contact frame is one more airborne frame before the
            // speed is reversed. Its stick share trims the reflected speed.
            DIVE => {
                let back =
                    ((rung(s.forward_vel, false, 0.) + REFLECTED_SPEED) / 1.5).clamp(-1., 1.);
                let along = if back < 0. { 0. } else { 180. };
                let (x, y) =
                    super::stick_for_yaw_and_mag(heading(along), s.cam_yaw, 32. * back.abs());
                GamePad::new(Z_TRIG, x, y)
            }
            _ => hold,
        };
    }
    let landed = s.action != LONG_JUMP;
    let v = s.forward_vel;
    if landed && s.hdist(PEDRO) > 0.75 {
        // Landed short: back up to the corner before the first jump.
        return if walk_in(s, true) <= walk_in(s, false) {
            hold
        } else {
            GamePad::new(Z_TRIG, 0, 0)
        };
    }
    let charged = landed && (v - LAUNCH_SPEED).abs() < 40.;
    let Some((n, wait)) = pass.and_then(|k| schedule(v, landed, k)) else {
        // Step off without another jump on the pass frame.
        return if charged && pass.is_none_or(|(k, _)| k == 0) {
            exit(angle, Z_TRIG)
        } else {
            hold
        };
    };
    if (wait > 0 && n == 3) || (landed && s.prev_button & A_BUTTON != 0) {
        return GamePad::new(Z_TRIG, 0, 0);
    }
    let share = Ladder {
        v,
        landed,
        n: n - wait,
    }
    .share()
    .unwrap_or(1.);
    let (x, y) = if n == 1 {
        final_pin(s)
    } else {
        pin_stick(s, landed, share, 0.05)
    };
    // The final landing keeps A held so it cannot start another jump.
    let a = if landed || n == 1 { A_BUTTON } else { 0 };
    GamePad::new(Z_TRIG | a, x, y)
}

/// RngSteer may only hand off a pin with a feasible ladder on this pass.
pub(super) fn pedro_ready(s: &St, remaining: u32) -> bool {
    if !matches!(s.action, LONG_JUMP | LONG_JUMP_LAND)
        || s.hdist(PEDRO) > 0.75
        || s.pos[1] != PEDRO[1]
    {
        return false;
    }
    schedule(
        s.forward_vel,
        s.action == LONG_JUMP_LAND,
        (remaining, false),
    )
    .is_some()
}

/// Use the real truncated floor cell. A nearby point on the other side
/// of either seam cannot support the first quarter step of the ladder.
pub(super) fn on_pin(s: &St) -> bool {
    s.pos.map(|v| v as i32) == [504, -4407, -720] && s.pos[1] == PEDRO[1]
}

/// Back up only if the predicted step improves the landing. Positive
/// speed after a dusty landing would carry Mario away from the corner.
pub(super) fn recover_pin(s: &St, remaining: u32) -> Option<GamePad> {
    if s.action == LONG_JUMP && !on_pin(s) {
        return land_pin(s, remaining);
    }
    if on_pin(s) && s.hdist(PEDRO) <= 0.75 {
        return pedro_setup(s, remaining);
    }
    if s.action != LONG_JUMP_LAND
        || s.pos[1] != PEDRO[1]
        || !(-16.0..0.0).contains(&s.forward_vel)
        || s.hdist(PEDRO) >= 24.
    {
        return None;
    }
    let held = walk_in(s, true);
    let neutral = walk_in(s, false);
    if held.min(neutral) >= (s.pos[0] - PIN[0]).hypot(s.pos[2] - PIN[1]) {
        return None;
    }
    if neutral < held {
        Some(GamePad::new(Z_TRIG, 0, 0))
    } else {
        let (x, y) = super::stick_for_yaw_and_mag(s.yaw.wrapping_add(i16::MIN), s.cam_yaw, 32.);
        Some(GamePad::new(Z_TRIG, x, y))
    }
}

/// Invert the last airborne quarter steps of a slow long jump. The first
/// blocked step ends horizontal travel, so the floor can catch us after
/// any of one through four steps. Require a backward landing from which
/// the remaining ladder can still be charged.
fn land_pin(s: &St, remaining: u32) -> Option<GamePad> {
    use crate::moves::cannon::{coss, sins};
    if s.action != LONG_JUMP
        || s.vel[1] >= 0.
        || s.pos[1] + s.vel[1] > PEDRO[1]
        || (s.pos[1] - PEDRO[1]).abs() > 12.
        || s.hdist(PEDRO) > 4.
        || s.forward_vel.abs() > 3.
        || remaining <= 1
    {
        return None;
    }
    let yaw = i32::from(s.yaw);
    let (dx, dz) = (PIN[0] - s.pos[0], PIN[1] - s.pos[2]);
    let forward = dx * sins(yaw) + dz * coss(yaw);
    let side = dx * coss(yaw) - dz * sins(yaw);
    let coast = rung(s.forward_vel, false, 0.);
    for quarters in 1..=4 {
        let scale = 4. / quarters as f32;
        let speed = forward * scale;
        let along = (speed - coast) / 1.5;
        let lateral = side * scale / 10.;
        let mag = along.hypot(lateral);
        if speed >= 0. || mag > 1.1 || schedule(speed, true, (remaining - 1, false)).is_none() {
            continue;
        }
        let heading = s.yaw.wrapping_add(super::solver::angle(lateral, along));
        let (x, y) = super::stick_for_yaw_and_mag(heading, s.cam_yaw, 32. * mag);
        return Some(GamePad::new(Z_TRIG, x, y));
    }
    None
}

pub(super) fn pedro_setup(s: &St, remaining: u32) -> Option<GamePad> {
    pedro_ready(s, remaining).then(|| launch_pad(s, Some((remaining, false)), RELEASES[0]))
}

fn pedro_policies(
    slot: u16,
    id: ObjId,
    buttons: ButtonConstraints,
    frames: u32,
) -> Vec<(usize, obrrt_core::PadPolicy)> {
    if buttons.forbid & (A_BUTTON | Z_TRIG) != 0 {
        return vec![];
    }
    let policy = move |release| {
        obrrt_core::PadPolicy::new(move |states, _| {
            let s = states.last().unwrap();
            let actor = s.objects().iter().find(|o| o.slot == slot && o.id == id);
            // Keep the same ladder as RngSteer until the return is known.
            if let Some(o) = actor
                && s.zone() == (14, 1) && s.cam_selection & 4 != 0
                && fast_return(o, s)
                && let Some(pad) = recover_pin(s, (FAST_PASS - o.timer) as u32)
            {
                return buttons.apply(pad);
            }
            let pass = actor.and_then(|o| pass(pendulum(o, s)));
            buttons.apply(launch_pad(s, pass, release))
        })
    };
    RELEASES
        .into_iter()
        .map(|release| (frames as usize + 9, policy(release)))
        .collect()
}

// Object time leads area time by one update.
pub(super) const FAST_RETURN: i32 = 64 + 36;
pub(super) const FAST_PASS: i32 = FAST_RETURN + 5 + 18;

pub(super) fn fast_return(o: &Obj, s: &St) -> bool {
    obrrt_core::version::current() == obrrt_core::version::Version::Us
        && (64..FAST_RETURN).contains(&o.timer)
        && o.value % 100 == 42
        && pendulum(o, s).frames_to_reversal(36) == Some((FAST_RETURN - o.timer) as u32)
}

fn pendulum(o: &Obj, s: &St) -> TtcPendulum {
    let accel = (o.value.abs() % 100) as f32;
    TtcPendulum::from_obj_fields(
        o.pitch_roll[1],
        accel,
        o.value.abs() / 100 % 100,
        (o.value / 10000) as f32 * accel,
        s.ttc_speed,
    )
}

pub(super) fn bind(s: &St, mem: &[u8], b: &BoundDirective) -> Option<Box<dyn Objective>> {
    let actor = |slot, name: &str| {
        s.objects()
            .iter()
            .find(|o: &&Obj| o.slot == slot && o.bhv_name() == name && dist(s.pos, o.pos) < 1500.)
    };
    let (o, goal, target, frames) = match b.target {
        TargetVolume::PyramidTilt {
            slot,
            nx,
            nz,
            squish,
        } => {
            let o = actor(slot, "bhvBitfsTiltingInvertedPyramid")?;
            let p = TiltingPyramid {
                normal: o.pyramid_normal,
                mario_on: o.pyramid_mario_on_platform != 0,
            };
            let t = TiltTarget([nx, nz]);
            // Validate the requested pocket against integer collision faces
            // before committing a stationary-rider approach.
            if let Some([x, y, z]) = squish {
                let ny = (1. - nx * nx - nz * nz).sqrt();
                if !squishes([nx, ny, nz], o.pos, x, z, y) {
                    return None;
                }
            }
            let plan = solve_tilt(p, t, 46.)?;
            let target = if let Some(point) = squish.filter(|_| t.met(p.normal)) {
                point
            } else {
                add(o.pos, plan.stand_offset)
            };
            (o, Goal::Tilt(t, squish), target, plan.frames)
        }
        TargetVolume::SeesawPitch { slot, pitch } => {
            let o = actor(slot, "bhvSeesawPlatform")?;
            let addr = object_address(o);
            let plank = Seesaw {
                pitch: o.pitch_roll[0],
                vel: f32::from_bits(word(mem, addr + 0xf4)?),
            };
            let lever = if pitch >= plank.pitch { 480. } else { -480. };
            let frames = seesaw_min_frames(plank, pitch, lever, 180)?;
            let l = seesaw_lever_for_pitch(plank, pitch, frames, 480.)?;
            let yaw = word(mem, addr + obrrt_core::layout::OBJ_oMoveAngleYaw)? as i16 as f32
                * std::f32::consts::TAU
                / 65536.;
            // Once angular velocity saturates, zero lever can satisfy the
            // recurrence. Stay on the loaded side instead of crossing the pivot.
            let l = lever.signum() * l.abs().max(170.);
            let target = add(o.pos, [l * yaw.sin(), 179., l * yaw.cos()]);
            (o, Goal::Pitch(pitch), target, frames)
        }
        TargetVolume::ElevatorRide { slot } if s.floor_obj == Some(slot) => {
            let o = actor(slot, "bhvActivatedBackAndForthPlatform")?;
            let super::Translation::Activated(lift) =
                super::resolve::platform_translation(mem, o, s.ttc_speed)?
            else {
                return None;
            };
            let frames = lift.frames_until(|_| true, |p| p.offset >= p.max_offset, 420)?;
            let top = o.home[1] + lift.max_offset;
            (o, Goal::Ride(top), [o.pos[0], top, o.pos[2]], frames)
        }
        TargetVolume::PedroLaunch { slot }
            if s.level == 14
                && s.ttc_speed == TTC_SPEED_RANDOM
                && s.hdist(PEDRO) < 24.
                && matches!(s.action, LONG_JUMP | LONG_JUMP_LAND) =>
        {
            // Direct lookup — the pendulum controls launch *timing*, not
            // geometry, so its physical distance from PEDRO is irrelevant.
            let o = s.objects().iter().find(|o| o.slot == slot && o.bhv_name() == "bhvTTCPendulum")?;
            if !(64..=160).contains(&o.timer) {
                return None;
            }
            if fast_return(o, s)
                && s.zone() == (14, 1)
                && s.cam_selection & 4 != 0
                && land_pin(s, (FAST_PASS - o.timer) as u32).is_some()
            {
                let n = (FAST_PASS - o.timer) as u32;
                (o, Goal::Launch(n), PEDRO, n)
            } else {
                if (s.pos[1] - PEDRO[1]).abs() >= 1. {
                    return None;
                }
                // The ladder starts on the corner. A cell that landed short
                // first backs up at its own speed. The launch frame follows from
                // the live bob, the ladder parity and the speed still to build.
                let landed = s.action == LONG_JUMP_LAND;
                let walk = if landed && s.hdist(PEDRO) > 0.75 {
                    ((s.hdist(PEDRO) - 0.5) / s.forward_vel.abs().max(1.)).ceil() as u32
                } else {
                    0
                };
                let (k, pending) = pass(pendulum(o, s))?;
                let after = (k.checked_sub(walk)?, pending);
                // A charged landing on the pass frame only has to step off.
                let charged = landed && (s.forward_vel - LAUNCH_SPEED).abs() < 40.;
                let n = if charged && after.0 == 0 {
                    0
                } else {
                    schedule(s.forward_vel, landed, after)?.0
                };
                (o, Goal::Launch(n + walk), PEDRO, n + walk)
            }
        }
        _ => return None,
    };
    Some(Box::new(Dynamic {
        slot: o.slot,
        id: o.id,
        goal,
        target,
        frames,
        weight: b.weight,
    }))
}

impl Objective for Dynamic {
    fn kind(&self) -> &'static str {
        "Inverse::DynGeo"
    }
    fn allows_spatial_snap(&self) -> bool {
        false
    }
    fn key(&self) -> String {
        match self.goal {
            // One launch per bob, whatever the frame count of this cell.
            Goal::Launch(_) => format!("{}:{}:Launch", self.kind(), self.slot),
            goal => format!("{}:{}:{goal:?}", self.kind(), self.slot),
        }
    }
    fn obj_weight(&self, _: &St) -> f64 {
        self.weight
    }
    fn needs_objects(&self) -> bool {
        true
    }
    fn base_criteria(&self, s: &St) -> bool {
        matches!(self.eta(s, s, &mut Mem::default()), Eta::Frames(_))
    }
    fn steer_target(&self, _: &St) -> Option<Point> {
        Some(self.target)
    }
    fn eta(&self, s: &St, start: &St, mem: &mut Mem) -> Eta {
        let Some(o) = s
            .objects()
            .iter()
            .find(|o| o.slot == self.slot && o.id == self.id)
        else {
            return Eta::Lost;
        };
        if s.zone() != start.zone() {
            return Eta::Lost;
        }
        let approach = frames_for(s.hdist(self.target));
        match self.goal {
            Goal::Tilt(t, point) => {
                // A squish pocket only counts on a non-burning floor with no
                // damage: the atlas pocket at the lava sheet (y -3071) is the
                // v3 burning squish (boost + 3 wedges), never a clean cancel.
                if point.is_some() && (super::lipsquish::on_lava(s) || s.health < start.health) {
                    return Eta::Lost;
                }
                // The tilt is a setup target. The actual pocket can open a
                // little earlier, or remain open as the rider steps off.
                if let Some(p) = point
                    && s.is_squished()
                    && s.ceil_obj == Some(self.slot)
                    && s.floor_type != super::lipsquish::SURFACE_BURNING
                    && (0.0..=SQUISH_MAX_GAP).contains(&s.ceil_gap())
                    && s.hdist(p) < 80.
                {
                    return Eta::Done;
                }
                if t.met(o.pyramid_normal) {
                    return point.map_or(Eta::Done, |p| Eta::Frames(1. + frames_for(s.hdist(p))));
                }
                Eta::Frames(approach + f64::from(tilt_lower_bound(o.pyramid_normal, t)))
            }
            Goal::Pitch(target) => {
                let initial = start
                    .objects()
                    .iter()
                    .find(|q| q.slot == self.slot)
                    .map_or(0, |q| q.pitch_roll[0]);
                let current = o.pitch_roll[0];
                if (target >= initial && current >= target || target < initial && current <= target)
                    && s.floor_obj == Some(self.slot)
                {
                    Eta::Done
                } else {
                    Eta::Frames(approach + f64::from(target.abs_diff(current)) / 50.)
                }
            }
            Goal::Ride(top) => {
                if s.floor_obj != Some(self.slot) || s.action_has(obrrt_core::layout::ACT_FLAG_AIR)
                {
                    Eta::Lost
                } else if o.pos[1] >= top {
                    Eta::Done
                } else {
                    Eta::Frames(
                        self.frames
                            .saturating_sub(s.frame.saturating_sub(start.frame))
                            .max(1) as f64,
                    )
                }
            }
            Goal::Launch(_) => {
                if obrrt_core::version::current() == obrrt_core::version::Version::Us
                    && (s.cam_selection ^ start.cam_selection) & 4 != 0
                {
                    return Eta::Lost;
                }
                // On the reference, the wall contact at roll 4573 precedes
                // BACKWARD_AIR_KB by three frames. Re-evaluate the phase
                // after each actual redraw instead of timing out at d2 = 0.
                let bob = pendulum(o, s);
                if bob.reflect_ready(4600.) {
                    if mem.flags == 0 {
                        mem.flags = 1;
                        mem.f[0] = f64::from(s.frame);
                    }
                    // The bob reflects Mario three frames after the pass
                    // frame and squishes him onto itself on the next one.
                    // Only that landing keeps the reflected speed: a plain
                    // knockback falls away at -16.
                    if s.action == IDLE && s.forward_vel > 400. {
                        return Eta::Done;
                    }
                    let left = 5. - (f64::from(s.frame) - mem.f[0]);
                    return if left > 0. {
                        Eta::Frames(left)
                    } else {
                        Eta::Lost
                    };
                }
                if mem.flags != 0 {
                    return Eta::Lost;
                }
                let Some(hit) = pendulum_intercept(bob, 4600., 0, &opening_draw, 64) else {
                    return Eta::Lost;
                };
                Eta::Frames(f64::from(hit.event_frame + 4) + approach)
            }
        }
    }
    fn gen0_policies_with_buttons(
        &self,
        s: &St,
        buttons: ButtonConstraints,
    ) -> Vec<(usize, obrrt_core::PadPolicy)> {
        if let Goal::Launch(frames) = self.goal {
            // A ladder with a button removed is not a ladder.
            return pedro_policies(self.slot, self.id, buttons, frames);
        }
        let wrap = |(n, policy): (usize, obrrt_core::PadPolicy)| {
            let masked = obrrt_core::PadPolicy::new(move |states, pads| {
                buttons.apply(policy.pad(states, pads))
            });
            (n, masked)
        };
        self.gen0_policies(s).into_iter().map(wrap).collect()
    }
    fn gen0_policies(&self, _: &St) -> Vec<(usize, obrrt_core::PadPolicy)> {
        if let Goal::Launch(frames) = self.goal {
            return pedro_policies(self.slot, self.id, Default::default(), frames);
        }
        if let Goal::Pitch(_) = self.goal {
            let aim = self.target;
            return vec![(
                180,
                obrrt_core::PadPolicy::new(move |states, _| {
                    let s = states.last().unwrap();
                    if s.floor_normal[1] < 0.92 {
                        let [nx, _, nz] = s.floor_normal;
                        let (x, y) = crate::moves::stick_dir(s, (-nx).atan2(-nz));
                        return GamePad::new(0, x, y);
                    }
                    if s.hdist(aim) < 50. {
                        return GamePad::default();
                    }
                    let (x, y) = crate::moves::camera_stick(s, aim);
                    GamePad::new(0, x, y)
                }),
            )];
        }
        let Goal::Tilt(t, point) = self.goal else {
            return vec![];
        };
        let slot = self.slot;
        let id = self.id;
        vec![(
            100,
            obrrt_core::PadPolicy::new(move |states, _| {
                let s = states.last().unwrap();
                let Some(o) = s.objects().iter().find(|o| o.slot == slot && o.id == id) else {
                    return GamePad::default();
                };
                let normal = o.pyramid_normal;
                let aim = if let Some(p) = point.filter(|_| t.met(normal)) {
                    p
                } else {
                    // Recompute the world position of the chosen local lever as
                    // the moving top carries Mario toward the edge.
                    let local = t.0.map(|v| if v == 0. { 0. } else { v.signum() * 250. });
                    add(o.pos, pyramid_top_offset(normal, local))
                };
                if s.hdist(aim) < 12. {
                    return GamePad::default();
                }
                let (x, y) = crate::moves::camera_stick(s, aim);
                GamePad::new(0, x, y)
            }),
        )]
    }
    fn gen0_seeds(&self, s: &St) -> Vec<Vec<GamePad>> {
        self.gen0_seeds_with_buttons(s, Default::default())
    }
    fn gen0_seeds_with_buttons(&self, s: &St, buttons: ButtonConstraints) -> Vec<Vec<GamePad>> {
        let mut plan = match self.goal {
            Goal::Ride(_) => vec![GamePad::default(); self.frames as usize],
            // The launch needs the live camera and position on every
            // frame: only the feedback policies can deliver it.
            Goal::Launch(_) => return vec![],
            _ => {
                let (x, y) = crate::moves::camera_stick(s, self.target);
                let n = (s.hdist(self.target) / 24.).ceil().clamp(1., 60.) as usize;
                let mut pads = vec![GamePad::new(0, x, y); n];
                pads.resize(n + self.frames as usize, GamePad::default());
                pads
            }
        };
        for p in &mut plan {
            *p = buttons.apply(*p)
        }
        vec![plan]
    }
}

pub(super) fn board(
    slot: u16,
    id: ObjId,
    target: Point,
    buttons: ButtonConstraints,
) -> obrrt_core::PadPolicy {
    let base = super::solver::climb_policy(target, buttons);
    let ledge = super::edge::ledge(target, buttons);
    obrrt_core::PadPolicy::new(move |states, pads| {
        let st = states.last().unwrap();
        let matches = |o: &&Obj| o.slot == slot && o.id == id;
        let Some(o) = st.objects().iter().find(matches) else {
            return buttons.apply(GamePad::default());
        };
        let mut aim = target;
        // Fit only the near term. Limit correction at the 206-unit snap
        // boundary where one late quarter-step can lose the landing.
        let dt = (st.hdist(target) / st.forward_vel.abs().max(20.)).clamp(1., 12.);
        if let Some(prev) = states
            .iter()
            .rev()
            .nth(1)
            .and_then(|s| s.objects().iter().find(matches))
        {
            let predicted = lead(prev, o, target, dt);
            let correction = sub(predicted, target);
            let gain = if target[1] - states[0].pos[1] > 190. {
                0.05
            } else {
                0.25
            };
            aim = add(target, scale(correction.map(|x| x.clamp(-40., 40.)), gain));
        }
        // Sliding preserves lateral control before committing to a rollout.
        // If the predicted bar is outside the eight-update drift envelope,
        // turn on the current surface until the near face becomes reachable.
        if o.bhv_name() == "bhvTTCMovingBar"
            && st.action == super::solver::DIVE_SLIDE
            && st.floor_obj.is_some()
            && st.floor_obj != Some(slot)
            && st.frame.saturating_sub(states[0].frame) < 6
        {
            let yaw = st.yaw as f32 * std::f32::consts::TAU / 65536.;
            let d = sub(aim, st.pos);
            let side = d[0] * yaw.cos() - d[2] * yaw.sin();
            if side.abs() > 90. {
                let (x, y) =
                    crate::moves::stick_dir(st, yaw + side.signum() * std::f32::consts::FRAC_PI_2);
                return buttons.apply(GamePad::new(0, x, y));
            }
        }
        if o.bhv_name() == "bhvSeesawPlatform"
            && st.action == super::solver::ROLLOUT
            && st.vel[1] > 2.
        {
            // Enter from the outside of the long edge to clear its side wall.
            let yaw = o.yaw as f32 * std::f32::consts::TAU / 65536.;
            let axis = [yaw.sin(), 0., yaw.cos()];
            let side = dot(sub(aim, o.pos), axis).signum();
            aim = add(aim, scale(axis, side * 12.));
        }
        if o.bhv_name() == "bhvTTCPendulum"
            && matches!(
                st.action,
                super::solver::DIVE_SLIDE | super::solver::ROLLOUT
            )
        {
            // Hold heading to the last two velocity steps before the pivot.
            // Brake along the arm while cancelling lateral velocity on entry.
            let rad = std::f32::consts::TAU / 65536.;
            let yaw = st.yaw as f32 * rad;
            let d = sub(aim, st.pos);
            let to_pivot = sub(o.pos, st.pos);
            let axis = o.yaw as f32 * rad;
            let gap = (to_pivot[0] * axis.sin() + to_pivot[2] * axis.cos()) * (yaw - axis).cos();
            let side = d[0] * yaw.cos() - d[2] * yaw.sin();
            let rel = if gap > 2.15 * st.forward_vel {
                0.
            } else if gap > 10. {
                let lateral = ((yaw - axis).sin() * st.forward_vel / 10.).clamp(-0.9, 0.9);
                std::f32::consts::PI + lateral.asin()
            } else {
                side.signum() * std::f32::consts::FRAC_PI_2
            };
            let (x, y) = super::stick_for_yaw_and_mag(
                st.yaw.wrapping_add((rel / rad) as i32 as i16),
                st.cam_yaw,
                32.,
            );
            let b = if st.action == super::solver::DIVE_SLIDE && st.prev_button & B_BUTTON == 0 {
                B_BUTTON
            } else {
                0
            };
            return buttons.apply(GamePad::new(b, x, y));
        }
        if o.bhv_name() == "bhvTTCPendulum" {
            return ledge.pad(states, pads);
        }
        super::edge::transfer_pad(aim, buttons, states, pads, &base)
    })
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::extra::tech::testkit::obj;
    use std::sync::Arc;

    #[test]
    fn no_a_seesaw_requires_contact_and_rejects_jump_launch() {
        let mut platform = obj("bhvSeesawPlatform", 93, [0.; 3], 1, 1);
        let mut task = Dynamic {
            slot: 93,
            id: platform.id,
            goal: Goal::Pitch(4096),
            target: [100., 0., 0.],
            frames: 8,
            weight: 1.,
        };
        let start = St {
            objects: Some(Arc::new(vec![platform.clone()])),
            ..Default::default()
        };
        let mask = ButtonConstraints::new(A_BUTTON, 0).unwrap();
        let plans = task.gen0_seeds_with_buttons(&start, mask);
        assert!(plans[0][0].stick_x > 0 && plans.iter().flatten().all(|p| p.button == 0));
        let mut s = start.clone();
        platform.pitch_roll[0] = 4096;
        s.objects = Some(Arc::new(vec![platform]));
        assert!(matches!(
            task.eta(&s, &start, &mut Mem::default()),
            Eta::Frames(_)
        ));
        s.floor_obj = Some(93);
        assert!(matches!(
            task.eta(&s, &start, &mut Mem::default()),
            Eta::Done
        ));
        task.goal = Goal::Launch(1);
        assert!(task.gen0_seeds_with_buttons(&start, mask).is_empty());
    }

    /// A PyramidTilt pocket squish over the burning sheet is a loss, a
    /// squish on a non-burning floor with full health is the success.
    #[test]
    fn pyramid_pocket_rejects_lava_squish() {
        let mut pyr = obj("bhvBitfsTiltingInvertedPyramid", 84, [-1945., -3225., -715.], 0, 0);
        pyr.pyramid_normal = [0.0, 0.83, 0.19];
        let task = Dynamic {
            slot: 84,
            id: pyr.id,
            goal: Goal::Tilt(TiltTarget([0.0, 0.19]), Some([-1945., -3071., -356.])),
            target: [-1945., -3071., -356.],
            frames: 1,
            weight: 1.,
        };
        let start = St {
            level: 19,
            area: 1,
            health: 0x880,
            pos: [-1945., -3000., -500.],
            objects: Some(Arc::new(vec![pyr])),
            ..Default::default()
        };
        let mut sq = start.clone();
        sq.pos = [-1945., -3071., -356.];
        sq.action = obrrt_core::ACT_SQUISHED;
        sq.squish_timer = 0xff;
        sq.ceil_obj = Some(84);
        sq.floor_y = -3071.;
        sq.ceil_y = -2984.3;
        sq.floor_type = super::super::lipsquish::SURFACE_BURNING;
        assert_eq!(task.eta(&sq, &start, &mut Mem::default()), Eta::Lost);
        sq.floor_type = 0;
        sq.floor_obj = Some(85);
        assert!(sq.is_squished());
        assert_eq!(task.eta(&sq, &start, &mut Mem::default()), Eta::Done);
        sq.health = 0x780;
        assert_eq!(task.eta(&sq, &start, &mut Mem::default()), Eta::Lost);
    }

    #[test]
    fn blj_rung_matches_the_v135_ladder() {
        // Measured on v135 S5: -421.29 landed, then every stick lands the
        // jump frame in -631.08..=-628.09.
        assert!((rung(-421.29, true, 1.) + 631.085).abs() < 0.01);
        assert!((rung(-421.29, true, -1.) + 628.085).abs() < 0.01);
        // Crossing -16 costs the 2-unit drag once: full back is slower here.
        assert!(rung(-15., false, 1.) > rung(-15., false, 0.5) - 1.);
        assert!((rung(-15., false, 1.) + 14.15).abs() < 1e-4);
    }

    #[test]
    fn ladder_needs_26_frames_from_walking_speed() {
        let ladder = |n| Ladder {
            v: -1.5,
            landed: true,
            n,
        };
        assert!((1..26).all(|n| ladder(n).back().is_none()));
        let share = ladder(26).back().unwrap();
        assert!((ladder(26).end(share) - LAUNCH_SPEED).abs() < 0.5);
        // Jump and landing frames alternate: an odd count ends in the air.
        assert!(ladder(27).back().is_none());
        // The launch is on the pass frame or not at all.
        assert_eq!(schedule(-1.5, true, (22, false)), None);
        assert_eq!(schedule(-1.5, true, (26, false)), Some((26, 0)));
        assert_eq!(schedule(-1.5, true, (27, false)), Some((27, 1)));
        // An undrawn return delay of 5 can still be met from +117.
        assert_eq!(schedule(-1.5, true, (22, true)), Some((27, 1)));
    }

    /// v135 S4 on its first airborne frame off the corner.
    fn freefall() -> St {
        St {
            action: FREEFALL,
            pos: [616.58374, -4407., -831.8894],
            yaw: -8218,
            cam_yaw: 3706,
            forward_vel: -616.9762,
            ..Default::default()
        }
    }

    #[test]
    fn dive_end_matches_the_live_game() {
        // Live dive positions for three sticks from this state.
        for (x, y, end) in [
            (28, -68, [1048.8118, -1247.4285]),
            (42, -60, [1049.0112, -1247.7517]),
            (44, -60, [1049.0068, -1247.8107]),
        ] {
            let [px, pz] = dive_end(&freefall(), x, y);
            assert!(
                (px - end[0]).abs() < 0.004 && (pz - end[1]).abs() < 0.004,
                "{px} {pz}"
            );
        }
    }

    #[test]
    fn dive_stick_lands_in_the_speed_keeping_cell() {
        let s = freefall();
        let (x, y) = dive_stick(&s).unwrap();
        let [px, pz] = dive_end(&s, x, y);
        assert!((1049.002..=1049.0235).contains(&px), "{px}");
        assert!((-1247.99..=-1247.75).contains(&pz), "{pz}");
        let pad = launch_pad(&s, None, RELEASES[0]);
        assert_eq!(
            (pad.button, pad.stick_x, pad.stick_y),
            (Z_TRIG | B_BUTTON, x, y)
        );
        // 0.02 short of the corner pin, no stick reaches the cell.
        let mut short = s.clone();
        short.pos[0] -= 0.02;
        short.pos[2] += 0.02;
        assert_eq!(dive_stick(&short), None);
    }

    #[test]
    fn contact_frame_trims_the_reflection_to_598() {
        let mut s = freefall();
        s.action = DIVE;
        s.pos = [1049.01, -4407., -1247.8];
        for v in [-599.6, -599.9, -600.2] {
            s.forward_vel = v;
            let pad = launch_pad(&s, None, RELEASES[0]);
            let back =
                crate::inverse::solver::intended_yaw_for_stick(pad.stick_x, pad.stick_y, s.cam_yaw)
                    .map_or(0., |(yaw, mag)| {
                        -crate::moves::cannon::coss(i32::from(yaw.wrapping_sub(s.yaw))) * mag / 32.
                    });
            // Light sticks are coarse: the live launches land within 0.05.
            assert!((rung(v, false, back) + REFLECTED_SPEED).abs() < 0.1, "{v}");
        }
    }

    #[test]
    fn walk_in_takes_the_longer_neutral_step_onto_the_pin() {
        use crate::moves::cannon::{coss, sins};
        // v135 S2 one frame short of the corner. The previous frame's
        // velocity is 2% longer than the current speed.
        let mut s = St {
            action: LONG_JUMP_LAND,
            pos: [504.149, -4407., -720.189],
            yaw: -8218,
            forward_vel: -1.44,
            ..Default::default()
        };
        s.vel = [-1.474 * sins(-8218), 0., -1.474 * coss(-8218)];
        // Held: three quarter steps to 504.917. Neutral: 504.932, where
        // v135 stands.
        assert!((walk_in(&s, true) - 0.023).abs() < 0.004);
        assert!(walk_in(&s, false) < 0.016);
        let pad = launch_pad(&s, Some((30, false)), RELEASES[0]);
        assert_eq!((pad.button, pad.stick_x, pad.stick_y), (Z_TRIG, 0, 0));
    }
}
