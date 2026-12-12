//! The search side, run from venturi's per-step hook (`run::run_with`) on the
//! coordinator thread.
//!
//! - In: plays peers' replays while foreign frames stay under `budget` of the
//!   search's own, from the deepest cell on the replay's path ([`ingest_pads`]:
//!   the shared prefix isn't played again), measures what each did
//!   to our archive ([`measure`]) and reports it to the network side, which
//!   scores the peer by it (`score::Weights::gain`).
//! - Out: every `period`, picks up to `k` replays worth sharing among the
//!   buckets our own search added or improved since the last round and hands
//!   them to the network side. Novelty first, by the same weights a receiver
//!   scores with: new buckets (less in crowded groups), seconds saved (an
//!   improvement under `min_saved` frames counts for nothing), and above all
//!   stages reached first or sooner. A replay collects the worth on its whole
//!   path, so one that is a prefix of a chosen one is left out (the longer
//!   one carries it); the first pass takes one per group so a round isn't `k`
//!   variations of one place. Buckets a peer gave us aren't re-shared (they
//!   would only echo back to their author).

use std::collections::{HashMap, HashSet, VecDeque};
use std::sync::{Arc, Mutex};
use std::time::{Duration, Instant};

use anyhow::Result;
use venturi::archive::Archive;
use venturi::search::Search;
use sm64_binds::GamePad;
use tokio::sync::mpsc;

use crate::score::{Delta, Weights};
use crate::wire::{self, Hash};

/// What a replay is for the receiver.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Class {
    /// A find from a peer's feed or gossip: scored as news, within the foreign budget.
    Feed,
    /// A peer's periodic refresh: played within its own small budget, never scored.
    Refresh,
    /// A peer's best completion or frontier (asked for once per connection), or
    /// our own copy from the run directory: played in slices, charged to its sender.
    Best,
}

/// A replay fetched from `from`.
pub struct Inbound {
    pub class: Class,
    /// `wire::KIND_*` of the entry it came with.
    pub kind: u8,
    pub from: iroh::EndpointId,
    pub hash: Hash,
    pub pads: Vec<GamePad>,
    /// Its author's zone and entry frame (`wire::Entry`).
    pub zone: u32,
    pub entry_at: u32,
}

#[derive(Debug)]
pub struct Feedback {
    pub from: iroh::EndpointId,
    pub hash: Hash,
    pub delta: Delta,
    pub frames: u64,
    /// The groups whose buckets it added or improved (variety).
    pub groups: Vec<u16>,
    /// Played as a zone slice (see [`ingest_zoned`]).
    pub slice: bool,
    pub class: Class,
}

pub struct Publish {
    pub pads: Vec<GamePad>,
    pub novelty: f32,
    /// The zone it ends in and the frame it entered it.
    pub zone: u32,
    pub entry_at: u32,
}

/// What the node is told about our best replays, to serve them (`Req::Best`).
pub struct BestOffer {
    /// `wire::KIND_COMPLETION` or `KIND_FRONTIER`.
    pub kind: u8,
    pub pads: Vec<GamePad>,
    pub zone: u32,
    pub entry_at: u32,
    pub rank: u64,
    /// If these inputs are a prefix of a replay a peer gave us and we played,
    /// its hash: the node then serves that replay with its author's signature.
    pub origin: Option<Hash>,
}

/// What the search holds, for the node to skip downloads that cannot help.
#[derive(Default, Clone, Debug)]
pub struct LocalView {
    /// Frames of our fastest completion.
    pub completion: Option<u32>,
    /// `(Archive::progress_rank, frames)` of our furthest cell.
    pub frontier: Option<(u64, u32)>,
}

pub type View = Arc<Mutex<LocalView>>;

/// One publish round: the replays, and what our own search gained (by the
/// same weights, peers' contributions taken out) over how many frames, which
/// is the bar a peer's replays have to clear (`score::Scorer::pick`).
pub struct Round {
    pub batch: Vec<Publish>,
    /// The periodic refresh (see [`pick_refresh`]), on top of `batch`.
    pub refresh: Option<Publish>,
    /// Announce our best completion (or frontier) again, as an entry only.
    pub reannounce: bool,
    pub own_gain: f64,
    pub own_frames: u64,
}

#[derive(Clone, Copy, Debug)]
pub struct Opts {
    /// Foreign frames allowed per own frame.
    pub budget: f64,
    /// Foreign frames allowed on top (so a fresh search can take replays at once).
    pub warmup: u64,
    pub period: Duration,
    pub k: usize,
    pub min_saved: u32,
    pub max_frames: u32,
    pub weights: Weights,
    /// Time per search step spent playing peers' replays (at least one).
    pub ingest_time: Duration,
    /// Play replays as zone slices when that pays (see [`ingest_zoned`]).
    pub slices: bool,
    /// Share one refresh replay this often (zero: never).
    pub refresh_every: Duration,
    /// Offer our best replays to the node, to serve (`--no-best` turns it off).
    pub best: bool,
    /// Emulation time per search step for a best or refresh replay.
    pub slice_time: Duration,
}

impl Default for Opts {
    fn default() -> Self {
        Opts { budget: 0.15, warmup: 60_000, period: Duration::from_secs(20), k: 8, min_saved: 15, max_frames: 200_000, weights: Weights::default(), ingest_time: Duration::from_millis(30), slices: true, refresh_every: Duration::from_secs(60), best: true, slice_time: Duration::from_millis(120) }
    }
}

