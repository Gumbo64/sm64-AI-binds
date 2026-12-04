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

impl Delta {
    pub fn add(&mut self, o: &Delta) {
        self.added += o.added;
        self.added_raw += o.added_raw;
        self.improved += o.improved;
        self.saved += o.saved;
        self.reached += o.reached;
        self.ms_saved += o.ms_saved;
    }
}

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
    /// Share of foreign frames that may go to peers not yet measured (the
    /// node enforces it in frames; see `node`).
    pub explore: f64,
    /// Decayed kiloframes after which a peer counts as measured.
    pub proven_kframes: f64,
    /// Measured peers below this fraction of the best peer's mean are tuned out.
    pub out_frac: f64,
    /// A measured peer is only fetched from when its sampled rate is at least
    /// this fraction of our own search's rate: otherwise our own search makes
    /// better use of those frames.
    pub vs_own: f64,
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
            proven_kframes: 5.0,
            out_frac: 0.05,
            vs_own: 0.5,
            poll_min: Duration::from_secs(5),
            poll_max: Duration::from_secs(60),
            prior_gain: 1.0,
            prior_kframes: 1.0,
        }
    }
}

impl Params {
    /// Clamps settings that would make the maths panic or meaningless.
    pub fn sane(mut self) -> Params {
        self.explore = self.explore.clamp(0.0, 1.0);
        self.half_life = self.half_life.max(Duration::from_secs(1));
        self.prior_gain = self.prior_gain.max(1e-3);
        self.prior_kframes = self.prior_kframes.max(1e-3);
        self.poll_max = self.poll_max.max(self.poll_min);
        self
    }
}

#[derive(Clone, Debug, Default)]
pub struct Stat {
    /// Decayed sums.
    pub gain: f64,
    pub kframes: f64,
    /// Lifetime totals, for the status line.
    pub replays: u64,
    pub fails: u64,
    pub total_gain: f64,
    pub total_frames: u64,
    /// Extra prior gain (a referral from a peer we rate).
    pub boost: f64,
}

pub struct Scorer<K> {
    pub p: Params,
    pub peers: HashMap<K, Stat>,
    /// The best measured peer's mean, kept current by `observe` and `decay`.
    best: f64,
}

impl<K: Hash + Eq + Clone> Scorer<K> {
    pub fn new(p: Params) -> Self {
        Scorer { p: p.sane(), peers: HashMap::new(), best: 0.0 }
    }

    pub fn add(&mut self, k: K, boost: f64) {
        let s = self.peers.entry(k).or_default();
        s.boost = s.boost.max(boost);
    }

    pub fn remove(&mut self, k: &K) {
        self.peers.remove(k);
        self.refresh();
    }

    fn refresh(&mut self) {
        self.best = self.peers.values().filter(|s| s.kframes >= self.p.proven_kframes).map(|s| self.mean_of(s)).fold(0.0, f64::max);
    }

    /// Ages every peer's sums by `dt`.
    pub fn decay(&mut self, dt: Duration) {
        let f = 0.5f64.powf(dt.as_secs_f64() / self.p.half_life.as_secs_f64());
        for s in self.peers.values_mut() {
            s.gain *= f;
            s.kframes *= f;
            s.boost *= f;
        }
        self.refresh();
    }

    /// `gain` for `frames` of our emulation (a failed fetch is a gain of 0
    /// for what it would have cost, so a peer that never delivers is measured
    /// and tuned out like one whose replays are useless).
    pub fn observe(&mut self, k: K, gain: f64, frames: u64) {
        let s = self.peers.entry(k).or_default();
        s.gain += gain.max(0.0);
        s.kframes += frames as f64 / 1000.0;
        s.replays += 1;
        s.total_gain += gain;
        s.total_frames += frames;
        self.refresh();
    }

    pub fn fail(&mut self, k: K, frames: u64) {
        self.peers.entry(k.clone()).or_default().fails += 1;
        self.observe(k, 0.0, frames);
    }

    fn shape_rate(&self, s: &Stat) -> (f64, f64) {
        (self.p.prior_gain + s.boost + s.gain, self.p.prior_kframes + s.kframes)
    }

