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

fn main() -> Result<()> {
    let args = oss2::run::Args::parse(oss2::run::atlas_args(std::env::args().collect()).into_iter())?;
    oss2::run::run(args, false)
}
