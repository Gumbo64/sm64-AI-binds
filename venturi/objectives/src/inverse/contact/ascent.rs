//! Southbound transfers. Geometry is relative to the departure lip, actor
//! home or hole cluster. All phase changes use observed state.
use super::*;
use obrrt_core::buttons::START_BUTTON;

fn idle(s: &St) -> bool {
    matches!(s.action, 0xc400201 | 0xc400205)
}
fn angle(dx: f32, dz: f32) -> i16 {
    ((dx as f64).atan2(dz as f64) * 32768. / std::f64::consts::PI).round() as i32 as i16
}

pub(super) fn hole_center(s: &St, target: Point) -> Option<Point> {
    let mut sum = [0.; 3];
    let mut n = 0;
    for o in s.objects().iter().filter(|o| {
        o.bhv_name() == "bhvMontyMoleHole" && s.floor_y == o.pos[1] && dist(o.pos, target) < 800.
    }) {
        for i in 0..3 {
            sum[i] += o.pos[i];
        }
        n += 1;
    }
    (n == 4).then(|| sum.map(|v| v / 4.))
}

impl TransferGoal {
    pub(super) fn wall(self, states: &[St], s: &St) -> GamePad {
        let Some(o) = self.live(s) else {
            return GamePad::default();
        };
        let [east, floor, wall] = self.target;
        let [x, _, z] = s.pos;
        let v = s.forward_vel;
        let neutral = GamePad::default();
        let go = |dx, dz, mag| drive(s, dx, dz, mag, 0);
        if s.action == GRABBED {
            // Prime ten alternating escape pulses once the spin starts. Allow a
            // natural throw if already aimed through the wall.
            let t = o.timer - 18;
            if o.action == 1
                && ((0..20).contains(&t) && t % 2 == 0
                    || (20..32).contains(&t)
                        && o.pos[1] <= floor + 8.
                        && (o.yaw as i16).wrapping_sub(i16::MIN).unsigned_abs() < 1024)
            {
                return go(-1., 0., 127.);
            }
            return neutral;
        }
        if s.holding {
            if s.action == HOLD_FREEFALL {
                return drive(s, 0.24, -1., 127., B_BUTTON);
            }
            if s.action == DIVE {
                return go(0., -1., 127.);
            }
            if z > wall + 1249. {
                return go(0.25, -1., 127.);
            }
            if z > wall + 104. {
                return go(east - 24. - x, wall + 64. - z, 127.);
            }
            return go(0.24, -1., 127.);
        }
        if states.iter().any(|p| p.holding) || s.action == 0x20463 {
            return neutral;
        }
        if s.play_mode == 2 {
            return GamePad::new(
                if s.prev_button & B_BUTTON != 0 {
                    0
                } else {
                    START_BUTTON
                },
                0,
                0,
            );
        }
        if matches!(s.action, 0x800380 | solver::FREEFALL) {
            return GamePad::new(B_BUTTON, 0, 0);
        }
        if s.action == DIVE {
            return go(0., -1., 127.);
        }
        // Circle behind Chuckya and stop just short of the rear edge.
        let dx = east - x;
        let dz = wall + 1310. - z;
        if dx < 551. && dz < 236. {
            return go(dx - 306., dz - 291., 127.);
        }
        if dx < 651. && dz > 171. {
            let d = (dx - 686.).hypot(dz - 221.);
            if d < v * v / 4. + 14. && v > 4. {
                return neutral;
            }
            return go(dx - 686., dz - 221., if d < 100. { 55. } else { 127. });
        }
        if dz > 81. {
            let d = (dx - 704.).hypot(dz - 9.);
            if d < v * (v + 1.) / 2. + 4. && v > 1.5 {
                return neutral;
            }
            return go(
                dx - 704.,
                dz - 9.,
                if d < 50. {
                    36.
                } else if d < 100. {
                    60.
                } else {
                    100.
                },
            );
        }
        if !idle(s) {
            return neutral;
        }
        if dx > 690. {
            return go(1., 0.34, 56.);
        }
        GamePad::new(B_BUTTON | START_BUTTON, 0, 0)
    }

