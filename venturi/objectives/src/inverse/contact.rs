//! Contact objectives track one live actor through a controller sequence.
use super::{dynamic, edge, solver};
use crate::extra::tech::hyperbuild::{
    ACT_HOLD_HEAVY_IDLE, ACT_HOLD_HEAVY_WALKING, ACT_HOLD_IDLE, ACT_HOLD_WALKING,
};
use obrrt_core::{
    ButtonConstraints, Eta, GamePad, Mem, Obj, ObjId, Objective, PadPolicy, St,
    buttons::{B_BUTTON, Z_TRIG},
    dist, frames_for,
    target::{
        BoundDirective,
        ContactMode::{self, *},
        Point, add, scale, sub,
    },
};

const RAD: f32 = std::f32::consts::TAU / 65536.;
const HOLD_DECELERATING: u32 = 0x44b;
const HOLD_FREEFALL: u32 = 0x0100_08a1;
const AIR_THROW: u32 = 0x8300_08ab;
const DIVE: u32 = 0x0188_088a;
const GRABBED: u32 = 0x0002_0370;
const GROUND_POUND: u32 = 0x0080_08a9;
const THROWING: u32 = 0x8000_0588;
const HEAVY_THROW: u32 = 0x8000_0589;

#[derive(Clone, Copy)]
struct Contact {
    kind: &'static str,
    slot: u16,
    id: ObjId,
    mode: ContactMode,
    target: Point,
    weight: f64,
}

pub(super) fn bind(
    s: &St,
    b: &BoundDirective,
    slot: u16,
    behavior: &str,
    mode: ContactMode,
    target: Point,
) -> Option<Box<dyn Objective>> {
    let o = s
        .objects()
        .iter()
        .find(|o| o.slot == slot && o.bhv_name() == behavior)?;
    if s.held_slot != Some(slot) && (s.holding || dist(s.pos, o.pos) > 1600.) {
        return None;
    }
    if mode == Exit && s.floor_obj != Some(slot) {
        return None;
    }
    Some(Box::new(Contact {
        kind: b.kind.name(),
        slot,
        id: o.id,
        mode,
        target,
        weight: b.weight,
    }))
}

