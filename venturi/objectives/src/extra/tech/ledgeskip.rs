//! `Tech::LedgeSkip` (technique `ledgeskip`): generalized ledge-grab skip
//! directive targeting `17f` `ACT_LEDGE_GRAB` (`0x0800_034B`) +
//! `ACT_LEDGE_CLIMB_FAST` (`0x0000_054F`) pockets (`RR:100c`, `WF` Tower
//! `y=5376`, `RR:S4`, `BitFS`, `LLL`, `SSL`).
//!
//! When Mario is grounded or airborne approaching a higher floor edge within
//! `~300u` horizontally and `dy ∈ [40..320]` (`check_ledge_grab` climbs up to
//! 160u above Mario's hands, so ledges 40..320u above Mario's current height
//! are the prime `ACT_LEDGE_GRAB` / `ACT_LEDGE_CLIMB_FAST` traps), this
//! directive explores direct floor landings above the ledge via dive-rollout,
//! jump-kick, wall-kick, double-jump, or sideflip air-cancel while strictly
//! rejecting `ACT_LEDGE_GRAB` / `ACT_LEDGE_CLIMB_*`.

use std::f32::consts::TAU;
use std::sync::Arc;

use obrrt_core::buttons::{A_BUTTON, B_BUTTON};
use obrrt_core::geo::Tri;
use obrrt_core::layout::{ACT_FLAG_AIR, ACT_FLAG_HANGING, ACT_FLAG_ON_POLE, ACT_FLAG_SWIMMING};
use obrrt_core::{DenseKeep, Eta, GaBudget, GamePad, Mem, Obj, Objective, PadOverlay, Precision, St};

/// Exact SM64 ledge-grab & ledge-climb action IDs (`include/sm64.h`).
pub const ACT_LEDGE_GRAB: u32 = 0x0800_034B;
pub const ACT_LEDGE_CLIMB_SLOW_1: u32 = 0x0000_054C;
pub const ACT_LEDGE_CLIMB_SLOW_2: u32 = 0x0000_054D;
pub const ACT_LEDGE_CLIMB_DOWN: u32 = 0x0000_054E;
pub const ACT_LEDGE_CLIMB_FAST: u32 = 0x0000_054F;

const ACT_JUMP: u32 = 0x0300_0880;
const ACT_DOUBLE_JUMP: u32 = 0x0300_0881;
const ACT_SIDE_FLIP: u32 = 0x0100_0887;
const ACT_WALL_KICK_AIR: u32 = 0x0300_0886;
const ACT_DIVE: u32 = 0x0188_088A;
const ACT_JUMP_KICK: u32 = 0x0180_08AC;
const ACT_AIR_HIT_WALL: u32 = 0x0000_08A7;
const ACT_SOFT_BONK: u32 = 0x0102_08B6;
const ACT_DIVE_SLIDE: u32 = 0x0088_0456;
const ACT_STOMACH_SLIDE: u32 = 0x008C_0453;

/// Horizontal scan radius ahead of Mario for a higher ledge edge (world units).
pub const LEDGE_SCAN_DIST: f32 = 300.0;
/// Minimum vertical rise above Mario's current `pos.y` to qualify as a ledge skip.
pub const LEDGE_MIN_DY: f32 = 40.0;
/// Maximum vertical rise above Mario's current `pos.y` reachable via ledge skip.
pub const LEDGE_MAX_DY: f32 = 320.0;

/// True when `action` is `ACT_LEDGE_GRAB` or any `ACT_LEDGE_CLIMB_*` action.
#[inline]
pub fn is_ledge_action(action: u32) -> bool {
    action == ACT_LEDGE_GRAB || (ACT_LEDGE_CLIMB_SLOW_1..=ACT_LEDGE_CLIMB_FAST).contains(&action)
}

#[inline]
fn is_skip_air_move(action: u32) -> bool {
    matches!(
        action,
        ACT_JUMP_KICK | ACT_DIVE | ACT_WALL_KICK_AIR | ACT_DOUBLE_JUMP | ACT_SIDE_FLIP
    )
}

fn heading_xz(s: &St) -> [f32; 2] {
    let vh = s.vel[0].hypot(s.vel[2]);
    if vh > 4.0 {
        [s.vel[0] / vh, s.vel[2] / vh]
    } else {
        let yaw = s.yaw as f32 * TAU / 65536.0;
        [yaw.sin(), yaw.cos()]
    }
}

