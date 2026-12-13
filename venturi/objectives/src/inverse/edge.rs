//! Build dive speed along the side of a short runway, then use a narrow
//! intermediate floor as a second takeoff. All directions are world-relative.
use super::{solver, stick_for_yaw_and_mag};
use obrrt_core::{
    ButtonConstraints, GamePad, PadPolicy, St,
    buttons::{B_BUTTON, START_BUTTON},
    geo,
    layout::ACT_IDLE,
    target::{Point, add, dot, scale, sub},
};
use solver::{DIVE_SLIDE, FREEFALL, ROLLOUT};
// The game still polls while paused. Release B there, dismiss the
// pause menu once open, then roll on the first live slide update.
pub(super) fn buffered_roll(s: &St) -> u16 {
    match (s.play_mode, s.menu_mode, s.prev_button) {
        (2, _, _) => crate::extra::tech::pausebuf::resume_button(s),
        (0, _, prev) if prev & B_BUTTON == 0 => B_BUTTON,
        _ => 0,
    }
}

/// Additional 0xA rollout. Preserve the ordinary climb steering and
/// button decisions, including their relative priority among gen-0 plans.
pub(super) fn buffered_climb(target: Point, buttons: ButtonConstraints) -> Option<PadPolicy> {
    if (buttons.forbid | buttons.hold) & (B_BUTTON | START_BUTTON) != 0 {
        return None;
    }
    let base = solver::climb_policy(target, buttons);
    let overlay = crate::extra::tech::pausebuf::wrap_b_dive_recover(obrrt_core::PadOverlay::new(
        move |t, p, _| base.pad(t, p),
    ));
    Some(PadPolicy::new(move |t, p| {
        buttons.apply(overlay.pad(t, p, GamePad::new(0, 0, 0)))
    }))
}

const LAND_STOP: u32 = 0x0c00_0232;
const DECELERATING: u32 = 0x0400_044a;
const RAD: f32 = std::f32::consts::TAU / 65536.;

#[derive(Clone, Copy)]
pub(super) struct EdgeRun {
    rear: Point,
    forward: Point,
    inward: Point,
    lip: Point,
}

impl EdgeRun {
    pub(super) fn detect(s: &St, target: Point, floors: &[geo::Tri]) -> Option<Self> {
        if s.action != ACT_IDLE
            || s.holding
            || target[1] - s.pos[1] < 160.
            || s.hdist(target) > 1200.
        {
            return None;
        }
        let delta = sub(target, s.pos);
        let along = if delta[0].abs() > delta[2].abs() {
            0
        } else {
            2
        };
        let side = 2 - along;
        if delta[along].abs() < 100. || delta[side].abs() > 0.4 * delta[along].abs() {
            return None;
        }
        let mut forward = [0.; 3];
        forward[along] = delta[along].signum();
        let mut inward = [0.; 3];
        inward[side] = if delta[side] > 0. { -1. } else { 1. };
        // Only use a real outside corner, never the internal diagonal of a quad.
        let rear = floors
            .iter()
            .filter(|t| t.n[1] > 0.99)
            .flat_map(|t| t.v)
            .filter(|&p| {
                let d = sub(s.pos, p);
                (d[1]).abs() < 1.
                    && (30. ..=200.).contains(&dot(d, forward))
                    && (30. ..=150.).contains(&dot(d, inward))
            })
            .min_by(|a, b| s.hdist(*a).total_cmp(&s.hdist(*b)))?;
        let supported = |u, v| {
            let p = add(rear, add(scale(forward, u), scale(inward, v)));
            geo::floor_below(floors, p[0], p[2], rear[1] + 1.).is_some_and(|y| y >= rear[1] - 1.)
        };
        if !supported(5., 5.) || supported(-5., 5.) || supported(5., -5.) {
            return None;
        }
        // Nearest edge of a raised step. Dynamic collision may still be unloaded
        // at spawn, so also resolve the stock wooden signpost's local top face.
        let reachable = |p: Point| {
            let d = sub(p, rear);
            (100. ..=150.).contains(&d[1])
                && (220. ..=380.).contains(&dot(d, forward))
                && (15. ..=65.).contains(&dot(d, inward))
        };
        let lips = floors.iter().filter(|t| t.n[1] > 0.99).flat_map(|t| t.v);
        let signs = s
            .objects()
            .iter()
            .filter(|o| o.bhv_name() == "bhvMessagePanel" && o.yaw as u16 & 0x3fff == 0)
            .map(|o| {
                let a = o.yaw as f32 * RAD;
                let right = [a.cos(), 0., -a.sin()];
                let front = [a.sin(), 0., a.cos()];
                let extent = |axis, lo, hi| {
                    if dot(inward, axis) > 0.5 {
                        lo
                    } else if dot(inward, axis) < -0.5 {
                        hi
                    } else {
                        0.
                    }
                };
                add(
                    add(o.pos, [0., 126., 0.]),
                    add(
                        scale(right, extent(right, -44., 45.)),
                        scale(front, extent(front, -12., 20.)),
                    ),
                )
            });
        let lip = lips
            .chain(signs)
            .filter(|&p| reachable(p))
            .min_by(|a, b| s.hdist(*a).total_cmp(&s.hdist(*b)))?;
        Some(Self {
            rear,
            forward,
            inward,
            lip,
        })
    }

