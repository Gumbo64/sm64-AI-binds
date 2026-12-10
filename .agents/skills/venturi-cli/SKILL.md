---
name: venturi-cli
description: Complete operator manual for `tools/venturi_cli.py` — the single turnkey CLI for running, diagnosing, verifying, inspecting, diffing, auditing, and splicing SM64 120-star TAS replays in Venturi. Activate whenever running `atlas_search`, debugging a stalled run, verifying a `.m64` from Frame 0, inspecting Mario/object state, auditing atlases, or launching sandboxed multi-agent workers.
---

# `venturi_cli.py` — Turnkey Venturi Operator Manual

`tools/venturi_cli.py` is the **only sanctioned entrypoint** for running Venturi searches and auditing `.m64` replays. Never invoke `./target/release/atlas_search` directly (`venturi_cli.py run` enforces binary freshness, atlas validation, disk guards, cross-ROM `--guide-rom`, reproducible `cmd.txt`, exact `search.pid`, no-regression checks, and automatic Frame-0 verification).

Working directory for all commands:
```sh
cd /workspaces/sm64-combined/sm64-AI-binds/venturi
```
`python3 tools/venturi_cli.py ...` auto-re-execs into the project virtualenv (`sm64-binds/python/.venv/bin/python`).

---

## 1. The 5-Step Standard Loop

```sh
# 1. Preflight health check (rebuilds stale Rust binaries, checks ROMs, disk, GPU sidecar)
python3 tools/venturi_cli.py doctor --fix

# 2. Orient on current incumbents, live searches, and visit frame ranges
python3 tools/venturi_cli.py status
python3 tools/venturi_cli.py status --visit V019

# 3. Diagnose BEFORE searching (audit atlas for loops/fallthrough, inspect objects)
python3 tools/venturi_cli.py audit-atlas engine/atlases/<atlas>.json <ref.m64>
python3 tools/venturi_cli.py inspect <file.m64> --frames F1,F2 --objects --radius 5000

# 4. Run a bounded 5–15 min search (dry-run first to inspect the exact command)
python3 tools/venturi_cli.py run engine/atlases/<atlas>.json 10 \
  --rom jp --threads 2 --out runs/<name> --dry-run \
  --load-m64 <incumbent.m64> --speed-from F1 --trial-from F1 \
  --trial-goal stars:<N>+<COURSE>:<BIT> \
  -- --speed-to F2 --corridor 800 --max-save-mb 256

# 5. Post-mortem FIRST, then independent Frame-0 verify
python3 tools/venturi_cli.py diagnose runs/<name>
python3 tools/venturi_cli.py verify runs/<name>/best.m64 --rom jp --expect-stars <N>
```

---

## 2. All 18 Subcommands (Quick Reference)

| Command | Purpose | Key Usage |
|---|---|---|
| `doctor` | Preflight check (binary freshness, disk, ROMs, zombie PIDs, GPU `:18099`) | `venturi_cli.py doctor --fix` |
| `status` | Incumbent `.m64`s, live `atlas_search` PIDs, visit frame lookup | `venturi_cli.py status [--visit V019]` |
| `run` | Safe `atlas_search` launcher (lints atlas, guards disk, auto-verifies) | `venturi_cli.py run <atlas> <mins> --out runs/<x> [flags] -- [passthrough]` |
| `diagnose` | Automated post-mortem (`0`=OK, `1`=WARN, `2`=FAIL) + `NEXT:` recipe | `venturi_cli.py diagnose runs/<x>` |
| `verify` | Power-on Frame-0 replay check (ZERO RAM edits, canonical `0x400` header) | `venturi_cli.py verify <f.m64> --rom jp --expect-stars 120 --expect-grand-star` |
| `inspect` | Dump Mario state (`pos/vel/yaw/action/rng/gt/coins/stars`) + live objects | `venturi_cli.py inspect <f.m64> --frames F1,F2 --objects --radius 5000` |
| `diff` | First divergence frame between two `.m64`s (works cross-ROM US vs JP) | `venturi_cli.py diff <a.m64> <b.m64> --rom jp` |
| `audit-atlas` | Replay a reference `.m64` through `atlas_audit` (bucket loops, fallthrough) | `venturi_cli.py audit-atlas <atlas.json> <ref.m64>` |
| `invariance` | Perturb RNG and/or `gGlobalTimer` at `--at` to test downstream stability | `venturi_cli.py invariance <f.m64> --at <F> --trials 20 --mode both` |
| `export` | Export best cell from a run archive as a Frame-0 `.m64` and verify it | `venturi_cli.py export runs/<x>/run --stars <N> --out <out.m64>` |
| `phases` | Per-visit phase breakdown (`exit / hub / sel / gp`) + selector-pad audit | `venturi_cli.py phases <f.m64> --rom jp` |
| `handoff` | Check join signatures and verify donor continuation through next star | `venturi_cli.py handoff <prefix.m64> <donor.m64>` |
| `rng-budget` | Compute forward `gRandomSeed16` call deficit between two checkpoints | `venturi_cli.py rng-budget <a.m64> <b.m64>` |
| `slice` | Truncate `.m64` to first `N` inputs with canonical header (`--seed`) | `venturi_cli.py slice <in.m64> <N> <out.m64>` |
| `rephase` | Apply input edits and rebalance neutral JP act-select pads | `venturi_cli.py rephase ...` |
| `fix-header` | Rewrite `0x400`-byte `.m64` header for JP or US (inputs untouched) | `venturi_cli.py fix-header <f.m64> --rom jp` |
| `plan-route` | Nested SCC Condensation DAG + reachable mod-64 phase shifts & reorderings | `venturi_cli.py plan-route ...` |
| `viewer-url` | Print a live `sm64-viewer` playback URL for a `.m64` | `venturi_cli.py viewer-url <f.m64>` |

