//! `Tech::HyperFly` (`hyperfly`): Wing Cap hyperspeed flying directive.
//!
//! Launches hyperspeed ground/air states into `ACT_FLYING` via the TAS
//! `DOUBLE_JUMP -> DOUBLE_JUMP_LAND -> ACT_FLYING_TRIPLE_JUMP (6f A-cut) -> ACT_FLYING`
//! cadence (preserving 100% forward velocity), builds speed via dives when high
//! and slow (TotWC / WMotR), and steers hyperspeed flight toward stars, red
//! coins, airborne coin formations, boxes/bosses, and curated sky landmarks
//! with a momentum-aware `fly_pd` overlay perturbed by the GA genome.

use std::collections::HashSet;
use std::f32::consts::TAU;
use std::sync::Arc;

use obrrt_core::buttons::{A_BUTTON, B_BUTTON, Z_TRIG};
use obrrt_core::layout::{
    ACT_FLAG_AIR, ACT_FLAG_SWIMMING, INTERACT_STAR_OR_KEY, LEVEL_BOB, LEVEL_SSL, LEVEL_TOTWC, LEVEL_WMOTR,
};
use obrrt_core::{DenseKeep, Eta, GaBudget, GamePad, Mem, Objective, PadOverlay, Precision, St, dist};

use crate::moves::geom::slippery_limit;
use crate::moves::modes::pad as fly_stick_pad;
use crate::moves::water_air::{clamp_fly_stick, fly_pd};

pub const MARIO_WING_CAP: u32 = 0x08;
pub const ACT_FLYING: u32 = 0x1088_0899;
pub const ACT_FLYING_TRIPLE_JUMP: u32 = 0x0300_0894;
pub const ACT_SHOT_FROM_CANNON: u32 = 0x0088_0898;
pub const SPEND_WEIGHT: f64 = 25.0;

const ACT_IDLE: u32 = 0x0C40_0201;
const ACT_WALKING: u32 = 0x0400_0440;
const ACT_DECELERATING: u32 = 0x0400_044A;
const ACT_BRAKING: u32 = 0x0400_0445;
const ACT_CROUCH_SLIDE: u32 = 0x0480_8459;
const ACT_DIVE_SLIDE: u32 = 0x0088_0456;
const ACT_SLIDE_KICK_SLIDE: u32 = 0x0080_045A;
const ACT_JUMP_LAND: u32 = 0x0400_0470;
const ACT_FREEFALL_LAND: u32 = 0x0400_0471;
const ACT_FREEFALL_LAND_STOP: u32 = 0x0C00_0232;
const ACT_DOUBLE_JUMP: u32 = 0x0300_0881;
const ACT_DOUBLE_JUMP_LAND: u32 = 0x0400_0472;
const ACT_JUMP_KICK: u32 = 0x0180_08AC;
const ACT_FREEFALL: u32 = 0x0100_088C;
const ACT_GROUND_POUND: u32 = 0x0080_08A9;

/// Curated high / sky landmarks reachable with wing-cap hyperspeed flight.
const SKY_PLACES: &[(u32, u8, [f32; 3], f32)] = &[
    (LEVEL_BOB, 1, [3072.0, 4097.0, -2559.0], 350.0),   // BoB floating island
    (LEVEL_BOB, 1, [-540.0, 4280.0, -3300.0], 450.0),   // BoB summit
    (LEVEL_SSL, 1, [-1930.0, 2970.0, -1480.0], 350.0),  // SSL pyramid top
    (LEVEL_WMOTR, 1, [-160.0, 1950.0, -470.0], 350.0),  // WMotR red-coin star above spawn platform
    (LEVEL_TOTWC, 1, [0.0, 1500.0, 0.0], 350.0),        // TotWC red-coin center
];

const MAX_TARGETS: usize = 8;

#[derive(Debug, Clone, Copy, PartialEq)]
enum Goal {
    Launch,
    DiveGain { target_fv: f32 },
    Target { pos: [f32; 3], radius: f32 },
}

fn has_wing_cap(s: &St) -> bool {
    (s.mario_flags & MARIO_WING_CAP) != 0
}

fn grounded(s: &St) -> bool {
    s.action & (ACT_FLAG_AIR | ACT_FLAG_SWIMMING) == 0
}

