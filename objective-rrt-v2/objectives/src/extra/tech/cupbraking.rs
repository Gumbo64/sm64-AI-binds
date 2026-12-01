//! `Tech::CUpBrakingHsg` (`cupbraking`): general level-agnostic C-Up braking
//! hyperspeed-generation (HSG) directive.
//!
//! Mechanism (decomp `mario_actions_moving.c` & `mario_step.c`):
//! 1. `ACT_CROUCH_SLIDE` (`0x0480_8459`, line 1502) transitions to `ACT_BRAKING`
//!    (`0x0400_0445`) when `INPUT_FIRST_PERSON` (`U_CBUTTONS`, takes 2 frames) is set.
//! 2. Inside `act_braking` (lines 1050-1054), `INPUT_FIRST_PERSON` suppresses
//!    `check_common_action_exits(m)` (including `INPUT_ABOVE_SLIDE`), keeping Mario
//!    in `ACT_BRAKING` on steep slippery slopes.
//! 3. `apply_slope_decel(m, 2.0f)` applies only `0.40 u/f` friction on
//!    `SURFACE_CLASS_VERY_SLIPPERY`, while `apply_slope_accel(m)` adds
//!    `5.3 * sin(slope)` with NO speed cap whenever `sin(slope) > 0.0755`
//!    (`floor_normal[1] < 0.9971`).
//! 4. Pinned at a convex 90-degree outside corner (where `lowerWall` `r=24` pushes
//!    Mario outside both wall bounding boxes before `upperWall` `r=50` runs, so
//!    `upperWall == NULL` and `slide_bonk` never fires), `|fv|` grows until a
//!    quarter-step exceeds `48u` (`|fv| ~ 272.93`) and Mario auto-clips into
//!    `ACT_FREEFALL` at full hyperspeed — handing off to `Tech::HyperWalk`!

use std::sync::Arc;

use obrrt_core::buttons::{A_BUTTON, U_CBUTTONS, Z_TRIG};
use obrrt_core::{Eta, GaBudget, GamePad, Mem, Objective, PadOverlay, Precision, St};

const ACT_BRAKING: u32 = 0x0400_0445;
const ACT_CROUCH_SLIDE: u32 = 0x0480_8459;
const ACT_FREEFALL: u32 = 0x0100_088C;
const ACT_FREEFALL_LAND: u32 = 0x0400_0471;

/// Minimum slope steepness where `5.3 * sin(slope) > 0.40` (`floor_normal[1] < 0.9971`).
const MIN_SLOPE_NY: f32 = 0.9971;
/// Target hyperspeed threshold for handing off to `Tech::HyperWalk`.
const TARGET_HSG_SPD: f32 = 150.0;

fn apply_abc_constraint(btn: u16) -> u16 {
    match std::env::var("OSS_ABC_A").ok().as_deref() {
        Some("hold") => btn | A_BUTTON,
        Some("off") => btn & !A_BUTTON,
        _ => btn,
    }
}

pub struct CUpBrakingHsg {
    zone: (u16, u8),
    cell: [i32; 3],
    target_spd: f32,
}

