//! Coin objectives beyond a single `Coin::Collect`:
//!
//! - `CoinFormation::Sweep(id)`: every coin of a bhvCoinFormation (lines,
//!   rings, arrows; coin.inc.c). The formation spawns its uncollected coins
//!   when Mario is within 2000 (action 0 -> 1) and despawns them past 2100
//!   (action 2 -> 0). The spawned coins switch their behaviour to
//!   bhvYellowCoin (bhv_coin_formation_spawn_loop), so they're found as
//!   yellow coins within the formation's extent: lines span ±320 along it,
//!   rings 300 around, vertical rings 400 up, ground ones snap to the floor.
//! - `RedCoin::Next`: the course's next red coin, steering to the nearest
//!   one left, from states with more red coins first. The 8th makes the red
//!   coin star appear (bhvHiddenRedCoinStar / bhvBowserCourseRedCoinStar,
//!   hidden_star.inc.c), which `Star::Collect` then takes.
//! - `RedCoin::Ride`: HMC's red coins on the checkered track platform's route
//!   (the "elevate" of "Elevate for 8 Red Coins"); see [`RedRide`].
//! - `CrazyBox::Bounce(id)`: a bhvJumpingBox (jumping_box.inc.c) is grabbed;
//!   pressing A while holding it starts ACT_CRAZY_BOX_BOUNCE
//!   (mario_actions_stationary.c / _moving.c), and the third bounce's landing
//!   breaks it into 5 coins and puts Mario in ACT_STOMACH_SLIDE
//!   (mario_actions_airborne.c, act_crazy_box_bounce). Dropping it instead
//!   just deletes it on landing, with no coins.

use obrrt_core::buttons::{A_BUTTON, B_BUTTON, Z_TRIG};
use obrrt_core::layout::{ACT_FLYING, INT_STATUS_INTERACTED, INTERACT_COIN, LEVEL_BOB, LEVEL_THI};
use obrrt_core::{DenseKeep, Eta, GaBudget, GamePad, Mem, Obj, ObjId, Objective, PadOverlay, Precision, St, dist, frames_for};

use super::common::{approach, find, gone};
use super::shell_kin;
use super::shell_route::{self, Ground, Mote, Rider, Scene};
use crate::moves::modes::pad as fly_stick_pad;
use crate::moves::water_air::{clamp_fly_stick, fly_pd};

const MARIO_WING_CAP: u32 = 0x08;
const ACT_IN_CANNON: u32 = 0x0000_1371;

/// How far from a formation's origin its coins can be.
const FORMATION_RADIUS: f32 = 450.0;
const FORMATION_HEIGHT: f32 = 800.0;

/// sm64.h.
const ACT_STOMACH_SLIDE: u32 = 0x008C0453;
const ACT_CRAZY_BOX_BOUNCE: u32 = 0x000008AE;

/// Close to the box to holding it: lining up and the B grab (~1/3 s).
const BOX_GRAB_FRAMES: f64 = 10.0;
/// Holding it to the first bounce: the A press.
const BOX_START_FRAMES: f64 = 2.0;
/// Air time of each bounce: 2 vy / 4 (gravity) for act_crazy_box_bounce's
/// vy 45, 60 and 100.
const BOUNCE_AIR: [f64; 3] = [22.5, 30.0, 50.0];
/// Mario's gravity in the air, per frame (apply_gravity).
const GRAVITY: f64 = 4.0;
/// `mem` of CrazyBox::Bounce: bit 0 = in a bounce last frame; f[0] = bounces
/// started (1..3), f[1] = last frame's vy.
const BOUNCING: u32 = 1;

/// Frames per coin still to take after the nearest: the spacing of a
/// formation's coins (lines 160, rings ~240) at PACE.
const COIN_FRAMES: f64 = 8.0;
/// Coins assumed in a formation not spawned yet (lines and rings hold 5 or
/// 8; whether any are left is unknown until it spawns).
const UNSPAWNED_COINS: f64 = 5.0;

pub struct Sweep {
    id: ObjId,
    zone: (u16, u8),
    pos: [f32; 3],
}

impl Sweep {
    pub fn new(b: &St, o: &Obj) -> Sweep {
        Sweep { id: o.id, zone: b.zone(), pos: o.pos }
    }

    fn coins<'a>(&self, s: &'a St) -> impl Iterator<Item = &'a Obj> + 'a {
        let c = self.pos;
        s.objects().iter().filter(move |o| {
            o.interact_type == INTERACT_COIN
                && o.bhv_name() == "bhvYellowCoin"
                && ((o.pos[0] - c[0]).powi(2) + (o.pos[2] - c[2]).powi(2)).sqrt() < FORMATION_RADIUS
                && (o.pos[1] - c[1]).abs() < FORMATION_HEIGHT
        })
    }

    fn nearest(&self, s: &St) -> Option<[f32; 3]> {
        self.coins(s).map(|o| o.pos).min_by(|a, b| s.dist(*a).total_cmp(&s.dist(*b)))
    }
}

impl Objective for Sweep {
    /// Dense adds (`OBRRT_DENSE_EVERY=obj`): collecting and fighting: a state every 15 frames, none mid-arc.
    fn dense_keep(&self) -> obrrt_core::DenseKeep {
        obrrt_core::DenseKeep::Every { n: 15, air: false }
    }
    fn kind(&self) -> &'static str {
        "CoinFormation::Sweep"
    }
    fn key(&self) -> String {
        format!("CoinFormation {:?} {}", self.zone, self.id)
    }
    fn obj_weight(&self, _b: &St) -> f64 {
        2.5
    }
    fn base_criteria(&self, s: &St) -> bool {
        // Not yet spawned (whether any are left is unknown then), or coins out.
        find(s, self.zone, self.id).is_some_and(|f| f.action == 0 || self.coins(s).next().is_some())
    }
    fn ga_budget(&self) -> Option<obrrt_core::GaBudget> {
        Some(obrrt_core::GaBudget { population: 16, generations: 5, horizon: 200 })
    }
    fn eta(&self, s: &St, start: &St, _mem: &mut Mem) -> Eta {
        if s.zone() != self.zone {
            return Eta::Lost;
        }
        let Some(f) = find(s, self.zone, self.id) else { return Eta::Lost };
        let left = self.coins(s).count();
        // Spawned, none of its coins left, and some taken in this attempt.
        if f.action == 1 && left == 0 && s.coins > start.coins && s.alive() {
            return Eta::Done;
        }
        if f.action != 1 || left == 0 {
            // Not spawned (or despawning, or its coins not out yet on the
            // spawn frame): go there, then the coins.
            return Eta::Frames(frames_for(s.dist(self.pos)) + COIN_FRAMES * UNSPAWNED_COINS);
        }
        // Each coin taken drops ETA by COIN_FRAMES minus the walk to the next.
        Eta::Frames(approach(s, self.nearest(s)).frames() + COIN_FRAMES * (left - 1) as f64)
    }
    fn success_value(&self) -> f64 {
        1.5
    }
    fn needs_objects(&self) -> bool {
        true
    }
    fn steer_target(&self, s: &St) -> Option<[f32; 3]> {
        Some(self.nearest(s).unwrap_or(self.pos))
    }
    fn exists_in(&self, s: &St) -> bool {
        self.base_criteria(s)
    }
}

pub struct RedNext {
    zone: (u16, u8),
    /// The red coin star's (course, index), when known.
    star: Option<(i16, u8)>,
    /// GA horizon chosen from distance to the next red coin at generation.
    horizon: usize,
    /// Portfolio rank (0 = optimal TSP first coin, 1..=2 = competitive softmax alternatives).
    rank: u8,
    /// Relative softmax weight multiplier for portfolio rank > 0.
    weight_scale: f64,
    /// True when generated while swimming without Metal Cap (attaches `breaststroke_overlay`).
    underwater: bool,
}

/// Asymmetric SM64 physics-weighted travel cost from `a` to `b`:
/// climbing costs 3.2x horizontal distance, dropping costs 0.6x.
pub(crate) fn physics_edge_cost(a: [f32; 3], b: [f32; 3]) -> f32 {
    let horiz = (b[0] - a[0]).hypot(b[2] - a[2]);
    let dy = b[1] - a[1];
    horiz + 3.2 * dy.max(0.0) + 0.6 * (-dy).max(0.0)
}

/// First-leg cost from Mario's current state `s` to coin `c`, including the
/// horizontal velocity-alignment discount (`-6.0 * dot(vel_xz, dir_xz)`).
fn first_leg_cost(s: &St, c: [f32; 3]) -> f32 {
    let base = if red_v2() {
        obrrt_core::geo::path_dist(s.zone(), s.pos, c).unwrap_or_else(|| physics_edge_cost(s.pos, c))
    } else {
        physics_edge_cost(s.pos, c)
    };
    let dx = c[0] - s.pos[0];
    let dz = c[2] - s.pos[2];
    let hd = dx.hypot(dz);
    let vel_discount = if hd > 1e-3 {
        -6.0 * (s.vel[0] * (dx / hd) + s.vel[2] * (dz / hd))
    } else {
        0.0
    };
    base + vel_discount
}

/// Exact asymmetric Held-Karp TSP over `2..=8` remaining red coins, ranking
/// every candidate first coin by `d_start[c_1] + sum(physics_edge_cost(c_i, c_{i+1})) + physics_edge_cost(c_n, star_marker)`.
fn tsp_ranked_coins(coins: &[[f32; 3]], d_start: &[f32], star_marker: Option<[f32; 3]>) -> Vec<([f32; 3], f32)> {
    let n = coins.len();
    if n == 0 {
        return Vec::new();
    }
    if n == 1 {
        return vec![(coins[0], d_start[0])];
    }
    debug_assert!(n <= 8);
    let mut c2c = [[0.0f32; 8]; 8];
    for i in 0..n {
        for j in 0..n {
            if i != j {
                c2c[i][j] = physics_edge_cost(coins[i], coins[j]);
            }
        }
    }
    let full = (1usize << n) - 1;
    let mut dp = [[f32::INFINITY; 8]; 256];
    for i in 0..n {
        dp[full][i] = star_marker.map_or(0.0, |m| physics_edge_cost(coins[i], m));
    }
    for mask in (1..full).rev() {
        let mut cur = mask;
        while cur != 0 {
            let i = cur.trailing_zeros() as usize;
            cur &= cur - 1;
            let mut best = f32::INFINITY;
            let mut rem = full ^ mask;
            while rem != 0 {
                let j = rem.trailing_zeros() as usize;
                rem &= rem - 1;
                let cand = c2c[i][j] + dp[mask | (1 << j)][j];
                if cand < best {
                    best = cand;
                }
            }
            dp[mask][i] = best;
        }
    }
    let mut ranked: Vec<(usize, f32)> = (0..n).map(|i| (i, d_start[i] + dp[1 << i][i])).collect();
    ranked.sort_by(|a, b| {
        if (a.1 - b.1).abs() <= 1e-3 {
            d_start[a.0].total_cmp(&d_start[b.0])
        } else {
            a.1.total_cmp(&b.1)
        }
    });
    ranked.into_iter().map(|(i, cost)| (coins[i], cost)).collect()
}

/// Softmax temperature (physics-weighted units) for top-3 first-coin portfolio sampling.
const RED_SOFTMAX_TEMP: f64 = 400.0;

/// Fixed topological climb order of Bowser in the Sky's 8 red coins so
/// `RedCoin::Next` follows the solid switchback climb instead of steering
/// across the void by Euclidean distance.
const BITS_RED_ORDER: &[[f32; 3]] = &[
    [-2960.0, -3360.0, 0.0],
    [1590.0, -1120.0, -2055.0],
    [-298.0, -2600.0, -1600.0],
    [7618.0, 4850.0, -1909.0],
    [-136.0, 3109.0, -909.0],
    [-4830.0, 2103.0, -1030.0],
    [-3330.0, 4050.0, -900.0],
    [348.0, 5921.0, -4585.0],
];

/// Raised-ship boarding waypoints in JRB Act >= 2 (from exact 7310M V062 trace)
/// so `RedCoin::Next` climbs via the SE launch cliff -> stern -> mid-deck -> upper deck
/// instead of swimming under the sheer dynamic `bhvInSunkenShip3` hull.
pub(crate) fn jrb_ship_steer(s: &St, tgt: [f32; 3]) -> Option<[f32; 3]> {
    if s.level as u32 != obrrt_core::layout::LEVEL_JRB
        || s.area != 1
        || s.act < 2
        || tgt[0] <= 4000.0
        || tgt[1] <= 1500.0
    {
        return None;
    }
    if s.pos[0] >= 4200.0 && s.pos[1] >= 1450.0 {
        return None;
    }
    const WAYPOINTS: &[[f32; 3]] = &[
        [3147.0, 1536.0, 5762.0], // SE launch cliff
        [4833.0, 1647.0, 4725.0], // raised ship stern
        [5229.0, 1452.0, 3828.0], // mid-deck
        [5601.0, 1879.0, 2414.0], // upper deck
    ];
    // Pick the first waypoint Mario hasn't passed yet along the boarding sequence.
    let mut best = 0usize;
    let mut best_d = f32::MAX;
    for (i, &w) in WAYPOINTS.iter().enumerate() {
        let d = dist(s.pos, w);
        if d < best_d {
            best_d = d;
            best = i;
        }
    }
    let next = if best_d < 450.0 { best + 1 } else { best };
    WAYPOINTS.get(next).copied()
}

fn bits_red_slot(p: [f32; 3]) -> usize {
    BITS_RED_ORDER
        .iter()
        .enumerate()
        .min_by(|(_, a), (_, b)| dist(p, **a).total_cmp(&dist(p, **b)))
        .map_or(0, |(i, _)| i)
}

impl RedNext {
    fn red_star(b: &St) -> Option<(i16, u8)> {
        let index = b.objects().iter().find_map(|o| match o.bhv_name() {
            "bhvHiddenRedCoinStar" => Some((o.beh_params >> 24) as u8),
            // Bowser courses have a single star.
            "bhvBowserCourseRedCoinStar" => Some(0),
            _ => None,
        });
        index.filter(|&i| i <= 6 && (1..=24).contains(&b.course)).map(|i| (b.course, i))
    }

    fn make(b: &St, star: Option<(i16, u8)>, rank: u8, weight_scale: f64) -> RedNext {
        let underwater = crate::extra::tech::swim::is_swimming_unarmored(b);
        let mut r = RedNext { zone: b.zone(), star, horizon: 450, rank, weight_scale, underwater };
        let nearest_dist = r.nearest(b).map_or(f32::MAX, |p| b.dist(p));
        r.horizon = if nearest_dist < 1600.0 {
            200
        } else if red_v2() {
            600
        } else {
            450
        };
        r
    }

    /// Primary optimal physics-weighted TSP objective for `b`'s zone.
    pub fn new(b: &St) -> Option<RedNext> {
        if !b.objects().iter().any(|o| o.bhv_name() == "bhvRedCoin") {
            return None;
        }
        let star = Self::red_star(b);
        if star.is_some_and(|(c, i)| b.has_star(c, i)) {
            return None;
        }
        Some(Self::make(b, star, 0, 1.0))
    }

    /// Top-3 softmax first-coin portfolio: always includes the rank-0 TSP optimum
    /// plus up to 2 competitive alternative first coins weighted by softmax
    /// `exp(-(cost_k - cost_0) / RED_SOFTMAX_TEMP)` so search can discover faster
    /// non-Euclidean permutations.
    pub fn portfolio(b: &St) -> Vec<RedNext> {
        let Some(primary) = Self::new(b) else { return Vec::new() };
        let ranked = primary.ranked(b);
        let top_k = ranked.len().min(3);
        if top_k <= 1 {
            return vec![primary];
        }
        let best_cost = ranked[0].1 as f64;
        let exps: Vec<f64> = ranked[..top_k]
            .iter()
            .map(|&(_, c)| (-(c as f64 - best_cost) / RED_SOFTMAX_TEMP).exp())
            .collect();
        let sum: f64 = exps.iter().sum::<f64>().max(1e-9);
        let p0 = exps[0] / sum;
        let mut out = vec![primary];
        for r in 1..top_k {
            let pr = exps[r] / sum;
            if pr >= 0.12 {
                let scale = (pr / p0).clamp(0.15, 1.0);
                out.push(Self::make(b, out[0].star, r as u8, scale));
            }
        }
        out
    }

    fn ranked(&self, s: &St) -> Vec<([f32; 3], f32)> {
        if s.zone() != self.zone {
            return Vec::new();
        }
        let objs = s.objects();
        let coins: Vec<[f32; 3]> = objs.iter().filter(|o| o.bhv_name() == "bhvRedCoin").map(|o| o.pos).collect();
        if coins.is_empty() {
            return Vec::new();
        }
        if s.level as u32 == obrrt_core::layout::LEVEL_BITS {
            let mut v: Vec<(usize, [f32; 3], f32)> = coins
                .into_iter()
                .map(|c| (bits_red_slot(c), c, first_leg_cost(s, c)))
                .collect();
            v.sort_by(|a, b| a.0.cmp(&b.0).then(a.2.total_cmp(&b.2)));
            return v.into_iter().map(|(_, c, d)| (c, d)).collect();
        }
        if coins.len() == 1 {
            return vec![(coins[0], first_leg_cost(s, coins[0]))];
        }
        if coins.len() <= 8 {
            let star_marker = objs
                .iter()
                .find(|o| matches!(o.bhv_name(), "bhvHiddenRedCoinStar" | "bhvBowserCourseRedCoinStar" | "bhvRedCoinStarMarker"))
                .map(|o| o.pos);
            let mut d_start = [0.0f32; 8];
            for (i, &c) in coins.iter().enumerate() {
                d_start[i] = first_leg_cost(s, c);
            }
            return tsp_ranked_coins(&coins, &d_start, star_marker);
        }
        let mut v: Vec<([f32; 3], f32)> = coins.into_iter().map(|c| (c, first_leg_cost(s, c))).collect();
        v.sort_by(|a, b| a.1.total_cmp(&b.1));
        v
    }

    fn nearest(&self, s: &St) -> Option<[f32; 3]> {
        let ranked = self.ranked(s);
        if ranked.is_empty() {
            return None;
        }
        let idx = (self.rank as usize).min(ranked.len() - 1);
        Some(ranked[idx].0)
    }
}

/// OBRRT_RED_V2=1: red coins by walking distance and with longer attempts (600 frames, not 240). The red-coin
/// stars were the search's weakest: HMC `RedCoin::Next` 1 success of 768 attempts; t1 spent 3.1 B frames on
/// HMC's and ended with 7 of 8 coins.
fn red_v2() -> bool {
    static ON: std::sync::OnceLock<bool> = std::sync::OnceLock::new();
    *ON.get_or_init(|| obrrt_core::flags::var("OBRRT_RED_V2").is_ok_and(|v| v == "1"))
}

/// RedCoin::Next start bias per red coin already had: v1's 2 heuristic
/// units a coin left, in frames.
const RED_HAD_BIAS_FRAMES: f64 = 2.0 * obrrt_core::V1_UNIT_FRAMES;

impl Objective for RedNext {
    /// Dense adds (`OBRRT_DENSE_EVERY=obj`): collecting and fighting: a state every 15 frames, none mid-arc.
    fn dense_keep(&self) -> obrrt_core::DenseKeep {
        obrrt_core::DenseKeep::Every { n: 15, air: false }
    }
    fn kind(&self) -> &'static str {
        "RedCoin::Next"
    }
    fn stay_in_lane_on_snap(&self, _red_coins: bool) -> bool {
        true
    }
    fn key(&self) -> String {
        if self.rank == 0 {
            format!("RedNext {:?}", self.zone)
        } else {
            format!("RedNext {:?} #{}", self.zone, self.rank)
        }
    }
    fn obj_weight(&self, _b: &St) -> f64 {
        // OBRRT_GOAL_WIDE=1: a goal (weight 25), so the goal focus builds on
        // the states nearest the next coin, ranked with their red coins
        // (engine `index_frontier`, OBRRT_GOAL_WIP_W). No red-coin star had
        // been found by any tree before 2026-11-09: states with 2 of 8 were a
        // few hundred among tens of thousands and almost never a start.
        static W: std::sync::OnceLock<bool> = std::sync::OnceLock::new();
        let base = if *W.get_or_init(|| obrrt_core::flags::var("OBRRT_GOAL_WIDE").is_ok_and(|v| v == "1")) { 25.0 } else { 5.0 };
        base * self.weight_scale
    }
    fn base_criteria(&self, s: &St) -> bool {
        self.nearest(s).is_some() && self.star.is_none_or(|(c, i)| !s.has_star(c, i))
    }
    fn ga_budget(&self) -> Option<obrrt_core::GaBudget> {
        Some(obrrt_core::GaBudget { population: 20, generations: 5, horizon: self.horizon })
    }
    fn eta(&self, s: &St, start: &St, _mem: &mut Mem) -> Eta {
        if s.zone() != self.zone {
            return Eta::Lost;
        }
        if s.alive() && s.red_coins > start.red_coins {
            return Eta::Done;
        }
        // WDW's downtown: the coins' boxes break only on dry ground (rides/water.rs `town_drain_frames`).
        let tgt = self.nearest(s);
        let turn_eta = tgt.map_or(0.0, |p| crate::extra::tech::swim::swim_turn_eta(s, p));
        match approach(s, tgt) {
            Eta::Frames(f) => Eta::Frames(f + turn_eta + crate::extra::rides::water::town_drain_frames(s)),
            e => e,
        }
    }
    fn pad_overlay(&self) -> Option<obrrt_core::PadOverlay> {
        self.underwater.then(crate::extra::tech::swim::breaststroke_overlay)
    }
    fn start_bias(&self, s: &St) -> f64 {
        // v1 ranked by red coins left (2 heuristic units each), then the
        // nearest: more already had first.
        -(s.red_coins.clamp(0, 8) as f64) * RED_HAD_BIAS_FRAMES
    }
    fn success_value(&self) -> f64 {
        3.0
    }
    fn needs_objects(&self) -> bool {
        true
    }
    fn steer_target(&self, s: &St) -> Option<[f32; 3]> {
        let tgt = self.nearest(s)?;
        if let Some(wp) = jrb_ship_steer(s, tgt) {
            return Some(wp);
        }
        if s.level as u32 == obrrt_core::layout::LEVEL_BITS && dist(s.pos, tgt) > 1500.0 {
            let east_bridge = [5439.0f32, 2571.0, -1019.0];
            if tgt[0] > 6000.0 {
                if s.pos[0] < 4500.0 {
                    return Some(crate::extra::slides::bits().ahead(s.pos, 750.0));
                }
                if s.pos[1] < 2400.0 {
                    return Some(east_bridge);
                }
                return Some(tgt);
            }
            if s.pos[0] > 5000.0 && tgt[0] < 3000.0 {
                if s.pos[0] > 5800.0 {
                    return Some(east_bridge);
                }
                return Some(crate::extra::slides::bits().ahead(s.pos, 750.0));
            }
            return Some(crate::extra::slides::bits().ahead(s.pos, 750.0));
        }
        Some(tgt)
    }
    fn exists_in(&self, s: &St) -> bool {
        self.base_criteria(s)
    }
}

/// `RedCoin::Chain2`: 2-coin momentum-carry leg (`15%` share of the `RedCoin`
/// portfolio in `COIN_ROUTING_ARCHITECTURE.md` §3.1) using the physics-weighted
/// Held-Karp DP's best 2-coin pair `(c1, c2)`, so fast rollouts chain straight
/// through two adjacent red coins without breaking momentum.
pub struct RedChain2 {
    zone: (u16, u8),
    star: Option<(i16, u8)>,
    horizon: usize,
    underwater: bool,
}

impl RedChain2 {
    pub fn new(b: &St) -> Option<RedChain2> {
        if matches!(b.level as u32, obrrt_core::layout::LEVEL_WMOTR | obrrt_core::layout::LEVEL_TOTWC)
            && (b.mario_flags & MARIO_WING_CAP) == 0
        {
            return None;
        }
        let count = b.objects().iter().filter(|o| o.bhv_name() == "bhvRedCoin").count();
        if count < 2 {
            return None;
        }
        let star = RedNext::red_star(b);
        if star.is_some_and(|(c, i)| b.has_star(c, i)) {
            return None;
        }
        let primary = RedNext::new(b)?;
        let horizon = (primary.horizon + 120).min(600);
        let underwater = crate::extra::tech::swim::is_swimming_unarmored(b);
        Some(RedChain2 { zone: b.zone(), star, horizon, underwater })
    }

    fn best_pair(&self, s: &St) -> Option<([f32; 3], Option<[f32; 3]>, f32)> {
        if s.zone() != self.zone {
            return None;
        }
        let objs = s.objects();
        let coins: Vec<[f32; 3]> = objs.iter().filter(|o| o.bhv_name() == "bhvRedCoin").map(|o| o.pos).collect();
        if coins.is_empty() {
            return None;
        }
        if coins.len() == 1 {
            return Some((coins[0], None, first_leg_cost(s, coins[0])));
        }
        let star_marker = objs
            .iter()
            .find(|o| matches!(o.bhv_name(), "bhvHiddenRedCoinStar" | "bhvBowserCourseRedCoinStar" | "bhvRedCoinStarMarker"))
            .map(|o| o.pos);
        if coins.len() <= 8 {
            let mut d_start = [0.0f32; 8];
            for (i, &c) in coins.iter().enumerate() {
                d_start[i] = first_leg_cost(s, c);
            }
            let ranked = tsp_ranked_coins(&coins, &d_start, star_marker);
            let c1 = ranked[0].0;
            let rem: Vec<[f32; 3]> = coins.into_iter().filter(|&p| p != c1).collect();
            let c2 = rem
                .iter()
                .copied()
                .min_by(|a, b| physics_edge_cost(c1, *a).total_cmp(&physics_edge_cost(c1, *b)));
            let total = first_leg_cost(s, c1) + c2.map_or(0.0, |p| physics_edge_cost(c1, p));
            return Some((c1, c2, total));
        }
        let mut by_first: Vec<([f32; 3], f32)> = coins.iter().map(|&c| (c, first_leg_cost(s, c))).collect();
        by_first.sort_by(|a, b| a.1.total_cmp(&b.1));
        let c1 = by_first[0].0;
        let c2 = by_first.get(1).map(|x| x.0);
        Some((c1, c2, by_first[0].1 + c2.map_or(0.0, |p| physics_edge_cost(c1, p))))
    }
}

