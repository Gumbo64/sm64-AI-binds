//! Bosses, ported from objective-rrt/objectives (see PORTING.md).
//!
//! Sources: `objective-rrt/objectives/src/boss.rs` and `src/extra/bosses.rs`.
//!
//! # What `Boss` already covers
//! The generic [`Boss`](super::boss::Boss) kind (edit-locked) keys Mario's
//! position, whether he holds the boss, the straight-line distance to the held
//! or nearest boss, the boss's position, health, raw action and facing, plus
//! Mario's facing and spin while he holds it. The kinds below do not repeat
//! that. They add what the rrt objectives read beyond it: the fight's phase
//! (Alive/Beaten/Done, hit points left, eye open, lying flat, thrown), where
//! Mario is relative to the boss (behind it, in front, on its back, above it),
//! and boss-specific targets (the spawned star, Bowser's tail, the bombs, how
//! far a bully has been pushed). Use one as a child of `Boss`, or next to it,
//! for the same behaviour; they write no Mario position of their own.
//!
//! Every kind is gated as rrt's `Fight::base` is: silent when no matching
//! boss is loaded, when it is not in the fighting state, or when the boss's
//! star is already owned. Hit points are written as they are (the number of
//! hits left), actions as a few classes, and angles as sectors centred on the
//! boss's facing (0 in front, `sectors / 2` behind). All distances are
//! straight-line.
//!
//! # Mapping of the rrt kinds
//! | rrt kind | scattershot kind |
//! |---|---|
//! | `Boss::Hit` (boss.rs) | [`BossHit`]: stage, hp, held, side, dist (boss or spawned star) |
//! | `WhompKing::Pound` | [`WhompKingPound`] |
//! | `BigBoo::Hit` | [`BigBooHit`] |
//! | `Wiggler::Stomp` | [`WigglerStomp`] |
//! | `Eyerok::PunchEye` | [`EyerokPunchEye`] |
//! | `Eyerok::Wake` | [`EyerokWake`] |
//! | `BigBully::PushOff` | [`BigBullyPushOff`] |
//! | `Bowser::GrabTail` | [`BowserGrabTail`] |
//! | `Bowser::ThrowAtBomb` | [`BowserThrowAtBomb`] |
//!
//! Not ported (search machinery, not a state distinction): the budgets (GA
//! population, generations, horizon), `obj_weight`/success values, kinship,
//! `Precision::Precise`, `steer_target`/`steer_button` (dodge and approach
//! points, B/A/Z hints), `progress` scores and heuristics (they turn into the
//! bucketed distance fields), `exists_in`, and `success` as a test (it turns
//! into fields that make the success state a cell of its own: hp, phase). Also
//! left out: the `whomphits` / `Boss::WhompFast` switch (not in these
//! sources: `WhompKingPound` always covers the whole fight), the objective
//! `key()`/`Fight` identity (per-object objectives become the nearest matching
//! object), and the "hp is junk (2048) before init" guard of `hurt_or`
//! (junk hit points are simply written as they are, or as 3 for Big Boo, as
//! rrt's heuristic does).
//!
//! Every kind has `step` (distance bucket size, default 250, rrt's
//! `arrival_scale` is 400) and, where an angle matters, `sectors` (default 8).
//! `star` is `[course, index]` of the boss's star (the fight ends once it is
//! owned); left out, it is read from the boss's behaviour parameter as rrt's
//! `star_of` does.

use obrrt_core::{Obj, St, bhv_addr};
use serde::Deserialize;
use serde_json::Value;

use super::util::{bucket, dist};
use crate::objective::{Cx, LaneRole, Objective};

// Mario actions (include/sm64.h), as in rrt's extra/bosses.rs.
const ACT_PICKING_UP_BOWSER: u32 = 0x0000_0390;
const ACT_HOLDING_BOWSER: u32 = 0x0000_0391;
const ACT_GROUND_POUND: u32 = 0x0080_08A9;
const ACT_GROUND_POUND_LAND: u32 = 0x0080_023C;

// Boss actions (whomp.inc.c, boo.inc.c, wiggler, eyerok, bully, bowser).
#[cfg(test)]
const WHOMP_INIT: i32 = 0;
const WHOMP_PREPARE_JUMP: i32 = 3;
const WHOMP_JUMP: i32 = 4;
const WHOMP_LAND: i32 = 5;
const WHOMP_ON_GROUND: i32 = 6;
const WHOMP_DIE: i32 = 8;
const BIG_BOO_INACTIVE: i32 = 0;
const BIG_BOO_HURT: i32 = 3;
const BIG_BOO_DEAD: i32 = 4;
const WIGGLER_UNINITIALIZED: i32 = 0;
const WIGGLER_JUMPED_ON: i32 = 3;
const WIGGLER_SHRINK: i32 = 4;
const WIGGLER_FALL_THROUGH_FLOOR: i32 = 5;
const EYEROK_BOSS_SLEEP: i32 = 0;
const EYEROK_HAND_SLEEP: i32 = 0;
const EYEROK_HAND_SHOW_EYE: i32 = 3;
const EYEROK_HAND_DIE: i32 = 15;
const BULLY_KNOCKBACK: i32 = 2;
const BULLY_INACTIVE: i32 = 4;
const BULLY_ACTIVATE_AND_FALL: i32 = 5;
const BULLY_LAVA_DEATH: i32 = 100;
const BULLY_DEATH_PLANE_DEATH: i32 = 101;
const BOWSER_THROWN: i32 = 1;
const BOWSER_DEAD: i32 = 4;

// Bowser levels (obrrt_core::layout::LEVEL_BOWSER_*).
const LEVEL_BOWSER_1: u32 = 30;
const LEVEL_BOWSER_2: u32 = 33;
const LEVEL_BOWSER_3: u32 = 34;

/// A spawned star flies to its home (spawn_star.inc.c).
const STAR_BHV: &str = "bhvStarSpawnCoordinates";

/// One behaviour name or a list of them.
#[derive(Deserialize, Clone)]
#[serde(untagged)]
pub enum Bhvs {
    One(String),
    Many(Vec<String>),
}

impl Bhvs {
    fn addrs(&self) -> Vec<u32> {
        match self {
            Bhvs::One(s) => bhv_addr(s).into_iter().collect(),
            Bhvs::Many(v) => v.iter().filter_map(|s| bhv_addr(s)).collect(),
        }
    }
}

fn one(s: &str) -> Bhvs {
    Bhvs::One(s.to_string())
}
fn step() -> f32 {
    250.0
}
fn sectors() -> u32 {
    8
}

// ---------------------------------------------------------------------------
// Shared helpers.

fn objs(st: &St) -> &[Obj] {
    st.objects.as_deref().map(|v| v.as_slice()).unwrap_or(&[])
}

/// The matching object nearest to Mario that satisfies `ok`.
fn nearest<'a>(st: &'a St, addrs: &[u32], ok: impl Fn(&Obj) -> bool) -> Option<&'a Obj> {
    objs(st)
        .iter()
        .filter(|o| addrs.contains(&o.bhv) && ok(o))
        .min_by(|a, b| dist(a.pos, st.pos).total_cmp(&dist(b.pos, st.pos)))
}

/// Whether the boss's star is owned: `star` = [course, index], else the star
/// the boss's behaviour parameter names in the current course (rrt `star_of`).
fn star_owned(st: &St, o: &Obj, star: &Option<[i32; 2]>) -> bool {
    match star {
        Some([c, i]) => st.has_star(*c as i16, *i as u8),
        None => {
            let index = (o.beh_params >> 24) as u8;
            (1..=15).contains(&st.course) && index <= 5 && st.has_star(st.course, index)
        }
    }
}

fn hdist(a: [f32; 3], b: [f32; 3]) -> f32 {
    (a[0] - b[0]).hypot(a[2] - b[2])
}

fn yaw_to_vec(yaw: i32) -> (f32, f32) {
    let a = yaw as f32 * std::f32::consts::TAU / 65536.0;
    (a.sin(), a.cos())
}

