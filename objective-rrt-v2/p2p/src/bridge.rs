//! The search side, run from oss2's per-step hook (`run::run_with`) on the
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

use std::collections::{HashMap, HashSet};
use std::time::{Duration, Instant};

use anyhow::Result;
use oss2::archive::Archive;
use oss2::search::Search;
use sm64_binds::GamePad;
use tokio::sync::mpsc;

use crate::score::{Delta, Weights};
use crate::wire::Hash;

/// A replay fetched from `from`.
pub struct Inbound {
    pub from: iroh::EndpointId,
    pub hash: Hash,
    pub pads: Vec<GamePad>,
}

#[derive(Debug)]
pub struct Feedback {
    pub from: iroh::EndpointId,
    pub hash: Hash,
    pub delta: Delta,
    pub frames: u64,
    /// The groups whose buckets it added or improved (variety).
    pub groups: Vec<u16>,
}

pub struct Publish {
    pub pads: Vec<GamePad>,
    pub novelty: f32,
}

/// One publish round: the replays, and what our own search gained (by the
/// same weights, peers' contributions taken out) over how many frames, which
/// is the bar a peer's replays have to clear (`score::Scorer::pick`).
pub struct Round {
    pub batch: Vec<Publish>,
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
}

impl Default for Opts {
    fn default() -> Self {
        Opts { budget: 0.15, warmup: 60_000, period: Duration::from_secs(20), k: 8, min_saved: 15, max_frames: 200_000, weights: Weights::default(), ingest_time: Duration::from_millis(30) }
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

pub struct Bridge {
    pub o: Opts,
    pub rx: mpsc::Receiver<Inbound>,
    pub fb: mpsc::UnboundedSender<Feedback>,
    pub out: mpsc::UnboundedSender<Round>,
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
}

/// The deepest cell on `pads`: a cell whose node's inputs from power-on are a
/// prefix of `pads`, and that prefix's length. Walks the input tree from the
/// root, so it needs [`Archive::keep_kids`]; else (or if nothing deeper
/// matches) cell 0, power-on, at 0.
pub fn shared_prefix(a: &Archive, pads: &[GamePad]) -> (usize, usize) {
    // Every node whose whole path matches, with its path's length. Several
    // can match at once (a kid whose inputs are a prefix of a sibling's).
    let mut matched: HashMap<u32, usize> = HashMap::new();
    let mut stack = vec![(0u32, 0usize)];
    while let Some((n, len)) = stack.pop() {
        matched.insert(n, len);
        for &k in a.kids(n as usize) {
            let seg = a.inputs(k as usize);
            if pads.get(len..len + seg.len()) == Some(seg) {
                stack.push((k, len + seg.len()));
            }
        }
    }
    a.cells.iter().enumerate().filter_map(|(i, c)| matched.get(&c.node).map(|&l| (i, l))).max_by_key(|x| x.1).unwrap_or((0, 0))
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

impl Bridge {
    pub fn new(o: Opts, rx: mpsc::Receiver<Inbound>, fb: mpsc::UnboundedSender<Feedback>, out: mpsc::UnboundedSender<Round>) -> Bridge {
        Bridge { o, rx, fb, out, last: Snap::default(), foreign: HashSet::new(), foreign_groups: HashSet::new(), last_pub: Instant::now(), round_frames: 0, foreign_gain: 0.0, foreign_frames: 0, kids: false }
    }

    pub fn step(&mut self, s: &mut Search) -> Result<()> {
        // Steps come as often as the search's rollouts finish (with one worker
        // and long GA jobs, about once a second), so play what's waiting for
        // up to `ingest_ms` each step, not one replay.
        let t = Instant::now();
        while (self.foreign_frames as f64) < self.o.budget * s.frames as f64 + self.o.warmup as f64
            && t.elapsed() < self.o.ingest_time
            && let Ok(r) = self.rx.try_recv()
        {
            self.ingest(s, r);
        }
        if self.last_pub.elapsed() >= self.o.period {
            self.last_pub = Instant::now();
            let total = self.o.weights.gain(&measure(&self.last, &s.archive, &self.o.weights));
            let own_gain = (total - std::mem::take(&mut self.foreign_gain)).max(0.0);
            let own_frames = s.frames - std::mem::replace(&mut self.round_frames, s.frames);
            let batch = self.pick(&s.archive);
            let _ = self.out.send(Round { batch, own_gain, own_frames });
        }
        Ok(())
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
        let frames = match ingest_pads(s, r.pads) {
            Ok((_, frames, _)) => frames,
            Err(e) => {
                eprintln!("p2p: replay {} failed to play: {e}", r.hash[..4].iter().map(|b| format!("{b:02x}")).collect::<String>());
                len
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
        let _ = self.fb.send(Feedback { from: r.from, hash: r.hash, delta, frames, groups });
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
            if c.frames == a.groups[g].best_frames && !self.foreign_groups.contains(&g) {
                v += ms.remove(&g).unwrap_or(0.0);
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
        let mut reps: Vec<(f64, u32, u16)> = Vec::new();
        for leaf in leaves {
            if covered.contains(&leaf) {
                continue;
            }
            let (mut v, mut n) = (0.0, leaf as i32);
            while n >= 0 && covered.insert(n as u32) {
                v += worth.get(&(n as u32)).map_or(0.0, |x| x.0);
                n = a.nodes[n as usize].parent;
            }
            reps.push((v, leaf, worth[&leaf].1));
        }
        reps.sort_by(|x, y| y.0.total_cmp(&x.0));
        // One per group first, then the rest by worth.
        let mut groups = HashSet::new();
        let (mut first, mut rest): (Vec<_>, Vec<_>) = (Vec::new(), Vec::new());
        for r in reps {
            if groups.insert(r.2) { first.push(r) } else { rest.push(r) }
        }
        first.extend(rest);
        first
            .into_iter()
            .take(self.o.k)
            .map(|(v, n, _)| Publish { pads: a.path(n as usize), novelty: v as f32 })
            .collect()
    }
}
