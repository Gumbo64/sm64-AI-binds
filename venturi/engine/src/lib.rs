//! venturi, "scattershot v2": objective-scattershot's Go-Explore archive (one
//! state per schema key, Thompson selection by stage group, first-or-faster
//! merge, sparse checkpoint saves) with a share of its random-input rollouts
//! ("pellets") replaced by venturi's GA towards a generated
//! objective, whose fitness is the discounted decrease of the objective's
//! per-state ETA. See README.md.
//!
//! - `objective`, `objectives`, `util`: the schema tree and the key-writing
//!   kinds, re-exported from the vendored objective-scattershot crate
//!   (`../scattershot`, which obrrt-search uses too): not duplicated here.
//! - `archive`: cells, the input tree, checkpoint saves, groups, selection.
//! - `store`: compact save states.
//! - `inputs`: pellet input operators.
//! - `sampling`: Beta posteriors and draw-once Thompson selection (no game knowledge).
//! - `m64`: the movie codec.
//! - `ga`: the GA expansion (`OSS_GA`).
//! - `search`: the loop, stats and output.
//! - `speed`: speed mode (`--pipe`, `OSS_CORRIDOR`, `OSS_SELECT=route`,
//!   `OSS_GA_TARGET=route`, `OSS_PROP`): make a piped obrrt2 route faster.
//! - `share`: input sharing between zone entries (the `oss_share` example).
//! - `config`, `run`: settings and the command-line run.

pub use objective_scattershot::{objective, objectives, util};

pub mod archive;
pub mod bindings;
mod archive_cold;
mod archive_port;
pub mod build_guard;
pub mod config;
pub mod directive_bandit;
pub mod eta_audit;
pub mod follow_guide;
pub mod ga;
pub mod gpu_seed;
pub mod inputs;
pub mod inverse_rng;
pub mod lens_telemetry;
pub mod m64;
pub mod matrix;
pub mod memstats;
pub mod rom;
pub mod rng_lut;
pub mod route_graph;
pub mod run;
pub mod sampling;
pub mod search;
pub mod segment;
pub mod share;
pub mod speed;
pub mod splice;
pub mod store;
pub mod validate;

#[cfg(test)]
mod perf_bench;
#[cfg(test)]
pub mod testutil;
#[cfg(test)]
mod tests;
