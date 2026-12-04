//! The command-line run shared by the `oss` and `oss_share` examples:
//!
//! `<schema.json> [minutes] [seed] [--seed file.m64]... [--noise NAME] [--iterations N] [--frames N] [--out DIR] [--rom FILE]`
//!
//! Writes `runs/<schema stem>[-share]/{schema.json, objectives.json, stats.json,
//! cells.jsonl, tree.bin}` every 30 s and at the end, and logs every 5 s.
//! `--iterations N` stops after N batches instead of after `minutes` (for
//! reproducible comparisons: a seed, a thread count and N give one run);
//! `--frames N` once N frames are emulated (equal-frame comparisons; also
//! reproducible, it is checked between batches). The ROM is `--rom`, else
//! `OSS_ROM`, else `SM64_ROM`, else `sm64-AI-binds/baserom.us.z64` (US or JP; the
//! version is detected from the ROM).
//!
//! Key coarseness, applied to the schema before it is loaded (the
//! schema.json written to the run dir is the schema as used):
//! - `OSS_GRID_ADD=<k>`: every objective with a position grid (Root, Stage with
//!   `grid_log2`, Lens, Boss, ...: those whose `pos_grid()` is set, with their
//!   default if the schema leaves it out) gets `grid_log2 + k` (k > 0 coarser).
//! - `OSS_PARAMS='{"Lens": {"speed_step": 0, "yaw_sectors": 4}, ...}'`: these
//!   params set on every node of that kind (after `OSS_GRID_ADD`).

use std::time::Instant;

use anyhow::{Context, Result, bail};
use sm64_ai::noise::Variant;
use sm64_ai::util::skip_menu_pads;

use crate::config::Config;
use crate::objective::Tree;
use crate::search::Search;
use crate::share::Sharer;
use crate::util::load_m64;

/// An ordered archive seed item passed via `--seed <file.m64>` or `--load-run <dir>`.
pub enum LoadItem {
    M64(String),
    RunDir(String),
}

pub struct Args {
    pub schema: String,
    pub minutes: f64,
    pub seed: u64,
    /// Ordered list of `--seed <m64>` and `--load-run <dir>` items loaded in
    /// the exact CLI order specified, reporting per-item `+added`, `^improved`,
    /// and cumulative Atlas bucket count.
    pub loads: Vec<LoadItem>,
    pub noise: String,
    pub iterations: Option<u64>,
    pub out: Option<String>,
    pub frames: Option<u64>,
    pub rom: Option<String>,
    /// `--pipe <obrrt run dir>`: speed mode's route (see `speed`).
    pub pipe: Option<String>,
    /// `--pipe-node <id>`: the route's end node (default: the earliest node
    /// with the most stars).
    pub pipe_node: Option<u32>,
    /// `--load-m64 <file.m64>`: load a target `.m64` route to optimize (enters
    /// the adaptive solved-route regime automatically; when combined with
    /// `--guide-m64`, seeds the target-ROM archive while tracking the guide).
    pub load_m64: Option<String>,
    /// `--export-m64 <file.m64>`: export the best/fastest Frame-0 `.m64` at exit.
    pub export_m64: Option<String>,
    /// `--matrix-seeds <dir>`: run short-horizon `(State Hash x Target)` batch mode
    /// reading `<dir>/manifest.json` and emitting `<dir>/matrix_results.jsonl`.
    pub matrix_seeds: Option<String>,
    /// `--guide-m64 <file.m64>`: external human/TAS reference movie to track
    /// (may be from a different ROM version or global star/frame offset;
    /// replayed on an independent emulator and NEVER inserted into the search archive).
    pub guide_m64: Option<String>,
    /// `--guide-rom <rom.z64>`: ROM used to replay `--guide-m64` (defaults to `--rom`).
    pub guide_rom: Option<String>,
    /// `--guide-from <frame>`: start frame slice inside `--guide-m64` (default 0).
    pub guide_from: Option<u32>,
    /// `--guide-to <frame>`: end frame slice inside `--guide-m64` (default end of movie).
    pub guide_to: Option<u32>,
    /// `--validate-atlas`: lint the Atlas JSON (syntax, facets, directives,
    /// stage filters, shadowing, stage_bonus) and exit without running search.
    pub validate_atlas: bool,
    /// `--json`: emit machine-readable JSON (used with `--validate-atlas`).
    pub json: bool,
    /// `--corridor <units|off>`: mirrors `OSS_CORRIDOR`.
    pub corridor: Option<String>,
    /// `--only-kinds <csv>`: mirrors `OSS_ONLY_KINDS`.
    pub only_kinds: Option<String>,
    /// `--save-budget-mb <MB>`: mirrors `OSS_SAVE_BUDGET_MB`.
    pub save_budget_mb: Option<usize>,
    /// `--threads <N>`: mirrors `RAYON_NUM_THREADS`.
    pub threads: Option<usize>,
    /// `--prop <0..=1>`: mirrors `OSS_PROP`.
    pub prop: Option<f64>,
    /// `--speed-explore <0..=1>`: mirrors `OSS_SPEED_EXPLORE`.
    pub speed_explore: Option<f64>,
}