impl Objective for RedChain2 {
    fn dense_keep(&self) -> obrrt_core::DenseKeep {
        obrrt_core::DenseKeep::Every { n: 15, air: false }
    }
    fn kind(&self) -> &'static str {
        "RedCoin::Chain2"
    }
    fn stay_in_lane_on_snap(&self, _red_coins: bool) -> bool {
        true
    }
    fn key(&self) -> String {
        format!("RedChain2 {:?}", self.zone)
    }
    fn obj_weight(&self, _b: &St) -> f64 {
        // ~15% portfolio share relative to RedCoin::Next primary + softmax alternatives.
        static W: std::sync::OnceLock<bool> = std::sync::OnceLock::new();
        let base = if *W.get_or_init(|| obrrt_core::flags::var("OBRRT_GOAL_WIDE").is_ok_and(|v| v == "1")) { 25.0 } else { 5.0 };
        base * 0.28
    }
    fn base_criteria(&self, s: &St) -> bool {
        if matches!(s.level as u32, obrrt_core::layout::LEVEL_WMOTR | obrrt_core::layout::LEVEL_TOTWC)
            && (s.mario_flags & MARIO_WING_CAP) == 0
        {
            return false;
        }
        s.zone() == self.zone
            && s.objects().iter().filter(|o| o.bhv_name() == "bhvRedCoin").count() >= 2
            && self.star.is_none_or(|(c, i)| !s.has_star(c, i))
    }
    fn ga_budget(&self) -> Option<obrrt_core::GaBudget> {
        Some(obrrt_core::GaBudget { population: 20, generations: 5, horizon: self.horizon })
    }
    fn eta(&self, s: &St, start: &St, _mem: &mut Mem) -> Eta {
        if s.zone() != self.zone || !s.alive() {
            return Eta::Lost;
        }
        let goal = (start.red_coins + 2).min(8);
        if s.red_coins >= goal || self.star.is_some_and(|(c, i)| s.has_star(c, i)) {
            return Eta::Done;
        }
        let Some((c1, c2, pair_cost)) = self.best_pair(s) else {
            return Eta::Lost;
        };
        let drain = crate::extra::rides::water::town_drain_frames(s);
        let turn_eta = crate::extra::tech::swim::swim_turn_eta(s, c1);
        let d = if s.red_coins > start.red_coins {
            frames_for(s.dist(c1))
        } else {
            let first = approach(s, Some(c1)).frames();
            let second = c2.map_or(0.0, |p| frames_for(physics_edge_cost(c1, p).max(0.0)));
            let _ = pair_cost;
            first + second
        };
        Eta::Frames(d + turn_eta + drain)
    }
    fn pad_overlay(&self) -> Option<obrrt_core::PadOverlay> {
        self.underwater.then(crate::extra::tech::swim::breaststroke_overlay)
    }
    fn start_bias(&self, s: &St) -> f64 {
        -(s.red_coins.clamp(0, 8) as f64) * RED_HAD_BIAS_FRAMES
    }
    fn success_value(&self) -> f64 {
        4.0
    }
    fn needs_objects(&self) -> bool {
        true
    }
    fn steer_target(&self, s: &St) -> Option<[f32; 3]> {
        self.best_pair(s).map(|(c1, _, _)| c1)
    }
    fn exists_in(&self, s: &St) -> bool {
        s.zone() == self.zone && self.star.is_none_or(|(c, i)| !s.has_star(c, i))
    }
}

/// `Coins::ClusterTour`: steers route-free 100-coin exploration across macro
/// coin clusters/sources (Blue Coin Switches, Coin Formations, enemy packs,
/// Moneybag dupe sites, and area exits) ranked by `cluster_coins / (travel_frames + 12)`,
/// completing when `s.coins >= (start.coins + 8).min(100)`.
pub struct ClusterTour {
    level: u16,
    course: i16,
}

impl ClusterTour {
    pub fn new(b: &St) -> Option<ClusterTour> {
        if !crate::extra::missions::twostar::on() || b.coins >= 100 || b.objects.is_none() {
            return None;
        }
        let course = obrrt_core::course_of_level(b.level as u32);
        if !(1..=15).contains(&course) || b.has_star(course, 6) {
            return None;
        }
        (!crate::extra::missions::twostar::coin_sources(b).is_empty()).then_some(ClusterTour {
            level: b.level,
            course,
        })
    }

    /// Cluster nearby coin sources (~700u radius) and pick the highest coin-rate
    /// cluster centroid `(target, cluster_coins, tour_frames)`.
    fn best_cluster(s: &St) -> Option<([f32; 3], f32, f64)> {
        let srcs = crate::extra::missions::twostar::coin_sources(s);
        if srcs.is_empty() {
            return None;
        }
        let mut clusters: Vec<([f32; 3], f32)> = Vec::new();
        for (pos, val) in srcs {
            if let Some((c_pos, c_val)) = clusters
                .iter_mut()
                .find(|(cp, _)| dist(*cp, pos) <= 700.0)
            {
                let tot = *c_val + val;
                if tot > 0.0 {
                    c_pos[0] = (c_pos[0] * *c_val + pos[0] * val) / tot;
                    c_pos[1] = (c_pos[1] * *c_val + pos[1] * val) / tot;
                    c_pos[2] = (c_pos[2] * *c_val + pos[2] * val) / tot;
                }
                *c_val = tot;
            } else {
                clusters.push((pos, val));
            }
        }
        let need = (100 - s.coins).max(1) as f32;
        clusters
            .into_iter()
            .map(|(p, v)| {
                let d = s.path_dist(p).min(dist(s.pos, p) * 2.5);
                let f = frames_for(d);
                let score = v.min(need) as f64 / (f + 12.0);
                (p, v, f, score)
            })
            .max_by(|a, b| a.3.total_cmp(&b.3))
            .map(|(p, v, f, _)| (p, v, f))
    }
}

impl Objective for ClusterTour {
    fn dense_keep(&self) -> obrrt_core::DenseKeep {
        obrrt_core::DenseKeep::Every { n: 15, air: false }
    }
    fn kind(&self) -> &'static str {
        "Coins::ClusterTour"
    }
    fn key(&self) -> String {
        format!("ClusterTour {}", self.course)
    }
    fn obj_weight(&self, _b: &St) -> f64 {
        10.0
    }
    fn base_criteria(&self, s: &St) -> bool {
        s.level == self.level
            && s.coins < 100
            && !s.has_star(self.course, 6)
            && Self::best_cluster(s).is_some()
    }
    fn ga_budget(&self) -> Option<obrrt_core::GaBudget> {
        Some(obrrt_core::GaBudget { population: 16, generations: 5, horizon: 300 })
    }
    fn eta(&self, s: &St, start: &St, _mem: &mut Mem) -> Eta {
        if s.level != self.level || !s.alive() {
            return Eta::Lost;
        }
        let goal = (start.coins + 5).min(100);
        if s.coins >= goal || s.has_star(self.course, 6) {
            return Eta::Done;
        }
        let rem_goal = (goal - s.coins).max(0) as f64;
        // Coin gain (-60/coin) strictly dominates any cluster-switch travel jump (< 50),
        // while smooth rational saturation `50 * f / (f + 80)` preserves gradient at all distances.
        let travel = match Self::best_cluster(s) {
            Some((_, _, f)) => {
                let f = f.max(0.0);
                50.0 * f / (f + 80.0)
            }
            None => 50.0,
        };
        Eta::Frames(rem_goal * 60.0 + travel)
    }
    fn success_value(&self) -> f64 {
        3.0
    }
    fn needs_objects(&self) -> bool {
        true
    }
    fn steer_target(&self, s: &St) -> Option<[f32; 3]> {
        Self::best_cluster(s).map(|(p, _, _)| p)
    }
    fn exists_in(&self, s: &St) -> bool {
        s.level == self.level && !s.has_star(self.course, 6)
    }
}

/// `Coins::ShellMeadowSweep` scan radius around Mario (shell-reachable coin cloud).
pub const SHELL_SWEEP_RADIUS: f32 = 1600.0;
/// Coins further than this vertically are behind cliffs / unreachable on the shell.
pub const SHELL_SWEEP_MAX_DY: f32 = 500.0;
/// Neighbour radius for the density score: Mario's shell pickup diameter.
pub const SHELL_SWEEP_NEIGHBOR: f32 = 274.0;
/// Live coins near Mario needed to activate (a real cluster, not a stray coin).
pub const SHELL_SWEEP_MIN_COINS: usize = 6;
/// Coins per sweep before handing off (chains rapid 10-coin passes).
pub const SHELL_SWEEP_GAIN: i16 = 10;
/// Frames charged per coin still owed in this sweep.
const SHELL_SWEEP_COIN_FRAMES: f64 = 6.0;
/// Brake axis, read off the genome's raw stick magnitude. At or above this
/// the stick is `Auto`: the overlay may brake it (see [`ShellBrake`]).
pub const SHELL_AUTO_MAG: f32 = 96.0;
/// From here up to [`SHELL_AUTO_MAG`] the stick is `Full`: the game already
/// reads it as full throttle (processed magnitude 64), and the overlay never
/// brakes it. Below, the genome's own magnitude is played as it is.
pub const SHELL_FULL_MAG: f32 = 72.0;
/// Interaction types (interaction.h) that end a shell ride on contact:
/// `INTERACT_DAMAGE`, `INTERACT_CLAM_OR_BUBBA`, `INTERACT_FLAME`,
/// `INTERACT_MR_BLIZZARD`, `INTERACT_TEXT` (signs are solid: the shell
/// bonks off them) and `INTERACT_SHOCK`.
const SHELL_HAZARDS: [u32; 6] = [0x8, 0x2000, 0x0004_0000, 0x0020_0000, 0x0080_0000, 0x0800_0000];
/// `shell_route` scan radius: the whole meadow and the run to its exit.
pub const SHELL_ROUTE_RADIUS: f32 = 3000.0;
/// How far the route's exit may be: a sweep that strays must still find it.
const SHELL_ROUTE_EXIT_RADIUS: f32 = 6000.0;
/// Loose coins beyond the quota before bags stop being worth a contact.
const SHELL_ROUTE_SPARE: usize = 12;
/// Coin-equivalents of one bag contact (five coins, ten frames later, scattered).
const SHELL_ROUTE_BAG_VALUE: f32 = 2.0;
/// Processed stick magnitude of the routed pad off a stack: every raw stick
/// it makes (82 to 85) is in the `Full` band, where the overlay neither
/// brakes nor hops.
const SHELL_ROUTE_FULL_MAG: f32 = 76.0;
/// The same on a stack: raw 66 to 69, under the `Full` band, so the
/// overlay's hop and hold rules fly the shell with the bags.
const SHELL_ROUTE_STACK_MAG: f32 = 60.0;
/// Ground lookahead, air stand-off in frames of travel, and the height
/// at which to allow the overlay's rising-edge hop.
#[derive(Clone, Copy)]
struct StackRide {
    lead: f32,
    /// Frames behind the centre along the facing and across it.
    trail: [f32; 2],
    hop_height: f32,
    /// Turn back for a full segment of pickups even before the quota is covered.
    early_sweep: bool,
    /// Reserve enough forward speed for a short accelerating jump
    /// through the drops when the stack touches down.
    sync: bool,
    waypoint: Option<[f32; 2]>,
}

impl StackRide {
    // Let the stack rise before committing to the heading. Ride its
    // trailing edge, where the previous bursts are coming down.
    const TRAIL: Self = Self {
        lead: 4.0,
        trail: [3.0, 5.0],
        early_sweep: false,
        sync: false,
        waypoint: None,
        hop_height: shell_kin::MARIO_HEIGHT + 0.5 * shell_kin::BAG_HEIGHT,
    };
    const SYNC: Self = Self { sync: true, lead: 3.5, ..Self::TRAIL };
    const SWEEP: Self = Self { early_sweep: true, ..Self::TRAIL };
    // Launch early into the centre of a fast-moving pack.
    const CENTRE: Self = Self { lead: 10.0, trail: [0.0; 2], hop_height: 0.0, ..Self::TRAIL };
}
/// A stack further than this is a coin-route matter, not a tracking one.
const SHELL_STACK_REACH: f32 = 700.0;
/// Frames the routed gen-0 policy plays at most (the GA horizon).
const SHELL_ROUTE_POLICY_FRAMES: usize = 240;
/// Awake bags this close together count as one stack (their contact discs
/// all cover the stack's middle).
const SHELL_STACK_RADIUS: f32 = shell_kin::BAG_CONTACT;
/// `ACT_RIDING_SHELL_JUMP` (sm64.h): the only riding action whose height A controls.
const ACT_RIDING_SHELL_JUMP: u32 = 0x0281_089A;

/// What the Dubins rule asks of the shell's speed in one state.
#[derive(Debug, Clone, Copy, PartialEq)]
pub enum ShellBrake {
    /// Keep the genome's stick.
    None,
    /// On the ground above 24: cut the stick's magnitude (direction kept),
    /// so the shell loses 1 a frame while still turning `0x800` a frame.
    Ground,
    /// In the air: the stick in Mario's facing frame, in units of a full
    /// stick. `fwd` is along the facing (negative pulls back: the air brake),
    /// `side` towards yaw + 90 deg (the strafe).
    Air { fwd: f32, side: f32 },
}
/// Frames over which the air rule closes its gap to the stack along the
/// facing: `v -> stack speed + gap / 8`. At 8 the closing speed sheds 1/8 of
/// itself a frame, within the air brake's 1.85 for gaps the jump can reach.
const SHELL_AIR_CLOSE_FRAMES: f32 = 8.0;
/// The same for the strafe, which has no inertia (10 u/f at once).
const SHELL_AIR_STRAFE_FRAMES: f32 = 3.0;
/// Align the centres of the 60u bag and 160u Mario hitboxes.
const SHELL_HOLD_MARGIN: f32 = 50.0;

/// `Coins::ShellMeadowSweep`: route-independent shell-riding harvest of a dense
/// loose-coin cloud (e.g. SL's duplicated-Moneybag meadow, 100+ live
/// `INTERACT_COIN` objects on the floor). Unlike `Coin::Collect` (nearest
/// single coin, which drifts off the meadow toward strays), it steers to the
/// coin with the most neighbours within `SHELL_SWEEP_NEIGHBOR` (274u), with a
/// mild bonus for coins inside Mario's forward 90 deg turn cone, so the shell
/// sweeps smooth arcs through the cloud.
///
/// Active while Mario rides a shell (`ACT_FLAG_RIDING_SHELL`), `coins < 100`,
/// the course's 100c star is uncollected and `>= SHELL_SWEEP_MIN_COINS` live
/// coins are within `SHELL_SWEEP_RADIUS` (`|dy| <= SHELL_SWEEP_MAX_DY`).
/// `Done` after `+SHELL_SWEEP_GAIN` coins, at `100` coins, or when `< 3` live
/// coins remain in range (after taking at least one). No seeds, no positions:
/// works for any RNG / `gt` / route.
///
/// On the SL return with five reds, keep the sweep available even through
/// sparse patches. A ten-coin pass starting toward the red must recover any
/// extra travel and turn time. From 85 coins the goal is the red itself at 95.
///
/// v136 Dubins brake-turn axis (physics in [`shell_kin`]). The shell turns
/// `0x800` a frame at any speed, so its turn radius is `v / 0.19635`, and a
/// bag is hit within 157u. Above 30.83 u/f the turn circle no longer fits in
/// a bag's contact disc: the shell crosses a stack once and must loop back.
/// The genome's raw stick magnitude selects how the overlay treats speed:
///
/// - `>= SHELL_AUTO_MAG` (96), `Auto`: when [`ShellMeadowSweep::brake_tracking`] says
///   so, on the ground the stick is cut to the brake band (`-1` a frame down
///   to 24, same turn rate). In a shell jump near a stack the stick keeps
///   station on it: the forward part matches the stack's own speed (the bags
///   travel ~12 u/f while they hop) and closes the gap, braking up to `-1.85`
///   a frame with no floor, and the side part strafes onto it.
/// - `SHELL_FULL_MAG..SHELL_AUTO_MAG` (72..96), `Full`: full throttle, never braked.
/// - below 72: the genome's own magnitude, played as it is.
///
/// Every rewritten stick lands under the `Auto` band, so replaying the
/// played pads through the overlay changes nothing. In a shell jump's ascent
/// A is held to intercept the rising stack at its predicted apex.
/// An `Auto` stick also hops (rising-edge A) inside the disc of a stack of
/// five or more once the shell is past 15.4 u/f: the ground cannot brake
/// under 24, the air can, and that hop, brake, land, spiral cycle is how the
/// WR stays on its 24-bag stack at 2 to 15 u/f.
pub struct ShellMeadowSweep {
    level: u16,
    course: i16,
}

impl ShellMeadowSweep {
    pub fn new(b: &St) -> Option<ShellMeadowSweep> {
        if b.coins >= 100 || b.objects.is_none() {
            return None;
        }
        let course = obrrt_core::course_of_level(b.level as u32);
        if !(1..=15).contains(&course) || b.has_star(course, 6) {
            return None;
        }
        Some(ShellMeadowSweep { level: b.level, course })
    }

    fn live_coins(s: &St) -> Vec<[f32; 3]> {
        s.objects()
            .iter()
            .filter(|o| {
                o.interact_type == INTERACT_COIN
                    && o.interact_status & INT_STATUS_INTERACTED == 0
                    && (o.pos[1] - s.pos[1]).abs() <= SHELL_SWEEP_MAX_DY
                    && dist(o.pos, s.pos) <= SHELL_SWEEP_RADIUS
            })
            .map(|o| o.pos)
            .collect()
    }

    fn awake_bag(o: &Obj) -> bool {
        o.bhv_name() == "bhvMoneybag"
            && (MONEYBAG_ACT_MOVE_AROUND..MONEYBAG_ACT_DISAPPEAR).contains(&o.action)
    }

    /// v127: live Moneybags in shell-sweep range (each pops 5 moving yellow coins).
    fn live_bags(s: &St) -> Vec<[f32; 3]> {
        s.objects()
            .iter()
            .filter(|o| {
                Self::awake_bag(o)
                    && (o.pos[1] - s.pos[1]).abs() <= SHELL_SWEEP_MAX_DY
                    && dist(o.pos, s.pos) <= SHELL_SWEEP_RADIUS
            })
            .map(|o| o.pos)
            .collect()
    }

    fn riding(s: &St) -> bool {
        s.action_has(obrrt_core::layout::ACT_FLAG_RIDING_SHELL)
    }

    /// v127: Bag-aware, shell-kinematic densest cluster `(target, neighbours, is_bag)`.
    /// Includes unpopped `bhvMoneybag` (`w = 5.0` until `coins + live_coins >= 105`,
    /// else `1.5`) and penalizes targets behind Mario (`cos < 0.25`) or inside the
    /// Koopa Shell's forbidden turning circle (`R_min = fvel / 0.19635`).
    fn densest_inner(s: &St) -> Option<([f32; 3], usize, bool)> {
        let exit = s.sl_meadow_exit();
        let mut coins = Self::live_coins(s);
        let mut bags = Self::live_bags(s);
        if let Some(red) = exit {
            // Filter before the multi-bag shortcut as well as the density
            // score. A large stack behind us must not win either comparison.
            let ahead = |p: &[f32; 3]| shell_kin::on_return(s.pos, red, *p);
            coins.retain(ahead);
            bags.retain(ahead);
            if s.coins == 93 {
                return Some((red, 1, false));
            }
        }
        if coins.is_empty() && bags.is_empty() {
            return exit.map(|red| (red, 1, false));
        }
        let bag_w: f32 = if exit.is_some() || (s.coins as usize) + coins.len() < 105 { 5.0 } else { 1.5 };
        let r2 = SHELL_SWEEP_NEIGHBOR * SHELL_SWEEP_NEIGHBOR;
        let yaw = (s.yaw as f32) * std::f32::consts::TAU / 65536.0;
        let fwd = [yaw.sin(), yaw.cos()];
        let fvel = (s.vel[0] * s.vel[0] + s.vel[2] * s.vel[2]).sqrt();
        // Shell turn rate is capped at 0x800 (11.25 deg/f = 0.19635 rad/f).
        let r_min = fvel / 0.19635;

        // Before cleanup, prefer a short reachable pass through multiple bags.
        // A loose coin can inherit the same neighbourhood score as a bag even
        // when steering to it would take us past the edge of the pack.
        if bags.len() >= 2 && s.coins + SHELL_SWEEP_GAIN <= 100 {
            let reach = SHELL_SWEEP_NEIGHBOR * 0.5;
            let mut best = None;
            let mut best_rate = 0.0;
            for &c in &bags {
                let (dx, dz) = (c[0] - s.pos[0], c[2] - s.pos[2]);
                let d = dx.hypot(dz);
                if !(1.0..=900.0).contains(&d) {
                    continue;
                }
                let (x, z) = (dx / d, dz / d);
                let lateral = (x * fwd[1] - z * fwd[0]).abs();
                if x * fwd[0] + z * fwd[1] < 0.5 || d < 2.0 * r_min * lateral {
                    continue;
                }
                let hits = bags.iter().filter(|b| {
                    let (bx, bz) = (b[0] - s.pos[0], b[2] - s.pos[2]);
                    let along = bx * x + bz * z;
                    (0.0..=d + reach).contains(&along)
                        && (bx * z - bz * x).abs() <= reach
                        && (b[1] - c[1]).abs() <= reach
                }).count();
                // Charge for turning and one pickup radius of follow-through.
                let rate = hits as f32 / (d + reach + r_min * lateral);
                if hits >= 2 && rate > best_rate {
                    best = Some((c, hits * 5, true));
                    best_rate = rate;
                }
            }
            if best.is_some() {
                return best;
            }
        }

        let score_pt = |c: [f32; 3], is_bag: bool| -> ([f32; 3], usize, bool, f32) {
            let n_coins = coins
                .iter()
                .filter(|o| {
                    let dx = o[0] - c[0];
                    let dz = o[2] - c[2];
                    dx * dx + dz * dz <= r2
                })
                .count();
            let n_bags = bags
                .iter()
                .filter(|o| {
                    let dx = o[0] - c[0];
                    let dz = o[2] - c[2];
                    dx * dx + dz * dz <= r2
                })
                .count();
            let n = n_coins + n_bags * 5;
            let density = n_coins as f32 + n_bags as f32 * bag_w;
            let (dx, dz) = (c[0] - s.pos[0], c[2] - s.pos[2]);
            let d = (dx * dx + dz * dz).sqrt().max(1.0);
            let cos_a = ((dx * fwd[0] + dz * fwd[1]) / d).clamp(-1.0, 1.0);
            // v136: exact turning-circle hole, with the pickup radius.
            let contact = if is_bag { shell_kin::BAG_CONTACT } else { shell_kin::COIN_CONTACT };
            let in_forbidden_turn = fvel >= 20.0
                && d > 100.0
                && shell_kin::in_turn_hole([s.pos[0], s.pos[2]], s.yaw, fvel, [c[0], c[2]], contact);
            let turn_score = if cos_a < 0.25 || in_forbidden_turn { -8.0 } else { 0.5 };
            let detour = exit.map_or(0.0, |red| d + dist(c, red) - dist(s.pos, red));
            let score = density + turn_score - d / 400.0 - detour / SHELL_SWEEP_NEIGHBOR;
            (c, n, is_bag, score)
        };

        coins
            .iter()
            .map(|&c| score_pt(c, false))
            .chain(bags.iter().map(|&b| score_pt(b, true)))
            .max_by(|a, b| a.3.total_cmp(&b.3))
            .map(|(c, n, is_bag, _)| (c, n, is_bag))
    }

    /// Densest coin/bag target `(target, weighted_neighbours)` (kinematic-biased), or `None`.
    #[cfg(test)]
    pub fn densest(s: &St) -> Option<([f32; 3], usize)> {
        Self::densest_inner(s).map(|(c, n, _)| (c, n))
    }

    /// The shell's forward speed (states built without one fall back on the velocity).
    fn speed(s: &St) -> f32 {
        if s.forward_vel != 0.0 { s.forward_vel } else { s.vel[0].hypot(s.vel[2]) }
    }

    /// The nearest awake bag (horizontally) and how many awake bags stack with it.
    fn nearest_stack(s: &St) -> Option<([f32; 3], usize)> {
        Self::nearest_stack_slot(s).map(|(p, n, _)| (p, n))
    }

    /// [`Self::nearest_stack`] with the nearest bag's pool slot.
    fn nearest_stack_slot(s: &St) -> Option<([f32; 3], usize, u16)> {
        let d = |b: &[f32; 3]| (b[0] - s.pos[0]).hypot(b[2] - s.pos[2]);
        let in_range = |o: &&Obj| {
            Self::awake_bag(o) && (o.pos[1] - s.pos[1]).abs() <= SHELL_SWEEP_MAX_DY && dist(o.pos, s.pos) <= SHELL_SWEEP_RADIUS
        };
        let near = s.objects().iter().filter(in_range).min_by(|a, b| d(&a.pos).total_cmp(&d(&b.pos)))?;
        let n = s
            .objects()
            .iter()
            .filter(in_range)
            .filter(|b| (b.pos[0] - near.pos[0]).hypot(b.pos[2] - near.pos[2]) <= SHELL_STACK_RADIUS)
            .count();
        Some((near.pos, n, near.slot))
    }

    /// The median (x, y, z) step since `prev` of the awake bags stacked with
    /// the one in `slot` (within [`SHELL_STACK_RADIUS`] of it): one walker
    /// under a hopping stack must not set the pace. Falls back on the bag's
    /// own step when no neighbour was seen in both frames.
    fn stack_step(s: &St, prev: Option<&St>, slot: u16) -> [f32; 3] {
        let own = Self::bag_step(s, prev, slot);
        let (Some(p), Some(near)) = (prev.filter(|p| p.frame + 1 == s.frame), s.objects().iter().find(|o| o.slot == slot)) else {
            return own;
        };
        let mut steps: Vec<[f32; 3]> = s
            .objects()
            .iter()
            .filter(|o| Self::awake_bag(o) && (o.pos[0] - near.pos[0]).hypot(o.pos[2] - near.pos[2]) <= SHELL_STACK_RADIUS)
            .filter_map(|o| {
                let q = p.objects().iter().find(|q| q.slot == o.slot && Self::awake_bag(q))?;
                Some([o.pos[0] - q.pos[0], o.pos[1] - q.pos[1], o.pos[2] - q.pos[2]])
            })
            .collect();
        if steps.len() < 3 {
            return own;
        }
        let mut median = [0.0f32; 3];
        for (k, m) in median.iter_mut().enumerate() {
            steps.sort_by(|a, b| a[k].total_cmp(&b[k]));
            *m = steps[steps.len() / 2][k];
        }
        median
    }

    /// The (x, y, z) step the bag in `slot` made since `prev`: hopping bags
    /// travel, and a shell that only brakes to a stop is left behind.
    fn bag_step(s: &St, prev: Option<&St>, slot: u16) -> [f32; 3] {
        let find = |st: &St| st.objects().iter().find(|o| o.slot == slot && Self::awake_bag(o)).map(|o| o.pos);
        match (find(s), prev.and_then(find)) {
            (Some(a), Some(b)) if prev.is_some_and(|p| p.frame + 1 == s.frame) => [a[0] - b[0], a[1] - b[1], a[2] - b[2]],
            _ => [0.0; 3],
        }
    }

    /// v136 Dubins speed rule while bags are still wanted (`coins + live < 105`).
    ///
    /// A stack of `n` bags needs `n * POP_CADENCE` frames of contact. One
    /// straight pass gives `2 * 157 / v`, so up to [`shell_kin::dwell_speed`]
    /// no brake is needed. Faster than that:
    ///
    /// - Ground, on a floor that brakes (`normal.y >= 0.95`): brake from the
    ///   latest braking point (`-1` a frame) so the shell meets the stack's
    ///   contact disc at `max(dwell_speed, 24)`. Also brake, above
    ///   [`shell_kin::ORBIT_SPEED`], for any awake bag in a turning circle's
    ///   hole (no turn at this speed touches it).
    /// - Air, a stack of two or more within the jump's reach: keep station
    ///   on it (see [`Self::brake_tracking`]; here the stack is taken as still).
    #[cfg(test)]
    pub fn brake(s: &St) -> ShellBrake {
        Self::brake_tracking(s, None)
    }