    pub(super) fn policy(self, target: Point, buttons: ButtonConstraints) -> Option<PadPolicy> {
        if (buttons.forbid | buttons.hold) & (B_BUTTON | START_BUTTON) != 0 {
            return None;
        }
        let base = solver::climb_policy(target, buttons);
        let corner = add(self.rear, add(self.inward, scale(self.forward, 2.)));
        Some(PadPolicy::new(move |states, pads| {
            let s = states.last().unwrap();
            let pad = |b, (x, y)| buttons.apply(GamePad::new(b, x, y));
            let steer = |b, lateral: f32| {
                let dir = add(
                    scale(self.inward, lateral),
                    scale(self.forward, (1. - lateral * lateral).max(0.).sqrt()),
                );
                pad(b, crate::moves::stick_dir(s, dir[0].atan2(dir[2])))
            };
            if s.play_mode == 2 {
                return steer(buffered_roll(s), 0.);
            }
            if !states.iter().any(|s| s.action == FREEFALL) {
                if states[1..].iter().any(|s| s.action == ACT_IDLE) {
                    // Avoid the automatic climb-down below speed 10. Aim just across
                    // the integer collision boundary with a shallow, outward heading.
                    let d = sub(self.rear, s.pos);
                    let side = if s.forward_vel < 9. {
                        0.
                    } else {
                        (dot(d, self.inward) - 1.).min(-0.25)
                    };
                    let dir = add(
                        scale(self.inward, side),
                        scale(self.forward, (dot(d, self.forward) + 41.).max(5.)),
                    );
                    let (x, y, _) =
                        solver::exact_stick_for_yaw(solver::angle(dir[0], dir[2]), s.cam_yaw, 30.);
                    return pad(0, (x, y));
                }
                let d = sub(corner, s.pos);
                if pads.is_empty() {
                    // Initial walking speed caps at 8. Leave room to coast to rest.
                    return pad(
                        0,
                        stick_for_yaw_and_mag(
                            solver::angle(d[0], d[2]),
                            s.cam_yaw,
                            (s.hdist(corner) / 18.5).min(8.),
                        ),
                    );
                }
                let v = s.forward_vel;
                if s.action == DECELERATING || s.hdist(corner) < v * (v + 1.) * 0.5 {
                    return pad(0, (0, 0));
                }
                return pad(0, crate::moves::camera_stick(s, corner));
            }
            if states
                .iter()
                .any(|s| s.action == LAND_STOP && (s.pos[1] - self.lip[1]).abs() < 1.)
            {
                match s.action {
                    LAND_STOP => return steer(0, -0.12),
                    FREEFALL if s.play_mode == 0 => return steer(B_BUTTON | START_BUTTON, 0.795),
                    DIVE_SLIDE => {
                        return steer(buffered_roll(s), 0.);
                    }
                    _ => return base.pad(states, pads),
                }
            }
            match s.action {
                FREEFALL if s.forward_vel < 16. => {
                    // Cancel outward drift, leaving a small inward velocity so that
                    // the dive lands but the following slide can drop off again.
                    let facing = [(s.yaw as f32 * RAD).sin(), 0., (s.yaw as f32 * RAD).cos()];
                    let lateral = (0.9 - dot(facing, self.inward) * (s.forward_vel + 15.)) / 10.;
                    steer(B_BUTTON, lateral.clamp(0., 1.))
                }
                FREEFALL => steer(B_BUTTON, 1.),
                DIVE_SLIDE if s.forward_vel < 32. => steer(0, -1.),
                DIVE_SLIDE if s.prev_button & B_BUTTON != 0 => steer(0, 1.),
                DIVE_SLIDE | ROLLOUT => {
                    // The rollout starts at +30. Aim for the outer half-unit of
                    // the lip when high enough to step up, preserving forward speed.
                    let gap = dot(sub(self.lip, s.pos), self.inward);
                    let lateral = if gap > 10. {
                        0.82
                    } else {
                        let yaw = s.yaw as f32 * RAD;
                        let carry = dot([yaw.sin(), 0., yaw.cos()], self.inward) * s.forward_vel;
                        ((gap - 0.4 - carry) / 10.).clamp(-1., 1.)
                    };
                    steer(if s.action == DIVE_SLIDE { B_BUTTON } else { 0 }, lateral)
                }
                _ => base.pad(states, pads),
            }
        }))
    }
}

