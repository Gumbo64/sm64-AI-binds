//! Reference-guided closed-loop inverse tracking and zero-GA analytical rejoin
//! planners. Keeps on-rail trajectories 100% bit-identical to open-loop replay
//! while engaging SM64's analytical inverse solvers (`drift`, `fly_pd`, exact
//! discrete N64 stick solving, ballistic/wallkick/BLJ/cannon/flight/slope
//! preimages) whenever Mario drifts off a reference path.

use crate::moves::{modes::pad, water_air};
use obrrt_core::buttons::A_BUTTON;
use obrrt_core::layout::{ACT_FLAG_AIR, ACT_FLYING, ACT_IN_CANNON};
use obrrt_core::target::{BoundKind, Point};
use obrrt_core::{GamePad, St, dist, frames_for};

use super::solver::{adjust_n64_stick, drift, exact_stick_for_yaw, intended_yaw_for_stick};

const RAD: f32 = std::f32::consts::TAU / 65536.0;
const LONG_JUMP: u32 = 0x0300_0888;
const ACT_FLAG_SWIMMING: u32 = 0x0000_2000;
const ACT_WALKING: u32 = 0x0400_0440;
/// SM64 `update_walking_speed` per-frame `approach_s32` walking turn limit (`±11.25°`).
const WALK_TURN_RATE: i16 = 0x800;
/// Aim offset (`±22.5°`) used when commanding a saturated `±0x800` walking turn so
/// N64 stick `[-7, +7]` deadzone quantization can never undershoot `±0x800`, while
/// staying well inside SM64's `±0x471C` (`100°`) `analog_stick_held_back` threshold.
const WALK_TURN_SAT_AIM: i16 = 0x1000;
/// Maximum closed-loop lateral cross-track yaw trim (`±5.625°`) for high-speed
/// backward BLJ walking (`ACT_WALKING && fv < -16.0`).
const BACKWARD_LATERAL_MAX_DYAW: i16 = 0x400;

#[inline]
fn walk_aim_yaw(cur_yaw: i16, step: i16) -> i16 {
    if step >= WALK_TURN_RATE {
        cur_yaw.wrapping_add(WALK_TURN_SAT_AIM)
    } else if step <= -WALK_TURN_RATE {
        cur_yaw.wrapping_sub(WALK_TURN_SAT_AIM)
    } else {
        cur_yaw.wrapping_add(step)
    }
}

/// Find an integer N64 stick `(raw_x, raw_y)` matching `desired_yaw` at a specific
/// SM64 `intendedMag` target (`target_mag ∈ [0.5..=32.0]`, unlike `exact_stick_for_yaw`
/// which always maximizes stick magnitude toward `32.0`). Used for low-magnitude
/// backward BLJ walking steering (`0.15..0.35 * 32.0` or preserving `ref_pad` mag).
pub fn stick_for_yaw_and_mag(desired_yaw: i16, cam_yaw: i16, target_mag: f32) -> (i8, i8) {
    let target_mag = target_mag.clamp(0.5, 32.0);
    let eff_mag = 64.0 * (target_mag / 32.0).sqrt();
    let rel = desired_yaw.wrapping_sub(cam_yaw) as f32 * RAD;
    let (sin_r, cos_r) = rel.sin_cos();
    let ax = eff_mag * sin_r;
    let ay = -eff_mag * cos_r;
    let unadjust = |v: f32| -> i32 {
        if v > 0.0 {
            (v + 6.0).round() as i32
        } else if v < 0.0 {
            (v - 6.0).round() as i32
        } else {
            0
        }
    };
    let cx = unadjust(ax).clamp(-127, 127);
    let cy = unadjust(ay).clamp(-127, 127);
    let mut best = (cx as i8, cy as i8, f32::INFINITY);
    for dx in -4..=4 {
        for dy in -4..=4 {
            let rx = (cx + dx).clamp(-127, 127) as i8;
            let ry = (cy + dy).clamp(-127, 127) as i8;
            let Some((iyaw, imag)) = intended_yaw_for_stick(rx, ry, cam_yaw) else {
                continue;
            };
            let yerr = iyaw.wrapping_sub(desired_yaw).unsigned_abs() as f32;
            let merr = (imag - target_mag).abs() * 120.0;
            let cost = yerr + merr;
            if cost < best.2 {
                best = (rx, ry, cost);
            }
        }
    }
    if best.2.is_finite() {
        (best.0, best.1)
    } else {
        let (rx, ry, _) = exact_stick_for_yaw(desired_yaw, cam_yaw, target_mag.min(1.0));
        (rx, ry)
    }
}

