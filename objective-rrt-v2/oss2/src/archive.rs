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
}

impl Cell {
    /// Posterior mean of P(an expansion adds or improves another cell).
    pub fn p(&self) -> f32 {
        (self.a0 + self.succ) / (self.a0 + self.b0 + self.visits)
    }

    fn sample(&self, rng: &mut impl Rng) -> f32 {
        let a = self.a0 + self.succ;
        let b = self.b0 + self.visits - self.succ;
        Beta::new(a.max(1e-3), b.max(1e-3)).unwrap().sample(rng)
    }
}

/// A discrete milestone lane inside a Stage group (e.g. `PostPound.extra=2`,
/// `RedCoins=5`, `Bowser.held=1`, `Mips.held=1`, `Door50.side=1`), grouping
/// spatial buckets that share the same non-spatial Facet signature so rare
/// multi-step progress states never get drowned out by thousands of walking cells.
pub struct Lane {
    pub prog: i32,
    pub sub_prog: i32,
    pub cells: Vec<u32>,
    pub visits: f32,
    pub succ: f32,
}

impl Lane {
    fn new(prog: i32, sub_prog: i32) -> Lane {
        Lane { prog, sub_prog, cells: Vec::new(), visits: 0.0, succ: 0.0 }
    }

    fn sample(&self, rng: &mut impl Rng) -> f32 {
        let base = Beta::new(1.0 + self.succ, (1.0 + self.visits - self.succ).max(1e-3)).unwrap().sample(rng);
        // Inverse-size rarity bonus so newly discovered milestone states (few cells)
        // immediately receive focused expansions!
        let rarity = 0.25 / (1.0 + (self.cells.len() as f32).ln().max(0.0));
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
    pub max_prog: i32,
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
            max_prog: i32::MIN,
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
}

/// A state worth keeping, `t + 1` frames into a rollout; `entered` if the zone
/// changed since the previous one (or the rollout's start).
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

/// What merging a rollout did.
#[derive(Default, Clone, Copy)]
pub struct Merged {
    /// Cells added or improved, other than the source.
    pub changed: usize,
    /// Cells added (not just improved), anywhere.
    pub added: usize,
    /// Cells whose best was replaced by a faster state.
    pub improved: usize,
    /// Reached new ground for the source's group (a new cell in it or a later one).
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

fn key_hash(key: &[Entry]) -> u64 {
    let mut h = std::collections::hash_map::DefaultHasher::new();
    key.hash(&mut h);
    h.finish()
}

pub struct Archive {
    pub cells: Vec<Cell>,
    index: HashMap<u64, Slot>,
    pub nodes: Vec<Node>,
    inputs: Vec<GamePad>,
    saves: HashMap<u32, Box<[u8]>>,
    save_bytes: usize,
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
    /// Per-Facet bitmask of discrete milestone fields (non-spatial/non-distance)
    /// used to partition each Stage into Milestone Lanes for 3-level selection.
    milestone_masks: Vec<u32>,
    /// Per-Facet flag: true iff this Facet is a `StarCollect` facet (so states
    /// standing right next to an uncollected spawned star get a dedicated
    /// high-priority Near-Star Milestone Lane).
    star_collect_ids: Vec<bool>,
    /// Per-Facet flag: true iff this Facet is a `Boss` facet (so lower boss HP
    /// and spawned Bowser Keys / Grand Star strictly outrank tail-holding).
    boss_ids: Vec<bool>,
    /// Per-Facet flag: true iff this Facet is a `PurpleSwitchPress` facet (so
    /// pressed temporary-staircase switches get a high-priority Milestone Lane).
    switch_ids: Vec<bool>,
    /// Per-Facet flag: true iff this Facet is a `Stage` facet (so per-Stage
    /// star-gated `red_coins` field 4 contributes to `rc_bonus`).
    stage_ids: Vec<bool>,
    /// Per-Facet flag: true iff this Facet is a `Lens` facet (field 4 = `payoff`).
    lens_ids: Vec<bool>,
    /// Per-Facet optional field index for `held` / `carrying` (local holding).
    held_fields: Vec<Option<u8>>,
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
    packer: Packer,
    /// Speed mode (`OSS_CORRIDOR`): states outside it aren't kept.
    pub corridor: Option<crate::speed::Corridor>,
    /// Speed mode: each node's child nodes (for propagation; None = not kept).
    kids: Option<Vec<Vec<u32>>>,
    /// Speed mode: log replacements (cell, its old node) in `log`.
    pub track: bool,
    pub log: Vec<(u32, u32)>,
    /// Leading-progress `busy` cells (star dances, key dances, save menus,
    /// Bowser 3 ending) queued for immediate 1-shot `PressThrough`!
    pending_busy: Vec<u32>,
    global_max_prog: i32,
    /// Optional Branch-and-Bound time-trial window & target (`OSS_TRIAL_FROM` / `OSS_TRIAL_GOAL`).
    pub trial_from: u32,
    pub trial_goal: Option<crate::config::TrialGoal>,
    pub trial_cap: u32,
    pub trial_best: Option<usize>,
}

impl Archive {
    /// Node 0 and cell 0 are the power-on state, with no inputs. Saves are
    /// stored as their differences from `reference`.
    pub fn new(power_on: &SaveState, reference: &SaveState, key: Vec<Entry>, zone: u32) -> Archive {
        let mut a = Archive {
            cells: Vec::new(),
            index: HashMap::new(),
            nodes: Vec::new(),
            inputs: Vec::new(),
            saves: HashMap::new(),
            save_bytes: 0,
            pending_free: Vec::new(),
            replaced: 0,
            drop_stale: std::env::var("OSS_KEEP_STALE").is_err(),
            stale: 0,
            groups: vec![Group::new()],
            rank: vec![0],
            milestone_masks: Vec::new(),
            star_collect_ids: Vec::new(),
            boss_ids: Vec::new(),
            switch_ids: Vec::new(),
            stage_ids: Vec::new(),
            lens_ids: Vec::new(),
            held_fields: Vec::new(),
            stage_bonuses: Vec::new(),
            stage_progresses: Vec::new(),
            stage_max_frames: Vec::new(),
            stage_max_zone_frames: Vec::new(),
            enforce_stage_barriers: true,
            grouped: true,
            best: Vec::new(),
            entries: HashMap::new(),
            packer: Packer::new(reference, zone),
            corridor: None,
            kids: None,
            track: false,
            log: Vec::new(),
            pending_busy: Vec::new(),
            global_max_prog: i32::MIN,
            trial_from: 0,
            trial_goal: None,
            trial_cap: u32::MAX,
            trial_best: None,
        };
        let save = a.packer.pack(power_on, zone);
        a.put_save(0, save);
        a.nodes.push(Node { parent: -1, start: 0, len: 0, base: 0, replay: 0, users: 0, zone, entry: 0, frames: 0 });
        a.entries.entry(zone).or_default().push(0);
        a.add_cell(key.into(), 0, 0, 1.0, 1.0, 0, false, [0; 3], 8, false);
        a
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

    /// Creates a brand-new empty `Archive` inheriting this archive's exact
    /// Atlas metadata (groups, rank, milestone masks, stage barriers, trial config) —
    /// used by Full-Auto Speedup to refresh cleanly onto a newly improved route between
    /// epochs without reallocating emulator instances.
    pub fn fresh_like(&self, power_on: &SaveState, reference: &SaveState, key: Vec<Entry>, zone: u32) -> Archive {
        let mut a = Archive::new(power_on, reference, key, zone)
            .with_groups(self.rank.clone(), self.grouped)
            .with_milestone_masks(
                self.milestone_masks.clone(),
                self.star_collect_ids.clone(),
                self.boss_ids.clone(),
                self.switch_ids.clone(),
                self.stage_ids.clone(),
                self.lens_ids.clone(),
                self.held_fields.clone(),
                self.stage_bonuses.clone(),
            )
            .with_stage_barriers(self.stage_max_frames.clone(), self.stage_max_zone_frames.clone())
            .with_stage_progresses(self.stage_progresses.clone());
        a.enforce_stage_barriers = self.enforce_stage_barriers;
        a.trial_from = self.trial_from;
        a.trial_goal = self.trial_goal;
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
                (oid, fld, (val / 10).clamp(0, 10)).hash(&mut h);
                continue;
            }
            let mask = self.milestone_masks.get(oid as usize).copied().unwrap_or(0);
            if fld < 32 && (mask & (1u32 << fld)) != 0 {
                (oid, fld, val).hash(&mut h);
            }
            if fld == 1 && val <= 2 && self.star_collect_ids.get(oid as usize).copied().unwrap_or(false) {
                (oid, 99u8, 1i32).hash(&mut h);
            }
            if fld == 10 && val > 0 && self.boss_ids.get(oid as usize).copied().unwrap_or(false) {
                (oid, 98u8, 1i32).hash(&mut h);
            }
        }
        h.finish()
    }

