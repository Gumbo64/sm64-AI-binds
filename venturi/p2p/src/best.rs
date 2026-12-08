//! Best and refresh replays: what a peer's feed cannot carry.
//!
//! - **Best**: once per connection, each side asks the other for its best
//!   completion and furthest replay (`Req::Best`), because a run loaded at
//!   startup is never news in a feed. A claim is a hint: the replay is played
//!   through our own archive (in slices, `bridge::play_side`), charged to its
//!   sender. Bounds: one in flight, one per unproven peer per hour, hashes
//!   remembered, entries that cannot beat ours skipped without a download.
//! - **Refresh**: every `--refresh-every` a peer announces one off-route
//!   bucket's replay and re-announces its best completion (an entry only: a
//!   receiver that knows the hash or has as good a completion drops it). A
//!   refresh makes no claim to be news and is never scored: one per author per
//!   interval, all within one small fixed frame budget.
//!
//! This file holds the pure parts (limits, skip rules, the disk cache); the
//! network side is in `node`.

use std::collections::HashMap;
use std::hash::Hash as StdHash;
use std::path::Path;
use std::sync::Arc;
use std::time::{Duration, Instant};

use anyhow::{Result, ensure};
use serde::{Deserialize, Serialize};

use crate::bridge::LocalView;
use crate::wire::{self, Entry, Hash, KIND_COMPLETION, KIND_FRONTIER};
#[cfg(test)]
use crate::wire::KIND_REFRESH;

/// Refreshes together may cost this share of our own frames (plus a warmup).
pub const REFRESH_SHARE: f64 = 0.03;
pub const REFRESH_WARMUP: u64 = 3_000;
/// An unproven peer may have one best replay of us this often.
pub const UNPROVEN_EVERY: Duration = Duration::from_secs(3600);
/// A peer is asked for its best again (after a reconnect) at most this often.
pub const ASK_EVERY: Duration = Duration::from_secs(600);
/// A peer may ask us for our best this often.
pub const SERVE_EVERY: Duration = Duration::from_secs(20);

/// Whether an entry could beat what we have, judged only by what the entry
/// carries. A lie here costs one fetch (and what playing it costs).
pub fn worth_fetching(v: &LocalView, e: &Entry) -> bool {
    match e.kind {
        KIND_COMPLETION => v.completion.is_none_or(|f| e.frames < f),
        KIND_FRONTIER => v.frontier.is_none_or(|(r, f)| e.rank > r || (e.rank == r && e.frames < f)),
        // A refresh is an off-route branch: nothing in its fields rules it out
        // (only a hash we know does, which the caller checks).
        _ => true,
    }
}

/// One event per key per `gap`.
pub struct Gate<K> {
    last: HashMap<K, Instant>,
    gap: Duration,
    cap: usize,
}

impl<K: StdHash + Eq + Clone> Gate<K> {
    pub fn new(gap: Duration, cap: usize) -> Self {
        Gate { last: HashMap::new(), gap, cap }
    }

    /// Whether `k` may go now; if so, records it.
    pub fn allow(&mut self, k: &K, now: Instant) -> bool {
        if self.last.get(k).is_some_and(|t| now.duration_since(*t) < self.gap) {
            return false;
        }
        if self.last.len() >= self.cap {
            let gap = self.gap;
            self.last.retain(|_, t| now.duration_since(*t) < gap);
            if self.last.len() >= self.cap {
                return false;
            }
        }
        self.last.insert(k.clone(), now);
        true
    }
}

/// The shared frame budget of refresh replays.
#[derive(Default, Debug)]
pub struct Budget {
    pub used: u64,
}

impl Budget {
    pub fn allows(&self, own_frames: u64) -> bool {
        (self.used as f64) < REFRESH_SHARE * own_frames as f64 + REFRESH_WARMUP as f64
    }
}

/// What the node serves for one slot: a signed entry and the packed replay.
#[derive(Clone)]
pub struct Slot {
    pub hash: Hash,
    /// Its length: for a completion, the frame of the Grand Star.
    pub frames: u32,
    pub signed: Arc<Vec<u8>>,
    pub z: Arc<Vec<u8>>,
}

const MAGIC: u32 = 0x6f73_6231; // "osb1"

#[derive(Serialize, Deserialize)]
struct CacheFile {
    magic: u32,
    key: String,
    slots: Vec<(Vec<u8>, Vec<u8>)>,
}

