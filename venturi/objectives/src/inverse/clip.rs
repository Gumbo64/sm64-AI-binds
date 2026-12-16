//! Invert SM64's discrete wall probes and radial object push. The solver
//! proposes preimages; the objective completes on emulator-observed motion.
//!
//! Use a Slab whose normal points from the entry side to the exit side.
//! For a wall parallel to XY, this binding crosses from -Z to +Z.
//!
//! ```json
//! {"bound_directives":[{"kind":"Inverse::Wallclip","weight":2,
//!   "target":{"kind":"Slab","center":[0,120,0],"normal":[0,0,1],
//!             "half_extents":[400,120,5]}}]}
//! ```
//!
//! `Inverse::PusherClip` takes the same target and binds to a nearby actor
//! with a radial push interaction.
use super::{Collision, resolve, solver};
use crate::moves::{cannon, stick_dir};
use obrrt_core::layout::{
    ACT_FLAG_AIR, INTERACT_BULLY, INTERACT_GRABBABLE, MARIO_marioObj, OBJ_oMoveAngleYaw,
    SURFACE_CAMERA_BOUNDARY, addrs,
};
use obrrt_core::target::{
    BoundDirective, BoundKind, Point, TargetVolume, Volume, add, dot, scale, sub,
};
use obrrt_core::{Eta, GaBudget, GamePad, Mem, Obj, Objective, St, dist, frames_for, geo};

const MARGIN: f32 = 0.125;
const TAU: f32 = std::f32::consts::TAU;
const PUSH_WINDOW: u32 = 32;

#[derive(Clone, Copy)]
struct Barrier {
    center: Point,
    tangent: Point,
    normal: Point,
    half: Point,
}

impl Barrier {
    fn new(target: &TargetVolume) -> Option<Self> {
        let Volume::Box { center, axes, half } = target.explicit()? else {
            return None;
        };
        if !matches!(target, TargetVolume::Slab { .. }) || axes[2][1] != 0. {
            return None;
        }
        Some(Self {
            center,
            tangent: axes[0],
            normal: axes[2],
            half,
        })
    }

    fn side(&self, pos: Point) -> f32 {
        dot(sub(pos, self.center), self.normal)
    }

    fn in_face(&self, p: Point) -> bool {
        (p[1] - self.center[1]).abs() <= self.half[1]
            && dot(sub(p, self.center), self.tangent).abs() <= self.half[0]
    }

    fn crossing(&self, from: Point, to: Point) -> Option<Point> {
        let (a, b) = (self.side(from), self.side(to));
        (a < 0. && b >= 0.).then(|| add(from, scale(sub(to, from), -a / (b - a))))
    }

    fn walls<'a>(&'a self, walls: &'a [geo::Tri]) -> impl Iterator<Item = &'a geo::Tri> {
        walls.iter().filter(|w| {
            let d = w.v.map(|v| self.side(v));
            let t = w.v.map(|v| dot(sub(v, self.center), self.tangent));
            w.kind as u32 != SURFACE_CAMERA_BOUNDARY
                && dot(w.n, self.normal).abs() > 0.5
                && d.iter().all(|&v| v.abs() <= self.half[2] + 1.)
                && t.iter().any(|&v| v >= -self.half[0])
                && t.iter().any(|&v| v <= self.half[0])
                && w.v.iter().any(|v| v[1] >= self.center[1] - self.half[1])
                && w.v.iter().any(|v| v[1] <= self.center[1] + self.half[1])
        })
    }
}

// The partition index wraps in a PU, but wall plane/projection tests use the
// original float X/Z. Only floor lookup uses the wrapped coordinates.
use super::quarter_step::{in_collision_cells, quarters};

fn wall_probe(pos: Point, wall: &geo::Tri, radius: f32) -> bool {
    if wall.kind as u32 == SURFACE_CAMERA_BOUNDARY
        || dot(sub(pos, wall.v[0]), wall.n).abs() > radius
    {
        return false;
    }
    projected_span(wall, pos[1]).is_some_and(|(axis, lo, hi)| (lo..=hi).contains(&pos[axis]))
}

/// Exact SM64 single-wall radial push (`find_wall_collisions` in `surface_collision.c`).
/// When `pos` lies within `[-radius, radius]` of `wall`'s plane and inside its dropped-axis
/// projection at `pos[1]`, SM64 pushes Mario horizontally along `wall.n` to distance `radius`.
pub(super) fn wall_push_once(pos: Point, wall: &geo::Tri, radius: f32) -> Option<(Point, f32)> {
    if wall.kind as u32 == SURFACE_CAMERA_BOUNDARY {
        return None;
    }
    let offset = dot(sub(pos, wall.v[0]), wall.n);
    if offset < -radius || offset > radius {
        return None;
    }
    let (axis, lo, hi) = projected_span(wall, pos[1])?;
    if !(lo..=hi).contains(&pos[axis]) {
        return None;
    }
    let push = radius - offset;
    let out = [
        pos[0] + wall.n[0] * push,
        pos[1],
        pos[2] + wall.n[2] * push,
    ];
    Some((out, push))
}

// SM64 drops X for X-projected walls and drops Z otherwise. It tests the
// projected triangle, with no radial collision against the exposed edge.
fn projected_span(wall: &geo::Tri, y: f32) -> Option<(usize, f32, f32)> {
    let axis = if wall.n[0].abs() > 0.707 { 2 } else { 0 };
    let (mut lo, mut hi) = (f32::INFINITY, f32::NEG_INFINITY);
    for i in 0..3 {
        let (a, b) = (wall.v[i], wall.v[(i + 1) % 3]);
        if a[1] == y {
            lo = lo.min(a[axis]);
            hi = hi.max(a[axis]);
        }
        if (a[1] < y && y < b[1]) || (b[1] < y && y < a[1]) {
            let x = a[axis] + (b[axis] - a[axis]) * ((y - a[1]) / (b[1] - a[1]));
            lo = lo.min(x);
            hi = hi.max(x);
        }
    }
    (lo <= hi).then_some((axis, lo, hi))
}

/// Frame velocity cone in world XZ. Minimum forward component is in units/frame.
#[derive(Clone, Debug)]
pub struct VelocityCone {
    pub axis: Point,
    pub min_normal: f32,
    pub cos_half_angle: f32,
}

impl VelocityCone {
    pub fn contains(&self, velocity: Point) -> bool {
        let normal = dot(velocity, self.axis);
        normal >= self.min_normal && normal >= self.cos_half_angle * velocity[0].hypot(velocity[2])
    }
}

