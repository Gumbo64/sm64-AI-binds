# Session Handoff — Venturi Core Cleanup, Precomputed Funnels & Multi-Pillar Rotation (2026-12-16)

> **Status at Handoff (`2026-12-16T16:30Z`):** **ALL** scheduled crons and worker tasks cleanly ceased (`0` background tasks, `0` `atlas_search`, `0` `funnel_build`, `0` spawned `claude`/`codex` workers). Machine idle & cool (`load ~3.0` falling, GPU `41°C`, RAM `12 GiB` avail, Disk `78 GB` free, `:18099` GPU sidecar left UP). **Nothing pushed to GitHub.**

---

## 1. Git & Worktree State

| Repo / Worktree | Branch | HEAD | Sync vs Remote | Working Tree Notes |
|---|---|---|---|---|
| `/workspaces/sm64-combined/sm64-AI-binds` | `master` | **`c0bb2a7`** | **`ahead 10`** of `origin/master` (`34263d9`, **NOT pushed**) | Clean core commits; pre-existing dirty/untracked files left untouched (`Cargo.lock`, `star120_jp.json` `+Tech::BooOverlap`, legacy untracked dirs) |
| `/tmp/astra43_funnels_wt` | `astra/funnels-v1` | **`da92f02`** (based on `c0bb2a7`) | local only | **UNCOMMITTED WIP from Opus #29** (`ObjectSlot` `free_fields`, `PlatformSquish`, `TiltUnwind`, `--cold-start`, `reverse.rs`, `tilt.rs`, 3 `.spec.json` files) — **already compiles and passes `funnels` `16/16`!** Review & commit before editing further! |
| `/workspaces/sm64-combined/sm64-viewer` | `main` | `703142a` | synced | untouched |

---

## 2. Verified Milestones Landed Today

