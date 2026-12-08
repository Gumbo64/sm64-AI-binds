//! A Button Challenge (ABC) Princess's Secret Slide (PSS) Butt-Bounce Directives (`pssabc`):
//!
//!   1. `Tech::PssAbcButtBounce` — 0-new-A-press (0.5xA held, or strict 0xA with `PSS_ABC_NO_A=1`)
//!      butt-bounce -> `ACT_FREEFALL` (`actionTimer > 30 && pos[1] - floorHeight > 500`) ->
//!      `ACT_GROUND_POUND` onto the PSS `!` box (`[-6385, -4200, 5770]`) to collect star `(19, 0)`.
//!   2. `Tech::PssAbcBrakingHs` — 0-new-A-press braking hyperspeed setup on PSS (`ACT_BRAKING`
//!      on `SURFACE_CLASS_VERY_SLIPPERY` slopes, escaping with `B` into `ACT_MOVE_PUNCHING` ->
//!      `ACT_BEGIN_SLIDING` -> `ACT_BUTT_SLIDE`).
//!
//! Physics references (`sm64-port/src/game/`):
//! - `act_butt_slide_air` (`mario_actions_airborne.c:1469`):
//!     - `if (++m->actionTimer > 30 && m->pos[1] - m->floorHeight > 500.0f) -> ACT_FREEFALL`
//!     - `AIR_STEP_LANDED`: if `actionState == 0 && vel[1] < 0 && floor->normal.y >= 0.9848077f`:
//!       `vel[1] = -vel[1] / 2.0f; actionState = 1;` (the butt bounce!).
//!     - `ACT_BUTT_SLIDE_AIR` (`0x0300088E`) has `ACT_FLAG_CONTROL_JUMP_HEIGHT` (`1 << 25`), so
//!       holding `A` (`INPUT_A_DOWN`, 0.5xA) prevents `should_strengthen_gravity_for_jump_ascent`
//!       from quartering `vel[1]` when `vel[1] > 20.0f` after the bounce.
//!     - `AIR_STEP_HIT_WALL` -> `ACT_BACKWARD_AIR_KB` (wall bonk).
//! - `act_braking` (`mario_actions_moving.c:1048`):
//!     - `B_BUTTON` -> `ACT_MOVE_PUNCHING` -> `should_begin_sliding` -> `ACT_BEGIN_SLIDING`.
//! - PSS box (`levels/pss/areas/1/macro.inc.c:43`):
//!     - `macro_box_star_1` at `[-6385, -4200, 5770]`.
//!     - Raised platform floor `y = -4484`, surrounding room floor `y = -4587` (`ny = 1.0`).
//!     - Over the `-4587` floor, the `ACT_FREEFALL` threshold `pos[1] - floorHeight > 500`
//!       corresponds to `pos[1] > -4087` (113 units above the box center).

use std::sync::Arc;

use obrrt_core::buttons::{A_BUTTON, B_BUTTON, U_CBUTTONS, Z_TRIG};
use obrrt_core::layout::LEVEL_PSS;
use obrrt_core::{DenseKeep, Eta, GaBudget, GamePad, Mem, Objective, PadOverlay, Precision, St, frames_for};

use super::enabled;
use crate::extra::slides;

pub const ACT_BRAKING: u32 = 0x0400_0445;
pub const ACT_CROUCH_SLIDE: u32 = 0x0480_8459;
pub const ACT_BEGIN_SLIDING: u32 = 0x0000_0050;
pub const ACT_BUTT_SLIDE: u32 = 0x0084_0452;
pub const ACT_MOVE_PUNCHING: u32 = 0x0080_0457;
pub const ACT_FREEFALL: u32 = 0x0100_088C;
pub const ACT_FREEFALL_LAND: u32 = 0x0400_0471;
pub const ACT_BUTT_SLIDE_AIR: u32 = 0x0300_088E;
pub const ACT_GROUND_POUND: u32 = 0x0080_08A9;
pub const ACT_GROUND_POUND_LAND: u32 = 0x0080_023C;
pub const ACT_BACKWARD_AIR_KB: u32 = 0x0102_08B0;

