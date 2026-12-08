//! 120-Star Castle Directives (`star120`):
//!   1. `Tech::ToadHmcKnockback` — Castle Basement (`L6 A3`) HMC Toad star grab +
//!      wall jump-kick knockback (`fv = -48.0`, zero air drag during `ACT_FALL_AFTER_STAR_GRAB`)
//!      gliding directly onto the HMC metal portal `[2280, -1689, -2825]`.
//!   2. `TtcClock::EnterAt` — Castle Upstairs (`L6 A2`) Tick Tock Clock timed entry
//!      reading `bhvClockMinuteHand`'s `oFaceAngleRoll` (`Obj::value`) against SM64's exact
//!      `clock_arm.inc.c` sector thresholds to enter TTC (`LEVEL_TTC = 14`) at the chosen
//!      `gTTCSpeedSetting` (`STOPPED=3`, `SLOW=0`, `FAST=1`, `RANDOM=2`).

use std::sync::Arc;

use obrrt_core::buttons::{A_BUTTON, B_BUTTON};
use obrrt_core::layout::{ACT_FLAG_AIR, LEVEL_CASTLE, LEVEL_HMC, LEVEL_TTC};
use obrrt_core::{DenseKeep, Eta, GaBudget, GamePad, Mem, Objective, PadOverlay, Precision, St, dist, frames_for};

use super::enabled;
use crate::moves::camera_stick;

// ---------------------------------------------------------------- Constants

/// `SAVE_FLAG_COLLECTED_TOAD_STAR_1` (`save_file.h:107`): HMC Toad in Castle Basement.
pub const SAVE_FLAG_TOAD_STAR_1: u32 = 0x0100_0000;

/// Anchor near HMC Toad in Castle Basement (`L6 A3`).
pub const TOAD_ANCHOR: [f32; 3] = [1800.0, -1580.0, -1950.0];
pub const TOAD_RADIUS: f32 = 700.0;
/// Wall plane behind HMC Toad (`z = -1918`) that triggers `check_kick_or_punch_wall` -> `fv = -48.0`.
pub const TOAD_WALL_Z: f32 = -1918.0;
/// HMC metal portal in Castle Basement (`L6 A3`).
pub const HMC_PORTAL: [f32; 3] = [2280.0, -1689.0, -2825.0];

const ACT_JUMP_KICK: u32 = 0x0180_08AC;
const ACT_FALL_AFTER_STAR_GRAB: u32 = 0x0000_1904;

/// `gTTCSpeedSetting` values (`include/object_constants.h:126-129`).
pub const TTC_SPEED_SLOW: u8 = 0;
pub const TTC_SPEED_FAST: u8 = 1;
pub const TTC_SPEED_RANDOM: u8 = 2;
pub const TTC_SPEED_STOPPED: u8 = 3;

/// `bhvClockMinuteHand` angular velocity per frame (`data/behavior_data.c:2210`: `SET_INT(oAngleVelRoll, -0x180)`).
const CLOCK_ROLL_STEP: u16 = 0x0180;

/// TTC clock face trigger anchor in Castle Upstairs (`L6 A2`).
pub const TTC_CLOCK_FACE: [f32; 3] = [-205.0, 2500.0, 7000.0];
pub const TTC_TRIGGER_RADIUS: f32 = 1400.0;
/// TTC painting center (`painting_table.rs`: corner `[0, 2713.6, 7232.5]`, size `409.6`, yaw `180`;
/// live warp triggers at `y ~ 2611..2860, z ~ 7282`).
pub const TTC_PAINTING_CENTER: [f32; 3] = [-205.0, 2820.0, 7282.0];
/// Top step directly in front of the TTC clock face (`y = 2714, z = 7060`, ~8f running jump to painting warp).
pub const TTC_WAIT_SPOT: [f32; 3] = [-205.0, 2714.0, 7060.0];

// ---------------------------------------------------------------- Registration

