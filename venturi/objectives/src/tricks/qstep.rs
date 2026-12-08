//! Free-form quarter-step BLJ initiation, ballistic first-long-jump landing
//! prediction, smooth cliff-free clip ETA, and reactive zero-stop BLJ overlay.

use obrrt_core::buttons::{A_BUTTON, Z_TRIG};
use obrrt_core::geo::{Tri, floor_below};
use obrrt_core::layout::{ACT_FLAG_AIR, ACT_FLAG_MOVING};
use obrrt_core::{GamePad, PadOverlay, St, frames_for};

use crate::extra::tech::blj::{
    ACT_CROUCH_SLIDE, ACT_LONG_JUMP, ACT_LONG_JUMP_LAND, long_jumping,
};
use crate::extra::tech::{freesetup, pausebuf};

const ACT_WALKING: u32 = 0x0400_0440;
/// Backwards speed above which flat ground also grows a BLJ chain.
const FLAT_GROWS: f32 = 53.0;
/// Maximum frames simulated by the first-long-jump ballistic predictor.
const MAX_LJ_SIM_FRAMES: u8 = 32;

/// Predicted landing of Mario's first long jump (with stick held back).
#[derive(Debug, Clone, Copy, PartialEq)]
pub struct FirstLjPred {
    /// Frames until touchdown (`0..=32`).
    pub air_frames: u8,
    /// Predicted touchdown position `[x, y, z]`.
    pub land_pos: [f32; 3],
    /// Predicted `forwardVel` at touchdown.
    pub land_fv: f32,
    /// Whether static floor geometry rises behind Mario at the landing point
    /// (stairs, riser, or uphill slope suitable for immediate BLJ chaining).
    pub rising_behind: bool,
}

fn yaw_err(a: i32, b: i32) -> u16 {
    ((a - b) as i16).unsigned_abs()
}

fn yaw_to(a: [f32; 3], b: [f32; 3]) -> i32 {
    ((b[0] - a[0]).atan2(b[2] - a[2]) * 32768.0 / std::f32::consts::PI) as i32
}

fn stick_tilt(s: &St, yaw: i32, tilt: f32) -> (i8, i8) {
    let rel = (yaw - s.cam_yaw as i32) as f32 * std::f32::consts::TAU / 65536.0;
    let t = (tilt - 6.0).max(0.0);
    let raw = |v: f32| {
        if v.abs() < 0.5 {
            0
        } else {
            (v + 6.0 * v.signum()).round().clamp(-127.0, 127.0) as i8
        }
    };
    (raw(t * rel.sin()), raw(-t * rel.cos()))
}

fn stick_along(s: &St, yaw: i32) -> (i8, i8) {
    stick_tilt(s, yaw, 127.0)
}

/// Checks whether the static floors rise behind `(px, py, pz)` along the
/// backwards direction `(-sin_y, -cos_y)`.
fn check_rising_behind(floors: &[Tri], px: f32, py: f32, pz: f32, sin_y: f32, cos_y: f32) -> bool {
    if floors.is_empty() {
        return false;
    }
    [16.0f32, 32.0, 48.0].iter().any(|&r| {
        floor_below(floors, px - r * sin_y, pz - r * cos_y, py + 100.0)
            .is_some_and(|h1| h1 >= py + 6.0)
    })
}