    /// The rule of `brake` with the state one frame earlier, which gives the
    /// stack's own step. In the air the shell cannot turn, so the rule is a
    /// stick in the facing frame: forward speed goes to the stack's speed
    /// along the facing plus the gap over [`SHELL_AIR_CLOSE_FRAMES`] (through
    /// `update_air_without_turn`'s `v' = v - 0.35 + 1.5 fwd`), and the strafe
    /// (`10 side` a frame) to the stack's sideways speed plus the offset over
    /// [`SHELL_AIR_STRAFE_FRAMES`]. A rising target caps both times at its apex.
    pub fn brake_tracking(s: &St, prev: Option<&St>) -> ShellBrake {
        if !Self::riding(s) || (s.coins as usize) + Self::live_coins(s).len() >= 105 {
            return ShellBrake::None;
        }
        let v = Self::speed(s);
        let Some((near, n, slot)) = Self::nearest_stack_slot(s) else { return ShellBrake::None };
        let (dx, dz) = (near[0] - s.pos[0], near[2] - s.pos[2]);
        let d = dx.hypot(dz);
        let dwell = shell_kin::dwell_speed(n);
        if s.action & obrrt_core::layout::ACT_FLAG_AIR != 0 {
            let reach = shell_kin::BAG_CONTACT + (12.0 * v.abs()).max(100.0);
            if n < 2 || d > reach {
                return ShellBrake::None;
            }
            let a = s.yaw as f32 * std::f32::consts::TAU / 65536.0;
            // Components along the facing, and towards yaw + 90 deg.
            let frame = |x: f32, z: f32| (x * a.sin() + z * a.cos(), x * a.cos() - z * a.sin());
            let (along, lateral) = frame(dx, dz);
            let step = Self::stack_step(s, prev, slot);
            let (u_along, u_side) = frame(step[0], step[2]);
            // Lead the moving stack by its measured step, closing the
            // residual gap no later than the apex when the stick permits.
            let (frames, _) = shell_kin::bag_apex(near[1], step[1]);
            let horizon = if frames > 0 { frames as f32 } else { f32::INFINITY };
            let want = (u_along + along / SHELL_AIR_CLOSE_FRAMES.min(horizon)).clamp(-16.0, 32.0);
            let drag = if v > 0.35 { 0.35 } else if v < -0.35 { -0.35 } else { v };
            let fwd = ((want - v + drag) / 1.5).clamp(-1.0, 1.0);
            let side = ((u_side + lateral / SHELL_AIR_STRAFE_FRAMES.min(horizon)) / 10.0).clamp(-1.0, 1.0);
            return ShellBrake::Air { fwd, side };
        }
        if v <= shell_kin::MIN_TARGET || s.floor_normal[1] < 0.95 {
            return ShellBrake::None;
        }
        // Latest braking point: at -1 a frame, v -> goal takes (v^2 - goal^2) / 2 units.
        let goal = dwell.max(shell_kin::MIN_TARGET);
        if n >= 2 && v > goal && d - shell_kin::BAG_CONTACT <= (v * v - goal * goal) / 2.0 {
            return ShellBrake::Ground;
        }
        let pos = [s.pos[0], s.pos[2]];
        let engage = 2.0 * shell_kin::r_min(v);
        let hole = v > shell_kin::ORBIT_SPEED
            && Self::live_bags(s).iter().any(|b| {
                (b[0] - pos[0]).hypot(b[2] - pos[1]) <= engage
                    && shell_kin::in_turn_hole(pos, s.yaw, v, [b[0], b[2]], shell_kin::BAG_CONTACT)
            });
        if hole { ShellBrake::Ground } else { ShellBrake::None }
    }

    /// Whether to hop for the air brake: on the ground inside the contact
    /// disc of a stack too big for the ground's slowest pass
    /// (`dwell_speed < 24`, five bags or more), faster than
    /// [`shell_kin::PURSUIT_SPEED`]. From there a turn back at the stack
    /// would leave the disc, and only the air can slow the shell further.
    pub fn hop_brake(s: &St) -> bool {
        if s.action & obrrt_core::layout::ACT_FLAG_AIR != 0
            || !Self::riding(s)
            || (s.coins as usize) + Self::live_coins(s).len() >= 105
        {
            return false;
        }
        let Some((near, n)) = Self::nearest_stack(s) else { return false };
        shell_kin::dwell_speed(n) < shell_kin::MIN_TARGET
            && (near[0] - s.pos[0]).hypot(near[2] - s.pos[2]) <= shell_kin::BAG_CONTACT
            && Self::speed(s) > shell_kin::PURSUIT_SPEED
    }

    /// A missing previous slot or a grounded bag gives no future apex.
    /// In that case retain the height rule for the current contact.
    fn hold_jump(s: &St, prev: Option<&St>) -> Option<bool> {
        if s.action != ACT_RIDING_SHELL_JUMP || s.vel[1] <= 20.0 || (s.coins as usize) + Self::live_coins(s).len() >= 105 {
            return None;
        }
        let (near, n, slot) = Self::nearest_stack_slot(s)?;
        let step = Self::stack_step(s, prev, slot);
        let (frames, y) = shell_kin::bag_apex(near[1], step[1]);
        if n < 2 || (near[0] - s.pos[0]).hypot(near[2] - s.pos[2]) > shell_kin::BAG_CONTACT {
            return None;
        }
        let goal = y - s.pos[1] - SHELL_HOLD_MARGIN;
        Some(if frames > 0 { shell_kin::apex_hold(s.vel[1], frames, goal) > 0 } else { goal > 0.0 })
    }

    /// On the five-red return, reserve three two-coin pickups and the
    /// final yellow. Look for the exit before the local cleanup phase.
    fn route_exit(s: &St) -> Option<[f32; 3]> {
        if s.red_coins != 5 || s.coins > 93 {
            return None;
        }
        s.objects()
            .iter()
            .filter(|o| {
                o.bhv_name() == "bhvRedCoin"
                    && o.interact_status & INT_STATUS_INTERACTED == 0
                    && (o.pos[1] - s.pos[1]).abs() <= 500.0
                    && s.hdist(o.pos) <= SHELL_ROUTE_EXIT_RADIUS
            })
            .map(|o| o.pos)
            .min_by(|a, b| s.hdist(*a).total_cmp(&s.hdist(*b)))
    }

    /// An object as the planner sees it: its measured step since `prev`.
    /// It rests on the floor when its vertical step did not change between
    /// the last two frames (in flight it changes by the gravity each frame).
    fn mote(o: &Obj, prev: Option<&St>, older: Option<&St>, wait: u16) -> Mote {
        fn find<'a>(o: &Obj, st: Option<&'a St>, age: i32) -> Option<&'a Obj> {
            st?.objects().iter().find(|q| q.slot == o.slot && q.bhv == o.bhv && q.timer + age == o.timer)
        }
        let before = find(o, prev, 1);
        let v = before.map_or([0.0; 3], |q| [o.pos[0] - q.pos[0], o.pos[1] - q.pos[1], o.pos[2] - q.pos[2]]);
        let grounded = match (before, find(o, older, 2)) {
            (Some(q), Some(r)) => (v[1] - (q.pos[1] - r.pos[1])).abs() < 0.5 && v[1].abs() < 12.0,
            // No history: loose coins placed by the level sit still.
            _ => o.bhv_name() != "bhvMovingYellowCoin" && o.bhv_name() != "bhvMoneybag",
        };
        Mote { p: o.pos, v, wait, grounded }
    }

    /// The live scene for [`shell_route::steer`]: every loose yellow coin and
    /// awake bag in reach, with the steps they made since `prev`.
    pub fn scene(s: &St, prev: Option<&St>, older: Option<&St>) -> Scene {
        let prev = prev.filter(|p| p.frame + 1 == s.frame);
        let older = older.filter(|p| p.frame + 2 == s.frame);
        let near = |o: &&Obj| (o.pos[1] - s.pos[1]).abs() <= SHELL_SWEEP_MAX_DY && s.hdist(o.pos) <= SHELL_ROUTE_RADIUS;
        let coins: Vec<Mote> = s
            .objects()
            .iter()
            .filter(near)
            .filter(|o| {
                o.interact_type == INTERACT_COIN
                    && o.interact_status & INT_STATUS_INTERACTED == 0
                    && !matches!(o.bhv_name(), "bhvRedCoin" | "bhvBlueCoinJumping" | "bhvHiddenBlueCoin" | "bhvMovingBlueCoin")
            })
            .map(|o| {
                let fresh = o.bhv_name() == "bhvMovingYellowCoin";
                let wait = if fresh { (shell_route::COIN_INTANGIBLE_FRAMES - o.timer).max(0) as u16 } else { 0 };
                Self::mote(o, prev, older, wait)
            })
            .collect();
        let bags: Vec<Mote> = s.objects().iter().filter(near).filter(|o| Self::awake_bag(o)).map(|o| Self::mote(o, prev, older, 0)).collect();
        let samples: Vec<[f32; 3]> = coins.iter().filter(|m| m.grounded).map(|m| m.p).collect();
        let exit = Self::route_exit(s);
        let quota = if exit.is_some() { 93 } else { 100 };
        let need = (quota - s.coins).max(0) as usize;
        // Bags are worth striking while the loose supply does not cover the quota.
        let bag_value = if coins.len() < need + SHELL_ROUTE_SPARE { SHELL_ROUTE_BAG_VALUE } else { 0.0 };
        Scene {
            rider: Rider {
                p: s.pos,
                yaw: s.yaw as i32,
                v: Self::speed(s),
                vy: s.vel[1],
                air: s.action & obrrt_core::layout::ACT_FLAG_AIR != 0,
            },
            floor: Ground::new(s.pos, s.floor_y, s.floor_normal, samples),
            coins,
            bags,
            need,
            exit,
            bag_value,
            hazards: s
                .objects()
                .iter()
                .filter(near)
                .filter(|o| {
                    SHELL_HAZARDS.contains(&o.interact_type) || o.bhv_name() == "bhvMoneybagHidden"
                })
                .map(|o| (o.pos, shell_kin::BAG_CONTACT))
                .collect(),
        }
    }

    /// The nearest stack of [`shell_route::STACK_MIN`] or more awake bags within
    /// [`SHELL_STACK_REACH`]: its centre and its median step since `prev`.
    fn stack_track(s: &St, prev: Option<&St>) -> Option<([f32; 3], [f32; 3])> {
        let (near, n, slot) = Self::nearest_stack_slot(s)?;
        if n < shell_route::STACK_MIN || s.hdist(near) > SHELL_STACK_REACH {
            return None;
        }
        let mates: Vec<[f32; 3]> = s
            .objects()
            .iter()
            .filter(|o| Self::awake_bag(o) && (o.pos[0] - near[0]).hypot(o.pos[2] - near[2]) <= SHELL_STACK_RADIUS)
            .map(|o| o.pos)
            .collect();
        let k = mates.len() as f32;
        let mean = |i: usize| mates.iter().map(|p| p[i]).sum::<f32>() / k;
        Some(([mean(0), mean(1), mean(2)], Self::stack_step(s, prev, slot)))
    }

    /// The Full band suppresses automatic jumps until the pack reaches
    /// the chosen height. In the air yaw is locked, so match the pack's
    /// median velocity and steer towards a point behind its centre.
    fn route_pad(s: &St, prev: Option<&St>, older: Option<&St>, ride: StackRide) -> Option<GamePad> {
        if !Self::riding(s) {
            return None;
        }
        let scene = Self::scene(s, prev, older);
        let air = s.action & obrrt_core::layout::ACT_FLAG_AIR != 0;
        let a = s.yaw as f32 * std::f32::consts::TAU / 65536.0;
        let stack = Self::stack_track(s, prev);
        // Accelerating through a short hop adds about 15 u/f. Launch
        // above 13 to land at speed, but below 18 to avoid the air cap.
        let cloud = ride.sync && scene.burst_cloud();
        if cloud && scene.rider.v >= 13.0 {
            let jump = !air && scene.rider.v < 18.0 && scene.bag_value > 0.0
                && stack.is_some_and(|(p, _)| s.hdist(p) < shell_kin::BAG_CONTACT && p[1] < s.pos[1] + shell_kin::BAG_HEIGHT);
            if air || jump {
                let (x, y) = shell_kin::stick_towards(a, s.cam_yaw, SHELL_ROUTE_FULL_MAG);
                return Some(GamePad::new(if jump { A_BUTTON } else { 0 }, x, y));
            }
        }
        // At speed, release to the ground rollout. Its Full stick
        // vetoes late jumps even if the pack starts rising again.
        let stack = stack.filter(|_| {
            if cloud && scene.rider.v >= 18.0 {
                return false;
            }
            let short = scene.coins.len() < scene.need && !ride.early_sweep;
            scene.bag_value > 0.0 && (air || short || !scene.landing_cloud())
        });
        let (yaw, mag) = match (stack, air) {
            (Some((centre, step)), true) => {
                let frame = |x: f32, z: f32| (x * a.sin() + z * a.cos(), x * a.cos() - z * a.sin());
                let (along, lateral) = frame(centre[0] - s.pos[0], centre[2] - s.pos[2]);
                let (u_along, u_side) = frame(step[0], step[2]);
                let v = Self::speed(s);
                let want = (u_along + (along - ride.trail[0] * u_along) / SHELL_AIR_CLOSE_FRAMES).clamp(-16.0, 32.0);
                // Keep a walking bag's pace on descent. Leave a little
                // stick for forward thrust even during a hard strafe.
                let want = if ride.sync { want.clamp(9.0, 10.0) } else { want };
                let fwd = ((want - v + 0.35) / 1.5).clamp(-1.0, 1.0);
                let side = ((u_side + (lateral - ride.trail[1] * u_side) / SHELL_AIR_STRAFE_FRAMES) / 10.0).clamp(-1.0, 1.0);
                let side = if ride.sync && s.vel[1] < 0.0 { side.clamp(-0.95, 0.95) } else { side };
                // The strafe has no inertia: give it the stick first.
                let fwd = fwd.clamp(-(1.0 - side * side).sqrt(), (1.0 - side * side).sqrt());
                (a + side.atan2(fwd), SHELL_ROUTE_STACK_MAG * fwd.hypot(side).min(1.0).sqrt())
            }
            (Some((centre, step)), false) => {
                // Once the drops fill a horizon, turn across the current
                // stack before takeoff locks yaw.
                let lead = if ride.sync && scene.coins.len() >= shell_route::HORIZON { 0.0 } else { ride.lead };
                let (dx, dz) = (centre[0] + lead * step[0] - s.pos[0], centre[2] + lead * step[2] - s.pos[2]);
                let mag = if centre[1] - s.pos[1] < ride.hop_height {
                    SHELL_ROUTE_FULL_MAG
                } else {
                    SHELL_ROUTE_STACK_MAG
                };
                (dx.atan2(dz), mag)
            }
            (None, true) => (a, SHELL_ROUTE_FULL_MAG),
            (None, false) => (shell_route::steer_via(&scene, ride.waypoint)?.yaw as f32 * std::f32::consts::TAU / 65536.0, SHELL_ROUTE_FULL_MAG),
        };
        let (x, y) = shell_kin::stick_towards(yaw, s.cam_yaw, mag);
        Some(GamePad::new(0, x, y))
    }

    /// The overlay's stick: the genome's, rewritten per [`Self::brake_tracking`]
    /// when its raw magnitude is in the `Auto` band. Returns the stick and
    /// whether it changed.
    fn brake_stick(s: &St, prev: Option<&St>, g: GamePad) -> (i8, i8, bool) {
        let raw = (g.stick_x as f32).hypot(g.stick_y as f32);
        if raw < SHELL_AUTO_MAG {
            return (g.stick_x, g.stick_y, false);
        }
        match Self::brake_tracking(s, prev) {
            ShellBrake::None => (g.stick_x, g.stick_y, false),
            ShellBrake::Ground => {
                let (x, y) = shell_kin::limit_stick(g.stick_x, g.stick_y, shell_kin::BRAKE_MAG);
                (x, y, true)
            }
            ShellBrake::Air { fwd, side } => {
                // intendedMag / 32 = (stickMag / 64)^2, so a fraction m of a
                // full stick is processed magnitude 64 sqrt(m): raw <= 70,
                // under the Auto band.
                let m = fwd.hypot(side).min(1.0);
                let a = s.yaw as f32 * std::f32::consts::TAU / 65536.0;
                let (x, y) = shell_kin::stick_towards(a + side.atan2(fwd), s.cam_yaw, 64.0 * m.sqrt());
                (x, y, true)
            }
        }
    }
}

impl Objective for ShellMeadowSweep {
    fn dense_keep(&self) -> obrrt_core::DenseKeep {
        obrrt_core::DenseKeep::Every { n: 10, air: false }
    }
    fn kind(&self) -> &'static str {
        "Coins::ShellMeadowSweep"
    }
    fn key(&self) -> String {
        format!("ShellMeadowSweep {}", self.course)
    }
    fn obj_weight(&self, _b: &St) -> f64 {
        8.0
    }
    fn base_criteria(&self, s: &St) -> bool {
        s.level == self.level
            && s.coins < 100
            && !s.has_star(self.course, 6)
            && Self::riding(s)
            && (s.sl_meadow_exit().is_some()
                || Self::live_coins(s).len() + Self::live_bags(s).len() * 5 >= SHELL_SWEEP_MIN_COINS)
    }
    fn ga_budget(&self) -> Option<obrrt_core::GaBudget> {
        Some(obrrt_core::GaBudget { population: 16, generations: 5, horizon: 240 })
    }
    /// Credit to the community SL 100c meadow brute-forcer (`sm64_us_gfxtest_260125`)
    /// for projecting the cost of the turn to Red #6 as well as the ride.
    fn eta(&self, s: &St, start: &St, _mem: &mut Mem) -> Eta {
        if s.level != self.level || !s.alive() {
            return Eta::Lost;
        }
        // Leave outward harvest loops on the usual ten-coin cadence.
        let return_red = start.sl_meadow_exit().filter(|red| {
            if start.coins >= 85 {
                return true;
            }
            let (x, z) = (start.yaw as f32 * std::f32::consts::TAU / 65536.).sin_cos();
            (red[0] - start.pos[0]) * x + (red[2] - start.pos[2]) * z > 0.
        });
        let finish = start.coins >= 85 && return_red.is_some();
        if return_red.is_some() && s.red_coins == 5 && s.coins > 93 {
            return Eta::Lost;
        }
        let goal = if finish { 95 } else { (start.coins + SHELL_SWEEP_GAIN).min(100) };
        // Ten yellows in a tight loop can leave the rider facing away
        // from the exit. Continue through the turn until it costs no
        // more to reach the same red than it did at the start of the pass.
        if s.coins >= goal && s.red_coins == 5 && let Some(red) = return_red {
            if !Self::riding(s) {
                return Eta::Lost;
            }
            let extra = shell_route::projected_exit_frames(s.pos, s.yaw, red)
                - shell_route::projected_exit_frames(start.pos, start.yaw, red);
            if extra > 0.0 {
                return Eta::Frames(extra as f64);
            }
        }
        if s.coins >= goal || s.has_star(self.course, 6) {
            return Eta::Done;
        }
        let exit = s.sl_meadow_exit();
        if finish && s.coins == 93 && let Some(red) = exit {
            // At quota the red is the entire remaining trip.
            return Eta::Frames(shell_route::projected_exit_frames(s.pos, s.yaw, red) as f64);
        }
        let live = Self::live_coins(s);
        let cur_bags = Self::live_bags(s).len();
        // Leaving the local scan sphere is not a pop. Count awake bags
        // across the loaded pool for progress, keeping steering local.
        let awake = |st: &St| st.objects().iter().filter(|o| Self::awake_bag(o)).count();
        let start_bags = awake(start);
        let popped = start_bags.saturating_sub(awake(s));
        let need_supply = (s.coins as usize) + live.len() < 105;
        if !finish && start_bags >= 4 && popped >= 4 && need_supply {
            return Eta::Done;
        }
        if !finish && live.len() < 3 && cur_bags == 0 && s.coins > start.coins {
            return Eta::Done;
        }
        if !Self::riding(s) {
            // Fell off / lost the shell mid-sweep.
            return Eta::Lost;
        }
        let bag_credit = if need_supply { popped as f64 * 2.5 } else { 0.0 };
        let owed = ((goal - s.coins) as f64 - bag_credit).max(0.0);
        let travel = match Self::densest_inner(s) {
            Some((c, _, _)) => frames_for(dist(s.pos, c)),
            None => return Eta::Lost,
        };
        // Coins owed (and early bag pops) dominate over re-target jumps.
        let remaining = exit.map_or(0.0, |red| {
            // Before quota, also budget the speed deficit over the next
            // pickup interval. The red lens already separates direction.
            let deficit = (1.0 - s.forward_vel / 56.0).clamp(0.0, 1.0);
            shell_route::projected_exit_frames(s.pos, s.yaw, red) as f64 + deficit as f64 * SHELL_SWEEP_COIN_FRAMES
        });
        // A phase transition is worth one pickup interval, well below
        // the weight of a banked coin. No extra archive dimension.
        let supply_credit = shell_route::potential_tier(s).unwrap_or(0) as f64 * SHELL_SWEEP_COIN_FRAMES;
        Eta::Frames((owed * SHELL_SWEEP_COIN_FRAMES * 8.0 + travel.min(40.0) + remaining - supply_credit).max(0.0))
    }
    fn success_value(&self) -> f64 {
        2.5
    }
    fn needs_objects(&self) -> bool {
        true
    }
    fn steer_target(&self, s: &St) -> Option<[f32; 3]> {
        Self::densest_inner(s).map(|(c, _, is_bag)| {
            // v127: match hopping Moneybag height (+20u) for midair shell jumps.
            if is_bag && c[1] > s.pos[1] + 55.0 {
                [c[0], c[1] + 20.0, c[2]]
            } else {
                c
            }
        })
    }
    /// Vary takeoff and turnback independently. Only spend a third seed
    /// on early release when there is already a cloud to turn back for.
    fn gen0_policies(&self, start: &St) -> Vec<(usize, obrrt_core::PadPolicy)> {
        if !Self::riding(start) {
            return Vec::new();
        }
        let mut rides = vec![StackRide::TRAIL];
        if Self::stack_track(start, None).is_some() {
            let scene = Self::scene(start, None, None);
            if scene.bag_value > 0.0 {
                rides.push(StackRide::CENTRE);
                // Only commit to two hops with enough bags for more
                // than three four-pop stages.
                if scene.bags.len() > shell_route::STACK_MIN * 3 {
                    rides.push(StackRide::SYNC);
                }
                if scene.coins.len() < scene.need && scene.coins.len() >= shell_route::CLOUD_MIN {
                    rides.push(StackRide::SWEEP);
                }
            }
        }
        // Preserve the short forecast for sparse or rapidly moving drops.
        // Give the GA a second, sustained turn when the loose supply can
        // cover the return. Recheck supply on every frame of the policy.
        if start.zone() == (obrrt_core::layout::LEVEL_SL as u16, 1)
            && (40..=92).contains(&start.coins) && start.red_coins == 5
        {
            let scene = Self::scene(start, None, None);
            if scene.exit.is_some() && scene.coins.len() >= scene.need {
                rides.push(StackRide { waypoint: Some([-2000.0, -4400.0]), ..StackRide::TRAIL });
            }
        }
        rides.into_iter().map(|ride| {
            let overlay = self.pad_overlay().expect("the sweep's overlay");
            let policy = obrrt_core::PadPolicy::new(move |traj, played| {
                let Some(s) = traj.last() else { return GamePad::new(0, 0, 0) };
                let prev = traj.len().checked_sub(2).map(|i| &traj[i]);
                let older = traj.len().checked_sub(3).map(|i| &traj[i]);
                match Self::route_pad(s, prev, older, ride) {
                    Some(g) => overlay.pad(traj, played, g),
                    None => GamePad::new(0, 0, 0),
                }
            });
            (SHELL_ROUTE_POLICY_FRAMES, policy)
        }).collect()
    }
    /// Snow taps and facing-relative acceleration from the community SL 100c
    /// meadow brute-forcer (`sm64_us_gfxtest_260125`). Use mutable pad genes
    /// so the ordinary no-button planner remains deterministic. On cf4 snow,
    /// Z (already suppressed while riding) requests one C tap per 24 frames,
    /// directed by the dominant stick axis. B requests full forward thrust.
    fn pad_overlay(&self) -> Option<PadOverlay> {
        use obrrt_core::buttons::{D_CBUTTONS, L_CBUTTONS, R_CBUTTONS, R_TRIG, U_CBUTTONS};
        use obrrt_core::layout::{LEVEL_CCM, LEVEL_SL};
        const CAMERA: u16 = D_CBUTTONS | L_CBUTTONS | R_CBUTTONS | U_CBUTTONS;
        // v128: Koopa-shell meadow overlay.
        // 0) v136: Dubins brake-turn stick and shell-jump A hold (see the type's doc).
        // 1) Never press Z while riding the shell (prevents accidental dismounts).
        // 2) Rising-edge A (midair shell jump) when grounded on the shell near >= 2
        //    hopping bhvMoneybag (> 55u above Mario, <= 450u horizontally) while total
        //    coin supply < 105.
        Some(PadOverlay::keyed(move |traj, played, g| {
            let safe = g.button & !(R_TRIG | CAMERA);
            let Some(s) = traj.last().filter(|s| Self::riding(s)) else {
                return (GamePad::new(safe, g.stick_x, g.stick_y), safe != g.button);
            };
            let mut btn = safe & !Z_TRIG;
            let snow = matches!(s.level as u32, LEVEL_SL | LEVEL_CCM) && s.cam_selection & 4 != 0;
            if snow && g.button & Z_TRIG != 0 && !played.iter().rev().take(23).any(|p| p.button & CAMERA != 0) {
                btn |= if g.stick_x.unsigned_abs() >= g.stick_y.unsigned_abs() {
                    if g.stick_x < 0 { L_CBUTTONS } else { R_CBUTTONS }
                } else if g.stick_y < 0 { D_CBUTTONS } else { U_CBUTTONS };
            }
            let mut keyed = btn != g.button;
            // v136: Dubins brake-turn (Auto band only) and the jump hold.
            let prev = traj.len().checked_sub(2).map(|i| &traj[i]);
            let (stick_x, stick_y, braked) = if snow && g.button & B_BUTTON != 0 {
                btn &= !B_BUTTON;
                let yaw = s.yaw as f32 * std::f32::consts::TAU / 65536.0;
                let (x, y) = shell_kin::stick_towards(yaw, s.cam_yaw, SHELL_ROUTE_FULL_MAG);
                (x, y, true)
            } else {
                Self::brake_stick(s, prev, g)
            };
            keyed |= braked;
            if let Some(hold) = Self::hold_jump(s, prev) {
                btn = if hold { btn | A_BUTTON } else { btn & !A_BUTTON };
                keyed |= btn != g.button;
            }
            if (s.action & obrrt_core::layout::ACT_FLAG_AIR) == 0 {
                let live_coins = Self::live_coins(s).len();
                if (s.coins as usize) + live_coins < 105 {
                    let hopping_near = Self::live_bags(s)
                        .into_iter()
                        .filter(|b| {
                            let dx = b[0] - s.pos[0];
                            let dz = b[2] - s.pos[2];
                            b[1] > s.pos[1] + 55.0 && (dx * dx + dz * dz) <= 450.0 * 450.0
                        })
                        .count();
                    // A shell jump is shorter than a bag's hop: taking off under a
                    // falling stack puts Mario in the air while it lands and rests.
                    let falling = Self::nearest_stack_slot(s).is_some_and(|(_, _, slot)| {
                        prev.is_some_and(|p| p.frame + 1 == s.frame) && Self::stack_step(s, prev, slot)[1] < 0.0
                    });
                    // The Full band is full throttle and nothing else: no hop either.
                    let raw = (g.stick_x as f32).hypot(g.stick_y as f32);
                    let full = (SHELL_FULL_MAG..SHELL_AUTO_MAG).contains(&raw);
                    let hopping_near = if falling || full { 0 } else { hopping_near };
                    // v136: or hop to air-brake over a big stack (Auto sticks only).
                    let hop = (g.stick_x as f32).hypot(g.stick_y as f32) >= SHELL_AUTO_MAG && Self::hop_brake(s);
                    if hopping_near >= 2 || hop {
                        let last_a = played.last().is_some_and(|p| (p.button & A_BUTTON) != 0);
                        if last_a {
                            btn &= !A_BUTTON;
                        } else {
                            btn |= A_BUTTON;
                        }
                        keyed = true;
                    }
                }
            }
            (GamePad::new(btn, stick_x, stick_y), keyed)
        }))
    }
    fn exists_in(&self, s: &St) -> bool {
        s.level == self.level && s.coins < 100 && !s.has_star(self.course, 6)
    }
}