/// Walk off a side edge parallel to the desired step. An air dive can
/// recapture the floor in one quarter-step if sideways drift beats the
/// outward component of the boosted velocity.
pub(super) fn step_policy(
    s: &St,
    target: Point,
    floors: &[geo::Tri],
    buttons: ButtonConstraints,
) -> Option<PadPolicy> {
    let d = sub(target, s.pos);
    let setup =
        matches!(s.action, solver::WALKING | ACT_IDLE) && s.forward_vel <= 0. && d[1] > 190.;
    if !(setup || matches!(s.action, LAND_STOP | FREEFALL))
        || s.holding
        || !(100. ..=230.).contains(&d[1])
        || !(200. ..=550.).contains(&s.hdist(target))
        || (buttons.forbid | buttons.hold) & (B_BUTTON | START_BUTTON) != 0
    {
        return None;
    }
    let along = if d[0].abs() > d[2].abs() { 0 } else { 2 };
    let side = 2 - along;
    let mut forward = [0.; 3];
    forward[along] = d[along].signum();
    let mut outward = [0.; 3];
    outward[side] = -d[side].signum();
    let edge = floors
        .iter()
        .filter(|t| t.n[1] > 0.99)
        .flat_map(|t| t.v)
        .filter_map(|v| {
            let delta = sub(v, s.pos);
            let gap = dot(delta, outward);
            (delta[1].abs() < 1.
                && (-1.5..=25.).contains(&gap)
                && (20. ..=250.).contains(&dot(delta, forward)))
            .then_some(v)
        })
        .min_by(|a, b| s.hdist(*a).total_cmp(&s.hdist(*b)))?;
    let outside = add(add(edge, scale(forward, -5.)), scale(outward, 5.));
    if geo::floor_below(floors, outside[0], outside[2], edge[1] + 1.)
        .is_some_and(|y| y >= edge[1] - 1.)
    {
        return None;
    }
    let base = solver::climb_policy(target, buttons);
    Some(PadPolicy::new(move |states, pads| {
        let st = states.last().unwrap();
        let steer = |b, side: f32| {
            let dir = add(forward, scale(outward, side));
            let (x, y) = crate::moves::stick_dir(st, dir[0].atan2(dir[2]));
            buttons.apply(GamePad::new(b, x, y))
        };
        if st.play_mode == 2 {
            return steer(buffered_roll(st), 0.);
        }
        // A high step near the limit of the floor snap requires a full
        // speed rollout. Stay within the sub-unit truncation strip until
        // the final dive. Release B while paused to save the last slide.
        if d[1] > 190. && states[0].action != LAND_STOP {
            if st.action == solver::WALKING && st.forward_vel <= 0. {
                return buttons.apply(GamePad::new(0, 0, 0));
            }
            if st.action == ACT_IDLE {
                let gap = dot(sub(edge, st.pos), outward) + 1.;
                let dir = add(forward, scale(outward, (gap / 5.).max(0.017)));
                let rel = dir[0].atan2(dir[2]) - st.cam_yaw as f32 * RAD;
                let raw = |v: f32| {
                    let n = (if gap > 0.09 { 96. } else { 120. } * v).round() as i8;
                    n + 6 * n.signum()
                };
                let (x, y) = (raw(rel.sin()), raw(-rel.cos()));
                return buttons.apply(GamePad::new(B_BUTTON | START_BUTTON, x, y));
            }
            match st.action {
                FREEFALL => {
                    let yaw = st.yaw as f32 * RAD;
                    let drift =
                        dot([yaw.sin(), 0., yaw.cos()], outward) * (st.forward_vel + 15.).min(48.);
                    let button = if st.forward_vel >= 33. {
                        B_BUTTON | START_BUTTON
                    } else {
                        B_BUTTON
                    };
                    if drift > 0.43 && st.forward_vel < 10. {
                        return steer(button, -0.08);
                    }
                    let lateral = dot([yaw.sin(), 0., yaw.cos()], outward) - (drift + 0.32) / 10.;
                    if lateral > -0.05 {
                        return steer(button, -0.065);
                    }
                    let dir = add(forward, scale(outward, lateral));
                    let (x, y, _) =
                        solver::exact_stick_for_yaw(solver::angle(dir[0], dir[2]), st.cam_yaw, 30.);
                    return buttons.apply(GamePad::new(button, x, y));
                }
                DIVE_SLIDE if st.forward_vel < 30. => return steer(0, 0.21),
                DIVE_SLIDE if st.forward_vel < 47. => {
                    // Reduce forward slide acceleration to leave a quarter-step for the last dive.
                    let dir = add(
                        forward,
                        scale(
                            outward,
                            if states[0].action == FREEFALL {
                                0.85
                            } else {
                                0.70
                            },
                        ),
                    );
                    let (x, y) =
                        stick_for_yaw_and_mag(solver::angle(dir[0], dir[2]), st.cam_yaw, 4.8);
                    return buttons.apply(GamePad::new(0, x, y));
                }
                DIVE_SLIDE => return steer(buffered_roll(st), 0.),
                // Ease off before the apex to avoid hitting the wall below the snap window.
                ROLLOUT if st.vel[1] <= 6. => {
                    let (x, y) = stick_for_yaw_and_mag(
                        solver::angle(forward[0], forward[2]),
                        st.cam_yaw,
                        3.,
                    );
                    return buttons.apply(GamePad::new(0, x, y));
                }
                ROLLOUT => return steer(0, -0.065),
                _ => return base.pad(states, pads),
            }
        }
        // A recessed landing needs a turn. Let the slide rotate until
        // one step from the edge and brake laterally during the rollout.
        if dot(d, outward) < -80. {
            if st.action == ROLLOUT {
                let dir = add(scale(forward, -0.55), scale(outward, -1.));
                let (x, y) = crate::moves::stick_dir(st, dir[0].atan2(dir[2]));
                return buttons.apply(GamePad::new(0, x, y));
            }
            match st.action {
                LAND_STOP | solver::WALKING => {
                    let gap = dot(sub(edge, st.pos), outward) + 1.;
                    return steer(0, (gap / st.forward_vel.max(10.)).clamp(0.08, 0.19));
                }
                FREEFALL => return steer(B_BUTTON, -3.),
                DIVE_SLIDE
                    if st.prev_button & B_BUTTON != 0
                        || dot(sub(edge, st.pos), forward) > st.forward_vel =>
                {
                    return steer(0, -3.);
                }
                DIVE_SLIDE => return steer(B_BUTTON, -3.),

                _ => return base.pad(states, pads),
            }
        }
        // Enough runway to release B on the slide without pausing.
        if states[0].forward_vel > 20.
            && dot(sub(edge, states[0].pos), forward) >= states[0].forward_vel * 2.
        {
            match st.action {
                LAND_STOP => return steer(0, 0.075),
                FREEFALL => return steer(B_BUTTON, -0.45),
                DIVE_SLIDE if st.prev_button & B_BUTTON != 0 => return steer(0, 0.),
                DIVE_SLIDE => return steer(B_BUTTON, 0.15),
                ROLLOUT => return steer(0, 0.15),
                _ => {}
            }
        }
        // A short runway requires a fresh start. Pass outside the wall
        // radius and turn back in near the apex.
        if st.action == FREEFALL {
            return steer(B_BUTTON | START_BUTTON, -3.);
        }
        if st.action == DIVE_SLIDE {
            return steer(buffered_roll(st), 0.);
        }
        if st.action == ROLLOUT {
            let left = dot(sub(target, st.pos), forward) - 50.;
            let err = dot(sub(st.pos, edge), outward);
            return steer(
                0,
                if left < 65. {
                    -2.
                } else if err < 4. {
                    0.
                } else {
                    -0.45
                },
            );
        }
        if states.iter().any(|st| st.action == FREEFALL) {
            return base.pad(states, pads);
        }
        if st.action == LAND_STOP && dot(sub(edge, st.pos), forward) < states[0].forward_vel * 2. {
            return buttons.apply(GamePad::new(0, 0, 0));
        }
        let run = dot(sub(edge, st.pos), forward);
        let gap = dot(sub(edge, st.pos), outward) + 1.;
        let side = if st.forward_vel < 9. && st.action != LAND_STOP && gap < 6. {
            0.
        } else {
            (gap / (run - 35.).max(5.)).clamp(0.12, 0.235)
        };
        steer(0, side)
    }))
}
/// Keep uphill momentum on an inclined face. Neutral cancels the slow
/// walking phase on ordinary steep ground. On slippery ramps a side edge
/// allows repeated freefall dives, each adding up to 15 forward speed.
pub(super) fn uphill(
    s: &St,
    target: Point,
    floors: &[geo::Tri],
    buttons: ButtonConstraints,
) -> Option<PadPolicy> {
    let [nx, ny, nz] = s.floor_normal;
    if !(0.05..0.95).contains(&ny)
        || s.holding
        || target[1] <= s.pos[1] + 80.
        || s.action != LAND_STOP
    {
        return None;
    }
    let forward = scale([-nx, 0., -nz], 1. / nx.hypot(nz));
    if dot(sub(target, s.pos), forward) < 50. {
        return None;
    }
    let mut side = [forward[2], 0., -forward[0]];
    let outside = |dir| {
        let p = add(s.pos, scale(dir, 32.));
        geo::floor_below(floors, p[0], p[2], p[1] + 5.).is_none_or(|y| y < p[1] - 100.)
    };
    if !outside(side) {
        side = scale(side, -1.);
    }
    let use_edge = outside(side) && s.floor_type == 0x2e;
    // Project the remaining coast onto the uphill axis. Start the
    // sidestep before speed decays into the climb-down range.
    let margin = floors
        .iter()
        .filter(|t| dot(t.n, s.floor_normal) > 0.999)
        .flat_map(|t| t.v)
        .map(|v| dot(sub(v, s.pos), side))
        .filter(|d| (-1. ..32.).contains(d))
        .min_by(f32::total_cmp)
        .unwrap_or(0.);
    let boundary = add(s.pos, scale(side, margin));
    Some(PadPolicy::new(move |states, _| {
        let st = states.last().unwrap();
        if !use_edge && st.action == solver::WALKING && st.forward_vel <= 8. {
            return buttons.apply(GamePad::new(0, 0, 0));
        }
        let (button, lateral) = if use_edge {
            match st.action {
                FREEFALL if st.forward_vel < 40. => {
                    let yaw = st.yaw as f32 * RAD;
                    let vx =
                        dot([yaw.sin(), 0., yaw.cos()], side) * (st.forward_vel + 15.).min(48.);
                    (B_BUTTON, -((vx + 0.28) / 10. + 0.045))
                }
                FREEFALL => (0, -0.25),
                DIVE_SLIDE => (0, 0.65),
                solver::WALKING | LAND_STOP
                    if margin > 3. && !states.iter().any(|s| s.action == FREEFALL) =>
                {
                    let gap = dot(sub(boundary, st.pos), side) + 1.;
                    let coast = st.forward_vel * st.forward_vel * ny / 7.;
                    let aim = if gap < 0.8 {
                        if st.forward_vel < 15. { 0.04 } else { 0. }
                    } else {
                        (gap / (coast - 65.).max(6.)).clamp(0.02, 0.16)
                    };
                    let dir = add(forward, scale(side, aim));
                    let (x, y, _) =
                        solver::exact_stick_for_yaw(solver::angle(dir[0], dir[2]), st.cam_yaw, 31.);
                    return buttons.apply(GamePad::new(0, x, y));
                }
                solver::WALKING if st.forward_vel < 15. => (0, 0.075),
                _ => (0, 0.),
            }
        } else {
            (0, 0.)
        };
        let dir = add(forward, scale(side, lateral));
        let (x, y) = crate::moves::stick_dir(st, dir[0].atan2(dir[2]));
        buttons.apply(GamePad::new(button, x, y))
    }))
}

