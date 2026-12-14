# US SL k=42 Exit-Funnel Corridor Bias

## Problem

On the US k=42 seed, the shell planner finishes the 93rd coin at (-1835, -4205),
1,723u from Red #6 (-529, -5329). The final exit leg takes 27f vs v135's 9f,
because the density pull from scattered coins overwhelms the approach-to-exit
bias during the last 10-25 coins of the sweep.

The root cause is that the existing `ramp` term in `steer()` only activates
below `TOUR_MAX_NEED=8` coins remaining, but the exit corridor matters over a
wider range.

Additionally, the `SLMeadowLastCoin` lens had 93% cell bloat on US ROM because
`min_coins=85` mapped coins 85-93 all to tier 0 via `last_coin_rem_tier5()`.

## Changes

### 1. Exit-funnel approach bias (`shell_route.rs`)

Added `FUNNEL_MAX_NEED=25` constant. In `steer()`'s harvest scoring, the `home`
term now uses `(ramp + funnel) * approach` instead of `ramp * approach`:

```
let funnel = (1.0 - left as f32 / FUNNEL_MAX_NEED as f32).max(0.0);
```

Properties:
- At `need > 25`: funnel = 0, no change from pre-funnel behavior
- At `need = 15`: funnel = 0.4, combined weight = 1.15 (vs 0.69 without funnel)
- At `need = 1`: funnel = 0.96, combined weight > 1.9
- Never exceeds 1.0 alone; monotonically increases as need decreases
- Zero new parameters, no hardcoded positions, fully general

The funnel's effect is cumulative: each steer call shifts direction slightly
toward the exit, so coins collected in the last 25 are biased toward the exit
corridor. Single-call effect is small (density dominates locally), but over
100+ frames the trajectory bends measurably.

### 2. SLMeadowLastCoin lens debloat (`star120_us.json`)

Raised `min_coins` from 85 to 91 (US atlas only, JP unchanged). With the new
threshold, `last_coin_rem_tier5()` maps to all 5 tiers distinctly across the
91-99c endgame, keeping 15 cells (5 tiers x 3 red buckets) well below the 40%
guardrail.

### 3. ROM-aware engine tests (`tests.rs`)

Updated v109 and v113 engine tests with US-specific silence assertions and
coin-count thresholds to match the `min_coins=91` change on US while preserving
the original `min_coins=85` behavior on JP.

## Tests

### Unit tests (`shell_route.rs`)
- `exit_funnel_strengthens_approach_weight`: verifies funnel arithmetic
- `exit_funnel_home_exceeds_one_pickup_near_tour`: verifies the combined weight
  beats a horizon-discounted pickup

### Integration tests (`us_sl_k42_exit_funnel.rs`)
- `exit_set_from_landing_and_need_decreases`: exit is set from landing,
  need decreases through the sweep
- `steer_produces_picks_in_endgame_with_exit`: steer works in funnel range
- `funnel_range_scenes_produce_steer_output`: all funnel-range scenes steerable

### Existing tests (all pass)
- 439 obrrt-objectives lib tests
- 281 venturi lib tests (including v109, v113, us_meadow_handoff)
- 3 us_sl_k42_fable integration tests

## Search command

```bash
python3 tools/venturi_cli.py run engine/atlases/star120_us.json 10 \
  --rom us --threads 16 \
  --seed runs/ds_swarm/shared_notes/seed_k42_30bags_101628.m64 \
  --out runs/us_sl_k42_funnel \
  --trial-from 101628 --trial-goal stars:94+SL:7 \
  --expect-stars 94 --dry-run \
  -- --guide-m64 runs/ds_swarm/shared_notes/seed_k42_30bags_101628.m64 \
     --guide-from 101628 --guide-to 101900 --max-save-mb 256
```

## Files changed

| File | Change |
|------|--------|
| `objectives/src/extra/collectibles/shell_route.rs` | `FUNNEL_MAX_NEED=25`, modified `home` term, 2 unit tests |
| `engine/atlases/star120_us.json` | `SLMeadowLastCoin.min_coins` 85 -> 91 |
| `engine/src/tests.rs` | ROM-aware v109/v113 assertions |
| `engine/tests/us_sl_k42_exit_funnel.rs` | 3 integration tests (new file) |
| `docs/FABLE_US_SL_K42_EXIT_FUNNEL.md` | This document |