Run `python3 tools/venturi_cli.py <command> --help` for full flag details.

---

## 3. Flag Placement & Search Modes (`venturi_cli.py run`)

### Critical Rule: BEFORE `--` vs AFTER `--`
- **BEFORE `--` (`venturi_cli.py run` wrapper flags):**
  - `--rom jp|us`, `--threads N`, `--rng-seed N`, `--out runs/<name>`, `--allow-long` (required for `>15` min), `--dry-run`
  - `--seed <prefix.m64>` OR `--load-m64 <incumbent.m64>`
  - `--trial-from <F>`, `--trial-goal <GOAL>`, `--speed-from <F>`, `--expect-stars <N>`, `--expect-grand-star`, `--rng-targets <csv>`
- **AFTER `--` (passed verbatim to `atlas_search`):**
  - `--guide-m64 <ref.m64>`, `--guide-from <A>`, `--guide-to <B>` *(guide-movie frames, NOT target JP frames; `--guide-rom` is auto-detected!)*
  - `--speed-to <F>`, `--corridor <U>`, `--select <mode>`, `--ga-target <N>`, `--prop <frac>`, `--speed-explore <frac>`, `--only-kinds <csv>`, `--no-auto-speed`, `--max-save-mb 256`, `--grid-add <N>`, `--params <k=v>`
- **Zero env-var sprawl:** `venturi_cli.py run` **strips** inherited `OSS_*` / `OBRRT_*` env vars (only `OSS_ROM`, `RAYON_NUM_THREADS`, `OSS_GPU_SIDECAR` pass). Never configure searches via env vars.

### Two Distinct Search Modes (Never Confuse Them)

1. **Mode 1 — Cold Discovery / Segment Search (`--seed`):**
   Use when solving an unsolved segment or testing a brand-new route from a prefix:
   ```sh
   python3 tools/venturi_cli.py run engine/atlases/<atlas>.json 10 \
     --rom jp --threads 2 --seed <prefix.m64> --out runs/<name> \
     --trial-from <prefix_len> --trial-goal stars:<N>@6.1 --expect-stars <N> \
     -- --guide-m64 <ref.m64> --guide-from <A> --guide-to <B> --max-save-mb 256
   ```
2. **Mode 2 — In-Place Surgical Speedup (`--load-m64`):**
   Use when a visit **already works** in the incumbent and you want to shave frames cleanly without re-discovering the visit:
   ```sh
   python3 tools/venturi_cli.py run runs/<name>/atlas_poi.json 8 \
     --rom jp --threads 2 --load-m64 <master.m64> --out runs/<name> \
     --speed-from <F1> --trial-from <F1> --trial-goal stars:<N>+<COURSE>:<BIT> \
     -- --speed-to <F2> --corridor 800 --max-save-mb 256
   ```
   - `run` replays `--load-m64` as the baseline and **FAILS** any export that regresses (fewer stars, lost Grand Star, or slower).
   - Use `stars:<N>+<COURSE>:<BIT>` (omitting `@L.A`) when the star grab lands on a `STAR_DANCE_EXIT` busy frame, or `@6.1`/`@6.2`/`@6.3` when optimizing all the way through castle landing (avoiding the `ACT_FALL_AFTER_STAR_GRAB` `0x1904` airborne-touch illusion!).

