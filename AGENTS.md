# Agent & Unattended Run Guardrails (`sm64-combined`)

Read this BEFORE running any command, launching any search, or editing any file.
Working directory for all OSS2 work: `/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2`.
Python: `python3 tools/oss2_cli.py ...` auto-re-execs into the project venv. Raw scripts need `/workspaces/sm64-combined/sm64-binds/python/.venv/bin/python`.
`CLAUDE.md` is a symlink to this file. Edit `AGENTS.md` only (and copy it to `sm64-AI-binds/AGENTS.md`).

## Hard Bans (Zero Exceptions)

1. **NEVER write new searchers or standalone Rust crates.** No beam searches, hill climbers, genetic algorithms, annealers, or `repair`/`stitch`/`reroll` crates. `oss2` (`atlas_search`) is the ONLY search engine. When a search stalls, fix the **atlas, facets, directives, or RNG targets** — not the search program.
2. **NEVER call `./target/release/atlas_search` directly.** Always use `python3 tools/oss2_cli.py run ...` (it auto-rebuilds stale binaries, validates the atlas, fixes cross-ROM `--guide-rom`, guards disk space, writes exact PID files + a reproducible `cmd.txt`, and Frame-0 verifies the export). Recipes in `atlas_search --help` and older docs that call the binary directly are for reading flags only. Built-in guard: `atlas_search` / `atlas_audit` **exit with code 3** (`ERROR: ... is STALE`) when `oss2/src` is newer than the binary. Fix it with `doctor --fix`, never `OSS2_ALLOW_STALE=1`.
3. **NEVER run >15 minutes blind.** First run a 5–15 min bounded test (`oss2_cli.py run` refuses >15 min without `--allow-long`). If it shows `best=-` or 0 frames saved, **STOP and diagnose** (`inspect --objects`, `diff`, `audit-atlas`). Never re-run the same failing command for 1–2 hours hoping it magically works.
4. **NEVER "work around" a panic or crash in `oss2`.** First run `python3 tools/oss2_cli.py doctor --fix` (stale binaries cause fake bugs). If it still panics on a fresh binary, fix the bug in Rust and add a unit test.
5. **NEVER claim a timesave without Frame-0 verification.** Every reported `.m64` MUST pass `python3 tools/oss2_cli.py verify FILE --rom jp --expect-stars N` (add `--expect-grand-star` for full 120★/16★ runs). Zero RAM edits in results (RAM pokes are for diagnosis only).
6. **NEVER commit ROMs (`*.z64`, `*.v64`, `*.n64`), `*.key`, `.claude/`, or touch legacy `objective-rrt/` or `objective-scattershot/` lockfiles.** Never use `pkill -f` / `pgrep -f` (always kill by PID from `search.pid`).

## The 5-Step Unattended Loop

1. **Preflight:**
   ```bash
   cd /workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2
   python3 tools/oss2_cli.py doctor --fix
   python3 tools/oss2_cli.py status            # incumbent .m64s + live search PIDs (never kill others' PIDs)
   ```
2. **Pick ONE concrete bottleneck** with a measured frame delta (don't guess; check `docs/SWARM_HANDOFF_FINAL.md`, `oss2_cli.py diff`, and `oss2_cli.py status --visit V019` for a visit's US frame range, axis and notes).
3. **Diagnose BEFORE searching (2 min max):**
   - Check why a star/object/RNG fails with `oss2_cli.py inspect FILE --frames F1,F2 --objects --radius 5000`.
   - Check atlas health with `oss2_cli.py audit-atlas ATLAS REF.m64`.
   - If the visit is RNG-pinned (100-coin visits, e.g. BoB `0x89a8`, HMC `0x6c64`): course entry RNG is decided in the castle hub **before the painting**, so set `target_seeds` on a **pre-painting (level 6/16/26) `RngLens`** in the atlas JSON. In-level lenses cannot pin entry RNG. `--rng-targets` only drives the `Rng::Toggle` directive and does NOT fill RngLens `target_seeds`. Or use `tools/gpu_matrix/` + `tools/tas120_explore/rng_toggles/` (start GPU sidecar `:18099` if needed).
