//! Single-field BitFS milestones. Position gates never become grid coordinates.
use obrrt_core::{Obj, St, layout::ACT_FLAG_AIR};
use obrrt_objectives::inverse::{bullyfst, lipsquish};
use serde::Deserialize;

use super::util::dist;
use crate::objective::{Cx, LaneRole, Objective};

fn bully(st: &St) -> Option<&Obj> {
    st.objects().iter().find(|o| {
        o.slot == 27
            && o.bhv_name() == "bhvSmallBully"
            && o.forward_vel.is_finite()
            && (o.action < bullyfst::BULLY_ACT_LAVA_DEATH || bullyfst::is_oob_battery(o))
    })
}

/// B27 keeps moving while Mario returns to the same patch of pyramid.
/// The Stage owns this relative position and heading, never the milestone
/// lane. Stop tracking it once a single step can leave the recapture area.
pub(super) fn orbit_key(st: &St) -> Option<i32> {
    if st.zone() != (19, 1) {
        return None;
    }
    let b = bully(st)?;
    if !bullyfst::is_oob_battery(b)
        || !(40.0..700.).contains(&b.forward_vel.abs())
        || st.hdist(b.pos) > 1024.
    {
        return None;
    }
    // B27 can return to exactly the same position two frames later,
    // while Track 85 moves 16 u. Keep that wall-reset timing in the
    // Stage key (9 + 9 relative position bits, 3 heading, 11 track X).
    let offset = |i: usize| {
        (((b.pos[i] - st.pos[i]) / 4.).floor() as i32).clamp(-256, 255) + 256
    };
    let track = st.objects().iter()
        .find(|o| o.slot == 85 && o.bhv_name() == "bhvPlatformOnTrack")
        .map_or(0, |o| ((o.pos[0] / 8.).floor() as i32 + 1024).clamp(1, 2047));
    let yaw = i32::from(b.yaw as u16 >> 13);
    Some((offset(0) << 23) | (offset(2) << 14) | (yaw << 11) | track)
}

const SPEEDS: [f32; 16] = [
    0.,
    50.,
    100.,
    160.,
    250.,
    400.,
    700.,
    1200.,
    2000.,
    5000.,
    20_000.,
    100_000.,
    500_000.,
    2_000_000.,
    10_000_000.,
    15_700_000.,
];

#[derive(Deserialize)]
pub struct BitFSBullySpeedTier {
    /// Limit low-speed orbits to contact range and the Track 85 wall reset.
    #[serde(default)]
    max_dist: Option<f32>,
    /// Optional additional recapture window on a loaded pyramid.
    #[serde(default)]
    rim_radius: Option<f32>,
}

impl Objective for BitFSBullySpeedTier {
    fn fields(&self) -> &[&'static str] {
        &["bully_tier"]
    }
    fn needs_objects(&self) -> bool {
        true
    }

    fn eval(&self, st: &St, cx: &mut Cx) {
        if st.zone() != (19, 1) {
            return;
        }
        let Some(b) = bully(st) else { return };
        let speed = b.forward_vel.abs();
        let sub_lava_revive =
            b.action == bullyfst::BULLY_ACT_KNOCKBACK && b.pos[1] < lipsquish::LAVA_Y;
        if speed < 40. && !sub_lava_revive {
            return;
        }
        let wall = (-2350.0..=-1500.).contains(&st.pos[0])
            && (-340.0..=-285.).contains(&st.pos[2])
            && st.pos[1] < -2850.;
        if speed < 700. && !wall && self.max_dist.is_some_and(|r| dist(st.pos, b.pos) > r) {
            // A raised rim also makes the sub-lava orbit actionable, even
            // before B27 returns to direct contact or the wall reset.
            if !sub_lava_revive || self.rim_radius.and_then(|r| squish_pyramid(st, r)).is_none() {
                return;
            }
        }
        cx.put(0, SPEEDS[1..].partition_point(|&v| speed >= v) as i32);
        cx.all_children();
    }
    fn lane_role(&self) -> LaneRole {
        LaneRole::SpeedTier
    }
}

#[derive(Deserialize)]
pub struct BitFSSquishSite {
    #[serde(default)]
    max_dist: Option<f32>,
}

