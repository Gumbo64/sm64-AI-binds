//! Venturi in one file. Learn where to return, what to try there, and which inputs to keep.
//! For production searches use `venturi_cli.py run`. Here, start with `draw_cell`
//! and follow one batch through `run_search`.
use std::collections::{BTreeMap, HashMap};
use std::{cell::RefCell, cmp::Reverse, fs, path::Path, sync::Arc, time::Instant};

use anyhow::{Context, Result, ensure};
use lz4_flex::{compress_prepend_size, decompress_size_prepended};
use obrrt_core::noise::{Slot, Variant};
use obrrt_core::{Generator, Objective, St, mover, read_state, start_eta, start_rank, util, version};
use obrrt_objectives::{Registry, setup};
use obrrt_search::ga::Worker;
use rand::{Rng, SeedableRng, rngs::SmallRng};
use rayon::prelude::*;
use serde::{Deserialize, Serialize};
use sm64_binds::{GamePad, SM64Game, SM64GameGenerator};
use venturi::objective::{Key, LensMeta, Tree};
use venturi::sampling::{BetaPosterior, ThompsonStats, select_best_arm};
use venturi::{m64, objectives::util::press_through, rom, search::zone, store::Packer};

// 1. Where to return? A stage contains milestone lanes, each with many spatial cells.
// Drawing once per arm at each level keeps a finely divided stage from owning the lottery.
const SIDEWAYS_CREDIT: f32 = 0.35;
type Progress = ((u8, i16), i32);

fn stage_prog(tree: &Tree, st: &St) -> Progress {
    (st.progress(), tree.stage_bonus(st).unwrap_or(-1))
}

#[derive(Default)]
struct Branch {
    children: Vec<usize>,
    frontier: Option<Progress>, // furthest controllable visit
    arm: BetaPosterior,
}

struct Cell {
    tip: usize,             // immutable input history of the fastest visit
    stage: usize,
    lane: usize,
    arm: BetaPosterior,
}

impl Archive {
    fn draw_cell(&mut self, rng: &mut SmallRng) -> usize {
        // On a loaded route, also retry the last playable stretch before the goal.
        if self.goal.is_some() && rng.random_bool(0.5) {
            let end = &self.best().st;
            let near = select_best_arm(&self.cells, rng, |cell, r| {
                let st = &self.nodes[cell.tip].st;
                if st.frame >= end.frame || end.frame - st.frame > 120 || busy(&self.tree, st) {
                    return f64::NEG_INFINITY;
                }
                cell.arm.sample(r) as f64
            });
            if let Some(id) = near { return id; }
        }
        // Try each new forced animation promptly.
        if let Some(id) = self.busy.pop() { return id; }

        // Usually expand the most advanced playable lanes. Keep occasional
        // unrestricted draws so an earlier branch can still find a shortcut.
        let focus = rng.random_bool(0.85);
        let frontier = self.stages.iter().filter_map(|g| g.frontier).max();
        let stage = select_best_arm(&self.stages, rng, |group, r| {
            if focus && group.frontier != frontier { return f64::NEG_INFINITY; }
            group.arm.sample(r) as f64
        }).unwrap();
        let lanes = &self.stages[stage].children;
        let lane = select_best_arm(lanes, rng, |&id, r| {
            let l = &self.lanes[id];
            if focus && l.frontier != frontier { return f64::NEG_INFINITY; }
            l.arm.sample_with_rarity(r, l.children.len()) as f64
        }).unwrap();
        let cells = &self.lanes[lanes[lane]].children;
        let cell = select_best_arm(cells, rng, |&id, r| self.cells[id].arm.sample(r) as f64).unwrap();
        cells[cell]
    }

