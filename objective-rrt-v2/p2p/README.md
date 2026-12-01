# oss2-p2p: oss2 over iroh

Every peer runs its own oss2 search: its own atlas, goal and seed. Peers
publish the replays that gave them something new and play other peers'
replays through their own archive. No peer's claims are trusted. A replay is
worth exactly what it does to *your* buckets, and each peer is tuned in or out
by that alone. The tuning is the same whether a peer is malicious, playing
another game, or just after a different goal: a peer whose replays don't help
you costs a few thousand frames and is then ignored.

```sh
cargo build --release -p oss2-p2p
# first peer: prints `p2p: endpoint <id> ticket <ticket>`
target/release/oss2-p2p --atlas oss2/atlases/star16.json 60
# others: same arguments as atlas_search, plus --join
target/release/oss2-p2p --join <ticket> --atlas oss2/atlases/bob_rush.json 60
```

`--local` skips iroh's relays and DNS lookup (same machine or LAN). Without it,
peers find each other through n0's relays and hole punching, so a ticket works
across NATs. All p2p options are listed in `src/bin/oss2-p2p.rs`. Everything
else is passed to `atlas_search`'s parser (`oss2::run::atlas_args`).

## How it fits in oss2

Three small changes in oss2:
- `run::run_with` takes a per-step hook.
- `atlas_search`'s argument and env defaults moved into `run::atlas_args`.
- `Search::seed_from(cell, inputs)` plays from a cell as `Search::seed` plays
  from power-on (no stop at a death or when a busy state ends).

The hook runs on the coordinator thread, where playing on the coordinator's
game is safe even during `run_async`.

A replay isn't played from power-on. The bridge walks the archive's input tree
(`Archive::keep_kids`, turned on at the first ingest) to the deepest cell whose
path from power-on is a prefix of the replay, and plays only the rest from
there (`bridge::ingest_pads`). The cells on the shared prefix are already ours
at the same frames, so the archive ends up as a full replay would leave it.
The peer is charged only the frames emulated: the start cell's restore, then
the rest. `tests/prefix_ingest.rs` checks this against `Search::seed`.

## Protocol (`src/wire.rs`, `src/node.rs`)

- **Gossip** (`iroh-gossip`, topic `blake3("oss2-p2p/v1/" + --topic)`): each
  publish round broadcasts one signed `Announce` (its best replay, plus the
  author's address). This is light sampling and discovery. The signature
  attributes the replay to its author, not to whoever relayed it.
- **Direct requests** (ALPN `oss2-p2p/1`, one QUIC bi stream each):
  - `Feed { since, max }`: the author's newer replays (its last 512), plus
    its 3 best-rated peers (peer exchange).
  - `Get { hash }`: one replay, lz4-compressed `.m64` frames. It is checked
    against the BLAKE3 hash, so it can't be swapped in transit.

Tuning in means polling a peer's feed more often (every 5 s for the best
peer, 60 s for the worst) and fetching more of what's pending from it.
Tuning out means dropping its announces and not polling it at all.

## Scoring (`src/score.rs`)

Each played replay is diffed against the archive before and after:

    gain = 1·added + 0.25·improved + 1·(seconds saved)      (--w-add, --w-improve, --w-sec)

A peer's worth is gain per 1000 frames emulated for it. This is modelled as a
Poisson rate with a Gamma prior (1 gain per 1 kf), and both sums decay with a
15-minute half-life (`--half-life`), so old records fade and tuned-out peers
get another try later. Fetches go to the peer with the highest Thompson
sample. A fixed share (`--explore`, 20%) is reserved for peers with under
20 kf measured, so any number of fresh identities can only ever take that
share. A measured peer below 5% of the best peer's mean is tuned out.

Foreign replays are capped at `--budget` (15%) of the search's own frames,
plus a `--warmup` of 60 kf on top.

## What gets published (`src/bridge.rs`)

Every `--publish-secs` (20), up to `--publish-k` (8) replays are chosen from
the buckets this peer's *own* search added or improved since the last round.
Buckets a peer gave it are never re-shared, since they would only echo back.
Selection favours novelty over trimming:

- a new bucket is worth `w-add`; an improvement is worth `w-improve` plus
  `w-sec` per second saved, or nothing if it saves under `--min-saved` (15)
  frames;
- a replay to a node collects the worth of everything on its path, longest
  first, so a replay that is a prefix of a chosen one is dropped (the longer
  one carries it);
- the first pass takes one replay per bucket group, then the rest by worth,
  so a round covers different places rather than `k` variants of one.

## Limits and next steps

- A replay is played from the deepest *cell* on its shared prefix, not the
  deepest node: a match that ends inside a node's inputs, or at a node whose
  cell has since been replaced, starts from an earlier cell. A replay we
  already have costs nothing, so a peer that only echoes our replays back is
  never measured (its score stays at the prior). Zone-relative slices
  (`since_entry`) would let differently-routed peers share in-level movement.
- Blobs are served only by their author. `iroh-blobs` would let popular
  replays fan out across the swarm.
- Speed mode (`--mode speedup`) runs the hook too, but its own cells are
  route-relative; sharing has only been exercised in explore mode.
