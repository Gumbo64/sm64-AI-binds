//! venturi over iroh: every peer runs its own venturi search (any atlas, any
//! goal), publishes the replays that gave it something new, and plays other
//! peers' replays through its own archive. Nobody's claims are trusted: a
//! replay is worth what it does to *our* buckets, and each peer is tuned in or
//! out by exactly that (see `score`). See README.md.
//!
//! - `wire`: messages, signatures, replay packing.
//! - `score`: per-peer gain per frame, Thompson sampling, decay.
//! - `bridge`: the search side (venturi's per-step hook): play in, pick out.
//! - `keyfile`, `fetch`, `atlas`, `sys`: the stable identity, `--join-url`/`--atlas-url`, built-in atlases, threads/priority/RAM defaults.
//! - `node`: the iroh side: gossip, feed protocol, replays as iroh-blobs, fetch/poll/relay tasks.

pub mod bridge;
pub mod node;
pub mod score;
pub mod wire;
pub mod atlas;
pub mod best;
pub mod fetch;
pub mod keyfile;
pub mod sys;
