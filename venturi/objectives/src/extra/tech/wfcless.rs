//! `Wf::Cless`: WF star 6 ("Blast Away the Wall") without the cannon.
//!
//! The star (590, 2450, 2650) sits inside the corner wall below the upper
//! walkway (y 2560). The cannon breaks the wall
//! (bhvWfBreakableWallRight breaks only for ACT_SHOT_FROM_CANNON,
//! breakable_wall.inc.c), but a ledge grab reaches it without one:
//! - when an airborne quarter step hits a lower wall with no upper wall,
//!   check_ledge_grab (mario_step.c:352-386) runs if Mario is falling
//!   (vel y <= 0) and the wall pushed him against his velocity;
//! - it looks for a floor 60 units *into* the wall, searching down from
//!   160 above him, and if that floor is more than 100 above him, puts him
//!   on it (ACT_LEDGE_GRAB), inside the corner, touching the star.
//!
//! v19-soft got the star this way by accident (5:22.6): Mario walked off
//! the walkway at about (642, 2560, 2723) in freefall, fell to y 2196 by
//! the corner's face, and the ledge grab put him at (628, 2319, 2724),
//! 155 units from the star, which he collected on the next frame. The TAS
//! grabs higher, at (665, 2477, 2620).
//!
//! So the objective starts from the walkway near the corner, rewards falling
//! off its edge beside the star (more for a ledge grab there), and succeeds
//! only on the star. The fall, the drift into the wall and the grab are left
//! to the GA.

use obrrt_core::buttons::{A_BUTTON, B_BUTTON, Z_TRIG};
use obrrt_core::layout::LEVEL_WF;
use obrrt_core::{Eta, GamePad, Mem, Objective, PadOverlay, St, dist, frames_for};

fn hdist(a: [f32; 3], b: [f32; 3]) -> f32 {
    ((a[0] - b[0]).powi(2) + (a[2] - b[2]).powi(2)).sqrt()
}

/// WF, star 6 (index 5).
const COURSE: i16 = 2;
const INDEX: u8 = 5;
const STAR: [f32; 3] = [590.0, 2450.0, 2650.0];
/// The TAS's ledge grab, beside the star.
const LEDGE: [f32; 3] = [665.0, 2477.0, 2620.0];
/// Where v19-soft walked off the walkway.
const DROP: [f32; 3] = [642.0, 2560.0, 2723.0];
/// The walkway's height above the corner; standing on it is "on top".
const TOP_Y: f32 = 2540.0;
/// Starts this close to the drop (straight line).
const START_RADIUS: f32 = 2000.0;
/// Below this, past the corner's face, v1 scored nothing: the grab can't
/// happen any more without climbing back up.
const FLOOR_Y: f32 = 1800.0;

/// Stepping off the walkway's edge to the grab: a fall of ~240 (2560 to
/// v19-soft's 2319) at gravity 4, ~11 frames.
const DROP_FRAMES: f64 = 11.0;
/// The ledge grab itself, snapping him onto the floor inside the corner
/// (a frame or two of the airborne quarter steps).
const GRAB_FRAMES: f64 = 2.0;
/// In a ledge grab by the star: v19-soft collected it on the next frame.
const TOUCH_FRAMES: f64 = 1.0;

const ACT_LEDGE_GRAB: u32 = 0x0800_034B;
const ACT_LEDGE_CLIMB_SLOW_1: u32 = 0x0000_054C;
const ACT_LEDGE_CLIMB_FAST: u32 = 0x0000_054F;

fn ledge_action(s: &St) -> bool {
    s.action == ACT_LEDGE_GRAB || (ACT_LEDGE_CLIMB_SLOW_1..=ACT_LEDGE_CLIMB_FAST).contains(&s.action)
}

fn star_loaded(s: &St) -> bool {
    s.objects().iter().any(|o| crate::star::star_of(s, o) == Some((COURSE, INDEX)) && o.bhv_name() == "bhvStar")
}

