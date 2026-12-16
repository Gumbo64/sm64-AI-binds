//! `venturi_mini_neon` — CleanRL-style single-file Venturi reference engine (~390 LOC).
//!
//! Uses ONLY `sm64-binds` + the Marketplace (`objective-scattershot` Lenses,
//! `obrrt-objectives` Directives, `atlas.json`) + `venturi::{sampling, m64, rom}` +
//! `obrrt_core::util::skip_menu_pads`.
//!
//! Architecture (top-to-bottom, CLI `main()` at the bottom):
//!   1. `MiniArchive`: min-frame Lens buckets + 2-level draw-once `Lane -> Cell` Thompson
//!      (`venturi::sampling`), lexicographic progress, and busy-frame press-through.
//!   2. `MiniBandit`: decaying per-directive Thompson bandit honoring `atlas.json` weights.
//!   3. Unified `plan_job -> run_job -> merge_result` pipeline (`--threads 1` sync or
//!      `--threads N` deterministic batched `rayon` fan-out — zero duplicated codepaths).
//!   4. `--seed`, `--load-route`, `--load-archive` / `--save-archive`, `--export`.

use std::cell::RefCell;
use std::collections::{BTreeMap, HashMap};
use std::fs;
use std::hash::{Hash, Hasher};
use std::path::Path;
use std::sync::Arc;
use std::time::{Duration, Instant};

use anyhow::{Context, Result, bail};
use lz4_flex::{compress_prepend_size, decompress_size_prepended};
use obrrt_core::noise::{Slot, Variant};
use obrrt_core::util::skip_menu_pads;
use obrrt_core::{Eta, Generator, Mem, Objective, St, read_state};
use obrrt_objectives::Registry;
use objective_scattershot::objective::{LensMeta, Tree};
use rand::rngs::SmallRng;
use rand::{Rng, SeedableRng};
use rayon::prelude::*;
use serde::{Deserialize, Serialize};
use sm64_binds::{GamePad, SM64Game, SM64GameGenerator, SaveState};
use venturi::archive::Entry;
use venturi::m64::{read_m64_pads, write_m64_pads};
use venturi::sampling::{BetaPosterior, ThompsonStats, select_best_arm};

const SIDEWAYS_CREDIT: f32 = 0.35;
const DISCOUNT_AT: f32 = 32.0;
const DISCOUNT_GAMMA: f32 = 0.985;

// ---------------------------------------------------------------------------
// 1. Archive: Buckets, 2-Level Lanes, Lexicographic Progress & Checkpoints
// ---------------------------------------------------------------------------

struct Cell {
    pads: Vec<GamePad>,
    state_lz4: Vec<u8>,
    lane: usize,
    prog: i64,
    frames: u32,
    zone: (u16, u8),
    zone_frames: u32,
    stars: i16,
    keys: u8,
    busy: bool,
    pressed: bool,
    post: BetaPosterior,
}

struct Lane {
    prog: i64,
    cells: Vec<usize>,
    post: BetaPosterior,
}

struct Found {
    pads: Vec<GamePad>,
    state_lz4: Vec<u8>,
    key: Box<[Entry]>,
    group: u16,
    prog: i64,
    frames: u32,
    zone: (u16, u8),
    zone_frames: u32,
    stars: i16,
    keys: u8,
    busy: bool,
}

struct MiniArchive {
    cells: Vec<Cell>,
    buckets: HashMap<Box<[Entry]>, usize>,
    lanes: Vec<Lane>,
    lane_map: HashMap<u64, usize>,
    lens_meta: Vec<LensMeta>,
    max_prog: i64,
    best_cell: Option<usize>,
    pending_busy: Vec<usize>,
}

impl MiniArchive {
    fn new(tree: &Tree) -> Self {
        Self {
            cells: Vec::new(),
            buckets: HashMap::new(),
            lanes: Vec::new(),
            lane_map: HashMap::new(),
            lens_meta: tree.lens_meta(),
            max_prog: i64::MIN,
            best_cell: None,
            pending_busy: Vec::new(),
        }
    }

