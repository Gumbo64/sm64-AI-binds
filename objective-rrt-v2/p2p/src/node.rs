//! The network side: an iroh endpoint running gossip and the oss2-p2p
//! protocol (see `wire`), tasks that fetch, poll, publish and score, and the
//! channels to the search thread (see `bridge`).

use std::collections::{HashMap, HashSet, VecDeque};
use std::net::{Ipv4Addr, SocketAddrV4};
use std::sync::{Arc, Mutex};
use std::time::{Duration, Instant};

use anyhow::{Context, Result, anyhow};
use futures_lite::StreamExt;
use iroh::address_lookup::memory::MemoryLookup;
use iroh::endpoint::{Connection, presets};
use iroh::protocol::{AcceptError, ProtocolHandler, Router};
use iroh::{Endpoint, EndpointAddr, EndpointId, RelayMode, SecretKey};
use iroh_gossip::{Event, Gossip, GossipSender, TopicId};
use rand::SeedableRng;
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

#[derive(Default)]
struct Peer {
    addr: Option<EndpointAddr>,
    last_seq: u64,
    pending: VecDeque<Entry>,
    next_poll: Option<Instant>,
    polling: bool,
    /// Feed polls failed in a row (dropped after `MAX_POLL_FAILS`).
    poll_fails: u32,
}

#[derive(Default, Debug, Clone, Copy)]
pub struct Stats {
    pub announces: u64,
    pub fetched: u64,
    pub fetch_failed: u64,
    pub published: u64,
    pub served: u64,
    pub played: u64,
    pub frames_in: u64,
    pub gain: f64,
    /// Stages peers' replays reached first, and frames they reached stages sooner by.
    pub reached: u64,
    pub ms_saved: u64,
    /// Foreign frames spent on peers not yet measured.
    pub explore_frames: u64,
}

struct State {
    me: EndpointId,
    seq: u64,
    outbox: VecDeque<Entry>,
    blobs: HashMap<Hash, Vec<u8>>,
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

