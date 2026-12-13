//! `Inverse::SpeedBuild`: analytical speed-building pin-site scanner, breakout-ceiling
//! calculator, and ballistic / slope-carry / redirect preimage solver.
//!
//! Given a target volume + `(min_speed, optional_target_yaw, optional_required_action)`
//! and live static/dynamic level geometry + `water_level` + `terrain_type`:
//! 1. Scans all floor triangles and adjacent walls to discover and rank every legal
//!    speed-building pin site across all 5 families:
//!    - `BrakingHsg` (`CUp`, `ShallowWater`, `SubSlipNeutral`)
//!    - `HyperCrawl` (`ACT_CRAWLING` wall-pin, asymmetric `> 10f` clamp)
//!    - `HyperWalkBuild` (`ACT_WALKING` wall-pin, asymmetric `> 6f` clamp)
//!    - `HyperHoldWalk` (`ACT_HOLD_WALKING` / `ACT_HOLD_HEAVY_WALKING`, `> 16f` / `> 10f`)
//!    - `HyperShell` (`ACT_RIDING_SHELL_GROUND`, no `should_begin_sliding()` check)
//! 2. Computes exact per-frame net acceleration `dv/f` and exact quarter-step breakout
//!    ceiling `fv_max` from SM64's `perform_ground_step` (`qstep = |fv| * ny / 4`,
//!    e.g. `192.0 / ny = 272.90` at PSS `Arch3-W` convex corner `ny = 0.70355`).
//! 3. Evaluates ballistic / carry / redirect feasibility from each pin site to
//!    `target_pos` (`ACT_FREEFALL`, `ACT_BUTT_SLIDE_AIR`, `ACT_SLIDE_KICK` up to
//!    `+370.5u` `g=-2.0` bounce, and `common_landing_action` zero-friction slope carry),
//!    emitting deterministic noise-free `gen0_seeds` and closed-loop `gen0_policies`.

use std::f32::consts::PI;

use obrrt_core::buttons::{A_BUTTON, B_BUTTON, U_CBUTTONS, Z_TRIG};
use obrrt_core::layout::{ACT_FLAG_SWIMMING, SURFACE_CAMERA_BOUNDARY};
use obrrt_core::target::{BoundDirective, BoundKind, Point, Volume, add, scale, sub};
use obrrt_core::{DenseKeep, Eta, GaBudget, GamePad, Mem, Objective, PadPolicy, Precision, St, dist, frames_for, geo};

use super::{Collision, solver};
use crate::extra::tech::cupbraking::{BrakingBypass, all_braking_bypasses};
use crate::extra::tech::hyperbuild::{
    ACT_BRAKING, ACT_BUTT_SLIDE_AIR, ACT_CROUCH_SLIDE, ACT_FREEFALL, ACT_RIDING_SHELL_GROUND,
    ACT_SLIDE_KICK, crawl_net_dv, shell_net_dv, walk_build_net_dv,
};

const DEFAULT_MIN_SPEED: f32 = 100.0;
const MAX_SITES: usize = 12;
const MAX_AIR_FRAMES: f32 = 240.0;
const SLIDE_KICK_BOUNCE_MAX_DY: f32 = 370.5;
const TURN_RATE_PER_FRAME: f32 = 2048.0; // 0x800 AU/frame in update_walking_speed / update_shell_speed

/// Target specification for `Inverse::SpeedBuild`.
#[derive(Clone, Debug)]
pub struct SpeedBuildGoal {
    pub target_pos: Point,
    pub min_speed: f32,
    pub target_yaw: Option<i16>,
    pub required_action: Option<u32>,
}

/// Speed-building mechanism family ranked by the solver.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum SpeedBuildMethod {
    BrakingHsg(BrakingBypass),
    HyperCrawl,
    HyperWalkBuild,
    HyperHoldWalk,
    HyperShell,
}

impl SpeedBuildMethod {
    pub const fn is_negative_builder(self) -> bool {
        !matches!(self, Self::BrakingHsg(_))
    }

    pub const fn name(self) -> &'static str {
        match self {
            Self::BrakingHsg(BrakingBypass::CUp) => "BrakingHsg(CUp)",
            Self::BrakingHsg(BrakingBypass::ShallowWater) => "BrakingHsg(ShallowWater)",
            Self::BrakingHsg(BrakingBypass::SubSlipNeutral) => "BrakingHsg(SubSlipNeutral)",
            Self::HyperCrawl => "HyperCrawl",
            Self::HyperWalkBuild => "HyperWalkBuild",
            Self::HyperHoldWalk => "HyperHoldWalk",
            Self::HyperShell => "HyperShell",
        }
    }
}

/// Post-charge ballistic / carry / redirect transfer mode from pin site to target.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum TransferMode {
    Freefall,
    ButtSlideAir,
    SlideKick,
    SlopeCarry,
}

/// Wall-pin geometry detected adjacent to a sloped floor triangle.
#[derive(Clone, Copy, Debug)]
pub struct WallPinInfo {
    pub pin_pos: Point,
    pub has_wall_pin: bool,
    pub convex_corner_pin: bool,
    /// Blocking probe radius (`50.0` if `upperWall` covers `y+60`, `24.0` if only `lowerWall`).
    pub wall_probe_radius: f32,
}

/// Analytically verified transfer plan from a `PinSite` to `SpeedBuildGoal`.
#[derive(Clone, Copy, Debug)]
pub struct TransferPlan {
    pub mode: TransferMode,
    pub launch_speed: f32,
    pub arrival_speed: f32,
    pub launch_yaw: i16,
    pub flight_frames: f32,
    pub total_frames: f32,
    pub yaw_error: u16,
}

/// Ranked speed-building pin site on a level floor triangle.
#[derive(Clone, Debug)]
pub struct PinSite {
    pub method: SpeedBuildMethod,
    pub pin_pos: Point,
    pub floor_normal: Point,
    pub floor_type: i16,
    /// Exact per-frame net acceleration magnitude `|dv/f|` (> 0).
    pub net_accel: f32,
    /// Signed acceleration per frame (`< 0` for negative builders; signed downhill for braking).
    pub signed_dv: f32,
    /// Facing yaw Mario holds while charging speed (SM64 s16).
    pub build_yaw: i16,
    /// World horizontal motion direction while accelerating (downhill unit vector).
    pub release_dir: Point,
    /// Whether an adjacent wall pins Mario via asymmetric positive-only clamp or convex corner.
    pub has_wall_pin: bool,
    /// Whether two adjacent walls form a convex outside corner (`lowerWall` r=24 clears `upperWall` r=50).
    pub convex_corner_pin: bool,
    /// Floor triangle chord length along `release_dir`.
    pub floor_span: f32,
    /// Exact quarter-step breakout ceiling `fv_max` (`|fv| * ny / 4` vs pin/floor width).
    pub fv_max: f32,
    /// Frames required to charge from `0` to `min_speed` (or `launch_speed`).
    pub charge_frames: f32,
    /// Best feasible transfer/redirect to `target_pos`, if reachable.
    pub transfer: Option<TransferPlan>,
    /// Composite ranking score (higher is better).
    pub score: f32,
}

fn yaw_of(x: f32, z: f32) -> i16 {
    (x.atan2(z) * 32768.0 / PI).round() as i32 as i16
}

fn tri_centroid(tri: &geo::Tri) -> Point {
    [
        (tri.v[0][0] + tri.v[1][0] + tri.v[2][0]) / 3.0,
        (tri.v[0][1] + tri.v[1][1] + tri.v[2][1]) / 3.0,
        (tri.v[0][2] + tri.v[1][2] + tri.v[2][2]) / 3.0,
    ]
}

fn tri_y_at(tri: &geo::Tri, x: f32, z: f32) -> f32 {
    if tri.n[1].abs() < 1e-4 {
        return tri_centroid(tri)[1];
    }
    tri.v[0][1] - (tri.n[0] * (x - tri.v[0][0]) + tri.n[2] * (z - tri.v[0][2])) / tri.n[1]
}