    fn lane_sig(&self, group: u16, key: &[Entry]) -> u64 {
        let mut h = std::collections::hash_map::DefaultHasher::new();
        group.hash(&mut h);
        for &(oid, fld, val) in key {
            let mask = self.lens_meta.get(oid as usize).map_or(0, |m| m.milestone_mask);
            if fld < 32 && ((mask >> fld) & 1) != 0 {
                (oid, fld, val).hash(&mut h);
            }
        }
        h.finish()
    }

    fn stage_prog(tree: &Tree, st: &St, group: u16) -> i64 {
        let ddd = i64::from((st.course_stars.get(8).copied().unwrap_or(0) & 1) != 0);
        let bonus = i64::from(tree.group_stage_bonus(group as usize).unwrap_or(0).clamp(0, 0xF_FFFF));
        ((st.keys as i64) << 40) | ((st.stars.max(0) as i64) << 24) | (ddd << 20) | bonus
    }

    fn insert(&mut self, f: Found) -> (bool, bool, bool) {
        let sig = self.lane_sig(f.group, &f.key);
        let eff_prog = if f.busy { i64::MIN / 2 } else { f.prog };
        if let Some(&cid) = self.buckets.get(&f.key) {
            if f.frames < self.cells[cid].frames {
                let c = &mut self.cells[cid];
                c.pads = f.pads;
                c.state_lz4 = f.state_lz4;
                c.frames = f.frames;
                c.zone = f.zone;
                c.zone_frames = f.zone_frames;
                c.stars = f.stars;
                c.keys = f.keys;
                c.prog = f.prog;
                c.busy = f.busy;
                c.pressed = false;
                c.post.discount(0.25);
                if c.busy && c.prog >= self.max_prog {
                    self.pending_busy.push(cid);
                }
                self.note_best(cid);
                return (false, true, false);
            }
            return (false, false, false);
        }

        let new_lane = !self.lane_map.contains_key(&sig);
        let lane_id = *self.lane_map.entry(sig).or_insert_with(|| {
            let id = self.lanes.len();
            self.lanes.push(Lane { prog: eff_prog, cells: Vec::new(), post: BetaPosterior::default() });
            id
        });
        let prior_rate = {
            let l = &self.lanes[lane_id];
            if l.post.visits >= 8.0 { (l.post.succ / l.post.visits).clamp(0.05, 0.50) } else { 0.25 }
        };
        let cid = self.cells.len();
        self.buckets.insert(f.key, cid);
        self.cells.push(Cell {
            pads: f.pads,
            state_lz4: f.state_lz4,
            lane: lane_id,
            prog: f.prog,
            frames: f.frames,
            zone: f.zone,
            zone_frames: f.zone_frames,
            stars: f.stars,
            keys: f.keys,
            busy: f.busy,
            pressed: false,
            post: BetaPosterior::with_prior(prior_rate * 2.0, (1.0 - prior_rate) * 2.0),
        });
        let lane = &mut self.lanes[lane_id];
        lane.cells.push(cid);
        let advanced = !f.busy && f.prog > self.max_prog;
        if !f.busy && f.prog > lane.prog {
            lane.prog = f.prog;
        }
        if advanced {
            self.max_prog = f.prog;
        }
        if f.busy && f.prog >= self.max_prog {
            if self.pending_busy.len() >= 128 {
                self.pending_busy.retain(|&id| !self.cells[id].pressed);
            }
            self.pending_busy.push(cid);
        }
        self.note_best(cid);
        (true, false, advanced || new_lane)
    }

    fn note_best(&mut self, cid: usize) {
        let better = match self.best_cell {
            None => true,
            Some(bi) => {
                let (a, b) = (&self.cells[cid], &self.cells[bi]);
                (a.keys, a.stars, a.prog, std::cmp::Reverse(a.frames))
                    > (b.keys, b.stars, b.prog, std::cmp::Reverse(b.frames))
            }
        };
        if better {
            self.best_cell = Some(cid);
        }
    }

