//! `Tech::Lblj` (`lblj`): the lobby backwards long jump past the 8-star
//! door, the only way to Bowser in the Dark World (and key 1) with fewer
//! than 8 stars.
//!
//! The mechanism (decomp):
//! - The 8-star door is two `bhvStarDoor`s at (-2706, 512, -1409) and
//!   (-2598, 512, -1517), yaw 45° (levels/castle_inside/script.c:23–24), on
//!   the 512 landing left of the main stairs. interact_door opens it only
//!   with `numStars >= 8` (interaction.c). The corridor behind it runs along
//!   the door's normal to `bhvCastleFloorTrap` at (-5513, 717, -4324)
//!   (script.c:253), which opens when Mario stands on it, whatever his stars
//!   (castle_floor_trap.inc.c), and drops him into the BitDW warp.
//! - A long jump multiplies forward speed by 1.5 and caps it only above +48
//!   (set_mario_action_airborne, mario.c "(BLJ's)"); air drag below -16 is
//!   only +2 a frame (update_air_without_turn, mario_actions_airborne.c). On
//!   ACT_LONG_JUMP_LAND, A with Z held long-jumps again
//!   (act_long_jump_land, sLongJumpLandAction; the US build has no Shindou
//!   reset). If a rising floor (stairs, a slope) or a ceiling ends each
//!   backwards long jump within a frame or two, the speed grows ×1.5 a jump.
//!   Mario moves in quarter steps of vel/4 (mario_step.c), so at a few
//!   hundred units a frame he passes through the door's collision.
//!
//! The objective: from lobby states in front of the door with fewer than 8
//! stars, end up in the corridor behind it (a new place) or in BitDW. The
//! hints only make the BLJ available, the GA does the rest: in a long jump
//! or its landing the stick is held back (away from Mario's facing) and A+Z
//! come on alternate frames (a press needs a release; Z must be down for A
//! to count on the landing). Elsewhere the steer target is the trap floor
//! and no button is suggested (Z in most air actions would ground-pound).
//! The ETA is blj::build_eta (the setup, then the x1.5 re-jumps left to
//! blj::CHAIN_SPEED), so a walk earns nothing. Success
//! needs a chain built in the trajectory: a chain at blj::CHAIN_SPEED (the
//! hand-off to Tech::HyperWalk), or the corridor / BitDW once a chain
//! reached blj::CHAIN_BUILT.

use obrrt_core::buttons::{A_BUTTON, Z_TRIG};
use obrrt_core::layout::{ACT_FLAG_MOVING, LEVEL_CASTLE};
use obrrt_core::{Eta, GamePad, Mem, Objective, PadOverlay, Precision, St, frames_for};

use super::blj;

const LEVEL_BITDW: u16 = 17;

/// Midpoint of the 8-star door pair.
const DOOR: [f32; 3] = [-2652.0, 512.0, -1463.0];
/// The door's front normal (yaw 45°): towards the lobby; behind is -N.
const N: [f32; 2] = [std::f32::consts::FRAC_1_SQRT_2, std::f32::consts::FRAC_1_SQRT_2];
/// The BitDW entry: the warp under the trap floor (warps/table.rs "bitdw").
const TRAP: [f32; 3] = [-5513.0, 512.0, -4324.0];
/// Lobby left-wing stairs LBLJ launch pose: run up 40u along `LBLJ_YAW` (+6°, facing +Z)
/// from `pre` (-2083, 0, 425), crouch-slide long-jump onto the rising left stairs
/// (`y = 0 -> 26 -> ... -> 205`), build <= -260 speed, fly onto the y=512 landing, and
/// glide straight through the 8-star door into the BitDW corridor.
const LBLJ_START: [f32; 3] = [-2079.0, 0.0, 465.0];
const LBLJ_YAW: i32 = 1106;
const LBLJ_STAIRS: [f32; 3] = [-2273.0, 26.0, 316.0];
const LBLJ_JUMP_YAW: i32 = -22500; // -124°: lands at (-2264, 0, 331) with fv ~ -16 right on the bottom stair riser!
const LBLJ_STAIR_YAW: i32 = -24576; // -135° diagonal straight up the lobby left-wing staircase
const LBLJ_STOP_SPEED: f32 = 260.0;
const ACT_IDLE_LBLJ: u32 = 0x0C40_0201;
/// Base states: within this (horizontal) of the door, in front of it.
const BASE_RADIUS: f32 = 4500.0;