/// An archive's cells (node, frames) and groups (earliest frames, cells).
#[derive(Default, Clone)]
pub struct Snap {
    cells: Vec<(u32, u32)>,
    groups: Vec<(u32, usize)>,
}

impl Snap {
    pub fn of(a: &Archive) -> Snap {
        Snap { cells: a.cells.iter().map(|c| (c.node, c.frames)).collect(), groups: a.groups.iter().map(|g| (g.best_frames, g.cells.len())).collect() }
    }
}

/// One changed cell: index and, if it was improved, the frames saved.
type Change = (usize, Option<u32>);

/// What changed in `a` since `before`.
pub fn changes(before: &Snap, a: &Archive) -> Vec<Change> {
    a.cells
        .iter()
        .enumerate()
        .filter_map(|(i, c)| match before.cells.get(i) {
            Some(&(node, frames)) if node != c.node => Some((i, Some(frames.saturating_sub(c.frames)))),
            Some(_) => None,
            None => Some((i, None)),
        })
        .collect()
}

/// Groups first reached, and earlier reached (index, frames sooner), since `before`.
fn milestones(before: &Snap, a: &Archive) -> (Vec<usize>, Vec<(usize, u32)>) {
    let (mut reached, mut sooner) = (Vec::new(), Vec::new());
    for (g, grp) in a.groups.iter().enumerate() {
        let b = before.groups.get(g).map_or(u32::MAX, |x| x.0);
        if grp.best_frames == u32::MAX {
            continue;
        }
        if b == u32::MAX {
            reached.push(g);
        } else if grp.best_frames < b {
            sooner.push((g, b - grp.best_frames));
        }
    }
    (reached, sooner)
}

/// What `a` gained since `before`.
pub fn measure(before: &Snap, a: &Archive, w: &Weights) -> Delta {
    let mut d = Delta::default();
    let mut new_in: HashMap<u16, usize> = HashMap::new();
    let mut saved_in: HashMap<u16, u32> = HashMap::new();
    for (i, ch) in changes(before, a) {
        let g = a.cells[i].group;
        match ch {
            None => *new_in.entry(g).or_default() += 1,
            Some(f) => {
                d.improved += 1;
                let m = saved_in.entry(g).or_default();
                *m = (*m).max(f);
            }
        }
    }
    for (g, k) in new_in {
        d.added_raw += k;
        d.added += w.added(before.groups.get(g as usize).map_or(0, |x| x.1), k);
    }
    d.saved = saved_in.values().map(|&f| f as u64).sum();
    let (reached, sooner) = milestones(before, a);
    d.reached = reached.len();
    d.ms_saved = sooner.iter().map(|x| x.1 as u64).sum();
    d
}

/// Hot-swaps a running [`Search`]'s Atlas from host-signed JSON and consolidates
/// its archive under the new lenses while preserving the best verified completion
/// and frontier trajectories (old bloated buckets are immediately collected).
pub fn hot_reload_atlas(s: &mut Search, atlas_json: &str) -> Result<(usize, usize)> {
    let mut keep_runs: Vec<Vec<GamePad>> = Vec::new();
    if let Ok(Some(comp)) = s.full_run()
        && !comp.is_empty()
    {
        keep_runs.push(comp);
    }
    let front = s.export_cell();
    if front < s.archive.cells.len() && s.archive.cells[front].frames > 0 {
        let f_pads = s.archive.path(s.archive.cells[front].node as usize);
        if !f_pads.is_empty() && !keep_runs.iter().any(|r| r == &f_pads) {
            keep_runs.push(f_pads);
        }
    }
    s.hot_swap_atlas_json(atlas_json, keep_runs)
}

pub struct Bridge {
    pub o: Opts,
    pub rx: mpsc::Receiver<Inbound>,
    pub fb: mpsc::UnboundedSender<Feedback>,
    pub out: mpsc::UnboundedSender<Round>,
    /// Whether the first step has snapshotted the pre-loaded archive baseline.
    initialized: bool,
    /// The archive at the last round.
    last: Snap,
    /// Nodes that peers' replays put in cells since the last round, and the
    /// groups they reached or sped up (not ours to claim either).
    foreign: HashSet<u32>,
    foreign_groups: HashSet<usize>,
    last_pub: Instant,
    /// The search's frames at the last round, and peers' gain since.
    round_frames: u64,
    foreign_gain: f64,
    pub foreign_frames: u64,
    /// Whether the archive keeps its nodes' children (for [`shared_prefix`]).
    kids: bool,
    /// The archive's nodes and replacements at the last step: fewer means a
    /// fresh archive (speed mode's `Search::reset_for_speedup`).
    seen: (usize, u64),
    /// Speed mode: the frames each route milestone was last published at.
    route_best: HashMap<String, u32>,
    /// Best and refresh replays from the node, and the one being played.
    pub side_rx: Option<mpsc::Receiver<Inbound>>,
    job: Option<Job>,
    pub best_tx: Option<mpsc::UnboundedSender<BestOffer>>,
    pub view: Option<View>,
    best_fp: [Option<(u32, u32)>; 2],
    last_best_check: Instant,
    played_best: VecDeque<(Hash, Arc<Vec<GamePad>>)>,
    recent_tips: VecDeque<u32>,
    rng: rand::rngs::SmallRng,
    last_refresh: Instant,
    /// Frames spent on refresh replays (they have their own budget in the node).
    pub refresh_frames: u64,
}

