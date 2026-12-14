//! Exact forward models and inverse solvers for SM64's **dynamic geometry**:
//! platforms whose pose is a non-linear function of Mario's own position
//! (tilting pyramid, seesaw) or of a phase that Mario has to intercept
//! (TTC pendulum, activated back-and-forth platform, platform on track).
//!
//! The recurrences follow `sm64-port/src/game/behaviors/*.inc.c` in `f32`.
//! Inverse plans assume the indicated rider position or lever can be held.
//! Contact, controller feasibility and intervening RNG calls need live replay.
//!
//! Update order (`update_objects`, object_list_processor.c): surface objects run
//! *before* Mario, so on frame `t` a platform sees `gMarioObject`'s position and
//! `platform` pointer from the end of frame `t - 1`.
//!
//! | Section | Game source | Forward | Inverse |
//! |---|---|---|---|
//! | 1 | `tilting_inverted_pyramid.inc.c` | [`TiltingPyramid::step`] | [`solve_tilt`], [`tilt_lower_bound`], [`drive_offset`] |
//! | 2 | `surface_load.c`, `surface_collision.c` | [`pyramid_surfaces`], [`pyramid_ceil`] | [`squish_gap`], [`squish_tilt_window`] |
//! | 3 | `ttc_pendulum.inc.c` | [`TtcPendulum::step`], [`pendulum_draw`] | [`pendulum_intercept`], [`pendulum_draw_basin`] |
//! | 4 | `seesaw_platform.inc.c` | [`Seesaw::step`] | [`seesaw_lever_for_pitch`], [`seesaw_min_frames`] |
//! | 5 | `activated_bf_plat.inc.c` | [`BackAndForth::step`] | [`BackAndForth::frames_until`], [`bf_ride_frames`] |
//! | 6 | `platform_on_track.inc.c` | [`TrackPlatform::step`] | [`TrackPlatform::arrival`] |
use obrrt_core::rng::random_u16;
use obrrt_core::target::{Point, add, scale};

// ---------------------------------------------------------------------------
// 1. Tilting inverted pyramid (bhvBitfsTiltingInvertedPyramid / LLL)
// ---------------------------------------------------------------------------

/// Each normal component moves this far per frame toward its goal.
pub const TILT_RATE: f32 = 0.01;
/// `dy = 500.0f`: the lever arm that turns Mario's offset into a goal normal.
pub const TILT_LEVER: f32 = 500.0;
/// The collision model's top face (`bitfs_seg7_collision_inverted_pyramid`):
/// local `y = 307`, local `x`/`z` in `-306..=307`.
pub const PYRAMID_TOP_Y: f32 = 307.0;
pub const PYRAMID_TOP_MIN: f32 = -306.0;
pub const PYRAMID_TOP_MAX: f32 = 307.0;

/// `approach_by_increment(goal, src, inc)` (tilting_inverted_pyramid.inc.c).
#[inline]
pub fn approach_by_increment(goal: f32, src: f32, inc: f32) -> f32 {
    if src <= goal {
        if goal - src < inc { goal } else { src + inc }
    } else if goal - src > -inc {
        goal
    } else {
        src - inc
    }
}

/// The goal normal for a rider at horizontal offset `(dx, dz)` from the pivot
/// (`None`: nobody on it, the goal is straight up). `d = 1.0 / d` is a double
/// division stored back into a float, exactly as the game does it.
pub fn tilt_goal(rider: Option<[f32; 2]>) -> [f32; 3] {
    let Some([dx, dz]) = rider else {
        return [0.0, 1.0, 0.0];
    };
    let dy = TILT_LEVER;
    let d = (dx * dx + dy * dy + dz * dz).sqrt();
    if d != 0.0 {
        let inv = (1.0f64 / f64::from(d)) as f32;
        [dx * inv, dy * inv, dz * inv]
    } else {
        [0.0, 1.0, 0.0]
    }
}

/// Rows `left`, `up`, `forward` of `mtxf_align_terrain_normal(.., yaw = 0)`.
pub type Mat3 = [[f32; 3]; 3];

fn vec3f_normalize(v: [f32; 3]) -> [f32; 3] {
    let inv = 1.0f32 / (v[0] * v[0] + v[1] * v[1] + v[2] * v[2]).sqrt();
    [v[0] * inv, v[1] * inv, v[2] * inv]
}

fn vec3f_cross(a: [f32; 3], b: [f32; 3]) -> [f32; 3] {
    [
        a[1] * b[2] - b[1] * a[2],
        a[2] * b[0] - b[2] * a[0],
        a[0] * b[1] - b[0] * a[1],
    ]
}

/// `create_transform_from_normals`: the rotation part of the object's transform.
pub fn align_terrain_normal(normal: [f32; 3]) -> Mat3 {
    // sins(0) = 0, coss(0) = 1.
    let lateral = [0.0f32, 0.0, 1.0];
    let up = vec3f_normalize(normal);
    let left = vec3f_normalize(vec3f_cross(up, lateral));
    let forward = vec3f_normalize(vec3f_cross(left, up));
    [left, up, forward]
}

/// `linear_mtxf_mul_vec3f`: also how `transform_object_vertices` rotates a
/// collision vertex, so a local point maps to its world offset from the pivot.
#[inline]
pub fn linear_mul(m: &Mat3, v: [f32; 3]) -> [f32; 3] {
    std::array::from_fn(|i| m[0][i] * v[0] + m[1][i] * v[1] + m[2][i] * v[2])
}

/// World offset from the pivot of the top-face point with local `(x, z)`.
pub fn pyramid_top_offset(normal: [f32; 3], local: [f32; 2]) -> [f32; 3] {
    linear_mul(
        &align_terrain_normal(normal),
        [local[0], PYRAMID_TOP_Y, local[1]],
    )
}

/// `oTiltingPyramidNormal{X,Y,Z}` and `oTiltingPyramidMarioOnPlatform`.
#[derive(Clone, Copy, Debug, PartialEq)]
pub struct TiltingPyramid {
    pub normal: [f32; 3],
    pub mario_on: bool,
}

impl TiltingPyramid {
    /// `bhv_platform_normals_init`.
    pub const LEVEL: Self = Self {
        normal: [0.0, 1.0, 0.0],
        mario_on: false,
    };

    /// One `bhv_tilting_inverted_pyramid_loop`. `rider` is
    /// `gMarioObject->oPos - o->oPos` when `gMarioObject->platform == o`.
    /// Returns the displacement the game adds to Mario's position: zero on the
    /// first frame of contact, `(T_new - T_old) * rider` afterwards.
    pub fn step(&mut self, rider: Option<[f32; 3]>) -> [f32; 3] {
        let old = align_terrain_normal(self.normal);
        let (goal, carried) = match rider {
            Some(dist) => {
                let carried = self.mario_on;
                self.mario_on = true;
                (tilt_goal(Some([dist[0], dist[2]])), carried)
            }
            None => {
                self.mario_on = false;
                ([0.0, 1.0, 0.0], false)
            }
        };
        for i in 0..3 {
            self.normal[i] = approach_by_increment(goal[i], self.normal[i], TILT_RATE);
        }
        match rider {
            Some(dist) if carried => {
                let new = align_terrain_normal(self.normal);
                let (before, after) = (linear_mul(&old, dist), linear_mul(&new, dist));
                std::array::from_fn(|i| after[i] - before[i])
            }
            _ => [0.0; 3],
        }
    }

    /// Horizontal tilt magnitude `hypot(nx, nz)`.
    pub fn tilt(&self) -> f32 {
        self.normal[0].hypot(self.normal[2])
    }
}

/// A tilt manifold in `(nx, nz)`. A component `t != 0` is met once the normal
/// has reached it with the same sign (`sign(t) * n >= |t|`); `0` leaves that
/// component free. `[-0.4, 0.0]` is "`nx <= -0.4`", `[-0.37, 0.37]` is the
/// `0.52` tilt along the `-X/+Z` diagonal.
#[derive(Clone, Copy, Debug, PartialEq)]
pub struct TiltTarget(pub [f32; 2]);

impl TiltTarget {
    fn component_met(t: f32, n: f32) -> bool {
        t == 0.0 || t.signum() * n >= t.abs()
    }

    pub fn met(&self, normal: [f32; 3]) -> bool {
        Self::component_met(self.0[0], normal[0]) && Self::component_met(self.0[1], normal[2])
    }

    /// Largest remaining gap over the constrained components (0 when met).
    pub fn remaining(&self, normal: [f32; 3]) -> f32 {
        [(self.0[0], normal[0]), (self.0[1], normal[2])]
            .into_iter()
            .map(|(t, n)| {
                if t == 0.0 {
                    0.0
                } else {
                    (t.abs() - t.signum() * n).max(0.0)
                }
            })
            .fold(0.0, f32::max)
    }
}

/// Frames for one component to get from `src` to at least `target` when its
/// goal stays beyond `target`, by stepping the game's own float increments
/// (`0.01f` is not exact, so `ceil(gap / 0.01)` is off by one near ties).
fn component_steps(src: f32, target: f32) -> u32 {
    if target == 0.0 {
        return 0;
    }
    let beyond = target.signum() * 2.0;
    let (mut n, mut k) = (src, 0u32);
    while !TiltTarget::component_met(target, n) && k < 1000 {
        n = approach_by_increment(beyond, n, TILT_RATE);
        k += 1;
    }
    k
}

/// **Backward reachability bound.** The fewest rider frames after which the
/// normal can meet `target`: each component is a rate-limited integrator, so
/// the answer is the slowest component at full rate. No rider trajectory can
/// beat it; [`solve_tilt`] shows when a stationary rider attains it.
pub fn tilt_lower_bound(normal: [f32; 3], target: TiltTarget) -> u32 {
    component_steps(normal[0], target.0[0]).max(component_steps(normal[2], target.0[1]))
}

/// Whether a pyramid with `normal` can meet `target` within `frames` rider
/// frames (the `frames`-step backward-reachable set of the manifold).
pub fn tilt_reachable_within(normal: [f32; 3], target: TiltTarget, frames: u32) -> bool {
    tilt_lower_bound(normal, target) <= frames
}

/// The offset along one axis whose goal component equals `c`, given the other
/// axis' offset: `dx / sqrt(dx^2 + dz^2 + 500^2) = c` solved for `dx`
/// (`None` for `|c| >= 1`). The boundary of a full-rate region is this hyperbola.
pub fn offset_for_goal_component(c: f32, other: f32) -> Option<f32> {
    (c.abs() < 1.0).then(|| c * ((other * other + TILT_LEVER * TILT_LEVER) / (1.0 - c * c)).sqrt())
}

/// The offset `(dx, dz)` whose goal normal is exactly `(nx, nz)`:
/// `d = 500 * n / sqrt(1 - nx^2 - nz^2)` (`None` outside the unit disc).
pub fn offset_for_goal(nx: f32, nz: f32) -> Option<[f32; 2]> {
    let ny2 = 1.0 - nx * nx - nz * nz;
    (ny2 > 0.0).then(|| {
        let k = TILT_LEVER / ny2.sqrt();
        [nx * k, nz * k]
    })
}

/// How far `rel`'s goal is past "one more full step" on the slowest unmet
/// component of `target`; `>= 0` means this frame advances at the full rate.
pub fn drive_margin(normal: [f32; 3], target: TiltTarget, rel: [f32; 2]) -> f32 {
    let goal = tilt_goal(Some(rel));
    [
        (target.0[0], normal[0], goal[0]),
        (target.0[1], normal[2], goal[2]),
    ]
    .into_iter()
    .filter(|&(t, n, _)| !TiltTarget::component_met(t, n))
    .map(|(t, n, g)| t.signum() * (g - n) - TILT_RATE)
    .fold(f32::INFINITY, f32::min)
}

/// **Closed-form control law.** The rider offset nearest to `rel` that drives
/// every unmet component of `target` at the full rate this frame, with
/// `margin` of extra goal so a few units of drift do not stall it. Each
/// constraint is the hyperbola of [`offset_for_goal_component`]; two passes
/// settle the coupling between the axes.
pub fn drive_offset(normal: [f32; 3], target: TiltTarget, rel: [f32; 2], margin: f32) -> [f32; 2] {
    let mut out = rel;
    for _ in 0..2 {
        for (axis, n) in [(0usize, normal[0]), (1, normal[2])] {
            let t = target.0[axis];
            if TiltTarget::component_met(t, n) {
                continue;
            }
            let need = t.signum() * (t.signum() * n + TILT_RATE + margin).min(0.95);
            if let Some(bound) = offset_for_goal_component(need, out[1 - axis])
                && t.signum() * out[axis] < t.signum() * bound
            {
                out[axis] = bound;
            }
        }
    }
    out
}

