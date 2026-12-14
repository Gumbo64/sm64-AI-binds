# BitFS 0xA v18 — 30-Instance Cleanup, Lens Debloat & OOB Bully Battery Wiring

Branch: `fable/bitfs-0xa-30inst-cleanup-and-debloat` (from `master` `719b19e`).
Scope: `venturi/engine/atlases/bitfs_0xa_jp.json`, `venturi/objectives/src/inverse/bullyfst.rs`, `venturi/engine/tests/bitfs_0xa_v18.rs`, `venturi/engine/tests/bitfs_0xa_v17.rs`, `venturi/engine/tests/bitfs_0xa_upper.rs`, this doc.
Zero `atlas_search` runs launched; port `:18099` untouched; zero RAM edits; `0` A-presses in BitFS.

---

## 1. Summary of Changes

Implements Neon #2's 30-instance audit (`NEON_BITFS_0XA_INVERSE_INSTANCES_AUDIT.md`) plus two live `lens_bloat` fixes and OOB Bully Battery support.

### Atlas (`bitfs_0xa_jp.json`)

**A. Cleared all 13 global `Course_BitFS.bound_directives`** that were burning 72.64% of WASM frames unscoped (`resolve.rs:430` has no distance gate for `GoTo`). Moved to 2 new scoped child Lens nodes:

| New Lens | Spatial Bounds | Hosts | Note |
|---|---|---|---|
| `BitFSUpperDeck` | `[700,-3200,-600]..[6200,600,1200]` | #1 ElevatorRide, #2 SeesawPitch, #3 Arc platform, #5 GoTo bully platform, #6 GoTo seesaw, #7-#10 GoTo/Arc upper deck, #11-#12 GoTo upper level | Zero grid, zero bloat |
| `BitFSPipeApproach` | `[5000,2500,-400]..[7500,4500,600]` | #13 GoTo Bowser 2 Pipe | Zero grid |

