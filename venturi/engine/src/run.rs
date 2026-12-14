//! The command-line run shared by `atlas_search`, `venturi` and `venturi-p2p`:
//!
//! `<atlas.json> [minutes] [rng_seed] [--seed file.m64]... [--minutes M] [--rng-seed N] [--noise NAME] [--iterations N] [--frames N] [--out DIR] [--rom FILE] ...`
//! (see [`atlas_search_help`] for every flag).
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
//! Search PARAMETERS are typed CLI flags only ([`config_from_args`]); the
//! process environment is never mutated for them. Key coarseness, applied to
//! the schema before it is loaded (the schema.json written to the run dir is
//! the schema as used):
//! - `--grid-add <k>`: every objective with a position grid (Root, Stage with
//!   `grid_log2`, Lens, Boss, ...: those whose `pos_grid()` is set, with their
//!   default if the schema leaves it out) gets `grid_log2 + k` (k > 0 coarser).
//! - `--params '{"Lens": {"speed_step": 0, "yaw_sectors": 4}, ...}'`: these
//!   params set on every node of that kind (after `--grid-add`).

use std::time::Instant;

use anyhow::{Context, Result, bail};
use sm64_ai::noise::Variant;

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
    pub transplants: Vec<String>,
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
    /// `--keep-guide`: keep the guide attached when an incumbent or live route reaches the goal.
    pub keep_guide: bool,
    /// `--validate-atlas`: lint the Atlas JSON (syntax, lenses, directives,
    /// stage filters, shadowing, stage_bonus) and exit without running search.
    pub validate_atlas: bool,
    /// `--json`: emit machine-readable JSON (used with `--validate-atlas`).
    pub json: bool,
    /// `--corridor <units|off>`: corridor radius (None = off).
    pub corridor: Option<f32>,
    /// `--only-kinds <csv>`: strict allowlist of directive kinds.
    pub only_kinds: Option<Vec<String>>,
    /// `--save-budget-mb <MB>`: save-state RAM cap (0 = unbounded).
    pub save_budget_mb: Option<usize>,
    /// `--threads <N>`: worker threads (the rayon global pool).
    pub threads: Option<usize>,
    /// `--prop <0..=1>`: propagation frame share.
    pub prop: Option<f64>,
    /// `--speed-explore <0..=1>`: off-route directive exploration share.
    pub speed_explore: Option<f64>,
    /// `--trial-from <F>`: only sample cells with `frames >= F`.
    pub trial_from: Option<u32>,
    /// `--trial-goal <spec>`: branch-and-bound time-trial goal.
    pub trial_goal: Option<crate::config::TrialGoal>,
    /// `--speed-from <F>` / `--speed-to <F>`: route frame window for speedup.
    pub speed_from: Option<u32>,
    pub speed_to: Option<u32>,
    /// `--select route|registry|flat`.
    pub select: Option<crate::config::Select>,
    /// `--ga-target route|hybrid|registry`.
    pub ga_target: Option<crate::config::GaTarget>,
    /// `--harvest winner|ends|all`: GA rollout ingestion mode (`ends` default: winner + up to 6 deduped last-gen ends).
    pub harvest: Option<crate::config::Harvest>,
    /// `--no-auto-speed`: never enter auto-speedup epochs or live-promote into solved regime.
    pub no_auto_speed: bool,
    /// Apply discounted lane rewards to Op 10.
    pub ts_frontier: bool,
    /// Reserve a small share for distinct recently inserted lanes.
    pub ts_arrivals: bool,
    /// `--promote-under <frames>`: only live-promote a goal completion strictly faster than this.
    pub promote_under: Option<u32>,
    /// `--max-save-mb <MB>`: auto-speedup compacts the archive above this (4096).
    pub max_save_mb: Option<usize>,
    /// `--grid-add <k>` / `--params <json>`: schema coarseness (see module doc).
    pub grid_add: i64,
    pub params: Option<serde_json::Map<String, serde_json::Value>>,
    /// `--rng-targets <hex,...>`: target `gRandomSeed16` values for `Rng::Toggle`.
    pub rng_targets: Option<Vec<u16>>,
    /// `--directives <spec.json|dir>`: extra declarative directives.
    pub directives: Option<String>,
    /// `--policy-seed`: seed route-GA attempts with inventory policies.
    pub policy_seed: bool,
    /// `--forbid-buttons <MASK|NAMES>`: buttons always cleared on search-generated inputs (e.g. `A` for 0xA).
    pub forbid_buttons: u16,
    /// `--hold-buttons <MASK|NAMES>`: buttons always held on search-generated inputs (e.g. `A` for 0.5xA).
    pub hold_buttons: u16,
    /// `--forbid-stick`: force neutral `(0, 0)` analog stick on all search-generated inputs (e.g. 1-bit B-only).
    pub forbid_stick: bool,
}