    /// 2-level draw-once Thompson selector (`Lane -> Cell`) + busy press-through.
    fn select(&mut self, rng: &mut SmallRng, in_batch: &[usize]) -> Option<usize> {
        if self.cells.is_empty() {
            return None;
        }
        if !self.pending_busy.is_empty() && rng.random_bool(0.35) {
            self.pending_busy.retain(|&id| !self.cells[id].pressed);
            if let Some(&cid) = self.pending_busy.iter().rev().find(|&&id| !in_batch.contains(&id)) {
                return Some(cid);
            }
        }
        let frontier_only = self.max_prog > i64::MIN && rng.random_bool(0.80);
        let lane_idx = select_best_arm(&self.lanes, rng, |lane, r| {
            if lane.cells.is_empty() || (frontier_only && lane.prog < self.max_prog) {
                return f64::NEG_INFINITY;
            }
            lane.post.sample_with_rarity(r, lane.cells.len()) as f64
        })
        .or_else(|| {
            select_best_arm(&self.lanes, rng, |lane, r| {
                if lane.cells.is_empty() {
                    f64::NEG_INFINITY
                } else {
                    lane.post.sample_with_rarity(r, lane.cells.len()) as f64
                }
            })
        })?;
        let pool = &self.lanes[lane_idx].cells;
        // Sample a small tournament of unique cells (or all if small) using draw-once scoring.
        let k = pool.len().min(16);
        let mut best = (None, f64::NEG_INFINITY);
        for i in 0..k {
            let cid = if pool.len() <= k { pool[i] } else { pool[rng.random_range(0..pool.len())] };
            if in_batch.contains(&cid) && pool.len() > in_batch.len() {
                continue;
            }
            let s = self.cells[cid].post.sample(rng) as f64;
            if s > best.1 {
                best = (Some(cid), s);
            }
        }
        best.0.or_else(|| pool.first().copied())
    }

    fn credit(&mut self, cid: usize, hit: f32) {
        let lane_id = self.cells[cid].lane;
        let cp = &mut self.cells[cid].post;
        cp.credit(hit);
        if cp.visits >= DISCOUNT_AT {
            cp.discount(DISCOUNT_GAMMA);
        }
        let lp = &mut self.lanes[lane_id].post;
        lp.credit(hit);
        if lp.visits >= DISCOUNT_AT {
            lp.discount(DISCOUNT_GAMMA);
        }
    }

    fn thompson_stats(&self) -> ThompsonStats {
        let active_lanes = self.lanes.iter().filter(|l| l.post.visits > 0.0).count();
        ThompsonStats::new(self.cells.iter().map(|c| &c.post), active_lanes)
    }
}

// ---------------------------------------------------------------------------
// 2. Decaying Per-Directive Bandit
// ---------------------------------------------------------------------------

#[derive(Default)]
struct DirStat {
    post: BetaPosterior,
    tried: u64,
    met: u64,
    added: u64,
}

#[derive(Default)]
struct MiniBandit {
    kinds: BTreeMap<String, DirStat>,
}

impl MiniBandit {
    fn snapshot(&self) -> HashMap<String, BetaPosterior> {
        self.kinds.iter().map(|(k, v)| (k.clone(), v.post)).collect()
    }

    fn record(&mut self, kind: &str, met: bool, added: usize, hit: f32) {
        let e = self.kinds.entry(kind.to_string()).or_default();
        e.tried += 1;
        if met {
            e.met += 1;
        }
        e.added += added as u64;
        e.post.credit(hit);
        if e.post.visits >= DISCOUNT_AT {
            e.post.discount(DISCOUNT_GAMMA);
        }
    }

    fn top_summary(&self, n: usize) -> String {
        let mut v: Vec<_> = self.kinds.iter().collect();
        v.sort_by(|a, b| b.1.tried.cmp(&a.1.tried));
        v.into_iter()
            .take(n)
            .map(|(k, s)| format!("{k}:{}/{}/+{}", s.tried, s.met, s.added))
            .collect::<Vec<_>>()
            .join(" ")
    }
}

// ---------------------------------------------------------------------------
// 3. Unified Pipeline: plan_job -> run_job -> merge_result
// ---------------------------------------------------------------------------

struct Job {
    src: usize,
    base_pads: Vec<GamePad>,
    state_lz4: Vec<u8>,
    frames: u32,
    zone: (u16, u8),
    zone_frames: u32,
    busy: bool,
    seed: u64,
    bandit: HashMap<String, BetaPosterior>,
}

struct JobResult {
    src: usize,
    kind: String,
    met: bool,
    sim_frames: u64,
    found: Vec<Found>,
}

