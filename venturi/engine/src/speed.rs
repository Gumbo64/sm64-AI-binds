//! Speed mode: take an venturi (obrrt2) run's best route and make it
//! faster. Every switch is off by default; with all of them off venturi is
//! unchanged (same draws, same outputs).
//!
//! - **Piping** (`--pipe <obrrt run dir> [--pipe-node <id>]`): the route is
//!   the inputs from power-on to one node of the run's tree (default: the
//!   earliest node with the most stars), read from its tree.bin with
//!   obrrt-search's `route::read_tree_bin` and nodepath's walk to the root.
//!   tree.bin's record 0 is obrrt2's boot (fixed or `OBRRT_TAS_BOOT`), so the
//!   inputs replay from power-on as they are. The replay is checked against
//!   nodes.csv (frame and stars) and its every state is merged as a seed from
//!   the power-on cell, so the route's keys become cells holding their route
//!   frames ([`Route`]). Its milestones are recorded: each star and key
//!   count's first frame and each zone entry (zone, stars, keys).
//! - **Corridor** (`--corridor <units>`): a state is kept only if it is
//!   within that distance of a route state of the same phase: zone, stars,
//!   keys and act ([`Corridor`], a grid of the route's positions per phase).
//! - **Route selection** (`--select route`): see [`Speed::select`].
//! - **Beat-the-record GA** (`--ga-target route`): GA expansions aim at a
//!   route state Δ ∈ [30, 300] frames ahead of the base cell's place on the
//!   route ([`ReachRoute`], [`expand_route`]).
//! - **Propagation** (`--prop <share of frames>`): when a cell is replaced
//!   by a faster state, the inputs of each child node of its old node are
//!   replayed from the faster state and merged (first-or-faster); a child
//!   cell reached sooner is replaced in turn, which queues its own children,
//!   so the saving cascades down the subtree (as obrrt's reroute grafts).

use std::collections::{HashMap, HashSet, VecDeque};
use std::sync::Arc;

use anyhow::{Context, Result, ensure};
use obrrt_core::{Eta, GaBudget, Mem, Objective, Precision, St, frames_for, read_state};
use rand::Rng;
use rand::rngs::SmallRng;
use serde_json::{Value, json};
use sm64_binds::{GamePad, SaveState};

use crate::archive::{Archive, Cell, Entry};
use crate::config::Config;
use crate::ga::GaOut;
use crate::inputs::{Operator, plan};
use crate::objective::{RngMatch, Tree};
use crate::search::{Worker, play_on};

/// Where on the route a state is: (zone, stars, keys, act).
pub type Phase = (u32, i16, u8, u8);

pub fn phase(st: &St) -> Phase {
    (crate::search::zone(st), st.stars, st.keys, st.act)
}

fn dist(a: [f32; 3], b: [f32; 3]) -> f32 {
    ((a[0] - b[0]).powi(2) + (a[1] - b[1]).powi(2) + (a[2] - b[2]).powi(2)).sqrt()
}

/// Rotate the stick of `p` by the camera-yaw difference `d = ref_cam_yaw - cur_cam_yaw`
/// (SM64 s16 angle units), inverting SM64's exact `[-7, +7]` deadzone and `±6` offset so
/// replaying downstream route/guide inputs stays aligned under camera rotation!
pub fn turned(p: GamePad, d: i32) -> GamePad {
    obrrt_objectives::inverse::rotate_pad_for_cam_yaw(p, d as i16, 0)
}

/// Camera-yaw-adjusted reference pad for live state `cur`:
/// - During unarmored swimming (`ACT_FLAG_SWIMMING` without Metal Cap), SM64
///   (`mario_actions_submerged.c`) interprets `(stick_x, stick_y)` as Mario-relative
///   `(yaw, pitch)`, NOT camera-relative — rotating by `cam_yaw` scrambles pitch into
///   yaw! Return raw `p` untouched.
/// - On land, in air, or underwater with Metal Cap, rotate stick by `ref_cam_yaw - cur.cam_yaw`.
#[inline]
pub fn turned_for_state(p: GamePad, ref_cam_yaw: i16, cur: &St) -> GamePad {
    if obrrt_objectives::extra::tech::swim::is_swimming_unarmored(cur) {
        p
    } else {
        turned(p, ref_cam_yaw as i32 - cur.cam_yaw as i32)
    }
}

/// True if `U_CBUTTONS` (`0x0008`, `C-UP`) appears in `route.inputs[j+1..=j+15]`.
#[inline]
pub(crate) fn upcoming_u_cbuttons(route: &Route, j: usize) -> bool {
    let start = j + 1;
    let end = (j + 15).min(route.inputs.len().saturating_sub(1));
    start <= end
        && (start..=end).any(|k| (route.inputs[k].button & obrrt_core::buttons::U_CBUTTONS) != 0)
}

/// Synchronize `R_TRIG` / `U_CBUTTONS` camera parity during cross-ROM /
/// cross-`cam_selection` guide grafting (`route.guide_mode`):
/// 1. When `sSelectionFlags` bit 2 (`0x0004`, Lakitu Mario vs Lakitu Stop) disagrees:
///    - **Strip** `R_TRIG` so pressing `R_TRIG` in Lakitu Stop (`cf=0`) never triggers a
///      ~17,000-unit Fixed/Stop camera snap when transplanting from Lakitu Mario (`cf=4`).
///    - If `U_CBUTTONS` (`0x0008`) appears in the next `1..=15` route frames,
///      `(cur.cam_movement_flags & 0x0002) != 0` (`CAM_MOVE_ZOOMED_OUT`),
///      `(cur.action & 0x0400_0000) == 0` (`!ACT_FLAG_ALLOW_FIRST_PERSON`), and
///      `U_CBUTTONS` was NOT held on the previous frame, inject `U_CBUTTONS` once
///      to clear `CAM_MOVE_ZOOMED_OUT` so the upcoming `C-UP` landing-cancel
///      (`INPUT_FIRST_PERSON`) fires identically under `cf=0x0`.
/// 2. Otherwise, when bit 2 matches and bit 0 (`0x0001`, Lakitu/Mario toggle) differs,
///    emit a single `R_TRIG` edge (`!prev_r_trig`) to align camera parity.
pub(crate) fn sync_guide_camera_button(
    pad: GamePad,
    cur: &St,
    ref_cam_selection: u16,
    guide_mode: bool,
    prev_r_trig: bool,
    upcoming_u_cbuttons: bool,
    cfg: &Config,
) -> GamePad {
    const CAM_MOVE_ZOOMED_OUT: u16 = 0x0002;
    const ACT_FLAG_ALLOW_FIRST_PERSON: u32 = 0x0400_0000;
    if guide_mode
        && cur.controllable()
        && !cur.modal()
        && ((cur.cam_selection ^ ref_cam_selection) & 0x0004) != 0
    {
        let mut btn = pad.button & !obrrt_core::buttons::R_TRIG;
        if upcoming_u_cbuttons
            && (cur.cam_movement_flags & CAM_MOVE_ZOOMED_OUT) != 0
            && (cur.action & ACT_FLAG_ALLOW_FIRST_PERSON) == 0
            && (cur.prev_button & obrrt_core::buttons::U_CBUTTONS) == 0
        {
            btn |= obrrt_core::buttons::U_CBUTTONS;
        }
        return cfg.buttons.apply(GamePad::new(btn, pad.stick_x, pad.stick_y));
    }
    if guide_mode
        && cur.controllable()
        && !cur.modal()
        && cur.cam_selection != 0
        && ref_cam_selection != 0
        && ((cur.cam_selection ^ ref_cam_selection) & 0x0001) != 0
        && !prev_r_trig
    {
        cfg.buttons.apply(GamePad::new(
            pad.button | obrrt_core::buttons::R_TRIG,
            pad.stick_x,
            pad.stick_y,
        ))
    } else {
        pad
    }
}

/// Unified adaptive search regime driven automatically by live search state
/// (no manual `--mode explore` / `--mode speedup` split!).
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum AdaptiveRegime {
    /// No solved route yet: high frontier/directive exploration (~88%) +
    /// light subtree propagation (~12%), `dominated()` pruning OFF.
    Explore,
    /// Cross-ROM or human `--guide-m64` attached (unsolved): blends explore +
    /// lazy guide-grafting + propagation, `dominated()` pruning OFF.
    Guide,
    /// Solved route loaded (`--load-m64` / `--pipe`) or goal/ending reached live:
    /// ~55% ReachRoute GA + ~25% Off-Route Explore + ~20% Propagation/Anchor
    /// Cascades, `dominated()` pruning ON for solved zones.
    Solved,
}

impl AdaptiveRegime {
    pub fn name(self) -> &'static str {
        match self {
            AdaptiveRegime::Explore => "explore",
            AdaptiveRegime::Guide => "guide",
            AdaptiveRegime::Solved => "solved",
        }
    }
}

/// The speed switches (see the module doc and README.md).
#[derive(Clone, Copy, Debug, Default)]
pub struct SpeedConfig {
    /// `--corridor <units>`.
    pub corridor: Option<f32>,
    /// `--select route`.
    pub select_route: bool,
    /// `--ga-target route` or `hybrid`.
    pub ga_route: bool,
    /// `--ga-target hybrid`: mix `ReachRoute` beat-the-record GA with full
    /// `Directive` registry GA so speedup discovers both global route shortcuts
    /// and local frame shaves.
    pub ga_hybrid: bool,
    /// (always on): seed the route GA's first generation with the
    /// route's own inputs from the anchor to the target (`attempt_seeded`:
    /// the seed, and copies with frames or a chunk dropped).
    pub ga_seed: bool,
    /// `--prop <share>`: propagation's share of all frames (0 = off).
    pub prop: f64,
    /// `--speed-from <frame>`: restrict speedup sampling to route frames >= this
    /// (for rapid tail-segment optimization right after exploring a new stage!).
    pub from_frame: u32,
    /// `--speed-to <frame>`: optional upper bound on route frames sampled (0 = end).
    pub to_frame: u32,
    /// `--keep-guide`: retain a guide route when the search reaches a goal.
    pub keep_guide: bool,
    /// `--no-auto-speed`: suppress both hands-off auto-speedup epochs and live promotion
    /// into `AdaptiveRegime::Solved` (keeps `--guide-m64` / exploration active).
    pub no_auto_speed: bool,
    /// `--promote-under <frames>`: only promote a live goal completion into `Solved`
    /// when its frame count is strictly under this threshold.
    pub promote_under: Option<u32>,
    /// `--speed-explore <share>`: always-on off-route Directive exploration
    /// share inside speedup (0..=1), discovering fresh topologies (e.g. Owlless,
    /// clean climbs) alongside local route tightening.
    pub explore: f64,
    /// Whether the caller explicitly set each switch (via CLI flag)
    /// so adaptive regime transitions preserve explicit overrides.
    pub select_explicit: bool,
    pub ga_target_explicit: bool,
    pub prop_explicit: bool,
    pub explore_explicit: bool,
}

impl SpeedConfig {
    pub(crate) fn allows_live_promotion(&self, regime: AdaptiveRegime) -> bool {
        if self.no_auto_speed {
            return false;
        }
        match regime {
            AdaptiveRegime::Explore => true,
            AdaptiveRegime::Guide => !self.keep_guide,
            AdaptiveRegime::Solved => false,
        }
    }

    pub(crate) fn allows_live_promotion_frames(&self, regime: AdaptiveRegime, frames: u32) -> bool {
        self.allows_live_promotion(regime) && self.promote_under.is_none_or(|lim| frames < lim)
    }

    /// `--policy-seed`: every route-GA attempt first rolls out the active policies of the inventory
    /// (OBRRT_POLICY_INV, default policy/runs/inventory; OBRRT_POLICY_SEED_EXTRA more plans as extra
    /// gen-0 individuals) and adds the plans that finish ReachRoute next to the route-input seed, which
    /// stays the fallback when no policy finishes. Their emulator frames count in the attempt.
    pub fn install_policy_seed() -> Result<()> {
        #[cfg(feature = "policy-seed")]
        {
            let mut p = obrrt_policy::seed::SeedCfg::from_env();
            p.done_only = true;
            let n = obrrt_policy::seed::install(p);
            obrrt_search::ga::set_policy_seed(Some(true));
            eprintln!("venturi: policy seeds on ({n} active policies)");
            Ok(())
        }
        #[cfg(not(feature = "policy-seed"))]
        anyhow::bail!("--policy-seed needs a build with --features policy-seed")
    }

    /// Apply unified adaptive defaults for `regime`, preserving any explicit
    /// CLI flag set by the caller.
    pub fn apply_regime_defaults(&mut self, regime: AdaptiveRegime) {
        match regime {
            AdaptiveRegime::Explore => {
                if !self.select_explicit {
                    self.select_route = false;
                }
                if !self.ga_target_explicit {
                    self.ga_route = false;
                    self.ga_hybrid = false;
                }
                if !self.prop_explicit {
                    self.prop = 0.12;
                }
                if !self.explore_explicit {
                    self.explore = 0.0;
                }
            }
            AdaptiveRegime::Guide => {
                if !self.select_explicit {
                    self.select_route = true;
                }
                if !self.ga_target_explicit {
                    self.ga_route = true;
                    self.ga_hybrid = true;
                }
                if !self.prop_explicit {
                    self.prop = 0.15;
                }
                if !self.explore_explicit {
                    self.explore = 0.40;
                }
            }
            AdaptiveRegime::Solved => {
                if !self.select_explicit {
                    self.select_route = true;
                }
                if !self.ga_target_explicit {
                    self.ga_route = true;
                    self.ga_hybrid = true;
                }
                if !self.prop_explicit {
                    self.prop = 0.20;
                }
                if !self.explore_explicit {
                    self.explore = 0.25;
                }
            }
        }
    }

    /// Whether any switch needs a piped route.
    pub fn needs_route(&self) -> bool {
        self.corridor.is_some() || self.select_route || self.ga_route
    }
}

// ---------- the route ----------

/// Map an SM64 level ID to its index in `St::collected()` (`[u8; 26]`).
/// Indices `0..25` are `course_stars[0..25]` (Course 1 BoB = 0 .. Course 25 Cake = 24),
/// and index `25` is castle secret stars (`(save_flags >> 24) & 0x7f`).
#[inline]
pub fn course_of_level(level: u16) -> Option<usize> {
    match level {
        9 => Some(0),   // BoB
        24 => Some(1),  // WF
        12 => Some(2),  // JRB
        5 => Some(3),   // CCM
        4 => Some(4),   // BBH
        7 => Some(5),   // HMC
        22 => Some(6),  // LLL
        8 => Some(7),   // SSL
        23 => Some(8),  // DDD
        10 => Some(9),  // SL
        11 => Some(10), // WDW
        36 => Some(11), // TTM
        13 => Some(12), // THI
        14 => Some(13), // TTC
        15 => Some(14), // RR
        17 => Some(15), // BitDW
        19 => Some(16), // BitFS
        21 => Some(17), // BitS
        27 => Some(18), // PSS
        28 => Some(19), // CotMC
        29 => Some(20), // TotWC
        18 => Some(21), // VCutM
        31 => Some(22), // WMotR
        20 => Some(23), // SA
        25 => Some(24), // Cake/Ending
        6 | 16 | 26 => Some(25), // Castle Inside / Grounds / Courtyard
        _ => None,
    }
}

/// Star bitmask for `zone`'s course from an exact 26-byte `St::collected()` array.
#[inline]
pub fn zone_course_star_bits(zone: u32, star_bits: &[u8; 26]) -> u8 {
    course_of_level((zone / 256) as u16).map_or(0, |i| star_bits[i])
}

/// Object-slot-independent progress through BBH's Ghost Hunt.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum FightPhase {
    GhostHunt { live_boos: u8, boss: GhostHuntBoss },
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum GhostHuntBoss {
    Absent,
    Inactive,
    Active(u8),
    Defeated,
}

fn ghost_hunt(st: &St) -> bool {
    st.level == obrrt_core::layout::LEVEL_BBH as u16 && st.act == 1
}

impl FightPhase {
    pub fn read(st: &St, version: obrrt_core::Version) -> Option<Self> {
        if !ghost_hunt(st) {
            return None;
        }
        let objects = st.objects.as_ref()?;
        let behaviours = obrrt_core::layout::of(version).behaviours;
        let mut live_boos = 0u8;
        let mut boss = GhostHuntBoss::Absent;
        for obj in objects.iter() {
            let Ok(i) = behaviours.binary_search_by_key(&obj.bhv, |&(addr, _)| addr) else { continue };
            match behaviours[i].1 {
                "bhvGhostHuntBoo" if !matches!(obj.action, 3 | 4) => {
                    live_boos = live_boos.saturating_add(1);
                }
                "bhvGhostHuntBigBoo" => {
                    boss = match obj.action {
                        0 => GhostHuntBoss::Inactive,
                        4 => GhostHuntBoss::Defeated,
                        _ => GhostHuntBoss::Active(obj.health.clamp(0, u8::MAX as i32) as u8),
                    };
                }
                _ => {}
            }
        }
        Some(Self::GhostHunt { live_boos, boss })
    }
}

/// Read the object pool in Ghost Hunt even when the atlas has no object lenses.
pub(crate) fn read_phase_state(game: &sm64_binds::SM64Game, frame: u32, objects: bool, version: obrrt_core::Version) -> St {
    let st = obrrt_core::read_state_for_version(game, frame, objects, version);
    if !objects && ghost_hunt(&st) {
        return obrrt_core::read_state_for_version(game, frame, true, version);
    }
    st
}

/// A route state: the one after input `t`, at frame `t + 1`.
pub struct RoutePt {
    pub airborne: bool,
    pub swimming: bool,
    pub action: u32,
    pub frame: u32,
    /// Frames since the route entered this zone (0 in guides, whose keys are never compared).
    pub zone_frames: u32,
    pub phase: Phase,
    pub fight_phase: Option<FightPhase>,
    pub red_coins: u8,
    pub coins: i16,
    pub coin_pareto: bool,
    pub supply_sig: u16,
    pub suffix_cluster_coins: [u8; 16],
    pub pos: [f32; 3],
    pub vel: [f32; 3],
    pub cam_yaw: i16,
    pub cam_selection: u16,
    pub course_star_bits: u8,
    pub controllable: bool,
    pub key: Box<[Entry]>,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum MKind {
    Stars(i16),
    Keys(u8),
    /// Entering zone with (stars, keys).
    Zone(u32, i16, u8),
}

pub use obrrt_core::ACT_JUMBO_STAR_CUTSCENE;

/// The end of a 120-star run: the Grand Star grabbed in Bowser's final arena.
pub fn is_grand_star(s: &St) -> bool {
    s.level == 34 && s.action == ACT_JUMBO_STAR_CUTSCENE
}

/// Whether a cell's state (castle grounds L16 A1 `busy`, Mario at `pos`) is the
/// post-Grand-Star Peach ending descent (`ACT_END_PEACH_CUTSCENE`). In that
/// cutscene the game pins Mario at exactly `x = z = 0` while he descends from
/// y ~8000 (checked live on the JP 120★ master: f135600 `[0.0, 4472.5, 0.0]`).
/// `y >= 4000` alone is NOT enough: an ordinary busy grounds state (exiting a
/// course with `ACT_SPAWN_NO_SPIN_AIRBORNE` at `[5408, 4500, 3637]`, 118★) matched
/// it and promoted a 118★ prefix to the "goal" of a 6-hour 120★ search.
pub fn is_peach_ending(level: u16, area: u8, busy: bool, pos: [i16; 3]) -> bool {
    level == 16 && area == 1 && busy && pos[1] >= 4000 && pos[0].abs() <= 64 && pos[2].abs() <= 64
}

/// The frame (`St::frame`) of the first state that is [`is_grand_star`]. A run
/// that stops at the entry to the fight (the route's last milestone) has none.
pub fn grand_star_frame(sts: &[St]) -> Option<u32> {
    sts.iter().find(|s| is_grand_star(s)).map(|s| s.frame)
}

pub struct Milestone {
    pub name: String,
    pub frame: u32,
    pub kind: MKind,
    pub ddd_sub: i32,
}

/// Exact 120-star bitmask (`St::collected()`: 25 course bytes × 7 bits + castle secret stars).
#[derive(Clone, Copy, Debug, Default, PartialEq, Eq, Hash)]
pub struct StarBits(pub [u8; 26]);

impl StarBits {
    #[inline]
    pub fn from_st(s: &St) -> Self {
        StarBits(s.collected())
    }

    /// Bits present in `self` that are NOT yet present in `owned`.
    #[inline]
    pub fn diff(self, owned: StarBits) -> StarBits {
        let mut out = [0u8; 26];
        for i in 0..26 {
            out[i] = self.0[i] & !owned.0[i];
        }
        StarBits(out)
    }

    #[inline]
    pub fn is_subset_of(self, owned: StarBits) -> bool {
        (0..26).all(|i| (self.0[i] & !owned.0[i]) == 0)
    }

    #[inline]
    pub fn count(self) -> u16 {
        self.0.iter().map(|b| b.count_ones() as u16).sum()
    }

    #[inline]
    pub fn is_empty(self) -> bool {
        self.0.iter().all(|&b| b == 0)
    }
}

/// Kind of unified [`Anchor`] indexed along a piped [`Route`].
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum AnchorKind {
    /// Deterministic spawn / zone-entry anchor (tight funnel, `bridge_frames: 0..8`).
    ZoneEntry,
    /// Declarative soft mid-zone anchor (e.g. `RngLens` with `stitch: {...}`);
    /// strictly optional — never a hard barrier or dominance ceiling.
    SoftLens {
        lens_id: u16,
        bridge_frames: u32,
        rng_match: RngMatch,
    },
}

impl AnchorKind {
    #[inline]
    pub fn is_zone_entry(self) -> bool {
        matches!(self, AnchorKind::ZoneEntry)
    }
}

/// A unified stitch anchor indexed along a [`Route`]: either a built-in
/// deterministic zone-entry funnel or a declarative soft mid-zone lens anchor
/// (`RngLens`, etc.), carrying exact per-segment and suffix star-mask metadata
/// for optional-star skip-ahead, redundant-visit skip, and star-mask disjointness.
pub struct Anchor {
    pub id: usize,
    pub idx: usize,
    pub kind: AnchorKind,
    pub name: String,
    pub zone: u32,
    pub stars: i16,
    pub keys: u8,
    pub caps: u8,
    /// `gTTCSpeedSetting` (`0=SLOW, 1=FAST, 2=RANDOM, 3=STOPPED`); enforced on TTC (`level == 14`) anchors!
    pub ttc_speed: u8,
    pub ddd_sub: i32,
    pub pos: [f32; 3],
    pub match_radius: f32,
    pub busy: bool,
    pub coins: i16,
    pub rng_seed: u16,
    pub rng_bucket: i32,
    pub gt_mod64: u8,
    /// Exact star bitmask collected on the reference route at this anchor.
    pub star_bits: StarBits,
    /// Stars collected during the upcoming segment/excursion starting at this anchor.
    pub segment_stars: StarBits,
    /// Monotonic flags reached by the end of the upcoming segment/excursion.
    pub segment_end_keys: u8,
    pub segment_end_caps: u8,
    pub segment_end_ddd_sub: i32,
    /// Stars collected from this anchor to the end of the reference route.
    pub suffix_stars: StarBits,
    /// `route_final_stars - stars` fallback for synthetic tests without `course_stars` bits.
    pub suffix_star_delta: i16,
}

/// The piped route.
pub struct Route {
    /// The obrrt run dir and node.
    pub source: String,
    pub node: u32,
    pub inputs: Vec<GamePad>,
    pub pts: Vec<RoutePt>,
    /// The first controllable state (the boot before it is fixed): selection
    /// and targets start here.
    pub start: usize,
    /// First route state with each key (`Stage.coin_pareto` field 9 stripped).
    by_key: HashMap<Box<[Entry]>, u32>,
    stage_ids: Vec<bool>,
    /// Route states by (zone, stars, keys), for anchoring off-route cells.
    by_place: HashMap<(u32, i16, u8), Vec<u32>>,
    pub milestones: Vec<Milestone>,
    /// The frame the route's last input takes Mario to the end of the run (the
    /// Grand Star grabbed), if it gets there: the route's milestones stop at the
    /// entry to the final fight, and a run that stops there is not a completion.
    pub end_frame: Option<u32>,
    /// Unified stitch anchors (both built-in `ZoneEntry` and declarative `SoftLens` anchors)
    /// in chronological route order.
    pub anchors: Vec<Anchor>,
    /// Final star count and exact star bitmask at the end of the reference route.
    pub route_final_stars: i16,
    pub route_final_star_bits: StarBits,
    /// Anchor ids grouped by `zone` (enabling skip-ahead across compatible later anchors
    /// in the same hub/zone even when optional stars or intermediate zones were bypassed!).
    anchors_by_zone: HashMap<u32, Vec<usize>>,
    /// `ZoneEntry`-only anchor ids by `(zone, stars, keys)` + next `ZoneEntry` id,
    /// used strictly for safe Branch-and-Bound `max_exit_frame` dominance checks.
    zone_anchor_by_place: HashMap<(u32, i16, u8), Vec<usize>>,
    next_zone_anchor: Vec<Option<usize>>,
    /// Per-frame dawdle/loop score (0 for cutscenes/fast straights, high for
    /// slow walking, jumping in place, or looping back near an earlier spot).
    pub dawdle: Vec<f32>,
    /// True when built from an external human guide (`--guide-m64` / `--guide-rom`,
    /// possibly from another ROM version or global star/frame offset): archive cells
    /// match by `(zone, act, relative_course_star_bits)` rather than global stars/keys/frames!
    pub guide_mode: bool,
    pub guide_from: u32,
    pub guide_to: u32,
    /// True when the guide slice gains coins (`max_coins - first_coins >= 5`),
    /// activating strict coin-gated `auto_graft` so lower-coin states never
    /// graft onto higher-coin guide lines (e.g. BoB/BBH 100c).
    pub guide_gains_coins: bool,
    /// Per-zone bitmask of course star bits that change during the human guide.
    guide_gained_mask: HashMap<u32, u8>,
    /// Guide indices grouped by `(zone, act, course_star_bits & guide_gained_mask[zone])`.
    by_guide_place: HashMap<(u32, u8, u8), Vec<u32>>,
    /// Guide indices grouped by `zone` (fallback when act/bits differ).
    by_guide_zone: HashMap<u32, Vec<u32>>,
    /// Frames (`t + 1`) where Mario is riding a Koopa Shell at `>= MIN_SHELL_SPEED`.
    pub shell_frames: Vec<u32>,
    /// Exact `ACT_RIDING_SHELL_JUMP`/`FALL` -> `ACT_RIDING_SHELL_GROUND` landing frames
    /// (`t + 1`) at `>= MIN_SHELL_SPEED` where a 1-frame `A` rejump preserves `> 64 u/f`.
    pub shell_landing_frames: Vec<u32>,
    /// Precomputed `RngLens` lens ids from the active atlas tree so `Speed::dominated`
    /// never wipes distinct `RngLens` buckets (alternate RNG states / `target_seeds`) at the same frame.
    pub rng_lens_ids: Vec<u16>,
    /// The `DeathWarp` lens: its armed and grabbed cells (1/2) leave by a death
    /// exit, which regains control sooner after arrival than the route's exit,
    /// so the route's exit frame is no bound on them.
    pub death_warp_lens: Option<u16>,
}

/// The inputs from power-on to `node` of obrrt run `dir` (default: the
/// earliest node with the most stars), with that node's id, frame and stars
/// from nodes.csv.
pub fn load_pipe(dir: &str, node: Option<u32>) -> Result<(Vec<GamePad>, u32, u32, i16)> {
    let csv = std::fs::read_to_string(format!("{dir}/nodes.csv")).with_context(|| format!("reading {dir}/nodes.csv"))?;
    let mut lines = csv.lines();
    let head: Vec<&str> = lines.next().context("nodes.csv is empty")?.split(',').collect();
    let col = |n: &str| head.iter().position(|h| *h == n).with_context(|| format!("nodes.csv has no {n} column"));
    let (ci, cs, cf) = (col("id")?, col("stars")?, col("frame")?);
    let rows: Vec<(u32, i16, u32)> = lines
        .filter(|l| !l.is_empty())
        .map(|l| {
            let r: Vec<&str> = l.split(',').collect();
            Ok((r[ci].parse()?, r[cs].parse()?, r[cf].parse()?))
        })
        .collect::<Result<_>>()?;
    let pick = match node {
        Some(n) => *rows.iter().find(|r| r.0 == n).with_context(|| format!("node {n} is not in nodes.csv"))?,
        None => {
            let most = rows.iter().map(|r| r.1).max().context("nodes.csv has no nodes")?;
            *rows.iter().filter(|r| r.1 == most).min_by_key(|r| (r.2, r.0)).unwrap()
        }
    };
    // nodepath's walk: record 0 is the boot, node n is record n + 1.
    obrrt_core::version::check_dir(dir)?;
    let records = obrrt_search::route::read_tree_bin(&format!("{dir}/tree.bin"))?;
    ensure!((pick.0 as usize) + 1 < records.len(), "node {} is not in tree.bin", pick.0);
    let mut chain = vec![pick.0 as usize + 1];
    let mut n = pick.0 as i32;
    loop {
        let parent = records[n as usize + 1].0;
        chain.push(if parent >= 0 { parent as usize + 1 } else { 0 });
        if parent < 0 {
            break;
        }
        n = parent;
    }
    let inputs: Vec<GamePad> = chain.iter().rev().flat_map(|&r| records[r].1.iter().copied()).collect();
    Ok((inputs, pick.0, pick.2, pick.1))
}

fn strip_coin_pareto(key: &[Entry], stage_ids: &[bool]) -> Box<[Entry]> {
    key.iter()
        .copied()
        .filter(|&(oid, fld, _)| !(fld == 9 && stage_ids.get(oid as usize).copied().unwrap_or(false)))
        .collect::<Vec<_>>()
        .into_boxed_slice()
}

fn has_coin_pareto_entry(key: &[Entry], stage_ids: &[bool]) -> bool {
    key.iter()
        .any(|&(oid, fld, _)| fld == 9 && stage_ids.get(oid as usize).copied().unwrap_or(false))
}

fn overlap_loss(cur_sig: u16, target_sig: u16, suffix_cluster_coins: &[u8; 16]) -> i16 {
    let depleted_before = cur_sig & !target_sig;
    if depleted_before == 0 {
        return 0;
    }
    let mut loss = 0i16;
    for (b, &coins) in suffix_cluster_coins.iter().enumerate() {
        if (depleted_before & (1u16 << b)) != 0 {
            loss = loss.saturating_add(coins as i16);
        }
    }
    loss
}

fn find_route_cell(a: &Archive, rp: &RoutePt) -> Option<usize> {
    if rp.coin_pareto && rp.coins > 0 {
        a.find_pareto_min_coins(&rp.key, rp.coins)
    } else {
        a.find(&rp.key)
    }
}

impl Route {
    /// Builds the route from its states, one per input (`sts[t]` after input t).
    pub fn new(source: String, node: u32, inputs: Vec<GamePad>, sts: &[St], tree: &Tree) -> Route {
        let start = sts.iter().position(|s| s.controllable()).unwrap_or(0);
        let stage_ids: Vec<bool> = tree.insts.iter().map(|i| i.kind == "Stage").collect();
        let mut pts = Vec::with_capacity(sts.len());
        let (mut by_key, mut by_place) = (HashMap::new(), HashMap::<_, Vec<u32>>::new());
        let mut milestones = Vec::new();
        let mut anchors: Vec<Anchor> = Vec::new();
        let mut anchors_by_zone: HashMap<u32, Vec<usize>> = HashMap::new();
        let mut zone_anchor_by_place: HashMap<(u32, i16, u8), Vec<usize>> = HashMap::new();
        let mut last_entry_place: Option<(u32, i16, u8, i32, bool)> = None;
        let mut active_soft: HashSet<u16> = HashSet::new();
        let mut last_soft_idx: HashMap<u16, usize> = HashMap::new();
        let (mut stars, mut keys, mut zone) = (i16::MAX, u8::MAX, u32::MAX);
        let mut seen_zone = HashSet::new();
        let mut prev_level = sts.first().map_or(0, |s| s.level);
        let mut coin_sig = 0u16;
        let mut area_mask = 0u8;
        let mut clock = crate::search::ZoneClock::default();
        let mut shell_frames = Vec::new();
        let mut shell_landing_frames = Vec::new();
        for (t, s) in sts.iter().enumerate() {
            if s.controllable()
                && s.forward_vel >= obrrt_objectives::extra::tech::shell_rejump::MIN_SHELL_SPEED
                && obrrt_objectives::extra::tech::shell_rejump::is_shell_rejump_action(s.action)
            {
                let f = t as u32 + 1;
                shell_frames.push(f);
                if s.action == obrrt_objectives::extra::tech::shell_rejump::ACT_RIDING_SHELL_GROUND
                    && t > 0
                    && matches!(
                        sts[t - 1].action,
                        obrrt_objectives::extra::tech::shell_rejump::ACT_RIDING_SHELL_JUMP
                            | obrrt_objectives::extra::tech::shell_rejump::ACT_RIDING_SHELL_FALL
                    )
                {
                    shell_landing_frames.push(f);
                }
            }
            let (nsig, namask) =
                objective_scattershot::objectives::coin_clusters::merge_coin_sig(prev_level, coin_sig, area_mask, s);
            coin_sig = nsig;
            area_mask = namask;
            prev_level = s.level;
            let zone_frames = clock.tick(s);
            let mut raw_key = tree.key_with_zone_frames(s, Some(zone_frames));
            if coin_sig != 0 && tree.tracks_coins(s) {
                crate::search::or_supply_sig_in_key(&mut raw_key, tree, coin_sig);
            }
            let coin_pareto = has_coin_pareto_entry(&raw_key, &stage_ids);
            let key: Box<[Entry]> = raw_key.into();
            let ddd = key_ddd_sub(&key);
            let lookup_key = if coin_pareto {
                strip_coin_pareto(&key, &stage_ids)
            } else {
                key.clone()
            };
            by_key.entry(lookup_key).or_insert(t as u32);
            let ph = phase(s);
            if t >= start {
                by_place.entry((ph.0, ph.1, ph.2)).or_default().push(t as u32);
                let is_ending_busy = s.has_key_2() && s.level == 16 && !s.controllable();
                let caps = (s.save_flags & 0x0E) as u8;
                let sbits = StarBits::from_st(s);
                let gt_mod64 = (s.global_timer & 63) as u8;
                if s.controllable() || is_ending_busy {
                    let place = (ph.0, s.stars, s.keys, ddd, is_ending_busy);
                    if last_entry_place != Some(place) {
                        let aid = anchors.len();
                        let name = format!(
                            "zone:{}.{}@{}*{}k#{}",
                            s.level,
                            s.area,
                            s.stars,
                            s.keys,
                            aid
                        );
                        anchors.push(Anchor {
                            id: aid,
                            idx: t,
                            kind: AnchorKind::ZoneEntry,
                            name,
                            zone: ph.0,
                            stars: s.stars,
                            keys: s.keys,
                            caps,
                            ttc_speed: s.ttc_speed,
                            ddd_sub: ddd,
                            pos: s.pos,
                            match_radius: 220.0,
                            busy: is_ending_busy,
                            coins: s.coins,
                            rng_seed: s.rng_seed,
                            rng_bucket: 0,
                            gt_mod64,
                            star_bits: sbits,
                            segment_stars: StarBits::default(),
                            segment_end_keys: s.keys,
                            segment_end_caps: caps,
                            segment_end_ddd_sub: ddd,
                            suffix_stars: StarBits::default(),
                            suffix_star_delta: 0,
                        });
                        anchors_by_zone.entry(ph.0).or_default().push(aid);
                        zone_anchor_by_place.entry((ph.0, s.stars, s.keys)).or_default().push(aid);
                        last_entry_place = Some(place);
                        active_soft.clear();
                    }
                }
                // Declarative soft mid-zone anchors (e.g. `RngLens` with `stitch: {...}`):
                // emit one entry anchor per contiguous pass through the lens!
                if s.controllable() && !s.modal() && !tree.stitch_ids.is_empty() {
                    let cur_soft = tree.stitch_lenses(s);
                    let cur_ids: HashSet<u16> = cur_soft.iter().map(|&(fid, _)| fid).collect();
                    active_soft.retain(|fid| cur_ids.contains(fid));
                    for (fid, spec) in cur_soft {
                        let newly_entered = active_soft.insert(fid);
                        let cooled = last_soft_idx.get(&fid).is_none_or(|&prev_t| t.saturating_sub(prev_t) >= 60);
                        if newly_entered && cooled {
                            let aid = anchors.len();
                            let fname = tree
                                .insts
                                .get(fid as usize)
                                .and_then(|i| i.name.as_deref())
                                .unwrap_or("SoftLens");
                            let rng_bucket = key
                                .iter()
                                .find(|e| e.0 == fid && e.1 == 0)
                                .map_or((s.rng_seed % 16) as i32, |e| e.2);
                            anchors.push(Anchor {
                                id: aid,
                                idx: t,
                                kind: AnchorKind::SoftLens {
                                    lens_id: fid,
                                    bridge_frames: spec.bridge_frames,
                                    rng_match: spec.rng_match,
                                },
                                name: format!("{fname}@{t}"),
                                zone: ph.0,
                                stars: s.stars,
                                keys: s.keys,
                                caps,
                                ttc_speed: s.ttc_speed,
                                ddd_sub: ddd,
                                pos: s.pos,
                                match_radius: spec.radius.unwrap_or(450.0),
                                busy: false,
                                coins: s.coins,
                                rng_seed: s.rng_seed,
                                rng_bucket,
                                gt_mod64,
                                star_bits: sbits,
                                segment_stars: StarBits::default(),
                                segment_end_keys: s.keys,
                                segment_end_caps: caps,
                                segment_end_ddd_sub: ddd,
                                suffix_stars: StarBits::default(),
                                suffix_star_delta: 0,
                            });
                            anchors_by_zone.entry(ph.0).or_default().push(aid);
                            last_soft_idx.insert(fid, t);
                        }
                    }
                } else {
                    active_soft.clear();
                }
                if stars == i16::MAX {
                    (stars, keys, zone) = (s.stars, s.keys, ph.0);
                }
                for n in stars + 1..=s.stars {
                    milestones.push(Milestone { name: format!("star {n}"), frame: s.frame, kind: MKind::Stars(n), ddd_sub: ddd });
                }
                for n in keys.saturating_add(1)..=s.keys {
                    milestones.push(Milestone { name: format!("key {n}"), frame: s.frame, kind: MKind::Keys(n), ddd_sub: ddd });
                }
                (stars, keys) = (stars.max(s.stars), keys.max(s.keys));
                // A zone entry is a milestone only the first time the route is
                // in that zone with those stars, keys, and ddd_sub flag at all.
                let new = seen_zone.insert((ph.0, s.stars, s.keys, ddd));
                if ph.0 != zone && new {
                    let name = format!("zone {}.{} ({}*{})", s.level, s.area, s.stars, if s.keys > 0 { format!(" {}k", s.keys) } else { String::new() });
                    milestones.push(Milestone { name, frame: s.frame, kind: MKind::Zone(ph.0, s.stars, s.keys), ddd_sub: ddd });
                }
                zone = ph.0;
            }
            let sbits = s.collected();
            pts.push(RoutePt {
                airborne: s.action_has(obrrt_core::layout::ACT_FLAG_AIR),
                swimming: obrrt_objectives::extra::tech::swim::is_swimming_unarmored(s),
                action: s.action,
                frame: s.frame,
                zone_frames,
                phase: ph,
                fight_phase: None,
                red_coins: s.red_coins.clamp(0, 8) as u8,
                coins: s.coins,
                coin_pareto,
                supply_sig: coin_sig,
                suffix_cluster_coins: [0; 16],
                pos: s.pos,
                vel: s.vel,
                cam_yaw: s.cam_yaw,
                cam_selection: s.cam_selection,
                course_star_bits: zone_course_star_bits(ph.0, &sbits),
                controllable: s.controllable() && !s.modal(),
                key,
            });
        }
        // Post-pass over `anchors`: compute per-anchor `segment_stars`, `suffix_stars`,
        // monotonic segment end flags, and `next_zone_anchor` for Branch-and-Bound dominance.
        let route_final_stars = sts.last().map_or(0, |s| s.stars);
        let route_final_star_bits = sts.last().map_or_else(StarBits::default, StarBits::from_st);
        let route_final_keys = sts.last().map_or(0, |s| s.keys);
        let route_final_caps = sts.last().map_or(0, |s| (s.save_flags & 0x0E) as u8);
        let route_final_ddd = pts.last().map_or(0, |p| key_ddd_sub(&p.key));
        let mut next_zone_anchor = vec![None; anchors.len()];
        let mut last_ze: Option<usize> = None;
        for i in (0..anchors.len()).rev() {
            if anchors[i].kind.is_zone_entry() {
                next_zone_anchor[i] = last_ze;
                last_ze = Some(i);
            }
        }
        for i in 0..anchors.len() {
            let a_bits = anchors[i].star_bits;
            let a_keys = anchors[i].keys;
            let a_caps = anchors[i].caps;
            let a_ddd = anchors[i].ddd_sub;
            anchors[i].suffix_stars = route_final_star_bits.diff(a_bits);
            anchors[i].suffix_star_delta = (route_final_stars - anchors[i].stars).max(0);
            // Upcoming segment/excursion ends at the first later anchor where monotonic
            // progress `(star_bits, keys, caps, ddd_sub)` strictly advances (or route end).
            if let Some(j) = (i + 1..anchors.len()).find(|&k| {
                anchors[k].star_bits != a_bits
                    || anchors[k].keys > a_keys
                    || (anchors[k].caps & !a_caps) != 0
                    || anchors[k].ddd_sub > a_ddd
            }) {
                anchors[i].segment_stars = anchors[j].star_bits.diff(a_bits);
                anchors[i].segment_end_keys = anchors[j].keys;
                anchors[i].segment_end_caps = anchors[j].caps;
                anchors[i].segment_end_ddd_sub = anchors[j].ddd_sub;
            } else {
                anchors[i].segment_stars = route_final_star_bits.diff(a_bits);
                anchors[i].segment_end_keys = route_final_keys;
                anchors[i].segment_end_caps = route_final_caps;
                anchors[i].segment_end_ddd_sub = route_final_ddd;
            }
        }
        // Reverse pass: attribute suffix coin gains within each course to macro clusters
        // so `ReachRoute::eta` knows how much `overlap_loss` an early cluster depletion costs.
        let n = sts.len();
        let mut cur_suffix = [0u8; 16];
        for t in (0..n).rev() {
            if t + 1 < n {
                if sts[t].course != sts[t + 1].course || has_100c_star(&sts[t]) != has_100c_star(&sts[t + 1]) {
                    cur_suffix = [0u8; 16];
                } else if !has_100c_star(&sts[t]) && sts[t + 1].coins > sts[t].coins {
                    let delta = (sts[t + 1].coins - sts[t].coins).clamp(0, 255) as u8;
                    if let Some(bit) = objective_scattershot::objectives::coin_clusters::nearest_cluster_bit(
                        sts[t + 1].course,
                        sts[t + 1].area,
                        sts[t + 1].pos,
                    ) && bit < 16
                    {
                        cur_suffix[bit] = cur_suffix[bit].saturating_add(delta);
                    }
                }
            }
            pts[t].suffix_cluster_coins = cur_suffix;
        }
        // Compute dawdle/loop density per route frame so Speed::select immediately
        // focuses on the slowest, loopiest controllable segments first!
        let mut dawdle = vec![0.0f32; n];
        for t in start..n {
            if !sts[t].controllable() || sts[t].modal() {
                continue;
            }
            let ph = pts[t].phase;
            let rc = pts[t].red_coins;
            let coins = pts[t].coins;
            let mut lo = t;
            let lo_min = t.saturating_sub(64).max(start);
            while lo > lo_min && pts[lo - 1].phase == ph {
                lo -= 1;
            }
            let mut hi = t;
            let hi_max = (t + 64).min(n - 1);
            while hi < hi_max && pts[hi + 1].phase == ph {
                hi += 1;
            }
            let span = hi.saturating_sub(lo);
            if span >= 20 {
                let v = dist(pts[lo].pos, pts[hi].pos) / span as f32;
                let mut score = (32.0 - v).max(0.0);
                // Bonus if Mario returns near this position 60..360f later in the same phase,
                // same red_coins count, and same coin count (true loop, not a coin circuit!).
                let mut k = t + 60;
                let k_max = (t + 360).min(n);
                while k < k_max
                    && pts[k].phase == ph
                    && pts[k].red_coins == rc
                    && pts[k].coins == coins
                    && pts[k].supply_sig == pts[t].supply_sig
                {
                    if dist(pts[t].pos, pts[k].pos) < 350.0 {
                        score += 24.0;
                        break;
                    }
                    k += 12;
                }
                dawdle[t] = score;
            }
        }
        let end_frame = grand_star_frame(sts);
        Route {
            source,
            node,
            end_frame,
            inputs,
            pts,
            start,
            by_key,
            stage_ids,
            by_place,
            milestones,
            anchors,
            route_final_stars,
            route_final_star_bits,
            anchors_by_zone,
            zone_anchor_by_place,
            next_zone_anchor,
            dawdle,
            guide_mode: false,
            guide_from: 0,
            guide_to: 0,
            guide_gains_coins: false,
            guide_gained_mask: HashMap::new(),
            by_guide_place: HashMap::new(),
            by_guide_zone: HashMap::new(),
            shell_frames,
            shell_landing_frames,
            rng_lens_ids: tree.rng_lens_ids.iter().map(|&id| id as u16).collect(),
            death_warp_lens: tree.insts.iter().find(|i| i.kind == "DeathWarp").map(|i| i.id as u16),
        }
    }

    /// Build a cross-ROM / cross-offset human guide [`Route`] from `--guide-m64`
    /// (`inputs` and `sts` sliced to `[guide_from..guide_to]`). Never relies on
    /// matching global star count, global key count, or absolute frame numbers!
    pub fn from_guide(
        source: String,
        inputs: Vec<GamePad>,
        sts: &[St],
        tree: &Tree,
        guide_from: u32,
        guide_to: u32,
    ) -> Route {
        Self::from_guide_for_version(source, inputs, sts, tree, guide_from..guide_to, obrrt_core::version::current())
    }

    pub(crate) fn from_guide_for_version(
        source: String,
        inputs: Vec<GamePad>,
        sts: &[St],
        tree: &Tree,
        window: std::ops::Range<u32>,
        version: obrrt_core::Version,
    ) -> Route {
        let start = sts.iter().position(|s| s.controllable() && !s.modal()).unwrap_or(0);
        let stage_ids: Vec<bool> = tree.insts.iter().map(|i| i.kind == "Stage").collect();
        let mut pts = Vec::with_capacity(sts.len());
        let mut first_zone_bits: HashMap<u32, u8> = HashMap::new();
        let mut guide_gained_mask: HashMap<u32, u8> = HashMap::new();
        let mut prev_level = sts.first().map_or(0, |s| s.level);
        let mut coin_sig = 0u16;
        let mut area_mask = 0u8;

        for s in sts {
            let (nsig, namask) =
                objective_scattershot::objectives::coin_clusters::merge_coin_sig(prev_level, coin_sig, area_mask, s);
            coin_sig = nsig;
            area_mask = namask;
            prev_level = s.level;
            let ph = phase(s);
            let sbits = s.collected();
            let cbits = zone_course_star_bits(ph.0, &sbits);
            let base_bits = *first_zone_bits.entry(ph.0).or_insert(cbits);
            let changed = cbits ^ base_bits;
            if changed != 0 {
                *guide_gained_mask.entry(ph.0).or_insert(0) |= changed;
            }
            pts.push(RoutePt {
                airborne: s.action_has(obrrt_core::layout::ACT_FLAG_AIR),
                swimming: obrrt_objectives::extra::tech::swim::is_swimming_unarmored(s),
                action: s.action,
                frame: s.frame,
                zone_frames: 0,
                phase: ph,
                fight_phase: FightPhase::read(s, version),
                red_coins: s.red_coins.clamp(0, 8) as u8,
                coins: s.coins,
                coin_pareto: false,
                supply_sig: coin_sig,
                suffix_cluster_coins: [0; 16],
                pos: s.pos,
                vel: s.vel,
                cam_yaw: s.cam_yaw,
                cam_selection: s.cam_selection,
                course_star_bits: cbits,
                controllable: s.controllable() && !s.modal(),
                key: Box::new([]),
            });
        }

        // Reverse pass for suffix cluster coins so coin-feasibility overlap math works cleanly.
        let n = sts.len();
        let mut cur_suffix = [0u8; 16];
        for t in (0..n).rev() {
            if t + 1 < n {
                if sts[t].course != sts[t + 1].course || has_100c_star(&sts[t]) != has_100c_star(&sts[t + 1]) {
                    cur_suffix = [0u8; 16];
                } else if !has_100c_star(&sts[t]) && sts[t + 1].coins > sts[t].coins {
                    let delta = (sts[t + 1].coins - sts[t].coins).clamp(0, 255) as u8;
                    if let Some(bit) = objective_scattershot::objectives::coin_clusters::nearest_cluster_bit(
                        sts[t + 1].course,
                        sts[t + 1].area,
                        sts[t + 1].pos,
                    ) && bit < 16
                    {
                        cur_suffix[bit] = cur_suffix[bit].saturating_add(delta);
                    }
                }
            }
            pts[t].suffix_cluster_coins = cur_suffix;
        }

        let mut by_guide_place: HashMap<(u32, u8, u8), Vec<u32>> = HashMap::new();
        let mut by_guide_zone: HashMap<u32, Vec<u32>> = HashMap::new();
        for (t, pt) in pts.iter().enumerate() {
            if t < start {
                continue;
            }
            let z = pt.phase.0;
            let gmask = guide_gained_mask.get(&z).copied().unwrap_or(0);
            let rel_bits = pt.course_star_bits & gmask;
            by_guide_place.entry((z, pt.phase.3, rel_bits)).or_default().push(t as u32);
            by_guide_zone.entry(z).or_default().push(t as u32);
        }

        let first_coins = pts.first().map_or(0, |p| p.coins);
        let max_coins = pts.iter().map(|p| p.coins).max().unwrap_or(0);
        let guide_gains_coins = max_coins.saturating_sub(first_coins) >= 5;
        let end_frame = grand_star_frame(sts);
        Route {
            source,
            node: 0,
            end_frame,
            inputs,
            pts,
            start,
            by_key: HashMap::new(),
            stage_ids,
            by_place: HashMap::new(),
            milestones: Vec::new(),
            anchors: Vec::new(),
            route_final_stars: 0,
            route_final_star_bits: StarBits::default(),
            anchors_by_zone: HashMap::new(),
            zone_anchor_by_place: HashMap::new(),
            next_zone_anchor: Vec::new(),
            dawdle: vec![0.0; n],
            guide_mode: true,
            guide_from: window.start,
            guide_to: window.end,
            guide_gains_coins,
            guide_gained_mask,
            by_guide_place,
            by_guide_zone,
            shell_frames: Vec::new(),
            shell_landing_frames: Vec::new(),
            rng_lens_ids: tree.rng_lens_ids.iter().map(|&id| id as u16).collect(),
            death_warp_lens: tree.insts.iter().find(|i| i.kind == "DeathWarp").map(|i| i.id as u16),
        }
    }

    /// True when the incumbent route has shell riding frames (`>= 10` frames or `>= 1`
    /// `JUMP/FALL -> GROUND` landing) inside `[from, to]` (`to == 0` means unbounded).
    pub fn has_shell_frames_in_window(&self, from: u32, to: u32) -> bool {
        let hi = if to == 0 { u32::MAX } else { to };
        if self.shell_landing_frames.iter().any(|&f| f >= from && f <= hi) {
            return true;
        }
        self.shell_frames.iter().filter(|&&f| f >= from && f <= hi).take(10).count() >= 10
    }

    /// Incumbent `JUMP/FALL -> GROUND` shell-landing frames inside `[from, to]`.
    pub fn shell_landing_frames_in_window(&self, from: u32, to: u32) -> Vec<u32> {
        let hi = if to == 0 { u32::MAX } else { to };
        self.shell_landing_frames.iter().copied().filter(|&f| f >= from && f <= hi).collect()
    }

    /// Incumbent coin-count curve starting at `start_frame` (`ref_coins[dt]` = coins at `start_frame + dt`).
    pub fn ref_coins_slice(&self, start_frame: u32, horizon: usize) -> Vec<i16> {
        let start_idx = start_frame.saturating_sub(1) as usize;
        if start_idx >= self.pts.len() {
            return Vec::new();
        }
        let end_idx = (start_idx + horizon + 1).min(self.pts.len());
        self.pts[start_idx..end_idx].iter().map(|p| p.coins).collect()
    }

    /// Nearest archived incumbent cell `(cell_id, cell_frame)` at or before `target_frame`
    /// whose route frame matches `target_frame` (or precedes it by minimal frames).
    pub fn find_nearest_preceding_cell(&self, a: &Archive, target_frame: u32) -> Option<(usize, u32)> {
        let hi_idx = (target_frame.saturating_sub(1) as usize).min(self.pts.len().saturating_sub(1));
        for idx in (0..=hi_idx).rev() {
            let rp = &self.pts[idx];
            if let Some(cid) = find_route_cell(a, rp)
                && a.cells[cid].frames == rp.frame
            {
                return Some((cid, rp.frame));
            }
        }
        None
    }

    /// Whether the human guide visits `zone`.
    pub fn has_guide_zone(&self, zone: u32) -> bool {
        self.by_guide_zone.contains_key(&zone)
    }

    /// Pose-matched forward lookup on an incumbent (non-guide) route: finds the
    /// furthest-forward controllable route index `m` strictly ahead in time
    /// (`self.pts[m].frame > c.frames`) whose position is within `thresh` of `c`
    /// and whose phase/stars/coins/red_coins are compatible so `prop` can replay
    /// time-shifted `self.inputs[m + 1..]` immediately!
    pub fn pose_match_ahead(&self, a: &Archive, c: &Cell, thresh: f32) -> Option<(usize, f32)> {
        if self.guide_mode || self.pts.is_empty() || self.inputs.len() < 2 {
            return None;
        }
        let (Some(keys), Some(stars)) = progress(c) else {
            return None;
        };
        let zone = a.nodes[c.node as usize].zone;
        let cands = self.by_place.get(&(zone, stars, keys))?;
        if cands.is_empty() {
            return None;
        }
        let cpos = c.pos.map(|v| v as f32);
        let cbits = zone_course_star_bits(zone, &a.cell_star_bits(c));
        // First pass: find the tightest spatial match `best_d <= thresh` strictly ahead in time.
        let mut best_d = f32::INFINITY;
        for &t in cands {
            let m = t as usize;
            if m + 1 >= self.inputs.len() {
                continue;
            }
            let pt = &self.pts[m];
            if !pt.controllable || pt.frame <= c.frames {
                continue;
            }
            if (pt.course_star_bits & !cbits) != 0
                || (c.coins < pt.coins && (c.coins > 0 || pt.coin_pareto))
            {
                continue;
            }
            let d = dist(pt.pos, cpos);
            if d <= thresh && d < best_d {
                best_d = d;
            }
        }
        if !best_d.is_finite() {
            return None;
        }
        // Second pass: among poses within `5.0u` of the tightest spatial match (e.g. an idle wait
        // plateau right before a BLJ launch), pick the FURTHEST-FORWARD frame to skip idle frames!
        let tol = (best_d + 5.0).min(thresh);
        let mut best: Option<(u32, f32, usize)> = None;
        for &t in cands {
            let m = t as usize;
            if m + 1 >= self.inputs.len() {
                continue;
            }
            let pt = &self.pts[m];
            if !pt.controllable || pt.frame <= c.frames {
                continue;
            }
            if (pt.course_star_bits & !cbits) != 0
                || (c.coins < pt.coins && (c.coins > 0 || pt.coin_pareto))
            {
                continue;
            }
            let d = dist(pt.pos, cpos);
            if d > tol {
                continue;
            }
            let lead = pt.frame - c.frames;
            if best.is_none_or(|(bl, bd, _)| lead > bl || (lead == bl && d < bd)) {
                best = Some((lead, d, m));
            }
        }
        best.map(|(_, d, m)| (m, d))
    }

    /// Cross-ROM / cross-offset anchor on a human guide: matches `(zone, act, rel_course_star_bits)`
    /// (falling back to `zone`) and picks the nearest guide point in space + coin progress.
    /// Returns `(guide_idx, spatial_dist)`.
    pub fn guide_anchor(&self, a: &Archive, c: &Cell) -> Option<(usize, f32)> {
        if !self.guide_mode || self.pts.is_empty() {
            return None;
        }
        let zone = a.nodes[c.node as usize].zone;
        let cbits = zone_course_star_bits(zone, &a.cell_star_bits(c));
        let gmask = self.guide_gained_mask.get(&zone).copied().unwrap_or(0);
        let rel_bits = cbits & gmask;
        let cands = self
            .by_guide_place
            .get(&(zone, c.act, rel_bits))
            .or_else(|| self.by_guide_place.get(&(zone, 0, rel_bits)))
            .or_else(|| self.by_guide_zone.get(&zone))?;
        if cands.is_empty() {
            return None;
        }
        let pos = c.pos.map(|v| v as f32);
        let score_at = |t: u32| -> (f32, f32) {
            let pt = &self.pts[t as usize];
            let d = dist(pt.pos, pos);
            let coin_pen = if pt.coins > 0 || c.coins > 0 {
                12.0 * (pt.coins - c.coins).abs() as f32
            } else {
                0.0
            };
            (d + coin_pen, d)
        };
        if let Some(phase) = c.fight_phase {
            // Scan all candidates: a short phase can fall between stride samples.
            return cands
                .iter()
                .filter_map(|&t| {
                    let guide = self.pts[t as usize].fight_phase;
                    if guide.is_some_and(|other| other != phase) {
                        return None;
                    }
                    let (score, distance) = score_at(t);
                    Some((guide.is_none(), score, t, distance))
                })
                .min_by(|a, b| a.0.cmp(&b.0).then(a.1.total_cmp(&b.1)).then(a.2.cmp(&b.2)))
                .map(|(_, _, t, distance)| (t as usize, distance));
        }
        if cands.len() <= 512 {
            let mut best: Option<(f32, u32, f32)> = None;
            for &t in cands {
                let (sc, d) = score_at(t);
                if best.is_none_or(|(bs, bt, _)| sc < bs || (sc == bs && t < bt)) {
                    best = Some((sc, t, d));
                }
            }
            return best.map(|(_, t, d)| (t as usize, d));
        }
        // Coarse stride-4 scan + local +-6 refinement for large guides (sub-microsecond).
        let mut best_pos = 0usize;
        let mut best_sc = f32::INFINITY;
        let mut idx = 0usize;
        while idx < cands.len() {
            let (sc, _) = score_at(cands[idx]);
            if sc < best_sc {
                best_sc = sc;
                best_pos = idx;
            }
            idx += 4;
        }
        let lo = best_pos.saturating_sub(6);
        let hi = (best_pos + 6).min(cands.len() - 1);
        let mut best: Option<(f32, u32, f32)> = None;
        for &t in &cands[lo..=hi] {
            let (sc, d) = score_at(t);
            if best.is_none_or(|(bs, bt, _)| sc < bs || (sc == bs && t < bt)) {
                best = Some((sc, t, d));
            }
        }
        best.map(|(_, t, d)| (t as usize, d))
    }

    /// Live-state variant of [`Route::guide_anchor`]: locates the nearest guide
    /// index `(guide_idx, spatial_dist)` for a live emulator state `st` (used
    /// when `PressThrough` exits a busy/dialog state into a controllable frame).
    pub fn guide_anchor_state(&self, st: &St) -> Option<(usize, f32)> {
        if !self.guide_mode || self.pts.is_empty() {
            return None;
        }
        let zone = crate::search::zone(st);
        let cbits = zone_course_star_bits(zone, &st.collected());
        let gmask = self.guide_gained_mask.get(&zone).copied().unwrap_or(0);
        let rel_bits = cbits & gmask;
        let cands = self
            .by_guide_place
            .get(&(zone, st.act, rel_bits))
            .or_else(|| self.by_guide_place.get(&(zone, 0, rel_bits)))
            .or_else(|| self.by_guide_zone.get(&zone))?;
        if cands.is_empty() {
            return None;
        }
        let pos = st.pos;
        let score_at = |t: u32| -> (f32, f32) {
            let pt = &self.pts[t as usize];
            let d = dist(pt.pos, pos);
            let coin_pen = if pt.coins > 0 || st.coins > 0 {
                12.0 * (pt.coins - st.coins).abs() as f32
            } else {
                0.0
            };
            (d + coin_pen, d)
        };
        let mut best: Option<(f32, u32, f32)> = None;
        for &t in cands {
            let (sc, d) = score_at(t);
            if best.is_none_or(|(bs, bt, _)| sc < bs || (sc == bs && t < bt)) {
                best = Some((sc, t, d));
            }
        }
        best.map(|(_, t, d)| (t as usize, d))
    }

    /// Whether the route ever visits `(zone, stars, keys)`.
    pub fn has_place(&self, zone: u32, stars: i16, keys: u8) -> bool {
        self.by_place.contains_key(&(zone, stars, keys))
    }

    /// Whether the route ever visits `zone` (at any star/key count).
    pub fn has_zone(&self, zone: u32) -> bool {
        self.anchors_by_zone.contains_key(&zone)
    }

    /// The first route state with `key` (ignoring `Stage.coin_pareto` field 9
    /// and `Root.req_stars` trial-goal tag).
    pub fn index_of(&self, key: &[Entry]) -> Option<usize> {
        use objective_scattershot::objectives::progress::ROOT_TRIAL_REQ_STARS;
        let has_req_tag = key.iter().any(|e| e.0 == 0 && e.1 == ROOT_TRIAL_REQ_STARS);
        if has_coin_pareto_entry(key, &self.stage_ids) || has_req_tag {
            let mut stripped = strip_coin_pareto(key, &self.stage_ids).into_vec();
            if has_req_tag {
                stripped.retain(|e| !(e.0 == 0 && e.1 == ROOT_TRIAL_REQ_STARS));
            }
            self.by_key.get(stripped.as_slice()).map(|&t| t as usize)
        } else {
            self.by_key.get(key).map(|&t| t as usize)
        }
    }

    /// Where cell `c` is on the route: in `guide_mode`, delegates to cross-ROM
    /// [`Route::guide_anchor`]; otherwise its key's first route state, else the
    /// nearest route state in its zone with its stars and keys (the earliest
    /// of equals). None if neither (or before the route's start).
    pub fn anchor(&self, a: &Archive, c: &Cell) -> Option<usize> {
        if self.guide_mode {
            return self.guide_anchor(a, c).map(|(t, _)| t);
        }
        if let Some(t) = self.index_of(&c.key).filter(|&t| t >= self.start) {
            return Some(t);
        }
        let (keys, stars) = progress(c);
        let zone = a.nodes[c.node as usize].zone;
        let pos = c.pos.map(|v| v as f32);
        let near = self.by_place.get(&(zone, stars?, keys?))?;
        near.iter().map(|&t| (dist(self.pts[t as usize].pos, pos), t)).min_by(|x, y| x.0.total_cmp(&y.0).then(x.1.cmp(&y.1))).map(|x| x.1 as usize)
    }
}

/// A cell's (keys, stars), from the Root objective's entries (id 0, fields
/// 1 and 2; the pipe checks that objective 0 is a Root).
pub fn progress(c: &Cell) -> (Option<u8>, Option<i16>) {
    let get = |f: u8| c.key.iter().find(|e| e.0 == 0 && e.1 == f).map(|e| e.2);
    (get(1).map(|v| v as u8), get(2).map(|v| v as i16))
}

/// A key's `ddd_sub` flag from Root field 6 (0 when absent or `key_ddd_sub: false`).
pub fn key_ddd_sub(key: &[Entry]) -> i32 {
    key.iter().find(|e| e.0 == 0 && e.1 == 6).map_or(0, |e| e.2)
}

// ---------- the corridor ----------

/// The route's positions per phase (or per zone in cross-ROM `guide_mode`), in a grid of the corridor's width.
pub struct Corridor {
    pub width: f32,
    pub guide_mode: bool,
    grid: HashMap<(Phase, [i32; 3]), Vec<[f32; 3]>>,
    zone_grid: HashMap<(u32, [i32; 3]), Vec<[f32; 3]>>,
}

impl Corridor {
    pub fn new(width: f32, pts: &[RoutePt]) -> Corridor {
        let mut grid: HashMap<(Phase, [i32; 3]), Vec<[f32; 3]>> = HashMap::new();
        let thin = width / 8.0;
        for p in pts {
            let v = grid.entry((p.phase, Self::bucket(width, p.pos))).or_default();
            // Points closer than width / 8 to the last one kept add nothing.
            if v.last().is_none_or(|&q| dist(q, p.pos) > thin) {
                v.push(p.pos);
            }
        }
        Corridor { width, guide_mode: false, grid, zone_grid: HashMap::new() }
    }

    /// Cross-ROM guide corridor: indexes by `(zone, bucket)` ignoring global stars/keys/act.
    pub fn new_guide(width: f32, pts: &[RoutePt]) -> Corridor {
        let mut zone_grid: HashMap<(u32, [i32; 3]), Vec<[f32; 3]>> = HashMap::new();
        let thin = width / 8.0;
        for p in pts {
            let v = zone_grid.entry((p.phase.0, Self::bucket(width, p.pos))).or_default();
            if v.last().is_none_or(|&q| dist(q, p.pos) > thin) {
                v.push(p.pos);
            }
        }
        Corridor { width, guide_mode: true, grid: HashMap::new(), zone_grid }
    }

    fn bucket(w: f32, p: [f32; 3]) -> [i32; 3] {
        p.map(|v| (v / w).floor() as i32)
    }

    /// Whether `st` is within the width of a route state of its phase (or zone in `guide_mode`).
    pub fn admits(&self, st: &St) -> bool {
        let b = Self::bucket(self.width, st.pos);
        if self.guide_mode {
            let z = crate::search::zone(st);
            for dx in -1..=1 {
                for dy in -1..=1 {
                    for dz in -1..=1 {
                        if let Some(v) = self.zone_grid.get(&(z, [b[0] + dx, b[1] + dy, b[2] + dz]))
                            && v.iter().any(|&q| dist(q, st.pos) <= self.width)
                        {
                            return true;
                        }
                    }
                }
            }
            return false;
        }
        let ph = phase(st);
        for dx in -1..=1 {
            for dy in -1..=1 {
                for dz in -1..=1 {
                    if let Some(v) = self.grid.get(&(ph, [b[0] + dx, b[1] + dy, b[2] + dz]))
                        && v.iter().any(|&q| dist(q, st.pos) <= self.width)
                    {
                        return true;
                    }
                }
            }
        }
        false
    }
}

// ---------- the beat-the-record objective ----------

/// Within this distance of the target in its phase is done, even if the key
/// differs (a field that doesn't matter here, e.g. a Near objective's).
pub const DONE_DIST: f32 = 150.0;
/// The key is compared only this close (cheap: most frames are further).
const KEY_DIST: f32 = 2000.0;
/// Reach a route state sooner than the record for its key.
///
/// - ETA: in the target's phase, `frames_for(distance to it)`; in an earlier
///   phase of the route between anchor and target (another zone, before a
///   star or key), the distance to where the route left that phase plus the
///   route's frames from there to the target; any other phase is Lost.
/// - Done: in the target's phase, the schema key equal to the target's, or
///   within [`DONE_DIST`] of it (keys can differ in fields that don't matter
///   to the route, so equality alone is too strict).
/// - Lost ONLY on strict, zero-velocity-assumption bounds: `s.frame ≥ record`,
///   death/life loss, or leaving the route's phase sequence (never kills wind-up
///   strategies like BLJs, wall-kick setups, or long jumps by forcing a pace!).
/// Whether `s`'s current main course already has its 100-coin star (bit 6).
#[inline]
fn has_100c_star(s: &St) -> bool {
    (1..=15).contains(&s.course) && s.has_star(s.course, 6)
}

pub struct ReachRoute<'a> {
    tree: &'a Tree,
    pub frame: u32,
    pub record: u32,
    pos: [f32; 3],
    /// Downstream route velocity at `self.pos` (`RoutePt::vel`) for end-to-end
    /// exit-momentum continuity scoring in [`ReachRoute::done_frames`].
    target_vel: [f32; 3],
    phase: Phase,
    guide_mode: bool,
    target_zone: u32,
    target_act: u8,
    gained_course_bits: u8,
    anchor_red_coins: u8,
    anchor_coins: i16,
    target_red_coins: u8,
    target_coins: i16,
    target_level: u16,
    anchor_supply_sig: u16,
    target_supply_sig: u16,
    suffix_cluster_coins: [u8; 16],
    target_final_coins: i16,
    key: &'a [Entry],
    /// When the start state entered its zone; unset, it is taken to be as old in its
    /// zone as the route's anchor (a carry that tracked the route up to there).
    start_entry: Option<u32>,
    anchor_zone_frames: u32,
    /// Earlier phases (or earlier red-coin counts): where the route leaves each, and when.
    legs: Vec<(Phase, u8, [f32; 3], u32)>,
    /// Cross-ROM guide legs: `(zone, act, gained_bits_in_zone, red_coins, pos, frame)`.
    guide_legs: Vec<(u32, u8, u8, u8, [f32; 3], u32)>,
    /// True if any point along `anchor..=target` swims without Metal Cap:
    /// attaches the `27.55 u/f` breaststroke cadence overlay while underwater.
    underwater: bool,
    budget: GaBudget,
}

impl<'a> ReachRoute<'a> {
    pub fn new(tree: &'a Tree, route: &'a Route, anchor: usize, target: usize, record: u32) -> ReachRoute<'a> {
        let t = &route.pts[target];
        let a_pt = &route.pts[anchor];
        let mut legs = Vec::new();
        let mut guide_legs = Vec::new();
        let mut first_zone_bits: HashMap<u32, u8> = HashMap::new();
        if route.guide_mode {
            for i in anchor..=target {
                first_zone_bits.entry(route.pts[i].phase.0).or_insert(route.pts[i].course_star_bits);
            }
            for i in anchor..target {
                let cur = &route.pts[i];
                let nxt = &route.pts[i + 1];
                if cur.phase.0 != nxt.phase.0
                    || cur.phase.3 != nxt.phase.3
                    || cur.course_star_bits != nxt.course_star_bits
                    || cur.red_coins != nxt.red_coins
                {
                    let base = first_zone_bits.get(&cur.phase.0).copied().unwrap_or(0);
                    let gained = cur.course_star_bits & !base;
                    guide_legs.push((cur.phase.0, cur.phase.3, gained, cur.red_coins, cur.pos, cur.frame));
                }
            }
        } else {
            for i in anchor..target {
                if route.pts[i].phase != route.pts[i + 1].phase
                    || route.pts[i].red_coins != route.pts[i + 1].red_coins
                {
                    legs.push((route.pts[i].phase, route.pts[i].red_coins, route.pts[i].pos, route.pts[i].frame));
                }
            }
        }
        let target_base_bits = first_zone_bits.get(&t.phase.0).copied().unwrap_or(t.course_star_bits);
        let gained_course_bits = if route.guide_mode {
            t.course_star_bits & !target_base_bits
        } else {
            0
        };
        let target_level = (t.phase.0 / 256) as u16;
        let mut target_final_coins = t.coins;
        for pt in &route.pts[target..] {
            if (pt.phase.0 / 256) as u16 != target_level {
                break;
            }
            target_final_coins = target_final_coins.max(pt.coins);
        }
        let span = target.saturating_sub(anchor);
        let h = (span + 40).min(360);
        let (pop, gens) = if span <= 96 { (20, 8) } else { (24, 10) };
        let underwater = route.pts[anchor..=target].iter().any(|pt| pt.swimming);
        ReachRoute {
            tree,
            frame: t.frame,
            record,
            pos: t.pos,
            target_vel: t.vel,
            phase: t.phase,
            guide_mode: route.guide_mode,
            target_zone: t.phase.0,
            target_act: t.phase.3,
            gained_course_bits,
            anchor_red_coins: a_pt.red_coins,
            anchor_coins: a_pt.coins,
            target_red_coins: t.red_coins,
            target_coins: t.coins,
            target_level,
            anchor_supply_sig: a_pt.supply_sig,
            target_supply_sig: t.supply_sig,
            suffix_cluster_coins: t.suffix_cluster_coins,
            target_final_coins,
            key: &t.key,
            start_entry: None,
            anchor_zone_frames: a_pt.zone_frames,
            legs,
            guide_legs,
            underwater,
            budget: GaBudget { population: pop, generations: gens, horizon: h },
        }
    }

    /// The start state's exact zone entry ([`Archive::entry_frames`]).
    pub fn entered_at(mut self, frame: u32) -> Self {
        self.start_entry = Some(frame);
        self
    }

    /// The zone age of `s`, following the rollout's zone changes in `mem`.
    fn zone_frames(&self, s: &St, start: &St, mem: &mut Mem) -> u32 {
        let z = crate::search::zone(s);
        if mem.flags != z + 1 {
            let started_here = mem.flags == 0 && z == crate::search::zone(start);
            let entry = if started_here {
                self.start_entry.unwrap_or_else(|| start.frame.saturating_sub(self.anchor_zone_frames))
            } else {
                s.frame
            };
            (mem.flags, mem.f[0]) = (z + 1, entry as f64);
        }
        s.frame.saturating_sub(mem.f[0] as u32)
    }

    /// Tighten the GA horizon for spatial loop-skips (where the straight-line
    /// distance is much shorter than `target - anchor`).
    pub fn with_horizon(mut self, h: usize) -> Self {
        self.budget.horizon = h.max(24).min(self.budget.horizon);
        self
    }

    /// The point to head for from `s` and the frames after it, if `s` is in
    /// a phase on the way.
    fn locate(&self, s: &St) -> Option<([f32; 3], f64)> {
        let rc = s.red_coins.clamp(0, 8) as u8;
        if self.guide_mode {
            let z = crate::search::zone(s);
            let cur_cbits = zone_course_star_bits(z, &s.collected());
            let act_ok = |ta: u8| ta == 0 || s.act == 0 || s.act == ta;
            if z == self.target_zone
                && act_ok(self.target_act)
                && (cur_cbits & self.gained_course_bits) == self.gained_course_bits
                && rc >= self.target_red_coins
            {
                return Some((self.pos, obrrt_core::regime_eta_frames(s, self.pos)));
            }
            let exact = (self.guide_legs.iter())
                .filter(|l| l.0 == z && act_ok(l.1) && (cur_cbits & l.2) == l.2 && l.3 == rc)
                .map(|l| (l.4, obrrt_core::regime_eta_frames(s, l.4) + self.frame.saturating_sub(l.5) as f64))
                .min_by(|a, b| a.1.total_cmp(&b.1));
            if exact.is_some() {
                return exact;
            }
            let ge_rc = (self.guide_legs.iter())
                .filter(|l| l.0 == z && act_ok(l.1) && (cur_cbits & l.2) == l.2 && rc >= l.3)
                .map(|l| (l.4, obrrt_core::regime_eta_frames(s, l.4) + self.frame.saturating_sub(l.5) as f64))
                .min_by(|a, b| a.1.total_cmp(&b.1));
            if ge_rc.is_some() {
                return ge_rc;
            }
            // Cross-ROM bridge tolerance: if Mario is in the target zone (or a leg zone)
            // with fewer red coins than the human guide (bridging onto the path), still steer
            // smoothly toward the next leg / target instead of returning Lost!
            let any_leg = (self.guide_legs.iter())
                .filter(|l| l.0 == z && act_ok(l.1))
                .map(|l| (l.4, obrrt_core::regime_eta_frames(s, l.4) + self.frame.saturating_sub(l.5) as f64))
                .min_by(|a, b| a.1.total_cmp(&b.1));
            if any_leg.is_some() {
                return any_leg;
            }
            if z == self.target_zone {
                return Some((self.pos, obrrt_core::regime_eta_frames(s, self.pos)));
            }
            return None;
        }
        let ph = phase(s);
        if ph == self.phase && rc >= self.target_red_coins {
            return Some((self.pos, obrrt_core::regime_eta_frames(s, self.pos)));
        }
        let exact = (self.legs.iter())
            .filter(|l| l.0 == ph && l.1 == rc)
            .map(|l| (l.2, obrrt_core::regime_eta_frames(s, l.2) + (self.frame - l.3) as f64))
            .min_by(|a, b| a.1.total_cmp(&b.1));
        if exact.is_some() {
            return exact;
        }
        (self.legs.iter())
            .filter(|l| l.0 == ph && rc >= l.1)
            .map(|l| (l.2, obrrt_core::regime_eta_frames(s, l.2) + (self.frame - l.3) as f64))
            .min_by(|a, b| a.1.total_cmp(&b.1))
    }
}

/// End-to-end exit-momentum continuity cost (in frames, `0.0..=8.0`) when
/// `ReachRoute` finishes at a moving route waypoint (`target_hspeed >= 16 u/f`).
/// Rewards arriving at or above `target_vel` in the downstream direction (`0.0`)
/// and penalizes brake/bonk/misaligned rejoins that would bleed time downstream.
pub(crate) fn velocity_match_done_frames(s_vel: [f32; 3], target_vel: [f32; 3]) -> f64 {
    let norm = target_vel[0].hypot(target_vel[2]) as f64;
    if norm < 16.0 {
        return 0.0;
    }
    let proj = ((s_vel[0] * target_vel[0] + s_vel[2] * target_vel[2]) as f64) / norm;
    // Only the speed asked for is capped: the direction keeps its true length.
    let deficit = (norm.min(200.0) - proj).max(0.0);
    (deficit / 10.0).min(8.0)
}

impl Objective for ReachRoute<'_> {
    fn kind(&self) -> &'static str {
        "Speed::ReachRoute"
    }
    fn key(&self) -> String {
        format!("Speed::ReachRoute@{}", self.frame)
    }
    fn obj_weight(&self, _: &St) -> f64 {
        1.0
    }
    fn base_criteria(&self, _: &St) -> bool {
        true
    }
    fn eta(&self, s: &St, start: &St, mem: &mut Mem) -> Eta {
        let zone_frames = self.zone_frames(s, start, mem);
        if s.frame >= self.record || (start.level != 1 && crate::search::DeathGuard::new(start).route_failed(s)) {
            return Eta::Lost;
        }
        if self.guide_mode {
            let z = crate::search::zone(s);
            let cur_rc = s.red_coins.clamp(0, 8) as u8;
            let start_rc = start.red_coins.clamp(0, 8) as u8;
            let needed_rc_gain = self.target_red_coins.saturating_sub(self.anchor_red_coins);
            let rc_ok = cur_rc >= start_rc.saturating_add(needed_rc_gain).min(self.target_red_coins);
            let needed_coin_gain = (self.target_coins - self.anchor_coins).max(0);
            let coins_ok = self.target_coins <= 0
                || needed_coin_gain == 0
                || s.coins >= 100
                || has_100c_star(s)
                || s.coins >= (start.coins + needed_coin_gain).min(self.target_coins);
            let cur_cbits = zone_course_star_bits(z, &s.collected());
            let act_ok = self.target_act == 0 || s.act == 0 || s.act == self.target_act;
            if z == self.target_zone
                && act_ok
                && (cur_cbits & self.gained_course_bits) == self.gained_course_bits
                && rc_ok
                && coins_ok
                && dist(s.pos, self.pos) <= DONE_DIST
            {
                return Eta::Done;
            }
            return match self.locate(s) {
                Some((_, e)) => Eta::Frames(e),
                None => Eta::Lost,
            };
        }
        let cur_sig = if s.level == self.target_level {
            self.anchor_supply_sig
                | objective_scattershot::objectives::coin_clusters::area_supply_sig(s)
        } else {
            objective_scattershot::objectives::coin_clusters::area_supply_sig(s)
        };
        if self.target_final_coins >= 100
            && self.tree.tracks_coins(s)
            && !has_100c_star(s)
            && !objective_scattershot::objectives::coin_clusters::is_coin_feasible(s, cur_sig)
        {
            return Eta::Lost;
        }
        let overlap = overlap_loss(cur_sig, self.target_supply_sig, &self.suffix_cluster_coins);
        let rem_max = ((self.target_final_coins - self.target_coins) - overlap).max(0);
        let coins_ok = self.target_coins <= 0
            || s.coins >= 100
            || has_100c_star(s)
            || (s.coins >= self.target_coins + overlap
                && (self.target_final_coins < 100
                    || !self.tree.tracks_coins(s)
                    || s.coins + rem_max >= 100));
        if phase(s) == self.phase
            && (s.red_coins.clamp(0, 8) as u8) >= self.target_red_coins
            && coins_ok
        {
            let d = dist(s.pos, self.pos);
            if d <= DONE_DIST || (d <= KEY_DIST && *self.tree.key_with_zone_frames(s, Some(zone_frames)) == *self.key) {
                return Eta::Done;
            }
        }
        match self.locate(s) {
            Some((_, e)) => Eta::Frames(e),
            None => Eta::Lost,
        }
    }
    fn done_frames(&self, s: &St, _mem: &Mem) -> f64 {
        velocity_match_done_frames(s.vel, self.target_vel)
    }
    fn ga_budget(&self) -> Option<GaBudget> {
        Some(self.budget)
    }
    fn precision(&self) -> Precision {
        Precision::Precise
    }
    fn needs_objects(&self) -> bool {
        self.tree.objects
    }
    fn steer_target(&self, s: &St) -> Option<[f32; 3]> {
        self.locate(s).map(|l| l.0)
    }
    fn pad_overlay(&self) -> Option<obrrt_core::PadOverlay> {
        self.underwater.then(obrrt_objectives::extra::tech::swim::breaststroke_overlay)
    }
    fn gen0_seeds(&self, s: &St) -> Vec<Vec<GamePad>> {
        let Some((aim, _)) = self.locate(s) else {
            return Vec::new();
        };
        let mut seeds = obrrt_objectives::inverse::solve_to_point(
            s,
            aim,
            obrrt_core::target::BoundKind::InverseGoTo,
        );
        seeds.retain(|p| !p.is_empty() && p.len() <= self.budget.horizon);
        seeds.sort_by_key(Vec::len);
        seeds.dedup();
        seeds.truncate(10);
        seeds
    }
    fn gen0_policies(&self, s: &St) -> Vec<(usize, obrrt_core::PadPolicy)> {
        let Some((aim, _)) = self.locate(s) else {
            return Vec::new();
        };
        obrrt_objectives::inverse::dive_policies_for_point(s, aim, 96.0)
    }
}

/// Unlimited per-hop freewheeling horizon for inverse propagation & carry so
/// locked-on rollouts cascade straight through downstream visits (`10,000f+`)
/// in a single hop, bounded only by `carry_end` / `speed_to` / `guide_to` /
/// `trial_goal`, genuine divergence, or [`DominanceTracker`].
pub(crate) const PROP_HOP_MAX_SPAN: usize = usize::MAX;
/// Hard simulated-frame budget for ONE coordinator-side propagation pass
/// (`propagate_bounded`). `PROP_HOP_MAX_SPAN` is unlimited (v85 freewheeling), so
/// a single hop can otherwise span the whole 120-star route (100k+ frames) and,
/// with up to 6 waits per anchor, monopolise the main thread for minutes with no
/// progress output (workers idle). The budget is deterministic (frames, never
/// wall-clock), so search results stay reproducible. The pass simply yields and
/// resumes on the next `propagate_bounded` call, which happens after every merge.
pub(crate) const PROP_CALL_FRAME_BUDGET: u64 = 50_000;
/// Deterministic work budget shared by every inverse-propagation hop inside one
/// `propagate_bounded` pass (see [`PROP_CALL_FRAME_BUDGET`]).
#[derive(Clone, Copy, Debug)]
pub(crate) struct PropBudget {
    remaining: u64,
}

impl PropBudget {
    #[inline]
    pub fn new(frames: u64) -> Self {
        Self { remaining: frames }
    }

    /// Charges `frames` to the budget. Returns `false` (and clamps to zero) when
    /// the request does not fit, so a `while budget.spend(1) {}` drain always
    /// terminates in at most the initial number of frames.
    #[inline]
    pub fn spend(&mut self, frames: u64) -> bool {
        if frames > self.remaining {
            self.remaining = 0;
            return false;
        }
        self.remaining -= frames;
        true
    }

    #[cfg(test)]
    pub fn exhausted(&self) -> bool {
        self.remaining == 0
    }

    #[cfg(test)]
    pub fn remaining(&self) -> u64 {
        self.remaining
    }
}
/// Initial controllable-frame grace window before dominance early-cutoff activates
/// (gives analytical rejoins room to land cleanly).
pub(crate) const PROP_STALE_GRACE: usize = 24;
/// Abort inverse propagation after this many consecutive controllable frames
/// that neither improve an archive bucket nor beat the reference frame.
pub(crate) const PROP_STALE_CUTOFF: usize = 600;

/// Tracks per-hop dominance early-cutoff during inverse reference following.
#[derive(Default, Clone, Copy, Debug)]
pub(crate) struct DominanceTracker {
    pub ctrl_frames: usize,
    pub stale_streak: usize,
}

impl DominanceTracker {
    #[inline]
    pub fn reset_grace(&mut self) {
        self.ctrl_frames = 0;
        self.stale_streak = 0;
    }

    /// Advance one frame. Returns `true` once `PROP_STALE_CUTOFF` consecutive
    /// controllable frames (after `PROP_STALE_GRACE`) fail to either improve an
    /// archive bucket (`beat_archive`) or beat the reference frame (`beat_ref`).
    #[inline]
    pub fn step(&mut self, controllable: bool, beat_archive: bool, beat_ref: bool) -> bool {
        if !controllable {
            return false;
        }
        self.ctrl_frames += 1;
        if beat_archive || beat_ref {
            self.stale_streak = 0;
            return false;
        }
        if self.ctrl_frames > PROP_STALE_GRACE {
            self.stale_streak += 1;
            return self.stale_streak >= PROP_STALE_CUTOFF;
        }
        false
    }
}

/// Telemetry counters returned by worker-side analytical inverse rejoin attempts.
#[derive(Default, Clone, Copy, Debug)]
pub(crate) struct InverseCounters {
    pub tried: u64,
    pub hit: u64,
    pub dom_cutoffs: u64,
}

// At negative walking speeds the turn clamp also reduces stick magnitude.
// Keep the original input on a matching trajectory (e.g. SL's igloo BLJ).
fn matched_backward_walk(cur: &St, rp: &RoutePt) -> bool {
    cur.action == ACT_WALKING
        && cur.forward_vel <= -16.0
        && rp.action == cur.action
        && rp.phase == phase(cur)
        && rp.pos == cur.pos
        && rp.vel == cur.vel
        && rp.cam_yaw == cur.cam_yaw
        && rp.cam_selection == cur.cam_selection
}

/// Compute one closed-loop inverse-tracked `GamePad` step at route index `j`,
/// looking up to 6 frames ahead within the same zone/controllable segment and
/// locating the next landing target within 40 frames when Mario is airborne.
/// Bit-identical to camera-yaw-rotated `route.inputs[j + 1]` when on-rail (`<= 12u`).
pub(crate) fn inverse_step_pad(
    cur: &St,
    route: &Route,
    j: usize,
    last: usize,
    cfg: &Config,
) -> GamePad {
    let rp = &route.pts[j];
    let ref_pad = route.inputs.get(j + 1).copied().unwrap_or_default();
    if matched_backward_walk(cur, rp) {
        return cfg.buttons.apply(ref_pad);
    }
    let hi_la = (j + 6).min(last);
    let mut la_idx = j;
    for k in (j + 1)..=hi_la {
        let p = &route.pts[k];
        if p.phase.0 != rp.phase.0 || !p.controllable {
            break;
        }
        la_idx = k;
    }
    if la_idx == j && j + 1 <= last && route.pts[j + 1].phase.0 == rp.phase.0 {
        la_idx = j + 1;
    }
    let lookahead_pos = route.pts[la_idx].pos;
    let lookahead_dt = la_idx.saturating_sub(j).max(1) as f32;

    let land_target = if cur.action_has(obrrt_core::layout::ACT_FLAG_AIR) {
        let hi_land = (j + 40).min(last);
        let mut found = None;
        for k in (j + 1)..=hi_land {
            let p = &route.pts[k];
            if p.phase.0 != rp.phase.0 {
                break;
            }
            if !p.airborne {
                found = Some((p.pos, (k - j) as f32));
                break;
            }
        }
        found
    } else {
        None
    };

    let pad = obrrt_objectives::inverse::inverse_track_pad(
        cur,
        rp.pos,
        rp.vel,
        rp.airborne,
        ref_pad,
        rp.cam_yaw,
        lookahead_pos,
        lookahead_dt,
        land_target,
    );
    // Near the guide (<= 45u, e.g. on-rail or slight ~20u cross-ROM drift), clamp
    // spurious >80° walking turns when the guide isn't braking; far off-route (> 45u),
    // allow closed-loop pure-pursuit to execute full U-turns back onto the rail.
    let pad = if dist(cur.pos, rp.pos) <= 45.0 {
        clamp_guide_walking_turn_pad(pad, cur, route, j)
    } else {
        pad
    };
    cfg.buttons.apply(pad)
}

const ACT_WALKING: u32 = 0x0400_0440;
/// Maximum safe `|intendedYaw - faceYaw|` during moving `ACT_WALKING` guide
/// grafting (`80° = 14563` SM64 yaw units), staying cleanly below `90°`
/// (`16384`, negative `cos(dYaw)` deceleration) and `100°` (`0x471C`,
/// `ACT_TURNING_AROUND` `0x0000_0443` brake).
pub(crate) const GUIDE_WALK_MAX_TURN_YAW: u16 = 14563;

#[inline]
fn is_guide_braking_action(action: u32) -> bool {
    matches!(
        action,
        0x0000_0443 // ACT_TURNING_AROUND
            | 0x0000_0444 // ACT_FINISH_TURNING_AROUND
            | 0x0400_0445 // ACT_BRAKING
            | 0x0C00_023D // ACT_BRAKING_STOP
            | 0x0400_044A // ACT_DECELERATING
    )
}

/// Yaw-safe walking turn clamp for `Speed::GuideGraft` / `guide_transplant_step_pad`:
/// when live Mario is moving in `ACT_WALKING` (`0x0400_0440`, `forward_vel >= 8.0`)
/// and the guide is NOT intentionally braking at `j` or `j + 1`, clamp any grafted
/// stick whose `intended_yaw` exceeds `80°` (`14563` yaw units) from `cur.yaw` back
/// into `<= 80°` preserving turn sign and stick magnitude so Mario curves smoothly
/// instead of triggering a spurious `ACT_TURNING_AROUND` / `ACT_DECELERATING` brake.
pub(crate) fn clamp_guide_walking_turn_pad(
    pad: GamePad,
    cur: &St,
    route: &Route,
    j: usize,
) -> GamePad {
    if cur.action != ACT_WALKING
        || (cur.forward_vel < 8.0 && cur.forward_vel > -16.0)
        || !cur.controllable()
        || cur.modal()
        || (pad.stick_x == 0 && pad.stick_y == 0)
    {
        return pad;
    }
    let guide_braking = is_guide_braking_action(route.pts[j].action)
        || route.pts.get(j + 1).is_some_and(|n| is_guide_braking_action(n.action));
    if guide_braking {
        return pad;
    }
    let Some((iyaw, imag)) = obrrt_objectives::inverse::intended_yaw_for_stick(
        pad.stick_x,
        pad.stick_y,
        cur.cam_yaw,
    ) else {
        return pad;
    };
    let dyaw = iyaw.wrapping_sub(cur.yaw);
    // Backwards high-speed BLJ walking (`fv <= -16.0`): clamp any >80° stick back
    // into SM64's exact `±0x800` per-frame walking turn rate preserving turn sign
    // and low steering magnitude (`4.8..11.2`), giving the exact same `approach_s32`
    // turn while preventing deceleration / `ACT_TURNING_AROUND` if `fv` crosses 0.
    if cur.forward_vel <= -16.0 {
        if dyaw.unsigned_abs() <= GUIDE_WALK_MAX_TURN_YAW {
            return pad;
        }
        // Aim ±0x1000 (±22.5°): guaranteed >= ±0x800 after N64 stick deadzone
        // quantization (exact full SM64 walking turn rate) and far below the
        // ±0x471C `analog_stick_held_back` threshold.
        let step: i16 = if dyaw < 0 { -0x1000 } else { 0x1000 };
        let target_yaw = cur.yaw.wrapping_add(step);
        let (rx, ry) = obrrt_objectives::inverse::stick_for_yaw_and_mag(
            target_yaw,
            cur.cam_yaw,
            imag.clamp(4.8, 11.2),
        );
        return GamePad::new(pad.button, rx, ry);
    }
    if dyaw.unsigned_abs() <= GUIDE_WALK_MAX_TURN_YAW {
        return pad;
    }
    let sign: i16 = if dyaw < 0 { -1 } else { 1 };
    for margin in [0i16, 256, 512, 1024] {
        let limit = (GUIDE_WALK_MAX_TURN_YAW as i16).saturating_sub(margin);
        let target_yaw = cur.yaw.wrapping_add(sign.saturating_mul(limit));
        let delta = target_yaw.wrapping_sub(iyaw);
        let cand = obrrt_objectives::inverse::rotate_pad_for_cam_yaw(pad, delta, 0);
        if let Some((cyaw, _)) = obrrt_objectives::inverse::intended_yaw_for_stick(
            cand.stick_x,
            cand.stick_y,
            cur.cam_yaw,
        ) {
            let cdyaw = cyaw.wrapping_sub(cur.yaw);
            if cdyaw.unsigned_abs() <= GUIDE_WALK_MAX_TURN_YAW
                && (cdyaw == 0 || (cdyaw < 0) == (sign < 0))
            {
                return cand;
            }
        }
    }
    let target_yaw = cur.yaw.wrapping_add(sign.saturating_mul(GUIDE_WALK_MAX_TURN_YAW as i16 - 256));
    let (rx, ry, _) = obrrt_objectives::inverse::exact_stick_for_yaw(target_yaw, cur.cam_yaw, 1.0);
    GamePad::new(pad.button, rx, ry)
}

/// Returns `true` when `trial_goal` targets coins (`Coins`) or any 100-coin star bit (`0x40`).
#[inline]
fn trial_goal_is_coin_sensitive(trial_goal: Option<crate::config::TrialGoal>) -> bool {
    match trial_goal {
        Some(crate::config::TrialGoal::Coins { .. }) => true,
        Some(crate::config::TrialGoal::Stars { req_stars, .. }) => req_stars.iter().any(|&m| (m & 0x40) != 0),
        _ => false,
    }
}

/// Coin-gating check for cross-ROM `auto_graft` / guide input transplants:
/// when the guide gains coins, `guide_coins >= 50`, or `trial_goal` targets
/// coins / a 100c star (`0x40`), reject grafting a lower-coin state
/// (`cur_coins + 2 < guide_coins`, while `cur_coins < 100`) onto a higher-coin
/// guide segment (prevents BoB `c=80..82 -> 99c` and BBH `c=68 -> 73c` grafts!).
#[inline]
pub(crate) fn guide_graft_coin_ok(
    cur_coins: i16,
    guide_coins: i16,
    guide_gains_coins: bool,
    trial_goal: Option<crate::config::TrialGoal>,
) -> bool {
    if guide_coins <= 0 || cur_coins >= 100 {
        return true;
    }
    let sensitive = guide_gains_coins || guide_coins >= 50 || trial_goal_is_coin_sensitive(trial_goal);
    !sensitive || cur_coins.saturating_add(2) >= guide_coins
}

/// Maximum closed-loop heading correction (`±0x0600` = `±8.4°`) applied by
/// `guide_transplant_step_pad` when `cur.cam_yaw != rp.cam_yaw` and Mario has drifted
/// `0.15..90.0u` horizontally from `rp.pos`.
const GUIDE_TRANSPLANT_POS_CORR_MAX_YAW: i16 = 0x0600;

/// Bounded closed-loop position-error heading correction for cross-camera guide
/// transplants (`cur.cam_yaw != rp.cam_yaw`): nudges `rotated_pad`'s world `intended_yaw`
/// by the differential lookahead angle `yaw(rp.pos + 2*rp.vel - cur.pos) - yaw(2*rp.vel)`
/// clamped to `±0x0600` (`±8.4°`), preserving stick magnitude and producing zero offset
/// when `cur.pos == rp.pos` (never fighting intentional human curves or air-braking).
fn guide_transplant_pos_feedback_pad(cur: &St, rp: &RoutePt, rotated_pad: GamePad) -> GamePad {
    if cur.cam_yaw == rp.cam_yaw
        || (rotated_pad.stick_x == 0 && rotated_pad.stick_y == 0)
        || obrrt_objectives::extra::tech::swim::is_swimming_unarmored(cur)
    {
        return rotated_pad;
    }
    let ex = rp.pos[0] - cur.pos[0];
    let ez = rp.pos[2] - cur.pos[2];
    let hdist = ex.hypot(ez);
    if !(0.15..90.0).contains(&hdist) {
        return rotated_pad;
    }
    let Some((ref_iyaw, ref_imag)) = obrrt_objectives::inverse::intended_yaw_for_stick(
        rotated_pad.stick_x,
        rotated_pad.stick_y,
        cur.cam_yaw,
    ) else {
        return rotated_pad;
    };
    const RAD: f32 = std::f32::consts::TAU / 65536.0;
    let to_yaw = |x: f32, z: f32| -> i16 { (x.atan2(z) / RAD).round() as i32 as i16 };

    // Reference lookahead vector: `2.0 * rp.vel`, falling back to a 30u ray along
    // `ref_iyaw` when the guide is starting from rest (`|2*rp.vel| < 4.0`).
    let vx = 2.0 * rp.vel[0];
    let vz = 2.0 * rp.vel[2];
    let (base_x, base_z, base_yaw) = if vx.hypot(vz) >= 4.0 {
        let by = to_yaw(vx, vz);
        // Do not twist intentional braking / backward stick pulls (>90° from motion).
        if ref_iyaw.wrapping_sub(by).unsigned_abs() > 0x4000 {
            return rotated_pad;
        }
        (vx, vz, by)
    } else {
        let r = ref_iyaw as f32 * RAD;
        (30.0 * r.sin(), 30.0 * r.cos(), ref_iyaw)
    };
    let tx = base_x + ex;
    let tz = base_z + ez;
    if tx.hypot(tz) <= 1e-3 {
        return rotated_pad;
    }
    let corr = to_yaw(tx, tz)
        .wrapping_sub(base_yaw)
        .clamp(-GUIDE_TRANSPLANT_POS_CORR_MAX_YAW, GUIDE_TRANSPLANT_POS_CORR_MAX_YAW);
    if corr == 0 {
        return rotated_pad;
    }
    let target_yaw = ref_iyaw.wrapping_add(corr);
    let (rx, ry) = if ref_imag >= 31.5 {
        let (x, y, _) = obrrt_objectives::inverse::exact_stick_for_yaw(target_yaw, cur.cam_yaw, 31.5);
        (x, y)
    } else {
        obrrt_objectives::inverse::stick_for_yaw_and_mag(target_yaw, cur.cam_yaw, ref_imag)
    };
    GamePad::new(rotated_pad.button, rx, ry)
}

/// True when the guide is currently grounded (`!rp.airborne && !rp.swimming`) and
/// launches into a sustained (`>= 4` frames) airborne arc within the next `1..=3`
/// frames. Applying a 2-frame lookahead lateral yaw twist (`±8.4°`) on these
/// pre-launch frames locks a massive angular error into `faceAngle[1]` for the
/// entire jump/dive/long-jump.
fn guide_near_airborne_launch(route: &Route, j: usize) -> bool {
    let Some(rp) = route.pts.get(j) else { return false };
    if rp.airborne || rp.swimming {
        return false;
    }
    let Some(air_start) = (1..=3)
        .map(|dk| j + dk)
        .find(|&idx| route.pts.get(idx).is_some_and(|p| p.airborne))
    else {
        return false;
    };
    let air_len = (air_start..route.pts.len().min(air_start + 4))
        .take_while(|&idx| route.pts[idx].airborne)
        .count();
    air_len >= 4
}

/// Direct camera-yaw-rotated guide input-row transplant step: takes the verbatim
/// human guide input `route.inputs[j + 1]`, rotates its stick strictly by
/// `route.pts[j].cam_yaw - cur.cam_yaw` (via `rotate_pad_for_cam_yaw`), applies
/// bounded closed-loop position-error feedback when `cur.cam_yaw != rp.cam_yaw`
/// (suppressed on the 3 grounded frames before a sustained airborne launch),
/// and synchronizes `R_TRIG` Lakitu/Mario camera selection parity.
pub(crate) fn guide_transplant_step_pad(
    cur: &St,
    route: &Route,
    j: usize,
    prev_r_trig: bool,
    cfg: &Config,
) -> GamePad {
    let rp = &route.pts[j];
    let ref_pad = route.inputs.get(j + 1).copied().unwrap_or_default();
    let rot = if cur.controllable() && !cur.modal() && !matched_backward_walk(cur, rp) {
        let r = turned_for_state(ref_pad, rp.cam_yaw, cur);
        let r = if cur.action == ACT_WALKING
            && cur.forward_vel < -16.0
            && !rp.airborne
            && dist(cur.pos, rp.pos) <= 15.0
        {
            obrrt_objectives::inverse::backward_walk_lateral_pad(cur, rp.pos, r)
        } else if !guide_near_airborne_launch(route, j) {
            guide_transplant_pos_feedback_pad(cur, rp, r)
        } else {
            r
        };
        clamp_guide_walking_turn_pad(r, cur, route, j)
    } else {
        ref_pad
    };
    let pad = cfg.buttons.apply(rot);
    sync_guide_camera_button(
        pad,
        cur,
        rp.cam_selection,
        route.guide_mode,
        prev_r_trig,
        upcoming_u_cbuttons(route, j),
        cfg,
    )
}

/// Along-track phase re-sync for cross-camera / drifted guide transplants:
/// when a minor 1–3f quarter-step graze makes Mario trail `route.pts[j]` by
/// `30..=150u` during grounded motion (excluding `ACT_DIVE_SLIDE`, airborne, and
/// swimming states, and never replaying a rising `A`/`B` action-button trigger!),
/// pick the best `k in 1..=3` (without regressing below `min_j`, same zone,
/// grounded non-dive-slide, and `cur.coins >= route.pts[j - k].coins`) where
/// `dist(cur.pos, route.pts[j - k].pos) < ratio * dist(cur.pos, route.pts[j].pos)`
/// (`ratio = 0.60` in steady-state `ACT_WALKING`, stricter `0.40` during timed
/// landing animations so minor sub-frame grazes don't desync `actionTimer`)
/// so subsequent curve inputs play at Mario's actual curve position.
pub(crate) fn guide_transplant_phase_resync_j(
    cur: &St,
    route: &Route,
    j: usize,
    min_j: usize,
) -> Option<usize> {
    const ACT_DIVE_SLIDE: u32 = 0x0088_0456;
    const ACT_TRIG_BTNS: u16 = obrrt_core::buttons::A_BUTTON | obrrt_core::buttons::B_BUTTON;
    if j <= min_j || !cur.controllable() || cur.modal() {
        return None;
    }
    let cur_air = (cur.action & obrrt_core::layout::ACT_FLAG_AIR) != 0;
    let cur_swim = (cur.action & 0x0000_2000) != 0;
    if cur_air || cur_swim || cur.action == ACT_DIVE_SLIDE {
        return None;
    }
    let rp = route.pts.get(j)?;
    if !rp.controllable || rp.airborne || rp.swimming || rp.action == ACT_DIVE_SLIDE {
        return None;
    }
    let cz = crate::search::zone(cur);
    if rp.phase.0 != cz {
        return None;
    }
    let cur_d = dist(cur.pos, rp.pos);
    let rv_mag = rp.vel[0].hypot(rp.vel[2]);
    if !(25.0..=150.0).contains(&cur_d) {
        return None;
    }
    // Require Mario to genuinely trail `rp.pos` along the route velocity vector
    // (avoiding false resyncs on pure lateral curve offsets).
    if rv_mag >= 4.0 {
        let dot = (rp.pos[0] - cur.pos[0]) * rp.vel[0] + (rp.pos[2] - cur.pos[2]) * rp.vel[2];
        if dot < 0.5 * cur_d * rv_mag {
            return None;
        }
    }
    let ratio_lim = if cur.action == ACT_WALKING && rp.action == ACT_WALKING {
        0.60
    } else {
        0.40
    };
    let max_k = 3.min(j - min_j);
    let mut best: Option<(usize, f32)> = None;
    for k in 1..=max_k {
        let cand_j = j - k;
        let cp = &route.pts[cand_j];
        if !cp.controllable || cp.phase.0 != cz || cp.airborne || cp.swimming || cp.action == ACT_DIVE_SLIDE {
            continue;
        }
        if (cur.coins as i16) < cp.coins {
            continue;
        }
        // Never step backward over a rising A/B action-button press (would replay jump/dive).
        let has_rising_trigger = (cand_j..j).any(|idx| {
            let prev_b = route.inputs.get(idx).map_or(0, |p| p.button);
            let next_b = route.inputs.get(idx + 1).map_or(0, |p| p.button);
            ((next_b & !prev_b) & ACT_TRIG_BTNS) != 0
        });
        if has_rising_trigger {
            continue;
        }
        let cd = dist(cur.pos, cp.pos);
        if cd < ratio_lim * cur_d && best.is_none_or(|(_, bd)| cd < bd) {
            best = Some((cand_j, cd));
        }
    }
    best.map(|(cj, _)| cj)
}

/// Unlimited freewheeling horizon for direct camera-yaw-rotated guide input-row
/// transplants (stops cleanly at `last` / `guide_to`, `trial_goal`, or divergence).
pub(crate) const GUIDE_TRANSPLANT_MAX_FRAMES: usize = usize::MAX;

/// Small local micro-jitter repair variants applied to a short pre-divergence window
/// (8..20 frames) when a verbatim cross-ROM guide transplant drifts slightly (e.g.
/// `0.46u` drift causing `ACT_WALKING -> ACT_FREEFALL` off a narrow platform).
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub(crate) enum GuideMicroRepair {
    /// Perturb stick `(dx, dy)` across the pre-divergence window (clamped to `[-127, 127]`).
    StickJitter { dx: i8, dy: i8 },
    /// Shift button presses 1 frame earlier (`-1`) or later (`+1`) across the window.
    ButtonShift { delta: i8 },
}

/// Bounded set of 10 lightweight micro-jitter repair probes (`±2` / `±6` stick nudges
/// + `±1f` button timing shifts).
pub(crate) const GUIDE_MICRO_REPAIRS: [GuideMicroRepair; 10] = [
    GuideMicroRepair::StickJitter { dx: 2, dy: 0 },
    GuideMicroRepair::StickJitter { dx: -2, dy: 0 },
    GuideMicroRepair::StickJitter { dx: 0, dy: 2 },
    GuideMicroRepair::StickJitter { dx: 0, dy: -2 },
    GuideMicroRepair::StickJitter { dx: 6, dy: 0 },
    GuideMicroRepair::StickJitter { dx: -6, dy: 0 },
    GuideMicroRepair::StickJitter { dx: 0, dy: 6 },
    GuideMicroRepair::StickJitter { dx: 0, dy: -6 },
    GuideMicroRepair::ButtonShift { delta: -1 },
    GuideMicroRepair::ButtonShift { delta: 1 },
];

/// Apply a local micro-jitter repair variant to a pre-divergence pad window.
pub(crate) fn apply_guide_micro_repair(pads: &[GamePad], repair: GuideMicroRepair) -> Vec<GamePad> {
    let n = pads.len();
    match repair {
        GuideMicroRepair::StickJitter { dx, dy } => pads
            .iter()
            .map(|&p| {
                let sx = (p.stick_x as i16 + dx as i16).clamp(-127, 127) as i8;
                let sy = (p.stick_y as i16 + dy as i16).clamp(-127, 127) as i8;
                GamePad::new(p.button, sx, sy)
            })
            .collect(),
        GuideMicroRepair::ButtonShift { delta } => {
            if n == 0 {
                return Vec::new();
            }
            (0..n)
                .map(|i| {
                    let src_idx = if delta < 0 {
                        (i + (-delta) as usize).min(n - 1)
                    } else {
                        i.saturating_sub(delta as usize)
                    };
                    GamePad::new(pads[src_idx].button, pads[i].stick_x, pads[i].stick_y)
                })
                .collect()
        }
    }
}

/// Returns `true` when a verbatim guide transplant has followed cleanly for at least
/// `10` frames and then suddenly diverges via:
/// - a ground/air action mismatch (e.g. `ACT_WALKING -> ACT_FREEFALL` from `<1u` ledge drift),
/// - a step-edge / move-class action mismatch (`cur.action != rp.action` at `dp < 20.0`,
///   ignoring benign walking/decelerating/turning-finish swaps), or
/// - a sudden >45u position slip.
pub(crate) fn guide_transplant_diverged(cur: &St, rp: &RoutePt, clean_streak: usize) -> bool {
    if clean_streak < 10 || !cur.controllable() || cur.modal() || !rp.controllable {
        return false;
    }
    let z = (cur.level as u32) * 256 + cur.area as u32;
    if z != rp.phase.0 {
        return false;
    }
    let cur_air = (cur.action & obrrt_core::layout::ACT_FLAG_AIR) != 0;
    if cur_air != rp.airborne {
        return true;
    }
    let dx = cur.pos[0] - rp.pos[0];
    let dy = cur.pos[1] - rp.pos[1];
    let dz = cur.pos[2] - rp.pos[2];
    let d2 = dx * dx + dy * dy + dz * dz;
    if d2 > 45.0 * 45.0 {
        return true;
    }
    let is_walk_family = |a: u32| matches!(a, 0x0400_0440 | 0x0400_044A | 0x0000_0444);
    rp.action != 0
        && cur.action != rp.action
        && d2 < 20.0 * 20.0
        && !(is_walk_family(cur.action) && is_walk_family(rp.action))
}

/// Roll out up to `max_frames` verbatim camera-yaw-rotated guide input rows
/// from the state currently loaded in `w.ga.tmp` (standing for guide index
/// `start_j`), with US/JP dialog/load auto-sync and `R_TRIG` camera parity.
#[allow(clippy::too_many_arguments)]
fn transplant_guide_slice(
    w: &mut Worker,
    tree: &Tree,
    route: &Route,
    cfg: &Config,
    start_frame: u32,
    start_j: usize,
    max_frames: usize,
    start_coin_sig: u16,
    start_area_mask: u8,
) -> Result<(Vec<GamePad>, u64)> {
    let last = route.pts.len().saturating_sub(1).min(route.inputs.len().saturating_sub(1));
    let min_j = start_j.min(last);
    let mut j = min_j;
    let mut resync_cd = 0u32;
    let mut frame = start_frame;
    let mut pads = Vec::with_capacity(max_frames.min(last.saturating_sub(j)).min(4096));
    let mut extra_frames = 0u64;
    let mut cur_st = read_phase_state(&w.ga.tmp, frame, tree.objects, obrrt_core::version::current());
    let mut prev_level = cur_st.level;
    let mut coin_sig = start_coin_sig;
    let mut area_mask = start_area_mask;
    let (nsig, namask) = objective_scattershot::objectives::coin_clusters::merge_coin_sig(
        prev_level, coin_sig, area_mask, &cur_st,
    );
    coin_sig = nsig;
    area_mask = namask;
    let start_st = cur_st.clone();
    let start_sig_init = coin_sig;
    let start_alive = cur_st.level != 1 && cur_st.alive() && !crate::search::is_death_action(cur_st.action);
    let death_guard = crate::search::DeathGuard::new(&cur_st);
    let mut prev_r_trig = false;
    let mut sync_hold = 0u32;
    let mut zone_streak = 0u32;
    let mut off_streak = 0u32;
    let corr_lim = cfg.speed.corridor.unwrap_or(500.0).clamp(450.0, 900.0);

    // v98: `max_frames` is `GUIDE_TRANSPLANT_MAX_FRAMES = usize::MAX` on async
    // workers, so also honour the coordinator's post-deadline stop flag.
    while j < last && pads.len() < max_frames && !obrrt_search::cancel::requested() {
        let cur_ctrl = cur_st.controllable() && !cur_st.modal();
        if cur_ctrl && !route.pts[j].controllable {
            let cz = crate::search::zone(&cur_st);
            let scan_hi = (j + 45).min(last);
            if let Some(k) = (j + 1..=scan_hi).find(|&k| route.pts[k].controllable && route.pts[k].phase.0 == cz) {
                j = k;
                sync_hold = 0;
            }
        } else if !cur_ctrl && route.pts[j].controllable && sync_hold < 30 {
            let pad = cfg.buttons.apply(if cur_st.in_dialog() || cur_st.menu_mode >= 0 || cur_st.act_select {
                if (frame & 1) == 0 {
                    GamePad::new(obrrt_core::buttons::A_BUTTON, 0, 0)
                } else {
                    GamePad::new(0, 0, 0)
                }
            } else {
                GamePad::new(0, 0, 0)
            });
            w.ga.tmp.step_game(pad)?;
            pads.push(pad);
            extra_frames += 1;
            frame += 1;
            sync_hold += 1;
            cur_st = read_state(&w.ga.tmp, frame, false);
            if cfg.trial_goal.is_some_and(|tg| tg.met_state(&cur_st, tree.busy(&cur_st))) {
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
        } else if let Some(new_j) = guide_transplant_phase_resync_j(&cur_st, route, j, min_j) {
            j = new_j;
            resync_cd = 6;
        }
        let pad = guide_transplant_step_pad(&cur_st, route, j, prev_r_trig, cfg);
        prev_r_trig = (pad.button & obrrt_core::buttons::R_TRIG) != 0;
        w.ga.tmp.step_game(pad)?;
        pads.push(pad);
        extra_frames += 1;
        frame += 1;
        j += 1;
        cur_st = read_state(&w.ga.tmp, frame, false);
        let (nsig, namask) = objective_scattershot::objectives::coin_clusters::merge_coin_sig(
            prev_level, coin_sig, area_mask, &cur_st,
        );
        coin_sig = nsig;
        area_mask = namask;
        prev_level = cur_st.level;

        let died = start_alive && death_guard.failed(&cur_st);
        let coin_bad = cur_st.controllable()
            && !cur_st.act_select
            && tree.tracks_coins(&cur_st)
            && crate::search::should_enforce_coin_feasibility(cfg.trial_goal, &start_st, start_sig_init, &cur_st)
            && !objective_scattershot::objectives::coin_clusters::is_coin_feasible(&cur_st, coin_sig);
        if died || coin_bad {
            pads.pop();
            break;
        }
        if cfg.trial_goal.is_some_and(|tg| tg.met_state(&cur_st, tree.busy(&cur_st))) {
            break;
        }
        if cur_st.controllable() {
            let rp = &route.pts[j];
            if rp.phase.0 != crate::search::zone(&cur_st) {
                zone_streak += 1;
                if zone_streak >= 45 {
                    break;
                }
            } else {
                zone_streak = 0;
                if dist(cur_st.pos, rp.pos) > corr_lim {
                    off_streak += 1;
                    if off_streak >= 45 {
                        break;
                    }
                } else {
                    off_streak = 0;
                }
            }
        }
    }
    Ok((pads, extra_frames))
}

/// Zero-GA analytical inverse rejoin from `good_save` (at `good_frame`, standing for
/// route index `good_j`) across a divergence at `div_j`.
///
/// Picks up to 5 high-value upcoming keyframes in `(div_j + 8)..=(div_j + 120).min(last)`
/// (same zone: optional `preferred_gate`, next landing, next coin/red-coin gain, and
/// `[div_j + 16, div_j + 36, div_j + 72]`), generates analytical inverse plans with live
/// WASM collision (`inverse_rejoin_plans` + `dive_policies_for_point`, capped at 6 total
/// candidates per gate), and rolls them out step-by-step checking time-sliding match.
///
/// Returns `Some((bridge_pads, matched_route_idx, sim_frames))` for the first clean
/// winning rejoin (with `game` left at the exact post-bridge state), and always adds all
/// simulated frames spent (win or miss) to `sim_frames_acc`.
#[allow(clippy::too_many_arguments)]
pub(crate) fn try_analytical_rejoin(
    game: &mut sm64_binds::SM64Game,
    tree: &Tree,
    route: &Route,
    cfg: &Config,
    good_save: &SaveState,
    good_frame: u32,
    good_j: usize,
    div_j: usize,
    last: usize,
    good_dist: f32,
    start_coin_sig: u16,
    start_area_mask: u8,
    enforce_stage_barriers: bool,
    preferred_gate: Option<usize>,
    sim_frames_acc: &mut u64,
) -> Option<(Vec<GamePad>, usize, u64)> {
    let last = last.min(route.pts.len().saturating_sub(1));
    if good_j >= last {
        return None;
    }
    if game.load_state(good_save).is_err() {
        return None;
    }
    let version = obrrt_core::version::current();
    let from_st = read_phase_state(game, good_frame, tree.objects, version);
    if from_st.modal() || !from_st.alive() || crate::search::is_death_action(from_st.action) {
        return None;
    }
    let from_zone = crate::search::zone(&from_st);
    let from_alive =
        from_st.level != 1 && from_st.alive() && !crate::search::is_death_action(from_st.action);
    let death_guard = crate::search::DeathGuard::new(&from_st);
    let stars0 = from_st.stars;
    let from_rc = from_st.red_coins.clamp(0, 8) as u8;
    let req_100c = enforce_stage_barriers
        && tree.require_100c_first(&from_st)
        && (1..=15).contains(&from_st.course)
        && !from_st.has_star(from_st.course, 6);
    let base_coin_sig =
        start_coin_sig | objective_scattershot::objectives::coin_clusters::area_supply_sig(&from_st);

    let lo = (div_j + 8).min(last);
    let hi = (div_j + 600).min(last);
    let mut gates: Vec<usize> = Vec::with_capacity(6);
    let mut push_gate = |g: usize| {
        if gates.len() >= 6 || g > last || g <= good_j + 4 || gates.contains(&g) {
            return;
        }
        let rp = &route.pts[g];
        if rp.phase.0 != from_zone || !rp.controllable {
            return;
        }
        if !route.guide_mode && good_frame + 2 >= rp.frame {
            return;
        }
        gates.push(g);
    };

    if let Some(pg) = preferred_gate {
        push_gate(pg);
    }
    // 1. Closest spatial waypoint in `lo..=hi` (captures up to 600f skips/loops!).
    let mut best_spatial: Option<(usize, f32)> = None;
    for k in lo..=hi {
        let rp = &route.pts[k];
        if rp.phase.0 != from_zone {
            break;
        }
        if !rp.controllable || k <= good_j + 4 {
            continue;
        }
        if !route.guide_mode && good_frame + 2 >= rp.frame {
            continue;
        }
        let d = dist(from_st.pos, rp.pos);
        if best_spatial.is_none_or(|(_, bd)| d < bd) {
            best_spatial = Some((k, d));
        }
    }
    if let Some((k, _)) = best_spatial {
        push_gate(k);
    }
    // 2. Next landing (`airborne -> !airborne`) in same zone.
    for k in lo..=hi {
        if route.pts[k].phase.0 != from_zone {
            break;
        }
        if k > 0 && route.pts[k - 1].airborne && !route.pts[k].airborne {
            push_gate(k);
            break;
        }
    }
    // 3. Next coin or red-coin pickup in same zone.
    for k in lo..=hi {
        if route.pts[k].phase.0 != from_zone {
            break;
        }
        if k > 0
            && (route.pts[k].red_coins > route.pts[k - 1].red_coins
                || route.pts[k].coins > route.pts[k - 1].coins)
        {
            push_gate(k);
            break;
        }
    }
    // 4. Sparse cadence offsets covering `[16 .. 600]`.
    for off in [16usize, 48, 120, 300, 600] {
        push_gate((div_j + off).min(hi));
    }
    if gates.is_empty() {
        return None;
    }

    // Generate analytical plans + dive policies once while `good_save` is loaded on `game`.
    let gate_cands: Vec<(usize, Vec<Vec<GamePad>>, Vec<(usize, obrrt_core::PadPolicy)>)> =
        game.with_memory(|mem| {
            gates
                .iter()
                .map(|&g| {
                    let target = route.pts[g].pos;
                    let mut policies =
                        obrrt_objectives::inverse::dive_policies_for_point(&from_st, target, 96.0);
                    policies.truncate(2);
                    let max_plans = 6usize.saturating_sub(policies.len());
                    let mut plans =
                        obrrt_objectives::inverse::inverse_rejoin_plans(&from_st, target, Some(mem));
                    plans.truncate(max_plans);
                    (g, plans, policies)
                })
                .collect()
        });

    let check_match = |cur_st: &St, cur_frame: u32, cur_sig: u16, gate: usize| -> Option<usize> {
        if !cur_st.controllable() || cur_st.modal() {
            return None;
        }
        let cur_zone = crate::search::zone(cur_st);
        let k_lo = gate.saturating_sub(12).max(good_j + 1);
        let k_hi = (gate + 28).min(last);
        let cur_rc = cur_st.red_coins.clamp(0, 8) as u8;
        let mut best: Option<(usize, i64)> = None;
        for k in k_lo..=k_hi {
            let rp = &route.pts[k];
            if rp.phase.0 != cur_zone {
                continue;
            }
            if !route.guide_mode && cur_frame >= rp.frame {
                continue;
            }
            if dist(cur_st.pos, rp.pos) > good_dist {
                continue;
            }
            if route.guide_mode {
                let act_ok = rp.phase.3 == 0 || cur_st.act == 0 || cur_st.act == rp.phase.3;
                let gained_bits = rp.course_star_bits & !route.pts[good_j].course_star_bits;
                let bits_ok =
                    (zone_course_star_bits(cur_zone, &cur_st.collected()) & gained_bits) == gained_bits;
                let need_rc = rp.red_coins.saturating_sub(route.pts[good_j].red_coins);
                let rc_ok = cur_rc >= from_rc.saturating_add(need_rc).min(rp.red_coins);
                let need_coins = (rp.coins - route.pts[good_j].coins).max(0);
                let coins_ok = rp.coins <= 0
                    || need_coins == 0
                    || cur_st.coins >= 100
                    || has_100c_star(cur_st)
                    || cur_st.coins >= (from_st.coins + need_coins).min(rp.coins);
                if !(act_ok && bits_ok && rc_ok && coins_ok) {
                    continue;
                }
            } else {
                if phase(cur_st) != rp.phase || cur_rc < rp.red_coins {
                    continue;
                }
                if rp.coins > 0 && cur_st.coins < 100 && !has_100c_star(cur_st) {
                    let overlap = overlap_loss(cur_sig, rp.supply_sig, &rp.suffix_cluster_coins);
                    if cur_st.coins < rp.coins + overlap {
                        continue;
                    }
                    if tree.tracks_coins(cur_st)
                        && crate::search::should_enforce_coin_feasibility(cfg.trial_goal, &from_st, base_coin_sig, cur_st)
                        && !objective_scattershot::objectives::coin_clusters::is_coin_feasible(
                            cur_st, cur_sig,
                        )
                    {
                        continue;
                    }
                }
            }
            let lead = rp.frame as i64 - cur_frame as i64;
            if best.is_none_or(|(bk, bl)| lead > bl || (lead == bl && k > bk)) {
                best = Some((k, lead));
            }
        }
        best.map(|(k, _)| k)
    };

    let check_abort = |cur_st: &St, cur_sig: u16| -> bool {
        if from_alive && death_guard.route_failed(cur_st) {
            return true;
        }
        if req_100c && cur_st.stars > stars0 && !cur_st.has_star(from_st.course, 6) {
            return true;
        }
        if enforce_stage_barriers
            && cur_st.controllable()
            && !cur_st.act_select
            && tree.tracks_coins(cur_st)
            && crate::search::should_enforce_coin_feasibility(cfg.trial_goal, &from_st, base_coin_sig, cur_st)
            && !objective_scattershot::objectives::coin_clusters::is_coin_feasible(cur_st, cur_sig)
        {
            return true;
        }
        false
    };

    let mut spent = 0u64;
    for (gate, plans, policies) in gate_cands {
        // 1. Static analytical plans (jumps, long jumps, air drifts, wallkicks, flights, cannons, BLJs, pure-pursuit).
        for plan in plans {
            if obrrt_search::cancel::requested() {
                return None;
            }
            if game.load_state(good_save).is_err() {
                continue;
            }
            let mut played = Vec::with_capacity(plan.len());
            let mut cur_frame = good_frame;
            let mut prev_level = from_st.level;
            let mut coin_sig = base_coin_sig;
            let mut area_mask = start_area_mask;
            for raw in plan {
                let pad = cfg.buttons.apply(raw);
                if game.step_game(pad).is_err() {
                    break;
                }
                spent += 1;
                *sim_frames_acc += 1;
                cur_frame += 1;
                played.push(pad);
                let cur_st = read_phase_state(game, cur_frame, tree.objects, version);
                let (nsig, namask) = objective_scattershot::objectives::coin_clusters::merge_coin_sig(
                    prev_level,
                    coin_sig,
                    area_mask,
                    &cur_st,
                );
                coin_sig = nsig;
                area_mask = namask;
                prev_level = cur_st.level;
                if check_abort(&cur_st, coin_sig) {
                    break;
                }
                if let Some(matched_k) = check_match(&cur_st, cur_frame, coin_sig, gate) {
                    return Some((played, matched_k, spent));
                }
            }
        }

        // 2. Closed-loop dive / wallkick-dive policies materialized live on `game`.
        for (limit, policy) in policies {
            if obrrt_search::cancel::requested() {
                return None;
            }
            let max_steps = limit.min(96);
            if max_steps == 0 || game.load_state(good_save).is_err() {
                continue;
            }
            let mut traj = Vec::with_capacity(max_steps + 1);
            traj.push(from_st.clone());
            let mut played = Vec::with_capacity(max_steps);
            let mut cur_frame = good_frame;
            let mut prev_level = from_st.level;
            let mut coin_sig = base_coin_sig;
            let mut area_mask = start_area_mask;
            for _ in 0..max_steps {
                let raw = policy.pad(&traj, &played);
                let pad = cfg.buttons.apply(raw);
                if game.step_game(pad).is_err() {
                    break;
                }
                spent += 1;
                *sim_frames_acc += 1;
                cur_frame += 1;
                played.push(pad);
                let cur_st = read_phase_state(game, cur_frame, tree.objects, version);
                let (nsig, namask) = objective_scattershot::objectives::coin_clusters::merge_coin_sig(
                    prev_level,
                    coin_sig,
                    area_mask,
                    &cur_st,
                );
                coin_sig = nsig;
                area_mask = namask;
                prev_level = cur_st.level;
                if check_abort(&cur_st, coin_sig) {
                    break;
                }
                if let Some(matched_k) = check_match(&cur_st, cur_frame, coin_sig, gate) {
                    return Some((played, matched_k, spent));
                }
                traj.push(cur_st);
            }
        }
    }
    None
}

/// One beat-the-record GA expansion of cell `src` (`--ga-target route`):
/// 1. anchor the cell on the route ([`Route::anchor`]);
/// 2. draw Δ ∈ [30, 300] and take the route state Δ after the anchor (the
///    last one if that is past the end); the record is the fewer of its
///    route frame and its key's cell's frames; up to 4 draws for one the
///    cell can still beat (cell frames < record);
/// 3. run v2's GA (`attempt_full`, budget 16 / 5 / Δ + 60 at scale 1, so 5
///    generations; seeded with the route's inputs anchor → target unless
///    off) towards [`ReachRoute`];
/// 4. replay the winner's inputs from the cell and merge every state
///    (first-or-faster), as a `winner` harvest.
///
/// A cell with no anchor, at the route's end, already behind every record
/// drawn, or in a modal state (where ReachRoute can't start) gets a pellet
/// instead (a GA `fallback`).
/// Closed-loop inverse-tracked carry + up to 8 zero-GA analytical inverse rejoins
/// + up to 2 `ReachRoute` GA divergence-repair bridges from the end of `head`
/// (currently loaded in `w.ga.tmp` at frame `start_frame`, standing for route index
/// `start_j`), continuing up to `carry_end`.
/// Returns `(full_pads, extra_emulated_frames)`.
#[allow(clippy::too_many_arguments)]
fn carry_and_repair(
    w: &mut Worker,
    tree: &Tree,
    route: &Route,
    cfg: &Config,
    head: Vec<GamePad>,
    start_frame: u32,
    start_j: usize,
    carry_end: usize,
    start_coin_sig: u16,
    start_area_mask: u8,
    rng: &mut SmallRng,
    inv: &mut InverseCounters,
) -> Result<(Vec<GamePad>, u64)> {
    let mut pads = head;
    let mut j = start_j;
    let mut frame = start_frame;
    let mut extra_frames = 0u64;
    let mut analytical_rejoins = 0usize;
    let mut repairs = 0usize;
    let last = carry_end
        .min(route.inputs.len().saturating_sub(1));
    let mut dom = DominanceTracker::default();
    let mut coin_sig = start_coin_sig;
    let mut area_mask = start_area_mask;
    let mut prev_level = read_state(&w.ga.tmp, frame, false).level;

    'outer: loop {
        let mut cur_st = read_state(&w.ga.tmp, frame, false);
        let (nsig, namask) = objective_scattershot::objectives::coin_clusters::merge_coin_sig(
            prev_level, coin_sig, area_mask, &cur_st,
        );
        coin_sig = nsig;
        area_mask = namask;
        prev_level = cur_st.level;
        let death_guard = crate::search::DeathGuard::new(&cur_st);
        let mut off = 0u32;
        let mut zone_off = 0u32;
        let mut good_j = j;
        let mut good_len = pads.len();
        let mut good_frame = frame;
        let mut good_coin_sig = coin_sig;
        let mut good_area_mask = area_mask;
        let mut good_prev_level = prev_level;
        let mut good_save = w.ga.tmp.save_state();

        let mut early_pivot: Option<usize> = None;
        let mut diverged = false;
        let mut sync_hold = 0u32;
        let mut prev_r_trig = false;
        let off_dist = if route.guide_mode { 260.0 } else { 180.0 };
        let off_max = if route.guide_mode { 14 } else { 8 };
        let good_dist = if route.guide_mode { 140.0 } else { 96.0 };
        while j < last {
            // v98: cooperative post-deadline stop: keep the carried prefix.
            if obrrt_search::cancel::requested() {
                break 'outer;
            }
            let cur_ctrl = cur_st.controllable() && !cur_st.modal();
            if route.guide_mode {
                let rp_cur = &route.pts[j];
                // Cross-ROM dialog/load auto-sync:
                // 1) If JP regained control while the US guide is still in dialog/load, skip
                //    forward up to 45 frames to the human guide's first controllable frame in this zone!
                if cur_ctrl && !rp_cur.controllable {
                    let cz = crate::search::zone(&cur_st);
                    let scan_hi = (j + 45).min(last);
                    if let Some(k) = (j + 1..=scan_hi).find(|&k| {
                        route.pts[k].controllable && route.pts[k].phase.0 == cz
                    }) {
                        j = k;
                        sync_hold = 0;
                    }
                } else if !cur_ctrl && rp_cur.controllable && sync_hold < 30 {
                    // 2) If JP is still in dialog/load for 1-2 extra frames after US became controllable,
                    //    hold `j` while mashing A/B on dialog or neutral on fade-in!
                    let pad = cfg.buttons.apply(if cur_st.in_dialog() || cur_st.menu_mode >= 0 || cur_st.act_select {
                        if (frame & 1) == 0 {
                            GamePad::new(obrrt_core::buttons::A_BUTTON, 0, 0)
                        } else {
                            GamePad::new(0, 0, 0)
                        }
                    } else {
                        GamePad::new(0, 0, 0)
                    });
                    w.ga.tmp.step_game(pad)?;
                    pads.push(pad);
                    extra_frames += 1;
                    frame += 1;
                    sync_hold += 1;
                    cur_st = read_state(&w.ga.tmp, frame, false);
                    let (nsig, namask) = objective_scattershot::objectives::coin_clusters::merge_coin_sig(
                        prev_level, coin_sig, area_mask, &cur_st,
                    );
                    coin_sig = nsig;
                    area_mask = namask;
                    prev_level = cur_st.level;
                    if cfg.trial_goal.is_some_and(|tg| tg.met_state(&cur_st, tree.busy(&cur_st))) {
                        break 'outer;
                    }
                    continue;
                } else {
                    sync_hold = 0;
                }
            }
            if j >= last {
                break;
            }
            // Tier A: Closed-loop inverse tracking (bit-identical <=12u, active inverse steering when drifted)
            // + cross-ROM R_TRIG camera selection parity when in guide_mode.
            let raw_pad = inverse_step_pad(&cur_st, route, j, last, cfg);
            let pad = sync_guide_camera_button(
                raw_pad,
                &cur_st,
                route.pts[j].cam_selection,
                route.guide_mode,
                prev_r_trig,
                upcoming_u_cbuttons(route, j),
                cfg,
            );
            prev_r_trig = (pad.button & obrrt_core::buttons::R_TRIG) != 0;
            w.ga.tmp.step_game(pad)?;
            pads.push(pad);
            extra_frames += 1;
            frame += 1;
            j += 1;
            cur_st = read_state(&w.ga.tmp, frame, false);
            let (nsig, namask) = objective_scattershot::objectives::coin_clusters::merge_coin_sig(
                prev_level, coin_sig, area_mask, &cur_st,
            );
            coin_sig = nsig;
            area_mask = namask;
            prev_level = cur_st.level;
            let rp = &route.pts[j];
            if !route.guide_mode
                && dom.step(cur_st.controllable() && !cur_st.modal(), false, frame < rp.frame)
            {
                inv.dom_cutoffs += 1;
                break 'outer;
            }
            // Early-100c pivot: if Mario already hit 100 coins or collected the 100c star
            // ahead of schedule while the reference route still collects more coins, skip
            // straight to the route's 100c completion / exit anchor!
            if rp.coins > 0
                && rp.coins < 100
                && (cur_st.coins >= 100 || has_100c_star(&cur_st))
                && cur_st.controllable()
                && !cur_st.modal()
            {
                let cur_lvl = (rp.phase.0 / 256) as u16;
                if let Some(rel) = route.pts[j + 1..=last].iter().position(|p| {
                    (p.phase.0 / 256) as u16 == cur_lvl
                        && (p.coins >= 100
                            || if route.guide_mode {
                                (p.course_star_bits & 0x40) != 0
                            } else {
                                p.phase.1 > rp.phase.1
                            })
                }) {
                    let pj = j + 1 + rel;
                    if pj > j + 24 {
                        early_pivot = Some(pj);
                        diverged = true;
                        break;
                    }
                }
            }
            let z = crate::search::zone(&cur_st);
            if death_guard.route_failed(&cur_st) {
                diverged = true;
                break;
            }
            if cfg.trial_goal.is_some_and(|tg| tg.met_state(&cur_st, tree.busy(&cur_st))) {
                break 'outer;
            }
            if z != rp.phase.0 {
                zone_off += 1;
                if zone_off > 45 {
                    diverged = true;
                    break;
                }
            } else {
                zone_off = 0;
                let d = dist(cur_st.pos, rp.pos);
                if d > off_dist {
                    off += 1;
                    if off > off_max {
                        diverged = true;
                        break;
                    }
                } else {
                    off = 0;
                    if d <= good_dist && cur_st.controllable() && !cur_st.modal() {
                        good_j = j;
                        good_len = pads.len();
                        good_frame = frame;
                        good_coin_sig = coin_sig;
                        good_area_mask = area_mask;
                        good_prev_level = prev_level;
                        good_save = w.ga.tmp.save_state();
                    }
                }
            }
        }
        if !diverged {
            break 'outer;
        }
        // Truncate back to last good on-track point!
        pads.truncate(good_len);
        // v98: no micro-waits / rejoins / GA repairs once the search has stopped.
        if obrrt_search::cancel::requested() {
            break 'outer;
        }
        // Micro-wait realignment [1, 2, 4]f at `good_save` when RNG/moving-platform cycles
        // drifted by a frame or two — zero GA cost and recovers moving cycles cleanly.
        if early_pivot.is_none() && (route.guide_mode || good_frame + 5 < route.pts[good_j].frame) {
            let probe_end = (j + 24).min(last);
            if probe_end > good_j + 4 {
                for &w_idle in &[1usize, 2, 4] {
                    if !route.guide_mode && good_frame + (w_idle as u32) >= route.pts[good_j].frame {
                        continue;
                    }
                    w.ga.tmp.load_state(&good_save)?;
                    let mut w_pads = Vec::with_capacity(w_idle + (probe_end - good_j));
                    let mut w_frame = good_frame;
                    for _ in 0..w_idle {
                        let idle = cfg.buttons.apply(GamePad::new(0, 0, 0));
                        w.ga.tmp.step_game(idle)?;
                        w_pads.push(idle);
                        w_frame += 1;
                        extra_frames += 1;
                    }
                    let mut wst = read_state(&w.ga.tmp, w_frame, false);
                    let mut w_sig = good_coin_sig;
                    let mut w_amask = good_area_mask;
                    let mut w_plvl = good_prev_level;
                    let mut ok_wait = true;
                    let mut wait_hit_goal = false;
                    for kj in good_j..probe_end {
                        let pad = inverse_step_pad(&wst, route, kj, last, cfg);
                        w.ga.tmp.step_game(pad)?;
                        w_pads.push(pad);
                        w_frame += 1;
                        extra_frames += 1;
                        wst = read_state(&w.ga.tmp, w_frame, false);
                        let (nsig, namask) = objective_scattershot::objectives::coin_clusters::merge_coin_sig(
                            w_plvl, w_sig, w_amask, &wst,
                        );
                        w_sig = nsig;
                        w_amask = namask;
                        w_plvl = wst.level;
                        if cfg.trial_goal.is_some_and(|tg| tg.met_state(&wst, tree.busy(&wst))) {
                            wait_hit_goal = true;
                            break;
                        }
                        if dist(wst.pos, route.pts[kj + 1].pos) > off_dist {
                            ok_wait = false;
                            break;
                        }
                    }
                    if ok_wait {
                        pads.extend_from_slice(&w_pads);
                        frame = w_frame;
                        j = probe_end;
                        coin_sig = w_sig;
                        area_mask = w_amask;
                        prev_level = w_plvl;
                        if wait_hit_goal {
                            break 'outer;
                        }
                        dom.reset_grace();
                        continue 'outer;
                    }
                }
            }
        }
        // Tier B: Zero-GA Analytical Inverse Rejoin (up to 8 per carry) before touching GA!
        if analytical_rejoins < 8 && (route.guide_mode || good_frame + 1 < route.pts[good_j].frame) {
            inv.tried += 1;
            if let Some((bridge, matched_k, _)) = try_analytical_rejoin(
                &mut w.ga.tmp,
                tree,
                route,
                cfg,
                &good_save,
                good_frame,
                good_j,
                j,
                last,
                good_dist,
                good_coin_sig,
                good_area_mask,
                false,
                early_pivot,
                &mut extra_frames,
            ) {
                inv.hit += 1;
                analytical_rejoins += 1;
                pads.extend_from_slice(&bridge);
                frame = good_frame + bridge.len() as u32;
                j = matched_k;
                let post_st = read_state(&w.ga.tmp, frame, false);
                let (nsig, namask) = objective_scattershot::objectives::coin_clusters::merge_coin_sig(
                    good_prev_level,
                    good_coin_sig,
                    good_area_mask,
                    &post_st,
                );
                coin_sig = nsig;
                area_mask = namask;
                prev_level = post_st.level;
                if cfg.trial_goal.is_some_and(|tg| tg.met_state(&post_st, tree.busy(&post_st))) {
                    break 'outer;
                }
                dom.reset_grace();
                continue 'outer;
            }
        }
        // Tier C: ReachRoute GA fallback (supercharged by gen0_seeds/gen0_policies), capped at 2 repairs.
        if repairs >= 2 || (!route.guide_mode && good_frame + 1 >= route.pts[good_j].frame) {
            break 'outer;
        }
        repairs += 1;
        let mut repaired = false;
        let spans: [usize; 2] = if let Some(pj) = early_pivot {
            [pj.saturating_sub(j), pj.saturating_sub(j).saturating_add(48)]
        } else {
            [80usize, 180usize]
        };
        for &span in &spans {
            let gate = (j + span).min(last);
            if gate <= good_j + 8 {
                continue;
            }
            let record = if route.guide_mode {
                good_frame + (gate - good_j) as u32 + 35
            } else {
                route.pts[gate].frame
            };
            if good_frame >= record {
                continue;
            }
            w.ga.base.load_state(&good_save)?;
            let from_st = read_state(&w.ga.base, good_frame, true);
            if from_st.modal() {
                break;
            }
            let mut obj = ReachRoute::new(tree, route, good_j, gate, record);
            obj.budget = GaBudget { population: 20, generations: 8, horizon: (gate - good_j + 30).min(300) };
            if !obj.eta(&from_st, &from_st, &mut Mem::default()).frames().is_finite() {
                continue;
            }
            // Build closed-loop inverse-tracked seed for the repair bridge.
            w.ga.tmp.load_state(&good_save)?;
            let mut rseed = Vec::with_capacity(gate - good_j);
            let mut rst = from_st.clone();
            let mut rfr = good_frame;
            for k in good_j..gate {
                let q = inverse_step_pad(&rst, route, k, last, cfg);
                w.ga.tmp.step_game(q)?;
                rfr += 1;
                rst = read_state(&w.ga.tmp, rfr, false);
                rseed.push(q);
            }
            extra_frames += rseed.len() as u64;
            let params = obrrt_search::ga::GaParams { scale: 1.0, ..cfg.ga.params };
            let att = w.ga.attempt_full(&[&obj], &from_st, None, rng, params, Some(&rseed), None)?;
            extra_frames += att.frames;
            if att.segments.first().is_some_and(|s| s.success) {
                let bridge: Vec<GamePad> = att.segments.iter().flat_map(|s| s.inputs.iter().copied()).collect();
                if !bridge.is_empty() && good_frame + (bridge.len() as u32) < record {
                    w.ga.tmp.load_state(&good_save)?;
                    let mut b_sig = good_coin_sig;
                    let mut b_amask = good_area_mask;
                    let mut b_plvl = good_prev_level;
                    let mut b_fr = good_frame;
                    let mut b_hit_goal = false;
                    let mut b_len = 0usize;
                    for &p in &bridge {
                        w.ga.tmp.step_game(p)?;
                        b_fr += 1;
                        b_len += 1;
                        let bst = read_state(&w.ga.tmp, b_fr, false);
                        let (nsig, namask) = objective_scattershot::objectives::coin_clusters::merge_coin_sig(
                            b_plvl, b_sig, b_amask, &bst,
                        );
                        b_sig = nsig;
                        b_amask = namask;
                        b_plvl = bst.level;
                        if cfg.trial_goal.is_some_and(|tg| tg.met_state(&bst, tree.busy(&bst))) {
                            b_hit_goal = true;
                            break;
                        }
                    }
                    extra_frames += b_len as u64;
                    pads.extend_from_slice(&bridge[..b_len]);
                    frame = good_frame + b_len as u32;
                    j = gate;
                    coin_sig = b_sig;
                    area_mask = b_amask;
                    prev_level = b_plvl;
                    if b_hit_goal {
                        break 'outer;
                    }
                    dom.reset_grace();
                    repaired = true;
                    break;
                }
            }
        }
        if !repaired {
            break 'outer;
        }
    }
    Ok((pads, extra_frames))
}

/// Fraction of nominal ReachRoute attempts to keep. Charge actual GA and
/// speed attempts only, excluding propagation, pellets and borrowed counts.
fn reach_route_probability(kinds: &crate::directive_bandit::KindMap) -> f64 {
    let Some(reach) = kinds.get("Speed::ReachRoute").filter(|s| s.tried >= 40 && s.frames > 0) else {
        return 1.0;
    };
    let total: f64 = kinds.values().map(|s| s.frames as f64).sum();
    let share = reach.frames as f64 / total;
    if share <= 0.35 {
        return 1.0;
    }
    let rate = reach.archive_yield();
    if rate >= 0.08 / 1000.0 {
        let mut peers: Vec<_> = kinds.iter()
            .filter(|(k, s)| !k.starts_with("Speed::") && s.tried > 0 && s.frames > 0)
            .map(|(_, s)| s.archive_yield()).collect();
        if peers.is_empty() || rate >= 0.5 * crate::ga::median(&mut peers) {
            return 1.0;
        }
    }
    // Ramp from full priority at 35% to one recovery probe in five at 45%.
    (1.0 - 8.0 * (share - 0.35)).max(0.20)
}

pub(crate) fn keep_reach_route(kinds: &crate::directive_bandit::KindMap, rng: &mut SmallRng) -> bool {
    let p = reach_route_probability(kinds);
    p == 1.0 || rng.random_bool(p)
}

#[allow(clippy::too_many_arguments)]
pub(crate) fn expand_route(
    w: &mut Worker, archive: &Archive, tree: &Tree, cfg: &Config, route: &Route,
    src: usize, mut rng: SmallRng, kinds: &crate::directive_bandit::KindMap,
    directive: impl FnOnce(&mut Worker, SmallRng) -> Result<GaOut>,
) -> Result<GaOut> {
    let cell = &archive.cells[src];
    let p = cell.p();
    let start_node = &archive.nodes[cell.node as usize];
    let (start_coin_sig, start_area_mask) = (start_node.coin_sig, start_node.area_mask);
    let mut inv = InverseCounters::default();
    let last = route.pts.len() - 1;
    let carry_end = if !route.guide_mode && cfg.speed.to_frame > 0 {
        (cfg.speed.to_frame as usize + 1200).min(last)
    } else {
        last
    };
    let mut pick = None;
    let mut long_shortcut = false;
    if route.guide_mode {
        if let Some((a, a_dist)) = route.guide_anchor(archive, cell).filter(|&(a, _)| a < last) {
            // 25% zero-GA cross-game human segment graft when within corridor of the guide path:
            // alternates between direct camera-yaw-rotated guide input-row transplant (preserving
            // exact human stick/button cadence) and closed-loop carry_and_repair!
            let graft_lim = cfg.speed.corridor.unwrap_or(240.0).clamp(240.0, 500.0);
            let cur_coins = archive.nodes[cell.node as usize].coins_at_end.max(cell.coins);
            let coin_ok = guide_graft_coin_ok(cur_coins, route.pts[a].coins, route.guide_gains_coins, archive.trial_goal);
            if coin_ok && a_dist <= graft_lim && rng.random_bool(0.25) && a + 16 < last {
                let n = [0usize, 1, 2, 4][rng.random_range(0..4)];
                archive.restore(&mut w.ga.tmp, cell.node as usize)?;
                let st0 = read_state(&w.ga.tmp, cell.frames, false);
                if st0.controllable() && !st0.modal() {
                    let direct = rng.random_bool(0.50);
                    let (full_pads, extra) = if direct {
                        transplant_guide_slice(
                            w, tree, route, cfg, cell.frames, (a + n).min(last),
                            GUIDE_TRANSPLANT_MAX_FRAMES, start_coin_sig, start_area_mask,
                        )?
                    } else {
                        carry_and_repair(
                            w, tree, route, cfg, Vec::new(), cell.frames, (a + n).min(last), carry_end,
                            start_coin_sig, start_area_mask, &mut rng, &mut inv,
                        )?
                    };
                    if !full_pads.is_empty() {
                        archive.restore(&mut w.ga.tmp, cell.node as usize)?;
                        let r = play_on(&mut w.ga.tmp, archive, tree, cfg, src, full_pads, false, true)?;
                        let frames = extra + r.inputs.len() as u64;
                        let kind = if direct { "Speed::GuideTransplant" } else { "Speed::GuideGraft" };
                        return Ok(GaOut { src, selected: src, detached: false, p, op: Operator::Ga, parts: vec![r], kind: Some(kind), met: true, eligible: 1, frames });
                    }
                }
            }
            let lens = [30usize, 48, 80, 128, 200, 300];
            let dl = lens[rng.random_range(0..lens.len())];
            let t = (a + dl).min(last);
            let human_dt = (t - a) as u32;
            let bridge_margin = if a_dist <= 220.0 {
                20u32
            } else {
                (a_dist / 25.0).min(180.0) as u32 + 45
            };
            let record = cell.frames.saturating_add(human_dt).saturating_add(bridge_margin);
            pick = Some((a, t, record));
        }
    } else if let Some(a) = route.anchor(archive, cell).filter(|&a| a < last) {
        // 10% zero-GA fast frame trim: delete 1, 2, 4, or 8 frames at `a` and camera-carry!
        if rng.random_bool(0.10) && a + 16 < last {
            let n = [1usize, 2, 4, 8][rng.random_range(0..4)];
            archive.restore(&mut w.ga.tmp, cell.node as usize)?;
            let st0 = read_state(&w.ga.tmp, cell.frames, false);
            if st0.controllable() && !st0.modal() && cell.frames < route.pts[a + n].frame {
                let (full_pads, extra) = carry_and_repair(
                    w, tree, route, cfg, Vec::new(), cell.frames, a + n, carry_end,
                    start_coin_sig, start_area_mask, &mut rng, &mut inv,
                )?;
                if !full_pads.is_empty() {
                    archive.restore(&mut w.ga.tmp, cell.node as usize)?;
                    let r = play_on(&mut w.ga.tmp, archive, tree, cfg, src, full_pads, false, true)?;
                    let frames = extra + r.inputs.len() as u64;
                    return Ok(GaOut { src, selected: src, detached: false, p, op: Operator::Ga, parts: vec![r], kind: Some("Speed::Trim"), met: true, eligible: 1, frames });
                }
            }
        }
        let a_phase = route.pts[a].phase;
        let a_rc = route.pts[a].red_coins;
        let a_coins = route.pts[a].coins.max(cell.coins);
        // Find end of current `(zone, stars, keys, act, red_coins, coins)` phase (up to 1800f ahead) so
        // long-range unseeded Move-Library GA jumps straight over 300..1800f loops without skipping coins!
        let mut phase_end = a;
        let max_scan = (a + 1800).min(last);
        while phase_end < max_scan
            && route.pts[phase_end + 1].phase == a_phase
            && route.pts[phase_end + 1].red_coins == a_rc
            && route.pts[phase_end + 1].coins <= a_coins
        {
            phase_end += 1;
        }
        let try_long = phase_end > a + 300 && rng.random_bool(0.45);
        for _ in 0..4 {
            let t = if try_long {
                long_shortcut = true;
                let lo_t = (a + 250).min(phase_end);
                rng.random_range(lo_t..=phase_end)
            } else {
                long_shortcut = false;
                let lens = [32usize, 64, 128, 256, 512];
                let dl = lens[rng.random_range(0..lens.len())];
                (a + dl).min(last)
            };
            let rp = &route.pts[t];
            let record = find_route_cell(archive, rp).map_or(rp.frame, |i| archive.cells[i].frames.min(rp.frame));
            if cell.frames < record {
                pick = Some((a, t, record));
                break;
            }
        }
    }
    let fallback = |w: &mut Worker, rng: &mut SmallRng| -> Result<GaOut> {
        let (op, inputs) = plan(archive, cfg, src, rng);
        let r = w.play(archive, tree, cfg, src, inputs, false)?;
        let frames = r.inputs.len() as u64;
        Ok(GaOut { src, selected: src, detached: false, p, op, parts: vec![r], kind: None, met: false, eligible: 0, frames })
    };
    let Some((a, t, record)) = pick else { return fallback(w, &mut rng) };
    // Trim and guide grafts above have their own costs and yields.
    if !keep_reach_route(kinds, &mut rng) {
        return directive(w, rng);
    }
    archive.restore(&mut w.ga.base, cell.node as usize)?;
    let st = read_state(&w.ga.base, cell.frames, true);
    let obj = ReachRoute::new(tree, route, a, t, record).entered_at(archive.entry_frames(cell.node as usize));
    if st.modal() || !obj.eta(&st, &st, &mut Mem::default()).frames().is_finite() {
        return fallback(w, &mut rng);
    }
    let mut frames = 0u64;
    // Local windows: 80% seeded with closed-loop camera-turned route inputs (so GA starts at
    // 100% valid completion and immediately optimizes Long Jumps / Dive Rollouts / corners!).
    // Long-range shortcuts: unseeded Move-Library GA to jump right over multi-hundred-frame loops!
    let use_seed = cfg.speed.ga_seed && !long_shortcut && rng.random_bool(0.80);
    let turned_seed: Option<Vec<GamePad>> = if use_seed {
        w.ga.tmp.sync_from(&w.ga.base)?;
        let mut s = Vec::with_capacity(t - a);
        let mut cur_st = st.clone();
        let mut fr = cell.frames;
        for k in a..t {
            let pad = cfg.buttons.apply(turned_for_state(route.inputs[k + 1], route.pts[k].cam_yaw, &cur_st));
            w.ga.tmp.step_game(pad)?;
            fr += 1;
            cur_st = read_state(&w.ga.tmp, fr, false);
            s.push(pad);
        }
        frames += s.len() as u64;
        Some(s)
    } else {
        None
    };
    let params = obrrt_search::ga::GaParams { scale: 1.0, ..cfg.ga.params };
    let att = w.ga.attempt_full(&[&obj], &st, None, &mut rng, params, turned_seed.as_deref(), None)?;
    let met = att.segments.first().is_some_and(|s| s.success);
    frames += att.frames;
    let winner: Vec<GamePad> = att.segments.iter().flat_map(|s| s.inputs.iter().copied()).collect();
    let mut parts = Vec::new();
    if !winner.is_empty() {
        let win_end_frame = cell.frames + winner.len() as u32;
        let full_pads = if met && win_end_frame < record && t < carry_end {
            // Immediately camera-carry + repair downstream right on this parallel worker!
            w.ga.tmp.sync_from(&w.ga.base)?;
            for &pad in &winner {
                w.ga.tmp.step_game(pad)?;
            }
            frames += winner.len() as u64;
            let (carried, extra) = carry_and_repair(
                w, tree, route, cfg, winner, win_end_frame, t, carry_end,
                start_coin_sig, start_area_mask, &mut rng, &mut inv,
            )?;
            frames += extra;
            carried
        } else {
            winner
        };
        // Always restore the exact true `cell.node` state before `play_on`, because
        // `carry_and_repair` uses `w.ga.base` as scratch during repair bridges!
        archive.restore(&mut w.ga.tmp, cell.node as usize)?;
        frames += full_pads.len() as u64;
        parts.push(play_on(&mut w.ga.tmp, archive, tree, cfg, src, full_pads, false, true)?);
    }
    Ok(GaOut { src, selected: src, detached: false, p, op: Operator::Ga, parts, kind: Some("Speed::ReachRoute"), met, eligible: 1, frames })
}

/// Find reachable spatial loop-shortcuts ahead of `a` in the same `(zone, stars, keys, act, red_coins)`
/// phase where straight-line travel time is much shorter than the route's duration `k - a`,
/// never silently skipping coins or overlapping depleted coin clusters (`supply_sig`).
fn find_spatial_shortcut(
    route: &Route,
    a: usize,
    last: usize,
    cell_coins: i16,
    cell_supply_sig: u16,
    rng: &mut SmallRng,
) -> Option<(usize, usize)> {
    let a_phase = route.pts[a].phase;
    let a_rc = route.pts[a].red_coins;
    let a_coins = route.pts[a].coins;
    let a_sig = route.pts[a].supply_sig;
    let a_pos = route.pts[a].pos;
    let max_scan = (a + 1800).min(last);
    let mut phase_end = a;
    while phase_end < max_scan
        && route.pts[phase_end + 1].phase == a_phase
        && route.pts[phase_end + 1].red_coins == a_rc
    {
        phase_end += 1;
    }
    if phase_end <= a + 80 {
        return None;
    }
    let mut cands: Vec<(usize, f64, usize)> = Vec::new();
    let mut k = a + 80;
    while k <= phase_end {
        let overlap = overlap_loss(cell_supply_sig, route.pts[k].supply_sig, &route.pts[k].suffix_cluster_coins);
        let coin_ok = (route.pts[k].coins <= a_coins && route.pts[k].supply_sig == a_sig && overlap == 0)
            || (cell_coins >= route.pts[k].coins + overlap && (cell_coins >= 100 || overlap == 0));
        if coin_ok {
            let dt = (k - a) as f64;
            let min_f = frames_for(dist(a_pos, route.pts[k].pos));
            if min_f <= 180.0 && min_f * 1.35 + 24.0 < dt {
                let saving = dt - min_f;
                let h = ((min_f * 1.65) as usize + 45).min((k - a).saturating_sub(1)).min(300);
                cands.push((k, saving, h));
            }
        }
        k += 16;
    }
    if cands.is_empty() {
        return None;
    }
    // Weight candidates by potential frame saving so big loops & corner cuts win!
    let total: f64 = cands.iter().map(|c| c.1).sum();
    let mut pick = rng.random::<f64>() * total;
    for &(t, w, h) in &cands {
        if pick < w {
            return Some((t, h));
        }
        pick -= w;
    }
    cands.last().map(|&(t, _, h)| (t, h))
}

/// Pick an upcoming high-value landmark keyframe `t` in `(a + 24)..=(a + 140).min(last)`
/// within the same zone, preferring landings (`airborne -> !airborne`) and coin/red-coin
/// pickups, with a cadence fallback when no landmark lies in the window.
fn pick_inverse_landmark(
    route: &Route,
    a: usize,
    last: usize,
    cell_frames: u32,
    rng: &mut SmallRng,
) -> Option<usize> {
    if a + 24 >= last {
        return None;
    }
    let az = route.pts[a].phase.0;
    let lo = (a + 24).min(last);
    let hi = (a + 140).min(last);
    let mut landmarks = Vec::new();
    let mut fallback = Vec::new();
    for k in lo..=hi {
        let rp = &route.pts[k];
        if rp.phase.0 != az {
            break;
        }
        if !rp.controllable || (!route.guide_mode && cell_frames + 2 >= rp.frame) {
            continue;
        }
        let is_land = k > 0 && route.pts[k - 1].airborne && !rp.airborne;
        let is_coin = k > 0 && (rp.coins > route.pts[k - 1].coins || rp.red_coins > route.pts[k - 1].red_coins);
        if is_land || is_coin {
            landmarks.push(k);
        } else if (k - lo).is_multiple_of(16) {
            fallback.push(k);
        }
    }
    if !landmarks.is_empty() {
        Some(landmarks[rng.random_range(0..landmarks.len())])
    } else if !fallback.is_empty() {
        Some(fallback[rng.random_range(0..fallback.len())])
    } else {
        None
    }
}

/// Self-contained route speedup job planned on the coordinator (reading
/// `&Archive`) and executed 100% lock-free on an async worker thread.
pub(crate) enum RoutePlan {
    Trim { a_next: usize, carry_end: usize },
    InverseFollow { anchor: usize, target: usize, carry_end: usize },
    Reach { anchor: usize, target: usize, record: u32, long_shortcut: bool, horizon_cap: Option<usize>, carry_end: usize },
}

/// Directive kind reported by [`RoutePlan::InverseFollow`] jobs.
pub(crate) const INVERSE_FOLLOW_KIND: &str = "Speed::InverseFollow";

/// v114: an Atlas weight of `0.0` for `Speed::InverseFollow` (Stage
/// `directive_weights` / `directive_rules` or Root) culls the zero-GA inverse
/// rejoin at that state (`Course_SL`: 22 tried / 0 met in
/// `REPORT_v113_us_jp_sl100c_slshell_max79.md`). Unset = enabled.
pub(crate) fn inverse_follow_disabled(tree: &crate::objective::Tree, st: &St) -> bool {
    tree.directive_weight(st, INVERSE_FOLLOW_KIND).is_some_and(|w| w <= 0.0)
}

/// Coordinator-side planner for async route speedup jobs.
pub(crate) fn plan_route_job(
    archive: &Archive,
    cfg: &Config,
    route: &Route,
    src: usize,
    rng: &mut SmallRng,
) -> Option<RoutePlan> {
    let cell = &archive.cells[src];
    let last = route.pts.len().saturating_sub(1);
    let carry_end = if !route.guide_mode && cfg.speed.to_frame > 0 {
        (cfg.speed.to_frame as usize + 600).min(last)
    } else {
        last
    };
    if route.guide_mode {
        let (a, a_dist) = route.guide_anchor(archive, cell).filter(|&(a, _)| a < last)?;
        // 15% zero-GA direct human segment graft when cell is already aligned near human path!
        let cur_coins = archive.nodes[cell.node as usize].coins_at_end.max(cell.coins);
        let coin_ok = guide_graft_coin_ok(cur_coins, route.pts[a].coins, route.guide_gains_coins, archive.trial_goal);
        if coin_ok && a_dist <= 220.0 && rng.random_bool(0.15) && a + 16 < last {
            let n = [0usize, 1, 2, 4][rng.random_range(0..4)];
            return Some(RoutePlan::Trim { a_next: (a + n).min(last), carry_end });
        }
        // ~22% zero-GA analytical inverse rejoin + closed-loop reference following!
        if a + 24 < last
            && rng.random_bool(0.22)
            && let Some(t) = pick_inverse_landmark(route, a, last, cell.frames, rng)
        {
            return Some(RoutePlan::InverseFollow { anchor: a, target: t, carry_end });
        }
        let lens = [30usize, 48, 80, 128, 200, 300];
        let dl = lens[rng.random_range(0..lens.len())];
        let t = (a + dl).min(last);
        let human_dt = (t - a) as u32;
        let bridge_margin = if a_dist <= 220.0 {
            20u32
        } else {
            (a_dist / 25.0).min(180.0) as u32 + 45
        };
        let record = cell.frames.saturating_add(human_dt).saturating_add(bridge_margin);
        return Some(RoutePlan::Reach {
            anchor: a,
            target: t,
            record,
            long_shortcut: false,
            horizon_cap: None,
            carry_end,
        });
    }
    let a = route.anchor(archive, cell).filter(|&a| a < last)?;
    // 18% zero-GA fast frame trim: delete 1, 2, 4, 8, or 16 frames at `a` and inverse-carry!
    if rng.random_bool(0.18) && a + 20 < last {
        let n = [1usize, 2, 4, 8, 16][rng.random_range(0..5)];
        if cell.frames < route.pts[a + n].frame {
            return Some(RoutePlan::Trim { a_next: a + n, carry_end });
        }
    }
    // ~22% zero-GA analytical inverse rejoin to an upcoming landmark + closed-loop follow!
    if a + 24 < last
        && rng.random_bool(0.22)
        && let Some(t) = pick_inverse_landmark(route, a, last, cell.frames, rng)
    {
        return Some(RoutePlan::InverseFollow { anchor: a, target: t, carry_end });
    }
    // 50% spatial loop-skip when a genuinely reachable big shortcut exists ahead of `a`!
    let cell_sig = archive.nodes[cell.node as usize].coin_sig;
    if rng.random_bool(0.50)
        && let Some((t, h)) = find_spatial_shortcut(route, a, last, cell.coins, cell_sig, rng)
    {
        let rp = &route.pts[t];
        let record = find_route_cell(archive, rp).map_or(rp.frame, |i| archive.cells[i].frames.min(rp.frame));
        if cell.frames < record {
            return Some(RoutePlan::Reach {
                anchor: a,
                target: t,
                record,
                long_shortcut: true,
                horizon_cap: Some(h),
                carry_end,
            });
        }
    }
    for _ in 0..4 {
        let lens = [24usize, 48, 96, 160, 256];
        let dl = lens[rng.random_range(0..lens.len())];
        let t = (a + dl).min(last);
        let rp = &route.pts[t];
        let record = find_route_cell(archive, rp).map_or(rp.frame, |i| archive.cells[i].frames.min(rp.frame));
        if cell.frames < record {
            return Some(RoutePlan::Reach {
                anchor: a,
                target: t,
                record,
                long_shortcut: false,
                horizon_cap: None,
                carry_end,
            });
        }
    }
    None
}

/// Automatic solved-regime stall escalation: when `--load-m64` has spent
/// `stalled_expansions` GA expansions with 0f saved on trial/milestones,
/// ramps `(effective_explore_share, macro_escape_share)` so unguided search
/// escapes `7310M`-tight local optima via off-route frontier expansion and
/// unseeded long-horizon `SegmentReplan` rollouts.
pub(crate) fn solved_escape_boost(stalled_expansions: u64, base_explore: f64) -> (f64, f64) {
    let base = base_explore.clamp(0.0, 0.90);
    if stalled_expansions >= 180 {
        (base.max(0.55), 0.35)
    } else if stalled_expansions >= 60 {
        (base.max(0.40), 0.20)
    } else {
        (base, 0.0)
    }
}

/// Unseeded long-horizon `SegmentReplan` planner for solved-regime macro-escape:
/// jumps 160..=540 frames ahead of `src`'s anchor with `long_shortcut: true`
/// (`use_seed = false`), allowing Move-Library GA to invent fresh jump-dive /
/// wall-kick / squish-cancel routes instead of perturbing the incumbent line.
pub(crate) fn plan_macro_escape_job(
    archive: &Archive,
    cfg: &Config,
    route: &Route,
    src: usize,
    rng: &mut SmallRng,
) -> Option<RoutePlan> {
    if route.guide_mode {
        return None;
    }
    let cell = &archive.cells[src];
    let last = route.pts.len().saturating_sub(1);
    let carry_end = if cfg.speed.to_frame > 0 {
        (cfg.speed.to_frame as usize + 600).min(last)
    } else {
        last
    };
    let a = route.anchor(archive, cell).filter(|&a| a + 64 < last)?;
    let lens = [160usize, 240, 320, 420, 540];
    for _ in 0..4 {
        let dl = lens[rng.random_range(0..lens.len())];
        let t = (a + dl).min(last);
        let rp = &route.pts[t];
        let record = find_route_cell(archive, rp).map_or(rp.frame, |i| archive.cells[i].frames.min(rp.frame));
        if cell.frames < record {
            let h = (dl + 45).min(600);
            return Some(RoutePlan::Reach {
                anchor: a,
                target: t,
                record,
                long_shortcut: true,
                horizon_cap: Some(h),
                carry_end,
            });
        }
    }
    None
}

/// Lock-free worker execution of a [`RoutePlan`] starting from `save` at
/// `cell_frames`. Returns `(runs, kind, met, sim_frames, inv_counters)`.
#[allow(clippy::too_many_arguments)]
pub(crate) fn run_route_job(
    w: &mut Worker,
    tree: &Tree,
    cfg: &Config,
    route: &Route,
    save: &SaveState,
    cell_frames: u32,
    entry_frames: u32,
    start_coin_sig: u16,
    start_area_mask: u8,
    plan: RoutePlan,
    mut rng: SmallRng,
) -> Result<(Vec<(Vec<GamePad>, bool)>, &'static str, bool, u64, InverseCounters)> {
    let mut inv = InverseCounters::default();
    match plan {
        RoutePlan::Trim { a_next, carry_end } => {
            let kind = if route.guide_mode { "Speed::GuideGraft" } else { "Speed::Trim" };
            w.ga.tmp.load_state(save)?;
            let st0 = read_state(&w.ga.tmp, cell_frames, false);
            if !st0.controllable() || st0.modal() {
                return Ok((Vec::new(), kind, false, 0, inv));
            }
            let (full_pads, extra) = carry_and_repair(
                w, tree, route, cfg, Vec::new(), cell_frames, a_next, carry_end,
                start_coin_sig, start_area_mask, &mut rng, &mut inv,
            )?;
            let met = !full_pads.is_empty();
            let runs = if met { vec![(full_pads, true)] } else { Vec::new() };
            Ok((runs, kind, met, extra, inv))
        }
        RoutePlan::InverseFollow { anchor, target, carry_end } => {
            w.ga.tmp.load_state(save)?;
            let st0 = read_state(&w.ga.tmp, cell_frames, false);
            if !st0.controllable() || st0.modal() {
                return Ok((Vec::new(), INVERSE_FOLLOW_KIND, false, 0, inv));
            }
            let last = carry_end.min(route.inputs.len().saturating_sub(1));
            let good_dist = if route.guide_mode { 140.0 } else { 96.0 };
            let mut frames = 0u64;
            inv.tried += 1;
            let Some((bridge, matched_k, _)) = try_analytical_rejoin(
                &mut w.ga.tmp,
                tree,
                route,
                cfg,
                save,
                cell_frames,
                anchor,
                anchor,
                last,
                good_dist,
                start_coin_sig,
                start_area_mask,
                false,
                Some(target),
                &mut frames,
            ) else {
                return Ok((Vec::new(), INVERSE_FOLLOW_KIND, false, frames, inv));
            };
            inv.hit += 1;
            let bridge_end_frame = cell_frames + bridge.len() as u32;
            let post_st = read_state(&w.ga.tmp, bridge_end_frame, false);
            let (post_sig, post_amask) =
                objective_scattershot::objectives::coin_clusters::merge_coin_sig(
                    st0.level,
                    start_coin_sig,
                    start_area_mask,
                    &post_st,
                );
            let (full_pads, extra) = carry_and_repair(
                w,
                tree,
                route,
                cfg,
                bridge,
                bridge_end_frame,
                matched_k,
                carry_end,
                post_sig,
                post_amask,
                &mut rng,
                &mut inv,
            )?;
            frames += extra;
            let met = !full_pads.is_empty();
            let runs = if met { vec![(full_pads, true)] } else { Vec::new() };
            Ok((runs, INVERSE_FOLLOW_KIND, met, frames, inv))
        }
        RoutePlan::Reach { anchor: a, target: t, record, long_shortcut, horizon_cap, carry_end } => {
            w.ga.base.load_state(save)?;
            let st = read_state(&w.ga.base, cell_frames, true);
            let mut obj = ReachRoute::new(tree, route, a, t, record).entered_at(entry_frames);
            if let Some(h) = horizon_cap {
                obj = obj.with_horizon(h);
            }
            if st.modal() || !obj.eta(&st, &st, &mut Mem::default()).frames().is_finite() {
                return Ok((Vec::new(), "Speed::ReachRoute", false, 0, inv));
            }
            let mut frames = 0u64;
            let use_seed = cfg.speed.ga_seed && !long_shortcut && rng.random_bool(0.80);
            let turned_seed: Option<Vec<GamePad>> = if use_seed {
                w.ga.tmp.sync_from(&w.ga.base)?;
                let mut s = Vec::with_capacity(t - a);
                let mut cur_st = st.clone();
                let mut fr = cell_frames;
                for k in a..t {
                    let pad = cfg.buttons.apply(turned_for_state(route.inputs[k + 1], route.pts[k].cam_yaw, &cur_st));
                    w.ga.tmp.step_game(pad)?;
                    fr += 1;
                    cur_st = read_state(&w.ga.tmp, fr, false);
                    s.push(pad);
                }
                frames += s.len() as u64;
                Some(s)
            } else {
                None
            };
            let params = obrrt_search::ga::GaParams { scale: 1.0, ..cfg.ga.params };
            let att = w.ga.attempt_full(&[&obj], &st, None, &mut rng, params, turned_seed.as_deref(), None)?;
            let met = att.segments.first().is_some_and(|s| s.success);
            frames += att.frames;
            let winner: Vec<GamePad> = att.segments.iter().flat_map(|s| s.inputs.iter().copied()).collect();
            if winner.is_empty() {
                return Ok((Vec::new(), "Speed::ReachRoute", met, frames, inv));
            }
            let win_end_frame = cell_frames + winner.len() as u32;
            let full_pads = if met && win_end_frame < record && t < carry_end {
                w.ga.tmp.sync_from(&w.ga.base)?;
                let mut w_sig = start_coin_sig;
                let mut w_amask = start_area_mask;
                let mut w_plvl = st.level;
                let mut w_fr = cell_frames;
                for &pad in &winner {
                    w.ga.tmp.step_game(pad)?;
                    w_fr += 1;
                    let wst = read_state(&w.ga.tmp, w_fr, false);
                    let (nsig, namask) = objective_scattershot::objectives::coin_clusters::merge_coin_sig(
                        w_plvl, w_sig, w_amask, &wst,
                    );
                    w_sig = nsig;
                    w_amask = namask;
                    w_plvl = wst.level;
                }
                frames += winner.len() as u64;
                let (carried, extra) = carry_and_repair(
                    w, tree, route, cfg, winner, win_end_frame, t, carry_end,
                    w_sig, w_amask, &mut rng, &mut inv,
                )?;
                frames += extra;
                carried
            } else {
                winner
            };
            Ok((vec![(full_pads, true)], "Speed::ReachRoute", met, frames, inv))
        }
    }
}

// ---------- selection, propagation, stats ----------

/// Route frames over which [`Speed::gap`] measures a lost lead.
const GAP: usize = 150;
/// Most recently improved cells kept for selection.
const RECENT: usize = 64;
/// Propagation queue cap: grafts past it are dropped (and forgotten, so the
/// dedupe set never holds more than the queue).
const PROP_CAP: usize = 1 << 16;

#[derive(Default, Clone, Copy, Debug)]
pub struct PropStats {
    pub queued: u64,
    pub dropped: u64,
    pub tried: u64,
    pub frames: u64,
    /// Cells the replays replaced by a faster state, and added.
    pub improved: u64,
    pub added: u64,
    /// Dead soft-funnel arrivals skipped by empirical bandit cooling (0 sim frames).
    pub cooled_skips: u64,
    /// Successful soft-funnel GA bridges (`bridge_frames > 0`).
    pub soft_bridges: u64,
    /// Automatic cross-game human segment grafts (`--guide-m64`).
    pub guide_grafts_tried: u64,
    pub guide_grafts_hit: u64,
    pub guide_graft_max_span: u32,
    pub guide_graft_cells: u64,
    /// Pose-matched time-shifted incumbent suffix propagations (`incumbent[m..]`).
    pub pose_props_tried: u64,
    pub pose_props_hit: u64,
    /// Analytical inverse rejoins and closed-loop inverse-tracked propagations.
    pub inverse_rejoins_tried: u64,
    pub inverse_rejoins_hit: u64,
    pub inverse_prop_tried: u64,
    pub inverse_prop_hit: u64,
    pub inverse_prop_max_span: u32,
    /// Early cutoffs triggered when inverse-followed branches stopped dominating archive/route.
    pub dominance_cutoffs: u64,
}

/// Diagnostic summary of how closely the archive tracks an external human guide.
#[derive(Clone, Copy, Debug, Default)]
pub struct HumanAdherence {
    pub total_cells: usize,
    pub matched_cells: usize,
    pub within_500u: usize,
    pub pct_within_500u: f64,
    pub median_dist: f64,
    pub max_human_frame: u32,
    pub guide_from: u32,
    pub guide_to: u32,
}

/// Per-anchor 2-Stage Soft-Funnel Gate & Empirical Bandit state.
#[derive(Clone, Debug)]
pub struct AnchorState {
    pub best_frame: u32,
    /// Stage 1 Pareto/Novelty map at soft anchors: `(rng_bucket, gt_mod64 & 7, coins / 5) -> best_frame`.
    pub novelty: HashMap<(i32, u8, i16), u32>,
    /// Stage 2 Empirical Bandit counters.
    pub tries: u64,
    pub survivals: u64,
    pub frames_saved: i64,
    pub sim_frames: u64,
}

impl AnchorState {
    fn new(route_frame: u32) -> Self {
        Self {
            best_frame: route_frame,
            novelty: HashMap::new(),
            tries: 0,
            survivals: 0,
            frames_saved: 0,
            sim_frames: 0,
        }
    }

    /// Empirical yield score used by the per-anchor bandit (higher = hotter funnel).
    pub fn bandit_score(&self, is_zone_entry: bool) -> f64 {
        let prior_s = if is_zone_entry { 2.0 } else { 1.0 };
        let prior_f = 1.0;
        let surv_rate = (self.survivals as f64 + prior_s) / (self.tries as f64 + prior_s + prior_f);
        let save_bonus = if self.survivals > 0 {
            (self.frames_saved.max(0) as f64 / self.survivals as f64).min(300.0) / 300.0
        } else {
            0.2
        };
        surv_rate * (0.5 + save_bonus)
    }

    /// Auto-cooling acceptance probability for soft funnels with `>= 4` failed tries
    /// and 0 survivals: decays smoothly as `1 / (1 + tries)^2` (~0% CPU when dead).
    pub fn soft_keep_prob(&self) -> f64 {
        if self.tries >= 4 && self.survivals == 0 {
            let d = 1.0 + self.tries as f64;
            1.0 / (d * d)
        } else {
            1.0
        }
    }
}

/// Default spatial threshold (units) for pose-matched time-shifted incumbent `prop`.
pub const POSE_PROP_THRESH: f32 = 160.0;

/// An incumbent shell-landing seed anchored to a real `Archive` node so
/// `Tech::ShellRejump` can expand directly from missed landing frames (e.g. LLL f=67712).
#[derive(Clone, Debug)]
pub struct ShellLandingSeed {
    pub frame: u32,
    pub src: usize,
    pub node: usize,
    pub start_zone: u32,
    pub p: f32,
    pub ref_coins: Vec<i16>,
}

pub struct Speed {
    pub route: Arc<Route>,
    /// Optional loaded incumbent route preserved alongside an active `--guide-m64 --keep-guide`
    /// route so pose-matched time-shifted incumbent suffix replays (`incumbent[m..]`) work even
    /// when a cross-ROM human guide is steering exploration.
    pub incumbent: Option<Arc<Route>>,
    /// Exact incumbent shell-landing seeds in the loaded route (`JUMP/FALL -> GROUND`).
    pub shell_seeds: Vec<ShellLandingSeed>,
    /// Recently improved cells, newest last.
    recent: VecDeque<u32>,
    /// Grafts: (improved cell, child node of its old node).
    queue: VecDeque<(u32, u32)>,
    /// The queued pairs (only those: a pair is forgotten when taken or
    /// dropped, so this is bounded by the queue; cf. the reroute.rs leak).
    seen: HashSet<(u32, u32)>,
    /// Per-anchor best frame, Pareto novelty map, and empirical bandit state.
    pub anchor_states: Vec<AnchorState>,
    /// Pending unified anchor cascades `(cell_id, anchor_id)`.
    anchor_queue: VecDeque<(u32, usize)>,
    anchor_seen: HashSet<(u32, usize)>,
    /// Automatic cross-game human segment grafting (`--guide-m64`):
    /// whenever a cell lands near human `RoutePt[t]`, queue `(cell_id, t)` for
    /// immediate camera-compensated downstream human input replay!
    guide_graft_best: HashMap<usize, (u32, f32)>,
    guide_graft_queue: VecDeque<(u32, usize)>,
    guide_graft_seen: HashSet<(u32, usize)>,
    /// Pose-matched time-shifted incumbent suffix propagation:
    /// whenever a cell arrives `k` frames early at incumbent pose `m > cell.frames`,
    /// queue `(cell_id, m)` to replay `incumbent.inputs[m + 1..]`.
    pose_prop_best: HashMap<usize, (u32, f32)>,
    pose_prop_queue: VecDeque<(u32, usize)>,
    pose_prop_seen: HashSet<(u32, usize)>,
    /// Newly added or faster `busy` cells (star dances, key dances, save menus,
    /// Grand Star cutscene) queued for immediate 1-shot `PressThrough` so faster
    /// stars/keys ALWAYS exit cleanly to the hub and trigger anchor cascades!
    busy_queue: VecDeque<u32>,
    busy_seen: HashSet<u32>,
    pub prop: PropStats,
    /// Times each cell's best was replaced (by cell id).
    pub imp: Vec<u16>,
}

/// Thompson sampling over `candidates` (indices into `lanes`): one draw per lane, then
/// the maximum. Drawing inside the comparison would redraw the incumbent every time and
/// favour the last of N equal lanes.
fn thompson_lane(lanes: &[crate::archive::Lane], candidates: &[usize], rng: &mut impl Rng) -> Option<usize> {
    candidates
        .iter()
        .map(|&li| (li, lanes[li].sample(rng)))
        .max_by(|a, b| a.1.total_cmp(&b.1))
        .map(|(li, _)| li)
}

impl Speed {
    pub fn new(route: Route) -> Speed {
        let anchor_states = route
            .anchors
            .iter()
            .map(|a| AnchorState::new(route.pts[a.idx].frame))
            .collect();
        Speed {
            route: Arc::new(route),
            incumbent: None,
            shell_seeds: Vec::new(),
            recent: VecDeque::new(),
            queue: VecDeque::new(),
            seen: HashSet::new(),
            anchor_states,
            anchor_queue: VecDeque::new(),
            anchor_seen: HashSet::new(),
            guide_graft_best: HashMap::new(),
            guide_graft_queue: VecDeque::new(),
            guide_graft_seen: HashSet::new(),
            pose_prop_best: HashMap::new(),
            pose_prop_queue: VecDeque::new(),
            pose_prop_seen: HashSet::new(),
            busy_queue: VecDeque::new(),
            busy_seen: HashSet::new(),
            prop: PropStats::default(),
            imp: Vec::new(),
        }
    }

    /// Returns the incumbent (non-guide) route for time-shifted pose propagation,
    /// whether running pure `--load-m64` speedup or `--load-m64 --guide-m64 --keep-guide`.
    pub fn incumbent_route(&self) -> Option<&Arc<Route>> {
        self.incumbent
            .as_ref()
            .filter(|r| !r.guide_mode)
            .or_else(|| (!self.route.guide_mode).then_some(&self.route))
    }

    /// Pose-matched time-shifted incumbent propagation gate: when a non-busy cell
    /// arrives strictly earlier (`c.frames < incumbent.pts[m].frame`) within
    /// `POSE_PROP_THRESH` of an incumbent pose `m`, queue `(cell, m)` so `prop`
    /// replays `incumbent.inputs[m + 1..]` immediately!
    pub fn check_pose_prop(&mut self, a: &Archive, cell: u32, from_frame: u32, to_frame: u32) {
        self.check_pose_prop_with_thresh(a, cell, from_frame, to_frame, POSE_PROP_THRESH);
    }

    pub fn check_pose_prop_with_thresh(
        &mut self,
        a: &Archive,
        cell: u32,
        from_frame: u32,
        to_frame: u32,
        thresh: f32,
    ) {
        let Some(inc) = self.incumbent_route() else {
            return;
        };
        if inc.pts.len() < 4 {
            return;
        }
        let c = &a.cells[cell as usize];
        if c.busy || c.dominated || !a.in_search_window(c.frames, from_frame, to_frame) {
            return;
        }
        let Some((m, d)) = inc.pose_match_ahead(a, c, thresh) else {
            return;
        };
        let bucket = m / 16;
        let accept = match self.pose_prop_best.get(&bucket) {
            None => true,
            Some(&(bf, bd)) => c.frames < bf || d + 25.0 < bd,
        };
        if accept && self.pose_prop_queue.len() < 256 && self.pose_prop_seen.insert((cell, bucket)) {
            let prev = self.pose_prop_best.entry(bucket).or_insert((c.frames, d));
            prev.0 = prev.0.min(c.frames);
            prev.1 = prev.1.min(d);
            self.pose_prop_queue.push_back((cell, m));
        }
    }

    pub fn pop_pose_prop(&mut self) -> Option<(u32, usize)> {
        let item = self.pose_prop_queue.pop_front()?;
        self.pose_prop_seen.remove(&(item.0, item.1 / 16));
        Some(item)
    }

    pub fn pose_prop_queue_len(&self) -> usize {
        self.pose_prop_queue.len()
    }

    /// Automatic cross-game segment grafting gate (`--guide-m64`): when a
    /// non-busy cell lands within `240u` of a human `RoutePt[t]` (matching zone,
    /// act, and relative course star bits) and is either faster OR tighter-aligned
    /// than the best previous graft at 16-frame guide bucket `t / 16`, queue
    /// `(cell, t)` for immediate camera-compensated human downstream replay!
    pub fn check_guide_graft(&mut self, a: &Archive, cell: u32, from_frame: u32, to_frame: u32) {
        if !self.route.guide_mode || self.route.pts.len() < 20 {
            return;
        }
        let c = &a.cells[cell as usize];
        if c.busy || c.dominated || !a.in_search_window(c.frames, from_frame, to_frame) {
            return;
        }
        let Some((t, d)) = self.route.guide_anchor(a, c) else { return };
        let max_d = a.corridor.as_ref().map_or(240.0, |corr| (corr.width * 0.5).clamp(240.0, 480.0));
        if d > max_d || t + 16 >= self.route.pts.len() {
            return;
        }
        let cur_coins = a.nodes[c.node as usize].coins_at_end.max(c.coins);
        if !guide_graft_coin_ok(cur_coins, self.route.pts[t].coins, self.route.guide_gains_coins, a.trial_goal) {
            return;
        }
        let bucket = t / 16;
        let accept = match self.guide_graft_best.get(&bucket) {
            None => true,
            Some(&(bf, bd)) => c.frames < bf || d + 35.0 < bd,
        };
        if accept && self.guide_graft_queue.len() < 256 && self.guide_graft_seen.insert((cell, bucket)) {
            let prev = self.guide_graft_best.entry(bucket).or_insert((c.frames, d));
            prev.0 = prev.0.min(c.frames);
            prev.1 = prev.1.min(d);
            self.guide_graft_queue.push_back((cell, t));
        }
    }

    pub fn pop_guide_graft(&mut self) -> Option<(u32, usize)> {
        let item = self.guide_graft_queue.pop_front()?;
        self.guide_graft_seen.remove(&(item.0, item.1 / 16));
        Some(item)
    }

    pub fn guide_graft_queue_len(&self) -> usize {
        self.guide_graft_queue.len()
    }

    pub fn push_busy(&mut self, cell: u32) {
        if self.busy_queue.len() < 512 && self.busy_seen.insert(cell) {
            self.busy_queue.push_back(cell);
        }
    }

    pub fn pop_busy(&mut self) -> Option<u32> {
        let c = self.busy_queue.pop_front()?;
        self.busy_seen.remove(&c);
        Some(c)
    }

    /// Branch-and-Bound zone-exit dominance ceiling: the maximum `best_frame`
    /// across ALL route next-zone exits (`ZoneEntry` only — never soft optional
    /// anchors!) from `(zone, stars, keys, ddd_sub)`. Any bucket in that place
    /// with `frames >= max_exit` can never beat any downstream exit of that place.
    pub fn max_exit_frame(&self, zone: u32, stars: i16, keys: u8, ddd_sub: i32, ttc_speed: u8) -> Option<u32> {
        let aids = self.route.zone_anchor_by_place.get(&(zone, stars, keys))?;
        let mut max_f = 0u32;
        let mut any = false;
        for &aid in aids {
            let an = &self.route.anchors[aid];
            if an.ddd_sub != ddd_sub || (zone / 256 == 14 && an.ttc_speed != ttc_speed) {
                continue;
            }
            if let Some(next_aid) = self.route.next_zone_anchor.get(aid).copied().flatten() {
                max_f = max_f.max(self.anchor_states[next_aid].best_frame);
                any = true;
            } else {
                // This place has an open/terminal visit (the route ends in this
                // zone without exiting it), so earlier exits of the same place
                // must NOT dominate cells inside the terminal visit!
                return None;
            }
        }
        any.then_some(max_f)
    }

    /// Whether cell `c` is strictly dominated by all known exits of its
    /// `(zone, stars, keys, ddd_sub)` place on the route.
    /// Cells partitioned by an active `RngLens` lens are NEVER pruned by exit-frame
    /// domination so `--load-m64` preserves distinct RNG buckets & `target_seeds` hits!
    pub fn dominated(&self, a: &Archive, c: &Cell) -> bool {
        if c.dominated || self.route.guide_mode {
            return c.dominated;
        }
        if !self.route.rng_lens_ids.is_empty()
            && c.key.iter().any(|&(id, _, _)| self.route.rng_lens_ids.contains(&id))
        {
            return false;
        }
        if let Some(lens) = self.route.death_warp_lens
            && c.key.iter().any(|&(id, _, v)| id == lens && matches!(v, 1 | 2))
        {
            return false;
        }
        let (Some(keys), Some(stars)) = progress(c) else { return false };
        let z = a.nodes[c.node as usize].zone;
        let ddd = key_ddd_sub(&c.key);
        self.max_exit_frame(z, stars, keys, ddd, c.ttc_speed).is_some_and(|cap| c.frames >= cap)
    }

    /// Non-spatial progression compatibility of an arrival `(arr_stars, arr_keys,
    /// arr_caps, arr_ddd, arr_bits)` against anchor `aid`, enforcing monotonic
    /// flag requirements and star-mask disjointness (`arr_stars + uncollected_in(suffix_stars) >= route_final_stars`).
    #[allow(clippy::too_many_arguments)]
    fn anchor_progress_ok(
        &self,
        aid: usize,
        arr_busy: bool,
        arr_stars: i16,
        arr_keys: u8,
        arr_caps: u8,
        arr_ttc_speed: u8,
        arr_ddd: i32,
        arr_bits: StarBits,
    ) -> bool {
        let e = &self.route.anchors[aid];
        if arr_busy != e.busy {
            return false;
        }
        if e.zone / 256 == 14 && arr_ttc_speed != e.ttc_speed {
            return false;
        }
        if arr_keys < e.keys || (arr_caps & e.caps) != e.caps || arr_ddd < e.ddd_sub {
            return false;
        }
        if self.route.route_final_star_bits.is_empty() {
            // Synthetic routes without per-course star bits preserve exact star-count match.
            arr_stars == e.stars
        } else {
            if arr_stars < e.stars {
                return false;
            }
            let uncollected = e.suffix_stars.diff(arr_bits).count() as i16;
            arr_stars.saturating_add(uncollected) >= self.route.route_final_stars
        }
    }

    /// Whether anchor `aid`'s upcoming segment stars/keys/caps/ddd_sub are already
    /// completely owned by the arrival.
    fn segment_already_owned(
        &self,
        aid: usize,
        arr_keys: u8,
        arr_caps: u8,
        arr_ddd: i32,
        arr_bits: StarBits,
    ) -> bool {
        let e = &self.route.anchors[aid];
        let seg_has_progress = !e.segment_stars.is_empty()
            || e.segment_end_keys > e.keys
            || (e.segment_end_caps & !e.caps) != 0
            || e.segment_end_ddd_sub > e.ddd_sub;
        seg_has_progress
            && e.segment_stars.is_subset_of(arr_bits)
            && arr_keys >= e.segment_end_keys
            && (arr_caps & e.segment_end_caps) == e.segment_end_caps
            && arr_ddd >= e.segment_end_ddd_sub
    }

    /// Check if `cell` reached any compatible route [`Anchor`] (built-in `ZoneEntry`
    /// OR declarative soft `SoftLens`), applying:
    /// 1. Optional-star skip-ahead & star-mask disjointness guard;
    /// 2. Redundant-visit skip (skipping any anchor whose segment is already owned
    ///    when a later compatible anchor exists in the same zone);
    /// 3. Stage 1 Pareto/Novelty gate (`best_frame` OR novel `(rng_bucket, gt_mod64 & 7, coins)`).
    pub fn check_anchors(&mut self, a: &Archive, cell: u32, min_aid: usize) {
        if self.route.guide_mode {
            return;
        }
        let c = &a.cells[cell as usize];
        let (Some(arr_keys), Some(arr_stars)) = progress(c) else { return };
        let z = a.nodes[c.node as usize].zone;
        let arr_ddd = key_ddd_sub(&c.key);
        let arr_bits = StarBits(a.cell_star_bits(c));
        let arr_caps = c.caps;
        let cpos = c.pos.map(|v| v as f32);
        let Some(aids) = self.route.anchors_by_zone.get(&z) else { return };

        // Collect candidate anchor indices without holding an immutable borrow on `self`.
        let n_zone = aids.len();
        for pos_i in 0..n_zone {
            let aid = self.route.anchors_by_zone[&z][pos_i];
            if aid < min_aid {
                continue;
            }
            if !self.anchor_progress_ok(aid, c.busy, arr_stars, arr_keys, arr_caps, c.ttc_speed, arr_ddd, arr_bits) {
                continue;
            }
            // Redundant-visit skip: if this anchor's upcoming segment is ALREADY owned
            // and a later compatible anchor exists in the same zone, skip straight ahead!
            if !self.route.route_final_star_bits.is_empty()
                && self.segment_already_owned(aid, arr_keys, arr_caps, arr_ddd, arr_bits)
            {
                let has_later_compat = (pos_i + 1..n_zone).any(|k| {
                    let later_aid = self.route.anchors_by_zone[&z][k];
                    self.anchor_progress_ok(later_aid, c.busy, arr_stars, arr_keys, arr_caps, c.ttc_speed, arr_ddd, arr_bits)
                });
                if has_later_compat {
                    continue;
                }
            }

            let e = &self.route.anchors[aid];
            if !e.busy && dist(cpos, e.pos) > e.match_radius {
                continue;
            }
            let route_frame = self.route.pts[e.idx].frame;
            match e.kind {
                AnchorKind::ZoneEntry => {
                    let st = &mut self.anchor_states[aid];
                    if c.frames < st.best_frame {
                        st.best_frame = c.frames;
                        if self.anchor_seen.insert((cell, aid)) {
                            self.anchor_queue.push_back((cell, aid));
                        }
                    }
                }
                AnchorKind::SoftLens { lens_id, rng_match, .. } => {
                    let cell_rng_bucket = c
                        .key
                        .iter()
                        .find(|en| en.0 == lens_id && en.1 == 0)
                        .map_or((c.rng_seed % 16) as i32, |en| en.2);
                    let rng_ok = match rng_match {
                        RngMatch::Any => true,
                        RngMatch::Bucket => cell_rng_bucket == e.rng_bucket,
                        RngMatch::Exact => c.rng_seed == e.rng_seed,
                    };
                    if !rng_ok {
                        continue;
                    }
                    let st = &mut self.anchor_states[aid];
                    let nkey = (cell_rng_bucket, c.gt_mod64 & 7, c.coins / 5);
                    let beats_best = c.frames < st.best_frame;
                    let is_novel = c.frames < route_frame
                        && match st.novelty.get(&nkey) {
                            Some(&bf) => c.frames < bf,
                            None => st.novelty.len() < 64,
                        };
                    if beats_best || is_novel {
                        st.best_frame = st.best_frame.min(c.frames);
                        st.novelty
                            .entry(nkey)
                            .and_modify(|bf| *bf = (*bf).min(c.frames))
                            .or_insert(c.frames);
                        if self.anchor_seen.insert((cell, aid)) {
                            self.anchor_queue.push_back((cell, aid));
                        }
                    }
                }
            }
        }
    }

    /// Stage 2 Per-Anchor Empirical Bandit pop: prioritizes `ZoneEntry` funnels
    /// and high empirical-yield anchors `(survivals, frames_saved)`, while smoothly
    /// auto-cooling dead soft funnels (`tries >= 4 && survivals == 0`) toward ~0% CPU.
    pub fn pop_anchor(&mut self, rng: &mut impl Rng) -> Option<(u32, usize)> {
        while !self.anchor_queue.is_empty() {
            let scan = self.anchor_queue.len().min(16);
            let mut best_idx = 0usize;
            let mut best_key = (false, f64::NEG_INFINITY);
            for i in 0..scan {
                let &(_, aid) = &self.anchor_queue[i];
                let is_ze = self.route.anchors[aid].kind.is_zone_entry();
                let score = self.anchor_states[aid].bandit_score(is_ze);
                if (is_ze, score) > best_key {
                    best_key = (is_ze, score);
                    best_idx = i;
                }
            }
            let item = self.anchor_queue.remove(best_idx)?;
            self.anchor_seen.remove(&item);
            let (_, aid) = item;
            if !self.route.anchors[aid].kind.is_zone_entry() {
                let keep_p = self.anchor_states[aid].soft_keep_prob();
                if keep_p < 1.0 && !rng.random_bool(keep_p) {
                    self.prop.cooled_skips += 1;
                    continue;
                }
            }
            return Some(item);
        }
        None
    }

    /// Records the empirical outcome of attempting a suffix cascade from `aid`.
    pub fn record_anchor_outcome(&mut self, aid: usize, survived: bool, frames_saved: i64, sim_frames: u64) {
        if let Some(st) = self.anchor_states.get_mut(aid) {
            st.tries += 1;
            st.sim_frames += sim_frames;
            if survived {
                st.survivals += 1;
                st.frames_saved += frames_saved.max(0);
            }
        }
    }

    pub fn anchor_queue_len(&self) -> usize {
        self.anchor_queue.len()
    }

    /// Cell `i` was replaced by a faster state.
    pub fn note(&mut self, i: u32) {
        if self.imp.len() <= i as usize {
            self.imp.resize(i as usize + 1, 0);
        }
        self.imp[i as usize] = self.imp[i as usize].saturating_add(1);
        self.recent.retain(|&c| c != i);
        if self.recent.len() == RECENT {
            self.recent.pop_front();
        }
        self.recent.push_back(i);
    }

    pub fn push(&mut self, cell: u32, child: u32) {
        if !self.seen.insert((cell, child)) {
            return;
        }
        if self.queue.len() >= PROP_CAP {
            self.seen.remove(&(cell, child));
            self.prop.dropped += 1;
            return;
        }
        self.queue.push_back((cell, child));
        self.prop.queued += 1;
    }

    pub fn pop(&mut self) -> Option<(u32, u32)> {
        let g = self.queue.pop_front()?;
        self.seen.remove(&g);
        Some(g)
    }

    pub fn queue_len(&self) -> (usize, usize) {
        (self.queue.len(), self.seen.len())
    }

    /// Frames the best cell with route state `t`'s key is ahead of the route
    /// there (0 without one).
    pub fn lead(&self, a: &Archive, t: usize) -> i64 {
        let r = &self.route;
        let first = r.index_of(&r.pts[t].key).unwrap_or(t);
        find_route_cell(a, &r.pts[t]).map_or(0, |i| (r.pts[first].frame as i64 - a.cells[i].frames as i64).max(0))
    }

    /// How much of the lead at route state `t` is lost by [`GAP`] frames
    /// later: where a saving stopped carrying downstream.
    pub fn gap(&self, a: &Archive, t: usize) -> i64 {
        self.lead(a, t) - self.lead(a, (t + GAP).min(self.route.pts.len() - 1))
    }

    /// `--select route`: the base cell of an expansion.
    /// - 1/2: the route state with the largest [`Speed::gap`] of 4 drawn
    ///   uniformly from the route's start to its end (the first of equals),
    ///   and the cell holding its key: uniform while nothing is saved, then
    ///   biased to where a saving stops propagating (the time that could
    ///   still be saved downstream);
    /// - 1/4: one of the 64 most recently improved cells (an improvement
    ///   opens new savings right after it);
    /// - 1/4 (and when the above has no cell): any cell, uniformly (with a
    ///   corridor, every cell is a corridor cell).
    ///
    /// Deterministic: draws only from the run's rng.
    pub fn select(&self, a: &Archive, rng: &mut impl Rng, from_frame: u32, to_frame: u32) -> Option<usize> {
        let in_win = |f| a.in_search_window(f, from_frame, to_frame);
        if self.route.guide_mode {
            let r: f64 = rng.random();
            if r < 0.55 {
                // Human-guide tracking: score archive cells closest to & furthest along
                // the human path, favoring faster JP frames and less-visited frontier cells!
                let wpool = a.window_pool();
                let mut best: Option<(f64, usize)> = None;
                for _ in 0..24 {
                    let c = match wpool {
                        Some(p) => p[rng.random_range(0..p.len())] as usize,
                        None => rng.random_range(0..a.cells.len()),
                    };
                    let cell = &a.cells[c];
                    if cell.busy || !in_win(cell.frames) || self.dominated(a, cell) {
                        continue;
                    }
                    if let Some((t, d)) = self.route.guide_anchor(a, cell) {
                        let score = 0.35 * (t as f64)
                            - 0.015 * (d as f64)
                            - 2.0 * (cell.visits as f64)
                            - 0.02 * (cell.frames.saturating_sub(from_frame.max(a.trial_from)) as f64);
                        if best.is_none_or(|(bs, _)| score > bs) {
                            best = Some((score, c));
                        }
                    }
                }
                if let Some((_, c)) = best {
                    return Some(c);
                }
                // v126: O(1) bounded reservoir probe (never scan 100k+ cells linearly!).
                let total = wpool.map_or(a.cells.len(), |p| p.len());
                let stride = (total / 512).max(1);
                let start = if total > 0 { rng.random_range(0..total) } else { 0 };
                let mut pool: Vec<usize> = Vec::with_capacity(24);
                let mut seen = 0usize;
                for step in 0..total.min(512) {
                    let idx = (start + step * stride) % total;
                    let i = wpool.map_or(idx, |p| p[idx] as usize);
                    let cell = &a.cells[i];
                    if cell.busy || !in_win(cell.frames) || self.dominated(a, cell) {
                        continue;
                    }
                    seen += 1;
                    if pool.len() < 24 {
                        pool.push(i);
                    } else {
                        let slot = rng.random_range(0..seen);
                        if slot < 24 {
                            pool[slot] = i;
                        }
                    }
                }
                for c in pool {
                    let cell = &a.cells[c];
                    if let Some((t, d)) = self.route.guide_anchor(a, cell) {
                        let score = 0.35 * (t as f64)
                            - 0.015 * (d as f64)
                            - 2.0 * (cell.visits as f64)
                            - 0.02 * (cell.frames.saturating_sub(from_frame.max(a.trial_from)) as f64);
                        if best.is_none_or(|(bs, _)| score > bs) {
                            best = Some((score, c));
                        }
                    }
                }
                if let Some((_, c)) = best {
                    return Some(c);
                }
            } else if r < 0.75 && !self.recent.is_empty() {
                for _ in 0..12 {
                    let c = self.recent[rng.random_range(0..self.recent.len())] as usize;
                    if in_win(a.cells[c].frames) && !a.cells[c].busy && !self.dominated(a, &a.cells[c]) {
                        return Some(c);
                    }
                }
            } else if r < 0.90 {
                let mut active_groups: Vec<usize> = Vec::new();
                for (gi, g) in a.groups.iter().enumerate() {
                    if g.cells.is_empty() || g.lanes.len() <= 1 {
                        continue;
                    }
                    if g.lanes.iter().any(|l| l.sub_prog > 0) {
                        active_groups.push(gi);
                    }
                }
                if !active_groups.is_empty() {
                    let gi = active_groups[rng.random_range(0..active_groups.len())];
                    let g = &a.groups[gi];
                    let prog_lanes: Vec<usize> = g
                        .lanes
                        .iter()
                        .enumerate()
                        .filter(|(_, l)| l.sub_prog > 0 && !l.cells.is_empty())
                        .map(|(li, _)| li)
                        .collect();
                    if !prog_lanes.is_empty() {
                        // v129: Lens-level Thompson sampling across progress lanes + Cell Thompson inside!
                        let li = thompson_lane(&g.lanes, &prog_lanes, rng).unwrap();
                        let lane = &g.lanes[li];
                        let mut best: Option<(f32, usize)> = None;
                        for _ in 0..12 {
                            let cid = lane.cells[rng.random_range(0..lane.cells.len())] as usize;
                            let cell = &a.cells[cid];
                            if !cell.busy && in_win(cell.frames) && !self.dominated(a, cell) {
                                let sc = cell.sample(rng);
                                if best.is_none_or(|(bs, _)| sc > bs) {
                                    best = Some((sc, cid));
                                }
                            }
                        }
                        if let Some((_, cid)) = best {
                            return Some(cid);
                        }
                    }
                }
            }
            return self.select_in_window(a, rng, from_frame, to_frame);
        }
        let hi = if to_frame > 0 { (to_frame as usize).min(self.route.pts.len()) } else { self.route.pts.len() };
        let lo = self.route.start.max(from_frame as usize).min(hi.saturating_sub(1));
        let r: f64 = rng.random();
        if r < 0.5 && lo < hi {
            let mut best: Option<(f64, usize)> = None;
            for _ in 0..12 {
                let t = rng.random_range(lo..hi);
                if let Some(i) = find_route_cell(a, &self.route.pts[t])
                    && in_win(a.cells[i].frames)
                    && !self.dominated(a, &a.cells[i])
                {
                    // v129: Weight route urgency by Thompson sample so 0-3% Decile-0 dead
                    // route cells stop burning 25% of expansions!
                    let urgency = (self.gap(a, t) as f64 + 1.5 * self.route.dawdle.get(t).copied().unwrap_or(0.0) as f64).max(0.0) + 1.0;
                    let score = urgency * (a.cells[i].sample(rng) as f64);
                    if best.is_none_or(|(bs, _)| score > bs) {
                        best = Some((score, i));
                    }
                }
            }
            if let Some((_, i)) = best {
                return Some(i);
            }
        } else if r < 0.75 && !self.recent.is_empty() {
            // v129: Thompson-select best of 8 recent cells instead of 1st uniform draw.
            let mut best: Option<(f32, usize)> = None;
            for _ in 0..12 {
                let c = self.recent[rng.random_range(0..self.recent.len())] as usize;
                if in_win(a.cells[c].frames) && !a.cells[c].busy && !self.dominated(a, &a.cells[c]) {
                    let sc = a.cells[c].sample(rng);
                    if best.is_none_or(|(bs, _)| sc > bs) {
                        best = Some((sc, c));
                    }
                }
            }
            if let Some((_, c)) = best {
                return Some(c);
            }
        } else if r < 0.90 {
            // Focus on high-progress Milestone Lanes (Boss HP, Whomp King,
            // Big Bully, Key/Grand Star spawned, Red Coins, NearStar, MIPS)
            // inside the active window using Lens-level + Cell Thompson Sampling!
            let mut active_groups: Vec<usize> = Vec::new();
            for (gi, g) in a.groups.iter().enumerate() {
                if g.cells.is_empty() || g.lanes.len() <= 1 {
                    continue;
                }
                if g.lanes.iter().any(|l| l.sub_prog > 0) {
                    active_groups.push(gi);
                }
            }
            if !active_groups.is_empty() {
                let gi = active_groups[rng.random_range(0..active_groups.len())];
                let g = &a.groups[gi];
                let prog_lanes: Vec<usize> = g
                    .lanes
                    .iter()
                    .enumerate()
                    .filter(|(_, l)| l.sub_prog > 0 && !l.cells.is_empty())
                    .map(|(li, _)| li)
                    .collect();
                if !prog_lanes.is_empty() {
                    let li = thompson_lane(&g.lanes, &prog_lanes, rng).unwrap();
                    let lane = &g.lanes[li];
                    let mut best: Option<(f32, usize)> = None;
                    for _ in 0..12 {
                        let cid = lane.cells[rng.random_range(0..lane.cells.len())] as usize;
                        let cell = &a.cells[cid];
                        if !cell.busy && in_win(cell.frames) && !self.dominated(a, cell) {
                            let sc = cell.sample(rng);
                            if best.is_none_or(|(bs, _)| sc > bs) {
                                best = Some((sc, cid));
                            }
                        }
                    }
                    if let Some((_, cid)) = best {
                        return Some(cid);
                    }
                }
            }
        }
        self.select_in_window(a, rng, from_frame, to_frame)
    }

    fn select_in_window(&self, a: &Archive, rng: &mut impl Rng, from: u32, to: u32) -> Option<usize> {
        let eligible = |c: &Cell| a.in_search_window(c.frames, from, to) && !self.dominated(a, c);
        let wpool = a.window_pool();
        let mut busy = None;
        // v129: Draw up to 16 eligible non-busy cells and pick highest Thompson sample
        // instead of returning the very first uniform random cell!
        let mut best: Option<(f32, usize)> = None;
        let mut found = 0usize;
        for _ in 0..64 {
            let i = match wpool {
                Some(p) => p[rng.random_range(0..p.len())] as usize,
                None => rng.random_range(0..a.cells.len()),
            };
            let c = &a.cells[i];
            if eligible(c) {
                if !c.busy {
                    let sc = c.sample(rng);
                    if best.is_none_or(|(bs, _)| sc > bs) {
                        best = Some((sc, i));
                    }
                    found += 1;
                    if found >= 16 {
                        break;
                    }
                } else if busy.is_none() {
                    busy = Some(i);
                }
            }
        }
        if let Some((_, i)) = best {
            return Some(i);
        }
        // v126: O(1) bounded strided probe (512 cells max) instead of O(N) full-archive scan!
        // Only fall back to full scan on tiny archives (`<= 1024` cells, e.g. unit tests).
        let total = wpool.map_or(a.cells.len(), |p| p.len());
        if total == 0 {
            return busy;
        }
        let mut pick: Option<usize> = None;
        let mut count = 0usize;
        let mut busy_pick = busy;
        let mut busy_count = usize::from(busy.is_some());
        if total <= 1024 {
            for idx in 0..total {
                let i = wpool.map_or(idx, |p| p[idx] as usize);
                let c = &a.cells[i];
                if !eligible(c) {
                    continue;
                }
                if !c.busy {
                    count += 1;
                    if rng.random_range(0..count) == 0 {
                        pick = Some(i);
                    }
                } else {
                    busy_count += 1;
                    if rng.random_range(0..busy_count) == 0 {
                        busy_pick = Some(i);
                    }
                }
            }
        } else {
            let start = rng.random_range(0..total);
            let stride = (total / 512).max(1);
            for step in 0..512 {
                let idx = (start + step * stride) % total;
                let i = wpool.map_or(idx, |p| p[idx] as usize);
                let c = &a.cells[i];
                if !eligible(c) {
                    continue;
                }
                if !c.busy {
                    count += 1;
                    if rng.random_range(0..count) == 0 {
                        pick = Some(i);
                    }
                } else {
                    busy_count += 1;
                    if rng.random_range(0..busy_count) == 0 {
                        busy_pick = Some(i);
                    }
                }
            }
        }
        pick.or(busy_pick)
    }

    /// Always-on exploration selector inside speedup (`--speed-explore`):
    /// - 50%: picks the least-visited non-dominated cell in the active window
    ///   (strongly preferring off-route frontier cells so newly discovered
    ///   alternative topologies keep growing instead of snapping back to the
    ///   old route).
    /// - 50%: picks an early/high-dawdle stage cell in the active window so
    ///   convoluted/loopy stages automatically spawn fresh alternative branches
    ///   without comparing against any external reference run.
    pub fn select_explore(&self, a: &Archive, rng: &mut impl Rng, from_frame: u32, to_frame: u32) -> Option<usize> {
        let in_win = |f| a.in_search_window(f, from_frame, to_frame);
        let wpool = a.window_pool();
        if self.route.guide_mode {
            // v129: Thompson + bounded novelty + guide proximity (replaces raw visits
            // minimization, which chased 0-3% Decile-0 dead cells ahead of hot frontiers!).
            let mut best: Option<(f64, usize)> = None;
            for _ in 0..24 {
                let c = match wpool {
                    Some(p) => p[rng.random_range(0..p.len())] as usize,
                    None => rng.random_range(0..a.cells.len()),
                };
                let cell = &a.cells[c];
                if cell.busy || !in_win(cell.frames) || self.dominated(a, cell) {
                    continue;
                }
                let near_bonus = self.route.guide_anchor(a, cell).map_or(0.0, |(_, d)| 0.12 * (1.0 - (d as f64 / 1500.0).min(1.0)));
                let novelty = 0.25 / (1.0 + cell.visits as f64);
                let score = cell.sample(rng) as f64 + novelty + near_bonus;
                if best.is_none_or(|(bs, _)| score > bs) {
                    best = Some((score, c));
                }
            }
            if let Some((_, c)) = best {
                return Some(c);
            }
            return self.select(a, rng, from_frame, to_frame);
        }
        let hi = if to_frame > 0 { (to_frame as usize).min(self.route.pts.len()) } else { self.route.pts.len() };
        let lo = self.route.start.max(from_frame as usize).min(hi.saturating_sub(1));
        if rng.random_bool(0.5) {
            // v129: Off-route Thompson + bounded novelty (stops anti-Thompson visits min!).
            let mut best: Option<(f64, usize)> = None;
            for _ in 0..24 {
                let c = match wpool {
                    Some(p) => p[rng.random_range(0..p.len())] as usize,
                    None => rng.random_range(0..a.cells.len()),
                };
                let cell = &a.cells[c];
                if cell.busy || !in_win(cell.frames) || self.dominated(a, cell) {
                    continue;
                }
                let on_route = self.route.index_of(&cell.key).is_some();
                let novelty = 0.25 / (1.0 + cell.visits as f64);
                let score = cell.sample(rng) as f64 + novelty + if on_route { 0.0 } else { 0.15 };
                if best.is_none_or(|(bs, _)| score > bs) {
                    best = Some((score, c));
                }
            }
            if let Some((_, c)) = best {
                return Some(c);
            }
        }
        // High-dawdle / stage-entry anchor weighted by Thompson sample.
        if lo < hi {
            let mut best: Option<(f64, usize)> = None;
            for _ in 0..12 {
                let t = rng.random_range(lo..hi);
                if let Some(i) = a.find(&self.route.pts[t].key)
                    && !a.cells[i].busy
                    && in_win(a.cells[i].frames)
                    && !self.dominated(a, &a.cells[i])
                {
                    let dw = self.route.dawdle.get(t).copied().unwrap_or(0.0) as f64;
                    let score = (dw.max(0.0) + 1.0) * (a.cells[i].sample(rng) as f64);
                    if best.is_none_or(|(bs, _)| score > bs) {
                        best = Some((score, i));
                    }
                }
            }
            if let Some((_, i)) = best {
                return Some(i);
            }
        }
        self.select(a, rng, from_frame, to_frame)
    }

    /// Macro-diversity frontier selector for solved-regime stall escape:
    /// strongly prefers non-incumbent (`route.index_of(&cell.key).is_none()`)
    /// cells weighted by Thompson sample + bounded novelty.
    pub fn select_macro_escape(&self, a: &Archive, rng: &mut impl Rng, from_frame: u32, to_frame: u32) -> Option<usize> {
        let in_win = |f| a.in_search_window(f, from_frame, to_frame);
        let wpool = a.window_pool();
        let mut best: Option<(f64, usize)> = None;
        for _ in 0..32 {
            let c = match wpool {
                Some(p) => p[rng.random_range(0..p.len())] as usize,
                None => rng.random_range(0..a.cells.len()),
            };
            let cell = &a.cells[c];
            if cell.busy || !in_win(cell.frames) || self.dominated(a, cell) {
                continue;
            }
            let on_route = self.route.index_of(&cell.key).is_some();
            let novelty = 0.20 / (1.0 + cell.visits as f64);
            let score = cell.sample(rng) as f64 + novelty + if on_route { 0.0 } else { 0.25 };
            if best.is_none_or(|(bs, _)| score > bs) {
                best = Some((score, c));
            }
        }
        best.map(|(_, c)| c).or_else(|| self.select_explore(a, rng, from_frame, to_frame))
    }

    /// The fewest frames of a cell that reached milestone `m`, and that cell.
    pub fn best(&self, a: &Archive, m: &Milestone) -> Option<(u32, usize)> {
        (a.cells.iter().enumerate())
            .filter(|(_, c)| {
                let (keys, stars) = progress(c);
                let ddd = key_ddd_sub(&c.key);
                if ddd < m.ddd_sub {
                    return false;
                }
                match m.kind {
                    MKind::Stars(n) => stars.is_some_and(|s| s >= n),
                    MKind::Keys(n) => keys.is_some_and(|k| k >= n),
                    MKind::Zone(z, s, k) => a.nodes[c.node as usize].zone == z && stars == Some(s) && keys == Some(k),
                }
            })
            .map(|(i, c)| (c.frames, i))
            .min()
    }

    /// Compute `human_path_adherence` diagnostic over active archive cells when
    /// tracking an external `--guide-m64` human path.
    pub fn human_adherence(&self, a: &Archive, from_frame: u32, to_frame: u32) -> HumanAdherence {
        let mut h = HumanAdherence {
            guide_from: self.route.guide_from,
            guide_to: self.route.guide_to,
            ..Default::default()
        };
        if !self.route.guide_mode || self.route.pts.is_empty() || a.cells.is_empty() {
            return h;
        }
        let stride = (a.cells.len() / 4096).max(1);
        let mut dists: Vec<f32> = Vec::new();
        let mut max_hf_near = 0u32;
        let mut max_hf_any = 0u32;
        let eligible = |c: &&Cell| !c.busy && !c.dominated && a.in_search_window(c.frames, from_frame, to_frame);
        for c in a.cells.chunks(stride).filter_map(|chunk| chunk.iter().find(eligible)) {
            h.total_cells += 1;
            if let Some((t, d)) = self.route.guide_anchor(a, c) {
                h.matched_cells += 1;
                dists.push(d);
                let hf = self.route.pts[t].frame;
                max_hf_any = max_hf_any.max(hf);
                if d <= 500.0 {
                    h.within_500u += 1;
                    max_hf_near = max_hf_near.max(hf);
                }
            }
        }
        if !dists.is_empty() {
            dists.sort_unstable_by(|x, y| x.total_cmp(y));
            h.median_dist = dists[dists.len() / 2] as f64;
            h.pct_within_500u = 100.0 * (h.within_500u as f64) / (dists.len() as f64);
            h.max_human_frame = if max_hf_near > 0 { max_hf_near } else { max_hf_any };
        }
        h
    }

    /// The milestone table and totals for stats.json.
    pub fn json(&self, a: &Archive, frames: u64, cfg: &crate::speed::SpeedConfig) -> Value {
        let r = &self.route;
        let ms: Vec<Value> = (r.milestones.iter())
            .map(|m| {
                let b = self.best(a, m).map(|b| b.0);
                json!({"name": m.name, "route_frame": m.frame, "best_frame": b, "saved_frames": b.map(|b| m.frame as i64 - b as i64)})
            })
            .collect();
        let fin = r.milestones.last().and_then(|m| Some((m.frame, self.best(a, m)?.0)));
        let saved_sum: i64 = (r.milestones.iter()).filter_map(|m| Some(m.frame as i64 - self.best(a, m)?.0 as i64)).sum();
        // Route keys whose cell now holds a faster state than the route's.
        let (mut n, mut faster, mut saved) = (0u64, 0u64, 0i64);
        for (k, &t) in &r.by_key {
            if (t as usize) < r.start {
                continue;
            }
            n += 1;
            if let Some(i) = a.find(k)
                && a.cells[i].frames < r.pts[t as usize].frame
            {
                faster += 1;
                saved += (r.pts[t as usize].frame - a.cells[i].frames) as i64;
            }
        }
        let p = &self.prop;
        let zone_cnt = r.anchors.iter().filter(|an| an.kind.is_zone_entry()).count();
        let soft_cnt = r.anchors.len().saturating_sub(zone_cnt);
        let mut active_anchors: Vec<usize> = self
            .anchor_states
            .iter()
            .enumerate()
            .filter(|(_, s)| s.tries > 0)
            .map(|(i, _)| i)
            .collect();
        active_anchors.sort_by(|&a_i, &b_i| {
            let sa = &self.anchor_states[a_i];
            let sb = &self.anchor_states[b_i];
            sb.frames_saved.cmp(&sa.frames_saved).then(sb.tries.cmp(&sa.tries))
        });
        let top_anchors: Vec<Value> = active_anchors
            .into_iter()
            .take(32)
            .map(|i| {
                let an = &r.anchors[i];
                let st = &self.anchor_states[i];
                let kind = match an.kind {
                    AnchorKind::ZoneEntry => "zone_entry",
                    AnchorKind::SoftLens { .. } => "soft_lens",
                };
                json!({
                    "id": i,
                    "name": an.name,
                    "kind": kind,
                    "zone": format!("{}.{}", an.zone / 256, an.zone % 256),
                    "route_frame": r.pts[an.idx].frame,
                    "best_frame": st.best_frame,
                    "tries": st.tries,
                    "survivals": st.survivals,
                    "frames_saved": st.frames_saved,
                    "sim_frames": st.sim_frames,
                    "cooled": !an.kind.is_zone_entry() && st.soft_keep_prob() < 1.0,
                })
            })
            .collect();
        let adh = if r.guide_mode {
            let h = self.human_adherence(a, cfg.from_frame, cfg.to_frame);
            Some(json!({
                "guide_from": h.guide_from,
                "guide_to": h.guide_to,
                "total_cells": h.total_cells,
                "matched_cells": h.matched_cells,
                "within_500u": h.within_500u,
                "within_500u_pct": (h.pct_within_500u * 10.0).round() / 10.0,
                "median_dist": (h.median_dist * 10.0).round() / 10.0,
                "max_human_frame": h.max_human_frame,
                "grafts_tried": p.guide_grafts_tried,
                "grafts_hit": p.guide_grafts_hit,
                "graft_max_span": p.guide_graft_max_span,
                "graft_cells": p.guide_graft_cells,
            }))
        } else {
            None
        };
        let prop_json = json!({
            "queued": p.queued,
            "dropped": p.dropped,
            "tried": p.tried,
            "frames": p.frames,
            "improved": p.improved,
            "added": p.added,
            "cooled_skips": p.cooled_skips,
            "soft_bridges": p.soft_bridges,
            "guide_grafts_tried": p.guide_grafts_tried,
            "guide_grafts_hit": p.guide_grafts_hit,
            "guide_graft_max_span": p.guide_graft_max_span,
            "guide_graft_cells": p.guide_graft_cells,
            "pose_props_tried": p.pose_props_tried,
            "pose_props_hit": p.pose_props_hit,
            "inverse_rejoins_tried": p.inverse_rejoins_tried,
            "inverse_rejoins_hit": p.inverse_rejoins_hit,
            "inverse_prop_tried": p.inverse_prop_tried,
            "inverse_prop_hit": p.inverse_prop_hit,
            "inverse_prop_max_span": p.inverse_prop_max_span,
            "dominance_cutoffs": p.dominance_cutoffs,
            "queue": self.queue.len(),
            "seen": self.seen.len(),
        });
        json!({
            "pipe": r.source, "node": r.node, "route_frames": r.inputs.len(), "route_start": r.start,
            "guide_mode": r.guide_mode, "guide_from": r.guide_from, "guide_to": r.guide_to,
            "human_path_adherence": adh,
            "corridor": cfg.corridor, "select": if cfg.select_route { "route" } else { "default" }, "ga_target": if cfg.ga_route { "route" } else { "registry" },
            "ga_seed": cfg.ga_seed, "prop_share": cfg.prop,
            "milestones": ms,
            "final": r.milestones.last().map(|m| m.name.clone()),
            "saved_frames": fin.map(|f| f.0 as i64 - f.1 as i64), "saved_s": fin.map(|f| (f.0 as f64 - f.1 as f64) / 30.0),
            "saved_s_sum": saved_sum as f64 / 30.0,
            "route_keys": n, "route_keys_faster": faster, "route_keys_saved_frames": saved,
            "improvements_per_mframe": if frames == 0 { 0.0 } else { a.replaced as f64 * 1e6 / frames as f64 },
            "prop": prop_json,
            "anchors": {
                "total": r.anchors.len(),
                "zone_entries": zone_cnt,
                "soft_lenss": soft_cnt,
                "queue": self.anchor_queue.len(),
                "top": top_anchors,
            },
        })
    }

    /// One log line: milestones' saved frames (or human-guide adherence summary).
    pub fn line(&self, a: &Archive) -> String {
        let p = &self.prop;
        let mut out = if self.route.guide_mode {
            let h = self.human_adherence(a, 0, 0);
            format!(
                "guide[{}..{}] adhere={:.1}% med={:.0}u max_hf={}/{} grafts={}/{}(max={}f,+{})",
                h.guide_from,
                h.guide_to,
                h.pct_within_500u,
                h.median_dist,
                h.max_human_frame,
                h.guide_to,
                p.guide_grafts_hit,
                p.guide_grafts_tried,
                p.guide_graft_max_span,
                p.guide_graft_cells,
            )
        } else {
            (self.route.milestones.iter())
                .filter(|m| !matches!(m.kind, MKind::Zone(..)))
                .map(|m| format!("{}:{}", m.name, self.best(a, m).map_or("-".into(), |b| format!("{}({:+})", b.0, m.frame as i64 - b.0 as i64))))
                .collect::<Vec<_>>()
                .join(" ")
        };
        if p.inverse_rejoins_tried > 0 || p.inverse_prop_tried > 0 || p.dominance_cutoffs > 0 {
            if !out.is_empty() {
                out.push(' ');
            }
            out.push_str(&format!(
                "inv_rejoin={}/{} inv_prop={}/{}(max={}f) dom_cut={}",
                p.inverse_rejoins_hit,
                p.inverse_rejoins_tried,
                p.inverse_prop_hit,
                p.inverse_prop_tried,
                p.inverse_prop_max_span,
                p.dominance_cutoffs,
            ));
        }
        out
    }

    /// Last controllable frame index of the route (skips trailing unskippable
    /// Ending/Credits cutscenes so auto-focus windows spend 100% of compute on
    /// active gameplay).
    pub fn active_end(&self) -> usize {
        self.route
            .dawdle
            .iter()
            .rposition(|&d| d > 0.0)
            .map(|i| (i + 120).min(self.route.pts.len().saturating_sub(1)))
            .unwrap_or_else(|| self.route.pts.len().saturating_sub(1))
    }

    /// Partition `[route.start .. active_end]` into overlapping ~8,000f active
    /// focus windows scored by total controllable dawdle (highest fat first),
    /// for 100% hands-off Full-Auto Speedup!
    pub fn auto_windows(&self) -> Vec<(u32, u32, f32)> {
        let lo = self.route.start;
        let hi = self.active_end();
        if hi <= lo + 2000 {
            return vec![(lo as u32, hi as u32, 1.0)];
        }
        let span = 8000usize;
        let step = 6000usize;
        let mut wins = Vec::new();
        let mut s = lo;
        while s < hi {
            let e = (s + span).min(hi);
            let dawdle_sum: f32 = self.route.dawdle[s..=e].iter().sum();
            wins.push((s as u32, e as u32, dawdle_sum));
            if e >= hi {
                break;
            }
            s += step;
        }
        wins.sort_by(|a, b| b.2.total_cmp(&a.2));
        wins
    }

    /// Best `(frames, cell)` reaching the route's final milestone.
    pub fn final_best(&self, a: &Archive) -> Option<(u32, usize)> {
        self.route.milestones.last().and_then(|m| self.best(a, m))
    }

    /// Furthest active (pre-credits) milestone that leads the current full-run
    /// saving (`final_saved`) by at least `min_save` frames: returns
    /// `(name, route_frame, best_frame, extra_lead, cell)`.
    pub fn best_lead_milestone(&self, a: &Archive, final_saved: i64, min_save: i64) -> Option<(String, u32, u32, i64, usize)> {
        let n = self.route.milestones.len();
        if n <= 1 {
            return None;
        }
        let active_end = self.active_end() as u32;
        for m in self.route.milestones[..n - 1].iter().rev() {
            if m.frame > active_end {
                continue;
            }
            if let Some((bf, cell)) = self.best(a, m) {
                let saved = m.frame as i64 - bf as i64;
                let extra = saved - final_saved;
                if extra >= min_save && bf < active_end {
                    return Some((m.name.clone(), m.frame, bf, extra, cell));
                }
            }
        }
        None
    }
}

/// Writes `inputs` as a standard Mupen64 `.m64` movie file (0x400-byte SM64
/// header of the running version + 4-byte big-endian button + stick frames),
/// delegating to [`crate::archive::write_m64_pads`].
pub fn write_m64(path: &str, inputs: &[GamePad]) -> Result<()> {
    crate::archive::write_m64_pads(path, inputs)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn reach_route_tapers_only_after_costly_unproductive_trials() {
        use crate::ga::KindStats;
        let probability = |tried, frames, improved, added, peer_improved| {
            reach_route_probability(&crate::directive_bandit::KindMap::from([
                ("Speed::ReachRoute", KindStats { tried, frames, improved, added, ..Default::default() }),
                ("Coins::Reach100", KindStats {
                    tried: 100, frames: 1_000_000 - frames, improved: peer_improved, ..Default::default()
                }),
            ]))
        };
        assert_eq!(probability(39, 800_000, 0, 0, 20), 1.0);
        assert_eq!(probability(40, 350_000, 0, 0, 20), 1.0);
        assert!((probability(40, 400_000, 0, 0, 20) - 0.6).abs() < 1e-9);
        assert_eq!(probability(40, 800_000, 48, 0, 20), 0.2);
        assert_eq!(probability(40, 800_000, 48, 100, 20), 1.0);
        assert_eq!(probability(40, 800_000, 80, 0, 60), 0.2);
        assert_eq!(probability(40, 800_000, 160, 0, 60), 1.0);
    }
    use crate::testutil::st;

    const ROOT: &str = r#"{"kind": "Root", "params": {"grid_log2": 10}}"#;

    /// Frame `f`, at x = `x` in castle grounds (16.1) or BoB (9.1), with `stars`.
    fn at(f: u32, x: f32, level: u16, stars: i16) -> St {
        let mut s = st([x, 0.0, 0.0], 0.0, level, 1, 0);
        (s.frame, s.stars) = (f, stars);
        s
    }

    #[test]
    fn prop_budget_bounds_unlimited_freewheel_spans() {
        // `PROP_HOP_MAX_SPAN` is `usize::MAX` (v85 unlimited freewheeling): the
        // per-pass frame budget is the only deterministic bound on a hop that
        // spans an entire 120-star route, so it must always drain to zero.
        let route_span = 128_000usize;
        let mut budget = PropBudget::new(PROP_CALL_FRAME_BUDGET);
        let mut advanced = 0usize;
        let mut r_idx = 0usize;
        while r_idx < route_span && budget.spend(1) {
            r_idx += 1;
            advanced += 1;
        }
        assert_eq!(advanced as u64, PROP_CALL_FRAME_BUDGET, "must stop exactly at the budget");
        assert!(budget.exhausted());
        assert!(r_idx < route_span, "the budget must cut a full-route hop short");
    }

    #[test]
    fn prop_budget_never_overspends() {
        let mut b = PropBudget::new(10);
        assert!(b.spend(4));
        assert_eq!(b.remaining(), 6);
        assert!(!b.spend(7));
        assert_eq!(b.remaining(), 0);
        assert!(b.exhausted());
        assert!(!b.spend(1));
        // A zero budget stops before any work.
        let mut z = PropBudget::new(0);
        assert!(!z.spend(1));
    }

    #[test]
    fn a_run_that_stops_at_the_fights_entry_is_not_a_completion() {
        // Walk in the grounds, enter Bowser's arena (level 34) at 120 stars, fight.
        let mut sts: Vec<St> = (1..=10).map(|f| at(f, 0.0, 16, 120)).collect();
        sts.extend((11..=40).map(|f| at(f, 0.0, 34, 120)));
        assert_eq!(grand_star_frame(&sts), None, "entry to the fight is not the end");
        // The Grand Star grabbed at frame 41: that is the end, and only that frame.
        let mut gs = at(41, 0.0, 34, 120);
        gs.action = ACT_JUMBO_STAR_CUTSCENE;
        sts.push(gs.clone());
        sts.extend((42..=60).map(|f| at(f, 0.0, 16, 120)));
        assert_eq!(grand_star_frame(&sts), Some(41));
        // The same action in another level is not it.
        gs.level = 16;
        assert!(!is_grand_star(&gs));
    }

    /// Boot (2 frames, not controllable), 10 frames in the grounds, a BoB
    /// entry, a star at frame 20 in BoB.
    fn route(tree: &Tree) -> Route {
        let mut sts = Vec::new();
        for f in 1..=2 {
            let mut s = at(f, 0.0, 16, 0);
            s.action = 0;
            sts.push(s);
        }
        for f in 3..=12 {
            sts.push(at(f, 100.0 * f as f32, 16, 0));
        }
        for f in 13..=25 {
            sts.push(at(f, 100.0 * (f - 13) as f32, 9, if f >= 20 { 1 } else { 0 }));
        }
        let inputs = vec![GamePad::new(0, 0, 0); sts.len()];
        Route::new("test".into(), 0, inputs, &sts, tree)
    }

    #[test]
    fn route_milestones_start_at_control() {
        let tree = Tree::load(ROOT).unwrap();
        let r = route(&tree);
        assert_eq!(r.start, 2);
        let ms: Vec<(String, u32)> = r.milestones.iter().map(|m| (m.name.clone(), m.frame)).collect();
        assert_eq!(ms, vec![("zone 9.1 (0*)".to_string(), 13), ("star 1".to_string(), 20)]);
        assert_eq!(r.index_of(&tree.key(&at(3, 300.0, 16, 0))), Some(0), "the first state with a key");
    }

    #[test]
    fn route_rollout_and_reach_route_keys_share_the_zone_clock() {
        let tree = Tree::load(r#"{"kind": "Root", "params": {"grid_log2": 14}, "children": [
            {"kind": "Lens", "params": {"center": [0, 0, 0], "radius": 1e6, "grid_log2": 14, "phase_step": 4, "phase_bins": 8}}]}"#).unwrap();
        // Control from frame 3, BoB entered at frame 13: its phase counts from there.
        let r = route(&tree);
        let save = crate::archive::tests::dummy_save();
        let a = Archive::new(&save, &save, vec![(0, 0, 0)], 16 * 256 + 1);
        let meta = crate::search::StartMeta { entry_frames: 0, start_replay: 0, coin_sig: 0, area_mask: 0 };
        let mut phases = HashSet::new();
        let mut rec = crate::search::Recorder::new(16 * 256 + 1, meta);
        for pt in &r.pts {
            let s = at(pt.frame, pt.pos[0], (pt.phase.0 / 256) as u16, pt.phase.1);
            rec.observe(&s, s.frame);
            let key = rec.key(&a, &tree, &s, s.frame);
            let phase = |key: &[Entry]| key.iter().find(|e| (e.0, e.1) == (1, 7)).unwrap().2;
            assert_eq!(phase(&key), phase(&pt.key), "frame {}", s.frame);
            if s.level == 9 {
                phases.insert(phase(&key));
            }
        }
        assert_eq!(phases.len(), 4, "13 frames in BoB: {phases:?}");
        assert_ne!(*tree.key(&at(20, 700.0, 9, 1)), *r.pts[19].key, "setup: the absolute frame is another phase");

        // ReachRoute follows the same clock through a zone change mid-rollout, and from
        // a start that entered its zone off the route's schedule.
        let near = at(22, r.pts[21].pos[0] + DONE_DIST + 1.0, 9, 1);
        let o = ReachRoute::new(&tree, &r, 5, 21, 40);
        let mut mem = Mem::default();
        let (start, entry) = (at(6, 600.0, 16, 0), at(13, 0.0, 9, 0));
        o.eta(&start, &start, &mut mem);
        o.eta(&entry, &start, &mut mem);
        assert!(o.eta(&near, &start, &mut mem).done());
        let o = ReachRoute::new(&tree, &r, 12, 21, 40);
        let start = at(13, 0.0, 9, 0);
        for (entered, done) in [(13, true), (2, false)] {
            let o = ReachRoute::new(&tree, &r, 12, 21, 40).entered_at(entered);
            let mut mem = Mem::default();
            o.eta(&start, &start, &mut mem);
            assert_eq!(o.eta(&near, &start, &mut mem).done(), done, "entered at {entered}");
        }
        assert_eq!(o.zone_frames(&start, &start, &mut Mem::default()), 0, "unset: the anchor's own age");
    }

    #[test]
    fn a_zone_reentered_with_a_star_got_there_is_no_milestone() {
        let tree = Tree::load(ROOT).unwrap();
        // Grounds, BoB, a star in BoB, grounds, BoB again.
        let sts = [at(1, 0.0, 16, 0), at(2, 0.0, 9, 0), at(3, 0.0, 9, 1), at(4, 0.0, 16, 1), at(5, 0.0, 9, 1)];
        let r = Route::new("test".into(), 0, vec![GamePad::new(0, 0, 0); 5], &sts, &tree);
        let ms: Vec<&str> = r.milestones.iter().map(|m| m.name.as_str()).collect();
        assert_eq!(ms, ["zone 9.1 (0*)", "star 1", "zone 16.1 (1*)"]);
    }

    #[test]
    fn corridor_is_distance_within_the_same_phase() {
        let tree = Tree::load(ROOT).unwrap();
        let r = route(&tree);
        let c = Corridor::new(600.0, &r.pts);
        assert!(c.admits(&at(0, 550.0, 16, 0)));
        let mut off = at(0, 500.0, 16, 0);
        off.pos[2] = 590.0;
        assert!(c.admits(&off));
        off.pos[2] = 700.0;
        assert!(!c.admits(&off), "too far from every route state");
        assert!(!c.admits(&at(0, 500.0, 16, 1)), "the route has no grounds state with a star");
        assert!(c.admits(&at(0, 500.0, 9, 1)));
        let mut act = at(0, 500.0, 9, 1);
        act.act = 2;
        assert!(!c.admits(&act), "another act is another phase");
    }

    #[test]
    fn v121_e2e_smoothness_velocity_match_and_long_spans() {
        // Stationary target waypoint -> 0 penalty regardless of arrival velocity.
        assert_eq!(velocity_match_done_frames([0.0, 0.0, 0.0], [5.0, 0.0, 0.0]), 0.0);
        // Moving target (60 u/f along +X): matched or faster arrival -> 0.0 penalty.
        assert_eq!(velocity_match_done_frames([60.0, 0.0, 0.0], [60.0, 0.0, 0.0]), 0.0);
        assert_eq!(velocity_match_done_frames([75.0, 0.0, 0.0], [60.0, 0.0, 0.0]), 0.0);
        // Dead-stopped arrival against 60 u/f downstream route -> +6.0f penalty.
        let stop_pen = velocity_match_done_frames([0.0, 0.0, 0.0], [60.0, 0.0, 0.0]);
        assert!((stop_pen - 6.0).abs() < 1e-6, "stop_pen={stop_pen}");
        // Reversed arrival (-40 u/f vs +60 u/f) -> capped at +8.0f penalty.
        let rev_pen = velocity_match_done_frames([-40.0, 0.0, 0.0], [60.0, 0.0, 0.0]);
        assert_eq!(rev_pen, 8.0);
        // Above the 200 u/f cap the projection still uses the true direction length:
        // 100 u/f towards a 400 u/f target is 100 u/f short of the cap, not on it.
        let pen = |v: [f32; 2], t: [f32; 2]| velocity_match_done_frames([v[0], 0.0, v[1]], [t[0], 0.0, t[1]]);
        assert_eq!(pen([100.0, 0.0], [400.0, 0.0]), 8.0);
        assert!((pen([150.0, 0.0], [400.0, 0.0]) - 5.0).abs() < 1e-6);
        assert_eq!(pen([200.0, 0.0], [400.0, 0.0]), 0.0);
        assert!((pen([90.0, 120.0], [240.0, 320.0]) - pen([150.0, 0.0], [400.0, 0.0])).abs() < 1e-5, "rotation");
        for v in [[0.0, 0.0], [0.0, 300.0], [-400.0, 0.0]] {
            assert_eq!(pen(v, [400.0, 0.0]), 8.0, "stopped, perpendicular or reversed: {v:?}");
        }
        // Half-speed aligned arrival (+30 vs +60) strictly beats dead-stop (+3.0 < +6.0).
        let half_pen = velocity_match_done_frames([30.0, 0.0, 0.0], [60.0, 0.0, 0.0]);
        assert!(half_pen > 0.0 && half_pen < stop_pen);
    }

    #[test]
    fn reach_route_done_lost_and_legs() {
        let tree = Tree::load(ROOT).unwrap();
        let r = route(&tree);
        // Anchor: grounds frame 5 (index 4); target: BoB frame 18 (index 17, x 500).
        let o = ReachRoute::new(&tree, &r, 4, 17, 40);
        let m = &mut Mem::default();
        let s0 = at(5, 500.0, 16, 0);
        // In the grounds: to the route's exit (x 1200, frame 12), then 6 frames.
        let e = o.eta(&s0, &s0, m).frames();
        let expected_e = obrrt_core::regime_eta_frames(&s0, [1200.0, 0.0, 0.0]) + 6.0;
        assert!((e - expected_e).abs() < 1e-6, "got {e}, expected {expected_e}");
        // Strict frame bound only (no velocity-bound Lost): frame 5 < record 13 is still alive,
        // while frame 13 >= record 13 is Lost.
        assert!(matches!(ReachRoute::new(&tree, &r, 4, 17, 13).eta(&s0, &s0, m), Eta::Frames(_)));
        assert_eq!(ReachRoute::new(&tree, &r, 4, 17, 5).eta(&s0, &s0, m), Eta::Lost);
        assert_eq!(o.eta(&at(14, 400.0, 9, 0), &s0, m), Eta::Done, "within 150 units");
        assert_eq!(o.eta(&at(14, 900.0, 9, 0), &s0, m), Eta::Done, "the same key (1024-unit cube)");
        assert!(matches!(o.eta(&at(14, 1100.0, 9, 0), &s0, m), Eta::Frames(_)));
        assert_eq!(o.eta(&at(40, 500.0, 9, 0), &s0, m), Eta::Lost, "not sooner than the record");
        assert_eq!(o.eta(&at(14, 500.0, 9, 1), &s0, m), Eta::Lost, "a phase not on the way");
        assert_eq!(o.steer_target(&s0), Some([1200.0, 0.0, 0.0]));
        assert_eq!(o.ga_budget().unwrap().horizon, 13 + 40);
    }

    #[test]
    fn prop_queue_forgets_dropped_and_taken_pairs() {
        let tree = Tree::load(ROOT).unwrap();
        let mut sp = Speed::new(route(&tree));
        for i in 0..PROP_CAP as u32 + 100 {
            sp.push(1, i);
        }
        sp.push(1, 0);
        assert_eq!(sp.queue_len(), (PROP_CAP, PROP_CAP));
        assert_eq!((sp.prop.queued, sp.prop.dropped), (PROP_CAP as u64, 100));
        assert_eq!(sp.pop(), Some((1, 0)));
        assert_eq!(sp.queue_len(), (PROP_CAP - 1, PROP_CAP - 1));
        sp.push(1, 0);
        assert_eq!(sp.queue_len(), (PROP_CAP, PROP_CAP), "a taken pair may be queued again");
    }

    #[test]
    fn recent_keeps_the_newest_improved_cells() {
        let tree = Tree::load(ROOT).unwrap();
        let mut sp = Speed::new(route(&tree));
        for i in 0..100 {
            sp.note(i % 70);
        }
        assert_eq!(sp.recent.len(), RECENT);
        assert_eq!(sp.recent.back(), Some(&29));
        assert_eq!(sp.imp[5], 2);
    }

    #[test]
    fn reach_route_and_spatial_shortcut_preserve_red_coins() {
        use rand::SeedableRng;

        let tree = Tree::load(ROOT).unwrap();
        // Compact LLL red-coin loop: 200 frames in level 22 area 1 where red_coins
        // increments from 1 -> 6 while Mario stays on a compact 400u puzzle and ends
        // right next to frame 10's position (only 20u away!).
        let mut sts = Vec::new();
        for f in 1..=200u32 {
            let rc = (1 + ((f - 1) / 35)).min(6) as i16;
            let x = if f <= 35 || f >= 180 { 0.0 } else { 400.0 };
            let mut s = at(f, x, 22, 10);
            s.red_coins = rc;
            sts.push(s);
        }
        let inputs = vec![GamePad::new(0, 0, 0); sts.len()];
        let r = Route::new("test-rc".into(), 0, inputs, &sts, &tree);

        // 1. find_spatial_shortcut must NOT bridge from rc=1 (idx 5) across red_coins increments to rc=6 (idx 190).
        let mut rng = SmallRng::seed_from_u64(42);
        for _ in 0..32 {
            let sc = find_spatial_shortcut(&r, 5, r.pts.len() - 1, 0, 0, &mut rng);
            assert!(
                sc.is_none(),
                "spatial shortcut must not cross red_coins changes (got {sc:?})"
            );
        }

        // 2. ReachRoute targeting idx 190 (pos=[0,0,0], rc=6) from idx 5 (rc=1):
        let o = ReachRoute::new(&tree, &r, 5, 190, 220);
        let m = &mut Mem::default();
        let mut s_start = at(6, 0.0, 22, 10);
        s_start.red_coins = 1;
        // Standing right on top of target pos (dist=0 <= DONE_DIST) with rc=1 must NOT be Done!
        let e_low = o.eta(&s_start, &s_start, m);
        assert!(
            matches!(e_low, Eta::Frames(_)),
            "ReachRoute must not return Done when s.red_coins (1) < target_red_coins (6), got {e_low:?}"
        );
        // Reaching target pos with rc=6 IS Done.
        let mut s_done = at(120, 10.0, 22, 10);
        s_done.red_coins = 6;
        assert_eq!(o.eta(&s_done, &s_start, m), Eta::Done);
        // Reaching target pos with extra red coins (rc=7 >= 6) IS also Done.
        let mut s_extra = at(120, 10.0, 22, 10);
        s_extra.red_coins = 7;
        assert_eq!(o.eta(&s_extra, &s_start, m), Eta::Done);
    }

    #[test]
    fn reach_route_and_spatial_shortcut_preserve_coins_and_allow_death_exit() {
        use rand::SeedableRng;

        let tree = Tree::load(ROOT).unwrap();
        let mut sts = Vec::new();
        for f in 1..=200u32 {
            let coins = (10 + ((f - 1) / 4)) as i16; // 10 -> 59 coins
            let x = if f <= 20 || f >= 180 { 0.0 } else { 500.0 };
            let mut s = at(f, x, 9, 20);
            s.course = 1;
            s.coins = coins;
            sts.push(s);
        }
        let inputs = vec![GamePad::new(0, 0, 0); sts.len()];
        let r = Route::new("test-coins".into(), 0, inputs, &sts, &tree);

        // 1. find_spatial_shortcut must NOT jump from 11c (idx 5) to 57c (idx 190) when cell has 11c,
        //    but MAY jump if a duped/faster cell already has >= 60c!
        let mut rng = SmallRng::seed_from_u64(7);
        for _ in 0..32 {
            assert!(find_spatial_shortcut(&r, 5, r.pts.len() - 1, 11, 0, &mut rng).is_none());
        }
        let mut saw_jump = false;
        for _ in 0..32 {
            if find_spatial_shortcut(&r, 5, r.pts.len() - 1, 60, 0, &mut rng).is_some() {
                saw_jump = true;
                break;
            }
        }
        assert!(saw_jump, "duped/surplus coin cell must be allowed to take spatial shortcut");

        // 2. ReachRoute targeting idx 190 (pos=[0,0,0], coins=57):
        let o = ReachRoute::new(&tree, &r, 5, 190, 220);
        let m = &mut Mem::default();
        let mut start = at(6, 0.0, 9, 20);
        start.course = 1;
        start.coins = 11;
        // Standing on target with only 20c (< 57c) is NOT Done.
        let mut low_c = at(100, 0.0, 9, 20);
        low_c.course = 1;
        low_c.coins = 20;
        assert!(!o.eta(&low_c, &start, m).done());
        // Reaching target with 57c or 70c (coin substitution / dupe) IS Done.
        let mut ok_c = low_c.clone();
        ok_c.coins = 57;
        assert_eq!(o.eta(&ok_c, &start, m), Eta::Done);
        ok_c.coins = 70;
        assert_eq!(o.eta(&ok_c, &start, m), Eta::Done);
        // Once 100c star (bit 6) is owned, coin count no longer blocks Done.
        let mut done_100c = low_c.clone();
        done_100c.course_stars[0] |= 1 << 6;
        assert_eq!(o.eta(&done_100c, &start, m), Eta::Done);

        // 3. Death-exit unblocked in ReachRoute::eta after gaining a star or cap switch (with lives >= 1).
        let mut dead_no_prog = at(100, 100.0, 9, 20);
        dead_no_prog.lives = 3;
        dead_no_prog.health = 0;
        assert_eq!(o.eta(&dead_no_prog, &start, m), Eta::Lost);

        let mut dead_after_star = at(18, 0.0, 9, 21);
        dead_after_star.lives = 3;
        dead_after_star.health = 0;
        dead_after_star.coins = 57;
        // Not Lost on death check (phase differs here, so check with matching star phase).
        let mut sts_de = Vec::new();
        for f in 1..=20u32 {
            let mut s = at(f, 0.0, 9, if f >= 10 { 21 } else { 20 });
            s.lives = if f >= 15 { 3 } else { 4 };
            sts_de.push(s);
        }
        let r_de = Route::new("test-de".into(), 0, vec![GamePad::new(0, 0, 0); 20], &sts_de, &tree);
        let o_de = ReachRoute::new(&tree, &r_de, 2, 18, 25);
        let start_de = at(3, 0.0, 9, 20);
        assert_eq!(o_de.eta(&dead_after_star, &start_de, m), Eta::Done);

        // Cap-switch death exit (e.g. CotMC / TotWC / VCutM switch pressed + death exit).
        let mut dead_after_cap = at(100, 0.0, 9, 20);
        dead_after_cap.lives = 3;
        dead_after_cap.health = 0;
        dead_after_cap.save_flags = 0x04; // metal cap switch gained
        dead_after_cap.coins = 57;
        assert_eq!(o.eta(&dead_after_cap, &start, m), Eta::Done);
    }

    #[test]
    fn write_m64_emits_valid_mupen_header() {
        let dir = std::env::temp_dir().join(format!("venturi_speed_m64_{}", std::process::id()));
        std::fs::create_dir_all(&dir).unwrap();
        let path = dir.join("route.m64");
        let pads = vec![GamePad::new(0xA000, 12, -34), GamePad::new(0x2000, 0, 127)];
        write_m64(path.to_str().unwrap(), &pads).unwrap();
        let bytes = std::fs::read(&path).unwrap();
        let _ = std::fs::remove_dir_all(&dir);
        assert_eq!(bytes.len(), 0x400 + pads.len() * 4);
        assert_eq!(&bytes[0..4], b"M64\x1a");
        assert_eq!(u32::from_le_bytes(bytes[0x0C..0x10].try_into().unwrap()), pads.len() as u32);
        assert_eq!(u32::from_le_bytes(bytes[0x18..0x1C].try_into().unwrap()), pads.len() as u32);
        let (expected_crc, expected_country) = match obrrt_core::version::current() {
            obrrt_core::Version::Us => (0x635A2BFFu32, 0x0045u16),
            obrrt_core::Version::Jp => (0x4EAA3D0Eu32, 0x004Au16),
        };
        assert_eq!(u32::from_le_bytes(bytes[0xE4..0xE8].try_into().unwrap()), expected_crc);
        assert_eq!(u16::from_le_bytes(bytes[0xE8..0xEA].try_into().unwrap()), expected_country);
        assert_eq!(crate::util::parse_m64(&bytes), pads);
    }

    #[test]
    fn route_pareto_lookup_suffix_clusters_and_overlap_loss_eta() {
        let pareto_schema = r#"{
            "kind": "Root",
            "params": { "grid_log2": 10 },
            "children": [{
                "kind": "Stage",
                "name": "WF",
                "params": { "level": 24, "grid_log2": 8, "key_coin_pareto": true }
            }]
        }"#;
        let tree = Tree::load(pareto_schema).unwrap();
        let mut sts = Vec::new();
        for f in 1..=30u32 {
            let mut s = at(f, 2400.0, 24, 1);
            s.course = 2; // WF
            s.area = 1;
            s.pos = [2400.0, 300.0, 4800.0]; // WF cluster 0 center
            s.coins = if f >= 20 { 100 } else if f >= 10 { 60 } else { 40 };
            sts.push(s);
        }
        let inputs = vec![GamePad::new(0, 0, 0); sts.len()];
        let r = Route::new("test-pareto".into(), 0, inputs, &sts, &tree);

        // `Route::index_of` matches keys regardless of differing `coin_pareto` (field 9)!
        let mut q_st = at(5, 2400.0, 24, 1);
        q_st.course = 2;
        q_st.area = 1;
        q_st.pos = [2400.0, 300.0, 4800.0];
        q_st.coins = 77;
        assert!(r.index_of(&tree.key(&q_st)).is_some());

        // `suffix_cluster_coins` attributed the +20c (at f=10) +40c (at f=20) = +60c gain to WF cluster 0!
        assert_eq!(r.pts[4].suffix_cluster_coins[0], 60);

        // Build ReachRoute from anchor=2 (coins=40) to target=12 (coins=60, target_final_coins=100).
        let o = ReachRoute::new(&tree, &r, 2, 12, 50);
        assert_eq!(o.target_final_coins, 100);
        // Simulate cur_sig depleting cluster 0 (bit 0) early while `target_supply_sig == 0` -> overlap_loss = 40 (suffix after idx 12).
        assert_eq!(r.pts[12].suffix_cluster_coins[0], 40);
        assert_eq!(overlap_loss(1u16 << 0, 0, &o.suffix_cluster_coins), 40);

        // `find_route_cell` ignores 0-coin / < rp.coins cells when `rp.coin_pareto && rp.coins > 0`!
        let mut p_bytes = b"SM64SAVE".to_vec();
        p_bytes.extend(1u32.to_le_bytes());
        p_bytes.extend([0u8; 20]);
        p_bytes.extend(0u32.to_le_bytes());
        p_bytes.extend(16u64.to_le_bytes());
        p_bytes.extend([5u8; 16]);
        let sv = SaveState::from_bytes(p_bytes).unwrap();
        let mut a = Archive::new(&sv, &sv, vec![(0, 0, 0)], 0)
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
        let mk_key = |coins: i32| vec![(0, 0, (24 << 8) | 1), (0, 2, 20), (1, 0, 12345), (1, 9, coins)];
        let f_low = crate::archive::Found {
            key: mk_key(10),
            t: 0,
            group: 1,
            zone: (24 << 8) | 1,
            wedges: 8,
            coins: 10,
            ..Default::default()
        };
        a.merge(crate::archive::Rollout {
            src: 0,
            node: 0,
            frames: 5,
            p: 0.5,
            inputs: vec![GamePad::new(0, 0, 0)],
            found: vec![f_low],
        });
        let rp_need_60 = RoutePt {
                zone_frames: 0,
            airborne: false,
            swimming: false,
            action: 0x0400_0440,
            frame: 30,
            phase: ((24 << 8) | 1, 1, 0, 0),
            fight_phase: None,
            red_coins: 0,
            coins: 60,
            coin_pareto: true,
            supply_sig: 0,
            suffix_cluster_coins: [0; 16],
            pos: [0.0; 3],
            vel: [0.0; 3],
            cam_yaw: 0,
            cam_selection: 0,
            course_star_bits: 0,
            controllable: true,
            key: mk_key(60).into_boxed_slice(),
        };
        // Only a 10-coin cell is in archive -> must return None rather than matching 10c!
        assert_eq!(find_route_cell(&a, &rp_need_60), None);
    }

    fn dummy_save() -> SaveState {
        let mut p_bytes = b"SM64SAVE".to_vec();
        p_bytes.extend(1u32.to_le_bytes());
        p_bytes.extend([0u8; 20]);
        p_bytes.extend(0u32.to_le_bytes());
        p_bytes.extend(16u64.to_le_bytes());
        p_bytes.extend([5u8; 16]);
        SaveState::from_bytes(p_bytes).unwrap()
    }

    #[test]
    fn soft_rng_lens_anchor_indexing_pareto_gate_and_rng_match() {
        let schema = r#"{
            "kind": "Root",
            "params": { "grid_log2": 10 },
            "children": [{
                "kind": "Stage",
                "name": "TTC",
                "params": { "level": 14, "grid_log2": 8 },
                "children": [
                    {
                        "kind": "RngLens",
                        "name": "SoftAny",
                        "params": {
                            "level": 14, "area": 1,
                            "center": [1000.0, 0.0, 0.0], "radius": 300.0,
                            "rng_buckets": 16,
                            "stitch": { "bridge_frames": 24, "rng_match": "any" }
                        }
                    },
                    {
                        "kind": "RngLens",
                        "name": "SoftExact",
                        "params": {
                            "level": 14, "area": 1,
                            "center": [3000.0, 0.0, 0.0], "radius": 300.0,
                            "rng_buckets": 16,
                            "stitch": { "bridge_frames": 16, "rng_match": "exact" }
                        }
                    }
                ]
            }]
        }"#;
        let tree = Tree::load(schema).unwrap();
        assert_eq!(tree.stitch_ids.len(), 2);

        // Route walks through SoftAny (frames 10..25) and SoftExact (frames 40..50).
        let mut sts = Vec::new();
        for f in 1..=60u32 {
            let x = if (10..=25).contains(&f) {
                1000.0
            } else if (40..=50).contains(&f) {
                3000.0
            } else if f < 10 {
                0.0
            } else if f < 40 {
                2000.0
            } else {
                4000.0
            };
            let mut s = at(f, x, 14, 0);
            s.rng_seed = 0xBEEF;
            s.global_timer = f;
            sts.push(s);
        }
        let r = Route::new("soft-test".into(), 0, vec![GamePad::new(0, 0, 0); sts.len()], &sts, &tree);
        let softs: Vec<&Anchor> = r.anchors.iter().filter(|a| !a.kind.is_zone_entry()).collect();
        assert_eq!(softs.len(), 2, "each contiguous lens traversal must emit exactly 1 soft anchor");
        assert!(softs[0].name.starts_with("SoftAny@"));
        assert!(softs[1].name.starts_with("SoftExact@"));
        let aid_any = softs[0].id;
        let aid_exact = softs[1].id;

        // Soft anchors must NOT create a Branch-and-Bound dominance ceiling!
        let mut sp = Speed::new(r);
        assert_eq!(sp.max_exit_frame((14 << 8) | 1, 0, 0, 0, 0), None);

        let sv = dummy_save();
        let mut a = Archive::new(&sv, &sv, vec![(0, 0, 0)], 0).with_groups(tree.rank(), true);
        let mk_cell = |a: &mut Archive, frames: u32, x: i16, rng_seed: u16, gt_mod64: u8, coins: i16, tag: i32| -> u32 {
            let f = crate::archive::Found {
                key: vec![(0, 0, (14 << 8) | 1), (0, 1, 0), (0, 2, 0), (1, 0, tag)],
                t: frames.saturating_sub(1) as usize,
                group: 1,
                zone: (14 << 8) | 1,
                pos: [x, 0, 0],
                wedges: 8,
                coins,
                rng_seed,
                gt_mod64,
                ..Default::default()
            };
            a.merge(crate::archive::Rollout {
                src: 0,
                node: 0,
                frames: 0,
                p: 0.5,
                inputs: vec![GamePad::new(0, 0, 0); frames as usize],
                found: vec![f],
            });
            (a.cells.len() - 1) as u32
        };

        // 1. Slower than route frame (10) -> rejected.
        let c_slow = mk_cell(&mut a, 12, 1000, 0x1111, 1, 0, 1);
        sp.check_anchors(&a, c_slow, 0);
        assert_eq!(sp.anchor_queue_len(), 0);

        // 2. Faster than route frame (frame 6 < 10) -> accepted, updates best_frame to 6.
        let c_fast = mk_cell(&mut a, 6, 1000, 0x1111, 1, 0, 2);
        sp.check_anchors(&a, c_fast, 0);
        assert_eq!(sp.anchor_queue_len(), 1);
        assert_eq!(sp.anchor_states[aid_any].best_frame, 6);

        // 3. Slightly slower than best_frame (frame 8 < route 10) with SAME (rng, gt, coins) -> rejected.
        let c_dup = mk_cell(&mut a, 8, 1000, 0x1111, 1, 0, 3);
        sp.check_anchors(&a, c_dup, 0);
        assert_eq!(sp.anchor_queue_len(), 1);

        // 4. Slightly slower than best_frame (frame 8 < route 10) with NOVEL rng_seed -> accepted via Pareto novelty gate!
        let c_novel = mk_cell(&mut a, 8, 1000, 0x2222, 1, 0, 4);
        sp.check_anchors(&a, c_novel, 0);
        assert_eq!(sp.anchor_queue_len(), 2);

        // 5. SoftExact (rng_match="exact"): mismatched seed 0x1234 rejected; exact seed 0xBEEF accepted!
        let c_bad_rng = mk_cell(&mut a, 30, 3000, 0x1234, 2, 0, 5);
        sp.check_anchors(&a, c_bad_rng, 0);
        assert_eq!(sp.anchor_queue_len(), 2);
        let c_ok_rng = mk_cell(&mut a, 30, 3000, 0xBEEF, 2, 0, 6);
        sp.check_anchors(&a, c_ok_rng, 0);
        assert_eq!(sp.anchor_queue_len(), 3);
        assert_eq!(sp.anchor_states[aid_exact].best_frame, 30);
    }

    #[test]
    fn anchor_empirical_bandit_prefers_hot_and_cools_dead_soft_funnels() {
        use rand::SeedableRng;

        let schema = r#"{
            "kind": "Root",
            "params": { "grid_log2": 10 },
            "children": [{
                "kind": "Stage",
                "name": "TTC",
                "params": { "level": 14, "grid_log2": 8 },
                "children": [
                    {
                        "kind": "RngLens",
                        "name": "DeadSoft",
                        "params": {
                            "level": 14, "area": 1,
                            "center": [1000.0, 0.0, 0.0], "radius": 300.0,
                            "stitch": { "bridge_frames": 24, "rng_match": "any" }
                        }
                    },
                    {
                        "kind": "RngLens",
                        "name": "HotSoft",
                        "params": {
                            "level": 14, "area": 1,
                            "center": [3000.0, 0.0, 0.0], "radius": 300.0,
                            "stitch": { "bridge_frames": 24, "rng_match": "any" }
                        }
                    }
                ]
            }]
        }"#;
        let tree = Tree::load(schema).unwrap();
        let mut sts = Vec::new();
        for f in 1..=50u32 {
            let x = if (10..=15).contains(&f) {
                1000.0
            } else if (30..=35).contains(&f) {
                3000.0
            } else {
                0.0
            };
            sts.push(at(f, x, 14, 0));
        }
        let r = Route::new("bandit-test".into(), 0, vec![GamePad::new(0, 0, 0); sts.len()], &sts, &tree);
        let ze_id = r.anchors.iter().find(|a| a.kind.is_zone_entry()).unwrap().id;
        let dead_id = r.anchors.iter().find(|a| a.name.starts_with("DeadSoft")).unwrap().id;
        let hot_id = r.anchors.iter().find(|a| a.name.starts_with("HotSoft")).unwrap().id;

        let mut sp = Speed::new(r);
        // Train bandit: DeadSoft fails 6/6 times; HotSoft succeeds 4/4 times saving 400f.
        for _ in 0..6 {
            sp.record_anchor_outcome(dead_id, false, 0, 120);
        }
        for _ in 0..4 {
            sp.record_anchor_outcome(hot_id, true, 100, 120);
        }
        assert!(sp.anchor_states[hot_id].bandit_score(false) > sp.anchor_states[dead_id].bandit_score(false));
        assert!(sp.anchor_states[dead_id].soft_keep_prob() < 0.03);
        assert_eq!(sp.anchor_states[hot_id].soft_keep_prob(), 1.0);

        // Priority ordering: ZoneEntry pops first, then HotSoft ahead of DeadSoft.
        let mut rng = SmallRng::seed_from_u64(123);
        sp.anchor_queue.push_back((1, dead_id));
        sp.anchor_queue.push_back((2, hot_id));
        sp.anchor_queue.push_back((3, ze_id));
        assert_eq!(sp.pop_anchor(&mut rng), Some((3, ze_id)));
        assert_eq!(sp.pop_anchor(&mut rng), Some((2, hot_id)));

        // Auto-cooling: pushing 200 DeadSoft arrivals drops >90% at zero sim cost!
        sp.anchor_queue.clear();
        sp.anchor_seen.clear();
        let before_skips = sp.prop.cooled_skips;
        for cid in 0..200u32 {
            sp.anchor_queue.push_back((cid, dead_id));
        }
        let mut popped = 0usize;
        while sp.pop_anchor(&mut rng).is_some() {
            popped += 1;
        }
        assert!(popped < 20, "dead soft funnel should auto-cool to near-0% CPU (popped {popped}/200)");
        assert!(sp.prop.cooled_skips - before_skips > 180);
    }

    #[test]
    fn optional_star_skip_ahead_redundant_visit_skip_and_star_mask_disjointness() {
        let tree = Tree::load(ROOT).unwrap();
        let mk_st = |f: u32, level: u16, stars: i16, bits: &[(usize, u8)]| -> St {
            let mut s = at(f, 0.0, level, stars);
            for &(ci, mask) in bits {
                s.course_stars[ci] |= mask;
            }
            s
        };
        // Route collects 3 stars from Lobby (L6):
        //  f 1..10 : Lobby (0*)
        //  f11..20 : BoB   (0* -> 1* S1 = course 0 bit 0)
        //  f21..30 : Lobby (1* {S1})
        //  f31..40 : WF    (1* -> 2* S2 = course 1 bit 0)
        //  f41..50 : Lobby (2* {S1,S2})
        //  f51..60 : CCM   (2* -> 3* S3 = course 3 bit 0)
        //  f61..70 : Lobby (3* {S1,S2,S3})
        let mut sts = Vec::new();
        for f in 1..=70u32 {
            let s = match f {
                1..=10 => mk_st(f, 6, 0, &[]),
                11..=15 => mk_st(f, 9, 0, &[]),
                16..=20 => mk_st(f, 9, 1, &[(0, 1)]),
                21..=30 => mk_st(f, 6, 1, &[(0, 1)]),
                31..=35 => mk_st(f, 24, 1, &[(0, 1)]),
                36..=40 => mk_st(f, 24, 2, &[(0, 1), (1, 1)]),
                41..=50 => mk_st(f, 6, 2, &[(0, 1), (1, 1)]),
                51..=55 => mk_st(f, 5, 2, &[(0, 1), (1, 1)]),
                56..=60 => mk_st(f, 5, 3, &[(0, 1), (1, 1), (3, 1)]),
                _ => mk_st(f, 6, 3, &[(0, 1), (1, 1), (3, 1)]),
            };
            sts.push(s);
        }
        let r = Route::new("opt-stars".into(), 0, vec![GamePad::new(0, 0, 0); sts.len()], &sts, &tree);
        assert_eq!(r.route_final_stars, 3);
        let lobby_aids: Vec<usize> = r
            .anchors
            .iter()
            .filter(|a| a.zone == ((6 << 8) | 1))
            .map(|a| a.id)
            .collect();
        assert_eq!(lobby_aids.len(), 4, "expected 4 Lobby anchors (0*, 1*, 2*, 3*)");
        let (a_lob0, a_lob1, a_lob2, a_lob3) = (lobby_aids[0], lobby_aids[1], lobby_aids[2], lobby_aids[3]);
        assert_eq!(r.anchors[a_lob0].segment_stars.count(), 1);
        assert_eq!(r.anchors[a_lob1].segment_stars.count(), 1);
        assert_eq!(r.anchors[a_lob2].segment_stars.count(), 1);
        assert_eq!(r.anchors[a_lob3].segment_stars.count(), 0);

        let sv = dummy_save();
        let mk_lobby_cell = |a: &mut Archive, frames: u32, stars: i16, bits: &[(usize, u8)], tag: i32| -> u32 {
            let mut sb = [0u8; 26];
            for &(ci, mask) in bits {
                sb[ci] |= mask;
            }
            let f = crate::archive::Found {
                key: vec![(0, 0, (6 << 8) | 1), (0, 1, 0), (0, 2, stars as i32), (0, 9, tag)],
                t: frames as usize,
                zone: (6 << 8) | 1,
                pos: [0, 0, 0],
                wedges: 8,
                star_bits: sb,
                ..Default::default()
            };
            a.merge(crate::archive::Rollout {
                src: 0,
                node: 0,
                frames: 0,
                p: 0.5,
                inputs: vec![GamePad::new(0, 0, 0); frames as usize + 1],
                found: vec![f],
            });
            (a.cells.len() - 1) as u32
        };

        // Case 1 (Star-mask disjointness): Arrival at Lobby with 1* {S2} (did WF first!).
        // Cannot stitch Lobby1 (suffix={S2,S3}, uncollected={S3}=1 -> 1+1 < 3)!
        // CAN stitch Lobby0 (suffix={S1,S2,S3}, uncollected={S1,S3}=2 -> 1+2 >= 3)!
        {
            let mut a = Archive::new(&sv, &sv, vec![(0, 0, 0)], 0);
            let mut sp = Speed::new(Route::new("c1".into(), 0, vec![GamePad::new(0, 0, 0); sts.len()], &sts, &tree));
            sp.anchor_states[a_lob0].best_frame = 50; // allow frame 15 to beat it
            let cid = mk_lobby_cell(&mut a, 15, 1, &[(1, 1)], 1);
            sp.check_anchors(&a, cid, 0);
            let queued: Vec<usize> = sp.anchor_queue.iter().map(|&(_, aid)| aid).collect();
            assert!(queued.contains(&a_lob0), "Lobby0 should be admissible when S1 is still uncollected");
            assert!(!queued.contains(&a_lob1), "Lobby1 must be blocked by star-mask disjointness (S2 already owned)");
        }

        // Case 2 (Redundant-visit skip in same hub): Arrival at Lobby with 2* {S1,S2} at frame 10!
        // Lobby0 (seg={S1} owned) and Lobby1 (seg={S2} owned) MUST be skipped -> stitches straight to Lobby2!
        {
            let mut a = Archive::new(&sv, &sv, vec![(0, 0, 0)], 0);
            let mut sp = Speed::new(Route::new("c2".into(), 0, vec![GamePad::new(0, 0, 0); sts.len()], &sts, &tree));
            sp.anchor_states[a_lob0].best_frame = 50;
            let cid = mk_lobby_cell(&mut a, 10, 2, &[(0, 1), (1, 1)], 2);
            sp.check_anchors(&a, cid, 0);
            let queued: Vec<usize> = sp.anchor_queue.iter().map(|&(_, aid)| aid).collect();
            assert_eq!(queued, vec![a_lob2], "must skip redundant Lobby0 & Lobby1 and jump straight to Lobby2");
        }

        // Case 3 (Optional-star substitution / skip-ahead): Arrival at Lobby with 1* {S_alt} (course 4 bit 0)
        // instead of S1 (BoB) at frame 15 -> stitches directly to Lobby1 (suffix={S2,S3}, 1+2 >= 3)!
        {
            let mut a = Archive::new(&sv, &sv, vec![(0, 0, 0)], 0);
            let mut sp = Speed::new(Route::new("c3".into(), 0, vec![GamePad::new(0, 0, 0); sts.len()], &sts, &tree));
            let cid = mk_lobby_cell(&mut a, 15, 1, &[(4, 1)], 3);
            sp.check_anchors(&a, cid, 0);
            let queued: Vec<usize> = sp.anchor_queue.iter().map(|&(_, aid)| aid).collect();
            assert!(queued.contains(&a_lob1), "optional-star substitution must allow skip-ahead to Lobby1");
        }
    }

    #[test]
    fn ttc_anchor_enforces_exact_ttc_speed_match() {
        let tree = Tree::load(ROOT).unwrap();
        // Route enters TTC (L14) on RANDOM (ttc_speed = 2) at frame 20!
        let mut sts = Vec::new();
        for f in 1..=35u32 {
            let mut s = if f < 20 { at(f, 0.0, 6, 100) } else { at(f, 0.0, 14, 100) };
            s.ttc_speed = if f < 20 { 0 } else { 2 }; // RANDOM = 2
            sts.push(s);
        }
        let r = Route::new("ttc-speed".into(), 0, vec![GamePad::new(0, 0, 0); sts.len()], &sts, &tree);
        let ttc_aid = r.anchors.iter().find(|a| a.zone == ((14 << 8) | 1)).unwrap().id;
        assert_eq!(r.anchors[ttc_aid].ttc_speed, 2);

        let sv = dummy_save();
        let mut a = Archive::new(&sv, &sv, vec![(0, 0, 0)], 0);
        let mut sp = Speed::new(r);
        let mk_ttc = |a: &mut Archive, frames: u32, speed: u8, tag: i32| -> u32 {
            let f = crate::archive::Found {
                key: vec![(0, 0, (14 << 8) | 1), (0, 1, 0), (0, 2, 100), (0, 9, tag)],
                t: frames.saturating_sub(1) as usize,
                zone: (14 << 8) | 1,
                pos: [0, 0, 0],
                wedges: 8,
                ttc_speed: speed,
                ..Default::default()
            };
            a.merge(crate::archive::Rollout {
                src: 0,
                node: 0,
                frames: 0,
                p: 0.5,
                inputs: vec![GamePad::new(0, 0, 0); frames as usize],
                found: vec![f],
            });
            (a.cells.len() - 1) as u32
        };

        // SLOW (0), FAST (1), STOPPED (3) faster arrivals MUST NOT stitch onto RANDOM (2) TTC anchor!
        for (i, &spd) in [0u8, 1, 3].iter().enumerate() {
            let c = mk_ttc(&mut a, 12, spd, i as i32 + 1);
            sp.check_anchors(&a, c, 0);
            assert_eq!(sp.anchor_queue_len(), 0, "ttc_speed={spd} must not stitch onto RANDOM(2) anchor");
        }
        // Matching RANDOM (2) faster arrival DOES stitch!
        let c_ok = mk_ttc(&mut a, 12, 2, 99);
        sp.check_anchors(&a, c_ok, 0);
        assert_eq!(sp.anchor_queue_len(), 1);
        assert_eq!(sp.anchor_states[ttc_aid].best_frame, 12);
    }

    #[test]
    fn human_guide_cross_rom_matching_reach_route_and_adherence() {
        use rand::SeedableRng;

        let tree = Tree::load(ROOT).unwrap();
        // Simulated US human guide slice [10000..10100] in BoB (L9A1, act=2, US global stars=18):
        // Mario starts at x=0 with BoB:S1 (bit 0) and collects BoB:100c (bit 6) at idx 60 (frame 10061).
        let mut g_sts = Vec::new();
        for i in 0..100u32 {
            let mut s = at(10001 + i, 50.0 * i as f32, 9, if i >= 60 { 19 } else { 18 });
            s.course = 1;
            s.act = 2;
            s.coins = (40 + i).min(100) as i16;
            s.course_stars[0] = if i >= 60 { 0x41 } else { 0x01 }; // S1 + 100c at i=60
            g_sts.push(s);
        }
        let g_inputs = vec![GamePad::new(0, 0, 127); g_sts.len()];
        let r = Route::from_guide("us_7310m".into(), g_inputs, &g_sts, &tree, 10000, 10100);
        assert!(r.guide_mode);
        assert_eq!((r.guide_from, r.guide_to), (10000, 10100));

        // 1. Cross-ROM Corridor ignores global stars/keys/act and filters by zone + distance!
        let corr = Corridor::new_guide(400.0, &r.pts);
        let mut jp_near = at(25000, 1000.0, 9, 42); // totally different global stars=42, frame=25000!
        jp_near.act = 2;
        assert!(corr.admits(&jp_near));
        let mut jp_far = jp_near.clone();
        jp_far.pos[2] = 900.0;
        assert!(!corr.admits(&jp_far));

        // 2. Archive with JP cells at totally different frame offset (25000f) and different pre-existing BoB stars (S1+S3 = 0x05)!
        let sv = dummy_save();
        let mut a = Archive::new(&sv, &sv, vec![(0, 0, 0)], 0);
        let mut mk_jp = |frames: u32, x: i16, coins: i16, bob_bits: u8, tag: i32| -> u32 {
            let mut sb = [0u8; 26];
            sb[0] = bob_bits;
            let f = crate::archive::Found {
                key: vec![(0, 0, (9 << 8) | 1), (0, 1, 1), (0, 2, 42), (0, 9, tag)],
                t: 0,
                zone: (9 << 8) | 1,
                pos: [x, 0, 0],
                wedges: 8,
                coins,
                star_bits: sb,
                act: 2,
                ..Default::default()
            };
            a.merge(crate::archive::Rollout {
                src: 0,
                node: 0,
                frames: frames.saturating_sub(1),
                p: 0.5,
                inputs: vec![GamePad::new(0, 0, 0)],
                found: vec![f],
            });
            (a.cells.len() - 1) as u32
        };
        // Cell at x=1000 (guide idx ~20), pre-100c (0x05 = S1+S3, bit 6 NOT set!)
        let c_on = mk_jp(25020, 1000, 60, 0x05, 1);
        // Cell far off-route at x=1000, z=0 -> wait x=2000 but post-100c (0x45 = S1+S3+100c)
        let c_post = mk_jp(25080, 3500, 100, 0x45, 2);
        // Cell far away from human path (y=3000)
        let c_far = mk_jp(25050, 1000, 60, 0x05, 3);
        a.cells[c_far as usize].pos[1] = 2000;

        let (t_on, d_on) = r.guide_anchor(&a, &a.cells[c_on as usize]).expect("must match pre-100c despite S3 difference");
        assert!((t_on as isize - 20).abs() <= 1, "expected ~20, got {t_on}");
        assert!(d_on <= 50.0, "expected <=50u, got {d_on}");

        let (t_post, d_post) = r.guide_anchor(&a, &a.cells[c_post as usize]).expect("must match post-100c");
        assert!(t_post >= 60 && (t_post as isize - 70).abs() <= 1, "expected ~70, got {t_post}");
        assert!(d_post <= 50.0);

        // 3. ReachRoute in guide_mode: matches (zone, act, gained_course_bits) & relative JP frame record!
        let obj = ReachRoute::new(&tree, &r, 20, 70, 25120);
        let m = &mut Mem::default();
        let mut s_start = at(25020, 1000.0, 9, 42);
        s_start.course = 1;
        s_start.act = 2;
        s_start.coins = 60;
        s_start.course_stars[0] = 0x05;
        // Standing on target pos (x=3500) BEFORE collecting 100c (bit 6) -> NOT Done!
        let mut s_no_100c = at(25070, 3500.0, 9, 42);
        s_no_100c.course = 1;
        s_no_100c.act = 2;
        s_no_100c.coins = 100;
        s_no_100c.course_stars[0] = 0x05;
        assert!(!obj.eta(&s_no_100c, &s_start, m).done(), "must require gained 100c star bit 6");
        // Collecting 100c (bit 6) at JP frame 25070 (< JP record 25120, even though US frame was 10071!) -> Done!
        let mut s_done = s_no_100c.clone();
        s_done.stars = 43;
        s_done.course_stars[0] = 0x45;
        assert_eq!(obj.eta(&s_done, &s_start, m), Eta::Done);

        // 4. Automatic cross-game graft gate queues aligned cells and skips far cells!
        let mut sp = Speed::new(r);
        sp.check_guide_graft(&a, c_on, 25000, 26000);
        sp.check_guide_graft(&a, c_far, 25000, 26000);
        assert_eq!(sp.guide_graft_queue_len(), 1);
        assert_eq!(sp.pop_guide_graft().map(|(c, _)| c), Some(c_on));

        // 5. Speed::select prefers advancing aligned cells & HumanAdherence reports accurate stats!
        let adh = sp.human_adherence(&a, 25000, 26000);
        assert_eq!(adh.matched_cells, 3);
        assert_eq!(adh.within_500u, 2);
        assert!(adh.pct_within_500u > 60.0 && adh.pct_within_500u < 70.0);
        assert!(adh.median_dist <= 50.0);
        assert!(adh.max_human_frame >= 10070);
        let mut rng = SmallRng::seed_from_u64(99);
        let picked = sp.select(&a, &mut rng, 25000, 26000).unwrap();
        assert!(picked < a.cells.len());

        // The same guide and archive can be used for a later local trial.
        // The closest pre-trial anchor and the cap boundary are ineligible.
        a.trial_from = 25025;
        a.trial_cap = 25080;
        sp.recent.extend([c_on, c_post]);
        for _ in 0..64 {
            assert_eq!(sp.select(&a, &mut rng, 0, 0), Some(c_far as usize));
            assert_eq!(sp.select_explore(&a, &mut rng, 0, 0), Some(c_far as usize));
            assert_eq!(a.select_trial(&mut rng, 4, 0.98, 0, 0), Some(c_far as usize));
        }
        assert_eq!(sp.select(&a, &mut rng, 0, 25049), None);
        assert_eq!(a.select_trial(&mut rng, 4, 0.98, 25051, 0), None);
        for cid in [c_on, c_post] {
            sp.check_guide_graft(&a, cid, 0, 0);
        }
        assert_eq!(sp.guide_graft_queue_len(), 0);
        assert_eq!(sp.human_adherence(&a, 0, 0).total_cells, 1);
    }
    #[test]
    fn ghost_hunt_guide_anchor_matches_live_count_and_boss_health_across_roms() {
        use obrrt_core::{Obj, ObjId, Version};

        fn fight(frame: u32, x: f32, count: u8, hp: i32, version: Version) -> St {
            let mut s = at(frame, x, 4, 20);
            s.act = 1;
            let obj = |name, action, health| {
                let bhv = obrrt_core::layout::of(version).behaviours.iter()
                    .find(|(_, n)| *n == name).unwrap().0;
                Obj {
                    id: ObjId { bhv, home: [0; 3] }, slot: 0, bhv, action, health,
                    pos: [0.0; 3], home: [0.0; 3], interact_type: 0, interact_status: 0,
                    value: 0, loot_coins: 0, beh_params: 0, held_state: 0,
                    intangible_timer: 0, timer: 0, yaw: 0, pitch_roll: [0; 2], raw_1ac: [0; 4],
                    pyramid_normal: [0., 1., 0.], pyramid_mario_on_platform: 0, forward_vel: 0.,
                }
            };
            let mut objects = vec![obj("bhvGhostHuntBigBoo", 1, hp)];
            objects.extend((0..count).map(|_| obj("bhvGhostHuntBoo", 1, 0)));
            objects.push(obj("bhvGhostHuntBoo", 4, 0)); // Death dialog, already defeated.
            s.objects = Some(Arc::new(objects));
            s
        }

        let tree = Tree::load(ROOT).unwrap();
        let mut us = vec![fight(1, 0.0, 1, 2, Version::Us); 520];
        us[0] = fight(1, 0.0, 0, 3, Version::Us);
        // A single compatible point between the normal stride-4 samples.
        us[513] = fight(514, 5.0, 0, 2, Version::Us);
        let guide = Route::from_guide_for_version(
            "Ghost Hunt".into(), vec![GamePad::default(); us.len()], &us, &tree, 0..520, Version::Us,
        );
        let state = fight(20, 0.0, 0, 2, Version::Jp);
        let sv = dummy_save();
        let zone = crate::search::zone(&state);
        let mut a = Archive::new(&sv, &sv, tree.key(&state), zone);
        let cell = &mut a.cells[0];
        cell.act = 1;
        cell.fight_phase = FightPhase::read(&state, Version::Jp);
        assert_eq!(guide.guide_anchor(&a, &a.cells[0]), Some((513, 5.0)));
        a.cells[0].fight_phase = FightPhase::read(&fight(20, 0.0, 0, 1, Version::Jp), Version::Jp);
        assert_eq!(guide.guide_anchor(&a, &a.cells[0]), None);
        a.cells[0].fight_phase = None;
        assert_eq!(guide.guide_anchor(&a, &a.cells[0]), Some((0, 0.0)));
    }

    #[test]
    fn pose_matched_time_shifted_prop_replays_future_blj_suffix_on_early_arrival() {
        // Simulate THI BLJ: incumbent walks slowly for frames 0..165, stands idle at x = 2000 for
        // frames 166..200 (like JP's 34f idle before BLJ), then launches BLJ on frames 201..219!
        let tree = Tree::load(ROOT).unwrap();
        let mut sts = Vec::new();
        for f in 0u32..220 {
            let x = if f < 166 {
                f as f32 * 12.0
            } else if f <= 200 {
                2000.0
            } else {
                2000.0 + (f - 200) as f32 * 80.0
            };
            let mut s = at(f, x, 13, 85);
            s.coins = 70;
            sts.push(s);
        }
        let mut inputs = vec![GamePad::new(0, 0, -40); sts.len()];
        // Distinct BLJ inputs starting at frame 201!
        for pad in &mut inputs[201..] {
            *pad = GamePad::new(0xA000, 0, 127);
        }
        let inc = Route::new("incumbent".into(), 0, inputs, &sts, &tree);

        // Early arrival cell reaches x = 2010 at frame 55 (-145f ahead of incumbent frame 200!).
        let sv = dummy_save();
        let mut s_early = at(55, 2010.0, 13, 85);
        s_early.coins = 70;
        let z = crate::search::zone(&s_early);
        let mut a = Archive::new(&sv, &sv, tree.key(&s_early), z);
        a.cells[0].frames = 55;
        a.cells[0].pos = [2010, 0, 0];
        a.cells[0].coins = 70;

        let mut sp = Speed::new(inc);
        sp.check_pose_prop(&a, 0, 0, 0);
        assert_eq!(sp.pose_prop_queue_len(), 1);
        let (cid, m) = sp.pop_pose_prop().unwrap();
        assert_eq!(cid, 0);
        // Matched the future BLJ pose m = 200 (145 frames ahead of c.frames = 55)!
        assert_eq!(m, 200);
        // Suffix starting at m + 1 immediately replays the BLJ inputs (0xA000), not slow walk!
        assert_eq!(sp.incumbent_route().unwrap().inputs[m + 1], GamePad::new(0xA000, 0, 127));

        // Late arrival (c.frames = 210 >= 200) at x = 2010 must NOT queue backwards!
        a.cells[0].frames = 210;
        sp.check_pose_prop(&a, 0, 0, 0);
        assert_eq!(sp.pose_prop_queue_len(), 0);

        // Missing coins (65 < 70) must NOT match!
        a.cells[0].frames = 55;
        a.cells[0].coins = 65;
        sp.check_pose_prop(&a, 0, 0, 0);
        assert_eq!(sp.pose_prop_queue_len(), 0);

        // Also works when `incumbent` is attached alongside a `--guide-m64 --keep-guide` route!
        let inc_arc = sp.route.clone();
        let guide = Route::from_guide_for_version(
            "guide".into(),
            vec![GamePad::default(); 25],
            &sts[..25],
            &tree,
            0..25,
            obrrt_core::Version::Us,
        );
        let mut sp_guided = Speed::new(guide);
        sp_guided.incumbent = Some(inc_arc);
        a.cells[0].coins = 70;
        sp_guided.check_pose_prop(&a, 0, 0, 0);
        assert_eq!(sp_guided.pop_pose_prop(), Some((0, 200)));
    }

    #[test]
    fn reach_route_gen0_seeds_and_policies_emit_analytical_plans() {
        let tree = Tree::load(ROOT).unwrap();
        let mut sts = Vec::new();
        for f in 0u32..40 {
            let mut s = at(f, 0.0, 9, 0);
            s.pos = [0.0, 0.0, f as f32 * 20.0];
            s.vel = [0.0, 0.0, 20.0];
            s.forward_vel = 20.0;
            s.action = 0x0400_0440;
            s.floor_normal = [0.0, 1.0, 0.0];
            sts.push(s);
        }
        let inputs = vec![GamePad::new(0, 0, -127); sts.len()];
        let route = Route::new("test".into(), 0, inputs, &sts, &tree);
        let obj = ReachRoute::new(&tree, &route, 0, 20, 40);

        // Ground moving state -> ReachRoute::gen0_seeds emits analytical jump/long-jump plans.
        let mut g_st = sts[0].clone();
        g_st.forward_vel = 28.0;
        let seeds = obj.gen0_seeds(&g_st);
        assert!(!seeds.is_empty(), "ReachRoute::gen0_seeds must emit analytical plans");
        assert!(seeds.len() <= 10);

        // Wallkick-ready state -> ReachRoute::gen0_policies emits closed-loop dive policies!
        let mut wk_st = sts[0].clone();
        wk_st.pos = [0.0, 50.0, 0.0];
        wk_st.yaw = i16::MIN; // facing -Z, wallkick launches +Z toward target [0, 0, 400]
        wk_st.forward_vel = 24.0;
        wk_st.action = 0x0000_08a7; // AIR_HIT_WALL
        wk_st.prev_action = 0x0300_0880;
        wk_st.action_timer = 0;
        let policies = obj.gen0_policies(&wk_st);
        assert!(
            !policies.is_empty(),
            "ReachRoute::gen0_policies must emit closed-loop wallkick-dive policies"
        );
    }

    #[test]
    fn inverse_step_pad_exact_on_rail_and_steers_when_drifted() {
        let tree = Tree::load(ROOT).unwrap();
        let mut sts = Vec::new();
        for f in 0u32..30 {
            let mut s = at(f, 0.0, 9, 0);
            s.pos = [0.0, 0.0, f as f32 * 25.0];
            s.vel = [0.0, 0.0, 25.0];
            s.forward_vel = 25.0;
            s.action = 0x0400_0440;
            s.cam_yaw = 0;
            sts.push(s);
        }
        let ref_pad = GamePad::new(obrrt_core::buttons::A_BUTTON, 15, -110);
        let inputs = vec![ref_pad; sts.len()];
        let route = Route::new("test".into(), 0, inputs, &sts, &tree);
        let cfg = Config::new(sm64_ai::noise::Variant::named("pink").unwrap());

        // On-rail (within 12u, matching airborne=false, same cam_yaw) -> bit-identical pass-through.
        let mut on_rail = sts[5].clone();
        on_rail.pos[0] = 5.0;
        assert_eq!(inverse_step_pad(&on_rail, &route, 5, 29, &cfg), ref_pad);

        // Drifted 80u in +X -> closed-loop inverse tracking steers back toward -X.
        let mut drifted = sts[5].clone();
        drifted.pos[0] = 80.0;
        let tracked = inverse_step_pad(&drifted, &route, 5, 29, &cfg);
        assert!(tracked.stick_x < -15, "expected -X corrective steering, got {tracked:?}");
    }

    #[test]
    fn live_wasm_inverse_follow_and_analytical_rejoin_recover_from_perturbation() -> Result<()> {
        let rom = std::path::Path::new(env!("CARGO_MANIFEST_DIR"))
            .ancestors()
            .map(|p| p.join("baserom.jp.z64"))
            .find(|p| p.is_file());
        let Some(rom) = rom else {
            eprintln!("live WASM inverse_follow test skipped: baserom.jp.z64 not found");
            return Ok(());
        };
        let game_gen = obrrt_core::version::generator(rom.to_str().unwrap())?;
        let mut game = game_gen.create_game()?;

        // Boot straight into Castle Grounds (level 16, area 1) until Mario stands still.
        let mut frame = 0u32;
        for i in 0..1680u32 {
            let mut b = 0u16;
            if (150..160).contains(&i) || (200..300).contains(&i) {
                b = obrrt_core::buttons::START_BUTTON;
            }
            if i % 2 == 0 {
                b = obrrt_core::buttons::A_BUTTON;
            }
            game.step_game(GamePad::new(b, 0, 0))?;
            frame += 1;
        }
        let mut st = read_state(&game, frame, false);
        while !st.controllable() || st.modal() || st.forward_vel.abs() > 0.5 {
            let b = if !st.controllable() && (frame & 1) == 0 {
                obrrt_core::buttons::A_BUTTON
            } else {
                0
            };
            game.step_game(GamePad::new(b, 0, 0))?;
            frame += 1;
            st = read_state(&game, frame, false);
            assert!(frame < 5000, "failed to reach controllable Castle Grounds");
        }
        let base_save = game.save_state();
        let base_frame = frame;

        // Record an 80-frame reference run across Castle Grounds (forward stick).
        let tree = Tree::load(ROOT)?;
        let cfg = Config::new(sm64_ai::noise::Variant::named("pink").unwrap());
        let mut ref_inputs = vec![GamePad::default()];
        let mut ref_sts = vec![read_state(&game, base_frame, false)];
        let run_pad = GamePad::new(0, 0, -127);
        for k in 1..=80usize {
            game.step_game(run_pad)?;
            ref_inputs.push(run_pad);
            ref_sts.push(read_state(&game, base_frame + k as u32, false));
        }
        let route = Route::from_guide_for_version(
            "grounds_ref".into(),
            ref_inputs,
            &ref_sts,
            &tree,
            0..ref_sts.len() as u32,
            obrrt_core::Version::Jp,
        );

        // Perturb Mario laterally for 16 frames (+X stick) so Mario is >140u off the reference line!
        game.load_state(&base_save)?;
        let mut p_frame = base_frame;
        for _ in 0..16 {
            game.step_game(GamePad::new(0, 127, 0))?;
            p_frame += 1;
        }
        let perturbed_save = game.save_state();
        let perturbed_st = read_state(&game, p_frame, false);
        let init_off = dist(perturbed_st.pos, route.pts[0].pos);
        assert!(init_off > 100.0, "expected >100u lateral perturbation, got {init_off:.1}u");

        // 1. Verify Tier-A closed-loop `inverse_step_pad` steers Mario back onto the reference line
        //    dramatically closer than open-loop replay!
        let mut cur = perturbed_st.clone();
        let mut t_fr = p_frame;
        for j in 0..70 {
            let pad = inverse_step_pad(&cur, &route, j, 80, &cfg);
            game.step_game(pad)?;
            t_fr += 1;
            cur = read_state(&game, t_fr, false);
        }
        let closed_err = dist(cur.pos, route.pts[70].pos);

        game.load_state(&perturbed_save)?;
        let mut o_cur = perturbed_st.clone();
        let mut o_fr = p_frame;
        for j in 0..70 {
            let pad = turned_for_state(route.inputs[j + 1], route.pts[j].cam_yaw, &o_cur);
            game.step_game(pad)?;
            o_fr += 1;
            o_cur = read_state(&game, o_fr, false);
        }
        let open_err = dist(o_cur.pos, route.pts[70].pos);
        assert!(
            closed_err < open_err && closed_err < 120.0,
            "inverse_step_pad should pull Mario back onto route: closed={closed_err:.1}u vs open={open_err:.1}u"
        );

        // 2. Verify Tier-B zero-GA `try_analytical_rejoin` finds a real analytical bridge from
        //    the perturbed state directly onto a downstream waypoint within 140u!
        let mut sim_spent = 0u64;
        let res = try_analytical_rejoin(
            &mut game,
            &tree,
            &route,
            &cfg,
            &perturbed_save,
            p_frame,
            0,
            0,
            80,
            140.0,
            0,
            0,
            false,
            None,
            &mut sim_spent,
        );
        let (bridge, matched_k, _) = res.expect("try_analytical_rejoin must recover perturbed Mario onto route");
        assert!(!bridge.is_empty());
        assert!(matched_k >= 8, "rejoin should advance onto downstream route waypoint, got {matched_k}");
        let end_st = read_state(&game, p_frame + bridge.len() as u32, false);
        let rejoin_err = dist(end_st.pos, route.pts[matched_k].pos);
        assert!(
            rejoin_err <= 140.0,
            "post-bridge state must lie within good_dist=140u, got {rejoin_err:.1}u"
        );
        Ok(())
    }

    #[test]
    fn dominance_early_cutoff_aborts_slower_trajectory_and_keeps_faster_one() {
        assert_eq!(PROP_STALE_CUTOFF, 600);
        assert_eq!(PROP_HOP_MAX_SPAN, usize::MAX);
        assert_eq!(GUIDE_TRANSPLANT_MAX_FRAMES, usize::MAX);

        // 1. Slower / non-improving trajectory: after PROP_STALE_GRACE (24) controllable frames,
        //    < 600 consecutive stale frames stays alive, and the 600th stale frame triggers cutoff
        //    at frame 624 (24 + 600) instead of burning a long freewheel!
        let mut dom_slow = DominanceTracker::default();
        let mut cutoff_at = None;
        for f in 1..=2000 {
            if dom_slow.step(true, false, false) {
                cutoff_at = Some(f);
                break;
            }
        }
        assert_eq!(
            cutoff_at,
            Some(PROP_STALE_GRACE + PROP_STALE_CUTOFF),
            "slower branch must terminate promptly at grace + 600"
        );

        // 2. Non-controllable frames (cutscenes/star dances/fades) must NOT advance stale_streak.
        let mut dom_modal = DominanceTracker::default();
        for _ in 0..700 {
            assert!(!dom_modal.step(false, false, false));
        }
        assert_eq!(dom_modal.ctrl_frames, 0);
        assert_eq!(dom_modal.stale_streak, 0);

        // 3. Beating archive OR beating ref resets stale_streak to 0 and keeps the candidate alive.
        let mut dom_reset = DominanceTracker::default();
        for _ in 0..(PROP_STALE_GRACE + PROP_STALE_CUTOFF - 1) {
            assert!(!dom_reset.step(true, false, false));
        }
        assert_eq!(dom_reset.stale_streak, PROP_STALE_CUTOFF - 1);
        assert!(!dom_reset.step(true, true, false), "beat_archive must reset stale_streak");
        assert_eq!(dom_reset.stale_streak, 0);
        for _ in 0..(PROP_STALE_CUTOFF - 1) {
            assert!(!dom_reset.step(true, false, false));
        }
        assert_eq!(dom_reset.stale_streak, PROP_STALE_CUTOFF - 1);
        assert!(!dom_reset.step(true, false, true), "beat_ref must reset stale_streak");
        assert_eq!(dom_reset.stale_streak, 0);

        // 4. Faster trajectory (beating either archive bucket or reference frame) must NEVER
        //    prematurely abort across a multi-thousand-frame unlimited freewheel.
        let mut dom_fast = DominanceTracker::default();
        for f in 1..=2500 {
            let beat_archive = f % 300 == 0;
            let beat_ref = f <= 400;
            assert!(
                !dom_fast.step(true, beat_archive, beat_ref),
                "faster/improving branch prematurely cut off at frame {f}"
            );
        }

        // 5. Resetting grace (after an analytical rejoin) restores the full grace + cutoff budget.
        let mut dom_rejoin = DominanceTracker::default();
        for _ in 0..(PROP_STALE_GRACE + PROP_STALE_CUTOFF - 1) {
            assert!(!dom_rejoin.step(true, false, false));
        }
        dom_rejoin.reset_grace();
        for f in 1..(PROP_STALE_GRACE + PROP_STALE_CUTOFF) {
            assert!(
                !dom_rejoin.step(true, false, false),
                "rejoin grace should protect frame {f}"
            );
        }
        assert!(dom_rejoin.step(true, false, false));
    }

    #[test]
    fn live_wasm_dominance_cutoff_stops_slower_carry_early() -> Result<()> {
        let rom = std::path::Path::new(env!("CARGO_MANIFEST_DIR"))
            .ancestors()
            .map(|p| p.join("baserom.jp.z64"))
            .find(|p| p.is_file());
        let Some(rom) = rom else {
            eprintln!("live WASM dominance cutoff test skipped: baserom.jp.z64 not found");
            return Ok(());
        };
        let game_gen = obrrt_core::version::generator(rom.to_str().unwrap())?;
        let mut game = game_gen.create_game()?;

        // Boot straight into Castle Grounds until Mario is controllable and still.
        let mut frame = 0u32;
        for i in 0..1680u32 {
            let mut b = 0u16;
            if (150..160).contains(&i) || (200..300).contains(&i) {
                b = obrrt_core::buttons::START_BUTTON;
            }
            if i % 2 == 0 {
                b = obrrt_core::buttons::A_BUTTON;
            }
            game.step_game(GamePad::new(b, 0, 0))?;
            frame += 1;
        }
        let mut st = read_state(&game, frame, false);
        while !st.controllable() || st.modal() || st.forward_vel.abs() > 0.5 {
            let b = if !st.controllable() && (frame & 1) == 0 {
                obrrt_core::buttons::A_BUTTON
            } else {
                0
            };
            game.step_game(GamePad::new(b, 0, 0))?;
            frame += 1;
            st = read_state(&game, frame, false);
        }
        let base_save = game.save_state();
        let base_frame = frame;

        // Record a 700-frame incumbent route oscillating gently on flat Castle Grounds so all
        // 700 frames stay controllable (exceeding PROP_STALE_GRACE + PROP_STALE_CUTOFF = 624).
        let tree = Tree::load(ROOT)?;
        let cfg = Config::new(sm64_ai::noise::Variant::named("pink").unwrap());
        let mut ref_inputs = vec![GamePad::default()];
        let mut ref_sts = vec![read_state(&game, base_frame, false)];
        for k in 1..=700usize {
            let pad = if ((k - 1) / 25) % 2 == 0 {
                GamePad::new(0, 70, 0)
            } else {
                GamePad::new(0, -70, 0)
            };
            game.step_game(pad)?;
            ref_inputs.push(pad);
            ref_sts.push(read_state(&game, base_frame + k as u32, false));
        }
        let route = Route::new("grounds_inc".into(), 0, ref_inputs, &ref_sts, &tree);

        // Build a Worker to invoke `carry_and_repair` from `base_save`:
        use rand::SeedableRng;
        let mut w = Worker {
            game: game_gen.create_game()?,
            ga: obrrt_search::ga::Worker::new(&game_gen)?,
            last_node: u32::MAX,
            last_zone: u32::MAX,
        };
        let mut rng = SmallRng::seed_from_u64(42);

        // Case A: SLOWER start (`start_frame = base_frame + 10 >= route.pts[j].frame`):
        // dominance cutoff MUST abort around 624 frames instead of burning all 700 frames!
        w.ga.tmp.load_state(&base_save)?;
        let mut inv_slow = InverseCounters::default();
        let (slow_pads, _) = carry_and_repair(
            &mut w,
            &tree,
            &route,
            &cfg,
            Vec::new(),
            base_frame + 10,
            0,
            700,
            0,
            0,
            &mut rng,
            &mut inv_slow,
        )?;
        assert_eq!(inv_slow.dom_cutoffs, 1, "slower carry must record a dominance cutoff");
        assert!(
            slow_pads.len() >= PROP_STALE_GRACE + PROP_STALE_CUTOFF
                && slow_pads.len() <= PROP_STALE_GRACE + PROP_STALE_CUTOFF + 5,
            "slower carry should abort right at ~624f, got {}f",
            slow_pads.len()
        );

        // Case B: FASTER start (`start_frame = base_frame - 5 < route.pts[j].frame`):
        // beating reference frame all the way -> runs the full 700-frame suffix with 0 cutoffs!
        w.ga.tmp.load_state(&base_save)?;
        let mut inv_fast = InverseCounters::default();
        let (fast_pads, _) = carry_and_repair(
            &mut w,
            &tree,
            &route,
            &cfg,
            Vec::new(),
            base_frame - 5,
            0,
            700,
            0,
            0,
            &mut rng,
            &mut inv_fast,
        )?;
        assert_eq!(inv_fast.dom_cutoffs, 0, "faster carry must NOT trigger dominance cutoff");
        assert_eq!(
            fast_pads.len(),
            700,
            "faster carry should complete the entire 700f suffix, got {}f",
            fast_pads.len()
        );

        // Case C: Verify `try_analytical_rejoin` 600f lookahead reaches a >250f downstream gate
        // (beyond the old 120f cap) by building a 480f out-and-back loop that walks away for 180f
        // and then steers cleanly back to `start_pos` around `k ≈ 360`.
        game.load_state(&base_save)?;
        let mut loop_inputs = vec![GamePad::default()];
        let mut loop_sts = vec![read_state(&game, base_frame, false)];
        let start_pos = loop_sts[0].pos;
        for k in 1..=480usize {
            let pad = if k <= 180 {
                GamePad::new(0, 0, -127)
            } else {
                let cur = loop_sts.last().unwrap();
                let rad = (start_pos[0] - cur.pos[0]).atan2(start_pos[2] - cur.pos[2]);
                let aim = (rad * (65536.0 / std::f32::consts::TAU)).round() as i32 as i16;
                let (sx, sy, _) = obrrt_objectives::inverse::exact_stick_for_yaw(aim, cur.cam_yaw, 31.5);
                GamePad::new(0, sx, sy)
            };
            game.step_game(pad)?;
            loop_inputs.push(pad);
            loop_sts.push(read_state(&game, base_frame + k as u32, false));
        }
        // Confirm the out-and-back loop moves far away during `k <= 200` and returns near start around `k >= 320`.
        let best_ret = (250..=480usize)
            .min_by(|&a, &b| {
                dist(loop_sts[a].pos, start_pos)
                    .partial_cmp(&dist(loop_sts[b].pos, start_pos))
                    .unwrap()
            })
            .unwrap();
        assert!(
            dist(loop_sts[best_ret].pos, start_pos) < 350.0,
            "out-and-back loop should return near start at k={best_ret} (d={:.1}u)",
            dist(loop_sts[best_ret].pos, start_pos)
        );
        let loop_route = Route::new("grounds_loop_600".into(), 0, loop_inputs, &loop_sts, &tree);
        // Set `div_j = 30` (already moved far from start) so `lo = 38..=480` excludes the initial
        // takeoff frames and forces `try_analytical_rejoin` to reach past `div_j + 120` into the
        // `best_ret >= 250` return leg!
        let mut sim_spent = 0u64;
        let rejoin = try_analytical_rejoin(
            &mut game,
            &tree,
            &loop_route,
            &cfg,
            &base_save,
            base_frame,
            0,
            30,
            480,
            160.0,
            0,
            0,
            false,
            None,
            &mut sim_spent,
        );
        let (bridge, matched_k, _) = rejoin
            .expect("try_analytical_rejoin with 600f lookahead must skip directly onto the >250f return leg");
        assert!(!bridge.is_empty());
        assert!(
            matched_k >= 250,
            "expected 600f lookahead to match downstream return gate >= 250 (beyond old 120f cap), got {matched_k}"
        );
        Ok(())
    }

    #[test]
    fn max_exit_frame_open_terminal_revisit_does_not_dominate() {
        // Simulate THI huge (13.1) -> THI tiny (13.2) -> THI huge (13.1) where the
        // route ENDS inside 13.1 (e.g. a live-promoted coins+box trial goal).
        // The earlier exit from 13.1 -> 13.2 must NOT dominate cells in the
        // open terminal 13.1 visit!
        let tree = Tree::load(r#"{"kind":"Root","children":[]}"#).unwrap();
        let mut sts = Vec::new();
        for f in 1u32..=60 {
            let mut s = at(f, (f as f32) * 10.0, 13, 85);
            s.area = if (21..=40).contains(&f) { 2 } else { 1 };
            sts.push(s);
        }
        let r = Route::new("revisit-terminal".into(), 0, vec![GamePad::new(0, 0, 0); sts.len()], &sts, &tree);
        let sp = Speed::new(r);
        // 13.2 exited cleanly at f=41 -> still has an exit ceiling.
        assert_eq!(sp.max_exit_frame((13 << 8) | 2, 85, 0, 0, 0), Some(41));
        // 13.1 was exited at f=21 AND later re-entered at f=41 without exiting -> MUST be None!
        assert_eq!(sp.max_exit_frame((13 << 8) | 1, 85, 0, 0, 0), None);
    }

    #[test]
    fn guide_graft_camera_rotation_and_selection_flags_parity() {
        use obrrt_core::buttons::R_TRIG;
        use obrrt_objectives::inverse::intended_yaw_for_stick;

        // 1. `turned(pad, ref_cam - cur_cam)` preserves exact world intendedYaw across 180-deg flip!
        let p = GamePad::new(0x8000, 0, -127);
        let ref_cam: i16 = 12942;
        let cur_cam: i16 = -32087;
        let (want_yaw, _) = intended_yaw_for_stick(p.stick_x, p.stick_y, ref_cam).unwrap();
        let rot = turned(p, ref_cam as i32 - cur_cam as i32);
        let (got_yaw, _) = intended_yaw_for_stick(rot.stick_x, rot.stick_y, cur_cam).unwrap();
        assert!(
            got_yaw.wrapping_sub(want_yaw).unsigned_abs() <= 250,
            "turned() drifted: want={want_yaw} got={got_yaw} rot={rot:?}"
        );

        // 2. `sync_guide_camera_button` emits R_TRIG once when guide_mode && sf bit 0 differs.
        let cfg = Config::unified(sm64_ai::noise::Variant::named("pink").unwrap());
        let mut cur = at(100, 0.0, 13, 76);
        cur.cam_selection = 0x0005;
        let synced = sync_guide_camera_button(rot, &cur, 0x0004, true, false, false, &cfg);
        assert_ne!(synced.button & R_TRIG, 0);
        // No double-press on consecutive frame!
        let held = sync_guide_camera_button(rot, &cur, 0x0004, true, true, false, &cfg);
        assert_eq!(held.button & R_TRIG, 0);
        // Silent when flags already match or outside guide_mode or synthetic 0 flags.
        cur.cam_selection = 0x0004;
        assert_eq!(sync_guide_camera_button(rot, &cur, 0x0004, true, false, false, &cfg).button & R_TRIG, 0);
        cur.cam_selection = 0x0005;
        assert_eq!(sync_guide_camera_button(rot, &cur, 0x0004, false, false, false, &cfg).button & R_TRIG, 0);
        assert_eq!(sync_guide_camera_button(rot, &cur, 0, true, false, false, &cfg).button & R_TRIG, 0);
    }

    #[test]
    fn guide_transplant_step_pad_rotates_verbatim_stick_and_syncs_r_trig_when_drifted() {
        use obrrt_core::buttons::{A_BUTTON, B_BUTTON, R_TRIG};
        use obrrt_objectives::inverse::intended_yaw_for_stick;

        let tree = Tree::load(ROOT).unwrap();
        let cfg = Config::unified(sm64_ai::noise::Variant::named("pink").unwrap());
        let mut sts = Vec::new();
        let mut ins = Vec::new();
        for f in 0..30u32 {
            let mut s = at(f, f as f32 * 20.0, 28, 43); // CotMC (L28)
            s.cam_yaw = 12942;
            s.cam_selection = 0x0004;
            sts.push(s);
            ins.push(GamePad::new(A_BUTTON | B_BUTTON, 40, -110));
        }
        let route = Route::from_guide_for_version("cotmc_us".into(), ins.clone(), &sts, &tree, 0..30, obrrt_core::Version::Us);

        // Live JP state drifted 90u laterally (well outside inverse_step_pad's 12u rail),
        // rotated camera yaw, and opposite Lakitu/Mario camera bit!
        let mut cur = at(500, 100.0, 28, 43);
        cur.pos[2] = 90.0;
        cur.cam_yaw = -20000;
        cur.cam_selection = 0x0005;

        let pad = guide_transplant_step_pad(&cur, &route, 5, false, &cfg);
        // Preserves exact human buttons (A | B) + injects R_TRIG for camera parity!
        assert_ne!(pad.button & A_BUTTON, 0);
        assert_ne!(pad.button & B_BUTTON, 0);
        assert_ne!(pad.button & R_TRIG, 0);
        // Preserves exact world intendedYaw of the verbatim human stick!
        let (want_yaw, _) = intended_yaw_for_stick(40, -110, 12942).unwrap();
        let (got_yaw, _) = intended_yaw_for_stick(pad.stick_x, pad.stick_y, -20000).unwrap();
        assert!(
            got_yaw.wrapping_sub(want_yaw).unsigned_abs() <= 250,
            "transplant yaw drifted: want={want_yaw} got={got_yaw} pad={pad:?}"
        );
        // Next frame with prev_r_trig=true must NOT double-toggle R_TRIG.
        let pad2 = guide_transplant_step_pad(&cur, &route, 5, true, &cfg);
        assert_eq!(pad2.button & R_TRIG, 0);

        // guide_anchor_state locates the matching CotMC guide point from live St!
        let (idx, d) = route.guide_anchor_state(&cur).expect("guide_anchor_state must match L28");
        assert_eq!(idx, 5);
        assert!((d - 90.0).abs() < 1.0, "expected ~90u dist, got {d}");
    }

    #[test]
    fn guide_walking_turn_clamp_caps_spurious_92deg_turn_and_preserves_intentional_brake() {
        use obrrt_objectives::inverse::{exact_stick_for_yaw, intended_yaw_for_stick};

        let tree = Tree::load(ROOT).unwrap();
        let cfg = Config::unified(sm64_ai::noise::Variant::named("pink").unwrap());
        // Guide walks smoothly along a curve (ACT_WALKING everywhere, NOT braking).
        let mut sts = Vec::new();
        for f in 0..15u32 {
            let mut s = at(f, f as f32 * 28.0, 21, 119); // BitS (L21)
            s.action = 0x0400_0440; // ACT_WALKING
            s.forward_vel = 28.0;
            s.cam_yaw = 0;
            s.yaw = 0;
            sts.push(s);
        }
        // Grafted raw stick has intendedYaw = +92° (+16748 yaw units) relative to cur.yaw = 0.
        let deg92: i16 = 16748;
        let (sx_pos, sy_pos, _) = exact_stick_for_yaw(deg92, 0, 31.0);
        let (sx_neg, sy_neg, _) = exact_stick_for_yaw(-deg92, 0, 31.0);
        let pad_pos = GamePad::new(0, sx_pos, sy_pos);
        let pad_neg = GamePad::new(0, sx_neg, sy_neg);

        let route_pos = Route::from_guide_for_version(
            "bits_curve_pos".into(),
            vec![pad_pos; sts.len()],
            &sts,
            &tree,
            0..15,
            obrrt_core::Version::Us,
        );
        let route_neg = Route::from_guide_for_version(
            "bits_curve_neg".into(),
            vec![pad_neg; sts.len()],
            &sts,
            &tree,
            0..15,
            obrrt_core::Version::Us,
        );

        let cur = sts[5].clone(); // ACT_WALKING, fv=28.0, yaw=0, cam_yaw=0

        // 1. Positive +92° turn in ACT_WALKING (non-braking guide) -> clamped <= 80° (+14563), preserving + sign & full tilt!
        let got_pos = guide_transplant_step_pad(&cur, &route_pos, 5, false, &cfg);
        let (iyaw_pos, imag_pos) = intended_yaw_for_stick(got_pos.stick_x, got_pos.stick_y, cur.cam_yaw).unwrap();
        let dyaw_pos = iyaw_pos.wrapping_sub(cur.yaw);
        assert!(
            dyaw_pos > 12000 && dyaw_pos <= GUIDE_WALK_MAX_TURN_YAW as i16,
            "expected +92° clamped into (12000..=14563], got dyaw={dyaw_pos} pad={got_pos:?}"
        );
        assert!(imag_pos >= 30.0, "expected full-tilt stick magnitude preserved, got {imag_pos}");

        // Also verified through inverse_step_pad (used by Speed::GuideGraft)!
        let inv_pos = inverse_step_pad(&cur, &route_pos, 5, 14, &cfg);
        let (inv_yaw, _) = intended_yaw_for_stick(inv_pos.stick_x, inv_pos.stick_y, cur.cam_yaw).unwrap();
        assert!(inv_yaw.wrapping_sub(cur.yaw).unsigned_abs() <= GUIDE_WALK_MAX_TURN_YAW);

        // 2. Negative -92° turn -> clamped <= 80° preserving negative sign!
        let got_neg = guide_transplant_step_pad(&cur, &route_neg, 5, false, &cfg);
        let (iyaw_neg, _) = intended_yaw_for_stick(got_neg.stick_x, got_neg.stick_y, cur.cam_yaw).unwrap();
        let dyaw_neg = iyaw_neg.wrapping_sub(cur.yaw);
        assert!(
            dyaw_neg < -12000 && dyaw_neg >= -(GUIDE_WALK_MAX_TURN_YAW as i16),
            "expected -92° clamped into [-14563..-12000), got dyaw={dyaw_neg} pad={got_neg:?}"
        );

        // 3. Intentional brake in guide (next frame ACT_TURNING_AROUND or current frame ACT_DECELERATING/ACT_BRAKING):
        // must NOT clamp!
        for brake_act in [0x0000_0443u32, 0x0400_044Au32, 0x0400_0445u32] {
            let mut sts_brake = sts.clone();
            sts_brake[6].action = brake_act; // guide transitions into brake on j+1
            let route_brake = Route::from_guide_for_version(
                "bits_brake".into(),
                vec![pad_pos; sts_brake.len()],
                &sts_brake,
                &tree,
                0..15,
                obrrt_core::Version::Us,
            );
            let got_brake = guide_transplant_step_pad(&cur, &route_brake, 5, false, &cfg);
            assert_eq!(
                got_brake, pad_pos,
                "intentional guide brake ({brake_act:#x}) must pass through unclamped"
            );
        }
    }

    #[test]
    fn solved_escape_boost_ramps_on_stall_and_prefers_off_route_frontier() {
        assert_eq!(solved_escape_boost(0, 0.20), (0.20, 0.0));
        assert_eq!(solved_escape_boost(59, 0.20), (0.20, 0.0));
        let (exp1, esc1) = solved_escape_boost(80, 0.20);
        assert!((exp1 - 0.40).abs() < 1e-6 && (esc1 - 0.20).abs() < 1e-6);
        let (exp2, esc2) = solved_escape_boost(200, 0.20);
        assert!((exp2 - 0.55).abs() < 1e-6 && (esc2 - 0.35).abs() < 1e-6);
        // Never reduces an explicit higher `--speed-explore` setting!
        let (exp_hi, _) = solved_escape_boost(200, 0.70);
        assert!((exp_hi - 0.70).abs() < 1e-6);

        // `select_macro_escape` strongly prefers low-visit off-route cells over incumbent cells.
        use rand::SeedableRng;
        let tree = Tree::load(ROOT).unwrap();
        let mut sts = Vec::new();
        let mut ins = Vec::new();
        for f in 0..30u32 {
            sts.push(at(f, f as f32 * 50.0, 14, 100));
            ins.push(GamePad::default());
        }
        let route = Route::new("ttc_inc".into(), 0, ins, &sts, &tree);
        let sv = dummy_save();
        let mut a = Archive::new(&sv, &sv, tree.key(&sts[0]), 14 * 256 + 1).with_groups(tree.rank(), true);
        let add_st = |a: &mut Archive, s: &St, frames: u32| -> u32 {
            let f = crate::archive::Found {
                key: tree.key(s),
                t: frames.saturating_sub(1) as usize,
                save: None,
                group: tree.group(s),
                busy: false,
                zone: crate::search::zone(s),
                entered: false,
                pos: s.pos.map(|v| v as i16),
                wedges: 8,
                lava_boost: false,
                coin_sig: 0,
                area_mask: 0,
                coins: s.coins,
                star_bits: s.collected(),
                caps: 0,
                ttc_speed: 0,
                act: s.act,
                rng_seed: 0,
                gt_mod64: 0,
                fight_phase: None,
                riding_harvest: false,
            };
            let _ = a.merge(crate::archive::Rollout {
                src: 0,
                node: 0,
                frames: 0,
                p: 0.5,
                inputs: vec![GamePad::default(); frames as usize],
                found: vec![f],
            });
            (a.cells.len() - 1) as u32
        };
        let on_st = sts[10].clone();
        let off_st = at(10, 9000.0, 14, 100);
        let c_on = add_st(&mut a, &on_st, 10);
        let c_off = add_st(&mut a, &off_st, 10);
        a.cells[c_on as usize].visits = 5.0;
        a.cells[c_off as usize].visits = 0.0;

        let sp = Speed::new(route);
        let mut rng = SmallRng::seed_from_u64(17);
        let mut off_picks = 0usize;
        for _ in 0..40 {
            if sp.select_macro_escape(&a, &mut rng, 0, 30) == Some(c_off as usize) {
                off_picks += 1;
            }
        }
        assert!(off_picks >= 35, "select_macro_escape must strongly prefer off-route frontier (got {off_picks}/40)");
    }

    #[test]
    fn coin_gated_auto_graft_rejects_lower_coin_states_on_100c_segments() {
        // 1. Direct predicate checks for BoB (c=81 -> 99c) and BBH (c=68 -> 73c).
        assert!(!guide_graft_coin_ok(81, 99, true, None));
        assert!(!guide_graft_coin_ok(68, 73, true, None));
        assert!(!guide_graft_coin_ok(68, 73, false, None)); // guide_coins >= 50 alone activates gate!
        assert!(guide_graft_coin_ok(71, 73, true, None));   // within 2-coin tolerance
        assert!(guide_graft_coin_ok(100, 99, true, None));  // already >= 100c

        // 100c trial goal activates gate even when guide_coins < 50 & guide_gains_coins == false.
        let mut req = [0u8; 26];
        req[4] = 0x40; // BBH 100c
        let tg_100c = crate::config::TrialGoal::Stars { n: 28, zone: None, req_stars: req, rng: crate::config::RngReqs::NONE };
        assert!(!guide_graft_coin_ok(20, 25, false, Some(tg_100c)));
        assert!(guide_graft_coin_ok(23, 25, false, Some(tg_100c)));

        // Non-coin segment with low coins is unaffected.
        assert!(guide_graft_coin_ok(0, 4, false, None));

        // 2. End-to-end check_guide_graft rejects c=68 cell and queues c=72 cell on a 73c guide!
        let tree = Tree::load(ROOT).unwrap();
        let mut sts = Vec::new();
        let mut ins = Vec::new();
        for f in 0..45u32 {
            let mut s = at(f, f as f32 * 40.0, 4, 27);
            s.coins = 65 + (f as i16 / 2); // rises 65 -> 87 (guide_gains_coins == true)
            sts.push(s);
            ins.push(GamePad::default());
        }
        let route = Route::from_guide_for_version("bbh100c".into(), ins, &sts, &tree, 0..45, obrrt_core::Version::Us);
        assert!(route.guide_gains_coins);
        let sv = dummy_save();
        let mut a = Archive::new(&sv, &sv, tree.key(&sts[0]), 4 * 256 + 1).with_groups(tree.rank(), true);
        let mk_coin_cell = |a: &mut Archive, x: f32, coins: i16, tag: i32| -> u32 {
            let mut k = tree.key(&sts[16]);
            k.push((99, 0, tag));
            let f = crate::archive::Found {
                key: k,
                t: 15,
                save: None,
                group: 0,
                busy: false,
                zone: 4 * 256 + 1,
                entered: false,
                pos: [x as i16, 0, 0],
                wedges: 8,
                lava_boost: false,
                coin_sig: 0,
                area_mask: 0,
                coins,
                star_bits: [0; 26],
                caps: 0,
                ttc_speed: 0,
                act: 0,
                rng_seed: 0,
                gt_mod64: 0,
                fight_phase: None,
                riding_harvest: false,
            };
            let _ = a.merge(crate::archive::Rollout {
                src: 0,
                node: 0,
                frames: 0,
                p: 0.5,
                inputs: vec![GamePad::default(); 16],
                found: vec![f],
            });
            (a.cells.len() - 1) as u32
        };
        // Guide at index 16 is at x=640 with coins=73.
        let c_low = mk_coin_cell(&mut a, 640.0, 68, 1);
        let c_ok = mk_coin_cell(&mut a, 640.0, 72, 2);
        let mut sp = Speed::new(route);
        sp.check_guide_graft(&a, c_low, 0, 100);
        assert_eq!(sp.guide_graft_queue_len(), 0, "c=68 must NOT graft onto c=73 guide point");
        sp.check_guide_graft(&a, c_ok, 0, 100);
        assert_eq!(sp.guide_graft_queue_len(), 1, "c=72 must graft onto c=73 guide point");
        assert_eq!(sp.pop_guide_graft().map(|(cid, _)| cid), Some(c_ok));
    }

    #[test]
    fn turned_for_state_preserves_unarmored_swim_stick_and_rotates_metal_and_land() {
        use obrrt_core::buttons::A_BUTTON;
        use obrrt_objectives::extra::tech::swim::ACT_BREASTSTROKE;

        // Stick purely pitching down (stick_x=0, stick_y=120) under a 90° cam_yaw difference.
        let ref_pad = GamePad::new(A_BUTTON, 0, 120);
        let ref_cam: i16 = 0;

        // 1. Unarmored swimming (`ACT_BREASTSTROKE`, `ACT_SWIMMING_END`, `ACT_FLUTTER_KICK`,
        //    `ACT_WATER_IDLE`): Mario-relative stick MUST NOT be rotated by cam_yaw!
        let mut swim_cur = st([0.0, -500.0, 0.0], 27.5, 23, 2, 0);
        swim_cur.action = ACT_BREASTSTROKE;
        swim_cur.mario_flags = 0;
        swim_cur.cam_yaw = 16384; // 90° camera difference
        for act in [
            ACT_BREASTSTROKE,
            obrrt_objectives::extra::tech::swim::ACT_SWIMMING_END,
            obrrt_objectives::extra::tech::swim::ACT_FLUTTER_KICK,
            0x3000_22C0, // ACT_WATER_IDLE
        ] {
            let mut s = swim_cur.clone();
            s.action = act;
            assert_eq!(
                turned_for_state(ref_pad, ref_cam, &s),
                ref_pad,
                "unarmored swimming (act={act:#x}) must NOT rotate Mario-relative (yaw, pitch) stick by cam_yaw"
            );
        }

        // Also verify guide_transplant_step_pad preserves raw stick underwater.
        let tree = Tree::load(r#"{"kind":"Root","params":{"grid_log2":10}}"#).unwrap();
        let mut sts = vec![swim_cur.clone(), swim_cur.clone()];
        sts[0].cam_yaw = ref_cam;
        sts[1].cam_yaw = ref_cam;
        let route = Route::new("swim".into(), 0, vec![GamePad::default(), ref_pad], &sts, &tree);
        let cfg = crate::config::Config::unified(sm64_ai::noise::Variant::named("pink").unwrap());
        assert_eq!(
            guide_transplant_step_pad(&swim_cur, &route, 0, false, &cfg),
            ref_pad,
            "guide_transplant_step_pad must keep raw swimming stick"
        );

        // 2. Metal Cap underwater (0x0000_0004): normal camera-relative stick rotation!
        let mut metal_cur = swim_cur.clone();
        metal_cur.mario_flags = 0x0000_0004;
        let metal_pad = turned_for_state(ref_pad, ref_cam, &metal_cur);
        assert_eq!(metal_pad, turned(ref_pad, ref_cam as i32 - metal_cur.cam_yaw as i32));
        assert!(metal_pad.stick_x.abs() > 80, "Metal Cap must rotate 90° stick into stick_x: {metal_pad:?}");

        // 3. Dry land walking & airborne jump: normal camera-relative stick rotation!
        for act in [0x0400_0440u32, 0x0300_0880u32] {
            let mut land_cur = st([0.0, 0.0, 0.0], 20.0, 23, 2, 0);
            land_cur.action = act;
            land_cur.cam_yaw = 16384;
            let land_pad = turned_for_state(ref_pad, ref_cam, &land_cur);
            assert_eq!(land_pad, turned(ref_pad, ref_cam as i32 - land_cur.cam_yaw as i32));
            assert!(land_pad.stick_x.abs() > 80, "act={act:#x} must rotate 90° stick into stick_x: {land_pad:?}");
        }
    }

    #[test]
    fn dominated_preserves_distinct_rng_lens_buckets_at_same_frame() {
        let atlas = r#"{
            "kind": "Root",
            "params": { "grid_log2": 10 },
            "children": [
                {
                    "kind": "Stage",
                    "name": "Hub",
                    "params": { "level": 6, "area": 1 },
                    "children": [
                        {
                            "kind": "DeathWarp",
                            "name": "DeathWarp",
                            "params": { "zones": [[6, 1]] }
                        },
                        {
                            "kind": "RngLens",
                            "name": "PrePaintRng",
                            "params": {
                                "level": 6,
                                "area": 1,
                                "center": [100.0, 0.0, 0.0],
                                "radius": 300.0,
                                "rng_buckets": 64,
                                "target_seeds": [53507]
                            }
                        }
                    ]
                }
            ]
        }"#;
        let tree = Tree::load(atlas).unwrap();
        // Loaded route: frames 0..10 in L6A1 (exit to L24A1 at frame 10 -> exit_cap = 10).
        let mut sts = Vec::new();
        for f in 0..15u32 {
            let (lv, area, x) = if f < 10 { (6, 1, f as f32 * 10.0) } else { (24, 1, 0.0) };
            let mut s = st([x, 0.0, 0.0], 20.0, lv, area, 0);
            s.frame = f;
            s.stars = 15;
            s.rng_seed = 0xbbdc;
            sts.push(s);
        }
        let inputs = vec![GamePad::default(); sts.len()];
        let route = Route::new("loaded-rng".into(), 0, inputs, &sts, &tree);
        assert!(!route.rng_lens_ids.is_empty(), "Route must capture Rngspatial Lens ids");
        let sp = Speed::new(route);

        let sv = dummy_save();
        let mut a = Archive::new(&sv, &sv, tree.key(&sts[0]), crate::search::zone(&sts[0]))
            .with_groups(tree.rank(), true);
        let add_at_10 = |a: &mut Archive, s: &St| -> usize {
            let k = tree.key(s);
            let f = crate::archive::Found {
                key: k,
                t: 9,
                save: None,
                group: 0,
                busy: false,
                zone: crate::search::zone(s),
                entered: false,
                pos: [s.pos[0] as i16, s.pos[1] as i16, s.pos[2] as i16],
                wedges: 8,
                lava_boost: false,
                coin_sig: 0,
                area_mask: 0,
                coins: 0,
                star_bits: [0; 26],
                caps: 0,
                ttc_speed: 0,
                act: 0,
                rng_seed: s.rng_seed,
                gt_mod64: 0,
                fight_phase: None,
                riding_harvest: false,
            };
            let _ = a.merge(crate::archive::Rollout {
                src: 0,
                node: 0,
                frames: 0,
                p: 1.0,
                inputs: vec![GamePad::default(); 10],
                found: vec![f],
            });
            a.cells.len() - 1
        };

        // 1. Plain L6A1 cell outside RngLens at f=10 (== exit_cap) IS dominated!
        let mut s_plain = st([2000.0, 0.0, 0.0], 20.0, 6, 1, 0);
        s_plain.stars = 15;
        let c_plain = add_at_10(&mut a, &s_plain);
        assert!(
            sp.dominated(&a, &a.cells[c_plain]),
            "ordinary cell at exit_cap=10 without RngLens key should remain dominated"
        );

        // 2. Active RngLens cell at the SAME frame (f=10, alternate target seed 0xd103 = 53507)
        // MUST NOT be dominated so distinct RngLens buckets survive under --load-m64!
        let mut s_rng = st([100.0, 0.0, 0.0], 20.0, 6, 1, 0);
        s_rng.stars = 15;
        s_rng.rng_seed = 0xd103;
        let c_rng = add_at_10(&mut a, &s_rng);
        assert!(
            !sp.dominated(&a, &a.cells[c_rng]),
            "active RngLens cell at same frame f=10 must NEVER be wiped by exit domination"
        );

        // 3. A live death warp outlasts the route's exit frame, before and after the pickup.
        let mut s_dead = s_plain.clone();
        s_dead.delayed_warp_op = obrrt_core::WARP_OP_DEATH;
        for action in [0x0100_088c, obrrt_core::layout::ACT_FALL_AFTER_STAR_GRAB] {
            s_dead.action = action;
            let c_dead = add_at_10(&mut a, &s_dead);
            assert!(!sp.dominated(&a, &a.cells[c_dead]), "armed cell on {action:#x}");
        }
    }

    #[test]
    fn guide_micro_repair_variants_and_divergence_detection() {
        use obrrt_core::buttons::{A_BUTTON, B_BUTTON};

        // 1. StickJitter clamps cleanly to [-127, 127] and preserves buttons.
        let base = vec![
            GamePad::new(0, 125, -126),
            GamePad::new(A_BUTTON, 10, -20),
            GamePad::new(B_BUTTON, 0, 50),
        ];
        let j = apply_guide_micro_repair(&base, GuideMicroRepair::StickJitter { dx: 6, dy: -6 });
        assert_eq!(j[0], GamePad::new(0, 127, -127));
        assert_eq!(j[1], GamePad::new(A_BUTTON, 16, -26));
        assert_eq!(j[2], GamePad::new(B_BUTTON, 6, 44));

        // 2. ButtonShift shifts buttons 1f earlier (-1) or later (+1) while keeping stick intact.
        let earlier = apply_guide_micro_repair(&base, GuideMicroRepair::ButtonShift { delta: -1 });
        assert_eq!(earlier[0], GamePad::new(A_BUTTON, 125, -126));
        assert_eq!(earlier[1], GamePad::new(B_BUTTON, 10, -20));
        assert_eq!(earlier[2], GamePad::new(B_BUTTON, 0, 50));
        let later = apply_guide_micro_repair(&base, GuideMicroRepair::ButtonShift { delta: 1 });
        assert_eq!(later[0], GamePad::new(0, 125, -126));
        assert_eq!(later[1], GamePad::new(0, 10, -20));
        assert_eq!(later[2], GamePad::new(A_BUTTON, 0, 50));

        // 3. Divergence triggers on ground->air mismatch (e.g. BitS 0.46u ledge slip ACT_WALKING->ACT_FREEFALL)
        //    ONLY after clean_streak >= 10!
        let tree = Tree::load(ROOT).unwrap();
        let mut ref_st = st([100.0, 500.0, 200.0], 32.0, 21, 1, 0);
        ref_st.action = 0x0400_0440; // ACT_WALKING (grounded)
        let route = Route::from_guide_for_version(
            "bits".into(),
            vec![GamePad::default(); 2],
            &[ref_st.clone(), ref_st.clone()],
            &tree,
            0..2,
            obrrt_core::Version::Us,
        );
        let rp = &route.pts[0];
        assert!(!rp.airborne);

        let mut slipped = ref_st.clone();
        slipped.pos[0] += 0.46;
        slipped.action = 0x0100_088C; // ACT_FREEFALL (airborne!)
        assert!(!guide_transplant_diverged(&slipped, rp, 9), "must wait for clean_streak >= 10");
        assert!(guide_transplant_diverged(&slipped, rp, 10), "0.46u ledge freefall after >=10 clean frames must trigger micro-repair");
        assert!(!guide_transplant_diverged(&ref_st, rp, 25), "clean grounded match must not trigger repair");
    }

    /// Drawing inside the comparison gave the last of N equal lanes half the picks.
    #[test]
    fn milestone_lanes_are_picked_without_order_bias() {
        use rand::SeedableRng;

        let tree = Tree::load(ROOT).unwrap();
        let sts: Vec<St> = (0..40u32)
            .map(|f| {
                let mut s = st([f as f32 * 10.0, 0.0, 0.0], 20.0, 21, 1, 0);
                s.frame = f;
                s
            })
            .collect();
        let pads = vec![GamePad::default(); sts.len()];
        let guide = Route::from_guide_for_version(
            "guide".into(), pads.clone(), &sts, &tree, 0..sts.len() as u32, obrrt_core::Version::Us,
        );
        let sv = dummy_save();
        // Object 1 is a Stage, whose red coins (field 4) give equal progress in four lanes.
        let mut a = Archive::new(&sv, &sv, vec![(0, 0, 0)], 0)
            .with_groups(vec![0, 1], true)
            .with_milestone_masks(
                vec![0, 1], vec![], vec![], vec![], vec![false, true], vec![], vec![], vec![None, Some(1)],
            );
        let cells: Vec<usize> = (0..4)
            .map(|i| {
                let f = crate::archive::Found { key: vec![(0, 0, 1), (1, 0, i), (1, 4, 3)], group: 1, wedges: 8, ..Default::default() };
                a.insert(f, 1000, 0, &vec![GamePad::default(); 1000], false).unwrap().0
            })
            .collect();
        a.trial_from = 500;
        assert_eq!(a.groups[1].lanes.len(), 4);
        assert!(a.groups[1].lanes.iter().all(|l| l.sub_prog == 15));

        let mut rng = SmallRng::seed_from_u64(4);
        let mut hits = [0u32; 4];
        for _ in 0..20_000 {
            hits[thompson_lane(&a.groups[1].lanes, &[0, 1, 2, 3], &mut rng).unwrap()] += 1;
        }
        assert!(hits.iter().all(|n| (4700..5300).contains(n)), "{hits:?}");

        // Both `Speed::select` modes: 15% of the draws go through the lanes.
        for route in [guide, Route::new("route".into(), 0, pads, &sts, &tree)] {
            let sp = Speed::new(route);
            let mut hits = [0u32; 4];
            for _ in 0..40_000 {
                let c = sp.select(&a, &mut rng, 0, 0).unwrap();
                hits[cells.iter().position(|&i| i == c).unwrap()] += 1;
            }
            assert!(hits.iter().all(|n| (9_600..10_400).contains(n)), "guide={} {hits:?}", sp.route.guide_mode);
        }
    }

    #[test]
    fn select_in_window_and_guide_mode_clamp_to_trial_from_without_prefix_starvation() {
        use rand::SeedableRng;

        let tree = Tree::load(ROOT).unwrap();
        let mut sts = Vec::new();
        for f in 0..120u32 {
            let mut s = st([f as f32 * 10.0, 0.0, 0.0], 20.0, 21, 1, 0);
            s.frame = f;
            sts.push(s);
        }
        let route = Route::from_guide_for_version(
            "bits_guide".into(),
            vec![GamePad::default(); sts.len()],
            &sts,
            &tree,
            0..sts.len() as u32,
            obrrt_core::Version::Us,
        );
        let sp = Speed::new(route);
        let sv = dummy_save();
        let mut a = Archive::new(&sv, &sv, tree.key(&sts[0]), crate::search::zone(&sts[0]));
        a.trial_from = 1000;

        // Flood 400 prefix cells at frames < 1000 plus 4 active cells at frames 1000..1030.
        let push_cell = |a: &mut Archive, frame: u32, tag: i32, x: f32| {
            let mut k = tree.key(&sts[10]);
            k.push((99, 0, tag));
            let f = crate::archive::Found {
                key: k,
                t: (frame - 1) as usize,
                save: None,
                group: 0,
                busy: false,
                zone: 21 * 256 + 1,
                entered: false,
                pos: [x as i16, 0, 0],
                wedges: 8,
                lava_boost: false,
                coin_sig: 0,
                area_mask: 0,
                coins: 0,
                star_bits: [0; 26],
                caps: 0,
                ttc_speed: 0,
                act: 0,
                rng_seed: 0,
                gt_mod64: 0,
                fight_phase: None,
                riding_harvest: false,
            };
            let _ = a.merge(crate::archive::Rollout {
                src: 0,
                node: 0,
                frames: 0,
                p: 1.0,
                inputs: vec![GamePad::default(); frame as usize],
                found: vec![f],
            });
        };
        for i in 1..=400u32 {
            push_cell(&mut a, i, i as i32, 100.0);
        }
        for k in 0..4u32 {
            push_cell(&mut a, 1000 + k * 10, 10_000 + k as i32, 100.0 + k as f32 * 100.0);
        }

        let mut rng = rand::rngs::SmallRng::seed_from_u64(42);
        let mut picked_frames = std::collections::HashSet::new();
        for _ in 0..64 {
            let cid = sp.select(&a, &mut rng, 0, 0).expect("must select an active >=1000 cell");
            let fr = a.cells[cid].frames;
            assert!(fr >= 1000, "selected prefix frame {fr} < trial_from=1000!");
            picked_frames.insert(fr);
        }
        assert!(
            picked_frames.len() >= 2,
            "reservoir fallback must sample across active >=1000 cells, not stick to one cell: {picked_frames:?}"
        );
    }

    #[test]
    fn negative_speed_blj_walking_clamp_and_transplant_preserve_speed_and_curve() {
        // Synthetic unit check: backward BLJ walking (`ACT_WALKING`, `fv = -255.9`)
        // clamps >80° sticks cleanly into `cur.yaw ± 0x800` at low stick magnitude
        // (preserving exact SM64 `approach_s32` turn sign & `-255.9` speed) and
        // `guide_transplant_step_pad` applies lateral cross-track correction for `<= 15u` offsets.
        let version = obrrt_core::version::Version::Jp;
        let mk_st = |pos: [f32; 3], yaw: i16| St {
            pos,
            vel: [42.0, 0.0, 252.0],
            forward_vel: -255.9,
            yaw,
            cam_yaw: 0,
            cam_selection: 0x4,
            action: ACT_WALKING,
            level: 21,
            area: 1,
            stars: 119,
            keys: 2,
            coins: 11,
            lives: 4,
            health: 0x880,
            dialog: -1,
            menu_mode: -1,
            ..Default::default()
        };
        let tree = Tree::load(r#"{"kind":"Root","params":{}}"#).unwrap();
        let st0 = mk_st([7656.052, 4515.012, -1834.171], -31046);
        let st1 = mk_st([7648.289, 4503.513, -1593.277], 32442);
        let route = Route::from_guide_for_version(
            "synth_bits_blj".into(),
            vec![GamePad::default(), GamePad::new(obrrt_core::buttons::A_BUTTON, 11, -12)],
            &[st0.clone(), st1],
            &tree,
            0..2,
            version,
        );

        let mut cur = mk_st([7662.0, 4515.0, -1834.0], -31046); // ~6u east of guide rail
        let cfg = Config::unified(sm64_ai::noise::Variant::named("pink").unwrap());
        // A matched backward walk must transplant the actual stick. Clamping
        // even without drift changed the SL igloo line before the Spindrift.
        let expected = GamePad::new(obrrt_core::buttons::A_BUTTON, 11, -12);
        assert_eq!(guide_transplant_step_pad(&st0, &route, 0, false, &cfg), expected);
        assert_eq!(inverse_step_pad(&st0, &route, 0, 1, &cfg), expected);

        let pad = guide_transplant_step_pad(&cur, &route, 0, false, &cfg);
        assert_eq!(pad.button & obrrt_core::buttons::A_BUTTON, obrrt_core::buttons::A_BUTTON);
        let (iyaw, imag) = obrrt_objectives::inverse::intended_yaw_for_stick(
            pad.stick_x,
            pad.stick_y,
            cur.cam_yaw,
        )
        .expect("backward BLJ transplant must produce a non-zero steering stick");
        let dyaw = iyaw.wrapping_sub(cur.yaw);
        assert!(
            dyaw < 0 && dyaw.unsigned_abs() >= 0x800 && dyaw.unsigned_abs() <= 0x1000 + 256,
            "clamped backward BLJ turn must guarantee full -0x800 turn within ±0x1000, got dyaw={dyaw}"
        );
        assert!(imag > 0.0 && imag <= 14.0, "expected low-magnitude BLJ stick, got {imag:.2}");

        // Direct clamp check on extreme 150° input while backward walking:
        cur.pos = st0.pos;
        let clamped = clamp_guide_walking_turn_pad(GamePad::new(0, 11, -12), &cur, &route, 0);
        let (cyaw, _) = obrrt_objectives::inverse::intended_yaw_for_stick(
            clamped.stick_x,
            clamped.stick_y,
            cur.cam_yaw,
        )
        .unwrap();
        let cdyaw = cyaw.wrapping_sub(cur.yaw);
        assert!(
            cdyaw < 0 && cdyaw.unsigned_abs() >= 0x800 && cdyaw.unsigned_abs() <= 0x1000 + 256,
            "backward walking clamp must map saturated -26751 turn onto guaranteed -0x800 (aim -0x1000), got {cdyaw}"
        );

        // Live JP SM64 WASM verification on `seed_bits_blj_m4f_k5_127386.m64` vs `master_live`
        // (runs whenever JP ROM + both movies exist on disk).
        let root = std::path::Path::new(env!("CARGO_MANIFEST_DIR"));
        let rom = root.ancestors().map(|p| p.join("baserom.jp.z64")).find(|p| p.is_file());
        let seed_m64 = root
            .ancestors()
            .map(|p| p.join("venturi/runs/ds_swarm/bbh_s1_banker/seed_bits_blj_m4f_k5_127386.m64"))
            .find(|p| p.is_file());
        let ref_m64 = root
            .ancestors()
            .map(|p| p.join("venturi/runs/ds_swarm/master_live_120star_jp.m64"))
            .find(|p| p.is_file());
        let (Some(rom), Some(seed_m64), Some(ref_m64)) = (rom, seed_m64, ref_m64) else {
            return;
        };
        let game_gen = obrrt_core::version::generator(rom.to_str().unwrap()).unwrap();
        let seed_pads = crate::util::load_m64(seed_m64.to_str().unwrap()).unwrap();
        let ref_pads = crate::util::load_m64(ref_m64.to_str().unwrap()).unwrap();
        let live_ver = obrrt_core::version::current();

        let mut g_ref = game_gen.create_game().unwrap();
        // Earlier stars can move the curve in master_live. Locate the same
        // BitS walking state as the synthetic fixture before taking guide inputs.
        let mut start = None;
        for (i, &pad) in ref_pads.iter().enumerate() {
            g_ref.step_game(pad).unwrap();
            if ref_pads.len() - i > 3000 {
                continue;
            }
            let st = read_phase_state(&g_ref, (i + 1) as u32, false, live_ver);
            if st.level == st0.level && st.action == ACT_WALKING && dist(st.pos, st0.pos) < 1.0 {
                start = Some(i + 1);
                break;
            }
        }
        let start = start.expect("missing BitS backward walking curve in master_live");
        let curve = g_ref.save_state();
        let mut ref_sts = Vec::with_capacity(46);
        let mut ref_slice = vec![GamePad::default()];
        for (k, &p) in ref_pads[start..start + 45].iter().enumerate() {
            ref_sts.push(read_phase_state(&g_ref, (start + k) as u32, false, live_ver));
            ref_slice.push(p);
            g_ref.step_game(p).unwrap();
        }
        ref_sts.push(read_phase_state(&g_ref, (start + 45) as u32, false, live_ver));
        let live_route = Route::from_guide_for_version(
            "master_live_bits".into(),
            ref_slice,
            &ref_sts,
            &tree,
            start as u32..(start + 45) as u32,
            live_ver,
        );

        // The seed starts 0.64 units from the guide. Track the first six steps.
        let mut g_s = game_gen.create_game().unwrap();
        for &p in &seed_pads {
            g_s.step_game(p).unwrap();
        }
        let last = live_route.pts.len() - 1;
        for k in 0..6usize {
            let st = read_phase_state(&g_s, (seed_pads.len() + k) as u32, false, live_ver);
            assert_eq!(
                st.action, ACT_WALKING,
                "seed k={k} (f={}): must stay in ACT_WALKING on backward BLJ curve (fv={:.2}, pos={:?})",
                seed_pads.len() + k, st.forward_vel, st.pos
            );
            assert!(
                st.forward_vel < -250.0,
                "seed k={k}: backward BLJ speed must be preserved, got fv={:.2}",
                st.forward_vel
            );
            let pad = inverse_step_pad(&st, &live_route, k, last, &cfg);
            g_s.step_game(pad).unwrap();
        }

        // Transplant the guide inputs across all ten backward walking frames.
        let mut g_m = g_ref;
        g_m.load_state(&curve).unwrap();
        for k in 0..10usize {
            let st = read_phase_state(&g_m, (start + k) as u32, false, live_ver);
            assert_eq!(
                st.action, ACT_WALKING,
                "master k={k}: must stay in ACT_WALKING across backward BLJ curve (fv={:.2})",
                st.forward_vel
            );
            assert!(st.forward_vel < -245.0, "master k={k}: expected fv < -245, got {:.2}", st.forward_vel);
            let pad = guide_transplant_step_pad(&st, &live_route, k, false, &cfg);
            g_m.step_game(pad).unwrap();
        }
    }

    #[test]
    fn cross_cam_selection_r_trig_strip_pos_feedback_and_live_ttc_blueswitch() {
        use obrrt_core::buttons::{A_BUTTON, B_BUTTON, R_TRIG};
        use obrrt_objectives::inverse::intended_yaw_for_stick;

        let tree = Tree::load(ROOT).unwrap();
        let cfg = Config::unified(sm64_ai::noise::Variant::named("pink").unwrap());

        // 1. `sync_guide_camera_button` strips `R_TRIG` when bit 2 (`0x0004`, Lakitu Stop vs
        //    Lakitu Mario) disagrees, while preserving bit-0 sync when bit 2 matches!
        let mut cur = at(100, 0.0, 14, 112);
        let pad_with_r = GamePad::new(B_BUTTON | R_TRIG, -46, -34);
        cur.cam_selection = 0x0000; // Lakitu Stop (`cf=0`)
        let stripped = sync_guide_camera_button(pad_with_r, &cur, 0x0005, true, false, false, &cfg);
        assert_eq!(stripped.button & R_TRIG, 0, "cf=0 vs cf=5 must strip R_TRIG to prevent 17k snap");
        assert_ne!(stripped.button & B_BUTTON, 0, "other buttons must remain intact");
        let stripped_cf4 = sync_guide_camera_button(pad_with_r, &cur, 0x0004, true, false, false, &cfg);
        assert_eq!(stripped_cf4.button & R_TRIG, 0, "cf=0 vs cf=4 must strip R_TRIG");
        // Bit 2 matches (`0x0005` vs `0x0004`): bit 0 still injects `R_TRIG`!
        cur.cam_selection = 0x0005;
        let bit0_sync = sync_guide_camera_button(GamePad::new(0, 10, -20), &cur, 0x0004, true, false, false, &cfg);
        assert_ne!(bit0_sync.button & R_TRIG, 0, "matching bit 2 with differing bit 0 must still sync R_TRIG");
        // Outside guide_mode, pad is untouched.
        cur.cam_selection = 0x0000;
        assert_eq!(sync_guide_camera_button(pad_with_r, &cur, 0x0005, false, false, false, &cfg), pad_with_r);

        // 2. `guide_transplant_step_pad` bounded closed-loop heading feedback when `cur.cam_yaw != rp.cam_yaw`:
        let mut sts = Vec::new();
        let mut ins = Vec::new();
        for f in 0..10u32 {
            let mut s = at(f, 0.0, 14, 112);
            s.pos = [0.0, 0.0, f as f32 * 16.0];
            s.vel = [0.0, 0.0, 16.0];
            s.forward_vel = 16.0;
            s.action = ACT_WALKING;
            s.cam_yaw = 4000;
            s.cam_selection = 0x0004;
            sts.push(s);
            // Forward (+Z, world yaw = 0) at ref cam_yaw = 4000.
            let (sx, sy, _) = obrrt_objectives::inverse::exact_stick_for_yaw(0, 4000, 31.5);
            ins.push(GamePad::new(A_BUTTON, sx, sy));
        }
        let route = Route::from_guide_for_version("ttc_corr".into(), ins, &sts, &tree, 0..10, obrrt_core::Version::Jp);

        // Drifted 4.0u west (`x = -4.0`) with different camera yaw (`cam_yaw = 0 != 4000`):
        // must nudge intended_yaw eastward (`> 0`) within `±0x0600` (`±1536`)!
        let mut drifted = sts[4].clone();
        drifted.pos[0] = -4.0;
        drifted.cam_yaw = 0;
        drifted.cam_selection = 0x0000;
        let nudged = guide_transplant_step_pad(&drifted, &route, 4, false, &cfg);
        let (nyaw, nmag) = intended_yaw_for_stick(nudged.stick_x, nudged.stick_y, drifted.cam_yaw).unwrap();
        assert!(
            nyaw > 200 && nyaw <= GUIDE_TRANSPLANT_POS_CORR_MAX_YAW + 256,
            "west drift must nudge heading eastward within ±0x0600, got nyaw={nyaw}"
        );
        assert!(nmag >= 30.0, "full-tilt magnitude must be preserved, got {nmag:.1}");

        // Step-edge `cur.action != rp.action` at `dp < 20.0` triggers micro-repair while benign walk/decel does not.
        let mut step_edge = sts[4].clone();
        step_edge.pos[0] += 1.0;
        step_edge.action = 0x0088_0456; // ACT_DIVE_SLIDE (grounded) vs ACT_WALKING (grounded)
        assert!(guide_transplant_diverged(&step_edge, &route.pts[4], 10));
        step_edge.action = 0x0400_044A; // ACT_DECELERATING (walk family)
        assert!(!guide_transplant_diverged(&step_edge, &route.pts[4], 10));

        // 3. Live JP SM64 WASM regression on `ttc_blueswitch_m4f_121415.m64` vs `master_live`:
        //    verifies `R_TRIG` stripping + closed-loop heading feedback avoid the 17,000-unit
        //    camera snap at `f=121,430` (`master@121,434`) and stay tightly locked past `f=121,435`!
        let root = std::path::Path::new(env!("CARGO_MANIFEST_DIR"));
        let rom = root.ancestors().map(|p| p.join("baserom.jp.z64")).find(|p| p.is_file());
        let seed_m64 = root
            .ancestors()
            .map(|p| p.join("venturi/runs/ds_swarm/us_backport/jp_zone12/ttc_blueswitch_m4f_121415.m64"))
            .find(|p| p.is_file());
        let ref_m64 = root
            .ancestors()
            .map(|p| p.join("venturi/runs/ds_swarm/master_live_120star_jp.m64"))
            .find(|p| p.is_file());
        let (Some(rom), Some(seed_m64), Some(ref_m64)) = (rom, seed_m64, ref_m64) else {
            return;
        };
        let game_gen = obrrt_core::version::generator(rom.to_str().unwrap()).unwrap();
        let seed_pads = crate::util::load_m64(seed_m64.to_str().unwrap()).unwrap();
        let ref_pads = crate::util::load_m64(ref_m64.to_str().unwrap()).unwrap();
        let live_ver = obrrt_core::version::current();

        // Build guide route from `master_live` f=121,420..121,455 (aligned with `seed@121,416`!).
        let mut g_ref = game_gen.create_game().unwrap();
        for &p in &ref_pads[..121_420] {
            g_ref.step_game(p).unwrap();
        }
        let mut ref_sts = Vec::with_capacity(36);
        let mut ref_slice = Vec::with_capacity(36);
        ref_slice.push(GamePad::default());
        for k in 0..35usize {
            ref_sts.push(read_phase_state(&g_ref, (121_420 + k) as u32, false, live_ver));
            let p = ref_pads[121_420 + k];
            ref_slice.push(p);
            g_ref.step_game(p).unwrap();
        }
        ref_sts.push(read_phase_state(&g_ref, 121_455, false, live_ver));
        let live_route = Route::from_guide_for_version(
            "master_live_ttc".into(),
            ref_slice,
            &ref_sts,
            &tree,
            121_420..121_455,
            live_ver,
        );

        let mut g_s = game_gen.create_game().unwrap();
        for &p in &seed_pads {
            g_s.step_game(p).unwrap();
        }
        let mut prev_r = false;
        let mut prev_cam_yaw: Option<i16> = None;
        let mut max_cam_step = 0u16;
        let mut max_pos_err_through_121431 = 0.0f32;
        let mut err_at_121430 = f32::INFINITY;
        for k in 0..20usize {
            let st = read_phase_state(&g_s, (seed_pads.len() + k) as u32, false, live_ver);
            let rp = &live_route.pts[k];
            if let Some(pc) = prev_cam_yaw {
                max_cam_step = max_cam_step.max(st.cam_yaw.wrapping_sub(pc).unsigned_abs());
            }
            prev_cam_yaw = Some(st.cam_yaw);
            let pos_err = dist(st.pos, rp.pos);
            if k <= 15 {
                max_pos_err_through_121431 = max_pos_err_through_121431.max(pos_err);
                assert_eq!(
                    st.action, rp.action,
                    "k={k} (f={}): action must match master_live through f=121,431",
                    seed_pads.len() + k
                );
            }
            if k == 14 {
                err_at_121430 = pos_err;
            }
            let pad = guide_transplant_step_pad(&st, &live_route, k, prev_r, &cfg);
            if k == 14 {
                assert_eq!(
                    pad.button & R_TRIG,
                    0,
                    "f=121,430 (cf=0 vs cf=5) must strip ref R_TRIG to prevent 17,000-unit camera snap"
                );
            }
            prev_r = (pad.button & R_TRIG) != 0;
            g_s.step_game(pad).unwrap();
        }
        assert!(
            max_cam_step < 2000,
            "must NOT hit 17,000-unit Fixed/Stop camera snap across f=121,416..121,436 (got max_cam_step={max_cam_step})"
        );
        assert!(
            max_pos_err_through_121431 < 1.0 && err_at_121430 < 0.25,
            "closed-loop heading feedback must lock TTC blueswitch through f=121,431 (got max={max_pos_err_through_121431:.2}u, at_121430={err_at_121430:.2}u)"
        );
    }

    #[test]
    fn guide_transplant_widened_feedback_phase_resync_and_live_us_blue_coins() {
        use obrrt_core::buttons::{A_BUTTON, R_TRIG};
        use obrrt_objectives::inverse::intended_yaw_for_stick;

        let tree = Tree::load(ROOT).unwrap();
        let cfg = Config::unified(sm64_ai::noise::Variant::named("pink").unwrap());

        // 1. Widened closed-loop feedback (`0.15..90.0u`): `hdist = 50.0u` (previously shut off
        //    above 25u) now smoothly nudges heading toward `rp.pos + 2*rp.vel` within `±0x0600`!
        let mut sts = Vec::new();
        let mut ins = Vec::new();
        for f in 0..15u32 {
            let mut s = at(f, 0.0, 14, 112);
            s.pos = [0.0, 0.0, f as f32 * 40.0];
            s.vel = [0.0, 0.0, 40.0];
            s.forward_vel = 40.0;
            s.action = ACT_WALKING;
            s.coins = 38 + (f as i16 / 3) * 5;
            s.cam_yaw = 4000;
            s.cam_selection = 0x0004;
            sts.push(s);
            let (sx, sy, _) = obrrt_objectives::inverse::exact_stick_for_yaw(0, 4000, 31.5);
            ins.push(GamePad::new(A_BUTTON, sx, sy));
        }
        let route = Route::from_guide_for_version("ttc_resync".into(), ins, &sts, &tree, 0..15, obrrt_core::Version::Us);

        let mut drifted50 = sts[8].clone();
        drifted50.pos[0] = -50.0; // hdist = 50.0u in (25, 90)
        drifted50.cam_yaw = 0;
        drifted50.cam_selection = 0x0000;
        let nudged50 = guide_transplant_step_pad(&drifted50, &route, 8, false, &cfg);
        let (nyaw50, nmag50) = intended_yaw_for_stick(nudged50.stick_x, nudged50.stick_y, drifted50.cam_yaw).unwrap();
        assert!(
            nyaw50 > 500 && nyaw50 <= GUIDE_TRANSPLANT_POS_CORR_MAX_YAW + 256,
            "hdist=50u west drift must nudge heading eastward within ±0x0600, got nyaw={nyaw50}"
        );
        assert!(nmag50 >= 30.0, "full-tilt stick magnitude preserved at hdist=50u, got {nmag50:.1}");

        // 2. Along-track phase re-sync (`guide_transplant_phase_resync_j`):
        //    Mario trails `j=8` by 2 frames (`pos = sts[6].pos`, `dist(j)=80u`, `dist(j-2)=0u < 0.6*80u`):
        //    must re-sync to `Some(6)`! Also respects `min_j`, coin guard, and action class.
        let mut lagged = sts[6].clone();
        lagged.coins = sts[8].coins; // >= route.pts[6].coins
        assert_eq!(guide_transplant_phase_resync_j(&lagged, &route, 8, 2), Some(6));
        // Never regresses past `min_j`:
        assert_eq!(guide_transplant_phase_resync_j(&lagged, &route, 8, 7), Some(7));
        assert_eq!(guide_transplant_phase_resync_j(&lagged, &route, 8, 8), None);
        // Coin guard blocks resync if `cur.coins < cp.coins`:
        let mut low_coins = lagged.clone();
        low_coins.coins = 0;
        assert_eq!(guide_transplant_phase_resync_j(&low_coins, &route, 8, 2), None);
        // Action class guard blocks ground->air resync:
        let mut air_lag = lagged.clone();
        air_lag.action = 0x0100_088C; // ACT_FREEFALL (airborne) vs grounded route
        assert_eq!(guide_transplant_phase_resync_j(&air_lag, &route, 8, 2), None);
        // Timed landing action (`ACT_FREEFALL_LAND`) requires strict `< 0.40 * cur_d`
        // (accepts genuine 2f lag `cd=0`, rejects minor sub-frame `cd=0.50*cur_d`):
        let mut land_sts = sts.clone();
        for s in &mut land_sts {
            s.action = 0x0400_0471; // ACT_FREEFALL_LAND
        }
        let land_route = Route::from_guide_for_version(
            "ttc_land".into(),
            route.inputs.clone(),
            &land_sts,
            &tree,
            0..15,
            obrrt_core::Version::Us,
        );
        let mut land_lag = land_sts[6].clone();
        land_lag.coins = land_sts[8].coins;
        assert_eq!(guide_transplant_phase_resync_j(&land_lag, &land_route, 8, 2), Some(6));
        let mut land_sub = land_sts[8].clone();
        land_sub.pos = [16.0, 0.0, 8.0 * 40.0 - 30.0]; // cur_d=34.0u, dist(j-1)=18.9u (0.56 > 0.40)
        assert_eq!(guide_transplant_phase_resync_j(&land_sub, &land_route, 8, 2), None);

        // 3. Live US SM64 WASM regression on `US_ttc_blueswitch_clean_120998.m64` vs `7310M`:
        //    verifies widened feedback + along-track phase resync collect ALL 7 Blue Coins (`c=73`)!
        let root = std::path::Path::new(env!("CARGO_MANIFEST_DIR"));
        let rom_us = root.ancestors().map(|p| p.join("baserom.us.z64")).find(|p| p.is_file());
        let seed_us = root
            .ancestors()
            .map(|p| p.join("venturi/runs/ds_swarm/us_backport/jp_zone12/US_ttc_blueswitch_clean_120998.m64"))
            .find(|p| p.is_file());
        let ref_us = std::path::Path::new("/workspaces/sm64-combined/sm64-binds/tas/tasvideos-7310M-120star.m64");
        let (Some(rom_us), Some(seed_us), true) = (rom_us, seed_us, ref_us.is_file()) else {
            return;
        };
        let rom_bytes = std::fs::read(&rom_us).unwrap();
        let game_gen = sm64_binds::SM64GameGenerator::new(rom_bytes).unwrap();
        let seed_pads = crate::util::load_m64(seed_us.to_str().unwrap()).unwrap();
        let ref_pads = crate::util::load_m64(ref_us.to_str().unwrap()).unwrap();

        // Build US guide route from `7310M` f=121,003..121,115 (aligned with `seed@120,999`!).
        let mut g_ref = game_gen.create_game().unwrap();
        for &p in &ref_pads[..121_003] {
            g_ref.step_game(p).unwrap();
        }
        let mut ref_sts = Vec::with_capacity(113);
        let mut ref_slice = Vec::with_capacity(113);
        ref_slice.push(GamePad::default());
        for k in 0..112usize {
            ref_sts.push(read_phase_state(&g_ref, (121_003 + k) as u32, false, obrrt_core::Version::Us));
            let p = ref_pads[121_003 + k];
            ref_slice.push(p);
            g_ref.step_game(p).unwrap();
        }
        ref_sts.push(read_phase_state(&g_ref, 121_115, false, obrrt_core::Version::Us));
        let live_route = Route::from_guide_for_version(
            "7310M_us_ttc".into(),
            ref_slice,
            &ref_sts,
            &tree,
            121_003..121_115,
            obrrt_core::Version::Us,
        );

        let mut g_s = game_gen.create_game().unwrap();
        for &p in &seed_pads {
            g_s.step_game(p).unwrap();
        }
        let last = live_route.pts.len() - 1;
        let mut j = 0usize;
        let mut resync_cd = 0u32;
        let mut resyncs = 0u32;
        let mut prev_r = false;
        let mut max_coins = 0i16;
        let mut frame_c73 = None;
        let mut min_dp_post_resync = f32::INFINITY;
        // Mirror `play_guide_transplant`'s checkpoint + GUIDE_MICRO_REPAIRS probe on divergence.
        let mut played: Vec<GamePad> = Vec::with_capacity(112);
        let mut cp_ring: std::collections::VecDeque<(usize, sm64_binds::SaveState)> =
            std::collections::VecDeque::with_capacity(4);
        let mut clean_streak = 0usize;
        let mut micro_repairs = 0usize;
        let mut step = 0usize;
        while j < last && step < 112 {
            let st = read_phase_state(&g_s, (seed_pads.len() + step) as u32, false, obrrt_core::Version::Us);
            if st.coins > max_coins {
                max_coins = st.coins;
                if max_coins >= 73 && frame_c73.is_none() {
                    frame_c73 = Some(st.frame);
                }
            }
            if resync_cd > 0 {
                resync_cd -= 1;
            } else if let Some(new_j) = guide_transplant_phase_resync_j(&st, &live_route, j, 0) {
                j = new_j;
                resync_cd = 6;
                resyncs += 1;
            }
            if resyncs > 0 || step >= 90 {
                min_dp_post_resync = min_dp_post_resync.min(dist(st.pos, live_route.pts[j].pos));
            }
            if step % 6 == 0 {
                if cp_ring.len() >= 4 {
                    cp_ring.pop_front();
                }
                cp_ring.push_back((played.len(), g_s.save_state()));
            }
            let pad = guide_transplant_step_pad(&st, &live_route, j, prev_r, &cfg);
            prev_r = (pad.button & R_TRIG) != 0;
            j += 1;
            step += 1;
            played.push(pad);
            g_s.step_game(pad).unwrap();
            let next_st = read_phase_state(&g_s, (seed_pads.len() + step) as u32, false, obrrt_core::Version::Us);
            let rp_now = &live_route.pts[j];
            if micro_repairs < 3
                && guide_transplant_diverged(&next_st, rp_now, clean_streak)
                && let Some(ci) = cp_ring.iter().rposition(|(plen, _)| (8..=20).contains(&(played.len() - plen)))
            {
                let (cp_len, cp_save) = (cp_ring[ci].0, cp_ring[ci].1.clone());
                let base_slice = played[cp_len..].to_vec();
                let orig_save = g_s.save_state();
                let orig_d = dist(next_st.pos, rp_now.pos);
                let mut best_rep: Option<(f32, Vec<GamePad>, sm64_binds::SaveState)> = None;
                for &rep in &GUIDE_MICRO_REPAIRS {
                    let cand = apply_guide_micro_repair(&base_slice, rep);
                    g_s.load_state(&cp_save).unwrap();
                    for &cpad in &cand {
                        g_s.step_game(cpad).unwrap();
                    }
                    let ls = read_phase_state(&g_s, (seed_pads.len() + step) as u32, false, obrrt_core::Version::Us);
                    let ld = dist(ls.pos, rp_now.pos);
                    if ((ls.action & obrrt_core::layout::ACT_FLAG_AIR) != 0) == rp_now.airborne
                        && ld <= 35.0
                        && ld + 1.0 < orig_d
                        && best_rep.as_ref().is_none_or(|(bd, _, _)| ld < *bd)
                    {
                        best_rep = Some((ld, cand, g_s.save_state()));
                    }
                }
                micro_repairs += 1;
                if let Some((_, win_pads, win_save)) = best_rep {
                    played.truncate(cp_len);
                    played.extend(win_pads);
                    g_s.load_state(&win_save).unwrap();
                    cp_ring.clear();
                    clean_streak = 0;
                } else {
                    g_s.load_state(&orig_save).unwrap();
                }
            } else if dist(next_st.pos, rp_now.pos) <= 45.0
                && ((next_st.action & obrrt_core::layout::ACT_FLAG_AIR) != 0) == rp_now.airborne
            {
                clean_streak += 1;
            } else {
                clean_streak = 0;
            }
        }
        assert!(
            max_coins >= 73 && frame_c73.is_some_and(|f| f <= 121_098),
            "v67b phase resync + widened feedback + micro-repair must collect all 7 Blue Coins (c=73) on US_ttc_blueswitch_clean_120998.m64 (got c={max_coins}, frame_c73={frame_c73:?}, resyncs={resyncs}, micro_repairs={micro_repairs}, min_dp={min_dp_post_resync:.2}u)"
        );
    }

    #[test]
    fn guide_near_airborne_launch_gates_pre_launch_yaw_feedback() {
        let tree = Tree::load(ROOT).unwrap();
        let cfg = Config::unified(sm64_ai::noise::Variant::named("pink").unwrap());

        // Synthetic route: grounded `ACT_WALKING` on `j=0..=5`, sustained airborne `ACT_DIVE` on `j=6..=15`.
        let mut sts = Vec::new();
        let mut ins = Vec::new();
        for f in 0..16u32 {
            let mut s = at(f, 0.0, 14, 112);
            s.pos = [0.0, 0.0, f as f32 * 40.0];
            s.vel = [0.0, 0.0, 40.0];
            s.forward_vel = 40.0;
            s.yaw = 0;
            s.cam_yaw = 4000;
            s.cam_selection = 0x0004;
            s.action = if f >= 6 { 0x0188_088A } else { ACT_WALKING };
            sts.push(s);
            let (sx, sy, _) = obrrt_objectives::inverse::exact_stick_for_yaw(0, 4000, 31.5);
            ins.push(GamePad::new(0, sx, sy));
        }
        let route = Route::from_guide_for_version(
            "pre_air_launch".into(),
            ins.clone(),
            &sts,
            &tree,
            0..16,
            obrrt_core::Version::Us,
        );

        assert!(!guide_near_airborne_launch(&route, 2), "4 frames before launch must NOT be gated");
        for j in 3..=5 {
            assert!(guide_near_airborne_launch(&route, j), "j={j} (1..=3 frames before >=4f air) must be gated");
        }
        assert!(!guide_near_airborne_launch(&route, 6), "already-airborne frame must NOT be gated");

        // Short 2-frame micro-hop (`j=6..=7` airborne only) must NOT be gated.
        let mut hop_sts = sts.clone();
        for f in 8..16 {
            hop_sts[f].action = ACT_WALKING;
        }
        let hop_route = Route::from_guide_for_version(
            "micro_hop".into(),
            ins,
            &hop_sts,
            &tree,
            0..16,
            obrrt_core::Version::Us,
        );
        for j in 3..=5 {
            assert!(!guide_near_airborne_launch(&hop_route, j), "2-frame micro-hop must NOT trigger gate at j={j}");
        }

        // With 30u lateral offset and cross-camera `cam_yaw=0` (same `cam_selection=0x0004` so R_TRIG is a no-op):
        // - `j=2` STILL applies closed-loop lateral feedback (`step != rotated_pad`),
        // - `j=3..=5` suppress feedback and preserve exact `rotated_pad` yaw!
        let make_offset = |j: usize| {
            let mut cur = sts[j].clone();
            cur.pos[0] = -30.0;
            cur.cam_yaw = 0;
            cur
        };
        let cur2 = make_offset(2);
        let rot2 = turned_for_state(route.inputs[3], route.pts[2].cam_yaw, &cur2);
        let out2 = guide_transplant_step_pad(&cur2, &route, 2, false, &cfg);
        assert_ne!(
            (out2.stick_x, out2.stick_y),
            (rot2.stick_x, rot2.stick_y),
            "j=2 (outside 3f launch window) must still apply closed-loop lateral feedback"
        );
        for j in 3..=5 {
            let cur = make_offset(j);
            let expected = turned_for_state(route.inputs[j + 1], route.pts[j].cam_yaw, &cur);
            let got = guide_transplant_step_pad(&cur, &route, j, false, &cfg);
            assert_eq!(
                (got.stick_x, got.stick_y),
                (expected.stick_x, expected.stick_y),
                "j={j} (1..=3f before launch) must preserve exact rotated_pad stick even with 30u lateral drift"
            );
        }
    }

    #[test]
    fn cross_cam_zoomed_out_lookahead_injects_u_cbuttons_only_when_all_guards_hold() {
        use obrrt_core::buttons::{A_BUTTON, R_TRIG, U_CBUTTONS};

        const ACT_JUMP: u32 = 0x0300_0880; // airborne: ACT_FLAG_ALLOW_FIRST_PERSON (0x0400_0000) == 0
        const ACT_JUMP_LAND: u32 = 0x0400_0470; // grounded: ACT_FLAG_ALLOW_FIRST_PERSON != 0
        const CAM_MOVE_ZOOMED_OUT: u16 = 0x0002;

        let tree = Tree::load(ROOT).unwrap();
        let cfg = Config::unified(sm64_ai::noise::Variant::named("pink").unwrap());
        let base_pad = GamePad::new(A_BUTTON | R_TRIG, 20, -40);

        let mut cur = at(100, 0.0, 15, 105);
        cur.cam_selection = 0x0000; // Lakitu Cam (cf=0x0) vs guide Mario Cam (cf=0x4)
        cur.cam_movement_flags = CAM_MOVE_ZOOMED_OUT;
        cur.action = ACT_JUMP;
        cur.prev_button = 0;

        // 1. All 4 guards met -> injects U_CBUTTONS AND still strips R_TRIG!
        let out = sync_guide_camera_button(base_pad, &cur, 0x0004, true, false, true, &cfg);
        assert_ne!(out.button & U_CBUTTONS, 0, "must inject U_CBUTTONS to clear CAM_MOVE_ZOOMED_OUT");
        assert_eq!(out.button & R_TRIG, 0, "must still strip R_TRIG on bit-2 mismatch");
        assert_ne!(out.button & A_BUTTON, 0, "must keep existing action buttons");

        // 2. Guard A: NOT zoomed out (`cam_movement_flags & 0x0002 == 0`) -> no U_CBUTTONS!
        let mut not_zoomed = cur.clone();
        not_zoomed.cam_movement_flags = 0;
        let out_nz = sync_guide_camera_button(base_pad, &not_zoomed, 0x0004, true, false, true, &cfg);
        assert_eq!(out_nz.button & U_CBUTTONS, 0);

        // 3. Guard B: same cam_selection bit 2 (`0x0004` vs `0x0004`) -> no U_CBUTTONS!
        let mut same_cam = cur.clone();
        same_cam.cam_selection = 0x0004;
        let out_sc = sync_guide_camera_button(base_pad, &same_cam, 0x0004, true, false, true, &cfg);
        assert_eq!(out_sc.button & U_CBUTTONS, 0);

        // 4. Guard C: no upcoming U_CBUTTONS -> no U_CBUTTONS!
        let out_nu = sync_guide_camera_button(base_pad, &cur, 0x0004, true, false, false, &cfg);
        assert_eq!(out_nu.button & U_CBUTTONS, 0);

        // 5. Guard D: action allows first person (`ACT_JUMP_LAND`, 0x0400_0000) -> no U_CBUTTONS!
        let mut allow_fp = cur.clone();
        allow_fp.action = ACT_JUMP_LAND;
        let out_fp = sync_guide_camera_button(base_pad, &allow_fp, 0x0004, true, false, true, &cfg);
        assert_eq!(out_fp.button & U_CBUTTONS, 0);

        // 6. Guard E: U_CBUTTONS was already held on previous frame -> no double press!
        let mut prev_u = cur.clone();
        prev_u.prev_button = U_CBUTTONS;
        let out_pu = sync_guide_camera_button(base_pad, &prev_u, 0x0004, true, false, true, &cfg);
        assert_eq!(out_pu.button & U_CBUTTONS, 0);

        // 7. End-to-end `guide_transplant_step_pad` + `upcoming_u_cbuttons` 1..=15f lookahead window!
        let mut sts = Vec::new();
        let mut ins = Vec::new();
        for f in 0..25u32 {
            let mut s = at(f, 0.0, 15, 105);
            s.action = ACT_JUMP;
            s.cam_selection = 0x0004;
            sts.push(s);
            let btn = if f == 20 { U_CBUTTONS } else { 0 };
            ins.push(GamePad::new(btn, 0, 60));
        }
        let mut route = Route::new("guide".into(), 0, ins, &sts, &tree);
        route.guide_mode = true;
        // At j=4, f=20 is 16 frames ahead (outside 1..=15) -> false!
        assert!(!upcoming_u_cbuttons(&route, 4));
        assert_eq!(guide_transplant_step_pad(&cur, &route, 4, false, &cfg).button & U_CBUTTONS, 0);
        // At j=5, f=20 is 15 frames ahead (inside 1..=15) -> injects U_CBUTTONS!
        assert!(upcoming_u_cbuttons(&route, 5));
        assert_ne!(guide_transplant_step_pad(&cur, &route, 5, false, &cfg).button & U_CBUTTONS, 0);
    }

    #[test]
    fn live_wasm_freewheel_carry_and_transplant_exceed_1200_frames_in_single_hop() -> Result<()> {
        let rom = std::path::Path::new(env!("CARGO_MANIFEST_DIR"))
            .ancestors()
            .map(|p| p.join("baserom.jp.z64"))
            .find(|p| p.is_file());
        let Some(rom) = rom else {
            eprintln!("live WASM freewheel test skipped: baserom.jp.z64 not found");
            return Ok(());
        };
        let game_gen = obrrt_core::version::generator(rom.to_str().unwrap())?;
        let mut game = game_gen.create_game()?;

        // Boot straight into Castle Grounds until Mario is controllable and still.
        let mut frame = 0u32;
        for i in 0..1680u32 {
            let mut b = 0u16;
            if (150..160).contains(&i) || (200..300).contains(&i) {
                b = obrrt_core::buttons::START_BUTTON;
            }
            if i % 2 == 0 {
                b = obrrt_core::buttons::A_BUTTON;
            }
            game.step_game(GamePad::new(b, 0, 0))?;
            frame += 1;
        }
        let mut st = read_state(&game, frame, false);
        while !st.controllable() || st.modal() || st.forward_vel.abs() > 0.5 {
            let b = if !st.controllable() && (frame & 1) == 0 {
                obrrt_core::buttons::A_BUTTON
            } else {
                0
            };
            game.step_game(GamePad::new(b, 0, 0))?;
            frame += 1;
            st = read_state(&game, frame, false);
        }
        let base_save = game.save_state();
        let base_frame = frame;

        // Record a 1,300-frame live route (> old 900f PROP_HOP_MAX_SPAN and > old 320f GUIDE_TRANSPLANT_MAX_FRAMES).
        const SPAN: usize = 1300;
        let tree = Tree::load(ROOT)?;
        let cfg = Config::new(sm64_ai::noise::Variant::named("pink").unwrap());
        let mut ref_inputs = vec![GamePad::default()];
        let mut ref_sts = vec![read_state(&game, base_frame, false)];
        for k in 1..=SPAN {
            let pad = if ((k - 1) / 25) % 2 == 0 {
                GamePad::new(0, 70, 0)
            } else {
                GamePad::new(0, -70, 0)
            };
            game.step_game(pad)?;
            ref_inputs.push(pad);
            ref_sts.push(read_state(&game, base_frame + k as u32, false));
        }
        let route = Route::new("grounds_freewheel".into(), 0, ref_inputs.clone(), &ref_sts, &tree);
        let mut guide_route = Route::new("grounds_guide".into(), 0, ref_inputs, &ref_sts, &tree);
        guide_route.guide_mode = true;

        use rand::SeedableRng;
        let mut w = Worker {
            game: game_gen.create_game()?,
            ga: obrrt_search::ga::Worker::new(&game_gen)?,
            last_node: u32::MAX,
            last_zone: u32::MAX,
        };
        let mut rng = SmallRng::seed_from_u64(85);

        // 1. `carry_and_repair` faster start MUST freewheel all 1,300 frames in ONE single hop!
        w.ga.tmp.load_state(&base_save)?;
        let mut inv = InverseCounters::default();
        let (carried, _) = carry_and_repair(
            &mut w,
            &tree,
            &route,
            &cfg,
            Vec::new(),
            base_frame - 5,
            0,
            SPAN,
            0,
            0,
            &mut rng,
            &mut inv,
        )?;
        assert_eq!(inv.dom_cutoffs, 0, "faster freewheel must not trigger dominance cutoff");
        assert_eq!(
            carried.len(),
            SPAN,
            "carry_and_repair must freewheel past 1,200f in a single hop, got {}f",
            carried.len()
        );

        // 2. `transplant_guide_slice` with GUIDE_TRANSPLANT_MAX_FRAMES MUST freewheel all 1,300 frames!
        w.ga.tmp.load_state(&base_save)?;
        let (transplanted, _) = transplant_guide_slice(
            &mut w,
            &tree,
            &guide_route,
            &cfg,
            base_frame,
            0,
            GUIDE_TRANSPLANT_MAX_FRAMES,
            0,
            0,
        )?;
        assert_eq!(
            transplanted.len(),
            SPAN,
            "transplant_guide_slice must freewheel past 1,200f in a single hop, got {}f",
            transplanted.len()
        );

        // 3. `trial_goal` early-stop: if `trial_goal` is already satisfied in Castle Grounds (L16 A1),
        //    BOTH `carry_and_repair` and `transplant_guide_slice` MUST stop immediately on frame 1!
        let mut cfg_goal = cfg;
        cfg_goal.trial_goal = Some(crate::config::TrialGoal::Zone { level: 16, area: 1, rng: crate::config::RngReqs::NONE });
        w.ga.tmp.load_state(&base_save)?;
        let mut inv_g = InverseCounters::default();
        let (carry_g, _) = carry_and_repair(
            &mut w,
            &tree,
            &route,
            &cfg_goal,
            Vec::new(),
            base_frame - 5,
            0,
            SPAN,
            0,
            0,
            &mut rng,
            &mut inv_g,
        )?;
        assert!(
            carry_g.len() <= 2,
            "carry_and_repair must stop immediately when trial_goal is met, got {}f",
            carry_g.len()
        );

        w.ga.tmp.load_state(&base_save)?;
        let (trans_g, _) = transplant_guide_slice(
            &mut w,
            &tree,
            &guide_route,
            &cfg_goal,
            base_frame,
            0,
            GUIDE_TRANSPLANT_MAX_FRAMES,
            0,
            0,
        )?;
        assert!(
            trans_g.len() <= 2,
            "transplant_guide_slice must stop immediately when trial_goal is met, got {}f",
            trans_g.len()
        );

        // 4. Genuine divergence early-abort: if Mario runs far off-route from `base_save`,
        //    `transplant_guide_slice` MUST abort promptly instead of burning all 1,300 frames!
        w.ga.tmp.load_state(&base_save)?;
        for _ in 0..90 {
            w.ga.tmp.step_game(GamePad::new(0, 0, -127))?;
        }
        let (div_pads, _) = transplant_guide_slice(
            &mut w,
            &tree,
            &guide_route,
            &cfg,
            base_frame + 90,
            0,
            GUIDE_TRANSPLANT_MAX_FRAMES,
            0,
            0,
        )?;
        assert!(
            div_pads.len() < 120,
            "diverged transplant_guide_slice must abort promptly, got {}f",
            div_pads.len()
        );

        // 5. v98 post-deadline cooperative stop (`HANG_EVIDENCE.txt`): with the async
        //    coordinator's stop flag raised, the unlimited (`usize::MAX`) freewheel
        //    loops MUST return at once instead of carrying all 1,300 frames.
        let stop = std::sync::Arc::new(std::sync::atomic::AtomicBool::new(true));
        {
            let _g = obrrt_search::cancel::install(stop.clone());
            w.ga.tmp.load_state(&base_save)?;
            let mut inv_s = InverseCounters::default();
            let (carry_s, carry_x) = carry_and_repair(
                &mut w, &tree, &route, &cfg, Vec::new(), base_frame - 5, 0, SPAN, 0, 0, &mut rng, &mut inv_s,
            )?;
            assert!(carry_s.is_empty() && carry_x == 0, "stopped carry_and_repair must not step, got {}f", carry_x);
            w.ga.tmp.load_state(&base_save)?;
            let (trans_s, trans_x) = transplant_guide_slice(
                &mut w, &tree, &guide_route, &cfg, base_frame, 0, GUIDE_TRANSPLANT_MAX_FRAMES, 0, 0,
            )?;
            assert!(trans_s.is_empty() && trans_x == 0, "stopped transplant must not step, got {}f", trans_x);
            // Raised mid-job from another thread: the carry stops well short of the span.
            stop.store(false, std::sync::atomic::Ordering::Relaxed);
            let s2 = stop.clone();
            let raiser = std::thread::spawn(move || {
                std::thread::sleep(std::time::Duration::from_millis(5));
                s2.store(true, std::sync::atomic::Ordering::Relaxed);
            });
            w.ga.tmp.load_state(&base_save)?;
            let t0 = std::time::Instant::now();
            let _ = carry_and_repair(
                &mut w, &tree, &route, &cfg, Vec::new(), base_frame - 5, 0, SPAN, 0, 0, &mut rng, &mut inv_s,
            )?;
            raiser.join().unwrap();
            assert!(t0.elapsed() < std::time::Duration::from_secs(5), "carry must stop promptly once raised");
        }
        // Uninstalled again: the same call freewheels the full span as in (1).
        w.ga.tmp.load_state(&base_save)?;
        let mut inv_u = InverseCounters::default();
        let (carry_u, _) = carry_and_repair(
            &mut w, &tree, &route, &cfg, Vec::new(), base_frame - 5, 0, SPAN, 0, 0, &mut rng, &mut inv_u,
        )?;
        assert_eq!(carry_u.len(), SPAN, "uninstalled stop flag must not cut the carry");
        Ok(())
    }
}
