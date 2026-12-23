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

/// `C7_Arch1_W` Upper-Band Pin corner (`W[517/518]` x `Arch 1 W` pillar):
/// `21°`-wide pin cone `theta in [-145.5°, -124.5°]` (`v_min = max(200/|sin|, 200/|cos|)`,
/// `282.5 u/f` @ `-135°`), charging `+0.1262 u/f/f` to `303..320 u/f` before `B` -> `ACT_BSA` -> Star 9.
pub const PSS_C7_PIN: [f32; 3] = [1480.0, -1942.6, -2786.2];
/// Flat Plat 1 SE / Arch 2 East redirect staging zone (`F[653]` SE -> `F[587]` steep ramp / `W[627/628]`).
pub const PSS_PLAT1_SE: [f32; 3] = [2180.0, -1484.0, -960.0];
/// Tunnel mouth target for SW void-cut flights (`ACT_BSA` / `ACT_SLIDE_KICK` from `C7_Arch1_W` or `Arch 1 W`).
pub const PSS_TUNNEL_MOUTH: [f32; 3] = [-6350.0, -3700.0, -1778.0];
pub const ACT_WALKING: u32 = 0x0400_0440;
pub const ACT_DECELERATING: u32 = 0x0400_044A;
pub const ACT_SLIDE_KICK: u32 = 0x0180_08AA;

