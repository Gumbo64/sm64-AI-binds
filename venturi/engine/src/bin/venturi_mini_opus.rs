//! `venturi_mini`: all of Venturi's ideas in one file, to be read from top to bottom
//! (after CleanRL's `ppo.py`). It is for learning and porting. Real searches use
//! `venturi_cli.py run`.
//!
//! 1. [`MiniArchive`] keeps the fastest known way to each kind of state (Go-Explore).
//! 2. [`MiniBandit`] learns which directives pay off.
//! 3. One pipeline: `plan_job` picks a cell, `run_job` plays from it, `merge_result` learns.
//! 4. Seeds, archive files and the movie export.
//! 5. The progress line. 6. The command line.
//!
//! To port it to another game, replace the simulator (`SM64Game`, `read_state`), the state's
//! key and lanes (`Tree`) and the list of things to try (`Registry`). The rest stays.

use std::cmp::Reverse;
use std::collections::{BTreeMap, HashMap, HashSet};
use std::fs;
use std::sync::{Arc, Mutex};
use std::time::Instant;

use anyhow::{Context, Result, bail, ensure};
use obrrt_core::features::{pack_pad, unpack_pad};
use obrrt_core::noise::{Slot, Variant};
use obrrt_core::{Budget, GamePad, Mem, Objective, PadPolicy, St, read_state, start_eta};
use obrrt_core::{Generator, mover::mover, util::skip_menu_pads};
use obrrt_objectives::{Registry, inverse::bind_for_search, setup};
use rand::distr::{Distribution, weighted::WeightedIndex};
use rand::{Rng, SeedableRng, rngs::SmallRng};
use rayon::prelude::*;
use serde::{Deserialize, Serialize};
use sm64_binds::{SM64Game, SM64GameGenerator, SaveState};
use venturi::m64::{read_m64_pads, write_m64_pads};
use venturi::objective::{Key, Tree};
use venturi::objectives::util::press_through;
use venturi::sampling::{BetaPosterior, ThompsonStats, select_best_arm};

// ---------- Settings ----------

/// Jobs planned before any is merged. Fixed, so that the thread count never changes a result.
const BATCH: usize = 8;
/// How often a job expands the furthest lanes only.
const FRONTIER_SHARE: f64 = 0.5;
/// How often a job plays random inputs instead of a directive.
const NOISE_SHARE: f64 = 0.1;
/// The evolution of one directive's inputs.
const POPULATION: usize = 8;
const GENERATIONS: usize = 3;
const HORIZON: usize = 90;
/// Discount per frame of the progress made towards a goal.
const GAMMA: f64 = 0.98;
/// What a directive's old results keep of their weight at each new one.
const BANDIT_DECAY: f32 = 0.985;
/// A cell is restored by replaying at most about this many frames from a saved state.
const REPLAY_MAX: usize = 64;
const TICK_SECONDS: f64 = 2.0;

// ---------- 1. The archive ----------

/// Inputs played after `parent`'s. Every state is one path through this tree from power-on.
struct Node {
    parent: u32,
    pads: Vec<GamePad>,
    /// Frames from the last saved state.
    replay: usize,
    blob: Option<Vec<u8>>,
}

/// How far a state has got, compared in this order: keys, stars, the atlas's `stage_bonus`.
type Rank = (u8, i16, i32);

/// A moment in the game: its place in the input tree, its frame and when its area was entered.
#[derive(Clone, Copy, Serialize, Deserialize)]
struct Moment {
    node: u32,
    frame: u32,
    entered: u32,
}

/// The fastest known state with this key.
#[derive(Serialize, Deserialize)]
struct Cell {
    key: Key,
    lane: usize,
    at: Moment,
    rank: Rank,
    #[serde(with = "evidence")]
    post: BetaPosterior,
}

/// The cells of one stage that share its milestones (red coins, a boss's health, ...).
/// Lanes are sampled before cells, so a milestone with one cell isn't lost among thousands.
#[derive(Serialize, Deserialize)]
struct Lane {
    key: (u16, Key),
    rank: Rank,
    cells: Vec<usize>,
    #[serde(with = "evidence")]
    post: BetaPosterior,
}

