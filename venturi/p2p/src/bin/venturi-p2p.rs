//! `venturi-p2p [p2p options] <atlas_search arguments>`: an `atlas_search` run
//! (same arguments and mode defaults) that swaps replays with peers.
//!
//! p2p options:
//! - `--join <ticket>` (repeatable): a peer to start from (each node prints its ticket).
//! - `--topic <name>` (default `sm64-us` or `sm64-jp` from the ROM).
//! - `--local`: no relays or DNS lookup (same machine / LAN).
//! - `--port <n>`: UDP port (default any).
//! - `--secret-key <file>` (alias `--key`): keep the node's identity (32 raw
//!   bytes) in this file, made 0600 if missing, refused if malformed: a seed
//!   keeps one endpoint id, and a ticket that still works, across restarts.
//! - `--ticket-out <file>` (alias `--ticket-file`): write this node's ticket there.
//! - `--join-url <http(s) url>` (repeatable): a page with a ticket (one line, or
//!   JSON `{"ticket", "atlas_url"?, "topic"?}`); `--atlas-url <url>`, `--builtin-atlas <name>`.
//! - `--seed-only`: no search, no ROM: a bootstrap/relay peer.
//! - `--threads auto|all|<n>`, `--priority low|normal`; RAM budget from the machine.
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
//! - `--quiet`: no line per played replay.
//! - `--no-slices`: always play peers' replays whole (no zone slices).

use std::path::Path;
use std::time::Duration;

use anyhow::{Context, Result};
use venturi_p2p::atlas::TempAtlas;
use venturi_p2p::bridge::{Bridge, Opts};
use venturi_p2p::fetch;
use venturi_p2p::keyfile;
use venturi_p2p::node::{self, Config, Node};
use venturi_p2p::sys::{self, Priority};
use sm64_binds::RomVersion;

fn p2p_help() -> &'static str {
    concat!(
        "venturi-p2p — Distributed Venturi Atlas-Directive Search over Iroh P2P\n\n",
        "USAGE:\n",
        "  venturi-p2p [P2P OPTIONS] [atlas_search OPTIONS] [--atlas] <atlas.json> [minutes] [seed]\n\n",
        "P2P OPTIONS:\n",
        "  --join <ticket>         Connect to an existing peer (repeatable)\n",
        "  --topic <name>          Gossip topic (default: sm64-us or sm64-jp from ROM)\n",
        "  --local                 Skip Iroh relays & DNS (same machine / LAN)\n",
        "  --port <n>              UDP bind port (default: ephemeral)\n",
        "  --secret-key <file>     Keep this peer's identity (32 raw bytes) in <file>: created with\n",
        "                          mode 0600 if missing, refused if malformed, never printed. A seed\n",
        "                          with a fixed key keeps its endpoint id across restarts (alias: --key)\n",
        "  --ticket-out <file>     Write this peer's ticket to <file> (alias: --ticket-file). With\n",
        "                          --secret-key (not --local) it holds only id + relay, so it survives\n",
        "                          restarts; with --local also pass --port for a stable ticket\n",
        "  --join-url <url>        Fetch a ticket over http(s) (20 s, 16 KiB max; repeatable): one line,\n",
        "                          or JSON {\"ticket\", \"atlas_url\"?, \"topic\"?}. Explicit flags win\n",
        "  --atlas-url <url>       Fetch the atlas JSON over http(s) (20 s, 8 MiB max) instead of a file\n",
        "  --builtin-atlas <name>  Use an atlas embedded in the binary: star16_moatwarp_jp, star120_jp\n",
        "  --seed-only             Bootstrap/relay peer: no search, no ROM, almost no CPU; Ctrl-C stops it\n",
        "                          (needs --topic, or an atlas to take the version from)\n",
        "  --threads <auto|all|N>  Search threads. auto (default): all cores but one on 4+ cores, else all;\n",
        "                          all: every core. Overrides RAYON_NUM_THREADS; unset flag keeps that env\n",
        "  --priority <low|normal> OS priority (default: low = nice +10 / below-normal on Windows)\n",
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
        "  --no-best               Neither ask peers for their best replays nor serve ours. By default each\n",
        "                          peer is asked once when it first connects (and again after a real\n",
        "                          disconnect, at most every 10 min); the replay is played through our own\n",
        "                          archive in short slices, charged to its sender like any other\n",
        "  --refresh-every <s>     Every <s> s (default 60, 0 = off) announce one off-route bucket's replay\n",
        "                          and our best completion again (entry only); accept one refresh per\n",
        "                          author per interval, within 3% of our own frames\n",
        "  --get-best <out.m64>    One shot: ask the --join peers for their best, write it to <out.m64>,\n",
        "                          print author, frames and whether replaying it on a ROM verified it\n",
        "                          (without a ROM: written, clearly marked unverified), and exit\n",
        "  --no-slices             Always play peer replays from power-on (disable zone slices)\n",
        "  --quiet                 Suppress per-replay ingest log lines\n\n",
        "COPY-PASTE LOCAL 2-PEER RECIPE:\n",
        "  # Peer 1 (prints `p2p: endpoint <id> ticket <ticket>` and writes /tmp/p1.ticket):\n",
        "  ./target/release/venturi-p2p --local --ticket-out /tmp/p1.ticket \\\n",
        "    --atlas engine/atlases/star120_jp.json 10 --rom ../baserom.jp.z64 \\\n",
        "    --threads 2 --export-m64 runs/p1/best.m64 --out runs/p1\n\n",
        "  # Peer 2 (joins Peer 1 via ticket, same unified mode-free CLI flags):\n",
        "  ./target/release/venturi-p2p --local --join \"$(cat /tmp/p1.ticket)\" \\\n",
        "    --atlas engine/atlases/star120_jp.json 10 1 --rom ../baserom.jp.z64 \\\n",
        "    --threads 2 --export-m64 runs/p2/best.m64 --out runs/p2\n\n",
        "ROM: without --rom, OSS_ROM or SM64_ROM, `.`, `..` and $HOME are searched (not recursively) for a\n",
        ".z64/.v64/.n64 whose SHA-1 is the US or JP retail ROM the atlas needs; .v64/.n64 are\n",
        "byte-swapped in memory. RAM: --save-budget-mb / OSS_SAVE_BUDGET_MB, else clamp(available/5, 128, 2048) MB.\n\n",
        "All remaining options (including --export-m64, --load-m64, --guide-m64, --save-budget-mb, etc.)\n",
        "are forwarded to `atlas_search`.\n"
    )
}