/// A best or refresh replay being played a slice per step.
struct Job {
    from: iroh::EndpointId,
    hash: Hash,
    class: Class,
    kind: u8,
    /// A replay claimed to be a completion is checked for the Grand Star after it is played.
    check: Option<venturi::search::GoalCheck>,
    pads: Arc<Vec<GamePad>>,
    /// The next slice plays the first `end` frames (what is already ours is skipped).
    end: usize,
    chunk: usize,
    last_skip: usize,
    frames: u64,
    delta: Delta,
    groups: Vec<u16>,
    slices: u32,
    longest: Duration,
    started: Instant,
    snap_before: Snap,
}

/// Tips of off-route branches: cells whose node has no live descendant and is
/// not `best` or one of its ancestors, so that one replay carries a whole
/// branch and nothing on the best run's path is sent as a refresh. Root
/// excluded. Returned as cell indices.
pub fn offroute_tips(a: &Archive, best: u32) -> Vec<usize> {
    let live: Vec<u32> = a.cells.iter().map(|c| c.node).collect();
    let tips: HashSet<u32> = tip_nodes(|n| a.nodes[n as usize].parent, &live, best).into_iter().collect();
    let mut seen = HashSet::new();
    a.cells.iter().enumerate().filter(|(_, c)| c.frames > 0 && tips.contains(&c.node) && seen.insert(c.node)).map(|(i, _)| i).collect()
}

/// The tips among the `live` nodes of a tree (`parent`: -1 at the root, node 0):
/// live nodes with no live descendant that are not `best` or its ancestors.
pub fn tip_nodes(parent: impl Fn(u32) -> i32, live: &[u32], best: u32) -> Vec<u32> {
    let mut on_route: HashSet<u32> = HashSet::new();
    let mut n = best as i32;
    while n >= 0 && on_route.insert(n as u32) {
        n = parent(n as u32);
    }
    let mut has_live_desc: HashSet<u32> = HashSet::new();
    for &l in live {
        let mut p = parent(l);
        while p >= 0 && has_live_desc.insert(p as u32) {
            p = parent(p as u32);
        }
    }
    let mut seen = HashSet::new();
    live.iter().copied().filter(|&n| n != 0 && !on_route.contains(&n) && !has_live_desc.contains(&n) && seen.insert(n)).collect()
}

/// One off-route tip, uniformly at random, skipping those over `max_frames`
/// and the nodes in `recent`. `None` if there is none.
pub fn pick_offroute(a: &Archive, best: u32, recent: &VecDeque<u32>, max_frames: u32, rng: &mut impl rand::Rng) -> Option<usize> {
    let tips: Vec<usize> = offroute_tips(a, best).into_iter().filter(|&i| a.cells[i].frames <= max_frames && !recent.contains(&a.cells[i].node)).collect();
    if tips.is_empty() { None } else { Some(tips[rng.random_range(0..tips.len())]) }
}

/// The deepest cell on `pads`: a cell whose node's inputs from power-on are a
/// prefix of `pads`, and that prefix's length. Walks the input tree from the
/// root, so it needs [`Archive::keep_kids`]; else (or if nothing deeper
/// matches) cell 0, power-on, at 0.
pub fn shared_prefix(a: &Archive, pads: &[GamePad]) -> (usize, usize) {
    shared_prefix_from(a, 0, pads)
}

/// [`shared_prefix`] of inputs played from cell `from` rather than power-on:
/// the deepest cell below it whose inputs since `from` are a prefix of `pads`
/// (else `from` itself, at 0).
pub fn shared_prefix_from(a: &Archive, from: usize, pads: &[GamePad]) -> (usize, usize) {
    // Every node whose whole path matches, with its path's length. Several
    // can match at once (a kid whose inputs are a prefix of a sibling's).
    let mut matched: HashMap<u32, usize> = HashMap::new();
    let mut stack = vec![(a.cells[from].node, 0usize)];
    while let Some((n, len)) = stack.pop() {
        matched.insert(n, len);
        for &k in a.kids(n as usize) {
            let seg = a.inputs(k as usize);
            if pads.get(len..len + seg.len()) == Some(seg) {
                stack.push((k, len + seg.len()));
            }
        }
    }
    a.cells.iter().enumerate().filter_map(|(i, c)| matched.get(&c.node).map(|&l| (i, l))).max_by_key(|x| x.1).unwrap_or((from, 0))
}

/// Plays a replay from power-on as [`Search::seed`] does, but only the part
/// after its [`shared_prefix`] with the archive: the cells on that prefix are
/// already ours, at the same frames, so this keeps the same new or faster
/// cells. Returns the cells changed, the frames emulated (restoring the start
/// cell, then the rest) and the frames skipped. The archive must keep kids.
pub fn ingest_pads(s: &mut Search, mut pads: Vec<GamePad>) -> Result<(usize, u64, usize)> {
    let (cell, skip) = shared_prefix(&s.archive, &pads);
    if skip == pads.len() {
        return Ok((0, 0, skip));
    }
    let restore = s.archive.nodes[s.archive.cells[cell].node as usize].replay as u64;
    let (changed, played) = s.seed_from(cell, pads.split_off(skip))?;
    Ok((changed, restore + played as u64, skip))
}