pub fn generate_level(b: &St, out: &mut Vec<Arc<dyn Objective>>) {
    if !enabled("star120") {
        return;
    }
    if ToadHmcKnockback::applies(b) {
        out.push(Arc::new(ToadHmcKnockback));
    }
    if TtcClockEnterAt::in_range(b) {
        for speed in [TTC_SPEED_STOPPED, TTC_SPEED_SLOW, TTC_SPEED_FAST, TTC_SPEED_RANDOM] {
            out.push(Arc::new(TtcClockEnterAt { target_speed: speed }));
        }
    }
}

// ---------------------------------------------------------------- 1. Tech::ToadHmcKnockback

fn spawned_toad_star(s: &St) -> Option<[f32; 3]> {
    s.objects()
        .iter()
        .find(|o| o.bhv_name() == "bhvSpawnedStarNoLevelExit" && dist(o.pos, TOAD_ANCHOR) < TOAD_RADIUS)
        .map(|o| o.pos)
}

fn toad_star_collected(s: &St, start: &St) -> bool {
    (s.save_flags & SAVE_FLAG_TOAD_STAR_1) != 0 || s.stars > start.stars
}

pub struct ToadHmcKnockback;

impl ToadHmcKnockback {
    pub fn applies(s: &St) -> bool {
        s.level as u32 == LEVEL_CASTLE
            && s.area == 3
            && s.alive()
            && s.controllable()
            && s.dist(TOAD_ANCHOR) < TOAD_RADIUS
            && ((s.save_flags & SAVE_FLAG_TOAD_STAR_1) == 0 || spawned_toad_star(s).is_some())
    }
}

impl Objective for ToadHmcKnockback {
    fn dense_keep(&self) -> DenseKeep {
        DenseKeep::Every { n: 2, air: true }
    }
    fn kind(&self) -> &'static str {
        "Tech::ToadHmcKnockback"
    }
    fn key(&self) -> String {
        "Tech::ToadHmcKnockback".into()
    }
    fn obj_weight(&self, b: &St) -> f64 {
        if Self::applies(b) {
            if spawned_toad_star(b).is_some() { 30.0 } else { 20.0 }
        } else {
            0.0
        }
    }
    fn base_criteria(&self, s: &St) -> bool {
        Self::applies(s)
    }
    fn ga_budget(&self) -> Option<GaBudget> {
        Some(GaBudget { population: 24, generations: 6, horizon: 240 })
    }
    fn precision(&self) -> Precision {
        Precision::Precise
    }
    fn needs_objects(&self) -> bool {
        true
    }
    fn kinship(&self) -> u32 {
        10
    }
    fn success_value(&self) -> f64 {
        18.0
    }
    fn eta(&self, s: &St, start: &St, _mem: &mut Mem) -> Eta {
        if s.level as u32 == LEVEL_HMC {
            return Eta::Done;
        }
        if s.level as u32 != LEVEL_CASTLE || s.area != 3 || !s.alive() {
            return Eta::Lost;
        }
        let got_star = toad_star_collected(s, start);
        let d_portal = dist(s.pos, HMC_PORTAL);
        if got_star && d_portal < 180.0 {
            return Eta::Done;
        }
        if got_star {
            // Reward the exact -48.0 zero-air-drag knockback glide during ACT_FALL_AFTER_STAR_GRAB.
            if s.forward_vel <= -30.0 {
                let air_bonus = if s.action == ACT_FALL_AFTER_STAR_GRAB { 0.0 } else { 2.0 };
                return Eta::Frames((d_portal / (-s.forward_vel).max(40.0)) as f64 + air_bonus);
            }
            return Eta::Frames(frames_for(d_portal) + 25.0);
        }
        if let Some(star_pos) = spawned_toad_star(s) {
            let kick_pen = if s.action == ACT_JUMP_KICK && (s.pos[2] - TOAD_WALL_Z).abs() < 120.0 {
                0.0
            } else {
                8.0
            };
            Eta::Frames(frames_for(dist(s.pos, star_pos)) + kick_pen + frames_for(dist(star_pos, HMC_PORTAL)) + 25.0)
        } else {
            Eta::Frames(frames_for(dist(s.pos, TOAD_ANCHOR)) + 50.0 + frames_for(dist(TOAD_ANCHOR, HMC_PORTAL)))
        }
    }
    fn steer_target(&self, s: &St) -> Option<[f32; 3]> {
        if (s.save_flags & SAVE_FLAG_TOAD_STAR_1) != 0 {
            Some(HMC_PORTAL)
        } else if let Some(star_pos) = spawned_toad_star(s) {
            Some(star_pos)
        } else {
            Some(TOAD_ANCHOR)
        }
    }
    fn steer_button(&self, s: &St) -> u16 {
        if (s.save_flags & SAVE_FLAG_TOAD_STAR_1) == 0 && spawned_toad_star(s).is_none() && dist(s.pos, TOAD_ANCHOR) < 220.0 {
            B_BUTTON
        } else {
            0
        }
    }
    fn pad_overlay(&self) -> Option<PadOverlay> {
        Some(PadOverlay::keyed(|traj, played, g| {
            let s = traj.last().unwrap();
            let last_btn = played.last().map_or(0, |p| p.button);
            if s.in_dialog() {
                let btn = if last_btn & A_BUTTON != 0 { B_BUTTON } else { A_BUTTON };
                return (GamePad::new(btn, 0, 0), false);
            }
            if (s.save_flags & SAVE_FLAG_TOAD_STAR_1) == 0 {
                if let Some(star_pos) = spawned_toad_star(s) {
                    if s.action & ACT_FLAG_AIR != 0 && dist(s.pos, star_pos) < 180.0 && s.action != ACT_JUMP_KICK {
                        // Kick into the wall behind Toad (z = -1918) on the star-grab frame.
                        let wall_aim = [star_pos[0], star_pos[1], TOAD_WALL_Z + 80.0];
                        let (sx, sy) = camera_stick(s, wall_aim);
                        let b = if last_btn & B_BUTTON == 0 { B_BUTTON } else { 0 };
                        return (GamePad::new(b, sx, sy), true);
                    }
                }
            }
            (g, false)
        }))
    }
}

