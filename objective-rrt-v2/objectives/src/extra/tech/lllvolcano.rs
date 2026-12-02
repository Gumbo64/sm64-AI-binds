//! `Lll::VolcanoShortcut` (technique `lllvolcano`): LLL Volcano (area 2)
//! lava-waterfall double lava-boost shortcut to the upper walkway.
//!
//! Instead of riding the slow elevator / platform climb around the inside of
//! the volcano for stars 5 & 6 (`!has_star(7, 4) || !has_star(7, 5)`), Mario
//! approaches the apron lip (`APRON_LIP`), climbs/dives up the burning
//! waterfall slope to `BOOST1_SPOT` (`y ~ 335`) so the first `ACT_LAVA_BOOST`
//! (`vy = 84`, gravity `-3.2 u/f^2`, apex `335 + 84^2/6.4 = 1437.5`) reaches
//! `REARM_RIDGE` (`y = 1395`), takes a second `ACT_LAVA_BOOST` up to the safe
//! upper walkway `UPPER_LAND` (`y = 2551`), and lands on non-burning floor.

use std::sync::Arc;

use obrrt_core::buttons::{A_BUTTON, B_BUTTON, Z_TRIG};
use obrrt_core::layout::LEVEL_LLL;
use obrrt_core::{DenseKeep, Eta, GaBudget, GamePad, Mem, Objective, PadOverlay, Precision, St, frames_for};

const COURSE: i16 = 7;
const STAR_ELEVATOR: u8 = 4;
const STAR_VOLCANO: u8 = 5;

const APRON_LIP: [f32; 3] = [-9.0, 1.0, -2624.0];
const BOOST1_SPOT: [f32; 3] = [85.0, 335.0, -2833.0];
const REARM_RIDGE: [f32; 3] = [137.0, 1395.0, -2892.0];
const UPPER_LAND: [f32; 3] = [366.0, 2551.0, -2658.0];

const ACT_LAVA_BOOST: u32 = 0x0102_08B7;
const ACT_LAVA_BOOST_LAND: u32 = 0x0800_0239;
const SURFACE_BURNING: i16 = 0x0001;

/// `mem.flags`: first lava boost triggered near the waterfall.
const BOOST1: u32 = 1;
/// `mem.flags`: re-armed at the mid-height ridge for the second lava boost.
const REARMED: u32 = 2;

/// Minimum ballistic apex of the first lava boost to reach `REARM_RIDGE`.
const MIN_BOOST1_APEX: f32 = 1298.0;
/// Base ETA frames remaining once re-armed at `REARM_RIDGE` (Boost 2 flight).
const PHASE2_BASE: f64 = 32.0;
/// Base ETA frames remaining at `BOOST1_SPOT` just before Boost 1 triggers.
const PHASE1_BASE: f64 = 56.0;

fn hdist(a: [f32; 3], b: [f32; 3]) -> f32 {
    (a[0] - b[0]).hypot(a[2] - b[2])
}

/// Ballistic apex during `ACT_LAVA_BOOST` (SM64 lava-boost gravity is `-3.2 u/f^2`,
/// so `dh = vy^2 / (2 * 3.2) = vy^2 / 6.4`).
fn lava_apex(s: &St) -> f32 {
    s.pos[1] + if s.vel[1] > 0.0 { s.vel[1] * s.vel[1] / 6.4 } else { 0.0 }
}

fn on_upper_walkway(s: &St) -> bool {
    s.zone() == (LEVEL_LLL as u16, 2)
        && s.alive()
        && s.health >= 0x100
        && s.pos[1] >= 2420.0
        && s.floor_type != SURFACE_BURNING
        && s.pos[1] - s.floor_y < 40.0
        && (-600.0..=900.0).contains(&s.pos[0])
        && (-2950.0..=-2250.0).contains(&s.pos[2])
}

