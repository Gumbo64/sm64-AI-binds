# Venturi Subagent Wave Playbook (`gpt-6.2-sol` + Coordinator)

Persistent runbook for launching, reviewing, merging, and compounding multi-worker Venturi optimization waves toward beating US 120★ (`128,808f` Grand Star `first_hit`, Frame-0 verified, zero RAM edits).

---

## 1. Roles & Trust Boundary
- **Coordinator (Neon / human-trusted reviewer):** Sole entity allowed to merge into `obrrt-v2` / `master`, promote the live 120★ `.m64` incumbent, and trigger waves.
- **Workers (`7× gpt-6.2-sol` via `tools/codex_sandbox_worker.sh`):** Kernel-sandboxed with `bwrap --ro-bind / /`, secrets (`~/.ssh`, `~/.gemini`, `~/.claude`, `~/.config/rclone`, `~/.local/share/opencode`) masked via `--tmpfs`.
  - **Search/Splice workers (default mode):** Repo is **READ-ONLY**; writable ONLY in `runs/ds_swarm/<worker_id>/`.
  - **Engine/Atlas/Directive worker (`--worktree` mode):** Runs in an isolated git worktree on branch `worker/<worker_id>` (`CARGO_TARGET_DIR=/tmp/cargo_target_<id>`). `obrrt-v2` and `master` stay read-only; coordinator reviews `git diff obrrt-v2..worker/<id>` + runs `cargo test` + `doctor --fix` before merging.

---

## 2. Default 7-Worker Mix & Lane Split (16-Core PC, `--threads 2 --save-budget-mb 1200`)
Per-course creative strats do **not** conflict (disjoint courses); only whole-run star reordering / master restitching conflicts if multiple workers thrash on it.

**Provider Mix & Quota Fallback Chain (`fable/opus` + `astra/sol` + `opencode-go`):**
- **Target wave mix (7 workers):** **`2× fable`** (swaps to **`opus`** when `fable`-specific quota runs out) + **`2–4× gpt-6.2-astra`** (hard 3D geometry, BLJ/death-exit/coin-overlap atlases, Rust `--worktree` engine upgrades; swaps to **`gpt-6.2-sol`** when `astra` quota depletes) + **`0–2× gpt-6.2-sol`** (fast iterative probing/search) + **`1× opencode-go`** (test ONE expensive flagship per wave with live before/after `opencode_go_usage.py` ROI tracking, **leaving safety slack**: auto-drop to **`opencode-go/deepseek-v4.1-flash`** once rolling `>= 90%` or weekly/monthly `>= 92%` so OpenCode Go never locks out!).
- **Coordinator (Gemini Neon) Quota Discipline:** Keep Neon turns ultra-lean (1–2 batched commands per wave turnaround, zero polling while a wave runs, offload all search/coding to workers).

## 7. Live Model Specialty & ROI Tracker (Updated Every Wave)
| Model | Best Observed Specialty | Measured Usage / ROI | Status |
|---|---|---|---|
| `gpt-6.2-astra` | Hard 3D geometric routing, BLJ/death-exit/coin-overlap atlases, Rust directives & engine (`--worktree`) | Smoke-tested OK; deploying Wave 7+ (`venturi` dominates wall clock so slower tokens have ~0 penalty) | **ACTIVE (Primary Codex)** |
| `gpt-6.2-sol` | Rust engine/directive upgrades (2/2 clean unit-tested bundles!), forensic diffing, fast iterative replay/search (`134,563f`, TTM `-163f`, JRB `-121f`, BBH `-182f`) | Very high ROI & fast turns | **ACTIVE (Codex speed/failover)** |
| `fable` (Claude) | Long-horizon 120★ macro compounding (`134,499f` live WR!) & multi-course floor compilers (Basement US order) | High ROI on macro splicing | **ACTIVE (2× per wave)** |
| `opus` (Claude) | Direct drop-in for `fable` slots once `fable`-specific usage runs out | Smoke-tested OK (`claude-opus-5-5`) | **STANDBY (fable failover)** |
| `opencode-go/glm-5.4` | Over-indexed on ad-hoc Python micro-scripts instead of `venturi` | **Wave 5:** `+38%` rolling, `+15%` weekly, `+7%` monthly → **0 verified wins** | **DROPPED (poor ROI)** |
| `opencode-go/glm-5.3` | Discounted (`$0.56/$1.76`) `venturi` in-course tightening + clean diagnosis | **Wave 6:** ONLY `+2%` rolling, `+1%` weekly, `+1%` monthly (19× cheaper than `glm-5.4`!) — found JRB V062 ship-top `+249f` bottleneck & beat incumbent (`-8f` and climbing) | **PROVEN HIGH-ROI** |
| `opencode-go/qwen4-max` | Combinatorial/math scripting + targeted tightening (1-worker ROI test) | **Wave 7:** testing live | **TESTING (Wave 7)** |
| `opencode-go/gemini-4-argon` | Queued single-worker ROI test on OpenCode Go | Pending | **QUEUED (Wave 8)** |
| `opencode-go/deepseek-v4.1-flash` | High-speed single-visit `venturi` runs (`-297f` V078, `-155f` CCM S4, `-35f` THI 100c) | `$0.12/$0.48/$0.0024` cached (~80× cheaper; near-infinite) | **SLACK FALLBACK (`>=90%` OC)** |

