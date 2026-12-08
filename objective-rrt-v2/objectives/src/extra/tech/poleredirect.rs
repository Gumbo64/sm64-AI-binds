//! `Tech::PoleRedirect` (`poleredirect`, TAS catalogue G03): hyperspeed
//! into a tree or pole low on its trunk, then turn the stored speed into
//! forward speed in a new direction.
//!
//! The mechanism (decomp):
//! - interact_pole (interaction.c:1530) needs an air action with id
//!   0x80-0x9F and zeroes only `forwardVel` and `vel[1]`: `vel[0]`, `vel[2]`
//!   and `slideVelX/Z` keep the hyperspeed.
//! - When the grab point is below the floor, set_pole_position
//!   (mario_actions_automatic.c:58-93) gives ACT_IDLE at once, with Mario at
//!   the trunk.
//! - On that IDLE frame, stick + Z goes idle -> walking (facing = stick) ->
//!   crouch slide in one frame, and update_sliding recomputes `forwardVel`
//!   as +|slideVel| when the facing is within 90° of the stored travel.
//! - C-up on the same frame puts the camera in C-up mode, so the next frame
//!   the crouch slide becomes ACT_BRAKING (mario_actions_moving.c:1502),
//!   which re-aims the velocity along the facing and loses only ~4 a frame.
//!   In BRAKING with first person on, the stick and A are ignored; B goes to
//!   a move punch, and with A down that becomes a jump kick (fv kept). A on
//!   the crouch slide frame instead jumps (vy 42 + fv/4, G04).
//!
//! TAS 2026 f22607-22611 (BoB tree (4208, 927, 3772)): LONG_JUMP at -415;
//! IDLE fv 0, |v| 415.5; Z + C-up with the stick -> CROUCH_SLIDE +379.7;
//! BRAKING; A + B -> JUMP_KICK 371.8.
//!
//! Aimed variants: per pole also one objective per aim point (the nearest
//! 2 higher poles within 12000 and the climb places of hyperclimb.rs) whose
//! IDLE stick points exactly at it (±2° from the genome), success also
//! needing the travel within 30° of it: a 9300-unit hop to the next tree
//! (TAS BoB) needs the facing right to about 0.5°.
//!
//! Objective: one per pole object (INTERACT_POLE: trees, poles) ahead on
//! Mario's velocity ray (within 25° and 150 to the side, within 3000) while
//! he is at |vel_xz| >= 150 in a grabbing air action, or just after the
//! touch (fv 0 with the speed still in `vel`).
//! - ETA: before the touch the xz distance to the trunk / |vel_xz| + 1 +
//!   [`REDIRECT_FRAMES`] (`Lost` once the speed is gone), after it the
//!   redirect's frames left (`Lost` past the window);
//! - success: within 10 frames of the touch, crouch slide, braking or a
//!   jump with `forward_vel >= 0.8 x` the stored |vel_xz|;
//! - inputs ([`PoleRedirect::pad_overlay`]): before the touch the genome's
//!   stick and no buttons; on the pole (grabbed above the floor) stick down
//!   to slide to the floor; on the IDLE frame the genome's stick at full tilt
//!   (its direction is the redirect; a key frame) + Z + C-up; in the crouch
//!   slide Z + C-up held (or A if the genome presses it: jump now); in
//!   BRAKING A + B.

use std::sync::Arc;

use obrrt_core::buttons::{A_BUTTON, B_BUTTON, U_CBUTTONS, Z_TRIG};
use obrrt_core::layout::{ACT_FLAG_AIR, ACT_FLAG_ON_POLE, ACT_FLAG_SWIMMING, INTERACT_POLE};
use obrrt_core::{Eta, GamePad, Mem, Objective, PadOverlay, Precision, St};

const ACT_BRAKING: u32 = 0x0400_0445;
const ACT_CROUCH_SLIDE: u32 = 0x0480_8459;
const ACT_JUMP: u32 = 0x0300_0880;
const ACT_DOUBLE_JUMP: u32 = 0x0300_0881;
const ACT_JUMP_KICK: u32 = 0x0180_08AC;
const ACT_MOVE_PUNCHING: u32 = 0x0080_0457;
/// Actions that carry the redirected speed on.
const CARRY: [u32; 6] = [ACT_CROUCH_SLIDE, ACT_BRAKING, ACT_JUMP, ACT_DOUBLE_JUMP, ACT_JUMP_KICK, ACT_MOVE_PUNCHING];

