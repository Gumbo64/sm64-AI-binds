//! `oss2-p2p [p2p options] <atlas_search arguments>`: an `atlas_search` run
//! (same arguments and mode defaults) that swaps replays with peers.
//!
//! p2p options:
//! - `--join <ticket>` (repeatable): a peer to start from (each node prints its ticket).
//! - `--topic <name>` (default `sm64-us` or `sm64-jp` from the ROM).
//! - `--local`: no relays or DNS lookup (same machine / LAN).
//! - `--port <n>`: UDP port (default any).
//! - `--key <file>`: keep the node's identity in this file (made if missing).
//! - `--budget <f>`: foreign frames per own frame (default 0.15).
//! - `--warmup <frames>`: foreign frames allowed on top (default 60000).
//! - `--publish-secs <s>`, `--publish-k <n>`: a round of up to n replays every s (20, 8).
//! - `--min-saved <frames>`: smallest improvement worth sharing (15).
//! - `--ingest-ms <ms>`: time per search step for playing peers' replays (30).
//! - `--w-add`, `--w-improve`, `--w-sec`, `--w-reach`, `--w-ms-sec`, `--dense`:
//!   gain weights (1 per new bucket, 0.25 per faster one, 1 per second saved,
//!   25 per stage reached first, 5 per second a stage is reached sooner; new
//!   buckets in a group of n are worth 100/(100+n)). See `score::Weights`.
//! - `--explore <f>`: share of fetches for unmeasured peers (0.2).
//! - `--half-life <s>`: score decay (900).
//! - `--probation <frames>`: longest replay from an unmeasured peer (20000).
//! - `--vs-own <f>`: fetch from a measured peer only if its sampled gain per
//!   frame is at least f times our own search's (0.5).
//! - `--ticket-file <file>`: also write this node's ticket there.
//! - `--quiet`: no line per played replay.
//! - `--no-slices`: always play peers' replays whole (no zone slices).

use std::time::Duration;

use anyhow::{Context, Result};
use oss2_p2p::bridge::{Bridge, Opts};
use oss2_p2p::node::{self, Config, Node};

fn p2p_help() -> &'static str {
    concat!(
        "oss2-p2p — Distributed OSS2 Atlas-Directive Search over Iroh P2P\n\n",
        "USAGE:\n",
        "  oss2-p2p [P2P OPTIONS] [atlas_search OPTIONS] [--atlas] <atlas.json> [minutes] [seed]\n\n",
        "P2P OPTIONS:\n",
        "  --join <ticket>         Connect to an existing peer (repeatable)\n",
        "  --topic <name>          Gossip topic (default: sm64-us or sm64-jp from ROM)\n",
        "  --local                 Skip Iroh relays & DNS (same machine / LAN)\n",
        "  --port <n>              UDP bind port (default: ephemeral)\n",
        "  --key <file>            Persistent 32-byte Ed25519 identity key file\n",
        "  --ticket-file <file>    Write this peer's Iroh ticket to a file\n",
        "  --budget <f>            Foreign frames allowed per own frame (default: 0.15)\n",
        "  --warmup <frames>       Extra foreign frame budget at startup (default: 60000)\n",
        "  --publish-secs <s>      Publish round interval in seconds (default: 20)\n",
        "  --publish-k <n>         Max replays published per round (default: 8)\n",
        "  --min-saved <frames>    Minimum frame improvement worth sharing (default: 15)\n",
        "  --ingest-ms <ms>        Max ms per search step replaying peer inputs (default: 30)\n",
        "  --explore <f>           Budget share for unmeasured peers (default: 0.20)\n",
        "  --vs-own <f>            Min peer gain/kf ratio vs own search (default: 0.50)\n",
        "  --half-life <s>         Peer score decay half-life in seconds (default: 900)\n",
        "  --probation <frames>    Max replay length accepted from unmeasured peer (default: 20000)\n",
        "  --no-slices             Always play peer replays from power-on (disable zone slices)\n",
        "  --quiet                 Suppress per-replay ingest log lines\n\n",
        "COPY-PASTE LOCAL 2-PEER RECIPE:\n",
        "  # Peer 1 (prints `p2p: endpoint <id> ticket <ticket>` and writes /tmp/p1.ticket):\n",
        "  ./target/release/oss2-p2p --local --ticket-file /tmp/p1.ticket \\\n",
        "    --atlas oss2/atlases/star120_jp.json 10 --rom ../baserom.jp.z64 \\\n",
        "    --threads 2 --export-m64 runs/p1/best.m64 --out runs/p1\n\n",
        "  # Peer 2 (joins Peer 1 via ticket, same unified mode-free CLI flags):\n",
        "  ./target/release/oss2-p2p --local --join \"$(cat /tmp/p1.ticket)\" \\\n",
        "    --atlas oss2/atlases/star120_jp.json 10 1 --rom ../baserom.jp.z64 \\\n",
        "    --threads 2 --export-m64 runs/p2/best.m64 --out runs/p2\n\n",
        "All remaining options (including --export-m64, --load-m64, --guide-m64, --threads, etc.)\n",
        "are forwarded to `atlas_search`.\n"
    )
}

