---
name: venturi-porting-new-game
description: Blueprint for porting or implementing the Objective-RRT v2 (Venturi) Atlas, Facet, Directive, Audit, and Stitching architecture on a brand-new game or simulator. Activate when adapting Venturi to another ROM, emulator, custom game engine, or deterministic physics simulator.
---

# Porting Venturi to a New Game or Simulator

Venturi's search engine (`venturi`: Atlas tree, bucketed Archive, Bandit/GA Directive runner, Speedup corridor, `atlas_audit`, and Portfolio DP stitcher) is **game-agnostic by design**. Only three thin layers are game-specific:
1. The **Simulator Adapter** (deterministic step + fast savestates + state reader),
2. The **Domain State & Facets** (minimal struct + spatial/progress/phase/RNG keys), and
3. The **Domain Directives & ETA** (small library of structured multi-frame controllers).

This guide gives the exact simulator contract, Day-0 bootstrap order, checklist, and anti-patterns so you can bring up a new game cleanly in days instead of months.

---

## 1. Minimal Simulator Contract

Before writing a single line of search code, make sure your simulator satisfies these **five hard requirements**:

### A. Bit-Exact Determinism
- `step(input) -> ()` must produce the **exact same state** on every replay from power-on (Frame 0) and from any saved snapshot.
- Ban non-deterministic host inputs (wall clock, thread scheduling, uninitialized memory, floating-point contraction mismatches across builds).
- **Smoke test**: replay 5,000 inputs twice from Frame 0, and once from a mid-run snapshot at frame 2,500; assert byte-identical RAM hash at frame 5,000.

### B. Ultra-Fast Mutable-RAM Savestates (`save` / `load`)
- Venturi performs **10,000–100,000+ simulated frames/sec per CPU thread** and restores savestates thousands of times per minute.
- **Snapshot ONLY mutable RAM** (exclude ROM, static assets, audio/video buffers, JIT caches). In SM64 WASM, mutable ranges are ~0.5–1.5 MB; compressing or delta-storing under a fixed `save_budget_mb` keeps RAM bounded while storing hundreds of frontier nodes.
- **Target latency**: `< 50–200 µs` per `load_state`, `< 20 µs` per `step(input)` (ideally `2–10 µs` in native Rust/C or WASM).
- If `load_state` takes `> 5 ms` (e.g., full emulator file serialization or headless Unity scene reload), fix savestate speed **first** — otherwise GA/bandit search will starve on I/O.

### C. Zero-Render Headless Hot Loop + Binding Tradeoffs
| Backend | Throughput / Thread | Best For | Tradeoff |
|---|---|---|---|
| **Native Rust / C FFI** (in-process) | `50k–500k fps` | Primary `atlas_search` / `speedup` | Requires compiling game/emulator as a library; fastest possible savestate (`memcpy`). |
| **WASM (`wasmtime` / `wasmer`)** | `30k–100k fps` | Sandboxed C decomp ports (like SM64), exact mutable-range snapshots | Slight call overhead; rock-solid isolation & trivial multi-threading (`1 instance/thread`). |
| **Python binding (`PyO3`/`ctypes`)** | `5k–30k fps` | Scripting, verification, lockstep grafting, RNG/GT dialing, prototyping | Great for orchestration (`venturi_cli.py`, `dp_stitcher.py`); keep inner GA loops in Rust. |
| **GPU batched sim (CUDA/Triton)** | `1M–50M fps` (batch) | Fixed-horizon micro-sweeps, RNG seed scans, trajectory screening | High porting cost; only worth it AFTER CPU Venturi works and a true throughput bottleneck is measured. |

### D. Lightweight State, Object & Geometry Reader
Expose a read-only `extract_state(&Sim) -> St` returning a **small plain-old-data struct** (`Copy`, zero heap allocs in the hot loop):
- **Core agent kinematics**: `pos`, `vel`, `speed`, `yaw/facing`, `action/state_id`, `action_timer`, `grounded/airborne`, `health/alive`, `in_cutscene/in_dialog/in_menu`.
- **Progress & flags**: `zone/level/area`, `objectives_collected` (count + bitmask), `inventory/caps/items`, `score/coins/resources`.
- **Coupling clocks**: `rng_seed`, `global_timer`, `sub_cycle_timers` (moving platforms, doors, enemy cycles).
- **Bounded object list**: fixed-cap array of nearby/relevant entities `(id/type, pos, vel, state, timer, params)` — never allocate `Vec<String>` per frame!
- **Optional lightweight geometry query**: floor height, wall normal, ceiling, hazard/water plane for lookahead directives and ETA shaping.

