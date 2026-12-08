//! `atlas_search`: Unified Adaptive Venturi Atlas-Directive Search CLI.
//!
//! Runs ONE unified adaptive loop (no `--mode explore` / `--mode speedup` split):
//! - Unsolved (no route): high frontier/directive exploration (~88%) + light
//!   subtree propagation (~12%), `dominated()` pruning OFF.
//! - `--guide-m64` (unsolved): blends exploration + lazy cross-ROM guide
//!   grafting + propagation (`dominated()` OFF).
//! - `--load-m64` / `--pipe` OR goal/ending reached live mid-run: automatically
//!   promotes into adaptive speedup-dominant (~55% ReachRoute GA + ~25%
//!   Off-Route Explore + ~20% Propagation/Anchor Cascades, `dominated()` ON).

use anyhow::Result;

fn main() -> Result<()> {
    let raw: Vec<String> = std::env::args().collect();
    if raw.iter().skip(1).any(|a| a == "-h" || a == "--help") {
        print!("{}", venturi::run::atlas_search_help());
        return Ok(());
    }
    venturi::build_guard::enforce("atlas_search");
    let args = venturi::run::Args::parse(venturi::run::atlas_args(raw).into_iter())?;
    venturi::run::run(args, false)
}
