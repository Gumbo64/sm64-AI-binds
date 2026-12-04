---
name: oss2-framework-intuition
description: Master entry-point guide to the Objective-RRT v2 (OSS2) TAS search, optimization, and stitching framework. Activate first whenever onboarding to the repository, deciding which OSS2 tool or sibling skill to use, running explore/speedup/audit workflows, or checking hard verification and anti-failure rules before editing atlases, code, or `.m64` replays.
---

# OSS2 Framework Intuition — Start Here

Objective-RRT v2 (**OSS2**) is a deterministic, state-archive speedrun search and replay-synthesis framework built around four cooperating ideas:

1. **Atlas & Stages (Macro Map)**: Partition the game into explicit stages (zones, star ranges, coin ranges, caps, sub-goals) so search never confuses early-game states with late-game states.
2. **Facets & Bucketing (State Compression)**: Quantize each simulator state into a discrete archive cell `(stage, spatial/progress/phase/RNG key)`. Keep only the **fastest** (or Pareto-optimal) savestate per cell.
3. **Directives & ETA (Macro-Actions)**: Instead of random per-frame button mashing, expand cells with structured multi-frame controllers (**Directives**) parameterized by a small GA/bandit genome and scored by an **ETA** (`Eta::Done`, `Eta::Lost`, or dense shaping).
4. **Unified Adaptive Search, Grafting & Exact-Reconvergence Stitching**: `atlas_search` runs **one unified adaptive loop** (no `--mode explore`/`--mode speedup` split): unsolved runs auto-explore (`~88%` frontier/directives + `~12%` light subtree propagation, `dominated()` OFF), `--guide-m64` blends explore + cross-ROM grafting, and loading a route (`--load-m64`/`--pipe`) or reaching the goal live mid-run auto-promotes into adaptive speedup (`~55%` ReachRoute GA + `~25%` off-route explore + `~20%` propagation/cascades, `dominated()` ON). For multi-visit runs, stitch independently optimized visits end-to-end using **coarse-to-fine RNG/GT dialing** and **multi-solution portfolio DP**.

> **Mental Model**: Think of OSS2 as **Go-Explore + structured macro-actions + exact deterministic replay compiler**. The archive prevents forgetting progress; Facets decide which states are "distinct enough" to keep; Directives supply domain physics competence; and Frame-0 replay verification guarantees every reported frame count is 100% real.

---

## Decision Tree: Which Skill & Command Should I Use?

| If your task is... | Activate this skill | Primary command / entry point |
|---|---|---|
| Designing, fixing, or linting an atlas JSON; diagnosing root fallthrough or loops | `oss2-atlas-design` | `./target/release/atlas_search --validate-atlas <atlas.json>` and `./target/release/atlas_audit tas <atlas.json> <ref.m64>` |
| Adding or debugging archive buckets, cell starvation, phase/RNG/coin Pareto keys | `oss2-facets-bucketing` | Edit facets in `oss2/src/` & verify with `atlas_audit` + `cargo test` |
| Writing, tuning, or unit-testing a Directive, ETA, bandit cooling, or GA axis | `oss2-directives-eta` | `cargo test -p obrrt-objectives` + short `atlas_search` smoke probe |
| Verifying `.m64` Frame-0, fixing `0x400` headers, testing `#211` invariance, diffing JP vs US replays | `oss2-replay-analysis` | `python3 tools/oss2_cli.py verify|invariance|diff|inspect|fix-header ...` |
| Looking up SM64 physics, PUs, wall-kicks, object-slot cloning, TTC clock, or `VERSION_JP` vs `VERSION_US` diffs | `sm64-engine-physics-jp-us` | Reference tables + `sm64-binds-jp/sm64-port/src/` |
| Batch-scanning RNG seeds or running high-throughput GPU/matrix sweeps on `:18099` | `oss2-gpu-tooling` | `tools/gpu_matrix/` + `./target/release/atlas_gpu_bench` |
| Stitching visits, reordering stars, dialing `gRandomSeed16`/`gGlobalTimer`, compiling 120★ `.m64`s | `oss2-stitching-reordering` | `tools/gpu_matrix/dp_stitcher.py`, `visit_portfolio.json`, `LockstepSession` |
| Porting or re-implementing OSS2 for a **brand-new game or simulator** | `oss2-porting-new-game` | Minimal simulator contract + Day-0 bootstrap playbook |