pub fn atlas_search_help() -> &'static str {
    concat!(
        "atlas_search — Unified Adaptive OSS2 Atlas-Directive Search\n\n",
        "Runs ONE unified adaptive search loop (no --mode explore/speedup split):\n",
        "  • Unsolved (no route):      ~88% frontier/directive explore + ~12% light subtree prop (dominated OFF)\n",
        "  • --guide-m64 (unsolved):   blends explore + lazy cross-ROM guide grafting + prop (dominated OFF)\n",
        "  • --load-m64 / --pipe OR live goal reached:\n",
        "                              ~55% ReachRoute GA + ~25% off-route explore + ~20% prop/cascades (dominated ON)\n\n",
        "USAGE:\n",
        "  atlas_search [--atlas] <atlas.json> [minutes] [seed] [OPTIONS]\n",
        "  atlas_search --validate-atlas [--atlas] <atlas.json> [--json]\n\n",
        "CORE OPTIONS:\n",
        "  --atlas, --schema <file>     Atlas JSON schema (also accepted as 1st positional arg)\n",
        "  --rom <rom.z64>              SM64 ROM (US or JP; overrides OSS_ROM / SM64_ROM)\n",
        "  --minutes <f64>              Time budget in minutes (also 2nd positional; default 60)\n",
        "  --iterations <N>             Stop after N batches (reproducible runs)\n",
        "  --frames <N>                 Stop after N emulated frames\n",
        "  --out <dir>                  Output run directory (default: runs/<atlas_stem>)\n",
        "  --seed <file.m64>            Seed archive with a prefix .m64 (stays in explore until solved; repeatable)\n",
        "  --load-m64 <file.m64>        Load a complete route .m64 to optimize (auto-activates solved regime)\n",
        "  --load-run <run_dir>         Import an existing OSS2 run directory (repeatable)\n",
        "  --export-m64 <out.m64>       Export best Frame-0 verified .m64 on exit\n",
        "  --directives <spec.json>     Extra declarative directives (sets OBRRT_SPEC)\n",
        "  --noise <name>               Pellet noise variant (default: pink)\n",
        "  --validate-atlas             Lint Atlas JSON & exit (0=PASS, non-zero=FAIL)\n",
        "  --json                       JSON output (with --validate-atlas)\n\n",
        "CROSS-ROM GUIDE GRAFTING (automatic when --guide-m64 is provided):\n",
        "  --guide-m64 <human.m64>      External reference movie to track (never merged into archive)\n",
        "  --guide-rom <rom.z64>        ROM for --guide-m64 (e.g. baserom.us.z64 while --rom is JP)\n",
        "  --guide-from <F>             Start frame slice in --guide-m64\n",
        "  --guide-to <F>               End frame slice in --guide-m64\n\n",
        "TUNING FLAGS (mirror & override OSS_* / RAYON_* env vars):\n",
        "  --threads <N>                Worker thread count (RAYON_NUM_THREADS)\n",
        "  --corridor <units|off>       Corridor radius in SM64 units or 0/off (OSS_CORRIDOR)\n",
        "  --only-kinds <csv>           Restrict GA to comma-separated Directive kinds (OSS_ONLY_KINDS)\n",
        "  --save-budget-mb <MB>        Checkpoint save-state RAM budget in MB (OSS_SAVE_BUDGET_MB)\n",
        "  --prop <0..=1>               Propagation frame share override (OSS_PROP)\n",
        "  --speed-explore <0..=1>      Off-route directive exploration share override (OSS_SPEED_EXPLORE)\n\n",
        "COPY-PASTE RECIPES:\n",
        "  1) Validate an atlas before burning compute:\n",
        "     ./target/release/atlas_search --validate-atlas oss2/atlases/star120_jp.json\n\n",
        "  2) Explore a single 100c star from a prefix .m64 on JP (2 threads, 10 min):\n",
        "     ./target/release/atlas_search --atlas oss2/atlases/coin100_ttc_jp.json 10 \\\n",
        "       --rom ../baserom.jp.z64 --threads 2 --seed prefix.m64 --out runs/ttc_exp\n\n",
        "  3) Optimize an existing .m64 route (auto-enters solved regime, corridor off):\n",
        "     ./target/release/atlas_search --atlas oss2/atlases/star120_jp.json 15 \\\n",
        "       --rom ../baserom.jp.z64 --threads 4 --corridor off \\\n",
        "       --load-m64 baseline.m64 --export-m64 fast.m64 --out runs/sp1\n\n",
        "  4) Cross-ROM guide grafting (JP target guided by US 7310M reference slice):\n",
        "     ./target/release/atlas_search --atlas oss2/atlases/star120_jp.json 15 \\\n",
        "       --rom ../baserom.jp.z64 --threads 4 \\\n",
        "       --seed jp_prefix.m64 --guide-m64 us_7310m.m64 \\\n",
        "       --guide-rom ../baserom.us.z64 --guide-from 120000 --guide-to 123000 \\\n",
        "       --out runs/jp_guided\n\n",
        "  5) Audit an atlas for loops & root fallthrough against a reference replay:\n",
        "     ./target/release/atlas_audit tas --atlas oss2/atlases/star120_jp.json \\\n",
        "       --m64 runs/pass2_compile/master_pass2_120star_jp.m64 \\\n",
        "       --rom ../baserom.jp.z64 --max-root-frames 0 --max-loop-pct 1.5 --json\n\n",
        "KEY ENV VARS (still supported; CLI flags override them):\n",
        "  OSS_ROM / SM64_ROM           Default ROM path\n",
        "  RAYON_NUM_THREADS            Worker thread count (--threads)\n",
        "  OSS_CORRIDOR                 Corridor radius / 0 (--corridor)\n",
        "  OSS_ONLY_KINDS               Directive kind allowlist (--only-kinds)\n",
        "  OSS_SAVE_BUDGET_MB           Save-state RAM cap in MB (--save-budget-mb, default 2048)\n",
        "  OSS_PROP                     Propagation share override (--prop)\n",
        "  OSS_SPEED_EXPLORE            Off-route explore share override (--speed-explore)\n",
        "  OSS_TRIAL_FROM / _GOAL       Time-trial start frame & branch-and-bound goal\n",
        "  OSS_GRID_ADD / OSS_PARAMS    Coarsen/override atlas grid_log2 & facet params\n"
    )
}

