//! Speed mode: take an objective-rrt-v2 (obrrt2) run's best route and make it
//! faster. Every switch is off by default; with all of them off oss2 is
//! unchanged (same draws, same outputs).
//!
//! - **Piping** (`--pipe <obrrt run dir> [--pipe-node <id>]`): the route is
//!   the inputs from power-on to one node of the run's tree (default: the
//!   earliest node with the most stars), read from its tree.bin with
//!   obrrt-search's `route::read_tree_bin` and nodepath's walk to the root.
//!   tree.bin's record 0 is obrrt2's boot (fixed or `OBRRT_TAS_BOOT`), so the
//!   inputs replay from power-on as they are. The replay is checked against
//!   nodes.csv (frame and stars) and its every state is merged as a seed from
//!   the power-on cell, so the route's keys become cells holding their route
//!   frames ([`Route`]). Its milestones are recorded: each star and key
//!   count's first frame and each zone entry (zone, stars, keys).
//! - **Corridor** (`OSS_CORRIDOR=<units>`): a state is kept only if it is
//!   within that distance of a route state of the same phase: zone, stars,
//!   keys and act ([`Corridor`], a grid of the route's positions per phase).
//! - **Route selection** (`OSS_SELECT=route`): see [`Speed::select`].
//! - **Beat-the-record GA** (`OSS_GA_TARGET=route`): GA expansions aim at a
//!   route state Δ ∈ [30, 300] frames ahead of the base cell's place on the
//!   route ([`ReachRoute`], [`expand_route`]).
//! - **Propagation** (`OSS_PROP=<share of frames>`): when a cell is replaced
//!   by a faster state, the inputs of each child node of its old node are
//!   replayed from the faster state and merged (first-or-faster); a child
//!   cell reached sooner is replaced in turn, which queues its own children,
//!   so the saving cascades down the subtree (as obrrt's reroute grafts).

use std::collections::{HashMap, HashSet, VecDeque};
use std::sync::Arc;

use anyhow::{Context, Result, bail, ensure};
use obrrt_core::{Eta, GaBudget, Mem, Objective, Precision, St, frames_for, read_state};
use rand::Rng;
use rand::rngs::SmallRng;
use serde_json::{Value, json};
use sm64_binds::{GamePad, SaveState};

use crate::archive::{Archive, Cell, Entry};
use crate::config::Config;
use crate::ga::GaOut;
use crate::inputs::{Operator, plan};
use crate::objective::Tree;
use crate::search::{Worker, play_on};

/// Where on the route a state is: (zone, stars, keys, act).
pub type Phase = (u32, i16, u8, u8);

pub fn phase(st: &St) -> Phase {
    (crate::search::zone(st), st.stars, st.keys, st.act)
}

fn dist(a: [f32; 3], b: [f32; 3]) -> f32 {
    ((a[0] - b[0]).powi(2) + (a[1] - b[1]).powi(2) + (a[2] - b[2]).powi(2)).sqrt()
}

/// Rotate the stick of `p` by the camera-yaw difference `d` (SM64 s16 angle units)
/// so replaying downstream route inputs after a shortcut compensates for camera rotation!
pub fn turned(p: GamePad, d: i32) -> GamePad {
    let d = d as i16;
    if d == 0 || (p.stick_x == 0 && p.stick_y == 0) {
        return p;
    }
    let (x, y) = (p.stick_x as f32, p.stick_y as f32);
    let a = x.atan2(-y) + d as f32 * std::f32::consts::TAU / 65536.0;
    let r = x.hypot(y);
    GamePad::new(
        p.button,
        (r * a.sin()).round().clamp(-127.0, 127.0) as i8,
        (-r * a.cos()).round().clamp(-127.0, 127.0) as i8,
    )
}

/// The speed switches (see the module doc and README.md).
#[derive(Clone, Copy, Debug, Default)]
pub struct SpeedConfig {
    /// `OSS_CORRIDOR=<units>`.
    pub corridor: Option<f32>,
    /// `OSS_SELECT=route`.
    pub select_route: bool,
    /// `OSS_GA_TARGET=route` or `hybrid`.
    pub ga_route: bool,
    /// `OSS_GA_TARGET=hybrid`: mix `ReachRoute` beat-the-record GA (65%) with
    /// full `Directive` registry GA (35%) so speedup can discover brand-new
    /// shortcuts across buckets, not only local frame shaves!
    pub ga_hybrid: bool,
    /// `OSS_GA_SEED=0|1` (1): seed the route GA's first generation with the
    /// route's own inputs from the anchor to the target (`attempt_seeded`:
    /// the seed, and copies with frames or a chunk dropped).
    pub ga_seed: bool,
    /// `OSS_PROP=<share>`: propagation's share of all frames (0 = off).
    pub prop: f64,
    /// `OSS_SPEED_FROM=<frame>`: restrict speedup sampling to route frames >= this
    /// (for rapid tail-segment optimization right after exploring a new stage!).
    pub from_frame: u32,
    /// `OSS_SPEED_TO=<frame>`: optional upper bound on route frames sampled (0 = end).
    pub to_frame: u32,
    /// `OSS_SPEED_EXPLORE=<share>`: always-on off-route Directive exploration
    /// share inside speedup (0..=1), discovering fresh topologies (e.g. Owlless,
    /// clean climbs) alongside local route tightening.
    pub explore: f64,
}

impl SpeedConfig {
    pub fn from_env() -> Result<SpeedConfig> {
        let mut c = SpeedConfig { ga_seed: true, ..Default::default() };
        if let Ok(v) = std::env::var("OSS_CORRIDOR") {
            if !matches!(v.as_str(), "" | "0" | "off" | "none") {
                let d: f32 = v.parse().context("OSS_CORRIDOR: a distance in units (or 0/off)")?;
                ensure!(d > 0.0, "OSS_CORRIDOR: a positive distance");
                c.corridor = Some(d);
            }
        }
        c.select_route = std::env::var("OSS_SELECT").is_ok_and(|v| v == "route");
        match std::env::var("OSS_GA_TARGET").as_deref() {
            Err(_) | Ok("registry") => {}
            Ok("route") => c.ga_route = true,
            Ok("hybrid") => {
                c.ga_route = true;
                c.ga_hybrid = true;
            }
            Ok(v) => bail!("OSS_GA_TARGET: route, hybrid or registry, not {v}"),
        }
        if let Ok(v) = std::env::var("OSS_GA_SEED") {
            c.ga_seed = v != "0";
        }
        if let Ok(v) = std::env::var("OSS_PROP") {
            let p: f64 = v.parse()?;
            ensure!((0.0..=1.0).contains(&p), "OSS_PROP: a share in 0..=1, not {v}");
            c.prop = p;
        }
        if let Ok(v) = std::env::var("OSS_SPEED_FROM") {
            c.from_frame = v.parse().context("OSS_SPEED_FROM: a frame number")?;
        }
        if let Ok(v) = std::env::var("OSS_SPEED_TO") {
            c.to_frame = v.parse().context("OSS_SPEED_TO: a frame number")?;
        }
        if let Ok(v) = std::env::var("OSS_SPEED_EXPLORE") {
            let p: f64 = v.parse()?;
            ensure!((0.0..=1.0).contains(&p), "OSS_SPEED_EXPLORE: a share in 0..=1, not {v}");
            c.explore = p;
        }
        // OSS_POLICY_SEED=1: every route-GA attempt first rolls out the active policies of the inventory
        // (OBRRT_POLICY_INV, default policy/runs/inventory; OBRRT_POLICY_SEED_EXTRA more plans as extra
        // gen-0 individuals) and adds the plans that finish ReachRoute next to the route-input seed, which
        // stays the fallback when no policy finishes. Their emulator frames count in the attempt.
        if std::env::var("OSS_POLICY_SEED").is_ok_and(|v| v == "1") {
            #[cfg(feature = "policy-seed")]
            {
                let mut p = obrrt_policy::seed::SeedCfg::from_env();
                p.done_only = true;
                let n = obrrt_policy::seed::install(p);
                obrrt_search::ga::set_policy_seed(Some(true));
                eprintln!("oss2: policy seeds on ({n} active policies)");
            }
            #[cfg(not(feature = "policy-seed"))]
            bail!("OSS_POLICY_SEED=1 needs a build with --features policy-seed");
        }
        Ok(c)
    }

    /// Whether any switch needs a piped route.
    pub fn needs_route(&self) -> bool {
        self.corridor.is_some() || self.select_route || self.ga_route
    }
}

// ---------- the route ----------

