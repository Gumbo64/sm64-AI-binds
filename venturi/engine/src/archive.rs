//! The archive: one cell per distinct key (the fastest state found with it),
//! the input tree that reaches every cell, the checkpoint saves the states are
//! rebuilt from, the stage groups cells are sampled in, and the Bayesian
//! estimate of each cell's chance to pay off.
//!
//! Storage, for millions of cells:
//! - a cell's key is stored once (the index maps a key's hash to cell ids);
//! - every node's inputs live in one flat arena;
//! - only checkpoint nodes hold a save (see `Config::replay_max`); the others
//!   are rebuilt from their nearest saved ancestor (`base`) by replaying.

use std::collections::HashMap;
use std::fs::{self, File};
use std::hash::{Hash, Hasher};
use std::io::{BufWriter, Write};
use std::path::{Path, PathBuf};

use crate::archive_cold::{self, TraceRef};
use crate::archive_port::{PendingRoot, Ports, RunTree, Unported};
use std::sync::atomic::{AtomicBool, AtomicU32, AtomicU64, Ordering};
use std::sync::{Arc, Mutex, RwLock};
use std::time::Instant;

use anyhow::Result;
use rand::Rng;
use rand_distr::{Beta, Distribution};
use sm64_binds::{GamePad, SM64Game, SaveState};

use crate::objectives::progress::StageProgress;
use crate::store::Packer;

fn resolve_stage_spline(name: &str, pos: [f32; 3]) -> Option<(f32, f32)> {
    let sp = match name {
        "bitdw" => obrrt_objectives::extra::slides::bowser_path(17)?,
        "bitfs" => obrrt_objectives::extra::slides::bowser_path(19)?,
        "bits" => obrrt_objectives::extra::slides::bits(),
        "pss" => obrrt_objectives::extra::slides::pss(),
        "ccm" => obrrt_objectives::extra::slides::ccm(),
        "mips_north" => obrrt_objectives::extra::slides::mips_north(),
        "mips_clip" => obrrt_objectives::extra::slides::mips_clip(),
        "ddd_sub" => obrrt_objectives::extra::slides::ddd_sub(),
        _ => return None,
    };
    let pr = sp.progress(pos);
    Some((pr.off, (sp.total() - pr.remaining).max(0.0)))
}

/// When a cell's best is replaced by a faster path, its evidence is scaled by
/// this and its prior re-derived from the new source: the posterior widens
/// towards the prior, so the improved cell is re-expanded soon and the speedup
/// cascades to the cells after it.
const RESET: f32 = 0.25;

/// Minimum health wedges required for the healthy Pareto tier (`>= 6`, not in `ACT_LAVA_BOOST`).
pub const HEALTHY_MIN_WEDGES: u8 = 6;

/// Maximum non-dominated `(coins, frames)` cells retained per base bucket in a
/// `key_coin_pareto: true` 100-coin Stage (always keeping `min_frames` and `max_coins`).
pub const COIN_PARETO_MAX: usize = 6;

/// Whether a state belongs to the damaged Pareto tier: non-busy, and either in
/// `ACT_LAVA_BOOST` or below [`HEALTHY_MIN_WEDGES`] (ignoring `wedges == 0`,
/// which occurs on title/file-select screens before health initializes).
#[inline]
pub fn is_damaged_tier(busy: bool, wedges: u8, lava_boost: bool) -> bool {
    !busy && (lava_boost || (wedges > 0 && wedges < HEALTHY_MIN_WEDGES))
}

/// A key entry: (objective id, field, value).
pub type Entry = (u16, u8, i32);

pub struct Cell {
    pub key: Box<[Entry]>,
    /// The node whose end is this cell's state.
    pub node: u32,
    /// Frames from power-on to that state.
    pub frames: u32,
    pub visits: f32,
    pub succ: f32,
    pub a0: f32,
    pub b0: f32,
    /// Its sampling group (an objective id; 0 is the root).
    pub group: u16,
    /// A door animation, dialog or menu: expanded with inputs that press through it.
    pub busy: bool,
    /// Mario's position in the state (for the viewer's spatial index).
    pub pos: [i16; 3],
    /// Milestone lane index inside `groups[group].lanes` (3-level selection).
    pub lane: u32,
    /// Mario's health wedges (`0..=8`) at this cell's state.
    pub wedges: u8,
    /// Whether Mario is mid-`ACT_LAVA_BOOST` (`0x0102_08B7`) at this state.
    pub lava_boost: bool,
    /// Whether this cell occupies the damaged Pareto tier for its key.
    pub damaged: bool,
    /// True once a healthy cell with the same `key` arrives at `<= frames`,
    /// strictly Pareto-dominating this damaged cell (skipped in selection).
    pub dominated: bool,
    /// Coin count (exact for `key_coin_pareto`, or `Stage.coins` bucket when present, else 0).
    pub coins: i16,
    /// Interned index into `Archive::star_sets` (exact 120-star bitmask `[u8; 26]`).
    pub star_set: u32,
    /// Cap switch unlock bits (`save_flags & 0x0E`: Wing/Metal/Vanish).
    pub caps: u8,
    /// `gTTCSpeedSetting` (`0=SLOW, 1=FAST, 2=RANDOM, 3=STOPPED`) for TTC anchor matching.
    pub ttc_speed: u8,
    /// Current course act number (`St::act`) for cross-ROM human-guide phase matching.
    pub act: u8,
    /// `gRandomSeed16` at this cell's state (for soft `RngLens` stitch matching).
    pub rng_seed: u16,
    /// Exact `gGlobalTimer & 63` (`0..=63`) phase at this cell's state (preserves mod 2/4/8/16/32/64).
    pub gt_mod64: u8,
    pub fight_phase: Option<crate::speed::FightPhase>,
    /// Lexicographic frontier progress ([`pack_stage_prog`]) at insertion.
    pub stage_prog: i64,
    /// A `busy` state already pressed through. Cleared when a faster state replaces
    /// the cell, so a faster star dance gets its own press-through.
    pub pressed: bool,
    /// Tombstone of [`Archive::thin_coin_pareto`]: also `dominated` (never selected),
    /// but its `(coins, frames)` still bounds admission, so a slower state can't
    /// come back as an "improvement" of a point that was only thinned for width.
    pub thinned: bool,
    /// Directive snaps that ran from this cell on behalf of another selected cell.
    /// Spreads snaps over neighbours without touching this cell's own posterior.
    pub snaps: f32,
}

/// Packs frontier progress so `(keys, stars, ddd, stage_bonus)` compare
/// lexicographically: no `stage_bonus` can outrank a star, nor any star count a key.
/// Bits: keys from 40, stars 24..40, ddd 20..24, bonus 0..20 (clamped).
pub(crate) fn pack_stage_prog(keys: i32, stars: i32, ddd: i32, stage_bonus: i32) -> i64 {
    (i64::from(keys.clamp(0, 0xFFFF)) << 40)
        | (i64::from(stars.clamp(0, 0xFFFF)) << 24)
        | (i64::from(ddd.clamp(0, 0xF)) << 20)
        | i64::from(stage_bonus.clamp(0, 0xF_FFFF))
}

/// `Lane::prog` of a lane that has only held `busy` cells: below any real progress.
const BUSY_PROG: i64 = i64::MIN / 2;

/// Prior success rate of a lane with too few visits to have one of its own.
const LANE_RATE_UNKNOWN: f32 = 0.25;

/// Most `busy` cells queued for press-through at once.
const PENDING_BUSY_MAX: usize = 256;

impl Cell {
    /// Posterior mean of P(an expansion adds or improves another cell).
    pub fn p(&self) -> f32 {
        (self.a0 + self.succ) / (self.a0 + self.b0 + self.visits)
    }

    pub(crate) fn sample(&self, rng: &mut impl Rng) -> f32 {
        let a = self.a0 + self.succ;
        let b = self.b0 + self.visits - self.succ;
        Beta::new(a.max(1e-3), b.max(1e-3)).unwrap().sample(rng)
    }
}

/// A discrete milestone lane inside a Stage group (e.g. `PostPound.extra=2`,
/// `RedCoins=5`, `Bowser.held=1`, `Mips.held=1`, `Door50.side=1`), grouping
/// spatial buckets that share the same non-spatial Lens signature so rare
/// multi-step progress states never get drowned out by thousands of walking cells.
pub struct Lane {
    pub prog: i64,
    pub sub_prog: i32,
    pub cells: Vec<u32>,
    pub visits: f32,
    pub succ: f32,
}

impl Lane {
    fn new(prog: i64, sub_prog: i32) -> Lane {
        Lane { prog, sub_prog, cells: Vec::new(), visits: 0.0, succ: 0.0 }
    }

    pub(crate) fn sample(&self, rng: &mut impl Rng) -> f32 {
        let base = Beta::new(1.0 + self.succ, (1.0 + self.visits - self.succ).max(1e-3)).unwrap().sample(rng);
        // Inverse-size rarity bonus so newly discovered milestone states (few cells)
        // immediately receive focused expansions! It decays with visits, so a dead
        // singleton lane (softlock, held object stuck in a wall) loses it.
        let rarity = 0.25 / (1.0 + (self.cells.len() as f32).ln().max(0.0)) / (1.0 + self.visits / 16.0);
        base + rarity
    }
}

/// A sampling group: the cells of one stage of the route. Cells compete only
/// within their group; groups compete by how often expanding from them reaches
/// new ground (a new cell in the group, or in a later one).
pub struct Group {
    pub cells: Vec<u32>,
    pub lanes: Vec<Lane>,
    lane_map: HashMap<u64, u32>,
    pub visits: f32,
    pub succ: f32,
    pub best_frames: u32,
    pub max_prog: i64,
}

impl Group {
    fn new() -> Group {
        Group {
            cells: Vec::new(),
            lanes: Vec::new(),
            lane_map: HashMap::new(),
            visits: 0.0,
            succ: 0.0,
            best_frames: u32::MAX,
            max_prog: i64::MIN,
        }
    }

    /// Thompson draw of its progress rate, from a uniform Beta(1, 1) prior.
    fn sample(&self, rng: &mut impl Rng) -> f32 {
        Beta::new(1.0 + self.succ, (1.0 + self.visits - self.succ).max(1e-3)).unwrap().sample(rng)
    }
}

/// One record of tree.bin: the inputs after the parent's (in the arena at
/// `start..start + len`). `base` is the nearest ancestor-or-self holding a
/// save and `replay` the frames from it; `users` counts the nodes rebuilt from
/// this one's save. `zone` is level * 256 + area at its end; `entry` the node
/// where the path entered that zone; `frames` the absolute Frame-0 time at its end.
pub struct Node {
    pub parent: i32,
    start: u64,
    len: u32,
    pub base: u32,
    pub replay: u32,
    pub users: u32,
    pub zone: u32,
    pub entry: u32,
    pub frames: u32,
    pub coin_sig: u16,
    pub area_mask: u8,
    pub coins_at_end: i16,
    rng_seed: u16,
}

/// A state worth keeping, `t + 1` frames into a rollout; `entered` if the zone
/// changed since the previous one (or the rollout's start).
#[derive(Default)]
pub struct Found {
    pub key: Vec<Entry>,
    pub t: usize,
    /// Present when this state is to be a checkpoint.
    pub save: Option<Box<[u8]>>,
    pub group: u16,
    pub busy: bool,
    pub zone: u32,
    pub entered: bool,
    /// Mario's position there.
    pub pos: [i16; 3],
    /// Mario's health wedges (`0..=8`) there.
    pub wedges: u8,
    /// Whether Mario is mid-`ACT_LAVA_BOOST` (`0x0102_08B7`) there.
    pub lava_boost: bool,
    pub coin_sig: u16,
    pub area_mask: u8,
    pub coins: i16,
    /// Exact 120-star bitmask (`St::collected()`).
    pub star_bits: [u8; 26],
    /// Cap switch unlock bits (`save_flags & 0x0E`).
    pub caps: u8,
    /// `gTTCSpeedSetting` (`0=SLOW, 1=FAST, 2=RANDOM, 3=STOPPED`).
    pub ttc_speed: u8,
    /// Current course act number (`St::act`).
    pub act: u8,
    /// `gRandomSeed16` at this state.
    pub rng_seed: u16,
    /// Exact `gGlobalTimer & 63` (`0..=63`) phase at this state.
    pub gt_mod64: u8,
    pub fight_phase: Option<crate::speed::FightPhase>,
    /// v98: riding a shell with `>= 8` live `bhvMovingYellowCoin` and `coins < 100`
    /// (see [`riding_harvest`]): new cells get a boosted Thompson prior.
    pub riding_harvest: bool,
}

/// v98: minimum live `bhvMovingYellowCoin` objects for the riding-harvest boost.
pub const RIDING_HARVEST_MIN_COINS: usize = 8;
/// v98: prior-mean multiplier for riding-harvest cells (capped at 0.95).
pub const RIDING_HARVEST_BOOST: f32 = 1.75;

/// v99: radius in which at least one live yellow coin must be for a riding
/// cell to count as a harvest (same radius as the `ShellRide` `near_coins` tier).
pub const RIDING_HARVEST_NEAR_RADIUS: f32 = 600.0;
/// v99: chance that an UNGUIDED selection is drawn from the riding-harvest pool
/// (when it is non-empty) instead of the frontier.
pub const RIDING_POOL_P: f64 = 0.15;

/// v98: whether `st` is a shell-riding meadow-harvest state: Mario rides a shell
/// (`ACT_FLAG_RIDING_SHELL`), `coins < 100`, and `>= 8` live `bhvMovingYellowCoin`
/// objects are loaded. In the v97 SL 100c run riding cells got only 0.47% of
/// expansions; these cells now start with a [`RIDING_HARVEST_BOOST`]x prior mean.
///
/// v99: also requires `near_coins >= 1`: a live `bhvYellowCoin` /
/// `bhvMovingYellowCoin` within [`RIDING_HARVEST_NEAR_RADIUS`] of Mario. v98
/// boosted every ride while the meadow cloud was loaded ANYWHERE, so 63% of the
/// boosted riding cells rode away from coins (`near_coins == 0`).
pub fn riding_harvest(st: &obrrt_core::St) -> bool {
    if st.coins >= 100 || st.action & obrrt_core::layout::ACT_FLAG_RIDING_SHELL == 0 {
        return false;
    }
    let Some(objs) = st.objects.as_deref() else { return false };
    let Some(myc) = obrrt_core::bhv_addr("bhvMovingYellowCoin") else { return false };
    let yc = obrrt_core::bhv_addr("bhvYellowCoin");
    let r2 = RIDING_HARVEST_NEAR_RADIUS * RIDING_HARVEST_NEAR_RADIUS;
    let near = |o: &&obrrt_core::Obj| {
        let d = [o.pos[0] - st.pos[0], o.pos[1] - st.pos[1], o.pos[2] - st.pos[2]];
        d[0] * d[0] + d[1] * d[1] + d[2] * d[2] <= r2
    };
    objs.iter().filter(|o| o.bhv == myc).count() >= RIDING_HARVEST_MIN_COINS
        && objs.iter().filter(|o| o.bhv == myc || Some(o.bhv) == yc).any(|o| near(&o))
}

/// v98: Beta prior `(a0, b0)` from parent estimate `m`, boosting riding-harvest cells.
pub fn cell_prior(m: f32, riding_harvest: bool) -> (f32, f32) {
    let m = if riding_harvest { (m * RIDING_HARVEST_BOOST).min(0.95).max(m) } else { m };
    (2.0 * m, 2.0 * (1.0 - m))
}

/// Inputs played from cell `src`, whose state was node `node` at `frames`;
/// `p` is the cell's estimate when it was picked.
pub struct Rollout {
    pub src: usize,
    pub node: usize,
    pub frames: u32,
    pub p: f32,
    pub inputs: Vec<GamePad>,
    pub found: Vec<Found>,
}

/// Indexed by atlas objective ID. Only opt-in stages change sideways credit.
#[derive(Clone, Copy, PartialEq, Eq)]
enum LaneRole {
    Ordinary,
    RareStage,
    SpeedTier,
    SquishSite,
    DryExit,
}

/// What merging a rollout did.
#[derive(Default, Clone, Copy)]
pub struct Merged {
    /// Cells added or improved, other than the source.
    pub changed: usize,
    /// Cells added (not just improved), anywhere.
    pub added: usize,
    /// Cells whose best was replaced by a faster state.
    pub improved: usize,
    /// Stage advance or same-stage progress (any new cell in legacy stages).
    pub advanced: bool,
}

impl Merged {
    pub fn add(&mut self, o: &Merged) {
        self.changed += o.changed;
        self.added += o.added;
        self.improved += o.improved;
        self.advanced |= o.advanced;
    }
}

enum Slot {
    One(u32),
    Many(Vec<u32>),
}

/// A checkpoint's packed save stored inside [`Archive::save_arena`], with how
/// recently and often it was restored from (for budgeted eviction: [`Archive::evict_to`]).
struct SaveEntry {
    off: u64,
    len: u32,
    /// Restores that started from this save (1 at creation).
    hits: AtomicU32,
    /// Last restore (or creation), in deciseconds since the archive was made.
    last: AtomicU32,
}

/// Bounded Tier-0 priority-state cache: keeps up to `cap` exact post-replay
/// `Arc<SaveState>` snapshots for hot nodes restored repeatedly (`hits >= 2`),
/// so hot frontier / closest-bucket-snap / shared-parent restores take ~170 µs
/// with 0 LZ4 decode, 0 page XOR, and 0 ancestor replay frames.
pub(crate) struct PriorityCache {
    cap: usize,
    /// `(node, state, last_ds)` — tiny (`<= 16`), so linear scan under read lock
    /// is ~20 ns and uncontended across worker threads.
    entries: RwLock<Vec<(u32, Arc<SaveState>, u32)>>,
    pub(crate) seen: Mutex<HashMap<u32, u16>>,
    hits: AtomicU64,
    misses: AtomicU64,
}

impl PriorityCache {
    fn new(cap: usize) -> Self {
        Self {
            cap,
            entries: RwLock::new(Vec::with_capacity(cap)),
            seen: Mutex::new(HashMap::new()),
            hits: AtomicU64::new(0),
            misses: AtomicU64::new(0),
        }
    }

    fn get(&self, node: u32) -> Option<Arc<SaveState>> {
        if self.cap == 0 {
            return None;
        }
        let g = self.entries.read().unwrap();
        if let Some((_, s, _)) = g.iter().find(|(n, _, _)| *n == node) {
            self.hits.fetch_add(1, Ordering::Relaxed);
            return Some(s.clone());
        }
        self.misses.fetch_add(1, Ordering::Relaxed);
        None
    }

    /// Promotes `node` into the hot cache on its 2nd+ restore.
    fn maybe_promote(&self, node: u32, now_ds: u32, make_state: impl FnOnce() -> SaveState) {
        if self.cap == 0 {
            return;
        }
        let count = {
            let Ok(mut s) = self.seen.try_lock() else { return };
            if s.len() >= 65_536 {
                s.clear();
            }
            let c = s.entry(node).or_insert(0);
            *c = c.saturating_add(1);
            *c
        };
        if count < 2 {
            return;
        }
        // Snapshot outside the write lock so other workers keep reading freely.
        let state = Arc::new(make_state());
        let Ok(mut g) = self.entries.try_write() else { return };
        if let Some(slot) = g.iter_mut().find(|(n, _, _)| *n == node) {
            slot.2 = now_ds;
            return;
        }
        if g.len() < self.cap {
            g.push((node, state, now_ds));
        } else if let Some((oldest_i, _)) = g.iter().enumerate().min_by_key(|(_, e)| e.2) {
            g[oldest_i] = (node, state, now_ds);
        }
    }

    fn len_and_bytes(&self) -> (usize, usize) {
        let g = self.entries.read().unwrap();
        (g.len(), g.iter().map(|(_, s, _)| s.as_bytes().len()).sum())
    }
}

/// Seconds for an unused save's heat to halve, and the age under which a
/// new save is never evicted (it has had no chance to be used yet).
const SAVE_HALF_LIFE_S: f64 = 120.0;
const SAVE_GRACE_DS: u32 = 300;
/// Default `--save-budget-mb` (2048 MB = 2 GB): transparent for small/medium
/// runs while preventing OOM on 500k-cell 120★ explores. Set `0` for unbounded.
pub const DEFAULT_SAVE_BUDGET_MB: usize = 2048;
/// Tier-0 priority-state exact-node cache size (formerly `OSS_HOT_STATES`; off).
const HOT_STATES: usize = 0;
/// With a budget, a restore that replays more than this re-saves the node it
/// rebuilt (formerly `OSS_REMAT_FRAMES`).
const REMAT_FRAMES: u32 = 512;

fn key_hash(key: &[Entry]) -> u64 {
    let mut h = std::collections::hash_map::DefaultHasher::new();
    key.hash(&mut h);
    h.finish()
}

/// v125: Read-only base checkpoint inside a [`RestoreRecipe`].
/// Hot nodes reuse a zero-copy `Arc<SaveState>` from `PriorityCache` (0 bytes
/// copied, 0 LZ4 decode, 0 replay); cold nodes carry their compact LZ4 delta
/// + ancestor inputs to replay on the worker thread.
pub enum RestoreBase {
    Hot(Arc<SaveState>),
    Packed {
        base_save: Box<[u8]>,
        replay_inputs: Vec<GamePad>,
    },
}

/// v124/v125: Self-contained restore recipe extracted in pure RAM (~1-2 us, zero
/// WASM and zero 8.3 MB `SaveState` clone) so worker threads decode LZ4 saves
/// and replay ancestor inputs completely in parallel on their own cores.
pub struct RestoreRecipe {
    pub node: usize,
    pub zone: u32,
    pub base: RestoreBase,
}

impl RestoreRecipe {
    /// Restores `game` to the exact end state of `self.node` on a worker thread.
    pub fn apply(&self, packer: &Packer, game: &mut SM64Game) -> Result<u32> {
        match &self.base {
            RestoreBase::Hot(sv) => {
                game.load_state(sv)?;
                Ok(0)
            }
            RestoreBase::Packed { base_save, replay_inputs } => {
                packer.restore_into(game, base_save)?;
                for &pad in replay_inputs {
                    game.step_game(pad)?;
                }
                Ok(replay_inputs.len() as u32)
            }
        }
    }

    /// Worker-side restore that also feeds hot-node packed re-materialization
    /// (`remat`) so frequently restored frontier nodes drop to 0 replay frames.
    pub fn apply_with_remat(
        &self,
        buckets: &StripedBuckets,
        game: &mut SM64Game,
    ) -> Result<u32> {
        let replayed = self.apply(&buckets.packer, game)?;
        if self.node != 0 && replayed >= 48 {
            let count = if let Ok(mut s) = buckets.hot.seen.try_lock() {
                if s.len() >= 65_536 {
                    s.clear();
                }
                let entry = s.entry(self.node as u32).or_insert(0);
                *entry = entry.saturating_add(1);
                *entry
            } else {
                0
            };
            let promote = (buckets.save_budget > 0 && replayed > buckets.remat_frames)
                || count == 2;
            if promote
                && let Ok(mut q) = buckets.remat.try_lock()
                && q.len() < 64
            {
                q.push((self.node as u32, buckets.packer.pack_game(game, self.zone)));
            }
        }
        Ok(replayed)
    }
}

/// Number of independent per-bucket stripe locks in [`StripedBuckets`].
/// Power of two so `hash & (BUCKET_STRIPES - 1)` is a single bitwise AND;
/// at 192 threads, collision probability is `< 0.1%` on ~25 ns locks.
pub const BUCKET_STRIPES: usize = 4096;

#[derive(Clone)]
struct BucketEntry {
    key: Box<[Entry]>,
    frames: u32,
    coins: i16,
    damaged: bool,
    dominated: bool,
}

/// v124: Per-bucket striped concurrent index shared (`Arc<StripedBuckets>`)
/// with all worker threads during `run_async_once`.
///
/// Workers lock **only** the single stripe owning `key_hash_bucket(key)` (~25 ns)
/// to check `wanted_tier` and pack checkpoint saves in parallel — zero global
/// `Archive` lock, zero `unsafe`.
pub struct StripedBuckets {
    stripes: Vec<Mutex<HashMap<u64, Vec<BucketEntry>>>>,
    pub packer: Arc<Packer>,
    pub(crate) hot: Arc<PriorityCache>,
    pub(crate) remat: Arc<Mutex<Vec<(u32, Box<[u8]>)>>>,
    pub(crate) save_budget: usize,
    pub(crate) remat_frames: u32,
    pub corridor: Option<Arc<crate::speed::Corridor>>,
    stage_ids: Vec<bool>,
    stage_max_frames: Vec<Option<u32>>,
    stage_max_zone_frames: Vec<Option<u32>>,
    enforce_stage_barriers: AtomicBool,
    pub trial_goal: Option<crate::config::TrialGoal>,
    pub trial_from: u32,
    trial_cap: AtomicU32,
    next_terminal_tag: AtomicU32,
}

impl StripedBuckets {
    #[inline]
    fn is_coin_pareto_entry(&self, e: Entry) -> bool {
        e.1 == 9 && self.stage_ids.get(e.0 as usize).copied().unwrap_or(false)
    }

    #[inline]
    fn coin_pareto_val(&self, key: &[Entry]) -> Option<i16> {
        key.iter()
            .find(|&&e| self.is_coin_pareto_entry(e))
            .map(|e| e.2.clamp(0, i16::MAX as i32) as i16)
    }

    fn base_key_eq(&self, a: &[Entry], b: &[Entry]) -> bool {
        let mut ia = a.iter().copied().filter(|&e| !self.is_coin_pareto_entry(e));
        let mut ib = b.iter().copied().filter(|&e| !self.is_coin_pareto_entry(e));
        loop {
            match (ia.next(), ib.next()) {
                (Some(x), Some(y)) if x == y => {}
                (None, None) => return true,
                _ => return false,
            }
        }
    }

    fn key_hash_bucket(&self, key: &[Entry]) -> u64 {
        if self.coin_pareto_val(key).is_none() {
            return key_hash(key);
        }
        let mut h = std::collections::hash_map::DefaultHasher::new();
        let count = key.iter().filter(|&&e| !self.is_coin_pareto_entry(e)).count();
        count.hash(&mut h);
        for &e in key {
            if !self.is_coin_pareto_entry(e) {
                e.hash(&mut h);
            }
        }
        h.finish()
    }

    #[inline]
    pub fn enforce_stage_barriers(&self) -> bool {
        self.enforce_stage_barriers.load(Ordering::Relaxed)
    }

    #[inline]
    pub fn trial_cap(&self) -> u32 {
        self.trial_cap.load(Ordering::Relaxed)
    }

    #[inline]
    pub fn sync_trial_cap(&self, cap: u32) {
        self.trial_cap.store(cap, Ordering::Relaxed);
    }

    #[inline]
    pub fn next_terminal_tag(&self) -> i32 {
        self.next_terminal_tag.fetch_add(1, Ordering::Relaxed) as i32
    }

    #[inline]
    pub fn admits(&self, st: &obrrt_core::St) -> bool {
        self.corridor.as_ref().is_none_or(|c| c.admits(st))
    }

    #[inline]
    pub fn admits_time(&self, group: u16, frames: u32, entry_frames: u32) -> bool {
        if !self.enforce_stage_barriers() {
            return true;
        }
        if let Some(cap) = self.stage_max_frames.get(group as usize).copied().flatten()
            && frames > cap
        {
            return false;
        }
        if let Some(zcap) = self.stage_max_zone_frames.get(group as usize).copied().flatten()
            && frames.saturating_sub(entry_frames) > zcap
        {
            return false;
        }
        true
    }

    pub fn tag_trial_req_key(&self, key: &mut Vec<Entry>, star_bits: &[u8; 26]) {
        use objective_scattershot::objectives::progress::ROOT_TRIAL_REQ_STARS;
        if let Some(req_stars) = self.trial_goal.and_then(|tg| tg.required_star_bits())
            && crate::config::req_stars_satisfied(&req_stars, star_bits)
            && key.first().is_some_and(|e| e.0 == 0)
            && !key.iter().any(|e| e.0 == 0 && e.1 == ROOT_TRIAL_REQ_STARS)
        {
            key.push((0, ROOT_TRIAL_REQ_STARS, 1));
        }
    }

    /// Per-bucket striped lock check equivalent to [`Archive::wanted_tier`].
    /// Acquires ONLY 1 of 4,096 stripe locks.
    pub fn wanted_tier(&self, key: &[Entry], frames: u32, damaged: bool) -> bool {
        let h = self.key_hash_bucket(key);
        let stripe = self.stripes[(h as usize) & (BUCKET_STRIPES - 1)].lock().unwrap();
        let Some(entries) = stripe.get(&h) else {
            return true;
        };
        if let Some(coins) = self.coin_pareto_val(key) {
            if !damaged {
                return !entries.iter().any(|e| {
                    !e.damaged
                        && !e.dominated
                        && e.coins >= coins
                        && e.frames <= frames
                        && self.base_key_eq(&e.key, key)
                });
            }
            if entries.iter().any(|e| {
                !e.damaged
                    && !e.dominated
                    && e.coins >= coins
                    && e.frames <= frames
                    && self.base_key_eq(&e.key, key)
            }) {
                return false;
            }
            return !entries.iter().any(|e| {
                e.damaged
                    && !e.dominated
                    && e.coins >= coins
                    && e.frames <= frames
                    && self.base_key_eq(&e.key, key)
            });
        }
        let mut h_frames = u32::MAX;
        let mut d_frames = u32::MAX;
        for e in entries {
            if *e.key == *key {
                if e.damaged {
                    if !e.dominated {
                        d_frames = d_frames.min(e.frames);
                    }
                } else {
                    h_frames = h_frames.min(e.frames);
                }
            }
        }
        if !damaged {
            frames < h_frames
        } else {
            if h_frames <= frames {
                return false;
            }
            frames < d_frames
        }
    }

    /// Updates ONLY the single stripe owning `key` when a cell is added or improved.
    pub fn record_cell(&self, key: &[Entry], frames: u32, coins: i16, damaged: bool) {
        let h = self.key_hash_bucket(key);
        let mut stripe = self.stripes[(h as usize) & (BUCKET_STRIPES - 1)].lock().unwrap();
        let entries = stripe.entry(h).or_default();
        if let Some(cval) = self.coin_pareto_val(key) {
            let mut updated = false;
            for e in entries.iter_mut() {
                if !self.base_key_eq(&e.key, key) {
                    continue;
                }
                if !damaged && e.damaged && e.coins <= cval && e.frames >= frames {
                    e.dominated = true;
                } else if e.damaged == damaged && e.coins <= cval && e.frames >= frames {
                    if e.coins == cval {
                        e.frames = e.frames.min(frames);
                        e.dominated = false;
                        updated = true;
                    } else {
                        e.dominated = true;
                    }
                }
            }
            if !updated {
                entries.push(BucketEntry {
                    key: key.to_vec().into_boxed_slice(),
                    frames,
                    coins: cval,
                    damaged,
                    dominated: false,
                });
            }
            entries.retain(|e| !e.dominated);
            return;
        }
        let mut updated = false;
        for e in entries.iter_mut() {
            if *e.key != *key {
                continue;
            }
            if !damaged && e.damaged && e.frames >= frames {
                e.dominated = true;
            }
            if e.damaged == damaged {
                if frames < e.frames {
                    e.frames = frames;
                    e.coins = coins;
                    e.dominated = false;
                }
                updated = true;
            }
        }
        if !updated {
            entries.push(BucketEntry {
                key: key.to_vec().into_boxed_slice(),
                frames,
                coins,
                damaged,
                dominated: false,
            });
        }
        entries.retain(|e| !e.dominated);
    }
}

