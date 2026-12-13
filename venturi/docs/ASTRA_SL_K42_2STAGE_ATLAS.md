# US SL k42 shell harvest and Red #6

**Target** — collect 93 → 95 at Red #6 by f101813. No search or new timesave is claimed.

## What changed

The v140 log ends at 108,998 cells. Harvest keyed 46,634 (42.8%) despite having only four values. Its 10–99 coin window, 2,000-unit reach outside the box and lack of a shell requirement kept it active across several phases. The archived run lacks its stats file, so use the final log total for the denominator.

| US lens | Active window | Key |
|---|---|---|
| SLMoneybagDupe | Through 29 coins near the bags | Existing phase and supply, ≤16 values |
| SLMeadowHarvest | 30–69, riding inside the meadow, ≥4 moving yellows loaded | Four loose supply tiers |
| SLMeadowRed6Exit | 70–93, riding with five reds, x > −2000, live red in range | 70–84 / 85–92 / 93 × moving toward the red within 60° or otherwise, six values |

Stage grids, Pareto, supply signature and the 15-value LastCoin lens are unchanged. The exit key separates opposite headings even at the same 88-coin position. Neither new gate adds a grid.

From 60 coins, `Coins::ShellMeadowSweep` uses the nearest uncollected red within 3,600 horizontal and 500 vertical units on the SL shell return. Both multi-bag passes and density scoring filter pickups to a corridor toward that red. The score charges for detours and ETA includes distance remaining. At 93 the shell aims directly at the red. A final pass starting at 85–93 rejects overshooting 93 with five reds. The steering uses live objects, with no fixed pad sequence, object slot or RNG seed.

## Checks

- Across the same 3,100 Course_SL replay frames, Harvest fell from 113/718 distinct buckets (15.7%) to 43/714 (6.0%). Red6Exit keyed 13/714 (1.8%). The 89-star SL visit had 16 controllable loops versus 14 before. A live search is still needed to measure the 40% cell-share guardrail.
- US validation passed with 350 lenses, 49 stages, zero errors and zero warnings.
- Full v135 `atlas_audit tas` with standard post-menu counting, `--max-root-frames 0 --max-loop-pct 1.0`, exited 0. Root fallthrough stayed at 0f. Controllable loops went from 742 to 744 of 75,583 (both 0.98%). The printed strict zero-loop label says FAIL for any nonzero count.
- Harvest, Red6Exit, LastCoin and MoneybagDupe were active with zero flickers. Dead lenses stayed at 27 and flickering lenses fell from 22 to 21. Only SLMoneybagDupe left the warning list. Pre-existing SLShellNear and SLShell remain dead on this reference.
- `cargo test --locked -p obrrt-objectives -p venturi` passed with 667 passed, 14 ignored and zero failures. Frame-0 CLI verification passed with zero RAM edits for the 89-star seed (first hit 100490) and v135 (120 stars, Grand Star first hit 128777).

## Post-merge command

Run from the main `venturi/` directory after preflight and review of the SL warnings. Dry-run first. The second invocation starts the ten-minute trial. The seed and guide start at their respective shell landings.

```bash
d=runs/ds_swarm/shared_notes
out=runs/us_k42_2stage_red6_95c
run_sl_red6_trial() {
  python3 tools/venturi_cli.py run engine/atlases/star120_us.json 10 \
    --rom us --threads 12 --rng-seed 401 "$@" \
    --seed "$d/seed_k42_30bags_101628.m64" --trial-from 101628 \
    --trial-goal 'coins:95@10.1+box:-700,900,-5400,-300,1150,-4950' \
    --expect-stars 89 --out "$out" -- \
    --guide-m64 "$d/us_v135_cf4_120star_128778_nosave_FRAMES_WR.m64" \
    --guide-from 101650 --guide-to 101815 --corridor off \
    --only-kinds Coins::ShellMeadowSweep,Shell::Drive --max-save-mb 256 --ts-frontier
}
run_sl_red6_trial --dry-run && run_sl_red6_trial
python3 tools/venturi_cli.py diagnose "$out"
```

Stop on bloat, stalls or failed verification. The box checks a lower bound. Verify the actual 93 → 95 red contact, frame and camera bit 4 before attempting a splice. Only a full Frame-0 Grand Star first hit earlier than 128777 beats v135.
