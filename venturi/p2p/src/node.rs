//! The network side: an iroh endpoint running gossip and the venturi-p2p
//! protocol (see `wire`) and iroh-blobs, tasks that fetch, poll, publish and score, and the
//! channels to the search thread (see `bridge`).

use std::collections::{HashMap, HashSet, VecDeque};
use std::net::{Ipv4Addr, SocketAddrV4};
use std::sync::{Arc, Mutex};
use std::time::{Duration, Instant};

use anyhow::{Context, Result, anyhow, bail, ensure};
use futures_lite::StreamExt;
use iroh::address_lookup::memory::MemoryLookup;
use iroh::endpoint::{Connection, presets};
use iroh::protocol::{AcceptError, ProtocolHandler, Router};
use iroh::{Endpoint, EndpointAddr, EndpointId, RelayMode, SecretKey};
use iroh_blobs::BlobsProtocol;
use iroh_blobs::store::mem::{MemStore, Options as MemOptions};
use iroh_blobs::store::{GcConfig, ProtectCb, ProtectOutcome};
use iroh_gossip::{Event, Gossip, GossipSender, TopicId};
use rand::SeedableRng;
use rand::seq::SliceRandom;
use rand::rngs::SmallRng;
use tokio::sync::mpsc;

use crate::bridge::{BestOffer, Class, Feedback, Inbound, Round, View};
use crate::best::{self, Budget, Gate, Slot};
use crate::score::{Params, Scorer, Weights};
use crate::wire::{self, ALPN, Announce, Entry, Hash, KIND_COMPLETION, KIND_FRONTIER, KIND_NEW, KIND_REFRESH, Req, Resp};

#[derive(Clone, Debug)]
pub struct Config {
    /// Peers on different topics never meet; `--topic` is only a cold-start
    /// hint (same game, same goal), the scoring does the real matching.
    pub topic: String,
    /// Loopback/LAN only: no relays, no DNS address lookup.
    pub local: bool,
    pub port: u16,
    pub join: Vec<EndpointAddr>,
    pub key: SecretKey,
    pub score: Params,
    pub weights: Weights,
    /// Longest replay accepted from a measured peer, and from one not yet measured.
    pub max_frames: u32,
    pub probation_frames: u32,
    pub status_every: Duration,
    /// Log each replay played and its gain.
    pub verbose: bool,
    /// The bridge's foreign-frame budget (`bridge::Opts`), for the explore share.
    pub budget: f64,
    pub warmup: u64,
    /// Most inbound connections open at once (all protocols); more are closed
    /// right after the handshake.
    pub max_inbound: usize,
    /// Ask peers for their best replays and serve ours (`--no-best` turns both off).
    pub best: bool,
    /// Share one refresh this often, and accept one per author this often (zero: off).
    pub refresh_every: Duration,
    /// Where the served bests are kept between runs, and the key (ROM version
    /// and atlas hash) a cache file is good for.
    pub cache: Option<(std::path::PathBuf, String)>,
    /// Optional pinned host Ed25519 public key allowed to push signed live
    /// [`wire::AtlasUpdate`] hotfixes (`--trust-host`). None = ignore atlas updates.
    pub trust_host: Option<iroh::PublicKey>,
}

impl Default for Config {
    fn default() -> Self {
        Config {
            topic: "sm64-us".into(),
            local: false,
            port: 0,
            join: Vec::new(),
            key: SecretKey::generate(),
            score: Params::default(),
            weights: Weights::default(),
            max_frames: 200_000,
            probation_frames: 20_000,
            status_every: Duration::from_secs(15),
            verbose: true,
            budget: 0.15,
            warmup: 60_000,
            max_inbound: 512,
            best: true,
            refresh_every: Duration::from_secs(60),
            cache: None,
            trust_host: None,
        }
    }
}

/// A replay on offer: its author's signed announce and who else holds it.
struct Offer {
    entry: Entry,
    signed: Arc<Vec<u8>>,
    /// Peers that relayed it (they serve it too).
    holders: Vec<EndpointId>,
}

struct Peer {
    addr: Option<EndpointAddr>,
    /// Our position in its feed.
    last_seq: u64,
    /// Replays it authored that we may fetch.
    pending: VecDeque<Offer>,
    next_poll: Option<Instant>,
    polling: bool,
    /// Feed polls failed in a row (dropped after `MAX_POLL_FAILS`).
    poll_fails: u32,
    /// Most recent time we learned, heard from, or polled this peer.
    last_seen: Instant,
}

impl Peer {
    fn new(now: Instant) -> Self {
        Self {
            addr: None,
            last_seq: 0,
            pending: VecDeque::new(),
            next_poll: None,
            polling: false,
            poll_fails: 0,
            last_seen: now,
        }
    }
}

/// Bounded FIFO hash set so `State::seen` cannot grow without bound.
struct SeenSet {
    map: HashMap<Hash, u64>,
    order: VecDeque<(Hash, u64)>,
    next_id: u64,
    cap: usize,
}

impl SeenSet {
    fn new(cap: usize) -> Self {
        Self { map: HashMap::new(), order: VecDeque::new(), next_id: 0, cap }
    }

    fn contains(&self, h: &Hash) -> bool {
        self.map.contains_key(h)
    }

    fn insert(&mut self, h: Hash) -> bool {
        if self.map.contains_key(&h) {
            return false;
        }
        self.next_id = self.next_id.wrapping_add(1);
        let g = self.next_id;
        self.map.insert(h, g);
        self.order.push_back((h, g));
        while self.map.len() > self.cap {
            let Some((old, old_g)) = self.order.pop_front() else { break };
            if self.map.get(&old) == Some(&old_g) {
                self.map.remove(&old);
            }
        }
        if self.order.len() > self.cap.saturating_mul(2) {
            self.order.retain(|(k, g)| self.map.get(k) == Some(g));
        }
        true
    }

    fn remove(&mut self, h: &Hash) -> bool {
        self.map.remove(h).is_some()
    }
}

#[derive(Default, Debug, Clone, Copy)]
pub struct Stats {
    pub announces: u64,
    pub fetched: u64,
    /// Fetched from a peer that relayed it rather than from its author.
    pub via_relay: u64,
    pub fetch_failed: u64,
    pub published: u64,
    /// Others' replays we relay (they helped us, so they may help others).
    pub relayed: u64,
    pub served: u64,
    pub played: u64,
    pub frames_in: u64,
    pub gain: f64,
    /// Stages peers' replays reached first, and frames they reached stages sooner by.
    pub reached: u64,
    pub ms_saved: u64,
    /// Foreign frames spent on peers not yet measured.
    pub explore_frames: u64,
    /// Replays played as zone slices, and their gain.
    pub slices: u64,
    pub slice_gain: f64,
    /// Best: peers asked, entries received, skipped without a download,
    /// fetched, played, failed; over-probation feed offers sent this way.
    pub best_asked: u64,
    pub best_entries: u64,
    pub best_skipped: u64,
    pub best_fetched: u64,
    pub best_played: u64,
    pub best_failed: u64,
    pub best_over_probation: u64,
    pub best_served: u64,
    pub slots_built: u64,
    pub best_reannounced: u64,
    /// Refresh (off-route replays): sent, dropped without a download, fetched,
    /// played, those that added something, and the frames they cost.
    pub refresh_sent: u64,
    pub refresh_skipped: u64,
    pub refresh_fetched: u64,
    pub refresh_played: u64,
    pub refresh_helped: u64,
    pub refresh_frames: u64,
    /// Native Bao `ChunkRanges` partial tail fetches & raw bytes avoided over wire.
    pub bao_tail_hits: u64,
    pub bao_bytes_saved: u64,
    /// Host-signed Atlas hotfixes accepted.
    pub atlas_updates: u64,
}

/// Bounded O(1) cache of verified flat 256-frame (`FRAMES_PER_CHUNK`) Bao prefix
/// byte slices, PLUS intra-chunk pinned zone/area-entry checkpoints (`entry_at`)
/// stored inside the exact same chunk entry (`chunk_idx = entry_at / 256`,
/// `intra_offset = entry_at % 256`).
///
/// - Wire transfers (`iroh-blobs`) always fetch flat 256-frame Bao `ChunkRanges`
///   keyed by `(pf, blake3(raw[..pf*4]))`.
/// - Local zone-entry restores can ALSO match the exact pinned `entry_at` inside
///   that same 256-frame chunk (`0f` replay, skipping SM64's ~3.5ms level-load DMA!).
const MAX_PREFIX_CACHE: usize = 256;

#[derive(Clone)]
struct ChunkPrefixEntry {
    /// Raw 4-byte frames up to the flat 256-frame boundary (`pf * 4` bytes).
    raw: Arc<Vec<u8>>,
    /// Optional intra-chunk pinned zone-entry checkpoints inside `[pf..pf+256)`:
    /// `(exact_entry_at, exact_prefix_hash, intra_chunk_tail_bytes)`.
    zone_pins: Vec<(u32, Hash, Vec<u8>)>,
}

#[derive(Default)]
struct PrefixCache {
    map: HashMap<(u32, Hash), ChunkPrefixEntry>,
    /// Secondary O(1) index from exact pinned `(entry_at, exact_hash)` -> owning flat `(pf, ph)`.
    zone_index: HashMap<(u32, Hash), (u32, Hash)>,
    order: VecDeque<(u32, Hash)>,
}

impl PrefixCache {
    fn get(&self, pf: u32, ph: Hash) -> Option<Arc<Vec<u8>>> {
        self.map.get(&(pf, ph)).map(|e| e.raw.clone())
    }

    /// Resolves either an exact intra-chunk pinned zone-entry `(frame, hash)` (0f
    /// replay past level-load DMA!) OR a flat 256-frame Bao prefix `(pf, ph)`.
    #[allow(dead_code)]
    fn get_exact_or_flat(&self, frame: u32, hash: Hash) -> Option<Vec<u8>> {
        if let Some(flat) = self.map.get(&(frame, hash)) {
            return Some((*flat.raw).clone());
        }
        let parent_key = self.zone_index.get(&(frame, hash))?;
        let parent = self.map.get(parent_key)?;
        let (_, _, tail) = parent.zone_pins.iter().find(|(ef, eh, _)| *ef == frame && *eh == hash)?;
        let mut full = Vec::with_capacity(parent.raw.len() + tail.len());
        full.extend_from_slice(&parent.raw);
        full.extend_from_slice(tail);
        Some(full)
    }

    fn insert_from_raw(&mut self, raw: &[u8], entry_at: u32) {
        let (pf, ph) = wire::prefix_checkpoint(raw, entry_at);
        if pf == 0 {
            return;
        }
        let key = (pf, ph);
        let entry = self.map.entry(key).or_insert_with(|| {
            self.order.push_back(key);
            ChunkPrefixEntry {
                raw: Arc::new(raw[..pf as usize * 4].to_vec()),
                zone_pins: Vec::new(),
            }
        });
        // If `entry_at` sits strictly inside this 256-frame chunk (`pf < entry_at < pf + 256`),
        // pin the exact intra-chunk zone-entry bytes inside the SAME flat-256 chunk entry!
        let total_frames = (raw.len() / 4) as u32;
        if entry_at > pf && entry_at < pf + wire::FRAMES_PER_CHUNK && entry_at <= total_frames {
            let exact_hash = *blake3::hash(&raw[..entry_at as usize * 4]).as_bytes();
            if !entry.zone_pins.iter().any(|(ef, eh, _)| *ef == entry_at && *eh == exact_hash) {
                let tail = raw[pf as usize * 4..entry_at as usize * 4].to_vec();
                entry.zone_pins.push((entry_at, exact_hash, tail));
                self.zone_index.insert((entry_at, exact_hash), key);
            }
        }
        while self.order.len() > MAX_PREFIX_CACHE {
            if let Some(old) = self.order.pop_front()
                && let Some(evicted) = self.map.remove(&old)
            {
                for (ef, eh, _) in evicted.zone_pins {
                    self.zone_index.remove(&(ef, eh));
                }
            }
        }
    }
}

