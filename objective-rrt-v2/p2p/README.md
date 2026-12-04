# oss2-p2p: oss2 over iroh

Every peer runs its own oss2 search: its own atlas, goal and seed. Peers
publish the replays that gave them something new and play other peers'
replays through their own archive. No peer's claims are trusted. A replay is
worth exactly what it does to *your* buckets, and each peer is tuned in or out
by that alone. The tuning is the same whether a peer is malicious, playing
another game, or just after a different goal: a peer whose replays don't help
you costs a few kiloframes of the explore share and is then ignored.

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
  attributes the replay to its author, not to whoever relayed it. An announce
  also carries the replay's zone and the frame it entered it (see below).
- **Feeds** (ALPN `oss2-p2p/2`, one QUIC bi stream per request):
  `Feed { since, max }` returns a peer's newer signed announces (its last
  512): its own replays and the others' replays it relays, plus its 3
  best-rated peers (peer exchange).
- **Replays** are [iroh-blobs](https://docs.rs/iroh-blobs): lz4-compressed
  `.m64` frames, named by their BLAKE3 hash and verified as they stream, so
  any peer can serve them and none can swap them. The size is checked against
  the announced length before downloading.

Requests to a peer share one cached connection per protocol, up to 8 fetches
run at once (`FETCH_AHEAD`), and the search plays what has arrived for up to
`--ingest-ms` (30) per step.

### Relaying (fan-out)

A replay that gave us at least 2 gain, and at least what we ask per kiloframe
of a peer, goes into our own feed as its author signed it, and we keep it in
our blob store and serve it. Peers that poll us see it and fetch it from us
(relayers first, then the author), so good replays spread past their author,
reach peers that never met the author, and outlive the author leaving. The
author is still the one credited or blamed: the signature names it, and
scoring is per author. `tests/relay.rs` checks this: B relays A's replay, A
shuts down, and C, which only knows B, still gets it (credited to A).

Tuning in means polling a peer's feed more often (every 5 s for the best
peer, up to 60 s for worse ones, 32 s for one not yet measured) and fetching
more of what's pending from it. Tuning out means dropping its announces and
not polling it at all. Peers whose feed can't be reached 5 times in a row are
forgotten; at most 256 peers and 3 referrals per feed are kept.

## Scoring (`src/score.rs`)

Each played replay is measured by what it changed in our archive
(`bridge::measure`), by the same weights a peer uses to choose what to publish
(`score::Weights`, `--w-*`):

    gain = 1·added' + 0.25·improved + 1·(seconds saved) + 25·(stages reached) + 5·(seconds stages reached sooner)

- `added'`: new buckets, each worth `100/(100+n)` in a group already holding
  `n` (`--dense`). Bulk in a crowded area counts for little, and a new area
  counts fully.
- Seconds saved count once per group (the largest saving among its improved
  buckets). One faster route improves hundreds of buckets by about the same
  amount, and that's one improvement.
- Stages are the atlas's groups: reaching one first, or sooner (its earliest
  bucket), is the milestone term and dominates.

A peer's worth is gain per 1000 frames emulated for it (at least 300 per
replay; a failed fetch is charged the replay's length at gain 0, so peers that
don't deliver get measured and tuned out). This is modelled as a Poisson rate
with a Gamma prior (1 gain per kf), and the sums decay with a 15-minute
half-life (`--half-life`), so old records fade and tuned-out peers get another
try later.

Which pending replay to fetch next:
- among measured peers (5 kf or more), the highest Thompson sample, which must
  also clear half our own search's gain per kf (`--vs-own`). Below that, our
  own search makes better use of the frames;
- peers not yet measured may take `--explore` (20%) of the foreign-frame
  budget, so any number of fresh identities share that slice, each with
  replays of at most `--probation` (20000) frames;
- a measured peer below 5% of the best peer's mean is tuned out.

Foreign replays are capped at `--budget` (15%) of the search's own frames,
plus a `--warmup` of 60 kf on top.

## What gets published (`src/bridge.rs`)

Every `--publish-secs` (20), up to `--publish-k` (8) replays are chosen from
the buckets this peer's *own* search added or improved since the last round.
Buckets and stages a peer gave it are never re-shared, since they would only
echo back. Selection favours novelty over trimming, by the receivers' weights:

- a new bucket is worth `w-add·100/(100+n)`; an improvement is worth
  `w-improve` plus `w-sec` per second saved, or nothing if it saves under
  `--min-saved` (15) frames; the bucket that is now a stage's earliest carries
  that stage's milestone worth;
- a replay to a node collects the worth of everything on its path, longest
  first, so a replay that is a prefix of a chosen one is dropped (the longer
  one carries it);
- replays carrying a stage reached first or sooner always go; then one
  replay per bucket group, then the rest by worth, so a round covers
  different places rather than `k` variants of one.

### Zone slices

Peers often reach the same level by different routes; then no prefix is
shared and a full replay mostly retraces the other route. So each announce
carries the zone the replay ends in and the frame it entered that zone
(`Archive::since_entry`). If our path parts from the replay before it enters
the zone, and our earliest entry into that zone is no later than its entry,
only its part in the zone is played, from that entry of ours
(`bridge::ingest_zoned`), past what earlier slices from that entry already
played (`shared_prefix_from`). In-level movement
often carries over whichever way the level was entered. If it doesn't, the
peer is charged for it like any other replay. A replay that enters the zone
sooner than we do, or a zone we haven't reached, is played whole: its way in
is the news.

### Solved-route optimization

`--load-m64 route.m64` runs the hook too (OSS2's unified adaptive loop auto-promotes
to solved-route optimization). Persistent-tree epochs may start a fresh archive (`Search::reset_for_speedup`); the bridge notices
(fewer nodes or replacements than at its last step) and starts over from it.

Each round also publishes, ahead of everything else, the replay to every
route milestone our own search now reaches sooner than at the last round (a
new record above all; `Bridge::route_leads`). In speed mode a round has
thousands of improved buckets, and a record mustn't be outranked by them. A
peer plays it like any replay; its own speed search then finds the faster
route in its archive at the end of the epoch and adopts it.

## Limits

- A replay is played from the deepest *cell* on its shared prefix, not the
  deepest node: a match that ends inside a node's inputs, or at a node whose
  cell has since been replaced, starts from an earlier cell.
- Relayers are credited nothing for curation; a peer whose relays are good
  is only polled as often as its own replays earn.
