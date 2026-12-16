//! Per-level missions that aren't one object: for each course's 6 stars plus
//! the 100-coin star, what the star needs that the other categories miss,
//! plus the castle's secret stages.
//!
//! - `Mission::ReachStar` / `Mission::ReachBox`: get to a star (or the ! box
//!   holding it) whose spot is fixed in the level data ([`table::SPOTS`]),
//!   in the right area and act, from anywhere in the level. `Star::Collect`
//!   only exists within 5000 units of `b`; this one gives far stars a route.
//! - `Mission::ReachRedCoinStar`: to the red-coin marker once all 8 red coins
//!   are in (the star appears there); `Mission::ReachHiddenStar`: to the
//!   hidden star once no secret (`bhvHiddenStarTrigger`) is left.
//! - `RedCoins::CollectNext` / `Secrets::FindNext`: one more red coin /
//!   secret in the marker's area (off by default, see [`OFFER_COUNTERS`]).
//! - `Coins::Milestone` / `Coins::Reach100`: the course's coin count up to the
//!   next multiple of 10; at 100 the 100-coin star spawns next to Mario
//!   (src/game/interaction.c, `interact_coin`: main courses only, star 6).
//! - `Mission::PssUnder21`: the Princess's Secret Slide from above the timer
//!   start to the timer end in under 630 frames (`pss_end_slide`,
//!   src/game/interaction.c: star 1 spawns if the timer < 630).
//! - `Mission::ReachLoadedStar`: any star object loaded in `b` but too far for
//!   `Star::Collect` (event stars after a boss, race, NPC, ...), unless the
//!   table already has that star.
//!
//! NEEDS: the castle's secret stars (Toads, MIPS) aren't in `St::course_stars`
//! (they live in the save file's flags), so they can't be told apart as
//! collected; the NPC agents' objectives and `Star::Collect` cover them.

use std::sync::Arc;

use obrrt_core::layout::*;
use obrrt_core::{Eta, Mem, Obj, Objective, St, course_of_level, dist, frames_for};

mod table;
pub mod twostar;

/// v104: the `(level, area, kind)` of course `course`'s star `index` (0-5) in
/// the level table ([`table::SPOTS`]); `None` for stars without a fixed spot
/// (100-coin star, NPC / boss / race stars).
pub fn star_spot_zone(course: i16, index: u8) -> Option<(u16, u8, SpotKind)> {
    table::SPOTS
        .iter()
        .find(|p| p.course == course && p.index == index)
        .map(|p| (p.level as u16, p.area, p.kind))
}

/// What has to happen before a [`Spot`]'s star is there.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum SpotKind {
    /// A placed `bhvStar`: always there.
    Star,
    /// An ! box holding the star: always there; hitting it is another
    /// objective's job once Mario is close.
    Box,
    /// Appears at the red-coin marker once `red_coins` reaches 8.
    RedCoinStar,
    /// Appears once every `bhvHiddenStarTrigger` in the area is touched.
    HiddenStar,
}

/// A star whose spot is fixed in the level data.
#[derive(Debug, Clone, Copy)]
pub struct Spot {
    pub course: i16,
    /// 0-5 (acts), as in the star's behaviour param byte 0.
    pub index: u8,
    pub level: u32,
    pub area: u8,
    /// Bit `n - 1` = act `n`.
    pub acts: u8,
    pub pos: [f32; 3],
    pub kind: SpotKind,
    pub name: &'static str,
}

impl Spot {
    fn zone(&self) -> (u16, u8) {
        (self.level as u16, self.area)
    }

    fn act_ok(&self, s: &St) -> bool {
        self.acts == 0x3f || (1..=6).contains(&s.act) && self.acts & (1 << (s.act - 1)) != 0
    }
}

fn count_bhv(s: &St, name: &str) -> usize {
    s.objects().iter().filter(|o| o.bhv_name() == name).count()
}

/// The nearest loaded object matching `f`.
fn nearest<'a>(s: &'a St, f: impl Fn(&Obj) -> bool) -> Option<&'a Obj> {
    s.objects().iter().filter(|o| f(o)).min_by(|a, b| s.dist(a.pos).total_cmp(&s.dist(b.pos)))
}

// ---------------------------------------------------------------------------
// Reaching a star's spot.

/// ETA to reach `pos` (within `r`) in `zone`, or to have `star`: v1's
/// success (the spot, or this star only, not any star collected on the
/// way) is `Done`; out of the zone without the star, `Lost`.
fn reach_eta(s: &St, zone: (u16, u8), pos: [f32; 3], r: f32, star: (i16, u8)) -> Eta {
    // SSL / SL (OBRRT_GEO=1): the walkable distance (walk.rs); Done and the
    // reach radius stay straight-line (the spot is in the air, a star's
    // hitbox).
    if s.has_star(star.0, star.1) {
        return Eta::Done;
    }
    if s.zone() != zone {
        return Eta::Lost;
    }
    let d = s.dist(pos);
    if d <= r { Eta::Done } else { Eta::Frames(frames_for(crate::walk::dist(s, pos).max(d))) }
}

/// How close counts as reaching a spot: a star's hitbox is 80 wide
/// (sCollectStarHitbox, spawn_star.inc.c); a box just needs Mario next to it.
fn reach_radius(kind: SpotKind) -> f32 {
    match kind {
        SpotKind::Box => 250.0,
        _ => 160.0,
    }
}

pub struct ReachSpot {
    spot: &'static Spot,
    underwater: bool,
}

/// JRB's "Blast to the Stone Pillar" star in JP (and SH): a bare `bhvStar`
/// (behParam 0x04000000) where US has an ! box holding it (levels/jrb/script.c
/// `#if defined(VERSION_JP) || defined(VERSION_SH)`). The table
/// ([`table::SPOTS`]) is generated from the US level data.
static JP_JRB_PILLAR: Spot =
    Spot { course: 3, index: 4, level: LEVEL_JRB, area: 1, acts: 0x3f, pos: [1540.0, 2160.0, 2130.0], kind: SpotKind::Star, name: "BLAST TO THE STONE PILLAR" };

/// The game versions a spot is right for: the US table's JRB pillar box is
/// US only, [`JP_JRB_PILLAR`] JP only, the rest every version.
fn spot_versions(spot: &Spot) -> &'static [obrrt_core::Version] {
    if std::ptr::eq(spot, &JP_JRB_PILLAR) {
        &[obrrt_core::Version::Jp]
    } else if spot.level == LEVEL_JRB && spot.course == 3 && spot.index == 4 && matches!(spot.kind, SpotKind::Box) {
        &[obrrt_core::Version::Us]
    } else {
        &[]
    }
}

/// True when `spot`'s actual star object is already loaded/spawned in `s` within
/// `Star::Collect`'s handoff range, so `Star::Collect` (which owns `done_frames()`,
/// cylinder-rim `best_touch_point()`, and `elevated_gp_overlay`) takes over cleanly
/// instead of being starved by `Mission::ReachRedCoinStar` / `ReachHiddenStar` / `ReachStar`.
fn spot_covered_by_star_collect(s: &St, spot: &Spot) -> bool {
    // v103: a `!` box's star is a spawned star once the box is broken; from
    // then on `Mission::ReachBox` pointed at the empty box spot (US `WDW:S1`
    // visit `21/0`) while `Star::Collect` owns the grab, so hand off like
    // `ReachStar` does. An unbroken box has no star object here: unchanged.
    let handoff_r = match spot.kind {
        SpotKind::RedCoinStar | SpotKind::HiddenStar => FAR,
        SpotKind::Star | SpotKind::Box => 1200.0,
    };
    if s.zone() != spot.zone() {
        return false;
    }
    s.objects().iter().any(|o| {
        (o.interact_type == INTERACT_STAR_OR_KEY || crate::star::spawned_star(o))
            && !o.bhv_name().contains("Key")
            && !crate::star::grand_star(o)
            && (o.beh_params >> 24) as u8 == spot.index
            && dist(o.pos, s.pos).min(dist(crate::star::rest_pos(o), s.pos)) <= handoff_r
    })
}

/// v104: the live star of a red-coin / hidden-star spot once it has spawned
/// (`bhvStarSpawnCoordinates` / `bhvSpawnedStar*` with the spot's index), at
/// its rest position. `None` for placed stars / boxes and before the spawn.
fn spawned_spot_star(s: &St, spot: &Spot) -> Option<[f32; 3]> {
    if !matches!(spot.kind, SpotKind::RedCoinStar | SpotKind::HiddenStar) || s.zone() != spot.zone() {
        return None;
    }
    s.objects()
        .iter()
        .filter(|o| {
            crate::star::spawned_star(o)
                && !crate::star::grand_star(o)
                && (o.beh_params >> 24) as u8 == spot.index
        })
        .map(crate::star::rest_pos)
        .min_by(|a, b| s.dist(*a).total_cmp(&s.dist(*b)))
}

/// v104: a star spot is reached when Mario is inside its hitbox's cylinder, not
/// a 3D ball: a floating star (SL `S5` at y=1200 over a ledge at y~1024, master
/// grab at (5059, 1024, -93), 207u 3D) was never `Done` at 160u 3D.
fn spot_reached(s: &St, pos: [f32; 3], r: f32) -> bool {
    let dy = pos[1] - s.pos[1];
    s.dist(pos) <= r || ((pos[0] - s.pos[0]).hypot(pos[2] - s.pos[2]) <= r && (-r..=250.0).contains(&dy))
}