struct State {
    me: EndpointId,
    /// Our sequence: our own entries' `seq` and positions in our feed.
    seq: u64,
    /// Our feed: (position, hash, signed announce), our own replays and those
    /// we relay. Its replays are kept in the blob store; others are dropped.
    outbox: VecDeque<(u64, Hash, Arc<Vec<u8>>)>,
    /// Replays handed to the search, until its feedback says whether to relay them.
    inflight: HashMap<Hash, (Arc<Vec<u8>>, Vec<u8>)>,
    peers: HashMap<EndpointId, Peer>,
    scorer: Scorer<EndpointId>,
    /// Hashes fetched, being fetched, or our own.
    seen: SeenSet,
    last_decay: Instant,
    stats: Stats,
    /// Our own search's gain and kiloframes (decayed like the peers'), the
    /// bar peers' replays are measured against.
    own_gain: f64,
    own_kf: f64,
    /// Our own search's frames so far.
    own_frames: u64,
    /// Groups each peer's replays changed (variety), and all of them.
    touched: HashMap<EndpointId, HashSet<u16>>,
    touched_all: HashSet<u16>,
    cfg: Arc<Config>,
    view: View,
    best: BestState,
    /// Local verified 256-frame prefix cache for Bao tail range transfers.
    prefixes: PrefixCache,
    /// Latest signed host-only Atlas hotfix: `(update, signed_header, raw_json)`.
    atlas: Option<(wire::AtlasUpdate, Arc<Vec<u8>>, Arc<Vec<u8>>)>,
}

/// Best and refresh bookkeeping (see `best`).
struct BestState {
    /// What we serve: [completion, frontier].
    slots: [Option<Slot>; 2],
    /// Played Best replays from others (signed entry, packed replay), so ones
    /// our best comes from are served under their author's signature.
    origins: VecDeque<(Hash, Arc<Vec<u8>>, Arc<Vec<u8>>)>,
    /// Best replays to fetch, and since when one is being fetched or played.
    queue: VecDeque<(EndpointId, Offer)>,
    busy: Option<Instant>,
    refresh_queue: VecDeque<(EndpointId, Offer)>,
    refresh_busy: Option<Instant>,
    budget: Budget,
    ask: Gate<EndpointId>,
    serve: Gate<EndpointId>,
    unproven: Gate<EndpointId>,
    refresh_in: Gate<EndpointId>,
}

impl BestState {
    fn new(cfg: &Config) -> BestState {
        BestState {
            slots: [None, None],
            origins: VecDeque::new(),
            queue: VecDeque::new(),
            busy: None,
            refresh_queue: VecDeque::new(),
            refresh_busy: None,
            budget: Budget::default(),
            ask: Gate::new(best::ASK_EVERY, 4096),
            serve: Gate::new(best::SERVE_EVERY, 4096),
            unproven: Gate::new(best::UNPROVEN_EVERY, 4096),
            refresh_in: Gate::new(cfg.refresh_every.max(Duration::from_secs(1)), 4096),
        }
    }
}

/// A best replay in flight longer than this is given up on (the search may be gone).
const BEST_TIMEOUT: Duration = Duration::from_secs(600);
const MAX_BEST_QUEUE: usize = 8;
const MAX_REFRESH_QUEUE: usize = 4;

const OUTBOX: usize = 512;
const PENDING: usize = 64;
const MAX_PEERS: usize = 256;
const MAX_SEEN: usize = 50_000;
const MAX_FEED_ITEMS: usize = 32;
const MAX_REFER: usize = 3;
/// Feed polls running at once.
const MAX_POLLS: usize = 8;
/// The most a feed reply can be: 32 maximum-size announces, 3 referrals of up to
/// 16 addresses (about 1 KiB each), and framing.
pub const MAX_FEED_BYTES: usize = MAX_FEED_ITEMS * (wire::MAX_ANNOUNCE_BYTES + 8) + MAX_REFER * 1024 + 1024;
const FETCH_AHEAD: usize = 8;
const MAX_POLL_FAILS: u32 = 5;
/// Frames an unmeasured peer may cost before the explore share applies.
const EXPLORE_WARMUP: u64 = 20_000;
/// The least a fetch is charged (snapshots and diffs cost something even for
/// a tiny replay), and what a failed one is charged at least.
const MIN_CHARGE: u64 = 300;
/// The least gain a peer's replay must give us to be relayed (it must also
/// clear the rate a peer must clear to be fetched from).
const RELAY_MIN_GAIN: f64 = 2.0;
/// Providers tried for one replay (relayers first, in random order, then the author).
const MAX_PROVIDERS: usize = 3;

impl State {
    fn evict_peer(&mut self, id: &EndpointId) {
        self.peers.remove(id);
        self.scorer.remove(id);
        self.touched.remove(id);
    }

    /// Picks a peer to evict when at `MAX_PEERS`: tuned-out peers first, then
    /// peers with poll failures, then the lowest-scoring / oldest peer.
    fn pick_evict_victim(&self) -> Option<EndpointId> {
        let mut best: Option<(EndpointId, u8, std::cmp::Reverse<u32>, f64, Instant)> = None;
        for (&k, p) in &self.peers {
            let tier = if self.scorer.poll_interval(&k).is_none() {
                0
            } else if p.poll_fails > 0 {
                1
            } else {
                2
            };
            let mean = self.scorer.mean(&k);
            let cand = (tier, std::cmp::Reverse(p.poll_fails), mean, p.last_seen);
            let replace = match &best {
                None => true,
                Some((_, bt, bf, bm, bl)) => {
                    (cand.0, cand.1).cmp(&(*bt, *bf))
                        .then_with(|| cand.2.total_cmp(bm))
                        .then_with(|| cand.3.cmp(bl))
                        .is_lt()
                }
            };
            if replace {
                best = Some((k, cand.0, cand.1, cand.2, cand.3));
            }
        }
        best.map(|x| x.0)
    }

    /// Adds or updates a peer; `signed` addresses (the peer's own announce, a
    /// ticket) replace a known one, others only fill a gap. Returns
    /// `(is_new, admitted, evicted)`.
    fn learn(&mut self, id: EndpointId, addr: Option<EndpointAddr>, boost: f64, signed: bool) -> (bool, bool, Option<EndpointId>) {
        if id == self.me {
            return (false, false, None);
        }
        let now = Instant::now();
        let new = !self.peers.contains_key(&id);
        let mut evicted = None;
        if new && self.peers.len() >= MAX_PEERS {
            let Some(victim) = self.pick_evict_victim() else {
                return (false, false, None);
            };
            self.evict_peer(&victim);
            evicted = Some(victim);
        }
        let p = self.peers.entry(id).or_insert_with(|| Peer::new(now));
        p.last_seen = now;
        if addr.is_some() && (signed || p.addr.is_none()) {
            p.addr = addr;
        }
        if new {
            p.next_poll = Some(now);
            self.scorer.add(id, boost);
        }
        (new, true, evicted)
    }

    /// A replay authored by `id`, offered by `holder` if it was relayed.
    fn offer(&mut self, id: EndpointId, e: Entry, signed: Arc<Vec<u8>>, holder: Option<EndpointId>, max_frames: u32) {
        let holders: Vec<EndpointId> = holder.into_iter().filter(|h| *h != id && *h != self.me).collect();
        match e.kind {
            KIND_REFRESH => return self.offer_refresh(id, Offer { entry: e, signed, holders }),
            KIND_COMPLETION | KIND_FRONTIER => return self.offer_best(id, Offer { entry: e, signed, holders }),
            KIND_NEW => {}
            _ => return,
        }
        if e.frames == 0 || e.frames > max_frames || self.seen.contains(&e.hash) || self.scorer.tuned_out(&id) {
            return;
        }
        let Some(p) = self.peers.get_mut(&id) else { return };
        p.last_seen = Instant::now();
        let holders: Vec<EndpointId> = holder.into_iter().filter(|h| *h != id && *h != self.me).collect();
        if let Some(o) = p.pending.iter_mut().find(|x| x.entry.hash == e.hash) {
            for h in holders {
                if !o.holders.contains(&h) && o.holders.len() < 8 {
                    o.holders.push(h);
                }
            }
            return;
        }
        if p.pending.len() >= PENDING {
            p.pending.pop_front();
        }
        p.pending.push_back(Offer { entry: e, signed, holders });
    }

    /// A best entry (from a Best reply, the feed or gossip): queued for the
    /// one-in-flight worker unless it is known, tuned out, over the limit or
    /// (by its own fields) cannot beat what we have. A lie costs one fetch.
    fn offer_best(&mut self, id: EndpointId, o: Offer) {
        let e = &o.entry;
        let ok = self.cfg.best
            && id != self.me
            && e.frames > 0
            && e.frames <= self.cfg.max_frames
            && !self.seen.contains(&e.hash)
            && !self.scorer.tuned_out(&id)
            && self.peers.contains_key(&id)
            && (!best::is_best_kind(e.kind) || best::worth_fetching(&self.view.lock().unwrap(), e))
            && !self.best.queue.iter().any(|(_, x)| x.entry.hash == e.hash);
        if !ok {
            self.stats.best_skipped += 1;
            return;
        }
        if self.best.queue.len() >= MAX_BEST_QUEUE {
            self.best.queue.pop_front();
        }
        self.best.queue.push_back((id, o));
    }

    /// A refresh: at most one per author per interval, all within one small
    /// frame budget; dropped here, before any download, when known or over.
    fn offer_refresh(&mut self, id: EndpointId, o: Offer) {
        let e = &o.entry;
        let ok = !self.cfg.refresh_every.is_zero()
            && id != self.me
            && e.frames > 0
            && e.frames <= self.cfg.max_frames
            && !self.seen.contains(&e.hash)
            && !self.scorer.tuned_out(&id)
            && self.peers.contains_key(&id)
            && self.best.budget.allows(self.own_frames)
            && self.best.refresh_queue.len() < MAX_REFRESH_QUEUE
            && self.best.refresh_in.allow(&id, Instant::now());
        if !ok {
            self.stats.refresh_skipped += 1;
            return;
        }
        self.best.refresh_queue.push_back((id, o));
    }

    /// Adds a signed announce to our feed (its replay must be in the store).
    fn push_outbox(&mut self, hash: Hash, signed: Arc<Vec<u8>>) {
        self.seq += 1;
        self.outbox.retain(|o| o.1 != hash);
        self.outbox.push_back((self.seq, hash, signed));
        if self.outbox.len() > OUTBOX {
            self.outbox.pop_front();
        }
    }

    fn decay(&mut self) {
        let dt = self.last_decay.elapsed();
        self.last_decay = Instant::now();
        self.scorer.decay(dt);
        let f = 0.5f64.powf(dt.as_secs_f64() / self.scorer.p.half_life.as_secs_f64());
        self.own_gain *= f;
        self.own_kf *= f;
    }

    /// Our own gain per kiloframe (0 until a few thousand frames are measured).
    fn own_rate(&self) -> f64 {
        if self.own_kf < 5.0 { 0.0 } else { self.own_gain / self.own_kf }
    }

