//! `Star::Collect(id)`: touch a star or a Bowser key (`INTERACT_STAR_OR_KEY`).
//! Grabbing one mostly ends the course; the search's automatic tail presses A
//! through the star dance, text and the warp back.
//!
//! Spawned stars count from the frame they spawn: a star from a ! box, a boss,
//! a race or an NPC (`bhvSpawnedStar`, `bhvSpawnedStarNoLevelExit`,
//! sparkle_spawn_star.inc.c; `bhvStarSpawnCoordinates`, spawn_star.inc.c)
//! first plays a spawn cutscene and only then becomes collectable (the first
//! two set their star hitbox in action 3; the last is intangible until it
//! lands, though its interaction is set at init). The states saved right
//! after the spawn are mid-cutscene, and with pick-by-b only they can start
//! an objective made from them, so the objective must exist there: it aims at
//! where the star comes to rest (its home: `spawn_star` sets it to the
//! target, `set_y_home_to_pos` / `set_home_to_mario` for the others) and
//! succeeds only on that star being collected.

use obrrt_core::buttons::Z_TRIG;
use obrrt_core::geo::{self, Tri};
use obrrt_core::layout::{ACT_FLAG_AIR, ACT_FLAG_SWIMMING};
use obrrt_core::{Eta, Mem, Obj, ObjId, Objective, St, dist, frames_for};

/// `ACT_GROUND_POUND` (sm64.h).
const ACT_GROUND_POUND: u32 = 0x0080_08A9;
/// Mario cylinder height (~160u) minus small margin for lower-hitbox star touch.
const STAR_LOWER_TOUCH_DY: f32 = 150.0;
/// Conservative horizontal touch radius inside Mario (37u) + Star (80u) = 117u cylinder.
const STAR_CYL_RADIUS: f32 = 105.0;

/// The ground-pound star catch (catalogue G06), on with OBRRT_GP_CATCH=1:
/// a Z hint on the final approach, and the grab's fall to the dance start
/// counted after `Done` ([`Objective::done_frames`], v1's success ranking
/// by the dance start).
///
/// act_ground_pound (mario_actions_airborne.c) zeroes Mario's horizontal
/// speed and lifts him 110 units over 10 frames, so a star a little above
/// or ahead is touched without overshooting it. An airborne grab is then
/// ACT_FALL_AFTER_STAR_GRAB (forward speed 0, gravity 3.2 a frame down to
/// -65, apply_gravity in mario_step.c), and the star dance starts on
/// landing: the frame that matters is that landing, not the touch.
fn gp_catch() -> bool {
    static ON: std::sync::OnceLock<bool> = std::sync::OnceLock::new();
    *ON.get_or_init(|| !obrrt_core::flags::var("OBRRT_GP_CATCH").is_ok_and(|v| v == "0"))
}

/// Frames from an airborne star grab at `s` to the landing that starts the
/// dance (ACT_FALL_AFTER_STAR_GRAB's fall onto `floor_y`); 0 on the ground.
fn fall_frames(s: &St) -> usize {
    if s.action & ACT_FLAG_AIR == 0 || s.floor_y <= -10000.0 {
        return 0;
    }
    let (mut y, mut vy, mut t) = (s.pos[1], s.vel[1], 0);
    while y > s.floor_y && t < 150 {
        vy = (vy - 3.2).max(-65.0);
        y += vy;
        t += 1;
    }
    t
}