fn main() -> Result<()> {
    let raw_args: Vec<String> = std::env::args().collect();
    if raw_args.iter().skip(1).any(|a| a == "-h" || a == "--help") {
        print!("{}", p2p_help());
        return Ok(());
    }
    let mut cfg = Config::default();
    let mut o = Opts::default();
    let mut explicit_topic = false;
    let mut ticket_file = None;
    let mut rest = Vec::new();
    let mut it = raw_args.into_iter();
    rest.push(it.next().unwrap_or_default());
    while let Some(a) = it.next() {
        let mut val = || it.next().with_context(|| format!("{a} needs a value"));
        match a.as_str() {
            "--join" => cfg.join.push(node::parse_ticket(&val()?)?),
            "--topic" => {
                cfg.topic = val()?;
                explicit_topic = true;
            }
            "--local" => cfg.local = true,
            "--port" => cfg.port = val()?.parse()?,
            "--key" => {
                let p = val()?;
                cfg.key = match std::fs::read(&p) {
                    Ok(b) => iroh::SecretKey::from_bytes(&b.as_slice().try_into().context("key file: 32 bytes")?),
                    Err(_) => {
                        std::fs::write(&p, cfg.key.to_bytes())?;
                        cfg.key.clone()
                    }
                }
            }
            "--budget" => o.budget = val()?.parse()?,
            "--warmup" => o.warmup = val()?.parse()?,
            "--publish-secs" => o.period = Duration::from_secs_f64(val()?.parse()?),
            "--publish-k" => o.k = val()?.parse()?,
            "--min-saved" => o.min_saved = val()?.parse()?,
            "--ingest-ms" => o.ingest_time = Duration::from_millis(val()?.parse()?),
            "--w-add" => o.weights.add = val()?.parse()?,
            "--w-improve" => o.weights.improve = val()?.parse()?,
            "--w-sec" => o.weights.per_sec = val()?.parse()?,
            "--w-reach" => o.weights.reach = val()?.parse()?,
            "--w-ms-sec" => o.weights.ms_sec = val()?.parse()?,
            "--dense" => o.weights.dense = val()?.parse()?,
            "--explore" => cfg.score.explore = val()?.parse()?,
            "--vs-own" => cfg.score.vs_own = val()?.parse()?,
            "--half-life" => cfg.score.half_life = Duration::from_secs_f64(val()?.parse()?),
            "--probation" => cfg.probation_frames = val()?.parse()?,
            "--ticket-file" => ticket_file = Some(val()?),
            "--quiet" => cfg.verbose = false,
            "--no-slices" => o.slices = false,
            _ => rest.push(a),
        }
    }
    cfg.weights = o.weights;
    cfg.max_frames = o.max_frames;
    (cfg.budget, cfg.warmup) = (o.budget, o.warmup);
    // As `atlas_search` takes them (its mode defaults, `--directives`).
    let args = oss2::run::Args::parse(oss2::run::atlas_args(rest).into_iter())?;
    if !explicit_topic {
        let rom = oss2::run::rom_at(args.rom.as_deref())?;
        if let Some(v) = sm64_binds::RomVersion::detect(&rom) {
            cfg.topic = format!("sm64-{}", v.as_str());
        }
    }

    // The network needs little: one worker thread.
    let rt = tokio::runtime::Builder::new_multi_thread().worker_threads(1).enable_all().build()?;
    let (node, ends) = rt.block_on(Node::start(cfg))?;
    let t = node::ticket(&node.addr);
    println!("p2p: endpoint {} ticket {t}", node.addr.id);
    if let Some(f) = ticket_file {
        std::fs::write(f, &t)?;
    }
    let mut bridge = Bridge::new(o, ends.rx, ends.fb, ends.out);
    let res = oss2::run::run_with(args, false, &mut |s| bridge.step(s));
    println!("{}", node.status());
    println!("p2p: foreign frames {}", bridge.foreign_frames);
    rt.block_on(node.shutdown())?;
    res
}
