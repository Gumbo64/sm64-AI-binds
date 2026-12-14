# BitFS 0xA v21: Q-step 4 Stomp-Squish & Geo Fix

**Branch:** `fable/bitfs-v21-qstep4-stomp-and-geo-fix`
**Date:** 2026-12-14
**Builds on:** Neon #2's v19 open-air rebounce (`NEON_BITFS_V19_REBOUNCE_PU18.md`)

## Summary

v21 corrects the PU-lift physics from v20's scanner output, adds Q-step 4
guidance, fixes the steep-ceiling normal threshold, and replaces the disproved
Pyramid 2 squish pocket with an East-rim uphill-dive stomp-squish target.

## Changes

### 1. Physics corrections (`bullyfst.rs`)

| Constant | v20 | v21 | Why |
|---|---|---|---|
| `PU_LIFT_OPTIMAL_MULTIPLIER` | 18 | **36** | v20 scanner landed PU(0,+36) not PU(0,+18) |
| `PU_LIFT_UP_PER_PU` | 92.54 | **46.27** | 1665.6 / 36 = 46.27 |
| `PU_LIFT_PEAK_UP_PER_PU` | 101.56 | **50.78** | Halved with per-PU correction |

New Q-step 4 constants:
- `PU_LIFT_QSTEP4_SPEED = 2,359,296` (9 PUs/qstep, 2x cheaper than Q-step 2)
- `cycles_to_qstep4_pu36(v0)` function
- `PU_FRICTION_HAZARD_FV` / `PU_BULLY_WRAP_FV` for PU-hazard avoidance
- `is_pu_friction_hazard()` guard function

### 2. Steep-ceiling threshold fix (`geo.rs`)

Verified `act_squished` threshold is `-0.5` (60 deg), not `-0.866` (30 deg),
matching `mario_actions_cutscene.c:1579`. Added unit test proving:
- `cny = -0.432` (East rim) is steep -> squishable
- `cny = -0.864` (Track 85 max) is NOT steep -> rejected
- `-0.5` exactly is not steep (strict `<`)

### 3. Atlas updates (`bitfs_0xa_jp.json`)

- **Zeroed `Mario::Settle` and `Rng::Toggle`** in `Course_BitFS` directive weights
  (eliminate micro-churn that burns cycles without structural benefit)
- **Replaced dead Pyr2 lip-squish pocket** (`nx=0.38, nz=0.38`) with:
  - East-rim stomp-squish DynGeo (`nx=-0.34, nz=-0.42`, slot 84, weight 6)
  - GoTo box targeting East rim approach corridor (weight 4)
- Updated doc strings to reference v21

### 4. Disproved: Pyramid 2 x Track 85 squish pockets

Mirror Pyramid 2 (slot 84) + Track 85 ceiling: `max(ceil_ny) = -0.8643`.
Since `-0.8643 < -0.5`, this is NOT steep — `act_squished` cannot trigger.
Old Pyr2 pocket constants retained as deprecated for v20 test compatibility.

## Test Results

- **286 lib tests passed** (obrrt-core, obrrt-objectives, venturi)
- **13/13 v21 integration tests passed** (new file `bitfs_0xa_v21.rs`)
- **18/18 v20 tests passed** (updated for corrected constants)
- **10/10 v19 tests passed** (unchanged)
- v17, v18, bitfs_0xa_upper, live_dynamic_geometry: all green

## Files Changed

- `venturi/objectives/src/inverse/bullyfst.rs` — corrected PU-lift, added Q-step 4
- `venturi/core/src/geo.rs` — added steep-ceiling threshold test
- `venturi/engine/atlases/bitfs_0xa_jp.json` — zeroed Settle/Toggle, East-rim stomp-squish
- `venturi/engine/tests/bitfs_0xa_v20.rs` — updated for v21-corrected constants
- `venturi/engine/tests/bitfs_0xa_v21.rs` — new v21 test suite (13 tests)
