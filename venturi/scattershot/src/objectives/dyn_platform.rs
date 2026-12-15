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
fn launch_range() -> f32 {
    1780.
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
    #[serde(default = "launch_range")]
    launch_max_dist: f32,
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
                && self.launch_max_dist > 0.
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
        // A nearby destination alone says nothing about the phase of a
        // remote lift. Keep elevator keys local to the moving object.
        let lift = matches!(o.bhv_name(), "bhvTTCElevator" | "bhvHmcElevatorPlatform");
        if dist(s.pos, o.pos) > self.max_dist && (lift || dist(s.pos, self.dest) > self.max_dist) {
            return None;
        }
        let [x, y, z] = sub(self.dest, s.pos);
        let arrived = x * x + z * z < self.dest_radius.powi(2) && y.abs() <= 350.;
        if matches!(o.bhv_name(), "bhvWhompKingBoss" | "bhvSmallWhomp") && o.action >= 8 {
            return None;
        }
        if o.bhv_name() == "bhvPlatformOnTrack" && matches!(o.action, 0 | 1 | 4) {
            // A direct transfer can reach a second, live carpet without ever
            // riding the source. Never credit empty space at the destination.
            if o.action != 1 || dist(s.pos, self.dest) > 2. * self.dest_radius {
                return None;
            }
            let live = s.objects().iter().any(|other| {
                other.slot != o.slot
                    && other.bhv_name() == "bhvPlatformOnTrack"
                    && matches!(other.action, 1..=3)
                    && dist(other.pos, self.dest) <= self.dest_radius
            });
            if !live {
                return None;
            }
            return if arrived {
                Some(8)
            } else {
                (s.action_has(ACT_FLAG_AIR) && s.vel[0] * x + s.vel[2] * z > 0.).then_some(7)
            };
        }
        // The upper HMC maze crosses the lift shaft far above the landing.
        if o.bhv_name() == "bhvHmcElevatorPlatform" && y < -self.max_dist {
            return None;
        }
        let air = s.action_has(ACT_FLAG_AIR);
        let aboard = !air && s.floor_obj == Some(o.slot) && (s.pos[1] - s.floor_y).abs() <= 5.;
        let toward = air && s.vel[0] * x + s.vel[2] * z > 0.;
        let king = self.behavior == "bhvWhompKingBoss";
        if king || self.behavior == "bhvSmallWhomp" {
            let range = |p: Point| (self.dest[0] - p[0]).hypot(self.dest[2] - p[2]);
            let remaining = range(o.pos) - self.launch_max_dist;
            if remaining > 0. {
                // A slam or mount cannot promote a platform still west of the launch zone.
                let span = (range(o.home) - self.launch_max_dist).max(1.);
                return Some(((4. * (1. - remaining / span)) as i32).clamp(0, 3));
            }
            if arrived {
                return Some(8);
            }
            let k = ((0x4000 - o.pitch_roll[0]) / 512).clamp(0, 32);
            // St has no contact history. Require an outgoing flight in the slab's
            // corridor, during the rise or its immediate chase recovery.
            let [dx, _, dz] = sub(self.dest, o.pos);
            let [mx, my, mz] = sub(s.pos, o.pos);
            if toward
                && (o.action == 6 && k >= 5 || king && o.action == 2 && o.timer < 30)
                && mx * dx + mz * dz > 0.
                && s.vel[0] * dx + s.vel[2] * dz > 0.
                && (mx * dz - mz * dx).abs() < range(o.pos) * 400.
                && my > if king { 400. } else { 200. }
                && (!king || s.level != 24 || s.vel[0] > 0. && s.pos[2] >= -400.)
            {
                return Some(7);
            }
            return Some(if aboard && o.action == 6 && k >= 5 {
                6
            } else if aboard || king && o.action == 6 && o.health == 2 && k == 0 {
                5
            } else if matches!(o.action, 3..=6) {
                4
            } else {
                3
            });
        }
        if arrived {
            return Some(8);
        }
        let track = self.behavior == "bhvPlatformOnTrack";
        let top = if track {
            o.pos[1] + 20.
        } else {
            s.floor_obj_y.unwrap_or(o.pos[1])
        };
        if toward && s.pos[1] >= top - 40. {
            return Some(7);
        }
        if !aboard {
            return Some(i32::from(if track {
                matches!(o.action, 1 | 2)
            } else {
                o.action != 0
            }));
        }
        let Some(plan) = snapshot_plan(s, o, self.dest, s.floor_y) else {
            return Some(2);
        };
        if plan.t <= 4 {
            return Some(6);
        }
        let elapsed = if track {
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
