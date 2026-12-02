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

use obrrt_core::buttons::{A_BUTTON, B_BUTTON, U_CBUTTONS, Z_TRIG};
use obrrt_core::{Eta, GaBudget, GamePad, Mem, Objective, PadOverlay, Precision, St};

const ACT_WALKING: u32 = 0x0400_0440;
const ACT_DECELERATING: u32 = 0x0400_044A;
const ACT_BRAKING: u32 = 0x0400_0445;
const ACT_CROUCH_SLIDE: u32 = 0x0480_8459;
const ACT_MOVE_PUNCHING: u32 = 0x0080_0457;
const ACT_JUMP_KICK: u32 = 0x0180_08AC;
const ACT_FREEFALL: u32 = 0x0100_088C;
const ACT_FREEFALL_LAND: u32 = 0x0400_0471;

/// Minimum slope steepness where `5.3 * sin(slope) > 0.40` (`floor_normal[1] < 0.9971`).
const MIN_SLOPE_NY: f32 = 0.9971;
/// Target hyperspeed threshold for handing off to `Tech::HyperWalk`.
const TARGET_HSG_SPD: f32 = 150.0;
/// Minimum negative BLJ exit speed for flat-ground C-Up speed reversal (`<= -80`).
const FLAT_BLJ_MIN_FV: f32 = -80.0;
/// Minimum preserved positive speed during flat-ground C-Up reversal combo.
const FLAT_REV_MIN_POS: f32 = 60.0;

fn facing_downhill(s: &St) -> bool {
    let down_yaw = (s.floor_normal[0].atan2(s.floor_normal[2]) * 32768.0 / std::f32::consts::PI) as i32;
    ((s.yaw as i32 - down_yaw) as i16).unsigned_abs() < 0x3800
}

fn net_slope_accel(ny: f32) -> f32 {
    let sin_slope = (1.0 - ny.clamp(0.0, 1.0).powi(2)).max(0.0).sqrt();
    (5.3 * sin_slope - 0.40).max(0.25)
}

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
    /// Flat-ground hyperspeed BLJ exit speed reversal (`fv <= -80` -> `Z + C-Up`
    /// -> positive `CROUCH_SLIDE` -> `BRAKING` -> `B` / `A+B` `JUMP_KICK`).
    flat_reverse: bool,
}