/// A route state: the one after input `t`, at frame `t + 1`.
pub struct RoutePt {
    pub frame: u32,
    pub phase: Phase,
    pub red_coins: u8,
    pub coins: i16,
    pub pos: [f32; 3],
    pub cam_yaw: i16,
    pub key: Box<[Entry]>,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum MKind {
    Stars(i16),
    Keys(u8),
    /// Entering zone with (stars, keys).
    Zone(u32, i16, u8),
}

pub struct Milestone {
    pub name: String,
    pub frame: u32,
    pub kind: MKind,
    pub ddd_sub: i32,
}

/// A deterministic spawn / zone-entry anchor on the route where SM64 resets
/// Mario's position & velocity (level entry, star-exit hub spawn, or ending
/// cutscene). Reaching one strictly faster triggers a full suffix replay!
pub struct ZoneEntry {
    pub idx: usize,
    pub zone: u32,
    pub stars: i16,
    pub keys: u8,
    pub ddd_sub: i32,
    pub pos: [f32; 3],
    pub busy: bool,
}

/// The piped route.
pub struct Route {
    /// The obrrt run dir and node.
    pub source: String,
    pub node: u32,
    pub inputs: Vec<GamePad>,
    pub pts: Vec<RoutePt>,
    /// The first controllable state (the boot before it is fixed): selection
    /// and targets start here.
    pub start: usize,
    /// First route state with each key.
    by_key: HashMap<Box<[Entry]>, u32>,
    /// Route states by (zone, stars, keys), for anchoring off-route cells.
    by_place: HashMap<(u32, i16, u8), Vec<u32>>,
    pub milestones: Vec<Milestone>,
    pub zone_entries: Vec<ZoneEntry>,
    entry_by_place: HashMap<(u32, i16, u8), Vec<usize>>,
    /// Per-frame dawdle/loop score (0 for cutscenes/fast straights, high for
    /// slow walking, jumping in place, or looping back near an earlier spot).
    pub dawdle: Vec<f32>,
}

/// The inputs from power-on to `node` of obrrt run `dir` (default: the
/// earliest node with the most stars), with that node's id, frame and stars
/// from nodes.csv.
pub fn load_pipe(dir: &str, node: Option<u32>) -> Result<(Vec<GamePad>, u32, u32, i16)> {
    let csv = std::fs::read_to_string(format!("{dir}/nodes.csv")).with_context(|| format!("reading {dir}/nodes.csv"))?;
    let mut lines = csv.lines();
    let head: Vec<&str> = lines.next().context("nodes.csv is empty")?.split(',').collect();
    let col = |n: &str| head.iter().position(|h| *h == n).with_context(|| format!("nodes.csv has no {n} column"));
    let (ci, cs, cf) = (col("id")?, col("stars")?, col("frame")?);
    let rows: Vec<(u32, i16, u32)> = lines
        .filter(|l| !l.is_empty())
        .map(|l| {
            let r: Vec<&str> = l.split(',').collect();
            Ok((r[ci].parse()?, r[cs].parse()?, r[cf].parse()?))
        })
        .collect::<Result<_>>()?;
    let pick = match node {
        Some(n) => *rows.iter().find(|r| r.0 == n).with_context(|| format!("node {n} is not in nodes.csv"))?,
        None => {
            let most = rows.iter().map(|r| r.1).max().context("nodes.csv has no nodes")?;
            *rows.iter().filter(|r| r.1 == most).min_by_key(|r| (r.2, r.0)).unwrap()
        }
    };
    // nodepath's walk: record 0 is the boot, node n is record n + 1.
    obrrt_core::version::check_dir(dir)?;
    let records = obrrt_search::route::read_tree_bin(&format!("{dir}/tree.bin"))?;
    ensure!((pick.0 as usize) + 1 < records.len(), "node {} is not in tree.bin", pick.0);
    let mut chain = vec![pick.0 as usize + 1];
    let mut n = pick.0 as i32;
    loop {
        let parent = records[n as usize + 1].0;
        chain.push(if parent >= 0 { parent as usize + 1 } else { 0 });
        if parent < 0 {
            break;
        }
        n = parent;
    }
    let inputs: Vec<GamePad> = chain.iter().rev().flat_map(|&r| records[r].1.iter().copied()).collect();
    Ok((inputs, pick.0, pick.2, pick.1))
}

impl Route {
    /// Builds the route from its states, one per input (`sts[t]` after input t).
    pub fn new(source: String, node: u32, inputs: Vec<GamePad>, sts: &[St], tree: &Tree) -> Route {
        let start = sts.iter().position(|s| s.controllable()).unwrap_or(0);
        let mut pts = Vec::with_capacity(sts.len());
        let (mut by_key, mut by_place) = (HashMap::new(), HashMap::<_, Vec<u32>>::new());
        let mut milestones = Vec::new();
        let mut zone_entries = Vec::new();
        let mut entry_by_place: HashMap<(u32, i16, u8), Vec<usize>> = HashMap::new();
        let mut last_entry_place: Option<(u32, i16, u8, i32, bool)> = None;
        let (mut stars, mut keys, mut zone) = (i16::MAX, u8::MAX, u32::MAX);
        let mut seen_zone = HashSet::new();
        for (t, s) in sts.iter().enumerate() {
            let key: Box<[Entry]> = tree.key(s).into();
            let ddd = key_ddd_sub(&key);
            by_key.entry(key.clone()).or_insert(t as u32);
            let ph = phase(s);
            if t >= start {
                by_place.entry((ph.0, ph.1, ph.2)).or_default().push(t as u32);
                let is_ending_busy = s.has_key_2() && s.level == 16 && !s.controllable();
                if s.controllable() || is_ending_busy {
                    let place = (ph.0, s.stars, s.keys, ddd, is_ending_busy);
                    if last_entry_place != Some(place) {
                        let eid = zone_entries.len();
                        zone_entries.push(ZoneEntry {
                            idx: t,
                            zone: ph.0,
                            stars: s.stars,
                            keys: s.keys,
                            ddd_sub: ddd,
                            pos: s.pos,
                            busy: is_ending_busy,
                        });
                        entry_by_place.entry((ph.0, s.stars, s.keys)).or_default().push(eid);
                        last_entry_place = Some(place);
                    }
                }
                if stars == i16::MAX {
                    (stars, keys, zone) = (s.stars, s.keys, ph.0);
                }
                for n in stars + 1..=s.stars {
                    milestones.push(Milestone { name: format!("star {n}"), frame: s.frame, kind: MKind::Stars(n), ddd_sub: ddd });
                }
                for n in keys.saturating_add(1)..=s.keys {
                    milestones.push(Milestone { name: format!("key {n}"), frame: s.frame, kind: MKind::Keys(n), ddd_sub: ddd });
                }
                (stars, keys) = (stars.max(s.stars), keys.max(s.keys));
                // A zone entry is a milestone only the first time the route is
                // in that zone with those stars, keys, and ddd_sub flag at all.
                let new = seen_zone.insert((ph.0, s.stars, s.keys, ddd));
                if ph.0 != zone && new {
                    let name = format!("zone {}.{} ({}*{})", s.level, s.area, s.stars, if s.keys > 0 { format!(" {}k", s.keys) } else { String::new() });
                    milestones.push(Milestone { name, frame: s.frame, kind: MKind::Zone(ph.0, s.stars, s.keys), ddd_sub: ddd });
                }
                zone = ph.0;
            }
            pts.push(RoutePt {
                frame: s.frame,
                phase: ph,
                red_coins: s.red_coins.clamp(0, 8) as u8,
                coins: s.coins,
                pos: s.pos,
                cam_yaw: s.cam_yaw,
                key,
            });
        }
        // Compute dawdle/loop density per route frame so Speed::select immediately
        // focuses on the slowest, loopiest controllable segments first!
        let n = sts.len();
        let mut dawdle = vec![0.0f32; n];
        for t in start..n {
            if !sts[t].controllable() || sts[t].modal() {
                continue;
            }
            let ph = pts[t].phase;
            let rc = pts[t].red_coins;
            let coins = pts[t].coins;
            let mut lo = t;
            let lo_min = t.saturating_sub(64).max(start);
            while lo > lo_min && pts[lo - 1].phase == ph {
                lo -= 1;
            }
            let mut hi = t;
            let hi_max = (t + 64).min(n - 1);
            while hi < hi_max && pts[hi + 1].phase == ph {
                hi += 1;
            }
            let span = hi.saturating_sub(lo);
            if span >= 20 {
                let v = dist(pts[lo].pos, pts[hi].pos) / span as f32;
                let mut score = (32.0 - v).max(0.0);
                // Bonus if Mario returns near this position 60..360f later in the same phase,
                // same red_coins count, and same coin count (true loop, not a coin circuit!).
                let mut k = t + 60;
                let k_max = (t + 360).min(n);
                while k < k_max && pts[k].phase == ph && pts[k].red_coins == rc && pts[k].coins == coins {
                    if dist(pts[t].pos, pts[k].pos) < 350.0 {
                        score += 24.0;
                        break;
                    }
                    k += 12;
                }
                dawdle[t] = score;
            }
        }
        Route { source, node, inputs, pts, start, by_key, by_place, milestones, zone_entries, entry_by_place, dawdle }
    }

    /// Whether the route ever visits `(zone, stars, keys)`.
    pub fn has_place(&self, zone: u32, stars: i16, keys: u8) -> bool {
        self.by_place.contains_key(&(zone, stars, keys))
    }

    /// The first route state with `key`.
    pub fn index_of(&self, key: &[Entry]) -> Option<usize> {
        self.by_key.get(key).map(|&t| t as usize)
    }

    /// Where cell `c` is on the route: its key's first route state, else the
    /// nearest route state in its zone with its stars and keys (the earliest
    /// of equals). None if neither (or before the route's start).
    pub fn anchor(&self, a: &Archive, c: &Cell) -> Option<usize> {
        if let Some(t) = self.index_of(&c.key).filter(|&t| t >= self.start) {
            return Some(t);
        }
        let (keys, stars) = progress(c);
        let zone = a.nodes[c.node as usize].zone;
        let pos = c.pos.map(|v| v as f32);
        let near = self.by_place.get(&(zone, stars?, keys?))?;
        near.iter().map(|&t| (dist(self.pts[t as usize].pos, pos), t)).min_by(|x, y| x.0.total_cmp(&y.0).then(x.1.cmp(&y.1))).map(|x| x.1 as usize)
    }
}

/// A cell's (keys, stars), from the Root objective's entries (id 0, fields
/// 1 and 2; the pipe checks that objective 0 is a Root).
pub fn progress(c: &Cell) -> (Option<u8>, Option<i16>) {
    let get = |f: u8| c.key.iter().find(|e| e.0 == 0 && e.1 == f).map(|e| e.2);
    (get(1).map(|v| v as u8), get(2).map(|v| v as i16))
}

/// A key's `ddd_sub` flag from Root field 6 (0 when absent or `key_ddd_sub: false`).
pub fn key_ddd_sub(key: &[Entry]) -> i32 {
    key.iter().find(|e| e.0 == 0 && e.1 == 6).map_or(0, |e| e.2)
}

// ---------- the corridor ----------

/// The route's positions per phase, in a grid of the corridor's width.
pub struct Corridor {
    pub width: f32,
    grid: HashMap<(Phase, [i32; 3]), Vec<[f32; 3]>>,
}

impl Corridor {
    pub fn new(width: f32, pts: &[RoutePt]) -> Corridor {
        let mut grid: HashMap<(Phase, [i32; 3]), Vec<[f32; 3]>> = HashMap::new();
        let thin = width / 8.0;
        for p in pts {
            let v = grid.entry((p.phase, Self::bucket(width, p.pos))).or_default();
            // Points closer than width / 8 to the last one kept add nothing.
            if v.last().is_none_or(|&q| dist(q, p.pos) > thin) {
                v.push(p.pos);
            }
        }
        Corridor { width, grid }
    }

    fn bucket(w: f32, p: [f32; 3]) -> [i32; 3] {
        p.map(|v| (v / w).floor() as i32)
    }