fn excluded_floor(kind: i16) -> bool {
    matches!(kind, 0x01 | 0x0A | 0x12 | 0x22 | 0x23 | 0x24 | 0x2D | 0x38)
}

/// Project a horizontal point onto a triangle's XZ footprint and lift onto its plane.
fn clamp_to_tri_plane(tri: &geo::Tri, p: Point) -> Point {
    let v = Volume::Floor {
        vertices: tri.v,
        height: 0.0,
    };
    let mut q = v.project(p);
    q[1] = tri_y_at(tri, q[0], q[2]);
    q
}

/// Compute `(full_chord_span, forward_ray_dist)` of `tri`'s XZ projection through `origin`
/// along horizontal unit vector `dir`.
pub fn triangle_span_along(tri: &geo::Tri, origin: Point, dir: Point) -> (f32, f32) {
    let dlen = dir[0].hypot(dir[2]);
    if dlen < 1e-5 {
        return (0.0, 0.0);
    }
    let dx = dir[0] / dlen;
    let dz = dir[2] / dlen;
    let mut t_min = f32::INFINITY;
    let mut t_max = f32::NEG_INFINITY;
    // Intersect the infinite line `origin + t * dir` with all 3 triangle edges in XZ.
    for i in 0..3 {
        let a = tri.v[i];
        let b = tri.v[(i + 1) % 3];
        let ex = b[0] - a[0];
        let ez = b[2] - a[2];
        let denom = dx * ez - dz * ex;
        if denom.abs() < 1e-6 {
            continue;
        }
        let qx = a[0] - origin[0];
        let qz = a[2] - origin[2];
        let t = (qx * ez - qz * ex) / denom;
        let u = (qx * dz - qz * dx) / denom;
        if (-1e-4..=1.0 + 1e-4).contains(&u) {
            t_min = t_min.min(t);
            t_max = t_max.max(t);
        }
    }
    if t_min.is_finite() && t_max.is_finite() && t_max >= t_min {
        ((t_max - t_min).max(0.0), t_max.max(0.0))
    } else {
        // Fallback to vertex projection span along `dir`.
        let mut lo = f32::INFINITY;
        let mut hi = f32::NEG_INFINITY;
        for v in &tri.v {
            let proj = (v[0] - origin[0]) * dx + (v[2] - origin[2]) * dz;
            lo = lo.min(proj);
            hi = hi.max(proj);
        }
        ((hi - lo).max(0.0), hi.max(0.0))
    }
}

/// Exact quarter-step breakout ceiling `fv_max` from SM64's `perform_ground_step`
/// (`intendedPos = pos + floor.normal.y * vel / 4`, `mario_step.c:332-333`):
/// - Convex corner pin (`lowerWall` `r=24` -> diameter `48`): `fv_max = 192.0 / ny`
///   (e.g. PSS `Arch3-W` at `ny = 0.70355` -> `272.90`!).
/// - Flat wall pin (`upperWall` `r=50` -> `100`, or `lowerWall` `r=24` -> `48`):
///   `fv_max = 4.0 * (2.0 * wall_probe_radius) / ny`.
/// - Unpinned open slope of chord width `floor_span`: bounded by both quarter-step
///   floor width `4.0 * floor_span / ny` and finite-run acceleration
///   `sqrt(2 * net_accel * floor_span / ny)`.
pub fn breakout_ceiling(
    ny: f32,
    floor_span: f32,
    net_accel: f32,
    has_wall_pin: bool,
    convex_corner_pin: bool,
    wall_probe_radius: f32,
) -> f32 {
    let ny = ny.clamp(0.05, 1.0);
    if convex_corner_pin {
        return 4.0 * 48.0 / ny;
    }
    if has_wall_pin {
        let diameter = (2.0 * wall_probe_radius).max(48.0);
        return 4.0 * diameter / ny;
    }
    let qstep_cap = 4.0 * floor_span.max(0.0) / ny;
    let run_cap = (2.0 * net_accel.max(0.0) * floor_span.max(0.0) / ny).sqrt();
    qstep_cap.min(run_cap)
}

fn wall_y_bounds(w: &geo::Tri) -> (f32, f32) {
    let mut lo = f32::INFINITY;
    let mut hi = f32::NEG_INFINITY;
    for v in &w.v {
        lo = lo.min(v[1]);
        hi = hi.max(v[1]);
    }
    (lo, hi)
}

fn wall_plane_dist_xz(w: &geo::Tri, p: Point) -> f32 {
    let nlen = w.n[0].hypot(w.n[2]).max(1e-6);
    ((p[0] - w.v[0][0]) * w.n[0] + (p[2] - w.v[0][2]) * w.n[2]) / nlen
}

fn wall_near_tri(w: &geo::Tri, tri: &geo::Tri, margin: f32) -> bool {
    if w.kind as u32 == SURFACE_CAMERA_BOUNDARY {
        return false;
    }
    if w.n[0].hypot(w.n[2]) < 0.85 {
        return false;
    }
    let (wy0, wy1) = wall_y_bounds(w);
    let (fy0, fy1) = wall_y_bounds(tri);
    if wy1 < fy0 + 20.0 || wy0 > fy1 + 120.0 {
        return false;
    }
    // Check XZ bounding box overlap expanded by `margin`.
    let bbox = |t: &geo::Tri| {
        let mut x0 = f32::INFINITY;
        let mut x1 = f32::NEG_INFINITY;
        let mut z0 = f32::INFINITY;
        let mut z1 = f32::NEG_INFINITY;
        for v in &t.v {
            x0 = x0.min(v[0]);
            x1 = x1.max(v[0]);
            z0 = z0.min(v[2]);
            z1 = z1.max(v[2]);
        }
        (x0, x1, z0, z1)
    };
    let (wx0, wx1, wz0, wz1) = bbox(w);
    let (fx0, fx1, fz0, fz1) = bbox(tri);
    wx1 + margin >= fx0 && fx1 + margin >= wx0 && wz1 + margin >= fz0 && fz1 + margin >= wz0
}

fn intersect_wall_xz(w1: &geo::Tri, w2: &geo::Tri, y: f32) -> Option<Point> {
    let det = w1.n[0] * w2.n[2] - w1.n[2] * w2.n[0];
    if det.abs() < 0.05 {
        return None;
    }
    let r1 = w1.v[0][0] * w1.n[0] + w1.v[0][2] * w1.n[2];
    let r2 = w2.v[0][0] * w2.n[0] + w2.v[0][2] * w2.n[2];
    let x = (r1 * w2.n[2] - r2 * w1.n[2]) / det;
    let z = (w1.n[0] * r2 - w2.n[0] * r1) / det;
    (x.is_finite() && z.is_finite()).then_some([x, y, z])
}