    /// Room for another replay from an unmeasured peer.
    /// Unmeasured peers may take `explore` of the foreign-frame budget (which
    /// grows with our own search's frames, as the bridge's does): however
    /// many fresh identities turn up, they share that slice.
    fn explore_room(&self, cfg: &Config) -> bool {
        let budget = cfg.budget * self.own_frames as f64 + cfg.warmup as f64;
        (self.stats.explore_frames as f64) < self.scorer.p.explore * budget + EXPLORE_WARMUP as f64
    }
}

#[derive(Clone)]
struct Shared {
    st: Arc<Mutex<State>>,
    ep: Endpoint,
    lookup: MemoryLookup,
    cfg: Arc<Config>,
    /// One open connection per peer and protocol, reused across requests.
    conns: Arc<Mutex<HashMap<(EndpointId, &'static [u8]), Connection>>>,
    /// Replays we serve: our own and those we relay.
    store: MemStore,
}

impl std::fmt::Debug for Shared {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        f.write_str("venturi-p2p")
    }
}

impl Shared {
    fn lock(&self) -> std::sync::MutexGuard<'_, State> {
        self.st.lock().unwrap()
    }

    fn learn(&self, id: EndpointId, addr: Option<EndpointAddr>, boost: f64, signed: bool) -> bool {
        let (new, admitted, evicted) = self.lock().learn(id, addr.clone(), boost, signed);
        if let Some(old) = evicted {
            self.forget(&old);
        }
        if admitted
            && let Some(a) = addr
            && a.id != self.ep.id()
            && (signed || new)
        {
            self.lookup.add_endpoint_info(a);
        }
        new
    }

    /// The peer's open connection on `alpn`, or a new one.
    async fn conn(&self, id: EndpointId, alpn: &'static [u8]) -> Result<Connection> {
        if let Some(c) = self.conns.lock().unwrap().get(&(id, alpn))
            && c.close_reason().is_none()
        {
            return Ok(c.clone());
        }
        let addr = self.lock().peers.get(&id).and_then(|p| p.addr.clone()).unwrap_or_else(|| EndpointAddr::new(id));
        let c = self.ep.connect(addr, alpn).await?;
        self.conns.lock().unwrap().insert((id, alpn), c.clone());
        Ok(c)
    }

    /// Runs `f` on the peer's connection; a stale cached connection is
    /// replaced and `f` tried once more. 10 s in all.
    async fn with_conn<T, F>(&self, id: EndpointId, alpn: &'static [u8], f: impl Fn(Connection) -> F) -> Result<T>
    where
        F: Future<Output = Result<T>>,
    {
        let once = async || {
            let conn = self.conn(id, alpn).await?;
            let r = f(conn).await;
            if r.is_err() {
                self.conns.lock().unwrap().remove(&(id, alpn));
            }
            r
        };
        let fut = async {
            match once().await {
                Ok(r) => Ok(r),
                Err(_) => once().await,
            }
        };
        match tokio::time::timeout(Duration::from_secs(10), fut).await {
            Ok(r) => r,
            Err(_) => {
                self.conns.lock().unwrap().remove(&(id, alpn));
                Err(anyhow!("timed out"))
            }
        }
    }

    /// One request on its own stream of the peer's connection.
    async fn request(&self, id: EndpointId, req: &Req) -> Result<Resp> {
        let req = postcard::to_stdvec(req)?;
        self.with_conn(id, ALPN, |conn| {
            let req = req.clone();
            async move {
                let (mut send, mut recv) = conn.open_bi().await?;
                send.write_all(&req).await?;
                send.finish()?;
                let bytes = recv.read_to_end(MAX_FEED_BYTES).await?;
                Ok(postcard::from_bytes(&bytes)?)
            }
        })
        .await
    }

    /// A replay from a peer that holds it (iroh-blobs, verified against the
    /// hash as it streams), refused before download if over `max` bytes.
    async fn get_blob(&self, id: EndpointId, hash: Hash, max: u64) -> Result<Vec<u8>> {
        use iroh_blobs::get::fsm;
        self.with_conn(id, iroh_blobs::ALPN, |conn| async move {
            let req = iroh_blobs::protocol::GetRequest::blob(iroh_blobs::Hash::from_bytes(hash));
            let connected = fsm::start(conn, req, Default::default()).next().await?;
            let fsm::ConnectedNext::StartRoot(root) = connected.next().await? else { bail!("no root") };
            let (content, size) = root.next().next().await?;
            ensure!(size <= max, "replay of {size} bytes (limit {max})");
            let (end, z) = content.concatenate_into_vec().await?;
            let fsm::EndBlobNext::Closing(closing) = end.next() else { bail!("more than one blob") };
            closing.next().await?;
            Ok(z)
        })
        .await
    }

    /// Native Bao `ChunkRanges` partial tail download: fetches ONLY chunks
    /// `start_chunk..` (each chunk = 1,024 bytes = 256 SM64 frames) plus Bao
    /// Merkle proof verified against `hash` as it streams.
    async fn get_blob_tail(&self, id: EndpointId, hash: Hash, start_chunk: u64, expected_total_bytes: u64) -> Result<Vec<u8>> {
        use iroh_blobs::get::fsm;
        use iroh_blobs::protocol::{ChunkRanges, ChunkRangesExt, GetRequest};
        self.with_conn(id, iroh_blobs::ALPN, |conn| async move {
            let req = GetRequest::blob_ranges(
                iroh_blobs::Hash::from_bytes(hash),
                ChunkRanges::chunks(start_chunk..),
            );
            let connected = fsm::start(conn, req, Default::default()).next().await?;
            let fsm::ConnectedNext::StartRoot(root) = connected.next().await? else { bail!("no root") };
            let (content, size) = root.next().next().await?;
            ensure!(size == expected_total_bytes, "tail blob size {size} != expected {expected_total_bytes}");
            let start_byte = start_chunk * (wire::FRAMES_PER_CHUNK as u64 * 4);
            ensure!(start_byte < size, "tail start_byte {start_byte} >= size {size}");
            let (end, tail) = content.concatenate_into_vec().await?;
            let fsm::EndBlobNext::Closing(closing) = end.next() else { bail!("more than one blob") };
            closing.next().await?;
            ensure!(tail.len() as u64 == size - start_byte, "tail len {} != {}", tail.len(), size - start_byte);
            Ok(tail)
        })
        .await
    }

    /// Puts a replay in the store and our feed, indexing its 256-frame prefix checkpoint.
    async fn hold(&self, hash: Hash, z: Vec<u8>, signed: Arc<Vec<u8>>) -> Result<()> {
        // The temp tag keeps it until it is in the outbox, which then keeps it
        // (see the GC's protect callback).
        let entry_at = wire::verify(&signed).map(|(_, a)| a.entry.entry_at).unwrap_or(0);
        self.lock().prefixes.insert_from_raw(&z, entry_at);
        let tag = self.store.add_bytes(z).temp_tag().await?;
        ensure!(tag.hash().as_bytes() == &hash, "stored under another hash");
        self.lock().push_outbox(hash, signed);
        drop(tag);
        Ok(())
    }

    /// A replay from the first of `providers` that has it, checked against its hash and length.
    /// Uses native Bao `ChunkRanges` tail transfer when we already hold `e.prefix_hash` locally!
    async fn fetch_replay(&self, providers: &[EndpointId], e: &Entry, limit: u32) -> Result<(Vec<sm64_binds::GamePad>, Vec<u8>)> {
        let cap = e.frames.min(limit);
        ensure!(e.frames <= limit, "replay of {} frames (limit {limit})", e.frames);
        let cached_prefix = if e.prefix_frames > 0
            && e.prefix_frames < e.frames
            && e.prefix_frames % wire::FRAMES_PER_CHUNK == 0
        {
            self.lock().prefixes.get(e.prefix_frames, e.prefix_hash)
        } else {
            None
        };
        let mut r = Err(anyhow!("no providers"));
        for &p in providers {
            if let Some(ref pfx) = cached_prefix {
                let start_chunk = (e.prefix_frames / wire::FRAMES_PER_CHUNK) as u64;
                let total_bytes = wire::max_packed(e.frames);
                if let Ok(tail) = self.get_blob_tail(p, e.hash, start_chunk, total_bytes).await {
                    let mut full = Vec::with_capacity(pfx.len() + tail.len());
                    full.extend_from_slice(pfx);
                    full.extend_from_slice(&tail);
                    if let Ok(pads) = wire::unpack(&e.hash, &full, cap)
                        && pads.len() == e.frames as usize
                    {
                        let mut st = self.lock();
                        st.stats.bao_tail_hits += 1;
                        st.stats.bao_bytes_saved += pfx.len() as u64;
                        st.prefixes.insert_from_raw(&full, e.entry_at);
                        return Ok((pads, full));
                    }
                }
            }
            r = self.get_blob(p, e.hash, wire::max_packed(cap)).await.and_then(|z| {
                let pads = wire::unpack(&e.hash, &z, cap)?;
                ensure!(pads.len() == e.frames as usize, "replay has {} frames (announced {})", pads.len(), e.frames);
                self.lock().prefixes.insert_from_raw(&z, e.entry_at);
                Ok((pads, z))
            });
            if r.is_ok() {
                break;
            }
        }
        r
    }

    /// Host-only: signs and publishes an Atlas JSON hotfix into the local `iroh-blobs`
    /// store so peers trusting this node's public key can fetch & hot-reload it.
    pub async fn publish_atlas(&self, json_bytes: Vec<u8>) -> Result<wire::AtlasUpdate> {
        ensure!(
            !json_bytes.is_empty() && json_bytes.len() <= wire::MAX_ATLAS_BYTES as usize,
            "atlas size {} out of bounds",
            json_bytes.len()
        );
        let hash: Hash = *blake3::hash(&json_bytes).as_bytes();
        let next_seq = self.lock().atlas.as_ref().map_or(1, |(u, _, _)| u.seq + 1);
        let update = wire::AtlasUpdate { seq: next_seq, hash, size: json_bytes.len() as u32 };
        let signed = Arc::new(wire::sign_atlas(self.ep.secret_key(), &update)?);
        let raw = Arc::new(json_bytes);
        let tag = self.store.add_bytes(raw.to_vec()).temp_tag().await?;
        ensure!(tag.hash().as_bytes() == &hash, "atlas stored under another hash");
        {
            let mut st = self.lock();
            st.atlas = Some((update.clone(), signed, raw));
        }
        drop(tag);
        Ok(update)
    }

    /// Peer-side: asks `id` for a host-signed Atlas hotfix; verifies signature
    /// strictly against `cfg.trust_host`, enforces monotone `seq`, and downloads
    /// & BLAKE3-verifies the JSON bytes over `iroh-blobs`.
    pub async fn fetch_atlas(&self, id: EndpointId) -> Result<Option<(wire::AtlasUpdate, Vec<u8>)>> {
        let Some(trusted) = self.cfg.trust_host else {
            return Ok(None);
        };
        let Resp::Atlas(Some(signed_bytes)) = self.request(id, &Req::Atlas).await? else {
            return Ok(None);
        };
        let update = wire::verify_atlas(&signed_bytes, &trusted)?;
        let cur_seq = self.lock().atlas.as_ref().map_or(0, |(u, _, _)| u.seq);
        if update.seq <= cur_seq {
            return Ok(None);
        }
        let json = self.get_blob(id, update.hash, update.size as u64).await?;
        ensure!(json.len() == update.size as usize, "atlas size mismatch");
        ensure!(blake3::hash(&json).as_bytes() == &update.hash, "atlas hash mismatch");
        let signed = Arc::new(signed_bytes);
        let raw = Arc::new(json.clone());
        let tag = self.store.add_bytes(json.clone()).temp_tag().await?;
        ensure!(tag.hash().as_bytes() == &update.hash, "atlas stored under another hash");
        {
            let mut st = self.lock();
            st.atlas = Some((update.clone(), signed, raw));
            st.stats.atlas_updates += 1;
        }
        drop(tag);
        Ok(Some((update, json)))
    }

    /// Asks `id` for its best replays and queues what could beat ours.
    async fn ask_best(&self, id: EndpointId) -> Result<()> {
        let resp = self.request(id, &Req::Best).await?;
        let Resp::Best { completion, frontier } = resp else { return Ok(()) };
        self.lock().stats.best_asked += 1;
        for b in [completion, frontier].into_iter().flatten() {
            if b.len() > wire::MAX_ANNOUNCE_BYTES {
                continue;
            }
            let Ok((author, a)) = wire::verify(&b) else { continue };
            if !best::is_best_kind(a.entry.kind) {
                continue;
            }
            self.learn(author, Some(a.addr.clone()), 0.0, true);
            let mut st = self.lock();
            st.stats.best_entries += 1;
            st.offer_best(author, Offer { entry: a.entry, signed: Arc::new(b), holders: if author != id { vec![id] } else { Vec::new() } });
        }
        Ok(())
    }

    /// Makes `b` the replay we serve for its slot (a replay passed on keeps
    /// its author's signature), unless it already is.
    async fn set_slot(&self, b: BestOffer) -> Result<()> {
        let idx = (b.kind == KIND_FRONTIER) as usize;
        let origin = b.origin.and_then(|h| self.lock().best.origins.iter().find(|o| o.0 == h).map(|o| (o.1.clone(), o.2.clone())));
        let (hash, signed, z) = match origin {
            Some((signed, z)) => (blake3::hash(&z).into(), signed, z),
            None => {
                let (hash, z) = wire::pack(&b.pads);
                let (prefix_frames, prefix_hash) = wire::prefix_checkpoint(&z, b.entry_at);
                self.lock().prefixes.insert_from_raw(&z, b.entry_at);
                let entry = Entry { seq: 0, hash, frames: b.pads.len() as u32, novelty: 0.0, zone: b.zone, entry_at: b.entry_at, kind: b.kind, rank: b.rank, prefix_frames, prefix_hash };
                let signed = wire::sign(self.ep.secret_key(), &Announce { addr: self.ep.addr(), entry, nonce: rand::random() })?;
                (hash, Arc::new(signed), Arc::new(z))
            }
        };
        let frames = b.pads.len() as u32;
        if !best::may_replace(b.kind, self.lock().best.slots[idx].as_ref(), frames, &hash) {
            return Ok(());
        }
        let slot = Slot { hash, frames, signed, z };
        // The slot protects its blob from collection; the temp tag covers the gap.
        let tag = self.store.add_bytes(slot.z.to_vec()).temp_tag().await?;
        ensure!(tag.hash().as_bytes() == &hash, "stored under another hash");
        let slots = {
            let mut st = self.lock();
            st.best.slots[idx] = Some(slot);
            st.stats.slots_built += 1;
            st.seen.insert(hash);
            st.best.slots.iter().flatten().cloned().collect::<Vec<_>>()
        };
        drop(tag);
        if let Some((dir, key)) = &self.cfg.cache {
            let (dir, key) = (dir.clone(), key.clone());
            let _ = tokio::task::spawn_blocking(move || best::save_cache(&dir, &key, &slots)).await;
        }
        Ok(())
    }

    fn forget(&self, id: &EndpointId) {
        for alpn in [ALPN, iroh_blobs::ALPN] {
            if let Some(c) = self.conns.lock().unwrap().remove(&(*id, alpn)) {
                c.close(0u32.into(), b"bye");
            }
        }
        self.lookup.remove_endpoint_info(*id);
    }

    fn answer(&self, from: EndpointId, req: Req) -> Resp {
        let mut st = self.lock();
        st.stats.served += 1;
        match req {
            Req::Best => {
                if !self.cfg.best || !st.best.serve.allow(&from, Instant::now()) {
                    return Resp::Unavailable;
                }
                st.stats.best_served += 1;
                let [c, f] = &st.best.slots;
                Resp::Best { completion: c.as_ref().map(|x| x.signed.to_vec()), frontier: f.as_ref().map(|x| x.signed.to_vec()) }
            }
            Req::Feed { since, max } => {
                let mut items: Vec<&(u64, Hash, Arc<Vec<u8>>)> = st.outbox.iter().filter(|o| o.0 > since).collect();
                items = items.split_off(items.len().saturating_sub((max as usize).min(MAX_FEED_ITEMS)));
                let next = items.last().map_or(since, |o| o.0);
                let items = items.into_iter().map(|o| o.2.to_vec()).collect();
                let refer = st.scorer.top(3).into_iter().filter_map(|k| st.peers.get(&k)?.addr.clone()).collect();
                Resp::Feed { items, next, refer }
            }
            Req::Atlas => Resp::Atlas(st.atlas.as_ref().map(|(_, signed, _)| signed.to_vec())),
        }
    }
}