### E. Input Representation & Replay Container
- Define a compact fixed-size input struct (e.g., `Pad { buttons: u16, stick_x: i8, stick_y: i8 }`) and a standard replay format (`.m64`, `.bk2`, `.lsmv`, or JSON/binary header + `Vec<Pad>`) with a **ROM/build checksum in the header** so replays can never be silently mis-verified against the wrong build.

---

## 2. Exact Day-0 Bootstrap Order

Follow this exact 9-step order. **Do not skip Step 5 (`atlas_audit`)** — it catches 80% of search stalls before you spend a single minute running GA!

```
1. Minimal State Struct (St) + Frame-0 Replay Verifier
        │
2. Coarse Stage / Atlas Graph (zones + macro milestones)
        │
3. Core Spatial & Progress Facets (grid + milestone keys)
        │
4. 3–5 Core Movement & Interaction Directives + Eta::Done / Eta::Lost
        │
5. Reference-Replay Audit (atlas_audit tas) -> 0f root fallthrough & low loop %
        │
6. Wire Archive + Bandit / GA Explorer (the unsolved regime of atlas_search, with --seed)
        │
7. Add Speedup Corridor + Reference Grafting (--load-m64 --corridor / --guide-m64)
        │
8. Add RNG / Timer Invariance Tests + Multi-Solution Portfolio DP Stitching
        │
9. (Optional) Add GPU Batching ONLY for Proven High-Volume Bottlenecks
```

### Step-by-Step Checklist

1. **Minimal `St` + Standalone Verifier (`Day 0`)**:
   - Build a standalone verifier CLI (`verify <replay>`) that boots from Frame 0, steps every input with **zero RAM edits**, and prints `first_hit(end_zone)`, progress masks, and final `(rng, timer)`.
   - Never trust search-reported frame counts without passing them through this standalone verifier.
2. **Coarse Stage / Atlas Graph (`Day 1`)**:
   - Model each distinct level/room/phase as a `Stage` node filtered by `(zone, progress_range)` with explicit `min_progress`/`max_progress` caps so completed stages cannot steal expansions from active stages.
   - Add a dry-run `--validate-atlas` linter immediately (checks JSON schema, unknown directives/facets, overlapping filters, starving `stage_bonus`).
3. **Core Spatial & Progress Facets (`Day 1–2`)**:
   - Start simple: quantized `(x, y, z)` grid (`grid_log2`), progress bitmask/count, and resource/item flags.
   - **Rule of thumb for splitting a bucket**: split ONLY when two states in the same bucket have **different future reachability** (e.g., velocity direction, momentum conservation, cap/powerup active, RNG/timer phase before a cycle-locked obstacle, or bounded `(resource, frame)` Pareto front for collection tasks).
   - Cap extreme coordinates (`|coord| <= max_valid`) to prevent out-of-bounds/PU archive bloat.