    fn offer(&mut self, id: EndpointId, e: Entry) {
        if self.seen.contains(&e.hash) || self.scorer.tuned_out(&id) {
            return;
        }
        let Some(p) = self.peers.get_mut(&id) else { return };
        if p.pending.iter().any(|x| x.hash == e.hash) {
            return;
        }
        if p.pending.len() >= PENDING {
            p.pending.pop_front();
        }
        p.pending.push_back(e);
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
    /// One open connection per peer, reused across requests.
    conns: Arc<Mutex<HashMap<EndpointId, Connection>>>,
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

    /// The peer's open connection, or a new one.
    async fn conn(&self, id: EndpointId) -> Result<Connection> {
        if let Some(c) = self.conns.lock().unwrap().get(&id)
            && c.close_reason().is_none()
        {
            return Ok(c.clone());
        }
        let addr = self.lock().peers.get(&id).and_then(|p| p.addr.clone()).unwrap_or_else(|| EndpointAddr::new(id));
        let c = self.ep.connect(addr, ALPN).await?;
        self.conns.lock().unwrap().insert(id, c.clone());
        Ok(c)
    }

    /// One request on its own stream of the peer's connection; a stale
    /// cached connection is replaced and the request tried once more.
    async fn request(&self, id: EndpointId, req: &Req) -> Result<Resp> {
        let once = async || {
            let conn = self.conn(id).await?;
            let r = async {
                let (mut send, mut recv) = conn.open_bi().await?;
                send.write_all(&postcard::to_stdvec(req)?).await?;
                send.finish()?;
                let bytes = recv.read_to_end(64 << 20).await?;
                Ok::<_, anyhow::Error>(postcard::from_bytes(&bytes)?)
            }
            .await;
            if r.is_err() {
                self.conns.lock().unwrap().remove(&id);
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

    fn forget(&self, id: &EndpointId) {
        if let Some(c) = self.conns.lock().unwrap().remove(id) {
            c.close(0u32.into(), b"bye");
        }
    }

    fn answer(&self, req: Req) -> Resp {
        let mut st = self.lock();
        st.stats.served += 1;
        match req {
            Req::Feed { since, max } => {
                let mut entries: Vec<Entry> = st.outbox.iter().filter(|e| e.seq > since).cloned().collect();
                entries = entries.split_off(entries.len().saturating_sub(max.min(256) as usize));
                let refer = st.scorer.top(3).into_iter().filter_map(|k| st.peers.get(&k)?.addr.clone()).collect();
                Resp::Feed { entries, refer }
            }
            Req::Get { hash } => Resp::Replay(st.blobs.get(&hash).cloned()),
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
            blobs: HashMap::new(),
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
        let sh = Shared { st: Arc::new(Mutex::new(st)), ep: ep.clone(), lookup, cfg: cfg.clone(), conns: Arc::default() };
        let router = Router::builder(ep.clone()).accept(iroh_gossip::ALPN, gossip.clone()).accept(ALPN, sh.clone()).spawn();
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
                        st.offer(from, a.entry);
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
                    let e = {
                        let mut st = s.lock();
                        if !st.seen.insert(hash) {
                            continue;
                        }
                        st.seq += 1;
                        let e = Entry { seq: st.seq, hash, frames: p.pads.len() as u32, novelty: p.novelty };
                        st.blobs.insert(hash, z);
                        st.outbox.push_back(e.clone());
                        if st.outbox.len() > OUTBOX {
                            let old = st.outbox.pop_front().unwrap();
                            st.blobs.remove(&old.hash);
                        }
                        st.stats.published += 1;
                        e
                    };
                    best.get_or_insert(e);
                }
                if let Some(entry) = best {
                    let a = Announce { addr: s.ep.addr(), entry, nonce: rand::random() };
                    if let Ok(b) = wire::sign(s.ep.secret_key(), &a) {
                        let _ = g.broadcast(b.into()).await;
                    }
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
                        while let Some(e) = st.peers.get_mut(&id).unwrap().pending.pop_back() {
                            if e.frames <= limit && st.seen.insert(e.hash) {
                                got = Some((id, e, limit));
                                break;
                            }
                        }
                    }
                    got
                };
                let Some((id, e, limit)) = choice else {
                    drop(permit);
                    tokio::time::sleep(Duration::from_millis(250)).await;
                    continue;
                };
                let s = s.clone();
                tokio::spawn(async move {
                let r = s.request(id, &Req::Get { hash: e.hash }).await.and_then(|r| match r {
                    Resp::Replay(Some(z)) => wire::unpack(&e.hash, &z, limit),
                    _ => Err(anyhow!("not served")),
                });
                match r {
                    Ok(pads) => {
                        s.lock().stats.fetched += 1;
                        permit.send(Inbound { from: id, hash: e.hash, pads });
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
                            if let Ok(Resp::Feed { entries, refer }) = r {
                                if let Some(m) = entries.iter().map(|e| e.seq).max() {
                                    st.peers.get_mut(&id).unwrap().last_seq = m;
                                }
                                for e in entries {
                                    st.offer(id, e);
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
                if s.cfg.verbose {
                    println!(
                        "p2p: played {} from {}: {}f +{}({:.1}) ^{} -{}f stages +{} -{}f gain {:.1} -> peer {:.2}/kf{}",
                        hex(&f.hash),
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
            "p2p: {} peers, own {:.2}/kf | out: published {} served {} | in: announces {} fetched {} (failed {}) played {} ({}kf, gain {:.0}, stages +{} -{}f, {} groups) | {}",
            st.peers.len(),
            st.own_rate(),
            t.published,
            t.served,
            t.announces,
            t.fetched,
            t.fetch_failed,
            t.played,
            t.frames_in / 1000,
            t.gain,
            t.reached,
            t.ms_saved,
            st.touched_all.len(),
            list.join(" ")
        )
    }
}