pub fn generate_level(b: &St, out: &mut Vec<Arc<dyn Objective>>) {
    if !enabled("pssabc") {
        return;
    }
    if PssAbcButtBounce::applies(b) {
        out.push(Arc::new(PssAbcButtBounce));
    }
    if PssAbcC7Pin::applies(b) {
        out.push(Arc::new(PssAbcC7Pin));
    }
    if PssSuperFunnelMouth::applies(b) {
        out.push(Arc::new(PssSuperFunnelMouth));
    }
    if PssCurbTopRelaunch::applies(b) {
        out.push(Arc::new(PssCurbTopRelaunch));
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
            horizon: 260,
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

        // Detect butt bounce: ACT_BUTT_SLIDE_AIR stays ACT_BUTT_SLIDE_AIR and vel[1] flips negative -> positive,
        // OR Mario starts/continues in ACT_BUTT_SLIDE_AIR with action_state >= 1 (post-bounce).
        if (prev_bsa && s.action == ACT_BUTT_SLIDE_AIR && prev_vy < -5.0 && s.vel[1] > 5.0)
            || (s.action == ACT_BUTT_SLIDE_AIR && s.action_state >= 1)
        {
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
            let peak_clr = mem.f[2].max(above_floor as f64);
            let h_deficit = (FREEFALL_HEIGHT_THRESH as f64 - peak_clr).max(0.0);
            let t_deficit = (31u16.saturating_sub(s.action_timer)) as f64;
            let peak_bonus = (peak_clr * 0.09).min(48.0);
            let box_eta = frames_for(hd_box) * 0.45;
            return Eta::Frames(
                (40.0 + box_eta + h_deficit * 0.18 + t_deficit * 0.8 + bonk_pen - peak_bonus)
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

        // Phase 1.5: High-speed SW void-cut flight from Arch 1 W / C7_Arch1_W / Arch 2 W toward Tunnel mouth!
        // Do not penalize `pr.off` while cutting across the open void in ACT_BSA / ACT_FREEFALL / ACT_SLIDE_KICK.
        let spd = s.vel[0].hypot(s.vel[2]);
        if s.pos[0] < 1455.0
            && s.pos[2] <= 1800.0
            && spd >= 215.0
            && (s.action == ACT_BUTT_SLIDE_AIR || s.action == ACT_FREEFALL || s.action == ACT_SLIDE_KICK)
        {
            let hd_tun = s.hdist(PSS_TUNNEL_MOUTH);
            let bonk_pen = if s.action == ACT_BACKWARD_AIR_KB { 90.0 } else { 0.0 };
            let bsa_bonus = if s.action == ACT_BUTT_SLIDE_AIR { 16.0 } else { 6.0 };
            let speed_bonus = (spd.min(330.0) as f64) * 0.14;
            return Eta::Frames(
                (95.0 + (hd_tun as f64) / 260.0 + bonk_pen - bsa_bonus - speed_bonus).max(30.0),
            );
        }

        // Phase 1: Slide down PSS toward the bottom bounce zone while maximizing speed!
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
        } else if s.pos[0] < 1455.0 && s.vel[0].hypot(s.vel[2]) >= 215.0 {
            Some(PSS_TUNNEL_MOUTH)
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


// ---------------------------------------------------------------- 4. PssAbcC7Pin

/// Forward `C7_Arch1_W` Upper-Band Pin & Direct `W[517/518]` Wall-Pierce Directive:
/// - Guides Mario from real Frame-0 states outside the cone (`Plat 2`, `Plat 1`, `Arch 2`,
///   `Straightaway`) into `C7_Arch1_W` `(1480.0, -1942.6, -2786.2)` inside its widened `21°`
///   upper-band pin cone (`theta in [-145.5°, -124.5°]`, `v_min = max(200/|sin|, 200/|cos|)`)
///   OR directly through `W[517/518]` (`theta in [-160°, -100°]`, `pos.x < 1455`) into SW void flight.
/// - Once in `ACT_BRAKING` inside the cone or pinned at `C7_Arch1_W`, `pad_overlay` holds
///   `C-Up + neutral` to charge `+0.1262 u/f/f` up to `>= 303.5 u/f`, then yields `B` to release
///   cleanly into `ACT_BUTT_SLIDE_AIR` -> Tunnel -> unbroken `!` box Star 9.
pub struct PssAbcC7Pin;

impl PssAbcC7Pin {
    pub fn applies(s: &St) -> bool {
        s.zone() == (LEVEL_PSS as u16, 1)
            && !s.has_star(19, 0)
            && s.alive()
            && (-2550.0..-900.0).contains(&s.pos[1])
            && s.pos[0] > 800.0
    }

    /// World velocity heading in degrees (`atan2(vx, vz)` matching SM64 yaw: `-135°` = SW `-X,-Z`).
    #[inline]
    fn vel_heading_deg(s: &St) -> f64 {
        (s.vel[0] as f64).atan2(s.vel[2] as f64).to_degrees()
    }

    /// True if velocity vector points inside the widened `21°` `C7_Arch1_W` pin cone `[-145.5°, -124.5°]`.
    #[inline]
    fn in_c7_cone(deg: f64) -> bool {
        (-145.5..=-124.5).contains(&deg)
    }

    /// True if velocity vector points inside the direct `W[517/518]` wall-pierce cone `[-160°, -100°]`.
    #[inline]
    fn in_pierce_cone(deg: f64) -> bool {
        (-160.0..=-100.0).contains(&deg)
    }
}

impl Objective for PssAbcC7Pin {
    fn dense_keep(&self) -> DenseKeep {
        DenseKeep::Every { n: 2, air: true }
    }

    fn kind(&self) -> &'static str {
        "Tech::PssAbcC7Pin"
    }

    fn key(&self) -> String {
        "Tech::PssAbcC7Pin".into()
    }

    fn obj_weight(&self, b: &St) -> f64 {
        if Self::applies(b) { 42.0 } else { 0.0 }
    }

    fn base_criteria(&self, s: &St) -> bool {
        Self::applies(s)
    }

    fn precision(&self) -> Precision {
        Precision::Precise
    }

    fn ga_budget(&self) -> Option<GaBudget> {
        Some(GaBudget {
            population: 32,
            generations: 8,
            horizon: 280,
        })
    }

    fn pad_overlay(&self) -> Option<PadOverlay> {
        Some(PadOverlay::new(|traj, _pads, mut g| {
            g.button = apply_abc_a_constraint(g.button);
            if let Some(s) = traj.last() {
                let d_c7 = s.hdist(PSS_C7_PIN);
                let spd = s.vel[0].hypot(s.vel[2]);
                let vdeg = Self::vel_heading_deg(s);

                // 1) Locked on C7_Arch1_W pin or riding straight into it in ACT_BRAKING:
                //    Hold C-Up + neutral stick while charging up to 303.5 u/f so Mario never slips out early;
                //    once fv >= 303.5, let GA press B to release cleanly into ACT_BUTT_SLIDE_AIR!
                let approaching_c7 = s.action == ACT_BRAKING
                    && s.forward_vel >= 265.0
                    && d_c7 < 1050.0
                    && Self::in_c7_cone(vdeg);
                let pinned_c7 = s.action == ACT_BRAKING && s.forward_vel >= 265.0 && d_c7 < 60.0;
                if (pinned_c7 || approaching_c7) && s.forward_vel < 303.5 {
                    return GamePad::new(apply_abc_a_constraint(U_CBUTTONS), 0, 0);
                }

                // 2) On Flat Plat 1 / Plat 2 in ACT_CROUCH_SLIDE moving SW in the cone at high speed:
                //    Tap C-Up to snap immediately into uncapped ACT_BRAKING (+C-Up) before the steep drop!
                if s.action == ACT_CROUCH_SLIDE
                    && spd >= 240.0
                    && (-1510.0..-1200.0).contains(&s.pos[1])
                    && Self::in_pierce_cone(vdeg)
                {
                    g.button |= U_CBUTTONS;
                }
            }
            g
        }))
    }

    fn eta(&self, s: &St, _start: &St, _mem: &mut Mem) -> Eta {
        if s.level as u32 != LEVEL_PSS || !s.alive() || s.pos[1] < -2900.0 {
            return Eta::Lost;
        }
        let d_c7 = s.hdist(PSS_C7_PIN);
        let spd = s.vel[0].hypot(s.vel[2]);
        let vdeg = Self::vel_heading_deg(s);
        let mut ang_err = (vdeg - (-135.0)).abs();
        if ang_err > 180.0 {
            ang_err = 360.0 - ang_err;
        }

        // Done A: Pinned & charged at C7_Arch1_W (>= 303.5 u/f) ready for B -> ACT_BSA -> Star 9!
        if s.action == ACT_BRAKING && d_c7 < 45.0 && s.forward_vel >= 303.5 {
            return Eta::Done;
        }
        // Done B: Direct W[517/518] wall-pierce or post-C7 release into SW void at Star-9 speed!
        if s.pos[0] < 1455.0
            && (-3650.0..-1680.0).contains(&s.pos[2])
            && (-2180.0..-1680.0).contains(&s.pos[1])
            && spd >= 270.0
            && Self::in_pierce_cone(vdeg)
            && (s.action == ACT_BUTT_SLIDE_AIR
                || s.action == ACT_FREEFALL
                || s.action == ACT_SLIDE_KICK)
        {
            return Eta::Done;
        }

        // Phase 4: Locked onto C7_Arch1_W pin, charging toward 303.5 u/f!
        if s.action == ACT_BRAKING && d_c7 < 60.0 && s.forward_vel >= 265.0 {
            let rem = (303.5 - s.forward_vel).max(0.5) as f64;
            return Eta::Frames((1.0 + rem * 0.45).max(1.0));
        }

        // Phase 3: Inside widened 21° C7 cone (or direct W[517/518] pierce cone) heading SW on F[548]/F[549]/Arch 2!
        if spd >= 245.0 && Self::in_pierce_cone(vdeg) && s.pos[2] < -850.0 && s.pos[2] > -3500.0 {
            let dx = PSS_C7_PIN[0] - s.pos[0];
            let dz = PSS_C7_PIN[2] - s.pos[2];
            let vhat_x = s.vel[0] / spd.max(1.0);
            let vhat_z = s.vel[2] / spd.max(1.0);
            let along = dx * vhat_x + dz * vhat_z;
            let perp = (dx * vhat_z - dz * vhat_x).abs();
            let cone_bonus = if Self::in_c7_cone(vdeg) { 10.0 } else { 3.0 };
            let act_bonus = if s.action == ACT_BRAKING && s.forward_vel > 0.0 {
                12.0
            } else if s.action == ACT_BUTT_SLIDE_AIR || s.action == ACT_SLIDE_KICK {
                8.0
            } else if s.action == ACT_DECELERATING || s.action == ACT_FREEFALL {
                5.0
            } else {
                0.0
            };
            let spd_def = (285.0 - spd).max(0.0) as f64 * 0.35;
            let perp_term = if along > -150.0 { perp as f64 * 0.015 } else { 15.0 };
            return Eta::Frames(
                (38.0 + d_c7 as f64 * 0.012 + perp_term + ang_err * 0.35 + spd_def
                    - cone_bonus
                    - act_bonus)
                    .max(6.0),
            );
        }

        // Phase 2: Outside the cone (Plat 2 / Plat 1 / Arch 2 / Straightaway) — reward keeping/gaining
        // high speed >= 260, rotating velocity vector toward SW (-135°), and staging near Plat 1 SE / Arch 2!
        let d_stage = s.hdist(PSS_PLAT1_SE).min(d_c7) as f64;
        let spd_term = (285.0 - spd.min(340.0)) as f64 * 0.30;
        let walk_or_brk_bonus = if s.action == ACT_BRAKING || s.action == ACT_CROUCH_SLIDE {
            5.0
        } else if s.action == ACT_WALKING && spd >= 240.0 {
            4.0
        } else {
            0.0
        };
        Eta::Frames(
            (60.0 + d_stage * 0.012 + ang_err * 0.25 + spd_term - walk_or_brk_bonus).max(22.0),
        )
    }

    fn success_value(&self) -> f64 {
        44.0
    }

    fn steer_target(&self, s: &St) -> Option<[f32; 3]> {
        if s.pos[2] > -950.0 {
            Some(PSS_PLAT1_SE)
        } else {
            Some(PSS_C7_PIN)
        }
    }

    fn exists_in(&self, s: &St) -> bool {
        s.level as u32 == LEVEL_PSS && !s.has_star(19, 0)
    }
}


// ---------------------------------------------------------------- 5. PssSuperFunnelMouth (Double Venturi CPU Half)

include!("sm64_arctan_jp.inc");

#[inline]
fn atan2_lookup_jp(y: f32, x: f32) -> u16 {
    if x == 0.0 {
        G_ARCTAN_TABLE[0]
    } else {
        let idx = ((y / x) * 1024.0 + 0.5) as i32;
        G_ARCTAN_TABLE[idx.clamp(0, 1024) as usize]
    }
}

/// Bit-exact SM64 JP 1.0 `atan2s(y, x)` (`src/engine/math_util.c:699-750`).
#[inline]
pub fn atan2s_jp(mut y: f32, mut x: f32) -> i16 {
    let ret: u16 = if x >= 0.0 {
        if y >= 0.0 {
            if y >= x {
                atan2_lookup_jp(x, y)
            } else {
                0x4000u16.wrapping_sub(atan2_lookup_jp(y, x))
            }
        } else {
            y = -y;
            if y < x {
                0x4000u16.wrapping_add(atan2_lookup_jp(y, x))
            } else {
                0x8000u16.wrapping_sub(atan2_lookup_jp(x, y))
            }
        }
    } else {
        x = -x;
        if y < 0.0 {
            y = -y;
            if y >= x {
                0x8000u16.wrapping_add(atan2_lookup_jp(x, y))
            } else {
                0xC000u16.wrapping_sub(atan2_lookup_jp(y, x))
            }
        } else if y < x {
            0xC000u16.wrapping_add(atan2_lookup_jp(y, x))
        } else {
            0u16.wrapping_sub(atan2_lookup_jp(x, y))
        }
    };
    ret as i16
}

/// Bit-exact SM64 JP 1.0 `adjust_analog_stick` (`src/game/game_init.c:457-492`).
/// Raw stick `<= -8` maps to `raw + 6` (`-8 -> -2`); `>= 8` maps to `raw - 6` (`8 -> 2`);
/// only `-7..=7` is zeroed.
#[inline]
fn adjust_n64_stick(raw_x: i8, raw_y: i8) -> (f32, f32, f32) {
    let mut sx = 0.0f32;
    let mut sy = 0.0f32;
    if raw_x <= -8 {
        sx = (raw_x as i32 + 6) as f32;
    } else if raw_x >= 8 {
        sx = (raw_x as i32 - 6) as f32;
    }
    if raw_y <= -8 {
        sy = (raw_y as i32 + 6) as f32;
    } else if raw_y >= 8 {
        sy = (raw_y as i32 - 6) as f32;
    }
    let mut mag = (sx * sx + sy * sy).sqrt();
    if mag > 64.0 {
        let sc = 64.0 / mag;
        sx *= sc;
        sy *= sc;
        mag = 64.0;
    }
    (sx, sy, mag)
}

/// Bit-exact SM64 JP 1.0 `update_mario_joystick_inputs` (`src/game/mario.c:1298-1314`).
/// Computes squared `intendedMag = ((stickMag / 64)^2) * 32` and table-based
/// `intendedYaw = atan2s(-stickY, stickX) + cam_yaw` (falling back to `face_yaw` when `intendedMag == 0`).
#[inline]
pub fn intended_yaw_for_stick_full(raw_x: i8, raw_y: i8, cam_yaw: i16, face_yaw: i16) -> (i16, f32) {
    let (sx, sy, mag) = adjust_n64_stick(raw_x, raw_y);
    let r = mag / 64.0;
    let intended_mag = ((r * r) * 64.0) / 2.0;
    if intended_mag > 0.0 {
        (atan2s_jp(-sy, sx).wrapping_add(cam_yaw), intended_mag)
    } else {
        (face_yaw, 0.0)
    }
}

/// Bit-exact SM64 JP 1.0 `intendedYaw` and squared `intendedMag` for raw N64 stick + `cam_yaw`.
#[inline]
pub fn intended_yaw_for_stick(raw_x: i8, raw_y: i8, cam_yaw: i16) -> (i16, f32) {
    intended_yaw_for_stick_full(raw_x, raw_y, cam_yaw, cam_yaw)
}

/// O(1) bit-exact N64 octagon inverter: returns `(sx, sy)` whose JP 1.0 `intendedYaw` matches
/// `target_iy` with minimal quantization error at full magnitude (`32.0`), searching multiple
/// outer radii (`72`, `100`, `121`) so cardinal-axis `±8` sub-angles are resolved cleanly.
pub fn exact_stick_for_iy(target_iy: i16, cam_yaw: i16) -> (i8, i8) {
    let rel = target_iy.wrapping_sub(cam_yaw) as f32 * (std::f32::consts::PI / 32768.0);
    let mut best_cost = u16::MAX;
    let mut best = (0i8, 0i8);
    for rad in [72.0f32, 100.0f32, 121.0f32] {
        let ax = rad * rel.sin();
        let ay = -rad * rel.cos();
        let cx = (ax + if ax > 0.0 { 6.0 } else if ax < 0.0 { -6.0 } else { 0.0 }).round() as i32;
        let cy = (ay + if ay > 0.0 { 6.0 } else if ay < 0.0 { -6.0 } else { 0.0 }).round() as i32;
        for dx in -3..=3 {
            let rx = (cx + dx).clamp(-128, 127) as i8;
            for dy in -3..=3 {
                let ry = (cy + dy).clamp(-128, 127) as i8;
                let (iy, im) = intended_yaw_for_stick(rx, ry, cam_yaw);
                if im < 31.999 {
                    continue;
                }
                let yerr = iy.wrapping_sub(target_iy).unsigned_abs();
                if yerr < best_cost {
                    best_cost = yerr;
                    best = (rx, ry);
                    if yerr == 0 {
                        return best;
                    }
                }
            }
        }
    }
    best
}

/// Double-Venturi CPU Forward Directive (`Tech::PssSuperFunnelMouth`):
/// Pulls real Frame-0 PSS trajectories into ANY of the live-JP-1.0-verified GPU Super-Funnel
/// Mouth basins (`super_funnel_mouth_verified.json`: `W[517/518]` WestEdge/Rail_Z4600 pierce
/// `-160°..-78°`, `C7_Arch1_W` 21° pin cone, `South Bend W[201] / F[28]`, `Lower Slide F[254]/F[629]`,
/// and `TunMouth_W_FF` `246.9 u/f`!), controlling Mario on CPU strictly via camera-independent
/// `intendedYaw` (`exact_stick_for_iy`).
pub struct PssSuperFunnelMouth;

impl PssSuperFunnelMouth {
    pub fn applies(s: &St) -> bool {
        s.zone() == (LEVEL_PSS as u16, 1) && !s.has_star(19, 0) && s.alive()
    }

    #[inline]
    fn vel_heading_deg(s: &St) -> f64 {
        (s.vel[0] as f64).atan2(s.vel[2] as f64).to_degrees()
    }
}

impl Objective for PssSuperFunnelMouth {
    fn dense_keep(&self) -> DenseKeep {
        DenseKeep::Every { n: 2, air: true }
    }

    fn kind(&self) -> &'static str {
        "Tech::PssSuperFunnelMouth"
    }

    fn key(&self) -> String {
        "Tech::PssSuperFunnelMouth".into()
    }

    fn obj_weight(&self, b: &St) -> f64 {
        if Self::applies(b) { 52.0 } else { 0.0 }
    }

    fn base_criteria(&self, s: &St) -> bool {
        Self::applies(s)
    }

    fn precision(&self) -> Precision {
        Precision::Precise
    }

    fn ga_budget(&self) -> Option<GaBudget> {
        Some(GaBudget {
            population: 32,
            generations: 8,
            horizon: 320,
        })
    }

    fn pad_overlay(&self) -> Option<PadOverlay> {
        Some(PadOverlay::new(|traj, _pads, mut g| {
            g.button = apply_abc_a_constraint(g.button);
            if let Some(s) = traj.last() {
                let spd = s.vel[0].hypot(s.vel[2]);
                let vdeg = Self::vel_heading_deg(s);

                // 1) Ground-pound over `!` box if we reach the Finish Room airborne!
                let hd_box = s.hdist(PSS_BOX_POS);
                if s.action == ACT_FREEFALL && hd_box < 140.0 && s.pos[1] > PSS_BOX_POS[1] - 140.0 {
                    g.button |= Z_TRIG;
                    return g;
                }

                // 2) Inside C7_Arch1_W upper-band pin cone in ACT_BRAKING (< 303.5): lock C-Up + neutral!
                let d_c7 = s.hdist(PSS_C7_PIN);
                if s.action == ACT_BRAKING
                    && s.forward_vel >= 265.0
                    && s.forward_vel < 303.5
                    && (d_c7 < 60.0 || (d_c7 < 1050.0 && (-145.5..=-124.5).contains(&vdeg)))
                {
                    return GamePad::new(apply_abc_a_constraint(U_CBUTTONS), 0, 0);
                }

                // 3) Airborne high-speed SW/West void crossing (X < 1455, spd >= 210):
                //    Use camera-independent `intendedYaw` on CPU!
                if s.pos[0] < 1455.0 && s.pos[2] < 3800.0 && spd >= 210.0 {
                    if s.action == ACT_FREEFALL {
                        // Minimize drag (`s.yaw + 0x8000` if fv < 0, `s.yaw` if fv > 0), with mild
                        // intendedYaw nudge toward Tunnel Mouth (-6350, -3500, -1778)!
                        let base_iy = if s.forward_vel >= 0.0 {
                            s.yaw
                        } else {
                            s.yaw.wrapping_add(-32768i16)
                        };
                        let (sx, sy) = exact_stick_for_iy(base_iy, s.cam_yaw);
                        // Blend only when genome isn't explicitly overriding stick strongly
                        if g.stick_x.abs() < 20 && g.stick_y.abs() < 20 {
                            g.stick_x = sx;
                            g.stick_y = sy;
                        }
                    } else if s.action == ACT_BUTT_SLIDE_AIR {
                        // Aim intendedYaw smoothly toward Tunnel Mouth / `!` box!
                        let tgt = if s.pos[0] < -5700.0 && s.pos[2] > -1850.0 {
                            PSS_BOX_ABOVE
                        } else {
                            PSS_TUNNEL_MOUTH
                        };
                        let dx = tgt[0] - s.pos[0];
                        let dz = tgt[2] - s.pos[2];
                        let bear = (dx.atan2(dz) * 32768.0 / std::f32::consts::PI).round() as i32 as i16;
                        let diff = bear.wrapping_sub(s.yaw);
                        let steer_iy = if diff.abs() < 400 {
                            s.yaw
                        } else if diff > 0 {
                            s.yaw.wrapping_add(16384)
                        } else {
                            s.yaw.wrapping_sub(16384)
                        };
                        if g.stick_x.abs() < 20 && g.stick_y.abs() < 20 {
                            let (sx, sy) = exact_stick_for_iy(steer_iy, s.cam_yaw);
                            g.stick_x = sx;
                            g.stick_y = sy;
                        }
                    }
                }
            }
            g
        }))
    }

    fn eta(&self, s: &St, start: &St, _mem: &mut Mem) -> Eta {
        if s.has_star(19, 0) {
            return Eta::Done;
        }
        if s.level as u32 != LEVEL_PSS || !s.alive() || s.pos[1] < -5150.0 {
            return Eta::Lost;
        }
        let spd = s.vel[0].hypot(s.vel[2]);
        let vdeg = Self::vel_heading_deg(s);
        let above_floor = (s.pos[1] - s.floor_y).max(0.0);

        // Done A: Converted to ACT_FREEFALL / ACT_GROUND_POUND high over the Tunnel/Finish Room
        // (past the 500u butt-bounce clearance threshold and able to attack the `!` box / Star 9).
        if s.pos[0] < -5200.0
            && s.pos[2] > -1200.0
            && s.pos[1] > PSS_BOX_POS[1] - 180.0
            && (s.action == ACT_FREEFALL || s.action == ACT_GROUND_POUND)
        {
            return Eta::Done;
        }

        // Done B: ONLY when starting UPSTREAM on the slide (east of X=1455), reward reaching
        // a post-bounce airborne state inside the Tunnel (`action_state >= 1` or `vy > 0` at Z > -1850).
        // Never award Done at the Arch 2 launch boundary itself!
        if start.pos[0] >= 1455.0
            && (-6920.0..-5800.0).contains(&s.pos[0])
            && (-1850.0..4800.0).contains(&s.pos[2])
            && s.pos[1] > -4100.0
            && spd >= 230.0
            && s.vel[2] > 50.0
            && ((s.action == ACT_BUTT_SLIDE_AIR && (s.action_state >= 1 || s.vel[1] > 0.0))
                || s.action == ACT_FREEFALL
                || s.action == ACT_SLIDE_KICK)
        {
            return Eta::Done;
        }

        // Phase 4: Inside the Tunnel or Finish Room (`X < -5200, Z > -1900`):
        // Continuously reward post-bounce clearance toward 500u and progress toward the `!` box!
        if s.pos[0] < -5200.0 && s.pos[2] > -1900.0 {
            let hd_box = s.hdist(PSS_BOX_POS) as f64;
            let bonk_pen = if s.action == ACT_BACKWARD_AIR_KB { 90.0 } else { 0.0 };
            if s.action == ACT_BUTT_SLIDE_AIR && (s.action_state >= 1 || s.vel[1] > 0.0) {
                let clr_def = (500.0 - above_floor).max(0.0) as f64;
                return Eta::Frames((6.0 + clr_def * 0.14 + hd_box * 0.002 + bonk_pen).max(2.0));
            }
            if s.action == ACT_BUTT_SLIDE_AIR || s.action == ACT_FREEFALL || s.action == ACT_SLIDE_KICK {
                let spd_def = (255.0 - spd).max(0.0) as f64 * 0.20;
                return Eta::Frames((18.0 + hd_box * 0.003 + spd_def + bonk_pen).max(8.0));
            }
        }

        // Phase 3: Airborne in SW banana void (`X < 1455`) in `ACT_BSA` with `fv > 0` (`>= 225`)
        // curving SW -> W -> N straight into the Tunnel Mouth!
        // Explicitly do NOT reward up-slide NW `ACT_FREEFALL` overshoots (`vz > 0` east of X = -3500).
        if s.pos[0] < 1455.0
            && s.pos[2] < 1800.0
            && s.action == ACT_BUTT_SLIDE_AIR
            && s.forward_vel >= 225.0
        {
            let hd_tun = s.hdist(PSS_TUNNEL_MOUTH) as f64;
            let dx = PSS_TUNNEL_MOUTH[0] - s.pos[0];
            let dz = PSS_TUNNEL_MOUTH[2] - s.pos[2];
            let tgt_deg = (dx as f64).atan2(dz as f64).to_degrees();
            let mut berr = (vdeg - tgt_deg).abs();
            if berr > 180.0 {
                berr = 360.0 - berr;
            }
            let spd_def = (275.0 - s.forward_vel).max(0.0) as f64 * 0.25;
            return Eta::Frames((22.0 + hd_tun * 0.004 + berr * 0.30 + spd_def).max(12.0));
        }

        // Phase 2: On Plat 1 / Arch 2 / Straightaway / South Bend at high speed (`spd >= 250`):
        // Strongly reward redirecting DOWN-SLIDE SW (`vz <= 0`, [-145.5°, -95.0°]) with `fv > 0`
        // (via Arch 2 E Leg W[627/628] bounce, Flat Plat 1 ACT_WALKING turn, or ACT_BRAKING/ACT_BSA)!
        if s.pos[0] > 400.0 && (-6500.0..400.0).contains(&s.pos[2]) && spd >= 250.0 {
            let cone_err = if (-145.5..=-95.0).contains(&vdeg) {
                0.0
            } else {
                let d1 = (vdeg - (-145.5)).abs().min(360.0 - (vdeg - (-145.5)).abs());
                let d2 = (vdeg - (-95.0)).abs().min(360.0 - (vdeg - (-95.0)).abs());
                d1.min(d2)
            };
            let downslide_bonus = if s.vel[2] <= 0.0 { 10.0 } else { 0.0 };
            let pos_fv_bonus = if s.forward_vel > 0.0 { 8.0 } else { 0.0 };
            let act_bonus = if s.action == ACT_BUTT_SLIDE_AIR || s.action == ACT_BRAKING {
                10.0
            } else if s.action == ACT_WALKING && (-1505.0..-1465.0).contains(&s.pos[1]) {
                6.0
            } else {
                0.0
            };
            let d_mouth = s.hdist(PSS_C7_PIN).min(s.hdist(PSS_PLAT1_SE)) as f64;
            let spd_bonus = ((spd - 250.0).clamp(0.0, 90.0) as f64) * 0.22;
            return Eta::Frames(
                (54.0 + d_mouth * 0.008 + cone_err * 0.28 - spd_bonus - downslide_bonus - pos_fv_bonus - act_bonus)
                    .max(24.0),
            );
        }

        // Phase 1: Climbing from Finish Room / Tunnel / Lower Slide toward South Bend & Straightaway!
        let d_sb = s.hdist([1200.0, -2350.0, -5600.0]) as f64;
        let spd_term = (320.0 - spd.min(390.0)) as f64 * 0.18;
        Eta::Frames((68.0 + d_sb * 0.005 + spd_term).max(35.0))
    }

    fn success_value(&self) -> f64 {
        50.0
    }

    fn steer_target(&self, s: &St) -> Option<[f32; 3]> {
        if s.pos[0] < -4800.0 && s.pos[2] >= 1800.0 {
            Some(PSS_BOX_ABOVE)
        } else if s.pos[0] < 1455.0 && s.pos[2] < 1800.0 && s.vel[0].hypot(s.vel[2]) >= 200.0 {
            Some(PSS_TUNNEL_MOUTH)
        } else if s.pos[0] > 400.0 {
            Some(PSS_C7_PIN)
        } else {
            Some([1200.0, -2350.0, -5600.0])
        }
    }

    fn exists_in(&self, s: &St) -> bool {
        s.level as u32 == LEVEL_PSS && !s.has_star(19, 0)
    }
}

// ---------------------------------------------------------------- 6. PssCurbTopRelaunch

/// Extended West Wall-Ride & Raised Curb-Top Relaunch Directive (`Tech::PssCurbTopRelaunch`):
/// - Exploits the continuous 2,804u West raised-curb highway (`+102u` above the slide road):
///   `W[517/518] / F[513/514]` (`Z=-2810..-4029`), `W[367/368] / F[360/361]` (`Z=-4029..-4710`),
///   `W[225/226] / F[213/214]` (`Z=-4710..-5272`), and `F[181/182]` (`Z=-5272..-5614`).
/// - Riding along the West wall in `ACT_BSA` (`dy ≈ 0`) gains `+0.15 u/f/f` without bonking;
///   a 1-frame `ACT_BUTT_SLIDE` curb-top touch with `dy = 0` (`loss = 1.000`, zero friction)
///   adds `+0.85..+1.17 u/f` and pops cleanly into `ACT_BSA (as=0, at=0, vy=0)` at `Z=-3400..-5600`
///   where Star 9 is reachable down to `fv <= 275 u/f` via CW banana flight into the Tunnel.
/// - Uses the bit-exact JP 1.0 `exact_stick_for_iy` inverter and NEVER rewards 0-speed floor box breaks.
pub struct PssCurbTopRelaunch;

/// Center of the prime `F[360/361]` / `F[213/214]` West raised-curb relaunch highway (`Z=-4350..-5000`).
pub const PSS_CURB_HIGHWAY_MID: [f32; 3] = [1320.0, -2035.0, -4350.0];

impl PssCurbTopRelaunch {
    pub fn applies(s: &St) -> bool {
        s.zone() == (LEVEL_PSS as u16, 1)
            && !s.has_star(19, 0)
            && s.alive()
            && s.pos[1] > -4650.0
    }

    #[inline]
    fn on_west_curb_highway(s: &St) -> bool {
        (880.0..=1545.0).contains(&s.pos[0])
            && (-5650.0..=-2550.0).contains(&s.pos[2])
            && (-2350.0..=-1780.0).contains(&s.pos[1])
    }

    #[inline]
    fn vel_heading_deg(s: &St) -> f64 {
        (s.vel[0] as f64).atan2(s.vel[2] as f64).to_degrees()
    }
}

impl Objective for PssCurbTopRelaunch {
    fn dense_keep(&self) -> DenseKeep {
        DenseKeep::Every { n: 2, air: true }
    }

    fn kind(&self) -> &'static str {
        "Tech::PssCurbTopRelaunch"
    }

    fn key(&self) -> String {
        "Tech::PssCurbTopRelaunch".into()
    }

    fn obj_weight(&self, b: &St) -> f64 {
        if Self::applies(b) { 56.0 } else { 0.0 }
    }

    fn base_criteria(&self, s: &St) -> bool {
        Self::applies(s)
    }

    fn precision(&self) -> Precision {
        Precision::Precise
    }

    fn ga_budget(&self) -> Option<GaBudget> {
        Some(GaBudget {
            population: 32,
            generations: 8,
            horizon: 300,
        })
    }

    fn pad_overlay(&self) -> Option<PadOverlay> {
        Some(PadOverlay::new(|traj, _pads, mut g| {
            g.button = apply_abc_a_constraint(g.button);
            if let Some(s) = traj.last() {
                let spd = s.vel[0].hypot(s.vel[2]);
                let ga_idle = g.stick_x.abs() < 20 && g.stick_y.abs() < 20;

                // 1) Auto Ground-Pound in ACT_FREEFALL directly over the `!` box!
                let hd_box = s.hdist(PSS_BOX_POS);
                if s.action == ACT_FREEFALL && hd_box < 140.0 && s.pos[1] > PSS_BOX_POS[1] - 140.0 {
                    g.button |= Z_TRIG;
                    return g;
                }

                // 2) 1-frame ACT_BUTT_SLIDE curb-top touch: hold exact dy=0 (`s.yaw`) for zero-friction
                //    `+0.85..+1.17 u/f` slope boost & clean uncapped pop into `ACT_BSA (as=0, at=0, vy=0)`!
                if s.action == ACT_BUTT_SLIDE && Self::on_west_curb_highway(s) && spd >= 210.0 && ga_idle {
                    let (sx, sy) = exact_stick_for_iy(s.yaw, s.cam_yaw);
                    g.stick_x = sx;
                    g.stick_y = sy;
                    return g;
                }

                // 3) Extended West wall-ride along W[517]->W[367]->W[225] in ACT_BSA: hold exact dy=0
                //    when GA is neutral to gain `+0.15 u/f/f` without bonking!
                if s.action == ACT_BUTT_SLIDE_AIR
                    && Self::on_west_curb_highway(s)
                    && s.forward_vel >= 230.0
                    && s.vel[2] < -40.0
                    && ga_idle
                {
                    let (sx, sy) = exact_stick_for_iy(s.yaw, s.cam_yaw);
                    g.stick_x = sx;
                    g.stick_y = sy;
                    return g;
                }

                // 4) Post-curb CW banana void flight (`X < 1350`) into Tunnel Mouth / `!` box!
                if s.action == ACT_BUTT_SLIDE_AIR
                    && s.pos[0] < 1350.0
                    && s.pos[2] < 3800.0
                    && s.forward_vel >= 220.0
                    && ga_idle
                {
                    let tgt = if s.pos[0] < -5700.0 && s.pos[2] > -1850.0 {
                        PSS_BOX_ABOVE
                    } else {
                        PSS_TUNNEL_MOUTH
                    };
                    let dx = tgt[0] - s.pos[0];
                    let dz = tgt[2] - s.pos[2];
                    let bear = (dx.atan2(dz) * 32768.0 / std::f32::consts::PI).round() as i32 as i16;
                    let diff = bear.wrapping_sub(s.yaw);
                    let steer_iy = if diff.abs() < 400 {
                        s.yaw
                    } else if diff > 0 {
                        s.yaw.wrapping_add(16384)
                    } else {
                        s.yaw.wrapping_sub(16384)
                    };
                    let (sx, sy) = exact_stick_for_iy(steer_iy, s.cam_yaw);
                    g.stick_x = sx;
                    g.stick_y = sy;
                }
            }
            g
        }))
    }

    fn eta(&self, s: &St, _start: &St, _mem: &mut Mem) -> Eta {
        if s.has_star(19, 0) {
            return Eta::Done;
        }
        if s.level as u32 != LEVEL_PSS || !s.alive() || s.pos[1] < -5150.0 {
            return Eta::Lost;
        }
        let spd = s.vel[0].hypot(s.vel[2]);
        let above_floor = (s.pos[1] - s.floor_y).max(0.0);

        // Done: Converted to ACT_FREEFALL / ACT_GROUND_POUND high over the Tunnel/Finish Room
        // (past the 500u butt-bounce threshold; strictly requires airborne height — NEVER 0-speed floor!).
        if s.pos[0] < -5200.0
            && s.pos[2] > -1200.0
            && s.pos[1] > PSS_BOX_POS[1] - 180.0
            && (s.action == ACT_FREEFALL || s.action == ACT_GROUND_POUND)
        {
            return Eta::Done;
        }

        // Phase 5: Inside Tunnel / Finish Room (`X < -5200, Z > -1900`):
        // Continuously push post-bounce clearance toward 500u + Finish Room box; reject slow floor walks!
        if s.pos[0] < -5200.0 && s.pos[2] > -1900.0 {
            if spd < 150.0 && s.action != ACT_FREEFALL && s.action != ACT_GROUND_POUND {
                return Eta::Frames(95.0);
            }
            let hd_box = s.hdist(PSS_BOX_POS) as f64;
            let bonk_pen = if s.action == ACT_BACKWARD_AIR_KB { 90.0 } else { 0.0 };
            if s.action == ACT_BUTT_SLIDE_AIR && (s.action_state >= 1 || s.vel[1] > 0.0) {
                let clr_def = (500.0 - above_floor).max(0.0) as f64;
                return Eta::Frames((5.0 + clr_def * 0.14 + hd_box * 0.002 + bonk_pen).max(2.0));
            }
            if s.action == ACT_BUTT_SLIDE_AIR || s.action == ACT_FREEFALL || s.action == ACT_SLIDE_KICK {
                let spd_def = (255.0 - spd).max(0.0) as f64 * 0.22;
                return Eta::Frames((16.0 + hd_box * 0.003 + spd_def + bonk_pen).max(7.0));
            }
        }

        // Phase 4: Post-curb CW banana void flight (`X < 1350`, `ACT_BSA`, `fv >= 230`) toward Tunnel Mouth!
        if s.pos[0] < 1350.0
            && s.pos[2] < 1800.0
            && s.action == ACT_BUTT_SLIDE_AIR
            && s.forward_vel >= 230.0
        {
            let hd_tun = s.hdist(PSS_TUNNEL_MOUTH) as f64;
            let dx = PSS_TUNNEL_MOUTH[0] - s.pos[0];
            let dz = PSS_TUNNEL_MOUTH[2] - s.pos[2];
            let tgt_deg = (dx as f64).atan2(dz as f64).to_degrees();
            let vdeg = Self::vel_heading_deg(s);
            let mut berr = (vdeg - tgt_deg).abs();
            if berr > 180.0 {
                berr = 360.0 - berr;
            }
            let fresh_relaunch_bonus = if s.action_state == 0 && s.pos[2] < -3200.0 { 4.0 } else { 0.0 };
            let spd_def = (280.0 - s.forward_vel).max(0.0) as f64 * 0.20;
            return Eta::Frames(
                (12.0 + (hd_tun * 0.0020).min(15.0) + (berr * 0.12).min(10.0) + spd_def - fresh_relaunch_bonus)
                    .max(10.0),
            );
        }

        // Phase 3: Active Extended West Wall-Ride or 1f Curb-Top Touch along W[517]->W[367]->W[225]
        // (`Z in [-5650, -2550]`, `X in [880, 1545]`): reward BOTH speed gain AND riding South toward F[360/213/181]!
        if Self::on_west_curb_highway(s) && spd >= 235.0 && s.vel[2] < -40.0 {
            let bsl_bonus = if s.action == ACT_BUTT_SLIDE {
                6.0
            } else if s.action == ACT_BUTT_SLIDE_AIR {
                3.0
            } else {
                0.0
            };
            // Progress South along the curb highway from Z=-2700 down to Z=-5450 (`0..2750` -> `0..8.25` bonus)
            let south_prog = ((-2700.0 - s.pos[2]).clamp(0.0, 2750.0) as f64) * 0.003;
            let spd_def = (290.0 - spd).max(0.0) as f64 * 0.25;
            return Eta::Frames((46.0 + spd_def - south_prog - bsl_bonus).max(29.0));
        }

        // Phase 1-2: Upstream setup (`Plat 1`, `Arch 2`, `Straightaway`) -> enter the West curb highway fast!
        let d_curb = s.hdist(PSS_CURB_HIGHWAY_MID).min(s.hdist(PSS_C7_PIN)) as f64;
        let spd_def = (285.0 - spd.min(340.0)) as f64 * 0.26;
        let down_bonus = if s.vel[2] <= -30.0 && s.forward_vel > 0.0 { 5.0 } else { 0.0 };
        Eta::Frames((58.0 + d_curb * 0.008 + spd_def - down_bonus).max(30.0))
    }

    fn success_value(&self) -> f64 {
        52.0
    }

    fn steer_target(&self, s: &St) -> Option<[f32; 3]> {
        if s.pos[0] < -4800.0 && s.pos[2] >= 1800.0 {
            Some(PSS_BOX_ABOVE)
        } else if s.pos[0] < 1350.0 && s.pos[2] < 1800.0 && s.vel[0].hypot(s.vel[2]) >= 200.0 {
            Some(PSS_TUNNEL_MOUTH)
        } else {
            Some(PSS_CURB_HIGHWAY_MID)
        }
    }

    fn exists_in(&self, s: &St) -> bool {
        s.level as u32 == LEVEL_PSS && !s.has_star(19, 0)
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn intended_yaw_matches_live_jp_wasm_truth_vectors() {
        // Exact ground-truth (raw_x, raw_y, cam_yaw, face_yaw, expected_iy, expected_im)
        // measured directly from live SM64 JP 1.0 WASM on Arch 2 f13919 (including +-7/+-8 boundaries).
        let truth: &[(i8, i8, i16, i16, i16, f32)] = &[
            (-73,   -8, 9536, -22701,  -6532, 32.00000000f32),
            (-73,   -7, 9536, -22701,  -6848, 32.00000000f32),
            (-73,   -9, 9536, -22701,  -6380, 32.00000000f32),
            (  8,    0, 9536, -22701,  25920,  0.03125000f32),
            ( -8,    0, 9536, -22701,  -6848,  0.03125000f32),
            (  0,    8, 9536, -22701, -23232,  0.03125000f32),
            (  0,   -8, 9536, -22701,   9536,  0.03125000f32),
            (  7,    7, 9536, -22701, -22701,  0.00000000f32),
            ( -7,   -7, 9536, -22701, -22701,  0.00000000f32),
            (  8,    8, 9536, -22701, -31424,  0.06250000f32),
            ( -8,    8, 9536, -22701, -15040,  0.06250000f32),
            (  8,   -8, 9536, -22701,  17728,  0.06250000f32),
            ( -8,   -8, 9536, -22701,   1344,  0.06250000f32),
            ( 30,  -40, 9536, -22701,  15948, 13.53125095f32),
            (-20,   15, 9536, -22701, -12805,  2.16406226f32),
            ( 60,   45, 9536, -22701,  32447, 32.00000000f32),
            (-128, 127, 9536, -22701, -14999, 32.00000000f32),
            ( 127,-128, 9536, -22701,  17687, 32.00000000f32),
        ];
        for &(rx, ry, cam, fy, exp_iy, exp_im) in truth {
            let (iy, im) = intended_yaw_for_stick_full(rx, ry, cam, fy);
            assert_eq!(iy, exp_iy, "raw=({rx},{ry}) cam={cam}: got iy={iy} expected {exp_iy}");
            assert!((im - exp_im).abs() < 1e-4, "raw=({rx},{ry}): got im={im} expected {exp_im}");
        }
    }

    #[test]
    fn exact_stick_for_iy_roundtrip() {
        for cam in [-32768i16, -12345, 0, 8192, 21000] {
            for tgt in [-24576i16, -16384, -8192, 0, 12000, 28000] {
                let (sx, sy) = exact_stick_for_iy(tgt, cam);
                let (got, mag) = intended_yaw_for_stick(sx, sy, cam);
                let err = got.wrapping_sub(tgt).unsigned_abs();
                assert!(mag >= 31.999, "expected full mag, got {mag}");
                assert!(err <= 180, "cam={cam} tgt={tgt} got={got} err={err} stick=({sx},{sy})");
            }
        }
    }

    #[test]
    fn pss_super_funnel_mouth_eta_progresses() {
        let obj = PssSuperFunnelMouth;
        let mut mem = Mem::default();
        let s_climb = mk_pss_st([-2500.0, -3300.0, -4200.0], [200.0, 0.0, -240.0], 312.0, 22000, ACT_DECELERATING);
        // Up-slide NW ACT_FREEFALL must NOT trigger Done!
        let s_nw_ff = mk_pss_st([1420.0, -1930.0, -2600.0], [-275.0, -4.0, 60.0], -280.0, 20434, ACT_FREEFALL);
        assert!(!matches!(obj.eta(&s_nw_ff, &s_climb, &mut mem), Eta::Done));
        // Arch 2 launch (f13913) must NOT prematurely trigger Done!
        let s_arch2_launch = mk_pss_st([1420.0, -1930.0, -2760.0], [-265.0, -4.0, -96.0], 273.6, -20024, ACT_BUTT_SLIDE_AIR);
        assert!(!matches!(obj.eta(&s_arch2_launch, &s_arch2_launch, &mut mem), Eta::Done));
        // Finish Room must steer toward PSS_BOX_ABOVE, NEVER back to South Bend!
        let s_fin = mk_pss_st([-6400.0, -4100.0, 4800.0], [0.0, 15.0, 226.0], 226.0, 0, ACT_BUTT_SLIDE_AIR);
        assert_eq!(obj.steer_target(&s_fin), Some(PSS_BOX_ABOVE));
        // Post-bounce freefall high over the Finish Room triggers Done!
        let s_ff_fin = mk_pss_st([-6385.0, -4050.0, 4200.0], [0.0, 10.0, 230.0], 230.0, 0, ACT_FREEFALL);
        assert!(matches!(obj.eta(&s_ff_fin, &s_arch2_launch, &mut mem), Eta::Done));
        // Airborne SW banana void ACT_BSA progresses monotonically toward Tunnel Mouth
        let s_void = mk_pss_st([-2000.0, -2600.0, -3500.0], [-250.0, -20.0, -40.0], 253.0, -18000, ACT_BUTT_SLIDE_AIR);
        match (obj.eta(&s_climb, &s_climb, &mut mem), obj.eta(&s_void, &s_climb, &mut mem)) {
            (Eta::Frames(a), Eta::Frames(b)) => assert!(a > b, "expected climb ({a}) > void ({b})"),
            other => panic!("unexpected: {other:?}"),
        }
    }

    fn mk_pss_st(pos: [f32; 3], vel: [f32; 3], fv: f32, yaw: i16, action: u32) -> St {
        let mut s = St::default();
        s.level = LEVEL_PSS as u16;
        s.area = 1;
        s.health = 0x0880;
        s.pos = pos;
        s.vel = vel;
        s.forward_vel = fv;
        s.yaw = yaw;
        s.action = action;
        s
    }

    #[test]
    fn pss_c7_pin_eta_and_overlay() {
        let obj = PssAbcC7Pin;
        let mut mem = Mem::default();

        let s_out = mk_pss_st([1900.0, -1484.0, -500.0], [0.0, 0.0, 280.0], -280.0, 32400, ACT_WALKING);
        assert!(PssAbcC7Pin::applies(&s_out));
        let e_out = obj.eta(&s_out, &s_out, &mut mem);

        let s_cone = mk_pss_st([1880.0, -1890.0, -2386.0], [-205.0, 0.0, -205.0], 290.0, -24576, ACT_BRAKING);
        let e_cone = obj.eta(&s_cone, &s_out, &mut mem);

        let s_pin = mk_pss_st([1480.0, -1942.6, -2786.2], [-206.0, 0.0, -206.0], 292.0, -24576, ACT_BRAKING);
        let e_pin = obj.eta(&s_pin, &s_out, &mut mem);

        let s_done = mk_pss_st([1480.0, -1942.6, -2786.2], [-216.0, 0.0, -216.0], 305.0, -24576, ACT_BRAKING);
        assert!(matches!(obj.eta(&s_done, &s_out, &mut mem), Eta::Done));

        let s_pierce = mk_pss_st([1420.0, -1950.0, -2800.0], [-220.0, -10.0, -190.0], 290.0, -23000, ACT_BUTT_SLIDE_AIR);
        assert!(matches!(obj.eta(&s_pierce, &s_out, &mut mem), Eta::Done));

        match (e_out, e_cone, e_pin) {
            (Eta::Frames(a), Eta::Frames(b), Eta::Frames(c)) => {
                assert!(a > b && b > c, "expected monotone improvement: out={a}, cone={b}, pin={c}");
            }
            other => panic!("unexpected eta states: {other:?}"),
        }

        let ov = obj.pad_overlay().unwrap();
        let pad_lock = ov.pad(&[s_pin.clone()], &[], GamePad::new(B_BUTTON, 80, -80));
        assert_eq!(pad_lock.button & U_CBUTTONS, U_CBUTTONS);
        assert_eq!(pad_lock.button & B_BUTTON, 0);
        assert_eq!((pad_lock.stick_x, pad_lock.stick_y), (0, 0));

        let pad_rel = ov.pad(&[s_done], &[], GamePad::new(B_BUTTON, 80, -80));
        assert_eq!(pad_rel.button & B_BUTTON, B_BUTTON);
    }

    #[test]
    fn pss_curb_top_relaunch_eta_and_overlay() {
        let obj = PssCurbTopRelaunch;
        let mut mem = Mem::default();

        // Upstream Arch 2 / Straightaway -> West curb ride -> F[360] curb touch -> void flight -> Tunnel FF
        let s_up = mk_pss_st([1650.0, -1820.0, -1650.0], [-140.0, 0.0, -230.0], 270.0, -26000, ACT_BUTT_SLIDE_AIR);
        let s_ride = mk_pss_st([1440.0, -1930.0, -3500.0], [-130.0, -4.0, -245.0], 277.0, -28000, ACT_BUTT_SLIDE_AIR);
        let s_bsl = mk_pss_st([1350.0, -2030.0, -4350.0], [-140.0, 0.0, -242.0], 280.0, -27500, ACT_BUTT_SLIDE);
        let s_void = mk_pss_st([-1200.0, -2600.0, -3900.0], [-240.0, -20.0, 120.0], 268.0, -12000, ACT_BUTT_SLIDE_AIR);
        let s_done = mk_pss_st([-6385.0, -4050.0, 4200.0], [0.0, 10.0, 230.0], 230.0, 0, ACT_FREEFALL);
        // 0-speed grounded Finish Room walk-up must NEVER be rewarded!
        let s_slow_floor = mk_pss_st([-6385.0, -4587.0, 5600.0], [0.0, 0.0, 20.0], 20.0, 0, ACT_WALKING);

        assert!(PssCurbTopRelaunch::applies(&s_up));
        assert!(matches!(obj.eta(&s_done, &s_up, &mut mem), Eta::Done));
        match (
            obj.eta(&s_up, &s_up, &mut mem),
            obj.eta(&s_ride, &s_up, &mut mem),
            obj.eta(&s_bsl, &s_up, &mut mem),
            obj.eta(&s_void, &s_up, &mut mem),
            obj.eta(&s_slow_floor, &s_up, &mut mem),
        ) {
            (Eta::Frames(e_up), Eta::Frames(e_ride), Eta::Frames(e_bsl), Eta::Frames(e_void), Eta::Frames(e_slow)) => {
                assert!(e_up > e_ride && e_ride > e_bsl && e_bsl > e_void,
                    "expected monotone curb-relaunch ETA: up={e_up} ride={e_ride} bsl={e_bsl} void={e_void}");
                assert!(e_slow > 90.0, "slow Finish Room floor must never be rewarded: {e_slow}");
            }
            other => panic!("unexpected ETA tuple: {other:?}"),
        }

        // Overlay on 1f ACT_BUTT_SLIDE holds exact dy=0 (`s.yaw`) via JP 1.0 stick inverter!
        let ov = obj.pad_overlay().unwrap();
        let mut s_bsl_cam = s_bsl.clone();
        s_bsl_cam.cam_yaw = 9536;
        let pad_bsl = ov.pad(&[s_bsl_cam.clone()], &[], GamePad::new(0, 0, 0));
        let (got_iy, got_im) = intended_yaw_for_stick(pad_bsl.stick_x, pad_bsl.stick_y, s_bsl_cam.cam_yaw);
        assert!(got_im >= 31.999, "expected full-mag dy=0 stick on curb touch, got {got_im}");
        assert!(got_iy.wrapping_sub(s_bsl_cam.yaw).unsigned_abs() <= 180,
            "curb-top dy=0 stick missed yaw: got {got_iy} vs {}", s_bsl_cam.yaw);
    }
}