/// Precomputed cylinder touch candidates `(touch_pos, est_fall_frames)` around a star's
/// `(r_mario + r_star)` cylinder (center + 8 rim points at `STAR_CYL_RADIUS`), sampled once
/// from static floor geometry so per-frame `eta`/`steer_target` costs ~9 float ops.
fn sample_cylinder_touches(star_pos: [f32; 3], floors: &[Tri]) -> Vec<([f32; 3], f64)> {
    const OFFSETS: &[(f32, f32)] = &[
        (0.0, 0.0),
        (STAR_CYL_RADIUS, 0.0),
        (-STAR_CYL_RADIUS, 0.0),
        (0.0, STAR_CYL_RADIUS),
        (0.0, -STAR_CYL_RADIUS),
        (STAR_CYL_RADIUS * 0.7071, STAR_CYL_RADIUS * 0.7071),
        (STAR_CYL_RADIUS * 0.7071, -STAR_CYL_RADIUS * 0.7071),
        (-STAR_CYL_RADIUS * 0.7071, STAR_CYL_RADIUS * 0.7071),
        (-STAR_CYL_RADIUS * 0.7071, -STAR_CYL_RADIUS * 0.7071),
    ];
    let low_y = star_pos[1] - STAR_LOWER_TOUCH_DY;
    let mut out = Vec::with_capacity(OFFSETS.len());
    for &(dx, dz) in OFFSETS {
        let cx = star_pos[0] + dx;
        let cz = star_pos[2] + dz;
        let fy = geo::floor_below(floors, cx, cz, star_pos[1] + 45.0).unwrap_or(-11000.0);
        let ty = low_y.max(fy).min(star_pos[1]);
        let fall_est = if fy <= -10000.0 {
            40.0
        } else {
            let drop = (ty - fy).max(0.0) as f64;
            (2.0 * drop / 3.2).sqrt()
        };
        out.push(([cx, ty, cz], fall_est));
    }
    out
}

/// Net-frame-optimal touch point `(pos, est_fall_frames)` for `s`:
/// - Underwater (`ACT_FLAG_SWIMMING` or star submerged): center `star_pos` (no post-grab fall).
/// - With static floor candidates: minimizes `frames_for(dist(s.pos, c)) + est_fall_frames` so Mario
///   aims at the lower hitbox rim and only biases horizontally to higher ground when net `travel + fall`
///   is strictly cheaper (never walking around a star for a tiny gain).
/// - Without static floors: aims at lower hitbox `[x, (star_y - 150).max(floor_y).min(star_y), z]`.
pub fn best_touch_point(s: &St, star_pos: [f32; 3], candidates: &[([f32; 3], f64)]) -> ([f32; 3], f64) {
    if (s.action & ACT_FLAG_SWIMMING) != 0 || (s.water_level as f32) > star_pos[1] {
        return (star_pos, 0.0);
    }
    if !candidates.is_empty() {
        return candidates
            .iter()
            .copied()
            .min_by(|&(pa, fa), &(pb, fb)| {
                let ca = frames_for(dist(s.pos, pa)) + fa;
                let cb = frames_for(dist(s.pos, pb)) + fb;
                ca.total_cmp(&cb)
            })
            .unwrap_or((star_pos, 0.0));
    }
    let low_y = star_pos[1] - STAR_LOWER_TOUCH_DY;
    let ty = if s.floor_y > -10000.0 && s.floor_y <= star_pos[1] + 45.0 {
        low_y.max(s.floor_y).min(star_pos[1])
    } else {
        low_y
    };
    ([star_pos[0], ty, star_pos[2]], 0.0)
}

pub struct Collect {
    id: ObjId,
    pos: [f32; 3],
    /// Precomputed cylinder touch candidates `(touch_pos, est_fall_frames)` for regular stars.
    touches: Vec<([f32; 3], f64)>,
    zone: (u16, u8),
    /// The star's course and index (behaviour param byte 0), for stars.
    star: Option<(i16, u8)>,
    /// A spawned star still in its spawn cutscene at generation.
    spawning: bool,
    /// The Grand Star (see `grand_star`).
    grand: bool,
}

/// A star object that flies in with a spawn cutscene (see the module doc).
/// These are the game's spawn mechanics, shared by every course's event stars.
pub fn spawned_star(o: &Obj) -> bool {
    matches!(o.bhv_name(), "bhvSpawnedStar" | "bhvSpawnedStarNoLevelExit" | "bhvStarSpawnCoordinates")
}

