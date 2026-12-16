//! Thompson sampling, shared by every engine here (`atlas_search`, `venturi_mini`)
//! and free of any game knowledge: copy or import it for another environment.
//!
//! The one rule: **draw each arm once, then take the maximum**. Drawing inside a
//! `max_by` comparison redraws the incumbent every time and favours the last of N equal
//! arms. [`select_best_arm`] and [`best_of`] can only be used the right way.

use rand::Rng;
use rand_distr::{Beta, Distribution};

/// A Beta posterior over P(success): the prior `Beta(a0, b0)` plus the (possibly
/// discounted, possibly fractional) evidence.
#[derive(Clone, Copy, Debug, PartialEq)]
pub struct BetaPosterior {
    pub a0: f32,
    pub b0: f32,
    /// Tries.
    pub visits: f32,
    /// Successes, `<= visits`.
    pub succ: f32,
}

impl Default for BetaPosterior {
    /// The uniform prior, no evidence.
    fn default() -> Self {
        BetaPosterior::with_prior(1.0, 1.0)
    }
}

impl BetaPosterior {
    pub fn with_prior(a0: f32, b0: f32) -> Self {
        BetaPosterior { a0, b0, visits: 0.0, succ: 0.0 }
    }

    /// The `(alpha, beta)` of the posterior, kept positive.
    pub fn params(&self) -> (f32, f32) {
        ((self.a0 + self.succ).max(1e-3), (self.b0 + self.visits - self.succ).max(1e-3))
    }

    /// The posterior mean of P(success).
    pub fn mean(&self) -> f32 {
        (self.a0 + self.succ) / (self.a0 + self.b0 + self.visits)
    }

    /// One Thompson draw.
    pub fn sample(&self, rng: &mut (impl Rng + ?Sized)) -> f32 {
        let (a, b) = self.params();
        Beta::new(a, b).unwrap().sample(rng)
    }

    /// One draw plus a bonus for an arm holding few cells, so a newly found milestone is
    /// expanded at once. The bonus decays with visits: a dead singleton lane (a softlock,
    /// a held object stuck in a wall) loses it.
    pub fn sample_with_rarity(&self, rng: &mut (impl Rng + ?Sized), n_cells: usize) -> f32 {
        self.sample(rng) + 0.25 / (1.0 + (n_cells as f32).ln().max(0.0)) / (1.0 + self.visits / 16.0)
    }

    /// Records one try worth `hit` (0..=1).
    pub fn credit(&mut self, hit: f32) {
        self.visits += 1.0;
        self.succ += hit;
    }

    /// Scales the evidence by `gamma`, keeping its rate: old tries count less.
    /// `discount(0.0)` forgets everything but the prior.
    pub fn discount(&mut self, gamma: f32) {
        self.visits *= gamma;
        self.succ *= gamma;
    }
}

/// The index of the item with the highest score. Each item is scored exactly once, in
/// order; on a tie the first wins. Score an ineligible item `f64::NEG_INFINITY` (or NaN)
/// and it is never picked: `None` if none is eligible.
pub fn select_best_arm<T, R: Rng + ?Sized>(items: &[T], rng: &mut R, mut score: impl FnMut(&T, &mut R) -> f64) -> Option<usize> {
    let mut best = (None, f64::NEG_INFINITY);
    for (i, item) in items.iter().enumerate() {
        let s = score(item, rng);
        if s > best.1 {
            best = (Some(i), s);
        }
    }
    best.0
}

/// The best of `n` random candidates, for pools too large to score whole. `draw` picks a
/// candidate and scores it once; `None` is a wasted draw (an ineligible candidate).
pub fn best_of<T, R: Rng + ?Sized>(n: usize, rng: &mut R, mut draw: impl FnMut(&mut R) -> Option<(T, f64)>) -> Option<T> {
    let mut best: Option<(T, f64)> = None;
    for _ in 0..n {
        if let Some((item, s)) = draw(rng)
            && best.as_ref().is_none_or(|(_, b)| s > *b)
        {
            best = Some((item, s));
        }
    }
    best.map(|(item, _)| item)
}

/// How evenly a sampler spends its picks over the archive.
#[derive(Clone, Copy, Debug, Default, PartialEq)]
pub struct ThompsonStats {
    /// Cells counted.
    pub cells: usize,
    /// Expansions spent on them (after any discount).
    pub picks: f64,
    /// Share never expanded, in percent.
    pub unvis_pct: f64,
    /// Median posterior mean.
    pub p50: f32,
    /// Share of the picks that went to the ten most expanded, in percent.
    pub top10_pct: f64,
    /// Lanes expanded at least once.
    pub lanes: usize,
}

impl ThompsonStats {
    /// The statistics of `cells`' posteriors; `lanes` is the number of active lanes.
    pub fn new<'a>(cells: impl IntoIterator<Item = &'a BetaPosterior>, lanes: usize) -> Self {
        let (mut means, mut visits): (Vec<f32>, Vec<f32>) = cells.into_iter().map(|b| (b.mean(), b.visits)).unzip();
        let n = means.len();
        if n == 0 {
            return ThompsonStats { lanes, ..Default::default() };
        }
        means.sort_by(f32::total_cmp);
        visits.sort_by(|a, b| b.total_cmp(a));
        let sum = |v: &[f32]| v.iter().map(|&x| x as f64).sum::<f64>();
        let picks = sum(&visits);
        let unvisited = visits.iter().filter(|&&v| v == 0.0).count();
        ThompsonStats {
            cells: n,
            picks,
            unvis_pct: unvisited as f64 * 100.0 / n as f64,
            p50: means[n / 2],
            top10_pct: if picks > 0.0 { sum(&visits[..n.min(10)]) * 100.0 / picks } else { 0.0 },
            lanes,
        }
    }
}

