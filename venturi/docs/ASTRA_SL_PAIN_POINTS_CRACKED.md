# US SL 100 coins — dupe timing and the west harvest

**No WR or merged exit.** The new k42 line reaches Red #6 at f101797 with 79 → 81. It is 14 yellows short of the one-drop route. A pre-dupe wiggle restores **29 active bags at k46** and yields a second seed at f101632. No candidate qualified for the suffix, save skip, VI score or boot twin. US v135 passed Frame-0 verification with Grand Star first_hit 128777.

## What actually changed

F follows F inputs. Aligned continues the supplied f101628 seed with v135 from index 101650. The new k42 line uses the v123b west approach, which differs from the previous hop at index 101600. All steering plans start before f101714. Camera inputs were preserved from each guide.

| WASM replay | Landing | Coins at 101714 | 101726 | 101741 | 101786 | Red #6 |
|---|---:|---:|---:|---:|---:|---|
| v135 | 101650 | 37 | 47 | 62 | 89 | 101813, 93 → 95 |
| Aligned | 101628 | 43 | 52 | 57 | 65 | 101791, 65 → 67 |
| West k42 | 101628 | 51 | 62 | 70 | 79 | 101797, 79 → 81 |
| Wiggle k46 plus arc | 101632 | 35 | 42 | 55 | 69 | 101809, 69 → 71 |

The proposed east and west groups barely exist at landing. At f101628 on the supplied seed, 27 bags are within 2 XZ units of (−2400,−4200). Rounded pool map follows. Full precision XYZ for each slot is in the first row of `astra_crack_phases.jsonl`.

| X, Z | Slots |
|---|---|
| −2259, −3623 | 73 |
| −2404, −4191 | 89 |
| −2401, −4200 | 74, 76, 77, 78, 79, 81, 84, 86, 90, 95, 103, 104, 111, 112 |
| −2400, −4200 | 113, 114, 115, 116, 117, 118, 119, 123, 126, 137, 141, 156, 165 |

The active count jumps from 1 to 29 at 101606. On v135 it goes 1 → 3 → 5 → 29 at 101626–628. Both have 29 at landing. The earlier [48-coin stall](ASTRA_SL_K42_PRE1714_WR.md) belongs to a particular turn. Aligned bursts at 101706 and then 101728. The new west line collects through that interval even though its bursts skip from 101695 to 101729.

**The loss moves to the return crossing.** At 101741 the west line has 50 moving yellows and seven unburst bags versus 83 yellows and two bags on v135. In the exit-side region X > −2300 and Z < −3950 the counts are 8 versus 16. West collects its last yellow at 101776. Over 101777–796 the closest moving yellow is 389 XZ units away, well outside 137. V135 bursts four more bags at 101716, 719, 722 and 725 and collects 27 yellows in (101741,101786]. A 62-coin target alone admits a poor return path.

## Timer and controller experiments

The k42 prefix already leads v135 by 22 inputs before act selection. I use k = 42 + neutral waits at index 100972, equivalent to v135 index 100994. That makes zero offset k64 on this scale. The census includes every delay 0–22 so it also covers the proposed k60 convention. A delayed k42 prefix retains its own castle RNG. The reference column below uses the v135 guide after the wait on that prefix. It is a different control from full v135.

| k | 43 | 44 | 45 | 46 | 47 | 48 | 49 | 50 | 51 | 52 | 53 | 54 | 55 | 56 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Aligned bags | 6 | 15 | 16 | 18 | 14 | 3 | 4 | 17 | 2 | 11 | 6 | 8 | 13 | 8 |
| Reference bags | 6 | 7 | 12 | 6 | 6 | 3 | 11 | 10 | 9 | 11 | 7 | 14 | 11 | 10 |

On aligned k46, 3158 midlevel stick1/wiggle2 options over [101590,101690) peaked at 51 coins by 101790. Moving the bank back to [101510,101590) gave 2482 rows. At 101555–556, (47,73),(47,82) → (49,73),(45,82) produces 4, 6, 29 bags at 101608–610 and 60 coins before Red #6 at 101795. This explains why the late edits missed the layout. The shell pose alone fails to predict the dupe.

The existing RTX PyTorch planner used 531441 lanes per grid and US WASM replayed the first 64. Starting on aligned k42 at 101628 projected 69 by the deadline and yielded 45 live. On the west guide at 101709 the live peak was 77 at 101797. The 2529-row [101628,101708) bank raised that to 79 at the same frame with stick Y −1 at 101645. On k46 from 101680 the live peak was 68 at 101809. A 1558-row [101630,101680) bank raised it to 69 with X +2,−2 at 101645–646. These are sample maxima. Future bursts change when the shell path changes.

## Coin budget