pub fn atlas_search_help() -> &'static str {
    concat!(
        "atlas_search — Unified Adaptive Venturi Atlas-Directive Search\n\n",
        "DO NOT call this binary directly. Launch searches through the wrapper, which rebuilds stale\n",
        "binaries, validates the atlas, writes PID files + cmd.txt and Frame-0 verifies the export:\n",
        "  python3 tools/venturi_cli.py run <atlas.json> <minutes> --rom jp [--seed P.m64 --trial-from F --trial-goal G] -- <flags below>\n\n",
        "Runs ONE unified adaptive search loop (no --mode explore/speedup split):\n",
        "  • Unsolved (no route):      ~88% frontier/directive explore + ~12% light subtree prop (dominated OFF)\n",
        "  • --guide-m64 (unsolved):   blends explore + lazy cross-ROM guide grafting + prop (dominated OFF)\n",
        "  • --load-m64 / --pipe OR live goal reached:\n",
        "                              ~55% ReachRoute GA + ~25% off-route explore + ~20% prop/cascades (dominated ON)\n\n",
        "USAGE:\n",
        "  atlas_search <atlas.json> --minutes M [--rng-seed N] [OPTIONS]\n",
        "  atlas_search <atlas.json> [minutes] [rng_seed] [OPTIONS]      (positional form; never mix with the flags)\n",
        "  atlas_search --validate-atlas <atlas.json> [--json]\n\n",
        "  NOTE: --rng-seed is the search's RNG seed (an integer). --seed is a PREFIX .m64 file. Different things.\n\n",
        "CORE OPTIONS:\n",
        "  --atlas, --schema <file>     Atlas JSON (or the 1st positional arg)\n",
        "  --rom <rom.z64>              SM64 ROM (US or JP; else env OSS_ROM / SM64_ROM)\n",
        "  --minutes <f64>              Time budget in minutes (default 60)\n",
        "  --rng-seed <u64>             Search RNG seed (default 0)\n",
        "  --iterations <N>             Stop after N batches (reproducible runs)\n",
        "  --frames <N>                 Stop after N emulated frames\n",
        "  --out <dir>                  Output run directory (default: runs/<atlas_stem>)\n",
        "  --seed <file.m64>            Seed archive with a prefix .m64 (stays in explore until solved; repeatable)\n",
        "  --load-m64 <file.m64>        Load a complete route .m64 to optimize (auto-activates solved regime)\n",
        "  --load-run <run_dir>         Import an existing Venturi run directory (repeatable)\n",
        "  --transplant-run <manifest>  Lazily port indexed buckets onto a verified prefix (repeatable)\n",
        "  --export-m64 <out.m64>       Export best Frame-0 verified .m64 on exit\n",
        "  --directives <spec.json|dir> Extra declarative directives\n",
        "  --noise <name>               Pellet noise variant (default: pink)\n",
        "  --validate-atlas             Lint Atlas JSON & exit (0=PASS, non-zero=FAIL)\n",
        "  --json                       JSON output (with --validate-atlas)\n\n",
        "SEGMENT / TIME-TRIAL:\n",
        "  --trial-from <F>             Only sample cells at frame >= F (usually the --seed length)\n",
        "  --trial-goal <G>             stars:N[@L.A][+COURSE:BIT] | keys:K[@L.A] | coins:N[@L.A][+box:..6] | zone:L.A | ddd | grandstar | ending | credits\n                               any goal may end in &rng=0xXXXX[,0xYYYY]: only met on those exact RNG seeds\n",
        "  --speed-from <F>             Speedup: only optimize the loaded route from frame F on\n",
        "  --speed-to <F>               Speedup: ... up to frame F (0 = end)\n",
        "  --rng-targets <hex,...>      gRandomSeed16 targets for the Rng::Toggle directive (e.g. 0x89a8,0x6c64)\n\n",
        "CROSS-ROM GUIDE GRAFTING (automatic when --guide-m64 is provided):\n",
        "  --guide-m64 <human.m64>      External reference movie to track (never merged into archive)\n",
        "  --guide-rom <rom.z64>        ROM for --guide-m64 (e.g. baserom.us.z64 while --rom is JP)\n",
        "  --guide-from <F>             Start frame slice in --guide-m64 (GUIDE movie frames)\n",
        "  --guide-to <F>               End frame slice in --guide-m64\n",
        "  --keep-guide                 Keep grafting after the goal is reached (e.g. a loaded segment trial)\n\n",
        "TUNING:\n",
        "  --threads <N>                Worker thread count\n",
        "  --corridor <units|off>       Corridor radius in SM64 units, or 0/off (needs a route)\n",
        "  --select <route|registry|flat>   Cell selection (route needs a route)\n",
        "  --ga-target <route|hybrid|registry>  GA target (route/hybrid need a route)\n",
        "  --prop <0..=1>               Propagation frame share\n",
        "  --speed-explore <0..=1>      Off-route directive exploration share in speedup\n",
        "  --only-kinds <csv>           Restrict GA to these Directive kinds\n",
        "  --save-budget-mb <MB>        Save-state RAM cap in MB (default 2048; 0 = unbounded)\n",
        "  --max-save-mb <MB>           Auto-speedup archive compaction threshold (default 4096)\n",
        "  --ts-arrivals                Use cost-balanced --ts-frontier with recent lane exploration\n",
        "  --ts-frontier                Weight GPU Thompson draws by recent lane rewards (default off)\n",
        "  --no-auto-speed              Never enter auto-speedup epochs or live-promote into solved regime\n",
        "  --promote-under <frames>     Only live-promote a goal completion strictly under <frames>\n",
        "  --grid-add <k>               Coarsen every atlas grid_log2 by k\n",
        "  --params <json>              Override lens params per kind: '{\"Lens\": {\"yaw_sectors\": 4}}'\n",
        "  --policy-seed                Seed route GA with inventory policies (build feature policy-seed)\n",
        "  --forbid-buttons <MASK|CSV>  Always clear buttons on generated inputs (e.g. A, A,Z, 0x8000 for 0xA)\n",
        "  --hold-buttons <MASK|CSV>    Always hold buttons on generated inputs (e.g. A for 0.5xA)\n\n",
        "RECIPES (all through the wrapper; flags after the bare -- go to atlas_search verbatim):\n",
        "  1) Lint an atlas + preview the command (launches nothing):\n",
        "     python3 tools/venturi_cli.py run engine/atlases/star120_jp.json 10 --rom jp --out runs/x --dry-run\n",
        "  2) Segment explore from a prefix (10 min):\n",
        "     python3 tools/venturi_cli.py run engine/atlases/coin100_ttc_jp.json 10 --rom jp --threads 2 \\\n",
        "       --seed prefix.m64 --trial-from 41234 --trial-goal stars:57@6.1 --out runs/ttc_exp\n",
        "  3) Optimize an existing route:\n",
        "     python3 tools/venturi_cli.py run engine/atlases/star120_jp.json 15 --rom jp --threads 4 \\\n",
        "       --load-m64 baseline.m64 --out runs/sp1 -- --corridor off\n",
        "  4) Cross-ROM guide grafting (JP target guided by a US 7310M slice):\n",
        "     python3 tools/venturi_cli.py run engine/atlases/star120_jp.json 15 --rom jp --threads 4 \\\n",
        "       --seed jp_prefix.m64 --out runs/jp_guided -- --guide-m64 us_7310m.m64 --guide-from 120000 --guide-to 123000\n",
        "  5) Audit an atlas:      python3 tools/venturi_cli.py audit-atlas engine/atlases/star120_jp.json ref.m64\n\n",
        "ENVIRONMENT (host/container settings ONLY; search parameters are never env vars):\n",
        "  OSS_ROM / SM64_ROM           Default ROM path (--rom wins)\n",
        "  RAYON_NUM_THREADS            Default thread count (--threads wins)\n",
        "  OSS_GPU_SIDECAR              GPU sidecar host:port (optional)\n",
        "  VENTURI_ALLOW_STALE=1           Run a stale binary (not recommended)\n",
        "  Any other OSS_* variable is reported with a WARNING at startup and ignored.\n"
    )
}

