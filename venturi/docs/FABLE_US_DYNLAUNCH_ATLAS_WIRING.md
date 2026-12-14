# US DynLaunch Atlas Wiring — `star120_us.json`

Branch: `fable/us-rr-wf-ttc-dynlaunch-wiring`
Date: 2026-12-14

## Problem

Live RR:S2 search showed `Inverse::DynLaunch` eligible 591 times but tried only
7 times. `RrCarpet::Ride` stole 161 tries with 0 met (broken_directives), and
`Inverse::DynLaunch` returned `Other=62` rejects from carpets in action 1
(waiting, pre-move). Additionally, WF/TTC/HMC had no `DynPlatformRide` lenses
wired for ledge-grab-free dynamic platform launches.

## Fixes

### A. RR Carpet `Inverse::DynLaunch` Starvation

1. **`directive_weights`:** Set `RrCarpet::Ride: 0.0` (from 0.5) to stop broken
   directive from stealing budget. Added `Inverse::DynLaunch: 35.0`.
2. **Bound directive weight:** Boosted `RRTransferLaunch` and `RRHouseLaunch`
   bound `Inverse::DynLaunch` weight from 8 → 35.
3. **Action-1 gate (`dyn_platform.rs:70`):** Changed track platform gate from
   `matches!(o.action, 0 | 4)` to `matches!(o.action, 0 | 1 | 4)` so carpets
   in action 1 (waiting) return `None` from `phase()`, preventing
   `PlatformForecast::live()` from getting a `None` forecast and producing
   `Other` rejects.

### B. New `DynPlatformRide` Lenses (Zero Bloat)

All new lenses: `grid_log2: 0`, 9 values (phases 0–8), `bound_directives` with
`Inverse::DynLaunch` weight 30–35, `horizon: 120`.

| Lens | Level | Behavior | Slot | `silent_if_star` | Dest |
|---|---|---|---|---|---|
| `WFTowerLaunch` | 24 (WF) | `bhvWfSolidTowerPlatform` | 127 | `WF:2` | (570, 4715, -226) r=200 |
| `TTCElevatorLaunch` | 14 (TTC) | `bhvTTCElevator` | — | `TTC:7` | (200, -1400, -600) r=250 |
| `HMCElevatorLaunch` | 7 (HMC) | `bhvHmcElevatorPlatform` | 109 | `HMC:7` | (-3533, -700, -7040) r=250 |

### C. `directive_weights` / `directive_rules` Updates

- **WF (L24):** Added `directive_rule` with `min_y: 3200, missing_stars: ["WF:2"]`
  → `Inverse::DynLaunch: 35.0`
- **TTC (L14):** Added `Inverse::DynLaunch: 20.0` to base `directive_weights`
- **HMC (L7):** Added `Inverse::DynLaunch: 20.0` to base `directive_weights`
- **RR (L15):** Added `Inverse::DynLaunch: 35.0` to `directive_weights`,
  zeroed `RrCarpet::Ride: 0.0`

## Regression Tests (`engine/tests/us_dynlaunch_atlas.rs`)

| Test | What it checks |
|---|---|
| `validate_star120_us_atlas` | Full atlas validation: 0 errors |
| `new_dynplatformride_lenses_zero_grid` | All 5 DynPlatformRide lenses: `grid_log2==0`, `<=9v`, valid `Tree::load`, no spatial grid, has `Inverse::DynLaunch` binding |
| `new_dynplatformride_silent_if_star_gates` | Correct `silent_if_star` for each lens |
| `rr_directive_weights_dynlaunch_boosted` | RR `Inverse::DynLaunch >= 30.0`, `RrCarpet::Ride == 0.0` |
| `rr_bound_directive_weights_boosted` | RR bound directive weight >= 30 |

## Verification

- `cargo test -p obrrt-core -p obrrt-objectives -p objective-scattershot -p venturi --lib`: **287 passed**
- `cargo test -p venturi --test us_dynlaunch_atlas`: **5 passed**
- `cargo test -p venturi --test dyn_platform_launch`: **9 passed** (no regressions)
- `validate_atlas_str("star120_us.json")`: **0 errors, 0 warnings**

## Files Changed

- `venturi/engine/atlases/star120_us.json` — RR fixes + WF/TTC/HMC new lenses
- `venturi/scattershot/src/objectives/dyn_platform.rs` — Action-1 gate fix
- `venturi/engine/tests/us_dynlaunch_atlas.rs` — New regression test file
- `venturi/docs/FABLE_US_DYNLAUNCH_ATLAS_WIRING.md` — This report