fn is_ledge_marker_obj(o: &Obj) -> bool {
    if o.home == [0.0; 3] {
        return false;
    }
    if o.interact_type != 0 {
        return true;
    }
    let n = o.bhv_name();
    n.contains("Coin")
        || n.contains("Star")
        || n.contains("Platform")
        || n.contains("Box")
        || n.contains("Switch")
        || n.contains("Elevator")
}

/// Probes static floor triangles within `<= 300u` horizontally ahead of `pos`
/// (straight + ±25° fan) for a higher solid floor (`dy ∈ [40..=320]`) above
/// water and void.
pub fn higher_ledge_in_floors(
    floors: &[Tri],
    pos: [f32; 3],
    heading: [f32; 2],
    water_level: i16,
) -> Option<[f32; 3]> {
    let wl = water_level as f32 + 40.0;
    let (c, s) = (25.0f32.to_radians().cos(), 25.0f32.to_radians().sin());
    let dirs = [
        heading,
        [heading[0] * c - heading[1] * s, heading[0] * s + heading[1] * c],
        [heading[0] * c + heading[1] * s, -heading[0] * s + heading[1] * c],
    ];
    let y_cap = pos[1] + LEDGE_MAX_DY + 16.0;
    for dist in [70.0f32, 140.0, 220.0, LEDGE_SCAN_DIST] {
        for dir in dirs {
            let x = pos[0] + dir[0] * dist;
            let z = pos[2] + dir[1] * dist;
            if let Some(fy) = obrrt_core::geo::floor_below(floors, x, z, y_cap) {
                let dy = fy - pos[1];
                if (LEDGE_MIN_DY..=LEDGE_MAX_DY).contains(&dy) && fy > -10500.0 && fy > wl {
                    return Some([x, fy, z]);
                }
            }
        }
    }
    None
}

/// Detects a higher ledge edge within `~300u` horizontally ahead of Mario
/// (`dy ∈ [40..=320]`) via static floor geometry and/or elevated marker objects.
pub fn higher_ledge_ahead(s: &St) -> Option<[f32; 3]> {
    let heading = heading_xz(s);
    if let Some(ref tris) = obrrt_core::geo::static_floors(s.zone())
        && let Some(pt) = higher_ledge_in_floors(tris, s.pos, heading, s.water_level)
    {
        return Some(pt);
    }
    let wl = s.water_level as f32 + 40.0;
    let mut best: Option<([f32; 3], f32)> = None;
    for o in s.objects() {
        if Some(o.slot) == s.held_slot || !is_ledge_marker_obj(o) {
            continue;
        }
        let dy = o.pos[1] - s.pos[1];
        if !(LEDGE_MIN_DY..=LEDGE_MAX_DY).contains(&dy) || o.pos[1] <= -10500.0 || o.pos[1] <= wl {
            continue;
        }
        let dx = o.pos[0] - s.pos[0];
        let dz = o.pos[2] - s.pos[2];
        let d = dx.hypot(dz);
        if !(35.0..=LEDGE_SCAN_DIST).contains(&d) {
            continue;
        }
        let cos = (dx * heading[0] + dz * heading[1]) / d;
        if cos < 0.45 {
            continue;
        }
        if best.is_none_or(|(_, bd)| d < bd) {
            best = Some((o.pos, d));
        }
    }
    best.map(|(p, _)| p)
}

/// Generalized ledge-grab skip directive (`Tech::LedgeSkip`): land directly on
/// top of a nearby higher floor (`dy ∈ [40..320]`, `hdist <= 300u`) using
/// dive-rollout, jump-kick, wall-kick, double-jump, or sideflip air-cancel
/// while bypassing `ACT_LEDGE_GRAB` (`0x0800_034B`) / `ACT_LEDGE_CLIMB_FAST`
/// (`0x0000_054F`).
pub struct LedgeSkip {
    zone: (u16, u8),
    target: [f32; 3],
    start_frame: u32,
    key: String,
}