/// A spawned star or Bowser key not yet collectable: in its spawn cutscene
/// (before action 3 for spawned stars, action 2 for the Grand Star, action 1
/// for a Bowser key).
pub fn spawning(o: &Obj) -> bool {
    (spawned_star(o) && o.action < 3) || (grand_star(o) && o.action < 2) || (bowser_key(o) && o.action < 1)
}

/// The Bowser key (`bhvBowserKey`, spawned by Bowser 1/2's death): bounces down
/// straight onto the floor with `oForwardVel == 0` during action 0, becoming
/// collectable (`INTERACT_STAR_OR_KEY`) in action 1 (bowser_key.inc.c).
pub fn bowser_key(o: &Obj) -> bool {
    o.bhv_name() == "bhvBowserKey"
}

/// The Grand Star (bhvGrandStar, spawned by Bowser 3's death, bowser.inc.c `bowser_spawn_collectable`): 70
/// frames of sparkles (action 0), then a cutscene arc to the arena's centre (0, 0) and a hop (action 1;
/// grand_star.inc.c `arc_to_goal_pos` to the origin, home height + 200), tangible only from action 2.
pub fn grand_star(o: &Obj) -> bool {
    o.bhv_name() == "bhvGrandStar"
}

/// `ACT_JUMBO_STAR_CUTSCENE`: Mario's action once he touches the Grand Star (interaction.c `interact_star_or_key`).
/// Nothing is saved for it in Bowser 3 (save_file.c: `LEVEL_BOWSER_3: break`), so no star count shows the grab.
pub const ACT_JUMBO_STAR_CUTSCENE: u32 = 0x0000_1909;

/// Where a star object is, or comes to rest: a spawned star's home.
pub fn rest_pos(o: &Obj) -> [f32; 3] {
    if grand_star(o) {
        [0.0, o.home[1] + 200.0, 0.0]
    } else if spawned_star(o) {
        o.home
    } else {
        o.pos
    }
}

/// The (course, index) of a star object, from its first behaviour byte;
/// None for Bowser keys and outside courses.
pub fn star_of(b: &St, o: &Obj) -> Option<(i16, u8)> {
    let index = (o.beh_params >> 24) as u8;
    ((1..=24).contains(&b.course) && index <= 6 && !o.bhv_name().contains("Key") && !grand_star(o)).then_some((b.course, index))
}

/// Whether star `index` of `course` is walled off for a plain approach from
/// `s`: BoB's star 6 (index 5) sits behind the Chain Chomp's gate
/// (bhvChainChompGate), which is deleted only once the freed Chomp hits it
/// (bhv_chain_chomp_gate_update, chain_chomp.inc.c). Walking at it fails,
/// decays the star's objectives and spends their starts on states in front
/// of the gate, which are nearer the star than the post the Chomp is freed
/// from (the v32 fix).
///
/// The block is soft, though: a gate or wall can be clipped (speedruns push
/// Mario through these bars with a bob-omb; v19 clipped a wall in WF for a
/// star), and a hard block would remove the incentive to find that. So the
/// star stays open while Mario is set up for the clip, holding a bob-omb
/// near the gate or already behind its bars (`clip::clip_setup`). Only stars
/// that truly can't be had otherwise (100 coins) should be blocked outright,
/// and those have it in their success criterion anyway. With the `gateclip`
/// technique off (`OBRRT_TECH`), the block is hard again (v32).
pub fn star_blocked(s: &St, course: i16, index: u8) -> bool {
    if course == 1
        && index == 5
        && s.objects().iter().any(|o| o.bhv_name() == "bhvChainChompGate")
        && !(crate::extra::tech::enabled("gateclip") && crate::extra::enemies::clip::clip_setup(s))
    {
        return true;
    }
    // HMC star 3 (index 2, "Metal-Head Mario Can Move!") sits behind an openable grill
    // opened by `bhvFloorSwitchGrills` (action == 0 idle). Block plain `Star::Collect`
    // unless the switch is pressed, Mario is already past the grill (`x > 700, y < -3500, z > 1500`),
    // or Mario has hyperspeed (`|fv| > 200`, e.g. HMC DeathExit BLJ).
    if course == 6
        && index == 2
        && s.objects().iter().any(|o| o.bhv_name() == "bhvFloorSwitchGrills" && o.action == 0)
        && !(s.pos[0] > 700.0 && s.pos[1] < -3500.0 && s.pos[2] > 1500.0)
        && s.forward_vel.abs() <= 200.0
    {
        return true;
    }
    false
}