/// 32-frame 4-quarter-step ballistic simulation of an `ACT_LONG_JUMP` with full
/// stick held back (`update_air_without_turn` + `perform_air_step`), starting
/// from arbitrary `(pos, vy0, yaw, fv0)` with `fallback_floor_y` used only when
/// `floors` is empty.
pub fn predict_lj_from_state(
    pos: [f32; 3],
    vy0: f32,
    yaw: i32,
    fv0: f32,
    floors: &[Tri],
    fallback_floor_y: f32,
) -> FirstLjPred {
    let rad = yaw as f32 * std::f32::consts::TAU / 65536.0;
    let (sin_y, cos_y) = (rad.sin(), rad.cos());
    let (mut px, mut py, mut pz) = (pos[0], pos[1], pos[2]);
    let mut vy = vy0;
    let mut fv = fv0;

    for frame in 1..=MAX_LJ_SIM_FRAMES {
        // SM64 update_air_without_turn (ACT_LONG_JUMP, full stick held back):
        // drag threshold is +48 and -16; stick acceleration along -facing is -1.5/f.
        if fv > 48.0 {
            fv -= 1.0;
        } else if fv < -16.0 {
            fv += 2.0;
        }
        fv -= 1.5;

        let vx = fv * sin_y;
        let vz = fv * cos_y;

        // SM64 perform_air_step: 4 quarter-steps per frame.
        for _ in 0..4 {
            px += vx * 0.25;
            py += vy * 0.25;
            pz += vz * 0.25;
            let fy = if floors.is_empty() {
                Some(fallback_floor_y)
            } else {
                floor_below(floors, px, pz, py + 78.0)
            };
            if let Some(fy) = fy {
                if py <= fy {
                    py = fy;
                    let rising_behind = check_rising_behind(floors, px, py, pz, sin_y, cos_y);
                    return FirstLjPred {
                        air_frames: frame,
                        land_pos: [px, py, pz],
                        land_fv: fv,
                        rising_behind,
                    };
                }
            }
        }
        // ACT_LONG_JUMP uses half gravity (-2.0 u/f^2, terminal velocity -75).
        vy = (vy - 2.0).max(-75.0);
    }

    let rising_behind = check_rising_behind(floors, px, py, pz, sin_y, cos_y);
    FirstLjPred {
        air_frames: MAX_LJ_SIM_FRAMES,
        land_pos: [px, py, pz],
        land_fv: fv,
        rising_behind,
    }
}

/// 32-frame 4-quarter-step ballistic simulation of a freshly launched first
/// long jump (`vy0 = 30.0`, stick held back) using `obrrt_core::geo::floor_below`.
pub fn predict_first_lj_landing(
    pos: [f32; 3],
    yaw: i32,
    fv0: f32,
    floors: &[Tri],
) -> FirstLjPred {
    predict_lj_from_state(pos, 30.0, yaw, fv0, floors, pos[1])
}

/// Smooth, cliff-free quarter-step BLJ clip/flight ETA:
/// projects backwards speed onto `target_yaw`, counts exact `×1.498` BLJ pumps
/// (2 frames/pump) needed to reach `v_clip`, and smoothly blends axis travel,
/// lateral lane error, and yaw alignment with zero hard threshold cliffs.
pub fn qstep_clip_eta(
    rem_axis: f32,
    lateral_err: f32,
    yaw: i32,
    target_yaw: i32,
    fvel: f32,
    v_clip: f32,
) -> f64 {
    let err = yaw_err(yaw, target_yaw) as f64;
    let cos_align = (err * std::f64::consts::TAU / 65536.0).cos().max(0.20);
    let v_target = v_clip.max(16.0) as f64;

    // Continuous across fvel = -16.0: above -16 we pay 1/1.5 frames per unit
    // to reverse to -16, then exact ×1.498 pumps from 16*cos_align to v_clip.
    let (pre_rev, v_perp) = if fvel <= -16.0 {
        (0.0, (-fvel as f64 * cos_align).max(1.0))
    } else {
        (((fvel + 16.0) as f64) / 1.5, (16.0 * cos_align).max(1.0))
    };

    let pumps = if v_perp >= v_target {
        0.0
    } else {
        (v_target / v_perp).ln() / 1.498f64.ln()
    };

    let travel = rem_axis.max(0.0) as f64 / v_perp.max(v_target);
    let lat_pen = lateral_err.abs() as f64 / 40.0;
    let yaw_pen = err / 900.0;

    pre_rev + 2.0 * pumps + travel + lat_pen + yaw_pen
}

/// Distance from `p` to the axis-aligned box `[min, max]` (0 when inside).
pub fn aabb_dist(p: [f32; 3], min: [f32; 3], max: [f32; 3]) -> f32 {
    let dx = (min[0] - p[0]).max(0.0).max(p[0] - max[0]);
    let dy = (min[1] - p[1]).max(0.0).max(p[1] - max[1]);
    let dz = (min[2] - p[2]).max(0.0).max(p[2] - max[2]);
    (dx * dx + dy * dy + dz * dz).sqrt()
}

/// Clamps `p` into `[min, max]`.
pub fn aabb_clamp(p: [f32; 3], min: [f32; 3], max: [f32; 3]) -> [f32; 3] {
    [
        p[0].clamp(min[0], max[0]),
        p[1].clamp(min[1], max[1]),
        p[2].clamp(min[2], max[2]),
    ]
}

