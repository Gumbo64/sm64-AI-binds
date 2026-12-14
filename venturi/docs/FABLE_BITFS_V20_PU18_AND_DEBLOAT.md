# BitFS 0xA v20: PU(0,+18) Peak-Tilt Lift & Lens Debloat

**Author:** Claude Fable  
**Branch:** `fable/bitfs-v20-pu18-and-lens-debloat`  
**Rotation:** Neon #2 (`1fa18de`) -> Fable #20

---

## 1. Problem Statement

Live 10m run from `v18b` (`f=7,118`) exposed two exact blockers in the `v19` atlas:

1. **`BitFSPyramidTrackPauseGt` bloated 49% (34,948 of 70,969 cells):**
   `gt_mod=16` at `r=450` fired during Pyramid 1 OOB re-bounce (f=6800..7118),
   farming +32,352 fake `gt%16` cells (13.89% of all GA frames).

2. **`Mario::Settle` (14.64%) + `Rng::Toggle` (13.36%) + `Pause::GtPhase` (13.89%)
   consumed 41.9% of ALL frames,** starving `BitFS::PyramidOscillate` (61/9,563
   eligible) and `Inverse::DynGeo` (132/12,704 eligible). The v19 downweight
   only applied inside `BitFSBullyOobBattery` (810 cells), not on the parent stage.

## 2. Atlas Changes (`bitfs_0xa_jp.json`)

### 2a. PauseGt Debloat

| Parameter | v19 | v20 | Rationale |
|-----------|-----|-----|-----------|
| `gt_mod` | 16 | **4** | 4× fewer GT phase variants per spatial cell |
| `radius` | 450 | **300** | Excludes Pyramid 1 transit zone (x < -1300) |
| `center` | (-1100, -2900, -100) | **(-1000, -2900, 0)** | Centered on Track 85 boarding |

Geometric proof: Pyramid 1 at (-1945, -2918, -715) is 1185u from the new center,
well beyond r=300. Mario in transit at worst (-1500, -2918, -400) is ~540u away.
Track 85 boarding at (-1200, -2900, -200) is ~283u, still inside r=300.

### 2b. Parent-Stage Micro-Churn Downweight

Added explicit `directive_weights` on `Course_BitFS` (affects ALL cells, not just
the 810-cell OOB battery zone):

| Directive | v19 | v20 |
|-----------|-----|-----|
| `Mario::Settle` | (default) | **2.0** |
| `Rng::Toggle` | (default) | **2.0** |
| `Pause::GtPhase` | 8.0 | **3.0** |

Physics directives unchanged: `BitFS::PyramidOscillate` 24.0,
`Inverse::DynGeo` 18.0, `Tech::SquishCancel` 20.0.

### 2c. PU(0,+18) Peak-Tilt DynGeo

Added `Inverse::DynGeo` with `PyramidTilt` target `(nx=-0.35, nz=-0.60)` at
weight 6 to `BitFSBullyOobBattery` bound directives. This steers Pyramid 1
(slot 84) toward the optimal peak-tilt normal `n = (-0.35, 0.719, -0.60)` for
the 4.7× cheaper PU lift.

### 2d. `ga.rs` Assessment

The existing `COST_MIN_FRAMES = 24.0` (v147) already clamps micro-churn
directives' effective cost denominators, preventing inflation from tiny ~3-5f
attempts. Combined with the parent-stage explicit weights, no additional `ga.rs`
safeguard is needed. The `KindStats::productive()` check correctly distinguishes
true archive contribution from trivial cell-add noise.

## 3. `bullyfst.rs` Additions

### 3a. PU(0,+18) Optimal Peak-Tilt Pyramid Lift

From Neon #2's live JP WASM verification:

| Constant | Value | Source |
|----------|-------|--------|
| `PU_LIFT_OPTIMAL_MULTIPLIER` | 18 | `PU(0,+18)` clears `-1279` Upper Deck |
| `PU_LIFT_PEAK_TILT` | `[-0.35, 0.719, -0.60]` | 8-compass sweep peak |
| `PU_LIFT_2F_LATCH_TILT` | `[-0.32, 0.749, -0.57]` | After 2f latch |
| `PU_LIFT_UP_PER_PU` | 92.54 u/PU | Live JP WASM measurement |

**Key speedup:** `PU(0,+18)` needs `fv = 4,718,592` vs `PU(0,+85)` needs
`fv = 22,282,240` — a **4.72×** reduction. From `v0 = 61.65 u/f`, this saves
~2 squish-bonk-cancel re-bounce cycles (9 vs 11).

New functions:
- `pu_lift_target_speed_for_pus(pus) -> f32`: `pus * 262144.0`
- `cycles_to_pu18_speed(v0) -> u32`: cycles for bully to reach PU(0,+18) speed

### 3b. Mirror Pyramid 2 (slot 83) × Track 85 Squish Pockets

From Neon #2's `M(φ)` joint sweep (250 live WASM combos):

| Constant | Value | Description |
|----------|-------|-------------|
| `PYR2_SQUISH_WEST_X` | `[-3032, -3000]` | West pocket X range |
| `PYR2_SQUISH_EAST_X` | `[-2720, -2688]` | East pocket X range |
| `PYR2_SQUISH_FLOOR_H` | -3066.0 | Track 85 floor (+5u above lava) |
| `PYR2_SQUISH_TRACK_PHASE` | 294 | Track 85 gt phase |
| `PYR2_SQUISH_GAP_RANGE` | `[78.5, 106.7]` | Valid INPUT_SQUISHED range |

Opens **~110 frames earlier** than Pyramid 1 (`t_ph = 408`) on Track 85's
descending pass. Both west and east pockets are non-lava, with unclamped
steep-ceiling release (`cl_ny > -0.5`).

## 4. Test Coverage (`bitfs_0xa_v20.rs`)

| Test | Verifies |
|------|----------|
| `v20_pause_gt_reduced_to_mod4` | `gt_mod == 4` |
| `v20_pause_gt_radius_tightened` | `radius <= 320` |
| `v20_pause_gt_silent_during_pyramid1_rebounce` | Geometric exclusion of f=6800..7118 |
| `v20_parent_stage_downweights_micro_churn` | Settle/Toggle/GtPhase <= 3.0 on parent |
| `v20_oob_battery_has_peak_tilt_dyngeo` | Peak-tilt DynGeo wired |
| `v20_pu18_speed_matches_neon_verified` | `fv = 4,718,592` |
| `v20_pu18_is_4_7x_cheaper_than_pu85` | Speed ratio = 4.722× |
| `v20_pu18_fewer_rebounce_cycles` | c18 < c85 |
| `v20_pu18_dy_clears_upper_deck` | `dy > 1600u`, final_y > -1279 |
| `v20_pyr2_squish_earlier_than_pyr1` | Phase 294 < 408 |
| `v20_pyr2_squish_above_lava` | Floor > -3071 |
| `v20_pyr2_squish_gap_valid_for_input_squished` | 78 <= gap <= 150 |
| `v20_no_non_stage_lens_exceeds_24_values` | Zero bloat |
| `v20_no_non_stage_spatial_grids` | Zero non-Stage grids |

## 5. Verification Commands

```bash
cargo test --locked -p obrrt-objectives -p venturi --lib
cargo test --locked -p venturi --test bitfs_0xa_v17 --test bitfs_0xa_v18 --test bitfs_0xa_v19 --test bitfs_0xa_v20 --test bitfs_0xa_upper
python3 tools/venturi_cli.py audit-atlas engine/atlases/bitfs_0xa_jp.json <ref.m64> --rom jp
```