/// Hyperspeed: below this nothing is worth storing for tight ray-hit hand-offs.
pub(super) const MIN_SPEED: f32 = 150.0;
const MAX_DIST: f32 = 3000.0;
/// cos 25°.
const MIN_COS: f32 = 0.906;
/// Sideways miss of the velocity ray (the tree's hitbox radius is 80, and
/// air steering moves Mario sideways at most 10 a frame).
const MAX_MISS: f32 = 150.0;
/// Proactive Phase-0 pre-aim cone gates: wider speed, distance, and forward cone
/// so hyperspeed Mario bends his trajectory into nearby poles/trees.
const PRE_AIM_MIN_SPEED: f32 = 100.0;
const PRE_AIM_MAX_DIST: f32 = 2500.0;
/// cos 35°.
const PRE_AIM_MIN_COS: f32 = 0.81915;
const PRE_AIM_MAX_DY: f32 = 800.0;
const PRE_AIM_MAX_POLES: usize = 2;
/// Frames after the touch for the redirect.
const WINDOW: usize = 10;
/// Frames from the touch to the carrying action: IDLE + stick + Z -> crouch
/// slide in one frame, braking the next (TAS f22608-22610).
const REDIRECT_FRAMES: f64 = 2.0;

/// Horizontal speed (|vel_xz|): the stored speed survives the touch here.
pub(super) fn hspeed(s: &St) -> f32 {
    s.vel[0].hypot(s.vel[2])
}

/// The pole objects in `b` (trees, poles: INTERACT_POLE).
pub(super) fn poles(b: &St) -> Vec<[f32; 3]> {
    b.objects().iter().filter(|o| o.interact_type == INTERACT_POLE).map(|o| o.pos).collect()
}

/// Mario is flying at `min_speed`+ in an action interact_pole accepts, with
/// `pole` ahead on his velocity ray.
pub(super) fn approaching(s: &St, pole: [f32; 3], min_speed: f32) -> bool {
    let id = s.action & 0x1FF;
    let v = hspeed(s);
    if s.action & ACT_FLAG_AIR == 0 || !(0x80..0xA0).contains(&id) || v < min_speed {
        return false;
    }
    let (dx, dz) = (pole[0] - s.pos[0], pole[2] - s.pos[2]);
    let d = dx.hypot(dz);
    if !(1.0..=MAX_DIST).contains(&d) || (s.pos[1] - (pole[1] + 150.0)).abs() > 600.0 {
        return false;
    }
    let (ux, uz) = (s.vel[0] / v, s.vel[2] / v);
    let along = dx * ux + dz * uz;
    let miss = (dx * uz - dz * ux).abs();
    along >= MIN_COS * d && miss <= MAX_MISS
}

/// Proactive Phase-0 pre-aim gate: hyperspeed Mario (`hspeed >= 100`) with a
/// pole/tree within `2500u` and inside a wider `<= 35°` forward cone (or within
/// air-steering turning reach) so he can bend his trajectory onto the trunk.
pub fn pre_aiming(s: &St, pole: [f32; 3]) -> bool {
    let v = hspeed(s);
    if !s.alive() || v < PRE_AIM_MIN_SPEED {
        return false;
    }
    let id = s.action & 0x1FF;
    let grabbing_air = s.action & ACT_FLAG_AIR != 0 && (0x80..0xA0).contains(&id);
    let fast_ground = s.action & (ACT_FLAG_AIR | ACT_FLAG_ON_POLE | ACT_FLAG_SWIMMING) == 0;
    if !grabbing_air && !fast_ground {
        return false;
    }
    let (dx, dz) = (pole[0] - s.pos[0], pole[2] - s.pos[2]);
    let d = dx.hypot(dz);
    if !(1.0..=PRE_AIM_MAX_DIST).contains(&d) || (s.pos[1] - (pole[1] + 150.0)).abs() > PRE_AIM_MAX_DY {
        return false;
    }
    let (ux, uz) = (s.vel[0] / v, s.vel[2] / v);
    let along = dx * ux + dz * uz;
    let miss = (dx * uz - dz * ux).abs();
    let steer_reach = (80.0 + 10.0 * (d / v)).min(450.0);
    along >= PRE_AIM_MIN_COS * d || (along >= 0.5 * d && miss <= steer_reach)
}

/// Just touched `pole`: at its trunk, off the pole (IDLE: the grab point
/// was below the floor), with fv 0 and the speed still in `vel`.
pub(super) fn touched(s: &St, pole: [f32; 3], min_speed: f32) -> bool {
    s.action & ACT_FLAG_ON_POLE == 0 && at_trunk(s, pole, min_speed)
}

