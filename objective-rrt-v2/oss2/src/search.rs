//! The search loop. Each iteration picks one cell per worker thread (Thompson
//! sampling, by stage group), expands each (pellets: inputs made by `inputs`;
//! GA: `ga::expand`), plays them in parallel from the cells' states, and
//! merges every state that reaches a key first or faster, in batch order (so a
//! seed and a thread count give one run).
//!
//! With `OSS_GA=<p>` a batch is a GA batch with probability p (or, with
//! `OSS_GA_BY=frames`, while the GA's share of frames is below p): every
//! expansion in it is a GA attempt (a busy cell still gets a press-through
//! pellet). Batches aren't mixed because a GA expansion plays ~200x the frames
//! of a pellet, and a batch waits for its slowest job.

use std::collections::{BTreeMap, HashSet};
use std::sync::{Arc, mpsc};
use std::time::Instant;

use anyhow::Result;
use obrrt_core::{St, check_layout, read_state};
use rand::prelude::*;
use rand::rngs::SmallRng;
use rayon::prelude::*;
use serde_json::{Value, json};
use sm64_ai::util::skip_menu_pads;
use sm64_binds::{GamePad, SM64Game, SM64GameGenerator, SaveState};

use crate::archive::{Archive, Found, Merged, Rollout};
use crate::config::Config;
use crate::ga::{GaOut, GaStats, KindStats};
use crate::inputs::{Operator, plan};
use crate::objective::Tree;

pub fn zone(st: &St) -> u32 {
    st.level as u32 * 256 + st.area as u32
}

/// One thread's games: `game` for pellets, `ga` (base / cur / tmp) for GA
/// attempts and for replaying their results.
pub(crate) struct Worker {
    pub(crate) game: SM64Game,
    pub(crate) ga: obrrt_search::ga::Worker,
}

/// Exact SM64 Mario death & death-exit actions (sm64-port/include/sm64.h).
pub(crate) fn is_death_action(act: u32) -> bool {
    matches!(
        act,
        0x0002_0467 // ACT_DEATH_EXIT_LAND
            | 0x3000_32C4 // ACT_DROWNING
            | 0x3000_32C7 // ACT_WATER_DEATH
            | 0x0002_1311 // ACT_STANDING_DEATH
            | 0x0002_1312 // ACT_QUICKSAND_DEATH
            | 0x0002_1313 // ACT_ELECTROCUTION
            | 0x0002_1314 // ACT_SUFFOCATION
            | 0x0002_1315 // ACT_DEATH_ON_STOMACH
            | 0x0002_1316 // ACT_DEATH_ON_BACK
            | 0x0002_1317 // ACT_EATEN_BY_BUBBA
            | 0x0000_1928 // ACT_DEATH_EXIT
            | 0x0000_1929 // ACT_UNUSED_DEATH_EXIT
            | 0x0000_192A // ACT_FALLING_DEATH_EXIT
            | 0x0000_192C // ACT_SPECIAL_DEATH_EXIT
    )
}

/// Plays `inputs` on `game`, which holds cell `src`'s state, keeping each
/// key's first state that is new or faster. Always stops immediately if Mario
/// dies, loses a life, or enters a death-exit action. With `stay`, also stops
/// when Mario leaves the zone he started in. With `every` false only the last
/// state is keyed (the frames before are just played).
#[allow(clippy::too_many_arguments)]
pub(crate) fn play_on(game: &mut SM64Game, archive: &Archive, tree: &Tree, cfg: &Config, src: usize, inputs: Vec<GamePad>, stay: bool, every: bool) -> Result<Rollout> {
    let cell = &archive.cells[src];
    let node = cell.node as usize;
    let start_zone = archive.nodes[node].zone;
    play_on_loaded(game, archive, tree, cfg, src, node, cell.frames, cell.p(), cell.busy, start_zone, inputs, stay, every, true)
}

/// Same as [`play_on`], taking explicit source metadata so async merges can
/// replay directly from a worker's captured `SaveState`. Without `deaths` it
/// doesn't stop when Mario dies (as when playing from power-on, where he isn't
/// alive yet).
#[allow(clippy::too_many_arguments)]
pub(crate) fn play_on_loaded(
    game: &mut SM64Game,
    archive: &Archive,
    tree: &Tree,
    cfg: &Config,
    src: usize,
    node: usize,
    cell_frames: u32,
    cell_p: f32,
    cell_busy: bool,
    start_zone: u32,
    mut inputs: Vec<GamePad>,
    stay: bool,
    every: bool,
    deaths: bool,
) -> Result<Rollout> {
    let start_st = read_state(game, cell_frames, false);
    let start_alive = deaths && start_st.level != 1 && start_st.alive() && !is_death_action(start_st.action);
    let start_lives = start_st.lives;
    let mut entry_frames = archive.entry_frames(node);
    let (mut found, mut seen, mut prev, mut entered) = (Vec::new(), HashSet::new(), start_zone, false);
    // Frames a state found now would need replayed from its saved ancestor.
    let (mut replay, mut chained) = (archive.nodes[node].replay, 0);
    let n = inputs.len();
    for t in 0..n {
        let next_frames = cell_frames + t as u32 + 1;
        if next_frames >= archive.trial_cap {
            inputs.truncate(t);
            break;
        }
        game.step_game(inputs[t])?;
        if !every && !stay && t + 1 < n {
            continue;
        }
        let frames = next_frames;
        let st = read_state(game, frames, tree.objects);
        let z = zone(&st);
        let died = start_alive && (!st.alive() || st.lives < start_lives || is_death_action(st.action));
        if died || (stay && z != start_zone) {
            inputs.truncate(t);
            break;
        }
        // Without `every` the zone changes in between aren't seen: compare
        // with the start.
        if z != prev {
            entered = true;
            entry_frames = frames;
            prev = z;
        }
        let key = tree.key(&st);
        let st_busy = tree.busy(&st);
        let group = tree.group(&st);
        let st_wedges = st.wedges().clamp(0, 8) as u8;
        let st_lava = st.action == obrrt_core::ACT_LAVA_BOOST;
        let st_damaged = crate::archive::is_damaged_tier(st_busy, st_wedges, st_lava);
        let time_ok = archive.admits_time(group, frames, entry_frames);
        if !time_ok {
            // Stop extending once controllable Mario exceeds this Stage's time
            // barrier; in-flight busy transitions (star dances, door animations,
            // warps) are allowed to finish into the next Stage while skipping
            // over-budget states in the old Stage.
            if !st_busy && st.controllable() {
                inputs.truncate(t);
                break;
            }
        } else if archive.wanted_tier(&key, frames, st_damaged)
            && archive.admits(&st)
            && seen.insert((key.clone(), st_damaged))
        {
            replay += (t + 1 - chained) as u32;
            chained = t + 1;
            let save = (replay > cfg.replay_max).then(|| archive.pack(&game.save_state(), z));
            if save.is_some() {
                replay = 0;
            }
            let pos = st.pos.map(|v| v.clamp(i16::MIN as f32, i16::MAX as f32) as i16);
            found.push(Found {
                key,
                t,
                save,
                group,
                busy: st_busy,
                zone: z,
                entered,
                pos,
                wedges: st_wedges,
                lava_boost: st_lava,
            });
            entered = false;
        }
        // A PressThrough rollout starting from a `busy` state (cutscene, dialog,
        // menu, painting fade-in) should stop as soon as Mario regains control —
        // never keep blindly mashing A in place for 200+ frames after spawn!
        if cell_busy && !st_busy {
            inputs.truncate(t + 1);
            break;
        }
    }
    Ok(Rollout { src, node, frames: cell_frames, p: cell_p, inputs, found })
}

impl Worker {
    /// Plays `inputs` from cell `src`'s state (see [`play_on`]).
    pub(crate) fn play(&mut self, archive: &Archive, tree: &Tree, cfg: &Config, src: usize, inputs: Vec<GamePad>, stay: bool) -> Result<Rollout> {
        archive.restore(&mut self.game, archive.cells[src].node as usize)?;
        play_on(&mut self.game, archive, tree, cfg, src, inputs, stay, true)
    }
}

