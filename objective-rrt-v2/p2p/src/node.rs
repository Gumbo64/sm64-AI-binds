//! The network side: an iroh endpoint running gossip and the oss2-p2p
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

use crate::bridge::{Feedback, Inbound, Round};
use crate::score::{Params, Scorer, Weights};
use crate::wire::{self, ALPN, Announce, Entry, Hash, Req, Resp};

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
}

const OUTBOX: usize = 512;
const PENDING: usize = 64;
const MAX_PEERS: usize = 256;
const MAX_SEEN: usize = 50_000;
const MAX_FEED_ITEMS: usize = 32;
const MAX_REFER: usize = 3;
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

    /// Adds a signed announce to our feed (its replay must be in the store).
    fn push_outbox(&mut self, hash: Hash, signed: Arc<Vec<u8>>) {
        self.seq += 1;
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
        f.write_str("oss2-p2p")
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
                let bytes = recv.read_to_end(4 << 20).await?;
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

    /// Puts a replay in the store and our feed.
    async fn hold(&self, hash: Hash, z: Vec<u8>, signed: Arc<Vec<u8>>) -> Result<()> {
        // The temp tag keeps it until it is in the outbox, which then keeps it
        // (see the GC's protect callback).
        let tag = self.store.add_bytes(z).temp_tag().await?;
        ensure!(tag.hash().as_bytes() == &hash, "stored under another hash");
        self.lock().push_outbox(hash, signed);
        drop(tag);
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

    fn answer(&self, req: Req) -> Resp {
        let mut st = self.lock();
        st.stats.served += 1;
        match req {
            Req::Feed { since, max } => {
                let mut items: Vec<&(u64, Hash, Arc<Vec<u8>>)> = st.outbox.iter().filter(|o| o.0 > since).collect();
                items = items.split_off(items.len().saturating_sub(max.min(256) as usize));
                let next = items.last().map_or(since, |o| o.0);
                let items = items.into_iter().map(|o| o.2.to_vec()).collect();
                let refer = st.scorer.top(3).into_iter().filter_map(|k| st.peers.get(&k)?.addr.clone()).collect();
                Resp::Feed { items, next, refer }
            }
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
            let resp = postcard::to_stdvec(&self.answer(req)).map_err(AcceptError::from_err)?;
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

/// The ends the search thread holds.
pub struct Ends {
    pub rx: mpsc::Receiver<Inbound>,
    pub fb: mpsc::UnboundedSender<Feedback>,
    pub out: mpsc::UnboundedSender<Round>,
}

pub fn ticket(a: &EndpointAddr) -> String {
    let mut s = data_encoding::BASE32_NOPAD.encode(&postcard::to_stdvec(a).unwrap());
    s.make_ascii_lowercase();
    s
}

pub fn parse_ticket(s: &str) -> Result<EndpointAddr> {
    let b = data_encoding::BASE32_NOPAD.decode(s.trim().to_ascii_uppercase().as_bytes()).context("ticket: base32")?;
    Ok(postcard::from_bytes(&b)?)
}

pub fn topic_id(name: &str) -> TopicId {
    TopicId::from_bytes(*blake3::hash(format!("oss2-p2p/v1/{name}").as_bytes()).as_bytes())
}

impl Node {
    pub async fn start(cfg: Config) -> Result<(Node, Ends)> {
        let lookup = MemoryLookup::new();
        let bind = SocketAddrV4::new(Ipv4Addr::UNSPECIFIED, cfg.port);
        let ep = if cfg.local {
            Endpoint::builder(presets::Minimal).relay_mode(RelayMode::Disabled)
        } else {
            Endpoint::builder(presets::N0)
        }
        .secret_key(cfg.key.clone())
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
        };
        let cfg = Arc::new(cfg);
        let st = Arc::new(Mutex::new(st));
        // The store keeps the replays in our feed; the rest are collected.
        let held = st.clone();
        let protect: ProtectCb = Arc::new(move |live: &mut HashSet<iroh_blobs::Hash>| {
            live.extend(held.lock().unwrap().outbox.iter().map(|o| iroh_blobs::Hash::from_bytes(o.1)));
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
                    let entry = {
                        let mut st = s.lock();
                        if !st.seen.insert(hash) {
                            continue;
                        }
                        Entry { seq: st.seq + 1, hash, frames: p.pads.len() as u32, novelty: p.novelty, zone: p.zone, entry_at: p.entry_at }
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
                        while let Some(o) = st.peers.get_mut(&id).unwrap().pending.pop_back() {
                            if o.entry.frames > 0 && o.entry.frames <= limit && st.seen.insert(o.entry.hash) {
                                got = Some((id, o, limit));
                                break;
                            }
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
                            permit.send(Inbound { from: id, hash: e.hash, pads, zone: e.zone, entry_at: e.entry_at });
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
                    for id in ids {
                        let iv = st.scorer.poll_interval(&id);
                        let p = st.peers.get_mut(&id).unwrap();
                        if p.polling || iv.is_none() || p.next_poll.is_some_and(|t| t > now) {
                            continue;
                        }
                        p.polling = true;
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
                            Err(_) => None,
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

        // Status.
        let s = sh.clone();
        tasks.push(tokio::spawn(async move {
            loop {
                tokio::time::sleep(s.cfg.status_every).await;
                println!("{}", s.status());
            }
        }));

        let addr = ep.addr();
        Ok((Node { router, addr, sh, tasks }, Ends { rx, fb, out }))
    }

    pub fn status(&self) -> String {
        self.sh.status()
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
        }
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
        let mk = |hash: u8, frames: u32| Entry { seq: 1, hash: [hash; 32], frames, novelty: 1.0, zone: 0, entry_at: 0 };
        st.offer(peer, mk(1, 0), signed.clone(), None, 1000);
        st.offer(peer, mk(2, 1001), signed.clone(), None, 1000);
        assert!(st.peers[&peer].pending.is_empty());
        st.offer(peer, mk(3, 1000), signed, None, 1000);
        assert_eq!(st.peers[&peer].pending.len(), 1);
    }
}