pub struct Archive {
    pub cells: Vec<Cell>,
    cold_dir: Option<PathBuf>,
    backups: Option<File>,
    backup_sources: Vec<Arc<RunTree>>,
    cold_error: Option<anyhow::Error>,
    pub(crate) ports: Option<Ports>,
    index: HashMap<u64, Slot>,
    pub nodes: Vec<Node>,
    inputs: Vec<GamePad>,
    saves: HashMap<u32, SaveEntry>,
    /// Contiguous packed-save arena (compacted in priority order on eviction so
    /// hot saves pack densely at offset 0 with ~0 heap fragmentation).
    save_arena: Vec<u8>,
    save_bytes: usize,
    /// Tier-0 priority-state exact-node cache ([`HOT_STATES`], off).
    hot: Arc<PriorityCache>,
    /// `--save-budget-mb`: bytes of saves (references included) kept at
    /// most, by evicting the least useful checkpoints (default 2048 MB; `0` =
    /// unbounded, never evict). Evicted nodes are rebuilt from a further ancestor.
    pub save_budget: usize,
    /// [`REMAT_FRAMES`]: with a budget, a restore that replays more than this
    /// re-saves the node it rebuilt (hot cells regain a near save).
    pub remat_frames: u32,
    /// Saves younger than this (deciseconds) are never evicted.
    pub save_grace_ds: u32,
    /// Never evict the bases of the frontier (see [`Archive::evict_to`]).
    pub pin_frontier: bool,
    remat: Arc<Mutex<Vec<(u32, Box<[u8]>)>>>,
    born: Instant,
    /// Saves evicted / re-materialized, restores, and frames they replayed.
    pub evicted: u64,
    pub rematerialized: u64,
    restores: AtomicU64,
    restore_frames: AtomicU64,
    /// Nodes replaced during the current batch: their saves are freed once the
    /// batch is merged, if nothing is rebuilt from them.
    pending_free: Vec<u32>,
    /// Cells whose best was replaced by a faster path, in all.
    pub replaced: u64,
    /// Drop rollouts whose source cell was replaced earlier in the same batch.
    pub drop_stale: bool,
    /// Rollouts dropped that way.
    pub stale: u64,
    /// Sampling groups by objective id, and the route order of each.
    pub groups: Vec<Group>,
    rank: Vec<u16>,
    /// Per-Lens bitmask of discrete milestone fields (non-spatial/non-distance)
    /// used to partition each Stage into Milestone Lanes for 3-level selection.
    milestone_masks: Vec<u32>,
    lane_roles: Vec<LaneRole>,
    /// Per-Lens flag: true iff this Lens is a `StarCollect` lens (so states
    /// standing right next to an uncollected spawned star get a dedicated
    /// high-priority Near-Star Milestone Lane).
    star_collect_ids: Vec<bool>,
    /// Per-Lens flag: true iff this Lens is a `Boss` lens (so lower boss HP
    /// and spawned Bowser Keys / Grand Star strictly outrank tail-holding).
    boss_ids: Vec<bool>,
    /// Per-Lens flag: true iff this Lens is a `PurpleSwitchPress` lens (so
    /// pressed temporary-staircase switches get a high-priority Milestone Lane).
    switch_ids: Vec<bool>,
    /// Per-Lens flag: true iff this Lens is a `Stage` lens (so per-Stage
    /// star-gated `red_coins` field 4 contributes to `rc_bonus`).
    stage_ids: Vec<bool>,
    /// Per-Lens flag: true iff this Lens is a `Lens` node (field 4 = `payoff`).
    lens_ids: Vec<bool>,
    /// Per-Lens flag: true iff this Lens is a `Busy` lens (field 0 = `7` is `ACT_IN_CANNON`,
    /// which gets its own high-priority Milestone Lane so cannon entries immediately trigger `Cannon::Fire`).
    busy_ids: Vec<bool>,
    /// Per-Lens optional field index for `held` / `carrying` (local holding).
    held_fields: Vec<Option<u8>>,
    /// Per-Lens optional `max_count` for `ObjectCount` lenses (field 0 = remaining count -> `(max_count - count) * 10`).
    object_count_max: Vec<Option<i32>>,
    /// Per-Lens optional `max_hp` for field-0 HP boss lenses (`EyerokPunchEye`, `WigglerStomp`, `WhompKingPound`, `BigBooHit`).
    hp_boss_max: Vec<Option<i32>>,
    /// Per-Stage optional explicit frontier progression bonus from the Atlas.
    stage_bonuses: Vec<Option<i32>>,
    /// Per-Stage optional declarative intra-stage progress & Milestone Lane partitioning.
    stage_progresses: Vec<Option<StageProgress>>,
    /// Per-Stage optional cumulative Frame-0 time barrier (`frames > max_frames` pruned).
    stage_max_frames: Vec<Option<u32>>,
    /// Per-Stage optional per-zone duration barrier (`frames - entry_frames > max_zone_frames` pruned).
    stage_max_zone_frames: Vec<Option<u32>>,
    /// Whether per-Stage time barriers (`stage_max_frames` / `stage_max_zone_frames`)
    /// are enforced (default `true`; temporarily disabled while explicitly seeding
    /// a user-provided `.m64` / `--pipe` route so seeding a slower baseline is never blocked).
    pub enforce_stage_barriers: bool,
    /// Sample a group first, then a cell in it (else all cells at once).
    pub grouped: bool,
    /// Fewest frames of a cell with an entry from each objective id.
    best: Vec<u32>,
    /// Zone entry nodes, by zone (for input sharing).
    entries: HashMap<u32, Vec<u32>>,
    packer: Arc<Packer>,
    /// Speed mode (`--corridor`): states outside it aren't kept.
    pub corridor: Option<Arc<crate::speed::Corridor>>,
    /// v124: optional live per-bucket striped concurrent index shared with async
    /// workers during `run_async_once` (4,096 independent stripe locks — workers
    /// check `wanted_tier` & pack saves in parallel with zero global Archive lock).
    striped: Option<Arc<StripedBuckets>>,
    /// Speed mode: each node's child nodes (for propagation; None = not kept).
    kids: Option<Vec<Vec<u32>>>,
    /// Speed mode: log replacements (cell, its old node) in `log`.
    pub track: bool,
    pub log: Vec<(u32, u32)>,
    /// Leading-progress `busy` cells (star dances, key dances, save menus,
    /// Bowser 3 ending) queued for immediate 1-shot `PressThrough`!
    /// Bounded ([`PENDING_BUSY_MAX`]): see [`Archive::queue_busy`].
    pending_busy: Vec<u32>,
    /// Busy cells a worker is pressing through now (virtual loss: `visits` only
    /// moves at merge time, so without this every idle worker picks the same one).
    in_flight_busy: std::collections::HashSet<u32>,
    /// v99: cells inserted with `Found::riding_harvest` (productive shell rides),
    /// sampled by [`Archive::select_riding_harvest`] so the unguided regime's
    /// `frontier_bias` cannot starve them (v98: 0.03% of unguided expansions).
    // Keep exact coins even when the Stage key stores only a bucket.
    riding_cells: std::collections::BTreeMap<u32, i16>,
    global_max_prog: i64,
    /// Optional Branch-and-Bound time-trial window & target (`--trial-from` / `--trial-goal`).
    pub trial_from: u32,
    pub trial_goal: Option<crate::config::TrialGoal>,
    pub trial_cap: u32,
    pub trial_best: Option<usize>,
    /// v126: O(1) incremental index of cells with `frames >= trial_from` so
    /// late-game `--load-m64` selectors never waste probes or O(N) scans over
    /// 25k–100k prefix cells.
    window_from: u32,
    window_cells: Vec<u32>,
    /// v130: Incremental dirty cell IDs pending sync to GPU Thompson Op 10 VRAM.
    dirty_gpu: Vec<u32>,
    gpu_synced_len: usize,
    /// Interned 120-star bitsets (`St::collected()`) referenced by `Cell::star_set`.
    star_sets: Vec<[u8; 26]>,
    star_set_map: HashMap<[u8; 26], u32>,
    /// Optional decoupled [`crate::segment::RoutePolicy`] hook governing port admission
    /// (`admits_port`) and monotonic frontier progress (`route_progress`), replacing
    /// hardcoded linear `min_stars`/`max_stars` gates and legacy 16★ `stage_bonus`.
    pub route_policy: Option<Arc<dyn crate::segment::RoutePolicy>>,
}

/// Result of a live subtree replay. A pruned edge also discards its descendants.
#[derive(Debug, Default, PartialEq, Eq)]
pub struct TransplantStats {
    pub added: usize,
    pub improved: usize,
    pub pruned: usize,
}

pub(crate) trait TransplantReplay {
    type Checkpoint;
    fn read(&self, frame: u32, objects: bool, version: obrrt_core::Version) -> obrrt_core::St;
    fn step(&mut self, pad: GamePad) -> Result<()>;
    fn checkpoint(&self, archive: &Archive, zone: u32) -> Self::Checkpoint;
    #[cfg(test)]
    fn restore_checkpoint(&mut self, archive: &Archive, saved: &Self::Checkpoint) -> Result<()>;
    fn pack(&self, archive: &Archive, zone: u32) -> Option<Box<[u8]>>;
}

impl TransplantReplay for SM64Game {
    type Checkpoint = Box<[u8]>;

    fn read(&self, frame: u32, objects: bool, version: obrrt_core::Version) -> obrrt_core::St {
        crate::speed::read_phase_state(self, frame, objects, version)
    }

    fn step(&mut self, pad: GamePad) -> Result<()> {
        self.step_game(pad)?;
        Ok(())
    }

    fn checkpoint(&self, archive: &Archive, zone: u32) -> Self::Checkpoint {
        archive.pack_game(self, zone)
    }

    #[cfg(test)]
    fn restore_checkpoint(&mut self, archive: &Archive, saved: &Self::Checkpoint) -> Result<()> {
        archive.load_packed(self, saved)
    }

    fn pack(&self, archive: &Archive, zone: u32) -> Option<Box<[u8]>> {
        Some(self.checkpoint(archive, zone))
    }
}

#[cfg(test)]
fn transplant_matches(
    old: &obrrt_core::St,
    new: &obrrt_core::St,
    old_root: &obrrt_core::St,
    new_root: &obrrt_core::St,
    version: obrrt_core::Version,
) -> bool {
    old.level == new.level
        && old.area == new.area
        && old.act == new.act
        && old.action == new.action
        && old.action_timer == new.action_timer
        && old.pos == new.pos
        && old.vel == new.vel
        && old.yaw == new.yaw
        && old.cam_yaw == new.cam_yaw
        && old.dialog == new.dialog
        && old.dialog_state == new.dialog_state
        && old.menu_mode == new.menu_mode
        && old.play_mode == new.play_mode
        && old.transition == new.transition
        && old.act_select == new.act_select
        && old.coins == new.coins
        && old.red_coins == new.red_coins
        && old.health == new.health
        && old.lives - old_root.lives == new.lives - new_root.lives
        && old.stars - old_root.stars == new.stars - new_root.stars
        && (old.save_flags ^ old_root.save_flags) == (new.save_flags ^ new_root.save_flags)
        && old.collected().into_iter().zip(old_root.collected())
            .zip(new.collected().into_iter().zip(new_root.collected()))
            .all(|((a, a_root), (b, b_root))| (a ^ a_root) == (b ^ b_root))
        && crate::speed::FightPhase::read(old, version) == crate::speed::FightPhase::read(new, version)
}

impl Archive {
    /// Node 0 and cell 0 are the power-on state, with no inputs. Saves are
    /// stored as their differences from `reference`.
    pub fn new(power_on: &SaveState, reference: &SaveState, key: Vec<Entry>, zone: u32) -> Archive {
        // The budget is set by `with_save_budget_mb` (`--save-budget-mb`).
        let save_budget = DEFAULT_SAVE_BUDGET_MB << 20;
        let hot_cap = HOT_STATES;
        let mut a = Archive {
            cells: Vec::new(),
            cold_dir: None,
            backups: None,
            backup_sources: Vec::new(),
            cold_error: None,
            ports: None,
            index: HashMap::new(),
            nodes: Vec::new(),
            inputs: Vec::new(),
            saves: HashMap::new(),
            save_arena: Vec::new(),
            save_bytes: 0,
            hot: Arc::new(PriorityCache::new(hot_cap)),
            save_budget,
            remat_frames: REMAT_FRAMES,
            save_grace_ds: SAVE_GRACE_DS,
            pin_frontier: true,
            remat: Arc::new(Mutex::new(Vec::new())),
            born: Instant::now(),
            evicted: 0,
            rematerialized: 0,
            restores: AtomicU64::new(0),
            restore_frames: AtomicU64::new(0),
            pending_free: Vec::new(),
            replaced: 0,
            drop_stale: true,
            stale: 0,
            groups: vec![Group::new()],
            rank: vec![0],
            milestone_masks: Vec::new(),
            lane_roles: Vec::new(),
            star_collect_ids: Vec::new(),
            boss_ids: Vec::new(),
            switch_ids: Vec::new(),
            stage_ids: Vec::new(),
            lens_ids: Vec::new(),
            busy_ids: Vec::new(),
            held_fields: Vec::new(),
            object_count_max: Vec::new(),
            hp_boss_max: Vec::new(),
            stage_bonuses: Vec::new(),
            stage_progresses: Vec::new(),
            stage_max_frames: Vec::new(),
            stage_max_zone_frames: Vec::new(),
            enforce_stage_barriers: true,
            grouped: true,
            best: Vec::new(),
            entries: HashMap::new(),
            packer: Arc::new(Packer::new(reference, zone)),
            corridor: None,
            striped: None,
            kids: None,
            track: false,
            log: Vec::new(),
            pending_busy: Vec::new(),
            in_flight_busy: Default::default(),
            riding_cells: Default::default(),
            global_max_prog: i64::MIN,
            trial_from: 0,
            trial_goal: None,
            trial_cap: u32::MAX,
            trial_best: None,
            window_from: 0,
            window_cells: Vec::new(),
            dirty_gpu: Vec::new(),
            gpu_synced_len: 0,
            star_sets: vec![[0u8; 26]],
            star_set_map: HashMap::from([([0u8; 26], 0u32)]),
            route_policy: None,
        };
        let save = a.packer.pack(power_on, zone);
        a.put_save(0, save);
        a.nodes.push(Node { parent: -1, start: 0, len: 0, base: 0, replay: 0, users: 0, zone, entry: 0, frames: 0, coin_sig: 0, area_mask: 0, coins_at_end: 0, rng_seed: 0 });
        a.entries.entry(zone).or_default().push(0);
        a.add_cell(key.into(), 0, 0, 1.0, 1.0, 0, false, [0; 3], 8, false, 0, 0, 0, 0, 0, 0, None);
        a
    }

    pub fn intern_star_bits(&mut self, bits: [u8; 26]) -> u32 {
        if let Some(&id) = self.star_set_map.get(&bits) {
            return id;
        }
        let id = self.star_sets.len() as u32;
        self.star_sets.push(bits);
        self.star_set_map.insert(bits, id);
        id
    }

    #[inline]
    pub fn cell_star_bits(&self, c: &Cell) -> [u8; 26] {
        self.star_sets.get(c.star_set as usize).copied().unwrap_or([0u8; 26])
    }

    /// Sets the sampling groups: `rank` is the route order by objective id (see
    /// `Tree::rank`; its length is the number of objectives), and `grouped`
    /// turns the two-level selection on. The power-on cell stays in group 0.
    pub fn with_groups(mut self, rank: Vec<u16>, grouped: bool) -> Archive {
        let n = rank.len().max(1);
        let first = std::mem::replace(&mut self.groups[0], Group::new());
        self.groups = (0..n).map(|_| Group::new()).collect();
        self.groups[0] = first;
        self.rank = if rank.is_empty() { vec![0] } else { rank };
        self.grouped = grouped;
        self.best = vec![u32::MAX; n];
        for i in 0..self.cells.len() {
            self.note_best(i);
        }
        self
    }

    #[allow(clippy::too_many_arguments)]
    pub fn with_milestone_masks(
        mut self,
        masks: Vec<u32>,
        star_collect_ids: Vec<bool>,
        boss_ids: Vec<bool>,
        switch_ids: Vec<bool>,
        stage_ids: Vec<bool>,
        lens_ids: Vec<bool>,
        held_fields: Vec<Option<u8>>,
        stage_bonuses: Vec<Option<i32>>,
    ) -> Archive {
        self.milestone_masks = masks;
        self.star_collect_ids = star_collect_ids;
        self.boss_ids = boss_ids;
        self.switch_ids = switch_ids;
        self.stage_ids = stage_ids;
        self.lens_ids = lens_ids;
        self.held_fields = held_fields;
        self.stage_bonuses = stage_bonuses;
        self
    }

    /// Sets per-Lens `Busy` flags so `ACT_IN_CANNON` (`Busy=7`) cells get their own
    /// Milestone Lane and immediately trigger `Cannon::Fire`.
    pub fn with_busy_ids(mut self, busy_ids: Vec<bool>) -> Archive {
        self.busy_ids = busy_ids;
        self
    }

    /// Sets opt-in per-Stage time barriers indexed by objective id
    /// (`Tree::group_max_frames` / `Tree::group_max_zone_frames`).
    pub fn with_stage_barriers(
        mut self,
        max_frames: Vec<Option<u32>>,
        max_zone_frames: Vec<Option<u32>>,
    ) -> Archive {
        self.stage_max_frames = max_frames;
        self.stage_max_zone_frames = max_zone_frames;
        self
    }

    /// Sets declarative per-Stage intra-stage progress & lane partitioning configs
    /// indexed by objective id (`Tree::stage_progresses`).
    pub fn with_stage_progresses(mut self, progresses: Vec<Option<StageProgress>>) -> Archive {
        self.stage_progresses = progresses;
        self
    }

    /// Sets countdown `sub_prog` bonuses for `ObjectCount` (remaining objects) and
    /// non-Bowser field-0 HP boss lenses (`EyerokPunchEye`, `WigglerStomp`, `WhompKingPound`, `BigBooHit`).
    pub fn with_countdown_bonuses(
        mut self,
        object_count_max: Vec<Option<i32>>,
        hp_boss_max: Vec<Option<i32>>,
    ) -> Archive {
        self.object_count_max = object_count_max;
        self.hp_boss_max = hp_boss_max;
        self
    }

    pub(crate) fn with_lane_roles(mut self, tree: &crate::objective::Tree) -> Self {
        self.lane_roles = tree.insts.iter().map(|inst| match inst.kind.as_str() {
            "Stage" if !inst.obj.rare_directives().is_empty() => LaneRole::RareStage,
            "BitFSBullySpeedTier" | "BljSpeedTier" => LaneRole::SpeedTier,
            "BitFSSquishSite" => LaneRole::SquishSite,
            "BitFSDryTiltExit" => LaneRole::DryExit,
            _ => LaneRole::Ordinary,
        }).collect();
        self
    }

    /// The save-state RAM cap in MB (`--save-budget-mb`; 0 = unbounded).
    pub fn with_save_budget_mb(mut self, mb: usize) -> Archive {
        self.save_budget = mb << 20;
        self
    }

    /// Creates a brand-new empty `Archive` inheriting this archive's exact
    /// Atlas metadata (groups, rank, milestone masks, stage barriers, trial config) —
    /// used by Full-Auto Speedup to refresh cleanly onto a newly improved route between
    /// epochs without reallocating emulator instances.
    pub fn fresh_like(&self, power_on: &SaveState, reference: &SaveState, key: Vec<Entry>, zone: u32) -> Archive {
        // Exhaustive on purpose (no `..`): a new `Archive` field must be put in one
        // of these two lists, or this doesn't compile.
        let Self {
            // Configuration, carried over.
            save_budget, rank, grouped, milestone_masks, star_collect_ids, boss_ids, switch_ids,
            stage_ids, lens_ids, held_fields, stage_bonuses, busy_ids, stage_max_frames,
            stage_max_zone_frames, stage_progresses, object_count_max, hp_boss_max, lane_roles,
            enforce_stage_barriers, trial_from, trial_goal, remat_frames, save_grace_ds,
            pin_frontier, drop_stale, route_policy,
            // Contents and run state, fresh (or set again by the caller).
            cells: _, cold_dir: _, backups: _, backup_sources: _, cold_error: _, ports: _, index: _,
            nodes: _, inputs: _, saves: _, save_arena: _, save_bytes: _, hot: _, remat: _, born: _,
            evicted: _, rematerialized: _, restores: _, restore_frames: _, pending_free: _,
            replaced: _, stale: _, groups: _, best: _, entries: _, packer: _, corridor: _,
            striped: _, kids: _, track: _, log: _, pending_busy: _, in_flight_busy: _, riding_cells: _,
            global_max_prog: _, trial_cap: _, trial_best: _, window_from: _, window_cells: _,
            dirty_gpu: _, gpu_synced_len: _, star_sets: _, star_set_map: _,
        } = self;
        let mut a = Archive::new(power_on, reference, key, zone)
            .with_groups(rank.clone(), *grouped)
            .with_milestone_masks(
                milestone_masks.clone(),
                star_collect_ids.clone(),
                boss_ids.clone(),
                switch_ids.clone(),
                stage_ids.clone(),
                lens_ids.clone(),
                held_fields.clone(),
                stage_bonuses.clone(),
            )
            .with_busy_ids(busy_ids.clone())
            .with_stage_barriers(stage_max_frames.clone(), stage_max_zone_frames.clone())
            .with_stage_progresses(stage_progresses.clone())
            .with_countdown_bonuses(object_count_max.clone(), hp_boss_max.clone());
        a.lane_roles.clone_from(lane_roles);
        a.enforce_stage_barriers = *enforce_stage_barriers;
        a.trial_from = *trial_from;
        a.trial_goal = *trial_goal;
        a.save_budget = *save_budget;
        a.remat_frames = *remat_frames;
        a.save_grace_ds = *save_grace_ds;
        a.pin_frontier = *pin_frontier;
        a.drop_stale = *drop_stale;
        a.route_policy.clone_from(route_policy);
        a
    }

    fn is_coin_pareto_entry(&self, e: Entry) -> bool {
        e.1 == 9 && self.stage_ids.get(e.0 as usize).copied().unwrap_or(false)
    }

    fn coin_pareto_val(&self, key: &[Entry]) -> Option<i16> {
        key.iter()
            .find(|&&e| self.is_coin_pareto_entry(e))
            .map(|e| e.2.clamp(0, i16::MAX as i32) as i16)
    }

    fn key_coins(&self, key: &[Entry]) -> i16 {
        if let Some(c) = self.coin_pareto_val(key) {
            return c;
        }
        key.iter()
            .find(|&&e| e.1 == 5 && self.stage_ids.get(e.0 as usize).copied().unwrap_or(false))
            .map_or(0, |e| e.2.clamp(0, i16::MAX as i32) as i16)
    }

    fn base_key_eq(&self, a: &[Entry], b: &[Entry]) -> bool {
        let mut ia = a.iter().copied().filter(|&e| !self.is_coin_pareto_entry(e));
        let mut ib = b.iter().copied().filter(|&e| !self.is_coin_pareto_entry(e));
        loop {
            match (ia.next(), ib.next()) {
                (Some(x), Some(y)) if x == y => {}
                (None, None) => return true,
                _ => return false,
            }
        }
    }

    fn key_hash_bucket(&self, key: &[Entry]) -> u64 {
        if self.coin_pareto_val(key).is_none() {
            return key_hash(key);
        }
        let mut h = std::collections::hash_map::DefaultHasher::new();
        let count = key.iter().filter(|&&e| !self.is_coin_pareto_entry(e)).count();
        count.hash(&mut h);
        for &e in key {
            if !self.is_coin_pareto_entry(e) {
                e.hash(&mut h);
            }
        }
        h.finish()
    }

    fn lane_sig(&self, key: &[Entry]) -> u64 {
        let mut h = std::collections::hash_map::DefaultHasher::new();
        for &(oid, fld, val) in key {
            if self.is_coin_pareto_entry((oid, fld, val)) {
                (oid, fld, (val / 5).clamp(0, 20)).hash(&mut h);
                continue;
            }
            let mask = self.milestone_masks.get(oid as usize).copied().unwrap_or(0);
            if fld < 32 && (mask & (1u32 << fld)) != 0 {
                (oid, fld, val).hash(&mut h);
            }
            // Holding something is its own lane, not progress: see `sub_prog` in `add_cell`.
            if val > 0
                && ((oid == 0 && fld == 5)
                    || self.held_fields.get(oid as usize).copied().flatten() == Some(fld))
            {
                (oid, 96u8, 1i32).hash(&mut h);
            }
            if fld == 1 && val <= 2 && self.star_collect_ids.get(oid as usize).copied().unwrap_or(false) {
                (oid, 99u8, 1i32).hash(&mut h);
            }
            if fld == 10 && val > 0 && self.boss_ids.get(oid as usize).copied().unwrap_or(false) {
                (oid, 98u8, 1i32).hash(&mut h);
            }
            if val == 7 && ((oid == 0 && fld == 251)
                || (fld == 0 && self.busy_ids.get(oid as usize).copied().unwrap_or(false)))
            {
                (oid, 97u8, 1i32).hash(&mut h);
            }
        }
        h.finish()
    }

    // ---------- saves ----------

    /// Shared thread-safe [`Packer`] handle for worker-side LZ4 decode/pack.
    pub fn packer(&self) -> Arc<Packer> {
        self.packer.clone()
    }

    /// v124: Builds and attaches a live 4,096-stripe per-bucket index shared
    /// with async workers during `run_async_once`.
    pub fn attach_striped_buckets(&mut self) -> Arc<StripedBuckets> {
        let mut stripes = Vec::with_capacity(BUCKET_STRIPES);
        for _ in 0..BUCKET_STRIPES {
            stripes.push(Mutex::new(HashMap::new()));
        }
        let sb = Arc::new(StripedBuckets {
            stripes,
            packer: self.packer.clone(),
            hot: self.hot.clone(),
            remat: self.remat.clone(),
            save_budget: self.save_budget,
            remat_frames: self.remat_frames,
            corridor: self.corridor.clone(),
            stage_ids: self.stage_ids.clone(),
            stage_max_frames: self.stage_max_frames.clone(),
            stage_max_zone_frames: self.stage_max_zone_frames.clone(),
            enforce_stage_barriers: AtomicBool::new(self.enforce_stage_barriers),
            trial_goal: self.trial_goal,
            trial_from: self.trial_from,
            trial_cap: AtomicU32::new(self.trial_cap),
            next_terminal_tag: AtomicU32::new(self.cells.len() as u32 + 1),
        });
        for c in &self.cells {
            // Thinned points still bound admission (`Cell::thinned`).
            if !c.dominated || c.thinned {
                sb.record_cell(&c.key, c.frames, c.coins, c.damaged);
            }
        }
        self.striped = Some(sb.clone());
        sb
    }

    /// Detaches the live striped index when `run_async_once` finishes.
    pub fn detach_striped_buckets(&mut self) {
        self.striped = None;
    }

    /// v124/v125: Extracts a pure-RAM [`RestoreRecipe`] for `node` (~1-2 us,
    /// zero WASM on the coordinator) so a worker thread can restore & replay
    /// in parallel. Checks the zero-copy `PriorityCache` (`Arc<SaveState>`) first.
    pub fn restore_recipe(&self, node: usize) -> Result<RestoreRecipe> {
        if let Some(hot) = self.hot.get(node as u32) {
            self.restores.fetch_add(1, Ordering::Relaxed);
            return Ok(RestoreRecipe {
                node,
                zone: self.nodes[node].zone,
                base: RestoreBase::Hot(hot),
            });
        }
        let mut chain = Vec::new();
        let mut i = node;
        let e = loop {
            if let Some(e) = self.saves.get(&(i as u32)) {
                break e;
            }
            chain.push(i);
            let p = self.nodes[i].parent;
            anyhow::ensure!(p >= 0, "node {node}: no saved ancestor");
            i = p as usize;
        };
        let now = self.now_ds();
        e.hits.fetch_add(1, Ordering::Relaxed);
        e.last.store(now, Ordering::Relaxed);
        let base_save = self.save_slice(e).to_vec().into_boxed_slice();
        let mut replay_len = 0usize;
        for &n in &chain {
            replay_len += self.nodes[n].len as usize;
        }
        let mut replay_inputs = Vec::with_capacity(replay_len);
        for &n in chain.iter().rev() {
            replay_inputs.extend_from_slice(self.inputs(n));
        }
        self.restores.fetch_add(1, Ordering::Relaxed);
        self.restore_frames.fetch_add(replay_len as u64, Ordering::Relaxed);
        Ok(RestoreRecipe {
            node,
            zone: self.nodes[node].zone,
            base: RestoreBase::Packed { base_save, replay_inputs },
        })
    }

    /// v125: Pure-RAM frontier-bias snap candidate lookup (~5-15 us, zero WASM).
    /// Returns the winning closer cell index `best_i` (when `best_i != src`).
    #[allow(clippy::too_many_arguments)]
    pub fn find_snap_candidate(
        &self,
        src: usize,
        kind: &'static str,
        tgt: [f32; 3],
        stay_in_lane: bool,
        keep_coins: bool,
        level: u16,
        from_frame: u32,
        to_frame: u32,
        rng: &mut impl Rng,
    ) -> Option<usize> {
        let cell = self.cells.get(src)?;
        let grp = self.groups.get(cell.group as usize)?;
        let pool: &[u32] = if stay_in_lane {
            grp.lanes
                .get(cell.lane as usize)
                .map(|l| l.cells.as_slice())
                .filter(|c| !c.is_empty())
                .unwrap_or(&grp.cells)
        } else {
            &grp.cells
        };
        let my_prog = crate::speed::progress(cell);
        let mut best_cand: Option<(usize, f32)> = None;
        let path_guide = if kind == "Mission::BowserCourse" {
            obrrt_objectives::extra::slides::bowser_path(level as u32)
        } else if kind == "Tech::MipsDoor1Clip" {
            Some(obrrt_objectives::extra::slides::mips_north())
        } else if kind == "Tech::MipsClip" {
            Some(obrrt_objectives::extra::slides::mips_clip())
        } else if kind == "Mission::DddSubBoard" {
            Some(obrrt_objectives::extra::slides::ddd_sub())
        } else if kind == "Mission::CcmSlideFinish" {
            Some(obrrt_objectives::extra::slides::ccm())
        } else if kind == "Mission::PssSlideFinish" {
            Some(obrrt_objectives::extra::slides::pss())
        } else {
            None
        };
        // v126: O(1) bounded sampling on large stage pools (95k+ cells in
        // single-course `--load-m64` runs caused 4ms coordinator stalls per WantSnap!).
        const SNAP_SAMPLE_CAP: usize = 256;
        let sample_n = if pool.len() > 512 { SNAP_SAMPLE_CAP } else { pool.len() };
        for s_idx in 0..sample_n {
            let cid = if pool.len() > 512 {
                pool[rng.random_range(0..pool.len())]
            } else {
                pool[s_idx]
            };
            let i = cid as usize;
            let c = &self.cells[i];
            if c.busy
                || c.dominated
                || !self.in_search_window(c.frames, from_frame, to_frame)
                || (!stay_in_lane && crate::speed::progress(c) != my_prog)
                || (keep_coins && c.coins < cell.coins)
            {
                continue;
            }
            let score = if let Some(sp) = path_guide {
                let pr = sp.progress([c.pos[0] as f32, c.pos[1] as f32, c.pos[2] as f32]);
                let max_off = if level as u32 == obrrt_core::layout::LEVEL_BITS { 3800.0 } else { 2400.0 };
                if pr.off > max_off {
                    continue;
                }
                pr.remaining + 2.0 * pr.off + 380.0 * (c.visits + c.snaps) + rng.random_range(0.0..180.0)
            } else {
                let dx = c.pos[0] as f32 - tgt[0];
                let dy = (c.pos[1] as f32 - tgt[1]) * 1.5;
                let dz = c.pos[2] as f32 - tgt[2];
                let dist = (dx * dx + dy * dy + dz * dz).sqrt();
                dist + 280.0 * (c.visits + c.snaps) + rng.random_range(0.0..120.0)
            };
            if best_cand.is_none_or(|(_, bs)| score < bs) {
                best_cand = Some((i, score));
            }
        }
        best_cand.map(|(i, _)| i).filter(|&i| i != src)
    }

