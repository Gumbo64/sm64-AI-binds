//! Tuning in and out of peers by what their replays do to our archive.
//!
//! A replay's gain is what it did to our buckets, weighted (see [`Weights`]):
//! new buckets, faster buckets, and the seconds those got faster by. A peer's
//! worth is its gain per thousand frames we emulated for it, modelled as a
//! Poisson rate with a Gamma prior; both sums decay with a half-life, so
//! peers drift back towards the prior and get re-tried, and a peer whose
//! search moved on stops being trusted on its old record.
//!
//! - Which pending replay to fetch: Thompson sampling over peers, with a
//!   capped share (`explore`) reserved for peers we haven't measured yet, so
//!   a flood of fresh identities can't take more than that share.
//! - How often to ask a peer for its feed: more often the better it is.
//! - Tuned out: measured and far below the best peer; their announces are
//!   dropped and their feed isn't polled until the decay forgives them.

use std::collections::HashMap;
use std::hash::Hash;
use std::time::Duration;

use rand::Rng;
use rand_distr::{Distribution, Gamma};

/// What one replay did to an archive (see `bridge::measure`).
#[derive(Clone, Copy, Debug, Default, PartialEq)]
pub struct Delta {
    /// New buckets, each worth less the fuller its group already was
    /// ([`Weights::dense`]).
    pub added: f64,
    pub added_raw: usize,
    pub improved: usize,
    /// Frames saved, per group the largest saving among its improved buckets
    /// (one faster route improves many buckets by about the same; counted once).
    pub saved: u64,
    /// Groups (stages of the atlas) reached for the first time.
    pub reached: usize,
    /// Frames by which groups are reached sooner (their earliest bucket).
    pub ms_saved: u64,
}

#[derive(Clone, Copy, Debug)]
pub struct Weights {
    pub add: f64,
    pub improve: f64,
    /// Per second (30 frames) saved on a group's buckets.
    pub per_sec: f64,
    /// Per group reached for the first time.
    pub reach: f64,
    /// Per second a group is reached sooner.
    pub ms_sec: f64,
    /// The `j`th new bucket in a group that held `n` is worth
    /// `dense / (dense + n + j)` (0: always 1).
    pub dense: f64,
}

impl Default for Weights {
    /// Novelty first: a new bucket is worth up to 1 (less in a crowded
    /// group), a faster one a quarter plus a second's worth per second saved,
    /// and the milestones dominate: a new stage reached is worth 25 buckets,
    /// each second a stage is reached sooner 5.
    fn default() -> Self {
        Weights { add: 1.0, improve: 0.25, per_sec: 1.0, reach: 25.0, ms_sec: 5.0, dense: 100.0 }
    }
}

impl Weights {
    pub fn gain(&self, d: &Delta) -> f64 {
        self.add * d.added
            + self.improve * d.improved as f64
            + self.per_sec * d.saved as f64 / 30.0
            + self.reach * d.reached as f64
            + self.ms_sec * d.ms_saved as f64 / 30.0
    }

    /// The worth of `k` new buckets in a group that held `n`.
    pub fn added(&self, n: usize, k: usize) -> f64 {
        if self.dense <= 0.0 {
            return k as f64;
        }
        let c = self.dense;
        c * ((c + n as f64 + k as f64) / (c + n as f64)).ln()
    }
}

#[derive(Clone, Copy, Debug)]
pub struct Params {
    pub half_life: Duration,
    /// Share of fetches reserved for peers not yet measured.
    pub explore: f64,
    /// Decayed kiloframes after which a peer counts as measured.
    pub proven_kframes: f64,
    /// Measured peers below this fraction of the best peer's mean are tuned out.
    pub out_frac: f64,
    /// Feed polling: the best peer every `poll_min`, the worst every `poll_max`.
    pub poll_min: Duration,
    pub poll_max: Duration,
    /// Prior: `prior_gain` per `prior_kframes` (a weak prior, so 1-2 replays move it).
    pub prior_gain: f64,
    pub prior_kframes: f64,
}

impl Default for Params {
    fn default() -> Self {
        Params {
            half_life: Duration::from_secs(15 * 60),
            explore: 0.2,
            proven_kframes: 20.0,
            out_frac: 0.05,
            poll_min: Duration::from_secs(5),
            poll_max: Duration::from_secs(60),
            prior_gain: 1.0,
            prior_kframes: 1.0,
        }
    }
}

#[derive(Clone, Debug, Default)]
pub struct Stat {
    /// Decayed sums.
    pub gain: f64,
    pub kframes: f64,
    /// Lifetime totals, for the status line.
    pub replays: u64,
    pub total_gain: f64,
    pub total_frames: u64,
    /// Extra prior gain (a referral from a peer we rate).
    pub boost: f64,
}

pub struct Scorer<K> {
    pub p: Params,
    pub peers: HashMap<K, Stat>,
}

impl<K: Hash + Eq + Clone> Scorer<K> {
    pub fn new(p: Params) -> Self {
        Scorer { p, peers: HashMap::new() }
    }

    pub fn add(&mut self, k: K, boost: f64) {
        let s = self.peers.entry(k).or_default();
        s.boost = s.boost.max(boost);
    }