/// A state met `t` inputs into a rollout that the archive wants.
struct Visit {
    t: usize,
    key: Key,
    lane: (u16, Key),
    rank: Rank,
    /// Its node is made by [`MiniArchive::insert`].
    at: Moment,
    blob: Option<Vec<u8>>,
}

/// What a rollout added: new lanes, new cells and faster ways to known cells.
type Gain = [usize; 3];
/// What each is worth to the cell, lane and directive behind it. Only the first that applies counts.
const REWARDS: [f32; 3] = [1.0, 0.5, 0.25];

struct MiniArchive {
    tree: Tree,
    /// Bit `f` of a lens's mask: its field `f` is a milestone.
    milestones: Vec<u32>,
    /// Saved states are stored as their difference from this one.
    reference: Vec<u8>,
    nodes: Vec<Node>,
    cells: Vec<Cell>,
    lanes: Vec<Lane>,
    cell_of: HashMap<Key, usize>,
}

impl MiniArchive {
    /// An empty archive whose root is the state of `game` at power-on.
    fn new(tree: Tree, game: &SM64Game, reference: SaveState) -> MiniArchive {
        let milestones = tree.lens_meta().iter().map(|l| l.milestone_mask).collect();
        let reference = reference.into_bytes();
        let root = Node { parent: 0, pads: vec![], replay: 0, blob: Some(pack(&reference, game)) };
        MiniArchive { tree, milestones, reference, nodes: vec![root], cells: vec![], lanes: vec![], cell_of: HashMap::new() }
    }

    /// Thompson sampling, first the lane and then the cell. Each arm is drawn once.
    fn select(&self, rng: &mut SmallRng) -> usize {
        let furthest = self.lanes.iter().map(|l| l.rank).max();
        let frontier = rng.random_bool(FRONTIER_SHARE);
        let lane = select_best_arm(&self.lanes, rng, |l, rng| {
            if frontier && Some(l.rank) != furthest { f64::NEG_INFINITY } else { l.post.sample_with_rarity(rng, l.cells.len()) as f64 }
        });
        let cells = &self.lanes[lane.expect("no lanes")].cells;
        cells[select_best_arm(cells, rng, |&c, rng| self.cells[c].post.sample(rng) as f64).expect("an empty lane")]
    }

    /// Plays `pads` on `game`, which holds the state at `from`, and returns the new or
    /// faster states met after the first `skip` inputs. Stops when Mario dies.
    fn record(&self, game: &mut SM64Game, from: Moment, pads: &[GamePad], skip: usize) -> Result<Vec<Visit>> {
        let start = read_state(game, from.frame, false);
        let (mut zone, mut entered) = (start.zone(), from.entered);
        let mut replay = self.nodes[from.node as usize].replay;
        let (mut seen, mut visits) = (HashSet::new(), Vec::new());
        for (t, &pad) in pads.iter().enumerate() {
            game.step_game(pad)?;
            replay += 1;
            let st = read_state(game, from.frame + t as u32 + 1, self.tree.objects);
            if st.zone() != zone {
                (zone, entered) = (st.zone(), st.frame);
            }
            if start.alive() && failed(&start, &st) {
                break;
            }
            // Level 1 is the title and file select.
            if t < skip || !st.alive() || st.level == 1 {
                continue;
            }
            let key = self.tree.key_with_zone_frames(&st, Some(st.frame - entered));
            if self.cell_of.get(&key).is_some_and(|&c| self.cells[c].at.frame <= st.frame) || !seen.insert(key.clone()) {
                continue;
            }
            let blob = (replay > REPLAY_MAX).then(|| pack(&self.reference, game));
            replay = if blob.is_some() { 0 } else { replay };
            let is_milestone = |&&(lens, field, _): &&(u16, u8, i32)| field < 32 && self.milestones.get(lens as usize).is_some_and(|m| m >> field & 1 == 1);
            let lane = (self.tree.group(&st), key.iter().filter(is_milestone).copied().collect());
            let rank = (st.keys, st.stars, self.tree.stage_bonus(&st).unwrap_or(0));
            visits.push(Visit { t: t + 1, key, lane, rank, at: Moment { node: 0, frame: st.frame, entered }, blob });
        }
        Ok(visits)
    }