/// Closed-loop lateral cross-track yaw correction for high-speed backward BLJ
/// walking (`cur.action == ACT_WALKING && cur.forward_vel < -16.0`) near the
/// reference curve. Applies `d_face_yaw ∈ [-0x400, +0x400]` on top of
/// `rotated_ref_pad`'s effective `±0x800` walking turn while preserving stick
/// magnitude so `0.5u..15u` BLJ offsets self-correct onto narrow platforms.
pub fn backward_walk_lateral_pad(cur: &St, ref_pos: Point, rotated_ref_pad: GamePad) -> GamePad {
    if cur.action != ACT_WALKING
        || cur.forward_vel >= -16.0
        || !cur.controllable()
        || cur.modal()
    {
        return rotated_ref_pad;
    }
    let d = dist(cur.pos, ref_pos);
    if d <= 0.25 {
        return rotated_ref_pad;
    }
    let (ref_step, desired_mag) =
        match intended_yaw_for_stick(rotated_ref_pad.stick_x, rotated_ref_pad.stick_y, cur.cam_yaw) {
            Some((ref_iyaw, ref_mag)) => (
                ref_iyaw.wrapping_sub(cur.yaw).clamp(-WALK_TURN_RATE, WALK_TURN_RATE),
                ref_mag.clamp(0.5, 32.0),
            ),
            None => (0i16, 8.0),
        };
    let ref_next_yaw = cur.yaw.wrapping_add(ref_step);
    let move_yaw = ref_next_yaw.wrapping_add(i16::MIN);
    let my = (move_yaw as f32) * RAD;
    let ex = ref_pos[0] - cur.pos[0];
    let ez = ref_pos[2] - cur.pos[2];
    let cross_err = ex * my.cos() - ez * my.sin();
    let d_rad = 0.85 * cross_err / cur.forward_vel.abs().max(16.0);
    let d_face_yaw = (d_rad / RAD)
        .round()
        .clamp(-(BACKWARD_LATERAL_MAX_DYAW as f32), BACKWARD_LATERAL_MAX_DYAW as f32)
        as i16;
    if d_face_yaw == 0 {
        return rotated_ref_pad;
    }
    let target_step = (ref_step as i32 + d_face_yaw as i32)
        .clamp(-(WALK_TURN_RATE as i32), WALK_TURN_RATE as i32) as i16;
    if target_step == ref_step {
        return rotated_ref_pad;
    }
    let aim_yaw = walk_aim_yaw(cur.yaw, target_step);
    let (rx, ry) = stick_for_yaw_and_mag(aim_yaw, cur.cam_yaw, desired_mag.clamp(4.8, 11.2));
    GamePad::new(rotated_ref_pad.button, rx, ry)
}

#[inline]
fn yaw_angle(x: f32, z: f32) -> i16 {
    (x.atan2(z) / RAD).round() as i32 as i16
}

/// Camera-yaw-rotated pass-through of `ref_pad` from `ref_cam_yaw` into `cur_cam_yaw`,
/// inverting SM64's exact `[-7, +7]` deadzone and `±6` axis offset (`adjust_analog_stick`,
/// identical to `turned_pad` in `jp_core.py`).
/// Bit-identical to `ref_pad` when `ref_cam_yaw == cur_cam_yaw` or stick is neutral.
pub fn rotate_pad_for_cam_yaw(p: GamePad, ref_cam_yaw: i16, cur_cam_yaw: i16) -> GamePad {
    let d = ref_cam_yaw.wrapping_sub(cur_cam_yaw);
    if d == 0 || (p.stick_x == 0 && p.stick_y == 0) {
        return p;
    }
    let (ex, ey, emag) = adjust_n64_stick(p.stick_x, p.stick_y);
    if emag <= 1e-6 {
        return GamePad::new(p.button, 0, 0);
    }
    let target_a = ex.atan2(-ey) + d as f32 * RAD;
    // When saturated (emag >= 63.99), project onto radius 100 so near-cardinal components
    // stay well outside SM64's [-7, +7] deadzone and preserve exact intendedYaw!
    let r_use = if emag >= 63.99 { 100.0 } else { emag };
    let tx = r_use * target_a.sin();
    let ty = -r_use * target_a.cos();

    let push_cands = |t: f32, out: &mut [i8; 6]| -> usize {
        let mut n = 0usize;
        {
            let mut add = |v: i32| {
                let v = v.clamp(-127, 127) as i8;
                if (v == 0 || v.unsigned_abs() >= 8) && !out[..n].contains(&v) && n < out.len() {
                    out[n] = v;
                    n += 1;
                }
            };
            if t.abs() < 2.5 {
                add(0);
                add(if t >= 0.0 { 8 } else { -8 });
            }
            if t >= 1.0 {
                let base = (t.round() as i32 + 6).clamp(8, 127);
                add(base - 1);
                add(base);
                add(base + 1);
            } else if t <= -1.0 {
                let base = (t.round() as i32 - 6).clamp(-127, -8);
                add(base - 1);
                add(base);
                add(base + 1);
            }
        }
        if n == 0 {
            out[0] = 0;
            n = 1;
        }
        n
    };

    let mut cxs = [0i8; 6];
    let mut cys = [0i8; 6];
    let nx = push_cands(tx, &mut cxs);
    let ny = push_cands(ty, &mut cys);

    let mut best_loss = f32::INFINITY;
    let mut best_x = p.stick_x;
    let mut best_y = p.stick_y;
    for &rx in &cxs[..nx] {
        for &ry in &cys[..ny] {
            let (cx, cy, cmag) = adjust_n64_stick(rx, ry);
            if cmag <= 1e-6 {
                continue;
            }
            let ca = cx.atan2(-cy);
            let mut da = (ca - target_a).rem_euclid(std::f32::consts::TAU);
            if da > std::f32::consts::PI {
                da = std::f32::consts::TAU - da;
            }
            let dm = (cmag - emag).abs();
            let loss = da * 200.0 + dm * 0.5;
            if loss < best_loss {
                best_loss = loss;
                best_x = rx;
                best_y = ry;
            }
        }
    }
    GamePad::new(p.button, best_x, best_y)
}

