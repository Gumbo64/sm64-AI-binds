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

#[derive(Default)]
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
    seen: HashSet<Hash>,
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
    /// Adds or updates a peer; `signed` addresses (the peer's own announce, a
    /// ticket) replace a known one, others only fill a gap. False if not new.
    fn learn(&mut self, id: EndpointId, addr: Option<EndpointAddr>, boost: f64, signed: bool) -> bool {
        if id == self.me {
            return false;
        }
        let new = !self.peers.contains_key(&id);
        if new && self.peers.len() >= MAX_PEERS {
            return false;
        }
        let p = self.peers.entry(id).or_default();
        if addr.is_some() && (signed || p.addr.is_none()) {
            p.addr = addr;
        }
        if new {
            p.next_poll = Some(Instant::now());
            self.scorer.add(id, boost);
        }
        new
    }

    /// A replay authored by `id`, offered by `holder` if it was relayed.
    fn offer(&mut self, id: EndpointId, e: Entry, signed: Arc<Vec<u8>>, holder: Option<EndpointId>) {
        if self.seen.contains(&e.hash) || self.scorer.tuned_out(&id) {
            return;
        }
        let Some(p) = self.peers.get_mut(&id) else { return };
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
        let new = self.lock().learn(id, addr.clone(), boost, signed);
        if let Some(a) = addr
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
        tokio::time::timeout(Duration::from_secs(10), fut).await.map_err(|_| anyhow!("timed out"))?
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
            send.write_all(&resp).await.map_err(AcceptError::from_err)?;
            send.finish()?;
        }
        Ok(())
    }
}

pub struct Node {
    pub router: Router,
    pub addr: EndpointAddr,
    sh: Shared,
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
            seen: HashSet::new(),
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

        // Gossip: learn peers and their announced replays.
        let s = sh.clone();
        tokio::spawn(async move {
            while let Some(ev) = grx.next().await {
                match ev {
                    Ok(Event::Received(m)) => {
                        let Ok((from, a)) = wire::verify(&m.content) else { continue };
                        s.learn(from, Some(a.addr), 0.0, true);
                        let mut st = s.lock();
                        st.stats.announces += 1;
                        st.offer(from, a.entry, Arc::new(m.content.to_vec()), None);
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
        });

        // Publish what the search hands us: all into the feed, the best one gossiped.
        let s = sh.clone();
        let g = gtx.clone();
        tokio::spawn(async move {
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
        });

        // Fetch: whenever the search can take a replay, choose whose.
        let s = sh.clone();
        tokio::spawn(async move {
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
                            if o.entry.frames <= limit && st.seen.insert(o.entry.hash) {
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
                // Relayers first: that spreads the load off popular authors,
                // and works when the author has gone.
                let mut r = Err(anyhow!("no providers"));
                for p in providers {
                    r = s.get_blob(p, e.hash, wire::max_packed(limit)).await.and_then(|z| Ok((p, wire::unpack(&e.hash, &z, limit)?, z)));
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
                            st.stats.fetch_failed += 1;
                            st.seen.remove(&e.hash);
                            st.scorer.fail(id, (e.frames as u64).max(MIN_CHARGE));
                        }
                        if s.cfg.verbose {
                            eprintln!("p2p: fetch from {}: {err}", id.fmt_short());
                        }
                    }
                }
                });
            }
        });

        // Poll feeds: better peers more often; tuned-out peers not at all.
        let s = sh.clone();
        let g: GossipSender = gtx.clone();
        tokio::spawn(async move {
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
                        let r = s.request(id, &Req::Feed { since, max: 32 }).await;
                        let mut new_peers = Vec::new();
                        let mut announces = Vec::new();
                        {
                            let mut st = s.lock();
                            // Referrals from a measured peer at least half as good
                            // as the best start with a better prior.
                            let good = st.scorer.proven(&id) && st.scorer.mean(&id) >= 0.5 * st.scorer.best_mean();
                            let iv = st.scorer.poll_interval(&id).unwrap_or(st.scorer.p.poll_max);
                            let ok = matches!(r, Ok(Resp::Feed { .. }));
                            let p = st.peers.get_mut(&id).unwrap();
                            p.poll_fails = if ok { 0 } else { p.poll_fails + 1 };
                            if p.poll_fails >= MAX_POLL_FAILS && p.pending.is_empty() {
                                // Gone (or never reachable): forget it.
                                st.peers.remove(&id);
                                st.scorer.remove(&id);
                                drop(st);
                                s.forget(&id);
                                return;
                            }
                            if let Ok(Resp::Feed { items, next, refer }) = r {
                                st.peers.get_mut(&id).unwrap().last_seq = next;
                                for b in items {
                                    if let Ok((author, a)) = wire::verify(&b) {
                                        announces.push((author, a, Arc::new(b)));
                                    }
                                }
                                let boost = if good { 1.0 } else { 0.0 };
                                for a in refer.into_iter().take(MAX_REFER) {
                                    new_peers.push((a, boost));
                                }
                            }
                            let p = st.peers.get_mut(&id).unwrap();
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
                            s.lock().offer(author, a.entry, signed, Some(id));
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
        });

        // Score what the search reports.
        let s = sh.clone();
        tokio::spawn(async move {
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
                st.scorer.observe(f.from, gain, charge);
                st.stats.played += 1;
                st.stats.frames_in += charge;
                st.touched.entry(f.from).or_default().extend(f.groups.iter().copied());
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
        });

        // Status.
        let s = sh.clone();
        tokio::spawn(async move {
            loop {
                tokio::time::sleep(s.cfg.status_every).await;
                println!("{}", s.status());
            }
        });

        let addr = ep.addr();
        Ok((Node { router, addr, sh }, Ends { rx, fb, out }))
    }

    pub fn status(&self) -> String {
        self.sh.status()
    }

    pub fn stats(&self) -> Stats {
        self.sh.lock().stats
    }

    pub async fn shutdown(self) -> Result<()> {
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