#[derive(Clone, Debug)]
pub struct WallPreimage {
    pub pre_step: TargetVolume,
    pub velocity: Point,
    pub cone: VelocityCone,
    /// Quarter-step in the proposed movement frame, 1 through 4.
    pub quarter: u8,
    pub edge_overlap: Option<f32>,
    /// Radius of the largest probe that would hit the skipped wall face.
    /// Exposed-edge witnesses need only clear the slab itself.
    pub clearance: f32,
}

fn solve_step(
    barrier: Barrier,
    walls: &[geo::Tri],
    start: Point,
    velocity: Point,
    probes: [(f32, f32); 2],
) -> Option<WallPreimage> {
    let step = scale(velocity, 0.25);
    let vn = dot(step, barrier.normal);
    let speed = velocity[0].hypot(velocity[2]);
    if !speed.is_finite() || vn <= 0. || barrier.side(start) >= 0. {
        return None;
    }
    let edge_speed = (35. ..=65.).contains(&speed);
    if vn <= 2. * (barrier.half[2] + probes[0].1.min(probes[1].1)) && !edge_speed {
        return None;
    }
    let path = quarters(start, velocity);
    let end = path[4];
    if barrier.side(end) <= barrier.half[2] {
        return None;
    }
    let clear = |p| {
        in_collision_cells(p)
            && probes.iter().all(|&(y, r)| {
                !walls
                    .iter()
                    .any(|wall| wall_probe(add(p, [0., y, 0.]), wall, r))
            })
    };
    if !path[1..].iter().copied().all(clear) {
        return None;
    }
    for q in 1..=4 {
        let before = path[q as usize - 1];
        let after = path[q as usize];
        let Some(cross) = barrier.crossing(before, after) else {
            continue;
        };
        let mut overlap: Option<f32> = None;
        let mut face_radius: f32 = 0.;
        for (height, r) in probes {
            let sample = add(cross, [0., height, 0.]);
            if !barrier.in_face(sample) {
                continue;
            }
            // Intersect the actual triangle plane at this probe height. A
            // nearby wall with the wrong yaw or Y cannot validate a clip.
            for wall in barrier.walls(walls) {
                let origin = add(before, [0., height, 0.]);
                let denom = dot(step, wall.n);
                if denom.abs() < 0.001 {
                    continue;
                }
                let t = dot(sub(wall.v[0], origin), wall.n) / denom;
                if !(0. ..=1.).contains(&t) {
                    continue;
                }
                let hit = add(origin, scale(step, t));
                let Some((axis, lo, hi)) = projected_span(wall, hit[1]) else {
                    continue;
                };
                let gap = (lo - hit[axis]).max(hit[axis] - hi);
                if gap <= 0. {
                    face_radius = face_radius.max(r);
                }
                // Convert the dropped-axis gap back to distance along the
                // wall. At an exposed edge the usual radius overlaps here,
                // but neither discrete rectangular projection catches it.
                let along = if axis == 0 {
                    wall.n[2].abs()
                } else {
                    wall.n[0].abs()
                };
                let depth = r - gap / along;
                if gap > 0. && (5. ..=40.).contains(&depth) {
                    overlap = Some(overlap.map_or(depth, |old| old.max(depth)));
                }
            }
        }
        let extent = barrier.half[2] + face_radius;
        let high = face_radius > 0. && vn > 2. * extent;
        if !high && (!edge_speed || overlap.is_none()) {
            continue;
        }
        let space = if high {
            (-extent - barrier.side(before)).min(barrier.side(after) - extent)
        } else {
            (-barrier.side(before)).min(barrier.side(after))
        };
        if space <= MARGIN {
            continue;
        }

        // A small box around the analytic quarter-step witness. The actual
        // position and heading are checked again through the WASM rollout.
        let tolerance = (0.25 * space).min(0.5);
        let pre_step = TargetVolume::Slab {
            center: before,
            normal: barrier.normal,
            half_extents: [tolerance; 3],
        };
        let min_normal = if high {
            4. * (extent - barrier.side(before) + MARGIN)
        } else {
            4. * (-barrier.side(before) + MARGIN)
        };
        let cone = VelocityCone {
            axis: barrier.normal,
            min_normal,
            cos_half_angle: (min_normal / speed).clamp(0., 1.),
        };
        return Some(WallPreimage {
            pre_step,
            velocity,
            cone,
            quarter: q,
            edge_overlap: overlap.filter(|_| !high),
            clearance: if high { face_radius } else { 0. },
        });
    }
    None
}

#[derive(Clone, Debug)]
pub struct ConvexCornerBoost {
    pub pre_step: TargetVolume,
    pub entry: Point,
    pub exit: Point,
    pub boost_vec: Point,
    pub boost_dist: f32,
    pub quarter: u8,
    pub velocity: Point,
    pub cone: VelocityCone,
}

/// Solve the 2x2 horizontal intersection of two wall planes at offsets `(d1, d2)`:
///   n1.x * x + n1.z * z = dot(v1, n1) + d1
///   n2.x * x + n2.z * z = dot(v2, n2) + d2
fn intersect_wall_planes_xz(w1: &geo::Tri, d1: f32, w2: &geo::Tri, d2: f32, y: f32) -> Option<Point> {
    let det = w1.n[0] * w2.n[2] - w1.n[2] * w2.n[0];
    if det.abs() < 0.05 {
        return None;
    }
    let rhs1 = w1.v[0][0] * w1.n[0] + w1.v[0][2] * w1.n[2] + d1;
    let rhs2 = w2.v[0][0] * w2.n[0] + w2.v[0][2] * w2.n[2] + d2;
    let x = (rhs1 * w2.n[2] - rhs2 * w1.n[2]) / det;
    let z = (w1.n[0] * rhs2 - w2.n[0] * rhs1) / det;
    (x.is_finite() && z.is_finite()).then_some([x, y, z])
}