/// Rollouts (expansions) and successes (added or improved another cell) per
/// operator; cells added and improved (replaced by a faster state).
#[derive(Default, Clone, Copy)]
pub struct OpStats {
    pub rollouts: u64,
    pub succ: u64,
    pub added: u64,
    pub improved: u64,
    /// Frames emulated by this operator's expansions.
    pub frames: u64,
}

enum Job {
    Pellet { src: usize, op: Operator, inputs: Vec<GamePad> },
    Ga { src: usize, rng: SmallRng },
}

enum Done {
    Pellet(Operator, Rollout),
    Ga(GaOut),
}

enum AsyncJob {
    Route {
        src: usize,
        node: usize,
        frames: u32,
        p: f32,
        busy: bool,
        start_zone: u32,
        save: SaveState,
        plan: crate::speed::RoutePlan,
        rng: SmallRng,
    },
    Directive {
        plan: crate::ga::DirectivePlan,
        rng: SmallRng,
    },
}

struct AsyncDone {
    wid: usize,
    src: usize,
    node: usize,
    frames: u32,
    p: f32,
    busy: bool,
    start_zone: u32,
    save: SaveState,
    runs: Vec<(Vec<GamePad>, bool)>,
    kind: Option<&'static str>,
    met: bool,
    eligible: usize,
    sim_frames: u64,
}

pub struct Search {
    pub tree: Arc<Tree>,
    pub archive: Archive,
    pub cfg: Config,
    workers: Vec<Worker>,
    coord_game: SM64Game,
    rng: SmallRng,
    /// Frames played in expansions (pellets' inputs; GA attempts' every
    /// simulated frame and the replays of what they harvest).
    pub frames: u64,
    /// Expansions made (one cell each).
    pub rollouts: u64,
    pub operators: [OpStats; 4],
    /// Expansions and successes by predicted p, in deciles.
    pub calib: [(f32, f32); 10],
    pub ga: GaStats,
    /// Per objective kind, for `OSS_GA_LEARN` and the stats.
    pub kinds: BTreeMap<&'static str, KindStats>,
    /// Speed mode's piped route and state (`Search::pipe`).
    pub speed: Option<crate::speed::Speed>,
    started: Instant,
}

impl Search {
    /// A search whose only cell is power-on; give it a start with
    /// [`Search::seed`] (e.g. `skip_menu_pads()`).
    pub fn new(game_gen: &SM64GameGenerator, tree: Tree, cfg: Config, seed: u64) -> Result<Search> {
        let mut game = game_gen.create_game()?;
        let st = read_state(&game, 0, tree.objects);
        let power_on = game.save_state();
        for pad in skip_menu_pads() {
            game.step_game(pad)?;
        }
        check_layout(&game)?;
        let milestone_masks: Vec<u32> = tree
            .insts
            .iter()
            .map(|inst| {
                let mut mask = 0u32;
                for (fi, &fname) in inst.obj.fields().iter().enumerate() {
                    if fi >= 32 {
                        break;
                    }
                    let spatial_or_cont = matches!(
                        fname,
                        "pos"
                            | "dist"
                            | "boss_pos"
                            | "npc_pos"
                            | "epos"
                            | "yaw"
                            | "boss_yaw"
                            | "eyaw"
                            | "spin"
                            | "hspeed"
                            | "vspeed"
                            | "dy"
                            | "approach"
                            | "orbit"
                            | "action"
                            | "boss_action"
                            | "npc_action"
                            | "eaction"
                            | "maction"
                            | "vy_dir"
                            | "yaw_q"
                            | "mario_goal"
                            | "lead"
                            | "remaining"
                            | "body_site"
                            | "mario_site"
                            | "near"
                            | "next"
                            | "key_y"
                            | "speed"
                            | "body_action"
                            | "busy"
                            | "behind"
                    ) || (inst.kind != "Side" && fname == "side")
                        || (inst.kind == "Stage" && matches!(fname, "health" | "coins"));
                    if !spatial_or_cont {
                        mask |= 1u32 << fi;
                    }
                }
                mask
            })
            .collect();
        let star_collect_ids: Vec<bool> = tree.insts.iter().map(|inst| inst.kind == "StarCollect").collect();
        let boss_ids: Vec<bool> = tree.insts.iter().map(|inst| inst.kind == "Boss").collect();
        let switch_ids: Vec<bool> = tree.insts.iter().map(|inst| inst.kind == "PurpleSwitchPress").collect();
        let stage_ids: Vec<bool> = tree.insts.iter().map(|inst| inst.kind == "Stage").collect();
        let lens_ids: Vec<bool> = tree.insts.iter().map(|inst| inst.kind == "Lens").collect();
        let held_fields: Vec<Option<u8>> = tree
            .insts
            .iter()
            .map(|inst| {
                inst.obj
                    .fields()
                    .iter()
                    .position(|&f| matches!(f, "held" | "carrying"))
                    .map(|p| p as u8)
            })
            .collect();
        let stage_bonuses: Vec<Option<i32>> = (0..tree.insts.len()).map(|i| tree.group_stage_bonus(i)).collect();
        let stage_max_frames: Vec<Option<u32>> = (0..tree.insts.len()).map(|i| tree.group_max_frames(i)).collect();
        let stage_max_zone_frames: Vec<Option<u32>> = (0..tree.insts.len()).map(|i| tree.group_max_zone_frames(i)).collect();
        let mut archive = Archive::new(&power_on, &game.save_state(), tree.key(&st), zone(&st))
            .with_groups(tree.rank(), cfg.grouped)
            .with_milestone_masks(milestone_masks, star_collect_ids, boss_ids, switch_ids, stage_ids, lens_ids, held_fields, stage_bonuses)
            .with_stage_barriers(stage_max_frames, stage_max_zone_frames);
        archive.trial_from = cfg.trial_from;
        archive.trial_goal = cfg.trial_goal;
        let workers = (0..rayon::current_num_threads())
            .map(|_| Ok(Worker { game: game_gen.create_game()?, ga: obrrt_search::ga::Worker::new(game_gen)? }))
            .collect::<Result<_>>()?;
        let coord_game = game_gen.create_game()?;
        Ok(Search {
            tree: Arc::new(tree),
            archive,
            cfg,
            workers,
            coord_game,
            rng: SmallRng::seed_from_u64(seed),
            frames: 0,
            rollouts: 0,
            operators: Default::default(),
            calib: [(0.0, 0.0); 10],
            ga: Default::default(),
            kinds: BTreeMap::new(),
            speed: None,
            started: Instant::now(),
        })
    }

    /// Plays `inputs` from cell `src` and merges what they reach, as an
    /// expansion of `src`. Returns the cells added or improved.
    /// Uses `coord_game` so it is safe to call from `on_step` during `run_async`.
    pub fn play_from(&mut self, src: usize, inputs: Vec<GamePad>, stay: bool) -> Result<usize> {
        let node = self.archive.cells[src].node as usize;
        self.archive.restore(&mut self.coord_game, node)?;
        let r = play_on(&mut self.coord_game, &self.archive, &self.tree, &self.cfg, src, inputs, stay, true)?;
        let m = self.archive.merge(r);
        self.drain_log();
        self.archive.free_pending();
        Ok(m.changed)
    }

    /// Plays `inputs` from power-on without enforcing per-Stage time barriers,
    /// then restores `archive.enforce_stage_barriers`. Used by explicit route
    /// loaders (`seed`, `pipe`, `pipe_m64`) so seeding a slower baseline `.m64`
    /// or piped route is never accidentally blocked by tight Stage barriers.
    fn play_seed_unbounded(&mut self, inputs: Vec<GamePad>) -> Result<usize> {
        let prev = std::mem::replace(&mut self.archive.enforce_stage_barriers, false);
        let res = self.play_from(0, inputs, false);
        self.archive.enforce_stage_barriers = prev;
        res
    }

