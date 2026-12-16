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
use crate::ga::{GaOut, GaStats, KindStats, Observation, Probe};

use crate::inputs::Operator;
use crate::objective::Tree;
use objective_scattershot::objectives::busy::is_pure_time_stop_cutscene;

/// Sample runs of button states directly when there is no analog input.
pub fn plan(archive: &Archive, cfg: &Config, src: usize, rng: &mut SmallRng) -> (Operator, Vec<GamePad>) {
    let cell = &archive.cells[src];
    if !cfg.forbid_stick || cell.busy {
        let (op, mut pads) = crate::inputs::plan(archive, cfg, src, rng);
        if cfg.forbid_stick {
            for p in &mut pads {
                *p = cfg.constrain(*p);
            }
        }
        return (op, pads);
    }
    let len = rng.random_range(cfg.min_len..=cfg.max_len);
    let fit = rng.random_bool(cfg.fit_prob);
    let tail = if fit { archive.tail(cell.node as usize, cfg.fit_frames) } else { Vec::new() };
    let op = if fit { Operator::Fitted } else { Operator::Noise };
    let free = !(cfg.buttons.forbid | cfg.buttons.hold);
    if free == 0 {
        return (op, vec![cfg.constrain(GamePad::default()); len]);
    }
    // Fit the transition rate to recent inputs. Clamp it so a stationary
    // prefix still explores taps and an alternating prefix can learn holds.
    let changes = tail.windows(2).filter(|w| (w[0].button ^ w[1].button) & free != 0).count();
    let rate = if tail.len() > 1 {
        (changes as f64 / (tail.len() - 1) as f64).clamp(0.05, 0.9)
    } else {
        rng.random_range(0.08..0.85)
    };
    let mut state = tail.last().map_or(0, |p| p.button & free);
    let first = rng.random_range(0..len.clamp(1, 12));
    let mut pads = Vec::with_capacity(len);
    for i in 0..len {
        if i == first || (i > first && rng.random_bool(rate)) {
            let mut choices = free;
            for _ in 0..rng.random_range(0..free.count_ones()) {
                choices &= choices - 1;
            }
            state ^= choices & choices.wrapping_neg();
        }
        pads.push(cfg.constrain(GamePad::new(state, 0, 0)));
    }
    (op, pads)
}

type Counts = BTreeMap<&'static str, u64>;

const ARM_NAMES: [&str; 10] = ["route", "explore", "escape", "trial", "frontier", "riding", "port", "seed", "gpu_ts", "probe_rand"];
const PICK_WINDOW: usize = 4096;

fn pick_entropy(picks: &std::collections::VecDeque<usize>, cells: usize) -> f64 {
    let n = picks.len() as f64;
    let support = cells.min(picks.len());
    if support < 2 {
        return 0.0;
    }
    let mut freq = BTreeMap::new();
    for id in picks {
        *freq.entry(id).or_insert(0usize) += 1;
    }
    freq.values().map(|&v| {
        let p = v as f64 / n;
        -p * p.ln()
    }).sum::<f64>() / (support as f64).ln()
}

#[derive(Default)]
struct DirectiveTelemetry {
    // Inserting untried kinds into the live bandit changes its default weights.
    // Archive nodes are append-only. One range per productive GA merge,
    // including replacements. Gaps belong to seed, pellet or propagation work.
    ranges: Vec<(usize, usize, &'static str)>,
    eligible: Counts,
    done: Counts,
    to: BTreeMap<&'static str, Counts>,
    rejects: BTreeMap<&'static str, Counts>,
}

impl DirectiveTelemetry {
    fn lineage(&self, mut node: usize, parent: impl Fn(usize) -> i32) -> Counts {
        let mut counts = Counts::new();
        while node != 0 {
            let i = self.ranges.partition_point(|&(_, end, _)| end <= node);
            if let Some(&(start, _, kind)) = self.ranges.get(i)
                && start <= node
            {
                *counts.entry(kind).or_default() += 1;
            }
            let next = parent(node);
            if next < 0 || next as usize >= node {
                break;
            }
            node = next as usize;
        }
        counts
    }

    fn record(&mut self, obs: Observation) {
        for kind in obs.eligible {
            *self.eligible.entry(kind).or_default() += 1;
        }
        for (kind, reason) in obs.rejects {
            *self.rejects.entry(kind).or_default().entry(reason).or_default() += 1;
        }
        if let Some((kind, targets)) = obs.done {
            *self.done.entry(kind).or_default() += 1;
            let row = self.to.entry(kind).or_default();
            for target in targets {
                *row.entry(target).or_default() += 1;
            }
        }
    }

    fn snapshot(&self, tried: &BTreeMap<&'static str, KindStats>) -> BTreeMap<&'static str, KindStats> {
        let mut kinds = tried.clone();
        for &kind in self.eligible.keys().chain(self.rejects.keys()) {
            kinds.entry(kind).or_default().elig = self.eligible.get(kind).copied().unwrap_or(0);
        }
        kinds
    }

    fn lines(&self, kinds: &BTreeMap<&'static str, KindStats>) -> String {
        let mut lines = Vec::new();
        let elig = kinds.iter().map(|(k, s)| format!("{k}:{}/{}/{}", s.elig, s.tried, s.met))
            .collect::<Vec<_>>().join(" ");
        if !elig.is_empty() {
            lines.push(format!("directives_elig (kind:elig/tried/met): {elig}"));
        }
        let row = |counts: &Counts| counts.iter().map(|(k, v)| format!("{k}={v}"))
            .collect::<Vec<_>>().join(",");
        if !self.done.is_empty() {
            let rows = self.done.iter().map(|(k, n)| format!("{k}:{n}->{}", row(&self.to[k])))
                .collect::<Vec<_>>().join(" ");
            lines.push(format!("handoffs (kind:done->eligible): {rows}"));
        }
        if !self.rejects.is_empty() {
            let rows = self.rejects.iter().map(|(k, r)| format!("{k}:{}", row(r)))
                .collect::<Vec<_>>().join(" ");
            lines.push(format!("inverse_rejects (kind:reason=count): {rows}"));
        }
        lines.join("\n")
    }
}

/// Maximum neutral frames auto-fast-forwarded when a rollout ends inside a pure
/// `TIME_STOP_ENABLED | TIME_STOP_MARIO_AND_DOORS` non-dialog cutscene (e.g.
/// `bhvStarSpawnCoordinates` star-spawn = 118f, boss-death cutscenes ~120-150f).
pub(crate) const PURE_TIME_STOP_FF_MAX: usize = 160;
/// Short post-unfreeze escape window for `PressThrough` if the exact unfreeze
/// frame collides with an already-faster pre-cutscene controllable bucket at the
/// same grid cell (stops immediately the first frame a controllable cell is admitted).
pub(crate) const PRESS_THROUGH_UNFREEZE_ESCAPE: usize = 24;

#[inline]
pub(crate) fn press_through_should_stop_after_unfreeze(
    found_controllable: bool,
    unfroze_at: &mut Option<usize>,
    t: usize,
) -> bool {
    if found_controllable {
        return true;
    }
    let u = *unfroze_at.get_or_insert(t);
    t.saturating_sub(u) >= PRESS_THROUGH_UNFREEZE_ESCAPE
}

/// Direct live-state check for `trial_goal` completion so unlimited
/// freewheeling rollouts stop the exact frame the goal is satisfied.
fn trial_goal_hit(trial_goal: Option<crate::config::TrialGoal>, game: &SM64Game, st: &St, busy: bool) -> bool {
    let Some(tg) = trial_goal else {
        return false;
    };
    if !tg.met_state(st, busy) {
        return false;
    }
    tg.near_obj().is_none_or(|(slot, max_r)| object_slot_within(game, slot, st.pos, max_r as f32))
}

pub fn zone(st: &St) -> u32 {
    st.level as u32 * 256 + st.area as u32
}

/// v115: `true` when a graft source cell ends exactly one frame before the
/// guide route's first kept state, i.e. the cell is the state at `--guide-from`
/// (BEFORE the first kept guide input). See the lead-in comment in
/// [`Search::play_guide_graft`].
pub(crate) fn cells_before_guide(pts0_frame: u32, cell_frames: u32) -> bool {
    cell_frames.checked_add(1) == Some(pts0_frame)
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
        obrrt_core::ACT_DEATH_EXIT_LAND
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
            | 0x0000_192A // ACT_SPECIAL_DEATH_EXIT
            | 0x0000_192C // ACT_FALLING_DEATH_EXIT
    )
}

/// Preserve the original progress guard across rollout boundaries. A live
/// pending death warp is playable. A pickup made just before the source
/// checkpoint also counts, but only for that single return to a hub.
#[derive(Clone, Copy)]
pub(crate) struct DeathGuard {
    lives: i8,
    stars: i16,
    flags: u32,
    pending_star: bool,
}

impl DeathGuard {
    pub(crate) fn new(start: &St) -> Self {
        Self {
            lives: start.lives,
            stars: start.stars,
            flags: start.save_flags,
            pending_star: start.death_warp_star_grabbed(),
        }
    }

    #[inline]
    pub(crate) fn failed(self, st: &St) -> bool {
        !st.alive() || self.route_failed(st)
    }