/// Invert convex-corner wall-push boosts: grazing a convex corner formed by two
/// adjacent non-parallel walls `w1 -> w2` triggers sequential SM64 wall pushes
/// `(r - off1) * n1 + (r - off2) * n2`, yielding a 1-frame outward displacement
/// boost (up to ~144u on a 45° alcove corner like TTC S3).
pub fn solve_convex_corner_boost(
    walls: &[geo::Tri],
    st: &St,
    min_boost: f32,
    desired_dir: Option<Point>,
) -> Vec<ConvexCornerBoost> {
    let air = st.action_has(ACT_FLAG_AIR);
    let probes = if air {
        [(150., 50.), (30., 50.)]
    } else {
        [(60., 50.), (30., 24.)]
    };
    let max_speed = st.forward_vel.abs().max(48.) + 24.;
    let desired_norm = desired_dir.and_then(|d| {
        let len = d[0].hypot(d[2]);
        (len > 1e-4).then_some([d[0] / len, 0., d[2] / len])
    });
    let mut out: Vec<ConvexCornerBoost> = Vec::new();
    for (i, w1) in walls.iter().enumerate() {
        if w1.kind as u32 == SURFACE_CAMERA_BOUNDARY {
            continue;
        }
        let n1_len = w1.n[0].hypot(w1.n[2]);
        if n1_len < 0.9 {
            continue;
        }
        // The first probe must reach w1 before either wall can push Mario.
        // Reject distant planes before considering the quadratic wall pairs.
        if probes.iter().all(|&(height, radius)| {
            let torso = add(st.pos, [0., height, 0.]);
            dot(sub(torso, w1.v[0]), w1.n).abs() > max_speed * n1_len + radius + MARGIN
        }) {
            continue;
        }
        for (j, w2) in walls.iter().enumerate() {
            if i == j || w2.kind as u32 == SURFACE_CAMERA_BOUNDARY {
                continue;
            }
            let n2_len = w2.n[0].hypot(w2.n[2]);
            if n2_len < 0.9 {
                continue;
            }
            let ndot = (w1.n[0] * w2.n[0] + w1.n[2] * w2.n[2]) / (n1_len * n2_len);
            // Convex/angled corners (exclude parallel faces and opposite thin pinch walls).
            if !(-0.75..=0.96).contains(&ndot) {
                continue;
            }
            for &(probe_h, r) in &probes {
                let y = st.pos[1] + probe_h;
                if projected_span(w1, y).is_none() || projected_span(w2, y).is_none() {
                    continue;
                }
                // Sample deep-graze entry offsets on w1 and post-push offsets on w2.
                for d1 in [-r + 2., -0.75 * r, -0.4 * r] {
                    let push1 = r - d1;
                    for d2_after in [-r + 2., -0.5 * r, 0., 0.25 * r] {
                        // After w1 pushes by `push1 * n1`, offset on w2 shifts by `push1 * dot(n1, n2)`.
                        let d2_before = d2_after - push1 * (w1.n[0] * w2.n[0] + w1.n[2] * w2.n[2]);
                        let Some(p0_probe) = intersect_wall_planes_xz(w1, d1, w2, d2_before, y) else {
                            continue;
                        };
                        if !in_collision_cells(p0_probe) {
                            continue;
                        }
                        let Some((p1_probe, _)) = wall_push_once(p0_probe, w1, r) else {
                            continue;
                        };
                        let Some((p2_probe, _)) = wall_push_once(p1_probe, w2, r) else {
                            continue;
                        };
                        if !in_collision_cells(p2_probe) {
                            continue;
                        }
                        let entry = [p0_probe[0], st.pos[1], p0_probe[2]];
                        let exit = [p2_probe[0], st.pos[1], p2_probe[2]];
                        let boost_vec = sub(exit, entry);
                        let boost_dist = boost_vec[0].hypot(boost_vec[2]);
                        if boost_dist < min_boost {
                            continue;
                        }
                        if let Some(dir) = desired_norm
                            && dot(boost_vec, dir) <= 0.
                        {
                            continue;
                        }
                        let ray = sub(entry, st.pos);
                        let d_entry = ray[0].hypot(ray[2]);
                        if d_entry < MARGIN {
                            continue;
                        }
                        // Pick the earliest quarter step q in 1..=4 that reaches `entry` within feasible speed.
                        for q in 1u8..=4 {
                            let req_speed = 4. * d_entry / q as f32;
                            if req_speed > max_speed {
                                continue;
                            }
                            let vel = [
                                ray[0] * (4. / q as f32),
                                if air { st.vel[1] } else { 0. },
                                ray[2] * (4. / q as f32),
                            ];
                            let axis = [ray[0] / d_entry, 0., ray[2] / d_entry];
                            let cone = VelocityCone {
                                axis,
                                min_normal: (req_speed - 2.).max(MARGIN),
                                cos_half_angle: 0.96,
                            };
                            let pre_step = TargetVolume::Box {
                                min: sub(entry, [2., 4., 2.]),
                                max: add(entry, [2., 4., 2.]),
                            };
                            if !out.iter().any(|old| {
                                old.quarter == q
                                    && dist(old.entry, entry) < 4.
                                    && dist(old.exit, exit) < 4.
                            }) {
                                out.push(ConvexCornerBoost {
                                    pre_step,
                                    entry,
                                    exit,
                                    boost_vec,
                                    boost_dist,
                                    quarter: q,
                                    velocity: vel,
                                    cone,
                                });
                            }
                            break;
                        }
                    }
                }
            }
        }
    }
    out.sort_by(|a, b| {
        let sa = desired_norm.map_or(a.boost_dist, |d| dot(a.boost_vec, d));
        let sb = desired_norm.map_or(b.boost_dist, |d| dot(b.boost_vec, d));
        sb.total_cmp(&sa)
    });
    out.truncate(8);
    out
}