/// SM64 yaw (0 = +z, 0x4000 = +x) of the direction from `a` to `b`.
fn yaw_between(a: [f32; 3], b: [f32; 3]) -> i32 {
    ((b[0] - a[0]).atan2(b[2] - a[2]) * 65536.0 / std::f32::consts::TAU) as i32
}

/// Signed difference of two yaws, -0x8000..0x8000.
fn yaw_diff(a: i32, b: i32) -> i32 {
    (a - b + 0x8000).rem_euclid(0x10000) - 0x8000
}

fn offset(p: [f32; 3], yaw: i32, forward: f32, right: f32, up: f32) -> [f32; 3] {
    let (sx, cz) = yaw_to_vec(yaw);
    [p[0] + forward * sx + right * cz, p[1] + up, p[2] + forward * cz - right * sx]
}

/// Where Mario is around `o`, in `n` sectors centred on its facing: 0 in
/// front, `n / 2` directly behind.
fn around(st: &St, o: &Obj, n: u32) -> i32 {
    let d = yaw_diff(yaw_between(o.pos, st.pos), o.yaw);
    let u = (d + 0x10000 / (2 * n as i32)).rem_euclid(0x10000) as u32;
    ((u * n) >> 16) as i32
}

/// `bucket` limited to 0..=max, so far-away states share one value.
fn cb(v: f32, step: f32, max: i32) -> i32 {
    bucket(v, step).clamp(0, max)
}

// ---------------------------------------------------------------------------
// King Bob-omb (Boss::Hit).

/// `Boss::Hit` (boss.rs): the stages of a boss fight that ends in a star. For
/// King Bob-omb: Alive (hp > 0), Beaten (act 7: hp 0, waiting to speak), Done
/// (act 8: hidden, the star spawned and flying to its home). Gate: the boss is
/// loaded, its star is not owned, and (for Done) the spawned star exists.
///
/// Fields: `stage` (0 alive, 1 beaten, 2 done); `hp` (alive: hit points left,
/// else 0); `held` (Mario holds the boss); `side` (alive: Mario's sector
/// around the boss, 0 in front, `sectors / 2` behind, which is where he is
/// grabbed from; else -1); `dist` (alive: bucketed distance to the boss; done:
/// to the spawned star; beaten: -1).
///
/// ```json
/// {"kind": "BossHit", "params": {"bhv": "bhvKingBobomb", "star": [1, 0]}}
/// ```
#[derive(Deserialize)]
pub struct BossHit {
    #[serde(default = "king")]
    pub bhv: Bhvs,
    /// Boss action for Beaten.
    #[serde(default = "beaten_act")]
    pub beaten_act: i32,
    /// Boss action for Done.
    #[serde(default = "done_act")]
    pub done_act: i32,
    #[serde(default = "king_star")]
    pub star: Option<[i32; 2]>,
    #[serde(default = "step")]
    pub step: f32,
    #[serde(default = "sectors")]
    pub sectors: u32,
    /// Only key this boss when Mario is within `max_dist` (or holding it).
    #[serde(default)]
    pub max_dist: Option<f32>,
    /// Optional 1-based act filter (e.g. King Bob-omb only exists on Act 1).
    #[serde(default)]
    pub act: Option<u8>,
}

fn king() -> Bhvs {
    one("bhvKingBobomb")
}
fn beaten_act() -> i32 {
    7
}
fn done_act() -> i32 {
    8
}
fn king_star() -> Option<[i32; 2]> {
    Some([1, 0])
}

impl Objective for BossHit {
    fn fields(&self) -> &[&'static str] {
        &["stage", "hp", "held", "side", "dist"]
    }

    fn needs_objects(&self) -> bool {
        true
    }

    fn eval(&self, st: &St, cx: &mut Cx) {
        if self.act.is_some_and(|a| a != st.act) {
            return;
        }
        let addrs = self.bhv.addrs();
        // The held one, else the nearest.
        let held = objs(st).iter().find(|o| addrs.contains(&o.bhv) && Some(o.slot) == st.held_slot);
        let Some(b) = held.or_else(|| nearest(st, &addrs, |_| true)) else { return };
        if star_owned(st, b, &self.star) {
            return;
        }
        let index = self.star.map_or((b.beh_params >> 24) as u8, |s| s[1] as u8);
        let spawned = || {
            let star = bhv_addr(STAR_BHV)?;
            objs(st).iter().find(|o| o.bhv == star && (o.beh_params >> 24) as u8 == index)
        };
        if b.action == self.beaten_act {
            if held.is_none() && self.max_dist.is_some_and(|m| m > 0.0 && dist(st.pos, b.pos) > m) {
                return;
            }
            // Beaten (waiting to speak): 1 state.
            cx.put(0, 1);
            cx.put(1, 0);
            return;
        }
        if b.action == self.done_act {
            // Done counts only with a star to collect: <= 3 states (dist 0..=2).
            let Some(s) = spawned() else { return };
            let sd = dist(st.pos, s.home);
            if self.max_dist.is_some_and(|m| m > 0.0 && sd > m) {
                return;
            }
            cx.put(0, 2);
            cx.put(1, 0);
            cx.put(4, cb(sd, self.step, 2));
            return;
        }
        if b.health <= 0 {
            return;
        }
        let hp = b.health.clamp(1, 3);
        if held.is_some() {
            // Holding boss: 3 states (hp 1..=3).
            cx.put(0, 0);
            cx.put(1, hp);
            cx.put(2, 1);
            return;
        }
        let bd = dist(st.pos, b.pos);
        if self.max_dist.is_some_and(|m| m > 0.0 && bd > m) {
            return;
        }
        // Alive & not held: hp(3) * {far(1), close+front(1), close+behind(1)} = 9 states -> total <= 16v!
        cx.put(0, 0);
        cx.put(1, hp);
        cx.put(2, 0);
        if bd > (self.step * 2.0).max(500.0) {
            cx.put(4, 1);
        } else {
            let behind = (around(st, b, 4) == 2) as i32;
            cx.put(3, behind);
            cx.put(4, 0);
        }
    }
}

// ---------------------------------------------------------------------------
// Whomp King.

/// `WhompKing::Pound`: lure him into falling flat (stand in front of him),
/// dodge, get on his back and ground pound it (whomp.inc.c). Gate: hp 1-3,
/// action below 8 (dying), star not owned.
///
/// Fields: `hp`; `phase` (0 waiting to start, 1 chasing/other, 2 falling
/// (prepare-jump/jump), 3 lying flat); `dist` (lying: horizontal distance to
/// the middle of his back, bucketed by `back_step`; else straight-line
/// distance to him by `step`); `on_top` (lying: above his back and within
/// 350 of it, else 0); `pound` (lying: Mario's action, 0 other, 1 ground
/// pounding, 2 landed from a pound; else 0).
///
/// ```json
/// {"kind": "WhompKingPound", "params": {"back_step": 150}}
/// ```
#[derive(Deserialize)]
pub struct WhompKingPound {
    #[serde(default = "whomp")]
    pub bhv: Bhvs,
    #[serde(default)]
    pub star: Option<[i32; 2]>,
    #[serde(default = "step")]
    pub step: f32,
    #[serde(default = "back_step")]
    pub back_step: f32,
    #[serde(default)]
    pub max_dist: Option<f32>,
    #[serde(default)]
    pub act: Option<u8>,
}

fn whomp() -> Bhvs {
    one("bhvWhompKingBoss")
}
fn back_step() -> f32 {
    150.0
}

impl Objective for WhompKingPound {
    fn fields(&self) -> &[&'static str] {
        &["hp", "phase", "dist", "on_top", "pound"]
    }

    fn needs_objects(&self) -> bool {
        true
    }

