//! Invert a frame of constant velocity between contacts. Positions accumulate
//! as f32, while only the floor lookup truncates and wraps to signed shorts.
use super::solver;
use obrrt_core::geo;
use obrrt_core::target::{Point, Volume, add, dot, scale, sub};

const PU: f32 = 65536.;

pub fn floor_cell(p: Point) -> [i16; 2] {
    [p[0], p[2]].map(|v| (v as i32) as i16)
}
pub fn in_collision_cells(p: Point) -> bool {
    p.iter().all(|v| v.is_finite()) && floor_cell(p).iter().all(|v| (-8192..8192).contains(v))
}

/// Return the actual world positions, including the start. This also works
/// with slide velocity and with a ground normal already applied to XZ.
pub fn quarters(start: Point, velocity: Point) -> [Point; 5] {
    let d = scale(velocity, 0.25);
    let mut p = [start; 5];
    for k in 1..=4 {
        p[k] = add(p[k - 1], d);
    }
    p
}

/// Index the 4096-entry sine table, reducing into the first quadrant before
/// rounding to f32 (in particular the cardinal directions are exact).
pub(super) fn direction(yaw: i16) -> Point {
    let i = ((yaw as u16) >> 4) as usize;
    let a = (i % 1024) as f64 * std::f64::consts::FRAC_PI_2 / 1024.;
    let (s, c) = (a.sin() as f32, a.cos() as f32);
    match i / 1024 {
        0 => [s, 0., c],
        1 => [c, 0., -s],
        2 => [-s, 0., -c],
        _ => [-c, 0., s],
    }
}

#[derive(Clone, Copy, Debug)]
pub struct QuarterStepSolution {
    pub hit_k: u8,
    /// Unsigned horizontal speed and direction of motion (not facing).
    pub speed: f32,
    pub yaw: i16,
    pub velocity: Point,
    pub landing: Point,
    pub pu: [i32; 2],
}

#[derive(Clone, Copy, Debug)]
pub struct Flight {
    pub vy: f32,
    pub speed: Option<(f32, f32)>,
    /// Repeat collision targets in parallel universes. Object triggers should
    /// stay in their original universe.
    pub repeat: bool,
}

impl Default for Flight {
    fn default() -> Self {
        Self {
            vy: 0.,
            speed: None,
            repeat: false,
        }
    }
}

// Clip the horizontal ray to the volume at the known height. Bounds are
// distances along the ray, before scaling back by 4/k.
fn interval(target: &Volume, delta: Point, d: Point) -> Option<(f32, f32)> {
    match *target {
        Volume::Cylinder { r, half_y, .. } => {
            if delta[1].abs() > half_y {
                return None;
            }
            let cross = delta[0] * d[2] - delta[2] * d[0];
            let h2 = r * r - cross * cross;
            if h2 < 0. {
                return None;
            }
            let along = dot(delta, d);
            Some((along - h2.sqrt(), along + h2.sqrt()))
        }
        Volume::Box { axes, half, .. } => {
            let (mut lo, mut hi) = (0f32, f32::INFINITY);
            for (axis, h) in axes.into_iter().zip(half) {
                let x = dot(delta, axis);
                let v = dot(d, axis);
                if v == 0. {
                    if x.abs() > h {
                        return None;
                    }
                } else {
                    let (a, b) = ((x - h) / v, (x + h) / v);
                    lo = lo.max(a.min(b));
                    hi = hi.min(a.max(b));
                    if lo > hi {
                        return None;
                    }
                }
            }
            Some((lo, hi))
        }
        Volume::Floor { .. } => None,
    }
}

/// Solve for an AABB or cylinder. With no speed limit, consider the local
/// target (or one QPU of speed in repeat mode). A predicate sees world
/// positions in order through the hit. Arbitrary predicates can reject all
/// witnesses: for continuous speeds we try the midpoint and both endpoints
/// of each feasible ray interval, not every point in its interior.
pub fn solve_quarter_step_hit(
    start: Point,
    target: &Volume,
    flight: Flight,
    clear: impl Fn(u8, Point) -> bool,
) -> Option<QuarterStepSolution> {
    solve(start, target, flight, Some, clear)
}

