---
name: venturi-lenses-bucketing
description: Explains Venturi Go-Explore bucketing theory, Lens design, anti-bloat guardrails, stage/lane separation, dwell/compression diagnostics, and how to implement and unit-test new Lenses in venturi. Activate when designing or debugging Atlas Lenses, diagnosing bucket bloat or bucket aliasing/loops, or adding a new Lens to scattershot.
---

# Venturi Lenses & Bucketing Design

## Mental Model: How Bucketing Drives Search

Venturi is a hierarchical Go-Explore archive (`engine/src/archive.rs`):

- Every emulated state `St` is mapped by `Tree::key(&st)` to a deterministic **`BucketKey = Vec<(oid, fld, val)>`**.
- **First-or-faster merge**: two states that produce the exact same `BucketKey` compete for **one** archive cell; only the earliest (fewest frames) survives (with bounded Pareto exceptions for health wedges and `key_coin_pareto`).
- **Two-level hierarchy**:
  1. **Root** (`oid = 0`): global macro progress (`level/area`, `keys`, `stars`, `ddd_sub`, `save_bits`, `star_set`, coarse `pos`).
  2. **Stage** (`Tree::group(&st)`): first matching `Stage` child under `Root` owns the cell's **Group** (Thompson-sampled by stage progress & `stage_bonus`) and spawns child **Lenses** (spatial grids, lenses, switches, bosses, tech ladders).
  3. **Lane**: within a Stage group, progress-critical fields (red-coin count/mask, coins, cap/hold state, `Busy=7` `ACT_IN_CANNON`) partition cells into separate milestone **Lanes** so a zero-coin state never crowds out a 90-coin lane.

> **Golden Rule of Bucketing:** Every extra Lens dimension multiplies archive size (`cells`). Every missing Lens dimension lets a **worse** state arrive earlier and **evict** a **better** state (aliasing / loops). Good Lens design sits strictly on the thin ridge between **aliasing** and **bloat**.

---

## Core Design Principles & Anti-Bloat Guardrails

### 1. Separate Incompatible States So Bad States Never Evict Good Ones
If two states share the same `(x, y, z)` cell but have different physics prerequisites, the easier (usually useless) state arrives first and blocks the real trick:
- **Example (`TechVcutmBasementSblj`)**: In `VCutM (L18)`, a pure-`-Z` high-speed slide (`|sv.x - sv.z| >= 12,000`) reaches the void faster than a diagonal SE slide (`sv.x ≈ sv.z`, `|sv.x - sv.z| < 12,000`) needed to reach `PU=(+4,+4)`. Separating diagonal ready states (`stage=6`) from off-diagonal high-speed states (`stage=62`) prevents off-diagonal noise from overwriting the exact diagonal launch cell.
- **Example (`Busy=7` Cannon Lane)**: `ACT_IN_CANNON` (`Busy=7`) gets its own milestone lane (`engine/src/archive.rs`) so walking beside the cannon never overwrites sitting inside the cannon.
- **Example (`archive.rs` Health Pareto)**: A faster damaged state cannot evict a slower full-health state (both coexist on a bounded Pareto frontier).

### 2. Zero-Bloat Gating (Prevent Archive Starvation)
Never emit Lens entries when the state cannot possibly advance the trick:
- **Dead `0`-speed PU rejection (`TechVcutmBasementSblj`)**: Falling into a Parallel Universe with `|forward_vel| < 200,000` and `stored_speed < 1,050,000` is unrecoverable. Gating `st.in_pu()` on `if spd < 200_000.0 && stored < STORED_SPEED_MIN { return; }` cut dead `stage=7` cells from **7,217 -> 3** live high-speed PU cells!
- **PU coordinate cap**: Always reject extreme/glitched PUs (`|pux| > 16 || |puz| > 16`) before emitting PU buckets.
- **Spatial scoping (`Near` & `RngLens`)**: Wrap object-specific Lenses (`CapSwitchPress`, `PurpleSwitchPress`, `Boss`, `RngLens`) inside `Near` (`radius: 600..1200`) or `Lens` boxes so they emit **zero keys** elsewhere in the level.
- **Bounded coin frontier (`key_coin_pareto` + `coin_step` + `key_supply_sig`)**: Use `coin_step: 10` (or `5` in tight 100c atlases) + `key_coin_pareto: true` instead of keying exact coin counts at every `(x, y, z)`.

### 3. Speed & Progress Ladders (`log1.5` vs Linear `step`)
- **Spatial grids**: Default `grid_log2: 8` (`256u` cubes) for stages; tighten to `7` (`128u`) inside tight `Lens` choke points (doors, BLJ stairs, cannons) and coarsen to `9..10` (`512..1024u`) for open hubs or fallback `Root`.
- **Uncapped velocity ladders (BLJ / SBLJ)**: Use logarithmic bins (`floor(ln(speed) / ln(1.5))`) rather than linear `step: 20` so speed from `50 -> 1,100,000` spans ~25 ladder rungs instead of 55,000 cells!

---

## Built-In Lens Quick Reference

