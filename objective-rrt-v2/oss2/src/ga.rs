//! The GA expansion (GA share): objective-rrt-v2's open-loop GA, with its
//! discounted-ETA fitness, from a cell's state towards one objective that
//! obrrt-objectives' `Registry` generates there.
//!
//! 1. Restore the cell's state (in the GA worker's `base`) and read it with
//!    objects.
//! 2. Generate v2 objectives (`Registry::generate`) and keep those that may
//!    start here: `base_criteria`, `exists_in`, a finite `start_eta`, not
//!    modal. (A busy cell never gets here: it is a press-through pellet; a
//!    modal state or one with no objective falls back to a pellet.)
//! 3. Pick one with probability ∝ `obj_weight` × (with GA learning, on by
//!    default) its kind's success rate in this run, (succ + 1) / (tried + 2),
//!    from the kind table as of the batch's start (so it is deterministic).
//! 4. Run `obrrt_search::ga::Worker::attempt_full` from that state with
//!    obrrt2's `GaParams` (budgets from the objective's `ga_budget`, else
//!    16 / 5 / 150 with 3x generations: up to 36 000 simulated frames).
//! 5. Harvest (winner|ends|all): replay the winner's committed inputs (the
//!    attempt's segments: up to its fitness maximum, plus the automatic tail)
//!    from the cell with the pellet's own key/merge code, keying every state;
//!    with `ends` also each last-generation rollout's end state, with `all`
//!    every state along those rollouts. The last generation is taken through
//!    ga.rs's dense-add collector (`last_gen`, with a "new" test that accepts
//!    everything and no saves): its genomes come back as candidates' inputs.
//!    Every rollout's states go through the archive's merge exactly as a
//!    pellet's (key, first-or-faster, sparse saves by `replay_max`); the cell
//!    is credited once for the whole expansion.

use std::collections::BTreeMap;
use std::sync::Arc;

use anyhow::Result;
use obrrt_core::{Generator, Objective, St, read_state, start_eta};
use obrrt_search::dense::Modes;
use obrrt_search::ga::DenseReq;
use obrrt_search::store::Delta;
use rand::Rng;
use rand::rngs::SmallRng;
use serde_json::{Value, json};
use sm64_binds::{GamePad, SM64Game, SaveState};

use crate::archive::{Archive, Rollout};
use crate::config::{Config, Harvest};
use crate::inputs::{Operator, plan};
use crate::objective::Tree;
use crate::search::{Worker, play_on};

/// Per objective kind: GA expansions towards it, those that met it, those
/// that added or improved another cell, cells added and improved, frames.
#[derive(Default, Clone, Copy, Debug)]
pub struct KindStats {
    pub tried: u64,
    pub met: u64,
    pub succ: u64,
    pub added: u64,
    pub improved: u64,
    pub frames: u64,
}

impl KindStats {
    /// Learned weight multiplier: strongly rewards Directives that actually
    /// *complete* (`met`) so impossible/0%-met Directives decay quickly instead
    /// of hogging budget merely by wandering into adjacent buckets.
    pub fn rate(&self) -> f64 {
        (self.met as f64 + 0.15 * self.succ as f64 + 1.0) / (self.tried as f64 + 2.0)
    }

    pub fn json(&self) -> Value {
        json!({"tried": self.tried, "met": self.met, "succ": self.succ, "added": self.added, "improved": self.improved, "frames": self.frames, "rate": self.rate()})
    }
}

/// The GA's totals.
#[derive(Default, Clone, Copy, Debug)]
pub struct GaStats {
    /// GA batches.
    pub batches: u64,
    /// GA expansions run (one objective tried each), and pellets made instead
    /// (modal state, or no objective could start there).
    pub expansions: u64,
    pub fallbacks: u64,
    /// Objectives that could start, summed over expansions.
    pub eligible: u64,
    pub met: u64,
    /// Expansions that added or improved another cell.
    pub succ: u64,
    pub added: u64,
    pub improved: u64,
    /// Expansions dropped because their source was replaced earlier in the batch.
    pub stale: u64,
    pub frames: u64,
}

/// A GA expansion's result: its rollouts (all from `src`) for the archive,
/// or a fallback pellet (`op` not `Ga`).
pub struct GaOut {
    pub src: usize,
    pub p: f32,
    pub op: Operator,
    pub parts: Vec<Rollout>,
    pub kind: Option<&'static str>,
    pub met: bool,
    pub eligible: usize,
    /// Every frame emulated: the attempt's and the harvest replays.
    pub frames: u64,
}