fn squish_pyramid(st: &St, radius: f32) -> Option<&Obj> {
    st.objects().iter().find(|o| {
        let [nx, ny, nz] = o.pyramid_normal;
        matches!(o.slot, 84 | 83)
            && o.bhv_name() == "bhvBitfsTiltingInvertedPyramid"
            && dist(st.pos, o.pos) <= radius
            && [nx, ny, nz].into_iter().all(f32::is_finite)
            && ny > 0.
            && (st.squish_timer > 0 || nx.abs() + nz.abs() >= 0.30)
    })
}

impl Objective for BitFSSquishSite {
    fn fields(&self) -> &[&'static str] {
        &["squish_site"]
    }
    fn needs_objects(&self) -> bool {
        true
    }

    fn eval(&self, st: &St, cx: &mut Cx) {
        if st.zone() != (19, 1) {
            return;
        }
        let Some(p) = squish_pyramid(st, self.max_dist.unwrap_or(450.)) else {
            return;
        };
        let dx = st.pos[0] - p.pos[0];
        let dz = st.pos[2] - p.pos[2];
        let side = if dx.abs() >= dz.abs() {
            i32::from(dx < 0.)
        } else {
            2 + i32::from(dz < 0.)
        };
        cx.put(0, 4 * i32::from(p.slot == 83) + side);
        cx.all_children();
    }
    fn lane_role(&self) -> LaneRole {
        LaneRole::Site
    }
}

#[derive(Deserialize)]
pub struct BitFSDryTiltExit {}

impl Objective for BitFSDryTiltExit {
    fn fields(&self) -> &[&'static str] {
        &["exit_phase"]
    }
    fn needs_objects(&self) -> bool {
        true
    }