pub(super) fn solve(
    start: Point,
    target: &Volume,
    flight: Flight,
    aim: impl Fn(i16) -> Option<i16>,
    clear: impl Fn(u8, Point) -> bool,
) -> Option<QuarterStepSolution> {
    let (min, max) = flight
        .speed
        .unwrap_or((0., if flight.repeat { 4. * PU } else { f32::MAX }));
    if !(0. <= min && min <= max && max.is_finite() && flight.vy.is_finite())
        || !start.iter().all(|v| v.is_finite())
    {
        return None;
    }
    // A large fixed speed can cross many PUs. Instead of visiting a
    // quadratic number of images, intersect each discrete motion ray with
    // the periodic target at its four known radii.
    if flight.repeat && min == max && max >= 4. * PU {
        return fixed_pu_hit(start, target, max, flight.vy, aim, clear);
    }
    let center = target.center();
    let (radius, height) = match *target {
        Volume::Cylinder { r, half_y, .. } => (r, half_y),
        Volume::Box { half, axes, .. } => (
            half.iter().sum(),
            (0..3).map(|i| axes[i][1].abs() * half[i]).sum(),
        ),
        _ => return None,
    };
    let mut y = start[1];
    for k in 1..=4u8 {
        y += flight.vy * 0.25;
        if (center[1] - y).abs() > height {
            continue;
        }
        let t = k as f32 * 0.25;
        let images = |axis: usize| {
            if !flight.repeat {
                return 0..=0;
            }
            let base = start[axis] - center[axis];
            let span = max * t + radius;
            ((base - span) / PU).ceil() as i32..=((base + span) / PU).floor() as i32
        };
        for px in images(0) {
            for pz in images(2) {
                let offset = [px as f32 * PU, 0., pz as f32 * PU];
                let mut delta = sub(add(center, offset), start);
                delta[1] = center[1] - y;
                let distance = delta[0].hypot(delta[2]);
                if distance > max * t + radius || distance + radius < min * t {
                    continue;
                }
                let ideal = solver::angle(delta[0], delta[2]);
                // Bound the possible LUT indices by the angular extent of the target.
                let span = if distance <= radius {
                    2048
                } else {
                    ((radius / distance).asin() * 4096. / std::f32::consts::TAU).ceil() as i32 + 1
                };
                for j in 0..=2 * span {
                    let step = if j % 2 == 0 { j / 2 } else { -(j + 1) / 2 };
                    let Some(yaw) = aim(ideal.wrapping_add((step * 16) as i16)) else {
                        continue;
                    };
                    let d = direction(yaw);
                    let Some((a, b)) = interval(target, delta, d) else {
                        continue;
                    };
                    let lo = min.max(a / t);
                    let hi = max.min(b / t);
                    if lo > hi {
                        continue;
                    }
                    for speed in [lo + (hi - lo) * 0.5, lo, hi] {
                        let mut velocity = scale(d, speed);
                        velocity[1] = flight.vy;
                        let path = quarters(start, velocity);
                        let landing = path[k as usize];
                        if target.contains(sub(landing, offset))
                            && (1..=k).all(|q| {
                                let p = path[q as usize];
                                in_collision_cells(p) && clear(q, p)
                            })
                        {
                            return Some(QuarterStepSolution {
                                hit_k: k,
                                speed,
                                yaw,
                                velocity,
                                landing,
                                pu: [px, pz],
                            });
                        }
                        if lo == hi {
                            break;
                        }
                    }
                }
            }
        }
    }
    None
}

fn fixed_pu_hit(
    start: Point,
    target: &Volume,
    speed: f32,
    vy: f32,
    aim: impl Fn(i16) -> Option<i16>,
    clear: impl Fn(u8, Point) -> bool,
) -> Option<QuarterStepSolution> {
    let center = target.center();
    for hit_k in 1..=4 {
        for index in 0..4096 {
            let Some(yaw) = aim((index * 16 + 8) as i16) else {
                continue;
            };
            let mut velocity = scale(direction(yaw), speed);
            velocity[1] = vy;
            let path = quarters(start, velocity);
            let landing = path[hit_k as usize];
            let pu = [0, 2].map(|i| ((landing[i] - center[i]) / PU).round() as i32);
            let local = sub(landing, [pu[0] as f32 * PU, 0., pu[1] as f32 * PU]);
            if target.contains(local)
                && (1..=hit_k).all(|q| {
                    let p = path[q as usize];
                    in_collision_cells(p) && clear(q, p)
                })
            {
                return Some(QuarterStepSolution {
                    hit_k,
                    speed,
                    yaw,
                    velocity,
                    landing,
                    pu,
                });
            }
        }
    }
    None
}