fn frontier_kind_mult(kind: &str, allow_coins: bool) -> f64 {
    if allow_coins
        && matches!(
            kind,
            "Coins::ClusterTour"
                | "Coins::Spawn100NearStar"
                | "Coins::Reach100"
                | "Coins::Milestone"
                | "CoinFormation::Sweep"
                | "TwoStar::CoinRun"
                | "TwoStar::WingRing"
        )
    {
        return 2.5;
    }
    if matches!(
        kind,
        "Coin::Collect"
            | "CoinFormation::Sweep"
            | "Coins::Milestone"
            | "Coins::Reach100"
            | "OneUp::Collect"
            | "OneUpTrigger::Touch"
            | "Heart::Spin"
            | "Mario::PosDist"
            | "Mario::Settle"
            | "Post::Circle"
            | "Pole::Climb"
            | "Sign::Read"
            | "Teleporter::Enter"
            | "TripleJumpWallKick::Climb"
            | "WallKick::Climb"
            | "WallKick::SideFlip"
            | "WallKick::Chain"
    ) {
        return 0.08;
    }
    if matches!(kind, "Enemy::Defeat" | "Object::Grab" | "Bobomb::Throw") {
        return 0.18;
    }
    if matches!(kind, "Platform::Ride" | "Platform::Board") {
        return 0.90;
    }
    if kind == "Door::Enter" {
        return 0.45;
    }
    if kind.starts_with("SecretEntrance::")
        || kind.starts_with("BowserStage::")
        || kind.starts_with("Pipe::")
        || kind.starts_with("KeyDoor::")
        || kind.starts_with("Zone::")
        || kind.starts_with("Bowser::")
        || kind.starts_with("Mips::")
        || kind.starts_with("KoopaRace::")
        || kind.starts_with("WdwWater::")
        || matches!(
            kind,
            "Mission::BowserCourse"
                | "Mission::DddSubBoard"
                | "PurpleSwitch::Press"
                | "Npc::Talk"
                | "Tech::Door30Blj"
                | "Tech::MipsDoor1Clip"
                | "Tech::MipsClip"
                | "Tech::Door50Blj"
                | "Tech::Climb3F"
                | "Tech::EndlessStairsBlj"
                | "CapSwitch::CutsceneSkip"
                | "CapSwitch::Press"
                | "TtcClock::EnterAt"
                | "WingRed::Next"
                | "Tech::ToadHmcKnockback"
                | "Tech::FastExit"
                | "Tech::ThiBlj"
                | "Tech::VcutmBasementSblj"
                | "Bobomb::GateClip"
        )
    {
        return 8.0;
    }
    if kind.starts_with("WarpFloor::") {
        return 3.5;
    }
    if kind.starts_with("WarpHole::") {
        return 1.5;
    }
    if kind.starts_with("Star::")
        || kind.starts_with("Boss::")
        || kind.starts_with("WhompKing::")
        || kind.starts_with("BigBully::")
        || kind.starts_with("Bully::")
        || kind.starts_with("Klepto::")
        || kind.starts_with("Hmc::")
        || kind.starts_with("Pyramid::")
        || kind.starts_with("PyramidPillar::")
        || kind.starts_with("Pillar::")
        || kind.starts_with("SecretTrigger::")
        || kind.starts_with("Secrets::")
        || kind.starts_with("StarDoor::")
        || kind.starts_with("Painting::")
        || kind.starts_with("Warp::")
        || kind.starts_with("Tuxie::")
        || kind.starts_with("PenguinRace::")
        || kind.starts_with("RedCoin::")
        || kind.starts_with("Mission::")
        || matches!(
            kind,
            "Post::Pound" | "Tech::Lblj" | "Tech::WfClimb" | "Cap::Collect" | "Fly::Start"
        )
    {
        return 4.5;
    }
    1.0
}

/// The objectives that may start from `st`, with their pick weights.
pub fn eligible(st: &St, rng: &mut SmallRng, kinds: Option<&BTreeMap<&'static str, KindStats>>) -> Vec<(Arc<dyn Objective>, f64)> {
    eligible_focused(st, rng, kinds, None, false, true, true)
}

/// Approach margin (world units) around an active `RngLens` choke point within which
/// `Rng::Toggle` GA rollouts are offered (~15-20 frames of approach at run/LJ speed).
pub(crate) const RNG_LENS_APPROACH_MARGIN: f32 = 600.0;

/// Spatial scoping of `Rng::Toggle`:
/// - When the active Stage declares `RngLens` facet(s), ONLY offer `Rng::Toggle` when
///   Mario is inside or approaching (`<= RNG_LENS_APPROACH_MARGIN`) an active `RngLens`
///   choke point (respecting its coin/level/area/object gates).
/// - When the Stage has no `RngLens` facets, offer `Rng::Toggle` only if the Stage
///   explicitly sets a positive `Rng::Toggle` weight (or the atlas declares no `RngLens`
///   facets at all).
pub(crate) fn rng_toggle_allowed(tree: Option<&Tree>, st: &St) -> bool {
    let Some(t) = tree else { return true };
    let g = t.group(st) as usize;
    if g > 0 && t.stage_has_rng_lens(g) {
        return t.near_rng_lens(st, RNG_LENS_APPROACH_MARGIN);
    }
    if t.stage_directive_weight(st, "Rng::Toggle").is_some_and(|w| w > 0.0) {
        return true;
    }
    !t.has_any_rng_lens()
}

/// `--only-kinds`: strict allowlist of directive kinds, installed once at
/// startup by `run` (None = every kind).
static ONLY_KINDS: std::sync::OnceLock<Option<Vec<String>>> = std::sync::OnceLock::new();

/// Installs the `--only-kinds` allowlist (first call wins; later calls are ignored).
pub fn set_only_kinds(kinds: Option<Vec<String>>) {
    let _ = ONLY_KINDS.set(kinds.filter(|v| !v.is_empty()));
}

pub fn eligible_focused(
    st: &St,
    rng: &mut SmallRng,
    kinds: Option<&BTreeMap<&'static str, KindStats>>,
    tree: Option<&Tree>,
    frontier_focus: bool,
    allow_red_coins: bool,
    allow_coins: bool,
) -> Vec<(Arc<dyn Objective>, f64)> {
    eligible_with_bindings(
        st, rng, kinds, tree, frontier_focus, allow_red_coins, allow_coins, Vec::new(),
    )
}

fn kind_alias(kind: &str) -> Option<&'static str> {
    match kind {
        "Tech::BrakingHsg" => Some("Tech::CUpBrakingHsg"),
        "Tech::CUpBrakingHsg" => Some("Tech::BrakingHsg"),
        _ => None,
    }
}