    // Retry stalled directives from a better start in this stage. ETA can value
    // partial completion. The objective decides whether changing lanes is safe.
    fn retry_from(&self, id: usize, obj: &dyn Objective) -> usize {
        let cell = &self.cells[id];
        let start = &self.nodes[cell.tip].st;
        if !obj.allows_spatial_snap() || obj.steer_target(start).is_none() { return id; }
        let locked = start.holding || obj.stay_in_lane_on_snap(self.tree.tracks_red_coins(start));
        // A low ETA can be a dead end. Charge a few frames for each prior visit.
        let mut best = (id, f64::INFINITY);
        for &lane in &self.stages[cell.stage].children {
            if locked && lane != cell.lane { continue; }
            for &i in &self.lanes[lane].children {
                let st = &self.nodes[self.cells[i].tip].st;
                if st.zone() != start.zone() || st.progress() != start.progress() || busy(&self.tree, st) { continue; }
                if !obj.base_criteria(st) || !obj.exists_in(st) || priority(&self.tree, st, obj) <= 0.0 { continue; }
                let rank = start_rank(obj, st) + 9.0 * f64::from(self.cells[i].arm.visits);
                if rank < best.1 { best = (i, rank); }
            }
        }
        best.0
    }

    fn credit(&mut self, trial: Trial) {
        let (id, reward) = (trial.cell, trial.reward);
        let cell = &mut self.cells[id];
        self.stages[cell.stage].arm.credit(reward);
        self.lanes[cell.lane].arm.credit(reward);
        cell.arm.credit(reward);
        if let Some(kind) = &trial.kind { self.bandit.update(kind, trial.met, reward); }
        self.trials.push(trial);
    }
}

// 2. What to try? The atlas can override the marketplace's priorities per stage.
#[derive(Default)]
struct Kind {
    arm: BetaPosterior,
    tried: usize,
    met: usize,
}

#[derive(Default)]
struct Bandit(BTreeMap<String, Kind>);

fn priority(tree: &Tree, st: &St, obj: &dyn Objective) -> f64 {
    tree.directive_weight(st, obj.kind()).unwrap_or_else(|| obj.default_priority())
}

impl Bandit {
    fn choose(&self, tree: &Tree, s: &St, rng: &mut SmallRng) -> Option<Arc<dyn Objective>> {
        if !s.modal() && (busy(tree, s) || rng.random_bool(0.1)) { return None; }

        // Weighted reservoir per kind, then one posterior draw per kind in stable order.
        let mut kinds = BTreeMap::new();
        for obj in Registry.generate(s, rng) {
            let kind = obj.kind();
            let priority = priority(tree, s, obj.as_ref());
            if priority <= 0.0 || !obj.base_criteria(s) || !obj.exists_in(s) { continue; }
            let weight = priority * obj.obj_weight(s);
            if weight <= 0.0 || !start_eta(obj.as_ref(), s).is_finite() { continue; }
            let (total, target) = kinds.entry(kind).or_insert((0.0, obj.clone()));
            *total += weight;
            if rng.random::<f64>() * *total < weight { *target = obj; }
        }
        let choices: Vec<_> = kinds.into_values().collect();
        let i = select_best_arm(&choices, rng, |(weight, obj), r| {
            let arm = self.0.get(obj.kind()).map(|k| k.arm).unwrap_or_default();
            weight * arm.sample(r) as f64
        })?;
        Some(choices[i].1.clone())
    }

    fn update(&mut self, name: &str, met: bool, reward: f32) {
        let k = self.0.entry(name.to_owned()).or_default();
        k.arm.discount(0.97);
        k.arm.credit(reward);
        k.tried += 1;
        k.met += usize::from(met);
    }
}

// 3. One synchronous batch. Only the coordinator changes the archive.
fn run_search(a: &mut Archive, factory: &SM64GameGenerator, limits: Limits) -> Result<()> {
    let mut game = factory.create_game()?;
    let mut rng = SmallRng::seed_from_u64(limits.seed);
    let pool = (limits.threads > 1).then(|| {
        rayon::ThreadPoolBuilder::new().num_threads(limits.threads).build()
    }).transpose()?;
    let start = Instant::now();
    let (mut batches, mut frames, mut tick) = (0, 0, 2.0);

    // One thread executes the same pair serially. Higher widths use one job per worker.
    let width = limits.threads.max(2);
    while batches < limits.batches && start.elapsed().as_secs_f64() < limits.seconds {
        mover::publish();
        let jobs: Vec<_> = (0..width).map(|_| plan_job(a, &mut rng)).collect();
        let results = match &pool {
            None => jobs.into_iter().map(|job| run_job(a, factory, job)).collect::<Result<Vec<_>>>()?,
            Some(pool) => pool.install(|| jobs.into_par_iter()
                .map(|job| run_job(a, factory, job)).collect::<Result<Vec<_>>>())?,
        };
        // Indexed parallel iteration preserves input order.
        for result in results {
            frames += merge_result(a, &mut game, result)?;
        }
        batches += 1;
        let elapsed = start.elapsed().as_secs_f64();
        if elapsed >= tick {
            report(a, elapsed, batches, frames);
            tick = elapsed + 2.0;
        }
    }
    report(a, start.elapsed().as_secs_f64(), batches, frames);
    report_lenses(a);
    Ok(())
}

