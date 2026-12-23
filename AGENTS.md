# Agent & Unattended Run Guardrails (`Venturi` / `sm64-AI-binds`)

Read this BEFORE running any command, launching any search, or editing any file.
Working directory for all Venturi work: `venturi/` (inside `sm64-AI-binds`).
Python: `python3 tools/venturi_cli.py ...` auto-re-execs into the project venv. Raw scripts need `/workspaces/sm64-combined/sm64-binds/python/.venv/bin/python`.
`CLAUDE.md` is a symlink to this file in both the root workspace and `sm64-AI-binds/`. Edit `AGENTS.md` only (keep `/workspaces/sm64-combined/AGENTS.md` and `/workspaces/sm64-combined/sm64-AI-binds/AGENTS.md` byte-identical; `doctor` checks sync).

## Hard Bans (Zero Exceptions)

1. **NEVER write new searchers or standalone Rust crates.** No beam searches, hill climbers, genetic algorithms, MAP-Elites, custom evolutionary loops, annealers, ad-hoc penalty-function searchers, or `repair`/`stitch`/`reroll` crates. `venturi` (`atlas_search`) — plus our shared GPU mini-Venturi / Bidirectional Hourglass for simplified-physics GPU sweeps — are the ONLY search engines. **Only exception:** `O(1)` analytic input generators and analytic/inverse objectives (which are effectively small atlases/directives — plug them directly into Venturi / GPU mini-Venturi alongside better buckets/lenses, never wrap them in custom evolutionary or beam loops). When a search stalls, fix the **buckets/lenses, atlas, directives, or RNG targets** — not the search algorithm.
2. **NEVER call `./target/release/atlas_search` directly.** Always use `python3 tools/venturi_cli.py run ...` (it auto-rebuilds stale binaries, auto-links the RTX GPU sidecar `:18099`, validates the atlas, fixes cross-ROM `--guide-rom`, guards disk space, writes exact PID files + reproducible `cmd.txt`, Frame-0 verifies exports, and auto-archives verified wins to `gdrive:sm64_rclone/`). Built-in guard: `atlas_search` / `atlas_audit` **exit with code 3** (`ERROR: ... is STALE`) when `engine/src` is newer than the binary. Fix with `doctor --fix`, never `VENTURI_ALLOW_STALE=1`.
3. **NEVER run >15 minutes blind.** First run a 5–15 min bounded test (`venturi_cli.py run` refuses >15 min without `--allow-long`). If it shows `best=-`, 0f saved, or **`lens_bloat`** in `diagnose`, **STOP and diagnose** (`diagnose`, `inspect --objects`, `diff`, `audit-atlas`). Never re-run the same failing command for hours hoping it magically works.
4. **NEVER "work around" a panic or crash in `venturi`.** First run `python3 tools/venturi_cli.py doctor --fix` (stale binaries cause fake bugs). If it still panics on a fresh binary, fix the bug in Rust and add a unit test. Never edit/merge tracked Rust files in the main workspace while `ps -C atlas_search` is running (use an isolated git worktree + `CARGO_PROFILE_DEV_DEBUG=0 CARGO_PROFILE_TEST_DEBUG=0` for `cargo test`).
5. **NEVER claim a timesave without Frame-0 `first_hit` verification.** Every reported `.m64` MUST pass `python3 tools/venturi_cli.py verify FILE --rom <jp|us> --expect-stars N` (add `--expect-grand-star` for full 120★/16★ runs). **Compare `first_hit@frame` (NEVER file length / trailing frames!)** — trimming a trailing frame after Grand Star (`trailing=0f` vs `1f`) is NOT a timesave! Zero RAM edits in results (RAM pokes are for diagnosis only).
6. **Real N64 Mupen64Plus & Deterministic VI Verification Rules:** When verifying on real `libmupen64plus`:
   - Mupen64Plus polls the controller **1 extra neutral frame on boot (`+1f`)** compared to Mupen64-rr / TASVideos (`7310M`), so distribute BOTH canonical Mupen64-rr (`.m64`) and `+1f` neutral-boot (`-mupen64plus.m64`, `0x18 += 1`, `0x0c += 2`) files when needed.
   - Always test against a **fresh blank EEPROM `HOME`** (a pre-existing `.eep` file makes `save_bits` count stars from an old save!), and give `M64_QUIT_AT` `>= 200f` margin past `M64_SAVE_AT` so async `.st` gzip flushes completely.
   - **`vi-score` is 100% deterministic (`RandomizeInterrupt=False`, HLE RSP + null GFX = main-CPU lag only):** never claim a VI win without `"deterministic": true` and exact per-visit deltas. Because unedited visits have `0` variance, **composite-batch 4–5 independent visits into one trace** (`5×` faster!). Never camera-edit snow courses (`SL`/`CCM` burn RNG via `envfx_snow.c`, and camera yaw only shifts `±67` calls).
