use crate::moves::{cannon, modes::pad, slope, water_air};
use obrrt_core::buttons::{
    A_BUTTON, B_BUTTON, L_CBUTTONS, R_CBUTTONS, R_TRIG, START_BUTTON, U_CBUTTONS, Z_TRIG,
};
use obrrt_core::layout::{ACT_FLAG_AIR, ACT_FLYING, ACT_IN_CANNON};
use obrrt_core::target::{BoundKind, Point, Volume, add, dot, scale, sub};
use obrrt_core::{GamePad, PadPolicy, St, dist, frames_for, geo};

const RAD: f32 = std::f32::consts::TAU / 65536.;
const LONG_JUMP: u32 = 0x03000888;
const LONG_LAND: u32 = 0x00000479;
const CROUCH_SLIDE: u32 = 0x04808459;
const AIR_HIT_WALL: u32 = 0x000008a7;
const WALL_KICK_AIR: u32 = 0x03000886;
const DIVE: u32 = 0x0188088a;
const DOUBLE_LAND: u32 = 0x04000472;
const WING_CAP: u32 = 8;
const MAX_FRAMES: usize = 240;

pub(super) fn angle(x: f32, z: f32) -> i16 {
    (x.atan2(z) / RAD).round() as i32 as i16
}

/// Exact SM64 N64 analog stick quantization (`adjust_analog_stick` in `game_init.c`).
/// Returns `(stick_x, stick_y, stick_mag)` with deadzone `|raw| < 8` and `mag <= 64`.
pub fn adjust_n64_stick(raw_x: i8, raw_y: i8) -> (f32, f32, f32) {
    let adj = |v: i8| -> f32 {
        if v <= -8 {
            (v as i32 + 6) as f32
        } else if v >= 8 {
            (v as i32 - 6) as f32
        } else {
            0.0
        }
    };
    let (mut sx, mut sy) = (adj(raw_x), adj(raw_y));
    let mut mag = sx.hypot(sy);
    if mag > 64.0 {
        sx *= 64.0 / mag;
        sy *= 64.0 / mag;
        mag = 64.0;
    }
    (sx, sy, mag)
}

/// Exact SM64 `(intended_yaw, intended_mag)` produced by raw integer N64 `(raw_x, raw_y)`
/// for a given `cam_yaw`. Returns `None` when inside the `±7` deadzone.
pub fn intended_yaw_for_stick(raw_x: i8, raw_y: i8, cam_yaw: i16) -> Option<(i16, f32)> {
    let (sx, sy, mag) = adjust_n64_stick(raw_x, raw_y);
    if mag <= 0.0 {
        return None;
    }
    let intended_mag = (mag / 64.0) * (mag / 64.0) * 32.0;
    let rel = angle(sx, -sy);
    Some((cam_yaw.wrapping_add(rel), intended_mag))
}

/// Find the exact integer N64 stick `(raw_x, raw_y)` that minimizes `|achieved_yaw - desired_yaw|`
/// subject to `intended_mag >= min_mag` (max `32.0`). Returns `(raw_x, raw_y, signed_yaw_err)`.
pub fn exact_stick_for_yaw(desired_yaw: i16, cam_yaw: i16, min_mag: f32) -> (i8, i8, i16) {
    let rel = desired_yaw.wrapping_sub(cam_yaw) as f32 * RAD;
    let (sin_r, cos_r) = rel.sin_cos();
    let mut best = (0i8, -127i8, i16::MAX, f32::INFINITY);
    let mut consider = |rx: i8, ry: i8| {
        let Some((iyaw, imag)) = intended_yaw_for_stick(rx, ry, cam_yaw) else {
            return;
        };
        if imag + 1e-4 < min_mag {
            return;
        }
        let err = iyaw.wrapping_sub(desired_yaw);
        let aerr = err.unsigned_abs();
        let best_aerr = best.2.unsigned_abs();
        let mag_pen = (32.0 - imag).abs();
        if aerr < best_aerr || (aerr == best_aerr && mag_pen < best.3) {
            best = (rx, ry, err, mag_pen);
        }
    };
    // Cardinal / diagonal probes plus full-resolution sweep along both axes of the target ray.
    for rx in [0i8, 127, -128] {
        for ry in [0i8, 127, -128] {
            consider(rx, ry);
        }
    }
    for r in 8..=127 {
        let rf = r as f32;
        let x0 = (rf * sin_r).round() as i32;
        let y0 = (-rf * cos_r).round() as i32;
        for dx in -2..=2 {
            let rx = (x0 + dx).clamp(-128, 127) as i8;
            for dy in -2..=2 {
                let ry = (y0 + dy).clamp(-128, 127) as i8;
                consider(rx, ry);
            }
        }
    }
    (best.0, best.1, best.2)
}

/// Candidate plan for achieving an exact sub-angle `desired_yaw`, optionally using a 1-frame
/// camera-rotation pre-step (`C-Left`, `C-Right`, or `R`) when `desired_yaw` falls inside a
/// discrete N64 stick gap at the current `cam_yaw`.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct PreStepAnglePlan {
    pub pre_pad: Option<GamePad>,
    pub main_pad: GamePad,
    pub achieved_yaw: i16,
    pub yaw_error: i16,
}

/// Evaluate exact discrete N64 stick reachability for `desired_yaw`. If direct `(sx, sy)` at
/// `s.cam_yaw` leaves `|err| > max_err` (e.g., inside the ±171 AU off-cardinal deadzone gap),
/// evaluate 1-frame `C-Left`, `C-Right`, and `R` pre-camera-shift candidates that snap
/// `desired_yaw` onto the discrete stick lattice.
pub fn solve_sub_angle_with_camera_shift(
    s: &St,
    desired_yaw: i16,
    max_err: u16,
    min_mag: f32,
    main_button: u16,
) -> Vec<PreStepAnglePlan> {
    let mut plans = Vec::new();
    let (rx, ry, err) = exact_stick_for_yaw(desired_yaw, s.cam_yaw, min_mag);
    plans.push(PreStepAnglePlan {
        pre_pad: None,
        main_pad: GamePad::new(main_button, rx, ry),
        achieved_yaw: desired_yaw.wrapping_add(err),
        yaw_error: err,
    });
    if err.unsigned_abs() <= max_err {
        return plans;
    }
    // Canonical 1-frame Lakitu yaw shifts for C-Left (-22.5 deg / -0x1000), C-Right (+0x1000),
    // and R camera toggle (shifts Lakitu toward Mario's facing + 180 deg).
    let r_target_cam = s.yaw.wrapping_add(i16::MIN);
    let r_delta = r_target_cam.wrapping_sub(s.cam_yaw).clamp(-0x0800, 0x0800);
    let pre_shifts = [
        (L_CBUTTONS, -0x1000i16),
        (R_CBUTTONS, 0x1000i16),
        (R_TRIG, if r_delta != 0 { r_delta } else { 0x0400 }),
    ];
    for (btn, dcam) in pre_shifts {
        let shifted_cam = s.cam_yaw.wrapping_add(dcam);
        let (sx, sy, serr) = exact_stick_for_yaw(desired_yaw, shifted_cam, min_mag);
        if serr.unsigned_abs() < err.unsigned_abs() {
            plans.push(PreStepAnglePlan {
                pre_pad: Some(GamePad::new(btn, 0, 0)),
                main_pad: GamePad::new(main_button, sx, sy),
                achieved_yaw: desired_yaw.wrapping_add(serr),
                yaw_error: serr,
            });
        }
    }
    plans.sort_by_key(|p| (p.yaw_error.unsigned_abs(), p.pre_pad.is_some()));
    plans
}

/// Generate a legal `START` (`0x1000`) pause-buffer input sequence that pauses for
/// `pause_frames` (minimum 1), unpauses with `START`, and delivers `action_pad` on
/// frame 1 of unpause (useful for frame-1 button holds/releases and camera/RNG alignment).
pub fn pause_buffer_plan(action_pad: GamePad, pause_frames: usize) -> Vec<GamePad> {
    let hold = pause_frames.max(1);
    let mut seq = Vec::with_capacity(hold + 3);
    // Frame 0: trigger pause.
    seq.push(GamePad::new(START_BUTTON, 0, 0));
    // Intermediate pause frames (neutral, no START repeat).
    for _ in 0..hold {
        seq.push(GamePad::new(0, 0, 0));
    }
    // Unpause frame: press START while pre-positioning stick/buttons if desired.
    seq.push(GamePad::new(START_BUTTON, action_pad.stick_x, action_pad.stick_y));
    // Frame 1 of live gameplay after unpause: exact buffered action input.
    seq.push(action_pad);
    seq
}