impl std::fmt::Display for ThompsonStats {
    fn fmt(&self, f: &mut std::fmt::Formatter) -> std::fmt::Result {
        write!(
            f,
            "win={} picks={:.0} unvis={:.1}% p50={:.2} top10={:.1}% lanes={}",
            self.cells, self.picks, self.unvis_pct, self.p50, self.top10_pct, self.lanes
        )
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use rand::SeedableRng;
    use rand::rngs::SmallRng;

    fn post(visits: f32, succ: f32) -> BetaPosterior {
        BetaPosterior { visits, succ, ..Default::default() }
    }

    /// Four equal arms each win a quarter of the time, wherever they stand. Redrawing the
    /// incumbent per comparison would give the last one a half.
    #[test]
    fn equal_arms_win_equally_whatever_their_order() {
        let mut rng = SmallRng::seed_from_u64(3);
        let arms = [post(10.0, 5.0); 4];
        let mut wins = [0; 4];
        for _ in 0..8000 {
            wins[select_best_arm(&arms, &mut rng, |a, r| a.sample(r) as f64).unwrap()] += 1;
        }
        assert!(wins.iter().all(|&w| (1800..2200).contains(&w)), "{wins:?}");
    }

    #[test]
    fn a_good_arm_wins_as_often_first_as_last() {
        let (good, bad) = (post(20.0, 10.0), post(20.0, 6.0));
        let mut share = |arms: &[BetaPosterior], at: usize| {
            let mut rng = SmallRng::seed_from_u64(4);
            (0..8000).filter(|_| select_best_arm(arms, &mut rng, |a, r| a.sample(r) as f64) == Some(at)).count() as f64 / 8000.0
        };
        let (first, last) = (share(&[good, bad, bad], 0), share(&[bad, bad, good], 2));
        assert!((first - last).abs() < 0.03 && first > 0.6, "{first} vs {last}");
    }

    #[test]
    fn each_arm_is_scored_once_and_ineligible_ones_never_win() {
        let mut rng = SmallRng::seed_from_u64(1);
        let mut calls = [0; 5];
        let pick = select_best_arm(&[0usize, 1, 2, 3, 4], &mut rng, |&i, _| {
            calls[i] += 1;
            [f64::NEG_INFINITY, 2.0, f64::NAN, 7.0, 7.0][i]
        });
        assert_eq!((pick, calls), (Some(3), [1; 5]), "the first of a tie");
        assert_eq!(select_best_arm(&[1, 2], &mut rng, |_, _| f64::NEG_INFINITY), None);
        assert_eq!(select_best_arm(&[] as &[u8], &mut rng, |_, _| 1.0), None);
    }

    #[test]
    fn best_of_skips_wasted_draws() {
        let mut rng = SmallRng::seed_from_u64(1);
        let mut scores = [None, Some((1, 0.5)), Some((2, 0.9)), None, Some((3, 0.1))].into_iter();
        assert_eq!(best_of(5, &mut rng, |_| scores.next().unwrap()), Some(2));
        assert_eq!(best_of(5, &mut rng, |_| None::<(u8, f64)>), None);
    }

    #[test]
    fn rarity_decays_with_visits_and_size() {
        let bonus = |visits: f32, n: usize| {
            let p = post(visits, 0.0);
            let draw = p.sample(&mut SmallRng::seed_from_u64(9));
            p.sample_with_rarity(&mut SmallRng::seed_from_u64(9), n) - draw
        };
        assert!((bonus(0.0, 1) - 0.25).abs() < 1e-6, "a new singleton gets the whole bonus");
        assert!((bonus(16.0, 1) - 0.125).abs() < 1e-6);
        assert!(bonus(400.0, 1) < 0.01, "a dead singleton loses it");
        assert!(bonus(0.0, 1000) < 0.04 && bonus(0.0, 1000) > 0.0);
    }

    #[test]
    fn credit_and_discount_keep_the_rate() {
        let mut p = BetaPosterior::with_prior(0.5, 1.5);
        assert_eq!(p.mean(), 0.25);
        for i in 0..40 {
            p.credit((i % 4 == 0) as u8 as f32);
        }
        assert_eq!((p.visits, p.succ), (40.0, 10.0));
        p.discount(0.5);
        assert_eq!((p.visits, p.succ, p.succ / p.visits), (20.0, 5.0, 0.25));
        p.discount(0.0);
        assert_eq!(p, BetaPosterior::with_prior(0.5, 1.5), "the prior stays");
        // Over-credited evidence can't break the draw.
        let s = post(1.0, 5.0).sample(&mut SmallRng::seed_from_u64(0));
        assert!((0.0..=1.0).contains(&s));
    }

    #[test]
    fn stats_summarise_the_spread_of_picks() {
        let mut cells = vec![post(0.0, 0.0); 30];
        for c in &mut cells[..20] {
            c.visits = 1.0;
        }
        let s = ThompsonStats::new(&cells, 3);
        assert_eq!((s.cells, s.picks, s.lanes, s.top10_pct), (30, 20.0, 3, 50.0));
        assert!((s.unvis_pct - 100.0 / 3.0).abs() < 1e-9);
        assert_eq!(s.to_string(), "win=30 picks=20 unvis=33.3% p50=0.33 top10=50.0% lanes=3");
        assert_eq!(ThompsonStats::new([], 0), ThompsonStats::default());
    }
}