/// Grabbed `pole` above the floor with the speed still in `vel` (pole
/// actions never write it): sliding down to the floor gives the IDLE of
/// [`touched`] (set_pole_position's floor test; TAS f22607: GRAB_POLE_SLOW
/// before the IDLE).
pub(super) fn on_pole(s: &St, pole: [f32; 3], min_speed: f32) -> bool {
    s.action & ACT_FLAG_ON_POLE != 0 && at_trunk(s, pole, min_speed)
}

fn at_trunk(s: &St, pole: [f32; 3], min_speed: f32) -> bool {
    s.forward_vel.abs() < 0.5 && hspeed(s) >= min_speed && s.hdist(pole) < 60.0 && s.alive()
}

/// Full-tilt camera-relative stick along world yaw `yaw` (s16).
/// adjust_analog_stick (game_init.c) moves each raw axis 6 towards 0 and
/// intendedYaw comes from the adjusted values: aim those, add the 6 back.
fn stick_yaw(s: &St, yaw: f32) -> (i8, i8) {
    let rel = yaw - s.cam_yaw as f32 * std::f32::consts::TAU / 65536.0;
    let raw = |v: f32| if v.abs() < 0.5 { 0 } else { (v + 6.0 * v.signum()).round().clamp(-127.0, 127.0) as i8 };
    (raw(121.0 * rel.sin()), raw(-121.0 * rel.cos()))
}

/// Aim points for a redirect at `pole`: the nearest 2 other poles 300+
/// higher within 12000 xz (the next redirect: TAS BoB tree 1 -> tree 2,
/// 9300 away, so the facing must be right to ~0.5°) and the climb places
/// of [`super::hyperclimb::PLACES`] in the zone.
fn aims(b: &St, pole: [f32; 3]) -> Vec<[f32; 3]> {
    let hd = |p: [f32; 3]| (p[0] - pole[0]).hypot(p[2] - pole[2]);
    let mut v: Vec<[f32; 3]> = poles(b).into_iter().filter(|&p| p[1] - pole[1] >= 300.0 && hd(p) <= 12000.0).collect();
    v.sort_by(|a, c| hd(*a).total_cmp(&hd(*c)));
    v.truncate(2);
    v.extend(
        super::hyperclimb::PLACES
            .iter()
            .filter(|p| p.0 == b.level as u32 && p.1 == b.area && p.3[1] - pole[1] >= 300.0)
            .map(|p| p.3),
    );
    v
}

pub struct PoleRedirect {
    pole: [f32; 3],
    /// Aim the redirect here (the IDLE frame's stick points at it, the
    /// genome's stick x bends it ±2°); None: the genome's direction.
    aim: Option<[f32; 3]>,
}

impl PoleRedirect {
    pub fn generate(b: &St, out: &mut Vec<Arc<dyn Objective>>) {
        if hspeed(b) < PRE_AIM_MIN_SPEED || !b.controllable() {
            return;
        }
        let mut tight: Vec<[f32; 3]> = Vec::new();
        let mut pre: Vec<(f32, [f32; 3])> = Vec::new();
        for pole in poles(b) {
            if approaching(b, pole, MIN_SPEED)
                || touched(b, pole, PRE_AIM_MIN_SPEED)
                || on_pole(b, pole, PRE_AIM_MIN_SPEED)
            {
                tight.push(pole);
            } else if pre_aiming(b, pole) {
                pre.push((b.hdist(pole), pole));
            }
        }
        pre.sort_by(|a, c| a.0.total_cmp(&c.0));
        let mut chosen = tight;
        for (_, p) in pre.into_iter().take(PRE_AIM_MAX_POLES) {
            chosen.push(p);
        }
        for pole in chosen {
            let o = PoleRedirect { pole, aim: None };
            if o.start(b) {
                out.push(Arc::new(o));
                for aim in aims(b, pole) {
                    out.push(Arc::new(PoleRedirect { pole, aim: Some(aim) }));
                }
            }
        }
    }

    fn start(&self, s: &St) -> bool {
        s.alive()
            && (approaching(s, self.pole, MIN_SPEED)
                || pre_aiming(s, self.pole)
                || touched(s, self.pole, PRE_AIM_MIN_SPEED)
                || on_pole(s, self.pole, PRE_AIM_MIN_SPEED))
    }
}