#[derive(Clone, Copy, Debug)]
pub struct Stall {
    pub pos: Point,
    pub forward_vel: f32,
    pub yaw: i16,
    pub cam_yaw: i16,
    pub max_turn: u16,
}
#[derive(Clone, Copy, Debug)]
pub struct Release {
    pub pumps: u8,
    pub forward_vel: f32,
    pub facing: i16,
    pub stick: (i8, i8),
    pub hit: QuarterStepSolution,
}

/// Negative BLJ ladder, including a possible immediate release.
pub fn solve_blj_stall_release(
    stall: Stall,
    target: &Volume,
    max_pumps: u8,
    clear: impl Fn(u8, Point) -> bool,
) -> Option<Release> {
    if !stall.forward_vel.is_finite() || stall.forward_vel >= 0. {
        return None;
    }
    let mut fv = stall.forward_vel;
    for pumps in 0..=max_pumps {
        // Above this even a diagonal q1 exceeds the signed 32-bit
        // truncation range on at least one axis.
        if -fv > 4. * std::f32::consts::SQRT_2 * i32::MAX as f32 {
            break;
        }
        if let Some(plan) = release(
            Stall {
                forward_vel: fv,
                ..stall
            },
            target,
            pumps,
            fv,
            0.,
            true,
            &clear,
        ) {
            return Some(plan);
        }
        fv *= 1.5;
    }
    None
}

/// Also used after applying action-specific launch multipliers and drag.
pub(super) fn release(
    stall: Stall,
    target: &Volume,
    pumps: u8,
    fv: f32,
    vy: f32,
    repeat: bool,
    clear: impl Fn(u8, Point) -> bool,
) -> Option<Release> {
    if fv >= 0. {
        return None;
    }
    let turn = |motion: i16| {
        let face = motion.wrapping_add(i16::MIN);
        let (x, y, intended) = stick(face, stall.cam_yaw);
        let cap = i32::from(stall.max_turn);
        let diff = i32::from(intended.wrapping_sub(stall.yaw)).clamp(-cap, cap);
        (x, y, stall.yaw.wrapping_add(diff as i16))
    };
    let hit = solve(
        stall.pos,
        target,
        Flight {
            vy,
            speed: Some((-fv, -fv)),
            repeat,
        },
        |a| {
            let (_, _, face) = turn(a);
            let yaw = face.wrapping_add(i16::MIN);
            if yaw >> 4 == a >> 4 {
                return Some(yaw);
            }
            // The closest stick to an edge of the LUT bin may be just
            // outside it. Its midpoint finds a stick inside when possible.
            let (_, _, face) = turn((a & !15) | 8);
            let yaw = face.wrapping_add(i16::MIN);
            (yaw >> 4 == a >> 4).then_some(yaw)
        },
        clear,
    )?;
    let (x, y, facing) = turn(hit.yaw);
    Some(Release {
        pumps,
        forward_vel: stall.forward_vel,
        facing,
        stick: (x, y),
        hit,
    })
}

/// Invert the N64 dead zone and 1024-ratio atan table once for full sticks.
pub(super) fn stick(yaw: i16, cam: i16) -> (i8, i8, i16) {
    static TABLE: std::sync::OnceLock<Vec<(i16, i8, i8)>> = std::sync::OnceLock::new();
    let table = TABLE.get_or_init(|| {
        let mut t = Vec::new();
        for x in i8::MIN..=127 {
            for y in i8::MIN..=127 {
                let (a, b, m) = solver::adjust_n64_stick(x, y);
                if m < 64. {
                    continue;
                }
                let (mut a, mut b) = (a, -b);
                if a.abs() > b.abs() {
                    b = (b / a.abs() * 1024.).round();
                    a = a.signum() * 1024.
                } else {
                    a = (a / b.abs() * 1024.).round();
                    b = b.signum() * 1024.
                }
                t.push((solver::angle(a, b), x, y));
            }
        }
        t.sort_unstable();
        t.dedup_by_key(|e| e.0);
        t
    });
    let want = yaw.wrapping_sub(cam);
    let i = table.partition_point(|e| e.0 < want);
    let &(a, x, y) = [
        &table[i % table.len()],
        &table[(i + table.len() - 1) % table.len()],
    ]
    .into_iter()
    .min_by_key(|e| e.0.wrapping_sub(want).unsigned_abs())
    .unwrap();
    (x, y, cam.wrapping_add(a))
}