    /// Plays `inputs` from power-on (e.g. a replay from `load_m64`) and keeps
    /// every new or faster cell on the way. Bypasses per-Stage time barriers
    /// while seeding so explicit user-provided routes are never blocked.
    pub fn seed(&mut self, inputs: Vec<GamePad>) -> Result<usize> {
        self.play_seed_unbounded(inputs)
    }

    /// Plays `inputs` from cell `src` as [`Search::seed`] plays them once it
    /// has reached `src`'s state: it doesn't stop when Mario dies or regains
    /// control (power-on is neither alive nor busy). If `src`'s path is a
    /// prefix of a replay, `seed_from(src, rest)` keeps the same new or faster
    /// cells as `seed(replay)` (those on the prefix are already in the archive),
    /// at the same absolute frames, without playing the prefix again (the
    /// `oss2-p2p` crate's ingest). The merge credits `src`. Returns the cells
    /// added or improved and the frames played after `src`.
    pub fn seed_from(&mut self, src: usize, inputs: Vec<GamePad>) -> Result<(usize, usize)> {
        let cell = &self.archive.cells[src];
        let (node, frames, p) = (cell.node as usize, cell.frames, cell.p());
        let zone = self.archive.nodes[node].zone;
        self.archive.restore(&mut self.coord_game, node)?;
        let r = play_on_loaded(&mut self.coord_game, &self.archive, &self.tree, &self.cfg, src, node, frames, p, false, zone, inputs, false, true, false)?;
        let played = r.inputs.len();
        let m = self.archive.merge(r);
        self.drain_log();
        self.archive.free_pending();
        Ok((m.changed, played))
    }

    /// Loads ALL fastest bucket solutions from a saved run directory
    /// (`tree.bin` + `cells.jsonl`) via pruned-tree DFS replay, keeping every
    /// strictly new or faster state in the current Atlas (`first-or-faster` DP).
    /// Returns `(added, improved, frames_replayed)`.
    pub fn load_run_dir(&mut self, dir: &str) -> Result<(usize, usize, u64)> {
        obrrt_core::version::check_dir(dir)?;
        let t0 = Instant::now();
        let bin = std::fs::read(format!("{dir}/tree.bin"))
            .map_err(|e| anyhow::anyhow!("reading {dir}/tree.bin: {e}"))?;
        anyhow::ensure!(bin.len() >= 4, "{dir}/tree.bin too short");
        let u32_at = |i: usize| u32::from_le_bytes(bin[i..i + 4].try_into().unwrap());
        let n_nodes = u32_at(0) as usize;
        let mut records: Vec<(i32, Vec<GamePad>)> = Vec::with_capacity(n_nodes);
        let mut off = 4usize;
        for _ in 0..n_nodes {
            let parent = u32_at(off) as i32;
            let len = u32_at(off + 4) as usize;
            let pads = bin[off + 8..off + 8 + 4 * len]
                .chunks_exact(4)
                .map(|c| GamePad::new(u16::from_be_bytes([c[0], c[1]]), c[2] as i8, c[3] as i8))
                .collect();
            records.push((parent, pads));
            off += 8 + 4 * len;
        }
        // Mark only nodes that hold an active fastest bucket in `cells.jsonl`
        // plus their ancestors back to root 0 (pruning superseded dead branches).
        let mut keep = vec![false; n_nodes];
        let cells_txt = std::fs::read_to_string(format!("{dir}/cells.jsonl"))
            .map_err(|e| anyhow::anyhow!("reading {dir}/cells.jsonl: {e}"))?;
        for line in cells_txt.lines() {
            if line.is_empty() {
                continue;
            }
            if let Ok(v) = serde_json::from_str::<serde_json::Value>(line)
                && let Some(nid) = v.get("node").and_then(|x| x.as_u64())
            {
                let mut cur = nid as usize;
                while cur < n_nodes && !keep[cur] {
                    keep[cur] = true;
                    let p = records[cur].0;
                    if p < 0 {
                        break;
                    }
                    cur = p as usize;
                }
            }
        }
        let mut kids: Vec<Vec<usize>> = vec![Vec::new(); n_nodes];
        for (id, &(p, _)) in records.iter().enumerate() {
            if keep[id] && p >= 0 && (p as usize) < n_nodes {
                kids[p as usize].push(id);
            }
        }

        // Explicit DFS over the pruned tree, stepping every kept edge ONCE!
        struct Frame {
            kids: Vec<usize>,
            next_k: usize,
            save: Option<sm64_binds::SaveState>,
            parent_node: usize,
            pending: Vec<GamePad>,
            frames: u32,
            zone: u32,
            entry_frames: u32,
            entered: bool,
        }

        self.archive.restore(&mut self.workers[0].game, 0)?;
        let start_zone = self.archive.nodes[0].zone;
        let mut added = 0usize;
        let mut improved = 0usize;
        let mut replayed = 0u64;

        let root_kids = std::mem::take(&mut kids[0]);
        let root_save = (root_kids.len() > 1).then(|| self.workers[0].game.save_state());
        let mut stack = vec![Frame {
            kids: root_kids,
            next_k: 0,
            save: root_save,
            parent_node: 0,
            pending: Vec::new(),
            frames: 0,
            zone: start_zone,
            entry_frames: 0,
            entered: false,
        }];

        while let Some(top) = stack.last_mut() {
            if top.next_k >= top.kids.len() {
                stack.pop();
                continue;
            }
            let child = top.kids[top.next_k];
            let need_restore = top.next_k > 0;
            top.next_k += 1;
            let mut cur_parent = top.parent_node;
            let mut cur_frames = top.frames;
            let mut cur_zone = top.zone;
            let mut cur_entry_frames = top.entry_frames;
            let mut cur_entered = top.entered;
            let mut cur_pending = top.pending.clone();
            if need_restore && let Some(ref sv) = top.save {
                self.workers[0].game.load_state(sv)?;
            }

            let edge = &records[child].1;
            for &pad in edge {
                self.workers[0].game.step_game(pad)?;
                replayed += 1;
                cur_frames += 1;
                cur_pending.push(pad);
                let st = read_state(&self.workers[0].game, cur_frames, self.tree.objects);
                let z = zone(&st);
                if z != cur_zone {
                    cur_entered = true;
                    cur_entry_frames = cur_frames;
                    cur_zone = z;
                }
                let key = self.tree.key(&st);
                let group = self.tree.group(&st);
                let st_busy = self.tree.busy(&st);
                let st_wedges = st.wedges().clamp(0, 8) as u8;
                let st_lava = st.action == obrrt_core::ACT_LAVA_BOOST;
                let st_damaged = crate::archive::is_damaged_tier(st_busy, st_wedges, st_lava);
                if self.archive.wanted_tier(&key, cur_frames, st_damaged)
                    && self.archive.admits(&st)
                    && self.archive.admits_time(group, cur_frames, cur_entry_frames)
                {
                    let parent_replay = self.archive.nodes[cur_parent].replay;
                    let save = (parent_replay + cur_pending.len() as u32 > self.cfg.replay_max)
                        .then(|| self.archive.pack(&self.workers[0].game.save_state(), z));
                    let pos = st.pos.map(|v| v.clamp(i16::MIN as f32, i16::MAX as f32) as i16);
                    let f = Found {
                        key,
                        t: cur_pending.len().saturating_sub(1),
                        save,
                        group,
                        busy: st_busy,
                        zone: z,
                        entered: cur_entered,
                        pos,
                        wedges: st_wedges,
                        lava_boost: st_lava,
                    };
                    if let Some((cid, is_new)) = self.archive.insert(f, cur_frames, cur_parent, &cur_pending, 0, cur_entered) {
                        cur_parent = self.archive.cells[cid].node as usize;
                        cur_pending.clear();
                        cur_entered = false;
                        if is_new {
                            added += 1;
                        } else {
                            improved += 1;
                        }
                    }
                }
            }
            let ckids = std::mem::take(&mut kids[child]);
            if !ckids.is_empty() {
                let csave = (ckids.len() > 1).then(|| self.workers[0].game.save_state());
                stack.push(Frame {
                    kids: ckids,
                    next_k: 0,
                    save: csave,
                    parent_node: cur_parent,
                    pending: cur_pending,
                    frames: cur_frames,
                    zone: cur_zone,
                    entry_frames: cur_entry_frames,
                    entered: cur_entered,
                });
            }
        }
        self.drain_log();
        self.archive.free_pending();
        let dt = t0.elapsed().as_secs_f64();
        println!("load-run: {dir}: finished in {dt:.1}s ({} kept nodes)", keep.iter().filter(|&&b| b).count());
        Ok((added, improved, replayed))
    }