/// Our earliest cell that entered `zone` (its frames), if any.
pub fn best_entry(a: &Archive, zone: u32) -> Option<(usize, u32)> {
    let entries: HashSet<u32> = a.entries(zone).iter().copied().collect();
    a.cells.iter().enumerate().filter(|(_, c)| entries.contains(&c.node)).map(|(i, c)| (i, c.frames)).min_by_key(|x| x.1)
}

/// A peer's replay that entered its last zone at `entry_at`, played zone-relative
/// when that pays: if our path parts from it before it enters the zone (a
/// different route there) and we enter the zone no later than it does, only
/// its part in the zone is played, from our earliest entry. The movement in a
/// level often carries over whichever way it was entered; if it doesn't, the
/// peer is charged for it like any other replay. A replay that enters sooner
/// than we do, or a zone we haven't reached, is played whole (its way in is
/// the news). Returns the frames emulated and whether it was played as a slice.
pub fn ingest_zoned(s: &mut Search, pads: Vec<GamePad>, zone: u32, entry_at: u32) -> Result<(u64, bool)> {
    let at = entry_at as usize;
    if at > 0
        && at < pads.len()
        && shared_prefix(&s.archive, &pads).1 < at
        && let Some((entry, frames)) = best_entry(&s.archive, zone)
        && frames <= entry_at
    {
        // Slices from one peer often extend each other: as with whole
        // replays, the part already played from this entry isn't played again.
        let slice = &pads[at..];
        let (cell, skip) = shared_prefix_from(&s.archive, entry, slice);
        if skip == slice.len() {
            return Ok((0, true));
        }
        let restore = s.archive.nodes[s.archive.cells[cell].node as usize].replay as u64;
        let (_, played) = s.seed_from(cell, slice[skip..].to_vec())?;
        return Ok((restore + played as u64, true));
    }
    Ok((ingest_pads(s, pads)?.1, false))
}

impl Bridge {
    /// Connects the node's best, refresh and view ends.
    pub fn attach(&mut self, side: mpsc::Receiver<Inbound>, best: mpsc::UnboundedSender<BestOffer>, view: View) {
        self.side_rx = Some(side);
        self.best_tx = Some(best);
        self.view = Some(view);
    }

    pub fn new(o: Opts, rx: mpsc::Receiver<Inbound>, fb: mpsc::UnboundedSender<Feedback>, out: mpsc::UnboundedSender<Round>) -> Bridge {
        Bridge { o, rx, fb, out, initialized: false, last: Snap::default(), foreign: HashSet::new(), foreign_groups: HashSet::new(), last_pub: Instant::now(), round_frames: 0, foreign_gain: 0.0, foreign_frames: 0, kids: false, seen: (0, 0), route_best: HashMap::new(), side_rx: None, job: None, best_tx: None, view: None, best_fp: [None; 2], last_best_check: Instant::now(), played_best: VecDeque::new(), recent_tips: VecDeque::new(), rng: rand::SeedableRng::from_os_rng(), last_refresh: Instant::now(), refresh_frames: 0 }
    }

    fn sync_baseline(&mut self, a: &Archive, frames: u64, speed: Option<&venturi::speed::Speed>) {
        let now = (a.nodes.len(), a.replaced);
        if !self.initialized {
            // Snapshot any pre-loaded seeds / route.m64 so round 1 doesn't
            // inflate own_rate() or spam pre-loaded milestones as new.
            self.initialized = true;
            self.last = Snap::of(a);
            self.round_frames = frames;
            self.last_pub = Instant::now();
            if let Some(sp) = speed {
                for m in &sp.route.milestones {
                    if let Some((f, _)) = sp.best(a, m) {
                        self.route_best.insert(m.name.clone(), f);
                    }
                }
            }
        } else if now.0 < self.seen.0 || now.1 < self.seen.1 {
            // A fresh archive: what we knew of the old one (cell indices, nodes,
            // the input tree) no longer applies, and its seed route isn't news.
            self.last = Snap::of(a);
            self.foreign.clear();
            self.foreign_groups.clear();
            self.foreign_gain = 0.0;
            self.kids = false;
        }
        self.seen = now;
    }

    fn maybe_publish(&mut self, a: &Archive, frames: u64, speed: Option<&venturi::speed::Speed>) {
        if self.last_pub.elapsed() >= self.o.period {
            self.last_pub = Instant::now();
            let total = self.o.weights.gain(&measure(&self.last, a, &self.o.weights));
            let own_gain = (total - std::mem::take(&mut self.foreign_gain)).max(0.0);
            let own_frames = frames.saturating_sub(std::mem::replace(&mut self.round_frames, frames));
            let mut batch = self.route_leads_of(a, speed);
            batch.extend(self.pick(a));
            let _ = self.out.send(Round { batch, refresh: None, reannounce: false, own_gain, own_frames });
        }
    }

    pub fn step(&mut self, s: &mut Search) -> Result<()> {
        self.sync_baseline(&s.archive, s.frames, s.speed.as_ref());
        // Steps come as often as the search's rollouts finish (with one worker
        // and long GA jobs, about once a second), so play what's waiting for
        // up to `ingest_ms` each step, not one replay.
        self.play_side(s);
        let t = Instant::now();
        while (self.foreign_frames as f64) < self.o.budget * s.frames as f64 + self.o.warmup as f64
            && t.elapsed() < self.o.ingest_time
            && let Ok(r) = self.rx.try_recv()
        {
            self.ingest(s, r);
        }
        self.maybe_publish(&s.archive, s.frames, s.speed.as_ref());
        self.maybe_refresh(s);
        self.maybe_offer_best(s);
        Ok(())
    }

