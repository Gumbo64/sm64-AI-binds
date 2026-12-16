//! Chase-and-catch: grow a Bob-omb without grabbing it first.
//!
//! `bobomb_check_interactions` sets off a free Bob-omb that touches another
//! grabbable object (`obj_attack_collided_from_other_object`). So Mario walks
//! inside 400 of its home to light it, then stands where its chase runs into
//! a crazy box. It scales 65 -> 117 over five frames and is gone on the sixth.
//! A punch grabs from its fourth frame, but act_picking_up takes hold only once
//! the punch's animation has ended, on its sixth. So the punch has one frame:
//! the first on which the Bob-omb reads as exploding. Grab, throw and regrab cost 89 frames from
//! SSL's entry; this line saves the throw's flight and its regrab.
use obrrt_core::buttons::{A_BUTTON as A, B_BUTTON as B, Z_TRIG as Z};
use obrrt_core::layout::{ACT_FLAG_AIR, INTERACT_GRABBABLE};
use obrrt_core::{Eta, GamePad, Obj, St};

use super::bombclip::{is_bobomb, stick_tilt, yaw_err, yaw_to};

const ACT_WALKING: u32 = 0x0400_0440;
const ACT_IDLE: u32 = 0x0C40_0201;
const ACT_DECELERATING: u32 = 0x0400_044A;
const ACT_BRAKING: u32 = 0x0400_0445;
const ACT_CROUCH_SLIDE: u32 = 0x0480_8459;
const ACT_SLIDE_KICK_SLIDE: u32 = 0x0080_045A;
const PATROL: i32 = 0;
const CHASE: i32 = 2;
const EXPLODE: i32 = 3;
/// bobomb_act_patrol lights within this of its home.
const LIGHT: f32 = 400.;
/// Both hitboxes: 65 plus a crazy box's 75.
const CONTACT: f32 = 140.;
/// object_step drags a 20 u/f chase down to about this.
const CHASE_PACE: f32 = 15.;
/// A slide kick from a standing start.
const RUN_PACE: f32 = 30.;

/// The Bob-omb to bait and the object to bait it into.
pub(super) fn pair(s: &St) -> Option<(&Obj, &Obj)> {
    s.objects()
        .iter()
        .filter(|o| is_bobomb(o) && o.held_state == 0 && matches!(o.action, PATROL | CHASE | EXPLODE))
        .filter_map(|o| {
            let trip = s
                .objects()
                .iter()
                .filter(|t| {
                    t.slot != o.slot
                        && t.bhv_name() == "bhvJumpingBox"
                        && t.interact_type == INTERACT_GRABBABLE
                        && t.held_state == 0
                        && hdist(t.pos, o.pos) < 900.
                        && (t.pos[1] - o.pos[1]).abs() < 150.
                })
                .min_by(|a, b| hdist(a.pos, o.pos).total_cmp(&hdist(b.pos, o.pos)))?;
            Some((o, trip))
        })
        .min_by(|a, b| s.hdist(a.0.pos).total_cmp(&s.hdist(b.0.pos)))
}

fn hdist(a: [f32; 3], b: [f32; 3]) -> f32 {
    (a[0] - b[0]).hypot(a[2] - b[2])
}

/// `d` from `a` along SM64 yaw `yaw`.
fn polar(a: [f32; 3], yaw: i32, d: f32) -> [f32; 3] {
    let r = yaw as f32 * std::f32::consts::PI / 32768.;
    [a[0] + d * r.sin(), a[1], a[2] + d * r.cos()]
}

/// Frames to the enlarged hold, then `carry` from there.
pub(super) fn eta(s: &St, carry: impl Fn([f32; 3]) -> f64) -> Eta {
    let Some((bomb, trip)) = pair(s) else { return Eta::Lost };
    let chase = ((hdist(bomb.pos, trip.pos) - CONTACT).max(0.) / CHASE_PACE) as f64;
    let near = ((s.hdist(bomb.pos) - 150.).max(0.) / RUN_PACE) as f64;
    let set_off = match bomb.action {
        PATROL => ((hdist(s.pos, bomb.home) - LIGHT).max(0.) / RUN_PACE) as f64 + chase,
        CHASE => chase,
        _ => return Eta::Frames((6 - bomb.timer).max(1) as f64 + near + carry(bomb.pos)),
    };
    Eta::Frames(set_off.max(near) + 6. + carry(trip.pos))
}