impl ReachSpot {
    /// Whether the spot's star is (or, for boxes, can be made) there in `s`.
    fn ready(&self, s: &St) -> bool {
        match self.spot.kind {
            SpotKind::Star | SpotKind::Box => true,
            // v108: `gRedCoinsCollected >= 8` is not enough to know THIS red-coin
            // star is reachable: the counter is level-global and can read 8 from
            // another red-coin set / area while one of this star's coins is
            // still out (v107 JP SL: `Mission::ReachRedCoinStar` 105 tried / 0
            // met with red #8 uncollected). With objects, require the star to
            // have actually spawned; without them fall back to the counter.
            SpotKind::RedCoinStar => {
                s.red_coins >= 8 && (s.objects.is_none() || spawned_spot_star(s, self.spot).is_some())
            }
            // Decidable only with objects: no secrets left in the area.
            SpotKind::HiddenStar => s.objects.is_some() && count_bhv(s, "bhvHiddenStarTrigger") == 0,
        }
    }
}

impl Objective for ReachSpot {
    /// The table is the US level data; JRB's stone-pillar star differs by
    /// version ([`spot_versions`]).
    fn versions(&self) -> &[obrrt_core::Version] {
        spot_versions(self.spot)
    }
    /// Dense adds (`OBRRT_DENSE_EVERY=obj`): collecting and fighting: a state every 15 frames, none mid-arc.
    fn dense_keep(&self) -> obrrt_core::DenseKeep {
        obrrt_core::DenseKeep::Every { n: 15, air: false }
    }
    fn precision(&self) -> obrrt_core::Precision {
        obrrt_core::Precision::Precise
    }
    fn kind(&self) -> &'static str {
        match self.spot.kind {
            SpotKind::Star => "Mission::ReachStar",
            SpotKind::Box => "Mission::ReachBox",
            SpotKind::RedCoinStar => "Mission::ReachRedCoinStar",
            SpotKind::HiddenStar => "Mission::ReachHiddenStar",
        }
    }
    fn stay_in_lane_on_snap(&self, _red_coins: bool) -> bool {
        matches!(self.spot.kind, SpotKind::RedCoinStar | SpotKind::HiddenStar)
    }
    fn key(&self) -> String {
        format!("Mission {}-{} ({})", self.spot.course, self.spot.index, self.spot.name)
    }
    fn obj_weight(&self, _b: &St) -> f64 {
        match self.spot.kind {
            SpotKind::Star => 30.0,
            SpotKind::Box => 25.0,
            SpotKind::RedCoinStar | SpotKind::HiddenStar => 35.0,
        }
    }
    fn base_criteria(&self, s: &St) -> bool {
        let p = self.spot;
        s.zone() == p.zone()
            && p.act_ok(s)
            && !s.has_star(p.course, p.index)
            && s.dist(p.pos) > reach_radius(p.kind)
            && self.ready(s)
            && !crate::star::star_blocked(s, p.course, p.index)
            && !spot_covered_by_star_collect(s, p)
    }
    /// Frames to the spot; `Done` at the spot or with this star had (v1's
    /// success); out of the spot's zone without it: `Lost`.
    fn ga_budget(&self) -> Option<obrrt_core::GaBudget> {
        Some(obrrt_core::GaBudget { population: 20, generations: 5, horizon: 240 })
    }
    fn eta(&self, s: &St, _start: &St, _mem: &mut Mem) -> Eta {
        let p = self.spot;
        // v104 Fix 2: once a red-coin / hidden star has SPAWNED, this mission's
        // job is only to bring Mario into `Star::Collect`'s handoff range (it
        // yields there in `base_criteria`, `spot_covered_by_star_collect`).
        // Before v104 `Done` needed 160u (3D) of the floating star, which a 240f
        // rollout from 5,000-10,000u away never reaches: JP SL post-100c `0/34`,
        // `0/45`. Now `Done` at the handoff, ETA = frames to the handoff
        // (monotone in the walk distance), steering at the live star.
        if let Some(star) = spawned_spot_star(s, p) {
            if s.has_star(p.course, p.index) {
                return Eta::Done;
            }
            if s.zone() != p.zone() {
                return Eta::Lost;
            }
            let d = s.dist(star);
            if d <= FAR || spot_reached(s, star, reach_radius(p.kind)) {
                return Eta::Done;
            }
            let walk = crate::walk::dist(s, star).max(d);
            return Eta::Frames(frames_for(walk - FAR) + crate::extra::tech::swim::swim_turn_eta(s, star));
        }
        if s.zone() == p.zone() && !s.has_star(p.course, p.index) && spot_reached(s, p.pos, reach_radius(p.kind)) {
            return Eta::Done;
        }
        match reach_eta(s, p.zone(), p.pos, reach_radius(p.kind), (p.course, p.index)) {
            Eta::Frames(f) => Eta::Frames(f + crate::extra::tech::swim::swim_turn_eta(s, p.pos)),
            e => e,
        }
    }
    fn pad_overlay(&self) -> Option<obrrt_core::PadOverlay> {
        self.underwater.then(crate::extra::tech::swim::breaststroke_overlay)
    }
    fn success_value(&self) -> f64 {
        5.0
    }
    fn steer_target(&self, s: &St) -> Option<[f32; 3]> {
        Some(crate::walk::steer(s, spawned_spot_star(s, self.spot).unwrap_or(self.spot.pos)))
    }
    fn kinship(&self) -> u32 {
        10
    }
    fn exists_in(&self, s: &St) -> bool {
        s.level as u32 == self.spot.level && !s.has_star(self.spot.course, self.spot.index)
    }
    fn target_star(&self) -> Option<(i16, u8)> {
        Some((self.spot.course, self.spot.index))
    }
}

/// A star object loaded in `b` (an event star: boss, race, NPC, ...) too far
/// for `Star::Collect`. A spawned star flies to its home
/// (bhvStarSpawnCoordinates, `spawn_star` in spawn_star.inc.c), so aim there.
pub struct ReachLoadedStar {
    id: obrrt_core::ObjId,
    course: i16,
    index: u8,
    zone: (u16, u8),
    pos: [f32; 3],
}

/// `Star::Collect` is offered within this distance of `b`; beyond it, this.
const FAR: f32 = 4500.0;

impl ReachLoadedStar {
    fn here(&self, s: &St) -> bool {
        s.find(self.id).is_some()
    }
}

impl Objective for ReachLoadedStar {
    /// Dense adds (`OBRRT_DENSE_EVERY=obj`): collecting and fighting: a state every 15 frames, none mid-arc.
    fn dense_keep(&self) -> obrrt_core::DenseKeep {
        obrrt_core::DenseKeep::Every { n: 15, air: false }
    }
    fn precision(&self) -> obrrt_core::Precision {
        obrrt_core::Precision::Precise
    }
    fn kind(&self) -> &'static str {
        "Mission::ReachLoadedStar"
    }
    fn key(&self) -> String {
        format!("LoadedStar {}-{} {:?}", self.course, self.index, self.zone)
    }
    fn obj_weight(&self, _b: &St) -> f64 {
        30.0
    }
    fn base_criteria(&self, s: &St) -> bool {
        s.zone() == self.zone && !s.has_star(self.course, self.index) && self.here(s) && s.dist(self.pos) > 160.0
    }
    /// As `ReachSpot`: frames to the star's spot, `Done` within 160 or
    /// with this star had, `Lost` out of the zone.
    fn ga_budget(&self) -> Option<obrrt_core::GaBudget> {
        Some(obrrt_core::GaBudget { population: 20, generations: 5, horizon: 240 })
    }
    fn eta(&self, s: &St, _start: &St, _mem: &mut Mem) -> Eta {
        reach_eta(s, self.zone, self.pos, 160.0, (self.course, self.index))
    }
    fn success_value(&self) -> f64 {
        5.0
    }
    fn steer_target(&self, _s: &St) -> Option<[f32; 3]> {
        Some(self.pos)
    }
    fn kinship(&self) -> u32 {
        10
    }
    fn exists_in(&self, s: &St) -> bool {
        // Without objects, it can't be told; keep it.
        s.zone() == self.zone && !s.has_star(self.course, self.index) && (s.objects.is_none() || self.here(s))
    }
    fn target_star(&self) -> Option<(i16, u8)> {
        Some((self.course, self.index))
    }
}

// ---------------------------------------------------------------------------
// Counters: red coins, secrets, coins.

/// What a [`Counter`] counts.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
enum Count {
    /// `gRedCoinsCollected`, kept by the area's red-coin star marker
    /// (bhv_hidden_red_coin_star_loop / bhv_bowser_course_red_coin_star_loop):
    /// meaningful only in the marker's area.
    RedCoins,
    /// `bhvHiddenStarTrigger` objects left in the area (fewer = found).
    Secrets,
}

/// A `Counter` frame without objects (its target unseen): about a coin
/// [`FAR`] away at [`obrrt_core::PACE`].
const UNSEEN_TARGET_FRAMES: f64 = FAR as f64 / obrrt_core::PACE;

/// One more red coin / secret in the zone of `spot`.
pub struct Counter {
    spot: &'static Spot,
    count: Count,
}

impl Counter {
    fn target_bhv(&self) -> &'static str {
        match self.count {
            Count::RedCoins => "bhvRedCoin",
            Count::Secrets => "bhvHiddenStarTrigger",
        }
    }

    fn target(&self, s: &St) -> Option<[f32; 3]> {
        let bhv = self.target_bhv();
        nearest(s, |o| o.bhv_name() == bhv).map(|o| o.pos)
    }

    fn left(&self, s: &St) -> usize {
        count_bhv(s, self.target_bhv())
    }
}

