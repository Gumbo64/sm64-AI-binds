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

/// Solid rock waypoints matching the 120-star TAS safe approach (`f=67635..67762`):
/// Spawn `(-955, 102, -1029)` -> Long-Jump at `HOP_LIP` across the 400u lava gap onto
/// `ROCK_MID` -> run across the solid rock island to `ROCK_TURN` -> `ROCK_LAUNCH` ->
/// Long-Jump across the lava lake onto the non-burning `0x13` ramp `(280, 219, -2805)`
/// -> slide up to `BOOST1_SPOT (266, 316, -2828)` -> B1 to `REARM_RIDGE (137, 1410, -2892)` ->
/// B2 hugging `UPPER_CLIMB (-15, 2200, -2892)` -> land on `UPPER_LAND (-45, 2485, -2631)`.
const ROCK_MID: [f32; 3] = [136.0, 60.0, -1317.0];
const ROCK_TURN: [f32; 3] = [915.0, 82.0, -1620.0];
const ROCK_LAUNCH: [f32; 3] = [922.0, 31.0, -1775.0];
const BOOST1_SPOT: [f32; 3] = [266.0, 316.0, -2828.0];
/// Mid-height burning lava-wall ridge (`z = -2892` slopes up as `x` decreases: `x=150 -> y=1358`,
/// `x=137 -> y=1410`, `x=122 -> y=1455`), so re-arming here gives Boost 2 an apex of `2500..2595`.
const REARM_RIDGE: [f32; 3] = [137.0, 1410.0, -2892.0];
/// Wall-hugging climb waypoint during Boost 2 (`z = -2892`, matching TAS f=67751) so Mario
/// clears the upper-walkway overhang before pulling `+Z` onto `UPPER_LAND`!
const UPPER_CLIMB: [f32; 3] = [-15.0, 2200.0, -2892.0];
/// Safe upper walkway landing spot (non-burning `0x15` floor at `y = 2484.6`, directly
/// reachable from `REARM_RIDGE` in one `ACT_LAVA_BOOST`, centered slightly deeper onto the flat ledge).
const UPPER_LAND: [f32; 3] = [-60.0, 2485.0, -2560.0];

const ACT_WALKING: u32 = 0x0400_0440;
const ACT_CROUCH_SLIDE: u32 = 0x0480_8459;
const ACT_LONG_JUMP: u32 = 0x0300_0888;
const ACT_LAVA_BOOST: u32 = 0x0102_08B7;
const ACT_LAVA_BOOST_LAND: u32 = 0x0800_0239;
const SURFACE_BURNING: i16 = 0x0001;

/// `mem.flags`: first lava boost triggered near the waterfall.
const BOOST1: u32 = 1;
/// `mem.flags`: re-armed at the mid-height ridge for the second lava boost.
const REARMED: u32 = 2;
/// `mem.flags`: Boost 1 launched too low (`apex < MIN_BOOST1_APEX`), unable to reach `REARM_RIDGE` high enough.
const B1_LOW: u32 = 4;

/// Minimum ballistic apex of the first lava boost to reach `REARM_RIDGE` high enough
/// (`y >= 1355`) for Boost 2 to clear the `y >= 2485` upper walkway lip.
const MIN_BOOST1_APEX: f32 = 1360.0;
/// Base ETA frames remaining once re-armed at `REARM_RIDGE` (Boost 2 flight).
const PHASE2_BASE: f64 = 38.0;
/// Base ETA frames remaining at `BOOST1_SPOT` just before Boost 1 triggers.
const PHASE1_BASE: f64 = 62.0;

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

fn grounded(s: &St) -> bool {
    s.pos[1] - s.floor_y < 12.0 && s.floor_type != SURFACE_BURNING
}

/// First lava-gap launch edge on the spawn platform (`(-660..-500, y<110, z>-1300)`).
fn on_spawn_lip(s: &St) -> bool {
    (-660.0..=-490.0).contains(&s.pos[0])
        && s.pos[2] > -1320.0
        && grounded(s)
        && s.forward_vel > 12.0
}