    // ---------- saves ----------

    /// `s` packed against the reference of its area `zone`.
    pub fn pack(&self, s: &SaveState, zone: u32) -> Box<[u8]> {
        self.packer.pack(s, zone)
    }

    pub fn unpack(&self, save: &[u8]) -> Result<SaveState> {
        self.packer.unpack(save)
    }

    fn put_save(&mut self, node: u32, save: Box<[u8]>) {
        self.save_bytes += save.len();
        self.saves.insert(node, save);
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

    /// Frees the saves of the nodes replaced since the last call that nothing
    /// is rebuilt from. Called once a batch of rollouts is merged: a rollout of
    /// the batch may have started from such a node and rebuild its new nodes
    /// from it.
    pub fn free_pending(&mut self) {
        for node in std::mem::take(&mut self.pending_free) {
            if self.nodes[node as usize].users == 0
                && let Some(s) = self.saves.remove(&node)
            {
                self.save_bytes -= s.len();
            }
        }
    }

    /// Makes `game` the state at the end of `node`: its nearest saved
    /// ancestor, then the inputs after it.
    pub fn restore(&self, game: &mut SM64Game, node: usize) -> Result<()> {
        let base = self.nodes[node].base;
        let save = self.saves.get(&base).ok_or_else(|| anyhow::anyhow!("node {node}: its base {base} has no save"))?;
        game.load_state(&self.unpack(save)?)?;
        let mut chain = Vec::new();
        let mut i = node;
        while i != base as usize {
            chain.push(i);
            i = self.nodes[i].parent as usize;
        }
        for &n in chain.iter().rev() {
            for &pad in self.inputs(n) {
                game.step_game(pad)?;
            }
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
            parts.push(self.inputs(node));
            len += parts.last().unwrap().len();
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

    /// The child nodes of `node` (empty unless [`Archive::keep_kids`]).
    pub fn kids(&self, node: usize) -> &[u32] {
        self.kids.as_ref().and_then(|k| k.get(node)).map_or(&[], |v| v.as_slice())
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
    fn find_tiers(&self, key: &[Entry]) -> (Option<usize>, Option<usize>) {
        let Some(slot) = self.index.get(&key_hash(key)) else {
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
    ///   (or in a `key_coin_pareto` Stage, no non-dominated healthy cell has `coins >= c && frames <= f`).
    /// - Damaged (`damaged`): rejected if a healthy cell already dominates it;
    ///   otherwise wanted iff no damaged cell dominates it.
    pub fn wanted_tier(&self, key: &[Entry], frames: u32, damaged: bool) -> bool {
        if let Some(coins) = self.coin_pareto_val(key) {
            let bucket = self.find_pareto_bucket(key);
            if !damaged {
                return !bucket.iter().any(|&i| {
                    let c = &self.cells[i];
                    !c.damaged && !c.dominated && c.coins >= coins && c.frames <= frames
                });
            } else {
                if bucket.iter().any(|&i| {
                    let c = &self.cells[i];
                    !c.damaged && !c.dominated && c.coins >= coins && c.frames <= frames
                }) {
                    return false;
                }
                return !bucket.iter().any(|&i| {
                    let c = &self.cells[i];
                    c.damaged && !c.dominated && c.coins >= coins && c.frames <= frames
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
    /// smallest coin gap.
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
                let prev_c = self.cells[active[pos - 1]].coins as i32;
                let next_c = self.cells[active[pos + 1]].coins as i32;
                let gap = next_c - prev_c;
                if gap < min_gap {
                    min_gap = gap;
                    drop_pos = pos;
                }
            }
            let victim = active.remove(drop_pos);
            self.cells[victim].dominated = true;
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
        });
        let (ky, st) = crate::speed::progress(&self.cells[i]);
        let mut lv_ar = 0i32;
        let mut rc = 0i32;
        let mut coins_bucket = 0i32;
        let mut hold = 0i32;
        let mut ddd = 0i32;
        let mut near_star_bonus = 0i32;
        let mut boss_bonus = 0i32;
        let mut switch_bonus = 0i32;
        for e in self.cells[i].key.iter() {
            if e.0 == 0 {
                match e.1 {
                    0 => lv_ar = e.2,
                    4 => rc = e.2,
                    5 => hold = hold.max(e.2),
                    6 => ddd = e.2,
                    _ => {}
                }
            } else {
                if self.held_fields.get(e.0 as usize).copied().flatten() == Some(e.1) && e.2 > 0 {
                    hold = hold.max(1);
                }
                if self.stage_ids.get(e.0 as usize).copied().unwrap_or(false) {
                    match e.1 {
                        4 => rc = rc.max(e.2),
                        5 => coins_bucket = coins_bucket.max(e.2),
                        9 => coins_bucket = coins_bucket.max(e.2 / 10),
                        _ => {}
                    }
                } else if e.1 == 4 && e.2 >= 1 && self.lens_ids.get(e.0 as usize).copied().unwrap_or(false) {
                    // Lens `payoff` field (e.g. BLJ hyperspeed >= 90): top priority Milestone Lane!
                    switch_bonus = switch_bonus.max(55);
                } else if e.1 == 1 && e.2 <= 2 && self.star_collect_ids.get(e.0 as usize).copied().unwrap_or(false) {
                    near_star_bonus = near_star_bonus.max(40 - e.2 * 5);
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
                (16, _) if stars_i >= 16 && busy => 5000,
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
        let coins_bonus = coins_bucket.clamp(0, 10) * 4;
        let eff_stars = if atlas_stage_bonus.is_none() && keys_i == 1 && ddd == 0 {
            stars_i.min(15)
        } else {
            stars_i
        };
        let stage_prog = keys_i * 1000 + eff_stars * 20 + ddd * 10 + route_stage_bonus;
        let sub_prog = rc_bonus + coins_bonus + hold * 12 + near_star_bonus + boss_bonus + switch_bonus + alt_bonus;
        let g = &mut self.groups[group as usize];
        g.cells.push(i as u32);
        g.best_frames = g.best_frames.min(frames);
        // Only controllable (`!busy`) states advance a Stage's frontier progress:
        // star-dance exit frames inside a course must not let a finished course
        // outrank the hub (`Lobby`/`Basement`) at `stars + 1`!
        let eff_prog = if busy { i32::MIN / 2 } else { stage_prog };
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
        // Queue any new `busy` cell at or ahead of the frontier (star dance,
        // save menu, key grab, unlock dialog, door cutscene, Bowser 3 ending)
        // so PressThrough ALWAYS completes it and never silently drops it!
        if busy && stage_prog >= self.global_max_prog {
            if self.pending_busy.len() >= 256 {
                let cells = &self.cells;
                self.pending_busy.retain(|&bi| cells[bi as usize].visits == 0.0);
            }
            self.pending_busy.push(i as u32);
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
        self.note_best(i);
        i
    }

    /// Adds a cell or replaces a slower one, as a new node under `parent` with
    /// `inputs`. Returns the cell's index if it changed, and whether it is new.
    pub fn insert(&mut self, f: Found, frames: u32, parent: usize, inputs: &[GamePad], src: usize, entered: bool) -> Option<(usize, bool)> {
        let damaged = is_damaged_tier(f.busy, f.wedges, f.lava_boost);
        let entry_frames = if entered { frames } else { self.entry_frames(parent) };
        if !self.admits_time(f.group, frames, entry_frames) || !self.wanted_tier(&f.key, frames, damaged) {
            return None;
        }
        let node = self.nodes.len() as u32;
        let entry = if entered { node } else { self.nodes[parent].entry };
        let (base, replay) = match f.save {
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
        self.nodes.push(Node { parent: parent as i32, start, len: inputs.len() as u32, base, replay, users: 0, zone: f.zone, entry, frames });
        if let Some(k) = self.kids.as_mut() {
            k.push(Vec::new());
            k[parent].push(node);
        }
        if entered {
            self.entries.entry(f.zone).or_default().push(node);
        }
        let m = self.cells[src].p();
        let (a0, b0) = (2.0 * m, 2.0 * (1.0 - m));
        if let Some(coins) = self.coin_pareto_val(&f.key) {
            let bucket = self.find_pareto_bucket(&f.key);
            let mut same_coin_idx = None;
            for &bi in &bucket {
                let c = &mut self.cells[bi];
                if !damaged && c.damaged && c.coins <= coins && c.frames >= frames {
                    c.dominated = true;
                } else if c.damaged == damaged {
                    if c.coins == coins {
                        same_coin_idx = Some(bi);
                    } else if c.coins <= coins && c.frames >= frames {
                        c.dominated = true;
                    }
                }
            }
            if let Some(i) = same_coin_idx {
                let c = &mut self.cells[i];
                let old = std::mem::replace(&mut c.node, node);
                (c.frames, c.a0, c.b0, c.pos) = (frames, a0, b0, f.pos);
                (c.wedges, c.lava_boost, c.dominated, c.coins) = (f.wedges, f.lava_boost, false, coins);
                c.visits *= RESET;
                c.succ *= RESET;
                self.pending_free.push(old);
                self.replaced += 1;
                if self.track {
                    self.log.push((i as u32, old));
                }
                let g = &mut self.groups[self.cells[i].group as usize];
                g.best_frames = g.best_frames.min(frames);
                self.note_best(i);
                self.thin_coin_pareto(&f.key, damaged);
                if self.trial_goal.is_some_and(|tg| tg.met_cell(&self.cells[i].key, self.cells[i].busy))
                    && frames < self.trial_cap
                {
                    self.trial_cap = frames;
                    self.trial_best = Some(i);
                }
                return Some((i, false));
            }
            let key_copy = f.key.clone();
            let added = self.add_cell(f.key.into(), node, frames, a0, b0, f.group, f.busy, f.pos, f.wedges, f.lava_boost);
            self.thin_coin_pareto(&key_copy, damaged);
            if self.trial_goal.is_some_and(|tg| tg.met_cell(&self.cells[added].key, self.cells[added].busy))
                && frames < self.trial_cap
            {
                self.trial_cap = frames;
                self.trial_best = Some(added);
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
        {
            // A healthy state at `<= damaged.frames` strictly Pareto-dominates the damaged tier.
            self.cells[d].dominated = true;
        }
        let existing = if damaged { damaged_idx } else { healthy_idx };
        if let Some(i) = existing {
            let c = &mut self.cells[i];
            let old = std::mem::replace(&mut c.node, node);
            (c.frames, c.a0, c.b0, c.pos) = (frames, a0, b0, f.pos);
            (c.wedges, c.lava_boost, c.dominated) = (f.wedges, f.lava_boost, false);
            c.visits *= RESET;
            c.succ *= RESET;
            self.pending_free.push(old);
            self.replaced += 1;
            if self.track {
                self.log.push((i as u32, old));
            }
            let g = &mut self.groups[self.cells[i].group as usize];
            g.best_frames = g.best_frames.min(frames);
            self.note_best(i);
            if self.trial_goal.is_some_and(|tg| tg.met_cell(&self.cells[i].key, self.cells[i].busy))
                && frames < self.trial_cap
            {
                self.trial_cap = frames;
                self.trial_best = Some(i);
            }
            return Some((i, false));
        }
        let added = self.add_cell(f.key.into(), node, frames, a0, b0, f.group, f.busy, f.pos, f.wedges, f.lava_boost);
        if self.trial_goal.is_some_and(|tg| tg.met_cell(&self.cells[added].key, self.cells[added].busy))
            && frames < self.trial_cap
        {
            self.trial_cap = frames;
            self.trial_best = Some(added);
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

    /// [`Archive::merge`] without the credit, for an expansion made of several
    /// rollouts from one source (a GA attempt's winner and its last
    /// generation's ends): merge each, sum the results ([`Merged::add`]) and
    /// [`Archive::credit`] the source once. None if the rollout is stale
    /// (its source cell was replaced earlier in the batch; dropped, no credit).
    pub fn merge_part(&mut self, r: Rollout) -> Option<Merged> {
        // The source cell was replaced by a faster state earlier in this batch:
        // the rollout started from the slower one, so what it found is mostly
        // slower too. Drop it, with no credit either way.
        if self.drop_stale && self.cells[r.src].node as usize != r.node {
            self.stale += 1;
            return None;
        }
        let (mut parent, mut start, mut entered) = (r.node, 0, false);
        let mut entry_frames = self.entry_frames(r.node);
        let src_group = self.cells[r.src].group as usize;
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
            if let Some((i, added)) = self.insert(f, frames, parent, &r.inputs[start..=t], r.src, entered) {
                (parent, start, entered) = (self.nodes.len() - 1, t + 1, false);
                // Zero Thompson novelty credit for damaged-tier insertions so taking
                // lava damage can never farm `m.added` / `m.changed` / `m.advanced`.
                if !self.cells[i].damaged {
                    m.changed += (i != r.src) as usize;
                    if added {
                        m.added += 1;
                        let g = self.cells[i].group as usize;
                        m.advanced |= g == src_group || self.rank[g] > self.rank[src_group];
                    } else {
                        m.improved += 1;
                    }
                }
            }
        }
        Some(m)
    }

    /// Credits an expansion of `src` that did `m`: one visit, a success if it
    /// added or improved another cell; its group a success if it advanced.
    pub fn credit(&mut self, src: usize, m: &Merged) {
        let src_group = self.cells[src].group as usize;
        let src_lane = self.cells[src].lane as usize;
        let c = &mut self.cells[src];
        c.visits += 1.0;
        c.succ += (m.changed > 0) as u8 as f32;
        let g = &mut self.groups[src_group];
        g.visits += 1.0;
        g.succ += m.advanced as u8 as f32;
        if let Some(l) = g.lanes.get_mut(src_lane) {
            l.visits += 1.0;
            l.succ += (m.changed > 0) as u8 as f32;
        }
    }

    /// Branch-and-Bound time-trial selector (`OSS_TRIAL_FROM` / `OSS_TRIAL_GOAL`):
    /// restricts expansions strictly to `[trial_from .. trial_cap)` and never
    /// expands past a goal cell. Before a first goal hit (`trial_cap == MAX`),
    /// prefers frontier/pending_busy within `[trial_from ..)`; once `trial_cap`
    /// is finite, spreads 75% of Thompson sampling across ALL active cells in
    /// `[trial_from .. trial_cap)` so the entire segment tightens continuously!
    pub fn select_trial(&self, rng: &mut impl Rng, k: usize, frontier_bias: f64) -> usize {
        let lo = self.trial_from;
        let hi = self.trial_cap;
        let goal = self.trial_goal;
        let ok = |c: &Cell| {
            !c.dominated
                && c.frames >= lo
                && c.frames < hi
                && !goal.is_some_and(|tg| tg.met_cell(&c.key, c.busy))
        };
        // Press through any unvisited busy cell in [lo .. hi).
        if !self.pending_busy.is_empty() && rng.random_bool(0.35) {
            let mut best_bi: Option<(usize, i32)> = None;
            for &bi in self.pending_busy.iter().rev() {
                let c = &self.cells[bi as usize];
                if c.visits == 0.0 && ok(c) {
                    let (ky, st) = crate::speed::progress(c);
                    let p = ky.unwrap_or(0) as i32 * 1000 + st.unwrap_or(0) as i32 * 20;
                    if best_bi.is_none_or(|(_, bp)| p > bp) {
                        best_bi = Some((bi as usize, p));
                    }
                }
            }
            if let Some((bi, _)) = best_bi {
                return bi;
            }
        }
        // Once we have a first goal hit, tighten the whole segment [lo .. hi)
        // by sampling uniformly across active cells in [lo .. hi) with Thompson +
        // slight preference for less-visited / earlier cells!
        if hi < u32::MAX && rng.random_bool(0.75) {
            let mut best: Option<(usize, f32)> = None;
            let n = self.cells.len();
            let draws = (k * 2).min(512).max(64);
            for _ in 0..draws {
                let i = rng.random_range(0..n);
                let c = &self.cells[i];
                if !ok(c) {
                    continue;
                }
                let unvisited_bonus = if c.damaged { 0.0 } else { 0.15 / (1.0 + c.visits) };
                let s = c.sample(rng) + unvisited_bonus;
                if best.is_none_or(|(_, bs)| s > bs) {
                    best = Some((i, s));
                }
            }
            if let Some((i, _)) = best {
                return i;
            }
        }
        // Otherwise sample via frontier, retrying up to 16 times to land in [lo .. hi).
        for _ in 0..16 {
            let i = self.select_with_frontier(rng, k, frontier_bias);
            if ok(&self.cells[i]) {
                return i;
            }
        }
        // Fallback: linear scan for any valid cell in [lo .. hi).
        let mut valid = Vec::new();
        for (i, c) in self.cells.iter().enumerate() {
            if ok(c) {
                valid.push(i);
            }
        }
        if !valid.is_empty() {
            return valid[rng.random_range(0..valid.len())];
        }
        self.cells.len().saturating_sub(1)
    }

    /// Thompson sampling: with groups, first over the groups that have cells,
    /// then over `k` random cells of the chosen one; without, over `k` random
    /// cells of all of them.
    pub fn select(&self, rng: &mut impl Rng, k: usize) -> usize {
        self.select_with_frontier(rng, k, 0.0)
    }

    /// Frontier-aware Thompson sampling (`OSS_FRONTIER=<p>`):
    /// With probability `frontier_bias`, focuses on the leading active Stage
    /// groups (highest `rank` + highest `(keys, stars)` buckets within them) so
    /// multi-star campaigns advance steadily instead of stalling in early stages.
    pub fn select_with_frontier(&self, rng: &mut impl Rng, k: usize, frontier_bias: f64) -> usize {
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
            // Immediately press through any unvisited frontier busy cell (e.g. star dance,
            // save menu, key dance, door transition) preferring the highest-progress one!
            if !self.pending_busy.is_empty() && rng.random_bool(0.50) {
                let mut best_bi: Option<(usize, i32)> = None;
                for &bi in self.pending_busy.iter().rev() {
                    let c = &self.cells[bi as usize];
                    if c.visits == 0.0 {
                        let (ky, st) = crate::speed::progress(c);
                        let p = ky.unwrap_or(0) as i32 * 1000 + st.unwrap_or(0) as i32 * 20;
                        if best_bi.is_none_or(|(_, bp)| p > bp) {
                            best_bi = Some((bi as usize, p));
                        }
                    }
                }
                if let Some((bi, _)) = best_bi {
                    return bi;
                }
            }
            // Rank active Stage groups by `(stage_max_prog, route_rank)` so once a
            // course exits back to Lobby/Basement with `stars + 1` or `keys + 1`,
            // the hub automatically jumps ahead of finished courses, and entering
            // the next course at `stars + 1` immediately becomes the #1 frontier!
            let mut active: Vec<(usize, i32, u16)> = (self.groups.iter().enumerate())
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
                    .max_by(|(_, a), (_, b)| {
                        let sub_a = if max_sub > 0 {
                            0.45 * (a.sub_prog as f32 / max_sub as f32) / (1.0 + (a.visits / 50.0).sqrt())
                        } else {
                            0.0
                        };
                        let sub_b = if max_sub > 0 {
                            0.45 * (b.sub_prog as f32 / max_sub as f32) / (1.0 + (b.visits / 50.0).sqrt())
                        } else {
                            0.0
                        };
                        let sa = a.sample(rng) + sub_a;
                        let sb = b.sample(rng) + sub_b;
                        sa.total_cmp(&sb)
                    })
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
                let bonus = if c.visits == 0.0 && !c.damaged { 0.15 } else { 0.0 };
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

    /// Best bucket in the archive ordered by:
    /// `(in_bowser3_or_credits, keys, stars, ddd_sub, stage_rank, -frames)`.
    pub fn best_progress_cell(&self) -> usize {
        let mut best_i = 0usize;
        let mut best_key = (0i32, 0i32, 0i32, 0i32, 0i32, i64::MIN);
        for (i, c) in self.cells.iter().enumerate() {
            let (ky, st) = crate::speed::progress(c);
            let ddd = c.key.iter().find(|e| e.0 == 0 && e.1 == 6).map_or(0, |e| e.2);
            let z = self.nodes[c.node as usize].zone;
            let lv = z >> 8;
            let endgame = if lv == 34 { 2 } else if lv == 21 { 1 } else { 0 };
            let rank = self.rank.get(c.group as usize).copied().unwrap_or(0) as i32;
            let k = (endgame, ky.unwrap_or(0) as i32, st.unwrap_or(0) as i32, ddd, rank, -(c.frames as i64));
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
        let mut f = BufWriter::new(File::create(&tmp_cells)?);
        let mut offsets = Vec::with_capacity(self.cells.len());
        let mut at = 0u64;
        for (id, c) in self.cells.iter().enumerate() {
            let key: Vec<[i32; 3]> = c.key.iter().map(|&(o, f, v)| [o as i32, f as i32, v]).collect();
            let mut line = serde_json::json!({"id": id, "key": key, "node": c.node, "frames": c.frames,
                "visits": c.visits, "succ": c.succ, "p": c.p(), "parent": parents[id]});
            if let Some(m) = extra.and_then(|f| f(id, c)) {
                line.as_object_mut().unwrap().extend(m);
            }
            let line = line.to_string();
            offsets.push(at);
            f.write_all(line.as_bytes())?;
            f.write_all(b"\n")?;
            at += line.len() as u64 + 1;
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
        let mut f = BufWriter::new(File::create(&tmp)?);
        f.write_all(&(self.nodes.len() as u32).to_le_bytes())?;
        for (i, n) in self.nodes.iter().enumerate() {
            f.write_all(&n.parent.to_le_bytes())?;
            f.write_all(&n.len.to_le_bytes())?;
            for p in self.inputs(i) {
                f.write_all(&p.button.to_be_bytes())?;
                f.write_all(&[p.stick_x as u8, p.stick_y as u8])?;
            }
        }
        drop(f);
        fs::rename(&tmp, format!("{dir}/tree.bin"))?;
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

    fn dummy_save() -> SaveState {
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
        Found { key, t, save: None, group, busy: false, zone: 0, entered: false, pos, wedges, lava_boost }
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
        // eff_stars must NOT be capped at 15: 1*1000 + 40*20 + 0 + 25 = 1825.
        assert_eq!(a.groups[1].lanes[li].prog, 1825);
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
}