    /// Whether `st` is within the width of a route state of its phase.
    pub fn admits(&self, st: &St) -> bool {
        let ph = phase(st);
        let b = Self::bucket(self.width, st.pos);
        for dx in -1..=1 {
            for dy in -1..=1 {
                for dz in -1..=1 {
                    if let Some(v) = self.grid.get(&(ph, [b[0] + dx, b[1] + dy, b[2] + dz]))
                        && v.iter().any(|&q| dist(q, st.pos) <= self.width)
                    {
                        return true;
                    }
                }
            }
        }
        false
    }
}

// ---------- the beat-the-record objective ----------

/// Within this distance of the target in its phase is done, even if the key
/// differs (a field that doesn't matter here, e.g. a Near objective's).
pub const DONE_DIST: f32 = 150.0;
/// The key is compared only this close (cheap: most frames are further).
const KEY_DIST: f32 = 2000.0;
/// Reach a route state sooner than the record for its key.
///
/// - ETA: in the target's phase, `frames_for(distance to it)`; in an earlier
///   phase of the route between anchor and target (another zone, before a
///   star or key), the distance to where the route left that phase plus the
///   route's frames from there to the target; any other phase is Lost.
/// - Done: in the target's phase, the schema key equal to the target's, or
///   within [`DONE_DIST`] of it (keys can differ in fields that don't matter
///   to the route, so equality alone is too strict).
/// - Lost ONLY on strict, zero-velocity-assumption bounds: `s.frame ≥ record`,
///   death/life loss, or leaving the route's phase sequence (never kills wind-up
///   strategies like BLJs, wall-kick setups, or long jumps by forcing a pace!).
/// Whether `s`'s current main course already has its 100-coin star (bit 6).
#[inline]
fn has_100c_star(s: &St) -> bool {
    (1..=15).contains(&s.course) && s.has_star(s.course, 6)
}

pub struct ReachRoute<'a> {
    tree: &'a Tree,
    pub frame: u32,
    pub record: u32,
    pos: [f32; 3],
    phase: Phase,
    target_red_coins: u8,
    target_coins: i16,
    key: &'a [Entry],
    /// Earlier phases (or earlier red-coin counts): where the route leaves each, and when.
    legs: Vec<(Phase, u8, [f32; 3], u32)>,
    budget: GaBudget,
}

impl<'a> ReachRoute<'a> {
    pub fn new(tree: &'a Tree, route: &'a Route, anchor: usize, target: usize, record: u32) -> ReachRoute<'a> {
        let t = &route.pts[target];
        let mut legs = Vec::new();
        for i in anchor..target {
            if route.pts[i].phase != route.pts[i + 1].phase
                || route.pts[i].red_coins != route.pts[i + 1].red_coins
            {
                legs.push((route.pts[i].phase, route.pts[i].red_coins, route.pts[i].pos, route.pts[i].frame));
            }
        }
        let span = target.saturating_sub(anchor);
        let h = (span + 40).min(360);
        let (pop, gens) = if span <= 96 { (20, 8) } else { (24, 10) };
        ReachRoute {
            tree,
            frame: t.frame,
            record,
            pos: t.pos,
            phase: t.phase,
            target_red_coins: t.red_coins,
            target_coins: t.coins,
            key: &t.key,
            legs,
            budget: GaBudget { population: pop, generations: gens, horizon: h },
        }
    }

    /// Tighten the GA horizon for spatial loop-skips (where the straight-line
    /// distance is much shorter than `target - anchor`).
    pub fn with_horizon(mut self, h: usize) -> Self {
        self.budget.horizon = h.max(24).min(self.budget.horizon);
        self
    }

    /// The point to head for from `s` and the frames after it, if `s` is in
    /// a phase on the way.
    fn locate(&self, s: &St) -> Option<([f32; 3], f64)> {
        let ph = phase(s);
        let rc = s.red_coins.clamp(0, 8) as u8;
        if ph == self.phase && rc >= self.target_red_coins {
            return Some((self.pos, frames_for(dist(s.pos, self.pos))));
        }
        let exact = (self.legs.iter())
            .filter(|l| l.0 == ph && l.1 == rc)
            .map(|l| (l.2, frames_for(dist(s.pos, l.2)) + (self.frame - l.3) as f64))
            .min_by(|a, b| a.1.total_cmp(&b.1));
        if exact.is_some() {
            return exact;
        }
        (self.legs.iter())
            .filter(|l| l.0 == ph && rc >= l.1)
            .map(|l| (l.2, frames_for(dist(s.pos, l.2)) + (self.frame - l.3) as f64))
            .min_by(|a, b| a.1.total_cmp(&b.1))
    }
}

impl Objective for ReachRoute<'_> {
    fn kind(&self) -> &'static str {
        "Speed::ReachRoute"
    }
    fn key(&self) -> String {
        format!("Speed::ReachRoute@{}", self.frame)
    }
    fn obj_weight(&self, _: &St) -> f64 {
        1.0
    }
    fn base_criteria(&self, _: &St) -> bool {
        true
    }
    fn eta(&self, s: &St, start: &St, _mem: &mut Mem) -> Eta {
        let cap_switch_gained = ((s.save_flags & 0x0E) & !(start.save_flags & 0x0E)) != 0;
        let death_exit_ok = s.lives >= 1 && (s.stars > start.stars || cap_switch_gained);
        if s.frame >= self.record
            || (start.level != 1
                && !death_exit_ok
                && (!s.alive() || s.lives < start.lives || crate::search::is_death_action(s.action)))
        {
            return Eta::Lost;
        }
        let coins_ok = self.target_coins <= 0
            || s.coins >= 100
            || has_100c_star(s)
            || s.coins >= self.target_coins;
        if phase(s) == self.phase
            && (s.red_coins.clamp(0, 8) as u8) >= self.target_red_coins
            && coins_ok
        {
            let d = dist(s.pos, self.pos);
            if d <= DONE_DIST || (d <= KEY_DIST && *self.tree.key(s) == *self.key) {
                return Eta::Done;
            }
        }
        match self.locate(s) {
            Some((_, e)) => Eta::Frames(e),
            None => Eta::Lost,
        }
    }
    fn ga_budget(&self) -> Option<GaBudget> {
        Some(self.budget)
    }
    fn precision(&self) -> Precision {
        Precision::Precise
    }
    fn needs_objects(&self) -> bool {
        self.tree.objects
    }
    fn steer_target(&self, s: &St) -> Option<[f32; 3]> {
        self.locate(s).map(|l| l.0)
    }
}

/// One beat-the-record GA expansion of cell `src` (`OSS_GA_TARGET=route`):
/// 1. anchor the cell on the route ([`Route::anchor`]);
/// 2. draw Δ ∈ [30, 300] and take the route state Δ after the anchor (the
///    last one if that is past the end); the record is the fewer of its
///    route frame and its key's cell's frames; up to 4 draws for one the
///    cell can still beat (cell frames < record);
/// 3. run v2's GA (`attempt_full`, budget 16 / 5 / Δ + 60 at scale 1, so 5
///    generations; seeded with the route's inputs anchor → target unless
///    `OSS_GA_SEED=0`) towards [`ReachRoute`];
/// 4. replay the winner's inputs from the cell and merge every state
///    (first-or-faster), as a `winner` harvest.
///
/// A cell with no anchor, at the route's end, already behind every record
/// drawn, or in a modal state (where ReachRoute can't start) gets a pellet
/// instead (a GA `fallback`).
/// Camera-compensated carry + up to 2 fast `ReachRoute` divergence-repair bridges
/// from the end of `head` (currently loaded in `w.ga.tmp` at frame `start_frame`,
/// standing for route index `start_j`), continuing up to `carry_end`.
/// Returns `(full_pads, extra_emulated_frames)`.
#[allow(clippy::too_many_arguments)]
fn carry_and_repair(
    w: &mut Worker,
    tree: &Tree,
    route: &Route,
    cfg: &Config,
    head: Vec<GamePad>,
    start_frame: u32,
    start_j: usize,
    carry_end: usize,
    rng: &mut SmallRng,
) -> Result<(Vec<GamePad>, u64)> {
    let mut pads = head;
    let mut j = start_j;
    let mut frame = start_frame;
    let mut extra_frames = 0u64;
    let mut repairs = 0usize;
    let last = carry_end.min(route.inputs.len().saturating_sub(1));

    'outer: loop {
        let mut cur_st = read_state(&w.ga.tmp, frame, false);
        let mut cam = cur_st.cam_yaw;
        let lives0 = cur_st.lives;
        let stars0 = cur_st.stars;
        let save_flags0 = cur_st.save_flags;
        let mut off = 0u32;
        let mut zone_off = 0u32;
        let mut good_j = j;
        let mut good_len = pads.len();
        let mut good_frame = frame;
        let mut good_save = w.ga.tmp.save_state();

        let mut diverged = false;
        while j < last {
            let next_j = j + 1;
            let raw = route.inputs[next_j];
            let pad = turned(raw, route.pts[j].cam_yaw as i32 - cam as i32);
            w.ga.tmp.step_game(pad)?;
            pads.push(pad);
            extra_frames += 1;
            frame += 1;
            j = next_j;
            cur_st = read_state(&w.ga.tmp, frame, false);
            cam = cur_st.cam_yaw;
            let rp = &route.pts[j];
            let z = crate::search::zone(&cur_st);
            let cap_switch_gained = ((cur_st.save_flags & 0x0E) & !(save_flags0 & 0x0E)) != 0;
            let death_exit_ok = cur_st.lives >= 1 && (cur_st.stars > stars0 || cap_switch_gained);
            if !death_exit_ok
                && (!cur_st.alive() || cur_st.lives < lives0 || crate::search::is_death_action(cur_st.action))
            {
                diverged = true;
                break;
            }
            if z != rp.phase.0 {
                zone_off += 1;
                if zone_off > 45 {
                    diverged = true;
                    break;
                }
            } else {
                zone_off = 0;
                let d = dist(cur_st.pos, rp.pos);
                if d > 180.0 {
                    off += 1;
                    if off > 8 {
                        diverged = true;
                        break;
                    }
                } else {
                    off = 0;
                    if d <= 96.0 && cur_st.controllable() && !cur_st.modal() {
                        good_j = j;
                        good_len = pads.len();
                        good_frame = frame;
                        good_save = w.ga.tmp.save_state();
                    }
                }
            }
        }
        if !diverged {
            break 'outer;
        }
        // Truncate back to last good on-track point!
        pads.truncate(good_len);
        // Only attempt repair if we still have a real lead and repair budget remains.
        if repairs >= 2 || good_frame + 1 >= route.pts[good_j].frame {
            break 'outer;
        }
        repairs += 1;
        let mut repaired = false;
        for &span in &[80usize, 180usize] {
            let gate = (j + span).min(last);
            if gate <= good_j + 8 {
                continue;
            }
            let record = route.pts[gate].frame;
            if good_frame >= record {
                continue;
            }
            w.ga.base.load_state(&good_save)?;
            let from_st = read_state(&w.ga.base, good_frame, true);
            if from_st.modal() {
                break;
            }
            let mut obj = ReachRoute::new(tree, route, good_j, gate, record);
            obj.budget = GaBudget { population: 20, generations: 8, horizon: (gate - good_j + 30).min(300) };
            if !obj.eta(&from_st, &from_st, &mut Mem::default()).frames().is_finite() {
                continue;
            }
            // Build closed-loop camera-turned seed for the repair bridge.
            w.ga.tmp.load_state(&good_save)?;
            let mut rseed = Vec::with_capacity(gate - good_j);
            let mut rcam = from_st.cam_yaw;
            let mut rfr = good_frame;
            for k in good_j..gate {
                let q = turned(route.inputs[k + 1], route.pts[k].cam_yaw as i32 - rcam as i32);
                w.ga.tmp.step_game(q)?;
                rfr += 1;
                rcam = read_state(&w.ga.tmp, rfr, false).cam_yaw;
                rseed.push(q);
            }
            extra_frames += rseed.len() as u64;
            let params = obrrt_search::ga::GaParams { scale: 1.0, ..cfg.ga.params };
            let att = w.ga.attempt_full(&[&obj], &from_st, None, rng, params, Some(&rseed), None)?;
            extra_frames += att.frames;
            if att.segments.first().is_some_and(|s| s.success) {
                let bridge: Vec<GamePad> = att.segments.iter().flat_map(|s| s.inputs.iter().copied()).collect();
                if !bridge.is_empty() && good_frame + (bridge.len() as u32) < record {
                    w.ga.tmp.load_state(&good_save)?;
                    for &p in &bridge {
                        w.ga.tmp.step_game(p)?;
                    }
                    extra_frames += bridge.len() as u64;
                    pads.extend_from_slice(&bridge);
                    frame = good_frame + bridge.len() as u32;
                    j = gate;
                    repaired = true;
                    break;
                }
            }
        }
        if !repaired {
            break 'outer;
        }
    }
    Ok((pads, extra_frames))
}