// Plan on one view of the archive. Jobs own their randomness and their starting
// node, even if a sibling replaces that cell before we merge its result.
struct Job {
    id: usize,
    parent: usize,
    directive: Option<Arc<dyn Objective>>,
    rng: SmallRng,
}

fn plan_job(a: &mut Archive, rng: &mut SmallRng) -> Job {
    let mut id = a.draw_cell(rng);
    let node = &a.nodes[a.cells[id].tip];
    let mut directive = a.bandit.choose(&a.tree, &node.st, rng);
    if let Some(obj) = &directive
        && let Some(k) = a.bandit.0.get(obj.kind())
        && k.tried > k.met
        && rng.random_bool(0.85)
    {
        id = a.retry_from(id, obj.as_ref());
        // When repeated retries fail, use cheap fitted inputs to find new approaches.
        if k.met == 0 && k.tried >= 4 && rng.random_bool(0.8) { directive = None; }
    }
    let parent = a.cells[id].tip;
    Job { id, parent, directive, rng: SmallRng::from_rng(rng) }
}

struct Outcome {
    job: Job,
    pads: Vec<GamePad>,
    met: bool,
    frames: u64,
}

struct Limits {
    threads: usize,
    batches: u64,
    seconds: f64,
    seed: u64,
}

fn merge_result(a: &mut Archive, game: &mut SM64Game, out: Outcome) -> Result<u64> {
    let Outcome { job, pads, met, frames } = out;
    let (nodes, lanes, progress) = (a.nodes.len(), a.lanes.len(), a.best().progress);
    let replayed = a.replay(game, job.parent, &pads, false)?;
    let milestone = a.lanes.len() > lanes || a.best().progress > progress;
    let reward = if milestone { 1.0 } else if a.nodes.len() > nodes { SIDEWAYS_CREDIT } else { 0.0 };
    let kind = job.directive.map(|obj| obj.kind().to_owned());
    a.credit(Trial { cell: job.id, kind, met, reward });
    Ok(frames + replayed)
}

// 4. Run the marketplace's multi-generation GA. Only its chosen inputs go back
// to the archive. Fitted pink noise continues the recent stick and button history.
fn busy(tree: &Tree, st: &St) -> bool {
    tree.busy(st) || !st.controllable()
}

fn run_job(a: &Archive, factory: &SM64GameGenerator, mut job: Job) -> Result<Outcome> {
    thread_local! { static WORKER: RefCell<Option<Worker>> = const { RefCell::new(None) }; }
    let start = &a.nodes[job.parent];
    let rng = &mut job.rng;
    if let Some(obj) = &job.directive {
        let attempt = WORKER.with_borrow_mut(|slot| {
            if slot.is_none() { *slot = Some(Worker::new(factory)?); }
            let worker = slot.as_mut().unwrap();
            a.packer.restore_into(&mut worker.base, &start.save)?;
            let params = venturi::config::obrrt2_ga_params();
            worker.attempt_full(&[obj.as_ref()], &start.st, None, rng, params, None, None)
        })?;
        let met = attempt.segments.iter().any(|s| s.success);
        let pads = attempt.segments.into_iter().flat_map(|s| s.inputs).collect();
        return Ok(Outcome { job, pads, met, frames: attempt.frames });
    }

    let pads = if busy(&a.tree, &start.st) {
        press_through(0, 0, 260)
    } else {
        let history = a.tail(job.parent, 12);
        let mut fitted = Slot::fit(rng, Variant::named("pink").unwrap(), &history);
        (0..90).map(|_| fitted.next(rng)).collect()
    };
    Ok(Outcome { job, pads, met: false, frames: 0 })
}

// 5. Cells can improve. Input histories never change, so descendants of
// replaced cells still replay exactly. Node zero is power-on.
type Bucket = (u16, Key);