fn on_apron_lip(s: &St) -> bool {
    (-2670.0..=-2580.0).contains(&s.pos[2]) && s.pos[1] < 80.0 && s.forward_vel > 30.0
}

pub struct VolcanoShortcut;

impl VolcanoShortcut {
    /// Offered in LLL area 2 (inside the volcano) while either volcano star
    /// (`(7, 4)` or `(7, 5)`) is still missing.
    pub fn new(b: &St) -> Option<Self> {
        let obj = VolcanoShortcut;
        (obj.exists_in(b) && obj.base_criteria(b)).then_some(obj)
    }
}

pub fn generate_level(b: &St, out: &mut Vec<Arc<dyn Objective>>) {
    if let Some(obj) = VolcanoShortcut::new(b) {
        out.push(Arc::new(obj));
    }
}

impl Objective for VolcanoShortcut {
    fn kind(&self) -> &'static str {
        "Lll::VolcanoShortcut"
    }

    fn key(&self) -> String {
        format!("Lll::VolcanoShortcut {:?}", (LEVEL_LLL as u16, 2u8))
    }

    fn obj_weight(&self, _b: &St) -> f64 {
        20.0
    }

    fn base_criteria(&self, s: &St) -> bool {
        s.zone() == (LEVEL_LLL as u16, 2)
            && s.alive()
            && (!s.has_star(COURSE, STAR_ELEVATOR) || !s.has_star(COURSE, STAR_VOLCANO))
            && s.pos[1] < 2400.0
            && (s.health >= 0x700
                || (s.health >= 0x400 && s.action == ACT_LAVA_BOOST && s.pos[1] >= 300.0))
    }

    fn dense_keep(&self) -> DenseKeep {
        DenseKeep::Every { n: 1, air: true }
    }

    fn precision(&self) -> Precision {
        Precision::Precise
    }

    fn kinship(&self) -> u32 {
        10
    }

    fn success_value(&self) -> f64 {
        35.0
    }

    fn ga_budget(&self) -> Option<GaBudget> {
        Some(GaBudget {
            population: 28,
            generations: 8,
            horizon: 180,
        })
    }

    fn exists_in(&self, s: &St) -> bool {
        s.zone() == (LEVEL_LLL as u16, 2)
            && (!s.has_star(COURSE, STAR_ELEVATOR) || !s.has_star(COURSE, STAR_VOLCANO))
    }

    fn allows_lava_boost(&self) -> bool {
        true
    }

    fn steer_target(&self, s: &St) -> Option<[f32; 3]> {
        Some(if s.pos[1] >= 1340.0 {
            UPPER_LAND
        } else if s.action == ACT_LAVA_BOOST {
            REARM_RIDGE
        } else if s.pos[2] > -2550.0 {
            APRON_LIP
        } else {
            BOOST1_SPOT
        })
    }

    fn steer_button(&self, s: &St) -> u16 {
        if on_apron_lip(s) { B_BUTTON } else { 0 }
    }

    fn pad_overlay(&self) -> Option<PadOverlay> {
        Some(PadOverlay::keyed(|traj, played, g| {
            let Some(s) = traj.last() else {
                return (g, false);
            };
            // During ACT_LAVA_BOOST, clear A/B/Z so GA focuses purely on stick steering.
            if s.action == ACT_LAVA_BOOST {
                return (
                    GamePad::new(g.button & !(A_BUTTON | B_BUTTON | Z_TRIG), g.stick_x, g.stick_y),
                    true,
                );
            }
            // On APRON_LIP at speed, allow/hint a fresh B dive up the burning apron.
            if on_apron_lip(s) {
                let held_b = played.last().is_some_and(|p| p.button & B_BUTTON != 0);
                if g.button & (A_BUTTON | B_BUTTON | Z_TRIG) == 0 && !held_b {
                    return (GamePad::new(B_BUTTON, g.stick_x, g.stick_y), true);
                }
                return (g, true);
            }
            (g, false)
        }))
    }

    fn eta(&self, s: &St, _start: &St, mem: &mut Mem) -> Eta {
        if s.has_star(COURSE, STAR_ELEVATOR) || on_upper_walkway(s) {
            return Eta::Done;
        }

        // Latch phases before checking pre-rearm HP loss so a valid re-arm on the
        // ridge immediately transitions to Phase 2.
        if s.action == ACT_LAVA_BOOST && s.pos[2] < -2300.0 {
            mem.flags |= BOOST1;
        }
        if (s.action == ACT_LAVA_BOOST && s.pos[1] >= 1320.0 && s.vel[1] >= 48.0)
            || (s.action == ACT_LAVA_BOOST_LAND && s.pos[1] >= 1250.0)
            || (s.pos[1] >= 1550.0 && s.pos[2] < -2300.0)
        {
            mem.flags |= BOOST1 | REARMED;
        }

        if s.zone() != (LEVEL_LLL as u16, 2)
            || !s.alive()
            || s.health < 0x100
            || (mem.flags & REARMED == 0 && s.health < 0x400 && s.pos[1] < 1300.0)
        {
            return Eta::Lost;
        }

        let apex = lava_apex(s);

        // Phase 2 (REARMED): ride the second lava boost onto UPPER_LAND.
        if mem.flags & REARMED != 0 {
            let rem_y = (UPPER_LAND[1] - apex).max(0.0);
            let cur_y = (UPPER_LAND[1] - s.pos[1]).max(0.0);
            let horiz = frames_for(hdist(s.pos, UPPER_LAND));
            return Eta::Frames((horiz * 0.5 + cur_y as f64 / 55.0 + rem_y as f64 / 20.0 + 1.0).max(1.0));
        }

        // Phase 1 (BOOST1): climb the first lava boost to REARM_RIDGE, heavily
        // penalizing premature low-Y boosts whose apex cannot reach the ridge.
        if mem.flags & BOOST1 != 0 {
            let rem_y = (REARM_RIDGE[1] - apex).max(0.0);
            let cur_y = (REARM_RIDGE[1] - s.pos[1]).max(0.0);
            let horiz = frames_for(hdist(s.pos, REARM_RIDGE));
            let low_pen = if apex < MIN_BOOST1_APEX {
                25.0 + (MIN_BOOST1_APEX - apex) as f64 / 25.0
            } else {
                0.0
            };
            return Eta::Frames(
                PHASE2_BASE + horiz * 0.6 + cur_y as f64 / 55.0 + rem_y as f64 / 20.0 + low_pen,
            );
        }

        // Phase 0: approach BOOST1_SPOT and climb the lava-waterfall apron height.
        let d_boost1 = hdist(s.pos, BOOST1_SPOT);
        let slope_rem = (BOOST1_SPOT[1] - s.pos[1]).max(0.0);
        Eta::Frames(PHASE1_BASE + frames_for(d_boost1) + slope_rem as f64 / 25.0)
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::extra::tech::testkit::{ACT_WALKING, st};
    use obrrt_core::fold;

    fn at_vel(pos: [f32; 3], vy: f32, action: u32) -> St {
        let mut s = st(LEVEL_LLL, 2, pos, action);
        s.vel = [0.0, vy, 0.0];
        s
    }

    #[test]
    fn monotonic_eta_across_tas_milestones() {
        let obj = VolcanoShortcut;
        assert!(obj.allows_lava_boost());
        let traj = vec![
            at_vel([-955.0, 103.0, -1029.0], 0.0, ACT_WALKING),
            at_vel(APRON_LIP, 0.0, ACT_WALKING),
            at_vel(BOOST1_SPOT, 84.0, ACT_LAVA_BOOST),
            at_vel(REARM_RIDGE, 84.0, ACT_LAVA_BOOST),
            at_vel(UPPER_LAND, 0.0, ACT_WALKING),
        ];
        assert!(obj.base_criteria(&traj[0]));
        let (met, etas) = fold(&obj, &traj);
        assert_eq!(met, Some(4), "{etas:?}");
        let f: Vec<f64> = etas.iter().map(|e| e.frames()).collect();
        assert!(
            f.windows(2).all(|w| w[1] < w[0]),
            "VolcanoShortcut ETA not strictly decreasing: {f:?}"
        );

        // Premature low-Y lava boost at APRON_LIP (apex ~ 1103.5 < 1298) gets the +25 penalty
        // and scores worse than approaching BOOST1_SPOT cleanly.
        let mut mem_low = Mem::default();
        let low_boost = at_vel(APRON_LIP, 84.0, ACT_LAVA_BOOST);
        let eta_low = obj.eta(&low_boost, &traj[0], &mut mem_low).frames();
        assert!(
            eta_low > f[1] + 20.0,
            "low-Y lava boost should be penalized: low={eta_low} vs lip={}",
            f[1]
        );
    }

    #[test]
    fn lost_on_low_hp_and_wrong_zone() {
        let obj = VolcanoShortcut;
        let start = at_vel([-955.0, 103.0, -1029.0], 0.0, ACT_WALKING);

        // Below 0x400 HP before re-arming below y=1300 is Lost.
        let mut low_pre = at_vel(BOOST1_SPOT, 84.0, ACT_LAVA_BOOST);
        low_pre.health = 0x300;
        assert_eq!(obj.eta(&low_pre, &start, &mut Mem::default()), Eta::Lost);

        // Below 0x100 HP anywhere is Lost.
        let mut critical = at_vel(REARM_RIDGE, 84.0, ACT_LAVA_BOOST);
        critical.health = 0x080;
        assert_eq!(obj.eta(&critical, &start, &mut Mem::default()), Eta::Lost);

        // Wrong area is Lost.
        let wrong_area = st(LEVEL_LLL, 1, UPPER_LAND, ACT_WALKING);
        assert_eq!(obj.eta(&wrong_area, &start, &mut Mem::default()), Eta::Lost);

        // Burning floor on upper walkway does not count as Done.
        let mut burning = at_vel(UPPER_LAND, 0.0, ACT_WALKING);
        burning.floor_type = SURFACE_BURNING;
        assert_ne!(obj.eta(&burning, &start, &mut Mem::default()), Eta::Done);
    }

    #[test]
    fn steer_targets_and_pad_overlay() {
        let obj = VolcanoShortcut;
        let s0 = at_vel([-955.0, 103.0, -1029.0], 0.0, ACT_WALKING);
        let mut s1 = at_vel(APRON_LIP, 0.0, ACT_WALKING);
        s1.forward_vel = 35.0;
        let s2 = at_vel(BOOST1_SPOT, 84.0, ACT_LAVA_BOOST);
        let s3 = at_vel(REARM_RIDGE, 84.0, ACT_LAVA_BOOST);

        assert_eq!(obj.steer_target(&s0), Some(APRON_LIP));
        assert_eq!(obj.steer_target(&s1), Some(BOOST1_SPOT));
        assert_eq!(obj.steer_target(&s2), Some(REARM_RIDGE));
        assert_eq!(obj.steer_target(&s3), Some(UPPER_LAND));

        let ov = obj.pad_overlay().unwrap();
        // During ACT_LAVA_BOOST, A/B/Z are stripped while stick is kept.
        let p_boost = ov.pad(&[s2], &[], GamePad::new(A_BUTTON | B_BUTTON | Z_TRIG, 64, -90));
        assert_eq!(p_boost.button, 0);
        assert_eq!((p_boost.stick_x, p_boost.stick_y), (64, -90));
        // On APRON_LIP at fv > 30 with no button, dive B is hinted.
        let p_lip = ov.pad(&[s1], &[], GamePad::new(0, 10, -120));
        assert_eq!(p_lip.button, B_BUTTON);
    }
}