    /// Every `refresh_every`: one off-route bucket's replay (see [`pick_offroute`]),
    /// on top of the round's batch. The best completion's re-announcement is the
    /// node's (it only needs the hash).
    fn maybe_refresh(&mut self, s: &Search) {
        if self.o.refresh_every.is_zero() || self.last_refresh.elapsed() < self.o.refresh_every || !self.initialized {
            return;
        }
        self.last_refresh = Instant::now();
        let a = &s.archive;
        let best_cell = s.goal_cell().unwrap_or_else(|| s.export_cell());
        let Some(best) = a.cells.get(best_cell).map(|c| c.node) else { return };
        let Some(i) = pick_offroute(a, best, &self.recent_tips, self.o.max_frames, &mut self.rng) else {
            let _ = self.out.send(Round { batch: Vec::new(), refresh: None, reannounce: self.o.best, own_gain: 0.0, own_frames: 0 });
            return;
        };
        let node = a.cells[i].node;
        self.recent_tips.push_back(node);
        while self.recent_tips.len() > 32 {
            self.recent_tips.pop_front();
        }
        let pads = a.path(node as usize);
        let entry_at = (pads.len() - a.since_entry(node as usize).len()) as u32;
        let p = Publish { pads, novelty: 0.0, zone: a.nodes[node as usize].zone, entry_at };
        let _ = self.out.send(Round { batch: Vec::new(), refresh: Some(p), reannounce: self.o.best, own_gain: 0.0, own_frames: 0 });
    }

    /// Every few seconds: if our best completion or furthest replay is another
    /// cell than the last time, hand it to the node to serve; and update what
    /// the node uses to skip downloads.
    fn maybe_offer_best(&mut self, s: &mut Search) {
        if self.view.is_none() || self.last_best_check.elapsed() < Duration::from_secs(5) || !self.initialized || s.archive.cells.len() < 2 {
            return;
        }
        self.last_best_check = Instant::now();
        // The completion is a verified run to the end (see `Search::full_run`),
        // never one that stops at the route's last milestone.
        let completion = s.full_run().ok().flatten();
        let a = &s.archive;
        let front = s.export_cell();
        if let Some(v) = &self.view {
            let mut v = v.lock().unwrap();
            v.completion = completion.as_ref().map(|c| c.len() as u32);
            v.frontier = Some((a.progress_rank(front), a.cells[front].frames));
        }
        let Some(tx) = (if self.o.best { self.best_tx.as_ref() } else { None }) else { return };
        let fc = &a.cells[front];
        let frontier = (fc.frames > 0).then(|| (a.path(fc.node as usize), a.nodes[fc.node as usize].zone, (a.path(fc.node as usize).len() - a.since_entry(fc.node as usize).len()) as u32, (fc.node, fc.frames)));
        let completion = completion.map(|c| {
            // A cheap fingerprint of the run: its length and its last inputs.
            let tail = c.iter().rev().take(256).fold(0u32, |h, p| h.rotate_left(5) ^ p.button as u32 ^ ((p.stick_x as u8 as u32) << 8) ^ ((p.stick_y as u8 as u32) << 16));
            let fp = (c.len() as u32, tail);
            (c, 0u32, 0u32, fp)
        });
        for (slot, (kind, item)) in [(wire::KIND_COMPLETION, completion), (wire::KIND_FRONTIER, frontier)].into_iter().enumerate() {
            let Some((pads, zone, entry_at, fp)) = item else { continue };
            if self.best_fp[slot] == Some(fp) || pads.is_empty() || pads.len() as u32 > self.o.max_frames {
                continue;
            }
            self.best_fp[slot] = Some(fp);
            let origin = self.played_best.iter().find(|(_, r)| r.len() == pads.len() && r[..] == pads[..]).map(|x| x.0);
            let _ = tx.send(BestOffer { kind, zone, entry_at, rank: a.progress_rank(front), origin, pads });
        }
    }