    fn mean_of(&self, s: &Stat) -> f64 {
        let (a, b) = self.shape_rate(s);
        a / b
    }

    /// Posterior mean gain per kiloframe.
    pub fn mean(&self, k: &K) -> f64 {
        self.mean_of(&self.peers.get(k).cloned().unwrap_or_default())
    }

    pub fn proven(&self, k: &K) -> bool {
        self.peers.get(k).is_some_and(|s| s.kframes >= self.p.proven_kframes)
    }

    pub fn best_mean(&self) -> f64 {
        self.best
    }

    pub fn tuned_out(&self, k: &K) -> bool {
        self.proven(k) && self.mean(k) < self.p.out_frac * self.best
    }

    fn sample(&self, k: &K, rng: &mut impl Rng) -> f64 {
        let (a, b) = self.shape_rate(&self.peers.get(k).cloned().unwrap_or_default());
        Gamma::new(a, 1.0 / b).map_or(0.0, |g| g.sample(rng))
    }

    /// Which of `candidates` (peers with something pending) to fetch from
    /// next. A measured peer competes by a Thompson sample, which must clear
    /// `floor` (our own search's rate times `vs_own`); an unmeasured one only
    /// when `allow_new` (the node's explore frame share has room), and then
    /// with probability `explore` against a measured one.
    pub fn pick(&self, candidates: &[K], floor: f64, allow_new: bool, rng: &mut impl Rng) -> Option<K> {
        let best_of = |pool: Vec<&K>, rng: &mut _| -> Option<(f64, K)> {
            pool.into_iter().map(|k| (self.sample(k, rng), k.clone())).max_by(|x, y| x.0.total_cmp(&y.0))
        };
        let live = candidates.iter().filter(|k| !self.tuned_out(k));
        let (new, old): (Vec<&K>, Vec<&K>) = live.partition(|k| !self.proven(k));
        let old = best_of(old, rng).filter(|x| x.0 >= floor);
        let new = if allow_new { best_of(new, rng) } else { None };
        match (old, new) {
            (Some(_), Some(n)) if rng.random_bool(self.p.explore) => Some(n.1),
            (Some(o), _) => Some(o.1),
            (None, n) => n.map(|n| n.1),
        }
    }

    /// How long until we ask `k` for its feed again (None: tuned out). The
    /// best measured peer every `poll_min`, worse ones proportionally less
    /// often; an unmeasured one halfway.
    pub fn poll_interval(&self, k: &K) -> Option<Duration> {
        if self.tuned_out(k) {
            return None;
        }
        let (lo, hi) = (self.p.poll_min.as_secs_f64(), self.p.poll_max.as_secs_f64());
        let r = if self.proven(k) && self.best > 0.0 { (self.mean(k) / self.best).clamp(0.0, 1.0) } else { 0.5 };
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
        let picks: Vec<u32> = (0..2000).map(|_| s.pick(&cands, 0.0, true, &mut rng).unwrap()).collect();
        let to_good = picks.iter().filter(|&&k| k == good).count() as f64 / 2000.0;
        assert!(!picks.contains(&bad));
        assert!((0.75..0.85).contains(&to_good), "good peer got {to_good}");
        // With the explore share used up, sybils get nothing.
        assert!((0..200).all(|_| s.pick(&cands, 0.0, false, &mut rng) == Some(good)));
    }

    /// A measured peer is skipped when our own search does clearly better per
    /// frame; failing fetches measure a peer as useless.
    #[test]
    fn own_rate_bar_and_failures() {
        let mut s = Scorer::new(Params::default());
        let mut rng = SmallRng::seed_from_u64(2);
        for _ in 0..30 {
            s.observe(0u32, 3.0, 3000); // 1 per kf
        }
        assert_eq!(s.pick(&[0], 0.5, false, &mut rng), Some(0));
        assert_eq!(s.pick(&[0], 4.0, false, &mut rng), None);
        for _ in 0..10 {
            s.fail(1u32, 5000);
        }
        assert!(s.tuned_out(&1) || s.mean(&1) < 0.05);
        assert_eq!(s.peers[&1].fails, 10);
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