/// Invert a wall crossing from the live horizontal velocity, or aim a
/// same-speed ray whose plane intersection overlaps an exposed triangle edge.
/// Ground velocity is scaled by the floor cosine before the quarter-step.
pub fn solve_wallclip(target: &TargetVolume, walls: &[geo::Tri], st: &St) -> Vec<WallPreimage> {
    let Some(barrier) = Barrier::new(target) else {
        return vec![];
    };
    let air = st.action_has(ACT_FLAG_AIR);
    let probes = if air {
        [(150., 50.), (30., 50.)]
    } else {
        [(30., 24.), (60., 50.)]
    };
    let ground_cos = if air || st.floor_normal[1] <= 0. {
        1.
    } else {
        st.floor_normal[1]
    };
    let vy = if air { st.vel[1] } else { 0. };
    let mut candidates = Vec::new();
    let current = [
        [st.vel[0], vy, st.vel[2]],
        [st.slide_vel[0], vy, st.slide_vel[1]],
        [
            st.forward_vel * cannon::sins(st.yaw as i32),
            vy,
            st.forward_vel * cannon::coss(st.yaw as i32),
        ],
    ];
    let mut push = |v: Point| {
        let v = [v[0] * ground_cos, v[1], v[2] * ground_cos];
        if candidates
            .iter()
            .any(|p: &WallPreimage| dist(p.velocity, v) < 0.1)
        {
            return;
        }
        if let Some(p) = solve_step(barrier, walls, st.pos, v, probes) {
            candidates.push(p);
        }
    };
    push(current[0]);
    if !air {
        push(current[1]);
    }
    push(current[2]);
    if (35. ..=65.).contains(&st.forward_vel.abs()) && (-65. ..0.).contains(&barrier.side(st.pos)) {
        for wall in barrier.walls(walls) {
            for (height, radius) in probes {
                let y = st.pos[1] + height;
                let Some((axis, lo, hi)) = projected_span(wall, y) else {
                    continue;
                };
                let other = 2 - axis;
                for (edge, sign) in [(lo, -1.), (hi, 1.)] {
                    let mut hit = wall.v[0];
                    hit[1] = y;
                    hit[axis] = edge + sign * (radius - 15.) * wall.n[other].abs();
                    hit[other] -= dot(sub(hit, wall.v[0]), wall.n) / wall.n[other];
                    let ray = sub(hit, st.pos);
                    let len = ray[0].hypot(ray[2]);
                    if (MARGIN..=65.).contains(&len) {
                        let k = st.forward_vel.abs() / len;
                        push([ray[0] * k, vy, ray[2] * k]);
                    }
                }
            }
        }
    }
    // Convex-corner wall-push boost crossing: if grazing a nearby convex corner
    // pushes Mario cleanly across the barrier slab in one frame, expose it as a WallPreimage.
    if barrier.side(st.pos) < 0. {
        for boost in solve_convex_corner_boost(walls, st, 60., Some(barrier.normal)) {
            if barrier.side(boost.exit) > barrier.half[2]
                && barrier
                    .crossing(st.pos, boost.exit)
                    .is_some_and(|hit| barrier.in_face(add(hit, [0., 60., 0.])))
                && !candidates
                    .iter()
                    .any(|p| dist(p.velocity, boost.velocity) < 0.5)
            {
                candidates.push(WallPreimage {
                    pre_step: boost.pre_step,
                    velocity: boost.velocity,
                    cone: boost.cone,
                    quarter: boost.quarter,
                    edge_overlap: Some(boost.boost_dist),
                    clearance: 0.,
                });
            }
        }
    }
    candidates
}

#[derive(Clone, Debug)]
pub struct PusherPlacement {
    pub actor_volume: TargetVolume,
    pub actor_pos: Point,
    /// A Chuckya must face away from Mario for its radial-push branch.
    /// For actors with no facing constraint this preserves the live move yaw.
    pub actor_yaw: i16,
    pub exit: Point,
    pub displacement: f32,
}

fn yaw(dir: Point) -> i16 {
    (dir[0].atan2(dir[2]) * (65536. / TAU)).round() as i32 as i16
}

fn push_yaw(dir: Point) -> i16 {
    let (x, z) = (dir[0].abs(), dir[2].abs());
    let index = (1024. * x.min(z) / x.max(z)).round();
    let octant = ((index / 1024.).atan() * (65536. / TAU)).round() as i16;
    let first = if x <= z { octant } else { 0x4000 - octant };
    match (dir[0] < 0., dir[2] < 0.) {
        (false, false) => first,
        (true, false) => -first,
        (false, true) => i16::MIN.wrapping_sub(first),
        (true, true) => i16::MIN.wrapping_add(first),
    }
}

fn yaw_vector(a: i16) -> Point {
    [cannon::sins(a as i32), 0., cannon::coss(a as i32)]
}

#[derive(Clone, Copy)]
struct PushContact {
    mario_pos: Point,
    mario_yaw: i16,
    mario_hitbox: (f32, f32, f32),
    actor_pos: Point,
    actor_hitbox: (f32, f32, f32),
    padding: f32,
}

impl PushContact {
    fn exit(self) -> Option<Point> {
        let (mr, mh, md) = self.mario_hitbox;
        let (ar, ah, ad) = self.actor_hitbox;
        let mario_bottom = self.mario_pos[1] - md;
        let actor_bottom = self.actor_pos[1] - ad;
        let ray = sub(self.mario_pos, self.actor_pos);
        let distance = ray[0].hypot(ray[2]);
        let radial = mr + ar + self.padding;
        if !(distance < radial
            && distance < mr + ar
            && mario_bottom + mh >= actor_bottom
            && actor_bottom + ah >= mario_bottom)
        {
            return None;
        }
        let angle = if distance == 0. {
            self.mario_yaw
        } else {
            push_yaw(ray)
        };
        let mut exit = add(self.actor_pos, scale(yaw_vector(angle), radial));
        exit[1] = self.mario_pos[1];
        Some(exit)
    }
}

/// Solve the actor center A = P - d*u on a feasible push ray. The engine maps
/// Mario's center P to A + R*u with R = actor radius + Mario radius + padding.
/// Intersect the radial distance with both the required normal displacement
/// and clearance beyond the far face. Try the live radial ray first.
pub fn solve_pusher(
    target: &TargetVolume,
    walls: &[geo::Tri],
    mario: &St,
    mario_hitbox: (f32, f32, f32),
    actor: &Obj,
    actor_hitbox: (f32, f32, f32),
    move_yaw: i16,
) -> Option<PusherPlacement> {
    let barrier = Barrier::new(target)?;
    if barrier.side(mario.pos) > -barrier.half[2]
        || actor.held_state != 0
        || actor.intangible_timer != 0
    {
        return None;
    }
    let (padding, facing) = match actor.interact_type {
        INTERACT_GRABBABLE if actor.bhv_name() != "bhvBowser" => {
            (-5., actor.bhv_name() == "bhvChuckya")
        }
        INTERACT_BULLY => (5., false),
        // Bounce-top Goombas and breakable/surface-only boxes do not call
        // push_mario_out_of_object. Grabbable small boxes do.
        _ => return None,
    };
    let solve = |pos: Point, yaw: i16| {
        let exit = PushContact {
            mario_pos: mario.pos,
            mario_yaw: mario.yaw,
            mario_hitbox,
            actor_pos: pos,
            actor_hitbox,
            padding,
        }
        .exit()?;
        let displacement = barrier.side(exit) - barrier.side(mario.pos);
        let crossing = barrier.crossing(mario.pos, exit)?;
        if displacement < 2. * barrier.half[2] + mario_hitbox.0
            || barrier.side(exit) <= barrier.half[2] + 50.
            || !barrier.in_face(add(crossing, [0., 60., 0.]))
            || !in_collision_cells(exit)
            || walls
                .iter()
                .any(|w| wall_probe(add(exit, [0., 60., 0.]), w, 50.))
        {
            return None;
        }
        Some(PusherPlacement {
            actor_volume: TargetVolume::Box {
                min: sub(pos, [0.25; 3]),
                max: add(pos, [0.25; 3]),
            },
            actor_pos: pos,
            actor_yaw: yaw,
            exit,
            displacement,
        })
    };
    let ray = sub(mario.pos, actor.pos);
    let live_angle = if ray[0] == 0. && ray[2] == 0. {
        mario.yaw
    } else {
        push_yaw(ray)
    };
    if (!facing || move_yaw.wrapping_sub(live_angle).unsigned_abs() >= 0x2aaa)
        && let Some(placement) = solve(actor.pos, move_yaw)
    {
        return Some(placement);
    }

    let (mr, mh, md) = mario_hitbox;
    let (ar, ah, ad) = actor_hitbox;
    let radial = mr + ar + padding;
    let required = (2. * barrier.half[2] + mr).max(barrier.half[2] + 50. - barrier.side(mario.pos));
    let min_y = mario.pos[1] - md - ah + ad + MARGIN;
    let max_y = mario.pos[1] - md + mh + ad - MARGIN;
    if !min_y.is_finite() || !max_y.is_finite() || min_y > max_y {
        return None;
    }
    let actor_y = actor.pos[1].clamp(min_y, max_y);
    [live_angle, yaw(barrier.normal)]
        .into_iter()
        .filter_map(|angle| {
            let dir = yaw_vector(angle);
            let alignment = dot(dir, barrier.normal);
            if alignment <= 0. {
                return None;
            }
            let limit = (mr + ar).min(radial - (required + 1.) / alignment);
            if limit <= MARGIN {
                return None;
            }
            let distance = dot(ray, dir).clamp(MARGIN, limit);
            let mut pos = sub(mario.pos, scale(dir, distance));
            pos[1] = actor_y;
            solve(
                pos,
                if facing {
                    angle.wrapping_add(i16::MIN)
                } else {
                    move_yaw
                },
            )
        })
        .min_by(|a, b| dist(a.actor_pos, actor.pos).total_cmp(&dist(b.actor_pos, actor.pos)))
}