fn is_snap_excluded(kind: &str) -> bool {
    matches!(
        kind,
        "Inverse::GoTo"
            | "Inverse::Arc"
            | "Inverse::Wallkick"
            | "Inverse::Wallclip"
            | "Inverse::PusherClip"
            | "Inverse::EnemyLure"
            | "Inverse::Cannon"
            | "Inverse::SpeedBuild"
            | "Tech::HyperWalk"
            | "Tech::BljRun"
            | "Tech::Blj"
            | "Tech::ThiBlj"
            | "Tech::VcutmBasementSblj"
            | "Tech::BrakingHsg"
            | "Tech::CUpBrakingHsg"
            | "Tech::HyperCrawl"
            | "Tech::HyperWalkBuild"
            | "Tech::HyperHoldWalk"
            | "Tech::HyperShell"
            | "Tech::SlopeCarryRedirect"
    )
}

fn eligible_with_bindings(
    st: &St,
    rng: &mut SmallRng,
    kinds: Option<&BTreeMap<&'static str, KindStats>>,
    tree: Option<&Tree>,
    frontier_focus: bool,
    allow_red_coins: bool,
    allow_coins: bool,
    bindings: Vec<Arc<dyn Objective>>,
) -> Vec<(Arc<dyn Objective>, f64)> {
    if st.modal() {
        return Vec::new();
    }
    // Optional strict allowlist of directive kinds (`--only-kinds Tech::PssAbcButtBounce,Tech::PssAbcBrakingHs`).
    let only_kinds = ONLY_KINDS.get().and_then(|v| v.as_deref());
    let require_100c = tree.is_some_and(|t| t.require_100c_first(st));
    let pre_100c_course = (1..=15).contains(&st.course) && !st.has_star(st.course, 6);
    // OBRRT_SPEC: plus the declarative objectives (none when unset).
    (obrrt_objectives::Registry.generate(st, rng).into_iter().chain(obrrt_spec::extra(st)).chain(bindings))
        .filter_map(|o| {
            let okind = o.kind();
            let is_100c_star = okind == "Star::Collect" && o.key().starts_with("Star100c ");
            if pre_100c_course
                && okind == "Star::Collect"
                && !is_100c_star
                && (require_100c || (allow_coins && st.coins >= 100))
            {
                // Strict 100c-first ordering: never target a course-exiting regular star
                // before obtaining the course's 100-coin star!
                return None;
            }
            if !allow_red_coins
                && matches!(
                    okind,
                    "RedCoin::Next"
                        | "RedCoin::Chain2"
                        | "RedCoin::Ride"
                        | "RedCoins::CollectNext"
                        | "WingRed::Next"
                        | "Mission::ReachRedCoinStar"
                )
            {
                return None;
            }
            if !allow_coins
                && matches!(
                    okind,
                    "Coins::Reach100"
                        | "Coins::Milestone"
                        | "Coins::ClusterTour"
                        | "Coins::Spawn100NearStar"
                        | "CoinFormation::Sweep"
                        | "BlueCoinSwitch::Chain"
                        | "Moneybag::DupeOscillate"
                        | "TwoStar::CoinRun"
                        | "TwoStar::WingRing"
                )
            {
                return None;
            }
            if okind == "Rng::Toggle" && !rng_toggle_allowed(tree, st) {
                return None;
            }
            if let Some(t) = tree
                && t.exclude_directives()
                    .iter()
                    .any(|k| k == okind || kind_alias(okind).is_some_and(|a| k == a))
            {
                return None;
            }
            if let Some(ref allow) = only_kinds {
                if !allow
                    .iter()
                    .any(|k| k == okind || kind_alias(okind).is_some_and(|a| k == a))
                {
                    return None;
                }
            }
            if o.modal() || !o.base_criteria(st) || !o.exists_in(st) {
                return None;
            }
            let eta0 = start_eta(o.as_ref(), st);
            if !eta0.is_finite() {
                return None;
            }
            let raw_m = kinds.map_or(1.0, |k| k.get(o.kind()).copied().unwrap_or_default().rate());
            // Declarative per-Stage directive weights declared in the Atlas JSON take precedence
            // (0.0 cleanly disables a directive in that Stage; works in both explore and speedup).
            // Never let a generic `Star::Collect: 0.0` rule accidentally suppress the spawned 100c star itself!
            let raw_atlas_w = tree.and_then(|t| {
                t.directive_weight(st, okind)
                    .or_else(|| kind_alias(okind).and_then(|a| t.directive_weight(st, a)))
            });
            let atlas_w = if pre_100c_course && is_100c_star && raw_atlas_w.is_some_and(|w| w <= 0.0) {
                Some(40.0)
            } else {
                raw_atlas_w
            };
            if atlas_w.is_some_and(|w| w <= 0.0) {
                return None;
            }
            let stage_declarative = okind.starts_with("Inverse::") || tree.is_some_and(|t| {
                t.stage_bonus(st).is_some()
                    || t.stage_directive_weight(st, okind).is_some()
                    || kind_alias(okind).is_some_and(|a| t.stage_directive_weight(st, a).is_some())
            });
            let mut fm = atlas_w.unwrap_or_else(|| if frontier_focus && !okind.starts_with("Inverse::") { frontier_kind_mult(okind, allow_coins) } else { 1.0 });
            // Fast strict-16-star hub routing (legacy fallback ONLY for non-declarative stages
            // that do not declare per-Stage `stage_bonus` or `directive_weights`, preserving
            // 100% compatibility for `star16.json` while never interfering with `star120_jp.json`):
            if frontier_focus && !stage_declarative && st.keys == 0 {
                let k = o.kind();
                if st.level == 6 && st.area == 1 && st.stars >= 9 {
                    let behind_8star = obrrt_objectives::extra::tech::lblj::behind_door(st);
                    let in_bob_room = st.pos[0] < -3100.0 && st.pos[2] > -1600.0;
                    let in_ccm_room = st.pos[0] < -1500.0 && st.pos[2] < -1150.0 && st.pos[1] < 350.0;
                    if behind_8star {
                        // Actually inside the BitDW corridor behind the 8* door: ONLY enter BitDW!
                        if k == "BowserStage::Enter" {
                            fm = 32.0;
                        } else {
                            return None;
                        }
                    } else if in_bob_room {
                        // Inside BoB room at 9*: exit wooden door into Lobby!
                        if k == "Door::Enter" {
                            fm = 32.0;
                        } else {
                            fm = 0.05;
                        }
                    } else if in_ccm_room {
                        // Inside CCM room at 9*: exit CCM 3* StarDoor back into Lobby!
                        if k == "StarDoor::Enter"
                            && o.steer_target(st).is_some_and(|p| p[0] < -1500.0 && p[1] < 350.0)
                        {
                            fm = 32.0;
                        } else {
                            fm = 0.05;
                        }
                    } else if k == "StarDoor::Enter"
                        && o.steer_target(st).is_some_and(|p| p[0] < -2000.0 && p[1] > 350.0)
                    {
                        fm = 32.0;
                    } else if k == "BowserStage::Enter" {
                        fm = 12.0;
                    } else if matches!(k, "StarDoor::Enter" | "Painting::Enter" | "SecretEntrance::Enter") {
                        return None;
                    } else {
                        fm = 0.05;
                    }
                } else if st.level == 6 && st.area == 1 && st.stars >= 1 && st.stars < 9 {
                    let okey = o.key().to_lowercase();
                    let pss_stars = st.course_stars[18].count_ones();
                    let wf_stars = st.course_stars[1].count_ones();
                    let ccm_stars = st.course_stars[3].count_ones();
                    let in_wf_room = st.pos[0] > 350.0 && st.pos[2] < -1074.0 && st.pos[1] < 350.0;
                    let in_ccm_room = st.pos[0] < -1500.0 && st.pos[2] < -1150.0 && st.pos[1] < 350.0;
                    let in_pss_room = st.pos[1] > 400.0 && st.pos[2] < -1074.0;
                    if okey.contains("jrb") || okey.contains("bob") {
                        return None;
                    } else if in_wf_room {
                        // Collect 4 fast WF stars (Wall, Whomp, Wild Blue, Top of Fortress) right here!
                        if wf_stars < 4 {
                            if k == "Painting::Enter" {
                                fm = 32.0;
                            } else {
                                return None;
                            }
                        } else if k == "StarDoor::Enter" {
                            fm = 32.0;
                        } else {
                            return None;
                        }
                    } else if in_ccm_room {
                        // Collect 2 fast CCM stars (Slide + Tuxie) right here!
                        if ccm_stars < 2 {
                            if k == "Painting::Enter" {
                                fm = 32.0;
                            } else {
                                return None;
                            }
                        } else if k == "StarDoor::Enter" {
                            fm = 32.0;
                        } else {
                            return None;
                        }
                    } else if in_pss_room {
                        if pss_stars < 2 {
                            if k == "SecretEntrance::Enter" {
                                fm = 32.0;
                            } else {
                                return None;
                            }
                        } else if matches!(k, "StarDoor::Enter" | "Door::Enter") {
                            fm = 32.0;
                        } else {
                            return None;
                        }
                    } else if wf_stars < 4 {
                        // Head straight to WF!
                        if k == "Painting::Enter" && okey.contains("wf") {
                            fm = 32.0;
                        } else if k == "StarDoor::Enter"
                            && o.steer_target(st).is_some_and(|p| p[0] > 0.0 && p[1] < 350.0 && p[2] < -500.0)
                        {
                            fm = 32.0;
                        } else if matches!(k, "StarDoor::Enter" | "Painting::Enter" | "SecretEntrance::Enter") {
                            return None;
                        } else {
                            fm = 0.05;
                        }
                    } else if ccm_stars < 2 {
                        // After WF stars (7*), head straight to CCM for Stars #8 & #9!
                        if k == "Painting::Enter" && okey.contains("ccm") {
                            fm = 32.0;
                        } else if k == "StarDoor::Enter"
                            && o.steer_target(st).is_some_and(|p| p[0] < -1500.0 && p[1] < 350.0)
                        {
                            fm = 32.0;
                        } else if matches!(k, "StarDoor::Enter" | "Painting::Enter" | "SecretEntrance::Enter") {
                            return None;
                        } else {
                            fm = 0.05;
                        }
                    } else if k == "Door::Enter" {
                        fm = 0.05;
                    }
                } else if st.level == 27 {
                    let has_box = st.has_star(19, 0);
                    let has_fast = st.has_star(19, 1);
                    if has_box && k == "Object::Break" {
                        return None;
                    }
                    if has_fast && k == "Mission::PssUnder21" {
                        return None;
                    }
                    if has_box && !has_fast {
                        if matches!(k, "Mission::PssUnder21" | "Mission::PssSlideFinish" | "Star::Collect") {
                            fm = 26.0;
                        } else {
                            fm = 0.25;
                        }
                    }
                }
            }
            if frontier_focus && !stage_declarative && st.level == 6 && st.keys == 1 && st.stars >= 8 && st.stars < 15 {
                let k = o.kind();
                if st.area == 1 {
                    // Lobby with Key 1 & >=8*: go straight down Basement KeyDoor!
                    if matches!(k, "KeyDoor::Enter" | "Door::Enter") {
                        fm = 24.0;
                    } else {
                        fm = 0.02;
                    }
                } else if st.area == 3 {
                    // Basement <15*: grab Basement Toad (free ~300f star!), then fast LLL (2*), HMC (2*), and SSL (1-2*)!
                    let okey = o.key().to_lowercase();
                    let hmc_stars = st.course_stars[5].count_ones();
                    let lll_stars = st.course_stars[6].count_ones();
                    let ssl_stars = st.course_stars[7].count_ones();
                    if (okey.contains("hmc") && hmc_stars >= 2)
                        || (okey.contains("lll") && lll_stars >= 2)
                        || (okey.contains("ssl") && ssl_stars >= 2)
                        || okey.contains("ddd")
                    {
                        return None;
                    }
                    if k == "Star::Collect" {
                        // Immediately collect Basement Toad's spawned star!
                        fm = 40.0;
                    } else if k == "Npc::Talk" {
                        fm = 32.0;
                    } else if matches!(k, "Painting::Enter" | "WarpFloor::Enter" | "SecretEntrance::Enter") {
                        fm = 28.0;
                    } else if k == "Door::Enter" {
                        fm = 12.0;
                    } else if matches!(k, "KeyDoor::Enter" | "StarDoor::Enter") {
                        fm = 0.02;
                    }
                }
            }
            if frontier_focus && !stage_declarative && st.level == 22 && st.area == 1 && st.stars == 14 && !st.has_star(7, 3) {
                let k = o.kind();
                if matches!(k, "Star::Collect" | "Mission::ReachStar") {
                    fm = 32.0;
                } else if k == "RedCoin::Next" && st.red_coins > 0 {
                    // Already mid-red-coin run: preserve RedCoin::Next priority.
                } else if k == "WarpHole::Enter" {
                    return None;
                } else {
                    fm = 0.10;
                }
            }
            // Castle hub phase routing for CastleGrounds, Lobby_Key1/2, Basement_MipsClip/PostSub/Key2,
            // Upstairs_Key2, BitDW/BitFS/BitS, and DDD Area 1 now live declaratively in the Atlas JSON
            // (`Stage.directive_weights` + `Stage.directive_rules`).
            // DDD Area 2 dynamic switch-state gating:
            // dock purple `!` switch -> climbing the spawned block staircase ->
            // grabbing the star on top of Bowser's Sub!
            if frontier_focus && !stage_declarative && st.level == 23 && st.area == 2 && !st.has_star(9, 0) {
                let k = o.kind();
                let sw_on = st.objects().iter().any(|ob| ob.bhv_name() == "bhvFloorSwitchHiddenObjects" && ob.action != 0);
                if sw_on || st.pos[1] >= 180.0 {
                    if matches!(k, "Mission::DddSubBoard" | "Star::Collect") {
                        fm = 22.0;
                    } else {
                        fm = 0.05;
                    }
                } else if k == "PurpleSwitch::Press" {
                    fm = 20.0;
                } else if matches!(k, "Chest::Open" | "WaterRing::SwimThrough" | "RedCoin::Next" | "WarpFloor::Enter") {
                    fm = 0.05;
                }
            }
            // Optional near-star boost declared on the Atlas Root (`near_star_boost: [max_eta, weight]`).
            let near_star = tree.and_then(|t| t.near_star_boost());
            let dead_kind = kinds
                .and_then(|k| k.get(o.kind()))
                .is_some_and(|ks| ks.tried >= 8 && ks.met == 0);
            let star_far_or_pre100c =
                o.kind() == "Star::Collect" && ((allow_coins && st.coins < 100 && !is_100c_star) || eta0 > 200.0);
            let floor_ok = !dead_kind && !star_far_or_pre100c;
            let (fm, m) = if frontier_focus
                && o.kind() == "Star::Collect"
                && near_star.is_some_and(|(max_e, _)| eta0 < max_e)
                && atlas_w != Some(0.0)
                && !(allow_coins && st.coins < 100 && !is_100c_star)
            {
                (near_star.unwrap().1, raw_m.max(0.35))
            } else if frontier_focus && floor_ok && fm >= 6.0 {
                (fm, raw_m.max(0.55))
            } else if frontier_focus && floor_ok && fm >= 4.0 {
                (fm, raw_m.max(0.15))
            } else {
                (fm, raw_m)
            };
            let w = o.obj_weight(st) * m * fm;
            (w.is_finite() && w > 0.0).then_some((o, w))
        })
        .collect()
}