#[inline]
fn rotate_ref_pad(p: GamePad, ref_cam_yaw: i16, cur_cam_yaw: i16) -> GamePad {
    rotate_pad_for_cam_yaw(p, ref_cam_yaw, cur_cam_yaw)
}

/// Compute one closed-loop inverse-tracked `GamePad` frame following a reference
/// trajectory.
///
/// - **On-rail (`dist <= 12.0` and matching airborne state) or non-controllable/modal:**
///   returns the exact camera-yaw-rotated `ref_pad` (100% bit-identical to open-loop
///   replay when on-rail -> zero regressions on frame-perfect RNG/tricks).
/// - **Drifted & controllable:** dispatches to Wing Cap `fly_pd`, cannon pass-through,
///   analytical airborne `solver::drift`, swimming pure-pursuit, or ground pure-pursuit
///   with velocity lead and premature-takeoff `A_BUTTON` suppression.
#[allow(clippy::too_many_arguments)]
pub fn inverse_track_pad(
    cur: &St,
    ref_pos: Point,
    ref_vel: [f32; 3],
    ref_airborne: bool,
    ref_pad: GamePad,
    ref_cam_yaw: i16,
    lookahead_pos: Point,
    lookahead_dt: f32,
    land_target: Option<(Point, f32)>,
) -> GamePad {
    let cur_air = cur.action_has(ACT_FLAG_AIR);
    let d = dist(cur.pos, ref_pos);
    // Preserve exact camera-rotated reference inputs when non-controllable/modal.
    if !cur.controllable() || cur.modal() {
        if crate::extra::tech::swim::is_swimming_unarmored(cur) {
            return ref_pad;
        }
        return rotate_ref_pad(ref_pad, ref_cam_yaw, cur.cam_yaw);
    }

    // Backwards high-speed BLJ walking (`ACT_WALKING && fv < -16.0`): Mario travels
    // along `cur.yaw + 0x8000`! Near the guide (`<= 15u`), apply closed-loop lateral
    // cross-track yaw trim on top of `ref_pad`'s effective turn; when drifted further,
    // flip `target_face_yaw = move_yaw + 0x8000`, clamp within SM64's `±0x800` walking
    // turn rate, and use a gentle low-magnitude steering stick (`0.15..0.35` * 32) so
    // `update_walking_speed` preserves `fv = -260` without triggering deceleration.
    if cur.forward_vel < -16.0 {
        let rot = rotate_ref_pad(ref_pad, ref_cam_yaw, cur.cam_yaw);
        if cur.action != ACT_WALKING || cur_air {
            return rot;
        }
        if d <= 0.25 && !ref_airborne {
            return rot;
        }
        if d <= 15.0 && !ref_airborne {
            return backward_walk_lateral_pad(cur, ref_pos, rot);
        }
        let dx = lookahead_pos[0] - cur.pos[0];
        let dz = lookahead_pos[2] - cur.pos[2];
        if dx.hypot(dz) <= 1e-3 {
            return rot;
        }
        let move_yaw = yaw_angle(dx, dz);
        let desired_face_yaw = move_yaw.wrapping_add(i16::MIN);
        let df = desired_face_yaw.wrapping_sub(cur.yaw).clamp(-WALK_TURN_RATE, WALK_TURN_RATE);
        let aim_yaw = walk_aim_yaw(cur.yaw, df);
        let desired_mag = intended_yaw_for_stick(rot.stick_x, rot.stick_y, cur.cam_yaw)
            .map_or(8.0, |(_, m)| m.clamp(4.8, 11.2));
        let (rx, ry) = stick_for_yaw_and_mag(aim_yaw, cur.cam_yaw, desired_mag);
        return GamePad::new(ref_pad.button, rx, ry);
    }

    // Preserve exact camera-rotated reference inputs when on-rail (`<= 12u`).
    if d <= 12.0 && cur_air == ref_airborne {
        if crate::extra::tech::swim::is_swimming_unarmored(cur) {
            return ref_pad;
        }
        return rotate_ref_pad(ref_pad, ref_cam_yaw, cur.cam_yaw);
    }

    // Wing Cap flight: 2nd-order PD controller toward lookahead.
    if cur.action == ACT_FLYING {
        let (cx, cy) = water_air::fly_pd(cur, lookahead_pos, false);
        return pad(ref_pad.button, cx, cy);
    }

    // Cannon: preserve reference aiming inputs (analytical rejoin handles cannon re-aim).
    if cur.action == ACT_IN_CANNON {
        return ref_pad;
    }

    // Airborne (non-flying): solve exact air-drift stick toward landing target or lookahead.
    if cur_air {
        let (aim, dt) = match land_target {
            Some((p, t)) => (p, t.max(1.0)),
            None => (lookahead_pos, lookahead_dt.max(1.0)),
        };
        if let Some(p) = drift(
            cur,
            aim,
            dt,
            cur.forward_vel,
            cur.action == LONG_JUMP,
            cur.yaw,
        ) {
            return GamePad::new(ref_pad.button, p.stick_x, p.stick_y);
        }
        let dx = aim[0] - cur.pos[0];
        let dz = aim[2] - cur.pos[2];
        if dx.hypot(dz) > 1e-3 {
            let desired_yaw = yaw_angle(dx, dz);
            let (rx, ry, _) = exact_stick_for_yaw(desired_yaw, cur.cam_yaw, 32.0);
            return GamePad::new(ref_pad.button, rx, ry);
        }
        return rotate_ref_pad(ref_pad, ref_cam_yaw, cur.cam_yaw);
    }

    // Swimming: unarmored swimming sticks are Mario-relative (stick_x=yaw, stick_y=pitch),
    // NOT camera-relative! Preserve raw ref_pad when unarmored; Metal Cap walks underwater
    // with camera-relative steering.
    if (cur.action & ACT_FLAG_SWIMMING) != 0 {
        if crate::extra::tech::swim::is_swimming_unarmored(cur) {
            return ref_pad;
        }
        let dx = lookahead_pos[0] - cur.pos[0];
        let dz = lookahead_pos[2] - cur.pos[2];
        if dx.hypot(dz) > 1e-3 {
            let desired_yaw = yaw_angle(dx, dz);
            let (rx, ry, _) = exact_stick_for_yaw(desired_yaw, cur.cam_yaw, 32.0);
            return GamePad::new(ref_pad.button, rx, ry);
        }
        return rotate_ref_pad(ref_pad, ref_cam_yaw, cur.cam_yaw);
    }

    // Ground / slope / shell / walk: pure-pursuit aim with velocity lead and
    // premature-takeoff A_BUTTON suppression when lagging > 50u behind ref_pos.
    let mut btn = ref_pad.button;
    if (btn & A_BUTTON) != 0 {
        let mut mv = [ref_vel[0], ref_vel[2]];
        let mut mv_len = mv[0].hypot(mv[1]);
        if mv_len < 1.0 {
            mv = [lookahead_pos[0] - ref_pos[0], lookahead_pos[2] - ref_pos[2]];
            mv_len = mv[0].hypot(mv[1]);
        }
        if mv_len >= 1.0 {
            let ux = mv[0] / mv_len;
            let uz = mv[1] / mv_len;
            let along = (cur.pos[0] - ref_pos[0]) * ux + (cur.pos[2] - ref_pos[2]) * uz;
            if along < -50.0 {
                btn &= !A_BUTTON;
            }
        }
    }

    let raw_dx = lookahead_pos[0] - cur.pos[0];
    let raw_dz = lookahead_pos[2] - cur.pos[2];
    let la_dist = raw_dx.hypot(raw_dz);
    let (dx, dz) = if cur.forward_vel > 16.0 && la_dist > cur.forward_vel * 2.0 {
        let lead_dx = (lookahead_pos[0] + ref_vel[0] * 0.5) - (cur.pos[0] + cur.vel[0] * 1.25);
        let lead_dz = (lookahead_pos[2] + ref_vel[2] * 0.5) - (cur.pos[2] + cur.vel[2] * 1.25);
        if lead_dx * raw_dx + lead_dz * raw_dz > 0.0 && lead_dx.hypot(lead_dz) > 1e-3 {
            (lead_dx, lead_dz)
        } else {
            (raw_dx, raw_dz)
        }
    } else {
        (raw_dx, raw_dz)
    };

    if dx.hypot(dz) <= 1e-3 {
        let p = rotate_ref_pad(ref_pad, ref_cam_yaw, cur.cam_yaw);
        return GamePad::new(btn, p.stick_x, p.stick_y);
    }

    let desired_yaw = yaw_angle(dx, dz);
    let desired_mag = if d > 28.0 {
        32.0
    } else {
        intended_yaw_for_stick(ref_pad.stick_x, ref_pad.stick_y, ref_cam_yaw)
            .map_or(32.0, |(_, m)| m.clamp(1.0, 32.0))
    };
    let (rx, ry, _) = exact_stick_for_yaw(desired_yaw, cur.cam_yaw, desired_mag);
    GamePad::new(btn, rx, ry)
}

