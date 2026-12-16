//! A tiny Go-Explore loop. The atlas defines equivalence, the marketplace proposes
//! actions, and only the coordinator decides which outcomes survive.
//! For reproducibility use a fixed --batches, --threads and --rng-seed.
use std::{cell::RefCell, cmp::Reverse, collections::{BTreeMap, HashMap, HashSet},
          fs, path::Path, sync::Arc, time::Instant};

use anyhow::{Context, Result, ensure};
use lz4_flex::{compress_prepend_size, decompress_size_prepended};
use objective_scattershot::objective::{Key, LensMeta, Tree};
use obrrt_core::{Budget, Eta, Generator, Mem, Objective, St, mover, noise, read_state, util, version};
use obrrt_objectives::{Registry, setup};
use rand::{Rng, SeedableRng, rngs::SmallRng};
use rayon::prelude::*;
use sm64_binds::{GamePad, SM64Game, SaveState, buttons::A_BUTTON};
use venturi::{m64, rom, sampling::{BetaPosterior, ThompsonStats, select_best_arm}};

type Bucket = (u16, Key);
type Progress = (u8, i16, bool, i32);
type Edge = (usize, Vec<GamePad>); // immutable parent edge and the inputs since then

#[derive(Clone)]
struct Snapshot {
    st: St,
    zone_frames: u32,
    blob: Arc<[u8]>,
}

impl Snapshot {
    fn capture(game: &SM64Game, st: &St, zone_frames: u32) -> Self {
        let blob = compress_prepend_size(game.save_state().as_bytes()).into();
        Self { st: st.clone(), zone_frames, blob }
    }

    fn restore(&self, game: &mut SM64Game) -> Result<()> {
        game.load_state(&SaveState::from_bytes(decompress_size_prepended(&self.blob)?)?)
    }
}

struct Cell {
    point: Snapshot,
    tip: usize,
    lane: usize,
    progress: Progress,
    arm: BetaPosterior,
}

#[derive(Default)]
struct Lane {
    group: u16,
    cells: Vec<usize>,
    arm: BetaPosterior,
}

#[derive(Default)]
struct MiniArchive {
    meta: Vec<LensMeta>,
    cells: Vec<Cell>,
    buckets: HashMap<Bucket, usize>,
    lanes: Vec<Lane>,
    milestones: HashMap<Bucket, usize>,
    edges: Vec<Edge>,
    frontier: Vec<usize>,
    best: usize,
}

fn bucket(tree: &Tree, s: &St, age: u32) -> Bucket {
    (tree.group(s), tree.key_with_zone_frames(s, Some(age)))
}

fn busy(tree: &Tree, s: &St) -> bool {
    tree.busy(s) || !s.controllable()
}

impl MiniArchive {
    fn improves(&self, key: &Bucket, frame: u32) -> bool {
        self.buckets.get(key).is_none_or(|&i| frame < self.cells[i].point.st.frame)
    }