/// Index drawn with probability ∝ weight.
fn pick(weights: impl Iterator<Item = f64> + Clone, rng: &mut SmallRng) -> usize {
    let total: f64 = weights.clone().sum();
    let mut x = rng.random::<f64>() * total;
    let mut last = 0;
    for (i, w) in weights.enumerate() {
        last = i;
        if x < w {
            return i;
        }
        x -= w;
    }
    last
}

/// One GA expansion of cell `src` (see the module doc).
pub(crate) fn expand(w: &mut Worker, archive: &Archive, tree: &Tree, cfg: &Config, kinds: &BTreeMap<&'static str, KindStats>, guide: Option<&crate::speed::Route>, mut src: usize, mut rng: SmallRng) -> Result<GaOut> {
    let mut cell = &archive.cells[src];
    let mut p = cell.p();
    archive.restore(&mut w.ga.base, cell.node as usize)?;
    let mut st = read_state(&w.ga.base, cell.frames, true);
    let allow_red_coins = tree.tracks_red_coins(&st);
    let allow_coins = tree.tracks_coins(&st);
    let bindings = crate::bindings::objectives(&w.ga.base, &st, tree, archive, cell, guide);
    let cands = eligible_with_bindings(&st, &mut rng, cfg.ga.learn.then_some(kinds), Some(tree), cfg.frontier_bias > 0.0, allow_red_coins, allow_coins, bindings);
    if cands.is_empty() {
        let (op, inputs) = plan(archive, cfg, src, &mut rng);
        let r = w.play(archive, tree, cfg, src, inputs, false)?;
        let frames = r.inputs.len() as u64;
        return Ok(GaOut { src, p, op, parts: vec![r], kind: None, met: false, eligible: 0, frames });
    }
    let (obj, _) = &cands[pick(cands.iter().map(|c| c.1), &mut rng)];
    let obj = obj.clone();

    // Goal-guided closest-bucket snap (RRT-style frontier jump inside the Atlas!):
    // Once a Directive is chosen, snap from the sampled cell to the controllable bucket
    // in the Stage (same `(keys, stars, ddd_sub)` — and same lane only for counter/hold
    // Directives like `RedCoin::Next`, `Tech::MipsClip`, `Bowser::ThrowAtBomb`!) that is
    // physically closest to the Directive's steer target (with a visit penalty).
    if cfg.frontier_bias > 0.0
        && !is_snap_excluded(obj.kind())
        && rng.random_bool(0.88)
        && let Some(tgt) = obj.steer_target(&st)
    {
        let grp = &archive.groups[cell.group as usize];
        let keep_coins = allow_coins && (1..=15).contains(&st.course) && !st.has_star(st.course, 6);
        let stay_in_lane = matches!(
            obj.kind(),
            "RedCoin::Next"
                | "RedCoin::Chain2"
                | "RedCoin::Ride"
                | "WingRed::Next"
                | "Hmc::DriveCoin"
                | "Mission::ReachRedCoinStar"
                | "Secrets::Tour"
                | "SecretTrigger::Touch"
                | "Mission::ReachHiddenStar"
                | "Pyramid::TopHole"
                | "PyramidPillar::Touch"
                | "Tech::MipsDoor1Clip"
                | "Tech::MipsClip"
                | "Bowser::ThrowAtBomb"
                | "Tuxie::ReturnBaby"
        ) || (obj.kind() == "Mission::BowserCourse" && allow_red_coins)
            || st.holding
            || keep_coins;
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
        let path_guide = if obj.kind() == "Mission::BowserCourse" {
            obrrt_objectives::extra::slides::bowser_path(st.level as u32)
        } else if obj.kind() == "Tech::MipsDoor1Clip" {
            Some(obrrt_objectives::extra::slides::mips_north())
        } else if obj.kind() == "Tech::MipsClip" {
            Some(obrrt_objectives::extra::slides::mips_clip())
        } else if obj.kind() == "Mission::DddSubBoard" {
            Some(obrrt_objectives::extra::slides::ddd_sub())
        } else if obj.kind() == "Mission::CcmSlideFinish" {
            Some(obrrt_objectives::extra::slides::ccm())
        } else if obj.kind() == "Mission::PssSlideFinish" {
            Some(obrrt_objectives::extra::slides::pss())
        } else {
            None
        };
        for &cid in pool {
            let i = cid as usize;
            let c = &archive.cells[i];
            if c.busy
                || c.dominated
                || !archive.in_search_window(c.frames, cfg.speed.from_frame, cfg.speed.to_frame)
                || (!stay_in_lane && crate::speed::progress(c) != my_prog)
                || (keep_coins && c.coins < cell.coins)
            {
                continue;
            }
            let score = if let Some(sp) = path_guide {
                let pr = sp.progress([c.pos[0] as f32, c.pos[1] as f32, c.pos[2] as f32]);
                let max_off = if st.level as u32 == obrrt_core::layout::LEVEL_BITS { 3800.0 } else { 2400.0 };
                if pr.off > max_off {
                    continue;
                }
                pr.remaining + 2.0 * pr.off + 380.0 * c.visits + rng.random_range(0.0..180.0)
            } else {
                let dx = c.pos[0] as f32 - tgt[0];
                let dy = (c.pos[1] as f32 - tgt[1]) * 1.5;
                let dz = c.pos[2] as f32 - tgt[2];
                let dist = (dx * dx + dy * dy + dz * dz).sqrt();
                dist + 280.0 * c.visits + rng.random_range(0.0..120.0)
            };
            if best_cand.is_none_or(|(_, bs)| score < bs) {
                best_cand = Some((i, score));
            }
        }
        if let Some((best_i, _)) = best_cand
            && best_i != src
        {
            let c2 = &archive.cells[best_i];
            archive.restore(&mut w.ga.tmp, c2.node as usize)?;
            let st2 = read_state(&w.ga.tmp, c2.frames, true);
            if !st2.modal() && obj.base_criteria(&st2) && obj.exists_in(&st2) && start_eta(obj.as_ref(), &st2).is_finite() {
                // `copy_from` (NOT `sync_from`) so `w.ga.base` never installs a
                // userfaultfd DirtyTracker that traps on subsequent `restore()` writes.
                w.ga.base.copy_from(&w.ga.tmp)?;
                src = best_i;
                cell = c2;
                p = cell.p();
                st = st2;
            }
        }
    }

    let novel = |_: u64, _: u32| true;
    let pack = |_: &SaveState| Delta::none();
    let req = DenseReq {
        modes: Modes { last_gen: true, ..Default::default() },
        grid: 64.0,
        cap: 0,
        novel: &novel,
        // No saves: the harvest replays the inputs itself.
        replay_max: u32::MAX,
        start_dist: 0,
        pack: &pack,
    };
    let dense = (cfg.ga.harvest != Harvest::Winner).then_some(&req);
    let att = w.ga.attempt_full(&[obj.as_ref()], &st, None, &mut rng, cfg.ga.params, None, dense)?;
    let met = att.segments.first().is_some_and(|s| s.success);
    let mut frames = att.frames;

    // The rollouts to merge: the winner's committed inputs, then (ends / all)
    // each last-generation rollout's.
    let mut runs: Vec<(Vec<GamePad>, bool)> = Vec::new();
    let winner: Vec<GamePad> = att.segments.iter().flat_map(|s| s.inputs.iter().copied()).collect();
    if !winner.is_empty() {
        runs.push((winner, true));
    }
    if let Some(d) = &att.dense {
        for c in &d.cands {
            if !c.inputs.is_empty() {
                runs.push((c.inputs.clone(), cfg.ga.harvest == Harvest::All));
            }
        }
    }
    let mut parts = Vec::with_capacity(runs.len());
    let g = &mut w.ga;
    for (inputs, every) in runs {
        g.tmp.sync_from(&g.base)?;
        frames += inputs.len() as u64;
        parts.push(play_on(&mut g.tmp, archive, tree, cfg, src, inputs, false, every)?);
    }
    Ok(GaOut { src, p, op: Operator::Ga, parts, kind: Some(obj.kind()), met, eligible: cands.len(), frames })
}