/// Whether `p` lies inside `[min, max]`.
pub fn in_aabb(p: [f32; 3], min: [f32; 3], max: [f32; 3]) -> bool {
    (min[0]..=max[0]).contains(&p[0])
        && (min[1]..=max[1]).contains(&p[1])
        && (min[2]..=max[2]).contains(&p[2])
}

/// Center of `[min, max]`.
pub fn aabb_center(min: [f32; 3], max: [f32; 3]) -> [f32; 3] {
    [
        0.5 * (min[0] + max[0]),
        0.5 * (min[1] + max[1]),
        0.5 * (min[2] + max[2]),
    ]
}

/// Smooth continuous version of `freesetup::speed_frames` (exact fractional
/// interpolation on the final acceleration step so ETA drops smoothly for any
/// small speed gain).
pub fn speed_frames_smooth(v0: f32, need: f32) -> f64 {
    let need = need.min(freesetup::RUN - 0.1);
    let mut v = v0.clamp(0.0, freesetup::RUN);
    if v >= need {
        return 0.0;
    }
    let mut k = 0.0f64;
    while v < need && k < 200.0 {
        let dv = (1.1 - v / 43.0).max(0.05);
        if v + dv >= need {
            k += ((need - v) / dv) as f64;
            break;
        }
        v += dv;
        k += 1.0;
    }
    k
}

/// Closed-form O(1) `ACT_LONG_JUMP` remaining air frames (`g = -2.0 u/f^2`)
/// above `floor_y` — avoids acquiring `static_floors` / scanning triangles on
/// every rollout frame while remaining exact & strictly monotone.
#[inline]
fn lj_air_frames_o1(y: f32, vy: f32, floor_y: f32) -> f64 {
    let h = (y - floor_y).max(0.0) as f64;
    let v = vy as f64;
    ((v + (v * v + 4.0 * h).max(0.0).sqrt()) * 0.5).clamp(0.0, MAX_LJ_SIM_FRAMES as f64)
}

/// Plateau-free free-form BLJ setup ETA:
/// drops continuously through approach to `zone_aabb`, turning onto
/// `target_yaw`, accelerating to `10.5`, entering `ACT_CROUCH_SLIDE`, and
/// every single air frame of the first long jump down to `chain_eta_at_m16`.
pub fn freeform_blj_setup_eta(
    s: &St,
    zone_min: [f32; 3],
    zone_max: [f32; 3],
    target_yaw: i32,
    _floors: &[Tri],
    chain_eta_at_m16: f64,
) -> f64 {
    // Already landed in the BLJ chain at or below -16.
    if s.action == ACT_LONG_JUMP_LAND && s.forward_vel <= -16.0 {
        return chain_eta_at_m16;
    }

    // Mid-air in first long jump (or landing before reaching -16): count exact
    // remaining air frames via O(1) parabolic `ACT_LONG_JUMP` gravity (-2 u/f^2)
    // so every air frame reduces ETA monotonically with zero triangle scans.
    if long_jumping(s) {
        let yaw_pen = yaw_err(s.yaw as i32, target_yaw) as f64 / 1800.0;
        if s.action == ACT_LONG_JUMP_LAND {
            let rev = ((s.forward_vel + 16.0).max(0.0) / 1.5) as f64;
            return rev + yaw_pen + chain_eta_at_m16;
        }
        let air_frames = lj_air_frames_o1(s.pos[1], s.vel[1], s.floor_y);
        let land_fv = (s.forward_vel - 1.5 * air_frames as f32).max(-16.0);
        let rev_rem = ((land_fv + 16.0).max(0.0) / 1.5) as f64;
        return air_frames + rev_rem + yaw_pen + chain_eta_at_m16;
    }

    let zone_d = aabb_dist(s.pos, zone_min, zone_max);
    let approach = frames_for(zone_d);

    // Crouch-slide: 1 frame from pressing A to enter ACT_LONG_JUMP (`vy0 = 30, g = -2 -> 30f`).
    if s.action == ACT_CROUCH_SLIDE {
        let speed_pen = ((10.5 - s.forward_vel).max(0.0) * 1.5) as f64;
        let yaw_pen = freesetup::yaw_diff(s.yaw as i32, target_yaw) as f64 / freesetup::WALK_TURN;
        return 1.0 + approach + yaw_pen + speed_pen + 30.0 + chain_eta_at_m16;
    }

    // Ground/approach: distance to zone_aabb + smooth blended turn + smooth
    // acceleration to 10.5 + Z & A (2f) + nominal 30f first-LJ flight.
    // Smooth weight w in [0, 1] avoids any cliff at zone_d = 250 or fv = 1.0.
    let w = (zone_d / 250.0).clamp(0.0, 1.0) as f64;
    let turn_near = freesetup::yaw_diff(s.yaw as i32, target_yaw) as f64 / freesetup::WALK_TURN;
    let turn = if w > 0.0 {
        let center = aabb_center(zone_min, zone_max);
        let arrive = freesetup::yaw_to(s.pos, center);
        let turn_now = (freesetup::yaw_diff(s.yaw as i32, arrive) as f64 / freesetup::WALK_TURN).min(8.0);
        let turn_then = freesetup::yaw_diff(arrive, target_yaw) as f64 / freesetup::WALK_TURN;
        w * (turn_now + turn_then) + (1.0 - w) * turn_near
    } else {
        turn_near
    };

    let cos_face = (yaw_err(s.yaw as i32, target_yaw) as f32 * std::f32::consts::TAU / 65536.0)
        .cos()
        .max(0.0);
    let along_v = ((1.0 - w as f32) * s.forward_vel * cos_face).max(0.0);
    let accel = speed_frames_smooth(along_v, 10.5);

    approach + turn + accel + 2.0 + 30.0 + chain_eta_at_m16
}