impl Args {
    pub fn parse(args: impl Iterator<Item = String>) -> Result<Args> {
        let mut it = args.skip(1);
        let (mut pos, mut loads, mut noise, mut iterations, mut out) = (Vec::new(), Vec::new(), "pink".to_string(), None, None);
        let (mut frames, mut rom, mut pipe, mut pipe_node) = (None, None, None, None);
        let (mut load_m64, mut export_m64, mut atlas_flag, mut matrix_seeds) =
            (None, None, None, None);
        let (mut guide_m64, mut guide_rom, mut guide_from, mut guide_to) = (None, None, None, None);
        let (mut validate_atlas, mut json) = (false, false);
        let (mut corridor, mut only_kinds, mut save_budget_mb, mut threads, mut prop, mut speed_explore) =
            (None, None, None, None, None, None);
        while let Some(a) = it.next() {
            let mut val = || it.next().with_context(|| format!("{a} needs a value"));
            match a.as_str() {
                "--atlas" | "--schema" => atlas_flag = Some(val()?),
                "--matrix-seeds" => matrix_seeds = Some(val()?),
                "--seed" => loads.push(LoadItem::M64(val()?)),
                "--load-m64" => load_m64 = Some(val()?),
                "--load-run" => loads.push(LoadItem::RunDir(val()?)),
                "--mode" => bail!(
                    "--mode was removed: OSS2 now runs ONE unified adaptive search loop automatically (omit --mode; pass --seed for unsolved explore, --load-m64/--pipe to optimize a route, or --guide-m64 for cross-ROM guide grafting)"
                ),
                "--export-m64" => export_m64 = Some(val()?),
                "--minutes" => pos.push(val()?),
                "--noise" => noise = val()?,
                "--iterations" => iterations = Some(val()?.parse()?),
                "--out" => out = Some(val()?),
                "--frames" => frames = Some(val()?.parse()?),
                "--rom" => rom = Some(val()?),
                "--pipe" => pipe = Some(val()?),
                "--pipe-node" => pipe_node = Some(val()?.parse()?),
                "--guide-m64" => guide_m64 = Some(val()?),
                "--guide-rom" => guide_rom = Some(val()?),
                "--guide-from" => guide_from = Some(val()?.parse()?),
                "--guide-to" => guide_to = Some(val()?.parse()?),
                "--validate-atlas" => validate_atlas = true,
                "--json" => json = true,
                "--corridor" => corridor = Some(val()?),
                "--only-kinds" => only_kinds = Some(val()?),
                "--save-budget-mb" => save_budget_mb = Some(val()?.parse()?),
                "--threads" => {
                    let n: usize = val()?.parse()?;
                    anyhow::ensure!(n >= 1, "--threads must be >= 1, got {n}");
                    threads = Some(n);
                }
                "--prop" => {
                    let p: f64 = val()?.parse()?;
                    anyhow::ensure!((0.0..=1.0).contains(&p), "--prop must be in 0..=1, got {p}");
                    prop = Some(p);
                }
                "--speed-explore" => {
                    let p: f64 = val()?.parse()?;
                    anyhow::ensure!((0.0..=1.0).contains(&p), "--speed-explore must be in 0..=1, got {p}");
                    speed_explore = Some(p);
                }
                s if s.starts_with("--") => bail!("unknown option {s} (run with --help for usage)"),
                _ => pos.push(a),
            }
        }
        let (schema, minutes, seed) = if let Some(s) = atlas_flag {
            let m = pos.first().map_or(Ok(60.0), |v| v.parse())?;
            let sd = pos.get(1).map_or(Ok(0), |v| v.parse())?;
            (s, m, sd)
        } else if matrix_seeds.is_some() {
            let m = pos.first().map_or(Ok(10.0), |v| v.parse())?;
            let sd = pos.get(1).map_or(Ok(0), |v| v.parse())?;
            (String::new(), m, sd)
        } else {
            let Some(s) = pos.first().cloned() else {
                bail!("missing <atlas.json> (run `atlas_search --help` for usage & copy-paste recipes)")
            };
            let m = pos.get(1).map_or(Ok(60.0), |v| v.parse())?;
            let sd = pos.get(2).map_or(Ok(0), |v| v.parse())?;
            (s, m, sd)
        };
        if guide_m64.is_none() && (guide_rom.is_some() || guide_from.is_some() || guide_to.is_some()) {
            bail!("--guide-rom / --guide-from / --guide-to require --guide-m64");
        }
        Ok(Args {
            schema,
            minutes,
            seed,
            loads,
            noise,
            iterations,
            out,
            frames,
            rom,
            pipe,
            pipe_node,
            load_m64,
            export_m64,
            matrix_seeds,
            guide_m64,
            guide_rom,
            guide_from,
            guide_to,
            validate_atlas,
            json,
            corridor,
            only_kinds,
            save_budget_mb,
            threads,
            prop,
            speed_explore,
        })
    }

    /// Apply explicit CLI flag overrides onto environment variables so CLI flags
    /// take precedence over both inherited env vars and mode defaults.
    pub fn apply_env_overrides(&self) {
        if let Some(ref c) = self.corridor {
            unsafe { std::env::set_var("OSS_CORRIDOR", c) };
        }
        if let Some(ref k) = self.only_kinds {
            unsafe { std::env::set_var("OSS_ONLY_KINDS", k) };
        }
        if let Some(mb) = self.save_budget_mb {
            unsafe { std::env::set_var("OSS_SAVE_BUDGET_MB", mb.to_string()) };
        }
        if let Some(t) = self.threads {
            unsafe { std::env::set_var("RAYON_NUM_THREADS", t.to_string()) };
        }
        if let Some(p) = self.prop {
            unsafe { std::env::set_var("OSS_PROP", p.to_string()) };
        }
        if let Some(se) = self.speed_explore {
            unsafe { std::env::set_var("OSS_SPEED_EXPLORE", se.to_string()) };
        }
    }
}

/// The ROM's bytes: `path`, else `OSS_ROM`, else `SM64_ROM`, else sm64-AI-binds/baserom.us.z64.
pub fn rom_at(path: Option<&str>) -> Result<Vec<u8>> {
    let p = path.map(str::to_string).or_else(|| std::env::var("OSS_ROM").ok()).unwrap_or_else(obrrt_core::version::default_rom);
    std::fs::read(&p).with_context(|| format!("reading the ROM {p}"))
}

/// [`rom_at`] with no path (`OSS_ROM` or the default).
pub fn rom() -> Result<Vec<u8>> {
    rom_at(None)
}

