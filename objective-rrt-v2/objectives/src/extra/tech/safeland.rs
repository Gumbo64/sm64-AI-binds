//! `Tech::SafeLand` (technique `safeland`): cancel fall damage and the
//! 82-frame `ACT_HARD_BACKWARD_GROUND_KB` faceplant stun when falling fast
//! toward solid ground.
//!
//! Decomp facts (`mario_actions_airborne.c`, measured in `moves/arcs.rs`):
//! - `check_fall_damage` fires on landing when `vel.y < -55` and
//!   `peakHeight - y > 1150` (2 wedges) or `> 3000` (4 wedges + 82-frame
//!   `ACT_HARD_BACKWARD_GROUND_KB`).
//! - A ground pound does **not** avoid fall damage (its spin raises
//!   `peakHeight` first and `act_ground_pound` still checks fall damage).
//! - Pressing `B` in midair cancels fall damage cleanly in two ways:
//!   1. **Air kick (`ACT_JUMP_KICK`, when `fv <= 28` in a jump action):**
//!      sets `vel.y = +20`, resetting `peakHeight = pos.y`. Triggered within
//!      ~380u of the floor, Mario lands with `vel.y > -55` and zero damage.
//!   2. **Air dive (`ACT_DIVE`, when `fv > 28` or in `ACT_FREEFALL`):**
//!      lands directly in `ACT_DIVE_SLIDE`, which **never** checks fall
//!      damage from any height; pressing `A` rolls out immediately.
//! - Wall kicks (`ACT_WALL_KICK_AIR`) and ledge grabs (`ACT_LEDGE_GRAB`)
//!   also cancel fall damage cleanly.

use std::f32::consts::TAU;
use std::sync::Arc;

use obrrt_core::buttons::{A_BUTTON, B_BUTTON};
use obrrt_core::geo::Tri;
use obrrt_core::layout::{ACT_FLAG_AIR, ACT_FLAG_HANGING, ACT_FLAG_ON_POLE, ACT_FLAG_SWIMMING};
use obrrt_core::{DenseKeep, Eta, GaBudget, GamePad, Mem, Obj, Objective, PadOverlay, Precision, St, frames_for};

const ACT_FREEFALL: u32 = 0x0100_088C;
const ACT_DIVE: u32 = 0x0188_088A;
const ACT_JUMP_KICK: u32 = 0x0180_08AC;
const ACT_GROUND_POUND: u32 = 0x0080_08A9;
const ACT_WALL_KICK_AIR: u32 = 0x0300_0886;
const ACT_AIR_HIT_WALL: u32 = 0x0000_08A7;
const ACT_LEDGE_GRAB: u32 = 0x0800_034B;
const ACT_DIVE_SLIDE: u32 = 0x0088_0456;
const ACT_STOMACH_SLIDE: u32 = 0x008C_0453;
const ACT_BUTT_SLIDE: u32 = 0x0084_0452;
const ACT_TWIRLING: u32 = 0x1080_08A4;
const ACT_FLYING: u32 = 0x1088_0899;
const ACT_RIDING_HOOT: u32 = 0x0080_08A8;

/// `Mem::flags`: pre-drop start has stepped off the upper ledge into the air.
const MEM_LEFT_LEDGE: u32 = 1 << 0;
/// `Mem::flags`: pre-drop start has descended at least 350u down the drop.
const MEM_DEEP_DROP: u32 = 1 << 1;
/// Minimum vertical drop (units) ahead of Mario to trigger pre-drop SafeLand.
const DROP_MIN_DY: f32 = 700.0;
/// Maximum horizontal scan radius for pre-drop detection (tight cliff-edge band so
/// elevated walkways over void like BitS never spam SafeLand).
const DROP_SCAN_DIST: f32 = 450.0;
/// Minimum vertical drop (units) required for a non-plummeting landing to count as Done.
const SAFE_DONE_MIN_DROP: f32 = 600.0;