    /// Plays one slice of the best or refresh replay in progress (or starts the
    /// next one), at most `slice_time` of emulation: a 135k-frame replay takes
    /// seconds, and the search must not stand still for them.
    fn play_side(&mut self, s: &mut Search) {
        if self.job.is_none()
            && let Some(rx) = &mut self.side_rx
            && let Ok(r) = rx.try_recv()
        {
            self.job = Some(Job {
                from: r.from,
                hash: r.hash,
                class: r.class,
                kind: r.kind,
                check: None,
                pads: Arc::new(r.pads),
                end: 3000,
                chunk: 3000,
                last_skip: 0,
                frames: 0,
                delta: Delta::default(),
                groups: Vec::new(),
                slices: 0,
                longest: Duration::ZERO,
                started: Instant::now(),
                snap_before: Snap::default(),
            });
        }
        s.hold_promotion = self.job.is_some();
        // A claimed completion, played: now check, a slice at a time, that it reaches the Grand Star.
        if let Some(job) = self.job.as_mut()
            && let Some(ck) = job.check.as_mut()
        {
            let t = Instant::now();
            let r = ck.step(self.o.slice_time);
            job.longest = job.longest.max(t.elapsed());
            let verified = match r {
                Ok(None) => return,
                Ok(Some(end)) => end,
                Err(_) => None,
            };
            let job = self.job.take().unwrap();
            self.finish(s, job, Some(verified));
            return;
        }
        let Some(mut job) = self.job.take() else { return };
        if !self.kids {
            s.archive.keep_kids();
            self.kids = true;
        }
        let t = Instant::now();
        let end = job.end.min(job.pads.len());
        let before = Snap::of(&s.archive);
        let res = ingest_pads(s, job.pads[..end].to_vec());
        let took = t.elapsed();
        job.slices += 1;
        job.longest = job.longest.max(took);
        let mut failed = false;
        match res {
            Ok((_, frames, skip)) => {
                job.frames += frames;
                let a = &s.archive;
                job.delta.add(&measure(&before, a, &self.o.weights));
                for (i, _) in changes(&before, a) {
                    self.foreign.insert(a.cells[i].node);
                    job.groups.push(a.cells[i].group);
                }
                let (reached, sooner) = milestones(&before, a);
                self.foreign_groups.extend(reached.into_iter().chain(sooner.into_iter().map(|x| x.0)));
                // Next slice: about `slice_time` of emulation at the rate just seen.
                let rate = frames as f64 / took.as_secs_f64().max(0.001);
                let want = (rate * self.o.slice_time.as_secs_f64()) as usize;
                job.chunk = want.clamp(1000, 40_000);
                job.end = end + job.chunk * if skip <= job.last_skip { 2 } else { 1 };
                job.last_skip = skip;
            }
            Err(e) => {
                eprintln!("p2p: replay {} failed to play: {e}", job.hash[..4].iter().map(|b| format!("{b:02x}")).collect::<String>());
                job.frames = job.frames.max(job.pads.len() as u64);
                failed = true;
            }
        }
        if !failed && end < job.pads.len() {
            self.job = Some(job);
            s.hold_promotion = true;
            return;
        }
        if !failed
            && job.class == Class::Best
            && job.kind == wire::KIND_COMPLETION
            && let Ok(ck) = venturi::search::GoalCheck::new(s, job.pads.clone())
        {
            job.check = Some(ck);
            self.job = Some(job);
            s.hold_promotion = true;
            return;
        }
        self.finish(s, job, None);
    }

    /// The replay is played (and, if it claimed to be a completion, checked:
    /// `verified` is `Some(end frame)` if it reaches the Grand Star). Tells the
    /// node what it cost; a completion that is one becomes ours at its full length.
    fn finish(&mut self, s: &mut Search, mut job: Job, verified: Option<Option<u32>>) {
        s.hold_promotion = false;
        if let Some(end) = verified {
            match end {
                Some(e) => {
                    let full = s.adopt_goal(job.pads[..e as usize].to_vec());
                    eprintln!("p2p: completion {}: Grand Star at frame {e}{}", job.hash[..4].iter().map(|b| format!("{b:02x}")).collect::<String>(), if full { " (kept: our best)" } else { "" });
                }
                None => {
                    // Not a completion after all: it stops short. It costs its
                    // sender the whole replay on top of playing it.
                    job.frames = job.frames.max(job.pads.len() as u64) * 2;
                    eprintln!("p2p: replay {} claimed to be a completion and never reaches the Grand Star", job.hash[..4].iter().map(|b| format!("{b:02x}")).collect::<String>());
                }
            }
        }
        // Done: tell the node (it charges the sender what it cost).
        job.groups.sort_unstable();
        job.groups.dedup();
        match job.class {
            Class::Refresh => self.refresh_frames += job.frames,
            _ => {
                if job.class == Class::Best {
                    self.played_best.push_back((job.hash, job.pads.clone()));
                    while self.played_best.len() > 4 {
                        self.played_best.pop_front();
                    }
                    self.best_fp = [None; 2];
                    self.last_best_check = Instant::now() - Duration::from_secs(10);
                }
                self.foreign_gain += self.o.weights.gain(&job.delta);
            }
        }
        let _ = job.snap_before;
        eprintln!(
            "p2p: {} replay {}: {}f played in {} slices (longest {} ms, {:.1}s in all), {} emulated",
            if job.class == Class::Best { "best" } else { "refresh" },
            job.hash[..4].iter().map(|b| format!("{b:02x}")).collect::<String>(),
            job.pads.len(),
            job.slices,
            job.longest.as_millis(),
            job.started.elapsed().as_secs_f64(),
            job.frames
        );
        let _ = self.fb.send(Feedback { from: job.from, hash: job.hash, delta: job.delta, frames: job.frames, groups: job.groups, slice: false, class: job.class });
    }