For the full architectural narrative and repository map, read [FRAMEWORK_OVERVIEW.md](file:///workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/docs/FRAMEWORK_OVERVIEW.md).

---

## Golden Rules (Read Before Doing Anything)

These rules prevent the most expensive mistakes made by both automated agents and humans:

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
   - If a visit has a known reference route (e.g., US `7310M`), lockstep/grafting (`--guide-m64` / `LockstepSession`) reaches within `<= +30f` almost immediately, whereas blind exploration often stalls on off-route local optima. Reserve explore mode for genuinely new routes (e.g., JP-only `V096` lower route, `V065` bare star).
7. **Workspace & Process Hygiene**:
   - Work in `/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2`.
   - Use the preinstalled WASM Python interpreter `/workspaces/sm64-combined/sm64-binds/python/.venv/bin/python` (never trigger `uv` dependency downloads).
   - Cap background threads (`RAYON_NUM_THREADS=1..2`, `OSS_SAVE_BUDGET_MB=256`, `nice -n 10`), never leave orphan processes, never push to git remotes, and leave running services (`:8095`, `:5173`, `:18099`) untouched.

---

## Copy-Paste Quick-Start Recipes

All commands assume `cd /workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2`.

### 1. Validate an Atlas & Audit Against a Reference Replay
```bash
# Structural linter (fast dry-run)
./target/release/atlas_search --validate-atlas oss2/atlases/star120_jp.json

# Reference-replay loop & root-fallthrough gate (1 command!)
./target/release/atlas_audit tas \
  --atlas oss2/atlases/star120_jp.json \
  --m64 runs/pass2_compile/master_pass2_120star_jp.m64 \
  --rom ../baserom.jp.z64 --max-root-frames 0 --max-loop-pct 1.5 --json
```

### 2. Explore a Short Goal from a Prefix `.m64` (Auto-Promotes When Solved!)
```bash
OSS_TRIAL_FROM=<seed_frame> OSS_TRIAL_GOAL="stars:<N>@<level>.<area>" \
nice -n 10 ./target/release/atlas_search <atlas.json> 1.0 2 \
  --rom ../baserom.jp.z64 --threads 2 --save-budget-mb 256 \
  --seed <prefix.m64> \
  --out runs/<work_dir> \
  --export-m64 runs/<work_dir>/best.m64
```

### 3. Optimize an Existing Verified `.m64` Route (Auto-Solved Regime, No `--mode`)
```bash
OSS_SPEED_FROM=<start_frame> \
nice -n 10 ./target/release/atlas_search <atlas.json> 2.0 2 \
  --rom ../baserom.jp.z64 --threads 2 --save-budget-mb 256 --corridor 2400 \
  --load-m64 <input.m64> \
  --out runs/<speed_dir> \
  --export-m64 runs/<speed_dir>/fast.m64
```

### 4. Distributed Multi-Peer Search over Iroh P2P (`oss2-p2p`)
```bash
# Peer 1 (prints `p2p: endpoint <id> ticket <ticket>` and saves ticket)
./target/release/oss2-p2p --local --ticket-file /tmp/p1.ticket \
  --atlas oss2/atlases/star120_jp.json 10 --rom ../baserom.jp.z64 \
  --threads 2 --export-m64 runs/p1/best.m64 --out runs/p1

# Peer 2 (joins Peer 1 via Iroh ticket; replays & cells exchange automatically)
./target/release/oss2-p2p --local --join "$(cat /tmp/p1.ticket)" \
  --atlas oss2/atlases/star120_jp.json 10 1 --rom ../baserom.jp.z64 \
  --threads 2 --export-m64 runs/p2/best.m64 --out runs/p2
```

### 5. Frame-0 Verify & Test `#211` Invariance (`tools/oss2_cli.py`)
```bash
PY=/workspaces/sm64-combined/sm64-binds/python/.venv/bin/python

# Independent Frame-0 verification + JP header check
$PY tools/oss2_cli.py verify <candidate.m64> --rom jp --expect-stars <N>

# #211 RNG + GlobalTimer invariance test at visit entry frame
$PY tools/oss2_cli.py invariance <candidate.m64> --at <entry_frame> --trials 20 --mode both --rom jp

# Cross-ROM divergence diff (JP vs US reference)
$PY tools/oss2_cli.py diff <jp.m64> <us.m64> --rom-a jp --rom-b us --from-a <fa> --from-b <fb>
```

---

## Common Traps & Instant Diagnostics

| Symptom | Most Likely Root Cause | Fast Fix |
|---|---|---|
| `atlas_search` stalls with `ga met 0` | Missing stage filter (`min_stars`/`max_stars`), wrong `OSS_TRIAL_FROM`, or dead directive weight | Run `atlas_audit tas` + inspect `stats.json` (`groups`, `ga.kinds`). |
| Good state gets overwritten by slower/worse state | Facet bucket collides distinct physics states (e.g., diagonal vs pure `-Z` `slideVel`, or missing cap/phase key) | Split the bucket in the stage facet (`oss2-facets-bucketing`). |
| `atlas_search` ignores a later visit after `--load-m64` | Seed loaded earlier cells in the same stage (`Course_RR` from `V095` hijacking `V096`) | Set `OSS_SPEED_FROM` / `OSS_TRIAL_FROM` or narrow `min_stars`/`max_stars` on the temp atlas. |
| `.m64` works from savestate but desyncs from Frame 0 | Wrong `0x400` ROM header, hidden RAM write, or entry `(rng, gt, sf)` mismatch | Run `oss2_cli.py verify` + `oss2_cli.py fix-header --rom jp`. |
| `ModuleNotFoundError: No module named 'sm64_binds'` | Invoked system `/usr/bin/python3` instead of the WASM venv | Use `/workspaces/sm64-combined/sm64-binds/python/.venv/bin/python`. |
| Stitched visit fails on downstream star | `gRandomSeed16` or `gGlobalTimer % N` phase shifted; or `sSelectionFlags` (`sf=0` vs `4`) changed camera | Consult `oss2-stitching-reordering` (`dp_stitcher.py`, `phase_tails`, `sf` parity). |

---

## Pre-Delivery Validation Checklist

Before claiming any `.m64`, atlas, or engine change is complete:
- [ ] **Continuous Frame-0 pass** on target ROM (`baserom.jp.z64` / `baserom.us.z64`) with **zero RAM writes**.
- [ ] **Header valid** (`0x400` bytes, JP `crc1=0x4eaa3d0e cc=0x004a` or US matching CRC).
- [ ] **Exact `first_hit(end_zone)`** equals reported length and exact prefix matches parent `.m64` (if chained).
- [ ] **Exact save masks** (`gSaveBuffer` star/course/cap/key bits) verified — no missing or extra stars.
- [ ] **`#211` invariance measured** (RNG, GT, RNG+GT) and prior wider-coverage deliverables left intact.
- [ ] **Tests green**: `cargo test` (if Rust touched) or `oss2_cli.py` / verification script output recorded.

---

## Sibling Skills Index

All framework skills live in `/workspaces/sm64-combined/.agents/skills/`:
- [`oss2-atlas-design`](file:///workspaces/sm64-combined/.agents/skills/oss2-atlas-design/SKILL.md) — Atlas layout, stage filters, `atlas_audit` loop/root-fallthrough testing, explore/speedup/guide recipes.
- [`oss2-facets-bucketing`](file:///workspaces/sm64-combined/.agents/skills/oss2-facets-bucketing/SKILL.md) — State-archive bucketing theory, spatial/phase/RNG/Pareto facets, anti-bloat & eviction prevention.
- [`oss2-directives-eta`](file:///workspaces/sm64-combined/.agents/skills/oss2-directives-eta/SKILL.md) — Directives, ETA design, bandit cooling, GA axes, analytical solvers, unit & WASM smoke testing.
- [`oss2-replay-analysis`](file:///workspaces/sm64-combined/.agents/skills/oss2-replay-analysis/SKILL.md) — `oss2_cli.py`, `jp_core.py`, Frame-0 verification, cross-ROM diffs, object-slot tracing, `#211` invariance, viewers.
- [`sm64-engine-physics-jp-us`](file:///workspaces/sm64-combined/.agents/skills/sm64-engine-physics-jp-us/SKILL.md) — SM64 physics, PUs, wall-kicks, star cloning, TTC clock, complete `VERSION_JP` vs `VERSION_US` reference.
- [`oss2-gpu-tooling`](file:///workspaces/sm64-combined/.agents/skills/oss2-gpu-tooling/SKILL.md) — GPU sidecar (`:18099`), `atlas_gpu_bench`, RTX 4080 batching, `tools/gpu_matrix/`, CPU vs GPU tradeoffs.
- [`oss2-stitching-reordering`](file:///workspaces/sm64-combined/.agents/skills/oss2-stitching-reordering/SKILL.md) — Exact Reconvergence Law, `LockstepSession`, `--guide-m64`, coarse-to-fine RNG/GT dialing, `MultiSolutionPortfolioDP`.
- [`oss2-porting-new-game`](file:///workspaces/sm64-combined/.agents/skills/oss2-porting-new-game/SKILL.md) — Step-by-step blueprint for implementing or porting OSS2 to a brand-new game or simulator.
