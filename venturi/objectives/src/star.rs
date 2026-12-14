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

use obrrt_core::buttons::{A_BUTTON, B_BUTTON, Z_TRIG};
use obrrt_core::geo::{self, Tri};
use obrrt_core::layout::{ACT_FLAG_AIR, ACT_FLAG_RIDING_SHELL, ACT_FLAG_SWIMMING};
use obrrt_core::{Eta, GamePad, Mem, Obj, ObjId, Objective, PadOverlay, St, dist, frames_for};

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

/// Estimated frames to land from height `y_above_floor` and vertical speed `vy`
/// under SM64 `ACT_FALL_AFTER_STAR_GRAB` gravity (`g = -4.0 u/f²`, terminal `-75.0 u/f`).
pub fn est_fall_frames(y_above_floor: f32, vy: f32) -> f64 {
    if y_above_floor <= 0.0 {
        return 0.0;
    }
    let (mut y, mut v, mut t) = (y_above_floor, vy, 0u32);
    while y > 0.0 && t < 150 {
        v = (v - 4.0).max(-75.0);
        y += v;
        t += 1;
    }
    t as f64
}

/// Frames from an airborne star grab at `s` to the landing that starts the
/// dance (`ACT_FALL_AFTER_STAR_GRAB`'s fall onto `floor_y`); 0 on the ground or in water.
pub fn fall_frames(s: &St) -> usize {
    if (s.action & ACT_FLAG_AIR) == 0 || (s.action & ACT_FLAG_SWIMMING) != 0 || s.floor_y <= -10000.0 {
        return 0;
    }
    est_fall_frames(s.pos[1] - s.floor_y, s.vel[1]) as usize
}