/// A stationary-rider plan for [`TiltTarget`].
#[derive(Clone, Copy, Debug, PartialEq)]
pub struct TiltPlan {
    /// Rider frames until the manifold is met (forward-simulated, exact for
    /// a rider that stays on `stand_local`).
    pub frames: u32,
    /// Top-face local `(x, z)` to stand on.
    pub stand_local: [f32; 2],
    /// Its world offset from the pivot under the current normal.
    pub stand_offset: [f32; 3],
    /// The plan attains [`tilt_lower_bound`]: no trajectory is faster.
    pub optimal: bool,
}

/// **Forward/backward tilt solver.** Picks the top-face point toward the
/// target's quadrant, `inset` units inside the edge, and rides the exact normal
/// recurrence from `pyramid` with the rider carried at that local point (its
/// world offset is recomputed from the live transform every frame, which is
/// the coupling a linear model drops: the top face is 307 units above the
/// pivot, so tilting moves the rider further out and the goal grows with it).
/// `None` when the goal saturates short of the manifold from every candidate.
pub fn solve_tilt(pyramid: TiltingPyramid, target: TiltTarget, inset: f32) -> Option<TiltPlan> {
    let bound = tilt_lower_bound(pyramid.normal, target);
    let edge = |t: f32| {
        if t > 0.0 {
            PYRAMID_TOP_MAX - inset
        } else if t < 0.0 {
            PYRAMID_TOP_MIN + inset
        } else {
            0.0
        }
    };
    let corner = [edge(target.0[0]), edge(target.0[1])];
    // The corner drives hardest; points nearer the centre are easier to hold.
    [1.0f32, 0.85, 0.7, 0.55]
        .into_iter()
        .filter_map(|k| {
            let stand_local = [corner[0] * k, corner[1] * k];
            let mut p = pyramid;
            let mut frames = 0u32;
            while !target.met(p.normal) {
                if frames >= 600 {
                    return None;
                }
                let before = p.normal;
                p.step(Some(pyramid_top_offset(p.normal, stand_local)));
                frames += 1;
                if p.normal == before {
                    return None;
                }
            }
            Some(TiltPlan {
                frames,
                stand_local,
                stand_offset: pyramid_top_offset(pyramid.normal, stand_local),
                optimal: frames == bound,
            })
        })
        .min_by_key(|plan| plan.frames)
}

// ---------------------------------------------------------------------------
// 2. The pyramid's collision under tilt, and the squish manifold
// ---------------------------------------------------------------------------

/// `bitfs_seg7_collision_inverted_pyramid`: four top corners and the apex.
pub const PYRAMID_VERTS: [[f32; 3]; 5] = [
    [307.0, 307.0, -306.0],
    [-306.0, 307.0, -306.0],
    [-306.0, 307.0, 307.0],
    [307.0, 307.0, 307.0],
    [0.0, 0.0, 0.0],
];
/// Its triangles in model order: the two top faces, then the four sides.
pub const PYRAMID_TRIS: [[usize; 3]; 6] = [
    [0, 1, 2],
    [0, 2, 3],
    [2, 1, 4],
    [4, 3, 2],
    [0, 4, 1],
    [4, 0, 3],
];
/// `INPUT_SQUISHED`: `0 <= ceilHeight - floorHeight <= 150` with a dynamic
/// floor or ceiling (`update_mario_geometry_inputs`, mario.c).
pub const SQUISH_MAX_GAP: f32 = 150.0;

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum SurfaceClass {
    Floor,
    Ceiling,
    Wall,
}

/// One loaded object surface (`read_surface_data`): integer vertices, unit
/// normal and origin offset.
#[derive(Clone, Copy, Debug, PartialEq)]
pub struct DynSurface {
    pub v: [[i32; 3]; 3],
    pub n: [f32; 3],
    pub origin_offset: f32,
}

impl DynSurface {
    /// `add_surface_to_cell`'s classification by `normal.y`.
    pub fn class(&self) -> SurfaceClass {
        if f64::from(self.n[1]) > 0.01 {
            SurfaceClass::Floor
        } else if f64::from(self.n[1]) < -0.01 {
            SurfaceClass::Ceiling
        } else {
            SurfaceClass::Wall
        }
    }

    /// `find_ceil_from_list`'s test and height for this one ceiling.
    pub fn ceil_at(&self, x: i32, y: i32, z: i32) -> Option<f32> {
        let [[x1, _, z1], [x2, _, z2], [x3, _, z3]] = self.v;
        if (z1 - z) * (x2 - x1) - (x1 - x) * (z2 - z1) > 0
            || (z2 - z) * (x3 - x2) - (x2 - x) * (z3 - z2) > 0
            || (z3 - z) * (x1 - x3) - (x3 - x) * (z1 - z3) > 0
            || self.n[1] == 0.0
        {
            return None;
        }
        let [nx, ny, nz] = self.n;
        let height = -(x as f32 * nx + nz * z as f32 + self.origin_offset) / ny;
        (y as f32 - (height - -78.0f32) <= 0.0).then_some(height)
    }
}

/// `transform_object_vertices` + `read_surface_data` for the pyramid at `pos`
/// with the object normal `normal` (scale 1): vertices truncated to `s16`,
/// normals from the integer vertices, degenerate triangles dropped.
pub fn pyramid_surfaces(normal: [f32; 3], pos: Point) -> Vec<DynSurface> {
    let m = align_terrain_normal(normal);
    let verts = PYRAMID_VERTS.map(|[vx, vy, vz]| -> [i32; 3] {
        std::array::from_fn(|i| {
            i32::from((vx * m[0][i] + vy * m[1][i] + vz * m[2][i] + pos[i]) as i32 as i16)
        })
    });
    PYRAMID_TRIS
        .iter()
        .filter_map(|&[a, b, c]| {
            let ([x1, y1, z1], [x2, y2, z2], [x3, y3, z3]) = (verts[a], verts[b], verts[c]);
            let nx = ((y2 - y1) * (z3 - z2) - (z2 - z1) * (y3 - y2)) as f32;
            let ny = ((z2 - z1) * (x3 - x2) - (x2 - x1) * (z3 - z2)) as f32;
            let nz = ((x2 - x1) * (y3 - y2) - (y2 - y1) * (x3 - x2)) as f32;
            let mag = (nx * nx + ny * ny + nz * nz).sqrt();
            if f64::from(mag) < 0.0001 {
                return None;
            }
            let inv = (1.0f64 / f64::from(mag)) as f32;
            let n = [nx * inv, ny * inv, nz * inv];
            Some(DynSurface {
                v: [verts[a], verts[b], verts[c]],
                n,
                origin_offset: -(n[0] * x1 as f32 + n[1] * y1 as f32 + n[2] * z1 as f32),
            })
        })
        .collect()
}

/// The ceiling `find_ceil(x, y, z)` returns among the pyramid's own surfaces:
/// ceilings in list order (ascending first-vertex height, then model order),
/// first one that contains the point and is not more than 78 below `y`.
pub fn pyramid_ceil(normal: [f32; 3], pos: Point, x: f32, y: f32, z: f32) -> Option<f32> {
    let mut ceilings: Vec<_> = pyramid_surfaces(normal, pos)
        .into_iter()
        .filter(|s| s.class() == SurfaceClass::Ceiling)
        .collect();
    ceilings.sort_by_key(|s| s.v[0][1]);
    let cast = |v: f32| i32::from(v as i32 as i16);
    ceilings
        .iter()
        .find_map(|s| s.ceil_at(cast(x), cast(y), cast(z)))
}

/// `ceilHeight - floorHeight` for Mario at `(x, z)` on a floor at `floor_y`
/// under the pyramid (`vec3f_find_ceil` probes from `floorHeight + 80`).
/// Mario is squished when the result is in `0..=`[`SQUISH_MAX_GAP`].
pub fn squish_gap(normal: [f32; 3], pos: Point, x: f32, z: f32, floor_y: f32) -> Option<f32> {
    pyramid_ceil(normal, pos, x, floor_y + 80.0, z).map(|ceil| ceil - floor_y)
}

pub fn squishes(normal: [f32; 3], pos: Point, x: f32, z: f32, floor_y: f32) -> bool {
    squish_gap(normal, pos, x, z, floor_y).is_some_and(|gap| (0.0..=SQUISH_MAX_GAP).contains(&gap))
}

/// **Inverse squish manifold.** For Mario standing at `(x, z)` on a floor at
/// `floor_y`, the interval of tilt magnitudes along the unit direction `dir`
/// (the settled normal `(m * dir.x, sqrt(1 - m^2), m * dir.z)`) at which the
/// pyramid's underside squishes him. Scanned at `0.0025` up to `max_tilt`.
pub fn squish_tilt_window(
    pos: Point,
    dir: [f32; 2],
    x: f32,
    z: f32,
    floor_y: f32,
    max_tilt: f32,
) -> Option<(f32, f32)> {
    let len = dir[0].hypot(dir[1]);
    if len == 0.0 {
        return None;
    }
    let mut window: Option<(f32, f32)> = None;
    let steps = (max_tilt.clamp(0., 1.) / 0.0025).floor() as u32;
    for i in 0..=steps {
        let m = i as f32 * 0.0025;
        let normal = [
            m * dir[0] / len,
            (1.0 - m * m).max(0.0).sqrt(),
            m * dir[1] / len,
        ];
        if squishes(normal, pos, x, z, floor_y) {
            window = Some(window.map_or((m, m), |(lo, _)| (lo, m)));
        } else if window.is_some() {
            break;
        }
    }
    window
}

// ---------------------------------------------------------------------------
// 3. TTC pendulum (bhvTTCPendulum)
// ---------------------------------------------------------------------------

pub const TTC_SPEED_SLOW: u8 = 0;
pub const TTC_SPEED_FAST: u8 = 1;
pub const TTC_SPEED_RANDOM: u8 = 2;
pub const TTC_SPEED_STOPPED: u8 = 3;
/// `sTTCPendulumInitialAccels`.
pub const PENDULUM_INITIAL_ACCEL: [f32; 4] = [13.0, 22.0, 13.0, 0.0];

/// The redraw at a velocity zero in `TTC_SPEED_RANDOM`.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct PendulumDraw {
    /// 13 (p = 2/3) or 42 (p = 1/3).
    pub accel: u8,
    /// 0 (p = 1/2) or `random_linear_offset(5, 30)` = 5..=34.
    pub delay: u8,
    /// `random_u16` calls consumed (2 or 3).
    pub calls: u8,
    pub seed_after: u16,
}

/// The exact draw the pendulum makes when `gRandomSeed16 == seed` on entry.
pub fn pendulum_draw(seed: u16) -> PendulumDraw {
    let s1 = random_u16(seed);
    let accel = if s1 % 3 != 0 { 13 } else { 42 };
    let s2 = random_u16(s1);
    if s2 % 2 == 0 {
        let s3 = random_u16(s2);
        // random_float(): (f32) rnd / (double) 0x10000; then 30 * that, truncated.
        let unit = (f64::from(s3 as f32) / 65536.0) as f32;
        let delay = 5 + (30.0f32 * unit) as i32;
        PendulumDraw {
            accel,
            delay: delay as u8,
            calls: 3,
            seed_after: s3,
        }
    } else {
        PendulumDraw {
            accel,
            delay: 0,
            calls: 2,
            seed_after: s2,
        }
    }
}

/// Every seed (value of `gRandomSeed16` when the pendulum updates) whose draw
/// satisfies `accept`: an RNG basin defined by an outcome, not by a route.
pub fn pendulum_draw_basin(accept: impl Fn(PendulumDraw) -> bool) -> Vec<u16> {
    (0..=u16::MAX)
        .filter(|&s| accept(pendulum_draw(s)))
        .collect()
}

/// `oTTCPendulum{Angle,AngleVel,AngleAccel,AccelDir,Delay}` and the clock speed.
#[derive(Clone, Copy, Debug, PartialEq)]
pub struct TtcPendulum {
    pub angle: f32,
    pub vel: f32,
    pub accel: f32,
    pub accel_dir: f32,
    pub delay: i32,
    pub setting: u8,
}

/// A random-mode reversal was reached and no draw was supplied.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct NeedsDraw;