    pub(super) fn leash(self, states: &[St], s: &St) -> GamePad {
        let neutral = GamePad::default();
        let Some(o) = self.live(s) else {
            return neutral;
        };
        if s.action == 0x20463 || states.iter().any(|p| p.action == 0x010208be) {
            return neutral;
        }
        let [x, _, z] = s.pos;
        let [hx, _, hz] = o.home;
        let [dx, _, dz] = sub(o.pos, s.pos);
        let go = |a, b, m| drive(s, a, b, m, 0);
        let v = s.forward_vel;
        if states.iter().any(|p| {
            self.live(p)
                .is_some_and(|a| a.pos[2] <= self.target[2] + 479.)
        }) {
            if dx.abs() > 140. && dz < -1150. {
                return go(dx, dz + 1100., 127.);
            }
            let attack = s.action == solver::DIVE_SLIDE
                || (s.action == solver::WALKING && v >= 29.1 && (-950.0..0.).contains(&dz));
            return drive(
                s,
                dx,
                dz,
                127.,
                if attack && s.prev_button & B_BUTTON == 0 {
                    B_BUTTON
                } else {
                    0
                },
            );
        }
        let stage = |p: &St| (hx + 1011. - p.pos[0]).hypot(hz + 69. - p.pos[2]);
        if !states.iter().any(|p| stage(p) <= 20. && p.forward_vel < 6.) {
            if !states.iter().any(|p| {
                self.live(p).is_some_and(|a| {
                    a.pos[2] <= hz - 536. && (33000..=46000).contains(&(a.yaw as u16))
                })
            }) {
                let (a, b) = (hx + 181. - x, hz - 936. - z);
                return if a.hypot(b) < 25. {
                    neutral
                } else {
                    go(a, b, 127.)
                };
            }
            let d = stage(s);
            if d < v * (v + 1.) / 2. + 10. && v > 3. {
                return neutral;
            }
            return go(
                hx + 1011. - x,
                hz + 69. - z,
                if d < 60. { 40. } else { 127. },
            );
        }
        // Opposite shortest turns to home and Mario straddle the antipode.
        let home = angle(hx - o.pos[0], hz - o.pos[2]);
        let mario = angle(-dx, -dz);
        let bisector = home
            .wrapping_add(mario.wrapping_sub(home) >> 1)
            .wrapping_add(i16::MIN);
        let yaw = o.yaw as i16;
        let right = |a: i16| a.wrapping_sub(yaw) > 0;
        let inside = if right(mario) != right(home) {
            right(mario) == right(bisector)
        } else {
            yaw as u16 > bisector as u16
        };
        let r = (x - hx).hypot(z - hz) - 1000.;
        let gap = r.abs();
        let on_side = if inside { r < 0. } else { r > 0. };
        if on_side || (gap < 4. && !idle(s)) {
            return neutral;
        }
        go(
            if inside { -1. } else { 1. },
            0.,
            if gap < 2. {
                12.
            } else if gap < 8. {
                18.
            } else {
                44.
            },
        )
    }