### `--trial-goal` Syntax
- `stars:N` · `stars:N@L.A` · `stars:N+COURSE:BIT` · `stars:N@L.A+COURSE:BIT`
- `keys:K[@L.A]` · `zone:L.A` · `ddd` · `ending` · `credits`

---

## 4. Hard Verification & Anti-Failure Guardrails

1. **Stale binary guard (exit code `3`):** `atlas_search` / `atlas_audit` refuse to run if `engine/src` is newer than `target/release/`. Always fix with `venturi_cli.py doctor --fix` — never `VENTURI_ALLOW_STALE=1`.
2. **ROM-matched atlas & default `audit-atlas` gates:** `venturi_cli.py run` rejects any atlas whose `"version"` (`"jp"`/`"us"`) mismatches `--rom`. `venturi_cli.py audit-atlas` enforces `rom_match`, `max_root_frames=0`, and `max_loop_pct=1.0` **by default** (no silent `RESULT PASS` on looping atlases). Always use `engine/atlases/star120_us.json` for US and `engine/atlases/star120_jp.json` for JP; if using a focused sub-atlas, window-audit it first with `--from F1 --to F2`.
3. **Never run `> 15 min` blind:** Always start with a `5–15 min` run. If `diagnose` shows `best=-` or `0f saved`, **STOP and diagnose** (`inspect --objects`, `diff`, `audit-atlas`) — fix the atlas, lens, directive, or RNG target instead of re-running blindly.
4. **Every claimed timesave MUST pass Frame-0 verification:** `venturi_cli.py verify <file.m64> --rom jp --expect-stars 120 --expect-grand-star` (`RESULT PASS`, zero RAM edits).
5. **Keep `> 20 GB` disk free:** Always pass `--max-save-mb 256` and prune temporary `runs/<x>/run/` binary archive directories once winning `.m64`s are exported.
6. **Never use `pkill -f` / `pgrep -f`:** Always kill only your own search PID from `runs/<x>/search.pid`.

---

## 5. Using `venturi-cli` Inside Sandboxed Multi-Agent Workers (Codex / Claude / DeepSeek)

This `SKILL.md` is the **universal CLI layer** shared by humans, coordinator agents, and sandboxed workers alike.

When launching isolated swarm workers (`tools/codex_sandbox_worker.sh`, `tools/claude_sandbox_worker.sh`, `tools/ds_sandbox_worker.sh`, `tools/async_slot_pool.py`), the worker harness wraps a thin **runtime isolation layer** around this skill:
- **`bwrap` filesystem sandbox:** The repo is mounted **read-only** (`--ro-bind / /`); workers write ONLY to `runs/ds_swarm/<worker_id>/` and `runs/ds_swarm/shared_notes/` (or an isolated `--worktree` branch for Rust/atlas diffs).
- **Soft check-in watchdog:** Workers watch `.soft_checkin`, wrap up cleanly, and emit `HANDOFF.md` / `REPORT.md`.
- **Upstreaming protocol:** Workers never mutate `master_live_120star_jp.m64` or canonical `engine/atlases/` directly — they report Frame-0 verified `.m64`s, validated `ATLAS_CHANGE:` diffs, and `ALGO_PROPOSAL:` specs for coordinator verification and merge.


---

## 6. 0f Mid-Level RNG Manip & Class-C Absorption (`venturi_cli.py midlevel-0f`)

Use `venturi_cli.py midlevel-0f` (`tools/midlevel_0f.py`) whenever a spliced visit fails on a mid-level RNG/timer divergence (small Bomp push, coin scatter, `gt-1` drift, TTC random, `WDW:100c`) before throwing away the reference route:

- `venturi_cli.py midlevel-0f mine FILE --rom <jp|us> --from F0 --to F1 [--eval-at F2] [--modes stick1,wiggle2,cam] --out bank.json`
- `venturi_cli.py midlevel-0f solve --bank bank.json --target-rng 0xHEX[,...] [--target-json basin.json] --out fixed.m64`
- `venturi_cli.py midlevel-0f absorb BROKEN.m64 --ref REF.m64 --rom <jp|us> --at F_DIV --offset DGT [--window 100 --check-to F_END] --out fixed.m64`

Every exported `.m64` preserves the canonical `0x400` header, enforces `camera_selection_flags` (`cf & 4`) safety by default, uses zero RAM edits, and must still pass Frame-0 `venturi_cli.py verify`.