    /// v126: O(1) slice of cell indices with `frames >= trial_from` when active.
    #[inline]
    pub fn window_pool(&self) -> Option<&[u32]> {
        if self.trial_from > 0 && self.window_from == self.trial_from && !self.window_cells.is_empty() {
            Some(&self.window_cells)
        } else {
            None
        }
    }

    /// `s` packed against the reference of its area `zone`.
    pub fn pack(&self, s: &SaveState, zone: u32) -> Box<[u8]> {
        self.packer.pack(s, zone)
    }

    /// [`Archive::pack`] of `game.save_state()`, without allocating the state.
    pub fn pack_game(&self, game: &SM64Game, zone: u32) -> Box<[u8]> {
        self.packer.pack_game(game, zone)
    }

    pub fn unpack(&self, save: &[u8]) -> Result<SaveState> {
        self.packer.unpack(save)
    }

    /// Makes `game` the state packed in `save` (from [`Archive::pack`] /
    /// [`Archive::pack_game`]) without materialising it.
    pub fn load_packed(&self, game: &mut SM64Game, save: &[u8]) -> Result<()> {
        self.packer.restore_into(game, save)
    }

    fn now_ds(&self) -> u32 {
        (self.born.elapsed().as_millis() / 100) as u32
    }

    fn put_save(&mut self, node: u32, save: Box<[u8]>) {
        let off = self.save_arena.len() as u64;
        let len = save.len() as u32;
        self.save_arena.extend_from_slice(&save);
        self.save_bytes += len as usize;
        let e = SaveEntry { off, len, hits: AtomicU32::new(1), last: AtomicU32::new(self.now_ds()) };
        if let Some(old) = self.saves.insert(node, e) {
            self.save_bytes -= old.len as usize;
        }
    }

    #[inline]
    fn save_slice(&self, e: &SaveEntry) -> &[u8] {
        let s = e.off as usize;
        &self.save_arena[s..s + e.len as usize]
    }

    /// Rebuilds [`Archive::save_arena`] tightly containing only surviving saves,
    /// optionally placing priority nodes first (`priority_order`, highest-utility
    /// first) for TLB & L3 locality and zero allocator fragmentation.
    fn compact_saves(&mut self, priority_order: Option<&[u32]>) {
        let mut new_arena = Vec::with_capacity(self.save_bytes);
        if let Some(order) = priority_order {
            let mut moved = std::collections::HashSet::with_capacity(self.saves.len());
            for &n in order {
                if let Some(e) = self.saves.get_mut(&n) {
                    let s = e.off as usize;
                    let l = e.len as usize;
                    e.off = new_arena.len() as u64;
                    new_arena.extend_from_slice(&self.save_arena[s..s + l]);
                    moved.insert(n);
                }
            }
            for (&n, e) in self.saves.iter_mut() {
                if !moved.contains(&n) {
                    let s = e.off as usize;
                    let l = e.len as usize;
                    e.off = new_arena.len() as u64;
                    new_arena.extend_from_slice(&self.save_arena[s..s + l]);
                }
            }
        } else {
            for e in self.saves.values_mut() {
                let s = e.off as usize;
                let l = e.len as usize;
                e.off = new_arena.len() as u64;
                new_arena.extend_from_slice(&self.save_arena[s..s + l]);
            }
        }
        self.save_arena = new_arena;
    }

    /// Nodes that hold a save.
    pub fn checkpoints(&self) -> usize {
        self.saves.len()
    }

    /// Bytes held in saves, including the per-area reference states.
    pub fn save_bytes(&self) -> usize {
        self.save_bytes + self.packer.references().1
    }

    /// Per-area reference states held: (count, bytes).
    pub fn references(&self) -> (usize, usize) {
        self.packer.references()
    }

    /// Estimated bytes held by each part of the archive (capacities, not just
    /// lengths), for `stats.json`'s `mem` (`docs/SAVESTATE_CELL_OPTIMIZATION.md`).
    pub fn mem_breakdown(&self) -> serde_json::Value {
        use std::mem::size_of;
        let keys: usize = self.cells.iter().map(|c| c.key.len() * size_of::<Entry>() + 16).sum();
        let index = self.index.capacity() * (size_of::<u64>() + size_of::<Slot>() + 1)
            + self.index.values().map(|s| if let Slot::Many(v) = s { v.capacity() * 4 } else { 0 }).sum::<usize>();
        let lanes: usize = self
            .groups
            .iter()
            .map(|g| g.cells.capacity() * 4 + g.lanes.capacity() * size_of::<Lane>() + g.lanes.iter().map(|l| l.cells.capacity() * 4).sum::<usize>() + g.lane_map.capacity() * 13)
            .sum();
        let kids = self.kids.as_ref().map_or(0, |k| k.capacity() * size_of::<Vec<u32>>() + k.iter().map(|v| v.capacity() * 4).sum::<usize>());
        let entries: usize = self.entries.values().map(|v| v.capacity() * 4 + 32).sum();
        let saves_meta = self.saves.capacity() * (size_of::<u32>() + size_of::<SaveEntry>() + 1);
        let restores = self.restores.load(Ordering::Relaxed);
        let (hot_states, hot_bytes) = self.hot.len_and_bytes();
        serde_json::json!({
            "saves_payload": self.save_bytes,
            "arena_cap": self.save_arena.capacity(),
            "arena_dead_bytes": self.save_arena.len().saturating_sub(self.save_bytes),
            "saves_meta": saves_meta,
            "saves_count": self.saves.len(),
            "save_budget": self.save_budget,
            "evicted": self.evicted,
            "rematerialized": self.rematerialized,
            "hot_states": hot_states,
            "hot_bytes": hot_bytes,
            "hot_hits": self.hot.hits.load(Ordering::Relaxed),
            "hot_misses": self.hot.misses.load(Ordering::Relaxed),
            "restores": restores,
            "restore_replay_avg": self.restore_frames.load(Ordering::Relaxed) as f64 / restores.max(1) as f64,
            "references": self.packer.references().1,
            "cells_vec": self.cells.capacity() * size_of::<Cell>(),
            "cell_keys": keys,
            "index": index,
            "nodes_vec": self.nodes.capacity() * size_of::<Node>(),
            "inputs_arena": self.inputs.capacity() * size_of::<GamePad>(),
            "lanes": lanes,
            "kids": kids,
            "entries": entries,
        })
    }

    /// Frees the saves of the nodes replaced since the last call that nothing
    /// is rebuilt from. Called once a batch of rollouts is merged: a rollout of
    /// the batch may have started from such a node and rebuild its new nodes
    /// from it. Then, with a budget, adds the saves re-materialized by long
    /// restores and evicts down to 90% of the budget.
    pub fn free_pending(&mut self) {
        for node in std::mem::take(&mut self.pending_free) {
            if self.nodes[node as usize].users == 0
                && let Some(s) = self.saves.remove(&node)
            {
                self.save_bytes -= s.len as usize;
            }
        }
        let remat = std::mem::take(&mut *self.remat.lock().unwrap());
        for (node, data) in remat {
            if (node as usize) < self.nodes.len() && !self.saves.contains_key(&node) {
                self.put_save(node, data);
                self.rematerialized += 1;
            }
        }
        let dead = self.save_arena.len().saturating_sub(self.save_bytes);
        if dead > self.save_bytes.max(64 << 20) {
            self.compact_saves(None);
        }
        if self.save_budget == 0 {
            return;
        }
        // Never squeeze checkpoint payload below `references + 64 MB` on real
        // budgets so a multi-zone run never hits the replay thrash cliff.
        let floor = if self.save_budget >= (128 << 20) { self.packer.references().1 + (64 << 20) } else { 0 };
        let eff_budget = self.save_budget.max(floor);
        if self.save_bytes() > eff_budget {
            let target = (eff_budget / 10 * 9).max(floor);
            self.evict_to(target);
        }
    }

    /// The nearest strict ancestor of `node` holding a save (node 0 always does).
    pub(crate) fn saved_ancestor(&self, node: usize) -> usize {
        let mut a = self.nodes[node].parent;
        while a > 0 && !self.saves.contains_key(&(a as u32)) {
            a = self.nodes[a as usize].parent;
        }
        a.max(0) as usize
    }

    /// The nearest ancestor-or-self of `node` holding a save.
    fn saved_base(&self, node: usize) -> usize {
        if self.saves.contains_key(&(node as u32)) { node } else { self.saved_ancestor(node) }
    }

    /// Evicts the least useful saves until save bytes are at most `target`.
    ///
    /// Context-aware utility per byte combines:
    /// - **Replay cost (`back_eff`)**: frames back to the nearest other saved
    ///   ancestor, discounted below the `restore_into` break-even (~48f) since
    ///   shallow saves are cheaper to replay than to hold in RAM;
    /// - **Live kinship branch fan-out (`kin_mult`)**: `1 + ln(1 + live_kin)`
    ///   counting non-dominated live cells currently rebuilt from this save
    ///   (shared parents of many kin cells stay pinned; dead/dominated-only
    ///   saves get a `0.05x` multiplier and go first);
    /// - **Selection likelihood (`p_mult`, `stage_mult`, `heat_mult`)**: max
    ///   Thompson posterior `p()` of dependent live cells, active-frontier vs
    ///   stale stage multiplier, and time-decayed restore heat;
    /// - **Reroute / RNG anchor bonus (`anchor_mult`)**: `2.0x` on zone-entry
    ///   saves (where level RNG / object pools initialize and `carry_and_repair`
    ///   reroutes branch).
    ///
    /// Never evicted: power-on (`node 0`) and active global-frontier bases /
    /// queued busy cells (when `pin_frontier`).
    pub fn evict_to(&mut self, target: usize) {
        let now = self.now_ds();
        let mut pinned: std::collections::HashSet<u32> = std::collections::HashSet::from([0]);
        // Never evict long-prefix boundary seed checkpoints (e.g. a `--seed` + `--trial-from`
        // node whose single-node span skips thousands of prefix frames): evicting it would
        // force every descendant rollout to replay from power-on (`node 0`)!
        for &n in self.saves.keys() {
            if self.nodes.get(n as usize).is_some_and(|nd| nd.len > 512) {
                pinned.insert(n);
            }
        }
        if self.pin_frontier {
            for g in &self.groups {
                if g.max_prog < self.global_max_prog {
                    continue;
                }
                for l in g.lanes.iter().filter(|l| l.prog >= self.global_max_prog) {
                    for &c in l.cells.iter().take(256) {
                        pinned.insert(self.saved_base(self.cells[c as usize].node as usize) as u32);
                    }
                }
            }
            for &c in &self.pending_busy {
                pinned.insert(self.saved_base(self.cells[c as usize].node as usize) as u32);
            }
        }
        // Per-save live-cell context: (live_kin_count, max_thompson_p, on_active_stage).
        let mut ctx: HashMap<u32, (u32, f32, bool)> = HashMap::with_capacity(self.saves.len());
        for c in &self.cells {
            if c.dominated {
                continue;
            }
            let b = self.saved_base(c.node as usize) as u32;
            let active = self.groups.get(c.group as usize).is_some_and(|g| g.max_prog >= self.global_max_prog);
            let e = ctx.entry(b).or_insert((0, 0.0, false));
            e.0 += 1;
            e.1 = e.1.max(c.p());
            e.2 |= active;
        }
        // Pass 1 respects `save_grace_ds`; pass 2 relaxes grace only if still
        // over budget so strict RAM caps are honored.
        for respect_grace in [true, false] {
            if self.save_bytes() <= target {
                break;
            }
            let mut cand: Vec<(f64, u32)> = self
                .saves
                .iter()
                .filter(|&(n, e)| {
                    !pinned.contains(n)
                        && (!respect_grace || now.saturating_sub(e.last.load(Ordering::Relaxed)) >= self.save_grace_ds)
                })
                .map(|(&n, e)| {
                    let anc = self.saved_ancestor(n as usize);
                    let back = self.nodes[n as usize].frames.saturating_sub(self.nodes[anc].frames).max(1) as f64;
                    // Below the allocation-free restore break-even (~48f), replaying
                    // from the parent costs less than a single restore_into().
                    let back_eff = if back <= 48.0 { back * 0.25 } else { back };
                    let age_s = now.saturating_sub(e.last.load(Ordering::Relaxed)) as f64 / 10.0;
                    let heat = 1.0 + e.hits.load(Ordering::Relaxed) as f64 * 0.5f64.powf(age_s / SAVE_HALF_LIFE_S);
                    let (live_kin, max_p, active) = ctx.get(&n).copied().unwrap_or((0, 0.0, false));
                    let kin = if live_kin > 0 { 1.0 + (1.0 + live_kin as f64).ln() } else { 0.05 };
                    let p_mult = 0.25 + max_p as f64;
                    let stage_mult = if active { 2.0 } else { 0.5 };
                    let anchor_mult = if self.nodes[n as usize].entry == n { 2.0 } else { 1.0 };
                    let u = heat * kin * p_mult * stage_mult * anchor_mult * back_eff / e.len.max(1) as f64;
                    (u, n)
                })
                .collect();
            cand.sort_by(|a, b| a.0.total_cmp(&b.0));
            let mut survivors_desc: Vec<u32> = Vec::new();
            let mut dropped = false;
            for (_, n) in cand {
                if self.save_bytes() <= target {
                    survivors_desc.push(n);
                    continue;
                }
                if let Some(e) = self.saves.remove(&n) {
                    self.save_bytes -= e.len as usize;
                    self.evicted += 1;
                    dropped = true;
                }
            }
            if dropped {
                // Pack pinned + highest-utility surviving saves contiguously at
                // offset 0 of `save_arena`, releasing freed arena bytes to the OS.
                let mut order: Vec<u32> = pinned.iter().copied().collect();
                survivors_desc.reverse();
                order.extend(survivors_desc);
                self.compact_saves(Some(&order));
                crate::memstats::trim();
            }
        }
    }

    /// Makes `game` the state at the end of `node`: checks the Tier-0 priority
    /// state cache first (~170 µs, 0 replay), else restores its nearest saved
    /// ancestor from the contiguous save arena and replays the inputs after it.
    pub fn restore(&self, game: &mut SM64Game, node: usize) -> Result<()> {
        if let Some(hot) = self.hot.get(node as u32) {
            game.load_state(&hot)?;
            self.restores.fetch_add(1, Ordering::Relaxed);
            return Ok(());
        }
        let mut chain = Vec::new();
        let mut i = node;
        let e = loop {
            if let Some(e) = self.saves.get(&(i as u32)) {
                break e;
            }
            chain.push(i);
            let p = self.nodes[i].parent;
            anyhow::ensure!(p >= 0, "node {node}: no saved ancestor");
            i = p as usize;
        };
        let now = self.now_ds();
        e.hits.fetch_add(1, Ordering::Relaxed);
        e.last.store(now, Ordering::Relaxed);
        self.packer.restore_into(game, self.save_slice(e))?;
        let mut replayed = 0u32;
        for &n in chain.iter().rev() {
            for &pad in self.inputs(n) {
                game.step_game(pad)?;
            }
            replayed += self.nodes[n].len;
        }
        self.restores.fetch_add(1, Ordering::Relaxed);
        self.restore_frames.fetch_add(replayed as u64, Ordering::Relaxed);
        let count = if node != 0 {
            let mut c = 0u16;
            if let Ok(mut s) = self.hot.seen.try_lock() {
                if s.len() >= 65_536 {
                    s.clear();
                }
                let entry = s.entry(node as u32).or_insert(0);
                *entry = entry.saturating_add(1);
                c = *entry;
            }
            if c >= 2 && self.hot.cap > 0 {
                self.hot.maybe_promote(node as u32, now, || game.save_state());
            }
            c
        } else {
            0
        };
        // Packed priority promotion (~100 KB, zero 7.74 MB allocation!):
        // promote either long post-eviction replays (`> remat_frames`) OR
        // genuinely hot repeated nodes (`count == 2 && replayed >= 48`) so
        // repeated frontier restores drop to 0 replay frames without L3 thrash!
        let promote_packed = (self.save_budget > 0 && replayed > self.remat_frames)
            || (count == 2 && replayed >= 48 && !self.saves.contains_key(&(node as u32)));
        if promote_packed
            && let Ok(mut q) = self.remat.try_lock()
            && q.len() < 64
        {
            q.push((node as u32, self.packer.pack_game(game, self.nodes[node].zone)));
        }
        Ok(())
    }

    // ---------- the tree ----------

    /// The inputs of `node` (after its parent's).
    pub fn inputs(&self, node: usize) -> &[GamePad] {
        let n = &self.nodes[node];
        &self.inputs[n.start as usize..n.start as usize + n.len as usize]
    }

    /// The inputs from power-on to the end of `node`.
    pub fn path(&self, node: usize) -> Vec<GamePad> {
        self.since(node, usize::MAX, |_| false)
    }

    /// The last `n` or so frames of inputs leading to the end of `node` (whole
    /// nodes, so a few more), oldest first.
    pub fn tail(&self, node: usize, n: usize) -> Vec<GamePad> {
        self.since(node, n, |_| false)
    }

    /// The inputs from `node`'s zone entry to `node`.
    pub fn since_entry(&self, node: usize) -> Vec<GamePad> {
        let entry = self.nodes[node].entry as usize;
        self.since(node, usize::MAX, |i| i == entry)
    }

    /// Inputs walking up from `node`, stopping at a node `stop` says (excluded),
    /// at the root, or once `max` frames are collected.
    fn since(&self, mut node: usize, max: usize, stop: impl Fn(usize) -> bool) -> Vec<GamePad> {
        let mut parts = Vec::new();
        let mut len = 0;
        while !stop(node) {
            let mut slice = self.inputs(node);
            if max < usize::MAX && len + slice.len() > max {
                let need = max.saturating_sub(len);
                slice = &slice[slice.len() - need..];
            }
            parts.push(slice);
            len += slice.len();
            if len >= max || self.nodes[node].parent < 0 {
                break;
            }
            node = self.nodes[node].parent as usize;
        }
        parts.into_iter().rev().flatten().copied().collect()
    }

    /// Keeps each node's children from now on (and for the nodes so far).
    pub fn keep_kids(&mut self) {
        let mut k = vec![Vec::new(); self.nodes.len()];
        for (i, n) in self.nodes.iter().enumerate() {
            if n.parent >= 0 {
                k[n.parent as usize].push(i as u32);
            }
        }
        self.kids = Some(k);
    }

    /// Whether child-node tracking (`keep_kids`) is enabled on this archive.
    pub fn has_kids(&self) -> bool {
        self.kids.is_some()
    }

    /// The child nodes of `node` (empty unless [`Archive::keep_kids`]).
    pub fn kids(&self, node: usize) -> &[u32] {
        self.kids.as_ref().and_then(|k| k.get(node)).map_or(&[], |v| v.as_slice())
    }

    pub fn enable_cold_storage(&mut self, dir: &Path) -> Result<()> {
        self.backups = Some(archive_cold::scratch(dir)?);
        self.cold_dir = Some(dir.to_owned());
        Ok(())
    }

    fn trace_ref(&self, mut node: u32) -> TraceRef {
        let id = node;
        let entry = self.nodes[id as usize].entry;
        let mut hash = std::collections::hash_map::DefaultHasher::new();
        while node != entry {
            for pad in self.inputs(node as usize).iter().rev() {
                (pad.button, pad.stick_x, pad.stick_y).hash(&mut hash);
            }
            node = self.nodes[node as usize].parent as u32;
        }
        TraceRef {
            node: id,
            entry,
            frames: self.nodes[id as usize].frames,
            entry_rng: self.nodes[entry as usize].rng_seed,
            source: 0,
            action_hash: hash.finish(),
        }
    }

    fn record_backup(&mut self, cell: usize, incoming: u32) {
        let old = &self.cells[cell];
        if let Some(file) = &self.backups
            && old.node != 0 && old.frames > self.nodes[incoming as usize].frames
            && let Err(err) = archive_cold::record(file, cell as u32, self.trace_ref(old.node), self.trace_ref(incoming))
        {
            self.cold_error.get_or_insert(err.into());
        }
    }

    /// Import references to an immutable historical input tree. The extra
    /// traces stay disk-backed even across normal --load-run merges.
    pub(crate) fn import_cold_backups(&mut self, dir: &Path, cells: &str) -> Result<()> {
        if self.backups.is_none() || !dir.join(archive_cold::BACKUPS_FILE).is_file() {
            return Ok(());
        }
        let source = Arc::new(RunTree::open(dir)?);
        let Some(file) = &source.backups else { return Ok(()) };
        let mut source_ids = vec![0; source.backup_sources.len() + 1];
        for line in cells.lines().filter(|line| !line.is_empty()) {
            let bucket: crate::archive_port::Bucket = serde_json::from_str(line)?;
            if bucket.dominated {
                continue;
            }
            let Some(cell) = self.find_tier(&bucket.key, bucket.damaged) else { continue };
            if self.cells[cell].key.as_ref() != bucket.key {
                continue;
            }
            for mut trace in archive_cold::backups(file, bucket.id)?.into_iter().flatten() {
                let id = source_ids.get_mut(trace.source as usize)
                    .ok_or_else(|| anyhow::anyhow!("invalid imported backup source"))?;
                if *id == 0 {
                    let tree = if trace.source == 0 { &source } else { &source.backup_sources[trace.source as usize - 1] };
                    let identity = tree.identity()?;
                    if let Some(index) = self.backup_sources.iter().position(|s| s.identity().ok() == Some(identity)) {
                        *id = (index + 1) as u16;
                    } else {
                        *id = u16::try_from(self.backup_sources.len() + 1)?;
                        self.backup_sources.push(tree.clone());
                    }
                }
                trace.source = *id;
                let live = self.trace_ref(self.cells[cell].node);
                archive_cold::record(self.backups.as_ref().unwrap(), cell as u32, trace, live)?;
            }
        }
        Ok(())
    }

    pub(crate) fn cold_dir(&self) -> Result<&Path> {
        self.cold_dir.as_deref().ok_or_else(|| anyhow::anyhow!("cold archive storage has not been enabled"))
    }

    pub(crate) fn add_port(
        &mut self, source: Unported, generator: &sm64_binds::SM64GameGenerator,
        tree: Arc<crate::objective::Tree>, replay_max: u32,
    ) -> Result<()> {
        if self.ports.is_none() {
            let version = obrrt_core::Version::from(generator.get_version());
            self.ports = Some(Ports::new(generator.create_game()?, tree, replay_max, version));
        }
        self.ports.as_mut().unwrap().sources.push(source);
        Ok(())
    }

    pub(crate) fn note_cold_error(&mut self, error: anyhow::Error) {
        self.cold_error.get_or_insert(error);
    }

    pub(crate) fn sample_port(&mut self) -> Result<Option<usize>> {
        let Some(mut ports) = self.ports.take() else { return Ok(None) };
        let result = ports.sample(self);
        self.ports = Some(ports);
        result
    }

    /// Attach an indexed historical run to a verified root. Only the two
    /// anchors are checked here. All descendant replay is deferred.
    pub(crate) fn transplant_subtree(
        &mut self,
        source: RunTree,
        old_node: u32,
        new_node: u32,
        generator: &sm64_binds::SM64GameGenerator,
        tree: Arc<crate::objective::Tree>,
        replay_max: u32,
        gate: Option<crate::archive_port::RngGate>,
        rom_digest: &str,
    ) -> Result<bool> {
        use crate::rng_lut::{RngLut, pad_digest};

        let version = obrrt_core::Version::from(generator.get_version());
        let old_prefix = source.path(0, old_node)?.ok_or_else(|| anyhow::anyhow!("invalid old root"))?;
        let mut game = generator.create_game()?;
        for &pad in &old_prefix {
            game.step_game(pad)?;
        }
        let old = game.read(source.frames(old_node)?, tree.objects, version);
        self.restore(&mut game, new_node as usize)?;
        let new = game.read(self.nodes[new_node as usize].frames, tree.objects, version);
        anyhow::ensure!(crate::archive_port::root_matches(&old, &new), "transplant anchors differ in live movement state");
        if let Some(gate) = gate {
            let (lut, meta) = RngLut::load_segment(&gate.lut)?;
            let segment = source.path(old_node, gate.end_node)?
                .ok_or_else(|| anyhow::anyhow!("RngLut end node is outside the source subtree"))?;
            anyhow::ensure!(meta.rom == version.as_str() && meta.rom_sha256 == rom_digest
                && meta.start == old.frame && meta.end == source.frames(gate.end_node)?
                && meta.anchor_sha256 == pad_digest(&old_prefix) && meta.inputs_sha256 == pad_digest(&segment),
                "RngLut does not describe the designated source segment");
            anyhow::ensure!(!gate.exit_seeds.is_empty(), "RngLut gate needs at least one exit seed");
            if !gate.exit_seeds.contains(&lut.apply(new.rng_seed)) {
                return Ok(false);
            }
        }
        let root = PendingRoot {
            new_root_node: new_node,
            delta_t: i64::from(new.frame) - i64::from(old.frame),
            new_global_mask: new.collected(),
            old_root_node: old_node,
            old_global_mask: old.collected(),
        };
        self.add_port(Unported::new(source, root, self.cold_dir()?)?, generator, tree, replay_max)?;
        Ok(true)
    }