impl ProtocolHandler for Shared {
    async fn accept(&self, conn: Connection) -> Result<(), AcceptError> {
        // One request per bi stream, until the peer closes.
        while let Ok((mut send, mut recv)) = conn.accept_bi().await {
            let bytes = tokio::time::timeout(Duration::from_secs(10), recv.read_to_end(4096))
                .await
                .map_err(AcceptError::from_err)?
                .map_err(AcceptError::from_err)?;
            let req: Req = postcard::from_bytes(&bytes).map_err(AcceptError::from_err)?;
            let resp = postcard::to_stdvec(&self.answer(conn.remote_id(), req)).map_err(AcceptError::from_err)?;
            tokio::time::timeout(Duration::from_secs(10), send.write_all(&resp))
                .await
                .map_err(AcceptError::from_err)?
                .map_err(AcceptError::from_err)?;
            send.finish()?;
        }
        Ok(())
    }
}

pub struct Node {
    pub router: Router,
    pub addr: EndpointAddr,
    sh: Shared,
    tasks: Vec<tokio::task::JoinHandle<()>>,
}

/// Closes inbound connections beyond a limit, right after the handshake.
#[derive(Debug)]
pub struct InboundCap {
    open: Arc<std::sync::atomic::AtomicUsize>,
    max: usize,
}

impl InboundCap {
    pub fn new(max: usize) -> Self {
        InboundCap { open: Arc::default(), max }
    }
}

impl iroh::endpoint::EndpointHooks for InboundCap {
    async fn after_handshake<'a>(&'a self, conn: &'a Connection) -> iroh::endpoint::AfterHandshakeOutcome {
        use std::sync::atomic::Ordering::SeqCst;
        use iroh::endpoint::AfterHandshakeOutcome as O;
        if !conn.side().is_server() {
            return O::Accept;
        }
        if self.open.fetch_add(1, SeqCst) >= self.max {
            self.open.fetch_sub(1, SeqCst);
            return O::Reject { error_code: 429u32.into(), reason: b"too many connections".to_vec() };
        }
        let (open, weak) = (self.open.clone(), conn.weak_handle());
        tokio::spawn(async move {
            weak.closed().await;
            open.fetch_sub(1, SeqCst);
        });
        O::Accept
    }
}

/// Tells the node when a peer goes from no open connection to one (either
/// direction, any protocol): the event Best is asked at. Idle connections
/// that close and reopen are told apart from a real reconnect by the rate limit
/// (`best::ASK_EVERY`).
#[derive(Debug)]
pub struct ConnWatch {
    open: Arc<Mutex<HashMap<EndpointId, usize>>>,
    tx: mpsc::UnboundedSender<EndpointId>,
}

impl iroh::endpoint::EndpointHooks for ConnWatch {
    async fn after_handshake<'a>(&'a self, conn: &'a Connection) -> iroh::endpoint::AfterHandshakeOutcome {
        let id = conn.remote_id();
        let first = {
            let mut m = self.open.lock().unwrap();
            let n = m.entry(id).or_insert(0);
            *n += 1;
            *n == 1
        };
        if first {
            let _ = self.tx.send(id);
        }
        let (open, weak) = (self.open.clone(), conn.weak_handle());
        tokio::spawn(async move {
            weak.closed().await;
            let mut m = open.lock().unwrap();
            if let Some(n) = m.get_mut(&id) {
                *n -= 1;
                if *n == 0 {
                    m.remove(&id);
                }
            }
        });
        iroh::endpoint::AfterHandshakeOutcome::Accept
    }
}

/// The ends the search thread holds.
pub struct Ends {
    pub rx: mpsc::Receiver<Inbound>,
    pub fb: mpsc::UnboundedSender<Feedback>,
    pub out: mpsc::UnboundedSender<Round>,
    /// Best and refresh replays, played in slices (`Bridge::play_side`).
    pub side: mpsc::Receiver<Inbound>,
    /// Our best replays, to serve.
    pub best: mpsc::UnboundedSender<BestOffer>,
    /// What we have, for skipping downloads that cannot help.
    pub view: View,
}

/// A replay fetched by [`Node::get_best`].
pub struct Found {
    /// The peer asked, and the author (the signer of the entry, who may be someone else).
    pub from: EndpointId,
    pub author: EndpointId,
    pub entry: Entry,
    pub pads: Vec<sm64_binds::GamePad>,
}

pub fn ticket(a: &EndpointAddr) -> String {
    let mut s = data_encoding::BASE32_NOPAD.encode(&postcard::to_stdvec(a).unwrap());
    s.make_ascii_lowercase();
    s
}

/// A ticket that survives a restart of a node with a fixed key: its id and
/// relay URLs, not the direct addresses (those change with the port, the
/// network and the day). Peers find the rest through relay and DNS lookup.
pub fn stable_ticket(a: &EndpointAddr) -> String {
    ticket(&EndpointAddr::from_parts(a.id, a.addrs.iter().filter(|t| t.is_relay()).cloned()))
}

/// A ticket (base32 of the address) or a bare endpoint id (64 hex digits,
/// found through relay/DNS lookup, so it never goes stale).
pub fn parse_ticket(s: &str) -> Result<EndpointAddr> {
    let s = s.trim();
    if s.len() == 64 && s.bytes().all(|c| c.is_ascii_hexdigit()) {
        return Ok(EndpointAddr::new(s.parse().context("ticket: endpoint id")?));
    }
    let b = data_encoding::BASE32_NOPAD.decode(s.to_ascii_uppercase().as_bytes()).context("ticket: base32")?;
    let a: EndpointAddr = postcard::from_bytes(&b).context("ticket: not an address")?;
    anyhow::ensure!(postcard::to_stdvec(&a)? == b, "ticket: trailing bytes");
    Ok(a)
}

pub fn topic_id(name: &str) -> TopicId {
    TopicId::from_bytes(*blake3::hash(format!("venturi-p2p/v1/{name}").as_bytes()).as_bytes())
}