    fn eval(&self, st: &St, cx: &mut Cx) {
        if self.act.is_some_and(|a| a != st.act) {
            return;
        }
        let active = |o: &Obj| ((1..=3).contains(&o.health) && o.action < WHOMP_DIE) || o.action == WHOMP_DIE;
        let Some(o) = nearest(st, &self.bhv.addrs(), active) else { return };
        if star_owned(st, o, &self.star) {
            return;
        }
        if o.action == WHOMP_DIE {
            // Keep the death dialog/explosion as a distinct cell until the star spawns.
            cx.put(0, 0);
            cx.put(1, 4);
            return;
        }
        if self.max_dist.is_some_and(|m| m > 0.0 && dist(st.pos, o.pos) > m) {
            return;
        }
        // Compact anti-bloat cap (`<= 16v`): 1 dying + 3*2 standing/jumping + 3*3 lying = 16v.
        let hp = o.health.clamp(1, 3);
        cx.put(0, hp);
        let lying = matches!(o.action, WHOMP_LAND | WHOMP_ON_GROUND);
        if lying {
            cx.put(1, 3);
            let back = offset(o.pos, o.yaw, 480.0, 0.0, 200.0);
            let h = hdist(st.pos, back);
            let on_top = st.pos[1] > back[1] - 30.0 && h < 350.0;
            cx.put(3, on_top as i32);
            if on_top {
                let pound = matches!(st.action, ACT_GROUND_POUND | ACT_GROUND_POUND_LAND) as i32;
                cx.put(4, pound);
            }
        } else {
            let phase = match o.action {
                WHOMP_PREPARE_JUMP | WHOMP_JUMP => 2,
                _ => 1,
            };
            cx.put(1, phase);
        }
    }
    fn lane_role(&self) -> LaneRole {
        LaneRole::HpBoss { max: 3 }
    }
}

// ---------------------------------------------------------------------------
// Big Boo.

/// `BigBoo::Hit`: punch or kick a Big Boo from its side while it is visible
/// (boo.inc.c). Gate: active (`oAction != BIG_BOO_INACTIVE`), star not owned,
/// within `max_dist` (default 1400u).
///
/// Compact anti-bloat fields (`<= 15` distinct values total, never 421v):
/// - Dead / final hit: `(hp=0, phase=3)` (1 state)
/// - Hurt (`BIG_BOO_HURT`, `hp ∈ 2..=3`): `(hp, phase=1)` (2 states)
/// - Active fighting (`hp ∈ 1..=3, phase=2`):
///   - Far (`dist > 550`): `(hp, 2, dist=1)` (3 states)
///   - Close (`dist <= 550`), intangible: `(hp, 2, tangible=0, dist=0)` (3 states)
///   - Close (`dist <= 550`), tangible: `(hp, 2, tangible=1, dist=0, flank=0|1)` (6 states)
///
/// ```json
/// {"kind": "BigBooHit", "params": {"max_dist": 1400}}
/// ```
#[derive(Deserialize)]
pub struct BigBooHit {
    #[serde(default = "big_boos")]
    pub bhv: Bhvs,
    #[serde(default)]
    pub star: Option<[i32; 2]>,
    #[serde(default = "step")]
    pub step: f32,
    #[serde(default = "sectors")]
    pub sectors: u32,
    /// Only key this boss when Mario is within `max_dist` (default 1400u; `<= 0` disables).
    #[serde(default = "default_big_boo_max_dist")]
    pub max_dist: Option<f32>,
    /// Optional 1-based act filter (e.g. King Bob-omb only exists on Act 1).
    #[serde(default)]
    pub act: Option<u8>,
}

fn default_big_boo_max_dist() -> Option<f32> {
    Some(1400.0)
}

fn big_boos() -> Bhvs {
    Bhvs::Many(["bhvGhostHuntBigBoo", "bhvBalconyBigBoo", "bhvMerryGoRoundBigBoo"].map(String::from).to_vec())
}

impl Objective for BigBooHit {
    fn fields(&self) -> &[&'static str] {
        &["hp", "phase", "tangible", "dist", "side"]
    }

    fn needs_objects(&self) -> bool {
        true
    }

    fn eval(&self, st: &St, cx: &mut Cx) {
        if self.act.is_some_and(|a| a != st.act) {
            return;
        }
        // Silent while Big Boo is hidden/unspawned (`BIG_BOO_INACTIVE == 0`, waiting for small Boos).
        let Some(o) = nearest(st, &self.bhv.addrs(), |o| o.action != BIG_BOO_INACTIVE) else { return };
        if star_owned(st, o, &self.star) {
            return;
        }
        let d = dist(st.pos, o.pos);
        if self.max_dist.is_some_and(|m| m > 0.0 && d > m) {
            return;
        }
        if o.action == BIG_BOO_DEAD || (o.action == BIG_BOO_HURT && o.health <= 1) {
            // Keep final-hit/death frames as a distinct cell until the star spawns (1 state).
            cx.put(0, 0);
            cx.put(1, 3);
            return;
        }
        let hp = if (1..=3).contains(&o.health) { o.health } else { 3 };
        if o.action == BIG_BOO_HURT {
            // Hurt/invincible frames: omit dist/tangible/side (2 states: hp=2,3).
            cx.put(0, hp);
            cx.put(1, 1);
            return;
        }
        cx.put(0, hp);
        cx.put(1, 2);
        let close_thresh = (self.step * 2.2).clamp(450.0, 650.0);
        if d > close_thresh {
            cx.put(3, 1);
        } else {
            let tang = (o.interact_type != 0) as i32;
            cx.put(2, tang);
            cx.put(3, 0);
            if tang != 0 {
                let flank = (around(st, o, 4) != 0) as i32;
                cx.put(4, flank);
            }
        }
    }
    fn lane_role(&self) -> LaneRole {
        LaneRole::HpBoss { max: 3 }
    }
}

// ---------------------------------------------------------------------------
// Wiggler.

/// `Wiggler::Stomp`: stomp or ground pound the Wiggler's head (wiggler.inc.c).
/// Gate: hp 1-4 and not uninitialised or falling; star not owned; within `max_dist`
/// (default 1400u, silent outside Wiggler's room).
///
/// Compact anti-bloat fields (`<= 13` distinct values total, never 317v):
/// - Shrinking/dying (`WIGGLER_SHRINK` or `hp == 1`): `(hp=1, jumped=2)` (1 state)
/// - Stomp landed (`WIGGLER_JUMPED_ON`): `(hp, jumped=1)` (3 states)
/// - Fighting: `(hp, jumped=0, far=0|1, above=0|1)` where `above` is only keyed when
///   within `step` of the head (3 * 3 = 9 states).
///
/// ```json
/// {"kind": "WigglerStomp", "params": {"step": 450, "dy_step": 100, "max_dist": 1400}}
/// ```
#[derive(Deserialize)]
pub struct WigglerStomp {
    #[serde(default = "wiggler")]
    pub bhv: Bhvs,
    #[serde(default)]
    pub star: Option<[i32; 2]>,
    #[serde(default = "wiggler_step")]
    pub step: f32,
    #[serde(default = "dy_step")]
    pub dy_step: f32,
    #[serde(default = "wiggler_max_dist")]
    pub max_dist: Option<f32>,
}

fn wiggler() -> Bhvs {
    one("bhvWigglerHead")
}
fn wiggler_step() -> f32 {
    450.0
}
fn wiggler_max_dist() -> Option<f32> {
    Some(1400.0)
}
fn dy_step() -> f32 {
    100.0
}

impl Objective for WigglerStomp {
    fn fields(&self) -> &[&'static str] {
        &["hp", "jumped", "dist", "above"]
    }

    fn needs_objects(&self) -> bool {
        true
    }

