# Fable #18: US SL k=42 Odd-Parity Closer

**Branch:** `fable/us-sl-k42-odd-parity-closer`
**Target:** `-22f` US 120★ WR (`128,756f`), closing the 22–53f SL:100c meadow gap.
**Predecessors:** Neon #2 (`b3c1ac1`, Exact Cutscene Merge Law), Astra #76 (staggered seed), Fable #14 (Red #6 close).
**Credit:** Community SL 100c meadow brute-forcer `sm64_us_gfxtest_260125`.

## Problem

The Exact Cutscene Merge Law (proven by Neon #2) shows that `dt = F_100c - F_red8`:
- `dt ∈ {0,1,2,3}` → TWO serial cutscenes: 101f + 115f = **+115f penalty**
- `dt = +4` → ONE merged cutscene: 101f (the RedStarCtrl timer ticks 4 times before 100cStar freezes it)

**Even parity** (94c at Red #6 → 96c → 98c → Red #8 = 100c, `dt=0`) is a trap — it looks 4–6f faster in raw meadow sweep time but loses 115f in cutscenes.

**Odd parity** (93c at Red #6 → 95c → 97c → Red #8 = 99c → Spindrift coin 4f later = 100c, `dt=+4`) is the only path to the single-cutscene merge.

The old `SLMeadowLastCoin` lens (`coin_tiers=5`) lumped 91–94c into the same tier 0, so a faster even-parity 94c path could overwrite a slower odd-parity 93c path in the archive. The search would then be stuck: the ETA marks 94c as Lost (coins > 93 with red_coins==5 means `sl_meadow_exit()` returns None), and the correct 93c path was evicted.

## Changes

### `lenses120.rs`
- **`last_coin_rem_tier6_parity()`**: New 6-tier variant that isolates 93c (ODD, tier 1) from 94c (EVEN, tier 0) and maintains odd/even separation through 97c/98c/99c. Total: 6 tiers × 3 red buckets = **18v ≤ 24v** (bloat limit).
- **`SLMeadowLastCoin`**: Added `coin_tiers=6` case dispatching to the parity-aware tier function.
- **`SLMeadowRed6Exit`**: Added `parity_above: Option<i16>` field. When `coins >= parity_above`, uses `coins & 1` (parity bit) instead of yaw-alignment as the second cell dimension. This prevents a misaligned-but-odd 93c state from being overwritten by an aligned-but-even 92c state.

### `star120_us.json`
- `SLMeadowLastCoin`: `coin_tiers` upgraded from 5 to 6.
- `SLMeadowRed6Exit`: Added `"parity_above": 93`.

### `shell_route.rs`
- **`projected_exit_at_speed()`**: Speed-aware exit projection using actual rider velocity instead of fixed 56 u/f, giving tighter funnel estimates when the shell is moving fast.
- **Urgency multiplier**: Final 3 coins (`left <= 3`) get 1.5× funnel weight, steering the shell more aggressively toward Red #6 when close.

### `tests.rs`
- Updated `v109_sl_course_anti_hijack_rules_and_last_coin_lens` expected values: US `5*3 → 6*3`.
- Updated `us_meadow_handoff_keys_the_live_red_approach` expected values: 6 → 5 (parity_above removes one alignment-dependent value at tier 2).

### `us_sl_k42_odd_parity.rs` (new integration test, 11 tests)
- Exact bucketing values for `last_coin_rem_tier6_parity` at 91–99c.
- Separation proof: 93c ≠ 94c, 97c ≠ 98c.
- tier6 vs tier5 regression: confirms tier5 lumps 93c/94c, tier6 separates them.
- `SLMeadowLastCoin` lens value separation with coin_tiers=6.
- Maximum 18 distinct values (bloat guard).
- `SLMeadowRed6Exit` parity_above=93 produces tier×2+parity=5 at 93c.
- Shell route exit projection bounds check.
- Structural odd/even parity path assertions.

## Tier6 Parity Bucketing

| Coins | Tier | Parity | Note |
|-------|------|--------|------|
| 91    | 0    | odd    | Pre-critical |
| 92    | 0    | even   | Pre-critical |
| 93    | **1**| **odd**| **Red #6 entry — single cutscene path!** |
| 94    | 0    | even   | Even trap (demoted to tier 0) |
| 95    | 2    | odd    | Past Red #6 |
| 96    | 2    | even   | Past Red #6 |
| 97    | 3    | odd    | Red #7 |
| 98    | 4    | even   | Red #8 even trap |
| 99    | 5    | odd    | Pre-100c |

## Turnkey Search Commands

### Phase 1: Odd-parity meadow sweep (93c at Red #6)
```bash
cd /workspaces/sm64-combined/sm64-AI-binds/venturi
python3 tools/venturi_cli.py run engine/atlases/star120_us.json 10 \
  --rom us --threads 16 \
  --seed runs/ds_swarm/master_live_120star_us.m64 \
  --out runs/us_sl_k42_parity_p1 \
  --trial-from 100500 --trial-goal stars:91+SL:5+SL:7 \
  --expect-stars 91 \
  -- --guide-m64 runs/ds_swarm/master_live_120star_us.m64 \
     --guide-from 100500 --guide-to 103000 \
     --max-save-mb 256
```

### Phase 2: Extended run (after Phase 1 shows progress in `diagnose`)
```bash
python3 tools/venturi_cli.py run engine/atlases/star120_us.json 15 \
  --rom us --threads 16 --allow-long \
  --seed runs/us_sl_k42_parity_p1/run/best.m64 \
  --out runs/us_sl_k42_parity_p2 \
  --trial-from 100500 --trial-goal stars:91+SL:5+SL:7 \
  --expect-stars 91 \
  -- --guide-m64 runs/ds_swarm/master_live_120star_us.m64 \
     --guide-from 100500 --guide-to 103000 \
     --corridor off --speed-explore 0.5 \
     --max-save-mb 256
```

### Post-search
```bash
python3 tools/venturi_cli.py diagnose runs/us_sl_k42_parity_p1
python3 tools/venturi_cli.py verify <export.m64> --rom us --expect-stars 91
```
