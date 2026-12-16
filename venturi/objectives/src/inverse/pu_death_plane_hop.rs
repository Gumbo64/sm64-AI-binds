//! Family B. Only collision repeats across PUs. Aim at the actual star in
//! world space, and require its save bit while the floor warp is pending.
use super::{
    quarter_step::{direction, floor_cell, in_collision_cells, stick},
    solver::angle,
};
use crate::star::{rest_pos, spawned_star, star_of};
use obrrt_core::{
    Eta, GaBudget, GamePad, Mem, Obj, ObjId, Objective, PadOverlay, St,
    buttons::{A_BUTTON, Z_TRIG},
    geo::{self, Tri},
    layout::INTERACT_STAR_OR_KEY,
    target::Point,
};
use std::sync::Arc;

const PLANE: i16 = 0x0a;
const WARP_FLOOR: i16 = 19;
const JUMP_LAND: u32 = 0x04000470;
const FREEFALL_LAND: u32 = 0x04000471;
const START_CROUCHING: u32 = 0x0c008220;
const WALK: u32 = 0x04000440;
const STOMACH_SLIDE: u32 = 0x008c0453;
const TURN: u16 = 0x800;
const TOUCH: f32 = 117.;

fn eligible(s: &St) -> bool {
    s.lives >= 2
        && (s.delayed_warp_op == WARP_FLOOR
            || (s.delayed_warp_op == 0 && s.forward_vel.abs() >= 50_000.))
}

fn unowned_exit(s: &St, o: &Obj) -> Option<(i16, u8)> {
    if !(o.interact_type == INTERACT_STAR_OR_KEY || spawned_star(o))
        || o.bhv_name() == "bhvSpawnedStarNoLevelExit"
    {
        return None;
    }
    let (course, bit) = star_of(s, o)?;
    (bit < 6 && !s.has_star(course, bit)).then_some((course, bit))
}

fn plane(s: &St) -> bool {
    s.floor_type == PLANE && s.pos[1] < s.floor_y + 2048.
}

fn facing(dx: f32, dz: f32, fv: f32) -> i16 {
    let raw = angle(dx, dz);
    let bin = raw.wrapping_add(8) & !15;
    if fv < 0. {
        bin.wrapping_add(i16::MIN)
    } else {
        bin
    }
}

fn step(p: Point, fv: f32, yaw: i16) -> Point {
    let [x, _, z] = direction(yaw);
    [p[0] + x * fv * 0.25, p[1], p[2] + z * fv * 0.25]
}

fn horizontal(a: Point, b: Point) -> f32 {
    (a[0] - b[0]).hypot(a[2] - b[2])
}

fn plane_tile(mut p: Point, floors: &[Tri]) -> Option<Point> {
    if !in_collision_cells(p) || (p[0].abs() <= 8192. && p[2].abs() <= 8192.) {
        return None;
    }
    let [x, z] = floor_cell(p).map(f32::from);
    p[1] = floors
        .iter()
        .filter(|t| t.kind == PLANE)
        .filter_map(|t| geo::floor_below(std::slice::from_ref(t), x, z, f32::MAX))
        .max_by(f32::total_cmp)?;
    Some(p)
}

fn landing_frames(s: &St) -> u16 {
    if matches!(s.action, JUMP_LAND | FREEFALL_LAND) {
        3u16.saturating_sub(s.action_timer)
    } else {
        0
    }
}

#[derive(Clone, Copy, Debug)]
struct Hop {
    yaw: i16,
    friction: u16,
    frames: u16,
    miss: f32,
}

// A direction held on a landing frame costs 2% of the current speed.
// Neutral preserves it. Turning starts on the first walking frame. The
// jump retains 80%, then neutral air steering adds 2.35 to negative speed.
fn jump_speed(fv: f32) -> f32 {
    fv * 0.8 + if fv < 0. { 2.35 } else { -1.35 }
}

fn return_hop(s: &St, target: Point, budget: i16) -> Option<Hop> {
    let yaw = facing(target[0] - s.pos[0], target[2] - s.pos[2], s.forward_vel);
    let delta = (yaw | 8).wrapping_sub(s.yaw).unsigned_abs();
    let turns = if s.yaw & !15 == yaw {
        0
    } else {
        delta.div_ceil(TURN)
    };
    let land = landing_frames(s);
    let mut best: Option<Hop> = None;
    let mut fv = s.forward_vel;
    for friction in 0..=land {
        let wait = (if turns == 0 { friction } else { land + turns }).max(s.squish_timer.into());
        let frames = wait.max(u16::from(s.prev_button & A_BUTTON != 0)) + 1;
        // The interaction runs on the frame *after* contact.
        if frames < budget.max(0) as u16 {
            let speed = jump_speed(fv + 1.1 * wait.saturating_sub(land) as f32);
            let miss = horizontal(step(s.pos, speed, yaw), target);
            if miss.is_finite() && best.is_none_or(|b| miss < b.miss) {
                best = Some(Hop {
                    yaw,
                    friction,
                    frames,
                    miss,
                });
            }
        }
        fv *= 0.98;
    }
    best
}