/// Generate up to 10 compact analytical inverse rejoin plans (length <= 160) from
/// state `s` to `target` using live collision memory when available.
pub fn inverse_rejoin_plans(s: &St, target: Point, mem: Option<&[u8]>) -> Vec<Vec<GamePad>> {
    let mut plans = super::solve_to_point_mem(s, target, mem, BoundKind::InverseGoTo);
    plans.retain(|p| !p.is_empty() && p.len() <= 160);
    plans.sort_by_key(Vec::len);
    plans.dedup();

    // Always provide a clean direct pure-pursuit ground candidate for flat/slope rejoins.
    if !s.action_has(ACT_FLAG_AIR) && s.action != ACT_IN_CANNON && s.action != ACT_FLYING {
        let dx = target[0] - s.pos[0];
        let dz = target[2] - s.pos[2];
        if dx.hypot(dz) > 1e-3 {
            let desired_yaw = yaw_angle(dx, dz);
            let (rx, ry, _) = exact_stick_for_yaw(desired_yaw, s.cam_yaw, 32.0);
            let n = frames_for(dist(s.pos, target)).ceil().clamp(6.0, 60.0) as usize;
            let seed = vec![GamePad::new(0, rx, ry); n];
            if !plans.contains(&seed) {
                if plans.len() >= 10 {
                    plans.truncate(9);
                }
                plans.push(seed);
                plans.sort_by_key(Vec::len);
            }
        }
    }

    plans.truncate(10);
    plans
}