/// Detect whether `tri` has an adjacent blocking wall (for asymmetric-clamp negative builders)
/// or convex 90-degree outside corner (for `ACT_BRAKING` HSG without `slide_bonk`) opposing
/// Mario's motion along `release_dir`.
pub fn detect_wall_pin(tri: &geo::Tri, walls: &[geo::Tri], release_dir: Point) -> WallPinInfo {
    let center = tri_centroid(tri);
    let nearby: Vec<&geo::Tri> = walls
        .iter()
        .filter(|w| wall_near_tri(w, tri, 85.0))
        .collect();

    // First look for a convex outside corner formed by two non-parallel walls opposing release_dir.
    let mut best_corner: Option<(f32, Point)> = None;
    for (i, w1) in nearby.iter().enumerate() {
        let d1 = w1.n[0] * release_dir[0] + w1.n[2] * release_dir[2];
        for w2 in &nearby[i + 1..] {
            let d2 = w2.n[0] * release_dir[0] + w2.n[2] * release_dir[2];
            let ndot = w1.n[0] * w2.n[0] + w1.n[2] * w2.n[2];
            // Near-orthogonal or obtuse outside corner (e.g. ~90 deg => ndot ~ 0).
            if !(-0.6..=0.5).contains(&ndot) {
                continue;
            }
            if d1 + d2 >= -0.5 {
                continue;
            }
            let Some(corner) = intersect_wall_xz(w1, w2, center[1]) else {
                continue;
            };
            // Offset outward along both wall normals by lowerWall r=24 so Mario stands on the floor.
            let nsum_x = w1.n[0] + w2.n[0];
            let nsum_z = w1.n[2] + w2.n[2];
            let nlen = nsum_x.hypot(nsum_z).max(1e-4);
            let candidate = [
                corner[0] + 24.0 * nsum_x / nlen,
                center[1],
                corner[2] + 24.0 * nsum_z / nlen,
            ];
            let on_tri = clamp_to_tri_plane(tri, candidate);
            let snap_err = (on_tri[0] - candidate[0]).hypot(on_tri[2] - candidate[2]);
            if snap_err <= 85.0 && best_corner.is_none_or(|(e, _)| snap_err < e) {
                best_corner = Some((snap_err, on_tri));
            }
        }
    }
    if let Some((_, pin_pos)) = best_corner {
        return WallPinInfo {
            pin_pos,
            has_wall_pin: true,
            convex_corner_pin: true,
            wall_probe_radius: 24.0,
        };
    }

    // Otherwise look for a single blocking wall opposing `release_dir`.
    let mut best_wall: Option<(f32, Point, f32)> = None;
    for w in &nearby {
        let oppose = -(w.n[0] * release_dir[0] + w.n[2] * release_dir[2]);
        if oppose < 0.35 {
            continue;
        }
        // Pick the triangle vertex furthest along `release_dir` (closest to the wall).
        let anchor = tri
            .v
            .iter()
            .copied()
            .max_by(|a, b| {
                let da = a[0] * release_dir[0] + a[2] * release_dir[2];
                let db = b[0] * release_dir[0] + b[2] * release_dir[2];
                da.total_cmp(&db)
            })
            .unwrap_or(center);
        let plane_d = wall_plane_dist_xz(w, anchor);
        if !(-60.0..=90.0).contains(&plane_d) {
            continue;
        }
        let (wy0, wy1) = wall_y_bounds(w);
        let has_upper = wy0 <= anchor[1] + 60.0 && wy1 >= anchor[1] + 60.0;
        let r = if has_upper { 50.0 } else { 24.0 };
        let shift = r - plane_d;
        let cand = [
            anchor[0] + w.n[0] * shift,
            anchor[1],
            anchor[2] + w.n[2] * shift,
        ];
        let on_tri = clamp_to_tri_plane(tri, cand);
        let err = (on_tri[0] - cand[0]).hypot(on_tri[2] - cand[2]);
        if err <= 85.0 && best_wall.is_none_or(|(best_o, _, _)| oppose > best_o) {
            best_wall = Some((oppose, on_tri, r));
        }
    }
    if let Some((_, pin_pos, r)) = best_wall {
        return WallPinInfo {
            pin_pos,
            has_wall_pin: true,
            convex_corner_pin: false,
            wall_probe_radius: r,
        };
    }

    // Unpinned: use the triangle's uphill entry point so Mario gets the full run length.
    let uphill_pt = tri
        .v
        .iter()
        .copied()
        .min_by(|a, b| {
            let da = a[0] * release_dir[0] + a[2] * release_dir[2];
            let db = b[0] * release_dir[0] + b[2] * release_dir[2];
            da.total_cmp(&db)
        })
        .unwrap_or(center);
    let pin_pos = add(scale(uphill_pt, 0.7), scale(center, 0.3));
    WallPinInfo {
        pin_pos: clamp_to_tri_plane(tri, pin_pos),
        has_wall_pin: false,
        convex_corner_pin: false,
        wall_probe_radius: 0.0,
    }
}

fn air_times(vy: f32, g: f32, dy: f32) -> Vec<f32> {
    let b = vy + 0.5 * g;
    let disc = b * b - 2.0 * g * dy;
    if disc < 0.0 {
        return Vec::new();
    }
    let terminal = ((vy + 75.0) / g).ceil().max(0.0);
    let at_terminal = terminal * (vy - 0.5 * g * (terminal - 1.0));
    let mut roots = Vec::new();
    for mut t in [(b - disc.sqrt()) / g, (b + disc.sqrt()) / g] {
        if t > terminal {
            t = terminal + (at_terminal - dy) / 75.0;
        }
        if (1.0..=MAX_AIR_FRAMES).contains(&t) && !roots.iter().any(|&r: &f32| (r - t).abs() < 0.25) {
            roots.push(t);
        }
    }
    roots
}

