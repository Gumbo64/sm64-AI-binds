//! Target-bound inverse movement. Predictions propose controller inputs; the
//! objective scores the state reached by the emulator on every rollout frame.
mod clip;
pub mod enemy;
pub mod reffollow;
mod resolve;
pub mod speedbuild;
pub use clip::{
    ConvexCornerBoost, PusherPlacement, VelocityCone, WallPreimage, solve_convex_corner_boost,
    solve_pusher, solve_wallclip,
};
pub use reffollow::{
    backward_walk_lateral_pad, inverse_rejoin_plans, inverse_track_pad, rotate_pad_for_cam_yaw,
    stick_for_yaw_and_mag,
};
pub use speedbuild::{
    InverseSpeedBuild, PinSite, SpeedBuildGoal, SpeedBuildMethod, TransferMode, TransferPlan,
    WallPinInfo, breakout_ceiling, detect_wall_pin, deterministic_seed_for_site, evaluate_transfer,
    scan_pin_sites, triangle_span_along,
};
mod solver;
use obrrt_core::target::{BoundKind, Point, Volume, add, dot, scale, sub};
use obrrt_core::{Eta, GamePad, Mem, ObjId, Objective, PadPolicy, St, dist, frames_for, geo, regime_eta_frames};
pub use resolve::{bind, bind_for_search};
pub use solver::{
    PreStepAnglePlan, adjust_n64_stick, exact_stick_for_yaw, intended_yaw_for_stick,
    pause_buffer_plan, solve_sub_angle_with_camera_shift,
};
pub(crate) use solver::{blj_pads, cannon_pads, flight_pads};
use std::sync::Arc;

/// Solve analytical inverse input plans from `s` to `target` using cached static zone geometry.
pub fn solve_to_point(s: &St, target: Point, kind: BoundKind) -> Vec<Vec<GamePad>> {
    let collision = Collision {
        walls: geo::static_walls(s.zone()).unwrap_or_default(),
        floors: geo::static_floors(s.zone()).unwrap_or_default(),
    };
    solver::solve(s, target, &collision, kind)
}

/// Solve analytical inverse input plans from `s` to `target`, merging live dynamic
/// collision (moving platforms/walls) from WASM memory when `mem` is `Some`.
pub fn solve_to_point_mem(
    s: &St,
    target: Point,
    mem: Option<&[u8]>,
    kind: BoundKind,
) -> Vec<Vec<GamePad>> {
    let collision = match mem {
        Some(m) => Collision::from_memory(s, m),
        None => Collision {
            walls: geo::static_walls(s.zone()).unwrap_or_default(),
            floors: geo::static_floors(s.zone()).unwrap_or_default(),
        },
    };
    solver::solve(s, target, &collision, kind)
}

/// Analytical closed-loop dive/wallkick-dive policies targeting a cylinder around `target`.
pub fn dive_policies_for_point(s: &St, target: Point, radius: f32) -> Vec<(usize, PadPolicy)> {
    let vol = Volume::Cylinder {
        center: target,
        r: radius,
        half_y: radius,
    };
    solver::dive_policies(s, &vol, BoundKind::InverseGoTo)
}

#[derive(Clone, Copy)]
struct Motion {
    id: ObjId,
    slot: u16,
    origin: Point,
    velocity: Point,
    basis: [Point; 3],
    // Rotation about the object's local X (pitch), Y and Z axes per frame.
    spin: Point,
    platform: bool,
    pendulum: Option<Pendulum>,
    seesaw_velocity: Option<f32>,
}

/// TTC advances angle velocity before angle. Prediction stops at the next
/// RNG-dependent reversal in random mode rather than guessing a new delay.
#[derive(Clone, Copy)]
struct Pendulum {
    angle: f32,
    velocity: f32,
    accel: f32,
    direction: f32,
    delay: i32,
    setting: u8,
}