/// For small pads the near edge must arrive at the rollout apex. Solve
/// for side drift and reduce forward speed when the slide would overshoot.
pub(super) fn transfer(target: Point, buttons: ButtonConstraints) -> PadPolicy {
    let base = solver::climb_policy(target, buttons);
    PadPolicy::new(move |states, pads| transfer_pad(target, buttons, states, pads, &base))
}

pub(super) fn transfer_pad(
    target: Point,
    buttons: ButtonConstraints,
    states: &[St],
    pads: &[GamePad],
    base: &PadPolicy,
) -> GamePad {
    let s = states.last().unwrap();
    let dir = |b, yaw: f32| {
        let (x, y) = crate::moves::stick_dir(s, yaw);
        buttons.apply(GamePad::new(b, x, y))
    };
    let yaw = s.yaw as f32 * RAD;
    if s.action == solver::WALKING
        && s.forward_vel >= 29.
        && s.hdist(target) < 1050.
        && s.prev_button & B_BUTTON == 0
    {
        if s.floor_obj.is_some() && s.floor_normal[1] < 0.95 {
            // Drive the first dive quarter-step uphill to recapture the rising floor.
            let [nx, _, nz] = s.floor_normal;
            return dir(B_BUTTON, (-nx).atan2(-nz));
        }
        return dir(B_BUTTON, yaw);
    }
    if matches!(s.action, ROLLOUT | DIVE_SLIDE) {
        let (si, co) = yaw.sin_cos();
        let [x, _, z] = sub(target, s.pos);
        let t = if s.action == DIVE_SLIDE {
            8.
        } else {
            ((s.vel[1] + 2.) / 4.).max(1.)
        };
        let side = ((x * co - z * si) / (10. * t)).clamp(-0.95, 0.95);
        let along = x * si + z * co;
        let b = if s.action == DIVE_SLIDE && s.prev_button & B_BUTTON == 0 {
            B_BUTTON
        } else {
            0
        };
        let start = states
            .iter()
            .rev()
            .find(|q| q.action == DIVE_SLIDE)
            .unwrap_or(s);
        let reach = start.hdist(target);
        if reach > 650. {
            // Preserve speed for transfers lasting a full rollout. Spread
            // the lateral correction over the remaining flight.
            let lateral =
                ((x * co - z * si) / along.max(50.) * s.forward_vel / 10.).clamp(-0.25, 0.25);
            let (x, y) =
                stick_for_yaw_and_mag(s.yaw.wrapping_add((lateral / RAD) as i16), s.cam_yaw, 32.);
            return buttons.apply(GamePad::new(b, x, y));
        }
        if reach > 470.
            || (start.forward_vel < 30. && reach > 200.)
            || (target[1] - start.pos[1] < 180.
                && start.floor_obj.is_some()
                && target[1] - start.pos[1] > 100.
                && reach > 370.)
        {
            return dir(b, yaw + side.asin());
        }
        if reach <= 200. && start.forward_vel < 30. {
            // Clear the wall radius only after six updates (rise 120).
            let remain = t - 2.;
            if remain <= 0. {
                return dir(b, yaw);
            }
            let excess = along - 51. - remain * s.forward_vel;
            if excess < -1. {
                return dir(b, yaw + std::f32::consts::PI);
            }
            return dir(b, yaw + side.asin());
        }
        let drag = if s.forward_vel > 32. { 1.35 } else { 0.35 };
        let accel =
            ((2. * (along - s.forward_vel * t) / (t * (t + 1.)) + drag) / 1.5).clamp(-1., 1.);
        let mag = side.hypot(accel).min(1.);
        let (x, y) = stick_for_yaw_and_mag(
            s.yaw.wrapping_add((side.atan2(accel) / RAD) as i16),
            s.cam_yaw,
            32. * mag * mag,
        );
        return buttons.apply(GamePad::new(b, x, y));
    }
    base.pad(states, pads)
}