    #[cfg(test)]
    pub(crate) fn transplant_replay<R: TransplantReplay>(
        &mut self,
        source: &Archive,
        u_old: usize,
        u_new: usize,
        original: &mut R,
        target: &mut R,
        tree: &crate::objective::Tree,
        replay_max: u32,
        version: obrrt_core::Version,
    ) -> Result<TransplantStats> {
        use crate::search::zone;
        use objective_scattershot::objectives::coin_clusters::merge_coin_sig;

        let old = &source.nodes[u_old];
        let new = &self.nodes[u_new];
        let old_root = original.read(old.frames, tree.objects, version);
        let new_root = target.read(new.frames, tree.objects, version);
        let level = old_root.level;
        anyhow::ensure!(
            crate::speed::course_of_level(level).is_some_and(|course| course < 15)
                && old.zone == new.zone
                && old.zone == zone(&old_root)
                && new.zone == zone(&new_root)
                && !old_root.act_select
                && !new_root.act_select
                && transplant_matches(&old_root, &new_root, &old_root, &new_root, version),
            "transplant roots must have matching live course-entry state"
        );

        // Build only the selected subtree's adjacency when the source did not
        // already retain children. Parents always precede their children.
        let mut children = HashMap::<usize, Vec<u32>>::new();
        if source.kids.is_none() {
            children.insert(u_old, Vec::new());
            for i in u_old + 1..source.nodes.len() {
                let parent = source.nodes[i].parent as usize;
                if let Some(kids) = children.get_mut(&parent) {
                    kids.push(i as u32);
                    children.insert(i, Vec::new());
                }
            }
        }
        let kids = |node| -> &[u32] {
            if source.kids.is_some() {
                source.kids(node)
            } else {
                children.get(&node).map_or(&[], Vec::as_slice)
            }
        };

        // Saves live only at DFS fork points. Straight paths consume each edge once.
        struct Fork<'a, S> {
            remaining: std::slice::Iter<'a, u32>,
            parent: usize,
            saves: (S, S),
        }
        let mut stats = TransplantStats::default();
        let mut stack = Vec::<Fork<'_, R::Checkpoint>>::new();
        let (mut edges, mut parent) = (kids(u_old).iter(), u_new);
        loop {
            let Some(&child) = edges.next() else {
                let Some(fork) = stack.pop() else { break };
                let (old_save, new_save) = fork.saves;
                original.restore_checkpoint(source, &old_save)?;
                target.restore_checkpoint(self, &new_save)?;
                (edges, parent) = (fork.remaining, fork.parent);
                continue;
            };
            if edges.len() > 0 {
                let parent_zone = self.nodes[parent].zone;
                stack.push(Fork {
                    remaining: std::mem::take(&mut edges),
                    parent,
                    saves: (original.checkpoint(source, parent_zone), target.checkpoint(self, parent_zone)),
                });
            }
            let child = child as usize;
            let pads = source.inputs(child);
            let parent_node = &self.nodes[parent];
            let start = parent_node.frames;
            let mut entry_frame = self.entry_frames(parent);
            let mut live_zone = parent_node.zone;
            let mut prev_level = level;
            let (mut coin_sig, mut area_mask) = (parent_node.coin_sig, parent_node.area_mask);
            let mut last = None;
            let mut exited = false;
            let mut entry_state = None;
            for (i, &pad) in pads.iter().enumerate() {
                original.step(pad)?;
                target.step(pad)?;
                let frames = start + i as u32 + 1;
                let old_frames = source.nodes[child].frames - (pads.len() - 1 - i) as u32;
                let a = original.read(old_frames, tree.objects, version);
                let b = target.read(frames, tree.objects, version);
                let next_zone = zone(&b);
                if !transplant_matches(&a, &b, &old_root, &new_root, version)
                    || (exited && next_zone != live_zone)
                    || !self.admits(&b)
                {
                    last = None;
                    break;
                }
                exited |= b.level != level;
                (coin_sig, area_mask) = merge_coin_sig(prev_level, coin_sig, area_mask, &b);
                if next_zone != live_zone {
                    live_zone = next_zone;
                    entry_frame = frames;
                    entry_state = Some((coin_sig, area_mask, b.coins));
                }
                prev_level = b.level;
                last = Some(b);
            }
            let Some(state) = last else {
                stats.pruned += 1;
                continue;
            };
            let frames = state.frame;
            let group = tree.group(&state);
            if !self.admits_time(group, frames, entry_frame) {
                stats.pruned += 1;
                continue;
            }
            let mut key = tree.key_with_zone_frames(&state, Some(frames - entry_frame));
            if coin_sig != 0 && tree.tracks_coins(&state) {
                crate::search::or_supply_sig_in_key(&mut key, tree, coin_sig);
            }
            let mut found = Found {
                key,
                t: pads.len() - 1,
                group,
                busy: tree.busy(&state),
                zone: live_zone,
                entered: entry_state.is_some(),
                pos: state.pos.map(|v| v.clamp(i16::MIN as f32, i16::MAX as f32) as i16),
                wedges: state.wedges().clamp(0, 8) as u8,
                lava_boost: state.action == obrrt_core::ACT_LAVA_BOOST,
                coin_sig,
                area_mask,
                coins: state.coins,
                star_bits: state.collected(),
                caps: (state.save_flags & 0x0E) as u8,
                ttc_speed: state.ttc_speed,
                act: state.act,
                rng_seed: state.rng_seed,
                gt_mod64: (state.global_timer & 63) as u8,
                fight_phase: crate::speed::FightPhase::read(&state, version),
                riding_harvest: crate::archive::riding_harvest(&state),
                save: None,
            };
            let next = if exited { &[] } else { kids(child) };
            let damaged = is_damaged_tier(found.busy, found.wedges, found.lava_boost);
            let wanted = self.wanted_tier(&found.key, frames, damaged);
            if !wanted && next.is_empty() {
                continue;
            }
            if self.nodes[parent].replay.saturating_add(pads.len() as u32) > replay_max {
                found.save = target.pack(self, live_zone);
            }
            let mut entered = found.entered;
            let (mut attach_to, mut edge) = (parent, pads);
            if let Some((entry_sig, entry_areas, entry_coins)) = entry_state
                && entry_frame < frames
            {
                // Keep the actual transition frame available to later Stage
                // barriers and since_entry(), even when the source edge spans it.
                let split = (entry_frame - start) as usize;
                let mut entry = Found {
                    zone: live_zone, coin_sig: entry_sig, area_mask: entry_areas, coins: entry_coins,
                    ..Found::default()
                };
                attach_to = self.push_node(&mut entry, entry_frame, parent, &pads[..split], true) as usize;
                edge = &pads[split..];
                entered = false;
            }
            let target_node = self.nodes.len();
            if wanted {
                if let Some((_, added)) = self.insert(found, frames, attach_to, edge, entered) {
                    stats.added += usize::from(added);
                    stats.improved += usize::from(!added);
                } else {
                    stats.pruned += 1;
                    continue;
                }
            } else {
                self.push_node(&mut found, frames, attach_to, edge, entered);
            }
            (edges, parent) = (next.iter(), target_node);
        }
        self.free_pending();
        Ok(stats)
    }

    /// Whether a state may be kept at all: inside the corridor, if any.
    pub fn admits(&self, st: &obrrt_core::St) -> bool {
        self.corridor.as_ref().is_none_or(|c| c.admits(st))
    }

    /// Frame at which `node`'s current zone was entered.
    pub fn entry_frames(&self, node: usize) -> u32 {
        let entry = self.nodes[node].entry as usize;
        self.nodes[entry].frames
    }

    /// Cumulative Frame-0 time barrier configured for `group`, if any.
    pub fn stage_max_frames(&self, group: u16) -> Option<u32> {
        self.stage_max_frames.get(group as usize).copied().flatten()
    }

    /// Per-zone duration barrier configured for `group`, if any.
    pub fn stage_max_zone_frames(&self, group: u16) -> Option<u32> {
        self.stage_max_zone_frames.get(group as usize).copied().flatten()
    }

    /// Whether a state in `group` at absolute `frames` (with current zone
    /// entered at `entry_frames`) satisfies the Stage's optional `max_frames`
    /// and `max_zone_frames` barriers. Always `true` when
    /// `enforce_stage_barriers` is false (e.g. during explicit `--seed` /
    /// `--load-m64` / `--pipe` loading).
    pub fn admits_time(&self, group: u16, frames: u32, entry_frames: u32) -> bool {
        if !self.enforce_stage_barriers {
            return true;
        }
        if let Some(cap) = self.stage_max_frames(group)
            && frames > cap
        {
            return false;
        }
        if let Some(zcap) = self.stage_max_zone_frames(group)
            && frames.saturating_sub(entry_frames) > zcap
        {
            return false;
        }
        true
    }

    /// Zone entry nodes of `zone`.
    pub fn entries(&self, zone: u32) -> &[u32] {
        self.entries.get(&zone).map_or(&[], |v| v.as_slice())
    }

    // ---------- cells ----------

    /// Collects all cell indices sharing the base bucket of `key` (ignoring
    /// `Stage.coin_pareto` field 9 when `key_coin_pareto` is active).
    fn find_pareto_bucket(&self, key: &[Entry]) -> Vec<usize> {
        let Some(slot) = self.index.get(&self.key_hash_bucket(key)) else {
            return Vec::new();
        };
        let mut out = Vec::new();
        let mut visit = |i: usize| {
            if self.base_key_eq(&self.cells[i].key, key) {
                out.push(i);
            }
        };
        match slot {
            Slot::One(i) => visit(*i as usize),
            Slot::Many(v) => {
                for &i in v {
                    visit(i as usize);
                }
            }
        }
        out
    }

    /// Returns `(healthy_cell, damaged_cell)` for `key`, if present.
    pub(crate) fn find_tiers(&self, key: &[Entry]) -> (Option<usize>, Option<usize>) {
        // The index is keyed by base bucket (coin-Pareto field stripped), as in `add_cell`.
        let Some(slot) = self.index.get(&self.key_hash_bucket(key)) else {
            return (None, None);
        };
        let (mut healthy, mut damaged) = (None, None);
        let mut visit = |i: usize| {
            let c = &self.cells[i];
            if *c.key == *key {
                if c.damaged {
                    damaged = Some(i);
                } else {
                    healthy = Some(i);
                }
            }
        };
        match slot {
            Slot::One(i) => visit(*i as usize),
            Slot::Many(v) => {
                for &i in v {
                    visit(i as usize);
                }
            }
        }
        (healthy, damaged)
    }

    /// The cell with `key` in the requested Pareto tier (`damaged = false` healthy, `true` damaged).
    /// Fastest non-dominated cell in `key`'s coin-Pareto bucket that has at least `min_coins`.
    /// Unlike `find`, ignores `key`'s `coin_pareto` entry (if any) and enforces `c.coins >= min_coins`
    /// even when `key` has field 9 stripped.
    pub fn find_pareto_min_coins(&self, key: &[Entry], min_coins: i16) -> Option<usize> {
        let bucket = self.find_pareto_bucket(key);
        let healthy = bucket
            .iter()
            .copied()
            .filter(|&ci| {
                let c = &self.cells[ci];
                !c.dominated && !c.damaged && c.coins >= min_coins
            })
            .min_by_key(|&ci| self.cells[ci].frames);
        healthy.or_else(|| {
            bucket
                .iter()
                .copied()
                .filter(|&ci| {
                    let c = &self.cells[ci];
                    !c.dominated && c.coins >= min_coins
                })
                .min_by_key(|&ci| self.cells[ci].frames)
        })
    }

    pub fn find_tier(&self, key: &[Entry], damaged: bool) -> Option<usize> {
        if let Some(req_coins) = self.coin_pareto_val(key) {
            return self
                .find_pareto_bucket(key)
                .into_iter()
                .filter(|&i| self.cells[i].damaged == damaged && !self.cells[i].dominated && self.cells[i].coins >= req_coins)
                .min_by_key(|&i| (self.cells[i].frames, -self.cells[i].coins));
        }
        let (h, d) = self.find_tiers(key);
        if damaged { d } else { h }
    }

    /// The fastest non-dominated cell with `key`, if any (prefers healthy on ties).
    pub fn find(&self, key: &[Entry]) -> Option<usize> {
        if let Some(req_coins) = self.coin_pareto_val(key) {
            let bucket = self.find_pareto_bucket(key);
            if let Some(best) = bucket
                .iter()
                .copied()
                .filter(|&i| !self.cells[i].dominated && self.cells[i].coins >= req_coins)
                .min_by_key(|&i| (self.cells[i].frames, self.cells[i].damaged, -self.cells[i].coins))
            {
                return Some(best);
            }
            return bucket
                .into_iter()
                .filter(|&i| !self.cells[i].dominated)
                .min_by_key(|&i| (self.cells[i].frames, self.cells[i].damaged, -self.cells[i].coins));
        }
        match self.find_tiers(key) {
            (Some(h), Some(d)) => {
                if self.cells[d].dominated || self.cells[h].frames <= self.cells[d].frames {
                    Some(h)
                } else {
                    Some(d)
                }
            }
            (Some(h), None) => Some(h),
            (None, Some(d)) => Some(d),
            (None, None) => None,
        }
    }

    /// Whether a state with `key` at `frames` and Pareto tier `damaged` would be new or better:
    /// - Healthy (`!damaged`): wanted iff no healthy cell exists yet, or `frames < healthy.frames`
    ///   (or in a `key_coin_pareto` Stage, no non-dominated or thinned healthy cell has `coins >= c && frames <= f`).
    /// - Damaged (`damaged`): rejected if a healthy cell already dominates it;
    ///   otherwise wanted iff no damaged cell dominates it.
    pub fn wanted_tier(&self, key: &[Entry], frames: u32, damaged: bool) -> bool {
        if let Some(coins) = self.coin_pareto_val(key) {
            let bucket = self.find_pareto_bucket(key);
            let bounds = |c: &Cell| !c.dominated || c.thinned;
            if !damaged {
                return !bucket.iter().any(|&i| {
                    let c = &self.cells[i];
                    !c.damaged && bounds(c) && c.coins >= coins && c.frames <= frames
                });
            } else {
                if bucket.iter().any(|&i| {
                    let c = &self.cells[i];
                    !c.damaged && bounds(c) && c.coins >= coins && c.frames <= frames
                }) {
                    return false;
                }
                return !bucket.iter().any(|&i| {
                    let c = &self.cells[i];
                    c.damaged && bounds(c) && c.coins >= coins && c.frames <= frames
                });
            }
        }
        let (healthy, dam) = self.find_tiers(key);
        if !damaged {
            healthy.is_none_or(|h| frames < self.cells[h].frames)
        } else {
            if healthy.is_some_and(|h| self.cells[h].frames <= frames) {
                return false;
            }
            dam.is_none_or(|d| frames < self.cells[d].frames)
        }
    }

    /// Enforces the bounded Pareto frontier width (`COIN_PARETO_MAX`) among active
    /// cells of `tier` (`damaged`) in `key`'s base bucket, always preserving the
    /// `min_frames` and `max_coins` endpoints and thinning interior points with the
    /// smallest coin gap. Victims stay as tombstones (`Cell::thinned`). Never thins
    /// `trial_best`, which no remaining cell dominates.
    fn thin_coin_pareto(&mut self, key: &[Entry], damaged: bool) {
        let mut active: Vec<usize> = self
            .find_pareto_bucket(key)
            .into_iter()
            .filter(|&i| self.cells[i].damaged == damaged && !self.cells[i].dominated)
            .collect();
        if active.len() <= COIN_PARETO_MAX {
            return;
        }
        active.sort_by_key(|&i| (self.cells[i].coins, self.cells[i].frames));
        while active.len() > COIN_PARETO_MAX {
            let mut drop_pos = 1usize;
            let mut min_gap = i32::MAX;
            for pos in 1..active.len() - 1 {
                if self.trial_best == Some(active[pos]) {
                    continue;
                }
                let prev_c = self.cells[active[pos - 1]].coins as i32;
                let next_c = self.cells[active[pos + 1]].coins as i32;
                let gap = next_c - prev_c;
                if gap < min_gap {
                    min_gap = gap;
                    drop_pos = pos;
                }
            }
            let victim = active.remove(drop_pos);
            let c = &mut self.cells[victim];
            c.dominated = true;
            c.thinned = true;
            self.pending_free.push(c.node);
            self.dirty_gpu.push(victim as u32);
            // The workers' index keeps the point as a bound, like `wanted_tier` here.
            if let Some(sb) = &self.striped {
                let c = &self.cells[victim];
                sb.record_cell(&c.key, c.frames, c.coins, c.damaged);
            }
        }
    }

    /// Whether a healthy state with `key` at `frames` would be new or better.
    pub fn wanted(&self, key: &[Entry], frames: u32) -> bool {
        self.wanted_tier(key, frames, false)
    }

    /// The fewest frames of a cell with an entry from any objective in `ids`.
    pub fn best_in(&self, ids: std::ops::Range<usize>) -> Option<u32> {
        let b = self.best.get(ids)?.iter().copied().min()?;
        (b != u32::MAX).then_some(b)
    }

    fn note_best(&mut self, i: usize) {
        let (key, frames) = (&self.cells[i].key, self.cells[i].frames);
        for &(o, _, _) in key.iter() {
            if let Some(b) = self.best.get_mut(o as usize) {
                *b = (*b).min(frames);
            }
        }
    }

    #[allow(clippy::too_many_arguments)]
    fn add_cell(
        &mut self,
        key: Box<[Entry]>,
        node: u32,
        frames: u32,
        a0: f32,
        b0: f32,
        group: u16,
        busy: bool,
        pos: [i16; 3],
        wedges: u8,
        lava_boost: bool,
        star_set: u32,
        caps: u8,
        ttc_speed: u8,
        act: u8,
        rng_seed: u16,
        gt_mod64: u8,
        fight_phase: Option<crate::speed::FightPhase>,
    ) -> usize {
        let i = self.cells.len();
        let h = self.key_hash_bucket(&key);
        let coins = self.key_coins(&key);
        let damaged = is_damaged_tier(busy, wedges, lava_boost);
        let group = group.min(self.groups.len() as u16 - 1);
        let pos_f = [pos[0] as f32, pos[1] as f32, pos[2] as f32];
        let keys_u8 = key.iter().find(|e| e.0 == 0 && e.1 == 1).map_or(0, |e| e.2.clamp(0, 255) as u8);
        let (alt_bonus, progress_lane_bin) = self
            .stage_progresses
            .get(group as usize)
            .and_then(|p| p.as_ref())
            .map_or((0, None), |p| p.eval_with_spline(pos_f, keys_u8, lava_boost, resolve_stage_spline));
        let mut sig = self.lane_sig(&key);
        if let Some(bin) = progress_lane_bin {
            sig ^= (bin as u64).wrapping_add(1).wrapping_mul(0x9e37_79b9_7f4a_7c15);
        }
        self.index
            .entry(h)
            .and_modify(|s| match s {
                Slot::One(j) => *s = Slot::Many(vec![*j, i as u32]),
                Slot::Many(v) => v.push(i as u32),
            })
            .or_insert(Slot::One(i as u32));
        self.cells.push(Cell {
            key,
            node,
            frames,
            visits: 0.0,
            succ: 0.0,
            a0,
            b0,
            group,
            busy,
            pos,
            lane: 0,
            wedges,
            lava_boost,
            damaged,
            dominated: false,
            coins,
            star_set,
            caps,
            ttc_speed,
            act,
            rng_seed,
            gt_mod64,
            fight_phase,
            stage_prog: 0,
            pressed: false,
            thinned: false,
            snaps: 0.0,
        });
        if self.trial_from > 0 {
            if self.window_from != self.trial_from {
                self.window_from = self.trial_from;
                self.window_cells.clear();
            }
            if frames >= self.trial_from {
                self.window_cells.push(i as u32);
            }
        }
        let (ky, st) = crate::speed::progress(&self.cells[i]);
        let mut lv_ar = 0i32;
        let mut rc = 0i32;
        let mut coins_bucket = 0i32;
        let mut ddd = 0i32;
        let mut near_star_bonus = 0i32;
        let mut boss_bonus = 0i32;
        let mut switch_bonus = 0i32;
        let mut count_bonus = 0i32;
        let mut speed_bonus = 0;
        let mut site_bonus = 0;
        let coin_pareto = self.coin_pareto_val(&self.cells[i].key);
        let pre_100c = coin_pareto.is_some_and(|c| c < 100);
        for e in self.cells[i].key.iter() {
            if e.0 == 0 {
                match e.1 {
                    0 => lv_ar = e.2,
                    4 => rc = e.2,
                    6 => ddd = e.2,
                    251 if e.2 == 7 => switch_bonus = switch_bonus.max(35),
                    _ => {}
                }
            } else {
                if self.stage_ids.get(e.0 as usize).copied().unwrap_or(false) {
                    match e.1 {
                        4 => rc = rc.max(e.2),
                        5 => coins_bucket = coins_bucket.max(e.2),
                        9 => coins_bucket = coins_bucket.max(e.2 / 10),
                        _ => {}
                    }
                } else if e.1 == 4 && e.2 >= 1 && self.lens_ids.get(e.0 as usize).copied().unwrap_or(false) {
                    // Lens `payoff` field (e.g. BLJ hyperspeed >= 90): top priority Milestone Lane,
                    // capped to 15 in pre-100c `key_coin_pareto` stages so 0c Lenses don't starve 15c..95c lanes.
                    switch_bonus = switch_bonus.max(if pre_100c { 15 } else { 55 });
                } else if e.1 == 1 && e.2 <= 2 && self.star_collect_ids.get(e.0 as usize).copied().unwrap_or(false) {
                    if !pre_100c {
                        near_star_bonus = near_star_bonus.max(40 - e.2 * 5);
                    }
                } else if self.busy_ids.get(e.0 as usize).copied().unwrap_or(false) && e.1 == 0 && e.2 == 7 {
                    // `ACT_IN_CANNON`: dedicated Milestone Lane priority so Mario immediately fires!
                    switch_bonus = switch_bonus.max(35);
                } else if self.switch_ids.get(e.0 as usize).copied().unwrap_or(false) && e.1 == 2 && e.2 >= 1 {
                    switch_bonus = switch_bonus.max(30);
                } else if self.boss_ids.get(e.0 as usize).copied().unwrap_or(false) {
                    if e.1 == 4 {
                        // Boss HP: 0 (defeated!) > 1 > 2 > 3
                        match e.2 {
                            0 => boss_bonus = boss_bonus.max(35),
                            1 => boss_bonus = boss_bonus.max(16),
                            2 => boss_bonus = boss_bonus.max(8),
                            _ => {}
                        }
                    } else if e.1 == 10 && e.2 > 0 {
                        // Bowser Key / Grand Star spawned!
                        boss_bonus = boss_bonus.max(45);
                    }
                } else if e.1 == 0 {
                    // A site breaks ties within a tier. Exit states outrank
                    // even tier 15, regardless of pyramid or compass direction.
                    match self.lane_roles.get(e.0 as usize) {
                        Some(LaneRole::SpeedTier) => speed_bonus = speed_bonus.max(5 * e.2),
                        Some(LaneRole::SquishSite) => site_bonus = 1,
                        Some(LaneRole::DryExit) => speed_bonus = speed_bonus.max(80 + 5 * e.2),
                        _ => {}
                    }
                    if let Some(max_c) = self.object_count_max.get(e.0 as usize).copied().flatten() {
                        if !pre_100c {
                            count_bonus = count_bonus.max((max_c - e.2).clamp(0, max_c) * 10);
                        }
                    } else if let Some(max_hp) = self.hp_boss_max.get(e.0 as usize).copied().flatten() {
                        boss_bonus = boss_bonus.max((max_hp - e.2).clamp(0, max_hp) * 10);
                    }
                }
            }
        }
        let lv = lv_ar >> 8;
        let area = lv_ar & 0xFF;
        let keys_i = ky.unwrap_or(0) as i32;
        let stars_i = st.unwrap_or(0) as i32;
        // Forward-stage tiebreak: prefer explicit `Stage.stage_bonus` from the Atlas!
        // (For ending-credits bonuses >= 1000, require `busy` so walking out the castle
        // front door at 16* never mimics the ending cutscene.)
        let atlas_stage_bonus = self
            .stage_bonuses
            .get(group as usize)
            .copied()
            .flatten()
            .map(|b| if b >= 1000 && !busy { 0 } else { b });
        let route_stage_bonus = if let Some(b) = atlas_stage_bonus {
            b
        } else if keys_i >= 2 {
            let save_bits = self.cells[i].key.iter().find(|e| e.0 == 0 && e.1 == 7).map_or(0, |e| e.2);
            match (lv, area) {
                // Only `busy` ending/credits cutscenes on L16 (or L9/L24/L12) after Bowser 3
                // count as ending; controllable L16 is just walking out the castle front door!
                (16, _) if stars_i >= 16 && crate::speed::is_peach_ending(16, area as u8, busy, pos) => 5000,
                (34, _) => 14,
                (21, _) => 10,
                (6, 2) => 6,
                (6, 1) if (save_bits & 128) != 0 => 5,
                (6, 1) => 4,
                (6, 3) if pos[0] < 300 => 2,
                (19, _) => 1,
                _ => 0,
            }
        } else if keys_i == 1 && ddd >= 1 {
            match lv {
                33 => 8,
                19 => 4,
                _ => 0,
            }
        } else if keys_i == 1 && stars_i >= 15 && ddd == 0 {
            match (lv, area) {
                (23, 2) => 6,
                (23, 1) => 3,
                (6, 3) => 1,
                _ => 0,
            }
        } else if keys_i == 1 && stars_i >= 8 && stars_i < 15 {
            match (lv, area) {
                (22, 1) | (8, 1) | (7, 1) | (6, 3) => 2,
                _ => 0,
            }
        } else if keys_i == 0 && stars_i >= 9 {
            let save_bits = self.cells[i].key.iter().find(|e| e.0 == 0 && e.1 == 7).map_or(0, |e| e.2);
            let dx = pos[0] as f32 + 2652.0;
            let dz = pos[2] as f32 + 1463.0;
            let along = -(dx + dz) * 0.7071;
            let across = (dx - dz) * 0.7071;
            let in_bitdw_hall = along > 150.0 && across.abs() < 600.0 && pos[1] > 400;
            match (lv, area) {
                (30, _) => 14,
                (17, _) => 10,
                (6, 1) if in_bitdw_hall => 6,
                (6, 1) if (save_bits & 16384) != 0 => 3,
                _ => 0,
            }
        } else if keys_i == 0 && stars_i == 0 {
            let dx = pos[0] as f32 + 2652.0;
            let dz = pos[2] as f32 + 1463.0;
            let along = -(dx + dz) * 0.7071;
            let across = (dx - dz) * 0.7071;
            let in_bitdw_hall = along > 150.0 && across.abs() < 600.0 && pos[1] > 400;
            match (lv, area) {
                (30, _) => 14,
                (17, _) => 10,
                (6, 1) if in_bitdw_hall => 6,
                (9, _) => 4,
                (6, 1) => 2,
                _ => 0,
            }
        } else {
            0
        };
        let bowser_course = matches!(lv, 17 | 19 | 21);
        let rc_bonus = if bowser_course && atlas_stage_bonus.is_none() {
            0
        } else {
            rc.clamp(0, 8) * 5
        };
        let coins_bonus = match coin_pareto {
            Some(c) => (c as i32 / 5).clamp(0, 20) * 6,
            None => coins_bucket.clamp(0, 10) * 4,
        };
        let eff_stars = if atlas_stage_bonus.is_none() && keys_i == 1 && ddd == 0 {
            stars_i.min(15)
        } else {
            stars_i
        };
        let policy_prog = self.route_policy.as_ref().and_then(|policy| {
            let c = &self.cells[i];
            let sb = self.cell_star_bits(c);
            let port = Self::port_state_from_parts(
                lv_ar as u32,
                c.caps,
                keys_i.max(0) as u8,
                ddd != 0,
                c.ttc_speed,
                c.gt_mod64,
                c.rng_seed,
                stars_i.max(0) as u16,
                sb,
            );
            policy.route_progress(&port)
        });
        // A `RoutePolicy` score replaces the packed one for every cell of the run.
        let stage_prog = policy_prog
            .map_or_else(|| pack_stage_prog(keys_i, eff_stars, ddd, route_stage_bonus), i64::from);
        self.cells[i].stage_prog = stage_prog;
        // Holding an object is NOT part of the sum: letting go is how throws and clips
        // succeed, so it must not look like a regression (`lane_sig` separates the lanes).
        let sub_prog = rc_bonus + coins_bonus + near_star_bonus + boss_bonus + switch_bonus + count_bonus
            + alt_bonus.max(speed_bonus + site_bonus);
        let g = &mut self.groups[group as usize];
        g.cells.push(i as u32);
        g.best_frames = g.best_frames.min(frames);
        // Only controllable (`!busy`) states advance a Stage's frontier progress:
        // star-dance exit frames inside a course must not let a finished course
        // outrank the hub (`Lobby`/`Basement`) at `stars + 1`!
        let eff_prog = if busy { BUSY_PROG } else { stage_prog };
        if !busy && stage_prog > g.max_prog {
            g.max_prog = stage_prog;
            // Fresh Beta posterior & novelty at the new star/key milestone so
            // hub Stages (Lobby_1to7, Basement_Pre15) never freeze from stale
            // visit counts accumulated at earlier star counts!
            g.visits = 0.0;
            g.succ = 0.0;
        }
        if !busy && stage_prog > self.global_max_prog {
            self.global_max_prog = stage_prog;
        }
        let lane_id = *g.lane_map.entry(sig).or_insert_with(|| {
            let id = g.lanes.len() as u32;
            g.lanes.push(Lane::new(eff_prog, sub_prog));
            id
        });
        g.lanes[lane_id as usize].cells.push(i as u32);
        if !busy && stage_prog > g.lanes[lane_id as usize].prog {
            g.lanes[lane_id as usize].prog = stage_prog;
        }
        if !busy && sub_prog > g.lanes[lane_id as usize].sub_prog {
            g.lanes[lane_id as usize].sub_prog = sub_prog;
        }
        self.cells[i].lane = lane_id;
        self.dirty_gpu.push(i as u32);
        self.queue_busy(i);
        self.note_best(i);
        i
    }

    /// Queues a new or replaced `busy` cell at or ahead of the frontier (star dance,
    /// save menu, key grab, unlock dialog, door cutscene, Bowser 3 ending) so
    /// PressThrough completes it. A full queue first drops finished entries, then
    /// the one with the lowest `stage_prog`.
    fn queue_busy(&mut self, i: usize) {
        let prog = self.cells[i].stage_prog;
        if !self.cells[i].busy || prog < self.global_max_prog || self.pending_busy.contains(&(i as u32)) {
            return;
        }
        if self.pending_busy.len() >= PENDING_BUSY_MAX {
            let mut queue = std::mem::take(&mut self.pending_busy);
            queue.retain(|&bi| {
                let c = &self.cells[bi as usize];
                c.busy && !c.pressed && !c.dominated && self.in_search_window(c.frames, 0, 0)
            });
            if queue.len() >= PENDING_BUSY_MAX {
                let (pos, low) = (queue.iter().enumerate())
                    .map(|(pos, &bi)| (pos, self.cells[bi as usize].stage_prog))
                    .min_by_key(|&(_, p)| p)
                    .unwrap();
                if low <= prog {
                    queue.remove(pos);
                }
            }
            self.pending_busy = queue;
            if self.pending_busy.len() >= PENDING_BUSY_MAX {
                return;
            }
        }
        self.pending_busy.push(i as u32);
    }

    /// The furthest queued `busy` cell that still needs a press-through and may be
    /// expanded: not dominated, in the search window, not a trial goal already, and
    /// not being pressed by another worker. The newest wins ties.
    fn next_pending_busy(&self, from: u32, to: u32) -> Option<usize> {
        let mut best: Option<(usize, i64)> = None;
        for &bi in self.pending_busy.iter().rev() {
            let c = &self.cells[bi as usize];
            if c.busy
                && !c.pressed
                && !self.in_flight_busy.contains(&bi)
                && best.is_none_or(|(_, p)| c.stage_prog > p)
                && self.expandable(c, from, to)
            {
                best = Some((bi as usize, c.stage_prog));
            }
        }
        best.map(|(i, _)| i)
    }

    /// Whether an expansion may start from `c`: not dominated, inside the search
    /// window, and not a trial goal already.
    fn expandable(&self, c: &Cell, from: u32, to: u32) -> bool {
        !c.dominated
            && self.in_search_window(c.frames, from, to)
            && !self.trial_goal.is_some_and(|tg| {
                tg.met_cell(&c.key, c.busy, c.pos, &self.cell_star_bits(c), c.coins, c.rng_seed, c.gt_mod64)
            })
    }

    /// A worker starts (`true`) or ends pressing through the busy cell `i`.
    pub(crate) fn set_in_flight_busy(&mut self, i: u32, on: bool) {
        if on {
            self.in_flight_busy.insert(i);
        } else {
            self.in_flight_busy.remove(&i);
        }
    }

    #[cfg(test)]
    pub(crate) fn has_in_flight_busy(&self) -> bool {
        !self.in_flight_busy.is_empty()
    }

    /// Forgets every in-flight press (no worker is running).
    pub(crate) fn clear_in_flight_busy(&mut self) {
        self.in_flight_busy.clear();
    }

    pub(crate) fn push_node(&mut self, f: &mut Found, frames: u32, parent: usize, inputs: &[GamePad], entered: bool) -> u32 {
        let node = self.nodes.len() as u32;
        let entry = if entered { node } else { self.nodes[parent].entry };
        let (base, replay) = match f.save.take() {
            Some(save) => {
                self.put_save(node, save);
                (node, 0)
            }
            None => {
                let (b, r) = (self.nodes[parent].base, self.nodes[parent].replay);
                self.nodes[b as usize].users += 1;
                (b, r + inputs.len() as u32)
            }
        };
        let start = self.inputs.len() as u64;
        self.inputs.extend_from_slice(inputs);
        self.nodes.push(Node { parent: parent as i32, start, len: inputs.len() as u32, base, replay, users: 0, zone: f.zone, entry, frames, coin_sig: f.coin_sig, area_mask: f.area_mask, coins_at_end: f.coins, rng_seed: f.rng_seed });
        if let Some(k) = self.kids.as_mut() {
            k.push(Vec::new());
            k[parent].push(node);
        }
        if entered {
            self.entries.entry(f.zone).or_default().push(node);
        }
        node
    }

    /// Attaches (or clears) a decoupled [`crate::segment::RoutePolicy`] hook on this archive.
    pub fn set_route_policy(&mut self, policy: Option<Arc<dyn crate::segment::RoutePolicy>>) {
        self.route_policy = policy;
    }

    /// Builds a lightweight [`crate::segment::PortState`] snapshot from a cell's fields
    /// for `RoutePolicy::admits_port` / `RoutePolicy::route_progress`.
    fn port_state_from_parts(
        zone: u32,
        caps: u8,
        keys: u8,
        ddd_sub: bool,
        ttc_speed: u8,
        gt_mod64: u8,
        rng_seed: u16,
        star_count: u16,
        star_bits: [u8; 26],
    ) -> crate::segment::PortState {
        crate::segment::PortState {
            zone,
            exit_from_level: 0,
            port_key: crate::segment::PortKey::empty(),
            boundary_key: Vec::new(),
            caps,
            keys,
            ddd_sub,
            ttc_speed,
            water_step: 0,
            gt_mod64: gt_mod64 & 63,
            rng_seed,
            rng_known: true,
            star_count,
            star_bits,
        }
    }

    /// Returns `true` iff the attached `RoutePolicy` (if any) admits `f`.
    fn route_policy_admits(&self, f: &Found) -> bool {
        let Some(policy) = &self.route_policy else {
            return true;
        };
        let (ky, st) = {
            let mut ky = 0u8;
            let mut st = 0u16;
            for e in &f.key {
                if e.0 == 0 {
                    if e.1 == 1 {
                        ky = e.2.max(0) as u8;
                    } else if e.1 == 2 {
                        st = e.2.max(0) as u16;
                    }
                }
            }
            (ky, st)
        };
        let ddd_sub = (f.star_bits[8] & 1) != 0;
        let port = Self::port_state_from_parts(
            f.zone,
            f.caps,
            ky,
            ddd_sub,
            f.ttc_speed,
            f.gt_mod64,
            f.rng_seed,
            st,
            f.star_bits,
        );
        policy.admits_port(&port)
    }

    /// Tags `key` with `(0, ROOT_TRIAL_REQ_STARS, 1)` whenever `self.trial_goal`
    /// pins specific `req_stars` bitmasks and `star_bits` satisfies all of them.
    /// Guarantees wrong-star cells (`TTM=0x21`) NEVER share a bucket with or evict
    /// required-star cells (`TTM=0x03`) even when `Root.key_course_stars` is false.
    pub fn tag_trial_req_key(&self, key: &mut Vec<Entry>, star_bits: &[u8; 26]) {
        use objective_scattershot::objectives::progress::ROOT_TRIAL_REQ_STARS;
        if let Some(req_stars) = self.trial_goal.and_then(|tg| tg.required_star_bits())
            && crate::config::req_stars_satisfied(&req_stars, star_bits)
            && key.first().is_some_and(|e| e.0 == 0)
            && !key.iter().any(|e| e.0 == 0 && e.1 == ROOT_TRIAL_REQ_STARS)
        {
            key.push((0, ROOT_TRIAL_REQ_STARS, 1));
        }
    }

    /// Remaining freefall landing frames emitted by `Busy` when Mario is mid-air in
    /// `ACT_FALL_AFTER_STAR_GRAB` (`busy == 6`, field 2 `fall_frames`), or `0` otherwise.
    /// Added to `c.frames` for trial ranking & `trial_cap` so an earlier high-altitude grab
    /// never beats or prunes a slightly later lower-Y grab that starts the star dance earlier!
    pub fn star_fall_penalty(&self, key: &[Entry]) -> u32 {
        for &(id, f, v) in key {
            if f == 0 && v == 6 && self.busy_ids.get(id as usize).copied().unwrap_or(false) {
                return key
                    .iter()
                    .find_map(|&(id2, f2, v2)| (id2 == id && f2 == 2 && v2 > 0).then_some(v2 as u32))
                    .unwrap_or(0);
            }
            if id == 0 && f == 251 && v == 6 {
                return key
                    .iter()
                    .find_map(|&(id2, f2, v2)| (id2 == 0 && f2 == 254 && v2 > 0).then_some(v2 as u32))
                    .unwrap_or(0);
            }
        }
        0
    }

    /// Updates `self.trial_best` / `self.trial_cap` after inserting or replacing cell `i`,
    /// and defensively re-scans if an in-place replacement ever invalidated `trial_best`.
    fn maybe_update_trial_best(&mut self, i: usize) {
        let Some(tg) = self.trial_goal else {
            return;
        };
        let c = &self.cells[i];
        let frames = c.frames;
        let eff_frames = frames.saturating_add(self.star_fall_penalty(&c.key));
        let met = tg.met_cell(&c.key, c.busy, c.pos, &self.cell_star_bits(c), c.coins, c.rng_seed, c.gt_mod64);
        if met && frames >= self.trial_from && eff_frames < self.trial_cap {
            self.trial_cap = eff_frames;
            self.trial_best = Some(i);
        } else if self.trial_best == Some(i) && !met {
            // Defensive invariant: never leave trial_best pointing at a non-matching cell.
            let best = self
                .cells
                .iter()
                .enumerate()
                .filter(|(_, cell)| {
                    !cell.dominated
                        && cell.frames >= self.trial_from
                        && tg.met_cell(&cell.key, cell.busy, cell.pos, &self.cell_star_bits(cell), cell.coins, cell.rng_seed, cell.gt_mod64)
                })
                .min_by_key(|(_, cell)| cell.frames.saturating_add(self.star_fall_penalty(&cell.key)))
                .map(|(idx, cell)| (idx, cell.frames.saturating_add(self.star_fall_penalty(&cell.key))));
            match best {
                Some((idx, f)) => {
                    self.trial_best = Some(idx);
                    self.trial_cap = f;
                }
                None => {
                    self.trial_best = None;
                    self.trial_cap = u32::MAX;
                }
            }
        }
        if let Some(sb) = &self.striped {
            sb.sync_trial_cap(self.trial_cap);
        }
    }

    /// Returns the fastest cell satisfying `self.trial_goal` (verifying `self.trial_best`
    /// still matches `req_stars` / `met_cell` and falling back to scanning `self.cells`).
    pub fn verified_trial_best(&self) -> Option<usize> {
        let Some(tg) = self.trial_goal else {
            return self.trial_best;
        };
        if let Some(tb) = self.trial_best {
            let c = &self.cells[tb];
            if !c.dominated
                && c.frames >= self.trial_from
                && tg.met_cell(&c.key, c.busy, c.pos, &self.cell_star_bits(c), c.coins, c.rng_seed, c.gt_mod64)
            {
                return Some(tb);
            }
        }
        self.cells
            .iter()
            .enumerate()
            .filter(|(_, c)| {
                !c.dominated
                    && c.frames >= self.trial_from
                    && tg.met_cell(&c.key, c.busy, c.pos, &self.cell_star_bits(c), c.coins, c.rng_seed, c.gt_mod64)
            })
            .min_by_key(|(_, c)| c.frames.saturating_add(self.star_fall_penalty(&c.key)))
            .map(|(i, _)| i)
    }

    /// Adds a cell or replaces a slower one, as a new node under `parent` with
    /// `inputs`. Returns the cell's index if it changed, and whether it is new.
    pub fn insert(&mut self, f: Found, frames: u32, parent: usize, inputs: &[GamePad], entered: bool) -> Option<(usize, bool)> {
        let riding = f.riding_harvest.then_some(f.coins);
        let (i, added) = self.insert_cell(f, frames, parent, inputs, entered)?;
        if let Some(coins) = riding {
            self.riding_cells.insert(i as u32, coins);
        } else if !added && !self.riding_cells.is_empty() {
            // A faster replacement can dismount without changing this key.
            self.riding_cells.remove(&(i as u32));
        }
        Some((i, added))
    }

    /// Number of cells whose current representative is a productive rider.
    pub fn riding_harvest_cells(&self) -> usize {
        self.riding_cells.len()
    }

    /// Keep one quarter of draws uniform across all eligible riders. Otherwise
    /// run the Thompson tournament within 12 coins of the live frontier.
    pub fn select_riding_harvest(&self, rng: &mut impl Rng, k: usize, from: u32, to: u32) -> Option<usize> {
        let mut max_coins = i16::MIN;
        let mut eligible = Vec::new();
        for (&idx, &coins) in &self.riding_cells {
            let i = idx as usize;
            let Some(c) = self.cells.get(i) else { continue };
            if c.dominated
                || !self.in_search_window(c.frames, from, to)
                || self.trial_goal.is_some_and(|tg| tg.met_cell(&c.key, c.busy, c.pos, &self.cell_star_bits(c), coins, c.rng_seed, c.gt_mod64))
            {
                continue;
            }
            max_coins = max_coins.max(coins);
            eligible.push((idx, coins));
        }
        if eligible.is_empty() {
            return None;
        }
        if rng.random_bool(0.25) {
            return Some(eligible[rng.random_range(0..eligible.len())].0 as usize);
        }
        // The maximum came from this pool, so at least one rider survives.
        eligible.retain(|&(_, coins)| coins >= max_coins.saturating_sub(12));
        let mut best: Option<(usize, f32)> = None;
        for _ in 0..k.clamp(1, 64) {
            let i = eligible[rng.random_range(0..eligible.len())].0 as usize;
            let s = self.cells[i].sample(rng);
            if best.is_none_or(|(_, bs)| s > bs) {
                best = Some((i, s));
            }
        }
        best.map(|(i, _)| i)
    }

    /// Prior of cell `i` from the lane it is IN (not the lane it was reached from:
    /// crossing into a new lane must not inherit the old one's saturated rate).
    fn set_lane_prior(&mut self, i: usize, riding: bool) {
        let m = self.lane_base_rate(self.cells[i].group as usize, self.cells[i].lane as usize);
        let c = &mut self.cells[i];
        (c.a0, c.b0) = cell_prior(m, riding);
    }

    fn insert_cell(&mut self, mut f: Found, frames: u32, parent: usize, inputs: &[GamePad], entered: bool) -> Option<(usize, bool)> {
        self.tag_trial_req_key(&mut f.key, &f.star_bits);
        if !self.route_policy_admits(&f) {
            return None;
        }
        if let Some(mut ports) = self.ports.take() {
            if let Err(err) = ports.touch_key(self, &f.key) {
                self.cold_error.get_or_insert(err);
            }
            self.ports = Some(ports);
        }
        let damaged = is_damaged_tier(f.busy, f.wedges, f.lava_boost);
        let entry_frames = if entered { frames } else { self.entry_frames(parent) };
        if !self.admits_time(f.group, frames, entry_frames) || !self.wanted_tier(&f.key, frames, damaged) {
            return None;
        }
        let node = self.push_node(&mut f, frames, parent, inputs, entered);
        let riding = f.riding_harvest;
        // Unknown lane until the cell is in it: see `set_lane_prior`.
        let (a0, b0) = cell_prior(LANE_RATE_UNKNOWN, riding);
        if let Some(coins) = self.coin_pareto_val(&f.key) {
            let bucket = self.find_pareto_bucket(&f.key);
            let mut same_coin_idx = None;
            for &bi in &bucket {
                let c = &mut self.cells[bi];
                if !damaged && c.damaged && c.coins <= coins && c.frames >= frames {
                    if !c.dominated {
                        c.dominated = true;
                        self.pending_free.push(c.node);
                        self.dirty_gpu.push(bi as u32);
                    }
                } else if c.damaged == damaged {
                    if c.coins == coins {
                        same_coin_idx = Some(bi);
                    } else if c.coins <= coins && c.frames >= frames && !c.dominated {
                        c.dominated = true;
                        self.pending_free.push(c.node);
                        self.dirty_gpu.push(bi as u32);
                    }
                }
            }
            if let Some(i) = same_coin_idx {
                self.record_backup(i, node);
                let star_set = self.intern_star_bits(f.star_bits);
                let c = &mut self.cells[i];
                debug_assert!(frames < c.frames, "a replacement must be faster: {frames} vs {}", c.frames);
                let old = std::mem::replace(&mut c.node, node);
                (c.frames, c.pos, c.busy) = (frames, f.pos, f.busy);
                (c.wedges, c.lava_boost, c.dominated, c.coins) = (f.wedges, f.lava_boost, false, coins);
                (c.thinned, c.pressed) = (false, false);
                (c.star_set, c.caps, c.ttc_speed, c.act, c.rng_seed, c.gt_mod64) = (star_set, f.caps, f.ttc_speed, f.act, f.rng_seed, f.gt_mod64);
                c.fight_phase = f.fight_phase;
                c.visits *= RESET;
                c.succ *= RESET;
                c.snaps *= RESET;
                self.set_lane_prior(i, riding);
                self.queue_busy(i);
                self.dirty_gpu.push(i as u32);
                self.pending_free.push(old);
                self.replaced += 1;
                if self.track {
                    self.log.push((i as u32, old));
                }
                let g = &mut self.groups[self.cells[i].group as usize];
                g.best_frames = g.best_frames.min(frames);
                self.note_best(i);
                // Before thinning, which spares `trial_best`.
                self.maybe_update_trial_best(i);
                self.thin_coin_pareto(&f.key, damaged);
                if let Some(sb) = &self.striped {
                    sb.record_cell(&self.cells[i].key, frames, coins, damaged);
                }
                return Some((i, false));
            }
            let key_copy = f.key.clone();
            let star_set = self.intern_star_bits(f.star_bits);
            let added = self.add_cell(f.key.into(), node, frames, a0, b0, f.group, f.busy, f.pos, f.wedges, f.lava_boost, star_set, f.caps, f.ttc_speed, f.act, f.rng_seed, f.gt_mod64, f.fight_phase);
            self.set_lane_prior(added, riding);
            self.maybe_update_trial_best(added);
            self.thin_coin_pareto(&key_copy, damaged);
            if let Some(sb) = &self.striped {
                sb.record_cell(&self.cells[added].key, frames, coins, damaged);
            }
            if self.track {
                self.log.push((added as u32, u32::MAX));
            }
            return Some((added, true));
        }
        let (healthy_idx, damaged_idx) = self.find_tiers(&f.key);
        if !damaged
            && let Some(d) = damaged_idx
            && self.cells[d].frames >= frames
            && !self.cells[d].dominated
        {
            // A healthy state at `<= damaged.frames` strictly Pareto-dominates the damaged tier.
            self.cells[d].dominated = true;
            self.pending_free.push(self.cells[d].node);
            self.dirty_gpu.push(d as u32);
        }
        let existing = if damaged { damaged_idx } else { healthy_idx };
        if let Some(i) = existing {
            self.record_backup(i, node);
            let star_set = self.intern_star_bits(f.star_bits);
            let c = &mut self.cells[i];
            debug_assert!(frames < c.frames, "a replacement must be faster: {frames} vs {}", c.frames);
            let old = std::mem::replace(&mut c.node, node);
            (c.frames, c.pos, c.busy) = (frames, f.pos, f.busy);
            (c.wedges, c.lava_boost, c.dominated) = (f.wedges, f.lava_boost, false);
            (c.thinned, c.pressed) = (false, false);
            (c.star_set, c.caps, c.ttc_speed, c.act, c.rng_seed, c.gt_mod64) = (star_set, f.caps, f.ttc_speed, f.act, f.rng_seed, f.gt_mod64);
            c.fight_phase = f.fight_phase;
            c.visits *= RESET;
            c.succ *= RESET;
            c.snaps *= RESET;
            self.set_lane_prior(i, riding);
            self.queue_busy(i);
            self.dirty_gpu.push(i as u32);
            self.pending_free.push(old);
            self.replaced += 1;
            if self.track {
                self.log.push((i as u32, old));
            }
            let g = &mut self.groups[self.cells[i].group as usize];
            g.best_frames = g.best_frames.min(frames);
            self.note_best(i);
            self.maybe_update_trial_best(i);
            if let Some(sb) = &self.striped {
                sb.record_cell(&self.cells[i].key, frames, self.cells[i].coins, damaged);
            }
            return Some((i, false));
        }
        let star_set = self.intern_star_bits(f.star_bits);
        let added = self.add_cell(f.key.into(), node, frames, a0, b0, f.group, f.busy, f.pos, f.wedges, f.lava_boost, star_set, f.caps, f.ttc_speed, f.act, f.rng_seed, f.gt_mod64, f.fight_phase);
        self.set_lane_prior(added, riding);
        self.maybe_update_trial_best(added);
        if let Some(sb) = &self.striped {
            sb.record_cell(&self.cells[added].key, frames, self.cells[added].coins, damaged);
        }
        if self.track {
            self.log.push((added as u32, u32::MAX));
        }
        Some((added, true))
    }

    /// Adds a rollout's states, each node chained under the previous one kept,
    /// and credits its source: the cell succeeds if the rollout added or
    /// improved any cell but itself; its group if it added a cell in the group
    /// or a later one (improvements don't count there).
    pub fn merge(&mut self, r: Rollout) -> Merged {
        let src = r.src;
        match self.merge_part(r) {
            Some(m) => {
                self.credit(src, &m);
                m
            }
            None => Merged::default(),
        }
    }

    /// Atomically ingests a multi-part expansion (e.g. a GA winner plus its
    /// deduplicated last-generation ends) from a single `(src, expected_node)`
    /// snapshot:
    ///
    /// - Staleness is validated ONCE across ALL parts before any archive
    ///   mutation occurs (if stale, returns `None` with zero state modified).
    /// - Once admitted, ALL parts commit even if part 0 self-improves
    ///   `cells[src]`, preventing partial-batch drops or lost credit.
    /// - Credits `src` ONCE for the combined batch result.
    pub fn merge_batch(&mut self, src: usize, parts: Vec<Rollout>) -> Option<Merged> {
        self.merge_batch_inner(src, src, parts, true, true)
    }

    /// Like [`Archive::merge_batch`], but for GA-fallback pellets (0 eligible
    /// directives): still admits all discovered/improved cells and credits real
    /// milestone advances, without letting empty-space fallback novelty inflate
    /// the source lane's Thompson posterior above directive-bearing Lens lanes.
    pub fn merge_batch_fallback(&mut self, src: usize, parts: Vec<Rollout>) -> Option<Merged> {
        self.merge_batch_inner(src, src, parts, false, true)
    }

    /// [`Archive::merge_batch`] for an expansion that didn't simply run from the cell
    /// the selector picked:
    /// - `selected`: the cell Thompson sampling picked, which gets the visit and the
    ///   outcome. A directive snap may have run the expansion from another cell, `src`;
    ///   crediting that one would leave the sampled arm's posterior unchanged forever.
    /// - `detached`: the rollouts start at a node below `src` on purpose
    ///   (`ShellRejumpSeed`), so `node != cells[src].node` doesn't make them stale.
    pub(crate) fn merge_batch_for(&mut self, selected: usize, src: usize, parts: Vec<Rollout>, detached: bool) -> Option<Merged> {
        let m = self.merge_batch_inner(selected, src, parts, true, !detached)?;
        if selected != src {
            self.cells[src].snaps += 1.0;
        }
        Some(m)
    }

    fn merge_batch_inner(&mut self, selected: usize, src: usize, parts: Vec<Rollout>, lane_novelty: bool, at_cell: bool) -> Option<Merged> {
        if parts.is_empty() {
            let m = Merged::default();
            self.credit_inner(selected, &m, lane_novelty);
            return Some(m);
        }
        if self.drop_stale {
            let cur_node = self.cells[src].node as usize;
            if parts.iter().any(|p| p.src != src || (at_cell && p.node != cur_node)) {
                self.stale += 1;
                return None;
            }
        }
        let mut total = Merged::default();
        for r in parts {
            let m = self.merge_part_unchecked(r);
            total.add(&m);
        }
        self.credit_inner(selected, &total, lane_novelty);
        Some(total)
    }

    /// [`Archive::merge`] without the credit, for an expansion made of several
    /// rollouts from one source. None if the rollout is stale (its source cell
    /// was replaced earlier in the batch; dropped, no credit).
    pub fn merge_part(&mut self, r: Rollout) -> Option<Merged> {
        // The source cell was replaced by a faster state earlier in this batch:
        // the rollout started from the slower one, so what it found is mostly
        // slower too. Drop it, with no credit either way.
        if self.drop_stale && self.cells[r.src].node as usize != r.node {
            self.stale += 1;
            return None;
        }
        Some(self.merge_part_unchecked(r))
    }

    fn merge_part_unchecked(&mut self, r: Rollout) -> Merged {
        let (mut parent, mut start, mut entered) = (r.node, 0, false);
        let mut entry_frames = self.entry_frames(r.node);
        let src_group = self.cells[r.src].group as usize;
        let strict = self.lane_roles.get(src_group) == Some(&LaneRole::RareStage);
        // Snapshot before insertion can update the source lane's high water mark.
        let src_lane = self.cells[r.src].lane as usize;
        let src_sub = self.groups[src_group].lanes.get(src_lane).map_or(0, |l| l.sub_prog);
        let mut m = Merged::default();
        for f in r.found {
            let (frames, t) = (r.frames + f.t as u32 + 1, f.t);
            if f.entered {
                entry_frames = frames;
            }
            entered |= f.entered;
            if !self.admits_time(f.group, frames, entry_frames) {
                continue;
            }
            if let Some((i, added)) = self.insert(f, frames, parent, &r.inputs[start..=t], entered) {
                (parent, start, entered) = (self.nodes.len() - 1, t + 1, false);
                let src_cell = &self.cells[r.src];
                let dst_cell = &self.cells[i];
                // Prevent healthy cells (or higher-HP states) from farming novelty by taking
                // fresh damage, while still crediting (a) non-degrading progress from
                // already-damaged states (e.g. LLL Volcano entered at 5 wedges) and
                // (b) strict frame improvements (`!added`).
                let took_fresh_damage = dst_cell.damaged
                    && (!src_cell.damaged || dst_cell.wedges < src_cell.wedges);
                if !took_fresh_damage || !added {
                    m.changed += (i != r.src) as usize;
                    let g = dst_cell.group as usize;
                    if strict && g == src_group {
                        // credit_inner awards full cell, lane and group credit
                        // for either a new or improved higher milestone.
                        m.advanced |= !dst_cell.busy && !took_fresh_damage
                            && self.groups[g].lanes[dst_cell.lane as usize].sub_prog > src_sub;
                    }
                    if added {
                        m.added += 1;
                        m.advanced |= (!strict && g == src_group) || self.rank[g] > self.rank[src_group];
                    } else {
                        m.improved += 1;
                    }
                }
            }
        }
        m
    }

    /// Credits an expansion of `src` that did `m`: one visit, improvement-weighted
    /// success (1.0 for faster replacement or stage advance, 0.35/0.25 for pure
    /// sideways cell addition so spatial sprawl stops saturating Decile 9), and
    /// Discounted Thompson (`gamma = 0.985`) on `Group` & `Lane` once `visits >= 32`
    /// so non-stationary saturated lanes cool down automatically.
    pub fn credit(&mut self, src: usize, m: &Merged) {
        self.credit_inner(src, m, true);
    }

    fn credit_inner(&mut self, src: usize, m: &Merged, lane_novelty: bool) {
        const DISCOUNT: f32 = 0.985;
        const DISCOUNT_AT: f32 = 32.0;
        let src_group = self.cells[src].group as usize;
        let src_lane = self.cells[src].lane as usize;
        let cell_hit: f32 = if m.improved > 0 || m.advanced {
            1.0
        } else if m.changed > 0 {
            0.35
        } else {
            0.0
        };
        let lane_hit: f32 = if m.advanced {
            1.0
        } else if !lane_novelty {
            0.0
        } else if m.improved > 0 {
            1.0
        } else if m.changed > 0 {
            0.25
        } else {
            0.0
        };
        let c = &mut self.cells[src];
        c.visits += 1.0;
        c.succ += cell_hit;
        c.pressed |= c.busy;
        self.dirty_gpu.push(src as u32);
        let g = &mut self.groups[src_group];
        if g.visits >= DISCOUNT_AT {
            g.visits *= DISCOUNT;
            g.succ *= DISCOUNT;
        }
        g.visits += 1.0;
        g.succ += m.advanced as u8 as f32;
        if let Some(l) = g.lanes.get_mut(src_lane) {
            if l.visits >= DISCOUNT_AT {
                l.visits *= DISCOUNT;
                l.succ *= DISCOUNT;
            }
            l.visits += 1.0;
            l.succ += lane_hit;
        }
    }

    /// v129: Warm-start cell & Lane Thompson posteriors using the **median** `(p, visits)`
    /// across all old cells that condensed many-to-one into each new bucket (capped at
    /// `<= 16` effective visits so warm priors guide immediately without freezing out new
    /// atlas lenses or directives).
    pub(crate) fn apply_median_warm_posteriors(&mut self, samples: &HashMap<usize, Vec<(f32, f32)>>) -> usize {
        const WARM_VISIT_CAP: f32 = 16.0;
        let median = |vals: &mut [f32]| -> f32 {
            vals.sort_by(|a, b| a.total_cmp(b));
            let n = vals.len();
            if n % 2 == 1 { vals[n / 2] } else { 0.5 * (vals[n / 2 - 1] + vals[n / 2]) }
        };
        let mut lane_ps: HashMap<(usize, usize), Vec<f32>> = HashMap::new();
        let mut warmed = 0usize;
        for (&cid, list) in samples {
            if list.is_empty() || cid >= self.cells.len() {
                continue;
            }
            let mut ps: Vec<f32> = list.iter().map(|&(_, p)| p.clamp(0.01, 0.99)).collect();
            let mut vs: Vec<f32> = list.iter().map(|&(v, _)| v.clamp(0.0, WARM_VISIT_CAP)).collect();
            let p_med = median(&mut ps);
            let v_med = median(&mut vs).min(WARM_VISIT_CAP);
            let c = &mut self.cells[cid];
            if v_med > 0.0 {
                c.visits = v_med;
                c.succ = (v_med * p_med).clamp(0.0, v_med);
                self.dirty_gpu.push(cid as u32);
                lane_ps.entry((c.group as usize, c.lane as usize)).or_default().push(p_med);
                warmed += 1;
            }
        }
        for ((gi, li), mut ps) in lane_ps {
            if let Some(l) = self.groups.get_mut(gi).and_then(|g| g.lanes.get_mut(li)) {
                let p_med = median(&mut ps);
                let v_lane = (ps.len() as f32).min(WARM_VISIT_CAP);
                l.visits = v_lane;
                l.succ = (v_lane * p_med).clamp(0.0, v_lane);
            }
        }
        warmed
    }

    /// v131: Mark a single cell dirty for GPU Op 10 VRAM sync (e.g. when `speed::dominated`
    /// transitions dynamically after a milestone or `trial_cap` tightens).
    #[inline]
    pub(crate) fn mark_dirty_gpu(&mut self, cid: u32) {
        self.dirty_gpu.push(cid);
    }

    /// A failed RPC may have lost drained updates. Rebuild before sampling again.
    pub(crate) fn invalidate_gpu_sync(&mut self) {
        self.gpu_synced_len = 0;
    }

    /// v130: Drains dirty cell IDs for incremental GPU Thompson Op 10 VRAM sync.
    /// First call returns `(true, all_cells)` to initialize the GPU session cleanly.
    pub(crate) fn take_dirty_gpu(&mut self) -> (bool, Vec<u32>) {
        let n = self.cells.len();
        if self.gpu_synced_len == 0 {
            self.dirty_gpu.clear();
            self.gpu_synced_len = n;
            return (true, (0..n as u32).collect());
        }
        let mut ids = std::mem::take(&mut self.dirty_gpu);
        if n > self.gpu_synced_len {
            ids.extend(self.gpu_synced_len as u32..n as u32);
        }
        self.gpu_synced_len = n;
        ids.sort_unstable();
        ids.dedup();
        (false, ids)
    }

    /// Whether `c` is eligible for the unvisited exploration bonus: always true for
    /// healthy cells, and true for non-dominated damaged cells that have no healthy
    /// sibling for the same bucket key (so damaged-entry / lava-boost stages keep
    /// frontier exploration alive without letting damaged duplicates compete with
    /// healthy siblings).
    #[inline]
    pub(crate) fn unvisited_bonus_eligible(&self, c: &Cell) -> bool {
        !c.damaged || (!c.dominated && self.find_tiers(&c.key).0.is_none())
    }

    /// v145: Lane-calibrated empirical base rate for cell priors, replacing
    /// the survivorship-biased parent posterior chain (p50=0.79 vs 26% actual).
    pub(crate) fn lane_base_rate(&self, group: usize, lane: usize) -> f32 {
        self.groups.get(group)
            .and_then(|g| g.lanes.get(lane))
            .filter(|l| l.visits >= 8.0)
            .map_or(LANE_RATE_UNKNOWN, |l| (l.succ / l.visits).clamp(0.05, 0.50))
    }

    /// Local replay frames eligible to start an expansion. The route end is
    /// inclusive, while the trial cap is the first frame that cannot improve.
    pub fn in_search_window(&self, frames: u32, from: u32, to: u32) -> bool {
        frames >= self.trial_from.max(from) && frames < self.trial_cap && (to == 0 || frames <= to)
    }

    /// Branch-and-Bound time-trial selector (`--trial-from` / `--trial-goal`):
    /// restricts expansions strictly to `[trial_from .. trial_cap)` and never
    /// expands past a goal cell. Before a first goal hit (`trial_cap == MAX`),
    /// prefers frontier/pending_busy within `[trial_from ..)`; once `trial_cap`
    /// is finite, spreads 75% of Thompson sampling across ALL active cells in
    /// `[trial_from .. trial_cap)` so the entire segment tightens continuously!
    pub fn select_trial(&self, rng: &mut impl Rng, k: usize, frontier_bias: f64, from: u32, to: u32) -> Option<usize> {
        let ok = |c: &Cell| self.expandable(c, from, to);
        // Press through any unpressed busy cell in [lo .. hi).
        if !self.pending_busy.is_empty()
            && rng.random_bool(0.35)
            && let Some(bi) = self.next_pending_busy(from, to)
        {
            return Some(bi);
        }
        // Once we have a first goal hit, mix 35% flat window Thompson with 65%
        // 3-level Group -> Lane (Lens) -> Cell Thompson so Lens-level bandits stay active!
        if self.trial_cap < u32::MAX && rng.random_bool(0.35) {
            let mut best: Option<(usize, f32)> = None;
            let wpool = self.window_pool();
            let n = wpool.map_or(self.cells.len(), |p| p.len());
            let draws = (k * 2).min(512).max(64);
            for _ in 0..draws {
                let i = match wpool {
                    Some(p) => p[rng.random_range(0..n)] as usize,
                    None => rng.random_range(0..n),
                };
                let c = &self.cells[i];
                if !ok(c) {
                    continue;
                }
                let unvisited_bonus = if self.unvisited_bonus_eligible(c) {
                    0.15 / (1.0 + c.visits)
                } else {
                    0.0
                };
                let s = c.sample(rng) + unvisited_bonus;
                if best.is_none_or(|(_, bs)| s > bs) {
                    best = Some((i, s));
                }
            }
            if let Some((i, _)) = best {
                return Some(i);
            }
        }
        // Otherwise sample via frontier, retrying up to 16 times to land in [lo .. hi).
        for _ in 0..16 {
            let i = self.select_frontier_in(rng, k, frontier_bias, from, to);
            if ok(&self.cells[i]) {
                return Some(i);
            }
        }
        // Fallback: linear scan for any valid cell in [lo .. hi).
        let mut valid = Vec::new();
        for (i, c) in self.cells.iter().enumerate() {
            if ok(c) {
                valid.push(i);
            }
        }
        (!valid.is_empty()).then(|| valid[rng.random_range(0..valid.len())])
    }

    /// Thompson sampling: with groups, first over the groups that have cells,
    /// then over `k` random cells of the chosen one; without, over `k` random
    /// cells of all of them.
    pub fn select(&self, rng: &mut impl Rng, k: usize) -> usize {
        self.select_with_frontier(rng, k, 0.0)
    }

    /// Frontier-aware Thompson sampling (frontier bias):
    /// With probability `frontier_bias`, focuses on the leading active Stage
    /// groups (highest `rank` + highest `(keys, stars)` buckets within them) so
    /// multi-star campaigns advance steadily instead of stalling in early stages.
    pub fn select_with_frontier(&self, rng: &mut impl Rng, k: usize, frontier_bias: f64) -> usize {
        self.select_frontier_in(rng, k, frontier_bias, 0, 0)
    }

    /// [`Archive::select_with_frontier`] whose busy press-throughs stay inside the local
    /// window `from..=to` (`to == 0`: open), so they can't use up `select_trial`'s retries.
    pub(crate) fn select_frontier_in(&self, rng: &mut impl Rng, k: usize, frontier_bias: f64, from: u32, to: u32) -> usize {
        let mut best = (0, f32::NEG_INFINITY);
        let mut consider = |i: usize, bonus: f32, rng: &mut _| {
            let c = &self.cells[i];
            if c.dominated {
                return;
            }
            let s = c.sample(rng) + bonus;
            if s > best.1 {
                best = (i, s);
            }
        };
        if !self.grouped || self.groups.len() <= 1 {
            for _ in 0..k {
                let i = rng.random_range(0..self.cells.len());
                consider(i, 0.0, rng);
            }
            if best.1 == f32::NEG_INFINITY {
                return (0..self.cells.len()).find(|&i| !self.cells[i].dominated).unwrap_or(0);
            }
            return best.0;
        }
        let use_frontier = frontier_bias > 0.0 && rng.random_bool(frontier_bias);
        if use_frontier {
            // Immediately press through any unpressed frontier busy cell (e.g. star dance,
            // save menu, key dance, door transition) preferring the highest-progress one!
            if !self.pending_busy.is_empty()
                && rng.random_bool(0.50)
                && let Some(bi) = self.next_pending_busy(from, to)
            {
                return bi;
            }
            // Rank active Stage groups by `(stage_max_prog, route_rank)` so once a
            // course exits back to Lobby/Basement with `stars + 1` or `keys + 1`,
            // the hub automatically jumps ahead of finished courses, and entering
            // the next course at `stars + 1` immediately becomes the #1 frontier!
            let mut active: Vec<(usize, i64, u16)> = (self.groups.iter().enumerate())
                .filter(|(i, g)| *i > 0 && !g.cells.is_empty())
                .map(|(i, g)| (i, g.max_prog, self.rank[i]))
                .collect();
            if active.is_empty() {
                active.push((0, self.groups[0].max_prog, self.rank[0]));
            }
            active.sort_by(|a, b| (b.1, b.2).cmp(&(a.1, a.2)));
            let best_prog = active[0].1;
            let tied_n = active.iter().take_while(|x| x.1 == best_prog).count();
            let g = if tied_n > 1 {
                // Multi-stage frontier balancing: with 25% probability sample
                // uniformly across all tied-progress frontier Stages so no hub
                // or sibling course can ever be starved; otherwise use Thompson
                // sampling + visit-decayed novelty + gentle forward-rank prior.
                if rng.random_bool(0.25) {
                    active[rng.random_range(0..tied_n)].0
                } else {
                    let mut best_g = active[0].0;
                    let mut best_sc = f32::NEG_INFINITY;
                    for (pos, &(gi, _, _)) in active[..tied_n].iter().enumerate() {
                        let gr = &self.groups[gi];
                        let rank_bonus = 0.02 * (tied_n.saturating_sub(1 + pos)) as f32;
                        let novelty = 0.35 / (1.0 + (gr.visits / 150.0).sqrt());
                        let star_ready: f32 = gr
                            .lanes
                            .iter()
                            .filter(|l| l.prog == best_prog && l.sub_prog >= 30)
                            .map(|l| 0.25 / (1.0 + (l.visits / 30.0).sqrt()))
                            .fold(0.0, f32::max);
                        let sc = gr.sample(rng) + rank_bonus + novelty + star_ready;
                        if sc > best_sc {
                            best_sc = sc;
                            best_g = gi;
                        }
                    }
                    best_g
                }
            } else {
                let top_n = active.len().min(3);
                let pick_idx = if top_n == 1 {
                    0
                } else {
                    let u: f64 = rng.random();
                    if u < 0.72 {
                        0
                    } else if top_n == 2 || u < 0.92 {
                        1
                    } else {
                        2
                    }
                };
                active[pick_idx].0
            };
            let grp = &self.groups[g];
            // Level 2: pick a Milestone Lane inside Stage `g`!
            // Focus on lanes at `grp.max_prog` (leading keys/stars/ddd_sub), using
            // Thompson sampling + rarity bonus so rare discrete quest states
            // (`PostPound.extra=2`, `Mips.held=1`, `Bowser.held=1`, `RedCoins=6`)
            // compete on EQUAL footing with thousands of plain spatial cells!
            let pool: &[u32] = if !grp.lanes.is_empty() {
                let target_prog = grp.max_prog;
                let max_sub = grp
                    .lanes
                    .iter()
                    .filter(|l| !l.cells.is_empty() && l.prog == target_prog)
                    .map(|l| l.sub_prog)
                    .max()
                    .unwrap_or(0);
                let top_sub_p = if max_sub >= 30 { 0.85 } else if max_sub > 0 { 0.55 } else { 0.0 };
                let focus_top_sub = top_sub_p > 0.0 && rng.random_bool(top_sub_p);
                let best_lane = grp
                    .lanes
                    .iter()
                    .enumerate()
                    .filter(|(_, l)| {
                        !l.cells.is_empty()
                            && l.prog == target_prog
                            && (!focus_top_sub || l.sub_prog >= max_sub)
                    })
                    // Redrawing the incumbent on each comparison gives
                    // the last of N identical lanes a 1/2 chance.
                    .map(|(idx, lane)| {
                        let bonus = if max_sub > 0 {
                            0.45 * (lane.sub_prog as f32 / max_sub as f32) / (1.0 + (lane.visits / 50.0).sqrt())
                        } else {
                            0.0
                        };
                        (idx, lane.sample(rng) + bonus)
                    })
                    .max_by(|a, b| a.1.total_cmp(&b.1))
                    .map(|(idx, _)| idx);
                match best_lane {
                    Some(idx) => &grp.lanes[idx].cells,
                    None => &grp.cells,
                }
            } else {
                &grp.cells
            };
            // Level 3: pick a spatial Bucket inside the chosen Milestone Lane.
            let n_draw = k.min(pool.len().max(1));
            for _ in 0..n_draw {
                let i = pool[rng.random_range(0..pool.len())] as usize;
                let c = &self.cells[i];
                let bonus = if c.visits == 0.0 && self.unvisited_bonus_eligible(c) {
                    0.15
                } else {
                    0.0
                };
                consider(i, bonus, rng);
            }
            if best.1 == f32::NEG_INFINITY {
                return pool
                    .iter()
                    .map(|&cid| cid as usize)
                    .find(|&i| !self.cells[i].dominated)
                    .unwrap_or_else(|| pool[0] as usize);
            }
            return best.0;
        }
        let g = (self.groups.iter().enumerate())
            .filter(|(_, g)| !g.cells.is_empty())
            .map(|(i, g)| (i, g.sample(rng)))
            .max_by(|a, b| a.1.total_cmp(&b.1))
            .unwrap()
            .0;
        let cells = &self.groups[g].cells;
        for _ in 0..k {
            let i = cells[rng.random_range(0..cells.len())] as usize;
            consider(i, 0.0, rng);
        }
        if best.1 == f32::NEG_INFINITY {
            return cells
                .iter()
                .map(|&cid| cid as usize)
                .find(|&i| !self.cells[i].dominated)
                .unwrap_or_else(|| cells[0] as usize);
        }
        best.0
    }

    /// A cell's progress, `(in_bowser3_or_credits, keys, stars, ddd_sub, stage_rank)`:
    /// the ordering of [`Archive::best_progress_cell`] before frames break ties.
    pub fn progress_key(&self, i: usize) -> (i32, i32, i32, i32, i32) {
        let c = &self.cells[i];
        let (ky, st) = crate::speed::progress(c);
        let ddd = c.key.iter().find(|e| e.0 == 0 && e.1 == 6).map_or(0, |e| e.2);
        let z = self.nodes[c.node as usize].zone;
        let lv = z >> 8;
        let st_val = st.unwrap_or(0) as i32;
        // Ending = LEVEL_ENDING (25) or the real Peach descent (x=z=0, see
        // `speed::is_peach_ending`); never just any busy grounds state at y>=4000.
        let endgame = if lv == 25 || (st_val >= 16 && crate::speed::is_peach_ending(lv as u16, (z & 0xFF) as u8, c.busy, c.pos)) {
            3
        } else if lv == 34 {
            2
        } else if lv == 21 {
            1
        } else {
            0
        };
        let rank = self.rank.get(c.group as usize).copied().unwrap_or(0) as i32;
        (endgame, ky.unwrap_or(0) as i32, st_val, ddd, rank)
    }

    /// [`progress_key`](Self::progress_key) as one number that orders the same way.
    pub fn progress_rank(&self, i: usize) -> u64 {
        let (e, k, s, d, r) = self.progress_key(i);
        let f = |v: i32, bits: u32| (v.max(0) as u64).min((1 << bits) - 1);
        (f(e, 4) << 40) | (f(k, 8) << 32) | (f(s, 10) << 22) | (f(d, 2) << 20) | f(r, 20)
    }

    /// The best-progress cell if it is an ending state (a live search reached
    /// the goal): LEVEL_ENDING (25), the Peach descent ([`crate::speed::is_peach_ending`],
    /// Mario pinned at x=z=0), or a `busy` cell of an atlas Stage worth
    /// `stage_bonus >= 1000`. A busy castle-grounds/course state with >=16 stars is
    /// NOT an ending (a 118★ course exit once promoted itself to the goal of a 120★
    /// search), and no cell is the ending while another cell holds more stars.
    pub fn ending_cell(&self) -> Option<usize> {
        let best = self.best_progress_cell();
        let c = &self.cells[best];
        let zone = self.nodes[c.node as usize].zone;
        let (lv, area) = ((zone >> 8) as u16, (zone & 0xFF) as u8);
        let (ky, st) = crate::speed::progress(c);
        let (stars, keys) = (st.unwrap_or(0), ky.unwrap_or(0));
        let is_ending = (keys >= 1 && stars >= 16 && (lv == 25 || crate::speed::is_peach_ending(lv, area, c.busy, c.pos)))
            || (c.busy && self.stage_bonuses.get(c.group as usize).copied().flatten().is_some_and(|b| b >= 1000));
        if !is_ending {
            return None;
        }
        let max_stars = self.cells.iter().map(|x| crate::speed::progress(x).1.unwrap_or(0)).max().unwrap_or(0);
        (stars >= max_stars).then_some(best)
    }

    /// Best bucket in the archive ordered by:
    /// `(in_bowser3_or_credits, keys, stars, ddd_sub, stage_rank, -frames)`.
    pub fn best_progress_cell(&self) -> usize {
        let mut best_i = 0usize;
        let mut best_key = ((0i32, 0i32, 0i32, 0i32, 0i32), i64::MIN);
        for (i, c) in self.cells.iter().enumerate() {
            let k = (self.progress_key(i), -(c.frames as i64));
            if k > best_key {
                best_key = k;
                best_i = i;
            }
        }
        best_i
    }

    /// Writes a standard Mupen64 `.m64` movie file (0x400-byte SM64 header of the running version +
    /// 4-byte big-endian button + stick frames) for `node` from power-on.
    pub fn write_m64(&self, node: usize, path: &str) -> Result<usize> {
        let pads = self.path(node);
        write_m64_pads(path, &pads)?;
        Ok(pads.len())
    }

    /// Tests: files `ids` under `key`'s hash, as if they collided.
    #[cfg(test)]
    pub(crate) fn force_slot(&mut self, key: &[Entry], ids: Vec<u32>) {
        self.index.insert(key_hash(key), Slot::Many(ids));
    }

    /// Tests: whether `node` holds a save.
    #[cfg(test)]
    pub(crate) fn has_save(&self, node: usize) -> bool {
        self.saves.contains_key(&(node as u32))
    }
}