fn plan_job(archive: &mut MiniArchive, bandit: &MiniBandit, rng: &mut SmallRng, in_batch: &[usize]) -> Option<Job> {
    let src = archive.select(rng, in_batch)?;
    let c = &archive.cells[src];
    Some(Job {
        src,
        base_pads: c.pads.clone(),
        state_lz4: c.state_lz4.clone(),
        frames: c.frames,
        zone: c.zone,
        zone_frames: c.zone_frames,
        busy: c.busy,
        seed: rng.random(),
        bandit: bandit.snapshot(),
    })
}

fn record_found(
    game: &SM64Game,
    tree: &Tree,
    base_pads: &[GamePad],
    extra: &[GamePad],
    st: &St,
    zone_frames: u32,
) -> Found {
    let group = tree.group(st);
    let key = tree.key_with_zone_frames(st, Some(zone_frames)).into_boxed_slice();
    let mut pads = Vec::with_capacity(base_pads.len() + extra.len());
    pads.extend_from_slice(base_pads);
    pads.extend_from_slice(extra);
    Found {
        pads,
        state_lz4: compress_prepend_size(game.save_state().as_bytes()),
        key,
        group,
        prog: MiniArchive::stage_prog(tree, st, group),
        frames: st.frame,
        zone: st.zone(),
        zone_frames,
        stars: st.stars,
        keys: st.keys,
        busy: tree.busy(st),
    }
}

fn eval_rollout(
    game: &mut SM64Game,
    tree: &Tree,
    raw_base: &SaveState,
    job: &Job,
    start_st: &St,
    pads: &[GamePad],
    obj: Option<&dyn Objective>,
    out: &mut Vec<Found>,
    seen: &mut HashMap<Box<[Entry]>, u32>,
) -> Result<(bool, f64, u64)> {
    game.load_state(raw_base)?;
    let mut cur_zone = job.zone;
    let mut zf = job.zone_frames;
    let mut mem = Mem::default();
    let mut best_eta = f64::INFINITY;
    let mut met = false;
    let mut stepped = 0u64;

    for (i, &pad) in pads.iter().enumerate() {
        game.step_game(pad)?;
        stepped += 1;
        let frame = job.frames + (i as u32) + 1;
        let st = read_state(game, frame, tree.objects);
        if st.zone() != cur_zone {
            cur_zone = st.zone();
            zf = 0;
        } else {
            zf += 1;
        }
        let key = tree.key_with_zone_frames(&st, Some(zf)).into_boxed_slice();
        if seen.get(&key).is_none_or(|&prev| frame < prev) {
            seen.insert(key, frame);
            out.push(record_found(game, tree, &job.base_pads, &pads[..=i], &st, zf));
        }
        if let Some(o) = obj {
            match o.eta(&st, start_st, &mut mem) {
                Eta::Done => {
                    met = true;
                    best_eta = 0.0;
                    break;
                }
                Eta::Frames(e) => best_eta = best_eta.min(e),
                Eta::Lost => break,
            }
        }
        if !st.alive() && !st.death_warp_armed() {
            break;
        }
    }
    Ok((met, best_eta, stepped))
}