fn pre_point(start: [f32; 3], yaw: i32, run_up: f32) -> [f32; 3] {
    let r = yaw as f32 * std::f32::consts::TAU / 65536.0;
    [start[0] - run_up * r.sin(), start[1], start[2] - run_up * r.cos()]
}

fn yaw_to_pt(a: [f32; 3], b: [f32; 3]) -> i32 {
    ((b[0] - a[0]).atan2(b[2] - a[2]) * 32768.0 / std::f32::consts::PI) as i32
}

fn yaw_err(a: i32, b: i32) -> u16 {
    ((a - b) as i16).unsigned_abs()
}

fn stick_tilt_yaw(s: &St, yaw: i32, tilt: f32) -> (i8, i8) {
    let rel = (yaw - s.cam_yaw as i32) as f32 * std::f32::consts::TAU / 65536.0;
    let t = (tilt - 6.0).max(0.0);
    let raw = |v: f32| if v.abs() < 0.5 { 0 } else { (v + 6.0 * v.signum()).round().clamp(-127.0, 127.0) as i8 };
    (raw(t * rel.sin()), raw(-t * rel.cos()))
}

fn lblj_overlay() -> PadOverlay {
    let pre = pre_point(LBLJ_START, LBLJ_YAW, 40.0);
    // Pause-buffer eligible on the short lobby stairs once speed >= 180u/f.
    super::pausebuf::maybe_min(PadOverlay::keyed(move |traj, played, genome| {
        let s = traj.last().unwrap();
        // Stage 1: pose at `pre` facing `LBLJ_YAW` (same crisp setup as `staged_overlay_custom`).
        let mid_chain = blj::long_jumping(&traj[0])
            && traj[0].forward_vel < 0.0
            && yaw_err(traj[0].yaw as i32, LBLJ_YAW) < 0x1000;
        let pose_idx = if mid_chain {
            Some(0)
        } else {
            traj.iter().position(|t| {
                t.controllable()
                    && t.action == ACT_IDLE_LBLJ
                    && t.hdist(pre) < 35.0
                    && yaw_err(t.yaw as i32, LBLJ_YAW) < 0x500
            })
        };
        let Some(k) = pose_idx else {
            let d = s.hdist(pre);
            let arrived = traj.iter().any(|t| t.hdist(pre) < 22.0);
            if !arrived && d > 120.0 {
                return (genome, false);
            }
            if s.action == ACT_IDLE_LBLJ && d < 35.0 {
                if yaw_err(s.yaw as i32, LBLJ_YAW) < 0x280 {
                    return (GamePad::new(0, 0, 0), false);
                }
                let (x, y) = stick_tilt_yaw(s, LBLJ_YAW, 24.0);
                return (GamePad::new(0, x, y), false);
            }
            if arrived && (s.action & ACT_FLAG_MOVING != 0 || s.action != ACT_IDLE_LBLJ) {
                return (GamePad::new(0, 0, 0), false);
            }
            let tilt = if d > 220.0 { 127.0 } else { (127.0 * d / 220.0).clamp(40.0, 127.0) };
            let (x, y) = stick_tilt_yaw(s, yaw_to_pt(s.pos, pre), tilt);
            return (GamePad::new(0, x, y), false);
        };

        // Stage 2: run-up -> crouch-slide -> diagonal first long jump -> diagonal stair chain -> glide through 8* door!
        let sub_traj = &traj[k..];
        let sub_played = &played[k.min(played.len())..];
        let held_a = sub_played.last().is_some_and(|p| p.button & A_BUTTON != 0);
        let held_z = sub_played.last().is_some_and(|p| p.button & Z_TRIG != 0);
        let begun = mid_chain || sub_traj.iter().any(|t| t.action == blj::ACT_LONG_JUMP);
        let landed = mid_chain || sub_traj.iter().any(|t| t.action == blj::ACT_LONG_JUMP_LAND);
        let ga_turn = genome.stick_x as i32 * 0x0e00 / 127; // ±20° GA fine-tuning

        if s.action == blj::ACT_LONG_JUMP && begun {
            if !landed {
                // First long jump: pull strongly into (-X, -Z) so Mario lands squarely on the bottom left stairs!
                let aim_yaw = LBLJ_JUMP_YAW + (genome.stick_x as i32 * 0x0a00 / 127);
                let (x, y) = stick_tilt_yaw(s, aim_yaw, 127.0);
                return (GamePad::new(Z_TRIG, x, y), true);
            }
            if -s.forward_vel >= 240.0 {
                // Launched off the top of the stairs at high speed: pull straight back (-yaw) onto the y=512 landing!
                let aim_yaw = s.yaw as i32 + 0x8000 + (genome.stick_x as i32 * 0x0600 / 127);
                let (x, y) = stick_tilt_yaw(s, aim_yaw, 127.0);
                return (GamePad::new(Z_TRIG, x, y), true);
            }
            // Mid-chain air frame on the stairs: keep pulling diagonally up the 45° staircase.
            let (x, y) = stick_tilt_yaw(s, LBLJ_STAIR_YAW + ga_turn, 127.0);
            return (GamePad::new(Z_TRIG, x, y), false);
        }

        if s.action == blj::ACT_LONG_JUMP_LAND && begun {
            // ACT_LONG_JUMP_LAND lasts 6 frames (0..4 accept A to re-long-jump).
            // Let the GA wait 1-2 neutral-stick slide frames across each 36u stair tread
            // before pressing A right at the next riser, so every re-jump lands same-frame!
            let since_press = sub_played.iter().rev().take_while(|p| p.button & A_BUTTON == 0).count();
            let landed_for = sub_traj
                .iter()
                .rev()
                .take(since_press)
                .take_while(|t| t.action == blj::ACT_LONG_JUMP_LAND)
                .count();
            let ga_wants_a = genome.button & A_BUTTON != 0 || genome.stick_y >= 0;
            let press = s.forward_vel < 0.0
                && -s.forward_vel < LBLJ_STOP_SPEED
                && !held_a
                && (ga_wants_a || landed_for >= 4);
            if press {
                // Aim diagonally up the 45° left stairs (`-135°`, ±20° GA) so each jump lands on the next rising step!
                let (x, y) = stick_tilt_yaw(s, LBLJ_STAIR_YAW + ga_turn, 127.0);
                return (GamePad::new(Z_TRIG | A_BUTTON, x, y), true);
            }
            // Between presses or once past `LBLJ_STOP_SPEED` (on y=512 landing): neutral stick glides with zero friction!
            return (GamePad::new(Z_TRIG, 0, 0), true);
        }

        if begun {
            // Exited long-jump states (e.g. clipped behind door or broke chain): let genome steer!
            return (genome, false);
        }

        if s.action == blj::ACT_CROUCH_SLIDE {
            let (x, y) = stick_tilt_yaw(s, LBLJ_JUMP_YAW + (genome.stick_x as i32 * 0x0a00 / 127), 127.0);
            return (GamePad::new(Z_TRIG | if held_a { 0 } else { A_BUTTON }, x, y), true);
        }

        // Short 40u run-up along `LBLJ_YAW` from `pre`, then Z to crouch-slide!
        let (x, y) = stick_tilt_yaw(s, LBLJ_YAW, 127.0);
        let z = s.forward_vel >= 10.5 && s.hdist(pre) > 20.0 && !held_z;
        (GamePad::new(if z { Z_TRIG } else { 0 }, x, y), false)
    }), 180.0)
}