    // The second check matters when two jobs in a batch discover the same bucket.
    fn offer(&mut self, tree: &Tree, key: Bucket, point: Snapshot, parent: usize, pads: &[GamePad]) -> Option<usize> {
        let s = &point.st;
        if !self.improves(&key, s.frame) { return None; }
        let bonus = tree.stage_bonus(s).unwrap_or(if key.0 == 0 { -1 } else { 0 });
        let progress = (s.keys, s.stars, s.has_star(9, 0), bonus);
        let old_best = self.cells.get(self.best).map(|c| c.progress);
        let press = busy(tree, s);
        let tip = self.edges.len();
        self.edges.push((parent, pads.to_vec()));
        let id = if let Some(&i) = self.buckets.get(&key) {
            // Preserve the arm's evidence. Children still refer to the old immutable edge.
            let cell = &mut self.cells[i];
            cell.point = point;
            cell.tip = tip;
            cell.progress = progress;
            i
        } else {
            let discrete = key.1.iter().copied().filter(|&(lens, field, _)| {
                field < 32 && self.meta[lens as usize].milestone_mask & (1 << field) != 0
            }).collect();
            let lane = *self.milestones.entry((key.0, discrete)).or_insert_with(|| {
                self.lanes.push(Lane { group: key.0, ..Default::default() });
                self.lanes.len() - 1
            });
            let i = self.cells.len();
            self.buckets.insert(key, i);
            self.lanes[lane].cells.push(i);
            self.cells.push(Cell { point, tip, lane, progress, arm: BetaPosterior::default() });
            i
        };
        let rank = |c: &Cell| (c.progress, Reverse(c.point.st.frame));
        if id == self.best && old_best.is_some_and(|p| p > progress) {
            // A faster replacement may have lost progress that this atlas doesn't key.
            self.best = (0..self.cells.len()).max_by_key(|&i| rank(&self.cells[i])).unwrap();
        } else if rank(&self.cells[id]) > rank(&self.cells[self.best]) {
            self.best = id;
        }
        if press { self.frontier.push(id); }
        Some(tip)
    }

    fn draw(&mut self, rng: &mut SmallRng) -> usize {
        if let Some(id) = self.frontier.pop() { return id; }
        let lane = select_best_arm(&self.lanes, rng, |l, r| l.arm.sample_with_rarity(r, l.cells.len()) as f64).unwrap();
        let ids = &self.lanes[lane].cells;
        ids[select_best_arm(ids, rng, |&i, r| self.cells[i].arm.sample(r) as f64).unwrap()]
    }
}

const SIDEWAYS_CREDIT: f32 = 0.35;

#[derive(Default)]
struct Kind {
    arm: BetaPosterior,
    tried: usize,
    met: usize,
    added: usize,
}