fn run_job(game: &mut SM64Game, tree: &Tree, pink: Variant, job: Job) -> Result<JobResult> {
    let mut rng = SmallRng::seed_from_u64(job.seed);
    let raw_base = SaveState::from_bytes(decompress_size_prepended(&job.state_lz4)?)?;
    game.load_state(&raw_base)?;
    let start_st = read_state(game, job.frames, tree.objects);

    let mut found = Vec::new();
    let mut seen: HashMap<Box<[Entry]>, u32> = HashMap::new();
    let mut sim_frames = 0u64;

    // Busy states: press straight through cutscenes/dialogs/star dances cleanly.
    if job.busy || start_st.modal() {
        let mut pads = Vec::with_capacity(96);
        let mut cur_zone = job.zone;
        let mut zf = job.zone_frames;
        let mut cleared = false;
        for step in 0..96u32 {
            let pad = if step % 2 == 0 { GamePad::new(0x8000, 0, 0) } else { GamePad::new(0, 0, 0) };
            game.step_game(pad)?;
            sim_frames += 1;
            pads.push(pad);
            let st = read_state(game, job.frames + step + 1, tree.objects);
            if st.zone() != cur_zone {
                cur_zone = st.zone();
                zf = 0;
            } else {
                zf += 1;
            }
            if !tree.busy(&st) && !st.modal() {
                found.push(record_found(game, tree, &job.base_pads, &pads, &st, zf));
                cleared = true;
                break;
            }
        }
        return Ok(JobResult { src: job.src, kind: "Busy::PressThrough".into(), met: cleared, sim_frames, found });
    }

    // Generate Marketplace directives and pick one via draw-once Thompson * atlas weight.
    let candidates: Vec<(Arc<dyn Objective>, f64)> = Registry
        .generate(&start_st, &mut rng)
        .into_iter()
        .filter_map(|o| {
            let w = tree.directive_weight(&start_st, o.kind()).unwrap_or(1.0);
            if w <= 0.0 || !o.base_criteria(&start_st) {
                return None;
            }
            let ow = o.obj_weight(&start_st);
            (ow > 0.0).then_some((o, w * ow))
        })
        .collect();

    let picked = select_best_arm(&candidates, &mut rng, |(o, w), r| {
        let post = job.bandit.get(o.kind()).copied().unwrap_or_default();
        (post.sample(r) as f64) * w.sqrt()
    });

    if let Some(idx) = picked {
        let obj = &candidates[idx].0;
        let kind = obj.kind().to_string();
        let mut any_met = false;
        let mut best_pads: Option<(f64, Vec<GamePad>)> = None;

        // 1. Fixed macro/policy if defined.
        if let Some(budget) = obj.fixed() {
            let pads = match budget {
                obrrt_core::Budget::Macro(p) => p,
                obrrt_core::Budget::Policy { limit, policy } => {
                    game.load_state(&raw_base)?;
                    let mut states = vec![start_st.clone()];
                    let mut out_pads = Vec::with_capacity(limit);
                    for i in 0..limit {
                        let p = policy.pad(&states, &out_pads);
                        game.step_game(p)?;
                        out_pads.push(p);
                        states.push(read_state(game, job.frames + (i as u32) + 1, tree.objects));
                    }
                    out_pads
                }
            };
            let (m, e, sf) = eval_rollout(game, tree, &raw_base, &job, &start_st, &pads, Some(obj.as_ref()), &mut found, &mut seen)?;
            sim_frames += sf;
            any_met |= m;
            if best_pads.as_ref().is_none_or(|(be, _)| e < *be) {
                best_pads = Some((e, pads));
            }
        }

        // 2. Analytic gen0 policies & seeds.
        for (limit, policy) in obj.gen0_policies(&start_st).into_iter().take(2) {
            game.load_state(&raw_base)?;
            let mut states = vec![start_st.clone()];
            let mut pads = Vec::with_capacity(limit.min(90));
            for i in 0..limit.min(90) {
                let p = policy.pad(&states, &pads);
                game.step_game(p)?;
                pads.push(p);
                states.push(read_state(game, job.frames + (i as u32) + 1, tree.objects));
            }
            let (m, e, sf) = eval_rollout(game, tree, &raw_base, &job, &start_st, &pads, Some(obj.as_ref()), &mut found, &mut seen)?;
            sim_frames += sf;
            any_met |= m;
            if best_pads.as_ref().is_none_or(|(be, _)| e < *be) {
                best_pads = Some((e, pads));
            }
            if any_met {
                break;
            }
        }
        if !any_met {
            for pads in obj.gen0_seeds(&start_st).into_iter().take(3) {
                let (m, e, sf) = eval_rollout(game, tree, &raw_base, &job, &start_st, &pads, Some(obj.as_ref()), &mut found, &mut seen)?;
                sim_frames += sf;
                any_met |= m;
                if best_pads.as_ref().is_none_or(|(be, _)| e < *be) {
                    best_pads = Some((e, pads));
                }
                if any_met {
                    break;
                }
            }
        }

        // 3. Tiny pink-noise micro-search around the best seed (or fresh pink rollout).
        if !any_met {
            let mut slot = Slot::new(&mut rng, pink);
            for trial in 0..4 {
                let len = rng.random_range(24..=56);
                let mut pads: Vec<GamePad> = if trial > 0 && let Some((_, ref bp)) = best_pads {
                    let cut = rng.random_range(0..=bp.len());
                    let mut p = bp[..cut].to_vec();
                    while p.len() < len {
                        p.push(slot.next(&mut rng));
                    }
                    p
                } else {
                    (0..len).map(|_| slot.next(&mut rng)).collect()
                };
                if pads.is_empty() {
                    pads.push(slot.next(&mut rng));
                }
                let (m, e, sf) = eval_rollout(game, tree, &raw_base, &job, &start_st, &pads, Some(obj.as_ref()), &mut found, &mut seen)?;
                sim_frames += sf;
                any_met |= m;
                if best_pads.as_ref().is_none_or(|(be, _)| e < *be) {
                    best_pads = Some((e, pads));
                }
                if any_met {
                    break;
                }
            }
        }
        return Ok(JobResult { src: job.src, kind, met: any_met, sim_frames, found });
    }

    // Fallback pure pink-noise exploration when no directive is eligible.
    let mut slot = Slot::new(&mut rng, pink);
    let len = rng.random_range(20..=48);
    let pads: Vec<GamePad> = (0..len).map(|_| slot.next(&mut rng)).collect();
    let (_, _, sf) = eval_rollout(game, tree, &raw_base, &job, &start_st, &pads, None, &mut found, &mut seen)?;
    Ok(JobResult { src: job.src, kind: "Explore::Pink".into(), met: false, sim_frames: sf, found })
}