### A. Core Engine Cleanup, Free CI & CleanRL Single-File Engine (`master`: `8012784 → c0bb2a7`)
- **PR 1 (`b56d68c`) + PR 1b (`8e7585b`):** Fixed all 13 P0 core bugs caught by the 3-model audit (lexicographic `i64` `stage_prog`, removed non-monotone `hold * 12` from `sub_prog`, fixed `ShellRejumpSeed`, draw-once Thompson resampling, `Cell.coins`, `key_coin_pareto` tombstone, `speed.rs:1766` norm, `Star100c` zero-weight revival, `SIDEWAYS_CREDIT = 0.35`).
- **PR 2 (`a1fd538`):** Deleted legacy 16★ room-box router & dead planners (`-542` net LOC).
- **PR 3a (`beabc77`):** Moved `skip_menu_pads` + pink noise into `venturi/core` (zero `../../rust` `sm64_ai` dep), extracted reusable [sampling.rs](file:///workspaces/sm64-combined/sm64-AI-binds/venturi/engine/src/sampling.rs) & [m64.rs](file:///workspaces/sm64-combined/sm64-AI-binds/venturi/engine/src/m64.rs), migrated Lens/Directive metadata onto traits.
- **PR 4 (`1f7e08e`):** Consolidated `venturi_cli.py` from `30 → 14` primary + `3` maintenance verbs with `100%` backward-compat aliases, extracted `tools/venturi_lib/`, added local `venturi_cli.py review-core` + `install-hooks`.
- **PR 5a (`cdb0089`):** Added Layer-1 [core_purity.rs](file:///workspaces/sm64-combined/sm64-AI-binds/venturi/engine/tests/core_purity.rs) (`7/7` PASS in `0.11s`) + free GitHub Actions CI ([core-engine-ci.yml](file:///workspaces/sm64-combined/sm64-AI-binds/.github/workflows/core-engine-ci.yml)) + [CORE_VS_MARKETPLACE.md](file:///workspaces/sm64-combined/sm64-AI-binds/venturi/docs/CORE_VS_MARKETPLACE.md) + synced `AGENTS.md`.
- **PR 5b (`7f71f9e..c0bb2a7`):** Canonical 549-line CleanRL-style [venturi_mini.rs](file:///workspaces/sm64-combined/sm64-AI-binds/venturi/engine/src/bin/venturi_mini.rs) (`BoBChompPost` in `2.46s`, `73,901 fps`, `265 MiB` RAM, Frame-0 PASS, `-8f` shaved on `--load-route`).

### B. Precomputed Funnels & Glass Wormhole (`astra/funnels-v1` in `/tmp/astra43_funnels_wt`)
- **Design Spec (updated with Anytime Bidirectional Hourglass + 3-body variable object fabrication):** [FUNNELS_DESIGN_SPEC.md](file:///workspaces/sm64-combined/sm64-AI-binds/venturi/docs/FUNNELS_DESIGN_SPEC.md)
- **Codex Astra #50 (`fab26e6`):** Rebased `astra/funnels-v1` cleanly onto `c0bb2a7`, wired shared `venturi::sampling` + `venturi::m64`, added `funnel.rs` to `core_purity.rs` (**`7/7` PASS, `0` SM64 leaks**), implemented Glass Wormhole camera-yaw-invariant replay + intermediate archive branching + sibling drift recovery + `Funnel::Capture` credit + `venturi_cli.py funnel <build|audit|ingest>`. Handoff: [astra50_p0_summary.md](file:///tmp/astra43_funnels_wt/venturi/runs/funnel_sprint/astra50_p0_summary.md).
- **Claude Opus #29 (`da92f02` + uncommitted WIP in `/tmp/astra43_funnels_wt`):**
  - Reviewed `fab26e6` and fixed mounted funnels affecting unrelated rollouts (`da92f02`).
  - Implemented `--cold-start`, `FreeField::ObjectSlot`, `ObjectDomain`, `PlatformSquish`, `Reverse::TiltUnwind` + `AirArc` (`reverse.rs`, `tilt.rs`).
  - **`tests/funnels.rs`: `16/16` PASS (`1.92s`)** including `squish_range_matches_every_row_of_the_steepness_frontier`, `squish_range_fires_once_per_uploaded_movie`, `object_slots_are_bounded_matched_and_kept_out_of_old_files`, `tilt_inverse_steps_forward_to_the_same_normal`, and live `jp_bridge_and_shadow`!
  - **FIRST LIVE COLD-START BITFS `P84` FUNNEL BAKED (`/tmp/o29/b/mid.funnel.json`, `372K`, `57s`, `620 MiB` RAM):**
    * **`Reverse::TiltUnwind`: `95%` completion (`20,076 / 21,036` genomes valid, `zero_rate = 0.04`!)**, `443` verified buckets across `9` depth rings (`0..-39f`) and `14 TiltX × 13 TiltZ` tilt buckets (`327 / 12,000` verified `range` samples).
    * 5-layer telemetry pinpointed the remaining bottleneck cleanly: `Reverse::AirArc` (`97%` plausibility reject) and `Reverse::LedgeDrop` (`95%` plausibility reject).
- **Drop-in Specs & Blueprints (Opus #27, in `venturi/runs/funnel_sprint/wave1_pillars_blueprint/`):**
  - [ROUND2_EXECUTION_ORDER.md](file:///workspaces/sm64-combined/sm64-AI-binds/venturi/runs/funnel_sprint/wave1_pillars_blueprint/ROUND2_EXECUTION_ORDER.md)
  - [P1_MOAT_SKIP_PREAIM.md](file:///workspaces/sm64-combined/sm64-AI-binds/venturi/runs/funnel_sprint/wave1_pillars_blueprint/P1_MOAT_SKIP_PREAIM.md) + `moatwarp_vcutm_jp_v2.spec.json` (`256` cold-start mouths)
  - [P2_BITFS_P84_SQUISH.md](file:///workspaces/sm64-combined/sm64-AI-binds/venturi/runs/funnel_sprint/wave1_pillars_blueprint/P2_BITFS_P84_SQUISH.md) + `bitfs_0xa_p84_squish.spec.json`
  - [P3_DEATH_EXIT_CASTLE.md](file:///workspaces/sm64-combined/sm64-AI-binds/venturi/runs/funnel_sprint/wave1_pillars_blueprint/P3_DEATH_EXIT_CASTLE.md) + `death_exit_castle.spec.json` (`8` mouths at depth `136`)

### C. Multi-Pillar SM64 Results
- **Pillar D — US 120★ WR (Codex Astra #52 — NEW VERIFIED RECORD!):** [US120_WR_REPORT.md](file:///workspaces/sm64-combined/sm64-AI-binds/venturi/runs/funnel_sprint/pillar_us120_wr/US120_WR_REPORT.md)
  - **US 120★ VI WR:** [us120_candidate.m64](file:///workspaces/sm64-combined/sm64-AI-binds/venturi/runs/funnel_sprint/pillar_us120_wr/us120_candidate.m64) (`+1f` twin included) — **`267,093` deterministic VIs** (**`-1` VI** in `V031 DDD`, `0` delta across the other 99 visits, Grand Star `f128,714`, Frame-0 PASS, fresh blank EEPROM, zero snow edits).
  - **US 120★ Frames Track:** [us120_frames.m64](file:///workspaces/sm64-combined/sm64-AI-binds/venturi/runs/funnel_sprint/pillar_us120_wr/us120_frames.m64) — **`267,100` deterministic VIs** (**`-1` VI** at Grand Star `f128,713`, Frame-0 PASS).
  - Top unbanked US targets queued: `V029` (`32` lag VIs), `V050→V052` SSL (`-6f`), `V045` LLL (`-4f`), `V097` TTC:S5 (`-2f`), `V015→V019` (`-1` VI).
- **Pillar C — JP 120★ WR DAG Audit (Codex Astra #51):** [JP120_DAG_REPORT.md](file:///workspaces/sm64-combined/sm64-AI-binds/venturi/runs/funnel_sprint/pillar_jp120_dag/JP120_DAG_REPORT.md)
  - Frame-0 verified [jp120_dag_candidate.m64](file:///workspaces/sm64-combined/sm64-AI-binds/venturi/runs/funnel_sprint/pillar_jp120_dag/jp120_dag_candidate.m64) at **`129,176f`** (`-73f` vs `master_live` `129,249f`, byte-identical to published `268,096` VI JP DAG master).
  - Ranked top 5 blocked JP leads (`V084 -8f`, `V052 -24f`, `V064 -21f`, `V078 -29f`, `V014 -31f`). Opus #28 paused midway through `V084` diagnostics in `venturi/runs/funnel_sprint/pillar_jp120_v084_opus28/diag/`.
- **Pillar E — ABC-Other Audit (Codex Astra #53):** [ABC_OTHER_REPORT.md](file:///workspaces/sm64-combined/sm64-AI-binds/venturi/runs/funnel_sprint/pillar_abc_other/ABC_OTHER_REPORT.md)
  - Frame-0 verified `55` distinct ABC-Other movies; produced drop-in `--cold-start` specs, mounted atlases, and verifier gates (`gate.py`) for **#1 PSS box `0×A`** (`pss.spec.json`) and **#2 Castle 3F → TTC `0×A`** (`castle3f.spec.json`).
- **Pillar B — BitFS `0×A` Dual-Miner Prototype (Opus #30, paused at `6m`):**
  - Partial scripts (`dm_core.py`, `dm_geo.py`, `m1_scout.py`, `m1.pkl`, `t0_check.py`, `t1_law.py`, `t2_miss.py`) preserved in `venturi/runs/funnel_sprint/pillar_bitfs_dual_miner/`.
  - Existing squish-cancel DB references: [bitfs_0xa_opus15_db_rows_probe.md](file:///workspaces/sm64-combined/sm64-AI-binds/venturi/runs/ds_swarm/shared_notes/bitfs_0xa_opus15_db_rows_probe.md) (`188k` B27 placements, `23,736` hand-backs) and `/tmp/opus18_inverse_p84/p84_funnel_data.json` (`80`-row 8-corner frontier DB).

---

## 3. Exact Next Steps When Resuming

1. **First — Stabilize & Commit Opus #29's WIP in `/tmp/astra43_funnels_wt`:**
   - Run `core_purity` (`7/7` PASS, verify `funnel.rs` stays `(0,0,0)`) + `funnels` (`16/16` PASS) + `venturi_cli.py review-core c0bb2a7` (rotated to **Codex Astra** as reviewer!).
   - Commit the `ObjectSlot` + `PlatformSquish` + `TiltUnwind` + `--cold-start` work cleanly on `astra/funnels-v1`.
2. **Second — Prove the Single-Loop Anytime Hourglass on an Already-Solved Benchmark FIRST (User's Priority):**
   - Implement the **3-arm Anytime Thompson Loop** in `funnel_build` (`Seed range root` ↔ `Forward utility posterior BetaPosterior` ↔ `Backward Reverse Scattershot weighted by forward_utility × reachability_ETA`; zero SM64 in `funnel.rs`).
   - Validate cold-start on the user's chosen already-solved ladder before trusting it on unsolved BitFS `0×A`:
     * **Rung 1 (Pure Mario, fast):** `WF Cannonless` (`WF:S6` corner clip) and/or `SSL.2` Death-Exit overlap (`V053`),
     * **Rung 2 (Coupled 2-Body Dynamic Object — Mini-BitFS):** `TTC Pendulum Rocket` (`V103 TTC:S1`) — tests fabricated dynamic `ObjectSlot` states + forward dud-filtering + backward unwinding end-to-end!
3. **Third — Return to BitFS `0×A` (`P84 + Bully27`) with the Proven Anytime Hourglass:**
   - Fix `Reverse::AirArc` / `Reverse::LedgeDrop` plausibility rejection caught in `/tmp/o29/b/mid.funnel.json.log`.
   - Seed the Anytime Hourglass `range` from the existing **8-corner squish-cancel DB** (`p84_funnel_data.json` + `P83` mirror) + **variable fabricated `Bully27` collision states** to find which non-west-rim corner closes Cycle 1 → Cycle 2 → Orbit (`> 2,178 u/f`).
4. **Optional Ready Actions (Await User Approval):**
   - Push `sm64-AI-binds` `master` (`ahead 10`, `34263d9..c0bb2a7`) to activate GitHub Actions Layer-1 CI.
   - Publish / ingest the new verified US 120★ VI WR (`267,093` VIs / `267,100` VIs, `-1` VI on both tracks) via `venturi_cli.py publish`.
   - Fire the ready-to-run Pillar E (`PSS` + `Castle 3F`) and Pillar A (`Moat Skip v2`) `--cold-start` funnels on `astra/funnels-v1`.

---

## 4. Operational Guardrails Reminder
- **Neon Quota (`17%` remaining until `2026-12-19T21:50Z`):** Zero Neon subagents; rotate heavy work strictly between **Codex Astra** (`codex exec -m gpt-6.3-astra -c model_reasoning_effort=high`, pure Rust/JSON/Python/CLI only, ZERO `.c`/`.h` reads, ZERO `ctypes`) and **Claude Opus** (`claude -p --model opus` via stdin, single-process `< 1.8 GiB`, NO `multiprocessing.Pool`).
- **Cargo & Thermal Limits:** Always prefix local Cargo with `RUSTC_WRAPPER= CARGO_BUILD_RUSTC_WRAPPER= CARGO_BUILD_JOBS=4 CARGO_PROFILE_DEV_DEBUG=0 CARGO_PROFILE_TEST_DEBUG=0 nice -n 15 ionice -c 3` and `-- --test-threads=4`. Max 1 `atlas_search` (`--threads 4..6`), GPU `< 72°C`, load `< 8.0`, RAM avail `>= 6 GiB`, Disk `>= 20 GB`.
- **Legacy Cleanup Catch:** Do NOT delete `backbone/.venv` until migrating live GPU sidecar `:18099` (`PID 544638`) off it.