    fn eval(&self, st: &St, cx: &mut Cx) {
        let active = |o: &Obj| {
            !matches!(o.action, WIGGLER_UNINITIALIZED | WIGGLER_FALL_THROUGH_FLOOR) && (1..=4).contains(&o.health)
        };
        let Some(o) = nearest(st, &self.bhv.addrs(), active) else { return };
        if star_owned(st, o, &self.star) {
            return;
        }
        if o.action == WIGGLER_SHRINK || o.health == 1 {
            // Protect the ~50f shrinking/dying cutscene after stomp #3 until bhvSpawnedStar appears.
            cx.put(0, 1);
            cx.put(1, 2);
            return;
        }
        let d = dist(st.pos, o.pos);
        if self.max_dist.is_some_and(|m| m > 0.0 && d > m) {
            return;
        }
        let jumped = o.action == WIGGLER_JUMPED_ON;
        cx.put(0, o.health);
        cx.put(1, jumped as i32);
        if !jumped {
            let far = (d > self.step) as i32;
            let above = (far == 0 && (st.pos[1] - o.pos[1]) >= self.dy_step) as i32;
            cx.put(2, far);
            cx.put(3, above);
        }
    }
    fn lane_role(&self) -> LaneRole {
        LaneRole::HpBoss { max: 4 }
    }
}

// ---------------------------------------------------------------------------
// Eyerok.

fn eyerok_star() -> Option<[i32; 2]> {
    Some([8, 3])
}

/// `Eyerok::PunchEye`: punch a hand's eye while it is open and Mario is in
/// front of it (eyerok.inc.c). Gate: a hand awake and not dying, hp 2-4, the
/// Eyerok star (SSL, 3) not owned.
///
/// Fields: `hp`; `eye` (the eye is open: action 3); `front` (Mario within
/// 0x3000 of the hand's facing); `dist`.
///
/// ```json
/// {"kind": "EyerokPunchEye", "params": {"step": 150}}
/// ```
#[derive(Deserialize)]
pub struct EyerokPunchEye {
    #[serde(default = "eyerok_hand")]
    pub bhv: Bhvs,
    #[serde(default = "eyerok_star")]
    pub star: Option<[i32; 2]>,
    #[serde(default = "step")]
    pub step: f32,
}

fn eyerok_hand() -> Bhvs {
    one("bhvEyerokHand")
}

impl Objective for EyerokPunchEye {
    fn fields(&self) -> &[&'static str] {
        &["hp", "eye", "front", "dist"]
    }

    fn needs_objects(&self) -> bool {
        true
    }

    fn eval(&self, st: &St, cx: &mut Cx) {
        let addrs = self.bhv.addrs();
        let hands: Vec<&Obj> = objs(st)
            .iter()
            .filter(|o| addrs.contains(&o.bhv) && o.action != EYEROK_HAND_SLEEP && (1..=4).contains(&o.health))
            .collect();
        let Some(&first) = hands.first() else { return };
        if star_owned(st, first, &self.star) {
            return;
        }
        // Sum HP across all active hands so defeating Hand 1 and approaching Hand 2 (hp=4)
        // never collides with the pre-fight (8 HP) bucket!
        let total_hp: i32 = hands
            .iter()
            .map(|h| if h.action == EYEROK_HAND_DIE { 1 } else { h.health.clamp(1, 4) })
            .sum();
        let fighting = hands
            .iter()
            .copied()
            .filter(|h| h.action != EYEROK_HAND_DIE && h.health >= 2)
            .min_by(|a, b| dist(st.pos, a.pos).total_cmp(&dist(st.pos, b.pos)));
        let Some(o) = fighting else {
            // Both hands dying (EYEROK_HAND_DIE / hp==1): keep a protected cell until star spawns.
            cx.put(0, 0);
            cx.put(1, 2);
            return;
        };
        // Compact anti-bloat cap (`<= 22v`): 1 dying + 7 total_hp * {eye=0, eye=1+back, eye=1+front}.
        cx.put(0, total_hp.clamp(1, 8));
        let eye_open = o.action == EYEROK_HAND_SHOW_EYE;
        cx.put(1, eye_open as i32);
        if eye_open {
            cx.put(2, (yaw_diff(yaw_between(o.pos, st.pos), o.yaw).abs() < 0x3000) as i32);
        }
    }
    fn lane_role(&self) -> LaneRole {
        LaneRole::HpBoss { max: 8 }
    }
}

/// `Eyerok::Wake`: come within 500 of the sleeping Eyerok to start the fight.
/// Gate: the boss is loaded and the star not owned.
///
/// Fields: `awake` (its action is not 0); `dist` (asleep: bucketed distance
/// to it, else -1; the default `step` 250 puts the 500 wake radius on a
/// bucket edge).
///
/// ```json
/// {"kind": "EyerokWake"}
/// ```
#[derive(Deserialize)]
pub struct EyerokWake {
    #[serde(default = "eyerok_boss")]
    pub bhv: Bhvs,
    #[serde(default = "eyerok_star")]
    pub star: Option<[i32; 2]>,
    #[serde(default = "step")]
    pub step: f32,
}

fn eyerok_boss() -> Bhvs {
    one("bhvEyerokBoss")
}

impl Objective for EyerokWake {
    fn fields(&self) -> &[&'static str] {
        &["awake", "dist"]
    }

    fn needs_objects(&self) -> bool {
        true
    }

    fn eval(&self, st: &St, cx: &mut Cx) {
        let Some(o) = nearest(st, &self.bhv.addrs(), |_| true) else { return };
        if star_owned(st, o, &self.star) {
            return;
        }
        let asleep = o.action == EYEROK_BOSS_SLEEP;
        cx.put(0, o.action.clamp(0, 3));
        cx.put(1, if asleep { cb(dist(st.pos, o.pos), self.step, 20) } else { -1 });
    }
}

// ---------------------------------------------------------------------------
// Big bullies.

/// `BigBully::PushOff`: push a bully off its platform into lava or the death
/// plane (bully.inc.c). Bullies have no hit points; the fight is how far it
/// has been pushed. Gate: active (not inactive, not activating), star not
/// owned. The two death actions are written too, so the defeat is a cell.
///
/// Fields: `phase` (0 fighting, 1 knocked back, 2 dead); `pushed` (distance
/// from its home across plus three times the drop below it, in `push_step`
/// buckets, 0..=10); `dist` (straight-line to it); `behind` (Mario is behind
/// it along the push direction: away from home, or away from Mario near home).
///
/// ```json
/// {"kind": "BigBullyPushOff", "params": {"push_step": 300}}
/// ```
#[derive(Deserialize)]
pub struct BigBullyPushOff {
    #[serde(default = "bullies")]
    pub bhv: Bhvs,
    #[serde(default)]
    pub star: Option<[i32; 2]>,
    #[serde(default = "step")]
    pub step: f32,
    #[serde(default = "push_step")]
    pub push_step: f32,
    #[serde(default)]
    pub max_dist: Option<f32>,
    #[serde(default)]
    pub act: Option<u8>,
}

fn bullies() -> Bhvs {
    Bhvs::Many(["bhvBigBully", "bhvBigBullyWithMinions", "bhvBigChillBully"].map(String::from).to_vec())
}
fn push_step() -> f32 {
    300.0
}

impl Objective for BigBullyPushOff {
    fn fields(&self) -> &[&'static str] {
        &["phase", "pushed", "dist", "behind"]
    }

    fn needs_objects(&self) -> bool {
        true
    }