// Intersect the outbound quarter-step circle with the return circle
// centered on the unwrapped star. Only the collision lookup wraps to s16.
// Test adjacent LUT bins since rounding the first heading moves both ends
// of the return vector. Never invent a floor if the mesh is unavailable.
fn outbound(s: &St, star: Point, floors: &[Tri]) -> Option<(i16, Point)> {
    let d = horizontal(s.pos, star);
    let speed = jump_speed(s.forward_vel);
    let r = speed.abs() * 0.25;
    if d < 1. || !r.is_finite() || r < 1. {
        return None;
    }
    let center = angle(star[0] - s.pos[0], star[2] - s.pos[2]);
    let mut best = None;
    let mut best_miss = TOUCH + 32.; // two ticks of backflip travel
    let mut back = speed;
    for _ in 0..=3 {
        let radius = jump_speed(back).abs() * 0.25;
        back *= 0.98;
        let cos = (r * r + d * d - radius * radius) / (2. * r * d);
        if cos.abs() > 1. {
            continue;
        }
        let offset = (cos.acos() * (65536. / std::f32::consts::TAU)).round() as i16;
        for a in [center.wrapping_add(offset), center.wrapping_sub(offset)] {
            let base = a.wrapping_add(8) & !15;
            for bin in [base, base.wrapping_add(16), base.wrapping_sub(16)] {
                let yaw = if speed < 0. {
                    bin.wrapping_add(i16::MIN)
                } else {
                    bin
                };
                let p = step(s.pos, speed, yaw);
                if !in_collision_cells(p) {
                    continue;
                }
                let ret = facing(star[0] - p[0], star[2] - p[2], speed);
                let miss = horizontal(step(p, radius.copysign(speed) * 4., ret), star);
                if miss >= best_miss {
                    continue;
                }
                if let Some(tile) = plane_tile(p, floors) {
                    best_miss = miss;
                    best = Some((yaw, tile));
                }
            }
        }
    }
    best
}

fn aim(s: &St, yaw: i16, button: u16) -> GamePad {
    let (x, y, _) = stick(yaw | 8, s.cam_yaw);
    GamePad::new(button, x, y)
}

// A longer exit can use a sloping PU floor as a relay. During a squish,
// analog magnitude is quartered, limiting slide steering to 0.0125 rad.
// Invert the two slide components (speed retention and heading change)
// before undoing the controller's quadratic magnitude and dead zone.
fn slide_input(p: Point, speed: f32, ny: f32, face: i16, cam: i16, star: Point) -> Option<GamePad> {
    let motion = (face & !15).wrapping_add(i16::MIN);
    let bearing = angle(star[0] - p[0], star[2] - p[2]);
    let side = f32::from(bearing.wrapping_sub(motion)) * std::f32::consts::TAU / (65536. * 0.05);
    let along = (horizontal(p, star) * 4. / (speed.abs() * ny) - 0.92) / 0.02;
    let mag = along.hypot(side);
    if !(0.0..=0.25).contains(&mag) {
        return None;
    }
    let theta =
        side.atan2(along) + f32::from(face.wrapping_sub(cam)) * std::f32::consts::TAU / 65536.;
    let raw = |v: f32| {
        let v = (v * 128. * mag.sqrt()).round() as i8;
        if v.abs() < 2 { 0 } else { v + 6 * v.signum() }
    };
    Some(GamePad::new(0, raw(theta.sin()), raw(-theta.cos())))
}

fn relay(pos: Point, fv: f32, star: Point, floors: &[Tri]) -> Option<i16> {
    let speed = jump_speed(fv);
    let ratio = horizontal(pos, star) * 4. / speed.abs();
    if fv >= 0. || !(1.4..1.95).contains(&ratio) {
        return None;
    }
    let direct = facing(star[0] - pos[0], star[2] - pos[2], fv);
    // The final slide covers less than half the distance, hence at most
    // 0.00625 radians (four LUT bins) of correction on the first leg.
    for offset in -4..=4 {
        let yaw = direct.wrapping_add(offset * 16);
        let p = step(pos, speed, yaw);
        if !in_collision_cells(p) {
            continue;
        }
        let [x, z] = floor_cell(p).map(f32::from);
        for t in floors.iter().filter(|t| t.n[1] < 0.99 && t.kind != PLANE) {
            if let Some(y) = geo::floor_below(std::slice::from_ref(t), x, z, star[1] + 50.)
                && y >= star[1] - 160.
                && slide_input(p, speed * 0.98, t.n[1], yaw, 0, star).is_some()
            {
                return Some(yaw);
            }
        }
    }
    None
}