impl Node {
    pub async fn start(cfg: Config) -> Result<(Node, Ends)> {
        let (conn_tx, mut conn_rx) = mpsc::unbounded_channel::<EndpointId>();
        let lookup = MemoryLookup::new();
        let bind = SocketAddrV4::new(Ipv4Addr::UNSPECIFIED, cfg.port);
        let ep = if cfg.local {
            Endpoint::builder(presets::Minimal).relay_mode(RelayMode::Disabled)
        } else {
            Endpoint::builder(presets::N0)
        }
        .secret_key(cfg.key.clone())
        .hooks(InboundCap::new(cfg.max_inbound))
        .hooks(ConnWatch { open: Arc::default(), tx: conn_tx })
        .address_lookup(lookup.clone())
        .bind_addr(bind)?
        .bind()
        .await?;
        if !cfg.local {
            let _ = tokio::time::timeout(Duration::from_secs(10), ep.online()).await;
        }
        let gossip = Gossip::builder().spawn(ep.clone());
        // Sequence numbers start at the clock, so a peer restarting with the
        // same key (--key) isn't behind what others already saw from it.
        let seq0 = std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH).map_or(0, |d| d.as_micros() as u64);
        let cfg = Arc::new(cfg);
        let view: View = Arc::default();
        let st = State {
            me: ep.id(),
            seq: seq0,
            outbox: VecDeque::new(),
            inflight: HashMap::new(),
            peers: HashMap::new(),
            scorer: Scorer::new(cfg.score),
            seen: SeenSet::new(MAX_SEEN),
            last_decay: Instant::now(),
            stats: Stats::default(),
            own_gain: 0.0,
            own_kf: 0.0,
            own_frames: 0,
            touched: HashMap::new(),
            touched_all: HashSet::new(),
            cfg: cfg.clone(),
            view: view.clone(),
            best: BestState::new(&cfg),
            prefixes: PrefixCache::default(),
            atlas: None,
        };
        let st = Arc::new(Mutex::new(st));
        // The store keeps the replays in our feed; the rest are collected.
        let held = st.clone();
        let protect: ProtectCb = Arc::new(move |live: &mut HashSet<iroh_blobs::Hash>| {
            let st = held.lock().unwrap();
            live.extend(st.outbox.iter().map(|o| iroh_blobs::Hash::from_bytes(o.1)));
            live.extend(st.best.slots.iter().flatten().map(|x| iroh_blobs::Hash::from_bytes(x.hash)));
            if let Some((u, _, _)) = &st.atlas {
                live.insert(iroh_blobs::Hash::from_bytes(u.hash));
            }
            Box::pin(async { ProtectOutcome::Continue })
        });
        let store = MemStore::new_with_opts(MemOptions { gc_config: Some(GcConfig { interval: Duration::from_secs(60), add_protected: Some(protect) }) });
        let sh = Shared { st, ep: ep.clone(), lookup, cfg: cfg.clone(), conns: Arc::default(), store: store.clone() };
        let router = Router::builder(ep.clone())
            .accept(iroh_gossip::ALPN, gossip.clone())
            .accept(ALPN, sh.clone())
            .accept(iroh_blobs::ALPN, BlobsProtocol::new(&store, None))
            .spawn();
        for a in &cfg.join {
            sh.learn(a.id, Some(a.clone()), 0.0, true);
        }
        let (gtx, mut grx) = gossip.subscribe(topic_id(&cfg.topic), cfg.join.iter().map(|a| a.id).collect()).await?.split();

        // Capacity: replays fetched or being fetched ahead of the search (so up
        // to this many fetches run at once).
        let (in_tx, rx) = mpsc::channel::<Inbound>(FETCH_AHEAD);
        let (fb, mut fb_rx) = mpsc::unbounded_channel::<Feedback>();
        let (out, mut out_rx) = mpsc::unbounded_channel::<Round>();
        let (side_tx, side) = mpsc::channel::<Inbound>(4);
        let (best_tx, mut best_rx) = mpsc::unbounded_channel::<BestOffer>();

        let mut tasks = Vec::new();

        // Gossip: learn peers and their announced replays.
        let s = sh.clone();
        tasks.push(tokio::spawn(async move {
            while let Some(ev) = grx.next().await {
                match ev {
                    Ok(Event::Received(m)) => {
                        let Ok((from, a)) = wire::verify(&m.content) else { continue };
                        s.learn(from, Some(a.addr), 0.0, true);
                        let mut st = s.lock();
                        st.stats.announces += 1;
                        st.offer(from, a.entry, Arc::new(m.content.to_vec()), None, s.cfg.max_frames);
                    }
                    Ok(Event::NeighborUp(id)) => {
                        s.learn(id, None, 0.0, false);
                    }
                    Ok(_) => {}
                    Err(e) => {
                        eprintln!("p2p: gossip: {e}");
                        break;
                    }
                }
            }
        }));

        // Publish what the search hands us: all into the feed, the best one gossiped.
        let s = sh.clone();
        let g = gtx.clone();
        tasks.push(tokio::spawn(async move {
            while let Some(round) = out_rx.recv().await {
                {
                    let mut st = s.lock();
                    st.decay();
                    st.own_gain += round.own_gain;
                    st.own_kf += round.own_frames as f64 / 1000.0;
                    st.own_frames += round.own_frames;
                }
                let mut best = None;
                for p in round.batch {
                    if p.pads.is_empty() {
                        continue;
                    }
                    let (hash, z) = wire::pack(&p.pads);
                    let (prefix_frames, prefix_hash) = wire::prefix_checkpoint(&z, p.entry_at);
                    let entry = {
                        let mut st = s.lock();
                        if !st.seen.insert(hash) {
                            continue;
                        }
                        Entry { seq: st.seq + 1, hash, frames: p.pads.len() as u32, novelty: p.novelty, zone: p.zone, entry_at: p.entry_at, prefix_frames, prefix_hash, ..Default::default() }
                    };
                    let Ok(signed) = wire::sign(s.ep.secret_key(), &Announce { addr: s.ep.addr(), entry, nonce: rand::random() }) else { continue };
                    let signed = Arc::new(signed);
                    if let Err(e) = s.hold(hash, z, signed.clone()).await {
                        eprintln!("p2p: store: {e}");
                        continue;
                    }
                    s.lock().stats.published += 1;
                    best.get_or_insert(signed);
                }
                // The refresh: one off-route bucket's replay, marked as such,
                // in addition to the batch (it never takes its place).
                if let Some(p) = round.refresh
                    && !p.pads.is_empty()
                    && !s.cfg.refresh_every.is_zero()
                {
                    let (hash, z) = wire::pack(&p.pads);
                    let (prefix_frames, prefix_hash) = wire::prefix_checkpoint(&z, p.entry_at);
                    let entry = {
                        let mut st = s.lock();
                        st.seen.insert(hash).then(|| Entry { seq: st.seq + 1, hash, frames: p.pads.len() as u32, zone: p.zone, entry_at: p.entry_at, kind: KIND_REFRESH, prefix_frames, prefix_hash, ..Default::default() })
                    };
                    if let Some(entry) = entry
                        && let Ok(signed) = wire::sign(s.ep.secret_key(), &Announce { addr: s.ep.addr(), entry, nonce: rand::random() })
                    {
                        let signed = Arc::new(signed);
                        if s.hold(hash, z, signed.clone()).await.is_ok() {
                            s.lock().stats.refresh_sent += 1;
                            let _ = g.broadcast(signed.to_vec().into()).await;
                        }
                    }
                }
                // Our best completion (else the frontier) again, as an entry
                // only: a peer that has it or better drops it unseen.
                if round.reannounce && s.cfg.best {
                    let slot = {
                        let st = s.lock();
                        st.best.slots[0].clone().or_else(|| st.best.slots[1].clone())
                    };
                    if let Some(slot) = slot {
                        {
                            let mut st = s.lock();
                            st.push_outbox(slot.hash, slot.signed.clone());
                            st.stats.best_reannounced += 1;
                        }
                        let _ = g.broadcast(slot.signed.to_vec().into()).await;
                    }
                }
                if let Some(signed) = best {
                    let _ = g.broadcast(signed.to_vec().into()).await;
                }
            }
        }));

        // Fetch: whenever the search can take a replay, choose whose.
        let s = sh.clone();
        tasks.push(tokio::spawn(async move {
            let mut rng = SmallRng::from_os_rng();
            loop {
                let Ok(permit) = in_tx.clone().reserve_owned().await else { return };
                let choice = {
                    let mut st = s.lock();
                    st.decay();
                    let cands: Vec<EndpointId> = st.peers.iter().filter(|(_, p)| !p.pending.is_empty()).map(|(k, _)| *k).collect();
                    let floor = st.scorer.p.vs_own * st.own_rate();
                    let allow_new = st.explore_room(&s.cfg);
                    let mut got = None;
                    if let Some(id) = st.scorer.pick(&cands, floor, allow_new, &mut rng) {
                        let limit = if st.scorer.proven(&id) { s.cfg.max_frames } else { s.cfg.probation_frames };
                        // Newest first: the freshest of a peer's finds is the
                        // least likely to be something we already reached.
                        let mut over = Vec::new();
                        while let Some(o) = st.peers.get_mut(&id).unwrap().pending.pop_back() {
                            if o.entry.frames > 0 && o.entry.frames <= limit && st.seen.insert(o.entry.hash) {
                                got = Some((id, o, limit));
                                break;
                            }
                            // A record longer than an unproven peer may send in
                            // the feed is not dropped: it goes to the Best
                            // pipeline (one in flight, one per peer per hour,
                            // the whole cost charged to the peer).
                            if o.entry.frames > limit && o.entry.frames <= s.cfg.max_frames {
                                over.push(o);
                            }
                        }
                        for o in over {
                            st.stats.best_over_probation += 1;
                            st.offer_best(id, o);
                        }
                    }
                    got
                };
                let Some((id, o, limit)) = choice else {
                    drop(permit);
                    tokio::time::sleep(Duration::from_millis(250)).await;
                    continue;
                };
                let s = s.clone();
                let mut providers = o.holders.clone();
                providers.shuffle(&mut rng);
                providers.truncate(MAX_PROVIDERS - 1);
                providers.push(id);
                tokio::spawn(async move {
                    let e = o.entry;
                    let cap = e.frames.min(limit);
                    // Relayers first: that spreads the load off popular authors,
                    // and works when the author has gone.
                    let mut r = Err(anyhow!("no providers"));
                    for p in providers {
                        r = s.get_blob(p, e.hash, wire::max_packed(cap)).await.and_then(|z| {
                            let pads = wire::unpack(&e.hash, &z, cap)?;
                            ensure!(pads.len() == e.frames as usize, "replay has {} frames (announced {})", pads.len(), e.frames);
                            Ok((p, pads, z))
                        });
                        if r.is_ok() {
                            break;
                        }
                    }
                    match r {
                        Ok((p, pads, z)) => {
                            {
                                let mut st = s.lock();
                                st.stats.fetched += 1;
                                st.stats.via_relay += (p != id) as u64;
                                st.inflight.insert(e.hash, (o.signed, z));
                            }
                            permit.send(Inbound { class: Class::Feed, kind: e.kind, from: id, hash: e.hash, pads, zone: e.zone, entry_at: e.entry_at });
                        }
                        Err(err) => {
                            {
                                // Charge the peer what the replay would have cost
                                // (so failing peers get measured and tuned out),
                                // and let another peer's copy through later.
                                let mut st = s.lock();
                                let charge = (e.frames as u64).max(MIN_CHARGE);
                                st.stats.fetch_failed += 1;
                                st.seen.remove(&e.hash);
                                if !st.scorer.proven(&id) {
                                    st.stats.explore_frames += charge;
                                }
                                if st.peers.contains_key(&id) {
                                    st.scorer.fail(id, charge);
                                }
                            }
                            if s.cfg.verbose {
                                eprintln!("p2p: fetch from {}: {err}", id.fmt_short());
                            }
                        }
                    }
                });
            }
        }));

