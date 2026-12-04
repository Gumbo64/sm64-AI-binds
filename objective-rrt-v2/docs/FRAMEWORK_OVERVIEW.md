# Objective-RRT v2 (OSS2) Framework Overview

> [!TIP]
> **New here and a human?** Start with the hands-on course in [HUMAN_TUTORIAL.md](HUMAN_TUTORIAL.md). It has 7 lessons (verify/diff/watch, search and export, atlas design, custom facets and directives, stitching and the GPU, P2P, porting), each with copy-paste commands and expected output.

**Objective-RRT v2 (`oss2`)** is a deterministic, archive-driven Tool-Assisted Speedrun (TAS) search, optimization, and full-run compilation framework developed in `/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/`.

On Super Mario 64 (JP 120-Star), this framework took a continuous, power-on, zero-RAM-edit `120/120★` Grand Star run from **Pass 1 (`284,582f` / 2h 38m 06s)** down to **Pass 2 (`135,062f` / 1h 15m 02s — `-149,520f` / `-52.5%`, within `+6,254f` of the human-crafted 2026 US `7310M` WR `128,808f`)**, alongside sub-WR explorations in 16-Star and JP-exclusive routing breakthroughs.

---

## 1. Core Intuition: Why OSS2 Works Where Naive RL / RRT / Brute Force Fail

Long-horizon TAS synthesis (`130,000+` frames at 30 Hz, 32-bit input space per frame, brittle physics tricks, and global RNG/timer coupling across 109 visits) breaks standard methods for three distinct reasons:

1. **Horizon & Sparse Reward Collapse (Why naive RL fails)**: Collecting 100 coins, clipping through a wall, riding a cycle-locked carpet, and hitting a 1-frame star clone requires hundreds of precise sub-steps before any star count changes.
2. **State Explosion vs. Destructive Collisions (Why naive RRT / Go-Explore fails)**: Storing every visited state blows up memory; conversely, collapsing states by coarse `(x, y, z)` alone lets a slow or bad-angle state overwrite a fast setup state.
3. **Global Coupling Across Visits (Why greedy per-star optimization fails)**: A locally `-10f` faster visit `i` can shift `gRandomSeed16` or `gGlobalTimer % 64` at visit `i+1` and cost `+1,000f` downstream (or break an RNG-sensitive boss/coin/cannon setup completely).

**OSS2 solves all three by factoring the problem into four clean layers:**

| Layer | Responsibility | Key Mechanism |
|---|---|---|
| **1. Atlas & Stages** | Macro task decomposition | Hierarchical JSON graph of `Stage` nodes filtered by `(zone, star_range, coin_range, caps)` so search progresses monotonically without phase confusion. |
| **2. Facets & Bucketing** | Smart state compression | Quantized spatial/progress keys + targeted local lenses (`PhaseLens`, `RngLens`, `ClockHand`, bounded `coin_pareto` fronts) that keep *only* meaningfully distinct states within a strict `save_budget_mb`. |
| **3. Directives & ETA** | Physics-competent macro-actions | Multi-frame parameterized controllers (e.g., `RrSwing::Cross`, `RedCoin::Next`, `Bowser::GrabTail`, `Tech::Door50Blj`) driven by a bandit + small-genome GA and pruned immediately via `Eta::Done` / `Eta::Lost`. |
| **4. Unified Adaptive Loop, Grafting & Portfolio DP Stitching** | Tightening & global continuity | One unified adaptive `atlas_search` loop (auto-explore -> auto-promote when solved, `--load-m64` route optimization, `--guide-m64` cross-ROM grafting), Iroh P2P multi-peer sharing (`oss2-p2p`), coarse-to-fine RNG/GT dialing, and `MultiSolutionPortfolioDP`. |

---

## 2. System Architecture