/// Roots of dy = n*vy - g*n*(n-1)/2 (movement precedes gravity).
/// After the first terminal-speed frame the descending inverse is linear.
fn air_times(vy: f32, g: f32, dy: f32) -> Vec<f32> {
    let b = vy + 0.5 * g;
    let disc = b * b - 2. * g * dy;
    if disc < 0. {
        return vec![];
    }
    let fall_limit = if g == 3.2 { 65. } else { 75. };
    let terminal = ((vy + fall_limit) / g).ceil().max(0.);
    let at_terminal = terminal * (vy - 0.5 * g * (terminal - 1.));
    let mut roots = Vec::new();
    for mut t in [(b - disc.sqrt()) / g, (b + disc.sqrt()) / g] {
        if t > terminal {
            t = terminal + (at_terminal - dy) / fall_limit;
        }
        if (0.5..=MAX_FRAMES as f32).contains(&t) && !roots.contains(&t) {
            roots.push(t)
        }
    }
    roots
}

/// Solve both axes in Mario's facing basis. Lateral stick adds up to 10u/f
/// directly; longitudinal stick changes speed by up to 1.5u/f each frame.
/// These are piecewise constant-drag proposals (the simulator handles crossings).
pub(super) fn drift(
    s: &St,
    target: Point,
    t: f32,
    fv: f32,
    long: bool,
    yaw: i16,
) -> Option<GamePad> {
    let (sy, cy) = (yaw as f32 * RAD).sin_cos();
    let [dx, _, dz] = sub(target, s.pos);
    let along = dx * sy + dz * cy;
    let side = (dx * cy - dz * sy) / (10. * t);
    let drag = -0.35 * fv.signum()
        + if fv < -16. {
            2.
        } else if fv > if long { 48. } else { 32. } {
            -1.
        } else {
            0.
        };
    let accel = (2. * (along - t * fv) / (t * (t + 1.)) - drag) / 1.5;
    let mag = side.hypot(accel);
    if mag > 1.15 {
        return None;
    }
    let rel = (yaw.wrapping_sub(s.cam_yaw) as f32) * RAD + side.atan2(accel);
    let stick = 64. * mag.min(1.).sqrt();
    Some(pad(A_BUTTON, stick * rel.sin(), -stick * rel.cos()))
}

fn kick_ready(s: &St) -> bool {
    s.action == AIR_HIT_WALL && s.action_timer < 2 && s.prev_action & ACT_FLAG_AIR != 0
}

/// A kick can gain height but still come up short on horizontal travel. A
/// dive on the following frame adds speed while preserving the kick's ascent.
/// Use the target's vertical interval to time the change from acceleration
/// to lateral correction, and remap the world stick through the live camera.
pub(super) fn dive_policies(s: &St, volume: &Volume, kind: BoundKind) -> Vec<(usize, PadPolicy)> {
    let kick = kick_ready(s);
    if (kick && matches!(kind, BoundKind::Arc))
        || (!kick
            && (matches!(kind, BoundKind::Wallkick) || !matches!(s.action, WALL_KICK_AIR | DIVE)))
    {
        return vec![];
    }
    let target = volume.center();
    let vy = if kick { 62. } else { s.vel[1] };
    let near_y = volume.project([target[0], s.pos[1], target[2]])[1];
    let bottom = volume.project([target[0], target[1] - 65536., target[2]])[1];
    let dy = near_y - s.pos[1];
    let roots = air_times(vy, 4., dy);
    let Some(exit) = air_times(vy, 4., bottom - s.pos[1]).pop() else {
        return vec![];
    };
    let enter = if dy > 0. {
        let Some(t) = roots.first() else {
            return vec![];
        };
        t.ceil() as usize
    } else {
        0
    };
    let limit = (exit.ceil() as usize + 2).clamp(2, 64);
    if s.hdist(volume.project(s.pos)) > 48. * limit as f32 + 100. {
        return vec![];
    }
    let yaw = if kick {
        s.yaw.wrapping_add(i16::MIN)
    } else {
        s.yaw
    };
    let [dx, _, dz] = sub(target, s.pos);
    let toward = angle(dx, dz).wrapping_sub(yaw) as f32 * RAD;
    let dive = if kick {
        Some(1)
    } else {
        (s.action != DIVE).then_some(0)
    };
    // Check the two integer frames around the continuous interval entry.
    [enter, enter.saturating_sub(1)]
        .into_iter()
        .enumerate()
        .filter_map(|(i, turn)| {
            if i != 0 && turn == enter {
                return None;
            }
            Some((
                limit,
                PadPolicy::new(move |traj, inputs| {
                    let st = traj.last().unwrap();
                    let n = inputs.len();
                    let heading = if n < turn.max(usize::from(kick)) {
                        yaw as f32 * RAD + toward.clamp(-0.6, 0.6)
                    } else {
                        let [x, _, z] = sub(target, st.pos);
                        let (sin, cos) = (st.yaw as f32 * RAD).sin_cos();
                        let lateral = x * cos - z * sin;
                        // Reserve stick for forward acceleration while correcting
                        // the lateral miss left by the wall or the incoming arc.
                        st.yaw as f32 * RAD + (lateral / 10.).clamp(-1., 1.).atan2(0.75)
                    };
                    let rel = heading - st.cam_yaw as f32 * RAD;
                    let button = (if n < turn || n == 0 && kick {
                        A_BUTTON
                    } else {
                        0
                    }) | if dive == Some(n) {
                        A_BUTTON | B_BUTTON
                    } else {
                        0
                    };
                    GamePad::new(
                        button,
                        (95. * rel.sin()).round() as i8,
                        (-95. * rel.cos()).round() as i8,
                    )
                }),
            ))
        })
        .collect()
}

/// Estimate the residual approach after contact from the carried world-space
/// slide vector. Heading penalizes a rollout that must turn before continuing.
pub(super) fn rollout_cost(st: &St, target: &Volume) -> f64 {
    let aim = target.project(st.pos);
    let [dx, _, dz] = sub(aim, st.pos);
    let distance = dx.hypot(dz);
    if distance <= 0.01 {
        return 0.;
    }
    let [vx, vz] = st.slide_vel;
    let forward = (dx * vx + dz * vz) / distance;
    let frames = ((dx * vx + dz * vz) / (vx * vx + vz * vz).max(1.)).clamp(0., 8.);
    let end = add(st.pos, [vx * frames, 0., vz * frames]);
    let (sin, cos) = (st.yaw as f32 * RAD).sin_cos();
    let heading = (dx * sin + dz * cos) / distance;
    let miss = frames_for(dist(end, target.project(end)));
    let braking = if forward < 0. {
        (-forward / 24.).min(2.)
    } else {
        0.
    };
    8. * miss / (8. + miss) + f64::from(1.5 * (1. - heading.clamp(-1., 1.)) + braking)
}

fn arc(
    s: &St,
    target: Point,
    vy: f32,
    fv: f32,
    long: bool,
    yaw: i16,
    first: u16,
) -> Vec<Vec<GamePad>> {
    air_times(vy, if long { 2. } else { 4. }, target[1] - s.pos[1])
        .into_iter()
        .filter_map(|t| {
            let p = drift(s, target, t, fv, long, yaw)?;
            let mut pads = vec![p; t.round().max(1.) as usize];
            pads[0].button = first;
            Some(pads)
        })
        .collect()
}

pub(crate) fn flight_pads(s: &St, target: Point) -> Vec<GamePad> {
    let mut model = water_air::Flyer::of(s);
    let mut predicted = s.clone();
    let mut pads = Vec::new();
    let mut best = (dist(s.pos, target), 0);
    for _ in 0..MAX_FRAMES {
        predicted.pos = model.pos;
        predicted.yaw = model.yaw;
        predicted.pitch = model.pitch;
        predicted.forward_vel = model.fv;
        predicted.angle_vel = [model.pitch_vel, model.yaw_vel, 0];
        let (cx, cy) = water_air::fly_pd(&predicted, target, false);
        let p = pad(0, cx, cy);
        // Quantize before evaluating the pitch/yaw response.
        let adjusted =
            |v: i8| (v as f32 - 6. * (v as f32).signum()) * ((v.unsigned_abs() >= 8) as u8 as f32);
        water_air::fly_step(&mut model, adjusted(p.stick_x), adjusted(p.stick_y));
        pads.push(p);
        let miss = dist(model.pos, target);
        if miss < best.0 {
            best = (miss, pads.len())
        }
        if miss < 1. || (best.1 > 0 && pads.len() > best.1 + 24) {
            break;
        }
    }
    pads.truncate(best.1);
    pads
}

fn turn_axis(mut delta: i32, x: bool, out: &mut Vec<GamePad>) {
    while delta.abs() >= 15 {
        let units = (delta as f32 / 10.).round().clamp(-64., 64.);
        out.push(if x {
            pad(0, -units, 0.)
        } else {
            pad(0, 0., -units)
        });
        delta -= units as i32 * 10;
    }
}