| Count | Provider | Role | Effort | Scope |
|---|---|---|---|---|
| **1–2** | `fable` / `sol` | Macro Stitcher / Floor Order | `high` | Splice verified wins into live 120★ JP master; whole-floor macro order (e.g. M1 / Basement) — prevents restitching collisions |
| **3–4** | `fable` / `sol` | Per-Course Creative + Movement | `medium`–`high` | Disjoint courses mixing regular movement/bucket tightening **and** creative per-course strats (wide-basin RNG-free 100c routes, 0f dust/camera RNG toggles, death exits, custom per-course atlases) |
| **1** | `deepseek` | Low-Level Movement / Bucket Tightening | `-` | Clean single-visit `--load-m64` movement tightening, bucket fixes, deterministic replay probes |
| **1** | `fable` or `sol` (`--worktree`) | Engine / Directives / Facets | `high` | Fix real bugs & `ALGO_PROPOSAL.md`s from prior waves (broken directives, missing facets, pre-painting `RngLens`, validator/CLI fixes), with Rust unit tests |

---

## 3. Model Tiering & Desperation Policy
- **Model tiering (if mixing cheaper models later):**
  - Cheaper/lighter tiers (e.g. DeepSeek when budget-constrained): low-level movement tightening, bucket tuning, single-visit `--load-m64` speedups, deterministic replay/splicing.
  - Frontier tier (`gpt-6.2-sol`): balanced mix across smart bucket/atlas fixes, RNG-free wide-basin invention, 0f toggles, death exits, floor reordering, and Rust directive/facet upgrades.
- **Desperation = consecutive dry waves (`dry_waves`), NEVER remaining frame gap:**
  - `+2000f` is often easier to cut than `+20f`.
  - `dry_waves` resets to `0` whenever a wave lands a verified Frame-0 master speedup or verified high-EV segment/engine breakthrough.
  - **Waves 0–3 dry:** Stay disciplined on highest-EV bottlenecks + clean bucket/atlas/directive improvements.
  - **Waves 3–5+ consecutive dry (`dry_waves >= 3..5`):** Escalate to radical avenues (new full-course/floor reorderings, cross-course fusions like `HMC → CotMC`, death-exit chains, brand-new wide-basin 100c routes, deeper `obrrt-objectives` / `scattershot` algorithmic upgrades).

---

## 4. Shared Optimization Avenues (Appended to Every Worker Prompt)
1. **Copied + newly invented strats** (modern 2021–2026 movement, boss strats, net-positive death exits, cross-course fusions).
2. **Star reordering + 0f dust/particle/camera RNG toggles** (`tools/tas120_explore/rng_toggles/mine_toggle_bank.py`, `tools/gpu_matrix/rng_composer.py`, `tools/gpu_matrix/dp_stitcher.py`, RTX 4080 GPU sidecar on `127.0.0.1:18099`).
3. **Lessening RNG dependence:** Invent wide-basin / RNG-free 100c routes & coin paths (verified via `venturi_cli.py invariance ... --mode both`).
4. **Regular movement & trick tightening** via `venturi_cli.py run` (`--load-m64` in-place or `venturi_cli.py slice` + `--seed` + `--guide-m64`).
5. **Smarter Atlas / Bucket / Facet / Directive design:** Report `ATLAS_CHANGE:` (validated copy passing `atlas_audit validate`), `ALGO_PROPOSAL:` (`<worker_dir>/ALGO_PROPOSAL.md`), and `FEEDBACK:` (CLI/tooling gaps).

---

## 5. Wave Lifecycle (Full-Auto Runner + Coordinator Review)
1. **Write prompts** in `runs/ds_swarm/<wave>/` using **single-quoted `<<'EOF'`** heredocs (NEVER unquoted `<<EOF` — backticks in markdown prompts get executed by bash!).
2. **Launch full-auto wave:**
   ```bash
   tools/run_sol_wave.sh <wave_id> <timeout_secs> <wave_spec.tsv> [atlas_for_bucket_merge]
   ```
   Spec TSV format (one worker per line; auto-routes `opencode*`/`*deepseek*` → `tools/ds_sandbox_worker.sh`, `claude*`/`opus*`/`sonnet*`/`haiku*` → `tools/claude_sandbox_worker.sh`, and Codex/Sol → `tools/codex_sandbox_worker.sh`, so you can burn Codex + Claude + DeepSeek subscriptions together in one wave!):
   ```text
   # worker_id	model	effort	mode(ro|worktree)	prompt_file
   wave5_master_splice	gpt-6.2-sol	high	ro	runs/ds_swarm/wave5/p1.txt
   wave5_creative_course	opus	high	ro	runs/ds_swarm/wave5/p2.txt
   wave5_lowlevel_fix	opencode-go/deepseek-v4-pro	-	ro	runs/ds_swarm/wave5/p6.txt
   wave5_engine_up	gpt-6.2-sol	high	worktree	runs/ds_swarm/wave5/p7.txt
   ```