The local US port's SL area 1 macro list, level script and behavior loot fields give **89 nominal coin value before duplication**. Eleven singles plus a five-coin line, eight reds worth 16, eleven Spindrifts worth 33, four Mr. Blizzards worth 12, two bags worth 10 and one Fly Guy worth 2. This is a source inventory. Actual spawned loot varies. The igloo is area 2. Between Red #6 and the eastern burst on v135 the nearest loaded ordinary yellow was 3976 XZ units away.

The arithmetic is 93/92/91 before Red #6 for 1/2/3 extra yellows. V135 bursts three at 101878, takes Red #8 at 101939 and collects one at 101943. At 101942 the three XZ distances are about 137, 628 and 555. Mario freezes at 101943 with two drops still live. On the prior 83-coin diagnostic, 889 midlevel options over [101853,101882) gave 683 sequences of 80 → 82 → 83 and none reached 84 by 101950. **One** is the observed maximum here. This does not exclude a different scatter.

## Reproduction and artifacts

The worktree and main workspace both have `runs/ds_swarm/shared_notes/astra_crack_*`. Four US zero-RAM-edit movies passed CLI verification at 89 stars, first_hit 100490. Coin splits and slot 27 removal come from separate WASM traces with camera bit 4 set. The four event CSVs use suffixes k, w, red42 and red46. The phase JSONL includes all 46 controls and the k46 wiggle.

```bash
w=/workspaces/sm64-combined
v=$w/sm64-AI-binds/venturi
d=$v/runs/ds_swarm/shared_notes
p=$w/sm64-binds/python/.venv/bin/python
rom=$w/sm64-binds/baserom.us.z64
r=$d/us_v135_cf4_120star_128778_nosave_FRAMES_WR.m64
s=$d/seed_k42_30bags_101628.m64
o=$(mktemp -d)
$p tools/gpu_matrix/sl_phase_census.py "$rom" "$s" "$r" "$o/phases.jsonl" --export "$o/guides"
$p tools/gpu_matrix/sl_phase_prefixes.py "$rom" "$d" "$o/guides" "$o/built"
cmp "$o/guides/landing.m64" "$d/astra_crack_k46_29bags_101632_cf4.m64"
cmp "$o/built/far62.m64" "$d/astra_crack_k42_far62_101726_cf4.m64"
cmp "$o/built/red42.m64" "$d/astra_crack_k42_red6_101797_81c_cf4.m64"
cmp "$o/built/red46.m64" "$d/astra_crack_k46_red6_101809_71c_cf4.m64"
(cd "$v" && for m in "$d"/astra_crack_*.m64; do
  python3 tools/venturi_cli.py verify "$m" --rom us --expect-stars 89 || exit 1
done)
```

## Two-stage handoff for a future authorized run

Use the full US atlas unchanged. In Course_SL retain Stage grid 8, coin_step 10, Pareto and supply signature. Far uses SLMeadowHarvest with pop_tiers true and coin_tier false (4 values). Near uses SLMeadowLastCoin at 85–99 (5 × 3 values). Keep slot 27 live in both goals. The CLI parser accepted both and the v135 trace first met them at 101741 and 101804. The west prefix meets only the first at 101726. Prefer far exports with at least 16 exit-side yellows at 101741 when replayed through that point. This is a diagnostic benchmark from v135, not a proven requirement.

These commands were **not launched**. For a future session with search enabled, complete preflight and audit first. Dry-run each command before launching. Stop on dead or flickering SL lenses, bloat, stalls or failed verification. The second command is independently runnable on the verified west seed. Substitute the far export and its actual length when a better layout passes.

```bash
a=engine/atlases/star120_us.json
python3 tools/venturi_cli.py audit-atlas "$a" "$r" --rom us
python3 tools/venturi_cli.py run "$a" 5 --rom us --threads 16 --no-gpu \
  --seed "$d/astra_crack_k46_29bags_101632_cf4.m64" --trial-from 101632 \
  --trial-goal 'coins:62@10.1+box:-2960,1050,-3750,-2350,1250,-3300+keep:27:0x7fb210' \
  --expect-stars 89 --out runs/astra_sl_far -- --guide-m64 "$r" \
  --guide-from 101650 --guide-to 101741 --corridor off --max-save-mb 256
python3 tools/venturi_cli.py diagnose runs/astra_sl_far
python3 tools/venturi_cli.py run "$a" 5 --rom us --threads 16 --no-gpu \
  --seed "$d/astra_crack_k42_far62_101726_cf4.m64" --trial-from 101726 \
  --trial-goal 'coins:93@10.1+box:-1120,900,-5350,-700,1160,-5030+keep:27:0x7fb210' \
  --expect-stars 89 --out runs/astra_sl_near -- --guide-m64 "$r" \
  --guide-from 101741 --guide-to 101813 --corridor off --max-save-mb 256
python3 tools/venturi_cli.py diagnose runs/astra_sl_near
```

The near goal is a lower bound. Reject overshoots for the one-yellow route and verify the actual 93 → 95 contact by 101813 before attempting the merge.