impl TtcPendulum {
    /// `bhv_ttc_pendulum_init` followed by the script's `SET_FLOAT(oTTCPendulumAccelDir, 1)`.
    pub fn spawn(setting: u8) -> Self {
        let moving = setting != TTC_SPEED_STOPPED;
        Self {
            angle: if moving { 6500.0 } else { 6371.5557 },
            vel: 0.0,
            accel: PENDULUM_INITIAL_ACCEL[usize::from(setting.min(3))],
            accel_dir: 1.0,
            delay: 0,
            setting,
        }
    }

    /// The state as the search sees it in `Obj` (`pitch_roll[1]` is
    /// `(s32) angle`, exact because every increment is an integer; `value`
    /// packs accel, delay and `vel / accel`). The acceleration direction is
    /// not stored there and is not needed: the update re-derives it from the
    /// sign of the angle before using it.
    pub fn from_obj_fields(roll: i32, accel: f32, delay: i32, vel: f32, setting: u8) -> Self {
        let angle = roll as f32;
        Self {
            angle,
            vel,
            accel,
            accel_dir: if angle > 0.0 { -1.0 } else { 1.0 },
            delay,
            setting,
        }
    }

    /// `oFaceAngleRoll = (s32) oTTCPendulumAngle`.
    pub fn roll(&self) -> i32 {
        self.angle as i32
    }

    /// One `bhv_ttc_pendulum_update`. Returns whether the velocity reached
    /// zero on this update (an extreme: in random mode this is the redraw).
    /// `draw` supplies `(accel, delay)` for that redraw; `None` from it leaves
    /// `self` untouched and reports [`NeedsDraw`].
    pub fn step(
        &mut self,
        draw: &mut dyn FnMut(&TtcPendulum) -> Option<(f32, i32)>,
    ) -> Result<bool, NeedsDraw> {
        if self.setting == TTC_SPEED_STOPPED {
            return Ok(false);
        }
        if self.delay != 0 {
            self.delay -= 1;
            return Ok(false);
        }
        let mut next = *self;
        if next.angle * next.accel_dir > 0.0 {
            next.accel_dir = -next.accel_dir;
        }
        next.vel += next.accel * next.accel_dir;
        let reversed = next.vel == 0.0;
        if reversed && next.setting == TTC_SPEED_RANDOM {
            let (accel, delay) = draw(&next).ok_or(NeedsDraw)?;
            next.accel = accel;
            next.delay = delay;
        }
        next.angle += next.vel;
        *self = next;
        Ok(reversed)
    }

    /// [`Self::step`] drawing from the live RNG: exact when `seed` is
    /// `gRandomSeed16` as the pendulum's update begins.
    pub fn step_seeded(&mut self, seed: &mut u16) -> bool {
        self.step(&mut |_| {
            let d = pendulum_draw(*seed);
            *seed = d.seed_after;
            Some((f32::from(d.accel), i32::from(d.delay)))
        })
        .unwrap_or(false)
    }

    /// Updates until the next velocity zero (the `k`-th update from now makes
    /// the redraw; `k >= 1`). `None` if stopped or beyond `horizon`.
    pub fn frames_to_reversal(&self, horizon: u32) -> Option<u32> {
        let mut p = *self;
        // The redraw itself does not change when the reversal happens.
        let mut keep = |q: &TtcPendulum| Some((q.accel, 0));
        (1..=horizon).find(|_| p.step(&mut keep) == Ok(true))
    }

    /// The bob is on a descending positive swing at or below `reflect`: the
    /// pose that turns the pedro-spot BLJ launch into the hyperspeed ascent.
    pub fn reflect_ready(&self, reflect: f32) -> bool {
        self.angle > 0.0 && self.vel < 0.0 && self.angle <= reflect
    }
}

/// The draws the TTC opening needs where none has been made yet: `42.0` with
/// no delay at the negative extreme, `13.0` with no delay at the positive one.
pub fn opening_draw(p: &TtcPendulum) -> Option<(f32, i32)> {
    Some((if p.angle > 0.0 { 13.0 } else { 42.0 }, 0))
}

/// A phase-locked arrival onto a moving object's event.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct Intercept {
    /// Updates from now until the event pose holds.
    pub event_frame: u32,
    /// Frames to spend before starting a `lead`-frame preparation.
    pub wait: u32,
    /// No unknown redraw lies between now and the event.
    pub exact: bool,
}

/// **Phase-locked reflection intercept.** The first frame `k >= lead` at which
/// the bob *enters* [`TtcPendulum::reflect_ready`] (the first frame of a
/// descending pass at or below `reflect`), stepping the exact update. `lead`
/// is what Mario still needs (travel plus the BLJ ladder); `wait = k - lead`.
/// Redraws that have not happened yet come from `assume` and clear `exact`.
pub fn pendulum_intercept(
    pendulum: TtcPendulum,
    reflect: f32,
    lead: u32,
    assume: &dyn Fn(&TtcPendulum) -> Option<(f32, i32)>,
    horizon: u32,
) -> Option<Intercept> {
    let mut p = pendulum;
    let mut exact = true;
    let mut was_ready = false;
    for k in 0..=horizon {
        let ready = p.reflect_ready(reflect);
        // A pass already under way at k = 0 is usable only if nothing is needed first.
        if ready && (!was_ready || k == 0) && k >= lead {
            return Some(Intercept {
                event_frame: k,
                wait: k - lead,
                exact,
            });
        }
        was_ready = ready;
        let mut draw = |q: &TtcPendulum| {
            exact = false;
            assume(q)
        };
        p.step(&mut draw).ok()?;
    }
    None
}

// ---------------------------------------------------------------------------
// 4. Seesaw (bhvSeesawPlatform)
// ---------------------------------------------------------------------------

/// `oscillate_toward` (obj_behaviors_2.c). Returns whether it settled.
pub fn oscillate_toward(
    value: &mut i32,
    vel: &mut f32,
    target: i32,
    vel_close_to_zero: f32,
    mut accel: f32,
    slowdown: f32,
) -> bool {
    let start = *value;
    *value = value.wrapping_add(*vel as i32);
    if *value == target
        || ((*value - target).wrapping_mul(start - target) < 0
            && *vel > -vel_close_to_zero
            && *vel < vel_close_to_zero)
    {
        *value = target;
        *vel = 0.0;
        true
    } else {
        if *value >= target {
            accel = -accel;
        }
        if *vel * accel < 0.0 {
            accel *= slowdown;
        }
        *vel += accel;
        false
    }
}

/// `oFaceAnglePitch` and `oSeesawPlatformPitchVel`.
#[derive(Clone, Copy, Debug, PartialEq)]
pub struct Seesaw {
    pub pitch: i32,
    pub vel: f32,
}

impl Seesaw {
    /// One `bhv_seesaw_platform_update`. `lever` is
    /// `oDistanceToMario * coss(oAngleToMario - oMoveAngleYaw)` while Mario
    /// stands on it (signed distance along the plank), `None` otherwise.
    pub fn step(&mut self, lever: Option<f32>) {
        self.pitch = self.pitch.wrapping_add(self.vel as i32);
        match lever {
            Some(mut rotation) => {
                // Deceleration is faster than acceleration.
                if self.vel * rotation < 0.0 {
                    rotation *= 0.04;
                } else {
                    rotation *= 0.02;
                }
                self.vel += rotation;
                self.vel = self.vel.clamp(-50.0, 50.0);
            }
            None => {
                oscillate_toward(&mut self.pitch, &mut self.vel, 0, 6.0, 3.0, 3.0);
            }
        }
    }

    /// The pitch after `frames` updates with a constant lever.
    pub fn pitch_after(mut self, lever: f32, frames: u32) -> i32 {
        for _ in 0..frames {
            self.step(Some(lever));
        }
        self.pitch
    }
}

/// The lever arm for Mario at `mario` on a seesaw at `pos` whose
/// `oMoveAngleYaw` is `move_yaw` (the 3D distance times the cosine of the
/// bearing relative to the yaw; the game's `atan2s`/`coss` tables quantise the
/// angle to 16 units, which this continuous form does not).
pub fn seesaw_lever(pos: Point, move_yaw: i32, mario: Point) -> f32 {
    let [dx, dy, dz] = [mario[0] - pos[0], mario[1] - pos[1], mario[2] - pos[2]];
    let dist = (dx * dx + dy * dy + dz * dz).sqrt();
    let bearing = dx.atan2(dz) - (move_yaw as i16) as f32 * std::f32::consts::TAU / 65536.0;
    dist * bearing.cos()
}

/// **Inverse seesaw torque.** The constant lever in `-max_lever..=max_lever`
/// that brings the pitch to `target` after exactly `frames` updates. The pitch
/// after a fixed number of frames is monotone in the lever, so a bisection on
/// the exact update finds it; the result is the lever whose pitch is nearest
/// to `target` from the far side (`None` if even `max_lever` falls short).
pub fn seesaw_lever_for_pitch(
    seesaw: Seesaw,
    target: i32,
    frames: u32,
    max_lever: f32,
) -> Option<f32> {
    let rising = target >= seesaw.pitch_after(0.0, frames);
    let reaches = |lever: f32| {
        let p = seesaw.pitch_after(lever, frames);
        if rising { p >= target } else { p <= target }
    };
    let far = if rising { max_lever } else { -max_lever };
    if !reaches(far) {
        return None;
    }
    let (mut lo, mut hi) = (0.0f32, far);
    for _ in 0..48 {
        let mid = 0.5 * (lo + hi);
        if reaches(mid) {
            hi = mid;
        } else {
            lo = mid;
        }
    }
    Some(hi)
}

/// The fewest updates with a lever of `lever` after which the pitch has
/// reached `target` (time-optimal: the largest lever the plank allows).
pub fn seesaw_min_frames(seesaw: Seesaw, target: i32, lever: f32, horizon: u32) -> Option<u32> {
    let rising = lever > 0.0;
    let mut s = seesaw;
    for k in 0..=horizon {
        if (rising && s.pitch >= target) || (!rising && s.pitch <= target) {
            return Some(k);
        }
        s.step(Some(lever));
    }
    None
}

// ---------------------------------------------------------------------------
// 5. Activated back-and-forth platform (BitFS elevator, BitS arrow platform)
// ---------------------------------------------------------------------------

/// `oActivatedBackAndForthPlatform{Offset,Vel,Countdown,MaxOffset}`.
#[derive(Clone, Copy, Debug, PartialEq)]
pub struct BackAndForth {
    pub offset: f32,
    pub vel: f32,
    pub countdown: i32,
    /// `50 * (bparam2 & 0x7f)`, minus 12 for the BitFS elevator (1538).
    pub max_offset: f32,
}

impl BackAndForth {
    /// At rest at its start, as spawned.
    pub fn at_rest(max_offset: f32) -> Self {
        Self {
            offset: 0.0,
            vel: 0.0,
            countdown: 0,
            max_offset,
        }
    }

    /// `50 * 31 - 12`: the BitFS elevator's travel.
    pub const BITFS_ELEVATOR_MAX: f32 = 1538.0;

    /// One `bhv_activated_back_and_forth_platform_update`. `rider`:
    /// `gMarioObject->platform == o`; `far`: `oDistanceToMario > 3000`.
    pub fn step(&mut self, rider: bool, far: bool) {
        if self.vel != 0.0 {
            if self.countdown != 0 {
                self.countdown -= 1;
            } else {
                self.offset += self.vel;
                let clamped = if self.offset <= 0.0 {
                    self.offset = 0.0;
                    true
                } else if self.offset >= self.max_offset {
                    self.offset = self.max_offset;
                    true
                } else {
                    false
                };
                if clamped || (self.vel > 0.0 && far) {
                    self.countdown = 20;
                    // oVelY < 0 only with a rider: a riderless platform stops at its start.
                    if rider || self.vel > 0.0 {
                        self.vel = -self.vel;
                    } else {
                        self.vel = 0.0;
                    }
                }
            }
        } else {
            if rider {
                self.vel = 10.0;
            }
            self.countdown = 20;
        }
    }

    /// Updates until `reached(self)` holds, with `rider(k)` telling whether
    /// Mario is on it during update `k` (0-based from now).
    pub fn frames_until(
        mut self,
        rider: impl Fn(u32) -> bool,
        reached: impl Fn(&BackAndForth) -> bool,
        horizon: u32,
    ) -> Option<u32> {
        for k in 0..=horizon {
            if reached(&self) {
                return Some(k);
            }
            self.step(rider(k), false);
        }
        None
    }
}