/// One unimpeded quarter-step sample. A collision invalidates the straight
/// trajectory, so callers modeling redirects should inspect both pushes.
pub struct LiveQuarter {
    pub first: geo::WallContacts,
    pub second: geo::WallContacts,
    pub floor: Option<geo::LiveHit>,
    pub ceil: Option<geo::LiveHit>,
}

pub fn probe_live(mem: &[u8], p: Point, air: bool) -> LiveQuarter {
    let [(h1, r1), (h2, r2)] = if air {
        [(150., 50.), (30., 50.)]
    } else {
        [(30., 24.), (60., 50.)]
    };
    let first = geo::mario_walls_live(mem, p, h1, r1);
    let second = geo::mario_walls_live(mem, first.pos, h2, r2);
    let [x, y, z] = second.pos;
    let floor = geo::find_floor_live(mem, x, y, z);
    let ceil = floor.and_then(|f| geo::find_ceil_live(mem, x, f.hit.y + 80., z));
    LiveQuarter {
        first,
        second,
        floor,
        ceil,
    }
}

/// Invert a straight, standing-height flight with no wall pushes or missing floor cells.
pub fn solve_quarter_step_hit_live(
    mem: &[u8],
    start: Point,
    target: &Volume,
    flight: Flight,
    air: bool,
) -> Option<QuarterStepSolution> {
    solve_quarter_step_hit(start, target, flight, |_, p| {
        let q = probe_live(mem, p, air);
        q.first.count == 0
            && q.second.count == 0
            && q.floor
                .is_some_and(|f| q.ceil.is_none_or(|c| c.hit.y > p[1].max(f.hit.y) + 160.))
    })
}

/// Resolve static/offline wall triangles at `pos + [0, offset_y, 0]` with `radius`,
/// mirroring SM64's `resolve_and_return_wall_collisions` (`surface_collision.c`).
pub fn resolve_walls_tri(
    mut pos: Point,
    walls: &[geo::Tri],
    offset_y: f32,
    radius: f32,
) -> (Point, usize) {
    let mut hits = 0usize;
    for w in walls {
        let probe = [pos[0], pos[1] + offset_y, pos[2]];
        if let Some((pushed, _)) = super::clip::wall_push_once(probe, w, radius) {
            pos[0] = pushed[0];
            pos[2] = pushed[2];
            hits += 1;
        }
    }
    (pos, hits)
}

/// Claim 2.2 ("207 Dive Recover" `1×1u` pocket) quarter-step exact inverse:
/// solves `(hit_k, yaw, speed)` so quarter-step `k ∈ 1..=4` lands inside the
/// `1×1u` `s16`-truncated pocket `[cx, cx+1] × [snap_floor_y-78, snap_floor_y] × [cz, cz+1]`
/// while earlier quarter-steps stay clear of `walls` (`r=50` at `y+30` and `y+150`).
pub fn solve_207_pocket_qstep(
    start: Point,
    pocket_corner_xz: [f32; 2],
    snap_floor_y: f32,
    flight: Flight,
    walls: &[geo::Tri],
) -> Option<QuarterStepSolution> {
    let target = Volume::cuboid(
        [pocket_corner_xz[0] + 0.5, snap_floor_y - 39.0, pocket_corner_xz[1] + 0.5],
        [0.5, 39.0, 0.5],
    );
    solve_quarter_step_hit(start, &target, flight, |_, p| {
        resolve_walls_tri(p, walls, 150.0, 50.0).1 == 0
            && resolve_walls_tri(p, walls, 30.0, 50.0).1 == 0
    })
}