/// Writes `pads` as a standard Mupen64 `.m64` file with a valid 0x400-byte SM64
/// header for the running game's version (its ROM CRC and country code: the
/// movie's version stamp).
pub fn write_m64_pads(path: &str, pads: &[GamePad]) -> Result<()> {
    let mut hdr = vec![0u8; 0x400];
    hdr[0..4].copy_from_slice(b"M64\x1a");
    hdr[4..8].copy_from_slice(&3u32.to_le_bytes()); // version 3
    hdr[0x0C..0x10].copy_from_slice(&(pads.len() as u32).to_le_bytes()); // VIs
    hdr[0x15] = 1; // 1 controller
    hdr[0x18..0x1C].copy_from_slice(&(pads.len() as u32).to_le_bytes()); // input samples
    hdr[0x1C] = 2; // start from power-on
    hdr[0x20..0x24].copy_from_slice(&1u32.to_le_bytes()); // controller 1 present
    let rom_name = b"SUPER MARIO 64";
    hdr[0xC4..0xC4 + rom_name.len()].copy_from_slice(rom_name);
    // The ROM header's CRC1 and country code ('E' US, 'J' JP).
    let (crc, country) = match obrrt_core::version::current() {
        obrrt_core::Version::Us => (0x635A2BFFu32, 0x0045u16),
        obrrt_core::Version::Jp => (0x4EAA3D0Eu32, 0x004Au16),
    };
    hdr[0xE4..0xE8].copy_from_slice(&crc.to_le_bytes());
    hdr[0xE8..0xEA].copy_from_slice(&country.to_le_bytes());
    if let Some(parent) = std::path::Path::new(path).parent()
        && !parent.as_os_str().is_empty()
    {
        fs::create_dir_all(parent)?;
    }
    let tmp = format!("{path}.tmp");
    let mut f = BufWriter::new(File::create(&tmp)?);
    f.write_all(&hdr)?;
    for p in pads {
        let bb = p.button.to_be_bytes();
        f.write_all(&[bb[0], bb[1], p.stick_x as u8, p.stick_y as u8])?;
    }
    f.flush()?;
    drop(f);
    fs::rename(&tmp, path)?;
    Ok(())
}

