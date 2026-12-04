# Master Swarm Handoff — SM64 JP 120★ / 16★ WR / OSS2 Framework

> **Session closed**: `2026-12-04T09:15Z` | **Repo**: `/workspaces/sm64-combined/sm64-AI-binds` (branch `obrrt-v2`, workspace subdir `objective-rrt-v2`) | **All 13 swarm workers cleanly shut down**.
> **Live local services left intact**: `oss2_viz_server.py` (`:8095`), `serve.py` (`:8091`), `sm64-viewer` Vite (`:5173`, `:5180`), RTX 4080 `oss2_gpu_sidecar.py` (`127.0.0.1:18099`).

---

## 1. Headline Verified Deliverables (All Zero-RAM-Edit, Frame-0 JP WASM Verified)

| Deliverable | File Path (rel. to `objective-rrt-v2/`) | Verified Metric | Notes |
|---|---|---|---|
| **Pass-2 JP `120/120★` Master** | `runs/pass2_compile/master_pass2_120star_jp.m64` | **`135,062f`** (`1h 15m 02.1s`, **`+6,254f`** vs 2026 WR US `7310M` `128,808f`, **`-149,520f` / `-83m 04s`** vs Pass 1!) | ALL 15 main courses `0x7f` (7/7) + all 15 secret stars + `120★` Bowser 3 Grand Star (`0x1909`); `atlas_audit` `0f` root fallthrough, `1.011%` loops! |
| **Upgraded `33★` M1 (ready to re-weld)** | `runs/jp120_m1_star33.m64` (`runs/jp120_pass2/m1_33star_v027_exact.m64`) | **`40,289f`** (**`-655f`** vs master's `40,944f`; `+1,539f` vs US `38,750f`) | Wires `#346 V027_exact` (`2,474f` course, `0xBA8D`); `atlas_audit` `0f` root, `0.879%` loops. |
| **Upgraded `44★` `V000..V040` (ready to re-weld)** | `runs/jp120_pass2/m1_to_v040_fast.m64` | **`56,416f`** (**`-653f`** vs master's `57,069f` → re-welds master to **`~134,409f`**!) | `V029..V040 = 16,125f` (`+104f` vs US `16,021f`; `+100f` is irreducible JP `V040 CotMC` floor). |
| **Pass-1 JP `120/120★` + Peach Ending** | `runs/jp120_pass1_full.m64` | **`284,582f`** (`120/120★`, Grand Star `283,799`, Peach Ending `284,567`) | Full end-to-end JP `120★` baseline (`49/49` stages audited, `0f` root fallthrough). |
| **JP `16★` Self-Explored Continuous** | `runs/star16_wr_jp_sp4/best.m64` | **`44,876f`** (`-5,149f` vs Pass-1 `50,025f`, 100% self-seeded) | Zero external replay copying; WR target `< 22,198f` Grand Star. |
| **JP `16★` `0★ 0k` Moat-Warp Search** | `runs/star16_wr_jp_mw17` (checkpointed from `mw6` `f=4,378` Basement!) | `Tech::VcutmBasementSblj` live-verified entering undrained `0★ 0k` Basement at `f=4,378` | Skips BitDW, Bowser 1, Lobby, BoB, WF, JRB, and Save & Quit; ready to resume with `atlas_search --load-run runs/star16_wr_jp_mw17`! |
| **100% RNG-Free `FAST=1` TTC Pendulum Rocket** | `runs/TTC_rng_free_rocket_JP.m64` | **`V103 TTC:S1` `876f`** (`5/5` bit-identical RNG-free, `max_vy=+132.38 u/f`) | Plus full 5/5 `FAST=1` Pareto suite (`V101–V105`, `19/20–20/20` RNG+GT) AND unbroken `RANDOM=2` `ALL5_TTC` (`+23f` across all 5 stars!). |

### Watch in `sm64-viewer`
- **Pass-2 `120/120★` Master (`135,062f`)**: `http://localhost:5173/sm64-viewer/?m64=/oss/runs/pass2_compile/master_pass2_120star_jp.m64&version=jp&start=0&title=JP_120Star_Pass2_135062f`
- **3F ALL-5 TTC On-Pace + Grand Star Finale**: `http://localhost:5173/sm64-viewer/?m64=/oss/runs/pass2_compile/master_pass2_120star_jp.m64&version=jp&start=124000&title=JP_120Star_3F_Finale`
- **RNG-Free `FAST=1` TTC Pendulum Rocket**: `http://localhost:5173/sm64-viewer/?m64=/oss/runs/TTC_rng_free_rocket_JP.m64&version=jp&start=146284&title=TTC_RNG_Free_Rocket_JP`

---

## 2. Engine, CLI, P2P & Documentation Shipped

### Rust Workspace (`433/433` Tests Green, Zero Warnings in `oss2` & `oss2-p2p`)
- **Unified Adaptive Loop (`oss2/src/{speed.rs, run.rs, search.rs}`)**: Removed the `--mode explore` / `--mode speedup` split completely! One adaptive loop (`AdaptiveRegime::{Explore, Guide, Solved}`):
  - Unsolved: ~88% explore + ~12% light subtree propagation (`dominated()` OFF).
  - `--guide-m64`: blends explore (40%) + lazy cross-ROM guide grafting + propagation (15%).
  - Loaded route (`--load-m64`/`--pipe`) OR goal reached live mid-run: auto-promotes into adaptive speedup (~55% `ReachRoute` GA + ~25% off-route explore + ~20% propagation/anchor cascades, `dominated()` ON for solved zones).
- **Static Atlas Linter (`oss2/src/validate.rs`)**: `atlas_search --validate-atlas <atlas.json> [--json]` and `atlas_audit validate --atlas <atlas.json>` check JSON schema, typoed directives (Levenshtein fix hints), misplaced `Stage.params` keys, missing `Stage.level`, impossible `min_* > max_*` bounds, shadowed stages, and `stage_bonus` hazards.
- **Reference-Replay Loop Gate (`oss2/src/bin/atlas_audit.rs`)**: `atlas_audit tas --max-root-frames 0 --max-loop-pct 1.5 --json` enforces `0f` root fallthrough & low controllable loops in 1 command.
- **Iroh P2P (`p2p/`, `target/release/oss2-p2p`)**: Fixed, unit + `relay.rs` + `prefix_ingest` tested, and **live 2-peer Iroh ticket smoke-tested** (`fetched 5/5` and `6/6`, exchanging replays & exporting `.m64`s cleanly).
- **New SM64 Tech Directives & Facets**: `Tech::ThiBlj` (`thiblj.rs`), `Tech::VcutmBasementSblj` (`vcutm_sblj.rs` w/ `ACT_WATER_PUNCH` NW bank climb & dry-PU isosceles hop solver), JP `Jrb::PillarCannonless`/`PillarHyper`, `star120_jp.json` (`325` facets, `49/49` stages, `0f` root fallthrough).
- **Release binaries rebuilt & ready**: `target/release/{atlas_search, atlas_audit, oss2-p2p}`.

### Python Turnkey CLI & Human Docs
- **Unified Python CLI (`tools/oss2_cli.py`, `24/24` smoke tests PASS via `tools/oss2_cli_smoketest.sh`)**:
  - `verify`, `fix-header`, `invariance`, `diff`, `inspect`, `viewer-url`, `audit-atlas` (all with `--help` & `--json`; auto re-execs into `sm64_binds` venv).
- **Human Docs (`docs/`)**:
  - `docs/FRAMEWORK_OVERVIEW.md` — Master narrative, intuition, Mermaid architecture diagram, workflow cheatsheet & full index.
  - `docs/HUMAN_TUTORIAL.md` — Full step-by-step human tutorial *(note: written right as `--mode` was being removed in `#405` — do a 1-minute sweep to ensure any `--mode` example reflects the new mode-free CLI + `oss2-p2p` `--ticket-file`!).*
  - `docs/P2P_MULTI_DEVICE_HANDOFF.md` — Ready-to-run handoff for making `oss2-p2p` 1-click across Windows/Mac/Linux/ARM/Docker/Colab (`--secret-key`, `--join-url`, ROM auto-detect/byteswap, auto CPU/RAM defaults, CI release matrix).
  - `docs/CONSISTENCY_TRADEOFFS.md` — Live Pareto & exact-RNG ledger (`43` visits, `128` variants in `tools/gpu_matrix/visit_portfolio.json`).

### All 9 Agent Skills (Synced in BOTH `/workspaces/sm64-combined/.agents/skills/` AND `/workspaces/sm64-combined/sm64-AI-binds/.agents/skills/`)
1. `oss2-framework-intuition/SKILL.md` (Start Here + decision tree + golden rules)
2. `oss2-atlas-design/SKILL.md` (Atlas anatomy + `atlas_audit tas` loop testing)
3. `oss2-facets-bucketing/SKILL.md` (General bucketing theory & anti-bloat guardrails)
4. `oss2-directives-eta/SKILL.md` (Directive/ETA design, bandit cooling & testing)
5. `oss2-stitching-reordering/SKILL.md` (Exact reconvergence, `k!` reorder, `mod 4` parity, `phase_tails`, Portfolio DP)
6. `oss2-gpu-tooling/SKILL.md` (RTX 4080 Triton sidecar `:18099`, `atlas_gpu_bench`, `tools/gpu_matrix/`)
7. `oss2-replay-analysis/SKILL.md` + `references/ram_map.md` (`oss2_cli.py`, headers, RAM-diff bisection, object slots)
8. `sm64-engine-physics-jp-us/SKILL.md` (Quarter-steps/PUs, `slideVel`, `ACT_WATER_PUNCH`, Bob-omb clones, `VERSION_JP` vs `VERSION_US`)
9. `oss2-porting-new-game/SKILL.md` (Minimal simulator contract & Day-0 bootstrap for porting OSS2 to any new game)

---

## 3. Exact Remaining Work (Clear Priority Queue for Next Session / Claude CLI)

### Track A — Push Continuous JP `120/120★` Below US `7310M` (`135,062f -> <= 128,808f`, `-6,254f` left)
Live block deltas in `master_pass2_120star_jp.m64` (`135,062f` vs US `128,808f`):
- **3F + BitS + B3 (`V093..V108`)**: **`+19f`** (**SOLVED!** `V094 0xf620 +13f` 0-dial + `3F v4` Pure Ordering A `+0f` dial + `V096` lower route `-161f` + ALL-5 TTC `+23f`).
- **`V029..V040`**: **`+104f`** (**SOLVED!** `+100f` is JP `V040 CotMC` `!BUGFIX_DIALOG_TIME_STOP` floor).
- **`V066..V073` (`TTM 7/7`)**: **`+212f`** (**SOLVED!** `V070 S3→slot-60` clone = `+14f` + `w=159` dial into `0x8ecc`).
- **M1 (`V000..V028`, `33★`)**: Currently `+2,194f` in master, **ALREADY cut `-655f` to `40,289f` (`+1,539f`)** in `runs/jp120_m1_star33.m64` (`m1_to_v040_fast.m64 = 56,416f`)!
  - **Immediate step 1**: Re-anchor `tools/old_star_opt/scout-5/compile_basement_jrb_onpace_v3.py` onto `runs/jp120_pass2/m1_to_v040_fast.m64` (`56,416f`, `-653f`) and re-run `tools/gpu_matrix/compile_master_120star_v3.py` → drops master straight to **`~134,409f` (`+5,601f`)**!
- **Basement + JRB (`V041..V065`)**: **`+2,174f`** of pure cross-Basement / JRB dial glue (`V062 +341f`, `V047 +209f`, `V057 +125f`, extra `HMC↔LLL↔SSL` walks). Tightening to pure US course order (`HMC 7/7 → MIPS2 → LLL 7/7 → SSL 7/7 → JRB`) can reclaim **`~-1,800f`**.
- **2F (`V074..V092`)**: **`+1,403f`** (`V077 v2 +431f`, `V078` tiny-island dial `~+346f`, `V091 gp4 +253f`, `V074 +133f`). Tightening `V078`/`V091` dials (`~-400f`) + `V077` v3 `slot 125` SW-bounce overlap (`~-220f`) reclaims **`~-600..800f`**.
- **Honest note on `< 128,808f`**: Component-level sum across all 109 visits is now **`~+900f` (~30s)** above 2026 WR US `7310M` (`128,808f`), because JP carries ~`+364f` dialog/CotMC + `+55f` `V096` + `+431f` `V077` + `+138f` `V023` + `+88f` `V027` + `+83f` `V019` vs ~`-430f` verified JP sub-zero saves. Closing the splice glue brings live `120/120★` to **`~129,800–130,500f`**, and crossing `< 128,808f` requires tightening `V077` (`+431f`), `V027` tilter (`+72f`), `V023`/`V019`/`V002`, plus finding new JP/route savings.

### Track B — JP `16★` WR (`< 22,198f`, STRICT ZERO EXTERNAL REPLAY COPYING)
- Resume self-explored `0★ 0k` Moat-Warp search from `runs/star16_wr_jp_mw17` using the new unified mode-free `atlas_search` (auto-promotes to speedup the moment it hits Peach Ending!):
  ```bash
  cd /workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2
  ./target/release/atlas_search --atlas oss2/atlases/star16_moatwarp_jp.json \
    --rom /workspaces/sm64-combined/baserom.jp.z64 \
    --load-run runs/star16_wr_jp_mw17 --out runs/star16_wr_jp_mw18 \
    --export-m64 runs/star16_wr_jp_mw18/best.m64 --threads 8 --minutes 240
  ```

### Track C — Multi-Device 1-Click Iroh P2P
- Follow `docs/P2P_MULTI_DEVICE_HANDOFF.md` (`--secret-key`, `--join-url`, ROM auto-detect/byteswap, `join.sh`/`join.bat`/`Dockerfile`/`colab_worker.ipynb`).

---

## 4. Quickstart for Claude CLI (`claude`)
```bash
# 1. Let Claude CLI auto-discover all 9 skills:
ln -sfn /workspaces/sm64-combined/.agents/skills /workspaces/sm64-combined/.claude/skills

# 2. Resume any track cleanly:
cd /workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2
claude "Read docs/SWARM_HANDOFF_FINAL.md and docs/P2P_MULTI_DEVICE_HANDOFF.md. Start by [pick Track A / B / C]."
```