    /// Speed mode: pipes in the route `inputs` (from power-on to node `node`
    /// of obrrt run `source`, expected to end at `frame` with `stars`):
    /// replays it, checks it, merges its every state from the power-on cell
    /// and records its milestones; then sets up the corridor and the
    /// replacement log. See `speed`.
    pub fn pipe(&mut self, source: &str, node: u32, inputs: Vec<GamePad>, frame: u32, stars: i16) -> Result<()> {
        use crate::speed::{Corridor, Route, Speed};
        anyhow::ensure!(self.tree.insts[0].kind == "Root", "speed mode needs a schema whose objective 0 is a Root (it keys level, keys and stars)");
        anyhow::ensure!(inputs.len() as u32 == frame, "{source} node {node}: {} inputs but nodes.csv says frame {frame}", inputs.len());
        let game = &mut self.workers[0].game;
        self.archive.restore(game, 0)?;
        let mut sts = Vec::with_capacity(inputs.len());
        for (t, &pad) in inputs.iter().enumerate() {
            game.step_game(pad)?;
            sts.push(read_state(game, t as u32 + 1, self.tree.objects));
        }
        let end = sts.last().map_or(0, |s| s.stars);
        anyhow::ensure!(end == stars, "{source} node {node}: the replay ends with {end} stars, nodes.csv says {stars} (another ROM or boot?)");
        let route = Route::new(source.to_string(), node, inputs.clone(), &sts, &self.tree);
        drop(sts);
        if self.cfg.speed.prop > 0.0 {
            self.archive.keep_kids();
        }
        let n = self.play_seed_unbounded(inputs)?;
        self.archive.log.clear();
        self.archive.track = true;
        if let Some(w) = self.cfg.speed.corridor {
            self.archive.corridor = Some(Corridor::new(w, &route.pts));
        }
        println!(
            "pipe: {source} node {node}: {} frames, {stars} stars, {n} cells; control from frame {}; milestones: {}",
            route.inputs.len(),
            route.pts[route.start].frame,
            route.milestones.iter().map(|m| format!("{} @{}", m.name, m.frame)).collect::<Vec<_>>().join(", ")
        );
        self.speed = Some(Speed::new(route));
        Ok(())
    }

    /// Speedup mode from ANY `.m64` file: replays `inputs` from power-on straight
    /// into the shared `Atlas` buckets, builds `Route` + milestones + corridor +
    /// cascading propagation, so ANY run can be sped up in one command!
    pub fn pipe_m64(&mut self, source: &str, inputs: Vec<GamePad>) -> Result<()> {
        use crate::speed::{Corridor, Route, Speed};
        anyhow::ensure!(self.tree.insts[0].kind == "Root", "speedup mode needs an Atlas whose facet 0 is a Root");
        anyhow::ensure!(!inputs.is_empty(), "{source}: empty .m64");
        let game = &mut self.workers[0].game;
        self.archive.restore(game, 0)?;
        let mut sts = Vec::with_capacity(inputs.len());
        for (t, &pad) in inputs.iter().enumerate() {
            game.step_game(pad)?;
            sts.push(read_state(game, t as u32 + 1, self.tree.objects));
        }
        let end_stars = sts.last().map_or(0, |s| s.stars);
        let end_keys = sts.last().map_or(0, |s| s.keys);
        let route = Route::new(source.to_string(), 0, inputs.clone(), &sts, &self.tree);
        drop(sts);
        let hotstart = self.archive.cells.len() > 1;
        let pre_cells = self.archive.cells.len();
        let rep_before = self.archive.replaced;
        if self.cfg.speed.prop > 0.0 {
            self.archive.keep_kids();
        }
        if let Some(w) = self.cfg.speed.corridor {
            self.archive.corridor = Some(Corridor::new(w, &route.pts));
        }
        println!(
            "load-m64 (speedup{}): {source}: {} frames, {end_stars} stars, {end_keys} keys; control from frame {}; milestones: {}",
            if hotstart { format!(" hotstart from {pre_cells} buckets") } else { String::new() },
            route.inputs.len(),
            route.pts[route.start].frame,
            route.milestones.iter().map(|m| format!("{} @{}", m.name, m.frame)).collect::<Vec<_>>().join(", ")
        );
        self.speed = Some(Speed::new(route));
        if hotstart {
            // Track every bucket replacement as the target .m64 overlays our
            // pre-loaded tree so `play_from -> drain_log` immediately queues
            // downstream child grafts and zone-entry suffix cascades!
            self.archive.log.clear();
            self.archive.track = true;
            let n = self.play_seed_unbounded(inputs)?;
            let improved = self.archive.replaced.saturating_sub(rep_before);
            // Also scan pre-loaded cells in case our tree ALREADY beat any
            // zone-entry arrival of the target .m64.
            if self.cfg.speed.prop > 0.0
                && let Some(sp) = self.speed.as_mut()
            {
                for cid in 0..self.archive.cells.len() {
                    sp.check_zone_entry(&self.archive, cid as u32, 0);
                }
            }
            let (q, seen) = self.speed.as_ref().map_or((0, 0), |sp| sp.queue_len());
            println!(
                "  hotstart overlay: {n} touched (^{improved} replaced pre-loaded buckets) | total={} buckets | prop queue={q} seen={seen}",
                self.archive.cells.len()
            );
        } else {
            let n = self.play_seed_unbounded(inputs)?;
            self.archive.log.clear();
            self.archive.track = true;
            println!("  loaded {n} Atlas buckets");
        }
        Ok(())
    }

    /// Resets the archive & route onto `full_pads` (with optional `seed_pads`
    /// to carry an un-cascaded intermediate lead across a Boss/RNG gate) and
    /// sets the active speedup focus window `[from_frame .. to_frame]`, without
    /// reallocating any emulator instances!
    pub fn reset_for_speedup(
        &mut self,
        source: &str,
        full_pads: Vec<GamePad>,
        seed_pads: Option<Vec<GamePad>>,
        from_frame: u32,
        to_frame: u32,
    ) -> Result<()> {
        self.archive.restore(&mut self.coord_game, 0)?;
        let st0 = read_state(&self.coord_game, 0, self.tree.objects);
        let power_on = self.coord_game.save_state();
        for pad in skip_menu_pads() {
            self.coord_game.step_game(pad)?;
        }
        let ref_save = self.coord_game.save_state();
        self.archive = self.archive.fresh_like(&power_on, &ref_save, self.tree.key(&st0), zone(&st0));
        self.speed = None;
        self.cfg.speed.from_frame = from_frame;
        self.cfg.speed.to_frame = to_frame;
        self.pipe_m64(source, full_pads)?;
        if let Some(spads) = seed_pads {
            let before = self.archive.cells.len();
            let rep_before = self.archive.replaced;
            let nf = spads.len();
            let _ = self.seed(spads)?;
            println!(
                "auto-bridge seed: +{added} added, ^{imp} improved ({nf} frames)",
                added = self.archive.cells.len().saturating_sub(before),
                imp = self.archive.replaced.saturating_sub(rep_before),
            );
        }
        Ok(())
    }