/// Self-contained Directive GA job planned on the coordinator and executed
/// 100% lock-free on an async worker thread.
pub(crate) struct DirectivePlan {
    pub src: usize,
    pub node: usize,
    pub frames: u32,
    pub p: f32,
    pub busy: bool,
    pub start_zone: u32,
    pub save: SaveState,
    pub obj: Arc<dyn Objective>,
    pub eligible: usize,
}

/// Coordinator-side planner for async Directive GA jobs. Assumes `game` already
/// holds cell `src`'s state; may snap `src` to a closer frontier bucket when
/// `cfg.frontier_bias > 0.0`.
#[allow(clippy::too_many_arguments)]
pub(crate) fn plan_directive_job(
    game: &mut SM64Game,
    archive: &Archive,
    tree: &Tree,
    cfg: &Config,
    kinds: &BTreeMap<&'static str, KindStats>,
    guide: Option<&crate::speed::Route>,
    mut src: usize,
    rng: &mut SmallRng,
) -> Result<Option<DirectivePlan>> {
    let mut cell = &archive.cells[src];
    let st = read_state(game, cell.frames, true);
    let allow_red_coins = tree.tracks_red_coins(&st);
    let allow_coins = tree.tracks_coins(&st);
    let bindings = crate::bindings::objectives(game, &st, tree, archive, cell, guide);
    let cands = eligible_with_bindings(&st, rng, cfg.ga.learn.then_some(kinds), Some(tree), cfg.frontier_bias > 0.0, allow_red_coins, allow_coins, bindings);
    if cands.is_empty() {
        return Ok(None);
    }
    let (obj, _) = &cands[pick(cands.iter().map(|c| c.1), rng)];
    let obj = obj.clone();
    let eligible = cands.len();

    if cfg.frontier_bias > 0.0
        && !is_snap_excluded(obj.kind())
        && rng.random_bool(0.88)
        && let Some(tgt) = obj.steer_target(&st)
    {
        let grp = &archive.groups[cell.group as usize];
        let keep_coins = allow_coins && (1..=15).contains(&st.course) && !st.has_star(st.course, 6);
        let stay_in_lane = matches!(
            obj.kind(),
            "RedCoin::Next"
                | "RedCoin::Chain2"
                | "RedCoin::Ride"
                | "WingRed::Next"
                | "Hmc::DriveCoin"
                | "Mission::ReachRedCoinStar"
                | "Secrets::Tour"
                | "SecretTrigger::Touch"
                | "Mission::ReachHiddenStar"
                | "Pyramid::TopHole"
                | "PyramidPillar::Touch"
                | "Tech::MipsDoor1Clip"
                | "Tech::MipsClip"
                | "Bowser::ThrowAtBomb"
                | "Tuxie::ReturnBaby"
        ) || (obj.kind() == "Mission::BowserCourse" && allow_red_coins)
            || st.holding
            || keep_coins;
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
        let path_guide = if obj.kind() == "Mission::BowserCourse" {
            obrrt_objectives::extra::slides::bowser_path(st.level as u32)
        } else if obj.kind() == "Tech::MipsDoor1Clip" {
            Some(obrrt_objectives::extra::slides::mips_north())
        } else if obj.kind() == "Tech::MipsClip" {
            Some(obrrt_objectives::extra::slides::mips_clip())
        } else if obj.kind() == "Mission::DddSubBoard" {
            Some(obrrt_objectives::extra::slides::ddd_sub())
        } else if obj.kind() == "Mission::CcmSlideFinish" {
            Some(obrrt_objectives::extra::slides::ccm())
        } else if obj.kind() == "Mission::PssSlideFinish" {
            Some(obrrt_objectives::extra::slides::pss())
        } else {
            None
        };
        for &cid in pool {
            let i = cid as usize;
            let c = &archive.cells[i];
            if c.busy
                || c.dominated
                || (!stay_in_lane && crate::speed::progress(c) != my_prog)
                || (keep_coins && c.coins < cell.coins)
            {
                continue;
            }
            let score = if let Some(sp) = path_guide {
                let pr = sp.progress([c.pos[0] as f32, c.pos[1] as f32, c.pos[2] as f32]);
                let max_off = if st.level as u32 == obrrt_core::layout::LEVEL_BITS { 3800.0 } else { 2400.0 };
                if pr.off > max_off {
                    continue;
                }
                pr.remaining + 2.0 * pr.off + 380.0 * c.visits + rng.random_range(0.0..180.0)
            } else {
                let dx = c.pos[0] as f32 - tgt[0];
                let dy = (c.pos[1] as f32 - tgt[1]) * 1.5;
                let dz = c.pos[2] as f32 - tgt[2];
                let dist = (dx * dx + dy * dy + dz * dz).sqrt();
                dist + 280.0 * c.visits + rng.random_range(0.0..120.0)
            };
            if best_cand.is_none_or(|(_, bs)| score < bs) {
                best_cand = Some((i, score));
            }
        }
        if let Some((best_i, _)) = best_cand
            && best_i != src
        {
            let c2 = &archive.cells[best_i];
            let backup = game.save_state();
            archive.restore(game, c2.node as usize)?;
            let st2 = read_state(game, c2.frames, true);
            if !st2.modal() && obj.base_criteria(&st2) && obj.exists_in(&st2) && start_eta(obj.as_ref(), &st2).is_finite() {
                src = best_i;
                cell = c2;
                let _ = st2;
            } else {
                game.load_state(&backup)?;
            }
        }
    }
    let node = cell.node as usize;
    Ok(Some(DirectivePlan {
        src,
        node,
        frames: cell.frames,
        p: cell.p(),
        busy: cell.busy,
        start_zone: archive.nodes[node].zone,
        save: game.save_state(),
        obj,
        eligible,
    }))
}