impl LedgeSkip {
    pub fn for_target(b: &St, target: [f32; 3]) -> Self {
        let q = |v: f32| (v / 128.0).round() as i32 * 128;
        let key = format!(
            "Tech::LedgeSkip ({},{},{})",
            q(target[0]),
            q(target[1]),
            q(target[2])
        );
        Self {
            zone: b.zone(),
            target,
            start_frame: b.frame,
            key,
        }
    }

    pub fn applies(s: &St) -> Option<[f32; 3]> {
        if !s.alive()
            || !s.controllable()
            || is_ledge_action(s.action)
            || s.action & (ACT_FLAG_SWIMMING | ACT_FLAG_ON_POLE | ACT_FLAG_HANGING) != 0
        {
            return None;
        }
        higher_ledge_ahead(s)
    }

    pub fn target(&self) -> [f32; 3] {
        self.target
    }
}

/// Action-assist overlay for `Tech::LedgeSkip`:
/// - On `ACT_AIR_HIT_WALL` / `ACT_SOFT_BONK`, forces a fresh `A_BUTTON` edge
///   for an immediate first-frame wall-kick onto the ledge.
/// - On `ACT_DIVE_SLIDE` / `ACT_STOMACH_SLIDE` once above/on the ledge top,
///   forces a fresh `A_BUTTON` edge for an immediate dive-rollout (`ACT_FORWARD_ROLLOUT`).
/// - Leaves jump / double-jump / sideflip / jump-kick / dive initiation free
///   for the GA while flagging the ledge approach apex as key frames.
pub fn ledge_skip_overlay(target: [f32; 3]) -> PadOverlay {
    PadOverlay::keyed(move |traj, played, genome| {
        let Some(s) = traj.last() else {
            return (genome, false);
        };
        let held_a = played.last().is_some_and(|p| p.button & A_BUTTON != 0);
        // First-frame wall-kick on contact.
        if matches!(s.action, ACT_AIR_HIT_WALL | ACT_SOFT_BONK) {
            let btn = if held_a {
                genome.button & !A_BUTTON
            } else {
                genome.button | A_BUTTON
            };
            return (GamePad::new(btn, genome.stick_x, genome.stick_y), true);
        }
        // Instant rollout after dive-landing onto the upper ledge.
        if matches!(s.action, ACT_DIVE_SLIDE | ACT_STOMACH_SLIDE) && s.floor_y >= target[1] - 24.0 {
            let btn = if held_a {
                genome.button & !A_BUTTON
            } else {
                genome.button | A_BUTTON
            };
            return (GamePad::new(btn, genome.stick_x, genome.stick_y), true);
        }
        // Key frame near ledge apex / jump-kick / dive-rollout timing window.
        let hd = s.hdist(target);
        let near_apex = s.action & ACT_FLAG_AIR != 0
            && hd <= 180.0
            && s.pos[1] >= target[1] - 110.0
            && s.vel[1] <= 24.0;
        let pre_launch = s.action & ACT_FLAG_AIR == 0 && hd <= 220.0 && s.pos[1] < target[1] - 25.0;
        (genome, near_apex || pre_launch)
    })
}