/// The game version an atlas file is for (no `"version"` means US).
fn atlas_version(path: &str) -> Option<RomVersion> {
    let v: serde_json::Value = serde_json::from_str(&std::fs::read_to_string(path).ok()?).ok()?;
    match v.get("version").and_then(|v| v.as_str()) {
        None => Some(RomVersion::Us),
        Some(s) => [RomVersion::Us, RomVersion::Jp].into_iter().find(|r| r.as_str().eq_ignore_ascii_case(s)),
    }
}

/// The atlas named in the arguments: `--atlas`/`--schema <file>`, else the
/// first bare `*.json` argument.
fn atlas_arg(rest: &[String]) -> Option<String> {
    let flagged = rest.iter().position(|a| a == "--atlas" || a == "--schema").and_then(|i| rest.get(i + 1));
    flagged.or_else(|| rest.iter().skip(1).find(|a| !a.starts_with('-') && a.ends_with(".json"))).cloned()
}

fn env_set(k: &str) -> bool {
    std::env::var(k).is_ok_and(|v| !v.is_empty())
}

/// Writes `text` to `path` through a temp file, so a reader never sees half a ticket.
fn write_atomic(path: &str, text: &str) -> Result<()> {
    let tmp = format!("{path}.tmp{}", std::process::id());
    std::fs::write(&tmp, text).with_context(|| format!("writing {tmp}"))?;
    std::fs::rename(&tmp, path).with_context(|| format!("writing {path}"))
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
    let (mut ticket_out, mut stable_key) = (None, false);
    let (mut join_urls, mut atlas_url, mut builtin_atlas) = (Vec::new(), None, None);
    let (mut seed_only, mut threads, mut priority) = (false, None, Priority::Low);
    let (mut no_best, mut refresh_every, mut get_best) = (false, None::<Duration>, None::<String>);
    let mut rest = Vec::new();
    let mut it = raw_args.into_iter();
    rest.push(it.next().unwrap_or_default());
    while let Some(a) = it.next() {
        let mut val = || it.next().with_context(|| format!("{a} needs a value"));
        match a.as_str() {
            "--join" => cfg.join.push(node::parse_ticket(&val()?)?),
            "--join-url" => join_urls.push(val()?),
            "--atlas-url" => atlas_url = Some(val()?),
            "--builtin-atlas" => builtin_atlas = Some(val()?),
            "--seed-only" => seed_only = true,
            "--threads" => threads = Some(sys::parse_threads(&val()?)?),
            "--priority" => priority = sys::parse_priority(&val()?)?,
            "--topic" => {
                cfg.topic = val()?;
                fetch::check_topic(&cfg.topic)?;
                explicit_topic = true;
            }
            "--local" => cfg.local = true,
            "--port" => cfg.port = val()?.parse()?,
            "--secret-key" | "--key" => {
                cfg.key = keyfile::load_or_create(Path::new(&val()?))?;
                stable_key = true;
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
            "--ticket-out" | "--ticket-file" => ticket_out = Some(val()?),
            "--quiet" => cfg.verbose = false,
            "--no-slices" => o.slices = false,
            "--no-best" => no_best = true,
            "--refresh-every" => refresh_every = Some(Duration::from_secs_f64(val()?.parse()?)),
            "--get-best" => get_best = Some(val()?),
            _ => rest.push(a),
        }
    }
    if let Some(r) = refresh_every {
        (cfg.refresh_every, o.refresh_every) = (r, r);
    }
    if no_best || seed_only || get_best.is_some() {
        // A seed has no ROM and no search: it cannot verify a replay, so it
        // neither asks nor serves one. --get-best asks by hand.
        (cfg.best, o.best) = (false, false);
    }
    if seed_only || get_best.is_some() {
        (cfg.refresh_every, o.refresh_every) = (Duration::ZERO, Duration::ZERO);
    }
    cfg.weights = o.weights;
    cfg.max_frames = o.max_frames;
    (cfg.budget, cfg.warmup) = (o.budget, o.warmup);

    // Before any thread exists (they inherit it).
    sys::set_priority(priority);

    // The network needs little: one worker thread.
    let rt = tokio::runtime::Builder::new_multi_thread().worker_threads(1).enable_all().build()?;

    // Pages we were pointed at; explicit flags win over what they say.
    let mut doc_atlas = None;
    for u in &join_urls {
        let d = rt.block_on(fetch::get_text(u, fetch::MAX_JOIN_BYTES)).context("--join-url").and_then(|t| fetch::parse_join_doc(&t))?;
        println!("p2p: join-url gave peer {}", d.ticket.id);
        cfg.join.push(d.ticket);
        if !explicit_topic && let Some(t) = d.topic {
            cfg.topic = t;
            explicit_topic = true;
        }
        doc_atlas = doc_atlas.or(d.atlas_url);
    }

    if let Some(out) = get_best {
        anyhow::ensure!(!cfg.join.is_empty(), "--get-best needs --join <ticket> (or --join-url)");
        let rom_arg = rest.iter().position(|a| a == "--rom").and_then(|i| rest.get(i + 1)).cloned();
        return run_get_best(&rt, cfg, &out, explicit_topic, rom_arg);
    }

    // An atlas that needs no file of ours (removed when this function returns).
    let have_atlas_arg = rest.iter().skip(1).any(|a| a == "--atlas" || a == "--schema");
    anyhow::ensure!(
        !(have_atlas_arg && (atlas_url.is_some() || builtin_atlas.is_some())),
        "--atlas conflicts with --atlas-url / --builtin-atlas: give one atlas"
    );
    anyhow::ensure!(atlas_url.is_none() || builtin_atlas.is_none(), "--atlas-url conflicts with --builtin-atlas: give one atlas");
    let positional_atlas = rest.iter().skip(1).any(|a| a.ends_with(".json"));
    let doc_atlas = if have_atlas_arg || positional_atlas { None } else { doc_atlas };
    let _temp_atlas = match (&builtin_atlas, &atlas_url, &doc_atlas) {
        (Some(n), _, _) => Some(TempAtlas::builtin(n)?),
        (None, Some(u), _) => Some(rt.block_on(TempAtlas::fetch(u))?),
        (None, None, Some(u)) => Some(rt.block_on(TempAtlas::fetch(u))?),
        _ => None,
    };
    if let Some(t) = &_temp_atlas {
        rest.push("--atlas".into());
        rest.push(t.path.clone());
        if !seed_only {
            // Ctrl-C / SIGTERM during the search: remove the temp atlas, then go.
            let dir = t.dir();
            rt.spawn(async move {
                wait_for_stop().await;
                let _ = std::fs::remove_dir_all(dir);
                std::process::exit(130);
            });
        }
    }

    // Resources: explicit flags and env vars first, then the machine.
    let cores = sys::cores();
    let thr = match threads {
        Some(t) => Some(sys::threads_for(t, cores)),
        None if !env_set("RAYON_NUM_THREADS") => Some(sys::auto_threads(cores)),
        None => None,
    };
    if let Some(n) = thr {
        rest.extend(["--threads".into(), n.to_string()]);
    }
    let budget_given = rest.iter().skip(1).any(|a| a == "--save-budget-mb") || env_set("OSS_SAVE_BUDGET_MB");
    let auto_budget = (!budget_given).then(|| sys::available_ram_mb().map(sys::auto_budget_mb)).flatten();
    if let Some(mb) = auto_budget {
        rest.extend(["--save-budget-mb".into(), mb.to_string()]);
    }

    let mut args = None;
    if seed_only {
        if !explicit_topic {
            // The version of the atlas, if one was given.
            let schema = atlas_arg(&rest);
            let v = schema.as_deref().and_then(atlas_version);
            let Some(v) = v else { anyhow::bail!("--seed-only needs --topic (sm64-jp or sm64-us), or an atlas to take the version from") };
            cfg.topic = format!("sm64-{}", v.as_str());
        }
    } else {
        let a = venturi::run::Args::parse(venturi::run::atlas_args(rest).into_iter())?;
        // No ROM named: find the one the atlas needs, by content.
        if a.rom.is_none() && !env_set("OSS_ROM") && !env_set("SM64_ROM") && !a.validate_atlas {
            let want = atlas_version(&a.schema);
            match venturi::rom::discover(&venturi::rom::default_dirs(), want) {
                (Some(f), _) => {
                    let swapped = if matches!(f.format, venturi::rom::Format::V64 | venturi::rom::Format::N64) { format!(", {} converted in memory", f.format.name()) } else { String::new() };
                    println!("rom: using {} ({}{swapped})", f.path.display(), f.version.as_str().to_ascii_uppercase());
                    venturi::rom::preload(f.bytes);
                }
                (None, other) => {
                    eprintln!("{}", venturi::rom::missing_message(want, &other));
                    drop(_temp_atlas); // exit() skips destructors
                    std::process::exit(2);
                }
            }
        }
        if !explicit_topic {
            let rom = venturi::run::rom_at(a.rom.as_deref())?;
            if let Some(v) = RomVersion::detect(&rom) {
                cfg.topic = format!("sm64-{}", v.as_str());
            }
        }
        // The bests we keep between runs: in the run directory, for this game
        // version and this atlas only.
        if cfg.best
            && let Some(dir) = &a.out
            && let Ok(text) = std::fs::read(&a.schema)
        {
            let h = blake3::hash(&text).to_hex();
            cfg.cache = Some((dir.into(), format!("{}-{}", cfg.topic.trim_start_matches("sm64-"), &h[..16])));
        }
        args = Some(a);
    }
    let ram = auto_budget.map_or_else(|| "as set".to_string(), |m| format!("{m} MB (auto)"));
    println!("p2p: {cores} cores, threads {}, priority {priority:?}, save budget {ram}", if seed_only { "0 (seed-only)".to_string() } else { thr.map_or_else(|| format!("{} (RAYON_NUM_THREADS)", std::env::var("RAYON_NUM_THREADS").unwrap_or_default()), |n| n.to_string()) });

    let local = cfg.local;
    let (node, ends) = rt.block_on(Node::start(cfg))?;
    // A node with a fixed key and no fixed address: id and relay only.
    let t = if stable_key && !local { node::stable_ticket(&node.addr) } else { node::ticket(&node.addr) };
    println!("p2p: endpoint {} ticket {t}", node.addr.id);
    if stable_key && local {
        println!("p2p: this --local ticket holds addresses; give --port <n> to keep it valid across restarts");
    }
    if let Some(f) = ticket_out {
        write_atomic(&f, &t)?;
    }
    let Some(args) = args else {
        println!("p2p: seed-only; Ctrl-C to stop");
        rt.block_on(wait_for_stop());
        println!("{}", node.status());
        rt.block_on(node.shutdown())?;
        return Ok(());
    };
    let mut bridge = Bridge::new(o, ends.rx, ends.fb, ends.out);
    bridge.attach(ends.side, ends.best, ends.view);
    let res = venturi::run::run_with(args, false, &mut |s| bridge.step(s));
    println!("{}", node.status());
    println!("p2p: foreign frames {}", bridge.foreign_frames);
    rt.block_on(node.shutdown())?;
    res
}

/// `--get-best`: ask, fetch, verify by replay if a ROM is found, write the .m64.
fn run_get_best(rt: &tokio::runtime::Runtime, cfg: Config, out: &str, explicit_topic: bool, rom_arg: Option<String>) -> Result<()> {
    let want = explicit_topic.then(|| cfg.topic.strip_prefix("sm64-").and_then(|v| [RomVersion::Us, RomVersion::Jp].into_iter().find(|r| r.as_str() == v))).flatten();
    let (node, _ends) = rt.block_on(Node::start(cfg))?;
    let found = rt.block_on(node.get_best(Duration::from_secs(90)));
    let _ = rt.block_on(node.shutdown());
    let f = found?;
    let kind = if f.entry.kind == venturi_p2p::wire::KIND_COMPLETION { "completion" } else { "furthest replay" };
    println!("get-best: {kind} by {} (asked {}), {} frames", f.author, f.from, f.pads.len());
    // Verify: replay it on a ROM and see where it ends.
    let rom = match rom_arg.or_else(|| std::env::var("OSS_ROM").ok().or_else(|| std::env::var("SM64_ROM").ok()).filter(|p| !p.is_empty())) {
        Some(p) => venturi::run::rom_at(Some(&p)).ok(),
        None => venturi::rom::discover(&venturi::rom::default_dirs(), want).0.map(|f| f.bytes),
    };
    if rom.is_none()
        && let Some(v) = want.and_then(|w| obrrt_core::version::Version::parse(w.as_str()))
    {
        obrrt_core::version::set(v); // the .m64 header's game version
    }
    let verdict = match rom {
        None => "UNVERIFIED (no ROM found: give --rom/OSS_ROM; the file is written as received)".to_string(),
        Some(bytes) => match verify_replay(bytes, &f.pads, f.entry.kind == venturi_p2p::wire::KIND_COMPLETION) {
            Ok(s) => format!("verified by replay: {s}"),
            Err(e) => format!("UNVERIFIED ({e})"),
        },
    };
    println!("get-best: {verdict}");
    venturi::archive::write_m64_pads(out, &f.pads)?;
    println!("get-best: wrote {out}");
    Ok(())
}

/// Plays `pads` from power-on; what the last frame shows, and the frame of the Grand Star.
fn verify_replay(rom: Vec<u8>, pads: &[sm64_binds::GamePad], completion: bool) -> Result<String> {
    let gen_ = obrrt_core::version::generator_from_bytes(rom)?;
    let mut game = gen_.create_game()?;
    let mut grand = None;
    for (i, p) in pads.iter().enumerate() {
        game.step_game(*p).map_err(|e| anyhow::anyhow!("frame {i} failed: {e}"))?;
        if grand.is_none() && venturi::speed::is_grand_star(&obrrt_core::read_state(&game, i as u32 + 1, false)) {
            grand = Some(i + 1);
        }
    }
    let st = obrrt_core::read_state(&game, pads.len() as u32, false);
    let end = match grand {
        Some(f) => format!("Grand Star at frame {f}"),
        None if completion => anyhow::bail!("claimed to be a completion but never reaches the Grand Star ({} frames, {} stars)", pads.len(), st.stars),
        None => "no Grand Star (a frontier replay)".to_string(),
    };
    Ok(format!("{} frames, ends with {} stars, {} keys, {end}", pads.len(), st.stars, st.keys))
}

/// Ctrl-C, or SIGTERM on unix (what `docker stop` and systemd send).
async fn wait_for_stop() {
    #[cfg(unix)]
    {
        use tokio::signal::unix::{SignalKind, signal};
        if let Ok(mut term) = signal(SignalKind::terminate()) {
            tokio::select! { _ = tokio::signal::ctrl_c() => {}, _ = term.recv() => {} }
            return;
        }
    }
    let _ = tokio::signal::ctrl_c().await;
}

#[cfg(test)]
mod tests {
    use super::atlas_arg;

    fn v(a: &[&str]) -> Vec<String> {
        a.iter().map(|s| s.to_string()).collect()
    }

    #[test]
    fn seed_only_finds_the_atlas_in_every_spelling() {
        assert_eq!(atlas_arg(&v(&["p", "--atlas", "a.json", "10"])).as_deref(), Some("a.json"));
        assert_eq!(atlas_arg(&v(&["p", "--schema", "b.json"])).as_deref(), Some("b.json"));
        assert_eq!(atlas_arg(&v(&["p", "c.json", "10", "1"])).as_deref(), Some("c.json"));
        assert_eq!(atlas_arg(&v(&["p", "--rom", "x.z64", "10"])), None);
    }
}
