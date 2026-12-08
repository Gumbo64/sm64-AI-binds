---
name: venturi-framework-intuition
description: Master entry-point guide to the Objective-RRT v2 (Venturi) TAS search, optimization, and stitching framework. Activate first whenever onboarding to the repository, deciding which Venturi tool or sibling skill to use, running search, route-optimization and audit workflows, or checking hard verification and anti-failure rules before editing atlases, code, or `.m64` replays.
---

# Venturi Framework Intuition — Start Here

Objective-RRT v2 (**Venturi**) is a deterministic, state-archive speedrun search and replay-synthesis framework built around four cooperating ideas:

1. **Atlas & Stages (Macro Map)**: Partition the game into explicit stages (zones, star ranges, coin ranges, caps, sub-goals) so search never confuses early-game states with late-game states.
2. **Facets & Bucketing (State Compression)**: Quantize each simulator state into a discrete archive cell `(stage, spatial/progress/phase/RNG key)`. Keep only the **fastest** (or Pareto-optimal) savestate per cell.
3. **Directives & ETA (Macro-Actions)**: Instead of random per-frame button mashing, expand cells with structured multi-frame controllers (**Directives**) parameterized by a small GA/bandit genome and scored by an **ETA** (`Eta::Done`, `Eta::Lost`, or dense shaping).
4. **Unified Adaptive Search, Grafting & Exact-Reconvergence Stitching**: `atlas_search` runs **one unified adaptive loop** (no `--mode explore`/`--mode speedup` split): unsolved runs auto-explore (`~88%` frontier/directives + `~12%` light subtree propagation, `dominated()` OFF), `--guide-m64` blends explore + cross-ROM grafting, and loading a route (`--load-m64`/`--pipe`) or reaching the goal live mid-run auto-promotes into adaptive speedup (`~55%` ReachRoute GA + `~25%` off-route explore + `~20%` propagation/cascades, `dominated()` ON). For multi-visit runs, stitch independently optimized visits end-to-end using **coarse-to-fine RNG/GT dialing** and **multi-solution portfolio DP**.

> **Mental Model**: Think of Venturi as **Go-Explore + structured macro-actions + exact deterministic replay compiler**. The archive prevents forgetting progress; Facets decide which states are "distinct enough" to keep; Directives supply domain physics competence; and Frame-0 replay verification guarantees every reported frame count is 100% real.

---

## Decision Tree: Which Skill & Command Should I Use?

| If your task is... | Activate this skill | Primary command / entry point |
|---|---|---|
| Starting ANY session, or before ANY search | (this skill + `AGENTS.md`) | `python3 tools/venturi_cli.py doctor --fix`, then `python3 tools/venturi_cli.py run ...` |
| Designing, fixing, or linting an atlas JSON; diagnosing root fallthrough or loops | `venturi-atlas-design` | `./target/release/atlas_search --validate-atlas <atlas.json>` and `./target/release/atlas_audit tas <atlas.json> <ref.m64>` |
| Adding or debugging archive buckets, cell starvation, phase/RNG/coin Pareto keys | `venturi-facets-bucketing` | Edit facets in `engine/src/` & verify with `atlas_audit` + `cargo test` |
| Writing, tuning, or unit-testing a Directive, ETA, bandit cooling, or GA axis | `venturi-directives-eta` | `cargo test -p obrrt-objectives` + short `atlas_search` smoke probe |
| Verifying `.m64` Frame-0, fixing `0x400` headers, testing `#211` invariance, diffing JP vs US replays | `venturi-replay-analysis` | `python3 tools/venturi_cli.py verify|invariance|diff|inspect|fix-header ...` |
| Looking up SM64 physics, PUs, wall-kicks, object-slot cloning, TTC clock, or `VERSION_JP` vs `VERSION_US` diffs | `sm64-engine-physics-jp-us` | Reference tables + `sm64-binds-jp/sm64-port/src/` |
| Batch-scanning RNG seeds or running high-throughput GPU/matrix sweeps on `:18099` | `venturi-gpu-tooling` | `tools/gpu_matrix/` + `./target/release/atlas_gpu_bench` |
| Stitching visits, reordering stars, dialing `gRandomSeed16`/`gGlobalTimer`, compiling 120★ `.m64`s | `venturi-stitching-reordering` | `tools/gpu_matrix/dp_stitcher.py`, `visit_portfolio.json`, `LockstepSession` |
| Porting or re-implementing Venturi for a **brand-new game or simulator** | `venturi-porting-new-game` | Minimal simulator contract + Day-0 bootstrap playbook |