    fn eval(&self, st: &St, cx: &mut Cx) {
        if self.act.is_some_and(|a| a != st.act) {
            return;
        }
        let active = |o: &Obj| !matches!(o.action, BULLY_INACTIVE | BULLY_ACTIVATE_AND_FALL);
        let Some(o) = nearest(st, &self.bhv.addrs(), active) else { return };
        if star_owned(st, o, &self.star) {
            return;
        }
        if self.max_dist.is_some_and(|m| dist(st.pos, o.pos) > m) {
            return;
        }
        let phase = match o.action {
            BULLY_LAVA_DEATH | BULLY_DEATH_PLANE_DEATH => 2,
            BULLY_KNOCKBACK => 1,
            _ => 0,
        };
        // Compact anti-bloat cap (`<= 14v`): 1 dead + 4 knockback + 3*3 fighting = 14v.
        cx.put(0, phase);
        if phase == 2 {
            return;
        }
        let pushed = hdist(o.pos, o.home) + (o.home[1] - o.pos[1]).max(0.0) * 3.0;
        if phase == 1 {
            cx.put(1, cb(pushed, self.push_step, 3));
            return;
        }
        cx.put(1, cb(pushed, self.push_step, 2));
        let d = dist(st.pos, o.pos);
        if d > (self.step * 2.5).max(600.0) {
            cx.put(2, 1);
        } else {
            cx.put(2, 0);
            let (mut dx, mut dz) = (o.pos[0] - o.home[0], o.pos[2] - o.home[2]);
            if dx.hypot(dz) < 60.0 {
                (dx, dz) = (o.pos[0] - st.pos[0], o.pos[2] - st.pos[2]);
            }
            let n = dx.hypot(dz).max(1e-3);
            let along = ((st.pos[0] - o.pos[0]) * dx + (st.pos[2] - o.pos[2]) * dz) / n;
            cx.put(3, (along < -50.0) as i32);
        }
    }
}

// ---------------------------------------------------------------------------
// Bowser.

fn holding_bowser(st: &St) -> bool {
    matches!(st.action, ACT_PICKING_UP_BOWSER | ACT_HOLDING_BOWSER)
}

/// Bowser alive and its key not yet had (the first key is BITDW's, the
/// second BITFS's; `SAVE_FLAG_HAVE_KEY_2` handles 1-key routes that skip Key 1).
fn bowser_fighting(st: &St, o: &Obj) -> bool {
    let key_done = match st.level as u32 {
        LEVEL_BOWSER_1 => st.keys >= 1 || st.has_key_1(),
        LEVEL_BOWSER_2 => (st.save_flags & obrrt_core::layout::SAVE_FLAG_HAVE_KEY_2) != 0 || st.has_key_2(),
        LEVEL_BOWSER_3 => false,
        _ => return false,
    };
    !key_done && o.health > 0 && o.action != BOWSER_DEAD
}

/// Bowser's tail anchor nearest him, else a point behind him.
fn bowser_tail(st: &St, o: &Obj) -> [f32; 3] {
    let anchor = bhv_addr("bhvBowserTailAnchor");
    objs(st)
        .iter()
        .filter(|t| Some(t.bhv) == anchor)
        .map(|t| t.pos)
        .filter(|p| dist(*p, o.pos) < 700.0)
        .min_by(|a, b| dist(*a, o.pos).total_cmp(&dist(*b, o.pos)))
        .unwrap_or_else(|| o.behind(300.0))
}

fn bowser_of<'a>(st: &'a St, bhv: &Bhvs) -> Option<&'a Obj> {
    nearest(st, &bhv.addrs(), |o| bowser_fighting(st, o))
}

fn bowser() -> Bhvs {
    one("bhvBowser")
}
fn tail_step() -> f32 {
    150.0
}

/// `Bowser::GrabTail`: get behind Bowser and grab his tail (B) while facing
/// his way (mario_check_object_grab: within 0x5000 here). Gate: a Bowser level
/// whose key is not yet had, Bowser alive. Picking him up always ends in
/// holding him, so `held` makes that success a cell.
///
/// Fields: `hp`; `held` (Mario is picking up or holding Bowser); `behind`
/// (Mario is on his tail's side: more than 150 behind him); `tail` (distance
/// to the tail anchor in `tail_step` buckets, 0..=12); `facing` (not held:
/// Mario's yaw within 0x5000 of Bowser's, else -1).
///
/// ```json
/// {"kind": "BowserGrabTail", "params": {"tail_step": 150}}
/// ```
#[derive(Deserialize)]
pub struct BowserGrabTail {
    #[serde(default = "bowser")]
    pub bhv: Bhvs,
    #[serde(default = "tail_step")]
    pub tail_step: f32,
}

fn behind_bowser(st: &St, o: &Obj) -> bool {
    let (fx, fz) = yaw_to_vec(o.yaw);
    (st.pos[0] - o.pos[0]) * fx + (st.pos[2] - o.pos[2]) * fz < -150.0
}

impl Objective for BowserGrabTail {
    fn fields(&self) -> &[&'static str] {
        &["hp", "held", "behind", "tail", "facing"]
    }

    fn needs_objects(&self) -> bool {
        true
    }

    fn eval(&self, st: &St, cx: &mut Cx) {
        let Some(o) = bowser_of(st, &self.bhv) else { return };
        let held = holding_bowser(st);
        cx.put(0, o.health);
        cx.put(1, held as i32);
        cx.put(2, behind_bowser(st, o) as i32);
        cx.put(3, cb(dist(st.pos, bowser_tail(st, o)), self.tail_step, 12));
        cx.put(4, if held { -1 } else { (yaw_diff(st.yaw as i32, o.yaw).abs() < 0x5000) as i32 });
    }
}

/// `Bowser::ThrowAtBomb`: (grab him,) spin him with the stick and throw him
/// into a bomb at the arena's edge (bowser.inc.c). Gate as `BowserGrabTail`.
///
/// Fields: `hp`; `mode` (0 free, 1 holding him, 2 thrown: his action is the
/// thrown one); `spin` (holding: Mario's yaw rate `angle_vel[1]` in
/// `spin_step` buckets, clamped -4..=4; else 0, since only the full spin gives
/// the 2.5x throw); `aim` (holding: Mario's yaw within 0x1400 of a bomb, else
/// 0); `bomb` (thrown: distance from Bowser to the nearest `bhvBowserBomb`
/// in `bomb_step` buckets, 0..=8, else -1); `tail` (free: distance to the tail
/// anchor in `tail_step` buckets, else -1).
///
/// ```json
/// {"kind": "BowserThrowAtBomb", "params": {"spin_step": 0x400}}
/// ```
#[derive(Deserialize)]
pub struct BowserThrowAtBomb {
    #[serde(default = "bowser")]
    pub bhv: Bhvs,
    #[serde(default = "spin_step")]
    pub spin_step: f32,
    #[serde(default = "bomb_step")]
    pub bomb_step: f32,
    #[serde(default = "tail_step")]
    pub tail_step: f32,
}

fn spin_step() -> f32 {
    1024.0
}
fn bomb_step() -> f32 {
    500.0
}

impl Objective for BowserThrowAtBomb {
    fn fields(&self) -> &[&'static str] {
        &["hp", "mode", "spin", "aim", "bomb", "tail"]
    }

    fn needs_objects(&self) -> bool {
        true
    }

    fn eval(&self, st: &St, cx: &mut Cx) {
        let Some(o) = bowser_of(st, &self.bhv) else { return };
        let bomb = bhv_addr("bhvBowserBomb");
        let bombs = || objs(st).iter().filter(move |b| Some(b.bhv) == bomb);
        cx.put(0, o.health);
        if holding_bowser(st) {
            cx.put(1, 1);
            cx.put(2, bucket(st.angle_vel[1] as f32, self.spin_step).clamp(-4, 4));
            cx.put(3, bombs().any(|b| yaw_diff(yaw_between(st.pos, b.pos), st.yaw as i32).abs() < 0x1400) as i32);
            cx.put(4, -1);
            cx.put(5, -1);
        } else if o.action == BOWSER_THROWN {
            cx.put(1, 2);
            cx.put(2, 0);
            cx.put(3, 0);
            let d = bombs().map(|b| dist(b.pos, o.pos)).fold(f32::MAX, f32::min);
            cx.put(4, if d == f32::MAX { 8 } else { cb(d, self.bomb_step, 8) });
            cx.put(5, -1);
        } else {
            cx.put(1, 0);
            cx.put(2, 0);
            cx.put(3, 0);
            cx.put(4, -1);
            cx.put(5, cb(dist(st.pos, bowser_tail(st, o)), self.tail_step, 12));
        }
    }
}

