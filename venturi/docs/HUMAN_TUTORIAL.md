# Venturi Human Tutorial: from zero to verified SM64 TAS segments

This is a hands-on course for a person (not an agent) who wants to use the Objective-RRT v2 / **Venturi** framework in this repo. Each lesson has copy-paste commands, the output you should expect, and a short "what just happened". Do the lessons in order; each one takes about 10–30 minutes.

> [!NOTE]
> Every command assumes you are in the framework directory:
> ```bash
> cd /workspaces/sm64-combined/sm64-AI-binds/venturi
> ```
> The deep-dive references for agents live in `/workspaces/sm64-combined/.agents/skills/*/SKILL.md`. This tutorial links to them at the end of each lesson.

---

## 0. Setup & the mental model in plain English

### What's installed

| Thing | Where | What it is |
|---|---|---|
| SM64 game cores | `sm64-binds-jp/WASM/sm64_headless.jp.wasm`, `sm64-binds/WASM/sm64_headless.us.wasm` | The real game compiled to WebAssembly, with no graphics. Runs about 30,000 frames per second per CPU core. |
| ROMs | `/workspaces/sm64-combined/baserom.jp.z64`, `sm64-AI-binds/baserom.us.z64` | Used by the Rust search binaries. |
| Search binaries | `target/release/atlas_search`, `atlas_audit`, `venturi-p2p` | The Rust search engine (built by the engine owner with `cargo`). |
| Python CLI | `tools/venturi_cli.py` | Verify, diff, inspect, fix headers, audit atlases, and get viewer links. |
| Viewer | `http://localhost:5173/sm64-viewer/` | Plays any `.m64` in your browser. |
| Live search dashboard | `:8095` (via the viewer's Venturi page) | Watch a search grow while it runs. |
| GPU sidecar | `127.0.0.1:18099` | RTX 4080 batch RNG/kinematics screening (optional). |

Sanity check (about 40 seconds; it should end with `SUMMARY: 31 passed, 0 failed`):
```bash
bash tools/venturi_cli_smoketest.sh
```

### The mental model (5 sentences)

1. A **TAS** is a list of controller inputs, one per frame, stored in an `.m64` file. If you replay the same inputs from power-on, you get the same game, exactly.
2. Finding fast input lists is a **search** over an astronomically large tree. Venturi keeps an **archive** of interesting game states ("cells") and keeps branching from the most promising ones (Go-Explore style).
3. What counts as "the same kind of state" is decided by the **atlas**: a JSON tree of **facets** that turn a game state into a bucket key (which level, which star count, roughly where Mario is, how many coins...). One bucket keeps only its best state.
4. Which way to push is decided by **directives** (goals like "collect that coin", "talk to that NPC", "long-jump toward the star"), each with an **ETA** (estimated frames to finish). A genetic algorithm and bandits pick which directive to try from which cell.
5. Finished pieces ("visits", one course trip each) are **stitched** into a full 120-star run, and every deliverable must replay **from frame 0 with zero memory edits**.

Two vocabulary items you'll see everywhere:
- **Frame F** = the game state after F inputs (frame 0 = power-on).
- **first_hit** = the first frame where the goal (for example "33 stars") is reached. That is the real time, not the file length.

---

## Lesson 1: verify, diff, inspect and watch `.m64`s

### 1.1 Verify a movie

```bash
python3 tools/venturi_cli.py verify runs/jp120_m1_star33.m64 --expect-stars 33
```
Expected (abridged):
```
FILE   runs/jp120_m1_star33.m64  (40289 inputs, rom=JP)
HEADER crc1=0x4eaa3d0e country=0x004a v3 samples=40289 start_type=2 canonical=True
REPLAY frames 0..40289 from power-on, ZERO RAM edits
END    L26A1 action=0x0000192b pos=[0.0, 102.0, -1000.0] stars=33 ...
COURSES 7/7: 4/15 BOB WF CCM BBH
CHECK  expect_stars: PASS first_hit@frame 40172 (... trailing=117f)
RESULT PASS
```
What happened: the CLI read the 1024-byte header, saw the JP CRC, booted the JP core, played all 40,289 inputs and checked the save file. The 33rd star was grabbed at frame 40,172. The last 117 frames are the exit animation and are not part of the split time.

Try the full game and the US original:
```bash
python3 tools/venturi_cli.py verify runs/pass2_compile/master_pass2_120star_jp.m64 --expect-grand-star --events | tail -5
python3 tools/venturi_cli.py verify /workspaces/sm64-combined/sm64-binds/tas/tasvideos-7310M-120star.m64 --expect-grand-star
```

### 1.2 Headers: the #1 beginner mistake

The header tells the tool which game version to run. A US movie with a JP header replays on the wrong game and turns into garbage.
```bash
cp /workspaces/sm64-combined/sm64-binds/tas/tasvideos-7310M-120star.m64 /tmp/us.m64
python3 tools/venturi_cli.py fix-header /tmp/us.m64 --rom us --dry-run   # shows BEFORE/AFTER, writes nothing
python3 tools/venturi_cli.py fix-header /tmp/us.m64 --rom us             # rewrites header, keeps /tmp/us.m64.bak
```
Only the header changes; the inputs are byte-identical.

### 1.3 Find where two movies split

```bash
python3 tools/venturi_cli.py diff runs/jp120_m1_star33.m64 runs/pass2_compile/master_pass2_120star_jp.m64
```
```
  input   first differs at +8907 ...
  action  first differs at +8908 ...
  stars   first differs at +8923 (A=6 B=5)
FIRST STATE DIVERGENCE at +8908
```
Read it as: the two movies are identical for 8,907 inputs, one input differs, and from the next frame on Mario's state differs. Cross-version works too (JP boots in 1,579 frames, US in 1,646):
```bash
python3 tools/venturi_cli.py diff /tmp/us.m64 runs/jp120_m1_star33.m64 --from-a 1646 --from-b 1579 --max-frames 3000
```

### 1.4 Look inside a frame

```bash
python3 tools/venturi_cli.py inspect runs/jp120_m1_star33.m64 --frames 1579,40172
python3 tools/venturi_cli.py inspect runs/TTC_rng_free_rocket_JP.m64 --frames 146000 --objects --radius 1200
```
`--objects` lists every live object near Mario: slot, behaviour address, interaction type and position. That's how you find "which Goomba is that".

### 1.5 Watch it

```bash
python3 tools/venturi_cli.py viewer-url runs/jp120_m1_star33.m64 --start 40000 --title "M1 last star"
```
Open the printed `http://localhost:5173/sm64-viewer/?m64=...` link. `start` jumps to that frame.

**Deeper:** `.agents/skills/venturi-replay-analysis/SKILL.md`.

---

## Lesson 2: running `atlas_search`

> [!NOTE]
> There is no `--mode` switch. `atlas_search` runs one adaptive loop: it explores while it has no route, and optimizes the route once one is loaded (`--load-m64`) or found. Passing `--mode` is an error. Run `./target/release/atlas_search --help` for the flags of your build.

### 2.1 Always lint first

```bash
./target/release/atlas_search --validate-atlas engine/atlases/coin100_ttc_jp.json
```
Expect `=== ATLAS VALIDATION (PASS) ... Errors: 0`.

### 2.2 A first search (find any route from a prefix)

```bash
nice -n 10 ./target/release/atlas_search --atlas engine/atlases/coin100_ttc_jp.json 5 \
    --rom ../baserom.jp.z64 --threads 2 --seed runs/TTC_rng_free_rocket_JP.m64 \
    --out runs/tutorial_ttc
```
- `5` = minutes, `--threads 2` = CPU budget (be polite: this machine is shared), `--seed` = a movie whose states are loaded into the archive first.
- Output goes to `runs/tutorial_ttc/` (`stats.json`, `cells.jsonl`, `tree.bin`).

Watch it live: open `http://localhost:5173/sm64-viewer/?venturi=` and pick `tutorial_ttc`. You'll see cells (states) appear on the map, colour-coded by stage.

### 2.3 Make an existing route faster

```bash
nice -n 10 ./target/release/atlas_search --atlas engine/atlases/star120_jp.json 10 \
    --rom ../baserom.jp.z64 --threads 2 --load-m64 my_route.m64 \
    --export-m64 my_route_fast.m64 --out runs/tutorial_speedup
python3 tools/venturi_cli.py verify my_route_fast.m64 --expect-stars <N>
```
With a loaded route, the loop spends most of its effort on shortening the route, mostly inside a corridor around it. Use `--corridor off` to allow detours that change the route.

### 2.4 Follow a human TAS from the other version (cross-ROM guide)

```bash
./target/release/atlas_search --atlas engine/atlases/star120_jp.json 15 --rom ../baserom.jp.z64 --threads 2 \
    --load-m64 jp_baseline.m64 \
    --guide-m64 /workspaces/sm64-combined/sm64-binds/tas/tasvideos-7310M-120star.m64 \
    --guide-rom ../baserom.us.z64 --guide-from 120000 --guide-to 123000 --out runs/tutorial_guided
```
The US movie is used as a moving target to track. It's never copied into your result, because US inputs don't work on JP directly.

### 2.5 Exporting `.m64` replays

A run directory (`runs/<name>/` from `--out`) holds every cell the search found (`cells.jsonl`) and the input tree that reaches them (`tree.bin`). You can turn any cell into a normal power-on `.m64`.

**1. Auto-export while searching.** Add `--export-m64` and the best replay is written when the search exits:
```bash
./target/release/atlas_search --atlas engine/atlases/coin100_ttc_jp.json 5 --rom ../baserom.jp.z64 --threads 2 \
    --seed runs/TTC_rng_free_rocket_JP.m64 --out runs/tutorial_ttc --export-m64 runs/tutorial_ttc/best_auto.m64
```

**2. Export a chosen cell from a finished (or still running) run.**
```bash
python3 tools/venturi_cli.py export runs/battletest_v017_bob_s6_death_v2 --list 5        # what did it reach?
python3 tools/venturi_cli.py export runs/battletest_v017_bob_s6_death_v2 --out /tmp/best.m64
python3 tools/venturi_cli.py export runs/battletest_v017_bob_s6_death_v2 --stars 1 --out /tmp/first_star.m64
python3 tools/venturi_cli.py export runs/battletest_v017_bob_s6_death_v2 --level 9 --stars 20   # restrict to a level
python3 tools/venturi_cli.py export runs/battletest_v017_bob_s6_death_v2 --cell 1634            # exact cells.jsonl line
```
Expected for the best cell:
```
CELL   cell=1634 node=1732 frames=23296 L9A1 stars=20 keys=0 busy=False
WROTE  /tmp/best.m64 (23296 inputs, US 0x400 header)
VERIFY PASS: Frame-0 replay ends L9A1 stars=20 action=0x00001904 ...
       first_hit(stars>=20) @ frame 23296
```
`export` follows the cell's lineage through `tree.bin` and writes the run's ROM header (from `game_version`). It then replays the file from frame 0 to prove it. "Best" means most keys, then most stars, then not in a menu, then fewest frames. The same selection is available from the engine itself, and the two produce byte-identical inputs:
```bash
./target/release/atlas_audit run --dir runs/battletest_v017_bob_s6_death_v2 --export-m64 /tmp/aa_best.m64 --verify
./target/release/atlas_audit run --dir <run> --cell <cells.jsonl line> --export-m64 /tmp/cell.m64     # a specific cell
```
The live dashboard can also serve a cell: `http://localhost:5173/venturi-api/api/venturi/replay.m64?run=<run>&node=<node>`. The `:8095` instance running on 2026-12-04 returns **raw inputs without a header**. `verify` detects that and tells you to run `python3 tools/venturi_cli.py fix-header dl.m64 --rom jp|us --raw`. After that, the file is byte-identical to `export` (checked on node 1732 above).

**3. Export from a P2P peer.** `venturi-p2p` accepts every `atlas_search` flag, so `--out` and `--export-m64` work the same way there. Each peer writes its own run directory, and `venturi_cli.py export` works on it (see Lesson 6).

**4. Header, verify, watch.**
```bash
python3 tools/venturi_cli.py fix-header /tmp/best.m64 --rom us     # only needed if the header is wrong (export already sets it)
python3 tools/venturi_cli.py verify /tmp/best.m64 --expect-stars 20
python3 tools/venturi_cli.py viewer-url /tmp/best.m64              # browser playback
```
**Real Mupen64Plus:** load the matching ROM (JP `baserom.jp.z64`, US `baserom.us.z64`) and play the `.m64` with the movie / input-playback plugin, with one controller and starting from power-on (the header says start type 2). Desktop emulators are not bit-identical to the WASM core in every case (expansion pak, RSP/lag timing), so treat the WASM `verify` as the source of truth.

**Deeper:** `venturi-framework-intuition`, `venturi-atlas-design` §5, `venturi-replay-analysis`.

---

## Lesson 3: design an atlas and test it for loops

### 3.1 Read one

Open `engine/atlases/coin100_wf.json`. You'll see:
- `config`: global directive weights and allowed tech.
- `atlas`: a tree. `Root` → `Busy`/`DialogOption`/`SaveMenuOption`/`ActSelectOption` (menus) → one `Stage` per map region, each with `level`, `min_stars`/`max_stars`, a spatial `grid_log2` and `directive_rules` such as "while coins < 100, don't grab stars".

### 3.2 Make one

1. Copy the closest atlas: `cp engine/atlases/coin100_ttc_jp.json engine/atlases/my_first.json`.
2. Edit `name`, the Stage `level`/`area`, the star window and the weights.
3. Lint: `./target/release/atlas_audit validate --atlas engine/atlases/my_first.json`.

### 3.3 Test it against a replay that already does the job

```bash
python3 tools/venturi_cli.py audit-atlas engine/atlases/star120_jp.json runs/jp120_m1_star33.m64 \
    --max-root-frames 0 --max-loop-pct 1.0
```
```
ROOT FALLTHROUGH:   0f (Star120JPAtlas)
CONTROLLABLE LOOPS: 203 (0.88%) ...
PARSED {'root_fallthrough_frames': 0, 'controllable_loop_pct': 0.88, 'compression_x': 4.81, ...}
RESULT PASS
```
How to read it:
- **Root fallthrough** = frames where no Stage matched. Those states all land in one big bucket, and the search goes blind there. It must be **0**.
- **Controllable loops** = the reference left a bucket and later came back to the *same* bucket. In a search, the later (better) state would fight the earlier one for the same slot. Keep it **below about 1%**. Fix it by keying the missing progress (coins, red-coin mask, an object count) or a finer grid where the loop happens. `-- --dump START..END` prints the frames of a loop so you can see what changed.
- **Compression** about 3–6x is healthy. Below 2x means too fine (memory explodes); above 10x means too coarse.

**Deeper:** `venturi-atlas-design`, `venturi-facets-bucketing`.

---

## Lesson 4: add your own facet and directive

This lesson changes Rust code. On the shared swarm machine only the engine owner runs `cargo`. On your own checkout you can.

1. **Facet** (bucketing): copy a small existing facet in `scattershot/src/objectives/` (for example a `Lens`), give it a new `kind` name, emit 1–3 small integer key fields, and register it where the others are registered. Rule of thumb: every key field must be **bounded** (quantize and cap it) so cells can't explode.
2. **Directive** (goal + ETA) in `objectives/src/`: implement the goal check (`Eta::Done` when reached, `Eta::Lost` when impossible, otherwise an estimate of frames left) and an input generator. Keep ETA monotone: getting closer must never increase the ETA.
3. **Unit test** next to similar tests, then:
   ```bash
   cargo test -j 4 -p objective-scattershot -p obrrt-objectives -p venturi --lib
   cargo build --release -j 4 -p venturi --bin atlas_search --bin atlas_audit
   ```
4. **Smoke test**: a 1–2 minute search limited to your directive (`--only-kinds MyKind::Name`) from a seed just before it applies. Then check with `atlas_audit run --dir ...` that cells actually progressed.

**Deeper:** `venturi-facets-bucketing`, `venturi-directives-eta` (includes the "Star::Collect hijack" bandit trap and SM64 action pitfalls).

---

## Lesson 5: stitching, invariance, RNG dialing, star order and the GPU

### 5.1 Why stitching is hard

A course trip recorded in isolation starts from some game state. The real run arrives with a different **RNG seed** (`gRandomSeed16`), **global timer** and camera flags. Enemies that use randomness (Goombas, Fly Guys, TTC's random platforms) then move differently, and the trip breaks.

### 5.2 Measure robustness first (#211)

```bash
python3 tools/venturi_cli.py invariance runs/jp120_m1_star33.m64 --at 39500 --trials 10 --mode both --expect-stars 33
```
`10/10 BOTH` means this segment doesn't care about RNG or timer, so you can splice it anywhere. Anything less means you must arrive with the exact RNG/timer it was recorded with.

### 5.3 Dial the RNG without cheating

You may **never** write the RNG into memory in a deliverable. Instead you change *which harmless things happen before the splice*, in order of cost:
1. Reorder stars that are on the same floor (free).
2. Burn RNG in the hub at known rates (for example `L6A1` about 72.5 RNG steps per frame, `L6A3` about 8.7, `L6A2` 4.0, and the act-select screen 0). Watch the **mod-4 parity wall**: some hub dials only move the RNG in steps of 4.
3. Wait in `ACT_IDLE` to move only the global timer (idle Mario consumes no RNG).

### 5.4 Choose the star order globally

`tools/gpu_matrix/build_visit_portfolio.py` keeps several variants per visit (fast-but-RNG-picky vs slower-but-robust). `MultiSolutionPortfolioDP` picks the combination with the lowest total time whose RNG and timer handoffs actually match.

### 5.5 GPU sidecar (optional)

The RTX 4080 sidecar on `:18099` screens all 65,536 RNG seeds, or a few hundred thousand short kinematic trajectories, in under 1 ms. Use it to answer "which entry seed makes this trip work?". Don't use it per-step inside the search loop: the network round-trip makes that slower than the CPU.

**Deeper:** `venturi-stitching-reordering`, `venturi-gpu-tooling`, `sm64-engine-physics-jp-us`.

---

## Lesson 6: distributed search with Iroh P2P

Several machines (or several processes on one machine) can share discoveries. Each peer runs its own search with its own atlas and goal, publishes replays that helped it, and replays other peers' finds through its *own* archive. Nothing is trusted: a peer's replay is worth exactly what it improves for you.

```bash
# peer 1 (prints "p2p: endpoint <id> ticket <ticket>")
./target/release/venturi-p2p --local --atlas engine/atlases/star16.json 10 --threads 2
# peer 2, same machine or LAN, joins with the ticket
./target/release/venturi-p2p --local --join <ticket> --atlas engine/atlases/bob_rush.json 10 --threads 2
```
- `--local` skips internet relays (same machine/LAN). Drop it to connect across NATs through iroh relays.
- Every other flag is the same as `atlas_search`.
- To publish your ticket for others, add `--ticket-out ticket.txt` (writes it on startup); `--join "$(cat ticket.txt)"` on another peer uses it. `--secret-key seed.key` keeps the same ticket across restarts.
- Running it on other devices (script, Windows, Docker): "Run on Any Device" in `p2p/README.md`.
- Details of gossip, feeds, relaying and scoring: `p2p/README.md`.

---

## Lesson 7: port Venturi to a new game or simulator

You need four things from the new game, in this order:
1. **Deterministic `step(input)`**: the same inputs from the same start always give bit-identical state.
2. **Fast save/load of mutable memory**: Venturi restores states constantly, so aim for well under a millisecond.
3. **A small state reader**: position, velocity, action/mode, progress counters, the RNG, and live objects.
4. **A replay file format** that plays from power-on.

Then build up in the same order this repo did:
1. A Frame-0 verifier (the equivalent of `venturi_cli.py verify`).
2. A coarse atlas: one Stage per level or area, plus menu facets.
3. Spatial and progress facets.
4. 3–5 core directives with honest ETAs.
5. `atlas_audit tas` on a human replay: 0f root fallthrough and under 1% loops **before** any long search.
6. Search, then speedup and guide grafting.
7. RNG/timer invariance and portfolio stitching.
8. GPU batching, and only for embarrassingly parallel screening.

Anti-patterns: searching before auditing the atlas, trusting un-replayed results, RAM-edited "proofs", unbounded facet keys, and per-step GPU calls.

**Deeper:** `.agents/skills/venturi-porting-new-game/SKILL.md`, `docs/FRAMEWORK_OVERVIEW.md`.

---

## Cheat sheet

| I want to... | Command |
|---|---|
| check a movie | `python3 tools/venturi_cli.py verify X.m64 --expect-stars N` |
| fix a header | `python3 tools/venturi_cli.py fix-header X.m64 --rom jp` |
| see where two movies split | `python3 tools/venturi_cli.py diff A.m64 B.m64` |
| look at a frame | `python3 tools/venturi_cli.py inspect X.m64 --frames F --objects --radius 1500` |
| watch | `python3 tools/venturi_cli.py viewer-url X.m64 --start F` |
| test robustness | `python3 tools/venturi_cli.py invariance X.m64 --at F --mode both --expect-stars N` |
| lint an atlas | `./target/release/atlas_search --validate-atlas A.json` |
| audit an atlas | `python3 tools/venturi_cli.py audit-atlas A.json ref.m64 --max-root-frames 0 --max-loop-pct 1.0` |
| search | `./target/release/atlas_search --atlas A.json 10 --rom ../baserom.jp.z64 --threads 2 --seed X.m64 --out runs/name` |
| export best | `./target/release/atlas_audit run --dir runs/name --export-m64 best.m64 --verify` |