struct Clip {
    zone: (u16, u8),
    kind: BoundKind,
    weight: f64,
    barrier: Barrier,
    plans: Vec<WallPreimage>,
    pusher: Option<Pusher>,
    next_target: Option<Volume>,
}

struct Pusher {
    actor: Obj,
    placement: PusherPlacement,
    contact: PushContact,
    faces_away: bool,
}

impl Clip {
    fn actor<'a>(&self, st: &'a St) -> Option<&'a Obj> {
        let source = &self.pusher.as_ref()?.actor;
        st.objects().iter().find(|o| {
            o.slot == source.slot
                && o.id == source.id
                && o.intangible_timer == 0
                && o.held_state == 0
        })
    }

    fn push_eta(&self, st: &St, start: &St, mem: &mut Mem) -> Eta {
        let pusher = self.pusher.as_ref().unwrap();
        let placement = &pusher.placement;
        let radius = pusher.contact.mario_hitbox.0;
        if mem.flags == 1 {
            let prev = [mem.f[0] as f32, st.pos[1], mem.f[1] as f32];
            let expected = [mem.f[2] as f32, st.pos[1], mem.f[3] as f32];
            if self.barrier.side(st.pos) - self.barrier.side(prev)
                >= 2. * self.barrier.half[2] + radius
                && self.barrier.side(st.pos) > self.barrier.half[2] + 50.
                && st.hdist(expected) <= 16.
            {
                return Eta::Done;
            }
        }
        let Some(actor) = self.actor(st) else {
            return Eta::Lost;
        };
        if st.frame.saturating_sub(start.frame) >= PUSH_WINDOW || dist(st.pos, start.pos) > 12. {
            return Eta::Lost;
        }
        mem.flags = 0;
        let contact = PushContact {
            mario_pos: st.pos,
            mario_yaw: st.yaw,
            actor_pos: actor.pos,
            ..pusher.contact
        };
        let ray = sub(st.pos, actor.pos);
        let faces_mario = (actor.yaw as i16).wrapping_sub(yaw(ray)).unsigned_abs() < 0x2aaa;
        if (!pusher.faces_away || !faces_mario)
            && let Some(exit) = contact.exit()
            && self.barrier.side(exit) - self.barrier.side(st.pos)
                >= 2. * self.barrier.half[2] + radius
            && self.barrier.side(exit) > self.barrier.half[2] + 50.
            && self
                .barrier
                .crossing(st.pos, exit)
                .is_some_and(|hit| self.barrier.in_face(add(hit, [0., 60., 0.])))
        {
            mem.f = [
                st.pos[0] as f64,
                st.pos[2] as f64,
                exit[0] as f64,
                exit[2] as f64,
            ];
            mem.flags = 1;
        }
        let expected = placement.actor_volume.explicit().unwrap();
        let miss = dist(actor.pos, expected.project(actor.pos));
        Eta::Frames(1. + frames_for(miss))
    }
}

impl Objective for Clip {
    fn kind(&self) -> &'static str {
        self.kind.name()
    }
    fn allows_spatial_snap(&self) -> bool {
        false
    }
    fn key(&self) -> String {
        format!("{} {:?} {:?}", self.kind(), self.zone, self.barrier.center)
    }
    fn obj_weight(&self, _: &St) -> f64 {
        self.weight
    }
    fn needs_objects(&self) -> bool {
        self.pusher.is_some()
    }
    fn done_frames(&self, st: &St, _: &Mem) -> f64 {
        self.next_target.as_ref().map_or(0., |v| super::solver::rollout_cost(st, v))
    }
    fn base_criteria(&self, st: &St) -> bool {
        st.zone() == self.zone
            && st.controllable()
            && self
                .pusher
                .as_ref()
                .is_none_or(|_| self.actor(st).is_some())
    }
    fn eta(&self, st: &St, start: &St, mem: &mut Mem) -> Eta {
        if st.zone() != self.zone {
            return Eta::Lost;
        }
        if self.pusher.is_some() {
            return self.push_eta(st, start, mem);
        }
        if st.frame == start.frame {
            return Eta::Frames(1.);
        }
        let delta = sub(st.pos, start.pos);
        if st.frame == start.frame.saturating_add(1)
            && self.plans.iter().any(|plan| {
                let volume = plan.pre_step.explicit().unwrap();
                // A subsequent quarter can stop against a different wall.
                // Recover the velocity for each possible completed step count.
                let matching_step = (plan.quarter..=4).any(|steps| {
                    let per_step = scale(delta, 1. / steps as f32);
                    let before = add(start.pos, scale(per_step, (plan.quarter - 1) as f32));
                    dist(before, volume.project(before)) <= 2.
                        && plan.cone.contains(scale(per_step, 4.))
                });
                self.barrier.crossing(start.pos, st.pos).is_some_and(|hit| {
                    let h = if start.action_has(ACT_FLAG_AIR) {
                        [30., 150.]
                    } else {
                        [30., 60.]
                    };
                    h.into_iter()
                        .any(|y| self.barrier.in_face(add(hit, [0., y, 0.])))
                }) && self.barrier.side(st.pos) > self.barrier.half[2] + plan.clearance
                    && matching_step
            })
        {
            Eta::Done
        } else {
            Eta::Lost
        }
    }
    fn ga_budget(&self) -> Option<GaBudget> {
        Some(GaBudget {
            population: 16,
            generations: 4,
            horizon: if self.pusher.is_some() {
                PUSH_WINDOW as usize
            } else {
                1
            },
        })
    }
    fn gen0_seeds(&self, st: &St) -> Vec<Vec<GamePad>> {
        let neutral = GamePad::new(0, 0, 0);
        if self.pusher.is_some() {
            return vec![vec![neutral; PUSH_WINDOW as usize]];
        }
        let mut seeds = vec![vec![neutral]];
        for plan in &self.plans {
            let (x, y) = stick_dir(st, yaw(plan.velocity) as f32 * TAU / 65536.);
            let mut pad = GamePad::new(0, x, y);
            if st.action_has(ACT_FLAG_AIR)
                && let Some(air) = solver::drift(
                    st,
                    add(st.pos, plan.velocity),
                    1.,
                    st.forward_vel,
                    st.action == 0x03000888,
                    st.yaw,
                )
            {
                pad = air;
            }
            if !seeds.iter().any(|s| s[0] == pad) {
                seeds.push(vec![pad]);
            }
        }
        seeds
    }
}