impl Archive {

    // ---------- output ----------

    /// Writes, each to a temporary file then renamed into place:
    /// - `summary.json`: exact per-area cell counts and first frames, and the
    ///   area-to-area transitions (cells whose parent cell is in another area);
    /// - `cells.meta`: an index of `cells.jsonl` so a server can serve parts of
    ///   it without parsing it (see [`write_meta`]);
    /// - `cells.jsonl`: one line per cell, with its parent (the cell of its
    ///   nearest ancestor node that is one, -1 for none);
    /// - `tree.bin`: u32 count, then per node i32 parent, u32 n and n raw
    ///   4-byte inputs.
    ///
    /// `cells.meta` and `summary.json` carry the byte size of the
    /// `cells.jsonl` they describe, and are renamed in before it: a reader
    /// that sees a different size has caught a write in progress.
    pub fn write(&self, dir: &str) -> Result<()> {
        self.write_annotated(dir, None)
    }

    /// [`Archive::write`], with extra fields on some cells.jsonl lines
    /// (speed mode: route frame, frames saved, times improved).
    pub fn write_annotated(&self, dir: &str, extra: Option<&dyn Fn(usize, &Cell) -> Option<serde_json::Map<String, serde_json::Value>>>) -> Result<()> {
        if let Some(error) = &self.cold_error {
            anyhow::bail!("cold archive storage failed: {error:#}");
        }
        let mut cell_at = vec![-1i64; self.nodes.len()];
        for (id, c) in self.cells.iter().enumerate() {
            cell_at[c.node as usize] = id as i64;
        }
        let mut anc = vec![-1i64; self.nodes.len()];
        for (i, n) in self.nodes.iter().enumerate() {
            anc[i] = if cell_at[i] >= 0 { cell_at[i] } else if n.parent >= 0 { anc[n.parent as usize] } else { -1 };
        }
        let parents: Vec<i32> = (self.cells.iter())
            .map(|c| match self.nodes[c.node as usize].parent {
                p if p >= 0 => anc[p as usize] as i32,
                _ => -1,
            })
            .collect();
        let zones: Vec<u32> = self.cells.iter().map(|c| self.nodes[c.node as usize].zone).collect();

        let tmp_cells = format!("{dir}/cells.jsonl.tmp");
        let mut f = BufWriter::with_capacity(256 * 1024, File::create(&tmp_cells)?);
        let mut offsets = Vec::with_capacity(self.cells.len());
        let mut line = Vec::with_capacity(256);
        let mut at = 0u64;
        for (id, c) in self.cells.iter().enumerate() {
            line.clear();
            let p = c.p();
            let visits = if c.visits.is_finite() { c.visits } else { 0.0 };
            let succ = if c.succ.is_finite() { c.succ } else { 0.0 };
            let p = if p.is_finite() { p } else { 0.0 };
            write!(&mut line, "{{\"id\":{id},\"key\":[")?;
            for (ki, &(o, fld, val)) in c.key.iter().enumerate() {
                if ki > 0 {
                    line.push(b',');
                }
                write!(&mut line, "[{o},{fld},{val}]")?;
            }
            write!(
                &mut line,
                "],\"node\":{},\"frames\":{},\"visits\":{visits},\"succ\":{succ},\"p\":{p},\"parent\":{}",
                c.node, c.frames, parents[id]
            )?;
            write!(&mut line, ",\"damaged\":{},\"dominated\":{},\"star_bits\":", c.damaged, c.dominated)?;
            serde_json::to_writer(&mut line, &self.cell_star_bits(c))?;
            if let Some(m) = extra.and_then(|f| f(id, c)) {
                for (k, v) in m {
                    line.push(b',');
                    serde_json::to_writer(&mut line, &k)?;
                    line.push(b':');
                    serde_json::to_writer(&mut line, &v)?;
                }
            }
            line.extend_from_slice(b"}\n");
            offsets.push(at);
            f.write_all(&line)?;
            at += line.len() as u64;
        }
        drop(f);

        // Exact per-area totals and transitions.
        let mut areas: std::collections::BTreeMap<u32, (u64, u32)> = Default::default();
        let mut trans: std::collections::BTreeMap<(u32, u32), (u64, u32)> = Default::default();
        for (id, c) in self.cells.iter().enumerate() {
            let a = areas.entry(zones[id]).or_insert((0, u32::MAX));
            (a.0, a.1) = (a.0 + 1, a.1.min(c.frames));
            if let Ok(p) = usize::try_from(parents[id])
                && zones[p] != zones[id]
            {
                let t = trans.entry((zones[p], zones[id])).or_insert((0, u32::MAX));
                (t.0, t.1) = (t.0 + 1, t.1.min(c.frames));
            }
        }
        let summary = serde_json::json!({
            "cells_jsonl_bytes": at, "cells": self.cells.len(),
            "areas": areas.iter().map(|(z, (n, first))| serde_json::json!({"zone": z, "n": n, "first": first})).collect::<Vec<_>>(),
            "transitions": trans.iter().map(|((a, b), (n, first))| serde_json::json!({"from": a, "to": b, "n": n, "first": first})).collect::<Vec<_>>(),
        });
        fs::write(format!("{dir}/summary.json.tmp"), summary.to_string())?;
        write_meta(&format!("{dir}/cells.meta.tmp"), at, &offsets, &parents, &zones, &self.cells)?;
        write_grid(&format!("{dir}/cells.grid.tmp"), at, &zones, &self.cells)?;
        fs::rename(format!("{dir}/cells.grid.tmp"), format!("{dir}/cells.grid"))?;
        fs::rename(format!("{dir}/cells.meta.tmp"), format!("{dir}/cells.meta"))?;
        fs::rename(format!("{dir}/summary.json.tmp"), format!("{dir}/summary.json"))?;
        fs::rename(&tmp_cells, format!("{dir}/cells.jsonl"))?;

        let tmp = format!("{dir}/tree.bin.tmp");
        let mut f = BufWriter::with_capacity(256 * 1024, File::create(&tmp)?);
        f.write_all(&(self.nodes.len() as u32).to_le_bytes())?;
        let mut pad_buf: Vec<u8> = Vec::with_capacity(4096);
        for (i, n) in self.nodes.iter().enumerate() {
            f.write_all(&n.parent.to_le_bytes())?;
            f.write_all(&n.len.to_le_bytes())?;
            pad_buf.clear();
            for p in self.inputs(i) {
                pad_buf.extend_from_slice(&p.button.to_be_bytes());
                pad_buf.push(p.stick_x as u8);
                pad_buf.push(p.stick_y as u8);
            }
            f.write_all(&pad_buf)?;
        }
        drop(f);
        fs::rename(&tmp, format!("{dir}/tree.bin"))?;
        let path = Path::new(dir);
        if let Some(file) = &self.backups {
            RunTree::write_sources(path, &self.backup_sources)?;
            archive_cold::snapshot(file, &path.join(archive_cold::BACKUPS_FILE))?;
        }
        crate::archive_port::write_index(path, self, &offsets)?;
        if let Some(ports) = &self.ports {
            ports.write(path)?;
        }
        Ok(())
    }
}

/// `cells.meta`, an index of `cells.jsonl` for readers that want parts of it:
/// the magic `OSSM`, u32 version 2, u64 cell count n, u64 the byte size of the
/// `cells.jsonl` it describes; then, as little-endian arrays of n: u64 each
/// line's byte offset, i32 the parent cell id (-1 none), u32 the area (level *
/// 256 + area), u32 the frames, and i16 x, y, z of Mario's position (3n i16,
/// interleaved).
pub fn write_meta(path: &str, jsonl_bytes: u64, offsets: &[u64], parents: &[i32], zones: &[u32], cells: &[Cell]) -> Result<()> {
    let mut f = BufWriter::new(File::create(path)?);
    f.write_all(b"OSSM")?;
    f.write_all(&2u32.to_le_bytes())?;
    f.write_all(&(offsets.len() as u64).to_le_bytes())?;
    f.write_all(&jsonl_bytes.to_le_bytes())?;
    for o in offsets {
        f.write_all(&o.to_le_bytes())?;
    }
    for p in parents {
        f.write_all(&p.to_le_bytes())?;
    }
    for z in zones {
        f.write_all(&z.to_le_bytes())?;
    }
    for c in cells {
        f.write_all(&c.frames.to_le_bytes())?;
    }
    for c in cells {
        for v in c.pos {
            f.write_all(&v.to_le_bytes())?;
        }
    }
    Ok(())
}

/// The side of a `cells.grid` bucket, in game units.
pub const GRID: i32 = 256;