    /// Plays a peer's replay past its shared prefix with our archive. An
    /// emulator error while playing it is the peer's problem, not the
    /// search's: it scores as no gain, charged the replay's length.
    fn ingest(&mut self, s: &mut Search, r: Inbound) {
        if !self.kids {
            s.archive.keep_kids();
            self.kids = true;
        }
        let before = Snap::of(&s.archive);
        let len = r.pads.len() as u64;
        let (frames, slice) = match ingest_zoned(s, r.pads, r.zone, if self.o.slices { r.entry_at } else { 0 }) {
            Ok(x) => x,
            Err(e) => {
                eprintln!("p2p: replay {} failed to play: {e}", r.hash[..4].iter().map(|b| format!("{b:02x}")).collect::<String>());
                (len, false)
            }
        };
        self.foreign_frames += frames;
        let a = &s.archive;
        let delta = measure(&before, a, &self.o.weights);
        self.foreign_gain += self.o.weights.gain(&delta);
        let mut groups = Vec::new();
        for (i, _) in changes(&before, a) {
            self.foreign.insert(a.cells[i].node);
            groups.push(a.cells[i].group);
        }
        groups.sort_unstable();
        groups.dedup();
        let (reached, sooner) = milestones(&before, a);
        self.foreign_groups.extend(reached.into_iter().chain(sooner.into_iter().map(|x| x.0)));
        let _ = self.fb.send(Feedback { from: r.from, hash: r.hash, delta, frames, groups, slice, class: Class::Feed });
    }

    /// Speed mode: the replays to the route milestones our own search now
    /// reaches sooner (a new record above all). They go first, whatever
    /// [`Bridge::pick`] makes of them: a record is the point of speed mode.
    fn route_leads_of(&mut self, a: &Archive, speed: Option<&venturi::speed::Speed>) -> Vec<Publish> {
        let Some(sp) = speed else { return Vec::new() };
        let mut out = Vec::new();
        for m in &sp.route.milestones {
            let Some((f, cell)) = sp.best(a, m) else { continue };
            let node = a.cells[cell].node;
            let prev = self.route_best.entry(m.name.clone()).or_insert(u32::MAX);
            if f >= *prev {
                continue;
            }
            *prev = f;
            if self.foreign.contains(&node) || f > self.o.max_frames {
                continue;
            }
            let pads = a.path(node as usize);
            let entry_at = (pads.len() - a.since_entry(node as usize).len()) as u32;
            let novelty = (self.o.weights.ms_sec * m.frame.saturating_sub(f) as f64 / 30.0) as f32;
            out.push(Publish { pads, novelty, zone: a.nodes[node as usize].zone, entry_at });
        }
        // The furthest milestone first.
        out.reverse();
        out
    }

    /// This round's replays, best first.
    pub fn pick(&mut self, a: &Archive) -> Vec<Publish> {
        let (w, min_saved) = (self.o.weights, self.o.min_saved);
        // Milestones our own search made this round: the bucket that is now
        // its group's earliest carries the milestone's worth.
        let (reached, sooner) = milestones(&self.last, a);
        let mut ms: HashMap<usize, f64> = HashMap::new();
        for g in reached {
            ms.insert(g, w.reach);
        }
        for (g, f) in sooner {
            ms.insert(g, w.ms_sec * f as f64 / 30.0);
        }
        // node -> (worth, group, frames)
        let mut worth: HashMap<u32, (f64, u16, u32)> = HashMap::new();
        // Nodes whose cell is a stage's new earliest.
        let mut stage_nodes: HashSet<u32> = HashSet::new();
        let mut new_in: HashMap<u16, usize> = HashMap::new();
        for (i, ch) in changes(&self.last, a) {
            let c = &a.cells[i];
            if self.foreign.contains(&c.node) {
                continue;
            }
            let g = c.group as usize;
            let mut v = match ch {
                None => {
                    let n = self.last.groups.get(g).map_or(0, |x| x.1) + *new_in.entry(c.group).or_default();
                    *new_in.get_mut(&c.group).unwrap() += 1;
                    w.added(n, 1)
                }
                Some(f) if f >= min_saved => w.improve + w.per_sec * f as f64 / 30.0,
                Some(_) => 0.0,
            };
            if c.frames == a.groups[g].best_frames
                && !self.foreign_groups.contains(&g)
                && let Some(m) = ms.remove(&g)
            {
                v += m;
                stage_nodes.insert(c.node);
            }
            if v > 0.0 && c.frames <= self.o.max_frames {
                worth.insert(c.node, (v, c.group, c.frames));
            }
        }
        self.last = Snap::of(a);
        self.foreign.clear();
        self.foreign_groups.clear();
        // Longest first (a node is later than its ancestors); each replay
        // collects the worth on its path not collected by a longer one.
        let mut leaves: Vec<u32> = worth.keys().copied().collect();
        leaves.sort_by_key(|n| std::cmp::Reverse(worth[n].2));
        let mut covered: HashSet<u32> = HashSet::new();
        // (worth, leaf, group, carries a stage)
        let mut reps: Vec<(f64, u32, u16, bool)> = Vec::new();
        for leaf in leaves {
            if covered.contains(&leaf) {
                continue;
            }
            let (mut v, mut n, mut stage) = (0.0, leaf as i32, false);
            while n >= 0 && covered.insert(n as u32) {
                v += worth.get(&(n as u32)).map_or(0.0, |x| x.0);
                stage |= stage_nodes.contains(&(n as u32));
                n = a.nodes[n as usize].parent;
            }
            reps.push((v, leaf, worth[&leaf].1, stage));
        }
        reps.sort_by(|x, y| y.0.total_cmp(&x.0));
        // Replays carrying a stage reached first or sooner always go (in
        // speed mode a round has thousands of improved buckets, and a new
        // record must not lose to them), then one per group, then the rest.
        let mut groups = HashSet::new();
        let (mut stages, mut first, mut rest) = (Vec::new(), Vec::new(), Vec::new());
        for r in reps {
            if r.3 {
                stages.push(r);
            } else if groups.insert(r.2) {
                first.push(r)
            } else {
                rest.push(r)
            }
        }
        stages.extend(first);
        stages.extend(rest);
        stages
            .into_iter()
            .take(self.o.k.max(stage_nodes.len()))
            .map(|(v, n, _, _)| {
                let pads = a.path(n as usize);
                let entry_at = (pads.len() - a.since_entry(n as usize).len()) as u32;
                Publish { pads, novelty: v as f32, zone: a.nodes[n as usize].zone, entry_at }
            })
            .collect()
    }
}

