//! One ordinal ride milestone. Star gates are applied by LensGate before eval.
use crate::objective::{Cx, Objective};
use obrrt_core::{
    St, dist,
    layout::ACT_FLAG_AIR,
    target::{Point, sub},
};
use obrrt_objectives::inverse::dyn_launch::snapshot_plan;
use serde::Deserialize;

fn one() -> u8 {
    1
}
fn radius() -> f32 {
    400.
}
fn distance() -> f32 {
    2200.
}
fn bins() -> u8 {
    4
}

#[derive(Debug, Deserialize)]
pub struct DynPlatformRide {
    level: u16,
    #[serde(default = "one")]
    area: u8,
    behavior: String,
    slot: Option<u16>,
    dest: Point,
    #[serde(default = "radius")]
    dest_radius: f32,
    #[serde(default = "distance")]
    max_dist: f32,
    #[serde(default = "bins")]
    phase_bins: u8,
}

impl DynPlatformRide {
    pub const VALUES: u8 = 9;

    pub fn checked(self) -> anyhow::Result<Self> {
        anyhow::ensure!(
            !self.behavior.trim().is_empty()
                && self.dest_radius > 0.
                && self.max_dist > 0.
                && (2..=4).contains(&self.phase_bins),
            "invalid DynPlatformRide behavior, radius or phase_bins"
        );
        Ok(self)
    }

    fn phase(&self, s: &St) -> Option<i32> {
        if s.zone() != (self.level, self.area) {
            return None;
        }
        let o = s
            .objects()
            .iter()
            .filter(|o| self.slot.is_none_or(|n| n == o.slot) && o.bhv_name() == self.behavior)
            .min_by(|a, b| dist(s.pos, a.pos).total_cmp(&dist(s.pos, b.pos)))?;
        if matches!(o.bhv_name(), "bhvWhompKingBoss" | "bhvSmallWhomp") && o.action >= 8
            || o.bhv_name() == "bhvPlatformOnTrack" && matches!(o.action, 0 | 4)
        {
            return None;
        }
        if dist(s.pos, o.pos).min(dist(s.pos, self.dest)) > self.max_dist {
            return None;
        }
        let [x, y, z] = sub(self.dest, s.pos);
        if x * x + z * z <= self.dest_radius * self.dest_radius && y.abs() <= 350. {
            return Some(8);
        }
        let king = self.behavior == "bhvWhompKingBoss";
        let whomp = king || self.behavior == "bhvSmallWhomp";
        let track = self.behavior == "bhvPlatformOnTrack";
        let k = ((0x4000 - o.pitch_roll[0]) / 512).clamp(0, 32);
        let top = if whomp {
            let f = obrrt_objectives::inverse::dyngeo::WhompKinematics::from_object(o).faces();
            f.head[0][1]
        } else if track {
            o.pos[1] + 20.
        } else {
            s.floor_obj_y.unwrap_or(o.pos[1])
        };
        let air = s.action_has(ACT_FLAG_AIR);
        if air
            && s.vel[0] * x + s.vel[2] * z > 0.
            && s.pos[1] >= top - 40.
            && (!whomp || o.action == 6 && k > 0)
        {
            return Some(7);
        }
        if king && o.action == 6 && o.health == 2 && k == 0 {
            return Some(2);
        }
        if air || s.floor_obj != Some(o.slot) || (s.pos[1] - s.floor_y).abs() > 5. {
            let primed = if whomp {
                matches!(o.action, 3..=6) || king && o.pos[0] >= 1150.
            } else if track {
                matches!(o.action, 1 | 2)
            } else {
                o.action != 0
            };
            return Some(i32::from(primed));
        }
        if whomp && (o.action != 6 || k == 0) {
            return Some(2);
        }
        if whomp && (14..=18).contains(&k) {
            return Some(6);
        }
        let Some(plan) = snapshot_plan(s, o, self.dest, s.floor_y) else {
            return Some(2);
        };
        if plan.t <= 4 {
            return Some(6);
        }
        let elapsed = if whomp {
            k
        } else if track {
            obrrt_objectives::extra::rides::rr::arc_frames(o).unwrap_or(0)
        } else {
            o.timer.clamp(0, 4096)
        };
        Some(2 + (elapsed * self.phase_bins as i32 / (elapsed + i32::from(plan.t) - 4)).min(3))
    }
}

impl Objective for DynPlatformRide {
    fn fields(&self) -> &[&'static str] {
        &["ride_phase"]
    }
    fn needs_objects(&self) -> bool {
        true
    }
    fn eval(&self, s: &St, cx: &mut Cx) {
        if let Some(v) = self.phase(s) {
            cx.put(0, v)
        }
    }
}