pub(crate) fn cannon_pads(s: &St, target: Point) -> Vec<Vec<GamePad>> {
    if s.action != ACT_IN_CANNON || s.action_state != 2 {
        return Vec::new();
    }
    let [x, dy, z] = sub(target, s.pos);
    let yaw = angle(x, z);
    let reachable_yaw = s.cannon_base_yaw.map_or(yaw, |base| {
        base.wrapping_add(yaw.wrapping_sub(base).clamp(-0x4000, 0x4000))
    });
    let wing = s.mario_flags & WING_CAP != 0;
    let mut aims = Vec::new();
    if reachable_yaw == yaw {
        for root in [cannon::Root::Low, cannon::Root::High] {
            if let Some(aim) = cannon::solve(x.hypot(z), dy, root) {
                aims.push(aim);
            }
        }
    }
    if wing {
        // At the apex n ≈ 100 sin(p). Solve the apex-height quadratic
        // 5000 sin²(p) + 170 sin(p) = dy, then steer the remaining flight.
        let sin = (2. * dy.max(0.)) / (170. + (170_f32.powi(2) + 20000. * dy.max(0.)).sqrt());
        let pitch = (sin.min(1.).asin() / RAD).round() as i32;
        aims.push((pitch.clamp(0, cannon::MAX_PITCH), f32::INFINITY));
    }
    let yaw = reachable_yaw;
    let mut plans = Vec::new();
    for (pitch, time) in aims {
        let mut pads = Vec::new();
        turn_axis(yaw.wrapping_sub(s.yaw) as i32, true, &mut pads);
        turn_axis(pitch - s.pitch as i32, false, &mut pads);
        pads.push(GamePad::new(A_BUTTON, 0, 0));
        let vy = 100. * cannon::sins(pitch);
        let apex = vy.floor() + 1.;
        let hybrid = wing && time > apex;
        let n = if hybrid { apex } else { time.round() };
        if n > MAX_FRAMES as f32 {
            continue;
        }
        pads.extend(std::iter::repeat_n(GamePad::new(0, 0, 0), n as usize));
        if hybrid {
            let (h, y) = cannon::at_frame(pitch, n);
            let mut flying = s.clone();
            flying.pos = add(
                s.pos,
                [
                    h * cannon::sins(yaw as i32),
                    y,
                    h * cannon::coss(yaw as i32),
                ],
            );
            flying.yaw = yaw;
            flying.pitch = 0;
            flying.angle_vel = [0; 3];
            flying.action = ACT_FLYING;
            flying.forward_vel = (100. * cannon::coss(pitch) - 0.05 * n).max(10.);
            pads.extend(flight_pads(&flying, target));
        }
        if !plans.contains(&pads) {
            plans.push(pads)
        }
    }
    plans
}

/// Horizontal cross-section of a triangle at one of Mario's wall probe heights.
fn wall_contacts(p: Point, w: &geo::Tri, r: f32) -> bool {
    let mut cut = None;
    for i in 0..3 {
        let a = w.v[i];
        let b = w.v[(i + 1) % 3];
        if (a[1] > p[1]) == (b[1] > p[1]) {
            continue;
        }
        let q = add(a, scale(sub(b, a), (p[1] - a[1]) / (b[1] - a[1])));
        if let Some(prev) = cut {
            let e = sub(q, prev);
            let t = (dot(sub(p, prev), e) / dot(e, e).max(0.0001)).clamp(0., 1.);
            return dist(p, add(prev, scale(e, t))) <= r;
        }
        cut = Some(q);
    }
    false
}

fn local(p: Point) -> Point {
    p.map(|v| ((v.trunc().rem_euclid(65536.) as u16) as i16) as f32)
}

/// Invert a constant-speed release at quarter q. Mario faces away from the
/// release ray. Every sampled position must clear both wall probe cylinders.
fn release_speed(from: Point, target: Point, yaw: i16, q: u32, walls: &[geo::Tri]) -> Option<f32> {
    let dir = [cannon::sins(yaw as i32), 0., cannon::coss(yaw as i32)];
    let delta = sub(target, from);
    let along = dot(delta, dir);
    if along >= 0. || (delta[0] * dir[2] - delta[2] * dir[0]).abs() > 50. {
        return None;
    }
    let speed = 4. * along / q as f32;
    for step in 1..=q {
        let p = local(add(from, scale(dir, speed * step as f32 / 4.)));
        if p[0].abs() >= 8192.
            || p[2].abs() >= 8192.
            || walls.iter().any(|w| {
                [30., 150.]
                    .iter()
                    .any(|&h| wall_contacts(add(p, [0., h, 0.]), w, 50.))
            })
        {
            return None;
        }
    }
    Some(speed)
}

pub(crate) fn blj_pads(s: &St, target: Point) -> Vec<Vec<GamePad>> {
    let geometry = super::Collision {
        walls: geo::static_walls(s.zone()).unwrap_or_default(),
        floors: geo::static_floors(s.zone()).unwrap_or_default(),
    };
    blj_with_collision(s, target, &geometry)
}

fn blj_with_collision(s: &St, target: Point, geometry: &super::Collision) -> Vec<Vec<GamePad>> {
    if !matches!(s.action, LONG_JUMP | LONG_LAND | CROUCH_SLIDE) || s.forward_vel >= -16. {
        return vec![];
    }
    let walls = &geometry.walls;
    let floors = &geometry.floors;
    let mut plans = Vec::new();
    for q in 1..=4 {
        let Some(speed) = release_speed(s.pos, target, s.yaw, q, walls) else {
            continue;
        };
        // In a two-frame re-jump cycle with full backwards stick and negative fv,
        // air update adds 0.35 - 1.5 + 2 = 0.85 per frame. Invert the geometric
        // recurrence v' = 1.5*v + 1.7 to pick the nearest release press.
        let ratio = (speed + 3.4) / (s.forward_vel + 3.4);
        if !(0.8..=1.5f32.powi(28)).contains(&ratio) {
            continue;
        }
        let presses = (ratio.ln() / 1.5f32.ln()).round().max(0.) as usize;
        // Rounding the inverse to whole presses changes each sample position.
        // Check clearance again at the attainable speed, including PU floors.
        let actual = (s.forward_vel + 3.4) * 1.5_f32.powi(presses as i32) - 3.4;
        let dir = [cannon::sins(s.yaw as i32), 0., cannon::coss(s.yaw as i32)];
        let end = add(s.pos, scale(dir, actual * q as f32 / 4.));
        if release_speed(s.pos, end, s.yaw, q, walls).is_none()
            || (!floors.is_empty() && {
                (1..=q).any(|step| {
                    let [x, y, z] = local(add(s.pos, scale(dir, actual * step as f32 / 4.)));
                    geo::floor_below(floors, x, z, y + 78.).is_none()
                })
            })
        {
            continue;
        }
        let (sx, sy) = crate::moves::stick_dir(s, s.yaw as f32 * RAD + std::f32::consts::PI);
        let mut pads = Vec::new();
        if s.action == LONG_JUMP {
            pads.push(GamePad::new(Z_TRIG, sx, sy))
        }
        for _ in 0..presses {
            pads.push(GamePad::new(Z_TRIG | A_BUTTON, sx, sy));
            pads.push(GamePad::new(Z_TRIG, sx, sy));
        }
        pads.push(GamePad::new(0, sx, sy));
        if !plans.contains(&pads) {
            plans.push(pads)
        }
    }
    plans
}

/// Reflect the outgoing ray in the wall plane to recover the incoming heading.
/// Only seed a kick when its quarter-step reaches the finite face at kick speed.
fn wall_preimages(s: &St, target: Point, walls: &[geo::Tri]) -> Vec<Vec<GamePad>> {
    let mut candidates = Vec::new();
    for w in walls.iter() {
        let n = [w.n[0], 0., w.n[2]];
        let nn = dot(n, n);
        if nn < 0.9 {
            continue;
        }
        let wall = add(w.v[0], scale(n, 50. / nn.sqrt()));
        let mirror = sub(target, scale(n, 2. * dot(sub(target, wall), n) / nn));
        let ray = sub(mirror, s.pos);
        let denom = dot(ray, n);
        if denom >= -0.01 {
            continue;
        }
        let t = dot(sub(wall, s.pos), n) / denom;
        if !(0.0..1.).contains(&t) {
            continue;
        }
        let mut hit = add(s.pos, scale(ray, t));
        let d = s.hdist(hit);
        let speed = s.forward_vel;
        if speed <= 16. || d > speed * 16. {
            continue;
        }
        let q = (4. * d / speed).ceil().max(1.) as usize;
        let dt = q as f32 / 4.;
        let g = if s.action == LONG_JUMP { 2. } else { 4. };
        hit[1] = s.pos[1] + dt * s.vel[1] - 0.5 * g * dt * (dt - 1.);
        if !wall_contacts(add(hit, [0., 150., 0.]), w, 51.) {
            continue;
        }
        let incoming = angle(ray[0], ray[2]);
        if incoming.wrapping_sub(s.yaw).unsigned_abs() > 0x1000
            || -denom / (ray[0].hypot(ray[2]) * nn.sqrt()) < 0.71
        {
            continue;
        }
        let mut launch = s.clone();
        launch.pos = hit;
        let outgoing = angle(target[0] - hit[0], target[2] - hit[2]);
        for kick in arc(
            &launch,
            target,
            62.,
            speed.max(24.),
            false,
            outgoing,
            A_BUTTON,
        ) {
            let (x, y) = crate::moves::stick_dir(s, incoming as f32 * RAD);
            let mut pads = vec![GamePad::new(0, x, y); q.div_ceil(4)];
            pads.extend(kick);
            candidates.push(pads);
        }
    }
    candidates.sort_by_key(Vec::len);
    candidates.truncate(2);
    candidates
}