/// Claim 1.9 (`1u` Steep-Slope Floor-Gap Dive-Climb) quarter-step exact inverse:
/// aligns `(hit_k, yaw, speed)` so quarter-step `k ∈ 1..=4` lands directly inside
/// the `1u` floor gap (critical at `fv=32` where each quarter-step jumps `8u`).
pub fn solve_steep_gap_qstep(
    start: Point,
    gap: &geo::SteepSlopeGap,
    flight: Flight,
) -> Option<QuarterStepSolution> {
    let hw = (gap.gap_width * 0.5).max(0.5);
    let target = Volume::cuboid(gap.pos, [hw, 40.0, hw]);
    solve_quarter_step_hit(start, &target, flight, |_, _| true)
}

/// Claim 1.5 (Double-Wall `200u` Seam) quarter-step exact inverse:
/// finds `(hit_k, yaw, speed)` landing in `seam_pos` where `y+150` misses all walls
/// while `y+30` contacts `>= 2` walls at the final quarter-step.
pub fn solve_double_wall_seam_qstep(
    start: Point,
    seam_pos: Point,
    flight: Flight,
    walls: &[geo::Tri],
) -> Option<QuarterStepSolution> {
    let target = Volume::Cylinder { center: seam_pos, r: 8.0, half_y: 25.0 };
    solve_quarter_step_hit(start, &target, flight, |_, p| {
        resolve_walls_tri(p, walls, 150.0, 50.0).1 == 0
    })
    .filter(|sol| resolve_walls_tri(sol.landing, walls, 30.0, 50.0).1 >= 2)
}

/// Claim 2.12 (Static Exposed-Ceiling Pedro Spot) quarter-step exact inverse:
/// solves `(hit_k, yaw, speed)` to enter the exposed-ceiling pocket and returns
/// `(solution, min_clear_speed = 4 * spot.span_xz)` needed to escape in 1 qstep.
pub fn solve_pedro_spot_qstep(
    start: Point,
    spot: &geo::ExposedCeilingPedroSpot,
    flight: Flight,
) -> Option<(QuarterStepSolution, f32)> {
    let target = Volume::cuboid(spot.pos, [4.0, 12.0, 4.0]);
    let sol = solve_quarter_step_hit(start, &target, flight, |_, _| true)?;
    Some((sol, 4.0 * spot.span_xz))
}

/// Result of Claim 1.8 (`ACT_MOVE_PUNCHING` obtuse-corner wall-avoidance) 4-quarter-step check.
#[derive(Clone, Copy, Debug, PartialEq)]
pub struct ObtusePunchCheck {
    /// End position after all 4 `perform_ground_step` quarter-steps (`q=0..4`).
    pub end_pos: Point,
    /// `check_kick_or_punch_wall` detector point at `q=3` end (`end_pos + 50 * dir`).
    pub detector: Point,
    /// Whether the 5u punch-wall check hits (`TRUE` = bonk to `-48`, `FALSE` = hyperspeed kept!).
    pub bonks: bool,
    /// Number of wall hits during `perform_ground_step` (`r=24`/`r=50`).
    pub step_wall_hits: usize,
    /// Number of wall hits on the `r=5` punch detector at `y+80`.
    pub punch_wall_hits: usize,
}

/// Claim 1.8 (Obtuse-Corner Punch Wall-Avoidance, `mario_actions_moving.c:869`,
/// `interaction.c:1780-1801`): simulates 4 ground quarter-steps of `ACT_MOVE_PUNCHING`
/// (`r=24 @ y+30` + `r=50 @ y+60`), then evaluates `check_kick_or_punch_wall`
/// (`detector = end_pos + 50 * [sin(yaw), 0, cos(yaw)]`, `r=5 @ y+80`).
/// In an obtuse corner, quarter-step pushes place `detector` `> 5u` clear of Wall 2,
/// avoiding the `-48` bonk and preserving hyperspeed!
pub fn solve_obtuse_punch_wall_avoidance(
    start: Point,
    fv: f32,
    yaw: i16,
    floor_ny: f32,
    walls: &[geo::Tri],
) -> ObtusePunchCheck {
    let dir = direction(yaw);
    let qstep = [dir[0] * fv * floor_ny * 0.25, 0.0, dir[2] * fv * floor_ny * 0.25];
    let mut pos = start;
    let mut step_wall_hits = 0usize;
    for _ in 0..4 {
        let intended = add(pos, qstep);
        let (p1, h1) = resolve_walls_tri(intended, walls, 30.0, 24.0);
        let (p2, h2) = resolve_walls_tri(p1, walls, 60.0, 50.0);
        step_wall_hits += h1 + h2;
        pos = p2;
    }
    let detector = [pos[0] + 50.0 * dir[0], pos[1], pos[2] + 50.0 * dir[2]];
    let (_, punch_wall_hits) = resolve_walls_tri(detector, walls, 80.0, 5.0);
    ObtusePunchCheck {
        end_pos: pos,
        detector,
        bonks: punch_wall_hits > 0,
        step_wall_hits,
        punch_wall_hits,
    }
}