/// Center of `macro_box_star_1` in PSS (`levels/pss/areas/1/macro.inc.c`).
pub const PSS_BOX_POS: [f32; 3] = [-6385.0, -4200.0, 5770.0];
/// Target point above the `!` box where `ACT_FREEFALL` + `Z` ground pound breaks it.
pub const PSS_BOX_ABOVE: [f32; 3] = [-6385.0, -4050.0, 5770.0];
/// Bruteforced release state from `psscorner.jamb_late_bounce_box_star.156f.mp4`
/// (`H Spd 253.475`, `vy -44`, `yaw 61679` -> max bounce at `(-6819,-4223,223)` -> `ACT_FREEFALL` 500.27u above floor).
pub const PSS_RELEASE_POS: [f32; 3] = [-6819.0, -3821.2, -1542.79];
/// Setup ledge & pinned stone-arch pillar for C-Up braking HSG (`sdfsdf.mp4`):
/// Enter `ACT_BRAKING` + C-Up facing `Yaw = 8192` (+45 deg NE) at `(2193, -1484, -930)`,
/// slide backwards SW into pillar at `(1480, -1828.66, -1644)` where `H Spd` grows `-0.1262 u/f` forever!
pub const PSS_HSG_LEDGE: [f32; 3] = [2193.5, -1483.8, -929.6];
/// East-edge drop-off point (`sdfsdf.mp4` f_0060..f_0090) where stepping 1u off `x = 2275`
/// into `ACT_FREEFALL`, pulling back, and landing with `Z` enters negative-speed `ACT_CROUCH_SLIDE`.
pub const PSS_HSG_EDGE: [f32; 3] = [2255.0, -1483.0, -760.0];
pub const PSS_HSG_PIN: [f32; 3] = [1480.0, -1828.66, -1644.0];
pub const PSS_HSG_YAW: i16 = 8192;

const BOUNCE_FLOOR_NY: f32 = 0.9848077;
const FREEFALL_HEIGHT_THRESH: f32 = 500.0;
const PSS_SLIDE_SPEED: f32 = 95.0;

// Mem::flags bits
const FLAG_INIT: u32 = 1 << 0;
const FLAG_PREV_BSA: u32 = 1 << 1;
const FLAG_BOUNCED: u32 = 1 << 2;
const FLAG_FREED_AFTER_BOUNCE: u32 = 1 << 3;
const FLAG_GP_OVER_BOX: u32 = 1 << 4;

fn strict_no_a() -> bool {
    obrrt_core::flags::var("PSS_ABC_NO_A").is_ok_and(|v| v != "0" && !v.is_empty())
}

/// Apply strict ABC A-button constraint:
/// - Default (0.5xA): hold `A_BUTTON` continuously (never release/re-press -> 0 new A presses).
/// - `PSS_ABC_NO_A=1` (strict 0xA): mask `A_BUTTON` off on every frame.
fn apply_abc_a_constraint(button: u16) -> u16 {
    if strict_no_a() {
        button & !A_BUTTON
    } else {
        button | A_BUTTON
    }
}

pub fn generate_level(b: &St, out: &mut Vec<Arc<dyn Objective>>) {
    if !enabled("pssabc") {
        return;
    }
    if PssAbcButtBounce::applies(b) {
        out.push(Arc::new(PssAbcButtBounce));
    }
    if PssAbcPillarPin::applies(b) {
        out.push(Arc::new(PssAbcPillarPin));
    }
    if PssAbcBrakingHs::applies(b) {
        out.push(Arc::new(PssAbcBrakingHs));
    }
}

// ---------------------------------------------------------------- 1. PssAbcButtBounce

pub struct PssAbcButtBounce;

impl PssAbcButtBounce {
    pub fn applies(s: &St) -> bool {
        s.zone() == (LEVEL_PSS as u16, 1) && !s.has_star(19, 0) && s.alive()
    }
}

impl Objective for PssAbcButtBounce {
    fn dense_keep(&self) -> DenseKeep {
        // Keep dense airborne frames so butt-bounce / freefall-transition states enter the archive.
        DenseKeep::Every { n: 4, air: true }
    }