// ---------------------------------------------------------------- 2. TtcClock::EnterAt

/// Exact `clock_arm.inc.c:30-39` mapping from `bhvClockMinuteHand`'s `oFaceAngleRoll`
/// (`u16`, counting downward by `0x180` per frame) to `gTTCSpeedSetting`.
pub fn ttc_speed_for_roll(roll: u16) -> u8 {
    if roll < 0x0AAA || roll >= 0xF546 {
        TTC_SPEED_STOPPED
    } else if roll < 0x6AA4 {
        TTC_SPEED_FAST
    } else if roll < 0x954C {
        TTC_SPEED_RANDOM
    } else {
        TTC_SPEED_SLOW
    }
}

/// Exact number of frames until `roll` (stepping `-0x180` mod `0x10000` per frame)
/// enters `target_speed`'s sector (`0` if already inside).
pub fn frames_until_ttc_sector(roll: u16, target_speed: u8) -> u32 {
    let mut r = roll;
    for f in 0..=172u32 {
        if ttc_speed_for_roll(r) == target_speed {
            return f;
        }
        r = r.wrapping_sub(CLOCK_ROLL_STEP);
    }
    172
}

/// Number of frames remaining in `target_speed`'s sector from `roll` (`0` if outside).
pub fn ttc_sector_remaining(roll: u16, target_speed: u8) -> u32 {
    let mut r = roll;
    for f in 0..=172u32 {
        if ttc_speed_for_roll(r) != target_speed {
            return f;
        }
        r = r.wrapping_sub(CLOCK_ROLL_STEP);
    }
    172
}

fn minute_hand<'a>(s: &'a St) -> Option<&'a obrrt_core::Obj> {
    s.objects().iter().find(|o| o.bhv_name() == "bhvClockMinuteHand")
}

pub struct TtcClockEnterAt {
    pub target_speed: u8,
}

impl TtcClockEnterAt {
    pub fn new(target_speed: u8) -> Self {
        Self { target_speed }
    }