/// Fall-damage and bonk knockback actions (`Lost` for SafeLand).
fn is_kb(a: u32) -> bool {
    matches!(
        a,
        0x0002_0460 // ACT_HARD_BACKWARD_GROUND_KB
            | 0x0002_0461 // ACT_HARD_FORWARD_GROUND_KB
            | 0x0002_0462 // ACT_BACKWARD_GROUND_KB
            | 0x0002_0463 // ACT_FORWARD_GROUND_KB
            | 0x0002_0464 // ACT_SOFT_BACKWARD_GROUND_KB
            | 0x0002_0465 // ACT_SOFT_FORWARD_GROUND_KB
            | 0x0002_0466 // ACT_GROUND_BONK
            | 0x0102_08B0 // ACT_BACKWARD_AIR_KB
            | 0x0102_08B1 // ACT_FORWARD_AIR_KB
            | 0x0102_08B2 // ACT_HARD_FORWARD_AIR_KB
            | 0x0102_08B3 // ACT_HARD_BACKWARD_AIR_KB
    )
}

fn already_safe_air(a: u32) -> bool {
    matches!(a, ACT_DIVE | ACT_TWIRLING | ACT_FLYING | ACT_RIDING_HOOT)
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

fn is_drop_marker_obj(o: &Obj) -> bool {
    if o.home == [0.0; 3] {
        return false;
    }
    if o.interact_type != 0 {
        return true;
    }
    let n = o.bhv_name();
    n.contains("Coin")
        || n.contains("Star")
        || n.contains("Warp")
        || n.contains("Platform")
        || n.contains("Elevator")
        || n.contains("Box")
        || n.contains("Switch")
}

/// Probes static floor triangles ahead of `pos` along `heading` (and a ±28° fan)
/// for a solid drop of at least [`DROP_MIN_DY`] units above water and void.
pub fn drop_ahead_in_floors(floors: &[Tri], pos: [f32; 3], heading: [f32; 2], water_level: i16) -> Option<[f32; 3]> {
    let wl = water_level as f32 + 40.0;
    // Fan angles: straight ahead, +28 deg, -28 deg.
    let (c, s) = (28.0f32.to_radians().cos(), 28.0f32.to_radians().sin());
    let dirs = [
        heading,
        [heading[0] * c - heading[1] * s, heading[0] * s + heading[1] * c],
        [heading[0] * c + heading[1] * s, -heading[0] * s + heading[1] * c],
    ];
    for dist in [140.0f32, 280.0, 420.0] {
        for dir in dirs {
            let x = pos[0] + dir[0] * dist;
            let z = pos[2] + dir[1] * dist;
            if let Some(fy) = obrrt_core::geo::floor_below(floors, x, z, pos[1] + 78.0)
                && pos[1] - fy >= DROP_MIN_DY
                && fy > -10500.0
                && fy > wl
            {
                return Some([x, fy, z]);
            }
        }
    }
    None
}

/// Detects a high solid drop (> 700u below Mario within 450u horizontally ahead) via
/// static floor geometry and/or nearby ahead lower marker objects over solid ground.
pub fn high_drop_ahead(s: &St) -> Option<[f32; 3]> {
    let heading = heading_xz(s);
    let floors = obrrt_core::geo::static_floors(s.zone());
    if let Some(ref tris) = floors
        && let Some(pt) = drop_ahead_in_floors(tris, s.pos, heading, s.water_level)
    {
        return Some(pt);
    }
    let wl = s.water_level as f32 + 40.0;
    let mut best: Option<([f32; 3], f32)> = None;
    for o in s.objects() {
        if Some(o.slot) == s.held_slot || !is_drop_marker_obj(o) {
            continue;
        }
        if s.pos[1] - o.pos[1] < DROP_MIN_DY || o.pos[1] <= -10500.0 || o.pos[1] <= wl {
            continue;
        }
        let dx = o.pos[0] - s.pos[0];
        let dz = o.pos[2] - s.pos[2];
        let d = dx.hypot(dz);
        if d > DROP_SCAN_DIST || d < 1.0 {
            continue;
        }
        // Only consider drops generally AHEAD of Mario (not earlier platforms behind him).
        let cos = (dx * heading[0] + dz * heading[1]) / d;
        if cos < 0.45 {
            continue;
        }
        // When static floors are loaded, require a REAL solid lower floor below the marker
        // (never treat floating objects over BitS void as a solid drop!).
        if let Some(ref tris) = floors {
            let Some(fy) = obrrt_core::geo::floor_below(tris, o.pos[0], o.pos[2], s.pos[1] + 78.0) else {
                continue;
            };
            if fy <= -10500.0 || fy <= wl || s.pos[1] - fy < DROP_MIN_DY {
                continue;
            }
        }
        if best.is_none_or(|(_, bd)| d < bd) {
            best = Some((o.pos, d));
        }
    }
    best.map(|(p, _)| p)
}

pub struct SafeLand;

impl SafeLand {
    pub fn applies(s: &St) -> bool {
        if !s.alive()
            || !s.controllable()
            || already_safe_air(s.action)
            || is_kb(s.action)
            || s.action & (ACT_FLAG_SWIMMING | ACT_FLAG_ON_POLE | ACT_FLAG_HANGING) != 0
        {
            return false;
        }
        let h = s.pos[1] - s.floor_y;
        let solid_below = s.floor_y > -10500.0 && s.floor_y > s.water_level as f32 + 40.0;
        if s.action & ACT_FLAG_AIR != 0 {
            // Only fire airborne when genuinely falling toward a solid floor (never over void!).
            if solid_below && ((s.vel[1] <= -35.0 && h >= 180.0) || (s.vel[1] <= -20.0 && h >= 220.0)) {
                return true;
            }
            if solid_below && ((h >= 400.0 && s.vel[1] <= 0.0) || h >= DROP_MIN_DY) {
                return true;
            }
            return false;
        }
        // Grounded pre-drop setup ONLY right at a verified >700u solid drop ahead (<= 450u).
        high_drop_ahead(s).is_some()
    }
}

impl Objective for SafeLand {
    fn dense_keep(&self) -> DenseKeep {
        DenseKeep::Every { n: 2, air: true }
    }
    fn precision(&self) -> Precision {
        Precision::Precise
    }
    fn kind(&self) -> &'static str {
        "Tech::SafeLand"
    }
    fn key(&self) -> String {
        "Tech::SafeLand".to_string()
    }
    fn obj_weight(&self, _b: &St) -> f64 {
        12.0
    }
    fn base_criteria(&self, s: &St) -> bool {
        Self::applies(s)
    }
    fn ga_budget(&self) -> Option<GaBudget> {
        Some(GaBudget { population: 16, generations: 4, horizon: 110 })
    }
    fn eta(&self, s: &St, start: &St, mem: &mut Mem) -> Eta {
        if !s.alive() || s.zone() != start.zone() || s.health < start.health || is_kb(s.action) {
            return Eta::Lost;
        }
        let landed_clean = (s.action & ACT_FLAG_AIR == 0) && !is_kb(s.action);
        let caught_ledge = s.action == ACT_LEDGE_GRAB;
        let wall_kicked = s.action == ACT_WALL_KICK_AIR && s.vel[1] > 30.0;
        let h = (s.pos[1] - s.floor_y).max(0.0);

        let pre_drop_start = (start.action & ACT_FLAG_AIR == 0)
            || (start.vel[1] > -35.0 && (start.pos[1] - start.floor_y) < SAFE_DONE_MIN_DROP);
        let drop = (start.pos[1] - s.pos[1]).max(0.0);
        if !pre_drop_start {
            if caught_ledge || wall_kicked {
                return Eta::Done;
            }
            if landed_clean {
                // Require genuine fall-damage-range descent or fast plummet (never trivial hops).
                return if start.vel[1] <= -35.0 || drop >= SAFE_DONE_MIN_DROP || (start.pos[1] - start.floor_y) >= SAFE_DONE_MIN_DROP {
                    Eta::Done
                } else {
                    Eta::Lost
                };
            }
            let base = (h / 55.0) as f64;
            // Strongly reward entering an air-kick, dive, or wall-kick contact before touchdown.
            let bonus = if matches!(s.action, ACT_DIVE | ACT_JUMP_KICK) {
                8.0
            } else if s.action == ACT_AIR_HIT_WALL {
                5.0
            } else {
                0.0
            };
            return Eta::Frames((base - bonus).max(1.0));
        }

        // Pre-drop state machine: Mario must actually leave the upper ledge and descend
        // into fall-damage range before landing / catching counts as Done.
        if s.action & ACT_FLAG_AIR != 0 && (drop >= 120.0 || h >= 450.0) {
            mem.flags |= MEM_LEFT_LEDGE;
        }
        if drop >= SAFE_DONE_MIN_DROP {
            mem.flags |= MEM_DEEP_DROP;
        }
        if (caught_ledge || wall_kicked) && drop >= 250.0 {
            return Eta::Done;
        }
        let slope_catch =
            matches!(s.action, ACT_DIVE_SLIDE | ACT_STOMACH_SLIDE | ACT_BUTT_SLIDE) && s.floor_normal[1] < 0.96;
        if landed_clean && (mem.flags & MEM_DEEP_DROP != 0 || drop >= SAFE_DONE_MIN_DROP || (slope_catch && drop >= 400.0)) {
            return Eta::Done;
        }
        if mem.flags & MEM_LEFT_LEDGE == 0 {
            let d = high_drop_ahead(s)
                .or_else(|| high_drop_ahead(start))
                .map(|pt| s.hdist(pt))
                .unwrap_or(450.0);
            return Eta::Frames((24.0 + frames_for(d)).clamp(24.0, 60.0));
        }
        let rem_drop = (SAFE_DONE_MIN_DROP - drop).max(0.0);
        let base = (h.min(1800.0) / 90.0 + rem_drop / 120.0) as f64;
        let bonus = if matches!(s.action, ACT_DIVE | ACT_JUMP_KICK) {
            5.0
        } else if s.action == ACT_AIR_HIT_WALL {
            4.0
        } else {
            0.0
        };
        Eta::Frames((base - bonus).clamp(1.0, 22.0))
    }
    fn success_value(&self) -> f64 {
        6.0
    }
    fn steer_target(&self, s: &St) -> Option<[f32; 3]> {
        if s.action & ACT_FLAG_AIR == 0
            && let Some(pt) = high_drop_ahead(s)
        {
            return Some([pt[0], s.pos[1], pt[2]]);
        }
        let [dx, dz] = heading_xz(s);
        Some([s.pos[0] + dx * 300.0, s.floor_y, s.pos[2] + dz * 300.0])
    }
    fn steer_button(&self, s: &St) -> u16 {
        if matches!(s.action, ACT_DIVE_SLIDE | ACT_STOMACH_SLIDE) {
            return A_BUTTON;
        }
        if s.action == ACT_AIR_HIT_WALL {
            return A_BUTTON;
        }
        if s.action & ACT_FLAG_AIR != 0 && !matches!(s.action, ACT_DIVE | ACT_JUMP_KICK | ACT_GROUND_POUND) {
            let h = s.pos[1] - s.floor_y;
            if (s.action == ACT_FREEFALL && s.vel[1] <= -48.0 && h <= 650.0) || (s.vel[1] <= -40.0 && h <= 380.0) {
                return B_BUTTON;
            }
        }
        0
    }
    fn pad_overlay(&self) -> Option<PadOverlay> {
        Some(PadOverlay::keyed(|traj, played, genome| {
            let Some(s) = traj.last() else {
                return (genome, false);
            };
            let held_a = played.last().is_some_and(|p| p.button & A_BUTTON != 0);
            // Key frame 1: wall-kick contact — force a fresh A press to cancel fall cleanly.
            if s.action == ACT_AIR_HIT_WALL {
                let btn = if held_a { genome.button & !A_BUTTON } else { genome.button | A_BUTTON };
                return (GamePad::new(btn, genome.stick_x, genome.stick_y), true);
            }
            // Slide rollout recovery right after dive-land.
            if matches!(s.action, ACT_DIVE_SLIDE | ACT_STOMACH_SLIDE) {
                let btn = if held_a { genome.button & !A_BUTTON } else { genome.button | A_BUTTON };
                return (GamePad::new(btn, genome.stick_x, genome.stick_y), true);
            }
            let h = s.pos[1] - s.floor_y;
            // Key frame 2: pre-touchdown dive/air-kick window (h <= 250u).
            if s.action & ACT_FLAG_AIR != 0 && !already_safe_air(s.action) && s.vel[1] <= -20.0 && h <= 250.0 {
                return (genome, true);
            }
            // Key frame 3: ledge drop-off transition (just stepped off ledge or approaching edge).
            let just_dropped = s.action & ACT_FLAG_AIR != 0
                && traj.len() >= 2
                && (traj[traj.len() - 2].action & ACT_FLAG_AIR == 0);
            let at_ledge_edge = s.action & ACT_FLAG_AIR == 0
                && high_drop_ahead(s).is_some_and(|pt| s.hdist(pt) <= 260.0);
            (genome, just_dropped || at_ledge_edge)
        }))
    }
    fn exists_in(&self, s: &St) -> bool {
        s.alive()
    }
    fn kinship(&self) -> u32 {
        8
    }
}