#[derive(Serialize, Deserialize)]
struct Trial {
    cell: usize,
    kind: Option<String>,
    met: bool,
    reward: f32,
}

struct Node {
    parent: usize,
    pads: Vec<GamePad>,
    st: St,
    age: u32,
    progress: Progress,
    save: Box<[u8]>,
}

struct Archive {
    tree: Tree,
    packer: Packer,
    meta: Vec<LensMeta>,
    nodes: Vec<Node>,
    best: usize,
    cells: Vec<Cell>,
    buckets: HashMap<Bucket, usize>,
    lanes: Vec<Branch>,
    milestones: HashMap<Bucket, usize>,
    stages: Vec<Branch>,
    groups: BTreeMap<u16, usize>,
    busy: Vec<usize>,
    bandit: Bandit,
    trials: Vec<Trial>,
    goal: Option<usize>,
}

impl Archive {
    fn new(tree: Tree, game: &SM64Game) -> Self {
        // Store LZ4 deltas against one reference per zone, including power-on.
        let st = read_state(game, 0, true);
        let packer = Packer::new(&game.save_state(), zone(&st));
        let root = Node {
            save: packer.pack_game(game, zone(&st)), st, age: 0, progress: ((0, 0), -1),
            parent: 0, pads: Vec::new(),
        };
        Self {
            meta: tree.lens_meta(), tree, packer, nodes: vec![root], best: 0, goal: None, trials: Vec::new(),
            cells: Vec::new(), buckets: HashMap::new(), lanes: Vec::new(), milestones: HashMap::new(),
            stages: Vec::new(), groups: BTreeMap::new(), busy: Vec::new(), bandit: Bandit::default(),
        }
    }

    fn best(&self) -> &Node { &self.nodes[self.best] }

    fn same_goal(a: &St, b: &St) -> bool {
        a.progress() == b.progress() && a.save_flags == b.save_flags && a.course_stars == b.course_stars
    }

    fn tail(&self, mut tip: usize, limit: usize) -> Vec<GamePad> {
        let mut pads = Vec::new();
        while tip != 0 && pads.len() < limit {
            let node = &self.nodes[tip];
            pads.extend(node.pads.iter().rev().take(limit - pads.len()).copied());
            tip = node.parent;
        }
        pads.reverse();
        pads
    }

    // The full key defines a cell. Just the discrete milestone fields define a lane.
    fn cell_for(&mut self, key: Bucket) -> usize {
        if let Some(&id) = self.buckets.get(&key) { return id; }
        let stage = *self.groups.entry(key.0).or_insert_with(|| {
            self.stages.push(Branch::default());
            self.stages.len() - 1
        });
        let fields = key.1.iter().copied().filter(|&(lens, field, _)| {
            field < 32 && self.meta[lens as usize].milestone_mask & (1 << field) != 0
        }).collect();
        let lane = *self.milestones.entry((key.0, fields)).or_insert_with(|| {
            self.stages[stage].children.push(self.lanes.len());
            self.lanes.push(Branch::default());
            self.lanes.len() - 1
        });
        let id = self.cells.len();
        self.buckets.insert(key, id);
        self.lanes[lane].children.push(id);
        self.cells.push(Cell { tip: 0, stage, lane, arm: BetaPosterior::default() });
        id
    }