    /// The base cell of the next expansion.
    fn select(&mut self) -> usize {
        match &self.speed {
            Some(sp) if self.cfg.speed.select_route => {
                sp.select(&self.archive, &mut self.rng, self.cfg.speed.from_frame, self.cfg.speed.to_frame)
            }
            _ if self.archive.trial_from > 0 || self.archive.trial_goal.is_some() => {
                self.archive.select_trial(&mut self.rng, self.cfg.candidates, self.cfg.frontier_bias)
            }
            _ => self.archive.select_with_frontier(&mut self.rng, self.cfg.candidates, self.cfg.frontier_bias),
        }
    }

    /// Speed mode: takes the replacements (and additions, with `old == u32::MAX`)
    /// logged since the last call; checks for faster `ZoneEntry` arrivals to
    /// trigger full suffix cascades, notes replaced cells as recent, and queues
    /// single-node child grafts.
    fn drain_log(&mut self) {
        self.drain_log_from(0);
    }

    fn drain_log_from(&mut self, min_eid: usize) {
        let Some(sp) = self.speed.as_mut() else { return };
        let prop = self.cfg.speed.prop > 0.0;
        for (cell, old) in std::mem::take(&mut self.archive.log) {
            if prop {
                sp.check_zone_entry(&self.archive, cell, min_eid);
                if self.archive.cells[cell as usize].busy {
                    sp.push_busy(cell);
                }
            }
            if old != u32::MAX {
                sp.note(cell);
                if prop {
                    for &c in self.archive.kids(old as usize) {
                        sp.push(cell, c);
                    }
                }
            }
        }
    }

    /// Replays a route suffix from `cell` (with optional `wait` idle frames
    /// to align moving-platform / timer parity AND closed-loop camera-yaw
    /// stick rotation!), stopping early if Mario dies or drifts outside the
    /// route track for 45 consecutive controllable frames.
    fn play_suffix(&mut self, src: usize, e_idx: usize, suffix: &[GamePad], wait: usize) -> Result<Rollout> {
        let cell = &self.archive.cells[src];
        let node = cell.node as usize;
        let start_zone = self.archive.nodes[node].zone;
        let game = &mut self.coord_game;
        self.archive.restore(game, node)?;
        let start_st = read_state(game, cell.frames, false);
        let start_alive = start_st.level != 1 && start_st.alive() && !is_death_action(start_st.action);
        let start_lives = start_st.lives;
        let mut cam = start_st.cam_yaw;
        let mut entry_frames = self.archive.entry_frames(node);
        let mut inputs = Vec::with_capacity(wait + suffix.len());
        let (mut found, mut seen, mut prev, mut entered) = (Vec::new(), HashSet::new(), start_zone, false);
        let (mut replay, mut chained) = (self.archive.nodes[node].replay, 0);
        let mut off_streak = 0usize;
        let n = wait + suffix.len();
        for t in 0..n {
            let pad = if t < wait {
                GamePad::new(0, 0, 0)
            } else {
                let si = t - wait;
                let r_idx = e_idx + si;
                let raw = suffix[si];
                if let Some(sp) = self.speed.as_ref()
                    && r_idx < sp.route.pts.len()
                {
                    crate::speed::turned(raw, sp.route.pts[r_idx].cam_yaw as i32 - cam as i32)
                } else {
                    raw
                }
            };
            inputs.push(pad);
            game.step_game(pad)?;
            let frames = cell.frames + t as u32 + 1;
            let st = read_state(game, frames, self.tree.objects);
            cam = st.cam_yaw;
            let z = zone(&st);
            let died = start_alive && (!st.alive() || st.lives < start_lives || is_death_action(st.action));
            if died {
                inputs.truncate(t);
                break;
            }
            let admitted = self.archive.admits(&st);
            let on_track = if self.archive.corridor.is_some() {
                admitted
            } else if let Some(sp) = self.speed.as_ref() {
                sp.route.has_place(z, st.stars, st.keys) || sp.route.index_of(&self.tree.key(&st)).is_some()
            } else {
                true
            };
            if st.controllable() {
                if on_track {
                    off_streak = 0;
                } else {
                    off_streak += 1;
                    if off_streak >= 45 {
                        inputs.truncate(t);
                        break;
                    }
                }
            }
            if z != prev {
                entered = true;
                entry_frames = frames;
                prev = z;
            }
            let key = self.tree.key(&st);
            let group = self.tree.group(&st);
            let st_busy = self.tree.busy(&st);
            let st_wedges = st.wedges().clamp(0, 8) as u8;
            let st_lava = st.action == obrrt_core::ACT_LAVA_BOOST;
            let st_damaged = crate::archive::is_damaged_tier(st_busy, st_wedges, st_lava);
            if self.archive.wanted_tier(&key, frames, st_damaged)
                && admitted
                && self.archive.admits_time(group, frames, entry_frames)
                && seen.insert((key.clone(), st_damaged))
            {
                replay += (t + 1 - chained) as u32;
                chained = t + 1;
                let save = (replay > self.cfg.replay_max).then(|| self.archive.pack(&game.save_state(), z));
                if save.is_some() {
                    replay = 0;
                }
                let pos = st.pos.map(|v| v.clamp(i16::MIN as f32, i16::MAX as f32) as i16);
                found.push(Found {
                    key,
                    t,
                    save,
                    group,
                    busy: st_busy,
                    zone: z,
                    entered,
                    pos,
                    wedges: st_wedges,
                    lava_boost: st_lava,
                });
                entered = false;
            }
        }
        Ok(Rollout { src, node, frames: cell.frames, p: cell.p(), inputs, found })
    }

    /// `OSS_PROP`: first drains Zone-Boundary Suffix Cascades (instantly
    /// rippling faster level/star arrivals all the way downstream to Credits!),
    /// then replays single-node grafts while under propagation's frame share.
    fn propagate(&mut self) -> Result<()> {
        self.propagate_bounded(16, usize::MAX)
    }

    fn propagate_bounded(&mut self, mut zone_budget: usize, mut graft_budget: usize) -> Result<()> {
        let share = self.cfg.speed.prop;
        if share <= 0.0 {
            return Ok(());
        }
        // Phase 0: Immediate 1-shot `PressThrough` on newly added/faster `busy`
        // cells (star dances, key dances, save menus, Grand Star ending) so faster
        // star/key pickups ALWAYS finish their cutscene and trigger `ZoneEntry` cascades!
        let mut busy_budget = 16usize;
        while busy_budget > 0 {
            let Some(cell) = self.speed.as_mut().and_then(|sp| sp.pop_busy()) else { break };
            busy_budget -= 1;
            if !self.archive.cells[cell as usize].busy {
                continue;
            }
            let (op, inputs) = plan(&self.archive, &self.cfg, cell as usize, &mut self.rng);
            let node = self.archive.cells[cell as usize].node as usize;
            let cell_p = self.archive.cells[cell as usize].p();
            self.archive.restore(&mut self.coord_game, node)?;
            let r = play_on(&mut self.coord_game, &self.archive, &self.tree, &self.cfg, cell as usize, inputs, false, true)?;
            let n = r.inputs.len() as u64;
            let m = self.archive.merge(r);
            self.count(op, cell_p, &m, n);
            self.drain_log();
        }
        // Phase 1: Zone-Boundary Suffix Cascades (capped per step so search keeps moving).
        while zone_budget > 0 {
            let Some((cell, eid)) = self.speed.as_mut().and_then(|sp| sp.pop_zone()) else { break };
            zone_budget -= 1;
            let (e_idx, e_busy, suffix) = {
                let sp = self.speed.as_ref().unwrap();
                let e = &sp.route.zone_entries[eid];
                if e.idx + 1 >= sp.route.inputs.len() {
                    continue;
                }
                (e.idx, e.busy, sp.route.inputs[e.idx + 1..].to_vec())
            };
            let waits: &[usize] = if e_busy { &[0, 1] } else { &[0, 1, 2, 3, 6, 10] };
            for &wait in waits {
                let r = self.play_suffix(cell as usize, e_idx, &suffix, wait)?;
                let played = r.inputs.len();
                let n = played as u64;
                let m = self.archive.merge_part(r).unwrap_or_default();
                self.frames += n;
                let p = &mut self.speed.as_mut().unwrap().prop;
                p.tried += 1;
                p.frames += n;
                p.improved += m.improved as u64;
                p.added += m.added as u64;
                self.drain_log_from(eid + 1);
                // If this replay carried all the way to the end of the route, no need for wait retries!
                if played >= suffix.len() {
                    let _ = e_idx;
                    break;
                }
            }
        }
        // Phase 2: Single-node grafts.
        while graft_budget > 0 {
            let Some(sp) = self.speed.as_mut() else { break };
            if sp.prop.frames as f64 >= share * self.frames as f64 {
                break;
            }
            let Some((cell, child)) = sp.pop() else { break };
            graft_budget -= 1;
            let inputs = self.archive.inputs(child as usize).to_vec();
            if inputs.is_empty() {
                continue;
            }
            let node = self.archive.cells[cell as usize].node as usize;
            self.archive.restore(&mut self.coord_game, node)?;
            let r = play_on(&mut self.coord_game, &self.archive, &self.tree, &self.cfg, cell as usize, inputs, false, true)?;
            let n = r.inputs.len() as u64;
            let m = self.archive.merge_part(r).unwrap_or_default();
            self.frames += n;
            let p = &mut self.speed.as_mut().unwrap().prop;
            p.tried += 1;
            p.frames += n;
            p.improved += m.improved as u64;
            p.added += m.added as u64;
            self.drain_log();
        }
        self.archive.free_pending();
        Ok(())
    }