/// `cells.grid`, the cells by area and position, for spatial queries: the magic
/// `OSSG`, u32 version 1, u32 bucket size, u32 bucket count b, u64 cell count
/// n, u64 the byte size of the `cells.jsonl` it describes; then b buckets of
/// (u32 area, i16 bx, by, bz, u16 pad, u32 start, u32 count), sorted by area then
/// (bx, by, bz), with bx = floor(x / size); then n u32 cell ids, each bucket's
/// at `start..start + count` in id order.
pub fn write_grid(path: &str, jsonl_bytes: u64, zones: &[u32], cells: &[Cell]) -> Result<()> {
    let b = |v: i16| (v as i32).div_euclid(GRID) as i16;
    let mut order: Vec<u32> = (0..cells.len() as u32).collect();
    let key = |i: u32| {
        let p = cells[i as usize].pos;
        (zones[i as usize], b(p[0]), b(p[1]), b(p[2]), i)
    };
    order.sort_unstable_by_key(|&i| key(i));
    let mut buckets: Vec<(u32, i16, i16, i16, u32, u32)> = Vec::new();
    for (at, &i) in order.iter().enumerate() {
        let (z, x, y, w, _) = key(i);
        match buckets.last_mut() {
            Some(last) if (last.0, last.1, last.2, last.3) == (z, x, y, w) => last.5 += 1,
            _ => buckets.push((z, x, y, w, at as u32, 1)),
        }
    }
    let mut f = BufWriter::new(File::create(path)?);
    f.write_all(b"OSSG")?;
    f.write_all(&1u32.to_le_bytes())?;
    f.write_all(&(GRID as u32).to_le_bytes())?;
    f.write_all(&(buckets.len() as u32).to_le_bytes())?;
    f.write_all(&(cells.len() as u64).to_le_bytes())?;
    f.write_all(&jsonl_bytes.to_le_bytes())?;
    for (z, x, y, w, start, count) in &buckets {
        f.write_all(&z.to_le_bytes())?;
        for v in [*x, *y, *w, 0] {
            f.write_all(&v.to_le_bytes())?;
        }
        f.write_all(&start.to_le_bytes())?;
        f.write_all(&count.to_le_bytes())?;
    }
    for i in &order {
        f.write_all(&i.to_le_bytes())?;
    }
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;
    use rand::SeedableRng;
    use rand::rngs::SmallRng;

    pub(super) fn dummy_save() -> SaveState {
        let mut b = b"SM64SAVE".to_vec();
        b.extend(1u32.to_le_bytes());
        b.extend([0u8; 20]);
        b.extend(0u32.to_le_bytes());
        b.extend(16u64.to_le_bytes());
        b.extend([5u8; 16]);
        SaveState::from_bytes(b).unwrap()
    }

    fn mk_archive() -> Archive {
        let s = dummy_save();
        Archive::new(&s, &s, vec![(0, 0, 0)], 0).with_groups(vec![0, 1], true)
    }

    fn mk_found(key: Vec<Entry>, t: usize, group: u16, pos: [i16; 3], wedges: u8, lava_boost: bool) -> Found {
        Found { key, t, group, pos, wedges, lava_boost, ..Default::default() }
    }

    fn merge_one(a: &mut Archive, f: Found) -> Merged {
        let n = f.t + 1;
        let r = Rollout {
            src: 0,
            node: 0,
            frames: 0,
            p: a.cells[0].p(),
            inputs: vec![GamePad::new(0, 0, 0); n],
            found: vec![f],
        };
        a.merge(r)
    }

    #[test]
    fn rare_stage_credits_strict_milestones_and_focuses_the_fastest_lane() {
        let tree = crate::objective::Tree::load(r#"{"kind":"Root","params":{},"children":[
            {"kind":"Stage","params":{"level":19,"rare_directives":["Tech::SquishCancel"]},
             "children":[{"kind":"BitFSBullySpeedTier","params":{}},{"kind":"BitFSDryTiltExit","params":{}}]}]}"#).unwrap();
        let mut a = mk_archive().with_lane_roles(&tree)
            .with_milestone_masks(vec![0, 0, 1, 1], vec![], vec![], vec![], vec![], vec![], vec![], vec![]);
        let found = |x, tier| mk_found(vec![(0, 0, 4865), (1, 0, x), (2, 0, tier)], 1, 1, [0; 3], 8, false);
        merge_one(&mut a, found(1, 5));
        let src = 1;
        let expand = |a: &mut Archive, f| {
            let r = Rollout { src, node: a.cells[src].node as usize, frames: 2, p: 0.5,
                inputs: vec![GamePad::default(); 2], found: vec![f] };
            a.merge_batch_fallback(src, vec![r]).unwrap()
        };
        assert!(expand(&mut a, found(2, 6)).advanced);
        assert_eq!(a.groups[1].lanes[1].sub_prog, 30);
        assert_eq!((a.cells[src].succ, a.groups[1].lanes[0].succ, a.groups[1].succ), (1., 1., 1.));
        assert!(!expand(&mut a, found(3, 5)).advanced);
        assert_eq!((a.cells[src].succ, a.groups[1].lanes[0].succ, a.groups[1].succ), (1.35, 1., 1.));
        let mut rng = SmallRng::seed_from_u64(39);
        let picks = (0..1000).filter(|_| a.select_with_frontier(&mut rng, 1, 1.0) == 2).count();
        assert!(picks >= 800, "{picks}");
        let mut exit = found(4, 0);
        exit.key.push((3, 0, 1));
        assert!(expand(&mut a, exit).advanced);
        assert!(a.groups[1].lanes.last().unwrap().sub_prog > 75);
    }

    #[test]
    fn blj_tiers_advance_distinct_lanes() {
        let tree = crate::objective::Tree::load(r#"{"kind":"Root","children":[
            {"kind":"Stage","params":{"level":7,"rare_directives":["Tech::FastExit"]},
             "children":[{"kind":"BljSpeedTier"}]}]}"#).unwrap();
        let mut a = mk_archive().with_lane_roles(&tree)
            .with_milestone_masks(vec![0, 0, 1], vec![], vec![], vec![], vec![], vec![], vec![], vec![]);
        for (i, speed) in [-500., 50_000., -4_000_000.].into_iter().enumerate() {
            let st = obrrt_core::St { level: 7, area: 1, forward_vel: speed, ..Default::default() };
            let key = tree.key(&st);
            merge_one(&mut a, mk_found(key, 1, 1, [0; 3], 8, false));
            assert_eq!(a.groups[1].lanes[i].sub_prog, [5, 20, 50][i]);
        }
    }

    #[test]
    fn riding_harvest_favors_live_coin_frontier_without_starvation() {
        let mut a = mk_archive();
        let mut rng = SmallRng::seed_from_u64(27);
        for coins in [35, 83, 90, 95, 99] {
            let mut f = mk_found(vec![(0, 0, coins)], if coins == 99 { 30 } else { 4 }, 1, [0; 3], 8, false);
            f.riding_harvest = true;
            f.coins = coins as i16;
            merge_one(&mut a, f);
        }
        let mut picks = [0; 100];
        for _ in 0..10_000 {
            let i = a.select_riding_harvest(&mut rng, 16, 0, 20).unwrap();
            picks[a.nodes[a.cells[i].node as usize].coins_at_end as usize] += 1;
        }
        assert_eq!(picks[99], 0);
        merge_one(&mut a, mk_found(vec![(0, 0, 95)], 1, 1, [0; 3], 8, false));
        assert_eq!(a.riding_harvest_cells(), 4);
        assert!((500..750).contains(&picks[35]), "{}", picks[35]);
        for coins in [83, 90, 95] {
            assert!(picks[coins] > 4 * picks[35], "{coins}: {}", picks[coins]);
        }
    }

    /// v99 Fix 3: riding-harvest cells form a pool that `select_riding_harvest`
    /// samples regardless of depth; non-riding cells never enter it, dominated or
    /// out-of-window riding cells are skipped, and re-inserts stay deduplicated.
    #[test]
    fn riding_harvest_pool_selection() {
        let mut a = mk_archive();
        let mut rng = SmallRng::seed_from_u64(7);
        assert_eq!(a.riding_harvest_cells(), 0);
        assert_eq!(a.select_riding_harvest(&mut rng, 16, 0, 0), None);
        // Many deep non-riding cells and one shallow riding cell.
        for i in 0..40 {
            merge_one(&mut a, mk_found(vec![(0, 0, 1000 + i)], 50 + i as usize, 1, [0; 3], 8, false));
        }
        let rk = vec![(0, 0, 7)];
        let mut f = mk_found(rk.clone(), 4, 1, [0; 3], 8, false);
        f.riding_harvest = true;
        merge_one(&mut a, f);
        let ri = a.find(&rk).expect("riding cell present");
        assert_eq!(a.riding_harvest_cells(), 1);
        for _ in 0..20 {
            assert_eq!(a.select_riding_harvest(&mut rng, 16, 0, 0), Some(ri));
        }
        // A faster re-insert of the same key keeps the pool deduplicated.
        let mut f = mk_found(rk.clone(), 2, 1, [0; 3], 8, false);
        f.riding_harvest = true;
        merge_one(&mut a, f);
        assert_eq!(a.riding_harvest_cells(), 1);
        // Outside the search window ([from .. to] after the riding cell): skipped.
        assert_eq!(a.select_riding_harvest(&mut rng, 16, 30, 0), None);
        // Dominated: skipped.
        a.cells[ri].dominated = true;
        assert_eq!(a.select_riding_harvest(&mut rng, 16, 0, 0), None);
        assert!(RIDING_POOL_P > 0.0 && RIDING_POOL_P <= 0.25);
    }

    #[test]
    fn pareto_faster_damaged_does_not_evict_healthy_and_slower_healthy_enters_alongside() {
        let mut a = mk_archive();
        let k1 = vec![(0, 0, 100)];
        let k2 = vec![(0, 0, 200)];

        // Part A: Healthy cell enters K1 at frame 100; faster damaged lava-boost arrives at frame 60.
        let m_h1 = merge_one(&mut a, mk_found(k1.clone(), 99, 1, [0; 3], 8, false));
        assert_eq!((m_h1.added, m_h1.changed), (1, 1));
        let h1 = a.find_tier(&k1, false).expect("healthy K1 present");
        assert_eq!(a.cells[h1].frames, 100);

        // Faster damaged lava-boost arrives at frame 60: must NOT evict healthy K1,
        // and must NOT earn Thompson novelty credit (`added == 0, changed == 0, !advanced`).
        let m_d1 = merge_one(&mut a, mk_found(k1.clone(), 59, 1, [0; 3], 5, true));
        assert_eq!((m_d1.added, m_d1.changed, m_d1.advanced), (0, 0, false));
        assert_eq!(a.find_tier(&k1, false), Some(h1));
        assert_eq!(a.cells[h1].frames, 100);
        assert!(!a.cells[h1].dominated);
        let d1 = a.find_tier(&k1, true).expect("faster damaged K1 coexists");
        assert_ne!(d1, h1);
        assert_eq!(a.cells[d1].frames, 60);
        assert!(a.cells[d1].damaged);
        assert!(a.cells[d1].lava_boost);
        assert!(!a.cells[d1].dominated);

        // Part B: Faster damaged cell claims K2 at frame 50 FIRST; slower healthy cell at frame 90
        // must STILL be admitted alongside it (breaking the lava-bounce local-minimum trap).
        let m_d2 = merge_one(&mut a, mk_found(k2.clone(), 49, 1, [0; 3], 5, true));
        assert_eq!((m_d2.added, m_d2.changed), (0, 0));
        let d2 = a.find_tier(&k2, true).expect("damaged K2 present");
        assert_eq!(a.cells[d2].frames, 50);

        assert!(a.wanted_tier(&k2, 90, false));
        let m_h2 = merge_one(&mut a, mk_found(k2.clone(), 89, 1, [0; 3], 8, false));
        assert_eq!((m_h2.added, m_h2.changed), (1, 1));
        let h2 = a.find_tier(&k2, false).expect("slower healthy K2 enters alongside faster damaged");
        assert_ne!(h2, d2);
        assert_eq!(a.cells[h2].frames, 90);
        assert!(!a.cells[h2].damaged);
        assert!(!a.cells[d2].dominated, "faster damaged K2 is not dominated by slower healthy K2");
    }

    #[test]
    fn frontier_draws_once_per_lane_without_order_bias() {
        let mut a = mk_archive();
        for i in 1..=4 {
            merge_one(&mut a, mk_found(vec![(0, 0, i)], 9, 1, [0; 3], 8, false));
        }
        let g = &mut a.groups[1];
        g.lanes = g.cells.iter().map(|&id| {
            let mut lane = Lane::new(g.max_prog, 0);
            lane.cells.push(id);
            lane
        }).collect();
        let mut hits = [0; 4];
        let mut rng = SmallRng::seed_from_u64(146);
        for _ in 0..10_000 {
            hits[a.select_with_frontier(&mut rng, 1, 1.0) - 1] += 1;
        }
        assert!(hits.iter().all(|n| (2250..=2750).contains(n)), "{hits:?}");
    }

    #[test]
    fn pareto_faster_healthy_dominates_slower_damaged() {
        let mut a = mk_archive();
        let k = vec![(0, 0, 300)];

        // Damaged cell enters K at frame 100.
        merge_one(&mut a, mk_found(k.clone(), 99, 1, [0; 3], 5, false));
        let d = a.find_tier(&k, true).expect("damaged K present");
        assert!(!a.cells[d].dominated);

        // Faster healthy cell arrives at frame 80: dominates the slower damaged cell.
        let m = merge_one(&mut a, mk_found(k.clone(), 79, 1, [0; 3], 8, false));
        assert_eq!(m.added, 1);
        let h = a.find_tier(&k, false).expect("healthy K present");
        assert_eq!(a.cells[h].frames, 80);
        assert!(a.cells[d].dominated, "slower damaged cell is strictly dominated");
        assert_eq!(a.find(&k), Some(h));

        // Subsequent slower damaged state (frame 90 >= 80) is rejected.
        assert!(!a.wanted_tier(&k, 90, true));
        assert!(!a.wanted_tier(&k, 80, true));
        let m_rej = merge_one(&mut a, mk_found(k.clone(), 89, 1, [0; 3], 4, true));
        assert_eq!((m_rej.added, m_rej.changed), (0, 0));
        assert_eq!(a.cells[d].frames, 100);

        // Dominated damaged cell is never selected by select_with_frontier.
        let mut rng = SmallRng::seed_from_u64(42);
        for _ in 0..200 {
            let picked = a.select_with_frontier(&mut rng, 8, 1.0);
            assert_ne!(picked, d, "dominated cell must never be selected");
        }

        // An even faster damaged state (frame 40 < 80) can re-activate the damaged slot
        // without evicting the healthy cell at frame 80.
        assert!(a.wanted_tier(&k, 40, true));
        merge_one(&mut a, mk_found(k.clone(), 39, 1, [0; 3], 5, true));
        assert_eq!(a.cells[d].frames, 40);
        assert!(!a.cells[d].dominated);
        assert_eq!(a.cells[h].frames, 80);
    }

    #[test]
    fn mid_lava_boost_does_not_get_altitude_lane_promotion() {
        // BitFS configured declaratively via StageProgress::Axis with lane_bin = true.
        let bitfs_prog = StageProgress::Axis {
            axis: 'y',
            offset: 5000.0,
            step: 512.0,
            weight: 3,
            no_lava: true,
            lane_bin: true,
        };
        let mut a_bitfs = mk_archive().with_stage_progresses(vec![None, Some(bitfs_prog)]);
        let bitfs_lv_ar = (19 << 8) | 1;
        let k_bitfs = vec![(0, 0, bitfs_lv_ar)];
        merge_one(&mut a_bitfs, mk_found(k_bitfs.clone(), 19, 1, [0, 2000, 0], 5, true));
        let d_bitfs = a_bitfs.find_tier(&k_bitfs, true).unwrap();
        let d_lane = a_bitfs.cells[d_bitfs].lane as usize;
        assert_eq!(
            a_bitfs.groups[1].lanes[d_lane].sub_prog, 0,
            "mid-ACT_LAVA_BOOST in BitFS must not claim altitude lane bonus"
        );

        // Grounded healthy state at the same height DOES claim BitFS altitude Milestone Lane.
        merge_one(&mut a_bitfs, mk_found(k_bitfs.clone(), 29, 1, [0, 2000, 0], 8, false));
        let h_bitfs = a_bitfs.find_tier(&k_bitfs, false).unwrap();
        let h_lane = a_bitfs.cells[h_bitfs].lane as usize;
        assert_ne!(h_lane, d_lane, "BitFS grounded altitude lane should be separate from mid-lava-boost");
        assert_eq!(a_bitfs.groups[1].lanes[h_lane].sub_prog, ((2000 + 5000) / 512) * 3);

        // LLL Volcano configured declaratively via StageProgress::Axis with lane_bin = false.
        let volc_prog = StageProgress::Axis {
            axis: 'y',
            offset: 0.0,
            step: 400.0,
            weight: 3,
            no_lava: true,
            lane_bin: false,
        };
        let mut a_volc = mk_archive().with_stage_progresses(vec![None, Some(volc_prog)]);
        let volc_lv_ar = (22 << 8) | 2;
        let k_volc = vec![(0, 0, volc_lv_ar)];
        merge_one(&mut a_volc, mk_found(k_volc.clone(), 19, 1, [0, 2400, 0], 5, true));
        let d_volc = a_volc.find_tier(&k_volc, true).unwrap();
        let d_vlane = a_volc.cells[d_volc].lane as usize;
        assert_eq!(
            a_volc.groups[1].lanes[d_vlane].sub_prog, 0,
            "mid-ACT_LAVA_BOOST in LLL Volcano must not claim altitude lane bonus"
        );

        // Grounded healthy state at the same height DOES claim Volcano altitude bonus.
        merge_one(&mut a_volc, mk_found(k_volc.clone(), 29, 1, [0, 2400, 0], 8, false));
        let h_volc = a_volc.find_tier(&k_volc, false).unwrap();
        let h_vlane = a_volc.cells[h_volc].lane as usize;
        assert_eq!(a_volc.groups[1].lanes[h_vlane].sub_prog, (2400 / 400) * 3);
    }

    #[test]
    fn declarative_stage_progress_spline_thresholds_and_fresh_like() {
        use crate::objectives::progress::ProgressThreshold;

        // 1. Spline progress ("bits"): on-path advances bonus + lane; off-path gets 0 bonus.
        let bits_prog = StageProgress::Spline {
            name: "bits".to_string(),
            max_off: 1800.0,
            step: 1200.0,
            weight: 4,
            no_lava: true,
            lane_bin: true,
        };
        let mut a_bits = mk_archive().with_stage_progresses(vec![None, Some(bits_prog)]);
        let bits_key_a = vec![(0, 0, (21 << 8) | 1), (0, 3, 1)];
        let bits_key_b = vec![(0, 0, (21 << 8) | 1), (0, 3, 2)];
        // Near the end of BITS_PATH: [351, 6652, -6030].
        merge_one(&mut a_bits, mk_found(bits_key_a.clone(), 10, 1, [351, 6652, -6030], 8, false));
        // Far off-path east tower: [7680, 4864, 0].
        merge_one(&mut a_bits, mk_found(bits_key_b.clone(), 11, 1, [7680, 4864, 0], 8, false));
        let ca = a_bits.find(&bits_key_a).unwrap();
        let cb = a_bits.find(&bits_key_b).unwrap();
        let la = a_bits.cells[ca].lane as usize;
        let lb = a_bits.cells[cb].lane as usize;
        assert_ne!(la, lb, "on-path and off-path BitS cells must occupy separate Milestone Lanes");
        assert!(a_bits.groups[1].lanes[la].sub_prog >= 40, "near-pipe BitS cell should earn high spline bonus");
        assert_eq!(a_bits.groups[1].lanes[lb].sub_prog, 0, "off-path BitS tower must earn 0 spline bonus");

        // 2. Thresholds progress (Upstairs_Key2) + fresh_like preservation.
        let up_prog = StageProgress::Thresholds {
            steps: vec![
                ProgressThreshold { min_x: None, max_x: None, min_y: Some(4600.0), max_y: None, min_z: None, max_z: Some(-2200.0), min_keys: Some(2), bonus: 60 },
                ProgressThreshold { min_x: None, max_x: None, min_y: Some(3050.0), max_y: None, min_z: None, max_z: Some(3650.0), min_keys: Some(2), bonus: 45 },
                ProgressThreshold { min_x: None, max_x: None, min_y: Some(3050.0), max_y: None, min_z: None, max_z: None, min_keys: Some(2), bonus: 35 },
                ProgressThreshold { min_x: None, max_x: None, min_y: Some(2150.0), max_y: None, min_z: Some(4950.0), max_z: None, min_keys: Some(2), bonus: 20 },
            ],
            no_lava: true,
            lane_bin: true,
        };
        let s = dummy_save();
        let a_up = mk_archive().with_stage_progresses(vec![None, Some(up_prog)]);
        let mut a_fresh = a_up.fresh_like(&s, &s, vec![(0, 0, 0)], 0);
        let k_top = vec![(0, 0, (6 << 8) | 2), (0, 1, 2), (0, 3, 1)];
        let k_low = vec![(0, 0, (6 << 8) | 2), (0, 1, 2), (0, 3, 2)];
        merge_one(&mut a_fresh, mk_found(k_top.clone(), 10, 1, [0, 4700, -2500], 8, false));
        merge_one(&mut a_fresh, mk_found(k_low.clone(), 11, 1, [0, 2200, 5100], 8, false));
        let l_top = a_fresh.cells[a_fresh.find(&k_top).unwrap()].lane as usize;
        let l_low = a_fresh.cells[a_fresh.find(&k_low).unwrap()].lane as usize;
        assert_ne!(l_top, l_low);
        assert_eq!(a_fresh.groups[1].lanes[l_top].sub_prog, 60);
        assert_eq!(a_fresh.groups[1].lanes[l_low].sub_prog, 20);
    }

    #[test]
    fn declarative_stage_bonus_unblocks_120star_caps_and_coins_bonus() {
        let s = dummy_save();
        let mut a = Archive::new(&s, &s, vec![(0, 0, 0)], 0)
            .with_groups(vec![0, 1], true)
            .with_milestone_masks(
                vec![0, 0],
                vec![false, false],
                vec![false, false],
                vec![false, false],
                vec![false, true],
                vec![false, false],
                vec![None, None],
                vec![None, Some(25)],
            );
        // BitFS (level 19) at 40 stars, 1 key, ddd=0, 6 red coins, 70 coins (bucket 7).
        let k = vec![
            (0, 0, (19 << 8) | 1),
            (0, 1, 1),
            (0, 2, 40),
            (0, 6, 0),
            (1, 4, 6),
            (1, 5, 7),
        ];
        merge_one(&mut a, mk_found(k.clone(), 10, 1, [0; 3], 8, false));
        let ci = a.find(&k).unwrap();
        let li = a.cells[ci].lane as usize;
        // eff_stars must NOT be capped at 15.
        assert_eq!(a.groups[1].lanes[li].prog, pack_stage_prog(1, 40, 0, 25));
        // rc_bonus (6*5=30) + coins_bonus (7*4=28) = 58.
        assert_eq!(a.groups[1].lanes[li].sub_prog, 58);
        assert_eq!(a.cells[ci].coins, 7);
    }

    #[test]
    fn bounded_coin_pareto_frontier_dominates_and_thins_endpoints() {
        let s = dummy_save();
        let mut a = Archive::new(&s, &s, vec![(0, 0, 0)], 0)
            .with_groups(vec![0, 1], true)
            .with_milestone_masks(
                vec![0, 0],
                vec![false, false],
                vec![false, false],
                vec![false, false],
                vec![false, true],
                vec![false, false],
                vec![None, None],
                vec![None, Some(10)],
            );
        let mk_key = |coins: i32| vec![(0, 0, (9 << 8) | 1), (0, 2, 20), (1, 0, 12345), (1, 9, coins)];

        // Insert 8 strictly non-dominated (coins, frames) pairs: (10,100), (20,120), ..., (80,240).
        for step in 1..=8i32 {
            let coins = step * 10;
            let t = (80 + step * 20 - 1) as usize;
            merge_one(&mut a, mk_found(mk_key(coins), t, 1, [0; 3], 8, false));
        }
        // Strictly dominated point (50 coins at frame 230 — worse than (60,200) and (80,240)? wait: (60,200) has more coins & fewer frames) must be rejected.
        assert!(!a.wanted_tier(&mk_key(50), 230, false));
        // Strictly dominating point (90 coins at frame 150) must be accepted and dominate slower/lower-coin cells!
        assert!(a.wanted_tier(&mk_key(90), 150, false));

        // Active frontier must stay bounded at <= COIN_PARETO_MAX and keep both min_frames (10c@100f) and max_coins (80c@240f).
        let active: Vec<(i16, u32)> = a
            .cells
            .iter()
            .filter(|c| c.group == 1 && !c.damaged && !c.dominated)
            .map(|c| (c.coins, c.frames))
            .collect();
        assert!(active.len() <= COIN_PARETO_MAX, "frontier len {} exceeds cap", active.len());
        assert!(active.contains(&(10, 100)), "min_frames endpoint must be preserved: {active:?}");
        assert!(active.contains(&(80, 240)), "max_coins endpoint must be preserved: {active:?}");

        // Now insert (90 coins, 150 frames): dominates everything with coins <= 90 and frames >= 150!
        merge_one(&mut a, mk_found(mk_key(90), 149, 1, [0; 3], 8, false));
        let active2: Vec<(i16, u32)> = a
            .cells
            .iter()
            .filter(|c| c.group == 1 && !c.damaged && !c.dominated)
            .map(|c| (c.coins, c.frames))
            .collect();
        assert!(active2.contains(&(90, 150)));
        assert!(!active2.iter().any(|&(c, f)| c < 90 && f >= 150));
    }

    #[test]
    fn find_pareto_min_coins_queries_stripped_key_and_enforces_threshold() {
        let s = dummy_save();
        let mut a = Archive::new(&s, &s, vec![(0, 0, 0)], 0)
            .with_groups(vec![0, 1], true)
            .with_milestone_masks(
                vec![0, 0],
                vec![false, false],
                vec![false, false],
                vec![false, false],
                vec![false, true],
                vec![false, false],
                vec![None, None],
                vec![None, Some(10)],
            );
        let mk_key = |coins: i32| vec![(0, 0, (9 << 8) | 1), (0, 2, 20), (1, 0, 12345), (1, 9, coins)];
        merge_one(&mut a, mk_found(mk_key(10), 99, 1, [0; 3], 8, false));
        merge_one(&mut a, mk_found(mk_key(45), 149, 1, [0; 3], 8, false));
        merge_one(&mut a, mk_found(mk_key(75), 199, 1, [0; 3], 8, false));

        let stripped = vec![(0, 0, (9 << 8) | 1), (0, 2, 20), (1, 0, 12345)];
        // Asking `find` on stripped key returns None (exact `coin_pareto` stripped),
        // while exact key finds the 10-coin cell!
        assert_eq!(a.find(&stripped), None);
        let fastest = a.find(&mk_key(10)).unwrap();
        assert_eq!(a.cells[fastest].coins, 10);

        // `find_pareto_min_coins` with 40 returns the 45-coin @ 150f cell.
        let c40 = a.find_pareto_min_coins(&stripped, 40).unwrap();
        assert_eq!(a.cells[c40].coins, 45);
        assert_eq!(a.cells[c40].frames, 150);

        // With 70 returns 75-coin @ 200f cell.
        let c70 = a.find_pareto_min_coins(&stripped, 70).unwrap();
        assert_eq!(a.cells[c70].coins, 75);

        // With 80 (unavailable) returns None rather than falling back to 10c!
        assert_eq!(a.find_pareto_min_coins(&stripped, 80), None);
    }

    #[test]
    fn merge_batch_is_atomic_on_stale_and_survives_part0_self_improvement() {
        let mut a = mk_archive();
        a.drop_stale = true;
        let k_src = vec![(0, 0, (9 << 8) | 1), (0, 3, 1)];
        let k_end1 = vec![(0, 0, (9 << 8) | 1), (0, 3, 2)];
        let k_end2 = vec![(0, 0, (9 << 8) | 1), (0, 3, 3)];
        // Seed cell `src` at frame 100
        merge_one(&mut a, mk_found(k_src.clone(), 99, 1, [0; 3], 8, false));
        let src = a.find(&k_src).unwrap();
        let src_node = a.cells[src].node as usize;
        let visits_before = a.cells[src].visits;

        // 1. Stale batch (wrong node ID): must return None with ZERO mutations to archive or visits.
        let stale_part = Rollout {
            src,
            node: src_node + 99,
            frames: 100,
            p: 0.5,
            inputs: vec![GamePad::default(); 20],
            found: vec![mk_found(k_end1.clone(), 10, 1, [0; 3], 8, false)],
        };
        let nodes_before = a.nodes.len();
        let cells_before = a.cells.len();
        assert!(a.merge_batch(src, vec![stale_part]).is_none());
        assert_eq!(a.nodes.len(), nodes_before, "stale batch must not insert any nodes");
        assert_eq!(a.cells.len(), cells_before, "stale batch must not insert any cells");
        assert_eq!(a.cells[src].visits, visits_before, "stale batch must not credit src");

        // 2. Fresh 2-part batch where part 0 improves `k_src` (changing `cells[src].node`!)
        //    and part 1 adds `k_end2`: BOTH parts must commit atomically and credit `src` ONCE!
        let p0 = Rollout {
            src,
            node: src_node,
            frames: 50, // faster than 100 -> replaces `cells[src].node`!
            p: 0.5,
            inputs: vec![GamePad::default(); 20],
            found: vec![mk_found(k_src.clone(), 10, 1, [0; 3], 8, false)],
        };
        let p1 = Rollout {
            src,
            node: src_node,
            frames: 100,
            p: 0.5,
            inputs: vec![GamePad::default(); 20],
            found: vec![mk_found(k_end2.clone(), 10, 1, [0; 3], 8, false)],
        };
        let merged = a.merge_batch(src, vec![p0, p1]).expect("fresh batch must commit");
        assert_eq!(merged.improved, 1);
        assert_eq!(merged.added, 1);
        assert!(a.find(&k_end2).is_some(), "part 1 must NOT be dropped after part 0 self-improved src");
        assert!((a.cells[src].visits - (visits_before + 1.0)).abs() < 1e-6, "src must be credited once");
    }

    #[test]
    fn coin_pareto_sub_prog_dominates_zero_coin_star_and_lens() {
        let s = dummy_save();
        // obj 0 = Root, obj 1 = Stage (coin_pareto), obj 2 = StarCollect, obj 3 = Lens
        let mut a = Archive::new(&s, &s, vec![(0, 0, 0)], 0)
            .with_groups(vec![0, 1, 1, 1], true)
            .with_milestone_masks(
                vec![0, 0, 0, 0],
                vec![false, false, true, false],
                vec![false, false, false, false],
                vec![false, false, false, false],
                vec![false, true, false, false],
                vec![false, false, false, true],
                vec![None, None, None, None],
                vec![None, Some(50), None, None],
            );
        // 0c near regular star (StarCollect field 1 = 0): near_star_bonus must be 0 while coins < 100!
        let k_star0 = vec![(0, 0, (8 << 8) | 1), (0, 2, 62), (1, 0, 1), (1, 9, 0), (2, 1, 0)];
        // 0c in a BLJ Lens (Lens field 4 = 1): capped at 15 while coins < 100!
        let k_lens0 = vec![(0, 0, (8 << 8) | 1), (0, 2, 62), (1, 0, 2), (1, 9, 0), (3, 4, 1)];
        // 30c normal cell: coins_bonus = (30/5)*6 = 36 > 15 and > 0!
        let k_c30 = vec![(0, 0, (8 << 8) | 1), (0, 2, 62), (1, 0, 3), (1, 9, 30)];
        // 100c near companion star: coins_bonus = 120 + near_star_bonus = 40 -> 160!
        let k_c100_star = vec![(0, 0, (8 << 8) | 1), (0, 2, 62), (1, 0, 4), (1, 9, 100), (2, 1, 0)];

        merge_one(&mut a, mk_found(k_star0.clone(), 50, 1, [0; 3], 8, false));
        merge_one(&mut a, mk_found(k_lens0.clone(), 60, 1, [0; 3], 8, false));
        merge_one(&mut a, mk_found(k_c30.clone(), 120, 1, [0; 3], 8, false));
        merge_one(&mut a, mk_found(k_c100_star.clone(), 300, 1, [0; 3], 8, false));

        let l_star0 = a.cells[a.find(&k_star0).unwrap()].lane as usize;
        let l_lens0 = a.cells[a.find(&k_lens0).unwrap()].lane as usize;
        let l_c30 = a.cells[a.find(&k_c30).unwrap()].lane as usize;
        let l_c100 = a.cells[a.find(&k_c100_star).unwrap()].lane as usize;

        assert_eq!(a.groups[1].lanes[l_star0].sub_prog, 0);
        assert_eq!(a.groups[1].lanes[l_lens0].sub_prog, 15);
        assert_eq!(a.groups[1].lanes[l_c30].sub_prog, 36);
        assert!(a.groups[1].lanes[l_c30].sub_prog > a.groups[1].lanes[l_lens0].sub_prog);
        assert_eq!(a.groups[1].lanes[l_c100].sub_prog, 160);
    }

    #[test]
    fn countdown_object_count_and_hp_boss_drive_sub_prog() {
        let s = dummy_save();
        // obj 0 = Root, obj 1 = Stage, obj 2 = ObjectCount(max_count=4), obj 3 = EyerokPunchEye(max_hp=8)
        let a = Archive::new(&s, &s, vec![(0, 0, 0)], 0)
            .with_groups(vec![0, 1, 1, 1], true)
            .with_milestone_masks(
                vec![0, 0, 1, 3],
                vec![false, false, false, false],
                vec![false, false, false, false],
                vec![false, false, false, false],
                vec![false, true, false, false],
                vec![false, false, false, false],
                vec![None, None, None, None],
                vec![None, Some(50), None, None],
            )
            .with_countdown_bonuses(vec![None, None, Some(4), None], vec![None, None, None, Some(8)]);
        let mut a = a.fresh_like(&s, &s, vec![(0, 0, 0)], 0);

        let k_p4 = vec![(0, 0, (8 << 8) | 1), (0, 2, 60), (1, 0, 1), (2, 0, 4)];
        let k_p2 = vec![(0, 0, (8 << 8) | 1), (0, 2, 60), (1, 0, 2), (2, 0, 2)];
        let k_p0 = vec![(0, 0, (8 << 8) | 1), (0, 2, 60), (1, 0, 3), (2, 0, 0)];
        let k_eye8 = vec![(0, 0, (8 << 8) | 3), (0, 2, 60), (1, 0, 4), (3, 0, 8)];
        let k_eye5 = vec![(0, 0, (8 << 8) | 3), (0, 2, 60), (1, 0, 5), (3, 0, 5)];
        let k_eye0 = vec![(0, 0, (8 << 8) | 3), (0, 2, 60), (1, 0, 6), (3, 0, 0), (3, 1, 2)];

        for (idx, k) in [k_p4.clone(), k_p2.clone(), k_p0.clone(), k_eye8.clone(), k_eye5.clone(), k_eye0.clone()].into_iter().enumerate() {
            merge_one(&mut a, mk_found(k, 50 + idx * 10, 1, [0; 3], 8, false));
        }

        let sub = |k: &Vec<Entry>| a.groups[1].lanes[a.cells[a.find(k).unwrap()].lane as usize].sub_prog;
        assert_eq!(sub(&k_p4), 0);
        assert_eq!(sub(&k_p2), 20);
        assert_eq!(sub(&k_p0), 40);
        assert_eq!(sub(&k_eye8), 0);
        assert_eq!(sub(&k_eye5), 30);
        assert_eq!(sub(&k_eye0), 80);
    }

    #[test]
    fn trial_best_ranks_star_fall_by_landing_frame_for_ccm_s2_and_wf_s4() {
        let s = dummy_save();
        // obj 0 = Root, obj 1 = Busy
        let mut a = Archive::new(&s, &s, vec![(0, 0, 0)], 0)
            .with_busy_ids(vec![false, true]);
        a.trial_from = 0;
        let mut req = [0u8; 26];
        req[3] = 0x02; // CCM S2
        a.trial_goal = Some(crate::config::TrialGoal::Stars { n: 5, zone: None, req_stars: req, rng: crate::config::RngReqs::NONE });

        // High-air grab 2f earlier (f=7560, fall_frames=13 -> effective landing 7573)
        let k_high = vec![(0, 0, (5 << 8) | 1), (0, 2, 5), (1, 0, 6), (1, 2, 13)];
        let mut f_high = mk_found(k_high.clone(), 7559, 0, [3500, -4360, 4650], 8, true);
        f_high.star_bits[3] = 0x02;
        let mut k_high_stored = k_high.clone();
        a.tag_trial_req_key(&mut k_high_stored, &f_high.star_bits);
        merge_one(&mut a, f_high);
        assert_eq!(a.trial_cap, 7573, "trial_cap must include remaining freefall landing frames");
        let hi_id = a.find(&k_high_stored).unwrap();
        assert_eq!(a.verified_trial_best(), Some(hi_id));

        // Low-air grab 2f later (f=7562, fall_frames=5 -> effective landing 7567 < 7573):
        // must NOT be pruned and must beat the high-air grab!
        let k_low = vec![(0, 0, (5 << 8) | 1), (0, 2, 5), (1, 0, 6), (1, 2, 5)];
        let mut f_low = mk_found(k_low.clone(), 7561, 0, [3500, -4459, 4650], 8, true);
        f_low.star_bits[3] = 0x02;
        let mut k_low_stored = k_low.clone();
        a.tag_trial_req_key(&mut k_low_stored, &f_low.star_bits);
        merge_one(&mut a, f_low);
        let lo_id = a.find(&k_low_stored).unwrap();
        assert_eq!(a.trial_cap, 7567);
        assert_eq!(a.verified_trial_best(), Some(lo_id), "faster-landing low-Y grab must beat earlier high-Y grab");
        assert!(
            a.find(&k_high_stored).is_some() && a.find(&k_low_stored).is_some(),
            "both buckets must coexist without eviction"
        );

        // WF S4 case: high-air grab 1f earlier (f=11200, fall=10 -> eff=11210) vs
        // lower-Y grab 1f later (f=11201, fall=5 -> eff=11206 < 11210).
        let mut a2 = Archive::new(&s, &s, vec![(0, 0, 0)], 0)
            .with_busy_ids(vec![false, true]);
        a2.trial_from = 0;
        let mut req_wf = [0u8; 26];
        req_wf[1] = 0x08; // WF S4
        a2.trial_goal = Some(crate::config::TrialGoal::Stars { n: 6, zone: None, req_stars: req_wf, rng: crate::config::RngReqs::NONE });
        let k_wf_hi = vec![(0, 0, (24 << 8) | 1), (0, 2, 6), (1, 0, 6), (1, 2, 10)];
        let mut f_wf_hi = mk_found(k_wf_hi.clone(), 11199, 0, [0, 470, 0], 8, true);
        f_wf_hi.star_bits[1] = 0x08;
        merge_one(&mut a2, f_wf_hi);
        assert_eq!(a2.trial_cap, 11210);
        let k_wf_lo = vec![(0, 0, (24 << 8) | 1), (0, 2, 6), (1, 0, 6), (1, 2, 5)];
        let mut f_wf_lo = mk_found(k_wf_lo.clone(), 11200, 0, [0, 320, 0], 8, true);
        f_wf_lo.star_bits[1] = 0x08;
        let mut k_wf_lo_stored = k_wf_lo.clone();
        a2.tag_trial_req_key(&mut k_wf_lo_stored, &f_wf_lo.star_bits);
        merge_one(&mut a2, f_wf_lo);
        let wf_lo_id = a2.find(&k_wf_lo_stored).unwrap();
        assert_eq!(a2.trial_cap, 11206);
        assert_eq!(a2.verified_trial_best(), Some(wf_lo_id));
    }

    #[test]
    fn damaged_tier_credit_preserves_anti_farming_and_credits_damaged_progress_and_improvements() {
        let mut a = mk_archive();
        let merge_from = |a: &mut Archive, src: usize, f: Found| {
            let n = f.t + 1;
            let node = a.cells[src].node as usize;
            let frames = a.cells[src].frames;
            a.merge(Rollout {
                src,
                node,
                frames,
                p: a.cells[src].p(),
                inputs: vec![GamePad::default(); n],
                found: vec![f],
            })
        };

        // 1. Healthy root (wedges=8) -> newly damaged cell (wedges=4, added=true):
        //    anti-damage-farming invariant preserved (`m.added == 0, m.changed == 0`).
        let k_fresh = vec![(0, 0, 100)];
        let m_fresh = merge_from(&mut a, 0, mk_found(k_fresh.clone(), 50, 1, [0; 3], 4, false));
        assert_eq!((m_fresh.added, m_fresh.changed, m_fresh.improved, m_fresh.advanced), (0, 0, 0, false));
        let d_fresh = a.find_tier(&k_fresh, true).expect("damaged cell inserted");
        assert!(a.unvisited_bonus_eligible(&a.cells[d_fresh]), "damaged cell with no healthy sibling gets unvisited bonus");

        // 2. Already-damaged cell (wedges=5) -> new cell at wedges=5 (added=true):
        //    non-degrading progress in a damaged-entry stage (e.g. LLL Volcano) IS credited!
        let k_entry5 = vec![(0, 0, 200)];
        let _ = merge_from(&mut a, 0, mk_found(k_entry5.clone(), 40, 1, [0; 3], 5, false));
        let d5 = a.find_tier(&k_entry5, true).expect("5-wedge entry cell present");
        let k_next5 = vec![(0, 0, 201)];
        let m_next5 = merge_from(&mut a, d5, mk_found(k_next5.clone(), 10, 1, [0; 3], 5, false));
        assert_eq!(
            (m_next5.added, m_next5.changed, m_next5.improved, m_next5.advanced),
            (1, 1, 0, true),
            "non-degrading progress from already-damaged state must earn full Thompson/group credit"
        );

        // Taking ADDITIONAL damage from wedges=5 -> wedges=2 on a new bucket (`added=true`)
        // still does not farm novelty credit.
        let k_lava2 = vec![(0, 0, 202)];
        let m_lava2 = merge_from(&mut a, d5, mk_found(k_lava2.clone(), 12, 1, [0; 3], 2, true));
        assert_eq!((m_lava2.added, m_lava2.changed, m_lava2.improved), (0, 0, 0));
        let d2 = a.find_tier(&k_lava2, true).expect("2-wedge lava cell present");
        assert_eq!(a.cells[d2].frames, a.cells[d5].frames + 13);

        // 3. Damaged cell (wedges=2) improved to fewer frames (`added=false`):
        //    strict frame improvements MUST be credited (`m.improved == 1, m.changed == 1`)!
        let m_imp = merge_from(&mut a, d5, mk_found(k_lava2.clone(), 5, 1, [0; 3], 2, true));
        assert_eq!(
            (m_imp.added, m_imp.changed, m_imp.improved),
            (0, 1, 1),
            "strict frame improvement on damaged cell must credit m.improved and m.changed"
        );
        assert_eq!(a.cells[d2].frames, a.cells[d5].frames + 6);

        // Adding a healthy sibling for `k_fresh` disables `unvisited_bonus_eligible` on the damaged duplicate.
        let _ = merge_from(&mut a, 0, mk_found(k_fresh.clone(), 80, 1, [0; 3], 8, false));
        assert!(
            !a.unvisited_bonus_eligible(&a.cells[d_fresh]),
            "damaged cell with a healthy sibling must not claim unvisited bonus"
        );
    }
}