impl Pendulum {
    fn roll(mut self, frames: u32) -> Option<f32> {
        if self.setting != 3 {
            for _ in 0..frames {
                if self.delay > 0 {
                    self.delay -= 1;
                    continue;
                }
                if self.angle * self.direction > 0. {
                    self.direction = -self.direction;
                }
                self.velocity += self.accel * self.direction;
                if self.velocity == 0. && self.setting == 2 {
                    return None;
                }
                self.angle += self.velocity;
            }
        }
        Some((self.angle as i32 as i16) as f32 * std::f32::consts::TAU / 65536.)
    }
}

/// Unridden seesaws advance once before oscillate_toward advances again.
fn seesaw_pitch(mut pitch: i32, mut velocity: f32, frames: u32) -> f32 {
    for _ in 0..frames {
        let step = velocity as i32;
        let start = pitch.wrapping_add(step);
        pitch = start.wrapping_add(step);
        if pitch == 0 || (pitch.wrapping_mul(start) < 0 && velocity.abs() < 6.) {
            pitch = 0;
            velocity = 0.;
        } else {
            let accel = if pitch >= 0 { -3. } else { 3. };
            velocity += if velocity * accel < 0. {
                3. * accel
            } else {
                accel
            };
        }
    }
    pitch as i16 as f32 * std::f32::consts::TAU / 65536.
}

fn rotate([x, y, z]: Point, [pitch, yaw, roll]: Point) -> Point {
    let (sr, cr) = roll.sin_cos();
    let (x, y) = (cr * x - sr * y, sr * x + cr * y);
    let (sp, cp) = pitch.sin_cos();
    let (y, z) = (cp * y - sp * z, sp * y + cp * z);
    let (sy, cy) = yaw.sin_cos();
    [cy * x + sy * z, y, cy * z - sy * x]
}

fn face(o: &obrrt_core::Obj) -> Point {
    [o.pitch_roll[0], o.yaw, o.pitch_roll[1]]
        .map(|v| (v as i16) as f32 * std::f32::consts::TAU / 65536.)
}

impl Motion {
    fn project(self, p: Point, angles: Point, origin: Point) -> Point {
        let delta = sub(p, self.origin);
        let local = self.basis.map(|axis| dot(axis, delta));
        add(origin, rotate(local, angles))
    }
}

/// The restored cell can be airborne before a cache entry exists. Include
/// moving collision from this exact frame, even when the static mesh is cached.
#[derive(Default)]
struct Collision {
    walls: Arc<[geo::Tri]>,
    floors: Arc<[geo::Tri]>,
}

impl Collision {
    fn from_memory(st: &St, mem: &[u8]) -> Self {
        let merge = |cached: Option<Arc<[geo::Tri]>>, read: fn(&[u8]) -> Vec<geo::Tri>, list| {
            let base = cached.unwrap_or_else(|| read(mem).into());
            let moving = geo::dynamic_faces(mem, list);
            if moving.is_empty() {
                base
            } else {
                base.iter().cloned().chain(moving).collect()
            }
        };
        Self {
            walls: merge(
                geo::static_walls(st.zone()),
                geo::read_walls,
                obrrt_core::layout::SPATIAL_PARTITION_WALLS as usize,
            ),
            floors: merge(
                geo::static_floors(st.zone()),
                |m| geo::read_floors(m).0,
                obrrt_core::layout::SPATIAL_PARTITION_FLOORS as usize,
            ),
        }
    }
}

enum Translation {
    Track {
        points: Vec<Point>,
        speed: f32,
    },
    Elevator {
        low: f32,
        high: f32,
        speed: f32,
        direction: f32,
        random_until: Option<i32>,
        timer: i32,
    },
}

