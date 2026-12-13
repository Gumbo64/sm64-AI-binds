//! Bind geometry inversions to a restored surface. Only live contact, pitch,
//! squish or reflection can finish an attempt.
use super::{
    dyngeo::*,
    resolve::{object_address, word},
};
use obrrt_core::{
    ButtonConstraints, Eta, GamePad, Mem, Obj, ObjId, Objective, St,
    buttons::{A_BUTTON, Z_TRIG},
    dist, frames_for,
    target::{BoundDirective, Point, TargetVolume, add},
};

const PEDRO: Point = [505., -4407., -721.];
#[derive(Clone, Copy, Debug)]
enum Goal {
    Tilt(TiltTarget, Option<Point>),
    Pitch(i32),
    Launch(u32),
    Ride(f32),
}
struct Dynamic {
    slot: u16,
    id: ObjId,
    goal: Goal,
    target: Point,
    frames: u32,
    weight: f64,
}

fn pendulum(o: &Obj, s: &St) -> TtcPendulum {
    let accel = (o.value.abs() % 100) as f32;
    TtcPendulum::from_obj_fields(
        o.pitch_roll[1],
        accel,
        o.value.abs() / 100 % 100,
        (o.value / 10000) as f32 * accel,
        s.ttc_speed,
    )
}

pub(super) fn bind(s: &St, mem: &[u8], b: &BoundDirective) -> Option<Box<dyn Objective>> {
    let actor = |slot, name: &str| {
        s.objects()
            .iter()
            .find(|o: &&Obj| o.slot == slot && o.bhv_name() == name && dist(s.pos, o.pos) < 1500.)
    };
    let (o, goal, target, frames) = match b.target {
        TargetVolume::PyramidTilt {
            slot,
            nx,
            nz,
            squish,
        } => {
            let o = actor(slot, "bhvBitfsTiltingInvertedPyramid")?;
            let p = TiltingPyramid {
                normal: o.pyramid_normal,
                mario_on: o.pyramid_mario_on_platform != 0,
            };
            let t = TiltTarget([nx, nz]);
            // Validate the requested pocket against integer collision faces
            // before committing a stationary-rider approach.
            if let Some([x, y, z]) = squish {
                let ny = (1. - nx * nx - nz * nz).sqrt();
                if !squishes([nx, ny, nz], o.pos, x, z, y) {
                    return None;
                }
            }
            let plan = solve_tilt(p, t, 46.)?;
            let target = if let Some(point) = squish.filter(|_| t.met(p.normal)) {
                point
            } else {
                add(o.pos, plan.stand_offset)
            };
            (o, Goal::Tilt(t, squish), target, plan.frames)
        }
        TargetVolume::SeesawPitch { slot, pitch } => {
            let o = actor(slot, "bhvSeesawPlatform")?;
            let addr = object_address(o);
            let plank = Seesaw {
                pitch: o.pitch_roll[0],
                vel: f32::from_bits(word(mem, addr + 0xf4)?),
            };
            let lever = if pitch >= plank.pitch { 480. } else { -480. };
            let frames = seesaw_min_frames(plank, pitch, lever, 180)?;
            let l = seesaw_lever_for_pitch(plank, pitch, frames, 480.)?;
            let yaw = word(mem, addr + obrrt_core::layout::OBJ_oMoveAngleYaw)? as i16 as f32
                * std::f32::consts::TAU
                / 65536.;
            let target = add(o.pos, [l * yaw.sin(), 179., l * yaw.cos()]);
            (o, Goal::Pitch(pitch), target, frames)
        }
        TargetVolume::ElevatorRide { slot } if s.floor_obj == Some(slot) => {
            let o = actor(slot, "bhvActivatedBackAndForthPlatform")?;
            let super::Translation::Activated(lift) =
                super::resolve::platform_translation(mem, o, s.ttc_speed)?
            else {
                return None;
            };
            let frames = lift.frames_until(|_| true, |p| p.offset >= p.max_offset, 420)?;
            let top = o.home[1] + lift.max_offset;
            (o, Goal::Ride(top), [o.pos[0], top, o.pos[2]], frames)
        }
        TargetVolume::PedroLaunch { slot }
            if s.level == 14
                && s.ttc_speed == TTC_SPEED_RANDOM
                && s.hdist(PEDRO) < 120.
                && s.forward_vel.abs() < 16. =>
        {
            let o = actor(slot, "bhvTTCPendulum")?;
            if !(64..=140).contains(&o.timer) {
                return None;
            }
            let hit = pendulum_intercept(pendulum(o, s), 4600., 27, &opening_draw, 64)?;
            (o, Goal::Launch(hit.wait), PEDRO, hit.event_frame)
        }
        _ => return None,
    };
    Some(Box::new(Dynamic {
        slot: o.slot,
        id: o.id,
        goal,
        target,
        frames,
        weight: b.weight,
    }))
}