/// **Closed-form ride time.** Updates from stepping onto a resting platform
/// until its offset first reaches `offset`: one update arms it, twenty count
/// down, then it moves 10 a frame (`21 + ceil(offset / 10)`, checked against
/// the exact update in the tests).
pub fn bf_ride_frames(offset: f32) -> u32 {
    if offset <= 0.0 {
        0
    } else {
        21 + (offset / 10.0).ceil() as u32
    }
}

// ---------------------------------------------------------------------------
// 6. Platform on track (bhvPlatformOnTrack)
// ---------------------------------------------------------------------------

/// `struct Waypoint`: `flags` is 0 on an ordinary point, `-1` at the end.
#[derive(Clone, Copy, Debug, PartialEq)]
pub struct Waypoint {
    pub flags: i16,
    pub pos: Point,
}

pub const WAYPOINT_FLAGS_END: i16 = -1;

/// What one update of the moving action did.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum TrackStep {
    Moved,
    /// Ran off a track that does not return to its start, or reached a
    /// flagged waypoint (ski lift pause / stop): prediction ends here.
    Stopped,
}

/// A platform in `PLATFORM_ON_TRACK_ACT_MOVE_ALONG_TRACK`.
#[derive(Clone, Debug, PartialEq)]
pub struct TrackPlatform {
    pub pos: Point,
    /// `oForwardVel`.
    pub speed: f32,
    /// The whole path from `oPlatformOnTrackStartWaypoint`, end marker included.
    pub waypoints: Vec<Waypoint>,
    /// Index of `oPlatformOnTrackPrevWaypoint`.
    pub prev: usize,
    /// `oPlatformOnTrackPrevWaypointFlags`.
    pub prev_flags: i32,
    /// `PLATFORM_ON_TRACK_BP_RETURN_TO_START`.
    pub return_to_start: bool,
    /// Accelerates by 0.1 a frame to 10 instead of moving at 10 at once.
    pub ski_lift: bool,
}

impl TrackPlatform {
    /// One `platform_on_track_act_move_along_track` position update
    /// (`platform_on_track_update_pos_or_spawn_ball(0, ..)`).
    pub fn step(&mut self) -> TrackStep {
        if self.prev_flags == i32::from(WAYPOINT_FLAGS_END) && !self.return_to_start {
            return TrackStep::Stopped;
        }
        if self.prev_flags != 0 && self.ski_lift {
            return TrackStep::Stopped;
        }
        if self.ski_lift {
            // obj_forward_vel_approach(10.0, 0.1f)
            let delta = if self.speed > 10.0 { -0.1f32 } else { 0.1 };
            self.speed += delta;
            if (self.speed - 10.0) * delta >= 0.0 {
                self.speed = 10.0;
            }
        } else {
            self.speed = 10.0;
        }
        let initial_prev = self.prev;
        let mut next = initial_prev;
        let mut prev;
        self.prev_flags = 0;
        let mut amount = self.speed;
        let mut lap_start = None;
        let [mut x, mut y, mut z] = self.pos;
        let (mut dx, mut dy, mut dz, mut dist);
        loop {
            prev = next;
            next += 1;
            let Some(mut w) = self.waypoints.get(next).copied() else {
                return TrackStep::Stopped;
            };
            if w.flags == WAYPOINT_FLAGS_END {
                self.prev_flags = i32::from(WAYPOINT_FLAGS_END);
                if !self.return_to_start {
                    return TrackStep::Stopped;
                }
                if lap_start == Some(amount) {
                    return TrackStep::Stopped;
                }
                lap_start = Some(amount);
                next = 0;
                w = self.waypoints[0];
            }
            dx = w.pos[0] - x;
            dy = w.pos[1] - y;
            dz = w.pos[2] - z;
            dist = (dx * dx + dy * dy + dz * dz).sqrt();
            // Move directly to the next waypoint, even if it is farther than amount.
            amount -= dist;
            x += dx;
            y += dy;
            z += dz;
            if !(amount > 0.0) {
                break;
            }
        }
        // Having moved too far, come back along the last leg.
        let back = amount / dist;
        x += dx * back;
        y += dy * back;
        z += dz * back;
        if prev != initial_prev {
            if self.prev_flags == 0 {
                self.prev_flags = i32::from(self.waypoints[initial_prev].flags);
            }
            self.prev = prev;
        }
        self.pos = [x, y, z];
        TrackStep::Moved
    }

    /// The position after `frames` updates (`None` once the track stops).
    pub fn at(&self, frames: u32) -> Option<Point> {
        let mut p = self.clone();
        for _ in 0..frames {
            if p.step() == TrackStep::Stopped {
                return None;
            }
        }
        Some(p.pos)
    }

    /// **Phase-locked arrival.** The first update `k` in `0..=horizon` at
    /// which Mario, needing `travel(position)` frames to reach the platform's
    /// position at that time, is there no later than the platform:
    /// `travel(pos_k) <= k`. Returns `(k, pos_k)`.
    pub fn arrival(&self, travel: impl Fn(Point) -> f32, horizon: u32) -> Option<(u32, Point)> {
        let mut p = self.clone();
        for k in 0..=horizon {
            if travel(p.pos) <= k as f32 {
                return Some((k, p.pos));
            }
            if p.step() == TrackStep::Stopped {
                return None;
            }
        }
        None
    }
}

/// Short-horizon rigid-body extrapolation of a world-space contact point.
/// Angles wrap at one turn. Refit from consecutive live poses every update.
pub(super) fn lead(prev: &obrrt_core::Obj, now: &obrrt_core::Obj, point: Point, dt: f32) -> Point {
    use obrrt_core::target::{add, scale, sub};
    let mut r = sub(point, now.pos);
    let rad = std::f32::consts::TAU / 65536.;
    let rotate = |r: &mut Point, i: usize, j: usize, a: f32| {
        let (s, c) = a.sin_cos();
        (r[i], r[j]) = (c * r[i] - s * r[j], s * r[i] + c * r[j]);
    };
    let angle = |a: i32, b: i32| a.wrapping_sub(b) as i16 as f32 * rad * dt;
    rotate(&mut r, 2, 0, -(now.yaw as f32) * rad);
    rotate(&mut r, 0, 1, angle(now.pitch_roll[1], prev.pitch_roll[1]));
    rotate(&mut r, 1, 2, angle(now.pitch_roll[0], prev.pitch_roll[0]));
    rotate(
        &mut r,
        2,
        0,
        now.yaw as f32 * rad + angle(now.yaw, prev.yaw),
    );
    add(add(now.pos, r), scale(sub(now.pos, prev.pos), dt))
}
#[cfg(test)]
mod tests {
    use super::*;

    /// BitFS pyramid 2 and the lava under it (docs/ASTRA_BITFS_0XA_BREAKTHROUGH.md).
    const PIVOT: Point = [-1945.0, -3225.0, -715.0];
    const LAVA_Y: f32 = -3071.0;

    #[test]
    fn approach_by_increment_never_overshoots_and_matches_the_c_branches() {
        assert_eq!(approach_by_increment(1.0, 0.0, 0.01), 0.01);
        assert_eq!(approach_by_increment(0.005, 0.0, 0.01), 0.005);
        assert_eq!(approach_by_increment(-1.0, 0.0, 0.01), -0.01);
        assert_eq!(approach_by_increment(-0.005, 0.0, 0.01), -0.005);
        assert_eq!(approach_by_increment(0.3, 0.3, 0.01), 0.3);
        // goal - src == inc exactly is a full step, not a snap.
        assert_eq!(approach_by_increment(0.01, 0.0, 0.01), 0.01);
    }

    #[test]
    fn goal_normal_is_the_normalised_lever_and_inverts_in_closed_form() {
        assert_eq!(tilt_goal(None), [0.0, 1.0, 0.0]);
        // dy = 500 makes the length at least 500, so the centre is straight up.
        assert_eq!(tilt_goal(Some([0.0, 0.0])), [0.0, 1.0, 0.0]);
        let g = tilt_goal(Some([300.0, -400.0]));
        // sqrt(300^2 + 500^2 + 400^2) = 707.1068
        assert!(
            (g[0] - 0.424264).abs() < 1e-6
                && (g[1] - 0.707107).abs() < 1e-6
                && (g[2] + 0.565685).abs() < 1e-6
        );
        for (nx, nz) in [(0.4f32, 0.0f32), (-0.37, 0.37), (0.1, -0.52), (-0.6, -0.2)] {
            let [dx, dz] = offset_for_goal(nx, nz).unwrap();
            let back = tilt_goal(Some([dx, dz]));
            assert!(
                (back[0] - nx).abs() < 2e-6 && (back[2] - nz).abs() < 2e-6,
                "{nx},{nz} -> {back:?}"
            );
            // The one-axis hyperbola passes through the same point.
            assert!((offset_for_goal_component(nx, dz).unwrap() - dx).abs() < 0.01);
        }
        assert!(offset_for_goal(0.8, 0.7).is_none());
        // |nx| = 0.4 needs 218.2 units of offset on the axis.
        assert!((offset_for_goal(0.4, 0.0).unwrap()[0] - 218.218).abs() < 0.01);
    }

    #[test]
    fn transform_is_orthonormal_and_carries_the_top_face_outward_as_it_tilts() {
        let level = align_terrain_normal([0.0, 1.0, 0.0]);
        assert_eq!(level, [[1.0, 0.0, 0.0], [0.0, 1.0, 0.0], [0.0, 0.0, 1.0]]);
        let m = align_terrain_normal([-0.4, 0.9, 0.3]);
        for i in 0..3 {
            for j in 0..3 {
                let d: f32 = (0..3).map(|k| m[i][k] * m[j][k]).sum();
                assert!((d - if i == j { 1.0 } else { 0.0 }).abs() < 1e-6);
            }
        }
        // A point on the low (-x) edge moves further out: the coupling.
        let flat = pyramid_top_offset([0.0, 1.0, 0.0], [-306.0, 0.0]);
        let tilted = pyramid_top_offset([-0.4, 0.9165, 0.0], [-306.0, 0.0]);
        assert_eq!(flat, [-306.0, 307.0, 0.0]);
        assert!(tilted[0] < -400.0 && tilted[1] < 165.0, "{tilted:?}");
        assert!(
            tilt_goal(Some([tilted[0], tilted[2]]))[0]
                < tilt_goal(Some([flat[0], flat[2]]))[0] - 0.1
        );
    }

    #[test]
    fn normal_ode_steps_each_component_by_one_hundredth_and_returns_upright() {
        let mut p = TiltingPyramid::LEVEL;
        // First contact: tilts, but Mario is not displaced yet.
        let rider = [-300.0f32, 307.0, 300.0];
        assert_eq!(p.step(Some(rider)), [0.0; 3]);
        assert!(p.mario_on);
        assert_eq!(p.normal, [-0.01, 1.0 - 0.01, 0.01]);
        // Second frame: displaced by (T_new - T_old) * rider.
        let old = align_terrain_normal(p.normal);
        let d = p.step(Some(rider));
        let new = align_terrain_normal(p.normal);
        let (b, a) = (linear_mul(&old, rider), linear_mul(&new, rider));
        assert_eq!(d, [a[0] - b[0], a[1] - b[1], a[2] - b[2]]);
        assert!(d != [0.0; 3]);
        // ny follows its own goal 500 / d = 0.7625 and snaps onto it.
        let goal = tilt_goal(Some([rider[0], rider[2]]));
        for _ in 0..60 {
            p.step(Some(rider));
        }
        assert_eq!(
            p.normal, goal,
            "all three components rest exactly on the goal"
        );
        // Stepping off: back to (0, 1, 0), the flag drops at once.
        p.step(None);
        assert!(!p.mario_on);
        for _ in 0..80 {
            p.step(None);
        }
        assert_eq!(p.normal, [0.0, 1.0, 0.0]);
    }