#[allow(clippy::too_many_arguments)]
pub(crate) fn expand_route(w: &mut Worker, archive: &Archive, tree: &Tree, cfg: &Config, route: &Route, src: usize, mut rng: SmallRng) -> Result<GaOut> {
    let cell = &archive.cells[src];
    let p = cell.p();
    let last = route.pts.len() - 1;
    let carry_end = if cfg.speed.to_frame > 0 {
        (cfg.speed.to_frame as usize + 1200).min(last)
    } else {
        last
    };
    let mut pick = None;
    let mut long_shortcut = false;
    if let Some(a) = route.anchor(archive, cell).filter(|&a| a < last) {
        // 10% zero-GA fast frame trim: delete 1, 2, 4, or 8 frames at `a` and camera-carry!
        if rng.random_bool(0.10) && a + 16 < last {
            let n = [1usize, 2, 4, 8][rng.random_range(0..4)];
            archive.restore(&mut w.ga.tmp, cell.node as usize)?;
            let st0 = read_state(&w.ga.tmp, cell.frames, false);
            if st0.controllable() && !st0.modal() && cell.frames < route.pts[a + n].frame {
                let (full_pads, extra) = carry_and_repair(w, tree, route, cfg, Vec::new(), cell.frames, a + n, carry_end, &mut rng)?;
                if !full_pads.is_empty() {
                    archive.restore(&mut w.ga.tmp, cell.node as usize)?;
                    let r = play_on(&mut w.ga.tmp, archive, tree, cfg, src, full_pads, false, true)?;
                    let frames = extra + r.inputs.len() as u64;
                    return Ok(GaOut { src, p, op: Operator::Ga, parts: vec![r], kind: Some("Speed::Trim"), met: true, eligible: 1, frames });
                }
            }
        }
        let a_phase = route.pts[a].phase;
        let a_rc = route.pts[a].red_coins;
        let a_coins = route.pts[a].coins.max(cell.coins);
        // Find end of current `(zone, stars, keys, act, red_coins, coins)` phase (up to 1800f ahead) so
        // long-range unseeded Move-Library GA jumps straight over 300..1800f loops without skipping coins!
        let mut phase_end = a;
        let max_scan = (a + 1800).min(last);
        while phase_end < max_scan
            && route.pts[phase_end + 1].phase == a_phase
            && route.pts[phase_end + 1].red_coins == a_rc
            && route.pts[phase_end + 1].coins <= a_coins
        {
            phase_end += 1;
        }
        let try_long = phase_end > a + 300 && rng.random_bool(0.45);
        for _ in 0..4 {
            let t = if try_long {
                long_shortcut = true;
                let lo_t = (a + 250).min(phase_end);
                rng.random_range(lo_t..=phase_end)
            } else {
                long_shortcut = false;
                let lens = [32usize, 64, 128, 256, 512];
                let dl = lens[rng.random_range(0..lens.len())];
                (a + dl).min(last)
            };
            let rp = &route.pts[t];
            let record = archive.find(&rp.key).map_or(rp.frame, |i| archive.cells[i].frames.min(rp.frame));
            if cell.frames < record {
                pick = Some((a, t, record));
                break;
            }
        }
    }
    let fallback = |w: &mut Worker, rng: &mut SmallRng| -> Result<GaOut> {
        let (op, inputs) = plan(archive, cfg, src, rng);
        let r = w.play(archive, tree, cfg, src, inputs, false)?;
        let frames = r.inputs.len() as u64;
        Ok(GaOut { src, p, op, parts: vec![r], kind: None, met: false, eligible: 0, frames })
    };
    let Some((a, t, record)) = pick else { return fallback(w, &mut rng) };
    archive.restore(&mut w.ga.base, cell.node as usize)?;
    let st = read_state(&w.ga.base, cell.frames, true);
    let obj = ReachRoute::new(tree, route, a, t, record);
    if st.modal() || !obj.eta(&st, &st, &mut Mem::default()).frames().is_finite() {
        return fallback(w, &mut rng);
    }
    let mut frames = 0u64;
    // Local windows: 80% seeded with closed-loop camera-turned route inputs (so GA starts at
    // 100% valid completion and immediately optimizes Long Jumps / Dive Rollouts / corners!).
    // Long-range shortcuts: unseeded Move-Library GA to jump right over multi-hundred-frame loops!
    let use_seed = cfg.speed.ga_seed && !long_shortcut && rng.random_bool(0.80);
    let turned_seed: Option<Vec<GamePad>> = if use_seed {
        w.ga.tmp.sync_from(&w.ga.base)?;
        let mut s = Vec::with_capacity(t - a);
        let mut cam = st.cam_yaw;
        let mut fr = cell.frames;
        for k in a..t {
            let pad = turned(route.inputs[k + 1], route.pts[k].cam_yaw as i32 - cam as i32);
            w.ga.tmp.step_game(pad)?;
            fr += 1;
            cam = read_state(&w.ga.tmp, fr, false).cam_yaw;
            s.push(pad);
        }
        frames += s.len() as u64;
        Some(s)
    } else {
        None
    };
    let params = obrrt_search::ga::GaParams { scale: 1.0, ..cfg.ga.params };
    let att = w.ga.attempt_full(&[&obj], &st, None, &mut rng, params, turned_seed.as_deref(), None)?;
    let met = att.segments.first().is_some_and(|s| s.success);
    frames += att.frames;
    let winner: Vec<GamePad> = att.segments.iter().flat_map(|s| s.inputs.iter().copied()).collect();
    let mut parts = Vec::new();
    if !winner.is_empty() {
        let win_end_frame = cell.frames + winner.len() as u32;
        let full_pads = if met && win_end_frame < record && t < carry_end {
            // Immediately camera-carry + repair downstream right on this parallel worker!
            w.ga.tmp.sync_from(&w.ga.base)?;
            for &pad in &winner {
                w.ga.tmp.step_game(pad)?;
            }
            frames += winner.len() as u64;
            let (carried, extra) = carry_and_repair(w, tree, route, cfg, winner, win_end_frame, t, carry_end, &mut rng)?;
            frames += extra;
            carried
        } else {
            winner
        };
        // Always restore the exact true `cell.node` state before `play_on`, because
        // `carry_and_repair` uses `w.ga.base` as scratch during repair bridges!
        archive.restore(&mut w.ga.tmp, cell.node as usize)?;
        frames += full_pads.len() as u64;
        parts.push(play_on(&mut w.ga.tmp, archive, tree, cfg, src, full_pads, false, true)?);
    }
    Ok(GaOut { src, p, op: Operator::Ga, parts, kind: Some("Speed::ReachRoute"), met, eligible: 1, frames })
}

