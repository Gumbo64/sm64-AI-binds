//! Subtitle-mined ABC & Engine-Exploit Techniques (`SUBTITLE_CLAIMS_AUDIT.md`):
//!
//! 1. **`Tech::StarDanceClip` (`stardanceclip`, Claim #7 / 2.4 — ABC Part 4 / WF Tower 0xA):**
//!    Mario cannot ledge-grab out of `ACT_FORWARD_ROLLOUT`, **but** touching a star switches
//!    Mario into `ACT_FALL_AFTER_STAR_GRAB` (`0x0000_1904`), which *does* allow ledge grabs
//!    (up to `+180u`), snapping Mario onto higher platforms with `0` A-presses.
//!
//! 2. **`Tech::TurnAroundAirWalk` (`turnairwalk`, Claim #12b / 2.9 — *Unopenable Door*):**
//!    In `act_turning_around()` (`mario_actions_moving.c`), leaving the ground sets `ACT_FREEFALL`,
//!    **then** completing the turn later in the same function overwrites Mario's action back to
//!    `ACT_WALKING` (`0x0400_0440`) — granting **1 frame of airborne `ACT_WALKING`** over a ledge/OOB!

use std::f32::consts::TAU;
use std::sync::Arc;

use obrrt_core::buttons::{A_BUTTON, B_BUTTON};
use obrrt_core::{DenseKeep, Eta, GaBudget, GamePad, Mem, Objective, PadOverlay, Precision, St};

const ACT_WALKING: u32 = 0x0400_0440;
const ACT_TURNING_AROUND: u32 = 0x0000_0443;
const ACT_FINISH_TURNING_AROUND: u32 = 0x0000_0444;
const ACT_DIVE: u32 = 0x0188_088A;
const ACT_DIVE_SLIDE: u32 = 0x0088_0456;
const ACT_FORWARD_ROLLOUT: u32 = 0x0100_08A6;
const ACT_LEDGE_GRAB: u32 = 0x0800_034B;
const ACT_FALL_AFTER_STAR_GRAB: u32 = 0x0000_1904;
const ACT_STAR_DANCE_EXIT: u32 = 0x0000_1302;
const ACT_STAR_DANCE_NO_EXIT: u32 = 0x0000_1307;

fn stick_toward(s: &St, target: [f32; 3]) -> (i8, i8) {
    let yaw = ((target[0] - s.pos[0]).atan2(target[2] - s.pos[2]) * 32768.0 / std::f32::consts::PI) as i32;
    stick_along_yaw(s, yaw)
}

fn stick_along_yaw(s: &St, yaw: i32) -> (i8, i8) {
    let rel = (yaw - s.cam_yaw as i32) as f32 * TAU / 65536.0;
    let raw = |v: f32| {
        if v.abs() < 0.5 {
            0
        } else {
            (v + 6.0 * v.signum()).round().clamp(-127.0, 127.0) as i8
        }
    };
    (raw(121.0 * rel.sin()), raw(-121.0 * rel.cos()))
}

/// `Tech::StarDanceClip`: rollout into a nearby airborne star beside an elevated ledge so
/// `ACT_FALL_AFTER_STAR_GRAB` enables ledge-grabbing onto the higher platform (`0xA` legal!).
pub struct StarDanceClip {
    zone: (u16, u8),
    star_pos: [f32; 3],
    target_y: f32,
}

impl Objective for StarDanceClip {
    fn dense_keep(&self) -> DenseKeep {
        DenseKeep::Every { n: 2, air: true }
    }