pub struct Cless {
    zone: (u16, u8),
}

impl Cless {
    /// Offered in WF's main area while star 6 is missing and loaded, from
    /// states near the corner.
    pub fn new(b: &St) -> Option<Cless> {
        (b.level as u32 == LEVEL_WF
            && b.area == 1
            && !b.has_star(COURSE, INDEX)
            && b.pos[1] > 1800.0
            && b.dist(DROP) < START_RADIUS
            && star_loaded(b))
        .then_some(Cless { zone: b.zone() })
    }
}

impl Objective for Cless {
    /// Dense adds (`OBRRT_DENSE_EVERY=obj`): technique setups are frame-precise: every state, mid-air too.
    fn dense_keep(&self) -> obrrt_core::DenseKeep {
        obrrt_core::DenseKeep::Every { n: 1, air: true }
    }
    fn precision(&self) -> obrrt_core::Precision {
        obrrt_core::Precision::Precise
    }
    fn kind(&self) -> &'static str {
        "Wf::Cless"
    }
    /// v93: WF:S6, so `--trial-goal stars:N+WF:1` (V011) gates this directive off
    /// instead of burning GA budget on a star that exits the course (20 tried / 0 met).
    fn target_star(&self) -> Option<(i16, u8)> {
        Some((COURSE, INDEX))
    }
    fn key(&self) -> String {
        format!("Wf::Cless {:?}", self.zone)
    }
    fn obj_weight(&self, _b: &St) -> f64 {
        8.0
    }
    fn base_criteria(&self, s: &St) -> bool {
        s.zone() == self.zone
            && s.alive()
            && !s.has_star(COURSE, INDEX)
            && s.pos[1] > TOP_Y - 40.0
            && s.dist(DROP) < START_RADIUS
    }
    fn ga_budget(&self) -> Option<obrrt_core::GaBudget> {
        Some(obrrt_core::GaBudget { population: 20, generations: 6, horizon: 200 })
    }
    /// `Done` on this star (v1's success). The zone left, dead, or below
    /// [`FLOOR_Y`]: `Lost`. On the walkway: the way to the drop-off by the
    /// ledge, [`DROP_FRAMES`] and [`GRAB_FRAMES`]; below its edge: the way
    /// to the star and the grab, or in a ledge grab by it [`TOUCH_FRAMES`].
    fn eta(&self, s: &St, _start: &St, _mem: &mut Mem) -> Eta {
        if s.has_star(COURSE, INDEX) {
            return Eta::Done;
        }
        if s.zone() != self.zone || !s.alive() || s.pos[1] < FLOOR_Y {
            return Eta::Lost;
        }
        if s.pos[1] >= TOP_Y {
            return Eta::Frames(frames_for(hdist(s.pos, LEDGE)) + DROP_FRAMES + GRAB_FRAMES);
        }
        let d = dist(s.pos, STAR);
        if ledge_action(s) && d < 300.0 {
            return Eta::Frames(TOUCH_FRAMES);
        }
        Eta::Frames(frames_for(d) + GRAB_FRAMES)
    }
    fn success_value(&self) -> f64 {
        50.0
    }
    fn needs_objects(&self) -> bool {
        true
    }
    fn steer_target(&self, s: &St) -> Option<[f32; 3]> {
        // On top, walk out past the edge by the corner; once falling, drift
        // back into the corner's face, towards the star. Both targets are
        // below Mario, so the controller doesn't jump.
        Some(if s.pos[1] >= TOP_Y { [LEDGE[0] + 40.0, LEDGE[1], DROP[2]] } else { STAR })
    }
    fn exists_in(&self, s: &St) -> bool {
        s.zone() == self.zone && !s.has_star(COURSE, INDEX)
    }
    fn kinship(&self) -> u32 {
        10
    }
}