/// Find reachable spatial loop-shortcuts ahead of `a` in the same `(zone, stars, keys, act, red_coins)`
/// phase where straight-line travel time is much shorter than the route's duration `k - a`,
/// never silently skipping coins (`route.pts[k].coins <= route.pts[a].coins` or `cell_coins >= route.pts[k].coins`).
fn find_spatial_shortcut(route: &Route, a: usize, last: usize, cell_coins: i16, rng: &mut SmallRng) -> Option<(usize, usize)> {
    let a_phase = route.pts[a].phase;
    let a_rc = route.pts[a].red_coins;
    let a_coins = route.pts[a].coins;
    let a_pos = route.pts[a].pos;
    let max_scan = (a + 1800).min(last);
    let mut phase_end = a;
    while phase_end < max_scan
        && route.pts[phase_end + 1].phase == a_phase
        && route.pts[phase_end + 1].red_coins == a_rc
    {
        phase_end += 1;
    }
    if phase_end <= a + 80 {
        return None;
    }
    let mut cands: Vec<(usize, f64, usize)> = Vec::new();
    let mut k = a + 80;
    while k <= phase_end {
        if route.pts[k].coins <= a_coins || cell_coins >= route.pts[k].coins {
            let dt = (k - a) as f64;
            let min_f = frames_for(dist(a_pos, route.pts[k].pos));
            if min_f <= 180.0 && min_f * 1.35 + 24.0 < dt {
                let saving = dt - min_f;
                let h = ((min_f * 1.65) as usize + 45).min((k - a).saturating_sub(1)).min(300);
                cands.push((k, saving, h));
            }
        }
        k += 16;
    }
    if cands.is_empty() {
        return None;
    }
    // Weight candidates by potential frame saving so big loops & corner cuts win!
    let total: f64 = cands.iter().map(|c| c.1).sum();
    let mut pick = rng.random::<f64>() * total;
    for &(t, w, h) in &cands {
        if pick < w {
            return Some((t, h));
        }
        pick -= w;
    }
    cands.last().map(|&(t, _, h)| (t, h))
}

/// Self-contained route speedup job planned on the coordinator (reading
/// `&Archive`) and executed 100% lock-free on an async worker thread.
pub(crate) enum RoutePlan {
    Trim { a_next: usize, carry_end: usize },
    Reach { anchor: usize, target: usize, record: u32, long_shortcut: bool, horizon_cap: Option<usize>, carry_end: usize },
}

/// Coordinator-side planner for async route speedup jobs.
pub(crate) fn plan_route_job(
    archive: &Archive,
    cfg: &Config,
    route: &Route,
    src: usize,
    rng: &mut SmallRng,
) -> Option<RoutePlan> {
    let cell = &archive.cells[src];
    let last = route.pts.len().saturating_sub(1);
    let carry_end = if cfg.speed.to_frame > 0 {
        (cfg.speed.to_frame as usize + 600).min(last)
    } else {
        last
    };
    let a = route.anchor(archive, cell).filter(|&a| a < last)?;
    // 12% zero-GA fast frame trim: delete 1, 2, 4, 8, or 16 frames at `a` and camera-carry!
    if rng.random_bool(0.12) && a + 20 < last {
        let n = [1usize, 2, 4, 8, 16][rng.random_range(0..5)];
        if cell.frames < route.pts[a + n].frame {
            return Some(RoutePlan::Trim { a_next: a + n, carry_end });
        }
    }
    // 50% spatial loop-skip when a genuinely reachable big shortcut exists ahead of `a`!
    if rng.random_bool(0.50)
        && let Some((t, h)) = find_spatial_shortcut(route, a, last, cell.coins, rng)
    {
        let rp = &route.pts[t];
        let record = archive.find(&rp.key).map_or(rp.frame, |i| archive.cells[i].frames.min(rp.frame));
        if cell.frames < record {
            return Some(RoutePlan::Reach {
                anchor: a,
                target: t,
                record,
                long_shortcut: true,
                horizon_cap: Some(h),
                carry_end,
            });
        }
    }
    for _ in 0..4 {
        let lens = [24usize, 48, 96, 160, 256];
        let dl = lens[rng.random_range(0..lens.len())];
        let t = (a + dl).min(last);
        let rp = &route.pts[t];
        let record = archive.find(&rp.key).map_or(rp.frame, |i| archive.cells[i].frames.min(rp.frame));
        if cell.frames < record {
            return Some(RoutePlan::Reach {
                anchor: a,
                target: t,
                record,
                long_shortcut: false,
                horizon_cap: None,
                carry_end,
            });
        }
    }
    None
}

/// Lock-free worker execution of a [`RoutePlan`] starting from `save` at
/// `cell_frames`. Returns `(runs, kind, met, sim_frames)`.
#[allow(clippy::too_many_arguments)]
pub(crate) fn run_route_job(
    w: &mut Worker,
    tree: &Tree,
    cfg: &Config,
    route: &Route,
    save: &SaveState,
    cell_frames: u32,
    plan: RoutePlan,
    mut rng: SmallRng,
) -> Result<(Vec<(Vec<GamePad>, bool)>, &'static str, bool, u64)> {
    match plan {
        RoutePlan::Trim { a_next, carry_end } => {
            w.ga.tmp.load_state(save)?;
            let st0 = read_state(&w.ga.tmp, cell_frames, false);
            if !st0.controllable() || st0.modal() {
                return Ok((Vec::new(), "Speed::Trim", false, 0));
            }
            let (full_pads, extra) = carry_and_repair(w, tree, route, cfg, Vec::new(), cell_frames, a_next, carry_end, &mut rng)?;
            let met = !full_pads.is_empty();
            let runs = if met { vec![(full_pads, true)] } else { Vec::new() };
            Ok((runs, "Speed::Trim", met, extra))
        }
        RoutePlan::Reach { anchor: a, target: t, record, long_shortcut, horizon_cap, carry_end } => {
            w.ga.base.load_state(save)?;
            let st = read_state(&w.ga.base, cell_frames, true);
            let mut obj = ReachRoute::new(tree, route, a, t, record);
            if let Some(h) = horizon_cap {
                obj = obj.with_horizon(h);
            }
            if st.modal() || !obj.eta(&st, &st, &mut Mem::default()).frames().is_finite() {
                return Ok((Vec::new(), "Speed::ReachRoute", false, 0));
            }
            let mut frames = 0u64;
            let use_seed = cfg.speed.ga_seed && !long_shortcut && rng.random_bool(0.80);
            let turned_seed: Option<Vec<GamePad>> = if use_seed {
                w.ga.tmp.sync_from(&w.ga.base)?;
                let mut s = Vec::with_capacity(t - a);
                let mut cam = st.cam_yaw;
                let mut fr = cell_frames;
                for k in a..t {
                    let pad = turned(route.inputs[k + 1], route.pts[k].cam_yaw as i32 - cam as i32);
                    w.ga.tmp.step_game(pad)?;
                    fr += 1;
                    cam = read_state(&w.ga.tmp, fr, false).cam_yaw;
                    s.push(pad);
                }
                frames += s.len() as u64;
                Some(s)
            } else {
                None
            };
            let params = obrrt_search::ga::GaParams { scale: 1.0, ..cfg.ga.params };
            let att = w.ga.attempt_full(&[&obj], &st, None, &mut rng, params, turned_seed.as_deref(), None)?;
            let met = att.segments.first().is_some_and(|s| s.success);
            frames += att.frames;
            let winner: Vec<GamePad> = att.segments.iter().flat_map(|s| s.inputs.iter().copied()).collect();
            if winner.is_empty() {
                return Ok((Vec::new(), "Speed::ReachRoute", met, frames));
            }
            let win_end_frame = cell_frames + winner.len() as u32;
            let full_pads = if met && win_end_frame < record && t < carry_end {
                w.ga.tmp.sync_from(&w.ga.base)?;
                for &pad in &winner {
                    w.ga.tmp.step_game(pad)?;
                }
                frames += winner.len() as u64;
                let (carried, extra) = carry_and_repair(w, tree, route, cfg, winner, win_end_frame, t, carry_end, &mut rng)?;
                frames += extra;
                carried
            } else {
                winner
            };
            Ok((vec![(full_pads, true)], "Speed::ReachRoute", met, frames))
        }
    }
}

// ---------- selection, propagation, stats ----------

/// Route frames over which [`Speed::gap`] measures a lost lead.
const GAP: usize = 150;
/// Most recently improved cells kept for selection.
const RECENT: usize = 64;
/// Propagation queue cap: grafts past it are dropped (and forgotten, so the
/// dedupe set never holds more than the queue).
const PROP_CAP: usize = 1 << 16;

#[derive(Default, Clone, Copy, Debug)]
pub struct PropStats {
    pub queued: u64,
    pub dropped: u64,
    pub tried: u64,
    pub frames: u64,
    /// Cells the replays replaced by a faster state, and added.
    pub improved: u64,
    pub added: u64,
}

pub struct Speed {
    pub route: Arc<Route>,
    /// Recently improved cells, newest last.
    recent: VecDeque<u32>,
    /// Grafts: (improved cell, child node of its old node).
    queue: VecDeque<(u32, u32)>,
    /// The queued pairs (only those: a pair is forgotten when taken or
    /// dropped, so this is bounded by the queue; cf. the reroute.rs leak).
    seen: HashSet<(u32, u32)>,
    /// Best arrival frame per route `ZoneEntry`, and pending full-suffix cascades.
    entry_best: Vec<u32>,
    zone_queue: VecDeque<(u32, usize)>,
    /// Newly added or faster `busy` cells (star dances, key dances, save menus,
    /// Grand Star cutscene) queued for immediate 1-shot `PressThrough` so faster
    /// stars/keys ALWAYS exit cleanly to the hub and trigger `ZoneEntry` cascades!
    busy_queue: VecDeque<u32>,
    busy_seen: HashSet<u32>,
    pub prop: PropStats,
    /// Times each cell's best was replaced (by cell id).
    pub imp: Vec<u16>,
}

impl Speed {
    pub fn new(route: Route) -> Speed {
        let entry_best = route.zone_entries.iter().map(|e| route.pts[e.idx].frame).collect();
        Speed {
            route: Arc::new(route),
            recent: VecDeque::new(),
            queue: VecDeque::new(),
            seen: HashSet::new(),
            entry_best,
            zone_queue: VecDeque::new(),
            busy_queue: VecDeque::new(),
            busy_seen: HashSet::new(),
            prop: PropStats::default(),
            imp: Vec::new(),
        }
    }

    pub fn push_busy(&mut self, cell: u32) {
        if self.busy_queue.len() < 512 && self.busy_seen.insert(cell) {
            self.busy_queue.push_back(cell);
        }
    }

    pub fn pop_busy(&mut self) -> Option<u32> {
        let c = self.busy_queue.pop_front()?;
        self.busy_seen.remove(&c);
        Some(c)
    }