/// `Coins::Spawn100NearStar`: companion-aware 100th-coin spawn positioning at `95..=99` coins.
/// v93: was `90..=99` at weight 18 (`25 tried / 0 met` in `Course_SL`, starving `Coin::Collect`
/// / `Moneybag::DupeOscillate`); now only the last `SPAWN100_SPAN` coins, at weight 6.
/// Targets the live coin source minimizing `frames_for(dist(s, c)) + 0.9 * frames_for(dist(c, comp_pos))`
/// and ranks completion via `done_frames` by proximity to the companion star on dry ground,
/// matching `7310M`'s 95–99c positioning right next to the paired companion star.
/// Coins short of 100 at which `Coins::Spawn100NearStar` starts (one finisher coin / short tour).
pub const SPAWN100_SPAN: i16 = 5;
/// `Coins::Spawn100NearStar` weight (v93: 18 -> 6).
pub const SPAWN100_WEIGHT: f64 = 6.0;

pub struct Spawn100NearStar {
    level: u16,
    area: u8,
    course: i16,
}

impl Spawn100NearStar {
    pub fn new(b: &St) -> Option<Spawn100NearStar> {
        if !crate::extra::missions::twostar::on() || !(100 - SPAWN100_SPAN..100).contains(&b.coins) || b.objects.is_none() {
            return None;
        }
        let course = obrrt_core::course_of_level(b.level as u32);
        if !(1..=15).contains(&course) || b.has_star(course, 6) {
            return None;
        }
        let comp = Self::companion_anchor(b, course)?;
        Self::best_coin_near(b, comp)?;
        Some(Spawn100NearStar { level: b.level, area: b.area, course })
    }

    /// Follow the finish flag until the race is won, then Koopa's reward.
    /// The reward positions are the two entries in sKoopaTheQuickProperties.
    fn koopa_companion(s: &St, course: i16) -> Option<[f32; 3]> {
        let (index, spawn) = match (s.level as u32, s.area, s.act) {
            (LEVEL_BOB, 1, 2) => (1, [3030.0, 4500.0, -4600.0]),
            (LEVEL_THI, 1, 3) => (2, [7100.0, -1300.0, -6000.0]),
            _ => return None,
        };
        if s.has_star(course, index) {
            return None;
        }
        if let Some(reward) = s.objects().iter().find(|o| {
            matches!(o.bhv_name(), "bhvSpawnedStar" | "bhvStarSpawnCoordinates")
                && o.beh_params >> 24 == u32::from(index)
        }) {
            return Some(crate::star::rest_pos(reward));
        }
        let flag = s.objects().iter().find(|o| o.bhv_name() == "bhvKoopaRaceEndpoint")?;
        Some(if flag.value == obrrt_core::KOOPA_RACE_WON { spawn } else { flag.pos })
    }

    /// Nearest uncollected companion star, red-coin anchor, or companion boss/race object in `s`'s area.
    pub fn companion_anchor(s: &St, course: i16) -> Option<[f32; 3]> {
        if let Some(anchor) = Self::koopa_companion(s, course) {
            return Some(anchor);
        }
        let red_star = RedNext::red_star(s);
        let red_unowned = red_star.is_none_or(|(c, i)| !s.has_star(c, i));
        let mut best: Option<([f32; 3], f32)> = None;
        for o in s.objects().iter() {
            let candidate = match o.bhv_name() {
                "bhvStar" | "bhvSpawnedStar" | "bhvStarSpawnCoordinates" => {
                    let idx = (o.beh_params >> 24) as u8;
                    (idx < 6 && !s.has_star(course, idx)).then(|| crate::star::rest_pos(o))
                }
                "bhvHiddenRedCoinStar" | "bhvRedCoinStarMarker" => {
                    let idx = (o.beh_params >> 24) as u8;
                    ((idx < 6 && !s.has_star(course, idx)) || red_unowned).then_some(o.pos)
                }
                "bhvRedCoin" if red_unowned => Some(o.pos),
                "bhvMerryGoRoundBigBoo" | "bhvBalconyBigBoo" | "bhvGhostHuntBigBoo" if o.health > 0 => {
                    let idx = (o.beh_params >> 24) as u8;
                    (idx >= 6 || !s.has_star(course, idx)).then_some(o.pos)
                }
                "bhvKoopa" => {
                    let idx = (o.beh_params >> 24) as u8;
                    (idx >= 6 || !s.has_star(course, idx)).then_some(o.pos)
                }
                _ => None,
            };
            if let Some(p) = candidate {
                let d = dist(s.pos, p);
                if best.is_none_or(|(_, bd)| d < bd) {
                    best = Some((p, d));
                }
            }
        }
        best.map(|(p, _)| p)
    }

    fn best_coin_near(s: &St, comp_pos: [f32; 3]) -> Option<([f32; 3], f64)> {
        let remaining = i32::from(100 - s.coins);
        let travel = |p| frames_for(dist(s.pos, p)) + 0.9 * frames_for(dist(p, comp_pos));
        if (1..=5).contains(&remaining) {
            // Dropped yellow and blue coins can share a behavior. Only a live,
            // tangible coin with enough actual value completes the pickup in one interaction.
            let finisher = s.objects().iter().filter(|o| {
                o.interact_type == INTERACT_COIN
                    && o.value >= remaining
                    && o.intangible_timer == 0
                    && o.interact_status & INT_STATUS_INTERACTED == 0
            }).map(|o| (o.pos, travel(o.pos)))
                .min_by(|a, b| a.1.total_cmp(&b.1));
            if finisher.is_some() {
                return finisher;
            }
        }
        // Keep directing Mario toward reachable coin sources when a single
        // ready coin cannot finish the tour, e.g. an enemy or a coin switch.
        crate::extra::missions::twostar::coin_sources_here(s).into_iter()
            .map(|(p, _)| (p, travel(p)))
            .min_by(|a, b| a.1.total_cmp(&b.1))
    }
}

impl Objective for Spawn100NearStar {
    fn dense_keep(&self) -> obrrt_core::DenseKeep {
        obrrt_core::DenseKeep::Every { n: 15, air: false }
    }
    fn kind(&self) -> &'static str {
        "Coins::Spawn100NearStar"
    }
    fn key(&self) -> String {
        format!("Spawn100NearStar ({}, {})", self.level, self.area)
    }
    fn obj_weight(&self, _b: &St) -> f64 {
        SPAWN100_WEIGHT
    }
    fn base_criteria(&self, s: &St) -> bool {
        s.level == self.level
            && s.area == self.area
            && (100 - SPAWN100_SPAN..100).contains(&s.coins)
            && !s.has_star(self.course, 6)
            && Self::companion_anchor(s, self.course)
                .and_then(|cp| Self::best_coin_near(s, cp))
                .is_some()
    }
    fn ga_budget(&self) -> Option<obrrt_core::GaBudget> {
        Some(obrrt_core::GaBudget { population: 20, generations: 5, horizon: 300 })
    }
    fn eta(&self, s: &St, _start: &St, _mem: &mut Mem) -> Eta {
        if s.level != self.level || !s.alive() {
            return Eta::Lost;
        }
        if s.coins >= 100 || s.has_star(self.course, 6) {
            return Eta::Done;
        }
        let rem = (100 - s.coins).max(1) as f64;
        let travel = Self::companion_anchor(s, self.course)
            .and_then(|cp| Self::best_coin_near(s, cp))
            .map_or(120.0, |(_, sc)| {
                let sc = sc.max(0.0);
                120.0 * sc / (sc + 120.0)
            });
        Eta::Frames(rem * 25.0 + travel)
    }
    fn done_frames(&self, s: &St, _mem: &Mem) -> f64 {
        let air_pen = if (s.action & obrrt_core::layout::ACT_FLAG_AIR) != 0 { 12.0 } else { 0.0 };
        let dist_pen = Self::companion_anchor(s, self.course)
            .map_or(0.0, |cp| (dist(s.pos, cp) as f64 / 40.0).min(120.0));
        dist_pen + air_pen
    }
    fn success_value(&self) -> f64 {
        5.0
    }
    fn needs_objects(&self) -> bool {
        true
    }
    fn steer_target(&self, s: &St) -> Option<[f32; 3]> {
        Self::companion_anchor(s, self.course)
            .and_then(|cp| Self::best_coin_near(s, cp))
            .map(|(p, _)| p)
    }
    fn exists_in(&self, s: &St) -> bool {
        s.level == self.level && s.area == self.area && !s.has_star(self.course, 6)
    }
}

/// Flight-energy invariant for `WingRed::Next`:
/// `E(s, p) = fv^2 / 4 + s.pos[1] - p[1] - 300.0 - 0.05 * dist(s, p)`.
/// Non-negative energy indicates coin `p` is directly reachable in a single flight leg.
pub fn wing_flight_energy(s: &St, p: [f32; 3]) -> f32 {
    let fv = s.forward_vel.max(0.0);
    (fv * fv) * 0.25 + s.pos[1] - p[1] - 300.0 - 0.05 * dist(s.pos, p)
}

/// Wing-flight hitbox center for a red coin at `p`: Mario's flying body center
/// sits ~48 units above `m->pos[1]`, so aiming at `p[1] - 48.0` passes cleanly
/// through the coin hitbox.
fn wing_aim(p: [f32; 3]) -> [f32; 3] {
    [p[0], p[1] - 48.0, p[2]]
}

fn winged_or_cannon(s: &St) -> bool {
    (s.mario_flags & MARIO_WING_CAP) != 0 || s.action == ACT_IN_CANNON
}

/// `WingRed::Next`: wing-cap / cannon red-coin collection objective using the
/// flight-energy invariant `E(s, p)`, hitbox-centered aiming (`p[1] - 48.0`),
/// and HyperFly momentum-aware flight control (`fly_pd`).
pub struct WingRed {
    zone: (u16, u8),
    star: Option<(i16, u8)>,
}

impl WingRed {
    pub fn new(b: &St) -> Option<WingRed> {
        if !winged_or_cannon(b) || !b.objects().iter().any(|o| o.bhv_name() == "bhvRedCoin") {
            return None;
        }
        let star = RedNext::red_star(b);
        if star.is_some_and(|(c, i)| b.has_star(c, i)) {
            return None;
        }
        Some(WingRed { zone: b.zone(), star })
    }

    /// Best remaining red coin by flight energy: prefers energy-reachable coins
    /// (`E(s, p) >= 0`) with shortest flight time, else the coin with highest energy.
    pub fn target_coin(&self, s: &St) -> Option<[f32; 3]> {
        if s.zone() != self.zone {
            return None;
        }
        let speed = s.forward_vel.max(40.0);
        let is_wmotr = s.level as u32 == obrrt_core::layout::LEVEL_WMOTR;
        let max_reach_y = if is_wmotr {
            s.objects()
                .iter()
                .filter(|o| o.bhv_name() == "bhvRedCoin" && wing_flight_energy(s, o.pos) >= 0.0)
                .map(|o| o.pos[1])
                .fold(f32::NEG_INFINITY, f32::max)
        } else {
            f32::NEG_INFINITY
        };
        let mut best_reach: Option<([f32; 3], f32)> = None;
        let mut best_energy: Option<([f32; 3], f32)> = None;
        for o in s.objects().iter().filter(|o| o.bhv_name() == "bhvRedCoin") {
            let p = o.pos;
            let e = wing_flight_energy(s, p);
            if e >= 0.0 {
                let d = dist(s.pos, wing_aim(p));
                let yaw_to = ((p[0] - s.pos[0]).atan2(p[2] - s.pos[2]) * 32768.0 / std::f32::consts::PI) as i32;
                let yaw_err = ((yaw_to - s.yaw as i32) as i16).unsigned_abs() as f32;
                let y_pen = if is_wmotr && max_reach_y.is_finite() {
                    (max_reach_y - p[1]).max(0.0) / 25.0
                } else {
                    0.0
                };
                let t = d / speed + yaw_err / 600.0 + y_pen;
                if best_reach.is_none_or(|(_, bt)| t < bt) {
                    best_reach = Some((p, t));
                }
            }
            if best_energy.is_none_or(|(_, be)| e > be) {
                best_energy = Some((p, e));
            }
        }
        best_reach.or(best_energy).map(|(p, _)| p)
    }
}

impl Objective for WingRed {
    fn dense_keep(&self) -> DenseKeep {
        DenseKeep::Every { n: 5, air: true }
    }
    fn precision(&self) -> Precision {
        Precision::Precise
    }
    fn kind(&self) -> &'static str {
        "WingRed::Next"
    }
    fn stay_in_lane_on_snap(&self, _red_coins: bool) -> bool {
        true
    }
    fn key(&self) -> String {
        format!("WingRed {:?}", self.zone)
    }
    fn obj_weight(&self, _b: &St) -> f64 {
        static W: std::sync::OnceLock<bool> = std::sync::OnceLock::new();
        if *W.get_or_init(|| obrrt_core::flags::var("OBRRT_GOAL_WIDE").is_ok_and(|v| v == "1")) { 28.0 } else { 12.0 }
    }
    fn base_criteria(&self, s: &St) -> bool {
        winged_or_cannon(s)
            && self.target_coin(s).is_some()
            && self.star.is_none_or(|(c, i)| !s.has_star(c, i))
    }
    fn ga_budget(&self) -> Option<GaBudget> {
        Some(GaBudget { population: 24, generations: 5, horizon: 240 })
    }
    fn eta(&self, s: &St, start: &St, _mem: &mut Mem) -> Eta {
        if s.zone() != self.zone || !s.alive() {
            return Eta::Lost;
        }
        if s.red_coins > start.red_coins {
            return Eta::Done;
        }
        let Some(coin) = self.target_coin(s) else { return Eta::Lost };
        let aim = wing_aim(coin);
        let d = dist(s.pos, aim);
        let speed = s.forward_vel.max(40.0);
        let deficit = (-wing_flight_energy(s, coin)).max(0.0);
        Eta::Frames((d / speed) as f64 + (deficit / 25.0) as f64)
    }
    fn start_bias(&self, s: &St) -> f64 {
        -(s.red_coins.clamp(0, 8) as f64) * RED_HAD_BIAS_FRAMES
    }
    fn success_value(&self) -> f64 {
        4.0
    }
    fn needs_objects(&self) -> bool {
        true
    }
    fn steer_target(&self, s: &St) -> Option<[f32; 3]> {
        self.target_coin(s).map(wing_aim)
    }
    fn pad_overlay(&self) -> Option<PadOverlay> {
        let zone = self.zone;
        let star = self.star;
        Some(PadOverlay::keyed(move |traj, played, g| {
            let s = traj.last().unwrap();
            let last_btn = played.last().map_or(0, |p| p.button);
            if s.in_dialog() {
                let btn = if last_btn & A_BUTTON != 0 { B_BUTTON } else { A_BUTTON };
                return (GamePad::new(btn, 0, 0), false);
            }
            if s.action == ACT_FLYING {
                let helper = WingRed { zone, star };
                if let Some(coin) = helper.target_coin(s) {
                    let aim = wing_aim(coin);
                    let dive = wing_flight_energy(s, coin) < 0.0;
                    let eff_aim = if dive && s.forward_vel < 48.0 && (s.pos[1] - s.floor_y) > 350.0 {
                        let a = s.yaw as f32 * std::f32::consts::TAU / 65536.0;
                        [s.pos[0] + 1500.0 * a.sin(), s.pos[1] - 1000.0, s.pos[2] + 1500.0 * a.cos()]
                    } else {
                        aim
                    };
                    let (cx_pd, cy_pd) = fly_pd(s, eff_aim, dive);
                    let cy_gain = if s.forward_vel >= 100.0 { 0.35 } else { 0.5 };
                    let cx = cx_pd + g.stick_x as f32 * 0.5;
                    let cy = cy_pd + g.stick_y as f32 * cy_gain;
                    let (cx, cy) = clamp_fly_stick(cx, cy, s.forward_vel);
                    return (fly_stick_pad(0, cx, cy), true);
                }
            }
            (g, false)
        }))
    }
    fn exists_in(&self, s: &St) -> bool {
        self.base_criteria(s)
    }
}

/// HMC's checkered platform (`bhvPlatformOnTrack`, behParam 0x09A40000 in hmc/script.c, path 4 of
/// sPlatformOnTrackPaths = hmc_seg7_trajectory_0702B86C): it waits for Mario to stand on it for 20 frames, then
/// follows the waypoints below at 10 units a frame (platform_on_track.inc.c, `act_move_along_track`, ~1400
/// frames to the end); if Mario is off it for 150 frames it blinks and resets to waypoint 0.
pub(crate) const HMC_TRACK: [[f32; 3]; 14] = [
    [1272.0, 2000.0, 5120.0],
    [1272.0, 2000.0, 3500.0],
    [1800.0, 2100.0, 3000.0],
    [4100.0, 2100.0, 3000.0],
    [4640.0, 2160.0, 3980.0],
    [5416.0, 2100.0, 3642.0],
    [6720.0, 1950.0, 4440.0],
    [6700.0, 1880.0, 5040.0],
    [6060.0, 1880.0, 5640.0],
    [5440.0, 1850.0, 6200.0],
    [3820.0, 1990.0, 7130.0],
    [1270.0, 1990.0, 7130.0],
    [1272.0, 2000.0, 6000.0],
    [1272.0, 2000.0, 5400.0],
];
const TRACK_SPEED: f64 = 10.0;
/// Standing on it before it starts (`act_wait_for_mario`: oTimer > 20).
const TRACK_WAIT: f64 = 20.0;
/// Blinking out and resetting after Mario got off (150 + 40 blinks).
const TRACK_RESET: f64 = 190.0;
/// A red coin counts as on the track when within this horizontally and 0..TRACK_LIFT above it (a jump from the
/// platform takes it: coin 7 (4640, 2250, 3980) is 90 above waypoint 4, coin 8 (6400, 2090, 5320) is 210 above
/// the leg from waypoint 7 to 8).
const TRACK_NEAR: f32 = 250.0;
const TRACK_LIFT: f32 = 400.0;
/// Done when the platform is this close (along the track) before the coin's nearest point, with Mario on it.
const TRACK_LEAD: f32 = 120.0;

pub(crate) fn track_len() -> Vec<f32> {
    let mut l = vec![0.0];
    for w in HMC_TRACK.windows(2) {
        let n = l.len();
        let h = ((w[1][0] - w[0][0]).powi(2) + (w[1][2] - w[0][2]).powi(2)).sqrt();
        l.push(l[n - 1] + h);
    }
    l
}

/// Position along the track (arc length) of the point nearest `p` horizontally, and that distance and the
/// track's height there.
pub(crate) fn track_project(p: [f32; 3]) -> (f32, f32, f32) {
    let len = track_len();
    let mut best = (0.0, f32::MAX, 0.0);
    for (i, w) in HMC_TRACK.windows(2).enumerate() {
        let (dx, dz) = (w[1][0] - w[0][0], w[1][2] - w[0][2]);
        let l2 = dx * dx + dz * dz;
        let t = (((p[0] - w[0][0]) * dx + (p[2] - w[0][2]) * dz) / l2).clamp(0.0, 1.0);
        let (qx, qz) = (w[0][0] + t * dx, w[0][2] + t * dz);
        let d = ((p[0] - qx).powi(2) + (p[2] - qz).powi(2)).sqrt();
        if d < best.1 {
            best = (len[i] + t * l2.sqrt(), d, w[0][1] + t * (w[1][1] - w[0][1]));
        }
    }
    best
}

/// `RedCoin::Ride` (HMC star 2, "Elevate for 8 Red Coins"): ride the checkered track platform to where it
/// passes the red coins still left. The red coin room's coins 7 and 8 hang over its route and nowhere else is
/// within reach of them: coin 8 at (6400, 2090, 5320) sits on an isolated beam 160 above the platform's leg
/// (6700, 1880, 5040) to (6060, 1880, 5640), reached by standing on the platform for ~900 frames (its route
/// from waypoint 0 is 8.7 k units at 10 a frame; `RedCoin::Next` heads for the nearest coin in a straight line
/// over 240 or 600 frames, i.e. away from the platform, and its states with 6 or 7 coins never boarded it:
/// t1 steps 299-307 and 681-685 ended at 6 to 7 of 8). The ETA is the board (walk to it, 20 frames wait) plus
/// the track distance to the nearest ahead coin; Done: standing on it within `TRACK_LEAD` before that coin
/// (the jump is then `RedCoin::Next`'s, a few frames), or a red coin taken.
pub struct RedRide {
    zone: (u16, u8),
}

impl RedRide {
    pub fn new(b: &St) -> Option<RedRide> {
        if b.level as u32 != obrrt_core::layout::LEVEL_HMC || b.has_star(6, 1) || b.red_coins >= 8 {
            return None;
        }
        let r = RedRide { zone: b.zone() };
        (r.plat(b).is_some() && r.coins(b).next().is_some()).then_some(r)
    }

    fn plat<'a>(&self, s: &'a St) -> Option<&'a Obj> {
        if s.zone() != self.zone {
            return None;
        }
        s.objects().iter().find(|o| o.bhv_name() == "bhvPlatformOnTrack")
    }

    /// Arc positions of the red coins left that the track passes.
    fn coins<'a>(&self, s: &'a St) -> impl Iterator<Item = f32> + 'a {
        s.objects().iter().filter(|o| o.bhv_name() == "bhvRedCoin").filter_map(|o| {
            let (a, d, y) = track_project(o.pos);
            (d < TRACK_NEAR && (0.0..TRACK_LIFT).contains(&(o.pos[1] - y))).then_some(a)
        })
    }

    fn on(&self, s: &St, p: &Obj) -> bool {
        s.floor_obj == Some(p.slot) && ((s.pos[0] - p.pos[0]).powi(2) + (s.pos[2] - p.pos[2]).powi(2)).sqrt() < 400.0
    }

    /// Frames until the platform is `lead` before the nearest coin ahead of it (or, past the last, after it has
    /// reset and come round); with the flag: whether it is already there.
    fn ride(&self, s: &St, p: &Obj) -> (f64, bool) {
        let len = *track_len().last().unwrap();
        let (a, d, _) = track_project(p.pos);
        // A platform off its track (falling at the end) restarts.
        let a = if d < 100.0 { a } else { 0.0 };
        let waiting = if p.action == 1 { TRACK_WAIT } else { 0.0 };
        let mut best: Option<f32> = None;
        for c in self.coins(s) {
            let ahead = c - TRACK_LEAD - a;
            if ahead >= -TRACK_LEAD * 2.0 {
                best = Some(best.map_or(ahead, |b: f32| b.min(ahead)));
            }
        }
        match best {
            Some(ahead) => (waiting + ahead.max(0.0) as f64 / TRACK_SPEED, ahead <= 0.0),
            None => {
                let first = self.coins(s).fold(f32::MAX, f32::min);
                ((len - a) as f64 / TRACK_SPEED + TRACK_RESET + TRACK_WAIT + (first - TRACK_LEAD).max(0.0) as f64 / TRACK_SPEED, false)
            }
        }
    }
}

impl Objective for RedRide {
    /// Dense adds (`OBRRT_DENSE_EVERY=obj`): a state every 15 frames, none mid-arc.
    fn dense_keep(&self) -> obrrt_core::DenseKeep {
        obrrt_core::DenseKeep::Every { n: 15, air: false }
    }
    fn kind(&self) -> &'static str {
        "RedCoin::Ride"
    }
    fn stay_in_lane_on_snap(&self, _red_coins: bool) -> bool {
        true
    }
    fn key(&self) -> String {
        format!("RedRide {:?}", self.zone)
    }
    fn obj_weight(&self, _b: &St) -> f64 {
        // A goal (over OBRRT_GOAL_MIN 20) like RedCoin::Next: the goal focus then builds on the states nearest
        // the platform. At 8 (a stepping stone) the first test (h2, 15 M frames) made 10 attempts in all.
        25.0
    }
    fn base_criteria(&self, s: &St) -> bool {
        !s.has_star(6, 1)
            && self.coins(s).next().is_some()
            && self.plat(s).is_some_and(|p| p.action != 4 && !(self.on(s, p) && self.ride(s, p).1))
    }
    fn ga_budget(&self) -> Option<obrrt_core::GaBudget> {
        Some(obrrt_core::GaBudget { population: 16, generations: 5, horizon: 400 })
    }
    fn eta(&self, s: &St, start: &St, _mem: &mut Mem) -> Eta {
        if s.zone() != self.zone {
            return Eta::Lost;
        }
        if s.alive() && s.red_coins > start.red_coins {
            return Eta::Done;
        }
        let Some(p) = self.plat(s) else { return Eta::Lost };
        let (ride, there) = self.ride(s, p);
        if self.on(s, p) {
            return if there && s.alive() { Eta::Done } else { Eta::Frames(ride) };
        }
        // Not on it: the straight line to the platform (walking distance is wrong there: the mesh has no floor under it, only the
        // pit's far below, so `path_dist` is off by thousands), then the ride.
        Eta::Frames(frames_for(s.dist(p.pos)) + 10.0 + ride)
    }
    fn success_value(&self) -> f64 {
        2.0
    }
    fn needs_objects(&self) -> bool {
        true
    }
    fn arrival(&self, _s: &St) -> obrrt_core::Arrival {
        obrrt_core::Arrival::Stop
    }
    fn steer_target(&self, s: &St) -> Option<[f32; 3]> {
        self.plat(s).map(|p| p.pos)
    }
    fn exists_in(&self, s: &St) -> bool {
        self.base_criteria(s)
    }
}

pub struct CrazyBox {
    id: ObjId,
    zone: (u16, u8),
}