| Lens `kind` | File (`scattershot/src/objectives/`) | Use Case |
|---|---|---|
| `Root` | `progress.rs` | Top-level macro progress (`level/area`, `keys`, `stars`, `ddd_sub`, `save_bits`, `star_set`, `grid_log2: 10`). |
| `Stage` | `progress.rs` | Per-level/phase bucket owner (`level`, `area`, `min/max_stars`, `min/max_keys`, `stage_bonus`, `directive_weights`, `directive_rules`, `progress`). |
| `Lens` / `PhaseLens` | `lens.rs` | Fine spatial/velocity/yaw/cycle-phase box around a trick (stairs BLJ, clip, moving platform). |
| `RngLens` | `lens.rs` | Spatially scopes `Rng::Toggle` to a specific choke point (`RNG_LENS_APPROACH_MARGIN`). |
| `Side` | `lens.rs` | Binary plane-side split (`point`, `normal`, `radius`) for doors/gates/barriers. |
| `Busy` | `busy.rs` | Separates cutscenes/menus/cannon (`Busy=7`) from controllable states. |
| `Boss` | `boss.rs` | Keys boss HP, action, distance, hold/spin state (`bhv: "bhvBowser"`). |
| `ClockHand` / `CapState` / `ObjectCount` | `lenses120.rs` | TTC clock-hand phase, active cap + timer bucket, remaining object count (pillars/secrets/coins). |
| `BlueSwitchLens` / `MoneybagDupeLens` / `CorkBoxDupeLens` / `CloneHoldLens` | `lenses120.rs` | Specialized 120★ 100-coin & object-duplication state trackers. |
| `TechVcutmBasementSblj` / `TechBlj` / `TechThiBlj` / ... | `tech_blj.rs`, `tech_kick.rs`, `tech_misc.rs` | Stage-separated tech ladders with strict anti-bloat guards. |

---

## Diagnosing Bucketing Quality with `atlas_audit`

Always test an Atlas against a real reference `.m64` (1 command, machine-readable JSON + exit code):

```bash
cd sm64-AI-binds/venturi
./target/release/atlas_audit validate --atlas engine/atlases/star120_jp.json
./target/release/atlas_audit tas \
  --atlas engine/atlases/star120_jp.json \
  --m64 runs/pass2_compile/master_pass2_120star_jp.m64 \
  --rom ../baserom.jp.z64 \
  --max-root-frames 0 --max-loop-pct 1.5 --json
```

### Target Health Benchmarks
| Metric | Healthy Range | Symptom if Off & Fix |
|---|---|---|
| **`root_fallthrough_frames`** | **`0`** | `> 0`: A level or `(stars, keys)` range fell outside all `Stage` filters (e.g. missing `Bowser1 L30` or overly tight `max_keys: 0`). Add/widen the missing `Stage`. |
| **`compression`** (`active / distinct`) | **`3.5x – 6.5x`** | `< 2.0x`: Over-bucketing (grid too fine or un-gated high-cardinality Lens causing RAM bloat). `> 10x`: Under-bucketing (spatial aliasing). |
| **`dwell`** (`mean / p50 / p95`) | **`4–6f / 2f / ≤18f`** | `max > 150f` in a controllable segment: missing state dimension (e.g. boss HP, switch state, clock phase, or moving platform `PhaseLens`). |
| **`controllable_loop_pct`** | **`< 1.5%`** (on clean TAS) | `> 2%`: Mario exits a bucket and re-enters it later with different progress -> add missing state key (switch/mask/count/side/speed ladder) or check for backtracking in the reference replay. |

---

## Recipe: Adding & Unit-Testing a New Lens

1. **Implement `Objective`** in `sm64-AI-binds/venturi/scattershot/src/objectives/<family>.rs`:
   - Derive `Deserialize` for params (always use `#[serde(default)]` for optional fields!).
   - Implement `fields() -> &'static [&'static str]`, `needs_objects() -> bool`, and `eval(&self, st: &St, out: &mut Vec<(u16, i32)>)`.
   - Add explicit early-return anti-bloat guards at the top of `eval()` (wrong level/area, trick already completed, dead 0-speed states, out-of-range PUs).
2. **Register** in `scattershot/src/objectives/mod.rs` (or the family's `build()` match arm).
3. **Add unit tests** in `scattershot/src/objectives/` verifying:
   - Good/on-route states emit distinct progressive keys.
   - Bad/off-diagonal/dead states are either separated into distinct keys or emit **nothing** (`out.is_empty()`).
   - `needs_objects()` returns `true` if `eval()` reads `st.objects()`.
4. **Validate & Test**:
   ```bash
   cd sm64-AI-binds/venturi
   CARGO_BUILD_JOBS=4 cargo test -j 4 -p objective-scattershot -p venturi --lib -- --test-threads=4
   CARGO_BUILD_JOBS=4 cargo build --release -j 4 -p venturi --bin atlas_search --bin atlas_audit
   ./target/release/atlas_audit validate --atlas engine/atlases/<your_atlas>.json
   ```

## Common Traps
- **Forgetting `needs_objects() -> true`**: `Tree::load` sets `tree.objects = true` only if a Lens reports `needs_objects()`. Without it, `st.objects()` is empty at runtime and your Lens silently never fires!
- **Shadowed `Stage` order**: `Tree::group()` uses **first-match** order. Put narrow stages (e.g. `VCutM_SBLJ` `min_stars: 33`) before or disjoint from broad stages (`Course_VCutM` `max_stars: 32`). Always run `atlas_audit validate` to catch shadowing automatically.
- **Mixed `stage_bonus`**: If *some* Stages set `stage_bonus` and others omit it, legacy 16-star heuristics fire on the unannotated stages. Always set explicit `stage_bonus` on **every** Stage in declarative atlases.
- **Pre-painting `RngLens` target seeds**: Always match the **last controllable frame** before painting warp on the target ROM (`star120_us.json` vs `star120_jp.json`) — bubble/sparkle particles during `DISAPPEARED` fades can burn RNG on `L6A1`/`L6A2` (`JRB`, `SL`), so the post-fade `entry_rng` is NOT always the controllable pre-painting seed!