/// Reverse the engine's wall displacement along the horizontal normal. At
/// contact the wall offset is r; all pre-push offsets in [-r,r] map there.
/// Apply this twice in reverse order for a seam between two nonparallel faces.
fn wall_inputs(after: Point, wall: &geo::Tri) -> Vec<Point> {
    let normal = [wall.n[0], 0., wall.n[2]];
    let norm2 = dot(normal, normal);
    if norm2 < 0.98 || !wall_contacts(add(local(after), [0., 150., 0.]), wall, 52.) {
        return Vec::new();
    }
    let offset = dot(sub(add(local(after), [0., 150., 0.]), wall.v[0]), wall.n);
    if (offset - 50.).abs() > 2. {
        return Vec::new();
    }
    [5., 35., 75.]
        .map(|depth| sub(after, scale(normal, depth / norm2)))
        .to_vec()
}

fn corner_preimages(s: &St, target: Point, walls: &[geo::Tri]) -> Vec<Vec<GamePad>> {
    let mut plans = Vec::new();
    for (i, last) in walls.iter().enumerate() {
        for intermediate in wall_inputs(target, last) {
            for first in walls[..i].iter().chain(&walls[i + 1..]) {
                if dot(first.n, last.n).abs() > 0.95 {
                    continue;
                }
                for before in wall_inputs(intermediate, first) {
                    for q in 1..=4 {
                        // The air stick updates once before all four quarter steps.
                        // Stretch this quarter endpoint into its equivalent one-frame velocity.
                        let frame_end = add(s.pos, scale(sub(before, s.pos), 4. / q as f32));
                        if (frame_end[1] - s.pos[1] - s.vel[1]).abs() > 8. {
                            continue;
                        }
                        if let Some(pad) = drift(
                            s,
                            frame_end,
                            1.,
                            s.forward_vel,
                            s.action == LONG_JUMP,
                            s.yaw,
                        ) {
                            let candidate = vec![pad];
                            if !plans.contains(&candidate) {
                                plans.push(candidate)
                            }
                        }
                    }
                }
            }
        }
    }
    plans
}

/// Invert the constant-grade braking leg. C-up keeps the braking action on
/// a slippery downslope while the downhill acceleration builds hyperspeed.
fn slope_release(s: &St, target: Point) -> Option<Vec<GamePad>> {
    let n = s.floor_normal;
    let (sx, cz) = (cannon::sins(s.yaw as i32), cannon::coss(s.yaw as i32));
    let delta = sub(target, s.pos);
    let signed = delta[0] * sx + delta[2] * cz;
    let fv = s.forward_vel;
    if signed * fv <= 0. || (delta[0] * cz - delta[2] * sx).abs() > 100. {
        return None;
    }
    let hyper = matches!(s.action, 0x04000440 | CROUCH_SLIDE | 0x04000445)
        && fv.abs() >= 100.
        && n[1] < 0.85;
    if !crate::moves::slide::brake_state(s) && !hyper {
        return None;
    }
    let (slope, brake) = match s.floor_type {
        0x15 | 0x37 | 0x7a => (0., 6.),
        0x14 | 0x2a | 0x35 | 0x79 => (2.7, 1.4),
        0x13 | 0x2e | 0x36 | 0x73..=0x75 | 0x78 => (5.3, 0.4),
        _ if crate::moves::slide::slide_zone(s.zone()) => (5.3, 0.4),
        _ => (1.7, 4.),
    };
    let downhill = if n[0] * sx + n[2] * cz > 0. { 1. } else { -1. };
    let accel = downhill * n[0].hypot(n[2]) * slope * fv.signum() - brake;
    let b = fv.abs() + accel * 0.5;
    let disc = b * b + 2. * accel * signed.abs();
    if disc < 0. {
        return None;
    }
    let frames = (2. * signed.abs() / (b + disc.sqrt())).round();
    if !(1.0..=240.0).contains(&frames) {
        return None;
    }
    let mut pads = vec![GamePad::new(obrrt_core::buttons::U_CBUTTONS, 0, 0); frames as usize];
    if s.action == CROUCH_SLIDE {
        pads[0].button |= Z_TRIG;
    }
    pads.push(GamePad::new(A_BUTTON | B_BUTTON, 0, 0));
    Some(pads)
}

pub(super) const DIVE_SLIDE: u32 = 0x0088_0456;
const STOMACH_SLIDE: u32 = 0x008c_0453;
const LEDGE_GRAB: u32 = 0x0800_034b;
pub(super) const WALKING: u32 = 0x0400_0440;
pub(super) const FREEFALL: u32 = 0x0100_088c;
pub(super) const ROLLOUT: u32 = 0x0100_08a6;
const BURNING_JUMP: u32 = 0x0102_08b4;
const BURNING_GROUND: u32 = 0x0002_0449;

fn protected_motion(s: &St) -> bool {
    s.action_has(obrrt_core::layout::ACT_FLAG_RIDING_SHELL)
        || matches!(s.action, BURNING_JUMP | 0x0102_08b5 | BURNING_GROUND)
}

/// A slide may last only one update between ledges. Drive B from the
/// observed action and release it between presses, even after an air dive.
pub(crate) fn climb_policy(target: Point, buttons: obrrt_core::ButtonConstraints) -> PadPolicy {
    PadPolicy::new(move |states, inputs| {
        let s = states.last().unwrap();
        let rising = target[1] > s.pos[1] + 8.;
        let ready = inputs.last().map_or(s.prev_button, |p| p.button) & B_BUTTON == 0;
        if s.action_has(obrrt_core::layout::ACT_FLAG_RIDING_SHELL) {
            let (x, y) = super::edge::shell_stick(s, target);
            return buttons.apply(GamePad::new(0, x, y));
        }
        // Swimming uses body-relative yaw and pitch. B gives a sustained
        // forward stroke. Release it during the punch to re-arm at idle.
        if let Some(p) = water_air::swim_pad(water_air::Swim::Tas, s, target, inputs.len()) {
            if !s.holding && s.pos[1] > water_air::surface(s) + 1. && rising {
                let (x, y) = crate::moves::camera_stick(s, target);
                return buttons.apply(GamePad::new(Z_TRIG | U_CBUTTONS, x, y));
            }
            let punch = ready && !s.holding && s.action != 0x3000_24e1;
            let y = if rising && s.pos[1] >= water_air::surface(s) - 1. {
                0
            } else {
                p.stick_y
            };
            return buttons.apply(GamePad::new(if punch { B_BUTTON } else { 0 }, p.stick_x, y));
        }
        // On a shallow step, C-up brakes the crouch slide. Punch out of
        // braking, then coast instead of diving off the steep ramp.
        if rising && water_air::swimming(&states[0]) && !s.holding {
            let b = match s.action {
                CROUCH_SLIDE if s.forward_vel > 32. => Some(U_CBUTTONS),
                crate::extra::tech::hyperbuild::ACT_BRAKING => Some(B_BUTTON),
                WALKING if s.floor_normal[1] < 0.7 => Some(0),
                _ => None,
            };
            if let Some(b) = b {
                return buttons.apply(GamePad::new(b, 0, 0));
            }
        }
        let attack = !s.holding && ready && match s.action {
            DIVE_SLIDE | STOMACH_SLIDE => true,
            CROUCH_SLIDE => s.forward_vel >= 10.,
            WALKING => {
                // Leave room for a full dive (11 updates) and the rising
                // half of a rollout (8). Run the long approach first.
                // Full forward air control adds 1.5 - 1.35 per update
                // at running speed. Center the half-wall-radius allowance.
                let reach = 19. * (s.forward_vel + 15.).min(48.) + 0.15 * 190. + 25.;
                s.forward_vel >= 29. && if rising {
                    s.hdist(target) <= reach
                } else {
                    s.hdist(target) > 320.
                }
            }
            FREEFALL => {
                // Directly under a pole target, use the dive impulse to
                // change a stationary fall into a fast grab.
                let under_pole = s.forward_vel == 0. && target[1] - s.pos[1] > 100.
                    && states[0].objects().iter().any(|o| {
                        o.bhv_name() == "bhvPoleGrabbing" && s.hdist(o.pos) < 48.
                    });
                s.vel[1] <= 0. && (s.hdist(target) > 48. || under_pole)
            }
            _ => false,
        };
        let (x, y) = if s.action == LEDGE_GRAB {
            // Stick toward the wall through the ten-frame slow-climb lockout.
            crate::moves::stick_dir(s, s.yaw as f32 * RAD)
        } else if s.action_has(obrrt_core::layout::ACT_FLAG_ON_POLE) && rising {
            (0, if inputs.len() % 4 == 3 { 0 } else { 127 })
        } else {
            crate::moves::camera_stick(s, target)
        };
        buttons.apply(GamePad::new(if attack { B_BUTTON } else { 0 }, x, y))
    })
}