impl Objective for LedgeSkip {
    fn kind(&self) -> &'static str {
        "Tech::LedgeSkip"
    }

    fn key(&self) -> String {
        self.key.clone()
    }

    fn obj_weight(&self, _b: &St) -> f64 {
        6.0
    }

    fn base_criteria(&self, s: &St) -> bool {
        s.zone() == self.zone
            && s.alive()
            && s.controllable()
            && !is_ledge_action(s.action)
            && s.action & (ACT_FLAG_SWIMMING | ACT_FLAG_ON_POLE | ACT_FLAG_HANGING) == 0
            && s.hdist(self.target) <= LEDGE_SCAN_DIST + 60.0
            && s.pos[1] < self.target[1] - 20.0
    }

    fn eta(&self, s: &St, start: &St, _mem: &mut Mem) -> Eta {
        if !s.alive() || s.zone() != self.zone || is_ledge_action(s.action) {
            return Eta::Lost;
        }
        let hd = s.hdist(self.target);
        let on_top_floor = s.pos[1] >= self.target[1] - 12.0 && s.floor_y >= self.target[1] - 12.0;
        let grounded = (s.action & ACT_FLAG_AIR) == 0;
        if grounded && on_top_floor && hd <= 260.0 {
            if matches!(s.action, ACT_DIVE_SLIDE | ACT_STOMACH_SLIDE) {
                // One rollout frame away from clean upright landing.
                return Eta::Frames(1.0);
            }
            return Eta::Done;
        }
        let y_rem = (self.target[1] + 15.0 - s.pos[1]).max(0.0);
        let h_rem = (hd - 40.0).max(0.0);
        let base = (y_rem / 45.0 + h_rem / 36.0) as f64;
        let move_bonus = if is_skip_air_move(s.action) && s.pos[1] > start.pos[1] {
            1.5
        } else if s.action == ACT_AIR_HIT_WALL {
            1.0
        } else {
            0.0
        };
        let speed_bonus = (s.forward_vel.clamp(0.0, 48.0) as f64) * 0.04;
        Eta::Frames((base - move_bonus - speed_bonus).max(1.2))
    }

    fn done_frames(&self, s: &St, _mem: &Mem) -> f64 {
        let dt = s.frame.saturating_sub(self.start_frame) as f64;
        (dt - (s.forward_vel.clamp(0.0, 48.0) as f64) * 0.05).max(0.0)
    }

    fn steer_target(&self, _s: &St) -> Option<[f32; 3]> {
        Some(self.target)
    }

    fn steer_button(&self, s: &St) -> u16 {
        if matches!(s.action, ACT_AIR_HIT_WALL | ACT_SOFT_BONK) {
            return A_BUTTON;
        }
        if matches!(s.action, ACT_DIVE_SLIDE | ACT_STOMACH_SLIDE) && s.floor_y >= self.target[1] - 24.0 {
            return A_BUTTON;
        }
        let hd = s.hdist(self.target);
        if s.action & ACT_FLAG_AIR != 0
            && matches!(s.action, ACT_JUMP | ACT_DOUBLE_JUMP | ACT_SIDE_FLIP)
            && hd <= 140.0
            && s.pos[1] >= self.target[1] - 95.0
            && s.vel[1] <= 8.0
        {
            return B_BUTTON;
        }
        if s.action & ACT_FLAG_AIR == 0 && hd <= 160.0 && s.pos[1] < self.target[1] - 35.0 {
            return A_BUTTON;
        }
        0
    }

    fn pad_overlay(&self) -> Option<PadOverlay> {
        Some(ledge_skip_overlay(self.target))
    }

    fn ga_budget(&self) -> Option<GaBudget> {
        Some(GaBudget { population: 18, generations: 5, horizon: 55 })
    }

    fn dense_keep(&self) -> DenseKeep {
        DenseKeep::Every { n: 2, air: true }
    }

    fn precision(&self) -> Precision {
        Precision::Precise
    }

    fn success_value(&self) -> f64 {
        6.0
    }

    fn exists_in(&self, s: &St) -> bool {
        s.alive() && s.zone() == self.zone
    }

    fn kinship(&self) -> u32 {
        8
    }
}