impl CrazyBox {
    pub fn new(b: &St, o: &Obj) -> CrazyBox {
        CrazyBox { id: o.id, zone: b.zone() }
    }

    fn holding(&self, s: &St) -> bool {
        s.held().is_some_and(|h| h.id == self.id)
    }
}

impl Objective for CrazyBox {
    /// Dense adds (`OBRRT_DENSE_EVERY=obj`): collecting and fighting: a state every 15 frames, none mid-arc.
    fn dense_keep(&self) -> obrrt_core::DenseKeep {
        obrrt_core::DenseKeep::Every { n: 15, air: false }
    }
    fn kind(&self) -> &'static str {
        "CrazyBox::Bounce"
    }
    fn key(&self) -> String {
        format!("CrazyBox {:?} {}", self.zone, self.id)
    }
    fn obj_weight(&self, _b: &St) -> f64 {
        1.5
    }
    fn base_criteria(&self, s: &St) -> bool {
        // Free (not mid-throw or dropped), or already in Mario's hands.
        find(s, self.zone, self.id).is_some_and(|o| o.held_state == 0 || self.holding(s)) && (!s.holding || self.holding(s))
    }
    fn ga_budget(&self) -> Option<obrrt_core::GaBudget> {
        Some(obrrt_core::GaBudget { population: 16, generations: 5, horizon: 200 })
    }
    fn eta(&self, s: &St, start: &St, mem: &mut Mem) -> Eta {
        if s.zone() != self.zone {
            return Eta::Lost;
        }
        // Broken by the bounces: gone, Mario stomach-sliding or coins up.
        if gone(s, self.zone, self.id) {
            return if s.action == ACT_STOMACH_SLIDE || s.coins > start.coins { Eta::Done } else { Eta::Lost };
        }
        let Some(o) = find(s, self.zone, self.id) else { return Eta::Lost };
        let vy = s.vel[1] as f64;
        if s.action != ACT_CRAZY_BOX_BOUNCE {
            mem.flags &= !BOUNCING;
            let bounces: f64 = BOUNCE_AIR.iter().sum();
            let grab = if self.holding(s) { 0.0 } else { frames_for(dist(s.pos, o.pos)) + BOX_GRAB_FRAMES };
            return Eta::Frames(grab + BOX_START_FRAMES + bounces);
        }
        // A new bounce: entering the action, or vy kicked up on a landing.
        if mem.flags & BOUNCING == 0 || vy > mem.f[1] + 10.0 {
            mem.f[0] = (mem.f[0] + 1.0).min(3.0);
        }
        mem.flags |= BOUNCING;
        mem.f[1] = vy;
        // This bounce's landing (falling to the floor from vy), then the rest.
        let land = (vy + (vy * vy + 2.0 * GRAVITY * (s.pos[1] - s.floor_y).max(0.0) as f64).sqrt()) / GRAVITY;
        let rest: f64 = BOUNCE_AIR[mem.f[0] as usize..].iter().sum();
        Eta::Frames(land + rest)
    }
    fn success_value(&self) -> f64 {
        1.5
    }
    fn needs_objects(&self) -> bool {
        true
    }
    fn steer_target(&self, s: &St) -> Option<[f32; 3]> {
        find(s, self.zone, self.id).map(|o| o.pos)
    }
    fn steer_button(&self, s: &St) -> u16 {
        // Grab it when close, then bounce on it.
        if self.holding(s) {
            return A_BUTTON;
        }
        match find(s, self.zone, self.id) {
            Some(o) if dist(s.pos, o.pos) < 200.0 => B_BUTTON,
            _ => 0,
        }
    }
    fn exists_in(&self, s: &St) -> bool {
        find(s, self.zone, self.id).is_some()
    }
}

/// `Moneybag::DupeOscillate`: SL (`level == 10`, `area == 1`) Moneybag meadow
/// rapid duplication (`moneybag.inc.c`) while `coins < 100` (unlocking
/// `7310M`'s Igloo-skip Moneybag dupe!). A hidden coin wakes into a
/// `bhvMoneybag` within `400`; with Mario beyond `800` of its home the bag
/// walks home, and within `100` of home it spawns another hidden coin. On
/// that same frame Mario inside `800` flips it back to `MOVE_AROUND`, so the
/// walking bag survives too: each oscillation across the `800u` boundary
/// duplicates a bag (5 coins each). The oscillation is around each bag's
/// `oHome`, not a fixed point.
///
/// Once enough bags exist the same directive switches to harvesting them:
/// a stomp on a Moneybag's top (`INTERACT_BOUNCE_TOP`, health 1) sets
/// `MONEYBAG_ACT_DEATH` and `obj_spawn_yellow_coins(o, 5)`, so each kill is
/// 5 coins and the dupe's bag surplus finally turns into the 100-coin star.
/// This is route-independent: it only reads `bhvMoneybag` actions and the
/// coin count.
pub struct MoneybagDupeOscillate {
    zone: (u16, u8),
}

/// The meadow's original hidden Moneybag, used before one is loaded.
const SL_MONEYBAG_SITE: [f32; 3] = [-2400.0, 1177.0, -4200.0];
/// `moneybag_act_move_around`/`return_home`: Mario within this of home keeps
/// the bag awake (and aborts its walk home).
const WAKE_RADIUS: f32 = 800.0;
/// `moneybag_act_return_home`: within this of home it spawns another hidden coin.
const HOME_RADIUS: f32 = 100.0;
/// Stand-off distance: clearly outside the `800u` wake radius.
const RETREAT: f32 = 950.0;
/// v116 `ShellRingOrbit`: a shell cannot stand still, and the `950u` stand-off
/// costs a `2 x 150u` round trip per oscillation. Riding a shell in the dupe
/// phase Mario instead circles the bag's home right on the wake boundary
/// (3D distance to `oHome`, the game's `d3`): [`RING_OUT`] while the bag has
/// to walk home, [`RING_IN`] on the frame it must be flipped back awake.
const RING_OUT: f32 = 801.1;
const RING_IN: f32 = 798.8;
/// Arc length the orbit target leads Mario by (about 8 frames at shell speed).
const RING_LOOKAHEAD: f32 = 420.0;
/// `moneybag.h` actions of a real Moneybag.
const MONEYBAG_ACT_MOVE_AROUND: i32 = 2;
const MONEYBAG_ACT_RETURN_HOME: i32 = 3;
const MONEYBAG_ACT_DISAPPEAR: i32 = 4;
#[cfg(test)]
const MONEYBAG_ACT_DEATH: i32 = 5;
/// Home-walking speed (`MONEYBAG_JUMP_WALK_HOME`, `oForwardVel = 5`).
const WALK_HOME_SPEED: f32 = 5.0;
/// Live bags that make harvesting worth it. v115: was `4` (a mere 20 coins of
/// potential!) which switched the directive off the dupe the instant four bags
/// existed, so `SL:100c` never got past ~30-40 coins on the US `D_SL = -24`
/// line (`sl_k40_corridor_off_v115_clean`: `SLMeadowLastCoin` never lit up at
/// >= 80c). Dupe until the whole meadow is awake instead.
const HARVEST_MIN_BAGS: usize = 10;
/// Landing on a hopping bag: a jump onto it (~2/3 s), as `Moneybag::Stomp`.
const STOMP_FRAMES: f64 = 20.0;
/// Aim this far above a bag's origin to land on its top hitbox.
const STOMP_AIM_UP: f32 = 120.0;
/// v115: riding a shell into a Moneybag kills it on contact at *ground* height
/// (`ACT_FLAG_RIDING_SHELL` keeps Mario's feet on the bag's top hitbox), so the
/// harvest aim must stay low: aiming `STOMP_AIM_UP` makes the branch jump over
/// the bag and dismount the shell instead of collecting its 5 coins.
const SHELL_HIT_UP: f32 = 20.0;
/// v115: a shell hit needs no hop, so the harvest ETA is the plain dash time.
const SHELL_HIT_FRAMES: f64 = 2.0;
/// Popped coins within this of Mario are grabbed before stomping again.
const HARVEST_COIN_RADIUS: f32 = 600.0;

/// v104: stop duplicating once the 100-coin star is this close (the last coins
/// decide where it spawns: `Coins::Spawn100NearStar` owns them; the meadow is
/// ~10,000u from SL's red-coin star) ...
const DUPE_MAX_COINS: i16 = 95;
/// ... or once this many bags/hidden bags are loaded (JP SL `298/228` tries
/// with 28+ copies alive: the pool, not the coin count, was the limit).
const DUPE_MAX_BAGS: usize = 25;

fn is_moneybag(o: &Obj) -> bool {
    matches!(o.bhv_name(), "bhvMoneybag" | "bhvMoneybagHidden")
}

impl MoneybagDupeOscillate {
    pub fn new(b: &St) -> Option<MoneybagDupeOscillate> {
        if b.level != obrrt_core::layout::LEVEL_SL as u16 || b.area != 1 {
            return None;
        }
        if b.has_star(10, 6) || b.coins >= DUPE_MAX_COINS {
            return None;
        }
        let has_mb = b.objects().iter().any(|o| is_moneybag(o) && dist(b.pos, o.home) < 2500.0);
        (has_mb || dist(b.pos, SL_MONEYBAG_SITE) < 2200.0)
            .then_some(MoneybagDupeOscillate { zone: b.zone() })
    }

    /// Live Moneybags and hidden Moneybag coins.
    fn bags<'a>(&self, s: &'a St) -> impl Iterator<Item = &'a Obj> {
        s.objects().iter().filter(|o| is_moneybag(o))
    }

    fn count(&self, s: &St) -> usize {
        self.bags(s).count()
    }

    /// The home the oscillation is played around: the nearest bag's.
    fn anchor(&self, s: &St) -> [f32; 3] {
        self.bags(s)
            .min_by(|a, b| dist(s.pos, a.home).total_cmp(&dist(s.pos, b.home)))
            .map_or(SL_MONEYBAG_SITE, |o| o.home)
    }

    /// A point `RETREAT` from `anchor`, on Mario's side (so stepping out is short).
    fn outward(&self, s: &St, anchor: [f32; 3]) -> [f32; 3] {
        let d = [s.pos[0] - anchor[0], 0.0, s.pos[2] - anchor[2]];
        let len = (d[0] * d[0] + d[2] * d[2]).sqrt();
        if len < 1.0 {
            return [anchor[0] + RETREAT, anchor[1], anchor[2]];
        }
        [anchor[0] + d[0] / len * RETREAT, anchor[1], anchor[2] + d[2] / len * RETREAT]
    }

    /// v116: whether the tangential [`Self::ring_orbit`] steering applies:
    /// riding a shell in the dupe phase (never while harvesting).
    fn shell_ring(&self, s: &St) -> bool {
        self.riding_shell(s) && !self.harvest(s) && self.count(s) < DUPE_MAX_BAGS
    }

    /// v116 `ShellRingOrbit`: the point [`RING_LOOKAHEAD`] of arc ahead of
    /// Mario on the circle whose 3D distance to `anchor` (at Mario's height)
    /// is `radius`, in the direction Mario is already circling (the sign of
    /// his heading along the tangent; counter-clockwise when heading straight
    /// in or out). Steering is tangential: the radial error is at most the
    /// `RING_OUT - RING_IN` weave instead of a `950u` retreat.
    fn ring_orbit(&self, s: &St, anchor: [f32; 3], radius: f32) -> [f32; 3] {
        let dy = s.pos[1] - anchor[1];
        // Lateral radius giving 3D distance `radius` at Mario's height.
        let lat = (radius * radius - dy * dy).max(100.0 * 100.0).sqrt();
        let (dx, dz) = (s.pos[0] - anchor[0], s.pos[2] - anchor[2]);
        let theta = if dx * dx + dz * dz < 1.0 { 0.0 } else { dx.atan2(dz) };
        let yaw = s.yaw as f32 * std::f32::consts::TAU / 65536.0;
        // Heading . tangent(+theta) = sin(yaw - theta).
        let dir = if (yaw - theta).sin() >= 0.0 { 1.0 } else { -1.0 };
        let a = theta + dir * RING_LOOKAHEAD / lat;
        [anchor[0] + lat * a.sin(), s.pos[1], anchor[2] + lat * a.cos()]
    }

    /// The bag walking home (its action), if any.
    fn returning<'a>(&self, s: &'a St) -> Option<&'a Obj> {
        self.bags(s)
            .filter(|o| o.bhv_name() == "bhvMoneybag" && o.action == MONEYBAG_ACT_RETURN_HOME)
            .min_by(|a, b| dist(s.pos, a.home).total_cmp(&dist(s.pos, b.home)))
    }

    /// Whether a real Moneybag is awake around its home.
    fn awake(&self, s: &St) -> bool {
        self.bags(s).any(|o| {
            o.bhv_name() == "bhvMoneybag"
                && (MONEYBAG_ACT_MOVE_AROUND..MONEYBAG_ACT_DISAPPEAR).contains(&o.action)
        })
    }

    /// Nearest popped coin of the bags (grab it before it despawns).
    fn nearest_coin<'a>(&self, s: &'a St) -> Option<&'a Obj> {
        let anchor = self.anchor(s);
        s.objects()
            .iter()
            .filter(|o| o.interact_type == INTERACT_COIN && dist(o.pos, anchor) < 1200.0)
            .min_by(|a, b| dist(s.pos, a.pos).total_cmp(&dist(s.pos, b.pos)))
    }

    /// Real, tangible, stompable Moneybags (appearing ones have no hitbox yet).
    fn live_bags(&self, s: &St) -> usize {
        self.bags(s)
            .filter(|o| o.bhv_name() == "bhvMoneybag" && (MONEYBAG_ACT_MOVE_AROUND..MONEYBAG_ACT_DISAPPEAR).contains(&o.action))
            .count()
    }

    /// Whether to stop oscillating and harvest: enough live bags that their
    /// 5-coin drops alone could finish the star, or the total potential
    /// (`coins + bags * 5`) already reaches the dupe cut-off.
    ///
    /// v115: the potential test uses [`DUPE_MAX_COINS`] (`95`) rather than
    /// `100`, and the bag floor is [`HARVEST_MIN_BAGS`] (`16`), so a meadow with
    /// only `4` bags (20 coins of potential, `coins = 10` in the measured US
    /// `D_SL = -24` run) keeps duplicating instead of harvesting 20 coins.
    fn harvest(&self, s: &St) -> bool {
        let bags = self.live_bags(s);
        // v127: stop cutting off duping at 17 hidden bags (coins + count*5 >= 95);
        // keep duping on the ring until HARVEST_MIN_BAGS awake OR >= 24 total copies.
        bags > 0 && (bags >= HARVEST_MIN_BAGS || self.count(s) >= 24)
    }

    /// v115: Mario riding a Koopa Shell kills a Moneybag on contact at ground
    /// height (no stomp needed, and never dismounting).
    fn riding_shell(&self, s: &St) -> bool {
        s.action_has(obrrt_core::layout::ACT_FLAG_RIDING_SHELL)
    }

    /// Nearest awake Moneybag to stomp (the harvest target).
    fn stomp_target<'a>(&self, s: &'a St) -> Option<&'a Obj> {
        self.bags(s)
            .filter(|o| o.bhv_name() == "bhvMoneybag" && (MONEYBAG_ACT_MOVE_AROUND..MONEYBAG_ACT_DISAPPEAR).contains(&o.action))
            .min_by(|a, b| dist(s.pos, a.pos).total_cmp(&dist(s.pos, b.pos)))
    }

    /// Nearest coin popped by a killed bag, close enough to grab first.
    fn harvest_coin<'a>(&self, s: &'a St) -> Option<&'a Obj> {
        s.objects()
            .iter()
            .filter(|o| o.interact_type == INTERACT_COIN && dist(s.pos, o.pos) < HARVEST_COIN_RADIUS)
            .min_by(|a, b| dist(s.pos, a.pos).total_cmp(&dist(s.pos, b.pos)))
    }
}