/// North edge of the solid rock island (`ROCK_LAUNCH`), ready to long-jump over the lava
/// lake directly onto the `y=219..316` non-burning waterfall ramp (`BOOST1_SPOT`).
fn on_rock_launch(s: &St) -> bool {
    (760.0..=1040.0).contains(&s.pos[0])
        && (-1850.0..=-1710.0).contains(&s.pos[2])
        && grounded(s)
        && s.forward_vel > 14.0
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
            population: 32,
            generations: 8,
            horizon: 210,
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
        // Stay locked onto `REARM_RIDGE` through the apex of Boost 1 (`y >= 1340, vy < 55`);
        // once Boost 2 re-arms, hug `UPPER_CLIMB` (`z = -2892`) until `y >= 2150` to clear
        // the upper-walkway overhang, then pull `+Z` onto `UPPER_LAND`!
        let boost2_active =
            s.pos[1] >= 1500.0 || (s.action == ACT_LAVA_BOOST && s.pos[1] >= 1340.0 && s.vel[1] >= 55.0);
        Some(if boost2_active && s.pos[1] >= 2150.0 {
            UPPER_LAND
        } else if boost2_active {
            UPPER_CLIMB
        } else if s.action == ACT_LAVA_BOOST {
            REARM_RIDGE
        } else if s.pos[2] <= -1710.0 || (s.action == ACT_LONG_JUMP && s.pos[0] > 200.0 && s.pos[2] < -1600.0) {
            BOOST1_SPOT
        } else if s.pos[0] < 100.0 && s.pos[2] > -1500.0 {
            ROCK_MID
        } else if s.pos[0] < 820.0 && s.pos[2] > -1620.0 {
            ROCK_TURN
        } else {
            ROCK_LAUNCH
        })
    }

    fn steer_button(&self, s: &St) -> u16 {
        if s.action == ACT_CROUCH_SLIDE && (on_spawn_lip(s) || on_rock_launch(s)) {
            Z_TRIG | A_BUTTON
        } else if s.action == ACT_WALKING && (on_spawn_lip(s) || on_rock_launch(s)) {
            Z_TRIG
        } else {
            0
        }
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
            // Assist clean Long-Jumps (Z -> A) at the two solid-rock launch edges:
            // 1) `on_spawn_lip`: crosses the 400u lava gap onto `ROCK_MID`;
            // 2) `on_rock_launch`: flies 1100u across the lava lake directly onto the
            //    `y=219..316` non-burning ramp at `BOOST1_SPOT`!
            if on_spawn_lip(s) || on_rock_launch(s) {
                let held_a = played.last().is_some_and(|p| p.button & A_BUTTON != 0);
                let held_z = played.last().is_some_and(|p| p.button & Z_TRIG != 0);
                if s.action == ACT_CROUCH_SLIDE {
                    let btn = Z_TRIG | if held_a { 0 } else { A_BUTTON };
                    return (GamePad::new(btn, g.stick_x, g.stick_y), true);
                }
                if s.action == ACT_WALKING && !held_z {
                    return (GamePad::new(Z_TRIG, g.stick_x, g.stick_y), true);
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

        let apex = lava_apex(s);

        // Latch phases before checking pre-rearm HP loss so a valid re-arm on the
        // ridge immediately transitions to Phase 2. Latch BOOST1 on ANY lava boost
        // (even flat y=0 lava at z > -2300) so premature burning can never exploit
        // Phase 0's height gradient!
        if mem.flags & BOOST1 == 0 && s.action == ACT_LAVA_BOOST {
            mem.flags |= BOOST1;
            if apex < MIN_BOOST1_APEX {
                mem.flags |= B1_LOW;
            }
        }
        if (s.action == ACT_LAVA_BOOST && s.pos[1] >= 1310.0 && s.vel[1] >= 55.0 && apex >= 2430.0)
            || (s.action == ACT_LAVA_BOOST_LAND && s.pos[1] >= 1310.0)
            || (s.pos[1] >= 2420.0 && s.pos[2] < -2300.0)
        {
            mem.flags |= BOOST1 | REARMED;
        }

        if s.zone() != (LEVEL_LLL as u16, 2)
            || !s.alive()
            || s.health < 0x100
            || (mem.flags & REARMED == 0 && s.health < 0x400 && apex < 2430.0)
        {
            return Eta::Lost;
        }

        let b1_low_pen = if mem.flags & B1_LOW != 0 { 55.0 } else { 0.0 };

        // Phase 2 (REARMED): hug `UPPER_CLIMB` (`z = -2892`) until `y >= 2150` to clear
        // the upper-walkway overhang, then pull `+Z` onto `UPPER_LAND`.
        if mem.flags & REARMED != 0 {
            let rem_y = (UPPER_LAND[1] - apex).max(0.0);
            let cur_y = (UPPER_LAND[1] - s.pos[1]).max(0.0);
            let d_upper = if s.pos[1] < 2150.0 {
                hdist(s.pos, UPPER_CLIMB) + hdist(UPPER_CLIMB, UPPER_LAND)
            } else {
                hdist(s.pos, UPPER_LAND)
            };
            let horiz = frames_for(d_upper);
            let low2_pen = if apex < 2450.0 { b1_low_pen * 0.5 } else { 0.0 };
            let land_rem = if s.pos[1] >= 2450.0 {
                (s.pos[1] - s.floor_y).max(0.0) as f64 / 80.0
            } else {
                0.0
            };
            return Eta::Frames(
                (horiz * 0.4 + cur_y as f64 / 55.0 + rem_y as f64 / 10.0 + land_rem + low2_pen + 1.0).max(1.0),
            );
        }

        // Phase 1 (BOOST1): climb the first lava boost to REARM_RIDGE, heavily
        // penalizing premature low-Y boosts whose apex cannot reach the ridge high enough.
        if mem.flags & BOOST1 != 0 {
            let rem_y = (REARM_RIDGE[1] - apex).max(0.0);
            let cur_y = (REARM_RIDGE[1] - s.pos[1]).max(0.0);
            let horiz = frames_for(hdist(s.pos, REARM_RIDGE));
            let low_pen = if apex < MIN_BOOST1_APEX {
                45.0 + (MIN_BOOST1_APEX - apex) as f64 / 10.0
            } else {
                0.0
            };
            return Eta::Frames(
                PHASE2_BASE + horiz * 0.6 + cur_y as f64 / 55.0 + rem_y as f64 / 18.0 + low_pen.max(b1_low_pen),
            );
        }

        // Phase 0: follow the solid-rock TAS route `ROCK_MID -> ROCK_TURN -> ROCK_LAUNCH`
        // then long-jump across the lava lake onto the elevated `BOOST1_SPOT` apron (`y=316`).
        let d_path = if s.pos[2] <= -1710.0 || (s.action == ACT_LONG_JUMP && s.pos[0] > 200.0 && s.pos[2] < -1600.0) {
            hdist(s.pos, BOOST1_SPOT)
        } else if s.pos[0] < 100.0 && s.pos[2] > -1500.0 {
            hdist(s.pos, ROCK_MID)
                + hdist(ROCK_MID, ROCK_TURN)
                + hdist(ROCK_TURN, ROCK_LAUNCH)
                + hdist(ROCK_LAUNCH, BOOST1_SPOT)
        } else if s.pos[0] < 820.0 && s.pos[2] > -1620.0 {
            hdist(s.pos, ROCK_TURN) + hdist(ROCK_TURN, ROCK_LAUNCH) + hdist(ROCK_LAUNCH, BOOST1_SPOT)
        } else {
            hdist(s.pos, ROCK_LAUNCH) + hdist(ROCK_LAUNCH, BOOST1_SPOT)
        };
        let slope_rem = (BOOST1_SPOT[1] - s.pos[1]).max(0.0);
        Eta::Frames(PHASE1_BASE + frames_for(d_path) + slope_rem as f64 / 15.0)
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
            at_vel(ROCK_MID, 0.0, ACT_WALKING),
            at_vel(ROCK_LAUNCH, 0.0, ACT_WALKING),
            at_vel(BOOST1_SPOT, 84.0, ACT_LAVA_BOOST),
            at_vel(REARM_RIDGE, 84.0, ACT_LAVA_BOOST),
            at_vel(UPPER_LAND, 0.0, ACT_WALKING),
        ];
        assert!(obj.base_criteria(&traj[0]));
        let (met, etas) = fold(&obj, &traj);
        assert_eq!(met, Some(5), "{etas:?}");
        let f: Vec<f64> = etas.iter().map(|e| e.frames()).collect();
        assert!(
            f.windows(2).all(|w| w[1] < w[0]),
            "VolcanoShortcut ETA not strictly decreasing: {f:?}"
        );

        // Premature low-Y lava boost on flat y=0 lava gets the low-apex penalty
        // and scores worse than approaching BOOST1_SPOT cleanly from ROCK_LAUNCH.
        let mut mem_low = Mem::default();
        let low_boost = at_vel([400.0, 1.0, -2500.0], 84.0, ACT_LAVA_BOOST);
        let eta_low = obj.eta(&low_boost, &traj[0], &mut mem_low).frames();
        assert!(
            eta_low > f[2] + 20.0,
            "low-Y lava boost should be penalized: low={eta_low} vs launch={}",
            f[2]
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
        let mut s1 = at_vel(ROCK_LAUNCH, 0.0, ACT_WALKING);
        s1.floor_y = ROCK_LAUNCH[1];
        s1.forward_vel = 30.0;
        let s2 = at_vel(BOOST1_SPOT, 84.0, ACT_LAVA_BOOST);
        let s3 = at_vel(REARM_RIDGE, 84.0, ACT_LAVA_BOOST);
        let s4 = at_vel([-15.0, 2200.0, -2892.0], 40.0, ACT_LAVA_BOOST);

        assert_eq!(obj.steer_target(&s0), Some(ROCK_MID));
        assert_eq!(obj.steer_target(&s1), Some(BOOST1_SPOT));
        assert_eq!(obj.steer_target(&s2), Some(REARM_RIDGE));
        assert_eq!(obj.steer_target(&s3), Some(UPPER_CLIMB));
        assert_eq!(obj.steer_target(&s4), Some(UPPER_LAND));

        let ov = obj.pad_overlay().unwrap();
        // During ACT_LAVA_BOOST, A/B/Z are stripped while stick is kept.
        let p_boost = ov.pad(&[s2], &[], GamePad::new(A_BUTTON | B_BUTTON | Z_TRIG, 64, -90));
        assert_eq!(p_boost.button, 0);
        assert_eq!((p_boost.stick_x, p_boost.stick_y), (64, -90));
        // On ROCK_LAUNCH walking at speed, Z is hinted to initiate the Long-Jump over the lava lake.
        let p_launch = ov.pad(&[s1], &[], GamePad::new(0, 10, -120));
        assert_eq!(p_launch.button, Z_TRIG);
    }
}