fn parse_share(flag: &str, v: &str) -> Result<f64> {
    let p: f64 = v.parse().with_context(|| format!("{flag}: a share in 0..=1, not {v:?}"))?;
    anyhow::ensure!((0.0..=1.0).contains(&p), "{flag} must be in 0..=1, got {p}");
    Ok(p)
}

fn parse_num<T: std::str::FromStr>(flag: &str, v: &str) -> Result<T>
where
    T::Err: std::fmt::Display,
{
    v.trim().parse().map_err(|e| anyhow::anyhow!("{flag}: {v:?} is not valid: {e}"))
}

/// `--corridor <units|0|off|none>`: None = off.
pub fn parse_corridor(v: &str) -> Result<Option<f32>> {
    if matches!(v.trim(), "" | "0" | "off" | "none") {
        return Ok(None);
    }
    let d: f32 = parse_num("--corridor", v)?;
    anyhow::ensure!(d > 0.0, "--corridor: a positive distance in units (or 0/off), got {v:?}");
    Ok(Some(d))
}

impl Args {
    pub fn parse(args: impl Iterator<Item = String>) -> Result<Args> {
        use crate::config::{GaTarget, Select, TrialGoal};
        let mut it = args.skip(1);
        let (mut pos, mut loads, mut noise, mut iterations, mut out) = (Vec::new(), Vec::new(), "pink".to_string(), None, None);
        let (mut frames, mut rom, mut pipe, mut pipe_node) = (None, None, None, None);
        let (mut load_m64, mut export_m64, mut atlas_flag, mut matrix_seeds) = (None, None, None, None);
        let (mut guide_m64, mut guide_rom, mut guide_from, mut guide_to) = (None, None, None, None);
        let mut keep_guide = false;
        let mut ts_frontier = false;
        let mut ts_arrivals = false;
        let (mut validate_atlas, mut json) = (false, false);
        let (mut corridor, mut only_kinds, mut save_budget_mb, mut threads, mut prop, mut speed_explore) =
            (None, None, None, None, None, None);
        let (mut minutes_flag, mut rng_seed_flag): (Option<f64>, Option<u64>) = (None, None);
        let (mut trial_from, mut trial_goal, mut speed_from, mut speed_to) = (None, None, None, None);
        let (mut select, mut ga_target, mut harvest, mut no_auto_speed, mut promote_under, mut max_save_mb) =
            (None, None, None, false, None, None);
        let (mut grid_add, mut params, mut rng_targets, mut directives, mut policy_seed) = (None, None, None, None, false);
        let (mut forbid_buttons, mut hold_buttons, mut forbid_stick) = (0u16, 0u16, false);
        // A flag given twice is a mistake (which one wins?): reject it.
        let mut seen: std::collections::HashSet<String> = std::collections::HashSet::new();
        let mut transplants = Vec::new();
        const REPEATABLE: &[&str] = &["--seed", "--load-run", "--transplant-run"];
        while let Some(a) = it.next() {
            if a.starts_with("--") && !REPEATABLE.contains(&a.as_str()) && !seen.insert(a.clone()) {
                bail!("{a} given more than once");
            }
            let mut val = || it.next().with_context(|| format!("{a} needs a value"));
            match a.as_str() {
                "--atlas" | "--schema" => atlas_flag = Some(val()?),
                "--matrix-seeds" => matrix_seeds = Some(val()?),
                "--seed" => {
                    let v = val()?;
                    if v.parse::<u64>().is_ok() && !std::path::Path::new(&v).exists() {
                        bail!("--seed takes a prefix .m64 FILE, got the number {v}: for the search RNG seed use --rng-seed {v}");
                    }
                    loads.push(LoadItem::M64(v))
                }
                "--load-m64" => load_m64 = Some(val()?),
                "--load-run" => loads.push(LoadItem::RunDir(val()?)),
                "--transplant-run" => transplants.push(val()?),
                "--mode" => bail!(
                    "--mode was removed: Venturi now runs ONE unified adaptive search loop automatically (omit --mode; pass --seed for unsolved explore, --load-m64/--pipe to optimize a route, or --guide-m64 for cross-ROM guide grafting)"
                ),
                "--export-m64" => export_m64 = Some(val()?),
                "--minutes" => minutes_flag = Some(parse_num("--minutes", &val()?)?),
                "--rng-seed" => rng_seed_flag = Some(parse_num("--rng-seed", &val()?)?),
                "--noise" => noise = val()?,
                "--iterations" => iterations = Some(parse_num("--iterations", &val()?)?),
                "--out" => out = Some(val()?),
                "--frames" => frames = Some(parse_num("--frames", &val()?)?),
                "--rom" => rom = Some(val()?),
                "--pipe" => pipe = Some(val()?),
                "--pipe-node" => pipe_node = Some(parse_num("--pipe-node", &val()?)?),
                "--guide-m64" => guide_m64 = Some(val()?),
                "--guide-rom" => guide_rom = Some(val()?),
                "--guide-from" => guide_from = Some(parse_num("--guide-from", &val()?)?),
                "--guide-to" => guide_to = Some(parse_num("--guide-to", &val()?)?),
                "--keep-guide" => keep_guide = true,
                "--validate-atlas" => validate_atlas = true,
                "--json" => json = true,
                "--corridor" => corridor = Some(parse_corridor(&val()?)?),
                "--only-kinds" => {
                    let v: Vec<String> = val()?.split(',').map(|x| x.trim().to_string()).filter(|x| !x.is_empty()).collect();
                    anyhow::ensure!(!v.is_empty(), "--only-kinds needs at least one Directive kind");
                    only_kinds = Some(v);
                }
                "--save-budget-mb" => save_budget_mb = Some(parse_num("--save-budget-mb", &val()?)?),
                "--threads" => {
                    let n: usize = parse_num("--threads", &val()?)?;
                    anyhow::ensure!(n >= 1, "--threads must be >= 1, got {n}");
                    threads = Some(n);
                }
                "--prop" => prop = Some(parse_share("--prop", &val()?)?),
                "--speed-explore" => speed_explore = Some(parse_share("--speed-explore", &val()?)?),
                "--trial-from" => trial_from = Some(parse_num("--trial-from", &val()?)?),
                "--trial-goal" => trial_goal = Some(TrialGoal::parse(&val()?)?),
                "--speed-from" => speed_from = Some(parse_num("--speed-from", &val()?)?),
                "--speed-to" => speed_to = Some(parse_num("--speed-to", &val()?)?),
                "--select" => select = Some(Select::parse(&val()?)?),
                "--ga-target" => ga_target = Some(GaTarget::parse(&val()?)?),
                "--harvest" => harvest = Some(crate::config::Harvest::parse(&val()?)?),
                "--ts-arrivals" => {
                    ts_frontier = true;
                    ts_arrivals = true;
                }
                "--ts-frontier" => ts_frontier = true,
                "--no-auto-speed" => no_auto_speed = true,
                "--promote-under" => {
                    let n: u32 = parse_num("--promote-under", &val()?)?;
                    anyhow::ensure!(n >= 1, "--promote-under must be >= 1, got {n}");
                    promote_under = Some(n);
                }
                "--max-save-mb" => max_save_mb = Some(parse_num("--max-save-mb", &val()?)?),
                "--grid-add" => grid_add = Some(parse_num("--grid-add", &val()?)?),
                "--params" => {
                    let v = val()?;
                    let m: serde_json::Map<String, serde_json::Value> =
                        serde_json::from_str(&v).with_context(|| format!("--params: a JSON object {{kind: {{param: value}}}}, got {v:?}"))?;
                    params = Some(m);
                }
                "--rng-targets" => {
                    let t = obrrt_objectives::extra::tech::rng_grind::parse_rng_targets(&val()?).map_err(anyhow::Error::msg)?;
                    anyhow::ensure!(!t.is_empty(), "--rng-targets needs at least one seed (e.g. 0x89a8,0x6c64)");
                    rng_targets = Some(t);
                }
                "--directives" => directives = Some(val()?),
                "--policy-seed" => policy_seed = true,
                "--forbid-buttons" => forbid_buttons = obrrt_core::parse_button_mask(&val()?)?,
                "--hold-buttons" => hold_buttons = obrrt_core::parse_button_mask(&val()?)?,
                "--forbid-stick" => forbid_stick = true,
                s if s.starts_with("--") => bail!("unknown option {s} (run with --help for usage)"),
                s if s.starts_with('-') && s.len() > 1 && s.parse::<f64>().is_err() => {
                    bail!("unknown option {s} (options start with --; run with --help for usage)")
                }
                _ => pos.push(a),
            }
        }
        // Positionals: [<atlas>] [minutes] [rng_seed]. A named flag and its
        // positional twin together are a conflict, never a silent pick.
        let atlas_positional = atlas_flag.is_none() && matrix_seeds.is_none();
        let mut pos = pos.into_iter();
        let schema = match (atlas_flag, atlas_positional) {
            (Some(s), _) => s,
            (None, true) => pos
                .next()
                .with_context(|| "missing <atlas.json> (run `atlas_search --help` for usage & copy-paste recipes)")?,
            (None, false) => String::new(),
        };
        let minutes_pos: Option<f64> = pos.next().map(|v| parse_num("<minutes>", &v)).transpose()?;
        let seed_pos: Option<u64> = pos
            .next()
            .map(|v| {
                v.parse().map_err(|_| {
                    anyhow::anyhow!("<rng_seed> must be an integer, got {v:?} (a prefix .m64 goes after --seed)")
                })
            })
            .transpose()?;
        if let Some(extra) = pos.next() {
            bail!("unexpected extra argument {extra:?} (usage: <atlas.json> [minutes] [rng_seed] [--flags]; see --help)");
        }
        let minutes = match (minutes_flag, minutes_pos) {
            (Some(f), Some(p)) => bail!("minutes given twice (--minutes {f} and positional {p}): pass only one"),
            (Some(m), None) | (None, Some(m)) => m,
            (None, None) => if matrix_seeds.is_some() && schema.is_empty() { 10.0 } else { 60.0 },
        };
        anyhow::ensure!(minutes > 0.0 && minutes.is_finite(), "minutes must be a positive number, got {minutes}");
        let seed = match (rng_seed_flag, seed_pos) {
            (Some(f), Some(p)) => bail!("rng seed given twice (--rng-seed {f} and positional {p}): pass only one"),
            (Some(v), None) | (None, Some(v)) => v,
            (None, None) => 0,
        };
        if guide_m64.is_none() && (guide_rom.is_some() || guide_from.is_some() || guide_to.is_some()) {
            bail!("--guide-rom / --guide-from / --guide-to require --guide-m64");
        }
        anyhow::ensure!(!keep_guide || guide_m64.is_some(), "--keep-guide requires --guide-m64");
        if speed_to.is_some_and(|t: u32| t > 0) && speed_from.is_some_and(|f: u32| f >= speed_to.unwrap()) {
            bail!("--speed-from must be < --speed-to");
        }
        let _ = obrrt_core::ButtonConstraints::new(forbid_buttons, hold_buttons)?;
        Ok(Args {
            schema,
            minutes,
            seed,
            loads,
            transplants,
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
            keep_guide,
            validate_atlas,
            json,
            corridor: corridor.flatten(),
            only_kinds,
            save_budget_mb,
            threads,
            prop,
            speed_explore,
            trial_from,
            trial_goal,
            speed_from,
            speed_to,
            select,
            ga_target,
            harvest,
            no_auto_speed,
            ts_frontier,
            ts_arrivals,
            promote_under,
            max_save_mb,
            grid_add: grid_add.unwrap_or(0),
            params,
            rng_targets,
            directives,
            policy_seed,
            forbid_buttons,
            hold_buttons,
            forbid_stick,
        })
    }
}