4. **3–5 Core Directives + `Eta` (`Day 2–3`)**:
   - Write only the smallest set of high-leverage controllers first:
     1. `Move::To` (steer/sprint/jump toward a target `(x, y, z)`),
     2. `Action::Tech` (game's primary speedtech: long-jump / dive / wavedash / boost / wall-kick),
     3. `Interact::Target` (approach & trigger switch/NPC/pickup/door/portal),
     4. `Menu::Navigate` (deterministic title/file/act/dialog advance),
     5. `Goal::Collect` (acquire milestone & clear post-collect animation).
   - Every Directive returns a clear **`Eta`**:
     - `Eta::Done` when the sub-goal is cleanly achieved,
     - `Eta::Lost` immediately on death, softlock, fall-off, or wasted cutscene (never waste frames rolling out a dead branch!),
     - Monotonic dense shaping distance/progress otherwise.
   - Unit-test each Directive on 3–5 saved start states (`hit rate >= 80%`) before putting it in an atlas.
5. **Reference-Replay Audit (`atlas_audit tas`) (`Day 3`) — MANDATORY GATE**:
   - Replay a human speedrun, casual playthrough, or existing TAS through your Atlas + Facets.
   - Check three metrics:
     - **Root fallthrough = `0f`**: Every gameplay frame must match a concrete `Stage`, never fall through to the root catch-all bucket.
     - **Dwell & Compression**: Cells should neither be 1-frame-wide (archive explosion) nor 500-frame-wide (blind bucket where speedup cannot refine). Target ~5–30 frames per spatial cell.
     - **Controllable loop %**: If a good replay visits the same cell twice while doing distinct tasks (e.g., before vs after flipping a switch), you are **missing a progress/state key** in that Stage's Facet! Add the key before running search.
6. **Wire Explore Archive + Bandit/GA (`Day 4`)**:
   - Keep savestates only for frontier/milestone nodes within `save_budget_mb`; re-simulate from nearest saved ancestor when needed.
   - Use an adaptive bandit over Directives with a **low floor** (avoid high floors like `0.55` that let one easy directive hijack 90% of expansions!).
   - Track `ga tried / met / fallback` and per-group `cells / expansions / progress%` in `stats.json` so stalls are immediately diagnosable.
7. **Add Speedup Corridor + Reference Grafting (`Day 5–6`)**:
   - Once you have *any* end-to-end replay, load it with `--load-m64` (the loop switches to route optimization by itself, no mode flag): restrict expansions to a spatial/temporal corridor (`--corridor`) around the incumbent trajectory from `--speed-from` onward, mutating local windows and splicing strictly faster reconvergences.
   - If a reference replay exists (different version/region or slower human run), add `--guide-m64` / `LockstepSession`: replay reference inputs verbatim while states match, and fire short local recovery bursts (`10–60f`) only when physics/dialogs diverge, snapping back onto the reference trajectory as soon as `(pos, vel, action)` reconverges (**Exact Reconvergence Law**).
8. **RNG/Timer Invariance & Multi-Solution Portfolio DP (`Week 2`)**:
   - For multi-segment runs coupled by RNG or global timers, never keep only 1 replay per segment.
   - Store a **Pareto portfolio** per segment (`pinpoint 0f`, `per-phase micro-tail +0..3f`, `wide-basin`, and `100% RNG-free fallback`), measure invariance across perturbed `(rng, timer)` entries, and run a **Portfolio DP stitcher** with coarse-to-fine hub dialing (reordering independent segments for coarse ticks + tiny hub micro-actions for fine ticks + zero-RNG idle waits for timer phase).
9. **Optional GPU Batching (`Only When Needed`)**:
   - Add GPU batching ONLY after CPU Venturi is working end-to-end and you have a pure parallel throughput bottleneck (e.g., scanning 65,536 RNG seeds or 100k micro-trajectories of a short fixed physics kernel). Never start a new game port by writing a GPU simulator!

---

## 3. Architecture Checklist & Anti-Patterns to Avoid

### New-Game Readiness Checklist
- [ ] Frame-0 replay determinism verified (`hash(frame 5000)` matches across cold run & mid-run snapshot).
- [ ] `load_state` `< 200 µs` and `step` `< 50 µs` on 1 CPU thread; memory capped by `save_budget_mb`.
- [ ] `St` is fixed-size POD (zero per-frame heap allocations).
- [ ] Standalone `verify` CLI checks ROM/build header, zero RAM edits, `first_hit(end_zone)`, and save flags.
- [ ] `--validate-atlas` linter passes with 0 errors.
- [ ] `atlas_audit tas` on a reference replay shows `0f` root fallthrough and acceptable dwell/loop %.
- [ ] Every core Directive has a unit/smoke test verifying `Eta::Done` and `Eta::Lost`.

### Fatal Anti-Patterns (Learned the Hard Way)
- **Anti-Pattern 1 — "Just throw RL / raw per-frame GA at it"**: Raw button sequences cannot reliably discover multi-second chains of tech, menu navigation, and exact sub-pixel setups. Always factor search into **Stages + Facets + Directives**.
- **Anti-Pattern 2 — Over-bucketing too early**: Adding raw velocity, yaw, RNG, and timer to every cell explodes the archive into millions of 1-visit cells and kills frontier selection. Keep global buckets coarse; add velocity/phase/RNG **PhaseLens / RngLens** facets ONLY at the exact bottleneck spots that need them.
- **Anti-Pattern 3 — Under-bucketing destructive collisions**: Conversely, letting a slower/bad-angle state evict a faster/good-angle state in the same cell (e.g., entering a slope at a bad heading, or holding 0 coins vs 50 coins) silently kills the winning branch. Diagnose with `atlas_audit tas` loop analysis.
- **Anti-Pattern 4 — Greedy local optimization in coupled runs**: Picking the locally fastest segment `i` can push downstream segment `i+1` out of an RNG/timer window and cost `+1,000f` net. Keep Pareto portfolios and optimize globally with DP.
- **Anti-Pattern 5 — Skipping Frame-0 verification**: Savestate-only tests hide header mismatches, uninitialized flags, and subtle upstream coupling bugs. Always verify continuous Frame-0 replay before archiving any result.
