//! The GA expansion (GA share): venturi's open-loop GA, with its
//! discounted-ETA fitness, from a cell's state towards one objective that
//! obrrt-objectives' `Registry` generates there.
//!
//! 1. Restore the cell's state (in the GA worker's `base`) and read it with
//!    objects.
//! 2. Generate v2 objectives (`Registry::generate`) and keep those that may
//!    start here: `base_criteria`, `exists_in`, a finite `start_eta`, not
//!    modal. (A busy cell never gets here: it is a press-through pellet; a
//!    modal state or one with no objective falls back to a pellet.)
//! 3. With learning on, sample a completion rate for each kind from its stage
//!    posterior, then apply the progress bonus, atlas weights and share floors.
//!    Blend that prior with measured yield per frame, then convert desired
//!    frame shares to pick weights using the cost per expansion.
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
use crate::inputs::Operator;
use crate::search::plan;
use crate::objective::Tree;
use crate::search::{Worker, play_on};

/// Per objective kind: GA expansions towards it, those that met it, those
/// that added or improved another cell, cells added and improved, frames.
#[derive(Default, Clone, Copy, Debug)]
pub struct KindStats {
    pub elig: u64,
    pub tried: u64,
    pub met: u64,
    pub succ: u64,
    pub added: u64,
    pub improved: u64,
    pub frames: u64,
    /// Pseudo-counts `[tried, met, succ]` borrowed from the other stages
    /// (`crate::directive_bandit::contextual`); zero in the tables that count real tries.
    /// [`rate`](Self::rate) and [`is_dead_throttled`](Self::is_dead_throttled) read them
    /// with the counts; the counts themselves stay this table's own evidence.
    pub prior: [f64; 3],
    /// The share of the counts above that [`record`](Self::record) has discounted.
    /// The counts stay exact totals (telemetry, pooling between stages); the selection
    /// rules read [`recent`](Self::recent).
    pub faded: Evidence,
}

/// [`KindStats`] counts after discounting.
#[derive(Default, Clone, Copy, Debug)]
pub struct Evidence {
    pub tried: f64,
    pub met: f64,
    pub succ: f64,
    pub added: f64,
    pub improved: f64,
    pub frames: f64,
}

impl KindStats {
    /// Adds one expansion. From 32 recent tries on, older evidence fades by 1.5% per
    /// try (as `Archive::credit` does for lanes and groups), so a kind that failed
    /// early in a Stage recovers once a later phase of it makes the kind work.
    pub(crate) fn record(&mut self, met: bool, m: &crate::archive::Merged, frames: u64) {
        const DISCOUNT: f64 = 0.985;
        const DISCOUNT_AT: f64 = 32.0;
        let e = self.recent();
        if e.tried >= DISCOUNT_AT {
            let f = &mut self.faded;
            f.tried += (1.0 - DISCOUNT) * e.tried;
            f.met += (1.0 - DISCOUNT) * e.met;
            f.succ += (1.0 - DISCOUNT) * e.succ;
            f.added += (1.0 - DISCOUNT) * e.added;
            f.improved += (1.0 - DISCOUNT) * e.improved;
            f.frames += (1.0 - DISCOUNT) * e.frames;
        }
        self.tried += 1;
        self.met += met as u64;
        self.succ += (m.changed > 0) as u64;
        self.added += m.added as u64;
        self.improved += m.improved as u64;
        self.frames += frames;
    }

    /// The discounted counts: what selection should believe now.
    pub(crate) fn recent(&self) -> Evidence {
        let left = |total: u64, faded: f64| (total as f64 - faded).max(0.0);
        Evidence {
            tried: left(self.tried, self.faded.tried),
            met: left(self.met, self.faded.met),
            succ: left(self.succ, self.faded.succ),
            added: left(self.added, self.faded.added),
            improved: left(self.improved, self.faded.improved),
            frames: left(self.frames, self.faded.frames),
        }
    }

    /// Learned weight multiplier: strongly rewards Directives that actually
    /// *complete* (`met`) so impossible/0%-met Directives decay quickly instead
    /// of hogging budget merely by wandering into adjacent buckets.
    pub fn rate(&self) -> f64 {
        let [tried, met, succ] = self.prior;
        let e = self.recent();
        (e.met + met + 0.15 * (e.succ + succ) + 1.0) / (e.tried + tried + 2.0)
    }

    /// Reward sustained frame improvements even below one cell per try.
    /// Borrowed pseudo-tries have no corresponding archive yield.
    fn productive(&self) -> bool {
        let e = self.recent();
        self.tried > 0 && (e.added + e.improved >= e.tried || (e.improved >= 10.0 && e.improved * 4.0 >= e.tried))
    }

    /// Match Archive::credit's discount for additions. A trivial completion
    /// loop alone earns no archive yield.
    pub(crate) fn archive_yield(&self) -> f64 {
        let e = self.recent();
        (e.improved + crate::archive::SIDEWAYS_CREDIT as f64 * e.added) / e.frames.max(1.0)
    }

    fn loses_explicit_floor(&self) -> bool {
        let e = self.recent();
        !self.productive()
            && ((e.tried >= EXPLICIT_HIGH_WEIGHT_TRIALS && e.met < 0.5) || (e.tried >= 35.0 && e.met / e.tried < 0.02))
    }

    /// Throttle low-yield directives with poor completion rates:
    /// `tried >= 20 && met == 0`, or `tried >= 30 && met / tried < 2%` (pseudo-counts
    /// included; less than half a met counts as none).
    pub fn is_dead_throttled(&self) -> bool {
        let e = self.recent();
        let (tried, met) = (e.tried + self.prior[0], e.met + self.prior[1]);
        !self.productive() && ((tried >= 20.0 && met < 0.5) || (tried >= 30.0 && met / tried < 0.02))
    }

    pub fn json(&self) -> Value {
        json!({"elig": self.elig, "tried": self.tried, "met": self.met, "succ": self.succ, "added": self.added, "improved": self.improved, "frames": self.frames, "rate": self.rate()})
    }
}

/// Minimum explicit Atlas `directive_weights` value (`atlas_w >= 10.0`) that qualifies
/// an eligible directive kind for minimum-share protection against dominant high-`obj_weight`
/// kinds (`Star::Collect`, `BowserStage::Enter`, etc.) in `--load-m64` speed mode.
const EXPLICIT_HIGH_WEIGHT_MIN: f64 = 10.0;
/// Fair trial budget before an explicitly high-weighted directive (`atlas_w >= 10.0`) with
/// low yield and `met == 0` loses its minimum-share floor and cools down cleanly.
const EXPLICIT_HIGH_WEIGHT_TRIALS: f64 = 25.0;
/// Maximum combined share reserved for under-floored explicitly high-weighted kinds, and
/// per-kind floor cap, so dominant working kinds (`Star::Collect`, etc.) retain >= 55%.
const EXPLICIT_FLOOR_COMBINED_CAP: f64 = 0.45;
const EXPLICIT_FLOOR_PER_KIND_CAP: f64 = 0.15;

/// v147: Minimum effective cost (frames per attempt) for frame-budget allocation.
/// Ultra-short directives (`Mario::Settle` ~3f, `Rng::Toggle` ~5f, `Pause::GtPhase` ~5f)
/// had tiny denominators `C = F/N`, inflating their pick weight via `typical / C` and
/// starving real physics directives (`BitFS::PyramidOscillate`, `Inverse::DynGeo`,
/// `Tech::SquishCancel`). Clamping `C_eff = max(C, C_MIN)` prevents micro-churn
/// directives from dominating >40% of frame budget while leaving 25f+ directives untouched.
const COST_MIN_FRAMES: f64 = 24.0;

/// v97: per-object directive kinds that spawn one candidate per live object near Mario
/// (`Coin::Collect`: one per `INTERACT_COIN`) keep at most this many instances' worth of pick
/// mass. Live v96 `run_sl100c_sweep_8m` (JP SL meadow, seed `seed_f104764`): 117 meadow coins
/// x `Coin::Collect` w=56 took 68% of the pick mass on every riding-shell cell, leaving
/// `Coins::ShellMeadowSweep` 6.7% and `Shell::Drive` 0.08%; with only ~90 riding cells
/// (`SLShell:90c`) in 8 min both got 0 tries.
pub(crate) const PER_OBJECT_KIND_MASS_CAP: f64 = 4.0;

/// Directive kinds generated once per nearby object (their summed weight grows with the
/// object count, not with how useful the kind is).
fn is_per_object_kind(kind: &str) -> bool {
    kind == "Coin::Collect"
}

/// While Mario rides a Koopa shell (`ACT_FLAG_RIDING_SHELL`, `0x0001_0000`, set in
/// `ACT_RIDING_SHELL_GROUND` `0x2081_0446` / `_JUMP` `0x0281_089A` / `_FALL` `0x0081_089B`),
/// shell-riding directives get at least this share of the pick mass: riding cells are rare
/// in the archive, so each one must actually try the shell route.
pub(crate) const SHELL_RIDE_MIN_SHARE: f64 = 0.35;

fn is_shell_ride_kind(kind: &str) -> bool {
    matches!(kind, "Coins::ShellMeadowSweep" | "Shell::Drive")
}

/// v97 fix for the `0`-try `Coins::ShellMeadowSweep` / `Shell::Drive` gate (see
/// [`PER_OBJECT_KIND_MASS_CAP`]): caps per-object kinds at `PER_OBJECT_KIND_MASS_CAP`
/// instances' worth of mass (relative weights within the kind preserved), then, on
/// riding-shell states, lifts shell-riding kinds to `SHELL_RIDE_MIN_SHARE` combined.
pub(crate) fn rebalance_instance_mass(
    st: &St,
    mut scored: Vec<(Arc<dyn Objective>, f64, Option<f64>)>,
) -> Vec<(Arc<dyn Objective>, f64, Option<f64>)> {
    let mut count: BTreeMap<&'static str, (usize, f64, f64)> = BTreeMap::new();
    for (o, w, _) in &scored {
        if is_per_object_kind(o.kind()) {
            let e = count.entry(o.kind()).or_insert((0, 0.0, 0.0));
            e.0 += 1;
            e.1 += *w;
            e.2 = e.2.max(*w);
        }
    }
    for (o, w, _) in scored.iter_mut() {
        if let Some(&(n, sum, max_w)) = count.get(o.kind())
            && n as f64 > PER_OBJECT_KIND_MASS_CAP
            && sum > 0.0
        {
            *w *= (PER_OBJECT_KIND_MASS_CAP * max_w / sum).min(1.0);
        }
    }
    lift_shell_rides(st, scored.iter_mut().map(|(o, w, _)| (o.kind(), w)).collect());
    scored
}