/// Finds the nearest punch `yaw` to `target_yaw` (within `±max_delta`) that passes
/// [`solve_obtuse_punch_wall_avoidance`] without bonking (`bonks == false`).
pub fn solve_obtuse_punch_safe_yaw(
    start: Point,
    fv: f32,
    target_yaw: i16,
    max_delta: i16,
    floor_ny: f32,
    walls: &[geo::Tri],
) -> Option<(i16, ObtusePunchCheck)> {
    let steps = (max_delta as i32).abs() / 128;
    for k in 0..=2 * steps {
        let off = if k % 2 == 0 { (k / 2) * 128 } else { -((k + 1) / 2) * 128 };
        let yaw = target_yaw.wrapping_add(off as i16);
        let chk = solve_obtuse_punch_wall_avoidance(start, fv, yaw, floor_ny, walls);
        if !chk.bonks {
            return Some((yaw, chk));
        }
    }
    None
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn thin_wall_is_crossed_between_samples() {
        let target = Volume::cuboid([0., 0., 60.], [1.; 3]);
        let hit = solve_quarter_step_hit(
            [0., 0., -180.],
            &target,
            Flight {
                speed: Some((480., 480.)),
                ..Default::default()
            },
            |_, p| p[2].abs() > 55.,
        )
        .unwrap();
        assert_eq!(hit.hit_k, 2);
        assert_eq!(hit.landing, [0., 0., 60.]);
    }

    #[test]
    fn blocking_first_quarter_forces_another_speed() {
        let target = Volume::cuboid([0., 0., 120.], [1.; 3]);
        let flight = Flight {
            speed: Some((120., 240.)),
            ..Default::default()
        };
        let clear = |_: u8, p: Point| p[2] < 55. || p[2] > 65.;
        let blocked = Flight {
            speed: Some((240., 240.)),
            ..flight
        };
        assert!(solve_quarter_step_hit([0.; 3], &target, blocked, clear).is_none());
        let hit = solve_quarter_step_hit([0.; 3], &target, flight, clear).unwrap();
        assert_eq!(hit.hit_k, 3);
        assert_eq!(hit.speed, 160.);
    }

    #[test]
    fn no_teleport_through_missing_floor_cells() {
        assert!(in_collision_cells([-8192.9, 0., 8191.9]));
        assert!(!in_collision_cells([-8193., 0., 0.]));
        assert!(!in_collision_cells([0., 0., 8192.]));
        assert_eq!(floor_cell([-65538.9, 0., 65537.9]), [-2, 1]);
        let target = Volume::cuboid([0., 0., 100.], [1.; 3]);
        let v = 2. * (PU + 100.);
        // q2 would land at local z=100, but q1 is outside the partition.
        assert!(
            solve_quarter_step_hit(
                [0.; 3],
                &target,
                Flight {
                    speed: Some((v, v)),
                    repeat: true,
                    vy: 0.
                },
                |_, _| true
            )
            .is_none()
        );
    }

    #[test]
    fn geometric_ladder_reaches_a_parallel_universe() {
        // 128000 * 1.5^2 = 288000, q1 wraps to 6464.
        let target = Volume::Cylinder {
            center: [0., 0., 6464.],
            r: 1.,
            half_y: 1.,
        };
        let state = Stall {
            pos: [0.; 3],
            forward_vel: -128000.,
            yaw: i16::MIN,
            cam_yaw: 0,
            max_turn: 0x800,
        };
        assert!(solve_blj_stall_release(state, &target, 1, |_, _| true).is_none());
        let plan = solve_blj_stall_release(state, &target, 2, |_, _| true).unwrap();
        assert_eq!((plan.pumps, plan.hit.hit_k, plan.hit.pu), (2, 1, [0, 1]));
        assert_eq!(plan.hit.landing, [0., 0., 72000.]);
        assert_eq!(plan.hit.speed, 288000.);
        assert_eq!(plan.forward_vel, -288000.);
        assert_eq!(plan.facing, i16::MIN);
        assert_eq!(solver::adjust_n64_stick(plan.stick.0, plan.stick.1).0, 0.);
    }

    #[test]
    fn qstep_solvers_hit_207_pocket_steep_gap_double_wall_pedro_and_obtuse_punch() {
        // 1. 207 Dive Recover 1x1u pocket at (100..101, z=200..201), snap floor y=150, Mario at y=80 (dy=70 <= 78).
        let pocket = solve_207_pocket_qstep(
            [100.5, 80.0, 120.5],
            [100.0, 200.0],
            150.0,
            Flight { speed: Some((80.0, 120.0)), ..Default::default() },
            &[],
        )
        .expect("207 pocket qstep must hit");
        assert!(pocket.landing[0] >= 100.0 && pocket.landing[0] <= 101.0);
        assert!(pocket.landing[2] >= 200.0 && pocket.landing[2] <= 201.0);

        // 2. Steep-slope 1u gap at z=20: speed=32 -> 8u/qstep; starting at z=4 lands q=2 at z=20!
        let gap = geo::SteepSlopeGap { pos: [0.0, 50.0, 20.0], ny: 0.707, gap_width: 1.0 };
        let gap_hit = solve_steep_gap_qstep(
            [0.0, 50.0, 4.0],
            &gap,
            Flight { speed: Some((32.0, 32.0)), ..Default::default() },
        )
        .expect("q=2 at 8u/qstep must hit 1u gap at z=20");
        assert_eq!(gap_hit.hit_k, 2);

        // 3. Double-wall 200u seam: two coplanar walls y in [0, 100] at z=50 (missed by y+150, hit by y+30).
        let w_seam = geo::Tri {
            v: [[-200.0, 0.0, 50.0], [200.0, 0.0, 50.0], [0.0, 100.0, 50.0]],
            n: [0.0, 0.0, -1.0],
            kind: 0,
            room: 0,
        };
        let seam_hit = solve_double_wall_seam_qstep(
            [0.0, 0.0, -30.0],
            [0.0, 0.0, 30.0],
            Flight { speed: Some((80.0, 80.0)), ..Default::default() },
            &[w_seam.clone(), w_seam],
        )
        .expect("double-wall seam qstep must hit");
        assert_eq!(seam_hit.hit_k, 3);

        // 4. Pedro Spot qstep returns clear_speed = 4 * span.
        let spot = geo::ExposedCeilingPedroSpot {
            pos: [0.0, 0.0, 40.0],
            floor_y: 0.0,
            ceil_y: 160.0,
            gap: 160.0,
            ceil_ny: -1.0,
            span_xz: 25.0,
        };
        let (psol, clear_spd) = solve_pedro_spot_qstep(
            [0.0, 0.0, 0.0],
            &spot,
            Flight { speed: Some((40.0, 40.0)), ..Default::default() },
        )
        .unwrap();
        assert_eq!(psol.hit_k, 4);
        assert_eq!(clear_spd, 100.0);

        // 5. Obtuse-corner punch wall-avoidance (Claim 1.8):
        // Wall 1 along x = 0 pushing +X pushes Mario >5u away from Wall 2 (an obtuse angled wall)
        // or safe yaw clears the 5u detector at q=3 end!
        let wall1 = geo::Tri {
            v: [[0.0, 0.0, -200.0], [0.0, 0.0, 400.0], [0.0, 200.0, 100.0]],
            n: [1.0, 0.0, 0.0],
            kind: 0,
            room: 0,
        };
        let obtuse_wall2 = geo::Tri {
            // Slanted obtuse wall ahead at z=120..400, normal (-0.707, 0, -0.707)
            v: [[40.0, 0.0, 120.0], [200.0, 0.0, -40.0], [120.0, 200.0, 40.0]],
            n: [-0.70710677, 0.0, -0.70710677],
            kind: 0,
            room: 0,
        };
        // Direct punch toward +Z/+X hits obtuse_wall2; yawing slightly toward +X/-Z avoids the 5u punch check!
        let bad = solve_obtuse_punch_wall_avoidance([20.0, 0.0, 20.0], 40.0, 8192, 1.0, &[wall1.clone(), obtuse_wall2.clone()]);
        assert!(bad.bonks, "direct punch into obtuse wall should bonk: {bad:?}");
        let (safe_yaw, good) = solve_obtuse_punch_safe_yaw([20.0, 0.0, 20.0], 40.0, 8192, 16384, 1.0, &[wall1, obtuse_wall2])
            .expect("must find non-bonking punch yaw in obtuse corner");
        assert!(!good.bonks && safe_yaw != 8192);
    }
}