    fn replay(&mut self, game: &mut SM64Game, mut parent: usize, pads: &[GamePad], end_only: bool) -> Result<u64> {
        let from = &self.nodes[parent];
        self.packer.restore_into(game, &from.save)?;
        let (frame, mut area, mut age) = (from.st.frame, from.st.zone(), from.age);
        let mut offset = 0;
        for (i, &pad) in pads.iter().enumerate() {
            game.step_game(pad)?;
            let st = read_state(game, frame + i as u32 + 1, true);
            age = if area == st.zone() { age + 1 } else { 0 };
            area = st.zone();
            if end_only && i + 1 < pads.len() { continue; }

            let key = (self.tree.group(&st), self.tree.key_with_zone_frames(&st, Some(age)));
            let id = self.cell_for(key);
            let old = self.cells[id].tip;
            if old != 0 && self.nodes[old].st.frame <= st.frame { continue; }

            // Defer the expensive snapshot until this frame wins its bucket, even
            // against earlier jobs in the same batch. Keep the old arm's evidence.
            let tip = self.nodes.len();
            let progress = stage_prog(&self.tree, &st);
            let best = self.best();
            let wins = if let Some(goal) = self.goal {
                let target = &self.nodes[goal].st;
                st.frame < best.st.frame && Self::same_goal(&st, target)
            } else {
                (progress, Reverse(st.frame)) > (best.progress, Reverse(best.st.frame))
            };
            if self.best == 0 || wins { self.best = tip; }
            if busy(&self.tree, &st) {
                self.busy.push(id);
            } else {
                let cell = &self.cells[id];
                let stage = &mut self.stages[cell.stage];
                let lane = &mut self.lanes[cell.lane];
                stage.frontier = stage.frontier.max(Some(progress));
                lane.frontier = lane.frontier.max(Some(progress));
            }
            self.cells[id].tip = tip;
            self.nodes.push(Node {
                save: self.packer.pack_game(game, zone(&st)),
                parent, pads: pads[offset..=i].to_vec(), st, age, progress,
            });
            parent = tip;
            offset = i + 1;
        }
        Ok(pads.len() as u64)
    }
}

// 6. Persist inputs and evidence, never emulator memory. Replaying edges in
// order reconstructs every cell ID, including the parents of replaced cells.
impl Archive {
    fn save(&self, dir: &str, atlas: &str) -> Result<()> {
        fs::create_dir_all(dir)?;
        let edges: Vec<_> = self.nodes[1..].iter().map(|n| (n.parent, &n.pads)).collect();
        let data = serde_json::to_vec(&(version::current().as_str(), atlas, edges,
                                       &self.trials, &self.busy, self.goal, self.best))?;
        let path = Path::new(dir).join("edges.lz4");
        fs::write(path.with_extension("tmp"), compress_prepend_size(&data))?;
        fs::rename(path.with_extension("tmp"), path)?;
        Ok(())
    }

    fn load(&mut self, game: &mut SM64Game, dir: &str, atlas: &str) -> Result<()> {
        let bytes = fs::read(Path::new(dir).join("edges.lz4"))?;
        type Saved = (String, String, Vec<(usize, Vec<GamePad>)>, Vec<Trial>, Vec<usize>, Option<usize>, usize);
        let (rom, schema, edges, trials, busy, goal, best): Saved =
            serde_json::from_slice(&decompress_size_prepended(&bytes)?)?;
        ensure!(schema == atlas, "archive belongs to another atlas");
        version::check_saved(Some(&rom), "archive")?;
        for (parent, pads) in edges {
            let count = self.nodes.len();
            ensure!(parent < count, "invalid archive parent");
            self.replay(game, parent, &pads, true)?;
            ensure!(self.nodes.len() == count + 1, "archive buckets differ, check the atlas");
        }
        ensure!(best > 0 && best < self.nodes.len() && goal.is_none_or(|i| i < self.nodes.len()), "invalid goal");
        ensure!(busy.iter().all(|&i| i < self.cells.len()), "invalid busy cell");
        (self.busy, self.goal, self.best) = (busy, goal, best);
        for trial in trials {
            ensure!(trial.cell < self.cells.len(), "invalid trial");
            self.credit(trial);
        }
        Ok(())
    }
}

fn report_lenses(a: &Archive) {
    let mut active = vec![false; a.tree.insts.len()];
    for (group, key) in a.buckets.keys() {
        active[*group as usize] = true;
        for &(lens, _, _) in key { active[lens as usize] = true; }
    }
    let names: Vec<_> = a.tree.insts.iter().filter(|l| active[l.id])
        .map(|l| l.name.as_ref().unwrap_or(&l.kind).as_str()).collect();
    println!("active: {}", names.join(" "));
}