/// Lock-free worker execution of a [`DirectivePlan`]. Returns `(runs, kind, met, sim_frames)`.
pub(crate) fn run_directive_job(
    w: &mut Worker,
    cfg: &Config,
    save: &SaveState,
    cell_frames: u32,
    obj: &dyn Objective,
    mut rng: SmallRng,
) -> Result<(Vec<(Vec<GamePad>, bool)>, &'static str, bool, u64)> {
    w.ga.base.load_state(save)?;
    let st = read_state(&w.ga.base, cell_frames, true);
    let novel = |_: u64, _: u32| true;
    let pack = |_: &SaveState| Delta::none();
    let req = DenseReq {
        modes: Modes { last_gen: true, ..Default::default() },
        grid: 64.0,
        cap: 0,
        novel: &novel,
        replay_max: u32::MAX,
        start_dist: 0,
        pack: &pack,
    };
    let dense = (cfg.ga.harvest != Harvest::Winner).then_some(&req);
    let att = w.ga.attempt_full(&[obj], &st, None, &mut rng, cfg.ga.params, None, dense)?;
    let met = att.segments.first().is_some_and(|s| s.success);
    let mut runs: Vec<(Vec<GamePad>, bool)> = Vec::new();
    let winner: Vec<GamePad> = att.segments.iter().flat_map(|s| s.inputs.iter().copied()).collect();
    if !winner.is_empty() {
        runs.push((winner, true));
    }
    if let Some(d) = &att.dense {
        for c in &d.cands {
            if !c.inputs.is_empty() {
                runs.push((c.inputs.clone(), cfg.ga.harvest == Harvest::All));
            }
        }
    }
    Ok((runs, obj.kind(), met, att.frames))
}