fn merge_result(archive: &mut MiniArchive, bandit: &mut MiniBandit, res: JobResult) {
    if res.src < archive.cells.len() && archive.cells[res.src].busy {
        archive.cells[res.src].pressed = true;
    }
    let (mut added, mut improved, mut advanced) = (0usize, 0usize, false);
    for f in res.found {
        let (a, i, adv) = archive.insert(f);
        added += usize::from(a);
        improved += usize::from(i);
        advanced |= adv;
    }
    let hit = if advanced || improved > 0 || res.met {
        1.0
    } else if added > 0 {
        SIDEWAYS_CREDIT
    } else {
        0.0
    };
    archive.credit(res.src, hit);
    bandit.record(&res.kind, res.met, added, hit);
}

// ---------------------------------------------------------------------------
// 4. Seeding, Route Loading, Archive Persistence & `.m64` Export
// ---------------------------------------------------------------------------

fn replay_into_archive(game: &mut SM64Game, tree: &Tree, archive: &mut MiniArchive, pads: &[GamePad], record_all: bool) -> Result<()> {
    let mut cur_zone = (0u16, 0u8);
    let mut zf = 0u32;
    for (i, &pad) in pads.iter().enumerate() {
        game.step_game(pad)?;
        let frame = (i as u32) + 1;
        let is_last = i + 1 == pads.len();
        let st = read_state(game, frame, tree.objects);
        if st.zone() != cur_zone {
            cur_zone = st.zone();
            zf = 0;
        } else {
            zf += 1;
        }
        if record_all || is_last {
            archive.insert(record_found(game, tree, &pads[..=i], &[], &st, zf));
        }
    }
    Ok(())
}

#[derive(Serialize, Deserialize)]
struct SavedArchive {
    cells: Vec<Vec<(u16, i8, i8)>>,
}

fn save_archive(dir: &Path, archive: &MiniArchive) -> Result<()> {
    fs::create_dir_all(dir)?;
    let data = SavedArchive {
        cells: archive.cells.iter().map(|c| c.pads.iter().map(|p| (p.button, p.stick_x, p.stick_y)).collect()).collect(),
    };
    fs::write(dir.join("mini_archive.json"), serde_json::to_vec(&data)?)?;
    Ok(())
}

fn load_archive(dir: &Path, game_gen: &SM64GameGenerator, tree: &Tree, archive: &mut MiniArchive) -> Result<usize> {
    let raw = fs::read(dir.join("mini_archive.json"))?;
    let data: SavedArchive = serde_json::from_slice(&raw)?;
    let mut loaded = 0usize;
    for seq in data.cells {
        let pads: Vec<GamePad> = seq.into_iter().map(|(b, x, y)| GamePad::new(b, x, y)).collect();
        let mut game = game_gen.create_game()?;
        replay_into_archive(&mut game, tree, archive, &pads, false)?;
        loaded += 1;
    }
    Ok(loaded)
}