impl Translation {
    fn at(&self, mut pos: Point, frames: u32) -> Option<Point> {
        match self {
            Self::Track { points, speed } => {
                let mut left = *speed * frames as f32;
                for &next in points {
                    let len = dist(pos, next);
                    if left <= len && len > 0. {
                        return Some(add(pos, scale(sub(next, pos), left / len)));
                    }
                    left -= len;
                    pos = next;
                }
                if left > 0. {
                    return None;
                } // branch, pause or end of track
            }
            Self::Elevator {
                low,
                high,
                speed,
                direction,
                random_until,
                timer,
            } => {
                let mut dy = speed * direction;
                for n in 0..frames as i32 {
                    let t = timer + n;
                    if random_until.is_some_and(|end| t > end) {
                        return None;
                    }
                    if random_until.is_some() && t < 5 {
                        continue;
                    }
                    let next = pos[1] + dy;
                    pos[1] = next.clamp(*low, *high);
                    if next != pos[1] {
                        dy = -dy;
                    }
                }
            }
        }
        Some(pos)
    }
}

const ACT_GROUND_POUND: u32 = 0x0080_08A9;

pub struct InverseGoTo {
    kind: BoundKind,
    zone: (u16, u8),
    shapes: Vec<Volume>,
    collision: Collision,
    motion: Option<Motion>,
    translation: Option<Translation>,
    weight: f64,
    label: String,
    painting_types: Vec<i16>,
    pickup: Option<Pickup>,
    next_target: Option<Volume>,
}

#[derive(Clone, Copy)]
enum Pickup {
    Coin,
    Star(Option<(i16, u8)>),
}

impl InverseGoTo {
    fn pose(&self, s: &St, shape: &Volume, ahead: f32) -> Option<Volume> {
        let Some(m) = self.motion else {
            return Some(shape.clone());
        };
        let o = s
            .objects()
            .iter()
            .find(|o| o.id == m.id && o.slot == m.slot)?;
        if !m.platform && o.intangible_timer != 0 {
            return None;
        }
        let origin = if ahead > 0.
            && let Some(path) = &self.translation
        {
            path.at(o.pos, ahead.round() as u32)?
        } else {
            add(o.pos, scale(m.velocity, ahead))
        };
        let mut angles = add(face(o), scale(m.spin, ahead));
        if let Some(velocity) = m.seesaw_velocity {
            angles[0] = seesaw_pitch(o.pitch_roll[0], velocity, ahead.round() as u32);
        }
        if ahead > 0.
            && let Some(pendulum) = m.pendulum
        {
            angles[2] = pendulum.roll(ahead.round() as u32)?;
        }
        Some(match *shape {
            Volume::Floor { vertices, height } => {
                let vertices = vertices.map(|v| m.project(v, angles, origin));
                let u = sub(vertices[1], vertices[0]);
                let v = sub(vertices[2], vertices[0]);
                // A rotating top face can become a wall or ceiling.
                if u[2] * v[0] - u[0] * v[2] <= 0.01 {
                    return None;
                }
                Volume::Floor { vertices, height }
            }
            Volume::Cylinder { center, r, half_y } => Volume::Cylinder {
                center: add(center, sub(origin, m.origin)),
                r,
                half_y,
            },
            _ => return None,
        })
    }

    fn nearest(&self, s: &St) -> Option<Point> {
        self.shapes
            .iter()
            .filter_map(|v| self.pose(s, v, 0.))
            .map(|v| v.project(s.pos))
            .min_by(|a, b| dist(*a, s.pos).total_cmp(&dist(*b, s.pos)))
    }
}