    #[test]
    fn backward_bound_counts_the_games_float_steps() {
        let level = [0.0f32, 1.0, 0.0];
        // Forty float steps of 0.01f fall just short of 0.4 (0.39999995): 41.
        let mut n = 0.0f32;
        for _ in 0..40 {
            n += 0.01;
        }
        assert!(n < 0.4);
        assert_eq!(tilt_lower_bound(level, TiltTarget([0.4, 0.0])), 41);
        assert_eq!(tilt_lower_bound(level, TiltTarget([-0.4, 0.0])), 41);
        assert_eq!(tilt_lower_bound(level, TiltTarget([-0.2, 0.37])), 38);
        assert_eq!(
            tilt_lower_bound([-0.5, 0.8, 0.1], TiltTarget([-0.4, 0.0])),
            0
        );
        // Coming back from the wrong side costs the extra distance.
        assert_eq!(
            tilt_lower_bound([0.1, 0.99, 0.0], TiltTarget([-0.1, 0.0])),
            21
        );
        assert!(tilt_reachable_within(level, TiltTarget([0.4, 0.0]), 41));
        assert!(!tilt_reachable_within(level, TiltTarget([0.4, 0.0]), 40));
        assert!(TiltTarget([0.0, 0.0]).met(level));
        assert_eq!(
            TiltTarget([-0.4, 0.0]).remaining([-0.25, 0.9, 0.3]),
            0.4 - 0.25
        );
    }

    #[test]
    fn stationary_rider_plan_attains_the_bound_on_the_diagonal_and_one_axis() {
        for target in [
            TiltTarget([-0.37, 0.37]),
            TiltTarget([-0.4, 0.0]),
            TiltTarget([0.0, 0.45]),
            TiltTarget([0.3, -0.3]),
        ] {
            let plan =
                solve_tilt(TiltingPyramid::LEVEL, target, 46.0).expect("reachable from the corner");
            assert_eq!(
                plan.frames,
                tilt_lower_bound([0.0, 1.0, 0.0], target),
                "{target:?}"
            );
            assert!(plan.optimal);
            // The stand point is on the top face, on the target's side.
            for (t, l) in target.0.iter().zip(plan.stand_local) {
                assert!((PYRAMID_TOP_MIN..=PYRAMID_TOP_MAX).contains(&l));
                assert!(*t == 0.0 && l == 0.0 || t.signum() == l.signum());
            }
            // Replaying the plan with the exact update meets the manifold on that frame, not before.
            let mut p = TiltingPyramid::LEVEL;
            for k in 0..plan.frames {
                assert!(!target.met(p.normal), "{target:?} met early at {k}");
                p.step(Some(pyramid_top_offset(p.normal, plan.stand_local)));
            }
            assert!(target.met(p.normal));
        }
        // 0.52 on one axis needs the growth from the coupling: the flat goal
        // at the inset edge is 261 / sqrt(261^2 + 500^2) = 0.463.
        let hard = TiltTarget([0.52, 0.0]);
        assert!(tilt_goal(Some([PYRAMID_TOP_MAX - 46.0, 0.0]))[0] < 0.47);
        let plan = solve_tilt(TiltingPyramid::LEVEL, hard, 46.0).unwrap();
        assert_eq!(plan.frames, 53);
        // Nothing on the top face settles at 0.9.
        assert!(solve_tilt(TiltingPyramid::LEVEL, TiltTarget([0.9, 0.0]), 46.0).is_none());
    }

    #[test]
    fn control_law_returns_a_full_rate_offset_and_leaves_good_ones_alone() {
        let target = TiltTarget([-0.4, 0.3]);
        let normal = [-0.2f32, 0.95, 0.1];
        // Standing at the centre drives nothing.
        assert!(drive_margin(normal, target, [0.0, 0.0]) < 0.0);
        let fixed = drive_offset(normal, target, [0.0, 0.0], 0.01);
        assert!(drive_margin(normal, target, fixed) >= 0.0, "{fixed:?}");
        assert!(fixed[0] < 0.0 && fixed[1] > 0.0);
        // The correction is minimal: just past the two hyperbolas.
        assert!(drive_margin(normal, target, [fixed[0] * 0.8, fixed[1] * 0.8]) < 0.0);
        // A rider already past both boundaries is not moved.
        let far = [-290.0f32, 250.0];
        assert!(drive_margin(normal, target, far) > 0.0);
        assert_eq!(drive_offset(normal, target, far, 0.01), far);
        // Met components are ignored: only z is corrected here.
        let half = drive_offset([-0.45, 0.85, 0.1], target, [0.0, 0.0], 0.01);
        assert_eq!(half[0], 0.0);
        assert!(half[1] > 0.0);
        // Following the law from the centre meets the manifold in the bound.
        let mut p = TiltingPyramid::LEVEL;
        let mut frames = 0;
        while !target.met(p.normal) {
            let [dx, dz] = drive_offset(p.normal, target, [0.0, 0.0], 0.005);
            p.step(Some([dx, 300.0, dz]));
            frames += 1;
            assert!(frames < 100);
        }
        assert_eq!(frames, tilt_lower_bound([0.0, 1.0, 0.0], target));
    }

    #[test]
    fn level_pyramid_loads_two_floors_and_four_ceilings_from_integer_vertices() {
        let surfaces = pyramid_surfaces([0.0, 1.0, 0.0], PIVOT);
        assert_eq!(surfaces.len(), 6);
        let classes: Vec<_> = surfaces.iter().map(DynSurface::class).collect();
        assert_eq!(&classes[..2], [SurfaceClass::Floor; 2]);
        assert_eq!(&classes[2..], [SurfaceClass::Ceiling; 4]);
        assert_eq!(surfaces[0].n, [0.0, 1.0, 0.0]);
        assert_eq!(surfaces[0].v[0], [-1945 + 307, -3225 + 307, -715 - 306]);
        // The sides rise at 45 degrees from the apex: under the body the
        // ceiling is as high above the pivot as the point is far from the axis.
        let ceil = pyramid_ceil(
            [0.0, 1.0, 0.0],
            PIVOT,
            PIVOT[0] - 200.0,
            LAVA_Y + 80.0,
            PIVOT[2],
        )
        .unwrap();
        assert!((ceil - (PIVOT[1] + 200.0)).abs() < 1.5, "{ceil}");
        // Outside the footprint there is no pyramid ceiling.
        assert!(
            pyramid_ceil(
                [0.0, 1.0, 0.0],
                PIVOT,
                PIVOT[0] - 320.0,
                LAVA_Y + 80.0,
                PIVOT[2]
            )
            .is_none()
        );
        // A ceiling more than 78 below the probe is skipped (exposed-ceiling rule).
        assert!(
            pyramid_ceil(
                [0.0, 1.0, 0.0],
                PIVOT,
                PIVOT[0] - 200.0,
                PIVOT[1] + 300.0,
                PIVOT[2]
            )
            .is_none()
        );
    }

    #[test]
    fn squish_pocket_follows_the_low_edge_out_over_the_lava() {
        // Level: at 300 from the axis the underside is 146 above the lava
        // (300 - 154), inside the 150 limit; at 310 there is no ceiling.
        let gap = squish_gap([0.0, 1.0, 0.0], PIVOT, PIVOT[0], PIVOT[2] + 300.0, LAVA_Y).unwrap();
        assert!((gap - 146.0).abs() < 2.0, "{gap}");
        assert!(squishes(
            [0.0, 1.0, 0.0],
            PIVOT,
            PIVOT[0],
            PIVOT[2] + 300.0,
            LAVA_Y
        ));
        assert!(!squishes(
            [0.0, 1.0, 0.0],
            PIVOT,
            PIVOT[0],
            PIVOT[2] + 330.0,
            LAVA_Y
        ));
        // The measured v3 squish: Mario pinned by the track wall 359 past the
        // pivot in +z under a +z tilt, ceiling about 87 above the lava. The
        // level pyramid does not reach that far; a +z tilt near 0.19 does and
        // leaves that gap.
        let (x, z) = (PIVOT[0], PIVOT[2] + 359.0);
        assert!(squish_gap([0.0, 1.0, 0.0], PIVOT, x, z, LAVA_Y).is_none());
        let (lo, hi) = squish_tilt_window(PIVOT, [0.0, 1.0], x, z, LAVA_Y, 0.6).unwrap();
        assert!(
            lo > 0.1 && lo < 0.2 && hi > lo && hi < 0.45,
            "window {lo}..{hi}"
        );
        let mid = 0.19f32;
        let gap = squish_gap([0.0, (1.0 - mid * mid).sqrt(), mid], PIVOT, x, z, LAVA_Y).unwrap();
        assert!((60.0..=110.0).contains(&gap), "{gap}");
        // The window is one-sided: tilting the other way lifts that edge away.
        assert!(squish_tilt_window(PIVOT, [0.0, -1.0], x, z, LAVA_Y, 0.6).is_none());
        // Past the window the edge has dipped to the lava and the ceiling is gone.
        assert!(!squishes(
            [0.0, (1.0f32 - 0.25).sqrt(), 0.5],
            PIVOT,
            x,
            z,
            LAVA_Y
        ));
    }

    #[test]
    fn pendulum_draw_matches_the_three_rng_calls_and_their_odds() {
        // Brute force over the whole cycle against the definition.
        let (mut fast, mut delayed, mut total) = (0u32, 0u32, 0u32);
        let mut delays = [0u32; 35];
        let mut seed = 0u16;
        for _ in 0..obrrt_core::rng::RNG_CYCLE_LEN {
            let d = pendulum_draw(seed);
            let s1 = random_u16(seed);
            let s2 = random_u16(s1);
            assert_eq!(d.accel == 42, s1 % 3 == 0);
            assert_eq!(d.delay != 0, s2 % 2 == 0);
            assert_eq!(d.calls, if s2 % 2 == 0 { 3 } else { 2 });
            assert_eq!(d.seed_after, if s2 % 2 == 0 { random_u16(s2) } else { s2 });
            if d.delay != 0 {
                assert_eq!(
                    u32::from(d.delay),
                    5 + (30 * u32::from(d.seed_after)) / 65536
                );
            }
            fast += u32::from(d.accel == 42);
            delayed += u32::from(d.delay != 0);
            delays[usize::from(d.delay)] += 1;
            total += 1;
            seed = random_u16(seed);
        }
        let share = |n: u32| f64::from(n) / f64::from(total);
        assert!((share(fast) - 1.0 / 3.0).abs() < 0.01, "{}", share(fast));
        assert!((share(delayed) - 0.5).abs() < 0.01, "{}", share(delayed));
        assert!(delays[1..5].iter().all(|&n| n == 0) && delays[5..35].iter().all(|&n| n > 0));
        // The basin of the opening's first draw (42.0, no delay) is one seed in six.
        let basin = pendulum_draw_basin(|d| d.accel == 42 && d.delay == 0);
        assert!(
            (basin.len() as f64 / 65536.0 - 1.0 / 6.0).abs() < 0.01,
            "{}",
            basin.len()
        );
        assert!(basin.iter().all(|&s| random_u16(s) % 3 == 0));
    }

    #[test]
    fn pendulum_swings_reproduce_the_measured_extremes_and_the_launch_law() {
        // Spawn swing in random mode: 13.0 from 6500 down to -6812, the
        // first redraw on the 64th update (rel +63).
        let p = TtcPendulum::spawn(TTC_SPEED_RANDOM);
        assert_eq!((p.angle, p.accel, p.accel_dir), (6500.0, 13.0, 1.0));
        assert_eq!(p.frames_to_reversal(400), Some(64));
        // Without a draw the model refuses to guess, and does not move.
        let mut q = p;
        for _ in 0..63 {
            assert_eq!(q.step(&mut |_| None), Ok(false));
        }
        let before = q;
        assert_eq!(q.step(&mut |_| None), Err(NeedsDraw));
        assert_eq!(q, before);
        // Launch law: draws (42, d1) then (13, d2) put the bob back at roll
        // 4573 on the update 118 + d1 + d2 (oTimer), i.e. rel 117 + d1 + d2.
        for (d1, d2) in [(0, 0), (0, 5), (0, 8), (0, 7), (6, 0), (3, 11)] {
            let mut p = TtcPendulum::spawn(TTC_SPEED_RANDOM);
            let mut draws = vec![(13.0, d2), (42.0, d1)];
            let mut updates = 0;
            let mut extremes = Vec::new();
            while !(p.reflect_ready(4600.0) && extremes.len() == 2) {
                if p.step(&mut |_| draws.pop()).unwrap() {
                    extremes.push(p.angle);
                }
                updates += 1;
                assert!(updates < 400);
            }
            assert_eq!(extremes, [-6812.0, 6796.0]);
            assert_eq!(updates, 118 + d1 + d2, "draws ({d1}, {d2})");
            assert_eq!(p.roll(), 4573);
            assert_eq!(p.vel, -13.0 * 18.0);
        }
        // A 42.0 return swing is ready 10 updates after its extreme (roll 4486).
        let mut p = TtcPendulum::from_obj_fields(6796, 42.0, 0, 0.0, TTC_SPEED_RANDOM);
        for _ in 0..10 {
            p.step(&mut |_| None).unwrap();
        }
        assert!(p.reflect_ready(4600.0));
        assert_eq!(p.roll(), 4486);
    }