    /// Whether the next batch is a GA batch. Draws from the run's rng only
    /// when the share is strictly between 0 and 1 (so `OSS_GA=0` is
    /// objective-scattershot's run exactly).
    fn ga_batch(&mut self) -> bool {
        let g = &self.cfg.ga;
        if g.share <= 0.0 {
            false
        } else if g.by_frames {
            (self.ga.frames as f64) < g.share * self.frames as f64 || self.frames == 0
        } else if g.share >= 1.0 {
            true
        } else {
            self.rng.random_bool(g.share)
        }
    }

    fn count(&mut self, op: Operator, p: f32, m: &Merged, frames: u64) {
        self.rollouts += 1;
        self.frames += frames;
        let s = &mut self.operators[op.index()];
        s.rollouts += 1;
        s.succ += (m.changed > 0) as u64;
        s.added += m.added as u64;
        s.improved += m.improved as u64;
        s.frames += frames;
        let b = &mut self.calib[((p * 10.0) as usize).min(9)];
        b.0 += 1.0;
        b.1 += (m.changed > 0) as u8 as f32;
    }

    /// One batch: an expansion per worker.
    pub fn iterate(&mut self) -> Result<()> {
        let ga = self.ga_batch();
        self.ga.batches += ga as u64;
        let jobs: Vec<Job> = (0..self.workers.len())
            .map(|_| {
                let src = self.select();
                let mut rng = SmallRng::seed_from_u64(self.rng.random());
                if ga && !self.archive.cells[src].busy {
                    return Job::Ga { src, rng };
                }
                let (op, inputs) = plan(&self.archive, &self.cfg, src, &mut rng);
                Job::Pellet { src, op, inputs }
            })
            .collect();
        let (archive, tree, cfg, kinds) = (&self.archive, &self.tree, &self.cfg, &self.kinds);
        let route = self.speed.as_ref().filter(|_| cfg.speed.ga_route).map(|s| s.route.as_ref());
        let done: Vec<Done> = (self.workers.par_iter_mut().zip(jobs))
            .map(|(w, job)| {
                Ok(match job {
                    Job::Pellet { src, op, inputs } => Done::Pellet(op, w.play(archive, tree, cfg, src, inputs, false)?),
                    Job::Ga { src, mut rng } => {
                        let g = archive.cells[src].group as usize;
                        let route_p = tree.group_route_share(g).unwrap_or(0.85);
                        Done::Ga(match route {
                            Some(r) if !cfg.speed.ga_hybrid || rng.random_bool(route_p) => {
                                crate::speed::expand_route(w, archive, tree, cfg, r, src, rng)?
                            }
                            _ => crate::ga::expand(w, archive, tree, cfg, kinds, src, rng)?,
                        })
                    }
                })
            })
            .collect::<Result<_>>()?;
        for d in done {
            match d {
                Done::Pellet(op, r) => {
                    let (p, frames) = (r.p, r.inputs.len() as u64);
                    let m = self.archive.merge(r);
                    self.count(op, p, &m, frames);
                }
                Done::Ga(g) => self.merge_ga(g),
            }
            self.drain_log();
        }
        self.archive.free_pending();
        self.propagate()?;
        Ok(())
    }

    /// Merges a GA expansion's rollouts (or its fallback pellet) and credits
    /// its source once.
    fn merge_ga(&mut self, g: GaOut) {
        let (src, p) = (g.src, g.p);
        let mut m = Merged::default();
        let mut stale = false;
        for r in g.parts {
            match self.archive.merge_part(r) {
                Some(x) => m.add(&x),
                None => {
                    stale = true;
                    break;
                }
            }
        }
        if !stale {
            self.archive.credit(src, &m);
        }
        self.count(g.op, p, &m, g.frames);
        let s = &mut self.ga;
        if g.op != Operator::Ga {
            s.fallbacks += 1;
            return;
        }
        s.expansions += 1;
        s.frames += g.frames;
        s.eligible += g.eligible as u64;
        s.met += g.met as u64;
        s.succ += (m.changed > 0) as u64;
        s.added += m.added as u64;
        s.improved += m.improved as u64;
        s.stale += stale as u64;
        if let Some(kind) = g.kind {
            let k = self.kinds.entry(kind).or_default();
            k.tried += 1;
            k.met += g.met as u64;
            k.succ += (m.changed > 0) as u64;
            k.added += m.added as u64;
            k.improved += m.improved as u64;
            k.frames += g.frames;
        }
    }

    /// Coordinator-side job builder for A3C-style async worker streaming.
    /// Executes fast (~1 ms) pellets and `PressThrough` rollouts inline on
    /// `coord_game` so worker threads spend 100% of their time on heavy GA
    /// expansions without straggler barriers.
    fn next_async_job(&mut self) -> Result<Option<AsyncJob>> {
        for _ in 0..128 {
            let mut rng = SmallRng::seed_from_u64(self.rng.random());
            let explore_step = self.speed.is_some()
                && self.cfg.speed.explore > 0.0
                && rng.random_bool(self.cfg.speed.explore);
            let src = if explore_step {
                self.speed
                    .as_ref()
                    .unwrap()
                    .select_explore(&self.archive, &mut self.rng, self.cfg.speed.from_frame, self.cfg.speed.to_frame)
            } else {
                self.select()
            };
            let want_ga = explore_step || self.ga_batch();
            let cell = &self.archive.cells[src];
            let node = cell.node as usize;
            let cell_frames = cell.frames;
            let cell_p = cell.p();
            let cell_busy = cell.busy;
            let start_zone = self.archive.nodes[node].zone;

            if want_ga && !cell_busy {
                let sub_prog = self.archive.groups[cell.group as usize]
                    .lanes
                    .get(cell.lane as usize)
                    .map_or(0, |l| l.sub_prog);
                let route_p = self.tree.group_route_share(cell.group as usize).unwrap_or(if sub_prog > 0 { 0.35 } else { 0.85 });
                let use_route = !explore_step
                    && self.speed.is_some()
                    && self.cfg.speed.ga_route
                    && (!self.cfg.speed.ga_hybrid || rng.random_bool(route_p));
                if use_route {
                    let plan = {
                        let route = self.speed.as_ref().unwrap().route.as_ref();
                        crate::speed::plan_route_job(&self.archive, &self.cfg, route, src, &mut rng)
                    };
                    if let Some(plan) = plan {
                        self.archive.restore(&mut self.coord_game, node)?;
                        let save = self.coord_game.save_state();
                        return Ok(Some(AsyncJob::Route {
                            src,
                            node,
                            frames: cell_frames,
                            p: cell_p,
                            busy: cell_busy,
                            start_zone,
                            save,
                            plan,
                            rng,
                        }));
                    }
                } else {
                    self.archive.restore(&mut self.coord_game, node)?;
                    if let Some(plan) = crate::ga::plan_directive_job(
                        &mut self.coord_game,
                        &self.archive,
                        &self.tree,
                        &self.cfg,
                        &self.kinds,
                        src,
                        &mut rng,
                    )? {
                        return Ok(Some(AsyncJob::Directive { plan, rng }));
                    }
                }
            }

            // Fast inline pellet / PressThrough / fallback on coordinator.
            let (op, inputs) = plan(&self.archive, &self.cfg, src, &mut rng);
            self.archive.restore(&mut self.coord_game, node)?;
            let r = play_on(&mut self.coord_game, &self.archive, &self.tree, &self.cfg, src, inputs, false, true)?;
            let frames = r.inputs.len() as u64;
            let m = self.archive.merge(r);
            self.count(op, cell_p, &m, frames);
            if want_ga && !cell_busy {
                self.ga.fallbacks += 1;
            }
            self.drain_log();
            self.archive.free_pending();
        }
        Ok(None)
    }