```mermaid
flowchart TD
    Sim["Deterministic Headless Simulator (SM64 WASM JP/US + Fast Savestates)"]
    Atlas["Atlas JSON (Stages, Filters, Facets, Directive Weights)"]
    Audit["atlas_audit tas (Reference Replay: 0f Root Fallthrough & Loop Check)"]
    Search["atlas_search (Unified Adaptive Loop: Explore / --guide-m64 / --load-m64 Auto-Promote)"]
    P2P["oss2-p2p (Iroh P2P Multi-Peer Replay Sharing)"]
    GPU["GPU Sidecar & Matrix Sweeps (:18099, tools/gpu_matrix/, atlas_gpu_bench)"]
    Portfolio["Visit Portfolio (visit_portfolio.json: Pinpoint, Phase-Tails, Wide-Basin, RNG-Free)"]
    DP["MultiSolutionPortfolioDP & Hub Dialing (k! Reorder + Micro-Dials + Zero-RNG GT Waits)"]
    CLI["Standalone Verification (tools/oss2_cli.py: Frame-0 Replay, 0x400 Header, #211 Invariance)"]
    Final["Verified Continuous Frame-0 .m64"]

    Atlas --> Audit
    Sim --> Audit
    Audit -->|"Pass: 0f root, low loop %"| Search
    Atlas --> Search
    Sim --> Search
    Search <-->|"Iroh Tickets / BLAKE3 Blobs"| P2P
    Search -->|"Optimized Variant"| Portfolio
    GPU -->|"65k RNG Scans & Phase Tables"| Portfolio
    Portfolio --> DP
    DP -->|"Compiled Full-Run .m64"| CLI
    Sim --> CLI
    CLI -->|"PASS (0 RAM edits)"| Final
```

### Repository & Crate Layout (`/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/`)
- **`core/`**: Core simulator bindings, exact JP/US RAM layouts, `St` state extraction, and input primitives.
- **`objectives/`**: Domain Directives, `Eta` evaluators, movement primitives (`moves/`), and SM64 tech solvers (`extra/tech/`).
- **`oss2/`**: Main unified adaptive search engine (`archive.rs`, `search.rs`, `speed.rs`, `ga.rs`, `validate.rs`, `gpu_seed.rs`), atlases (`oss2/atlases/`), and binaries:
  - `target/release/atlas_search` — Unified adaptive search (unsolved explore, `--load-m64` route optimization, `--guide-m64` cross-ROM grafting, and `--validate-atlas` linter).
  - `target/release/atlas_audit` — Atlas linter (`validate`), reference-replay loop/dwell/compression auditor (`tas`), and run inspector/exporter (`run`).
  - `target/release/atlas_gpu_bench` — GPU batch throughput benchmark.
- **`p2p/`**: Distributed search over Iroh (`target/release/oss2-p2p`) — peers swap BLAKE3-verified replay blobs and score each peer purely by archive gain per kiloframe.
- **`tools/`**: Python orchestration, verification, and stitching suite (run with `/workspaces/sm64-combined/sm64-binds/python/.venv/bin/python`):
  - `tools/oss2_cli.py` — Unified turnkey CLI (`verify`, `fix-header`, `invariance`, `diff`, `inspect`, `viewer-url`, `audit-atlas`).
  - `tools/jp_port/jp_core.py` — `FastState`, `LockstepSession`, live object scanner, `.m64` load/save.
  - `tools/gpu_matrix/` — `visit_portfolio.json`, `dp_stitcher.py` (`MultiSolutionPortfolioDP`), `compile_master_120star*.py`, GPU batch scanners.
- **Persistent Services** (leave untouched when running jobs):
  - `:8095` — `sm64-viewer` / playback inspection UI.
  - `:5173` — `oss2_viz_server.py` / archive visualization frontend.
  - `:18099` — `oss2_gpu_sidecar.py` GPU batching service.

---

## 3. End-to-End Workflow Cheatsheet

All commands assume `cd /workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2` and `PY=/workspaces/sm64-combined/sm64-binds/python/.venv/bin/python`.

### Step 1 — Validate & Audit an Atlas Before Searching
```bash
./target/release/atlas_search --validate-atlas oss2/atlases/star120_jp.json

./target/release/atlas_audit tas \
  --atlas oss2/atlases/star120_jp.json \
  --m64 runs/pass2_compile/master_pass2_120star_jp.m64 \
  --rom ../baserom.jp.z64 --max-root-frames 0 --max-loop-pct 1.5 --json
```
*Gate*: Confirm **`0f` root fallthrough** and no unexpected controllable loops before launching search.

### Step 2 — Discover a New Route (Unsolved Explore -> Auto-Promotes When Solved)
```bash
OSS_TRIAL_FROM=<seed_frame> OSS_TRIAL_GOAL="stars:<N>@<level>.<area>" \
nice -n 10 ./target/release/atlas_search <atlas.json> 1.5 2 \
  --rom ../baserom.jp.z64 --threads 2 --save-budget-mb 256 \
  --seed <prefix.m64> \
  --out runs/<work_dir> \
  --export-m64 runs/<work_dir>/proto.m64
```
*Tip*: Ship a clean, verified prototype first (even if unpolished); never waste hours micro-tuning before reaching the goal.

