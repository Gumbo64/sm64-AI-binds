//! `atlas_search`: Unified Atlas-Directive Search CLI (`explore` and `speedup`
//! sharing the exact same hierarchical `Atlas` of `Facet`s and `Directive`s).
//!
//! Sets sensible mode defaults when environment overrides are unset:
//! - `--mode explore`:
//!     `OSS_GA=0.80`, `OSS_GA_BY=frames`, `OSS_GA_HARVEST=ends`,
//!     `OSS_FRONTIER=0.65`, `OBRRT_GA_SCALE=2.0`, `OBRRT_GA_BUDGET=1`
//! - `--mode speedup`:
//!     `OSS_GA=0.80`, `OSS_GA_BY=frames`, `OSS_GA_HARVEST=winner`,
//!     `OSS_SELECT=route`, `OSS_GA_TARGET=hybrid`, `OSS_PROP=0.25`,
//!     `OSS_CORRIDOR=700`

use anyhow::Result;

fn set_default(key: &str, val: &str) {
    if std::env::var_os(key).is_none() {
        // Safe: single-threaded at process startup before spawning rayon workers.
        unsafe { std::env::set_var(key, val) };
    }
}

fn main() -> Result<()> {
    let raw: Vec<String> = std::env::args().collect();
    let mut is_speedup = false;
    let mut directives: Option<String> = None;
    let mut forwarded = Vec::with_capacity(raw.len());
    let mut i = 0;
    while i < raw.len() {
        if raw[i] == "--mode" && i + 1 < raw.len() {
            is_speedup = raw[i + 1] == "speedup";
            forwarded.push(raw[i].clone());
            forwarded.push(raw[i + 1].clone());
            i += 2;
        } else if raw[i] == "--directives" && i + 1 < raw.len() {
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
    // `OBRRT_TECH` and `OBRRT_EXCLUDE_KINDS` are now configured declaratively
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
    if is_speedup {
        set_default("OSS_GA", "1.0");
        set_default("OSS_GA_BY", "frames");
        set_default("OSS_GA_HARVEST", "winner");
        set_default("OSS_SELECT", "route");
        set_default("OSS_GA_TARGET", "hybrid");
        set_default("OSS_PROP", "0.15");
        set_default("OSS_SPEED_EXPLORE", "0.15");
        set_default("OBRRT_GA_KEEP_SEED", "1");
        // Default to NO corridor so speedup can discover global route shortcuts
        // (faster stars, LakituSkip, skipping detours) as well as local movement shaves!
        set_default("OSS_CORRIDOR", "0");
        set_default("OBRRT_GA_SCALE", "1.5");
        set_default("OBRRT_GA_BUDGET", "1");
    } else {
        set_default("OSS_GA", "0.95");
        set_default("OSS_GA_BY", "expansions");
        set_default("OSS_GA_HARVEST", "winner");
        set_default("OSS_FRONTIER", "0.98");
        set_default("OBRRT_GA_SCALE", "1.5");
        set_default("OBRRT_GA_BUDGET", "1");
    }
    let args = oss2::run::Args::parse(forwarded.into_iter())?;
    oss2::run::run(args, false)
}