    fn kind(&self) -> &'static str {
        "Tech::StarDanceClip"
    }

    fn key(&self) -> String {
        format!(
            "stardanceclip:{}_{}:{},{},{}",
            self.zone.0,
            self.zone.1,
            (self.star_pos[0] / 250.0).floor() as i32,
            (self.star_pos[1] / 250.0).floor() as i32,
            (self.star_pos[2] / 250.0).floor() as i32,
        )
    }

    fn obj_weight(&self, _: &St) -> f64 {
        16.0
    }

    fn base_criteria(&self, s: &St) -> bool {
        s.zone() == self.zone
            && s.alive()
            && s.hdist(self.star_pos) <= 900.0
            && (s.pos[1] - self.star_pos[1]).abs() <= 350.0
    }

    fn steer_target(&self, s: &St) -> Option<[f32; 3]> {
        (s.zone() == self.zone).then_some(self.star_pos)
    }

    fn precision(&self) -> Precision {
        Precision::Precise
    }

    fn ga_budget(&self) -> Option<GaBudget> {
        Some(GaBudget { population: 24, generations: 6, horizon: 120 })
    }

    fn pad_overlay(&self) -> Option<PadOverlay> {
        let star_pos = self.star_pos;
        Some(PadOverlay::keyed(move |traj, _pads, g| {
            if let Some(s) = traj.last() {
                let (sx, sy) = stick_toward(s, star_pos);
                let hd = s.hdist(star_pos);
                if s.action == ACT_DIVE_SLIDE && hd <= 360.0 {
                    // Rollout (B is 0xA-legal, A also allowed if not forbidden by CLI mask)
                    return (GamePad::new(g.button | B_BUTTON, sx, sy), false);
                }
                if s.action == ACT_WALKING && s.forward_vel >= 29.0 && hd <= 450.0 && hd >= 120.0 {
                    return (GamePad::new(B_BUTTON, sx, sy), false);
                }
                if matches!(s.action, ACT_FALL_AFTER_STAR_GRAB | ACT_FORWARD_ROLLOUT | ACT_DIVE) {
                    return (GamePad::new(0, sx, sy), false);
                }
            }
            (g, false)
        }))
    }

    fn eta(&self, s: &St, start: &St, _mem: &mut Mem) -> Eta {
        if s.zone() != self.zone || !s.alive() {
            return Eta::Lost;
        }
        // Done: grabbed higher ledge or landed in star dance on higher floor!
        if (s.action == ACT_LEDGE_GRAB && s.pos[1] >= self.target_y - 30.0)
            || (matches!(s.action, ACT_STAR_DANCE_EXIT | ACT_STAR_DANCE_NO_EXIT)
                && s.floor_y >= self.target_y - 20.0)
            || (s.stars > start.stars && s.pos[1] >= self.target_y - 20.0)
        {
            return Eta::Done;
        }
        if s.action == ACT_FALL_AFTER_STAR_GRAB {
            let dy = (self.target_y - s.pos[1]).max(0.0);
            return Eta::Frames(3.0 + dy as f64 * 0.04);
        }
        let d = s.dist(self.star_pos);
        let boost = if matches!(s.action, ACT_DIVE | ACT_DIVE_SLIDE | ACT_FORWARD_ROLLOUT) {
            0.0
        } else {
            6.0
        };
        Eta::Frames((d / 32.0) as f64 + boost + 5.0)
    }
}

/// `Tech::TurnAroundAirWalk`: triggers `ACT_TURNING_AROUND` right at a drop/ledge edge so
/// `act_turning_around()` sets `ACT_FREEFALL` when stepping off ground and immediately
/// overwrites it to **1f midair `ACT_WALKING`** on turn completion (Unopenable Door exploit).
pub struct TurnAroundAirWalk {
    zone: (u16, u8),
    cell: [i32; 3],
    start_y: f32,
}

impl Objective for TurnAroundAirWalk {
    fn dense_keep(&self) -> DenseKeep {
        DenseKeep::Every { n: 1, air: true }
    }

    fn kind(&self) -> &'static str {
        "Tech::TurnAroundAirWalk"
    }

    fn key(&self) -> String {
        format!(
            "turnairwalk:{}_{}:{},{},{}",
            self.zone.0, self.zone.1, self.cell[0], self.cell[1], self.cell[2]
        )
    }

    fn obj_weight(&self, _: &St) -> f64 {
        10.0
    }

    fn base_criteria(&self, s: &St) -> bool {
        s.zone() == self.zone && s.alive() && s.controllable()
    }

    fn precision(&self) -> Precision {
        Precision::Precise
    }

    fn ga_budget(&self) -> Option<GaBudget> {
        Some(GaBudget { population: 24, generations: 6, horizon: 60 })
    }

    fn pad_overlay(&self) -> Option<PadOverlay> {
        Some(PadOverlay::keyed(move |traj, _pads, g| {
            if let Some(s) = traj.last() {
                if s.action == ACT_WALKING && s.forward_vel >= 16.0 {
                    // Sharp 180-deg stick reversal triggers ACT_TURNING_AROUND near ledge!
                    let (sx, sy) = stick_along_yaw(s, s.yaw as i32 + 0x8000);
                    if g.button & A_BUTTON == 0 {
                        return (GamePad::new(0, sx, sy), false);
                    }
                } else if matches!(s.action, ACT_TURNING_AROUND | ACT_FINISH_TURNING_AROUND) {
                    let (sx, sy) = stick_along_yaw(s, s.yaw as i32 + 0x8000);
                    return (GamePad::new(0, sx, sy), false);
                }
            }
            (g, false)
        }))
    }

    fn eta(&self, s: &St, _start: &St, _mem: &mut Mem) -> Eta {
        if s.zone() != self.zone || !s.alive() {
            return Eta::Lost;
        }
        // Success: airborne ACT_WALKING! Mario's y is strictly above floor_y while action == ACT_WALKING!
        if s.action == ACT_WALKING && s.pos[1] > s.floor_y + 1.0 {
            return Eta::Done;
        }
        if matches!(s.action, ACT_TURNING_AROUND | ACT_FINISH_TURNING_AROUND) {
            let edge_bonus = if s.pos[1] > s.floor_y + 0.5 { 1.0 } else { 4.0 };
            return Eta::Frames(edge_bonus);
        }
        let spd_pen = (16.0 - s.forward_vel).max(0.0) as f64 * 0.5;
        let dy_pen = (s.pos[1] - self.start_y).abs().min(200.0) as f64 * 0.02;
        Eta::Frames(12.0 + spd_pen + dy_pen)
    }
}