impl Objective for PoleRedirect {
    /// Dense adds (`OBRRT_DENSE_EVERY=obj`): technique setups are frame-precise: every state, mid-air too.
    fn dense_keep(&self) -> obrrt_core::DenseKeep {
        obrrt_core::DenseKeep::Every { n: 1, air: true }
    }
    fn kind(&self) -> &'static str {
        "Tech::PoleRedirect"
    }
    fn key(&self) -> String {
        let p = self.pole;
        match self.aim {
            None => format!("Tech::PoleRedirect {:.0},{:.0},{:.0}", p[0], p[1], p[2]),
            Some(a) => format!("Tech::PoleRedirect {:.0},{:.0},{:.0} aim {:.0},{:.0},{:.0}", p[0], p[1], p[2], a[0], a[1], a[2]),
        }
    }
    fn obj_weight(&self, b: &St) -> f64 {
        if self.start(b) { super::hyperwalk::SPEND_WEIGHT } else { 0.0 }
    }
    fn base_criteria(&self, s: &St) -> bool {
        self.start(s)
    }
    // 2500 at 100 is 25 frames, plus pre-aim steer and the redirect window.
    fn ga_budget(&self) -> Option<obrrt_core::GaBudget> {
        Some(obrrt_core::GaBudget { population: 24, generations: 5, horizon: 50 })
    }
    fn eta(&self, s: &St, _start: &St, mem: &mut Mem) -> Eta {
        // mem: flag M_TOUCH once the touch happened (the first touched
        // state), f[0] the stored speed there, f[1] frames since it.
        const M_TOUCH: u32 = 1;
        if mem.flags & M_TOUCH == 0 {
            if touched(s, self.pole, PRE_AIM_MIN_SPEED) {
                mem.flags |= M_TOUCH;
                mem.f[0] = hspeed(s) as f64;
                mem.f[1] = 0.0;
                return Eta::Frames(REDIRECT_FRAMES);
            }
            if !s.alive() || !(hspeed(s) >= PRE_AIM_MIN_SPEED || on_pole(s, self.pole, PRE_AIM_MIN_SPEED)) {
                // The speed is gone before the touch: nothing to store.
                return Eta::Lost;
            }
            if on_pole(s, self.pole, PRE_AIM_MIN_SPEED) {
                // Grabbed above the floor: the slide down to the IDLE touch
                // isn't counted (it would raise the ETA at the grab).
                return Eta::Frames(1.0 + REDIRECT_FRAMES);
            }
            // Phase-0 steer-to-trunk gradient: flight time + lateral ray-alignment frames.
            let (dx, dz) = (self.pole[0] - s.pos[0], self.pole[2] - s.pos[2]);
            let d = dx.hypot(dz);
            let v = hspeed(s).max(1.0);
            let (ux, uz) = (s.vel[0] / v, s.vel[2] / v);
            let along = dx * ux + dz * uz;
            let miss = (dx * uz - dz * ux).abs();
            let align = ((miss - 75.0).max(0.0) / 40.0) as f64 + if along < 0.0 { 15.0 } else { 0.0 };
            let ground_pen = if s.action & ACT_FLAG_AIR == 0 { 2.0 } else { 0.0 };
            return Eta::Frames((d / v) as f64 + align + ground_pen + 1.0 + REDIRECT_FRAMES);
        }
        mem.f[1] += 1.0;
        if mem.f[1] > WINDOW as f64 || !s.alive() {
            return Eta::Lost;
        }
        let stored = mem.f[0] as f32;
        // With an aim, travelling within 30° of it.
        let aimed = self.aim.is_none_or(|a| {
            let (dx, dz) = (a[0] - s.pos[0], a[2] - s.pos[2]);
            let d = dx.hypot(dz).max(1.0);
            (dx * s.vel[0] + dz * s.vel[2]) / (d * hspeed(s).max(1.0)) >= 0.866
        });
        if CARRY.contains(&s.action) && s.forward_vel >= 0.8 * stored && aimed {
            return Eta::Done;
        }
        Eta::Frames((REDIRECT_FRAMES - mem.f[1]).max(1.0))
    }
    fn precision(&self) -> Precision {
        Precision::Precise
    }
    fn success_value(&self) -> f64 {
        2.0
    }
    fn steer_target(&self, s: &St) -> Option<[f32; 3]> {
        // Seed: bend trajectory into the trunk low on the pole, then out toward aim / stored travel.
        if touched(s, self.pole, PRE_AIM_MIN_SPEED) || s.hdist(self.pole) < 60.0 {
            if let Some(a) = self.aim {
                return Some(a);
            }
            let v = hspeed(s).max(1.0);
            Some([s.pos[0] + 1000.0 * s.vel[0] / v, s.pos[1], s.pos[2] + 1000.0 * s.vel[2] / v])
        } else {
            let v = hspeed(s).max(1.0);
            let (dx, dz) = (self.pole[0] - s.pos[0], self.pole[2] - s.pos[2]);
            let (ux, uz) = (s.vel[0] / v, s.vel[2] / v);
            let cross = dx * uz - dz * ux;
            // Lead laterally across the velocity ray to pull Mario onto the trunk hitbox.
            let lead = (cross.abs() - 60.0).clamp(0.0, 260.0) * cross.signum();
            Some([self.pole[0] + uz * lead, self.pole[1] + 80.0, self.pole[2] - ux * lead])
        }
    }
    fn pad_overlay(&self) -> Option<PadOverlay> {
        let (pole, aim) = (self.pole, self.aim);
        Some(PadOverlay::keyed(move |traj, played, g| {
            let s = traj.last().unwrap();
            if on_pole(s, pole, PRE_AIM_MIN_SPEED) {
                // Slide down to the floor (stick down; Z would drop off and
                // lose the speed).
                return (GamePad::new(0, 0, -127), false);
            }
            let Some(t) = traj.iter().position(|s| touched(s, pole, PRE_AIM_MIN_SPEED)) else {
                // Approach: genome stick bends trajectory onto the trunk; on ground allow A to hop into grab air.
                let btn = if s.action & ACT_FLAG_AIR == 0 { g.button & A_BUTTON } else { 0 };
                return (GamePad::new(btn, g.stick_x, g.stick_y), false);
            };
            let held = |b: u16| played.last().is_some_and(|p| p.button & b != 0);
            if t == traj.len() - 1 {
                // The IDLE frame: stick (full tilt in the genome's direction,
                // else along the stored travel) + Z + C-up.
                let yaw = if let Some(a) = aim {
                    (a[0] - s.pos[0]).atan2(a[2] - s.pos[2]) + g.stick_x as f32 / 127.0 * 2f32.to_radians()
                } else if (g.stick_x as i32).abs() + (g.stick_y as i32).abs() >= 16 {
                    let rel = (g.stick_x as f32).atan2(-(g.stick_y as f32));
                    rel + s.cam_yaw as f32 * std::f32::consts::TAU / 65536.0
                } else {
                    s.vel[0].atan2(s.vel[2])
                };
                let (x, y) = stick_yaw(s, yaw);
                return (GamePad::new(Z_TRIG | U_CBUTTONS, x, y), true);
            }
            match s.action {
                ACT_CROUCH_SLIDE if g.button & A_BUTTON != 0 && !held(A_BUTTON) => {
                    (GamePad::new(A_BUTTON, g.stick_x, g.stick_y), true)
                }
                ACT_CROUCH_SLIDE => (GamePad::new(Z_TRIG | U_CBUTTONS, g.stick_x, g.stick_y), false),
                // A down + a new B: move punch -> jump kick.
                ACT_BRAKING => (GamePad::new(A_BUTTON | if held(B_BUTTON) { 0 } else { B_BUTTON }, 0, 0), false),
                _ => (g, false),
            }
        }))
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::extra::tech::testkit::{ACT_WALKING, obj, st, with};
    use obrrt_core::fold;
    use obrrt_core::layout::ACT_IDLE;

    const ACT_LONG_JUMP: u32 = 0x0300_0888;
    const ACT_GRAB_POLE_SLOW: u32 = 0x0010_0341;

    fn pole_obj(slot: u16, pos: [f32; 3]) -> obrrt_core::Obj {
        let mut o = obj("bhvTree", slot, pos, 0, 0);
        o.interact_type = INTERACT_POLE;
        o
    }

    #[test]
    fn wider_pre_aim_cone_activates_and_guards_slow_or_off_cone_states() {
        // Pole at 30° off velocity vector (+Z), distance 1800u.
        let angle = 30.0f32.to_radians();
        let pole_pos = [1800.0 * angle.sin(), 0.0, 1800.0 * angle.cos()];
        let pole = pole_obj(4, pole_pos);

        // Flying at hspeed = 115 in LONG_JUMP (0x88, in 0x80..0xA0) in WF (no BoB PLACES):
        // tight `approaching(..., 150)` is FALSE, but proactive `pre_aiming` is TRUE!
        let mut s = with(st(24, 1, [0.0, 100.0, 0.0], ACT_LONG_JUMP), vec![pole.clone()]);
        s.vel = [0.0, 0.0, 115.0];
        assert!(!approaching(&s, pole_pos, MIN_SPEED));
        assert!(pre_aiming(&s, pole_pos));

        let mut out = Vec::new();
        PoleRedirect::generate(&s, &mut out);
        assert_eq!(out.len(), 1, "expected 1 proactive PoleRedirect");
        assert!(out[0].base_criteria(&s));
        let starget = out[0].steer_target(&s).expect("steer target");
        // Lead target should pull further right (+X) than the raw pole to bend velocity onto trunk.
        assert!(starget[0] >= pole_pos[0], "steer target should lead laterally onto trunk: {starget:?}");

        // Slow walking (hspeed = 32 < 100): must NOT activate!
        let mut slow = with(st(9, 1, [0.0, 0.0, 0.0], ACT_WALKING), vec![pole.clone()]);
        slow.vel = [0.0, 0.0, 32.0];
        out.clear();
        PoleRedirect::generate(&slow, &mut out);
        assert!(out.is_empty());

        // Pole behind Mario (-Z): must NOT activate!
        let behind_pole = pole_obj(5, [0.0, 0.0, -500.0]);
        let mut behind = with(st(9, 1, [0.0, 100.0, 0.0], ACT_LONG_JUMP), vec![behind_pole]);
        behind.vel = [0.0, 0.0, 140.0];
        out.clear();
        PoleRedirect::generate(&behind, &mut out);
        assert!(out.is_empty());

        // Pole far outside 35° cone AND outside steering reach (55° at 2000u): must NOT activate!
        let wide_ang = 55.0f32.to_radians();
        let wide_pole = pole_obj(6, [2000.0 * wide_ang.sin(), 0.0, 2000.0 * wide_ang.cos()]);
        let mut wide = with(st(9, 1, [0.0, 100.0, 0.0], ACT_LONG_JUMP), vec![wide_pole]);
        wide.vel = [0.0, 0.0, 120.0];
        out.clear();
        PoleRedirect::generate(&wide, &mut out);
        assert!(out.is_empty());

        // Pole beyond 2500u at hspeed=115: must NOT activate!
        let far_pole = pole_obj(7, [0.0, 0.0, 2800.0]);
        let mut far = with(st(9, 1, [0.0, 100.0, 0.0], ACT_LONG_JUMP), vec![far_pole]);
        far.vel = [0.0, 0.0, 115.0];
        out.clear();
        PoleRedirect::generate(&far, &mut out);
        assert!(out.is_empty());
    }

    #[test]
    fn phase0_steer_to_trunk_through_touch_to_redirect_done_is_monotonic() {
        let pole_pos = [600.0, 0.0, 1400.0]; // ~23° off +Z, dist ~1523
        let obj = PoleRedirect { pole: pole_pos, aim: None };

        // Step 0: Off-ray approach at hspeed=120.
        let mut s0 = st(9, 1, [0.0, 100.0, 0.0], ACT_LONG_JUMP);
        s0.vel = [0.0, 0.0, 120.0];

        // Step 1: Steered closer & aligned onto trunk ray.
        let mut s1 = s0.clone();
        s1.pos = [300.0, 80.0, 700.0];
        s1.vel = [48.0, 0.0, 110.0];

        // Step 2: Grabbed pole above floor (on_pole).
        let mut s2 = s1.clone();
        s2.pos = [590.0, 120.0, 1390.0];
        s2.action = ACT_GRAB_POLE_SLOW;
        s2.forward_vel = 0.0;

        // Step 3: Slid to floor -> ACT_IDLE with stored speed in vel (touched).
        let mut s3 = s2.clone();
        s3.pos = [590.0, 0.0, 1390.0];
        s3.action = ACT_IDLE;
        s3.forward_vel = 0.0;

        // Step 4: Redirected into CROUCH_SLIDE at >= 0.8 * stored -> Done!
        let mut s4 = s3.clone();
        s4.action = ACT_CROUCH_SLIDE;
        s4.forward_vel = 110.0;

        let (met, etas) = fold(&obj, &[s0, s1, s2, s3, s4]);
        assert_eq!(met, Some(4), "{etas:?}");
        for w in etas[..4].windows(2) {
            assert!(w[1].frames() < w[0].frames(), "PoleRedirect ETA not strictly decreasing: {etas:?}");
        }
        assert_eq!(etas[4], Eta::Done);
    }
}
