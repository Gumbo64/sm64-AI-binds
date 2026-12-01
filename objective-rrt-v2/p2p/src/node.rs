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

use crate::bridge::{Feedback, Inbound, Publish};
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
            probation_frames: 200_000,
            status_every: Duration::from_secs(15),
            verbose: true,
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
}

const OUTBOX: usize = 512;
const PENDING: usize = 64;

impl State {
    fn learn(&mut self, id: EndpointId, addr: Option<EndpointAddr>, boost: f64) -> bool {
        if id == self.me {
            return false;
        }
        let new = !self.peers.contains_key(&id);
        let p = self.peers.entry(id).or_default();
        if addr.is_some() {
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
    }
}

#[derive(Clone)]
struct Shared {
    st: Arc<Mutex<State>>,
    ep: Endpoint,
    lookup: MemoryLookup,
    cfg: Arc<Config>,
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

    fn learn(&self, id: EndpointId, addr: Option<EndpointAddr>, boost: f64) -> bool {
        if let Some(a) = &addr
            && a.id != self.ep.id()
        {
            self.lookup.add_endpoint_info(a.clone());
        }
        self.lock().learn(id, addr, boost)
    }

    async fn request(&self, id: EndpointId, req: &Req) -> Result<Resp> {
        let addr = self.lock().peers.get(&id).and_then(|p| p.addr.clone()).unwrap_or_else(|| EndpointAddr::new(id));
        let fut = async {
            let conn = self.ep.connect(addr, ALPN).await?;
            let (mut send, mut recv) = conn.open_bi().await?;
            send.write_all(&postcard::to_stdvec(req)?).await?;
            send.finish()?;
            let bytes = recv.read_to_end(64 << 20).await?;
            conn.close(0u32.into(), b"");
            Ok::<_, anyhow::Error>(postcard::from_bytes(&bytes)?)
        };
        tokio::time::timeout(Duration::from_secs(20), fut).await.map_err(|_| anyhow!("timed out"))?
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
            let bytes = recv.read_to_end(4096).await.map_err(AcceptError::from_err)?;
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
    pub out: mpsc::UnboundedSender<Vec<Publish>>,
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
        let st = State {
            me: ep.id(),
            seq: 0,
            outbox: VecDeque::new(),
            blobs: HashMap::new(),
            peers: HashMap::new(),
            scorer: Scorer::new(cfg.score),
            seen: HashSet::new(),
            last_decay: Instant::now(),
            stats: Stats::default(),
        };
        let cfg = Arc::new(cfg);
        let sh = Shared { st: Arc::new(Mutex::new(st)), ep: ep.clone(), lookup, cfg: cfg.clone() };
        let router = Router::builder(ep.clone()).accept(iroh_gossip::ALPN, gossip.clone()).accept(ALPN, sh.clone()).spawn();
        for a in &cfg.join {
            sh.learn(a.id, Some(a.clone()), 0.0);
        }
        let (gtx, mut grx) = gossip.subscribe(topic_id(&cfg.topic), cfg.join.iter().map(|a| a.id).collect()).await?.split();

        let (in_tx, rx) = mpsc::channel::<Inbound>(2);
        let (fb, mut fb_rx) = mpsc::unbounded_channel::<Feedback>();
        let (out, mut out_rx) = mpsc::unbounded_channel::<Vec<Publish>>();

        // Gossip: learn peers and their announced replays.
        let s = sh.clone();
        tokio::spawn(async move {
            while let Some(ev) = grx.next().await {
                match ev {
                    Ok(Event::Received(m)) => {
                        let Ok((from, a)) = wire::verify(&m.content) else { continue };
                        s.learn(from, Some(a.addr), 0.0);
                        let mut st = s.lock();
                        st.stats.announces += 1;
                        st.offer(from, a.entry);
                    }
                    Ok(Event::NeighborUp(id)) => {
                        s.learn(id, None, 0.0);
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
            while let Some(batch) = out_rx.recv().await {
                let mut best = None;
                for p in batch {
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
                let Ok(permit) = in_tx.reserve().await else { return };
                let choice = {
                    let mut st = s.lock();
                    st.decay();
                    let cands: Vec<EndpointId> = st.peers.iter().filter(|(_, p)| !p.pending.is_empty()).map(|(k, _)| *k).collect();
                    let mut got = None;
                    if let Some(id) = st.scorer.pick(&cands, &mut rng) {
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
                        s.lock().stats.fetch_failed += 1;
                        if s.cfg.verbose {
                            eprintln!("p2p: fetch from {}: {err}", id.fmt_short());
                        }
                    }
                }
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
                            let mean = st.scorer.mean(&id);
                            let iv = st.scorer.poll_interval(&id).unwrap_or(st.scorer.p.poll_max);
                            if let Ok(Resp::Feed { entries, refer }) = r {
                                if let Some(m) = entries.iter().map(|e| e.seq).max() {
                                    st.peers.get_mut(&id).unwrap().last_seq = m;
                                }
                                for e in entries {
                                    st.offer(id, e);
                                }
                                // Referrals from a peer as good as the prior or better start ahead.
                                let boost = if mean >= 1.0 { 1.0 } else { 0.0 };
                                for a in refer {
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
                            if s.learn(id, Some(a), boost) {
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
                let mut st = s.lock();
                st.decay();
                st.scorer.observe(f.from, gain, f.frames);
                st.stats.played += 1;
                st.stats.frames_in += f.frames;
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
                format!("{}[{tag} {:.2}/kf {}r {:.0}g {}kf q{}]", id.fmt_short(), st.scorer.mean(id), sc.replays, sc.total_gain, sc.total_frames / 1000, p.pending.len())
            })
            .collect();
        format!(
            "p2p: {} peers | out: published {} served {} | in: announces {} fetched {} (failed {}) played {} ({}kf, gain {:.0}, stages +{} -{}f) | {}",
            st.peers.len(),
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
            list.join(" ")
        )
    }
}