fn mk<T: Objective + serde::de::DeserializeOwned + 'static>(p: &Value) -> Option<anyhow::Result<Box<dyn Objective>>> {
    Some(serde_json::from_value::<T>(p.clone()).map(|t| Box::new(t) as Box<dyn Objective>).map_err(Into::into))
}

/// The kinds of this family: `Some(objective)` for a kind name it knows, else `None`.
pub fn build(kind: &str, params: &Value) -> Option<anyhow::Result<Box<dyn Objective>>> {
    match kind {
        "BossHit" => mk::<BossHit>(params),
        "WhompKingPound" => mk::<WhompKingPound>(params),
        "BigBooHit" => mk::<BigBooHit>(params),
        "WigglerStomp" => mk::<WigglerStomp>(params),
        "EyerokPunchEye" => mk::<EyerokPunchEye>(params),
        "EyerokWake" => mk::<EyerokWake>(params),
        "BigBullyPushOff" => mk::<BigBullyPushOff>(params),
        "BowserGrabTail" => mk::<BowserGrabTail>(params),
        "BowserThrowAtBomb" => mk::<BowserThrowAtBomb>(params),
        _ => None,
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::testutil::{key_of, obj, st, with_objects};

    fn schema(kind: &str, params: &str) -> String {
        format!(r#"{{"kind":"{kind}","params":{params}}}"#)
    }
    fn k(kind: &str, params: &str, s: &St) -> Vec<(u8, i32)> {
        key_of(&schema(kind, params), 0, s)
    }
    fn at(pos: [f32; 3], objects: Vec<Obj>) -> St {
        with_objects(st(pos, 0.0, 9, 1, 0), objects)
    }

    #[test]
    fn silent_without_boss_or_when_star_owned() {
        for kind in ["BossHit", "WhompKingPound", "BigBooHit", "WigglerStomp", "EyerokPunchEye", "EyerokWake", "BigBullyPushOff", "BowserGrabTail", "BowserThrowAtBomb"] {
            assert!(k(kind, "{}", &at([0.0; 3], vec![])).is_empty(), "{kind}");
        }
        let mut king = obj("bhvKingBobomb", 1, [0.0, 0.0, 500.0]);
        king.health = 1;
        let mut s = at([0.0; 3], vec![king]);
        assert!(!k("BossHit", "{}", &s).is_empty());
        s.course_stars[0] = 1; // course 1, star 0
        assert!(k("BossHit", "{}", &s).is_empty());
    }

    #[test]
    fn boss_hit_stages() {
        let mut king = obj("bhvKingBobomb", 1, [0.0, 0.0, 400.0]);
        king.health = 2;
        let alive = k("BossHit", "{}", &at([0.0; 3], vec![king.clone()]));
        assert_eq!(alive, vec![(0, 0), (1, 2), (2, 0), (3, 1), (4, 0)]); // close & behind
        king.health = 1;
        assert_ne!(alive, k("BossHit", "{}", &at([0.0; 3], vec![king.clone()])));
        let mut s = at([0.0; 3], vec![king.clone()]);
        s.held_slot = Some(1);
        assert_eq!(k("BossHit", "{}", &s), vec![(0, 0), (1, 1), (2, 1)]);
        // Beaten.
        king.health = 0;
        king.action = 7;
        assert_eq!(k("BossHit", "{}", &at([0.0; 3], vec![king.clone()])), vec![(0, 1), (1, 0)]);
        // Done needs the spawned star; its distance is keyed (clamped 0..=2).
        king.action = 8;
        assert!(k("BossHit", "{}", &at([0.0; 3], vec![king.clone()])).is_empty());
        let mut star = obj("bhvStarSpawnCoordinates", 2, [0.0; 3]);
        star.home = [0.0, 0.0, 600.0];
        assert_eq!(k("BossHit", "{}", &at([0.0; 3], vec![king.clone(), star.clone()])), vec![(0, 2), (1, 0), (4, 2)]);
        assert_eq!(k("BossHit", "{}", &at([0.0, 0.0, 400.0], vec![king, star])), vec![(0, 2), (1, 0), (4, 0)]);

        // Exhaustive sweep strictly <= 16v!
        let mut seen = std::collections::BTreeSet::new();
        for hp in 0..=3 {
            for act in [0, 7, 8] {
                for held in [None, Some(1u16)] {
                    for &d in &[200.0f32, 450.0, 900.0] {
                        for &ang in &[0.0f32, 1.57, 3.14] {
                            let mut kb = obj("bhvKingBobomb", 1, [0.0; 3]);
                            kb.health = hp;
                            kb.action = act;
                            let mut st0 = at([d * ang.sin(), 0.0, d * ang.cos()], vec![kb, obj("bhvStarSpawnCoordinates", 2, [0.0; 3])]);
                            st0.held_slot = held;
                            let ky = k("BossHit", "{}", &st0);
                            if !ky.is_empty() {
                                seen.insert(ky);
                            }
                        }
                    }
                }
            }
        }
        assert!(seen.len() <= 16, "BossHit must stay <= 16v, got {}", seen.len());
    }

    #[test]
    fn boss_hit_side_is_relative_to_facing() {
        let mut king = obj("bhvKingBobomb", 1, [0.0, 0.0, 0.0]);
        king.health = 1;
        // King faces +z (yaw 0): Mario at -z is behind (1), at +z or side is not behind (0).
        assert_eq!(k("BossHit", "{}", &at([0.0, 0.0, 300.0], vec![king.clone()]))[3], (3, 0));
        assert_eq!(k("BossHit", "{}", &at([0.0, 0.0, -300.0], vec![king.clone()]))[3], (3, 1));
        assert_eq!(k("BossHit", "{}", &at([300.0, 0.0, 0.0], vec![king]))[3], (3, 0));
    }

    #[test]
    fn nearest_boss_is_chosen() {
        let mut a = obj("bhvKingBobomb", 1, [0.0, 0.0, 2000.0]);
        a.health = 1;
        let mut b = obj("bhvKingBobomb", 2, [0.0, 0.0, 100.0]);
        b.health = 2;
        let s = at([0.0; 3], vec![a, b]);
        assert_eq!(k("BossHit", "{}", &s)[1], (1, 2));
    }

    #[test]
    fn whomp_phases_and_back() {
        let mut w = obj("bhvWhompKingBoss", 1, [0.0, 0.0, 0.0]);
        w.health = 3;
        assert_eq!(k("WhompKingPound", "{}", &at([0.0, 0.0, 300.0], vec![w.clone()])), vec![(0, 3), (1, 1)]);
        w.action = WHOMP_DIE;
        assert_eq!(k("WhompKingPound", "{}", &at([0.0, 0.0, 300.0], vec![w.clone()])), vec![(0, 0), (1, 4)]);
        w.action = WHOMP_ON_GROUND;
        // His back is 480 ahead and 200 up; standing on it vs far away.
        let on = k("WhompKingPound", "{}", &at([0.0, 250.0, 480.0], vec![w.clone()]));
        assert_eq!(on, vec![(0, 3), (1, 3), (3, 1), (4, 0)]);
        let mut pounding = at([0.0, 250.0, 480.0], vec![w.clone()]);
        pounding.action = ACT_GROUND_POUND;
        assert_eq!(k("WhompKingPound", "{}", &pounding), vec![(0, 3), (1, 3), (3, 1), (4, 1)]);
        let far = k("WhompKingPound", "{}", &at([0.0, 0.0, -500.0], vec![w.clone()]));
        assert_eq!(far, vec![(0, 3), (1, 3), (3, 0)]);
        w.action = WHOMP_JUMP;
        assert_eq!(k("WhompKingPound", "{}", &at([0.0, 0.0, 300.0], vec![w]))[1], (1, 2));

        // Exhaustive sweep strictly <= 16v!
        let mut seen = std::collections::BTreeSet::new();
        for hp in 1..=3 {
            for act in [WHOMP_INIT, 1, WHOMP_PREPARE_JUMP, WHOMP_JUMP, WHOMP_LAND, WHOMP_ON_GROUND, WHOMP_DIE] {
                for mact in [0u32, ACT_GROUND_POUND, ACT_GROUND_POUND_LAND] {
                    for &pos in &[[0.0, 250.0, 480.0], [0.0, 0.0, -500.0]] {
                        let mut wo = obj("bhvWhompKingBoss", 1, [0.0; 3]);
                        wo.health = hp;
                        wo.action = act;
                        let mut s = at(pos, vec![wo]);
                        s.action = mact;
                        let ky = k("WhompKingPound", "{}", &s);
                        if !ky.is_empty() {
                            seen.insert(ky);
                        }
                    }
                }
            }
        }
        assert!(seen.len() <= 16, "WhompKingPound must stay <= 16v, got {}", seen.len());
    }

    #[test]
    fn big_boo_gate_and_sides() {
        let mut b = obj("bhvBalconyBigBoo", 1, [0.0; 3]);
        b.health = 3;
        b.interact_type = 1;
        // Hidden/unspawned (BIG_BOO_INACTIVE == 0): 100% silent!
        b.action = BIG_BOO_INACTIVE;
        assert!(k("BigBooHit", "{}", &at([0.0, 0.0, 200.0], vec![b.clone()])).is_empty());

        // Active fight: front (side=0) vs flank/behind (side=1) when close & tangible.
        b.action = 1;
        let front = k("BigBooHit", "{}", &at([0.0, 0.0, 200.0], vec![b.clone()]));
        assert_eq!(front, vec![(0, 3), (1, 2), (2, 1), (3, 0), (4, 0)]);
        assert_eq!(k("BigBooHit", "{}", &at([0.0, 0.0, -200.0], vec![b.clone()]))[4], (4, 1));
        // Outside max_dist (default 1400u): silent!
        assert!(k("BigBooHit", "{}", &at([0.0, 0.0, 1800.0], vec![b.clone()])).is_empty());

        b.action = BIG_BOO_HURT;
        b.health = 1;
        assert_eq!(k("BigBooHit", "{}", &at([0.0; 3], vec![b.clone()])), vec![(0, 0), (1, 3)]);
        b.health = 2;
        assert_eq!(k("BigBooHit", "{}", &at([0.0; 3], vec![b.clone()])), vec![(0, 2), (1, 1)]);
        b.action = BIG_BOO_DEAD;
        assert_eq!(k("BigBooHit", "{}", &at([0.0; 3], vec![b])), vec![(0, 0), (1, 3)]);

        // Exhaustive sweep across hp, action, tangibility, distance, and angles: strictly <= 15v!
        let mut seen = std::collections::BTreeSet::new();
        for hp in 0..=3 {
            for act in [0, 1, 2, BIG_BOO_HURT, BIG_BOO_DEAD] {
                for tang in [0u32, 1] {
                    for &d in &[150.0f32, 450.0, 800.0, 1300.0, 1800.0] {
                        for &ang in &[0.0f32, 1.57, 3.14, 4.71] {
                            let mut o = obj("bhvGhostHuntBigBoo", 1, [0.0; 3]);
                            o.health = hp;
                            o.action = act;
                            o.interact_type = tang;
                            let pos = [d * ang.sin(), 0.0, d * ang.cos()];
                            let key = k("BigBooHit", "{}", &at(pos, vec![o]));
                            if !key.is_empty() {
                                seen.insert(key);
                            }
                        }
                    }
                }
            }
        }
        assert!(seen.len() <= 15, "BigBooHit must stay <= 15v, got {}", seen.len());
    }

    #[test]
    fn wiggler_stomp() {
        let mut w = obj("bhvWigglerHead", 1, [0.0; 3]);
        w.health = 4;
        w.action = 1;
        assert!(k("WigglerStomp", "{}", &at([0.0; 3], vec![obj("bhvWigglerHead", 1, [0.0; 3])])).is_empty()); // hp 0
        // Silent outside max_dist (1400u default).
        assert!(k("WigglerStomp", "{}", &at([0.0, 0.0, 2000.0], vec![w.clone()])).is_empty());
        let low = k("WigglerStomp", "{}", &at([0.0, 0.0, 300.0], vec![w.clone()]));
        let high = k("WigglerStomp", "{}", &at([0.0, 250.0, 300.0], vec![w.clone()]));
        assert_eq!(low[3], (3, 0));
        assert_eq!(high[3], (3, 1));
        w.action = WIGGLER_JUMPED_ON;
        assert_eq!(k("WigglerStomp", "{}", &at([0.0, 0.0, 300.0], vec![w.clone()]))[1], (1, 1));

        // Exhaustive sweep across hp, action, distance, and dy MUST stay <= 13v (never 317v!).
        let mut distinct = std::collections::HashSet::new();
        for hp in 1..=4 {
            for act in [1, WIGGLER_JUMPED_ON, WIGGLER_SHRINK] {
                for z in (0..=2000).step_by(100) {
                    for y in (-200..=500).step_by(50) {
                        let mut wo = w.clone();
                        wo.health = hp;
                        wo.action = act;
                        let key = k("WigglerStomp", "{}", &at([0.0, y as f32, z as f32], vec![wo]));
                        if !key.is_empty() {
                            distinct.insert(key);
                        }
                    }
                }
            }
        }
        assert!(distinct.len() <= 13, "WigglerStomp must emit <= 13 distinct values, got {}", distinct.len());
        w.action = WIGGLER_SHRINK;
        w.health = 1;
        assert_eq!(k("WigglerStomp", "{}", &at([0.0; 3], vec![w])), vec![(0, 1), (1, 2)]);
    }

    #[test]
    fn eyerok_hand_and_wake() {
        let mut h = obj("bhvEyerokHand", 1, [0.0; 3]);
        h.health = 4;
        h.action = 1;
        let closed = k("EyerokPunchEye", "{}", &at([0.0, 0.0, 200.0], vec![h.clone()]));
        assert_eq!(closed, vec![(0, 4), (1, 0)]);
        // Two full hands sum to total_hp = 8; killing one hand drops total_hp so moving to Hand 2 doesn't collide!
        let mut h2 = obj("bhvEyerokHand", 2, [400.0, 0.0, 0.0]);
        h2.health = 4;
        h2.action = 1;
        assert_eq!(k("EyerokPunchEye", "{}", &at([0.0, 0.0, 200.0], vec![h.clone(), h2.clone()]))[0], (0, 8));
        let mut h2_dying = h2.clone();
        h2_dying.action = EYEROK_HAND_DIE;
        assert_eq!(k("EyerokPunchEye", "{}", &at([0.0, 0.0, 200.0], vec![h.clone(), h2_dying]))[0], (0, 5));
        h.action = EYEROK_HAND_SHOW_EYE;
        assert_eq!(k("EyerokPunchEye", "{}", &at([0.0, 0.0, 200.0], vec![h.clone()])), vec![(0, 4), (1, 1), (2, 1)]);
        assert_eq!(k("EyerokPunchEye", "{}", &at([0.0, 0.0, -200.0], vec![h.clone()])), vec![(0, 4), (1, 1), (2, 0)]);
        h.action = EYEROK_HAND_DIE;
        assert_eq!(k("EyerokPunchEye", "{}", &at([0.0; 3], vec![h.clone()])), vec![(0, 0), (1, 2)]);
        // Star (8, 3) owned: silent.
        h.action = 1;
        let mut s = at([0.0; 3], vec![h]);
        s.course_stars[7] = 1 << 3;
        assert!(k("EyerokPunchEye", "{}", &s).is_empty());

        let mut boss = obj("bhvEyerokBoss", 2, [0.0; 3]);
        let asleep_near = k("EyerokWake", "{}", &at([0.0, 0.0, 400.0], vec![boss.clone()]));
        let asleep_far = k("EyerokWake", "{}", &at([0.0, 0.0, 900.0], vec![boss.clone()]));
        assert_eq!(asleep_near, vec![(0, 0), (1, 1)]);
        assert_ne!(asleep_near, asleep_far);
        boss.action = 1;
        let wake_a = k("EyerokWake", "{}", &at([0.0, 0.0, 400.0], vec![boss.clone()]));
        let wake_b = k("EyerokWake", "{}", &at([0.0, 0.0, 900.0], vec![boss.clone()]));
        assert_eq!(wake_a, vec![(0, 1), (1, -1)]);
        assert_eq!(wake_a, wake_b);
        boss.action = 3;
        assert_eq!(k("EyerokWake", "{}", &at([0.0, 0.0, 400.0], vec![boss])), vec![(0, 3), (1, -1)]);
    }

    #[test]
    fn bully_push() {
        let mut b = obj("bhvBigBully", 1, [0.0, 0.0, 0.0]);
        b.action = 1;
        let home = k("BigBullyPushOff", "{}", &at([0.0, 0.0, 300.0], vec![b.clone()]));
        assert_eq!(home[0], (0, 0));
        assert_eq!(home[1], (1, 0));
        b.pos = [0.0, 0.0, 700.0]; // pushed 700 from home (pos == home at spawn above)
        b.home = [0.0, 0.0, 0.0];
        let pushed = k("BigBullyPushOff", "{}", &at([0.0, 0.0, 300.0], vec![b.clone()]));
        assert_eq!(pushed[1], (1, 2));
        // Away from home is +z; Mario at z < pos.z - 50 is behind it, at z > is not.
        assert_eq!(pushed[3], (3, 1));
        assert_eq!(k("BigBullyPushOff", "{}", &at([0.0, 0.0, 1000.0], vec![b.clone()]))[3], (3, 0));
        b.action = BULLY_KNOCKBACK;
        assert_eq!(k("BigBullyPushOff", "{}", &at([0.0, 0.0, 300.0], vec![b.clone()]))[0], (0, 1));
        b.action = BULLY_LAVA_DEATH;
        assert_eq!(k("BigBullyPushOff", "{}", &at([0.0, 0.0, 300.0], vec![b.clone()])), vec![(0, 2)]);
        b.action = BULLY_INACTIVE;
        assert!(k("BigBullyPushOff", "{}", &at([0.0, 0.0, 300.0], vec![b])).is_empty());

        // Exhaustive sweep strictly <= 14v!
        let mut seen = std::collections::BTreeSet::new();
        for act in [1, BULLY_KNOCKBACK, BULLY_LAVA_DEATH] {
            for &pz in &[0.0f32, 350.0, 700.0, 1200.0] {
                for &mz in &[-200.0f32, 300.0, 900.0, 1600.0] {
                    let mut bo = obj("bhvBigBully", 1, [0.0, 0.0, pz]);
                    bo.home = [0.0; 3];
                    bo.action = act;
                    let ky = k("BigBullyPushOff", "{}", &at([0.0, 0.0, mz], vec![bo]));
                    if !ky.is_empty() {
                        seen.insert(ky);
                    }
                }
            }
        }
        assert!(seen.len() <= 14, "BigBullyPushOff must stay <= 14v, got {}", seen.len());
    }

    fn bowser_state(pos: [f32; 3], objects: Vec<Obj>, level: u16, keys: u8) -> St {
        with_objects(st(pos, 0.0, level, 1, keys), objects)
    }

    #[test]
    fn bowser_gate_and_grab() {
        let mut b = obj("bhvBowser", 1, [0.0; 3]);
        b.health = 1;
        // Not a Bowser level: silent. Key already had: silent. Dead: silent.
        assert!(k("BowserGrabTail", "{}", &bowser_state([0.0; 3], vec![b.clone()], 9, 0)).is_empty());
        assert!(k("BowserGrabTail", "{}", &bowser_state([0.0; 3], vec![b.clone()], 30, 1)).is_empty());
        // Bowser 2 (LEVEL_BOWSER_2=33): 1-key route skipping Key 1 has keys=1 when Key 2 is collected.
        let mut b2_1key = bowser_state([0.0; 3], vec![b.clone()], 33, 1);
        assert!(!k("BowserGrabTail", "{}", &b2_1key).is_empty(), "Key 1 only must not silence Bowser 2");
        b2_1key.save_flags |= obrrt_core::layout::SAVE_FLAG_HAVE_KEY_2;
        assert!(k("BowserGrabTail", "{}", &b2_1key).is_empty(), "SAVE_FLAG_HAVE_KEY_2 must silence Bowser 2 even with keys=1");
        assert!(!k("BowserGrabTail", "{}", &bowser_state([0.0; 3], vec![b.clone()], 34, 3)).is_empty());
        b.action = BOWSER_DEAD;
        assert!(k("BowserGrabTail", "{}", &bowser_state([0.0; 3], vec![b.clone()], 34, 0)).is_empty());
        b.action = 0;
        // No tail anchor: the tail is 300 behind him (-z). Mario there, behind, facing him (yaw 0).
        let at_tail = k("BowserGrabTail", "{}", &bowser_state([0.0, 0.0, -300.0], vec![b.clone()], 30, 0));
        assert_eq!(at_tail, vec![(0, 1), (1, 0), (2, 1), (3, 0), (4, 1)]);
        // In front of him: not behind, farther from the tail.
        let front = k("BowserGrabTail", "{}", &bowser_state([0.0, 0.0, 500.0], vec![b.clone()], 30, 0));
        assert_eq!(front[2], (2, 0));
        assert!(front[3].1 > 0);
        // Holding him is another cell and drops the facing.
        let mut held = bowser_state([0.0, 0.0, -300.0], vec![b], 30, 0);
        held.action = ACT_HOLDING_BOWSER;
        let h = k("BowserGrabTail", "{}", &held);
        assert_eq!((h[1], h[4]), ((1, 1), (4, -1)));
    }

    #[test]
    fn bowser_throw() {
        let mut b = obj("bhvBowser", 1, [0.0; 3]);
        b.health = 3;
        let bomb = obj("bhvBowserBomb", 2, [0.0, 0.0, 1500.0]);
        let free = k("BowserThrowAtBomb", "{}", &bowser_state([0.0, 0.0, -300.0], vec![b.clone(), bomb.clone()], 34, 0));
        assert_eq!(free[1], (1, 0));
        assert_eq!(free[5], (5, 0));
        // Holding: spin bucketed, aim true when facing the bomb (yaw 0 = +z).
        let mut s = bowser_state([0.0; 3], vec![b.clone(), bomb.clone()], 34, 0);
        s.action = ACT_HOLDING_BOWSER;
        s.angle_vel[1] = 0x1000;
        let a = k("BowserThrowAtBomb", "{}", &s);
        assert_eq!((a[1], a[2], a[3]), ((1, 1), (2, 4), (3, 1)));
        s.angle_vel[1] = 0x500;
        assert_eq!(k("BowserThrowAtBomb", "{}", &s)[2], (2, 1));
        s.yaw = 0x4000;
        assert_eq!(k("BowserThrowAtBomb", "{}", &s)[3], (3, 0));
        // Thrown: distance of Bowser to the bomb.
        b.action = BOWSER_THROWN;
        b.pos = [0.0, 0.0, 700.0];
        let thrown = k("BowserThrowAtBomb", "{}", &bowser_state([0.0, 0.0, -300.0], vec![b.clone(), bomb.clone()], 34, 0));
        assert_eq!((thrown[1], thrown[4]), ((1, 2), (4, 1)));
        b.pos = [0.0, 0.0, 1400.0];
        let closer = k("BowserThrowAtBomb", "{}", &bowser_state([0.0, 0.0, -300.0], vec![b, bomb], 34, 0));
        assert_eq!(closer[4], (4, 0));
    }

    #[test]
    fn build_knows_its_kinds() {
        assert!(build("BossHit", &serde_json::json!({})).is_some());
        assert!(build("Nope", &serde_json::json!({})).is_none());
        assert!(build("BigBooHit", &serde_json::json!({"bhv": "bhvBalconyBigBoo"})).unwrap().is_ok());
    }
}