impl Objective for Counter {
    /// Dense adds (`OBRRT_DENSE_EVERY=obj`): collecting and fighting: a state every 15 frames, none mid-arc.
    fn dense_keep(&self) -> obrrt_core::DenseKeep {
        obrrt_core::DenseKeep::Every { n: 15, air: false }
    }
    fn kind(&self) -> &'static str {
        match self.count {
            Count::RedCoins => "RedCoins::CollectNext",
            Count::Secrets => "Secrets::FindNext",
        }
    }
    fn key(&self) -> String {
        format!("{} {}-{} {:?}", self.kind(), self.spot.course, self.spot.index, self.spot.zone())
    }
    fn obj_weight(&self, _b: &St) -> f64 {
        6.0
    }
    fn base_criteria(&self, s: &St) -> bool {
        let p = self.spot;
        if s.zone() != p.zone() || s.has_star(p.course, p.index) {
            return false;
        }
        match self.count {
            Count::RedCoins => s.red_coins < 8 && (s.objects.is_none() || self.left(s) > 0),
            Count::Secrets => s.objects.is_some() && self.left(s) > 0,
        }
    }
    /// Frames to the nearest red coin / secret; `Done` once the count moved
    /// past the start's (v1's success); out of the zone, or (secrets) a
    /// start without objects, where v1 could never succeed: `Lost`.
    fn ga_budget(&self) -> Option<obrrt_core::GaBudget> {
        Some(obrrt_core::GaBudget { population: 16, generations: 5, horizon: 180 })
    }
    fn eta(&self, s: &St, start: &St, _mem: &mut Mem) -> Eta {
        if s.zone() != self.spot.zone() {
            return Eta::Lost;
        }
        match self.count {
            Count::RedCoins if s.red_coins > start.red_coins => return Eta::Done,
            Count::RedCoins => {}
            Count::Secrets => {
                if start.objects.is_none() {
                    return Eta::Lost;
                }
                if s.objects.is_some() && self.left(s) < self.left(start) {
                    return Eta::Done;
                }
            }
        }
        Eta::Frames(self.target(s).map_or(UNSEEN_TARGET_FRAMES, |t| frames_for(s.dist(t))))
    }
    fn success_value(&self) -> f64 {
        3.0
    }
    fn needs_objects(&self) -> bool {
        true
    }
    fn steer_target(&self, s: &St) -> Option<[f32; 3]> {
        self.target(s)
    }
    fn exists_in(&self, s: &St) -> bool {
        s.level as u32 == self.spot.level && !s.has_star(self.spot.course, self.spot.index)
    }
    fn target_star(&self) -> Option<(i16, u8)> {
        Some((self.spot.course, self.spot.index))
    }
}

/// `Coins::Milestone` / `Coins::Reach100`: the coin count of a main course up
/// to `target` (a multiple of 10, at most 100) while its 100-coin star is
/// missing.
pub struct Coins {
    level: u16,
    course: i16,
    target: i16,
}

/// A start may be at most this many coins short of the target.
const COIN_SPAN: i16 = 15;
/// v93: `Coins::Reach100` starts at most this many coins short of 100. Its GA
/// horizon (240f) holds ~6 coins at [`FRAMES_PER_COIN`]; from 85..93 coins it
/// went `25 tried / 0 met` in `Course_SL` and starved `Coin::Collect` /
/// `Moneybag::DupeOscillate`, which own the long middle of a 100c tour.
const REACH100_SPAN: i16 = 6;

fn coin_span(target: i16) -> i16 {
    if target >= 100 { REACH100_SPAN } else { COIN_SPAN }
}

/// Frames per coin still to get after the nearest one: a course's coins
/// mostly come in lines, rings and enemy drops a few hundred units apart,
/// with longer walks between groups; ~1200 units (40 frames at PACE) on
/// average. It must exceed the walk to the next coin for the ETA to drop at
/// each coin (the nearest coin's distance jumps up when one is taken).
pub(crate) const FRAMES_PER_COIN: f64 = 40.0;

/// v108: the GA horizon of [`Coins`] (`ga_budget`, 240f). `Coins::Reach100`
/// is only worth offering when the coins still needed fit it.
const COINS_GA_HORIZON: f64 = 240.0;

/// ETA for `coins` to reach `target`: the walk to the nearest coin (one
/// coin's [`FRAMES_PER_COIN`] when none is seen), then `FRAMES_PER_COIN`
/// for each coin after it; `Done` at the target.
pub(crate) fn coins_eta(coins: i16, target: i16, nearest: Option<f32>) -> Eta {
    let left = target - coins;
    if left <= 0 {
        return Eta::Done;
    }
    let first = nearest.map_or(FRAMES_PER_COIN, frames_for);
    Eta::Frames(first + (left - 1) as f64 * FRAMES_PER_COIN)
}

fn nearest_coin(s: &St) -> Option<[f32; 3]> {
    if twostar::on() {
        return twostar::coin_target(s, None);
    }
    nearest(s, |o| o.interact_type == INTERACT_COIN).map(|o| o.pos)
}

impl Coins {
    /// v108: the coins still needed must fit the GA horizon, mirroring
    /// [`coins_eta`]. v107 `SL:100c` reported `Coins::Reach100` `25 tried / 0
    /// met`: it was offered at 94..99 coins with the remaining coins thousands
    /// of units away, so no 240f rollout could ever finish it and it starved
    /// directives that could. With no coin object in view the old behaviour is
    /// kept (coins may still spawn).
    fn within_horizon(&self, s: &St) -> bool {
        if self.target < 100 {
            return true;
        }
        let left = self.target - s.coins;
        let Some(c) = nearest_coin(s) else { return true };
        frames_for(s.dist(c)) + (left - 1) as f64 * FRAMES_PER_COIN <= COINS_GA_HORIZON
    }
}

impl Objective for Coins {
    /// Dense adds (`OBRRT_DENSE_EVERY=obj`): collecting and fighting: a state every 15 frames, none mid-arc.
    fn dense_keep(&self) -> obrrt_core::DenseKeep {
        obrrt_core::DenseKeep::Every { n: 15, air: false }
    }
    fn kind(&self) -> &'static str {
        if self.target >= 100 { "Coins::Reach100" } else { "Coins::Milestone" }
    }
    fn key(&self) -> String {
        format!("Coins {} -> {}", self.course, self.target)
    }
    fn obj_weight(&self, _b: &St) -> f64 {
        if let Some(w) = twostar::milestone_weight(self.target) {
            return w;
        }
        if self.target >= 100 { 10.0 } else { 2.0 + self.target as f64 / 20.0 }
    }
    fn base_criteria(&self, s: &St) -> bool {
        s.level == self.level
            && s.coins < self.target
            && s.coins >= self.target - coin_span(self.target)
            && !s.has_star(self.course, 6)
            && self.within_horizon(s)
    }
    /// [`coins_eta`] to `target`; `Done` at it in the level (v1's
    /// success); the level left (the count resets): `Lost`.
    fn ga_budget(&self) -> Option<obrrt_core::GaBudget> {
        Some(obrrt_core::GaBudget { population: 16, generations: 5, horizon: 240 })
    }
    fn eta(&self, s: &St, _start: &St, _mem: &mut Mem) -> Eta {
        if s.level != self.level {
            return Eta::Lost;
        }
        if twostar::on() {
            return twostar::coins_plan_eta(s, self.target);
        }
        coins_eta(s.coins, self.target, nearest_coin(s).map(|c| s.dist(c)))
    }
    fn success_value(&self) -> f64 {
        if self.target >= 100 { 10.0 } else { 1.0 }
    }
    fn needs_objects(&self) -> bool {
        true
    }
    fn steer_target(&self, s: &St) -> Option<[f32; 3]> {
        nearest_coin(s)
    }
    fn exists_in(&self, s: &St) -> bool {
        s.level == self.level && !s.has_star(self.course, 6)
    }
}

// ---------------------------------------------------------------------------
// THI: Five Itty Bitty Secrets.

/// `Secrets::Tour`: THI's tiny island (area 2) holds the five
/// `bhvHiddenStarTrigger` of "Five Itty Bitty Secrets" (star 4, bit 3 of the
/// save flags; levels/thi/areas/2/macro.inc.c: the lake shore (1980, -880,
/// 2100) and (-1330, -900, 1945), the mountainside (140, -153, 360) and
/// (-1392, 92, -633), and the summit pool (0, 1150, -450) under the mountain
/// top plug, bhvThiTinyIslandTop, thi_top.inc.c). The fifth makes
/// `bhvHiddenStar` spawn the star at (0, -700, -4500) (hidden_star.inc.c).
/// (Not "Make Wiggler Squirm": that is star 6, a `bhvWigglerHead` in area 3
/// that gives its star after 3 stomps, wiggler.inc.c; the run has it.)
///
/// One `SecretTrigger::Touch` per secret rates each by the straight line,
/// and every secret was reached by some branch of t1's step 654 tree (nodes
/// within 6-66 units of each of the five), but no branch held more than two:
/// nothing made a state that had touched some better than one that had not.
/// This one is the whole round: the ETA is the walk to the nearest secret
/// left, then on to the next nearest (greedy, walking distances with
/// `OBRRT_GEO=1`, which the campaign sets in THI), then to the star's spot;
/// it drops at every touch by the secret's leg. `Done` once the count of
/// triggers left is below the start's (v1's success), so the chain goes on
/// from each touched state; `Lost` when the start has none left (the star is
/// `Mission::ReachHiddenStar`'s) or out of the zone.
pub struct SecretTour {
    spot: &'static Spot,
}