impl Objective for Dynamic {
    fn kind(&self) -> &'static str {
        "Inverse::DynGeo"
    }
    fn key(&self) -> String {
        format!("{}:{}:{:?}", self.kind(), self.slot, self.goal)
    }
    fn obj_weight(&self, _: &St) -> f64 {
        self.weight
    }
    fn needs_objects(&self) -> bool {
        true
    }
    fn base_criteria(&self, s: &St) -> bool {
        matches!(self.eta(s, s, &mut Mem::default()), Eta::Frames(_))
    }
    fn steer_target(&self, _: &St) -> Option<Point> {
        Some(self.target)
    }
    fn eta(&self, s: &St, start: &St, mem: &mut Mem) -> Eta {
        let Some(o) = s
            .objects()
            .iter()
            .find(|o| o.slot == self.slot && o.id == self.id)
        else {
            return Eta::Lost;
        };
        if s.zone() != start.zone() {
            return Eta::Lost;
        }
        let approach = frames_for(s.hdist(self.target));
        match self.goal {
            Goal::Tilt(t, point) => {
                // The tilt is a setup target. The actual pocket can open a
                // little earlier, or remain open as the rider steps off.
                if let Some(p) = point
                    && s.is_squished()
                    && s.ceil_obj == Some(self.slot)
                    && (0.0..=SQUISH_MAX_GAP).contains(&s.ceil_gap())
                    && s.hdist(p) < 80.
                {
                    return Eta::Done;
                }
                if t.met(o.pyramid_normal) {
                    return point.map_or(Eta::Done, |p| Eta::Frames(1. + frames_for(s.hdist(p))));
                }
                Eta::Frames(approach + f64::from(tilt_lower_bound(o.pyramid_normal, t)))
            }
            Goal::Pitch(target) => {
                let initial = start
                    .objects()
                    .iter()
                    .find(|q| q.slot == self.slot)
                    .map_or(0, |q| q.pitch_roll[0]);
                let current = o.pitch_roll[0];
                if (target >= initial && current >= target || target < initial && current <= target)
                    && s.floor_obj == Some(self.slot)
                {
                    Eta::Done
                } else {
                    Eta::Frames(approach + f64::from(target.abs_diff(current)) / 50.)
                }
            }
            Goal::Ride(top) => {
                if s.floor_obj != Some(self.slot) || s.action_has(obrrt_core::layout::ACT_FLAG_AIR)
                {
                    Eta::Lost
                } else if o.pos[1] >= top {
                    Eta::Done
                } else {
                    Eta::Frames(
                        self.frames
                            .saturating_sub(s.frame.saturating_sub(start.frame))
                            .max(1) as f64,
                    )
                }
            }
            Goal::Launch(_) => {
                // On the reference, the wall contact at roll 4573 precedes
                // BACKWARD_AIR_KB by three frames. Re-evaluate the phase
                // after each actual redraw instead of timing out at d2 = 0.
                let bob = pendulum(o, s);
                if bob.reflect_ready(4600.) {
                    if mem.flags == 0 {
                        mem.flags = 1;
                        mem.f[0] = f64::from(s.frame);
                    }
                    if s.action == 0x0102_08B0 && s.forward_vel > 400. {
                        return Eta::Done;
                    }
                    let left = 4. - (f64::from(s.frame) - mem.f[0]);
                    return if left > 0. {
                        Eta::Frames(left)
                    } else {
                        Eta::Lost
                    };
                }
                if mem.flags != 0 {
                    return Eta::Lost;
                }
                let Some(hit) = pendulum_intercept(bob, 4600., 0, &opening_draw, 64) else {
                    return Eta::Lost;
                };
                Eta::Frames(f64::from(hit.event_frame + 3) + approach)
            }
        }
    }
    fn gen0_policies(&self, _: &St) -> Vec<(usize, obrrt_core::PadPolicy)> {
        let Goal::Tilt(t, point) = self.goal else {
            return vec![];
        };
        let slot = self.slot;
        let id = self.id;
        vec![(
            100,
            obrrt_core::PadPolicy::new(move |states, _| {
                let s = states.last().unwrap();
                let Some(o) = s.objects().iter().find(|o| o.slot == slot && o.id == id) else {
                    return GamePad::default();
                };
                let normal = o.pyramid_normal;
                let aim = if let Some(p) = point.filter(|_| t.met(normal)) {
                    p
                } else {
                    // Recompute the world position of the chosen local lever as
                    // the moving top carries Mario toward the edge.
                    let local = t.0.map(|v| if v == 0. { 0. } else { v.signum() * 250. });
                    add(o.pos, pyramid_top_offset(normal, local))
                };
                if s.hdist(aim) < 12. {
                    return GamePad::default();
                }
                let (x, y) = crate::moves::camera_stick(s, aim);
                GamePad::new(0, x, y)
            }),
        )]
    }
    fn gen0_seeds(&self, s: &St) -> Vec<Vec<GamePad>> {
        self.gen0_seeds_with_buttons(s, Default::default())
    }
    fn gen0_seeds_with_buttons(&self, s: &St, buttons: ButtonConstraints) -> Vec<Vec<GamePad>> {
        let mut plan =
            match self.goal {
                Goal::Ride(_) => vec![GamePad::default(); self.frames as usize],
                Goal::Launch(wait) => {
                    if buttons.forbid & (A_BUTTON | Z_TRIG) != 0 {
                        return vec![];
                    }
                    let (x, y) = crate::moves::stick_dir(
                        s,
                        s.yaw as f32 * std::f32::consts::TAU / 65536. + std::f32::consts::PI,
                    );
                    let mut pads = vec![GamePad::default(); wait as usize];
                    pads.extend((0..27).map(|k| {
                        GamePad::new(Z_TRIG | if k % 2 == 0 { A_BUTTON } else { 0 }, x, y)
                    }));
                    // Release Z and steer through the reflection, allowing
                    // the game to resolve the collision and knockback.
                    pads.extend([GamePad::new(0, x, y); 3]);
                    pads
                }
                _ => {
                    let (x, y) = crate::moves::camera_stick(s, self.target);
                    let n = (s.hdist(self.target) / 24.).ceil().clamp(1., 60.) as usize;
                    let mut pads = vec![GamePad::new(0, x, y); n];
                    pads.resize(n + self.frames as usize, GamePad::default());
                    pads
                }
            };
        for p in &mut plan {
            *p = buttons.apply(*p)
        }
        vec![plan]
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::extra::tech::testkit::obj;
    use std::sync::Arc;

    #[test]
    fn no_a_seesaw_requires_contact_and_rejects_jump_launch() {
        let mut platform = obj("bhvSeesawPlatform", 93, [0.; 3], 1, 1);
        let mut task = Dynamic {
            slot: 93, id: platform.id, goal: Goal::Pitch(4096),
            target: [100., 0., 0.], frames: 8, weight: 1.,
        };
        let start = St { objects: Some(Arc::new(vec![platform.clone()])), ..Default::default() };
        let mask = ButtonConstraints::new(A_BUTTON, 0).unwrap();
        let plans = task.gen0_seeds_with_buttons(&start, mask);
        assert!(plans[0][0].stick_x > 0 && plans.iter().flatten().all(|p| p.button == 0));
        let mut s = start.clone();
        platform.pitch_roll[0] = 4096;
        s.objects = Some(Arc::new(vec![platform]));
        assert!(matches!(task.eta(&s, &start, &mut Mem::default()), Eta::Frames(_)));
        s.floor_obj = Some(93);
        assert!(matches!(task.eta(&s, &start, &mut Mem::default()), Eta::Done));
        task.goal = Goal::Launch(1);
        assert!(task.gen0_seeds_with_buttons(&start, mask).is_empty());
    }
}
