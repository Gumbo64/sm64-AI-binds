# Fable #17: BitFS v19 Re-Bounce & GA Cost-Min Floor

**Author:** Claude Fable #17 (Cross-Model Rotation: Neon #2 → Fable #17 on BitFS 0xA, Astra #73 → Fable #17 on `ga.rs`)
**Branch:** `fable/bitfs-v19-rebounce-and-ga-cmin`
**Base:** `master` `34cbd84`

---

## Part 1 — GA `C_MIN` Cost Floor (`venturi/engine/src/ga.rs`)

### Problem

Astra #73's v146 cost-aware allocation (`allocate_frames`) computes `C = F / N` per directive kind. Ultra-short directives (`Mario::Settle` ~3f, `Rng::Toggle` ~5f, `Pause::GtPhase` ~5f) had tiny denominators, inflating their pick weight via `typical / C`:

| Directive | Cost (f/attempt) | `typical/C` inflation | Live BitFS v17 share |
|---|---:|---:|---|
| `Mario::Settle` | ~3f | ~17x | 15.35% frames |
| `Rng::Toggle` | ~5f | ~10x | 15.75% frames |
| `Pause::GtPhase` | ~5f | ~10x | 12.69% frames |
| `BitFS::PyramidOscillate` | ~50f | ~1x | 295/38,057 (0.78%) |
| `Inverse::DynGeo` | ~80f | ~0.6x | 477/97,296 (0.49%) |

### Fix

Added `COST_MIN_FRAMES = 24.0` — a minimum effective cost floor applied universally in `allocate_frames`:

```rust
let cost = (s.frames as f64 / n).max(COST_MIN_FRAMES);
*weight = (budget / *weight) * (typical / cost);
```

**Properties (all verified by unit tests):**
- **500f/+5 hog**: `max(500, 24) = 500` — no change, still crushed to ~12% frame share ✓
- **200f/+40 strong arm**: `max(200, 24) = 200` — no change, still boosted to ~70% ✓
- **3f/+0.2 micro-churn**: `max(3, 24) = 24` — deflated from ~57% to <25% frame share ✓
- **50f/+2.5 physics**: `max(50, 24) = 50` — no change, gets the majority of budget ✓

Zero hardcoded directive names. Zero holonomic assumptions. Purely empirical.

### Tests

Two new unit tests in `ga.rs`:
- `cost_min_prevents_micro_churn_domination`: 3f micro-churn < 25% vs 50f physics
- `cost_min_all_three_regimes`: hog crushed, strong boosted, micro-churn prevented

---

## Part 2 — BitFS v19 Lens Scoping & v18b Physics Wiring

### A. Lens Bloat Fixes (`bitfs_0xa_jp.json`)

1. **`BitFSPyramidTrackPauseGt`** (was 16v, 56% of cells): Moved center from `(-1780, -3000, -220)` to `(-1100, -2900, -100)` r=450. Now covers ONLY Track 85 boarding window; Pyramid 1 center at (-1945, -2918, -715) is 1045u from new center — well outside the 450u radius.

2. **`BullyTrackEscort`** (was 5v, 43%): Changed `min_x` from `-2300` to `-1100`. Silent once Mario/Bully is on Pyramid 1 or in OOB territory (x < -1100).

3. **`BitFSBullyOobBattery`**: Added `directive_weights` overrides:
   - `Mario::Settle: 0.5`, `Rng::Toggle: 0.5`, `Pause::GtPhase: 0.5` (micro-churn suppressed)
   - `BitFS::PyramidOscillate: 28.0`, `Inverse::DynGeo: 22.0`, `Tech::SquishCancel: 24.0` (physics boosted)

### B. v18b Extraction & 3.00x Re-Bounce (`bullyfst.rs`)

New constants wired from Neon #2's Frame-0 verified milestones:

| Constant | Value | Source |
|---|---|---|
| `GOLDILOCKS_KB_MIN/MAX` | `[-22.0, -9.0]` | v18 live 7-hit charge data |
| `EXTRACT_HITBOX_TOP` | `-2948.0` | `-3071 + 123` (sSmallBullyHitbox.height) |
| `STEEP_SQUISH_RELEASE_FACTOR` | `4.132` | SM64 decomp `act_squished` exit |
| `REBOUNCE_MULTIPLIER` | `3.00` | `4.132 * (53/73)` per cycle |
| `PU_LIFT_MIN_MULTIPLIER` | `85` | PU(0,+170) clears Upper Deck |
| `PU_SPEED_THRESHOLD` | `65536.0` | 1 PU per frame |

New functions:
- `cycles_to_pu_speed(v0, target)` → 7 cycles from 61.65 to 134,800 u/f
- `speed_after_rebounces(v0, n)` — speed after n re-bounce cycles
- `in_goldilocks_band(hit_mfv)` — safe knockback band check

### C. Atlas Directive Wiring

`BitFSBullyOobBattery` now hosts 3 bound directives (was 1):
1. SE tilt DynGeo (existing, `nx=0.38, nz=0.38`) — OOB activation
2. Extraction tilt DynGeo (new, `nx=0.34, nz=0.42`) — dip Pyramid 1 below bully's `object_step` test point
3. Goldilocks GoTo (new, Box `[-2100,-3050,-500] → [-1700,-2900,-300]`) — position Mario in safe knockback zone

---

## Verification

| Test suite | Result |
|---|---|
| `cargo test -p obrrt-objectives --lib` (bullyfst) | 17 passed (10 existing + 7 new) |
| `cargo test -p venturi --lib` (ga.rs + all) | 287 passed (285 existing + 2 new) |
| `cargo test --test bitfs_0xa_v17` | All passed |
| `cargo test --test bitfs_0xa_v18` | All passed |
| `cargo test --test bitfs_0xa_v19` | 10 passed (all new) |
| `cargo test --test bitfs_0xa_upper` | All passed |
| `cargo test --test bitfs_0xa_squish` | All passed |
| Atlas validation (`validate_all_shipped_atlases`) | 0 errors |
| `audit-atlas` vs v18b (root fallthrough) | 0f (PASS) |
| `audit-atlas` vs v18b (loop pct) | 3.03% (expected: v18b is a 7,118f battery-loop movie) |
| `audit-atlas` vs v18b (dead lenses) | 4 (UpperDeck/PipeApproach/PyrSwing/Pyr2Tilt — areas v18b never reaches) |

---

## Files Changed

| File | Change |
|---|---|
| `venturi/engine/src/ga.rs` | `COST_MIN_FRAMES=24.0`, `allocate_frames` cost floor, 2 unit tests |
| `venturi/objectives/src/inverse/bullyfst.rs` | v18b constants, 3 functions, 7 unit tests |
| `venturi/engine/atlases/bitfs_0xa_jp.json` | v19 lens scoping, OOB battery directives + weights |
| `venturi/engine/tests/bitfs_0xa_v19.rs` | 10 integration tests (new file) |
| `venturi/docs/FABLE_BITFS_V19_AND_GA_CMIN.md` | This document |