    #[test]
    fn intercept_agrees_with_the_pinned_launch_timers_and_waits_out_the_lead() {
        let at = |roll, accel, delay, vel| {
            TtcPendulum::from_obj_fields(roll, accel, delay, vel, TTC_SPEED_RANDOM)
        };
        let frames = |p, lead| pendulum_intercept(p, 4600.0, lead, &opening_draw, 400);
        // The eight measured launches (lens tests `ttc_pendulum_launch_timer_*`): oTimer + k.
        for (timer, p, launch, exact) in [
            (100, at(6796, 13.0, 8, 0.0), 126, true),
            (100, at(6796, 13.0, 7, 0.0), 125, true),
            (106, at(6796, 13.0, 0, 0.0), 124, true),
            (100, at(6796, 13.0, 5, 0.0), 123, true),
            (123, at(4807, 13.0, 0, -17.0 * 13.0), 124, true),
            (124, at(4573, 13.0, 0, -18.0 * 13.0), 124, true),
            (100, at(6796, 42.0, 0, 0.0), 110, true),
            (64, at(-6812, 42.0, 6, 0.0), 124, false),
        ] {
            let hit = frames(p, 0).unwrap();
            assert_eq!((timer + hit.event_frame as i32, hit.exact), (launch, exact));
            assert_eq!(hit.wait, hit.event_frame);
        }
        // The 27-frame ladder fits before a launch 18 updates away only on the next pass.
        let p = at(6796, 13.0, 0, 0.0);
        assert_eq!(
            frames(p, 18),
            Some(Intercept {
                event_frame: 18,
                wait: 0,
                exact: true
            })
        );
        let late = frames(p, 27).unwrap();
        assert!(late.event_frame > 100 && !late.exact, "{late:?}");
        assert_eq!(late.wait, late.event_frame - 27);
        // Fixed speeds never redraw: every pass is exact and periodic.
        let slow = TtcPendulum::spawn(TTC_SPEED_SLOW);
        let first = pendulum_intercept(slow, 4600.0, 0, &|_| None, 2000).unwrap();
        let second =
            pendulum_intercept(slow, 4600.0, first.event_frame + 30, &|_| None, 2000).unwrap();
        assert!(first.exact && second.exact);
        assert!(second.event_frame > first.event_frame + 100);
        assert_eq!(
            pendulum_intercept(
                TtcPendulum::spawn(TTC_SPEED_STOPPED),
                4600.0,
                0,
                &|_| None,
                500
            ),
            None
        );
    }

    #[test]
    fn seeded_pendulum_follows_the_live_rng_through_two_redraws() {
        let mut seed = 0x1234u16;
        let mut p = TtcPendulum::spawn(TTC_SPEED_RANDOM);
        let mut draws = Vec::new();
        for _ in 0..400 {
            let before = seed;
            if p.step_seeded(&mut seed) {
                let d = pendulum_draw(before);
                assert_eq!((p.accel, p.delay), (f32::from(d.accel), i32::from(d.delay)));
                assert_eq!(seed, d.seed_after);
                draws.push(d);
            } else {
                assert_eq!(seed, before, "the pendulum touches RNG only at a redraw");
            }
        }
        assert!(draws.len() >= 2);
    }

    #[test]
    fn ridden_seesaw_integrates_torque_with_fast_deceleration_and_the_clamp() {
        let mut s = Seesaw { pitch: 0, vel: 0.0 };
        // lever 100: +2.0 a frame; the pitch advances by the truncated old velocity.
        for _ in 0..3 {
            s.step(Some(100.0));
        }
        assert_eq!((s.pitch, s.vel), (0 + 2 + 4, 6.0));
        // Stepping to the other side brakes at double strength.
        s.step(Some(-100.0));
        assert_eq!((s.pitch, s.vel), (12, 2.0));
        // The velocity saturates at 50.
        let mut fast = Seesaw { pitch: 0, vel: 0.0 };
        for _ in 0..200 {
            fast.step(Some(400.0));
        }
        assert_eq!(fast.vel, 50.0);
        // Unridden: the existing forecast's numbers (advance, then oscillate).
        let mut free = Seesaw {
            pitch: 104000,
            vel: -50.0,
        };
        free.step(None);
        free.step(None);
        assert_eq!(free.pitch, 103794);
        // Small swings settle exactly on zero.
        let mut rest = Seesaw {
            pitch: 40,
            vel: 0.0,
        };
        for _ in 0..200 {
            rest.step(None);
        }
        assert_eq!((rest.pitch, rest.vel), (0, 0.0));
    }

    #[test]
    fn seesaw_inverse_finds_the_lever_and_the_time_optimal_frame() {
        let rest = Seesaw { pitch: 0, vel: 0.0 };
        // Forward: lever 250 for 30 frames.
        let reached = rest.pitch_after(250.0, 30);
        assert_eq!(reached, (0..30).map(|k| (5 * k).min(50)).sum::<i32>());
        // Inverse: the lever for that pitch in 30 frames is 250 or just under
        // (truncation makes the map a staircase), and never overshoots by a step.
        let lever = seesaw_lever_for_pitch(rest, reached, 30, 600.0).unwrap();
        assert!(lever <= 250.0 + 1e-3 && lever > 240.0, "{lever}");
        assert!(rest.pitch_after(lever, 30) >= reached);
        assert!(rest.pitch_after(lever - 2.0, 30) < reached);
        // Negative targets mirror.
        let neg = seesaw_lever_for_pitch(rest, -reached, 30, 600.0).unwrap();
        assert!((neg + lever).abs() < 0.5, "{neg} vs {lever}");
        // Out of reach in the time allowed.
        assert_eq!(seesaw_lever_for_pitch(rest, 30000, 10, 600.0), None);
        // Time-optimal: the largest lever; a smaller one is never sooner.
        let quick = seesaw_min_frames(rest, 2000, 600.0, 400).unwrap();
        let slow = seesaw_min_frames(rest, 2000, 300.0, 400).unwrap();
        assert!(quick < slow, "{quick} vs {slow}");
        assert!(
            rest.pitch_after(600.0, quick) >= 2000 && rest.pitch_after(600.0, quick - 1) < 2000
        );
        // A moving plank must be braked first: the inverse accounts for it.
        let falling = Seesaw {
            pitch: -300,
            vel: -20.0,
        };
        let up = seesaw_min_frames(falling, 0, 600.0, 400).unwrap();
        assert!(
            up > seesaw_min_frames(
                Seesaw {
                    pitch: -300,
                    vel: 0.0
                },
                0,
                600.0,
                400
            )
            .unwrap()
        );
        // The lever is the signed distance along the plank.
        assert!((seesaw_lever([0.0; 3], 0, [0.0, 0.0, 200.0]) - 200.0).abs() < 1e-3);
        assert!((seesaw_lever([0.0; 3], 0x4000, [150.0, 0.0, 0.0]) - 150.0).abs() < 1e-2);
        assert!(seesaw_lever([0.0; 3], 0, [200.0, 0.0, 0.0]).abs() < 1e-2);
    }

    #[test]
    fn elevator_waits_twenty_two_updates_then_rides_reverses_and_stops_riderless() {
        let mut e = BackAndForth::at_rest(BackAndForth::BITFS_ELEVATOR_MAX);
        // Nobody on it: it only keeps re-arming the countdown.
        e.step(false, false);
        assert_eq!((e.offset, e.vel, e.countdown), (0.0, 0.0, 20));
        // Boarding: the 22nd update is the first that moves.
        let mut offsets = Vec::new();
        for _ in 0..23 {
            e.step(true, false);
            offsets.push(e.offset);
        }
        assert!(offsets[..21].iter().all(|&o| o == 0.0));
        assert_eq!(&offsets[21..], [10.0, 20.0]);
        // Closed form against the exact update, including the clamped top.
        for target in [10.0f32, 15.0, 400.0, 1530.0, 1538.0] {
            let sim =
                BackAndForth::at_rest(1538.0).frames_until(|_| true, |p| p.offset >= target, 400);
            assert_eq!(sim, Some(bf_ride_frames(target)), "offset {target}");
        }
        assert_eq!(bf_ride_frames(1538.0), 21 + 154);
        // At the top it clamps, waits 20 and comes back down with the rider.
        let mut top = BackAndForth::at_rest(1538.0);
        for _ in 0..bf_ride_frames(1538.0) {
            top.step(true, false);
        }
        assert_eq!((top.offset, top.vel, top.countdown), (1538.0, -10.0, 20));
        for _ in 0..21 {
            top.step(true, false);
        }
        assert_eq!(top.offset, 1528.0);
        // Mario steps off on the way up: it finishes the round trip and stops at the start.

        let mut trip = BackAndForth::at_rest(1538.0);
        for k in 0..600 {
            trip.step(k < 40, false);
        }
        assert_eq!((trip.offset, trip.vel), (0.0, 0.0));
        // Too far away on the way out: it turns back early.
        let mut away = BackAndForth {
            offset: 500.0,
            vel: 10.0,
            countdown: 0,
            max_offset: 1538.0,
        };
        away.step(false, true);
        assert_eq!((away.offset, away.vel, away.countdown), (510.0, -10.0, 20));
    }

    fn track(points: &[(i16, Point)], pos: Point, speed: f32) -> TrackPlatform {
        TrackPlatform {
            pos,
            speed,
            waypoints: points
                .iter()
                .map(|&(flags, pos)| Waypoint { flags, pos })
                .collect(),
            prev: 0,
            prev_flags: 0,
            return_to_start: false,
            ski_lift: false,
        }
    }

    #[test]
    fn track_platform_follows_the_polyline_at_ten_a_frame_and_stops_at_the_end() {
        let path = [
            (0, [0.0, 0.0, 0.0]),
            (0, [25.0, 0.0, 0.0]),
            (0, [25.0, 0.0, 100.0]),
            (-1, [0.0; 3]),
        ];
        let mut p = track(&path, [0.0; 3], 0.0);
        let mut seen = Vec::new();
        for _ in 0..5 {
            assert_eq!(p.step(), TrackStep::Moved);
            seen.push(p.pos);
        }
        // 10, 20, then round the corner: 5 left of the third step go along +z.
        // Overshoot and backtrack rounds one ULP below 10 on the first leg.
        assert_eq!(
            seen,
            [
                [10.0f32.next_down(), 0.0, 0.0],
                [20.0, 0.0, 0.0],
                [25.0, 0.0, 5.0],
                [25.0, 0.0, 15.0],
                [25.0, 0.0, 25.0]
            ]
        );
        assert_eq!(p.prev, 1);
        assert_eq!(p.at(7), Some([25.0, 0.0, 95.0]));
        // Landing exactly on a waypoint keeps the old `prev` for one update, as the game does.
        let mut exact = track(&path, [5.0, 0.0, 0.0], 0.0);
        exact.step();
        exact.step();
        assert_eq!((exact.pos, exact.prev), ([25.0, 0.0, 0.0], 0));
        exact.step();
        assert_eq!((exact.pos, exact.prev), ([25.0, 0.0, 10.0], 1));
        // The end of a one-way track: no further prediction.
        assert_eq!(p.at(9), None);
        // A returning track wraps to its first waypoint instead.
        let mut lap = track(&path, [25.0, 0.0, 95.0], 0.0);
        lap.prev = 1;
        lap.return_to_start = true;
        assert_eq!(lap.step(), TrackStep::Moved);
        assert_eq!(lap.prev_flags, -1);
        // The ski lift accelerates by a tenth a frame.
        let mut lift = track(&path, [0.0; 3], 0.0);
        lift.ski_lift = true;
        lift.step();
        lift.step();
        assert!((lift.speed - 0.2).abs() < 1e-6 && (lift.pos[0] - 0.3).abs() < 1e-5);
    }

    #[test]
    fn track_arrival_is_the_first_frame_mario_is_not_late() {
        let path = [
            (0, [0.0, 0.0, 0.0]),
            (0, [1000.0, 0.0, 0.0]),
            (-1, [0.0; 3]),
        ];
        let p = track(&path, [0.0; 3], 10.0);
        // Mario waits ahead at x = 300 and runs 30 a frame: the platform comes to him.
        let mario = [300.0f32, 0.0, 0.0];
        let travel = |at: Point| (at[0] - mario[0]).abs() / 30.0;
        let (k, pos) = p.arrival(travel, 200).unwrap();
        // 300 - 10k <= 30k  =>  k = 8 (220 away from the start, 80 from Mario: 2.67 frames).
        assert_eq!(k, 8);
        assert_eq!(pos, [80.0, 0.0, 0.0]);
        assert!(travel(p.at(7).unwrap()) > 7.0);
        // Chasing from behind at the platform's own speed never closes.
        let behind = [-200.0f32, 0.0, 0.0];
        assert_eq!(p.arrival(|at| (at[0] - behind[0]).abs() / 10.0, 60), None);
    }