/// On a descending rollout, solve for lateral motion to an enemy's top.
/// Retain the ordinary direct policy as an alternative for moving enemies.
pub(super) fn bounce_policy(
    start: &St,
    target: Point,
    buttons: obrrt_core::ButtonConstraints,
) -> Option<PadPolicy> {
    // A fast rollout landing gives enough speed for an immediate dive.
    // Brake in the air to meet the approaching Spindrift on descent.
    if start.action == 0x0c00_0232
        && start.forward_vel > 40.
        && !start.holding
        && target[1] - start.pos[1] > 800.
        && let Some(actor) = start.objects().iter().find(|o| {
            o.bhv_name() == "bhvSpindrift"
                && (o.pos[1] - start.pos[1]).abs() < 50.
                && (900. ..1150.).contains(&start.hdist(o.pos))
        })
    {
        let id = actor.id;
        // Bias toward the launch lane to preserve forward speed in the twirl.
        let mut exit = target;
        let side = if (target[0] - start.pos[0]).abs() > (target[2] - start.pos[2]).abs() {
            2
        } else {
            0
        };
        exit[side] += (start.pos[side] - target[side]).clamp(-75., 75.);
        return Some(PadPolicy::new(move |states, _| {
            let s = states.last().unwrap();
            let aiming = s
                .objects()
                .iter()
                .find(|o| o.id == id)
                .map_or(target, |o| o.pos);
            let attack = matches!(s.action, WALKING | DIVE_SLIDE) && s.prev_button & B_BUTTON == 0;
            let (x, y) = if s.action == DIVE && s.forward_vel > 35. {
                crate::moves::stick_dir(s, s.yaw as f32 * RAD + std::f32::consts::PI)
            } else {
                crate::moves::camera_stick(
                    s,
                    if s.pos[1] > states[0].pos[1] + 140. {
                        exit
                    } else {
                        aiming
                    },
                )
            };
            buttons.apply(GamePad::new(if attack { B_BUTTON } else { 0 }, x, y))
        }));
    }
    if start.action != ROLLOUT || start.holding || target[1] < start.pos[1] + 100. {
        return None;
    }
    let (contact, time, twirl) = start
        .objects()
        .iter()
        .filter(|o| o.intangible_timer == 0 && start.hdist(o.pos) <= 450.)
        .filter_map(|o| {
            let height = match o.bhv_name() {
                "bhvGoomba" => 50.,
                "bhvSkeeter" => 100.,
                "bhvSpindrift" => 80.,
                "bhvBoo" => 60.,
                _ => return None,
            };
            let top = add(o.pos, [0., height, 0.]);
            let t = *air_times(start.vel[1], 4., top[1] - start.pos[1]).last()?;
            (t <= 15. && start.hdist(top) <= t * (start.forward_vel.abs() + 10.) + 100.)
                .then_some((top, t, o.bhv_name() == "bhvSpindrift"))
        })
        .min_by(|a, b| start.hdist(a.0).total_cmp(&start.hdist(b.0)))?;
    let exit = climb_policy(target, buttons);
    Some(PadPolicy::new(move |states, pads| {
        let s = states.last().unwrap();
        // A rising enemy beside Mario can also cause airborne knockback.
        // Steer into the body until the action changes.
        if states[0].vel[1] > 0.
            && contact[1] > states[0].pos[1] + 20.
            && s.action == ROLLOUT
            && s.vel[1] > 0.
        {
            let (x, y) = crate::moves::camera_stick(s, contact);
            return buttons.apply(GamePad::new(0, x, y));
        }
        if !twirl
            && s.action == ROLLOUT
            && s.vel[1] > 0.
            && s.forward_vel > 45.
            && s.hdist(target) < 240.
        {
            let yaw = s.yaw as f32 * RAD;
            let [x, _, z] = sub(target, s.pos);
            let side = (x * yaw.cos() - z * yaw.sin()).signum();
            let (x, y) = crate::moves::stick_dir(s, yaw + side * 1.6);
            return buttons.apply(GamePad::new(0, x, y));
        }
        if pads.len() as f32 > time
            || s.action != ROLLOUT
            || states.windows(2).any(|w| w[1].vel[1] > w[0].vel[1] + 5.)
        {
            return exit.pad(states, pads);
        }
        let n = (time - pads.len() as f32).max(1.);
        // A regular stomp only buys eight updates to the apex. Preserve
        // speed when braking into the enemy would strand us at the wall.
        if !twirl && s.hdist(target) > (n + 8.) * (s.forward_vel - 5.) {
            return exit.pad(states, pads);
        }
        let yaw = s.yaw as f32 * RAD;
        let (sin, cos) = yaw.sin_cos();
        let [dx, _, dz] = sub(contact, s.pos);
        let side = (dx * cos - dz * sin) / (10. * n);
        let ahead = (dx * sin + dz * cos) - s.forward_vel * n;
        let longitudinal = (ahead / (n * n)).clamp(-0.6, 1.);
        let (x, y) = crate::moves::stick_dir(s, yaw + side.atan2(longitudinal));
        let pad = GamePad::new(0, x, y);
        buttons.apply(pad)
    }))
}

const SLIDE_KICK: u32 = 0x0180_08aa;
const SLIDE_KICK_SLIDE: u32 = 0x0080_045a;

/// After the first kick rebound, brake to keep enough runway for a
/// second launch. Turn away from the landing first, then arc back to
/// reach dive speed. Reverse lateral pressure at the enemy contact.
pub(super) fn rebound(
    start: &St,
    target: Point,
    buttons: obrrt_core::ButtonConstraints,
) -> Option<PadPolicy> {
    if start.action != SLIDE_KICK
        || start.vel[1] <= 0.
        || start.holding
        || target[1] - start.pos[1] < 200.
        || !start.objects().iter().any(|o| {
            o.bhv_name() == "bhvSkeeter" && o.intangible_timer == 0 && start.hdist(o.pos) < 1500.
        })
    {
        return None;
    }
    let [dx, _, dz] = sub(target, start.pos);
    let side = if angle(dx, dz).wrapping_sub(start.yaw) < 0 {
        1i16
    } else {
        -1
    };
    let base = climb_policy(target, buttons);
    Some(PadPolicy::new(move |states, inputs| {
        let s = states.last().unwrap();
        let steer = |yaw| {
            let (x, y) = crate::moves::stick_dir(s, yaw);
            buttons.apply(GamePad::new(0, x, y))
        };
        let yaw = s.yaw as f32 * RAD;
        // Keep the kick heading as a fixed basis through the dive.
        // Reverse pressure early enough to clear the corner pickup.
        let approach = states[0].yaw as f32 * RAD;
        let aim = |offset: f32, b| {
            let rel = approach - offset * side as f32 - s.cam_yaw as f32 * RAD;
            buttons.apply(GamePad::new(
                b,
                (128. * rel.sin()).round() as i8,
                (-128. * rel.cos()).round() as i8,
            ))
        };
        match s.action {
            SLIDE_KICK | SLIDE_KICK_SLIDE => steer(yaw + std::f32::consts::PI),
            WALKING if (28.6..29.).contains(&s.forward_vel) => aim(0.813, 0),
            WALKING if s.forward_vel < 29. && s.hdist(target) < 1600. => {
                let [dx, _, dz] = sub(target, s.pos);
                let desired = if s.forward_vel < 17. {
                    states[0].yaw.wrapping_add(side * 16384)
                } else {
                    angle(dx, dz)
                };
                let turn = desired.wrapping_sub(s.yaw).clamp(-4096, 4096);
                steer(s.yaw.wrapping_add(turn) as f32 * RAD)
            }
            WALKING if s.forward_vel >= 29. && s.prev_button & B_BUTTON == 0 => {
                aim(std::f32::consts::FRAC_PI_2, B_BUTTON)
            }
            DIVE => aim(std::f32::consts::FRAC_PI_2, 0),
            DIVE_SLIDE => aim(std::f32::consts::FRAC_PI_2, B_BUTTON),
            ROLLOUT => {
                let bounced = states
                    .windows(2)
                    .any(|w| w[0].action == ROLLOUT && w[1].vel[1] > w[0].vel[1] + 5.);
                aim(
                    if bounced || s.vel[1] <= -22. {
                        -0.56
                    } else {
                        3.451
                    },
                    0,
                )
            }
            _ => base.pad(states, inputs),
        }
    }))
}