3. **What `run_sol_wave.sh` automates at wave end:**
   - Launches all workers in parallel with `KEEP_RUN=1` (keeps `run/` dirs until merge).
   - Waits for all workers & collects exit codes.
   - Runs `tools/merge_wave_buckets.sh` to merge every worker's `run/` archive buckets into `runs/ds_swarm/shared_archive/<atlas_stem>/run` (`--save-budget-mb 2048`), then prunes per-worker `run/` dirs so disk stays `>= 18 GB` free.
   - Auto-verifies candidate `master*.m64` (120★ + Grand Star) and `best.m64` files from Frame 0 (`venturi_cli.py verify --rom jp`).
   - Extracts `RESULT_M64` / `SAVED_F` / `ATLAS_CHANGE` / `ALGO_PROPOSAL` / `FEEDBACK` lines and prints `git diff --stat obrrt-v2..worker/<id>` for every `--worktree` branch.
   - Appends wave metrics to `runs/ds_swarm/wave_ledger.tsv`.
4. **Coordinator Post-Wave Checklist (Neon):**
   - Review `git diff obrrt-v2..worker/<id>` -> run `cargo test -j4 -p venturi -p venturi-p2p -p obrrt-objectives` + `doctor --fix` + `venturi_cli_smoketest.sh` -> merge clean upgrades into `obrrt-v2` (never unsupervised!) and report every merged modular/algorithmic change.
   - Promote any Frame-0 verified 120★ Grand Star `.m64` that beats the current incumbent (`runs/ds_swarm/master_live_120star_jp.m64`, starting from `134,755f`).
   - Update `dry_waves` (reset to `0` on verified improvement, else `+1`).
   - Seed the next wave with the new incumbent, merged engine/atlases, and `runs/ds_swarm/shared_archive/.../run`!

---

## 6. Hard Bans (Zero Exceptions — Mirrors `AGENTS.md`)
- NEVER write custom searchers/GAs/beam-searches/Rust crates (`venturi` is the only search engine).
- NEVER call `./target/release/atlas_search` directly (always `python3 tools/venturi_cli.py run ...`).
- NEVER claim a timesave without Frame-0 `venturi_cli.py verify --rom jp` (zero RAM edits).
- NEVER commit ROMs (`*.z64/*.v64/*.n64`), `*.key`, `.claude/`, or legacy lockfiles.
- NEVER kill processes with `pkill -f` / `pgrep -f`.
- Keep disk free `>= 18 GB` (`venturi_cli.py run` refuses `< 15 GB`).

### Pool v1–v3 Live Update (`2026-12-05T20:27Z`)
- **Verified JP 120★ Master:** **`129,993f`** (`runs/ds_swarm/master_live_120star_jp.m64`, Frame-0 `RESULT PASS`, `-4,762f` total saved — **only `+1,185f` behind US `128,808f`!**).
- **Engine Upgrades Merged on `obrrt-v2`:** `live_geom_analyzer.py` + `ram_anomaly_diff.py` + `rng-budget`, `RngLut` (`2B` affine / `128 KB` nonlinear `u16[65536]` + `f⁻¹`), Cold `K=3` Lazy Bucket Porting (`archive_cold.rs` + `archive_port.rs`), Curried `bound_directives` + 3-mode `TargetVolume`, Visit-scoped `HolpLens`, and `Inverse::Wallclip` + `Inverse::PusherClip` (`clip.rs`).
- **Model ROI Update:**
  - `gpt-6.2-astra`: **#1 Search/Compound MVP** (`134,435f → 131,491f → 130,174f → 129,993f` = `-4,442f` across 3 pools!).
  - `gpt-6.2-sol`: **#1 `--worktree` Engine MVP** (`6/6` zero-conflict, 100% `cargo test` green bundles!).
  - `opencode-go/glm-5.3`: **Best OpenCode ROI** (`+2–3%` rolling / `+1%` weekly per run).
  - **`opencode-go/gemini-4-argon`: DROPPED PERMANENTLY** (`+74%` rolling / `+29%` weekly / `+15%` monthly in 1 single run).