/// Estimated landing (star-dance start) frame for an air grab at `touch_frame`:
/// `touch_frame + est_fall_frames(y - floor_y, vy)` so GP / low-Y grabs beat rising DJ grabs.
#[allow(dead_code)]
pub fn air_grab_landing_frame(touch_frame: u32, s: &St) -> f64 {
    touch_frame as f64 + fall_frames(s) as f64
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
            est_fall_frames((ty - fy).max(0.0), 0.0)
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

/// Whether `s` is in the elevated-star ground-pound proximity zone:
/// airborne (`y > floor_y + 40`), horizontally close (`hdist <= 100`),
/// elevated star (`star_y - floor_y > 60`), and at or above `star_y - 80`
/// (e.g. WMOTR #119 `star_y=1950, floor_y=1669`, `y >= 1870`).
pub fn in_elevated_gp_zone(s: &St, star_pos: [f32; 3]) -> bool {
    (s.action & ACT_FLAG_AIR) != 0
        && (s.action & ACT_FLAG_SWIMMING) == 0
        && s.action != ACT_GROUND_POUND
        && s.floor_y > -10000.0
        && s.pos[1] > s.floor_y + 40.0
        && star_pos[1] - s.floor_y > 60.0
        && s.hdist(star_pos) <= 100.0
        && s.pos[1] >= star_pos[1] - 80.0
}

/// Overlay for elevated dry stars: injects `Z_TRIG` ground-pound (`vy = -50`, 2f landing)
/// inside [`in_elevated_gp_zone`] (unless already holding `Z` or genome opts out with `B`),
/// marking those approach frames as GA key frames so the GA discovers fast-landing GP grabs
/// instead of `+40f` `ACT_FALL_AFTER_STAR_GRAB` upward catches.
fn elevated_gp_overlay(star_pos: [f32; 3]) -> PadOverlay {
    PadOverlay::keyed(move |traj, played, g| {
        let Some(s) = traj.last() else {
            return (g, false);
        };
        let held_z = played.last().is_some_and(|p| (p.button & Z_TRIG) != 0);
        if in_elevated_gp_zone(s, star_pos) && !held_z && (g.button & B_BUTTON) == 0 {
            return (GamePad::new(g.button | Z_TRIG, g.stick_x, g.stick_y), true);
        }
        (g, false)
    })
}

/// v128: General dry-land high-speed slide-kick & crest-cancel overlay for
/// long-range star approaches (`hdist > 450`, `fv >= 52`, not on shell).
/// Preserves downhill momentum over flat/uphill crests via WR's
/// `STOMACH/BUTT_SLIDE -> A (crest cancel) -> WALKING -> Z (CROUCH_SLIDE) -> Z+B (SLIDE_KICK)`.
/// Stick stays 100% the genome's so GA bends the arc onto the star.
fn fast_slide_chain_overlay(star_pos: [f32; 3]) -> PadOverlay {
    const ACT_WALKING: u32 = 0x0400_0440;
    const ACT_BUTT_SLIDE: u32 = 0x0084_0452;
    const ACT_STOMACH_SLIDE: u32 = 0x008C_0453;
    const ACT_DIVE_SLIDE: u32 = 0x0088_0456;
    const ACT_CROUCH_SLIDE: u32 = 0x0480_8459;
    const ACT_SLIDE_KICK_SLIDE: u32 = 0x0080_045A;
    PadOverlay::keyed(move |traj, played, g| {
        let Some(s) = traj.last() else {
            return (g, false);
        };
        if !s.controllable()
            || (s.action & ACT_FLAG_RIDING_SHELL) != 0
            || (s.action & ACT_FLAG_SWIMMING) != 0
            || s.forward_vel < 52.0
            || s.hdist(star_pos) <= 450.0
        {
            return (g, false);
        }
        let last_a = played.last().is_some_and(|p| (p.button & A_BUTTON) != 0);
        let btn = match s.action {
            ACT_STOMACH_SLIDE | ACT_BUTT_SLIDE if s.floor_normal[1] > 0.94 => {
                if last_a { 0 } else { A_BUTTON }
            }
            ACT_DIVE_SLIDE | ACT_SLIDE_KICK_SLIDE if s.floor_normal[1] > 0.96 => {
                if last_a { 0 } else { A_BUTTON }
            }
            ACT_WALKING => Z_TRIG,
            ACT_CROUCH_SLIDE => Z_TRIG | B_BUTTON,
            _ => return (g, false),
        };
        (GamePad::new(btn, g.stick_x, g.stick_y), true)
    })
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
    /// True when Mario starts swimming or the star lies below water level:
    /// enables the `27.55 u/f` breaststroke cadence overlay in water.
    underwater: bool,
    /// True for nearby elevated dry stars (`hdist <= 1200`, `star_y - floor_y > 60`):
    /// attaches [`elevated_gp_overlay`] so GA discovers fast-landing GP grabs.
    elevated_gp: bool,
    /// v128: True for long-range or high-speed dry star approaches (`hdist > 1200`
    /// or `fv >= 52`): attaches [`fast_slide_chain_overlay`].
    fast_sprint: bool,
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
        let underwater = (b.action & ACT_FLAG_SWIMMING) != 0 || (b.water_level as f32) > pos[1];
        let is_spawning = spawning(o);
        let is_grand = grand_star(o);
        let elevated_gp = gp_catch()
            && !underwater
            && !is_grand
            && !is_spawning
            && b.hdist(pos) <= 1200.0
            && (b.floor_y > -10000.0 && pos[1] - b.floor_y > 60.0
                || touches.iter().any(|(_, f)| *f > 0.0));
        let fast_sprint = !underwater
            && !elevated_gp
            && b.pos[1] >= b.water_level as f32
            && (b.hdist(pos) > 1200.0 || b.forward_vel >= 45.0);
        Collect { id: o.id, pos, touches, zone: b.zone(), star, spawning: is_spawning, grand: is_grand, underwater, elevated_gp, fast_sprint }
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
        // The save bit is written on touch. Once another star starts
        // the exit dance there is no remaining approach in this visit.
        // A no-exit dance (100 coins) can still lead to our target.
        if s.zone() != self.zone || s.action == obrrt_core::layout::ACT_STAR_DANCE_EXIT {
            return Eta::Lost;
        }
        let (target, static_fall) = self.aim(s);
        let fall_est = if (s.action & ACT_FLAG_AIR) != 0
            && (s.action & ACT_FLAG_SWIMMING) == 0
            && s.floor_y > -10000.0
            && s.dist(target) < 500.0
        {
            let live = est_fall_frames((s.pos[1] - s.floor_y).max(0.0), s.vel[1]);
            if s.vel[1] <= -30.0 {
                // Active downward slam (e.g. Ground Pound vy = -50): use actual fast fall!
                live
            } else {
                static_fall.max(live)
            }
        } else {
            static_fall
        };
        let turn_eta = crate::extra::tech::swim::swim_turn_eta(s, target);
        let direct = s.dist(target);
        let walk_d = crate::walk::dist(s, target).max(direct);
        let base_eta = obrrt_core::regime_eta_frames(s, target);
        let travel_eta = if direct > 1.0 && walk_d > direct * 1.01 {
            base_eta * (walk_d as f64 / direct as f64)
        } else {
            base_eta
        };
        Eta::Frames(travel_eta + fall_est + turn_eta)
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
        if in_elevated_gp_zone(s, self.pos) {
            return Z_TRIG;
        }
        let above = self.pos[1] - s.pos[1];
        let reach = (60.0 + s.forward_vel.abs()).min(250.0);
        if (-180.0..=220.0).contains(&above) && s.hdist(self.pos) < reach { Z_TRIG } else { 0 }
    }
    fn exists_in(&self, s: &St) -> bool {
        s.zone() == self.zone && self.here(s)
    }
    fn target_star(&self) -> Option<(i16, u8)> {
        self.star
    }
    fn pad_overlay(&self) -> Option<PadOverlay> {
        if self.underwater {
            Some(crate::extra::tech::swim::breaststroke_overlay())
        } else if self.elevated_gp {
            Some(elevated_gp_overlay(self.pos))
        } else if self.fast_sprint {
            Some(fast_slide_chain_overlay(self.pos))
        } else {
            None
        }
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
    fn wrong_exit_ends_approach_but_no_exit_and_target_grabs_survive() {
        use obrrt_core::layout::{ACT_STAR_DANCE_EXIT, ACT_STAR_DANCE_NO_EXIT, LEVEL_WF};
        let star = obj("bhvStar", 1, [3000., 100., 0.], 0, 0);
        let mut b = st(LEVEL_WF, [0.; 3], vec![star.clone()]);
        b.course = 2;
        let collect = Collect::new(&b, &star);
        assert!(collect.base_criteria(&b));
        let mut s = b.clone();
        s.objects = None; // GA step without a pool scan
        s.course_stars[1] = 0x40;
        s.action = ACT_STAR_DANCE_NO_EXIT;
        assert!(matches!(collect.eta(&s, &b, &mut Mem::default()), Eta::Frames(_)));
        s.course_stars[1] |= 2;
        s.action = ACT_STAR_DANCE_EXIT;
        assert!(matches!(collect.eta(&s, &b, &mut Mem::default()), Eta::Lost));
        s.course_stars[1] |= 1;
        assert!(matches!(collect.eta(&s, &b, &mut Mem::default()), Eta::Done));
    }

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

    #[test]
    fn underwater_star_collect_attaches_breaststroke_overlay_and_exposes_target_star() {
        use crate::extra::tech::swim::{ACT_BREASTSTROKE, ACT_SWIMMING_END};
        use obrrt_core::GamePad;
        use obrrt_core::buttons::A_BUTTON;
        use obrrt_core::layout::LEVEL_DDD;

        let mut ddd_s6 = obj("bhvStar", 1, [2000.0, -3500.0, -3000.0], 0, 0);
        ddd_s6.beh_params = 5 << 24; // DDD S6 (bit 0x20)
        let mut dry_star = obj("bhvStar", 2, [0.0, 500.0, 0.0], 0, 0);
        dry_star.beh_params = 0 << 24;

        let mut b = st(LEVEL_DDD, [2800.0, -126.0, -4000.0], vec![ddd_s6.clone(), dry_star.clone()]);
        b.area = 2;
        b.course = 9;
        b.water_level = 0;

        let wet_collect = Collect::new(&b, &ddd_s6);
        assert_eq!(wet_collect.target_star(), Some((9, 5)));
        let ov = wet_collect.pad_overlay().expect("submerged star must attach breaststroke overlay");

        let mut swim_st = b.clone();
        swim_st.action = ACT_BREASTSTROKE;
        swim_st.action_timer = 3;
        assert_ne!(ov.pad(&[swim_st.clone()], &[], GamePad::new(0, 15, -40)).button & A_BUTTON, 0);
        swim_st.action_timer = 9;
        assert_eq!(ov.pad(&[swim_st.clone()], &[], GamePad::new(A_BUTTON, 15, -40)).button & A_BUTTON, 0);
        swim_st.action = ACT_SWIMMING_END;
        swim_st.action_timer = 7;
        assert_ne!(ov.pad(&[swim_st], &[], GamePad::new(0, 15, -40)).button & A_BUTTON, 0);

        // Dry star above water while Mario is dry -> no overlay overhead.
        let dry_collect = Collect::new(&b, &dry_star);
        assert_eq!(dry_collect.target_star(), Some((9, 0)));
        assert!(dry_collect.pad_overlay().is_none());
    }

    #[test]
    fn air_grab_landing_eta_ranks_wmotr_gp_grab_ahead_of_earlier_rising_dj() {
        use obrrt_core::layout::{ACT_FALL_AFTER_STAR_GRAB, LEVEL_WMOTR};

        // WMOTR red-coin star above spawn platform (floor_y = 1669).
        let mut star = obj("bhvSpawnedStar", 7, [-160.0, 1950.0, -470.0], 3, 0);
        star.beh_params = 0;
        let mut base = st(LEVEL_WMOTR, [-145.0, 1669.0, -385.0], vec![star.clone()]);
        base.course = 24;
        base.floor_y = 1669.0;
        let collect = Collect::new(&base, &star);

        // Candidate: touches 1f earlier (f=126267) from a rising DOUBLE_JUMP (y=1866, vy=+30).
        let mut dj = base.clone();
        dj.frame = 126267;
        dj.action = ACT_FALL_AFTER_STAR_GRAB;
        dj.pos = [-145.0, 1866.0, -385.0];
        dj.vel = [0.0, 30.0, 0.0];

        // Incumbent: touches 1f later (f=126268) from a GROUND_POUND (y=1759, vy=-50) -> lands in 2f!
        let mut gp = base.clone();
        gp.frame = 126268;
        gp.action = ACT_FALL_AFTER_STAR_GRAB;
        gp.pos = [-145.0, 1759.0, -385.0];
        gp.vel = [0.0, -50.0, 0.0];

        // 1. Estimated landing frame (touch_frame + est_fall_frames with g=-4): GP beats DJ by >12f!
        let gp_land = air_grab_landing_frame(gp.frame, &gp);
        let dj_land = air_grab_landing_frame(dj.frame, &dj);
        assert!(
            gp_land + 12.0 < dj_land,
            "GP air-grab landing ({gp_land:.1}) must strictly beat 1f-earlier rising DJ ({dj_land:.1})"
        );
        assert!(
            gp.frame as f64 + collect.done_frames(&gp, &Mem::default()) + 12.0
                < dj.frame as f64 + collect.done_frames(&dj, &Mem::default())
        );

        // 2. Approach ETA (before touch) also penalizes rising DJ vs descending GP!
        let mut dj_app = dj.clone();
        dj_app.action = ACT_FLAG_AIR;
        let mut gp_app = gp.clone();
        gp_app.action = ACT_FLAG_AIR;
        let (Eta::Frames(e_dj), Eta::Frames(e_gp)) = (
            collect.eta(&dj_app, &base, &mut Mem::default()),
            collect.eta(&gp_app, &base, &mut Mem::default()),
        ) else {
            panic!("expected finite approach ETAs");
        };
        assert!(
            e_gp + 10.0 < e_dj,
            "GP approach ETA ({e_gp:.2}) must strictly beat rising DJ approach ETA ({e_dj:.2})"
        );
    }

    #[test]
    fn air_grab_landing_ranks_low_y_ahead_of_earlier_high_y_for_ccm_s2_and_wf_s4() {
        use obrrt_core::layout::{ACT_FALL_AFTER_STAR_GRAB, LEVEL_CCM, LEVEL_WF};

        // CCM S2 (floor_y = -4675): high grab 2f earlier at y=-4360 (vy=+12) vs low grab at y=-4459 (vy=-20)
        let mut ccm_star = obj("bhvSpawnedStar", 5, [3500.0, -4300.0, 4650.0], 3, 0);
        ccm_star.beh_params = 1 << 24;
        let mut ccm_base = st(LEVEL_CCM, [3500.0, -4675.0, 4650.0], vec![ccm_star.clone()]);
        ccm_base.course = 4;
        ccm_base.floor_y = -4675.0;
        let ccm_col = Collect::new(&ccm_base, &ccm_star);

        let mut ccm_high = ccm_base.clone();
        ccm_high.frame = 7560;
        ccm_high.action = ACT_FALL_AFTER_STAR_GRAB;
        ccm_high.pos = [3500.0, -4360.0, 4650.0];
        ccm_high.vel = [0.0, 12.0, 0.0];

        let mut ccm_low = ccm_base.clone();
        ccm_low.frame = 7562;
        ccm_low.action = ACT_FALL_AFTER_STAR_GRAB;
        ccm_low.pos = [3500.0, -4459.0, 4650.0];
        ccm_low.vel = [0.0, -20.0, 0.0];

        assert!(
            air_grab_landing_frame(ccm_low.frame, &ccm_low) < air_grab_landing_frame(ccm_high.frame, &ccm_high),
            "CCM S2 low grab must land earlier than 2f-earlier high grab"
        );
        assert!(
            ccm_low.frame as f64 + ccm_col.done_frames(&ccm_low, &Mem::default())
                < ccm_high.frame as f64 + ccm_col.done_frames(&ccm_high, &Mem::default())
        );

        // WF S4 (floor_y = 256): high grab 2f earlier at y=470.5 vs low grab at y=320.5
        let mut wf_star = obj("bhvStar", 6, [0.0, 400.0, 0.0], 0, 0);
        wf_star.beh_params = 3 << 24;
        let mut wf_base = st(LEVEL_WF, [0.0, 256.0, 0.0], vec![wf_star.clone()]);
        wf_base.course = 2;
        wf_base.floor_y = 256.0;
        let wf_col = Collect::new(&wf_base, &wf_star);

        let mut wf_high = wf_base.clone();
        wf_high.frame = 19950;
        wf_high.action = ACT_FALL_AFTER_STAR_GRAB;
        wf_high.pos = [0.0, 470.5, 0.0];
        wf_high.vel = [0.0, 0.0, 0.0];

        let mut wf_low = wf_base.clone();
        wf_low.frame = 19952;
        wf_low.action = ACT_FALL_AFTER_STAR_GRAB;
        wf_low.pos = [0.0, 320.5, 0.0];
        wf_low.vel = [0.0, 0.0, 0.0];

        assert!(
            air_grab_landing_frame(wf_low.frame, &wf_low) < air_grab_landing_frame(wf_high.frame, &wf_high),
            "WF S4 low grab (y=320.5) must land earlier than 2f-earlier high grab (y=470.5)"
        );
        assert!(
            wf_low.frame as f64 + wf_col.done_frames(&wf_low, &Mem::default())
                < wf_high.frame as f64 + wf_col.done_frames(&wf_high, &Mem::default())
        );
    }

    #[test]
    fn elevated_star_gp_overlay_emits_z_and_ranks_gp_ahead_of_upward_grab_at_same_y() {
        use obrrt_core::layout::{ACT_FALL_AFTER_STAR_GRAB, LEVEL_WMOTR};

        // WMOTR #119 elevated star (`star_y = 1950`, `floor_y = 1669`).
        let mut star = obj("bhvSpawnedStar", 7, [-160.0, 1950.0, -470.0], 3, 0);
        star.beh_params = 0;
        let mut base = st(LEVEL_WMOTR, [-145.0, 1669.0, -385.0], vec![star.clone()]);
        base.course = 24;
        base.floor_y = 1669.0;
        let collect = Collect::new(&base, &star);

        // 1. At identical elevated y = 1876, downward GP (`vy = -50`) strictly beats upward (`vy = +20`)
        //    in BOTH done_frames and approach ETA!
        let mut gp_grab = base.clone();
        gp_grab.action = ACT_FALL_AFTER_STAR_GRAB;
        gp_grab.pos = [-155.0, 1876.0, -460.0];
        gp_grab.vel = [0.0, -50.0, 0.0];
        let mut up_grab = gp_grab.clone();
        up_grab.vel = [0.0, 20.0, 0.0];
        assert!(
            collect.done_frames(&gp_grab, &Mem::default()) + 10.0
                < collect.done_frames(&up_grab, &Mem::default()),
            "GP grab (vy=-50) must outrank upward grab (vy=+20) at same y=1876"
        );
        let mut gp_air = gp_grab.clone();
        gp_air.action = ACT_GROUND_POUND;
        let mut up_air = up_grab.clone();
        up_air.action = ACT_FLAG_AIR;
        let (Eta::Frames(e_gp), Eta::Frames(e_up)) = (
            collect.eta(&gp_air, &base, &mut Mem::default()),
            collect.eta(&up_air, &base, &mut Mem::default()),
        ) else {
            panic!("expected finite ETAs");
        };
        assert!(
            e_gp + 8.0 < e_up,
            "GP approach ETA ({e_gp:.2}) must outrank upward approach ETA ({e_up:.2}) at same y=1876"
        );

        // 2. Elevated-star overlay & steer_button cleanly emit Z_TRIG in the proximity zone
        //    (`y > floor_y + 40`, `hdist <= 100`, `star_y - floor_y > 60`, `y >= star_y - 80`),
        //    stay quiet outside it, and allow B opt-out!
        let ov = collect.pad_overlay().expect("nearby elevated dry star must attach GP overlay");
        let mut in_zone = base.clone();
        in_zone.action = ACT_FLAG_AIR;
        in_zone.pos = [-155.0, 1876.0, -460.0]; // hdist = 11.2 <= 100, y = 1876 >= 1870
        assert!(in_elevated_gp_zone(&in_zone, star.pos));
        assert_eq!(collect.steer_button(&in_zone), Z_TRIG);
        let (pad_z, key_z) = ov.pad_keyed(&[in_zone.clone()], &[], GamePad::new(0, 0, -127));
        assert_eq!(pad_z.button & Z_TRIG, Z_TRIG);
        assert!(key_z);

        // Genome B opt-out suppresses forced Z_TRIG so non-GP grabs remain discoverable.
        let (pad_opt_out, key_opt_out) = ov.pad_keyed(&[in_zone.clone()], &[], GamePad::new(B_BUTTON, 0, -127));
        assert_eq!(pad_opt_out.button & Z_TRIG, 0);
        assert!(!key_opt_out);

        // Outside horizontal proximity (hdist = 180 > 100) or too low (y = 1800 < 1870): no Z_TRIG injected.
        let mut far = in_zone.clone();
        far.pos = [-340.0, 1876.0, -470.0];
        assert!(!in_elevated_gp_zone(&far, star.pos));
        assert_eq!(ov.pad(&[far], &[], GamePad::new(0, 0, -127)).button & Z_TRIG, 0);
        let mut low = in_zone;
        low.pos = [-155.0, 1800.0, -460.0];
        assert!(!in_elevated_gp_zone(&low, star.pos));
        assert_eq!(ov.pad(&[low], &[], GamePad::new(0, 0, -127)).button & Z_TRIG, 0);
    }

    #[test]
    fn v128_fast_slide_chain_overlay_cancels_crest_and_fires_slide_kick() {
        use obrrt_core::layout::LEVEL_SL;
        let star = obj("bhvStarSpawnCoordinates", 5, [5000.0, 1200.0, 0.0], 3, 0);
        let mut b = st(LEVEL_SL as u32, [4400.0, 1066.0, -5100.0], vec![star.clone()]);
        b.course = 10;
        b.floor_y = 1066.0;
        b.floor_normal = [0.0, 0.98, 0.0];
        let collect = Collect::new(&b, &star);
        let ov = collect.pad_overlay().expect("long-range dry star must attach fast_slide_chain_overlay");

        // Flat crest STOMACH_SLIDE at fv=70 -> rising-edge A jump-cancel.
        let mut s = b.clone();
        s.action = 0x008C_0453; // ACT_STOMACH_SLIDE
        s.forward_vel = 70.0;
        assert_eq!(ov.pad(&[s.clone()], &[], GamePad::new(0, 10, 100)).button, A_BUTTON);
        // Steep downhill slope (floor_normal.y = 0.85) -> stays sliding (no early cancel).
        let mut steep = s.clone();
        steep.floor_normal = [0.0, 0.85, 0.52];
        assert_eq!(ov.pad(&[steep], &[], GamePad::new(0, 10, 100)).button, 0);
        // WALKING at fv=69 -> Z (CROUCH_SLIDE).
        let mut w = s.clone();
        w.action = 0x0400_0440; // ACT_WALKING
        assert_eq!(ov.pad(&[w], &[], GamePad::new(0, 10, 100)).button, Z_TRIG);
        // CROUCH_SLIDE at fv=67 -> Z+B (SLIDE_KICK).
        let mut cs = s.clone();
        cs.action = 0x0480_8459; // ACT_CROUCH_SLIDE
        assert_eq!(ov.pad(&[cs], &[], GamePad::new(0, 10, 100)).button, Z_TRIG | B_BUTTON);
        // Close to star (hdist <= 450) -> silent so grab isn't disturbed.
        let mut close = s.clone();
        close.pos = [4900.0, 1066.0, -200.0];
        assert_eq!(ov.pad(&[close], &[], GamePad::new(0, 10, 100)).button, 0);
    }
}