#[derive(Default)]
struct MiniBandit(BTreeMap<&'static str, Kind>);

impl MiniBandit {
    fn choose(&self, tree: &Tree, s: &St, rng: &mut SmallRng) -> Option<Arc<dyn Objective>> {
        if busy(tree, s) && !s.modal() { return None; }
        // One posterior draw per kind. Within the kind, sample eligible targets by weight.
        let mut kinds = BTreeMap::new();
        for obj in Registry.generate(s, rng) {
            let kind = obj.kind();
            let weight = tree.directive_weight(s, kind).unwrap_or(if obj.opt_in_only() { 0.0 } else { 1.0 });
            if weight <= 0.0 || !obj.base_criteria(s) || !obj.exists_in(s) { continue; }
            let w = obj.obj_weight(s);
            if w <= 0.0 { continue; }
            let (total, target, _) = kinds.entry(kind).or_insert((0.0, obj.clone(), weight));
            *total += w;
            if rng.random::<f64>() * *total < w { *target = obj; }
        }
        let arms: Vec<_> = kinds.into_values().collect();
        let i = select_best_arm(&arms, rng, |(total, obj, weight), r| {
            let arm = self.0.get(obj.kind()).map(|k| k.arm).unwrap_or_default();
            weight * total * arm.sample(r) as f64
        })?;
        Some(arms[i].1.clone())
    }

    fn update(&mut self, name: &'static str, met: bool, added: usize, reward: f32) {
        let k = self.0.entry(name).or_default();
        k.arm.discount(0.97);
        k.arm.credit(reward);
        k.tried += 1;
        k.met += usize::from(met);
        k.added += added;
    }
}

// Plan against one archive snapshot. No worker draws from the coordinator's RNG.
struct Job {
    id: usize,
    parent: usize,
    directive: Option<Arc<dyn Objective>>,
    rng: SmallRng,
}

fn plan_job(a: &mut MiniArchive, tree: &Tree, bandit: &MiniBandit, rng: &mut SmallRng) -> Job {
    let id = a.draw(rng);
    let cell = &a.cells[id];
    let directive = bandit.choose(tree, &cell.point.st, rng);
    Job { id, parent: cell.tip, directive, rng: SmallRng::from_rng(rng) }
}

struct Outcome {
    job: Job,
    kind: &'static str,
    met: bool,
    pads: Vec<GamePad>,
    finds: Vec<(usize, Bucket, Snapshot)>,
}

fn step(game: &mut SM64Game, prev: &St, age: &mut u32, pad: GamePad) -> Result<St> {
    game.step_game(pad)?;
    let s = read_state(game, prev.frame + 1, true);
    *age = if prev.zone() == s.zone() { *age + 1 } else { 0 };
    Ok(s)
}

fn run_job(mut job: Job, a: &MiniArchive, tree: &Tree, game: &mut SM64Game) -> Result<Outcome> {
    let start = &a.cells[job.id].point;
    start.restore(game)?;
    let mut age = start.zone_frames;
    let mut traj = vec![start.st.clone()];
    let mut pads = Vec::new();
    let mut finds = Vec::new();
    let mut seen = HashSet::new();
    let obj = job.directive.as_deref();
    let press = obj.is_none() && busy(tree, &start.st);
    let kind = obj.map_or(if press { "Press" } else { "Noise" }, Objective::kind);
    let fixed = obj.and_then(Objective::fixed);
    let overlay = obj.and_then(Objective::pad_overlay);
    let mut mem = Mem::default();
    let eta = obj.map(|d| d.eta(&start.st, &start.st, &mut mem));
    let rng = &mut job.rng;
    let jitter = eta.is_some_and(|e| e.frames().is_finite()) && rng.random_bool(0.6);
    let horizon = obj.and_then(Objective::ga_budget).map_or(90, |b| b.horizon).min(320);
    let limit = fixed.as_ref().map_or(if press { 1800 } else { horizon }, Budget::frames);
    let mut perturbation = GamePad::default();
    let mut met = false;
    for t in 0..limit {
        let s = traj.last().unwrap();
        if t % 6 == 0 { perturbation = noise::random_gamepad(rng); }
        let pad = match &fixed {
            Some(Budget::Macro(seq)) => seq[t],
            Some(Budget::Policy { policy, .. }) => policy.pad(&traj, &pads),
            None if press => GamePad::new(if t % 2 == 0 { A_BUTTON } else { 0 }, 0, 0),
            None => {
                let mut pad = perturbation;
                if let Some(d) = obj && let Some(target) = d.steer_target(s) {
                    pad = mover::mover().unwrap().control(s, target, d.arrival(s), d.steer_button(s), t, 4, None);
                    if jitter {
                        pad.stick_x = pad.stick_x.saturating_add(perturbation.stick_x / 4);
                        pad.stick_y = pad.stick_y.saturating_add(perturbation.stick_y / 4);
                        pad.button |= perturbation.button;
                    }
                }
                overlay.as_ref().map_or(pad, |o| o.pad(&traj, &pads, pad))
            }
        };
        let next = step(game, s, &mut age, pad)?;
        pads.push(pad);
        let eta = obj.map(|d| d.eta(&next, &start.st, &mut mem));
        let blocked = busy(tree, &next);
        met = eta == Some(Eta::Done) || (press && !blocked);
        let stop = met || eta == Some(Eta::Lost) || (press && !s.modal() && next.modal())
            || (!press && fixed.is_none() && blocked);
        // Forced animations need only their exit. Other rollouts keep first visits en route.
        if !press || stop || t + 1 == limit {
            let key = bucket(tree, &next, age);
            if a.improves(&key, next.frame) && seen.insert(key.clone()) {
                finds.push((pads.len(), key, Snapshot::capture(game, &next, age)));
            }
        }
        if stop { break; }
        traj.push(next);
    }
    Ok(Outcome { job, kind, met, pads, finds })
}

fn merge_result(a: &mut MiniArchive, tree: &Tree, bandit: &mut MiniBandit, out: Outcome) -> usize {
    let id = out.job.id;
    let lane = a.cells[id].lane;
    let before = (a.cells.len(), a.lanes.len(), a.cells[a.best].progress);
    let (mut parent, mut offset) = (out.job.parent, 0);
    for (end, key, point) in out.finds {
        if let Some(tip) = a.offer(tree, key, point, parent, &out.pads[offset..end]) {
            parent = tip;
            offset = end;
        }
    }
    let added = a.cells.len() - before.0;
    let milestone = a.lanes.len() > before.1 || a.cells[a.best].progress > before.2;
    let reward = if milestone { 1.0 } else if offset > 0 { SIDEWAYS_CREDIT } else { 0.0 };
    a.cells[id].arm.credit(reward);
    a.lanes[lane].arm.credit(reward);
    bandit.update(out.kind, out.met, added, reward);
    out.pads.len()
}

// Disk holds the input tree, including replaced ancestors. Replay each edge once
// to rebuild savestates and buckets. Learning statistics start fresh on reload.
impl MiniArchive {
    fn save(&self, dir: &str) -> Result<()> {
        fs::create_dir_all(dir)?;
        let data = serde_json::to_vec(&(version::current().as_str(), &self.edges[1..]))?;
        let path = Path::new(dir).join("edges.lz4");
        fs::write(path.with_extension("tmp"), compress_prepend_size(&data))?;
        fs::rename(path.with_extension("tmp"), path)?;
        Ok(())
    }

    fn load(&mut self, tree: &Tree, game: &mut SM64Game, dir: &str) -> Result<()> {
        let bytes = fs::read(Path::new(dir).join("edges.lz4"))?;
        let (rom, edges): (String, Vec<Edge>) = serde_json::from_slice(&decompress_size_prepended(&bytes)?)?;
        version::check_saved(Some(&rom), "archive")?;
        let mut points = vec![Snapshot::capture(game, &read_state(game, 0, true), 0)];
        for (parent, pads) in edges {
            let source = points.get(parent).context("invalid archive parent")?;
            if parent + 1 != points.len() { source.restore(game)?; }
            let (mut s, mut age) = (source.st.clone(), source.zone_frames);
            for &pad in &pads { s = step(game, &s, &mut age, pad)?; }
            let point = Snapshot::capture(game, &s, age);
            self.offer(tree, bucket(tree, &s, age), point.clone(), parent, &pads)
                .context("archive buckets differ, check the atlas")?;
            points.push(point);
        }
        Ok(())
    }

    fn replay(&mut self, tree: &Tree, game: &mut SM64Game, pads: &[GamePad], route: bool) -> Result<()> {
        let mut s = read_state(game, 0, true);
        let (mut age, mut parent, mut offset) = (0, 0, 0);
        for (i, &pad) in pads.iter().enumerate() {
            s = step(game, &s, &mut age, pad)?;
            if route || i + 1 == pads.len() {
                let key = bucket(tree, &s, age);
                if self.improves(&key, s.frame) {
                    let point = Snapshot::capture(game, &s, age);
                    parent = self.offer(tree, key, point, parent, &pads[offset..=i]).unwrap();
                    offset = i + 1;
                }
            }
        }
        Ok(())
    }

    fn export(&self, path: &str) -> Result<()> {
        let mut tip = self.cells[self.best].tip;
        let mut segments = Vec::new();
        while tip != 0 {
            let (parent, pads) = &self.edges[tip];
            segments.push(pads);
            tip = *parent;
        }
        let pads: Vec<_> = segments.into_iter().rev().flatten().copied().collect();
        m64::write_m64_pads(path, &pads)
    }
}

fn report(a: &MiniArchive, tree: &Tree, bandit: &MiniBandit, elapsed: f64, batches: u64, frames: usize) {
    let best = &a.cells[a.best];
    let stage = &tree.insts[a.lanes[best.lane].group as usize];
    let stats = ThompsonStats::new(a.cells.iter().map(|c| &c.arm), a.lanes.len());
    let mut kinds: Vec<_> = bandit.0.iter().collect();
    kinds.sort_by_key(|(_, k)| Reverse(k.tried));
    let top: Vec<_> = kinds.iter().take(4).map(|(name, k)| {
        format!("{name}={}/{}/+{}", k.tried, k.met, k.added)
    }).collect();
    println!("{elapsed:.2}s | batches={batches} | {:.0} fps | cells={} lanes={} | best={} stars/{}f/stage={} | Thompson {stats} | tried/met/+cells {}",
        frames as f64 / elapsed.max(1e-6), a.cells.len(), a.lanes.len(),
        best.progress.1, best.point.st.frame, stage.name.as_ref().unwrap_or(&stage.kind), top.join(" "));
}

const USAGE: &str = "venturi_mini_astra <atlas.json> --rom <rom.z64> [--minutes 0.5] [--batches N]
    [--threads 1] [--rng-seed 1] [--seed prefix.m64 | --load-route ref.m64 | --load-archive dir]
    [--save-archive dir] [--export out.m64]";

fn main() -> Result<()> {
    let mut args = std::env::args().skip(1);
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
    let tree = Tree::from_atlas_file(atlas)?;
    version::check_saved(tree.version.as_deref(), "atlas")?;
    setup::configure(&setup::ObjCfg {
        tech: tree.tech_spec(false).map(str::to_owned),
        exclude_kinds: Some(tree.exclude_directives().to_vec()),
        ..Default::default()
    }).map_err(anyhow::Error::msg)?;
    let mut game = factory.create_game()?;
    let mut a = MiniArchive { meta: tree.lens_meta(), edges: vec![(0, vec![])], ..Default::default() };
    if let Some(dir) = load {
        a.load(&tree, &mut game, &dir)?;
    } else {
        let pads = match route.as_ref().or(prefix.as_ref()) {
            Some(path) => m64::read_m64_pads(path)?,
            None => util::skip_menu_pads(),
        };
        a.replay(&tree, &mut game, &pads, route.is_some())?;
    }
    ensure!(!a.cells.is_empty(), "no cells in input");

    let mut rng = SmallRng::seed_from_u64(seed);
    let mut bandit = MiniBandit::default();
    thread_local! { static GAME: RefCell<Option<SM64Game>> = const { RefCell::new(None) }; }
    let pool = (threads > 1).then(|| rayon::ThreadPoolBuilder::new().num_threads(threads).build()).transpose()?;
    let start = Instant::now();
    let (mut count, mut frames, mut tick) = (0, 0, 2.0);
    while count < batches.unwrap_or(u64::MAX) && start.elapsed().as_secs_f64() < seconds {
        mover::publish();
        let mut jobs: Vec<_> = (0..threads).map(|_| plan_job(&mut a, &tree, &bandit, &mut rng)).collect();
        let results = if let Some(pool) = &pool {
            pool.install(|| jobs.into_par_iter().map(|job| GAME.with_borrow_mut(|slot| {
                if slot.is_none() { *slot = Some(factory.create_game()?); }
                run_job(job, &a, &tree, slot.as_mut().unwrap())
            })).collect::<Result<Vec<_>>>())?
        } else {
            vec![run_job(jobs.pop().unwrap(), &a, &tree, &mut game)?]
        };
        for out in results { frames += merge_result(&mut a, &tree, &mut bandit, out); }
        count += 1;
        let elapsed = start.elapsed().as_secs_f64();
        if elapsed >= tick {
            report(&a, &tree, &bandit, elapsed, count, frames);
            tick = elapsed + 2.0;
        }
    }
    report(&a, &tree, &bandit, start.elapsed().as_secs_f64(), count, frames);
    if let Some(dir) = save { a.save(&dir)?; }
    if let Some(path) = export { a.export(&path)?; }
    Ok(())
}
