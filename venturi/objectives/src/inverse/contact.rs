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
    /// Walk in front of the Goomba along the home-to-exit axis. Outside
    /// its normal chase radius, turn back for contact as invincibility
    /// expires. This seeds the approach only. Launch still requires the
    /// real stomp and landing, and the ordinary launch plans stay available.
    fn escort(self, buttons: ButtonConstraints) -> PadPolicy {
        const CHASE_RADIUS: f32 = 1000.;
        const LEAD: f32 = 285.;
        PadPolicy::new(move |states, _| {
            let s = states.last().unwrap();
            let Some(o) = self.live(s) else {
                return buttons.apply(GamePad::default());
            };
            let [dx, _, dz] = sub(self.target, o.home);
            let length = dx.hypot(dz).max(1.);
            let forward = [dx / length, 0., dz / length];
            let from_home = obrrt_core::target::dot(sub(o.pos, o.home), forward);
            let ahead = obrrt_core::target::dot(sub(s.pos, o.pos), forward);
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
                let bias = scale(cross, 11. / cross[0].hypot(cross[2]).max(11.));
                add(
                    add(add(o.pos, scale(vel, ticks)), scale(forward, 43.)),
                    bias,
                )
            };
            if s.action == 0x0c00_0232
                || (s.invinc_timer > ((s.hdist(o.pos) - 65.) / 14.).round().clamp(1., 14.) as i16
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
                if m.flags == 1
                    && (s.action == GRABBED
                        || (s.action == solver::ROLLOUT && s.vel[1] > m.f[0] as f32 + 8.))
                {
                    m.flags = 2;
                }
                m.f[0] = s.vel[1] as f64;
                if m.flags != 2 {
                    m.flags = u32::from(
                        s.action == solver::ROLLOUT
                            && actor.is_some_and(|o| dist(o.pos, s.pos) < 500.),
                    );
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
                    plans.push((300, self.escort(buttons)));
                }
                plans.push((100, self.launch(buttons, false)));
                plans.push((100, self.launch(buttons, true)));
                return plans;
            }
            _ => self.carry(buttons),
        };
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