fn turn(s: &St, yaw: i16) -> GamePad {
    // Set up the final capped walking turn one bin-exact step short.
    // This also works when the desired stick itself is in a camera gap.
    let diff = (yaw | 8).wrapping_sub(s.yaw);
    let sign = if diff < 0 { -1 } else { 1 };
    if s.squish_timer > 0 && diff.unsigned_abs() < TURN {
        return aim(s, yaw.wrapping_sub(sign * TURN as i16), 0);
    }
    if (TURN - 8..=TURN + 8).contains(&diff.unsigned_abs()) {
        return aim(s, yaw.wrapping_add(sign * 0x1000), 0);
    }
    aim(s, yaw, 0)
}

fn steer(s: &St, star: Point) -> Option<GamePad> {
    let armed = s.delayed_warp_op == WARP_FLOOR;
    let budget = if armed { s.delayed_warp_timer } else { 20 };
    if budget <= 0 {
        return None;
    }
    if armed && !s.in_pu() && s.hdist(star) <= TOUCH + 32. {
        // Stop on the fourth landing tick. A backflip reaches elevated
        // stars that are above Mario's cylinder on the destination floor.
        return Some(match s.action {
            JUMP_LAND | FREEFALL_LAND if s.action_timer >= 3 => aim(
                s,
                facing(star[0] - s.pos[0], star[2] - s.pos[2], -1.),
                Z_TRIG,
            ),
            START_CROUCHING => GamePad::new(A_BUTTON, 0, 0),
            _ => GamePad::default(),
        });
    }
    if armed && s.squish_timer > 0 && s.floor_normal[1] < 0.99 {
        if s.action == STOMACH_SLIDE && budget >= 2 {
            return slide_input(
                s.pos,
                s.forward_vel,
                s.floor_normal[1],
                s.yaw,
                s.cam_yaw,
                star,
            );
        }
        if s.action == JUMP_LAND && budget >= 3 {
            return Some(aim(
                s,
                s.yaw.wrapping_add(i16::MIN),
                Z_TRIG | if s.action_timer == 0 { 0 } else { A_BUTTON },
            ));
        }
    }
    let yaw = if armed || plane(s) {
        if let Some(hop) = return_hop(s, star, budget).filter(|h| h.miss <= TOUCH + 32.) {
            if hop.friction > 0 {
                return Some(aim(s, hop.yaw, 0));
            }
            hop.yaw
        } else {
            if budget < 5 {
                return None;
            }
            let floors = geo::static_floors(s.zone())?;
            if let Some(yaw) = relay(s.pos, s.forward_vel, star, &floors) {
                yaw
            } else if budget >= 10
                && relay(s.pos, jump_speed(s.forward_vel), star, &floors).is_some()
            {
                // A blocked jump on the plane sheds another 20% in place.
                return Some(GamePad::new(
                    if s.prev_button & A_BUTTON == 0 {
                        A_BUTTON
                    } else {
                        0
                    },
                    0,
                    0,
                ));
            } else {
                return None;
            }
        }
    } else {
        let floors = geo::static_floors(s.zone())?;
        if let Some((yaw, _)) = outbound(s, star, &floors) {
            yaw
        } else {
            let speed = jump_speed(s.forward_vel);
            let p = plane_tile(step(s.pos, speed, s.yaw), &floors)?;
            relay(p, jump_speed(speed), star, &floors)?;
            s.yaw & !15
        }
    };
    if armed && s.squish_timer > 0 && landing_frames(s) > 0 {
        return Some(GamePad::default());
    }
    if armed && s.squish_timer > 0 && s.action == WALK {
        return Some(turn(s, yaw));
    }
    if s.yaw & !15 == yaw && s.prev_button & A_BUTTON == 0 {
        return Some(GamePad::new(A_BUTTON, 0, 0));
    }
    if landing_frames(s) > 0 {
        return Some(GamePad::default());
    }
    Some(turn(s, yaw))
}

pub struct PuDeathPlaneHop {
    id: ObjId,
    zone: (u16, u8),
    star: (i16, u8),
    target: Point,
}

impl PuDeathPlaneHop {
    pub fn applies(s: &St) -> bool {
        eligible(s) && s.objects().iter().any(|o| unowned_exit(s, o).is_some())
    }