/// Configuration for [`freeform_blj_overlay`].
#[derive(Debug, Clone, Copy)]
pub struct FreeformBljCfg {
    pub zone_min: [f32; 3],
    pub zone_max: [f32; 3],
    pub target_yaw: i32,
    pub yaw_tol: u16,
    pub z_max_fv: f32,
    pub riser: Option<[f32; 3]>,
    pub stop_speed: f32,
    pub free_exit: bool,
    pub pause_buf_min: f32,
    /// Require standing on a dynamic platform object (`s.floor_obj.is_some()`)
    /// before reactively triggering Z.
    pub elevator_only: bool,
}

/// Free-form reactive BLJ overlay:
/// 1. Checks `mid_chain` FIRST so mid-BLJ archive cells never abort or walk
///    back downhill.
/// 2. Inside `zone_aabb`, reactively triggers `Z -> Z+A` on the fly once
///    walking at `10.5..=z_max_fv` facing within `yaw_tol` of `target_yaw` —
///    never forcing an `ACT_IDLE` stop.
/// 3. Chains `ACT_LONG_JUMP` (stick back + GA lateral nudge, Z held) and
///    `ACT_LONG_JUMP_LAND` (fresh `Z+A` presses up to `stop_speed`, neutral
///    stick between presses), with GA `free_exit` steering once the chain ends.
/// 4. Wraps with [`pausebuf::maybe_min`] at `pause_buf_min`.
pub fn freeform_blj_overlay(cfg: FreeformBljCfg) -> PadOverlay {
    pausebuf::maybe_min(
        PadOverlay::keyed(move |traj, played, genome| {
            let s = traj.last().unwrap();
            let held_a = played.last().is_some_and(|p| p.button & A_BUTTON != 0);
            let held_z = played.last().is_some_and(|p| p.button & Z_TRIG != 0);

            // 1. Check mid_chain FIRST so mid-BLJ archive cells NEVER reset downhill!
            let mid_chain = long_jumping(&traj[0]) && traj[0].forward_vel < 0.0;
            let chain = if mid_chain { traj } else { &traj[1..] };
            let begun = mid_chain || chain.iter().any(|t| t.action == ACT_LONG_JUMP);
            let landed = chain.iter().any(|t| t.action == ACT_LONG_JUMP_LAND);

            // Backwards stick direction for air frames (aim at riser before first
            // landing if configured, else straight back with GA lateral nudge).
            let ga_nudge = (genome.stick_x as i32) * 0x1800 / 127;
            let back = match cfg.riser {
                Some(r) if !landed && s.hdist(r) > 30.0 => stick_along(s, yaw_to(s.pos, r)),
                _ => stick_along(s, s.yaw as i32 + 0x8000 + if !landed { ga_nudge } else { 0 }),
            };

            // 2. Active BLJ chain frames.
            if s.action == ACT_LONG_JUMP && begun {
                let key = !landed;
                return (GamePad::new(Z_TRIG, back.0, back.1), key);
            }

            if s.action == ACT_LONG_JUMP_LAND && begun {
                let base_y = chain
                    .iter()
                    .find(|t| t.action == ACT_LONG_JUMP_LAND)
                    .map_or(s.pos[1], |t| t.pos[1]);
                let step = chain
                    .iter()
                    .rev()
                    .find(|t| t.action == ACT_LONG_JUMP_LAND && t.pos[1] > base_y + 10.0)
                    .map(|t| t.pos);
                let since_press = played
                    .iter()
                    .rev()
                    .take_while(|p| p.button & A_BUTTON == 0)
                    .count();
                let landed_for = traj
                    .iter()
                    .rev()
                    .take(since_press)
                    .take_while(|t| t.action == ACT_LONG_JUMP_LAND)
                    .count();
                let near = landed_for >= 4
                    || step
                        .or(cfg.riser)
                        .is_none_or(|p| s.hdist(p) <= -s.forward_vel);
                let ga_wants_a = genome.button & A_BUTTON != 0 || genome.stick_y >= -20;
                let gated = cfg.riser.is_none()
                    || (s.pos[1] <= base_y + 10.0 && (near || -s.forward_vel > FLAT_GROWS));
                let press = s.forward_vel < 0.0
                    && -s.forward_vel < cfg.stop_speed
                    && !held_a
                    && gated
                    && (ga_wants_a || landed_for >= 4 || cfg.elevator_only);

                if press {
                    // Always bias press stick backwards (`yaw + 0x8000 ± 56°`) so random
                    // genome forward stick never cancels BLJ velocity, while preserving full
                    // GA lateral steering (e.g. bending onto the JRB door at the top of the stairs).
                    let press_yaw = s.yaw as i32 + 0x8000 + (genome.stick_x as i32) * 0x2800 / 127;
                    let (px, py) = stick_along(s, press_yaw);
                    return (GamePad::new(Z_TRIG | A_BUTTON, px, py), true);
                }
                return (GamePad::new(Z_TRIG, 0, 0), true);
            }

            // 3. Chain ended (speed cap reached or broke out into hyperspeed exit).
            if begun {
                return if cfg.free_exit {
                    (genome, false)
                } else {
                    (GamePad::new(0, 0, 0), false)
                };
            }

            // 4. Crouch-slide -> immediate Z+A long jump on the next frame!
            if s.action == ACT_CROUCH_SLIDE {
                let btn = Z_TRIG | if held_a { 0 } else { A_BUTTON };
                return (GamePad::new(btn, back.0, back.1), true);
            }

            // 5. Free-form reactive Z initiation inside `zone_aabb` (NO ACT_IDLE stop!).
            let in_zone = in_aabb(s.pos, cfg.zone_min, cfg.zone_max);
            let platform_ok = !cfg.elevator_only || s.floor_obj.is_some();
            if in_zone && platform_ok && s.action & ACT_FLAG_AIR == 0 {
                let lined = yaw_err(s.yaw as i32, cfg.target_yaw) <= cfg.yaw_tol;
                if s.action == ACT_WALKING
                    && lined
                    && (10.5..=cfg.z_max_fv).contains(&s.forward_vel)
                    && !held_z
                {
                    let (sx, sy) = stick_along(s, cfg.target_yaw);
                    return (GamePad::new(Z_TRIG, sx, sy), true);
                }
                // Running too fast (> z_max_fv) while lined up inside zone:
                // release stick for 1-2 frames to dip into [10.5, z_max_fv].
                if s.action & ACT_FLAG_MOVING != 0 && lined && s.forward_vel > cfg.z_max_fv {
                    return (GamePad::new(0, 0, 0), false);
                }
                // Inside launch zone, strip premature Z presses until speed & yaw align.
                return (
                    GamePad::new(genome.button & !Z_TRIG, genome.stick_x, genome.stick_y),
                    false,
                );
            }

            // Outside launch zone: full genome freedom (normal approach / dives / LJs).
            (genome, false)
        }),
        cfg.pause_buf_min,
    )
}