### Step 3 — Tighten an Existing `.m64` (Auto-Solved Regime — No `--mode` Needed)
```bash
OSS_SPEED_FROM=<start_frame> \
nice -n 10 ./target/release/atlas_search <atlas.json> 2.5 2 \
  --rom ../baserom.jp.z64 --threads 2 --save-budget-mb 256 --corridor 2400 \
  --load-m64 runs/<work_dir>/proto.m64 \
  --out runs/<work_dir>/speed1 \
  --export-m64 runs/<work_dir>/fast.m64
```
*Distributed P2P*: Swap `atlas_search` for `./target/release/oss2-p2p --local --ticket-file /tmp/p1.ticket ...` on Peer 1 and `--join "$(cat /tmp/p1.ticket)"` on Peer 2 to exchange replays automatically over Iroh!

### Step 4 — Verify Frame-0 & Audit `#211` Invariance
```bash
# Continuous Frame-0 verification, 0x400 header CRC/country check, exact first_hit(end_zone)
$PY tools/oss2_cli.py verify runs/<work_dir>/fast.m64 --rom jp --expect-stars <N>

# #211 RNG / GlobalTimer invariance audit at visit entry
$PY tools/oss2_cli.py invariance runs/<work_dir>/fast.m64 --at <entry_frame> --trials 20 --mode both --rom jp

# Cross-ROM divergence inspection (JP vs US 7310M)
$PY tools/oss2_cli.py diff <jp.m64> <us.m64> --rom-a jp --rom-b us --from-a <fa> --from-b <fb>
```