impl Contact {
    fn live<'a>(&self, s: &'a St) -> Option<&'a Obj> {
        s.objects().iter().find(|o| {
            // Picking up a baby penguin switches its behavior in place.
            let penguin = s.held_slot == Some(self.slot)
                && o.id.home == self.id.home
                && o.bhv_name() == "bhvPenguinBaby"
                && obrrt_core::bhv_name(self.id.bhv) == Some("bhvSmallPenguin");
            o.slot == self.slot && (o.id == self.id || penguin)
        })
    }
    /// Bait the slam. Loop outside the falling body at running speed
    /// so the slide ends just before the near edge of its back.
    fn board_whomp(self, buttons: ButtonConstraints) -> PadPolicy {
        PadPolicy::new(move |states, _| {
            let s = states.last().unwrap();
            let Some(o) = self.live(s) else {
                return buttons.apply(GamePad::default());
            };
            let [x, y, z] = o.home;
            let turn = states
                .windows(2)
                .position(|w| w[0].pos[0] > x - 750. && w[1].pos[0] <= x - 750.)
                .map(|i| states.len() - 1 - i);
            let (aim, attack) = if o.action < 3 {
                ([x, y, z + 249.], false)
            } else if let Some(n) = turn {
                if n <= 14 {
                    let yaw = s.yaw as f32 * RAD - 0.75;
                    (add(s.pos, [500. * yaw.sin(), 0., 500. * yaw.cos()]), false)
                } else {
                    ([x, y, z + 199.], n == 19 || s.action == solver::DIVE_SLIDE)
                }
            } else {
                ([x - 910., y, z + 619.], false)
            };
            let (sx, sy) = crate::moves::camera_stick(s, aim);
            buttons.apply(GamePad::new(if attack { B_BUTTON } else { 0 }, sx, sy))
        })
    }
    /// Stand partway along the back until it tilts, then walk uphill.
    /// Cut across the top and use the moving edge to recapture dives.
    fn ride_whomp(self, buttons: ButtonConstraints) -> PadPolicy {
        PadPolicy::new(move |states, _| {
            let s = states.last().unwrap();
            let Some(o) = self.live(s) else {
                return buttons.apply(GamePad::default());
            };
            let [x, y, z] = o.home;
            // The upright cap is 430 above home and extends 150 to
            // either side. Buffer only the final dive near its right lip.
            let top = states
                .iter()
                .position(|q| q.floor_obj == Some(self.slot) && q.pos[1] == y + 430.);
            let (aim, b) = if let Some(t) = top {
                let aim = if states.len() - 1 - t < 7 {
                    [x - 54., y, z + 599.]
                } else {
                    [self.target[0], y, z + 169.]
                };
                let b = if s.play_mode == 2
                    || (s.action == solver::DIVE_SLIDE && s.pos[0] > x + 125.)
                {
                    edge::buffered_roll(s)
                } else if s.action == solver::FREEFALL && s.prev_button & B_BUTTON == 0 {
                    if s.pos[0] > x + 110. {
                        B_BUTTON | obrrt_core::buttons::START_BUTTON
                    } else {
                        B_BUTTON
                    }
                } else {
                    0
                };
                (aim, b)
            } else if states.len() <= 7 || s.pos[1] > y + 150. {
                ([x, y, z + 509.], 0)
            } else {
                return buttons.apply(GamePad::default());
            };
            let (sx, sy) = crate::moves::camera_stick(s, aim);
            buttons.apply(GamePad::new(b, sx, sy))
        })
    }
    /// A high step needs two impulses. Draw the Goomba beyond its leash,
    /// loop around it and roll across its return path. A glancing hit near
    /// the top of its jump makes it jump again under airborne Mario.
    fn goomba_rebound(self, buttons: ButtonConstraints) -> PadPolicy {
        PadPolicy::new(move |states, _| {
            let s = states.last().unwrap();
            let Some(o) = self.live(s) else {
                return buttons.apply(GamePad::default());
            };
            let [x, y, z] = o.home;
            let steer = |dx: f32, dz: f32, b| {
                let (sx, sy) = crate::moves::camera_stick(s, [x + dx, y, z + dz]);
                buttons.apply(GamePad::new(b, sx, sy))
            };
            let wait = || buttons.apply(GamePad::default());
            // Let the actor close twice. The first ground hit provides
            // invincibility for the cut back through the chase lane.
            let Some(lead) = states.iter().position(|q| q.pos[0] >= x + 320.) else {
                return if s.pos[0] < x + 80. {
                    steer(186., 19., 0)
                } else {
                    steer(1056., -1., 0)
                };
            };
            let Some(cut) = states[lead..]
                .iter()
                .position(|q| self.live(q).is_some_and(|a| a.pos[0] > x + 780.))
            else {
                return if o.pos[0] < x + 230. || s.pos[0] >= x + 650. {
                    wait()
                } else {
                    steer(906., -1., 0)
                };
            };
            let retreat = &states[lead + cut..];
            if !retreat.iter().any(|q| q.pos[0] < x + 610.) {
                return steer(-344., -51., 0);
            }
            let Some(brake) = retreat.iter().position(|q| q.pos[2] > z + 480.) else {
                return steer(506., 749., 0);
            };
            // Cross the lane only after the Goomba starts coming home.
            let Some(run) = retreat[brake..]
                .iter()
                .position(|q| self.live(q).is_some_and(|a| a.pos[0] < x + 1018.5))
            else {
                return wait();
            };
            if !retreat[brake + run..].iter().any(|q| q.pos[0] > x + 840.) {
                return steer(1056., 639., 0);
            }
            let attack = s.action == solver::WALKING && s.forward_vel >= 29. && s.pos[2] < z + 340.
                || s.action == solver::DIVE_SLIDE;
            steer(1011., -401., if attack { B_BUTTON } else { 0 })
        })
    }

    /// Let Boo approach from behind, face it to freeze it, then run past
    /// and turn at walking speed. Braking to reverse lets it fade before
    /// the stomp. The atlas target is on the outside of the return lane.
    fn boo_turn(self, buttons: ButtonConstraints) -> PadPolicy {
        PadPolicy::new(move |states, _| {
            let s = states.last().unwrap();
            let [x, y, z] = self.target;
            let lane = |back: f32, side: f32| [x - back, y, z + side];
            let run = |p, b| {
                let (x, y) = crate::moves::camera_stick(s, p);
                buttons.apply(GamePad::new(b, x, y))
            };
            let Some(stop) = states.iter().position(|q| q.pos[0] >= x - 315.) else {
                return run(lane(50., 679.), 0);
            };
            let Some(retreat) = states[stop..]
                .iter()
                .position(|q| self.live(q).is_some_and(|o| o.pos[0] >= x - 365.))
            else {
                return buttons.apply(GamePad::default());
            };
            let Some(turn) = states[stop + retreat..]
                .iter()
                .position(|q| q.pos[0] <= x - 1100.)
            else {
                return run(lane(1500., 699.), 0);
            };
            // Walking turns at most 0x800 per update. Aim at the intercept
            // for the last two updates of the half turn.
            let turning = states.len() - 1 - stop - retreat - turn;
            if turning < 14 {
                let yaw = s.yaw as f32 * RAD - 0.6;
                return run(add(s.pos, [500. * yaw.sin(), 0., 500. * yaw.cos()]), 0);
            }
            let attack = turning >= 15
                && (s.action == solver::WALKING && s.forward_vel > 29.
                    || s.action == solver::DIVE_SLIDE);
            run(
                if s.action == solver::ROLLOUT {
                    lane(0., 799.)
                } else {
                    lane(300., -51.)
                },
                if attack { B_BUTTON } else { 0 },
            )
        })
    }
    /// Walk in front of the Goomba along the home-to-exit axis. Outside
    /// its normal chase radius, turn back for contact as invincibility
    /// expires. After the last hit, retreat through the recovery hearts
    /// and build speed for a dive and rollout onto the moving actor.
    fn escort(self, buttons: ButtonConstraints) -> PadPolicy {
        const CHASE_RADIUS: f32 = 1000.;
        const LEAD: f32 = 285.;
        PadPolicy::new(move |states, _| {
            let s = states.last().unwrap();
            let Some(o) = self.live(s) else {
                let (x, y) = crate::moves::camera_stick(s, self.target);
                return buttons.apply(GamePad::new(0, x, y));
            };

            let [dx, _, dz] = sub(self.target, o.home);
            let length = dx.hypot(dz).max(1.);
            let forward = [dx / length, 0., dz / length];
            let from_home = obrrt_core::target::dot(sub(o.pos, o.home), forward);
            let ahead = obrrt_core::target::dot(sub(s.pos, o.pos), forward);
            // Latch the final hit across the return trip. A further hit
            // beyond the last heart can be fatal.
            if states.iter().rev().take(230).any(|q| {
                q.action == 0x20464
                    && self.live(q).is_some_and(|a| {
                        obrrt_core::target::dot(sub(self.target, a.pos), forward) < 380.
                    })
            }) {
                let returning = states
                    .iter()
                    .rev()
                    .take(80)
                    .any(|q| q.hdist(self.target) > 2320.);
                let aim = if returning {
                    add(o.pos, scale(forward, -40.))
                } else {
                    add(self.target, scale(forward, -2600.))
                };
                let (x, y) = crate::moves::camera_stick(
                    s,
                    if s.action == solver::ROLLOUT && (s.vel[1] < 0. || s.pos[1] > s.floor_y + 100.)
                    {
                        self.target
                    } else {
                        aim
                    },
                );
                let dive = returning
                    && s.action == solver::WALKING
                    && s.forward_vel >= 29.
                    && s.hdist(o.pos) < 1135.
                    && s.vel[0] * forward[0] + s.vel[2] * forward[2] > 25.;
                let roll = s.action == solver::DIVE_SLIDE && s.prev_button & B_BUTTON == 0;
                return buttons.apply(GamePad::new(if dive || roll { B_BUTTON } else { 0 }, x, y));
            }
            let lane = add(o.home, scale(forward, from_home));
            let waypoint = if from_home < CHASE_RADIUS {
                add(lane, scale(forward, LEAD))
            } else {
                let vel = states
                    .iter()
                    .rev()
                    .nth(1)
                    .and_then(|q| self.live(q))
                    .map(|q| sub(o.pos, q.pos))
                    .unwrap_or_default();
                let ticks = ((s.hdist(o.pos) - 45.) / s.forward_vel.max(12.)).clamp(0., 12.);
                let cross = sub(lane, o.pos);
                let limit = if states.iter().rev().take(60).any(|q| q.action == 0x20464) {
                    3.
                } else {
                    11.
                };
                let bias = scale(cross, limit / cross[0].hypot(cross[2]).max(limit));
                add(
                    add(add(o.pos, scale(vel, ticks)), scale(forward, 43.)),
                    bias,
                )
            };
            if s.action == 0x0c00_0232
                || (s.invinc_timer > ((s.hdist(o.pos) - 43.) / 14.).round().clamp(1., 14.) as i16
                    && s.forward_vel <= 0.
                    && from_home >= CHASE_RADIUS)
            {
                return buttons.apply(GamePad::default());
            }
            let (x, y) = if from_home >= CHASE_RADIUS {
                let [x, _, z] = sub(waypoint, s.pos);
                let (x, y, _) = solver::exact_stick_for_yaw(solver::angle(x, z), s.cam_yaw, 30.);
                (x, y)
            } else {
                crate::moves::camera_stick(s, waypoint)
            };
            buttons.apply(
                if ahead > LEAD && s.hdist(waypoint) < 90. && from_home < CHASE_RADIUS {
                    GamePad::default()
                } else {
                    GamePad::new(0, x, y)
                },
            )
        })
    }
    fn carry(self, buttons: ButtonConstraints) -> PadPolicy {
        PadPolicy::new(move |states, _| {
            let s = states.last().unwrap();
            let ready = s.prev_button & B_BUTTON == 0;
            let mut aim = self.target;
            let mut b = 0;
            if s.held_slot == Some(self.slot) {
                // For a small box, align the hand instead of Mario's origin.
                // Ignore stale offsets from a previous or remote grab.
                let offset = sub(s.holp, s.pos);
                let place = self.mode == Drop
                    && obrrt_core::bhv_name(self.id.bhv) == Some("bhvBreakableBoxSmall")
                    && dist(s.holp, s.pos) < 200.;
                if place {
                    aim = sub(aim, offset);
                }
                let delta = sub(aim, s.pos);
                let yaw = s.yaw as f32 * RAD;
                let along = delta[0] * yaw.sin() + delta[2] * yaw.cos();
                let close = if place {
                    dist(s.holp, self.target) < 55.
                } else {
                    s.hdist(aim) < 80. && along >= 0.
                };
                b = match self.mode {
                    AirThrow if s.action == HOLD_FREEFALL && ready => B_BUTTON,
                    Throw
                        if close
                            && ready
                            && matches!(
                                s.action,
                                ACT_HOLD_WALKING
                                    | ACT_HOLD_HEAVY_WALKING
                                    | ACT_HOLD_IDLE
                                    | ACT_HOLD_HEAVY_IDLE
                            ) =>
                    {
                        B_BUTTON
                    }
                    Drop if close && matches!(s.action, ACT_HOLD_WALKING | ACT_HOLD_IDLE) => Z_TRIG,
                    Pound if matches!(s.action, solver::FREEFALL | DIVE) && s.vel[1] < 0. => Z_TRIG,
                    _ => 0,
                };
            } else if let Some(o) = self.live(s) {
                aim = o.pos;
                let reach = 190. + s.forward_vel.max(0.) * 3.;
                if ready && s.hdist(aim) < reach && (s.pos[1] - aim[1]).abs() < 120. {
                    b = B_BUTTON;
                }
            }
            // Briefly coast before the drop so the first falling frame
            // retains enough horizontal speed to clear the lip.
            let (x, y) = if self.mode == AirThrow
                && s.action == ACT_HOLD_WALKING
                && s.hdist(aim) < 430.
                && states.iter().all(|q| q.action != HOLD_DECELERATING)
            {
                (0, 0)
            } else if matches!(s.action, solver::FREEFALL | DIVE) && self.mode == Pound {
                // Bias a side dive back toward the grab, keeping the same
                // side through the first update with a held object.
                let initial = &states[0];
                let yaw = initial.yaw as f32 * RAD;
                let side = self.live(initial).map_or(0., |o| {
                    let d = sub(o.pos, initial.pos);
                    (d[0] * yaw.cos() - d[2] * yaw.sin()).signum()
                });
                crate::moves::stick_dir(s, s.yaw as f32 * RAD + 0.9 * side)
            } else {
                crate::moves::camera_stick(s, aim)
            };
            buttons.apply(GamePad::new(b, x, y))
        })
    }
    fn launch(self, buttons: ButtonConstraints, brake_exit: bool) -> PadPolicy {
        let exit = solver::climb_policy(self.target, buttons);
        PadPolicy::new(move |states, pads| {
            let s = states.last().unwrap();
            let launched = states
                .windows(2)
                .any(|w| w[1].vel[1] > w[0].vel[1] + 8. && w[0].action == solver::ROLLOUT);
            if brake_exit && launched && s.action == solver::ROLLOUT && s.hdist(self.target) < 480.
            {
                let [x, _, z] = sub(self.target, s.pos);
                let yaw = s.yaw as f32 * RAD;
                let side = (x * yaw.cos() - z * yaw.sin()).clamp(-10., 10.) / 10.;
                let along = x * yaw.sin() + z * yaw.cos();
                let brake = if along < s.forward_vel * 12. {
                    -0.5
                } else {
                    0.5
                };
                let (x, y) = crate::moves::stick_dir(s, yaw + side.atan2(brake));
                return buttons.apply(GamePad::new(0, x, y));
            }
            if !launched
                && let Some(o) = self.live(s)
                && matches!(
                    s.action,
                    solver::ROLLOUT | solver::DIVE_SLIDE | solver::WALKING
                )
                && s.pos[1] < o.pos[1] + 180.
            {
                // Approach on the side of the actor nearest the intended exit.
                let d = sub(self.target, o.pos);
                let aim = add(o.pos, scale(d, 32. / d[0].hypot(d[2]).max(32.)));
                let (x, y) = crate::moves::camera_stick(s, aim);
                let b = if s.action == solver::DIVE_SLIDE
                    && s.prev_button & B_BUTTON == 0
                    && s.hdist(aim) < (s.forward_vel * 16.).max(160.)
                {
                    B_BUTTON
                } else {
                    0
                };
                return buttons.apply(GamePad::new(b, x, y));
            }
            exit.pad(states, pads)
        })
    }
}