        // Poll feeds: better peers more often; tuned-out peers not at all.
        let s = sh.clone();
        let g: GossipSender = gtx.clone();
        tasks.push(tokio::spawn(async move {
            loop {
                tokio::time::sleep(Duration::from_millis(500)).await;
                let due: Vec<(EndpointId, u64)> = {
                    let mut st = s.lock();
                    let now = Instant::now();
                    let ids: Vec<EndpointId> = st.peers.keys().copied().collect();
                    let mut due = Vec::new();
                    let mut room = MAX_POLLS.saturating_sub(st.peers.values().filter(|p| p.polling).count());
                    for id in ids {
                        if room == 0 {
                            break;
                        }
                        let iv = st.scorer.poll_interval(&id);
                        let p = st.peers.get_mut(&id).unwrap();
                        if p.polling || iv.is_none() || p.next_poll.is_some_and(|t| t > now) {
                            continue;
                        }
                        p.polling = true;
                        room -= 1;
                        due.push((id, p.last_seq));
                    }
                    due
                };
                for (id, since) in due {
                    let s = s.clone();
                    let g = g.clone();
                    tokio::spawn(async move {
                        let r = s.request(id, &Req::Feed { since, max: MAX_FEED_ITEMS as u32 }).await;
                        let mut new_peers = Vec::new();
                        let mut announces = Vec::new();
                        // Verify signatures outside the State mutex, capping item count & size.
                        let next_refer = match r {
                            Ok(Resp::Feed { items, next, refer }) => {
                                for b in items.into_iter().take(MAX_FEED_ITEMS) {
                                    if b.len() <= wire::MAX_ANNOUNCE_BYTES
                                        && let Ok((author, a)) = wire::verify(&b)
                                    {
                                        announces.push((author, a, Arc::new(b)));
                                    }
                                }
                                Some((next, refer))
                            }
                            _ => None,
                        };
                        {
                            let mut st = s.lock();
                            // Referrals from a measured peer at least half as good
                            // as the best start with a better prior.
                            let good = st.scorer.proven(&id) && st.scorer.mean(&id) >= 0.5 * st.scorer.best_mean();
                            let iv = st.scorer.poll_interval(&id).unwrap_or(st.scorer.p.poll_max);
                            let ok = next_refer.is_some();
                            let Some(p) = st.peers.get_mut(&id) else {
                                return;
                            };
                            p.poll_fails = if ok { 0 } else { p.poll_fails + 1 };
                            if p.poll_fails >= MAX_POLL_FAILS {
                                // Gone (or never reachable): forget it even if pending is non-empty.
                                st.evict_peer(&id);
                                drop(st);
                                s.forget(&id);
                                return;
                            }
                            if let Some((next, refer)) = next_refer {
                                p.last_seq = next;
                                p.last_seen = Instant::now();
                                let boost = if good { 1.0 } else { 0.0 };
                                for a in refer.into_iter().take(MAX_REFER) {
                                    if a.addrs.len() <= wire::MAX_ENDPOINT_ADDRS {
                                        new_peers.push((a, boost));
                                    }
                                }
                            }
                            p.polling = false;
                            p.next_poll = Some(Instant::now() + iv);
                        }
                        let mut join = Vec::new();
                        // Replays it relays are offered under their author
                        // (who is credited or blamed for them), with it as a holder.
                        for (author, a, signed) in announces {
                            if author != id && s.learn(author, Some(a.addr), 0.0, true) {
                                join.push(author);
                            }
                            s.lock().offer(author, a.entry, signed, Some(id), s.cfg.max_frames);
                        }
                        for (a, boost) in new_peers {
                            let id = a.id;
                            if s.learn(id, Some(a), boost, false) {
                                join.push(id);
                            }
                        }
                        if !join.is_empty() {
                            let _ = g.join_peers(join).await;
                        }
                    });
                }
            }
        }));

        // Score what the search reports.
        let s = sh.clone();
        tasks.push(tokio::spawn(async move {
            while let Some(f) = fb_rx.recv().await {
                let d = f.delta;
                let gain = s.cfg.weights.gain(&d);
                if f.class == Class::Refresh {
                    // Not a find: no effect on the author's score, and a useless
                    // one costs the author nothing. The shared budget is charged.
                    let mut st = s.lock();
                    st.best.refresh_busy = None;
                    st.best.budget.used += f.frames;
                    st.stats.refresh_played += 1;
                    st.stats.refresh_frames += f.frames;
                    st.stats.refresh_helped += (d.added_raw > 0 || d.improved > 0 || d.reached > 0) as u64;
                    st.stats.reached += d.reached as u64;
                    st.stats.ms_saved += d.ms_saved;
                    if s.cfg.verbose {
                        println!("p2p: refresh {} from {}: {}f +{} ^{} stages +{}", hex(&f.hash), f.from.fmt_short(), f.frames, d.added_raw, d.improved, d.reached);
                    }
                    continue;
                }
                if f.class == Class::Best {
                    let mut st = s.lock();
                    st.best.busy = None;
                    st.stats.best_played += 1;
                    if let Some((signed, z)) = st.inflight.remove(&f.hash) {
                        st.best.origins.push_back((f.hash, signed, Arc::new(z)));
                        while st.best.origins.len() > 4 {
                            st.best.origins.pop_front();
                        }
                    }
                }
                let charge = f.frames.max(MIN_CHARGE);
                // Relay what helped us at least as much per frame as we ask
                // of a peer: peers like us (who'd poll us) likely want it too.
                let relay = {
                    let mut st = s.lock();
                    let floor = st.scorer.p.vs_own * st.own_rate();
                    st.inflight.remove(&f.hash).filter(|_| gain >= RELAY_MIN_GAIN && gain * 1000.0 / charge as f64 >= floor)
                };
                if let Some((signed, z)) = relay
                    && s.hold(f.hash, z, signed).await.is_ok()
                {
                    s.lock().stats.relayed += 1;
                }
                let mut st = s.lock();
                st.decay();
                if !st.scorer.proven(&f.from) {
                    st.stats.explore_frames += charge;
                }
                if st.peers.contains_key(&f.from) {
                    st.scorer.observe(f.from, gain, charge);
                    st.touched.entry(f.from).or_default().extend(f.groups.iter().copied());
                }
                st.stats.played += 1;
                st.stats.frames_in += charge;
                st.touched_all.extend(f.groups.iter().copied());
                st.stats.gain += gain;
                st.stats.reached += d.reached as u64;
                st.stats.ms_saved += d.ms_saved;
                if f.slice {
                    st.stats.slices += 1;
                    st.stats.slice_gain += gain;
                }
                if s.cfg.verbose {
                    println!(
                        "p2p: played {}{} from {}: {}f +{}({:.1}) ^{} -{}f stages +{} -{}f gain {:.1} -> peer {:.2}/kf{}",
                        hex(&f.hash),
                        if f.slice { " (slice)" } else { "" },
                        f.from.fmt_short(),
                        f.frames,
                        d.added_raw,
                        d.added,
                        d.improved,
                        d.saved,
                        d.reached,
                        d.ms_saved,
                        gain,
                        st.scorer.mean(&f.from),
                        if st.scorer.tuned_out(&f.from) { " (tuned out)" } else { "" }
                    );
                }
            }
        }));

        // Best, once per connection: when a peer first connects (either way),
        // ask it for its best replays. Not periodic.
        let s = sh.clone();
        tasks.push(tokio::spawn(async move {
            while let Some(id) = conn_rx.recv().await {
                if !s.cfg.best || id == s.ep.id() || !s.lock().best.ask.allow(&id, Instant::now()) {
                    continue;
                }
                let s = s.clone();
                tokio::spawn(async move {
                    for attempt in 0..5 {
                        if attempt > 0 {
                            tokio::time::sleep(Duration::from_secs(2)).await;
                        }
                        if s.ask_best(id).await.is_ok() {
                            break;
                        }
                    }
                });
            }
        }));

        // Best worker: one replay in flight (fetched and played) at a time.
        let s = sh.clone();
        let tx = side_tx.clone();
        tasks.push(tokio::spawn(async move {
            let mut rng = SmallRng::from_os_rng();
            loop {
                tokio::time::sleep(Duration::from_millis(250)).await;
                let pick = {
                    let mut st = s.lock();
                    if st.best.busy.is_some_and(|t| t.elapsed() < BEST_TIMEOUT) {
                        None
                    } else {
                        st.best.busy = None;
                        let mut got = None;
                        while let Some((id, o)) = st.best.queue.pop_front() {
                            let e = &o.entry;
                            let still = !st.seen.contains(&e.hash)
                                && !st.scorer.tuned_out(&id)
                                && (!best::is_best_kind(e.kind) || best::worth_fetching(&st.view.lock().unwrap(), e));
                            if !still {
                                st.stats.best_skipped += 1;
                                continue;
                            }
                            // Unproven peers: one per hour, and within the explore share.
                            if !st.scorer.proven(&id) && !(st.explore_room(&s.cfg) && st.best.unproven.allow(&id, Instant::now())) {
                                st.stats.best_skipped += 1;
                                continue;
                            }
                            st.seen.insert(e.hash);
                            st.best.busy = Some(Instant::now());
                            got = Some((id, o));
                            break;
                        }
                        got
                    }
                };
                let Some((id, o)) = pick else { continue };
                let e = o.entry.clone();
                let mut providers = o.holders.clone();
                providers.shuffle(&mut rng);
                providers.truncate(MAX_PROVIDERS - 1);
                providers.push(id);
                match s.fetch_replay(&providers, &e, s.cfg.max_frames).await {
                    Ok((pads, z)) => {
                        {
                            let mut st = s.lock();
                            st.stats.best_fetched += 1;
                            st.inflight.insert(e.hash, (o.signed, z));
                        }
                        if tx.send(Inbound { class: Class::Best, kind: e.kind, from: id, hash: e.hash, pads, zone: e.zone, entry_at: e.entry_at }).await.is_err() {
                            return;
                        }
                    }
                    Err(err) => {
                        let mut st = s.lock();
                        let charge = (e.frames as u64).max(MIN_CHARGE);
                        st.stats.best_failed += 1;
                        st.seen.remove(&e.hash);
                        st.best.busy = None;
                        if !st.scorer.proven(&id) {
                            st.stats.explore_frames += charge;
                        }
                        if st.peers.contains_key(&id) {
                            st.scorer.fail(id, charge);
                        }
                        if s.cfg.verbose {
                            eprintln!("p2p: best from {}: {err}", id.fmt_short());
                        }
                    }
                }
            }
        }));

        // Refresh worker: one at a time; a failure costs the author nothing.
        let s = sh.clone();
        let tx = side_tx.clone();
        tasks.push(tokio::spawn(async move {
            loop {
                tokio::time::sleep(Duration::from_millis(250)).await;
                let pick = {
                    let mut st = s.lock();
                    if st.best.refresh_busy.is_some_and(|t| t.elapsed() < BEST_TIMEOUT) {
                        None
                    } else {
                        st.best.refresh_busy = None;
                        let mut got = None;
                        while let Some((id, o)) = st.best.refresh_queue.pop_front() {
                            if st.seen.contains(&o.entry.hash) || !st.best.budget.allows(st.own_frames) {
                                st.stats.refresh_skipped += 1;
                                continue;
                            }
                            st.seen.insert(o.entry.hash);
                            st.best.refresh_busy = Some(Instant::now());
                            got = Some((id, o));
                            break;
                        }
                        got
                    }
                };
                let Some((id, o)) = pick else { continue };
                let e = o.entry.clone();
                let limit = if s.lock().scorer.proven(&id) { s.cfg.max_frames } else { s.cfg.probation_frames };
                let mut providers: Vec<EndpointId> = o.holders.iter().copied().take(MAX_PROVIDERS - 1).collect();
                providers.push(id);
                match s.fetch_replay(&providers, &e, limit.min(s.cfg.max_frames)).await {
                    Ok((pads, _)) => {
                        s.lock().stats.refresh_fetched += 1;
                        if tx.send(Inbound { class: Class::Refresh, kind: e.kind, from: id, hash: e.hash, pads, zone: e.zone, entry_at: e.entry_at }).await.is_err() {
                            return;
                        }
                    }
                    Err(_) => {
                        let mut st = s.lock();
                        st.best.refresh_busy = None;
                        st.stats.refresh_skipped += 1;
                    }
                }
            }
        }));