#[cfg(test)]
pub(super) fn moving_fixture() -> Vec<u8> {
    use obrrt_core::layout::*;
    let head = addrs().gDynamicSurfacePartition as usize + (8 * 16 + 8) * 24;
    let mut m = vec![0; head + 1024];
    for (i, v) in [
        [[0, 0, 0], [0, 0, 900], [900, 0, 0]],
        [[0, 120, 0], [900, 120, 0], [0, 120, 900]],
        [[0, 0, 200], [900, 0, 200], [0, 400, 200]],
    ]
    .into_iter()
    .enumerate()
    {
        let node = 64 + i * 8;
        let s = 128 + i * 48;
        m[head + i * 8..head + i * 8 + 4].copy_from_slice(&(node as u32).to_le_bytes());
        m[node + 4..node + 8].copy_from_slice(&(s as u32).to_le_bytes());
        let f = geo::Face::from_vertices(
            v.map(|p| p.map(|x| x as f32)),
            0,
            0,
            geo::SurfaceSource::Dynamic { obj_slot: 1 },
        )
        .unwrap();
        for (j, x) in [f.lower_y, f.upper_y]
            .into_iter()
            .chain(v.into_iter().flatten())
            .enumerate()
        {
            m[s + 6 + j * 2..s + 8 + j * 2].copy_from_slice(&x.to_le_bytes());
        }
        for (j, x) in f.tri.n.into_iter().chain([f.origin_offset]).enumerate() {
            m[s + 28 + j * 4..s + 32 + j * 4].copy_from_slice(&x.to_le_bytes());
        }
        m[s + 44..s + 48]
            .copy_from_slice(&(addrs().gObjectPool + OBJECT_SIZE as u32).to_le_bytes());
    }
    m
}
#[test]
fn live_quarter_tracks_both_pushes_and_headroom() {
    let m = moving_fixture();
    let q = probe_live(&m, [100., 0., 200.], false);
    assert_eq!(q.first.pos[2], 224.);
    assert_eq!(q.second.pos[2], 250.);
    assert_eq!(q.floor.unwrap().hit.y, 0.);
    assert_eq!(q.ceil.unwrap().hit.y, 120.);
    assert_eq!(
        q.second.walls[0].as_ref().unwrap().source,
        geo::SurfaceSource::Dynamic { obj_slot: 1 }
    );
}
#[test]
fn live_solver_rejects_low_headroom_and_accepts_clear_support() {
    use obrrt_core::layout::addrs;
    let mut m = moving_fixture();
    let start = [100., 0., 30.];
    let target = Volume::cuboid([100., 0., 60.], [1.; 3]);
    let flight = Flight {
        speed: Some((120., 120.)),
        ..Default::default()
    };
    assert!(solve_quarter_step_hit_live(&m, start, &target, flight, false).is_none());
    let ceil = addrs().gDynamicSurfacePartition as usize + (8 * 16 + 8) * 24 + 8;
    m[ceil..ceil + 4].fill(0);
    assert_eq!(
        solve_quarter_step_hit_live(&m, start, &target, flight, false)
            .unwrap()
            .hit_k,
        1
    );
}