#[cfg(test)]
mod tests {
    use super::*;
    use obrrt_core::buttons::B_BUTTON;

    fn ground_state(pos: Point, vel: [f32; 3], fv: f32, cam_yaw: i16) -> St {
        St {
            pos,
            vel,
            forward_vel: fv,
            cam_yaw,
            action: 0x0400_0440, // ACT_WALKING
            level: 9,
            area: 1,
            lives: 4,
            health: 0x880,
            dialog: -1,
            menu_mode: -1,
            floor_normal: [0.0, 1.0, 0.0],
            ..St::default()
        }
    }

    #[test]
    fn inverse_track_pad_exact_passthrough_when_on_rail() {
        let cur = ground_state([100.0, 0.0, 200.0], [0.0, 0.0, 30.0], 30.0, 0x1000);
        let ref_pad = GamePad::new(A_BUTTON | B_BUTTON, 42, -97);
        // Same camera yaw and within 12u -> bit-identical pass-through.
        let out_same = inverse_track_pad(
            &cur,
            [105.0, 0.0, 204.0],
            [0.0, 0.0, 30.0],
            false,
            ref_pad,
            0x1000,
            [105.0, 0.0, 380.0],
            6.0,
            None,
        );
        assert_eq!(out_same, ref_pad);

        // Different camera yaw within 12u -> exact camera-rotated pass-through.
        let out_rot = inverse_track_pad(
            &cur,
            [105.0, 0.0, 204.0],
            [0.0, 0.0, 30.0],
            false,
            ref_pad,
            0x5000, // +90 deg ref camera
            [105.0, 0.0, 380.0],
            6.0,
            None,
        );
        assert_eq!(out_rot, rotate_ref_pad(ref_pad, 0x5000, 0x1000));
        assert_eq!(out_rot.button, ref_pad.button);
    }