        // Our best replays, from the search: packed, signed and kept for serving.
        let s = sh.clone();
        tasks.push(tokio::spawn(async move {
            while let Some(b) = best_rx.recv().await {
                if let Err(e) = s.set_slot(b).await {
                    eprintln!("p2p: best slot: {e}");
                }
            }
        }));

        // The copy from the last run: played again before it is served.
        if cfg.best
            && let Some((dir, key)) = cfg.cache.clone()
        {
            let s = sh.clone();
            let tx = side_tx.clone();
            tasks.push(tokio::spawn(async move {
                for (e, slot) in best::load_cache(&dir, &key, s.cfg.max_frames) {
                    let Ok((author, _)) = wire::verify(&slot.signed) else { continue };
                    let Ok(pads) = wire::unpack(&e.hash, &slot.z, s.cfg.max_frames) else { continue };
                    {
                        let mut st = s.lock();
                        st.seen.insert(e.hash);
                        st.inflight.insert(e.hash, (slot.signed.clone(), slot.z.to_vec()));
                    }
                    let _ = tx.send(Inbound { class: Class::Best, kind: e.kind, from: author, hash: e.hash, pads, zone: e.zone, entry_at: e.entry_at }).await;
                }
            }));
        }

        // Status.
        let s = sh.clone();
        tasks.push(tokio::spawn(async move {
            loop {
                tokio::time::sleep(s.cfg.status_every).await;
                println!("{}", s.status());
            }
        }));

        let addr = ep.addr();
        Ok((Node { router, addr, sh, tasks }, Ends { rx, fb, out, side, best: best_tx, view }))
    }

    pub fn status(&self) -> String {
        self.sh.status()
    }

    /// The one-shot `--get-best`: asks the `--join` peers for their best, picks
    /// the fastest completion (else the furthest replay) and fetches it. Not
    /// verified here: that takes a ROM (see the binary).
    pub async fn get_best(&self, wait: Duration) -> Result<Found> {
        let s = &self.sh;
        let deadline = Instant::now() + wait;
        let mut cands: Vec<(EndpointId, EndpointId, Entry)> = Vec::new();
        let mut last_err = anyhow!("no peer to ask (give --join)");
        while Instant::now() < deadline {
            for a in &s.cfg.join {
                match s.request(a.id, &Req::Best).await {
                    Ok(Resp::Best { completion, frontier }) => {
                        for b in [completion, frontier].into_iter().flatten() {
                            if b.len() > wire::MAX_ANNOUNCE_BYTES {
                                continue;
                            }
                            if let Ok((author, ann)) = wire::verify(&b)
                                && best::is_best_kind(ann.entry.kind)
                                && ann.entry.frames > 0
                                && ann.entry.frames <= s.cfg.max_frames
                            {
                                s.learn(author, Some(ann.addr), 0.0, true);
                                cands.push((a.id, author, ann.entry));
                            }
                        }
                        if cands.is_empty() {
                            last_err = anyhow!("{} has no best replay yet", a.id.fmt_short());
                        }
                    }
                    Ok(_) => last_err = anyhow!("{} does not serve best replays (--no-best, a seed, or asked too often)", a.id.fmt_short()),
                    Err(e) => last_err = e.context(format!("asking {}", a.id.fmt_short())),
                }
            }
            if !cands.is_empty() {
                break;
            }
            tokio::time::sleep(Duration::from_secs(5)).await;
        }
        if cands.is_empty() {
            return Err(last_err);
        }
        // A completion beats a frontier; among completions the fastest, among
        // frontiers the furthest (then fastest).
        cands.sort_by_key(|(_, _, e)| (e.kind != KIND_COMPLETION, if e.kind == KIND_COMPLETION { e.frames as u64 } else { u64::MAX - e.rank }, e.frames));
        for (from, author, entry) in cands {
            let mut providers = vec![from];
            if author != from {
                providers.push(author);
            }
            if let Ok((pads, _)) = s.fetch_replay(&providers, &entry, s.cfg.max_frames).await {
                return Ok(Found { from, author, entry, pads });
            }
        }
        Err(anyhow!("could not fetch the best replay"))
    }

    /// A peer's score (mean gain per kiloframe), whether it is tuned out, and
    /// whether it is measured: for tests and tools.
    pub fn peer_state(&self, id: &EndpointId) -> Option<(f64, bool, bool)> {
        let st = self.sh.lock();
        st.peers.contains_key(id).then(|| (st.scorer.mean(id), st.scorer.tuned_out(id), st.scorer.proven(id)))
    }

    /// Host-only: signs & serves an Atlas JSON hotfix over `iroh-blobs` (`Req::Atlas`).
    pub async fn publish_atlas(&self, json_bytes: Vec<u8>) -> Result<wire::AtlasUpdate> {
        self.sh.publish_atlas(json_bytes).await
    }

    /// Peer-side: fetches and verifies a host-signed Atlas JSON hotfix from `id`.
    pub async fn fetch_atlas(&self, id: EndpointId) -> Result<Option<(wire::AtlasUpdate, Vec<u8>)>> {
        self.sh.fetch_atlas(id).await
    }

    pub fn stats(&self) -> Stats {
        self.sh.lock().stats
    }

    pub async fn shutdown(self) -> Result<()> {
        for t in self.tasks {
            t.abort();
        }
        self.router.shutdown().await.map_err(|e| anyhow!("{e}"))
    }
}

fn hex(h: &Hash) -> String {
    h[..4].iter().map(|b| format!("{b:02x}")).collect()
}