// ---------------------------------------------------------------------------
// 5. CLI Entry Point (CleanRL-style at the bottom)
// ---------------------------------------------------------------------------

struct Args {
    atlas: String,
    rom: Option<String>,
    minutes: f64,
    batches: Option<usize>,
    threads: usize,
    rng_seed: u64,
    seed: Option<String>,
    load_route: Option<String>,
    load_archive: Option<String>,
    save_archive: Option<String>,
    export: Option<String>,
}

fn parse_args() -> Result<Args> {
    let mut it = std::env::args().skip(1);
    let mut a = Args {
        atlas: String::new(),
        rom: None,
        minutes: 0.5,
        batches: None,
        threads: 1,
        rng_seed: 1,
        seed: None,
        load_route: None,
        load_archive: None,
        save_archive: None,
        export: None,
    };
    while let Some(arg) = it.next() {
        let next = |it: &mut std::iter::Skip<std::env::Args>, flag: &str| -> Result<String> {
            it.next().with_context(|| format!("missing value for {flag}"))
        };
        match arg.as_str() {
            "-h" | "--help" => {
                println!("Usage: venturi_mini_neon <atlas.json> [--rom PATH] [--minutes 0.5] [--batches N] [--threads 1] [--rng-seed 1] [--seed M64] [--load-route M64] [--load-archive DIR] [--save-archive DIR] [--export M64]");
                std::process::exit(0);
            }
            "--rom" => a.rom = Some(next(&mut it, "--rom")?),
            "--minutes" => a.minutes = next(&mut it, "--minutes")?.parse()?,
            "--batches" => a.batches = Some(next(&mut it, "--batches")?.parse()?),
            "--threads" => a.threads = next(&mut it, "--threads")?.parse::<usize>()?.max(1),
            "--rng-seed" => a.rng_seed = next(&mut it, "--rng-seed")?.parse()?,
            "--seed" => a.seed = Some(next(&mut it, "--seed")?),
            "--load-route" => a.load_route = Some(next(&mut it, "--load-route")?),
            "--load-archive" => a.load_archive = Some(next(&mut it, "--load-archive")?),
            "--save-archive" => a.save_archive = Some(next(&mut it, "--save-archive")?),
            "--export" => a.export = Some(next(&mut it, "--export")?),
            s if s.starts_with('-') => bail!("unknown flag: {s}"),
            pos if a.atlas.is_empty() => a.atlas = pos.to_string(),
            pos => bail!("unexpected positional arg: {pos}"),
        }
    }
    if a.atlas.is_empty() {
        bail!("missing <atlas.json> (pass --help for usage)");
    }
    Ok(a)
}