    /// Merges one finished async worker's result on the coordinator.
    fn merge_async_done(&mut self, d: AsyncDone) -> Result<()> {
        // Guard against stale source cells (whose old node's base save may have
        // been freed while the worker was in flight): drop cleanly before replay.
        if self.archive.drop_stale && self.archive.cells[d.src].node as usize != d.node {
            self.archive.stale += 1;
            self.ga.stale += 1;
            self.ga.expansions += 1;
            self.ga.frames += d.sim_frames;
            self.frames += d.sim_frames;
            self.rollouts += 1;
            return Ok(());
        }
        let mut parts = Vec::with_capacity(d.runs.len());
        let mut total_frames = d.sim_frames;
        for (inputs, every) in d.runs {
            if inputs.is_empty() {
                continue;
            }
            self.coord_game.load_state(&d.save)?;
            let r = play_on_loaded(
                &mut self.coord_game,
                &self.archive,
                &self.tree,
                &self.cfg,
                d.src,
                d.node,
                d.frames,
                d.p,
                d.busy,
                d.start_zone,
                inputs,
                false,
                every,
                true,
            )?;
            total_frames += r.inputs.len() as u64;
            parts.push(r);
        }
        self.merge_ga(GaOut {
            src: d.src,
            p: d.p,
            op: Operator::Ga,
            parts,
            kind: d.kind,
            met: d.met,
            eligible: d.eligible,
            frames: total_frames,
        });
        self.drain_log();
        self.archive.free_pending();
        Ok(())
    }

    /// A3C-style asynchronous worker streaming loop: spawns one persistent OS
    /// thread per worker, merges each finished rollout immediately into the
    /// coordinator's `&mut Archive`, and immediately re-feeds that worker with
    /// fresh work (ZERO per-batch straggler barrier!). Calls `on_step(self)`
    /// after each merge; stops cleanly once `on_step` returns `Ok(true)`.
    pub fn run_async<F>(&mut self, mut on_step: F) -> Result<()>
    where
        F: FnMut(&mut Search) -> Result<bool>,
    {
        if self.cfg.ga.share <= 0.0 || self.workers.is_empty() {
            loop {
                self.iterate()?;
                if on_step(self)? {
                    return Ok(());
                }
            }
        }
        let workers = std::mem::take(&mut self.workers);
        let n_workers = workers.len();
        let tree_arc = self.tree.clone();
        let cfg_copy = self.cfg;
        let route_arc = self.speed.as_ref().map(|s| s.route.clone());

        let (done_tx, done_rx) = mpsc::channel::<Result<AsyncDone>>();
        let mut job_txs: Vec<Option<mpsc::Sender<AsyncJob>>> = Vec::with_capacity(n_workers);
        let mut job_rxs: Vec<mpsc::Receiver<AsyncJob>> = Vec::with_capacity(n_workers);
        for _ in 0..n_workers {
            let (tx, rx) = mpsc::channel::<AsyncJob>();
            job_txs.push(Some(tx));
            job_rxs.push(rx);
        }

        let res: Result<Vec<Worker>> = std::thread::scope(|scope| {
            let mut handles = Vec::with_capacity(n_workers);
            for (wid, (mut w, rx)) in workers.into_iter().zip(job_rxs.into_iter()).enumerate() {
                let tx = done_tx.clone();
                let tree = tree_arc.clone();
                let route = route_arc.clone();
                let h = scope.spawn(move || -> Worker {
                    while let Ok(job) = rx.recv() {
                        let out = match job {
                            AsyncJob::Route { src, node, frames, p, busy, start_zone, save, plan, rng } => {
                                let r_ref = route.as_deref().expect("route job requires route");
                                crate::speed::run_route_job(&mut w, &tree, &cfg_copy, r_ref, &save, frames, plan, rng)
                                    .map(|(runs, kind, met, sim_frames)| AsyncDone {
                                        wid,
                                        src,
                                        node,
                                        frames,
                                        p,
                                        busy,
                                        start_zone,
                                        save,
                                        runs,
                                        kind: Some(kind),
                                        met,
                                        eligible: 1,
                                        sim_frames,
                                    })
                            }
                            AsyncJob::Directive { plan, rng } => {
                                let crate::ga::DirectivePlan { src, node, frames, p, busy, start_zone, save, obj, eligible } = plan;
                                crate::ga::run_directive_job(&mut w, &cfg_copy, &save, frames, obj.as_ref(), rng)
                                    .map(|(runs, kind, met, sim_frames)| AsyncDone {
                                        wid,
                                        src,
                                        node,
                                        frames,
                                        p,
                                        busy,
                                        start_zone,
                                        save,
                                        runs,
                                        kind: Some(kind),
                                        met,
                                        eligible,
                                        sim_frames,
                                    })
                            }
                        };
                        if tx.send(out).is_err() {
                            break;
                        }
                    }
                    w
                });
                handles.push(h);
            }
            drop(done_tx);

            // Seed every worker immediately.
            let mut in_flight = 0usize;
            let mut stop = false;
            for wid in 0..n_workers {
                if let Some(job) = self.next_async_job()? {
                    if let Some(tx) = &job_txs[wid] {
                        let _ = tx.send(job);
                        in_flight += 1;
                    }
                } else if on_step(self)? {
                    stop = true;
                    break;
                }
            }
            if stop {
                for slot in &mut job_txs {
                    *slot = None;
                }
            }

            let mut loop_err: Option<anyhow::Error> = None;
            while in_flight > 0 {
                let first = match done_rx.recv() {
                    Ok(v) => v,
                    Err(_) => break,
                };
                // Drain first + any already-queued completions before propagating
                // so finished workers NEVER wait behind a suffix cascade!
                let mut ready = vec![first];
                while let Ok(more) = done_rx.try_recv() {
                    ready.push(more);
                }
                for item in ready {
                    in_flight -= 1;
                    match item {
                        Ok(done) => {
                            let wid = done.wid;
                            if let Err(e) = self.merge_async_done(done) {
                                loop_err = Some(e);
                                stop = true;
                            }
                            if !stop {
                                match on_step(self) {
                                    Ok(true) => stop = true,
                                    Ok(false) => {}
                                    Err(e) => {
                                        loop_err = Some(e);
                                        stop = true;
                                    }
                                }
                            }
                            if !stop {
                                match self.next_async_job() {
                                    Ok(Some(job)) => {
                                        if let Some(tx) = &job_txs[wid] {
                                            let _ = tx.send(job);
                                            in_flight += 1;
                                        }
                                    }
                                    Ok(None) => {
                                        // Rare pure-pellet burst: still re-feed if we find a job on next try.
                                        if let Ok(Some(job)) = self.next_async_job()
                                            && let Some(tx) = &job_txs[wid]
                                        {
                                            let _ = tx.send(job);
                                            in_flight += 1;
                                        }
                                    }
                                    Err(e) => {
                                        loop_err = Some(e);
                                        stop = true;
                                    }
                                }
                            }
                            if stop {
                                for slot in &mut job_txs {
                                    *slot = None;
                                }
                            }
                        }
                        Err(e) => {
                            loop_err = Some(e);
                            stop = true;
                            for slot in &mut job_txs {
                                *slot = None;
                            }
                        }
                    }
                }
                if !stop && let Err(e) = self.propagate_bounded(2, 64) {
                    loop_err = Some(e);
                    stop = true;
                    for slot in &mut job_txs {
                        *slot = None;
                    }
                }
            }
            for slot in &mut job_txs {
                *slot = None;
            }
            let returned: Vec<Worker> = handles.into_iter().map(|h| h.join().expect("worker panicked")).collect();
            if let Some(e) = loop_err {
                self.workers = returned;
                return Err(e);
            }
            Ok(returned)
        });
        match res {
            Ok(returned) => {
                self.workers = returned;
                Ok(())
            }
            Err(e) => Err(e),
        }
    }

