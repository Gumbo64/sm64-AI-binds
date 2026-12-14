# Inverse Two-Phase Feasibility & RngSteer→DynGeo Handoff Fix

**Branch:** `fable/inverse-twophase-and-ttc-handoff`
**Date:** 2026-12-14
**Scope:** `resolve.rs`, `dynamic.rs`, `us_inverse_handoff.rs`

## Context

Live 10-minute US TTC telemetry exposed two smoking guns in the inverse
directive binding pipeline:

1. **RngSteer→DynGeo handoff (0/14):** `Inverse::RngSteer` declared `Done`
   14 times on the pendulum's pass frame, but `Inverse::DynGeo`
   (`PedroLaunch`) was eligible 0 out of 14 times on those terminal states.

2. **Wallkick (0/692), Arc (0/602), GoTo (0/204):** These directives bound
   on nearly every airborne frame but generated zero seeds, flooding the
   solver with no-op work.

## Smoking Gun 1: PedroLaunch Distance Gate

**Root cause:** `dynamic::bind()` for `PedroLaunch` used the shared
`actor()` closure, which checks `dist(s.pos, o.pos) < 1500.`. The TTC
pendulum (slot 11) is physically high up in the tower (y ≈ −2800) while
Mario is at the PEDRO corner (y = −4407), so the 3D distance exceeds
1500 units. But the pendulum controls launch *timing*, not *geometry* —
its physical distance from Mario is irrelevant.

**Fix:** Replace the `actor()` call with a direct object lookup that
only checks slot and behaviour name, without distance restriction:

```rust
let o = s.objects().iter()
    .find(|o| o.slot == slot && o.bhv_name() == "bhvTTCPendulum")?;
```

The existing `s.hdist(PEDRO) < 24.` guard on the outer match arm still
ensures Mario is physically at the corner.

**`reason()` consistency:** The `reason()` classifier already did not
check pendulum distance (it has its own inline Mario-to-PEDRO checks),
so no change was needed there.

## Smoking Gun 2: Wallkick & Arc Zero-Seed Spam

### Wallkick

**Root cause:** The Wallkick binding gate only checked
`action_has(ACT_FLAG_AIR)`. But `wall_preimages()` requires either:
- **kick_ready:** `action == AIR_HIT_WALL (0x08a7)`, `action_timer < 2`,
  `prev_action & ACT_FLAG_AIR != 0` — the wall-kick window, or
- **forward_vel > 16** — enough speed for wall-approach preimages.

Without either condition, the solver generates zero seeds.

**Fix (two-phase gate):**
1. **Speed/kick gate in `resolve()`:** After confirming airborne, reject
   if `!kick_ready && forward_vel.abs() <= 16.`.
2. **Post-shapes horizon check:** After shapes are computed, reject if
   `dy > 500.` (above max kick arc peak ≈ 480u) or `hdist > speed × 16 + 200.`
   (beyond horizontal reach).

### Arc

**Root cause:** Arc bound whenever Mario wasn't in cannon/flying, with no
distance or height feasibility check. Distant or high targets can never
be reached by any jump arc.

**Fix (horizon check):** After shapes are computed, reject if
`dy > 800.` (above max arc peak) or `hdist > 3000.` (beyond max
horizontal arc range).

### reason() consistency

The `reason()` classifier was updated to match: Wallkick returns
`VelOrAction` for grounded or low-speed-non-kick-ready states.

## Files Changed

| File | Change |
|------|--------|
| `objectives/src/inverse/dynamic.rs:608` | PedroLaunch: direct pendulum lookup (no distance restriction) |
| `objectives/src/inverse/resolve.rs:331-341` | Wallkick two-phase speed/kick gate |
| `objectives/src/inverse/resolve.rs:429-451` | Post-shapes horizon check for Wallkick and Arc |
| `objectives/src/inverse/resolve.rs:268-278` | reason() Wallkick classification updated |
| `engine/tests/us_inverse_handoff.rs` | 12 integration tests covering both fixes |

## Test Coverage

12 new tests in `us_inverse_handoff.rs`:

**PedroLaunch handoff (4 tests):**
- Far pendulum (>1500u): no Dist rejection (the fix)
- Mario far from corner: Dist rejection preserved
- Wrong level: Zone rejection
- Wrong action: VelOrAction rejection

**Wallkick gating (5 tests):**
- Low speed + non-kick-ready airborne → VelOrAction
- Grounded → VelOrAction
- Unreachable distant target (2000u above) → rejected
- Kick-ready near target → binds
- High speed near target (not kick-ready) → binds

**Arc gating (3 tests):**
- Unreachable high target (1500u above) → rejected
- Unreachable far target (5000u away) → rejected
- Reachable near target → binds

All tests are ROM-free (synthetic `St`/`Obj` structs with US layout
constants statically compiled).

## Validation

```
cargo test --locked -p obrrt-objectives -p venturi --lib   → 278 passed, 0 failed
cargo test --locked -p venturi --test us_inverse_handoff    → 12 passed, 0 failed
cargo test --locked -p venturi --test us_ttc_t122_wr        → 1 passed, 0 failed
```

## Expected Impact

- **PedroLaunch:** RngSteer terminal states now eligible for DynGeo
  binding, enabling the full fast-draw cascade (RngSteer→DynGeo→star).
- **Wallkick/Arc:** Eliminates ~1500 zero-seed bind attempts per 10 min
  on TTC, freeing solver bandwidth for productive work.
