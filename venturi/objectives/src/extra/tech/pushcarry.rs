//! Carry an enlarged Bob-omb backwards along a path.
//!
//! Held 100 ahead at radius 117 it shoves Mario 49 a frame the way his back
//! points, in every action that isn't intangible, and his own backward speed
//! adds to it: hold jumps with the stick back (16 u/f, uncapped losses above),
//! and slides down dunes (70 u/f and more). So the rule keeps his back to the
//! next point: idle turns at once, air only drifts sideways.
use obrrt_core::buttons::{A_BUTTON as A, B_BUTTON as B, Z_TRIG as Z};
use obrrt_core::layout::ACT_FLAG_AIR;
use obrrt_core::{GamePad, St};

use super::death_exit::PUSH;
use super::bombclip::{stick_tilt, yaw_err, yaw_to};
use crate::moves::slide::ACT_HOLD_BUTT_SLIDE;

const ACT_HOLD_IDLE: u32 = 0x0800_0207;
const ACT_HOLD_WALKING: u32 = 0x0000_0442;
const ACT_HOLD_JUMP_LAND: u32 = 0x0000_0474;
const ACT_HOLD_FREEFALL_LAND: u32 = 0x0000_0475;
const ACT_PICKING_UP: u32 = 0x0000_0383;
const ACT_HOLD_STOMACH_SLIDE: u32 = 0x008C_0455;
const ACT_HOLD_JUMP: u32 = 0x0300_08A0;
const ACT_HOLD_FREEFALL: u32 = 0x0100_08A1;
const ACT_HOLD_BUTT_SLIDE_AIR: u32 = 0x0100_08A2;
const ACT_AIR_THROW: u32 = 0x8300_08AB;
const ACT_AIR_THROW_LAND: u32 = 0x8000_0A36;
const ACT_BUTT_SLIDE: u32 = 0x0084_0452;
const ACT_JUMP: u32 = 0x0300_0880;
/// Sliding slower than this, a jump that lands at once still gains: it sheds a
/// quarter of the speed that fights the shove.
const CLIMB: f32 = 40.;

/// ... and this far under the end: nearer, the lip already holds him.
const SHED: f32 = 270.;

/// The lip wall at the top of the face (z -255, y 1024 to 1103) ends at this x.
const LIP: f32 = -1919.;
/// The shove's wall check reads 60 above him, so from here the wall stops it.
const LIP_Y: f32 = 964.;
/// Speed up the hover east of the wall must reach before the jump: it keeps
/// 80%, and only what exceeds the shove carries him back off the face.
const LIP_FV: f32 = 66.;
/// Up the face he heads for this x, and from this height on for the wall's end.
const LANE: f32 = -1925.;
const LANE_TOP: f32 = 900.;

/// The hop off the brink starts this far before the drop.
const BRINK: f32 = 80.;

/// Backward speed worth walking on rather than jumping (17 frames at 80%).
const KEEP: f32 = -22.;

/// The next point of `path` still ahead, measured by the distance to its end.
pub(super) fn next(path: &[[f32; 3]], s: &St) -> [f32; 3] {
    let end = *path.last().unwrap();
    let left = |p: [f32; 3]| (p[0] - end[0]).hypot(p[2] - end[2]);
    let here = s.hdist(end);
    path.iter().copied().find(|&p| left(p) + 60. < here).unwrap_or(end)
}

/// The way to the end through the points still ahead.
pub(super) fn left(path: &[[f32; 3]], s: &St) -> f32 {
    let to = next(path, s);
    let i = path.iter().position(|&p| p == to).unwrap();
    let d = |a: [f32; 3], b: [f32; 3]| (0..3).map(|k| (a[k] - b[k]).powi(2)).sum::<f32>().sqrt();
    d(s.pos, to) + path[i..].windows(2).map(|w| d(w[0], w[1])).sum::<f32>()
}

/// Holding, but in an action that never reads the hold: the throw was cut
/// short (its landing left the ground first), and only a throw or the end of
/// the fuse's `oInteractStatus` drop, read by hold actions alone, lets go.
fn hands_free(s: &St) -> bool {
    !matches!(
        s.action,
        ACT_PICKING_UP | ACT_HOLD_IDLE | ACT_HOLD_WALKING | ACT_HOLD_JUMP | ACT_HOLD_FREEFALL | ACT_HOLD_BUTT_SLIDE_AIR
            | ACT_HOLD_BUTT_SLIDE | ACT_HOLD_STOMACH_SLIDE | 0x0000_0474..=0x0000_0477 | 0x0000_044B
    )
}