4. **Run a SHORT bounded search (5–15 min):**
   ```bash
   python3 tools/oss2_cli.py run oss2/atlases/<atlas>.json 10 \
     --rom jp --threads 4 --seed <prefix.m64> --out runs/<name> \
     --trial-from <prefix_len> --trial-goal stars:<N>@6.1 \
     --expect-stars <N> -- --guide-m64 <ref.m64> --guide-from <A> --guide-to <B>
   ```
   - Everything after the bare `--` goes verbatim to `atlas_search`. `--guide-from/--guide-to` are **guide-movie frames** (US 7310M frames, from `status --visit`), not JP frames.
   - Search parameters are **native CLI flags, never env vars**: `--trial-from`, `--trial-goal` (`stars:N[@L.A][+COURSE:BIT]|keys:K[@L.A]|zone:L.A|ddd|ending|credits`), `--speed-from` (with `--load-m64`), `--rng-targets`; after `--`: `--speed-to`, `--corridor`, `--select`, `--ga-target`, `--prop`, `--speed-explore`, `--only-kinds`, `--no-auto-speed`, `--max-save-mb`, `--grid-add`, `--params` (full list: `atlas_search --help`). `oss2_cli.py run` **strips** inherited `OSS_*`/`OBRRT_*` env (only `OSS_ROM`, `OSS2_ALLOW_STALE`, `RAYON_NUM_THREADS`, `OSS_GPU_SIDECAR` pass) and `atlas_search` WARNs on any unknown `OSS_*` var. `--rng-seed N` is the search RNG seed; `--seed F.m64` is a prefix movie. Without `--trial-goal` a `--seed` search has no explicit finish line for the segment.
   - To speed up a visit that **already works** in the incumbent, optimize **in place** with `--load-m64 <master> --speed-from F1 --trial-from F1 --trial-goal stars:N+COURSE:BIT -- --speed-to F2 --corridor 800` (not `--seed` re-discovery!).
   - Use `stars:N+COURSE:BIT` (without `@L.A`) when the star grab is a `STAR_DANCE_EXIT` busy frame.
   - Add `--dry-run` first to see the exact env and command.
   *(Pass `--allow-long` ONLY after a 10–15 min run proves active progress.)*
5. **Verify or Pivot:**
   - **First, always:** `python3 tools/oss2_cli.py diagnose runs/<name>`. It exits 0 OK, 1 WARN, 2 FAIL. It flags: a false goal, a regression vs `--load-m64` (fewer stars, lost Grand Star, slower), `best=-`, 0f saved, broken directives, bandit hijack, stalled stages and low guide adherence. It also prints the exact `NEXT:` command. With `--load-m64`, `run` replays the incumbent itself and FAILS any export that regresses against it.
   - **Progress:** Verify from frame 0, measure exact delta vs incumbent, splice/export cleanly.
   - **Stalled (`best=-` or 0f saved):** Read the log (`ga tried/met`, `directives`, `milestones`) + `inspect --objects` on the best cell, fix the **atlas / facet / directive / seed**, and re-test. Do NOT loop passively.
   - **Upstream every real Atlas / Objective / Facet / Algorithm improvement:** Sandboxed workers MUST report `ATLAS_CHANGE:` (validated modified `atlas_*.json` in their worker dir) and `ALGO_PROPOSAL:` (concrete `ALGO_PROPOSAL.md` for any broken directive, missing facet, ETA bug, or search improvement) plus `FEEDBACK:` (missing CLI flags/whitelisted tools). The coordinator MUST merge verified atlas/facet/directive/algorithm improvements into the main repo (with unit tests + `doctor --fix`) so wins are permanently reproducible on future runs!

## Essential Commands Cheat Sheet

| Task | Command (from `sm64-AI-binds/objective-rrt-v2`) |
|---|---|
| Health check & rebuild stale bins | `python3 tools/oss2_cli.py doctor --fix` |
| Orientation: incumbents, live PIDs, visit frames | `python3 tools/oss2_cli.py status [--visit V019]` |
| Safe search launch + auto-verify | `python3 tools/oss2_cli.py run <atlas> 10 --out runs/<x> [--trial-from F --trial-goal stars:N@6.1] [--dry-run] -- <atlas_search flags>` |
| Frame-0 verify (zero RAM edits) | `python3 tools/oss2_cli.py verify <file.m64> --rom jp --expect-stars 120 --expect-grand-star` |
| Inspect Mario + live objects | `python3 tools/oss2_cli.py inspect <file.m64> --frames F1,F2 --objects --radius 5000` |
| Find exact divergence frame | `python3 tools/oss2_cli.py diff <a.m64> <b.m64> --rom jp` |
| Audit atlas loops & fallthrough | `python3 tools/oss2_cli.py audit-atlas <atlas.json> <ref.m64>` |
| Test RNG / GT invariance | `python3 tools/oss2_cli.py invariance <file.m64> --at <frame> --trials 20 --mode both` |
| Post-mortem of a run (do this first) | `python3 tools/oss2_cli.py diagnose runs/<x>` |
| Export best cell from run dir | `python3 tools/oss2_cli.py export runs/<x>/run --stars <N> --out <out.m64>` |

## Deep Guides & Skills (Read the Relevant One Before Deep Work)

- Entry point: `/workspaces/sm64-combined/.agents/skills/oss2-framework-intuition/SKILL.md`
- Atlas / Facets / Directives: `oss2-atlas-design`, `oss2-facets-bucketing`, `oss2-directives-eta`
- Stitching / Reordering / RNG: `oss2-stitching-reordering`, `oss2-gpu-tooling`, `oss2-replay-analysis`, `sm64-engine-physics-jp-us`
- Human tutorial & current state: `docs/HUMAN_TUTORIAL.md`, `docs/FRAMEWORK_OVERVIEW.md`, `docs/SWARM_HANDOFF_FINAL.md`