// ---------------------------------------------------------------- Wf::ClessBelow
//
// 2026 120-star TAS route (`ref/tas/dumps/full-120star-2026-U.trace.csv`, f21005-21127,
// 4.06s from WF spawn) — gets WF star 6 ("Blast Away the Wall") cannonless from BELOW
// without ever climbing to the upper walkway (y 2560):
//
// 1. Spawn `(2646, 256, 5120)` -> backflip onto spawn pole `SPAWN_POLE (2560, 656, 4608)`.
// 2. `HOLDING_POLE` + `A` -> `WALL_KICK_AIR` (`vy=62, fv=25`) + `DIVE` onto the wet grass
//    plateau `WET_MID (1678, 922, 3808)`.
// 3. `DOUBLE_JUMP` -> `TJ_TAKEOFF (1037, 922, 3307)` -> `TRIPLE_JUMP` (`vy=69, fv=31.3`)
//    into inner corner wall `WK1 (466, 1546, 3072)`.
// 4. 2-wall-kick chimney: `WK1 (466, 1546, 3072)` -> `WK2 (534, 1666, 3093)` -> peak
//    `(657, 2135, 2830)` -> fall (`vy <= 0`) into corner face `(674, 2115, 2773)`.
// 5. Quarter-step `check_ledge_grab` (`mario_step.c:352-386`): lower wall hit with no upper
//    wall probes 60u inside from `y + 160`, finds interior sloped floor `y = 2290.4`
//    (`> y + 100`), snaps Mario into `ACT_LEDGE_GRAB` at `GRAB_BELOW (620.4, 2290.4, 2744.0)`,
//    overlapping `STAR (590, 2450, 2650)` on the very next frame!

const SPAWN_POLE: [f32; 3] = [2560.0, 656.0, 4608.0];
const WET_MID: [f32; 3] = [1678.0, 922.0, 3808.0];
const TJ_TAKEOFF: [f32; 3] = [1037.0, 922.0, 3307.0];
const WK1: [f32; 3] = [466.4, 1546.0, 3072.4];
const WK2: [f32; 3] = [534.3, 1666.0, 3093.0];
/// Clear-of-wall approach waypoint just east of the corner face (TAS f=21125) before curving
/// into `GRAB_BELOW`, so WK2 flight stays outside the `x ~ 550` wall instead of scraping it.
const GRAB_APPROACH: [f32; 3] = [674.0, 2115.0, 2774.0];
const GRAB_BELOW: [f32; 3] = [620.4, 2290.4, 2744.0];
/// Peak height needed so Mario's descending quarter-step hits the corner face inside
/// `check_ledge_grab`'s vertical window (`ledge_y - y in (100, 160]`, i.e. `y ~ 2115..2190`).
const GRAB_APEX_Y: f32 = 2135.0;
const BELOW_FLOOR_Y: f32 = 100.0;

const ACT_HOLDING_POLE: u32 = 0x0810_0340;
const ACT_GRAB_POLE_SLOW: u32 = 0x0010_0341;
const ACT_GRAB_POLE_FAST: u32 = 0x0010_0342;
const ACT_DOUBLE_JUMP_LAND: u32 = 0x0400_0472;
const ACT_SOFT_BONK: u32 = 0x0000_08A6;
const ACT_AIR_HIT_WALL: u32 = 0x0000_08A7;
const ACT_WALL_KICK_AIR: u32 = 0x0300_0886;
const ACT_GROUND_POUND: u32 = 0x0080_08A9;

/// `mem.flags`: first corner-chimney wall contact / kick reached (`WK1`).
const WK1_DONE: u32 = 1;
/// `mem.flags`: second corner-chimney wall kick launched (`WK2`).
const WK2_DONE: u32 = 2;
/// `mem.flags`: reached grab apex height near the corner face (`y >= 2080`).
const APEX_REACHED: u32 = 4;
/// `mem.flags`: `mem.f[0]` holds previous state's action.
const SEEN_PREV: u32 = 8;