    pub(crate) fn generate(s: &St, out: &mut Vec<Arc<dyn Objective>>) {
        if !eligible(s) {
            return;
        }
        geo::want_static_floors();
        for o in s.objects() {
            if let Some(star) = unowned_exit(s, o) {
                out.push(Arc::new(Self {
                    id: o.id,
                    zone: s.zone(),
                    star,
                    target: rest_pos(o),
                }));
            }
        }
    }
}

impl Objective for PuDeathPlaneHop {
    fn kind(&self) -> &'static str {
        "Inverse::PuDeathPlaneHop"
    }
    fn allows_spatial_snap(&self) -> bool {
        false
    }
    fn key(&self) -> String {
        format!(
            "{} {:?} {:?} {}",
            self.kind(),
            self.zone,
            self.star,
            self.id
        )
    }
    fn target_star(&self) -> Option<(i16, u8)> {
        Some(self.star)
    }
    fn needs_objects(&self) -> bool {
        // read_state observes the static partition only on object reads.
        true
    }
    fn obj_weight(&self, _: &St) -> f64 {
        3.
    }
    fn success_value(&self) -> f64 {
        12.
    }
    fn ga_budget(&self) -> Option<GaBudget> {
        Some(GaBudget {
            population: 8,
            generations: 3,
            horizon: 40,
        })
    }
    fn exists_in(&self, s: &St) -> bool {
        s.zone() == self.zone && s.find(self.id).and_then(|o| unowned_exit(s, o)) == Some(self.star)
    }
    fn base_criteria(&self, s: &St) -> bool {
        eligible(s) && s.alive() && s.controllable() && self.exists_in(s)
    }
    fn steer_target(&self, _: &St) -> Option<Point> {
        Some(self.target)
    }
    fn pad_overlay(&self) -> Option<PadOverlay> {
        let target = self.target;
        Some(PadOverlay::keyed(move |traj, _, genome| {
            match traj.last().and_then(|s| steer(s, target)) {
                Some(pad) => (pad, false),
                None => (genome, true),
            }
        }))
    }
    fn eta(&self, s: &St, start: &St, mem: &mut Mem) -> Eta {
        if s.has_star(self.star.0, self.star.1) {
            return if mem.flags != 0
                && s.delayed_warp_op == WARP_FLOOR
                && s.stars > start.stars
                && s.lives >= 1
            {
                Eta::Done
            } else {
                Eta::Lost
            };
        }
        if s.zone() != self.zone || !s.alive() || s.lives < 2 || s.stars != start.stars {
            return Eta::Lost;
        }
        if s.delayed_warp_op == WARP_FLOOR {
            if s.delayed_warp_timer <= 0 {
                return Eta::Lost;
            }
            mem.flags = 1;
            if s.hdist(self.target) <= TOUCH + 32. {
                return Eta::Frames(
                    1. + (self.target[1] - s.pos[1] - 150.).clamp(0., 300.) as f64 / 60.,
                );
            }
            if s.squish_timer > 0 && s.floor_normal[1] < 0.99 && s.delayed_warp_timer >= 2 {
                return Eta::Frames(f64::from(s.delayed_warp_timer));
            }
            let Some(hop) = return_hop(s, self.target, s.delayed_warp_timer) else {
                return Eta::Lost;
            };
            return Eta::Frames(6. + f64::from(hop.frames) + f64::from((hop.miss / TOUCH).min(8.)));
        }
        if mem.flags != 0 || !eligible(s) {
            return Eta::Lost;
        }
        if plane(s) {
            return Eta::Frames(36.);
        }
        Eta::Frames(40. + f64::from((s.hdist(self.target) / s.forward_vel.abs()).min(10.)))
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::extra::testkit::{obj, st};

    const S49_GRAB: Point = [-2192.8, 2017., -7590.4];

    fn state() -> St {
        let mut o = obj("bhvStar", 17, S49_GRAB, 0, 0);
        o.beh_params = 3 << 24;
        o.interact_type = INTERACT_STAR_OR_KEY;
        let mut s = st(7, [-137189., -1535., -128442.], vec![o]);
        s.course = 6;
        s.lives = 2;
        s.forward_vel = -924282.7;
        s.yaw = 26315;
        s.cam_yaw = 6000;
        s.action = JUMP_LAND;
        s.action_timer = 1;
        s.squish_timer = 11;
        s.delayed_warp_op = 19;
        s.delayed_warp_timer = 19;
        s
    }

    #[test]
    fn eligibility_and_generation_ignore_nearby_object_radius() {
        let mut s = state();
        for (op, fv, expected) in [
            (0, -49999., false),
            (0, 50000., true),
            (0, -925000., true),
            (0, -2590000., true),
            (19, 0., true),
            (1, -925000., false),
        ] {
            s.delayed_warp_op = op;
            s.forward_vel = fv;
            let mut out = vec![];
            PuDeathPlaneHop::generate(&s, &mut out);
            assert_eq!(PuDeathPlaneHop::applies(&s), expected);
            assert_eq!(out.len(), usize::from(expected));
            if expected {
                assert!(out[0].base_criteria(&s));
                assert_eq!(out[0].target_star(), Some((6, 3)));
            }
        }
        let mut s = state();
        s.lives = 1;
        assert!(!PuDeathPlaneHop::applies(&s));
        s.lives = 2;
        s.course_stars[5] = 8;
        assert!(!PuDeathPlaneHop::applies(&s));
        s.course_stars[5] = 0;
        Arc::make_mut(s.objects.as_mut().unwrap())[0].beh_params = 6 << 24;
        assert!(!PuDeathPlaneHop::applies(&s));
        s.objects = Some(Arc::new(vec![obj(
            "bhvSpawnedStarNoLevelExit",
            3,
            S49_GRAB,
            3,
            0,
        )]));
        assert!(!PuDeathPlaneHop::applies(&s));
        s.objects = None;
        assert!(!PuDeathPlaneHop::applies(&s));
    }

    #[test]
    fn s49_world_bearing_friction_turn_and_quarter_step() {
        let mut s = state();
        let plan = return_hop(&s, S49_GRAB, 19).unwrap();
        assert_eq!(floor_cell(s.pos), [-6117, 2630]);
        assert_eq!((plan.yaw, plan.friction, plan.frames), (-24000, 1, 12));
        assert!(plan.miss < 32.);
        assert!(return_hop(&s, S49_GRAB, 12).is_none());
        let pad = steer(&s, S49_GRAB).unwrap();
        assert_eq!(pad.button, 0);
        assert_ne!((pad.stick_x, pad.stick_y), (0, 0));
        s.action = WALK;
        s.squish_timer = 0;
        s.forward_vel = -905786.94;
        s.cam_yaw = 8610;
        s.yaw = -23988;
        s.delayed_warp_timer = 8;
        assert_eq!(steer(&s, S49_GRAB), Some(GamePad::new(A_BUTTON, 0, 0)));
        let landing = step(s.pos, jump_speed(s.forward_vel), plan.yaw);
        assert!((landing[0] + 2216.72).abs() < 0.1 && (landing[2] + 7610.43).abs() < 0.1);
        assert!(horizontal(landing, S49_GRAB) < 32.);
        s.delayed_warp_timer = 1;
        assert!(steer(&s, S49_GRAB).is_none());
    }

    #[test]
    fn outbound_requires_a_real_repeated_plane_and_a_return() {
        let mut s = state();
        s.pos = [-240.92, -4279., -320380.34];
        s.forward_vel = -1178935.4;
        s.delayed_warp_op = 0;
        let mut floor = Tri {
            v: [
                [-6240., -1535., 2500.],
                [-6240., -1535., 3100.],
                [-5600., -1535., 2500.],
            ],
            n: [0., 1., 0.],
            kind: PLANE,
            room: 0,
        };
        let (yaw, p) = outbound(&s, S49_GRAB, std::slice::from_ref(&floor)).unwrap();
        assert_eq!(yaw, 26304);
        assert!(horizontal(p, state().pos) < 1.);
        assert!(outbound(&s, [0.; 3], std::slice::from_ref(&floor)).is_none());
        floor.kind = 0;
        assert!(outbound(&s, S49_GRAB, &[floor]).is_none());
    }

    #[test]
    fn only_a_queued_target_grab_succeeds() {
        let s = state();
        let mut out = vec![];
        PuDeathPlaneHop::generate(&s, &mut out);
        let mut mem = Mem::default();
        let eta = |t: &St, m: &mut Mem| out[0].eta(t, &s, m);
        assert!(matches!(eta(&s, &mut mem), Eta::Frames(_)));
        let mut end = s.clone();
        end.delayed_warp_timer = 0;
        assert_eq!(eta(&end, &mut mem), Eta::Lost);
        end.stars += 1;
        end.course_stars[5] = 4;
        assert_eq!(eta(&end, &mut mem), Eta::Lost);
        end.course_stars[5] = 8;
        assert_eq!(eta(&end, &mut Mem::default()), Eta::Lost);
        assert_eq!(eta(&end, &mut mem), Eta::Done);
    }
}