    /// Branch-and-Bound zone-exit dominance ceiling: the maximum `entry_best`
    /// across ALL route next-zone exits from `(zone, stars, keys, ddd_sub)`. Any bucket
    /// in `(zone, stars, keys, ddd_sub)` with `frames >= max_exit` can never beat any
    /// downstream exit of that place, so `Speed::select` refuses to sample it.
    pub fn max_exit_frame(&self, zone: u32, stars: i16, keys: u8, ddd_sub: i32) -> Option<u32> {
        let eids = self.route.entry_by_place.get(&(zone, stars, keys))?;
        let mut max_f = 0u32;
        let mut any = false;
        for &eid in eids {
            if self.route.zone_entries[eid].ddd_sub != ddd_sub {
                continue;
            }
            if let Some(&next_best) = self.entry_best.get(eid + 1) {
                max_f = max_f.max(next_best);
                any = true;
            }
        }
        any.then_some(max_f)
    }

    /// Whether cell `c` is strictly dominated by all known exits of its
    /// `(zone, stars, keys, ddd_sub)` place on the route.
    pub fn dominated(&self, a: &Archive, c: &Cell) -> bool {
        if c.dominated {
            return true;
        }
        let (Some(keys), Some(stars)) = progress(c) else { return false };
        let z = a.nodes[c.node as usize].zone;
        let ddd = key_ddd_sub(&c.key);
        self.max_exit_frame(z, stars, keys, ddd).is_some_and(|cap| c.frames >= cap)
    }

    /// Check if `cell` reached any route `ZoneEntry` strictly faster than the
    /// best known arrival there; if `enqueue` is true, enqueue a full suffix cascade.
    pub fn check_zone_entry(&mut self, a: &Archive, cell: u32, min_eid: usize) {
        let c = &a.cells[cell as usize];
        let (Some(keys), Some(stars)) = progress(c) else { return };
        let z = a.nodes[c.node as usize].zone;
        let ddd = key_ddd_sub(&c.key);
        let Some(eids) = self.route.entry_by_place.get(&(z, stars, keys)) else { return };
        let cpos = c.pos.map(|v| v as f32);
        for &eid in eids {
            if eid < min_eid {
                continue;
            }
            let e = &self.route.zone_entries[eid];
            if e.ddd_sub != ddd {
                continue;
            }
            if c.frames < self.entry_best[eid] && c.busy == e.busy && (e.busy || dist(cpos, e.pos) <= 220.0) {
                self.entry_best[eid] = c.frames;
                self.zone_queue.push_back((cell, eid));
            }
        }
    }

    pub fn pop_zone(&mut self) -> Option<(u32, usize)> {
        self.zone_queue.pop_front()
    }

    /// Cell `i` was replaced by a faster state.
    pub fn note(&mut self, i: u32) {
        if self.imp.len() <= i as usize {
            self.imp.resize(i as usize + 1, 0);
        }
        self.imp[i as usize] = self.imp[i as usize].saturating_add(1);
        self.recent.retain(|&c| c != i);
        if self.recent.len() == RECENT {
            self.recent.pop_front();
        }
        self.recent.push_back(i);
    }

    pub fn push(&mut self, cell: u32, child: u32) {
        if !self.seen.insert((cell, child)) {
            return;
        }
        if self.queue.len() >= PROP_CAP {
            self.seen.remove(&(cell, child));
            self.prop.dropped += 1;
            return;
        }
        self.queue.push_back((cell, child));
        self.prop.queued += 1;
    }

    pub fn pop(&mut self) -> Option<(u32, u32)> {
        let g = self.queue.pop_front()?;
        self.seen.remove(&g);
        Some(g)
    }

    pub fn queue_len(&self) -> (usize, usize) {
        (self.queue.len(), self.seen.len())
    }

    /// Frames the best cell with route state `t`'s key is ahead of the route
    /// there (0 without one).
    pub fn lead(&self, a: &Archive, t: usize) -> i64 {
        let r = &self.route;
        let first = r.index_of(&r.pts[t].key).unwrap_or(t);
        a.find(&r.pts[t].key).map_or(0, |i| (r.pts[first].frame as i64 - a.cells[i].frames as i64).max(0))
    }

    /// How much of the lead at route state `t` is lost by [`GAP`] frames
    /// later: where a saving stopped carrying downstream.
    pub fn gap(&self, a: &Archive, t: usize) -> i64 {
        self.lead(a, t) - self.lead(a, (t + GAP).min(self.route.pts.len() - 1))
    }

    /// `OSS_SELECT=route`: the base cell of an expansion.
    /// - 1/2: the route state with the largest [`Speed::gap`] of 4 drawn
    ///   uniformly from the route's start to its end (the first of equals),
    ///   and the cell holding its key: uniform while nothing is saved, then
    ///   biased to where a saving stops propagating (the time that could
    ///   still be saved downstream);
    /// - 1/4: one of the 64 most recently improved cells (an improvement
    ///   opens new savings right after it);
    /// - 1/4 (and when the above has no cell): any cell, uniformly (with a
    ///   corridor, every cell is a corridor cell).
    ///
    /// Deterministic: draws only from the run's rng.
    pub fn select(&self, a: &Archive, rng: &mut impl Rng, from_frame: u32, to_frame: u32) -> usize {
        let hi = if to_frame > 0 { (to_frame as usize).min(self.route.pts.len()) } else { self.route.pts.len() };
        let lo = self.route.start.max(from_frame as usize).min(hi.saturating_sub(1));
        let in_win = |f: u32| f >= from_frame && (to_frame == 0 || f <= to_frame);
        let r: f64 = rng.random();
        if r < 0.5 && lo < hi {
            let mut best: Option<(f64, usize)> = None;
            for _ in 0..8 {
                let t = rng.random_range(lo..hi);
                if let Some(i) = a.find(&self.route.pts[t].key)
                    && !self.dominated(a, &a.cells[i])
                {
                    let score = self.gap(a, t) as f64 + 1.5 * self.route.dawdle.get(t).copied().unwrap_or(0.0) as f64;
                    if best.is_none_or(|(bs, _)| score > bs) {
                        best = Some((score, i));
                    }
                }
            }
            if let Some((_, i)) = best {
                return i;
            }
        } else if r < 0.75 && !self.recent.is_empty() {
            for _ in 0..12 {
                let c = self.recent[rng.random_range(0..self.recent.len())] as usize;
                if in_win(a.cells[c].frames) && !a.cells[c].busy && !self.dominated(a, &a.cells[c]) {
                    return c;
                }
            }
        } else if r < 0.90 {
            // Focus on high-progress Milestone Lanes (Boss HP, Whomp King,
            // Big Bully, Key/Grand Star spawned, Red Coins, NearStar, MIPS)
            // inside the active window so shifted bosses/stars immediately
            // finish cleanly and cascade downstream!
            let mut active_groups: Vec<usize> = Vec::new();
            for (gi, g) in a.groups.iter().enumerate() {
                if g.cells.is_empty() || g.lanes.len() <= 1 {
                    continue;
                }
                if g.lanes.iter().any(|l| l.sub_prog > 0) && in_win(g.best_frames) {
                    active_groups.push(gi);
                }
            }
            if !active_groups.is_empty() {
                let gi = active_groups[rng.random_range(0..active_groups.len())];
                let g = &a.groups[gi];
                let prog_lanes: Vec<usize> = g
                    .lanes
                    .iter()
                    .enumerate()
                    .filter(|(_, l)| l.sub_prog > 0 && !l.cells.is_empty())
                    .map(|(li, _)| li)
                    .collect();
                if !prog_lanes.is_empty() {
                    let li = prog_lanes[rng.random_range(0..prog_lanes.len())];
                    let lane = &g.lanes[li];
                    let mut best: Option<(u32, usize)> = None;
                    for _ in 0..12 {
                        let cid = lane.cells[rng.random_range(0..lane.cells.len())] as usize;
                        let cell = &a.cells[cid];
                        if !cell.busy && in_win(cell.frames) && !self.dominated(a, cell) && best.is_none_or(|(bf, _)| cell.frames < bf) {
                            best = Some((cell.frames, cid));
                        }
                    }
                    if let Some((_, cid)) = best {
                        return cid;
                    }
                }
            }
        }
        if from_frame > 0 || to_frame > 0 {
            let mut fallback = None;
            for _ in 0..64 {
                let c = rng.random_range(0..a.cells.len());
                let cell = &a.cells[c];
                if in_win(cell.frames) && !self.dominated(a, cell) {
                    if !cell.busy {
                        return c;
                    }
                    fallback = Some(c);
                }
            }
            if let Some(c) = fallback {
                return c;
            }
            if let Some(i) = a.find(&self.route.pts[lo].key) {
                return i;
            }
        }
        rng.random_range(0..a.cells.len())
    }

    /// Always-on exploration selector inside speedup (`OSS_SPEED_EXPLORE`):
    /// - 50%: picks the least-visited non-dominated cell in the active window
    ///   (strongly preferring off-route frontier cells so newly discovered
    ///   alternative topologies keep growing instead of snapping back to the
    ///   old route).
    /// - 50%: picks an early/high-dawdle stage cell in the active window so
    ///   convoluted/loopy stages automatically spawn fresh alternative branches
    ///   without comparing against any external reference run.
    pub fn select_explore(&self, a: &Archive, rng: &mut impl Rng, from_frame: u32, to_frame: u32) -> usize {
        let hi = if to_frame > 0 { (to_frame as usize).min(self.route.pts.len()) } else { self.route.pts.len() };
        let lo = self.route.start.max(from_frame as usize).min(hi.saturating_sub(1));
        let in_win = |f: u32| f >= from_frame && (to_frame == 0 || f <= to_frame);
        if rng.random_bool(0.5) {
            // Least-visited frontier cell in the active window (bonus for off-route cells!).
            let mut best: Option<(f64, usize)> = None;
            for _ in 0..24 {
                let c = rng.random_range(0..a.cells.len());
                let cell = &a.cells[c];
                if cell.busy || !in_win(cell.frames) || self.dominated(a, cell) {
                    continue;
                }
                let on_route = self.route.index_of(&cell.key).is_some();
                let score = cell.visits as f64 + if on_route { 2.5 } else { 0.0 };
                if best.is_none_or(|(bs, _)| score < bs) {
                    best = Some((score, c));
                }
            }
            if let Some((_, c)) = best {
                return c;
            }
        }
        // High-dawdle / stage-entry anchor in the active window for fresh topology discovery.
        if lo < hi {
            let mut best: Option<(f64, usize)> = None;
            for _ in 0..12 {
                let t = rng.random_range(lo..hi);
                if let Some(i) = a.find(&self.route.pts[t].key)
                    && !a.cells[i].busy
                    && !self.dominated(a, &a.cells[i])
                {
                    let dw = self.route.dawdle.get(t).copied().unwrap_or(0.0) as f64;
                    let score = dw - 0.5 * a.cells[i].visits as f64;
                    if best.is_none_or(|(bs, _)| score > bs) {
                        best = Some((score, i));
                    }
                }
            }
            if let Some((_, i)) = best {
                return i;
            }
        }
        self.select(a, rng, from_frame, to_frame)
    }