/// Stay in freefall while reaching for a wall. A dive disables ledge checks.
pub(super) fn ledge(target: Point, buttons: ButtonConstraints) -> PadPolicy {
    let base = solver::climb_policy(target, buttons);
    PadPolicy::new(move |states, pads| {
        let s = states.last().unwrap();
        if s.action == FREEFALL {
            let [dx, _, dz] = sub(target, s.pos);
            let (x, y) = if s.vel[1] < -10. && s.forward_vel < 15. && target[1] > s.pos[1] + 180. {
                // Cancel lateral drift before crossing a narrow wall.
                let yaw = s.yaw as f32 * RAD;
                crate::moves::stick_dir(
                    s,
                    yaw + (dx * yaw.cos() - dz * yaw.sin()).signum() * std::f32::consts::FRAC_PI_2,
                )
            } else {
                crate::moves::camera_stick(s, target)
            };
            return buttons.apply(GamePad::new(0, x, y));
        }
        base.pad(states, pads)
    })
}

/// Reverse shell speeds still move along the *negative* facing axis.
/// Keep the nose uphill when backing over a lip. Air control instead
/// applies acceleration in the requested direction of travel.
pub(super) fn shell_stick(s: &St, target: Point) -> (i8, i8) {
    if s.forward_vel < 0. && !s.action_has(obrrt_core::layout::ACT_FLAG_AIR) {
        let [x, _, z] = sub(s.pos, target);
        crate::moves::stick_dir(s, x.atan2(z))
    } else {
        crate::moves::camera_stick(s, target)
    }
}