/// The cache file for `key` (ROM version and atlas hash) in a run directory.
pub fn cache_path(dir: &Path, key: &str) -> std::path::PathBuf {
    let safe: String = key.chars().filter(|c| c.is_ascii_alphanumeric() || *c == '-' || *c == '_').collect();
    dir.join(format!("p2p_best_{safe}.bin"))
}

/// Writes the slots (signed entry, packed replay) atomically.
pub fn save_cache(dir: &Path, key: &str, slots: &[Slot]) -> Result<()> {
    std::fs::create_dir_all(dir)?;
    let f = CacheFile { magic: MAGIC, key: key.into(), slots: slots.iter().map(|s| ((*s.signed).clone(), (*s.z).clone())).collect() };
    let path = cache_path(dir, key);
    let tmp = path.with_extension(format!("tmp{:x}", rand::random::<u32>()));
    let r = std::fs::write(&tmp, postcard::to_stdvec(&f)?).and_then(|_| std::fs::rename(&tmp, &path));
    if r.is_err() {
        let _ = std::fs::remove_file(&tmp);
    }
    Ok(r?)
}

/// The cache's slots that are well formed (signature, hash, length): not yet
/// trusted; the search plays them before anything is served.
pub fn load_cache(dir: &Path, key: &str, max_frames: u32) -> Vec<(Entry, Slot)> {
    let Ok(bytes) = std::fs::read(cache_path(dir, key)) else { return Vec::new() };
    let Ok(f) = postcard::from_bytes::<CacheFile>(&bytes) else { return Vec::new() };
    if f.magic != MAGIC || f.key != key {
        return Vec::new();
    }
    let mut out = Vec::new();
    for (signed, z) in f.slots.into_iter().take(2) {
        let ok = (|| -> Result<Entry> {
            let (_, a) = wire::verify(&signed)?;
            let pads = wire::unpack(&a.entry.hash, &z, max_frames)?;
            ensure!(pads.len() == a.entry.frames as usize, "length");
            Ok(a.entry)
        })();
        if let Ok(e) = ok {
            out.push((e.clone(), Slot { hash: e.hash, frames: e.frames, signed: Arc::new(signed), z: Arc::new(z) }));
        }
    }
    out
}

/// Whether a replay of `frames` frames of `kind` may take a slot that holds `held`.
/// A completion is replaced only by a faster completion (a run that stops short is a
/// frontier and never takes the place of one); a frontier by anything of its kind.
pub fn may_replace(kind: u8, held: Option<&Slot>, frames: u32, hash: &Hash) -> bool {
    match held {
        None => true,
        Some(h) if &h.hash == hash => false,
        Some(h) => kind != KIND_COMPLETION || frames < h.frames,
    }
}

/// Best entries are `KIND_COMPLETION` or `KIND_FRONTIER` (a replay passed on
/// from its author keeps the kind the author signed, so either fits a slot).
pub fn is_best_kind(k: u8) -> bool {
    k == KIND_COMPLETION || k == KIND_FRONTIER
}

#[cfg(test)]
mod tests {
    use super::*;
    use iroh::SecretKey;
    use sm64_binds::GamePad;

    fn e(kind: u8, frames: u32, rank: u64) -> Entry {
        Entry { kind, frames, rank, ..Default::default() }
    }

    #[test]
    fn skip_rules_use_only_the_entry_fields() {
        let mut v = LocalView::default();
        assert!(worth_fetching(&v, &e(KIND_COMPLETION, 100_000, 0)), "nothing yet: anything is worth a look");
        v.completion = Some(134_000);
        assert!(!worth_fetching(&v, &e(KIND_COMPLETION, 134_000, 0)), "equal");
        assert!(!worth_fetching(&v, &e(KIND_COMPLETION, 135_000, 0)), "slower");
        assert!(worth_fetching(&v, &e(KIND_COMPLETION, 133_999, 0)), "faster");
        v.frontier = Some((500, 10_000));
        assert!(!worth_fetching(&v, &e(KIND_FRONTIER, 9_000, 499)), "less far, however fast");
        assert!(worth_fetching(&v, &e(KIND_FRONTIER, 20_000, 501)), "further");
        assert!(worth_fetching(&v, &e(KIND_FRONTIER, 9_999, 500)), "as far, faster");
        assert!(!worth_fetching(&v, &e(KIND_FRONTIER, 10_000, 500)), "as far, as fast");
        assert!(worth_fetching(&v, &e(KIND_REFRESH, 800, 0)), "a branch: only its hash can rule it out");
    }

