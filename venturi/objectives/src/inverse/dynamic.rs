//! Bind geometry inversions to a restored surface. Only live contact, pitch,
//! squish or reflection can finish an attempt.
use super::{
    dyngeo::*,
    resolve::{object_address, word},
};
use obrrt_core::{
    ButtonConstraints, Eta, GamePad, Mem, Obj, ObjId, Objective, St,
    buttons::{A_BUTTON, B_BUTTON, Z_TRIG},
    dist, frames_for,
    target::{BoundDirective, Point, TargetVolume, add, dot, scale, sub},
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

// Solve the remaining ladder as a linear recurrence. Each press multiplies
// speed by 1.5 before the air update. The last landing uses full back stick.
fn pedro_stick(s: &St, fv: f32, left: u32, jump: bool) -> (i8, i8) {
    let mut base = fv;
    let mut gain = 0.;
    for k in 0..left {
        let scale = if (k % 2 == 0) == jump { 1.5 } else { 1. };
        base = scale * base + if k + 1 == left { 0.85 } else { 2.35 };
        gain = scale * gain + if k + 1 == left { 0. } else { 1.5 };
    }
    // At the Pedro spot the last landing before reflection is at fv -629.6.
    debug_assert!(left >= 2);
    let along = ((-629.6 - base) / gain).clamp(-1., 1.);
    let rel = s.yaw.wrapping_sub(s.cam_yaw) as f32 * std::f32::consts::TAU / 65536.;
    let mag = 64. * along.abs().sqrt() * along.signum();
    let raw = |v: f32| (v.round() + 6. * v.signum()) as i8;
    (raw(mag * rel.sin()), raw(-mag * rel.cos()))
}

fn pedro_seeds(s: &St, buttons: ButtonConstraints, wait: u32, frames: u32) -> Vec<Vec<GamePad>> {
    if buttons.forbid & (A_BUTTON | Z_TRIG) != 0 {
        return vec![];
    }
    let (x, y) = crate::moves::stick_dir(
        s,
        s.yaw as f32 * std::f32::consts::TAU / 65536. + std::f32::consts::PI,
    );
    let mut pads = vec![GamePad::default(); wait as usize];
    // Preserve the A edge when starting mid-ladder.
    let held = wait == 0 && s.prev_button & A_BUTTON != 0;
    let charge = frames - wait;
    let mut fv = s.forward_vel;
    for k in 0..charge.saturating_sub(1) {
        let jump = (k % 2 == 0) != held;
        let left = charge - k;
        let (sx, sy) = if wait == 0 && s.forward_vel < -16. {
            pedro_stick(s, fv, left, jump)
        } else {
            (x, y)
        };
        let along = super::solver::intended_yaw_for_stick(sx, sy, s.cam_yaw)
            .map_or(0., |(yaw, mag)| {
                crate::moves::cannon::coss(yaw.wrapping_sub(s.yaw) as i32) * mag / 32.
            });
        fv = fv * if jump { 1.5 } else { 1. } + 2.35 + 1.5 * along;
        pads.push(GamePad::new(
            Z_TRIG | if jump { A_BUTTON } else { 0 },
            sx,
            sy,
        ));
    }
    // Leave the lip without another jump, then dive into the bob.
    let yaw = s.yaw as f32 * std::f32::consts::TAU / 65536.;
    let exit = |angle, button| {
        let (x, y) = crate::moves::stick_dir(s, yaw + angle);
        GamePad::new(button, x, y)
    };
    // A slight lateral component on the final landing keeps Mario
    // on the lip. The two exit headings account for quarter-step rounding.
    [(0.16, -2.1, 1.9), (0.08, 1., 1.7)]
        .into_iter()
        .map(|(bias, angle, dive)| {
            let release = [
                exit(std::f32::consts::PI + bias, Z_TRIG | A_BUTTON),
                exit(angle, Z_TRIG),
                exit(dive, Z_TRIG | B_BUTTON),
                GamePad::new(Z_TRIG, x, y),
            ];
            pads.iter()
                .copied()
                .chain(release)
                .map(|p| buttons.apply(p))
                .collect()
        })
        .collect()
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
            // Once angular velocity saturates, zero lever can satisfy the
            // recurrence. Stay on the loaded side instead of crossing the pivot.
            let l = lever.signum() * l.abs().max(170.);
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
                && (s.pos[1] - PEDRO[1]).abs() < 200. =>
        {
            let o = actor(slot, "bhvTTCPendulum")?;
            if !(64..=140).contains(&o.timer) {
                return None;
            }
            // A restored cell may already be partway through the ladder.
            // Only resume on the Pedro spot, moving backwards. A fresh setup
            // still needs the entire run-up before the return swing.
            let resume = dist(s.pos, PEDRO) < 24. && s.forward_vel < -1.;
            if !resume && s.forward_vel.abs() >= 16. {
                return None;
            }
            let lead = if resume { 1 } else { 27 };
            let mut hit = pendulum_intercept(pendulum(o, s), 4600., lead, &opening_draw, 64)?;
            if resume {
                hit.wait = 0;
            }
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
                // A squish pocket only counts on a non-burning floor with no
                // damage: the atlas pocket at the lava sheet (y -3071) is the
                // v3 burning squish (boost + 3 wedges), never a clean cancel.
                if point.is_some() && (super::lipsquish::on_lava(s) || s.health < start.health) {
                    return Eta::Lost;
                }
                // The tilt is a setup target. The actual pocket can open a
                // little earlier, or remain open as the rider steps off.
                if let Some(p) = point
                    && s.is_squished()
                    && s.ceil_obj == Some(self.slot)
                    && s.floor_type != super::lipsquish::SURFACE_BURNING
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
        if let Goal::Pitch(_) = self.goal {
            let aim = self.target;
            return vec![(
                180,
                obrrt_core::PadPolicy::new(move |states, _| {
                    let s = states.last().unwrap();
                    if s.floor_normal[1] < 0.92 {
                        let [nx, _, nz] = s.floor_normal;
                        let (x, y) = crate::moves::stick_dir(s, (-nx).atan2(-nz));
                        return GamePad::new(0, x, y);
                    }
                    if s.hdist(aim) < 50. {
                        return GamePad::default();
                    }
                    let (x, y) = crate::moves::camera_stick(s, aim);
                    GamePad::new(0, x, y)
                }),
            )];
        }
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
        let mut plan = match self.goal {
            Goal::Ride(_) => vec![GamePad::default(); self.frames as usize],
            Goal::Launch(wait) => {
                return pedro_seeds(s, buttons, wait, self.frames);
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

pub(super) fn board(
    slot: u16,
    id: ObjId,
    target: Point,
    buttons: ButtonConstraints,
) -> obrrt_core::PadPolicy {
    let base = super::solver::climb_policy(target, buttons);
    let ledge = super::edge::ledge(target, buttons);
    obrrt_core::PadPolicy::new(move |states, pads| {
        let st = states.last().unwrap();
        let matches = |o: &&Obj| o.slot == slot && o.id == id;
        let Some(o) = st.objects().iter().find(matches) else {
            return buttons.apply(GamePad::default());
        };
        let mut aim = target;
        // Fit only the near term. Limit correction at the 206-unit snap
        // boundary where one late quarter-step can lose the landing.
        let dt = (st.hdist(target) / st.forward_vel.abs().max(20.)).clamp(1., 12.);
        if let Some(prev) = states
            .iter()
            .rev()
            .nth(1)
            .and_then(|s| s.objects().iter().find(matches))
        {
            let predicted = lead(prev, o, target, dt);
            let correction = sub(predicted, target);
            let gain = if target[1] - states[0].pos[1] > 190. {
                0.05
            } else {
                0.25
            };
            aim = add(target, scale(correction.map(|x| x.clamp(-40., 40.)), gain));
        }
        // Sliding preserves lateral control before committing to a rollout.
        // If the predicted bar is outside the eight-update drift envelope,
        // turn on the current surface until the near face becomes reachable.
        if o.bhv_name() == "bhvTTCMovingBar"
            && st.action == super::solver::DIVE_SLIDE
            && st.floor_obj.is_some()
            && st.floor_obj != Some(slot)
            && st.frame.saturating_sub(states[0].frame) < 6
        {
            let yaw = st.yaw as f32 * std::f32::consts::TAU / 65536.;
            let d = sub(aim, st.pos);
            let side = d[0] * yaw.cos() - d[2] * yaw.sin();
            if side.abs() > 90. {
                let (x, y) =
                    crate::moves::stick_dir(st, yaw + side.signum() * std::f32::consts::FRAC_PI_2);
                return buttons.apply(GamePad::new(0, x, y));
            }
        }
        if o.bhv_name() == "bhvSeesawPlatform"
            && st.action == super::solver::ROLLOUT
            && st.vel[1] > 2.
        {
            // Enter from the outside of the long edge to clear its side wall.
            let yaw = o.yaw as f32 * std::f32::consts::TAU / 65536.;
            let axis = [yaw.sin(), 0., yaw.cos()];
            let side = dot(sub(aim, o.pos), axis).signum();
            aim = add(aim, scale(axis, side * 12.));
        }
        if o.bhv_name() == "bhvTTCPendulum"
            && matches!(
                st.action,
                super::solver::DIVE_SLIDE | super::solver::ROLLOUT
            )
        {
            // Hold heading to the last two velocity steps before the pivot.
            // Brake along the arm while cancelling lateral velocity on entry.
            let rad = std::f32::consts::TAU / 65536.;
            let yaw = st.yaw as f32 * rad;
            let d = sub(aim, st.pos);
            let to_pivot = sub(o.pos, st.pos);
            let axis = o.yaw as f32 * rad;
            let gap = (to_pivot[0] * axis.sin() + to_pivot[2] * axis.cos()) * (yaw - axis).cos();
            let side = d[0] * yaw.cos() - d[2] * yaw.sin();
            let rel = if gap > 2.15 * st.forward_vel {
                0.
            } else if gap > 10. {
                let lateral = ((yaw - axis).sin() * st.forward_vel / 10.).clamp(-0.9, 0.9);
                std::f32::consts::PI + lateral.asin()
            } else {
                side.signum() * std::f32::consts::FRAC_PI_2
            };
            let (x, y) = super::stick_for_yaw_and_mag(
                st.yaw.wrapping_add((rel / rad) as i32 as i16),
                st.cam_yaw,
                32.,
            );
            let b = if st.action == super::solver::DIVE_SLIDE && st.prev_button & B_BUTTON == 0 {
                B_BUTTON
            } else {
                0
            };
            return buttons.apply(GamePad::new(b, x, y));
        }
        if o.bhv_name() == "bhvTTCPendulum" {
            return ledge.pad(states, pads);
        }
        super::edge::transfer_pad(aim, buttons, states, pads, &base)
    })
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
            slot: 93,
            id: platform.id,
            goal: Goal::Pitch(4096),
            target: [100., 0., 0.],
            frames: 8,
            weight: 1.,
        };
        let start = St {
            objects: Some(Arc::new(vec![platform.clone()])),
            ..Default::default()
        };
        let mask = ButtonConstraints::new(A_BUTTON, 0).unwrap();
        let plans = task.gen0_seeds_with_buttons(&start, mask);
        assert!(plans[0][0].stick_x > 0 && plans.iter().flatten().all(|p| p.button == 0));
        let mut s = start.clone();
        platform.pitch_roll[0] = 4096;
        s.objects = Some(Arc::new(vec![platform]));
        assert!(matches!(
            task.eta(&s, &start, &mut Mem::default()),
            Eta::Frames(_)
        ));
        s.floor_obj = Some(93);
        assert!(matches!(
            task.eta(&s, &start, &mut Mem::default()),
            Eta::Done
        ));
        task.goal = Goal::Launch(1);
        assert!(task.gen0_seeds_with_buttons(&start, mask).is_empty());
    }

    /// A PyramidTilt pocket squish over the burning sheet is a loss, a
    /// squish on a non-burning floor with full health is the success.
    #[test]
    fn pyramid_pocket_rejects_lava_squish() {
        let mut pyr = obj("bhvBitfsTiltingInvertedPyramid", 84, [-1945., -3225., -715.], 0, 0);
        pyr.pyramid_normal = [0.0, 0.83, 0.19];
        let task = Dynamic {
            slot: 84,
            id: pyr.id,
            goal: Goal::Tilt(TiltTarget([0.0, 0.19]), Some([-1945., -3071., -356.])),
            target: [-1945., -3071., -356.],
            frames: 1,
            weight: 1.,
        };
        let start = St {
            level: 19,
            area: 1,
            health: 0x880,
            pos: [-1945., -3000., -500.],
            objects: Some(Arc::new(vec![pyr])),
            ..Default::default()
        };
        let mut sq = start.clone();
        sq.pos = [-1945., -3071., -356.];
        sq.action = obrrt_core::ACT_SQUISHED;
        sq.squish_timer = 0xff;
        sq.ceil_obj = Some(84);
        sq.floor_y = -3071.;
        sq.ceil_y = -2984.3;
        sq.floor_type = super::super::lipsquish::SURFACE_BURNING;
        assert_eq!(task.eta(&sq, &start, &mut Mem::default()), Eta::Lost);
        sq.floor_type = 0;
        sq.floor_obj = Some(85);
        assert!(sq.is_squished());
        assert_eq!(task.eta(&sq, &start, &mut Mem::default()), Eta::Done);
        sq.health = 0x780;
        assert_eq!(task.eta(&sq, &start, &mut Mem::default()), Eta::Lost);
    }
}