/// Evaluate ballistic / carry / redirect transfer feasibility from `site` to `goal`.
pub fn evaluate_transfer(site: &PinSite, goal: &SpeedBuildGoal, start_speed: f32) -> Option<TransferPlan> {
    let delta = sub(goal.target_pos, site.pin_pos);
    let hdist = delta[0].hypot(delta[2]);
    let dy = delta[1];
    let to_target_yaw = if hdist > 1.0 {
        yaw_of(delta[0], delta[2])
    } else {
        site.build_yaw
    };
    let req_act = goal.required_action;

    let allow_mode = |m: TransferMode| match req_act {
        None => true,
        Some(a) if a == ACT_FREEFALL => m == TransferMode::Freefall,
        Some(a) if a == ACT_BUTT_SLIDE_AIR => m == TransferMode::ButtSlideAir,
        Some(a) if a == ACT_SLIDE_KICK => m == TransferMode::SlideKick,
        Some(_) => m == TransferMode::SlopeCarry,
    };

    let mut best: Option<TransferPlan> = None;
    let mut consider = |plan: TransferPlan| {
        if best.is_none_or(|b| plan.total_frames < b.total_frames) {
            best = Some(plan);
        }
    };

    // Negative builders travel along `yaw + 0x8000`; positive builders along `yaw`.
    let launch_yaw_for_motion = |motion_yaw: i16, negative: bool| -> i16 {
        if negative {
            motion_yaw.wrapping_add(i16::MIN)
        } else {
            motion_yaw
        }
    };

    let check_target_yaw = |achieved_yaw: i16| -> Option<u16> {
        match goal.target_yaw {
            None => Some(0),
            Some(want) => {
                let err = achieved_yaw.wrapping_sub(want).unsigned_abs();
                (err <= 0x2000).then_some(err)
            }
        }
    };

    let charge_for = |v_launch: f32| -> f32 {
        let delta_v = (v_launch - start_speed.abs()).max(0.0);
        delta_v / site.net_accel.max(0.05)
    };

    // 1. ACT_FREEFALL ballistic transfer (g = 4.0, vy0 = 0.0, drag = 0.85 negative / 0.35 positive).
    if allow_mode(TransferMode::Freefall) && dy <= 40.0 {
        let drag = if site.method.is_negative_builder() { 0.85 } else { 0.35 };
        let l_yaw = launch_yaw_for_motion(to_target_yaw, site.method.is_negative_builder());
        let turn_frames = (l_yaw.wrapping_sub(site.build_yaw).unsigned_abs() as f32 / TURN_RATE_PER_FRAME).ceil();
        if let Some(yerr) = check_target_yaw(l_yaw) {
            for t in air_times(0.0, 4.0, dy.min(0.0)) {
                let v_for_dist = hdist / t + 0.5 * drag * t;
                let v_for_arr = goal.min_speed + drag * t;
                let v_launch = v_for_dist.max(v_for_arr);
                if v_launch <= site.fv_max + 0.5 {
                    let arrival = (v_launch - drag * t).max(0.0);
                    let total = charge_for(v_launch) + turn_frames + t;
                    consider(TransferPlan {
                        mode: TransferMode::Freefall,
                        launch_speed: v_launch,
                        arrival_speed: arrival,
                        launch_yaw: l_yaw,
                        flight_frames: t,
                        total_frames: total,
                        yaw_error: yerr,
                    });
                }
            }
        }
    }

    // 2. ACT_BUTT_SLIDE_AIR transfer (g = 4.0, vy0 = 0.0, drag = 0.35, lands cleanly in slide).
    if allow_mode(TransferMode::ButtSlideAir) && dy <= 40.0 {
        let drag = 0.35;
        let l_yaw = launch_yaw_for_motion(to_target_yaw, false);
        let turn_frames = (l_yaw.wrapping_sub(site.build_yaw).unsigned_abs() as f32 / TURN_RATE_PER_FRAME).ceil();
        if let Some(yerr) = check_target_yaw(l_yaw) {
            for t in air_times(0.0, 4.0, dy.min(0.0)) {
                let v_launch = (hdist / t + 0.5 * drag * t).max(goal.min_speed + drag * t);
                if v_launch <= site.fv_max + 0.5 {
                    let arrival = (v_launch - drag * t).max(0.0);
                    consider(TransferPlan {
                        mode: TransferMode::ButtSlideAir,
                        launch_speed: v_launch,
                        arrival_speed: arrival,
                        launch_yaw: l_yaw,
                        flight_frames: t,
                        total_frames: charge_for(v_launch) + turn_frames + t,
                        yaw_error: yerr,
                    });
                }
            }
        }
    }

    // 3. ACT_CROUCH_SLIDE -> ACT_SLIDE_KICK transfer (uncapped positive fv, g = 2.0, vy0 = 12.0,
    //    plus bounce up to +370.5u!).
    if allow_mode(TransferMode::SlideKick) && dy <= SLIDE_KICK_BOUNCE_MAX_DY {
        let drag = 0.35;
        let l_yaw = to_target_yaw;
        // Reversing negative speed into positive CROUCH_SLIDE costs ~3 frames (Z+C-Up -> B).
        let rev_frames = if site.method.is_negative_builder() { 3.0 } else { 1.0 };
        if let Some(yerr) = check_target_yaw(l_yaw) {
            let mut times = air_times(12.0, 2.0, dy);
            if times.is_empty() && dy > 30.0 && dy <= SLIDE_KICK_BOUNCE_MAX_DY {
                // Bounce-assisted SlideKick: bounce apex at g=2.0 reaches up to +370.5u.
                let vy_bounce = (2.0 * 2.0 * dy).sqrt().min(38.5);
                let bounce_t = (vy_bounce / 2.0).ceil() + 10.0;
                times.push(bounce_t);
            }
            for t in times {
                let v_launch = (hdist / t + 0.5 * drag * t).max(goal.min_speed + drag * t);
                if v_launch <= site.fv_max + 0.5 {
                    let arrival = (v_launch - drag * t).max(0.0);
                    consider(TransferPlan {
                        mode: TransferMode::SlideKick,
                        launch_speed: v_launch,
                        arrival_speed: arrival,
                        launch_yaw: l_yaw,
                        flight_frames: t,
                        total_frames: charge_for(v_launch) + rev_frames + t,
                        yaw_error: yerr,
                    });
                }
            }
        }
    }

    // 4. common_landing_action zero-friction slope carry / hyperspeed ground redirect.
    if allow_mode(TransferMode::SlopeCarry) && dy.abs() <= hdist * 1.25 + 250.0 {
        let negative = site.method.is_negative_builder();
        let l_yaw = launch_yaw_for_motion(to_target_yaw, negative);
        let turn_frames = (l_yaw.wrapping_sub(site.build_yaw).unsigned_abs() as f32 / TURN_RATE_PER_FRAME).ceil();
        let effective_yaw = goal.target_yaw.unwrap_or(l_yaw);
        let extra_turn = (effective_yaw.wrapping_sub(l_yaw).unsigned_abs() as f32 / TURN_RATE_PER_FRAME).ceil();
        // Zero friction on slopes (`apply_landing_accel`), conservative 0.55 u/f average across mixed ground.
        let avg_drag = 0.55;
        let t_est = (hdist / goal.min_speed.max(60.0)).max(1.0);
        let v_launch = (goal.min_speed + avg_drag * (t_est + turn_frames * 0.5)).max(goal.min_speed);
        if v_launch <= site.fv_max + 0.5 {
            let arrival = (v_launch - avg_drag * t_est).max(0.0);
            consider(TransferPlan {
                mode: TransferMode::SlopeCarry,
                launch_speed: v_launch,
                arrival_speed: arrival,
                launch_yaw: l_yaw,
                flight_frames: t_est + turn_frames + extra_turn,
                total_frames: charge_for(v_launch) + t_est + turn_frames + extra_turn,
                yaw_error: 0,
            });
        }
    }

    best
}