#[cfg(test)]
mod speedbuild_ga_tests {
    use super::*;
    use rand::SeedableRng;
    use serde_json::json;

    #[test]
    fn braking_hsg_alias_and_snap_exclusions_work() {
        for k in [
            "Inverse::SpeedBuild",
            "Tech::BrakingHsg",
            "Tech::CUpBrakingHsg",
            "Tech::HyperCrawl",
            "Tech::HyperWalkBuild",
            "Tech::HyperHoldWalk",
            "Tech::HyperShell",
            "Tech::SlopeCarryRedirect",
        ] {
            assert!(is_snap_excluded(k), "{k} must be excluded from closest-bucket snap");
        }
        assert_eq!(kind_alias("Tech::BrakingHsg"), Some("Tech::CUpBrakingHsg"));
        assert_eq!(kind_alias("Tech::CUpBrakingHsg"), Some("Tech::BrakingHsg"));

        // Legacy atlas using `Tech::CUpBrakingHsg` in `exclude_directives` suppresses `Tech::BrakingHsg`!
        let excluded_spec = json!({
            "kind": "Root",
            "params": { "exclude_directives": ["Tech::CUpBrakingHsg"] },
            "children": [{ "kind": "Stage", "params": { "level": 24 } }]
        });
        let tree_ex = Tree::load(&excluded_spec.to_string()).unwrap();
        let mut st = St {
            level: 24,
            area: 1,
            pos: [0.0, 500.0, 0.0],
            floor_y: 500.0,
            floor_type: 0x13,
            floor_normal: [0.0, 0.90, (1.0f32 - 0.81).sqrt()],
            action: 0x0400_0445, // ACT_BRAKING
            forward_vel: 40.0,
            health: 0x880,
            lives: 4,
            dialog: -1,
            menu_mode: -1,
            ..Default::default()
        };
        st.objects = Some(Arc::new(Vec::new()));
        let mut rng = SmallRng::seed_from_u64(42);
        // Baseline: without exclusion, Tech::BrakingHsg IS eligible!
        let base_spec = json!({
            "kind": "Root",
            "children": [{ "kind": "Stage", "params": { "level": 24 } }]
        });
        let tree_base = Tree::load(&base_spec.to_string()).unwrap();
        let cands_base = eligible_with_bindings(&st, &mut rng, None, Some(&tree_base), true, false, false, vec![]);
        assert!(
            cands_base.iter().any(|(o, _)| o.kind() == "Tech::BrakingHsg"),
            "baseline stage must include Tech::BrakingHsg on steep ice"
        );
        let cands_ex = eligible_with_bindings(&st, &mut rng, None, Some(&tree_ex), true, false, false, vec![]);
        assert!(
            !cands_ex.iter().any(|(o, _)| o.kind() == "Tech::BrakingHsg"),
            "exclude_directives: [Tech::CUpBrakingHsg] must exclude Tech::BrakingHsg"
        );

        // Legacy atlas using `Tech::CUpBrakingHsg: 0.0` in Stage `directive_weights` also disables `Tech::BrakingHsg`!
        let zero_spec = json!({
            "kind": "Root",
            "children": [{
                "kind": "Stage",
                "params": {
                    "level": 24,
                    "directive_weights": { "Tech::CUpBrakingHsg": 0.0 }
                }
            }]
        });
        let tree_zero = Tree::load(&zero_spec.to_string()).unwrap();
        let cands_zero = eligible_with_bindings(&st, &mut rng, None, Some(&tree_zero), true, false, false, vec![]);
        assert!(
            !cands_zero.iter().any(|(o, _)| o.kind() == "Tech::BrakingHsg"),
            "directive_weights Tech::CUpBrakingHsg: 0.0 must disable Tech::BrakingHsg"
        );
    }
}