pub fn generate_level(b: &St, out: &mut Vec<Arc<dyn Objective>>) {
    obrrt_core::geo::want_static_floors();
    if SafeLand::applies(b) {
        out.push(Arc::new(SafeLand));
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::extra::tech::testkit::{ACT_WALKING, obj, st, with};
    use obrrt_core::fold;

    #[test]
    fn applies_only_when_falling_high_over_solid_floor() {
        let mut s = st(24, 1, [0.0, 2000.0, 0.0], ACT_FREEFALL);
        s.floor_y = 0.0;
        s.vel[1] = -55.0;
        assert!(SafeLand::applies(&s));

        // Grounded: not offered.
        let g = st(24, 1, [0.0, 0.0, 0.0], ACT_WALKING);
        assert!(!SafeLand::applies(&g));

        // Already diving: not offered.
        let mut d = s.clone();
        d.action = ACT_DIVE;
        assert!(!SafeLand::applies(&d));

        // Over water: not offered.
        let mut w = s.clone();
        w.water_level = 100;
        assert!(!SafeLand::applies(&w));
    }

    #[test]
    fn eta_rewards_clean_land_and_rejects_fall_damage() {
        let mut start = st(24, 1, [0.0, 2000.0, 0.0], ACT_FREEFALL);
        start.floor_y = 0.0;
        start.vel[1] = -60.0;

        let mut mem = Mem::default();
        let o = SafeLand;

        // Clean landing in dive slide: Done!
        let mut ok = start.clone();
        ok.pos[1] = 0.0;
        ok.action = ACT_DIVE_SLIDE;
        assert!(matches!(o.eta(&ok, &start, &mut mem), Eta::Done));

        // Took fall damage: Lost!
        let mut hurt = start.clone();
        hurt.pos[1] = 0.0;
        hurt.action = 0x0002_0460;
        hurt.health = start.health - 0x400;
        assert!(matches!(o.eta(&hurt, &start, &mut mem), Eta::Lost));

        // B pressed near floor when falling fast.
        let mut low = start.clone();
        low.pos[1] = 300.0;
        assert_eq!(o.steer_button(&low), B_BUTTON);
    }

    #[test]
    fn pre_drop_activation_static_floor_and_lower_obj_with_non_spam_guard() {
        // Real descent over solid floor (vel_y = -22, h = 400): airborne gate applies!
        let mut gentle = st(24, 1, [0.0, 400.0, 0.0], ACT_FREEFALL);
        gentle.floor_y = 0.0;
        gentle.vel[1] = -22.0;
        assert!(SafeLand::applies(&gentle));

        // Low gentle hop (vel_y = -12, h = 150, no drop ahead): must NOT spam!
        let mut low_hop = st(24, 1, [0.0, 150.0, 0.0], ACT_FREEFALL);
        low_hop.floor_y = 0.0;
        low_hop.vel[1] = -12.0;
        assert!(!SafeLand::applies(&low_hop));

        // Grounded facing +Z with a lower coin 900u below within 400u ahead -> applies!
        let mut near_coin_drop = st(24, 1, [0.0, 1000.0, 0.0], ACT_WALKING);
        near_coin_drop.yaw = 0; // +Z
        near_coin_drop = with(near_coin_drop, vec![obj("bhvYellowCoin", 3, [0.0, 100.0, 400.0], 0, 0)]);
        assert!(SafeLand::applies(&near_coin_drop));

        // Lower coin behind Mario or > 450u away: must NOT spam!
        let mut behind_coin = near_coin_drop.clone();
        behind_coin.yaw = i16::MIN; // facing -Z (away from coin)
        assert!(!SafeLand::applies(&behind_coin));
        let mut far_coin = st(24, 1, [0.0, 1000.0, 0.0], ACT_WALKING);
        far_coin = with(far_coin, vec![obj("bhvYellowCoin", 3, [0.0, 100.0, 700.0], 0, 0)]);
        assert!(!SafeLand::applies(&far_coin));

        // BitS elevated walkway over the void (zone 992): static floor at y=4000, void elsewhere,
        // plus a floating lower platform/coin 900u below over the void -> MUST NOT spam SafeLand!
        let bits_walkway = vec![
            Tri { v: [[-200.0, 4000.0, -200.0], [-200.0, 4000.0, 200.0], [200.0, 4000.0, 200.0]], n: [0.0, 1.0, 0.0], kind: 0, room: 0 },
            Tri { v: [[-200.0, 4000.0, -200.0], [200.0, 4000.0, 200.0], [200.0, 4000.0, -200.0]], n: [0.0, 1.0, 0.0], kind: 0, room: 0 },
        ];
        obrrt_core::geo::insert_static_surfaces((992, 1), bits_walkway, vec![], vec![]);
        let mut bits_walk = with(
            st(992, 1, [0.0, 4000.0, 0.0], ACT_WALKING),
            vec![obj("bhvYellowCoin", 5, [0.0, 3000.0, 350.0], 0, 0)],
        );
        bits_walk.floor_y = 4000.0;
        bits_walk.yaw = 0;
        assert!(!SafeLand::applies(&bits_walk), "elevated BitS walkway over void must NOT spam SafeLand");

        // Normal jump over BitS void (floor_y = -11000) or low hop over walkway (h=150): must NOT spam!
        let mut bits_void_jump = bits_walk.clone();
        bits_void_jump.action = ACT_FREEFALL;
        bits_void_jump.pos = [0.0, 4150.0, 250.0];
        bits_void_jump.floor_y = -11000.0;
        bits_void_jump.vel[1] = -25.0;
        assert!(!SafeLand::applies(&bits_void_jump), "airborne jump over BitS void must NOT spam SafeLand");

        // Trivial 200u descent landing on same platform must NOT return Eta::Done!
        let mut hop_start = st(24, 1, [0.0, 400.0, 0.0], ACT_FREEFALL);
        hop_start.floor_y = 0.0;
        hop_start.vel[1] = -22.0;
        let mut hop_land = hop_start.clone();
        hop_land.action = ACT_WALKING;
        hop_land.pos[1] = 200.0;
        hop_land.floor_y = 200.0;
        let mut mem = Mem::default();
        assert_ne!(SafeLand.eta(&hop_land, &hop_start, &mut mem), Eta::Done, "trivial 200u hop landing must not return Done");

        // Static floor cliff test using a dedicated synthetic zone (991, 1).
        let floors = vec![
            // Upper ledge at y=1000 (z in -200..150)
            Tri { v: [[-500.0, 1000.0, -200.0], [-500.0, 1000.0, 150.0], [500.0, 1000.0, 150.0]], n: [0.0, 1.0, 0.0], kind: 0, room: 0 },
            Tri { v: [[-500.0, 1000.0, -200.0], [500.0, 1000.0, 150.0], [500.0, 1000.0, -200.0]], n: [0.0, 1.0, 0.0], kind: 0, room: 0 },
            // Lower floor at y=0 (z in 150..1200)
            Tri { v: [[-500.0, 0.0, 150.0], [-500.0, 0.0, 1200.0], [500.0, 0.0, 1200.0]], n: [0.0, 1.0, 0.0], kind: 0, room: 0 },
            Tri { v: [[-500.0, 0.0, 150.0], [500.0, 0.0, 1200.0], [500.0, 0.0, 150.0]], n: [0.0, 1.0, 0.0], kind: 0, room: 0 },
        ];
        obrrt_core::geo::insert_static_surfaces((991, 1), floors, vec![], vec![]);

        // Facing +Z toward the cliff edge -> applies!
        let mut cliff = st(991, 1, [0.0, 1000.0, 0.0], ACT_WALKING);
        cliff.yaw = 0; // +Z
        assert!(SafeLand::applies(&cliff));

        // Standing on lower flat ground at y=0 facing +Z (no drop ahead) -> must NOT apply!
        let mut flat = st(991, 1, [0.0, 0.0, 300.0], ACT_WALKING);
        flat.yaw = 0;
        assert!(!SafeLand::applies(&flat));
    }

    #[test]
    fn pre_drop_eta_does_not_trivially_finish_on_upper_ledge_and_transitions_smoothly() {
        let mut s0 = with(
            st(24, 1, [0.0, 1000.0, 0.0], ACT_WALKING),
            vec![obj("bhvYellowCoin", 3, [0.0, 0.0, 400.0], 0, 0)],
        );
        s0.frame = 1;
        // Still grounded on upper ledge closer to drop: NOT Done, ETA decreased!
        let mut s1 = s0.clone();
        s1.frame = 5;
        s1.pos = [0.0, 1000.0, 250.0];
        // Left ledge, falling over deep floor (h=900): Phase 1!
        let mut s2 = s1.clone();
        s2.frame = 10;
        s2.action = ACT_FREEFALL;
        s2.pos = [0.0, 900.0, 350.0];
        s2.floor_y = 0.0;
        s2.vel[1] = -25.0;
        // Mid-shaft dive cancel (h=400, drop=600): lower ETA!
        let mut s3 = s2.clone();
        s3.frame = 20;
        s3.action = ACT_DIVE;
        s3.pos = [0.0, 400.0, 400.0];
        s3.vel[1] = -45.0;
        // Clean landing at bottom (y=0, ACT_DIVE_SLIDE): Done!
        let mut s4 = s3.clone();
        s4.frame = 28;
        s4.action = ACT_DIVE_SLIDE;
        s4.pos = [0.0, 0.0, 420.0];
        s4.vel[1] = 0.0;

        let (met, etas) = fold(&SafeLand, &[s0.clone(), s1, s2.clone(), s3, s4]);
        assert_eq!(met, Some(4), "{etas:?}");
        for w in etas[..4].windows(2) {
            assert!(w[1].frames() < w[0].frames(), "ETA not strictly decreasing: {etas:?}");
        }
        assert_eq!(etas[4], Eta::Done);

        // Overlay marks wall-kick contact with fresh A and marks pre-touchdown key frame.
        let ov = SafeLand.pad_overlay().unwrap();
        let mut hit_wall = s2.clone();
        hit_wall.action = ACT_AIR_HIT_WALL;
        let (p_wk, k_wk) = ov.pad_keyed(&[hit_wall], &[], GamePad::default());
        assert!(k_wk);
        assert_ne!(p_wk.button & A_BUTTON, 0);

        let mut pre_land = s2;
        pre_land.pos[1] = 200.0;
        pre_land.vel[1] = -40.0;
        let (_, k_pre) = ov.pad_keyed(&[pre_land], &[], GamePad::default());
        assert!(k_pre);
    }
}