/// Analytically scan all floor triangles & adjacent walls to rank all legal speed-building
/// pin sites for `goal` given live `water_level` and `terrain_type`.
pub fn scan_pin_sites(
    floors: &[geo::Tri],
    walls: &[geo::Tri],
    mario: &St,
    water_level: i16,
    terrain_type: u16,
    goal: &SpeedBuildGoal,
) -> Vec<PinSite> {
    let slide_terrain = (terrain_type & 7) == 6;
    let wl = water_level as f32;
    let mut sites = Vec::new();

    for tri in floors {
        if excluded_floor(tri.kind) || tri.n[1] <= 0.05 || tri.n[1] >= 0.9999 {
            continue;
        }
        let steep = tri.n[0].hypot(tri.n[2]);
        if steep < 1e-4 {
            continue;
        }
        // Gravity always accelerates Mario downhill along `[nx, 0, nz] / steep`.
        let release_dir = [tri.n[0] / steep, 0.0, tri.n[2] / steep];
        let down_yaw = yaw_of(release_dir[0], release_dir[2]);
        let up_yaw = down_yaw.wrapping_add(i16::MIN);

        let (fy0, fy1) = wall_y_bounds(tri);
        let in_shallow_water = fy0 <= wl - 40.0 && fy1 >= wl - 120.0 && fy0 < wl;
        let has_dry_portion = fy1 > wl - 120.0;
        let has_above_water = fy1 >= wl;

        let wall_pin = detect_wall_pin(tri, walls, release_dir);
        let (floor_span, _) = triangle_span_along(tri, wall_pin.pin_pos, release_dir);

        let mut push_site = |method: SpeedBuildMethod, signed_dv: f32, build_yaw: i16| {
            let net_accel = signed_dv.abs();
            if net_accel <= 1e-4 {
                return;
            }
            // ACT_BRAKING calls slide_bonk on flat walls (needs convex corner to wall-pin);
            // HyperShell dismounts on wall contact (cannot use wall pins).
            let (uses_wall_pin, uses_corner_pin) = match method {
                SpeedBuildMethod::BrakingHsg(_) => (wall_pin.convex_corner_pin, wall_pin.convex_corner_pin),
                SpeedBuildMethod::HyperShell => (false, false),
                SpeedBuildMethod::HyperCrawl
                | SpeedBuildMethod::HyperWalkBuild
                | SpeedBuildMethod::HyperHoldWalk => (wall_pin.has_wall_pin, wall_pin.convex_corner_pin),
            };
            let fv_max = breakout_ceiling(
                tri.n[1],
                floor_span,
                net_accel,
                uses_wall_pin,
                uses_corner_pin,
                wall_pin.wall_probe_radius,
            );
            if fv_max < 25.0 {
                return;
            }
            let charge_frames = (goal.min_speed / net_accel).min(600.0);
            let mut site = PinSite {
                method,
                pin_pos: wall_pin.pin_pos,
                floor_normal: tri.n,
                floor_type: tri.kind,
                net_accel,
                signed_dv,
                build_yaw,
                release_dir,
                has_wall_pin: uses_wall_pin,
                convex_corner_pin: uses_corner_pin,
                floor_span,
                fv_max,
                charge_frames,
                transfer: None,
                score: 0.0,
            };
            let transfer = evaluate_transfer(&site, goal, mario.forward_vel);
            let approach_frames = frames_for(dist(mario.pos, site.pin_pos)) as f32;
            let mut score = 0.0;
            if let Some(tr) = transfer {
                score += 1000.0 - (approach_frames + tr.total_frames).min(800.0);
            } else if fv_max >= goal.min_speed {
                score += 250.0 - (approach_frames + charge_frames).min(240.0);
            } else {
                score += 50.0 * (fv_max / goal.min_speed.max(1.0));
            }
            if uses_wall_pin {
                score += 80.0;
            }
            if uses_corner_pin {
                score += 40.0;
            }
            score += (net_accel * 25.0).min(120.0);
            site.transfer = transfer;
            site.score = score;
            sites.push(site);
        };

        // 1. BrakingHsg (3-way bypasses)
        for (bypass, net) in all_braking_bypasses(
            tri.kind,
            tri.n,
            slide_terrain,
            in_shallow_water,
            has_dry_portion,
        ) {
            // Braking works both facing downhill (+dv) and facing uphill (-dv at convex corner).
            let yaw = if wall_pin.convex_corner_pin { up_yaw } else { down_yaw };
            let signed = if wall_pin.convex_corner_pin { -net } else { net };
            push_site(SpeedBuildMethod::BrakingHsg(bypass), signed, yaw);
        }

        // 2. HyperCrawl (not holding)
        if !mario.holding {
            if let Some(dv) = crawl_net_dv(tri.kind, tri.n, slide_terrain, in_shallow_water) {
                push_site(SpeedBuildMethod::HyperCrawl, dv, up_yaw);
            }
        }

        // 3. HyperWalkBuild (not holding) & HyperHoldWalk (holding)
        if let Some(dv) = walk_build_net_dv(tri.kind, tri.n, slide_terrain, in_shallow_water) {
            if mario.holding {
                push_site(SpeedBuildMethod::HyperHoldWalk, dv, up_yaw);
            } else {
                push_site(SpeedBuildMethod::HyperWalkBuild, dv, up_yaw);
            }
        }

        // 4. HyperShell (riding shell or any above-water slope when analyzing shell sites)
        if let Some(dv) = shell_net_dv(tri.kind, tri.n, slide_terrain, has_above_water) {
            if matches!(mario.action, ACT_RIDING_SHELL_GROUND) || !wall_pin.has_wall_pin {
                push_site(SpeedBuildMethod::HyperShell, dv, up_yaw);
            }
        }
    }

    sites.sort_by(|a, b| b.score.total_cmp(&a.score));
    // Deduplicate sites on the same pin position + method.
    let mut deduped: Vec<PinSite> = Vec::with_capacity(MAX_SITES);
    for s in sites {
        if !deduped
            .iter()
            .any(|d| d.method == s.method && dist(d.pin_pos, s.pin_pos) < 80.0)
        {
            deduped.push(s);
            if deduped.len() == MAX_SITES {
                break;
            }
        }
    }
    deduped
}

/// Deterministic noise-free open-loop input sequence for charging at `site` and releasing
/// into `site.transfer` (using exact N64 stick lattice quantization via `exact_stick_for_yaw`).
pub fn deterministic_seed_for_site(s: &St, site: &PinSite, goal: &SpeedBuildGoal) -> Vec<GamePad> {
    seed_with_buttons(s, site, goal, Default::default())
}

fn seed_with_buttons(s: &St, site: &PinSite, goal: &SpeedBuildGoal, buttons: obrrt_core::ButtonConstraints) -> Vec<GamePad> {
    let target_spd = site
        .transfer
        .map_or(goal.min_speed, |t| t.launch_speed)
        .min(site.fv_max);
    let rem_spd = (target_spd - s.forward_vel.abs()).max(0.0);
    let charge_n = (rem_spd / site.net_accel.max(0.1)).ceil().clamp(1.0, 180.0) as usize;

    let (ux, uy, _) = solver::exact_stick_for_yaw(site.build_yaw, s.cam_yaw, 32.0);
    let mut pads = Vec::with_capacity(charge_n + 24);

    match site.method {
        SpeedBuildMethod::BrakingHsg(BrakingBypass::CUp) => {
            if s.action == ACT_CROUCH_SLIDE {
                pads.push(GamePad::new(Z_TRIG | U_CBUTTONS, 0, 0));
            }
            for _ in 0..charge_n {
                pads.push(GamePad::new(U_CBUTTONS, 0, 0));
            }
        }
        SpeedBuildMethod::BrakingHsg(BrakingBypass::ShallowWater | BrakingBypass::SubSlipNeutral) => {
            // Button-free neutral stick braking!
            for _ in 0..charge_n {
                pads.push(GamePad::new(0, 0, 0));
            }
        }
        SpeedBuildMethod::HyperCrawl => {
            for _ in 0..charge_n {
                pads.push(GamePad::new(Z_TRIG, ux, uy));
            }
        }
        SpeedBuildMethod::HyperWalkBuild
        | SpeedBuildMethod::HyperHoldWalk
        | SpeedBuildMethod::HyperShell => {
            for _ in 0..charge_n {
                pads.push(GamePad::new(0, ux, uy));
            }
        }
    }

    // Deterministic release/redirect suffix.
    if let Some(tr) = site.transfer {
        let (rx, ry, _) = solver::exact_stick_for_yaw(tr.launch_yaw, s.cam_yaw, 32.0);
        match tr.mode {
            TransferMode::SlideKick => {
                if site.method.is_negative_builder() {
                    pads.push(GamePad::new(Z_TRIG | U_CBUTTONS, rx, ry));
                }
                pads.push(GamePad::new(B_BUTTON, rx, ry));
                for _ in 0..(tr.flight_frames.round() as usize).clamp(1, 40) {
                    pads.push(GamePad::new(0, rx, ry));
                }
            }
            TransferMode::Freefall | TransferMode::ButtSlideAir => {
                // Air backward stick reduces drag from 2.35 to 0.85 u/f.
                let air_yaw = if site.method.is_negative_builder() {
                    tr.launch_yaw.wrapping_add(i16::MIN)
                } else {
                    tr.launch_yaw
                };
                let (ax, ay, _) = solver::exact_stick_for_yaw(air_yaw, s.cam_yaw, 32.0);
                for _ in 0..(tr.flight_frames.round() as usize).clamp(1, 60) {
                    pads.push(GamePad::new(0, ax, ay));
                }
            }
            TransferMode::SlopeCarry => {
                for _ in 0..(tr.flight_frames.round() as usize).clamp(1, 48) {
                    pads.push(GamePad::new(0, rx, ry));
                }
            }
        }
    } else if matches!(site.method, SpeedBuildMethod::BrakingHsg(_)) {
        // A jump release is impossible in 0xA. Carry the launch heading into
        // a B dive, or use a pure stick redirect if B is forbidden too.
        if buttons.forbid & A_BUTTON != 0 {
            let (x, y) = crate::moves::camera_stick(s, goal.target_pos);
            pads.push(GamePad::new(B_BUTTON, x, y));
        } else {
            pads.push(GamePad::new(A_BUTTON | B_BUTTON, 0, 0));
        }
    }

    for pad in &mut pads { *pad = buttons.apply(*pad); }
    pads
}

/// Live `Inverse::SpeedBuild` bound directive objective.
pub struct InverseSpeedBuild {
    edge: Option<super::edge::EdgeRun>,
    zone: (u16, u8),
    shapes: Vec<Volume>,
    goal: SpeedBuildGoal,
    sites: Vec<PinSite>,
    weight: f64,
    label: String,
}

impl InverseSpeedBuild {
    pub fn sites(&self) -> &[PinSite] {
        &self.sites
    }