    #[test]
    fn rotate_pad_for_cam_yaw_preserves_world_intended_yaw_across_deadzone_and_cam_flips() {
        // Test cross-camera THI scenario (US lyaw=12942 vs JP lyaw=-32087) plus near-cardinal tilts!
        let cases = [
            (GamePad::new(A_BUTTON, 0, -127), 12942i16, -32087i16),
            (GamePad::new(0, -66, 33), 4164i16, 5054i16),
            (GamePad::new(0, 127, -10), 0i16, 16384i16),
            (GamePad::new(0, 28, -40), 1000i16, -24000i16),
        ];
        for (pad_in, ref_cam, cur_cam) in cases {
            let (want_yaw, want_mag) = intended_yaw_for_stick(pad_in.stick_x, pad_in.stick_y, ref_cam).unwrap();
            let rot = rotate_pad_for_cam_yaw(pad_in, ref_cam, cur_cam);
            assert_eq!(rot.button, pad_in.button);
            let (got_yaw, got_mag) = intended_yaw_for_stick(rot.stick_x, rot.stick_y, cur_cam).unwrap();
            let yaw_err = got_yaw.wrapping_sub(want_yaw).unsigned_abs();
            assert!(
                yaw_err <= 250,
                "world intendedYaw drifted by {yaw_err} (>250) for {pad_in:?} {ref_cam}->{cur_cam} -> {rot:?}"
            );
            assert!(
                (got_mag - want_mag).abs() <= 2.5,
                "intendedMag drifted: want={want_mag:.1} got={got_mag:.1}"
            );
        }

        // Backwards airborne BLJ (`ACT_LONG_JUMP`, fv=-376) off-rail must rotate ref_pad directly!
        let mut hw_air = ground_state([-4000.0, -511.0, 4000.0], [-350.0, 0.0, -110.0], -376.0, 2478);
        hw_air.action = LONG_JUMP;
        let ref_pad = GamePad::new(A_BUTTON, -89, -125);
        let out_hw_air = inverse_track_pad(
            &hw_air,
            [-4050.0, -511.0, 4020.0], // 54u off-rail!
            [-350.0, 0.0, -110.0],
            true,
            ref_pad,
            5000,
            [-4500.0, -511.0, 3800.0],
            6.0,
            None,
        );
        assert_eq!(out_hw_air, rotate_pad_for_cam_yaw(ref_pad, 5000, 2478));

        // Backwards grounded HyperWalk (`ACT_WALKING`, fv=-376) off-rail steers gently
        // within ±0x800 of cur.yaw toward flipped `move_yaw + 0x8000` (never 180° turning around!).
        let mut hw = ground_state([-4000.0, -511.0, 4000.0], [-350.0, 0.0, -110.0], -376.0, 2478);
        hw.yaw = 13_196; // facing opposite to (-350, -110) travel
        let out_hw = inverse_track_pad(
            &hw,
            [-4050.0, -511.0, 4020.0],
            [-350.0, 0.0, -110.0],
            false,
            ref_pad,
            5000,
            [-4500.0, -511.0, 3800.0],
            6.0,
            None,
        );
        let (hw_iyaw, hw_mag) = intended_yaw_for_stick(out_hw.stick_x, out_hw.stick_y, hw.cam_yaw).unwrap();
        assert!(hw_iyaw.wrapping_sub(hw.yaw).unsigned_abs() <= (WALK_TURN_SAT_AIM as u16) + 256);
        assert!((4.0..=14.0).contains(&hw_mag));
    }

    #[test]
    fn inverse_track_pad_ground_pure_pursuit_and_suppresses_premature_jump() {
        // Offset 60u laterally (+X) from a +Z reference path, moving at fv=24 along +Z.
        let cur = ground_state([60.0, 0.0, 100.0], [0.0, 0.0, 24.0], 24.0, 0);
        let ref_pad = GamePad::new(A_BUTTON, 0, -127);
        let out = inverse_track_pad(
            &cur,
            [0.0, 0.0, 100.0],
            [0.0, 0.0, 24.0],
            false,
            ref_pad,
            0,
            [0.0, 0.0, 260.0],
            6.0,
            None,
        );
        // Should steer toward -X (stick_x < 0) and forward +Z (stick_y < 0 at cam_yaw=0).
        assert!(out.stick_x < -10, "expected -X steering, got {out:?}");
        assert!(out.stick_y < -20, "expected +Z forward steering, got {out:?}");
        // Not behind ref_pos along +Z -> A_BUTTON preserved.
        assert_eq!(out.button & A_BUTTON, A_BUTTON);

        // Now place Mario 70u BEHIND ref_pos along +Z motion direction -> suppress A_BUTTON!
        let behind = ground_state([0.0, 0.0, 30.0], [0.0, 0.0, 24.0], 24.0, 0);
        let out_behind = inverse_track_pad(
            &behind,
            [0.0, 0.0, 100.0],
            [0.0, 0.0, 24.0],
            false,
            ref_pad,
            0,
            [0.0, 0.0, 260.0],
            6.0,
            None,
        );
        assert_eq!(
            out_behind.button & A_BUTTON,
            0,
            "premature A_BUTTON takeoff must be suppressed when >50u behind ref_pos"
        );
        assert!(out_behind.stick_y < -60, "expected full forward run toward lookahead, got {out_behind:?}");
    }