/// The schema with the coarseness switches applied (see the module doc).
pub fn coarsen(schema: &str) -> Result<String> {
    let add: i64 = std::env::var("OSS_GRID_ADD").ok().map_or(Ok(0), |v| v.parse())?;
    let params: Option<serde_json::Map<String, serde_json::Value>> = match std::env::var("OSS_PARAMS") {
        Ok(v) => Some(serde_json::from_str(&v).context("OSS_PARAMS: a JSON object {kind: {param: value}}")?),
        Err(_) => None,
    };
    if add == 0 && params.is_none() {
        return Ok(schema.to_string());
    }
    let mut spec: serde_json::Value = serde_json::from_str(schema)?;
    let grids: Vec<Option<u32>> = if add != 0 { Tree::load(schema)?.insts.iter().map(|i| i.obj.pos_grid()).collect() } else { Vec::new() };
    // Pre-order, as Tree::load numbers the objectives.
    fn walk(n: &mut serde_json::Value, id: &mut usize, grids: &[Option<u32>], add: i64, params: Option<&serde_json::Map<String, serde_json::Value>>) {
        if !n.get("params").is_some_and(|p| p.is_object()) {
            n["params"] = serde_json::json!({});
        }
        if let Some(Some(g)) = grids.get(*id) {
            n["params"]["grid_log2"] = (*g as i64 + add).clamp(0, 16).into();
        }
        if let Some(set) = n.get("kind").and_then(|k| k.as_str()).and_then(|k| params?.get(k)).and_then(|p| p.as_object()).cloned() {
            for (k, v) in set {
                n["params"][k] = v;
            }
        }
        *id += 1;
        if let Some(cs) = n.get_mut("children").and_then(|c| c.as_array_mut()) {
            for c in cs {
                walk(c, id, grids, add, params);
            }
        }
    }
    if let Some(atlas) = spec.get_mut("atlas") {
        walk(atlas, &mut 0, &grids, add, params.as_ref());
    } else {
        walk(&mut spec, &mut 0, &grids, add, params.as_ref());
    }
    Ok(serde_json::to_string_pretty(&spec)?)
}

pub fn run(args: Args, share: bool) -> Result<()> {
    run_with(args, share, &mut |_| Ok(()))
}