### Step 5 — Register Pareto Variant & Compile Full Run
- Add the verified variant (never overwriting wider-coverage fallbacks!) into [`tools/gpu_matrix/visit_portfolio.json`](file:///workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/gpu_matrix/visit_portfolio.json).
- Stitch using [`tools/gpu_matrix/dp_stitcher.py`](file:///workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/gpu_matrix/dp_stitcher.py) or [`tools/gpu_matrix/compile_master_120star_v3.py`](file:///workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/gpu_matrix/compile_master_120star_v3.py) and re-run Frame-0 verification on the full output `.m64`.

---

## 4. Porting OSS2 to a Brand-New Game or Simulator

Because the archive, bandit/GA loop, corridor speedup, reference auditor, and portfolio DP stitcher are game-independent, porting OSS2 to a new game (another N64/SNES/GBA/GameCube decomp, custom physics sandbox, or indie engine) reduces to implementing **three thin adapters**:

1. **Deterministic Simulator Adapter**:
   - Bit-exact `step(input)` from Frame 0 and from snapshots.
   - Fast **mutable-RAM-only** savestates (`< 200 µs` restore, `< 50 µs` step, bounded by `save_budget_mb`).
   - Zero-allocation plain-old-data `St` extractor (agent kinematics, progress flags/bitmasks, RNG/timer clocks, fixed-cap nearby object array).
2. **Bootstrap Order (9 Steps)**:
   1. Minimal `St` + standalone Frame-0 verifier (`verify`).
   2. Coarse `Stage` / Atlas graph + `--validate-atlas` linter.
   3. Core spatial & progress Facets (split buckets *only* where future reachability differs).
   4. 3–5 core Directives (`Move`, `Tech`, `Interact`, `Menu`, `Collect`) with crisp `Eta::Done` / `Eta::Lost`.
   5. **Mandatory Gate**: Run `atlas_audit tas` on a reference/human replay -> enforce `0f` root fallthrough and diagnose missing keys from controllable loops.
   6. Wire `explore` archive + low-floor directive bandit/GA.
   7. Add unified solved-route corridor refinement (`--load-m64`) + `--guide-m64` reference grafting.
   8. Add RNG/timer invariance testing + `MultiSolutionPortfolioDP` stitching.
   9. Add GPU batching *only* after CPU OSS2 works and a measured parallel bottleneck (e.g., 65k RNG scans) justifies it.

For the complete simulator contract, backend throughput table, readiness checklist, and anti-patterns, activate the [`oss2-porting-new-game`](file:///workspaces/sm64-combined/.agents/skills/oss2-porting-new-game/SKILL.md) skill.

---

## 5. Complete Documentation & Skills Index

### Agent Skills (`/workspaces/sm64-combined/.agents/skills/`)
| Skill | Purpose & When to Use |
|---|---|
| [`oss2-framework-intuition`](file:///workspaces/sm64-combined/.agents/skills/oss2-framework-intuition/SKILL.md) | **Start here** — mental model, decision tree, golden rules, quick-start commands, validation checklist. |
| [`oss2-atlas-design`](file:///workspaces/sm64-combined/.agents/skills/oss2-atlas-design/SKILL.md) | Atlas structure, stage filters, `atlas_audit` loop & root-fallthrough testing, explore/speedup/guide recipes. |
| [`oss2-facets-bucketing`](file:///workspaces/sm64-combined/.agents/skills/oss2-facets-bucketing/SKILL.md) | Bucketing theory, spatial/phase/RNG/Pareto facets, eviction & archive-bloat prevention. |
| [`oss2-directives-eta`](file:///workspaces/sm64-combined/.agents/skills/oss2-directives-eta/SKILL.md) | Writing, tuning, and unit-testing Directives, `Eta`, bandit cooling, GA axes, and analytical solvers. |
| [`oss2-replay-analysis`](file:///workspaces/sm64-combined/.agents/skills/oss2-replay-analysis/SKILL.md) | `tools/oss2_cli.py` & `jp_core.py` runbook: Frame-0 verify, `0x400` headers, cross-ROM diffs, `#211` invariance, viewers. |
| [`sm64-engine-physics-jp-us`](file:///workspaces/sm64-combined/.agents/skills/sm64-engine-physics-jp-us/SKILL.md) | SM64 physics, PUs, wall-kicks, star cloning, TTC clock, and verified `VERSION_JP` vs `VERSION_US` diffs. |
| [`oss2-gpu-tooling`](file:///workspaces/sm64-combined/.agents/skills/oss2-gpu-tooling/SKILL.md) | GPU sidecar (`:18099`), `atlas_gpu_bench`, RTX 4080 batching, `tools/gpu_matrix/`, CPU vs GPU tradeoffs. |
| [`oss2-stitching-reordering`](file:///workspaces/sm64-combined/.agents/skills/oss2-stitching-reordering/SKILL.md) | Exact Reconvergence Law, `LockstepSession`, coarse-to-fine RNG/GT dialing, `MultiSolutionPortfolioDP`. |
| [`oss2-porting-new-game`](file:///workspaces/sm64-combined/.agents/skills/oss2-porting-new-game/SKILL.md) | Full blueprint for implementing or porting OSS2 to a brand-new game or simulator. |

### Reference Docs (`sm64-AI-binds/objective-rrt-v2/docs/`)
- [`TEAMWORK_HANDOFF.md`](file:///workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/docs/TEAMWORK_HANDOFF.md) — Branch state, ROM/venv paths, and JP vs US 1:1 frame ledger.
- [`CONSISTENCY_TRADEOFFS.md`](file:///workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/docs/CONSISTENCY_TRADEOFFS.md) — `#211`/`#212` Pareto portfolios, per-phase micro-tail tables, and `MultiSolutionPortfolioDP`.
- [`COIN_ROUTING_ARCHITECTURE.md`](file:///workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/docs/COIN_ROUTING_ARCHITECTURE.md) — 100-coin routing architecture and Pareto coin fronts.
- [`RNG_LENS_GUIDE.md`](file:///workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/docs/RNG_LENS_GUIDE.md) & [`RNG_MANIP_LOCATIONS.md`](file:///workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/docs/RNG_MANIP_LOCATIONS.md) — `RngLens` placement and castle/course RNG manipulation sites.
- [`JP120_VISIT_MATRIX.md`](file:///workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/docs/JP120_VISIT_MATRIX.md) & [`JP120_REROUTABILITY.md`](file:///workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/docs/JP120_REROUTABILITY.md) — Per-visit matrix and reroutability analysis across all 109 visits.
- [`HARD_STARS_AND_TRICKS.md`](file:///workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/docs/HARD_STARS_AND_TRICKS.md) & [`TAS_BUTTONS_AND_TRICKS.md`](file:///workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/docs/TAS_BUTTONS_AND_TRICKS.md) — Hard star setups and TAS movement tricks.
- [`SAVESTATE_CELL_OPTIMIZATION.md`](file:///workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/docs/SAVESTATE_CELL_OPTIMIZATION.md) & [`SEGMENT_REORG_TIMESAVES.md`](file:///workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/docs/SEGMENT_REORG_TIMESAVES.md) — Savestate budget design and segment-reorganization time saves.
- [`GPU_BRUTEFORCER_SURVEY.md`](file:///workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/docs/GPU_BRUTEFORCER_SURVEY.md) — Survey of GPU bruteforcing approaches and tradeoffs.
- [`star120_7310m_route.md`](file:///workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/docs/star120_7310m_route.md) & [`star120_7310m_route.json`](file:///workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/docs/star120_7310m_route.json) — Full US `7310M` reference route specification.