fn above_slide(s: &St) -> bool {
    s.floor_normal[1] <= slippery_limit(s.floor_type)
}

fn launchable(s: &St) -> bool {
    matches!(
        s.action,
        ACT_WALKING
            | ACT_DECELERATING
            | ACT_BRAKING
            | ACT_CROUCH_SLIDE
            | ACT_DIVE_SLIDE
            | ACT_SLIDE_KICK_SLIDE
            | ACT_FREEFALL_LAND
            | ACT_FREEFALL_LAND_STOP
            | ACT_JUMP_LAND
            | ACT_DOUBLE_JUMP
            | ACT_DOUBLE_JUMP_LAND
            | ACT_JUMP_KICK
            | ACT_FREEFALL
            | ACT_FLYING_TRIPLE_JUMP
    )
}

fn launch_frames(s: &St) -> f64 {
    match s.action {
        ACT_FLYING | ACT_SHOT_FROM_CANNON => 0.0,
        ACT_FLYING_TRIPLE_JUMP => ((s.vel[1].max(0.0) / 4.0).min(6.0) + 1.0) as f64,
        ACT_DOUBLE_JUMP_LAND => 7.0,
        ACT_DOUBLE_JUMP => 11.0,
        ACT_FREEFALL_LAND | ACT_JUMP_LAND => 14.0,
        _ => 17.0,
    }
}

fn project_ahead(pos: [f32; 3], yaw: i16, dist_xz: f32, dy: f32) -> [f32; 3] {
    let a = yaw as f32 * TAU / 65536.0;
    [pos[0] + dist_xz * a.sin(), pos[1] + dy, pos[2] + dist_xz * a.cos()]
}

fn cell_200(p: [f32; 3]) -> (i32, i32, i32) {
    let c = |v: f32| (v / 200.0).round() as i32;
    (c(p[0]), c(p[1]), c(p[2]))
}

pub struct HyperFly {
    zone: (u16, u8),
    goal: Goal,
    deadline: usize,
}