/// The slide up the face: the facing to hold in degrees, 0 with his back to the
/// pyramid. First across to the lane, easing off in time to straighten out
/// (a young slide turns 2.8 degrees a frame). At the top, west of `LIP` after
/// the shove the wall throws him back down, so it keeps the shoved x `margin`
/// east of there until he is fast enough to jump.
fn lane(s: &St, yaw: f32, margin: f32) -> f32 {
    if s.pos[1] < LANE_TOP {
        (0.3 * (s.pos[0] - 0.05 * yaw * yaw.abs() - LANE)).clamp(-50., 50.)
    } else {
        ((s.pos[0] - LIP - margin) / PUSH).clamp(-0.5, 0.6).asin().to_degrees()
    }
}

/// Hands free, every action may jump and slide: up the face on the shove, with
/// a jump at once wherever the slide has grown fast enough to fight it, along
/// the lane to the lip, off the lip wall and back over it in a ground pound.
/// The genome's stick x turns the slide up to 90 degrees, its A keeps a slide
/// going and its B jumps out of a fast one; in the jump its A cuts the rise.
fn climb(end: [f32; 3], s: &St, a_last: bool, g: GamePad) -> GamePad {
    let toward = yaw_to(s.pos, end) + g.stick_x as i32 * 0x4000 / 127;
    let pad = |b: u16| {
        let (x, y) = stick_tilt(s, toward, 127.);
        GamePad::new(b, x, y)
    };
    let cut = g.button & A != 0;
    let yaw = s.yaw as f32 * 180. / 32768.;
    if s.action == ACT_JUMP && s.pos[1] > LIP_Y {
        // The pound rises 110 on 15 shoves and then drops: pressed here, it
        // ends behind the alcove's back wall.
        let z = s.pos[2] - 15. * PUSH * yaw.to_radians().cos();
        if (-637. ..-591.).contains(&z) && (1142. ..1165.).contains(&s.pos[1]) {
            return GamePad::new(Z, 0, 0);
        }
        let (x, y) = stick_tilt(s, s.yaw as i32 + g.stick_x as i32 * 0x4000 / 127, 127.);
        return GamePad::new(if cut { 0 } else { A }, x, y);
    }
    if matches!(s.action, ACT_BUTT_SLIDE | 0x0400_0470 | 0x0400_0471) {
        // Once the speed is there, let the shove swing him behind the wall.
        let fast = s.forward_vel >= LIP_FV;
        let err = ((lane(s, yaw, if fast { -4. } else { 1. }) - yaw) * 6.).clamp(-70., 70.);
        let turn = (err * 32768. / 180.) as i32;
        let up = s.pos[1] < LANE_TOP;
        let to = if up { s.yaw as i32 + 0x8000 - turn } else { s.yaw as i32 + turn };
        let (x, y) = stick_tilt(s, to + g.stick_x as i32 * 0x4000 / 127, 127.);
        let clipped = s.pos[1] >= LIP_Y && s.pos[0] - PUSH * yaw.to_radians().sin() < LIP;
        let jump = g.button & B != 0 || !cut && (fast && clipped || s.forward_vel < CLIMB && s.pos[1] < end[1] - SHED);
        let ready = s.action == ACT_BUTT_SLIDE && s.action_timer >= 5 && !a_last;
        return GamePad::new(if ready && jump { A } else { 0 }, x, y);
    }
    match s.action {
        // Off the landing he must drift in under the face past the drop.
        ACT_AIR_THROW | ACT_AIR_THROW_LAND => pad(A),
        _ if s.action & ACT_FLAG_AIR != 0 => pad(0),
        _ => pad(if a_last || cut { 0 } else { A }),
    }
}

/// How far the floor rises under a frame's shove.
fn uphill(s: &St) -> f32 {
    let r = s.yaw as f32 * std::f32::consts::PI / 32768.;
    let [x, y, z] = s.floor_normal;
    PUSH * (x * r.sin() + z * r.cos()) / y.max(0.1)
}