#[cfg(test)]
mod v98_riding_harvest_tests {
    use super::*;
    use crate::testutil::{obj, st, with_objects};

    /// v98 Fix 1: riding a shell with >= 8 live `bhvMovingYellowCoin` and < 100 coins
    /// boosts the new cell's prior mean; anything else leaves it unchanged.
    #[test]
    fn riding_harvest_flag_and_prior_boost() {
        let coins = |n: usize| (0..n).map(|i| obj("bhvMovingYellowCoin", 20 + i as u16, [i as f32 * 100.0, 0.0, 0.0])).collect::<Vec<_>>();
        let riding = |n: usize, c: i16| {
            let mut s = with_objects(st([0.0; 3], 40.0, 10, 1, 0), coins(n));
            s.action = 0x20C0_0000 | obrrt_core::layout::ACT_FLAG_RIDING_SHELL | 0x0400_0000;
            s.coins = c;
            s
        };
        assert!(riding_harvest(&riding(8, 40)));
        assert!(riding_harvest(&riding(12, 99)));
        assert!(!riding_harvest(&riding(7, 40)), "< 8 live meadow coins");
        assert!(!riding_harvest(&riding(12, 100)), "100 coins reached");
        let mut walk = riding(12, 40);
        walk.action = 0x0400_0440;
        assert!(!riding_harvest(&walk), "not riding");
        let mut blind = riding(12, 40);
        blind.objects = None;
        assert!(!riding_harvest(&blind), "no object snapshot");
        // v99: >= 8 meadow coins loaded but none within 600u: riding away from coins.
        let mut away = riding(12, 40);
        away.pos = [5000.0, 0.0, 0.0];
        assert!(!riding_harvest(&away), "no live coin within RIDING_HARVEST_NEAR_RADIUS");
        // One static yellow coin close by is enough for near_coins >= 1.
        let mut static_near = away.clone();
        std::sync::Arc::make_mut(static_near.objects.as_mut().unwrap()).push(obj("bhvYellowCoin", 90, [5300.0, 0.0, 0.0]));
        assert!(riding_harvest(&static_near));
        // A coin at exactly 601u does not count.
        let mut edge = away.clone();
        std::sync::Arc::make_mut(edge.objects.as_mut().unwrap()).push(obj("bhvMovingYellowCoin", 91, [5601.0, 0.0, 0.0]));
        assert!(!riding_harvest(&edge));

        let m = 0.4;
        assert_eq!(cell_prior(m, false), (2.0 * m, 2.0 * (1.0 - m)));
        let (a, b) = cell_prior(m, true);
        let boosted_mean = a / (a + b);
        assert!((boosted_mean - m * RIDING_HARVEST_BOOST).abs() < 1e-5, "{boosted_mean}");
        assert!((1.5..=2.0).contains(&RIDING_HARVEST_BOOST));
        // Capped, never below the unboosted prior, always a valid Beta.
        let (a, b) = cell_prior(0.9, true);
        assert!(a / (a + b) <= 0.95 + 1e-6 && a / (a + b) >= 0.9 - 1e-6 && b > 0.0);
    }

    #[test]
    fn v124_striped_buckets_per_bucket_concurrency() {
        let mut stripes = Vec::with_capacity(BUCKET_STRIPES);
        for _ in 0..BUCKET_STRIPES {
            stripes.push(Mutex::new(HashMap::new()));
        }
        let dummy = super::tests::dummy_save();
        let sb = Arc::new(StripedBuckets {
            stripes,
            packer: Arc::new(Packer::new(&dummy, 0)),
            hot: Arc::new(PriorityCache::new(0)),
            remat: Arc::new(Mutex::new(Vec::new())),
            save_budget: 0,
            remat_frames: REMAT_FRAMES,
            corridor: None,
            stage_ids: vec![false, true],
            stage_max_frames: Vec::new(),
            stage_max_zone_frames: Vec::new(),
            enforce_stage_barriers: AtomicBool::new(false),
            trial_goal: None,
            trial_from: 0,
            trial_cap: AtomicU32::new(u32::MAX),
            next_terminal_tag: AtomicU32::new(1),
        });
        // 16 concurrent threads updating 16 disjoint buckets + racing on 1 shared bucket.
        std::thread::scope(|scope| {
            for tid in 0..16u32 {
                let s = sb.clone();
                scope.spawn(move || {
                    let priv_key = vec![(0u16, 0u8, tid as i32)];
                    for f in (100..200u32).rev() {
                        assert!(s.wanted_tier(&priv_key, f, false));
                        s.record_cell(&priv_key, f, 0, false);
                        assert!(!s.wanted_tier(&priv_key, f, false));
                    }
                    // Race on shared key (id=0, f=0, v=999): lowest frame must win.
                    let shared_key = vec![(0u16, 0u8, 999)];
                    let my_f = 500 - tid * 5;
                    s.record_cell(&shared_key, my_f, 0, false);
                });
            }
        });
        let shared_key = vec![(0u16, 0u8, 999)];
        let min_f = 500 - 15 * 5;
        assert!(!sb.wanted_tier(&shared_key, min_f, false), "fastest frame {min_f} must be kept");
        assert!(sb.wanted_tier(&shared_key, min_f - 1, false), "strictly faster frame must be wanted");
        // Healthy at f=min_f dominates damaged at f>=min_f, while faster damaged is still wanted.
        assert!(!sb.wanted_tier(&shared_key, min_f, true));
        assert!(sb.wanted_tier(&shared_key, min_f - 1, true));
    }

    #[test]
    fn v129_discounted_lens_thompson_and_median_warm_condensation() {
        let dummy = super::tests::dummy_save();
        let mut a = Archive::new(&dummy, &dummy, vec![(0, 0, 0)], 0);
        let c_imp = a.add_cell(vec![(0, 0, 1)].into(), 0, 10, 1.0, 1.0, 0, false, [0, 0, 0], 8, false, 0, 0, 0, 0, 0, 0, None);
        let c_sprawl = a.add_cell(vec![(0, 0, 2)].into(), 0, 10, 1.0, 1.0, 0, false, [100, 0, 0], 8, false, 0, 0, 0, 0, 0, 0, None);

        // 1. Improvement-weighted credit: real frame improvement (1.0) strictly outranks sideways sprawl (0.35).
        let imp = Merged { changed: 1, added: 0, improved: 1, advanced: false };
        let sprawl = Merged { changed: 1, added: 1, improved: 0, advanced: false };
        for _ in 0..20 {
            a.credit(c_imp, &imp);
            a.credit(c_sprawl, &sprawl);
        }
        assert!(a.cells[c_imp].p() > 0.90, "improving cell p={}", a.cells[c_imp].p());
        assert!(a.cells[c_sprawl].p() < 0.45, "sprawl-only cell p={}", a.cells[c_sprawl].p());

        // 2. Discounted Lane Thompson: after early wins then 100 misses, Lane cools below 0.35 (not stuck at 0.50).
        let miss = Merged::default();
        for _ in 0..80 {
            a.credit(c_imp, &imp);
        }
        for _ in 0..100 {
            a.credit(c_imp, &miss);
        }
        let lane = &a.groups[0].lanes[a.cells[c_imp].lane as usize];
        assert!(lane.succ / lane.visits < 0.30, "discounted lane must cool down, got {}/{}", lane.succ, lane.visits);

        // 3. Median many-to-one warm-start: outlier (visits=500, p=0.99) cannot hijack median of 5 cells!
        let c_warm = a.add_cell(vec![(0, 0, 3)].into(), 0, 10, 1.0, 1.0, 0, false, [200, 0, 0], 8, false, 0, 0, 0, 0, 0, 0, None);
        let mut samples = HashMap::new();
        samples.insert(c_warm, vec![(4.0, 0.10), (6.0, 0.20), (8.0, 0.25), (10.0, 0.30), (500.0, 0.99)]);
        let n = a.apply_median_warm_posteriors(&samples);
        assert_eq!(n, 1);
        assert!((a.cells[c_warm].visits - 8.0).abs() < 1e-5, "median visits=8.0, got {}", a.cells[c_warm].visits);
        assert!((a.cells[c_warm].succ - 2.0).abs() < 1e-5, "median succ=8*0.25=2.0, got {}", a.cells[c_warm].succ);
    }

    #[test]
    fn ga_fallback_does_not_inflate_lane_succ() {
        let dummy = super::tests::dummy_save();
        let mut a = Archive::new(&dummy, &dummy, vec![(0, 0, 0)], 0);
        let c0 = a.add_cell(vec![(0, 0, 1)].into(), 0, 10, 1.0, 1.0, 0, false, [0, 0, 0], 8, false, 0, 0, 0, 0, 0, 0, None);
        let lane_idx = a.cells[c0].lane as usize;
        // Empty-space novelty/improvement from a GA-fallback pellet does NOT inflate lane.succ.
        let m_sprawl = Merged { changed: 2, added: 1, improved: 1, advanced: false };
        a.credit_inner(c0, &m_sprawl, false);
        assert_eq!(a.groups[0].lanes[lane_idx].visits, 1.0);
        assert_eq!(a.groups[0].lanes[lane_idx].succ, 0.0);
        // Real milestone advance STILL earns lane credit even on fallback.
        let m_adv = Merged { changed: 1, added: 1, improved: 0, advanced: true };
        a.credit_inner(c0, &m_adv, false);
        assert_eq!(a.groups[0].lanes[lane_idx].visits, 2.0);
        assert_eq!(a.groups[0].lanes[lane_idx].succ, 1.0);
    }

    #[test]
    fn v145_lane_calibrated_prior_replaces_parent_chain() {
        let dummy = super::tests::dummy_save();
        let mut a = Archive::new(&dummy, &dummy, vec![(0, 0, 0)], 0);
        let src = a.add_cell(
            vec![(0, 0, 0)].into(), 0, 100, 1.0, 1.0, 0, false,
            [0, 0, 0], 8, false, 0, 0, 0, 0, 0, 0, None,
        );
        a.cells[src].visits = 10.0;
        a.cells[src].succ = 8.0;
        a.cells[src].a0 = 1.0;
        a.cells[src].b0 = 1.0;
        let inflated_p = a.cells[src].p();
        assert!(inflated_p > 0.70, "setup: parent p={inflated_p:.2} should be inflated");

        let lane_idx = a.cells[src].lane as usize;
        let group_idx = a.cells[src].group as usize;
        a.groups[group_idx].lanes[lane_idx].visits = 50.0;
        a.groups[group_idx].lanes[lane_idx].succ = 13.0;

        let rate = a.lane_base_rate(group_idx, lane_idx);
        assert!((rate - 0.26).abs() < 0.01, "lane_base_rate={rate:.3}, expected ~0.26");

        let found = Found {
            key: vec![(0, 0, 1)],
            group: 0,
            wedges: 8,
            ..Default::default()
        };
        let parent_node = a.cells[src].node as usize;
        let (child_id, _) = a.insert(found, 110, parent_node, &[sm64_binds::GamePad::default()], false).unwrap();

        let child = &a.cells[child_id];
        let child_p = child.p();
        assert!(child_p < 0.55, "v145: child prior mean={child_p:.3} must be < 0.55 (lane-calibrated)");
        assert!(child_p > 0.10, "v145: child prior mean={child_p:.3} must be > 0.10");

        let default_rate = a.lane_base_rate(99, 99);
        assert!((default_rate - 0.25).abs() < 1e-6, "missing lane should default to 0.25");

        a.groups[group_idx].lanes[lane_idx].visits = 20.0;
        a.groups[group_idx].lanes[lane_idx].succ = 18.0;
        assert!(a.lane_base_rate(group_idx, lane_idx) <= 0.50 + 1e-6);

        a.groups[group_idx].lanes[lane_idx].succ = 0.1;
        assert!(a.lane_base_rate(group_idx, lane_idx) >= 0.05 - 1e-6);
    }
}

/// Regression tests of the core audit's P0 findings.
#[cfg(test)]
mod p0_tests {
    use super::tests::dummy_save;
    use super::*;
    use rand::SeedableRng;
    use rand::rngs::SmallRng;

    fn found(key: Vec<Entry>, group: u16) -> Found {
        Found { key, group, wedges: 8, ..Default::default() }
    }

    fn busy(key: Vec<Entry>, group: u16) -> Found {
        Found { busy: true, ..found(key, group) }
    }

    /// Inserts `f` at `frames` from power-on; the cell's index.
    fn put(a: &mut Archive, f: Found, frames: u32) -> usize {
        a.insert(f, frames, 0, &vec![GamePad::default(); frames as usize], false).expect("wanted").0
    }

    fn rollout(a: &Archive, src: usize, node: usize, found: Vec<Found>) -> Rollout {
        let frames = a.nodes[node].frames;
        Rollout { src, node, frames, p: 0.5, inputs: vec![GamePad::default(); 8], found }
    }

    /// Groups 1 and 2 are Stages with these `stage_bonus`es.
    fn two_stages(bonus: [i32; 2]) -> Archive {
        let s = dummy_save();
        Archive::new(&s, &s, vec![(0, 0, 0)], 0)
            .with_groups(vec![0, 1, 2], true)
            .with_milestone_masks(
                vec![0; 3], vec![], vec![], vec![], vec![false, true, true], vec![], vec![],
                vec![None, Some(bonus[0]), Some(bonus[1])],
            )
    }

    #[test]
    fn stage_prog_is_lexicographic_so_a_bonus_never_outranks_a_star() {
        // TTC (bonus 76) at 50 stars, then the hub (bonus 54) with TTC's star collected.
        let mut a = two_stages([76, 54]);
        put(&mut a, found(vec![(0, 1, 2), (0, 2, 50), (1, 0, 1)], 1), 100);
        put(&mut a, found(vec![(0, 1, 2), (0, 2, 51), (2, 0, 1)], 2), 200);
        assert!(a.groups[2].max_prog > a.groups[1].max_prog);
        assert_eq!(a.global_max_prog, a.groups[2].max_prog);
        let mut rng = SmallRng::seed_from_u64(1);
        let hub = (0..1000).filter(|_| a.cells[a.select_with_frontier(&mut rng, 4, 1.0)].group == 2).count();
        assert!(hub > 650, "the 51-star hub is the frontier: {hub}");

        // Each field outranks everything below it, whatever the atlas declares.
        let p = pack_stage_prog;
        assert!(p(1, 0, 0, 0) > p(0, 120, 1, i32::MAX));
        assert!(p(2, 51, 0, 0) > p(2, 50, 1, 5000));
        assert!(p(2, 50, 1, 0) > p(2, 50, 0, i32::MAX));
        assert!(p(2, 50, 0, 5000) > p(2, 50, 0, 1000) && p(2, 50, 0, 77) > p(2, 50, 0, 76));
        assert!(p(0, 0, 0, -5) == p(0, 0, 0, 0) && p(0, 0, 0, 0) > BUSY_PROG);
    }

    #[test]
    fn a_landed_throw_is_not_a_sub_prog_regression() {
        let s = dummy_save();
        // obj 1 = Stage, obj 2 = Boss (field 4 = HP). Root field 5 = holding.
        let mut a = Archive::new(&s, &s, vec![(0, 0, 0)], 0)
            .with_groups(vec![0, 1, 1], true)
            .with_milestone_masks(
                vec![0, 0, 1 << 4], vec![], vec![false, false, true], vec![], vec![false, true, false], vec![],
                vec![None; 3], vec![None, Some(10), None],
            );
        // Grab at HP 3, hit, grab at HP 2, hit, grab at HP 1, kill.
        let lanes: Vec<(i32, u32)> = [(1, 3), (0, 2), (1, 2), (0, 1), (1, 1), (0, 0)]
            .into_iter()
            .enumerate()
            .map(|(i, (hold, hp))| {
                let c = put(&mut a, found(vec![(0, 0, 34 << 8 | 1), (0, 5, hold), (1, 0, i as i32), (2, 4, hp)], 1), 10 + i as u32);
                (a.groups[1].lanes[a.cells[c].lane as usize].sub_prog, a.cells[c].lane)
            })
            .collect();
        assert!(lanes.windows(2).all(|w| w[1].0 >= w[0].0), "the fight must never score backwards: {lanes:?}");
        assert!(lanes[1].0 > lanes[0].0, "a hit beats the hold that set it up: {lanes:?}");
        assert_ne!(lanes[1].1, lanes[2].1, "holding is still a lane of its own");
    }

    #[test]
    fn shell_seed_rollouts_from_a_child_node_merge_instead_of_going_stale() {
        let mut a = two_stages([0, 0]);
        let src = put(&mut a, found(vec![(0, 0, 1)], 1), 10);
        // As `populate_shell_landing_seeds`: the landing state is a node below the cell's.
        let child = a.push_node(&mut Found::default(), 15, a.cells[src].node as usize, &[GamePad::default(); 5], false) as usize;
        assert_ne!(a.cells[src].node as usize, child);

        let new = |x| vec![found(vec![(0, 0, x)], 1)];
        let parts = vec![rollout(&a, src, child, new(2))];
        let m = a.merge_batch_for(src, src, parts, true).expect("a detached anchor is not stale");
        assert_eq!((m.added, a.stale, a.cells[src].visits), (1, 0, 1.0));
        let c = a.find(&[(0, 0, 2)]).expect("its cell is in the archive");
        assert_eq!((a.cells[c].frames, a.nodes[a.cells[c].node as usize].parent), (16, child as i32));

        // Any other job from a node the cell no longer holds is still stale.
        let parts = vec![rollout(&a, src, child, new(3))];
        assert!(a.merge_batch_for(src, src, parts, false).is_none());
        assert_eq!(a.stale, 1);
        assert!(a.find(&[(0, 0, 3)]).is_none());
    }

    /// Obj 1 is a `key_coin_pareto` Stage, as `(coins, frames)` states of one bucket.
    fn coin_stage() -> Archive {
        let s = dummy_save();
        Archive::new(&s, &s, vec![(0, 0, 0)], 0)
            .with_groups(vec![0, 1], true)
            .with_milestone_masks(
                vec![0; 2], vec![], vec![], vec![], vec![false, true], vec![], vec![], vec![None, Some(10)],
            )
    }

    fn coins(c: i32) -> Vec<Entry> {
        vec![(0, 0, 9 << 8 | 1), (1, 0, 7), (1, 9, c)]
    }

    #[test]
    fn a_thinned_coin_pareto_point_never_returns_slower() {
        let mut a = coin_stage();
        let sb = a.attach_striped_buckets();
        for i in 1..=COIN_PARETO_MAX as i32 {
            put(&mut a, found(coins(i * 10), 1), 80 + 20 * i as u32);
        }
        a.take_dirty_gpu();
        let i = COIN_PARETO_MAX as i32 + 1;
        put(&mut a, found(coins(i * 10), 1), 80 + 20 * i as u32);
        let victim = a.cells.iter().position(|c| c.thinned).expect("one point over the width is thinned");
        let (c, f, node) = (a.cells[victim].coins as i32, a.cells[victim].frames, a.cells[victim].node);
        assert!(a.cells[victim].dominated);
        assert!(a.take_dirty_gpu().1.contains(&(victim as u32)), "the GPU table must drop the victim");

        // Slower (or equal) than the thinned point: refused here and by the workers' index,
        // live or rebuilt, and never an improvement.
        for slower in [f, f + 10] {
            assert!(!a.wanted_tier(&coins(c), slower, false));
            assert!(!sb.wanted_tier(&coins(c), slower, false));
            assert!(a.insert(found(coins(c), 1), slower, 0, &[], false).is_none());
        }
        assert_eq!((a.cells[victim].frames, a.cells[victim].node, a.replaced), (f, node, 0));
        a.detach_striped_buckets();
        let rebuilt = a.attach_striped_buckets();
        assert!(!rebuilt.wanted_tier(&coins(c), f + 10, false));

        // Faster: a real improvement, in the same slot, and no longer a tombstone.
        assert!(a.wanted_tier(&coins(c), f - 5, false) && rebuilt.wanted_tier(&coins(c), f - 5, false));
        let (i, added) = a.insert(found(coins(c), 1), f - 5, 0, &[], false).unwrap();
        assert_eq!((i, added, a.cells[i].frames, a.replaced), (victim, false, f - 5, 1));
    }

    #[test]
    fn find_tiers_looks_in_the_coin_pareto_bucket() {
        let mut a = coin_stage();
        let h = put(&mut a, found(coins(30), 1), 50);
        let d = put(&mut a, Found { wedges: 3, ..found(coins(30), 1) }, 40);
        assert_eq!(a.find_tiers(&coins(30)), (Some(h), Some(d)));
        assert_eq!(a.find_tiers(&coins(20)), (None, None), "exact coins");
        assert!(!a.unvisited_bonus_eligible(&a.cells[d]), "it has a healthy sibling");
    }

    #[test]
    fn thinning_spares_the_trial_best() {
        let mut a = coin_stage();
        for i in 1..=COIN_PARETO_MAX as i32 {
            put(&mut a, found(coins(i * 10), 1), 80 + 20 * i as u32);
        }
        // The point that goes next (first of the equal gaps).
        a.trial_best = a.find_tier(&coins(20), false);
        let i = COIN_PARETO_MAX as i32 + 1;
        put(&mut a, found(coins(i * 10), 1), 80 + 20 * i as u32);
        assert!(a.cells.iter().any(|c| c.thinned));
        assert!(!a.cells[a.trial_best.unwrap()].dominated);
    }

    #[test]
    fn a_faster_busy_cell_is_pressed_through_again() {
        let mut a = two_stages([0, 0]);
        put(&mut a, found(vec![(0, 0, 1), (0, 2, 5)], 1), 10);
        let dance = vec![(0, 0, 1), (0, 2, 6)];
        let b = put(&mut a, busy(dance.clone(), 1), 100);
        assert_eq!(a.next_pending_busy(0, 0), Some(b));
        // Another worker has it.
        a.set_in_flight_busy(b as u32, true);
        assert_eq!(a.next_pending_busy(0, 0), None, "one press at a time");
        a.set_in_flight_busy(b as u32, false);
        // Pressed through.
        let parts = vec![rollout(&a, b, a.cells[b].node as usize, vec![])];
        a.merge_batch(b, parts).unwrap();
        assert!(a.cells[b].pressed);
        assert_eq!(a.next_pending_busy(0, 0), None);
        // A faster star dance: `visits` keeps a quarter, but it needs its own press.
        assert_eq!(put(&mut a, busy(dance, 1), 90), b);
        assert!(a.cells[b].visits > 0.0 && !a.cells[b].pressed);
        assert_eq!(a.next_pending_busy(0, 0), Some(b));
        assert_eq!(a.pending_busy.iter().filter(|&&i| i == b as u32).count(), 1);
        let mut rng = SmallRng::seed_from_u64(3);
        let picks = (0..1000).filter(|_| a.select_with_frontier(&mut rng, 4, 1.0) == b).count();
        assert!(picks > 400, "{picks}");
    }

    #[test]
    fn busy_cells_out_of_the_window_or_at_the_goal_do_not_hijack_trials() {
        let mut a = two_stages([0, 0]);
        let ok = put(&mut a, found(vec![(0, 0, 1), (0, 2, 5)], 1), 100);
        let early = put(&mut a, busy(vec![(0, 0, 1), (0, 2, 7)], 1), 50);
        let mut rng = SmallRng::seed_from_u64(4);
        assert_eq!(a.next_pending_busy(0, 0), Some(early), "no trial yet");
        assert_eq!(a.next_pending_busy(60, 0), None, "outside the local window");
        a.trial_from = 60;
        assert_eq!(a.next_pending_busy(0, 0), None, "before the trial");
        for _ in 0..200 {
            assert_eq!(a.select_trial(&mut rng, 4, 1.0, 0, 0), Some(ok));
        }
        // A busy star grab that already meets the goal ends the trial: nothing to press.
        let goal = put(&mut a, busy(vec![(0, 0, 1), (0, 2, 8)], 1), 120);
        assert_eq!(a.next_pending_busy(0, 0), Some(goal));
        a.trial_goal = Some(crate::config::TrialGoal::parse("stars:8").unwrap());
        assert_eq!(a.next_pending_busy(0, 0), None);
        // Dominated.
        a.trial_goal = None;
        a.cells[goal].dominated = true;
        assert_eq!(a.next_pending_busy(0, 0), None);
    }

    #[test]
    fn the_busy_queue_is_bounded_and_drops_the_lowest_progress() {
        let mut a = two_stages([0, 0]);
        let first = put(&mut a, busy(vec![(0, 0, 0), (0, 2, 1)], 1), 10);
        for i in 1..PENDING_BUSY_MAX as i32 + 50 {
            put(&mut a, busy(vec![(0, 0, i), (0, 2, 2)], 1), 10);
        }
        assert_eq!(a.pending_busy.len(), PENDING_BUSY_MAX);
        assert!(!a.pending_busy.contains(&(first as u32)), "the 1-star entry goes first");
        let last = a.cells.len() - 1;
        assert_eq!(a.next_pending_busy(0, 0), Some(last), "new entries still get in");
        // Less progress than everything queued: not worth an eviction.
        let low = put(&mut a, busy(vec![(0, 0, -1), (0, 2, 1)], 1), 10);
        assert!(!a.pending_busy.contains(&(low as u32)));
    }

    #[test]
    fn a_dead_singleton_lane_loses_its_rarity_bonus() {
        let mut dead = Lane::new(0, 0);
        dead.cells = vec![0];
        let fresh = {
            let mut l = Lane::new(0, 0);
            l.cells = vec![0];
            l
        };
        dead.visits = 200.0;
        let mut healthy = Lane::new(0, 0);
        healthy.cells = (0..100).collect();
        (healthy.visits, healthy.succ) = (200.0, 60.0);
        let mut rng = SmallRng::seed_from_u64(7);
        for _ in 0..2000 {
            assert!(dead.sample(&mut rng) < healthy.sample(&mut rng));
            assert!(fresh.sample(&mut rng) >= 0.25, "a new milestone keeps the whole bonus");
        }
    }

    #[test]
    fn fresh_like_keeps_the_route_policy() {
        let policy = crate::route_graph::AllowedSubsets::default().with_allowed_zones([7]);
        let mut a = two_stages([0, 0]);
        a.set_route_policy(Some(Arc::new(policy)));
        a.drop_stale = false;
        let s = dummy_save();
        let mut b = a.fresh_like(&s, &s, vec![(0, 0, 0)], 0);
        assert!(!b.drop_stale);
        assert!(b.insert(Found { zone: 7, ..found(vec![(0, 2, 9)], 1) }, 5, 0, &[], false).is_some());
        assert!(b.insert(Found { zone: 8, ..found(vec![(0, 2, 8)], 1) }, 5, 0, &[], false).is_none(), "still gated");
    }

    #[test]
    fn verified_trial_best_is_never_a_dominated_cell() {
        let mut a = two_stages([0, 0]);
        a.trial_goal = Some(crate::config::TrialGoal::parse("stars:5").unwrap());
        let slow = put(&mut a, Found { wedges: 3, ..found(vec![(0, 2, 5), (1, 0, 1)], 1) }, 50);
        assert_eq!(a.verified_trial_best(), Some(slow));
        // Same frame, healthy: dominates it without beating `trial_cap`.
        let best = put(&mut a, found(vec![(0, 2, 5), (1, 0, 1)], 1), 50);
        assert!(a.cells[slow].dominated && a.trial_best == Some(slow));
        assert_eq!(a.verified_trial_best(), Some(best));
    }

    #[test]
    fn new_cells_take_their_prior_from_the_lane_they_land_in() {
        // Root field 3 separates the lanes.
        let mut a = two_stages([0, 0]);
        a.milestone_masks[0] = 1 << 3;
        let key = |lane, x| vec![(0, 0, x), (0, 3, lane)];
        let src = put(&mut a, found(key(0, 0), 1), 10);
        let l0 = a.cells[src].lane as usize;
        (a.groups[1].lanes[l0].visits, a.groups[1].lanes[l0].succ) = (50.0, 1.0);
        let from_src = |a: &mut Archive, key: Vec<Entry>| {
            let parts = vec![rollout(a, src, a.cells[src].node as usize, vec![found(key.clone(), 1)])];
            a.merge_batch(src, parts).unwrap();
            a.find(&key).unwrap()
        };
        let prior = |a: &Archive, i: usize| a.cells[i].a0 / (a.cells[i].a0 + a.cells[i].b0);
        let first = from_src(&mut a, key(1, 1));
        assert!((prior(&a, first) - LANE_RATE_UNKNOWN).abs() < 1e-6, "a new lane starts at the default, not at 0.05");
        let l1 = a.cells[first].lane as usize;
        (a.groups[1].lanes[l1].visits, a.groups[1].lanes[l1].succ) = (50.0, 20.0);
        let second = from_src(&mut a, key(1, 2));
        assert!((prior(&a, second) - 0.4).abs() < 1e-6, "{}", prior(&a, second));
    }

    #[test]
    fn a_snapped_expansion_credits_the_cell_thompson_selected() {
        let mut a = two_stages([0, 0]);
        let selected: Vec<usize> = (1..=4).map(|x| put(&mut a, found(vec![(0, 0, x)], 1), 10)).collect();
        let near = put(&mut a, found(vec![(0, 0, 99)], 1), 10);
        for job in 0..100 {
            let hit = (job % 4 == 0).then(|| found(vec![(0, 0, 1000 + job)], 1));
            let parts = vec![rollout(&a, near, a.cells[near].node as usize, hit.into_iter().collect())];
            a.merge_batch_for(selected[job as usize % 4], near, parts, false).unwrap();
        }
        let visits: f32 = selected.iter().map(|&i| a.cells[i].visits).sum();
        assert_eq!(visits, 100.0, "one visit per job, all on sampled arms");
        assert_eq!(a.cells[selected[0]].succ, 25.0, "with the outcome of the snapped run");
        assert_eq!(a.cells[selected[1]].succ, 0.0);
        assert_eq!((a.cells[near].visits, a.cells[near].succ), (0.0, 0.0), "it won no draw");
        assert_eq!(a.cells[near].snaps, 100.0, "but the next snaps spread away from it");
    }

    #[test]
    fn snaps_push_the_next_snap_to_another_cell() {
        let mut a = two_stages([0, 0]);
        let at = |x: i16| Found { pos: [x, 0, 0], ..found(vec![(0, 0, 1 + x as i32)], 1) };
        let src = put(&mut a, at(5000), 10);
        let near = put(&mut a, at(0), 10);
        let next = put(&mut a, at(300), 10);
        let mut rng = SmallRng::seed_from_u64(9);
        let mut snap = |a: &Archive| a.find_snap_candidate(src, "Star::Collect", [0.0; 3], false, false, 9, 0, 0, &mut rng);
        assert_eq!(snap(&a), Some(near));
        a.cells[near].snaps = 3.0;
        assert_eq!(snap(&a), Some(next));
    }
}