impl HyperFly {
    pub fn generate(b: &St, out: &mut Vec<Arc<dyn Objective>>) {
        if !has_wing_cap(b) || !b.controllable() || !b.alive() || b.holding {
            return;
        }
        let zone = b.zone();

        // Mode 1: Launch hyperspeed ground/relaunchable state into ACT_FLYING.
        if b.action != ACT_FLYING && b.forward_vel >= 100.0 && launchable(b) {
            out.push(Arc::new(HyperFly { zone, goal: Goal::Launch, deadline: 45 }));
        }

        // Mode 2: Dive to build speed when flying high and slow (e.g. TotWC / WMotR).
        if b.action == ACT_FLYING && b.forward_vel < 90.0 && (b.pos[1] - b.floor_y) > 700.0 {
            let target_fv = (b.forward_vel + 30.0).max(90.0);
            out.push(Arc::new(HyperFly { zone, goal: Goal::DiveGain { target_fv }, deadline: 170 }));
        }

        // Mode 3: Targeted wing-cap flight (`WingCap::RingSwoop` / `HyperFly`) toward high-value sky/level goals.
        let target_ready =
            (b.action == ACT_FLYING && b.forward_vel >= 35.0) || b.action == ACT_SHOT_FROM_CANNON || (b.forward_vel >= 100.0 && launchable(b));
        if !target_ready {
            return;
        }

        // (priority: lower is higher-value, pos, radius)
        let mut cands: Vec<(u8, [f32; 3], f32)> = Vec::new();
        for o in b.objects() {
            let name = o.bhv_name();
            if o.interact_type == INTERACT_STAR_OR_KEY {
                if crate::star::star_of(b, o).is_some_and(|(c, i)| b.has_star(c, i)) {
                    continue;
                }
                cands.push((0, crate::star::rest_pos(o), 200.0));
            } else if crate::star::spawned_star(o) {
                cands.push((0, crate::star::rest_pos(o), 200.0));
            } else if name == "bhvRedCoin" {
                cands.push((1, o.pos, 180.0));
            } else if name == "bhvHiddenStarTrigger" {
                // 5-coin sky rings (BoB S5 / 100c) and airborne secrets!
                cands.push((1, o.pos, 220.0));
            } else if name == "bhvCoinFormation" && (o.value > 0 || o.pos[1] > b.floor_y + 180.0) {
                cands.push((2, o.pos, 250.0));
            } else if zone.0 as u32 == LEVEL_SSL && zone.1 == 1 && matches!(name, "bhvPokey" | "bhvFlyGuy") {
                // SSL A1 oasis blue/5-coin kills on Wing Cap approach before TopHole!
                cands.push((2, o.pos, 220.0));
            } else if matches!(name, "bhvExclamationBox" | "bhvKingBobomb") {
                cands.push((2, o.pos, 220.0));
            }
        }
        for &(lvl, area, pos, radius) in SKY_PLACES {
            if lvl == zone.0 as u32 && area == zone.1 {
                cands.push((3, pos, radius));
            }
        }

        // Exclude goals Mario is already inside.
        cands.retain(|&(_, pos, radius)| dist(b.pos, pos) >= radius);
        // Prefer higher-value targets, then closest.
        cands.sort_by(|x, y| x.0.cmp(&y.0).then_with(|| dist(b.pos, x.1).total_cmp(&dist(b.pos, y.1))));

        let speed = b.forward_vel.max(60.0);
        let mut seen = HashSet::new();
        let mut emitted = 0usize;
        for (_, pos, radius) in cands {
            if emitted >= MAX_TARGETS {
                break;
            }
            if !seen.insert(cell_200(pos)) {
                continue;
            }
            let yaw_to_tgt = ((pos[0] - b.pos[0]).atan2(pos[2] - b.pos[2]) * 32768.0 / std::f32::consts::PI) as i32;
            let turn_err = ((yaw_to_tgt - b.yaw as i32) as i16).unsigned_abs() as f32;
            let turn_frames = (turn_err / 450.0) as usize;
            let est = 35 + turn_frames + (dist(b.pos, pos) / (0.55 * speed)) as usize;
            let deadline = est.clamp(80, 240);
            out.push(Arc::new(HyperFly { zone, goal: Goal::Target { pos, radius }, deadline }));
            emitted += 1;
        }
    }
}

impl Objective for HyperFly {
    fn dense_keep(&self) -> DenseKeep {
        DenseKeep::Every { n: 1, air: true }
    }