fn report(a: &Archive, elapsed: f64, batches: u64, frames: u64) {
    let best = a.best();
    let stats = ThompsonStats::new(a.cells.iter().map(|c| &c.arm), a.lanes.len());
    let mut kinds: Vec<_> = a.bandit.0.iter().collect();
    kinds.sort_by_key(|(_, k)| Reverse(k.tried));
    let top: Vec<_> = kinds.iter().take(6).map(|(name, k)| format!("{name}={}/{}", k.met, k.tried)).collect();
    let met: usize = kinds.iter().map(|(_, k)| k.met).sum();
    let tried: usize = kinds.iter().map(|(_, k)| k.tried).sum();
    let stage = &a.tree.insts[a.tree.group(&best.st) as usize];
    println!("{elapsed:.3}s | {frames} frames {:.0} fps | cells={} lanes={} stages={} | \
        best={} stars/{}f/{} | Thompson {stats} | directives={met}/{tried} {} | batches={batches}",
        frames as f64 / elapsed.max(1e-6), a.cells.len(), a.lanes.len(), a.stages.len(),
        best.st.stars, best.st.frame, stage.name.as_ref().unwrap_or(&stage.kind), top.join(" "));
}

const USAGE: &str = "venturi_mini <atlas.json> --rom <rom.z64> [--minutes 0.5] [--batches N]
    [--threads 1] [--rng-seed 1] [--seed prefix.m64 | --load-route ref.m64 | --load-archive dir]
    [--save-archive dir] [--export out.m64]";

fn main() -> Result<()> {
    // Share the production marketplace defaults, including per-objective GA budgets.
    let mut args = venturi::run::atlas_args(std::env::args().skip(1).collect()).into_iter();
    let atlas = args.next().context(USAGE)?;
    if matches!(atlas.as_str(), "--help" | "-h") { println!("{USAGE}"); return Ok(()); }
    let mut opts = HashMap::new();
    while let Some(flag) = args.next() {
        ensure!(opts.insert(flag, args.next().context(USAGE)?).is_none(), "duplicate flag");
    }
    let rom_path = opts.remove("--rom").context(USAGE)?;
    let threads: usize = opts.remove("--threads").as_deref().unwrap_or("1").parse()?;
    let seed: u64 = opts.remove("--rng-seed").as_deref().unwrap_or("1").parse()?;
    let batches = opts.remove("--batches").map(|v| v.parse::<u64>()).transpose()?;
    let minutes = opts.remove("--minutes").map(|v| v.parse::<f64>()).transpose()?;
    ensure!(threads > 0 && minutes.is_none_or(|v| v.is_finite() && v >= 0.0), "{USAGE}");
    let seconds = minutes.map_or(if batches.is_some() { f64::INFINITY } else { 30.0 }, |m| m * 60.0);
    let prefix = opts.remove("--seed");
    let route = opts.remove("--load-route");
    let load = opts.remove("--load-archive");
    let save = opts.remove("--save-archive");
    let export = opts.remove("--export");
    ensure!(opts.is_empty(), "unknown options {opts:?}\n{USAGE}");
    ensure!([&prefix, &route, &load].iter().filter(|o| o.is_some()).count() <= 1, "{USAGE}");

    let bytes = rom::to_z64_noting(fs::read(&rom_path)?, &rom_path);
    let factory = version::generator_from_bytes(bytes)?;
    let schema = fs::read_to_string(&atlas)?;
    let tree = Tree::load(&schema)?;
    version::check_saved(tree.version.as_deref(), "atlas")?;
    setup::configure(&setup::ObjCfg {
        tech: tree.tech_spec(false).map(str::to_owned),
        exclude_kinds: Some(tree.exclude_directives().to_vec()),
        ..Default::default()
    }).map_err(anyhow::Error::msg)?;
    let mut game = factory.create_game()?;
    let mut a = Archive::new(tree, &game);
    if let Some(dir) = load {
        a.load(&mut game, &dir, &schema)?;
    } else {
        let pads = match route.as_ref().or(prefix.as_ref()) {
            Some(path) => m64::read_m64_pads(path)?,
            None => util::skip_menu_pads(),
        };
        a.replay(&mut game, 0, &pads, route.is_none())?;
        if route.is_some() && a.best().st.stars > 0 {
            let end = &a.best().st;
            a.best = a.nodes.iter().position(|n| Archive::same_goal(&n.st, end)).unwrap();
            a.goal = Some(a.best);
        }
    }
    ensure!(!a.cells.is_empty(), "no cells in input");

    run_search(&mut a, &factory, Limits { threads, batches: batches.unwrap_or(u64::MAX), seconds, seed })?;
    if let Some(dir) = save { a.save(&dir, &schema)?; }
    if let Some(path) = export { m64::write_m64_pads(&path, &a.tail(a.best, usize::MAX))?; }
    Ok(())
}