impl Objective for InverseGoTo {
    fn kind(&self) -> &'static str {
        self.kind.name()
    }
    fn key(&self) -> String {
        let name = if matches!(self.kind, obrrt_core::target::BoundKind::InverseGoTo) {
            "InverseGoTo"
        } else {
            self.kind()
        };
        format!("{name} {:?} {}", self.zone, self.label)
    }
    fn obj_weight(&self, _: &St) -> f64 {
        self.weight
    }
    fn needs_objects(&self) -> bool {
        self.motion.is_some()
    }
    fn base_criteria(&self, s: &St) -> bool {
        matches!(self.eta(s, s, &mut Mem::default()), Eta::Frames(_))
    }
    fn eta(&self, s: &St, start: &St, mem: &mut Mem) -> Eta {
        if let Some(Pickup::Star(Some((course, index)))) = self.pickup
            && !start.has_star(course, index)
            && s.has_star(course, index)
        {
            return Eta::Done;
        }
        if s.zone() != self.zone {
            return Eta::Lost;
        }
        if let Some(m) = self.motion.filter(|m| m.platform)
            && s.floor_obj == Some(m.slot)
            && s.objects().iter().any(|o| o.id == m.id && o.slot == m.slot)
            && !s.action_has(obrrt_core::layout::ACT_FLAG_AIR)
        {
            return Eta::Done;
        }
        if let (Some(kind), Some(motion), [Volume::Cylinder { center, r, half_y }]) =
            (self.pickup, self.motion, self.shapes.as_slice())
        {
            // Collection can remove the object before the post-input sample.
            // Require progress on this frame and overlap with this object's
            // last observed hitbox. A distant pickup cannot complete the goal.
            let count = |s: &St| match kind {
                Pickup::Coin => s.coins,
                Pickup::Star(_) => s.stars,
            };
            let live = s
                .objects()
                .iter()
                .find(|o| o.id == motion.id && o.slot == motion.slot);
            if !matches!(kind, Pickup::Star(Some(_)))
                && mem.flags != 0
                && count(s) > mem.f[3] as i16
                && count(s) > count(start)
            {
                let previous = [mem.f[0] as f32, mem.f[1] as f32, mem.f[2] as f32];
                let center = add(
                    *center,
                    sub(live.map_or(previous, |o| o.pos), motion.origin),
                );
                let [dx, dy, dz] = sub(s.pos, center);
                if dx.hypot(dz) < *r && dy.abs() <= *half_y {
                    return Eta::Done;
                }
            }
            if let Some(o) = live {
                mem.f = [
                    o.pos[0] as f64,
                    o.pos[1] as f64,
                    o.pos[2] as f64,
                    count(s) as f64,
                ];
                mem.flags = 1;
            }
        }
        if let (Some(m), [Volume::Cylinder { .. }]) = (self.motion, self.shapes.as_slice()) {
            let Some(Volume::Cylinder { center, r, half_y }) = self.pose(s, &self.shapes[0], 0.)
            else {
                return Eta::Lost;
            };
            let [x, y, z] = sub(s.pos, center);
            let hdist = x.hypot(z);
            if !m.platform && !matches!(self.pickup, Some(Pickup::Star(Some(_))))
                && hdist < r && y.abs() <= half_y
            {
                return Eta::Done;
            }
            let raw = regime_eta_frames(s, center).min(
                frames_for((hdist - r).max(0.).hypot((y.abs() - half_y).max(0.))) * 1.5 + 0.01,
            ) + 0.01;
            if center[1] - s.pos[1] > 250.0 && s.action == ACT_GROUND_POUND && s.vel[1] <= 0.0 {
                let start_d = dist(start.pos, center);
                return Eta::Frames(frames_for(start_d).max(raw) + 40.0);
            }
            return Eta::Frames(raw);
        }
        let Some(p) = self.nearest(s) else {
            return Eta::Lost;
        };
        let d = dist(s.pos, p);
        if d <= 0.001
            && !self.motion.is_some_and(|m| m.platform)
            && (self.painting_types.is_empty()
                || (self.painting_types.contains(&s.floor_type)
                    && (s.floor_type < 0xd3 + 0x2a || s.pos[1] - s.floor_y < 80.)))
        {
            Eta::Done
        } else if p[1] - s.pos[1] > 250.0 && s.action == ACT_GROUND_POUND && s.vel[1] <= 0.0 {
            // Exclude midair ACT_GROUND_POUND stalls (vy <= 0) from improving ETA when target sits
            // >250u above Mario (prevents straight-up jump + GP stall overhang trap!).
            Eta::Frames(frames_for(dist(start.pos, p)).max(regime_eta_frames(s, p)) + 40.0)
        } else {
            Eta::Frames(regime_eta_frames(s, p) + 0.01)
        }
    }
    fn steer_target(&self, s: &St) -> Option<Point> {
        self.nearest(s)
    }
    fn done_frames(&self, s: &St, _: &Mem) -> f64 {
        self.next_target.as_ref().map_or(0., |v| solver::rollout_cost(s, v))
    }
    fn gen0_policies(&self, s: &St) -> Vec<(usize, PadPolicy)> {
        if !matches!(self.kind, BoundKind::InverseGoTo | BoundKind::Arc | BoundKind::Wallkick) {
            return vec![];
        }
        self.shapes.iter()
            .filter_map(|shape| self.pose(s, shape, 0.))
            .min_by(|a, b| dist(s.pos, a.project(s.pos)).total_cmp(&dist(s.pos, b.project(s.pos))))
            .map_or_else(Vec::new, |volume| solver::dive_policies(s, &volume, self.kind))
    }
    fn gen0_seeds(&self, s: &St) -> Vec<Vec<obrrt_core::GamePad>> {
        self.gen0_seeds_with_buttons(s, Default::default())
    }
    fn gen0_seeds_with_buttons(
        &self, s: &St, buttons: obrrt_core::ButtonConstraints,
    ) -> Vec<Vec<obrrt_core::GamePad>> {
        let solve = |target| {
            if matches!(self.kind, BoundKind::Arc) && buttons.forbid & obrrt_core::buttons::A_BUTTON != 0 {
                solver::arc_without_a(s, target, buttons)
            } else {
                solver::solve(s, target, &self.collision, self.kind)
            }
        };
        let faces: Vec<_> = self
            .shapes
            .iter()
            .filter_map(|shape| self.pose(s, shape, 0.).map(|pose| (shape, pose)))
            .collect();
        let Some(near) = faces.iter().min_by(|(_, a), (_, b)| {
            dist(s.pos, a.project(s.pos)).total_cmp(&dist(s.pos, b.project(s.pos)))
        }) else {
            return vec![];
        };
        let direction = if dot(s.vel, s.vel) > 1. {
            s.vel
        } else {
            sub(near.1.center(), s.pos)
        };
        let widest = faces
            .iter()
            .max_by(|(_, a), (_, b)| a.margin().total_cmp(&b.margin()))
            .unwrap();
        let exit = faces
            .iter()
            .max_by(|(_, a), (_, b)| {
                let reach = |v: &Volume| dot(v.samples(s.pos, direction)[2], direction);
                reach(a).total_cmp(&reach(b))
            })
            .unwrap();
        let mut families = Vec::new();
        for (shape, i) in [(near.0, 0), (widest.0, 1), (exit.0, 2)] {
            let sample = |frames: f32| {
                self.pose(s, shape, frames)
                    .map(|v| v.samples(s.pos, s.vel)[i])
            };
            if let Some(target) = sample(0.) {
                let mut plans = solve(target);
                if self.motion.is_some() {
                    plans = plans
                        .into_iter()
                        .filter_map(|p| {
                            sample(p.len() as f32).and_then(|predicted| {
                                solve(predicted)
                                    .into_iter()
                                    .min_by_key(|v| v.len().abs_diff(p.len()))
                            })
                        })
                        .collect();
                }
                // A moving platform may only come into the jump cone later.
                // Intersect the inverse flight duration with future poses;
                // a grounded, stationary start can spend the difference waiting.
                if self.motion.is_some_and(|m| m.platform)
                    && !s.action_has(obrrt_core::layout::ACT_FLAG_AIR)
                    && s.forward_vel.abs() < 1.
                {
                    for arrival in [8, 16, 32, 64] {
                        let Some(t) = sample(arrival as f32) else {
                            continue;
                        };
                        for p in solve(t)
                            .into_iter()
                            .filter(|p| p.len() <= arrival)
                        {
                            let mut delayed =
                                vec![obrrt_core::GamePad::default(); arrival - p.len()];
                            delayed.extend(p);
                            plans.push(delayed);
                        }
                    }
                }
                families.push(plans.into_iter().filter(|p| !p.is_empty()));
            }
        }
        // Interleave the three landmarks before spending the seed budget.
        let mut seeds = Vec::new();
        loop {
            let mut advanced = false;
            for family in &mut families {
                if let Some(pads) = family.next() {
                    advanced = true;
                    if !seeds.contains(&pads) {
                        seeds.push(pads);
                    }
                    if seeds.len() == 12 {
                        return seeds;
                    }
                }
            }
            if !advanced {
                break;
            }
        }
        seeds
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn platform_forecasts_turn_corners_and_reverse_at_the_elevator_limit() {
        let carpet = Translation::Track {
            points: vec![[10., 0., 0.], [10., 0., 30.]],
            speed: 5.,
        };
        assert_eq!(carpet.at([0.; 3], 4), Some([10., 0., 10.]));
        assert!(carpet.at([0.; 3], 9).is_none());
        let lift = Translation::Elevator {
            low: 0.,
            high: 20.,
            speed: 6.,
            direction: 1.,
            random_until: None,
            timer: 0,
        };
        assert_eq!(lift.at([0., 18., 0.], 3), Some([0., 8., 0.]));
    }

    #[test]
    fn rotating_platforms_keep_phase_and_stop_at_unknown_rng() {
        let rad = std::f32::consts::TAU / 65536.;
        assert_eq!(
            seesaw_pitch(104000, -50., 2),
            (103794_i32 as i16) as f32 * rad
        );
        let pendulum = Pendulum {
            angle: 100.,
            velocity: 13.,
            accel: 13.,
            direction: -1.,
            delay: 1,
            setting: 2,
        };
        assert_eq!(pendulum.roll(1), Some(100. * rad));
        assert!(pendulum.roll(2).is_none());
        assert_eq!(
            Pendulum {
                setting: 3,
                ..pendulum
            }
            .roll(60),
            Some(100. * rad)
        );
    }

    #[test]
    fn inverse_goto_penalizes_midair_ground_pound_stall_under_high_target() {
        let obj = InverseGoTo {
            kind: BoundKind::InverseGoTo,
            zone: (4, 1),
            shapes: vec![obrrt_core::target::TargetVolume::Box {
                min: [1100.0, 768.0, 1100.0],
                max: [1300.0, 900.0, 1300.0],
            }
            .explicit()
            .unwrap()],
            collision: Collision::default(),
            motion: None,
            translation: None,
            weight: 10.0,
            label: "BBH2F".into(),
            painting_types: Vec::new(),
            pickup: None,
            next_target: None,
        };
        let mut start = St::default();
        start.level = 4;
        start.area = 1;
        start.pos = [1186.0, 0.0, 1158.0];
        let mut mem = Mem::default();
        let e_start = obj.eta(&start, &start, &mut mem).frames();

        // Midair ACT_GROUND_POUND stall at y=448 (target.y - mario.y = 320 > 250, vy = 0)
        // must NOT improve ETA over standing/running on the floor!
        let mut gp_stall = start.clone();
        gp_stall.pos = [1186.0, 448.0, 1158.0];
        gp_stall.action = ACT_GROUND_POUND;
        gp_stall.vel = [0.0, 0.0, 0.0];
        let e_gp = obj.eta(&gp_stall, &start, &mut mem).frames();
        assert!(
            e_gp > e_start,
            "midair ACT_GROUND_POUND stall (eta={e_gp}) must not beat start (eta={e_start}) under high target"
        );

        // Normal rising jump / wall-kick at y=448 (vy > 0, not ground pound) still improves ETA!
        let mut rising = start.clone();
        rising.pos = [1186.0, 448.0, 1158.0];
        rising.action = obrrt_core::layout::ACT_WALL_KICK_AIR;
        rising.vel = [0.0, 35.0, 0.0];
        let e_wk = obj.eta(&rising, &start, &mut mem).frames();
        assert!(e_wk < e_start, "rising wall-kick (eta={e_wk}) must still improve over start ({e_start})");
    }
}