**B. Fixed `BitFSBullyInteraction` lens bloat (46% -> ~35% cells):**
- `BitFSBullyNear` radius: 900 -> 600
- Pruned 5 upstream east-pulling `Inverse::EnemyLure` Throws (#23-#27): all `0/272` met, pulled Bully 27 backwards east off Pyramid 1
- Pruned dead `Inverse::PusherClip` #30: `0/0/0`, `9,055/9,055 NoSolution`
- `speed_step`: 8 -> 12, `max_speed_bucket`: 4 -> 3

**C. Fixed `BitFSPyramid2Tilt` lens bloat (44% -> ~33% cells):**
- `max_dist`: 400 -> 300 (keeps `extreme_only: true` with 4 tiers x 4 quadrants = 16v)

**D. Cleaned `BitFSPyramid2Zone` bound_directives:**
- Pruned dead `Inverse::SpeedBuild` #14 (`min_speed=48` on `SURFACE_DEFAULT` -> `0/1,745` met)
- Recalibrated #16 from old lava squish `(nx=0,nz=0.19,squish=[-1945,-3071,-356])` to OOB-rim SE tilt `(nx=0.38,nz=0.38)`, w=4->5
- Recalibrated #17 diagonal tilt: w=4->3
- Tightened #19 Arc Y: `[-3450,-2000]` -> `[-3065,-2860]`, w=3->1.5
- Tightened #20 GoTo Y: `[-3450,-3000]` -> `[-3065,-2980]`, w=6->1.5
- Tightened #21 GoTo y_max: `-2200` -> `-2850`, w=4->1.5

**E. Zeroed `directive_weights`** for `Inverse::SpeedBuild` (12->0) and `Inverse::PusherClip` (4->0).

**F. Wired OOB Bully Battery lens** (`BitFSBullyOobBattery`) inside `BitFSBullyNear`:
- Spatial: `[-2400,-3200,-1050]..[-1400,-2900,-200]` (beneath Pyramid 1)
- `while_object: "bhvSmallBully"`, `actions: ["walking","dive"]` (<=3v)
- Hosts `Inverse::DynGeo` for SE tilt `(nx=0.38,nz=0.38)` to activate OOB battery

### Rust (`bullyfst.rs`)

Added OOB Bully Battery constants and helpers (zero existing code modified):

| Item | Value/Purpose |
|---|---|
| `BULLY_ACT_LAVA_DEATH` | `100` (action code) |
| `OOB_FLOOR_NULL_Y` | `-3150.0` (`find_floor` returns `NULL` threshold) |
| `BITFS_LAVA_Y` | `-3071.0` (lava sheet Y) |
| `OOB_BULLY_HITBOX_TOP` | `-3027.0` (max hitbox top of OOB bully) |
| `SQUISH_LEFT_GROUND_MIN_Y` | `-2971.0` (min Mario Y for `GROUND_STEP_LEFT_GROUND`) |
| `OOB_EXTRACTION_GAP` | `56.0` (vertical gap preventing direct OOB extraction) |
| `PERPENDICULAR_RATIO` | `53/73` (`mario_to_bully` for small bully) |
| `OOB_ACTIVATE_FV` | `3392/73 = 46.466 u/f` (punch activation speed) |
| `UPPER_DECK_Y` | `-1279.0` (static geometry) |
| `is_oob_battery(o)` | Detects OOB zero-gravity/zero-friction state |
| `is_sinking_to_oob(o)` | Detects sinking toward OOB activation |
| `oob_charge_speed(fv, v_m)` | Pythagorean speed after perpendicular walking bump |
| `oob_bumps_needed(from, to, v_m)` | Bump count to reach target speed |
| `oob_speed_tier(fv)` | Logarithmic tier (0..=5) for telemetry |

### Tests

| File | Tests | Status |
|---|---|---|
| `bitfs_0xa_v18.rs` (new) | 21 tests: atlas structure, bloat guards, pruning validation, OOB physics | ALL PASS |
| `bitfs_0xa_v17.rs` (updated) | 10 tests: updated for v18 atlas (PusherClip pruned, global directives cleared) | ALL PASS |
| `bitfs_0xa_upper.rs` (updated) | 13 tests: decoupled `throw_binding` from atlas (constructs bindings directly) | ALL PASS |
| `bullyfst.rs` unit tests | 11 tests: 6 existing + 5 new OOB battery tests | ALL PASS |
| `venturi --lib` | 281 tests: including `validate_all_shipped_atlases_have_zero_errors` | ALL PASS |

---

## 2. Atlas Audit Results

```
# v17 OOB battery movie (6,061 inputs)
python3 tools/venturi_cli.py audit-atlas engine/atlases/bitfs_0xa_jp.json \
  runs/ds_swarm/shared_notes/v17_bitfs_0xa_oob_bully_battery_jp.m64 --rom jp
# -> RESULT PASS | 0f root fallthrough | 0.53% controllable loops | 0 flicker

# v16 bully-and-mario-on-Pyr1 movie
python3 tools/venturi_cli.py audit-atlas engine/atlases/bitfs_0xa_jp.json \
  runs/ds_swarm/shared_notes/v16_bitfs_0xa_bully_and_mario_on_pyr1_jp.m64 --rom jp
# -> RESULT PASS | 0f root fallthrough | 0.49% controllable loops | 0 flicker
```

4 dead lenses (expected: v16/v17 movies don't traverse upper deck or pipe):
- `BitFSPyramid2Tilt` (pyramid oscillation not reached in short movies)
- `BitFSUpperDeck` (upper deck not visited)
- `BitFSPipeApproach` (pipe not visited)
- `BitFSPyramidSwing` (child of dead Pyramid2Tilt)

---

## 3. What This Enables

1. **OOB Bully Battery route from v17 (`f=6,061`)**: `atlas_search` can now actively exploit the OOB Bully Battery via the `BitFSBullyOobBattery` lens + SE tilt directive, without lens bloat flooding the archive with 46%+ Bully Interaction cells.

2. **Clean search from v16 (`f=6,000`)**: With 72.64% global `GoTo` frame share eliminated, the search engine can explore Pyramid 1 oscillation, Track 85 boarding, and bully escort without 10 simultaneous distant `GoTo` bindings competing for rollouts.

3. **Proper Pyramid 2 targets**: The recalibrated SE tilt `(nx=0.38,nz=0.38)` replaces the old lava squish target, steering toward the proven upward PU-lift regime (`carry_y = +97.06 u/PU` at `PU(0,+1)`).