impl SecretTour {
    pub fn new(b: &St) -> Option<SecretTour> {
        let spot = table::SPOTS
            .iter()
            // Any course's five-secrets star (THI's first; from 2026-11-14 also WDW's "Secrets in the Shallows &
            // Sky" and SSL's "Pyramid Puzzle", where t1's step 702 touched secrets one at a time, 97 of 250).
            .find(|p| p.kind == SpotKind::HiddenStar && b.zone() == p.zone() && !b.has_star(p.course, p.index))?;
        (b.objects.is_some() && count_bhv(b, "bhvHiddenStarTrigger") > 0).then_some(SecretTour { spot })
    }

    fn left(s: &St) -> Vec<[f32; 3]> {
        s.objects().iter().filter(|o| o.bhv_name() == "bhvHiddenStarTrigger").map(|o| o.pos).collect()
    }

    /// Walking distance where the mesh knows both points, else straight.
    fn leg(&self, a: [f32; 3], b: [f32; 3]) -> f32 {
        obrrt_core::geo::path_dist(self.spot.zone(), a, b).unwrap_or_else(|| dist(a, b))
    }

    /// [`Self::leg`] from a state's point of view: WDW with its water up (diamonds take it to 2560 + waves) is
    /// swum, not walked: the mesh of floors then sees Mario at the surface over no floor and every leg comes
    /// back as "unreachable" (+20000; v2 test: tours of 82000 units, 10 k a leg, no gradient at all).
    fn leg_in(&self, s: &St, a: [f32; 3], b: [f32; 3]) -> f32 {
        // SSL's pyramid: the three slab secrets are reached from above (see `pyramid`).
        if s.zone() == super::pyramid::ZONE && super::pyramid::is_slab_trigger(b) {
            return super::pyramid::to_slab(s, a, b);
        }
        if s.level as u32 == LEVEL_WDW && s.water_level > 300 { dist(a, b) } else { self.leg(a, b) }
    }

    /// Frames of the greedy round from `s` over `left` to the star's spot. WDW's airborne secret (see
    /// [`wet_need`](super::rides::water::wet_need)) comes last, after the diamond that raises the water to it.
    fn tour(&self, s: &St, mut left: Vec<[f32; 3]>) -> f64 {
        let mut at = s.pos;
        let mut d = 0.0;
        let mut extra = 0.0;
        let need = super::rides::water::wet_need(s).filter(|&n| (s.water_level as i32) < n);
        let mut wet = Vec::new();
        if need.is_some() {
            let (w, dry): (Vec<_>, Vec<_>) = left.into_iter().partition(|t| t[1] > 600.0 && t[1] < 700.0 && t[0] < -3500.0);
            (wet, left) = (w, dry);
        }
        for pass in 0..2 {
            if pass == 1 {
                // The water first: to a diamond that takes the level to `need`, and the frames it needs.
                let Some(n) = need else { break };
                if let Some((o, _, f)) = super::rides::water::raise_plan(s, at, n, s.water_level as f32) {
                    if let Some(o) = o {
                        d += self.leg_in(s, at, o.pos);
                        at = o.pos;
                    }
                    extra += f;
                }
                left = std::mem::take(&mut wet);
            }
            while !left.is_empty() {
                let (i, l) = left
                    .iter()
                    .enumerate()
                    .map(|(i, &t)| (i, self.leg_in(s, at, t)))
                    .min_by(|a, b| a.1.total_cmp(&b.1))
                    .unwrap();
                d += l;
                at = left.swap_remove(i);
            }
        }
        frames_for(d + self.leg_in(s, at, self.spot.pos)) + extra
    }
}

impl Objective for SecretTour {
    /// Dense adds (`OBRRT_DENSE_EVERY=obj`): collecting and fighting: a state every 15 frames, none mid-arc.
    fn dense_keep(&self) -> obrrt_core::DenseKeep {
        obrrt_core::DenseKeep::Every { n: 15, air: false }
    }
    fn kind(&self) -> &'static str {
        "Secrets::Tour"
    }
    fn stay_in_lane_on_snap(&self, _red_coins: bool) -> bool {
        true
    }
    fn key(&self) -> String {
        format!("SecretTour {}-{}", self.spot.course, self.spot.index)
    }
    fn obj_weight(&self, _b: &St) -> f64 {
        30.0
    }
    fn base_criteria(&self, s: &St) -> bool {
        s.zone() == self.spot.zone() && !s.has_star(self.spot.course, self.spot.index) && s.objects.is_some() && count_bhv(s, "bhvHiddenStarTrigger") > 0
    }
    fn ga_budget(&self) -> Option<obrrt_core::GaBudget> {
        Some(obrrt_core::GaBudget { population: 16, generations: 5, horizon: 240 })
    }
    fn eta(&self, s: &St, start: &St, _mem: &mut Mem) -> Eta {
        let p = self.spot;
        if s.has_star(p.course, p.index) {
            return Eta::Done;
        }
        if s.zone() != p.zone() || start.objects.is_none() {
            return Eta::Lost;
        }
        let left_start = count_bhv(start, "bhvHiddenStarTrigger");
        if left_start == 0 {
            return Eta::Lost;
        }
        if s.objects.is_none() {
            return Eta::Frames(frames_for(s.dist(p.pos)) + left_start as f64 * UNSEEN_TARGET_FRAMES);
        }
        let left = Self::left(s);
        if left.len() < left_start {
            return Eta::Done;
        }
        Eta::Frames(self.tour(s, left))
    }
    fn success_value(&self) -> f64 {
        6.0
    }
    fn needs_objects(&self) -> bool {
        true
    }
    fn steer_target(&self, s: &St) -> Option<[f32; 3]> {
        nearest(s, |o| o.bhv_name() == "bhvHiddenStarTrigger").map(|o| o.pos)
    }
    fn kinship(&self) -> u32 {
        10
    }
    fn exists_in(&self, s: &St) -> bool {
        s.level as u32 == self.spot.level && !s.has_star(self.spot.course, self.spot.index)
    }
    fn target_star(&self) -> Option<(i16, u8)> {
        Some((self.spot.course, self.spot.index))
    }
}

// ---------------------------------------------------------------------------
// The Princess's Secret Slide under 21 seconds.

/// SURFACE_TIMER_START / SURFACE_TIMER_END quads, from
/// levels/pss/areas/1/collision.inc.c: the start spans x 2673..2872,
/// z -6143..-5119 at y ~6075 (Mario enters at x 5632, y 6751, levels/pss/
/// script.c); the end x -6869..-5845, z 3047..3251 at y ~-4500.
const PSS_START_X: f32 = 2872.0;
const PSS_END: ([f32; 2], [f32; 2], f32) = ([-6869.0, -5845.0], [3047.0, 3251.0], -4300.0);
/// `pss_end_slide`: the star needs a timer under 630 frames; frames since a
/// start before the timer starts bound it from above.
const PSS_FRAMES: u32 = 620;

/// Speed (units a frame) the ETA assumes down the slide: 21 s = 630 frames over the ~60000-unit
/// path (slides.rs; its corners are cut a little) needs about 95.
const PSS_SLIDE_SPEED: f32 = 90.0;

/// The fastest the slide can be gone down, per frame along the path (pss2: speeds up to 113 on
/// butt slides; generous for the path's corners).
const PSS_FASTEST: f32 = 140.0;

pub struct PssUnder21;

impl PssUnder21 {
    fn at_end(s: &St) -> bool {
        let (x, z, y) = PSS_END;
        s.level as u32 == LEVEL_PSS
            && (x[0] - 50.0..=x[1] + 50.0).contains(&s.pos[0])
            && (z[0] - 50.0..=z[1] + 50.0).contains(&s.pos[2])
            && s.pos[1] < y
    }
}

impl Objective for PssUnder21 {
    /// Dense adds (`OBRRT_DENSE_EVERY=obj`): collecting and fighting: a state every 15 frames, none mid-arc.
    fn dense_keep(&self) -> obrrt_core::DenseKeep {
        obrrt_core::DenseKeep::Every { n: 15, air: false }
    }
    fn precision(&self) -> obrrt_core::Precision {
        obrrt_core::Precision::Precise
    }
    fn kind(&self) -> &'static str {
        "Mission::PssUnder21"
    }
    fn key(&self) -> String {
        "PSS under 21 s".to_string()
    }
    fn obj_weight(&self, _b: &St) -> f64 {
        25.0
    }
    fn base_criteria(&self, s: &St) -> bool {
        // Before the timer start: on the entry ledge, east of the start quad.
        s.zone() == (LEVEL_PSS as u16, 1) && !s.has_star(19, 1) && s.pos[0] > PSS_START_X + 50.0 && s.pos[1] > 6000.0
    }
    fn ga_budget(&self) -> Option<obrrt_core::GaBudget> {
        // The slide itself takes most of the 21 s.
        Some(obrrt_core::GaBudget { population: 16, generations: 6, horizon: PSS_FRAMES as usize + 10 })
    }
    /// `Done` at the end quad within [`PSS_FRAMES`] of the start (v1's
    /// success; the deadline is from `start.frame`, so no `mem`); past the
    /// deadline or out of PSS: `Lost`; else the straight line to the end
    /// quad's centre in frames (the slide winds, so a lower bound).
    fn eta(&self, s: &St, start: &St, _mem: &mut Mem) -> Eta {
        let elapsed = s.frame.wrapping_sub(start.frame);
        if elapsed >= PSS_FRAMES || s.level as u32 != LEVEL_PSS {
            return Eta::Lost;
        }
        if Self::at_end(s) {
            return Eta::Done;
        }
        // The length left along the slide (slides.rs: the path derived from its floor triangles) at
        // the speed of a slide held downhill; the straight line ignored the winding (a fifth of it).
        // Straying counts twice: test pss1 (40 M) rated states that fell off the slide to the void floor
        // (y -7640, its nearest path point the end) as arrived.
        let pr = super::slides::pss().progress(s.pos);
        // Too slow to ever make it: pss2 (40 M) saw sustained slide speeds of up to 113, so with the
        // path's corners cut a little nothing is faster than PSS_FASTEST per frame.
        if pr.off < 1000.0 && elapsed as f32 + pr.remaining / PSS_FASTEST > PSS_FRAMES as f32 {
            return Eta::Lost;
        }
        Eta::Frames(((pr.remaining + 2.0 * pr.off) / PSS_SLIDE_SPEED) as f64)
    }
    fn success_value(&self) -> f64 {
        10.0
    }
    fn steer_target(&self, s: &St) -> Option<[f32; 3]> {
        // Down the slide: 600 units along its path (slides.rs).
        Some(super::slides::pss().ahead(s.pos, 600.0))
    }
    fn exists_in(&self, s: &St) -> bool {
        s.level as u32 == LEVEL_PSS && !s.has_star(19, 1)
    }
}

