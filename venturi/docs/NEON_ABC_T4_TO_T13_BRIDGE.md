# ABC Trials 0xA: Bridging Autonomous `atlas_search` from `Ascent04` Through `Ascent13` (`Y=5,213`)

## Executive Summary

In `runs/abc_trials_0xa_v7_paused` (10 min / 190M frames / 49,495 cells), autonomous Frame-0 `atlas_search` climbed `Ascent01 -> Ascent02 -> Ascent03 -> Stair1 -> Stair2 -> Stair3 -> Ascent04:190` (`89` cells), yet scored **`0` cells** in `StepRunway`, `StepTiming`, `Ascent05`, and `UpperApproach` — despite `abc_climb.rs` (`opening_from_power_on`) climbing continuously from power-on through Trial 13 (`Y=5,213`, `f=3,958`) on the exact same atlas.

Root-cause diagnosis isolated **five distinct archive key-aliasing, sphere-leakage, and lens-bloat blockers** along the Trial 4 → Trial 13 chain. Fixing them strictly inside [`abc_trials_0xa.json`](../engine/atlases/abc_trials_0xa.json) (zero Rust engine edits, zero spatial grids outside `Stage`, `<= 16` variants per non-`Stage` lens, zero hardcoded reference inputs/seeds) enables **unassisted Frame-0 `Search` (`seed_boot()` + `ga::expand`, `--forbid-buttons A`, `--only-kinds Inverse::*,Pause::*`)** to climb continuously from power-on all the way to **`Ascent13` (`Y=5,213`, `f=3,958`) in 44 iterations (`6,729` cells)** with **`0` A-presses**, verified by a fresh Frame-0 replay.

---

## Root Causes & Surgical Fixes

### 1. Trial 4 → `StepRunway`: Action & Outer-Edge Aliasing on `Ascent04`
- **Root Cause:** `edge::runway` (`objectives/src/inverse/edge.rs`) strictly requires `start.action == ACT_LAND_STOP (0x0c000232)` **and** outer `+X` edge alignment (`X >= -6225`, e.g., `f=201 pos=[-6217.1, 980.0, 3700.1]`) to clear the 850u gap (`Z=2100 -> 1247`). Replaying `v7_paused_autonomous_best.m64` confirmed its inner-edge `LAND_STOP` cell (`f=199, pos=[-6243.7, 980.0, 3698.3]`) falls into the void (`Y=-454`). Because `Ascent04` had `"actions": []` and `Stage` uses a 256u XZ grid (`X in [-6400..-6144]`), faster non-`LAND_STOP` cells (`f=190`/`f=193`) and faster inner-`X` `LAND_STOP` cells (`f=199`) overwrote the outer-edge `f=201` cell in the same archive voxel.
- **Fix:**
  - Added `"actions": ["walking", "freefall", "dive"]` on `Ascent04` and `StepRunway` so `ACT_LAND_STOP` (`class 0`) is never evicted by `WALKING`/`ROLLOUT`/`DIVE`.
  - Added narrow zero-grid `RunwayEdge` lens (`min: [-6225, 980, 3550], max: [-6199, 981, 3702]`, `actions: ["walking", "freefall", "dive"]`, `y_tiers: [980]`, binding `Inverse::Arc -> StepRunway`, `weight: 8`) to isolate the outer-edge launch strip from inner-`X` landings.

### 2. `StepRunway` → `Ascent05` (`Y=1,186`): Takeoff Bucket Aliasing in `GapTakeoff`
- **Root Cause:** `StepRunway` walks Mario (`f=291 -> f=431`) to `[-7800.90, 980.00, 1178.77]` (`fv <= 0`), where `edge::step_policy` executes the pause-buffered step onto `Ascent05`. However, 43 frames earlier (`f=388`), Mario passed `[-7784.05, 980.00, 1180.28]` (`DECELERATING, fv=+5.91`) inside the **exact same 256u Stage voxel `(-31, 7, 4)` + `GapTakeoff` key** (`X=-7900..-7300`, `actions: []`). Archive min-frame replacement discarded `f=431`, stalling search at `GapTakeoff`/`StepTiming`.
- **Fix:** Added narrow zero-grid `StepEdge` lens (`min: [-7801.5, 980, 1177.5], max: [-7800.85, 981, 1179.5]`, `actions: ["idle", "walking"]`, `y_tiers: [980]`, binding `Inverse::Arc -> Ascent05`, `weight: 9`), matching `StepRunway`'s exact target box (`max_x=-7800.85`) so earlier approach frames cannot alias `f=431`.

### 3. Trial 6 (`GapLaunch` → `Ascent06` → `Ascent07`): Sphere Leakage, Skeeter RNG & Platform Bloat
- **Root Causes:**
  1. Spherical lenses leaked across vertical trials: `Traverse06` (`radius: 1750` around `Y=2578`) leaked west onto the `Y=2965` `GapLaunch` runway (`weight: 5 > GapLaunch 4`) and upward into Trials 7–10; `SkeeterStep` (`radius: 880`) leaked onto `Y=2809`; `GoombaApproach` (`radius: 950`) leaked down onto `Y=2555` (`284/0` wasted `Inverse::EnemyLure` trials before reaching Trial 7); `Traverse07` and `Traverse08` similarly bled across floors.
  2. `SkeeterStep` (`phase_bins: 16`) and `SkeeterTiming` (`gt_mod: 8`) multiplied dead-end `Y=2555` arrivals into thousands of cells whenever an unlucky `bhvSkeeter` (`slot 142`) rolled `SKEETER_ACT_IDLE` (`25%`) at `f=788`, starving upstream retries.
  3. `Ascent06` (`Y=2577..2579`) did not cover the `Y=2555` `SLIDE_KICK` landing frame (`f=792`/`f=795`) where `solver::rebound` fires, nor separate `bhvSkeeter` active vs idle states.