    /// Adds a rollout's states: a new key becomes a cell, a known one keeps its fastest state.
    fn insert(&mut self, from: u32, pads: &[GamePad], visits: Vec<Visit>) -> Gain {
        let (mut gain, mut parent, mut played) = ([0; 3], from, 0);
        for v in visits {
            let known = self.cell_of.get(&v.key).copied();
            // Another job of the batch may have been faster.
            if known.is_some_and(|c| self.cells[c].at.frame <= v.at.frame) {
                continue;
            }
            let replay = if v.blob.is_some() { 0 } else { self.nodes[parent as usize].replay + v.t - played };
            self.nodes.push(Node { parent, pads: pads[played..v.t].to_vec(), replay, blob: v.blob });
            (parent, played) = (self.nodes.len() as u32 - 1, v.t);
            let at = Moment { node: parent, ..v.at };
            if let Some(c) = known {
                // A faster state is worth trying everything from again.
                (self.cells[c].at, self.cells[c].post) = (at, BetaPosterior::default());
                gain[2] += 1;
                continue;
            }
            let lane = self.lanes.iter().position(|l| l.key == v.lane).unwrap_or_else(|| {
                gain[0] += 1;
                self.lanes.push(Lane { key: v.lane, rank: v.rank, cells: vec![], post: BetaPosterior::default() });
                self.lanes.len() - 1
            });
            self.lanes[lane].rank = self.lanes[lane].rank.max(v.rank);
            self.lanes[lane].cells.push(self.cells.len());
            self.cell_of.insert(v.key.clone(), self.cells.len());
            self.cells.push(Cell { key: v.key, lane, at, rank: v.rank, post: BetaPosterior::default() });
            gain[1] += 1;
        }
        gain
    }

    /// Makes `game` the state at `node`: the last saved state before it, then its inputs.
    fn restore(&self, game: &mut SM64Game, mut node: u32) -> Result<()> {
        let mut chain = Vec::new();
        let blob = loop {
            let n = &self.nodes[node as usize];
            if let Some(blob) = &n.blob {
                break blob;
            }
            chain.push(&n.pads);
            node = n.parent;
        };
        let mut bytes = lz4_flex::decompress_size_prepended(blob)?;
        bytes.iter_mut().zip(&self.reference).for_each(|(b, r)| *b ^= r);
        game.load_state(&SaveState::from_bytes(bytes)?)?;
        chain.into_iter().rev().flatten().try_for_each(|&pad| Ok(game.step_game(pad)?))
    }

    /// Every input from power-on to `node`.
    fn path(&self, mut node: u32) -> Vec<GamePad> {
        let mut parts = Vec::new();
        while node != 0 {
            parts.push(&self.nodes[node as usize].pads);
            node = self.nodes[node as usize].parent;
        }
        parts.into_iter().rev().flatten().copied().collect()
    }

    /// The fastest cell among those that got furthest.
    fn best(&self) -> Option<&Cell> {
        self.cells.iter().max_by_key(|c| (c.rank, Reverse(c.at.frame)))
    }
}

/// `game`'s state as a compressed difference from `reference` (the same length).
fn pack(reference: &[u8], game: &SM64Game) -> Vec<u8> {
    let mut bytes = game.save_state().into_bytes();
    assert_eq!(bytes.len(), reference.len());
    bytes.iter_mut().zip(reference).for_each(|(b, r)| *b ^= r);
    lz4_flex::compress_prepend_size(&bytes)
}

fn failed(start: &St, st: &St) -> bool {
    !st.alive() || st.lives < start.lives
}

// ---------- 2. The directive bandit ----------

/// For each kind of directive, how often it was picked and how well it paid off lately.
#[derive(Default, Serialize, Deserialize)]
struct MiniBandit(BTreeMap<String, Arm>);