/// Signed distance of `p` past the door plane, into the corridor
/// (negative in the lobby), and its offset across the corridor.
fn behind(p: [f32; 3]) -> (f32, f32) {
    let (dx, dz) = (p[0] - DOOR[0], p[2] - DOOR[2]);
    (-(dx * N[0] + dz * N[1]), dx * N[1] - dz * N[0])
}

fn in_lobby(s: &St) -> bool {
    s.level as u32 == LEVEL_CASTLE && s.area == 1
}

/// Whether `s` is in the corridor behind the 8-star door: past the door
/// plane by more than its thickness, within the corridor's width (about
/// ±360, castle_inside area 1 collision) and on its floor level, up to the
/// trap floor. The BoB room and the rest of the lobby's left wing are also
/// behind the plane but far off the corridor's axis.
pub fn behind_door(s: &St) -> bool {
    let (along, across) = behind(s.pos);
    in_lobby(s) && (150.0..4600.0).contains(&along) && across.abs() < 600.0 && s.pos[1] > 400.0
}

pub struct Lblj;

impl Lblj {
    /// Lobby states in front of the door with fewer than 8 stars (with 8
    /// the door just opens) and no key yet.
    pub fn start(s: &St) -> bool {
        in_lobby(s)
            && s.stars < 8
            && s.keys == 0
            && s.pos[0] > -3100.0
            && s.pos[1] > -60.0
            && s.pos[1] < 600.0
            && behind(s.pos).0 < 0.0
            && s.hdist(DOOR) < BASE_RADIUS
    }
}