/// The genome's stick x turns the line up to 45 degrees, its A cuts a hop
/// short or keeps a slide going, and its B (with A) is an explicit throw. A path
/// of several points has a drop one short of its end: the throw there lands on
/// its edge and leaves the hands free; stick y moves the hop into it.
pub(super) fn rule(path: &[[f32; 3]], s: &St, played: &[GamePad], g: GamePad) -> (GamePad, bool) {
    let a_last = played.last().is_some_and(|p| p.button & A != 0);
    if path.len() > 1 && hands_free(s) {
        return (climb(*path.last().unwrap(), s, a_last, g), true);
    }
    let toward = yaw_to(s.pos, next(path, s)) + g.stick_x as i32 * 0x2000 / 127;
    let away = toward + 0x8000;
    let off = yaw_err(s, away);
    let pad = |yaw: i32, tilt: f32, b: u16| {
        let (x, y) = stick_tilt(s, yaw, tilt);
        GamePad::new(b, x, y)
    };
    let throw = if g.button & (A | B) == (A | B) { B } else { 0 };
    // The throw into the drop: one frame into a hop off its brink, so that it
    // lands on the drop's edge still rising. Neither the throw nor its landing
    // reads the fuse, and the rise carries over when the edge's wall shoves
    // him out over the drop: up onto the face past it, hands free.
    if path.len() > 1 && g.button & (A | B) != A {
        let drop = path[path.len() - 2];
        let gap = s.hdist(drop);
        if s.floor_y > drop[1] - 20. && s.pos[1] < drop[1] + 160. && gap < 900. {
            // Pressed on the last frame before the edge comes up under him, or
            // before he crosses it sideways from over the drop.
            let rising = s.floor_y + uphill(s) + 6. > s.pos[1] + s.vel[1] / 4.;
            if s.action == ACT_HOLD_JUMP && (rising || gap < PUSH) {
                return (pad(toward, 127., A | B), true); // A keeps the rise
            }
            if s.action & ACT_FLAG_AIR == 0 {
                let brink = gap < BRINK + g.stick_y as f32 * 60. / 127.;
                return (if brink && !a_last { pad(toward, 127., A) } else { pad(away, 127., 0) }, true);
            }
        }
    }
    if s.action & ACT_FLAG_AIR != 0 {
        let hold = if s.vel[1] > 0. && g.button & A == 0 { A } else { 0 };
        return (pad(toward, 127., hold | throw), true);
    }
    match s.action {
        ACT_PICKING_UP => (GamePad::new(0, 0, 0), false),
        // A there would drop it (stomach_slide_action); steer only.
        ACT_HOLD_STOMACH_SLIDE => (pad(toward, 127., 0), true),
        ACT_HOLD_BUTT_SLIDE => {
            let a = if s.action_timer >= 5 && !a_last && g.button & A == 0 { A } else { 0 };
            (pad(toward, 127., a), true)
        }
        // Idle turns at once. A walk turns 11 degrees a frame with the push
        // still on, so only a turn past 90 degrees is worth standing for.
        ACT_HOLD_IDLE if off > 0x400 => (pad(away, 127., 0), true),
        ACT_HOLD_WALKING if off > 0x4000 => (GamePad::new(0, 0, 0), true),
        _ if off > 0x1000 => (pad(away, 127., 0), true),
        // Shoved up a ramp he is under its floor when the jump's first quarter
        // step (10.5 up) ends, so it lands at once: no turn for four frames.
        _ if off > 0x300 && uphill(s) > 10. => (pad(away, 127., throw), true),
        // A jump keeps 80% of the speed, a step back all but 1 u/f.
        _ if s.forward_vel < KEEP => (pad(away, 127., throw), true),
        // Sunk 11 deep, A is a long stuck landing (set_jumping_action), so once
        // not just landed, back through quicksand on foot: 1.1 u/f lost.
        _ if (0x21..0x28).contains(&s.floor_type) && (s.action_timer > 2 || !matches!(s.action, ACT_HOLD_JUMP_LAND | ACT_HOLD_FREEFALL_LAND)) => {
            (pad(away, 127., 0), true)
        }
        _ => (pad(toward, 127., if a_last || g.button & A != 0 { 0 } else { A } | throw), true),
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::extra::testkit::st;

    const PATH: &[[f32; 3]] = &[[0., 0., 3000.], [0., 256., 450.], [0., 1103., -590.]];
    const AHEAD: GamePad = GamePad { button: 0, stick_x: 0, stick_y: 0 };

    fn at(action: u32, pos: [f32; 3]) -> St {
        let mut s = st(8, pos, vec![]);
        (s.action, s.holding, s.held_radius, s.yaw) = (action, true, 117., 0);
        (s.floor_y, s.floor_normal) = (pos[1], [0., 1., 0.]);
        s
    }
    fn buttons(s: &St, g: GamePad) -> u16 {
        rule(PATH, s, &[], g).0.button
    }

    #[test]
    fn the_path_drops_the_points_behind() {
        let near = |z| next(PATH, &at(ACT_HOLD_IDLE, [0., 0., z]));
        assert_eq!([near(5000.), near(2900.), near(300.)], [PATH[0], PATH[1], PATH[2]]);
        let length = |z| left(PATH, &at(ACT_HOLD_IDLE, [0., 0., z]));
        assert!(length(5000.) > length(3100.) && length(3100.) > length(2000.));
    }
    #[test]
    fn it_hops_backwards_but_walks_while_turning_up_a_ramp() {
        let mut s = at(ACT_HOLD_WALKING, [0., 0., 5000.]);
        assert_eq!(buttons(&s, AHEAD), A);
        s.yaw = 0x600;
        assert_eq!(buttons(&s, AHEAD), A);
        s.floor_normal = [0., 0.97, 0.24];
        assert_eq!(buttons(&s, AHEAD), 0, "the shove lands that hop at once");
        s.yaw = 0;
        s.forward_vel = -60.;
        assert_eq!(buttons(&s, AHEAD), 0, "a hop would cost a fifth of it");
    }
    #[test]
    fn the_throw_waits_for_the_brink_and_the_edge() {
        let mut s = at(ACT_HOLD_WALKING, [0., 256., 700.]);
        assert_eq!(buttons(&s, AHEAD), 0);
        s.pos[2] = 520.;
        assert_eq!(buttons(&s, AHEAD), A);
        s.action = ACT_HOLD_JUMP;
        (s.pos, s.vel) = ([0., 300., 505.], [0., 38., 0.]);
        s.floor_y = 256.;
        assert_eq!(buttons(&s, AHEAD), A, "nothing to land on yet");
        s.floor_y = 310.;
        assert_eq!(buttons(&s, AHEAD), A | B);
    }
    #[test]
    fn hands_free_it_climbs_and_sheds_only_a_slow_slide() {
        let mut s = at(ACT_BUTT_SLIDE, [0., 600., 160.]);
        s.action_timer = 5;
        s.forward_vel = 25.;
        assert_eq!(buttons(&s, AHEAD), A);
        assert_eq!(buttons(&s, GamePad::new(A, 0, 0)), 0);
        s.forward_vel = 50.;
        assert_eq!(buttons(&s, AHEAD), 0);
        assert_eq!(buttons(&s, GamePad::new(B, 0, 0)), A);
        s.action_timer = 4;
        assert_eq!(buttons(&s, GamePad::new(B, 0, 0)), 0, "the slide reads no jump yet");
        // At the lip: only fast, high enough, and shoved behind the wall.
        (s.pos, s.action_timer, s.forward_vel) = ([-1920., 966., -198.], 5, 67.);
        assert_eq!(buttons(&s, AHEAD), A);
        for i in 0..3 {
            let mut t = s.clone();
            match i {
                0 => t.pos[0] = -1918.,
                1 => t.pos[1] = 960.,
                _ => t.forward_vel = 60.,
            }
            assert_eq!(buttons(&t, AHEAD), 0, "{i}");
        }
        s.action = ACT_JUMP;
        s.pos = [-1937., 1146., 102.];
        assert_eq!(buttons(&s, AHEAD), Z);
        s.pos[2] = 60.;
        assert_eq!(buttons(&s, AHEAD), A);
        for hold in [ACT_HOLD_JUMP, ACT_HOLD_BUTT_SLIDE, ACT_HOLD_FREEFALL_LAND] {
            assert!(!hands_free(&at(hold, [0.; 3])));
        }
        assert!(hands_free(&at(ACT_AIR_THROW_LAND, [0.; 3])));
    }
}