/// Exact SM64 ballistic apex height (`g = -4.0 u/f^2`: `dh = vy^2 / 8` while rising).
fn ballistic_apex_y(s: &St) -> f32 {
    let mut apex = s.pos[1] + if s.vel[1] > 0.0 { s.vel[1] * s.vel[1] / 8.0 } else { 0.0 };
    // On `ACT_AIR_HIT_WALL` near the corner chimney, a fresh A press immediately launches
    // `ACT_WALL_KICK_AIR` (`vy = 62`, `+480.5u` apex); credit part of that imminent kick
    // so the GA strongly rewards wall contact at WK1 and WK2!
    if s.action == ACT_AIR_HIT_WALL && hdist(s.pos, WK1) < 600.0 {
        apex = apex.max(s.pos[1] + 360.0);
    }
    apex
}

/// Exact 4-quarter-step horizontal approach check for `check_ledge_grab` at `GRAB_BELOW`:
/// returns true when Mario is falling (`vy <= 0`), within `check_ledge_grab`'s vertical
/// band `[2040, 2360]`, and his velocity points into the corner face.
fn in_qstep_grab_window(s: &St) -> bool {
    if s.vel[1] > 2.0 || !(2040.0..=2360.0).contains(&s.pos[1]) {
        return false;
    }
    // Check if any of the 4 air quarter-steps brings Mario within 140u xz of `GRAB_BELOW`.
    for q in 1..=4 {
        let f = q as f32 * 0.25;
        let qx = s.pos[0] + s.vel[0] * f;
        let qz = s.pos[2] + s.vel[2] * f;
        if (qx - GRAB_BELOW[0]).hypot(qz - GRAB_BELOW[2]) < 140.0 {
            return true;
        }
    }
    false
}

pub struct ClessBelow {
    zone: (u16, u8),
}

impl ClessBelow {
    /// Offered in WF's main area while star 6 is missing and loaded, from spawn /
    /// lower fortress / wet grass plateau / corner chimney (`y in [180..2350]`).
    pub fn new(b: &St) -> Option<ClessBelow> {
        (b.level as u32 == LEVEL_WF
            && b.area == 1
            && !b.has_star(COURSE, INDEX)
            && (180.0..2350.0).contains(&b.pos[1])
            && b.pos[0] > -200.0
            && b.pos[0] < 3200.0
            && b.pos[2] > 2100.0
            && b.pos[2] < 5600.0
            && star_loaded(b))
        .then_some(ClessBelow { zone: b.zone() })
    }
}