/// Steer through a live flame on the way to a high target. Once struck,
/// accelerate towards the exit even if the flame crosses behind Mario.
fn flame(s: &St, target: Point, buttons: ButtonConstraints) -> Option<PadPolicy> {
    if s.holding || target[1] < s.pos[1] + 100. {
        return None;
    }
    let o = s
        .objects()
        .iter()
        .filter(|o| {
            o.bhv_name() == "bhvSmallPiranhaFlame"
                && s.hdist(o.pos) < 450.
                && (o.pos[1] - s.pos[1]).abs() < 180.
                && dot(sub(o.pos, s.pos), sub(target, s.pos)) > 0.
        })
        .min_by(|a, b| s.hdist(a.pos).total_cmp(&s.hdist(b.pos)))?;
    let aim = add(o.pos, scale(sub(target, o.pos), 0.5));
    let approach = solver::climb_policy(aim, buttons);
    let exit = solver::climb_policy(target, buttons);
    Some(PadPolicy::new(move |states, pads| {
        if states
            .iter()
            .any(|s| matches!(s.action, 0x010208b4 | 0x010208b5 | 0x20449))
        {
            exit.pad(states, pads)
        } else {
            approach.pad(states, pads)
        }
    }))
}

/// A pound adds height during startup before the downward step. Wait
/// until the apex and keep the horizontal stop inside the landing pad.
fn pound_step(target: Point, buttons: ButtonConstraints) -> PadPolicy {
    PadPolicy::new(move |states, _| {
        let s = states.last().unwrap();
        let (x, y) = crate::moves::camera_stick(s, target);
        let pound = s.action == FREEFALL && s.vel[1] <= 0. && s.hdist(target) < 90.;
        buttons.apply(GamePad::new(
            if pound {
                obrrt_core::buttons::Z_TRIG
            } else {
                0
            },
            x,
            y,
        ))
    })
}

/// On rotating support alternate braking and walking to minimize outward
/// slide. Platform displacement supplies the vertical part of the transfer.
fn balance(buttons: ButtonConstraints) -> PadPolicy {
    PadPolicy::new(move |states, _| {
        let s = states.last().unwrap();
        let (x, y) = if s.action == 0x442 {
            (0, 0)
        } else {
            crate::moves::stick_dir(s, s.yaw as f32 * RAD)
        };
        buttons.apply(GamePad::new(0, x, y))
    })
}

/// Additional A-free transitions. Retain ordinary direct steering as a
/// fallback when a moving actor or the next collision is out of phase.
pub(super) fn add_transfer_policies(
    s: &St,
    target: Point,
    buttons: ButtonConstraints,
    policies: &mut Vec<(usize, PadPolicy)>,
) {
    // A narrow wall band can interrupt pole ascent. Offset the eight-unit
    // steps by half a step (32 adjusted stick units) and release at the cap.
    if s.hdist(target) < 48.
        && (100. ..350.).contains(&(target[1] - s.pos[1]))
        && s.objects()
            .iter()
            .any(|o| o.bhv_name() == "bhvPoleGrabbing" && s.hdist(o.pos) < 48.)
    {
        let base = solver::climb_policy(target, buttons);
        policies.push((
            180,
            PadPolicy::new(move |states, pads| {
                let s = states.last().unwrap();
                if s.action_has(obrrt_core::layout::ACT_FLAG_ON_POLE) {
                    let top = s.action == obrrt_core::layout::ACT_CLIMBING_POLE
                        && states.len() > 1
                        && states[states.len() - 2].pos[1] == s.pos[1];
                    let half_step = s.action == obrrt_core::layout::ACT_CLIMBING_POLE
                        && states[..states.len() - 1]
                            .iter()
                            .all(|q| q.action != obrrt_core::layout::ACT_CLIMBING_POLE);
                    let y = if top {
                        0
                    } else if half_step {
                        38
                    } else {
                        127
                    };
                    buttons.apply(GamePad::new(0, 0, y))
                } else {
                    base.pad(states, pads)
                }
            }),
        ));
    }
    if s.holding && s.action == 0x385 && target[1] > s.pos[1] {
        // Finish the dive pickup before walking on the rising platform.
        let base = solver::climb_policy(target, buttons);
        policies.push((
            120,
            PadPolicy::new(move |states, pads| {
                let s = states.last().unwrap();
                if s.action == 0x385 || s.hdist(target) < 60. {
                    buttons.apply(Default::default())
                } else {
                    base.pad(states, pads)
                }
            }),
        ));
    }
    if s.holding && s.floor_obj.is_some() && target[1] > s.pos[1] + 40. {
        policies.push((60, balance(buttons)));
    }
    if !s.holding
        && matches!(s.action, 0x800380 | ACT_IDLE)
        && s.objects().iter().any(|o| {
            o.bhv_name() == "bhvBreakableBoxSmall" && obrrt_core::dist(o.pos, s.pos) < 150.
        })
    {
        let base = solver::climb_policy(target, buttons);
        policies.push((
            90,
            PadPolicy::new(move |states, pads| {
                let s = states.last().unwrap();
                if !s.holding {
                    let b = if s.action == ACT_IDLE { B_BUTTON } else { 0 };
                    buttons.apply(GamePad::new(b, 0, 0))
                } else {
                    base.pad(states, pads)
                }
            }),
        ));
    }
    if let Some(policy) = flame(s, target, buttons) {
        policies.push((90, policy));
    }
    if s.action == solver::FREEFALL
        && s.floor_obj.is_some()
        && !s.holding
        && s.vel[1] > 0.
        && s.hdist(target) < 250.
        && target[1] > s.pos[1] + 80.
    {
        policies.push((40, pound_step(target, buttons)));
    }
}