    fn kind(&self) -> &'static str {
        "Tech::PssAbcButtBounce"
    }

    fn key(&self) -> String {
        "Tech::PssAbcButtBounce".into()
    }

    fn obj_weight(&self, b: &St) -> f64 {
        if Self::applies(b) { 32.0 } else { 0.0 }
    }

    fn base_criteria(&self, s: &St) -> bool {
        Self::applies(s)
    }

    fn precision(&self) -> Precision {
        Precision::Precise
    }

    fn ga_budget(&self) -> Option<GaBudget> {
        Some(GaBudget {
            population: 24,
            generations: 8,
            horizon: 850,
        })
    }

    fn pad_overlay(&self) -> Option<PadOverlay> {
        Some(PadOverlay::new(|traj, _pads, mut g| {
            g.button = apply_abc_a_constraint(g.button);

            if let Some(s) = traj.last() {
                // In ACT_BRAKING with hyperspeed, allow B to escape into ACT_MOVE_PUNCHING -> slide.
                // Outside ACT_BRAKING, mask accidental B punches on the entry ledge / flat floor
                // if A is held (otherwise ACT_MOVE_PUNCHING + A_DOWN triggers ACT_JUMP_KICK).
                if s.action == ACT_BRAKING && s.forward_vel.abs() > 80.0 {
                    // Let genome choose when to press B.
                } else if s.action != ACT_BUTT_SLIDE && s.action != ACT_BUTT_SLIDE_AIR {
                    // Avoid accidental jump-kick when holding A for 0.5xA.
                    if !strict_no_a() {
                        g.button &= !B_BUTTON;
                    }
                }

                // Ground-pound overlay: once in ACT_FREEFALL near the `!` box, press Z!
                // Note from `psscorner.jamb_late_bounce_box_star.156f.mp4`: Z at (-6476, -4322, 5768)
                // (hdist = 91u, y = -4322) works because ACT_GROUND_POUND's initial spin lifts Mario to y=-4212!
                let hd_box = s.hdist(PSS_BOX_POS);
                if s.action == ACT_FREEFALL && hd_box < 140.0 && s.pos[1] > PSS_BOX_POS[1] - 140.0 {
                    g.button |= Z_TRIG;
                } else if s.action == ACT_FREEFALL && hd_box >= 220.0 {
                    // Don't waste freefall height with an early ground pound away from the box.
                    g.button &= !Z_TRIG;
                }
            }
            g
        }))
    }

    fn eta(&self, s: &St, _start: &St, mem: &mut Mem) -> Eta {
        if s.has_star(19, 0) {
            return Eta::Done;
        }
        if s.level as u32 != LEVEL_PSS || !s.alive() || s.pos[1] < -5300.0 {
            return Eta::Lost;
        }

        // Mem layout:
        //   mem.f[0] = previous frame vel[1]
        //   mem.f[1] = peak post-bounce Y (initialized to -10000)
        //   mem.f[2] = peak post-bounce height above floor (pos[1] - floor_y)
        //   mem.f[3] = min hdist to box while in ACT_FREEFALL/ACT_GROUND_POUND above box
        if (mem.flags & FLAG_INIT) == 0 {
            mem.flags |= FLAG_INIT;
            mem.f[0] = s.vel[1] as f64;
            mem.f[1] = -10000.0;
            mem.f[2] = 0.0;
            mem.f[3] = 10000.0;
        }
        let prev_vy = mem.f[0] as f32;
        let prev_bsa = (mem.flags & FLAG_PREV_BSA) != 0;

        // Detect butt bounce: ACT_BUTT_SLIDE_AIR stays ACT_BUTT_SLIDE_AIR and vel[1] flips negative -> positive.
        if prev_bsa && s.action == ACT_BUTT_SLIDE_AIR && prev_vy < -5.0 && s.vel[1] > 5.0 {
            mem.flags |= FLAG_BOUNCED;
        }

        // Detect transition out of ACT_BUTT_SLIDE_AIR into ACT_FREEFALL (actionTimer > 30 && pos[1] - floor_y > 500).
        if prev_bsa && s.action == ACT_FREEFALL && (mem.flags & FLAG_BOUNCED) != 0 {
            mem.flags |= FLAG_FREED_AFTER_BOUNCE;
        }

        let above_floor = (s.pos[1] - s.floor_y).max(0.0);
        if (mem.flags & FLAG_BOUNCED) != 0 {
            if (s.pos[1] as f64) > mem.f[1] {
                mem.f[1] = s.pos[1] as f64;
            }
            if (above_floor as f64) > mem.f[2] {
                mem.f[2] = above_floor as f64;
            }
        }

        let hd_box = s.hdist(PSS_BOX_POS);
        if (s.action == ACT_GROUND_POUND || s.action == ACT_GROUND_POUND_LAND)
            && hd_box < 110.0
            && s.pos[1] > PSS_BOX_POS[1] - 40.0
        {
            mem.flags |= FLAG_GP_OVER_BOX;
        }
        if (s.action == ACT_FREEFALL || s.action == ACT_GROUND_POUND)
            && s.pos[1] > PSS_BOX_POS[1] - 40.0
            && (hd_box as f64) < mem.f[3]
        {
            mem.f[3] = hd_box as f64;
        }

        // Update previous-frame trackers.
        mem.f[0] = s.vel[1] as f64;
        if s.action == ACT_BUTT_SLIDE_AIR {
            mem.flags |= FLAG_PREV_BSA;
        } else {
            mem.flags &= !FLAG_PREV_BSA;
        }

        // Phase 4: Ground-pounding or freefalling right over the `!` box!
        if (mem.flags & FLAG_GP_OVER_BOX) != 0 {
            return Eta::Frames(frames_for(s.dist(PSS_BOX_POS)).min(25.0));
        }
        if (mem.flags & FLAG_FREED_AFTER_BOUNCE) != 0
            || (s.action == ACT_FREEFALL && s.pos[1] > PSS_BOX_POS[1] - 20.0 && hd_box < 1800.0)
        {
            let gp_bonus = if s.action == ACT_GROUND_POUND { 12.0 } else { 0.0 };
            let y_deficit = (PSS_BOX_ABOVE[1] - s.pos[1]).max(0.0) * 0.15;
            return Eta::Frames((frames_for(hd_box) + y_deficit as f64 - gp_bonus).max(1.0));
        }

        // Phase 3: Post-bounce ascent in ACT_BUTT_SLIDE_AIR -> reach the end-condition volume
        // (`action_timer > 30 && pos[1] - floor_y > 500.0`) while steering toward the `!` box!
        if (mem.flags & FLAG_BOUNCED) != 0 {
            let bonk_pen = if s.action == ACT_BACKWARD_AIR_KB { 120.0 } else { 0.0 };
            let h_deficit = (FREEFALL_HEIGHT_THRESH - above_floor).max(0.0) as f64;
            let t_deficit = (31u16.saturating_sub(s.action_timer)) as f64;
            let peak_bonus = ((mem.f[1] + 4587.0).max(0.0) * 0.08).min(60.0);
            let box_eta = frames_for(hd_box) * 0.5;
            return Eta::Frames(
                (35.0 + box_eta + h_deficit * 0.12 + t_deficit * 0.8 + bonk_pen - peak_bonus)
                    .max(5.0),
            );
        }

        // Phase 2: In the bottom stretch / box room (`z > 1800` or `y < -3600`):
        // Aim to be in ACT_BUTT_SLIDE_AIR with high speed & downward vy over a flat bounceable floor
        // (`floor_normal[1] >= 0.9848077`) WITHOUT freefalling early!
        let pr = slides::pss().progress(s.pos);
        if s.pos[2] > 1800.0 || (pr.remaining < 1600.0 && s.pos[1] < -3600.0) {
            let spd = s.vel[0].hypot(s.vel[2]);
            let speed_bonus = (spd.min(250.0) as f64) * 0.15;
            let bsa_bonus = if s.action == ACT_BUTT_SLIDE_AIR {
                // Reward staying in ACT_BUTT_SLIDE_AIR with strong downward vel[1] ready to bounce!
                18.0 + ((-s.vel[1]).clamp(0.0, 75.0) as f64) * 0.25
            } else if s.action == ACT_BUTT_SLIDE {
                8.0
            } else {
                0.0
            };
            let flat_bonus = if s.floor_normal[1] >= BOUNCE_FLOOR_NY { 6.0 } else { 0.0 };
            let bonk_pen = if s.action == ACT_BACKWARD_AIR_KB { 90.0 } else { 0.0 };
            let early_ff_pen = if s.action == ACT_FREEFALL && s.pos[1] <= PSS_BOX_POS[1] {
                60.0
            } else {
                0.0
            };
            let dist_term = frames_for(hd_box) * 0.65;
            return Eta::Frames(
                (110.0 + dist_term + bonk_pen + early_ff_pen - speed_bonus - bsa_bonus - flat_bonus)
                    .max(20.0),
            );
        }

        // Phase 1: Slide down PSS toward the bottom bounce zone while maximizing speed!
        let spd = s.vel[0].hypot(s.vel[2]);
        let speed_bonus = (spd.min(250.0) as f64) * 0.12;
        Eta::Frames(
            (((pr.remaining + 2.0 * pr.off) / PSS_SLIDE_SPEED) as f64 + 170.0 - speed_bonus)
                .max(80.0),
        )
    }

    fn success_value(&self) -> f64 {
        40.0
    }

    fn steer_target(&self, s: &St) -> Option<[f32; 3]> {
        let pr = slides::pss().progress(s.pos);
        if s.pos[2] > 2400.0 || (pr.remaining < 1200.0 && s.pos[1] < -3800.0) {
            Some(PSS_BOX_ABOVE)
        } else {
            Some(slides::pss().ahead(s.pos, 600.0))
        }
    }

    fn exists_in(&self, s: &St) -> bool {
        s.level as u32 == LEVEL_PSS && !s.has_star(19, 0)
    }
}