/// Launch near the farthest point from which the kick can still clear
/// the gap. On a drop the kick keeps vy=12 initially, losing 2 per tick.
/// Do not substitute B for A on SLIDE_KICK_SLIDE (A-only rollout).
pub(crate) fn kick_policy(target: Point, buttons: obrrt_core::ButtonConstraints) -> PadPolicy {
    PadPolicy::new(move |states, pads| {
        let s = states.last().unwrap();
        let prev = pads.last().map_or(s.prev_button, |p| p.button);
        let speed = s.forward_vel;
        let drop = (s.pos[1] - target[1]).max(0.);
        // Solve -drop = 12t - t(t-1), including one crouch step.
        let ticks = 6.5 + (42.25 + drop).sqrt();
        let reach = speed + ticks * speed.max(32.) + 0.075 * ticks * (ticks + 1.);
        // A long drop needs a running dive and rollout before crouching.
        // Align to the runway first, then budget 11 dive and 16 rollout ticks.
        let [dx, _, dz] = sub(target, states[0].pos);
        let axis = if dx.abs() > dz.abs() { 0 } else { 2 };
        let delta = target[axis] - s.pos[axis];
        if dx.abs().min(dz.abs()) < 300.
            && states[0].hdist(target) > 2300.
            && !s.holding
            && !protected_motion(s)
            && (delta.abs() > 1650. || s.action == SLIDE_KICK && s.pos[1] > s.floor_y)
        {
            let mut dir = [0.; 3];
            dir[axis] = delta.signum();
            let (x, y, _) = exact_stick_for_yaw(angle(dir[0], dir[2]), s.cam_yaw, 31.);
            let launch = 27. * (speed + 15.).min(48.) + 0.075 * 27. * 28.;
            let kick = 49. * ticks + 0.075 * ticks * (ticks + 1.);
            let attack = s.action == DIVE_SLIDE
                || (s.action == WALKING && speed >= 29. && delta.abs() < launch + kick + 160.);
            return buttons.apply(GamePad::new(if attack { B_BUTTON } else { 0 }, x, y));
        }
        let b = match s.action {
            CROUCH_SLIDE if speed >= 10. && prev & B_BUTTON == 0 => B_BUTTON,
            WALKING | 0x0c00_0232
                if speed >= 12.
                    && prev & Z_TRIG == 0
                    && (drop == 0. || s.hdist(target) <= reach + 50.) =>
            {
                Z_TRIG
            }
            _ => 0,
        };
        let (x, y) = crate::moves::camera_stick(s, target);
        buttons.apply(GamePad::new(
            if s.holding || protected_motion(s) {
                0
            } else {
                b
            },
            x,
            y,
        ))
    })
}

/// Keep the object by default. A second candidate aligns its observed
/// horizontal offset with the requested release point before throwing.
fn carry_plans(s: &St, target: Point, buttons: obrrt_core::ButtonConstraints) -> Vec<Vec<GamePad>> {
    let approach = |point| {
        let (x, y) = crate::moves::camera_stick(s, point);
        let n = (s.hdist(point) / s.forward_vel.clamp(8., 16.)).ceil().clamp(1., 60.) as usize;
        vec![buttons.apply(GamePad::new(0, x, y)); n]
    };
    let mut plans = vec![approach(target)];
    let offset = sub(s.holp, s.pos);
    // HOLP may still belong to a previous grab or a distant clone.
    if buttons.forbid & B_BUTTON == 0 && dot(offset, offset) <= 200. * 200. {
        let point = sub(target, offset);
        if s.hdist(point) <= 60. * s.forward_vel.clamp(8., 16.) {
            let mut release = approach(point);
            release.push(buttons.apply(GamePad::new(B_BUTTON, 0, 0)));
            plans.push(release);
        }
    }
    plans
}

/// In ABC mode, seed dives, rollouts and surface redirects instead of
/// predicting jump impulses that the final input mask would remove.
pub(super) fn arc_without_a(
    s: &St, target: Point, buttons: obrrt_core::ButtonConstraints,
) -> Vec<Vec<GamePad>> {
    const LAVA_BOOST: u32 = 0x0102_08B7;
    let [dx, _, dz] = sub(target, s.pos);
    let yaw = if dx == 0. && dz == 0. { s.yaw as f32 * RAD } else { dx.atan2(dz) };
    let (x, y) = crate::moves::stick_dir(s, yaw);
    let push = GamePad::new(0, x, y);
    let fv = s.forward_vel;
    let mut plans = Vec::new();
    if s.holding {
        return carry_plans(s, target, buttons);
    }
    let can_dive = buttons.forbid & B_BUTTON == 0 && !protected_motion(s);
    let mut flight = |vy, speed, gravity, first, runup| {
        let times = air_times(vy, gravity, target[1] - s.pos[1]);
        // A target above the apex can still benefit from a partial approach.
        let apex = (vy / gravity).ceil().clamp(1., 60.);
        for t in times.iter().copied().chain(times.is_empty().then_some(apex)) {
            let aim = drift(s, target, t, speed, s.action == LONG_JUMP, s.yaw).unwrap_or(push);
            let mut pads = vec![push; runup];
            pads.push(GamePad::new(first, x, y));
            pads.resize(runup + t.round().max(1.) as usize, GamePad::new(0, aim.stick_x, aim.stick_y));
            plans.push(pads);
        }
    };
    if s.action == LEDGE_GRAB || s.action_has(obrrt_core::layout::ACT_FLAG_ON_POLE) {
        let policy = climb_policy(target, buttons);
        let mut pads = Vec::new();
        for _ in 0..12 {
            pads.push(policy.pad(std::slice::from_ref(s), &pads));
        }
        return vec![pads];
    }
    if s.action_has(ACT_FLAG_AIR) {
        let lava = s.action == LAVA_BOOST;
        let gravity = match s.action {
            LAVA_BOOST => 3.2,
            LONG_JUMP => 2.,
            _ => 4.,
        };
        flight(s.vel[1], fv, gravity, 0, 0);
        if can_dive && !lava && s.action != DIVE {
            flight(s.vel[1], (fv + 15.).min(48.), 4., B_BUTTON, 0);
        }
    } else {
        if can_dive {
            if matches!(s.action, DIVE_SLIDE | STOMACH_SLIDE) {
                let release = usize::from(s.prev_button & B_BUTTON != 0);
                flight(30., fv, 4., B_BUTTON, release);
            } else if s.action == CROUCH_SLIDE && fv >= 10. {
                flight(12., fv.max(32.), 2., B_BUTTON, 0);
            } else {
                // Ground dive needs >=29 speed and stick magnitude >48.
                // A short acceleration prefix lets slower entries build speed.
                let runup = ((29. - fv) / 1.1).ceil().clamp(0., 32.) as usize;
                flight(20., (fv.max(29.) + 15.).min(48.), 4., B_BUTTON, runup);
            }
        }
        if buttons.forbid & Z_TRIG == 0 && !protected_motion(s) {
            let n = (s.hdist(target) / fv.abs().max(12.)).ceil().clamp(2., 60.) as usize;
            let mut slide = vec![push; n];
            slide[0].button = Z_TRIG;
            if s.floor_normal[1] > 0. && s.floor_normal[1] < 0.99 {
                // Start downhill to gain speed, then redirect toward the target.
                let [nx, _, nz] = s.floor_normal;
                (slide[0].stick_x, slide[0].stick_y) = crate::moves::stick_dir(s, nx.atan2(nz));
            }
            plans.push(slide);
            if can_dive && fv >= 10. && s.action != CROUCH_SLIDE {
                let mut kick = vec![push; n.max(7)];
                kick[0].button = Z_TRIG;
                kick[1].button = B_BUTTON;
                plans.push(kick);
            }
        }
    }
    if s.action == FREEFALL && s.hdist(target) < 80. && target[1] < s.pos[1]
        && buttons.forbid & Z_TRIG == 0
    {
        plans.push(vec![GamePad::new(Z_TRIG, 0, 0), push]);
    }
    if s.action == WALKING && can_dive && fv < 29. && s.hdist(target) <= 160. {
        // Short-range punch/grab before acceleration turns B into a dive.
        plans.push(vec![GamePad::new(B_BUTTON, x, y), push]);
    }
    // Walking off an edge remains available even with B and Z forbidden.
    plans.push(vec![push; (s.hdist(target) / 24.).ceil().clamp(1., 60.) as usize]);
    for p in plans.iter_mut().flatten() {
        *p = buttons.apply(*p);
    }
    plans
}