/// The typed [`Config`] for `args`: [`Config::unified`] defaults, then the
/// CLI flags. The only env vars consulted are the four deprecated ones
/// ([`crate::config::ENV_DEPRECATED`]), through `get_env`, and only when the
/// matching flag is absent; each use returns a warning. Pure (no process env
/// access, no mutation), so it is unit-tested directly.
pub fn config_from_args(
    args: &Args,
    variant: Variant,
    get_env: &dyn Fn(&str) -> Option<String>,
) -> Result<(Config, Vec<String>)> {
    use crate::config::{GaTarget, Select, TrialGoal};
    let mut warnings = Vec::new();
    let mut legacy = |name: &str, flag: &str, flag_given: bool| -> Option<String> {
        let v = get_env(name).filter(|v| !v.trim().is_empty())?;
        if flag_given {
            warnings.push(format!("WARNING: {name}={v} is DEPRECATED and IGNORED because {flag} was given"));
            None
        } else {
            warnings.push(format!("WARNING: {name}={v} is DEPRECATED and will be removed; pass {flag} {v} instead"));
            Some(v)
        }
    };
    let env_trial_from = legacy("OSS_TRIAL_FROM", "--trial-from", args.trial_from.is_some());
    let env_trial_goal = legacy("OSS_TRIAL_GOAL", "--trial-goal", args.trial_goal.is_some());
    let env_speed_from = legacy("OSS_SPEED_FROM", "--speed-from", args.speed_from.is_some());
    let env_budget = legacy("OSS_SAVE_BUDGET_MB", "--save-budget-mb", args.save_budget_mb.is_some());

    let mut c = Config::unified(variant);
    c.trial_from = match (args.trial_from, env_trial_from) {
        (Some(f), _) => f,
        (None, Some(v)) => parse_num("OSS_TRIAL_FROM", &v)?,
        (None, None) => 0,
    };
    c.trial_goal = match (args.trial_goal, env_trial_goal) {
        (Some(g), _) => Some(g),
        (None, Some(v)) => Some(TrialGoal::parse(&v)?),
        (None, None) => None,
    };
    c.save_budget_mb = match (args.save_budget_mb, env_budget) {
        (Some(mb), _) => mb,
        (None, Some(v)) => parse_num("OSS_SAVE_BUDGET_MB", &v)?,
        (None, None) => crate::archive::DEFAULT_SAVE_BUDGET_MB,
    };
    c.forbid_stick = args.forbid_stick;
    c.buttons = obrrt_core::ButtonConstraints::new(args.forbid_buttons, args.hold_buttons)?
        .with_forbid_stick(args.forbid_stick);
    let sp = &mut c.speed;
    sp.keep_guide = args.keep_guide;
    sp.no_auto_speed = args.no_auto_speed;
    sp.promote_under = args.promote_under;
    sp.from_frame = match (args.speed_from, env_speed_from) {
        (Some(f), _) => f,
        (None, Some(v)) => parse_num("OSS_SPEED_FROM", &v)?,
        (None, None) => 0,
    };
    sp.to_frame = args.speed_to.unwrap_or(0);
    // v107: `--load-m64 --speed-from F` without `--trial-from` starved at iter 0
    // (every worker restarted from frame 0 of the loaded route, 9 iters in 0.3s,
    // then exported an unrelated low-star cell). The trial window must open where
    // the speed window opens, so default `trial_from` to `speed_from`.
    if c.trial_from == 0 && sp.from_frame > 0 {
        warnings.push(format!(
            "WARNING: --speed-from {} given without --trial-from; defaulting --trial-from {} (v107 starvation guard)",
            sp.from_frame, sp.from_frame
        ));
        c.trial_from = sp.from_frame;
    }
    sp.corridor = args.corridor;
    if let Some(sel) = args.select {
        sp.select_explicit = true;
        sp.select_route = sel == Select::Route;
        if sel == Select::Flat {
            c.grouped = false;
        }
    }
    if let Some(h) = args.harvest {
        c.ga.harvest = h;
    }
    if let Some(t) = args.ga_target {
        sp.ga_target_explicit = true;
        sp.ga_route = matches!(t, GaTarget::Route | GaTarget::Hybrid);
        sp.ga_hybrid = t == GaTarget::Hybrid;
    }
    if let Some(p) = args.prop {
        sp.prop = p;
        sp.prop_explicit = true;
    }
    if let Some(e) = args.speed_explore {
        sp.explore = e;
        sp.explore_explicit = true;
    }
    Ok((c, warnings))
}