// ---------------------------------------------------------------- 2. PssAbcPillarPin

/// Dedicated Pinning Directive (`Tech::PssAbcPillarPin`, reproducing `sdfsdf.mp4`):
/// 1. Decelerate onto the flat `y = -1484` plateau (`x in [1456, 2275], z in [-965, 216]`).
/// 2. Step 1u off the east edge (`x = 2275`, `z ~ -760`) into `ACT_FREEFALL`, pull back with
///    negative `H Spd`, and land with `Z` into negative-speed `ACT_CROUCH_SLIDE`.
/// 3. Steer negative `ACT_CROUCH_SLIDE` to `Facing Yaw ~ 8192` (+45 deg NE) along the
///    `x - z = 3124` diagonal (`(2193, -1484, -930)`).
/// 4. Press C-Up (`U_CBUTTONS`) -> `ACT_BRAKING` (`mario_actions_moving.c:1502`), slide
///    backwards SW into the stone-arch pillar corner `(1480.0, -1828.6625, -1644.0)`,
///    and pin (`Spd Eff = 0%`) building unbounded negative speed (`-0.1262 u/f`).
pub struct PssAbcPillarPin;

impl PssAbcPillarPin {
    pub fn applies(s: &St) -> bool {
        s.zone() == (LEVEL_PSS as u16, 1)
            && !s.has_star(19, 0)
            && s.alive()
            && (-2100.0..-900.0).contains(&s.pos[1])
            && (1200.0..2450.0).contains(&s.pos[0])
            && s.forward_vel > -275.0
    }
}