impl Objective for Lblj {
    /// Dense adds (`OBRRT_DENSE_EVERY=obj`): technique setups are frame-precise: every state, mid-air too.
    fn dense_keep(&self) -> obrrt_core::DenseKeep {
        obrrt_core::DenseKeep::Every { n: 1, air: true }
    }
    fn kind(&self) -> &'static str {
        "Tech::Lblj"
    }
    fn key(&self) -> String {
        "Tech::Lblj".to_string()
    }
    fn obj_weight(&self, b: &St) -> f64 {
        if Lblj::start(b) { 12.0 } else { 0.0 }
    }
    fn base_criteria(&self, s: &St) -> bool {
        Lblj::start(s)
    }
    fn ga_budget(&self) -> Option<obrrt_core::GaBudget> {
        Some(obrrt_core::GaBudget { population: 24, generations: 6, horizon: 240 })
    }
    fn eta(&self, s: &St, _start: &St, mem: &mut Mem) -> Eta {
        if s.level == LEVEL_BITDW || (behind_door(s) && s.alive()) {
            return Eta::Done;
        }
        if !in_lobby(s) || !s.alive() {
            return Eta::Lost;
        }
        let sp = blj::chain_step(s, mem);
        let pre = pre_point(LBLJ_START, LBLJ_YAW, 40.0);
        // Quarter-step door-clip physics: 4 Q-steps per frame must carry Mario's
        // normal projection past the 8-star door collision plane (`v_perp >= 260`,
        // i.e. `q_perp >= 65u` per Q-step) while facing within `±0x1200` of `LBLJ_YAW`.
        let err = yaw_err(s.yaw as i32, LBLJ_YAW);
        let (along, across) = behind(s.pos);
        if blj::long_jumping(s) && s.forward_vel <= -15.0 {
            if err >= 0x1800 {
                // Wrong facing angle (e.g. +55° into the west wall): don't reward speed.
                return Eta::Frames(frames_for(s.hdist(pre)) + 90.0);
            }
            let cos_align = ((err as f32) * std::f32::consts::TAU / 65536.0).cos().max(0.25);
            let v_perp = (-s.forward_vel) * cos_align;
            let v_clip = 260.0f32;
            let pumps = if v_perp >= v_clip {
                0.0
            } else {
                ((v_clip / v_perp).ln() / 1.498f32.ln()).max(0.0) as f64
            };
            let rem_along = (250.0 - along).max(0.0);
            let travel_f = (rem_along / v_perp.max(v_clip)) as f64;
            let dy = (512.0 - s.pos[1]).max(0.0) as f64;
            let lat_pen = (across.abs() - 450.0).max(0.0) as f64 / 40.0;
            let yaw_pen = (err as f64) / 800.0;
            let ready_pen = if sp >= 150.0 && err < 0x1200 { 0.0 } else { 4.0 };
            return Eta::Frames(2.0 * pumps + travel_f + dy / 40.0 + lat_pen + yaw_pen + ready_pen);
        }
        Eta::Frames(blj::build_eta(s, Some(pre), 260.0) + 35.0)
    }
    fn pad_overlay(&self) -> Option<PadOverlay> {
        Some(lblj_overlay())
    }
    fn precision(&self) -> Precision {
        Precision::Precise
    }
    fn kinship(&self) -> u32 {
        10
    }
    fn success_value(&self) -> f64 {
        15.0
    }
    fn steer_target(&self, s: &St) -> Option<[f32; 3]> {
        let pre = pre_point(LBLJ_START, LBLJ_YAW, 40.0);
        if !blj::long_jumping(s) && s.forward_vel > -80.0 && s.hdist(pre) > 80.0 {
            return Some(pre);
        }
        if blj::long_jumping(s) && s.forward_vel > -20.0 && s.pos[1] < 260.0 {
            return Some(LBLJ_STAIRS);
        }
        if blj::long_jumping(s) && s.pos[1] < 230.0 {
            return Some(TRAP);
        }
        Some(blj::steer(s, TRAP))
    }
    fn steer_button(&self, s: &St) -> u16 {
        blj::button(s)
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn st(action: u32, pos: [f32; 3], fv: f32, vy: f32) -> St {
        St {
            frame: 0,
            pos,
            vel: [0.0, vy, 0.0],
            forward_vel: fv,
            slide_vel: [0.0; 2],
            yaw: LBLJ_YAW as i16,
            pitch: 0,
            angle_vel: [0; 3],
            water_level: -11000,
            cam_yaw: 0, cam_selection: 0, cam_movement_flags: 0,
            action,
            mario_flags: 0,
            holding: false,
            invinc_timer: 0, holp: [0.; 3],
            held_slot: None, held_radius: 0.0,
            red_coins: 0,
            level: LEVEL_CASTLE as u16,
            area: 1,
            act: 1,
            course: 0,
            stars: 1,
            keys: 0,
            coins: 0,
            lives: 4,
            health: 0x880,
            play_mode: 0,
            delayed_warp_op: 0,
            delayed_warp_timer: 0,
            transition: 0,
            dialog: -1,
            dialog_choice: false,
            menu_line: 0,
            menu_mode: -1,
            act_select: false,
            act_init: 0,
            act_cursor: 0,
            dialog_state: 0,
            dialog_last_page: false,
            menu_timer: 0,
            floor_y: pos[1],
            ceil_y: 20000.0,
            floor_type: 0,
            floor_normal: [0.0, 1.0, 0.0],
            ceil_normal: [0.0; 3],
            floor_obj: None,
            ceil_obj: None,
            floor_obj_vy: None,
            floor_obj_y: None,
            squish_timer: 0,
            action_timer: 0, action_state: 0, prev_action: 0, cannon_base_yaw: None, cap_timer: 0,
            wall_normal: None,
            course_stars: [0; 25],
            save_flags: 0,
            ttc_speed: 0, rng_seed: 0, global_timer: 0, time_stop: 0, prev_button: 0,
            objects: None,
        }
    }

    const IDLE: u32 = 0x0C40_0201;

    /// A riser chain in front of the door: ETA falls as backwards speed builds,
    /// and returns `Done` once past the 8-star door into the BitDW corridor.
    #[test]
    fn chain_eta_falls_then_done() {
        let p = pre_point(LBLJ_START, LBLJ_YAW, 40.0);
        let mut traj = vec![st(IDLE, p, 0.0, 0.0), st(blj::ACT_CROUCH_SLIDE, p, 12.0, 0.0), st(blj::ACT_LONG_JUMP, p, 18.0, 30.0)];
        let mut v = -16.0f32;
        while v > -260.0 {
            traj.push(st(blj::ACT_LONG_JUMP_LAND, p, v, 0.0));
            v *= 1.5;
            traj.push(st(blj::ACT_LONG_JUMP, p, v, 30.0));
        }
        traj.push(st(blj::ACT_LONG_JUMP_LAND, [-2900.0, 512.0, -1750.0], -270.0, 0.0));
        assert!(Lblj::start(&traj[0]));
        let mut mem = Mem::default();
        let etas: Vec<Eta> = traj.iter().map(|s| Lblj.eta(s, &traj[0], &mut mem)).collect();
        let done = etas.iter().position(|e| e.done()).expect("met");
        assert!(behind_door(&traj[done]));
        for w in etas[..done].windows(2) {
            assert!(w[1].frames() <= w[0].frames() + 1e-3, "{etas:?}");
        }
    }
}