#[derive(Default, Serialize, Deserialize)]
struct Arm {
    picks: u64,
    #[serde(with = "evidence")]
    post: BetaPosterior,
}

impl MiniBandit {
    fn credit(&mut self, kind: &str, reward: f32) {
        let arm = self.0.entry(kind.to_string()).or_default();
        arm.picks += 1;
        arm.post.discount(BANDIT_DECAY);
        arm.post.credit(reward);
    }

    /// A directive, with probability ∝ atlas weight × its own weight × its kind's drawn rate.
    fn pick(&self, tree: &Tree, st: &St, options: &[Arc<dyn Objective>], rng: &mut SmallRng) -> Option<Arc<dyn Objective>> {
        let mut drawn: HashMap<&str, f64> = HashMap::new();
        let weights: Vec<f64> = options.iter().map(|o| {
            let kind = o.kind();
            let atlas = tree.directive_weight(st, kind).unwrap_or(if o.opt_in_only() { 0.0 } else { 1.0 });
            let rate = *drawn.entry(kind).or_insert_with(|| self.0.get(kind).map_or(BetaPosterior::default(), |a| a.post).sample(rng) as f64);
            (atlas * o.obj_weight(st) * rate).max(0.0)
        }).collect();
        // Fails when there are no options, or the atlas turned them all off.
        Some(options[WeightedIndex::new(weights).ok()?.sample(rng)].clone())
    }
}

/// Everything the marketplace offers to do from `st`.
fn directives(tree: &Tree, game: &SM64Game, st: &St, at: Moment, rng: &mut SmallRng) -> Vec<Arc<dyn Objective>> {
    let mut all = Registry.generate(st, rng);
    let age = Some(at.frame - at.entered);
    let key = tree.key_with_zone_frames(st, age);
    game.with_memory(|mem| {
        let bound = tree.active_bindings(st, tree.group(st) as usize, age, &key);
        all.extend(bound.filter_map(|b| bind_for_search(st, mem, b, None, false)).map(Arc::<dyn Objective>::from));
    });
    all.retain(|o| o.base_criteria(st) && o.exists_in(st) && start_eta(o.as_ref(), st).is_finite());
    all
}

// ---------- 3. plan, run, merge ----------

/// Chosen by the coordinator. A worker needs nothing else that is random.
struct Job {
    cell: usize,
    /// The cell's moment when planned: a faster one may replace it before the merge.
    at: Moment,
    seed: u64,
}

struct Done {
    job: Job,
    /// The directive and whether it was met, `None` for noise or waiting.
    directive: Option<(&'static str, bool)>,
    pads: Vec<GamePad>,
    visits: Vec<Visit>,
    frames: u64,
}

/// One thread's games: `base` holds the job's start, and `play` is reset to it.
struct Worker {
    base: SM64Game,
    play: SM64Game,
    frames: u64,
}

/// Where a plan's inputs come from once its fixed ones run out.
enum Tail {
    Noise(Slot),
    /// Towards the goal's target.
    Steer,
    Policy(PadPolicy),
}

struct Attempt {
    met: bool,
    fitness: f64,
    pads: Vec<GamePad>,
}

impl Worker {
    /// Plays `prefix` then `tail` from `start`, for at most `limit` frames or until `goal` is met.
    /// The fitness is the discounted fall of the goal's ETA, so early progress counts most.
    fn attempt(&mut self, goal: &dyn Objective, start: &St, prefix: &[GamePad], mut tail: Tail, limit: usize, rng: &mut SmallRng) -> Result<Attempt> {
        self.play.sync_from(&self.base)?;
        let overlay = goal.pad_overlay();
        let mut mem = Mem::default();
        let mut eta = goal.eta(start, start, &mut mem).frames();
        let (mut states, mut out) = (vec![start.clone()], Attempt { met: false, fitness: 0.0, pads: vec![] });
        for t in 0..limit {
            let now = &states[t];
            let free = match &mut tail {
                _ if t < prefix.len() => prefix[t],
                Tail::Noise(slot) => slot.next(rng),
                Tail::Policy(policy) => policy.pad(&states, &out.pads),
                Tail::Steer => match (mover(), goal.steer_target(now)) {
                    (Some(m), Some(to)) => m.control(now, to, goal.arrival(now), goal.steer_button(now), t, 20, None),
                    _ => GamePad::default(),
                },
            };
            // The directive may fix some buttons. A prefix holds final inputs already.
            let pad = overlay.as_ref().filter(|_| t >= prefix.len()).map_or(free, |o| o.pad(&states, &out.pads, free));
            self.play.step_game(pad)?;
            self.frames += 1;
            out.pads.push(pad);
            let st = read_state(&self.play, start.frame + t as u32 + 1, goal.needs_objects());
            let now = goal.eta(&st, start, &mut mem);
            if now.done() {
                // Any success beats any failure, and the sooner the better.
                (out.met, out.fitness) = (true, 1e9 - t as f64);
                break;
            }
            if failed(start, &st) || !now.frames().is_finite() {
                out.fitness -= 1e6;
                break;
            }
            out.fitness += GAMMA.powi(t as i32) * (eta - now.frames());
            eta = now.frames();
            states.push(st);
        }
        Ok(out)
    }