/// `Mission::CcmSlideFinish`: follow CCM's winding slide (`slides::ccm()`) down
/// to the exit room (`[-7881, -5836, -7000]`) and warp back out to area 1 so
/// `bhvCcmTouchedStarSpawn` spawns Star 1 ("Slip Slidin' Away").
const CCM_EXIT_DOOR: [f32; 3] = [-7881.0, -5836.0, -7000.0];

pub struct CcmSlideFinish;

impl Objective for CcmSlideFinish {
    fn dense_keep(&self) -> obrrt_core::DenseKeep {
        obrrt_core::DenseKeep::Every { n: 15, air: false }
    }
    fn kind(&self) -> &'static str {
        "Mission::CcmSlideFinish"
    }
    fn key(&self) -> String {
        "CCM slide finish".to_string()
    }
    fn obj_weight(&self, _b: &St) -> f64 {
        28.0
    }
    fn base_criteria(&self, s: &St) -> bool {
        s.zone() == (LEVEL_CCM as u16, 2) && !s.has_star(4, 0) && s.alive()
    }
    fn ga_budget(&self) -> Option<obrrt_core::GaBudget> {
        Some(obrrt_core::GaBudget { population: 16, generations: 5, horizon: 500 })
    }
    fn eta(&self, s: &St, _start: &St, _mem: &mut Mem) -> Eta {
        // Exiting via the bottom slide door returns to area 1 around y = -4600
        // and spawns Star 1 ("Slip Slidin' Away"); walking back out the top
        // entrance door puts Mario in area 1 near y = +2560 with no star!
        if s.has_star(4, 0) || (s.level as u32 == LEVEL_CCM && s.area == 1 && s.pos[1] < -2000.0 && s.alive()) {
            return Eta::Done;
        }
        if s.level as u32 != LEVEL_CCM || s.area != 2 || !s.alive() || s.pos[1] < -6500.0 {
            return Eta::Lost;
        }
        let pr = super::slides::ccm().progress(s.pos);
        if pr.remaining < 1200.0 && s.pos[1] < -5400.0 {
            return Eta::Frames(frames_for(s.dist(CCM_EXIT_DOOR)));
        }
        Eta::Frames(((pr.remaining + 2.0 * pr.off) / 90.0) as f64 + 35.0)
    }
    fn success_value(&self) -> f64 {
        10.0
    }
    fn steer_target(&self, s: &St) -> Option<[f32; 3]> {
        let pr = super::slides::ccm().progress(s.pos);
        if pr.remaining < 1200.0 && s.pos[1] < -5400.0 {
            Some(CCM_EXIT_DOOR)
        } else {
            Some(super::slides::ccm().ahead(s.pos, 600.0))
        }
    }
    fn exists_in(&self, s: &St) -> bool {
        s.level as u32 == LEVEL_CCM && !s.has_star(4, 0)
    }
}

/// `Mission::PssSlideFinish`: follow PSS's winding slide (`slides::pss()`) from
/// anywhere along the slide down to the bottom box (`[-6385, -4200, 5770]`).
const PSS_BOX_POS: [f32; 3] = [-6385.0, -4200.0, 5770.0];

pub struct PssSlideFinish;

impl Objective for PssSlideFinish {
    fn dense_keep(&self) -> obrrt_core::DenseKeep {
        obrrt_core::DenseKeep::Every { n: 15, air: false }
    }
    fn kind(&self) -> &'static str {
        "Mission::PssSlideFinish"
    }
    fn key(&self) -> String {
        "PSS slide finish".to_string()
    }
    fn obj_weight(&self, _b: &St) -> f64 {
        26.0
    }
    fn base_criteria(&self, s: &St) -> bool {
        s.zone() == (LEVEL_PSS as u16, 1) && !s.has_star(19, 0) && s.alive()
    }
    fn ga_budget(&self) -> Option<obrrt_core::GaBudget> {
        Some(obrrt_core::GaBudget { population: 16, generations: 5, horizon: 500 })
    }
    fn eta(&self, s: &St, _start: &St, _mem: &mut Mem) -> Eta {
        if s.has_star(19, 0) || (s.level as u32 == LEVEL_PSS && s.dist(PSS_BOX_POS) < 350.0) {
            return Eta::Done;
        }
        if s.level as u32 != LEVEL_PSS || !s.alive() || s.pos[1] < -5500.0 {
            return Eta::Lost;
        }
        let pr = super::slides::pss().progress(s.pos);
        if pr.remaining < 1000.0 && s.pos[1] < -4000.0 {
            return Eta::Frames(frames_for((s.dist(PSS_BOX_POS) - 300.0).max(0.0)));
        }
        Eta::Frames(((pr.remaining + 2.0 * pr.off) / PSS_SLIDE_SPEED) as f64 + 60.0)
    }
    fn success_value(&self) -> f64 {
        10.0
    }
    fn steer_target(&self, s: &St) -> Option<[f32; 3]> {
        let pr = super::slides::pss().progress(s.pos);
        if pr.remaining < 1000.0 && s.pos[1] < -4000.0 {
            Some(PSS_BOX_POS)
        } else {
            Some(super::slides::pss().ahead(s.pos, 600.0))
        }
    }
    fn exists_in(&self, s: &St) -> bool {
        s.level as u32 == LEVEL_PSS && !s.has_star(19, 0)
    }
}

/// `Mission::BowserCourse`: follow the 3D switchback platform centerline of
/// `BitDW`, `BitFS`, or `BitS` (`slides::bowser_path`) from start to the
/// Bowser arena warp pipe so Mario never jumps off a cliff toward a distant
/// straight-line pipe target.
pub struct BowserCourse {
    level: u32,
    dest_level: u32,
    pipe: [f32; 3],
}

impl BowserCourse {
    pub fn for_level(level: u32) -> Option<BowserCourse> {
        match level {
            LEVEL_BITDW => Some(BowserCourse { level, dest_level: LEVEL_BOWSER_1, pipe: [6816.0, 2860.0, -7.0] }),
            LEVEL_BITFS => Some(BowserCourse { level, dest_level: LEVEL_BOWSER_2, pipe: [6735.0, 3681.0, 99.0] }),
            LEVEL_BITS => Some(BowserCourse { level, dest_level: LEVEL_BOWSER_3, pipe: [351.0, 6652.0, -6030.0] }),
            _ => None,
        }
    }
    fn path(&self) -> &'static super::slides::SlidePath {
        super::slides::bowser_path(self.level).unwrap()
    }

    /// v99: BitS at `>= 119` stars without its red-coin star (`BITS:1`,
    /// course 18): entering the Bowser 3 pipe would skip the run's last star,
    /// so it is `Lost` in [`Objective::eta`], and the star itself is ~1,290f
    /// of red-coin route away (US: BitS arrival f126,207 -> star f127,494),
    /// far beyond the 300f GA horizon. The directive was offered from every such
    /// cell and could never be met (v93/v97 live: `26 tried / 0 met`). It now
    /// stays silent there; `RedCoin::Next` / `Mission::ReachRedCoinStar` own
    /// that phase, and the pipe leg after the star dance keeps the directive.
    pub fn red_star_first(&self, s: &St) -> bool {
        self.level == LEVEL_BITS && s.stars >= 119 && !s.has_star(18, 0)
    }
}

impl Objective for BowserCourse {
    fn dense_keep(&self) -> obrrt_core::DenseKeep {
        obrrt_core::DenseKeep::Every { n: 15, air: false }
    }
    fn kind(&self) -> &'static str {
        "Mission::BowserCourse"
    }
    fn stay_in_lane_on_snap(&self, red_coins: bool) -> bool {
        red_coins
    }
    fn key(&self) -> String {
        format!("BowserCourse L{}", self.level)
    }
    fn obj_weight(&self, _b: &St) -> f64 {
        42.0
    }
    fn base_criteria(&self, s: &St) -> bool {
        s.level as u32 == self.level && s.alive() && !self.red_star_first(s)
    }
    fn ga_budget(&self) -> Option<obrrt_core::GaBudget> {
        Some(obrrt_core::GaBudget { population: 16, generations: 5, horizon: 300 })
    }
    fn eta(&self, s: &St, _start: &St, _mem: &mut Mem) -> Eta {
        if s.level as u32 == self.dest_level {
            if self.level == LEVEL_BITS && s.stars >= 119 && !s.has_star(18, 0) {
                return Eta::Lost;
            }
            return Eta::Done;
        }
        if s.level as u32 != self.level || !s.alive() {
            return Eta::Lost;
        }
        let pr = self.path().progress(s.pos);
        let max_off = if self.level == LEVEL_BITS { 3800.0 } else { 2800.0 };
        if pr.off > max_off {
            return Eta::Lost;
        }
        if pr.remaining < 1000.0 {
            return Eta::Frames(frames_for(s.dist(self.pipe)));
        }
        Eta::Frames(((pr.remaining + 1.8 * pr.off) / 30.0) as f64 + 15.0)
    }
    fn success_value(&self) -> f64 {
        12.0
    }
    fn steer_target(&self, s: &St) -> Option<[f32; 3]> {
        let pr = self.path().progress(s.pos);
        if pr.remaining < 1000.0 {
            Some(self.pipe)
        } else {
            Some(self.path().ahead(s.pos, 750.0))
        }
    }
    fn exists_in(&self, s: &St) -> bool {
        s.level as u32 == self.level && !self.red_star_first(s)
    }
}

