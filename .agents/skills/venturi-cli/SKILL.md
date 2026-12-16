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

## 2. Command reference

The daily loop and six verb groups make up the 14 primary commands. Existing top-level spellings still work.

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
| `m64` | `slice`, `fix-header`, `export`, `phases`, `viewer-url`, `convert-cam` | `venturi_cli.py m64 slice in.m64 --count 100 --out prefix.m64` |
| `splice` | `handoff`, `rephase`, `auto`, `bench` | `venturi_cli.py splice handoff a.m64 b.m64 --at 100 --ref-at 105` |
| `gate` | `invariance`, `rng-budget`, `census`, `map`, `plan-route`, `midlevel-0f` | `venturi_cli.py gate census run.m64 --visit V081 --rom jp --seeds 512` |
| `vi` | `score`, `bench`, `self-test`, `proxy`, `lag-post` | `venturi_cli.py vi score --m64 run.m64 --rom us` |
| `gpu` | `status`, `start`, `mitm`, `midlevel`, `basins`, `reorg`, `screen`, `stitch`, `db-ingest`, `db-solve`, `dag` | `venturi_cli.py gpu dag -- stats --rom jp` |
| `archive` | `status`, `list`, `push`, `pull`, `sync-db`, `offload-old` | `venturi_cli.py archive status` |

### Maintenance

- `publish --dry-run` previews viewer updates.
- `review-core [base] --dry-run` lists core changes in `base..HEAD` (default `master`) and the four review checks. Use `--staged` for the index or `--working` for all tracked edits since HEAD. Without `--dry-run` a core diff goes to the local `claude` or `codex` CLI via stdin. `--reviewer` selects one explicitly. A pass returns 0, a block returns 1 and review errors return 2.
- `install-hooks --dry-run` previews the effective Git hook path and script. Omit `--dry-run` to install the pre-push hook. It runs the core purity test and reviews pushed commits. Linked worktrees normally share the same hook directory. Existing unmanaged hooks are protected.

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

## 6. 0f Mid-Level RNG Manip & Class-C Absorption (`venturi_cli.py gate midlevel-0f`)

Use `venturi_cli.py gate midlevel-0f` (`tools/midlevel_0f.py`) whenever a spliced visit fails on a mid-level RNG/timer divergence (small Bomp push, coin scatter, `gt-1` drift, TTC random, `WDW:100c`) before throwing away the reference route:

- `venturi_cli.py gate midlevel-0f mine FILE --rom <jp|us> --from F0 --to F1 [--eval-at F2] [--modes stick1,wiggle2,cam] --out bank.json`
- `venturi_cli.py gate midlevel-0f solve --bank bank.json --target-rng 0xHEX[,...] [--target-json basin.json] --out fixed.m64`
- `venturi_cli.py gate midlevel-0f absorb BROKEN.m64 --ref REF.m64 --rom <jp|us> --at F_DIV --offset DGT [--window 100 --check-to F_END] --out fixed.m64`

Every exported `.m64` preserves the canonical `0x400` header, enforces `camera_selection_flags` (`cf & 4`) safety by default, uses zero RAM edits, and must still pass Frame-0 `venturi_cli.py verify`.