    #[test]
    fn inverse_track_pad_airborne_solves_drift_toward_land_target() {
        // Airborne Mario facing +Z (yaw=0, cam_yaw=0) offset 80u in +X from landing target.
        let cur = St {
            pos: [80.0, 120.0, 0.0],
            vel: [0.0, 10.0, 24.0],
            forward_vel: 24.0,
            yaw: 0,
            cam_yaw: 0,
            action: 0x0300_0880, // ACT_JUMP (has ACT_FLAG_AIR)
            level: 9,
            area: 1,
            lives: 4,
            health: 0x880,
            dialog: -1,
            menu_mode: -1,
            ..St::default()
        };
        let land = [0.0, 0.0, 240.0];
        let ref_pad = GamePad::new(A_BUTTON, 0, -127);
        let out = inverse_track_pad(
            &cur,
            [0.0, 120.0, 0.0],
            [0.0, 10.0, 24.0],
            true,
            ref_pad,
            0,
            [0.0, 60.0, 140.0],
            6.0,
            Some((land, 12.0)),
        );
        // Drift must pull laterally toward -X (stick_x < 0) and keep A_BUTTON.
        assert_eq!(out.button, A_BUTTON);
        assert!(out.stick_x < -20, "expected lateral -X air drift, got {out:?}");
    }

    #[test]
    fn inverse_rejoin_plans_cover_ground_air_wallkick_and_flight() {
        // 1. Ground jump / long-jump + direct pure-pursuit seed.
        let ground = ground_state([0.0, 0.0, 0.0], [0.0, 0.0, 28.0], 28.0, 0);
        let g_plans = inverse_rejoin_plans(&ground, [0.0, 40.0, 420.0], None);
        assert!(!g_plans.is_empty(), "expected ground rejoin plans");
        assert!(g_plans.len() <= 10);
        assert!(g_plans.iter().all(|p| !p.is_empty() && p.len() <= 160));
        // Direct ground pure-pursuit seed (button==0) should be included.
        assert!(g_plans.iter().any(|p| p.iter().all(|k| k.button == 0)));

        // 2. Airborne drift rejoin.
        let air = St {
            pos: [0.0, 200.0, 0.0],
            vel: [0.0, 20.0, 24.0],
            forward_vel: 24.0,
            yaw: 0,
            cam_yaw: 0,
            action: 0x0300_0880,
            level: 9,
            area: 1,
            lives: 4,
            health: 0x880,
            dialog: -1,
            menu_mode: -1,
            ..St::default()
        };
        let a_plans = inverse_rejoin_plans(&air, [30.0, 0.0, 320.0], None);
        assert!(!a_plans.is_empty(), "expected airborne rejoin plans");

        // 3. Wallkick ready (AIR_HIT_WALL -> A_BUTTON kick toward opposite yaw).
        let wk = St {
            pos: [0.0, 200.0, 0.0],
            vel: [0.0, 0.0, 24.0],
            forward_vel: 24.0,
            yaw: i16::MIN, // facing -Z, kick launches along +Z
            cam_yaw: 0,
            action: 0x0000_08a7, // AIR_HIT_WALL
            prev_action: 0x0300_0880,
            action_timer: 0,
            level: 9,
            area: 1,
            lives: 4,
            health: 0x880,
            dialog: -1,
            menu_mode: -1,
            ..St::default()
        };
        let w_plans = inverse_rejoin_plans(&wk, [0.0, 350.0, 350.0], None);
        assert!(
            w_plans.iter().any(|p| p[0].button == A_BUTTON),
            "expected wallkick rejoin plan starting with A_BUTTON, got {w_plans:?}"
        );

        // 4. Wing Cap flight rejoin.
        let fly = St {
            pos: [0.0, 500.0, 0.0],
            vel: [0.0, 0.0, 40.0],
            forward_vel: 40.0,
            yaw: 0,
            pitch: 0,
            cam_yaw: 0,
            action: ACT_FLYING,
            level: 9,
            area: 1,
            lives: 4,
            health: 0x880,
            dialog: -1,
            menu_mode: -1,
            ..St::default()
        };
        let f_plans = inverse_rejoin_plans(&fly, [200.0, 450.0, 1200.0], None);
        assert!(!f_plans.is_empty(), "expected wing-cap flight rejoin plan");
    }