    fn eval(&self, st: &St, cx: &mut Cx) {
        if st.zone() != (19, 1) || !st.alive() || lipsquish::on_lava(st) {
            return;
        }
        let [x, y, z] = st.pos;
        let pu = x.abs() > 32768.;
        let upper = y > -2000.;
        if !pu && !upper && !bully(st).is_some_and(|b| b.forward_vel.abs() >= 10_000_000.) {
            return;
        }
        let grounded = st.action & ACT_FLAG_AIR == 0 && (y - st.floor_y).abs() <= 1.;
        let receive = grounded
            && st.floor_obj == Some(83)
            && st.objects().iter().any(|o| {
                if o.slot != 83 || o.bhv_name() != "bhvBitfsTiltingInvertedPyramid" {
                    return false;
                }
                // Horizontal radius of the unit normal. Raw tilt need not be normalized.
                let [nx, ny, nz] = o.pyramid_normal;
                let r = nx.hypot(nz);
                ny.is_finite() && ny > 0. && r / r.hypot(ny) <= 0.568
            });
        let phase = if pu {
            1
        } else if (5000.0..=7500.).contains(&x) && y >= 2500. && (-400.0..=600.).contains(&z) {
            7
        } else if upper && grounded && st.floor_obj == Some(75) {
            6
        } else if upper && grounded && (2663.0..=3730.).contains(&x) && (-200.0..=815.).contains(&z)
        {
            5
        } else if upper && grounded && st.forward_vel.abs() <= 32. {
            4
        } else if upper {
            3
        } else if receive {
            2
        } else {
            0
        };
        cx.put(0, phase);
        cx.all_children();
    }
    fn lane_role(&self) -> LaneRole {
        LaneRole::ExitTier
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::objective::Tree;
    use crate::testutil::{obj, st, with_objects};

    fn tree(kind: &str) -> Tree {
        Tree::load(&format!(
            r#"{{"kind":"Root","children":[{{"kind":"{kind}","params":{{}}}}]}}"#
        ))
        .unwrap()
    }

    fn value(tree: &Tree, s: &St) -> Option<i32> {
        tree.key(s).iter().find(|e| e.0 == 1).map(|e| e.2)
    }

    #[test]
    fn orbit_only_separates_active_low_speed_battery_poses() {
        let t = Tree::load(r#"{"kind":"Root","children":[{"kind":"Stage","params":{"level":19,"key_bitfs_orbit":true}}]}"#).unwrap();
        let s = st([-1900., -3000., -680.], 0., 19, 1, 0);
        let mut b = obj("bhvSmallBully", 27, [-1900., -3161., -400.]);
        b.action = 2;
        b.forward_vel = 176.;
        let before = value(&t, &with_objects(s.clone(), vec![b.clone()]));
        assert!(before.is_some());
        let mut track = obj("bhvPlatformOnTrack", 85, [-2080., -3360., 0.]);
        let at_lip = value(&t, &with_objects(s.clone(), vec![b.clone(), track.clone()]));
        track.pos[0] -= 16.;
        assert_ne!(at_lip, value(&t, &with_objects(s.clone(), vec![b.clone(), track])));
        b.pos[0] += 176.;
        assert_ne!(before, value(&t, &with_objects(s.clone(), vec![b.clone()])));
        b.forward_vel = 700.;
        assert_eq!(value(&t, &with_objects(s, vec![b])), None);
    }

    #[test]
    fn speed_thresholds_and_revive() {
        let t = tree("BitFSBullySpeedTier");
        let s = st([0.; 3], 0., 19, 1, 0);
        let mut b = obj("bhvSmallBully", 27, [0.; 3]);
        assert_eq!(value(&t, &s), None);
        for (i, &speed) in SPEEDS.iter().enumerate() {
            b.forward_vel = -speed.max(40.);
            assert_eq!(
                value(&t, &with_objects(s.clone(), vec![b.clone()])),
                Some(i as i32)
            );
        }
        b.forward_vel = 39.;
        assert_eq!(value(&t, &with_objects(s.clone(), vec![b.clone()])), None);
        b.pos[1] = -3161.;
        b.action = 2;
        assert_eq!(
            value(&t, &with_objects(s.clone(), vec![b.clone()])),
            Some(0)
        );
        b.slot = 26;
        assert_eq!(value(&t, &with_objects(s, vec![b])), None);
    }

    #[test]
    fn sites_and_exit_gates() {
        let sites = tree("BitFSSquishSite");
        let exit = tree("BitFSDryTiltExit");
        let mut seen = std::collections::HashSet::new();
        for slot in [83, 84] {
            for (x, z) in [(100., 0.), (-100., 0.), (0., 100.), (0., -100.)] {
                let mut p = obj("bhvBitfsTiltingInvertedPyramid", slot, [0., -3225., 0.]);
                let mut s = st([x, -2950., z], 0., 19, 1, 0);
                assert_eq!(
                    value(&sites, &with_objects(s.clone(), vec![p.clone()])),
                    None
                );
                s.squish_timer = 1;
                assert!(value(&sites, &with_objects(s.clone(), vec![p.clone()])).is_some());
                s.squish_timer = 0;
                p.pyramid_normal = [0.15, 0.9, -0.15];
                seen.insert(value(&sites, &with_objects(s, vec![p])).unwrap());
            }
        }
        assert_eq!(seen.len(), 8);
        let mut s = st([0., -2950., 0.], 0., 19, 1, 0);
        assert_eq!(value(&exit, &s), None);
        s.pos[0] = 32769.;
        assert_eq!(value(&exit, &s), Some(1));
        s.pos[0] = 0.;
        s.floor_obj = Some(83);
        s.floor_y = s.pos[1];
        let mut b = obj("bhvSmallBully", 27, s.pos);
        b.forward_vel = 10_000_000.;
        let mut p = obj("bhvBitfsTiltingInvertedPyramid", 83, s.pos);
        assert_eq!(
            value(&exit, &with_objects(s.clone(), vec![p.clone(), b.clone()])),
            Some(2)
        );
        p.pyramid_normal = [0.8, 0.6, 0.];
        assert_eq!(value(&exit, &with_objects(s.clone(), vec![p, b])), Some(0));
        s.pos = [1000., -1279., 0.];
        s.floor_y = -1279.;
        assert_eq!(value(&exit, &s), Some(4));
        s.floor_obj = Some(75);
        assert_eq!(value(&exit, &s), Some(6));
        s.pos = [6550., 3700., 0.];
        assert_eq!(value(&exit, &s), Some(7));
    }
}