fn main() -> Result<()> {
    let args = parse_args()?;
    let rom_bytes = venturi::run::rom_at(args.rom.as_deref())?;
    let game_gen = Arc::new(obrrt_core::version::generator_from_bytes(rom_bytes)?);
    let schema = fs::read_to_string(&args.atlas).with_context(|| format!("reading {}", args.atlas))?;
    let schema = venturi::rng_lut::expand_atlas(&schema, Path::new(&args.atlas).parent().unwrap_or(Path::new(".")))?;
    let tree = Arc::new(Tree::load(&schema)?);
    let pink = Variant::named("pink").expect("pink noise variant");

    let mut archive = MiniArchive::new(&tree);
    let mut bandit = MiniBandit::default();
    let mut rng = SmallRng::seed_from_u64(args.rng_seed);

    // Seed archive from `--load-archive`, `--load-route`, `--seed`, or `skip_menu_pads()`.
    if let Some(ref dir) = args.load_archive {
        let n = load_archive(Path::new(dir), &game_gen, &tree, &mut archive)?;
        eprintln!("[mini_neon] loaded {n} cells from {dir}");
    }
    if let Some(ref route) = args.load_route {
        let mut g = game_gen.create_game()?;
        replay_into_archive(&mut g, &tree, &mut archive, &read_m64_pads(route)?, true)?;
        eprintln!("[mini_neon] loaded route {route} -> {} cells, {} lanes", archive.cells.len(), archive.lanes.len());
    }
    if archive.cells.is_empty() {
        let pads = match &args.seed {
            Some(p) => read_m64_pads(p)?,
            None => skip_menu_pads(),
        };
        let mut g = game_gen.create_game()?;
        replay_into_archive(&mut g, &tree, &mut archive, &pads, false)?;
    }

    let pool = rayon::ThreadPoolBuilder::new().num_threads(args.threads).build()?;
    let mut single_game = (args.threads == 1).then(|| game_gen.create_game()).transpose()?;
    thread_local! {
        static TL_GAME: RefCell<Option<SM64Game>> = const { RefCell::new(None) };
    }

    let start = Instant::now();
    let deadline = Duration::from_secs_f64((args.minutes * 60.0).max(0.0));
    let mut last_log = Instant::now();
    let mut total_frames = 0u64;
    let mut batch_num = 0usize;
    let batch_size = args.threads.max(1);

    loop {
        if let Some(max_b) = args.batches {
            if batch_num >= max_b {
                break;
            }
        } else if start.elapsed() >= deadline {
            break;
        }
        let mut jobs = Vec::with_capacity(batch_size);
        let mut in_batch = Vec::with_capacity(batch_size);
        for _ in 0..batch_size {
            if let Some(j) = plan_job(&mut archive, &bandit, &mut rng, &in_batch) {
                in_batch.push(j.src);
                jobs.push(j);
            }
        }
        if jobs.is_empty() {
            break;
        }
        let results: Vec<JobResult> = if args.threads == 1 {
            let g = single_game.as_mut().unwrap();
            jobs.into_iter().map(|j| run_job(g, &tree, pink, j)).collect::<Result<Vec<_>>>()?
        } else {
            let gg = Arc::clone(&game_gen);
            let tr = Arc::clone(&tree);
            pool.install(|| {
                jobs.into_par_iter()
                    .map(|j| {
                        TL_GAME.with(|cell| {
                            let mut opt = cell.borrow_mut();
                            if opt.is_none() {
                                *opt = Some(gg.create_game()?);
                            }
                            run_job(opt.as_mut().unwrap(), &tr, pink, j)
                        })
                    })
                    .collect::<Result<Vec<_>>>()
            })?
        };
        for r in results {
            total_frames += r.sim_frames;
            merge_result(&mut archive, &mut bandit, r);
        }
        batch_num += 1;
        if last_log.elapsed() >= Duration::from_secs(3) {
            let secs = start.elapsed().as_secs_f64().max(1e-3);
            let best = archive.best_cell.map(|i| {
                let c = &archive.cells[i];
                format!("{}k/{}*@{}f", c.keys, c.stars, c.frames)
            }).unwrap_or_else(|| "-".into());
            eprintln!(
                "[mini_neon] {:4.1}s b={} fps={:.0} cells={} lanes={} best={} {} | {}",
                secs, batch_num, total_frames as f64 / secs, archive.cells.len(), archive.lanes.len(),
                best, archive.thompson_stats(), bandit.top_summary(4)
            );
            last_log = Instant::now();
        }
    }

    let secs = start.elapsed().as_secs_f64().max(1e-3);
    let best_str = archive.best_cell.map(|i| {
        let c = &archive.cells[i];
        format!("{}k/{}*@{}f(L{}A{})", c.keys, c.stars, c.frames, c.zone.0, c.zone.1)
    }).unwrap_or_else(|| "-".into());
    println!(
        "DONE mini_neon {:4.2}s batches={} frames={} fps={:.0} cells={} lanes={} best={} | {} | {}",
        secs, batch_num, total_frames, total_frames as f64 / secs, archive.cells.len(), archive.lanes.len(),
        best_str, archive.thompson_stats(), bandit.top_summary(5)
    );
    if let Some(ref dir) = args.save_archive {
        save_archive(Path::new(dir), &archive)?;
    }
    if let Some(ref out) = args.export && let Some(bi) = archive.best_cell {
        write_m64_pads(out, &archive.cells[bi].pads)?;
    }
    Ok(())
}