    fn name(&self, i: usize) -> String {
        self.tree.insts[i].name.clone().unwrap_or_else(|| format!("{}#{i}", self.tree.insts[i].kind))
    }

    /// Per sampling group with cells: name, cells, expansions, those that
    /// reached new ground, and the fewest frames of a cell in it.
    pub fn group_stats(&self) -> Vec<Value> {
        (self.archive.groups.iter().enumerate())
            .filter(|(_, g)| !g.cells.is_empty())
            .map(|(i, g)| {
                let best = (g.best_frames != u32::MAX).then_some(g.best_frames);
                json!({"name": self.name(i), "cells": g.cells.len(), "visits": g.visits, "succ": g.succ, "best_frames": best})
            })
            .collect()
    }

    /// One line for the log: `Stage cells/expansions/progress%`.
    pub fn groups_line(&self) -> String {
        let pct = |s: f32, v: f32| if v > 0.0 { (100.0 * s / v).round() } else { 0.0 };
        (self.archive.groups.iter().enumerate())
            .filter(|(_, g)| !g.cells.is_empty())
            .map(|(i, g)| format!("{}:{}/{:.0}/{}%", self.name(i), g.cells.len(), g.visits, pct(g.succ, g.visits)))
            .collect::<Vec<_>>()
            .join(" ")
    }

    /// One line for the log: per operator expansions/added/improved, and the
    /// GA's objectives tried/met.
    pub fn operators_line(&self) -> String {
        let mut parts: Vec<String> = (Operator::ALL.iter())
            .filter(|&&op| self.operators[op.index()].rollouts > 0)
            .map(|&op| {
                let s = self.operators[op.index()];
                format!("{}:{}/+{}/^{}", op.name(), s.rollouts, s.added, s.improved)
            })
            .collect();
        if self.ga.expansions + self.ga.fallbacks > 0 {
            parts.push(format!("| ga tried {} met {} fallback {}", self.ga.expansions, self.ga.met, self.ga.fallbacks));
        }
        parts.join(" ")
    }

    /// The best (fewest) frames of a cell with an entry from each named
    /// objective's subtree.
    pub fn best(&self) -> Vec<(String, Option<u32>)> {
        (self.tree.insts.iter())
            .filter(|i| i.name.is_some())
            .map(|i| (i.name.clone().unwrap(), self.archive.best_in(i.id..i.end)))
            .collect()
    }

    /// Predicted vs realised success rate per decile of p.
    pub fn calibration(&self) -> String {
        let parts = self.calib.iter().enumerate().filter(|(_, b)| b.0 > 0.0);
        parts.map(|(d, b)| format!("{}:{:.2}({})", d, b.1 / b.0, b.0)).collect::<Vec<_>>().join(" ")
    }

    /// Cells whose best was replaced by a faster state, per million frames.
    pub fn improved_per_mframe(&self) -> f64 {
        if self.frames == 0 { 0.0 } else { self.archive.replaced as f64 * 1e6 / self.frames as f64 }
    }

    pub fn elapsed_s(&self) -> f64 {
        self.started.elapsed().as_secs_f64()
    }

    /// Writes stats.json first (the GUI reloads when cells.jsonl changes):
    /// counters with the elapsed time, so it can show rates, the memory held
    /// (RSS: the whole process), groups and operators; then the archive.
    pub fn write(&self, dir: &str) -> Result<()> {
        let a = &self.archive;
        let rss = std::fs::read_to_string("/proc/self/statm").ok().and_then(|t| t.split_whitespace().nth(1)?.parse::<u64>().ok()).map_or(0, |p| p * 4096);
        let ops: serde_json::Map<String, Value> = (Operator::ALL.iter())
            .map(|&op| {
                let s = self.operators[op.index()];
                (op.name().to_string(), json!({"rollouts": s.rollouts, "succ": s.succ, "added": s.added, "improved": s.improved, "frames": s.frames}))
            })
            .collect();
        let kinds: serde_json::Map<String, Value> = self.kinds.iter().map(|(k, s)| (k.to_string(), s.json())).collect();
        let g = &self.ga;
        let ga = json!({"share": self.cfg.ga.share, "by_frames": self.cfg.ga.by_frames, "harvest": self.cfg.ga.harvest.name(), "learn": self.cfg.ga.learn,
            "batches": g.batches, "expansions": g.expansions, "fallbacks": g.fallbacks, "eligible": g.eligible, "met": g.met, "succ": g.succ,
            "added": g.added, "improved": g.improved, "stale": g.stale, "frames": g.frames, "kinds": kinds});
        let stats = json!({"version": obrrt_core::version::current().as_str(), "elapsed_s": self.elapsed_s(), "frames": self.frames, "rollouts": self.rollouts,
            "cells": a.cells.len(), "nodes": a.nodes.len(), "stale_rollouts": a.stale, "checkpoints": a.checkpoints(), "save_bytes": a.save_bytes(), "references": a.references().0, "rss_bytes": rss,
            "replaced": a.replaced, "improved_per_mframe": self.improved_per_mframe(),
            "groups": self.group_stats(), "operators": ops, "ga": ga});
        let mut stats = stats;
        if let Some(sp) = &self.speed {
            stats["speed"] = sp.json(a, self.frames, &self.cfg.speed);
        }
        std::fs::write(format!("{dir}/stats.json.tmp"), stats.to_string())?;
        std::fs::rename(format!("{dir}/stats.json.tmp"), format!("{dir}/stats.json"))?;
        let Some(sp) = &self.speed else { return a.write(dir) };
        // The route and the fastest path to its final milestone, as .m64s
        // (from power-on); and per cell its route frame, frames saved and
        // times improved, for the viewer (`route`, `saved`, `imp`).
        crate::speed::write_m64(&format!("{dir}/route.m64"), &sp.route.inputs)?;
        if let Some(b) = sp.route.milestones.last().and_then(|m| sp.best(a, m)) {
            crate::speed::write_m64(&format!("{dir}/fastest.m64"), &a.path(a.cells[b.1].node as usize))?;
        }
        let extra = |i: usize, c: &crate::archive::Cell| {
            let mut m = serde_json::Map::new();
            if let Some(t) = sp.route.index_of(&c.key) {
                let rf = sp.route.pts[t].frame;
                m.insert("route".into(), rf.into());
                m.insert("saved".into(), (rf as i64 - c.frames as i64).into());
            }
            if let Some(&n) = sp.imp.get(i).filter(|&&n| n > 0) {
                m.insert("imp".into(), n.into());
            }
            (!m.is_empty()).then_some(m)
        };
        a.write_annotated(dir, Some(&extra))
    }
}