impl Collect {
    pub fn new(b: &St, o: &Obj) -> Collect {
        let pos = if bowser_key(o) && o.action < 1 {
            // Key falls straight down with oForwardVel == 0 onto (o.pos[0], floor_y, o.pos[2]).
            [o.pos[0], b.pos[1], o.pos[2]]
        } else {
            rest_pos(o)
        };
        let star = star_of(b, o);
        let touches = if star.is_some() {
            geo::want_static_floors();
            geo::static_floors(b.zone())
                .map(|fl| sample_cylinder_touches(pos, &fl))
                .unwrap_or_default()
        } else {
            Vec::new()
        };
        Collect { id: o.id, pos, touches, zone: b.zone(), star, spawning: spawning(o), grand: grand_star(o) }
    }

    fn here(&self, s: &St) -> bool {
        s.find(self.id).is_some()
    }

    fn aim(&self, s: &St) -> ([f32; 3], f64) {
        if self.star.is_some() {
            best_touch_point(s, self.pos, &self.touches)
        } else {
            (self.pos, 0.0)
        }
    }
}

impl Objective for Collect {
    /// Dense adds (`OBRRT_DENSE_EVERY=obj`): collecting and fighting: a state every 15 frames, none mid-arc.
    fn dense_keep(&self) -> obrrt_core::DenseKeep {
        obrrt_core::DenseKeep::Every { n: 15, air: false }
    }
    fn precision(&self) -> obrrt_core::Precision {
        obrrt_core::Precision::Precise
    }
    fn kind(&self) -> &'static str {
        "Star::Collect"
    }
    fn key(&self) -> String {
        if self.star.is_some_and(|(_, i)| i == 6) {
            format!("Star100c {:?} {}", self.zone, self.id)
        } else {
            format!("Star {:?} {}", self.zone, self.id)
        }
    }
    fn obj_weight(&self, _b: &St) -> f64 {
        40.0
    }
    fn base_criteria(&self, s: &St) -> bool {
        // A star already collected is worth nothing.
        s.zone() == self.zone && self.here(s) && self.star.is_none_or(|(c, i)| !s.has_star(c, i) && !star_blocked(s, c, i))
    }
    fn eta(&self, s: &St, start: &St, _mem: &mut Mem) -> Eta {
        // A star: this star only (base_criteria excludes it already had).
        // A key: any key or star gained.
        let got = match self.star {
            Some((c, i)) => s.has_star(c, i),
            // The Grand Star: its cutscene action (or the ending's level, the grounds), no count changes.
            None if self.grand => s.action == ACT_JUMBO_STAR_CUTSCENE || s.level == 16,
            None => s.progress() > start.progress(),
        };
        if got {
            return Eta::Done;
        }
        if s.zone() != self.zone {
            return Eta::Lost;
        }
        let (target, fall_est) = self.aim(s);
        Eta::Frames(frames_for(crate::walk::dist(s, target).max(s.dist(target))) + fall_est)
    }
    fn done_frames(&self, s: &St, _mem: &Mem) -> f64 {
        // G06: the dance starts on landing, so an airborne grab costs its
        // fall (v1's success_heuristic: grab frame + fall_frames), plus a small
        // upward-bounce penalty when vel[1] > 0 so grounded (0f) and GP-catch (1f)
        // grabs strictly beat upward-bouncing grabs.
        let fall = fall_frames(s) as f64;
        let bounce = if (s.action & ACT_FLAG_AIR) != 0 && s.vel[1] > 0.0 {
            2.0 + (s.vel[1] as f64) * 0.1
        } else {
            0.0
        };
        fall + bounce
    }
    fn success_value(&self) -> f64 {
        50.0
    }
    fn ga_budget(&self) -> Option<obrrt_core::GaBudget> {
        // A spawn cutscene stops time for ~100 frames (a boss star's
        // longer) before the star can be had.
        Some(obrrt_core::GaBudget { population: 24, generations: 6, horizon: if self.spawning { 360 } else { 240 } })
    }
    fn steer_target(&self, s: &St) -> Option<[f32; 3]> {
        let tgt = self.aim(s).0;
        Some(crate::extra::collectibles::coins::jrb_ship_steer(s, tgt).unwrap_or(tgt))
    }
    fn steer_button(&self, s: &St) -> u16 {
        // G06: airborne, with the star within reach horizontally and -180..=220
        // vertically (covers Jump->Z spin-up from below AND slamming down from above),
        // ground-pound into it for a 1f no-bounce catch.
        if !gp_catch() || s.action & ACT_FLAG_AIR == 0 || s.action == ACT_GROUND_POUND {
            return 0;
        }
        let above = self.pos[1] - s.pos[1];
        let reach = (60.0 + s.forward_vel.abs()).min(250.0);
        if (-180.0..=220.0).contains(&above) && s.hdist(self.pos) < reach { Z_TRIG } else { 0 }
    }
    fn exists_in(&self, s: &St) -> bool {
        s.zone() == self.zone && self.here(s)
    }
    fn kinship(&self) -> u32 {
        10
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::extra::testkit::{obj, st};
    use obrrt_core::layout::LEVEL_BOWSER_1;

    #[test]
    fn bowser_key_spawning_targets_floor_under_key() {
        let key_falling = obj("bhvBowserKey", 3, [420.0, 950.0, -180.0], 0, 0);
        let key_landed = obj("bhvBowserKey", 3, [420.0, 307.0, -180.0], 1, 0);
        assert!(bowser_key(&key_falling));
        assert!(spawning(&key_falling));
        assert!(!spawning(&key_landed));

        let b = st(LEVEL_BOWSER_1, [100.0, 307.0, 50.0], vec![key_falling.clone()]);
        let c = Collect::new(&b, &key_falling);
        assert!(c.spawning);
        assert_eq!(c.steer_target(&b), Some([420.0, 307.0, -180.0]));
    }

    #[test]
    fn no_bounce_gp_catch_ranks_below_upward_bounce_and_widens_z_window() {
        use obrrt_core::layout::LEVEL_BOB;
        let mut star = obj("bhvSpawnedStarNoLevelExit", 4, [0.0, 200.0, 0.0], 3, 0);
        star.beh_params = 6 << 24;
        let mut base = st(LEVEL_BOB, [0.0, 0.0, 0.0], vec![star.clone()]);
        base.course = 1;
        let c = Collect::new(&base, &star);
        assert!(c.key().starts_with("Star100c "));

        let grounded = base.clone();
        let mut gp = base.clone();
        gp.action = ACT_FLAG_AIR;
        gp.pos = [0.0, 40.0, 0.0];
        gp.floor_y = 0.0;
        gp.vel = [0.0, -50.0, 0.0];
        let mut up_jump = gp.clone();
        up_jump.vel = [0.0, 40.0, 0.0];
        assert_eq!(c.done_frames(&grounded, &Mem::default()), 0.0);
        assert_eq!(c.done_frames(&gp, &Mem::default()), 1.0);
        assert!(c.done_frames(&up_jump, &Mem::default()) > 25.0);

        let mut below = base.clone();
        below.action = ACT_FLAG_AIR;
        below.pos = [0.0, 50.0, 0.0];
        let mut above_star = below.clone();
        above_star.pos = [0.0, 320.0, 0.0];
        assert_eq!(c.steer_button(&below), Z_TRIG);
        assert_eq!(c.steer_button(&above_star), Z_TRIG);
    }

    #[test]
    fn cylinder_touch_aims_lower_rim_and_balances_travel_plus_fall() {
        use obrrt_core::layout::LEVEL_BOB;
        let star_pos = [0.0, 200.0, 0.0];
        let mut s = st(LEVEL_BOB, [-400.0, 0.0, 0.0], vec![]);
        s.floor_y = 0.0;

        // 1. Without static floors: dry ground aims at lower hitbox (200 - 150 = 50), underwater aims at center (200).
        let (dry_p, _) = best_touch_point(&s, star_pos, &[]);
        assert_eq!(dry_p, [0.0, 50.0, 0.0]);
        let mut wet = s.clone();
        wet.action = ACT_FLAG_SWIMMING;
        let (wet_p, _) = best_touch_point(&wet, star_pos, &[]);
        assert_eq!(wet_p, star_pos);

        // 2. Flat floor at y=0 under star: picks near-side rim (-105, 50, 0) rather than walking past center.
        let flat = vec![
            Tri { v: [[-500.0, 0.0, -500.0], [500.0, 0.0, -500.0], [500.0, 0.0, 500.0]], n: [0.0, 1.0, 0.0], kind: 0, room: 0 },
            Tri { v: [[-500.0, 0.0, -500.0], [500.0, 0.0, 500.0], [-500.0, 0.0, 500.0]], n: [0.0, 1.0, 0.0], kind: 0, room: 0 },
        ];
        let cands_flat = sample_cylinder_touches(star_pos, &flat);
        let (flat_p, flat_fall) = best_touch_point(&s, star_pos, &cands_flat);
        assert!(flat_p[0] < -50.0, "on flat ground, should aim at near rim facing Mario: {flat_p:?}");
        assert!((flat_p[1] - 50.0).abs() < 1.0);
        assert!(flat_fall > 0.0);

        // 3. Ledge edge: star hovers over pit (x < 50 has no floor -> fall_est=40f), high ledge on x >= 50 at y=60 (0f grounded!).
        let ledge = vec![
            Tri { v: [[50.0, 60.0, -500.0], [500.0, 60.0, -500.0], [500.0, 60.0, 500.0]], n: [0.0, 1.0, 0.0], kind: 0, room: 0 },
            Tri { v: [[50.0, 60.0, -500.0], [500.0, 60.0, 500.0], [50.0, 60.0, 500.0]], n: [0.0, 1.0, 0.0], kind: 0, room: 0 },
        ];
        let cands_ledge = sample_cylinder_touches(star_pos, &ledge);
        let (ledge_p, ledge_fall) = best_touch_point(&s, star_pos, &cands_ledge);
        assert!(ledge_p[0] > 50.0, "should bias to ledge rim over pit when travel+fall is strictly cheaper: {ledge_p:?}");
        assert_eq!(ledge_fall, 0.0);

        // 4. Tiny floor step on far side (y=0 near vs y=2 far): travel penalty outweighs tiny fall gain -> stays on near rim!
        let tiny_step = vec![
            Tri { v: [[-500.0, 0.0, -500.0], [50.0, 0.0, -500.0], [50.0, 0.0, 500.0]], n: [0.0, 1.0, 0.0], kind: 0, room: 0 },
            Tri { v: [[-500.0, 0.0, -500.0], [50.0, 0.0, 500.0], [-500.0, 0.0, 500.0]], n: [0.0, 1.0, 0.0], kind: 0, room: 0 },
            Tri { v: [[50.0, 2.0, -500.0], [500.0, 2.0, -500.0], [500.0, 2.0, 500.0]], n: [0.0, 1.0, 0.0], kind: 0, room: 0 },
            Tri { v: [[50.0, 2.0, -500.0], [500.0, 2.0, 500.0], [50.0, 2.0, 500.0]], n: [0.0, 1.0, 0.0], kind: 0, room: 0 },
        ];
        let cands_tiny = sample_cylinder_touches(star_pos, &tiny_step);
        let (tiny_p, _) = best_touch_point(&s, star_pos, &cands_tiny);
        assert!(tiny_p[0] < -50.0, "must NOT walk around star for a 2u floor gain: {tiny_p:?}");
    }
}
