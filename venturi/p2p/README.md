# venturi-p2p: venturi over iroh

## Run on Any Device (30 seconds)

You need two things: your own SM64 ROM (we never ship one) and a ticket from a
running peer. Everything else is downloaded. Release files are named
`venturi-p2p-<target>.tar.gz` (`.zip` on Windows) and come with a `.sha256` file;
`join.sh` checks it and stops on a mismatch.

| Device | Command |
|---|---|
| Linux, macOS (Apple silicon), WSL | in the folder with your ROM: `curl -fsSL https://github.com/Gumbo64/sm64-AI-binds/releases/latest/download/join.sh \| bash -s -- <ticket>` |
| Windows | unzip the release, put the ROM in that folder, then in a terminal there: `.\venturi-p2p.exe --join <ticket> --builtin-atlas star120_jp` |
| Docker (amd64, arm64) | `docker run --rm -v ./baserom.jp.z64:/rom.z64:ro venturi-p2p --rom /rom.z64 --join <ticket> --builtin-atlas star120_jp` |
| Raspberry Pi, ARM cloud (64-bit Linux) | same as Linux |
| Android (Termux) | no direct binary: see below |

To read the script first, download it or see `p2p/deploy/join.sh`. The ticket can also be an `https://` URL that serves one as plain text
(`--join-url <url>`).

- **ROM.** Put it in the current folder, its parent, or your home folder, pass
  `--rom <file>`, or set `OSS_ROM`. `.z64`, `.v64` and `.n64` all work; the
  last two are byte-swapped in memory. The default atlas is JP, so use a JP ROM
  with it. If no ROM is found you get a short `FIX:` message and nothing runs.
- **Atlas.** `--builtin-atlas star120_jp` (the default in `join.sh`) or `star16_moatwarp_jp` needs no
  file. Or `--atlas <file.json>` (releases include `atlases/`) or
  `--atlas-url <url>`.
- **Being polite to the machine.** By default one core is left free and the
  process runs at low priority. Change it with `--threads auto|all|N` and
  `--priority low|normal`. The save-state memory cap is `--save-budget-mb`.
- **Starting a swarm.** Run without a ticket; the first line prints one. For a
  ticket that survives restarts, keep the node key and write the ticket out:
  `venturi-p2p --secret-key seed.key --ticket-out ticket.txt ...`. Publish
  `ticket.txt` as plain text and others can use `--join-url`. A small always-on
  box can run `--seed-only --topic sm64-jp` (use the topic your peers use). Keep `seed.key` private and out of git.
- **No release yet?** Until the first `p2p-v*` release is published the download
  fails. `join.sh` says so and uses a local `target/release/venturi-p2p` if there
  is one. Build it with `cargo build --release -p venturi-p2p` in
  `venturi/`. `VENTURI_RELEASE_URL` points the script at another location.
- **Android (Termux).** The Linux release is built for glibc and does not run
  on Termux. Either install Debian with `proot-distro` and run `join.sh` there,
  or build with Termux's own Rust and set `VENTURI_BIN`. Neither is tested yet.
- **Docker image.** Build it from the repository root:
  `docker buildx build -f venturi/p2p/deploy/Dockerfile -t venturi-p2p .`
  Add `-v venturi-data:/data` to keep a key and ticket between runs.
- **Builds.** The release workflow is `.github/workflows/release-p2p.yml`
  (manual run or a `p2p-v*` tag). It builds Linux x86_64 and aarch64, macOS
  arm64 and Windows x86_64.


## What it does

Every peer runs its own venturi search: its own atlas, goal and seed. Peers
publish the replays that gave them something new and play other peers'
replays through their own archive. No peer's claims are trusted. A replay is
worth exactly what it does to *your* buckets, and each peer is tuned in or out
by that alone. The tuning is the same whether a peer is malicious, playing
another game, or just after a different goal: a peer whose replays don't help
you costs a few kiloframes of the explore share and is then ignored.

```sh
cargo build --release -p venturi-p2p
# first peer: prints `p2p: endpoint <id> ticket <ticket>`
target/release/venturi-p2p --atlas engine/atlases/star16.json 60
# others: same arguments as atlas_search, plus --join
target/release/venturi-p2p --join <ticket> --atlas engine/atlases/bob_rush.json 60
```

`--local` skips iroh's relays and DNS lookup (same machine or LAN). Without it,
peers find each other through n0's relays and hole punching, so a ticket works
across NATs. All p2p options are listed in `src/bin/venturi-p2p.rs`. Everything
else is passed to `atlas_search`'s parser (`venturi::run::atlas_args`).

## How it fits in venturi

Three small changes in venturi:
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

Peers choose the addresses your node connects to, including ones on your own network, so use a firewall or a separate machine for a public swarm.

- **Gossip** (`iroh-gossip`, topic `blake3("venturi-p2p/v1/" + --topic)`): each
  publish round broadcasts one signed `Announce` (its best replay, plus the
  author's address). This is light sampling and discovery. The signature
  attributes the replay to its author, not to whoever relayed it. An announce
  also carries the replay's zone and the frame it entered it (see below).
- **Feeds** (ALPN `venturi-p2p/2`, one QUIC bi stream per request):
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

## Best and refresh replays (`src/best.rs`)

A run loaded at startup is never news in a feed, and a quiet swarm sends nothing. Two small mechanisms cover that.

**Best, once per connection.** When a peer first connects (either direction, any protocol) each side sends `Req::Best`; the reply is at most two signed entries: the fastest replay that completes the atlas's goal and the furthest replay (ranked by `Archive::progress_rank`, the same ordering `--export-m64` uses). Entries are hints: an entry is skipped without a download if its own fields show it cannot beat ours, if its hash is known, or if the author is tuned out. A fetched replay is played through our own archive in slices of about 120 ms (the search keeps running), one in flight at a time, at most one per unproven author per hour, up to `max_frames`, and its whole cost is charged to the author's score. Best replays do not count against the feed's foreign-frame budget; the score is their limit. A replay we played and now hold as our best is served under its original author's signature. Asked again only after a real disconnect and reconnect, at most every 10 minutes. A feed offer longer than the 20,000-frame probation limit from an unproven peer goes through this pipeline instead of being dropped. Our own bests are cached in the run directory (`p2p_best_<rom>-<atlas hash>.bin`, written atomically) and played again on load before they are served.

**Refresh, every `--refresh-every` s (default 60, 0 = off).** Each peer announces (1) one off-route bucket: a random tip of a branch not on its best replay's path, marked as a refresh and never scored (one per author per interval; all refreshes share a fixed budget of 3% of our own frames plus a small warmup), and (2) its best completion again, as an entry only.

`--no-best` turns asking and serving off. `--get-best <out.m64> --join <ticket>` asks, fetches, replays on a ROM if one is found (else the file is written and labelled unverified) and exits. A `--seed-only` peer has no ROM and no search, so it neither asks nor serves; serving bests safely from a seed would need a ROM-backed verifier (or caching only replays verified by a peer it trusts).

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

`--load-m64 route.m64` runs the hook too (Venturi's unified adaptive loop auto-promotes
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