/// The genome's stick x turns the standing point around the box (full tilt:
/// 135 degrees off the Bob-omb's far side) and its y sets how far out.
pub(super) fn rule(s: &St, played: &[GamePad], g: GamePad) -> (GamePad, bool) {
    let Some((bomb, trip)) = pair(s) else { return (g, false) };
    let air = s.action & ACT_FLAG_AIR != 0;
    let to_bomb = yaw_to(s.pos, bomb.pos);
    let last = |b: u16| played.last().is_some_and(|p| p.button & b != 0);
    let pad = |yaw: i32, tilt: f32, b: u16| {
        let (x, y) = stick_tilt(s, yaw, tilt);
        GamePad::new(b, x, y)
    };
    if bomb.action == EXPLODE {
        if air {
            return (pad(to_bomb, 127., 0), false);
        }
        // Turned under the punch's 60 degrees, the stick only has to stay short.
        return (pad(to_bomb, 30., if last(B) || bomb.timer > 0 { 0 } else { B }), true);
    }
    // Walking turns 11 degrees a frame, so face it before it goes off, and stay
    // clear: the set-off reads only its first contact, which Mario would be.
    let side = g.stick_x as i32 * 0x6000 / 127;
    let out = 240. + g.stick_y as f32 * 120. / 127.;
    if bomb.action == CHASE && !air && yaw_err(s, to_bomb) > 0x1800 && s.hdist(bomb.pos) < 250. {
        // Only idle faces the stick at once: through it, not round on foot.
        let stop = s.forward_vel < -1.2 || matches!(s.action, ACT_IDLE | ACT_WALKING | ACT_DECELERATING | ACT_BRAKING);
        return (if stop { GamePad::new(0, 0, 0) } else { pad(to_bomb, 14., 0) }, true);
    }
    let goal = if bomb.action == PATROL {
        let direct = polar(bomb.home, yaw_to(bomb.home, s.pos) + side / 2, LIGHT - 40.);
        // Round the box on the side Mario will stand on.
        let to_trip = yaw_to(s.pos, trip.pos);
        let off = (yaw_to(s.pos, direct) - to_trip) as i16 as i32;
        if s.hdist(trip.pos) < s.hdist(direct) && s.hdist(trip.pos) * (off as f32 * std::f32::consts::PI / 32768.).sin().abs() < 107. {
            polar(trip.pos, to_trip + if off < 0 { -0x4000 } else { 0x4000 }, 112.)
        } else {
            direct
        }
    } else {
        polar(trip.pos, yaw_to(trip.pos, bomb.home) + side, out)
    };
    let d = s.hdist(goal);
    let yaw = yaw_to(s.pos, goal);
    // A slide kick reaches 32 u/f four frames from standing.
    let start = bomb.action == PATROL && d > 300. && !air && yaw_err(s, yaw) < 0x1000;
    if start && s.action == ACT_WALKING && (10. ..29.).contains(&s.forward_vel) && !last(Z) {
        return (pad(yaw, 127., Z), true);
    }
    if start && s.action == ACT_CROUCH_SLIDE && s.forward_vel >= 10. && !last(B) {
        return (pad(yaw, 127., B), true);
    }
    if s.action == ACT_SLIDE_KICK_SLIDE && !last(A) {
        return (pad(yaw, 127., A), true);
    }
    // Speed past the light range only has to be undone: pull back in the air
    // (1.85 u/f) once stopping would pass it by more than the genome allows.
    if air && bomb.action == PATROL && s.forward_vel > 0. {
        let over = 110. + g.stick_y as f32 * 110. / 127.;
        if s.forward_vel * s.forward_vel / 3.7 > (hdist(s.pos, bomb.home) - LIGHT).max(0.) + over {
            return (pad(s.yaw as i32 + 0x8000, 127., 0), true);
        }
    }
    let tilt = if bomb.action == PATROL { 127. } else { (127. * d / 60.).clamp(0., 127.) };
    if air && bomb.action == CHASE && s.forward_vel < -1. {
        // Land standing, for the turn above: sideways only from here.
        let off = (yaw - s.yaw as i32) as i16;
        if off.unsigned_abs() > 0x4000 {
            let turn = if off < 0 { -0x4000 } else { 0x4000 };
            let part = (off as f32 * std::f32::consts::PI / 32768.).sin().abs();
            return (pad(s.yaw as i32 + turn, 127. * part * (d / 60.).min(1.), 0), true);
        }
    }
    let hop = if bomb.action == CHASE && s.action & ACT_FLAG_AIR == 0 { 0 } else { g.button & A };
    (if tilt < 12. { GamePad::new(0, 0, 0) } else { pad(yaw, tilt, hop) }, bomb.action == CHASE)
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::extra::testkit::{obj, st};

    fn scene(mario: [f32; 3], bomb_at: [f32; 3], action: i32, timer: i32) -> St {
        let mut bomb = obj("bhvBobomb", 2, bomb_at, action, 0);
        bomb.timer = timer;
        bomb.interact_type = INTERACT_GRABBABLE;
        bomb.home = [0.; 3];
        let mut trip = obj("bhvJumpingBox", 3, [300., 0., 0.], 0, 0);
        trip.interact_type = INTERACT_GRABBABLE;
        st(8, mario, vec![bomb, trip])
    }
    fn frames(s: &St) -> f64 {
        eta(s, |_| 0.).frames()
    }

    #[test]
    fn it_needs_a_box_to_run_the_bobomb_into() {
        let mut s = scene([0., 0., 800.], [0.; 3], PATROL, 0);
        assert!(pair(&s).is_some());
        std::sync::Arc::make_mut(s.objects.as_mut().unwrap())[1].pos[0] = 1000.;
        assert!(pair(&s).is_none());
        assert_eq!(eta(&s, |_| 0.), Eta::Lost);
    }
    #[test]
    fn the_eta_falls_from_the_light_through_the_chase_to_the_grab() {
        let line = [
            scene([0., 0., 800.], [0.; 3], PATROL, 0),
            scene([300., 0., 200.], [0.; 3], CHASE, 0),
            scene([300., 0., 100.], [160., 0., 0.], CHASE, 9),
            scene([300., 0., 100.], [200., 0., 0.], EXPLODE, 3),
        ]
        .map(|s| frames(&s));
        assert!(line.is_sorted_by(|a, b| a > b), "{line:?}");
    }
    #[test]
    fn it_punches_once_on_the_first_exploding_frame() {
        let punch = |timer, played: &[GamePad]| {
            rule(&scene([300., 0., 100.], [200., 0., 0.], EXPLODE, timer), played, GamePad::new(0, 0, 0)).0.button
        };
        assert_eq!(punch(0, &[]), B);
        assert_eq!(punch(0, &[GamePad::new(B, 0, 0)]), 0);
        assert_eq!(punch(1, &[]), 0);
    }
}
