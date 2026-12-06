//! The search loop. Each iteration picks one cell per worker thread (Thompson
//! sampling, by stage group), expands each (pellets: inputs made by `inputs`;
//! GA: `ga::expand`), plays them in parallel from the cells' states, and
//! merges every state that reaches a key first or faster, in batch order (so a
//! seed and a thread count give one run).
//!
//! With GA share p a batch is a GA batch with probability p (or, by
//! frames, while the GA's share of frames is below p): every
//! expansion in it is a GA attempt (a busy cell still gets a press-through
//! pellet). Batches aren't mixed because a GA expansion plays ~200x the frames
//! of a pellet, and a batch waits for its slowest job.

use std::collections::{BTreeMap, HashSet};
use std::sync::{Arc, mpsc};
use std::time::{Duration, Instant};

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
    /// Last restored `(node, zone)` for cache-local batch affinity in `iterate()`.
    pub(crate) last_node: u32,
    pub(crate) last_zone: u32,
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
    play_on_loaded(game, archive, tree, cfg, src, node, cell.frames, cell.p(), cell.busy, start_zone, inputs, stay, every, true, false)
}

/// Same as [`play_on`], taking explicit source metadata so async merges can
/// replay directly from a worker's captured `SaveState`. Without `deaths` it
/// doesn't stop when Mario dies (as when playing from power-on, where he isn't
/// alive yet).
#[allow(clippy::too_many_arguments)]
pub(crate) fn or_supply_sig_in_key(key: &mut Vec<crate::archive::Entry>, tree: &Tree, coin_sig: u16) {
    if coin_sig == 0 {
        return;
    }
    for (oid, inst) in tree.insts.iter().enumerate() {
        if inst.kind != "Stage" {
            continue;
        }
        let oid = oid as u16;
        if let Some(e) = key.iter_mut().find(|e| e.0 == oid && e.1 == 10) {
            e.2 |= coin_sig as i32;
            return;
        }
    }
    for (oid, inst) in tree.insts.iter().enumerate() {
        if inst.kind == "Stage" && key.iter().any(|e| e.0 == oid as u16) {
            key.push((oid as u16, 10, coin_sig as i32));
            key.sort_unstable();
            return;
        }
    }
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub(crate) enum AsyncRound {
    Stop,
    Restart,
    Starved,
}

pub(crate) fn async_round_outcome(stopped: bool, replaced: bool) -> AsyncRound {
    if stopped {
        AsyncRound::Stop
    } else if replaced {
        AsyncRound::Restart
    } else {
        AsyncRound::Starved
    }
}

pub(crate) fn object_slot_alive_in_mem(mem: &[u8], g_object_pool: u32, slot: u16, req_bhv: Option<u32>) -> bool {
    use obrrt_core::layout::{ACTIVE_FLAG_ACTIVE, OBJ_activeFlags, OBJ_behavior, OBJECT_POOL_CAPACITY, OBJECT_SIZE};
    if (slot as u32) >= OBJECT_POOL_CAPACITY {
        return false;
    }
    let off = g_object_pool as usize + (slot as usize) * OBJECT_SIZE;
    if off + OBJ_behavior + 4 > mem.len() {
        return false;
    }
    let active = i16::from_le_bytes(mem[off + OBJ_activeFlags..off + OBJ_activeFlags + 2].try_into().unwrap()) as u16 as u32;
    if active & ACTIVE_FLAG_ACTIVE == 0 {
        return false;
    }
    match req_bhv {
        Some(want) => {
            let bhv = u32::from_le_bytes(mem[off + OBJ_behavior..off + OBJ_behavior + 4].try_into().unwrap());
            (bhv & 0x00FF_FFFF) == (want & 0x00FF_FFFF)
        }
        None => true,
    }
}

fn object_slot_alive(game: &SM64Game, slot: u16, req_bhv: Option<u32>) -> bool {
    let pool = obrrt_core::layout::addrs().gObjectPool;
    game.with_memory(|mem| object_slot_alive_in_mem(mem, pool, slot, req_bhv))
}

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
    pin_terminal: bool,
) -> Result<Rollout> {
    let start_st = read_state(game, cell_frames, false);
    let start_alive = deaths && start_st.level != 1 && start_st.alive() && !is_death_action(start_st.action);
    let start_lives = start_st.lives;
    let mut entry_frames = archive.entry_frames(node);
    let start_node = &archive.nodes[node];
    let (mut prev_level, mut coin_sig, mut area_mask) = ((start_zone / 256) as u16, start_node.coin_sig, start_node.area_mask);
    let (mut found, mut seen, mut prev, mut entered) = (Vec::new(), HashSet::new(), start_zone, false);
    // Frames a state found now would need replayed from its saved ancestor.
    let (mut replay, mut chained) = (archive.nodes[node].replay, 0);
    let mut last_star_fall = false;
    let n = inputs.len();
    // A final-fight rollout must offer the first grab even with end-only harvest.
    let watch_grand_star = archive.trial_goal == Some(crate::config::TrialGoal::GrandStar)
        && start_st.level == 34;
    let keep_obj = archive.trial_goal.and_then(|tg| tg.keep_obj());
    for t in 0..n {
        let next_frames = cell_frames + t as u32 + 1;
        if next_frames >= archive.trial_cap {
            inputs.truncate(t);
            last_star_fall = false;
            break;
        }
        if game.step_game(inputs[t]).is_err() {
            inputs.truncate(t);
            last_star_fall = false;
            break;
        }
        if deaths
            && next_frames >= archive.trial_from
            && let Some((slot, req_bhv)) = keep_obj
            && !object_slot_alive(game, slot, req_bhv)
        {
            inputs.truncate(t);
            last_star_fall = false;
            break;
        }
        if !every && !stay && !watch_grand_star && t + 1 < n {
            continue;
        }
        let frames = next_frames;
        let st = crate::speed::read_phase_state(game, frames, tree.objects, obrrt_core::version::current());
        last_star_fall = st.action == obrrt_core::layout::ACT_FALL_AFTER_STAR_GRAB;
        let z = zone(&st);
        let gained_star_or_cap = st.stars > start_st.stars
            || ((st.save_flags & 0x0E) & !(start_st.save_flags & 0x0E)) != 0;
        let died = start_alive
            && (!st.alive()
                || ((st.lives < start_lives || is_death_action(st.action))
                    && (st.lives < 1 || !gained_star_or_cap)));
        let early_non_100c = archive.enforce_stage_barriers
            && deaths
            && tree.require_100c_first(&start_st)
            && (1..=15).contains(&start_st.course)
            && !start_st.has_star(start_st.course, 6)
            && st.stars > start_st.stars
            && !st.has_star(start_st.course, 6);
        if died || early_non_100c || (stay && z != start_zone) {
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
        let (nsig, namask) = objective_scattershot::objectives::coin_clusters::merge_coin_sig(prev_level, coin_sig, area_mask, &st);
        coin_sig = nsig;
        area_mask = namask;
        prev_level = st.level;
        if archive.enforce_stage_barriers
            && deaths
            && st.controllable()
            && !st.act_select
            && tree.tracks_coins(&st)
            && !objective_scattershot::objectives::coin_clusters::is_coin_feasible(&st, coin_sig)
        {
            inputs.truncate(t);
            break;
        }
        let mut key = tree.key_with_zone_frames(&st, Some(frames.saturating_sub(entry_frames)));
        if coin_sig != 0 && tree.tracks_coins(&st) {
            or_supply_sig_in_key(&mut key, tree, coin_sig);
        }
        let st_busy = tree.busy(&st);
        let group = tree.group(&st);
        let st_wedges = st.wedges().clamp(0, 8) as u8;
        let st_lava = st.action == obrrt_core::ACT_LAVA_BOOST;
        let st_damaged = crate::archive::is_damaged_tier(st_busy, st_wedges, st_lava);
        let terminal = pin_terminal && t + 1 == n;
        if terminal && (!archive.wanted_tier(&key, frames, st_damaged) || seen.contains(&(key.clone(), st_damaged))) {
            // Preserve the actual prefix end when its normal key aliases an
            // earlier state in the same menu, transition, or spatial bucket.
            key.push((0, 255, archive.cells.len() as i32));
        }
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
            && (archive.admits(&st) || terminal)
            && seen.insert((key.clone(), st_damaged))
        {
            replay += (t + 1 - chained) as u32;
            chained = t + 1;
            let save = (replay > cfg.replay_max).then(|| archive.pack_game(game, z));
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
                coin_sig,
                area_mask,
                coins: st.coins as i16,
                star_bits: st.collected(),
                caps: (st.save_flags & 0x0E) as u8,
                ttc_speed: st.ttc_speed,
                act: st.act,
                rng_seed: st.rng_seed,
                gt_phase: (st.global_timer / 15) as u16,
                fight_phase: crate::speed::FightPhase::read(&st, obrrt_core::version::current()),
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
    // If a controllable rollout ended mid-air in `ACT_FALL_AFTER_STAR_GRAB` (deterministic
    // zero-control fall before `ACT_STAR_DANCE_*`), settle neutral frames until landing so
    // the archive compares grounded/GP-catch/high-jump star grabs on their true dance-start frame!
    if !cell_busy && last_star_fall && inputs.len() == n {
        for _ in 0..60 {
            let t = inputs.len();
            let frames = cell_frames + t as u32 + 1;
            if frames >= archive.trial_cap {
                break;
            }
            let pad = cfg.buttons.apply(GamePad::default());
            if game.step_game(pad).is_err() {
                break;
            }
            inputs.push(pad);
            let st = crate::speed::read_phase_state(game, frames, tree.objects, obrrt_core::version::current());
            if st.action != obrrt_core::layout::ACT_FALL_AFTER_STAR_GRAB {
                let z = zone(&st);
                let mut key = tree.key_with_zone_frames(&st, Some(frames.saturating_sub(entry_frames)));
                if coin_sig != 0 && tree.tracks_coins(&st) {
                    or_supply_sig_in_key(&mut key, tree, coin_sig);
                }
                let st_busy = tree.busy(&st);
                let group = tree.group(&st);
                let st_wedges = st.wedges().clamp(0, 8) as u8;
                let st_lava = st.action == obrrt_core::ACT_LAVA_BOOST;
                let st_damaged = crate::archive::is_damaged_tier(st_busy, st_wedges, st_lava);
                if archive.admits_time(group, frames, entry_frames)
                    && archive.wanted_tier(&key, frames, st_damaged)
                    && archive.admits(&st)
                    && seen.insert((key.clone(), st_damaged))
                {
                    replay += (t + 1 - chained) as u32;
                    let save = (replay > cfg.replay_max).then(|| archive.pack_game(game, z));
                    let pos = st.pos.map(|v| v.clamp(i16::MIN as f32, i16::MAX as f32) as i16);
                    found.push(Found {
                        key,
                        t,
                        save,
                        group,
                        busy: st_busy,
                        zone: z,
                        entered: z != prev,
                        pos,
                        wedges: st_wedges,
                        lava_boost: st_lava,
                        coin_sig,
                        area_mask,
                        coins: st.coins as i16,
                        star_bits: st.collected(),
                        caps: (st.save_flags & 0x0E) as u8,
                        ttc_speed: st.ttc_speed,
                        act: st.act,
                        rng_seed: st.rng_seed,
                        gt_phase: (st.global_timer / 15) as u16,
                        fight_phase: crate::speed::FightPhase::read(&st, obrrt_core::version::current()),
                    });
                }
                break;
            }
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
        coin_sig: u16,
        area_mask: u8,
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
    inv: crate::speed::InverseCounters,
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
    /// Per objective kind, for GA learning and the stats.
    pub kinds: BTreeMap<&'static str, KindStats>,
    /// Speed mode's piped route and state (`Search::pipe`).
    pub speed: Option<crate::speed::Speed>,
    /// Light subtree-propagation queue used in the unsolved `Explore` regime
    /// before a solved route is attached (~12% frame share, `dominated()` OFF).
    unsolved_prop_queue: std::collections::VecDeque<(u32, u32)>,
    unsolved_prop_frames: u64,
    pending_trial_seed: Option<usize>,
    started: Instant,
    /// While set, [`maybe_promote_live_route`](Self::maybe_promote_live_route)
    /// waits: a replay from a peer is being played in slices, and a goal seen
    /// halfway through it is not the goal it reaches.
    pub hold_promotion: bool,
    /// The fastest verified completion: the inputs to the Grand Star's frame,
    /// the whole run (see [`Route::end_frame`](crate::speed::Route::end_frame)).
    /// A run that stops short of it is never kept here.
    goal: Option<Vec<GamePad>>,
    /// The cell whose route tail was last tried (`update_goal`).
    goal_tried: Option<(u32, u32)>,
    game_gen: SM64GameGenerator,
}

/// Plays a replay from power-on in steps, looking for the Grand Star: whether a
/// run claimed to be a completion really is one, and the frame it ends at.
pub struct GoalCheck {
    game: SM64Game,
    pads: Arc<Vec<GamePad>>,
    pos: usize,
}

impl GoalCheck {
    pub fn new(s: &Search, pads: Arc<Vec<GamePad>>) -> Result<GoalCheck> {
        Ok(GoalCheck { game: s.new_game()?, pads, pos: 0 })
    }

    /// Plays on for at most `budget`. `Some(end)` once finished: `end` is the
    /// Grand Star's frame, or `None` if the replay never gets there.
    pub fn step(&mut self, budget: Duration) -> Result<Option<Option<u32>>> {
        let t = Instant::now();
        while self.pos < self.pads.len() {
            self.game.step_game(self.pads[self.pos])?;
            self.pos += 1;
            if crate::speed::is_grand_star(&read_state(&self.game, self.pos as u32, false)) {
                return Ok(Some(Some(self.pos as u32)));
            }
            if self.pos % 256 == 0 && t.elapsed() >= budget {
                return Ok(None);
            }
        }
        Ok(Some(None))
    }
}

/// Whether the route now held is not the one the workers were started with.
fn route_replaced<T>(before: Option<*const T>, now: Option<&Arc<T>>) -> bool {
    before != now.map(Arc::as_ptr)
}

#[cfg(test)]
mod route_tests {
    use super::*;

    #[test]
    fn workers_restart_whenever_the_route_is_replaced() {
        let guide = Arc::new(1u32);
        let solved = Arc::new(1u32); // equal value, another route
        // none -> solved
        assert!(route_replaced(None, Some(&solved)));
        // guide -> solved
        assert!(route_replaced(Some(Arc::as_ptr(&guide)), Some(&solved)));
        // unchanged: no restart
        assert!(!route_replaced(Some(Arc::as_ptr(&guide)), Some(&guide)));
        assert!(!route_replaced::<u32>(None, None));
    }

    #[test]
    #[ignore = "requires a JP ROM and a power-on replay with an act-select menu"]
    fn seeded_guide_advances_the_exact_aliased_act_select_endpoint() -> Result<()> {
        let game_gen = obrrt_core::version::generator_from_bytes(crate::run::rom()?)?;
        let movie = std::env::var("OSS_TEST_GUIDE_M64")?;
        let pads = crate::util::load_m64(&movie)?;
        let mut game = game_gen.create_game()?;
        let tree = Tree::load(r#"{"kind":"Root","children":[{"kind":"Busy"}]}"#)?;
        let mut states = Vec::new();
        let mut seed_frame = None;
        for (i, &pad) in pads.iter().take(6000).enumerate() {
            game.step_game(pad)?;
            let state = read_state(&game, i as u32 + 1, false);
            if state.act_select
                && states.last().is_some_and(|prev: &St| prev.act_select && tree.key(prev) == tree.key(&state))
            {
                seed_frame.get_or_insert(i + 1);
            }
            states.push(state);
            if seed_frame.is_some_and(|f| i + 1 == f + 300) {
                break;
            }
        }
        let seed_frame = seed_frame.expect("movie must contain a repeated act-select key");
        let from = seed_frame as u32;
        let mut cfg = Config::unified(sm64_ai::noise::Variant::named("pink").unwrap());
        cfg.trial_from = from;
        cfg.speed.to_frame = from + 300;
        cfg.speed.prop_explicit = true;
        cfg.speed.prop = 0.0;
        let mut search = Search::new(&game_gen, tree, cfg, 99)?;
        search.seed(pads[..seed_frame].to_vec())?;
        let original = search.archive.find(&search.tree.key(&states[seed_frame - 1])).unwrap();
        assert!(search.archive.cells[original].frames < from);
        let end = states.len();
        search.attach_human_guide(
            &movie, pads[seed_frame..end].to_vec(), &states[seed_frame..end], from, end as u32,
            obrrt_core::version::current(),
        )?;
        let src = search.select(false).expect("the seed endpoint must be selectable");
        assert_eq!(search.archive.cells[src].frames, from);
        assert!(search.archive.cells[src].busy);
        assert_eq!(search.archive.path(search.archive.cells[src].node as usize).len(), seed_frame);
        let control = states[seed_frame..].iter().position(|st| !search.tree.busy(st)).unwrap() + seed_frame + 1;
        search.play_from(src, pads[seed_frame..control].to_vec(), false)?;
        for (explicit, route) in [(false, true), (true, true), (true, false)] {
            search.cfg.speed.select_explicit = explicit;
            search.cfg.speed.select_route = route;
            for _ in 0..16 {
                let cid = search.select(false).expect("the active window has candidates");
                assert!(search.archive.cells[cid].frames >= from);
            }
        }
        let sp = search.speed.as_mut().unwrap();
        let anchor = search.archive.cells.iter().enumerate().find_map(|(i, c)| {
            (c.frames >= control as u32 && !c.busy && sp.route.guide_anchor(&search.archive, c).is_some()).then_some(i)
        }).expect("advancing the exact endpoint must yield a controllable guide anchor");
        sp.check_guide_graft(&search.archive, anchor as u32, 0, 0);
        assert_eq!(sp.pop_guide_graft().map(|(cid, _)| cid), Some(anchor as u32));
        Ok(())
    }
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
                            | "phase"
                            | "rng"
                            | "gt"
                    ) || (inst.kind != "Side" && fname == "side")
                        || (inst.kind == "Stage" && matches!(fname, "health" | "coin_pareto" | "supply_sig"))
                        || inst.kind == "ClockHand";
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
        let busy_ids: Vec<bool> = tree.insts.iter().map(|inst| inst.kind == "Busy").collect();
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
        let object_count_max: Vec<Option<i32>> = tree
            .insts
            .iter()
            .map(|inst| {
                (inst.kind == "ObjectCount").then(|| {
                    inst.params
                        .get("max_count")
                        .and_then(|v| v.as_i64())
                        .map_or(8, |n| n.clamp(1, 32) as i32)
                })
            })
            .collect();
        let hp_boss_max: Vec<Option<i32>> = tree
            .insts
            .iter()
            .map(|inst| match inst.kind.as_str() {
                "EyerokPunchEye" => Some(8),
                "WigglerStomp" => Some(4),
                "WhompKingPound" | "BigBooHit" => Some(3),
                _ => None,
            })
            .collect();
        let stage_max_frames: Vec<Option<u32>> = (0..tree.insts.len()).map(|i| tree.group_max_frames(i)).collect();
        let stage_max_zone_frames: Vec<Option<u32>> = (0..tree.insts.len()).map(|i| tree.group_max_zone_frames(i)).collect();
        let mut archive = Archive::new(&power_on, &game.save_state(), tree.key(&st), zone(&st))
            .with_save_budget_mb(cfg.save_budget_mb)
            .with_groups(tree.rank(), cfg.grouped)
            .with_milestone_masks(milestone_masks, star_collect_ids, boss_ids, switch_ids, stage_ids, lens_ids, held_fields, stage_bonuses)
            .with_busy_ids(busy_ids)
            .with_stage_barriers(stage_max_frames, stage_max_zone_frames)
            .with_stage_progresses(tree.stage_progresses())
            .with_countdown_bonuses(object_count_max, hp_boss_max);
        if tree.tracks_coins_anywhere() {
            obrrt_objectives::extra::missions::twostar::set_enabled(true);
            obrrt_objectives::extra::missions::twostar::install();
        }
        archive.trial_from = cfg.trial_from;
        archive.trial_goal = cfg.trial_goal;
        if cfg.speed.prop > 0.0 {
            archive.keep_kids();
            archive.track = true;
        }
        let workers = (0..rayon::current_num_threads())
            .map(|_| {
                let mut ga = obrrt_search::ga::Worker::new(game_gen)?;
                ga.buttons = cfg.buttons;
                Ok(Worker {
                    game: game_gen.create_game()?,
                    ga,
                    last_node: u32::MAX,
                    last_zone: u32::MAX,
                })
            })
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
            unsolved_prop_queue: std::collections::VecDeque::new(),
            unsolved_prop_frames: 0,
            pending_trial_seed: None,
            started: Instant::now(),
            hold_promotion: false,
            goal: None,
            goal_tried: None,
            game_gen: game_gen.clone(),
        })
    }

    /// Current adaptive regime driven purely by live search state.
    pub fn regime(&self) -> crate::speed::AdaptiveRegime {
        match &self.speed {
            None => crate::speed::AdaptiveRegime::Explore,
            Some(sp) if sp.route.guide_mode => crate::speed::AdaptiveRegime::Guide,
            Some(_) => crate::speed::AdaptiveRegime::Solved,
        }
    }

    /// A new game at power-on, for checks that must not touch the search's own.
    pub fn new_game(&self) -> Result<SM64Game> {
        self.game_gen.create_game()
    }

    /// The fastest verified completion, if there is one.
    pub fn goal_run(&self) -> Option<&[GamePad]> {
        self.goal.as_deref()
    }

    /// Keeps `pads` (which end at the Grand Star's frame, as checked by
    /// [`GoalCheck`]) if they are faster than the completion held. Returns whether they are.
    pub fn adopt_goal(&mut self, pads: Vec<GamePad>) -> bool {
        if self.goal.as_ref().is_some_and(|g| g.len() <= pads.len()) {
            return false;
        }
        self.goal = Some(pads);
        true
    }

    /// Holds a loaded incumbent (`--load-m64` in guide mode) as the completion
    /// to beat if replaying it from power-on reaches the Grand Star. Returns
    /// the Grand Star frame. Without this, a guide-mode whole-run search
    /// promoted the first *ending* it reached (a slower lineage that played on
    /// to the Peach descent past the incumbent's last input) and exported it:
    /// 134,793f vs the incumbent's 134,755f. With a held goal, promotion adopts
    /// the incumbent as the route and only a verified faster Grand Star replaces it.
    pub fn adopt_incumbent(&mut self, pads: &[GamePad]) -> Result<Option<u32>> {
        let mut chk = GoalCheck::new(self, Arc::new(pads.to_vec()))?;
        let gs = loop {
            if let Some(end) = chk.step(Duration::from_secs(3600))? {
                break end;
            }
        };
        if let Some(f) = gs {
            self.adopt_goal(pads[..f as usize].to_vec());
        }
        Ok(gs)
    }

    /// Brings the held completion up to date: the route's own run to the Grand
    /// Star is the first one, and a faster way to the route's last milestone
    /// (the entry to the final fight) followed by the route's remaining inputs
    /// is another, kept only if replaying it really reaches the Grand Star sooner.
    pub fn update_goal(&mut self) -> Result<()> {
        let Some(sp) = &self.speed else { return Ok(()) };
        if sp.route.guide_mode {
            return Ok(());
        }
        let route = sp.route.clone();
        let Some(end) = route.end_frame.map(|e| e as usize).filter(|&e| e <= route.inputs.len()) else { return Ok(()) };
        if self.goal.as_ref().is_none_or(|g| g.len() > end) {
            self.goal = Some(route.inputs[..end].to_vec());
        }
        let Some(m) = route.milestones.last() else { return Ok(()) };
        let Some((bf, cell)) = sp.final_best(&self.archive) else { return Ok(()) };
        let from = (m.frame as usize).min(end);
        let tail = &route.inputs[from..end];
        let goal_len = self.goal.as_ref().map_or(usize::MAX, |g| g.len());
        let node = self.archive.cells[cell].node;
        if bf as usize + tail.len() >= goal_len || self.goal_tried == Some((node, bf)) {
            return Ok(());
        }
        self.goal_tried = Some((node, bf));
        let mut pads = self.archive.path(node as usize);
        self.archive.restore(&mut self.coord_game, node as usize)?;
        for (j, &p) in tail.iter().enumerate() {
            self.coord_game.step_game(p)?;
            let st = read_state(&self.coord_game, bf + j as u32 + 1, false);
            if crate::speed::is_grand_star(&st) {
                if bf as usize + j + 1 < goal_len {
                    pads.extend_from_slice(&tail[..=j]);
                    self.goal = Some(pads);
                }
                break;
            }
        }
        Ok(())
    }

    /// The replay to export or serve as the run's completion: the verified one
    /// when the route has an end (the Grand Star), else the fastest to the route's
    /// final milestone, else the trial's or the furthest.
    pub fn full_run(&mut self) -> Result<Option<Vec<GamePad>>> {
        self.update_goal()?;
        if let Some(g) = &self.goal {
            return Ok(Some(g.clone()));
        }
        if self.speed.as_ref().is_some_and(|sp| sp.route.end_frame.is_some()) {
            return Ok(None);
        }
        Ok(self.goal_cell().map(|c| self.archive.path(self.archive.cells[c].node as usize)))
    }

    /// What `--export-m64` writes: the trial's best, else the verified
    /// completion, else the route's final milestone or the furthest cell.
    pub fn export_pads(&mut self) -> Result<Vec<GamePad>> {
        if let Some(tb) = self.archive.trial_best {
            return Ok(self.archive.path(self.archive.cells[tb].node as usize));
        }
        if let Some(full) = self.full_run()? {
            return Ok(full);
        }
        Ok(self.archive.path(self.archive.cells[self.export_cell()].node as usize))
    }

    /// The best-progress cell if it is an ending state (see [`crate::archive::Archive::ending_cell`]).
    pub fn ending_cell(&self) -> Option<usize> {
        self.archive.ending_cell()
    }

    /// The cell `--export-m64` writes: the trial's best, else (speed mode with a
    /// route) the fastest to the route's last milestone, else the furthest.
    pub fn export_cell(&self) -> usize {
        if let Some(tb) = self.archive.trial_best {
            tb
        } else if let Some(sp) = &self.speed
            && !sp.route.guide_mode
        {
            sp.route.milestones.last().and_then(|m| sp.best(&self.archive, m).map(|(_, i)| i)).unwrap_or_else(|| self.archive.best_progress_cell())
        } else {
            self.archive.best_progress_cell()
        }
    }

    /// The fastest cell that completes the atlas's goal, if one does.
    pub fn goal_cell(&self) -> Option<usize> {
        if let Some(sp) = &self.speed
            && !sp.route.guide_mode
            && sp.route.end_frame.is_none()
            && let Some((_, i)) = sp.final_best(&self.archive)
        {
            return Some(i);
        }
        self.archive.trial_best.or_else(|| self.ending_cell())
    }

    /// Detect if a live search in `Explore` or `Guide` has reached a goal/ending
    /// state and automatically promote that winning path into `AdaptiveRegime::Solved`
    /// (preserving the entire persistent archive tree!). `--keep-guide`
    /// leaves the active guide route, including its pending grafts, in place.
    pub fn maybe_promote_live_route(&mut self) -> Result<bool> {
        use crate::speed::{AdaptiveRegime, Corridor, Route, Speed};
        if self.hold_promotion || !self.cfg.speed.allows_live_promotion(self.regime()) || self.tree.insts[0].kind != "Root" {
            return Ok(false);
        }
        // A completion we hold (received, or found) is the route; else the
        // trial's best or an ending cell the search reached.
        let held = self.goal.clone();
        let winner = if held.is_some() { Some(self.archive.best_progress_cell()) } else { self.archive.trial_best.or_else(|| self.ending_cell()) };
        let Some(cid) = winner else {
            return Ok(false);
        };
        let node = self.archive.cells[cid].node as usize;
        let inputs = held.unwrap_or_else(|| self.archive.path(node));
        if inputs.is_empty() {
            return Ok(false);
        }
        self.archive.restore(&mut self.coord_game, 0)?;
        let mut sts = Vec::with_capacity(inputs.len());
        for (t, &pad) in inputs.iter().enumerate() {
            self.coord_game.step_game(pad)?;
            sts.push(read_state(&self.coord_game, t as u32 + 1, self.tree.objects));
        }
        let end_stars = sts.last().map_or(0, |s| s.stars);
        let end_keys = sts.last().map_or(0, |s| s.keys);
        let route = Route::new("live-promoted".to_string(), cid as u32, inputs, &sts, &self.tree);
        drop(sts);
        self.cfg.speed.apply_regime_defaults(AdaptiveRegime::Solved);
        if self.cfg.speed.prop > 0.0 {
            self.archive.keep_kids();
        }
        if let Some(w) = self.cfg.speed.corridor {
            self.archive.corridor = Some(Corridor::new(w, &route.pts));
        }
        let mut sp = Speed::new(route);
        if self.cfg.speed.prop > 0.0 {
            for i in 0..self.archive.cells.len() {
                sp.check_anchors(&self.archive, i as u32, 0);
            }
        }
        self.archive.log.clear();
        self.archive.track = true;
        self.unsolved_prop_queue.clear();
        println!(
            ">>> [adaptive] GOAL REACHED LIVE ({}f, {end_stars}* {end_keys}k) -> promoted to solved regime (prop={:.0}% explore={:.0}% dominated=ON)",
            sp.route.inputs.len(),
            self.cfg.speed.prop * 100.0,
            self.cfg.speed.explore * 100.0,
        );
        self.speed = Some(sp);
        Ok(true)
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
        let end = inputs.len() as u32;
        if end == 0 || !self.trial_active() || !self.in_search_window(end) {
            return self.play_seed_unbounded(inputs);
        }
        let prev = std::mem::replace(&mut self.archive.enforce_stage_barriers, false);
        let result = (|| {
            self.archive.restore(&mut self.coord_game, 0)?;
            let r = play_on_loaded(
                &mut self.coord_game, &self.archive, &self.tree, &self.cfg, 0, 0, 0,
                self.archive.cells[0].p(), false, self.archive.nodes[0].zone, inputs,
                false, true, false, true,
            )?;
            let terminal = r.found.iter().find(|f| f.t + 1 == end as usize).map(|f| {
                (f.key.clone(), crate::archive::is_damaged_tier(f.busy, f.wedges, f.lava_boost))
            });
            let m = self.archive.merge(r);
            self.pending_trial_seed = terminal.and_then(|(key, damaged)| self.archive.find_tier(&key, damaged))
                .filter(|&i| self.archive.cells[i].frames == end);
            self.drain_log();
            self.archive.free_pending();
            Ok(m.changed)
        })();
        self.archive.enforce_stage_barriers = prev;
        result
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
        let r = play_on_loaded(&mut self.coord_game, &self.archive, &self.tree, &self.cfg, src, node, frames, p, false, zone, inputs, false, true, false, false)?;
        let played = r.inputs.len();
        let m = self.archive.merge(r);
        self.drain_log();
        self.archive.free_pending();
        Ok((m.changed, played))
    }

    /// Return an exact input-tree node for a verified Frame-0 prefix, even
    /// when the endpoint aliases a faster bucket.
    fn port_root(&mut self, pads: &[GamePad]) -> Result<u32> {
        use crate::archive::TransplantReplay;
        use objective_scattershot::objectives::coin_clusters::merge_coin_sig;
        let version = obrrt_core::version::current();
        self.archive.restore(&mut self.coord_game, 0)?;
        let mut parent = 0;
        let mut start = 0;
        let mut level = (self.archive.nodes[0].zone >> 8) as u16;
        let (mut sig, mut mask) = (0, 0);
        for (i, &pad) in pads.iter().enumerate() {
            self.coord_game.step_game(pad)?;
            let frames = i as u32 + 1;
            let st = self.coord_game.read(frames, self.tree.objects, version);
            (sig, mask) = merge_coin_sig(level, sig, mask, &st);
            level = st.level;
            let zone = zone(&st);
            let entered = zone != self.archive.nodes[parent].zone;
            if entered || i + 1 == pads.len() {
                let save = (i + 1 == pads.len()).then(|| self.archive.pack_game(&self.coord_game, zone));
                let mut found = Found { zone, save, rng_seed: st.rng_seed, coin_sig: sig, area_mask: mask,
                    coins: st.coins, ..Found::default() };
                parent = self.archive.push_node(&mut found, frames, parent, &pads[start..=i], entered) as usize;
                start = i + 1;
            }
        }
        Ok(parent as u32)
    }

    pub(crate) fn transplant_run(&mut self, manifest: &std::path::Path, rom_digest: &str) -> Result<bool> {
        use crate::archive_port::{RunTree, TransplantSpec, saved_ports};
        let mut spec: TransplantSpec = serde_json::from_slice(&std::fs::read(manifest)?)?;
        let base = manifest.parent().unwrap_or(std::path::Path::new("."));
        let dir = base.join(spec.run);
        obrrt_core::version::check_dir(&dir.to_string_lossy())?;
        let source = RunTree::open_for_port(&dir, self.archive.cold_dir()?)?;
        let prefix = crate::util::load_m64(&base.join(spec.prefix).to_string_lossy())?;
        let new_root = self.port_root(prefix.get(..spec.new_frame as usize)
            .ok_or_else(|| anyhow::anyhow!("transplant new_frame exceeds the prefix movie"))?)?;
        if let Some(gate) = &mut spec.rng_gate {
            gate.lut = base.join(&gate.lut);
        }
        if !self.archive.transplant_subtree(source, spec.old_node, new_root, &self.game_gen,
            Arc::clone(&self.tree), self.cfg.replay_max, spec.rng_gate, rom_digest)? {
            return Ok(false);
        }
        let target = self.archive.ports.as_ref().unwrap().sources.last().unwrap().root.clone();
        for record in saved_ports(&dir)? {
            if record.root.new_root_node == spec.old_node {
                let pending = record.rebase(&dir, &target, self.archive.cold_dir()?)?;
                self.archive.add_port(pending, &self.game_gen, Arc::clone(&self.tree), self.cfg.replay_max)?;
            }
        }
        Ok(true)
    }

    fn restore_ports(&mut self, dir: &std::path::Path) -> Result<()> {
        use crate::archive_port::{RunTree, saved_ports};
        let records = saved_ports(dir)?;
        if records.is_empty() {
            return Ok(());
        }
        let cold_dir = self.archive.cold_dir()?.to_owned();
        let run = RunTree::open(dir)?;
        for record in records {
            let pads = run.path(0, record.root.new_root_node)?
                .ok_or_else(|| anyhow::anyhow!("invalid saved transplant root"))?;
            let node = self.port_root(&pads)?;
            let pending = record.restore(dir, node, &cold_dir)?;
            self.archive.add_port(pending, &self.game_gen, Arc::clone(&self.tree), self.cfg.replay_max)?;
        }
        Ok(())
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
        // Branch points keep a packed save (~100 KB), not a 7.7 MB `SaveState`:
        // a deep tree held hundreds of full states on this stack at once, and
        // the freed peak stayed resident (3.3 GB free heap after load-run).
        struct Frame {
            kids: Vec<usize>,
            next_k: usize,
            save: Option<Box<[u8]>>,
            parent_node: usize,
            pending: Vec<GamePad>,
            frames: u32,
            zone: u32,
            entry_frames: u32,
            entered: bool,
            coin_sig: u16,
            area_mask: u8,
            level: u16,
        }

        self.archive.restore(&mut self.workers[0].game, 0)?;
        let start_zone = self.archive.nodes[0].zone;
        let mut added = 0usize;
        let mut improved = 0usize;
        let mut replayed = 0u64;

        let root_kids = std::mem::take(&mut kids[0]);
        let root_save = (root_kids.len() > 1).then(|| self.archive.pack_game(&self.workers[0].game, start_zone));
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
            coin_sig: 0,
            area_mask: 0,
            level: (start_zone / 256) as u16,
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
            let mut cur_coin_sig = top.coin_sig;
            let mut cur_area_mask = top.area_mask;
            let mut cur_level = top.level;
            let mut cur_pending = top.pending.clone();
            if need_restore && let Some(ref sv) = top.save {
                self.archive.load_packed(&mut self.workers[0].game, sv)?;
            }

            let edge = &records[child].1;
            for &pad in edge {
                self.workers[0].game.step_game(pad)?;
                replayed += 1;
                cur_frames += 1;
                cur_pending.push(pad);
                let st = crate::speed::read_phase_state(&self.workers[0].game, cur_frames, self.tree.objects, obrrt_core::version::current());
                let z = zone(&st);
                if z != cur_zone {
                    cur_entered = true;
                    cur_entry_frames = cur_frames;
                    cur_zone = z;
                }
                let (nsig, namask) = objective_scattershot::objectives::coin_clusters::merge_coin_sig(cur_level, cur_coin_sig, cur_area_mask, &st);
                cur_coin_sig = nsig;
                cur_area_mask = namask;
                cur_level = st.level;
                let mut key = self.tree.key_with_zone_frames(&st, Some(cur_frames - cur_entry_frames));
                if cur_coin_sig != 0 && self.tree.tracks_coins(&st) {
                    or_supply_sig_in_key(&mut key, &self.tree, cur_coin_sig);
                }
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
                        .then(|| self.archive.pack_game(&self.workers[0].game, z));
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
                        coin_sig: cur_coin_sig,
                        area_mask: cur_area_mask,
                        coins: st.coins as i16,
                        star_bits: st.collected(),
                        caps: (st.save_flags & 0x0E) as u8,
                        ttc_speed: st.ttc_speed,
                        act: st.act,
                        rng_seed: st.rng_seed,
                        gt_phase: (st.global_timer / 15) as u16,
                        fight_phase: crate::speed::FightPhase::read(&st, obrrt_core::version::current()),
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
                let csave = (ckids.len() > 1).then(|| self.archive.pack_game(&self.workers[0].game, cur_zone));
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
                    coin_sig: cur_coin_sig,
                    area_mask: cur_area_mask,
                    level: cur_level,
                });
            }
        }
        let dir_path = std::path::Path::new(dir);
        self.archive.import_cold_backups(dir_path, &cells_txt)?;
        self.restore_ports(dir_path)?;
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
        self.cfg.speed.apply_regime_defaults(crate::speed::AdaptiveRegime::Solved);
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
        self.cfg.speed.apply_regime_defaults(crate::speed::AdaptiveRegime::Solved);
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
            // anchor arrival of the target .m64.
            if self.cfg.speed.prop > 0.0
                && let Some(sp) = self.speed.as_mut()
            {
                for cid in 0..self.archive.cells.len() {
                    sp.check_anchors(&self.archive, cid as u32, 0);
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

    /// Build and stage the target-ROM incumbent `Route` into `self.speed` without
    /// mutating `AdaptiveRegime` defaults, so a subsequent `attach_human_guide()`
    /// preserves `sp.incumbent` and enables pose-matched time-shifted `prop`
    /// alongside `--guide-m64`.
    pub fn attach_incumbent_route(&mut self, source: &str, inputs: &[GamePad]) -> Result<()> {
        use crate::speed::{Route, Speed};
        anyhow::ensure!(!inputs.is_empty(), "{source}: empty .m64");
        let game = &mut self.workers[0].game;
        self.archive.restore(game, 0)?;
        let mut sts = Vec::with_capacity(inputs.len());
        for (t, &pad) in inputs.iter().enumerate() {
            game.step_game(pad)?;
            sts.push(read_state(game, t as u32 + 1, self.tree.objects));
        }
        let route = Route::new(source.to_string(), 0, inputs.to_vec(), &sts, &self.tree);
        self.speed = Some(Speed::new(route));
        Ok(())
    }

    /// Attach an external human guide (`--guide-m64` / `--guide-rom`, possibly
    /// from another ROM version or global star/frame offset) WITHOUT inserting
    /// any guide states into `self.archive`! Pre-aligned archive cells in the
    /// active window are immediately queued for automatic cross-game segment grafting.
    pub fn attach_human_guide(
        &mut self,
        source: &str,
        inputs: Vec<GamePad>,
        sts: &[St],
        guide_from: u32,
        guide_to: u32,
        guide_version: obrrt_core::Version,
    ) -> Result<()> {
        use crate::speed::{Corridor, Route, Speed};
        anyhow::ensure!(
            self.tree.insts[0].kind == "Root",
            "human-guide speedup mode needs an Atlas whose facet 0 is a Root"
        );
        anyhow::ensure!(!inputs.is_empty() && inputs.len() == sts.len(), "{source}: empty or mismatched guide slice");
        let route = Route::from_guide_for_version(source.to_string(), inputs, sts, &self.tree, guide_from..guide_to, guide_version);
        self.cfg.speed.apply_regime_defaults(crate::speed::AdaptiveRegime::Guide);
        if self.cfg.speed.prop > 0.0 {
            self.archive.keep_kids();
        }
        if let Some(w) = self.cfg.speed.corridor {
            self.archive.corridor = Some(Corridor::new_guide(w, &route.pts));
        }
        self.archive.log.clear();
        self.archive.track = true;
        let prev_incumbent = self
            .speed
            .as_ref()
            .and_then(|s| s.incumbent_route().cloned());
        let mut sp = Speed::new(route);
        sp.incumbent = prev_incumbent;
        if self.cfg.speed.prop > 0.0 {
            for cid in 0..self.archive.cells.len() {
                sp.check_guide_graft(&self.archive, cid as u32, self.cfg.speed.from_frame, self.cfg.speed.to_frame);
                sp.check_pose_prop(&self.archive, cid as u32, self.cfg.speed.from_frame, self.cfg.speed.to_frame);
            }
        }
        let queued = sp.guide_graft_queue_len();
        self.speed = Some(sp);
        if self.cfg.speed.prop > 0.0 && queued > 0 {
            self.propagate_bounded(8, 0)?;
        }
        let sp_ref = self.speed.as_ref().unwrap();
        let adh = sp_ref.human_adherence(&self.archive, self.cfg.speed.from_frame, self.cfg.speed.to_frame);
        let p = &sp_ref.prop;
        println!(
            "guide-m64 ({guide_version} -> {}): {source} [{guide_from}..{guide_to}] ({}f) | archive={} buckets | initial grafts={}/{queued} (max={}f, +{} cells) | within_500u={:.1}% med={:.0}u max_hf={}/{}",
            obrrt_core::version::current(),
            sp_ref.route.pts.len(),
            self.archive.cells.len(),
            p.guide_grafts_hit,
            p.guide_graft_max_span,
            p.guide_graft_cells,
            adh.pct_within_500u,
            adh.median_dist,
            adh.max_human_frame,
            guide_to,
        );
        Ok(())
    }

    /// Formatted `human_path_adherence` diagnostic line when `--guide-m64` is active.
    pub fn human_adherence_line(&self) -> Option<String> {
        let sp = self.speed.as_ref()?;
        if !sp.route.guide_mode {
            return None;
        }
        let h = sp.human_adherence(&self.archive, self.cfg.speed.from_frame, self.cfg.speed.to_frame);
        let p = &sp.prop;
        Some(format!(
            "human_path_adherence: within_500u={:.1}% ({}/{}) median_dist={:.1}u max_human_frame={}/{} | auto_grafts={}/{} max_span={}f (+{} cells)",
            h.pct_within_500u,
            h.within_500u,
            h.matched_cells,
            h.median_dist,
            h.max_human_frame,
            h.guide_to,
            p.guide_grafts_hit,
            p.guide_grafts_tried,
            p.guide_graft_max_span,
            p.guide_graft_cells,
        ))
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
        let cold_dir = self.archive.cold_dir().ok().map(std::path::Path::to_owned);
        let mut ports = self.archive.ports.take();
        let roots: Vec<_> = ports.iter().flat_map(|p| p.sources.iter())
            .map(|src| self.archive.path(src.root.new_root_node as usize)).collect();
        self.archive = self.archive.fresh_like(&power_on, &ref_save, self.tree.key(&st0), zone(&st0));
        if let Some(dir) = &cold_dir {
            self.archive.enable_cold_storage(dir)?;
        }
        self.speed = None;
        self.pending_trial_seed = None;
        self.cfg.speed.from_frame = from_frame;
        self.cfg.speed.to_frame = to_frame;
        self.pipe_m64(source, full_pads)?;
        if let Some(ports) = &mut ports {
            for (src, pads) in ports.sources.iter_mut().zip(roots) {
                src.root.new_root_node = self.port_root(&pads)?;
            }
        }
        self.archive.ports = ports;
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

    fn trial_active(&self) -> bool {
        self.archive.trial_from > 0 || self.archive.trial_goal.is_some()
    }

    fn in_search_window(&self, frames: u32) -> bool {
        self.archive.in_search_window(frames, self.cfg.speed.from_frame, self.cfg.speed.to_frame)
    }

    fn can_propagate_from(&self, cell: u32) -> bool {
        let c = &self.archive.cells[cell as usize];
        self.in_search_window(c.frames) && !c.dominated
    }

    fn propagation_in_window(&self, cell: u32) -> bool {
        // Existing full-route cascades may propagate beyond the speed focus
        // when there is no trial. Guide grafts always use the local window.
        !self.trial_active() && self.speed.as_ref().is_none_or(|sp| !sp.route.guide_mode)
            || self.can_propagate_from(cell)
    }

    /// The base cell of the next expansion.
    fn select(&mut self, explore: bool) -> Option<usize> {
        if let Some(seed) = self.pending_trial_seed.take()
            && self.can_propagate_from(seed as u32)
        {
            return Some(seed);
        }
        let pending = self.archive.ports.as_ref().is_some_and(crate::archive_port::Ports::has_pending);
        let touched = pending && self.rng.random_bool(0.15);
        if touched && let Some(cell) = self.select_port() {
            return Some(cell);
        }
        let (from, to) = (self.cfg.speed.from_frame, self.cfg.speed.to_frame);
        let cell = match &self.speed {
            Some(sp) if explore => sp.select_explore(&self.archive, &mut self.rng, from, to),
            Some(sp) if self.cfg.speed.select_route => sp.select(&self.archive, &mut self.rng, from, to),
            _ if self.trial_active() => {
                self.archive.select_trial(&mut self.rng, self.cfg.candidates, self.cfg.frontier_bias, from, to)
            }
            _ => Some(self.archive.select_with_frontier(&mut self.rng, self.cfg.candidates, self.cfg.frontier_bias)),
        };
        cell.or_else(|| (pending && !touched).then(|| self.select_port()).flatten())
    }

    fn select_port(&mut self) -> Option<usize> {
        let cell = match self.archive.sample_port() {
            Ok(cell) => cell,
            Err(error) => {
                self.archive.note_cold_error(error);
                None
            }
        };
        self.drain_log();
        cell.filter(|&cell| self.can_propagate_from(cell as u32))
    }

    /// Speed mode: takes the replacements (and additions, with `old == u32::MAX`)
    /// logged since the last call; checks for faster `ZoneEntry` arrivals to
    /// trigger full suffix cascades, notes replaced cells as recent, and queues
    /// single-node child grafts.
    fn drain_log(&mut self) {
        self.drain_log_from(0);
    }

    fn drain_log_from(&mut self, min_aid: usize) {
        let prop = self.cfg.speed.prop > 0.0;
        let Some(sp) = self.speed.as_mut() else {
            // Unsolved Explore regime: capture single-node child grafts for light
            // subtree propagation (~10–15% frame budget, dominated() OFF).
            let entries = std::mem::take(&mut self.archive.log);
            if prop {
                for (cell, old) in entries {
                    if old != u32::MAX {
                        for &c in self.archive.kids(old as usize) {
                            if self.unsolved_prop_queue.len() >= 1024 {
                                self.unsolved_prop_queue.pop_front();
                            }
                            self.unsolved_prop_queue.push_back((cell, c));
                        }
                    }
                }
            }
            return;
        };
        let from_f = self.cfg.speed.from_frame;
        let to_f = self.cfg.speed.to_frame;
        for (cell, old) in std::mem::take(&mut self.archive.log) {
            if prop {
                if sp.route.guide_mode {
                    sp.check_guide_graft(&self.archive, cell, from_f, to_f);
                } else {
                    sp.check_anchors(&self.archive, cell, min_aid);
                }
                sp.check_pose_prop(&self.archive, cell, from_f, to_f);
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

    /// Automatic cross-game human segment grafter (`--guide-m64`): replays up to
    /// `max_frames` downstream human inputs from `src` starting at guide index
    /// `start_idx` with closed-loop inverse tracking (`inverse_step_pad`), US/JP
    /// dialog/load auto-sync, and up to 4 zero-GA analytical inverse rejoins!
    fn play_guide_graft(&mut self, src: usize, start_idx: usize, wait: usize, max_frames: usize) -> Result<(Rollout, usize)> {
        struct PropCheckpoint {
            save: SaveState,
            j: usize,
            inputs_len: usize,
            found_len: usize,
            frame: u32,
            coin_sig: u16,
            area_mask: u8,
            prev_level: u16,
            prev: u32,
            entered: bool,
            entry_frames: u32,
            replay: u32,
            chained: usize,
        }

        let route = self.speed.as_ref().unwrap().route.clone();
        let max_frames = max_frames.min(crate::speed::PROP_HOP_MAX_SPAN);
        let last = route.pts.len().saturating_sub(1).min(route.inputs.len().saturating_sub(1));
        let cell_frames = self.archive.cells[src].frames;
        let cell_p = self.archive.cells[src].p();
        let node = self.archive.cells[src].node as usize;
        let start_zone = self.archive.nodes[node].zone;
        let mut entry_frames = self.archive.entry_frames(node);
        let (mut prev_level, mut coin_sig, mut area_mask) = (
            (start_zone / 256) as u16,
            self.archive.nodes[node].coin_sig,
            self.archive.nodes[node].area_mask,
        );
        let (mut replay, mut chained) = (self.archive.nodes[node].replay, 0usize);
        let game = &mut self.coord_game;
        self.archive.restore(game, node)?;
        let version = obrrt_core::version::current();
        let start_st = read_state(game, cell_frames, false);
        let start_alive = start_st.level != 1 && start_st.alive() && !is_death_action(start_st.action);
        let start_lives = start_st.lives;
        let mut inputs = Vec::with_capacity(wait + max_frames.min(last.saturating_sub(start_idx)));
        let (mut found, mut seen, mut prev, mut entered) = (Vec::new(), HashSet::new(), start_zone, false);
        let mut j = start_idx.min(last);
        let mut off_streak = 0usize;
        let mut zone_streak = 0usize;
        let mut sync_hold = 0u32;
        let mut cur_st = start_st.clone();
        let good_dist = 140.0f32;
        let max_rejoins = 4usize;
        let mut rejoins = 0usize;
        let mut inv_rejoins_tried = 0u64;
        let mut inv_rejoins_hit = 0u64;
        let mut rejoin_sim_frames = 0u64;
        let mut dom = crate::speed::DominanceTracker::default();
        let mut dom_cutoffs = 0u64;
        let mut cp: Option<PropCheckpoint> = None;

        macro_rules! record_state {
            ($game:expr, $st:expr, $step_t:expr, $frames:expr) => {{
                let z = zone(&$st);
                if z != prev {
                    entered = true;
                    entry_frames = $frames;
                    prev = z;
                }
                let admitted = self.archive.admits(&$st);
                let mut key = self.tree.key(&$st);
                if coin_sig != 0 && self.tree.tracks_coins(&$st) {
                    or_supply_sig_in_key(&mut key, &self.tree, coin_sig);
                }
                let group = self.tree.group(&$st);
                let st_busy = self.tree.busy(&$st);
                let st_wedges = $st.wedges().clamp(0, 8) as u8;
                let st_lava = $st.action == obrrt_core::ACT_LAVA_BOOST;
                let st_damaged = crate::archive::is_damaged_tier(st_busy, st_wedges, st_lava);
                if self.archive.wanted_tier(&key, $frames, st_damaged)
                    && admitted
                    && self.archive.admits_time(group, $frames, entry_frames)
                    && seen.insert((key.clone(), st_damaged))
                {
                    replay += ($step_t + 1 - chained) as u32;
                    chained = $step_t + 1;
                    let save = (replay > self.cfg.replay_max).then(|| self.archive.pack_game($game, z));
                    if save.is_some() {
                        replay = 0;
                    }
                    let pos = $st.pos.map(|v| v.clamp(i16::MIN as f32, i16::MAX as f32) as i16);
                    found.push(Found {
                        key,
                        t: $step_t,
                        save,
                        group,
                        busy: st_busy,
                        zone: z,
                        entered,
                        pos,
                        wedges: st_wedges,
                        lava_boost: st_lava,
                        coin_sig,
                        area_mask,
                        coins: $st.coins as i16,
                        star_bits: $st.collected(),
                        caps: ($st.save_flags & 0x0E) as u8,
                        ttc_speed: $st.ttc_speed,
                        act: $st.act,
                        rng_seed: $st.rng_seed,
                        gt_phase: ($st.global_timer / 15) as u16,
                        fight_phase: crate::speed::FightPhase::read(&$st, version),
                    });
                    entered = false;
                    true
                } else {
                    false
                }
            }};
        }

        // Play initial micro-wait idle frames.
        let mut wait_ok = true;
        for _ in 0..wait {
            let step_t = inputs.len();
            let pad = self.cfg.buttons.apply(GamePad::new(0, 0, 0));
            inputs.push(pad);
            if game.step_game(pad).is_err() {
                inputs.truncate(step_t);
                wait_ok = false;
                break;
            }
            let frames = cell_frames + step_t as u32 + 1;
            let st = crate::speed::read_phase_state(game, frames, self.tree.objects, version);
            let (nsig, namask) = objective_scattershot::objectives::coin_clusters::merge_coin_sig(
                prev_level, coin_sig, area_mask, &st,
            );
            coin_sig = nsig;
            area_mask = namask;
            prev_level = st.level;
            let gained_star_or_cap = st.stars > start_st.stars
                || ((st.save_flags & 0x0E) & !(start_st.save_flags & 0x0E)) != 0;
            let died = start_alive
                && (!st.alive()
                    || ((st.lives < start_lives || is_death_action(st.action))
                        && (st.lives < 1 || !gained_star_or_cap)));
            if died {
                inputs.truncate(step_t);
                wait_ok = false;
                break;
            }
            record_state!(game, st, step_t, frames);
            cur_st = st;
        }

        if wait_ok && cur_st.controllable() && !cur_st.modal() && j <= last {
            let z = zone(&cur_st);
            let rp = &route.pts[j];
            let dx = cur_st.pos[0] - rp.pos[0];
            let dy = cur_st.pos[1] - rp.pos[1];
            let dz = cur_st.pos[2] - rp.pos[2];
            if rp.phase.0 == z && dx * dx + dy * dy + dz * dz <= good_dist * good_dist {
                cp = Some(PropCheckpoint {
                    save: game.save_state(),
                    j,
                    inputs_len: inputs.len(),
                    found_len: found.len(),
                    frame: cell_frames + inputs.len() as u32,
                    coin_sig,
                    area_mask,
                    prev_level,
                    prev,
                    entered,
                    entry_frames,
                    replay,
                    chained,
                });
            }
        }

        let max_total = wait + max_frames;
        let max_iters = max_frames + 256;
        let mut iters = 0usize;
        while wait_ok && j < last && inputs.len() < max_total && iters < max_iters {
            iters += 1;
            let cur_ctrl = cur_st.controllable() && !cur_st.modal();
            if cur_ctrl && !route.pts[j].controllable {
                let cz = zone(&cur_st);
                let scan_hi = (j + 45).min(last);
                if let Some(k) = (j + 1..=scan_hi).find(|&k| route.pts[k].controllable && route.pts[k].phase.0 == cz) {
                    j = k;
                    sync_hold = 0;
                }
            } else if !cur_ctrl && route.pts[j].controllable && sync_hold < 30 {
                sync_hold += 1;
                let step_t = inputs.len();
                let pad = self.cfg.buttons.apply(if cur_st.in_dialog() || cur_st.menu_mode >= 0 || cur_st.act_select {
                    if ((cell_frames + step_t as u32) & 1) == 0 {
                        GamePad::new(obrrt_core::buttons::A_BUTTON, 0, 0)
                    } else {
                        GamePad::new(0, 0, 0)
                    }
                } else {
                    GamePad::new(0, 0, 0)
                });
                inputs.push(pad);
                if game.step_game(pad).is_err() {
                    inputs.truncate(step_t);
                    break;
                }
                let frames = cell_frames + step_t as u32 + 1;
                cur_st = crate::speed::read_phase_state(game, frames, self.tree.objects, version);
                continue;
            } else {
                sync_hold = 0;
            }
            if j >= last {
                break;
            }
            let step_t = inputs.len();
            let pad = crate::speed::inverse_step_pad(&cur_st, &route, j, last, &self.cfg);
            j += 1;
            inputs.push(pad);
            if game.step_game(pad).is_err() {
                inputs.truncate(step_t);
                break;
            }
            let frames = cell_frames + step_t as u32 + 1;
            let st = crate::speed::read_phase_state(game, frames, self.tree.objects, version);
            let z = zone(&st);
            let (nsig, namask) = objective_scattershot::objectives::coin_clusters::merge_coin_sig(
                prev_level, coin_sig, area_mask, &st,
            );
            coin_sig = nsig;
            area_mask = namask;
            prev_level = st.level;

            let coin_bad = self.archive.enforce_stage_barriers
                && st.controllable()
                && !st.act_select
                && self.tree.tracks_coins(&st)
                && !objective_scattershot::objectives::coin_clusters::is_coin_feasible(&st, coin_sig);
            let gained_star_or_cap = st.stars > start_st.stars
                || ((st.save_flags & 0x0E) & !(start_st.save_flags & 0x0E)) != 0;
            let died = start_alive
                && (!st.alive()
                    || ((st.lives < start_lives || is_death_action(st.action))
                        && (st.lives < 1 || !gained_star_or_cap)));
            let early_non_100c = self.archive.enforce_stage_barriers
                && self.tree.require_100c_first(&start_st)
                && (1..=15).contains(&start_st.course)
                && !start_st.has_star(start_st.course, 6)
                && st.stars > start_st.stars
                && !st.has_star(start_st.course, 6);

            let mut hard_abort = coin_bad || died || early_non_100c;
            let mut want_rejoin = hard_abort;
            if !hard_abort && st.controllable() {
                let rp = &route.pts[j];
                if rp.phase.0 != z {
                    zone_streak += 1;
                    if zone_streak >= 45 {
                        hard_abort = true;
                        want_rejoin = true;
                    }
                } else {
                    zone_streak = 0;
                    let dx = st.pos[0] - rp.pos[0];
                    let dy = st.pos[1] - rp.pos[1];
                    let dz = st.pos[2] - rp.pos[2];
                    let d2 = dx * dx + dy * dy + dz * dz;
                    let is_fast_air = (st.action & 0x01C0) == 0x0080 || (st.mario_flags & 0x02) != 0;
                    let lim = if is_fast_air { 650.0 } else { 480.0 };
                    if d2 > lim * lim {
                        off_streak += 1;
                        if off_streak >= 35 {
                            hard_abort = true;
                            want_rejoin = true;
                        } else if off_streak == 16 {
                            want_rejoin = true;
                        }
                    } else {
                        off_streak = 0;
                        if d2 <= good_dist * good_dist
                            && !st.modal()
                            && cp.as_ref().is_none_or(|c| j >= c.j + 4)
                        {
                            // Record state before checkpointing so found_len includes this frame.
                            let recorded = record_state!(game, st, step_t, frames);
                            cp = Some(PropCheckpoint {
                                save: game.save_state(),
                                j,
                                inputs_len: inputs.len(),
                                found_len: found.len(),
                                frame: frames,
                                coin_sig,
                                area_mask,
                                prev_level,
                                prev,
                                entered,
                                entry_frames,
                                replay,
                                chained,
                            });
                            cur_st = st;
                            if dom.step(cur_st.controllable() && !cur_st.modal(), recorded, false) {
                                dom_cutoffs += 1;
                                break;
                            }
                            continue;
                        }
                    }
                }
            }

            if want_rejoin && rejoins < max_rejoins && let Some(ref c) = cp {
                let pre_rejoin_save = (!hard_abort).then(|| game.save_state());
                inv_rejoins_tried += 1;
                if let Some((bridge, matched_k, _)) = crate::speed::try_analytical_rejoin(
                    game,
                    &self.tree,
                    &route,
                    &self.cfg,
                    &c.save,
                    c.frame,
                    c.j,
                    j,
                    last,
                    good_dist,
                    c.coin_sig,
                    c.area_mask,
                    self.archive.enforce_stage_barriers,
                    None,
                    &mut rejoin_sim_frames,
                ) {
                    inv_rejoins_hit += 1;
                    rejoins += 1;
                    inputs.truncate(c.inputs_len);
                    for f in found.drain(c.found_len..) {
                        seen.remove(&(f.key, crate::archive::is_damaged_tier(f.busy, f.wedges, f.lava_boost)));
                    }
                    coin_sig = c.coin_sig;
                    area_mask = c.area_mask;
                    prev_level = c.prev_level;
                    prev = c.prev;
                    entered = c.entered;
                    entry_frames = c.entry_frames;
                    replay = c.replay;
                    chained = c.chained;
                    game.load_state(&c.save)?;
                    let mut b_st = cur_st.clone();
                    for bpad in bridge {
                        let bt = inputs.len();
                        inputs.push(bpad);
                        game.step_game(bpad)?;
                        let bfr = cell_frames + bt as u32 + 1;
                        b_st = crate::speed::read_phase_state(game, bfr, self.tree.objects, version);
                        let (nsig, namask) = objective_scattershot::objectives::coin_clusters::merge_coin_sig(
                            prev_level, coin_sig, area_mask, &b_st,
                        );
                        coin_sig = nsig;
                        area_mask = namask;
                        prev_level = b_st.level;
                        record_state!(game, b_st, bt, bfr);
                    }
                    j = matched_k;
                    cur_st = b_st;
                    off_streak = 0;
                    zone_streak = 0;
                    dom.reset_grace();
                    cp = Some(PropCheckpoint {
                        save: game.save_state(),
                        j,
                        inputs_len: inputs.len(),
                        found_len: found.len(),
                        frame: cell_frames + inputs.len() as u32,
                        coin_sig,
                        area_mask,
                        prev_level,
                        prev,
                        entered,
                        entry_frames,
                        replay,
                        chained,
                    });
                    continue;
                } else if let Some(ref pre) = pre_rejoin_save {
                    rejoins += 1;
                    let _ = game.load_state(pre);
                }
            }

            if hard_abort {
                inputs.truncate(step_t);
                break;
            }
            let recorded = record_state!(game, st, step_t, frames);
            cur_st = st;
            if dom.step(cur_st.controllable() && !cur_st.modal(), recorded, false) {
                dom_cutoffs += 1;
                break;
            }
        }

        let span = j.saturating_sub(start_idx);
        self.frames += rejoin_sim_frames;
        if let Some(sp) = self.speed.as_mut() {
            sp.prop.frames += rejoin_sim_frames;
            sp.prop.inverse_rejoins_tried += inv_rejoins_tried;
            sp.prop.inverse_rejoins_hit += inv_rejoins_hit;
            sp.prop.inverse_prop_tried += 1;
            sp.prop.dominance_cutoffs += dom_cutoffs;
            if inv_rejoins_hit > 0 || span >= 45 {
                sp.prop.inverse_prop_hit += 1;
            }
            if span as u32 > sp.prop.inverse_prop_max_span {
                sp.prop.inverse_prop_max_span = span as u32;
            }
        }
        Ok((Rollout { src, node, frames: cell_frames, p: cell_p, inputs, found }, span))
    }

    /// Replays a route suffix from `cell` (with optional `prefix` inputs — idle wait
    /// frames or a short soft-funnel GA bridge — AND closed-loop inverse tracking +
    /// up to 4 zero-GA analytical inverse rejoins!), stopping early if Mario dies or
    /// drifts outside the route track for 45 consecutive controllable frames.
    fn play_suffix(&mut self, src: usize, e_idx: usize, suffix: &[GamePad], prefix: &[GamePad]) -> Result<Rollout> {
        self.play_suffix_on_route(src, e_idx, suffix, prefix, None)
    }

    fn play_suffix_on_route(
        &mut self,
        src: usize,
        e_idx: usize,
        suffix: &[GamePad],
        prefix: &[GamePad],
        route_override: Option<&crate::speed::Route>,
    ) -> Result<Rollout> {
        struct PropCheckpoint {
            save: SaveState,
            j: usize,
            inputs_len: usize,
            found_len: usize,
            frame: u32,
            coin_sig: u16,
            area_mask: u8,
            prev_level: u16,
            prev: u32,
            entered: bool,
            entry_frames: u32,
            replay: u32,
            chained: usize,
        }

        let speed_route_arc = if route_override.is_none() {
            self.speed.as_ref().map(|sp| sp.route.clone())
        } else {
            None
        };
        let route_ref: Option<&crate::speed::Route> =
            route_override.or_else(|| speed_route_arc.as_deref());

        let cell_frames = self.archive.cells[src].frames;
        let cell_p = self.archive.cells[src].p();
        let node = self.archive.cells[src].node as usize;
        let start_zone = self.archive.nodes[node].zone;
        let mut entry_frames = self.archive.entry_frames(node);
        let (mut prev_level, mut coin_sig, mut area_mask) = (
            (start_zone / 256) as u16,
            self.archive.nodes[node].coin_sig,
            self.archive.nodes[node].area_mask,
        );
        let (mut replay, mut chained) = (self.archive.nodes[node].replay, 0usize);
        let game = &mut self.coord_game;
        self.archive.restore(game, node)?;
        let version = obrrt_core::version::current();
        let start_st = read_state(game, cell_frames, false);
        let start_alive = start_st.level != 1 && start_st.alive() && !is_death_action(start_st.action);
        let start_lives = start_st.lives;
        let pre_len = prefix.len();
        let mut inputs = Vec::with_capacity(pre_len + suffix.len());
        let (mut found, mut seen, mut prev, mut entered) = (Vec::new(), HashSet::new(), start_zone, false);
        let mut cur_st = start_st.clone();
        let mut off_streak = 0usize;
        let mut ref_off_streak = 0usize;
        let mut ref_zone_streak = 0usize;
        let max_rejoins = 4usize;
        let mut rejoins = 0usize;
        let mut inv_rejoins_tried = 0u64;
        let mut inv_rejoins_hit = 0u64;
        let mut rejoin_sim_frames = 0u64;
        let mut dom = crate::speed::DominanceTracker::default();
        let mut dom_cutoffs = 0u64;
        let mut cp: Option<PropCheckpoint> = None;

        macro_rules! record_state {
            ($game:expr, $st:expr, $step_t:expr, $frames:expr, $admitted:expr) => {{
                let z = zone(&$st);
                if z != prev {
                    entered = true;
                    entry_frames = $frames;
                    prev = z;
                }
                let mut key = self.tree.key(&$st);
                if coin_sig != 0 && self.tree.tracks_coins(&$st) {
                    or_supply_sig_in_key(&mut key, &self.tree, coin_sig);
                }
                let group = self.tree.group(&$st);
                let st_busy = self.tree.busy(&$st);
                let st_wedges = $st.wedges().clamp(0, 8) as u8;
                let st_lava = $st.action == obrrt_core::ACT_LAVA_BOOST;
                let st_damaged = crate::archive::is_damaged_tier(st_busy, st_wedges, st_lava);
                if self.archive.wanted_tier(&key, $frames, st_damaged)
                    && $admitted
                    && self.archive.admits_time(group, $frames, entry_frames)
                    && seen.insert((key.clone(), st_damaged))
                {
                    replay += ($step_t + 1 - chained) as u32;
                    chained = $step_t + 1;
                    let save = (replay > self.cfg.replay_max).then(|| self.archive.pack_game($game, z));
                    if save.is_some() {
                        replay = 0;
                    }
                    let pos = $st.pos.map(|v| v.clamp(i16::MIN as f32, i16::MAX as f32) as i16);
                    found.push(Found {
                        key,
                        t: $step_t,
                        save,
                        group,
                        busy: st_busy,
                        zone: z,
                        entered,
                        pos,
                        wedges: st_wedges,
                        lava_boost: st_lava,
                        coin_sig,
                        area_mask,
                        coins: $st.coins as i16,
                        star_bits: $st.collected(),
                        caps: ($st.save_flags & 0x0E) as u8,
                        ttc_speed: $st.ttc_speed,
                        act: $st.act,
                        rng_seed: $st.rng_seed,
                        gt_phase: ($st.global_timer / 15) as u16,
                        fight_phase: crate::speed::FightPhase::read(&$st, version),
                    });
                    entered = false;
                    true
                } else {
                    false
                }
            }};
        }

        // 1. Play prefix (idle waits or soft-funnel bridge) verbatim.
        let mut prefix_ok = true;
        for &raw in prefix {
            let step_t = inputs.len();
            let pad = self.cfg.buttons.apply(raw);
            inputs.push(pad);
            if game.step_game(pad).is_err() {
                inputs.truncate(step_t);
                prefix_ok = false;
                break;
            }
            let frames = cell_frames + step_t as u32 + 1;
            let st = crate::speed::read_phase_state(game, frames, self.tree.objects, version);
            let (nsig, namask) = objective_scattershot::objectives::coin_clusters::merge_coin_sig(
                prev_level, coin_sig, area_mask, &st,
            );
            coin_sig = nsig;
            area_mask = namask;
            prev_level = st.level;
            let coin_bad = self.archive.enforce_stage_barriers
                && st.controllable()
                && !st.act_select
                && self.tree.tracks_coins(&st)
                && !objective_scattershot::objectives::coin_clusters::is_coin_feasible(&st, coin_sig);
            let gained_star_or_cap = st.stars > start_st.stars
                || ((st.save_flags & 0x0E) & !(start_st.save_flags & 0x0E)) != 0;
            let died = start_alive
                && (!st.alive()
                    || ((st.lives < start_lives || is_death_action(st.action))
                        && (st.lives < 1 || !gained_star_or_cap)));
            let early_non_100c = self.archive.enforce_stage_barriers
                && self.tree.require_100c_first(&start_st)
                && (1..=15).contains(&start_st.course)
                && !start_st.has_star(start_st.course, 6)
                && st.stars > start_st.stars
                && !st.has_star(start_st.course, 6);
            if coin_bad || died || early_non_100c {
                inputs.truncate(step_t);
                prefix_ok = false;
                break;
            }
            let admitted = self.archive.admits(&st);
            record_state!(game, st, step_t, frames, admitted);
            cur_st = st;
        }

        // 2. Play suffix with Tier-A closed-loop inverse tracking + Tier-B analytical rejoins,
        //    bounded by the per-hop horizon cap (`PROP_HOP_MAX_SPAN = 900`) and dominance early-cutoff.
        let mut r_idx = e_idx;
        let hop_end = e_idx.saturating_add(crate::speed::PROP_HOP_MAX_SPAN);
        let last = route_ref.map_or((e_idx + suffix.len()).min(hop_end), |r| {
            (e_idx + suffix.len())
                .min(hop_end)
                .min(r.pts.len().saturating_sub(1))
                .min(r.inputs.len().saturating_sub(1))
        });
        let good_dist = route_ref.map_or(96.0f32, |r| if r.guide_mode { 140.0 } else { 96.0 });
        let off_dist = route_ref.map_or(200.0f32, |r| if r.guide_mode { 260.0 } else { 200.0 });

        if prefix_ok
            && let Some(r) = route_ref
            && r_idx <= last
            && cur_st.controllable()
            && !cur_st.modal()
        {
            let rp = &r.pts[r_idx];
            let dx = cur_st.pos[0] - rp.pos[0];
            let dy = cur_st.pos[1] - rp.pos[1];
            let dz = cur_st.pos[2] - rp.pos[2];
            if rp.phase.0 == zone(&cur_st) && dx * dx + dy * dy + dz * dz <= good_dist * good_dist {
                cp = Some(PropCheckpoint {
                    save: game.save_state(),
                    j: r_idx,
                    inputs_len: inputs.len(),
                    found_len: found.len(),
                    frame: cell_frames + inputs.len() as u32,
                    coin_sig,
                    area_mask,
                    prev_level,
                    prev,
                    entered,
                    entry_frames,
                    replay,
                    chained,
                });
            }
        }

        let max_total = pre_len + suffix.len() + 256;
        let max_iters = suffix.len() + 512;
        let mut iters = 0usize;
        while prefix_ok && r_idx < last && inputs.len() < max_total && iters < max_iters {
            iters += 1;
            let step_t = inputs.len();
            let pad = if let Some(r) = route_ref {
                crate::speed::inverse_step_pad(&cur_st, r, r_idx, last, &self.cfg)
            } else {
                let si = r_idx - e_idx;
                self.cfg.buttons.apply(suffix[si])
            };
            r_idx += 1;
            inputs.push(pad);
            if game.step_game(pad).is_err() {
                inputs.truncate(step_t);
                break;
            }
            let frames = cell_frames + step_t as u32 + 1;
            let st = crate::speed::read_phase_state(game, frames, self.tree.objects, version);
            let z = zone(&st);
            let (nsig, namask) = objective_scattershot::objectives::coin_clusters::merge_coin_sig(
                prev_level, coin_sig, area_mask, &st,
            );
            coin_sig = nsig;
            area_mask = namask;
            prev_level = st.level;
            let coin_bad = self.archive.enforce_stage_barriers
                && st.controllable()
                && !st.act_select
                && self.tree.tracks_coins(&st)
                && !objective_scattershot::objectives::coin_clusters::is_coin_feasible(&st, coin_sig);
            let gained_star_or_cap = st.stars > start_st.stars
                || ((st.save_flags & 0x0E) & !(start_st.save_flags & 0x0E)) != 0;
            let died = start_alive
                && (!st.alive()
                    || ((st.lives < start_lives || is_death_action(st.action))
                        && (st.lives < 1 || !gained_star_or_cap)));
            let early_non_100c = self.archive.enforce_stage_barriers
                && self.tree.require_100c_first(&start_st)
                && (1..=15).contains(&start_st.course)
                && !start_st.has_star(start_st.course, 6)
                && st.stars > start_st.stars
                && !st.has_star(start_st.course, 6);
            let admitted = self.archive.admits(&st);
            let on_track = if self.archive.corridor.is_some() {
                admitted
            } else if let Some(r) = route_ref {
                let near_ref = r_idx < r.pts.len() && {
                    let rp = &r.pts[r_idx];
                    let dx = st.pos[0] - rp.pos[0];
                    let dy = st.pos[1] - rp.pos[1];
                    let dz = st.pos[2] - rp.pos[2];
                    rp.phase.0 == z && (dx * dx + dy * dy + dz * dz) <= 600.0 * 600.0
                };
                near_ref
                    || r.has_place(z, st.stars, st.keys)
                    || r.index_of(&self.tree.key(&st)).is_some()
            } else {
                true
            };
            let mut hard_abort = coin_bad || died || early_non_100c;
            if !hard_abort && st.controllable() {
                if on_track {
                    off_streak = 0;
                } else {
                    off_streak += 1;
                    if off_streak >= 45 {
                        hard_abort = true;
                    }
                }
            }

            let mut soft_rejoin = false;
            if !hard_abort && let Some(r) = route_ref && r_idx < r.pts.len() && st.controllable() {
                let rp = &r.pts[r_idx];
                if rp.phase.0 != z {
                    ref_zone_streak += 1;
                    if ref_zone_streak == 25 {
                        soft_rejoin = true;
                    }
                } else {
                    ref_zone_streak = 0;
                    let dx = st.pos[0] - rp.pos[0];
                    let dy = st.pos[1] - rp.pos[1];
                    let dz = st.pos[2] - rp.pos[2];
                    let d2 = dx * dx + dy * dy + dz * dz;
                    if d2 > off_dist * off_dist {
                        ref_off_streak += 1;
                        if ref_off_streak == 14 {
                            soft_rejoin = true;
                        }
                    } else {
                        ref_off_streak = 0;
                        if d2 <= good_dist * good_dist
                            && !st.modal()
                            && cp.as_ref().is_none_or(|c| r_idx >= c.j + 4)
                        {
                            let recorded = record_state!(game, st, step_t, frames, admitted);
                            cp = Some(PropCheckpoint {
                                save: game.save_state(),
                                j: r_idx,
                                inputs_len: inputs.len(),
                                found_len: found.len(),
                                frame: frames,
                                coin_sig,
                                area_mask,
                                prev_level,
                                prev,
                                entered,
                                entry_frames,
                                replay,
                                chained,
                            });
                            cur_st = st;
                            let beat_ref = !r.guide_mode && frames < r.pts[r_idx].frame;
                            if dom.step(cur_st.controllable() && !cur_st.modal(), recorded, beat_ref) {
                                dom_cutoffs += 1;
                                break;
                            }
                            if z != start_zone
                                && r_idx > e_idx + 16
                                && recorded
                                && r.anchors.iter().any(|an| an.kind.is_zone_entry() && an.idx.abs_diff(r_idx) <= 12)
                            {
                                break;
                            }
                            continue;
                        }
                    }
                }
            }

            if (hard_abort || soft_rejoin)
                && rejoins < max_rejoins
                && let Some(r) = route_ref
                && let Some(ref c) = cp
                && (r.guide_mode || c.frame + 1 < r.pts[c.j].frame)
            {
                let pre_rejoin_save = (!hard_abort).then(|| game.save_state());
                inv_rejoins_tried += 1;
                if let Some((bridge, matched_k, _)) = crate::speed::try_analytical_rejoin(
                    game,
                    &self.tree,
                    r,
                    &self.cfg,
                    &c.save,
                    c.frame,
                    c.j,
                    r_idx,
                    last,
                    good_dist,
                    c.coin_sig,
                    c.area_mask,
                    self.archive.enforce_stage_barriers,
                    None,
                    &mut rejoin_sim_frames,
                ) {
                    inv_rejoins_hit += 1;
                    rejoins += 1;
                    inputs.truncate(c.inputs_len);
                    for f in found.drain(c.found_len..) {
                        seen.remove(&(f.key, crate::archive::is_damaged_tier(f.busy, f.wedges, f.lava_boost)));
                    }
                    coin_sig = c.coin_sig;
                    area_mask = c.area_mask;
                    prev_level = c.prev_level;
                    prev = c.prev;
                    entered = c.entered;
                    entry_frames = c.entry_frames;
                    replay = c.replay;
                    chained = c.chained;
                    game.load_state(&c.save)?;
                    let mut b_st = cur_st.clone();
                    for bpad in bridge {
                        let bt = inputs.len();
                        inputs.push(bpad);
                        game.step_game(bpad)?;
                        let bfr = cell_frames + bt as u32 + 1;
                        b_st = crate::speed::read_phase_state(game, bfr, self.tree.objects, version);
                        let (nsig, namask) = objective_scattershot::objectives::coin_clusters::merge_coin_sig(
                            prev_level, coin_sig, area_mask, &b_st,
                        );
                        coin_sig = nsig;
                        area_mask = namask;
                        prev_level = b_st.level;
                        let badm = self.archive.admits(&b_st);
                        record_state!(game, b_st, bt, bfr, badm);
                    }
                    r_idx = matched_k;
                    cur_st = b_st;
                    off_streak = 0;
                    ref_off_streak = 0;
                    ref_zone_streak = 0;
                    dom.reset_grace();
                    cp = Some(PropCheckpoint {
                        save: game.save_state(),
                        j: r_idx,
                        inputs_len: inputs.len(),
                        found_len: found.len(),
                        frame: cell_frames + inputs.len() as u32,
                        coin_sig,
                        area_mask,
                        prev_level,
                        prev,
                        entered,
                        entry_frames,
                        replay,
                        chained,
                    });
                    continue;
                } else if let Some(ref pre) = pre_rejoin_save {
                    rejoins += 1;
                    ref_off_streak = 0;
                    ref_zone_streak = 0;
                    let _ = game.load_state(pre);
                }
            }

            if hard_abort {
                inputs.truncate(step_t);
                break;
            }
            let recorded = record_state!(game, st, step_t, frames, admitted);
            cur_st = st;
            let beat_ref = route_ref.is_some_and(|r| {
                !r.guide_mode && r_idx < r.pts.len() && frames < r.pts[r_idx].frame
            });
            if dom.step(cur_st.controllable() && !cur_st.modal(), recorded, beat_ref) {
                dom_cutoffs += 1;
                break;
            }
            if z != start_zone
                && r_idx > e_idx + 16
                && recorded
                && route_ref.is_some_and(|r| {
                    r.anchors.iter().any(|an| an.kind.is_zone_entry() && an.idx.abs_diff(r_idx) <= 12)
                })
            {
                break;
            }
        }

        let span = r_idx.saturating_sub(e_idx);
        let had_route = route_ref.is_some();
        self.frames += rejoin_sim_frames;
        if had_route && let Some(sp) = self.speed.as_mut() {
            sp.prop.frames += rejoin_sim_frames;
            sp.prop.inverse_rejoins_tried += inv_rejoins_tried;
            sp.prop.inverse_rejoins_hit += inv_rejoins_hit;
            sp.prop.inverse_prop_tried += 1;
            sp.prop.dominance_cutoffs += dom_cutoffs;
            if inv_rejoins_hit > 0 || span >= 45 {
                sp.prop.inverse_prop_hit += 1;
            }
            if span as u32 > sp.prop.inverse_prop_max_span {
                sp.prop.inverse_prop_max_span = span as u32;
            }
        }
        Ok(Rollout { src, node, frames: cell_frames, p: cell_p, inputs, found })
    }

    /// `--prop`: first drains Zone-Boundary Suffix Cascades (instantly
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
        if self.speed.is_none() {
            // Unsolved Explore regime: light subtree propagation of improved cells'
            // children capped at `share` (~12%) of total frames.
            let mut budget = graft_budget.min(8);
            while budget > 0 {
                if self.unsolved_prop_frames as f64 >= share * self.frames.max(1) as f64 {
                    break;
                }
                let Some((cell, child)) = self.unsolved_prop_queue.pop_front() else { break };
                budget -= 1;
                if !self.propagation_in_window(cell) {
                    continue;
                }
                let inputs = self.archive.inputs(child as usize).to_vec();
                if inputs.is_empty() {
                    continue;
                }
                let node = self.archive.cells[cell as usize].node as usize;
                self.archive.restore(&mut self.coord_game, node)?;
                let r = play_on(&mut self.coord_game, &self.archive, &self.tree, &self.cfg, cell as usize, inputs, false, true)?;
                let n = r.inputs.len() as u64;
                let _ = self.archive.merge_part(r);
                self.frames += n;
                self.unsolved_prop_frames += n;
                self.drain_log();
            }
            self.archive.free_pending();
            return Ok(());
        }
        // Phase 0: Immediate 1-shot `PressThrough` on newly added/faster `busy`
        // cells (star dances, key dances, save menus, Grand Star ending) so faster
        // star/key pickups ALWAYS finish their cutscene and trigger `ZoneEntry` cascades!
        let mut busy_budget = 16usize;
        while busy_budget > 0 {
            let Some(cell) = self.speed.as_mut().and_then(|sp| sp.pop_busy()) else { break };
            busy_budget -= 1;
            if !self.propagation_in_window(cell) || !self.archive.cells[cell as usize].busy {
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
        // Phase 1a (`--guide-m64`): Automatic cross-game human segment grafting!
        // Whenever any JP cell lands near a human RoutePt, immediately try replaying
        // the human's downstream inputs (camera-yaw compensated + dialog/load auto-sync)
        // with micro-wait offsets [0, 1, 2] so flying/shell/cannon segments splice right in!
        if self.speed.as_ref().is_some_and(|sp| sp.route.guide_mode) {
            let mut gg_budget = zone_budget.min(6);
            while gg_budget > 0 {
                let Some((cell, g_idx)) = self.speed.as_mut().and_then(|sp| sp.pop_guide_graft()) else {
                    break;
                };
                if !self.propagation_in_window(cell) {
                    continue;
                }
                gg_budget -= 1;
                for &wait in &[0usize, 1, 2] {
                    if !self.propagation_in_window(cell) {
                        break;
                    }
                    let (r, span) = self.play_guide_graft(cell as usize, g_idx, wait, 900)?;
                    let n = r.inputs.len() as u64;
                    let m = self.archive.merge_part(r).unwrap_or_default();
                    self.frames += n;
                    let p = &mut self.speed.as_mut().unwrap().prop;
                    p.tried += 1;
                    p.frames += n;
                    p.improved += m.improved as u64;
                    p.added += m.added as u64;
                    p.guide_grafts_tried += 1;
                    p.guide_graft_cells += m.changed as u64;
                    if span as u32 > p.guide_graft_max_span {
                        p.guide_graft_max_span = span as u32;
                    }
                    if span >= 45 || m.changed > 0 {
                        p.guide_grafts_hit += 1;
                    }
                    self.drain_log();
                    if span >= 180 {
                        break;
                    }
                }
            }
        }
        // Phase 1b: Unified Anchor Suffix Cascades (Zone-Boundary + Declarative Soft Facet
        // Funnels governed by the 2-Stage Pareto Gate & Per-Anchor Empirical Bandit).
        while zone_budget > 0 {
            let Some((cell, aid)) = self.speed.as_mut().and_then(|sp| sp.pop_anchor(&mut self.rng)) else { break };
            zone_budget -= 1;
            if !self.propagation_in_window(cell) {
                continue;
            }
            let (e_idx, e_kind, e_busy, route_frame, suffix) = {
                let sp = self.speed.as_ref().unwrap();
                let e = &sp.route.anchors[aid];
                if e.idx + 1 >= sp.route.inputs.len() {
                    continue;
                }
                (
                    e.idx,
                    e.kind,
                    e.busy,
                    sp.route.pts[e.idx].frame,
                    sp.route.inputs[e.idx + 1..].to_vec(),
                )
            };
            let cell_frames = self.archive.cells[cell as usize].frames;
            let expected_lead = (route_frame as i64 - cell_frames as i64).max(0);
            let waits: &[usize] = match e_kind {
                crate::speed::AnchorKind::ZoneEntry => {
                    if e_busy {
                        &[0, 1]
                    } else {
                        &[0, 1, 2, 3, 6, 10]
                    }
                }
                crate::speed::AnchorKind::SoftFacet { .. } => &[0, 1, 2],
            };
            let mut total_sim = 0u64;
            let mut total_improved = 0usize;
            let mut max_played = 0usize;
            for &wait in waits {
                let idle = vec![GamePad::new(0, 0, 0); wait];
                let r = self.play_suffix(cell as usize, e_idx, &suffix, &idle)?;
                let played = r.inputs.len();
                let n = played as u64;
                let m = self.archive.merge_part(r).unwrap_or_default();
                self.frames += n;
                total_sim += n;
                total_improved += m.improved;
                max_played = max_played.max(played.saturating_sub(wait));
                let p = &mut self.speed.as_mut().unwrap().prop;
                p.tried += 1;
                p.frames += n;
                p.improved += m.improved as u64;
                p.added += m.added as u64;
                self.drain_log_from(aid + 1);
                if played >= wait + suffix.len().min(crate::speed::PROP_HOP_MAX_SPAN) {
                    break;
                }
            }
            // Soft-funnel short GA bridge: if direct carry at a `SoftFacet` anchor drifted
            // early and `bridge_frames > 0`, run a fast bounded `ReachRoute` bridge across
            // `bridge_frames` and carry the downstream suffix!
            if let crate::speed::AnchorKind::SoftFacet { bridge_frames, .. } = e_kind
                && bridge_frames > 0
                && max_played < 120
                && max_played < suffix.len()
                && !self.workers.is_empty()
            {
                let span = (bridge_frames as usize).clamp(8, 48);
                let (gate, gate_record, gate_suffix, route_arc) = {
                    let sp = self.speed.as_ref().unwrap();
                    let last = sp.route.pts.len().saturating_sub(1);
                    let g = (e_idx + span).min(last);
                    let rec = sp.route.pts[g].frame;
                    let gsuf = if g + 1 < sp.route.inputs.len() {
                        sp.route.inputs[g + 1..].to_vec()
                    } else {
                        Vec::new()
                    };
                    (g, rec, gsuf, sp.route.clone())
                };
                if gate > e_idx + 4 && cell_frames < gate_record {
                    let node = self.archive.cells[cell as usize].node as usize;
                    if self.archive.restore(&mut self.workers[0].ga.base, node).is_ok() {
                        let from_st = read_state(&self.workers[0].ga.base, cell_frames, true);
                        if !from_st.modal() {
                            let mut obj = crate::speed::ReachRoute::new(&self.tree, &route_arc, e_idx, gate, gate_record);
                            obj = obj.with_horizon((span + 16).min(64));
                            if obrrt_core::Objective::eta(&obj, &from_st, &from_st, &mut obrrt_core::Mem::default())
                                .frames()
                                .is_finite()
                            {
                                let params = obrrt_search::ga::GaParams { scale: 0.6, ..self.cfg.ga.params };
                                if let Ok(att) = self.workers[0].ga.attempt_full(
                                    &[&obj],
                                    &from_st,
                                    None,
                                    &mut self.rng,
                                    params,
                                    None,
                                    None,
                                ) {
                                    self.frames += att.frames;
                                    total_sim += att.frames;
                                    self.speed.as_mut().unwrap().prop.frames += att.frames;
                                    if att.segments.first().is_some_and(|s| s.success) {
                                        let bridge: Vec<GamePad> =
                                            att.segments.iter().flat_map(|s| s.inputs.iter().copied()).collect();
                                        if !bridge.is_empty() && cell_frames + (bridge.len() as u32) < gate_record {
                                            let r = self.play_suffix(cell as usize, gate, &gate_suffix, &bridge)?;
                                            let played = r.inputs.len();
                                            let n = played as u64;
                                            let m = self.archive.merge_part(r).unwrap_or_default();
                                            self.frames += n;
                                            total_sim += n;
                                            total_improved += m.improved;
                                            max_played = max_played.max(played);
                                            let p = &mut self.speed.as_mut().unwrap().prop;
                                            p.tried += 1;
                                            p.frames += n;
                                            p.improved += m.improved as u64;
                                            p.added += m.added as u64;
                                            p.soft_bridges += 1;
                                            self.drain_log_from(aid + 1);
                                        }
                                    }
                                }
                            }
                        }
                    }
                }
            }
            let survived = total_improved > 0 || max_played >= 120.min(suffix.len());
            let saved = if survived { expected_lead } else { 0 };
            self.speed
                .as_mut()
                .unwrap()
                .record_anchor_outcome(aid, survived, saved, total_sim);
        }
        // Phase 1c: Pose-matched time-shifted incumbent suffix replays (`incumbent[m..]`).
        // When a cell arrives `k` frames early at a matched incumbent pose `m > cell.frames`,
        // immediately replay `incumbent.inputs[m + 1..]` with camera-yaw compensation!
        let mut pose_budget = zone_budget.min(4);
        while pose_budget > 0 {
            let Some((cell, m)) = self.speed.as_mut().and_then(|sp| sp.pop_pose_prop()) else {
                break;
            };
            if !self.propagation_in_window(cell) {
                continue;
            }
            let Some(inc) = self.speed.as_ref().and_then(|sp| sp.incumbent_route().cloned()) else {
                break;
            };
            if m + 1 >= inc.inputs.len() {
                continue;
            }
            pose_budget -= 1;
            let suffix = inc.inputs[m + 1..].to_vec();
            for &wait in &[0usize, 1] {
                let idle = vec![GamePad::new(0, 0, 0); wait];
                let r = self.play_suffix_on_route(cell as usize, m, &suffix, &idle, Some(inc.as_ref()))?;
                let played = r.inputs.len();
                let n = played as u64;
                let res = self.archive.merge_part(r).unwrap_or_default();
                self.frames += n;
                let p = &mut self.speed.as_mut().unwrap().prop;
                p.tried += 1;
                p.frames += n;
                p.improved += res.improved as u64;
                p.added += res.added as u64;
                p.pose_props_tried += 1;
                if res.improved > 0 || played >= wait + 45 {
                    p.pose_props_hit += 1;
                }
                self.drain_log();
                if played >= wait + suffix.len().min(crate::speed::PROP_HOP_MAX_SPAN) {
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
            if !self.propagation_in_window(cell) {
                continue;
            }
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
    /// when the share is strictly between 0 and 1 (so GA share 0 is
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
            .filter_map(|_| {
                let src = self.select(false)?;
                let mut rng = SmallRng::seed_from_u64(self.rng.random());
                if ga && !self.archive.cells[src].busy {
                    return Some(Job::Ga { src, rng });
                }
                let (op, inputs) = plan(&self.archive, &self.cfg, src, &mut rng);
                Some(Job::Pellet { src, op, inputs })
            })
            .collect();
        if jobs.is_empty() {
            return Ok(());
        }
        let n_jobs = jobs.len();
        // Assign each job to the worker whose last restored `(node, zone)`
        // matches best (preserving merge order via `orig_idx`), maximizing L2/L3
        // cache warmth across consecutive batches without changing RNG order.
        let mut jobs_opt: Vec<Option<(usize, Job)>> = jobs.into_iter().enumerate().map(Some).collect();
        let mut assigned: Vec<(usize, Job)> = Vec::with_capacity(n_jobs);
        let job_node_zone = |j: &Job| -> (u32, u32) {
            let src = match *j {
                Job::Pellet { src, .. } | Job::Ga { src, .. } => src,
            };
            let n = self.archive.cells[src].node;
            (n, self.archive.nodes[n as usize].zone)
        };
        for w in self.workers.iter().take(n_jobs) {
            let best_pos = jobs_opt
                .iter()
                .enumerate()
                .filter_map(|(pos, slot)| {
                    let (_, j) = slot.as_ref()?;
                    let (n, z) = job_node_zone(j);
                    let score = if n == w.last_node { 2u8 } else if z == w.last_zone { 1 } else { 0 };
                    Some((score, pos))
                })
                .max_by_key(|&(s, _)| s)
                .unwrap()
                .1;
            assigned.push(jobs_opt[best_pos].take().unwrap());
        }
        let (archive, tree, cfg, kinds) = (&self.archive, &self.tree, &self.cfg, &self.kinds);
        let guide = self.speed.as_ref().map(|s| s.route.as_ref());
        let route = guide.filter(|_| cfg.speed.ga_route);
        let mut done: Vec<(usize, Done)> = (self.workers.par_iter_mut().zip(assigned))
            .map(|(w, (orig_idx, job))| {
                let src = match &job {
                    Job::Pellet { src, .. } | Job::Ga { src, .. } => *src,
                };
                let n = archive.cells[src].node;
                w.last_node = n;
                w.last_zone = archive.nodes[n as usize].zone;
                let res = match job {
                    Job::Pellet { src, op, inputs } => Done::Pellet(op, w.play(archive, tree, cfg, src, inputs, false)?),
                    Job::Ga { src, mut rng } => {
                        let g = archive.cells[src].group as usize;
                        let route_p = tree.group_route_share(g).unwrap_or(0.73);
                        Done::Ga(match route {
                            Some(r) if !cfg.speed.ga_hybrid || rng.random_bool(route_p) => {
                                crate::speed::expand_route(w, archive, tree, cfg, r, src, rng)?
                            }
                            _ => crate::ga::expand(w, archive, tree, cfg, kinds, guide, src, rng)?,
                        })
                    }
                };
                Ok((orig_idx, res))
            })
            .collect::<Result<_>>()?;
        done.sort_unstable_by_key(|(idx, _)| *idx);
        for (_, d) in done {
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
            let want_ga = self.ga_batch();
            let explore_step = want_ga
                && self.speed.is_some()
                && self.cfg.speed.explore > 0.0
                && rng.random_bool(self.cfg.speed.explore);
            let Some(src) = self.select(explore_step) else { return Ok(None) };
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
                let route_p = self.tree.group_route_share(cell.group as usize).unwrap_or(if sub_prog > 0 { 0.35 } else { 0.73 });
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
                        let coin_sig = self.archive.nodes[node].coin_sig;
                        let area_mask = self.archive.nodes[node].area_mask;
                        self.archive.restore(&mut self.coord_game, node)?;
                        let save = self.coord_game.save_state();
                        return Ok(Some(AsyncJob::Route {
                            src,
                            node,
                            frames: cell_frames,
                            p: cell_p,
                            busy: cell_busy,
                            start_zone,
                            coin_sig,
                            area_mask,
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
                        self.speed.as_ref().map(|s| s.route.as_ref()),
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
        if let Some(sp) = self.speed.as_mut() {
            sp.prop.inverse_rejoins_tried += d.inv.tried;
            sp.prop.inverse_rejoins_hit += d.inv.hit;
            sp.prop.dominance_cutoffs += d.inv.dom_cutoffs;
        }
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
                false,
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
        // The workers hold their own copy of the route as it was when they
        // started: when a live search replaces it (`maybe_promote_live_route`,
        // from `on_step`: none -> solved, or guide -> solved), stop the workers
        // and start them again with the new one. Rollouts still in flight at the
        // stop are merged once (the drain loop in `run_async_once`), none lost.
        loop {
            let before = self.speed.as_ref().map(|s| Arc::as_ptr(&s.route));
            let mut stopped = false;
            let mut replaced = false;
            self.run_async_once(|s| {
                let stop = on_step(s)?;
                if stop {
                    stopped = true;
                    return Ok(true);
                }
                if route_replaced(before, s.speed.as_ref().map(|x| &x.route)) {
                    replaced = true;
                    return Ok(true);
                }
                Ok(false)
            })?;
            match async_round_outcome(stopped, replaced) {
                AsyncRound::Stop => return Ok(()),
                AsyncRound::Restart => {}
                AsyncRound::Starved => {
                    eprintln!(
                        "WARN: async workers starved at iter {} (select() returned None); falling back to sync iterate",
                        self.rollouts
                    );
                    let r0 = self.rollouts;
                    self.iterate()?;
                    if on_step(self)? || self.rollouts == r0 {
                        return Ok(());
                    }
                }
            }
        }
    }

    fn run_async_once<F>(&mut self, mut on_step: F) -> Result<()>
    where
        F: FnMut(&mut Search) -> Result<bool>,
    {
        if self.cfg.ga.share <= 0.0 || self.workers.is_empty() {
            loop {
                let before = self.rollouts;
                self.iterate()?;
                if on_step(self)? || self.rollouts == before {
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
                            AsyncJob::Route { src, node, frames, p, busy, start_zone, coin_sig, area_mask, save, plan, rng } => {
                                let r_ref = route.as_deref().expect("route job requires route");
                                crate::speed::run_route_job(&mut w, &tree, &cfg_copy, r_ref, &save, frames, coin_sig, area_mask, plan, rng)
                                    .map(|(runs, kind, met, sim_frames, inv)| AsyncDone {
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
                                        inv,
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
                                        inv: crate::speed::InverseCounters::default(),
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
        let el = obrrt_objectives::inverse::enemy::bind_stats();
        if el.attempts > 0 {
            let min_d = el
                .min_rejected_divergence()
                .map_or_else(|| "-".to_string(), |d| format!("{d:.1}u"));
            parts.push(format!(
                "| enemy_lure bound {}/{} reject_div {} (min {min_d}) no_actor {} other {}",
                el.bound, el.attempts, el.rejected_divergence, el.rejected_no_actor, el.rejected_other
            ));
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
        // Hand free heap pages back to the OS. Cheap next to a write, and
        // keeps RSS close to what is really in use.
        crate::memstats::trim();
        let rss = crate::memstats::rss();
        let mut mem = a.mem_breakdown();
        if let Some(h) = crate::memstats::heap() {
            mem["heap_arena"] = h.arena.into();
            mem["heap_in_use"] = h.in_use.into();
            mem["heap_free"] = h.free.into();
            mem["heap_mmap"] = h.mmap.into();
        }
        mem["rss"] = rss.into();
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
            "replaced": a.replaced, "improved_per_mframe": self.improved_per_mframe(), "mem": mem,
            "groups": self.group_stats(), "operators": ops, "ga": ga});
        let mut stats = stats;
        let el = obrrt_objectives::inverse::enemy::bind_stats();
        if el.attempts > 0 {
            stats["enemy_lure"] = json!({
                "attempts": el.attempts,
                "bound": el.bound,
                "rejected_divergence": el.rejected_divergence,
                "min_rejected_divergence": el.min_rejected_divergence(),
                "rejected_no_actor": el.rejected_no_actor,
                "rejected_other": el.rejected_other,
            });
        }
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
        // The fastest completion if there is one (the whole run to the Grand Star:
        // the route's last milestone is only the entry to the final fight).
        if let Some(g) = &self.goal {
            crate::speed::write_m64(&format!("{dir}/fastest.m64"), g)?;
        } else if let Some(b) = sp.route.milestones.last().and_then(|m| sp.best(a, m)) {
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