7. **NEVER commit ROMs (`*.z64`, `*.v64`, `*.n64`), `*.m64`, `*.key`, `.claude/`, or touch legacy `objective-rrt/` or `objective-scattershot/` lockfiles.** Never use `pkill -f` / `pgrep -f` (always kill by PID from `search.pid`).
8. **NEVER blindly delete verified wins or reusable `run/` archives.** We have **30 TiB** on Google Drive (`gdrive:sm64_rclone/`) and the indexed **Full-Game Replay DAG** (`runs/gpu_gates/dag_{jp,us}.sqlite` + per-visit `.pack` chunks). Ingest verified wins with `venturi_cli.py gpu db-ingest -- ingest ...` + `gpu dag -- bootstrap --rom <rom>` and offload big archives via `venturi_cli.py archive push <dir> --delete-local` or `archive offload-old` (only deletes locally after remote size verification).
9. **Don't waste compute or model quota on redundant subagent/process sprawl.** Prefer **one focused agent launching one focused search at `--threads 16`** over spawning many competing processes or burning subagent model calls on idle orchestration (use cheaper student/external CLI helpers if parallel non-search work is truly needed, never `self` spam).
10. **Core Engine vs. Marketplace Guardrail (rules: `venturi/docs/CORE_VS_MARKETPLACE.md`).**
   - **Marketplace** (`engine/atlases/`, `engine/funnels/`, `objectives/`, `scattershot/`): move fast. Telemetry culls what doesn't work.
   - **Core engine** (`engine/src/{archive,search,ga,speed,validate,directive_bandit,funnel,sampling,m64}.rs`): no SM64 knowledge. Put it on a Lens or `Objective` trait, or in the atlas.
   - Never assume that progress is monotone (drops, throws and clips are valid) or that near means reachable.
   - **Layer 1:** `engine/tests/core_purity.rs` counts the leaks still in core. Its ceilings only go down. CI runs it with the other unit tests.
   - **Layer 2:** after a core change, run `python3 tools/venturi_cli.py review-core` and answer its findings before merging.
   - Run `cargo test` locally with `-- --test-threads=4`, under `nice -n 15`.
   - `engine/src/bin/venturi_mini.rs` shows the whole method in one file. It is for reading and porting to other games. Real searches use `venturi_cli.py run`.

## The 5-Step Unattended Loop

1. **Preflight:**
   ```bash
   cd venturi
   python3 tools/venturi_cli.py doctor --fix      # rebuild stale bins, check GPU :18099, gdrive, AGENTS sync
   python3 tools/venturi_cli.py status            # incumbent .m64s, live PIDs (never kill others'), GPU, gdrive
   ```