pub fn generate_star_dance_clip(b: &St, out: &mut Vec<Arc<dyn Objective>>) {
    if !b.alive() || !b.controllable() {
        return;
    }
    let Some(objs) = b.objects.as_ref() else { return };
    for o in objs.iter() {
        let name = obrrt_core::bhv_name(o.bhv).unwrap_or("");
        if !matches!(name, "bhvStar" | "bhvSpawnedStar" | "bhvSpawnedStarNoLevelExit") {
            continue;
        }
        let hd = b.hdist(o.pos);
        let dy = o.pos[1] - b.pos[1];
        if hd <= 700.0 && (30.0..=280.0).contains(&dy) {
            out.push(Arc::new(StarDanceClip {
                zone: b.zone(),
                star_pos: o.pos,
                target_y: o.pos[1] + 80.0,
            }));
            break;
        }
    }
}

pub fn generate_turn_air_walk(b: &St, out: &mut Vec<Arc<dyn Objective>>) {
    if !b.alive() || !b.controllable() {
        return;
    }
    if matches!(b.action, ACT_WALKING | ACT_TURNING_AROUND | ACT_FINISH_TURNING_AROUND)
        && b.forward_vel >= 14.0
    {
        let cell = [
            (b.pos[0] / 400.0).floor() as i32,
            (b.pos[1] / 400.0).floor() as i32,
            (b.pos[2] / 400.0).floor() as i32,
        ];
        out.push(Arc::new(TurnAroundAirWalk {
            zone: b.zone(),
            cell,
            start_y: b.pos[1],
        }));
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::extra::tech::testkit::{obj, st, with};
    use obrrt_core::layout::LEVEL_WF;

    #[test]
    fn star_dance_clip_generates_near_elevated_star_and_finishes_on_ledge_grab() {
        let s0 = with(
            st(LEVEL_WF, 1, [0.0, 100.0, 0.0], ACT_WALKING),
            vec![obj("bhvSpawnedStar", 10, [200.0, 220.0, 0.0], 0, 0)],
        );
        let mut out = Vec::new();
        generate_star_dance_clip(&s0, &mut out);
        assert_eq!(out.len(), 1);
        assert_eq!(out[0].kind(), "Tech::StarDanceClip");
        let mut mem = Mem::default();
        let mut s_done = s0.clone();
        s_done.action = ACT_LEDGE_GRAB;
        s_done.pos[1] = 285.0;
        assert!(matches!(out[0].eta(&s_done, &s0, &mut mem), Eta::Done));
    }

    #[test]
    fn turnaround_air_walk_detects_midair_act_walking() {
        let mut s0 = st(LEVEL_WF, 1, [0.0, 100.0, 0.0], ACT_WALKING);
        s0.forward_vel = 24.0;
        let mut out = Vec::new();
        generate_turn_air_walk(&s0, &mut out);
        assert_eq!(out.len(), 1);
        assert_eq!(out[0].kind(), "Tech::TurnAroundAirWalk");
        let mut mem = Mem::default();
        let mut s_air = s0.clone();
        s_air.action = ACT_WALKING;
        s_air.pos[1] = 100.0;
        s_air.floor_y = 0.0;
        assert!(matches!(out[0].eta(&s_air, &s0, &mut mem), Eta::Done));
    }
}