/// A long, level gap needs a capped dive landing at the very lip.
/// Detect the near-side corner, build speed with side dives, then turn
/// parallel to the edge during freefall landing.
pub(super) fn runway(
    start: &St,
    volume: &obrrt_core::target::Volume,
    floors: &[geo::Tri],
    buttons: ButtonConstraints,
) -> Option<PadPolicy> {
    let obrrt_core::target::Volume::Box { center, half, .. } = *volume else {
        return None;
    };
    if start.holding || start.action != LAND_STOP || (center[1] - start.pos[1]).abs() > 1. {
        return None;
    }
    let delta = sub(center, start.pos);
    let along = if delta[0].abs() > delta[2].abs() {
        0
    } else {
        2
    };
    let cross = 2 - along;
    let mut forward = [0.; 3];
    forward[along] = delta[along].signum();
    if half[0] < 1. && half[2] < 1. && delta[cross].abs() < 100. {
        return Some(walk(center, forward, buttons));
    }
    let lip = floors
        .iter()
        .filter(|t| t.n[1] > 0.99)
        .flat_map(|t| t.v)
        .filter(|p| (p[1] - start.pos[1]).abs() < 1. && dot(sub(*p, start.pos), forward) > 500.)
        .min_by(|a, b| start.hdist(*a).total_cmp(&start.hdist(*b)))?;
    let gap = dot(sub(center, lip), forward) - half[along];
    if (buttons.forbid | buttons.hold) & B_BUTTON != 0 {
        return None;
    }
    let mut outward = [0.; 3];
    outward[cross] = (lip[cross] - start.pos[cross]).signum();
    if gap > 200.
        && gap < 700.
        && (lip[cross] - start.pos[cross]).abs() < 1.
        && floors
            .iter()
            .flat_map(|t| t.v)
            .any(|p| p[1] > lip[1] + 130. && p[cross] == lip[cross] && p[along] == lip[along])
    {
        outward[cross] = (lip[cross] - center[cross]).signum();
        // Bypass a raised block by rolling along its outside wall.
        let far = add(lip, scale(forward, gap));
        return Some(PadPolicy::new(move |states, _| {
            let s = states.last().unwrap();
            let left = dot(sub(lip, s.pos), forward);
            let end = dot(sub(far, s.pos), forward);
            let mut b = 0;
            let mut dir = forward;
            if s.action == solver::WALKING && left > 950. && s.forward_vel <= 32. {
                let (x, y) = stick_for_yaw_and_mag(solver::angle(dir[0], dir[2]), s.cam_yaw, 28.);
                return buttons.apply(GamePad::new(0, x, y));
            }
            if s.action == 0x0188_088a && s.vel[1] == 16. {
                let (x, y) = stick_for_yaw_and_mag(solver::angle(dir[0], dir[2]), s.cam_yaw, 25.);
                return buttons.apply(GamePad::new(0, x, y));
            }
            match s.action {
                solver::WALKING if left < 550. => b = B_BUTTON,
                DIVE_SLIDE => {
                    b = B_BUTTON;
                    dir = add(forward, scale(outward, 0.13));
                }
                ROLLOUT if end < 60. => dir = scale(outward, -1.),
                _ => {}
            }
            let (x, y, _) =
                solver::exact_stick_for_yaw(solver::angle(dir[0], dir[2]), s.cam_yaw, 31.);
            buttons.apply(GamePad::new(b, x, y))
        }));
    }
    if !(800. ..=860.).contains(&gap) || (lip[cross] - start.pos[cross]).abs() > 60. {
        return None;
    }
    let outside = add(add(lip, scale(outward, 5.)), scale(forward, -5.));
    if geo::floor_below(floors, outside[0], outside[2], lip[1] + 1.)
        .is_some_and(|h| h >= lip[1] - 1.)
    {
        return None;
    }
    Some(run_across(lip, forward, outward, buttons))
}
fn run_across(
    target: Point,
    forward: Point,
    outward: Point,
    buttons: ButtonConstraints,
) -> PadPolicy {
    PadPolicy::new(move |states, _| {
        let s = states.last().unwrap();

        let v = s.forward_vel;
        let side = dot(sub(s.pos, target), outward);
        let left = dot(sub(target, s.pos), forward);
        // A full ground dive consumes roughly 540 units. Reserve the
        // preceding segment for two side dives and a walking turn.
        let angle = if s.action == FREEFALL {
            if v > 42. {
                -1.067
            } else {
                let drift = {
                    let yaw = s.yaw as f32 * RAD;
                    dot([yaw.sin(), 0., yaw.cos()], outward)
                } * (v + 15.).min(48.);
                -((drift + side * 4. + 0.15) / 10.)
                    .clamp(-1., 1.)
                    .asin()
                    .max(0.13)
            }
        } else if left <= 660. && states.iter().any(|q| q.action == FREEFALL) {
            -0.068
        } else if s.action == 0x0400_0471 {
            -0.135
        } else if s.action == DIVE_SLIDE && left > 540. {
            if v > 46. { 0.31 } else { 1.25 }
        } else if left > 540. && !states.iter().any(|s| s.action == FREEFALL) {
            if side > -1. {
                0.075
            } else {
                (-side + 0.2) / (left - 930.).max(18.)
            }
        } else {
            0.
        };
        let dir = add(scale(forward, angle.cos()), scale(outward, angle.sin()));
        let yaw = solver::angle(dir[0], dir[2]);
        let (x, y, _) = solver::exact_stick_for_yaw(yaw, s.cam_yaw, 31.);
        let mut pad = GamePad::new(0, x, y);
        match s.action {
            LAND_STOP => pad = GamePad::new(0, 0, 0),
            FREEFALL if v < 42. && left > 850. => pad.button = B_BUTTON,
            solver::WALKING if left < 565. && v >= 30. => pad.button = B_BUTTON,
            DIVE_SLIDE if left < 50. => pad.button = B_BUTTON,
            _ => {}
        }
        buttons.apply(pad)
    })
}