pub fn generate_level(b: &St, out: &mut Vec<Arc<dyn Objective>>) {
    obrrt_core::geo::want_static_floors();
    if let Some(target) = LedgeSkip::applies(b) {
        out.push(Arc::new(LedgeSkip::for_target(b, target)));
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::extra::tech::testkit::{ACT_WALKING, obj, st, with};
    use obrrt_core::layout::LEVEL_RR;

    fn flat_tri(x0: f32, x1: f32, z0: f32, z1: f32, y: f32) -> [Tri; 2] {
        [
            Tri {
                v: [[x0, y, z0], [x1, y, z0], [x1, y, z1]],
                n: [0.0, 1.0, 0.0],
                kind: 0,
                room: 0,
            },
            Tri {
                v: [[x0, y, z0], [x1, y, z1], [x0, y, z1]],
                n: [0.0, 1.0, 0.0],
                kind: 0,
                room: 0,
            },
        ]
    }

    #[test]
    fn detects_higher_ledge_within_300u_and_dy_40_to_320() {
        let tris = flat_tri(-200.0, 200.0, 100.0, 400.0, 200.0);
        // Facing +Z ([0, 1]), 140u from ledge at y=200 (dy = +200) -> detected!
        let hit = higher_ledge_in_floors(&tris, [0.0, 0.0, 0.0], [0.0, 1.0], -11000);
        assert!(hit.is_some(), "expected ledge at dy=+200 within 300u ahead");
        assert!((hit.unwrap()[1] - 200.0).abs() < 1.0);

        // Too high (dy = +400 > 320) -> ignored.
        let too_high = flat_tri(-200.0, 200.0, 100.0, 400.0, 400.0);
        assert!(higher_ledge_in_floors(&too_high, [0.0, 0.0, 0.0], [0.0, 1.0], -11000).is_none());

        // Too low (dy = +20 < 40) -> ignored.
        let too_low = flat_tri(-200.0, 200.0, 100.0, 400.0, 20.0);
        assert!(higher_ledge_in_floors(&too_low, [0.0, 0.0, 0.0], [0.0, 1.0], -11000).is_none());

        // Behind Mario (facing -Z) -> ignored.
        assert!(higher_ledge_in_floors(&tris, [0.0, 0.0, 0.0], [0.0, -1.0], -11000).is_none());
    }

    #[test]
    fn ledge_skip_rejects_ledge_grab_and_rewards_direct_top_landing() {
        let mut coin = obj("bhvYellowCoin", 12, [0.0, 180.0, 180.0], 0, 0);
        coin.interact_type = 0x10;
        let mut start = with(st(LEVEL_RR, 1, [0.0, 0.0, 0.0], ACT_WALKING), vec![coin]);
        start.yaw = 0; // facing +Z
        start.forward_vel = 32.0;

        let mut out = Vec::new();
        generate_level(&start, &mut out);
        assert_eq!(out.len(), 1, "should generate Tech::LedgeSkip for +180u ledge 180u ahead");
        let dir = &out[0];
        assert_eq!(dir.kind(), "Tech::LedgeSkip");
        assert!(dir.pad_overlay().is_some());

        let mut mem = Mem::default();
        // Entering ACT_LEDGE_GRAB or ACT_LEDGE_CLIMB_FAST -> immediately Eta::Lost!
        let mut grab = start.clone();
        grab.pos = [0.0, 120.0, 170.0];
        grab.action = ACT_LEDGE_GRAB;
        assert_eq!(dir.eta(&grab, &start, &mut mem), Eta::Lost);

        let mut climb = grab.clone();
        climb.action = ACT_LEDGE_CLIMB_FAST;
        assert_eq!(dir.eta(&climb, &start, &mut mem), Eta::Lost);

        // Mid-air jump-kick / wall-kick approaching top -> strictly lower ETA than start.
        let Eta::Frames(e0) = dir.eta(&start, &start, &mut mem) else {
            panic!("expected finite start ETA");
        };
        let mut kick = start.clone();
        kick.pos = [0.0, 140.0, 120.0];
        kick.action = ACT_JUMP_KICK;
        kick.forward_vel = 26.0;
        let Eta::Frames(e_kick) = dir.eta(&kick, &start, &mut mem) else {
            panic!("expected finite kick ETA");
        };
        assert!(e_kick < e0, "rising jump-kick toward ledge ({e_kick:.2}) must beat start ({e0:.2})");

        // Direct grounded landing on top floor without ledge grab -> Eta::Done!
        let mut landed = start.clone();
        landed.frame = 18;
        landed.pos = [0.0, 180.0, 180.0];
        landed.floor_y = 180.0;
        landed.action = ACT_WALKING;
        landed.forward_vel = 30.0;
        assert_eq!(dir.eta(&landed, &start, &mut mem), Eta::Done);

        // Overlay forces fresh A on ACT_AIR_HIT_WALL and on top-floor ACT_DIVE_SLIDE.
        let ov = dir.pad_overlay().unwrap();
        let mut hit_wall = start.clone();
        hit_wall.action = ACT_AIR_HIT_WALL;
        let (p_wk, k_wk) = ov.pad_keyed(&[hit_wall], &[], GamePad::new(0, 0, 127));
        assert!(k_wk);
        assert_ne!(p_wk.button & A_BUTTON, 0, "overlay must press A on ACT_AIR_HIT_WALL");

        let mut slide_top = landed.clone();
        slide_top.action = ACT_DIVE_SLIDE;
        let (p_roll, k_roll) = ov.pad_keyed(&[slide_top], &[], GamePad::new(0, 0, 127));
        assert!(k_roll);
        assert_ne!(p_roll.button & A_BUTTON, 0, "overlay must press A for dive-rollout on top floor");
    }
}