    /// The fewest frames of a cell that reached milestone `m`, and that cell.
    pub fn best(&self, a: &Archive, m: &Milestone) -> Option<(u32, usize)> {
        (a.cells.iter().enumerate())
            .filter(|(_, c)| {
                let (keys, stars) = progress(c);
                let ddd = key_ddd_sub(&c.key);
                if ddd < m.ddd_sub {
                    return false;
                }
                match m.kind {
                    MKind::Stars(n) => stars.is_some_and(|s| s >= n),
                    MKind::Keys(n) => keys.is_some_and(|k| k >= n),
                    MKind::Zone(z, s, k) => a.nodes[c.node as usize].zone == z && stars == Some(s) && keys == Some(k),
                }
            })
            .map(|(i, c)| (c.frames, i))
            .min()
    }

    /// The milestone table and totals for stats.json.
    pub fn json(&self, a: &Archive, frames: u64, cfg: &crate::speed::SpeedConfig) -> Value {
        let r = &self.route;
        let ms: Vec<Value> = (r.milestones.iter())
            .map(|m| {
                let b = self.best(a, m).map(|b| b.0);
                json!({"name": m.name, "route_frame": m.frame, "best_frame": b, "saved_frames": b.map(|b| m.frame as i64 - b as i64)})
            })
            .collect();
        let fin = r.milestones.last().and_then(|m| Some((m.frame, self.best(a, m)?.0)));
        let saved_sum: i64 = (r.milestones.iter()).filter_map(|m| Some(m.frame as i64 - self.best(a, m)?.0 as i64)).sum();
        // Route keys whose cell now holds a faster state than the route's.
        let (mut n, mut faster, mut saved) = (0u64, 0u64, 0i64);
        for (k, &t) in &r.by_key {
            if (t as usize) < r.start {
                continue;
            }
            n += 1;
            if let Some(i) = a.find(k)
                && a.cells[i].frames < r.pts[t as usize].frame
            {
                faster += 1;
                saved += (r.pts[t as usize].frame - a.cells[i].frames) as i64;
            }
        }
        let p = &self.prop;
        json!({
            "pipe": r.source, "node": r.node, "route_frames": r.inputs.len(), "route_start": r.start,
            "corridor": cfg.corridor, "select": if cfg.select_route { "route" } else { "default" }, "ga_target": if cfg.ga_route { "route" } else { "registry" },
            "ga_seed": cfg.ga_seed, "prop_share": cfg.prop,
            "milestones": ms,
            "final": r.milestones.last().map(|m| m.name.clone()),
            "saved_frames": fin.map(|f| f.0 as i64 - f.1 as i64), "saved_s": fin.map(|f| (f.0 as f64 - f.1 as f64) / 30.0),
            "saved_s_sum": saved_sum as f64 / 30.0,
            "route_keys": n, "route_keys_faster": faster, "route_keys_saved_frames": saved,
            "improvements_per_mframe": if frames == 0 { 0.0 } else { a.replaced as f64 * 1e6 / frames as f64 },
            "prop": {"queued": p.queued, "dropped": p.dropped, "tried": p.tried, "frames": p.frames, "improved": p.improved, "added": p.added,
                     "queue": self.queue.len(), "seen": self.seen.len()},
        })
    }

    /// One log line: milestones' saved frames.
    pub fn line(&self, a: &Archive) -> String {
        (self.route.milestones.iter())
            .filter(|m| !matches!(m.kind, MKind::Zone(..)))
            .map(|m| format!("{}:{}", m.name, self.best(a, m).map_or("-".into(), |b| format!("{}({:+})", b.0, m.frame as i64 - b.0 as i64))))
            .collect::<Vec<_>>()
            .join(" ")
    }

    /// Last controllable frame index of the route (skips trailing unskippable
    /// Ending/Credits cutscenes so auto-focus windows spend 100% of compute on
    /// active gameplay).
    pub fn active_end(&self) -> usize {
        self.route
            .dawdle
            .iter()
            .rposition(|&d| d > 0.0)
            .map(|i| (i + 120).min(self.route.pts.len().saturating_sub(1)))
            .unwrap_or_else(|| self.route.pts.len().saturating_sub(1))
    }

    /// Partition `[route.start .. active_end]` into overlapping ~8,000f active
    /// focus windows scored by total controllable dawdle (highest fat first),
    /// for 100% hands-off Full-Auto Speedup!
    pub fn auto_windows(&self) -> Vec<(u32, u32, f32)> {
        let lo = self.route.start;
        let hi = self.active_end();
        if hi <= lo + 2000 {
            return vec![(lo as u32, hi as u32, 1.0)];
        }
        let span = 8000usize;
        let step = 6000usize;
        let mut wins = Vec::new();
        let mut s = lo;
        while s < hi {
            let e = (s + span).min(hi);
            let dawdle_sum: f32 = self.route.dawdle[s..=e].iter().sum();
            wins.push((s as u32, e as u32, dawdle_sum));
            if e >= hi {
                break;
            }
            s += step;
        }
        wins.sort_by(|a, b| b.2.total_cmp(&a.2));
        wins
    }

    /// Best `(frames, cell)` reaching the route's final milestone.
    pub fn final_best(&self, a: &Archive) -> Option<(u32, usize)> {
        self.route.milestones.last().and_then(|m| self.best(a, m))
    }

    /// Furthest active (pre-credits) milestone that leads the current full-run
    /// saving (`final_saved`) by at least `min_save` frames: returns
    /// `(name, route_frame, best_frame, extra_lead, cell)`.
    pub fn best_lead_milestone(&self, a: &Archive, final_saved: i64, min_save: i64) -> Option<(String, u32, u32, i64, usize)> {
        let n = self.route.milestones.len();
        if n <= 1 {
            return None;
        }
        let active_end = self.active_end() as u32;
        for m in self.route.milestones[..n - 1].iter().rev() {
            if m.frame > active_end {
                continue;
            }
            if let Some((bf, cell)) = self.best(a, m) {
                let saved = m.frame as i64 - bf as i64;
                let extra = saved - final_saved;
                if extra >= min_save && bf < active_end {
                    return Some((m.name.clone(), m.frame, bf, extra, cell));
                }
            }
        }
        None
    }
}