/// On riding-shell states, lifts shell-riding kinds to [`SHELL_RIDE_MIN_SHARE`] combined.
fn lift_shell_rides(st: &St, mut mass: Vec<(&'static str, &mut f64)>) {
    if !st.action_has(obrrt_core::layout::ACT_FLAG_RIDING_SHELL) {
        return;
    }
    let total: f64 = mass.iter().map(|(_, w)| **w).sum();
    let shell: f64 = mass.iter().filter(|(k, _)| is_shell_ride_kind(k)).map(|(_, w)| **w).sum();
    if shell > 0.0 && total > shell && shell / total < SHELL_RIDE_MIN_SHARE {
        let scale = SHELL_RIDE_MIN_SHARE * (total - shell) / ((1.0 - SHELL_RIDE_MIN_SHARE) * shell);
        for (k, w) in mass.iter_mut() {
            if is_shell_ride_kind(k) {
                **w *= scale;
            }
        }
    }
}

/// Applies a proportional minimum selection share floor to active, explicitly high-weighted
/// directive kinds (`atlas_w >= 10.0`, not yet past their fair 25-try dead-cooling budget)
/// so low-`obj_weight` tech directives (`Tech::BljAny`, `WallKick::Climb`, etc.) are never
/// starved below ~0.5% by high-`obj_weight` / multi-instance `Star::Collect` or
/// `BowserStage::Enter` candidates. Preserves relative weights within every kind and across
/// all non-floored kinds.
fn apply_explicit_high_weight_floors(
    scored: Vec<(Arc<dyn Objective>, f64, Option<f64>)>,
) -> Vec<(Arc<dyn Objective>, f64)> {
    let total_w: f64 = scored.iter().map(|(_, w, _)| *w).sum();
    if total_w <= 0.0 {
        return scored.into_iter().map(|(o, w, _)| (o, w)).collect();
    }
    let mut kind_w: BTreeMap<&'static str, f64> = BTreeMap::new();
    let mut boost_aw: BTreeMap<&'static str, f64> = BTreeMap::new();
    for (o, w, floor_aw) in &scored {
        *kind_w.entry(o.kind()).or_insert(0.0) += *w;
        if let Some(aw) = *floor_aw {
            let entry = boost_aw.entry(o.kind()).or_insert(0.0);
            if aw > *entry {
                *entry = aw;
            }
        }
    }
    if boost_aw.is_empty() {
        return scored.into_iter().map(|(o, w, _)| (o, w)).collect();
    }
    let sum_aw: f64 = boost_aw.values().sum();
    if sum_aw <= 0.0 {
        return scored.into_iter().map(|(o, w, _)| (o, w)).collect();
    }
    let mut under: BTreeMap<&'static str, f64> = BTreeMap::new();
    let mut under_floor_sum = 0.0;
    let mut under_orig_sum = 0.0;
    for (&k, &aw) in &boost_aw {
        let kw = kind_w.get(k).copied().unwrap_or(0.0);
        if kw <= 0.0 {
            continue;
        }
        let target_share = (EXPLICIT_FLOOR_COMBINED_CAP * (aw / sum_aw)).min(EXPLICIT_FLOOR_PER_KIND_CAP);
        if kw / total_w < target_share {
            under.insert(k, target_share);
            under_floor_sum += target_share;
            under_orig_sum += kw;
        }
    }
    if under.is_empty() {
        return scored.into_iter().map(|(o, w, _)| (o, w)).collect();
    }
    let rest_w = total_w - under_orig_sum;
    if rest_w <= 0.0 || under_floor_sum >= 0.95 {
        return scored.into_iter().map(|(o, w, _)| (o, w)).collect();
    }
    let new_total = rest_w / (1.0 - under_floor_sum);
    let mut scales: BTreeMap<&'static str, f64> = BTreeMap::new();
    for (k, target_share) in under {
        let kw = kind_w[k];
        scales.insert(k, (target_share * new_total) / kw);
    }
    scored
        .into_iter()
        .map(|(o, w, _)| {
            let s = scales.get(o.kind()).copied().unwrap_or(1.0);
            (o, w * s)
        })
        .collect()
}

/// Computes `(effective_fm, effective_m)` for a directive given its stage/global
/// [`KindStats`], atlas weight `fm`, and frontier focus flags.
///
/// - Fresh / untried directives (`ks` is `None` or `tried < 20`) are never starved.
/// - Low-yield directives (`tried >= 20 && met == 0`, or `tried >= 30 && met/tried < 2%`)
///   are aggressively cooled to `<= 0.02` with `fm` capped at `1.0` so GA budget
///   flows immediately to working movement & proactive tech directives.
pub(crate) fn kind_bandit_mult(
    ks: Option<&KindStats>,
    raw_m: f64,
    fm: f64,
    frontier_focus: bool,
    star_far_or_pre100c: bool,
) -> (f64, f64) {
    if ks.is_some_and(KindStats::is_dead_throttled) {
        return (fm.min(1.0), (raw_m * 0.02).min(0.02));
    }
    let dead_kind = ks.is_some_and(|s| {
        let e = s.recent();
        e.tried >= 8.0 && e.met < 0.5 && !s.productive()
    });
    let floor_ok = !dead_kind && !star_far_or_pre100c;
    if frontier_focus && floor_ok && fm >= 6.0 {
        (fm, raw_m.max(0.55))
    } else if frontier_focus && floor_ok && fm >= 4.0 {
        (fm, raw_m.max(0.15))
    } else {
        (fm, raw_m)
    }
}

/// Parses `(course, index)` from `Mission::ReachStar` / `Mission::ReachBox` /
/// `Mission::ReachRedCoinStar` / `Mission::ReachHiddenStar` / `Mission::ReachLoadedStar`
/// objective keys (`"Mission {course}-{index} (...)"` or `"LoadedStar {course}-{index} ..."`).
fn mission_star_target(kind: &str, key: &str) -> Option<(i16, u8)> {
    let rest = match kind {
        "Mission::ReachStar"
        | "Mission::ReachBox"
        | "Mission::ReachRedCoinStar"
        | "Mission::ReachHiddenStar" => key.strip_prefix("Mission ")?,
        "Mission::ReachLoadedStar" => key.strip_prefix("LoadedStar ")?,
        _ => return None,
    };
    let pair = rest.split_whitespace().next()?;
    let (c, i) = pair.split_once('-')?;
    Some((c.parse().ok()?, i.parse().ok()?))
}

/// Returns `true` if a `(course, index)` star target is already owned in
/// `st.course_stars` OR conflicts with a `TrialGoal::Stars` required course
/// bitmask when no spare stars remain (`st.stars + missing_cnt >= n`).
/// v102: per-Stage directive weight floor for `Rng::DustBurn` in the castle hubs
/// (`L6`/`L16`/`L26`) while runtime `--rng-targets` are active.
pub(crate) const RNG_DIAL_HUB_DUST_BURN_WEIGHT: f64 = 2.0;

/// v102: `RrCarpet::Ride` only leads to RR stars `0,1,3,4,5` (and RR 100c coins).
/// Gate it off when `--trial-goal` pins RR stars, none of the still-missing
/// required ones is a carpet star (nor `RR:7` 100c), and there are no spare stars.
pub(crate) fn rr_ride_gated_off(st: &St, trial_goal: Option<crate::config::TrialGoal>) -> bool {
    let Some(crate::config::TrialGoal::Stars { n, req_stars, .. }) = trial_goal else {
        return false;
    };
    let req = req_stars[14];
    if req == 0 {
        return false;
    }
    let missing = req & !st.course_stars[14];
    let leads = obrrt_objectives::extra::rides::rr::ride_leads_mask() | 0x40;
    missing != 0 && missing & leads == 0 && st.stars + missing.count_ones() as i16 >= n
}

/// v103: `BlueCoinSwitch::Chain` only feeds the course's 100-coin star (blue
/// coins are worth 5). Gate it off when `--trial-goal` pins stars of the
/// current course, none of the still-missing required ones is `COURSE:7`
/// (100c), and there are no spare stars (US `WDW:S3` visit offered it `20/0`).
pub(crate) fn coin_chain_gated_off(st: &St, trial_goal: Option<crate::config::TrialGoal>) -> bool {
    let Some(crate::config::TrialGoal::Stars { n, req_stars, .. }) = trial_goal else {
        return false;
    };
    if !(1..=15).contains(&st.course) {
        return false;
    }
    let c = st.course as usize - 1;
    let missing = req_stars[c] & !st.course_stars[c];
    missing != 0 && missing & 0x40 == 0 && st.stars + missing.count_ones() as i16 >= n
}

/// v104 Fix 3: in-course focus gate (JP `SL` post-100c bandit hijack:
/// `MrBlizzard::Circle 1074/853`, `Object::Break 660/13`, `RedCoin::Next 561`,
/// `WarpHole::Enter`, `Moneybag::DupeOscillate 298/228` with the reds done and
/// `--trial-goal stars:95@6.2+SL:5+SL:7`). Applies only while the goal pins
/// stars of the CURRENT main course that are still missing and there is no
/// spare star (`st.stars + missing >= n`), i.e. every remaining star must be
/// one of them. Then:
/// - coin sources that are not a star (`MrBlizzard::Circle`, non-star
///   `Object::Break`, `Moneybag::DupeOscillate`) are off once the course's
///   100c is not needed (owned / not required; `Object::Break` stays while a
///   missing required star is a `!` box), and also within 5 coins of it
///   while a required regular star is still missing (the 100c star spawns at
///   Mario: the last coins belong to `Coins::Spawn100NearStar`);
/// - `RedCoin::Next` / `RedCoin::Chain2` are off once the red-coin star is not
///   needed or all 8 reds are in, unless the 100c still needs coins;
/// - `WarpHole::Enter` is off when every missing required star with a fixed
///   spot is in the current area and the 100c is not needed.
/// v105: courses whose 100-coin leg never needs a warp hole / teleporter out of
/// the current area (`SL` area 1; `THI` areas 1/2, linked by pipes).
fn single_area_100c(course: i16, area: u8) -> bool {
    matches!((course, area), (10, 1) | (13, 1) | (13, 2))
}

/// v116/v120: coins a red coin is worth, and the minimum coin count from which
/// taking the 8th red coin enables single-cutscene overlap:
/// - At `97c`, taking the 8th red (`97 -> 99`) arms `bhvRedCoinStarMarker`'s
///   4-frame spawn delay, and grabbing 1 nearby yellow coin (`99 -> 100`, e.g.
///   SL Spindrift coin) during those 4 frames spawns BOTH stars inside ONE
///   single `time_stop=0x4a` cutscene (saving ~115-125f vs `98 -> 100`, which
///   triggers the 100c cutscene FIRST and queues the red-star cutscene second!).
/// - Below `97c` (`<= 96c`), the 8th red coin would play the red-star cutscene
///   well before 100c, so `RedCoin::Next` / `RedCoin::Chain2` stay gated off.
pub(crate) const RED_COIN_VALUE: i16 = 2;
pub(crate) const PRE_100C_LAST_RED_MIN_COINS: i16 = 100 - RED_COIN_VALUE - 1; // 97c!

/// v116/v120: pre-100c 8th-red-coin cutscene guard. While `--trial-goal` pins
/// the current course's 100c star (`COURSE:7`, bit 6) as still missing AND the
/// course's red-coin star is uncollected, `RedCoin::Next` / `RedCoin::Chain2`
/// are off at `red_coins >= 7 && coins < 97`: premature `<= 96c` grabs are
/// held back while `97c` (4-frame `97->99+1=100` single-cutscene overlap!) and
/// `98..99c` stay open. Earlier reds (`red_coins < 7`) and goals that do not
/// pin the 100c are untouched.
pub(crate) fn pre_100c_last_red_gated_off(okind: &str, st: &St, trial_goal: Option<crate::config::TrialGoal>) -> bool {
    if !matches!(okind, "RedCoin::Next" | "RedCoin::Chain2") {
        return false;
    }
    let Some(crate::config::TrialGoal::Stars { req_stars, .. }) = trial_goal else {
        return false;
    };
    if !(1..=15).contains(&st.course) {
        return false;
    }
    let c = st.course as usize - 1;
    let red_bit = course_red_coin_star_bit(st.course);
    let needs_100c = req_stars[c] & !st.course_stars[c] & 0x40 != 0;
    let red_star_open = red_bit != 0 && st.course_stars[c] & red_bit == 0;
    needs_100c && red_star_open && (7..8).contains(&st.red_coins) && st.coins < PRE_100C_LAST_RED_MIN_COINS
}

/// v117: While Mario is actively flying/pinballing at hyperspeed (`|fv| >= 120`,
/// e.g. TTC `V094-V097` 200-600 u/f post-BLJ climbs), slow `32 u/f` walking/pole/
/// platform directives cannot fire usefully and previously wasted >55% of GA tries
/// (`Platform::Board 93`, `Pole::Climb 93`, `Platform::Ride 27/0`). Gate them off
/// so `Tech::HyperClimb`, `WallKick::*`, and `Speed::ReachRoute` get the budget.
#[inline]
pub(crate) fn hyperspeed_slow_directive_gated_off(okind: &str, st: &St) -> bool {
    st.forward_vel.abs() >= 120.0
        && matches!(
            okind,
            "Platform::Board" | "Platform::Ride" | "Platform::ApexJump" | "Pole::Climb"
        )
}

pub(crate) fn course_focus_gated_off(okind: &str, st: &St, trial_goal: Option<crate::config::TrialGoal>) -> bool {
    if pre_100c_last_red_gated_off(okind, st, trial_goal)
        || hyperspeed_slow_directive_gated_off(okind, st)
    {
        return true;
    }
    if !matches!(
        okind,
        "MrBlizzard::Circle"
            | "Object::Break"
            | "Moneybag::DupeOscillate"
            | "RedCoin::Next"
            | "RedCoin::Chain2"
            | "WarpHole::Enter"
            | "Teleporter::Enter"
    ) {
        return false;
    }
    let Some(crate::config::TrialGoal::Stars { n, req_stars, .. }) = trial_goal else {
        return false;
    };
    if !(1..=15).contains(&st.course) {
        return false;
    }
    let c = st.course as usize - 1;
    let missing = req_stars[c] & !st.course_stars[c];
    if missing == 0 || st.stars + (missing.count_ones() as i16) < n {
        return false;
    }
    let coins_needed = missing & 0x40 != 0;
    let regular_missing = missing & 0x3F != 0;
    let coin_tail = coins_needed && regular_missing && st.coins >= 95;
    match okind {
        "MrBlizzard::Circle" | "Moneybag::DupeOscillate" => !coins_needed || coin_tail,
        // A missing `!`-box star (`SL:4` "Whirl from the Freezing Pond") still needs its box.
        "Object::Break" => {
            (!coins_needed || coin_tail)
                && !(0..6u8).any(|i| {
                    missing & (1 << i) != 0
                        && obrrt_objectives::extra::missions::star_spot_zone(st.course, i)
                            .is_some_and(|(_, _, k)| k == obrrt_objectives::extra::missions::SpotKind::Box)
                })
        }
        "RedCoin::Next" | "RedCoin::Chain2" => {
            let red_bit = course_red_coin_star_bit(st.course);
            let reds_needed = red_bit != 0 && missing & red_bit != 0 && st.red_coins < 8;
            !reds_needed && (!coins_needed || coin_tail)
        }
        // v105: also while the 100c is still needed in a course whose 100c leg is
        // single-area (`SL` area 1, `THI` Huge/Tiny: area changes there go by
        // pipe, not by warp hole), e.g. JP `stars:95@6.2+SL:5+SL:7` pre-100c
        // leaked 12% of cells into the igloo, and `stars:86+THI:7` went
        // `WarpHole::Enter 20/0`.
        "WarpHole::Enter" | "Teleporter::Enter" => {
            (!coins_needed || single_area_100c(st.course, st.area))
                && (0..6u8).filter(|i| missing & (1 << i) != 0).all(|i| {
                    obrrt_objectives::extra::missions::star_spot_zone(st.course, i)
                        .is_some_and(|(l, a, _)| (l, a) == (st.level, st.area))
                })
        }
        _ => false,
    }
}

/// v115: the star bit a `BigBully::PushOff` directive collects in `course`
/// (`0` when the course has no star-granting Big Bully).
/// * `SL` (course 10): `SL:2` "Chill with the Bully" (the Chill Bully) -> bit `0x02`.
/// * `LLL` (course 7, level 22): `LLL:1` "Boil the Big Bully" -> bit `0x01`.
pub(crate) fn big_bully_star_bit(course: i16) -> u8 {
    match course {
        10 => 0x02,
        7 => 0x01,
        _ => 0,
    }
}

/// v115: unrequested-star Big Bully hijack guard. `BigBully::PushOff` only ever
/// collects the bully's own star. When `--trial-goal` pins `req_stars` for the
/// current course, the bully's star is NOT required and no spare stars remain
/// (`st.stars + missing_total >= n`), pushing the bully can never help: zero the
/// directive so `SL:100c`/`LLL:100c` coin legs cannot drift into `SL:2`/`LLL:1`
/// (v114 US `SL:100c+S5` at `SL` mask `0x00`, 10 coins: 200-300 `PushOff`
/// attempts, export hijacked to `SL:2` instead of `SL:7`). A course with
/// `req_stars == 0` (full-game mode) is untouched.
pub(crate) fn bully_push_off_gated_off(st: &St, trial_goal: Option<crate::config::TrialGoal>) -> bool {
    let Some(crate::config::TrialGoal::Stars { n, req_stars, .. }) = trial_goal else {
        return false;
    };
    if !(1..=25).contains(&st.course) {
        return false;
    }
    let bit = big_bully_star_bit(st.course);
    if bit == 0 {
        return false;
    }
    let req = req_stars[st.course as usize - 1];
    if req == 0 || req & bit != 0 {
        return false;
    }
    let missing_total: i16 = (0..25)
        .map(|i| (req_stars[i] & !st.course_stars[i]).count_ones() as i16)
        .sum();
    st.stars + missing_total >= n
}

pub(crate) fn star_target_gated_off(
    course: i16,
    index: u8,
    st: &St,
    trial_goal: Option<crate::config::TrialGoal>,
) -> bool {
    if index <= 6 && st.has_star(course, index) {
        return true;
    }
    if let Some(crate::config::TrialGoal::Stars { n, req_stars, .. }) = trial_goal {
        if (1..=25).contains(&course) && index <= 6 {
            let req = req_stars[course as usize - 1];
            if req != 0 {
                let owned = st.course_stars[course as usize - 1];
                let missing = req & !owned;
                let missing_cnt = missing.count_ones() as i16;
                let bit = 1u8 << index;
                if missing != 0 && (missing & bit) == 0 && st.stars + missing_cnt >= n {
                    return true;
                }
                // v93 `Course_SL` S5-before-100c leak: when the goal needs this course's
                // 100-coin star (`COURSE:7`) and it is still missing, every other star of the
                // course exits the level (coin count lost) -> gate it off even with spare
                // stars, and even when that star is itself required (it must come after 100c).
                if (missing & 0x40) != 0 && index < 6 {
                    return true;
                }
            }
        }
    }
    false
}

/// Returns `true` if a `Mission::Reach*` star directive targets a star bit that is
/// already owned in `st.course_stars` OR would conflict with a `TrialGoal::Stars`
/// required course bitmask (e.g. chasing `CCM:S6` during a `stars:6+CCM:0x08` trial).
pub(crate) fn mission_star_gated_off(
    kind: &str,
    key: &str,
    st: &St,
    trial_goal: Option<crate::config::TrialGoal>,
) -> bool {
    let Some((course, index)) = mission_star_target(kind, key) else {
        return false;
    };
    star_target_gated_off(course, index, st, trial_goal)
}

/// Returns the 0-based red-coin star bitmask (`1 << index`) for SM64 course `1..=24`,
/// or `0` if the course has no red-coin star (e.g. PSS = 19).
#[inline]
fn course_red_coin_star_bit(course: i16) -> u8 {
    match course {
        1..=5 => 1 << 3,          // BoB, WF, JRB, CCM, BBH: S4 (0x08)
        6 => 1 << 1,              // HMC: S2 (0x02)
        7 | 9 | 12 | 15 => 1 << 2, // LLL, DDD, TTM, RR: S3 (0x04)
        8 | 10 | 11 | 13 => 1 << 4, // SSL, SL, WDW, THI: S5 (0x10)
        14 => 1 << 5,             // TTC: S6 (0x20)
        16..=18 | 20..=24 => 1,   // BitDW, BitFS, BitS, CotMC, TotWC, VCutM, WMotR, SA: S1 (0x01)
        _ => 0,
    }
}

/// Returns the concrete non-hub `(level, area)` target zone pinned by `trial_goal`
/// when Mario is navigating a castle hub (`L6 / L16 / L26`) directly into one
/// destination level (never triggers on multi-course runs like `stars:16@21.1`
/// starting from 0 stars, or when the goal itself is inside a castle hub).
fn hub_hard_target_zone(
    st: &St,
    trial_goal: Option<crate::config::TrialGoal>,
) -> Option<(u16, u8)> {
    let tg = trial_goal?;
    let zone = match tg {
        crate::config::TrialGoal::Zone { level, area, .. } => Some((level, area)),
        crate::config::TrialGoal::Coins { zone, .. }
        | crate::config::TrialGoal::Dialog { zone, .. } => zone,
        crate::config::TrialGoal::Stars { n, zone: Some((gl, ga)), req_stars, .. } => {
            let need = n.saturating_sub(st.stars);
            if need <= 0 {
                Some((gl, ga))
            } else {
                let c = obrrt_core::course_of_level(gl as u32);
                let single_course_req =
                    (1..=25i16).all(|ci| ci == c || req_stars[ci as usize - 1] == 0);
                let max_stars_in_course = if (1..=15).contains(&c) {
                    7
                } else if c > 0 {
                    1
                } else {
                    0
                };
                if single_course_req && need <= max_stars_in_course {
                    Some((gl, ga))
                } else {
                    None
                }
            }
        }
        crate::config::TrialGoal::Keys { n, zone: Some((gl, ga)), .. } if st.keys >= n => {
            Some((gl, ga))
        }
        _ => None,
    }?;
    if matches!(zone.0, 6 | 16 | 26) {
        None
    } else {
        Some(zone)
    }
}

/// Returns `true` when `o` is a hub entrance, gated castle star door, or
/// BitS-only hub climb directive that cannot lead toward the concrete non-hub
/// destination pinned by `trial_goal` (e.g. RR/TTC/BitS entrances, 50★/70★
/// doors on 3F, or `Tech::Climb3F` during `--trial-goal zone:31.1` WMOTR).
pub(crate) fn hub_target_gated_off(
    o: &dyn Objective,
    st: &St,
    trial_goal: Option<crate::config::TrialGoal>,
) -> bool {
    if !matches!(st.level, 6 | 16 | 26) {
        return false;
    }
    let Some((goal_level, _goal_area)) = hub_hard_target_zone(st, trial_goal) else {
        return false;
    };
    let okind = o.kind();
    if !matches!(
        okind,
        "SecretEntrance::Enter"
            | "Painting::Enter"
            | "BowserStage::Enter"
            | "StarDoor::Enter"
            | "Door::Enter"
            | "TtcClock::EnterAt"
            | "BbhEntrance::Enter"
            | "SunSpot::Stand"
            | "Tech::Climb3F"
            | "Tech::EndlessStairsBlj"
    ) {
        return false;
    }
    !o.allows_hub_target(st, goal_level)
}

/// Trial-goal directive focus multiplier:
/// 1. In Castle hubs (`L6 / L16 / L26`) when `--trial-goal` targets a specific
///    course/Bowser/secret level `goal_level`, down-weight `TtcClock::EnterAt`
///    (when `goal_level != 14`) and `Painting::Enter` / `BowserStage::Enter` /
///    `SecretEntrance::Enter` / `StarDoor::Enter` / `Tech::Climb3F` targeting a
///    different level to `0.02x..0.05x`.
/// 2. Inside a course when `TrialGoal::Stars` pins specific `req_stars` with no
///    spare stars left (`st.stars + missing_cnt >= n`):
///    - If `100c` (`0x40`) is NOT required, down-weight unrelated coin-farming
///      directives (`Coins::ClusterTour`, `Coins::Milestone`, `Coins::Reach100`,
///      `TwoStar::CoinRun`, etc.) to `0.15x`.
///    - If neither `100c` nor the course's red-coin star is required, down-weight
///      unrelated red-coin directives (`RedCoin::*`, `RedCoins::*`, etc.) to `0.15x`.
pub(crate) fn trial_goal_focus_mult(
    o: &dyn Objective,
    st: &St,
    trial_goal: Option<crate::config::TrialGoal>,
) -> f64 {
    let Some(tg) = trial_goal else {
        return 1.0;
    };
    let okind = o.kind();

    // 1. Castle-hub destination focus (e.g. `hub103` -> `stars:104@15.1` RR).
    let hub_target = match tg {
        crate::config::TrialGoal::Stars { n, zone: Some((gl, _)), .. } => Some((gl, st.stars >= n)),
        crate::config::TrialGoal::Keys { n, zone: Some((gl, _)), .. } => Some((gl, st.keys >= n)),
        crate::config::TrialGoal::Zone { level: gl, .. } => Some((gl, true)),
        _ => None,
    };
    if let Some((goal_level, goal_count_met)) = hub_target
        && matches!(st.level, 6 | 16 | 26)
        && !matches!(goal_level, 6 | 16 | 26)
    {
        let wrong_ttc = okind == "TtcClock::EnterAt" && goal_level != 14;
        let wrong_hub_dir = matches!(
            okind,
            "Painting::Enter"
                | "BowserStage::Enter"
                | "SecretEntrance::Enter"
                | "StarDoor::Enter"
                | "BbhEntrance::Enter"
                | "SunSpot::Stand"
                | "Tech::Climb3F"
                | "Tech::EndlessStairsBlj"
        ) && !o.allows_hub_target(st, goal_level);
        if wrong_ttc || wrong_hub_dir {
            return if goal_count_met { 0.02 } else { 0.05 };
        }
    }

    // 2. In-course required-star focus (e.g. `TTM:S2` `stars:76+TTM:0x02`).
    if let crate::config::TrialGoal::Stars { n, req_stars, .. } = tg
        && (1..=25).contains(&st.course)
    {
        let req = req_stars[st.course as usize - 1];
        if req != 0 {
            let owned = st.course_stars[st.course as usize - 1];
            let missing = req & !owned;
            let missing_cnt = missing.count_ones() as i16;
            if missing != 0 && st.stars + missing_cnt >= n {
                let needs_100c = (missing & 0x40) != 0;
                let red_bit = course_red_coin_star_bit(st.course);
                let needs_red = red_bit != 0 && (missing & red_bit) != 0;
                if !needs_100c
                    && matches!(
                        okind,
                        "Coins::ClusterTour"
                            | "Coins::Milestone"
                            | "Coins::Reach100"
                            | "Coins::Spawn100NearStar"
                            | "TwoStar::CoinRun"
                            | "TwoStar::WingRing"
                            | "CoinFormation::Sweep"
                            | "Moneybag::DupeOscillate"
                    )
                {
                    return 0.15;
                }
                if !needs_red
                    && !needs_100c
                    && matches!(
                        okind,
                        "RedCoin::Next"
                            | "RedCoin::Chain2"
                            | "RedCoins::Collect"
                            | "RedCoin::Ride"
                            | "WdwRed::Collect"
                            | "WingRed::Collect"
                    )
                {
                    return 0.15;
                }
            }
        }
    }

    1.0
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
    /// The cell the rollouts start from.
    pub src: usize,
    /// The cell the selector picked, which gets the credit. Differs from `src` when a
    /// directive snapped to a closer cell.
    pub selected: usize,
    /// The rollouts start at a node below `src` (a shell-landing seed), not at its own.
    pub detached: bool,
    /// `selected`'s estimate when it was picked.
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
                | "Tech::RrCarpetBlj"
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
/// - When explicit `--rng-targets` were passed, unlock `Rng::Toggle` inside courses
///   (non-hub levels) and in any stage without `RngLens` lenses so mid-course RNG
///   branching (e.g. `L4A1` BBH:S6 `--rng-targets 0x807e`) is immediately eligible.
/// - When the active Stage declares `RngLens` lens(s), ONLY offer `Rng::Toggle` when
///   Mario is inside or approaching (`<= RNG_LENS_APPROACH_MARGIN`) an active `RngLens`
///   choke point (respecting its coin/level/area/object gates).
/// - When the Stage has no `RngLens` lenses and no `--rng-targets` were passed, offer
///   `Rng::Toggle` only if the Stage explicitly sets a positive `Rng::Toggle` weight
///   (or the atlas declares no `RngLens` lenses at all).
pub(crate) fn rng_toggle_allowed(tree: Option<&Tree>, st: &St) -> bool {
    rng_toggle_allowed_with_targets(
        tree,
        st,
        obrrt_objectives::extra::tech::rng_grind::has_rng_targets(),
    )
}

pub(crate) fn rng_toggle_allowed_with_targets(
    tree: Option<&Tree>,
    st: &St,
    has_explicit_targets: bool,
) -> bool {
    let Some(t) = tree else { return true };
    if has_explicit_targets && !matches!(st.level, 6 | 16 | 26) {
        return true;
    }
    let g = t.group(st) as usize;
    if g > 0 && t.stage_has_rng_lens(g) {
        return t.near_rng_lens(st, RNG_LENS_APPROACH_MARGIN);
    }
    if has_explicit_targets {
        return true;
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
        st, rng, kinds, None, tree, None, frontier_focus, allow_red_coins, allow_coins, Vec::new(),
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
            | "Inverse::FollowGuide"
            | "Inverse::Arc"
            | "Inverse::Wallkick"
            | "Inverse::Wallclip"
            | "Inverse::PusherClip"
            | "Inverse::EnemyLure"
            | "Inverse::Cannon"
            | "Inverse::RngSteer"
            | "Inverse::DynGeo"
            | "Inverse::DynLaunch"
            | "Inverse::SpeedBuild"
            | "Inverse::PuDeathPlaneHop"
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
            | "Tech::SquishCancel"
            | "Tech::StarDanceClip"
            | "Tech::TurnAroundAirWalk"
            | "Tech::BooOverlap"
            | obrrt_objectives::extra::tech::bitfs_pyramid::KIND
            | obrrt_objectives::extra::tech::bitfs_seesaw::KIND
            | "Tech::ArmDeathWarp"
            | "Tech::HeldCarryStar"
            | "Tech::GrowHeldBobomb"
            | "Tech::ShellRejump"
            | "Swim::Breaststroke"
    )
}

#[inline]
pub(crate) fn matches_directive_entry(pattern: &str, okind: &str) -> bool {
    obrrt_objectives::kind_matches_pattern(pattern, okind)
        || kind_alias(okind).is_some_and(|a| obrrt_objectives::kind_matches_pattern(pattern, a))
}

/// True when the incumbent route has shell-riding frames inside the active speed/trial window,
/// boosting `Tech::ShellRejump`'s directive weight (`5x`) so shell visits focus on preserving >64 u/f.
pub(crate) fn route_has_shell_boost(route: Option<&crate::speed::Route>, cfg: &Config) -> bool {
    let Some(r) = route else {
        return false;
    };
    if r.guide_mode {
        return false;
    }
    let from = cfg.speed.from_frame.max(cfg.trial_from);
    r.has_shell_frames_in_window(from, cfg.speed.to_frame)
}

#[allow(clippy::too_many_arguments)]
pub(crate) fn eligible_with_bindings(
    st: &St,
    rng: &mut SmallRng,
    kinds: Option<&BTreeMap<&'static str, KindStats>>,
    stage_kinds: Option<&BTreeMap<&'static str, KindStats>>,
    tree: Option<&Tree>,
    trial_goal: Option<crate::config::TrialGoal>,
    frontier_focus: bool,
    allow_red_coins: bool,
    allow_coins: bool,
    bindings: Vec<Arc<dyn Objective>>,
) -> Vec<(Arc<dyn Objective>, f64)> {
    eligible_with_bindings_opts(
        st,
        rng,
        kinds,
        stage_kinds,
        tree,
        trial_goal,
        frontier_focus,
        allow_red_coins,
        allow_coins,
        bindings,
        false,
        false,
        None,
    )
}

#[allow(clippy::too_many_arguments)]
fn eligible_with_bindings_opts(
    st: &St,
    rng: &mut SmallRng,
    kinds: Option<&BTreeMap<&'static str, KindStats>>,
    stage_kinds: Option<&BTreeMap<&'static str, KindStats>>,
    tree: Option<&Tree>,
    trial_goal: Option<crate::config::TrialGoal>,
    frontier_focus: bool,
    allow_red_coins: bool,
    allow_coins: bool,
    bindings: Vec<Arc<dyn Objective>>,
    shell_window_boost: bool,
    sample: bool,
    mut observation: Option<&mut Observation>,
) -> Vec<(Arc<dyn Objective>, f64)> {
    if st.modal() {
        return Vec::new();
    }
    // Optional strict allowlist of directive kinds (`--only-kinds Tech::PssAbcButtBounce,Tech::PssAbcBrakingHs`).
    let only_kinds = ONLY_KINDS.get().and_then(|v| v.as_deref());
    let rare = tree.map_or(&[][..], |t| t.rare_directives(st));
    let require_100c = tree.is_some_and(|t| t.require_100c_first(st));
    let pre_100c_course = (1..=15).contains(&st.course) && !st.has_star(st.course, 6);
    // When a bound `Inverse::GoTo`, `Inverse::Wallkick`, or `WallKick::Climb` aims >250u
    // above Mario (e.g. BBH 2F balcony overhang), boost `WallKick::*` /
    // `TripleJumpWallKick::Climb` eligibility so wall-kick climbs are not starved to ~0.1%.
    let has_bound_wallkick = bindings.iter().any(|b| b.kind() == "WallKick::Climb");
    let high_goto_target = bindings.iter().any(|b| {
        matches!(b.kind(), "Inverse::GoTo" | "Inverse::Wallkick" | "WallKick::Climb")
            && b.steer_target(st).is_some_and(|p| p[1] - st.pos[1] > 250.0)
    });
    // OBRRT_SPEC: plus the declarative objectives (none when unset).
    // When a Stage explicitly binds `WallKick::Climb` to a target volume, suppress
    // unbound `Registry` `WallKick::Climb` instances so Mario climbs the target wall
    // instead of random nearby walls.
    let mut draws = crate::directive_bandit::Draws::default();
    // Keep ordinary searches (including their RNG stream) unchanged.
    let bonly = tree.filter(|t| ["BOnly::PunchAdvance", "BOnly::WaitAndTap"].iter()
        .any(|k| t.config.directive_weights.get(*k).is_some_and(|&w| w > 0.0)))
        .map(|_| obrrt_objectives::bonly::generate(rng));
    let scored: Vec<(Arc<dyn Objective>, f64, Option<f64>)> = (obrrt_objectives::Registry
        .generate(st, rng)
        .into_iter()
        .filter(|o| !(has_bound_wallkick && o.kind() == "WallKick::Climb"))
        .chain(bonly.into_iter().flatten())
        .chain(obrrt_spec::extra(st))
        .chain(bindings))
        .filter_map(|o| {
            let okind = o.kind();
            let is_100c_star = okind == "Star::Collect" && o.key().starts_with("Star100c ");
            // v93: any directive that ends on a regular star of *this* course (`target_star()`
            // or `Mission::Reach*` keys, e.g. `Mission::ReachStar SL:S5`) exits the course just
            // like `Star::Collect` does, so it gets the same strict 100c-first ordering.
            let regular_star_here = || {
                o.target_star()
                    .or_else(|| mission_star_target(okind, &o.key()))
                    .is_some_and(|(c, i)| c == st.course && i < 6)
            };
            if pre_100c_course
                && ((okind == "Star::Collect" && !is_100c_star) || (okind != "Star::Collect" && regular_star_here()))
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
                    .any(|pat| matches_directive_entry(pat, okind))
            {
                return None;
            }
            if let Some(ref allow) = only_kinds {
                if !allow.iter().any(|pat| matches_directive_entry(pat, okind)) {
                    return None;
                }
            }
            if o.modal() || !o.base_criteria(st) || !o.exists_in(st) {
                if okind.starts_with("Inverse::") && let Some(obs) = observation.as_deref_mut() {
                    let reason = if okind == "Inverse::SpeedBuild" && st.alive() {
                        "VelOrAction"
                    } else {
                        "Other"
                    };
                    obs.rejects.push((okind, reason));
                }
                return None;
            }
            if mission_star_gated_off(okind, &o.key(), st, trial_goal)
                || o.target_star().is_some_and(|(c, i)| star_target_gated_off(c, i, st, trial_goal))
                || hub_target_gated_off(o.as_ref(), st, trial_goal)
                || (okind == "RrCarpet::Ride" && rr_ride_gated_off(st, trial_goal))
                || (okind == "BlueCoinSwitch::Chain" && coin_chain_gated_off(st, trial_goal))
                || (course_focus_gated_off(okind, st, trial_goal))
                || (okind == "BigBully::PushOff" && bully_push_off_gated_off(st, trial_goal))
            {
                return None;
            }
            let eta0 = start_eta(o.as_ref(), st);
            if !eta0.is_finite() {
                if okind.starts_with("Inverse::") && let Some(obs) = observation.as_deref_mut() {
                    obs.rejects.push((okind, "Other"));
                }
                return None;
            }
            // The kind's statistics in this cell's stage (its own tries, shrunk towards the
            // other stages' by `directive_bandit`); the run-wide table without a stage context.
            let eff_ks = stage_kinds
                .and_then(|sk| sk.get(o.kind()))
                .or_else(|| kinds.and_then(|k| k.get(o.kind())));
            let raw_m = if sample {
                draws.weight(okind, eff_ks, rng)
            } else {
                eff_ks.map_or(1.0, KindStats::rate)
            };
            // Declarative per-Stage directive weights declared in the Atlas JSON take precedence
            // (0.0 cleanly disables a directive in that Stage; works in both explore and speedup).
            let atlas_w = tree.and_then(|t| {
                t.directive_weight(st, okind)
                    .or_else(|| kind_alias(okind).and_then(|a| t.directive_weight(st, a)))
            });
            if matches!(okind, obrrt_objectives::extra::tech::bitfs_pyramid::KIND
                | obrrt_objectives::extra::tech::bitfs_seesaw::KIND) && atlas_w.is_none() {
                return None;
            }
            if atlas_w.is_some_and(|w| w <= 0.0) {
                return None;
            }
            // Opt-in techniques with default weight 0.0 in existing atlases unless
            // explicitly enabled via `directive_weights` (or `--only-kinds`).
            if matches!(okind, "Tech::SquishCancel" | "Tech::BooOverlap")
                && tree.is_some()
                && atlas_w.is_none()
                && only_kinds.is_none()
            {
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
            fm *= trial_goal_focus_mult(o.as_ref(), st, trial_goal);
            if okind == "Rng::Toggle"
                && obrrt_objectives::extra::tech::rng_grind::has_rng_targets()
                && !matches!(st.level, 6 | 16 | 26)
                && tree.is_none_or(|t| t.stage_directive_weight(st, "Rng::Toggle").is_none())
            {
                fm = fm.max(4.0);
            }
            // v102: runtime `--rng-targets` hub RNG dialing. `Rng::DustBurn` is the only
            // directive that deliberately burns `+12..+32` calls on a leash before the
            // painting/cage fade; the atlas' global `0.15` (tuned for normal searches) left it
            // at 1 try in a 10-min `L6A2` dial. Floor it in the castle hubs (an explicit stage
            // `0.0` still disables it above).
            if okind == "Rng::DustBurn"
                && obrrt_objectives::extra::tech::rng_grind::has_rng_targets()
                && matches!(st.level, 6 | 16 | 26)
            {
                fm = fm.max(RNG_DIAL_HUB_DUST_BURN_WEIGHT);
            }
            if okind == "Tech::ShellRejump"
                && shell_window_boost
                && !eff_ks.is_some_and(KindStats::is_dead_throttled)
            {
                fm *= 5.0;
            }
            let high_wk_boost = high_goto_target
                && matches!(
                    okind,
                    "WallKick::Climb" | "WallKick::SideFlip" | "TripleJumpWallKick::Climb" | "WallKick::Redirect"
                );
            if high_wk_boost {
                fm = fm.max(6.0) * 3.0;
            }
            // Optional near-star boost declared on the Atlas Root (`near_star_boost: [max_eta, weight]`).
            let near_star = tree.and_then(|t| t.near_star_boost());
            let star_far_or_pre100c =
                o.kind() == "Star::Collect" && ((allow_coins && st.coins < 100 && !is_100c_star) || eta0 > 200.0);
            let protected = rare.iter().any(|k| k == okind);
            let (fm, m) = if protected {
                // Keep the stage multiplier even after a long run of misses.
                (fm, raw_m.max(0.15))
            } else if frontier_focus
                && o.kind() == "Star::Collect"
                && near_star.is_some_and(|(max_e, _)| eta0 < max_e)
                && atlas_w != Some(0.0)
                && !(allow_coins && st.coins < 100 && !is_100c_star)
                && !eff_ks.is_some_and(KindStats::is_dead_throttled)
            {
                (near_star.unwrap().1, raw_m.max(0.35))
            } else if high_wk_boost && (atlas_w.is_some_and(|w| w >= 8.0) || (okind == "WallKick::Climb" && has_bound_wallkick)) {
                // Explicitly upweighted or stage-bound wall-kick directives under a high (>250u)
                // target keep a bounded exploration floor so dead-throttling doesn't starve them to 0.1%.
                (fm, raw_m.max(0.15))
            } else {
                kind_bandit_mult(eff_ks, raw_m, fm, frontier_focus, star_far_or_pre100c)
            };
            let w = o.obj_weight(st) * m * fm;
            let explicit_dead = !protected && eff_ks.is_some_and(KindStats::loses_explicit_floor);
            let floor_aw = atlas_w
                .filter(|&aw| aw >= EXPLICIT_HIGH_WEIGHT_MIN && !star_far_or_pre100c && !explicit_dead);
            (w.is_finite() && w > 0.0).then_some((o, w, floor_aw))
        })
        .collect();
    let scored = yield_follow_guide_to_near_star(st, scored);
    allocate_pick_mass(st, scored, stage_kinds.or(kinds), rare)
}

/// Turns scored candidates (weight, optional explicit atlas weight) into pick mass.
///
/// The floors run twice. Before the cost correction they are part of its prior; that
/// correction then rescales every kind by yield and cost, which used to crush a floored
/// kind to under 1%. So the minimum shares are restored on its result, weakest guarantee
/// first: explicit atlas weights, shell riding, then the stage's rare kinds.
fn allocate_pick_mass(
    st: &St,
    scored: Vec<(Arc<dyn Objective>, f64, Option<f64>)>,
    stats: Option<&crate::directive_bandit::KindMap>,
    rare: &[String],
) -> Vec<(Arc<dyn Objective>, f64)> {
    let scored = rebalance_instance_mass(st, scored);
    let floors: Vec<Option<f64>> = scored.iter().map(|c| c.2).collect();
    let mut scored = apply_explicit_high_weight_floors(scored);
    if let Some(stats) = stats {
        allocate_by_cost(&mut scored, stats);
        scored = apply_explicit_high_weight_floors(
            scored.into_iter().zip(floors).map(|((o, w), floor)| (o, w, floor)).collect(),
        );
        lift_shell_rides(st, scored.iter_mut().map(|(o, w)| (o.kind(), w)).collect());
    }
    reserve_rare(&mut scored, rare);
    scored
}

/// Reserve 5% of picks per eligible rare kind (20% combined at most).
/// Apply this *after* the cost correction, once per kind regardless of
/// instance count. Missing, ineligible and explicitly disabled kinds get zero.
fn reserve_rare(scored: &mut [(Arc<dyn Objective>, f64)], rare: &[String]) {
    if rare.is_empty() || scored.len() < 2 {
        return;
    }
    let mut mass = BTreeMap::new();
    let mut total = 0.0;
    for (obj, w) in scored.iter() {
        total += w;
        if rare.iter().any(|k| k == obj.kind()) {
            *mass.entry(obj.kind()).or_insert(0.0) += w;
        }
    }
    if mass.is_empty() {
        return;
    }
    let floor = 0.05_f64.min(0.20 / mass.len() as f64);
    // Solve final_total = total + sum(max(floor * final_total - mass, 0)).
    // Each iteration adds at least one newly underweight kind or converges.
    let mut threshold = floor * total;
    loop {
        let mut rest = total;
        let mut reserved = 0.0;
        for &w in mass.values().filter(|&&w| w < threshold) {
            rest -= w;
            reserved += floor;
        }
        let next = floor * rest / (1.0 - reserved);
        if next <= threshold {
            break;
        }
        threshold = next;
    }
    for (obj, w) in scored {
        if let Some(&original) = mass.get(obj.kind())
            && original > 0.0 && original < threshold
        {
            *w *= threshold / original;
        }
    }
}

pub(crate) fn median(values: &mut [f64]) -> f64 {
    values.sort_unstable_by(f64::total_cmp);
    (values[(values.len() - 1) / 2] + values[values.len() / 2]) * 0.5
}

/// Each kind gets one budget, even when it offers several targets. The
/// existing weights (including exploration floors) are a prior on *frames*.
/// Only real observations in this context have a matching cost and reward.
fn allocate_by_cost(scored: &mut [(Arc<dyn Objective>, f64)], stats: &crate::directive_bandit::KindMap) {
    const PRIOR_TRIES: f64 = crate::directive_bandit::PRIOR_UNKNOWN;
    if scored.len() < 2 || stats.is_empty() {
        return;
    }
    let mut mass = BTreeMap::new();
    for (obj, weight) in scored.iter() {
        *mass.entry(obj.kind()).or_insert(0.0) += weight;
    }
    let mut total = 0.0;
    let mut positive = Vec::with_capacity(mass.len());
    let mut frames = 0.0;
    let mut tries = 0.0;
    for (&kind, &weight) in &mass {
        if let Some(s) = stats.get(kind).filter(|s| s.frames > 0 && s.tried > 0) {
            total += weight;
            let rate = s.archive_yield();
            if rate > 0.0 {
                positive.push(rate);
            }
            let e = s.recent();
            frames += e.frames;
            tries += e.tried;
        }
    }
    if tries == 0.0 {
        return;
    }
    // Limit short, high-churn outliers in both the numerator and denominator.
    // Count each eligible kind once and exclude zeros from the median.
    let cap = if positive.len() >= 3 {
        3.0 * median(&mut positive)
    } else {
        f64::INFINITY
    };
    let rates: f64 = positive.iter().map(|r| r.min(cap)).sum();
    // Keep cold kinds at their original weight (estimated pooled cost).
    // Dividing by mean cost is essential: proportional picks alone would
    // multiply a long kind's desired frame share by its duration again.
    let typical = frames / tries;
    for (&kind, weight) in &mut mass {
        let Some(s) = stats.get(kind).filter(|s| s.frames > 0 && s.tried > 0) else {
            *weight = 1.0;
            continue;
        };
        let e = s.recent();
        let n = e.tried;
        let target = if rates > 0.0 { total * s.archive_yield().min(cap) / rates } else { *weight };
        let budget = (PRIOR_TRIES * *weight + n * target) / (PRIOR_TRIES + n);
        let cost = (e.frames / n).max(COST_MIN_FRAMES);
        *weight = (budget / *weight) * (typical / cost);
    }
    for (obj, weight) in scored {
        *weight *= mass[obj.kind()];
    }
}

/// ETA (frames) under which a `Star::Collect` counts as "immediately collectable".
pub(crate) const FOLLOW_GUIDE_STAR_YIELD_ETA: f64 = 90.0;

/// v106: never let `Inverse::FollowGuide` starve a `Star::Collect` that is
/// immediately collectable: cap its weight at a quarter of the near-star mass and
/// drop its explicit-weight floor for this cell.
pub(crate) fn yield_follow_guide_to_near_star(
    st: &St,
    mut scored: Vec<(Arc<dyn Objective>, f64, Option<f64>)>,
) -> Vec<(Arc<dyn Objective>, f64, Option<f64>)> {
    let near_star: f64 = scored
        .iter()
        .filter(|(o, _, _)| o.kind() == "Star::Collect" && start_eta(o.as_ref(), st) <= FOLLOW_GUIDE_STAR_YIELD_ETA)
        .map(|(_, w, _)| *w)
        .sum();
    if near_star > 0.0 {
        for (o, w, floor) in scored.iter_mut() {
            if o.kind() == crate::follow_guide::KIND {
                *w = w.min(0.25 * near_star);
                *floor = None;
            }
        }
    }
    scored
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

type Kind = &'static str;

#[derive(Default)]
pub(crate) struct Observation {
    pub eligible: Vec<Kind>,
    pub rejects: Vec<(Kind, &'static str)>,
    pub done: Option<(Kind, Vec<Kind>)>,
}

fn distinct(cands: &[(Arc<dyn Objective>, f64)]) -> Vec<Kind> {
    let mut kinds = Vec::with_capacity(cands.len().min(16));
    for (obj, _) in cands {
        let kind = obj.kind();
        if kinds.last() != Some(&kind) && !kinds.contains(&kind) {
            kinds.push(kind);
        }
    }
    kinds
}

impl Observation {
    fn candidates(&mut self, st: &St, tree: &Tree, cands: &[(Arc<dyn Objective>, f64)]) {
        self.eligible = distinct(cands);
        self.rejects.retain(|(kind, _)| {
            !tree.directive_weight(st, kind).is_some_and(|w| w <= 0.)
                && !tree.exclude_directives().iter().any(|p| matches_directive_entry(p, kind))
                && ONLY_KINDS.get().and_then(|v| v.as_ref())
                    .is_none_or(|allow| allow.iter().any(|p| matches_directive_entry(p, kind)))
        });
    }
}

pub(crate) struct Probe<'a> {
    pub tree: &'a Tree,
    pub guide: Option<&'a crate::speed::Route>,
    pub trial: Option<crate::config::TrialGoal>,
    pub entry: u32,
    pub observation: &'a mut Observation,
}

impl Probe<'_> {
    // attempt_full commits a single directive into tmp before returning.
    // Sample once, before harvest overwrites tmp, even for zero-input success.
    fn terminal(self, game: &SM64Game, cfg: &Config, kind: Kind, start: &St, att: &obrrt_search::ga::Attempt) {
        use rand::SeedableRng;
        let Some(segment) = att.segments.first().filter(|s| s.success) else { return };
        let st = segment.end.as_ref().map_or(start, |(end, _)| end);
        if st.modal() {
            self.observation.done = Some((kind, Vec::new()));
            return;
        }
        let tree = self.tree;
        let age = if st.zone() == start.zone() { st.frame.saturating_sub(self.entry) } else { 0 };
        let key = tree.key_with_zone_frames(st, Some(age));
        let anchor = self.guide.and_then(|r| r.guide_anchor_state(st)).map(|(i, _)| i);
        let bindings = crate::bindings::objectives_from_meta(
            game, st, tree, tree.group(st), age, &key, self.guide, anchor,
        );
        let cands = eligible_with_bindings_opts(
            st, &mut SmallRng::seed_from_u64(st.frame as u64), None, None, Some(tree),
            self.trial, cfg.frontier_bias > 0., tree.tracks_red_coins(st), tree.tracks_coins(st),
            bindings, route_has_shell_boost(self.guide, cfg), false, None,
        );
        self.observation.done = Some((kind, distinct(&cands)));
    }
}

/// One GA expansion of cell `src` (see the module doc).
#[allow(clippy::too_many_arguments)]
pub(crate) fn expand(
    w: &mut Worker,
    archive: &Archive,
    tree: &Tree,
    cfg: &Config,
    kinds: &BTreeMap<&'static str, KindStats>,
    stage_kinds: Option<&BTreeMap<&'static str, KindStats>>,
    guide: Option<&crate::speed::Route>,
    mut src: usize,
    mut rng: SmallRng,
    obs: &mut Observation,
) -> Result<GaOut> {
    let selected = src;
    let mut cell = &archive.cells[src];
    let p = cell.p();
    archive.restore(&mut w.ga.base, cell.node as usize)?;
    let mut st = read_state(&w.ga.base, cell.frames, true);
    let allow_red_coins = tree.tracks_red_coins(&st);
    let allow_coins = tree.tracks_coins(&st);
    let (bindings, rejects) = obrrt_objectives::inverse::InverseGoTo::capture_rejects(|| {
        crate::bindings::objectives(&w.ga.base, &st, tree, archive, cell, guide)
    });
    obs.rejects = rejects;
    let shell_boost = route_has_shell_boost(guide, cfg);
    let cands = eligible_with_bindings_opts(
        &st,
        &mut rng,
        cfg.ga.learn.then_some(kinds),
        cfg.ga.learn.then_some(stage_kinds).flatten(),
        Some(tree),
        archive.trial_goal,
        cfg.frontier_bias > 0.0,
        allow_red_coins,
        allow_coins,
        bindings,
        shell_boost,
        cfg.ga.learn,
        Some(obs),
    );
    obs.candidates(&st, tree, &cands);
    if cands.is_empty() {
        let (op, inputs) = plan(archive, cfg, src, &mut rng);
        let r = w.play(archive, tree, cfg, src, inputs, false)?;
        let frames = r.inputs.len() as u64;
        return Ok(GaOut { src, selected: src, detached: false, p, op, parts: vec![r], kind: None, met: false, eligible: 0, frames });
    }
    let (obj, _) = &cands[pick(cands.iter().map(|c| c.1), &mut rng)];
    let obj: Arc<dyn Objective> = if obj.kind() == "Tech::ShellRejump"
        && let Some(r) = guide.filter(|r| !r.guide_mode)
    {
        let rc = r.ref_coins_slice(st.frame, 130);
        Arc::new(obrrt_objectives::extra::tech::shell_rejump::ShellRejump::new(&st).with_ref_coins(rc))
    } else {
        obj.clone()
    };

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
    if met {
        Probe {
            tree, guide, trial: archive.trial_goal,
            entry: archive.entry_frames(cell.node as usize), observation: obs,
        }.terminal(&w.ga.tmp, cfg, obj.kind(), &st, &att);
    }
    let mut frames = att.frames;

    /// Maximum deduplicated non-winner last-gen end rollouts ingested in `Harvest::Ends`
    /// so coordinator replay stays bounded (`< 5%` overhead even at 16 workers) while
    /// still harvesting distinct population endpoints atomically.
    const MAX_HARVEST_ENDS: usize = 6;
    let mut runs: Vec<(Vec<GamePad>, bool)> = Vec::new();
    let winner: Vec<GamePad> = att.segments.iter().flat_map(|s| s.inputs.iter().copied()).collect();
    if !winner.is_empty() {
        runs.push((winner.clone(), true));
    }
    if let Some(d) = &att.dense {
        let mut added_ends = 0usize;
        for c in &d.cands {
            if c.inputs.is_empty() || c.inputs == winner {
                continue;
            }
            if cfg.ga.harvest == Harvest::Ends && added_ends >= MAX_HARVEST_ENDS {
                break;
            }
            runs.push((c.inputs.clone(), cfg.ga.harvest == Harvest::All));
            added_ends += 1;
        }
    }
    let mut parts = Vec::with_capacity(runs.len());
    let g = &mut w.ga;
    for (inputs, every) in runs {
        g.tmp.sync_from(&g.base)?;
        frames += inputs.len() as u64;
        parts.push(play_on(&mut g.tmp, archive, tree, cfg, src, inputs, false, every)?);
    }
    Ok(GaOut { src, selected, detached: false, p, op: Operator::Ga, parts, kind: Some(obj.kind()), met, eligible: cands.len(), frames })
}

/// Self-contained Directive GA job planned on the coordinator and executed
/// 100% lock-free on an async worker thread.
#[allow(dead_code)]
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
#[allow(clippy::too_many_arguments, dead_code)]
pub(crate) fn plan_directive_job(
    game: &mut SM64Game,
    archive: &Archive,
    tree: &Tree,
    cfg: &Config,
    kinds: &BTreeMap<&'static str, KindStats>,
    stage_kinds: Option<&BTreeMap<&'static str, KindStats>>,
    guide: Option<&crate::speed::Route>,
    mut src: usize,
    rng: &mut SmallRng,
) -> Result<Option<DirectivePlan>> {
    let mut cell = &archive.cells[src];
    let st = read_state(game, cell.frames, true);
    let allow_red_coins = tree.tracks_red_coins(&st);
    let allow_coins = tree.tracks_coins(&st);
    let bindings = crate::bindings::objectives(game, &st, tree, archive, cell, guide);
    let shell_boost = route_has_shell_boost(guide, cfg);
    let cands = eligible_with_bindings_opts(
        &st,
        rng,
        cfg.ga.learn.then_some(kinds),
        cfg.ga.learn.then_some(stage_kinds).flatten(),
        Some(tree),
        archive.trial_goal,
        cfg.frontier_bias > 0.0,
        allow_red_coins,
        allow_coins,
        bindings,
        shell_boost,
        cfg.ga.learn,
        None,
    );
    if cands.is_empty() {
        return Ok(None);
    }
    let (obj, _) = &cands[pick(cands.iter().map(|c| c.1), rng)];
    let obj: Arc<dyn Objective> = if obj.kind() == "Tech::ShellRejump"
        && let Some(r) = guide.filter(|r| !r.guide_mode)
    {
        let rc = r.ref_coins_slice(st.frame, 130);
        Arc::new(obrrt_objectives::extra::tech::shell_rejump::ShellRejump::new(&st).with_ref_coins(rc))
    } else {
        obj.clone()
    };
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

/// Coordinator-side planner that launches `Tech::ShellRejump` directly from an incumbent
/// `JUMP/FALL -> GROUND` shell-landing seed (`Speed::shell_seeds`), attaching the incumbent's
/// exact coin curve so the GA stays on the 100-coin line while fixing missed 1f re-jumps.
#[allow(dead_code)]
pub(crate) fn plan_shell_rejump_seed_job(
    game: &mut SM64Game,
    archive: &Archive,
    tree: &Tree,
    seed: &crate::speed::ShellLandingSeed,
) -> Result<Option<DirectivePlan>> {
    use obrrt_objectives::extra::tech::shell_rejump::ShellRejump;
    if let Some(allow) = ONLY_KINDS.get().and_then(|v| v.as_deref())
        && !allow.iter().any(|pat| matches_directive_entry(pat, "Tech::ShellRejump"))
    {
        return Ok(None);
    }
    if tree
        .exclude_directives()
        .iter()
        .any(|pat| matches_directive_entry(pat, "Tech::ShellRejump"))
    {
        return Ok(None);
    }
    archive.restore(game, seed.node)?;
    let st = read_state(game, seed.frame, true);
    if !ShellRejump::applies(&st) {
        return Ok(None);
    }
    if tree.directive_weight(&st, "Tech::ShellRejump").is_some_and(|w| w <= 0.0) {
        return Ok(None);
    }
    let obj: Arc<dyn Objective> = Arc::new(ShellRejump::new(&st).with_ref_coins(seed.ref_coins.clone()));
    Ok(Some(DirectivePlan {
        src: seed.src,
        node: seed.node,
        frames: seed.frame,
        p: seed.p,
        busy: false,
        start_zone: seed.start_zone,
        save: game.save_state(),
        obj,
        eligible: 1,
    }))
}

/// v125: Pure worker-side directive pick result (zero `coord_game`, zero 8.3 MB
/// `SaveState` clone). If `snap_req` is `Some`, the worker leaves `w.ga.base`
/// loaded with `src` and asks the coordinator for a pure-RAM frontier-snap
/// candidate (~5-15 us), then tests the snapped cell on `w.ga.tmp`.
pub(crate) struct SnapRequest {
    pub tgt: [f32; 3],
    pub stay_in_lane: bool,
    pub keep_coins: bool,
    pub level: u16,
}

pub(crate) struct DirectivePick {
    pub obj: Arc<dyn Objective>,
    pub eligible: usize,
    pub snap_req: Option<SnapRequest>,
}

/// v125: Runs directive eligibility + selection completely on a worker thread
/// whose `game` (`w.ga.base`) already holds cell `src`'s restored state.
#[allow(clippy::too_many_arguments)]
pub(crate) fn pick_directive_on_worker(
    game: &SM64Game,
    tree: &Tree,
    cfg: &Config,
    group: u16,
    frames: u32,
    entry_frames: u32,
    key: &[crate::archive::Entry],
    guide_anchor: Option<usize>,
    kinds: Option<&BTreeMap<&'static str, KindStats>>,
    stage_kinds: Option<&BTreeMap<&'static str, KindStats>>,
    guide: Option<&crate::speed::Route>,
    trial_goal: Option<crate::config::TrialGoal>,
    rng: &mut SmallRng,
    obs: &mut Observation,
) -> Option<DirectivePick> {
    let st = read_state(game, frames, true);
    let allow_red_coins = tree.tracks_red_coins(&st);
    let allow_coins = tree.tracks_coins(&st);
    let (bindings, rejects) = obrrt_objectives::inverse::InverseGoTo::capture_rejects(|| {
        crate::bindings::objectives_from_meta(
            game,
            &st,
            tree,
            group,
            frames.saturating_sub(entry_frames),
            key,
            guide,
            guide_anchor,
        )
    });
    obs.rejects = rejects;
    let shell_boost = route_has_shell_boost(guide, cfg);
    let cands = eligible_with_bindings_opts(
        &st,
        rng,
        cfg.ga.learn.then_some(kinds).flatten(),
        cfg.ga.learn.then_some(stage_kinds).flatten(),
        Some(tree),
        trial_goal,
        cfg.frontier_bias > 0.0,
        allow_red_coins,
        allow_coins,
        bindings,
        shell_boost,
        cfg.ga.learn,
        Some(obs),
    );
    obs.candidates(&st, tree, &cands);
    if cands.is_empty() {
        return None;
    }
    let (obj, _) = &cands[pick(cands.iter().map(|c| c.1), rng)];
    let obj: Arc<dyn Objective> = if obj.kind() == "Tech::ShellRejump"
        && let Some(r) = guide.filter(|r| !r.guide_mode)
    {
        let rc = r.ref_coins_slice(st.frame, 130);
        Arc::new(obrrt_objectives::extra::tech::shell_rejump::ShellRejump::new(&st).with_ref_coins(rc))
    } else {
        obj.clone()
    };
    let eligible = cands.len();
    let snap_req = if cfg.frontier_bias > 0.0
        && !is_snap_excluded(obj.kind())
        && rng.random_bool(0.88)
        && let Some(tgt) = obj.steer_target(&st)
    {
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
        Some(SnapRequest { tgt, stay_in_lane, keep_coins, level: st.level })
    } else {
        None
    };
    Some(DirectivePick { obj, eligible, snap_req })
}

/// v125: Worker-side check for snapped frontier candidate loaded into `game`.
pub(crate) fn snap_candidate_valid(game: &SM64Game, frames: u32, obj: &dyn Objective) -> bool {
    let st2 = read_state(game, frames, true);
    !st2.modal() && obj.base_criteria(&st2) && obj.exists_in(&st2) && start_eta(obj, &st2).is_finite()
}

/// v125: Worker-side `Tech::ShellRejump` seed check directly on restored `w.ga.base`.
pub(crate) fn build_shell_rejump_on_worker(
    game: &SM64Game,
    tree: &Tree,
    seed: &crate::speed::ShellLandingSeed,
) -> Option<Arc<dyn Objective>> {
    use obrrt_objectives::extra::tech::shell_rejump::ShellRejump;
    if let Some(allow) = ONLY_KINDS.get().and_then(|v| v.as_deref())
        && !allow.iter().any(|pat| matches_directive_entry(pat, "Tech::ShellRejump"))
    {
        return None;
    }
    if tree
        .exclude_directives()
        .iter()
        .any(|pat| matches_directive_entry(pat, "Tech::ShellRejump"))
    {
        return None;
    }
    let st = read_state(game, seed.frame, true);
    if !ShellRejump::applies(&st) {
        return None;
    }
    if tree.directive_weight(&st, "Tech::ShellRejump").is_some_and(|w| w <= 0.0) {
        return None;
    }
    Some(Arc::new(ShellRejump::new(&st).with_ref_coins(seed.ref_coins.clone())))
}

/// Lock-free worker execution of a directive whose starting state is ALREADY
/// loaded in `w.ga.base` (zero 8.3 MB `SaveState` allocation!). Returns
/// `(runs, kind, met, sim_frames)`. `w.ga.base` remains unmodified on return so
/// callers can replay each run via `w.ga.tmp.sync_from(&w.ga.base)`.
pub(crate) fn run_directive_on_base(
    w: &mut Worker,
    cfg: &Config,
    cell_frames: u32,
    obj: &dyn Objective,
    mut rng: SmallRng,
    probe: Option<Probe<'_>>,
) -> Result<(Vec<(Vec<GamePad>, bool)>, &'static str, bool, u64)> {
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
    if let Some(probe) = probe {
        probe.terminal(&w.ga.tmp, cfg, obj.kind(), &st, &att);
    }
    const MAX_HARVEST_ENDS: usize = 6;
    let mut runs: Vec<(Vec<GamePad>, bool)> = Vec::new();
    let winner: Vec<GamePad> = att.segments.iter().flat_map(|s| s.inputs.iter().copied()).collect();
    if !winner.is_empty() {
        runs.push((winner.clone(), true));
    }
    if let Some(d) = &att.dense {
        let mut added_ends = 0usize;
        for c in &d.cands {
            if c.inputs.is_empty() || c.inputs == winner {
                continue;
            }
            if cfg.ga.harvest == Harvest::Ends && added_ends >= MAX_HARVEST_ENDS {
                break;
            }
            runs.push((c.inputs.clone(), cfg.ga.harvest == Harvest::All));
            added_ends += 1;
        }
    }
    Ok((runs, obj.kind(), met, att.frames))
}

/// Lock-free worker execution of a [`DirectivePlan`]. Returns `(runs, kind, met, sim_frames)`.
#[allow(dead_code)]
pub(crate) fn run_directive_job(
    w: &mut Worker,
    cfg: &Config,
    save: &SaveState,
    cell_frames: u32,
    obj: &dyn Objective,
    rng: SmallRng,
) -> Result<(Vec<(Vec<GamePad>, bool)>, &'static str, bool, u64)> {
    w.ga.base.load_state(save)?;
    run_directive_on_base(w, cfg, cell_frames, obj, rng, None)
}

#[cfg(test)]
mod speedbuild_ga_tests {
    use super::*;
    use rand::SeedableRng;

    #[test]
    fn v102_rr_carpet_ride_gated_off_for_non_carpet_rr_star_goal() {
        let mut st = St { level: 15, area: 1, stars: 109, ..Default::default() };
        st.course_stars[14] = 0b0000_0011; // RR stars 0,1 owned
        // US V110 `stars:110+RR:3` (RR star index 2: maze, no carpet) -> gated off.
        let g = crate::config::TrialGoal::parse("stars:110+RR:3").unwrap();
        assert!(rr_ride_gated_off(&st, Some(g)));
        // Carpet star (RR:5 -> index 4) -> kept; no RR filter / no goal -> kept.
        assert!(!rr_ride_gated_off(&st, Some(crate::config::TrialGoal::parse("stars:110+RR:5").unwrap())));
        assert!(!rr_ride_gated_off(&st, Some(crate::config::TrialGoal::parse("stars:110").unwrap())));
        assert!(!rr_ride_gated_off(&st, None));
        // Spare stars (n far ahead) -> kept.
        assert!(!rr_ride_gated_off(&st, Some(crate::config::TrialGoal::parse("stars:115+RR:3").unwrap())));
        // RR route directives are now gated by the generic target_star gate.
        assert!(star_target_gated_off(15, 3, &st, Some(g)), "RrSwing::Cross off for RR:3 goal");
        assert!(star_target_gated_off(15, 4, &st, Some(g)), "RrTriangles::Climb off for RR:3 goal");
        assert!(RNG_DIAL_HUB_DUST_BURN_WEIGHT >= 1.5);
    }

    /// v104 Fix 3: JP SL post-100c / post-8-reds hijack. With
    /// `stars:95@6.2+SL:5+SL:7` at 94* (SL S1..S4 + 100c owned, 8 reds in),
    /// every coin/red/warp side directive is gated; before 100c they stay
    /// (except within 5 coins of the star), and goals with slack keep them.
    #[test]
    fn v104_sl_post_100c_side_directives_gated() {
        let tg = |s: &str| Some(crate::config::TrialGoal::parse(s).unwrap());
        let g = tg("stars:95@6.2+SL:5+SL:7");
        const SIDE: [&str; 6] =
            ["MrBlizzard::Circle", "Object::Break", "Moneybag::DupeOscillate", "RedCoin::Next", "RedCoin::Chain2", "WarpHole::Enter"];
        // Post-100c, 8 reds in, SL:5 missing (94* + 1 = 95, no slack).
        let mut st = St { level: 10, area: 1, course: 10, stars: 94, coins: 100, red_coins: 8, ..Default::default() };
        st.course_stars[9] = 0x4F;
        for k in SIDE {
            assert!(course_focus_gated_off(k, &st, g), "{k} must be gated post-100c with reds done");
        }
        // Unrelated kinds are never touched.
        assert!(!course_focus_gated_off("Mission::ReachRedCoinStar", &st, g));
        assert!(!course_focus_gated_off("Star::Collect", &st, g));
        assert!(!course_focus_gated_off("Shell::Drive", &st, g));
        // Slack (stars:96) / no goal / other course pinned: kept.
        for k in SIDE {
            assert!(!course_focus_gated_off(k, &st, tg("stars:96@6.2+SL:5+SL:7")), "{k}: slack");
            assert!(!course_focus_gated_off(k, &st, None), "{k}: no goal");
            assert!(!course_focus_gated_off(k, &st, tg("stars:95+WDW:1")), "{k}: SL not pinned");
        }
        // Reds still missing: red directives kept (SL:5 is the red-coin star).
        let mut reds = st.clone();
        reds.red_coins = 5;
        assert!(!course_focus_gated_off("RedCoin::Next", &reds, g));
        assert!(!course_focus_gated_off("RedCoin::Chain2", &reds, g));
        // 98c, 100c still needed (93* S1..S4): coin sources stay at < 95 coins...
        let mut pre = St { level: 10, area: 1, course: 10, stars: 93, coins: 90, red_coins: 8, ..Default::default() };
        pre.course_stars[9] = 0x0F;
        for k in ["MrBlizzard::Circle", "Object::Break", "Moneybag::DupeOscillate", "RedCoin::Next"] {
            assert!(!course_focus_gated_off(k, &pre, g), "{k}: 100c still needs coins at 90c");
        }
        // ...and within 5 coins of the 100c star (98c) with SL:5 still missing they
        // yield to `Coins::Spawn100NearStar` (the star spawns at Mario).
        pre.coins = 98;
        for k in ["MrBlizzard::Circle", "Object::Break", "Moneybag::DupeOscillate", "RedCoin::Next"] {
            assert!(course_focus_gated_off(k, &pre, g), "{k}: 98c coin tail");
        }
        // v105: SL:5 + SL:7 both live in area 1 -> the igloo warp/teleporter is gated even pre-100c.
        assert!(course_focus_gated_off("WarpHole::Enter", &pre, g));
        assert!(course_focus_gated_off("Teleporter::Enter", &pre, g));
        // 100c alone (`stars:94+SL:7`): no regular star missing -> no coin tail gate.
        assert!(!course_focus_gated_off("MrBlizzard::Circle", &pre, tg("stars:94+SL:7")));
        // SL:6 (igloo, area 2) missing: the warp hole is the route -> kept.
        let mut igloo = st.clone();
        igloo.course_stars[9] = 0x5F;
        igloo.stars = 95;
        assert!(!course_focus_gated_off("WarpHole::Enter", &igloo, tg("stars:96+SL:6")));
        assert!(course_focus_gated_off("MrBlizzard::Circle", &igloo, tg("stars:96+SL:6")));
        // SL:4 (Freezing Pond `!` box) missing: Object::Break kept, the rest gated.
        let mut pond = st.clone();
        pond.course_stars[9] = 0x47;
        pond.stars = 93;
        assert!(!course_focus_gated_off("Object::Break", &pond, tg("stars:95+SL:4+SL:5")));
        assert!(course_focus_gated_off("MrBlizzard::Circle", &pond, tg("stars:95+SL:4+SL:5")));
    }

    /// v116: the 8th red coin is held back until it is the 100th coin
    /// (`red_coins == 7 && coins < 98`), so the red-coin star cutscene never
    /// plays before the 100c star.
    #[test]
    fn v117_hyperspeed_gates_off_slow_directives() {
        let fast = St { level: 14, area: 1, course: 14, forward_vel: 467.8, ..Default::default() };
        for slow_k in ["Platform::Board", "Platform::Ride", "Platform::ApexJump", "Pole::Climb"] {
            assert!(hyperspeed_slow_directive_gated_off(slow_k, &fast), "{slow_k} must gate off at fv=467.8");
            assert!(course_focus_gated_off(slow_k, &fast, None));
        }
        for fast_k in ["Tech::HyperClimb", "WallKick::Climb", "WallKick::Chain", "Speed::ReachRoute", "Star::Collect"] {
            assert!(!hyperspeed_slow_directive_gated_off(fast_k, &fast), "{fast_k} must stay open at hyperspeed");
        }
        let slow = St { forward_vel: 32.0, ..fast };
        assert!(!hyperspeed_slow_directive_gated_off("Platform::Board", &slow));
    }

    #[test]
    fn v116_pre_100c_last_red_coin_guard() {
        let tg = |s: &str| Some(crate::config::TrialGoal::parse(s).unwrap());
        let g = tg("stars:91+SL:5+SL:7");
        let mut st = St { level: 10, area: 1, course: 10, stars: 89, coins: 96, red_coins: 7, ..Default::default() };
        st.course_stars[9] = 0x0F;
        for k in ["RedCoin::Next", "RedCoin::Chain2"] {
            assert!(pre_100c_last_red_gated_off(k, &st, g), "{k}: 7 reds at 96c must wait");
            assert!(course_focus_gated_off(k, &st, g), "{k}: wired into course_focus_gated_off");
            for coins in [0, 50, 96] {
                let s = St { coins, ..st.clone() };
                assert!(course_focus_gated_off(k, &s, g), "{k}: gated at {coins}c");
            }
            // v120: 97c unlocks 4-frame single-cutscene overlap (97->99 on 8th red + 1 yellow -> 100);
            // 98c/99c also stay open.
            for coins in [97, 98, 99] {
                let s = St { coins, ..st.clone() };
                assert!(!pre_100c_last_red_gated_off(k, &s, g), "{k}: guard open at {coins}c");
                assert!(!course_focus_gated_off(k, &s, g), "{k}: eligible at {coins}c");
            }
            // Reds 1..7 are never held back; 8/8 is out of the guard's scope.
            for reds in [0, 3, 6, 8] {
                let s = St { red_coins: reds, ..st.clone() };
                assert!(!pre_100c_last_red_gated_off(k, &s, g), "{k}: {reds} reds");
            }
            // 100c only (slack-free or not), red star still open: same guard.
            assert!(pre_100c_last_red_gated_off(k, &st, tg("stars:90+SL:7")), "{k}: 100c-only goal");
            // 100c owned / not pinned / no goal / red star owned: untouched.
            let mut done = st.clone();
            done.course_stars[9] |= 0x40;
            assert!(!pre_100c_last_red_gated_off(k, &done, g), "{k}: 100c owned");
            assert!(!pre_100c_last_red_gated_off(k, &st, tg("stars:90+SL:5")), "{k}: 100c not pinned");
            assert!(!pre_100c_last_red_gated_off(k, &st, None), "{k}: no goal");
            let mut red_owned = st.clone();
            red_owned.course_stars[9] |= 0x10;
            assert!(!pre_100c_last_red_gated_off(k, &red_owned, tg("stars:91+SL:7")), "{k}: red star owned");
        }
        assert!(!pre_100c_last_red_gated_off("Shell::Drive", &st, g));
        // Other courses use their own red-coin star bit (BoB: S4).
        let mut bob = St { level: 9, area: 1, course: 1, stars: 20, coins: 80, red_coins: 7, ..Default::default() };
        assert!(pre_100c_last_red_gated_off("RedCoin::Next", &bob, tg("stars:22+BOB:4+BOB:7")));
        bob.course_stars[0] = 0x08;
        assert!(!pre_100c_last_red_gated_off("RedCoin::Next", &bob, tg("stars:21+BOB:7")));
    }

    /// v105: `stars:86+THI:7` (JP -64f WR leg, THI:3 Koopa race done): warp holes
    /// are gated in Huge/Tiny while the 100c is pending; a THI:6 (Wiggler cave)
    /// goal and other courses with a pending 100c keep them.
    #[test]
    fn v105_thi_sl_warp_gated_while_single_area_100c_pending() {
        let tg = |s: &str| Some(crate::config::TrialGoal::parse(s).unwrap());
        let mut thi = St { level: 13, area: 1, course: 13, stars: 85, coins: 40, ..Default::default() };
        thi.course_stars[12] = 0x3F;
        assert!(course_focus_gated_off("WarpHole::Enter", &thi, tg("stars:86+THI:7")));
        thi.area = 2;
        assert!(course_focus_gated_off("WarpHole::Enter", &thi, tg("stars:86+THI:7")));
        // THI:6 still required -> the cave hole is the route.
        let mut cave = thi.clone();
        cave.area = 1;
        cave.course_stars[12] = 0x1F;
        cave.stars = 84;
        assert!(!course_focus_gated_off("WarpHole::Enter", &cave, tg("stars:86+THI:6+THI:7")));
        // Not single-area (e.g. HMC 100c pending): unchanged (kept).
        let mut hmc = St { level: 7, area: 1, course: 6, stars: 46, coins: 40, ..Default::default() };
        hmc.course_stars[5] = 0x3F;
        assert!(!course_focus_gated_off("WarpHole::Enter", &hmc, tg("stars:47+HMC:7")));
        // SL:6 (igloo) pinned: kept.
        let mut sl = St { level: 10, area: 1, course: 10, stars: 93, coins: 60, ..Default::default() };
        sl.course_stars[9] = 0x1F;
        assert!(!course_focus_gated_off("Teleporter::Enter", &sl, tg("stars:95+SL:6+SL:7")));
        assert!(course_focus_gated_off("Teleporter::Enter", &sl, tg("stars:94+SL:7")));
    }

    #[test]
    fn v103_wdw_directives_gated_by_trial_goal_star() {
        let tg = |s: &str| Some(crate::config::TrialGoal::parse(s).unwrap());
        // US WDW:S3 visit (`stars:97@6.2+WDW:3`, 96 stars, WDW:S2 owned).
        let mut st = St { level: 11, area: 1, course: 11, stars: 96, ..Default::default() };
        st.course_stars[10] = 0b0000_0010;
        let s3 = tg("stars:97@6.2+WDW:3");
        // WdwRide::Cage -> WDW S4 (index 3): gated off for an S3 goal.
        assert!(star_target_gated_off(11, 3, &st, s3));
        // BlueCoinSwitch::Chain: S3 goal needs no 100c -> gated off.
        assert!(coin_chain_gated_off(&st, s3));
        // Kept when 100c is required, with spare stars, without a WDW pin, or without a goal.
        assert!(!coin_chain_gated_off(&st, tg("stars:98@6.2+WDW:3+WDW:7")));
        assert!(!coin_chain_gated_off(&st, tg("stars:99+WDW:3")));
        assert!(!coin_chain_gated_off(&st, tg("stars:97+BOB:1")));
        assert!(!coin_chain_gated_off(&st, None));
        // Express-elevator goal keeps the cage ride.
        assert!(!star_target_gated_off(11, 3, &st, tg("stars:97+WDW:4")));
        // US WDW:S1 visit (`stars:98@6.2+WDW:1`, 97 stars): cage ride + the
        // `TOP O' THE TOWN` box (index 1) gated off, the S1 box (index 0) kept.
        st.stars = 97;
        st.course_stars[10] = 0b0000_0110;
        let s1 = tg("stars:98@6.2+WDW:1");
        assert!(star_target_gated_off(11, 3, &st, s1));
        assert!(star_target_gated_off(11, 1, &st, s1));
        assert!(!star_target_gated_off(11, 0, &st, s1));
        assert!(mission_star_gated_off("Mission::ReachBox", "Mission 11-1 (TOP O' THE TOWN)", &st, s1));
    }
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
            "Tech::ArmDeathWarp",
            "Tech::HeldCarryStar",
            "Tech::GrowHeldBobomb",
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
        let cands_base = eligible_with_bindings(&st, &mut rng, None, None, Some(&tree_base), None, true, false, false, vec![]);
        assert!(
            cands_base.iter().any(|(o, _)| o.kind() == "Tech::BrakingHsg"),
            "baseline stage must include Tech::BrakingHsg on steep ice"
        );
        let cands_ex = eligible_with_bindings(&st, &mut rng, None, None, Some(&tree_ex), None, true, false, false, vec![]);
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
        let cands_zero = eligible_with_bindings(&st, &mut rng, None, None, Some(&tree_zero), None, true, false, false, vec![]);
        assert!(
            !cands_zero.iter().any(|(o, _)| o.kind() == "Tech::BrakingHsg"),
            "directive_weights Tech::CUpBrakingHsg: 0.0 must disable Tech::BrakingHsg"
        );
    }

    #[test]
    fn squish_cancel_is_opt_in_by_default_and_activates_when_enabled_in_atlas() {
        assert!(is_snap_excluded("Tech::SquishCancel"));

        let mut sq = St {
            level: 14,
            area: 1,
            pos: [761.0, -4496.0, -856.0],
            floor_y: -4510.0,
            ceil_y: -4424.2,
            floor_normal: [0.60, 0.53, -0.60],
            ceil_normal: [0.64, -0.46, -0.62],
            floor_obj: Some(10),
            ceil_obj: Some(11),
            action: obrrt_core::ACT_SQUISHED,
            squish_timer: 0xFF,
            health: 0x880,
            lives: 4,
            dialog: -1,
            menu_mode: -1,
            ..Default::default()
        };
        sq.objects = Some(Arc::new(Vec::new()));

        let mut rng = SmallRng::seed_from_u64(7);

        // Existing atlas without Tech::SquishCancel in directive_weights -> default weight 0.0 (disabled).
        let default_spec = json!({
            "kind": "Root",
            "children": [{ "kind": "Stage", "params": { "level": 14, "area": 1 } }]
        });
        let tree_default = Tree::load(&default_spec.to_string()).unwrap();
        let cands_default =
            eligible_with_bindings(&sq, &mut rng, None, None, Some(&tree_default), None, true, false, false, vec![]);
        assert!(
            !cands_default.iter().any(|(o, _)| o.kind() == "Tech::SquishCancel"),
            "Tech::SquishCancel must default to weight 0.0 in atlases that do not enable it"
        );

        // Atlas explicitly enabling Tech::SquishCancel + SquishState lens validates & activates cleanly.
        let enabled_spec = json!({
            "kind": "Root",
            "children": [{
                "kind": "Stage",
                "params": {
                    "level": 14,
                    "area": 1,
                    "directive_weights": { "Tech::SquishCancel": 16.0 }
                },
                "children": [
                    { "kind": "SquishState", "name": "Squish", "params": { "level": 14, "area": 1 } }
                ]
            }]
        });
        let report = crate::validate::validate_atlas_str("squish_test", &enabled_spec.to_string());
        assert!(report.ok, "atlas with SquishState + Tech::SquishCancel must validate: {:?}", report.findings);

        let tree_enabled = Tree::load(&enabled_spec.to_string()).unwrap();
        let cands_enabled =
            eligible_with_bindings(&sq, &mut rng, None, None, Some(&tree_enabled), None, true, false, false, vec![]);
        assert!(
            cands_enabled.iter().any(|(o, w)| o.kind() == "Tech::SquishCancel" && *w > 0.0),
            "Tech::SquishCancel must activate with positive weight when enabled in atlas"
        );

        // Exercise the real registry path, including eligibility, explicit
        // zero weights, Thompson cooling and the final cost correction.
        let kind = "Tech::SquishCancel";
        let misses = KindStats { tried: 40, frames: 8000, ..Default::default() };
        let stats = BTreeMap::from([(kind, misses)]);
        let weight = |spec: &Value| {
            let t = Tree::load(&spec.to_string()).unwrap();
            let mut rng = SmallRng::seed_from_u64(7);
            eligible_with_bindings(&sq, &mut rng, None, Some(&stats), Some(&t), None,
                true, false, false, vec![]).into_iter()
                .filter(|(obj, _)| obj.kind() == kind).map(|(_, w)| w).sum::<f64>()
        };
        let ordinary = weight(&enabled_spec);
        let mut rare = enabled_spec.clone();
        rare["children"][0]["params"]["rare_directives"] = json!([kind]);
        let protected = weight(&rare);
        assert!(ordinary > 0. && protected > 100. * ordinary, "{ordinary} vs {protected}");
        rare["children"][0]["params"]["directive_weights"][kind] = json!(0.);
        assert_eq!(weight(&rare), 0.);
    }

    #[test]
    fn bitfs_seesaw_requires_positive_weight_and_contact() {
        use crate::testutil::{obj, st, with_objects};
        use obrrt_objectives::extra::tech::bitfs_seesaw::KIND;
        let o = obj("bhvSeesawPlatform", 73, [4454., -2226., 266.]);
        let mut s = with_objects(st([4007., -2064., 347.], 0., 19, 1, 0), vec![o]);
        s.floor_y = s.pos[1];
        let mut rng = SmallRng::seed_from_u64(7);
        assert!(is_snap_excluded(KIND));
        for (slot, weight, expected) in [(None, Some(24), false), (Some(73), None, false),
                                        (Some(73), Some(0), false), (Some(73), Some(24), true)] {
            s.floor_obj = slot;
            let mut spec = json!({"kind":"Root","children":[{"kind":"Stage","params":{"level":19,"area":1}}]});
            if let Some(w) = weight {
                spec["children"][0]["params"]["directive_weights"] = json!({(KIND):w});
            }
            let tree = Tree::load(&spec.to_string()).unwrap();
            let cands = eligible_with_bindings(&s, &mut rng, None, None, Some(&tree), None, true, false, false, vec![]);
            assert_eq!(cands.iter().any(|(o,w)| o.kind() == KIND && *w > 0.), expected);
        }
    }

    #[test]
    fn bitfs_pyramid_requires_positive_weight() {
        use crate::testutil::{obj, st, with_objects};
        use obrrt_objectives::extra::tech::bitfs_pyramid::KIND;
        let mut o = obj("bhvBitfsTiltingInvertedPyramid", 84, [-1945., -3225., -715.]);
        o.pyramid_mario_on_platform = 1;
        let mut s = with_objects(st([-1945., -2918., -715.], 8., 19, 1, 0), vec![o]);
        s.floor_obj = Some(84);
        let mut rng = SmallRng::seed_from_u64(7);
        assert!(is_snap_excluded(KIND));
        for weight in [None, Some(0), Some(16)] {
            let mut spec = json!({"kind":"Root","children":[{"kind":"Stage","params":{"level":19,"area":1}}]});
            if let Some(w) = weight {
                spec["children"][0]["params"]["directive_weights"] = json!({(KIND):w});
            }
            let tree = Tree::load(&spec.to_string()).unwrap();
            let cands = eligible_with_bindings(&s, &mut rng, None, None, Some(&tree), None, true, false, false, vec![]);
            assert_eq!(cands.iter().any(|(o,w)| o.kind() == KIND && *w > 0.), weight == Some(16));
        }
    }

    #[test]
    fn boo_overlap_is_opt_in_by_default_and_activates_when_enabled_in_atlas() {
        assert!(is_snap_excluded("Tech::BooOverlap"));

        let b_addr = obrrt_core::bhv_addr("bhvGhostHuntBoo").unwrap();
        let mk_boo = |slot: u16, pos: [f32; 3]| obrrt_core::Obj {
            id: obrrt_core::ObjId { bhv: b_addr, home: [pos[0] as i32, pos[1] as i32, pos[2] as i32] },
            slot,
            bhv: b_addr,
            pos,
            home: pos,
            interact_type: 0,
            interact_status: 0,
            action: 1,
            health: 1,
            value: 0,
            loot_coins: 0,
            beh_params: 0,
            held_state: 0,
            intangible_timer: 0, timer: 0,
            yaw: 0,
            pitch_roll: [0; 2],
            pyramid_normal: [0., 1., 0.], pyramid_mario_on_platform: 0, forward_vel: 0.,
            raw_1ac: [0; 4],
        };
        let mut st = St {
            level: 4, // BBH
            area: 1,
            act: 1,
            course: 5,
            pos: [-1450.0, 0.0, 220.0],
            floor_y: 0.0,
            action: 0x0400_0440,
            health: 0x880,
            lives: 4,
            dialog: -1,
            menu_mode: -1,
            ..Default::default()
        };
        st.objects = Some(Arc::new(vec![
            mk_boo(10, [-1400.0, 80.0, 200.0]),
            mk_boo(11, [-1520.0, 80.0, 260.0]),
        ]));

        let mut rng = SmallRng::seed_from_u64(13);
        let default_spec = json!({
            "kind": "Root",
            "children": [{ "kind": "Stage", "params": { "level": 4, "area": 1 } }]
        });
        let tree_default = Tree::load(&default_spec.to_string()).unwrap();
        let cands_default =
            eligible_with_bindings(&st, &mut rng, None, None, Some(&tree_default), None, true, false, false, vec![]);
        assert!(
            !cands_default.iter().any(|(o, _)| o.kind() == "Tech::BooOverlap"),
            "Tech::BooOverlap must default to weight 0.0 in atlases that do not enable it"
        );

        let enabled_spec = json!({
            "kind": "Root",
            "children": [{
                "kind": "Stage",
                "params": {
                    "level": 4,
                    "area": 1,
                    "directive_weights": { "Tech::BooOverlap": 14.0 }
                },
                "children": [
                    { "kind": "BooDialogMerge", "name": "BBHMerge", "params": { "level": 4, "area": 1 } }
                ]
            }]
        });
        let report = crate::validate::validate_atlas_str("boo_overlap_test", &enabled_spec.to_string());
        assert!(report.ok, "atlas with BooDialogMerge + Tech::BooOverlap must validate: {:?}", report.findings);

        let tree_enabled = Tree::load(&enabled_spec.to_string()).unwrap();
        let cands_enabled =
            eligible_with_bindings(&st, &mut rng, None, None, Some(&tree_enabled), None, true, false, false, vec![]);
        assert!(
            cands_enabled.iter().any(|(o, w)| o.kind() == "Tech::BooOverlap" && *w > 0.0),
            "Tech::BooOverlap must activate with positive weight when enabled in atlas"
        );
    }

    /// v97 regression (live v96 `run_sl100c_sweep_8m`, JP seed `seed_f104764`): on a
    /// riding-shell SL meadow cell (`ACT_RIDING_SHELL_GROUND` `0x2081_0446`, 27c, 113 live
    /// `bhvMovingYellowCoin` `interact=0x10` coins) `Coins::ShellMeadowSweep` and `Shell::Drive`
    /// are generated and eligible, and per-object `Coin::Collect` no longer drowns them
    /// (v96: 68% / 6.7% / 0.08% of the pick mass -> 0 tries).
    #[test]
    fn shell_meadow_sweep_not_drowned_by_per_coin_collect_on_riding_cells() {
        use obrrt_core::layout::{ACT_FLAG_RIDING_SHELL, INTERACT_COIN, INTERACT_KOOPA_SHELL};
        // The riding flag is bit 16 in all three riding actions.
        for act in [0x2081_0446u32, 0x0281_089A, 0x0081_089B] {
            assert_ne!(act & ACT_FLAG_RIDING_SHELL, 0, "{act:#x}");
        }
        assert_eq!(ACT_FLAG_RIDING_SHELL, 0x0001_0000);

        let mario = [-2412.0, 1142.0, -3695.0];
        let mk = |bhv: &str, slot: u16, pos: [f32; 3], it: u32, action: i32| {
            let mut o = crate::testutil::obj(bhv, slot, pos);
            o.interact_type = it;
            o.action = action;
            o
        };
        let mut objs = vec![mk("bhvKoopaShell", 96, mario, INTERACT_KOOPA_SHELL, 1)];
        // Dense meadow cloud (100 coins in a 10x10, 60u grid) ~900u east of Mario ...
        let dense_c = [-1500.0f32, 1142.0, -3695.0];
        for i in 0..100u16 {
            let (gx, gz) = ((i % 10) as f32 - 4.5, (i / 10) as f32 - 4.5);
            objs.push(mk("bhvMovingYellowCoin", 100 + i, [dense_c[0] + gx * 60.0, 1142.0, dense_c[2] + gz * 60.0], INTERACT_COIN, 0));
        }
        // ... and 13 stray coins spread around Mario.
        for i in 0..13u16 {
            let a = i as f32 * 0.48;
            objs.push(mk("bhvMovingYellowCoin", 20 + i, [mario[0] - 700.0 * a.cos(), 1142.0, mario[2] + 700.0 * a.sin()], INTERACT_COIN, 0));
        }
        let mut st = St {
            level: 10, // SL
            area: 1,
            act: 1,
            course: 10,
            coins: 27,
            pos: mario,
            floor_y: 1142.0,
            floor_normal: [0.0, 1.0, 0.0],
            action: 0x2081_0446, // ACT_RIDING_SHELL_GROUND
            forward_vel: 40.0,
            health: 0x880,
            lives: 4,
            dialog: -1,
            menu_mode: -1,
            ..Default::default()
        };
        st.objects = Some(Arc::new(objs));

        let spec = json!({
            "kind": "Root",
            "children": [{
                "kind": "Stage",
                "params": {
                    "level": 10,
                    "area": 1,
                    "directive_weights": {
                        "Coin::Collect": 28.0,
                        "Moneybag::DupeOscillate": 32.0,
                        "Coins::Milestone": 20.0,
                        "Coins::ShellMeadowSweep": 14.0
                    }
                }
            }]
        });
        let tree = Tree::load(&spec.to_string()).unwrap();
        let mut rng = SmallRng::seed_from_u64(97);
        let cands = eligible_with_bindings(&st, &mut rng, None, None, Some(&tree), None, true, true, true, vec![]);
        let share = |k: &str| {
            let total: f64 = cands.iter().map(|c| c.1).sum();
            cands.iter().filter(|c| c.0.kind() == k).map(|c| c.1).sum::<f64>() / total
        };
        let sweep = cands.iter().find(|c| c.0.kind() == "Coins::ShellMeadowSweep").expect("ShellMeadowSweep eligible");
        assert!(sweep.1 > 0.0);
        assert!(cands.iter().any(|c| c.0.kind() == "Shell::Drive" && c.1 > 0.0), "Shell::Drive eligible");
        assert!(cands.iter().filter(|c| c.0.kind() == "Coin::Collect").count() > 100, "one Coin::Collect per coin");
        let mut obs = Observation::default();
        obs.candidates(&st, &tree, &cands);
        assert_eq!(obs.eligible.iter().filter(|&&k| k == "Coin::Collect").count(), 1);
        assert!(obs.eligible.contains(&"Shell::Drive"));
        assert!(distinct(&[]).is_empty());
        let (s_sweep, s_drive, s_coin) = (share("Coins::ShellMeadowSweep"), share("Shell::Drive"), share("Coin::Collect"));
        assert!(s_sweep + s_drive >= 0.25, "shell share {s_sweep} + {s_drive}");
        assert!(s_sweep > s_coin * 0.5, "sweep {s_sweep} vs Coin::Collect {s_coin}");
        // The sweep steers into the dense cloud, not at a stray coin.
        let tgt = sweep.0.steer_target(&st).unwrap();
        assert!(((tgt[0] - dense_c[0]).powi(2) + (tgt[2] - dense_c[2]).powi(2)).sqrt() < 350.0, "target {tgt:?}");

        // Off the shell: the sweep is not offered and there is no riding boost; the
        // per-object cap alone keeps 113 unit-weight `Coin::Collect`s at 4 instances' mass.
        let mut walking = st.clone();
        walking.action = 0x0400_0440;
        let cands_w = eligible_with_bindings(&walking, &mut rng, None, None, Some(&tree), None, true, true, true, vec![]);
        assert!(!cands_w.iter().any(|c| c.0.kind() == "Coins::ShellMeadowSweep"));
        let unit: Vec<(Arc<dyn Objective>, f64, Option<f64>)> = cands_w.into_iter().map(|(o, _)| (o, 1.0, None)).collect();
        let n_coin = unit.iter().filter(|c| c.0.kind() == "Coin::Collect").count();
        assert!(n_coin > 100);
        let capped = rebalance_instance_mass(&walking, unit.clone());
        let coin_w: f64 = capped.iter().filter(|c| c.0.kind() == "Coin::Collect").map(|c| c.1).sum();
        assert!((coin_w - PER_OBJECT_KIND_MASS_CAP).abs() < 1e-9, "{coin_w}");
        let other = |v: &[(Arc<dyn Objective>, f64, Option<f64>)]| -> f64 {
            v.iter().filter(|c| c.0.kind() != "Coin::Collect").map(|c| c.1).sum()
        };
        assert_eq!(other(&capped), other(&unit), "other kinds untouched off the shell");
    }

    #[test]
    fn exclude_directives_supports_prefix_wildcards() {
        assert!(matches_directive_entry("MrI::*", "MrI::Circle"));
        assert!(matches_directive_entry("RrCarpet::*", "RrCarpet::Ride"));
        assert!(matches_directive_entry("Tech::*", "Tech::BrakingHsg"));
        assert!(!matches_directive_entry("MrI::*", "Star::Collect"));
        assert!(!matches_directive_entry("RrCarpet::*", "RrSwing::Cross"));

        // Prefix wildcard `Tech::*` in `exclude_directives` suppresses `Tech::BrakingHsg`!
        let wildcard_spec = json!({
            "kind": "Root",
            "params": { "exclude_directives": ["Tech::*", "MrI::*", "RrCarpet::*"] },
            "children": [{ "kind": "Stage", "params": { "level": 24 } }]
        });
        let report = crate::validate::validate_atlas_str("wildcard_ex", &wildcard_spec.to_string());
        assert!(report.ok && report.warnings == 0, "wildcard exclude_directives must validate cleanly: {:?}", report.findings);

        let tree_ex = Tree::load(&wildcard_spec.to_string()).unwrap();
        let mut st = St {
            level: 24,
            area: 1,
            pos: [0.0, 500.0, 0.0],
            floor_y: 500.0,
            floor_type: 0x13,
            floor_normal: [0.0, 0.90, (1.0f32 - 0.81).sqrt()],
            action: 0x0400_0445,
            forward_vel: 40.0,
            health: 0x880,
            lives: 4,
            dialog: -1,
            menu_mode: -1,
            ..Default::default()
        };
        st.objects = Some(Arc::new(Vec::new()));
        let mut rng = SmallRng::seed_from_u64(42);
        let cands = eligible_with_bindings(&st, &mut rng, None, None, Some(&tree_ex), None, true, false, false, vec![]);
        assert!(
            !cands.iter().any(|(o, _)| o.kind().starts_with("Tech::")),
            "exclude_directives: [Tech::*] must exclude every Tech::* directive"
        );
    }

    fn allocate_frames(
        scored: &mut [(Arc<dyn Objective>, f64)],
        stats: Option<&crate::directive_bandit::KindMap>,
        rare: &[String],
    ) {
        if let Some(stats) = stats {
            allocate_by_cost(scored, stats);
        }
        reserve_rare(scored, rare);
    }

    struct Arm(&'static str);
    impl Objective for Arm {
        fn kind(&self) -> &'static str { self.0 }
        fn key(&self) -> String { self.0.into() }
        fn obj_weight(&self, _: &St) -> f64 { 1.0 }
        fn base_criteria(&self, _: &St) -> bool { true }
        fn eta(&self, _: &St, _: &St, _: &mut obrrt_core::Mem) -> obrrt_core::Eta {
            obrrt_core::Eta::Frames(1.0)
        }
    }

    fn share_of(scored: &[(Arc<dyn Objective>, f64)], kind: &str) -> f64 {
        let total: f64 = scored.iter().map(|c| c.1).sum();
        scored.iter().filter(|c| c.0.kind() == kind).map(|c| c.1).sum::<f64>() / total
    }

    #[test]
    fn explicit_and_shell_floors_survive_the_cost_correction() {
        // A slow, low-yield kind next to a cheap productive one: cost alone gives it <1%.
        let stats = BTreeMap::from([
            ("Tech::Slow", KindStats { met: 100, improved: 1, ..measured(2000, 0) }),
            ("Shell::Drive", KindStats { met: 100, improved: 1, ..measured(2000, 0) }),
            ("walk", measured(25, 2)),
        ]);
        let arms = |kind: &'static str, floor| -> Vec<(Arc<dyn Objective>, f64, Option<f64>)> {
            vec![(Arc::new(Arm(kind)), 1.0, floor), (Arc::new(Arm("walk")), 10.0, None)]
        };
        let on_foot = St::default();
        let open = allocate_pick_mass(&on_foot, arms("Tech::Slow", None), Some(&stats), &[]);
        assert!(share_of(&open, "Tech::Slow") < 0.01, "{}", share_of(&open, "Tech::Slow"));
        let kept = allocate_pick_mass(&on_foot, arms("Tech::Slow", Some(40.0)), Some(&stats), &[]);
        assert!((share_of(&kept, "Tech::Slow") - EXPLICIT_FLOOR_PER_KIND_CAP).abs() < 1e-9, "{}", share_of(&kept, "Tech::Slow"));

        let riding = St { action: obrrt_core::layout::ACT_FLAG_RIDING_SHELL, ..Default::default() };
        let off = allocate_pick_mass(&on_foot, arms("Shell::Drive", None), Some(&stats), &[]);
        assert!(share_of(&off, "Shell::Drive") < 0.01);
        let on = allocate_pick_mass(&riding, arms("Shell::Drive", None), Some(&stats), &[]);
        assert!((share_of(&on, "Shell::Drive") - SHELL_RIDE_MIN_SHARE).abs() < 1e-9, "{}", share_of(&on, "Shell::Drive"));
    }

    #[test]
    fn kind_stats_recover_from_early_misses_after_a_phase_change() {
        let miss = crate::archive::Merged::default();
        let hit = crate::archive::Merged { changed: 1, improved: 1, ..Default::default() };
        let mut s = KindStats::default();
        for _ in 0..31 {
            s.record(false, &miss, 100);
        }
        assert_eq!(s.recent().tried, 31.0, "no discount on little evidence");
        for _ in 31..300 {
            s.record(false, &miss, 100);
        }
        assert!(s.is_dead_throttled() && s.loses_explicit_floor());
        let before = s.rate();
        // The stage unlocks and the kind now works.
        for _ in 0..4 {
            s.record(true, &hit, 100);
        }
        assert_eq!((s.tried, s.met, s.improved, s.frames), (304, 4, 4, 30_400), "totals stay exact");
        assert!(s.recent().tried < 70.0, "{:?}", s.recent());
        assert!(!s.is_dead_throttled() && !s.loses_explicit_floor(), "four completions revive it");
        for _ in 0..40 {
            s.record(true, &hit, 100);
        }
        assert!(s.rate() > 0.5 && s.rate() > 20.0 * before, "{} from {before}", s.rate());
        // Undiscounted totals would still bury it.
        let raw = KindStats { faded: Evidence::default(), ..s };
        assert!(raw.rate() < 0.2, "{}", raw.rate());
        assert!((s.recent().frames / s.recent().tried - 100.0).abs() < 1e-6, "mean cost is unaffected");
    }

    fn measured(cost: u64, cells: u64) -> KindStats {
        KindStats { tried: 256, succ: 256, added: 256 * cells, frames: 256 * cost, ..Default::default() }
    }

    #[test]
    fn rare_floor_is_stage_local_and_survives_forty_misses_and_costs() {
        let tree = Tree::load(r#"{"kind":"Root","params":{},"children":[
            {"kind":"Stage","params":{"level":19,"rare_directives":["Tech::SquishCancel"]}},
            {"kind":"Stage","params":{"level":6}}]}"#).unwrap();
        let mut st = St { level: 6, area: 1, ..Default::default() };
        let kind = "Tech::SquishCancel";
        let misses = KindStats { tried: 40, frames: 40 * 200, ..Default::default() };
        let stats = BTreeMap::from([(kind, misses), ("walk", measured(30, 1))]);
        let arms = || -> Vec<(Arc<dyn Objective>, f64)> {
            vec![(Arc::new(Arm(kind)), 1.), (Arc::new(Arm(kind)), 2.), (Arc::new(Arm("walk")), 100.)]
        };
        let mut original = arms();
        allocate_by_cost(&mut original, &stats);
        let mut default = arms();
        assert!(tree.rare_directives(&st).is_empty());
        allocate_frames(&mut default, Some(&stats), tree.rare_directives(&st));
        assert!(default.iter().zip(&original).all(|(a, b)| a.1 == b.1));
        assert!(default[0].1 < default[2].1 * 0.001);
        st.level = 19;
        let mut protected = arms();
        allocate_frames(&mut protected, Some(&stats), tree.rare_directives(&st));
        let share = (protected[0].1 + protected[1].1) / protected.iter().map(|p| p.1).sum::<f64>();
        assert!((share - 0.05).abs() < 1e-10);
        assert_eq!(protected[1].1, 2.0 * protected[0].1);
    }

    #[test]
    fn frame_budget_caps_micro_churn_at_three_times_median() {
        let stats = BTreeMap::from([
            ("Mario::Settle", KindStats { tried: 1000, improved: 3145, frames: 185_000, ..Default::default() }),
            ("Coins::Reach100", KindStats { tried: 1000, improved: 1000, frames: 4_000_000, ..Default::default() }),
            ("RedCoin::Chain2", KindStats { tried: 1000, improved: 500, frames: 2_000_000, ..Default::default() }),
        ]);
        let mut scored: Vec<(Arc<dyn Objective>, f64)> = stats.keys()
            .map(|k| (Arc::new(Arm(k)) as Arc<dyn Objective>, 1.0)).collect();
        allocate_frames(&mut scored, Some(&stats), &[]);
        let budget = |(obj, w): &(Arc<dyn Objective>, f64)| w * stats[obj.kind()].frames as f64;
        let total: f64 = scored.iter().map(budget).sum();
        for entry in &scored {
            let share = budget(entry) / total;
            let expected = if entry.0.kind() == "Mario::Settle" { 0.60 } else { 0.20 };
            assert!((share - expected).abs() < 0.002, "{} {share}", entry.0.kind());
        }
    }

    #[test]
    fn frame_budget_overcomes_large_prior_and_preserves_productive_long_arms() {
        for (cost, cells, prior) in [(500, 5, 100.0), (200, 40, 0.01)] {
            let stats = BTreeMap::from([("long", measured(cost, cells)), ("fast", measured(25, 2))]);
            let mut scored = apply_explicit_high_weight_floors(vec![
                (Arc::new(Arm("long")), prior, Some(40.0)),
                (Arc::new(Arm("fast")), 1.0, Some(10.0)),
            ]);
            allocate_frames(&mut scored, Some(&stats), &[]);
            let mut rng = SmallRng::seed_from_u64(146);
            let long = (0..100_000).filter(|_| pick(scored.iter().map(|c| c.1), &mut rng) == 0).count() as u64;
            let share = (long * cost) as f64 / (long * cost + (100_000 - long) * 25) as f64;
            if cost == 500 {
                assert!(long < 1000 && (0.08..0.15).contains(&share), "{long} picks, {share}");
            } else {
                assert!((0.67..0.75).contains(&share), "{long} picks, {share}");
            }
        }
    }

    #[test]
    fn sampled_star_budget_uses_stage_cost_even_with_frontier_boost() {
        let mut star = crate::testutil::obj("bhvStar", 1, [200., 200., 0.]);
        star.interact_type = obrrt_core::layout::INTERACT_STAR_OR_KEY;
        let st = St {
            level: 14, area: 1, course: 14, action: 0x0400_0440, health: 0x880,
            lives: 4, dialog: -1, menu_mode: -1, objects: Some(Arc::new(vec![mk_star(1, [0.0; 3], 6)])),
            ..Default::default()
        };
        let local = BTreeMap::from([("Star::Collect", measured(500, 5)), ("fast", measured(25, 2))]);
        let global = BTreeMap::from([("Star::Collect", measured(25, 2)), ("fast", measured(500, 5))]);
        let mut rng = SmallRng::seed_from_u64(146);
        for _ in 0..32 {
            let candidates = eligible_with_bindings_opts(
                &st, &mut rng, Some(&global), Some(&local), None, None, true, false, false,
                vec![Arc::new(Arm("fast"))], false, true, None,
            );
            let weight = |kind| candidates.iter().find(|(o, _)| o.kind() == kind).unwrap().1;
            assert!(weight("Star::Collect") * 500. < weight("fast") * 25. / 5.);
        }
    }

    #[test]
    fn empty_archive_yield_keeps_prior_frame_shares_until_an_improvement() {
        let mut stats = BTreeMap::from([
            ("a", KindStats { met: 256, succ: 0, ..measured(500, 0) }),
            ("b", KindStats { succ: 0, ..measured(25, 0) }),
        ]);
        let share = |stats: &crate::directive_bandit::KindMap| {
            let mut scored: Vec<(Arc<dyn Objective>, f64)> = vec![
                (Arc::new(Arm("a")), 3.), (Arc::new(Arm("b")), 1.),
            ];
            allocate_frames(&mut scored, Some(stats), &[]);
            let a = scored[0].1 * 500.;
            a / (a + scored[1].1 * 25.)
        };
        assert!((share(&stats) - 0.75).abs() < 1e-12);
        stats.get_mut("b").unwrap().improved = 256;
        assert!((share(&stats) - 3. / 260.).abs() < 1e-12);
    }

    #[test]
    fn frame_budget_uses_local_totals_once_and_keeps_cold_kinds() {
        let mut scored: Vec<(Arc<dyn Objective>, f64)> = vec![
            (Arc::new(Arm("a")), 1.), (Arc::new(Arm("a")), 3.),
            (Arc::new(Arm("b")), 4.), (Arc::new(Arm("cold")), 2.),
        ];
        let mut stats = BTreeMap::from([
            ("a", measured(500, 5)), ("b", measured(25, 2)),
            ("cold", KindStats { prior: [16., 16., 16.], ..Default::default() }),
        ]);
        stats.get_mut("a").unwrap().prior = [16., 16., 16.];
        allocate_frames(&mut scored, Some(&stats), &[]);
        assert_eq!(scored[3].1, 2.);
        assert!((scored[1].1 / scored[0].1 - 3.).abs() < 1e-12);
        let a = (scored[0].1 + scored[1].1) * 500.;
        let b = scored[2].1 * 25.;
        assert!((a / (a + b) - (4. * 0.5 + 256. / 9.) / 260.).abs() < 1e-12);
    }

    #[test]
    fn frontier_yield_keeps_zero_met_directives_active() {
        for tried in 8..=101 {
            for (added, improved) in [(tried, 3 * tried), (0, tried)] {
                let s = KindStats { tried, added, improved, ..Default::default() };
                assert!(!s.is_dead_throttled() && !s.loses_explicit_floor());
                assert_eq!(kind_bandit_mult(Some(&s), s.rate(), 10.0, true, false), (10.0, 0.55));
            }
        }
    }

    #[test]
    fn sustained_improvements_protect_zero_met_kinds() {
        for (tried, added, improved, active) in [
            (308, 102, 150, true), // Tech::LongJumpChain
            (929, 293, 421, true), // Tech::ArmDeathWarp
            (256, 98, 128, true),  // Tech::SlideKick
            (40, 0, 10, true),
            (41, 0, 10, false),
            (36, 0, 9, false),
            (60, 5, 2, false),
        ] {
            let s = KindStats { tried, added, improved, ..Default::default() };
            assert_eq!(s.is_dead_throttled(), !active);
            assert_eq!(s.loses_explicit_floor(), !active);
            let expected = if active { (10.0, 0.55) } else { (1.0, s.rate() * 0.02) };
            assert_eq!(kind_bandit_mult(Some(&s), s.rate(), 10.0, true, false), expected);
        }
    }

    #[test]
    fn low_yield_zero_met_keeps_original_cooling_thresholds() {
        for tried in 1..=101 {
            for added in [0, tried - 1] {
                let s = KindStats { tried, added, ..Default::default() };
                assert_eq!(s.is_dead_throttled(), tried >= 20);
                assert_eq!(s.loses_explicit_floor(), tried >= 25);
                let expected = match tried {
                    1..=7 => (10.0, 0.55),
                    8..=19 => (10.0, s.rate()),
                    _ => (1.0, s.rate() * 0.02),
                };
                assert_eq!(kind_bandit_mult(Some(&s), s.rate(), 10.0, true, false), expected);
            }
        }
    }

    #[test]
    fn dead_directive_cooling_throttles_without_starving_fresh_or_healthy() {
        // Fresh / untried directive: never starved!
        let (fm_fresh, m_fresh) = kind_bandit_mult(None, 1.0, 10.0, true, false);
        assert_eq!(fm_fresh, 10.0);
        assert!(m_fresh >= 0.55);

        // Warming directive (<20 tries, met=0): loses 0.55 floor after 8 tries, not yet hard-throttled.
        let warm = KindStats { tried: 12, met: 0, succ: 4, ..Default::default() };
        assert!(!warm.is_dead_throttled());
        let (fm_warm, m_warm) = kind_bandit_mult(Some(&warm), warm.rate(), 10.0, true, false);
        assert_eq!(fm_warm, 10.0);
        assert!(m_warm > 0.05 && m_warm < 0.55);

        // Dead directive (`tried >= 20 && met == 0`, even with high succ & high static fm=20.0):
        // aggressively throttled to <= 0.02!
        let dead = KindStats { tried: 59, met: 0, succ: 59, ..Default::default() };
        assert!(dead.is_dead_throttled());
        let (fm_dead, m_dead) = kind_bandit_mult(Some(&dead), dead.rate(), 20.0, true, false);
        assert!(fm_dead * m_dead <= 0.02, "dead directive effective weight too high: {}", fm_dead * m_dead);

        // Chronic <2% directive (`tried=60, met=1` -> 1.67% < 2%): aggressively throttled!
        let chronic = KindStats { tried: 60, met: 1, succ: 30, ..Default::default() };
        assert!(chronic.is_dead_throttled());
        let (fm_ch, m_ch) = kind_bandit_mult(Some(&chronic), chronic.rate(), 16.0, true, false);
        assert!(fm_ch * m_ch <= 0.02, "chronic <2% directive effective weight too high: {}", fm_ch * m_ch);

        // Healthy directive (`tried=30, met=5` -> 16.7%): keeps full atlas weight & frontier floor!
        let healthy = KindStats { tried: 30, met: 5, succ: 10, ..Default::default() };
        assert!(!healthy.is_dead_throttled());
        let (fm_ok, m_ok) = kind_bandit_mult(Some(&healthy), healthy.rate(), 12.0, true, false);
        assert_eq!(fm_ok, 12.0);
        assert!(m_ok >= 0.55);
    }

    #[test]
    fn mission_reach_star_gated_off_for_owned_bit_or_conflicting_trial_goal() {
        let mut st = St {
            level: 5, // CCM
            area: 1,
            course: 4,
            stars: 5,
            health: 0x880,
            lives: 4,
            dialog: -1,
            menu_mode: -1,
            ..Default::default()
        };
        st.course_stars[3] = 0x47; // S1, S2, S3, 100c (0x40) owned

        // Already-owned bit (index 6 = 0x40) is always gated off.
        assert!(mission_star_gated_off("Mission::ReachStar", "Mission 4-6 (100 COINS)", &st, None));
        assert!(mission_star_gated_off("Mission::ReachStar", "Mission 4-0 (SLIP SLIDIN)", &st, None));
        // Unowned S6 (index 5 = 0x20) is allowed without a conflicting trial goal...
        assert!(!mission_star_gated_off("Mission::ReachStar", "Mission 4-5 (WALL KICKS WILL WORK)", &st, None));
        // ...but MUST be gated off during a `stars:6+CCM:0x08` trial (only 1 star left, must be bit 0x08)!
        let mut req_stars = [0u8; 26];
        req_stars[3] = 0x08;
        let tg = crate::config::TrialGoal::Stars { n: 6, zone: None, req_stars, rng: crate::config::RngReqs::NONE };
        assert!(mission_star_gated_off("Mission::ReachStar", "Mission 4-5 (WALL KICKS WILL WORK)", &st, Some(tg)));
        assert!(!mission_star_gated_off("Mission::ReachRedCoinStar", "Mission 4-3 (FROSTY SLIDE)", &st, Some(tg)));
    }

    /// v93: `Course_SL` grabbed `SL:S5` before `100c` (course exit, coins lost), and
    /// V011 `WF:S1` burned GA budget on `Wf::Cless` (WF:S6, 20 tried / 0 met).
    #[test]
    fn star_target_gating_enforces_100c_first_and_off_goal_stars() {
        let mut st = St { level: 10, area: 1, course: 10, stars: 90, ..Default::default() };
        // `stars:95+SL:7` (4 spare stars): S5 must still be gated while 100c is missing.
        let mut req = [0u8; 26];
        req[9] = 0x40;
        let tg = Some(crate::config::TrialGoal::Stars { n: 95, zone: None, req_stars: req, rng: crate::config::RngReqs::NONE });
        assert!(star_target_gated_off(10, 4, &st, tg), "SL:S5 before 100c must be gated");
        assert!(!star_target_gated_off(10, 6, &st, tg), "the 100c star itself stays open");
        // 2-star visit `+SL:5+SL:7`: S5 only after 100c.
        let mut req2 = [0u8; 26];
        req2[9] = 0x50;
        let tg2 = Some(crate::config::TrialGoal::Stars { n: 92, zone: None, req_stars: req2, rng: crate::config::RngReqs::NONE });
        assert!(star_target_gated_off(10, 4, &st, tg2));
        st.course_stars[9] = 0x40;
        st.stars = 91;
        assert!(!star_target_gated_off(10, 4, &st, tg2), "S5 allowed once 100c is owned");
        // Other courses untouched: no 100c bit required there.
        assert!(!star_target_gated_off(2, 5, &st, tg));
        // V011 `stars:N+WF:1` with no spare star: WF:S6 (`Wf::Cless`) gated, WF:S1 open.
        let wf = St { level: 24, area: 1, course: 2, stars: 3, ..Default::default() };
        let mut reqwf = [0u8; 26];
        reqwf[1] = 0x01;
        let tgwf = Some(crate::config::TrialGoal::Stars { n: 4, zone: None, req_stars: reqwf, rng: crate::config::RngReqs::NONE });
        assert!(star_target_gated_off(2, 5, &wf, tgwf));
        assert!(!star_target_gated_off(2, 0, &wf, tgwf));
    }

    fn mk_star(slot: u16, pos: [f32; 3], idx: u32) -> obrrt_core::Obj {
        let bhv = obrrt_core::bhv_addr("bhvStar").unwrap_or(1);
        obrrt_core::Obj {
            id: obrrt_core::ObjId { bhv, home: [pos[0] as i32, pos[1] as i32, pos[2] as i32] },
            slot,
            bhv,
            pos,
            home: pos,
            interact_type: obrrt_core::layout::INTERACT_STAR_OR_KEY,
            interact_status: 0,
            action: 0,
            health: 0,
            value: 0,
            loot_coins: 0,
            beh_params: idx << 24,
            held_state: 0,
            intangible_timer: 0, timer: 0,
            yaw: 0,
            pitch_roll: [0; 2],
            pyramid_normal: [0., 1., 0.], pyramid_mario_on_platform: 0, forward_vel: 0.,
            raw_1ac: [0; 4],
        }
    }

    #[test]
    fn an_explicit_zero_weight_disables_the_100_coin_star_too() {
        let st = St {
            level: obrrt_core::layout::LEVEL_BOB as u16,
            area: 1,
            course: 1,
            coins: 100,
            pos: [300.0, 0.0, 0.0],
            action: 0x0400_0440,
            health: 0x880,
            lives: 4,
            dialog: -1,
            menu_mode: -1,
            objects: Some(Arc::new(vec![mk_star(1, [0.0; 3], 6)])),
            ..Default::default()
        };
        let offered = |w: &str| {
            let tree = Tree::load(&format!(
                r#"{{"kind":"Root","params":{{"directive_weights":{{{w}}}}},"children":[{{"kind":"Stage","params":{{"level":9,"coins":true}}}}]}}"#
            )).unwrap();
            let mut rng = SmallRng::seed_from_u64(7);
            eligible_with_bindings(&st, &mut rng, None, None, Some(&tree), None, true, false, true, Vec::new())
                .iter()
                .any(|(o, _)| o.key().starts_with("Star100c "))
        };
        assert!(offered(""), "setup: the 100-coin star is a target by default");
        assert!(offered(r#""Star::Collect": 2.0"#));
        assert!(!offered(r#""Star::Collect": 0.0"#));
    }

    #[test]
    fn star_collect_gated_off_when_trial_goal_requires_different_course_star() {
        use obrrt_core::layout::LEVEL_DDD;

        // DDD A2 with closer uncollected DDD:S1 (bit 0x01) AND target DDD:S6 (bit 0x20).
        let ddd_s1 = mk_star(1, [2700.0, -300.0, -3900.0], 0);
        let ddd_s6 = mk_star(2, [2000.0, -3500.0, -3000.0], 5);
        let st = St {
            level: LEVEL_DDD as u16,
            area: 2,
            act: 6,
            course: 9,
            stars: 37,
            pos: [2800.0, -400.0, -4000.0],
            water_level: 0,
            action: 0x3000_24D0, // ACT_BREASTSTROKE
            health: 0x880,
            lives: 4,
            dialog: -1,
            menu_mode: -1,
            objects: Some(Arc::new(vec![ddd_s1.clone(), ddd_s6.clone()])),
            ..Default::default()
        };

        let mut req_stars = [0u8; 26];
        req_stars[8] = 0x20; // DDD (course 9 -> index 8), S6 (bit 0x20)
        let tg = crate::config::TrialGoal::Stars { n: 38, zone: None, req_stars, rng: crate::config::RngReqs::NONE };

        let mut rng = SmallRng::seed_from_u64(42);
        let cands = eligible_with_bindings(
            &st,
            &mut rng,
            None,
            None,
            None,
            Some(tg),
            false,
            false,
            false,
            Vec::new(),
        );

        let star_targets: Vec<(i16, u8)> = cands
            .iter()
            .filter(|(o, _)| o.kind() == "Star::Collect")
            .filter_map(|(o, _)| o.target_star())
            .collect();
        assert!(
            !star_targets.contains(&(9, 0)),
            "Star::Collect must skip closer wrong star DDD:S1 (0x01) during DDD:0x20 trial: {star_targets:?}"
        );
        assert!(
            star_targets.contains(&(9, 5)),
            "Star::Collect must keep required target star DDD:S6 (0x20): {star_targets:?}"
        );
    }

    #[test]
    fn trial_goal_focus_downweights_wrong_hub_entrances_and_unrelated_course_coins() {
        use obrrt_core::layout::{LEVEL_CASTLE, LEVEL_RR, LEVEL_TTM};
        use obrrt_objectives::extra::tech::star120::TtcClockEnterAt;

        // 1. Hub103 (`stars:104@15.1` = RR): TtcClock::EnterAt and non-RR paintings are crushed,
        //    while RR painting stays at full 1.0x!
        let hub_st = St {
            level: LEVEL_CASTLE as u16,
            area: 2,
            stars: 104,
            keys: 2,
            pos: [-200.0, 2900.0, 0.0],
            health: 0x880,
            lives: 4,
            dialog: -1,
            menu_mode: -1,
            objects: Some(Arc::new(Vec::new())),
            ..Default::default()
        };
        let tg_rr = crate::config::TrialGoal::Stars {
            n: 104,
            zone: Some((LEVEL_RR as u16, 1)),
            req_stars: [0; 26],
            rng: crate::config::RngReqs::NONE,
        };
        let ttc_clock = TtcClockEnterAt::new(0);
        assert!(
            trial_goal_focus_mult(&ttc_clock, &hub_st, Some(tg_rr)) <= 0.05,
            "TtcClock::EnterAt must be down-weighted when trial goal targets RR (L15)"
        );
        let ttc_tg = crate::config::TrialGoal::Stars {
            n: 104,
            zone: Some((14, 1)),
            req_stars: [0; 26],
            rng: crate::config::RngReqs::NONE,
        };
        assert_eq!(
            trial_goal_focus_mult(&ttc_clock, &hub_st, Some(ttc_tg)),
            1.0,
            "TtcClock::EnterAt must keep 1.0x when trial goal targets TTC (L14)"
        );

        let mut rng = SmallRng::seed_from_u64(1);
        let hub_objs = obrrt_objectives::Registry.generate(&hub_st, &mut rng);
        let enter_rr = hub_objs
            .iter()
            .find(|o| o.kind() == "Painting::Enter" && o.target_level() == Some(LEVEL_RR as u16))
            .expect("RR Painting::Enter generated in Castle Upstairs");
        let enter_ttm = hub_objs
            .iter()
            .find(|o| o.kind() == "Painting::Enter" && o.target_level() == Some(LEVEL_TTM as u16))
            .expect("TTM Painting::Enter generated in Castle Upstairs");
        assert_eq!(trial_goal_focus_mult(enter_rr.as_ref(), &hub_st, Some(tg_rr)), 1.0);
        assert!(trial_goal_focus_mult(enter_ttm.as_ref(), &hub_st, Some(tg_rr)) <= 0.05);

        // 2. In-course TTM:S2 (`stars:76+TTM:0x02`): unrelated Coins::* and RedCoin::* drop to 0.15x,
        //    while Ukiki::FollowToCage (and 100c trials) stay at 1.0x!
        struct Stub(&'static str);
        impl Objective for Stub {
            fn kind(&self) -> &'static str { self.0 }
            fn key(&self) -> String { self.0.to_string() }
            fn obj_weight(&self, _: &St) -> f64 { 10.0 }
            fn base_criteria(&self, _: &St) -> bool { true }
            fn eta(&self, _: &St, _: &St, _: &mut obrrt_core::Mem) -> obrrt_core::Eta { obrrt_core::Eta::Frames(10.0) }
        }
        let ttm_st = St {
            level: LEVEL_TTM as u16,
            area: 1,
            course: 12,
            stars: 75,
            health: 0x880,
            lives: 4,
            dialog: -1,
            menu_mode: -1,
            ..Default::default()
        };
        let mut req_s2 = [0u8; 26];
        req_s2[11] = 0x02; // TTM S2 (Ukiki)
        let tg_s2 = crate::config::TrialGoal::Stars { n: 76, zone: None, req_stars: req_s2, rng: crate::config::RngReqs::NONE };
        assert_eq!(trial_goal_focus_mult(&Stub("Coins::ClusterTour"), &ttm_st, Some(tg_s2)), 0.15);
        assert_eq!(trial_goal_focus_mult(&Stub("Coins::Reach100"), &ttm_st, Some(tg_s2)), 0.15);
        assert_eq!(trial_goal_focus_mult(&Stub("TwoStar::CoinRun"), &ttm_st, Some(tg_s2)), 0.15);
        assert_eq!(trial_goal_focus_mult(&Stub("RedCoin::Next"), &ttm_st, Some(tg_s2)), 0.15);
        assert_eq!(trial_goal_focus_mult(&Stub("Ukiki::FollowToCage"), &ttm_st, Some(tg_s2)), 1.0);

        // When 100c (0x40) IS required, Coins::* and RedCoin::* keep 1.0x!
        let mut req_100c = [0u8; 26];
        req_100c[11] = 0x40;
        let tg_100c = crate::config::TrialGoal::Stars { n: 76, zone: None, req_stars: req_100c, rng: crate::config::RngReqs::NONE };
        assert_eq!(trial_goal_focus_mult(&Stub("Coins::ClusterTour"), &ttm_st, Some(tg_100c)), 1.0);
        assert_eq!(trial_goal_focus_mult(&Stub("RedCoin::Next"), &ttm_st, Some(tg_100c)), 1.0);
    }

    #[test]
    fn shell_rejump_gets_5x_weight_boost_when_incumbent_window_has_shell_frames() {
        use obrrt_core::layout::LEVEL_LLL;
        use obrrt_objectives::extra::tech::shell_rejump::ACT_RIDING_SHELL_GROUND;

        let st = St {
            level: LEVEL_LLL as u16,
            area: 1,
            course: 7,
            stars: 57,
            coins: 71,
            pos: [4641.6, 15.5, -3583.8],
            action: ACT_RIDING_SHELL_GROUND,
            forward_vel: 66.08,
            health: 0x880,
            lives: 4,
            dialog: -1,
            menu_mode: -1,
            objects: Some(Arc::new(Vec::new())),
            ..Default::default()
        };
        let mut rng = SmallRng::seed_from_u64(7);
        let cands_base = eligible_with_bindings_opts(&st, &mut rng, None, None, None, None, false, false, true, Vec::new(), false, false, None);
        let cands_boost = eligible_with_bindings_opts(&st, &mut rng, None, None, None, None, false, false, true, Vec::new(), true, false, None);
        let w_base = cands_base
            .iter()
            .find(|(o, _)| o.kind() == "Tech::ShellRejump")
            .map(|(_, w)| *w)
            .expect("Tech::ShellRejump eligible");
        let w_boost = cands_boost
            .iter()
            .find(|(o, _)| o.kind() == "Tech::ShellRejump")
            .map(|(_, w)| *w)
            .expect("Tech::ShellRejump eligible with boost");
        assert!(
            ((w_boost / w_base) - 5.0).abs() < 1e-6,
            "expected exact 5x shell-window boost: base={w_base}, boosted={w_boost}"
        );
    }

    #[test]
    fn req_stars_filters_wrong_star_in_mission_reach_star_and_swim_breaststroke() {
        use obrrt_core::layout::{INTERACT_STAR_OR_KEY, LEVEL_DDD};
        use obrrt_objectives::extra::tech::swim::ACT_BREASTSTROKE;

        // DDD Area 2 underwater: closer wrong star DDD:S1 (0x01) + farther required star DDD:S6 (0x20).
        let mk_star = |slot: u16, pos: [f32; 3], idx: u32| obrrt_core::Obj {
            id: obrrt_core::ObjId { bhv: 1, home: [pos[0] as i32, pos[1] as i32, pos[2] as i32] },
            slot,
            bhv: 1,
            pos,
            home: pos,
            interact_type: INTERACT_STAR_OR_KEY,
            interact_status: 0,
            action: 0,
            health: 0,
            value: 0,
            loot_coins: 0,
            beh_params: idx << 24,
            held_state: 0,
            intangible_timer: 0, timer: 0,
            yaw: 0,
            pitch_roll: [0; 2],
            pyramid_normal: [0., 1., 0.], pyramid_mario_on_platform: 0, forward_vel: 0.,
            raw_1ac: [0; 4],
        };
        let ddd_s1 = mk_star(1, [2000.0, -500.0, -3500.0], 0);
        let ddd_s6 = mk_star(2, [2000.0, -3500.0, -3000.0], 5);

        let st = St {
            level: LEVEL_DDD as u16,
            area: 2,
            course: 9,
            act: 6,
            stars: 37,
            pos: [2400.0, -400.0, -3800.0],
            water_level: 0,
            floor_y: -4500.0,
            action: ACT_BREASTSTROKE,
            health: 0x880,
            lives: 4,
            dialog: -1,
            menu_mode: -1,
            objects: Some(Arc::new(vec![ddd_s1, ddd_s6])),
            ..Default::default()
        };

        let mut req_stars = [0u8; 26];
        req_stars[8] = 0x20; // DDD S6 (bit 0x20)
        let tg = crate::config::TrialGoal::Stars { n: 38, zone: None, req_stars, rng: crate::config::RngReqs::NONE };

        let mut rng = SmallRng::seed_from_u64(42);
        let cands = eligible_with_bindings(
            &st,
            &mut rng,
            None,
            None,
            None,
            Some(tg),
            false,
            false,
            false,
            Vec::new(),
        );

        let swim_stars: Vec<Option<(i16, u8)>> = cands
            .iter()
            .filter(|(o, _)| o.kind() == "Swim::Breaststroke")
            .map(|(o, _)| o.target_star())
            .collect();
        assert!(
            !swim_stars.contains(&Some((9, 0))),
            "Swim::Breaststroke must gate off wrong star DDD:S1 (9,0) during DDD:0x20 trial: {swim_stars:?}"
        );
        assert!(
            swim_stars.contains(&Some((9, 5))),
            "Swim::Breaststroke must keep required star DDD:S6 (9,5): {swim_stars:?}"
        );
        assert!(
            swim_stars.contains(&None),
            "Swim::Breaststroke OpenWater must remain eligible: {swim_stars:?}"
        );

        let mission_stars: Vec<(i16, u8)> = cands
            .iter()
            .filter(|(o, _)| o.kind() == "Mission::ReachStar")
            .filter_map(|(o, _)| o.target_star())
            .collect();
        assert!(
            !mission_stars.contains(&(9, 0)),
            "Mission::ReachStar must gate off wrong star DDD:S1 (9,0): {mission_stars:?}"
        );
        assert!(
            mission_stars.contains(&(9, 5)),
            "Mission::ReachStar must keep required star DDD:S6 (9,5): {mission_stars:?}"
        );
    }

    #[test]
    fn high_inverse_goto_target_boosts_wallkick_climb_against_starvation() {
        struct HighGoTo;
        impl Objective for HighGoTo {
            fn kind(&self) -> &'static str {
                "Inverse::GoTo"
            }
            fn key(&self) -> String {
                "InverseGoTo (4, 1) BBH2F".into()
            }
            fn obj_weight(&self, _: &St) -> f64 {
                12.0
            }
            fn base_criteria(&self, _: &St) -> bool {
                true
            }
            fn eta(&self, _: &St, _: &St, _: &mut obrrt_core::Mem) -> obrrt_core::Eta {
                obrrt_core::Eta::Frames(30.0)
            }
            fn steer_target(&self, _: &St) -> Option<[f32; 3]> {
                Some([1200.0, 768.0, 1200.0]) // +768u (>250u) above Mario!
            }
        }

        let atlas = r#"{
            "kind": "Root",
            "children": [
                {
                    "kind": "Stage",
                    "name": "BBH_Climb",
                    "params": {
                        "level": 4,
                        "area": 1,
                        "directive_weights": { "WallKick::Climb": 32.0, "Inverse::GoTo": 1.0 }
                    }
                }
            ]
        }"#;
        let tree = crate::objective::Tree::load(atlas).unwrap();
        let st = St {
            level: 4,
            area: 1,
            course: 5,
            action: 0x0400_0440, // ACT_WALKING (supported, grounded)
            pos: [1186.0, 0.0, 1158.0],
            floor_y: 0.0,
            health: 0x880,
            lives: 4,
            dialog: -1,
            menu_mode: -1,
            ..Default::default()
        };
        // Simulate WallKick::Climb having 25 tries / 0 met (dead-throttled) vs Inverse::GoTo 100/80.
        let mut kinds = BTreeMap::new();
        kinds.insert("WallKick::Climb", KindStats { tried: 25, met: 0, succ: 2, ..Default::default() });
        kinds.insert("Inverse::GoTo", KindStats { tried: 100, met: 80, succ: 90, ..Default::default() });

        let mut rng = SmallRng::seed_from_u64(42);
        let cands = eligible_with_bindings(
            &st,
            &mut rng,
            Some(&kinds),
            None,
            Some(&tree),
            None,
            true,
            false,
            false,
            vec![Arc::new(HighGoTo)],
        );
        let wk_w: f64 = cands.iter().filter(|(o, _)| o.kind() == "WallKick::Climb").map(|(_, w)| *w).sum();
        let goto_w: f64 = cands.iter().filter(|(o, _)| o.kind() == "Inverse::GoTo").map(|(_, w)| *w).sum();
        assert!(wk_w > 0.0 && goto_w > 0.0, "both WallKick::Climb ({wk_w}) and Inverse::GoTo ({goto_w}) must be eligible");
        assert!(
            wk_w >= goto_w * 0.25,
            "explicitly upweighted WallKick::Climb ({wk_w:.3}) must not be starved below 25% of high Inverse::GoTo ({goto_w:.3})"
        );
    }

    #[test]
    fn hub_target_zone_filters_wmotr_entrances_doors_and_climb3f_while_keeping_unrestricted_mode() {
        use obrrt_core::layout::{
            INTERACT_DOOR, INTERACT_WARP, LEVEL_BITS, LEVEL_CASTLE, LEVEL_RR, LEVEL_TTC,
            LEVEL_WMOTR, SAVE_FLAG_HAVE_KEY_2,
        };
        use obrrt_core::{Obj, ObjId, bhv_addr};

        let mk_obj = |slot: u16, name: &'static str, interact_type: u32, pos: [f32; 3], beh_params: u32| {
            let bhv = bhv_addr(name).unwrap_or_else(|| panic!("unknown bhv {name}"));
            Obj {
                slot,
                id: ObjId { bhv, home: [pos[0] as i32, pos[1] as i32, pos[2] as i32] },
                bhv,
                interact_type,
                pos,
                home: pos,
                beh_params,
                interact_status: 0,
                action: 0,
                health: 0,
                value: 0,
                loot_coins: 0,
                held_state: 0,
                intangible_timer: 0, timer: 0,
                yaw: 0,
                pitch_roll: [0; 2],
                pyramid_normal: [0., 1., 0.], pyramid_mario_on_platform: 0, forward_vel: 0.,
                raw_1ac: [0; 4],
            }
        };
        let hub_objects = Arc::new(vec![
            mk_obj(1, "bhvWarp", INTERACT_WARP, [3002.0, 2816.0, 5886.0], 0x0F00_0000),      // wmotr
            mk_obj(2, "bhvWarp", INTERACT_WARP, [-230.0, 4813.0, -3352.0], 0x0F00_0000),     // bits
            mk_obj(3, "bhvStarDoor", INTERACT_DOOR, [-281.0, 2253.0, 4762.0], 50 << 24),     // 50* door
            mk_obj(4, "bhvStarDoor", INTERACT_DOOR, [-281.0, 3174.0, 3772.0], 70 << 24),     // 70* door
        ]);
        let st_3f = St {
            level: LEVEL_CASTLE as u16,
            area: 2,
            stars: 118,
            keys: 2,
            save_flags: SAVE_FLAG_HAVE_KEY_2,
            action: 0x0400_0440, // ACT_WALKING
            pos: [-196.0, 2253.0, 6697.0],
            floor_y: 2253.0,
            health: 0x880,
            lives: 4,
            dialog: -1,
            menu_mode: -1,
            objects: Some(hub_objects.clone()),
            ..Default::default()
        };

        // 1. `--trial-goal zone:31.1` (WMOTR) on 3F: emits WMOTR SecretEntrance,
        //    suppresses RR/TTC paintings, TtcClock, BitS warp, 50*/70* doors, and Tech::Climb3F!
        let tg_wmotr = Some(crate::config::TrialGoal::Zone { level: LEVEL_WMOTR as u16, area: 1, rng: crate::config::RngReqs::NONE });
        let mut rng = SmallRng::seed_from_u64(7);
        let cands_wmotr = eligible_with_bindings(&st_3f, &mut rng, None, None, None, tg_wmotr, false, false, false, vec![]);
        assert!(
            cands_wmotr.iter().any(|(o, _)| o.kind() == "SecretEntrance::Enter" && o.target_zone() == Some((LEVEL_WMOTR as u16, 1))),
            "zone:31.1 must emit SecretEntrance::Enter(wmotr)"
        );
        assert!(
            !cands_wmotr.iter().any(|(o, _)| o.kind() == "Painting::Enter" && matches!(o.target_level(), Some(l) if l == LEVEL_RR as u16 || l == LEVEL_TTC as u16)),
            "zone:31.1 must suppress RR/TTC Painting::Enter"
        );
        assert!(
            !cands_wmotr.iter().any(|(o, _)| o.kind() == "TtcClock::EnterAt"),
            "zone:31.1 must suppress TtcClock::EnterAt"
        );
        assert!(
            !cands_wmotr.iter().any(|(o, _)| o.kind() == "BowserStage::Enter"),
            "zone:31.1 must suppress BowserStage::Enter(bits)"
        );
        assert!(
            !cands_wmotr.iter().any(|(o, _)| matches!(o.kind(), "StarDoor::Enter" | "Door::Enter")),
            "zone:31.1 on 3F must suppress 50* and 70* doors"
        );
        assert!(
            !cands_wmotr.iter().any(|(o, _)| o.kind() == "Tech::Climb3F"),
            "zone:31.1 must suppress BitS-only Tech::Climb3F on 3F"
        );

        // 2. Same `--trial-goal zone:31.1` from 2F (y=1203, z=1800): MUST keep prerequisite 50* StarDoor,
        //    while suppressing 70* StarDoor and unrelated 2F paintings!
        let mut st_2f = st_3f.clone();
        st_2f.pos = [-200.0, 1203.0, 1800.0];
        st_2f.floor_y = 1203.0;
        let cands_2f = eligible_with_bindings(&st_2f, &mut rng, None, None, None, tg_wmotr, false, false, false, vec![]);
        assert!(
            cands_2f.iter().any(|(o, _)| o.kind() == "StarDoor::Enter" && o.target_zone().is_none()),
            "zone:31.1 from 2F must keep prerequisite 50* StarDoor"
        );
        assert!(
            !cands_2f.iter().any(|(o, _)| o.kind() == "StarDoor::Enter" && o.target_zone() == Some((LEVEL_BITS as u16, 1))),
            "zone:31.1 from 2F must still suppress 70* BitS StarDoor"
        );
        assert!(
            !cands_2f.iter().any(|(o, _)| o.kind() == "Painting::Enter"),
            "zone:31.1 from 2F must suppress unrelated 2F/3F paintings"
        );

        // 3. Near the BitS warp (`[-230, 4813, -2500]`): `zone:31.1` suppresses BowserStage::Enter,
        //    while `zone:21.1` and unrestricted (`None` / `zone:6.2`) emit it!
        let mut st_bits_top = st_3f.clone();
        st_bits_top.pos = [-230.0, 4813.0, -2500.0];
        st_bits_top.floor_y = 4813.0;
        let cands_bits_wmotr = eligible_with_bindings(&st_bits_top, &mut rng, None, None, None, tg_wmotr, false, false, false, vec![]);
        assert!(
            !cands_bits_wmotr.iter().any(|(o, _)| o.kind() == "BowserStage::Enter"),
            "zone:31.1 must suppress BowserStage::Enter(bits) even right next to it"
        );
        let tg_bits = Some(crate::config::TrialGoal::Zone { level: LEVEL_BITS as u16, area: 1, rng: crate::config::RngReqs::NONE });
        let cands_bits_ok = eligible_with_bindings(&st_bits_top, &mut rng, None, None, None, tg_bits, false, false, false, vec![]);
        assert!(
            cands_bits_ok.iter().any(|(o, _)| o.kind() == "BowserStage::Enter" && o.target_level() == Some(LEVEL_BITS as u16)),
            "zone:21.1 must emit BowserStage::Enter(bits)"
        );

        // 4. Unspecified target (`None`) or hub target (`zone:6.2`): keeps everything unrestricted!
        for tg in [None, Some(crate::config::TrialGoal::Zone { level: LEVEL_CASTLE as u16, area: 2, rng: crate::config::RngReqs::NONE })] {
            let cands = eligible_with_bindings(&st_3f, &mut rng, None, None, None, tg, false, false, false, vec![]);
            assert!(cands.iter().any(|(o, _)| o.kind() == "SecretEntrance::Enter" && o.target_zone() == Some((LEVEL_WMOTR as u16, 1))));
            assert!(cands.iter().any(|(o, _)| o.kind() == "Painting::Enter" && o.target_level() == Some(LEVEL_RR as u16)));
            assert!(cands.iter().any(|(o, _)| o.kind() == "StarDoor::Enter" && o.target_zone() == Some((LEVEL_BITS as u16, 1))));
            assert!(cands.iter().any(|(o, _)| o.kind() == "Tech::Climb3F"));
            let cands_top = eligible_with_bindings(&st_bits_top, &mut rng, None, None, None, tg, false, false, false, vec![]);
            assert!(cands_top.iter().any(|(o, _)| o.kind() == "BowserStage::Enter" && o.target_level() == Some(LEVEL_BITS as u16)));
        }
    }

    #[test]
    fn explicit_high_weight_tech_directives_resist_speed_and_star_starvation() {
        use obrrt_core::layout::{INTERACT_STAR_OR_KEY, LEVEL_TTC};

        let atlas = r#"{
            "kind": "Root",
            "children": [
                {
                    "kind": "Stage",
                    "name": "TTC_Tech",
                    "params": {
                        "level": 14,
                        "area": 1,
                        "directive_weights": {
                            "Star::Collect": 40.0,
                            "Tech::BljAny": 44.0,
                            "WallKick::Climb": 48.0,
                            "*": 0.05
                        }
                    }
                }
            ]
        }"#;
        let tree = crate::objective::Tree::load(atlas).unwrap();

        // TTC state with multiple stars + steep non-slippery slope (BljAny eligible) + grounded (WallKick::Climb eligible).
        let mut s1 = crate::testutil::obj("bhvStar", 1, [200.0, 200.0, 0.0]);
        s1.interact_type = INTERACT_STAR_OR_KEY;
        s1.beh_params = 0 << 24;
        let mut s2 = crate::testutil::obj("bhvStar", 2, [400.0, 400.0, 0.0]);
        s2.interact_type = INTERACT_STAR_OR_KEY;
        s2.beh_params = 1 << 24;
        let mut s3 = crate::testutil::obj("bhvStar", 3, [-200.0, 600.0, 0.0]);
        s3.interact_type = INTERACT_STAR_OR_KEY;
        s3.beh_params = 2 << 24;

        let mut st = St {
            level: LEVEL_TTC as u16,
            area: 1,
            course: 14,
            action: 0x0400_0440, // ACT_WALKING
            pos: [0.0, 0.0, 0.0],
            floor_y: 0.0,
            floor_type: 0x15, // NOT_SLIPPERY
            floor_normal: [0.0, 0.55, (1.0f32 - 0.55 * 0.55).sqrt()], // steep slope -> BljAny Kind::Slope
            health: 0x880,
            lives: 4,
            dialog: -1,
            menu_mode: -1,
            ..Default::default()
        };
        st.objects = Some(Arc::new(vec![s1, s2, s3]));

        // Simulate Speed::ReachRoute (500 tries, high yield) + Star::Collect (400 tries, high yield)
        // alongside Tech::BljAny (2 tries, 0 met) and WallKick::Climb (0 tries).
        let mut kinds = BTreeMap::new();
        kinds.insert("Speed::ReachRoute", KindStats { tried: 500, met: 420, succ: 450, ..Default::default() });
        kinds.insert("Star::Collect", KindStats { tried: 400, met: 320, succ: 360, ..Default::default() });
        kinds.insert("Tech::BljAny", KindStats { tried: 2, met: 0, succ: 1, ..Default::default() });

        let mut rng = SmallRng::seed_from_u64(17);
        let cands = eligible_with_bindings(
            &st,
            &mut rng,
            Some(&kinds),
            None,
            Some(&tree),
            None,
            true,
            false,
            false,
            vec![],
        );
        let total_w: f64 = cands.iter().map(|(_, w)| *w).sum();
        let blj_w: f64 = cands.iter().filter(|(o, _)| o.kind() == "Tech::BljAny").map(|(_, w)| *w).sum();
        let wk_w: f64 = cands.iter().filter(|(o, _)| o.kind() == "WallKick::Climb").map(|(_, w)| *w).sum();
        let star_w: f64 = cands.iter().filter(|(o, _)| o.kind() == "Star::Collect").map(|(_, w)| *w).sum();

        assert!(blj_w > 0.0 && wk_w > 0.0 && star_w > 0.0, "all three kinds must be eligible: blj={blj_w} wk={wk_w} star={star_w}");
        let blj_share = blj_w / total_w;
        let wk_share = wk_w / total_w;
        assert!(
            blj_share >= 0.08,
            "explicitly high-weighted Tech::BljAny must receive >=8% share (got {:.2}%)",
            blj_share * 100.0
        );
        assert!(
            wk_share >= 0.08,
            "explicitly high-weighted WallKick::Climb must receive >=8% share (got {:.2}%)",
            wk_share * 100.0
        );

        // Once Tech::BljAny fails a full 25-try budget (`tried=26, met=0`), it cools cleanly!
        kinds.insert("Tech::BljAny", KindStats { tried: 26, met: 0, succ: 5, ..Default::default() });
        let cands_dead = eligible_with_bindings(
            &st,
            &mut rng,
            Some(&kinds),
            None,
            Some(&tree),
            None,
            true,
            false,
            false,
            vec![],
        );
        let dead_total: f64 = cands_dead.iter().map(|(_, w)| *w).sum();
        let dead_blj: f64 = cands_dead.iter().filter(|(o, _)| o.kind() == "Tech::BljAny").map(|(_, w)| *w).sum();
        assert!(
            dead_blj / dead_total < 0.01,
            "dead Tech::BljAny (26/0) must cool cleanly below 1% (got {:.2}%)",
            (dead_blj / dead_total) * 100.0
        );
    }

    #[test]
    fn directive_weights_read_the_stages_own_contextual_table() {
        use crate::directive_bandit::contextual_kinds;
        use obrrt_core::layout::{INTERACT_STAR_OR_KEY, LEVEL_TTC};

        let mut star = crate::testutil::obj("bhvStar", 1, [200.0, 200.0, 0.0]);
        star.interact_type = INTERACT_STAR_OR_KEY;
        let mut st = St {
            level: LEVEL_TTC as u16,
            area: 1,
            course: 14,
            action: 0x0400_0440, // ACT_WALKING
            floor_type: 0x15,
            floor_normal: [0.0, 1.0, 0.0],
            health: 0x880,
            lives: 4,
            dialog: -1,
            menu_mode: -1,
            ..Default::default()
        };
        st.objects = Some(Arc::new(vec![mk_star(1, [0.0; 3], 6)]));
        const KIND: &str = "Star::Collect";
        // The weight of the kind when the run-wide table is `global` and the cell's stage
        // reads `stage` (same RNG each time: only the statistics differ).
        let weight = |global: &BTreeMap<&'static str, KindStats>, stage: Option<&BTreeMap<&'static str, KindStats>>| -> f64 {
            let mut rng = SmallRng::seed_from_u64(5);
            eligible_with_bindings(&st, &mut rng, Some(global), stage, None, None, false, false, false, vec![])
                .iter()
                .filter(|(o, _)| o.kind() == KIND)
                .map(|(_, w)| *w)
                .sum()
        };
        let tables = |per_stage: &[(u16, u64, u64)]| {
            let (mut global, mut stages) = (BTreeMap::new(), BTreeMap::<u16, BTreeMap<&'static str, KindStats>>::new());
            for &(g, tried, met) in per_stage {
                stages.entry(g).or_default().insert(KIND, KindStats { tried, met, succ: met, ..Default::default() });
                let e: &mut KindStats = global.entry(KIND).or_default();
                (e.tried, e.met, e.succ) = (e.tried + tried, e.met + met, e.succ + met);
            }
            (global, stages)
        };
        let untried = weight(&BTreeMap::new(), None);
        assert!(untried > 0.0, "{KIND} is eligible next to a star");

        // Dead in stage 1 (60 tries, never met): the run-wide table throttles it to 2%.
        let (global, stages) = tables(&[(1, 60, 0)]);
        let run_wide = weight(&global, None);
        assert!(run_wide <= untried * 0.03, "run-wide dead: {run_wide} vs {untried}");
        // Live selection uses a seeded posterior draw, shared by all instances.
        let ctx = contextual_kinds(2, &global, &stages);
        let sampled = |seed, sample| {
            let mut rng = SmallRng::seed_from_u64(seed);
            eligible_with_bindings_opts(&st, &mut rng, Some(&global), Some(&ctx),
                None, None, false, false, false, vec![], false, sample, None)
                .iter().filter(|(o, _)| o.kind() == KIND).map(|(_, w)| *w).sum::<f64>()
        };
        assert_eq!(sampled(5, true), sampled(5, true));
        assert_ne!(sampled(5, true), sampled(6, true));
        assert_eq!(sampled(5, false), weight(&global, Some(&ctx)));
        // Stage 1 itself stays throttled.
        assert_eq!(weight(&global, Some(&contextual_kinds(1, &global, &stages))), run_wide);
        // A cell in stage 2, which never tried it, is not throttled by stage 1's verdict
        // (before: it read the run-wide table until it had 8 tries of its own, which at 2%
        // of the weight it never got).
        let fresh = weight(&global, Some(&contextual_kinds(2, &global, &stages)));
        assert!(fresh >= run_wide * 8.0 && fresh < untried, "stage 2 gets a trial at a cautious rate: {fresh} vs {run_wide} / {untried}");

        // The other way round: met 80% in stage 1, 25 misses in stage 2. Stage 2's own
        // evidence throttles it there, whatever the run-wide rate says.
        let (global, stages) = tables(&[(1, 200, 160), (2, 25, 0)]);
        let pooled = weight(&global, None);
        let here = weight(&global, Some(&contextual_kinds(2, &global, &stages)));
        assert!(pooled > untried * 0.5 && here <= pooled * 0.03, "dead here: {here} vs pooled {pooled} / {untried}");
        assert!(weight(&global, Some(&contextual_kinds(1, &global, &stages))) >= pooled, "and stage 1 no longer pays for stage 2's misses");

        // Three misses in a new stage are not a verdict when the kind is met 30% elsewhere:
        // the weight eases down from the prior instead of switching tables at 8 tries.
        let w = |own: u64| {
            let (global, stages) = tables(&[(1, 200, 60), (2, own, 0)]);
            weight(&global, Some(&contextual_kinds(2, &global, &stages)))
        };
        let series: Vec<f64> = [0, 1, 3, 7, 8, 12, 19].into_iter().map(w).collect();
        assert!(series.windows(2).all(|p| p[1] <= p[0] && p[1] >= p[0] * 0.5), "monotone, no cliff: {series:?}");
        assert!(series[2] >= series[0] * 0.6, "three misses keep most of the prior: {series:?}");
        assert!(w(20) <= series[0] * 0.1, "20 own misses: dead here: {} vs {series:?}", w(20));
    }

    #[test]
    fn cost_min_prevents_micro_churn_domination() {
        let micro = KindStats { tried: 256, succ: 256, added: (0.2 * 256.0) as u64, frames: 256 * 3, ..Default::default() };
        let physics = KindStats { tried: 256, succ: 256, added: (2.5 * 256.0) as u64, frames: 256 * 50, ..Default::default() };
        let stats = BTreeMap::from([("micro", micro), ("physics", physics)]);
        let mut scored: Vec<(Arc<dyn Objective>, f64)> = vec![
            (Arc::new(Arm("micro")), 1.0),
            (Arc::new(Arm("physics")), 1.0),
        ];
        allocate_frames(&mut scored, Some(&stats), &[]);
        let mut rng = SmallRng::seed_from_u64(147);
        let micro_picks = (0..100_000).filter(|_| pick(scored.iter().map(|c| c.1), &mut rng) == 0).count() as u64;
        let micro_frames = micro_picks * 3;
        let physics_frames = (100_000 - micro_picks) * 50;
        let micro_share = micro_frames as f64 / (micro_frames + physics_frames) as f64;
        assert!(
            micro_share < 0.25,
            "micro-churn frame share {micro_share:.3} >= 25%, C_MIN not working"
        );
        assert!(
            1.0 - micro_share > 0.70,
            "physics frame share {:.3} < 70%",
            1.0 - micro_share
        );
    }

    #[test]
    fn cost_min_all_three_regimes() {
        let hog = KindStats { tried: 256, succ: 256, added: 256 * 5, frames: 256 * 500, ..Default::default() };
        let strong = KindStats { tried: 256, succ: 256, added: 256 * 40, frames: 256 * 200, ..Default::default() };
        let micro = KindStats { tried: 256, succ: 256, added: (0.2 * 256.0) as u64, frames: 256 * 3, ..Default::default() };
        let physics = KindStats { tried: 256, succ: 256, added: (2.5 * 256.0) as u64, frames: 256 * 50, ..Default::default() };

        let stats_ab = BTreeMap::from([("hog", hog), ("strong", strong)]);
        let mut scored_ab: Vec<(Arc<dyn Objective>, f64)> = vec![
            (Arc::new(Arm("hog")), 100.0),
            (Arc::new(Arm("strong")), 1.0),
        ];
        allocate_frames(&mut scored_ab, Some(&stats_ab), &[]);
        let mut rng = SmallRng::seed_from_u64(147);
        let hog_picks = (0..100_000).filter(|_| pick(scored_ab.iter().map(|c| c.1), &mut rng) == 0).count() as u64;
        let hog_frame_share = (hog_picks * 500) as f64 / (hog_picks * 500 + (100_000 - hog_picks) * 200) as f64;
        assert!(hog_frame_share < 0.20, "hog frame share {hog_frame_share:.3} >= 20%");

        let stats_cd = BTreeMap::from([("micro", micro), ("physics", physics)]);
        let mut scored_cd: Vec<(Arc<dyn Objective>, f64)> = vec![
            (Arc::new(Arm("micro")), 1.0),
            (Arc::new(Arm("physics")), 1.0),
        ];
        allocate_frames(&mut scored_cd, Some(&stats_cd), &[]);
        let mut rng2 = SmallRng::seed_from_u64(148);
        let micro_picks = (0..100_000).filter(|_| pick(scored_cd.iter().map(|c| c.1), &mut rng2) == 0).count() as u64;
        let micro_frame_share = (micro_picks * 3) as f64 / (micro_picks * 3 + (100_000 - micro_picks) * 50) as f64;
        assert!(micro_frame_share < 0.25, "micro-churn {micro_frame_share:.3} >= 25%: starving physics");
    }
}