impl Objective for PssAbcPillarPin {
    fn dense_keep(&self) -> DenseKeep {
        DenseKeep::Every { n: 4, air: true }
    }

    fn kind(&self) -> &'static str {
        "Tech::PssAbcPillarPin"
    }

    fn key(&self) -> String {
        "Tech::PssAbcPillarPin".into()
    }

    fn obj_weight(&self, b: &St) -> f64 {
        if Self::applies(b) { 34.0 } else { 0.0 }
    }

    fn base_criteria(&self, s: &St) -> bool {
        Self::applies(s)
    }

    fn precision(&self) -> Precision {
        Precision::Precise
    }

    fn ga_budget(&self) -> Option<GaBudget> {
        Some(GaBudget {
            population: 40,
            generations: 10,
            horizon: 260,
        })
    }

    fn pad_overlay(&self) -> Option<PadOverlay> {
        Some(PadOverlay::new(|traj, _pads, mut g| {
            g.button = apply_abc_a_constraint(g.button);
            if let Some(s) = traj.last() {
                let near_hsg = (-1920.0..-1400.0).contains(&s.pos[1]) && (1350.0..2350.0).contains(&s.pos[0]);
                // Once in ACT_BRAKING with negative speed near the slope/pillar, lock C-Up + neutral stick!
                if near_hsg && s.action == ACT_BRAKING && s.forward_vel < -2.0 {
                    return GamePad::new(apply_abc_a_constraint(U_CBUTTONS), 0, 0);
                }
                // Trigger ACT_CROUCH_SLIDE -> ACT_BRAKING via C-Up when aligned on diagonal x - z ~ 3124 & Yaw ~ 8192!
                let yaw_err = s.yaw.wrapping_sub(PSS_HSG_YAW).unsigned_abs();
                let diag_err = ((s.pos[0] - s.pos[2]) - 3124.0).abs();
                if near_hsg
                    && s.action == ACT_CROUCH_SLIDE
                    && s.forward_vel < -4.0
                    && yaw_err < 120
                    && diag_err < 22.0
                    && s.pos[2] < -900.0
                {
                    return GamePad::new(apply_abc_a_constraint(U_CBUTTONS), 0, 0);
                }
                // On ACT_FREEFALL_LAND with negative speed near the edge:
                // Hold neutral stick & NO Z for frames 1..3 so common_landing_cancels does NOT stop speed,
                // then on frame 4 (when ACT_FREEFALL_LAND transitions to ACT_WALKING and runs act_walking
                // on the SAME frame!), press fresh Z + stick West (-18000) to enter negative ACT_CROUCH_SLIDE!
                if s.action == ACT_FREEFALL_LAND && s.forward_vel < -0.5 && near_hsg {
                    let ff_frames = traj
                        .iter()
                        .rev()
                        .take_while(|st| st.action == ACT_FREEFALL_LAND)
                        .count();
                    if ff_frames >= 4 {
                        let rel = (-18000i16.wrapping_sub(s.cam_yaw)) as f32 * std::f32::consts::TAU / 65536.0;
                        let sx = (rel.sin() * 127.0).round().clamp(-127.0, 127.0) as i8;
                        let sy = (-rel.cos() * 127.0).round().clamp(-127.0, 127.0) as i8;
                        return GamePad::new(apply_abc_a_constraint(Z_TRIG), sx, sy);
                    } else {
                        return GamePad::new(apply_abc_a_constraint(0), 0, 0);
                    }
                }
                // During the 1u east-edge drop-off in ACT_FREEFALL: immediately pull full stick West/SW
                // (yaw = -20000) to reverse fv < 0 and snap back onto x < 2275!
                if s.action == ACT_FREEFALL
                    && (2250.0..2295.0).contains(&s.pos[0])
                    && (-1545.0..-1470.0).contains(&s.pos[1])
                    && (-950.0..-600.0).contains(&s.pos[2])
                {
                    let rel = (-20000i16.wrapping_sub(s.cam_yaw)) as f32 * std::f32::consts::TAU / 65536.0;
                    let sx = (rel.sin() * 127.0).round().clamp(-127.0, 127.0) as i8;
                    let sy = (-rel.cos() * 127.0).round().clamp(-127.0, 127.0) as i8;
                    return GamePad::new(apply_abc_a_constraint(0), sx, sy);
                }
            }
            g
        }))
    }

    fn eta(&self, s: &St, _start: &St, _mem: &mut Mem) -> Eta {
        if s.level as u32 != LEVEL_PSS || !s.alive() || s.pos[1] < -2200.0 {
            return Eta::Lost;
        }
        let d_pin = s.hdist(PSS_HSG_PIN);
        let neg_spd = -s.forward_vel;
        let yaw_err = s.yaw.wrapping_sub(PSS_HSG_YAW).unsigned_abs() as f64 / 32768.0;

        // Success: pinned at (1480, -1828.66, -1644) in ACT_BRAKING with <= -70 speed!
        if s.action == ACT_BRAKING && d_pin < 35.0 && neg_spd >= 70.0 {
            return Eta::Done;
        }

        // Phase 4: Sliding backwards in ACT_BRAKING toward pillar (1480, -1828.66, -1644)
        if s.action == ACT_BRAKING && neg_spd > 2.0 && d_pin < 1250.0 {
            let spd_rem = (70.0 - neg_spd).max(0.0) as f64;
            return Eta::Frames((d_pin as f64 * 0.03 + spd_rem * 0.45 + yaw_err * 25.0 + 1.0).max(1.0));
        }

        // Phase 3: Negative-speed ACT_CROUCH_SLIDE on plateau -> align Yaw ~ 8192 & x - z ~ 3124
        if s.action == ACT_CROUCH_SLIDE && neg_spd > 2.0 {
            let diag_err = ((s.pos[0] - s.pos[2]) - 3124.0).abs() as f64;
            let z_rem = (s.pos[2] - (-930.0)).max(0.0) as f64;
            return Eta::Frames((28.0 + yaw_err * 30.0 + diag_err * 0.03 + z_rem * 0.04).max(15.0));
        }

        // Phase 2.5: Landed from edge drop-off in ACT_FREEFALL_LAND with negative fv anywhere on the plateau
        // z in [-960, 215], facing East/NE (yaw 4000..22000) -> Z immediately enters negative ACT_CROUCH_SLIDE!
        if s.action == ACT_FREEFALL_LAND
            && neg_spd > 0.5
            && (-1500.0..-1470.0).contains(&s.pos[1])
            && (-960.0..215.0).contains(&s.pos[2])
            && (4000..=22000).contains(&s.yaw)
        {
            return Eta::Frames((35.0_f64 - neg_spd.min(10.0) as f64 * 0.3).max(32.0));
        }

        // Phase 2: 1-unit ledge drop-off at east edge (x ~ 2275, z in [-950, -650]) facing East/NE (yaw 4000..22000).
        // CRITICAL (`sdfsdf.mp4` f_0060..f_0080): must step off GENTLY (fv <= 2.5) and immediately pull back
        // to negative fv so Mario lands back on x < 2275 instead of flying off into the void!
        if s.action == ACT_FREEFALL
            && (2255.0..2284.0).contains(&s.pos[0])
            && (-1510.0..-1470.0).contains(&s.pos[1])
            && (-950.0..-650.0).contains(&s.pos[2])
            && (4000..=22000).contains(&s.yaw)
            && s.forward_vel < 3.0
        {
            let fv_term = if s.forward_vel < 0.0 {
                -((-s.forward_vel).min(12.0) as f64 * 1.2)
            } else {
                s.forward_vel as f64 * 6.0
            };
            return Eta::Frames((55.0_f64 + fv_term).max(36.0));
        }

        // Phase 1: Reach east-edge setup point (2255, -1483, -760) slowly on the flat plateau
        let d_edge = s.hdist(PSS_HSG_EDGE) as f64;
        let on_plat = (1460.0..2285.0).contains(&s.pos[0])
            && (-1495.0..-1470.0).contains(&s.pos[1])
            && (-960.0..210.0).contains(&s.pos[2]);
        let spd_pen = if on_plat { (s.forward_vel.abs() - 12.0).max(0.0) as f64 * 0.5 } else { s.forward_vel.abs() as f64 * 0.35 };
        Eta::Frames((65.0 + d_edge * 0.04 + spd_pen).max(45.0))
    }

    fn success_value(&self) -> f64 {
        36.0
    }

    fn steer_target(&self, s: &St) -> Option<[f32; 3]> {
        if s.action == ACT_BRAKING {
            Some(PSS_HSG_PIN)
        } else if s.action == ACT_CROUCH_SLIDE && s.forward_vel < -2.0 {
            Some(PSS_HSG_LEDGE)
        } else {
            Some(PSS_HSG_EDGE)
        }
    }

    fn exists_in(&self, s: &St) -> bool {
        s.level as u32 == LEVEL_PSS && !s.has_star(19, 0)
    }
}