    pub(super) fn books(self, states: &[St], s: &St) -> GamePad {
        let [x, y, z] = s.pos;
        let [_, top, lip] = self.target;
        let go = |a, b, m| drive(s, a, b, m, 0);
        let neutral = GamePad::default();
        if y == top {
            return if z > lip - 81. {
                go(0., -1., 90.)
            } else {
                neutral
            };
        }
        if matches!(s.action, 0x20460..=0x20463) {
            return neutral;
        }
        let first = self.live(s);
        let second = self.partner.and_then(|slot| actor(s, slot, self.behavior));
        let [west, _, front] = self.center;
        let east = west + 1224.;
        let v = s.forward_vel;
        let smooth = |tx: f32, tz: f32| {
            let diff = angle(tx - x, tz - z).wrapping_sub(s.yaw);
            if v >= 14. && diff.unsigned_abs() > 9000 {
                let a = s.yaw.wrapping_add(diff.signum() * 9000) as f32 * RAD;
                go(a.sin(), a.cos(), 127.)
            } else {
                go(tx - x, tz - z, 127.)
            }
        };
        if first.is_some_and(|a| a.action == 0) {
            return go(west + 134. - x, front - z, 127.);
        }
        if second.is_some_and(|a| a.action == 0) {
            // Stay behind the second book's east-facing cone until the turn.
            if x > west - 21. && z > lip + 399. {
                return smooth(west - 61., lip + 519.);
            }
            if z > lip + 209. {
                return smooth(west - 56., lip + 89.);
            }
            return smooth(west + 644., lip + 69.);
        }
        let staged = states.iter().any(|p| {
            p.pos[0] >= east - 160.
                && p.pos[1] == states[0].pos[1]
                && matches!(
                    p.action,
                    solver::WALKING | 0xc000232 | 0xc00023d | 0xc400201 | 0xc400205 | 0x443
                )
        });
        if !staged {
            if s.action == solver::ROLLOUT {
                return go(
                    if x > east - 320. { -1. } else { 1. },
                    ((lip + 49. - z) / 220.).clamp(-0.4, 0.4),
                    127.,
                );
            }
            let mut pad = if s.vel[0] < 20. {
                smooth(x + 300., if z < lip + 119. { lip + 109. } else { z - 40. })
            } else {
                smooth(east + 200., lip + 59.)
            };
            if s.action == solver::DIVE_SLIDE
                || (s.action == solver::WALKING
                    && x < west + 794.
                    && v >= 29.
                    && s.vel[0] > 26.
                    && s.vel[2].abs() < 14.
                    && z > lip + 34.)
            {
                pad.button = B_BUTTON
            }
            return pad;
        }
        let timer = first.filter(|a| a.action == 2).map_or(0, |a| a.timer);
        if !states.iter().any(|p| p.action == solver::FREEFALL) {
            if timer >= 35 {
                return if s.vel[0] < -1. || (v.abs() < 2. && z <= lip + 9.) {
                    go(-1., -0.45, 36.)
                } else {
                    go(-1., 0., 48.)
                };
            }
            let (dx, dz) = (east - x, lip + 7. - z);
            let d = dx.hypot(dz);
            if z < lip + 3. {
                return go(0., 1., 45.);
            }
            if d > 8. {
                return go(dx, dz, (d * 1.2).floor().clamp(20., 80.));
            }
            return if v < 1. { go(-1., 0., 12.) } else { neutral };
        }
        if s.action == solver::FREEFALL {
            return drive(s, -1., 0.7, 127., B_BUTTON);
        }
        if s.action == solver::DIVE_SLIDE {
            if timer >= 49 {
                return drive(s, -1., 0.15, 127., B_BUTTON);
            }
            return go(-1., if z < lip + 9. { 0.25 } else { 0.12 }, 127.);
        }
        if let Some(o) = first.or(second) {
            let vel = velocity(states, o);
            let lead = if first.is_some() { 2. } else { 3. };
            let tz = o.pos[2] + lead * vel[2];
            return go(
                o.pos[0] + lead * vel[0] - x,
                if first.is_some() {
                    tz.max(lip + 29.)
                } else {
                    tz.min(lip + 79.)
                } - z,
                127.,
            );
        }
        go(-0.5, -1., 127.)
    }

    pub(super) fn ladder(self, states: &[St], s: &St) -> GamePad {
        let [x, y, z] = s.pos;
        let [cx, _, cz] = self.center;
        let [_, top, lip] = self.target;
        let [vx, vy, vz] = s.vel;
        let go = |a, b, m| drive(s, a, b, m, 0);
        let neutral = GamePad::default();
        if y == top {
            return if z > lip - 81. {
                go(0., -1., 90.)
            } else {
                neutral
            };
        }
        let t = states.len() - 1;
        // Vary movement before the approach to change dust RNG on retries.
        if t < self.jitter {
            return go(if t % 10 < 5 { 1. } else { -1. }, 0., 127.);
        }
        if t < self.jitter + 20 {
            return neutral;
        }
        if s.action == DIVE || s.action == solver::DIVE_SLIDE {
            let slide = states
                .iter()
                .rev()
                .take_while(|p| p.action == solver::DIVE_SLIDE)
                .count();
            return drive(
                s,
                (cx - x) / 300.,
                1.,
                127.,
                if slide >= 3 { B_BUTTON } else { 0 },
            );
        }
        if !states.iter().any(|p| p.action == solver::ROLLOUT) {
            let dive = s.action == solver::WALKING && s.forward_vel >= 29. && z <= cz + 659.;
            return drive(s, cx - x, cz - z, 127., if dive { B_BUTTON } else { 0 });
        }
        let peak = y + vy.max(0.).powi(2) / 8.;
        if peak >= top - 39. || matches!(s.action, 0x0800034b | 0x54c | 0x54d) {
            return go(0., -1., 127.);
        }
        if z < lip + 89. && vz < -4. {
            return go((cx - x) / 250., 1., 127.);
        }
        let target = s
            .objects()
            .iter()
            .filter(|o| {
                o.bhv_name() == self.behavior
                    && o.action != 0
                    && o.intangible_timer == 0
                    && s.hdist(o.pos) <= 320.
                    && (o.pos[1] <= peak - 6. || (vy < 0. && y > o.pos[1]))
            })
            .max_by(|a, b| {
                let score = |o: &Obj| {
                    o.pos[1] - 0.65 * s.hdist(o.pos)
                        + if matches!(o.action, 5 | 7) {
                            3. * velocity(states, o)[1] - 18.
                        } else {
                            0.
                        }
                        + if o.action == 7 { 140. } else { 0. }
                };
                score(a).total_cmp(&score(b))
            });
        let (tx, tz, gain, limit) = target.map_or((cx, cz - 1., 0.10, 10.), |o| {
            (o.pos[0], o.pos[2], 0.14, 14.)
        });
        let ex = ((tx - x) * gain).clamp(-limit, limit) - vx;
        let ez = ((tz - z) * gain).clamp(-limit, limit) - vz;
        let err = ex.hypot(ez);
        if err <= 1.5 {
            neutral
        } else {
            go(ex, ez, (err * 18.).floor().min(127.))
        }
    }
}