    pub fn in_range(s: &St) -> bool {
        s.level as u32 == LEVEL_CASTLE
            && s.area == 2
            && s.alive()
            && s.controllable()
            && !s.course_done(14)
            && s.dist(TTC_CLOCK_FACE) < TTC_TRIGGER_RADIUS
    }

    pub fn speed_name(&self) -> &'static str {
        match self.target_speed {
            TTC_SPEED_SLOW => "slow",
            TTC_SPEED_FAST => "fast",
            TTC_SPEED_RANDOM => "random",
            TTC_SPEED_STOPPED => "stopped",
            _ => "unknown",
        }
    }
}

impl Objective for TtcClockEnterAt {
    fn dense_keep(&self) -> DenseKeep {
        DenseKeep::EndOnly
    }
    fn kind(&self) -> &'static str {
        "TtcClock::EnterAt"
    }
    fn target_level(&self) -> Option<u16> {
        Some(LEVEL_TTC as u16)
    }
    fn key(&self) -> String {
        format!("TtcClock::EnterAt {}", self.speed_name())
    }
    fn obj_weight(&self, b: &St) -> f64 {
        if !Self::in_range(b) {
            return 0.0;
        }
        // Stopped (12 o'clock) is the most valuable 120-star TTC entry, followed by Slow/Fast/Random.
        match self.target_speed {
            TTC_SPEED_STOPPED => 22.0,
            TTC_SPEED_SLOW | TTC_SPEED_FAST => 16.0,
            _ => 10.0,
        }
    }
    fn base_criteria(&self, s: &St) -> bool {
        Self::in_range(s)
    }
    fn ga_budget(&self) -> Option<GaBudget> {
        Some(GaBudget { population: 24, generations: 6, horizon: 300 })
    }
    fn precision(&self) -> Precision {
        Precision::Precise
    }
    fn needs_objects(&self) -> bool {
        true
    }
    fn kinship(&self) -> u32 {
        10
    }
    fn success_value(&self) -> f64 {
        10.0
    }
    fn eta(&self, s: &St, _start: &St, mem: &mut Mem) -> Eta {
        const LOCKED: u32 = 1;
        if s.level as u32 == LEVEL_TTC {
            return if s.ttc_speed == self.target_speed { Eta::Done } else { Eta::Lost };
        }
        if s.level as u32 != LEVEL_CASTLE || s.area != 2 || !s.alive() {
            return Eta::Lost;
        }
        let travel = frames_for(dist(s.pos, TTC_PAINTING_CENTER));
        let Some(hand) = minute_hand(s) else {
            return Eta::Frames(travel + 40.0);
        };
        if hand.action >= 2 {
            // Painting warp already triggered and locked in `gTTCSpeedSetting`.
            if s.ttc_speed != self.target_speed {
                return Eta::Lost;
            }
            mem.f[0] = if mem.flags & LOCKED == 0 { 0.0 } else { mem.f[0] + 1.0 };
            mem.flags |= LOCKED;
            return Eta::Frames((2.0 - mem.f[0] * 0.05).max(0.1));
        }
        let roll = (hand.value & 0xFFFF) as u16;
        let wait = frames_until_ttc_sector(roll, self.target_speed) as f64;
        if wait > 12.0 {
            Eta::Frames(wait + frames_for(dist(s.pos, TTC_WAIT_SPOT)) + 10.0)
        } else {
            Eta::Frames(wait + travel)
        }
    }
    fn steer_target(&self, s: &St) -> Option<[f32; 3]> {
        if let Some(hand) = minute_hand(s) {
            if hand.action < 2 {
                let roll = (hand.value & 0xFFFF) as u16;
                let wait = frames_until_ttc_sector(roll, self.target_speed);
                let rem = ttc_sector_remaining(roll, self.target_speed);
                let too_early = wait > 12;
                let too_late_for_window = wait == 0 && rem <= 3 && dist(s.pos, TTC_PAINTING_CENTER) > 180.0;
                if too_early || too_late_for_window {
                    return Some(TTC_WAIT_SPOT);
                }
            }
        }
        Some(TTC_PAINTING_CENTER)
    }
    fn pad_overlay(&self) -> Option<PadOverlay> {
        let target_speed = self.target_speed;
        Some(PadOverlay::keyed(move |traj, played, g| {
            let s = traj.last().unwrap();
            let last_btn = played.last().map_or(0, |p| p.button);
            if let Some(hand) = minute_hand(s) {
                if hand.action >= 2 {
                    return (GamePad::new(0, 0, 0), false);
                }
                let roll = (hand.value & 0xFFFF) as u16;
                let wait = frames_until_ttc_sector(roll, target_speed);
                let rem = ttc_sector_remaining(roll, target_speed);
                let hold_off = wait > 12 || (wait == 0 && rem <= 3 && dist(s.pos, TTC_PAINTING_CENTER) > 180.0);
                if hold_off && s.hdist(TTC_WAIT_SPOT) < 120.0 && s.pos[1] >= 2680.0 {
                    // Staged on the y=2714 top step right in front of the clock: wait cleanly!
                    return (GamePad::new(0, 0, 0), true);
                }
                if !hold_off && s.hdist(TTC_WAIT_SPOT) < 260.0 && s.pos[1] >= 2580.0 {
                    // Window open (or <= 12f away) and Mario is on the clock step:
                    // build forward speed for ~3 frames then jump straight into the TTC painting!
                    let (sx, sy) = camera_stick(s, TTC_PAINTING_CENTER);
                    let jump = if (s.action & ACT_FLAG_AIR) == 0
                        && last_btn & A_BUTTON == 0
                        && (s.forward_vel >= 14.0 || s.pos[2] > 7085.0)
                    {
                        A_BUTTON
                    } else {
                        0
                    };
                    return (GamePad::new(jump, sx, sy), true);
                }
            }
            (g, false)
        }))
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::extra::tech::testkit::{ACT_WALKING, obj, st, with};
    use obrrt_core::fold;

    #[test]
    fn ttc_clock_roll_thresholds_match_clock_arm_c() {
        assert_eq!(ttc_speed_for_roll(0x0000), TTC_SPEED_STOPPED);
        assert_eq!(ttc_speed_for_roll(0x0AA9), TTC_SPEED_STOPPED);
        assert_eq!(ttc_speed_for_roll(0x0AAA), TTC_SPEED_FAST);
        assert_eq!(ttc_speed_for_roll(0x6AA3), TTC_SPEED_FAST);
        assert_eq!(ttc_speed_for_roll(0x6AA4), TTC_SPEED_RANDOM);
        assert_eq!(ttc_speed_for_roll(0x954B), TTC_SPEED_RANDOM);
        assert_eq!(ttc_speed_for_roll(0x954C), TTC_SPEED_SLOW);
        assert_eq!(ttc_speed_for_roll(0xF545), TTC_SPEED_SLOW);
        assert_eq!(ttc_speed_for_roll(0xF546), TTC_SPEED_STOPPED);
        assert_eq!(ttc_speed_for_roll(0xFFFF), TTC_SPEED_STOPPED);
    }

    #[test]
    fn ttc_clock_enter_at_eta_wait_and_speed_gate() {
        let mk = |pos: [f32; 3], roll: u16, hand_act: i32, level: u32, ttc_speed: u8| {
            let mut hand = obj("bhvClockMinuteHand", 5, [-205.0, 2918.0, 7222.0], hand_act, 0);
            hand.value = roll as i32;
            let mut s = with(st(level, 2, pos, ACT_WALKING), vec![hand]);
            s.ttc_speed = ttc_speed;
            s
        };

        let obj_stopped = TtcClockEnterAt::new(TTC_SPEED_STOPPED);
        let s0 = mk([-205.0, 2253.0, 6820.0], 0x2000, 1, LEVEL_CASTLE, 0);
        assert!(obj_stopped.base_criteria(&s0));
        // Minute hand counts down by 0x180 each frame -> wait frames decrease monotonically.
        let s1 = mk([-205.0, 2253.0, 6820.0], 0x2000 - 0x0600, 1, LEVEL_CASTLE, 0);
        let s2 = mk([-205.0, 2500.0, 7050.0], 0x0500, 1, LEVEL_CASTLE, 0);
        let s3 = mk([-205.0, 2860.0, 7232.0], 0x0500, 2, LEVEL_CASTLE, TTC_SPEED_STOPPED);
        let s4 = mk([0.0, 0.0, 0.0], 0x0500, 2, LEVEL_TTC, TTC_SPEED_STOPPED);
        let (met, etas) = fold(&obj_stopped, &[s0.clone(), s1, s2, s3, s4]);
        assert_eq!(met, Some(4), "{etas:?}");
        let f: Vec<f64> = etas[..4].iter().map(|e| e.frames()).collect();
        assert!(f.windows(2).all(|w| w[1] < w[0]), "ETA must decrease: {f:?}");

        // Entering TTC at the wrong speed is Lost.
        let wrong = mk([0.0, 0.0, 0.0], 0x4000, 2, LEVEL_TTC, TTC_SPEED_FAST);
        assert_eq!(obj_stopped.eta(&wrong, &s0, &mut Mem::default()), Eta::Lost);
    }

    #[test]
    fn toad_hmc_knockback_triggers_and_completes() {
        let mk = |pos: [f32; 3], action: u32, fv: f32, save_flags: u32, level: u32, has_star_obj: bool| {
            let objs = if has_star_obj {
                vec![obj("bhvSpawnedStarNoLevelExit", 12, [1800.0, -1420.0, -1950.0], 0, 0)]
            } else {
                vec![]
            };
            let mut s = with(st(level, 3, pos, action), objs);
            s.forward_vel = fv;
            s.save_flags = save_flags;
            s
        };

        let s0 = mk([1800.0, -1500.0, -1960.0], ACT_WALKING, 0.0, 0, LEVEL_CASTLE, false);
        assert!(ToadHmcKnockback.base_criteria(&s0));

        // Spawned star -> jump-kick at wall -> -48 knockback glide -> HMC portal / level 7.
        let s1 = mk([1800.0, -1450.0, -1950.0], ACT_WALKING, 10.0, 0, LEVEL_CASTLE, true);
        let s2 = mk([1800.0, -1420.0, -1930.0], ACT_JUMP_KICK, 20.0, 0, LEVEL_CASTLE, true);
        let s3 = mk([2000.0, -1550.0, -2350.0], ACT_FALL_AFTER_STAR_GRAB, -48.0, SAVE_FLAG_TOAD_STAR_1, LEVEL_CASTLE, false);
        let s4 = mk([2260.0, -1680.0, -2800.0], ACT_FALL_AFTER_STAR_GRAB, -48.0, SAVE_FLAG_TOAD_STAR_1, LEVEL_CASTLE, false);
        let (met, etas) = fold(&ToadHmcKnockback, &[s0.clone(), s1, s2, s3, s4]);
        assert_eq!(met, Some(4), "{etas:?}");
        let f: Vec<f64> = etas[..4].iter().map(|e| e.frames()).collect();
        assert!(f.windows(2).all(|w| w[1] < w[0]), "ETA must decrease: {f:?}");

        // Entering HMC (level 7) also completes immediately.
        let in_hmc = mk([0.0, 0.0, 0.0], ACT_WALKING, 0.0, SAVE_FLAG_TOAD_STAR_1, LEVEL_HMC, false);
        assert_eq!(ToadHmcKnockback.eta(&in_hmc, &s0, &mut Mem::default()), Eta::Done);

        // Once Toad star is already collected and no spawned star remains, doesn't trigger.
        let done_base = mk([1800.0, -1500.0, -1960.0], ACT_WALKING, 0.0, SAVE_FLAG_TOAD_STAR_1, LEVEL_CASTLE, false);
        assert!(!ToadHmcKnockback.base_criteria(&done_base));
    }
}