impl Objective for MoneybagDupeOscillate {
    fn dense_keep(&self) -> DenseKeep {
        DenseKeep::Every { n: 10, air: false }
    }
    fn precision(&self) -> Precision {
        Precision::Precise
    }
    fn kind(&self) -> &'static str {
        "Moneybag::DupeOscillate"
    }
    fn key(&self) -> String {
        format!("MoneybagDupeOsc {:?}", self.zone)
    }
    fn obj_weight(&self, _b: &St) -> f64 {
        14.0
    }
    fn base_criteria(&self, s: &St) -> bool {
        s.zone() == self.zone
            && !s.has_star(10, 6)
            && s.coins < DUPE_MAX_COINS
            && (self.count(s) < DUPE_MAX_BAGS || self.harvest(s) || self.bags(s).next().is_some())
            && (self.bags(s).next().is_some() || dist(s.pos, SL_MONEYBAG_SITE) < 2200.0)
    }
    fn ga_budget(&self) -> Option<GaBudget> {
        Some(GaBudget { population: 20, generations: 6, horizon: 280 })
    }
    fn eta(&self, s: &St, start: &St, _mem: &mut Mem) -> Eta {
        if s.zone() != self.zone || !s.alive() {
            return Eta::Lost;
        }
        let gained = (s.coins - start.coins).max(0);
        if s.coins >= 100 {
            return Eta::Done;
        }
        // Harvest phase: once bags are plentiful (or pool is full at >= DUPE_MAX_BAGS),
        // kill bags and collect coins instead of duping more.
        let pool_full = self.count(start) >= DUPE_MAX_BAGS;
        if self.harvest(start) || pool_full {
            // v127: removed 1-frame fake `Done` on any pre-existing `MONEYBAG_ACT_DEATH`;
            // require real coin gain (>=5) or >=3 newly popped live bags.
            let popped = self.live_bags(start).saturating_sub(self.live_bags(s));
            if gained >= 5 || popped >= 3 {
                return Eta::Done;
            }
            if let Some(bag) = self.stomp_target(s) {
                // v115: on a shell the kill is a plain dash (contact at ground
                // height); on foot it is a hop onto the bag's top hitbox.
                let extra = if self.riding_shell(s) {
                    SHELL_HIT_FRAMES
                } else {
                    STOMP_FRAMES
                };
                return Eta::Frames(frames_for(dist(s.pos, bag.pos)) + extra);
            }
            // Pool full but all copies currently hidden: dash into <400u to wake & kill.
            if pool_full {
                return Eta::Frames(frames_for(dist(s.pos, self.anchor(s))) + 12.0);
            }
        }
        if gained >= 10 {
            return Eta::Done;
        }
        // The dupe itself: the walking bag survives AND spawns a hidden coin.
        if self.count(s) > self.count(start) {
            return Eta::Done;
        }
        let anchor = self.anchor(s);
        let away = dist(s.pos, anchor);
        // A bag walking home closes 5u a frame; Mario then dashes across 800.
        if let Some(walk) = self.returning(s) {
            let home = dist(walk.pos, walk.home);
            let dash = frames_for((away - WAKE_RADIUS).max(0.0));
            return Eta::Frames(home as f64 / WALK_HOME_SPEED as f64 + dash + 8.0);
        }
        if self.awake(s) {
            // v116: on a shell the stand-off IS the wake boundary (`RING_OUT`).
            if self.shell_ring(s) {
                return Eta::Frames(frames_for((away - RING_OUT).abs()) + 24.0);
            }
            // Stay outside until it walks home, then step in.
            if away < WAKE_RADIUS + 80.0 {
                return Eta::Frames(frames_for(WAKE_RADIUS + 80.0 - away) + 24.0);
            }
            return Eta::Frames(frames_for((away - RETREAT).max(0.0)) + 30.0);
        }
        Eta::Frames(frames_for(away) + 20.0)
    }
    fn success_value(&self) -> f64 {
        5.0
    }
    fn needs_objects(&self) -> bool {
        true
    }
    fn steer_target(&self, s: &St) -> Option<[f32; 3]> {
        // Harvest phase: grab the coins a killed bag dropped, else line up
        // above the nearest awake bag to stomp it.
        // v127: on a shell while >=8 bags remain and supply <105, keep aiming at
        // bags (matching `eta()`) instead of pulling off onto stray loose coins.
        if self.harvest(s) || self.count(s) >= DUPE_MAX_BAGS {
            let live_coins = s.objects().iter().filter(|o| o.interact_type == INTERACT_COIN).count();
            let focus_bags = self.riding_shell(s) && self.live_bags(s) >= 8 && (s.coins as usize + live_coins) < 105;
            if !focus_bags {
                if let Some(c) = self.harvest_coin(s) {
                    return Some(c.pos);
                }
            }
            if let Some(bag) = self.stomp_target(s) {
                // v115: riding a shell kills the bag at ground height; aiming
                // `STOMP_AIM_UP` would hop over it and dismount.
                let up = if self.riding_shell(s) { SHELL_HIT_UP } else { STOMP_AIM_UP };
                return Some([bag.pos[0], bag.pos[1] + up, bag.pos[2]]);
            }
            if self.count(s) >= DUPE_MAX_BAGS {
                return Some(self.anchor(s));
            }
        }
        if let Some(c) = self.nearest_coin(s) {
            return Some(c.pos);
        }
        // A bag walking home: stay out until it is close enough that dashing in
        // crosses 800 on the frame it reaches home (which spawns the coin and
        // flips it back to MOVE_AROUND, keeping it).
        if let Some(walk) = self.returning(s) {
            let home = dist(walk.pos, walk.home);
            let away = dist(s.pos, walk.home);
            let lead = HOME_RADIUS + WALK_HOME_SPEED * frames_for((away - WAKE_RADIUS).max(0.0)) as f32;
            // v116 `ShellRingOrbit`: weave across the boundary along the ring
            // instead of dashing to the home and back out to `RETREAT`.
            if self.shell_ring(s) {
                return Some(self.ring_orbit(s, walk.home, if home <= lead { RING_IN } else { RING_OUT }));
            }
            return Some(if home <= lead { walk.home } else { self.outward(s, walk.home) });
        }
        let anchor = self.anchor(s);
        // Awake bag inside the wake radius: step out so it can walk home.
        if self.awake(s) && self.shell_ring(s) {
            return Some(self.ring_orbit(s, anchor, RING_OUT));
        }
        if self.awake(s) && dist(s.pos, anchor) < WAKE_RADIUS + 80.0 {
            return Some(self.outward(s, anchor));
        }
        // Wake a hidden coin (within 400) or approach the home.
        self.bags(s)
            .filter(|o| o.bhv_name() == "bhvMoneybagHidden" && o.action == 0)
            .min_by(|a, b| dist(s.pos, a.pos).total_cmp(&dist(s.pos, b.pos)))
            .map(|o| o.pos)
            .or(Some(anchor))
    }
    fn exists_in(&self, s: &St) -> bool {
        self.base_criteria(s)
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::extra::testkit::{obj, st};
    use obrrt_core::fold;

    #[test]
    fn shell_return_filters_both_bag_pass_and_coin_density() {
        let red = [-510., 973., -5176.];
        let bag = [-1700., 973., -5176.];
        let yellow = [-1250., 973., -5176.];
        let mut objects = vec![
            obj("bhvRedCoin", 1, red, 0, 0),
            obj("bhvMoneybag", 2, bag, MONEYBAG_ACT_MOVE_AROUND, 1),
        ];
        // Two reachable bags straight ahead on the wrong side of the turn.
        for i in 3..5 {
            objects.push(obj("bhvMoneybag", i, [-2100., 973., -4450.], MONEYBAG_ACT_MOVE_AROUND, 1));
        }
        for i in 5..18 {
            let p = if i == 5 { yellow } else { [-2600., 973., -5000.] };
            let mut coin = obj("bhvMovingYellowCoin", i, p, 0, 0);
            coin.interact_type = INTERACT_COIN;
            objects.push(coin);
        }
        let mut s = st(10, [-2100., 973., -5176.], objects);
        s.action = RIDE_GROUND;
        s.red_coins = 5;
        s.coins = 59;
        let sweep = ShellMeadowSweep::new(&s).unwrap();
        assert_eq!(sweep.steer_target(&s), Some([-2100., 973., -4450.]));
        s.coins = 60;
        assert_eq!(sweep.steer_target(&s), Some(bag));
        s.coins = 80;
        std::sync::Arc::make_mut(s.objects.as_mut().unwrap())[1].action = MONEYBAG_ACT_DISAPPEAR;
        assert_eq!(sweep.steer_target(&s), Some(yellow));
        s.coins = 93;
        assert_eq!(sweep.steer_target(&s), Some(red));
        std::sync::Arc::make_mut(s.objects.as_mut().unwrap()).truncate(1);
        assert!(sweep.base_criteria(&s));
        s.yaw = 16384;
        let aligned = sweep.eta(&s, &s, &mut Mem::default()).frames();
        s.yaw = -16384;
        let away = sweep.eta(&s, &s, &mut Mem::default()).frames();
        assert!((away - aligned - 16.0).abs() < 1e-5);
        let mut reached = s.clone();
        reached.coins = 95;
        assert!(matches!(sweep.eta(&reached, &s, &mut Mem::default()), Eta::Lost));
        reached.red_coins = 6;
        assert!(matches!(sweep.eta(&reached, &s, &mut Mem::default()), Eta::Done));
        std::sync::Arc::make_mut(s.objects.as_mut().unwrap())[0].interact_status = INT_STATUS_INTERACTED;
        assert!(!sweep.base_criteria(&s));
        assert_eq!(sweep.steer_target(&s), None);
    }

    #[test]
    fn meadow_pass_must_recover_the_turn_to_the_red() {
        let red = obj("bhvRedCoin", 1, [-529., 1050., -5329.], 0, 0);
        let mut start = st(10, [-2222., 1119., -3330.], vec![red]);
        start.action = RIDE_GROUND;
        start.red_coins = 5;
        start.coins = 60;
        start.yaw = -32265;
        let sweep = ShellMeadowSweep::new(&start).unwrap();
        let eta = |s: &St| sweep.eta(s, &start, &mut Mem::default());
        let mut s = start.clone();
        s.coins = 70;
        s.pos = [-2856., 1129., -3552.];
        s.yaw = -8713;
        let away = eta(&s).frames();
        assert!(away.is_finite() && away > 0.);
        let mut outward = start.clone();
        outward.yaw = s.yaw;
        assert!(matches!(sweep.eta(&s, &outward, &mut Mem::default()), Eta::Done));
        s.yaw = 23183;
        assert!(matches!(eta(&s), Eta::Frames(t) if t > 0. && t < away));
        s.pos = [-2100., 1129., -4000.];
        assert!(matches!(eta(&s), Eta::Done));
        s.coins = 94;
        assert!(matches!(eta(&s), Eta::Lost));
    }

    /// Shell harvest: silent off-shell / without a cluster, targets the dense
    /// 10-coin cloud over a lone closer coin, ETA falls per coin, Done at +10.
    #[test]
    fn shell_meadow_sweep_targets_dense_cluster() {
        use obrrt_core::layout::{ACT_FLAG_RIDING_SHELL, LEVEL_SL};
        let coin = |slot: u16, x: f32, z: f32| {
            let mut o = obj("bhvSingleCoinGetsSpawned", slot, [x, 0.0, z], 0, 0);
            o.interact_type = INTERACT_COIN;
            o
        };
        // Lone coin 150u away; a dense 10-coin cloud ~900u away.
        let mut objs = vec![coin(1, 150.0, 0.0)];
        for i in 0..10u16 {
            objs.push(coin(10 + i, 900.0 + (i % 4) as f32 * 40.0, (i / 4) as f32 * 40.0));
        }
        let mut s = st(LEVEL_SL as u32, [0.0; 3], objs.clone());
        s.course = 10;
        s.coins = 40;
        let d = ShellMeadowSweep::new(&s).expect("built in SL below 100c");
        // Not riding: inactive.
        assert!(!d.base_criteria(&s));
        s.action = ACT_FLAG_RIDING_SHELL | 0x0000_0446;
        assert!(d.base_criteria(&s));
        let (tgt, n) = ShellMeadowSweep::densest(&s).unwrap();
        assert!(tgt[0] >= 900.0, "must target the dense cloud, got {tgt:?}");
        assert!(n >= 8, "dense neighbour count {n}");
        assert_eq!(d.steer_target(&s).map(|p| p[0] >= 900.0), Some(true));
        // Too few coins: inactive.
        let mut sparse = s.clone();
        sparse.objects = Some(std::sync::Arc::new(objs[..4].to_vec()));
        assert!(!d.base_criteria(&sparse));
        // 100c collected: inactive.
        let mut done = s.clone();
        done.course_stars[9] |= 1 << 6;
        assert!(!d.base_criteria(&done));
        // ETA falls as coins are collected; Done at +10.
        let mut mem = Mem::default();
        let mut prev = f64::INFINITY;
        for k in 0..10i16 {
            let mut t = s.clone();
            t.coins = 40 + k;
            t.objects = Some(std::sync::Arc::new(objs[..(11 - k as usize).max(7)].to_vec()));
            let e = d.eta(&t, &s, &mut mem).frames();
            assert!(e < prev, "ETA must fall per coin: k={k} {e} !< {prev}");
            prev = e;
        }
        let mut end = s.clone();
        end.coins = 50;
        assert_eq!(d.eta(&end, &s, &mut mem), Eta::Done);
        let mut hundred = s.clone();
        hundred.coins = 96;
        let start96 = hundred.clone();
        hundred.coins = 100;
        assert_eq!(d.eta(&hundred, &start96, &mut mem), Eta::Done);
        // No directive at 100 coins.
        assert!(ShellMeadowSweep::new(&hundred).is_none());
    }

    #[test]
    fn shell_sweep_prefers_reachable_pass_until_cleanup() {
        use obrrt_core::layout::{ACT_FLAG_RIDING_SHELL, LEVEL_SL};
        let mut objects = Vec::new();
        for i in 0..18 {
            let mut coin = obj("bhvSingleCoinGetsSpawned", i, [500.0, 0.0, 600.0], 0, 0);
            coin.interact_type = INTERACT_COIN;
            objects.push(coin);
        }
        for (i, z) in [300.0, 400.0, 500.0, 600.0].into_iter().enumerate() {
            objects.push(obj("bhvMoneybag", 20 + i as u16, [0.0, 0.0, z], MONEYBAG_ACT_MOVE_AROUND, 1));
        }
        let mut s = st(LEVEL_SL as u32, [0.0; 3], objects);
        s.action = ACT_FLAG_RIDING_SHELL;
        s.course = 10;
        s.yaw = 0;
        s.vel = [0.0, 0.0, 50.0];
        s.coins = 88; // already enough loose coins, still a productive pass
        let d = ShellMeadowSweep::new(&s).unwrap();
        assert_eq!(d.steer_target(&s), Some([0.0, 0.0, 500.0]));
        s.coins = 96;
        assert_eq!(d.steer_target(&s), Some([500.0, 0.0, 600.0]));
        s.coins = 10;
        s.yaw = 0x4000;
        assert_eq!(d.steer_target(&s), Some([500.0, 0.0, 600.0]));
        let mut far = s.clone();
        far.pos[0] = 1700.0;
        assert_ne!(d.eta(&far, &s, &mut Mem::default()), Eta::Done);
    }

    #[test]
    fn v127_shell_meadow_sweep_sees_bags_and_avoids_behind_targets() {
        use obrrt_core::layout::{ACT_FLAG_RIDING_SHELL, LEVEL_SL};
        // Cold-start at 0 loose coins with awake Moneybags (like k=42 @ 101,628).
        let bags = vec![
            obj("bhvMoneybag", 1, [0.0, 120.0, 500.0], MONEYBAG_ACT_MOVE_AROUND, 1),
            obj("bhvMoneybag", 2, [40.0, 120.0, 520.0], MONEYBAG_ACT_MOVE_AROUND, 1),
        ];
        let mut s = st(LEVEL_SL as u32, [0.0, 0.0, 0.0], bags);
        s.course = 10;
        s.coins = 10;
        s.vel = [0.0, 0.0, 50.0];
        s.yaw = 0; // +Z forward
        s.action = ACT_FLAG_RIDING_SHELL | 0x0000_0446;
        let d = ShellMeadowSweep::new(&s).expect("built in SL below 100c");
        assert!(d.base_criteria(&s), "must activate on awake Moneybags with 0 loose coins");
        let tgt = d.steer_target(&s).expect("must target hopping bag");
        assert!((tgt[1] - 140.0).abs() < 0.01, "must add +20u midair height aim, got {tgt:?}");

        // Forward coin cluster beats slightly denser cluster directly behind Mario.
        let coin = |slot: u16, x: f32, z: f32| {
            let mut o = obj("bhvSingleCoinGetsSpawned", slot, [x, 0.0, z], 0, 0);
            o.interact_type = INTERACT_COIN;
            o
        };
        let mut objs = Vec::new();
        for i in 0..4u16 {
            objs.push(coin(10 + i, 0.0, 500.0 + i as f32 * 20.0)); // 4 coins ahead
        }
        for i in 0..6u16 {
            objs.push(coin(30 + i, 0.0, -500.0 - i as f32 * 20.0)); // 6 coins behind
        }
        let mut s2 = st(LEVEL_SL as u32, [0.0; 3], objs);
        s2.course = 10;
        s2.coins = 50;
        s2.vel = [0.0, 0.0, 50.0];
        s2.yaw = 0; // +Z forward
        s2.action = ACT_FLAG_RIDING_SHELL | 0x0000_0446;
        let (tgt2, _) = ShellMeadowSweep::densest(&s2).unwrap();
        assert!(tgt2[2] > 0.0, "must prefer forward cluster over behind cluster, got {tgt2:?}");

        // v128: pad_overlay strips Z on shell and triggers rising-edge A near >= 2 hopping bags.
        let ov = d.pad_overlay().expect("ShellMeadowSweep must attach v128 shell overlay");
        let p_z = ov.pad(&[s.clone()], &[], GamePad::new(Z_TRIG, 40, 80));
        assert_eq!(p_z.button & Z_TRIG, 0, "must strip Z to prevent shell dismount");
        assert_eq!((p_z.stick_x, p_z.stick_y), (40, 80), "must preserve genome stick");
        // Move bags within 450u horizontally and >55u vertically -> rising-edge A!
        let mut s_near = s.clone();
        s_near.objects = Some(std::sync::Arc::new(vec![
            obj("bhvMoneybag", 1, [0.0, 120.0, 300.0], MONEYBAG_ACT_MOVE_AROUND, 1),
            obj("bhvMoneybag", 2, [30.0, 140.0, 320.0], MONEYBAG_ACT_MOVE_AROUND, 1),
        ]));
        let p_jump = ov.pad(&[s_near.clone()], &[], GamePad::new(0, 12, 99));
        assert_ne!(p_jump.button & A_BUTTON, 0, "must press A to shell-jump into hopping bags");
        let p_release = ov.pad(&[s_near], &[GamePad::new(A_BUTTON, 12, 99)], GamePad::new(A_BUTTON, 12, 99));
        assert_eq!(p_release.button & A_BUTTON, 0, "must release A on next frame for rising edge");
    }

    #[test]
    fn snow_overlay_masks_camera_toggle_and_spaces_taps() {
        use obrrt_core::buttons::{L_CBUTTONS, R_TRIG};
        let mut s = shell_state(50.0, RIDE_GROUND, &[]);
        let overlay = ShellMeadowSweep::new(&s).unwrap().pad_overlay().unwrap();
        let gene = GamePad::new(Z_TRIG | R_TRIG, -80, 0);
        for level in [10, 5, 9] {
            for cf in [0, 4, 5] {
                s.level = level;
                s.cam_selection = cf;
                let mut played = Vec::new();
                for i in 0..49 {
                    let pad = overlay.pad(std::slice::from_ref(&s), &played, gene);
                    let tap = level != 9 && cf & 4 != 0 && i % 24 == 0;
                    assert_eq!(pad.button, if tap { L_CBUTTONS } else { 0 });
                    played.push(pad);
                }
            }
        }
    }

    /// A riding state in SL at speed `v` along +z with awake bags at `bags`.
    fn shell_state(v: f32, action: u32, bags: &[[f32; 3]]) -> St {
        use obrrt_core::layout::LEVEL_SL;
        let objs = bags.iter().enumerate().map(|(i, &p)| obj("bhvMoneybag", 1 + i as u16, p, MONEYBAG_ACT_MOVE_AROUND, 1)).collect();
        let mut s = st(LEVEL_SL as u32, [0.0; 3], objs);
        s.course = 10;
        s.coins = 10;
        s.yaw = 0;
        s.forward_vel = v;
        s.vel = [0.0, 0.0, v];
        s.action = action;
        s
    }
    #[test]
    fn rising_stack_needs_a_even_when_already_in_contact() {
        // First hop in the US trace, relative to Mario at frame 12.
        let mut now = shell_state(10.0, ACT_RIDING_SHELL_JUMP, &[[0.0, 43.0, 51.0]; 3]);
        let mut prev = shell_state(10.0, ACT_RIDING_SHELL_JUMP, &[[0.0, 18.0, 51.0]; 3]);
        now.frame = 12;
        prev.frame = 11;
        now.vel[1] = 33.0;
        assert_eq!(ShellMeadowSweep::hold_jump(&now, None), Some(false));
        assert_eq!(ShellMeadowSweep::hold_jump(&now, Some(&prev)), Some(true));
        prev.frame = 10;
        assert_eq!(ShellMeadowSweep::hold_jump(&now, Some(&prev)), Some(false));

        // Two frames to apex. The lateral gap needs 9 u/f instead of 6.
        let mut now = shell_state(10.0, ACT_RIDING_SHELL_JUMP, &[[18.0, 43.0, 0.0]; 3]);
        let prev = shell_state(10.0, ACT_RIDING_SHELL_JUMP, &[[18.0, 36.0, 0.0]; 3]);
        now.frame = prev.frame + 1;
        let ShellBrake::Air { side, .. } = ShellMeadowSweep::brake_tracking(&now, Some(&prev)) else { panic!() };
        assert_eq!(side, 0.9);
    }

    const RIDE_GROUND: u32 = 0x2081_0446;
    const RIDE_FALL: u32 = 0x0081_089B;

    /// A loose yellow coin object at `p`.
    fn loose(slot: u16, p: [f32; 3]) -> Obj {
        let mut o = obj("bhvYellowCoin", slot, p, 0, 0);
        o.interact_type = INTERACT_COIN;
        o
    }

    fn raw_mag(g: GamePad) -> f32 {
        (g.stick_x as f32).hypot(g.stick_y as f32)
    }

    /// The scene the planner gets on the SL return: the quota is 93 with
    /// five reds (the sixth makes 95), the exit is the live red, reds and
    /// taken coins are not supply, and snowmen and signs are hazards.
    #[test]
    fn route_scene_quota_exit_and_hazards() {
        let mut taken = loose(3, [200.0, 0.0, 300.0]);
        taken.interact_status = INT_STATUS_INTERACTED;
        let mut red = obj("bhvRedCoin", 4, [1800.0, 40.0, -1200.0], 0, 0);
        red.interact_type = INTERACT_COIN;
        let mut snowman = obj("bhvMrBlizzard", 5, [-600.0, 0.0, 900.0], 0, 0);
        snowman.interact_type = 0x0020_0000;
        let mut sign = obj("bhvMessagePanel", 6, [700.0, 0.0, 100.0], 0, 0);
        sign.interact_type = 0x0080_0000;
        let mut s = shell_state(40.0, RIDE_GROUND, &[[0.0, 0.0, 900.0]]);
        let mut objs = s.objects().to_vec();
        objs.extend([loose(2, [100.0, 0.0, 300.0]), taken, red, snowman, sign]);
        s.objects = Some(std::sync::Arc::new(objs));
        s.coins = 80;
        s.red_coins = 5;
        let scene = ShellMeadowSweep::scene(&s, None, None);
        assert_eq!((scene.need, scene.coins.len(), scene.bags.len()), (13, 1, 1));
        assert_eq!(scene.exit, Some([1800.0, 40.0, -1200.0]));
        assert_eq!(scene.hazards.len(), 2);
        assert!(scene.coins[0].grounded && scene.coins[0].wait == 0);
        // One loose coin for thirteen owed: the bag is worth a pass.
        assert!(scene.bag_value > 0.0);
        // Off SL's five-red return the hundredth coin is the quota, with no exit.
        s.red_coins = 4;
        let scene = ShellMeadowSweep::scene(&s, None, None);
        assert_eq!((scene.need, scene.exit), (20, None));
    }

    /// A fresh burst coin is intangible for ten frames and in flight; its
    /// step comes from the previous frame, its rest from the one before.
    #[test]
    fn route_scene_reads_coin_flight_from_two_frames() {
        let burst = |y: f32, timer: i32, frame: u32| {
            let mut c = obj("bhvMovingYellowCoin", 2, [100.0 + 5.0 * timer as f32, y, 300.0], 0, 0);
            c.interact_type = INTERACT_COIN;
            c.timer = timer;
            let mut s = shell_state(40.0, RIDE_GROUND, &[]);
            s.objects = Some(std::sync::Arc::new(vec![c]));
            s.frame = frame;
            s
        };
        let (older, prev, now) = (burst(50.0, 2, 98), burst(87.0, 3, 99), burst(121.0, 4, 100));
        let m = ShellMeadowSweep::scene(&now, Some(&prev), Some(&older)).coins[0];
        assert_eq!((m.v, m.wait, m.grounded), ([5.0, 34.0, 0.0], 6, false));
        // The same coin sliding along the floor.
        let (older, prev, now) = (burst(0.0, 40, 98), burst(0.0, 41, 99), burst(0.0, 42, 100));
        let m = ShellMeadowSweep::scene(&now, Some(&prev), Some(&older)).coins[0];
        assert_eq!((m.v, m.wait, m.grounded), ([5.0, 0.0, 0.0], 0, true));
    }

    /// Only the early policy enables a hop while the stack is low.
    #[test]
    fn routed_pad_keeps_to_its_stick_bands() {
        let mut s = shell_state(40.0, RIDE_GROUND, &[]);
        s.objects = Some(std::sync::Arc::new((0..8).map(|i| loose(2 + i, [300.0, 0.0, 400.0 + 80.0 * i as f32])).collect()));
        let g = ShellMeadowSweep::route_pad(&s, None, None, StackRide::CENTRE).expect("riding with coins ahead");
        assert!((SHELL_FULL_MAG..SHELL_AUTO_MAG).contains(&raw_mag(g)), "{g:?}");
        assert!(g.stick_x > 0, "coins to +x: {g:?}");
        let d = ShellMeadowSweep::new(&s).unwrap();
        let ov = d.pad_overlay().unwrap();
        assert_eq!(ov.pad(&[s.clone()], &[], g), g, "the overlay leaves a routed pad alone");

        // Twelve bags in one disc ahead and no loose coins: fly with the stack.
        let stack: Vec<[f32; 3]> = (0..12).map(|i| [i as f32, 0.0, 300.0]).collect();
        let on = shell_state(12.0, RIDE_GROUND, &stack);
        let g = ShellMeadowSweep::route_pad(&on, None, None, StackRide::CENTRE).unwrap();
        assert!(raw_mag(g) < SHELL_FULL_MAG, "{g:?}");
        assert!(g.stick_y < 0 && g.stick_x.abs() <= 8, "at the stack, straight ahead: {g:?}");
        // Off the shell there is nothing to route.
        let mut walking = on.clone();
        walking.action = 0x0400_0440;
        assert_eq!(ShellMeadowSweep::route_pad(&walking, None, None, StackRide::CENTRE), None);
        assert!(d.gen0_policies(&walking).is_empty());
        let policies = d.gen0_policies(&on);
        assert_eq!(policies.len(), 2);
        let pad = |i: usize| policies[i].1.pad(std::slice::from_ref(&on), &[]);
        assert!(raw_mag(pad(0)) >= SHELL_FULL_MAG);
        assert_eq!(pad(1), g);
        assert_eq!(d.gen0_policies(&s).len(), 1);
    }

    #[test]
    fn spiral_policy_requires_enough_loose_supply_and_a_live_exit() {
        let mut s = shell_state(50., RIDE_GROUND, &[]);
        s.area = 1;
        s.red_coins = 5;
        s.coins = 80;
        let mut pool = vec![obj("bhvRedCoin", 1, [1800., 40., -1200.], 0, 0)];
        pool.extend((2..15).map(|i| loose(i, [0., 0., 400.])));
        s.objects = Some(std::sync::Arc::new(pool));
        let d = ShellMeadowSweep::new(&s).unwrap();
        assert_eq!(d.gen0_policies(&s).len(), 2);
        for count in [85, 88, 92] {
            s.coins = count;
            assert_eq!(d.gen0_policies(&s).len(), 2);
        }
        for count in [79, 93] {
            s.coins = count;
            assert_eq!(d.gen0_policies(&s).len(), 1);
        }
        s.coins = 80;
        s.red_coins = 6;
        assert_eq!(d.gen0_policies(&s).len(), 1);
    }

    #[test]
    fn early_sweep_stays_down_when_the_stack_rises_over_a_cloud() {
        let mut s = shell_state(24.0, RIDE_GROUND, &[[0.0, 200.0, 100.0]; 8]);
        let mut objects = s.objects().to_vec();
        objects.extend((0..shell_route::CLOUD_MIN).map(|i| loose(20 + i as u16, [200.0, 0.0, 200.0])));
        s.objects = Some(std::sync::Arc::new(objects));
        s.coins = 10;
        let policies = ShellMeadowSweep::new(&s).unwrap().gen0_policies(&s);
        assert_eq!(policies.len(), 3);
        let jump = |i: usize| policies[i].1.pad(std::slice::from_ref(&s), &[]).button & A_BUTTON != 0;
        assert!(jump(0));
        assert!(!jump(2));
    }

    #[test]
    fn small_stack_policies_split_at_takeoff_and_release_when_scattered() {
        let stack = |n, height| shell_state(12.0, RIDE_GROUND, &vec![[0.0, height, 100.0]; n]);
        let low = stack(4, 90.0);
        let d = ShellMeadowSweep::new(&low).unwrap();
        let policies = d.gen0_policies(&low);
        let jumps = |i: usize, state: &St| policies[i].1.pad(std::slice::from_ref(state), &[]).button & A_BUTTON != 0;
        assert!(!jumps(0, &low));
        assert!(jumps(1, &low));
        assert!(jumps(0, &stack(4, 200.0)));
        assert_eq!(d.gen0_policies(&stack(3, 90.0)).len(), 1);
    }

    /// In the air over a stack the routed stick matches the stack's own
    /// travel: a stack flying off to the side is strafed after, one flying
    /// ahead faster than the shell is accelerated after.
    #[test]
    fn routed_pad_flies_with_the_stack() {
        let at = |x: f32, z: f32, frame: u32| {
            let bags: Vec<[f32; 3]> = (0..12).map(|i| [x + i as f32 - 5.5, 60.0, z]).collect();
            let mut s = shell_state(10.0, RIDE_FALL, &bags);
            s.frame = frame;
            s
        };
        // 20 a frame along +z, dead ahead: full forward stick.
        let g = ShellMeadowSweep::route_pad(&at(0.0, 60.0, 100), Some(&at(0.0, 40.0, 99)), None, StackRide::CENTRE).unwrap();
        assert!(g.stick_y < -50 && g.stick_x.abs() <= 8, "{g:?}");
        // 10 a frame towards +x (yaw + 90 deg): the strafe takes the stick.
        let g = ShellMeadowSweep::route_pad(&at(60.0, 0.0, 100), Some(&at(50.0, 0.0, 99)), None, StackRide::CENTRE).unwrap();
        assert!(g.stick_x > 50, "{g:?}");
        assert!(raw_mag(g) < SHELL_FULL_MAG);
    }

    /// The stack hop: taken under a rising stack, not under a falling one
    /// (a shell jump is shorter than a bag's hop), and vetoed by the `Full` band.
    #[test]
    fn stack_hop_is_in_phase_and_the_full_band_vetoes_it() {
        let stack = |y: f32, frame: u32| {
            let bags: Vec<[f32; 3]> = (0..4).map(|i| [i as f32, y, 200.0]).collect();
            let mut s = shell_state(12.0, RIDE_GROUND, &bags);
            s.frame = frame;
            s
        };
        let d = ShellMeadowSweep::new(&stack(100.0, 100)).unwrap();
        let ov = d.pad_overlay().unwrap();
        let a = |traj: &[St], g: GamePad| ov.pad(traj, &[], g).button & A_BUTTON != 0;
        let free = GamePad::new(0, 0, -60);
        let full = GamePad::new(0, 0, -80);
        assert!(a(&[stack(100.0, 100)], free), "no history: the v128 rule");
        assert!(a(&[stack(70.0, 99), stack(100.0, 100)], free), "rising: hop with it");
        assert!(!a(&[stack(130.0, 99), stack(100.0, 100)], free), "falling: wait for it on the ground");
        assert!(!a(&[stack(70.0, 99), stack(100.0, 100)], full), "the Full band never hops");
    }

    /// One walker under a hopping stack does not set the stack's pace.
    #[test]
    fn stack_step_is_the_median_of_the_stack() {
        let at = |dz: f32, frame: u32| {
            let mut bags: Vec<[f32; 3]> = (0..5).map(|i| [10.0 * i as f32, 80.0, 100.0 + dz]).collect();
            bags.push([0.0, 0.0, 60.0]); // the nearest: a walker standing still
            let mut s = shell_state(10.0, RIDE_FALL, &bags);
            s.frame = frame;
            s
        };
        let (prev, now) = (at(0.0, 99), at(20.0, 100));
        let (_, _, slot) = ShellMeadowSweep::nearest_stack_slot(&now).unwrap();
        assert_eq!(ShellMeadowSweep::bag_step(&now, Some(&prev), slot), [0.0; 3]);
        assert_eq!(ShellMeadowSweep::stack_step(&now, Some(&prev), slot), [0.0, 0.0, 20.0]);
    }

    /// v136: the Dubins rule on the ground. Brake for a bag in a turning
    /// circle's hole, and from the latest braking point before a stack too
    /// big for one pass; only on floors that brake, only while bags are wanted.
    #[test]
    fn v136_ground_brake_rule() {
        let r = shell_kin::r_min(50.0);
        // One bag at the right circle's centre: no turn at 50 u/f touches it.
        let hole = shell_state(50.0, RIDE_GROUND, &[[r, 0.0, 0.0]]);
        assert_eq!(ShellMeadowSweep::brake(&hole), ShellBrake::Ground);
        // The same bag straight ahead: reachable, and one touch needs no dwell.
        assert_eq!(ShellMeadowSweep::brake(&shell_state(50.0, RIDE_GROUND, &[[0.0, 0.0, 150.0]])), ShellBrake::None);
        // Under the orbit speed no hole exists.
        for v in [25.0, 30.8] {
            assert_eq!(ShellMeadowSweep::brake(&shell_state(v, RIDE_GROUND, &[[shell_kin::r_min(v), 0.0, 0.0]])), ShellBrake::None);
        }
        // A stack of n bags `z` ahead at speed v.
        let at = |v: f32, n: usize, z: f32| {
            let bags: Vec<[f32; 3]> = (0..n).map(|i| [i as f32, 0.0, z]).collect();
            ShellMeadowSweep::brake(&shell_state(v, RIDE_GROUND, &bags))
        };
        // Three bags need 8 frames of contact: a pass at up to 38.8 u/f gives
        // that, so 35 u/f is left alone and 50 u/f brakes to 38.8 (497u).
        assert_eq!(at(35.0, 3, 150.0), ShellBrake::None);
        assert_eq!(at(50.0, 3, 157.0 + 490.0), ShellBrake::Ground);
        assert_eq!(at(50.0, 3, 157.0 + 510.0), ShellBrake::None);
        // Twenty-four need 65 frames: brake all the way to the floor of 24,
        // from 962u out at 50 u/f and 157 + 324 at 35; at 24 the ground is spent.
        assert_eq!(at(50.0, 24, 157.0 + 950.0), ShellBrake::Ground);
        assert_eq!(at(50.0, 24, 157.0 + 975.0), ShellBrake::None);
        assert_eq!(at(35.0, 24, 157.0 + 320.0), ShellBrake::Ground);
        assert_eq!(at(35.0, 24, 157.0 + 330.0), ShellBrake::None);
        assert_eq!(at(24.0, 24, 50.0), ShellBrake::None);
        // update_shell_speed brakes only where normal.y >= 0.95.
        let mut slope = hole.clone();
        slope.floor_normal = [0.44, 0.9, 0.0];
        assert_eq!(ShellMeadowSweep::brake(&slope), ShellBrake::None);
        // Enough coins already: the bags are not worth slowing for.
        let mut rich = hole.clone();
        rich.coins = 105;
        assert_eq!(ShellMeadowSweep::brake(&rich), ShellBrake::None);
        // Off the shell there is nothing to brake.
        let mut walking = hole.clone();
        walking.action = 0x0400_0440;
        assert_eq!(ShellMeadowSweep::brake(&walking), ShellBrake::None);
    }

    /// v136: the hop that reaches the air brake. Inside a big stack's disc
    /// above the pursuit speed an Auto stick presses A on a rising edge; the
    /// Full band, a small stack, a slow shell or a stack out of contact don't.
    #[test]
    fn v136_hop_brake_trigger() {
        let big: Vec<[f32; 3]> = (0..8).map(|i| [i as f32, 0.0, 100.0]).collect();
        let s = shell_state(20.0, RIDE_GROUND, &big);
        assert!(ShellMeadowSweep::hop_brake(&s));
        let d = ShellMeadowSweep::new(&s).unwrap();
        let ov = d.pad_overlay().unwrap();
        let a = |s: &St, played: &[GamePad], g: GamePad| ov.pad(&[s.clone()], played, g).button & A_BUTTON != 0;
        assert!(a(&s, &[], GamePad::new(0, 0, -127)), "Auto stick hops");
        assert!(!a(&s, &[GamePad::new(A_BUTTON, 0, -127)], GamePad::new(A_BUTTON, 0, -127)), "rising edge only");
        assert!(!a(&s, &[], GamePad::new(0, 0, -80)), "the Full band vetoes the hop");
        let mut slow = s.clone();
        slow.forward_vel = 15.0;
        assert!(!ShellMeadowSweep::hop_brake(&slow), "under 15.4 u/f a turn at the stack stays in its disc");
        assert!(!ShellMeadowSweep::hop_brake(&shell_state(20.0, RIDE_GROUND, &big[..4])), "four bags: one slow pass does it");
        let far: Vec<[f32; 3]> = (0..8).map(|i| [i as f32, 0.0, 200.0]).collect();
        assert!(!ShellMeadowSweep::hop_brake(&shell_state(20.0, RIDE_GROUND, &far)), "not in contact yet");
        let mut air = s.clone();
        air.action = RIDE_FALL;
        assert!(!ShellMeadowSweep::hop_brake(&air));
    }

    /// v136: the brake axis is the genome's raw stick magnitude. `Auto`
    /// sticks are cut to the brake band with their direction kept, `Full` and
    /// explicit sticks pass, and a braked pad replays unchanged.
    #[test]
    fn v136_brake_axis_bands_are_idempotent() {
        let r = shell_kin::r_min(50.0);
        let s = shell_state(50.0, RIDE_GROUND, &[[r, 0.0, 0.0]]);
        let d = ShellMeadowSweep::new(&s).unwrap();
        let ov = d.pad_overlay().unwrap();
        // Auto band (magnitude 127): braked, keyed, direction kept.
        let (p, keyed) = ov.pad_keyed(&[s.clone()], &[], GamePad::new(0, 90, -90));
        assert!(keyed, "a braked frame is a key frame");
        assert_eq!(shell_kin::target_speed(p.stick_x, p.stick_y), shell_kin::MIN_TARGET);
        assert_eq!(shell_kin::target_speed(90, -90), shell_kin::MAX_SPEED);
        assert!(p.stick_x > 0 && p.stick_y < 0 && (p.stick_x as i32 + p.stick_y as i32).abs() <= 1, "{p:?}");
        // One frame of the game's speed update: 50 -> 49 braked, 50 -> 50.24 unbraked.
        assert_eq!(shell_kin::ground_step(50.0, shell_kin::target_speed(p.stick_x, p.stick_y), true), 49.0);
        assert!(shell_kin::ground_step(50.0, shell_kin::target_speed(90, -90), true) > 50.0);
        // Replaying the played pad changes nothing (explicit band).
        let (again, keyed2) = ov.pad_keyed(&[s.clone()], &[p], p);
        assert_eq!((again.stick_x, again.stick_y, keyed2), (p.stick_x, p.stick_y, false));
        // Full band (72..96): the genome's veto, physically full throttle.
        let m = (60.0f32).hypot(60.0);
        assert!((SHELL_FULL_MAG..SHELL_AUTO_MAG).contains(&m));
        assert_eq!(shell_kin::target_speed(SHELL_FULL_MAG as i8, 0), shell_kin::MAX_SPEED);
        let (full, k) = ov.pad_keyed(&[s.clone()], &[], GamePad::new(0, 60, -60));
        assert_eq!((full.stick_x, full.stick_y, k), (60, -60, false));
        // Explicit magnitudes pass, neutral included.
        for g in [(30, -30), (0, 0), (0, 50)] {
            let (e, k) = ov.pad_keyed(&[s.clone()], &[], GamePad::new(0, g.0, g.1));
            assert_eq!((e.stick_x, e.stick_y, k), (g.0, g.1, false));
        }
        // No brake wanted: Auto sticks pass too.
        let free = shell_state(50.0, RIDE_GROUND, &[[0.0, 0.0, 400.0]]);
        let (f, k) = ov.pad_keyed(&[free], &[], GamePad::new(0, 90, -90));
        assert_eq!((f.stick_x, f.stick_y, k), (90, -90, false));
    }

    /// v136: in the air the shell cannot turn and has no speed floor. Near a
    /// stack an Auto stick keeps station: it brakes onto a still stack, holds
    /// a hopping stack's own speed, and strafes onto its side.
    #[test]
    fn v136_air_station_keeping_and_jump_hold() {
        use std::f32::consts::TAU;
        let stack = |x: f32, z: f32| -> Vec<[f32; 3]> { (0..24).map(|_| [x, 40.0, z]).collect() };
        // A still stack 100u ahead, 60u to the +x side (yaw 0: +x is yaw + 90 deg).
        let mut s = shell_state(13.0, ACT_RIDING_SHELL_JUMP, &stack(60.0, 100.0));
        s.cam_yaw = 0x2000;
        let ShellBrake::Air { fwd, side } = ShellMeadowSweep::brake(&s) else { panic!("air rule") };
        // Closing speed 100 / 8 = 12.5: from 13 that is -0.5 + 0.35 drag, over 1.5 a full stick.
        assert!((fwd - (12.5 - 13.0 + 0.35) / 1.5).abs() < 1e-4, "{fwd}");
        assert_eq!(side, 1.0, "60u off: full strafe (10 u/f) towards the stack");
        let d = ShellMeadowSweep::new(&s).unwrap();
        let ov = d.pad_overlay().unwrap();
        let (p, keyed) = ov.pad_keyed(&[s.clone()], &[], GamePad::new(0, 0, 127));
        assert!(keyed);
        // The game's reading of the played stick is that vector, in the facing frame.
        let read = |p: GamePad, s: &St| -> (f32, f32) {
            let (sx, sy, mag) = shell_kin::processed_stick(p.stick_x, p.stick_y);
            let dyaw = sx.atan2(-sy) + (s.cam_yaw as f32 - s.yaw as f32) * TAU / 65536.0;
            let m = (mag / 64.0).powi(2);
            (m * dyaw.cos(), m * dyaw.sin())
        };
        let (c, l) = read(p, &s);
        let norm = fwd.hypot(side);
        assert!((c - fwd / norm).abs() < 0.06 && (l - side / norm).abs() < 0.06, "{c} {l}");
        let v1 = shell_kin::air_step(13.0, c, 1.0);
        assert!(v1 < 13.0 - 0.35 && v1 > 12.4, "eases towards the closing speed: {v1}");
        // The rewritten stick is under the Auto band: replaying it changes nothing.
        assert!((p.stick_x as f32).hypot(p.stick_y as f32) < SHELL_AUTO_MAG);
        let (again, k) = ov.pad_keyed(&[s.clone()], &[p], p);
        assert_eq!((again.stick_x, again.stick_y, k), (p.stick_x, p.stick_y, false));

        // Dead ahead and still: straight back at the full -1.85 while too fast.
        let ahead = shell_state(30.0, RIDE_FALL, &stack(0.0, 100.0));
        assert_eq!(ShellMeadowSweep::brake(&ahead), ShellBrake::Air { fwd: -1.0, side: 0.0 });
        // On the stack at its speed: only the drag is fed back.
        let on = shell_state(0.0, RIDE_FALL, &stack(0.0, 0.0));
        assert_eq!(ShellMeadowSweep::brake(&on), ShellBrake::Air { fwd: 0.0, side: 0.0 });

        // A hopping stack travels (12 u/f along +z here). With the previous
        // frame the rule holds that speed instead of braking to a stop:
        // the measured failure of a plain air brake on the real game.
        let mut prev = shell_state(12.0, RIDE_FALL, &stack(0.0, -12.0));
        prev.frame = 99;
        let now = shell_state(12.0, RIDE_FALL, &stack(0.0, 0.0));
        let ShellBrake::Air { fwd: hold, side: hs } = ShellMeadowSweep::brake_tracking(&now, Some(&prev)) else { panic!() };
        assert!((hold - 0.35 / 1.5).abs() < 1e-4 && hs == 0.0, "holds 12 u/f against the drag: {hold}");
        let ShellBrake::Air { fwd: stop, .. } = ShellMeadowSweep::brake(&now) else { panic!() };
        assert_eq!(stop, -1.0, "without the stack's step it would brake away from it");
        assert!((shell_kin::air_step(12.0, hold, 1.0) - 12.0).abs() < 1e-3);
        // A sideways-moving stack is followed by the strafe.
        let mut prev_side = shell_state(0.0, RIDE_FALL, &stack(-6.0, 0.0));
        prev_side.frame = 99;
        let ShellBrake::Air { side: follow, .. } = ShellMeadowSweep::brake_tracking(&on, Some(&prev_side)) else { panic!() };
        assert!((follow - 0.6).abs() < 1e-4, "{follow}");
        // A stale previous frame is not a velocity.
        prev.frame = 90;
        assert_eq!(ShellMeadowSweep::brake_tracking(&now, Some(&prev)), ShellMeadowSweep::brake(&now));

        // Out of the jump's reach, or a lone bag: the genome's stick.
        assert_eq!(ShellMeadowSweep::brake(&shell_state(5.0, RIDE_FALL, &stack(0.0, 300.0))), ShellBrake::None);
        assert_eq!(ShellMeadowSweep::brake(&shell_state(5.0, RIDE_FALL, &stack(0.0, 50.0)[..1])), ShellBrake::None);
        // The Full band vetoes the air rule as well.
        let (veto, k) = ov.pad_keyed(&[s.clone()], &[], GamePad::new(0, 0, 80));
        assert_eq!((veto.stick_x, veto.stick_y, k), (0, 80, false));

        // Jump hold: rising with the stack's lowest bag still above Mario's hitbox middle.
        let high: Vec<[f32; 3]> = (0..3).map(|i| [20.0 * i as f32, 120.0 + 10.0 * i as f32, 30.0]).collect();
        let mut up = shell_state(10.0, ACT_RIDING_SHELL_JUMP, &high);
        up.vel[1] = 38.0;
        let hold = |s: &St| ov.pad(&[s.clone()], &[], GamePad::new(0, 0, 50)).button & A_BUTTON != 0;
        assert!(hold(&up), "A held while the stack is above the hitbox's middle");
        let mut apex = up.clone();
        apex.vel[1] = 12.0;
        assert!(!hold(&apex), "past vel.y = 20 A no longer shapes the jump");
        let mut level = up.clone();
        level.pos[1] = 80.0;
        assert!(!hold(&level), "the lowest bag is within 50u of Mario's feet: high enough");
        let mut fall = up.clone();
        fall.action = RIDE_FALL;
        assert!(!hold(&fall), "only ACT_RIDING_SHELL_JUMP has a controllable height");
        let mut aside = up.clone();
        aside.pos[0] = 400.0;
        assert!(!hold(&aside), "no stack in horizontal contact");
    }

    /// v136: why speed decides the sweep, in the game's own kinematics. A
    /// shell that passes through a stack's middle and turns back at the max
    /// rate rides a circle through it. At 50 u/f that circle is 509u wide and
    /// spends most of each lap outside the 157u contact disc; at the ground
    /// brake's floor of 24 it is 244u wide; at the pursuit speed it never
    /// leaves. The brake rule's speeds are these thresholds.
    #[test]
    fn v136_turn_back_loop_leaves_the_disc_above_the_pursuit_speed() {
        // Frames in contact over one full max-rate lap from the stack's middle.
        let lap = |v: f32| -> (usize, usize, f32) {
            let (mut x, mut z, mut yaw) = (0.0f32, 0.0f32, 0i32);
            let (mut contact, mut far) = (0, 0.0f32);
            let frames = 0x10000 / shell_kin::TURN_RATE as usize;
            for _ in 0..frames {
                yaw += shell_kin::TURN_RATE;
                let a = yaw as f32 * std::f32::consts::TAU / 65536.0;
                x += v * a.sin();
                z += v * a.cos();
                let d = x.hypot(z);
                far = far.max(d);
                if d < shell_kin::BAG_CONTACT {
                    contact += 1;
                }
            }
            (contact, frames, far)
        };
        let (c50, n, far50) = lap(50.0);
        let (c24, _, far24) = lap(shell_kin::MIN_TARGET);
        let (c15, _, far15) = lap(shell_kin::PURSUIT_SPEED);
        assert_eq!(n, 32, "a lap is 32 frames at 0x800 a frame");
        assert!((far50 - 2.0 * shell_kin::r_min(50.0)).abs() < 3.0 && far50 > 500.0, "{far50}");
        assert!((far24 - 244.0).abs() < 3.0, "{far24}");
        // The 32-gon's width is v / sin(omega / 2), 0.16% over the circle's.
        assert!(far15 < shell_kin::BAG_CONTACT * 1.002, "{far15}");
        assert!(c15 >= n - 1, "at the pursuit speed the lap only grazes the disc's edge ({c15} of {n})");
        assert!(c50 <= 8 && c24 >= 2 * c50 && c24 < n, "contact frames a lap: 50 u/f {c50}, 24 u/f {c24}, of {n}");
        // The rule asks for exactly these: brake to 24 on the ground before a
        // 24-bag stack, then hop for the air brake until under 15.4.
        let stack: Vec<[f32; 3]> = (0..24).map(|i| [i as f32 % 3.0, 0.0, 120.0]).collect();
        assert_eq!(ShellMeadowSweep::brake(&shell_state(50.0, RIDE_GROUND, &stack)), ShellBrake::Ground);
        assert_eq!(ShellMeadowSweep::brake(&shell_state(24.0, RIDE_GROUND, &stack)), ShellBrake::None);
        assert!(ShellMeadowSweep::hop_brake(&shell_state(24.0, RIDE_GROUND, &stack)));
        assert!(matches!(ShellMeadowSweep::brake(&shell_state(24.0, RIDE_FALL, &stack)), ShellBrake::Air { fwd, .. } if fwd < 0.0));
        assert!(!ShellMeadowSweep::hop_brake(&shell_state(shell_kin::PURSUIT_SPEED, RIDE_GROUND, &stack)));
    }

    /// Approach, holding, three bounces (counted in `mem`), broken with the
    /// coins: the ETA falls at each phase change and the end is `Done`.
    #[test]
    fn crazy_box_bounces() {
        let bx = || obj("bhvJumpingBox", 6, [500.0, 0.0, 0.0], 0, 0);
        let mut far = st(9, [0.0; 3], vec![bx()]);
        far.coins = 3;
        let mut held = far.clone();
        held.pos = [500.0, 0.0, 0.0];
        held.held_slot = Some(6);
        held.holding = true;
        let bounce = |vy: f32, y: f32| {
            let mut s = held.clone();
            s.action = ACT_CRAZY_BOX_BOUNCE;
            s.vel[1] = vy;
            s.pos[1] = y;
            s
        };
        let mut broken = st(9, [600.0, 0.0, 0.0], vec![]);
        broken.coins = 8;
        let traj = vec![
            far.clone(),
            held.clone(),
            bounce(41.0, 45.0),
            bounce(-40.0, 5.0),
            bounce(56.0, 60.0),
            bounce(-55.0, 5.0),
            bounce(96.0, 100.0),
            bounce(-95.0, 10.0),
            broken,
        ];
        let c = CrazyBox::new(&far, &far.objects()[0]);
        let (met, etas) = fold(&c, &traj);
        assert_eq!(met, Some(8));
        let f: Vec<f64> = etas[..8].iter().map(|e| e.frames()).collect();
        assert!(f.windows(2).all(|w| w[1] < w[0]), "ETA must fall: {f:?}");
        // Dropped and deleted without coins: lost.
        let gone = st(9, [600.0, 0.0, 0.0], vec![]);
        assert_eq!(fold(&c, &[far, gone]).1[1], Eta::Lost);
    }

    /// HMC's track platform: walk to it, ride it (ETA falls 1 a frame, the wait counted), Done standing on it
    /// 120 before red coin 8's nearest point (6400, 2090, 5320), which sits 210 above the leg 7 -> 8.
    #[test]
    fn red_ride_follows_the_track() {
        use obrrt_core::layout::LEVEL_HMC;
        let coin = |p| obj("bhvRedCoin", 5, p, 0, 0);
        let plat = |p: [f32; 3], act| obj("bhvPlatformOnTrack", 9, p, act, 0);
        let objs = |pl: [f32; 3], act| vec![coin([6400.0, 2090.0, 5320.0]), plat(pl, act)];
        let base = st(LEVEL_HMC, [800.0, 2048.0, 5120.0], objs([1272.0, 2000.0, 5120.0], 1));
        let r = RedRide::new(&base).expect("coin 8 is on the track");
        let at = |pl: [f32; 3], on: bool| {
            let mut s = st(LEVEL_HMC, pl, objs(pl, 2));
            s.pos[1] += 60.0;
            s.floor_obj = on.then_some(9);
            s
        };
        let wait = {
            let mut s = at([1272.0, 2000.0, 5120.0], true);
            s.objects = base.objects.clone();
            s
        };
        let mid = at([4640.0, 2160.0, 3980.0], true);
        let late = at([6700.0, 1880.0, 5040.0], true);
        let there = at([6476.0, 1880.0, 5250.0], true);
        let (a, b, c, d, e) = (
            r.eta(&base, &base, &mut Mem::default()).frames(),
            r.eta(&wait, &base, &mut Mem::default()).frames(),
            r.eta(&mid, &base, &mut Mem::default()).frames(),
            r.eta(&late, &base, &mut Mem::default()).frames(),
            r.eta(&there, &base, &mut Mem::default()),
        );
        assert!(a > b && b > c && c > d, "{a} {b} {c} {d}");
        assert_eq!(e, Eta::Done, "late {d}");
        // Off the platform at the same place is further than on it.
        let off = at([4640.0, 2160.0, 3980.0], false);
        assert!(r.eta(&off, &base, &mut Mem::default()).frames() >= c);
    }

    /// Exact Held-Karp TSP in `RedCoin::Next` chooses the clean perimeter sweep
    /// ending next to the red-coin star marker rather than greedily grabbing the
    /// closer coin next to the star marker and leaving an isolated straggler.
    #[test]
    fn red_next_tsp_sweeps_perimeter_to_star_marker_and_scales_horizon() {
        use obrrt_core::layout::LEVEL_LLL;

        // 5-coin perimeter loop around a puzzle, star marker at the south-east corner (1000, 0, 0).
        // Mario starts near (500, 0, 150):
        //   - Coin E (900, 0, 100) is closer to Mario (~403u) and right next to the star marker,
        //   - Coin A (0, 0, 0) is further (~522u) at the far west end of the perimeter.
        // Greedy nearest would grab E first and backtrack all the way across the puzzle to finish
        // at A (1000u away from the star marker!). Exact TSP starts at A -> B -> C -> D -> E -> Star!
        let star_pos = [1000.0, 0.0, 0.0];
        let coin_a = [0.0, 0.0, 0.0];
        let coin_b = [0.0, 0.0, 600.0];
        let coin_c = [500.0, 0.0, 800.0];
        let coin_d = [900.0, 0.0, 600.0];
        let coin_e = [900.0, 0.0, 100.0];

        let mut objs = vec![
            obj("bhvRedCoin", 1, coin_e, 0, 0),
            obj("bhvRedCoin", 2, coin_d, 0, 0),
            obj("bhvRedCoin", 3, coin_c, 0, 0),
            obj("bhvRedCoin", 4, coin_b, 0, 0),
            obj("bhvRedCoin", 5, coin_a, 0, 0),
            obj("bhvHiddenRedCoinStar", 6, star_pos, 0, 0),
        ];
        objs[5].beh_params = 2 << 24;

        let s_near = st(LEVEL_LLL, [500.0, 0.0, 150.0], objs.clone());
        let r_near = RedNext::new(&s_near).expect("RedNext active with 5 red coins");
        assert_eq!(
            r_near.steer_target(&s_near),
            Some(coin_a),
            "TSP should sweep A -> B -> C -> D -> E -> Star instead of taking nearer coin E first"
        );
        assert_eq!(r_near.ga_budget().unwrap().horizon, 200, "near coin (< 1600u) uses tight horizon 200");

        // When Mario is far from the red-coin cluster (>= 1600u), horizon stays wide (450..=600).
        let s_far = st(LEVEL_LLL, [4000.0, 0.0, 4000.0], objs);
        let r_far = RedNext::new(&s_far).expect("RedNext active when far");
        let h_far = r_far.ga_budget().unwrap().horizon;
        assert!((450..=600).contains(&h_far), "far horizon should be in 450..=600, got {h_far}");
    }

    #[test]
    fn red_next_physics_weight_verticality_velocity_and_portfolio() {
        use obrrt_core::layout::LEVEL_BOB;
        // Two coins equidistant horizontally (400u), one +300u uphill and one -300u downhill.
        // Asymmetric physics-weighted TSP avoids dropping -300u only to climb +600u back up
        // (cost 3300); instead it climbs +300u first then drops -600u (cost 2520)!
        let high = [400.0, 300.0, 0.0];
        let low = [-400.0, -300.0, 0.0];
        let objs = vec![obj("bhvRedCoin", 1, high, 0, 0), obj("bhvRedCoin", 2, low, 0, 0)];
        let s = st(LEVEL_BOB, [0.0, 0.0, 0.0], objs);
        let r = RedNext::new(&s).unwrap();
        assert_eq!(r.steer_target(&s), Some(high), "asymmetric TSP should climb +300 then drop -600 (2520) vs drop -300 then climb +600 (3300)");

        // Velocity alignment: two symmetric coins at (+500, 0, 0) and (-500, 0, 0).
        // Moving fast along +X selects the +X coin via the -6.0 * dot(vel_xz, dir_xz) discount.
        let east = [500.0, 0.0, 0.0];
        let west = [-500.0, 0.0, 0.0];
        let objs_sym = vec![obj("bhvRedCoin", 1, west, 0, 0), obj("bhvRedCoin", 2, east, 0, 0)];
        let mut s_vel = st(LEVEL_BOB, [0.0, 0.0, 0.0], objs_sym);
        s_vel.vel = [40.0, 0.0, 0.0];
        let r_vel = RedNext::new(&s_vel).unwrap();
        assert_eq!(r_vel.steer_target(&s_vel), Some(east));
        // Softmax portfolio emits competitive top-k options.
        let port = RedNext::portfolio(&s_vel);
        assert!(port.len() >= 2, "symmetric coins should yield >=2 portfolio entries, got {}", port.len());
        assert_eq!(port[0].steer_target(&s_vel), Some(east));
        assert_eq!(port[1].steer_target(&s_vel), Some(west));
    }

    #[test]
    fn wing_red_flight_energy_aim_and_done() {
        use obrrt_core::layout::LEVEL_TOTWC;
        let coin_high = [0.0, 1800.0, 1200.0];
        let coin_low = [0.0, 800.0, 1000.0];
        let objs = vec![
            obj("bhvRedCoin", 1, coin_high, 0, 0),
            obj("bhvRedCoin", 2, coin_low, 0, 0),
        ];
        // Without wing cap (and not in cannon): not generated.
        let no_wing = st(LEVEL_TOTWC, [0.0, 1000.0, 0.0], objs.clone());
        assert!(WingRed::new(&no_wing).is_none());

        // With wing cap in flight: generated, targets energy-reachable coin at y - 48.0 hitbox center.
        let mut fly = no_wing.clone();
        fly.mario_flags = MARIO_WING_CAP;
        fly.action = ACT_FLYING;
        fly.forward_vel = 60.0;
        let wr = WingRed::new(&fly).expect("WingRed active when winged");
        assert_eq!(wr.kind(), "WingRed::Next");
        // Energy check: E(fly, coin_low) = 60^2/4 + 1000 - 800 - 300 - 0.05*1020 > 0;
        // E(fly, coin_high) = 900 + 1000 - 1800 - 300 - 0.05*1442 < 0.
        assert!(wing_flight_energy(&fly, coin_low) > 0.0);
        assert!(wing_flight_energy(&fly, coin_high) < 0.0);
        assert_eq!(wr.steer_target(&fly), Some([coin_low[0], coin_low[1] - 48.0, coin_low[2]]));

        // Collecting a red coin marks WingRed Done.
        let mut got = fly.clone();
        got.red_coins = 1;
        assert_eq!(wr.eta(&got, &fly, &mut Mem::default()), Eta::Done);

        // Also triggers in ACT_IN_CANNON even without wing flag.
        let mut cannon = no_wing;
        cannon.action = ACT_IN_CANNON;
        assert!(WingRed::new(&cannon).is_some());
    }

    #[test]
    fn red_chain2_targets_two_coins_and_completes() {
        use obrrt_core::layout::LEVEL_BOB;
        let c1 = [300.0, 0.0, 0.0];
        let c2 = [500.0, 0.0, 0.0];
        let c3 = [2000.0, 0.0, 0.0];
        let objs = vec![
            obj("bhvRedCoin", 1, c1, 0, 0),
            obj("bhvRedCoin", 2, c2, 0, 0),
            obj("bhvRedCoin", 3, c3, 0, 0),
        ];
        let start = st(LEVEL_BOB, [0.0, 0.0, 0.0], objs.clone());
        let rc2 = RedChain2::new(&start).expect("RedChain2 active with >=2 red coins");
        assert_eq!(rc2.kind(), "RedCoin::Chain2");
        assert_eq!(rc2.steer_target(&start), Some(c1));

        // 1 red coin gained: still active, ETA drops, not Done yet.
        let mut mid = st(LEVEL_BOB, c1, vec![obj("bhvRedCoin", 2, c2, 0, 0), obj("bhvRedCoin", 3, c3, 0, 0)]);
        mid.red_coins = 1;
        let e0 = rc2.eta(&start, &start, &mut Mem::default()).frames();
        let e1 = rc2.eta(&mid, &start, &mut Mem::default()).frames();
        assert!(e1 < e0, "1-coin progress must reduce RedChain2 ETA: {e0} -> {e1}");

        // 2 red coins gained: Done!
        let mut done = st(LEVEL_BOB, c2, vec![obj("bhvRedCoin", 3, c3, 0, 0)]);
        done.red_coins = 2;
        assert_eq!(rc2.eta(&done, &start, &mut Mem::default()), Eta::Done);
    }

    #[test]
    fn cluster_tour_ranks_dense_coin_cluster_and_completes() {
        use obrrt_core::layout::LEVEL_WF;
        let mut sw = obj("bhvBlueCoinSwitch", 1, [1200.0, 0.0, 0.0], 0, 0);
        let mut h1 = obj("bhvHiddenBlueCoin", 2, [1250.0, 0.0, 0.0], 1, 0);
        let mut h2 = obj("bhvHiddenBlueCoin", 3, [1300.0, 0.0, 0.0], 1, 0);
        let mut h3 = obj("bhvHiddenBlueCoin", 4, [1350.0, 0.0, 0.0], 1, 0);
        let mut h4 = obj("bhvHiddenBlueCoin", 5, [1400.0, 0.0, 0.0], 1, 0);
        let mut y1 = obj("bhvYellowCoin", 6, [0.0, 0.0, 600.0], 0, 0);
        y1.interact_type = INTERACT_COIN;
        y1.value = 1;
        sw.action = 0;
        h1.action = 1;
        h2.action = 1;
        h3.action = 1;
        h4.action = 1;
        let start = st(LEVEL_WF, [0.0, 0.0, 0.0], vec![sw, h1, h2, h3, h4, y1]);
        let tour = ClusterTour { level: LEVEL_WF as u16, course: 2 };
        assert!(tour.base_criteria(&start));
        // 20-coin BlueSwitch cluster beats lone 1-coin yellow coin.
        let tgt = tour.steer_target(&start).unwrap();
        assert!((tgt[0] - 1200.0).abs() < 10.0, "expected BlueSwitch cluster, got {tgt:?}");
        // Collecting 1 coin strictly decreases ETA even if best_cluster jumps far away!
        let e0 = tour.eta(&start, &start, &mut Mem::default()).frames();
        let mut far_coin = obj("bhvYellowCoin", 7, [6000.0, 0.0, 0.0], 0, 0);
        far_coin.interact_type = INTERACT_COIN;
        far_coin.value = 1;
        let mut after_one = st(LEVEL_WF, [0.0, 0.0, 0.0], vec![far_coin]);
        after_one.coins = 1;
        let e1 = tour.eta(&after_one, &start, &mut Mem::default()).frames();
        assert!(e1 < e0, "collecting 1 coin must reduce ClusterTour ETA even on far cluster jump: {e0} -> {e1}");

        let mut done = start.clone();
        done.coins = 5;
        assert_eq!(tour.eta(&done, &start, &mut Mem::default()), Eta::Done);
    }

    #[test]
    fn spawn100_near_star_prefers_coin_near_companion_and_ranks_ground_close() {
        use obrrt_core::layout::LEVEL_JRB;
        let mut comp = obj("bhvHiddenRedCoinStar", 1, [2000.0, 0.0, 0.0], 0, 0);
        comp.beh_params = 3 << 24; // JRB S4 red-coin star
        let mut c_near_mario = obj("bhvYellowCoin", 2, [-600.0, 0.0, 0.0], 0, 0);
        c_near_mario.interact_type = INTERACT_COIN;
        c_near_mario.value = 1;
        let mut c_near_star = obj("bhvYellowCoin", 3, [1900.0, 0.0, 0.0], 0, 0);
        c_near_star.interact_type = INTERACT_COIN;
        c_near_star.value = 1;

        let mut s = st(LEVEL_JRB, [0.0, 0.0, 0.0], vec![comp, c_near_mario, c_near_star]);
        s.course = 3;
        s.coins = 98;
        let sp = Spawn100NearStar { level: LEVEL_JRB as u16, area: 1, course: 3 };
        assert!(sp.base_criteria(&s));
        // c_near_star (dist=1900 + 0.9*100 = 1990) strictly beats c_near_mario (dist=600 + 0.9*2600 = 2940)!
        let tgt = sp.steer_target(&s).unwrap();
        assert!((tgt[0] - 1900.0).abs() < 1.0, "expected coin near companion star, got {tgt:?}");

        let mut close_ground = s.clone();
        close_ground.pos = [1950.0, 0.0, 0.0];
        close_ground.coins = 100;
        let mut far_air = s.clone();
        far_air.pos = [-600.0, 200.0, 0.0];
        far_air.action = obrrt_core::layout::ACT_FLAG_AIR;
        far_air.coins = 100;
        assert_eq!(sp.eta(&close_ground, &s, &mut Mem::default()), Eta::Done);
        assert!(sp.done_frames(&close_ground, &Mem::default()) < sp.done_frames(&far_air, &Mem::default()));
    }

    #[test]
    fn spawn100_uses_live_coin_value_and_the_race_finish() {
        for (level, course, act, flag_pos, spawn) in [
            (LEVEL_THI, 13, 3, [7400.0, -1537.0, -6300.0], [7100.0, -1300.0, -6000.0]),
            (LEVEL_BOB, 1, 2, [3304.0, 4242.0, -4603.0], [3030.0, 4500.0, -4600.0]),
        ] {
            let flag = obj("bhvKoopaRaceEndpoint", 1, flag_pos, 0, 0);
            let mut yellow = obj("bhvMovingYellowCoin", 2, flag_pos, 0, 0);
            yellow.pos[0] += 40.0;
            yellow.interact_type = INTERACT_COIN;
            yellow.value = 1;
            let mut blue = yellow.clone();
            blue.slot = 3;
            blue.pos[0] += 160.0;
            blue.value = 5;
            let mut racer = obj("bhvKoopa", 4, flag_pos, 0, 0);
            racer.pos[0] -= 5.0;
            let mut s = st(level, flag_pos, vec![flag.clone(), racer.clone(), yellow.clone(), blue.clone()]);
            s.course = course;
            s.act = act;
            s.coins = 95;
            let directive = Spawn100NearStar { level: level as u16, area: 1, course };
            assert_eq!(Spawn100NearStar::companion_anchor(&s, course), Some(flag_pos));
            assert!(directive.base_criteria(&s));
            assert_eq!(directive.steer_target(&s), Some(blue.pos));

            let mut won = flag;
            won.value = obrrt_core::KOOPA_RACE_WON;
            s.objects = Some(std::sync::Arc::new(vec![won, racer, yellow.clone()]));
            assert_eq!(Spawn100NearStar::companion_anchor(&s, course), Some(spawn));
            assert_eq!(directive.steer_target(&s), Some(yellow.pos), "normal collect-and-return");
            s.coins = 100;
            s.pos = spawn;
            let overlap = directive.done_frames(&s, &Mem::default());
            s.pos[0] -= 1200.0;
            assert!(overlap < directive.done_frames(&s, &Mem::default()));
        }
    }

    /// v104 Fix 3: `Moneybag::DupeOscillate` is silent at >= 95 coins, with
    /// >= 25 bags loaded, or with SL:7 owned.
    #[test]
    fn v104_moneybag_dupe_silenced_near_100c_or_pool_full() {
        use obrrt_core::layout::LEVEL_SL;
        let home = [-2400.0, 1177.0, -4200.0];
        let bag = |slot: u16| {
            let mut b = obj("bhvMoneybag", slot, [home[0], home[1], home[2] + slot as f32], 2, 1);
            b.home = home;
            b
        };
        let mut s = st(LEVEL_SL, [-2400.0, 1177.0, -3300.0], vec![bag(1)]);
        s.course = 10;
        s.coins = 60;
        let d = MoneybagDupeOscillate::new(&s).expect("spawns below 95 coins");
        assert!(d.base_criteria(&s));
        let mut c95 = s.clone();
        c95.coins = 95;
        assert!(!d.base_criteria(&c95));
        assert!(MoneybagDupeOscillate::new(&c95).is_none());
        let mut full = s.clone();
        full.objects = Some(std::sync::Arc::new((1..=25).map(bag).collect()));
        // v115: at 25 bags with coins < 95, stay active in HARVEST mode (do NOT
        // go silent and abandon 125 coins of live Moneybags!), and never reward
        // over-duping.
        assert!(d.base_criteria(&full), "25 bags loaded at 60c: stay active to harvest them");
        assert!(d.harvest(&full), "25 bags loaded: must be in harvest phase");
        let mut full_more = full.clone();
        full_more.objects = Some(std::sync::Arc::new((1..=26).map(bag).collect()));
        assert!(!matches!(d.eta(&full_more, &full, &mut Mem::default()), Eta::Done), "pool full must NOT reward extra duping");
        let mut f24 = s.clone();
        f24.objects = Some(std::sync::Arc::new((1..=24).map(bag).collect()));
        assert!(d.base_criteria(&f24));
        let mut owned = s.clone();
        owned.course_stars[9] = 0x40;
        assert!(!d.base_criteria(&owned));
        assert!(MoneybagDupeOscillate::new(&owned).is_none());
    }

    #[test]
    fn moneybag_dupe_oscillate_uses_home_boundary_and_dashes_in_on_return() {
        use obrrt_core::layout::LEVEL_SL;
        let home = [-2400.0, 1177.0, -4200.0];
        let mut mb = obj("bhvMoneybag", 1, [-2380.0, 1177.0, -4190.0], 2, 0);
        mb.home = home;
        let mut s = st(LEVEL_SL, [-2400.0, 1177.0, -3300.0], vec![mb]);
        s.course = 10;
        s.coins = 20;
        let d = MoneybagDupeOscillate::new(&s).expect("must spawn in SL meadow < 100c");
        assert!(d.base_criteria(&s));

        // Awake bag inside the 800u wake radius: back off clearly past it.
        let mut inside = s.clone();
        inside.pos = [-2400.0, 1177.0, -4100.0];
        let out = d.steer_target(&inside).expect("must steer");
        assert!(dist(out, home) >= WAKE_RADIUS + 100.0, "retreat must clear 800: {out:?}");

        // Walking home but still far: keep out so it can reach home.
        let mut walk_far = obj("bhvMoneybag", 2, [-2000.0, 1177.0, -4200.0], 3, 0);
        walk_far.home = home;
        let mut s2 = s.clone();
        s2.objects = Some(std::sync::Arc::new(vec![walk_far]));
        let out = d.steer_target(&s2).expect("must steer");
        assert!(dist(out, home) >= WAKE_RADIUS, "must stay out while it walks: {out:?}");

        // Walking home and nearly there: dash in on the home.
        let mut walk_near = obj("bhvMoneybag", 3, [-2320.0, 1177.0, -4200.0], 3, 0);
        walk_near.home = home;
        let mut s3 = s.clone();
        s3.objects = Some(std::sync::Arc::new(vec![walk_near]));
        assert_eq!(d.steer_target(&s3), Some(home));
    }

    #[test]
    fn moneybag_dupe_harvests_awake_bags_once_enough_exist() {
        use obrrt_core::layout::{LEVEL_BOB, LEVEL_SL};
        let home = [-2400.0, 1177.0, -4200.0];
        let bag = |slot, z: f32| obj("bhvMoneybag", slot, [home[0], home[1], home[2] + z], 2, 1);
        // v115: four bags (only 20 coins of potential at 18c) must NOT stop the
        // dupe -- that premature harvest is the `D_SL = -24` stall.
        let four = vec![bag(1, -150.0), bag(2, 300.0), bag(3, -450.0), bag(4, 500.0)];
        let mut s4 = st(LEVEL_SL, home, four);
        s4.course = 10;
        s4.coins = 18;
        let d4 = MoneybagDupeOscillate::new(&s4).expect("spawns in the meadow");
        assert!(!d4.harvest(&s4), "v115: 4 bags @18c must keep duplicating");
        assert!(!d4.eta(&s4, &s4, &mut Mem::default()).done());

        // `HARVEST_MIN_BAGS` live bags do switch to harvest.
        let mut many: Vec<Obj> = vec![bag(1, -150.0), bag(2, 300.0), bag(3, -450.0), bag(4, 500.0)];
        for slot in 5..=(HARVEST_MIN_BAGS as u16) {
            many.push(bag(slot, 600.0 + slot as f32 * 90.0));
        }
        let mut s = st(LEVEL_SL, home, many);
        s.course = 10;
        s.coins = 18;
        let d = MoneybagDupeOscillate::new(&s).expect("spawns in the meadow");
        assert!(d.harvest(&s), "{HARVEST_MIN_BAGS} live bags must switch to harvest");

        // Steers above the nearest awake bag (to land on its top hitbox), not outward.
        let t = d.steer_target(&s).expect("must steer");
        assert_eq!((t[0], t[2]), (home[0], home[2] - 150.0), "nearest bag is the -150 one: {t:?}");
        assert!((t[1] - (home[1] + STOMP_AIM_UP)).abs() < 0.01, "aim above the bag: {t:?}");

        // A dropped coin within reach is grabbed before stomping again.
        let mut coin = obj("bhvYellowCoin", 9, [home[0] + 50.0, home[1], home[2] - 150.0], 0, 0);
        coin.interact_type = INTERACT_COIN;
        let mut with_coin = s.clone();
        let mut objs: Vec<Obj> = s.objects().iter().cloned().collect();
        objs.push(coin.clone());
        with_coin.objects = Some(std::sync::Arc::new(objs));
        assert_eq!(d.steer_target(&with_coin), Some(coin.pos));

        // Silent off the meadow and once the 100-coin star is done / 100 coins are held.
        assert!(MoneybagDupeOscillate::new(&st(LEVEL_BOB, [0.0; 3], s.objects().iter().cloned().collect())).is_none());
        let mut rich = s.clone();
        rich.coins = 100;
        assert!(!d.base_criteria(&rich));
        let mut done = s.clone();
        done.course_stars[9] = 0x40; // SL 100c star
        assert!(!d.base_criteria(&done));
    }

    #[test]
    fn moneybag_dupe_harvest_completes_on_death_or_five_coins() {
        use obrrt_core::layout::LEVEL_SL;
        let home = [-2400.0, 1177.0, -4200.0];
        let bag = |slot, z: f32, action| obj("bhvMoneybag", slot, [home[0], home[1], home[2] + z], action, 1);
        let mut objs = vec![bag(1, -200.0, 2), bag(2, 200.0, 2), bag(3, -400.0, 2), bag(4, 400.0, 2)];
        for slot in 5..=(HARVEST_MIN_BAGS as u16) {
            objs.push(bag(slot, 600.0 + slot as f32 * 90.0, 2));
        }
        let mut s = st(LEVEL_SL, home, objs);
        s.course = 10;
        s.coins = 18;
        let d = MoneybagDupeOscillate::new(&s).expect("spawns in the meadow");
        assert!(!d.eta(&s, &s, &mut Mem::default()).done());

        // 5 coins collected from a stomp completes the harvest.
        let mut five = s.clone();
        five.coins = 23;
        assert_eq!(d.eta(&five, &s, &mut Mem::default()), Eta::Done);

        // v127: 1 bag in MONEYBAG_ACT_DEATH no longer triggers a 1-frame fake Done;
        // killing >= 3 live bags (or gaining +5 coins) completes the harvest pass.
        let mut one_dead = s.clone();
        let mut dead_objs = vec![
            bag(1, -200.0, MONEYBAG_ACT_DEATH),
            bag(2, 200.0, 2),
            bag(3, -400.0, 2),
            bag(4, 400.0, 2),
        ];
        for slot in 5..=(HARVEST_MIN_BAGS as u16) {
            dead_objs.push(bag(slot, 600.0 + slot as f32 * 90.0, 2));
        }
        one_dead.objects = Some(std::sync::Arc::new(dead_objs));
        assert!(!d.eta(&one_dead, &s, &mut Mem::default()).done());
        let mut three_dead = s.clone();
        let mut td_objs: Vec<Obj> = s.objects().iter().cloned().collect();
        for o in td_objs.iter_mut().take(3) {
            o.action = MONEYBAG_ACT_DEATH;
        }
        three_dead.objects = Some(std::sync::Arc::new(td_objs));
        assert_eq!(d.eta(&three_dead, &s, &mut Mem::default()), Eta::Done);

        // A bag 5 coins from Mario yields a finite stomp ETA that is shorter when closer.
        let mut far = s.clone();
        far.pos = [home[0], home[1], home[2] + 700.0];
        let mut near = far.clone();
        near.pos = [home[0], home[1], home[2] + 250.0];
        let ef = d.eta(&far, &s, &mut Mem::default()).frames();
        let en = d.eta(&near, &s, &mut Mem::default()).frames();
        assert!(en < ef, "closer bag must have a shorter ETA: {ef} -> {en}");
    }

    #[test]
    fn moneybag_dupe_oscillate_completes_when_a_bag_is_duplicated() {
        use obrrt_core::layout::LEVEL_SL;
        let mb = obj("bhvMoneybagHidden", 1, SL_MONEYBAG_SITE, 0, 0);
        let mut s0 = st(LEVEL_SL, SL_MONEYBAG_SITE, vec![mb.clone()]);
        s0.course = 10;
        s0.coins = 30;
        let d = MoneybagDupeOscillate::new(&s0).expect("spawns at the meadow site");
        assert!(!d.eta(&s0, &s0, &mut Mem::default()).done());
        // The walking bag survived and spawned a hidden coin: one more bag.
        let mut after = s0.clone();
        after.objects = Some(std::sync::Arc::new(vec![mb, obj("bhvMoneybagHidden", 2, SL_MONEYBAG_SITE, 0, 0)]));
        assert_eq!(d.eta(&after, &s0, &mut Mem::default()), Eta::Done);
        // Coins still complete it too.
        let mut rich = s0.clone();
        rich.coins = 40;
        assert_eq!(d.eta(&rich, &s0, &mut Mem::default()), Eta::Done);
    }

    /// v116 `ShellRingOrbit`: riding a shell in the dupe phase steers
    /// tangentially along the `798.8 <-> 801.1` wake boundary of the bag's
    /// home instead of retreating to `950u`; on foot and in harvest nothing changes.
    #[test]
    fn v116_moneybag_dupe_shell_ring_orbit_hugs_the_wake_boundary() {
        use obrrt_core::layout::{ACT_FLAG_RIDING_SHELL, LEVEL_SL};
        let home = [-2400.0f32, 1177.0, -4200.0];
        let bag_at = |slot: u16, off: [f32; 2], action: i32| {
            let mut o = obj("bhvMoneybag", slot, [home[0] + off[0], home[1], home[2] + off[1]], action, 1);
            o.home = home;
            o
        };
        let d3 = |p: [f32; 3]| dist(p, home);
        // One awake bag (MOVE_AROUND) near its home; Mario 700u north-ish, 40u above.
        let awake = vec![bag_at(1, [60.0, -40.0], MONEYBAG_ACT_MOVE_AROUND)];
        let mut foot = st(LEVEL_SL, [home[0], home[1] + 40.0, home[2] + 700.0], awake.clone());
        foot.course = 10;
        foot.coins = 10;
        foot.yaw = 0x4000; // facing +x: tangent to the ring at this spot
        let d = MoneybagDupeOscillate::new(&foot).expect("spawns in the meadow");
        assert!(!d.harvest(&foot));
        // On foot: the old `950u` stand-off, straight out.
        let out = d.steer_target(&foot).unwrap();
        assert!((dist([out[0], home[1], out[2]], home) - RETREAT).abs() < 1.0, "on foot keeps RETREAT: {out:?}");

        let mut ride = foot.clone();
        ride.action = ACT_FLAG_RIDING_SHELL | 0x0000_0446;
        assert!(d.shell_ring(&ride));
        let t = d.steer_target(&ride).unwrap();
        assert!((d3(t) - RING_OUT).abs() < 0.05, "awake bag: orbit at d3 = {RING_OUT}, got {}", d3(t));
        assert_eq!(t[1], ride.pos[1], "stays at Mario's height");
        // Tangential: ahead of Mario along +x (his heading), a RING_LOOKAHEAD arc away.
        assert!(t[0] - ride.pos[0] > 300.0, "target leads along the heading: {t:?}");
        let chord = dist(t, [home[0], ride.pos[1], home[2] + (RING_OUT * RING_OUT - 1600.0f32).sqrt()]);
        assert!(chord > 0.9 * RING_LOOKAHEAD * 0.95 && chord <= RING_LOOKAHEAD, "arc lead {chord}");
        // Circling the other way keeps going the other way (no U-turn on a shell).
        let mut back = ride.clone();
        back.yaw = -0x4000;
        let tb = d.steer_target(&back).unwrap();
        assert!(tb[0] - back.pos[0] < -300.0 && (d3(tb) - RING_OUT).abs() < 0.05, "{tb:?}");
        // Already outside (900u): still the ring, never the 950u retreat.
        let mut wide = ride.clone();
        wide.pos = [home[0], home[1], home[2] + 900.0];
        let tw = d.steer_target(&wide).unwrap();
        assert!((d3(tw) - RING_OUT).abs() < 0.05, "{tw:?}");
        // ETA is best on the ring, worse at the 950u stand-off and deep inside.
        let eta = |s: &St| d.eta(s, &ride, &mut Mem::default()).frames();
        let mut on_ring = ride.clone();
        on_ring.pos = [home[0], home[1], home[2] + RING_OUT];
        let mut far = ride.clone();
        far.pos = [home[0], home[1], home[2] + RETREAT];
        assert!(eta(&on_ring) < eta(&far) && eta(&on_ring) < eta(&ride), "ring {} far {} in {}", eta(&on_ring), eta(&far), eta(&ride));

        // Bag walking home: stay at RING_OUT until it is within reach of home,
        // then dip to RING_IN (inside 800: it flips back awake and dupes).
        let walking = |off: f32| {
            let mut s = ride.clone();
            s.pos = [home[0], home[1], home[2] + 801.0];
            s.objects = Some(std::sync::Arc::new(vec![bag_at(1, [off, 0.0], MONEYBAG_ACT_RETURN_HOME)]));
            s
        };
        let wait = d.steer_target(&walking(400.0)).unwrap();
        assert!((d3(wait) - RING_OUT).abs() < 0.05, "bag 400u from home: stay out, d3 {}", d3(wait));
        let dip = d.steer_target(&walking(90.0)).unwrap();
        assert!((d3(dip) - RING_IN).abs() < 0.05, "bag 90u from home: step in, d3 {}", d3(dip));
        assert!(d3(dip) < WAKE_RADIUS && d3(wait) > WAKE_RADIUS);

        // Harvest phase on a shell is untouched (aims at a bag, v115).
        let mut many = Vec::new();
        for slot in 1..=(HARVEST_MIN_BAGS as u16) {
            many.push(bag_at(slot, [slot as f32 * 30.0, 0.0], MONEYBAG_ACT_MOVE_AROUND));
        }
        let mut h = ride.clone();
        h.objects = Some(std::sync::Arc::new(many));
        assert!(d.harvest(&h) && !d.shell_ring(&h));
        let th = d.steer_target(&h).unwrap();
        assert!(d3(th) < 400.0, "harvest aims at a bag, not the ring: {th:?}");
    }

    /// v115: the two measured `D_SL = -24` bugs.
    /// (a) `coins = 10` with 4 bags (20 coins of potential) must KEEP duping.
    /// (b) riding a shell must aim the harvest at ground height (`+20u`) with a
    ///     dash ETA instead of a `+120u` hop that dismounts.
    #[test]
    fn v115_moneybag_dupe_keeps_duping_under_four_bags_and_aims_low_on_shell() {
        use obrrt_core::layout::{ACT_FLAG_RIDING_SHELL, LEVEL_SL};
        let home = [-2400.0, 1177.0, -4200.0];
        let bag = |slot: u16, z: f32| obj("bhvMoneybag", slot, [home[0], home[1], home[2] + z], 2, 1);
        let mut four = vec![bag(1, -150.0), bag(2, 300.0), bag(3, -450.0), bag(4, 500.0)];
        // A hidden coin still to wake, so the dupe phase has something to steer at.
        four.push(obj("bhvMoneybagHidden", 9, SL_MONEYBAG_SITE, 0, 0));
        let mut s = st(LEVEL_SL, [home[0], home[1], home[2] + 1000.0], four);
        s.course = 10;
        s.coins = 10;
        let d = MoneybagDupeOscillate::new(&s).expect("spawns in the meadow at 10c");
        assert!(!d.harvest(&s), "(a) 4 bags @10c must keep duplicating");
        // Still duping: the steer target must NOT be a bag top (that is harvest).
        let t = d.steer_target(&s).expect("must steer");
        assert!(
            (t[1] - (home[1] + STOMP_AIM_UP)).abs() > 0.5,
            "(a) dupe steer must not aim at a stomp: {t:?}"
        );

        // (b) 16 bags -> harvest; on a shell aim low and skip the hop.
        let mut many: Vec<Obj> = vec![bag(1, -150.0), bag(2, 300.0), bag(3, -450.0), bag(4, 500.0)];
        for slot in 5..=(HARVEST_MIN_BAGS as u16) {
            many.push(bag(slot, 600.0 + slot as f32 * 90.0));
        }
        let mut h = st(LEVEL_SL, home, many.clone());
        h.course = 10;
        h.coins = 10;
        let d = MoneybagDupeOscillate::new(&h).expect("spawns in the meadow");
        assert!(d.harvest(&h));
        let on_foot = d.steer_target(&h).expect("must steer");
        assert!((on_foot[1] - (home[1] + STOMP_AIM_UP)).abs() < 0.01, "on foot aims high: {on_foot:?}");
        let eta_foot = d.eta(&h, &h, &mut Mem::default()).frames();

        let mut riding = h.clone();
        riding.action = ACT_FLAG_RIDING_SHELL | 0x0000_0446;
        let low = d.steer_target(&riding).expect("must steer while riding");
        assert!((low[1] - (home[1] + SHELL_HIT_UP)).abs() < 0.01, "shell aims low: {low:?}");
        assert!((low[0], low[2]) == (on_foot[0], on_foot[2]), "same bag on both");
        let eta_shell = d.eta(&riding, &riding, &mut Mem::default()).frames();
        assert!(eta_shell < eta_foot, "shell kill needs no hop: {eta_shell} < {eta_foot}");
    }

    #[test]
    fn moneybag_dupe_oscillate_silent_off_meadow_or_after_100c() {        use obrrt_core::layout::{LEVEL_BOB, LEVEL_SL};
        let mb = obj("bhvMoneybagHidden", 1, SL_MONEYBAG_SITE, 0, 0);
        let mut s = st(LEVEL_SL, SL_MONEYBAG_SITE, vec![mb.clone()]);
        s.course = 10;
        let d = MoneybagDupeOscillate::new(&s).expect("spawns at the meadow site");
        let mut done = s.clone();
        done.course_stars[9] = 0x40; // SL 100c star
        assert!(!d.base_criteria(&done));
        let mut rich = s.clone();
        rich.coins = 100;
        assert!(!d.base_criteria(&rich));
        assert!(MoneybagDupeOscillate::new(&st(LEVEL_BOB, [0.0; 3], vec![mb])).is_none());
    }

    #[test]
    fn underwater_red_coin_and_chain2_attach_breaststroke_overlay_unless_dry_or_metal() {
        use crate::extra::tech::swim::{ACT_BREASTSTROKE, ACT_SWIMMING_END};
        use obrrt_core::GamePad;
        use obrrt_core::buttons::A_BUTTON;
        use obrrt_core::layout::LEVEL_SA;

        let rc1 = obj("bhvRedCoin", 1, [400.0, -500.0, 0.0], 0, 0);
        let rc2 = obj("bhvRedCoin", 2, [0.0, -500.0, 400.0], 0, 0);

        // Wet unarmored -> overlay attached and enforces 7f hold / 7f release cadence!
        let mut wet = st(LEVEL_SA, [0.0, -500.0, 0.0], vec![rc1.clone(), rc2.clone()]);
        wet.action = ACT_BREASTSTROKE;
        wet.water_level = 0;
        let next_wet = RedNext::new(&wet).expect("RedNext wet");
        let chain_wet = RedChain2::new(&wet).expect("RedChain2 wet");
        let ov_next = next_wet.pad_overlay().expect("RedCoin::Next must attach breaststroke overlay when swimming");
        assert!(chain_wet.pad_overlay().is_some(), "RedCoin::Chain2 must attach breaststroke overlay when swimming");

        let mut stroke = wet.clone();
        stroke.action_timer = 3;
        assert_ne!(ov_next.pad(&[stroke.clone()], &[], GamePad::default()).button & A_BUTTON, 0);
        stroke.action_timer = 9;
        assert_eq!(ov_next.pad(&[stroke.clone()], &[], GamePad::new(A_BUTTON, 0, 0)).button & A_BUTTON, 0);
        stroke.action = ACT_SWIMMING_END;
        stroke.action_timer = 7;
        assert_ne!(ov_next.pad(&[stroke], &[], GamePad::default()).button & A_BUTTON, 0);

        // Dry -> None.
        let dry = st(LEVEL_SA, [0.0, 200.0, 0.0], vec![rc1.clone(), rc2.clone()]);
        assert!(RedNext::new(&dry).unwrap().pad_overlay().is_none());
        assert!(RedChain2::new(&dry).unwrap().pad_overlay().is_none());

        // Metal Cap underwater -> None.
        let mut metal = wet.clone();
        metal.mario_flags = 0x0000_0004;
        assert!(RedNext::new(&metal).unwrap().pad_overlay().is_none());
        assert!(RedChain2::new(&metal).unwrap().pad_overlay().is_none());
    }
}