/// The ROM's bytes (as `.z64`; a `.v64`/`.n64` dump is byte-swapped in memory):
/// `path`, else `OSS_ROM`, else a ROM [preloaded](crate::rom::preload) by a
/// discovery, else `SM64_ROM`, else sm64-AI-binds/baserom.us.z64.
pub fn rom_at(path: Option<&str>) -> Result<Vec<u8>> {
    let named = crate::rom::named(path, obrrt_core::flags::var("OSS_ROM").ok());
    if named.is_none()
        && let Some(b) = crate::rom::preloaded()
    {
        return Ok(b.to_vec());
    }
    let p = named.unwrap_or_else(obrrt_core::version::default_rom);
    let raw = std::fs::read(&p).with_context(|| format!("reading the ROM {p}"))?;
    Ok(crate::rom::to_z64_noting(raw, &p))
}

/// [`rom_at`] with no path (`OSS_ROM` or the default).
pub fn rom() -> Result<Vec<u8>> {
    rom_at(None)
}

/// The schema with the coarseness switches applied (see the module doc).
pub fn coarsen(schema: &str, add: i64, params: Option<&serde_json::Map<String, serde_json::Value>>) -> Result<String> {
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
        walk(atlas, &mut 0, &grids, add, params);
    } else {
        walk(&mut spec, &mut 0, &grids, add, params);
    }
    Ok(serde_json::to_string_pretty(&spec)?)
}