/// Inputs as a raw .m64 (no header: 4 bytes a frame, buttons big-endian,
/// stick x, stick y), as obrrt2's writer and tree.bin store them; oss2's
/// `load_m64` and nodepath read it.
pub fn write_m64(path: &str, inputs: &[GamePad]) -> Result<()> {
    let mut b = Vec::with_capacity(inputs.len() * 4);
    for p in inputs {
        b.extend_from_slice(&p.button.to_be_bytes());
        b.extend_from_slice(&[p.stick_x as u8, p.stick_y as u8]);
    }
    std::fs::write(format!("{path}.tmp"), &b)?;
    std::fs::rename(format!("{path}.tmp"), path)?;
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::testutil::st;

    const ROOT: &str = r#"{"kind": "Root", "params": {"grid_log2": 10}}"#;

    /// Frame `f`, at x = `x` in castle grounds (16.1) or BoB (9.1), with `stars`.
    fn at(f: u32, x: f32, level: u16, stars: i16) -> St {
        let mut s = st([x, 0.0, 0.0], 0.0, level, 1, 0);
        (s.frame, s.stars) = (f, stars);
        s
    }

    /// Boot (2 frames, not controllable), 10 frames in the grounds, a BoB
    /// entry, a star at frame 20 in BoB.
    fn route(tree: &Tree) -> Route {
        let mut sts = Vec::new();
        for f in 1..=2 {
            let mut s = at(f, 0.0, 16, 0);
            s.action = 0;
            sts.push(s);
        }
        for f in 3..=12 {
            sts.push(at(f, 100.0 * f as f32, 16, 0));
        }
        for f in 13..=25 {
            sts.push(at(f, 100.0 * (f - 13) as f32, 9, if f >= 20 { 1 } else { 0 }));
        }
        let inputs = vec![GamePad::new(0, 0, 0); sts.len()];
        Route::new("test".into(), 0, inputs, &sts, tree)
    }

    #[test]
    fn route_milestones_start_at_control() {
        let tree = Tree::load(ROOT).unwrap();
        let r = route(&tree);
        assert_eq!(r.start, 2);
        let ms: Vec<(String, u32)> = r.milestones.iter().map(|m| (m.name.clone(), m.frame)).collect();
        assert_eq!(ms, vec![("zone 9.1 (0*)".to_string(), 13), ("star 1".to_string(), 20)]);
        assert_eq!(r.index_of(&tree.key(&at(3, 300.0, 16, 0))), Some(0), "the first state with a key");
    }

    #[test]
    fn a_zone_reentered_with_a_star_got_there_is_no_milestone() {
        let tree = Tree::load(ROOT).unwrap();
        // Grounds, BoB, a star in BoB, grounds, BoB again.
        let sts = [at(1, 0.0, 16, 0), at(2, 0.0, 9, 0), at(3, 0.0, 9, 1), at(4, 0.0, 16, 1), at(5, 0.0, 9, 1)];
        let r = Route::new("test".into(), 0, vec![GamePad::new(0, 0, 0); 5], &sts, &tree);
        let ms: Vec<&str> = r.milestones.iter().map(|m| m.name.as_str()).collect();
        assert_eq!(ms, ["zone 9.1 (0*)", "star 1", "zone 16.1 (1*)"]);
    }

    #[test]
    fn corridor_is_distance_within_the_same_phase() {
        let tree = Tree::load(ROOT).unwrap();
        let r = route(&tree);
        let c = Corridor::new(600.0, &r.pts);
        assert!(c.admits(&at(0, 550.0, 16, 0)));
        let mut off = at(0, 500.0, 16, 0);
        off.pos[2] = 590.0;
        assert!(c.admits(&off));
        off.pos[2] = 700.0;
        assert!(!c.admits(&off), "too far from every route state");
        assert!(!c.admits(&at(0, 500.0, 16, 1)), "the route has no grounds state with a star");
        assert!(c.admits(&at(0, 500.0, 9, 1)));
        let mut act = at(0, 500.0, 9, 1);
        act.act = 2;
        assert!(!c.admits(&act), "another act is another phase");
    }

    #[test]
    fn reach_route_done_lost_and_legs() {
        let tree = Tree::load(ROOT).unwrap();
        let r = route(&tree);
        // Anchor: grounds frame 5 (index 4); target: BoB frame 18 (index 17, x 500).
        let o = ReachRoute::new(&tree, &r, 4, 17, 40);
        let m = &mut Mem::default();
        let s0 = at(5, 500.0, 16, 0);
        // In the grounds: to the route's exit (x 1200, frame 12), then 6 frames.
        let e = o.eta(&s0, &s0, m).frames();
        assert!((e - (700.0 / 30.0 + 6.0)).abs() < 1e-6, "{e}");
        // Strict frame bound only (no velocity-bound Lost): frame 5 < record 13 is still alive,
        // while frame 13 >= record 13 is Lost.
        assert!(matches!(ReachRoute::new(&tree, &r, 4, 17, 13).eta(&s0, &s0, m), Eta::Frames(_)));
        assert_eq!(ReachRoute::new(&tree, &r, 4, 17, 5).eta(&s0, &s0, m), Eta::Lost);
        assert_eq!(o.eta(&at(14, 400.0, 9, 0), &s0, m), Eta::Done, "within 150 units");
        assert_eq!(o.eta(&at(14, 900.0, 9, 0), &s0, m), Eta::Done, "the same key (1024-unit cube)");
        assert!(matches!(o.eta(&at(14, 1100.0, 9, 0), &s0, m), Eta::Frames(_)));
        assert_eq!(o.eta(&at(40, 500.0, 9, 0), &s0, m), Eta::Lost, "not sooner than the record");
        assert_eq!(o.eta(&at(14, 500.0, 9, 1), &s0, m), Eta::Lost, "a phase not on the way");
        assert_eq!(o.steer_target(&s0), Some([1200.0, 0.0, 0.0]));
        assert_eq!(o.ga_budget().unwrap().horizon, 13 + 40);
    }

    #[test]
    fn prop_queue_forgets_dropped_and_taken_pairs() {
        let tree = Tree::load(ROOT).unwrap();
        let mut sp = Speed::new(route(&tree));
        for i in 0..PROP_CAP as u32 + 100 {
            sp.push(1, i);
        }
        sp.push(1, 0);
        assert_eq!(sp.queue_len(), (PROP_CAP, PROP_CAP));
        assert_eq!((sp.prop.queued, sp.prop.dropped), (PROP_CAP as u64, 100));
        assert_eq!(sp.pop(), Some((1, 0)));
        assert_eq!(sp.queue_len(), (PROP_CAP - 1, PROP_CAP - 1));
        sp.push(1, 0);
        assert_eq!(sp.queue_len(), (PROP_CAP, PROP_CAP), "a taken pair may be queued again");
    }

    #[test]
    fn recent_keeps_the_newest_improved_cells() {
        let tree = Tree::load(ROOT).unwrap();
        let mut sp = Speed::new(route(&tree));
        for i in 0..100 {
            sp.note(i % 70);
        }
        assert_eq!(sp.recent.len(), RECENT);
        assert_eq!(sp.recent.back(), Some(&29));
        assert_eq!(sp.imp[5], 2);
    }

    #[test]
    fn reach_route_and_spatial_shortcut_preserve_red_coins() {
        use rand::SeedableRng;

        let tree = Tree::load(ROOT).unwrap();
        // Compact LLL red-coin loop: 200 frames in level 22 area 1 where red_coins
        // increments from 1 -> 6 while Mario stays on a compact 400u puzzle and ends
        // right next to frame 10's position (only 20u away!).
        let mut sts = Vec::new();
        for f in 1..=200u32 {
            let rc = (1 + ((f - 1) / 35)).min(6) as i16;
            let x = if f <= 35 || f >= 180 { 0.0 } else { 400.0 };
            let mut s = at(f, x, 22, 10);
            s.red_coins = rc;
            sts.push(s);
        }
        let inputs = vec![GamePad::new(0, 0, 0); sts.len()];
        let r = Route::new("test-rc".into(), 0, inputs, &sts, &tree);

        // 1. find_spatial_shortcut must NOT bridge from rc=1 (idx 5) across red_coins increments to rc=6 (idx 190).
        let mut rng = SmallRng::seed_from_u64(42);
        for _ in 0..32 {
            let sc = find_spatial_shortcut(&r, 5, r.pts.len() - 1, 0, &mut rng);
            assert!(
                sc.is_none(),
                "spatial shortcut must not cross red_coins changes (got {sc:?})"
            );
        }

        // 2. ReachRoute targeting idx 190 (pos=[0,0,0], rc=6) from idx 5 (rc=1):
        let o = ReachRoute::new(&tree, &r, 5, 190, 220);
        let m = &mut Mem::default();
        let mut s_start = at(6, 0.0, 22, 10);
        s_start.red_coins = 1;
        // Standing right on top of target pos (dist=0 <= DONE_DIST) with rc=1 must NOT be Done!
        let e_low = o.eta(&s_start, &s_start, m);
        assert!(
            matches!(e_low, Eta::Frames(_)),
            "ReachRoute must not return Done when s.red_coins (1) < target_red_coins (6), got {e_low:?}"
        );
        // Reaching target pos with rc=6 IS Done.
        let mut s_done = at(120, 10.0, 22, 10);
        s_done.red_coins = 6;
        assert_eq!(o.eta(&s_done, &s_start, m), Eta::Done);
        // Reaching target pos with extra red coins (rc=7 >= 6) IS also Done.
        let mut s_extra = at(120, 10.0, 22, 10);
        s_extra.red_coins = 7;
        assert_eq!(o.eta(&s_extra, &s_start, m), Eta::Done);
    }

    #[test]
    fn reach_route_and_spatial_shortcut_preserve_coins_and_allow_death_exit() {
        use rand::SeedableRng;

        let tree = Tree::load(ROOT).unwrap();
        let mut sts = Vec::new();
        for f in 1..=200u32 {
            let coins = (10 + ((f - 1) / 4)) as i16; // 10 -> 59 coins
            let x = if f <= 20 || f >= 180 { 0.0 } else { 500.0 };
            let mut s = at(f, x, 9, 20);
            s.course = 1;
            s.coins = coins;
            sts.push(s);
        }
        let inputs = vec![GamePad::new(0, 0, 0); sts.len()];
        let r = Route::new("test-coins".into(), 0, inputs, &sts, &tree);

        // 1. find_spatial_shortcut must NOT jump from 11c (idx 5) to 57c (idx 190) when cell has 11c,
        //    but MAY jump if a duped/faster cell already has >= 60c!
        let mut rng = SmallRng::seed_from_u64(7);
        for _ in 0..32 {
            assert!(find_spatial_shortcut(&r, 5, r.pts.len() - 1, 11, &mut rng).is_none());
        }
        let mut saw_jump = false;
        for _ in 0..32 {
            if find_spatial_shortcut(&r, 5, r.pts.len() - 1, 60, &mut rng).is_some() {
                saw_jump = true;
                break;
            }
        }
        assert!(saw_jump, "duped/surplus coin cell must be allowed to take spatial shortcut");

        // 2. ReachRoute targeting idx 190 (pos=[0,0,0], coins=57):
        let o = ReachRoute::new(&tree, &r, 5, 190, 220);
        let m = &mut Mem::default();
        let mut start = at(6, 0.0, 9, 20);
        start.course = 1;
        start.coins = 11;
        // Standing on target with only 20c (< 57c) is NOT Done.
        let mut low_c = at(100, 0.0, 9, 20);
        low_c.course = 1;
        low_c.coins = 20;
        assert!(!o.eta(&low_c, &start, m).done());
        // Reaching target with 57c or 70c (coin substitution / dupe) IS Done.
        let mut ok_c = low_c.clone();
        ok_c.coins = 57;
        assert_eq!(o.eta(&ok_c, &start, m), Eta::Done);
        ok_c.coins = 70;
        assert_eq!(o.eta(&ok_c, &start, m), Eta::Done);
        // Once 100c star (bit 6) is owned, coin count no longer blocks Done.
        let mut done_100c = low_c.clone();
        done_100c.course_stars[0] |= 1 << 6;
        assert_eq!(o.eta(&done_100c, &start, m), Eta::Done);

        // 3. Death-exit unblocked in ReachRoute::eta after gaining a star or cap switch (with lives >= 1).
        let mut dead_no_prog = at(100, 100.0, 9, 20);
        dead_no_prog.lives = 3;
        dead_no_prog.health = 0;
        assert_eq!(o.eta(&dead_no_prog, &start, m), Eta::Lost);

        let mut dead_after_star = at(18, 0.0, 9, 21);
        dead_after_star.lives = 3;
        dead_after_star.health = 0;
        dead_after_star.coins = 57;
        // Not Lost on death check (phase differs here, so check with matching star phase).
        let mut sts_de = Vec::new();
        for f in 1..=20u32 {
            let mut s = at(f, 0.0, 9, if f >= 10 { 21 } else { 20 });
            s.lives = if f >= 15 { 3 } else { 4 };
            sts_de.push(s);
        }
        let r_de = Route::new("test-de".into(), 0, vec![GamePad::new(0, 0, 0); 20], &sts_de, &tree);
        let o_de = ReachRoute::new(&tree, &r_de, 2, 18, 25);
        let start_de = at(3, 0.0, 9, 20);
        assert_eq!(o_de.eta(&dead_after_star, &start_de, m), Eta::Done);

        // Cap-switch death exit (e.g. CotMC / TotWC / VCutM switch pressed + death exit).
        let mut dead_after_cap = at(100, 0.0, 9, 20);
        dead_after_cap.lives = 3;
        dead_after_cap.health = 0;
        dead_after_cap.save_flags = 0x04; // metal cap switch gained
        dead_after_cap.coins = 57;
        assert_eq!(o.eta(&dead_after_cap, &start, m), Eta::Done);
    }
}