    #[test]
    fn rotating_platform_carry_and_pu_launch_inverse_are_exact() {
        // 1. 3D ZXY forward + inverse exact cancellation (platform_displacement.c).
        let carry = RotatingPlatformCarry {
            pivot: [100.0, 200.0, -300.0],
            face_angle: [512, 4096, -256],
            angle_vel: [128, 256, -64],
            platform_vel: [4.0, 0.0, -2.0],
        };
        let target = [3_407_872.0 + 150.0, 250.0, -300.0]; // 52 PUs out in +X!
        let step_off = carry.solve_inverse(target);
        let carried = carry.apply(step_off);
        for i in 0..3 {
            assert!((carried[i] - target[i]).abs() < 1.5, "axis {i}: {carried:?} vs {target:?}");
        }
        assert!((carried[0] - step_off[0]).hypot(carried[2] - step_off[2]) > 80_000.0);

        // 2. Yaw-only PU launch inverse + quarter-step collision-cell validation.
        // At 52 PUs (3,407,872u), delta_yaw = 16 (1/4096 turn) rotates by ~5,227u while keeping
        // both pre-carry and post-carry coordinates inside valid (-8192..8192) PU floor cells!
        let plan = solve_rotating_platform_pu_launch_inverse(
            [0.0, 0.0, 0.0],
            16,
            [400.0, 400.0],
            52..=52,
            [0.0, 0.0, 0.0],
        )
        .expect("PU=52 should yield valid carried & quarter-step position");
        assert_eq!(plan.pu, [52, 52]);
        assert!(plan.qstep_valid);
        assert!(plan.displacement_mag > 4_000.0, "mag={}", plan.displacement_mag);
        let check = solve_rotating_platform_carry_inverse([0.0, 0.0, 0.0], 16, plan.carried_xz);
        assert!((check[0] - plan.step_off_xz[0]).abs() < 1e-2);
        assert!((check[1] - plan.step_off_xz[1]).abs() < 1e-2);
    }
}
/// Snapshot at the end of an object update. The chase and slam depend on
/// Mario. Start the deterministic forecast once the slab has landed.
#[derive(Clone, Copy, Debug)]
pub struct WhompKinematics {
    pub floor_y: f32,
    pub vy: f32,
    pub pos: Point,
    pub yaw: i32,
    pub pitch: i32,
    pub timer: i32,
    pub sub_action: i32,
    pub shake: i32,
    pub king: bool,
    pub health: i32,
}

#[derive(Clone, Copy, Debug)]
pub struct WhompFaces {
    pub back: [Point; 4],
    pub head: [Point; 4],
    pub back_ny: f32,
    pub head_ny: f32,
}

impl WhompKinematics {
    pub fn from_object(o: &obrrt_core::Obj) -> Self {
        Self {
            floor_y: o.home[1],
            vy: 0.,
            pos: o.pos,
            yaw: o.yaw,
            pitch: o.pitch_roll[0],
            timer: o.timer,
            sub_action: if o.pitch_roll[0] < 0x4000 { 10 } else { 0 },
            shake: 0,
            king: o.bhv_name() == "bhvWhompKingBoss",
            health: o.health,
        }
    }

    /// whomp_seg6_collision_06020A0C. The back and head share
    /// vertices 2,3. The front is at local z=-3 (not z=0).
    pub fn faces(&self) -> WhompFaces {
        use obrrt_core::target::{add, scale};
        let k = if self.king { 2. } else { 1. };
        let rad = std::f32::consts::TAU / 65536.;
        let pitch = (self.pitch & !15) as f32 * rad;
        let yaw = (self.yaw & !15) as f32 * rad;
        let vertex = |x, y, z| {
            add(
                self.pos,
                super::rotate(scale([x, y, z], k), [pitch, yaw, 0.]),
            )
            .map(f32::trunc)
        };
        let left = if obrrt_core::version::current() == obrrt_core::Version::Jp {
            -200.
        } else {
            -150.
        };
        let a = vertex(left, 430., -100.);
        let b = vertex(150., 430., -100.);
        WhompFaces {
            back: [a, b, vertex(150., 50., -100.), vertex(left, 50., -100.)],
            head: [a, b, vertex(150., 430., -3.), vertex(left, 430., -3.)],
            back_ny: pitch.sin(),
            head_ny: pitch.cos(),
        }
    }

    /// One whomp_on_ground_general tick. A fatal pound ends the forecast.
    pub fn step(&mut self, pound: bool) -> Option<WhompFaces> {
        if self.sub_action == 10 {
            if self.pitch <= 0 {
                return None;
            }
            self.pitch = (self.pitch - 0x200).max(0);
        } else {
            if self.king && self.sub_action == 1 {
                if self.shake < 10 {
                    self.pos[1] += if self.shake % 2 == 0 { -8. } else { 8. };
                } else {
                    self.sub_action = 10;
                }
                self.shake += 1;
            } else if pound {
                if !self.king || self.health <= 1 {
                    return None;
                }
                self.health -= 1;
                self.sub_action = 1;
                self.shake = 0;
            }
            if self.timer > 100 {
                self.sub_action = 10;
            }
        }
        // cur_obj_move_standard runs after the shake. The floor clips
        // downward offsets and reflects the residual vertical velocity.
        self.vy = (self.vy - 4.).max(-78.);
        self.pos[1] += self.vy;
        if self.pos[1] < self.floor_y {
            self.pos[1] = self.floor_y;
            if self.vy < 0. {
                self.vy *= -0.5;
            }
        }
        self.timer += 1;
        Some(self.faces())
    }
}

/// Object-loop timers are local to the loaded object. Global time is a
/// usable phase coordinate only while the object is updating continuously.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum PhaseControlLever {
    PeriodicGt {
        period: u32,
    },
    RngDriven,
    MarioTriggered,
    MarioWeightCoupled,
    FreePushable,
    /// Path, parent or parameter dependent. Use the sampled trajectory.
    Scripted,
}

pub fn phase_lever(o: &obrrt_core::Obj, setting: u8) -> PhaseControlLever {
    use PhaseControlLever::*;
    let periodic = |period| PeriodicGt { period };
    let spin = |rate: u32| periodic(65536 >> rate.trailing_zeros().min(16));
    match o.bhv_name() {
        "bhvThwomp" | "bhvThwomp2" | "bhvGrindel" => RngDriven,
        "bhvTTCCog"
        | "bhvTTCSpinner"
        | "bhvTTCRotatingSolid"
        | "bhvTTCPendulum"
        | "bhvTTC2DRotator"
        | "bhvTTCElevator"
        | "bhvTTCMovingBar" => match setting {
            TTC_SPEED_RANDOM => RngDriven,
            TTC_SPEED_STOPPED => periodic(1),
            _ if o.bhv_name() == "bhvTTCElevator" => {
                let distance = match o.beh_params >> 16 {
                    0 => 500,
                    n => 100 * n,
                };
                periodic(2 * (1 + distance / if setting == TTC_SPEED_FAST { 10 } else { 6 }))
            }
            _ if o.bhv_name() == "bhvTTCCog" => {
                spin(if setting == TTC_SPEED_FAST { 400 } else { 200 })
            }
            _ if o.bhv_name() == "bhvTTCSpinner" => {
                spin(if setting == TTC_SPEED_FAST { 600 } else { 200 })
            }
            _ => Scripted,
        },
        // Each Tox Box route consists of 8-tick rolls and 21-tick rests.
        "bhvToxBox" => match (o.beh_params >> 16) & 255 {
            0 => periodic(24 * 8 + 27 * 21),
            1 => periodic(16 * 8 + 18 * 21),
            2 => periodic(16 * 8 + 19 * 21),
            _ => Scripted,
        },
        // Twenty 8-tick sections plus 16 ramp ticks and 32 rest ticks per direction.
        "bhvSpindel" => periodic(416),
        "bhvBitfsSinkingPlatforms" => periodic(256),
        "bhvFerrisWheelAxle" | "bhvFerrisWheelPlatform" => spin(400),
        "bhvRrRotatingBridgePlatform" => spin(128),
        "bhvSlidingPlatform2" => {
            let params = o.beh_params >> 16;
            let speed = if matches!((params >> 7) & 7, 5 | 6) {
                10
            } else {
                15
            };
            periodic(2 * (11 + 50 * (params & 63) / speed))
        }
        "bhvWfSolidTowerPlatform" | "bhvWdwExpressElevatorPlatform" => periodic(1),
        "bhvWfSlidingTowerPlatform" => periodic(256),
        "bhvWfSlidingPlatform" if o.action == 0 => RngDriven,
        "bhvWfSlidingPlatform" => periodic(152),
        "bhvWfRotatingWoodenPlatform" => periodic(380),
        "bhvRotatingPlatform" => spin((o.beh_params >> 24) << 4),
        "bhvSeesawPlatform"
        | "bhvBitfsTiltingInvertedPyramid"
        | "bhvLllTiltingInvertedPyramid"
        | "bhvLllRollingLog"
        | "bhvTtmRollingLog" => MarioWeightCoupled,
        "bhvPushableMetalBox" => FreePushable,
        "bhvWfElevatorTowerPlatform"
        | "bhvElevator"
        | "bhvHmcElevatorPlatform"
        | "bhvRrElevatorPlatform"
        | "bhvWdwExpressElevator"
        | "bhvPlatformOnTrack"
        | "bhvWfTumblingBridge"
        | "bhvLllTumblingBridge"
        | "bhvTumblingBridgePlatform"
        | "bhvWhompKingBoss"
        | "bhvSmallWhomp" => MarioTriggered,
        _ => Scripted,
    }
}

/// Snapshot fast path. Stop *before* an unknown random_float call. A
/// controller-conditioned forecast can instead run through the draw.
pub(super) struct LinearCycle {
    pub limits: Point,
    pub mode: i32,
    pub mario_y: f32,
    pub airborne: bool,
    pub pos: Point,
    pub action: i32,
    pub timer: i32,
    pub velocity: f32,
    pub random_timer: i32,
}