pub(super) fn bind(st: &St, mem: &[u8], binding: &BoundDirective) -> Option<Box<dyn Objective>> {
    let barrier = Barrier::new(&binding.target)?;
    if !st.controllable() || barrier.side(st.pos) >= 0. {
        return None;
    }
    if matches!(binding.kind, BoundKind::Wallclip) {
        // A one-frame crossing can use current movement or the corner
        // solver's entry speed plus two pushes of at most two radii each.
        let reach = (st.forward_vel.abs().max(48.) + 24. + 4. * 50.)
            .max(st.vel[0].hypot(st.vel[2]))
            .max(st.slide_vel[0].hypot(st.slide_vel[1]));
        let along = dot(sub(st.pos, barrier.center), barrier.tangent).abs();
        if -barrier.side(st.pos) > reach + MARGIN || along > barrier.half[0] + reach + MARGIN {
            return None;
        }
    }
    geo::want_static_floors();
    geo::observe_floors(mem, st);
    let collision = Collision::from_memory(st, mem);
    let mut clip = Clip {
        zone: st.zone(),
        kind: binding.kind,
        weight: binding.weight,
        barrier,
        plans: Vec::new(),
        pusher: None,
        next_target: binding.next_target.as_ref().and_then(TargetVolume::explicit),
    };
    let on_floor = |[x, y, z]: Point| geo::find_floor_live(mem, x, y, z).is_some();
    if matches!(binding.kind, BoundKind::Wallclip) {
        clip.plans = solve_wallclip(&binding.target, &collision.walls, st);
        clip.plans.retain(|plan| {
            let path = quarters(st.pos, plan.velocity);
            // A corner boost changes velocity at contact. Only the straight
            // slab skip has a known continuation through quarter four.
            let last = if plan.clearance == 0. { plan.quarter } else { 4 };
            path[1..=last as usize].iter().copied().all(|p| {
                if plan.clearance == 0. {
                    on_floor(p)
                } else {
                    clear_live_sample(mem, p, st.action_has(ACT_FLAG_AIR))
                }
            })
        });
        if clip.plans.is_empty() {
            return None;
        }
    } else {
        barrier.walls(&collision.walls).next()?;
        let mario = resolve::pointer(mem, addrs().gMarioStates as usize + MARIO_marioObj)?;
        let hitbox = resolve::hitbox(mem, mario)?;
        clip.pusher = Some(
            st.objects()
                .iter()
                .filter(|o| st.hdist(o.pos) < 600. && binding.actor_slot.is_none_or(|slot| slot == o.slot))
                .filter_map(|o| {
                    let address = resolve::object_address(o);
                    let actor_hitbox = resolve::hitbox(mem, address)?;
                    let move_yaw = resolve::word(mem, address + OBJ_oMoveAngleYaw)? as i16;
                    let placement = solve_pusher(
                        &binding.target,
                        &collision.walls,
                        st,
                        hitbox,
                        o,
                        actor_hitbox,
                        move_yaw,
                    )?;
                    on_floor(placement.exit).then(|| Pusher {
                        actor: o.clone(),
                        placement,
                        contact: PushContact {
                            mario_pos: st.pos,
                            mario_yaw: st.yaw,
                            mario_hitbox: hitbox,
                            actor_pos: o.pos,
                            actor_hitbox,
                            padding: if o.interact_type == INTERACT_BULLY {
                                5.
                            } else {
                                -5.
                            },
                        },
                        faces_away: o.bhv_name() == "bhvChuckya",
                    })
                })
                .min_by(|a, b| {
                    dist(a.actor.pos, a.placement.actor_pos)
                        .total_cmp(&dist(b.actor.pos, b.placement.actor_pos))
                })?,
        );
    }
    Some(Box::new(clip))
}

// Check the proposed straight skip against the actual per-cell wall order.
fn clear_live_sample(mem: &[u8], p: Point, air: bool) -> bool {
    let q = super::quarter_step::probe_live(mem, p, air);
    q.floor.is_some() && q.first.count == 0 && q.second.count == 0
}

#[cfg(test)]
mod tests {
    use super::*;
    use obrrt_core::layout::{ACT_IDLE, INTERACT_BOUNCE_TOP, INTERACT_BREAKABLE};
    use obrrt_core::{ObjId, bhv_addr};

    fn slab(half_thickness: f32) -> TargetVolume {
        TargetVolume::Slab {
            center: [0., 120., 0.],
            normal: [0., 0., 1.],
            half_extents: [400., 120., half_thickness],
        }
    }

    fn face(z: f32) -> [geo::Tri; 2] {
        let a = [-100., 0., z];
        let b = [100., 0., z];
        let c = [100., 240., z];
        let d = [-100., 240., z];
        [[a, b, c], [a, c, d]].map(|v| geo::Tri {
            v,
            n: [0., 0., 1.],
            kind: 0,
            room: 0,
        })
    }

    fn state(pos: Point, velocity: Point, airborne: bool) -> St {
        St {
            frame: 100,
            pos,
            vel: velocity,
            forward_vel: velocity[2],
            action: if airborne { 0x03000888 } else { ACT_IDLE },
            menu_mode: -1,
            dialog: -1,
            ..Default::default()
        }
    }