fn velocity(states: &[St], o: &Obj) -> Point {
    states
        .iter()
        .rev()
        .nth(1)
        .and_then(|p| actor(p, o.slot, o.bhv_name()))
        .map_or([0.; 3], |a| sub(o.pos, a.pos))
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::extra::tech::testkit::obj;
    use obrrt_core::buttons::A_BUTTON;
    use std::sync::Arc;

    #[test]
    fn launch_requires_a_pair_and_rejects_poison_or_damage() {
        let name = "bhvFlyingBookend";
        let target = [0., 475., -1200.];
        let mut s = St {
            objects: Some(Arc::new(vec![obj(name, 7, [-300., 350., -900.], 0, 1)])),
            health: 640,
            ..Default::default()
        };
        assert!(TransferGoal::bind(&s, name, Launch, target, 1.).is_none());
        Arc::make_mut(s.objects.as_mut().unwrap()).push(obj(name, 43, [-300., 350., -500.], 0, 1));
        let objective = TransferGoal::bind(&s, name, Launch, target, 1.).unwrap();
        let policy = &objective
            .gen0_policies_with_buttons(&s, ButtonConstraints::new(0, A_BUTTON).unwrap())[0]
            .1;
        let pad = policy.pad(std::slice::from_ref(&s), &[]);
        assert_eq!(pad.button & A_BUTTON, 0);
        assert!(pad.stick_x < 0 && pad.stick_y > 0);
        let mut trial = s.clone();
        trial.health -= 1;
        assert!(matches!(
            objective.eta(&trial, &s, &mut Mem::default()),
            Eta::Lost
        ));
        trial.health = s.health;
        Arc::make_mut(trial.objects.as_mut().unwrap()).push(obj("bhv1Up", 15, [74., 0., 0.], 0, 1));
        assert!(matches!(
            objective.eta(&trial, &s, &mut Mem::default()),
            Eta::Lost
        ));
    }

    #[test]
    fn ladder_uses_only_the_local_hole_square() {
        let target = [100., 490., -200.];
        let mut s = St {
            health: 640,
            objects: Some(Arc::new(vec![obj(
                "bhvMontyMole",
                31,
                [100., 0., 0.],
                7,
                1,
            )])),
            ..Default::default()
        };
        assert!(TransferGoal::bind(&s, "bhvMontyMole", Launch, target, 1.).is_none());
        for (slot, x, z) in [
            (9, 0., 100.),
            (15, 200., 100.),
            (20, 0., -100.),
            (6, 200., -100.),
            (17, 2000., 0.),
        ] {
            Arc::make_mut(s.objects.as_mut().unwrap()).push(obj(
                "bhvMontyMoleHole",
                slot,
                [x, 0., z],
                0,
                1,
            ));
        }
        assert_eq!(hole_center(&s, target), Some([100., 0., 0.]));
        let goal = TransferGoal::bind(&s, "bhvMontyMole", Launch, target, 1.).unwrap();
        assert_eq!(
            goal.gen0_policies_with_buttons(&s, ButtonConstraints::default())
                .len(),
            4
        );
    }
}