/// [`run`], calling `hook` once per search step on the coordinator thread
/// (where [`Search::play_from`] is safe): the p2p crate swaps replays there.
pub fn run_with(args: Args, share: bool, hook: &mut dyn FnMut(&mut Search) -> Result<()>) -> Result<()> {
    if args.validate_atlas {
        let rep = crate::validate::validate_atlas_file(&args.schema)?;
        if args.json {
            println!("{}", serde_json::to_string_pretty(&rep)?);
        } else {
            rep.print_human();
        }
        if !rep.ok {
            bail!("atlas validation failed with {} error(s)", rep.errors);
        }
        return Ok(());
    }
    args.apply_env_overrides();
    if let Some(matrix_dir) = &args.matrix_seeds {
        let atlas = (!args.schema.is_empty()).then_some(args.schema.as_str());
        return crate::matrix::run_matrix_seeds(
            matrix_dir,
            atlas,
            args.rom.as_deref(),
            &args.noise,
            args.seed,
            args.minutes,
        );
    }
    let _gpu_sidecar = crate::gpu_seed::maybe_install_from_env();
    let variant = Variant::named(&args.noise).with_context(|| format!("unknown noise {}", args.noise))?;
    // Load the ROM before `coarsen` / `Tree::load` so `obrrt_core::version::current()`
    // is already set to US/JP while constructing objectives.
    let game_gen = obrrt_core::version::generator_from_bytes(rom_at(args.rom.as_deref())?)?;

    let stem = std::path::Path::new(&args.schema).file_stem().unwrap().to_string_lossy().to_string();
    let dir = args.out.clone().unwrap_or_else(|| format!("runs/{stem}{}", if share { "-share" } else { "" }));
    std::fs::create_dir_all(&dir)?;
    let schema = coarsen(&std::fs::read_to_string(&args.schema)?)?;
    std::fs::write(format!("{dir}/schema.json"), &schema)?;
    let tree = Tree::load(&schema)?;
    std::fs::write(format!("{dir}/objectives.json"), serde_json::to_string_pretty(&tree.insts)?)?;

    // The run's version stamp (stats.json has it too); an atlas made for
    // another version is used with a warning (its buckets are positions).
    obrrt_core::version::stamp_dir(&dir)?;
    let game_v = obrrt_core::version::current();
    match obrrt_core::Version::from_saved(tree.version.as_deref()) {
        Ok(v) if v == game_v => println!("game version: {game_v}"),
        Ok(v) => eprintln!("warning: {} is a {v} atlas{}, and this is the {game_v} game", args.schema, if tree.version.is_none() { " (no \"version\": US)" } else { "" }),
        Err(e) => bail!("{}: {e}", args.schema),
    }
    let mut cfg = Config::from_env(variant)?;
    let has_solved_route = args.pipe.is_some() || (args.load_m64.is_some() && args.guide_m64.is_none());
    let has_route_src = has_solved_route || args.guide_m64.is_some();
    let initial_regime = if args.guide_m64.is_some() {
        crate::speed::AdaptiveRegime::Guide
    } else if has_solved_route {
        crate::speed::AdaptiveRegime::Solved
    } else {
        crate::speed::AdaptiveRegime::Explore
    };
    if cfg.speed.needs_route() && !has_route_src {
        bail!("OSS_CORRIDOR, OSS_SELECT=route and OSS_GA_TARGET=route|hybrid need a route: --load-m64 <run.m64>, --pipe <obrrt run dir>, or --guide-m64 <human.m64>");
    }
    cfg.speed.apply_regime_defaults(initial_regime);
    if args.pipe_node.is_some() && args.pipe.is_none() {
        bail!("--pipe-node needs --pipe");
    }
    if cfg.ga.share > 0.0 {
        // Apply declarative Atlas defaults (`Root.tech`, `Root.tech_explore`,
        // `Root.exclude_directives`) before initializing objectives, unless
        // explicitly overridden via environment variables.
        if let Some(spec) = tree.tech_spec(has_solved_route) {
            if std::env::var_os("OBRRT_TECH").is_none() {
                unsafe { std::env::set_var("OBRRT_TECH", spec) };
            }
            if std::env::var_os("OBRRT_MOATWARP").is_none()
                && spec.split(',').map(str::trim).any(|t| t == "moatwarp")
                && !spec.split(',').map(str::trim).any(|t| t == "-moatwarp")
            {
                unsafe { std::env::set_var("OBRRT_MOATWARP", "1") };
            }
        }
        if std::env::var_os("OBRRT_EXCLUDE_KINDS").is_none() && !tree.exclude_directives().is_empty() {
            unsafe { std::env::set_var("OBRRT_EXCLUDE_KINDS", tree.exclude_directives().join(",")) };
        }
        // As obrrt2 sets them up: the steering controller, movement library
        // (`OBRRT_MOVES=1`), policy-seeded GA (`OBRRT_MOVE_GA=1`), fast modal
        // policies (`OBRRT_FAST_MODAL`), and technique objectives (`OBRRT_TECH`).
        obrrt_objectives::setup::from_env().map_err(anyhow::Error::msg)?;
    }
    println!(
        "atlas-directive [regime={} async={}] frontier_bias={:.2} prop={:.2} explore={:.2} | directives: share {} by {} harvest {} learn {} params {:?}",
        initial_regime.name(),
        cfg.async_workers && !share && args.iterations.is_none(),
        cfg.frontier_bias,
        cfg.speed.prop,
        cfg.speed.explore,
        cfg.ga.share,
        if cfg.ga.by_frames { "frames" } else { "expansions" },
        cfg.ga.harvest.name(),
        cfg.ga.learn,
        cfg.ga.params
    );
    if has_route_src {
        println!("speed: {:?}", cfg.speed);
    }
    let mut search = Search::new(&game_gen, tree, cfg, args.seed)?;
    let load_items = |search: &mut Search, loads: &[LoadItem]| -> Result<()> {
        for (idx, item) in loads.iter().enumerate() {
            let before = search.archive.cells.len();
            let rep_before = search.archive.replaced;
            match item {
                LoadItem::M64(path) => {
                    let pads = load_m64(path)?;
                    let n_frames = pads.len();
                    let _ = search.seed(pads)?;
                    let after = search.archive.cells.len();
                    let added = after - before;
                    let improved = (search.archive.replaced - rep_before) as usize;
                    println!(
                        "load[{}/{}] m64 {path}: +{added} added, ^{improved} improved | total={after} buckets ({n_frames} frames)",
                        idx + 1,
                        loads.len()
                    );
                }
                LoadItem::RunDir(rdir) => {
                    let (added, improved, replayed) = search.load_run_dir(rdir)?;
                    let after = search.archive.cells.len();
                    println!(
                        "load[{}/{}] run {rdir}: +{added} added, ^{improved} improved | total={after} buckets ({replayed} frames)",
                        idx + 1,
                        loads.len()
                    );
                }
            }
        }
        Ok(())
    };
    let hotstart_speedup = has_solved_route && args.load_m64.is_some() && !args.loads.is_empty();
    if let Some(guide_path) = &args.guide_m64 {
        // Seed the search archive with target-ROM inputs first (`--load-m64`, `--seed`, `--load-run`),
        // NEVER inserting any states from `--guide-m64` into the search archive!
        if let Some(m64_path) = &args.load_m64 {
            let pads = load_m64(m64_path)?;
            let n_frames = pads.len();
            let n = search.seed(pads)?;
            println!("load-m64 (guide-mode seed): {m64_path}: loaded {n} Atlas buckets ({n_frames} frames)");
        }
        if !args.loads.is_empty() {
            load_items(&mut search, &args.loads)?;
        } else if args.load_m64.is_none() {
            search.seed(skip_menu_pads())?;
        }
        // Replay `--guide-m64` on an independent SM64GameGenerator so a US human guide can
        // track a JP search cleanly without mutating global `obrrt_core::version::current()`.
        let guide_t0 = Instant::now();
        let guide_rom_bytes = rom_at(args.guide_rom.as_deref().or(args.rom.as_deref()))?;
        let guide_gen = sm64_binds::SM64GameGenerator::new(guide_rom_bytes)
            .map_err(|e| anyhow::anyhow!("loading --guide-rom: {e}"))?;
        let guide_v = obrrt_core::Version::from(guide_gen.get_version());
        let guide_inputs = load_m64(guide_path)?;
        let g_to = args.guide_to.map_or(guide_inputs.len(), |v| (v as usize).min(guide_inputs.len()));
        let g_from = args.guide_from.unwrap_or(0) as usize;
        anyhow::ensure!(
            g_from < g_to,
            "--guide-from ({g_from}) must be < --guide-to ({g_to}, movie len={})",
            guide_inputs.len()
        );
        let mut ggame = guide_gen.create_game().map_err(|e| anyhow::anyhow!("creating guide game: {e}"))?;
        let mut guide_sts = Vec::with_capacity(g_to - g_from);
        for (t, &pad) in guide_inputs[..g_to].iter().enumerate() {
            ggame.step_game(pad).map_err(|e| anyhow::anyhow!("stepping guide frame {t}: {e}"))?;
            if t >= g_from {
                guide_sts.push(obrrt_core::read_state_for_version(&ggame, (t + 1) as u32, false, guide_v));
            }
        }
        drop(ggame);
        drop(guide_gen);
        println!(
            "replayed human guide {guide_path} ({guide_v}) 0..{g_to} (kept [{g_from}..{g_to}], {}f) in {:.2}s",
            guide_sts.len(),
            guide_t0.elapsed().as_secs_f64(),
        );
        search.attach_human_guide(
            guide_path,
            guide_inputs[g_from..g_to].to_vec(),
            &guide_sts,
            g_from as u32,
            g_to as u32,
            guide_v,
        )?;
    } else if let Some(dir) = &args.pipe {
        let (inputs, node, frame, stars) = crate::speed::load_pipe(dir, args.pipe_node)?;
        search.pipe(dir, node, inputs, frame, stars)?;
        load_items(&mut search, &args.loads)?;
    } else if let Some(m64_path) = &args.load_m64 {
        let pads = load_m64(m64_path)?;
        // Hot-start order: load any --load-run / --seed trees FIRST so
        // `pipe_m64` overlays the target .m64 on top of them, triggering
        // immediate child-graft propagation + zone-entry suffix cascades!
        if !args.loads.is_empty() {
            load_items(&mut search, &args.loads)?;
        }
        search.pipe_m64(m64_path, pads)?;
    } else if args.loads.is_empty() {
        search.seed(skip_menu_pads())?;
    } else {
        load_items(&mut search, &args.loads)?;
    }
    let mut sharer = share.then(|| Sharer::new(args.seed));

    let start = Instant::now();
    let (mut last_print, mut last_write) = (Instant::now(), Instant::now());
    let (mut last_cells, mut last_frames, mut last_replaced, mut last_shares) = (0, 0, 0, (0, 0));
    let mut iter = 0u64;
    let done = |iter: u64, frames: u64| match (args.iterations, args.frames) {
        (Some(n), _) if iter >= n => true,
        (_, Some(f)) if frames >= f => true,
        (None, None) => start.elapsed().as_secs_f64() >= args.minutes * 60.0,
        _ => false,
    };
    let use_async = search.cfg.async_workers && !share && args.iterations.is_none();
    let auto_speed = has_solved_route
        && args.load_m64.is_some()
        && search.cfg.speed.from_frame == 0
        && search.cfg.speed.to_frame == 0
        && args.iterations.is_none()
        && args.frames.is_none()
        && !share
        && std::env::var("OSS_AUTO_SPEED").as_deref() != Ok("0");

    if auto_speed {
        let epoch_secs: f64 = std::env::var("OSS_EPOCH_SECS").ok().and_then(|v| v.parse().ok()).unwrap_or(180.0);
        let max_save_mb: usize = std::env::var("OSS_MAX_SAVE_MB").ok().and_then(|v| v.parse().ok()).unwrap_or(4096);
        let auto_share = std::env::var("OSS_SHARE").as_deref() != Ok("0");
        let mut auto_sharer = auto_share.then(|| Sharer::new(args.seed ^ 0x5A17_54A7));
        let total_secs = args.minutes * 60.0;
        let source_name = args.load_m64.clone().unwrap();
        let mut best_full_pads = search.speed.as_ref().unwrap().route.inputs.clone();
        let initial_frames = best_full_pads.len();
        let mut bridge_seed: Option<Vec<sm64_binds::GamePad>> = None;
        let mut bridge_tries = 0usize;
        let mut win_cursor = 0usize;
        let mut epoch = 0usize;
        let mut forced_window: Option<(u32, u32)> = None;
        let mut need_reset = false;

        println!(
            "auto-speedup ON: hands-off end-to-end persistent-tree epochs ({epoch_secs:.0}s/epoch, total {:.1}m, start={}f, explore={:.0}%, max_saves={}MB)",
            args.minutes,
            initial_frames,
            search.cfg.speed.explore * 100.0,
            max_save_mb,
        );

        while start.elapsed().as_secs_f64() < total_secs {
            epoch += 1;
            let (win_from, win_to, win_desc) = if let Some((wf, wt)) = forced_window.take() {
                (wf, wt, format!("bridge [{wf}..{wt}]"))
            } else {
                let wins = search.speed.as_ref().unwrap().auto_windows();
                let (wf, wt, dw) = wins[win_cursor % wins.len()];
                win_cursor = win_cursor.wrapping_add(1);
                (wf, wt, format!("dawdle-window #{}/{} [{wf}..{wt}] (dawdle={dw:.0})", (win_cursor - 1) % wins.len() + 1, wins.len()))
            };
            let save_mb = search.archive.save_bytes() >> 20;
            if epoch == 1 {
                search.cfg.speed.from_frame = win_from;
                search.cfg.speed.to_frame = win_to;
            } else if need_reset || save_mb >= max_save_mb {
                if save_mb >= max_save_mb && !need_reset {
                    println!("auto-speedup: compacting archive ({save_mb}MB >= {max_save_mb}MB cap)");
                }
                search.reset_for_speedup(&source_name, best_full_pads.clone(), bridge_seed.clone(), win_from, win_to)?;
                last_replaced = 0;
                last_cells = search.archive.cells.len();
                need_reset = false;
            } else {
                // Keep the entire explored archive tree alive across window rotations!
                search.cfg.speed.from_frame = win_from;
                search.cfg.speed.to_frame = win_to;
                println!(
                    "auto-speedup: keeping persistent tree ({} cells, {save_mb}MB saves)",
                    search.archive.cells.len(),
                );
            }
            println!(
                "\n=== [auto-epoch {epoch}] focus={win_desc} | current_best={}f (total_saved={:+}f) ===",
                best_full_pads.len(),
                initial_frames as i64 - best_full_pads.len() as i64,
            );
            let epoch_start = Instant::now();
            let remaining = (total_secs - start.elapsed().as_secs_f64()).max(1.0);
            let this_epoch_secs = epoch_secs.min(remaining);
            let mut on_step = |search: &mut Search| -> Result<bool> {
                iter += 1;
                hook(search)?;
                if let Some(sh) = auto_sharer.as_mut()
                    && (iter % 120 == 0 || (hotstart_speedup && iter == 1))
                {
                    if hotstart_speedup && iter == 1 {
                        let (a0, c0) = (sh.attempts, sh.changed);
                        for _ in 0..16 {
                            let _ = sh.share(search);
                        }
                        println!(
                            "  hotstart initial share: {} attempts, +{} changed",
                            sh.attempts - a0,
                            sh.changed - c0,
                        );
                    } else {
                        let _ = sh.share(search);
                    }
                }
                let dt = last_print.elapsed().as_secs_f64();
                if dt > 5.0 {
                    let a = &search.archive;
                    println!(
                        "[{:.0}s | ep{epoch} {:.0}s] cells {} frames {} ({:.0}/s) replaced {} ({:.0}/Mframe) saves {}MB",
                        start.elapsed().as_secs_f64(),
                        epoch_start.elapsed().as_secs_f64(),
                        a.cells.len(),
                        search.frames,
                        (search.frames - last_frames) as f64 / dt,
                        a.replaced - last_replaced,
                        search.improved_per_mframe(),
                        a.save_bytes() >> 20,
                    );
                    if let Some(sp) = &search.speed {
                        let (q, seen) = sp.queue_len();
                        let p = &sp.prop;
                        println!("  speed: {} | prop tried {} ^{} queue {q} seen {seen}", sp.line(&search.archive), p.tried, p.improved);
                    }
                    (last_cells, last_frames, last_replaced) = (a.cells.len(), search.frames, a.replaced);
                    last_print = Instant::now();
                }
                if last_write.elapsed().as_secs() > 45 {
                    search.write(&dir)?;
                    last_write = Instant::now();
                }
                Ok(epoch_start.elapsed().as_secs_f64() >= this_epoch_secs || start.elapsed().as_secs_f64() >= total_secs)
            };
            if use_async {
                search.run_async(on_step)?;
            } else {
                loop {
                    search.iterate()?;
                    if on_step(&mut search)? {
                        break;
                    }
                }
            }
            // Evaluate epoch outcome: full-run win vs intermediate lead bridge vs next dawdle window!
            let final_hit = search.speed.as_ref().and_then(|sp| sp.final_best(&search.archive));
            if let Some((bf, cell)) = final_hit
                && (bf as usize) < best_full_pads.len()
            {
                let old_f = best_full_pads.len();
                let node = search.archive.cells[cell].node as usize;
                best_full_pads = search.archive.path(node);
                if let Some(exp_path) = &args.export_m64 {
                    let _ = search.archive.write_m64(node, exp_path)?;
                }
                let _ = search.archive.write_m64(node, &format!("{dir}/fastest.m64"));
                println!(
                    ">>> [auto-epoch {epoch}] NEW FULL RECORD: {old_f}f -> {}f (-{}f / -{:.2}s; total -{}f)!! Refreshing route cleanly...",
                    best_full_pads.len(),
                    old_f - best_full_pads.len(),
                    (old_f - best_full_pads.len()) as f64 / 30.0,
                    initial_frames - best_full_pads.len(),
                );
                bridge_seed = None;
                bridge_tries = 0;
                let drop = old_f.saturating_sub(best_full_pads.len());
                // Only refresh Route & compact on a major drop (>= 250f); for smaller
                // wins keep the entire persistent explored tree alive!
                if drop >= 250 {
                    need_reset = true;
                }
                if drop >= 300 {
                    win_cursor = 0;
                }
            } else if bridge_tries < 2
                && let Some((mname, m_rf, m_bf, m_saved, _m_cell)) = search.speed.as_ref().and_then(|sp| {
                    let final_saved = (sp.route.pts.len() as i64 - best_full_pads.len() as i64).max(0);
                    sp.best_lead_milestone(&search.archive, final_saved, 80)
                })
            {
                let active_end = search.speed.as_ref().unwrap().active_end() as u32;
                // Faster milestone cell is already inside the persistent tree — shift the
                // active window straight onto it without discarding any explored branches!
                bridge_seed = None;
                bridge_tries += 1;
                let next_from = m_bf.saturating_sub(400).min(active_end.saturating_sub(1000));
                let next_to = (m_rf + 8500).min(active_end).max(next_from + 1000);
                forced_window = Some((next_from, next_to));
                println!(
                    ">>> [auto-epoch {epoch}] Auto-bridging +{m_saved}f lead at '{mname}' (@{m_bf}f vs route {m_rf}f) in persistent tree -> next window [{next_from}..{next_to}] (try {bridge_tries}/2)"
                );
            } else {
                bridge_seed = None;
                bridge_tries = 0;
            }
        }
        search.write(&dir)?;
        if let Some(exp_path) = &args.export_m64 {
            // Ensure exported file always holds the best full run (even if final epoch didn't beat it).
            if let Some((bf, cell)) = search.speed.as_ref().and_then(|sp| sp.final_best(&search.archive))
                && (bf as usize) <= best_full_pads.len()
            {
                let node = search.archive.cells[cell].node as usize;
                let _ = search.archive.write_m64(node, exp_path)?;
            }
            println!(
                "auto-speedup done: {epoch} epochs | {initial_frames}f -> {}f (-{}f / -{:.2}s) | exported {exp_path}",
                best_full_pads.len(),
                initial_frames.saturating_sub(best_full_pads.len()),
                initial_frames.saturating_sub(best_full_pads.len()) as f64 / 30.0,
            );
        }
        return Ok(());
    }

    if !done(iter, search.frames) {
        let mut on_step = |search: &mut Search| -> Result<bool> {
            iter += 1;
            let _ = search.maybe_promote_live_route()?;
            hook(search)?;
            if let Some(sh) = sharer.as_mut()
                && iter % 100 == 0
            {
                sh.share(search)?;
            }
            let dt = last_print.elapsed().as_secs_f64();
            if dt > 5.0 {
                let a = &search.archive;
                let best: Vec<String> = search.best().iter().map(|(n, f)| format!("{n}:{}", f.map_or("-".into(), |f| f.to_string()))).collect();
                println!(
                    "[{:.0}s] cells {} ({:.0}/s) frames {} ({:.0}/s) replaced {} ({:.0}/Mframe) saves {}MB ({} of {} nodes) | {}",
                    start.elapsed().as_secs_f64(),
                    a.cells.len(),
                    (a.cells.len() - last_cells) as f64 / dt,
                    search.frames,
                    (search.frames - last_frames) as f64 / dt,
                    a.replaced - last_replaced,
                    search.improved_per_mframe(),
                    a.save_bytes() >> 20,
                    a.checkpoints(),
                    a.nodes.len(),
                    best.join(" ")
                );
                if let Some(sh) = &sharer {
                    println!("  shares {} -> {} cells added/improved", sh.attempts - last_shares.0, sh.changed - last_shares.1);
                    last_shares = (sh.attempts, sh.changed);
                }
                println!("  groups (cells/expansions/progress%): {}", search.groups_line());
                println!("  operators (expansions/+added/^improved): {}", search.operators_line());
                if let Some(sp) = &search.speed {
                    let (q, seen) = sp.queue_len();
                    let p = &sp.prop;
                    println!("  speed (milestone:best(saved)): {} | prop tried {} ^{} frames {} queue {q} seen {seen}", sp.line(&search.archive), p.tried, p.improved, p.frames);
                }
                if let Some(adh) = search.human_adherence_line() {
                    println!("  {adh}");
                }
                if let Some(tg) = search.archive.trial_goal {
                    println!(
                        "  trial ({tg:?} from={}): best={}",
                        search.archive.trial_from,
                        search.archive.trial_best.map_or("-".into(), |i| format!("{}f (cell={i})", search.archive.cells[i].frames))
                    );
                }
                (last_cells, last_frames, last_replaced) = (a.cells.len(), search.frames, a.replaced);
                last_print = Instant::now();
            }
            if last_write.elapsed().as_secs() > 30 {
                println!("calibration (p decile: realised rate (n)): {}", search.calibration());
                search.write(&dir)?;
                last_write = Instant::now();
            }
            Ok(done(iter, search.frames))
        };
        if use_async {
            search.run_async(on_step)?;
        } else {
            loop {
                search.iterate()?;
                if on_step(&mut search)? {
                    break;
                }
            }
        }
    }
    search.write(&dir)?;
    if let Some(exp_path) = &args.export_m64 {
        let best_cell = if let Some(tb) = search.archive.trial_best {
            tb
        } else if let Some(sp) = &search.speed
            && !sp.route.guide_mode
        {
            sp.route.milestones.last().and_then(|m| sp.best(&search.archive, m).map(|(_, i)| i)).unwrap_or_else(|| search.archive.best_progress_cell())
        } else {
            search.archive.best_progress_cell()
        };
        let node = search.archive.cells[best_cell].node as usize;
        let nf = search.archive.write_m64(node, exp_path)?;
        let (ky, st) = crate::speed::progress(&search.archive.cells[best_cell]);
        println!("exported {exp_path}: cell={best_cell} frames={nf} stars={} keys={}", st.unwrap_or(0), ky.unwrap_or(0));
    }
    if let Some(adh) = search.human_adherence_line() {
        println!("{adh}");
    }
    println!("calibration: {}", search.calibration());
    println!("operators (expansions/+added/^improved): {}", search.operators_line());
    println!(
        "done: {iter} iterations, {} rollouts, {} cells, {} frames, {:.1}s ({:.0} frames/s), replaced {} ({:.1}/Mframe)",
        search.rollouts,
        search.archive.cells.len(),
        search.frames,
        start.elapsed().as_secs_f64(),
        search.frames as f64 / start.elapsed().as_secs_f64(),
        search.archive.replaced,
        search.improved_per_mframe()
    );
    Ok(())
}

