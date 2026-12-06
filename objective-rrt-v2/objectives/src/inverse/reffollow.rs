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

use super::solver::{drift, exact_stick_for_yaw, intended_yaw_for_stick};

const RAD: f32 = std::f32::consts::TAU / 65536.0;
const LONG_JUMP: u32 = 0x0300_0888;
const ACT_FLAG_SWIMMING: u32 = 0x0000_2000;

#[inline]
fn yaw_angle(x: f32, z: f32) -> i16 {
    (x.atan2(z) / RAD).round() as i32 as i16
}

/// Camera-yaw-rotated pass-through of `ref_pad` from `ref_cam_yaw` into `cur_cam_yaw`.
/// Bit-identical to `ref_pad` when `ref_cam_yaw == cur_cam_yaw` or stick is neutral.
#[inline]
fn rotate_ref_pad(p: GamePad, ref_cam_yaw: i16, cur_cam_yaw: i16) -> GamePad {
    let d = ref_cam_yaw.wrapping_sub(cur_cam_yaw);
    if d == 0 || (p.stick_x == 0 && p.stick_y == 0) {
        return p;
    }
    let (x, y) = (p.stick_x as f32, p.stick_y as f32);
    let a = x.atan2(-y) + d as f32 * RAD;
    let r = x.hypot(y);
    GamePad::new(
        p.button,
        (r * a.sin()).round().clamp(-127.0, 127.0) as i8,
        (-r * a.cos()).round().clamp(-127.0, 127.0) as i8,
    )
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
    if !cur.controllable() || cur.modal() || (d <= 12.0 && cur_air == ref_airborne) {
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

    // Swimming: steer exact discrete N64 stick toward lookahead while preserving buttons.
    if (cur.action & ACT_FLAG_SWIMMING) != 0 {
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
}