    fn kind(&self) -> &'static str {
        "Tech::HyperFly"
    }

    fn key(&self) -> String {
        match self.goal {
            Goal::Launch => format!("Tech::HyperFly {:?} launch", self.zone),
            Goal::DiveGain { target_fv } => format!("Tech::HyperFly {:?} dive {:.0}", self.zone, (target_fv / 10.0).round() * 10.0),
            Goal::Target { pos, .. } => {
                let (cx, cy, cz) = cell_200(pos);
                format!("Tech::HyperFly {:?} ({cx}, {cy}, {cz})", self.zone)
            }
        }
    }

    fn obj_weight(&self, b: &St) -> f64 {
        if !self.base_criteria(b) {
            return 0.0;
        }
        match self.goal {
            Goal::DiveGain { .. } => 16.0,
            Goal::Launch | Goal::Target { .. } => SPEND_WEIGHT,
        }
    }

    fn base_criteria(&self, s: &St) -> bool {
        if s.zone() != self.zone || !has_wing_cap(s) || !s.controllable() || !s.alive() || s.holding {
            return false;
        }
        match self.goal {
            Goal::Launch => s.action != ACT_FLYING && s.forward_vel >= 100.0 && launchable(s),
            Goal::DiveGain { target_fv } => s.action == ACT_FLYING && s.forward_vel < target_fv && (s.pos[1] - s.floor_y) > 700.0,
            Goal::Target { pos, radius } => {
                dist(s.pos, pos) >= radius
                    && ((s.action == ACT_FLYING && s.forward_vel >= 35.0)
                        || s.action == ACT_SHOT_FROM_CANNON
                        || (s.forward_vel >= 100.0 && launchable(s)))
            }
        }
    }

    fn ga_budget(&self) -> Option<GaBudget> {
        Some(GaBudget { population: 24, generations: 5, horizon: self.deadline })
    }

    fn eta(&self, s: &St, start: &St, mem: &mut Mem) -> Eta {
        const M_SEEN: u32 = 1;
        let step = if mem.flags & M_SEEN == 0 { 0.0 } else { mem.f[0] + 1.0 };
        mem.f[0] = step;
        mem.flags |= M_SEEN;
        let elapsed = step.max(s.frame.saturating_sub(start.frame) as f64);

        if !s.alive() || s.zone() != self.zone || !has_wing_cap(s) || elapsed > self.deadline as f64 {
            return Eta::Lost;
        }
        if s.action == ACT_FLYING && s.forward_vel < 25.0 && !matches!(self.goal, Goal::DiveGain { .. }) {
            return Eta::Lost;
        }

        match self.goal {
            Goal::Launch => {
                if s.action == ACT_FLYING && s.forward_vel >= 80.0 {
                    return Eta::Done;
                }
                let speed_gap = if s.action == ACT_FLYING {
                    ((80.0 - s.forward_vel).max(0.0) / 1.15) as f64
                } else {
                    0.0
                };
                Eta::Frames(launch_frames(s) + speed_gap)
            }
            Goal::DiveGain { target_fv } => {
                if s.action == ACT_FLYING && s.forward_vel >= target_fv {
                    return Eta::Done;
                }
                let lf = if s.action == ACT_FLYING { 0.0 } else { launch_frames(s) };
                Eta::Frames(lf + ((target_fv - s.forward_vel).max(0.0) / 1.15) as f64)
            }
            Goal::Target { pos, radius } => {
                let d = dist(s.pos, pos);
                if s.stars > start.stars
                    || s.red_coins > start.red_coins
                    || s.coins >= start.coins + 5
                    || (d < radius && (s.action == ACT_FLYING || grounded(s) || s.action == ACT_GROUND_POUND))
                {
                    return Eta::Done;
                }
                let lf = launch_frames(s);
                let flight = (d / s.forward_vel.max(45.0)) as f64;
                let yaw_to_tgt = ((pos[0] - s.pos[0]).atan2(pos[2] - s.pos[2]) * 32768.0 / std::f32::consts::PI) as i32;
                let yaw_err = ((yaw_to_tgt - s.yaw as i32) as i16).unsigned_abs() as f64;
                let turn_f = if s.hdist(pos) > 300.0 { yaw_err / 550.0 } else { 0.0 };
                // 2-phase energy-aware climb cost: if slow while target is high above, reward diving to fv >= 58 first!
                let energy_pen = if s.action == ACT_FLYING && pos[1] > s.pos[1] + 150.0 && s.forward_vel < 48.0 {
                    ((58.0 - s.forward_vel).max(0.0) * 0.6) as f64
                } else {
                    0.0
                };
                Eta::Frames(lf + flight + turn_f + energy_pen)
            }
        }
    }

    fn precision(&self) -> Precision {
        Precision::Precise
    }

    fn success_value(&self) -> f64 {
        2.0
    }

    fn steer_target(&self, s: &St) -> Option<[f32; 3]> {
        match self.goal {
            Goal::Launch => Some(project_ahead(s.pos, s.yaw, 2000.0, 0.0)),
            Goal::DiveGain { .. } => Some(project_ahead(s.pos, s.yaw, 2000.0, -1500.0)),
            Goal::Target { pos, .. } => Some(pos),
        }
    }

    fn pad_overlay(&self) -> Option<PadOverlay> {
        let goal = self.goal;
        Some(PadOverlay::keyed(move |traj, played, g| {
            let s = traj.last().unwrap();
            let last = played.last().map_or(0, |p| p.button);
            let held_a = last & A_BUTTON != 0;
            let held_b = last & B_BUTTON != 0;
            let (sx, sy) = (g.stick_x, g.stick_y);

            // Dismiss in-flight intro dialogs (e.g. TotWC Wing Cap message at f+42) immediately!
            if s.in_dialog() {
                return (GamePad::new(if held_a { 0 } else { A_BUTTON }, 0, 0), false);
            }

            if s.action != ACT_FLYING {
                return match s.action {
                    ACT_FLYING_TRIPLE_JUMP => (GamePad::new(0, sx, sy), false),
                    ACT_DOUBLE_JUMP_LAND => {
                        if held_a {
                            (GamePad::new(0, sx, sy), false)
                        } else {
                            (GamePad::new(A_BUTTON, sx, sy), true)
                        }
                    }
                    ACT_DOUBLE_JUMP => (GamePad::new(0, sx, sy), false),
                    ACT_FREEFALL_LAND | ACT_JUMP_LAND => {
                        if held_a {
                            (GamePad::new(0, sx, sy), false)
                        } else {
                            (GamePad::new(A_BUTTON, sx, sy), true)
                        }
                    }
                    ACT_BRAKING => {
                        if held_b {
                            (GamePad::new(A_BUTTON, sx, sy), false)
                        } else {
                            (GamePad::new(A_BUTTON | B_BUTTON, sx, sy), true)
                        }
                    }
                    ACT_DIVE_SLIDE => {
                        if !above_slide(s) && !held_a {
                            (GamePad::new(A_BUTTON, sx, sy), true)
                        } else {
                            (GamePad::new(0, sx, sy), false)
                        }
                    }
                    ACT_JUMP_KICK | ACT_FREEFALL => (GamePad::new(0, sx, sy), false),
                    ACT_WALKING | ACT_DECELERATING | ACT_CROUCH_SLIDE | ACT_SLIDE_KICK_SLIDE | ACT_FREEFALL_LAND_STOP | ACT_IDLE => {
                        if s.action == ACT_WALKING && s.forward_vel >= 100.0 {
                            if held_b {
                                (GamePad::new(A_BUTTON, sx, sy), false)
                            } else {
                                (GamePad::new(A_BUTTON | B_BUTTON, sx, sy), true)
                            }
                        } else if held_a {
                            (GamePad::new(0, sx, sy), false)
                        } else {
                            (GamePad::new(A_BUTTON, sx, sy), true)
                        }
                    }
                    _ => (GamePad::new(0, sx, sy), false),
                };
            }

            if matches!(goal, Goal::DiveGain { .. }) && (s.pos[1] - s.floor_y) > 450.0 {
                // Hold full nose-down (`cy = +64`) until `fv` builds past target speed
                // so Mario stays pinned at `-0x2AAA` (+1.23 u/f) instead of pulling up early!
                let cx = (g.stick_x as f32 * 0.25).clamp(-16.0, 16.0);
                let cy = (64.0 + g.stick_y as f32 * 0.20).clamp(42.0, 64.0);
                let (cx, cy) = clamp_fly_stick(cx, cy, s.forward_vel);
                return (fly_stick_pad(0, cx, cy), true);
            }

            let (aim, is_dive_gain, allow_z) = match goal {
                Goal::Launch => (project_ahead(s.pos, traj[0].yaw, 2000.0, 0.0), false, false),
                Goal::DiveGain { .. } => (project_ahead(s.pos, s.yaw, 2000.0, -1500.0), true, false),
                Goal::Target { pos, .. } => {
                    let need_dive = s.forward_vel < 48.0 && pos[1] > s.pos[1] + 150.0 && (s.pos[1] - s.floor_y) > 350.0;
                    if need_dive {
                        (project_ahead(s.pos, s.yaw, 1500.0, -1000.0), true, false)
                    } else {
                        let near_above = s.hdist(pos) < 400.0 && pos[1] < s.pos[1] - 50.0;
                        (pos, false, near_above)
                    }
                }
            };
            let (cx_pd, cy_pd) = fly_pd(s, aim, is_dive_gain);
            let cy_gain = if s.forward_vel >= 100.0 { 0.35 } else { 0.5 };
            let cx = cx_pd + g.stick_x as f32 * 0.5;
            let cy = cy_pd + g.stick_y as f32 * cy_gain;
            let (cx, cy) = clamp_fly_stick(cx, cy, s.forward_vel);
            let btn = if allow_z { g.button & Z_TRIG } else { 0 };
            (fly_stick_pad(btn, cx, cy), true)
        }))
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::extra::tech::testkit::{ACT_WALKING, obj, st, with};
    use obrrt_core::fold;

    fn wing_st(level: u32, pos: [f32; 3], action: u32, fv: f32) -> St {
        let mut s = st(level, 1, pos, action);
        s.mario_flags = MARIO_WING_CAP;
        s.forward_vel = fv;
        s.floor_y = 0.0;
        s
    }

    #[test]
    fn generate_requires_wing_cap_and_emits_modes() {
        // Without wing cap: nothing generated.
        let mut no_cap = st(LEVEL_BOB, 1, [0.0, 100.0, 0.0], ACT_WALKING);
        no_cap.forward_vel = 180.0;
        let mut out = Vec::new();
        HyperFly::generate(&no_cap, &mut out);
        assert!(out.is_empty());

        // Mode 1 (Launch) + Mode 3 (Target) from grounded hyperspeed in BoB.
        let mut star = obj("bhvStar", 1, [1000.0, 2000.0, 3000.0], 0, 0);
        star.interact_type = INTERACT_STAR_OR_KEY;
        let b = with(wing_st(LEVEL_BOB, [0.0, 100.0, 0.0], ACT_WALKING, 180.0), vec![star]);
        let mut out = Vec::new();
        HyperFly::generate(&b, &mut out);
        assert!(out.iter().any(|o| o.key().contains("launch")), "expected Launch objective");
        assert!(out.iter().any(|o| o.key().contains("(5, 10, 15)")), "expected Star target objective");
        assert!(out.iter().any(|o| o.kind() == "Tech::HyperFly"));

        // Mode 2 (DiveGain) when flying high and slow in TotWC.
        let fly_slow = wing_st(LEVEL_TOTWC, [0.0, 1200.0, 0.0], ACT_FLYING, 45.0);
        let mut out = Vec::new();
        HyperFly::generate(&fly_slow, &mut out);
        assert!(out.iter().any(|o| o.key().contains("dive")), "expected DiveGain objective");
        assert!(!out.iter().any(|o| o.key().contains("launch")));
        // Weight for DiveGain is 16.0.
        let dive = out.iter().find(|o| o.key().contains("dive")).unwrap();
        assert_eq!(dive.obj_weight(&fly_slow), 16.0);
    }

    #[test]
    fn eta_monotonic_across_launch_flight_arrival_and_lost_checks() {
        let goal_pos = [0.0, 1000.0, 4000.0];
        let obj = HyperFly { zone: (LEVEL_BOB as u16, 1), goal: Goal::Target { pos: goal_pos, radius: 200.0 }, deadline: 120 };

        let s0 = wing_st(LEVEL_BOB, [0.0, 100.0, 0.0], ACT_WALKING, 180.0);
        let mut s1 = wing_st(LEVEL_BOB, [0.0, 100.0, 180.0], ACT_FREEFALL_LAND, 180.0);
        s1.frame = 1;
        let mut s2 = wing_st(LEVEL_BOB, [0.0, 160.0, 360.0], ACT_DOUBLE_JUMP, 180.0);
        s2.frame = 2;
        let mut s3 = wing_st(LEVEL_BOB, [0.0, 100.0, 540.0], ACT_DOUBLE_JUMP_LAND, 180.0);
        s3.frame = 3;
        let mut s4 = wing_st(LEVEL_BOB, [0.0, 200.0, 720.0], ACT_FLYING_TRIPLE_JUMP, 180.0);
        s4.vel = [0.0, 20.0, 180.0];
        s4.frame = 4;
        let mut s5 = wing_st(LEVEL_BOB, [0.0, 240.0, 900.0], ACT_FLYING_TRIPLE_JUMP, 180.0);
        s5.vel = [0.0, 4.0, 180.0];
        s5.frame = 5;
        let mut s6 = wing_st(LEVEL_BOB, [0.0, 500.0, 2000.0], ACT_FLYING, 180.0);
        s6.frame = 12;
        let mut s7 = wing_st(LEVEL_BOB, [0.0, 950.0, 3900.0], ACT_FLYING, 180.0);
        s7.frame = 25;

        let (met, etas) = fold(&obj, &[s0.clone(), s1, s2, s3, s4, s5, s6.clone(), s7]);
        assert_eq!(met, Some(7));
        for w in etas[..7].windows(2) {
            assert!(w[0].frames() > w[1].frames(), "expected strictly decreasing ETA: {:?} -> {:?}", w[0], w[1]);
        }
        assert_eq!(etas[7], Eta::Done);

        // Lost: wing cap gone.
        let mut lost_cap = s6.clone();
        lost_cap.mario_flags = 0;
        assert_eq!(obj.eta(&lost_cap, &s0, &mut Mem::default()), Eta::Lost);

        // Lost: flying too slow (< 25) on non-DiveGain goal; normal Wing Cap climb at fv=35 stays alive!
        let mut slow_fly = s6.clone();
        slow_fly.forward_vel = 35.0;
        assert!(matches!(obj.eta(&slow_fly, &s0, &mut Mem::default()), Eta::Frames(_)));
        slow_fly.forward_vel = 20.0;
        assert_eq!(obj.eta(&slow_fly, &s0, &mut Mem::default()), Eta::Lost);

        // Lost: past deadline.
        let mut late = s6.clone();
        late.frame = 121;
        assert_eq!(obj.eta(&late, &s0, &mut Mem::default()), Eta::Lost);

        // Launch Done when ACT_FLYING && fv >= 80.
        let launch_obj = HyperFly { zone: (LEVEL_BOB as u16, 1), goal: Goal::Launch, deadline: 45 };
        assert_eq!(launch_obj.eta(&s6, &s0, &mut Mem::default()), Eta::Done);
    }

    #[test]
    fn pad_overlay_ftj_cut_and_z_gating() {
        let goal_pos = [0.0, 200.0, 3000.0];
        let obj = HyperFly { zone: (LEVEL_BOB as u16, 1), goal: Goal::Target { pos: goal_pos, radius: 200.0 }, deadline: 120 };
        let ov = obj.pad_overlay().unwrap();

        // FTJ releases A even if genome holds A.
        let ftj = wing_st(LEVEL_BOB, [0.0, 400.0, 0.0], ACT_FLYING_TRIPLE_JUMP, 150.0);
        let pad_ftj = ov.pad(&[ftj], &[], GamePad::new(A_BUTTON, 40, -80));
        assert_eq!(pad_ftj.button, 0);
        assert_eq!((pad_ftj.stick_x, pad_ftj.stick_y), (40, -80));

        // DOUBLE_JUMP_LAND presses fresh A.
        let djl = wing_st(LEVEL_BOB, [0.0, 0.0, 0.0], ACT_DOUBLE_JUMP_LAND, 150.0);
        let (pad_djl, keyed) = ov.pad_keyed(&[djl], &[], GamePad::new(0, 0, -127));
        assert_eq!(pad_djl.button, A_BUTTON);
        assert!(keyed);

        // Far from target in ACT_FLYING: accidental Z_TRIG stripped.
        let fly_far = wing_st(LEVEL_BOB, [0.0, 1000.0, 0.0], ACT_FLYING, 180.0);
        let pad_far = ov.pad(&[fly_far], &[], GamePad::new(Z_TRIG, 0, 0));
        assert_eq!(pad_far.button, 0);

        // Over/near lower target (hdist < 400 && goal[1] < pos[1] - 50): Z_TRIG allowed.
        let fly_over = wing_st(LEVEL_BOB, [0.0, 600.0, 2900.0], ACT_FLYING, 180.0);
        let pad_over = ov.pad(&[fly_over], &[], GamePad::new(Z_TRIG, 0, 0));
        assert_eq!(pad_over.button, Z_TRIG);
    }

    #[test]
    fn wmotr_sky_landmark_targets_red_coin_star_location() {
        let s = wing_st(LEVEL_WMOTR, [1000.0, 1500.0, 1000.0], ACT_FLYING, 120.0);
        let mut out = Vec::new();
        HyperFly::generate(&s, &mut out);
        assert!(
            out.iter().any(|o| o.steer_target(&s) == Some([-160.0, 1950.0, -470.0])),
            "WMotR HyperFly should target red-coin star at (-160, 1950, -470)"
        );
        assert!(
            !out.iter().any(|o| o.steer_target(&s) == Some([-300.0, 1280.0, -2800.0])),
            "stale WMotR star platform (-300, 1280, -2800) must no longer be generated"
        );
    }
}
