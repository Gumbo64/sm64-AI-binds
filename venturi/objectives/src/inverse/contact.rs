//! Contact objectives track one live actor through a controller sequence.
use super::{dynamic, edge, solver};
use crate::extra::tech::hyperbuild::{
    ACT_HOLD_HEAVY_IDLE, ACT_HOLD_HEAVY_WALKING, ACT_HOLD_IDLE, ACT_HOLD_WALKING,
};
use crate::extra::tech::pause_dir::Pause;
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

/// Play a calibrated contact sequence, relative to a physical handoff.
/// Each run is (duration, buttons, raw stick X, raw stick Y). The raw
/// magnitudes matter for walking bumps and for the turn into the dive.
pub(super) fn contact_pad(mut tick: usize, runs: &[(usize, u16, i8, i8)]) -> GamePad {
    for &(duration, button, x, y) in runs {
        if tick < duration {
            return GamePad::new(button, x, y);
        }
        tick -= duration;
    }
    GamePad::default()
}

const OUTWARD_LIMIT: usize = 900;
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
    lip: Option<Point>,
}

pub(super) fn bind(
    s: &St,
    mem: &[u8],
    b: &BoundDirective,
    slot: u16,
    behavior: &str,
    mode: ContactMode,
    target: Point,
) -> Option<Box<dyn Objective>> {
    if slot == u16::MAX {
        return TransferGoal::bind(s, behavior, mode, target, b.weight);
    }
    let o = s
        .objects()
        .iter()
        .find(|o| o.slot == slot && o.bhv_name() == behavior)?;
    let lip = if mode == Launch
        && behavior == "bhvGoomba"
        && o.home[1] == target[1]
        && target[1] > s.pos[1] + 200.
        && s.hdist(target) > 1000.
    {
        Contact::upper_edge(s.pos, target, &obrrt_core::geo::read_floors(mem).0)
    } else {
        None
    };
    let range = if mode == Launch && behavior == "bhvGoombaTripletSpawner" {
        if s.objects()
            .iter()
            .filter(|a| Contact::child(a, o.pos))
            .count()
            != 3
        {
            return None;
        }
        3100.
    } else if lip.is_some() {
        2400.
    } else {
        1600.
    };
    if s.held_slot != Some(slot) && (s.holding || dist(s.pos, o.pos) > range) {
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
        lip,
    }))
}

impl Contact {
    /// Project the landing onto the exposed edge facing the lower runway.
    fn upper_edge(start: Point, target: Point, floors: &[obrrt_core::geo::Tri]) -> Option<Point> {
        let delta = sub(start, target);
        let axis = if delta[0].abs() > delta[2].abs() {
            0
        } else {
            2
        };
        let dir = delta[axis].signum();
        let supported = |p: Point| {
            obrrt_core::geo::floor_below(floors, p[0], p[2], target[1] + 1.)
                .is_some_and(|h| (h - target[1]).abs() < 1.)
        };
        if !supported(target) {
            return None;
        }
        floors
            .iter()
            .filter(|t| t.n[1] > 0.99)
            .flat_map(|t| t.v)
            .filter_map(|v| {
                let d = (v[axis] - target[axis]) * dir;
                if (v[1] - target[1]).abs() > 1. || !(100. ..500.).contains(&d) {
                    return None;
                }
                let mut p = target;
                p[axis] = v[axis] - dir * 5.;
                if !supported(p) {
                    return None;
                }
                p[axis] += dir * 10.;
                if supported(p) {
                    return None;
                }
                p[axis] = v[axis];
                Some(p)
            })
            .min_by(|a, b| dist(*a, target).total_cmp(&dist(*b, target)))
    }

