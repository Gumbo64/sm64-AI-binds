//! The contextual directive bandit: per-`(Stage group, directive kind)` statistics,
//! shrunk towards the other stages' by Empirical Bayes.
//!
//! The GA picks a directive with probability ∝ `obj_weight` × its kind's learned rate
//! sampled once per kind and decision (mean [`KindStats::rate`]), and cools kinds that never complete
//! ([`KindStats::is_dead_throttled`]). A run crosses many stages (`Upstairs_74to118` then
//! `Course_SL`; `WMotR` then `BitS` then `Bowser3`), and a kind that works in one often
//! cannot work in the next. One table for the whole run lets stage A's verdict leak into
//! stage B: a kind dead in A started B throttled to 2% (so it could never gather the tries
//! that would clear it), and a kind that worked in A kept its full share in B until B had
//! 8 tries of its own, where the table switched abruptly.
//!
//! Here each stage group is a context of its own:
//!
//! - The stage's own counts are the evidence.
//! - The prior is the kind's pooled rate in the **other** stages (leave-one-out, so a
//!   stage's own tries are never counted twice), worth `κ` pseudo-tries.
//! - `κ` is estimated per kind from how much its met rate differs **between stages**
//!   ([`prior_strength`], the beta-binomial method of moments): stages that agree pool
//!   strongly, stages that disagree stop sharing. A kind met 80% in A and 0 of 3 in B
//!   gets `κ < 1` (B is on its own after three tries); a kind met 30% in A and 0 of 3 in
//!   B keeps its prior (three misses say nothing yet).
//!
//! The only context is the Stage group id the atlas declares: no positions, no distances,
//! no assumption about how Mario moves. A single active stage uses only its own counts
//! (there are no other stages to borrow from).

use std::collections::{BTreeMap, HashMap};
use std::sync::Arc;

use serde_json::{Value, json};

use crate::ga::KindStats;

/// Statistics by directive kind.
pub type KindMap = BTreeMap<&'static str, KindStats>;