// ---------------------------------------------------------------------------

/// Whether to offer `RedCoins::CollectNext` / `Secrets::FindNext`. Off:
/// `extra/collectibles.rs` offers `RedCoin::Next` and `SecretTrigger::Touch`
/// for the same counters, and two copies would double their weight. Turn on
/// if those go away.
const OFFER_COUNTERS: bool = false;

/// Objectives `o` offers, seen from base state `b` (called for every
/// object within range of `b`; `b` is never a dialog or menu state).
pub fn generate(_b: &St, _o: &Obj, _out: &mut Vec<Arc<dyn Objective>>) {}

/// Objectives that come from the level rather than one object (called once
/// per `b`).
/// Whether a star spot of the table in (`level`, `area`) is one `s` hasn't
/// collected (so an area change to there is a goal, warps.rs).
pub fn area_has_missing_star(s: &St, level: u32, area: u8) -> bool {
    table::SPOTS.iter().any(|p| p.level == level && p.area == area && !s.has_star(p.course, p.index))
}

/// `Mission::DddSubBoard`: once the DDD Area 2 purple `!` switch is pressed
/// (spawning the temporary staircase of hidden blocks at `z = 2000`,
/// `x = 6475 -> 4875`, `y = 0 -> 600`), follow `slides::ddd_sub()` up the
/// blocks onto Bowser's Sub and collect Star 1 ("Board Bowser's Sub") at
/// `[3900, 850, -600]`.
pub struct DddSubBoard;

impl DddSubBoard {
    const STAR: [f32; 3] = [3900.0, 850.0, -600.0];

    fn switch_active(s: &St) -> bool {
        s.objects()
            .iter()
            .any(|o| o.bhv_name() == "bhvFloorSwitchHiddenObjects" && o.action != 0)
    }

    fn applies(s: &St) -> bool {
        s.level as u32 == obrrt_core::layout::LEVEL_DDD
            && s.area == 2
            && !s.has_star(9, 0)
            && s.controllable()
            && (Self::switch_active(s) || s.pos[1] >= 180.0)
    }
}

impl Objective for DddSubBoard {
    fn dense_keep(&self) -> obrrt_core::DenseKeep {
        obrrt_core::DenseKeep::Every { n: 8, air: false }
    }
    fn precision(&self) -> obrrt_core::Precision {
        obrrt_core::Precision::Precise
    }
    fn needs_objects(&self) -> bool {
        true
    }
    fn kind(&self) -> &'static str {
        "Mission::DddSubBoard"
    }
    fn key(&self) -> String {
        "Mission::DddSubBoard".into()
    }
    fn obj_weight(&self, b: &St) -> f64 {
        if Self::applies(b) { 45.0 } else { 0.0 }
    }
    fn base_criteria(&self, s: &St) -> bool {
        Self::applies(s)
    }
    fn ga_budget(&self) -> Option<obrrt_core::GaBudget> {
        Some(obrrt_core::GaBudget { population: 24, generations: 6, horizon: 260 })
    }
    fn eta(&self, s: &St, _start: &St, _mem: &mut Mem) -> Eta {
        if s.has_star(9, 0) || (s.level as u32 == obrrt_core::layout::LEVEL_DDD && s.area == 2 && s.dist(Self::STAR) < 140.0) {
            return Eta::Done;
        }
        if s.level as u32 != obrrt_core::layout::LEVEL_DDD || s.area != 2 || !s.alive() {
            return Eta::Lost;
        }
        // Fallen back into the water after starting on the blocks/sub -> Lost!
        if s.pos[1] < -120.0 {
            return Eta::Lost;
        }
        let pr = super::slides::ddd_sub().progress(s.pos);
        Eta::Frames(frames_for(pr.remaining + 1.8 * pr.off) + ((850.0 - s.pos[1]).max(0.0) as f64) / 28.0)
    }
    fn steer_target(&self, s: &St) -> Option<[f32; 3]> {
        if s.hdist(Self::STAR) < 900.0 && s.pos[1] >= 550.0 {
            Some(Self::STAR)
        } else {
            Some(super::slides::ddd_sub().ahead(s.pos, 450.0))
        }
    }
    fn steer_button(&self, s: &St) -> u16 {
        let tgt = super::slides::ddd_sub().ahead(s.pos, 320.0);
        if tgt[1] > s.pos[1] + 40.0 {
            obrrt_core::buttons::A_BUTTON
        } else {
            0
        }
    }
    fn success_value(&self) -> f64 {
        15.0
    }
    fn kinship(&self) -> u32 {
        10
    }
    fn exists_in(&self, s: &St) -> bool {
        s.level as u32 == obrrt_core::layout::LEVEL_DDD && s.area == 2 && !s.has_star(9, 0)
    }
}