    /// Route objectives may credit an already banked star or cap during
    /// zero-HP transition frames. Archive admission still requires life.
    #[inline]
    pub(crate) fn route_failed(self, st: &St) -> bool {
        if st.alive() && st.lives >= self.lives && !is_death_action(st.action) {
            return false;
        }
        let resumed_exit = self.pending_star
            && st.lives >= self.lives.saturating_sub(1)
            && (st.death_warp_star_grabbed() || matches!(st.level, 6 | 16 | 26));
        let progress = st.stars > self.stars || st.save_flags & !self.flags & 0x0e != 0;
        st.lives < 1 || !(progress || resumed_exit)
    }
}

/// Plays `inputs` on `game`, which holds cell `src`'s state, keeping each
/// key's first state that is new or faster. Stops on an unsuccessful
/// death (see [`DeathGuard`]). With `stay`, also stops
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

pub(crate) fn object_slot_within_in_mem(mem: &[u8], g_object_pool: u32, slot: u16, pos: [f32; 3], max_r: f32) -> bool {
    use obrrt_core::layout::{ACTIVE_FLAG_ACTIVE, OBJ_activeFlags, OBJ_oPosX, OBJECT_POOL_CAPACITY, OBJECT_SIZE};
    if (slot as u32) >= OBJECT_POOL_CAPACITY {
        return false;
    }
    let off = g_object_pool as usize + (slot as usize) * OBJECT_SIZE;
    if off + OBJ_oPosX + 12 > mem.len() {
        return false;
    }
    let active = i16::from_le_bytes(mem[off + OBJ_activeFlags..off + OBJ_activeFlags + 2].try_into().unwrap()) as u16 as u32;
    if active & ACTIVE_FLAG_ACTIVE == 0 {
        return false;
    }
    let ox = f32::from_le_bytes(mem[off + OBJ_oPosX..off + OBJ_oPosX + 4].try_into().unwrap());
    let oy = f32::from_le_bytes(mem[off + OBJ_oPosX + 4..off + OBJ_oPosX + 8].try_into().unwrap());
    let oz = f32::from_le_bytes(mem[off + OBJ_oPosX + 8..off + OBJ_oPosX + 12].try_into().unwrap());
    let dx = ox - pos[0];
    let dy = oy - pos[1];
    let dz = oz - pos[2];
    dx * dx + dy * dy + dz * dz <= max_r * max_r
}

fn object_slot_within(game: &SM64Game, slot: u16, pos: [f32; 3], max_r: f32) -> bool {
    let pool = obrrt_core::layout::addrs().gObjectPool;
    game.with_memory(|mem| object_slot_within_in_mem(mem, pool, slot, pos, max_r))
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
    inputs: Vec<GamePad>,
    stay: bool,
    every: bool,
    deaths: bool,
    pin_terminal: bool,
) -> Result<Rollout> {
    play_on_loaded_from(
        game,
        archive,
        tree,
        cfg,
        src,
        node,
        cell_frames,
        cell_p,
        cell_busy,
        start_zone,
        inputs,
        stay,
        every,
        deaths,
        pin_terminal,
        0,
    )
}

/// Whether 100-coin supply feasibility (`is_coin_feasible`) should prune a rollout at `cur_st`:
/// - `false` if the rollout's `start_st` was ALREADY coin-infeasible (e.g. non-100c visits
///   inside one-way sub-areas like `JRB:S1` `L12A2`, `LLL:S6`, `SSL_Pyramid`, `CCM:S1`, `TTM_Slide`),
/// - `false` if `trial_goal` is `TrialGoal::Stars { req_stars, .. }` with a non-zero mask for
///   `cur_st.course` that does NOT include the 100-coin star bit (`0x40`), e.g. `stars:61+JRB:1`,
/// - `true` otherwise (genuine 100c visits, `TrialGoal::Coins`, or open-ended 120★ search starting feasible).
#[inline]
pub(crate) fn should_enforce_coin_feasibility(
    trial_goal: Option<crate::config::TrialGoal>,
    start_st: &St,
    start_coin_sig: u16,
    cur_st: &St,
) -> bool {
    if let Some(crate::config::TrialGoal::Stars { req_stars, .. }) = trial_goal {
        if (1..=15).contains(&cur_st.course) {
            let ci = (cur_st.course - 1) as usize;
            let mask = req_stars[ci];
            if mask != 0 && (mask & 0x40) == 0 {
                return false;
            }
        }
    }
    objective_scattershot::objectives::coin_clusters::is_coin_feasible(start_st, start_coin_sig)
}

/// v124: Compact immutable node metadata copied once on job dispatch so
/// worker threads run `play_on_loaded_from_view` without touching `Archive`.
#[derive(Clone, Copy)]
pub(crate) struct StartMeta {
    pub entry_frames: u32,
    pub start_replay: u32,
    pub coin_sig: u16,
    pub area_mask: u8,
}

impl StartMeta {
    pub(crate) fn from_archive(archive: &Archive, node: usize) -> Self {
        let n = &archive.nodes[node];
        Self {
            entry_frames: archive.entry_frames(node),
            start_replay: n.replay,
            coin_sig: n.coin_sig,
            area_mask: n.area_mask,
        }
    }
}

/// v124: Read/filter/pack interface used by [`play_on_loaded_from_view`],
/// implemented by both single-thread [`Archive`] and per-bucket striped
/// [`crate::archive::StripedBuckets`] so workers execute rollouts, bucket
/// checks, and LZ4 save packing completely in parallel.
pub(crate) trait RolloutView {
    fn enforce_stage_barriers(&self) -> bool;
    fn trial_goal(&self) -> Option<crate::config::TrialGoal>;
    fn trial_from(&self) -> u32;
    fn trial_cap(&self) -> u32;
    // Both coordinator and async workers must check this before recording
    // busy frames too. A pause exit need not trigger the death detector.
    fn premature_exit(&self, start: &St, cur: &St) -> bool {
        crate::config::premature_course_exit(self.trial_goal(), self.trial_from(), start, cur)
    }
    fn tag_trial_req_key(&self, key: &mut Vec<crate::archive::Entry>, star_bits: &[u8; 26]);
    fn wanted_tier(&self, key: &[crate::archive::Entry], frames: u32, damaged: bool) -> bool;
    fn admits(&self, st: &St) -> bool;
    fn admits_time(&self, group: u16, frames: u32, entry_frames: u32) -> bool;
    fn has_corridor(&self) -> bool;
    fn pack_game(&self, game: &SM64Game, zone: u32) -> Box<[u8]>;
    fn next_terminal_tag(&self) -> i32;
}

impl RolloutView for Archive {
    #[inline] fn enforce_stage_barriers(&self) -> bool { self.enforce_stage_barriers }
    #[inline] fn trial_goal(&self) -> Option<crate::config::TrialGoal> { self.trial_goal }
    #[inline] fn trial_from(&self) -> u32 { self.trial_from }
    #[inline] fn trial_cap(&self) -> u32 { self.trial_cap }
    #[inline] fn tag_trial_req_key(&self, key: &mut Vec<crate::archive::Entry>, star_bits: &[u8; 26]) { Archive::tag_trial_req_key(self, key, star_bits); }
    #[inline] fn wanted_tier(&self, key: &[crate::archive::Entry], frames: u32, damaged: bool) -> bool { Archive::wanted_tier(self, key, frames, damaged) }
    #[inline] fn admits(&self, st: &St) -> bool { Archive::admits(self, st) }
    #[inline] fn admits_time(&self, group: u16, frames: u32, entry_frames: u32) -> bool { Archive::admits_time(self, group, frames, entry_frames) }
    #[inline] fn has_corridor(&self) -> bool { self.corridor.is_some() }
    #[inline] fn pack_game(&self, game: &SM64Game, zone: u32) -> Box<[u8]> { Archive::pack_game(self, game, zone) }
    #[inline] fn next_terminal_tag(&self) -> i32 { self.cells.len() as i32 }
}

impl RolloutView for crate::archive::StripedBuckets {
    #[inline] fn enforce_stage_barriers(&self) -> bool { crate::archive::StripedBuckets::enforce_stage_barriers(self) }
    #[inline] fn trial_goal(&self) -> Option<crate::config::TrialGoal> { self.trial_goal }
    #[inline] fn trial_from(&self) -> u32 { self.trial_from }
    #[inline] fn trial_cap(&self) -> u32 { crate::archive::StripedBuckets::trial_cap(self) }
    #[inline] fn tag_trial_req_key(&self, key: &mut Vec<crate::archive::Entry>, star_bits: &[u8; 26]) { crate::archive::StripedBuckets::tag_trial_req_key(self, key, star_bits); }
    #[inline] fn wanted_tier(&self, key: &[crate::archive::Entry], frames: u32, damaged: bool) -> bool { crate::archive::StripedBuckets::wanted_tier(self, key, frames, damaged) }
    #[inline] fn admits(&self, st: &St) -> bool { crate::archive::StripedBuckets::admits(self, st) }
    #[inline] fn admits_time(&self, group: u16, frames: u32, entry_frames: u32) -> bool { crate::archive::StripedBuckets::admits_time(self, group, frames, entry_frames) }
    #[inline] fn has_corridor(&self) -> bool { self.corridor.is_some() }
    #[inline] fn pack_game(&self, game: &SM64Game, zone: u32) -> Box<[u8]> { self.packer.pack_game(game, zone) }
    #[inline] fn next_terminal_tag(&self) -> i32 { crate::archive::StripedBuckets::next_terminal_tag(self) }
}

#[allow(clippy::too_many_arguments)]
pub(crate) fn play_on_loaded_from(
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
    inputs: Vec<GamePad>,
    stay: bool,
    every: bool,
    deaths: bool,
    pin_terminal: bool,
    min_keep_frame: u32,
) -> Result<Rollout> {
    let meta = StartMeta::from_archive(archive, node);
    play_on_loaded_from_view(
        game,
        archive,
        tree,
        cfg,
        src,
        node,
        cell_frames,
        cell_p,
        cell_busy,
        start_zone,
        meta,
        inputs,
        stay,
        every,
        deaths,
        pin_terminal,
        min_keep_frame,
    )
}

#[allow(clippy::too_many_arguments)]
pub(crate) fn play_on_loaded_from_view<V: RolloutView>(
    game: &mut SM64Game,
    view: &V,
    tree: &Tree,
    cfg: &Config,
    src: usize,
    node: usize,
    cell_frames: u32,
    cell_p: f32,
    cell_busy: bool,
    start_zone: u32,
    meta: StartMeta,
    mut inputs: Vec<GamePad>,
    stay: bool,
    every: bool,
    deaths: bool,
    pin_terminal: bool,
    min_keep_frame: u32,
) -> Result<Rollout> {
    let enforce_barriers = view.enforce_stage_barriers();
    let trial_goal = view.trial_goal();
    let trial_from = view.trial_from();
    let start_st = crate::speed::read_phase_state(
        game,
        cell_frames,
        tree.objects && enforce_barriers,
        obrrt_core::version::current(),
    );
    let start_alive = deaths && start_st.level != 1 && start_st.alive() && !is_death_action(start_st.action);
    let death_guard = DeathGuard::new(&start_st);
    let mut entry_frames = meta.entry_frames;
    let (mut prev_level, mut coin_sig, mut area_mask) = ((start_zone / 256) as u16, meta.coin_sig, meta.area_mask);
    let start_coin_sig = coin_sig;
    let (mut found, mut seen, mut prev, mut entered) = (Vec::new(), HashSet::new(), start_zone, false);
    // Frames a state found now would need replayed from its saved ancestor.
    let (mut replay, mut chained) = (meta.start_replay, 0);
    let mut last_star_fall = false;
    let mut cur_pure_ts = is_pure_time_stop_cutscene(&start_st);
    let mut found_controllable = false;
    let mut unfroze_at: Option<usize> = None;
    let n = inputs.len();
    // A final-fight rollout must offer the first grab even with end-only harvest.
    let watch_grand_star = trial_goal == Some(crate::config::TrialGoal::GrandStar { rng: crate::config::RngReqs::NONE })
        && start_st.level == 34;
    let watch_dialog = matches!(trial_goal, Some(crate::config::TrialGoal::Dialog { .. }));
    let keep_obj = trial_goal.and_then(|tg| tg.keep_obj());
    let near_obj = trial_goal.and_then(|tg| tg.near_obj());
    for t in 0..n {
        let next_frames = cell_frames + t as u32 + 1;
        if next_frames >= view.trial_cap() {
            inputs.truncate(t);
            last_star_fall = false;
            cur_pure_ts = false;
            break;
        }
        // During a pure non-dialog `time_stop` cutscene (e.g. `0x4a` star-spawn),
        // `PressThrough` advances with clean neutral frames while preserving A/stick
        // advance taps for dialogs, menus, act select, and post-unfreeze escape.
        if cell_busy && cur_pure_ts && deaths && !pin_terminal {
            inputs[t] = cfg.constrain(GamePad::default());
        }
        if cfg.forbid_stick && next_frames > cfg.trial_from {
            inputs[t] = cfg.constrain(inputs[t]);
        }
        if game.step_game(inputs[t]).is_err() {
            inputs.truncate(t);
            last_star_fall = false;
            cur_pure_ts = false;
            break;
        }
        if deaths
            && next_frames >= trial_from
            && let Some((slot, req_bhv)) = keep_obj
            && !object_slot_alive(game, slot, req_bhv)
        {
            inputs.truncate(t);
            last_star_fall = false;
            cur_pure_ts = false;
            break;
        }
        if !every && !stay && !watch_grand_star && !watch_dialog && !cell_busy && t + 1 < n {
            continue;
        }
        let frames = next_frames;
        let skip_prefix = min_keep_frame > 0 && frames < min_keep_frame;
        let st = if skip_prefix {
            read_state(game, frames, false)
        } else {
            crate::speed::read_phase_state(game, frames, tree.objects, obrrt_core::version::current())
        };
        last_star_fall = st.action == obrrt_core::layout::ACT_FALL_AFTER_STAR_GRAB;
        cur_pure_ts = is_pure_time_stop_cutscene(&st);
        let z = zone(&st);
        let died = start_alive && death_guard.failed(&st);
        let early_non_100c = enforce_barriers
            && deaths
            && tree.require_100c_first(&start_st)
            && (1..=15).contains(&start_st.course)
            && !start_st.has_star(start_st.course, 6)
            && st.stars > start_st.stars
            && !st.has_star(start_st.course, 6)
            || (deaths && !skip_prefix && crate::config::premature_course_exit(trial_goal, trial_from, &start_st, &st));
        if died || early_non_100c || (stay && z != start_zone) {
            inputs.truncate(t);
            cur_pure_ts = false;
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
        if skip_prefix {
            continue;
        }
        if enforce_barriers
            && deaths
            && st.controllable()
            && !st.act_select
            && tree.tracks_coins(&st)
            && should_enforce_coin_feasibility(trial_goal, &start_st, start_coin_sig, &st)
            && !objective_scattershot::objectives::coin_clusters::is_coin_feasible(&st, coin_sig)
        {
            inputs.truncate(t);
            break;
        }
        let mut key = tree.key_with_zone_frames(&st, Some(frames.saturating_sub(entry_frames)));
        view.tag_trial_req_key(&mut key, &st.collected());
        if watch_dialog
            && st.action == obrrt_core::layout::ACT_READING_NPC_DIALOG
            && near_obj.is_none_or(|(slot, max_r)| object_slot_within(game, slot, st.pos, max_r as f32))
        {
            key.push((0, 250, 1));
            key.sort_unstable();
        }
        if coin_sig != 0 && tree.tracks_coins(&st) {
            or_supply_sig_in_key(&mut key, tree, coin_sig);
        }
        let st_busy = tree.busy(&st);
        let group = tree.group(&st);
        let st_wedges = st.wedges().clamp(0, 8) as u8;
        let st_lava = st.action == obrrt_core::ACT_LAVA_BOOST;
        let st_damaged = crate::archive::is_damaged_tier(st_busy, st_wedges, st_lava);
        let terminal = pin_terminal && t + 1 == n;
        if terminal && (!view.wanted_tier(&key, frames, st_damaged) || seen.contains(&(key.clone(), st_damaged))) {
            // Preserve the actual prefix end when its normal key aliases an
            // earlier state in the same menu, transition, or spatial bucket.
            key.push((0, 255, view.next_terminal_tag()));
        }
        let time_ok = view.admits_time(group, frames, entry_frames);
        if !time_ok {
            // Stop extending once controllable Mario exceeds this Stage's time
            // barrier; in-flight busy transitions (star dances, door animations,
            // warps) are allowed to finish into the next Stage while skipping
            // over-budget states in the old Stage.
            if !st_busy && st.controllable() {
                inputs.truncate(t);
                cur_pure_ts = false;
                break;
            }
        } else if view.wanted_tier(&key, frames, st_damaged)
            && (view.admits(&st) || terminal)
            && seen.insert((key.clone(), st_damaged))
        {
            replay += (t + 1 - chained) as u32;
            chained = t + 1;
            // Always capture a checkpoint on (a) the first kept boundary node when skipping
            // a `--trial-from` / `--speed-from` prefix, (b) every zone/area entry (`entered`,
            // eliminating SM64's ~3.5ms level-load/DMA replay spike — 7-14x faster restores!),
            // or (c) whenever sparse replay distance exceeds `cfg.replay_max`.
            let force_seed_save = min_keep_frame > 0 && found.is_empty();
            let save = (force_seed_save || entered || replay > cfg.replay_max).then(|| view.pack_game(game, z));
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
                gt_mod64: (st.global_timer & 63) as u8,
                fight_phase: crate::speed::FightPhase::read(&st, obrrt_core::version::current()),
                riding_harvest: crate::archive::riding_harvest(&st),
            });
            if !st_busy {
                found_controllable = true;
            }
            entered = false;
        }
        // A PressThrough rollout starting from a `busy` state (cutscene, dialog,
        // menu, painting fade-in) stops immediately once Mario regains control and
        // yields an admitted controllable cell; if the exact unfreeze frame collides
        // with an earlier pre-cutscene bucket at the same grid cell, allow a short
        // escape window so Mario can step into a neighbor bucket instead of deadlocking.
        if cell_busy && !st_busy && press_through_should_stop_after_unfreeze(found_controllable, &mut unfroze_at, t) {
            inputs.truncate(t + 1);
            cur_pure_ts = false;
            break;
        }
    }
    // If a rollout ended while Mario is frozen in a pure non-dialog `time_stop` cutscene
    // (e.g. `bhvStarSpawnCoordinates` `0x4a` = 118f after a boss kill or wall-cancel),
    // fast-forward neutral frames (up to `PURE_TIME_STOP_FF_MAX` = 160f) and stop the
    // exact frame `time_stop` clears so boss-death & star-spawn chains immediately yield
    // a controllable post-cutscene cell ready for `Star::Collect`!
    if !pin_terminal && deaths && every && !stay && cur_pure_ts && inputs.len() == n {
        for _ in 0..PURE_TIME_STOP_FF_MAX {
            let t = inputs.len();
            let frames = cell_frames + t as u32 + 1;
            if frames >= view.trial_cap() {
                break;
            }
            let pad = cfg.constrain(GamePad::default());
            if game.step_game(pad).is_err() {
                break;
            }
            if frames >= trial_from
                && let Some((slot, req_bhv)) = keep_obj
                && !object_slot_alive(game, slot, req_bhv)
            {
                break;
            }
            inputs.push(pad);
            let st = crate::speed::read_phase_state(game, frames, tree.objects, obrrt_core::version::current());
            let z = zone(&st);
            let died = start_alive && death_guard.failed(&st);
            if died || view.premature_exit(&start_st, &st) {
                inputs.truncate(t);
                break;
            }
            if z != prev {
                entered = true;
                entry_frames = frames;
                prev = z;
            }
            let (nsig, namask) = objective_scattershot::objectives::coin_clusters::merge_coin_sig(
                prev_level, coin_sig, area_mask, &st,
            );
            coin_sig = nsig;
            area_mask = namask;
            prev_level = st.level;
            if !is_pure_time_stop_cutscene(&st) {
                let mut key = tree.key_with_zone_frames(&st, Some(frames.saturating_sub(entry_frames)));
                view.tag_trial_req_key(&mut key, &st.collected());
                if coin_sig != 0 && tree.tracks_coins(&st) {
                    or_supply_sig_in_key(&mut key, tree, coin_sig);
                }
                let st_busy = tree.busy(&st);
                let group = tree.group(&st);
                let st_wedges = st.wedges().clamp(0, 8) as u8;
                let st_lava = st.action == obrrt_core::ACT_LAVA_BOOST;
                let st_damaged = crate::archive::is_damaged_tier(st_busy, st_wedges, st_lava);
                if view.admits_time(group, frames, entry_frames)
                    && view.wanted_tier(&key, frames, st_damaged)
                    && view.admits(&st)
                    && seen.insert((key.clone(), st_damaged))
                {
                    replay += (t + 1 - chained) as u32;
                    let save = (entered || replay > cfg.replay_max).then(|| view.pack_game(game, z));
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
                        gt_mod64: (st.global_timer & 63) as u8,
                        fight_phase: crate::speed::FightPhase::read(&st, obrrt_core::version::current()),
                        riding_harvest: crate::archive::riding_harvest(&st),
                    });
                }
                break;
            }
        }
    }
    // If a controllable rollout ended mid-air in `ACT_FALL_AFTER_STAR_GRAB` (deterministic
    // zero-control fall before `ACT_STAR_DANCE_*`), settle neutral frames until landing so
    // the archive compares grounded/GP-catch/high-jump star grabs on their true dance-start frame!
    if !cell_busy && last_star_fall && inputs.len() == n {
        for _ in 0..60 {
            let t = inputs.len();
            let frames = cell_frames + t as u32 + 1;
            if frames >= view.trial_cap() {
                break;
            }
            let pad = cfg.constrain(GamePad::default());
            if game.step_game(pad).is_err() {
                break;
            }
            inputs.push(pad);
            let st = crate::speed::read_phase_state(game, frames, tree.objects, obrrt_core::version::current());
            if deaths && view.premature_exit(&start_st, &st) {
                inputs.truncate(t);
                break;
            }
            if st.action != obrrt_core::layout::ACT_FALL_AFTER_STAR_GRAB {
                let z = zone(&st);
                let mut key = tree.key_with_zone_frames(&st, Some(frames.saturating_sub(entry_frames)));
                view.tag_trial_req_key(&mut key, &st.collected());
                if coin_sig != 0 && tree.tracks_coins(&st) {
                    or_supply_sig_in_key(&mut key, tree, coin_sig);
                }
                let st_busy = tree.busy(&st);
                let group = tree.group(&st);
                let st_wedges = st.wedges().clamp(0, 8) as u8;
                let st_lava = st.action == obrrt_core::ACT_LAVA_BOOST;
                let st_damaged = crate::archive::is_damaged_tier(st_busy, st_wedges, st_lava);
                if view.admits_time(group, frames, entry_frames)
                    && view.wanted_tier(&key, frames, st_damaged)
                    && view.admits(&st)
                    && seen.insert((key.clone(), st_damaged))
                {
                    replay += (t + 1 - chained) as u32;
                    let save = ((z != prev) || replay > cfg.replay_max).then(|| view.pack_game(game, z));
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
                        gt_mod64: (st.global_timer & 63) as u8,
                        fight_phase: crate::speed::FightPhase::read(&st, obrrt_core::version::current()),
                        riding_harvest: crate::archive::riding_harvest(&st),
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

/// v125: Pure-RAM frontier-bias snap target dispatched back to the worker
/// whose `w.ga.base` still holds the original cell state (zero `coord_game`,
/// zero 8.3 MB `SaveState` backup!).
struct SnapTarget {
    src: usize,
    node: usize,
    frames: u32,
    p: f32,
    busy: bool,
    start_zone: u32,
    meta: StartMeta,
    recipe: crate::archive::RestoreRecipe,
}

enum AsyncJob {
    /// v124/v125: Fast pellet / PressThrough (including `--guide-m64` guide-aware
    /// `PressThrough` and Phase 0 `pop_busy`!) dispatched to worker threads.
    Pellet {
        src: usize,
        node: usize,
        frames: u32,
        p: f32,
        busy: bool,
        start_zone: u32,
        meta: StartMeta,
        op: Operator,
        inputs: Vec<GamePad>,
        guide_press_through: bool,
        ga_fallback: bool,
        is_prop: bool,
        recipe: crate::archive::RestoreRecipe,
    },
    /// v124/v125: Route-guided speed job (`ReachRoute`, `InverseFollow`, `Trim`,
    /// `macro_escape`) executed on worker threads.
    Route {
        src: usize,
        node: usize,
        frames: u32,
        p: f32,
        busy: bool,
        start_zone: u32,
        meta: StartMeta,
        coin_sig: u16,
        area_mask: u8,
        recipe: crate::archive::RestoreRecipe,
        plan: crate::speed::RoutePlan,
        rng: SmallRng,
    },
    /// v125: Worker-side directive eligibility + selection + optional GA run
    /// directly off `w.ga.base` (ZERO `coord_game`, ZERO 8.3 MB `SaveState`!).
    DirectivePick {
        src: usize,
        node: usize,
        frames: u32,
        p: f32,
        busy: bool,
        start_zone: u32,
        group: u16,
        meta: StartMeta,
        key: Box<[crate::archive::Entry]>,
        guide_anchor: Option<usize>,
        recipe: crate::archive::RestoreRecipe,
        kinds: Arc<BTreeMap<&'static str, KindStats>>,
        stage_kinds: Option<Arc<BTreeMap<&'static str, KindStats>>>,
        rng: SmallRng,
    },
    /// v125: Second half of a frontier-biased directive after the coordinator
    /// picked a closer snap candidate in pure RAM (~5-15 us, ZERO WASM).
    /// Worker's `w.ga.base` STILL holds `orig_node` as a zero-copy backup!
    DirectiveExec {
        orig_src: usize,
        orig_node: usize,
        orig_frames: u32,
        orig_p: f32,
        orig_busy: bool,
        orig_zone: u32,
        orig_meta: StartMeta,
        snap: Option<SnapTarget>,
        obj: Arc<dyn obrrt_core::Objective>,
        eligible: usize,
        rng: SmallRng,
    },
    /// v125: Worker-side `Tech::ShellRejump` incumbent landing-seed expansion
    /// directly off `w.ga.base` (ZERO `coord_game`, ZERO 8.3 MB `SaveState`!).
    ShellRejumpSeed {
        seed: crate::speed::ShellLandingSeed,
        meta: StartMeta,
        recipe: crate::archive::RestoreRecipe,
        rng: SmallRng,
    },
    /// v125: Worker-side single-node graft propagation (Phase 2 or unsolved Explore).
    PropGraft {
        src: usize,
        node: usize,
        frames: u32,
        p: f32,
        busy: bool,
        start_zone: u32,
        meta: StartMeta,
        recipe: crate::archive::RestoreRecipe,
        inputs: Vec<GamePad>,
        unsolved: bool,
    },
    /// v125: Worker-side Phase 1a `--guide-m64` cross-game segment graft +
    /// direct camera-yaw-rotated transplant (restores once into `w.ga.base`,
    /// uses `w.ga.tmp.sync_from(&w.ga.base)` for waits [0,1,2] + transplant!).
    PropGuideGraft {
        src: usize,
        node: usize,
        frames: u32,
        p: f32,
        start_zone: u32,
        meta: StartMeta,
        recipe: crate::archive::RestoreRecipe,
        g_idx: usize,
    },
    /// v125: Worker-side Phase 1b Anchor Suffix Cascade + optional `SoftLens`
    /// GA bridge (zero-copy suffix slice from `route_arc`, zero repeated restores!).
    PropAnchor {
        src: usize,
        node: usize,
        frames: u32,
        p: f32,
        start_zone: u32,
        meta: StartMeta,
        recipe: crate::archive::RestoreRecipe,
        aid: usize,
        e_idx: usize,
        e_kind: crate::speed::AnchorKind,
        e_busy: bool,
        expected_lead: i64,
        rng: SmallRng,
    },
    /// v125: Worker-side Phase 1c pose-matched time-shifted incumbent suffix replay.
    PropPose {
        src: usize,
        node: usize,
        frames: u32,
        p: f32,
        start_zone: u32,
        meta: StartMeta,
        recipe: crate::archive::RestoreRecipe,
        m: usize,
        inc_route: Arc<crate::speed::Route>,
    },
}

impl AsyncJob {
    /// The busy cell this job presses through, if it is a press-through.
    fn busy_src(&self) -> Option<u32> {
        match self {
            AsyncJob::Pellet { src, busy: true, .. } => Some(*src as u32),
            _ => None,
        }
    }
}

/// The coordinator's bookkeeping of `run_async_once`.
struct AsyncDispatch {
    in_flight: usize,
    prop_in_flight: usize,
    max_prop_in_flight: usize,
    /// Per worker, the selector arm of its job: kept through snap and fallback
    /// requests (several workers can expand the same source at once).
    arms: Vec<Option<u8>>,
    /// Per worker, the busy cell it is pressing through.
    pressing: Vec<Option<u32>>,
    /// Workers with no job. A merge by another worker can make work for them.
    idle: std::collections::VecDeque<usize>,
}

/// Offers work to idle workers, longest idle first, until `dispatch` has none left.
/// Those it doesn't reach stay idle and are offered work again at the next merge.
fn feed_idle(
    idle: &mut std::collections::VecDeque<usize>,
    mut dispatch: impl FnMut(usize) -> Result<bool>,
) -> Result<()> {
    while let Some(&wid) = idle.front() {
        if !dispatch(wid)? {
            break;
        }
        idle.pop_front();
    }
    Ok(())
}

enum AsyncDone {
    /// Worker picked an objective with a `steer_target` and kept `w.ga.base`
    /// loaded; coordinator runs pure-RAM `find_snap_candidate` and immediately
    /// replies on `job_txs[wid]` with `AsyncJob::DirectiveExec`.
    WantSnap {
        wid: usize,
        orig_src: usize,
        orig_node: usize,
        orig_frames: u32,
        orig_p: f32,
        orig_busy: bool,
        orig_zone: u32,
        orig_meta: StartMeta,
        obj: Arc<dyn obrrt_core::Objective>,
        eligible: usize,
        req: crate::ga::SnapRequest,
        rng: SmallRng,
    },
    /// Worker found 0 eligible directives (or `!ShellRejump::applies`); fall
    /// back cleanly to a Pellet rollout on the worker pool without burning WASM
    /// on the coordinator.
    FallbackPellet {
        wid: usize,
        src: usize,
        ga_fallback: bool,
        rng: SmallRng,
    },
    /// Completed work item ready for pure-RAM atomic merge on the coordinator.
    Work {
        wid: usize,
        is_prop: bool,
        kind: AsyncDoneKind,
    },
}

enum AsyncDoneKind {
    Pellet {
        op: Operator,
        src: usize,
        p: f32,
        parts: Vec<Rollout>,
        sim_frames: u64,
        ga_fallback: bool,
    },
    Ga {
        /// See [`GaOut`] for `src`, `selected`, `detached` and `p`.
        src: usize,
        selected: usize,
        detached: bool,
        node: usize,
        p: f32,
        parts: Vec<Rollout>,
        kind: Option<&'static str>,
        met: bool,
        eligible: usize,
        sim_frames: u64,
        inv: crate::speed::InverseCounters,
        skipped_inverse_follow: bool,
    },
    PropGraft {
        parts: Vec<Rollout>,
        sim_frames: u64,
        unsolved: bool,
    },
    PropGuideGraft {
        parts: Vec<Rollout>,
        prop_metas: Vec<PropRunMeta>,
        spans: Vec<usize>,
    },
    PropAnchor {
        aid: usize,
        expected_lead: i64,
        parts: Vec<Rollout>,
        prop_metas: Vec<PropRunMeta>,
        bridge_sim: u64,
        soft_bridge: bool,
        max_played: usize,
        suffix_len: usize,
    },
    PropPose {
        parts: Vec<Rollout>,
        prop_metas: Vec<PropRunMeta>,
        waits: Vec<usize>,
    },
}

/// Formats a compact top-N per-directive-kind summary (`kind:tried/met/+cells`),
/// always surfacing any tried proactive tech directives.
pub(crate) fn format_directives_line(kinds: &BTreeMap<&'static str, KindStats>, top_n: usize) -> Option<String> {
    if kinds.is_empty() {
        return None;
    }
    const PROACTIVE_TECH: &[&str] = &[
        "Tech::SquishCancel",
        "Tech::SafeLand",
        "WallKick::Redirect",
        "WallKick::Chain",
        "Tech::BrakingHsg",
        "Tech::PoleRedirect",
        "Tech::BooOverlap",
        "Tech::ShellRejump",
        "Swim::Breaststroke",
    ];
    let mut entries: Vec<(&'static str, KindStats)> = kinds
        .iter()
        .filter(|(_, s)| s.tried > 0)
        .map(|(&k, &s)| (k, s))
        .collect();
    if entries.is_empty() {
        return None;
    }
    entries.sort_by(|a, b| {
        b.1.tried
            .cmp(&a.1.tried)
            .then_with(|| (b.1.added + b.1.improved).cmp(&(a.1.added + a.1.improved)))
            .then_with(|| a.0.cmp(b.0))
    });
    let mut chosen: Vec<(&'static str, KindStats)> = entries.iter().copied().take(top_n).collect();
    // Short inverse windows disappear from the top-N as a run progresses.
    // Keep their cumulative counts visible for diagnosis, in ranked order.
    chosen.extend(entries.into_iter().skip(top_n).filter(|(kind, _)| kind.starts_with("Inverse::")));
    for &tech in PROACTIVE_TECH {
        if let Some(&s) = kinds.get(tech)
            && s.tried > 0
            && !chosen.iter().any(|(k, _)| *k == tech)
        {
            chosen.push((tech, s));
        }
    }
    let line = chosen
        .into_iter()
        .map(|(k, s)| format!("{k}:{}/{}/+{}", s.tried, s.met, s.added + s.improved))
        .collect::<Vec<_>>()
        .join(" ");
    Some(line)
}

#[derive(Default, Clone, Copy)]
pub(crate) struct PropRunMeta {
    pub rejoin_sim: u64,
    pub inv_tried: u64,
    pub inv_hit: u64,
    pub dom_cutoffs: u64,
    pub span: usize,
    pub finished: bool,
    pub goal_reached: bool,
}

#[allow(clippy::too_many_arguments)]
pub(crate) fn play_guide_graft_view<V: RolloutView>(
    game: &mut SM64Game,
    view: &V,
    tree: &Tree,
    cfg: &Config,
    route: &crate::speed::Route,
    src: usize,
    node: usize,
    cell_frames: u32,
    cell_p: f32,
    start_zone: u32,
    meta: StartMeta,
    start_idx: usize,
    wait: usize,
    max_frames: usize,
    budget: &mut crate::speed::PropBudget,
) -> Result<(Rollout, PropRunMeta)> {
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

        let last = route.pts.len().saturating_sub(1).min(route.inputs.len().saturating_sub(1));
        let mut entry_frames = meta.entry_frames;
        let (mut prev_level, mut coin_sig, mut area_mask) = (
            (start_zone / 256) as u16,
            meta.coin_sig,
            meta.area_mask,
        );
        let start_coin_sig = coin_sig;
        let (mut replay, mut chained) = (meta.start_replay, 0usize);
        let version = obrrt_core::version::current();
        let start_st = crate::speed::read_phase_state(
            game,
            cell_frames,
            tree.objects && view.enforce_stage_barriers(),
            version,
        );
        let start_alive = start_st.level != 1 && start_st.alive() && !is_death_action(start_st.action);
        let death_guard = DeathGuard::new(&start_st);
        let mut inputs = Vec::with_capacity(wait.saturating_add(max_frames.min(last.saturating_sub(start_idx)).min(4096)));
        let (mut found, mut seen, mut prev, mut entered) = (Vec::<Found>::new(), HashSet::new(), start_zone, false);
        let min_j = start_idx.min(last);
        let mut j = min_j;
        let mut resync_cd = 0u32;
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
                let admitted = view.admits(&$st);
                let mut key = tree.key(&$st);
                view.tag_trial_req_key(&mut key, &$st.collected());
                if coin_sig != 0 && tree.tracks_coins(&$st) {
                    or_supply_sig_in_key(&mut key, tree, coin_sig);
                }
                let group = tree.group(&$st);
                let st_busy = tree.busy(&$st);
                let st_wedges = $st.wedges().clamp(0, 8) as u8;
                let st_lava = $st.action == obrrt_core::ACT_LAVA_BOOST;
                let st_damaged = crate::archive::is_damaged_tier(st_busy, st_wedges, st_lava);
                if view.wanted_tier(&key, $frames, st_damaged)
                    && admitted
                    && view.admits_time(group, $frames, entry_frames)
                    && seen.insert((key.clone(), st_damaged))
                {
                    replay += ($step_t + 1 - chained) as u32;
                    chained = $step_t + 1;
                    let save = (replay > cfg.replay_max).then(|| view.pack_game($game, z));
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
                        gt_mod64: ($st.global_timer & 63) as u8,
                        fight_phase: crate::speed::FightPhase::read(&$st, version),
                        riding_harvest: crate::archive::riding_harvest(&$st),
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
        let mut goal_reached = false;
        for _ in 0..wait {
            let step_t = inputs.len();
            if cell_frames + step_t as u32 + 1 >= view.trial_cap() {
                wait_ok = false;
                break;
            }
            let pad = cfg.constrain(GamePad::new(0, 0, 0));
            inputs.push(pad);
            if game.step_game(pad).is_err() {
                inputs.truncate(step_t);
                wait_ok = false;
                break;
            }
            let frames = cell_frames + step_t as u32 + 1;
            let st = crate::speed::read_phase_state(game, frames, tree.objects, version);
            let (nsig, namask) = objective_scattershot::objectives::coin_clusters::merge_coin_sig(
                prev_level, coin_sig, area_mask, &st,
            );
            coin_sig = nsig;
            area_mask = namask;
            prev_level = st.level;
            let died = start_alive && death_guard.failed(&st);
            if died || view.premature_exit(&start_st, &st) {
                inputs.truncate(step_t);
                wait_ok = false;
                break;
            }
            record_state!(game, st, step_t, frames);
            if trial_goal_hit(view.trial_goal(), game, &st, tree.busy(&st)) {
                goal_reached = true;
                wait_ok = false;
                break;
            }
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

        let rem = last.saturating_sub(min_j);
        let max_total = wait.saturating_add(max_frames);
        let max_iters = rem.saturating_add(2048).min(max_frames.saturating_add(512));
        let mut iters = 0usize;
        let mut prev_r_trig = false;
        // v115 exact guide-window lead-in. `--guide-m64 --guide-from F` keeps the
        // route states at frames `F+1..` (run.rs pushes the state AFTER each kept
        // input), so `route.pts[0].frame == F+1` and the loop convention is
        // `cur_st == pts[j]` -> play `inputs[j+1]`. A `--seed`/`--load-m64` whose
        // archive cell ends exactly at frame `F` (the state BEFORE the first kept
        // guide input, i.e. `cell_frames + 1 == pts[0].frame`) therefore has no
        // route point at all: the nearest is `pts[0]` (one shell-speed frame,
        // ~50-100u, ahead) and the loop silently drops `inputs[0]`, leaving a
        // permanent 1-frame lag. That is why the `SL:100c` micro-stage at
        // `j=520` reported `med=104u` and failed the Moneybag dupe even at `k=0`
        // (REPORT_v115_us_sl_native_phase_cost_curve.md §3). Replay that first
        // guide input once so a verbatim seed re-enters the guide exactly.
        if wait_ok && !goal_reached
            && min_j == 0
            && !route.inputs.is_empty()
            && cells_before_guide(route.pts[0].frame, cell_frames)
        {
            let step_t = inputs.len();
            if cell_frames + step_t as u32 + 1 < view.trial_cap() {
                let pad = cfg.constrain(route.inputs[0]);
                inputs.push(pad);
                let frames = cell_frames + step_t as u32 + 1;
                if let Some(next) = game.step_game(pad).ok()
                    .map(|_| crate::speed::read_phase_state(game, frames, tree.objects, version))
                    .filter(|st| !view.premature_exit(&start_st, st))
                {
                    cur_st = next;
                    let (nsig, namask) = objective_scattershot::objectives::coin_clusters::merge_coin_sig(
                        prev_level, coin_sig, area_mask, &cur_st,
                    );
                    coin_sig = nsig;
                    area_mask = namask;
                    prev_level = cur_st.level;
                    record_state!(game, cur_st, step_t, frames);
                    if trial_goal_hit(view.trial_goal(), game, &cur_st, tree.busy(&cur_st)) {
                        goal_reached = true;
                    }
                } else {
                    wait_ok = false;
                    inputs.truncate(step_t);
                }
            }
        }
        // v107: poll the v98 cooperative stop between frames. The v85 unlimited
        // freewheel otherwise kept one worker playing thousands of frames after the
        // deadline while `run_async` waited (run2b: 6 min sleep past `--minutes 10`).
        'replay: while !goal_reached && wait_ok && j < last && inputs.len() < max_total && iters < max_iters && !obrrt_search::cancel::requested() {
            // Deterministic per-pass work budget (`max_frames` can be
            // `PROP_HOP_MAX_SPAN = usize::MAX`): never spin past the pass budget.
            if !budget.spend(1) {
                break;
            }
            iters += 1;
            if cell_frames + inputs.len() as u32 + 1 >= view.trial_cap() {
                break;
            }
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
                let pad = cfg.constrain(if cur_st.in_dialog() || cur_st.menu_mode >= 0 || cur_st.act_select {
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
                cur_st = crate::speed::read_phase_state(game, frames, tree.objects, version);
                if view.premature_exit(&start_st, &cur_st) {
                    inputs.truncate(step_t);
                    break;
                }
                record_state!(game, cur_st, step_t, frames);
                if trial_goal_hit(view.trial_goal(), game, &cur_st, tree.busy(&cur_st)) {
                    goal_reached = true;
                    break;
                }
                continue;
            } else {
                sync_hold = 0;
            }
            if j >= last {
                break;
            }
            if resync_cd > 0 {
                resync_cd -= 1;
            } else if let Some(new_j) = crate::speed::guide_transplant_phase_resync_j(&cur_st, &route, j, min_j) {
                j = new_j;
                resync_cd = 6;
            }
            let step_t = inputs.len();
            let raw_pad = crate::speed::inverse_step_pad(&cur_st, &route, j, last, cfg);
            let pad = crate::speed::sync_guide_camera_button(
                raw_pad,
                &cur_st,
                route.pts[j].cam_selection,
                route.guide_mode,
                prev_r_trig,
                crate::speed::upcoming_u_cbuttons(&route, j),
                cfg,
            );
            prev_r_trig = (pad.button & obrrt_core::buttons::R_TRIG) != 0;
            j += 1;
            inputs.push(pad);
            if game.step_game(pad).is_err() {
                inputs.truncate(step_t);
                break;
            }
            let frames = cell_frames + step_t as u32 + 1;
            let st = crate::speed::read_phase_state(game, frames, tree.objects, version);
            let z = zone(&st);
            let (nsig, namask) = objective_scattershot::objectives::coin_clusters::merge_coin_sig(
                prev_level, coin_sig, area_mask, &st,
            );
            coin_sig = nsig;
            area_mask = namask;
            prev_level = st.level;

            let coin_bad = view.enforce_stage_barriers()
                && st.controllable()
                && !st.act_select
                && tree.tracks_coins(&st)
                && should_enforce_coin_feasibility(view.trial_goal(), &start_st, start_coin_sig, &st)
                && !objective_scattershot::objectives::coin_clusters::is_coin_feasible(&st, coin_sig);
            let died = start_alive && death_guard.failed(&st);
            let early_non_100c = view.enforce_stage_barriers()
                && tree.require_100c_first(&start_st)
                && (1..=15).contains(&start_st.course)
                && !start_st.has_star(start_st.course, 6)
                && st.stars > start_st.stars
                && !st.has_star(start_st.course, 6)
                || view.premature_exit(&start_st, &st);

            let mut hard_abort = coin_bad || died || early_non_100c;
            let mut want_rejoin = hard_abort;
            let mut guide_locked = false;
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
                        if d2 <= good_dist * good_dist {
                            guide_locked = route.guide_mode;
                        }
                        if d2 <= good_dist * good_dist
                            && !st.modal()
                            && cp.as_ref().is_none_or(|c| j >= c.j + 4)
                        {
                            // Record state before checkpointing so found_len includes this frame.
                            let recorded = record_state!(game, st, step_t, frames);
                            if trial_goal_hit(view.trial_goal(), game, &st, tree.busy(&st)) {
                                goal_reached = true;
                                break;
                            }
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
                            let locked_or_beat_ref = route.guide_mode || frames < rp.frame;
                            if dom.step(cur_st.controllable() && !cur_st.modal(), recorded, locked_or_beat_ref) {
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
                if let Some((bridge, matched_k, rejoin_sim)) = crate::speed::try_analytical_rejoin(
                    game,
                    tree,
                    &route,
                    cfg,
                    &c.save,
                    c.frame,
                    c.j,
                    j,
                    last,
                    good_dist,
                    c.coin_sig,
                    c.area_mask,
                    view.enforce_stage_barriers(),
                    None,
                    &mut rejoin_sim_frames,
                ) {
                    budget.spend(rejoin_sim);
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
                        if cell_frames + bt as u32 + 1 >= view.trial_cap() {
                            break;
                        }
                        inputs.push(bpad);
                        game.step_game(bpad)?;
                        let bfr = cell_frames + bt as u32 + 1;
                        b_st = crate::speed::read_phase_state(game, bfr, tree.objects, version);
                        if view.premature_exit(&start_st, &b_st) {
                            inputs.truncate(bt);
                            break 'replay;
                        }
                        let (nsig, namask) = objective_scattershot::objectives::coin_clusters::merge_coin_sig(
                            prev_level, coin_sig, area_mask, &b_st,
                        );
                        coin_sig = nsig;
                        area_mask = namask;
                        prev_level = b_st.level;
                        record_state!(game, b_st, bt, bfr);
                        if trial_goal_hit(view.trial_goal(), game, &b_st, tree.busy(&b_st)) {
                            goal_reached = true;
                            break;
                        }
                    }
                    if goal_reached {
                        break;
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
            if trial_goal_hit(view.trial_goal(), game, &st, tree.busy(&st)) {
                goal_reached = true;
                break;
            }
            cur_st = st;
            let beat_ref = guide_locked || (!route.guide_mode && j < route.pts.len() && frames < route.pts[j].frame);
            if dom.step(cur_st.controllable() && !cur_st.modal(), recorded, beat_ref) {
                dom_cutoffs += 1;
                break;
            }
        }

        let span = j.saturating_sub(start_idx);
        let finished = goal_reached || (wait_ok && j >= last);
        Ok((
            Rollout { src, node, frames: cell_frames, p: cell_p, inputs, found },
            PropRunMeta {
                rejoin_sim: rejoin_sim_frames,
                inv_tried: inv_rejoins_tried,
                inv_hit: inv_rejoins_hit,
                dom_cutoffs,
                span,
                finished,
                goal_reached,
            },
        ))
}



#[allow(clippy::too_many_arguments)]
pub(crate) fn play_guide_transplant_view<V: RolloutView>(
    game: &mut SM64Game,
    view: &V,
    tree: &Tree,
    cfg: &Config,
    route: &crate::speed::Route,
    src: usize,
    node: usize,
    cell_frames: u32,
    cell_p: f32,
    start_zone: u32,
    meta: StartMeta,
    start_idx: usize,
    max_frames: usize,
) -> Result<(Rollout, usize)> {
        struct TransplantCp {
            save: SaveState,
            j: usize,
            inputs_len: usize,
            found_len: usize,
            coin_sig: u16,
            area_mask: u8,
            prev_level: u16,
            prev: u32,
            entered: bool,
            entry_frames: u32,
            replay: u32,
            chained: usize,
            prev_r_trig: bool,
        }

        let last = route.pts.len().saturating_sub(1).min(route.inputs.len().saturating_sub(1));
        let mut entry_frames = meta.entry_frames;
        let (mut prev_level, mut coin_sig, mut area_mask) = (
            (start_zone / 256) as u16,
            meta.coin_sig,
            meta.area_mask,
        );
        let start_coin_sig = coin_sig;
        let (mut replay, mut chained) = (meta.start_replay, 0usize);
        let version = obrrt_core::version::current();
        let start_st = crate::speed::read_phase_state(
            game,
            cell_frames,
            tree.objects && view.enforce_stage_barriers(),
            version,
        );
        let start_alive = start_st.level != 1 && start_st.alive() && !is_death_action(start_st.action);
        let death_guard = DeathGuard::new(&start_st);
        let min_j = start_idx.min(last);
        let mut j = min_j;
        let mut resync_cd = 0u32;
        let mut inputs = Vec::with_capacity(max_frames.min(last.saturating_sub(j)).min(4096));
        let (mut found, mut seen, mut prev, mut entered) = (Vec::<Found>::new(), HashSet::new(), start_zone, false);
        let mut cur_st = start_st.clone();
        let mut prev_r_trig = false;
        let mut sync_hold = 0u32;
        let mut zone_streak = 0usize;
        let mut off_streak = 0usize;
        let mut clean_streak = 0usize;
        let mut micro_repairs = 0usize;
        let mut cp_ring: std::collections::VecDeque<TransplantCp> = std::collections::VecDeque::with_capacity(4);
        let corr_lim = cfg.speed.corridor.unwrap_or(500.0).clamp(450.0, 900.0);

        macro_rules! record_transplant_state {
            ($game:expr, $st:expr, $step_t:expr, $frames:expr, $z:expr) => {{
                if $z != prev {
                    entered = true;
                    entry_frames = $frames;
                    prev = $z;
                }
                let admitted = view.admits(&$st);
                let mut key = tree.key(&$st);
                view.tag_trial_req_key(&mut key, &$st.collected());
                if coin_sig != 0 && tree.tracks_coins(&$st) {
                    or_supply_sig_in_key(&mut key, tree, coin_sig);
                }
                let group = tree.group(&$st);
                let st_busy = tree.busy(&$st);
                let st_wedges = $st.wedges().clamp(0, 8) as u8;
                let st_lava = $st.action == obrrt_core::ACT_LAVA_BOOST;
                let st_damaged = crate::archive::is_damaged_tier(st_busy, st_wedges, st_lava);
                if view.wanted_tier(&key, $frames, st_damaged)
                    && admitted
                    && view.admits_time(group, $frames, entry_frames)
                    && seen.insert((key.clone(), st_damaged))
                {
                    replay += ($step_t + 1 - chained) as u32;
                    chained = $step_t + 1;
                    let save = (replay > cfg.replay_max).then(|| view.pack_game($game, $z));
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
                        zone: $z,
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
                        gt_mod64: ($st.global_timer & 63) as u8,
                        fight_phase: crate::speed::FightPhase::read(&$st, version),
                        riding_harvest: crate::archive::riding_harvest(&$st),
                    });
                    entered = false;
                }
            }};
        }

        // v115: exact guide-window lead-in (see `play_guide_graft`): a graft
        // source that ends exactly at `--guide-from` is missing the first kept
        // guide input, so replay it once before the verbatim transplant loop.
        let mut stop_after_lead_in = false;
        if min_j == 0 && !route.inputs.is_empty() && cells_before_guide(route.pts[0].frame, cell_frames) {
            let step_t = inputs.len();
            if cell_frames + step_t as u32 + 1 < view.trial_cap() {
                let pad = cfg.constrain(route.inputs[0]);
                inputs.push(pad);
                let frames = cell_frames + step_t as u32 + 1;
                if let Some(next) = game.step_game(pad).ok()
                    .map(|_| crate::speed::read_phase_state(game, frames, tree.objects, version))
                    .filter(|st| !view.premature_exit(&start_st, st))
                {
                    cur_st = next;
                    let z = zone(&cur_st);
                    let (nsig, namask) = objective_scattershot::objectives::coin_clusters::merge_coin_sig(
                        prev_level, coin_sig, area_mask, &cur_st,
                    );
                    coin_sig = nsig;
                    area_mask = namask;
                    prev_level = cur_st.level;
                    record_transplant_state!(game, cur_st, step_t, frames, z);
                    if trial_goal_hit(view.trial_goal(), game, &cur_st, tree.busy(&cur_st)) {
                        stop_after_lead_in = true;
                    }
                } else {
                    stop_after_lead_in = true;
                    inputs.truncate(step_t);
                }
            }
        }

        // v107: wind down on the cooperative stop (see `play_guide_graft`).
        'replay: while !stop_after_lead_in && j < last && inputs.len() < max_frames && !obrrt_search::cancel::requested() {
            if cell_frames + inputs.len() as u32 + 1 >= view.trial_cap() {
                break;
            }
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
                let pad = cfg.constrain(if cur_st.in_dialog() || cur_st.menu_mode >= 0 || cur_st.act_select {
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
                cur_st = crate::speed::read_phase_state(game, frames, tree.objects, version);
                if view.premature_exit(&start_st, &cur_st) {
                    inputs.truncate(step_t);
                    break;
                }
                let cz = zone(&cur_st);
                record_transplant_state!(game, cur_st, step_t, frames, cz);
                if trial_goal_hit(view.trial_goal(), game, &cur_st, tree.busy(&cur_st)) {
                    break;
                }
                continue;
            } else {
                sync_hold = 0;
            }
            if j >= last {
                break;
            }
            if resync_cd > 0 {
                resync_cd -= 1;
            } else if let Some(new_j) = crate::speed::guide_transplant_phase_resync_j(&cur_st, &route, j, min_j) {
                j = new_j;
                resync_cd = 6;
            }
            let step_t = inputs.len();
            let pad = crate::speed::guide_transplant_step_pad(&cur_st, &route, j, prev_r_trig, cfg);
            prev_r_trig = (pad.button & obrrt_core::buttons::R_TRIG) != 0;
            j += 1;
            inputs.push(pad);
            if game.step_game(pad).is_err() {
                inputs.truncate(step_t);
                break;
            }
            let frames = cell_frames + step_t as u32 + 1;
            let st = crate::speed::read_phase_state(game, frames, tree.objects, version);
            let z = zone(&st);
            let (nsig, namask) = objective_scattershot::objectives::coin_clusters::merge_coin_sig(
                prev_level, coin_sig, area_mask, &st,
            );
            coin_sig = nsig;
            area_mask = namask;
            prev_level = st.level;

            let coin_bad = view.enforce_stage_barriers()
                && st.controllable()
                && !st.act_select
                && tree.tracks_coins(&st)
                && should_enforce_coin_feasibility(view.trial_goal(), &start_st, start_coin_sig, &st)
                && !objective_scattershot::objectives::coin_clusters::is_coin_feasible(&st, coin_sig);
            let died = start_alive && death_guard.failed(&st);
            let early_non_100c = view.enforce_stage_barriers()
                && tree.require_100c_first(&start_st)
                && (1..=15).contains(&start_st.course)
                && !start_st.has_star(start_st.course, 6)
                && st.stars > start_st.stars
                && !st.has_star(start_st.course, 6)
                || view.premature_exit(&start_st, &st);

            // Local micro-jitter repair: if a verbatim transplant followed cleanly for >=10f
            // and then diverged (e.g. 0.46u cross-ROM drift causing ACT_WALKING->ACT_FREEFALL),
            // probe up to 10 tiny stick/button tweaks over the preceding 8..20 frames!
            let rp_now = &route.pts[j];
            let diverged = !coin_bad
                && !early_non_100c
                && (died || crate::speed::guide_transplant_diverged(&st, rp_now, clean_streak));
            if diverged
                && micro_repairs < 3
                && let Some(cp_idx) = cp_ring.iter().rposition(|c| {
                    let win = inputs.len().saturating_sub(c.inputs_len);
                    (8..=20).contains(&win)
                })
            {
                let cp = cp_ring[cp_idx].save.clone();
                let cp_in_len = cp_ring[cp_idx].inputs_len;
                let cp_j = cp_ring[cp_idx].j;
                let base_slice: Vec<GamePad> = inputs[cp_in_len..].to_vec();
                let orig_save = game.save_state();
                let cur_d2 = {
                    let dx = st.pos[0] - rp_now.pos[0];
                    let dy = st.pos[1] - rp_now.pos[1];
                    let dz = st.pos[2] - rp_now.pos[2];
                    dx * dx + dy * dy + dz * dz
                };
                let cur_air_bad = died || (((st.action & obrrt_core::layout::ACT_FLAG_AIR) != 0) != rp_now.airborne);
                let cur_act_bad = cur_air_bad || (rp_now.action != 0 && st.action != rp_now.action);
                let mut best_repair: Option<(f32, Vec<GamePad>)> = None;
                for &rep in &crate::speed::GUIDE_MICRO_REPAIRS {
                    let cand_pads = crate::speed::apply_guide_micro_repair(&base_slice, rep);
                    if game.load_state(&cp).is_err() {
                        continue;
                    }
                    let mut ok = true;
                    let mut last_s = start_st.clone();
                    for (k, &cpad) in cand_pads.iter().enumerate() {
                        let applied = cfg.constrain(cpad);
                        if game.step_game(applied).is_err() {
                            ok = false;
                            break;
                        }
                        if k + 1 == cand_pads.len() {
                            last_s = read_state(game, cell_frames + (cp_in_len + k + 1) as u32, false);
                        }
                    }
                    if !ok || !last_s.alive() || is_death_action(last_s.action) || zone(&last_s) != rp_now.phase.0 {
                        continue;
                    }
                    let rep_air = (last_s.action & obrrt_core::layout::ACT_FLAG_AIR) != 0;
                    if rep_air != rp_now.airborne {
                        continue;
                    }
                    let rep_act_fixed = rp_now.action != 0 && cur_act_bad && last_s.action == rp_now.action;
                    let dx = last_s.pos[0] - rp_now.pos[0];
                    let dy = last_s.pos[1] - rp_now.pos[1];
                    let dz = last_s.pos[2] - rp_now.pos[2];
                    let d2 = dx * dx + dy * dy + dz * dz;
                    if d2 <= 35.0 * 35.0 && (cur_air_bad || rep_act_fixed || d2 + 1.0 < cur_d2) {
                        if best_repair.as_ref().is_none_or(|(bd2, _)| d2 < *bd2) {
                            best_repair = Some((d2, cand_pads));
                        }
                    }
                }
                micro_repairs += 1;
                if let Some((_, win_pads)) = best_repair {
                    let cp_ref = cp_ring.remove(cp_idx).unwrap();
                    cp_ring.clear();
                    inputs.truncate(cp_ref.inputs_len);
                    for f in found.drain(cp_ref.found_len..) {
                        seen.remove(&(f.key, crate::archive::is_damaged_tier(f.busy, f.wedges, f.lava_boost)));
                    }
                    coin_sig = cp_ref.coin_sig;
                    area_mask = cp_ref.area_mask;
                    prev_level = cp_ref.prev_level;
                    prev = cp_ref.prev;
                    entered = cp_ref.entered;
                    entry_frames = cp_ref.entry_frames;
                    replay = cp_ref.replay;
                    chained = cp_ref.chained;
                    prev_r_trig = cp_ref.prev_r_trig;
                    j = cp_j;
                    game.load_state(&cp_ref.save)?;
                    let mut rep_st = cur_st.clone();
                    let mut rep_hit_goal = false;
                    for rpad in win_pads {
                        let applied = cfg.constrain(rpad);
                        let bt = inputs.len();
                        if cell_frames + bt as u32 + 1 >= view.trial_cap() {
                            break;
                        }
                        inputs.push(applied);
                        game.step_game(applied)?;
                        j = (j + 1).min(last);
                        let bfr = cell_frames + bt as u32 + 1;
                        rep_st = crate::speed::read_phase_state(game, bfr, tree.objects, version);
                        if view.premature_exit(&start_st, &rep_st) {
                            inputs.truncate(bt);
                            break 'replay;
                        }
                        let bz = zone(&rep_st);
                        let (nsig, namask) = objective_scattershot::objectives::coin_clusters::merge_coin_sig(
                            prev_level, coin_sig, area_mask, &rep_st,
                        );
                        coin_sig = nsig;
                        area_mask = namask;
                        prev_level = rep_st.level;
                        record_transplant_state!(game, rep_st, bt, bfr, bz);
                        if trial_goal_hit(view.trial_goal(), game, &rep_st, tree.busy(&rep_st)) {
                            rep_hit_goal = true;
                            break;
                        }
                    }
                    if rep_hit_goal {
                        break;
                    }
                    cur_st = rep_st;
                    clean_streak = 4;
                    off_streak = 0;
                    zone_streak = 0;
                    continue;
                } else {
                    let _ = game.load_state(&orig_save);
                }
            }

            if coin_bad || died || early_non_100c {
                inputs.truncate(step_t);
                break;
            }

            record_transplant_state!(game, st, step_t, frames, z);
            if trial_goal_hit(view.trial_goal(), game, &st, tree.busy(&st)) {
                break;
            }

            if st.controllable() {
                let rp = &route.pts[j];
                if rp.phase.0 != z {
                    zone_streak += 1;
                    clean_streak = 0;
                    if zone_streak >= 45 {
                        break;
                    }
                } else {
                    zone_streak = 0;
                    let dx = st.pos[0] - rp.pos[0];
                    let dy = st.pos[1] - rp.pos[1];
                    let dz = st.pos[2] - rp.pos[2];
                    let d2 = dx * dx + dy * dy + dz * dz;
                    if d2 > corr_lim * corr_lim {
                        off_streak += 1;
                        clean_streak = 0;
                        if off_streak >= 45 {
                            break;
                        }
                    } else {
                        off_streak = 0;
                        let st_air = (st.action & obrrt_core::layout::ACT_FLAG_AIR) != 0;
                        if !st.modal() && st_air == rp.airborne && d2 <= 45.0 * 45.0 {
                            clean_streak += 1;
                            if clean_streak >= 4 && (clean_streak % 4 == 0) {
                                if cp_ring.len() >= 4 {
                                    cp_ring.pop_front();
                                }
                                cp_ring.push_back(TransplantCp {
                                    save: game.save_state(),
                                    j,
                                    inputs_len: inputs.len(),
                                    found_len: found.len(),
                                    coin_sig,
                                    area_mask,
                                    prev_level,
                                    prev,
                                    entered,
                                    entry_frames,
                                    replay,
                                    chained,
                                    prev_r_trig,
                                });
                            }
                        } else {
                            clean_streak = 0;
                        }
                    }
                }
            } else {
                clean_streak = 0;
            }
            cur_st = st;
        }
        let span = j.saturating_sub(start_idx);
        Ok((Rollout { src, node, frames: cell_frames, p: cell_p, inputs, found }, span))
}


#[allow(clippy::too_many_arguments)]
pub(crate) fn play_press_through_with_guide_view<V: RolloutView>(
    game: &mut SM64Game,
    view: &V,
    tree: &Tree,
    cfg: &Config,
    route: &crate::speed::Route,
    src: usize,
    node: usize,
    cell_frames: u32,
    cell_p: f32,
    start_zone: u32,
    meta: StartMeta,
    press_pads: Vec<GamePad>,
) -> Result<Rollout> {
        let last = route.pts.len().saturating_sub(1).min(route.inputs.len().saturating_sub(1));
        let mut entry_frames = meta.entry_frames;
        let (mut prev_level, mut coin_sig, mut area_mask) = (
            (start_zone / 256) as u16,
            meta.coin_sig,
            meta.area_mask,
        );
        let (mut replay, mut chained) = (meta.start_replay, 0usize);
        let version = obrrt_core::version::current();
        let start_st = read_state(game, cell_frames, false);
        let start_alive = start_st.level != 1 && start_st.alive() && !is_death_action(start_st.action);
        let death_guard = DeathGuard::new(&start_st);
        let corr_lim = cfg.speed.corridor.unwrap_or(500.0).clamp(450.0, 900.0);

        let mut inputs = Vec::with_capacity(press_pads.len().max(512).min(4096));
        let (mut found, mut seen, mut prev, mut entered) = (Vec::<Found>::new(), HashSet::new(), start_zone, false);
        let mut guide_j: Option<usize> = None;
        let mut guide_steps = 0usize;
        let mut prev_r_trig = false;
        let mut sync_hold = 0u32;
        let mut zone_streak = 0usize;
        let mut off_streak = 0usize;
        let mut cur_st = start_st.clone();
        let mut press_i = 0usize;

        loop {
            let step_t = inputs.len();
            if cell_frames + step_t as u32 + 1 >= view.trial_cap() {
                break;
            }
            let pad = if let Some(j) = guide_j {
                if j >= last || guide_steps >= crate::speed::GUIDE_TRANSPLANT_MAX_FRAMES {
                    break;
                }
                let cur_ctrl = cur_st.controllable() && !cur_st.modal();
                let mut cur_j = j;
                if cur_ctrl && !route.pts[cur_j].controllable {
                    let cz = zone(&cur_st);
                    let scan_hi = (cur_j + 45).min(last);
                    if let Some(k) = (cur_j + 1..=scan_hi).find(|&k| route.pts[k].controllable && route.pts[k].phase.0 == cz) {
                        cur_j = k;
                        sync_hold = 0;
                    }
                } else if !cur_ctrl && route.pts[cur_j].controllable && sync_hold < 30 {
                    sync_hold += 1;
                    guide_j = Some(cur_j);
                    let p = cfg.constrain(if cur_st.in_dialog() || cur_st.menu_mode >= 0 || cur_st.act_select {
                        if ((cell_frames + step_t as u32) & 1) == 0 {
                            GamePad::new(obrrt_core::buttons::A_BUTTON, 0, 0)
                        } else {
                            GamePad::new(0, 0, 0)
                        }
                    } else {
                        GamePad::new(0, 0, 0)
                    });
                    inputs.push(p);
                    if game.step_game(p).is_err() {
                        inputs.truncate(step_t);
                        break;
                    }
                    let frames = cell_frames + step_t as u32 + 1;
                    cur_st = crate::speed::read_phase_state(game, frames, tree.objects, version);
                    if view.premature_exit(&start_st, &cur_st) {
                        inputs.truncate(step_t);
                        break;
                    }
                    continue;
                } else {
                    sync_hold = 0;
                }
                if cur_j >= last {
                    break;
                }
                let p = crate::speed::guide_transplant_step_pad(&cur_st, &route, cur_j, prev_r_trig, cfg);
                prev_r_trig = (p.button & obrrt_core::buttons::R_TRIG) != 0;
                guide_j = Some(cur_j + 1);
                guide_steps += 1;
                p
            } else {
                if press_i >= press_pads.len() {
                    break;
                }
                let p = if is_pure_time_stop_cutscene(&cur_st) {
                    cfg.constrain(GamePad::default())
                } else {
                    press_pads[press_i]
                };
                press_i += 1;
                p
            };

            inputs.push(pad);
            if game.step_game(pad).is_err() {
                inputs.truncate(step_t);
                break;
            }
            let frames = cell_frames + step_t as u32 + 1;
            let st = crate::speed::read_phase_state(game, frames, tree.objects, version);
            let z = zone(&st);
            let (nsig, namask) = objective_scattershot::objectives::coin_clusters::merge_coin_sig(
                prev_level, coin_sig, area_mask, &st,
            );
            coin_sig = nsig;
            area_mask = namask;
            prev_level = st.level;

            let died = start_alive && death_guard.failed(&st);
            if died || view.premature_exit(&start_st, &st) {
                inputs.truncate(step_t);
                break;
            }

            if z != prev {
                entered = true;
                entry_frames = frames;
                prev = z;
            }
            let admitted = view.admits(&st);
            let mut key = tree.key(&st);
            view.tag_trial_req_key(&mut key, &st.collected());
            if coin_sig != 0 && tree.tracks_coins(&st) {
                or_supply_sig_in_key(&mut key, tree, coin_sig);
            }
            let group = tree.group(&st);
            let st_busy = tree.busy(&st);
            let st_wedges = st.wedges().clamp(0, 8) as u8;
            let st_lava = st.action == obrrt_core::ACT_LAVA_BOOST;
            let st_damaged = crate::archive::is_damaged_tier(st_busy, st_wedges, st_lava);
            if view.wanted_tier(&key, frames, st_damaged)
                && admitted
                && view.admits_time(group, frames, entry_frames)
                && seen.insert((key.clone(), st_damaged))
            {
                replay += (step_t + 1 - chained) as u32;
                chained = step_t + 1;
                let save = (replay > cfg.replay_max).then(|| view.pack_game(game, z));
                if save.is_some() {
                    replay = 0;
                }
                let pos = st.pos.map(|v| v.clamp(i16::MIN as f32, i16::MAX as f32) as i16);
                found.push(Found {
                    key,
                    t: step_t,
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
                    gt_mod64: (st.global_timer & 63) as u8,
                    fight_phase: crate::speed::FightPhase::read(&st, version),
                    riding_harvest: crate::archive::riding_harvest(&st),
                });
                entered = false;
            }
            if trial_goal_hit(view.trial_goal(), game, &st, st_busy) {
                break;
            }

            if guide_j.is_none() && st.controllable() && !st.modal() {
                if let Some((g_idx, d)) = route.guide_anchor_state(&st)
                    && d <= corr_lim
                    && g_idx + 4 < last
                    && crate::speed::guide_graft_coin_ok(
                        st.coins,
                        route.pts[g_idx].coins,
                        route.guide_gains_coins,
                        view.trial_goal(),
                    )
                {
                    guide_j = Some(g_idx);
                }
            } else if let Some(j) = guide_j
                && st.controllable()
                && j < route.pts.len()
            {
                let rp = &route.pts[j];
                if rp.phase.0 != z {
                    zone_streak += 1;
                    if zone_streak >= 45 {
                        break;
                    }
                } else {
                    zone_streak = 0;
                    let dx = st.pos[0] - rp.pos[0];
                    let dy = st.pos[1] - rp.pos[1];
                    let dz = st.pos[2] - rp.pos[2];
                    if dx * dx + dy * dy + dz * dz > corr_lim * corr_lim {
                        off_streak += 1;
                        if off_streak >= 45 {
                            break;
                        }
                    } else {
                        off_streak = 0;
                    }
                }
            }
            cur_st = st;
        }
        Ok(Rollout { src, node, frames: cell_frames, p: cell_p, inputs, found })
}


#[allow(clippy::too_many_arguments)]
pub(crate) fn play_suffix_on_route_view<V: RolloutView>(
    game: &mut SM64Game,
    view: &V,
    tree: &Tree,
    cfg: &Config,
    route_ref: Option<&crate::speed::Route>,
    src: usize,
    node: usize,
    cell_frames: u32,
    cell_p: f32,
    start_zone: u32,
    meta: StartMeta,
    e_idx: usize,
    suffix: &[GamePad],
    prefix: &[GamePad],
    budget: &mut crate::speed::PropBudget,
) -> Result<(Rollout, PropRunMeta)> {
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

        let mut entry_frames = meta.entry_frames;
        let (mut prev_level, mut coin_sig, mut area_mask) = (
            (start_zone / 256) as u16,
            meta.coin_sig,
            meta.area_mask,
        );
        let start_coin_sig = coin_sig;
        let (mut replay, mut chained) = (meta.start_replay, 0usize);
        let version = obrrt_core::version::current();
        let start_st = crate::speed::read_phase_state(
            game,
            cell_frames,
            tree.objects && view.enforce_stage_barriers(),
            version,
        );
        let start_alive = start_st.level != 1 && start_st.alive() && !is_death_action(start_st.action);
        let death_guard = DeathGuard::new(&start_st);
        let pre_len = prefix.len();
        let mut inputs = Vec::with_capacity((pre_len + suffix.len()).min(4096));
        let (mut found, mut seen, mut prev, mut entered) = (Vec::<Found>::new(), HashSet::new(), start_zone, false);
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
                let mut key = tree.key(&$st);
                view.tag_trial_req_key(&mut key, &$st.collected());
                if coin_sig != 0 && tree.tracks_coins(&$st) {
                    or_supply_sig_in_key(&mut key, tree, coin_sig);
                }
                let group = tree.group(&$st);
                let st_busy = tree.busy(&$st);
                let st_wedges = $st.wedges().clamp(0, 8) as u8;
                let st_lava = $st.action == obrrt_core::ACT_LAVA_BOOST;
                let st_damaged = crate::archive::is_damaged_tier(st_busy, st_wedges, st_lava);
                if view.wanted_tier(&key, $frames, st_damaged)
                    && $admitted
                    && view.admits_time(group, $frames, entry_frames)
                    && seen.insert((key.clone(), st_damaged))
                {
                    replay += ($step_t + 1 - chained) as u32;
                    chained = $step_t + 1;
                    let save = (replay > cfg.replay_max).then(|| view.pack_game($game, z));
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
                        gt_mod64: ($st.global_timer & 63) as u8,
                        fight_phase: crate::speed::FightPhase::read(&$st, version),
                        riding_harvest: crate::archive::riding_harvest(&$st),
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
        let mut goal_reached = false;
        for &raw in prefix {
            let step_t = inputs.len();
            if cell_frames + step_t as u32 + 1 >= view.trial_cap() {
                prefix_ok = false;
                break;
            }
            let pad = cfg.constrain(raw);
            inputs.push(pad);
            if game.step_game(pad).is_err() {
                inputs.truncate(step_t);
                prefix_ok = false;
                break;
            }
            let frames = cell_frames + step_t as u32 + 1;
            let st = crate::speed::read_phase_state(game, frames, tree.objects, version);
            let (nsig, namask) = objective_scattershot::objectives::coin_clusters::merge_coin_sig(
                prev_level, coin_sig, area_mask, &st,
            );
            coin_sig = nsig;
            area_mask = namask;
            prev_level = st.level;
            let coin_bad = view.enforce_stage_barriers()
                && st.controllable()
                && !st.act_select
                && tree.tracks_coins(&st)
                && should_enforce_coin_feasibility(view.trial_goal(), &start_st, start_coin_sig, &st)
                && !objective_scattershot::objectives::coin_clusters::is_coin_feasible(&st, coin_sig);
            let died = start_alive && death_guard.failed(&st);
            let early_non_100c = view.enforce_stage_barriers()
                && tree.require_100c_first(&start_st)
                && (1..=15).contains(&start_st.course)
                && !start_st.has_star(start_st.course, 6)
                && st.stars > start_st.stars
                && !st.has_star(start_st.course, 6)
                || view.premature_exit(&start_st, &st);
            if coin_bad || died || early_non_100c {
                inputs.truncate(step_t);
                prefix_ok = false;
                break;
            }
            let admitted = view.admits(&st);
            record_state!(game, st, step_t, frames, admitted);
            if trial_goal_hit(view.trial_goal(), game, &st, tree.busy(&st)) {
                goal_reached = true;
                prefix_ok = false;
                break;
            }
            cur_st = st;
        }

        // 2. Unlimited freewheeling suffix replay with Tier-A closed-loop inverse tracking +
        //    Tier-B analytical rejoins, bounded only by route end / `--speed-to` / `--trial-goal`
        //    / `trial_cap`, genuine divergence, or dominance early-cutoff.
        let mut r_idx = e_idx;
        let last = match route_ref {
            Some(r) => {
                let mut end = (e_idx + suffix.len())
                    .min(r.pts.len().saturating_sub(1))
                    .min(r.inputs.len().saturating_sub(1));
                if !r.guide_mode && cfg.speed.to_frame > 0 {
                    end = end.min((cfg.speed.to_frame as usize).saturating_add(600));
                }
                end
            }
            None => e_idx + suffix.len(),
        };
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

        let span_rem = last.saturating_sub(e_idx);
        let max_total = pre_len.saturating_add(span_rem).saturating_add(512);
        let max_iters = span_rem.saturating_add(1024);
        let mut iters = 0usize;
        // v107: wind down on the cooperative stop (see `play_guide_graft`).
        'replay: while prefix_ok && r_idx < last && inputs.len() < max_total && iters < max_iters && !obrrt_search::cancel::requested() {
            // Deterministic per-pass work budget: an unlimited freewheeling hop
            // (`PROP_HOP_MAX_SPAN = usize::MAX`) must never monopolise the main
            // thread past `PROP_CALL_FRAME_BUDGET`; the pass resumes next merge.
            if !budget.spend(1) {
                break;
            }
            iters += 1;
            let step_t = inputs.len();
            if cell_frames + step_t as u32 + 1 >= view.trial_cap() {
                break;
            }
            let pad = if let Some(r) = route_ref {
                crate::speed::inverse_step_pad(&cur_st, r, r_idx, last, cfg)
            } else {
                let si = r_idx - e_idx;
                cfg.constrain(suffix[si])
            };
            r_idx += 1;
            inputs.push(pad);
            if game.step_game(pad).is_err() {
                inputs.truncate(step_t);
                break;
            }
            let frames = cell_frames + step_t as u32 + 1;
            let st = crate::speed::read_phase_state(game, frames, tree.objects, version);
            let z = zone(&st);
            let (nsig, namask) = objective_scattershot::objectives::coin_clusters::merge_coin_sig(
                prev_level, coin_sig, area_mask, &st,
            );
            coin_sig = nsig;
            area_mask = namask;
            prev_level = st.level;
            let coin_bad = view.enforce_stage_barriers()
                && st.controllable()
                && !st.act_select
                && tree.tracks_coins(&st)
                && should_enforce_coin_feasibility(view.trial_goal(), &start_st, start_coin_sig, &st)
                && !objective_scattershot::objectives::coin_clusters::is_coin_feasible(&st, coin_sig);
            let died = start_alive && death_guard.failed(&st);
            let early_non_100c = view.enforce_stage_barriers()
                && tree.require_100c_first(&start_st)
                && (1..=15).contains(&start_st.course)
                && !start_st.has_star(start_st.course, 6)
                && st.stars > start_st.stars
                && !st.has_star(start_st.course, 6)
                || view.premature_exit(&start_st, &st);
            let admitted = view.admits(&st);
            let on_track = if view.has_corridor() {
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
                    || r.index_of(&tree.key(&st)).is_some()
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
                            if trial_goal_hit(view.trial_goal(), game, &st, tree.busy(&st)) {
                                goal_reached = true;
                                break;
                            }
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
                if let Some((bridge, matched_k, rejoin_sim)) = crate::speed::try_analytical_rejoin(
                    game,
                    tree,
                    r,
                    cfg,
                    &c.save,
                    c.frame,
                    c.j,
                    r_idx,
                    last,
                    good_dist,
                    c.coin_sig,
                    c.area_mask,
                    view.enforce_stage_barriers(),
                    None,
                    &mut rejoin_sim_frames,
                ) {
                    budget.spend(rejoin_sim);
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
                        if cell_frames + bt as u32 + 1 >= view.trial_cap() {
                            break;
                        }
                        inputs.push(bpad);
                        game.step_game(bpad)?;
                        let bfr = cell_frames + bt as u32 + 1;
                        b_st = crate::speed::read_phase_state(game, bfr, tree.objects, version);
                        if view.premature_exit(&start_st, &b_st) {
                            inputs.truncate(bt);
                            break 'replay;
                        }
                        let (nsig, namask) = objective_scattershot::objectives::coin_clusters::merge_coin_sig(
                            prev_level, coin_sig, area_mask, &b_st,
                        );
                        coin_sig = nsig;
                        area_mask = namask;
                        prev_level = b_st.level;
                        let badm = view.admits(&b_st);
                        record_state!(game, b_st, bt, bfr, badm);
                        if trial_goal_hit(view.trial_goal(), game, &b_st, tree.busy(&b_st)) {
                            goal_reached = true;
                            break;
                        }
                    }
                    if goal_reached {
                        break;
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
            if trial_goal_hit(view.trial_goal(), game, &st, tree.busy(&st)) {
                goal_reached = true;
                break;
            }
            cur_st = st;
            let beat_ref = route_ref.is_some_and(|r| {
                !r.guide_mode && r_idx < r.pts.len() && frames < r.pts[r_idx].frame
            });
            if dom.step(cur_st.controllable() && !cur_st.modal(), recorded, beat_ref) {
                dom_cutoffs += 1;
                break;
            }
        }

        let span = r_idx.saturating_sub(e_idx);
        let finished = goal_reached || (prefix_ok && r_idx >= last);
        Ok((
            Rollout { src, node, frames: cell_frames, p: cell_p, inputs, found },
            PropRunMeta {
                rejoin_sim: rejoin_sim_frames,
                inv_tried: inv_rejoins_tried,
                inv_hit: inv_rejoins_hit,
                dom_cutoffs,
                span,
                finished,
                goal_reached,
            },
        ))
}



/// Observations belong to the current archive's cell IDs. Start with a sample
/// mean, then discount old expansions as operators and the archive change.
#[derive(Clone, Copy, Default)]
struct RolloutCost {
    mean: f32,
    samples: u32,
}

impl RolloutCost {
    fn observe(&mut self, frames: u64) {
        if frames > 0 {
            self.samples = (self.samples + 1).min(16);
            self.mean += (frames as f32 - self.mean) / self.samples as f32;
        }
    }

    fn flags(self, eligible: bool, off_route: bool) -> u32 {
        let cost = (self.mean.round() as u32).min(0xff_ffff);
        u32::from(eligible) | (u32::from(off_route) << 1) | (self.samples << 2) | (cost << 7)
    }
}

/// Archive::credit discounts lane evidence after 32 visits. Shrink sparse
/// lanes toward neutral and cap suppression of temporarily exhausted lanes.
/// Tag the unused word so old progress values in [0,1] remain inert.
fn lane_gain_word(succ: f32, visits: f32, arrivals: bool) -> f32 {
    let gain = (2.0 * (succ + 4.0) / (visits + 8.0)).sqrt().clamp(0.6, if arrivals { 1.15 } else { 1.4 });
    f32::from_bits(0x5140_0000 | (gain * 16384.0).round() as u32)
}

/// CPU counterpart to Op 10. Sample lanes before cells so a
/// large lane gets just one draw. Uniform rounds give low-evidence lanes
/// support even after an unlucky streak. No frame or progress ranking.
fn frontier_pick<'a>(
    lanes: impl Iterator<Item = &'a crate::archive::Lane>,
    cells: &[crate::archive::Cell],
    rng: &mut SmallRng,
    arrivals: bool,
    hist: &[(u64, u64); 4],
    eligible: impl Fn(usize) -> bool,
) -> Option<usize> {
    // Estimate discovery vs revisit yield from actual pre-credit buckets.
    // Keep both arms alive even when one posterior is very concentrated.
    let rate = |(n, hits): (u64, u64)| (hits as f64 + 1.) / (n as f64 + 2.);
    let repeats = hist[1..].iter().fold((0, 0), |(n, h), &(m, k)| (n + m, h + k));
    let fresh = rng.random_bool(0.15 + 0.70 / (1. + (10. * (rate(repeats) - rate(hist[0]))).exp()));
    let uniform = rng.random_bool(0.5);
    // Check a bounded tail for discovery, then sample the whole lane.
    // Draw exactly once per lane, never inside a sort comparator.
    let (lane, _) = lanes
        .filter(|l| !l.cells.is_empty())
        .filter(|l| !fresh || l.cells.iter().rev().take(32).any(|&id| cells[id as usize].visits == 0.))
        .map(|l| (l, if uniform { rng.random::<f32>() } else { l.sample(rng) }))
        .max_by(|a, b| a.1.total_cmp(&b.1))?;
    let pool = &lane.cells;
    if arrivals && fresh && rng.random_bool(0.5)
        && let Some(id) = pool.iter().rev().take(64).map(|&i| i as usize)
            .find(|&i| cells[i].visits == 0. && eligible(i))
    {
        return Some(id);
    }
    let mut best = None;
    let mut scores = (false, -1.);
    for index in rand::seq::index::sample(rng, pool.len(), pool.len().min(32)) {
        let id = pool[index] as usize;
        if eligible(id) {
            let c = &cells[id];
            let score = ((c.visits == 0.) == fresh, 0.65 * c.sample(rng) + 0.35 * c.p());
            if score > scores {
                scores = score;
                best = Some(id);
            }
        }
    }
    best
}

/// Newest first. Prefer different observed groups, then different lanes.
/// Only displace a draw when its replacement isn't already in the queue.
fn reserve_arrivals(
    queue: &mut std::collections::VecDeque<usize>,
    candidates: impl Iterator<Item = (usize, u16, u32)>,
    lane_of: impl Fn(usize) -> (u16, u32),
    yield_estimate: impl Fn(usize) -> f32,
) -> usize {
    let budget = queue.len() / 16;
    if budget == 0 {
        return 0;
    }
    let mut picked = Vec::with_capacity(budget);
    let mut extra = Vec::with_capacity(budget);
    for (id, group, lane) in candidates {
        if !picked.iter().any(|&(_, g, _)| g == group) {
            picked.push((id, group, lane));
            if picked.len() == budget {
                break;
            }
        } else if extra.len() < budget
            && !picked.iter().chain(&extra).any(|&(_, g, l)| (g, l) == (group, lane))
        {
            extra.push((id, group, lane));
        }
    }
    picked.extend(extra.into_iter().take(budget - picked.len()));
    let original_len = queue.len();
    for &(id, _, _) in &picked {
        if let Some(i) = queue.iter().position(|&x| x == id) {
            queue.remove(i);
        }
    }
    // Preserve Op 10's lane coverage when promoting recent arrivals.
    // Evict from overrepresented lanes first, comparing yield only within
    // the same multiplicity. The queue contains at most 64 draws.
    if queue.len() + picked.len() > original_len {
        let mut counts = std::collections::HashMap::new();
        for &id in queue.iter().chain(picked.iter().map(|p| &p.0)) {
            *counts.entry(lane_of(id)).or_insert(0usize) += 1;
        }
        while queue.len() + picked.len() > original_len {
            let i = (0..queue.len()).max_by(|&a, &b| {
                let (x, y) = (queue[a], queue[b]);
                counts[&lane_of(x)].cmp(&counts[&lane_of(y)])
                    .then_with(|| yield_estimate(y).total_cmp(&yield_estimate(x)))
            }).unwrap();
            *counts.get_mut(&lane_of(queue.remove(i).unwrap())).unwrap() -= 1;
        }
    }
    for &(id, _, _) in picked.iter().rev() {
        queue.push_front(id);
    }
    picked.len()
}

#[derive(Clone, Copy, Default)]
struct Op10Latency {
    calls: u64,
    handler_us: u64,
    rpc_us: u64,
}

impl Op10Latency {
    fn interval(self, previous: &mut Self) -> String {
        let last = std::mem::replace(previous, self);
        let calls = self.calls - last.calls;
        if calls == 0 {
            return "op10_recent=0calls".into();
        }
        let handler = (self.handler_us - last.handler_us) / calls;
        let rpc = (self.rpc_us - last.rpc_us) / calls;
        format!("op10_recent={calls}calls handler={handler}us rpc_recent={rpc}us")
    }
}

#[cfg(test)]
mod frontier_tests {
    use super::*;

    /// A worker that found no job used to be parked for the rest of the round.
    #[test]
    fn idle_workers_are_fed_once_another_merge_makes_work() {
        let mut idle = std::collections::VecDeque::from([2, 0, 1]);
        let mut queue: Vec<&str> = Vec::new();
        let mut sent = Vec::new();
        let mut feed = |idle: &mut _, queue: &mut Vec<&'static str>| {
            feed_idle(idle, |wid| Ok(queue.pop().map(|job| sent.push((wid, job))).is_some())).unwrap()
        };
        feed(&mut idle, &mut queue);
        assert_eq!(idle, [2, 0, 1], "no work: nobody is dropped");
        // Another worker's merge makes two jobs.
        queue.extend(["b", "a"]);
        feed(&mut idle, &mut queue);
        assert_eq!(idle, [1]);
        queue.push("c");
        feed(&mut idle, &mut queue);
        assert!(idle.is_empty());
        assert_eq!(sent, [(2, "a"), (0, "b"), (1, "c")]);
        // An error keeps the worker listed and reaches the caller.
        idle.push_back(3);
        assert!(feed_idle(&mut idle, |_| anyhow::bail!("planner")).is_err());
        assert_eq!(idle, [3]);
    }

    /// The async merge path end to end.
    #[test]
    #[ignore = "requires a US ROM (run alone: one game version per process)"]
    fn live_async_merges_credit_the_selected_cell_and_count_prop_yield() -> Result<()> {
        let game_gen = obrrt_core::version::generator_from_bytes(crate::run::rom()?)?;
        let tree = Tree::load(r#"{"kind":"Root","params":{"grid_log2":7},"children":[{"kind":"Busy"}]}"#)?;
        let mut cfg = Config::unified(sm64_ai::noise::Variant::named("pink").unwrap());
        cfg.speed.prop_explicit = true;
        cfg.speed.prop = 0.0;
        let mut s = Search::new(&game_gen, tree, cfg, 5)?;
        let put = |s: &mut Search, x: i32| {
            let f = Found { key: vec![(0, 0, x)], wedges: 8, ..Default::default() };
            s.archive.insert(f, 10, 0, &[GamePad::default(); 10], false).unwrap().0
        };
        let (a, b) = (put(&mut s, 901), put(&mut s, 902));
        let part = |s: &Search, src: usize, node: usize, x: i32| Rollout {
            src, node, frames: s.archive.nodes[node].frames, p: 0.5,
            inputs: vec![GamePad::default(); 4],
            found: vec![Found { key: vec![(0, 0, x)], wedges: 8, ..Default::default() }],
        };
        let done = |src, selected, detached, node, parts| AsyncDoneKind::Ga {
            src, selected, detached, node, p: 0.5, parts, kind: Some("Star::Collect"), met: true, eligible: 1,
            sim_frames: 4, inv: Default::default(), skipped_inverse_follow: false,
        };

        // Thompson picked `a`, the directive snapped to `b`.
        let nb = s.archive.cells[b].node as usize;
        let parts = vec![part(&s, b, nb, 903)];
        s.merge_async_work(None, done(b, a, false, nb, parts))?;
        assert_eq!((s.archive.cells[a].visits, s.archive.cells[b].visits), (1.0, 0.0));

        // A shell-landing seed below `a`'s node.
        let na = s.archive.cells[a].node as usize;
        let child = s.archive.push_node(&mut Found::default(), 12, na, &[GamePad::default(); 2], false) as usize;
        let parts = vec![part(&s, a, child, 904)];
        s.merge_async_work(None, done(a, a, true, child, parts))?;
        assert_eq!((s.archive.stale, s.ga.stale), (0, 0));
        assert!(s.archive.find(&[(0, 0, 904)]).is_some());
        assert_eq!(s.kinds["Star::Collect"].added, 2);

        // Single-node grafts report what they found.
        let st = read_state(&s.coord_game, 0, s.tree.objects);
        s.speed = Some(crate::speed::Speed::new(crate::speed::Route::new(
            "r".into(), 0, vec![GamePad::default(); 2], &[st.clone(), st], &s.tree,
        )));
        let parts = vec![part(&s, b, nb, 905)];
        s.merge_async_work(None, AsyncDoneKind::PropGraft { parts, sim_frames: 4, unsolved: false })?;
        let prop = &s.speed.as_ref().unwrap().prop;
        assert_eq!((prop.tried, prop.added, prop.improved), (1, 1, 0));
        s.speed = None;

        // And the real loop: it runs, and leaves no press marked in flight.
        let mut steps = 0;
        s.run_async(|_| {
            steps += 1;
            Ok(steps >= 40)
        })?;
        assert!(steps >= 40);
        assert!(!s.archive.has_in_flight_busy());
        Ok(())
    }

    #[test]
    fn rare_lane_survives_stage_flood() {
        let mut archive = crate::tests::archive().with_groups(vec![0, 1], true)
            .with_milestone_masks(vec![0, 1], vec![], vec![], vec![], vec![], vec![], vec![], vec![]);
        // 49k ordinary cells, 21 intermediate lanes and 12 Q4 arrivals.
        for i in 0..49_306 {
            let lane = if i < 49_000 { 0 } else if i < 49_294 { 1 + i % 21 } else { 22 };
            let f = Found { key: vec![(1, 0, lane), (1, 1, i)], group: 1, ..Default::default() };
            let frame = if lane == 22 { 800 } else { 209 };
            let (id, _) = archive.insert(f, frame, 0, &[], false).unwrap();
            if i < 3500 {
                archive.cells[id].visits = 25.;
                archive.cells[id].succ = 2.;
            }
        }
        let lanes = &mut archive.groups[1].lanes;
        assert_eq!(lanes.len(), 23);
        assert_eq!(lanes[22].cells.len(), 12);
        for l in lanes.iter_mut() {
            l.visits = 50.;
            l.succ = 4.;
        }
        let hist = [(5148, 1853), (10210, 2757), (16946, 3559), (55719, 4458)];
        let mut rng = SmallRng::seed_from_u64(144);
        let mut q4 = 0;
        let mut fresh = 0;
        let mut newest = 0;
        for _ in 0..4096 {
            let id = frontier_pick(lanes.iter(), &archive.cells, &mut rng, true, &hist, |_| true).unwrap();
            let c = &archive.cells[id];
            q4 += usize::from(c.frames >= 750);
            fresh += usize::from(c.visits == 0.);
            newest += usize::from(id == 49306);
        }
        eprintln!("4096 draws: Q4={q4}, fresh={fresh}, newest={newest}");
        assert!(q4 > 100 && newest > 10 && fresh > 3500);

        // Same evidence, but force both visit classes to compete inside one lane.
        let mut stage_fresh = 0;
        for _ in 0..2048 {
            let id = frontier_pick(lanes[..1].iter(), &archive.cells, &mut rng, false, &hist, |_| true).unwrap();
            stage_fresh += usize::from(archive.cells[id].visits == 0.);
        }
        eprintln!("2048 Stage draws: fresh={stage_fresh}");
        assert!((1450..1900).contains(&stage_fresh));
        // Reversing the observed yield must move the quota toward revisits.
        let reversed = [(1000, 80), (0, 0), (0, 0), (1000, 360)];
        let repeats = (0..1024).filter(|_| {
            let id = frontier_pick(lanes[..1].iter(), &archive.cells, &mut rng, false, &reversed, |_| true).unwrap();
            archive.cells[id].visits > 0.
        }).count();
        assert!(repeats > 650);
        assert!(frontier_pick(lanes.iter(), &archive.cells, &mut rng, true, &hist, |_| false).is_none());
    }

    #[test]
    fn v145_calibrated_priors_stop_q4_starvation() {
        let mut archive = crate::tests::archive().with_groups(vec![0, 1], true)
            .with_milestone_masks(vec![0, 1], vec![], vec![], vec![], vec![], vec![], vec![], vec![]);
        // Reproduce the live regime: Q1 has ~50k cells (many v0), Q4 has ~25k
        // cells (42% yield). v144 gave Q4 only 5.3% of picks despite 42% yield.
        // Interleave visited/unvisited so the lane tail always has fresh cells
        // (matching real search where new arrivals append at the tail).
        let q1_end = 50_000i32;
        let q4_start = 75_000i32;
        let n = 100_000i32;
        for i in 0..n {
            let lane = if i < q1_end { 0 } else if i < q4_start { 1 + i % 5 } else { 6 + i % 5 };
            let frame = if i < q1_end { 100 } else if i < q4_start { 500 } else { 800 };
            let f = Found { key: vec![(1, 0, lane), (1, 1, i)], group: 1, ..Default::default() };
            let (id, _) = archive.insert(f, frame as u32, 0, &[], false).unwrap();
            // Interleave: even-indexed cells are visited, odd unvisited (keeps
            // fresh cells in the tail of every lane for frontier_pick's check).
            let is_visited = i % 3 != 0; // ~67% visited overall
            if is_visited {
                if i < q1_end {
                    archive.cells[id].visits = 5.;
                    archive.cells[id].succ = 1.3; // 26% rate
                } else if i < q4_start {
                    archive.cells[id].visits = 5.;
                    archive.cells[id].succ = 1.5; // 30%
                } else {
                    archive.cells[id].visits = 5.;
                    archive.cells[id].succ = 2.1; // 42%
                }
            }
        }
        // Set lane evidence matching actual improvement rates
        for l in archive.groups[1].lanes.iter_mut() {
            if l.cells.is_empty() { continue; }
            let first_frame = archive.cells[l.cells[0] as usize].frames;
            if first_frame < 250 {
                l.visits = 500.; l.succ = 130.; // 26%
            } else if first_frame < 750 {
                l.visits = 300.; l.succ = 90.; // 30%
            } else {
                l.visits = 250.; l.succ = 105.; // 42%
            }
        }
        // Hist matching v144 regime: v0=24%, v1-3=28%, v4-15=31%, v16+=27%
        let hist = [(55781u64, 13389), (18047, 5053), (13497, 4184), (5720, 1544)];
        let mut rng = SmallRng::seed_from_u64(145);
        let mut q4 = 0usize;
        let mut q1 = 0usize;
        let total = 8192;
        for _ in 0..total {
            let id = frontier_pick(
                archive.groups[1].lanes.iter(), &archive.cells, &mut rng,
                true, &hist, |_| true,
            ).unwrap();
            let c = &archive.cells[id];
            if c.frames >= 750 { q4 += 1; }
            if c.frames < 250 { q1 += 1; }
        }
        let q4_pct = q4 as f64 * 100.0 / total as f64;
        let q1_pct = q1 as f64 * 100.0 / total as f64;
        eprintln!("v145 calibration: Q4={q4_pct:.1}% Q1={q1_pct:.1}% (of {total} picks)");
        // v145: Q4 must get >10% of picks (was 5.3% in v144)
        assert!(q4_pct > 10.0, "Q4 starvation not fixed: {q4_pct:.1}%");
        // v145: Q1 must not get >65% (was 61.1% in v144)
        assert!(q1_pct < 65.0, "Q1 still dominates: {q1_pct:.1}%");
    }
}

#[cfg(test)]
mod rollout_cost_tests {
    use super::RolloutCost;

    #[test]
    fn op10_interval_excludes_previous_cold_start_and_handles_idle() {
        use super::Op10Latency;
        let mut previous = Op10Latency::default();
        let cold = Op10Latency { calls: 1, handler_us: 17000, rpc_us: 18000 };
        assert_eq!(cold.interval(&mut previous), "op10_recent=1calls handler=17000us rpc_recent=18000us");
        assert_eq!(cold.interval(&mut previous), "op10_recent=0calls");
        let total = Op10Latency { calls: 3, handler_us: 18200, rpc_us: 19400 };
        assert_eq!(total.interval(&mut previous), "op10_recent=2calls handler=600us rpc_recent=700us");
    }

    #[test]
    fn discounted_lane_wire_gain() {
        let word = |s, n| super::lane_gain_word(s, n, false).to_bits();
        assert_eq!(word(0., 0.), 0x5140_4000);
        assert_eq!(word(16., 32.), word(0., 0.));
        assert_eq!(word(0., 64.), 0x5140_2666);
        assert!(word(1., 1.) < word(64., 64.));
        assert!(word(0., 1.) > word(0., 64.));
    }

    #[test]
    fn arrival_budget_prefers_distinct_groups_and_keeps_queue_size() {
        let mut q = (0..64).collect();
        let candidates = [(100, 2, 3), (99, 2, 3), (98, 2, 4), (60, 1, 3), (55, 3, 3)];
        assert_eq!(super::reserve_arrivals(&mut q, candidates.into_iter(), |_| (0, 0), |id| id as f32), 4);
        assert_eq!(q.len(), 64);
        assert_eq!(&q.make_contiguous()[..4], &[100, 60, 55, 98]);
        assert_eq!(q.iter().filter(|&&id| id == 60).count(), 1);
        assert!(q.contains(&63));
        let before = q.clone();
        assert_eq!(super::reserve_arrivals(&mut q, std::iter::empty(), |_| (0, 0), |_| 0.), 0);
        assert_eq!(before, q);
        assert!(super::lane_gain_word(64., 64., true) < super::lane_gain_word(64., 64., false));
        assert_eq!(super::lane_gain_word(0., 0., true).to_bits(), 0x5140_4000);
    }

    #[test]
    fn arrivals_preserve_rare_op10_lane() {
        let mut q = (0..64).collect();
        let lane = |id| (0, u32::from(id == 63));
        super::reserve_arrivals(&mut q, [(64, 0, 0)].into_iter(), lane, |id| if id == 63 { 0. } else { 1. });
        assert_eq!(q.len(), 64);
        assert_eq!(q[0], 64);
        assert!(q.contains(&63));
    }

    #[test]
    fn cold_and_observed_wire_flags() {
        let mut c = RolloutCost::default();
        c.observe(0);
        assert_eq!(c.flags(true, true), 3);
        c.observe(1600);
        c.observe(500);
        assert_eq!(c.flags(false, true), (1050 << 7) | (2 << 2) | 2);
    }

    #[test]
    fn mean_adapts_and_large_costs_do_not_wrap() {
        let mut c = RolloutCost::default();
        for _ in 0..32 {
            c.observe(1600);
        }
        c.observe(800);
        assert_eq!(c.flags(true, false), (1550 << 7) | (16 << 2) | 1);
        c.observe(u64::MAX);
        assert_eq!(c.flags(false, false) >> 7, 0xff_ffff);
    }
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
    /// v129: Real frame-improvement successes (`m.improved > 0`) by predicted p decile.
    pub calib_imp: [f32; 10],
    /// v129: Per-selector-arm `(picks, changed, improved)` for Thompson telemetry:
    /// 0=speed_route, 1=speed_explore, 2=speed_escape, 3=trial, 4=frontier, 5=riding, 6=port, 7=seed, 8=gpu_ts, 9=probe_rand.
    arm_stats: [(u64, u64, u64); ARM_NAMES.len()],
    selected_arm: Option<u8>,
    recent_picks: std::collections::VecDeque<usize>,
    probe_rng: SmallRng,
    /// Selected-cell visit histogram `(picks, improved)` for `v=0`, `v=1..3`, `v=4..15`, `v=16+`.
    visit_hist: [(u64, u64); 4],
    /// Selected-cell temporal window quartiles `Q1..Q4` `(picks, improved)` across `[from .. cap]`.
    time_quart: [(u64, u64); 4],
    /// v131: Full-Archive Hierarchical GPU Thompson Sampling client (Op 10 on `:18099`).
    gpu_ts: Option<Arc<crate::gpu_seed::GpuSidecarClient>>,
    pub(crate) ts_frontier: bool,
    pub(crate) ts_arrivals: bool,
    gpu_reserved: u64,
    gpu_recent: u64,
    gpu_ts_sid: u64,
    rollout_costs: Vec<RolloutCost>,
    gpu_q_main: std::collections::VecDeque<usize>,
    gpu_q_explore: std::collections::VecDeque<usize>,
    gpu_q_escape: std::collections::VecDeque<usize>,
    gpu_q_window: (u32, u32),
    gpu_latency: Op10Latency,
    gpu_last_log: Op10Latency,
    gpu_ts_pack_us: u64,
    gpu_ts_deltas: u64,
    gpu_ts_picks: u64,
    gpu_ts_rej: u64,
    pub ga: GaStats,
    directive_telemetry: DirectiveTelemetry,
    /// Per objective kind, for GA learning and the stats.
    pub kinds: BTreeMap<&'static str, KindStats>,
    /// Per-stage (`group_id -> kind -> KindStats`) GA stats: each stage group is its own
    /// bandit context (`crate::directive_bandit`).
    pub stage_kinds: BTreeMap<u16, BTreeMap<&'static str, KindStats>>,
    /// Read-only `Arc` snapshots of the run-wide table and of each stage's contextual
    /// (Empirical-Bayes shrunk) table for worker dispatch, rebuilt lazily after a merge
    /// (see [`crate::directive_bandit`]).
    ctx_kinds: crate::directive_bandit::ContextCache,
    /// Consecutive GA expansions in `Solved` regime with 0f saved on trial/milestones
    /// (drives automatic macro-diversity escape & unseeded `SegmentReplan`).
    stalled_ga_expansions: u64,
    last_trial_best_frames: u32,
    last_milestone_saved: i64,
    /// Speed mode's piped route and state (`Search::pipe`).
    pub speed: Option<crate::speed::Speed>,
    /// Light subtree-propagation queue used in the unsolved `Explore` regime
    /// before a solved route is attached (~12% frame share, `dominated()` OFF).
    unsolved_prop_queue: std::collections::VecDeque<(u32, u32)>,
    unsolved_prop_frames: u64,
    pending_trial_seed: Option<usize>,
    /// Newly admitted winning endpoints and GA follow-up counts.
    ga_arrivals: std::collections::VecDeque<(usize, u8)>,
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
    #[ignore = "requires US ROM and OSS_TEST_GUIDE_M64 pointing to the v135 US 128778f replay"]
    fn guided_press_through_rejects_only_the_premature_ttc_exit() -> Result<()> {
        // After TTC:2, the recorded star dance exits to L6A2 with TTC:5 missing.
        let pads = crate::util::load_m64(&std::env::var("OSS_TEST_GUIDE_M64")?)?;
        let mut game = obrrt_core::version::generator_from_bytes(crate::run::rom()?)?.create_game()?;
        let from = 123_560;
        for &pad in &pads[..from] {
            game.step_game(pad)?;
        }
        let st = read_state(&game, from as u32, false);
        assert_eq!((st.zone(), st.stars), ((14, 1), 117));
        let save = game.save_state();
        let tree = Tree::load(r#"{"kind":"Root","children":[{"kind":"Busy"}]}"#)?;
        let cfg = Config::unified(sm64_ai::noise::Variant::named("pink").unwrap());
        let mut archive = Archive::new(&save, &save, tree.key(&st), zone(&st));
        archive.trial_from = st.frame;
        let route = crate::speed::Route::new("dance".into(), 0, vec![pads[from - 1]], std::slice::from_ref(&st), &tree);
        for (goal, allowed) in [
            ("stars:118+TTC:5", false),
            ("stars:117@6.2+TTC:2", true),
            ("stars:118+TTC:2+TTC:5", true),
        ] {
            game.load_state(&save)?;
            archive.trial_goal = Some(crate::config::TrialGoal::parse(goal).unwrap());
            let r = play_press_through_with_guide_view(
                &mut game, &archive, &tree, &cfg, &route, 0, 0, st.frame, 0.0,
                zone(&st), StartMeta::from_archive(&archive, 0), pads[from..from + 300].to_vec(),
            )?;
            assert!(!r.inputs.is_empty());
            assert_eq!(r.found.iter().any(|f| f.zone == 6 * 256 + 2), allowed, "{goal}");
        }
        Ok(())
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
        let src = search.select(false, false).expect("the seed endpoint must be selectable");
        assert_eq!(search.archive.cells[src].frames, from);
        assert!(search.archive.cells[src].busy);
        assert_eq!(search.archive.path(search.archive.cells[src].node as usize).len(), seed_frame);
        let control = states[seed_frame..].iter().position(|st| !search.tree.busy(st)).unwrap() + seed_frame + 1;
        search.play_from(src, pads[seed_frame..control].to_vec(), false)?;
        for (explicit, route) in [(false, true), (true, true), (true, false)] {
            search.cfg.speed.select_explicit = explicit;
            search.cfg.speed.select_route = route;
            for _ in 0..16 {
                let cid = search.select(false, false).expect("the active window has candidates");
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

    #[test]
    fn telemetry_entropy_and_lineage() {
        assert_eq!(pick_entropy(&[2, 2, 2].into(), 3), 0.0);
        assert!((pick_entropy(&[1, 2, 1, 2].into(), 2) - 1.0).abs() < 1e-9);
        let t = DirectiveTelemetry { ranges: vec![(1, 3, "A"), (4, 5, "B"), (5, 6, "C")], ..Default::default() };
        assert_eq!(t.lineage(5, |id| [0, 0, 1, 2, 0, 3][id]), Counts::from([("A", 2), ("C", 1)]));
    }

    #[test]
    fn directive_telemetry_preserves_empty_rows_and_untried_kinds() {
        let mut telemetry = DirectiveTelemetry::default();
        let live = BTreeMap::from([("A", KindStats { tried: 2, met: 2, ..Default::default() })]);
        for targets in [vec!["B", "A"], vec![]] {
            telemetry.record(Observation {
                eligible: vec!["A", "B"],
                rejects: vec![("Inverse::Arc", "VelOrAction")],
                done: Some(("A", targets)),
            });
        }
        telemetry.record(Observation {
            rejects: vec![("Inverse::Arc", "Other")],
            done: Some(("C", vec![])),
            ..Default::default()
        });
        let snapshot = telemetry.snapshot(&live);
        assert_eq!(snapshot["A"].json()["elig"], 2);
        assert_eq!(snapshot["A"].rate(), live["A"].rate());
        assert_eq!(snapshot["B"].tried, 0);
        assert_eq!(snapshot["Inverse::Arc"].elig, 0);
        assert_eq!(live.len(), 1);
        assert_eq!(telemetry.done["A"], 2);
        assert_eq!(telemetry.to["A"]["B"], 1);
        assert!(telemetry.to["C"].is_empty());
        let lines = telemetry.lines(&snapshot);
        assert!(lines.contains("A:2/2/2 B:2/0/0 Inverse::Arc:0/0/0"));
        assert!(lines.contains("A:2->A=1,B=1 C:1->"));
        assert!(lines.contains("Inverse::Arc:Other=1,VelOrAction=2"));
    }

    #[test]
    fn format_directives_line_ranks_top_n_and_surfaces_proactive_tech() {
        let mut kinds = BTreeMap::new();
        kinds.insert("Star::Collect", KindStats { tried: 50, met: 40, added: 10, improved: 5, ..Default::default() });
        kinds.insert("Speed::ReachRoute", KindStats { tried: 80, met: 60, added: 20, improved: 12, ..Default::default() });
        kinds.insert("Coins::Reach100", KindStats { tried: 30, met: 10, added: 4, improved: 1, ..Default::default() });
        kinds.insert("Tech::SquishCancel", KindStats { tried: 3, met: 2, added: 5, improved: 1, ..Default::default() });
        kinds.insert("Tech::BooOverlap", KindStats { tried: 2, met: 1, added: 3, improved: 0, ..Default::default() });

        kinds.insert("Inverse::DynGeo", KindStats { tried: 1, ..Default::default() });
        let line = format_directives_line(&kinds, 2).expect("non-empty");
        // Top 2 by tried: Speed::ReachRoute (80) and Star::Collect (50)
        assert!(line.starts_with("Speed::ReachRoute:80/60/+32 Star::Collect:50/40/+15"), "{line}");
        // Coins::Reach100 is 3rd (outside top 2) and not proactive tech -> omitted.
        assert!(!line.contains("Coins::Reach100"), "{line}");
        assert!(line.contains("Inverse::DynGeo:1/0/+0"), "{line}");
        // Proactive tech directives tried > 0 MUST still be surfaced!
        assert!(line.contains("Tech::SquishCancel:3/2/+6"), "{line}");
        assert!(line.contains("Tech::BooOverlap:2/1/+3"), "{line}");
    }

    #[test]
    fn seed_with_trial_from_skips_prefix_cells_and_selects_only_in_window() -> Result<()> {
        let rom = std::path::Path::new(env!("CARGO_MANIFEST_DIR"))
            .ancestors()
            .map(|p| p.join("baserom.jp.z64"))
            .find(|p| p.is_file());
        let Some(rom) = rom else {
            eprintln!("skipped: baserom.jp.z64 not found");
            return Ok(());
        };
        let game_gen = obrrt_core::version::generator(rom.to_str().unwrap())?;
        let mut pads = skip_menu_pads();
        // Advance past Lakitu's Castle Grounds intro cutscene so Mario is controllable at trial_from!
        let mut probe = game_gen.create_game()?;
        for &p in &pads {
            probe.step_game(p)?;
        }
        while !read_state(&probe, pads.len() as u32, false).controllable() && pads.len() < 3000 {
            let b = if pads.len() % 2 == 0 { obrrt_core::buttons::A_BUTTON } else { 0 };
            let p = GamePad::new(b, 0, 0);
            probe.step_game(p)?;
            pads.push(p);
        }
        let trial_from = (pads.len() as u32).max(1000);
        while (pads.len() as u32) < trial_from + 40 {
            pads.push(GamePad::new(0, 0, 120));
        }

        // 1. With `--trial-from`: NO prefix cells in 1..trial_from are inserted into archive.cells,
        //    exact Frame-0 paths are preserved, and select() ONLY picks cells with frames >= trial_from!
        let tree_t = Tree::load(r#"{"kind":"Root","params":{"grid_log2":7},"children":[{"kind":"Busy"}]}"#)?;
        let mut cfg_t = Config::unified(sm64_ai::noise::Variant::named("pink").unwrap());
        cfg_t.trial_from = trial_from;
        let mut s_trial = Search::new(&game_gen, tree_t, cfg_t, 7)?;
        s_trial.seed(pads.clone())?;
        assert!(
            s_trial.archive.cells.len() >= 2,
            "seed must insert >=1 cell at frames >= {trial_from}"
        );
        for (i, c) in s_trial.archive.cells.iter().enumerate().skip(1) {
            assert!(
                c.frames >= trial_from,
                "cell {i} has prefix frame {} < trial_from={trial_from}!",
                c.frames
            );
            assert_eq!(
                s_trial.archive.path(c.node as usize).len() as u32,
                c.frames,
                "Frame-0 input path length must stay exact after skipping prefix cells"
            );
        }
        for _ in 0..32 {
            let cid = s_trial.select(false, false).expect("must select an active >=trial_from cell");
            assert!(
                s_trial.archive.cells[cid].frames >= trial_from,
                "select() returned prefix frame {} < {trial_from}",
                s_trial.archive.cells[cid].frames
            );
        }

        // 1b. P0 v57 regression: the boundary seed node at f>=trial_from MUST hold a savestate,
        //     survive eviction (`evict_to(0)`), keep `tail(node, 30)` bounded to 30 frames
        //     (never passing 1,000+ prefix frames to `Slot::fit`), restore with 0 replay from
        //     f=0, and capture child checkpoints normally past `replay_max`!
        let seed_node = s_trial.archive.cells[1].node as usize;
        assert!(
            s_trial.archive.has_save(seed_node),
            "boundary seed node at f={} must hold a savestate",
            s_trial.archive.cells[1].frames
        );
        assert_eq!(
            s_trial.archive.tail(seed_node, 30).len(),
            30,
            "Archive::tail(seed_node, 30) must slice to 30 frames, not the full prefix!"
        );
        s_trial.archive.evict_to(0);
        assert!(
            s_trial.archive.has_save(seed_node),
            "long-prefix boundary seed node must be pinned against save eviction"
        );
        let saves_before = s_trial.archive.checkpoints();
        // Run straight across Castle Grounds for 200f (> replay_max=128) so new grid cells
        // are discovered past 128f and capture child savestates normally!
        let (changed, played) = s_trial.seed_from(1, vec![GamePad::new(0, 120, 40); 200])?;
        assert_eq!(played, 200);
        assert!(changed > 0, "expected new cells during 200f courtyard run from boundary seed");
        assert!(
            s_trial.archive.checkpoints() > saves_before,
            "expanding 200f (> replay_max=128) from boundary seed must capture child savestates normally (before={saves_before}, after={}, nodes={})",
            s_trial.archive.checkpoints(),
            s_trial.archive.nodes.len()
        );
        let last_node = s_trial.archive.nodes.len() - 1;
        assert_eq!(
            s_trial.archive.tail(last_node, 30).len(),
            30,
            "Archive::tail on child of boundary seed must stay O(30)"
        );
        let m = s_trial.archive.mem_breakdown();
        let avg_replay = m["restore_replay_avg"].as_f64().unwrap_or(9999.0);
        assert!(
            avg_replay < 50.0,
            "restoring from boundary seed must never replay from f=0 (restore_replay_avg={avg_replay})"
        );

        // 2. Without `--trial-from` (`trial_from == 0`): existing behavior is preserved (prefix cells kept).
        let tree_0 = Tree::load(r#"{"kind":"Root","params":{"grid_log2":7},"children":[{"kind":"Busy"}]}"#)?;
        let cfg_0 = Config::unified(sm64_ai::noise::Variant::named("pink").unwrap());
        let mut s_full = Search::new(&game_gen, tree_0, cfg_0, 7)?;
        s_full.seed(pads)?;
        assert!(
            s_full.archive.cells.iter().skip(1).any(|c| c.frames < 1000),
            "trial_from=0 must preserve existing full-seed behavior"
        );
        Ok(())
    }

    #[test]
    fn press_through_clears_118f_time_stop_cutscene_without_busy_key_aliasing() -> Result<()> {
        assert!(
            PURE_TIME_STOP_FF_MAX >= 160,
            "pure time_stop fast-forward horizon must exceed 118f bhvStarSpawnCoordinates cutscene"
        );

        // 1. Post-unfreeze stop logic: break immediately once a controllable cell is admitted,
        //    or allow up to PRESS_THROUGH_UNFREEZE_ESCAPE frames if the unfreeze frame collided
        //    with an already-faster pre-cutscene bucket at the same grid cell.
        let mut unfroze_at = None;
        assert!(press_through_should_stop_after_unfreeze(true, &mut unfroze_at, 117));
        assert_eq!(unfroze_at, None);
        for dt in 0..PRESS_THROUGH_UNFREEZE_ESCAPE {
            assert!(
                !press_through_should_stop_after_unfreeze(false, &mut unfroze_at, 117 + dt),
                "must keep escaping collided pre-cutscene bucket at dt={dt}"
            );
        }
        assert!(press_through_should_stop_after_unfreeze(
            false,
            &mut unfroze_at,
            117 + PRESS_THROUGH_UNFREEZE_ESCAPE
        ));
        assert!(press_through_should_stop_after_unfreeze(true, &mut unfroze_at, 120));

        // 2. Live JP WASM verification on the actual BBH:S5 wall-cancel `f=33,650` `time_stop=0x4a`
        //    118f star-spawn cutscene (runs whenever JP ROM + BBH:S5 wall-cancel seed are present).
        let rom = std::path::Path::new(env!("CARGO_MANIFEST_DIR"))
            .ancestors()
            .map(|p| p.join("baserom.jp.z64"))
            .find(|p| p.is_file());
        let seed_m64 = std::path::Path::new(env!("CARGO_MANIFEST_DIR"))
            .ancestors()
            .map(|p| p.join("venturi/runs/ds_swarm/us_backport/jp_zone12/seed_bbhs5_wc6528_33767.m64"))
            .find(|p| p.is_file());
        let (Some(rom), Some(seed_m64)) = (rom, seed_m64) else {
            return Ok(());
        };
        let game_gen = obrrt_core::version::generator(rom.to_str().unwrap())?;
        let pads = crate::util::load_m64(seed_m64.to_str().unwrap())?;
        assert!(pads.len() >= 33_650);

        // Atlas deliberately places `Busy` ONLY under Star29_Grabbed (NOT HP0_Climb),
        // matching `atlas_bbhs5_wallcancel_v61b.json` where press_through previously looped 2936/+0/^0.
        let atlas_json = r#"{
            "version": "jp",
            "name": "BBH_S5_WC_Test",
            "kind": "Root",
            "params": {},
            "children": [
                {
                    "name": "BBH_S5_HP0_Climb",
                    "kind": "Stage",
                    "params": {
                        "level": 4, "area": 1, "min_stars": 28, "max_stars": 28,
                        "boss_bhv": "bhvBalconyBigBoo", "max_boss_hp": 0,
                        "grid_log2": 7, "y_grid_log2": 7
                    },
                    "children": [
                        { "name": "StarSpawned", "kind": "ObjectCount", "params": { "bhv": ["bhvStarSpawnCoordinates"], "max_count": 1 } }
                    ]
                },
                {
                    "name": "BBH_S5_Star29_Grabbed",
                    "kind": "Stage",
                    "params": { "level": 4, "area": 1, "min_stars": 29, "max_stars": 29 },
                    "children": [{ "name": "Star29_Busy", "kind": "Busy", "params": {} }]
                }
            ]
        }"#;

        // 2a. PressThrough from the frozen `f=33,650` `time_stop=0x4a` cell must clear all 118f
        //     with neutral pads and admit the controllable post-cutscene cell at `f=33,768`!
        let tree_a = Tree::load(atlas_json)?;
        let mut cfg_a = Config::unified(sm64_ai::noise::Variant::named("pink").unwrap());
        cfg_a.trial_from = 33_650;
        let mut s_a = Search::new(&game_gen, tree_a, cfg_a, 1)?;
        s_a.seed(pads[..33_650].to_vec())?;
        let frozen_cid = s_a
            .archive
            .cells
            .iter()
            .enumerate()
            .find_map(|(i, c)| (c.frames == 33_650).then_some(i))
            .expect("seed must create cell at f=33,650");
        assert!(s_a.archive.cells[frozen_cid].busy, "f=33,650 time_stop=0x4a must be busy");
        let (op, pt_pads) = plan(&s_a.archive, &s_a.cfg, frozen_cid, &mut s_a.rng);
        assert_eq!(op, Operator::PressThrough);
        assert!(pt_pads.len() >= 260, "PressThrough horizon {} must cover 118f+ cutscenes", pt_pads.len());
        let node = s_a.archive.cells[frozen_cid].node as usize;
        s_a.archive.restore(&mut s_a.coord_game, node)?;
        let r_pt = play_on(&mut s_a.coord_game, &s_a.archive, &s_a.tree, &s_a.cfg, frozen_cid, pt_pads, false, true)?;
        assert!(
            r_pt.inputs.iter().all(|p| *p == GamePad::default()),
            "pure time_stop=0x4a PressThrough should step cleanly with neutral pads"
        );
        let unfrozen_f = r_pt
            .found
            .iter()
            .find(|f| !f.busy)
            .expect("PressThrough must emit a controllable post-cutscene cell after 118f time_stop=0x4a");
        let unfrozen_frame = r_pt.frames + unfrozen_f.t as u32 + 1;
        assert!(
            (33_765..=33_775).contains(&unfrozen_frame),
            "expected unfreeze around f=33,768 (~118f after 33,650), got f={unfrozen_frame}"
        );
        assert_eq!(
            r_pt.inputs.len(),
            unfrozen_f.t + 1,
            "PressThrough must stop immediately on the unfreeze frame once controllable cell is admitted"
        );

        // 2b. A short 10f controllable rollout from `f=33,648` entering `time_stop=0x4a` at `f=33,650`
        //     must auto-fast-forward through the remaining cutscene via `PURE_TIME_STOP_FF_MAX`
        //     and immediately yield the controllable post-cutscene cell!
        let tree_b = Tree::load(atlas_json)?;
        let mut cfg_b = Config::unified(sm64_ai::noise::Variant::named("pink").unwrap());
        cfg_b.trial_from = 33_648;
        let mut s_b = Search::new(&game_gen, tree_b, cfg_b, 2)?;
        s_b.seed(pads[..33_648].to_vec())?;
        let pre_cid = s_b
            .archive
            .cells
            .iter()
            .enumerate()
            .find_map(|(i, c)| (c.frames == 33_648).then_some(i))
            .expect("seed must create cell at f=33,648");
        assert!(!s_b.archive.cells[pre_cid].busy, "f=33,648 before hit must be controllable");
        let pre_node = s_b.archive.cells[pre_cid].node as usize;
        s_b.archive.restore(&mut s_b.coord_game, pre_node)?;
        let short_pads = pads[33_648..33_658].to_vec();
        let r_ff = play_on(&mut s_b.coord_game, &s_b.archive, &s_b.tree, &s_b.cfg, pre_cid, short_pads, false, true)?;
        let ff_unfrozen = r_ff
            .found
            .iter()
            .find(|f| !f.busy && r_ff.frames + f.t as u32 + 1 >= 33_760)
            .expect("short controllable rollout entering time_stop=0x4a must auto-fast-forward to unfreeze");
        let ff_frame = r_ff.frames + ff_unfrozen.t as u32 + 1;
        assert_eq!(
            ff_frame, unfrozen_frame,
            "auto-fast-forward unfreeze frame {ff_frame} must match PressThrough unfreeze frame {unfrozen_frame}"
        );
        Ok(())
    }
}

impl Search {
    /// A search whose only cell is power-on; give it a start with
    /// [`Search::seed`] (e.g. `skip_menu_pads()`).
    /// Builds an [`Archive`] configured with all milestone masks, barriers,
    /// progresses, and countdown bonuses derived from `tree` and `cfg`.
    fn build_archive_for_tree(
        power_on: &SaveState,
        ref_save: &SaveState,
        st: &St,
        tree: &Tree,
        cfg: &Config,
    ) -> Archive {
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
                        || (inst.kind == "Stage" && matches!(fname, "health" | "coin_pareto" | "supply_sig" | "bully_orbit"))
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
        let mut archive = Archive::new(power_on, ref_save, tree.key(st), zone(st))
            .with_save_budget_mb(cfg.save_budget_mb)
            .with_groups(tree.rank(), cfg.grouped)
            .with_milestone_masks(milestone_masks, star_collect_ids, boss_ids, switch_ids, stage_ids, lens_ids, held_fields, stage_bonuses)
            .with_lane_roles(&tree)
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
        archive
    }

    /// Hot-swaps the running search's Atlas from validated JSON and consolidates
    /// the archive under the new lenses (preserving `keep_kids`, `trial_from`,
    /// `trial_goal`, and replaying any `preserve_runs` verified trajectories).
    /// Invalid JSON/schema returns `Err` leaving the running search untouched.
    pub fn hot_swap_atlas_json(&mut self, atlas_json: &str, preserve_runs: Vec<Vec<GamePad>>) -> Result<(usize, usize)> {
        let new_tree = Tree::load(atlas_json)?;
        let keep_kids = self.archive.has_kids();
        let track = self.archive.track;
        self.archive.restore(&mut self.coord_game, 0)?;
        let st0 = read_state(&self.coord_game, 0, new_tree.objects);
        let power_on = self.coord_game.save_state();
        for pad in skip_menu_pads() {
            self.coord_game.step_game(pad)?;
        }
        let ref_save = self.coord_game.save_state();
        let mut new_archive = Self::build_archive_for_tree(&power_on, &ref_save, &st0, &new_tree, &self.cfg);
        if keep_kids {
            new_archive.keep_kids();
        }
        new_archive.track = track;
        self.tree = Arc::new(new_tree);
        self.archive = new_archive;
        self.directive_telemetry.ranges.clear();
        self.recent_picks.clear();
        self.reset_gpu_cells();
        self.stage_kinds.clear();
        self.ctx_kinds.clear();
        let mut replayed = 0usize;
        for pads in preserve_runs {
            if pads.is_empty() {
                continue;
            }
            self.archive.restore(&mut self.coord_game, 0)?;
            let r = play_on(&mut self.coord_game, &self.archive, &self.tree, &self.cfg, 0, pads, false, true)?;
            let _ = self.archive.merge(r);
            replayed += 1;
        }
        Ok((replayed, self.archive.cells.len()))
    }

    pub fn new(game_gen: &SM64GameGenerator, tree: Tree, cfg: Config, seed: u64) -> Result<Search> {
        let mut game = game_gen.create_game()?;
        let st = read_state(&game, 0, tree.objects);
        let power_on = game.save_state();
        for pad in skip_menu_pads() {
            game.step_game(pad)?;
        }
        check_layout(&game)?;
        let archive = Self::build_archive_for_tree(&power_on, &game.save_state(), &st, &tree, &cfg);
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
            calib_imp: [0.0; 10],
            arm_stats: [(0, 0, 0); ARM_NAMES.len()],
            selected_arm: None,
            recent_picks: std::collections::VecDeque::with_capacity(PICK_WINDOW),
            probe_rng: SmallRng::seed_from_u64(seed ^ 0x8eda_62fb_19cd_3465),
            visit_hist: [(0, 0); 4],
            time_quart: [(0, 0); 4],
            gpu_ts: crate::gpu_seed::connect_thompson_from_env(),
            ts_frontier: false,
            ts_arrivals: false,
            gpu_reserved: 0,
            gpu_recent: 0,
            rollout_costs: Vec::new(),
            gpu_ts_sid: ((std::process::id() as u64) << 32) ^ seed.wrapping_mul(0x9E37_79B9_7F4A_7C15),
            gpu_q_main: std::collections::VecDeque::new(),
            gpu_q_explore: std::collections::VecDeque::new(),
            gpu_q_escape: std::collections::VecDeque::new(),
            gpu_q_window: (0, 0),
            gpu_latency: Op10Latency::default(),
            gpu_last_log: Op10Latency::default(),
            gpu_ts_pack_us: 0,
            gpu_ts_deltas: 0,
            gpu_ts_picks: 0,
            gpu_ts_rej: 0,
            ga: Default::default(),
            kinds: BTreeMap::new(),
            directive_telemetry: DirectiveTelemetry::default(),
            stage_kinds: BTreeMap::new(),
            ctx_kinds: Default::default(),
            stalled_ga_expansions: 0,
            last_trial_best_frames: u32::MAX,
            last_milestone_saved: 0,
            speed: None,
            unsolved_prop_queue: std::collections::VecDeque::new(),
            unsolved_prop_frames: 0,
            pending_trial_seed: None,
            ga_arrivals: Default::default(),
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
        if let Some(tb) = self.archive.verified_trial_best() {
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
        if let Some(tb) = self.archive.verified_trial_best() {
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
        self.archive.verified_trial_best().or_else(|| self.ending_cell())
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
        let winner = if held.is_some() { Some(self.archive.best_progress_cell()) } else { self.archive.verified_trial_best().or_else(|| self.ending_cell()) };
        let Some(cid) = winner else {
            return Ok(false);
        };
        let node = self.archive.cells[cid].node as usize;
        let inputs = held.unwrap_or_else(|| self.archive.path(node));
        if inputs.is_empty()
            || !self.cfg.speed.allows_live_promotion_frames(self.regime(), inputs.len() as u32)
        {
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
            self.archive.corridor = Some(Arc::new(Corridor::new(w, &route.pts)));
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

    /// Plays `inputs` from power-on (e.g. a replay from `--seed`) and keeps
    /// every new or faster cell on the way. Bypasses per-Stage time barriers
    /// while seeding so explicit user-provided routes are never blocked.
    /// When `--trial-from` (or `--speed-from`) is active and `inputs.len() >= min_keep`,
    /// frames `< min_keep` are replayed for exact Frame-0 input-tree / coin-sig
    /// state without inserting unexpandable prefix cells into `archive.cells`.
    pub fn seed(&mut self, inputs: Vec<GamePad>) -> Result<usize> {
        let end = inputs.len() as u32;
        let min_keep = self.archive.trial_from.max(self.cfg.speed.from_frame);
        if end == 0
            || (!self.trial_active() && min_keep == 0)
            || (min_keep > 0 && end < min_keep)
            || (min_keep == 0 && !self.in_search_window(end))
        {
            return self.play_seed_unbounded(inputs);
        }
        let pin_terminal = self.in_search_window(end);
        let prev = std::mem::replace(&mut self.archive.enforce_stage_barriers, false);
        let result = (|| {
            self.archive.restore(&mut self.coord_game, 0)?;
            let r = play_on_loaded_from(
                &mut self.coord_game, &self.archive, &self.tree, &self.cfg, 0, 0, 0,
                self.archive.cells[0].p(), false, self.archive.nodes[0].zone, inputs,
                false, true, false, pin_terminal, min_keep,
            )?;
            let terminal = pin_terminal
                .then(|| {
                    r.found.iter().find(|f| f.t + 1 == end as usize).map(|f| {
                        (f.key.clone(), crate::archive::is_damaged_tier(f.busy, f.wedges, f.lava_boost))
                    })
                })
                .flatten();
            let m = self.archive.merge(r);
            self.pending_trial_seed = terminal
                .and_then(|(key, damaged)| self.archive.find_tier(&key, damaged))
                .filter(|&i| self.archive.cells[i].frames == end);
            self.drain_log();
            self.archive.free_pending();
            Ok(m.changed)
        })();
        self.archive.enforce_stage_barriers = prev;
        result
    }

    /// Builds the initial boot-skip input sequence from power-on (`node 0`)
    /// while strictly honoring `cfg.buttons` (`--forbid-buttons` / `--require-buttons`):
    ///
    /// 1. First probes up to `60` neutral frames (with `cfg.buttons` applied).
    ///    ROM hacks that boot directly into gameplay (such as ABC Trials at
    ///    f21) reach a controllable non-boot state (`level != 1 && controllable
    ///    && !busy`) cleanly in `ACT_IDLE` with zero spurious button presses.
    /// 2. Otherwise falls back to `skip_menu_pads()` filtered through
    ///    `cfg.buttons`, stopping immediately upon the first controllable
    ///    non-boot frame (or returning all 1,680 filtered frames on standard
    ///    SM64 where Lakitu's intro is still running at f1,680).
    pub fn boot_seed_pads(&mut self) -> Result<Vec<GamePad>> {
        let cfg = &self.cfg;
        let neutral = cfg.constrain(GamePad::default());
        self.archive.restore(&mut self.coord_game, 0)?;
        let mut probe = Vec::with_capacity(60);
        for f in 1..=60u32 {
            self.coord_game.step_game(neutral)?;
            probe.push(neutral);
            let st = read_state(&self.coord_game, f, self.tree.objects);
            if st.level != 1 && st.controllable() && !self.tree.busy(&st) {
                return Ok(probe);
            }
        }
        self.archive.restore(&mut self.coord_game, 0)?;
        let raw = skip_menu_pads();
        let mut pads = Vec::with_capacity(raw.len());
        for (i, pad) in raw.into_iter().enumerate() {
            let p = cfg.constrain(pad);
            self.coord_game.step_game(p)?;
            pads.push(p);
            let st = read_state(&self.coord_game, (i + 1) as u32, self.tree.objects);
            if st.level != 1 && st.controllable() && !self.tree.busy(&st) {
                break;
            }
        }
        Ok(pads)
    }

    /// Seeds the archive with [`Search::boot_seed_pads`] from power-on.
    pub fn seed_boot(&mut self) -> Result<usize> {
        let pads = self.boot_seed_pads()?;
        self.seed(pads)
    }

    /// Plays `inputs` from cell `src` as [`Search::seed`] plays them once it
    /// has reached `src`'s state: it doesn't stop when Mario dies or regains
    /// control (power-on is neither alive nor busy). If `src`'s path is a
    /// prefix of a replay, `seed_from(src, rest)` keeps the same new or faster
    /// cells as `seed(replay)` (those on the prefix are already in the archive),
    /// at the same absolute frames, without playing the prefix again (the
    /// `venturi-p2p` crate's ingest). The merge credits `src`. Returns the cells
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
        // plus their ancestors back to root 0 (pruning superseded dead branches),
        // AND collect each saved cell's Thompson `(visits, p)` for median warm-start!
        let mut keep = vec![false; n_nodes];
        let mut node_ts: std::collections::HashMap<usize, (f32, f32)> = std::collections::HashMap::new();
        let cells_txt = std::fs::read_to_string(format!("{dir}/cells.jsonl"))
            .map_err(|e| anyhow::anyhow!("reading {dir}/cells.jsonl: {e}"))?;
        for line in cells_txt.lines() {
            if line.is_empty() {
                continue;
            }
            if let Ok(v) = serde_json::from_str::<serde_json::Value>(line)
                && let Some(nid) = v.get("node").and_then(|x| x.as_u64())
            {
                let visits = v.get("visits").and_then(|x| x.as_f64()).unwrap_or(0.0) as f32;
                let p = v.get("p").and_then(|x| x.as_f64()).unwrap_or(0.5) as f32;
                if visits > 0.0 && visits.is_finite() && p.is_finite() {
                    node_ts.insert(nid as usize, (visits, p));
                }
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
        let mut condensed_ts: std::collections::HashMap<usize, Vec<(f32, f32)>> = std::collections::HashMap::new();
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
            let mut last_cid: Option<usize> = None;
            let edge_len = edge.len();
            for (ei, &pad) in edge.iter().enumerate() {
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
                self.archive.tag_trial_req_key(&mut key, &st.collected());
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
                        gt_mod64: (st.global_timer & 63) as u8,
                        fight_phase: crate::speed::FightPhase::read(&st, obrrt_core::version::current()),
                        riding_harvest: crate::archive::riding_harvest(&st),
                    };
                    if let Some((cid, is_new)) = self.archive.insert(f, cur_frames, cur_parent, &cur_pending, cur_entered) {
                        last_cid = Some(cid);
                        cur_parent = self.archive.cells[cid].node as usize;
                        cur_pending.clear();
                        cur_entered = false;
                        if is_new {
                            added += 1;
                        } else {
                            improved += 1;
                        }
                    }
                } else if ei + 1 == edge_len {
                    let (h, d) = self.archive.find_tiers(&key);
                    last_cid = if st_damaged { d.or(h) } else { h.or(d) };
                }
            }
            if let Some(&(v_old, p_old)) = node_ts.get(&child)
                && let Some(cid) = last_cid
            {
                condensed_ts.entry(cid).or_default().push((v_old, p_old));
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
        let warmed = self.archive.apply_median_warm_posteriors(&condensed_ts);
        self.archive.import_cold_backups(dir_path, &cells_txt)?;
        self.restore_ports(dir_path)?;
        self.drain_log();
        self.archive.free_pending();
        let dt = t0.elapsed().as_secs_f64();
        println!(
            "load-run: {dir}: finished in {dt:.1}s ({} kept nodes, {warmed} warm median posteriors)",
            keep.iter().filter(|&&b| b).count()
        );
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
            self.archive.corridor = Some(Arc::new(Corridor::new(w, &route.pts)));
        }
        println!(
            "pipe: {source} node {node}: {} frames, {stars} stars, {n} cells; control from frame {}; milestones: {}",
            route.inputs.len(),
            route.pts[route.start].frame,
            route.milestones.iter().map(|m| format!("{} @{}", m.name, m.frame)).collect::<Vec<_>>().join(", ")
        );
        obrrt_objectives::extra::tech::swim::set_speed_mode(true);
        self.speed = Some(Speed::new(route));
        let _ = self.populate_shell_landing_seeds()?;
        Ok(())
    }

    /// Speedup mode from ANY `.m64` file: replays `inputs` from power-on straight
    /// into the shared `Atlas` buckets, builds `Route` + milestones + corridor +
    /// cascading propagation, so ANY run can be sped up in one command!
    pub fn pipe_m64(&mut self, source: &str, inputs: Vec<GamePad>) -> Result<()> {
        use crate::speed::{Corridor, Route, Speed};
        anyhow::ensure!(self.tree.insts[0].kind == "Root", "speedup mode needs an Atlas whose lens 0 is a Root");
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
            self.archive.corridor = Some(Arc::new(Corridor::new(w, &route.pts)));
        }
        println!(
            "load-m64 (speedup{}): {source}: {} frames, {end_stars} stars, {end_keys} keys; control from frame {}; milestones: {}",
            if hotstart { format!(" hotstart from {pre_cells} buckets") } else { String::new() },
            route.inputs.len(),
            route.pts[route.start].frame,
            route.milestones.iter().map(|m| format!("{} @{}", m.name, m.frame)).collect::<Vec<_>>().join(", ")
        );
        obrrt_objectives::extra::tech::swim::set_speed_mode(true);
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
        let n_shell = self.populate_shell_landing_seeds()?;
        if n_shell > 0 {
            println!("  anchored {n_shell} incumbent ShellRejump landing seed(s)");
        }
        Ok(())
    }

    /// Anchor exact incumbent `JUMP/FALL -> GROUND` shell-landing states in the active
    /// speed/trial window to real `Archive` nodes (by stepping the tiny delta from the
    /// nearest preceding archived route cell) so `Tech::ShellRejump` can expand directly
    /// from missed 1f re-jump frames like LLL `f=67712`.
    pub(crate) fn populate_shell_landing_seeds(&mut self) -> Result<usize> {
        let Some(route) = self.speed.as_ref().map(|sp| sp.route.clone()) else {
            return Ok(0);
        };
        if route.guide_mode {
            return Ok(0);
        }
        let from = self.cfg.speed.from_frame.max(self.cfg.trial_from);
        let to = self.cfg.speed.to_frame;
        let frames = route.shell_landing_frames_in_window(from, to);
        if frames.is_empty() {
            return Ok(0);
        }
        let mut seeds = Vec::with_capacity(frames.len());
        for f in frames {
            let Some((cid, base_f)) = route.find_nearest_preceding_cell(&self.archive, f) else {
                continue;
            };
            let cell = &self.archive.cells[cid];
            let base_node = cell.node as usize;
            let cell_p = cell.p();
            let node = if base_f == f {
                base_node
            } else {
                let delta = &route.inputs[base_f as usize..f as usize];
                self.archive.restore(&mut self.coord_game, base_node)?;
                let mut cur_z = self.archive.nodes[base_node].zone;
                let mut entered = false;
                for &pad in delta {
                    self.coord_game.step_game(pad)?;
                }
                let st = read_state(&self.coord_game, f, self.tree.objects);
                let z = zone(&st);
                if z != cur_z {
                    entered = true;
                    cur_z = z;
                }
                let save = Some(self.archive.pack_game(&self.coord_game, cur_z));
                let mut found = Found {
                    zone: cur_z,
                    save,
                    rng_seed: st.rng_seed,
                    coin_sig: self.archive.nodes[base_node].coin_sig,
                    area_mask: self.archive.nodes[base_node].area_mask,
                    coins: st.coins,
                    ..Found::default()
                };
                self.archive.push_node(&mut found, f, base_node, delta, entered) as usize
            };
            let start_zone = self.archive.nodes[node].zone;
            let ref_coins = route.ref_coins_slice(f, 130);
            seeds.push(crate::speed::ShellLandingSeed {
                frame: f,
                src: cid,
                node,
                start_zone,
                p: cell_p,
                ref_coins,
            });
        }
        let n = seeds.len();
        if let Some(sp) = self.speed.as_mut() {
            sp.shell_seeds = seeds;
        }
        Ok(n)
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
        obrrt_objectives::extra::tech::swim::set_speed_mode(true);
        self.speed = Some(Speed::new(route));
        let _ = self.populate_shell_landing_seeds()?;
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
            "human-guide speedup mode needs an Atlas whose lens 0 is a Root"
        );
        anyhow::ensure!(!inputs.is_empty() && inputs.len() == sts.len(), "{source}: empty or mismatched guide slice");
        let route = Route::from_guide_for_version(source.to_string(), inputs, sts, &self.tree, guide_from..guide_to, guide_version);
        self.cfg.speed.apply_regime_defaults(crate::speed::AdaptiveRegime::Guide);
        if self.cfg.speed.prop > 0.0 {
            self.archive.keep_kids();
        }
        if let Some(w) = self.cfg.speed.corridor {
            self.archive.corridor = Some(Arc::new(Corridor::new_guide(w, &route.pts)));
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
        self.reset_gpu_cells();
        self.archive = self.archive.fresh_like(&power_on, &ref_save, self.tree.key(&st0), zone(&st0));
        self.directive_telemetry.ranges.clear();
        self.recent_picks.clear();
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

    fn note_select_arm(&mut self, cell: usize, arm: u8) -> usize {
        self.arm_stats[arm as usize].0 += 1;
        if arm == 8 && self.archive.cells.len().saturating_sub(cell) <= 1024 {
            self.gpu_recent += 1;
        }
        self.selected_arm = Some(arm);
        if self.recent_picks.len() == PICK_WINDOW {
            self.recent_picks.pop_front();
        }
        self.recent_picks.push_back(cell);
        cell
    }

    fn reset_gpu_cells(&mut self) {
        self.ga_arrivals.clear();
        self.rollout_costs.clear();
        self.gpu_q_main.clear();
        self.gpu_q_explore.clear();
        self.gpu_q_escape.clear();
        self.gpu_q_window = (0, 0);
    }

    fn pack_thompson(&mut self) -> (bool, Vec<crate::gpu_seed::ThompsonDelta>) {
        let goal = self.archive.trial_goal;
        let (reset, dirty_ids) = self.archive.take_dirty_gpu();
        let mut deltas = Vec::with_capacity(dirty_ids.len());
        let sp_ref = self.speed.as_ref();
        for cid in dirty_ids {
            let Some(c) = self.archive.cells.get(cid as usize) else { continue };
            let met = goal.is_some_and(|tg| {
                tg.met_cell(&c.key, c.busy, c.pos, &self.archive.cell_star_bits(c), c.coins, c.rng_seed, c.gt_mod64)
            });
            let sp_dom = sp_ref.is_some_and(|sp| sp.dominated(&self.archive, c));
            let elig = !c.dominated && !c.busy && !met && !sp_dom;
            let off_route = sp_ref.is_some_and(|sp| sp.route.index_of(&c.key).is_none());
            let cost = self.rollout_costs.get(cid as usize).copied().unwrap_or_default();
            let lane_hash = ((c.group as u32) << 16) ^ (c.lane & 0xFFFF);
            deltas.push(crate::gpu_seed::ThompsonDelta {
                cell_id: cid,
                a: (c.a0 + c.succ).max(1e-3),
                b: (c.b0 + c.visits - c.succ).max(1e-3),
                visits: c.visits,
                frames: c.frames,
                lane_hash,
                flags: cost.flags(elig, off_route),
                // All dirty rows in a lane carry the same current snapshot.
                prog: if self.ts_frontier {
                    self.archive.groups[c.group as usize].lanes.get(c.lane as usize)
                        .map_or(0.0, |l| lane_gain_word(l.succ, l.visits, self.ts_arrivals))
                } else {
                    0.0
                },
            });
        }
        (reset, deltas)
    }

    fn ts_valid(arch: &Archive, sp: Option<&crate::speed::Speed>, cid: usize, from: u32, to: u32) -> bool {
        let Some(c) = arch.cells.get(cid) else { return false };
        if c.dominated || c.busy || !arch.in_search_window(c.frames, from, to) {
            return false;
        }
        if sp.is_some_and(|s| s.dominated(arch, c)) {
            return false;
        }
        !arch.trial_goal.is_some_and(|tg| tg.met_cell(&c.key, c.busy, c.pos, &arch.cell_star_bits(c), c.coins, c.rng_seed, c.gt_mod64))
    }

    /// Configure the same optional arms as --ts-frontier and --ts-arrivals.
    pub fn set_thompson_frontier(&mut self, frontier: bool, arrivals: bool) {
        self.ts_frontier = frontier || arrivals;
        self.ts_arrivals = arrivals;
        self.reset_gpu_cells();
        self.archive.invalidate_gpu_sync();
    }

    /// Op 10 uses observed expansion costs and hierarchical Thompson draws.
    fn select_gpu_thompson(&mut self, mode: u32, from: u32, to: u32) -> Option<usize> {
        let client = self.gpu_ts.as_ref()?.clone();
        if self.archive.cells.len() < 256 {
            return None;
        }
        let lo = from.max(self.archive.trial_from);
        let mut hi = if to > 0 { to.saturating_add(1) } else { u32::MAX };
        if self.archive.trial_cap < hi {
            hi = self.archive.trial_cap;
        }
        if self.gpu_q_window != (lo, hi) {
            self.gpu_q_main.clear();
            self.gpu_q_explore.clear();
            self.gpu_q_escape.clear();
            self.gpu_q_window = (lo, hi);
        }

        // Fast O(1) pop from mode-dedicated refill queue; mark any newly-invalidated
        // cell dirty so GPU flips `elig=0` on the very next batch (eliminates the v130
        // `sp.dominated` 96%-rejection feedback loop!).
        {
            let q = match mode {
                0 => &mut self.gpu_q_main,
                1 => &mut self.gpu_q_explore,
                _ => &mut self.gpu_q_escape,
            };
            while let Some(cid) = q.pop_front() {
                if Self::ts_valid(&self.archive, self.speed.as_ref(), cid, from, to) {
                    return Some(cid);
                }
                self.gpu_ts_rej += 1;
                self.archive.mark_dirty_gpu(cid as u32);
            }
        }

        // Refill batch of 64 exact global + 2-level hierarchical lens-stratified picks from RTX GPU!
        let seed: u32 = self.rng.random();
        let (mut pack_us, mut rpc_us, mut rows) = (0, 0, 0);
        let result = client.thompson_refill(|full| {
            let pack_start = Instant::now();
            if full {
                self.archive.invalidate_gpu_sync();
            }
            let (reset, deltas) = self.pack_thompson();
            pack_us += pack_start.elapsed().as_micros() as u64;
            rows += deltas.len() as u64;
            let rpc_start = Instant::now();
            let reply = client.thompson_batch(
                self.gpu_ts_sid, reset, self.archive.cells.len() as u32, &deltas, lo, hi, 64, mode, seed,
            );
            rpc_us += rpc_start.elapsed().as_micros() as u64;
            reply
        });
        let Ok((gpu_us, _n_elig, picks)) = result else {
            self.archive.invalidate_gpu_sync();
            return None;
        };
        self.gpu_latency.rpc_us += rpc_us;
        self.gpu_ts_pack_us += pack_us;
        self.gpu_ts_deltas += rows;
        self.gpu_latency.calls += 1;
        self.gpu_latency.handler_us += gpu_us as u64;
        self.gpu_ts_picks += picks.len() as u64;

        let mut rejected_now = Vec::new();
        let q = match mode {
            0 => &mut self.gpu_q_main,
            1 => &mut self.gpu_q_explore,
            _ => &mut self.gpu_q_escape,
        };
        for cid in picks {
            if Self::ts_valid(&self.archive, self.speed.as_ref(), cid, from, to) {
                q.push_back(cid);
            } else {
                self.gpu_ts_rej += 1;
                rejected_now.push(cid as u32);
            }
        }
        if self.ts_arrivals {
            let recent = self.archive.cells.iter().enumerate().rev().take(1024).filter_map(|(id, c)| {
                (c.visits == 0.0 && Self::ts_valid(&self.archive, self.speed.as_ref(), id, from, to))
                    .then_some((id, c.group, c.lane))
            });
            let yield_estimate = |id: usize| {
                let c = &self.archive.cells[id];
                self.archive.groups[c.group as usize].lanes.get(c.lane as usize)
                    .map_or(0.5, |l| (l.succ + 4.0) / (l.visits + 8.0))
            };
            let lane_of = |id: usize| {
                let c = &self.archive.cells[id];
                (c.group, c.lane)
            };
            self.gpu_reserved += reserve_arrivals(q, recent, lane_of, yield_estimate) as u64;
        }
        let out = q.pop_front();
        for rcid in rejected_now {
            self.archive.mark_dirty_gpu(rcid);
        }
        out
    }

    // Rejection sampling is uniform conditional on success. Bound work for
    // sparse windows and leave the normal RNG stream untouched on misses.
    fn select_ts_arm(&mut self, mode: u32, from: u32, to: u32) -> Option<usize> {
        if self.gpu_ts.is_some() && self.archive.cells.len() >= 256 && self.probe_rng.random_bool(0.01) {
            for _ in 0..64 {
                let id = self.probe_rng.random_range(0..self.archive.cells.len());
                if Self::ts_valid(&self.archive, self.speed.as_ref(), id, from, to) {
                    return Some(self.note_select_arm(id, 9));
                }
            }
        }
        self.select_gpu_thompson(mode, from, to).map(|c| self.note_select_arm(c, 8))
    }

    /// The base cell of the next expansion.
    fn select(&mut self, explore: bool, ga: bool) -> Option<usize> {
        if let Some(seed) = self.pending_trial_seed.take()
            && self.can_propagate_from(seed as u32)
        {
            return Some(self.note_select_arm(seed, 7));
        }
        let pending = self.archive.ports.as_ref().is_some_and(crate::archive_port::Ports::has_pending);
        let touched = pending && self.rng.random_bool(0.15);
        if touched && let Some(cell) = self.select_port() {
            return Some(self.note_select_arm(cell, 6));
        }
        let (from, to) = (self.cfg.speed.from_frame, self.cfg.speed.to_frame);
        // v99: unguided, reserve RIDING_POOL_P of the picks for productive shell
        // rides (`riding_harvest`), whatever their depth: v98's 0.98 frontier bias
        // starved them to 0.03% of unguided expansions. Guided runs are untouched
        // (`ReachRoute` grafts already keep Mario riding: 71% in v98).
        let unguided = self.speed.as_ref().is_none_or(|sp| !sp.route.guide_mode);
        if unguided
            && self.archive.riding_harvest_cells() > 0
            && self.rng.random_bool(crate::archive::RIDING_POOL_P)
            && let Some(cell) = self.archive.select_riding_harvest(&mut self.rng, self.cfg.candidates, from, to)
            && self.can_propagate_from(cell as u32)
        {
            return Some(self.note_select_arm(cell, 5));
        }
        // Pellet visits do not consume a successful directive's follow-ups.
        // Sample recent successful arrivals separately, with a bounded number
        // of GA draws per endpoint even when the posterior stays optimistic.
        if ga && self.ts_arrivals && self.speed.is_none() && !self.ga_arrivals.is_empty()
            && self.rng.random_bool(0.75)
        {
            let mut best = None;
            for (i, &(id, attempts)) in self.ga_arrivals.iter().enumerate() {
                if Self::ts_valid(&self.archive, None, id, from, to) {
                    let score = self.archive.cells[id].sample(&mut self.rng) / (1. + attempts as f32);
                    if best.is_none_or(|(_, s)| score > s) {
                        best = Some((i, score));
                    }
                }
            }
            if let Some((index, _)) = best {
                let (id, attempts) = self.ga_arrivals[index];
                if attempts >= 3 {
                    self.ga_arrivals.remove(index);
                } else {
                    self.ga_arrivals[index].1 += 1;
                }
                return Some(self.note_select_arm(id, 4));
            }
        }
        // One dispatch probability for both backends. Retain the legacy
        // press-through path and route mix. Cold, failed or absent Op 10
        // calls fall back to empirical CPU selection when requested.
        let gpu = self.gpu_ts.is_some() && self.archive.cells.len() >= 256;
        let route = self.speed.is_some() && !explore && self.cfg.speed.select_route;
        let frontier = self.ts_frontier && !route;
        if (gpu || frontier) && self.rng.random_bool(if route { 0.65 } else { 0.75 }) {
            let mode = u32::from(self.speed.is_some() && explore);
            if gpu && let Some(c) = self.select_ts_arm(mode, from, to) {
                return Some(c);
            }
            if frontier && let Some(c) = frontier_pick(
                self.archive.groups.iter().flat_map(|g| &g.lanes),
                &self.archive.cells, &mut self.rng, self.ts_arrivals, &self.visit_hist,
                |id| Self::ts_valid(&self.archive, self.speed.as_ref(), id, from, to),
            ) {
                return Some(self.note_select_arm(c, 4));
            }
        }
        let (cell, arm) = match &self.speed {
            Some(sp) if explore => (sp.select_explore(&self.archive, &mut self.rng, from, to), 1u8),
            Some(sp) if self.cfg.speed.select_route => (sp.select(&self.archive, &mut self.rng, from, to), 0u8),
            _ if self.trial_active() => (
                self.archive.select_trial(&mut self.rng, self.cfg.candidates, self.cfg.frontier_bias, from, to),
                3u8,
            ),
            _ => (Some(self.archive.select_frontier_in(&mut self.rng, self.cfg.candidates, self.cfg.frontier_bias, from, to)), 4u8),
        };
        if let Some(c) = cell {
            return Some(self.note_select_arm(c, arm));
        }
        (pending && !touched).then(|| self.select_port()).flatten().map(|c| self.note_select_arm(c, 6))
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
    /// Automatic cross-game human segment graft (`--guide-m64`): freewheels
    /// unlimited from `src` along the human guide with camera-yaw compensation,
    /// dialog/load auto-sync, and up to 4 zero-GA analytical inverse rejoins!
    /// Returns `(rollout, span, finished, goal_reached)`.
    fn apply_prop_run_meta(&mut self, had_route: bool, m: PropRunMeta) {
        self.frames += m.rejoin_sim;
        if had_route && let Some(sp) = self.speed.as_mut() {
            sp.prop.frames += m.rejoin_sim;
            sp.prop.inverse_rejoins_tried += m.inv_tried;
            sp.prop.inverse_rejoins_hit += m.inv_hit;
            sp.prop.inverse_prop_tried += 1;
            sp.prop.dominance_cutoffs += m.dom_cutoffs;
            if m.inv_hit > 0 || m.span >= 45 {
                sp.prop.inverse_prop_hit += 1;
            }
            if m.span as u32 > sp.prop.inverse_prop_max_span {
                sp.prop.inverse_prop_max_span = m.span as u32;
            }
        }
    }

    fn play_guide_graft(&mut self, src: usize, start_idx: usize, wait: usize, max_frames: usize, budget: &mut crate::speed::PropBudget) -> Result<(Rollout, usize, bool, bool)> {
        let route = self.speed.as_ref().unwrap().route.clone();
        let cell_frames = self.archive.cells[src].frames;
        let cell_p = self.archive.cells[src].p();
        let node = self.archive.cells[src].node as usize;
        let start_zone = self.archive.nodes[node].zone;
        let meta = StartMeta::from_archive(&self.archive, node);
        self.archive.restore(&mut self.coord_game, node)?;
        let (r, pm) = play_guide_graft_view(
            &mut self.coord_game, &self.archive, &self.tree, &self.cfg, &route,
            src, node, cell_frames, cell_p, start_zone, meta, start_idx, wait, max_frames, budget,
        )?;
        self.apply_prop_run_meta(true, pm);
        Ok((r, pm.span, pm.finished, pm.goal_reached))
    }

    /// Direct camera-yaw-rotated human guide input-row transplant (`--guide-m64`):
    /// replays up to `max_frames` verbatim guide input rows rotated strictly by
    /// `ref_cam_yaw - cur_cam_yaw` (`rotate_pad_for_cam_yaw`) + `R_TRIG` camera
    /// selection parity, with US/JP dialog/load auto-sync and zero synthetic
    /// inverse-steering override.
    fn play_guide_transplant(&mut self, src: usize, start_idx: usize, max_frames: usize) -> Result<(Rollout, usize)> {
        let route = self.speed.as_ref().unwrap().route.clone();
        let cell_frames = self.archive.cells[src].frames;
        let cell_p = self.archive.cells[src].p();
        let node = self.archive.cells[src].node as usize;
        let start_zone = self.archive.nodes[node].zone;
        let meta = StartMeta::from_archive(&self.archive, node);
        self.archive.restore(&mut self.coord_game, node)?;
        play_guide_transplant_view(
            &mut self.coord_game, &self.archive, &self.tree, &self.cfg, &route,
            src, node, cell_frames, cell_p, start_zone, meta, start_idx, max_frames,
        )
    }

    /// Guide-aware `PressThrough`: plays neutral A-mash pads ONLY while Mario is
    /// busy/modal; the moment Mario becomes controllable within corridor of a
    /// `--guide-m64` frame, seamlessly switches to camera-yaw-rotated human guide
    /// input rows (`guide_transplant_step_pad` + `R_TRIG` parity) instead of
    /// mashing A in place!
    fn play_press_through_with_guide(&mut self, src: usize, press_pads: Vec<GamePad>) -> Result<Rollout> {
        let Some(route) = self.speed.as_ref().filter(|sp| sp.route.guide_mode).map(|sp| sp.route.clone()) else {
            let node = self.archive.cells[src].node as usize;
            self.archive.restore(&mut self.coord_game, node)?;
            return play_on(&mut self.coord_game, &self.archive, &self.tree, &self.cfg, src, press_pads, false, true);
        };
        let cell_frames = self.archive.cells[src].frames;
        let cell_p = self.archive.cells[src].p();
        let node = self.archive.cells[src].node as usize;
        let start_zone = self.archive.nodes[node].zone;
        let meta = StartMeta::from_archive(&self.archive, node);
        self.archive.restore(&mut self.coord_game, node)?;
        play_press_through_with_guide_view(
            &mut self.coord_game, &self.archive, &self.tree, &self.cfg, &route,
            src, node, cell_frames, cell_p, start_zone, meta, press_pads,
        )
    }

    /// Replays a route suffix from `cell` (with optional `prefix` inputs — idle wait
    /// frames or a short soft-funnel GA bridge — AND closed-loop inverse tracking +
    /// up to 4 zero-GA analytical inverse rejoins!), stopping early if Mario dies or
    /// drifts outside the route track for 45 consecutive controllable frames.
    fn play_suffix(&mut self, src: usize, e_idx: usize, suffix: &[GamePad], prefix: &[GamePad], budget: &mut crate::speed::PropBudget) -> Result<(Rollout, bool)> {
        self.play_suffix_on_route(src, e_idx, suffix, prefix, None, budget)
    }

    fn play_suffix_on_route(
        &mut self,
        src: usize,
        e_idx: usize,
        suffix: &[GamePad],
        prefix: &[GamePad],
        route_override: Option<&crate::speed::Route>,
        budget: &mut crate::speed::PropBudget,
    ) -> Result<(Rollout, bool)> {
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
        let meta = StartMeta::from_archive(&self.archive, node);
        self.archive.restore(&mut self.coord_game, node)?;
        let (r, pm) = play_suffix_on_route_view(
            &mut self.coord_game, &self.archive, &self.tree, &self.cfg, route_ref,
            src, node, cell_frames, cell_p, start_zone, meta, e_idx, suffix, prefix, budget,
        )?;
        self.apply_prop_run_meta(route_ref.is_some(), pm);
        Ok((r, pm.finished))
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
        // One deterministic frame budget shared by ALL inverse-propagation hops of
        // this pass (unlimited freewheeling spans are bounded per call, not globally).
        let mut budget = crate::speed::PropBudget::new(crate::speed::PROP_CALL_FRAME_BUDGET);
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
            let cell_p = self.archive.cells[cell as usize].p();
            let r = if op == Operator::PressThrough && self.speed.as_ref().is_some_and(|sp| sp.route.guide_mode) {
                self.play_press_through_with_guide(cell as usize, inputs)?
            } else {
                let node = self.archive.cells[cell as usize].node as usize;
                self.archive.restore(&mut self.coord_game, node)?;
                play_on(&mut self.coord_game, &self.archive, &self.tree, &self.cfg, cell as usize, inputs, false, true)?
            };
            let n = r.inputs.len() as u64;
            let m = self.archive.merge(r);
            self.count(None, cell as usize, op, cell_p, &m, n);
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
                let mut graft_hit_goal = false;
                for &wait in &[0usize, 1, 2] {
                    if !self.propagation_in_window(cell) {
                        break;
                    }
                    let (r, span, finished, goal_reached) = self.play_guide_graft(
                        cell as usize,
                        g_idx,
                        wait,
                        crate::speed::PROP_HOP_MAX_SPAN,
                        &mut budget,
                    )?;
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
                    if goal_reached {
                        graft_hit_goal = true;
                    }
                    if finished || span >= 180 {
                        break;
                    }
                }
                // Direct camera-yaw-rotated guide input-row transplant (verbatim human stick + R_TRIG parity)
                // so genuine US input lines are always evaluated without inverse-steering distortion!
                if !graft_hit_goal && self.propagation_in_window(cell) {
                    let (r, span) = self.play_guide_transplant(cell as usize, g_idx, crate::speed::GUIDE_TRANSPLANT_MAX_FRAMES)?;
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
                }
            }
        }
        // Phase 1b: Unified Anchor Suffix Cascades (Zone-Boundary + Declarative Soft Lens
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
                crate::speed::AnchorKind::SoftLens { .. } => &[0, 1, 2],
            };
            let mut total_sim = 0u64;
            let mut total_improved = 0usize;
            let mut max_played = 0usize;
            for &wait in waits {
                let idle = vec![GamePad::new(0, 0, 0); wait];
                let (r, finished) = self.play_suffix(cell as usize, e_idx, &suffix, &idle, &mut budget)?;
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
                if finished {
                    break;
                }
            }
            // Soft-funnel short GA bridge: if direct carry at a `SoftLens` anchor drifted
            // early and `bridge_frames > 0`, run a fast bounded `ReachRoute` bridge across
            // `bridge_frames` and carry the downstream suffix!
            if let crate::speed::AnchorKind::SoftLens { bridge_frames, .. } = e_kind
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
                                            let (r, _finished) = self.play_suffix(cell as usize, gate, &gate_suffix, &bridge, &mut budget)?;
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
            // Charge the budget on EVERY pop (also skipped ones), otherwise a
            // queue of out-of-window / short entries is drained in full while
            // `pose_budget` never decreases.
            pose_budget -= 1;
            if !self.propagation_in_window(cell) {
                continue;
            }
            let Some(inc) = self.speed.as_ref().and_then(|sp| sp.incumbent_route().cloned()) else {
                break;
            };
            if m + 1 >= inc.inputs.len() {
                continue;
            }
            let suffix = inc.inputs[m + 1..].to_vec();
            for &wait in &[0usize, 1] {
                let idle = vec![GamePad::new(0, 0, 0); wait];
                let (r, finished) = self.play_suffix_on_route(cell as usize, m, &suffix, &idle, Some(inc.as_ref()), &mut budget)?;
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
                if finished {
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

    fn count_rollout_cost(&mut self, src: usize, frames: u64) {
        self.rollouts += 1;
        self.frames += frames;
        if self.gpu_ts.is_some() && frames > 0 {
            if self.rollout_costs.len() <= src {
                self.rollout_costs.resize(src + 1, RolloutCost::default());
            }
            self.rollout_costs[src].observe(frames);
            // Stale results consumed frames too, even without Archive::credit.
            // take_dirty_gpu deduplicates IDs for credited expansions.
            self.archive.mark_dirty_gpu(src as u32);
        }
    }

    /// Movie-time diagnostic only. The window can shrink after a trial hit.
    fn time_bucket(&self, frames: u32) -> usize {
        let lo = self.cfg.trial_from.max(self.cfg.speed.from_frame);
        let hi = if self.archive.trial_cap < u32::MAX {
            self.archive.trial_cap
        } else if self.cfg.speed.to_frame > lo {
            self.cfg.speed.to_frame
        } else {
            lo.saturating_add(1000)
        };
        let span = hi.saturating_sub(lo).max(1);
        ((u64::from(frames.saturating_sub(lo)) * 4) / u64::from(span)).min(3) as usize
    }

    fn count(&mut self, arm: Option<u8>, src: usize, op: Operator, p: f32, m: &Merged, frames: u64) {
        self.count_rollout_cost(src, frames);
        let s = &mut self.operators[op.index()];
        s.rollouts += 1;
        s.succ += (m.changed > 0) as u64;
        s.added += m.added as u64;
        s.improved += m.improved as u64;
        s.frames += frames;
        let dec = ((p * 10.0) as usize).min(9);
        let b = &mut self.calib[dec];
        b.0 += 1.0;
        b.1 += (m.changed > 0) as u8 as f32;
        self.calib_imp[dec] += (m.improved > 0) as u8 as f32;
        let chg = (m.changed > 0) as u64;
        let imp = (m.improved > 0) as u64;
        if let Some(arm) = arm {
            let a = &mut self.arm_stats[arm as usize];
            a.1 += chg;
            a.2 += imp;
        }
        if let Some(c) = self.archive.cells.get(src) {
            // Pre-credit visit bucket (subtract the 1.0 credit already added if >= 1).
            let v = (c.visits - 1.0).max(0.0);
            let vb = if v < 0.5 { 0 } else if v < 3.5 { 1 } else if v < 15.5 { 2 } else { 3 };
            self.visit_hist[vb].0 += 1;
            self.visit_hist[vb].1 += imp;
            let q = self.time_bucket(c.frames);
            self.time_quart[q].0 += 1;
            self.time_quart[q].1 += imp;
        }
    }

    /// One batch: an expansion per worker.
    pub fn iterate(&mut self) -> Result<()> {
        let ga = self.ga_batch();
        self.ga.batches += ga as u64;
        let mut arms = Vec::with_capacity(self.workers.len());
        // Nothing is credited until the whole batch is planned, so mark the busy picks.
        self.archive.clear_in_flight_busy();
        let jobs: Vec<Job> = (0..self.workers.len())
            .filter_map(|_| {
                let src = self.select(false, ga)?;
                arms.push(self.selected_arm.take());
                if self.archive.cells[src].busy {
                    self.archive.set_in_flight_busy(src as u32, true);
                }
                let mut rng = SmallRng::seed_from_u64(self.rng.random());
                if ga && !self.archive.cells[src].busy {
                    return Some(Job::Ga { src, rng });
                }
                let (op, inputs) = plan(&self.archive, &self.cfg, src, &mut rng);
                Some(Job::Pellet { src, op, inputs })
            })
            .collect();
        self.archive.clear_in_flight_busy();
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
        // Each GA job's stage reads its own contextual directive table.
        let mut ctx_by_group: std::collections::HashMap<u16, Arc<BTreeMap<&'static str, KindStats>>> = Default::default();
        for (_, job) in &assigned {
            if self.cfg.ga.learn && let Job::Ga { src, .. } = job {
                let g = self.archive.cells[*src].group;
                ctx_by_group.entry(g).or_insert_with(|| self.ctx_kinds.group(g, &self.kinds, &self.stage_kinds));
            }
        }
        let (archive, tree, cfg, kinds) = (&self.archive, &self.tree, &self.cfg, &self.kinds);
        let guide = self.speed.as_ref().map(|s| s.route.as_ref());
        let route = guide.filter(|_| cfg.speed.ga_route);
        let mut done: Vec<(usize, Done, Observation)> = (self.workers.par_iter_mut().zip(assigned))
            .map(|(w, (orig_idx, job))| {
                let src = match &job {
                    Job::Pellet { src, .. } | Job::Ga { src, .. } => *src,
                };
                let n = archive.cells[src].node;
                w.last_node = n;
                w.last_zone = archive.nodes[n as usize].zone;
                let mut obs = Observation::default();
                let res = match job {
                    Job::Pellet { src, op, inputs } => Done::Pellet(op, w.play(archive, tree, cfg, src, inputs, false)?),
                    Job::Ga { src, mut rng } => {
                        let g = archive.cells[src].group;
                        let route_p = tree.group_route_share(g as usize).unwrap_or(0.73);
                        let mut directive = |w: &mut Worker, rng| {
                            crate::ga::expand(w, archive, tree, cfg, kinds, ctx_by_group.get(&g).map(|m| m.as_ref()), guide, src, rng, &mut obs)
                        };
                        Done::Ga(match route {
                            Some(r) if !cfg.speed.ga_hybrid || rng.random_bool(route_p) => {
                                crate::speed::expand_route(w, archive, tree, cfg, r, src, rng, kinds, directive)?
                            }
                            _ => directive(w, rng)?,
                        })
                    }
                };
                Ok((orig_idx, res, obs))
            })
            .collect::<Result<_>>()?;
        done.sort_unstable_by_key(|(idx, _, _)| *idx);
        for (idx, d, obs) in done {
            let arm = arms[idx];
            self.directive_telemetry.record(obs);
            match d {
                Done::Pellet(op, r) => {
                    let (src, p, frames) = (r.src, r.p, r.inputs.len() as u64);
                    let m = self.archive.merge(r);
                    self.count(arm, src, op, p, &m, frames);
                }
                Done::Ga(g) => self.merge_ga(arm, g),
            }
            self.drain_log();
        }
        self.archive.free_pending();
        self.propagate()?;
        Ok(())
    }

    // Charge every completed attempt, including async jobs whose source
    // was replaced. Dropped rollouts have cost but no archive yield.
    fn record_directive(&mut self, src: usize, kind: &'static str, met: bool, frames: u64, m: &Merged) {
        let group = self.archive.cells[src].group;
        let local = self.stage_kinds.entry(group).or_default();
        for k in [self.kinds.entry(kind).or_default(), local.entry(kind).or_default()] {
            k.record(met, m, frames);
        }
        self.ctx_kinds.invalidate();
    }

    /// Atomically merges a GA expansion's rollouts (or its fallback pellet)
    /// and credits the cell the selector picked once.
    fn merge_ga(&mut self, arm: Option<u8>, g: GaOut) {
        let (src, selected, p) = (g.src, g.selected, g.p);
        // The first rollout is the observed winner. Save its last candidate
        // before the merge consumes the rollouts. Only queue new cells.
        let before = self.archive.cells.len();
        let arrival = if self.ts_arrivals && self.speed.is_none() && g.met {
            g.parts.first().and_then(|r| r.found.last()).map(|f| {
                let mut key = f.key.clone();
                self.archive.tag_trial_req_key(&mut key, &f.star_bits);
                key
            })
        } else {
            None
        };
        let first_node = self.archive.nodes.len();
        let merged = if g.op == Operator::Ga {
            self.archive.merge_batch_for(selected, src, g.parts, g.detached)
        } else {
            self.archive.merge_batch_fallback(src, g.parts)
        };
        let (m, stale) = match merged {
            Some(m) => (m, false),
            None => (Merged::default(), true),
        };
        if let Some(key) = arrival
            && let Some(id) = self.archive.find(&key)
            && id >= before
        {
            if self.ga_arrivals.len() == 64 {
                self.ga_arrivals.pop_front();
            }
            self.ga_arrivals.push_back((id, 0));
        }
        self.count(arm, selected, g.op, p, &m, g.frames);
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
            if first_node < self.archive.nodes.len() {
                self.directive_telemetry.ranges.push((first_node, self.archive.nodes.len(), kind));
            }
            self.record_directive(src, kind, g.met, g.frames, &m);
        }
        // Track solved-regime stall duration so macro-diversity escape ramps up cleanly on 0f plateaus.
        if self.regime() == crate::speed::AdaptiveRegime::Solved {
            let cur_trial = self.archive.trial_best.map_or(u32::MAX, |i| self.archive.cells[i].frames);
            let cur_saved: i64 = self.speed.as_ref().map_or(0, |sp| {
                sp.route
                    .milestones
                    .iter()
                    .filter_map(|m| sp.best(&self.archive, m).map(|b| (m.frame as i64 - b.0 as i64).max(0)))
                    .sum()
            });
            if cur_trial < self.last_trial_best_frames || cur_saved > self.last_milestone_saved {
                self.last_trial_best_frames = cur_trial;
                self.last_milestone_saved = cur_saved;
                self.stalled_ga_expansions = 0;
            } else {
                self.stalled_ga_expansions += 1;
            }
        }
    }

    /// v125: Pure-RAM propagation job dispatcher (ZERO coordinator WASM!).
    /// Pops the highest-priority pending propagation item respecting
    /// `cfg.speed.prop` frame-share budget:
    /// - Unsolved Explore: `unsolved_prop_queue` subtree grafts
    /// - Phase 0: `pop_busy` (`PressThrough` / guide-aware `PressThrough`)
    /// - Phase 1a: `pop_guide_graft` (`--guide-m64` segment graft + transplant)
    /// - Phase 1b: `pop_anchor` (Zone-Boundary + SoftLens suffix cascades + bridge)
    /// - Phase 1c: `pop_pose_prop` (pose-matched incumbent suffix replay)
    /// - Phase 2: `sp.pop()` (single-node grafts)
    fn next_prop_job(&mut self) -> Result<Option<(AsyncJob, bool)>> {
        let share = self.cfg.speed.prop;
        if share <= 0.0 {
            return Ok(None);
        }
        if self.speed.is_none() {
            if self.unsolved_prop_frames as f64 >= share * self.frames.max(1) as f64 {
                return Ok(None);
            }
            while let Some((cell, child)) = self.unsolved_prop_queue.pop_front() {
                if !self.propagation_in_window(cell) {
                    continue;
                }
                let inputs = self.archive.inputs(child as usize).to_vec();
                if inputs.is_empty() {
                    continue;
                }
                let src = cell as usize;
                let c = &self.archive.cells[src];
                let node = c.node as usize;
                let meta = StartMeta::from_archive(&self.archive, node);
                let recipe = self.archive.restore_recipe(node)?;
                return Ok(Some((
                    AsyncJob::PropGraft {
                        src,
                        node,
                        frames: c.frames,
                        p: c.p(),
                        busy: c.busy,
                        start_zone: self.archive.nodes[node].zone,
                        meta,
                        recipe,
                        inputs,
                        unsolved: true,
                    },
                    true,
                )));
            }
            return Ok(None);
        }

        // Phase 0: Immediate 1-shot `PressThrough` on newly added/faster `busy` cells.
        while let Some(cell) = self.speed.as_mut().and_then(|sp| sp.pop_busy()) {
            if !self.propagation_in_window(cell) || !self.archive.cells[cell as usize].busy {
                continue;
            }
            let src = cell as usize;
            let (op, inputs) = plan(&self.archive, &self.cfg, src, &mut self.rng);
            let guide_press_through = op == Operator::PressThrough
                && self.speed.as_ref().is_some_and(|sp| sp.route.guide_mode);
            let c = &self.archive.cells[src];
            let node = c.node as usize;
            let meta = StartMeta::from_archive(&self.archive, node);
            let recipe = self.archive.restore_recipe(node)?;
            return Ok(Some((
                AsyncJob::Pellet {
                    src,
                    node,
                    frames: c.frames,
                    p: c.p(),
                    busy: c.busy,
                    start_zone: self.archive.nodes[node].zone,
                    meta,
                    op,
                    inputs,
                    guide_press_through,
                    ga_fallback: false,
                    is_prop: true,
                    recipe,
                },
                true,
            )));
        }

        // Phase 1a (`--guide-m64`): Cross-game human segment grafting + transplant.
        if self.speed.as_ref().is_some_and(|sp| sp.route.guide_mode) {
            while let Some((cell, g_idx)) = self.speed.as_mut().and_then(|sp| sp.pop_guide_graft()) {
                if !self.propagation_in_window(cell) {
                    continue;
                }
                let src = cell as usize;
                let c = &self.archive.cells[src];
                let node = c.node as usize;
                let meta = StartMeta::from_archive(&self.archive, node);
                let recipe = self.archive.restore_recipe(node)?;
                return Ok(Some((
                    AsyncJob::PropGuideGraft {
                        src,
                        node,
                        frames: c.frames,
                        p: c.p(),
                        start_zone: self.archive.nodes[node].zone,
                        meta,
                        recipe,
                        g_idx,
                    },
                    true,
                )));
            }
        }

        // Phase 1b: Unified Anchor Suffix Cascades (Zone-Boundary + SoftLens).
        while let Some((cell, aid)) = self.speed.as_mut().and_then(|sp| sp.pop_anchor(&mut self.rng)) {
            if !self.propagation_in_window(cell) {
                continue;
            }
            let (e_idx, e_kind, e_busy, route_frame) = {
                let sp = self.speed.as_ref().unwrap();
                let e = &sp.route.anchors[aid];
                if e.idx + 1 >= sp.route.inputs.len() {
                    continue;
                }
                (e.idx, e.kind, e.busy, sp.route.pts[e.idx].frame)
            };
            let src = cell as usize;
            let c = &self.archive.cells[src];
            let node = c.node as usize;
            let expected_lead = (route_frame as i64 - c.frames as i64).max(0);
            let meta = StartMeta::from_archive(&self.archive, node);
            let recipe = self.archive.restore_recipe(node)?;
            let rng = SmallRng::seed_from_u64(self.rng.random());
            return Ok(Some((
                AsyncJob::PropAnchor {
                    src,
                    node,
                    frames: c.frames,
                    p: c.p(),
                    start_zone: self.archive.nodes[node].zone,
                    meta,
                    recipe,
                    aid,
                    e_idx,
                    e_kind,
                    e_busy,
                    expected_lead,
                    rng,
                },
                true,
            )));
        }

        // Phase 1c: Pose-matched time-shifted incumbent suffix replays.
        while let Some((cell, m)) = self.speed.as_mut().and_then(|sp| sp.pop_pose_prop()) {
            if !self.propagation_in_window(cell) {
                continue;
            }
            let Some(inc) = self.speed.as_ref().and_then(|sp| sp.incumbent_route().cloned()) else {
                break;
            };
            if m + 1 >= inc.inputs.len() {
                continue;
            }
            let src = cell as usize;
            let c = &self.archive.cells[src];
            let node = c.node as usize;
            let meta = StartMeta::from_archive(&self.archive, node);
            let recipe = self.archive.restore_recipe(node)?;
            return Ok(Some((
                AsyncJob::PropPose {
                    src,
                    node,
                    frames: c.frames,
                    p: c.p(),
                    start_zone: self.archive.nodes[node].zone,
                    meta,
                    recipe,
                    m,
                    inc_route: inc,
                },
                true,
            )));
        }

        // Phase 2: Single-node grafts (bounded by `cfg.speed.prop` frame share).
        let under_share = self
            .speed
            .as_ref()
            .is_some_and(|sp| (sp.prop.frames as f64) < share * self.frames.max(1) as f64);
        if under_share {
            while let Some((cell, child)) = self.speed.as_mut().and_then(|sp| sp.pop()) {
                if !self.propagation_in_window(cell) {
                    continue;
                }
                let inputs = self.archive.inputs(child as usize).to_vec();
                if inputs.is_empty() {
                    continue;
                }
                let src = cell as usize;
                let c = &self.archive.cells[src];
                let node = c.node as usize;
                let meta = StartMeta::from_archive(&self.archive, node);
                let recipe = self.archive.restore_recipe(node)?;
                return Ok(Some((
                    AsyncJob::PropGraft {
                        src,
                        node,
                        frames: c.frames,
                        p: c.p(),
                        busy: c.busy,
                        start_zone: self.archive.nodes[node].zone,
                        meta,
                        recipe,
                        inputs,
                        unsolved: false,
                    },
                    true,
                )));
            }
        }
        Ok(None)
    }

    /// v125: Pure-RAM coordinator job builder (ZERO `coord_game` WASM!).
    /// Dispatches propagation cascades, `Route`, `DirectivePick`,
    /// `ShellRejumpSeed`, and `Pellet` (including guide-aware `PressThrough`)
    /// jobs to worker threads. Returns `(job, is_prop)`.
    fn next_async_job(&mut self, prop_in_flight: usize, max_prop_in_flight: usize) -> Result<Option<(AsyncJob, bool)>> {
        self.selected_arm = None;
        if prop_in_flight < max_prop_in_flight
            && let Some(prop_job) = self.next_prop_job()?
        {
            return Ok(Some(prop_job));
        }
        for _ in 0..128 {
            let mut rng = SmallRng::seed_from_u64(self.rng.random());
            let want_ga = self.ga_batch();
            let solved = self.regime() == crate::speed::AdaptiveRegime::Solved;
            let (eff_explore, macro_escape_p) = if solved {
                crate::speed::solved_escape_boost(self.stalled_ga_expansions, self.cfg.speed.explore)
            } else {
                (self.cfg.speed.explore, 0.0)
            };
            let macro_escape = want_ga && solved && macro_escape_p > 0.0 && rng.random_bool(macro_escape_p);
            let explore_step = want_ga
                && self.speed.is_some()
                && !macro_escape
                && eff_explore > 0.0
                && rng.random_bool(eff_explore);
            let src = if macro_escape {
                let (from, to) = (self.cfg.speed.from_frame, self.cfg.speed.to_frame);
                self.select_ts_arm(2, from, to)
                    .or_else(|| {
                        self.speed
                            .as_ref()
                            .and_then(|sp| sp.select_macro_escape(&self.archive, &mut self.rng, from, to))
                            .map(|c| self.note_select_arm(c, 2))
                    })
                    .or_else(|| self.select(true, want_ga))
            } else {
                self.select(explore_step, want_ga)
            };
            let Some(src) = src else { return Ok(None) };
            let cell = &self.archive.cells[src];
            let node = cell.node as usize;
            let cell_frames = cell.frames;
            let cell_p = cell.p();
            let cell_busy = cell.busy;
            let cell_group = cell.group;
            let start_zone = self.archive.nodes[node].zone;

            if want_ga && !cell_busy {
                let shell_rejump_dead = self
                    .kinds
                    .get("Tech::ShellRejump")
                    .is_some_and(crate::ga::KindStats::is_dead_throttled);
                let shell_seed_p = if shell_rejump_dead { 0.01 } else { 0.15 };
                if let Some(seed) = self.speed.as_ref().and_then(|sp| {
                    if sp.route.guide_mode || sp.shell_seeds.is_empty() || !rng.random_bool(shell_seed_p) {
                        return None;
                    }
                    let from = self.cfg.speed.from_frame.max(self.cfg.trial_from);
                    let hi = if self.cfg.speed.to_frame == 0 { u32::MAX } else { self.cfg.speed.to_frame };
                    let elig: Vec<&crate::speed::ShellLandingSeed> = sp
                        .shell_seeds
                        .iter()
                        .filter(|s| s.frame >= from && s.frame <= hi)
                        .collect();
                    if elig.is_empty() {
                        None
                    } else {
                        Some(elig[rng.random_range(0..elig.len())].clone())
                    }
                }) {
                    let meta = StartMeta::from_archive(&self.archive, seed.node);
                    let recipe = self.archive.restore_recipe(seed.node)?;
                    return Ok(Some((
                        AsyncJob::ShellRejumpSeed { seed, meta, recipe, rng },
                        false,
                    )));
                }
                let sub_prog = self.archive.groups[cell_group as usize]
                    .lanes
                    .get(cell.lane as usize)
                    .map_or(0, |l| l.sub_prog);
                let route_p = self.tree.group_route_share(cell_group as usize).unwrap_or(if sub_prog > 0 { 0.35 } else { 0.73 });
                let use_route = !explore_step
                    && self.speed.is_some()
                    && self.cfg.speed.ga_route
                    && (macro_escape || !self.cfg.speed.ga_hybrid || rng.random_bool(route_p));
                let mut pick_directive = !use_route;
                if use_route {
                    let plan = {
                        let route = self.speed.as_ref().unwrap().route.as_ref();
                        if macro_escape && rng.random_bool(0.65) {
                            crate::speed::plan_macro_escape_job(&self.archive, &self.cfg, route, src, &mut rng)
                        } else {
                            crate::speed::plan_route_job(&self.archive, &self.cfg, route, src, &mut rng)
                        }
                    };
                    if matches!(plan, Some(crate::speed::RoutePlan::Reach { .. }))
                        && !crate::speed::keep_reach_route(&self.kinds, &mut rng)
                    {
                        pick_directive = true;
                    } else if let Some(plan) = plan {
                        let coin_sig = self.archive.nodes[node].coin_sig;
                        let area_mask = self.archive.nodes[node].area_mask;
                        let meta = StartMeta::from_archive(&self.archive, node);
                        let recipe = self.archive.restore_recipe(node)?;
                        return Ok(Some((
                            AsyncJob::Route {
                                src,
                                node,
                                frames: cell_frames,
                                p: cell_p,
                                busy: cell_busy,
                                start_zone,
                                meta,
                                coin_sig,
                                area_mask,
                                recipe,
                                plan,
                                rng,
                            },
                            false,
                        )));
                    }
                }
                if pick_directive {
                    let guide_anchor = self
                        .speed
                        .as_ref()
                        .filter(|sp| sp.route.guide_mode)
                        .and_then(|sp| sp.route.guide_anchor(&self.archive, cell).map(|(idx, _)| idx));
                    let meta = StartMeta::from_archive(&self.archive, node);
                    let key = cell.key.clone();
                    let recipe = self.archive.restore_recipe(node)?;
                    let kinds = self.ctx_kinds.global(&self.kinds);
                    let stage_kinds = self.cfg.ga.learn.then(|| self.ctx_kinds.group(cell_group, &self.kinds, &self.stage_kinds));
                    return Ok(Some((
                        AsyncJob::DirectivePick {
                            src,
                            node,
                            frames: cell_frames,
                            p: cell_p,
                            busy: cell_busy,
                            start_zone,
                            group: cell_group,
                            meta,
                            key,
                            guide_anchor,
                            recipe,
                            kinds,
                            stage_kinds,
                            rng,
                        },
                        false,
                    )));
                }
            }

            let (op, inputs) = plan(&self.archive, &self.cfg, src, &mut rng);
            let guide_press_through = op == Operator::PressThrough
                && self.speed.as_ref().is_some_and(|sp| sp.route.guide_mode);
            let ga_fallback = want_ga && !cell_busy;
            let meta = StartMeta::from_archive(&self.archive, node);
            let recipe = self.archive.restore_recipe(node)?;
            return Ok(Some((
                AsyncJob::Pellet {
                    src,
                    node,
                    frames: cell_frames,
                    p: cell_p,
                    busy: cell_busy,
                    start_zone,
                    meta,
                    op,
                    inputs,
                    guide_press_through,
                    ga_fallback,
                    is_prop: false,
                    recipe,
                },
                false,
            )));
        }
        Ok(None)
    }

    /// Plans the next job and sends it to worker `wid`. False if there is none now.
    fn dispatch_async(&mut self, d: &mut AsyncDispatch, job_txs: &[Option<mpsc::Sender<AsyncJob>>], wid: usize) -> Result<bool> {
        let Some(tx) = &job_txs[wid] else { return Ok(false) };
        let Some((job, is_prop)) = self.next_async_job(d.prop_in_flight, d.max_prop_in_flight)? else {
            return Ok(false);
        };
        d.arms[wid] = self.selected_arm.take();
        d.pressing[wid] = job.busy_src();
        if let Some(cell) = d.pressing[wid] {
            self.archive.set_in_flight_busy(cell, true);
        }
        let _ = tx.send(job);
        d.in_flight += 1;
        d.prop_in_flight += is_prop as usize;
        Ok(true)
    }

    /// v125: Builds a fallback `Pellet` job on pure RAM when a worker's
    /// `DirectivePick` or `ShellRejumpSeed` found 0 eligible directives.
    fn make_fallback_pellet(&mut self, src: usize, ga_fallback: bool, mut rng: SmallRng) -> Result<AsyncJob> {
        let (op, inputs) = plan(&self.archive, &self.cfg, src, &mut rng);
        let guide_press_through = op == Operator::PressThrough
            && self.speed.as_ref().is_some_and(|sp| sp.route.guide_mode);
        let c = &self.archive.cells[src];
        let node = c.node as usize;
        let meta = StartMeta::from_archive(&self.archive, node);
        let recipe = self.archive.restore_recipe(node)?;
        Ok(AsyncJob::Pellet {
            src,
            node,
            frames: c.frames,
            p: c.p(),
            busy: c.busy,
            start_zone: self.archive.nodes[node].zone,
            meta,
            op,
            inputs,
            guide_press_through,
            ga_fallback,
            is_prop: false,
            recipe,
        })
    }

    /// v124/v125: Pure-RAM atomic merge of one finished async worker's pre-played,
    /// per-bucket-filtered, LZ4-packed rollouts (ZERO coordinator WASM!).
    fn merge_async_work(&mut self, arm: Option<u8>, work: AsyncDoneKind) -> Result<()> {
        match work {
            AsyncDoneKind::Pellet { op, src, p, parts, sim_frames, ga_fallback } => {
                if ga_fallback {
                    self.ga.fallbacks += 1;
                }
                let merged = if ga_fallback {
                    self.archive.merge_batch_fallback(src, parts)
                } else {
                    self.archive.merge_batch(src, parts)
                };
                if let Some(m) = merged {
                    self.count(arm, src, op, p, &m, sim_frames);
                } else {
                    let s = &mut self.operators[op.index()];
                    s.rollouts += 1;
                    s.frames += sim_frames;
                    self.count_rollout_cost(src, sim_frames);
                }
                self.drain_log();
                self.archive.free_pending();
            }
            AsyncDoneKind::Ga { src, selected, detached, node, p, parts, kind, met, eligible, sim_frames, inv, skipped_inverse_follow } => {
                if skipped_inverse_follow {
                    return Ok(());
                }
                if let Some(sp) = self.speed.as_mut() {
                    sp.prop.inverse_rejoins_tried += inv.tried;
                    sp.prop.inverse_rejoins_hit += inv.hit;
                    sp.prop.dominance_cutoffs += inv.dom_cutoffs;
                }
                if self.archive.drop_stale && !detached && self.archive.cells[src].node as usize != node {
                    self.archive.stale += 1;
                    self.ga.stale += 1;
                    self.ga.expansions += 1;
                    self.ga.frames += sim_frames;
                    self.ga.met += met as u64;
                    self.ga.eligible += eligible as u64;
                    if let Some(kind) = kind {
                        self.record_directive(src, kind, met, sim_frames, &Merged::default());
                    }
                    self.count_rollout_cost(selected, sim_frames);
                    return Ok(());
                }
                self.merge_ga(arm, GaOut {
                    src,
                    selected,
                    detached,
                    p,
                    op: Operator::Ga,
                    parts,
                    kind,
                    met,
                    eligible,
                    frames: sim_frames,
                });
                self.drain_log();
                self.archive.free_pending();
            }
            AsyncDoneKind::PropGraft { parts, sim_frames, unsolved } => {
                let mut merged = Merged::default();
                for r in parts {
                    if let Some(m) = self.archive.merge_part(r) {
                        merged.add(&m);
                    }
                }
                self.frames += sim_frames;
                if unsolved {
                    self.unsolved_prop_frames += sim_frames;
                } else if let Some(sp) = self.speed.as_mut() {
                    sp.prop.tried += 1;
                    sp.prop.frames += sim_frames;
                    sp.prop.improved += merged.improved as u64;
                    sp.prop.added += merged.added as u64;
                }
                self.drain_log();
                self.archive.free_pending();
            }
            AsyncDoneKind::PropGuideGraft { parts, prop_metas, spans } => {
                for pm in prop_metas {
                    self.apply_prop_run_meta(true, pm);
                }
                for (r, span) in parts.into_iter().zip(spans.into_iter()) {
                    let n = r.inputs.len() as u64;
                    let m = self.archive.merge_part(r).unwrap_or_default();
                    self.frames += n;
                    if let Some(sp) = self.speed.as_mut() {
                        sp.prop.tried += 1;
                        sp.prop.frames += n;
                        sp.prop.improved += m.improved as u64;
                        sp.prop.added += m.added as u64;
                        sp.prop.guide_grafts_tried += 1;
                        sp.prop.guide_graft_cells += m.changed as u64;
                        if span as u32 > sp.prop.guide_graft_max_span {
                            sp.prop.guide_graft_max_span = span as u32;
                        }
                        if span >= 45 || m.changed > 0 {
                            sp.prop.guide_grafts_hit += 1;
                        }
                    }
                    self.drain_log();
                }
                self.archive.free_pending();
            }
            AsyncDoneKind::PropAnchor {
                aid,
                expected_lead,
                parts,
                prop_metas,
                bridge_sim,
                soft_bridge,
                max_played,
                suffix_len,
            } => {
                let mut total_sim = bridge_sim;
                self.frames += bridge_sim;
                if let Some(sp) = self.speed.as_mut() {
                    sp.prop.frames += bridge_sim;
                    if soft_bridge {
                        sp.prop.soft_bridges += 1;
                    }
                }
                for pm in prop_metas {
                    total_sim += pm.rejoin_sim;
                    self.apply_prop_run_meta(true, pm);
                }
                let mut total_improved = 0usize;
                for r in parts {
                    let n = r.inputs.len() as u64;
                    let m = self.archive.merge_part(r).unwrap_or_default();
                    self.frames += n;
                    total_sim += n;
                    total_improved += m.improved;
                    if let Some(sp) = self.speed.as_mut() {
                        sp.prop.tried += 1;
                        sp.prop.frames += n;
                        sp.prop.improved += m.improved as u64;
                        sp.prop.added += m.added as u64;
                    }
                    self.drain_log_from(aid + 1);
                }
                let survived = total_improved > 0 || max_played >= 120.min(suffix_len);
                let saved = if survived { expected_lead } else { 0 };
                if let Some(sp) = self.speed.as_mut() {
                    sp.record_anchor_outcome(aid, survived, saved, total_sim);
                }
                self.archive.free_pending();
            }
            AsyncDoneKind::PropPose { parts, prop_metas, waits } => {
                for pm in prop_metas {
                    self.apply_prop_run_meta(true, pm);
                }
                for (r, wait) in parts.into_iter().zip(waits.into_iter()) {
                    let played = r.inputs.len();
                    let n = played as u64;
                    let res = self.archive.merge_part(r).unwrap_or_default();
                    self.frames += n;
                    if let Some(sp) = self.speed.as_mut() {
                        sp.prop.tried += 1;
                        sp.prop.frames += n;
                        sp.prop.improved += res.improved as u64;
                        sp.prop.added += res.added as u64;
                        sp.prop.pose_props_tried += 1;
                        if res.improved > 0 || played >= wait + 45 {
                            sp.prop.pose_props_hit += 1;
                        }
                    }
                    self.drain_log();
                }
                self.archive.free_pending();
            }
        }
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
        if self.workers.is_empty() {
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
        let buckets_arc = self.archive.attach_striped_buckets();

        let (done_tx, done_rx) = mpsc::channel::<(Result<AsyncDone>, Observation)>();
        let mut job_txs: Vec<Option<mpsc::Sender<AsyncJob>>> = Vec::with_capacity(n_workers);
        let mut job_rxs: Vec<mpsc::Receiver<AsyncJob>> = Vec::with_capacity(n_workers);
        for _ in 0..n_workers {
            let (tx, rx) = mpsc::channel::<AsyncJob>();
            job_txs.push(Some(tx));
            job_rxs.push(rx);
        }

        let job_stop = Arc::new(std::sync::atomic::AtomicBool::new(false));
        let (ret_tx, ret_rx) = mpsc::channel::<Worker>();
        for (wid, (mut w, rx)) in workers.into_iter().zip(job_rxs.into_iter()).enumerate() {
            let tx = done_tx.clone();
            let rtx = ret_tx.clone();
            let tree = tree_arc.clone();
            let route = route_arc.clone();
            let buckets = buckets_arc.clone();
            let stop_flag = job_stop.clone();
            std::thread::spawn(move || {
                let _stop_guard = obrrt_search::cancel::install(stop_flag);
                let replay_runs_from_base = |w: &mut Worker,
                                                 buckets: &crate::archive::StripedBuckets,
                                                 tree: &Tree,
                                                 cfg: &Config,
                                                 src: usize,
                                                 node: usize,
                                                 frames: u32,
                                                 p: f32,
                                                 busy: bool,
                                                 start_zone: u32,
                                                 meta: StartMeta,
                                                 runs: Vec<(Vec<GamePad>, bool)>|
                     -> Result<(Vec<Rollout>, u64)> {
                        let mut parts = Vec::with_capacity(runs.len());
                        let mut extra_frames = 0u64;
                        for (inputs, every) in runs {
                            if inputs.is_empty() {
                                continue;
                            }
                            // Zero-allocation direct WASM memory copy from read-only `w.ga.base`!
                            w.ga.tmp.sync_from(&w.ga.base)?;
                            let r = play_on_loaded_from_view(
                                &mut w.ga.tmp,
                                buckets,
                                tree,
                                cfg,
                                src,
                                node,
                                frames,
                                p,
                                busy,
                                start_zone,
                                meta,
                                inputs,
                                false,
                                every,
                                true,
                                false,
                                0,
                            )?;
                            extra_frames += r.inputs.len() as u64;
                            parts.push(r);
                        }
                        Ok((parts, extra_frames))
                    };
                    while let Ok(job) = rx.recv() {
                        let mut obs = Observation::default();
                        let out: Result<AsyncDone> = match job {
                            AsyncJob::Pellet {
                                src,
                                node,
                                frames,
                                p,
                                busy,
                                start_zone,
                                meta,
                                op,
                                inputs,
                                guide_press_through,
                                ga_fallback,
                                is_prop,
                                recipe,
                            } => (|| -> Result<AsyncDone> {
                                recipe.apply_with_remat(&buckets, &mut w.ga.tmp)?;
                                let r = if guide_press_through
                                    && let Some(r_ref) = route.as_deref().filter(|r| r.guide_mode)
                                {
                                    play_press_through_with_guide_view(
                                        &mut w.ga.tmp,
                                        buckets.as_ref(),
                                        &tree,
                                        &cfg_copy,
                                        r_ref,
                                        src,
                                        node,
                                        frames,
                                        p,
                                        start_zone,
                                        meta,
                                        inputs,
                                    )?
                                } else {
                                    play_on_loaded_from_view(
                                        &mut w.ga.tmp,
                                        buckets.as_ref(),
                                        &tree,
                                        &cfg_copy,
                                        src,
                                        node,
                                        frames,
                                        p,
                                        busy,
                                        start_zone,
                                        meta,
                                        inputs,
                                        false,
                                        true,
                                        true,
                                        false,
                                        0,
                                    )?
                                };
                                let sim_frames = r.inputs.len() as u64;
                                Ok(AsyncDone::Work {
                                    wid,
                                    is_prop,
                                    kind: AsyncDoneKind::Pellet {
                                        op,
                                        src,
                                        p,
                                        parts: vec![r],
                                        sim_frames,
                                        ga_fallback,
                                    },
                                })
                            })(),
                            AsyncJob::Route {
                                src,
                                node,
                                frames,
                                p,
                                busy,
                                start_zone,
                                meta,
                                coin_sig,
                                area_mask,
                                recipe,
                                plan,
                                rng,
                            } => (|| -> Result<AsyncDone> {
                                recipe.apply_with_remat(&buckets, &mut w.ga.base)?;
                                if matches!(plan, crate::speed::RoutePlan::InverseFollow { .. }) {
                                    let st = crate::speed::read_phase_state(
                                        &w.ga.base,
                                        frames,
                                        tree.objects,
                                        obrrt_core::version::current(),
                                    );
                                    if crate::speed::inverse_follow_disabled(&tree, &st) {
                                        return Ok(AsyncDone::Work {
                                            wid,
                                            is_prop: false,
                                            kind: AsyncDoneKind::Ga {
                                                src,
                                                selected: src,
                                                detached: false,
                                                node,
                                                p,
                                                parts: Vec::new(),
                                                kind: None,
                                                met: false,
                                                eligible: 0,
                                                sim_frames: 0,
                                                inv: crate::speed::InverseCounters::default(),
                                                skipped_inverse_follow: true,
                                            },
                                        });
                                    }
                                }
                                let save = w.ga.base.save_state();
                                let r_ref = route.as_deref().expect("route job requires route");
                                let (runs, kind, met, mut sim_frames, inv) = crate::speed::run_route_job(
                                    &mut w, &tree, &cfg_copy, r_ref, &save, frames, coin_sig, area_mask, plan, rng,
                                )?;
                                w.ga.base.load_state(&save)?;
                                let (parts, extra) = replay_runs_from_base(
                                    &mut w, buckets.as_ref(), &tree, &cfg_copy,
                                    src, node, frames, p, busy, start_zone, meta, runs,
                                )?;
                                sim_frames += extra;
                                Ok(AsyncDone::Work {
                                    wid,
                                    is_prop: false,
                                    kind: AsyncDoneKind::Ga {
                                        src,
                                        selected: src,
                                        detached: false,
                                        node,
                                        p,
                                        parts,
                                        kind: Some(kind),
                                        met,
                                        eligible: 1,
                                        sim_frames,
                                        inv,
                                        skipped_inverse_follow: false,
                                    },
                                })
                            })(),
                            AsyncJob::DirectivePick {
                                src,
                                node,
                                frames,
                                p,
                                busy,
                                start_zone,
                                group,
                                meta,
                                key,
                                guide_anchor,
                                recipe,
                                kinds,
                                stage_kinds,
                                mut rng,
                            } => (|| -> Result<AsyncDone> {
                                recipe.apply_with_remat(&buckets, &mut w.ga.base)?;
                                let Some(pick) = crate::ga::pick_directive_on_worker(
                                    &w.ga.base,
                                    &tree,
                                    &cfg_copy,
                                    group,
                                    frames,
                                    meta.entry_frames,
                                    &key,
                                    guide_anchor,
                                    Some(kinds.as_ref()),
                                    stage_kinds.as_deref(),
                                    route.as_deref(),
                                    buckets.trial_goal,
                                    &mut rng,
                                    &mut obs,
                                ) else {
                                    return Ok(AsyncDone::FallbackPellet { wid, src, ga_fallback: true, rng });
                                };
                                if let Some(req) = pick.snap_req {
                                    // Keep `w.ga.base` loaded with `src` as a zero-copy backup!
                                    return Ok(AsyncDone::WantSnap {
                                        wid,
                                        orig_src: src,
                                        orig_node: node,
                                        orig_frames: frames,
                                        orig_p: p,
                                        orig_busy: busy,
                                        orig_zone: start_zone,
                                        orig_meta: meta,
                                        obj: pick.obj,
                                        eligible: pick.eligible,
                                        req,
                                        rng,
                                    });
                                }
                                let (runs, kind, met, mut sim_frames) = crate::ga::run_directive_on_base(
                                    &mut w, &cfg_copy, frames, pick.obj.as_ref(), rng,
                                    Some(Probe {
                                        tree: &tree, guide: route.as_deref(), trial: buckets.trial_goal,
                                        entry: meta.entry_frames, observation: &mut obs,
                                    }),
                                )?;
                                let (parts, extra) = replay_runs_from_base(
                                    &mut w, buckets.as_ref(), &tree, &cfg_copy,
                                    src, node, frames, p, busy, start_zone, meta, runs,
                                )?;
                                sim_frames += extra;
                                Ok(AsyncDone::Work {
                                    wid,
                                    is_prop: false,
                                    kind: AsyncDoneKind::Ga {
                                        src,
                                        selected: src,
                                        detached: false,
                                        node,
                                        p,
                                        parts,
                                        kind: Some(kind),
                                        met,
                                        eligible: pick.eligible,
                                        sim_frames,
                                        inv: crate::speed::InverseCounters::default(),
                                        skipped_inverse_follow: false,
                                    },
                                })
                            })(),
                            AsyncJob::DirectiveExec {
                                orig_src,
                                orig_node,
                                orig_frames,
                                orig_p,
                                orig_busy,
                                orig_zone,
                                orig_meta,
                                snap,
                                obj,
                                eligible,
                                rng,
                            } => (|| -> Result<AsyncDone> {
                                let (mut src, mut node, mut frames, mut p, mut busy, mut start_zone, mut meta) =
                                    (orig_src, orig_node, orig_frames, orig_p, orig_busy, orig_zone, orig_meta);
                                if let Some(stgt) = snap {
                                    // Restore candidate into `w.ga.tmp` leaving `w.ga.base` untouched!
                                    stgt.recipe.apply_with_remat(&buckets, &mut w.ga.tmp)?;
                                    if crate::ga::snap_candidate_valid(&w.ga.tmp, stgt.frames, obj.as_ref()) {
                                        std::mem::swap(&mut w.ga.base, &mut w.ga.tmp);
                                        src = stgt.src;
                                        node = stgt.node;
                                        frames = stgt.frames;
                                        p = stgt.p;
                                        busy = stgt.busy;
                                        start_zone = stgt.start_zone;
                                        meta = stgt.meta;
                                    }
                                }
                                let (runs, kind, met, mut sim_frames) = crate::ga::run_directive_on_base(
                                    &mut w, &cfg_copy, frames, obj.as_ref(), rng,
                                    Some(Probe {
                                        tree: &tree, guide: route.as_deref(), trial: buckets.trial_goal,
                                        entry: meta.entry_frames, observation: &mut obs,
                                    }),
                                )?;
                                let (parts, extra) = replay_runs_from_base(
                                    &mut w, buckets.as_ref(), &tree, &cfg_copy,
                                    src, node, frames, p, busy, start_zone, meta, runs,
                                )?;
                                sim_frames += extra;
                                Ok(AsyncDone::Work {
                                    wid,
                                    is_prop: false,
                                    kind: AsyncDoneKind::Ga {
                                        src,
                                        selected: orig_src,
                                        detached: false,
                                        node,
                                        p: orig_p,
                                        parts,
                                        kind: Some(kind),
                                        met,
                                        eligible,
                                        sim_frames,
                                        inv: crate::speed::InverseCounters::default(),
                                        skipped_inverse_follow: false,
                                    },
                                })
                            })(),
                            AsyncJob::ShellRejumpSeed { seed, meta, recipe, rng } => (|| -> Result<AsyncDone> {
                                recipe.apply_with_remat(&buckets, &mut w.ga.base)?;
                                let Some(obj) = crate::ga::build_shell_rejump_on_worker(&w.ga.base, &tree, &seed) else {
                                    return Ok(AsyncDone::FallbackPellet { wid, src: seed.src, ga_fallback: false, rng });
                                };
                                let (runs, kind, met, mut sim_frames) = crate::ga::run_directive_on_base(
                                    &mut w, &cfg_copy, seed.frame, obj.as_ref(), rng,
                                    Some(Probe {
                                        tree: &tree, guide: route.as_deref(), trial: buckets.trial_goal,
                                        entry: meta.entry_frames, observation: &mut obs,
                                    }),
                                )?;
                                let (parts, extra) = replay_runs_from_base(
                                    &mut w, buckets.as_ref(), &tree, &cfg_copy,
                                    seed.src, seed.node, seed.frame, seed.p, false, seed.start_zone, meta, runs,
                                )?;
                                sim_frames += extra;
                                Ok(AsyncDone::Work {
                                    wid,
                                    is_prop: false,
                                    kind: AsyncDoneKind::Ga {
                                        src: seed.src,
                                        selected: seed.src,
                                        detached: true,
                                        node: seed.node,
                                        p: seed.p,
                                        parts,
                                        kind: Some(kind),
                                        met,
                                        eligible: 1,
                                        sim_frames,
                                        inv: crate::speed::InverseCounters::default(),
                                        skipped_inverse_follow: false,
                                    },
                                })
                            })(),
                            AsyncJob::PropGraft {
                                src,
                                node,
                                frames,
                                p,
                                busy,
                                start_zone,
                                meta,
                                recipe,
                                inputs,
                                unsolved,
                            } => (|| -> Result<AsyncDone> {
                                recipe.apply_with_remat(&buckets, &mut w.ga.tmp)?;
                                let r = play_on_loaded_from_view(
                                    &mut w.ga.tmp,
                                    buckets.as_ref(),
                                    &tree,
                                    &cfg_copy,
                                    src,
                                    node,
                                    frames,
                                    p,
                                    busy,
                                    start_zone,
                                    meta,
                                    inputs,
                                    false,
                                    true,
                                    true,
                                    false,
                                    0,
                                )?;
                                let sim_frames = r.inputs.len() as u64;
                                Ok(AsyncDone::Work {
                                    wid,
                                    is_prop: true,
                                    kind: AsyncDoneKind::PropGraft {
                                        parts: vec![r],
                                        sim_frames,
                                        unsolved,
                                    },
                                })
                            })(),
                            AsyncJob::PropGuideGraft {
                                src,
                                node,
                                frames,
                                p,
                                start_zone,
                                meta,
                                recipe,
                                g_idx,
                            } => (|| -> Result<AsyncDone> {
                                let r_ref = route.as_deref().expect("guide graft requires route");
                                recipe.apply_with_remat(&buckets, &mut w.ga.base)?;
                                let mut budget = crate::speed::PropBudget::new(crate::speed::PROP_CALL_FRAME_BUDGET);
                                let mut parts = Vec::new();
                                let mut prop_metas = Vec::new();
                                let mut spans = Vec::new();
                                let mut graft_hit_goal = false;
                                for &wait in &[0usize, 1, 2] {
                                    w.ga.tmp.sync_from(&w.ga.base)?;
                                    let (r, pm) = play_guide_graft_view(
                                        &mut w.ga.tmp,
                                        buckets.as_ref(),
                                        &tree,
                                        &cfg_copy,
                                        r_ref,
                                        src,
                                        node,
                                        frames,
                                        p,
                                        start_zone,
                                        meta,
                                        g_idx,
                                        wait,
                                        crate::speed::PROP_HOP_MAX_SPAN,
                                        &mut budget,
                                    )?;
                                    let span = pm.span;
                                    let finished = pm.finished;
                                    if pm.goal_reached {
                                        graft_hit_goal = true;
                                    }
                                    parts.push(r);
                                    prop_metas.push(pm);
                                    spans.push(span);
                                    if finished || span >= 180 {
                                        break;
                                    }
                                }
                                if !graft_hit_goal {
                                    w.ga.tmp.sync_from(&w.ga.base)?;
                                    let (r, span) = play_guide_transplant_view(
                                        &mut w.ga.tmp,
                                        buckets.as_ref(),
                                        &tree,
                                        &cfg_copy,
                                        r_ref,
                                        src,
                                        node,
                                        frames,
                                        p,
                                        start_zone,
                                        meta,
                                        g_idx,
                                        crate::speed::GUIDE_TRANSPLANT_MAX_FRAMES,
                                    )?;
                                    parts.push(r);
                                    spans.push(span);
                                }
                                Ok(AsyncDone::Work {
                                    wid,
                                    is_prop: true,
                                    kind: AsyncDoneKind::PropGuideGraft { parts, prop_metas, spans },
                                })
                            })(),
                            AsyncJob::PropAnchor {
                                src,
                                node,
                                frames,
                                p,
                                start_zone,
                                meta,
                                recipe,
                                aid,
                                e_idx,
                                e_kind,
                                e_busy,
                                expected_lead,
                                mut rng,
                            } => (|| -> Result<AsyncDone> {
                                let r_ref = route.as_deref().expect("anchor prop requires route");
                                recipe.apply_with_remat(&buckets, &mut w.ga.base)?;
                                let suffix = &r_ref.inputs[e_idx + 1..];
                                let waits: &[usize] = match e_kind {
                                    crate::speed::AnchorKind::ZoneEntry => {
                                        if e_busy { &[0, 1] } else { &[0, 1, 2, 3, 6, 10] }
                                    }
                                    crate::speed::AnchorKind::SoftLens { .. } => &[0, 1, 2],
                                };
                                let mut budget = crate::speed::PropBudget::new(crate::speed::PROP_CALL_FRAME_BUDGET);
                                let mut parts = Vec::new();
                                let mut prop_metas = Vec::new();
                                let mut max_played = 0usize;
                                for &wait in waits {
                                    w.ga.tmp.sync_from(&w.ga.base)?;
                                    let idle = vec![GamePad::new(0, 0, 0); wait];
                                    let (r, pm) = play_suffix_on_route_view(
                                        &mut w.ga.tmp,
                                        buckets.as_ref(),
                                        &tree,
                                        &cfg_copy,
                                        Some(r_ref),
                                        src,
                                        node,
                                        frames,
                                        p,
                                        start_zone,
                                        meta,
                                        e_idx,
                                        suffix,
                                        &idle,
                                        &mut budget,
                                    )?;
                                    let played = r.inputs.len();
                                    let finished = pm.finished;
                                    max_played = max_played.max(played.saturating_sub(wait));
                                    parts.push(r);
                                    prop_metas.push(pm);
                                    if finished {
                                        break;
                                    }
                                }
                                let mut bridge_sim = 0u64;
                                let mut soft_bridge = false;
                                if let crate::speed::AnchorKind::SoftLens { bridge_frames, .. } = e_kind
                                    && bridge_frames > 0
                                    && max_played < 120
                                    && max_played < suffix.len()
                                {
                                    let span = (bridge_frames as usize).clamp(8, 48);
                                    let last = r_ref.pts.len().saturating_sub(1);
                                    let gate = (e_idx + span).min(last);
                                    let gate_record = r_ref.pts[gate].frame;
                                    if gate > e_idx + 4 && frames < gate_record {
                                        let from_st = read_state(&w.ga.base, frames, true);
                                        if !from_st.modal() {
                                            let mut obj = crate::speed::ReachRoute::new(&tree, r_ref, e_idx, gate, gate_record);
                                            obj = obj.with_horizon((span + 16).min(64));
                                            if obrrt_core::Objective::eta(&obj, &from_st, &from_st, &mut obrrt_core::Mem::default())
                                                .frames()
                                                .is_finite()
                                            {
                                                let params = obrrt_search::ga::GaParams { scale: 0.6, ..cfg_copy.ga.params };
                                                if let Ok(att) = w.ga.attempt_full(
                                                    &[&obj],
                                                    &from_st,
                                                    None,
                                                    &mut rng,
                                                    params,
                                                    None,
                                                    None,
                                                ) {
                                                    bridge_sim += att.frames;
                                                    if att.segments.first().is_some_and(|s| s.success) {
                                                        let bridge: Vec<GamePad> =
                                                            att.segments.iter().flat_map(|s| s.inputs.iter().copied()).collect();
                                                        if !bridge.is_empty() && frames + (bridge.len() as u32) < gate_record {
                                                            let gate_suffix = if gate + 1 < r_ref.inputs.len() {
                                                                &r_ref.inputs[gate + 1..]
                                                            } else {
                                                                &[]
                                                            };
                                                            w.ga.tmp.sync_from(&w.ga.base)?;
                                                            let (r, pm) = play_suffix_on_route_view(
                                                                &mut w.ga.tmp,
                                                                buckets.as_ref(),
                                                                &tree,
                                                                &cfg_copy,
                                                                Some(r_ref),
                                                                src,
                                                                node,
                                                                frames,
                                                                p,
                                                                start_zone,
                                                                meta,
                                                                gate,
                                                                gate_suffix,
                                                                &bridge,
                                                                &mut budget,
                                                            )?;
                                                            max_played = max_played.max(r.inputs.len());
                                                            parts.push(r);
                                                            prop_metas.push(pm);
                                                            soft_bridge = true;
                                                        }
                                                    }
                                                }
                                            }
                                        }
                                    }
                                }
                                Ok(AsyncDone::Work {
                                    wid,
                                    is_prop: true,
                                    kind: AsyncDoneKind::PropAnchor {
                                        aid,
                                        expected_lead,
                                        parts,
                                        prop_metas,
                                        bridge_sim,
                                        soft_bridge,
                                        max_played,
                                        suffix_len: suffix.len(),
                                    },
                                })
                            })(),
                            AsyncJob::PropPose {
                                src,
                                node,
                                frames,
                                p,
                                start_zone,
                                meta,
                                recipe,
                                m,
                                inc_route,
                            } => (|| -> Result<AsyncDone> {
                                recipe.apply_with_remat(&buckets, &mut w.ga.base)?;
                                let suffix = &inc_route.inputs[m + 1..];
                                let mut budget = crate::speed::PropBudget::new(crate::speed::PROP_CALL_FRAME_BUDGET);
                                let mut parts = Vec::new();
                                let mut prop_metas = Vec::new();
                                let mut waits = Vec::new();
                                for &wait in &[0usize, 1] {
                                    w.ga.tmp.sync_from(&w.ga.base)?;
                                    let idle = vec![GamePad::new(0, 0, 0); wait];
                                    let (r, pm) = play_suffix_on_route_view(
                                        &mut w.ga.tmp,
                                        buckets.as_ref(),
                                        &tree,
                                        &cfg_copy,
                                        Some(inc_route.as_ref()),
                                        src,
                                        node,
                                        frames,
                                        p,
                                        start_zone,
                                        meta,
                                        m,
                                        suffix,
                                        &idle,
                                        &mut budget,
                                    )?;
                                    let finished = pm.finished;
                                    parts.push(r);
                                    prop_metas.push(pm);
                                    waits.push(wait);
                                    if finished {
                                        break;
                                    }
                                }
                                Ok(AsyncDone::Work {
                                    wid,
                                    is_prop: true,
                                    kind: AsyncDoneKind::PropPose { parts, prop_metas, waits },
                                })
                            })(),
                        };
                        if tx.send((out, obs)).is_err() {
                            break;
                        }
                    }
                    let _ = rtx.send(w);
                });
            }
            drop(done_tx);
            drop(ret_tx);

            let mut d = AsyncDispatch {
                in_flight: 0,
                prop_in_flight: 0,
                max_prop_in_flight: (n_workers / 2).max(1),
                arms: vec![None; n_workers],
                pressing: vec![None; n_workers],
                idle: Default::default(),
            };
            self.archive.clear_in_flight_busy();
            // Seed every worker immediately.
            let mut stop = false;
            let mut stop_at: Option<Instant> = None;
            for wid in 0..n_workers {
                if !self.dispatch_async(&mut d, &job_txs, wid)? {
                    d.idle.push_back(wid);
                    if on_step(self)? {
                        stop = true;
                        break;
                    }
                }
            }
            if stop {
                stop_at = Some(Instant::now());
                for slot in &mut job_txs {
                    *slot = None;
                }
                job_stop.store(true, std::sync::atomic::Ordering::Relaxed);
            }

            let mut loop_err: Option<anyhow::Error> = None;
            const POST_STOP_DRAIN: std::time::Duration = std::time::Duration::from_secs(5);
            while d.in_flight > 0 {
                let first = if let Some(sa) = stop_at {
                    let Some(rem) = POST_STOP_DRAIN.checked_sub(sa.elapsed()) else {
                        eprintln!(
                            "WARN: {} worker(s) wedged in SM64 WASM past {:.0}s stop drain; detaching for clean save/export",
                            d.in_flight,
                            POST_STOP_DRAIN.as_secs_f64()
                        );
                        break;
                    };
                    match done_rx.recv_timeout(rem) {
                        Ok(v) => v,
                        Err(mpsc::RecvTimeoutError::Timeout) => {
                            eprintln!(
                                "WARN: {} worker(s) wedged in SM64 WASM past {:.0}s stop drain; detaching for clean save/export",
                                d.in_flight,
                                POST_STOP_DRAIN.as_secs_f64()
                            );
                            break;
                        }
                        Err(mpsc::RecvTimeoutError::Disconnected) => break,
                    }
                } else {
                    match done_rx.recv() {
                        Ok(v) => v,
                        Err(_) => break,
                    }
                };
                let mut ready = vec![first];
                while let Ok(more) = done_rx.try_recv() {
                    ready.push(more);
                }
                for (item, obs) in ready {
                    self.directive_telemetry.record(obs);
                    d.in_flight -= 1;
                    match item {
                        Ok(AsyncDone::WantSnap {
                            wid,
                            orig_src,
                            orig_node,
                            orig_frames,
                            orig_p,
                            orig_busy,
                            orig_zone,
                            orig_meta,
                            obj,
                            eligible,
                            req,
                            mut rng,
                        }) => {
                            if !stop {
                                let snap = self
                                    .archive
                                    .find_snap_candidate(
                                        orig_src,
                                        obj.kind(),
                                        req.tgt,
                                        req.stay_in_lane,
                                        req.keep_coins,
                                        req.level,
                                        self.cfg.speed.from_frame,
                                        self.cfg.speed.to_frame,
                                        &mut rng,
                                    )
                                    .and_then(|best_i| {
                                        let c2 = &self.archive.cells[best_i];
                                        let n2 = c2.node as usize;
                                        let recipe = self.archive.restore_recipe(n2).ok()?;
                                        Some(SnapTarget {
                                            src: best_i,
                                            node: n2,
                                            frames: c2.frames,
                                            p: c2.p(),
                                            busy: c2.busy,
                                            start_zone: self.archive.nodes[n2].zone,
                                            meta: StartMeta::from_archive(&self.archive, n2),
                                            recipe,
                                        })
                                    });
                                let job = AsyncJob::DirectiveExec {
                                    orig_src,
                                    orig_node,
                                    orig_frames,
                                    orig_p,
                                    orig_busy,
                                    orig_zone,
                                    orig_meta,
                                    snap,
                                    obj,
                                    eligible,
                                    rng,
                                };
                                if let Some(tx) = &job_txs[wid] {
                                    let _ = tx.send(job);
                                    d.in_flight += 1;
                                }
                            }
                        }
                        Ok(AsyncDone::FallbackPellet { wid, src, ga_fallback, rng }) => {
                            if !stop {
                                match self.make_fallback_pellet(src, ga_fallback, rng) {
                                    Ok(job) => {
                                        if let Some(tx) = &job_txs[wid] {
                                            let _ = tx.send(job);
                                            d.in_flight += 1;
                                        }
                                    }
                                    Err(e) => {
                                        loop_err = Some(e);
                                        stop = true;
                                    }
                                }
                            }
                        }
                        Ok(AsyncDone::Work { wid, is_prop, kind }) => {
                            if is_prop {
                                d.prop_in_flight = d.prop_in_flight.saturating_sub(1);
                            }
                            let merged = self.merge_async_work(d.arms[wid].take(), kind);
                            if let Some(cell) = d.pressing[wid].take() {
                                self.archive.set_in_flight_busy(cell, false);
                            }
                            if let Err(e) = merged {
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
                                // This worker and any idle one: the merge may have made
                                // work (or freed a propagation slot) for both.
                                d.idle.push_back(wid);
                                let mut idle = std::mem::take(&mut d.idle);
                                let mut fed = feed_idle(&mut idle, |w| self.dispatch_async(&mut d, &job_txs, w));
                                // Selection is random: with nobody left in flight to wake
                                // us, try once more before giving up the round.
                                if fed.is_ok() && d.in_flight == 0 {
                                    fed = feed_idle(&mut idle, |w| self.dispatch_async(&mut d, &job_txs, w));
                                }
                                d.idle = idle;
                                if let Err(e) = fed {
                                    loop_err = Some(e);
                                    stop = true;
                                }
                            }
                        }
                        Err(e) => {
                            loop_err = Some(e);
                            stop = true;
                        }
                    }
                    if stop {
                        stop_at.get_or_insert_with(Instant::now);
                        for slot in &mut job_txs {
                            *slot = None;
                        }
                        job_stop.store(true, std::sync::atomic::Ordering::Relaxed);
                    }
                }
            }
            for slot in &mut job_txs {
                *slot = None;
            }
            job_stop.store(true, std::sync::atomic::Ordering::Relaxed);
            let mut returned: Vec<Worker> = Vec::with_capacity(n_workers);
            let collect_deadline = Instant::now() + std::time::Duration::from_secs(2);
            while returned.len() < n_workers {
                let Some(rem) = collect_deadline.checked_duration_since(Instant::now()) else {
                    break;
                };
                match ret_rx.recv_timeout(rem) {
                    Ok(w) => returned.push(w),
                    Err(_) => break,
                }
            }
            if returned.len() < n_workers {
                let missing = n_workers - returned.len();
                eprintln!(
                    "WARN: {missing} worker thread(s) did not return within 2s after stop (likely SM64 WASM softlock); respawning fresh replacements"
                );
                for _ in 0..missing {
                    if let (Ok(game), Ok(base), Ok(cur), Ok(tmp)) = (
                        self.game_gen.create_game(),
                        self.game_gen.create_game(),
                        self.game_gen.create_game(),
                        self.game_gen.create_game(),
                    ) {
                        returned.push(Worker {
                            game,
                            ga: obrrt_search::ga::Worker { base, cur, tmp, buttons: self.cfg.buttons },
                            last_node: u32::MAX,
                            last_zone: u32::MAX,
                        });
                    }
                }
            }
            self.archive.detach_striped_buckets();
            self.archive.clear_in_flight_busy();
            self.workers = returned;
            if let Some(e) = loop_err {
                return Err(e);
            }
            Ok(())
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
                let mut row = json!({"name": self.name(i), "cells": g.cells.len(), "visits": g.visits, "succ": g.succ, "best_frames": best});
                if !self.tree.insts[i].obj.rare_directives().is_empty() {
                    let mut by_progress = BTreeMap::<i32, (usize, f32)>::new();
                    for lane in g.lanes.iter().filter(|l| l.prog == g.max_prog) {
                        let (cells, visits) = by_progress.entry(lane.sub_prog).or_default();
                        *cells += lane.cells.len();
                        *visits += lane.visits;
                    }
                    row["sub_progress"] = json!(by_progress);
                }
                row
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

    /// Compact top-N per-directive-kind summary line (`kind:tried/met/+cells`)
    /// for periodic `[Ns]` stats and final summary. Always includes any tried
    /// proactive tech directives (`Tech::SquishCancel`, `Tech::SafeLand`,
    /// `WallKick::Redirect`, `WallKick::Chain`, `Tech::BrakingHsg`,
    /// `Tech::PoleRedirect`, `Tech::BooOverlap`) so workers immediately see
    /// their exact activation and win rates.
    pub fn directives_line(&self, top_n: usize) -> Option<String> {
        let legacy = format_directives_line(&self.kinds, top_n);
        let telemetry = &self.directive_telemetry;
        let lines = telemetry.lines(&telemetry.snapshot(&self.kinds));
        let mut burns: Vec<_> = self.kinds.iter().filter(|(_, s)| s.frames > 0).collect();
        burns.sort_by_key(|(_, s)| std::cmp::Reverse(s.frames));
        let rows = burns.iter().map(|(k, s)| {
            let pct = 100.0 * s.frames as f64 / self.ga.frames.max(1) as f64;
            format!("{k}:{}/{}/{}/{pct:.2}%", s.frames, s.tried, s.met)
        }).collect::<Vec<_>>().join(" ");
        Some(format!("{}\n{lines}\nga_frames {} {} {rows}", legacy.unwrap_or_default(), self.ga.frames, self.ga.expansions))
    }

    /// The best (fewest) frames of a cell with an entry from each named
    /// objective's subtree.
    pub fn best(&self) -> Vec<(String, Option<u32>)> {
        (self.tree.insts.iter())
            .filter(|i| i.name.is_some())
            .map(|i| (i.name.clone().unwrap(), self.archive.best_in(i.id..i.end)))
            .collect()
    }

    /// Predicted vs realised success rate per decile of p (`changed/improved (n)`).
    pub fn calibration(&self) -> String {
        let parts = self.calib.iter().enumerate().filter(|(_, b)| b.0 > 0.0);
        parts
            .map(|(d, b)| {
                let imp = self.calib_imp[d] / b.0;
                format!("{}:{:.2}/{:.2}({})", d, b.1 / b.0, imp, b.0)
            })
            .collect::<Vec<_>>()
            .join(" ")
    }

    /// v129: Compact Thompson Sampling diagnostics (per-selector-arm yield,
    /// selected-cell visit histogram, temporal quartile focus, active window health
    /// & top-10 cell concentration, and operator frame share).
    pub fn thompson_telemetry(&mut self) -> String {
        let arms: Vec<String> = self
            .arm_stats
            .iter()
            .enumerate()
            .filter(|(_, a)| a.0 > 0)
            .map(|(i, &(n, chg, imp))| {
                format!(
                    "{}={}({:.0}%/{:.0}%)",
                    ARM_NAMES[i],
                    n,
                    chg as f64 * 100.0 / n as f64,
                    imp as f64 * 100.0 / n as f64
                )
            })
            .collect();
        const V_NAMES: [&str; 4] = ["v0", "v1-3", "v4-15", "v16+"];
        let vhist: Vec<String> = self
            .visit_hist
            .iter()
            .enumerate()
            .filter(|(_, x)| x.0 > 0)
            .map(|(i, &(n, imp))| format!("{}={}({:.0}%)", V_NAMES[i], n, imp as f64 * 100.0 / n as f64))
            .collect();
        let tq: Vec<String> = self
            .time_quart
            .iter()
            .enumerate()
            .map(|(i, &(n, imp))| {
                let pct = if n > 0 { imp as f64 * 100.0 / n as f64 } else { 0.0 };
                format!("Q{}={}({:.0}%)", i + 1, n, pct)
            })
            .collect();
        // Window health: unvisited %, p50, top-10 visit share, active lane count.
        let (from, to) = (self.cfg.speed.from_frame, self.cfg.speed.to_frame);
        let mut win_quart = [0usize; 4];
        let mut win_ps: Vec<f32> = Vec::new();
        let mut win_vis: Vec<f32> = Vec::new();
        let mut unvisited = 0usize;
        let mut total_vis = 0.0f64;
        for c in &self.archive.cells {
            if !c.dominated && self.archive.in_search_window(c.frames, from, to) {
                win_quart[self.time_bucket(c.frames)] += 1;
                win_ps.push(c.p());
                win_vis.push(c.visits);
                total_vis += c.visits as f64;
                if c.visits == 0.0 {
                    unvisited += 1;
                }
            }
        }
        let n_win = win_ps.len();
        let p50 = if n_win > 0 {
            win_ps.sort_by(|a, b| a.total_cmp(b));
            win_ps[n_win / 2]
        } else {
            0.0
        };
        win_vis.sort_by(|a, b| b.total_cmp(a));
        let top10_vis: f64 = win_vis.iter().take(10).map(|&v| v as f64).sum();
        let top10_pct = if total_vis > 0.0 { top10_vis * 100.0 / total_vis } else { 0.0 };
        let unvis_pct = if n_win > 0 { unvisited as f64 * 100.0 / n_win as f64 } else { 0.0 };
        let active_lanes: usize = self
            .archive
            .groups
            .iter()
            .flat_map(|g| g.lanes.iter())
            .filter(|l| l.visits > 0.0)
            .count();
        let op_f: Vec<String> = self
            .operators
            .iter()
            .enumerate()
            .filter(|(_, s)| s.frames > 0)
            .map(|(i, s)| {
                let pct = if self.frames > 0 { s.frames as f64 * 100.0 / self.frames as f64 } else { 0.0 };
                format!("{}:{:.0}%", crate::inputs::Operator::ALL[i].name(), pct)
            })
            .collect();
        let gpu_tag = if self.gpu_latency.calls > 0 {
            let recent = self.gpu_latency.interval(&mut self.gpu_last_log);
            let rej_pct = if self.gpu_ts_picks > 0 {
                100.0 * self.gpu_ts_rej as f64 / self.gpu_ts_picks as f64
            } else {
                0.0
            };
            let ga = &self.operators[Operator::Ga.index()];
            format!(
                " | gpu_op10={}calls/{}us(rej={:.1}%) dirty={} pack={}us rpc={}us ts_frontier={} ts_arrivals={} reserved={} recent1024={} win_quart={win_quart:?} ga_f_per_rollout={} {recent}",
                self.gpu_latency.calls,
                self.gpu_latency.handler_us / self.gpu_latency.calls,
                rej_pct,
                self.gpu_ts_deltas / self.gpu_latency.calls,
                self.gpu_ts_pack_us / self.gpu_latency.calls,
                self.gpu_latency.rpc_us / self.gpu_latency.calls,
                self.ts_frontier, self.ts_arrivals, self.gpu_reserved, self.gpu_recent,
                ga.frames / ga.rollouts.max(1)
            )
        } else if self.ts_frontier {
            format!(" | ts_frontier=true ts_arrivals={} win_quart={win_quart:?}", self.ts_arrivals)
        } else {
            String::new()
        };
        format!(
            "arms(chg/imp)=[{}] | visits(imp)=[{}] | quart(imp)=[{}] | win={} unvis={:.1}% p50={:.2} top10={:.1}% lanes={} | op_f=[{}]{}",
            arms.join(" "),
            vhist.join(" "),
            tq.join(" "),
            n_win,
            unvis_pct,
            p50,
            top10_pct,
            active_lanes,
            op_f.join(" "),
            gpu_tag
        )
    }

    /// Compact summary of active `RngLens` and critical non-Stage lenses in the archive
    /// (zero hot-loop cost; computed on demand at print time).
    pub fn lens_telemetry_line(&self, max_items: usize) -> Option<String> {
        crate::lens_telemetry::summarize_archive_lenses(&self.tree, &self.archive, max_items).0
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
        let telemetry = &self.directive_telemetry;
        let kinds: serde_json::Map<String, Value> = telemetry.snapshot(&self.kinds).iter().map(|(k, s)| {
            let mut row = s.json();
            row["frame_pct"] = json!(100.0 * s.frames as f64 / self.ga.frames.max(1) as f64);
            (k.to_string(), row)
        }).collect();
        let g = &self.ga;
        let ga = json!({"share": self.cfg.ga.share, "by_frames": self.cfg.ga.by_frames, "harvest": self.cfg.ga.harvest.name(), "learn": self.cfg.ga.learn,
            "batches": g.batches, "expansions": g.expansions, "fallbacks": g.fallbacks, "eligible": g.eligible, "met": g.met, "succ": g.succ,
            "added": g.added, "improved": g.improved, "stale": g.stale, "frames": g.frames, "kinds": kinds,
            "handoff_done": telemetry.done, "handoff_to": telemetry.to, "inverse_rejects": telemetry.rejects,
            "stage_kinds": crate::directive_bandit::stages_json(&self.kinds, &self.stage_kinds, |g| self.name(g as usize))});
        let stats = json!({"version": obrrt_core::version::current().as_str(), "elapsed_s": self.elapsed_s(), "frames": self.frames, "rollouts": self.rollouts,
            "cells": a.cells.len(), "nodes": a.nodes.len(), "stale_rollouts": a.stale, "checkpoints": a.checkpoints(), "save_bytes": a.save_bytes(), "references": a.references().0, "rss_bytes": rss,
            "replaced": a.replaced, "improved_per_mframe": self.improved_per_mframe(), "mem": mem,
            "groups": self.group_stats(), "operators": ops, "ga": ga});
        let mut stats = stats;
        let arms: BTreeMap<_, _> = ARM_NAMES.iter().zip(self.arm_stats)
            .map(|(name, (tried, changed, improved))| (*name, json!({ "tried": tried, "changed": changed, "improved": improved })))
            .collect();
        let entropy = pick_entropy(&self.recent_picks, a.cells.len());
        stats["bandit"] = json!({"entropy": entropy, "window": self.recent_picks.len(), "arms": arms});
        let node = if a.cells.is_empty() { 0 } else { a.cells[self.export_cell()].node as usize };
        stats["lineage_top"] = json!(telemetry.lineage(node, |i| a.nodes[i].parent));
        println!("lineage_top {}", stats["lineage_top"]);
        println!("bandit {}", stats["bandit"]);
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
        let (_, lens_j) = crate::lens_telemetry::summarize_archive_lenses(&self.tree, a, 16);
        if !lens_j.is_null() {
            stats["lens_telemetry"] = lens_j;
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

#[cfg(test)]
mod coin_feasibility_guard_tests {
    use super::should_enforce_coin_feasibility;
    use crate::config::TrialGoal;
    use obrrt_core::St;

    fn mk_course_st(level: u16, course: i16, area: u8, coins: i16, live_yellow_coins: usize) -> St {
        let mut s = crate::testutil::st([0.0; 3], 0.0, level, area, 60);
        s.course = course;
        s.coins = coins;
        s.action = 0x0400_0440; // ACT_WALKING (controllable)
        let mut objs = Vec::with_capacity(live_yellow_coins + 1);
        objs.push(crate::testutil::obj("bhvStar", 0, [0.0; 3]));
        for i in 0..live_yellow_coins {
            let mut c = crate::testutil::obj("bhvYellowCoin", (i + 1) as u16, [0.0; 3]);
            c.interact_type = 0x0000_0010; // INTERACT_COIN
            c.value = 1;
            objs.push(c);
        }
        crate::testutil::with_objects(s, objs)
    }

    #[test]
    fn coin_bad_feasibility_guard_respects_non_100c_subarea_and_trial_goal() {
        // 1. Non-100c visit starting inside a coin-infeasible one-way sub-area
        //    (e.g. SSL Pyramid L8A2 with 0 coins and only 12 live coins, or JRB L12A2 with depleted A1):
        //    `is_coin_feasible(&start, sig)` is false -> MUST NOT enforce coin_bad pruning!
        let start_ssl_a2 = mk_course_st(8, 8, 2, 0, 12);
        assert!(
            !objective_scattershot::objectives::coin_clusters::is_coin_feasible(&start_ssl_a2, 0),
            "SSL L8A2 one-way sub-area with 12 coins must be coin-infeasible"
        );
        assert!(
            !should_enforce_coin_feasibility(None, &start_ssl_a2, 0, &start_ssl_a2),
            "rollout starting in coin-infeasible sub-area must NOT be aborted by coin_bad"
        );

        let start_jrb_a2 = mk_course_st(12, 3, 2, 0, 4);
        assert!(
            !objective_scattershot::objectives::coin_clusters::is_coin_feasible(&start_jrb_a2, 0xFFFF),
            "JRB L12A2 with depleted A1 clusters must be coin-infeasible"
        );
        assert!(
            !should_enforce_coin_feasibility(None, &start_jrb_a2, 0xFFFF, &start_jrb_a2),
            "rollout starting coin-infeasible in JRB L12A2 must NOT be aborted by coin_bad"
        );

        // 2. Non-100c `--trial-goal stars:61+JRB:1` (req_stars[2] = 0x01, no 0x40 bit) starting
        //    coin-feasible in JRB L12A1 (104 live coins): dropping below 100 reachable coins must NOT abort!
        let start_jrb_a1 = mk_course_st(12, 3, 1, 0, 104);
        assert!(objective_scattershot::objectives::coin_clusters::is_coin_feasible(&start_jrb_a1, 0));
        let goal_s1 = TrialGoal::parse("stars:61+JRB:1").unwrap();
        assert!(
            !should_enforce_coin_feasibility(Some(goal_s1), &start_jrb_a1, 0, &start_jrb_a2),
            "non-100c trial_goal without bit 0x40 must NOT enforce 100c coin feasibility"
        );

        // 3. Genuine 100c visit (`stars:62+JRB:4+JRB:7` with bit 0x40, OR open-ended None)
        //    starting coin-feasible in L12A1: MUST still enforce coin_bad when dropping below 100 reachable coins!
        let goal_100c = TrialGoal::parse("stars:62+JRB:4+JRB:7").unwrap();
        assert!(
            should_enforce_coin_feasibility(Some(goal_100c), &start_jrb_a1, 0, &start_jrb_a2),
            "100c trial_goal (bit 0x40) starting feasible MUST still prune coin-infeasible transitions"
        );
        assert!(
            should_enforce_coin_feasibility(None, &start_jrb_a1, 0, &start_jrb_a2),
            "open-ended search starting coin-feasible MUST still prune coin-infeasible transitions"
        );
    }
}

#[cfg(test)]
mod freewheel_tests {
    use super::*;

    #[test]
    fn live_wasm_play_suffix_and_guide_graft_freewheel_past_1200f_and_stop_at_trial_goal() -> Result<()> {
        let rom = std::path::Path::new(env!("CARGO_MANIFEST_DIR"))
            .ancestors()
            .map(|p| p.join("baserom.jp.z64"))
            .find(|p| p.is_file());
        let Some(rom) = rom else {
            eprintln!("live WASM search freewheel test skipped: baserom.jp.z64 not found");
            return Ok(());
        };
        let game_gen = obrrt_core::version::generator(rom.to_str().unwrap())?;
        let mut game = game_gen.create_game()?;

        // Boot straight into Castle Grounds until Mario is controllable and still.
        let mut prefix_pads = Vec::with_capacity(1800);
        for i in 0..1680u32 {
            let mut b = 0u16;
            if (150..160).contains(&i) || (200..300).contains(&i) {
                b = obrrt_core::buttons::START_BUTTON;
            }
            if i % 2 == 0 {
                b = obrrt_core::buttons::A_BUTTON;
            }
            let pad = GamePad::new(b, 0, 0);
            game.step_game(pad)?;
            prefix_pads.push(pad);
        }
        let mut st = read_state(&game, prefix_pads.len() as u32, false);
        while !st.controllable() || st.modal() || st.forward_vel.abs() > 0.5 {
            let b = if !st.controllable() && ((prefix_pads.len() as u32) & 1) == 0 {
                obrrt_core::buttons::A_BUTTON
            } else {
                0
            };
            let pad = GamePad::new(b, 0, 0);
            game.step_game(pad)?;
            prefix_pads.push(pad);
            st = read_state(&game, prefix_pads.len() as u32, false);
        }
        let base_frame = prefix_pads.len() as u32;

        // Record a 1,300-frame live route (> old 900f PROP_HOP_MAX_SPAN and > old 320f GUIDE_TRANSPLANT_MAX_FRAMES).
        const SPAN: usize = 1300;
        let mut suffix_pads = Vec::with_capacity(SPAN);
        let mut suffix_sts = Vec::with_capacity(SPAN);
        for k in 0..SPAN {
            let pad = if (k / 25) % 2 == 0 {
                GamePad::new(0, 70, 0)
            } else {
                GamePad::new(0, -70, 0)
            };
            game.step_game(pad)?;
            suffix_pads.push(pad);
            suffix_sts.push(read_state(&game, base_frame + k as u32 + 1, false));
        }

        // 1. `play_suffix` on a faster arrival MUST freewheel all 1,300 frames in ONE call!
        let tree_s = Tree::load(r#"{"kind":"Root","params":{"grid_log2":7},"children":[{"kind":"Busy"}]}"#)?;
        let mut cfg_s = Config::unified(sm64_ai::noise::Variant::named("pink").unwrap());
        cfg_s.trial_from = base_frame;
        cfg_s.speed.prop_explicit = true;
        cfg_s.speed.prop = 0.0;
        let mut search_s = Search::new(&game_gen, tree_s, cfg_s, 85)?;
        search_s.seed(prefix_pads.clone())?;
        let src_s = search_s.archive.cells.len() - 1;
        // Shift route frames by +5 so `base_frame` beats the reference all the way across 1,300f.
        let mut route_inputs = vec![GamePad::default()];
        route_inputs.extend_from_slice(&suffix_pads);
        let mut route_sts = vec![st.clone()];
        route_sts.extend(suffix_sts.iter().cloned());
        for s in &mut route_sts {
            s.frame += 5;
        }
        let route = crate::speed::Route::new("grounds_suffix".into(), 0, route_inputs, &route_sts, &search_s.tree);
        let mut budget_s = crate::speed::PropBudget::new(crate::speed::PROP_CALL_FRAME_BUDGET);
        let (r_suf, finished_suf) = search_s.play_suffix_on_route(src_s, 0, &suffix_pads, &[], Some(&route), &mut budget_s)?;
        assert!(finished_suf, "locked-on play_suffix must finish cleanly across all 1,300f");
        assert_eq!(
            r_suf.inputs.len(),
            SPAN,
            "play_suffix must freewheel past 1,200f in ONE hop, got {}f",
            r_suf.inputs.len()
        );

        // 2. `play_suffix` with `trial_goal` already satisfied in Castle Grounds (L16 A1) MUST stop immediately!
        search_s.archive.trial_goal = Some(crate::config::TrialGoal::Zone { level: 16, area: 1, rng: crate::config::RngReqs::NONE });
        let mut budget_sg = crate::speed::PropBudget::new(crate::speed::PROP_CALL_FRAME_BUDGET);
        let (r_suf_g, finished_suf_g) = search_s.play_suffix_on_route(src_s, 0, &suffix_pads, &[], Some(&route), &mut budget_sg)?;
        assert!(finished_suf_g, "play_suffix hitting trial_goal must report finished=true");
        assert!(
            r_suf_g.inputs.len() <= 2,
            "play_suffix must stop immediately at trial_goal, got {}f",
            r_suf_g.inputs.len()
        );

        // 3. `play_guide_graft` & `play_guide_transplant` on a `--guide-m64` route MUST freewheel
        //    all 1,300 frames in ONE call, AND stop immediately when `trial_goal` is satisfied!
        let tree_g = Tree::load(r#"{"kind":"Root","params":{"grid_log2":7},"children":[{"kind":"Busy"}]}"#)?;
        let mut cfg_g = Config::unified(sm64_ai::noise::Variant::named("pink").unwrap());
        cfg_g.trial_from = base_frame;
        cfg_g.speed.prop_explicit = true;
        cfg_g.speed.prop = 0.0;
        let mut search_g = Search::new(&game_gen, tree_g, cfg_g, 85)?;
        search_g.seed(prefix_pads.clone())?;
        let src_g = search_g.archive.cells.len() - 1;
        let mut g_in = vec![GamePad::default()];
        g_in.extend_from_slice(&suffix_pads);
        let mut g_st = vec![st.clone()];
        g_st.extend(suffix_sts.iter().cloned());
        search_g.attach_human_guide(
            "grounds_guide.m64",
            g_in,
            &g_st,
            0,
            (SPAN + 1) as u32,
            obrrt_core::version::current(),
        )?;

        let mut budget_g = crate::speed::PropBudget::new(crate::speed::PROP_CALL_FRAME_BUDGET);
        let (r_gg, span_gg, fin_gg, goal_gg) =
            search_g.play_guide_graft(src_g, 0, 0, crate::speed::PROP_HOP_MAX_SPAN, &mut budget_g)?;
        assert!(fin_gg && !goal_gg, "locked-on play_guide_graft must reach guide end cleanly");
        assert_eq!(
            span_gg, SPAN,
            "play_guide_graft must freewheel all {SPAN}f in ONE call, got {span_gg}f (inputs={})",
            r_gg.inputs.len()
        );

        let (r_gt, span_gt) =
            search_g.play_guide_transplant(src_g, 0, crate::speed::GUIDE_TRANSPLANT_MAX_FRAMES)?;
        assert_eq!(
            span_gt, SPAN,
            "play_guide_transplant must freewheel all {SPAN}f in ONE call, got {span_gt}f (inputs={})",
            r_gt.inputs.len()
        );

        search_g.archive.trial_goal = Some(crate::config::TrialGoal::Zone { level: 16, area: 1, rng: crate::config::RngReqs::NONE });
        let mut budget_gs = crate::speed::PropBudget::new(crate::speed::PROP_CALL_FRAME_BUDGET);
        let (r_gg_stop, _, fin_gg_stop, goal_gg_stop) =
            search_g.play_guide_graft(src_g, 0, 0, crate::speed::PROP_HOP_MAX_SPAN, &mut budget_gs)?;
        assert!(fin_gg_stop && goal_gg_stop, "play_guide_graft must report goal_reached=true");
        assert!(
            r_gg_stop.inputs.len() <= 2,
            "play_guide_graft must stop immediately at trial_goal, got {}f",
            r_gg_stop.inputs.len()
        );

        let (r_gt_stop, _) =
            search_g.play_guide_transplant(src_g, 0, crate::speed::GUIDE_TRANSPLANT_MAX_FRAMES)?;
        assert!(
            r_gt_stop.inputs.len() <= 2,
            "play_guide_transplant must stop immediately at trial_goal, got {}f",
            r_gt_stop.inputs.len()
        );

        // 4. v107: with the v98 cooperative stop raised (deadline hit), every unlimited
        //    freewheel hop MUST wind down at once instead of playing all 1,300f while
        //    `run_async` waits (run2b hung 6 min past `--minutes 10`).
        search_g.archive.trial_goal = None;
        search_s.archive.trial_goal = None;
        let stop = std::sync::Arc::new(std::sync::atomic::AtomicBool::new(true));
        let _g = obrrt_search::cancel::install(stop);
        let mut budget_c = crate::speed::PropBudget::new(crate::speed::PROP_CALL_FRAME_BUDGET);
        let (r_gg_c, _, _, _) = search_g.play_guide_graft(src_g, 0, 0, crate::speed::PROP_HOP_MAX_SPAN, &mut budget_c)?;
        assert!(r_gg_c.inputs.len() <= 2, "cancelled play_guide_graft must stop, got {}f", r_gg_c.inputs.len());
        let (r_gt_c, _) = search_g.play_guide_transplant(src_g, 0, crate::speed::GUIDE_TRANSPLANT_MAX_FRAMES)?;
        assert!(r_gt_c.inputs.len() <= 2, "cancelled play_guide_transplant must stop, got {}f", r_gt_c.inputs.len());
        let mut budget_c2 = crate::speed::PropBudget::new(crate::speed::PROP_CALL_FRAME_BUDGET);
        let (r_suf_c, _) = search_s.play_suffix_on_route(src_s, 0, &suffix_pads, &[], Some(&route), &mut budget_c2)?;
        assert!(r_suf_c.inputs.len() <= 2, "cancelled play_suffix must stop, got {}f", r_suf_c.inputs.len());
        Ok(())
    }

    /// v107 filter alias: the post-deadline freewheel hang regression lives in the
    /// live freewheel test above (step 4).
    #[test]
    fn v107_freewheel_hops_wind_down_on_cooperative_stop() -> Result<()> {
        live_wasm_play_suffix_and_guide_graft_freewheel_past_1200f_and_stop_at_trial_goal()
    }
}