    #[test]
    fn wallclip_inverts_a_strict_slab_skip_and_checks_all_quarters() {
        let target = slab(5.);
        let walls: Vec<_> = face(-5.).into_iter().chain(face(5.)).collect();
        let start = state([0., 0., -180.], [0., 0., 480.], true);
        let [plan] = solve_wallclip(&target, &walls, &start).try_into().unwrap();
        let plan: WallPreimage = plan;
        assert_eq!(plan.quarter, 2);
        assert_eq!(plan.pre_step.explicit().unwrap().center(), [0., 0., -60.]);
        assert!(plan.cone.contains([0., 0., 480.]));
        assert!(!plan.cone.contains([450., 0., 400.]));
        assert!(!plan.cone.contains([0., 0., -480.]));
        assert!(plan.edge_overlap.is_none());
        let touching = state([0., 0., -55.], [0., 0., 440.], true);
        assert!(solve_wallclip(&target, &walls, &touching).is_empty());
        let mut blocked = walls;
        blocked.extend(face(-60.));
        assert!(solve_wallclip(&target, &blocked, &start).is_empty());
    }

    #[test]
    fn wallclip_admits_a_pu_jump_only_with_valid_wrapped_cells() {
        let step = 65536. + 128.;
        let st = state([0., 0., -65596.], [0., 0., 4. * step], true);
        let plans = solve_wallclip(&slab(5.), &face(0.), &st);
        assert_eq!(plans[0].quarter, 1);
        assert_eq!(plans[0].pre_step.explicit().unwrap().center(), st.pos);
        assert!(plans[0].cone.contains(st.vel));
        let off_partition = state(st.pos, [0., 0., 4. * (step + 8000.)], true);
        assert!(solve_wallclip(&slab(5.), &face(0.), &off_partition).is_empty());
    }

    #[test]
    fn wallclip_uses_projected_edge_overlap_and_ground_probe_heights() {
        let walls = face(0.);
        let start = state([125., 0., -6.], [0., 0., 48.], false);
        let plans = solve_wallclip(&slab(1.), &walls, &start);
        assert_eq!(plans[0].edge_overlap, Some(25.));
        assert_eq!(plans[0].quarter, 1);
        assert_eq!(plans[0].pre_step.explicit().unwrap().center(), start.pos);
        let near = state([95., 0., -6.], start.vel, false);
        assert!(
            solve_step(
                Barrier::new(&slab(1.)).unwrap(),
                &walls,
                near.pos,
                near.vel,
                [(30., 24.), (60., 50.)]
            )
            .is_none()
        );
        let low = walls.map(|mut w| {
            for v in &mut w.v {
                v[1] /= 6.;
            }
            w
        });
        let start = state([115., 0., -6.], start.vel, false);
        let plan = solve_step(
            Barrier::new(&slab(1.)).unwrap(),
            &low,
            start.pos,
            start.vel,
            [(30., 24.), (60., 50.)],
        )
        .unwrap();
        assert_eq!(plan.edge_overlap, Some(9.));

        let fast = state([0., 0., -31.], [0., 0., 248.], false);
        let [skip]: [WallPreimage; 1] = solve_wallclip(&slab(5.), &low, &fast).try_into().unwrap();
        assert_eq!(skip.clearance, 24.);
        assert!(skip.cone.contains(fast.vel));
    }

    fn actor(name: &str, ty: u32, pos: Point) -> Obj {
        let bhv = bhv_addr(name).unwrap();
        Obj {
            id: ObjId { bhv, home: [0; 3] },
            slot: 1,
            bhv,
            pos,
            home: [0.; 3],
            interact_type: ty,
            interact_status: 0,
            action: 0,
            health: 1,
            value: 0,
            loot_coins: 0,
            beh_params: 0,
            held_state: 0,
            intangible_timer: 0, timer: 0,
            yaw: 0,
            pitch_roll: [0; 2],
            pyramid_normal: [0., 1., 0.], pyramid_mario_on_platform: 0, forward_vel: 0.,
            raw_1ac: [0; 4],
        }
    }

    #[test]
    fn pusherclip_solves_position_and_yaw_from_live_hitboxes() {
        let st = state([0., 0., -30.], [0.; 3], false);
        let mario = (37., 160., 0.);
        let hitbox = (100., 90., 0.);
        for (name, interact) in [
            ("bhvBobomb", INTERACT_GRABBABLE),
            ("bhvMips", INTERACT_GRABBABLE),
            ("bhvChuckya", INTERACT_GRABBABLE),
            ("bhvSmallBully", INTERACT_BULLY),
            ("bhvBreakableBoxSmall", INTERACT_GRABBABLE),
        ] {
            let source = actor(name, interact, [0., 0., -300.]);
            let got = solve_pusher(&slab(5.), &face(0.), &st, mario, &source, hitbox, 0).unwrap();
            assert!(got.displacement >= 47.);
            assert!(got.exit[2] > 55.);
            assert_eq!(got.actor_volume.explicit().unwrap().center(), got.actor_pos);
            assert_eq!(
                got.actor_yaw,
                if name == "bhvChuckya" { i16::MIN } else { 0 }
            );
            let plan_actor = Obj {
                pos: got.actor_pos,
                ..source
            };
            let actual = solve_pusher(
                &slab(5.),
                &face(0.),
                &st,
                mario,
                &plan_actor,
                hitbox,
                got.actor_yaw,
            )
            .unwrap();
            assert_eq!(actual.exit, got.exit);
            assert_eq!(actual.actor_pos, got.actor_pos);
        }
    }

    #[test]
    fn pusherclip_rejects_short_and_non_radial_impulses() {
        let st = state([0., 0., -30.], [0.; 3], false);
        let target = slab(5.);
        let walls = face(0.);
        let mario = (37., 160., 0.);
        let hitbox = (100., 90., 0.);
        for (name, ty) in [
            ("bhvGoomba", INTERACT_BOUNCE_TOP),
            ("bhvBreakableBox", INTERACT_BREAKABLE),
        ] {
            let source = actor(name, ty, [0., 0., -31.]);
            assert!(solve_pusher(&target, &walls, &st, mario, &source, hitbox, 0).is_none());
        }
        let source = actor("bhvMips", INTERACT_GRABBABLE, [0., 0., -31.]);
        assert!(solve_pusher(&target, &walls, &st, mario, &source, (40., 75., 0.), 0).is_none());
        let mut blocked = walls.to_vec();
        blocked.extend(face(100.));
        assert!(solve_pusher(&target, &blocked, &st, mario, &source, hitbox, 0).is_none());
    }