For the full architectural narrative and repository map, read [FRAMEWORK_OVERVIEW.md](file:///workspaces/sm64-combined/sm64-AI-binds/venturi/docs/FRAMEWORK_OVERVIEW.md).

---

## Golden Rules (Read Before Doing Anything)

These rules prevent the most expensive mistakes made by both automated agents and humans:

0. **Preflight, Then Launch Only Through the Wrapper** (see `/workspaces/sm64-combined/AGENTS.md`):
   - Start every session with `python3 tools/venturi_cli.py doctor --fix` (rebuilds stale binaries; a stale `atlas_search` once cost an agent 7 hours chasing bugs that were already fixed on disk).
   - Orient with `python3 tools/venturi_cli.py status [--visit V019]` (incumbent `.m64`s, live search PIDs, a visit's US 7310M frame range = `--guide-from/--guide-to`).
   - Launch searches with `python3 tools/venturi_cli.py run <atlas> <minutes> --out runs/<new_dir> [--trial-from F --trial-goal stars:N@L.A | --speed-from F] [--rng-targets 0x89a8] ... -- <atlas_search flags>`, never `./target/release/atlas_search` directly (recipes below that show the raw binary are for read-only linting/reference; a stale raw binary exits with code 3). The wrapper rebuilds stale binaries, lints the atlas, adds `--guide-rom` for cross-ROM guides, refuses `>15` min without `--allow-long`, writes `search.pid` + a reproducible `cmd.txt` (env + command), and Frame-0 verifies the export. Add `--dry-run` to see the exact env + command first. `--guide-from/--guide-to` are guide-movie (US) frames.
   - First run 5-15 min. If the log still says `best=-` (or 0f saved), STOP and diagnose (`inspect --objects`, `audit-atlas`, the log's `ga tried/met` and directive stats). Never relaunch the same failing command for hours.
   - Never write a new search program (beam search, GA, hill climber, new Rust crate). Fix the atlas, facets, directives or RNG targets instead.

1. **Frame-0 Truth Only — Never Fake RAM Edits**:
   - A `.m64` is only valid if it replays **continuously from frame 0 (power-on)** on the target ROM (`baserom.jp.z64` or `baserom.us.z64`) with **zero RAM writes**, exact `0x400` header (`crc1=0x4eaa3d0e, country=0x004a` for JP), and exact expected star/course save bits.
   - Temporary RAM edits are ONLY legal inside diagnostic/invariance probes — never inside a deliverable compiler or `.m64` generator.
2. **Measure `first_hit(end_zone)`, Never Raw `.m64` Length**:
   - Raw file length can include trailing frames after entering the castle/hub or miss early exits. Always measure the exact first frame `(stars, level, area)` reaches the target end-zone.
3. **Ship-First, Polish-Second**:
   - Prove a clean, verified end-to-end prototype first (even if +50–100f unpolished), then pass it via `--load-m64` to tighten in the unified adaptive loop or run local sweeps. Do not spend hours hand-tuning frame 1 before confirming frame N finishes.
4. **Always Validate Atlases Before Burning Compute**:
   - Run `--validate-atlas` and `atlas_audit tas <atlas.json> <ref.m64>` on a known reference replay before launching a search. Target **`0f` root fallthrough** and low controllable loop %. If a reference TAS falls through to root or loops inside your atlas, `atlas_search` will waste hours exploring noise.
5. **Respect `#211` Pareto Preservation & Invariance**:
   - Never overwrite a wider-coverage or RNG/GT-invariant `.m64` with a fragile pinpoint variant that only saves a few frames. Keep both in `visit_portfolio.json` and always test `#211` invariance (`10–20` RNG, GT, and RNG+GT perturbations at visit entry).
6. **Know When to Use Exact Reconvergence vs Search**:
   - If a visit has a known reference route (e.g., US `7310M`), lockstep/grafting (`--guide-m64` / `LockstepSession`) reaches within `<= +30f` almost immediately, whereas blind exploration often stalls on off-route local optima. Reserve blind search (no `--guide-m64`) for genuinely new routes (e.g., JP-only `V096` lower route, `V065` bare star).
7. **Workspace & Process Hygiene**:
   - Work in `/workspaces/sm64-combined/sm64-AI-binds/venturi`.
   - `python3 tools/venturi_cli.py ...` is safe with system `python3`: it auto-re-execs into the project venv. Raw Python scripts (`tools/gpu_matrix/*.py`, `jp_core.py` users, etc.) need the preinstalled WASM venv `/workspaces/sm64-combined/sm64-binds/python/.venv/bin/python`. Never trigger `uv` dependency downloads.
   - Cap background threads (`--threads 1..2`, `--save-budget-mb 256`, `nice -n 10`), never leave orphan processes, never push to git remotes, and leave running services (`:8095`, `:5173`, `:18099`) untouched.

---

## Copy-Paste Quick-Start Recipes

All commands assume `cd /workspaces/sm64-combined/sm64-AI-binds/venturi`.

### 1. Validate an Atlas & Audit Against a Reference Replay
```bash
# Structural linter (fast dry-run)
./target/release/atlas_search --validate-atlas engine/atlases/star120_jp.json

# Reference-replay loop & root-fallthrough gate (1 command!)
./target/release/atlas_audit tas \
  --atlas engine/atlases/star120_jp.json \
  --m64 runs/pass2_compile/master_pass2_120star_jp.m64 \
  --rom ../baserom.jp.z64 --max-root-frames 0 --max-loop-pct 1.5 --json
```

### 2. Explore a Short Goal from a Prefix `.m64` (Auto-Promotes When Solved!)
```bash
nice -n 10 python3 tools/venturi_cli.py run <atlas.json> 10 \
  --rom jp --threads 2 --save-budget-mb 256 \
  --seed <prefix.m64> --trial-from <seed_frame> --trial-goal "stars:<N>@<level>.<area>" \
  --out runs/<work_dir> --expect-stars <N>
# Concrete (BoB V019 100c+Koopa, guided by US 7310M; frames from `venturi_cli.py status --visit V019`):
#   python3 tools/venturi_cli.py run engine/atlases/coin100_bob_koopa_jp.json 10 \
#     --seed runs/jp120_pass2/anchor_21star_v018_fast.m64 --trial-from 23478 --trial-goal stars:23@6.1 \
#     --out runs/v019_try --expect-stars 23 -- \
#     --guide-m64 /workspaces/sm64-combined/sm64-binds-jp/tas/tasvideos-7310M-120star.m64 --guide-from 23657 --guide-to 26173
```

### 3. Optimize an Existing Verified `.m64` Route (Auto-Solved Regime, No `--mode`)
```bash
nice -n 10 python3 tools/venturi_cli.py run <atlas.json> 10 \
  --rom jp --threads 2 --save-budget-mb 256 \
  --load-m64 <input.m64> --speed-from <start_frame> --out runs/<speed_dir> -- --corridor 2400
```

### 4. Distributed Multi-Peer Search over Iroh P2P (`venturi-p2p`)
```bash
# Peer 1 (prints `p2p: endpoint <id> ticket <ticket>` and saves ticket)
./target/release/venturi-p2p --local --ticket-out /tmp/p1.ticket \
  --atlas engine/atlases/star120_jp.json 10 --rom ../baserom.jp.z64 \
  --threads 2 --export-m64 runs/p1/best.m64 --out runs/p1

# Peer 2 (joins Peer 1 via Iroh ticket; replays & cells exchange automatically)
./target/release/venturi-p2p --local --join "$(cat /tmp/p1.ticket)" \
  --atlas engine/atlases/star120_jp.json 10 1 --rom ../baserom.jp.z64 \
  --threads 2 --export-m64 runs/p2/best.m64 --out runs/p2
```

### 5. Frame-0 Verify & Test `#211` Invariance (`tools/venturi_cli.py`)
```bash
PY=/workspaces/sm64-combined/sm64-binds/python/.venv/bin/python

# Independent Frame-0 verification + JP header check
$PY tools/venturi_cli.py verify <candidate.m64> --rom jp --expect-stars <N>

# #211 RNG + GlobalTimer invariance test at visit entry frame
$PY tools/venturi_cli.py invariance <candidate.m64> --at <entry_frame> --trials 20 --mode both --rom jp

# Cross-ROM divergence diff (JP vs US reference)
$PY tools/venturi_cli.py diff <jp.m64> <us.m64> --rom-a jp --rom-b us --from-a <fa> --from-b <fb>
```

---

## Common Traps & Instant Diagnostics

| Symptom | Most Likely Root Cause | Fast Fix |
|---|---|---|
| `atlas_search` stalls with `ga met 0` | Missing stage filter (`min_stars`/`max_stars`), wrong `--trial-from`, or dead directive weight | Run `atlas_audit tas` + inspect `stats.json` (`groups`, `ga.kinds`). |
| Good state gets overwritten by slower/worse state | Facet bucket collides distinct physics states (e.g., diagonal vs pure `-Z` `slideVel`, or missing cap/phase key) | Split the bucket in the stage facet (`venturi-facets-bucketing`). |
| `atlas_search` ignores a later visit after `--load-m64` | Seed loaded earlier cells in the same stage (`Course_RR` from `V095` hijacking `V096`) | Pass `--speed-from` / `--trial-from` or narrow `min_stars`/`max_stars` on the temp atlas. |
| `.m64` works from savestate but desyncs from Frame 0 | Wrong `0x400` ROM header, hidden RAM write, or entry `(rng, gt, sf)` mismatch | Run `venturi_cli.py verify` + `venturi_cli.py fix-header --rom jp`. |
| `ModuleNotFoundError: No module named 'sm64_binds'` | A raw script (not `venturi_cli.py`, which auto-re-execs) was run with system `/usr/bin/python3` | Use `/workspaces/sm64-combined/sm64-binds/python/.venv/bin/python`. |
| `ERROR: atlas_search is STALE` (exit 3) | Rust source newer than the release binary | `python3 tools/venturi_cli.py doctor --fix` (never `VENTURI_ALLOW_STALE=1`). |
| 100c visit never hits its entry seed (BoB `0x89a8`, HMC `0x6c64`) | Entry RNG is decided in the hub before the painting; in-level `RngLens` hash rng into 8–24 buckets with empty `target_seeds` | Put `target_seeds` on a pre-painting (level 6) `RngLens`; `--rng-targets` only feeds `Tech::RngGrind`. See `venturi-stitching-reordering` for dialing. |
| Stitched visit fails on downstream star | `gRandomSeed16` or `gGlobalTimer % N` phase shifted; or `sSelectionFlags` (`sf=0` vs `4`) changed camera | Consult `venturi-stitching-reordering` (`dp_stitcher.py`, `phase_tails`, `sf` parity). |

---

## Pre-Delivery Validation Checklist

Before claiming any `.m64`, atlas, or engine change is complete:
- [ ] **Continuous Frame-0 pass** on target ROM (`baserom.jp.z64` / `baserom.us.z64`) with **zero RAM writes**.
- [ ] **Header valid** (`0x400` bytes, JP `crc1=0x4eaa3d0e cc=0x004a` or US matching CRC).
- [ ] **Exact `first_hit(end_zone)`** equals reported length and exact prefix matches parent `.m64` (if chained).
- [ ] **Exact save masks** (`gSaveBuffer` star/course/cap/key bits) verified — no missing or extra stars.
- [ ] **`#211` invariance measured** (RNG, GT, RNG+GT) and prior wider-coverage deliverables left intact.
- [ ] **Tests green**: `cargo test` (if Rust touched) or `venturi_cli.py` / verification script output recorded.

---

## Sibling Skills Index

All framework skills live in `/workspaces/sm64-combined/.agents/skills/`:
- [`venturi-atlas-design`](file:///workspaces/sm64-combined/.agents/skills/venturi-atlas-design/SKILL.md) — Atlas layout, stage filters, `atlas_audit` loop/root-fallthrough testing, search, route-optimization and guide recipes.
- [`venturi-facets-bucketing`](file:///workspaces/sm64-combined/.agents/skills/venturi-facets-bucketing/SKILL.md) — State-archive bucketing theory, spatial/phase/RNG/Pareto facets, anti-bloat & eviction prevention.
- [`venturi-directives-eta`](file:///workspaces/sm64-combined/.agents/skills/venturi-directives-eta/SKILL.md) — Directives, ETA design, bandit cooling, GA axes, analytical solvers, unit & WASM smoke testing.
- [`venturi-replay-analysis`](file:///workspaces/sm64-combined/.agents/skills/venturi-replay-analysis/SKILL.md) — `venturi_cli.py`, `jp_core.py`, Frame-0 verification, cross-ROM diffs, object-slot tracing, `#211` invariance, viewers.
- [`sm64-engine-physics-jp-us`](file:///workspaces/sm64-combined/.agents/skills/sm64-engine-physics-jp-us/SKILL.md) — SM64 physics, PUs, wall-kicks, star cloning, TTC clock, complete `VERSION_JP` vs `VERSION_US` reference.
- [`venturi-gpu-tooling`](file:///workspaces/sm64-combined/.agents/skills/venturi-gpu-tooling/SKILL.md) — GPU sidecar (`:18099`), `atlas_gpu_bench`, RTX 4080 batching, `tools/gpu_matrix/`, CPU vs GPU tradeoffs.
- [`venturi-stitching-reordering`](file:///workspaces/sm64-combined/.agents/skills/venturi-stitching-reordering/SKILL.md) — Exact Reconvergence Law, `LockstepSession`, `--guide-m64`, coarse-to-fine RNG/GT dialing, `MultiSolutionPortfolioDP`.
- [`venturi-porting-new-game`](file:///workspaces/sm64-combined/.agents/skills/venturi-porting-new-game/SKILL.md) — Step-by-step blueprint for implementing or porting Venturi to a brand-new game or simulator.