impl Objective for CUpBrakingHsg {
    fn kind(&self) -> &'static str {
        "Tech::CUpBrakingHsg"
    }

    fn key(&self) -> String {
        format!(
            "cupbraking:{}_{}:{},{},{}:{}",
            self.zone.0, self.zone.1, self.cell[0], self.cell[1], self.cell[2], self.target_spd as i32
        )
    }

    fn obj_weight(&self, _: &St) -> f64 {
        22.0
    }

    fn base_criteria(&self, s: &St) -> bool {
        if s.zone() != self.zone || !s.alive() || !s.controllable() {
            return false;
        }
        let ny = s.floor_normal[1];
        let on_steep = ny > 0.5 && ny < MIN_SLOPE_NY;
        let in_setup = matches!(s.action, ACT_BRAKING | ACT_CROUCH_SLIDE | ACT_FREEFALL_LAND);
        on_steep || in_setup
    }

    fn precision(&self) -> Precision {
        Precision::Precise
    }

    fn ga_budget(&self) -> Option<GaBudget> {
        Some(GaBudget {
            population: 32,
            generations: 8,
            horizon: 220,
        })
    }

    fn pad_overlay(&self) -> Option<PadOverlay> {
        Some(PadOverlay::new(|traj, _pads, mut g| {
            g.button = apply_abc_constraint(g.button);
            if let Some(s) = traj.last() {
                let ny = s.floor_normal[1];
                // Once building speed in ACT_BRAKING on a steep slope, hold C-Up + neutral stick!
                if s.action == ACT_BRAKING && s.forward_vel.abs() >= 2.0 && ny < MIN_SLOPE_NY {
                    return GamePad::new(apply_abc_constraint(U_CBUTTONS), 0, 0);
                }
                // In ACT_CROUCH_SLIDE on a steep slope with negative speed, press C-Up to enter ACT_BRAKING
                if s.action == ACT_CROUCH_SLIDE && s.forward_vel < -4.0 && ny < MIN_SLOPE_NY {
                    return GamePad::new(apply_abc_constraint(U_CBUTTONS), 0, 0);
                }
                // On ACT_FREEFALL_LAND with negative speed: neutral for frames 1..3, fresh Z + stick on frame 4
                if s.action == ACT_FREEFALL_LAND && s.forward_vel < -0.5 {
                    let ff_frames = traj
                        .iter()
                        .rev()
                        .take_while(|st| st.action == ACT_FREEFALL_LAND)
                        .count();
                    if ff_frames >= 4 {
                        return GamePad::new(apply_abc_constraint(g.button | Z_TRIG), g.stick_x, g.stick_y);
                    } else {
                        return GamePad::new(apply_abc_constraint(0), 0, 0);
                    }
                }
            }
            g
        }))
    }

    fn eta(&self, s: &St, start: &St, _mem: &mut Mem) -> Eta {
        if s.zone() != self.zone || !s.alive() {
            return Eta::Lost;
        }
        let spd = s.forward_vel.abs();
        // Success: reached target hyperspeed in ACT_BRAKING or auto-released into ACT_FREEFALL!
        if (s.action == ACT_BRAKING && spd >= self.target_spd)
            || (s.action == ACT_FREEFALL && spd >= 120.0 && start.forward_vel.abs() < 110.0)
        {
            return Eta::Done;
        }

        // Phase 2: Actively building speed in ACT_BRAKING
        if s.action == ACT_BRAKING && spd > 2.0 {
            let rem = (self.target_spd - spd).max(0.0) as f64;
            return Eta::Frames((rem * 0.4 + 2.0).max(1.0));
        }

        // Phase 1: In negative ACT_CROUCH_SLIDE or ACT_FREEFALL_LAND approaching a slope
        if s.action == ACT_CROUCH_SLIDE && s.forward_vel < -1.0 {
            return Eta::Frames((60.0 - (-s.forward_vel).min(40.0) as f64 * 0.5).max(35.0));
        }
        if s.action == ACT_FREEFALL_LAND && s.forward_vel < -0.5 {
            return Eta::Frames(65.0);
        }

        Eta::Frames(85.0)
    }
}

pub fn generate(b: &St, out: &mut Vec<Arc<dyn Objective>>) {
    if !b.alive() || !b.controllable() {
        return;
    }
    let ny = b.floor_normal[1];
    let on_steep = ny > 0.5 && ny < MIN_SLOPE_NY;
    let in_setup = matches!(b.action, ACT_BRAKING | ACT_CROUCH_SLIDE | ACT_FREEFALL_LAND);
    if !on_steep && !in_setup {
        return;
    }
    let cell = [
        (b.pos[0] / 500.0).floor() as i32,
        (b.pos[1] / 500.0).floor() as i32,
        (b.pos[2] / 500.0).floor() as i32,
    ];
    let target_spd = if b.forward_vel.abs() >= 140.0 {
        265.0
    } else {
        TARGET_HSG_SPD
    };
    out.push(Arc::new(CUpBrakingHsg {
        zone: b.zone(),
        cell,
        target_spd,
    }));
}