impl Shared {
    fn status(&self) -> String {
        let st = self.lock();
        let t = st.stats;
        let mut peers: Vec<(&EndpointId, &Peer)> = st.peers.iter().collect();
        peers.sort_by(|a, b| st.scorer.mean(b.0).total_cmp(&st.scorer.mean(a.0)));
        let list: Vec<String> = peers
            .iter()
            .take(8)
            .map(|(id, p)| {
                let sc = st.scorer.peers.get(*id).cloned().unwrap_or_default();
                let tag = if st.scorer.tuned_out(id) { "out" } else if st.scorer.proven(id) { "in" } else { "new" };
                format!(
                    "{}[{tag} {:.2}/kf {}r {:.0}g {}kf {}grp q{}]",
                    id.fmt_short(),
                    st.scorer.mean(id),
                    sc.replays,
                    sc.total_gain,
                    sc.total_frames / 1000,
                    st.touched.get(*id).map_or(0, |g| g.len()),
                    p.pending.len()
                )
            })
            .collect();
        format!(
            "p2p: {} peers, own {:.2}/kf | out: published {} relayed {} served {} | in: announces {} fetched {} (via relay {}, failed {}) played {} ({}kf, gain {:.0}, stages +{} -{}f, {} groups, {} slices gain {:.0}) | {}",
            st.peers.len(),
            st.own_rate(),
            t.published,
            t.relayed,
            t.served,
            t.announces,
            t.fetched,
            t.via_relay,
            t.fetch_failed,
            t.played,
            t.frames_in / 1000,
            t.gain,
            t.reached,
            t.ms_saved,
            st.touched_all.len(),
            t.slices,
            t.slice_gain,
            list.join(" ")
        ) + &format!(
            " | best: asked {} entries {} skipped {} fetched {} played {} failed {} over-probation {} served {} slots {} reannounced {} | refresh: sent {} skipped {} fetched {} played {} helped {} frames {} budget-used {}",
            t.best_asked, t.best_entries, t.best_skipped, t.best_fetched, t.best_played, t.best_failed, t.best_over_probation, t.best_served, t.slots_built, t.best_reannounced,
            t.refresh_sent, t.refresh_skipped, t.refresh_fetched, t.refresh_played, t.refresh_helped, t.refresh_frames, st.best.budget.used
        )
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn make_state() -> State {
        State {
            me: SecretKey::generate().public(),
            seq: 0,
            outbox: VecDeque::new(),
            inflight: HashMap::new(),
            peers: HashMap::new(),
            scorer: Scorer::new(Params::default()),
            seen: SeenSet::new(MAX_SEEN),
            last_decay: Instant::now(),
            stats: Stats::default(),
            own_gain: 0.0,
            own_kf: 0.0,
            own_frames: 0,
            touched: HashMap::new(),
            touched_all: HashSet::new(),
            cfg: Arc::new(Config::default()),
            view: Arc::default(),
            best: BestState::new(&Config::default()),
            prefixes: PrefixCache::default(),
            atlas: None,
        }
    }

    #[test]
    fn feed_reply_limit_fits_the_largest_legitimate_reply() {
        use iroh::TransportAddr;
        let id = SecretKey::generate().public();
        let mut a = EndpointAddr::new(id);
        for i in 0..wire::MAX_ENDPOINT_ADDRS {
            a.addrs.insert(TransportAddr::Ip(std::net::SocketAddr::from(([8, 8, 8, i as u8], 1000 + i as u16))));
        }
        let full = Resp::Feed { items: vec![vec![7u8; wire::MAX_ANNOUNCE_BYTES]; MAX_FEED_ITEMS], next: u64::MAX, refer: vec![a; MAX_REFER] };
        let n = postcard::to_stdvec(&full).unwrap().len();
        assert!(n <= MAX_FEED_BYTES && MAX_FEED_BYTES < 200_000, "{n} vs {MAX_FEED_BYTES}");
    }

    #[test]
    fn peer_eviction_at_max_peers() {
        let mut st = make_state();
        let mut ids: Vec<EndpointId> = (0..MAX_PEERS).map(|_| SecretKey::generate().public()).collect();
        for &id in &ids {
            let (is_new, admitted, evicted) = st.learn(id, None, 0.0, false);
            assert!(is_new && admitted && evicted.is_none());
        }
        assert_eq!(st.peers.len(), MAX_PEERS);

        // Make ids[0] a strong proven peer and ids[1] a tuned-out peer with touched groups.
        for _ in 0..20 {
            st.scorer.observe(ids[0], 10.0, 3000);
            st.scorer.observe(ids[1], 0.0, 3000);
        }
        st.touched.entry(ids[1]).or_default().insert(7);
        assert!(st.scorer.poll_interval(&ids[1]).is_none());

        // Learning a new peer evicts the tuned-out peer and cleans up scorer + touched.
        let fresh1 = SecretKey::generate().public();
        let (is_new, admitted, evicted) = st.learn(fresh1, None, 0.0, false);
        assert!(is_new && admitted);
        assert_eq!(evicted, Some(ids[1]));
        assert_eq!(st.peers.len(), MAX_PEERS);
        assert!(!st.peers.contains_key(&ids[1]));
        assert!(!st.scorer.peers.contains_key(&ids[1]));
        assert!(!st.touched.contains_key(&ids[1]));
        assert!(st.peers.contains_key(&fresh1));

        // With no tuned-out peers left, make ids[2] have poll_fails > 0: it is evicted next.
        st.peers.get_mut(&ids[2]).unwrap().poll_fails = 2;
        let fresh2 = SecretKey::generate().public();
        let (is_new, admitted, evicted) = st.learn(fresh2, None, 0.0, false);
        assert!(is_new && admitted);
        assert_eq!(evicted, Some(ids[2]));
        assert!(!st.peers.contains_key(&ids[2]));
        assert!(st.peers.contains_key(&fresh2));

        // With no tuned-out or failing peers, the lowest-scoring peer is evicted, never ids[0].
        st.scorer.observe(ids[3], 0.5, 4000); // mean = 1.5 / 5.0 = 0.3 < prior 1.0
        let fresh3 = SecretKey::generate().public();
        let (is_new, admitted, evicted) = st.learn(fresh3, None, 0.0, false);
        assert!(is_new && admitted);
        assert_eq!(evicted, Some(ids[3]));
        assert!(st.peers.contains_key(&ids[0]));
        ids.clear();
    }

    #[test]
    fn seen_set_is_bounded_and_handles_reinsert() {
        let mut s = SeenSet::new(4);
        let h = |i: u8| [i; 32];
        for i in 0..4 {
            assert!(s.insert(h(i)));
        }
        // Remove and re-insert h(0); its newer generation must not be evicted by its old queue slot.
        assert!(s.remove(&h(0)));
        assert!(s.insert(h(0)));
        assert!(s.insert(h(4))); // evicts h(1), not h(0)
        assert!(s.contains(&h(0)));
        assert!(!s.contains(&h(1)));
        assert!(s.contains(&h(4)));
        assert_eq!(s.map.len(), 4);
    }

    #[test]
    fn offer_rejects_zero_and_oversized_frames() {
        let mut st = make_state();
        let peer = SecretKey::generate().public();
        st.learn(peer, None, 0.0, false);
        let signed = Arc::new(Vec::new());
        let mk = |hash: u8, frames: u32| Entry { seq: 1, hash: [hash; 32], frames, novelty: 1.0, ..Default::default() };
        st.offer(peer, mk(1, 0), signed.clone(), None, 1000);
        st.offer(peer, mk(2, 1001), signed.clone(), None, 1000);
        assert!(st.peers[&peer].pending.is_empty());
        st.offer(peer, mk(3, 1000), signed, None, 1000);
        assert_eq!(st.peers[&peer].pending.len(), 1);
    }

    fn peer(st: &mut State) -> EndpointId {
        let id = SecretKey::generate().public();
        st.learn(id, None, 0.0, false);
        id
    }

    fn offer_of(kind: u8, hash: u8, frames: u32) -> Offer {
        Offer { entry: Entry { hash: [hash; 32], frames, kind, ..Default::default() }, signed: Arc::new(Vec::new()), holders: Vec::new() }
    }

    #[test]
    fn a_refresh_flood_from_one_author_is_one_per_interval() {
        let mut st = make_state();
        let a = peer(&mut st);
        for i in 0..1000u32 {
            st.offer_refresh(a, offer_of(KIND_REFRESH, (i % 250) as u8 + 1, 500 + i));
        }
        assert_eq!(st.best.refresh_queue.len(), 1);
        assert_eq!(st.stats.refresh_skipped, 999);
    }

    #[test]
    fn a_refresh_flood_from_many_authors_stays_within_the_budget() {
        let mut st = make_state();
        st.own_frames = 100_000;
        let allowance = (best::REFRESH_SHARE * 100_000.0) as u64 + best::REFRESH_WARMUP;
        let (mut played, mut cost) = (0u64, 0u64);
        // Each author sends one per interval; the worker plays them one at a time at 2000 frames each.
        for i in 0..2000u32 {
            let a = peer(&mut st);
            st.offer_refresh(a, offer_of(KIND_REFRESH, (i % 250) as u8 + 1, 5000 + i % 7));
            while let Some((_, o)) = st.best.refresh_queue.pop_front() {
                if !st.best.budget.allows(st.own_frames) {
                    continue;
                }
                st.seen.insert(o.entry.hash);
                st.best.budget.used += 2000;
                played += 1;
                cost += 2000;
            }
        }
        assert!(cost <= allowance + 2000, "{cost} frames spent, allowance {allowance}");
        assert!(played >= 1 && played < 20, "{played}");
        assert!(st.best.refresh_queue.len() <= MAX_REFRESH_QUEUE);
    }

    #[test]
    fn refresh_offers_do_not_touch_scores_or_the_normal_queue() {
        let mut st = make_state();
        let a = peer(&mut st);
        let before = (st.scorer.mean(&a), st.scorer.tuned_out(&a));
        st.offer(a, Entry { hash: [9; 32], frames: 400, kind: KIND_REFRESH, ..Default::default() }, Arc::new(Vec::new()), None, 200_000);
        st.offer(a, Entry { hash: [8; 32], frames: 400, kind: KIND_NEW, ..Default::default() }, Arc::new(Vec::new()), None, 200_000);
        assert_eq!(st.peers[&a].pending.len(), 1, "only the normal entry is in the feed queue");
        assert_eq!(st.best.refresh_queue.len(), 1);
        assert_eq!(before, (st.scorer.mean(&a), st.scorer.tuned_out(&a)));
    }

    #[test]
    fn best_entries_are_skipped_without_a_download_when_known_or_not_better() {
        let mut st = make_state();
        let a = peer(&mut st);
        st.view.lock().unwrap().completion = Some(100_000);
        st.offer_best(a, offer_of(KIND_COMPLETION, 1, 100_000)); // equal
        st.offer_best(a, offer_of(KIND_COMPLETION, 2, 120_000)); // slower
        assert!(st.best.queue.is_empty());
        st.seen.insert([3; 32]);
        st.offer_best(a, offer_of(KIND_COMPLETION, 3, 90_000)); // known hash
        assert!(st.best.queue.is_empty());
        st.offer_best(a, offer_of(KIND_COMPLETION, 4, 90_000)); // faster
        st.offer_best(a, offer_of(KIND_COMPLETION, 4, 90_000)); // queued already
        assert_eq!(st.best.queue.len(), 1);
        assert_eq!(st.stats.best_skipped, 4);
        // Over the length limit, or from a stranger: never.
        st.offer_best(a, offer_of(KIND_COMPLETION, 5, st.cfg.max_frames + 1));
        st.offer_best(SecretKey::generate().public(), offer_of(KIND_COMPLETION, 6, 80_000));
        assert_eq!(st.best.queue.len(), 1);
    }

    #[test]
    fn best_off_means_no_best_offers_are_taken() {
        let mut st = make_state();
        let mut c = Config::default();
        c.best = false;
        st.cfg = Arc::new(c);
        let a = peer(&mut st);
        st.offer_best(a, offer_of(KIND_COMPLETION, 1, 1000));
        assert!(st.best.queue.is_empty());
    }

    #[tokio::test]
    async fn bao_tail_range_fetch_and_host_signed_atlas_hotfix() -> Result<()> {
        let host_key = SecretKey::generate();
        let host_pub = host_key.public();

        let mut c1 = Config::default();
        c1.local = true;
        c1.verbose = false;
        c1.key = host_key;
        let (n1, _e1) = Node::start(c1).await?;

        let mut c2 = Config::default();
        c2.local = true;
        c2.verbose = false;
        c2.join = vec![n1.addr.clone()];
        c2.trust_host = Some(host_pub);
        let (n2, _e2) = Node::start(c2).await?;

        // 1. Seed n2's local prefix cache with a shared 2,048-frame prefix (8 native BLAKE3 chunks).
        let shared: Vec<sm64_binds::GamePad> = (0..2048u32)
            .map(|i| sm64_binds::GamePad::new((i % 16) as u16, (i % 64) as i8, -((i % 64) as i8)))
            .collect();
        let mut full = shared.clone();
        // Append a new 300-frame tail (2 chunks = 1,200 bytes vs 9,392 bytes total!).
        for i in 0..300 {
            full.push(sm64_binds::GamePad::new(0x8000, (i % 50) as i8, 40));
        }
        let (full_hash, full_raw) = wire::pack(&full);
        let (pf, ph) = wire::prefix_checkpoint(&full_raw, 2048);
        assert_eq!(pf, 2048);
        n2.sh.lock().prefixes.insert_from_raw(&full_raw[..2048 * 4 + 4], 2048);

        // Publish full replay on n1's iroh-blobs store.
        let entry = Entry {
            seq: 1,
            hash: full_hash,
            frames: full.len() as u32,
            novelty: 1.0,
            zone: 0,
            entry_at: 2048,
            kind: KIND_NEW,
            rank: 0,
            prefix_frames: pf,
            prefix_hash: ph,
        };
        let signed = Arc::new(wire::sign(
            n1.sh.ep.secret_key(),
            &Announce { addr: n1.addr.clone(), entry: entry.clone(), nonce: 1 },
        )?);
        n1.sh.hold(full_hash, full_raw.clone(), signed).await?;

        // Fetch on n2: MUST take the Bao tail ChunkRanges fast path, saving all 8,192 prefix bytes!
        let (got_pads, got_raw) = n2.sh.fetch_replay(&[n1.sh.ep.id()], &entry, 10_000).await?;
        assert_eq!(got_pads, full);
        assert_eq!(got_raw, full_raw);
        let st2 = n2.stats();
        assert_eq!(st2.bao_tail_hits, 1, "expected native Bao tail ChunkRanges hit");
        assert_eq!(st2.bao_bytes_saved, 2048 * 4, "expected exact 8,192 prefix bytes skipped over wire");

        // 2. Host-signed Atlas hotfix: n1 publishes Atlas JSON -> n2 verifies & downloads it!
        let atlas_v1 = br#"{"name":"hotfix_v1","root":{"kind":"Root"}}"#.to_vec();
        let u1 = n1.publish_atlas(atlas_v1.clone()).await?;
        assert_eq!(u1.seq, 1);
        let got = n2.fetch_atlas(n1.sh.ep.id()).await?.expect("trusted host atlas must be accepted");
        assert_eq!(got.0, u1);
        assert_eq!(got.1, atlas_v1);
        // Same seq again -> None (no redundant reload).
        assert!(n2.fetch_atlas(n1.sh.ep.id()).await?.is_none());

        // Untrusted stranger publishing an atlas MUST be rejected by n2!
        let mut c3 = Config::default();
        c3.local = true;
        c3.verbose = false;
        let (n3, _e3) = Node::start(c3).await?;
        n2.sh.learn(n3.sh.ep.id(), Some(n3.addr.clone()), 0.0, true);
        let _ = n3.publish_atlas(br#"{"name":"evil","root":{"kind":"Root"}}"#.to_vec()).await?;
        assert!(n2.fetch_atlas(n3.sh.ep.id()).await.is_err(), "stranger-signed atlas must be rejected");

        // 3. Intra-chunk pinned zone-entry save inside the SAME flat-256 chunk!
        let mut pcache = PrefixCache::default();
        let zone_entry_f = 2048 + 111; // 111 frames inside flat 256-frame chunk #8
        pcache.insert_from_raw(&full_raw, zone_entry_f);
        let flat_h = *blake3::hash(&full_raw[..2048 * 4]).as_bytes();
        let exact_h = *blake3::hash(&full_raw[..zone_entry_f as usize * 4]).as_bytes();
        assert_eq!(pcache.get_exact_or_flat(2048, flat_h).unwrap(), full_raw[..2048 * 4]);
        assert_eq!(pcache.get_exact_or_flat(zone_entry_f, exact_h).unwrap(), full_raw[..zone_entry_f as usize * 4]);
        assert_eq!(pcache.map.len(), 1, "zone pin must live inside the SAME flat-256 chunk entry!");

        n3.shutdown().await?;
        n2.shutdown().await?;
        n1.shutdown().await?;
        Ok(())
    }

}