- **Fixes:**
  - Converted `Traverse06`, `SkeeterStep`, `GoombaApproach`, `Traverse07`, and `Traverse08` to Y-bounded boxes (zero cross-floor leakage).
  - Reduced `SkeeterStep` (`phase_bins: 16 -> 2`) and `SkeeterTiming` (`gt_mod: 8 -> 2`), and bumped `GapLaunch` (`weight: 4 -> 5`).
  - Added zero-grid `SkeeterLanding` (`min: [-4570, 2555, -6700], max: [-4485, 2580, -6500]`, `actions: ["slide_kick"]`, `y_tiers: [2555]`, binding `Inverse::Arc -> Ascent07`, `weight: 8`) with child `ObjSlotLens` `SkeeterState` (`slot: 142`, `key_active_state: true`).
  - Added compact zero-grid `RngLens` diversity lenses `SlipperyFootRng` (`rng_buckets: 4`, 1-voxel ramp foot) and grounded-only `SkeeterRng` (`rng_buckets: 4`, `Y=2965..2966`) with empty `target_seeds` (anti-overfitting compliant).

### 4. Trial 11 → 12 → 13 (`bhvSmallWhomp` Board & Exit): Knockback & Midair Aliasing
- **Root Causes:**
  1. `Ascent11` (`f=3674`) lands in uncontrollable `ACT_HARD_BACKWARD_GROUND_KB (0x00020462)`. Because `Ascent11` and `Traverse11` had `"actions": []`, that busy frame evicted the controllable recovery cell in the `dx > 900` window required by `contact.rs::board_whomp`, and `Ascent11` did not directly bind `Inverse::DynGeo (Board, slot 134)`.
  2. On `Traverse12`, `detail_max_y = 3000` put `Y=4629`, grounded-on-Whomp `Y=4729`, and airborne dive-over-Whomp `Y=4755` in the same 256u Y-bin (`18`), allowing earlier airborne/approach frames to overwrite the `Y=4729.0` Whomp-boarding deck needed for `contact.rs::ride_whomp` (`Exit`).
- **Fixes:**
  - Added `"actions": ["idle", "walking", "freefall", "dive"]` to `Ascent11` and `Traverse11`, bound `Inverse::DynGeo (Board, slot 134, weight: 8)` on `Ascent11`, and raised `Traverse11`/`Traverse12` `Inverse::DynGeo` weights from `2 -> 6`.
  - Updated `Traverse12` `y_tiers` to `[4729, 4730, 5213]` (`4v <= 16v`), cleanly isolating the exact `Y=4729.0` fallen-Whomp landing deck from both `Y=4629` ground and `Y=4755` airborne dive frames.

---

## Verification Proof

| Check | Result |
|---|---|
| `atlas_audit validate --atlas engine/atlases/abc_trials_0xa.json` | **PASS** — `187` lenses, `6` stages, **`0` errors, `0` warnings** |
| `atlas_audit tas` (Jongyon 56,607f replay, `--max-root-frames 0 --max-loop-pct 1.0`) | **PASS** — `0f` root fallthrough, `534` controllable loops (`0.99% <= 1.0%`), **`0` `[DEAD]`, `0` `[FLICKER]`** across all `180` non-Stage lenses |
| `cargo test --locked -p obrrt-objectives -p venturi --lib` | **PASS** — `417` passed (`obrrt-objectives`) + `270` passed (`venturi --lib`), `0` failed |
| `cargo test --locked -p venturi --test abc_climb` (live ROM + WASM + Jongyon ref) | **PASS** — **all `11/11` tests passed** in `41.41s` (`checkpoint_bounds`, `reference_lens_variants`, `opening_from_power_on`, `atlas_search_frame0_climbs_past_ascent04`, and all 7 isolated tests) |
| `atlas_search_frame0_climbs_past_ascent04` live `Search` proof | Reached **`Ascent13` (`Y=5,213`, `f=3,958`) at `iter=44`** (`6,729` cells, `ga.met=262`, `Inverse::DynGeo: 8/7`, `Inverse::EnemyLure: 35/22`, `Inverse::Arc: 420/191`) from Frame 0 with **`0` A-presses**; fresh Frame-0 replay verified `Y >= 5,213` grounded in `(9, 1)` |
| `venturi_cli.py run ... --out runs/abc_trials_0xa_v8_paused --dry-run` | **PASS** — exit `0`, validated launch command ready |

### Frame-0 Autonomous Milestone Progression (`Search`, `rng_seed=1`)
```
iter= 0  Ascent01:21
iter= 1  Ascent02:73 -> Ascent03:109
iter= 5  Stair1:141 -> Stair2:174 -> Stair3:185 -> Ascent04:201 (RunwayEdge:201)
iter=12  StepRunway:291 -> StepEdge:431 -> Ascent05:452 (Y=1,186)
iter=38  UpperApproach:618 (Y=2,365) -> KickTurn:708 (Y=2,965) -> SkeeterLanding:795 -> Ascent06:796 (Y=2,578) -> Ascent07:918 (Y=2,809)
iter=39  Ascent08:3078 (Y=3,038 — 2,160f Goomba escort)
iter=40  Ascent09:3125 (Y=3,984)
iter=41  Ascent10:3424 (Y=4,279 — Boo turn)
iter=42  Ascent11:3674 (Y=4,629 — Goomba rebound)
iter=44  Ascent12:3918 (Y=5,059) -> Ascent13:3958 (Y=5,213 — Whomp board + ride + buffered exit)
```