impl LinearCycle {
    pub fn step(&mut self, o: &obrrt_core::Obj, aboard: bool, axis: Point, speed: f32) -> bool {
        let old = self.action;
        match o.bhv_name() {
            "bhvThwomp" | "bhvThwomp2" | "bhvGrindel" => match old {
                0 if self.timer > 40 + ((o.beh_params >> 16) & 255) as i32 => {
                    self.pos[1] += 5.;
                    self.action = 1;
                }
                0 => self.pos[1] += 10.,
                1 | 4 if self.timer == 0 => return false,
                1 | 4 if self.timer > self.random_timer => {
                    self.action = if old == 1 { 2 } else { 0 }
                }
                2 => {
                    self.velocity -= 4.;
                    self.pos[1] += self.velocity;
                    if self.pos[1] < o.home[1] {
                        self.pos[1] = o.home[1];
                        self.velocity = 0.;
                        self.action = 3;
                    }
                }
                3 if self.timer > 9 => self.action = 4,
                _ => {}
            },
            "bhvWdwExpressElevator" => match old {
                0 if aboard => self.action = 1,
                1 => {
                    self.pos[1] -= 20.;
                    if self.timer > 132 {
                        self.action = 2;
                    }
                }
                2 if self.timer > 110 => self.action = 3,
                3 => {
                    self.pos[1] += 10.;
                    if self.pos[1] >= o.home[1] {
                        self.pos[1] = o.home[1];
                        self.action = 4;
                    }
                }
                4 if !aboard => self.action = 0,
                _ => {}
            },
            "bhvElevator" | "bhvHmcElevatorPlatform" | "bhvRrElevatorPlatform" => {
                let [low, high, mid] = self.limits;
                let mode = self.mode;
                let above = if aboard {
                    self.pos[1] > mid
                } else {
                    self.mario_y > mid
                };
                match old {
                    0 => {
                        self.velocity = 0.;
                        let down = if mode == 2 {
                            self.pos[1] > mid
                        } else {
                            above || mode == 1
                        };
                        if mode != 2 {
                            self.pos[1] = if down { high } else { low };
                        }
                        if aboard {
                            self.action = if down { 2 } else { 1 };
                        }
                    }
                    1 | 2 => {
                        let goal = if old == 1 { 10. } else { -10. };
                        self.velocity = approach_by_increment(goal, self.velocity, 2.);
                        self.pos[1] += self.velocity;
                        if old == 1 && self.pos[1] > high {
                            self.pos[1] = high;
                            self.action = if mode == 0 && self.mario_y < mid && !aboard {
                                2
                            } else {
                                3
                            };
                        } else if old == 2 && self.pos[1] < low {
                            self.pos[1] = low;
                            self.action = if mode == 1 {
                                4
                            } else if mode == 0 && above {
                                1
                            } else {
                                3
                            };
                        }
                    }
                    3 | 4 => {
                        self.velocity = 0.;
                        if !aboard && !self.airborne {
                            self.action = old - 3;
                        }
                    }
                    _ => return false,
                }
            }
            "bhvSlidingPlatform2" => {
                let [direction, length, offset] = &mut self.limits;
                if self.timer > 10 {
                    *offset += self.velocity;
                    if *offset > 0. || *offset < -*length {
                        *offset = offset.clamp(-*length, 0.);
                        self.velocity = -self.velocity;
                        self.timer = 0;
                    }
                }
                self.pos = if *direction != 0. {
                    add(o.home, [0., *offset * *direction, 0.])
                } else {
                    add(o.home, scale(axis, *offset))
                };
            }
            "bhvBitfsSinkingPlatforms" => {
                let sin = super::quarter_step::direction(self.random_timer as i16)[0];
                self.pos[1] = (self.pos[1] as f64 - sin as f64 * 0.58) as f32;
                self.random_timer = self.random_timer.wrapping_add(256);
            }
            "bhvWfElevatorTowerPlatform" => match old {
                0 if aboard => self.action = 1,
                1 | 3 if self.timer > 140 => self.action = (old + 1) % 4,
                1 => self.pos[1] += 5.,
                2 if self.timer > 60 => self.action = 3,
                3 => self.pos[1] -= 5.,
                _ => {}
            },
            "bhvWfSlidingTowerPlatform" => {
                let sign = if old == 0 { -1. } else { 1. };
                self.pos = add(self.pos, scale(axis, sign * speed));
                if self.timer > (380. / speed) as i32 {
                    self.action ^= 1;
                }
            }
            "bhvWfSlidingPlatform" => {
                if old != 0 && self.timer as f32 >= 500. / speed {
                    self.velocity = 0.;
                    self.pos[0] = o.home[0] + if old == 1 { 510. } else { 0. };
                }
                if matches!((old, self.timer), (0, 101..) | (1, 60) | (2, 90)) {
                    self.action = if old == 1 { 2 } else { 1 };
                    self.velocity = if self.action == 1 { speed } else { -speed };
                }
                self.pos[0] += self.velocity;
            }
            _ => return false,
        }
        self.timer = if self.action == old {
            self.timer + 1
        } else {
            0
        };
        true
    }
}

/// checkerboard_platform.inc.c. Both turns advance face pitch positively,
/// but the sign of the circular translation alternates.
pub(super) struct Checkerboard {
    pub pos: Point,
    pub action: i32,
    pub timer: i32,
    pub travel: i32,
    pub turn_speed: f32,
    pub axis: Point,
    pub pitch: i16,
    pub move_pitch: i16,
}

impl Checkerboard {
    pub fn step(&mut self) -> bool {
        let old = self.action;
        let sign = if old <= 2 { 1. } else { -1. };
        match old {
            1 | 3 => {
                self.move_pitch = 0;
                self.pos[1] += 10. * sign;
                if self.timer > self.travel {
                    self.action += 1;
                }
            }
            2 | 4 => {
                self.pitch = self.pitch.wrapping_add(512);
                self.move_pitch = self.move_pitch.wrapping_add(512);
                let [sin, _, cos] = super::quarter_step::direction(self.move_pitch);
                self.pos = add(self.pos, scale(self.axis, sign * sin * self.turn_speed));
                self.pos[1] += sign * cos * self.turn_speed;
                if self.timer == 63 {
                    self.action = if old == 2 { 3 } else { 1 };
                }
            }
            _ => return false,
        }
        self.timer = if old == self.action {
            self.timer + 1
        } else {
            0
        };
        true
    }
}

// ---------------------------------------------------------------------------
// 7. Rotating Platform 1-Extra-Frame Carry & PU Magnification (Claim 1.16)
// ---------------------------------------------------------------------------

/// `mtxf_rotate_zxy_and_translate`'s 3x3 rotation part (`math_util.c:272-299`),
/// using SM64's exact 4096-entry sine/cosine lookup (`sins`/`coss`).
pub fn mtxf_rotate_zxy(rot: [i16; 3]) -> Mat3 {
    let [sx, _, cx] = super::quarter_step::direction(rot[0]);
    let [sy, _, cy] = super::quarter_step::direction(rot[1]);
    let [sz, _, cz] = super::quarter_step::direction(rot[2]);
    [
        [cy * cz + sx * sy * sz, cx * sz, -sy * cz + sx * cy * sz],
        [-cy * sz + sx * sy * cz, cx * cz, sy * sz + sx * cy * cz],
        [cx * sy, -sx, cx * cy],
    ]
}

#[inline]
fn linear_transpose_mul(m: &Mat3, v: [f32; 3]) -> [f32; 3] {
    [
        m[0][0] * v[0] + m[0][1] * v[1] + m[0][2] * v[2],
        m[1][0] * v[0] + m[1][1] * v[1] + m[1][2] * v[2],
        m[2][0] * v[0] + m[2][1] * v[1] + m[2][2] * v[2],
    ]
}

/// Exact `apply_platform_displacement(TRUE, platform)` (`platform_displacement.c:92-167`).
///
/// Because `object_list_processor.c:673` invokes `apply_mario_platform_displacement()`
/// *before* `bhv_mario_update()` and *before* `update_mario_platform()` refreshes
/// `gMarioPlatform`, Mario receives **1 extra frame** of displacement on frame `t`
/// after standing within `< 4u` of the platform at the end of frame `t - 1`.
/// At PU distance `r ~ P * 65536` (e.g. `52 PUs = 3.4M` units), `currentObjectOffset`
/// is NOT `s16`-truncated, magnifying small rotations into `O(r * sin(Δθ))` warps.
#[derive(Clone, Copy, Debug, PartialEq)]
pub struct RotatingPlatformCarry {
    pub pivot: Point,
    /// Platform's `oFaceAngle{Pitch,Yaw,Roll}` *after* its frame-`t` update.
    pub face_angle: [i16; 3],
    /// Platform's `oAngleVel{Pitch,Yaw,Roll}` applied on frame `t`.
    pub angle_vel: [i16; 3],
    /// Platform's `[oVelX, 0.0, oVelZ]` applied before rotation.
    pub platform_vel: Point,
}

impl RotatingPlatformCarry {
    fn old_rot(&self) -> [i16; 3] {
        [
            self.face_angle[0].wrapping_sub(self.angle_vel[0]),
            self.face_angle[1].wrapping_sub(self.angle_vel[1]),
            self.face_angle[2].wrapping_sub(self.angle_vel[2]),
        ]
    }

    /// Forward `apply_platform_displacement`: maps pre-carry `pos` to post-carry `pos`.
    pub fn apply(&self, pos: Point) -> Point {
        let x = pos[0] + self.platform_vel[0];
        let y = pos[1];
        let z = pos[2] + self.platform_vel[2];
        if self.angle_vel == [0, 0, 0] {
            return [x, y, z];
        }
        let off = [x - self.pivot[0], y - self.pivot[1], z - self.pivot[2]];
        let old_m = mtxf_rotate_zxy(self.old_rot());
        let rel = linear_transpose_mul(&old_m, off);
        let new_m = mtxf_rotate_zxy(self.face_angle);
        let new_off = linear_mul(&new_m, rel);
        [
            self.pivot[0] + new_off[0],
            self.pivot[1] + new_off[1],
            self.pivot[2] + new_off[2],
        ]
    }

    /// Exact 3D inverse: returns the pre-carry `pos` (step-off world coordinate)
    /// that lands at `target` after one frame of `apply_platform_displacement`.
    pub fn solve_inverse(&self, target: Point) -> Point {
        if self.angle_vel == [0, 0, 0] {
            return [
                target[0] - self.platform_vel[0],
                target[1],
                target[2] - self.platform_vel[2],
            ];
        }
        let target_off = [
            target[0] - self.pivot[0],
            target[1] - self.pivot[1],
            target[2] - self.pivot[2],
        ];
        let new_m = mtxf_rotate_zxy(self.face_angle);
        let rel = linear_transpose_mul(&new_m, target_off);
        let old_m = mtxf_rotate_zxy(self.old_rot());
        let pre_off = linear_mul(&old_m, rel);
        [
            self.pivot[0] + pre_off[0] - self.platform_vel[0],
            self.pivot[1] + pre_off[1],
            self.pivot[2] + pre_off[2] - self.platform_vel[2],
        ]
    }
}

/// Yaw-only closed-form inverse `R(-delta_yaw)` for `solve_rotating_platform_carry_inverse`:
/// given `pivot`, `delta_yaw` (`oAngleVelYaw`), and desired post-carry `target_xz`,
/// returns the exact pre-carry `step_off_xz`!
pub fn solve_rotating_platform_carry_inverse(
    pivot: Point,
    delta_yaw: i16,
    target_xz: [f32; 2],
) -> [f32; 2] {
    let [s, _, c] = super::quarter_step::direction(delta_yaw);
    let dx = target_xz[0] - pivot[0];
    let dz = target_xz[1] - pivot[2];
    // Forward yaw matrix: out_x = c*dx + s*dz, out_z = -s*dx + c*dz; inverse transposes!
    [
        pivot[0] + c * dx - s * dz,
        pivot[2] + s * dx + c * dz,
    ]
}

/// SoA-friendly result for batched PU rotating-platform launch inverse search.
#[derive(Clone, Copy, Debug, PartialEq)]
pub struct RotatingPlatformPuPlan {
    pub pu: [i32; 2],
    pub step_off_xz: [f32; 2],
    pub carried_xz: [f32; 2],
    pub displacement_mag: f32,
    pub qstep_valid: bool,
}

/// Scans `(px, pz)` in `pu_range` (at `65536u` PU spacing) to find a step-off position
/// that (1) lies in valid `(-8192..8192)` collision cells, (2) maps via the 1-extra-frame
/// rotation `delta_yaw` around `pivot` onto `target_xz` (in main-map or matching PU), and
/// (3) keeps all 4 subsequent quarter-steps `q ∈ {1..=4}` of `qstep_vel` inside valid cells.
pub fn solve_rotating_platform_pu_launch_inverse(
    pivot: Point,
    delta_yaw: i16,
    target_xz: [f32; 2],
    pu_range: std::ops::RangeInclusive<i32>,
    qstep_vel: Point,
) -> Option<RotatingPlatformPuPlan> {
    const PU: f32 = 65536.0;
    let mut best: Option<RotatingPlatformPuPlan> = None;
    for px in pu_range.clone() {
        for pz in pu_range.clone() {
            if px == 0 && pz == 0 {
                continue;
            }
            let world_target = [target_xz[0] + px as f32 * PU, target_xz[1] + pz as f32 * PU];
            let step_off_xz = solve_rotating_platform_carry_inverse(pivot, delta_yaw, world_target);
            let step_off = [step_off_xz[0], pivot[1], step_off_xz[1]];
            let carried = [world_target[0], pivot[1], world_target[1]];
            if !super::quarter_step::in_collision_cells(step_off)
                || !super::quarter_step::in_collision_cells(carried)
            {
                continue;
            }
            let path = super::quarter_step::quarters(carried, qstep_vel);
            let qstep_valid = (1..=4).all(|q| super::quarter_step::in_collision_cells(path[q]));
            if !qstep_valid {
                continue;
            }
            let disp = (carried[0] - step_off[0]).hypot(carried[2] - step_off[2]);
            if best.is_none_or(|b| disp > b.displacement_mag) {
                best = Some(RotatingPlatformPuPlan {
                    pu: [px, pz],
                    step_off_xz,
                    carried_xz: [carried[0], carried[2]],
                    displacement_mag: disp,
                    qstep_valid,
                });
            }
        }
    }
    best
}