// ---------------------------------------------------------------- 3. PssAbcBrakingHs

/// C-Up Braking Hyperspeed Directive (`sdfsdf.mp4`):
/// Guides Mario to the setup ledge `(2193, -1484, -930)` facing `Yaw = 8192` (+45 deg NE),
/// enters `ACT_BRAKING` + C-Up (`U_CBUTTONS`), slides backwards SW into the stone-arch pillar
/// at `(1480, -1828.66, -1644)`, and builds unbounded negative `forward_vel` (`-0.1262 u/f`).
pub struct PssAbcBrakingHs;

impl PssAbcBrakingHs {
    pub fn applies(s: &St) -> bool {
        s.zone() == (LEVEL_PSS as u16, 1)
            && !s.has_star(19, 0)
            && s.alive()
            && s.pos[1] > -2400.0
            && s.pos[1] < 0.0
            && s.forward_vel.abs() < 260.0
    }
}

impl Objective for PssAbcBrakingHs {
    fn dense_keep(&self) -> DenseKeep {
        DenseKeep::Every { n: 5, air: false }
    }

    fn kind(&self) -> &'static str {
        "Tech::PssAbcBrakingHs"
    }

    fn key(&self) -> String {
        "Tech::PssAbcBrakingHs".into()
    }

    fn obj_weight(&self, b: &St) -> f64 {
        if Self::applies(b) { 28.0 } else { 0.0 }
    }

    fn base_criteria(&self, s: &St) -> bool {
        Self::applies(s)
    }

    fn precision(&self) -> Precision {
        Precision::Precise
    }

    fn ga_budget(&self) -> Option<GaBudget> {
        Some(GaBudget {
            population: 28,
            generations: 8,
            horizon: 300,
        })
    }

    fn pad_overlay(&self) -> Option<PadOverlay> {
        Some(PadOverlay::new(|traj, _pads, mut g| {
            g.button = apply_abc_a_constraint(g.button);
            if let Some(s) = traj.last() {
                // Trigger ACT_CROUCH_SLIDE -> ACT_BRAKING via C-Up (`mario_actions_moving.c:1502`)
                // when crouch-sliding backwards on the setup plateau, and lock C-Up + neutral stick
                // once in ACT_BRAKING so Mario slides straight into (1480, -1828.66, -1644)!
                let near_hsg = s.hdist(PSS_HSG_PIN) < 1200.0 && (-1900.0..-1400.0).contains(&s.pos[1]);
                if near_hsg
                    && ((s.action == ACT_BRAKING && s.forward_vel < -2.0)
                        || (s.action == ACT_CROUCH_SLIDE && s.forward_vel < -4.0 && s.pos[2] < -880.0))
                {
                    return GamePad::new(apply_abc_a_constraint(U_CBUTTONS), 0, 0);
                }
            }
            g
        }))
    }

    fn eta(&self, s: &St, _start: &St, _mem: &mut Mem) -> Eta {
        if s.level as u32 != LEVEL_PSS || !s.alive() || s.pos[1] < -2600.0 {
            return Eta::Lost;
        }
        let d_pin = s.hdist(PSS_HSG_PIN);
        let spd = -s.forward_vel; // negative forward_vel grows unboundedly while pinned
        if s.action == ACT_BRAKING && d_pin < 60.0 && spd >= 80.0 {
            return Eta::Done;
        }
        if s.action == ACT_BRAKING && s.forward_vel < -2.0 && d_pin < 1100.0 {
            // Sliding backwards into the pillar or pinned building speed!
            let yaw_err = (s.yaw.wrapping_sub(PSS_HSG_YAW)).unsigned_abs() as f64 / 32768.0;
            let spd_rem = (80.0 - spd).max(0.0) as f64;
            return Eta::Frames((d_pin as f64 * 0.04 + spd_rem * 0.6 + yaw_err * 30.0 + 2.0).max(1.0));
        }
        let d_ledge = s.dist(PSS_HSG_LEDGE);
        Eta::Frames((frames_for(d_ledge) + 80.0).max(20.0))
    }

    fn success_value(&self) -> f64 {
        24.0
    }

    fn steer_target(&self, s: &St) -> Option<[f32; 3]> {
        if s.action == ACT_BRAKING {
            Some(PSS_HSG_PIN)
        } else {
            Some(PSS_HSG_LEDGE)
        }
    }

    fn exists_in(&self, s: &St) -> bool {
        s.level as u32 == LEVEL_PSS && !s.has_star(19, 0)
    }
}