impl Objective for ClessBelow {
    fn dense_keep(&self) -> obrrt_core::DenseKeep {
        obrrt_core::DenseKeep::Every { n: 1, air: true }
    }
    fn precision(&self) -> obrrt_core::Precision {
        obrrt_core::Precision::Precise
    }
    fn kind(&self) -> &'static str {
        "Wf::ClessBelow"
    }
    fn target_star(&self) -> Option<(i16, u8)> {
        Some((COURSE, INDEX))
    }
    fn key(&self) -> String {
        format!("Wf::ClessBelow {:?}", self.zone)
    }
    fn obj_weight(&self, b: &St) -> f64 {
        // High priority from spawn / wet plateau / corner chimney so WF C2.5 is grabbed in ~4s!
        if b.pos[1] < 2350.0 { 16.0 } else { 0.0 }
    }
    fn base_criteria(&self, s: &St) -> bool {
        s.zone() == self.zone
            && s.alive()
            && !s.has_star(COURSE, INDEX)
            && (180.0..2350.0).contains(&s.pos[1])
            && s.pos[0] > -200.0
            && s.pos[0] < 3200.0
            && s.pos[2] > 2100.0
            && s.pos[2] < 5600.0
    }
    fn ga_budget(&self) -> Option<obrrt_core::GaBudget> {
        Some(obrrt_core::GaBudget { population: 28, generations: 8, horizon: 200 })
    }
    fn eta(&self, s: &St, _start: &St, mem: &mut Mem) -> Eta {
        if s.has_star(COURSE, INDEX) {
            return Eta::Done;
        }
        if s.zone() != self.zone || !s.alive() || s.pos[1] < BELOW_FLOOR_Y {
            return Eta::Lost;
        }
        if ledge_action(s) && dist(s.pos, STAR) < 350.0 {
            return Eta::Frames(TOUCH_FRAMES);
        }
        // Final quarter-step ledge-grab descent into the corner face:
        if in_qstep_grab_window(s) {
            let d = dist(s.pos, GRAB_BELOW);
            return Eta::Frames((d as f64 / 30.0) + GRAB_FRAMES);
        }

        // Track actual 2-wall-kick corner chimney transitions so:
        // - `WK1 AIR_HIT_WALL` never undercuts launching `WK1 WALL_KICK_AIR`, and
        // - a single WK1 can NEVER falsely latch `WK2_DONE` and stall at `y = 2063`.
        let prev_act = if mem.flags & SEEN_PREV != 0 { mem.f[0] as u32 } else { 0 };
        let new_wk = s.action == ACT_WALL_KICK_AIR && prev_act != ACT_WALL_KICK_AIR;
        if new_wk && s.pos[1] >= 1350.0 && hdist(s.pos, WK1) < 350.0 {
            mem.f[1] += 1.0;
        }
        let wk_count = mem.f[1] as u32;
        if wk_count >= 1 {
            mem.flags |= WK1_DONE;
        }
        if (s.action == ACT_WALL_KICK_AIR
            && s.pos[1] >= 1660.0
            && s.vel[0] > 0.0
            && s.vel[2] < -3.0
            && (wk_count >= 2 || (prev_act == ACT_AIR_HIT_WALL && s.pos[1] >= 1700.0)))
            || (s.pos[1] >= 2115.0 && hdist(s.pos, GRAB_BELOW) < 220.0)
        {
            mem.flags |= WK1_DONE | WK2_DONE;
        }
        if mem.flags & WK2_DONE != 0 && s.pos[1] >= 2080.0 && hdist(s.pos, GRAB_BELOW) < 350.0 {
            mem.flags |= APEX_REACHED;
        }
        mem.flags |= SEEN_PREV;
        mem.f[0] = s.action as f64;

        // Penalize ground-pounding so Mario never stalls his horizontal drift at the peak.
        let gp_pen = if s.action == ACT_GROUND_POUND { 30.0 } else { 0.0 };

        // Phase 2b (`APEX_REACHED`): already at/near grab height — pull purely horizontally
        // into `GRAB_BELOW` while descending through `check_ledge_grab`'s vertical band!
        if mem.flags & APEX_REACHED != 0 && s.pos[1] >= 2040.0 {
            let d_grab = hdist(s.pos, GRAB_BELOW);
            return Eta::Frames(frames_for(d_grab) * 0.6 + GRAB_FRAMES + gp_pen);
        }

        // Phase 2 (`WK2_DONE`): ride WK2 along the outer wall (`GRAB_APPROACH`) up to
        // `GRAB_APEX_Y` and fall into `GRAB_BELOW`. Horizontal weight + current-height
        // progress + wrong-way kick penalty prevent cutting at WK2 launch or kicking back into x=508!
        if mem.flags & WK2_DONE != 0 {
            let apex_y = ballistic_apex_y(s);
            let rem_y = (GRAB_APEX_Y - apex_y).max(0.0);
            let cur_y = (GRAB_APEX_Y - s.pos[1]).max(0.0);
            let d_grab = if s.pos[2] > 2820.0 {
                hdist(s.pos, GRAB_APPROACH) + hdist(GRAB_APPROACH, GRAB_BELOW)
            } else {
                hdist(s.pos, GRAB_BELOW)
            };
            let wrong_dir = if s.action == ACT_WALL_KICK_AIR && s.vel[2] > -5.0 && s.pos[2] > 2820.0 {
                4.5
            } else {
                0.0
            };
            return Eta::Frames(
                (rem_y as f64) / 28.0
                    + (cur_y as f64) / 140.0
                    + frames_for(d_grab) * 0.75
                    + GRAB_FRAMES
                    + 1.0
                    + wrong_dir
                    + gp_pen,
            );
        }

        // Phase 1 (`WK1_DONE`, before `WK2_DONE`): cap ballistic apex at WK2 height so
        // WK1 launch never creates an ETA local minimum; pull cleanly into `WK2`.
        // Base `23.0` (min `21.0` on `WK2 AIR_HIT_WALL`) stays strictly above Phase 2's
        // `WK2` launch ETA (`~15.6`, even with wrong_dir `~20.1`) so Mario always kicks off WK2!
        if mem.flags & WK1_DONE != 0 {
            let apex_y = ballistic_apex_y(s).min(1720.0);
            let rem_y = (1720.0 - apex_y).max(0.0);
            let d_wk2 = hdist(s.pos, WK2);
            let wk2_hit_bonus = if matches!(s.action, ACT_AIR_HIT_WALL | ACT_SOFT_BONK)
                && s.pos[1] >= 1600.0
                && d_wk2 < 160.0
            {
                2.0
            } else {
                0.0
            };
            return Eta::Frames(23.0 + (rem_y as f64) / 25.0 + frames_for(d_wk2) * 0.5 - wk2_hit_bonus + gp_pen);
        }

        // Phase 0 (before `WK1_DONE`): approach spawn pole -> wet plateau -> TJ -> `WK1`.
        // Cap apex at WK1 height (1560) so hitting the outer wall away from WK1 cannot
        // undercut entering the actual corner chimney; credit `AIR_HIT_WALL` at WK1 (-4f)
        // while keeping floor `25.0` strictly above Phase 1's `23.0` so Mario always kicks off WK1!
        let apex_y = ballistic_apex_y(s).min(1560.0);
        let rem_y = (1560.0 - apex_y).max(0.0);
        let d_wk1 = hdist(s.pos, WK1);
        let wk1_hit_bonus = if matches!(s.action, ACT_AIR_HIT_WALL | ACT_SOFT_BONK)
            && s.pos[1] >= 1350.0
            && d_wk1 < 260.0
        {
            4.0
        } else {
            0.0
        };

        let on_spawn_pole = matches!(s.action, ACT_HOLDING_POLE | ACT_GRAB_POLE_SLOW | ACT_GRAB_POLE_FAST)
            && hdist(s.pos, SPAWN_POLE) < 120.0;
        let pole_bonus = if on_spawn_pole { 8.0 } else { 0.0 };

        Eta::Frames((30.0 + frames_for(d_wk1) + (rem_y as f64) / 28.0 - pole_bonus - wk1_hit_bonus + gp_pen).max(25.0))
    }
    fn success_value(&self) -> f64 {
        55.0
    }
    fn needs_objects(&self) -> bool {
        true
    }
    fn steer_target(&self, s: &St) -> Option<[f32; 3]> {
        let grab_pt = if s.pos[2] > 2820.0 { GRAB_APPROACH } else { GRAB_BELOW };
        if s.pos[1] < 780.0 && s.pos[2] > 4300.0 {
            Some(SPAWN_POLE)
        } else if s.pos[1] < 1000.0 && hdist(s.pos, WET_MID) > 350.0 && s.pos[2] > 3700.0 {
            Some(WET_MID)
        } else if s.pos[1] < 1150.0 && hdist(s.pos, TJ_TAKEOFF) > 250.0 && s.pos[2] > 3200.0 {
            Some(TJ_TAKEOFF)
        } else if s.action == ACT_WALL_KICK_AIR && s.pos[1] >= 1700.0 {
            Some(grab_pt)
        } else if s.action == ACT_WALL_KICK_AIR && s.pos[1] >= 1450.0 && hdist(s.pos, WK2) < 260.0 {
            Some(WK2)
        } else if s.pos[1] < 1600.0 {
            Some(WK1)
        } else if s.pos[1] < 1720.0 {
            Some(WK2)
        } else {
            Some(grab_pt)
        }
    }
    fn pad_overlay(&self) -> Option<PadOverlay> {
        Some(PadOverlay::keyed(|traj, played, g| {
            let s = traj.last().unwrap();
            let held_a = played.last().is_some_and(|p| p.button & A_BUTTON != 0);
            // 1. On spawn pole: press fresh A immediately to pole-wall-kick toward wet plateau!
            if s.action == ACT_HOLDING_POLE && hdist(s.pos, SPAWN_POLE) < 120.0 && !held_a {
                return (GamePad::new(A_BUTTON, g.stick_x, g.stick_y), true);
            }
            // 1b. At TJ_TAKEOFF in DOUBLE_JUMP_LAND: press fresh A for the triple jump into WK1!
            if s.action == ACT_DOUBLE_JUMP_LAND && hdist(s.pos, TJ_TAKEOFF) < 260.0 {
                if held_a {
                    return (GamePad::new(g.button & !A_BUTTON, g.stick_x, g.stick_y), true);
                }
                return (GamePad::new(A_BUTTON, g.stick_x, g.stick_y), true);
            }
            // 2. Corner chimney wall-kick assist:
            // At WK1 (`y < 1630`) on `ACT_AIR_HIT_WALL` with `s.yaw < 0` (outer face pointing +X),
            // wait 1 frame (release A) so Mario enters `ACT_SOFT_BONK` (`s.yaw > 0`, matching TAS
            // f=21107!) and kicks INWARD (`-X,-Z`) into Wall 2, so WK2 kicks OUTWARD (`+X,-Z`)
            // straight toward `GRAB_APPROACH (674, 2115, 2774)`!
            if matches!(s.action, ACT_AIR_HIT_WALL | ACT_SOFT_BONK) && hdist(s.pos, WK1) < 600.0 {
                if s.action == ACT_AIR_HIT_WALL && s.pos[1] < 1630.0 && s.yaw < 0 {
                    return (GamePad::new(g.button & !A_BUTTON, g.stick_x, g.stick_y), true);
                }
                if held_a {
                    return (GamePad::new(g.button & !A_BUTTON, g.stick_x, g.stick_y), true);
                }
                return (GamePad::new(A_BUTTON, g.stick_x, g.stick_y), true);
            }
            // 2a. Right after WK1 launch (`y < 1660, vy > 45`), release A so `held_a` is false
            // on the very next frame when Mario hits Wall 2 (`ACT_AIR_HIT_WALL` -> instant WK2!).
            if s.action == ACT_WALL_KICK_AIR
                && s.pos[1] >= 1500.0
                && s.pos[1] < 1660.0
                && s.vel[1] > 45.0
                && hdist(s.pos, WK1) < 350.0
            {
                return (GamePad::new(g.button & !(A_BUTTON | B_BUTTON | Z_TRIG), g.stick_x, g.stick_y), true);
            }
            // 2b. Near peak of WK2 approaching `GRAB_APPROACH`, release A (matching TAS f=21120)
            // so `vy` cuts cleanly into `check_ledge_grab`'s vertical band `[2115..2190]`.
            if s.action == ACT_WALL_KICK_AIR && s.pos[1] >= 2115.0 && s.vel[1] > 10.0 && s.pos[2] < 2940.0 {
                return (GamePad::new(g.button & !(A_BUTTON | B_BUTTON | Z_TRIG), g.stick_x, g.stick_y), true);
            }
            // 3. Chimney / grab airborne safety: NEVER dive or ground-pound above y=1400
            // so Mario drifts cleanly into `WK2` and `check_ledge_grab`!
            if s.pos[1] >= 1400.0 && (s.action & obrrt_core::layout::ACT_FLAG_AIR) != 0 {
                return (GamePad::new(g.button & !(B_BUTTON | Z_TRIG), g.stick_x, g.stick_y), true);
            }
            (g, false)
        }))
    }
    fn exists_in(&self, s: &St) -> bool {
        s.zone() == self.zone && !s.has_star(COURSE, INDEX)
    }
    fn kinship(&self) -> u32 {
        10
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::extra::tech::testkit::{ACT_WALKING, st};
    use obrrt_core::fold;

    const ACT_FREEFALL: u32 = 0x0100_088C;
    const ACT_TRIPLE_JUMP: u32 = 0x0100_0882;

    #[test]
    fn walk_off_fall_grab_star() {
        let at = |p, a| st(LEVEL_WF, 1, p, a);
        let obj = Cless { zone: (LEVEL_WF as u16, 1) };
        let mut star = at([628.0, 2319.0, 2724.0], ACT_LEDGE_GRAB);
        star.course_stars[(COURSE - 1) as usize] = 1 << INDEX;
        let traj = vec![
            at([1200.0, 2560.0, 2723.0], ACT_WALKING),
            at(DROP, ACT_WALKING),
            at([642.0, 2400.0, 2723.0], ACT_FREEFALL),
            at([628.0, 2319.0, 2724.0], ACT_LEDGE_GRAB),
            star,
        ];
        let (met, etas) = fold(&obj, &traj);
        assert_eq!(met, Some(4), "{etas:?}");
        let f: Vec<f64> = etas.iter().map(|e| e.frames()).collect();
        assert!(f.windows(2).all(|w| w[1] < w[0]), "ETA not decreasing: {f:?}");
        assert!(obj.eta(&at([628.0, 1700.0, 2724.0], ACT_FREEFALL), &traj[0], &mut Mem::default()) == Eta::Lost);
    }

    #[test]
    fn cless_below_matches_2026_120star_tas_trajectory() {
        let at_vel = |p, v, a| {
            let mut s = st(LEVEL_WF, 1, p, a);
            s.vel = v;
            s
        };
        let obj = ClessBelow { zone: (LEVEL_WF as u16, 1) };
        let mut star = at_vel([677.0, 922.0, 2764.6], [0.0; 3], ACT_LEDGE_GRAB);
        star.course_stars[(COURSE - 1) as usize] = 1 << INDEX;
        // Exact milestones from ref/tas/dumps/full-120star-2026-U.trace.csv (f21004..21127):
        let traj = vec![
            at_vel([2646.5, 256.0, 5120.0], [0.0, 0.0, 0.0], ACT_WALKING),            // f21004 spawn
            at_vel(SPAWN_POLE, [0.0, 0.0, 0.0], ACT_HOLDING_POLE),                      // f21040 pole grab
            at_vel(WET_MID, [-35.6, -32.0, -30.8], ACT_WALKING),                        // f21069 wet plateau
            at_vel([1008.9, 991.0, 3291.5], [-28.1, 65.0, -15.7], ACT_TRIPLE_JUMP),     // f21091 triple jump
            at_vel(WK1, [-29.9, 5.0, -14.4], ACT_AIR_HIT_WALL),                         // f21106 WK1 hit
            at_vel([557.2, 1728.0, 3083.6], [22.9, 58.0, -9.4], ACT_WALL_KICK_AIR),     // f21110 WK2 launch
            at_vel([674.1, 2115.5, 2773.6], [5.4, -14.5, -18.6], ACT_WALL_KICK_AIR),    // f21125 qstep grab fall
            at_vel(GRAB_BELOW, [5.1, -18.5, -18.4], ACT_LEDGE_GRAB),                    // f21126 ledge grab!
            star,                                                                       // f21127 star!
        ];
        let (met, etas) = fold(&obj, &traj);
        assert_eq!(met, Some(8), "{etas:?}");
        let f: Vec<f64> = etas.iter().map(|e| e.frames()).collect();
        assert!(f.windows(2).all(|w| w[1] < w[0]), "ClessBelow ETA not strictly decreasing: {f:?}");
    }
}