/// Coast into a narrow takeoff. Facing outward at walking speed below
/// ten would start a ledge climb. Instead, use the minimum nonzero
/// inward stick and release on the negative-speed part of its cycle.
fn walk(target: Point, forward: Point, buttons: ButtonConstraints) -> PadPolicy {
    PadPolicy::new(move |states, _| {
        let s = states.last().unwrap();
        let mut delta = sub(target, s.pos);
        let v = s.forward_vel;
        let dx = dot(delta, forward).abs();
        // Coast into the narrow strip without cutting across the corner pickup.
        if (40. ..56.).contains(&dx)
            && (s.action == ACT_IDLE || s.action == solver::WALKING && v > 7.)
        {
            let along = if s.action == ACT_IDLE { 30. } else { 48. };
            let side = if s.action == ACT_IDLE { 2. } else { 5. };
            let lateral = sub(delta, scale(forward, dx));
            let dir = add(
                scale(forward, along),
                scale(lateral, side / lateral[0].hypot(lateral[2]).max(1.)),
            );
            let rel = dir[0].atan2(dir[2]) - s.cam_yaw as f32 * RAD;
            let raw = |v: f32| {
                let n = (along * v).round() as i8;
                n + 6 * n.signum()
            };
            return buttons.apply(GamePad::new(0, raw(rel.sin()), raw(-rel.cos())));
        }
        if dx < 6. && (s.action == ACT_IDLE || s.action == solver::WALKING) {
            let (x, y) = if v < -0.5 && (v > -0.65 || (v > -0.7 && dx < 1.2 && dx > 0.95)) {
                (0, 0)
            } else {
                let (x, y, _) = solver::exact_stick_for_yaw(
                    solver::angle(-forward[0], -forward[2]),
                    s.cam_yaw,
                    31.,
                );
                (x.signum() * 8, y.signum() * 8)
            };
            return buttons.apply(GamePad::new(0, x, y));
        }
        delta = sub(delta, scale(forward, if dx > 52. { 30. } else { 1.5 }));
        let d = delta[0].hypot(delta[2]);
        let yaw = solver::angle(delta[0], delta[2]);
        let next = v + 1.1 - v / 43.;
        let (x, y) = if s.action == LAND_STOP
            || s.action == DECELERATING
            || (v > 0. && d < next * (next + 1.) * 0.5 + 1.)
        {
            (0, 0)
        } else if d < 50. {
            stick_for_yaw_and_mag(yaw, s.cam_yaw, ((2. * d + 0.25).sqrt() - 1.6).max(0.5))
        } else {
            let (x, y, _) = solver::exact_stick_for_yaw(yaw, s.cam_yaw, 31.);
            (x, y)
        };
        buttons.apply(GamePad::new(0, x, y))
    })
}