/// One posterior draw per eligible kind, shared by all its instances in a decision.
/// Completion and archive progress overlap, so only completion is a Bernoulli trial.
/// The progress bonus stays outside the Beta parameters.
#[derive(Default)]
pub(crate) struct Draws(BTreeMap<&'static str, f64>);

impl Draws {
    pub(crate) fn weight(&mut self, kind: &'static str, stats: Option<&KindStats>, rng: &mut impl rand::Rng) -> f64 {
        use rand_distr::{Beta, Distribution};
        *self.0.entry(kind).or_insert_with(|| {
            let s = stats.copied().unwrap_or_default();
            let e = s.recent();
            let trials = e.tried + s.prior[0];
            let met = (e.met + s.prior[1]).min(trials);
            let progress = e.succ + s.prior[2];
            let posterior = Beta::new(1.0 + met, 1.0 + (trials - met)).unwrap();
            posterior.sample(rng) + 0.15 * progress / (trials + 2.0)
        })
    }
}

/// Prior strength (pseudo-tries) while the spread between stages can't be estimated yet
/// (the kind has been tried in fewer than two stages, or once each): a weak prior, since
/// stages usually differ.
pub const PRIOR_UNKNOWN: f64 = 4.0;
/// Cap of the prior's strength, however well the stages agree: a new stage can always
/// overturn it with a handful of tries (and four own misses confirm a unanimous "dead").
pub const PRIOR_MAX: f64 = 16.0;
/// How much between-stage information (the `d` of [`prior_strength`]) it takes for the
/// estimated spread to count as much as the default one. One miss in a new stage must not
/// cut it off from an 80% kind; three do.
pub const SPREAD_PSEUDO_INFO: f64 = 4.0;

/// The Empirical-Bayes strength `κ = α + β` (in pseudo-tries) of the Beta prior on a
/// kind's met rate, from its `(tried, met)` in each stage: Kleinman's method of moments
/// for the beta-binomial with unequal group sizes.
///
/// With `p = Σmet / Σtried`, `S = Σ nᵢ (pᵢ − p)²`, `G` stages, `N = Σnᵢ` and
/// `d = N − Σnᵢ²/N − (G−1)`: `E[S] = p(1−p) · [(G−1) + ρ·d]`, where `ρ = 1/(κ+1)` is the
/// correlation between two tries in the same stage. So `ρ̂ = (S − (G−1)·p(1−p)) / (p(1−p)·d)`,
/// clamped to `[0, 1]` (no more spread than binomial noise: 0; a unanimous kind: 0).
///
/// `d` is the information the data hold about `ρ` (≈ 1 when a second stage has one try,
/// ≈ the smaller stage's tries when one stage dominates), so the estimate is shrunk
/// towards the default `ρ₀ = 1/(1+`[`PRIOR_UNKNOWN`]`)` with weight `d / (d + `[`SPREAD_PSEUDO_INFO`]`)`.
/// Then `κ = (1−ρ)/ρ`, capped at [`PRIOR_MAX`].
pub fn prior_strength(stages: impl IntoIterator<Item = (u64, u64)>) -> f64 {
    // Weighted Welford update for S. No temporary vector per kind on cache misses.
    let (mut g, mut n, mut p, mut n_sq, mut s) = (0.0, 0.0, 0.0, 0.0, 0.0);
    for (tried, met) in stages {
        if tried == 0 {
            continue;
        }
        let ni = tried as f64;
        let rate = met.min(tried) as f64 / ni;
        let delta = rate - p;
        g += 1.0;
        n += ni;
        p += delta * (ni / n);
        s += ni * delta * (rate - p);
        n_sq += ni * ni;
    }
    if g < 2.0 {
        return PRIOR_UNKNOWN;
    }
    let d = n - n_sq / n - (g - 1.0);
    if d <= 1e-9 {
        // One try per stage: the spread within and between can't be told apart.
        return PRIOR_UNKNOWN;
    }
    let pq = p * (1.0 - p);
    let rho_hat = if pq <= 1e-12 {
        // Met everywhere or nowhere: the stages agree as much as they can.
        0.0
    } else {
        ((s - (g - 1.0) * pq) / (pq * d)).clamp(0.0, 1.0)
    };
    let w = d / (d + SPREAD_PSEUDO_INFO);
    let rho = w * rho_hat + (1.0 - w) / (1.0 + PRIOR_UNKNOWN);
    ((1.0 - rho) / rho).min(PRIOR_MAX)
}

/// A stage's posterior for one kind, in the same [`KindStats`] the selection rules
/// already read: its `own` counts, with `kappa` pseudo-tries (never more than the other
/// stages really made) at the other stages' rates (`global − own`) as [`KindStats::prior`].
///
/// The counts stay the stage's own, so the rules that read them directly (an explicit
/// atlas weight's floor, lost after 25 low-yield tries without a completion) judge this stage's
/// evidence alone. A kind the stage's own tries already show dead stays dead whatever the
/// prior says.
pub fn contextual(own: Option<&KindStats>, global: &KindStats, kappa: f64) -> KindStats {
    let own = KindStats { prior: [0.0; 3], ..own.copied().unwrap_or_default() };
    let others = global.tried.saturating_sub(own.tried);
    if others == 0 || own.is_dead_throttled() {
        return own;
    }
    let k = kappa.clamp(0.0, others as f64);
    let scale = k / others as f64;
    let prior = |all: u64, mine: u64| (all.saturating_sub(mine) as f64 * scale).min(k);
    KindStats { prior: [k, prior(global.met, own.met), prior(global.succ, own.succ)], ..own }
}

/// [`prior_strength`] of `kind` over every stage that tried it.
pub fn kind_prior_strength(kind: &str, stages: &BTreeMap<u16, KindMap>) -> f64 {
    prior_strength(stages.values().filter_map(|m| m.get(kind)).map(|s| (s.tried, s.met)))
}

/// Every kind's [`contextual`] statistics in stage `group` (a stage with no tries yet
/// gets the prior alone).
pub fn contextual_kinds(group: u16, global: &KindMap, stages: &BTreeMap<u16, KindMap>) -> KindMap {
    let own = stages.get(&group);
    global
        .iter()
        .map(|(&kind, g)| (kind, contextual(own.and_then(|m| m.get(kind)), g, kind_prior_strength(kind, stages))))
        .collect()
}

/// Snapshots of the tables for the worker threads, rebuilt only when a job needs one and
/// a GA expansion was merged since ([`ContextCache::invalidate`]).
#[derive(Default)]
pub struct ContextCache {
    epoch: u64,
    global: Option<(u64, Arc<KindMap>)>,
    groups: HashMap<u16, (u64, Arc<KindMap>)>,
}

impl ContextCache {
    /// The tables changed.
    pub fn invalidate(&mut self) {
        self.epoch += 1;
    }

    /// The stage groups themselves changed (an atlas hot swap).
    pub fn clear(&mut self) {
        self.epoch += 1;
        self.global = None;
        self.groups.clear();
    }

    /// The run-wide table.
    pub fn global(&mut self, kinds: &KindMap) -> Arc<KindMap> {
        match &self.global {
            Some((e, arc)) if *e == self.epoch => arc.clone(),
            _ => {
                let arc = Arc::new(kinds.clone());
                self.global = Some((self.epoch, arc.clone()));
                arc
            }
        }
    }

    /// Stage `group`'s [`contextual_kinds`].
    pub fn group(&mut self, group: u16, kinds: &KindMap, stages: &BTreeMap<u16, KindMap>) -> Arc<KindMap> {
        match self.groups.get(&group) {
            Some((e, arc)) if *e == self.epoch => arc.clone(),
            _ => {
                let arc = Arc::new(contextual_kinds(group, kinds, stages));
                self.groups.insert(group, (self.epoch, arc.clone()));
                arc
            }
        }
    }
}

/// summary.json's `stage_kinds`: per stage (named by `name`), each kind's own counts,
/// the mean selection multiplier there (`ctx_rate`), whether it is throttled there, and the
/// kind's prior strength.
pub fn stages_json(global: &KindMap, stages: &BTreeMap<u16, KindMap>, name: impl Fn(u16) -> String) -> Value {
    let out: serde_json::Map<String, Value> = stages
        .iter()
        .map(|(&g, own)| {
            let ctx = contextual_kinds(g, global, stages);
            let kinds: serde_json::Map<String, Value> = own
                .iter()
                .map(|(&kind, s)| {
                    let c = ctx.get(kind).copied().unwrap_or(*s);
                    let mut v = s.json();
                    v["ctx_rate"] = json!(c.rate());
                    v["ctx_dead"] = json!(c.is_dead_throttled());
                    v["prior_n"] = json!(c.prior[0]);
                    (kind.to_string(), v)
                })
                .collect();
            (name(g), Value::Object(kinds))
        })
        .collect();
    Value::Object(out)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn draws_share_one_sample_per_kind_and_match_the_contextual_mean() {
        use rand::{SeedableRng, rngs::SmallRng};
        let mut rng = SmallRng::seed_from_u64(17);
        let s = KindStats { tried: 8, met: 6, succ: 8, prior: [4., 2., 3.], ..Default::default() };
        let mut total = 0.0;
        let mut fresh = 0.0;
        for _ in 0..10_000 {
            let mut draws = Draws::default();
            let x = draws.weight("K", Some(&s), &mut rng);
            assert_eq!(x, draws.weight("K", Some(&s), &mut rng));
            assert_ne!(x, draws.weight("L", Some(&s), &mut rng));
            total += x;
            fresh += draws.weight("new", None, &mut rng);
        }
        assert!((total / 10_000.0 - s.rate()).abs() < 0.01);
        assert!((fresh / 10_000.0 - 0.5).abs() < 0.01);
    }

    fn ks(tried: u64, met: u64) -> KindStats {
        KindStats { tried, met, succ: met, ..Default::default() }
    }

    fn tables(kind: &'static str, per_stage: &[(u16, u64, u64)]) -> (KindMap, BTreeMap<u16, KindMap>) {
        let mut global = KindMap::new();
        let mut stages: BTreeMap<u16, KindMap> = BTreeMap::new();
        for &(g, tried, met) in per_stage {
            let s = ks(tried, met);
            stages.entry(g).or_default().insert(kind, s);
            let e = global.entry(kind).or_default();
            e.tried += s.tried;
            e.met += s.met;
            e.succ += s.succ;
        }
        (global, stages)
    }

    #[test]
    fn prior_strength_pools_agreeing_stages_and_separates_conflicting_ones() {
        // Fewer than two informative stages: unknown spread, the weak default.
        assert_eq!(prior_strength([]), PRIOR_UNKNOWN);
        assert_eq!(prior_strength([(59, 0)]), PRIOR_UNKNOWN);
        assert_eq!(prior_strength([(59, 0), (0, 0)]), PRIOR_UNKNOWN);
        assert_eq!(prior_strength([(1, 1), (1, 0)]), PRIOR_UNKNOWN);
        // Unanimous with plenty of tries (dead everywhere / met everywhere): full pooling.
        assert_eq!(prior_strength([(40, 0), (25, 0)]), PRIOR_MAX);
        assert_eq!(prior_strength([(30, 30), (12, 12), (7, 7)]), PRIOR_MAX);
        // Unanimous but the second stage barely tried: between the default and the cap.
        let thin = prior_strength([(59, 0), (4, 0)]);
        assert!(thin > 8.0 && thin < PRIOR_MAX, "thin={thin}");
        // The same rate up to binomial noise: full pooling.
        assert_eq!(prior_strength([(100, 30), (50, 16), (40, 11)]), PRIOR_MAX);
        // 0 of 3 against a 30% kind says nothing yet: the prior stays at least the default.
        assert!(prior_strength([(100, 30), (3, 0)]) > PRIOR_UNKNOWN);
        // One miss against an 80% kind weakens the prior without cutting it...
        let one = prior_strength([(100, 80), (1, 0)]);
        assert!(one > 1.0 && one < PRIOR_UNKNOWN, "one={one}");
        // ...three make it a different stage, twenty remove the prior.
        let three = prior_strength([(100, 80), (3, 0)]);
        assert!(three < 1.0 && three < one, "three={three}");
        assert!(prior_strength([(100, 80), (20, 0)]) < 0.25);
        // A success in a stage where the kind was dead elsewhere, likewise.
        assert!(prior_strength([(59, 0), (2, 1)]) < 1.0);
        // In between: the wider the spread, the weaker the prior.
        let mild = prior_strength([(60, 30), (60, 24), (60, 36)]);
        let wide = prior_strength([(60, 30), (60, 12), (60, 48)]);
        assert!(wide < mild, "wide={wide} mild={mild}");
        assert!(wide > 0.0 && wide < 4.0, "wide={wide}");
        // `met > tried` (never recorded, but harmless) is clamped, never NaN.
        assert!(prior_strength([(3, 9), (5, 0)]).is_finite());
    }

    #[test]
    fn a_kind_dead_in_one_stage_gets_a_fair_trial_in_the_next() {
        // Stage 5 burned 59 tries without a single completion: dead there.
        let (global, mut stages) = tables("Platform::Board", &[(5, 59, 0)]);
        assert!(global["Platform::Board"].is_dead_throttled(), "the run-wide table says dead");
        // Stage 9 has not tried it: the prior alone, 4 pseudo-tries, not throttled.
        let fresh = contextual_kinds(9, &global, &stages)["Platform::Board"];
        assert_eq!((fresh.tried, fresh.met, fresh.prior), (0, 0, [PRIOR_UNKNOWN, 0.0, 0.0]));
        assert!(!fresh.is_dead_throttled());
        assert!(fresh.rate() > 0.15, "rate {}", fresh.rate());
        // In stage 5 itself nothing changes.
        let own = contextual_kinds(5, &global, &stages)["Platform::Board"];
        assert_eq!((own.tried, own.met, own.prior), (59, 0, [0.0; 3]));
        assert!(own.is_dead_throttled());

        let mut g2 = global.clone();
        stages.entry(9).or_default().insert("Platform::Board", ks(2, 1));
        g2.get_mut("Platform::Board").unwrap().tried += 2;
        g2.get_mut("Platform::Board").unwrap().met += 1;
        g2.get_mut("Platform::Board").unwrap().succ += 1;
        // Stage 9 succeeds on its second try: (almost) on its own evidence at once.
        let works = contextual_kinds(9, &g2, &stages)["Platform::Board"];
        assert!((works.tried, works.met) == (2, 1) && works.prior[0] < 1.0, "{works:?}");
        assert!(works.rate() > 0.4, "rate {}", works.rate());
        // ...and stage 5 stays dead: stage 9's success does not revive it.
        assert!(contextual_kinds(5, &g2, &stages)["Platform::Board"].is_dead_throttled());
    }

    #[test]
    fn a_kind_dead_everywhere_is_throttled_in_a_new_stage_after_four_misses() {
        let (mut global, mut stages) = tables("Tech::BljAny", &[(3, 40, 0), (5, 25, 0)]);
        let mut throttled_at = None;
        let mut last_rate = f64::INFINITY;
        for own_tries in 0..=6u64 {
            if own_tries > 0 {
                stages.entry(9).or_default().insert("Tech::BljAny", ks(own_tries, 0));
                global.get_mut("Tech::BljAny").unwrap().tried += 1;
            }
            let c = contextual_kinds(9, &global, &stages)["Tech::BljAny"];
            assert_eq!((c.tried, c.met, c.prior[1]), (own_tries, 0, 0.0));
            assert!(c.rate() <= last_rate, "the rate only falls as the misses add up");
            last_rate = c.rate();
            if c.is_dead_throttled() && throttled_at.is_none() {
                throttled_at = Some(own_tries);
            }
        }
        // 16 pseudo-tries of unanimous prior + 4 own misses = the 20-try dead rule.
        assert_eq!(throttled_at, Some(4));
    }

    #[test]
    fn a_kind_that_works_elsewhere_decays_smoothly_and_dies_on_own_evidence() {
        // 80% met in stage 3. Stage 7 keeps missing.
        let mut rates = Vec::new();
        let mut dead_at = None;
        for own_tries in 0..=20u64 {
            let (global, stages) = if own_tries == 0 {
                tables("Coins::ClusterTour", &[(3, 100, 80)])
            } else {
                tables("Coins::ClusterTour", &[(3, 100, 80), (7, own_tries, 0)])
            };
            let c = contextual_kinds(7, &global, &stages)["Coins::ClusterTour"];
            rates.push(c.rate());
            if c.is_dead_throttled() && dead_at.is_none() {
                dead_at = Some(own_tries);
            }
            // Stage 3 never loses its own verdict to stage 7's misses.
            let a = contextual_kinds(3, &global, &stages)["Coins::ClusterTour"];
            assert!(a.rate() > 0.7 && !a.is_dead_throttled(), "stage 3 at {own_tries}: {}", a.rate());
        }
        assert!(rates[0] > 0.6, "starts on the other stage's rate: {}", rates[0]);
        assert!(rates.windows(2).all(|w| w[1] < w[0]), "strictly falling: {rates:?}");
        // The borrowed successes count for both completion and archive progress.
        let k = prior_strength([(100, 80), (3, 0)]);
        let expected = (1.0 + 1.15 * 0.8 * k) / (5.0 + k);
        assert!((rates[3] - expected).abs() < 1e-12 && rates[3] < rates[0] / 2.0);
        assert_eq!(dead_at, Some(20), "dead exactly when its own 20 tries say so");
    }

    #[test]
    fn a_single_active_stage_reads_exactly_its_own_counts() {
        let (global, stages) = tables("Star::Collect", &[(4, 37, 30)]);
        let c = contextual_kinds(4, &global, &stages)["Star::Collect"];
        let own = stages[&4]["Star::Collect"];
        assert_eq!((c.tried, c.met, c.succ, c.prior), (own.tried, own.met, own.succ, [0.0; 3]));
        assert_eq!(c.rate(), global["Star::Collect"].rate());
    }

    #[test]
    fn posterior_counts_stay_consistent_and_never_double_count() {
        // The prior never claims more tries than the other stages made, `met <= tried`,
        // and a large own sample dwarfs it.
        for &(a_tried, a_met, b_tried, b_met) in
            &[(1u64, 1u64, 500u64, 100u64), (3, 0, 2, 2), (100, 31, 90, 30), (7, 7, 1000, 990), (0, 0, 12, 5)]
        {
            let (global, stages) = tables("K", &[(1, a_tried, a_met), (2, b_tried, b_met)]);
            for g in [1u16, 2] {
                let own = stages.get(&g).and_then(|m| m.get("K")).copied().unwrap_or_default();
                let c = contextual_kinds(g, &global, &stages)["K"];
                let [pt, pm, ps] = c.prior;
                assert_eq!((c.tried, c.met, c.succ), (own.tried, own.met, own.succ), "the counts are the stage's own");
                assert!(pm >= 0.0 && ps >= 0.0 && pm <= pt && ps <= pt, "{c:?}");
                assert!(pt >= 0.0 && pt <= (global["K"].tried - own.tried) as f64 && pt <= PRIOR_MAX, "{c:?}");
                // The prior is the other stage's rate, exactly.
                let other = stages.get(&(3 - g)).and_then(|m| m.get("K")).copied().unwrap_or_default();
                if pt > 0.0 {
                    assert!((pm / pt - other.met as f64 / other.tried as f64).abs() < 1e-12, "{c:?} vs {other:?}");
                }
            }
        }
        let (global, stages) = tables("K", &[(1, 5000, 1000), (2, 40, 39)]);
        let big = contextual_kinds(1, &global, &stages)["K"];
        assert!((big.rate() - stages[&1]["K"].rate()).abs() < 0.01);
    }

    #[test]
    fn cache_rebuilds_only_after_an_invalidation() {
        let (mut global, mut stages) = tables("K", &[(1, 10, 5)]);
        let mut cache = ContextCache::default();
        let a = cache.group(1, &global, &stages);
        let b = cache.group(1, &global, &stages);
        assert!(Arc::ptr_eq(&a, &b));
        assert!(Arc::ptr_eq(&cache.global(&global), &cache.global(&global)));
        stages.get_mut(&1).unwrap().get_mut("K").unwrap().tried += 1;
        global.get_mut("K").unwrap().tried += 1;
        assert_eq!(cache.group(1, &global, &stages)["K"].tried, 10, "stale until invalidated");
        cache.invalidate();
        let c = cache.group(1, &global, &stages);
        assert!(!Arc::ptr_eq(&a, &c));
        assert_eq!(c["K"].tried, 11);
        assert_eq!(cache.global(&global)["K"].tried, 11);
        // A group the cache has never seen gets the prior-only table.
        assert_eq!(cache.group(2, &global, &stages)["K"].prior[0], PRIOR_UNKNOWN);
        cache.clear();
        assert_eq!(cache.group(1, &global, &stages)["K"].tried, 11);
    }

    #[test]
    fn stages_json_reports_own_counts_context_rate_and_prior() {
        let (global, stages) = tables("K", &[(1, 100, 80), (2, 20, 0)]);
        let v = stages_json(&global, &stages, |g| format!("stage{g}"));
        assert_eq!(v["stage2"]["K"]["tried"], 20);
        assert_eq!(v["stage2"]["K"]["ctx_dead"], true);
        assert_eq!(v["stage1"]["K"]["ctx_dead"], false);
        assert!(v["stage1"]["K"]["ctx_rate"].as_f64().unwrap() > 0.7);
        assert!(v["stage1"]["K"]["prior_n"].as_f64().unwrap() < 0.5);
    }
}