2. **Pick ONE concrete bottleneck** with a measured frame delta or known structural unlock (check `docs/SWARM_HANDOFF_FINAL.md`, `venturi_cli.py diff`, `venturi_cli.py status --visit V019`, and `venturi_cli.py gpu dag -- stats --rom jp`). Remember: `0f` delta vs `7310M` does NOT mean a star is optimal — check for novel routes/tech too.
3. **Diagnose BEFORE searching (2 min max — prevents 12-hour stalls!):**
   - **Inspect state & objects:** `venturi_cli.py inspect FILE --frames F1,F2 --objects --radius 5000`.
   - **Seed-wide divergence census (is this visit RNG-pinned?):** `venturi_cli.py seed-census FILE --rom <jp|us> --visit V081 [--seeds 512|all] [--gt-mods 0,-1|all64] [--out c.json --ingest-dag]` pokes every entry RNG (+`gt` deltas) at the visit entry, replays the movie's own inputs, and prints `PASS X/N`, the **Divergence-Point Pareto** (+ nearest changed `gObjectPool` culprit) and `NEXT:`. `--ingest-dag` stores passing `(rng_in, gt_mod64) -> (rng_out, gt_out)` edges + census rows in `dag_<rom>.sqlite` (reuses the visit chunk, 0 new `.pack` bytes). Diagnostic only, never a result.
   - **Audit Atlas + Critical Lens Telemetry (Mandatory):** `venturi_cli.py audit-atlas ATLAS REF.m64 --rom <jp|us>` (enforces ROM match, `0f` root fallthrough, `<= 1.0%` controllable loops, AND prints `CRITICAL LENS TELEMETRY` / `RNG LENS TELEMETRY`). Fix any `[DEAD]` or `[FLICKER]` lens in your target visit BEFORE launching search! Always use a ROM-matched full atlas (`engine/atlases/star120_jp.json` or `star120_us.json`), never throwaway micro-atlases.
   - **Zero-Tolerance Non-`Stage` Lens Bloat Guardrails (`v81–v84`, enforced in `engine/src/validate.rs` + `diagnose`):**
     * **Zero spatial/sector grids outside `Stage`:** `PhaseLens`, `Tech*`, `*Blj*`, `*HyperWalk*`, `Lens`, `Boss` MUST leave `grid_log2: 0`, `boss_grid_log2: 0`, `yaw_sectors: 0`, `sectors: 0` (the validator warns without `"allow_spatial_grid": true`).
     * **Wide `RngLens` (`span >= 800u`):** keep `rng_buckets * max(1, gt_mod) <= 24` (never `64v`/`128v`), collapse passing basins into a single Milestone Lane (`<= 16v`, never per-seed IDs!), and cover TTC horizontally (`ttc_speed: 2`).
     * **Course/Boss/NPC/Enemy/Gimmick Lenses:** MUST stay **100% silent** while unspawned/hidden (`action == 0`, e.g. `BBHGhostHuntBigBooFlight`), outside `max_dist`, in wrong `incomplete_course` / after `star` is collected, or on normal frames (`WDWPaintingHeight` uses `y_tiers` `<= 3v`, never raw height `25,925v`!). Never allow any non-`Stage` lens `> 24v` or `> 40%` of cells.
   - **RNG / GT Gates & Anti-Overfitting:**
     * **Anti-Overfitting Rule:** NEVER bake verbatim-reference `target_seeds` into in-course movement-discovery Lenses (it forces the search to reproduce the old reference!). Keep discovery Lenses **route-independent** (loaded object outcomes + `<= 16` lightweight diversity). Use verbatim-reference `S_pass` + inverse effective-RNG `Δc` strictly in **post-hoc stitching** (`gpu mitm`, `gpu stitch`) and the **Replay DAG** (`gpu dag`).
     * **Pre-painting entry RNG:** Course entry RNG is decided in the castle hub **before the painting** (`L6/L16/L26`, last controllable frame before fade particles burn RNG). In-level lenses cannot pin entry RNG; `--rng-targets` only drives `Rng::Toggle` and does NOT fill `RngLens.target_seeds`.
     * **0f Mid-Level RNG Manips & Class-C Absorption (`venturi_cli.py midlevel-0f`):** Entry pass rates look brutal (`0.39%–1.54%`) only because every RNG roll in a `1,500–2,700f` visit is multiplied together (`p_1 · p_2 · p_3`). Decomposing mid-level turns `x · y · z` into `x + y + z` (how we cracked TTC `TTC_SPEED_RANDOM` and erased US `HMC:100c`'s 2,048f `gt-1` gate with a single 1f stick micro-nudge `stick_-8_+0` at `f57,236`!). **Before** brute-forcing an entry needle or re-deriving a whole 100c course, run `venturi_cli.py midlevel-0f`:
       - **Measured perturbation hierarchy (`midlevel_0f_survey.json`):** `stick1` (1f `±1..±8` stick micro-nudges, `70%+` preservation) & `wiggle2` (2f zero-net-impulse stick wiggles — #1 mid-level RNG lever on non-snow courses where `A/B/Z/C` yield 0 shifts!), `cam` (1f `C/R` taps — #1 extra lever in snow zones `CCM`/`SL` via `envfx_snow.c`, always `cf`-checked), `btn` (`A/B/Z`, e.g. `BitFS` `Z`).
       - Use `midlevel-0f mine` → `midlevel-0f solve` (1/2-site MITM + live WASM verify) to hit mid-level passing basins, or `midlevel-0f absorb --ref REF.m64 --at F_DIV --offset DGT` to absorb a single divergence (Bomp knockback, `gt` drift, coin scatter) in-place at `0f` cost!
     * **Exact `gt` moduli (do NOT assume `mod 64` everywhere!):** `61/71` post-VCutM visits survive `gt-1` at `0f`; `HMC:100c` and `THI:100c` absorb `gt-1` in-place at `0f` (Class-C absorbers); true remaining periods are `LLL_1..5` (`mod 8`), `LLL:100c`/`JRB:100c` (`mod 2`), `THI:100c` (`mod 4`), and ONLY `SL:100c` is `mod 64`.
     * **Camera Selection Flags (`cf`):** Always check `cf & 4` (`0x0` vs `0x4` Mario/Lakitu mode; transient bit-0 `0x5` vs `0x4` inside a level resets on exit!). Keep **Console/VI-Safe (`cf & 4 == 4`)** and **Input-Frame (`cf=0x0` pause-skip)** tracks strictly separate; close `cf=0x0` chains cleanly with `tools/jp_port/port_cf0_lockstep.py` or `tools/convert_camera_mode.py` (`cam_buttons="preserve"` + `_is_swimming`).
     * **Verified Non-Playable ROM / Geometry Floors (DO NOT Re-Chase!):**
       - **JP ROM floors:** `V099 BitS+B3` (`+20f` = `+6f` BLJ wall-kick KB + `+2f` pipe + `+12f` Bowser text), `V089 RR:S4` (`+23f` US-only OOB speed storage), `V086 RR:100c` (`+25f` = `+11f` 100c dance + `+14f` Toad dialog/dance), `V084 WDW:100c` (`+11f` dance), `V036 CotMC` (`+80f` `!BUGFIX_DIALOG_TIME_STOP`), `V002..V006 CCM` (`~76f` dialog/Tuxie tax; `-30f` already banked), `V093 TTC:100c` (`+11f` dance + `5f` orange `"8"` + `mod 4` hub lock).
       - **US/JP forced gameplay waits:** `V019 BoB:100c` `41f` KB (Koopa-race-gated), `V012 WF` `17f` tower ledge climb (geometry-forced).
     * **Use the RTX 4080 GPU & Replay DAG first (Host-Only CUDA!):** `venturi_cli.py gpu {mitm,midlevel,reorg,stitch,db-solve,dag}` runs CUDA/Triton directly on host (inside `bwrap` sandboxes CUDA is absent — use `:18099` sidecar via `atlas_search` or CPU WASM `mine_0f_span.py`, and pass `RUSTC_WRAPPER= CARGO_BUILD_RUSTC_WRAPPER=` for worktree `cargo` builds). When rebuilding the DAG after `master_live` updates, run `rm -rf runs/gpu_gates/dag_<rom>.sqlite* runs/gpu_gates/packs/<rom> && mkdir -p runs/gpu_gates/packs/<rom>` (including `-wal`/`-shm`!) before `gpu dag -- bootstrap` and pass `--json ... --movie ... --loose` to `update-vi`.
4. **Run a SHORT bounded search (5–15 min, `--threads 16` when solo):**
   ```bash
   python3 tools/venturi_cli.py run engine/atlases/<atlas>.json 10 \
     --rom jp --threads 16 --seed <prefix.m64> --out runs/<name> \
     --trial-from <prefix_len> --trial-goal stars:<N>@6.1 \
     --expect-stars <N> -- --guide-m64 <ref.m64> --guide-from <A> --guide-to <B> --max-save-mb 256
   ```
   - Everything after the bare `--` goes verbatim to `atlas_search`. `--guide-from/--guide-to` are **guide-movie frames** (from `status --visit`), not JP frames.
   - **`atlas_search` freewheels unlimited (`v85`):** Once a branch re-locks onto the guide, it cascades past old `320f`/`900f`/zone-entry caps straight through downstream visits up to `--trial-goal` / `--speed-to` / Grand Star in **one hop** (so always set `--trial-goal` accurately to stop right at segment endpoints!).
   - Search parameters are **native CLI flags, never env vars**: `--trial-from`, `--trial-goal` (`stars:N[@L.A][+COURSE:BIT]|keys:K[@L.A]|zone:L.A|ddd|grandstar|ending|credits`), `--speed-from` (with `--load-m64`), `--rng-targets`; after `--`: `--speed-to`, `--corridor`, `--select`, `--ga-target`, `--prop`, `--speed-explore`, `--only-kinds`, `--no-auto-speed`, `--max-save-mb`, `--grid-add`, `--params`. `venturi_cli.py run` auto-links RTX GPU `:18099` (`--no-gpu` to disable) and strips unknown `OSS_*`/`OBRRT_*` env vars.
   - **Bowser 3:** Always use `--trial-goal grandstar` (NEVER `ending`).
   - **In-place vs corridor-off vs micro-stage `--seed`:**
     * Tight `--load-m64 --corridor 800` only polishes the *existing* line and traps new routes inside the old corridor!
     * For alternate lines (e.g., earlier boss hit / skip), use **`--load-m64 ... -- --corridor off --speed-explore 0.5`**.
     * For structurally different routes (e.g. cross-ROM US-guided strat or new climb), truncate a clean seed right at the branch frame and use **`--seed <prefix.m64>` (NO `--load-m64`)** + `--guide-m64`, chaining short micro-stages instead of grinding blind corridors!
   - **`--trial-goal` uses 1-based `COURSE:BIT` (NEVER hex masks!):** `1..6` for normal stars, `7` for 100c (e.g., `stars:94+SL:7` NOT `SL:0x40`; for 2-star visits specify BOTH bits like `stars:23+BOB:2+BOB:7`!). Omit `@L.A` when the star grab is a `STAR_DANCE_EXIT` busy frame. Add `--dry-run` first to verify flags.
   *(Pass `--allow-long` ONLY after a 10–15 min run proves active progress and clean `diagnose` lens telemetry.)*
5. **Diagnose, Verify, Ingest into DAG, or Pivot:**
   - **First, always:** `python3 tools/venturi_cli.py diagnose runs/<name>` (exits 0 OK, 1 WARN, 2 FAIL). It checks: false goals, regressions vs `--load-m64`, **`cf_flip`** (`camera_selection_flags` mismatch), **live `lenses (name:cells/hits/vals)` telemetry & `lens_bloat`** (`PhaseLens > 16v`, `RngLens > 24v`, single lens `> 40%` cells), `rng_lens_zero_hits`, broken directives, bandit hijack, stalled stages, low guide adherence, and prints exact `NEXT:` commands.
   - **Progress:** Frame-0 verify (`venturi_cli.py verify`), ingest into Segment DB + Full-Game Replay DAG (`venturi_cli.py gpu db-ingest -- ingest --rom <rom> --m64 <export> && venturi_cli.py gpu dag -- bootstrap --rom <rom>`), re-solve global routing (`venturi_cli.py gpu db-solve -- --rom <rom>`), and sync to Drive (`venturi_cli.py archive sync-db`).
   - **Stalled (`best=-`, 0f saved, or `lens_bloat`):** Fix the **Lens bloat / dead Lens / directive / micro-stage seed / RNG target** and re-test. Do NOT loop passively.

## Essential Commands Cheat Sheet

The old ungrouped names (`seed-census`, `export`, `autosplice`, `vi-score`, ...) still work.

| Task | Command (from `sm64-AI-binds/venturi`) |
|---|---|
| Health check, rebuild stale bins, GPU & Drive check | `python3 tools/venturi_cli.py doctor --fix` |
| Orientation: incumbents, PIDs, GPU, Drive, visit frames | `python3 tools/venturi_cli.py status [--visit V019]` |
| Safe search launch (auto-GPU, auto-verify, auto-archive) | `python3 tools/venturi_cli.py run <atlas> 10 --threads 16 --out runs/<x> [--trial-from F --trial-goal ...] [--dry-run] -- <flags>` |
| Post-mortem (goals, `cf_flip`, `lens_bloat`, directives) | `python3 tools/venturi_cli.py diagnose runs/<x>` |
| Frame-0 verify (zero RAM edits) | `python3 tools/venturi_cli.py verify <file.m64> --rom <jp\|us> --expect-stars 120 --expect-grand-star` |
| Inspect Mario + live objects | `python3 tools/venturi_cli.py inspect <file.m64> --frames F1,F2 --objects --radius 5000` |
| Find exact divergence frame | `python3 tools/venturi_cli.py diff <a.m64> <b.m64> --rom <jp\|us>` |
| Audit atlas loops, `[DEAD]`/`[FLICKER]` lens telemetry | `python3 tools/venturi_cli.py audit-atlas <atlas.json> <ref.m64> --rom <jp\|us>` |
| Test RNG / GT invariance | `python3 tools/venturi_cli.py gate invariance <file.m64> --at <frame> --trials 20 --mode both` |
| Seed-wide pass/divergence census (+ DAG edges) | `python3 tools/venturi_cli.py gate census <file.m64> --rom <jp\|us> --visit V081 --seeds all --gt-mods 0,-1 --out c.json --ingest-dag` |
| 0f mid-level RNG manip & Class-C absorber (`mine`/`solve`/`absorb`) | `python3 tools/venturi_cli.py gate midlevel-0f <mine\|solve\|absorb> ...` (`tools/midlevel_0f.py`, `--help`) |
| Export best cell from run dir | `python3 tools/venturi_cli.py m64 export runs/<x>/run --stars <N> --out <out.m64>` |
| `cf=0x0` bulk-freewheel lockstep porter (`9,566 fps`) | `/workspaces/sm64-combined/sm64-binds/python/.venv/bin/python tools/jp_port/port_cf0_lockstep.py --help` |
| Bidirectional camera-mode converter (`cf=0x0` ↔ `cf=0x4`) | `python3 tools/venturi_cli.py m64 convert-cam -- --help` (`tools/convert_camera_mode.py`) |
| RTX GPU status / start `:18099` sidecar | `python3 tools/venturi_cli.py gpu status` / `gpu start` |
| GPU gate tools (`mitm`, `midlevel`, `reorg`, `stitch`) | `python3 tools/venturi_cli.py gpu <mitm\|midlevel\|reorg\|stitch\|db-solve> -- --help` |
| Full-Game Replay DAG (`bootstrap`, `query`, `reconstruct`, `stats`) | `python3 tools/venturi_cli.py gpu dag -- <stats\|bootstrap\|query\|reconstruct> --rom <jp\|us>` |
| Cloud Drive (`gdrive:sm64_rclone/{hashmaps,replays}`) | `python3 tools/venturi_cli.py archive <status\|sync-db\|push\|pull\|offload-old>` |
| Movie files (cut, fix header, export, phases, viewer link, camera mode) | `python3 tools/venturi_cli.py m64 <slice\|fix-header\|export\|phases\|viewer-url\|convert-cam> ...` |
| Join segments | `python3 tools/venturi_cli.py splice <handoff\|rephase\|auto\|bench> ...` |
| RNG / GT gates | `python3 tools/venturi_cli.py gate <invariance\|rng-budget\|census\|map\|plan-route\|midlevel-0f> ...` |
| Real-N64 VI time | `python3 tools/venturi_cli.py vi <score\|bench\|self-test\|proxy\|lag-post> ...` |
| Review a core engine change (Layer 2) | `python3 tools/venturi_cli.py review-core [base] [--staged\|--working] [--dry-run]` |
| Run the core checks before every push | `python3 tools/venturi_cli.py install-hooks` |
| One-command viewer + README publish (Frame-0 verify, `+1f` twins, VI cache, `runs_manifest.json`, pair deltas, README 2D table, npm test/build, commit) | `python3 tools/venturi_cli.py publish [--us-frames P --us-vi P --jp-frames P --jp-vi P] [--dry-run] [--no-build] [--no-push]` |

## Deep Guides & Skills (Read the Relevant One Before Deep Work)

- Entry point: `sm64-AI-binds/.agents/skills/venturi-framework-intuition/SKILL.md` (or `.agents/skills/oss2-framework-intuition/SKILL.md`)
- Atlas / Lenses / Directives: `venturi-atlas-design`, `venturi-lenses-bucketing`, `venturi-directives-eta`
- Stitching / Reordering / RNG / GPU: `venturi-stitching-reordering`, `venturi-gpu-tooling`, `venturi-replay-analysis`, `sm64-engine-physics-jp-us`
- Human tutorial, telemetry triage & current state: `docs/TELEMETRY_PLAYBOOK.md`, `docs/HUMAN_TUTORIAL.md`, `docs/FRAMEWORK_OVERVIEW.md`, `docs/SWARM_HANDOFF_FINAL.md`