/// Seconds per hands-off auto-speedup epoch (formerly `OSS_EPOCH_SECS`).
const AUTO_SPEED_EPOCH_SECS: f64 = 180.0;

/// Installs the process-wide settings that live outside [`Config`] through
/// typed setters (never mutating the OS env): worker threads, the
/// `--only-kinds` allowlist, `--rng-targets`, `--directives`, `--policy-seed`.
fn install_globals(args: &Args) -> Result<()> {
    if let Some(n) = args.threads
        && let Err(e) = rayon::ThreadPoolBuilder::new().num_threads(n).build_global()
    {
        eprintln!("WARNING: --threads {n} not applied ({e}); running with {} threads", rayon::current_num_threads());
    }
    crate::ga::set_only_kinds(args.only_kinds.clone());
    if let Some(t) = &args.rng_targets {
        obrrt_objectives::extra::tech::rng_grind::set_rng_targets(t.clone());
    }
    // An explicit (possibly empty) path: atlas_search never reads OBRRT_SPEC from env.
    obrrt_spec::set_path(args.directives.clone().unwrap_or_default());
    if args.directives.is_some() {
        obrrt_spec::from_env()?;
    }
    if args.policy_seed {
        crate::speed::SpeedConfig::install_policy_seed()?;
    }
    Ok(())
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
    // Env typos / retired parameter env vars are reported loudly, never silently honoured.
    for w in crate::config::env_warnings(std::env::vars()) {
        eprintln!("{w}");
    }
    let variant = Variant::named(&args.noise).with_context(|| format!("unknown noise {}", args.noise))?;
    let (mut cfg, legacy_warnings) = config_from_args(&args, variant, &|k| obrrt_core::flags::var(k).ok())?;
    for w in &legacy_warnings {
        eprintln!("{w}");
    }
    install_globals(&args)?;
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
    let _gpu_sidecar = crate::gpu_seed::maybe_install_from_env()?;
    // Load the ROM before `coarsen` / `Tree::load` so `obrrt_core::version::current()`
    // is already set to US/JP while constructing objectives.
    let rom = rom_at(args.rom.as_deref())?;
    let rom_digest = if args.transplants.is_empty() { String::new() } else { crate::rng_lut::digest(&rom) };
    let game_gen = obrrt_core::version::generator_from_bytes(rom)?;

    let stem = std::path::Path::new(&args.schema).file_stem().unwrap().to_string_lossy().to_string();
    let dir = args.out.clone().unwrap_or_else(|| format!("runs/{stem}{}", if share { "-share" } else { "" }));
    std::fs::create_dir_all(&dir)?;
    let atlas_path = std::path::Path::new(&args.schema);
    let schema = crate::rng_lut::expand_atlas(&std::fs::read_to_string(atlas_path)?,
        atlas_path.parent().unwrap_or(std::path::Path::new(".")))?;
    let schema = coarsen(&schema, args.grid_add, args.params.as_ref())?;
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
        bail!("--corridor, --select route and --ga-target route|hybrid need a route: --load-m64 <run.m64>, --pipe <obrrt run dir>, or --guide-m64 <human.m64>");
    }
    cfg.speed.apply_regime_defaults(initial_regime);
    if args.pipe_node.is_some() && args.pipe.is_none() {
        bail!("--pipe-node needs --pipe");
    }
    if cfg.ga.share > 0.0 {
        // Apply declarative Atlas defaults (`Root.tech`, `Root.tech_explore`,
        // `Root.exclude_directives`) before initializing objectives through the
        // typed `ObjCfg` (-> `obrrt_core::flags`, the OS env is never mutated),
        // unless explicitly overridden via OBRRT_* environment variables (legacy).
        let tech = tree.tech_spec(has_solved_route).map(|s| s.to_string());
        let moatwarp = tech.as_deref().and_then(|spec| {
            let has = |t: &str| spec.split(',').map(str::trim).any(|x| x == t);
            (has("moatwarp") && !has("-moatwarp")).then_some(true)
        });
        let obj_cfg = obrrt_objectives::setup::ObjCfg {
            tech,
            moatwarp,
            exclude_kinds: Some(tree.exclude_directives().iter().map(|s| s.to_string()).collect()),
            ..Default::default()
        };
        // As obrrt2 sets them up: the steering controller, movement library
        // (`OBRRT_MOVES=1`), policy-seeded GA (`OBRRT_MOVE_GA=1`), fast modal
        // policies (`OBRRT_FAST_MODAL`), and technique objectives (`OBRRT_TECH`).
        obrrt_objectives::setup::configure(&obj_cfg).map_err(anyhow::Error::msg)?;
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
    search.ts_frontier = args.ts_frontier;
    search.ts_arrivals = args.ts_arrivals;
    search.archive.enable_cold_storage(std::path::Path::new(&dir))?;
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
            // A loaded run that reaches the Grand Star is the completion to
            // beat: never promote/export a slower live ending over it.
            let gs = search.adopt_incumbent(&pads)?;
            // Preserve the target-ROM incumbent `Route` before `attach_human_guide`
            // so pose-matched time-shifted `prop` runs alongside `--guide-m64`!
            search.attach_incumbent_route(m64_path, &pads)?;
            let n = search.seed(pads)?;
            println!("load-m64 (guide-mode seed): {m64_path}: loaded {n} Atlas buckets ({n_frames} frames)");
            if let Some(f) = gs {
                println!("load-m64: incumbent reaches the Grand Star at f{f}; held as the completion to beat");
            }
        }
        if !args.loads.is_empty() {
            load_items(&mut search, &args.loads)?;
        } else if args.load_m64.is_none() {
            search.seed_boot()?;
        }
        // Replay `--guide-m64` on an independent SM64GameGenerator so a US human guide can
        // track a JP search cleanly without mutating global `obrrt_core::version::current()`.
        let guide_t0 = Instant::now();
        let guide_rom_bytes = rom_at(args.guide_rom.as_deref().or(args.rom.as_deref()))?;
        let guide_gen = obrrt_core::version::simulator(guide_rom_bytes)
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
                guide_sts.push(crate::speed::read_phase_state(&ggame, (t + 1) as u32, false, guide_v));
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
        search.seed_boot()?;
    } else {
        load_items(&mut search, &args.loads)?;
    }
    for manifest in &args.transplants {
        anyhow::ensure!(search.transplant_run(std::path::Path::new(manifest), &rom_digest)?,
            "transplant-run: {manifest}: RNG gate rejected");
        println!("transplant-run: {manifest}: pending");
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
        && !args.no_auto_speed;

    if args.load_m64.is_some() && search.tree.has_any_rng_lens() && !args.no_auto_speed {
        eprintln!(
            "WARNING: --load-m64 with RngLens active without --no-auto-speed; distinct RngLens buckets are preserved from exit domination, pass --no-auto-speed if harvesting slower RNG dials across the full window."
        );
    }
    if auto_speed {
        let epoch_secs: f64 = AUTO_SPEED_EPOCH_SECS;
        let max_save_mb: usize = args.max_save_mb.unwrap_or(4096);
        let mut auto_sharer = Some(Sharer::new(args.seed ^ 0x5A17_54A7));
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
                    if let Some(dl) = search.directives_line(10) {
                        println!("  directives (kind:tried/met/+cells): {dl}");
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
            // The whole run to the end (the Grand Star), not the route's last milestone
            // (the entry to the final fight): a run that stops there is not a record.
            let full = search.full_run()?;
            if let Some(full) = full
                && full.len() < best_full_pads.len()
            {
                let old_f = best_full_pads.len();
                best_full_pads = full;
                if let Some(exp_path) = &args.export_m64 {
                    crate::archive::write_m64_pads(exp_path, &best_full_pads)?;
                }
                let _ = crate::archive::write_m64_pads(&format!("{dir}/fastest.m64"), &best_full_pads);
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
            if let Some(full) = search.full_run()?
                && full.len() <= best_full_pads.len()
            {
                crate::archive::write_m64_pads(exp_path, &full)?;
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
                if let Some(dl) = search.directives_line(10) {
                    println!("  directives (kind:tried/met/+cells): {dl}");
                }
                if let Some(ll) = search.lens_telemetry_line(8) {
                    println!("  lenses (name:cells/hits/vals): {ll}");
                }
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
                println!("calibration (p decile: chg/imp (n)): {}", search.calibration());
                println!("thompson: {}", search.thompson_telemetry());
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
        let pads = search.export_pads()?;
        crate::archive::write_m64_pads(exp_path, &pads)?;
        let best_cell = search.export_cell();
        let (ky, st) = crate::speed::progress(&search.archive.cells[best_cell]);
        println!("exported {exp_path}: frames={} stars={} keys={}", pads.len(), st.unwrap_or(0), ky.unwrap_or(0));
    }
    if let Some(adh) = search.human_adherence_line() {
        println!("{adh}");
    }
    println!("calibration: {}", search.calibration());
    println!("thompson: {}", search.thompson_telemetry());
    println!("operators (expansions/+added/^improved): {}", search.operators_line());
    if let Some(dl) = search.directives_line(16) {
        println!("directives (kind:tried/met/+cells): {dl}");
    }
    if let Some(ll) = search.lens_telemetry_line(16) {
        println!("lenses (name:cells/hits/vals): {ll}");
    }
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
    // Typed in-process flag table (never mutates the OS environment).
    obrrt_core::flags::set_default(key, val);
}

/// `atlas_search`'s arguments, unchanged, after installing the obrrt sibling
/// crates' feature defaults (`OBRRT_*`, read by objectives/search/spec via
/// `obrrt_core::flags::var`) into the in-process typed flag table; the OS
/// environment is never mutated and explicit env vars still win. All `OSS_*` search parameters are
/// typed flags now ([`config_from_args`]), so nothing `OSS_*` is set here.
pub fn atlas_args(raw: Vec<String>) -> Vec<String> {
    set_default("OBRRT_GROUNDS_FIX", "1");
    set_default("OBRRT_MOVES", "1");
    set_default("OBRRT_MOVE_GA", "1");
    set_default("OBRRT_MOVE_GA_EXTRA", "1");
    set_default("OBRRT_MOVES_MODES", "1");
    set_default("OBRRT_MOVES_EXTRA", "1");
    set_default("OBRRT_MOVES_SEEDED", "1");
    set_default("OBRRT_CALM", "1");
    set_default("OBRRT_GA_GAMMA", "0.995");
    // `OBRRT_TECH` and `OBRRT_EXCLUDE_KINDS` are configured declaratively
    // from the loaded Atlas (`Root.params.tech`, `tech_explore`, `exclude_directives`)
    // in `venturi::run`, with env vars overriding if explicitly passed.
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
    // The OSS_* unified defaults (GA share/by/harvest, frontier, async, corridor)
    // live in `Config::unified`; regime-specific prop/explore/select/ga_target are
    // applied by `SpeedConfig::apply_regime_defaults`.
    set_default("OBRRT_GA_KEEP_SEED", "1");
    set_default("OBRRT_GA_SCALE", "1.5");
    set_default("OBRRT_GA_BUDGET", "1");
    raw
}