pub fn generate_level(b: &St, out: &mut Vec<Arc<dyn Objective>>) {
    let level = b.level as u32;
    let course = course_of_level(level);
    if course == 0 {
        return;
    }
    for spot in table::SPOTS.iter().chain([&JP_JRB_PILLAR]).filter(|p| p.level == level && !b.has_star(p.course, p.index)) {
        if spot.act_ok(b) && !spot_covered_by_star_collect(b, spot) {
            let underwater = crate::extra::tech::swim::is_swimming_unarmored(b);
            out.push(Arc::new(ReachSpot { spot, underwater }));
        }
        let count = match spot.kind {
            SpotKind::RedCoinStar => Some(Count::RedCoins),
            SpotKind::HiddenStar => Some(Count::Secrets),
            _ => None,
        };
        if let Some(count) = count.filter(|_| OFFER_COUNTERS && b.zone() == spot.zone()) {
            out.push(Arc::new(Counter { spot, count }));
        }
    }
    // The 100-coin star (main courses only, interact_coin).
    if (1..=15).contains(&course) && !b.has_star(course, 6) && b.coins < 100 {
        let target = ((b.coins / 10 + 1) * 10).min(100);
        out.push(Arc::new(Coins { level: b.level, course, target }));
        if target < 100 && b.coins >= 100 - REACH100_SPAN {
            out.push(Arc::new(Coins { level: b.level, course, target: 100 }));
        }
        // OBRRT_TWOSTAR: coins along the way, for two stars a visit.
        if let Some(r) = twostar::CoinRun::new(b) {
            out.push(Arc::new(r));
        }
        // OBRRT_TWOSTAR, wing cap on: a coin ring in the air.
        if let Some(r) = twostar::WingRing::new(b) {
            out.push(Arc::new(r));
        }
        // OBRRT_TWOSTAR, wing cap on and not flying: into flight (a triple jump, a cannon shot).
        if let Some(f) = twostar::FlyStart::new(b) {
            out.push(Arc::new(f));
        }
    }
    if let Some(t) = SecretTour::new(b) {
        out.push(Arc::new(t));
    }
    if level == LEVEL_PSS && !b.has_star(19, 1) {
        out.push(Arc::new(PssUnder21));
    }
    if level == LEVEL_PSS && !b.has_star(19, 0) {
        out.push(Arc::new(PssSlideFinish));
    }
    if level == LEVEL_CCM && b.area == 2 && !b.has_star(4, 0) {
        out.push(Arc::new(CcmSlideFinish));
    }
    if let Some(bc) = BowserCourse::for_level(level)
        && !bc.red_star_first(b)
    {
        out.push(Arc::new(bc));
    }
    if DddSubBoard::applies(b) {
        out.push(Arc::new(DddSubBoard));
    }
    // Loaded stars too far for Star::Collect and not in the table.
    for o in b.objects() {
        if o.interact_type != INTERACT_STAR_OR_KEY || o.bhv_name().contains("Key") {
            continue;
        }
        let index = (o.beh_params >> 24) as u8;
        if index > 6 || b.has_star(course, index) {
            continue;
        }
        let pos = if o.bhv_name() == "bhvStarSpawnCoordinates" { o.home } else { o.pos };
        if dist(b.pos, pos) <= FAR || table::SPOTS.iter().any(|p| p.course == course && p.index == index) {
            continue;
        }
        out.push(Arc::new(ReachLoadedStar { id: o.id, course, index, zone: b.zone(), pos }));
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::extra::tech::testkit::{ACT_WALKING, st};
    use obrrt_core::fold;

    /// v93: `Coins::Reach100` only starts within [`REACH100_SPAN`] coins of 100
    /// (reachable inside its 240f horizon); milestones keep [`COIN_SPAN`].
    #[test]
    fn reach100_only_starts_within_its_horizon() {
        let r100 = Coins { level: LEVEL_SL as u16, course: 10, target: 100 };
        let mile = Coins { level: LEVEL_SL as u16, course: 10, target: 90 };
        let at = |coins: i16| {
            let mut s = st(LEVEL_SL, 1, [0.0; 3], ACT_WALKING);
            s.coins = coins;
            s
        };
        assert_eq!(r100.kind(), "Coins::Reach100");
        assert!(!r100.base_criteria(&at(85)), "85c: 15 coins in 240f never met");
        assert!(!r100.base_criteria(&at(93)));
        assert!(r100.base_criteria(&at(94)));
        assert!(r100.base_criteria(&at(99)));
        assert!(!r100.base_criteria(&at(100)));
        assert!(mile.base_criteria(&at(75)), "milestones keep the 15-coin span");
        let mut got = at(97);
        got.course_stars[9] = 0x40;
        assert!(!r100.base_criteria(&got), "silent once SL:100c is owned");
    }

    /// v108: `Coins::Reach100` is silent when the nearest coin is beyond what
    /// its 240f GA horizon can walk, and stays offered with a near one.
    #[test]
    fn reach100_only_starts_when_the_last_coins_are_in_horizon() {
        use crate::extra::tech::testkit::{obj, with};

        let coin = |x: f32| {
            let mut c = obj("bhvYellowCoin", 1, [x, 0.0, 0.0], 0, 0);
            c.interact_type = INTERACT_COIN;
            c
        };
        let at = |coins: i16, objs: Vec<Obj>| {
            let mut s = st(LEVEL_SL, 1, [0.0; 3], ACT_WALKING);
            s.coins = coins;
            with(s, objs)
        };
        let r100 = Coins { level: LEVEL_SL as u16, course: 10, target: 100 };
        assert!(r100.base_criteria(&at(96, vec![coin(300.0)])), "a near coin fits the horizon");
        assert!(
            !r100.base_criteria(&at(96, vec![coin(9000.0)])),
            "a coin 9,000u away (300f) plus 4 more coins never fits 240f: 0-met spam"
        );
        // No coin in view keeps the old behaviour (coins may still spawn).
        assert!(r100.base_criteria(&at(96, vec![])));
    }

    /// v99: `Mission::BowserCourse` on BitS (`26 tried / 0 met` live) is silent
    /// at 119 stars until the BitS red-coin star is owned (entering the pipe
    /// first is `Lost`, the star is far past the 300f horizon); after the star
    /// it is offered and the Bowser 3 arrival is `Done`. BitDW / BitFS and
    /// sub-119-star BitS visits are unchanged.
    #[test]
    fn bowser_course_bits_waits_for_red_coin_star() {
        let bits = BowserCourse::for_level(LEVEL_BITS).unwrap();
        let at = |stars: i16, bits_star: bool| {
            let mut s = st(LEVEL_BITS, 1, [-7443.0, -2153.0, 3886.0], ACT_WALKING);
            s.stars = stars;
            if bits_star {
                s.course_stars[17] |= 1;
            }
            s
        };
        let pre = at(119, false);
        assert!(!bits.base_criteria(&pre), "119 stars, no BITS:1: never offered");
        assert!(!bits.exists_in(&pre));
        let mut out: Vec<Arc<dyn Objective>> = Vec::new();
        generate_level(&pre, &mut out);
        assert!(out.iter().all(|o| o.kind() != "Mission::BowserCourse"), "not generated before the star");
        // Entering Bowser 3 without the star stays Lost.
        let mut b3 = pre.clone();
        b3.level = LEVEL_BOWSER_3 as u16;
        assert_eq!(bits.eta(&b3, &pre, &mut Mem::default()), Eta::Lost);
        // After the star dance (120 stars, BITS:1 owned): offered, B3 arrival is Done.
        let post = at(120, true);
        assert!(bits.base_criteria(&post));
        let mut out: Vec<Arc<dyn Objective>> = Vec::new();
        generate_level(&post, &mut out);
        assert!(out.iter().any(|o| o.kind() == "Mission::BowserCourse"));
        let mut b3 = post.clone();
        b3.level = LEVEL_BOWSER_3 as u16;
        let traj = [post.clone(), b3];
        assert_eq!(fold(&bits, &traj).0, Some(1));
        // A 70-star route through BitS (red star skipped) keeps the directive.
        assert!(bits.base_criteria(&at(70, false)));
        // BitDW / BitFS are unaffected.
        for (lvl, b) in [(LEVEL_BITDW, LEVEL_BOWSER_1), (LEVEL_BITFS, LEVEL_BOWSER_2)] {
            let bc = BowserCourse::for_level(lvl).unwrap();
            let mut s = st(lvl, 1, [0.0; 3], ACT_WALKING);
            s.stars = 119;
            assert!(bc.base_criteria(&s));
            let mut d = s.clone();
            d.level = b as u16;
            assert_eq!(bc.eta(&d, &s, &mut Mem::default()), Eta::Done);
        }
    }

    #[test]
    fn pss_under_21_deadline() {
        let at = |frame: u32, p: [f32; 3]| {
            let mut s = st(LEVEL_PSS, 1, p, ACT_WALKING);
            s.frame = frame;
            s
        };
        let end = [-6357.0, -4500.0, 3149.0];
        let start = at(1000, [5632.0, 6751.0, -5600.0]);
        let traj = vec![start.clone(), at(1300, [0.0, 1000.0, 0.0]), at(1610, end)];
        let (met, etas) = fold(&PssUnder21, &traj);
        assert_eq!(met, Some(2), "{etas:?}");
        assert!(etas[1].frames() < etas[0].frames());
        // At the end 620 frames after the start: too late.
        let (met, etas) = fold(&PssUnder21, &[start, at(1620, end)]);
        assert_eq!(met, None);
        assert!(etas[1] == Eta::Lost);
    }

    #[test]
    fn reach_star_gated_off_when_star_bit_already_owned() {
        use crate::extra::tech::testkit::{obj, with};

        // CCM (level 5, course 4): mask 0x47 owns S1/S2/S3 + 100c (0x40), leaving S4(0x08)/S6(0x20).
        let mut s = st(LEVEL_CCM, 1, [0.0, 0.0, 0.0], ACT_WALKING);
        s.course_stars[3] = 0x47;
        // Add a far loaded 100c star (beh_params >> 24 == 6 -> bit 0x40, already owned!).
        let mut s100 = obj("bhvSpawnedStarNoLevelExit", 12, [6000.0, 0.0, 0.0], 0, 0);
        s100.interact_type = INTERACT_STAR_OR_KEY;
        s100.beh_params = 6u32 << 24;
        let s_with_100c = with(s.clone(), vec![s100]);

        let mut out = Vec::new();
        generate_level(&s_with_100c, &mut out);
        // 100c star (index 6 = 0x40) MUST NOT be emitted by ReachLoadedStar or ReachStar!
        assert!(
            !out.iter().any(|o| o.key().contains("4-6")),
            "already-owned 100c star bit 0x40 must never emit ReachStar/ReachLoadedStar: {:?}",
            out.iter().map(|o| (o.kind(), o.key())).collect::<Vec<_>>()
        );
        // S6 (index 5 = 0x20, WALL KICKS WILL WORK) is unowned -> emitted.
        assert!(
            out.iter().any(|o| o.kind() == "Mission::ReachStar" && o.key().contains("4-5")),
            "unowned CCM S6 should still emit Mission::ReachStar"
        );

        // Once bit 0x20 (index 5) is also set (mask = 0x67), Mission::ReachStar for 4-5 MUST be gated off!
        let mut s_owned = s_with_100c;
        s_owned.course_stars[3] = 0x67;
        let mut out2 = Vec::new();
        generate_level(&s_owned, &mut out2);
        assert!(
            !out2.iter().any(|o| o.kind() == "Mission::ReachStar" && o.key().contains("4-5")),
            "already-owned star bit 0x20 must gate off Mission::ReachStar"
        );
    }

    #[test]
    fn reach_red_coin_star_attaches_breaststroke_overlay_when_swimming_unarmored() {
        use crate::extra::tech::swim::ACT_BREASTSTROKE;
        use obrrt_core::layout::LEVEL_SA;

        let mut wet = st(LEVEL_SA, 1, [0.0, -500.0, 0.0], ACT_BREASTSTROKE);
        wet.water_level = 0;
        wet.red_coins = 8;
        let mut out = Vec::new();
        generate_level(&wet, &mut out);
        let rc_star = out
            .iter()
            .find(|o| o.kind() == "Mission::ReachRedCoinStar")
            .expect("SA must emit Mission::ReachRedCoinStar");
        assert!(rc_star.pad_overlay().is_some(), "Mission::ReachRedCoinStar must attach breaststroke overlay when swimming");

        let mut metal = wet.clone();
        metal.mario_flags = 0x0000_0004;
        let mut out_metal = Vec::new();
        generate_level(&metal, &mut out_metal);
        let rc_metal = out_metal
            .iter()
            .find(|o| o.kind() == "Mission::ReachRedCoinStar")
            .expect("SA metal must emit Mission::ReachRedCoinStar");
        assert!(rc_metal.pad_overlay().is_none(), "Metal Cap must NOT attach breaststroke overlay");
    }

    #[test]
    fn reach_red_coin_star_yields_to_star_collect_once_spawned_in_range() {
        use crate::extra::tech::testkit::{obj, with};

        // WMOTR (level 31, course 23, index 0): star rest pos = [-160, 1950, -470].
        let star_pos = [-160.0, 1950.0, -470.0];
        let mut spawned = obj("bhvStarSpawnCoordinates", 6, star_pos, 3, 0);
        spawned.home = star_pos;
        spawned.interact_type = INTERACT_STAR_OR_KEY;
        spawned.beh_params = 0;

        // 1. Inside Star::Collect + elevated_gp range (d = 900u <= 1200u):
        //    Mission::ReachRedCoinStar MUST yield so Star::Collect owns the grab + GP overlay!
        let mut near = st(LEVEL_WMOTR, 1, [-160.0, 1700.0, 430.0], ACT_WALKING);
        near.floor_y = 1669.0;
        near.red_coins = 8;
        let near_with_star = with(near.clone(), vec![spawned.clone()]);
        let mut out_near = Vec::new();
        generate_level(&near_with_star, &mut out_near);
        assert!(
            !out_near.iter().any(|o| o.kind() == "Mission::ReachRedCoinStar"),
            "Mission::ReachRedCoinStar must yield once WMOTR star is spawned within handoff range"
        );
        // Full Registry::generate still offers Star::Collect with elevated_gp_overlay!
        use obrrt_core::Generator;
        use rand::SeedableRng;
        let all_near = crate::Registry.generate(&near_with_star, &mut rand::rngs::SmallRng::seed_from_u64(1));
        let star_obj = all_near
            .iter()
            .find(|o| o.kind() == "Star::Collect")
            .expect("Star::Collect must take over once WMOTR red-coin star is spawned");
        assert!(star_obj.pad_overlay().is_some(), "Star::Collect must attach elevated_gp_overlay on WMOTR");
        assert!(!all_near.iter().any(|o| o.kind() == "Mission::ReachRedCoinStar"));

        // 2. While far across the void (d > FAR = 4500u, outside Star::Collect's OBJECT_RADIUS):
        //    Mission::ReachRedCoinStar MUST remain active to guide Mario into Star::Collect range!
        let mut far = st(LEVEL_WMOTR, 1, [-706.0, -1019.0, 4479.0], ACT_WALKING);
        far.red_coins = 8;
        let far_with_star = with(far, vec![spawned]);
        let mut out_far = Vec::new();
        generate_level(&far_with_star, &mut out_far);
        assert!(
            out_far.iter().any(|o| o.kind() == "Mission::ReachRedCoinStar"),
            "Mission::ReachRedCoinStar must stay active when spawned star is > FAR (4500u) away"
        );

        // 3. Before the star object spawns (red_coins == 8, no star object yet): stays active.
        let mut out_unspawned = Vec::new();
        generate_level(&near, &mut out_unspawned);
        assert!(
            out_unspawned.iter().any(|o| o.kind() == "Mission::ReachRedCoinStar"),
            "Mission::ReachRedCoinStar must remain active before the star object spawns"
        );
    }

    /// v108: with objects read, `red_coins >= 8` alone is not enough: the
    /// level-global counter can read 8 from another red-coin set while this
    /// star's last coin is still out (v107 JP SL `105/0`). No spawned star
    /// object => `Mission::ReachRedCoinStar` is not a valid directive.
    #[test]
    fn reach_red_coin_star_needs_the_spawned_star_when_objects_are_read() {
        use crate::extra::tech::testkit::{obj, with};

        let far = [-706.0, -1019.0, 4479.0];
        let mut s = st(LEVEL_WMOTR, 1, far, ACT_WALKING);
        s.red_coins = 8;
        let decoy = obj("bhvYellowCoin", 1, [-160.0, 1900.0, -470.0], 0, 0);
        let unspawned = with(s.clone(), vec![decoy]);
        let mut out = Vec::new();
        generate_level(&unspawned, &mut out);
        let rc = out
            .iter()
            .find(|o| o.kind() == "Mission::ReachRedCoinStar")
            .expect("the spot is always generated; its criteria gate it");
        assert!(
            !rc.base_criteria(&unspawned),
            "red counter at 8 without the spawned red-coin star must not offer ReachRedCoinStar"
        );

        // The really spawned star far away keeps the mission active.
        let star_pos = [-160.0, 1950.0, -470.0];
        let mut spawned = obj("bhvStarSpawnCoordinates", 6, star_pos, 3, 0);
        spawned.home = star_pos;
        spawned.interact_type = INTERACT_STAR_OR_KEY;
        spawned.beh_params = 0;
        let with_star = with(s, vec![spawned]);
        assert!(rc.base_criteria(&with_star), "a spawned star must keep the mission active");
    }
}

#[cfg(test)]
mod v103_tests {
    use super::*;
    use crate::extra::testkit::{obj, st};

    fn wdw_box(index: u8) -> &'static Spot {
        table::SPOTS
            .iter()
            .find(|p| p.course == 11 && p.index == index && matches!(p.kind, SpotKind::Box))
            .expect("WDW box spot")
    }

    /// v103: `Mission::ReachBox` declares its box's own star (so `venturi`'s
    /// `star_target_gated_off` drops the `TOP O' THE TOWN` box on a `+WDW:1`
    /// visit) and hands off to `Star::Collect` once the box is broken.
    #[test]
    fn wdw_reach_box_targets_its_star_and_hands_off_after_break() {
        let s1 = ReachSpot { spot: wdw_box(0), underwater: false };
        let s2 = ReachSpot { spot: wdw_box(1), underwater: false };
        assert_eq!(s1.kind(), "Mission::ReachBox");
        assert_eq!(s1.target_star(), Some((11, 0)));
        assert_eq!(s2.target_star(), Some((11, 1)));

        let far = [-1400.0, 2600.0, 3500.0];
        let mut s = st(LEVEL_WDW, far, vec![]);
        s.course = 11;
        assert!(s1.base_criteria(&s), "unbroken box: offered");

        // Box broken: its spawned star (behParam index 0) is near -> Star::Collect owns it.
        let mut star = obj("bhvSpawnedStar", 5, [-2200.0, 2800.0, 3500.0], 3, 0);
        star.beh_params = 0;
        let mut broken = st(LEVEL_WDW, far, vec![star]);
        broken.course = 11;
        assert!(!s1.base_criteria(&broken), "broken box: handed off to Star::Collect");
        assert!(s2.base_criteria(&broken), "another box's star does not hand off");
    }

    /// v104 Fix 2: JP SL post-100c (94*, 8 reds, `S5` red-coin star SPAWNED at
    /// (5000, 1200, 0)): `Mission::ReachRedCoinStar` is offered from 10,400u
    /// away, its ETA falls monotonically toward the live star, steering aims at
    /// it, and it reaches `Done` at `Star::Collect`'s handoff range (it was 0/45).
    #[test]
    fn v104_reach_red_coin_star_sl_spawned_far_done_at_handoff() {
        use crate::extra::tech::testkit::{ACT_WALKING, obj, st, with};
        use obrrt_core::layout::LEVEL_SL;

        let star_pos = [5000.0, 1200.0, 0.0];
        let mut spawned = obj("bhvStarSpawnCoordinates", 40, star_pos, 3, 0);
        spawned.home = star_pos;
        spawned.interact_type = INTERACT_STAR_OR_KEY;
        spawned.beh_params = 4u32 << 24; // SL index 4 = SL:5
        let at = |x: f32, z: f32| {
            let mut m = st(LEVEL_SL, 1, [x, 1000.0, z], ACT_WALKING);
            m.red_coins = 8;
            m.course_stars[9] = 0x4F; // S1..S4 + 100c
            with(m, vec![spawned.clone()])
        };
        let far = at(-4876.0, -3025.0); // the -1f 100c grab spot (west meadow)
        let mut out = Vec::new();
        generate_level(&far, &mut out);
        let m = out
            .iter()
            .find(|o| o.kind() == "Mission::ReachRedCoinStar")
            .expect("SL must offer Mission::ReachRedCoinStar 10,400u from the spawned S5 star");
        let mut mem = Mem::default();
        let eta = |s: &St, mem: &mut Mem| match m.eta(s, &far, mem) {
            Eta::Frames(f) => f,
            Eta::Done => -1.0,
            Eta::Lost => f64::INFINITY,
        };
        let e_far = eta(&far, &mut mem);
        let e_mid = eta(&at(-1500.0, -1500.0), &mut mem);
        let e_near = eta(&at(300.0, -800.0), &mut mem);
        assert!(e_far.is_finite() && e_far > 0.0, "far: {e_far}");
        assert!(e_far > e_mid && e_mid > e_near && e_near > 0.0, "monotone: {e_far} {e_mid} {e_near}");
        // Inside Star::Collect's handoff range (FAR): Done.
        assert_eq!(m.eta(&at(1000.0, 0.0), &far, &mut mem), Eta::Done);
        // Out of the zone without the star: Lost; with it: Done.
        let mut gone = at(0.0, 0.0);
        gone.area = 2;
        assert_eq!(m.eta(&gone, &far, &mut mem), Eta::Lost);
        let mut got = at(5059.0, -93.0);
        got.course_stars[9] = 0x5F;
        assert_eq!(m.eta(&got, &far, &mut mem), Eta::Done);
        // Steering aims at the live star (not a stale table spot).
        let t = m.steer_target(&far).unwrap();
        assert!(t[0] > far.pos[0], "steer east toward the star: {t:?}");
    }

    /// v104: a floating star 176u over the ledge is reached on its cylinder
    /// (master's S5 grab at (5059, 1024, -93) is 207u 3D from (5000, 1200, 0)).
    #[test]
    fn v104_spot_reached_uses_cylinder() {
        use crate::extra::tech::testkit::{ACT_WALKING, st};
        use obrrt_core::layout::LEVEL_SL;
        let m = st(LEVEL_SL, 1, [5059.0, 1024.0, -93.0], ACT_WALKING);
        assert!(m.dist([5000.0, 1200.0, 0.0]) > 160.0);
        assert!(spot_reached(&m, [5000.0, 1200.0, 0.0], 160.0));
        assert!(!spot_reached(&m, [5000.0, 1800.0, 0.0], 160.0));
        assert!(!spot_reached(&m, [5400.0, 1200.0, 0.0], 160.0));
    }

}