    /// A patrol beyond its home leash can only hop at a walk-timer turn.
    /// Run and brake across the lower deck to vary dust RNG. Cut back on
    /// the final approach, leaving a full dive and rollout to meet the drop.
    fn outward(self, buttons: ButtonConstraints, lip: Point) -> PadPolicy {
        use obrrt_core::target::dot;
        let [dx, _, dz] = sub(lip, self.target);
        let out = scale([dx, 0., dz], 1. / dx.hypot(dz));
        let side = [-out[2], 0., out[0]];
        let x = move |p| dot(sub(p, lip), out);
        let z = move |p| dot(sub(p, lip), side);
        let p = move |x, z| add(lip, add(scale(out, x), scale(side, z)));
        PadPolicy::new(move |states, _| {
            let s = states.last().unwrap();
            let idle = buttons.apply(GamePad::default());
            let Some(o) = self.live(s) else { return idle };
            let gap = -x(o.pos);
            let mut button = 0;
            if s.pos[1] > lip[1] - 100. {
                let (a, b) = crate::moves::stick_dir(s, s.yaw as f32 * RAD + std::f32::consts::PI);
                return buttons.apply(GamePad::new(0, a, b));
            }
            let aim = if gap > 386. {
                return idle;
            } else if gap >= 290. {
                if x(s.pos) <= 1280. {
                    p(1300., 50.)
                } else if s.forward_vel < 15. {
                    p(1100., -450.)
                } else {
                    return idle;
                }
            } else if gap > 30. {
                if x(s.pos) > 1580. {
                    return idle;
                }
                p(1700., 50.)
            } else if z(s.pos) > -330. && dot(s.vel, side) <= 0. {
                p(1650., -850.)
            } else {
                let prev = states.iter().rev().nth(1).and_then(|q| self.live(q));
                let yaw = o.yaw as f32 * RAD;
                let outward = dot([yaw.sin(), 0., yaw.cos()], out) > 0.;
                // A repeated hop gains one unit on its last rising tick.
                let apex = o.action == 2
                    && o.pos[1] > lip[1] + 60.
                    && outward
                    && prev.is_some_and(|a| a.pos[1] + 1. >= o.pos[1]);
                let falling = o.pos[1] < lip[1] && prev.is_some_and(|a| a.pos[1] > o.pos[1]);
                if s.prev_button & B_BUTTON == 0
                    && ((s.action == solver::WALKING && s.forward_vel >= 29. && apex)
                        || (s.action == solver::DIVE_SLIDE && falling))
                {
                    button = B_BUTTON;
                }
                // Stay outside the chase radius until the enemy drops below
                // rollout height, then close the lateral gap.
                if matches!(s.action, DIVE | solver::DIVE_SLIDE | solver::ROLLOUT) {
                    add(o.pos, scale(side, 200.))
                } else {
                    o.pos
                }
            };
            let (a, b) = crate::moves::camera_stick(s, aim);
            buttons.apply(GamePad::new(button, a, b))
        })
    }
    fn live<'a>(&self, s: &'a St) -> Option<&'a Obj> {
        s.objects().iter().find(|o| {
            // Picking up a baby penguin switches its behavior in place.
            let penguin = s.held_slot == Some(self.slot)
                && o.id.home == self.id.home
                && o.bhv_name() == "bhvPenguinBaby"
                && obrrt_core::bhv_name(self.id.bhv) == Some("bhvSmallPenguin");
            o.slot == self.slot
                && (o.id == self.id
                    || penguin
                    || (self.mode == Launch
                        && o.bhv == self.id.bhv
                        && o.bhv_name() == "bhvScuttlebug"))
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
        let recover = Pause::DiveRecover.pad_overlay_with_buttons(buttons);
        PadPolicy::new(move |states, pads| {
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
                // Keep steering toward the lip while DiveRecover owns the
                // button edges from the initial dive through the rollout.
                if let Some(overlay) = &recover
                    && let Some(j) = (t..states.len()).rev().take(5).find(|&j| {
                        let q = &states[j];
                        q.action == solver::FREEFALL
                            && q.pos[0] > x + 110.
                            && Pause::DiveRecover.base_criteria(q)
                    })
                {
                    let (sx, sy) = crate::moves::camera_stick(s, aim);
                    let steer = GamePad::new(0, sx, sy);
                    let b = overlay.pad(&states[j..], &pads[j..], steer).button;
                    return buttons.apply(GamePad::new(b, sx, sy));
                }
                let b = if s.action == solver::FREEFALL && s.prev_button & B_BUTTON == 0 {
                    B_BUTTON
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
    /// Bring two Goombas together just inside their chase disks. A collision
    /// locks the outgoing actor into a slow turn past the normal home limit.
    /// Use the knockback recovery to arc back into a full-speed dive.
    fn paired_escort(self, buttons: ButtonConstraints, home: Point, mate: Point) -> PadPolicy {
        use obrrt_core::target::dot;
        let spacing = dist(home, mate);
        let side = scale(sub(home, mate), spacing.recip());
        let normal = [-side[2], 0., side[0]];
        let forward = scale(normal, dot(normal, sub(self.target, home)).signum());
        let along = move |p| dot(sub(p, home), forward);
        let aim = move |x, z| add(add(home, scale(side, x)), scale(forward, z));
        PadPolicy::new(move |states, _| {
            let s = states.last().unwrap();
            let mut b = 0;
            let target = if !states
                .iter()
                .any(|q| self.live(q).is_some_and(|a| along(a.pos) > 1200.))
            {
                aim(-spacing * 0.25, 875.)
            } else if !states
                .iter()
                .any(|q| q.health < states[0].health && (0. ..375.).contains(&along(q.pos)))
            {
                aim(-50., 275.)
            } else {
                // A straight reversal triggers braking. Turn across the lane
                // first, then align the dive and release B before the slide.
                let speed = dot(s.vel, forward);
                if speed < 8. && s.forward_vel > 20. {
                    let dir = add(scale(side, 1.1f32.sin()), scale(forward, 1.1f32.cos()));
                    let (x, y) = crate::moves::stick_dir(s, dir[0].atan2(dir[2]));
                    return buttons.apply(GamePad::new(0, x, y));
                }
                if (s.action == solver::WALKING && speed > 30. && along(s.pos) > 487.)
                    || s.action == solver::DIVE_SLIDE
                {
                    b = B_BUTTON;
                }
                aim(160., along(self.target) - 10.)
            };
            let (x, y) = crate::moves::camera_stick(s, target);
            buttons.apply(GamePad::new(b, x, y))
        })
    }
    /// A Scuttlebug rehomes after each knockback. Stop inside its 1000-unit
    /// chase disk, then advance from the new home. Once the exit is in
    /// range, retreat across the chase boundary and roll into its next hop.
    fn scuttlebug_lure(self, buttons: ButtonConstraints, home: Point) -> PadPolicy {
        let lead = 940f32;
        let depth = 1940.;
        let offset = 330.;
        PadPolicy::new(move |states, _| {
            let s = states.last().unwrap();
            let Some(o) = self.live(s) else {
                // Brake across the step until the bounce clears the lip.
                let (x, y) = if s.pos[1] >= self.target[1] {
                    crate::moves::camera_stick(s, self.target)
                } else {
                    crate::moves::stick_dir(s, s.yaw as f32 * RAD + 2.25)
                };
                return buttons.apply(GamePad::new(0, x, y));
            };
            let dir0 = sub(self.target, home);
            let forward = scale(dir0, 1. / dir0[0].hypot(dir0[2]));
            let side = [forward[2], 0., -forward[0]];
            let point = |dx, dz| add(self.target, add(scale(forward, dz), scale(side, dx)));
            let dist = |q: &St| obrrt_core::target::dot(sub(self.target, q.pos), forward);
            if obrrt_core::target::dot(sub(self.target, o.home), forward) < 700. {
                let back = states
                    .iter()
                    .rev()
                    .take_while(|q| self.live(q).is_some_and(|a| a.home == o.home))
                    .any(|q| dist(q) > depth);
                let aim = if !back {
                    point(-650., -depth - 200.)
                } else {
                    point(offset, -140.)
                };
                let (x, y) = crate::moves::camera_stick(s, aim);
                let dive = back
                    && s.action == solver::WALKING
                    && s.forward_vel >= 27.
                    && s.hdist(aim) < 1340.;
                let roll = s.action == solver::DIVE_SLIDE;
                return buttons.apply(GamePad::new(if dive || roll { B_BUTTON } else { 0 }, x, y));
            }
            let d = sub(self.target, o.home);
            let dir = scale(d, 1. / d[0].hypot(d[2]).max(1.));
            let aim = add(o.home, scale(dir, lead.min(d[0].hypot(d[2]) - 180.)));
            let (x, y) = if s.hdist(aim) < (s.forward_vel.max(0.).powi(2) / 8. + 35.) {
                (0, 0)
            } else {
                crate::moves::camera_stick(s, aim)
            };
            buttons.apply(GamePad::new(0, x, y))
        })
    }
    /// A triplet's slots depend on allocation order. Resolve by spawn ring,
    /// then wait for the children to span the gap in projection order.
    fn triplet(self, buttons: ButtonConstraints, origin: Point, start: Point) -> PadPolicy {
        use obrrt_core::target::dot;
        let [dx, _, dz] = sub(self.target, start);
        let forward = if dx.abs() > dz.abs() {
            [dx.signum(), 0., 0.]
        } else {
            [0., 0., dz.signum()]
        };
        let side = [forward[2], 0., -forward[0]];
        let along = move |p| dot(sub(p, origin), forward);
        let across = move |p| dot(sub(p, origin), side);
        let point = move |x, z| add(origin, add(scale(side, x), scale(forward, z)));
        let yaw = forward[0].atan2(forward[2]);
        PadPolicy::new(move |states, _| {
            let s = states.last().unwrap();
            let z = along(s.pos);
            let mut children: Vec<_> = s
                .objects()
                .iter()
                .filter(|o| Self::child(o, origin))
                .collect();
            children.sort_by(|a, b| along(a.home).total_cmp(&along(b.home)));
            let gate = matches!(children.as_slice(),[near,mid,far] if across(near.pos)>350.
                && (-681. .. -600.).contains(&along(near.pos)) && along(mid.pos)<200. && along(far.pos)>730.);
            let run = gate
                || z > -2000.
                || states
                    .iter()
                    .rev()
                    .take(130)
                    .any(|q| dot(q.vel, side) > 4. && along(q.pos) > -2500.);
            let (x, y) = if !run {
                let wait = point(256., -2271.);
                if s.hdist(wait) < s.forward_vel.max(0.).powi(2) / 8. + 35. {
                    (0, 0)
                } else {
                    crate::moves::camera_stick(s, wait)
                }
            } else if z < -2026. {
                // Accelerate sideways and round the turn without braking.
                let aim = if across(s.pos) < 526. && z < -2150. {
                    point(856., -2551.)
                } else if dot(s.vel, forward) < 5. && z < -2150. {
                    add(s.pos, add(scale(side, 300.), scale(forward, 150.)))
                } else {
                    point(436., -501.)
                };
                crate::moves::camera_stick(s, aim)
            } else {
                // Preserve speed to the first bounce. Brake laterally for
                // the shorter second arc, then straighten over the last actor.
                let gap = |i: usize| children.get(i).map_or(0., |a| along(a.pos) - z);
                let angle = if z > 500. {
                    if gap(children.len().saturating_sub(1)) < -20. {
                        0.
                    } else {
                        -0.68
                    }
                } else if z > 100. {
                    -1.22
                } else if gap(1) < 250. {
                    -0.8
                } else if gap(0) < 150. {
                    0.
                } else {
                    0.14
                };
                crate::moves::stick_dir(s, yaw + angle)
            };
            let attack = run
                && (s.action == solver::WALKING && z > -2080. && s.forward_vel > 29.
                    || s.action == solver::DIVE_SLIDE);
            buttons.apply(GamePad::new(if attack { B_BUTTON } else { 0 }, x, y))
        })
    }
    fn child(o: &Obj, origin: Point) -> bool {
        o.bhv_name() == "bhvGoomba" && (dist(o.home, origin) - 500.).abs() < 3.
    }
    /// Approach in the outward quadrant to grow the Snufit, retreat
    /// outside its pursuit radius, then dive back as it returns home.
    fn snufit_launch(self, buttons: ButtonConstraints, home: Point, start: Point) -> PadPolicy {
        use obrrt_core::target::dot;
        let [dx, _, dz] = sub(self.target, start);
        let forward = if dx.abs() > dz.abs() {
            [dx.signum(), 0., 0.]
        } else {
            [0., 0., dz.signum()]
        };
        let side = [forward[2], 0., -forward[0]];
        let z = move |p| dot(sub(p, home), forward);
        let x = move |p| dot(sub(p, home), side);
        let p = move |x, z| add(home, add(scale(side, x), scale(forward, z)));
        let offset = 935.;

        PadPolicy::new(move |states, pads| {
            let s = states.last().unwrap();
            if let Some(j) = states
                .iter()
                .position(|q| q.action == solver::ROLLOUT && q.vel[1] == 10.)
            {
                use crate::extra::tech::pause_dir::Pause;
                let start = &states[j];
                // Three live ticks to descent. Object Y uses the pre-step
                // timer. START commits one of those ticks, leaving n-1 frozen.
                let phase = start.global_timer.wrapping_add(2).wrapping_mul(4000) & 65535;
                let ticks = (65536 - phase + 2000) / 4000;
                // Skip to the next apex if the menu cannot close in time.
                let frozen = if ticks < 3 {
                    (131072 - phase + 2000) / 4000
                } else {
                    ticks
                };
                let gt_mod = if frozen == 15 { 15 } else { 16 };
                let d = Pause::GtPhase {
                    gt_mod,
                    target_rem: start.global_timer.wrapping_add(frozen + 1) % gt_mod,
                };
                if d.base_criteria(start)
                    && d.eta(s, start, &mut Mem::default()) != Eta::Done
                    && states[j..].iter().skip(1).all(|q| q.play_mode == 2)
                    && let Some(overlay) = d.pad_overlay_with_buttons(buttons)
                {
                    return overlay.pad(&states[j..], &pads[j..], GamePad::default());
                }
            }
            let Some(i) = states
                .iter()
                .position(|q| self.live(q).is_some_and(|a| x(a.pos) > 0. && z(a.pos) > 0.))
            else {
                return buttons.apply(GamePad::default());
            };
            let past = &states[i..];
            let turn = past.iter().position(|q| z(q.pos) > -550.);
            let mut b = 0;
            let aim = if let Some(t) = turn {
                if !past[t..].iter().any(|q| x(q.pos) < -480.) {
                    p(-750., -700.)
                } else if z(s.pos) > -offset && !past[t..].iter().any(|q| z(q.pos) < -offset) {
                    p(-480., -1320.)
                } else if dot(s.vel, forward) < 5. && z(s.pos) < -900. {
                    if dot(s.vel, forward) < -20. {
                        p(20., -1200.)
                    } else {
                        p(20., -900.)
                    }
                } else {
                    if s.action == solver::WALKING
                        && s.forward_vel > 29.
                        && dot(s.vel, forward) > 28.
                        && z(s.pos) > -offset
                        || s.action == solver::DIVE_SLIDE
                    {
                        b = B_BUTTON;
                    }
                    if s.pos[1] > home[1] + 50. {
                        self.target
                    } else {
                        p(-40., 100.)
                    }
                }
            } else {
                p(-10., -250.)
            };
            let (x, y) = crate::moves::camera_stick(s, aim);
            buttons.apply(GamePad::new(b, x, y))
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
    // The patrol can spend hundreds of ticks outside the run-up window.
    // Preserve the entire feedback policy across that zero-progress wait.
    fn fixed(&self) -> Option<obrrt_core::Budget> {
        self.lip.map(|lip| obrrt_core::Budget::Policy {
            limit: OUTWARD_LIMIT,
            policy: self.outward(ButtonConstraints::default(), lip),
        })
    }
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
                    m.flags = u32::from(
                        airborne
                            && actor.is_some_and(|o| {
                                if o.bhv_name() == "bhvGoombaTripletSpawner" {
                                    s.objects()
                                        .iter()
                                        .any(|a| Self::child(a, o.pos) && dist(a.pos, s.pos) < 250.)
                                } else {
                                    dist(o.pos, s.pos) < 500.
                                }
                            }),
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
                if let Some(lip) = self.lip {
                    plans.push((OUTWARD_LIMIT, self.outward(buttons, lip)));
                }
                if let Some(o) = self.live(start)
                    && o.bhv_name() == "bhvGoombaTripletSpawner"
                {
                    plans.push((2340, self.triplet(buttons, o.pos, start.pos)));
                }
                if let Some(o) = self.live(start)
                    && o.bhv_name() == "bhvGoomba"
                    && start.hdist(self.target) > 1800.
                    && self.target[1] > start.pos[1] + 150.
                {
                    if start.hdist(o.home) < 1200.
                        && let Some(mate) = start.objects().iter().find(|a| {
                            a.bhv_name() == "bhvGoomba"
                                && a.home[1] == o.home[1]
                                && (200. ..1000.).contains(&dist(a.home, o.home))
                        })
                    {
                        plans.push((250, self.paired_escort(buttons, o.home, mate.home)));
                    } else if start.hdist(o.home) < 1000. {
                        plans.push((2250, self.escort(buttons)));
                    }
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
                if let Some(o) = self.live(start)
                    && o.bhv_name() == "bhvScuttlebug"
                    && start.hdist(self.target) > 2000.
                {
                    plans.push((750, self.scuttlebug_lure(buttons, o.home)));
                }
                if let Some(o) = self.live(start)
                    && o.bhv_name() == "bhvSnufit"
                    && start.hdist(self.target) > 1300.
                {
                    plans.push((260, self.snufit_launch(buttons, o.home, start.pos)));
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

// A Contact with the wildcard slot opts into a behavior-selected transfer.
// Resolve once, then retain the actual slot and behavior across pickup (which
// can change oHome) and reject a coin/respawner reusing the same slot.
#[derive(Clone, Copy, Debug, PartialEq)]
enum Transfer {
    Skim,
    Bulldoze,
    Wake,
    Heavy,
    Clip,
    Fling,
}

#[derive(Clone, Copy)]
struct TransferGoal {
    maneuver: Transfer,
    actor: u16,
    behavior: &'static str,
    bomb: Option<u16>,
    target: Point,
    weight: f64,
}

fn nearest<'a>(s: &'a St, behavior: &str, range: f32) -> Option<&'a Obj> {
    s.objects()
        .iter()
        .filter(|o| o.bhv_name() == behavior && dist(o.pos, s.pos) <= range)
        .min_by(|a, b| dist(a.pos, s.pos).total_cmp(&dist(b.pos, s.pos)))
}

fn actor<'a>(s: &'a St, slot: u16, behavior: &str) -> Option<&'a Obj> {
    s.objects()
        .iter()
        .find(|o| o.slot == slot && o.bhv_name() == behavior)
}

fn drive(s: &St, dx: f32, dz: f32, mag: f32, button: u16) -> GamePad {
    let angle = (dx as f64).atan2(dz as f64) - s.cam_yaw as f64 * std::f64::consts::TAU / 65536.;
    GamePad::new(
        button,
        (mag as f64 * angle.sin()).round() as i8,
        (-mag as f64 * angle.cos()).round() as i8,
    )
}
fn turn_error(s: &St, yaw: i16) -> u16 {
    s.yaw.wrapping_sub(yaw).unsigned_abs()
}

fn approach_grab(s: &St, o: &Obj, slow: f32, reach: f32, speed: f32, mag: f32) -> GamePad {
    let [dx, _, dz] = sub(o.pos, s.pos);
    let d = dx.hypot(dz);
    if d > slow {
        drive(s, dx, dz, 127., 0)
    } else if d > reach && s.forward_vel <= speed {
        drive(s, dx, dz, mag, 0)
    } else if d <= reach
        && s.forward_vel < 24.
        && matches!(
            s.action,
            0x0c400201 | solver::WALKING | 0x04000445 | 0x0400044a | 0x0c00023d
        )
    {
        drive(s, dx, dz, 60., B_BUTTON)
    } else {
        GamePad::default()
    }
}

impl TransferGoal {
    fn bind(
        s: &St,
        behavior: &str,
        mode: ContactMode,
        target: Point,
        weight: f64,
    ) -> Option<Box<dyn Objective>> {
        use Transfer::*;
        let maneuver = match (behavior, mode) {
            ("bhvBobomb", Pound) => Skim,
            ("bhvGoomba", Launch) => Bulldoze,
            ("bhvChuckya", Launch) => Wake,
            ("bhvChuckya", Throw) => Heavy,
            ("bhvChuckya", AirThrow) => Clip,
            ("bhvHeaveHo", Launch) => Fling,
            _ => return None,
        };
        let o = nearest(s, behavior, 4000.)?;
        let bomb = if maneuver == Bulldoze {
            Some(nearest(s, "bhvBobomb", 2200.)?.slot)
        } else {
            None
        };
        let goal = Self {
            maneuver,
            actor: o.slot,
            behavior: o.bhv_name(),
            bomb,
            target,
            weight,
        };
        goal.base_criteria(s)
            .then(|| Box::new(goal) as Box<dyn Objective>)
    }
    fn live(self, s: &St) -> Option<&Obj> {
        actor(s, self.actor, self.behavior)
    }
    fn policy(self, buttons: ButtonConstraints) -> PadPolicy {
        PadPolicy::new(move |states, _| {
            let s = states.last().unwrap();
            let pad = match self.maneuver {
                Transfer::Skim => self.skim(states, s),
                Transfer::Bulldoze => self.bulldoze(states, s),
                Transfer::Wake => self.wake(states, s),
                _ => self.lift(states, s),
            };
            buttons.apply(pad)
        })
    }

    // The target is the departure corner. Stage just inside the edge,
    // accounting for the lateral push on the first free bomb update.
    fn skim(self, states: &[St], s: &St) -> GamePad {
        let [cliff, floor, edge] = self.target;
        let [x, y, z] = s.pos;
        let idle = GamePad::default();
        let full = |a, b| drive(s, a, b, 127., 0);
        let bomb = self.live(s);
        let dz = z - edge;
        let dx = x - cliff;
        if states.iter().any(|p| p.action == GROUND_POUND) && y == floor && s.floor_y == floor {
            if s.holding {
                return if s.action == 0x0c00023e {
                    drive(s, 0., 1., 12., 0)
                } else {
                    idle
                };
            }
            // Clear the blast before turning inland.
            if bomb.is_none() && states.iter().rev().take(8).all(|p| self.live(p).is_none()) {
                return full(-0.3, 1.);
            }
            return if s.forward_vel > 0.05 && turn_error(s, -16384) > 12000 {
                idle
            } else {
                full(-1., 0.05)
            };
        }
        let Some(o) = bomb else { return idle };
        if s.holding
            && o.action == 3
            && matches!(
                s.action,
                DIVE | 0x385 | 0x04000471 | solver::FREEFALL | GROUND_POUND
            )
        {
            if s.action == DIVE {
                return full(0.85, 1.);
            }
            if dx <= 0. {
                let pound = y <= floor - 111. && !states.iter().any(|p| p.action == GROUND_POUND);
                return drive(
                    s,
                    -1.,
                    if dz < 94. { 4.2 } else { 0.15 },
                    127.,
                    if pound { Z_TRIG } else { 0 },
                );
            }
            let inward = if s.action == 0x385 {
                if dz < 1. { 0.16 } else { -0.10 }
            } else if dx <= 436. {
                if s.floor_y != floor {
                    3.8
                } else if dx <= 76. {
                    return idle;
                } else if dz > 2. {
                    -0.1
                } else {
                    0.35
                }
            } else if s.floor_y == floor {
                if dz > 1.5 {
                    -0.35
                } else if dz > 0.6 {
                    -0.05
                } else {
                    0.16
                }
            } else if y <= floor - 12. || dz < -1.8 {
                0.85
            } else if dz < -1. {
                0.45
            } else {
                0.16
            };
            return full(-1., inward);
        }
        if o.action == 3 {
            if s.holding {
                return idle;
            }
            // Timer four is the last opportunity to dive into the growing hitbox.
            return if o.timer < 3 {
                full(
                    1.,
                    if o.timer == 0 && dz > 1.2 {
                        -0.15
                    } else {
                        0.064
                    },
                )
            } else {
                drive(s, 0.85, 1., 127., if o.timer == 4 { B_BUTTON } else { 0 })
            };
        }
        let drop_x = cliff + 1456.;
        if !s.holding {
            if states.iter().any(|p| p.holding) {
                return idle;
            }
            if o.pos[2] <= edge + 379. || o.action == 2 && o.timer >= 51 {
                return approach_grab(s, o, 450., 135., 14., 80.);
            }
            let aim = if o.action == 2 {
                [(drop_x - 220.).min(o.pos[0] + 40.), floor, edge + 179.]
            } else {
                o.behind(-220.)
            };
            return if s.hdist(aim) < 35. {
                idle
            } else {
                full(aim[0] - x, aim[2] - z)
            };
        }
        if s.action == 0x383 {
            return idle;
        }
        let error = dz - 15.6;
        let v = s.vel[2].abs();
        let brake = v * (v + 1.) * 0.5;
        if error > 10. {
            return if brake + 18. >= error {
                idle
            } else {
                drive(s, 0., -1., if error > 55. { 127. } else { 65. }, 0)
            };
        }
        if error.abs() > 0.6 {
            if brake + 1.2 >= error.abs() && s.forward_vel > 0.05 {
                return idle;
            }
            return drive(
                s,
                0.,
                -error.signum(),
                if error.abs() > 4. {
                    40.
                } else if error.abs() > 1.5 {
                    28.
                } else {
                    18.
                },
                0,
            );
        }
        if turn_error(s, 16384) > 100 {
            return if s.forward_vel < 0.5
                && states
                    .iter()
                    .rev()
                    .nth(1)
                    .is_some_and(|p| p.forward_vel <= 0.05)
            {
                drive(s, 1., 0., 24., 0)
            } else {
                idle
            };
        }
        let left = drop_x - x;
        if left > 10. && s.forward_vel * (s.forward_vel + 1.) * 0.5 + 1.5 < left {
            drive(
                s,
                1.,
                0.,
                if left > 85. {
                    127.
                } else if left > 25. {
                    60.
                } else {
                    24.
                },
                0,
            )
        } else {
            idle
        }
    }
    fn bulldoze(self, states: &[St], s: &St) -> GamePad {
        let [x, y, z] = s.pos;
        let [wall, top, _] = self.target;
        let idle = GamePad::default();
        let full = |a, b| drive(s, a, b, 127., 0);
        if y == top && s.floor_y == top {
            return if x > wall - 146. {
                drive(s, -1., 0., 90., 0)
            } else {
                idle
            };
        }
        let Some(g) = self.live(s) else {
            return full(-1., 0.);
        };
        let [gx, _, gz] = g.pos;
        let dx = x - gx;
        let dz = gz - z;
        let Some(bomb_slot) = self.bomb else {
            return idle;
        };
        let bomb = |p: &St| actor(p, bomb_slot, "bhvBobomb").map(|o| (o.action, o.timer));
        let Some(held) = states.iter().position(|p| p.holding) else {
            let Some(b) = actor(s, bomb_slot, "bhvBobomb") else {
                return idle;
            };
            // On the outgoing arc, allow one lure run before the near-side pickup.
            if !states.iter().any(|p| p.pos[2] > g.home[2] - 550.)
                && !(b.pos[0] <= b.home[0] - 82.
                    && b.pos[2] > b.home[2]
                    && b.pos[2] < b.home[2] + 120.)
            {
                return idle;
            }
            if states
                .iter()
                .rev()
                .any(|p| self.live(p).is_some_and(|o| o.pos[0] <= o.home[0] - 1121.))
            {
                return approach_grab(s, b, 260., 125., 16., 95.);
            }
            let mut tz = gz.clamp(g.home[2] - 301., g.home[2] + 249.);
            if dx > -120. && dz.abs() < 160. {
                tz = gz + if dz >= 0. { -240. } else { 240. }
            }
            let d = (-dx - 210.).hypot(tz - z);
            return drive(
                s,
                -dx - 210.,
                tz - z,
                if d > 120. { 127. } else { d.floor().max(35.) },
                0,
            );
        };
        let carrying = &states[held..];
        if s.action == 0x383 {
            return idle;
        }
        let Some(boost) = carrying
            .iter()
            .position(|p| bomb(p).is_some_and(|(a, _)| a == 3))
        else {
            // Swing behind once, then lock the push axis using Mario's lateral error.
            let behind = |p: &St| self.live(p).is_some_and(|o| p.pos[0] >= o.pos[0] + 125.);
            if !carrying.iter().any(behind) {
                let side = if gz < g.home[2] - 451. {
                    1.
                } else if gz > g.home[2] + 449. {
                    -1.
                } else if z >= gz {
                    1.
                } else {
                    -1.
                };
                return full(185. - dx, if dx < 45. { dz + side * 140. } else { dz });
            }
            if !carrying.iter().any(|p| {
                turn_error(p, -16384) <= 3500
                    && self.live(p).is_some_and(|o| {
                        (p.pos[2] - o.pos[2]).abs() <= 24. && p.pos[0] > o.pos[0] + 15.
                    })
            }) {
                return full(
                    if dz.abs() > 50. { -0.45 } else { -1. },
                    (dz / 80.).clamp(-1.6, 1.6),
                );
            }
            return full(-1., (dz * 0.012).clamp(-0.22, 0.22));
        };
        let ride = &carrying[boost..];
        if !ride.iter().any(|p| p.action == ACT_HOLD_IDLE) {
            return drive(
                s,
                -1.,
                0.,
                127.,
                if !s.holding && bomb(s) == Some((3, 0)) {
                    B_BUTTON
                } else {
                    0
                },
            );
        }
        if s.holding {
            return full(1., 0.);
        }
        if let Some(b) = actor(s, bomb_slot, "bhvBobomb") {
            return full(
                1.,
                if s.hdist(b.pos) < 280. {
                    if z >= b.pos[2] { 0.6 } else { -0.6 }
                } else {
                    dz * 0.004
                },
            );
        }
        if ride.iter().rev().take(5).any(|p| bomb(p).is_some()) {
            return full(1., 0.);
        }
        let dive = 1100.;
        if !ride.iter().any(|p| {
            self.live(p)
                .is_some_and(|o| p.pos[0] - o.pos[0] >= dive + 40.)
        }) {
            return full(1., (dz + 165.) * 0.005);
        }
        if ride.iter().any(|p| p.action == DIVE) {
            if g.action == 102 {
                return full(-1., 0.);
            }
            let press = matches!(s.action, solver::DIVE_SLIDE | solver::ROLLOUT);
            return drive(
                s,
                (-dx).min(-200.),
                dz * 1.4,
                127.,
                if press { B_BUTTON } else { 0 },
            );
        }
        // Limit the yaw lead so a fast U-turn does not enter braking.
        if turn_error(s, ((-dx).atan2(dz) / RAD) as i16) > 10000 {
            let angle = (s.yaw as f32 + 10000.) * RAD;
            return full(angle.sin(), angle.cos());
        }
        let press = s.action == solver::WALKING
            && s.forward_vel >= 29.1
            && turn_error(s, -16384) < 3500
            && dx <= dive;
        drive(s, -dx, dz, 127., if press { B_BUTTON } else { 0 })
    }

    fn wake(self, states: &[St], s: &St) -> GamePad {
        let idle = GamePad::default();
        let Some(c) = self.live(s) else { return idle };
        let [x, _, z] = s.pos;
        let lip = self.target[0];
        let offset = x - lip;
        let hz = c.home[2];
        let full = |a, b| drive(s, a, b, 127., 0);
        if states.iter().any(|p| p.action == GRABBED) {
            return idle;
        }
        match s.action {
            0x0800034b | 0x54c => return full(1., 0.),
            0x54d => return idle,
            _ => {}
        }
        if !states.iter().any(|p| p.action == 0x0800034b) {
            if s.floor_y != states[0].pos[1] {
                // Once the wake radius is crossed pull back, even as distance increases.
                return if states.iter().any(|p| p.hdist(c.home) < 1899.5)
                    || states
                        .iter()
                        .rev()
                        .take_while(|p| p.action == solver::FREEFALL)
                        .count()
                        >= 8
                {
                    full(1., 0.15)
                } else {
                    full(-1., 0.35)
                };
            }
            if offset <= 54. && z >= hz - 381. {
                return drive(s, -0.18, 1., 60., 0);
            }
            let (tx, tz) = if offset > 184. {
                (94., hz - 451.)
            } else {
                (12., hz - 341.)
            };
            return drive(
                s,
                tx - offset,
                tz - z,
                if offset < 334. { 60. } else { 127. },
                0,
            );
        }
        if c.pos[0] < lip - 616. {
            return idle;
        }
        match s.action {
            solver::FREEFALL => drive(s, -0.1, 1., 127., B_BUTTON),
            DIVE => full(0.45, 1.),
            solver::DIVE_SLIDE => drive(s, 0.4, 1., 127., B_BUTTON),
            solver::ROLLOUT => full(
                if offset < 24. {
                    1.
                } else if offset > 52. {
                    -0.85
                } else {
                    0.
                },
                0.6,
            ),
            _ => full(
                if c.pos[2] - z <= 480. && s.forward_vel >= 18. {
                    -0.1
                } else {
                    ((0.8 - offset) * 0.02).clamp(-0.14, 0.12)
                },
                1.,
            ),
        }
    }
    fn lift(self, states: &[St], s: &St) -> GamePad {
        let Some(o) = self.live(s) else {
            return GamePad::default();
        };
        // Ten stick pulses prime an escape. The last pulse selects the
        // release direction while the actor spins in 1/32-turn steps.
        if s.action == GRABBED && o.action == 1 && self.maneuver != Transfer::Fling {
            let (start, release) =
                if self.maneuver == Transfer::Heavy || states[0].pos[1] == self.target[1] {
                    (49152, 34816)
                } else {
                    (32768, 18432)
                };
            let spin = states
                .iter()
                .rev()
                .take_while(|p| {
                    p.action == GRABBED && self.live(p).is_some_and(|a| a.yaw as u16 != start)
                })
                .count();
            if spin > 0 && ((spin <= 20 && spin % 2 == 1) || o.yaw as u16 == release) {
                return drive(s, -1., 0., 127., 0);
            }
        }
        if states
            .iter()
            .any(|p| matches!(p.action, GRABBED | 0x010208bd | 0x010208be))
        {
            return GamePad::default();
        }
        if self.maneuver == Transfer::Fling {
            return self.fling(states, s, o);
        }
        let dx = o.pos[0] - s.pos[0];
        let [tx, _, tz] = sub(self.target, s.pos);
        let toward = |a, b, press| drive(s, a, b, 127., if press { B_BUTTON } else { 0 });
        let heavy = self.maneuver == Transfer::Heavy;
        if s.holding {
            if heavy {
                let tz = tz - 31.15;
                if tz > 20. {
                    return toward(tx + 165., tz + 60., false);
                }
                if tx > 0. {
                    return drive(s, 0., 0., 0., B_BUTTON);
                }
                if tx > -5. && s.action == ACT_HOLD_HEAVY_WALKING {
                    return GamePad::default();
                }
                return toward(
                    -1.,
                    if tx < -22. {
                        (tz * 0.24).clamp(-0.35, 0.35)
                    } else {
                        0.
                    },
                    false,
                );
            }
            // For a same-height wall bypass, leave the side of the
            // bridge just before the wall instead of crossing the south lip.
            if states[0].pos[1] == self.target[1] {
                let side = if tz < -95. {
                    ((tx - 8.) / (-tz - 70.)).clamp(-1., 1.)
                } else {
                    0.24
                };
                return toward(side, -1., s.action == HOLD_FREEFALL);
            }
            return toward(
                if tz > -115. {
                    0.
                } else {
                    ((tx - 225.) / 110.).clamp(-1.65, 1.65)
                },
                -1.,
                s.action == HOLD_FREEFALL,
            );
        }
        if heavy && !states.iter().any(|p| p.holding) {
            // Lure a charge across the deck, then approach from behind.
            if dx > -95. {
                return toward(tx + 290., o.home[2] - s.pos[2], false);
            }
            return approach_grab(s, o, 310., 206., 16., 90.);
        }
        if heavy {
            if tx < 0. {
                let error = -tz - 1.;
                if s.forward_vel > 44. && tx > -40. {
                    return toward(-1., -0.25, false);
                }
                if (s.action == HEAVY_THROW && tx < -50.) || s.action == solver::FREEFALL {
                    let side =
                        (4. * error + 0.03 + (s.yaw as f32 * RAD).cos() * (s.forward_vel + 15.))
                            .clamp(0.18, 5.);
                    return toward(-1., -side / 10. - 0.045, true);
                }
                if s.action == solver::DIVE_SLIDE {
                    let outward =
                        ((0.05 - 4. * error - s.vel[2]) / (s.forward_vel * 0.05)).clamp(0., 1.);
                    return toward(-(1. - outward * outward).sqrt(), outward + 0.04, false);
                }
                return toward(-1., 0., false);
            }
            return toward(-1., -0.2, false);
        }
        if states.iter().any(|p| p.holding) {
            return GamePad::default();
        }
        self.light_pickup(states, s, o)
    }
    fn light_pickup(self, states: &[St], s: &St, o: &Obj) -> GamePad {
        // Dodge the first charge to the south and the return charge to the east.
        // The previous throw defines the platform corner.
        let Some(origin) = self.live(&states[0]) else {
            return GamePad::default();
        };
        let base = origin.pos;
        let dz = o.pos[2] - s.pos[2];

        let [x, _, z] = s.pos;
        let walk = |ax: f32, az: f32| {
            let d = ax.hypot(az);
            if d < 24. || d < s.forward_vel * s.forward_vel / 8. + 12. {
                return GamePad::default();
            }
            drive(s, ax, az, if d < 100. { 55. } else { 127. }, 0)
        };
        // Punch across the lip. Resume from pause with a fresh B
        // edge to dive before the pickup becomes a heavy carry.
        if s.action == 0x800380 || s.action == solver::FREEFALL {
            return drive(
                s,
                0.,
                0.,
                0.,
                if s.play_mode == 2 {
                    crate::extra::tech::pausebuf::resume_button(s)
                } else {
                    B_BUTTON
                },
            );
        }
        if states[0].pos[1] == self.target[1] {
            // The actor is already by the rear edge on the bridge.
            // Approach its west side and punch east, across the edge.
            let west = base[0] - 185. - x;
            if west < -35. {
                return walk(west, base[2] - 125. - z);
            }
            if dz < -65. || dz > -43. {
                return walk(west, dz + 53.);
            }
            if s.forward_vel.abs() > 0.5 {
                return GamePad::default();
            }
            if turn_error(s, 12600) > 850 {
                return drive(s, 1., 0.45, 24., 0);
            }
            return drive(s, 0., 0., 0., B_BUTTON | obrrt_core::buttons::START_BUTTON);
        }
        if o.action == 3 && o.timer < 99 {
            return walk(base[0] - 548. - x, base[2] - 213. - z);
        }
        if o.pos[2] > base[2] - 550. && o.yaw as u16 > 32768 {
            return if z > base[2] - 570. {
                drive(s, 0.14, -1., 127., 0)
            } else {
                walk(base[0] - 120. - x, base[2] - 820. - z)
            };
        }
        if o.pos[0] < base[0] - 475. && (o.yaw as u16) <= 24576 {
            return walk(base[0] - 40. - x, base[2] - 780. - z);
        }
        if o.yaw as u16 > 24576 || o.pos[0] < base[0] - 475. {
            return walk(base[0] - 103. - x, base[2] - 830. - z);
        }
        if o.pos[0] > base[0] - 100. && o.pos[2] < base[2] - 900. {
            if dz < -215. {
                return drive(
                    s,
                    if z > base[2] - 786. { -0.47 } else { 0.35 },
                    -1.,
                    if z > base[2] - 786. { 40. } else { 42. },
                    0,
                );
            }
            if s.forward_vel > 0. || s.action == 0x0400044a {
                return GamePad::default();
            }
            if !matches!(s.action, 0xc400201 | 0xc400205) {
                return GamePad::default();
            }
            if s.yaw < 0 {
                return drive(s, 0.57, -1., 16., 0);
            }
            return drive(s, 0., 0., 0., B_BUTTON | obrrt_core::buttons::START_BUTTON);
        }
        GamePad::default()
    }
    // Draw the Heave-Ho past the landing lip, circle behind it, then
    // accelerate into its scoop. Avoid punching below the dive threshold.
    fn fling(self, states: &[St], s: &St, o: &Obj) -> GamePad {
        let [tx, _, tz] = sub(self.target, s.pos);
        let [dx, _, dz] = sub(o.pos, s.pos);
        let lured = |p: &St| {
            self.live(p)
                .is_some_and(|a| a.pos[2] <= self.target[2] + 710.)
        };
        if !states.iter().any(lured) {
            return drive(s, tx - 100., tz + 350., 127., 0);
        }
        if !states
            .iter()
            .skip_while(|p| !lured(p))
            .any(|p| p.pos[2] >= self.target[2] + 2180.)
        {
            return drive(
                s,
                tx + if dz.abs() < 300. { 360. } else { 0. },
                tz + 2300.,
                127.,
                0,
            );
        }
        let attack = s.action == solver::DIVE_SLIDE
            || (s.action == solver::WALKING && s.forward_vel >= 29.1 && dz < 0. && dz >= -1100.);
        drive(
            s,
            dx,
            dz,
            127.,
            if attack && s.prev_button & B_BUTTON == 0 {
                B_BUTTON
            } else {
                0
            },
        )
    }
}

impl Objective for TransferGoal {
    fn kind(&self) -> &'static str {
        "Inverse::EnemyLure"
    }
    fn key(&self) -> String {
        format!(
            "{}:{:?}:{}:{:?}",
            self.kind(),
            self.maneuver,
            self.actor,
            self.target
        )
    }
    fn needs_objects(&self) -> bool {
        true
    }
    fn obj_weight(&self, _: &St) -> f64 {
        self.weight
    }
    fn base_criteria(&self, s: &St) -> bool {
        !s.holding
            && s.health > 0x100
            && s.floor_y == s.pos[1]
            && !s.action_has(obrrt_core::layout::ACT_FLAG_AIR)
            && self.live(s).is_some()
    }
    fn eta(&self, s: &St, start: &St, m: &mut Mem) -> Eta {
        use Transfer::*;
        let expected = self.bomb.unwrap_or(self.actor);
        if s.holding && s.held_slot != Some(expected) {
            return Eta::Lost;
        }
        if s.zone() != start.zone() || s.health <= 0x100 || s.pos[1] < start.pos[1] - 300. {
            return Eta::Lost;
        }
        let [x, y, z] = s.pos;
        let [tx, ty, tz] = self.target;
        let landed = y == s.floor_y && !s.action_has(obrrt_core::layout::ACT_FLAG_AIR);
        let event = match self.maneuver {
            Skim => s.action == GROUND_POUND && s.held_slot == Some(self.actor),
            Bulldoze => s.action == solver::ROLLOUT,
            Wake => s.action == 0x010208bd,
            Heavy => s.action == HEAVY_THROW,
            Clip => s.action == AIR_THROW,
            Fling => s.action == 0x010208be,
        };
        if event {
            m.flags = 1
        }
        if m.flags == 1
            && landed
            && y == ty
            && match self.maneuver {
                Skim => x < tx && z >= tz + 139. && !s.holding && self.live(s).is_none(),
                Bulldoze | Wake => x < tx && s.action == 0x0c400201,
                Heavy => x < tx - 100. && s.action == 0x0c400201,
                Clip if start.pos[1] == ty => z < tz - 190.,
                Clip => z <= tz && (x - tx).abs() <= 400.,
                Fling => z <= tz && (x - tx).abs() <= 800.,
            }
        {
            return Eta::Done;
        }
        if self.live(s).is_none() && m.flags == 0 {
            return Eta::Lost;
        }
        Eta::Frames(if m.flags == 1 {
            1. + frames_for(dist(s.pos, self.target))
        } else {
            200. + frames_for(dist(s.pos, self.target))
        })
    }
    fn fixed(&self) -> Option<obrrt_core::Budget> {
        Some(obrrt_core::Budget::Policy {
            limit: OUTWARD_LIMIT,
            policy: self.policy(ButtonConstraints::default()),
        })
    }
    fn gen0_policies_with_buttons(
        &self,
        _: &St,
        buttons: ButtonConstraints,
    ) -> Vec<(usize, PadPolicy)> {
        vec![(OUTWARD_LIMIT, self.policy(buttons))]
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::extra::tech::testkit::obj;
    use obrrt_core::buttons::A_BUTTON;
    use std::sync::Arc;

    #[test]
    fn behavior_transfer_follows_selected_actor_and_requires_a_real_release() {
        let mut s = St {
            objects: Some(Arc::new(vec![
                obj("bhvChuckya", 11, [0., 0., 900.], 1, 1),
                obj("bhvChuckya", 27, [0., 0., 40.], 1, 1),
            ])),
            health: 0x880,
            ..Default::default()
        };
        let name = "bhvChuckya";
        assert_eq!(nearest(&s, name, 1000.).unwrap().slot, 27);
        assert!(TransferGoal::bind(&s, name, Pound, s.pos, 1.).is_none());
        let objective = TransferGoal::bind(&s, name, AirThrow, s.pos, 1.).unwrap();
        let start = s.clone();
        let mut mem = Mem::default();
        assert!(matches!(
            objective.eta(&s, &start, &mut mem),
            Eta::Frames(_)
        ));
        s.action = HOLD_FREEFALL;
        s.holding = true;
        s.held_slot = Some(27);
        let policy = &objective
            .gen0_policies_with_buttons(&start, ButtonConstraints::new(A_BUTTON, 0).unwrap())[0]
            .1;
        assert_eq!(
            policy.pad(&[start.clone(), s.clone()], &[]).button,
            B_BUTTON
        );
        s.held_slot = Some(11);
        assert!(matches!(objective.eta(&s, &start, &mut mem), Eta::Lost));
        s = start.clone();
        s.objects = Some(Arc::new(vec![obj("bhvGoomba", 27, [0.; 3], 1, 1)]));
        assert!(matches!(objective.eta(&s, &start, &mut mem), Eta::Lost));
    }

    #[test]
    fn exposed_edge_ignores_internal_floor_seams() {
        use obrrt_core::geo::Tri;
        let mut floors = Vec::new();
        let landing = [100., 300., 200.];
        let start = [100., 0., 1800.];
        for z in [100., 350., 500.] {
            let a = [0., 300., z];
            let b = [200., 300., z];
            let c = [0., 300., z + 250.];
            let d = [200., 300., z + 250.];
            for v in [[a, c, b], [b, c, d]] {
                floors.push(Tri {
                    v,
                    n: [0., 1., 0.],
                    kind: 0,
                    room: 0,
                });
            }
        }
        assert_eq!(Contact::upper_edge(start, landing, &floors), None);
        floors.truncate(4);
        assert_eq!(
            Contact::upper_edge(start, landing, &floors),
            Some([100., 300., 600.])
        );
    }

    #[test]
    fn outward_roll_needs_a_live_drop_and_a_fresh_button() {
        let actor = obj("bhvGoomba", 7, [200., 300., -500.], 0, 1);
        let contact = Contact {
            kind: "Inverse::EnemyLure",
            slot: actor.slot,
            id: actor.id,
            mode: Launch,
            target: [200., 300., -250.],
            weight: 1.,
            lip: Some([200., 300., 0.]),
        };
        let state = |y, prev_button| {
            let mut o = actor.clone();
            o.pos = [200., y, 4.];
            St {
                action: solver::DIVE_SLIDE,
                pos: [600., 20., 450.],
                prev_button,
                objects: Some(Arc::new(vec![o])),
                ..Default::default()
            }
        };
        let roll = |y, prev, forbid| {
            let policy = contact.outward(
                ButtonConstraints::new(forbid, 0).unwrap(),
                contact.lip.unwrap(),
            );
            policy
                .pad(&[state(295., 0), state(y, prev)], &[GamePad::default()])
                .button
        };
        assert_eq!(roll(285., 0, A_BUTTON), B_BUTTON);
        assert_eq!(roll(297., 0, A_BUTTON), 0);
        assert_eq!(roll(285., B_BUTTON, A_BUTTON), 0);
        assert_eq!(roll(285., 0, A_BUTTON | B_BUTTON), 0);
    }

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
            let objective = bind(
                &s,
                &[],
                &binding(name, "Throw"),
                7,
                name,
                Throw,
                [0., 0., 400.],
            )
            .unwrap();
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