    #[test]
    fn pusherclip_eta_confirms_only_a_matching_single_frame_displacement() {
        let mut start = state([0., 0., -30.], [0.; 3], false);
        let source = actor("bhvMips", INTERACT_GRABBABLE, [0., 0., -31.]);
        let target = slab(5.);
        let mario_hitbox = (37., 160., 0.);
        let actor_hitbox = (100., 90., 0.);
        let placement = solve_pusher(
            &target,
            &face(0.),
            &start,
            mario_hitbox,
            &source,
            actor_hitbox,
            0,
        )
        .unwrap();
        let exit = placement.exit;
        start.objects = Some(std::sync::Arc::new(vec![source.clone()]));
        let clip = Clip {
            kind: BoundKind::PusherClip,
            zone: start.zone(),
            weight: 1.,
            barrier: Barrier::new(&target).unwrap(),
            plans: vec![],
            next_target: None,
            pusher: Some(Pusher {
                contact: PushContact {
                    mario_pos: start.pos,
                    mario_yaw: start.yaw,
                    mario_hitbox,
                    actor_pos: source.pos,
                    actor_hitbox,
                    padding: -5.,
                },
                actor: source,
                placement,
                faces_away: false,
            }),
        };
        let mut mem = Mem::default();
        assert!(clip.base_criteria(&start));
        let mask = obrrt_core::ButtonConstraints::new(obrrt_core::buttons::A_BUTTON, 0).unwrap();
        let plans = clip.gen0_seeds_with_buttons(&start, mask);
        assert!(!plans.is_empty() && plans.iter().flatten().all(|p| p.button & mask.forbid == 0));
        assert_eq!(clip.eta(&start, &start, &mut mem), Eta::Frames(1.));
        let mut end = St {
            frame: start.frame + 1,
            pos: [0., 0., 45.],
            ..start.clone()
        };
        assert_eq!(clip.eta(&end, &start, &mut mem.clone()), Eta::Lost);
        end.pos = exit;
        assert_eq!(clip.eta(&end, &start, &mut Mem::default()), Eta::Lost);
        assert_eq!(clip.eta(&end, &start, &mut mem), Eta::Done);
    }

    #[test]
    fn clip_eta_requires_a_real_crossing_from_a_matching_preimage() {
        let start = state([0., 0., -180.], [0., 0., 480.], true);
        let slab = slab(5.);
        let clip = Clip {
            kind: BoundKind::Wallclip,
            zone: start.zone(),
            weight: 1.,
            barrier: Barrier::new(&slab).unwrap(),
            plans: solve_wallclip(&slab, &face(0.), &start),
            pusher: None,
            next_target: TargetVolume::Box {
                min: [-10., -10., 450.],
                max: [10., 10., 500.],
            }.explicit(),
        };
        let mut mem = Mem::default();
        let mask = obrrt_core::ButtonConstraints::new(obrrt_core::buttons::A_BUTTON, 0).unwrap();
        let plans = clip.gen0_seeds_with_buttons(&start, mask);
        assert!(!plans.is_empty() && plans.iter().flatten().all(|p| p.button & mask.forbid == 0));
        assert_eq!(clip.eta(&start, &start, &mut mem), Eta::Frames(1.));
        let mut end = start.clone();
        end.frame += 1;
        assert_eq!(clip.eta(&end, &start, &mut mem), Eta::Lost);
        end.pos = add(start.pos, start.vel);
        assert_eq!(clip.eta(&end, &start, &mut mem), Eta::Done);
        end.slide_vel = [0., 35.];
        let aligned = clip.done_frames(&end, &mem);
        end.slide_vel = [35., 0.];
        assert!(aligned < clip.done_frames(&end, &mem));
        end.pos[0] += 300.;
        assert_eq!(clip.eta(&end, &start, &mut mem), Eta::Lost);
    }

    #[test]
    fn convex_corner_wall_push_boost_models_45_deg_alcove_burst() {
        // Two walls meeting at a 45° convex corner (like TTC S3's alcove):
        // w1: plane z = 0 with normal (0, 0, +1), spanning x in [-200, 0].
        // w2: 45° angled face with normal (+0.7071, 0, +0.7071) through (0, *, 0).
        let s = std::f32::consts::FRAC_1_SQRT_2;
        let w1 = geo::Tri {
            v: [[-200., 0., 0.], [40., 0., 0.], [40., 240., 0.]],
            n: [0., 0., 1.],
            kind: 0,
            room: 0,
        };
        let w2 = geo::Tri {
            v: [[-100., 0., 100.], [150., 0., -150.], [-100., 240., 100.]],
            n: [s, 0., s],
            kind: 0,
            room: 0,
        };
        let w2_hi = geo::Tri {
            v: [[150., 0., -150.], [150., 240., -150.], [-100., 240., 100.]],
            n: [s, 0., s],
            kind: 0,
            room: 0,
        };
        let walls = [w1.clone(), w2.clone(), w2_hi];
        // Mario approaches near the corner at ordinary run/LJ speed (~48u/f).
        let start = state([-10., 0., -60.], [0., 0., 48.], false);
        let boosts = solve_convex_corner_boost(&walls, &start, 120., Some([s, 0., s]));
        assert!(
            !boosts.is_empty(),
            "expected a >=120u 1-frame convex-corner push boost on a 45° alcove"
        );
        let best = &boosts[0];
        assert!(
            best.boost_dist >= 130. && best.boost_dist <= 185.,
            "unexpected boost magnitude: {}",
            best.boost_dist
        );
        assert!(best.quarter >= 1 && best.quarter <= 4);
        assert!(best.cone.contains(best.velocity));

        // Verify the two-step SM64 wall push directly reproduces `best.exit`.
        let p0 = [best.entry[0], start.pos[1] + 60., best.entry[2]];
        let (p1, push1) = wall_push_once(p0, &w1, 50.).expect("w1 must push");
        let (p2, push2) = wall_push_once(p1, &w2, 50.)
            .or_else(|| wall_push_once(p1, &walls[2], 50.))
            .expect("w2 must push");
        assert!(push1 > 50. && push2 > 20.);
        assert!(dist([p2[0], start.pos[1], p2[2]], best.exit) < 1e-3);

        // Parallel walls must NOT produce a convex corner boost.
        let parallel = [w1.clone(), w1];
        assert!(solve_convex_corner_boost(&parallel, &start, 60., None).is_empty());
    }
}

#[test]
fn moving_wall_blocks_a_straight_skip() {
    let m = super::quarter_step::moving_fixture();
    assert!(clear_live_sample(&m, [100., 0., 100.], true));
    assert!(!clear_live_sample(&m, [100., 0., 160.], true));
}