#[cfg(test)]
mod tests {
    #[test]
    fn off_route_tips_never_include_the_best_path() {
        use super::tip_nodes;
        // 0 - 1 - 2 - 3 - 4   and branches 2 - 5 - 6,  1 - 7,  0 - 8
        let parent = [-1, 0, 1, 2, 3, 2, 5, 1, 0];
        let p = |n: u32| parent[n as usize];
        let live: Vec<u32> = (0..9).collect();
        let mut t = tip_nodes(p, &live, 4);
        t.sort();
        assert_eq!(t, vec![6, 7, 8], "tips of the branches; 5 is carried by 6, and the best path 0-1-2-3-4 is excluded");
        // The best replay changes to the end of the 5-6 branch: the old best path is a tip now.
        let mut t = tip_nodes(p, &live, 6);
        t.sort();
        assert_eq!(t, vec![4, 7, 8]);
        for best in 0..9 {
            let mut on = std::collections::HashSet::new();
            let mut n = best as i32;
            while n >= 0 {
                on.insert(n as u32);
                n = parent[n as usize];
            }
            assert!(tip_nodes(p, &live, best).iter().all(|n| !on.contains(n)));
        }
        // A tip carries its whole branch: every live node off the path is on the path from the root to some tip.
        let on_tip_paths: std::collections::HashSet<u32> = tip_nodes(p, &live, 4).iter().flat_map(|&t| std::iter::successors(Some(t as i32), |&n| Some(parent[n as usize]).filter(|&x| x >= 0)).map(|x| x as u32)).collect();
        for n in [5u32, 6, 7, 8] {
            assert!(on_tip_paths.contains(&n));
        }
        // Only live nodes count: a dead interior node is no tip, and a live node whose descendants are dead is.
        assert_eq!(tip_nodes(p, &[1, 3], 4), Vec::<u32>::new());
        assert_eq!(tip_nodes(p, &[1, 7], 4), vec![7]);
        // A single line has no off-route tip at all.
        let line = [-1, 0, 1, 2];
        assert!(tip_nodes(|n| line[n as usize], &[0, 1, 2, 3], 3).is_empty());
    }
    use super::*;
    use venturi::archive::Found;
    use sm64_binds::SaveState;

    fn dummy_save() -> SaveState {
        let mut bytes = vec![0u8; 44];
        bytes[..8].copy_from_slice(b"SM64SAVE");
        bytes[8..12].copy_from_slice(&1u32.to_le_bytes());
        SaveState::from_bytes(bytes).unwrap()
    }

    fn add_cell(a: &mut Archive, key_val: i32, frames: u32, group: u16) {
        let pads = vec![GamePad::default(); frames as usize];
        let found = Found {
            key: vec![(group, 0, key_val)],
            t: frames as usize - 1,
            save: None,
            group,
            busy: false,
            zone: 0,
            entered: false,
            pos: [0; 3],
            ..Default::default()
        };
        assert!(a.insert(found, frames, 0, &pads, 0, false).is_some());
    }

    #[test]
    fn seeded_round_one_baseline_does_not_inflate_own_rate() {
        let save = dummy_save();
        let mut a = Archive::new(&save, &save, vec![(0, 0, 0)], 0).with_groups(vec![0, 1], true);
        // Simulate pre-loaded --seed / route.m64 cells before the first Bridge::step.
        for i in 1..=10 {
            add_cell(&mut a, i, (i * 30) as u32, 1);
        }

        let (_in_tx, rx) = mpsc::channel(4);
        let (fb, _fb_rx) = mpsc::unbounded_channel();
        let (out, mut out_rx) = mpsc::unbounded_channel();
        let mut bridge = Bridge::new(Opts { period: Duration::ZERO, ..Default::default() }, rx, fb, out);

        // Round 1: pre-loaded cells and initial frames are snapshotted as baseline.
        bridge.sync_baseline(&a, 50_000, None);
        bridge.maybe_publish(&a, 50_000, None);
        let r1 = out_rx.try_recv().expect("round 1 published");
        assert_eq!(r1.own_gain, 0.0, "seeded archive must not inflate round-1 own_gain");
        assert_eq!(r1.own_frames, 0, "pre-loaded frames must not count in round-1 own_frames");
        assert!(r1.batch.is_empty(), "pre-loaded cells must not be published on round 1");

        // Round 2: genuinely new search progress after baseline IS counted and published.
        add_cell(&mut a, 99, 600, 1);
        bridge.sync_baseline(&a, 60_000, None);
        bridge.maybe_publish(&a, 60_000, None);
        let r2 = out_rx.try_recv().expect("round 2 published");
        assert!(r2.own_gain > 0.0, "new cell after baseline must produce positive own_gain");
        assert_eq!(r2.own_frames, 10_000);
        assert_eq!(r2.batch.len(), 1);
    }
}