fn set_default(key: &str, val: &str) {
    if std::env::var_os(key).is_none() {
        // Safe: single-threaded at process startup before spawning rayon workers.
        unsafe { std::env::set_var(key, val) };
    }
}

/// `atlas_search`'s arguments with its own (`--directives`) taken out and its
/// unified adaptive environment defaults set (no `--mode` split).
pub fn atlas_args(raw: Vec<String>) -> Vec<String> {
    let mut directives: Option<String> = None;
    let mut forwarded = Vec::with_capacity(raw.len());
    let mut i = 0;
    while i < raw.len() {
        if raw[i] == "--directives" && i + 1 < raw.len() {
            directives = Some(raw[i + 1].clone());
            i += 2;
        } else {
            forwarded.push(raw[i].clone());
            i += 1;
        }
    }
    if let Some(d) = directives {
        unsafe { std::env::set_var("OBRRT_SPEC", d) };
    }
    set_default("OBRRT_GROUNDS_FIX", "1");
    set_default("OBRRT_MOVES", "1");
    set_default("OBRRT_MOVE_GA", "1");
    set_default("OBRRT_MOVE_GA_EXTRA", "1");
    set_default("OBRRT_MOVES_MODES", "1");
    set_default("OBRRT_MOVES_EXTRA", "1");
    set_default("OBRRT_MOVES_SEEDED", "1");
    set_default("OBRRT_CALM", "1");
    set_default("OBRRT_GA_GAMMA", "0.995");
    set_default("OSS_ASYNC", "1");
    // `OBRRT_TECH` and `OBRRT_EXCLUDE_KINDS` are configured declaratively
    // from the loaded Atlas (`Root.params.tech`, `tech_explore`, `exclude_directives`)
    // in `oss2::run`, with env vars overriding if explicitly passed.
    set_default("OBRRT_GOAL_WIDE", "1");
    set_default("OBRRT_SWIM_HOLD", "1");
    set_default("OBRRT_LAKITU_ARC", "1");
    set_default("OBRRT_PAINTING_FAST", "1");
    set_default("OBRRT_PAINT_FRONT", "1");
    set_default("OBRRT_RED_V2", "1");
    set_default("OBRRT_WFCLIMB", "1");
    set_default("OBRRT_TALK_NIL", "1");
    set_default("OBRRT_GP_CATCH", "1");
    set_default("OBRRT_GEO", "1");
    set_default("OBRRT_GEO_STEER", "1");
    set_default("OBRRT_FLY", "1");
    // Unified adaptive defaults (regime-specific prop/explore/select/ga_target
    // are applied automatically by `SpeedConfig::apply_regime_defaults`).
    set_default("OSS_GA", "0.95");
    set_default("OSS_GA_BY", "frames");
    set_default("OSS_GA_HARVEST", "winner");
    set_default("OSS_FRONTIER", "0.98");
    set_default("OBRRT_GA_KEEP_SEED", "1");
    set_default("OSS_CORRIDOR", "0");
    set_default("OBRRT_GA_SCALE", "1.5");
    set_default("OBRRT_GA_BUDGET", "1");
    forwarded
}