    fn nearest(&self, s: &St) -> Point {
        self.shapes
            .iter()
            .map(|v| v.project(s.pos))
            .min_by(|a, b| dist(*a, s.pos).total_cmp(&dist(*b, s.pos)))
            .unwrap_or(self.goal.target_pos)
    }

    fn goal_met(&self, s: &St) -> bool {
        if s.zone() != self.zone || !s.alive() {
            return false;
        }
        let proj = self.nearest(s);
        if dist(s.pos, proj) > 0.001 {
            return false;
        }
        if s.forward_vel.abs() < self.goal.min_speed {
            return false;
        }
        if let Some(want_yaw) = self.goal.target_yaw {
            if s.yaw.wrapping_sub(want_yaw).unsigned_abs() > 0x1800 {
                return false;
            }
        }
        if let Some(want_act) = self.goal.required_action {
            if s.action != want_act {
                return false;
            }
        }
        true
    }
}

impl Objective for InverseSpeedBuild {
    fn kind(&self) -> &'static str {
        BoundKind::SpeedBuild.name()
    }

    fn key(&self) -> String {
        format!(
            "Inverse::SpeedBuild {:?} {} spd={}",
            self.zone, self.label, self.goal.min_speed as i32
        )
    }

    fn obj_weight(&self, _: &St) -> f64 {
        self.weight
    }

    fn dense_keep(&self) -> DenseKeep {
        DenseKeep::Every { n: 2, air: true }
    }

    fn precision(&self) -> Precision {
        Precision::Precise
    }

    fn ga_budget(&self) -> Option<GaBudget> {
        Some(GaBudget {
            population: 32,
            generations: 8,
            horizon: 240,
        })
    }

    fn base_criteria(&self, s: &St) -> bool {
        s.zone() == self.zone
            && s.alive()
            && s.controllable()
            && s.action & ACT_FLAG_SWIMMING == 0
            && (self.edge.is_some() || !self.sites.is_empty() || s.forward_vel.abs() >= self.goal.min_speed
                || s.action_has(obrrt_core::layout::ACT_FLAG_RIDING_SHELL))
    }

    fn steer_target(&self, s: &St) -> Option<Point> {
        if s.forward_vel.abs() < self.goal.min_speed {
            if let Some(best) = self.sites.first() {
                if dist(s.pos, best.pin_pos) > 120.0 {
                    return Some(best.pin_pos);
                }
            }
        }
        Some(self.nearest(s))
    }

    fn eta(&self, s: &St, _start: &St, _mem: &mut Mem) -> Eta {
        if s.zone() != self.zone || !s.alive() || s.action & ACT_FLAG_SWIMMING != 0 {
            return Eta::Lost;
        }
        if self.goal_met(s) {
            return Eta::Done;
        }
        let proj = self.nearest(s);
        let d_target = dist(s.pos, proj);
        let spd = s.forward_vel.abs();
        let yaw_pen = self
            .goal
            .target_yaw
            .map_or(0.0, |y| (s.yaw.wrapping_sub(y).unsigned_abs() as f64) / 8192.0);
        let act_pen = self
            .goal
            .required_action
            .map_or(0.0, |a| if s.action == a { 0.0 } else { 3.0 });

        if spd >= self.goal.min_speed {
            let move_frames = (d_target / spd.max(48.0)) as f64;
            return Eta::Frames(move_frames + yaw_pen + act_pen + 0.05);
        }

        if let Some(best) = self.sites.first() {
            let d_pin = dist(s.pos, best.pin_pos);
            let approach = if d_pin <= 120.0 {
                0.0
            } else {
                frames_for(d_pin - 120.0)
            };
            let rem_spd = (self.goal.min_speed - spd).max(0.0);
            let charge = (rem_spd / best.net_accel.max(0.1)) as f64;
            let transfer = best
                .transfer
                .map_or(frames_for(d_target), |t| t.flight_frames as f64);
            Eta::Frames(approach + charge + transfer + yaw_pen + act_pen + 1.0)
        } else {
            Eta::Frames(frames_for(d_target) + (self.goal.min_speed - spd) as f64 + 1.0)
        }
    }

    fn gen0_seeds(&self, s: &St) -> Vec<Vec<GamePad>> {
        self.gen0_seeds_with_buttons(s, Default::default())
    }

    fn gen0_seeds_with_buttons(&self, s: &St, buttons: obrrt_core::ButtonConstraints) -> Vec<Vec<GamePad>> {
        // Shell riders steer continuously. Crouching to charge a pin
        // would dismount, and an already fast rider may have no pin at all.
        if buttons.forbid & A_BUTTON != 0 && s.action_has(obrrt_core::layout::ACT_FLAG_RIDING_SHELL) {
            let target = self.nearest(s);
            let (x, y) = super::edge::shell_stick(s, target);
            let n = (s.hdist(target) / s.forward_vel.abs().max(1.)).ceil().clamp(1., 60.) as usize;
            return vec![vec![buttons.apply(GamePad::new(0, x, y)); n]];
        }
        let mut seeds = Vec::new();
        for site in self.sites.iter().take(4) {
            if dist(s.pos, site.pin_pos) <= 220.0 || s.forward_vel.abs() >= 20.0 {
                let pads = seed_with_buttons(s, site, &self.goal, buttons);
                if !pads.is_empty() && !seeds.contains(&pads) {
                    seeds.push(pads);
                }
            }
        }
        seeds
    }

    fn gen0_policies_with_buttons(
        &self, s: &St, buttons: obrrt_core::ButtonConstraints,
    ) -> Vec<(usize, PadPolicy)> {
        let mut plans = Vec::new();
        if (buttons.forbid & A_BUTTON != 0 || self.sites.is_empty())
            && let Some(edge) = self.edge
            && let Some(policy) = edge.policy(self.goal.target_pos, buttons)
        {
            plans.push((120, policy));
        }
        plans.extend(self.gen0_policies(s).into_iter().map(|(n, policy)| {
            (n, PadPolicy::new(move |states, pads| buttons.apply(policy.pad(states, pads))))
        }));
        plans
    }

    fn gen0_policies(&self, s: &St) -> Vec<(usize, PadPolicy)> {
        if s.action_has(obrrt_core::layout::ACT_FLAG_RIDING_SHELL) {
            let target = self.goal.target_pos;
            return vec![(60, PadPolicy::new(move |states, _| {
                let (x, y) = super::edge::shell_stick(states.last().unwrap(), target);
                GamePad::new(0, x, y)
            }))];
        }
        let mut policies = Vec::new();
        let goal = self.goal.clone();
        for site in self.sites.iter().take(3).cloned() {
            let limit = site
                .transfer
                .map_or(180, |t| (t.total_frames.ceil() as usize + 60).clamp(40, 240));
            let g = goal.clone();
            policies.push((
                limit,
                PadPolicy::new(move |traj, _inputs| {
                    let st = traj.last().unwrap();
                    let need_spd = site.transfer.map_or(g.min_speed, |t| t.launch_speed).min(site.fv_max);
                    // Phase 3: speed ready -> steer transfer to target_pos!
                    if st.forward_vel.abs() >= need_spd {
                        let [dx, _, dz] = sub(g.target_pos, st.pos);
                        let to_tgt = yaw_of(dx, dz);
                        let steer_yaw = if st.forward_vel < 0.0 && st.action & obrrt_core::layout::ACT_FLAG_AIR == 0 {
                            to_tgt.wrapping_add(i16::MIN)
                        } else {
                            to_tgt
                        };
                        let (sx, sy, _) = solver::exact_stick_for_yaw(steer_yaw, st.cam_yaw, 32.0);
                        let btn = match site.transfer.map(|t| t.mode) {
                            Some(TransferMode::SlideKick) if st.action == ACT_CROUCH_SLIDE && st.forward_vel >= 10.0 => B_BUTTON,
                            _ => 0,
                        };
                        return GamePad::new(btn, sx, sy);
                    }
                    // Phase 1: approach pin_pos if not yet there.
                    if dist(st.pos, site.pin_pos) > 120.0 {
                        let [dx, _, dz] = sub(site.pin_pos, st.pos);
                        let (sx, sy, _) = solver::exact_stick_for_yaw(yaw_of(dx, dz), st.cam_yaw, 32.0);
                        return GamePad::new(0, sx, sy);
                    }
                    // Phase 2: charge speed at pin_pos using exact method!
                    let (ux, uy, _) = solver::exact_stick_for_yaw(site.build_yaw, st.cam_yaw, 32.0);
                    match site.method {
                        SpeedBuildMethod::BrakingHsg(BrakingBypass::CUp) => GamePad::new(U_CBUTTONS, 0, 0),
                        SpeedBuildMethod::BrakingHsg(BrakingBypass::ShallowWater | BrakingBypass::SubSlipNeutral) => {
                            if st.action == ACT_BRAKING {
                                GamePad::new(0, 0, 0)
                            } else {
                                let (bx, by, _) = solver::exact_stick_for_yaw(st.yaw.wrapping_add(i16::MIN), st.cam_yaw, 32.0);
                                GamePad::new(0, bx, by)
                            }
                        }
                        SpeedBuildMethod::HyperCrawl => GamePad::new(Z_TRIG, ux, uy),
                        SpeedBuildMethod::HyperWalkBuild
                        | SpeedBuildMethod::HyperHoldWalk
                        | SpeedBuildMethod::HyperShell => GamePad::new(0, ux, uy),
                    }
                }),
            ));
        }
        policies
    }
}

