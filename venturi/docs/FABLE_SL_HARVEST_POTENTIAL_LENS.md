# Fable #15: Wire `coins_potential` into `SLMeadowHarvest` archive lens

Credit: community SL 100c meadow brute-forcer (`sm64_us_gfxtest_260125`).

## Problem

Astra #74 (`90d8b49`) added `shell_route::coins_potential` (banked coins +
active `bhvMovingYellowCoin` in the meadow box) to the sweep objective's
scoring, but the archive lens `SLMeadowHarvest` in `lenses120.rs` still
activated only at 30 banked coins. Early intangible-window states (10–29
banked coins) with high moving-coin potential were lost — the archive could
not retain separate branches by potential alone.

## Changes

### `lenses120.rs` — `SLMeadowHarvest` struct + value()

Added `potential_tiers: bool` (default `false`). When enabled:

1. Object iteration now also counts `bhvMovingYellowCoin` specifically in
   the meadow box (`moving_in_meadow`).
2. `coins_potential = st.coins + moving_in_meadow`.
3. Three coarse tiers: `<60` (0), `60..139` (1), `>=140` (2).
4. Final value = `harvest_tier * 3 + potential_tier` — at most `4 × 3 = 12v`.

The new branch fires after the harvest-tier computation and before
`cloud_tightness`, so the two modes are mutually exclusive in practice
(configured by the atlas).

Zero spatial grids. Zero seeds / `gt` phases. 100% silent outside the
meadow, after `SL:7`, when not on shell, or when fewer than 4 moving
yellows exist.

### `star120_us.json` — US atlas

Updated `SLMeadowHarvest` params:
- `min_coins`: 30 → 10 (matches meadow entry with Moneybag pops).
- Added `"potential_tiers": true`.
- Updated `doc` to reference `coins_potential` and `sm64_us_gfxtest_260125`.

### `engine/src/tests.rs`

Updated `us_meadow_handoff_keys_the_live_red_approach` assertion from
`(30..=69)` to `(10..=69)` to match the lowered `min_coins`.

### `engine/tests/us_sl_meadow_potential.rs`

Added `archive_potential_tiers_fire_early_and_bounded`:
- Loads k42 seed (`seed_k42_30bags_101628.m64`), plays 110 frames.
- Verifies `SLMeadowHarvest` fires BEFORE 30 banked coins.
- Verifies all 3 potential tiers (`<60`, `60..139`, `>=140`) are hit.
- Verifies total cardinality ≤ 12.

### `lenses120.rs` unit test

Added `potential_tiers_12v_and_distinguishes_buckets`:
- Exhaustive sweep over coin/loose combinations.
- Asserts `<= 12v`, range `0..12`, correct tier bucketing (`%3`).
- Verifies all 3 tiers reachable before 30 banked coins.
- Confirms silence below `min_coins`.

## Verification

| Suite | Result |
|---|---|
| `cargo test -p objective-scattershot --lib` | 257 passed |
| `cargo test -p venturi --lib` (incl. `v109`, `v113`, `us_meadow_handoff`, `validate_all_shipped_atlases`) | 285 passed |
| `cargo test -p venturi --test us_sl_meadow_potential` | 5 passed |
| `audit-atlas star120_us.json` (v135 ref) | PASS: 0f root, 0.98% loops, 0 dead/flicker RNG, `SLMeadowHarvest` active 0 dead 0 flicker |
| `star120_jp.json` | Untouched — no changes needed |

## Cardinality

| Mode | Formula | Max values |
|---|---|---|
| `potential_tiers` (new) | `harvest(0..3) × 3 + potential(0..2)` | 12v |
| `pop_tiers` only | `harvest(0..3)` | 4v |
| default + `coin_tier` | `harvest(0..3) × 2 + coin(0..1)` | 8v |
| `cloud_tightness` | `harvest(0..3) × 3 + spread(0..2)` | 12v |

No search was launched. No timesave claimed.