impl Objective for Contact {
    fn kind(&self) -> &'static str {
        self.kind
    }
    fn key(&self) -> String {
        format!(
            "{}:{}:{:?}:{:?}",
            self.kind, self.slot, self.mode, self.target
        )
    }
    fn needs_objects(&self) -> bool {
        true
    }
    fn obj_weight(&self, _: &St) -> f64 {
        self.weight
    }
    fn base_criteria(&self, s: &St) -> bool {
        matches!(self.eta(s, s, &mut Mem::default()), Eta::Frames(_))
    }
    fn steer_target(&self, _: &St) -> Option<Point> {
        Some(self.target)
    }
    fn eta(&self, s: &St, start: &St, m: &mut Mem) -> Eta {
        if s.zone() != start.zone() {
            return Eta::Lost;
        }
        let landed =
            (s.floor_y - s.pos[1]).abs() < 0.1 && !s.action_has(obrrt_core::layout::ACT_FLAG_AIR);
        let actor = self.live(s);
        if matches!(self.mode, Board | Cross | Exit) && actor.is_none() {
            return Eta::Lost;
        }
        if s.holding && s.held_slot != Some(self.slot) {
            return Eta::Lost;
        }
        let done = match self.mode {
            Cross => {
                if s.floor_obj == Some(self.slot) && !s.action_has(obrrt_core::layout::ACT_FLAG_AIR)
                {
                    m.flags = 1;
                }
                m.flags == 1
                    && landed
                    && s.floor_obj != Some(self.slot)
                    && s.action == solver::WALKING
                    && dist(s.pos, self.target) < 100.
            }
            Board => landed && s.floor_obj == Some(self.slot),
            Launch => {
                // A stomp can despawn the actor on the impulse frame. Remember
                // proximity on the preceding update, then score the actual landing.
                // The first hit can change a rollout into air knockback.
                // Keep tracking the same nearby actor until the upward impulse.
                let airborne = matches!(s.action, solver::ROLLOUT | 0x0102_08b0 | 0x0102_08b1);
                if m.flags == 1
                    && (s.action == GRABBED || (airborne && s.vel[1] > m.f[0] as f32 + 8.))
                {
                    m.flags = 2;
                }
                m.f[0] = s.vel[1] as f64;
                if m.flags != 2 {
                    m.flags =
                        u32::from(airborne && actor.is_some_and(|o| dist(o.pos, s.pos) < 500.));
                }
                m.flags == 2 && landed && dist(s.pos, self.target) < 140.
            }
            Exit => landed && s.floor_obj != Some(self.slot) && dist(s.pos, self.target) < 140.,
            _ => {
                if s.held_slot == Some(self.slot) && actor.is_some() {
                    m.flags = 1;
                }

                let release = match self.mode {
                    Throw => matches!(s.action, THROWING | HEAVY_THROW),
                    AirThrow => s.action == AIR_THROW,
                    Drop => matches!(s.action & 0xfff, 0x221 | 0x223 | 0x459),
                    Pound => s.action == GROUND_POUND,
                    _ => false,
                };
                if m.flags != 0 && !s.holding && !release {
                    return Eta::Lost;
                }
                m.flags != 0 && release && (self.mode == Pound || !s.holding)
            }
        };
        if done {
            return Eta::Done;
        }
        if self.mode == Launch && m.flags == 2 {
            return Eta::Frames(1. + frames_for(dist(s.pos, self.target)));
        }
        let Some(o) = actor else { return Eta::Lost };
        let gap = if matches!(self.mode, Board | Launch) || m.flags != 0 || self.mode == Exit {
            dist(s.pos, self.target)
        } else {
            dist(s.pos, o.pos) + dist(o.pos, self.target)
        };
        Eta::Frames(1. + frames_for(gap))
    }
    fn gen0_policies_with_buttons(
        &self,
        start: &St,
        buttons: ButtonConstraints,
    ) -> Vec<(usize, PadPolicy)> {
        let policy = match self.mode {
            Board | Cross => dynamic::board(self.slot, self.id, self.target, buttons),
            Exit => edge::transfer(self.target, buttons),
            Launch => {
                let mut plans = Vec::new();
                if self.live(start).is_some_and(|o| {
                    o.bhv_name() == "bhvGoomba"
                        && start.hdist(self.target) > 1800.
                        && start.hdist(o.home) < 1000.
                        && self.target[1] > start.pos[1] + 150.
                }) {
                    plans.push((2250, self.escort(buttons)));
                }
                if self.live(start).is_some_and(|o| {
                    o.bhv_name() == "bhvGoomba"
                        && (1050. ..1150.).contains(&(self.target[0] - o.home[0]))
                }) && self.target[1] - start.pos[1] > 320.
                {
                    plans.push((300, self.goomba_rebound(buttons)));
                }
                if self.live(start).is_some_and(|o| o.bhv_name() == "bhvBoo")
                    && self.target[0] - start.pos[0] > 1500.
                {
                    plans.push((360, self.boo_turn(buttons)));
                }
                plans.push((100, self.launch(buttons, false)));
                plans.push((100, self.launch(buttons, true)));
                return plans;
            }
            _ => self.carry(buttons),
        };
        if let Some(o) = self.live(start)
            && o.bhv_name() == "bhvSmallWhomp"
        {
            if self.mode == Board && o.action == 0 && o.pos[0] - start.pos[0] > 900. {
                return vec![(200, self.board_whomp(buttons)), (180, policy)];
            }
            if self.mode == Exit && o.action == 6 && start.pos[1] - o.home[1] < 110. {
                return vec![(160, self.ride_whomp(buttons)), (180, policy)];
            }
        }
        vec![(180, policy)]
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::extra::tech::testkit::obj;
    use obrrt_core::buttons::A_BUTTON;
    use std::sync::Arc;

    fn binding(behavior: &str, mode: &str) -> BoundDirective {
        serde_json::from_value(serde_json::json!({
            "kind":"Inverse::EnemyLure","weight":1,
            "target":{"kind":"Contact","behavior":behavior,"mode":mode,"slot":7,"pos":[0,0,400]}
        }))
        .unwrap()
    }

    #[test]
    fn contact_types_and_slots_are_checked() {
        let mut b = binding("bhvGoomba", "Board");
        assert!(b.validate().is_err());
        b.kind = obrrt_core::target::BoundKind::DynGeo;
        assert!(b.validate().is_ok());
        let mut carry = binding("bhvMips", "Throw");
        carry.actor_slot = Some(9);
        assert!(carry.validate().is_err());
        carry.actor_slot = None;
        carry.kind = b.kind;
        assert!(carry.validate().is_err());
    }

    #[test]
    fn light_carry_tracks_identity_and_release_edges() {
        for name in ["bhvBreakableBoxSmall", "bhvSmallPenguin"] {
            let mut actor = obj(name, 7, [0., 0., 100.], 1, 1);
            let mut s = St {
                objects: Some(Arc::new(vec![actor.clone()])),
                ..Default::default()
            };
            let objective =
                bind(&s, &binding(name, "Throw"), 7, name, Throw, [0., 0., 400.]).unwrap();
            let start = s.clone();
            let pad = |s: &St, forbid| {
                objective.gen0_policies_with_buttons(s, ButtonConstraints::new(forbid, 0).unwrap())
                    [0]
                .1
                .pad(std::slice::from_ref(s), &[])
                .button
            };
            assert_eq!(pad(&s, A_BUTTON), B_BUTTON);
            assert_eq!(pad(&s, A_BUTTON | B_BUTTON), 0);
            s.holding = true;
            s.held_slot = Some(7);
            s.action = ACT_HOLD_WALKING;
            if name == "bhvSmallPenguin" {
                actor.bhv = obrrt_core::bhv_addr("bhvPenguinBaby").unwrap();
                actor.id.bhv = actor.bhv;
                s.objects = Some(Arc::new(vec![actor]));
            }
            let mut mem = Mem::default();
            assert!(matches!(
                objective.eta(&s, &start, &mut mem),
                Eta::Frames(_)
            ));
            assert_eq!(pad(&s, A_BUTTON), 0);
            s.pos[2] = 360.;
            assert_eq!(pad(&s, A_BUTTON), B_BUTTON);
            s.prev_button = B_BUTTON;
            assert_eq!(pad(&s, A_BUTTON), 0);
            s.held_slot = Some(8);
            assert!(matches!(
                objective.eta(&s, &start, &mut Mem::default()),
                Eta::Lost
            ));
            s.held_slot = None;
            s.holding = false;
            s.action = THROWING;
            assert!(!matches!(
                objective.eta(&s, &start, &mut Mem::default()),
                Eta::Done
            ));
            assert!(matches!(objective.eta(&s, &start, &mut mem), Eta::Done));
        }
    }

    #[test]
    fn lead_translates_and_rotates_across_yaw_wrap() {
        let mut prev = obj("bhvTTCCog", 7, [0.; 3], 1, 1);
        prev.yaw = 0xe000;
        let mut now = prev.clone();
        now.yaw = 0x2000;
        now.pos = [10., 4., 0.];
        let aim = super::super::dyngeo::lead(&prev, &now, [10., 4., 100.], 1.);
        assert!(dist(aim, [120., 8., 0.]) < 0.001);
        assert!(
            dist(
                super::super::dyngeo::lead(&prev, &now, [10., 4., 100.], 0.5),
                [85.71068, 6., 70.71068]
            ) < 0.001
        );
    }
}