    #[test]
    fn inverse_track_pad_backward_blj_walking_flips_yaw_and_trims_lateral_drift() {
        // 1. Drifted backward BLJ walking (`ACT_WALKING`, `fv = -255.0`): Mario faces `-Z`
        //    (`yaw = -32768`) so he travels along `+Z` (`move_yaw = 0`). Lookahead is ahead
        //    and slightly east (`+X, +Z`), so `move_yaw > 0` -> flipped `target_face_yaw`
        //    must stay within `±0x800` of `cur.yaw` (NOT 180° opposite toward `+move_yaw`!)
        //    and output a gentle low-magnitude stick (`4.8..11.2`, preserving `fv = -255`).
        let mut cur = ground_state([0.0, 0.0, 0.0], [0.0, 0.0, 255.0], -255.0, 0);
        cur.yaw = i16::MIN; // facing -Z, traveling +Z
        let ref_pad = GamePad::new(A_BUTTON, 11, -12);
        let pad = inverse_track_pad(
            &cur,
            [30.0, 0.0, 0.0], // drifted 30u west of ref_pos (> 15u pure-pursuit regime)
            [0.0, 0.0, 255.0],
            false,
            ref_pad,
            0,
            [120.0, 0.0, 500.0], // lookahead ahead-east -> move_yaw > 0 -> face_yaw > cur.yaw
            2.0,
            None,
        );
        assert_eq!(pad.button, A_BUTTON, "must preserve reference buttons");
        let (iyaw, imag) = intended_yaw_for_stick(pad.stick_x, pad.stick_y, cur.cam_yaw)
            .expect("backward BLJ walking must output a non-zero steering stick");
        let dyaw = iyaw.wrapping_sub(cur.yaw);
        assert!(
            dyaw > 0
                && dyaw.unsigned_abs() >= WALK_TURN_RATE as u16
                && dyaw.unsigned_abs() <= (WALK_TURN_SAT_AIM as u16) + 256,
            "flipped target_face_yaw must guarantee full +0x800 turn within ±0x1000, got dyaw={dyaw}"
        );
        assert!(
            (4.0..=14.0).contains(&imag),
            "backward BLJ walking must use low-magnitude steering stick, got imag={imag:.2}"
        );

        // 2. Close-to-rail lateral trim (`0.25u < d <= 15u`): Mario at BitS BLJ curve
        //    (`yaw = -31046`, `fv = -255.9`, ref_pad saturating `-0x800/f`), drifted `+6u`
        //    east/outside of the curve (`cross_err < 0` or `> 0`) must trim `ref_step`
        //    without overflowing `±0x800` or flipping backwards.
        let mut bits = ground_state([7656.6, 4515.0, -1833.85], [42.0, 0.0, 252.0], -255.9, 0);
        bits.yaw = -31046;
        let bits_ref_pad = GamePad::new(A_BUTTON, 11, -12); // raw iyaw=7739 -> ref_step = -0x800
        // Target shifted toward the +yaw side (needs less tight negative turn: > -0x800).
        let trimmed_pos = backward_walk_lateral_pad(&bits, [7666.0, 4515.0, -1834.0], bits_ref_pad);
        let (iy_pos, mag_pos) =
            intended_yaw_for_stick(trimmed_pos.stick_x, trimmed_pos.stick_y, bits.cam_yaw).unwrap();
        let dy_pos = iy_pos.wrapping_sub(bits.yaw);
        assert!(
            dy_pos > -WALK_TURN_RATE && dy_pos <= 0,
            "positive cross-track error must relax saturated -0x800 turn, got dy={dy_pos}"
        );
        assert!(
            (4.0..=14.0).contains(&mag_pos),
            "must use low-magnitude BLJ steering stick for sub-degree precision, got {mag_pos:.2}"
        );

        // 3. Exact on-rail (`d <= 0.25u`) stays bit-identical pass-through!
        let exact = backward_walk_lateral_pad(&bits, bits.pos, bits_ref_pad);
        assert_eq!(exact, bits_ref_pad);
    }
}