    /// Ages every peer's sums by `dt`.
    pub fn decay(&mut self, dt: Duration) {
        let f = 0.5f64.powf(dt.as_secs_f64() / self.p.half_life.as_secs_f64());
        for s in self.peers.values_mut() {
            s.gain *= f;
            s.kframes *= f;
        }
    }

    pub fn observe(&mut self, k: K, gain: f64, frames: u64) {
        let s = self.peers.entry(k).or_default();
        s.gain += gain;
        s.kframes += frames as f64 / 1000.0;
        s.replays += 1;
        s.total_gain += gain;
        s.total_frames += frames;
    }

    fn shape_rate(&self, s: &Stat) -> (f64, f64) {
        (self.p.prior_gain + s.boost + s.gain, self.p.prior_kframes + s.kframes)
    }

    /// Posterior mean gain per kiloframe.
    pub fn mean(&self, k: &K) -> f64 {
        let s = self.peers.get(k).cloned().unwrap_or_default();
        let (a, b) = self.shape_rate(&s);
        a / b
    }

    pub fn proven(&self, k: &K) -> bool {
        self.peers.get(k).is_some_and(|s| s.kframes >= self.p.proven_kframes)
    }

    fn best_mean(&self) -> f64 {
        self.peers.keys().filter(|k| self.proven(k)).map(|k| self.mean(k)).fold(0.0, f64::max)
    }

    pub fn tuned_out(&self, k: &K) -> bool {
        self.proven(k) && self.mean(k) < self.p.out_frac * self.best_mean()
    }

    /// Which of `candidates` (peers with something pending) to fetch from next.
    pub fn pick(&self, candidates: &[K], rng: &mut impl Rng) -> Option<K> {
        let live: Vec<&K> = candidates.iter().filter(|k| !self.tuned_out(k)).collect();
        let (new, old): (Vec<&K>, Vec<&K>) = live.into_iter().partition(|k| !self.proven(k));
        let pool = match (new.is_empty(), old.is_empty()) {
            (true, true) => return None,
            (false, true) => new,
            (true, false) => old,
            _ if rng.random_bool(self.p.explore) => new,
            _ => old,
        };
        pool.into_iter()
            .map(|k| {
                let (a, b) = self.shape_rate(&self.peers.get(k).cloned().unwrap_or_default());
                (Gamma::new(a, 1.0 / b).unwrap().sample(rng), k)
            })
            .max_by(|x, y| x.0.total_cmp(&y.0))
            .map(|(_, k)| k.clone())
    }

    /// How long until we ask `k` for its feed again (None: tuned out).
    pub fn poll_interval(&self, k: &K) -> Option<Duration> {
        if self.tuned_out(k) {
            return None;
        }
        let best = self.best_mean().max(self.p.prior_gain / self.p.prior_kframes);
        let r = (self.mean(k) / best).clamp(0.0, 1.0);
        let (lo, hi) = (self.p.poll_min.as_secs_f64(), self.p.poll_max.as_secs_f64());
        Some(Duration::from_secs_f64(hi - (hi - lo) * r))
    }

    /// The best `n` measured peers, best first.
    pub fn top(&self, n: usize) -> Vec<K> {
        let mut v: Vec<(f64, &K)> = self.peers.keys().filter(|k| self.proven(k)).map(|k| (self.mean(k), k)).collect();
        v.sort_by(|a, b| b.0.total_cmp(&a.0));
        v.into_iter().take(n).map(|(_, k)| k.clone()).collect()
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use rand::SeedableRng;
    use rand::rngs::SmallRng;

    /// A peer whose replays help gets most fetches; one that never helps
    /// (other game, other route, spam) gets tuned out; fresh identities never
    /// get more than the explore share.
    #[test]
    fn tunes_in_good_and_out_bad() {
        let mut s = Scorer::new(Params::default());
        let mut rng = SmallRng::seed_from_u64(1);
        let (good, bad) = (0u32, 1u32);
        for _ in 0..30 {
            s.observe(good, 8.0, 3000);
            s.observe(bad, 0.0, 3000);
        }
        assert!(s.tuned_out(&bad) && !s.tuned_out(&good));
        assert!(s.poll_interval(&good).unwrap() < Duration::from_secs(6));
        assert_eq!(s.poll_interval(&bad), None);
        let sybils: Vec<u32> = (100..1100).collect();
        let mut cands = vec![good, bad];
        cands.extend(&sybils);
        let picks: Vec<u32> = (0..2000).map(|_| s.pick(&cands, &mut rng).unwrap()).collect();
        let to_good = picks.iter().filter(|&&k| k == good).count() as f64 / 2000.0;
        assert!(!picks.contains(&bad));
        assert!((0.75..0.85).contains(&to_good), "good peer got {to_good}");
    }

    /// Decay forgives: a tuned-out peer is back in the pool after a while.
    #[test]
    fn decay_forgives() {
        let mut s = Scorer::new(Params::default());
        for _ in 0..30 {
            s.observe(0u32, 8.0, 3000);
            s.observe(1u32, 0.0, 3000);
        }
        assert!(s.tuned_out(&1));
        s.decay(Duration::from_secs(3 * 3600));
        assert!(!s.tuned_out(&1));
    }
}