/// Read `gCurrentArea->terrainType` (`u16` at offset `0x02` of `struct Area`).
fn read_terrain_type(st: &St, mem: &[u8]) -> u16 {
    let area = super::resolve::pointer(mem, obrrt_core::layout::addrs().gCurrentArea as usize);
    area.and_then(|a| mem.get(a + 2..a + 4))
        .map(|b| u16::from_le_bytes([b[0], b[1]]))
        .unwrap_or_else(|| if crate::moves::slide::slide_zone(st.zone()) { 6 } else { 0 })
}

/// Bind an `Inverse::SpeedBuild` directive against live memory and collision geometry.
pub(super) fn bind(
    st: &St,
    mem: &[u8],
    binding: &BoundDirective,
    guide: Option<Volume>,
    _coin_star_only: bool,
) -> Option<Box<dyn Objective>> {
    geo::want_static_floors();
    geo::observe_floors(mem, st);
    let shapes: Vec<Volume> = match &binding.target {
        obrrt_core::target::TargetVolume::GuideTransition { .. } => vec![guide?],
        other => {
            if let Some(v) = other.explicit() {
                vec![v]
            } else {
                // Fall back to resolving dynamic targets (ActiveStar, Warp, NearestDoor, etc.)
                // via the nearest matching object center as a small box volume.
                let pt = match other {
                    obrrt_core::target::TargetVolume::ActiveStar => st
                        .objects()
                        .iter()
                        .filter(|o| {
                            o.intangible_timer == 0
                                && o.interact_type & obrrt_core::layout::INTERACT_STAR_OR_KEY != 0
                        })
                        .min_by(|a, b| dist(a.pos, st.pos).total_cmp(&dist(b.pos, st.pos)))
                        .map(|o| o.pos)?,
                    obrrt_core::target::TargetVolume::NearestDoor => st
                        .objects()
                        .iter()
                        .filter(|o| {
                            o.intangible_timer == 0
                                && o.interact_type
                                    & (obrrt_core::layout::INTERACT_DOOR
                                        | obrrt_core::layout::INTERACT_WARP_DOOR)
                                    != 0
                        })
                        .min_by(|a, b| dist(a.pos, st.pos).total_cmp(&dist(b.pos, st.pos)))
                        .map(|o| o.pos)?,
                    _ => return None,
                };
                vec![Volume::cuboid(pt, [60.0, 80.0, 60.0])]
            }
        }
    };
    if shapes.is_empty() {
        return None;
    }
    let collision = Collision::from_memory(st, mem);
    let terrain_type = read_terrain_type(st, mem);
    let target_pos = shapes
        .iter()
        .map(Volume::center)
        .min_by(|a, b| dist(*a, st.pos).total_cmp(&dist(*b, st.pos)))?;
    let goal = SpeedBuildGoal {
        target_pos,
        min_speed: binding.min_speed.unwrap_or(DEFAULT_MIN_SPEED),
        target_yaw: binding.target_yaw,
        required_action: binding.required_action,
    };
    let sites = scan_pin_sites(
        &collision.floors,
        &collision.walls,
        st,
        st.water_level,
        terrain_type,
        &goal,
    );
    let edge = (goal.min_speed <= 48.).then(|| {
        super::edge::EdgeRun::detect(st, target_pos, &collision.floors)
    }).flatten();
    if edge.is_none() && sites.is_empty() && st.forward_vel.abs() < goal.min_speed
        && !st.action_has(obrrt_core::layout::ACT_FLAG_RIDING_SHELL)
    {
        return None;
    }
    Some(Box::new(InverseSpeedBuild {
        edge,
        zone: st.zone(),
        shapes,
        goal,
        sites,
        weight: binding.weight,
        label: format!("{:?}", binding.target),
    }))
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::extra::tech::testkit::{ACT_WALKING, st};
    use obrrt_core::layout::{LEVEL_PSS, LEVEL_WF};

    fn tri(v: [[f32; 3]; 3], n: [f32; 3], kind: i16) -> geo::Tri {
        geo::Tri { v, n, kind, room: 0 }
    }

    #[test]
    fn no_a_shell_steers_to_ramp_without_a_pin_or_dismount() {
        let mut s = st(LEVEL_WF, 1, [0.; 3], 0x2081_0446);
        s.forward_vel = 40.;
        let target = [400., 100., 0.];
        let obj = InverseSpeedBuild {
            edge: None,
            zone: s.zone(), shapes: vec![Volume::cuboid(target, [1.; 3])],
            goal: SpeedBuildGoal { target_pos: target, min_speed: 32., target_yaw: None, required_action: None },
            sites: vec![], weight: 1., label: "ramp".into(),
        };
        let mask = obrrt_core::ButtonConstraints::new(A_BUTTON, 0).unwrap();
        let start = s.clone();
        let (_, policy) = obj.gen0_policies_with_buttons(&s, mask).pop().unwrap();
        s.forward_vel = -20.;
        assert!(obj.base_criteria(&s));
        let reverse = policy.pad(std::slice::from_ref(&s), &[]);
        assert!(reverse.stick_x < 0 && reverse.button == 0);
        assert_eq!(reverse, obj.gen0_seeds_with_buttons(&s, mask)[0][0]);
        s.forward_vel = 40.;
        for seed in &obj.gen0_seeds_with_buttons(&s, mask)[0] {
            let p = policy.pad(std::slice::from_ref(&s), &[]);
            assert_eq!(p, *seed);
            assert!(p.stick_x > 0 && p.button == 0);
            s.pos[0] += 40.;
            s.pos[1] += 10.;
        }
        assert!(matches!(obj.eta(&s, &start, &mut Mem::default()), Eta::Done));
    }

    #[test]
    fn breakout_ceiling_reproduces_pss_arch3_west_and_flat_wall_limits() {
        // PSS Arch3-W convex corner: ny = 0.70355 (~45.29 deg), lowerWall r=24 -> 4 * 48 / 0.70355 = 272.90!
        let ceiling = breakout_ceiling(0.70355, 300.0, 3.36, true, true, 24.0);
        assert!(
            (ceiling - 272.90).abs() < 0.15,
            "expected PSS Arch3-W ceiling ~272.90, got {ceiling}"
        );

        // Flat upperWall pin (r=50 -> diameter 100) on WF ny=0.8289: 4 * 100 / 0.8289 = 482.57
        let wall_cap = breakout_ceiling(0.8289, 250.0, 0.4104, true, false, 50.0);
        assert!((wall_cap - 400.0 / 0.8289).abs() < 0.1);

        // Unpinned narrow floor triangle (width 40u, ny=0.8): bounded by both qstep and ramp length.
        let open_cap = breakout_ceiling(0.8, 40.0, 2.0, false, false, 0.0);
        assert!(open_cap < 200.0 && open_cap > 10.0);
    }

    #[test]
    fn scan_pin_sites_ranks_wf_shallow_water_wall_pin_and_pss_convex_corner() {
        // Scene 1: WF shallow-water SURFACE_SLIPPERY (0x14) ramp (ny=0.8289) into a blocking wall!
        let ny = 0.8289f32;
        let nz = (1.0 - ny * ny).sqrt();
        let floor = tri(
            [[0.0, 500.0, 0.0], [200.0, 500.0, 0.0], [100.0, 365.0, 200.0]],
            [0.0, ny, nz],
            0x14,
        );
        // Blocking wall at z = 200 facing -Z (opposing downhill +Z!).
        let wall = tri(
            [[-50.0, 300.0, 200.0], [250.0, 300.0, 200.0], [100.0, 600.0, 200.0]],
            [0.0, 0.0, -1.0],
            0,
        );
        let mut mario = st(LEVEL_WF, 1, [100.0, 440.0, 140.0], ACT_WALKING);
        mario.water_level = 500; // shallow water covers y in [380, 460]
        let goal = SpeedBuildGoal {
            target_pos: [100.0, 380.0, 1200.0],
            min_speed: 150.0,
            target_yaw: None,
            required_action: None,
        };
        let sites = scan_pin_sites(&[floor], &[wall], &mario, 500, 0, &goal);
        assert!(!sites.is_empty(), "expected WF shallow-water pin sites");
        let crawl = sites
            .iter()
            .find(|s| s.method == SpeedBuildMethod::HyperCrawl)
            .expect("expected HyperCrawl pin site");
        assert!(crawl.has_wall_pin);
        assert!((crawl.signed_dv - (-0.41037)).abs() < 0.002);
        assert!(crawl.fv_max >= 400.0);
        assert!(crawl.transfer.is_some(), "expected feasible transfer to target");

        // Verify deterministic noise-free gen0_seeds (identical across repeated calls!)
        let seed_a = deterministic_seed_for_site(&mario, crawl, &goal);
        let seed_b = deterministic_seed_for_site(&mario, crawl, &goal);
        assert_eq!(seed_a, seed_b);
        assert!(!seed_a.is_empty());
        assert_eq!(seed_a[0].button, Z_TRIG);

        // Scene 2: PSS convex 90-degree outside corner (TERRAIN_SLIDE = 6) -> BrakingHsg(CUp) + Freefall!
        let pss_ny = 0.70355f32;
        let pss_nz = (1.0 - pss_ny * pss_ny).sqrt();
        let pss_floor = tri(
            [[-200.0, 600.0, -200.0], [200.0, 600.0, -200.0], [0.0, 200.0, 200.0]],
            [0.0, pss_ny, pss_nz],
            0x00,
        );
        // Two walls meeting at a 90-degree convex outside corner at (0, *, 180) with normals opposing +Z.
        let s2 = std::f32::consts::FRAC_1_SQRT_2;
        let w1 = tri(
            [[-150.0, 100.0, 30.0], [0.0, 100.0, 180.0], [0.0, 650.0, 180.0]],
            [-s2, 0.0, -s2],
            0,
        );
        let w2 = tri(
            [[0.0, 100.0, 180.0], [150.0, 100.0, 30.0], [0.0, 650.0, 180.0]],
            [s2, 0.0, -s2],
            0,
        );
        let pss_mario = st(LEVEL_PSS, 1, [0.0, 350.0, 120.0], ACT_BRAKING);
        let pss_goal = SpeedBuildGoal {
            target_pos: [0.0, -400.0, 2200.0],
            min_speed: 180.0,
            target_yaw: None,
            required_action: Some(ACT_FREEFALL),
        };
        let pss_sites = scan_pin_sites(&[pss_floor], &[w1, w2], &pss_mario, -11000, 6, &pss_goal);
        let brk = pss_sites
            .iter()
            .find(|s| s.method == SpeedBuildMethod::BrakingHsg(BrakingBypass::CUp))
            .expect("expected BrakingHsg(CUp) convex corner site");
        assert!(brk.convex_corner_pin, "expected convex 90-deg corner pin");
        assert!((brk.fv_max - 272.90).abs() < 0.2, "got fv_max={}", brk.fv_max);
        let tr = brk.transfer.expect("expected feasible ACT_FREEFALL transfer");
        assert_eq!(tr.mode, TransferMode::Freefall);
        assert!(tr.launch_speed <= brk.fv_max + 0.5);
    }

    #[test]
    fn slidekick_bounce_and_objective_eta_completion() {
        let sin40 = 40.0f32.to_radians().sin();
        let cos40 = 40.0f32.to_radians().cos();
        let floor = tri(
            [[-200.0, 300.0, -200.0], [200.0, 300.0, -200.0], [0.0, 0.0, 200.0]],
            [0.0, cos40, sin40],
            0x13,
        );
        let s2 = std::f32::consts::FRAC_1_SQRT_2;
        let w1 = tri(
            [[-150.0, -50.0, 30.0], [0.0, -50.0, 180.0], [0.0, 450.0, 180.0]],
            [-s2, 0.0, -s2],
            0,
        );
        let w2 = tri(
            [[0.0, -50.0, 180.0], [150.0, -50.0, 30.0], [0.0, 450.0, 180.0]],
            [s2, 0.0, -s2],
            0,
        );
        let mario = st(LEVEL_WF, 1, [0.0, 100.0, 120.0], ACT_CROUCH_SLIDE);
        // Target +260u higher than pin -> reachable via SlideKick (+370.5u bounce)!
        let target = [0.0, 350.0, 1100.0];
        let goal = SpeedBuildGoal {
            target_pos: target,
            min_speed: 120.0,
            target_yaw: None,
            required_action: Some(ACT_SLIDE_KICK),
        };
        let sites = scan_pin_sites(&[floor], &[w1, w2], &mario, -11000, 0, &goal);
        assert!(!sites.is_empty());
        assert!(
            sites
                .iter()
                .any(|s| s.transfer.is_some_and(|t| t.mode == TransferMode::SlideKick)),
            "expected feasible SlideKick bounce transfer to +260u target"
        );

        let obj = InverseSpeedBuild {
            edge: None,
            zone: mario.zone(),
            shapes: vec![Volume::cuboid(target, [80.0, 80.0, 80.0])],
            goal,
            sites,
            weight: 6.0,
            label: "slidekick_test".into(),
        };
        assert_eq!(obj.kind(), "Inverse::SpeedBuild");
        assert!(obj.base_criteria(&mario));
        assert!(!obj.gen0_seeds(&mario).is_empty());
        assert!(!obj.gen0_policies(&mario).is_empty());

        let e0 = obj.eta(&mario, &mario, &mut Mem::default());
        assert!(matches!(e0, Eta::Frames(_)));

        let mut fast = mario.clone();
        fast.forward_vel = 135.0;
        fast.pos = [0.0, 200.0, 600.0];
        fast.action = ACT_SLIDE_KICK;
        let e1 = obj.eta(&fast, &mario, &mut Mem::default());
        assert!(e1.frames() < e0.frames(), "ETA must decrease: {e0:?} -> {e1:?}");

        let mut done = fast.clone();
        done.pos = target;
        assert_eq!(obj.eta(&done, &mario, &mut Mem::default()), Eta::Done);
    }
}