pub(super) fn constrained(s: &St, target: Point, geometry: &super::Collision, kind: BoundKind,
    buttons: obrrt_core::ButtonConstraints) -> Vec<Vec<GamePad>> {
    if buttons.forbid & A_BUTTON != 0 {
        if s.action == ACT_IN_CANNON || matches!(kind, BoundKind::Cannon | BoundKind::Wallkick) {
            return vec![];
        }
        if s.action != ACT_FLYING {
            return arc_without_a(s, target, buttons);
        }
    }
    let mut plans = solve(s, target, geometry, kind);
    for p in plans.iter_mut().flatten() { *p = buttons.apply(*p); }
    plans
}

pub(super) fn solve(
    s: &St,
    target: Point,
    geometry: &super::Collision,
    kind: BoundKind,
) -> Vec<Vec<GamePad>> {
    if s.action == ACT_IN_CANNON {
        return if matches!(kind, BoundKind::InverseGoTo | BoundKind::Cannon) {
            cannon_pads(s, target)
        } else {
            vec![]
        };
    }
    if s.action == ACT_FLYING {
        return if matches!(kind, BoundKind::InverseGoTo) {
            vec![flight_pads(s, target)]
        } else {
            vec![]
        };
    }
    let goto = matches!(kind, BoundKind::InverseGoTo);
    let wall = goto || matches!(kind, BoundKind::Wallkick);
    let ballistic = goto || matches!(kind, BoundKind::Arc);
    let mut out = if goto {
        blj_with_collision(s, target, geometry)
    } else {
        vec![]
    };
    let fv = s.forward_vel;
    if kick_ready(s) && wall {
        out.extend(arc(
            s,
            target,
            62.,
            fv.max(24.),
            false,
            s.yaw.wrapping_add(i16::MIN),
            A_BUTTON,
        ));
    } else if s.action_has(ACT_FLAG_AIR) {
        if ballistic && s.action != AIR_HIT_WALL {
            out.extend(arc(
                s,
                target,
                s.vel[1],
                fv,
                s.action == LONG_JUMP,
                s.yaw,
                A_BUTTON,
            ));
            if s.action != DIVE {
                out.extend(arc(
                    s,
                    target,
                    s.vel[1],
                    (fv + 15.).min(48.),
                    false,
                    s.yaw,
                    if goto { B_BUTTON } else { A_BUTTON | B_BUTTON },
                ));
            }
        }
        if wall {
            out.extend(wall_preimages(s, target, &geometry.walls));
        }
        if goto {
            out.extend(corner_preimages(s, target, &geometry.walls));
        }
    } else if ballistic {
        if goto {
            out.extend(slope_release(s, target));
        }
        let landing = if matches!(s.action, DOUBLE_LAND | 0x04000470 | 0x04000471) {
            s.action
        } else if s.action_timer < 5 {
            s.prev_action
        } else {
            s.action
        };
        let (vy, v) = match landing {
            DOUBLE_LAND if s.mario_flags & WING_CAP != 0 => (82., fv),
            DOUBLE_LAND if fv > 20. => (69., fv * 0.8),
            0x04000470 | 0x04000471 => (52. + fv * 0.25, fv * 0.8),
            _ => (42. + fv * 0.25, fv * 0.8),
        };
        out.extend(arc(s, target, vy, v, false, s.yaw, A_BUTTON));
        if fv > 10. {
            for mut jump in arc(
                s,
                target,
                30.,
                (fv * 1.5).min(48.),
                true,
                s.yaw,
                A_BUTTON | Z_TRIG,
            ) {
                if !matches!(s.action, LONG_LAND | CROUCH_SLIDE) {
                    jump.insert(0, GamePad::new(Z_TRIG, 0, 0));
                }
                out.push(jump);
            }
        }
        if goto && fv.abs() > 40. && s.floor_normal[1] > 0.01 && s.floor_normal[1] < 0.99 {
            let n = (s.hdist(target) / fv.abs()).ceil().clamp(1., 60.) as usize;
            if let Some(p) = slope::surf(s, target, 0)
                .or_else(|| slope::slope_dive(s, target, 0))
                .or_else(|| slope::steep_jump(s, target, 0))
            {
                let (x, y) = crate::moves::camera_stick(s, target);
                let mut slides = vec![GamePad::new(0, x, y); n];
                slides[0] = p;
                out.push(slides);
            }
        }
    }
    out
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn water_stroke_rearms_and_respects_masks() {
        let target = [0., 100., 400.];
        let mask = obrrt_core::ButtonConstraints::new(A_BUTTON, R_TRIG).unwrap();
        let policy = climb_policy(target, mask);
        let mut s = St { action: 0x3800_22c0, water_level: 80, ..Default::default() };
        let stroke = policy.pad(std::slice::from_ref(&s), &[]);
        assert_eq!(stroke.button, B_BUTTON | R_TRIG);
        s.action = 0x3000_24e1;
        assert_eq!(policy.pad(std::slice::from_ref(&s), &[stroke]).button, R_TRIG);
        s.pos[1] = 20.;
        assert_eq!(policy.pad(std::slice::from_ref(&s), &[]).button, R_TRIG | Z_TRIG | U_CBUTTONS);
        let mask = obrrt_core::ButtonConstraints::new(A_BUTTON | B_BUTTON | Z_TRIG | U_CBUTTONS, 0).unwrap();
        assert_eq!(climb_policy(target, mask).pad(&[s], &[]).button, 0);
    }

    #[test]
    fn no_a_carry_keeps_hold_or_aligns_holp_before_release() {
        let mask = obrrt_core::ButtonConstraints::new(A_BUTTON, R_TRIG).unwrap();
        let mut s = St { holding: true, holp: [40., 60., 0.], forward_vel: 16., ..Default::default() };
        let target = [200., 60., 0.];
        let plans = arc_without_a(&s, target, mask);
        assert!(plans[0].iter().all(|p| p.button == R_TRIG));
        for p in &plans[1] {
            assert_eq!(p.button & A_BUTTON, 0);
            if p.button & B_BUTTON != 0 {
                assert_eq!(s.holp, target);
            } else {
                assert!(p.stick_x > 0);
                s.holp[0] += 16.;
            }
        }
        assert_eq!(plans[1].last().unwrap().button, B_BUTTON | R_TRIG);
        s.holp[0] = 5000.;
        assert_eq!(arc_without_a(&s, target, mask).len(), 1);
    }

    #[test]
    fn no_a_action_edges_and_protected_motion() {
        let mask = obrrt_core::ButtonConstraints::new(A_BUTTON, 0).unwrap();
        let target = [120., 64., 0.];
        let mut s = St { action: DIVE_SLIDE, prev_button: B_BUTTON, forward_vel: 22., ..Default::default() };
        let policy = climb_policy(target, mask);
        let pad = |s: &St| policy.pad(std::slice::from_ref(s), &[]);
        assert_eq!(pad(&s).button, 0);
        let rolls = arc_without_a(&s, target, mask);
        assert_eq!((rolls[0][0].button, rolls[0][1].button), (0, B_BUTTON));
        s.prev_button = 0;
        for action in [STOMACH_SLIDE, CROUCH_SLIDE, DIVE_SLIDE] {
            s.action = action;
            assert_eq!(pad(&s).button, B_BUTTON);
        }
        s.action = WALKING;
        s.forward_vel = 48.;
        let approach = climb_policy([0., 156., 1500.], mask);
        assert_eq!(approach.pad(std::slice::from_ref(&s), &[]).button, 0);
        s.pos[2] = 600.;
        assert_eq!(approach.pad(std::slice::from_ref(&s), &[]).button, B_BUTTON);
        s.pos[2] = 0.;
        s.forward_vel = 22.;
        let plans = arc_without_a(&s, target, mask);
        assert!(plans.iter().any(|p| p[0].button == Z_TRIG && p[1].button == B_BUTTON));
        assert!(plans.iter().any(|p| p[0].button == B_BUTTON));
        s.action = FREEFALL;
        let drop = arc_without_a(&s, [0., -120., 0.], mask);
        assert!(drop.iter().any(|p| p[0].button == Z_TRIG));
        s.action = LEDGE_GRAB;
        assert!(pad(&s).stick_y < 0);
        s.action = obrrt_core::layout::ACT_HOLDING_POLE;
        assert!(pad(&s).stick_y > 50);
        for action in [0x2081_0446, 0x0081_089b, BURNING_JUMP, BURNING_GROUND] {
            s.action = action;
            let plans = arc_without_a(&s, target, mask);
            assert!(plans.iter().flatten().all(|p| p.button == 0));
            assert!(pad(&s).stick_x > 0);
        }
    }

    #[test]
    fn constrained_routes_omit_jump_only_actions_and_keep_walk() {
        let mask = obrrt_core::ButtonConstraints::new(A_BUTTON | B_BUTTON | Z_TRIG, R_TRIG).unwrap();
        let s = St::default();
        let collision = super::super::Collision::default();
        for kind in [BoundKind::InverseGoTo, BoundKind::Arc, BoundKind::Wallkick, BoundKind::Cannon] {
            let plans = constrained(&s, [400., 0., 100.], &collision, kind, mask);
            assert_eq!(plans.is_empty(), matches!(kind, BoundKind::Wallkick | BoundKind::Cannon));
            assert!(plans.iter().flatten().all(|p| p.button == R_TRIG));
        }
    }

    #[test]
    fn arc_without_a_dives_rolls_slides_and_redirects_lava() {
        let buttons = obrrt_core::ButtonConstraints::new(A_BUTTON, 0).unwrap();
        let target = [0., 0., 500.];
        let mut s = St { forward_vel: 32., floor_normal: [0.8, 0.6, 0.], ..Default::default() };
        let plans = arc_without_a(&s, target, buttons);
        assert!(plans.iter().flatten().all(|p| p.button & A_BUTTON == 0));
        assert_eq!(plans[0][0].button, B_BUTTON);
        assert_eq!(plans[0].len(), 11);
        assert_eq!(plans[1][0].button, Z_TRIG);
        assert_ne!(plans[1][0].stick_x, plans[1][1].stick_x);
        let no_b = obrrt_core::ButtonConstraints::new(A_BUTTON | B_BUTTON, 0).unwrap();
        let slides = arc_without_a(&s, target, no_b);
        assert_eq!(slides.len(), 2);
        assert!(slides[1].iter().all(|p| p.button == 0));
        assert_eq!(slides[0][0].button, Z_TRIG);
        s.action = 0x0088_0456;
        let rolls = arc_without_a(&s, target, buttons);
        assert_eq!(rolls[0][0].button, B_BUTTON);
        assert_eq!(rolls[0].len(), 16);
        s.action = 0x0102_08B7;
        s.vel[1] = 32.;
        let lava = arc_without_a(&s, target, buttons);
        assert_eq!(lava[0].len(), 21);
        assert!(lava.iter().flatten().all(|p| p.button == 0));
        assert_ne!(lava[0][0].stick_y, 0);
    }

    #[test]
    fn rollout_cost_prefers_aligned_slide_velocity_and_heading() {
        let target = obrrt_core::target::TargetVolume::Box {
            min: [-10., -10., 145.],
            max: [10., 10., 155.],
        }
        .explicit()
        .unwrap();
        let forward = St {
            slide_vel: [0., 20.],
            ..St::default()
        };
        let still = St {
            slide_vel: [0., 0.],
            ..forward.clone()
        };
        let sideways = St {
            slide_vel: [20., 0.],
            ..forward.clone()
        };
        let backward = St {
            slide_vel: [0., -20.],
            ..forward.clone()
        };
        let facing_away = St {
            yaw: i16::MIN,
            ..forward.clone()
        };
        let score = |st| rollout_cost(st, &target);
        assert!(score(&forward) < score(&still));
        assert!(score(&forward) < score(&sideways));
        assert!(score(&sideways) < score(&backward));
        assert!(score(&forward) < score(&facing_away));
    }
    #[test]
    fn inverse_air_roots_include_terminal_descent() {
        for (vy, g, dy) in [(50., 4., 100.), (30., 2., -12000.)] {
            for t in air_times(vy, g, dy) {
                let n = t.min(((vy + 75.) / g).ceil());
                let y = n * (vy - 0.5 * g * (n - 1.)) - 75. * (t - n);
                assert!((y - dy).abs() < 0.1);
            }
        }
        assert_eq!(air_times(50., 4., 100.).len(), 2);
        assert!(air_times(30., 2., -12000.).len() == 1);
        assert!(air_times(20., 4., 1000.).is_empty());
    }
    #[test]
    fn discrete_cannon_inverse_produces_aim_fire_and_coast() {
        let s = St {
            action: ACT_IN_CANNON,
            action_state: 2,
            ..Default::default()
        };
        let (d, y) = cannon::at_frame(0x1600, 19.);
        let plans = cannon_pads(&s, [0., y, d]);
        let plan = plans.first().unwrap();
        let fire = plan.iter().position(|p| p.button == A_BUTTON).unwrap();
        assert!(plan[..fire].iter().any(|p| p.stick_y < 0));
        assert_eq!(plan.len() - fire - 1, 19);
    }
    #[test]
    fn wing_shot_can_bank_outside_regular_cannon_yaw_range() {
        let mut s = St {
            action: ACT_IN_CANNON,
            action_state: 2,
            cannon_base_yaw: Some(0),
            ..Default::default()
        };
        let target = [0., 300., -1600.];
        assert!(cannon_pads(&s, target).is_empty());
        s.mario_flags = WING_CAP;
        let plans = cannon_pads(&s, target);
        assert!(plans.iter().any(|p| p.iter().any(|k| k.button == A_BUTTON)));
    }

    #[test]
    fn inverse_blj_inserts_the_required_release_edges() {
        let s = St {
            level: 240,
            area: 7,
            action: LONG_LAND,
            forward_vel: -100.,
            ..Default::default()
        };
        let v = (s.forward_vel + 3.4) * 1.5_f32.powi(3) - 3.4;
        assert!(blj_pads(&s, [0., 0., v]).iter().any(|p| {
            p.iter().map(|p| p.button).collect::<Vec<_>>()
                == [
                    Z_TRIG | A_BUTTON,
                    Z_TRIG,
                    Z_TRIG | A_BUTTON,
                    Z_TRIG,
                    Z_TRIG | A_BUTTON,
                    Z_TRIG,
                    0,
                ]
        }));
    }

    #[test]
    fn wall_preimage_uses_the_finite_triangle_and_marios_radius() {
        let wall = geo::Tri {
            v: [[0., 0., -300.], [0., 0., 300.], [0., 500., 0.]],
            n: [1., 0., 0.],
            kind: 0,
            room: 0,
        };
        assert_eq!(wall_inputs([50., 10., 0.], &wall).len(), 3);
        assert!(wall_inputs([50., 10., 500.], &wall).is_empty());
        assert!(wall_inputs([5., 10., 0.], &wall).is_empty());
    }

    #[test]
    fn blj_clearance_is_sampled_in_each_pu() {
        let wall = geo::Tri {
            v: [[-200., 0., -150.], [200., 0., -150.], [0., 400., -150.]],
            n: [0., 0., 1.],
            kind: 0,
            room: 0,
        };
        assert_eq!(
            release_speed([0.; 3], [0., 0., -600.], 0, 4, std::slice::from_ref(&wall)),
            None
        );
        assert_eq!(
            release_speed([0.; 3], [0., 0., -600.], 0, 1, std::slice::from_ref(&wall)),
            Some(-2400.)
        );
        assert_eq!(
            release_speed(
                [0.; 3],
                [0., 0., -65536. - 150.],
                0,
                1,
                std::slice::from_ref(&wall)
            ),
            None
        );
    }

    #[test]
    fn discrete_n64_stick_sub_angle_and_pre_camera_shift_bridge_deadzone_gap() {
        // Near +Z (cam_yaw = 0), desired_yaw = 80 AU sits squarely in the ±171 AU
        // N64 stick deadzone gap (smallest nonzero stick_x is raw 8 -> adj 2, atan2(2, 121) ≈ 172 AU).
        let s = St {
            cam_yaw: 0,
            yaw: 0x2000,
            ..Default::default()
        };
        let (rx, ry, err) = exact_stick_for_yaw(80, 0, 32.0);
        assert!(
            err.unsigned_abs() >= 75,
            "80 AU off cardinal should fall in the N64 deadzone gap, got ({rx},{ry}) err={err}"
        );

        let plans = solve_sub_angle_with_camera_shift(&s, 80, 16, 32.0, A_BUTTON);
        assert!(
            plans.len() >= 2,
            "expected camera-shift pre-step candidates for unreachable sub-angle"
        );
        let best = plans[0];
        assert!(best.pre_pad.is_some(), "best plan must use a 1-frame camera pre-step");
        assert!(
            best.yaw_error.unsigned_abs() <= 16,
            "pre-shifted camera should snap 80 AU within <=16 AU, got err={}",
            best.yaw_error
        );
        assert_eq!(best.main_pad.button, A_BUTTON);

        // Verify pause buffering emits legal START toggle + buffered frame-1 action pad.
        let buffered = pause_buffer_plan(best.main_pad, 2);
        assert_eq!(buffered.len(), 5);
        assert_eq!(buffered[0].button, START_BUTTON);
        assert_eq!(buffered[1].button, 0);
        assert_eq!(buffered[2].button, 0);
        assert_eq!(buffered[3].button, START_BUTTON);
        assert_eq!(buffered[4], best.main_pad);
    }
}