impl Objective for CUpBrakingHsg {
    fn kind(&self) -> &'static str {
        "Tech::CUpBrakingHsg"
    }

    fn key(&self) -> String {
        if self.flat_reverse {
            format!(
                "cupbraking:flat:{}_{}:{},{},{}:{}",
                self.zone.0, self.zone.1, self.cell[0], self.cell[1], self.cell[2], self.target_spd as i32
            )
        } else {
            format!(
                "cupbraking:{}_{}:{},{},{}:{}",
                self.zone.0, self.zone.1, self.cell[0], self.cell[1], self.cell[2], self.target_spd as i32
            )
        }
    }

    fn obj_weight(&self, _: &St) -> f64 {
        22.0
    }

    fn base_criteria(&self, s: &St) -> bool {
        if s.zone() != self.zone || !s.alive() || !s.controllable() {
            return false;
        }
        let ny = s.floor_normal[1];
        if self.flat_reverse {
            return ny >= MIN_SLOPE_NY
                && (s.forward_vel <= FLAT_BLJ_MIN_FV
                    || (matches!(s.action, ACT_CROUCH_SLIDE | ACT_BRAKING | ACT_MOVE_PUNCHING)
                        && s.forward_vel >= FLAT_REV_MIN_POS));
        }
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
        let target_spd = self.target_spd;
        let flat_reverse = self.flat_reverse;
        Some(PadOverlay::keyed(move |traj, pads, mut g| {
            g.button = apply_abc_constraint(g.button);
            if let Some(s) = traj.last() {
                let ny = s.floor_normal[1];
                let spd = s.forward_vel.abs();
                let held_b = pads.last().is_some_and(|p| p.button & B_BUTTON != 0);
                if flat_reverse {
                    // Flat-ground BLJ exit speed reversal (50-star door TAS combo):
                    // Z + C-Up (aimed by genome stick) -> positive CROUCH_SLIDE ->
                    // C-Up -> BRAKING -> B / A+B -> JUMP_KICK.
                    if s.action == ACT_MOVE_PUNCHING && s.forward_vel >= FLAT_REV_MIN_POS {
                        return (GamePad::new(apply_abc_constraint(A_BUTTON), g.stick_x, g.stick_y), false);
                    }
                    if s.action == ACT_BRAKING && s.forward_vel >= FLAT_REV_MIN_POS {
                        if !held_b {
                            return (GamePad::new(apply_abc_constraint(A_BUTTON | B_BUTTON), g.stick_x, g.stick_y), true);
                        }
                        return (GamePad::new(apply_abc_constraint(U_CBUTTONS), 0, 0), false);
                    }
                    if s.action == ACT_CROUCH_SLIDE && s.forward_vel >= FLAT_REV_MIN_POS {
                        return (GamePad::new(apply_abc_constraint(U_CBUTTONS), 0, 0), false);
                    }
                    if s.forward_vel <= FLAT_BLJ_MIN_FV && ny >= MIN_SLOPE_NY {
                        return (GamePad::new(apply_abc_constraint(Z_TRIG | U_CBUTTONS), g.stick_x, g.stick_y), true);
                    }
                    return (g, false);
                }
                // High-speed jump-kick exit (`B -> MOVE_PUNCHING -> A+B JUMP_KICK`, CATALOGUE G14):
                if s.action == ACT_MOVE_PUNCHING && spd >= 80.0 {
                    return (GamePad::new(apply_abc_constraint(A_BUTTON), g.stick_x, g.stick_y), false);
                }
                if s.action == ACT_BRAKING && spd >= 2.0 && ny < MIN_SLOPE_NY {
                    // Exit into jump-kick if speed built and genome presses B (and ABC allows A).
                    if spd >= (target_spd - 10.0).max(80.0) && !held_b && g.button & B_BUTTON != 0 {
                        return (GamePad::new(apply_abc_constraint(A_BUTTON | B_BUTTON), 0, 0), false);
                    }
                    // Otherwise hold C-Up + neutral stick to suppress INPUT_ABOVE_SLIDE!
                    return (GamePad::new(apply_abc_constraint(U_CBUTTONS), 0, 0), false);
                }
                // Positive-speed C-Up braking entry on steep slippery slopes (CATALOGUE G14):
                // `act_walking` / `act_decelerating` with `INPUT_FIRST_PERSON` calls `begin_braking_action`.
                if matches!(s.action, ACT_WALKING | ACT_DECELERATING)
                    && s.forward_vel >= 16.0
                    && ny > 0.25
                    && ny < MIN_SLOPE_NY
                    && facing_downhill(s)
                {
                    return (GamePad::new(apply_abc_constraint(U_CBUTTONS), 0, 0), false);
                }
                // In ACT_CROUCH_SLIDE on a steep slope with negative speed, press C-Up to enter ACT_BRAKING
                if s.action == ACT_CROUCH_SLIDE && s.forward_vel < -4.0 && ny < MIN_SLOPE_NY {
                    return (GamePad::new(apply_abc_constraint(U_CBUTTONS), 0, 0), false);
                }
                // On ACT_FREEFALL_LAND with negative speed: neutral for frames 1..3, fresh Z + stick on frame 4
                if s.action == ACT_FREEFALL_LAND && s.forward_vel < -0.5 {
                    let ff_frames = traj
                        .iter()
                        .rev()
                        .take_while(|st| st.action == ACT_FREEFALL_LAND)
                        .count();
                    if ff_frames >= 4 {
                        return (GamePad::new(apply_abc_constraint(g.button | Z_TRIG), g.stick_x, g.stick_y), false);
                    } else {
                        return (GamePad::new(apply_abc_constraint(0), 0, 0), false);
                    }
                }
            }
            (g, false)
        }))
    }

    fn eta(&self, s: &St, start: &St, _mem: &mut Mem) -> Eta {
        if s.zone() != self.zone || !s.alive() {
            return Eta::Lost;
        }
        let spd = s.forward_vel.abs();
        if self.flat_reverse {
            let need_pos = (start.forward_vel.abs() * 0.65).max(FLAT_REV_MIN_POS);
            if s.action == ACT_JUMP_KICK && s.forward_vel >= need_pos {
                return Eta::Done;
            }
            if s.action == ACT_MOVE_PUNCHING && s.forward_vel >= FLAT_REV_MIN_POS {
                return Eta::Frames(1.0);
            }
            if s.action == ACT_BRAKING && s.forward_vel >= FLAT_REV_MIN_POS {
                return Eta::Frames(2.0);
            }
            if s.action == ACT_CROUCH_SLIDE && s.forward_vel >= FLAT_REV_MIN_POS {
                return Eta::Frames(3.0);
            }
            if s.action == ACT_CROUCH_SLIDE && s.forward_vel <= FLAT_BLJ_MIN_FV {
                return Eta::Frames(5.0);
            }
            if s.forward_vel <= FLAT_BLJ_MIN_FV {
                return Eta::Frames(6.0);
            }
            return Eta::Frames(40.0 + (80.0 - spd).max(0.0) as f64 * 0.5);
        }

        // Success: reached target hyperspeed in ACT_BRAKING, or exited into FREEFALL / JUMP_KICK at speed!
        if (s.action == ACT_BRAKING && spd >= self.target_spd)
            || (matches!(s.action, ACT_FREEFALL | ACT_JUMP_KICK | ACT_MOVE_PUNCHING)
                && spd >= 120.0
                && start.forward_vel.abs() < 110.0)
        {
            return Eta::Done;
        }

        // Phase 2: Actively building speed in ACT_BRAKING using decomp exact net slope accel
        // (`a_net = 5.3 * sin(slope) - 0.40`).
        if s.action == ACT_BRAKING && spd > 2.0 {
            let rem = (self.target_spd - spd).max(0.0);
            let a_net = net_slope_accel(s.floor_normal[1]);
            return Eta::Frames(((rem / a_net) as f64 + 2.0).max(1.0));
        }

        // Phase 1b: Positive-speed WALKING / DECELERATING facing downhill on a steep slope (1 frame to BRAKING).
        if matches!(s.action, ACT_WALKING | ACT_DECELERATING)
            && s.forward_vel >= 16.0
            && s.floor_normal[1] < MIN_SLOPE_NY
            && facing_downhill(s)
        {
            let rem = (self.target_spd - spd).max(0.0);
            let a_net = net_slope_accel(s.floor_normal[1]);
            return Eta::Frames(((rem / a_net) as f64 + 5.0).max(4.0));
        }

        // Phase 1a: In negative ACT_CROUCH_SLIDE or ACT_FREEFALL_LAND approaching a slope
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
    let flat_blj = ny >= MIN_SLOPE_NY && b.forward_vel <= FLAT_BLJ_MIN_FV;
    if !on_steep && !in_setup && !flat_blj {
        return;
    }
    let cell = [
        (b.pos[0] / 500.0).floor() as i32,
        (b.pos[1] / 500.0).floor() as i32,
        (b.pos[2] / 500.0).floor() as i32,
    ];
    if on_steep || in_setup {
        let target_spd = if b.forward_vel.abs() >= 140.0 {
            265.0
        } else {
            TARGET_HSG_SPD
        };
        out.push(Arc::new(CUpBrakingHsg {
            zone: b.zone(),
            cell,
            target_spd,
            flat_reverse: false,
        }));
    }
    if flat_blj {
        out.push(Arc::new(CUpBrakingHsg {
            zone: b.zone(),
            cell,
            target_spd: (b.forward_vel.abs() * 0.75).max(FLAT_REV_MIN_POS),
            flat_reverse: true,
        }));
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::extra::tech::testkit::st;
    use obrrt_core::fold;
    use obrrt_core::layout::LEVEL_CASTLE;

    #[test]
    fn flat_ground_blj_reversal_combo() {
        let mut start = st(LEVEL_CASTLE, 2, [0.0, 1000.0, 0.0], ACT_WALKING);
        start.forward_vel = -150.0;

        let mut out = Vec::new();
        generate(&start, &mut out);
        assert_eq!(out.len(), 1);
        let obj = &out[0];
        assert!(obj.base_criteria(&start));

        let ov = obj.pad_overlay().unwrap();
        let g = GamePad::new(0, 64, -90);
        // Step 1: flat ground fv <= -80 -> Z + U_CBUTTONS with genome stick.
        let p0 = ov.pad(&[start.clone()], &[], g);
        assert_eq!(p0.button, Z_TRIG | U_CBUTTONS);
        assert_eq!((p0.stick_x, p0.stick_y), (64, -90));

        // Step 2: positive CROUCH_SLIDE -> U_CBUTTONS to enter BRAKING.
        let mut cs = start.clone();
        cs.action = ACT_CROUCH_SLIDE;
        cs.forward_vel = 135.0;
        let p1 = ov.pad(&[start.clone(), cs.clone()], &[p0], g);
        assert_eq!(p1.button, U_CBUTTONS);

        // Step 3: positive BRAKING -> A + B to launch JUMP_KICK.
        let mut brk = start.clone();
        brk.action = ACT_BRAKING;
        brk.forward_vel = 130.0;
        let p2 = ov.pad(&[start.clone(), cs.clone(), brk.clone()], &[p0, p1], g);
        assert_eq!(p2.button, A_BUTTON | B_BUTTON);

        // Step 4: MOVE_PUNCHING -> A to finish JUMP_KICK.
        let mut mp = start.clone();
        mp.action = ACT_MOVE_PUNCHING;
        mp.forward_vel = 128.0;
        let p3 = ov.pad(&[start.clone(), cs.clone(), brk.clone(), mp.clone()], &[p0, p1, p2], g);
        assert_eq!(p3.button, A_BUTTON);

        // Step 5: JUMP_KICK at positive speed -> Done!
        let mut jk = start.clone();
        jk.action = ACT_JUMP_KICK;
        jk.forward_vel = 125.0;

        let traj = vec![start, cs, brk, mp, jk];
        let (met, etas) = fold(obj.as_ref(), &traj);
        assert_eq!(met, Some(4), "{etas:?}");
        let f: Vec<f64> = etas.iter().map(|e| e.frames()).collect();
        assert!(f.windows(2).all(|w| w[1] < w[0]), "ETA not strictly decreasing: {f:?}");
    }
}