    /// Evolves inputs that bring Mario from `start` to `goal`.
    fn evolve(&mut self, goal: &dyn Objective, start: &St, rng: &mut SmallRng) -> Result<Attempt> {
        // Menus and macros come with their inputs.
        match goal.fixed() {
            Some(Budget::Macro(pads)) => return self.attempt(goal, start, &pads, Tail::Steer, pads.len(), rng),
            Some(Budget::Policy { limit, policy }) => return self.attempt(goal, start, &[], Tail::Policy(policy), limit, rng),
            None => {}
        }
        // Generation 0: steering, the directive's own ideas, and noise.
        let mut plans: Vec<(Vec<GamePad>, Tail)> = vec![(vec![], Tail::Steer)];
        plans.extend(goal.gen0_seeds(start).into_iter().map(|pads| (pads, Tail::Steer)));
        plans.extend(goal.gen0_policies(start).into_iter().map(|(_, policy)| (vec![], Tail::Policy(policy))));
        plans.truncate(POPULATION);
        let mut best: Option<Attempt> = None;
        for _ in 0..GENERATIONS {
            while plans.len() < POPULATION {
                // Later generations keep the start of the best plan and redo the rest.
                let prefix = best.as_ref().map_or(vec![], |b| b.pads[..rng.random_range(0..=b.pads.len())].to_vec());
                let steer = best.is_some() && rng.random_bool(0.5);
                plans.push((prefix, if steer { Tail::Steer } else { Tail::Noise(noise(rng)) }));
            }
            for (prefix, tail) in plans.drain(..) {
                let new = self.attempt(goal, start, &prefix, tail, HORIZON.max(prefix.len()), rng)?;
                best = best.filter(|b| b.fitness >= new.fitness).or(Some(new));
            }
        }
        Ok(best.expect("a population of none"))
    }
}

/// Smoothly wandering stick and buttons.
fn noise(rng: &mut SmallRng) -> Slot {
    Slot::new(rng, Variant::named("pink").expect("a known noise"))
}

fn plan_job(archive: &MiniArchive, rng: &mut SmallRng) -> Job {
    let cell = archive.select(rng);
    Job { cell, at: archive.cells[cell].at, seed: rng.random() }
}

fn run_job(archive: &MiniArchive, bandit: &MiniBandit, w: &mut Worker, job: Job) -> Result<Done> {
    let mut rng = SmallRng::seed_from_u64(job.seed);
    w.frames = 0;
    archive.restore(&mut w.base, job.at.node)?;
    let start = read_state(&w.base, job.at.frame, true);
    let busy = archive.tree.busy(&start) && !start.modal();
    let goal = if busy || (!start.modal() && rng.random_bool(NOISE_SHARE)) {
        None
    } else {
        let options = directives(&archive.tree, &w.base, &start, job.at, &mut rng);
        bandit.pick(&archive.tree, &start, &options, &mut rng)
    };
    let (directive, pads) = match goal {
        Some(goal) => {
            let best = w.evolve(goal.as_ref(), &start, &mut rng)?;
            (Some((goal.kind(), best.met)), best.pads)
        }
        // A door opens or text scrolls: press A until Mario moves again.
        None if busy || start.modal() => (None, press_through([0, -127, 127][rng.random_range(0..3)], 0, 2 * HORIZON)),
        None => {
            let mut slot = noise(&mut rng);
            (None, (0..HORIZON).map(|_| slot.next(&mut rng)).collect())
        }
    };
    // Only the winner is recorded, with every state on its way.
    w.play.sync_from(&w.base)?;
    let visits = archive.record(&mut w.play, job.at, &pads, 0)?;
    Ok(Done { job, directive, frames: w.frames + pads.len() as u64, pads, visits })
}

fn merge_result(archive: &mut MiniArchive, bandit: &mut MiniBandit, done: Done) {
    let gain = archive.insert(done.job.at.node, &done.pads, done.visits);
    let reward = gain.iter().position(|&n| n > 0).map_or(0.0, |i| REWARDS[i]);
    let cell = &mut archive.cells[done.job.cell];
    cell.post.credit(reward);
    archive.lanes[cell.lane].post.credit(reward);
    if let Some((kind, met)) = done.directive {
        bandit.credit(kind, 0.5 * (met as u8 as f32 + reward));
    }
}

/// Runs the jobs on the workers, one per thread. The results come back in the jobs' order.
fn run_batch(archive: &MiniArchive, bandit: &MiniBandit, workers: &[Mutex<Worker>], pool: Option<&rayon::ThreadPool>, jobs: Vec<Job>) -> Result<Vec<Done>> {
    let run = |job| {
        let worker = &workers[rayon::current_thread_index().unwrap_or(0)];
        run_job(archive, bandit, &mut worker.lock().unwrap(), job)
    };
    match pool {
        None => jobs.into_iter().map(run).collect(),
        Some(pool) => pool.install(|| jobs.into_par_iter().with_max_len(1).map(run).collect()),
    }
}

// ---------- 4. Seeds, files and export ----------

/// Replays `pads` from power-on into the archive, keeping the states after the first `skip`.
fn seed(archive: &mut MiniArchive, game: &mut SM64Game, pads: &[GamePad], skip: usize) -> Result<Gain> {
    archive.restore(game, 0)?;
    let visits = archive.record(game, Moment { node: 0, frame: 0, entered: 0 }, pads, skip)?;
    Ok(archive.insert(0, pads, visits))
}

/// A posterior on disk is its evidence. The prior is always uniform here.
mod evidence {
    use super::*;
    pub fn serialize<S: serde::Serializer>(p: &BetaPosterior, s: S) -> Result<S::Ok, S::Error> {
        (p.visits, p.succ).serialize(s)
    }
    pub fn deserialize<'de, D: serde::Deserializer<'de>>(d: D) -> Result<BetaPosterior, D::Error> {
        <(f32, f32)>::deserialize(d).map(|(visits, succ)| BetaPosterior { visits, succ, ..Default::default() })
    }
}

/// `archive.json`. Saved states aren't in it: loading replays the inputs to make them again.
#[derive(Serialize, Deserialize)]
struct ArchiveFile<C, L, B> {
    rom: String,
    /// Keys only mean something to the atlas that made them.
    atlas: String,
    /// Each node's parent, `replay` and inputs.
    nodes: Vec<(u32, usize, Vec<u32>)>,
    cells: C,
    lanes: L,
    bandit: B,
}

fn save_archive(dir: &str, archive: &MiniArchive, bandit: &MiniBandit, atlas: &str) -> Result<()> {
    let nodes = archive.nodes.iter().map(|n| (n.parent, n.replay, n.pads.iter().map(|&p| pack_pad(p)).collect())).collect();
    let rom = obrrt_core::version::current().to_string();
    let file = ArchiveFile { rom, atlas: atlas.to_string(), nodes, cells: &archive.cells, lanes: &archive.lanes, bandit };
    fs::create_dir_all(dir)?;
    Ok(fs::write(format!("{dir}/archive.json"), serde_json::to_vec(&file)?)?)
}

fn load_archive(dir: &str, archive: &mut MiniArchive, game: &mut SM64Game, atlas: &str) -> Result<MiniBandit> {
    let bytes = fs::read(format!("{dir}/archive.json"))?;
    let file: ArchiveFile<Vec<Cell>, Vec<Lane>, MiniBandit> = serde_json::from_slice(&bytes)?;
    ensure!(file.rom == obrrt_core::version::current().to_string(), "{dir} was made with the {} ROM", file.rom);
    ensure!(file.atlas == atlas, "{dir} was made with another atlas");
    // The root is there already, and parents come before their children.
    for (i, (parent, replay, pads)) in file.nodes.into_iter().enumerate().skip(1) {
        archive.nodes.push(Node { parent, replay, pads: pads.into_iter().map(unpack_pad).collect(), blob: None });
        if replay == 0 {
            archive.restore(game, i as u32)?;
            archive.nodes[i].blob = Some(pack(&archive.reference, game));
        }
    }
    archive.cell_of = file.cells.iter().enumerate().map(|(i, c)| (c.key.clone(), i)).collect();
    (archive.cells, archive.lanes) = (file.cells, file.lanes);
    Ok(file.bandit)
}

/// Writes the best cell's inputs as a movie, once replaying them from power-on gives exactly
/// the state the search had.
fn export(path: &str, archive: &MiniArchive, w: &mut Worker) -> Result<()> {
    let best = archive.best().context("nothing to export")?;
    let pads = archive.path(best.at.node);
    archive.restore(&mut w.base, best.at.node)?;
    archive.restore(&mut w.play, 0)?;
    pads.iter().try_for_each(|&pad| w.play.step_game(pad))?;
    ensure!(pads.len() == best.at.frame as usize, "{} inputs for a state at frame {}", pads.len(), best.at.frame);
    ensure!(w.play.save_state().as_bytes() == w.base.save_state().as_bytes(), "the best route doesn't replay from power-on");
    write_m64_pads(path, &pads)?;
    println!("exported {path}: {} stars at frame {}, replayed from power-on", best.rank.1, pads.len());
    Ok(())
}

// ---------- 5. Progress ----------

fn tick(archive: &MiniArchive, bandit: &MiniBandit, seconds: f64, frames: u64) {
    let stats = ThompsonStats::new(archive.cells.iter().map(|c| &c.post), archive.lanes.len());
    let (stars, frame) = archive.best().map_or((0, 0), |b| (b.rank.1, b.at.frame));
    let mut top: Vec<_> = bandit.0.iter().collect();
    top.sort_by_key(|(_, a)| Reverse(a.picks));
    let top: Vec<String> = top.iter().take(3).map(|(kind, a)| format!("{kind} {}x {:.2}", a.picks, a.post.mean())).collect();
    println!(
        "{seconds:6.1}s | {:6.0} fps | {:6} cells | {:4} lanes | best {stars}* @f{frame} | unvis {:4.1}% | {}",
        frames as f64 / seconds.max(1e-9), stats.cells, stats.lanes, stats.unvis_pct, top.join(", ")
    );
}

// ---------- 6. The command line ----------

const USAGE: &str = "venturi_mini <atlas.json> --rom <rom.z64> [options]
  --minutes <M>         how long to search (default 1)
  --batches <N>         stop after N batches instead, for a repeatable run
  --threads <N>         worker threads (default 1), which don't change the result
  --rng-seed <N>        the search's random seed (default 0)
  --seed <movie>        start where this .m64 ends (default: the castle grounds)
  --load-route <movie>  add the states all along this .m64
  --load-archive <dir>  continue a saved archive
  --save-archive <dir>  save the archive at the end
  --export <movie>      write the best route as an .m64";

fn main() -> Result<()> {
    let (mut atlas_path, mut options) = (None, HashMap::new());
    let mut args = std::env::args().skip(1);
    while let Some(arg) = args.next() {
        match arg.strip_prefix("--") {
            Some("help") => return Ok(println!("{USAGE}")),
            Some(name) if USAGE.contains(&format!("--{name} <")) => {
                options.insert(name.to_string(), args.next().with_context(|| format!("{arg} needs a value"))?);
            }
            None if atlas_path.is_none() => atlas_path = Some(arg),
            _ => bail!("unexpected argument {arg}\n{USAGE}"),
        }
    }
    let option = |name: &str| options.get(name).map(String::as_str);
    let atlas = fs::read_to_string(atlas_path.context(USAGE)?)?;
    let minutes: f64 = option("minutes").unwrap_or("1").parse()?;
    let batches: u64 = option("batches").map_or(Ok(u64::MAX), str::parse)?;
    let threads: usize = option("threads").unwrap_or("1").parse()?;
    let mut rng = SmallRng::seed_from_u64(option("rng-seed").unwrap_or("0").parse()?);

    // The ROM comes first: the atlas and the directives depend on the game's version.
    let games: SM64GameGenerator = obrrt_core::version::generator(option("rom").context("--rom is missing")?)?;
    let tree = Tree::load(&atlas)?;
    let made_for = tree.version.as_deref().unwrap_or("us");
    if made_for != obrrt_core::version::current().as_str() {
        eprintln!("warning: this atlas was made for the {made_for} game");
    }
    let exclude_kinds = Some(tree.exclude_directives().to_vec());
    setup::configure(&setup::ObjCfg { tech: tree.tech_spec(false).map(String::from), exclude_kinds, ..Default::default() }).map_err(anyhow::Error::msg)?;
    let pool = if threads > 1 { Some(rayon::ThreadPoolBuilder::new().num_threads(threads).build()?) } else { None };
    let workers = (0..threads.max(1)).map(|_| Ok(Mutex::new(Worker { base: games.create_game()?, play: games.create_game()?, frames: 0 }))).collect::<Result<Vec<_>>>()?;

    let mut game = games.create_game()?;
    let menus = skip_menu_pads();
    menus.iter().try_for_each(|&pad| game.step_game(pad))?;
    let mut archive = MiniArchive::new(tree, &games.create_game()?, game.save_state());
    let mut bandit = match option("load-archive") {
        Some(dir) => load_archive(dir, &mut archive, &mut game, &atlas)?,
        None => MiniBandit::default(),
    };
    if let Some(path) = option("load-route") {
        let [_, new, faster] = seed(&mut archive, &mut game, &read_m64_pads(path)?, 0)?;
        println!("{path}: {new} new cells, {faster} faster");
    }
    if option("seed").is_some() || archive.cells.is_empty() {
        let pads = option("seed").map_or(Ok(menus), read_m64_pads)?;
        seed(&mut archive, &mut game, &pads, pads.len().saturating_sub(1))?;
    }
    ensure!(!archive.cells.is_empty(), "the movie doesn't end in a playable state");

    let (clock, mut frames, mut ticked, mut batch) = (Instant::now(), 0, 0.0, 0);
    while batch < batches && clock.elapsed().as_secs_f64() < 60.0 * minutes {
        let jobs = (0..BATCH).map(|_| plan_job(&archive, &mut rng)).collect();
        for done in run_batch(&archive, &bandit, &workers, pool.as_ref(), jobs)? {
            frames += done.frames;
            merge_result(&mut archive, &mut bandit, done);
        }
        batch += 1;
        if clock.elapsed().as_secs_f64() - ticked >= TICK_SECONDS {
            ticked = clock.elapsed().as_secs_f64();
            tick(&archive, &bandit, ticked, frames);
        }
    }
    tick(&archive, &bandit, clock.elapsed().as_secs_f64(), frames);
    if let Some(dir) = option("save-archive") {
        save_archive(dir, &archive, &bandit, &atlas)?;
        println!("saved {dir}: {} cells, {} nodes", archive.cells.len(), archive.nodes.len());
    }
    if let Some(path) = option("export") {
        export(path, &archive, &mut workers[0].lock().unwrap())?;
    }
    Ok(())
}