    #[test]
    fn a_completion_slot_is_only_replaced_by_a_faster_completion() {
        let slot = |h: u8, frames| Slot { hash: [h; 32], frames, signed: Arc::new(vec![]), z: Arc::new(vec![]) };
        let held = slot(1, 134_755);
        assert!(may_replace(KIND_COMPLETION, None, 140_000, &[2; 32]));
        assert!(!may_replace(KIND_COMPLETION, Some(&held), 133_635, &[1; 32]), "the same replay");
        assert!(!may_replace(KIND_COMPLETION, Some(&held), 134_755, &[2; 32]), "equal");
        assert!(!may_replace(KIND_COMPLETION, Some(&held), 135_927, &[2; 32]), "slower");
        assert!(may_replace(KIND_COMPLETION, Some(&held), 134_700, &[2; 32]), "faster");
        assert!(may_replace(KIND_FRONTIER, Some(&held), 20_000, &[3; 32]), "a frontier moves freely");
    }

    #[test]
    fn gates_allow_one_per_key_per_gap() {
        let mut g: Gate<u8> = Gate::new(Duration::from_secs(10), 4);
        let t = Instant::now();
        assert!(g.allow(&1, t));
        assert!(!g.allow(&1, t + Duration::from_secs(9)));
        assert!(g.allow(&2, t));
        assert!(g.allow(&1, t + Duration::from_secs(10)));
        // The table is bounded: when full of live keys, new keys wait.
        let mut g: Gate<u8> = Gate::new(Duration::from_secs(10), 2);
        assert!(g.allow(&1, t) && g.allow(&2, t) && !g.allow(&3, t));
        assert!(g.allow(&3, t + Duration::from_secs(11)));
    }

    #[test]
    fn unproven_peers_get_one_best_fetch_per_hour() {
        let mut g: Gate<u8> = Gate::new(UNPROVEN_EVERY, 100);
        let t = Instant::now();
        assert!(g.allow(&1, t));
        assert!(!g.allow(&1, t + Duration::from_secs(3599)));
        assert!(g.allow(&1, t + UNPROVEN_EVERY));
    }

    #[test]
    fn refresh_budget_is_a_small_fixed_share() {
        let mut b = Budget::default();
        assert!(b.allows(0), "the warmup");
        b.used = REFRESH_WARMUP;
        assert!(!b.allows(0));
        assert!(b.allows(1_000_000), "grows with our own frames");
        b.used = (REFRESH_SHARE * 1_000_000.0) as u64 + REFRESH_WARMUP;
        assert!(!b.allows(1_000_000));
    }

    #[test]
    fn cache_round_trips_and_is_keyed() {
        let dir = std::env::temp_dir().join(format!("venturi-bestcache-{}", std::process::id()));
        let _ = std::fs::remove_dir_all(&dir);
        let key = SecretKey::generate();
        let pads: Vec<GamePad> = (0..300).map(|i| GamePad::new(i as u16, 1, 2)).collect();
        let (hash, z) = wire::pack(&pads);
        let entry = Entry { hash, frames: 300, kind: KIND_COMPLETION, rank: 9, ..Default::default() };
        let signed = wire::sign(&key, &wire::Announce { addr: iroh::EndpointAddr::new(key.public()), entry: entry.clone(), nonce: 1 }).unwrap();
        let slot = Slot { hash, frames: 300, signed: Arc::new(signed), z: Arc::new(z) };
        save_cache(&dir, "jp-abc123", std::slice::from_ref(&slot)).unwrap();
        let got = load_cache(&dir, "jp-abc123", 1000);
        assert_eq!(got.len(), 1);
        assert_eq!(got[0].0, entry);
        // Another ROM version or atlas: a different file, nothing found.
        assert!(load_cache(&dir, "us-abc123", 1000).is_empty());
        assert!(load_cache(&dir, "jp-other", 1000).is_empty());
        // Over the frame limit, or damaged: dropped.
        assert!(load_cache(&dir, "jp-abc123", 299).is_empty());
        let p = cache_path(&dir, "jp-abc123");
        let mut b = std::fs::read(&p).unwrap();
        let n = b.len();
        b[n - 5] ^= 0xff;
        std::fs::write(&p, b).unwrap();
        assert!(load_cache(&dir, "jp-abc123", 1000).is_empty(), "a changed replay no longer matches its hash");
        std::fs::remove_dir_all(&dir).unwrap();
    }
}
