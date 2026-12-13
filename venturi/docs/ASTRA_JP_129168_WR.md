# JP 129168 WDW controller audit

**No verified record.** Power-on JP verification reproduced v136 at 120 stars on frame 127873 and Grand Star on 129176. The clean eight-frame splice with the v136 suffix failed both goals, ending in L11A2 at 100 stars and 95 coins. Its save scan found zero avoidable saves, Save & Quit at 2791 and 39090, and a forced save at 54635. No replacement, boot twin or full-game VI score was published.

## Where the replay diverged

Frames count completed polls. The [clean prefix](ASTRA_JP_120STAR_PROP_WR.md) already includes the SL dialog correction and edits at inputs 105184 and 109006. The latter is before the fourth WDW visit. SL S5 is star 95. The 100th star at 109527 is in WDW. The final castle walk starts at 109798.

| Checkpoint | v136 | Splice | RNG v136 / splice | Coins v136 / splice |
|---|---:|---:|---|---|
| SL S5 grab | 105294 | 105286 | ecbb / 51cf | 100 / 100 |
| SL S5 castle | 105408 | 105400 | 61d9 / 50ec | 100 / 100 |
| Fourth WDW grab | 109535 | 109527 | 950d / 2036 | 2 / 2 |
| WDW load | 109900 | 109892 | df76 / 4ca3 | 0 / 0 |
| Downtown | 110730 | 110722 | dc50 / 1237 | 58 / 58 |
| Before first scatter | 110919 | 110911 | 6afe / e86d | 58 / 58 |
| Before second scatter | 111102 | 111094 | 7b65 / ff61 | 75 / 75 |
| First deficit | 111124 | 111116 | 8e08 / a593 | 77 / 76 |
| 100-coin trigger | 111376 | 111368 | 4528 / b046 | 100 / 95 |
| Both stars in v136 | 111635 | 111627 | 6526 / 8549 | 100 / 95 |

Neutral waits at 109798 of one and two polls gave the same 58 coins and 0x1237 at 110723 and 110724, then 95 and 0xb046 at 111369 and 111370. Camera bit 4 stayed set on every poll from 105055 through the last traced checkpoint for each delay. These checks do not certify a full-game candidate.

## MITM and live replay

The [eleven diagnostic seeds](ASTRA_JP_WDW_DOWNTOWN_WR.md) require shifts of +1937, +2044, +2080, +2096, +2120, +2137, +2162, +2164, +2165, +2204 or +2226 from cycle index 39623. The closest is 0x2e8b. Substituting a seed in RAM cannot produce a controller recording.

Each row uses exact checkpoint position, zone, star count and camera bit. Ranges are zero-based and half-open. Snow tests leave camera inputs unchanged per AGENTS.md. Counts use the complete transfer rows before the per-site display limit.

| Input range | Evaluate | Tested | Preserved | Distinct nonzero shifts |
|---|---:|---:|---:|---|
| SL shell [104650,104780) | 105400 | 4190 | 2086 | 3, −15 to +14 |
| SL approach [104780,104953) | 105400 | 5808 | 1848 | 65, −15 to +59 |
| A SL S5 [105182,105286) | 105400 | 3594 | 2476 | 48, −21 to +46 |
| Fourth WDW [109385,109460) | 109640 | 2998 | 1861 | 0 |
| B castle [109790,109840) | 109892 | 1936 | 1374 | 1, −4 |
| C upper town even inputs [109892,110722) | 110722 | 16150 | 6377 | 4, −37, −25, −5, +15 |
| C upper town odd inputs [109893,110722) | 110722 | 16145 | 6164 | 2, −37 and −5 |

Including unchanged inputs, A × B × C gives 49 × 2 × 5 = 490 combinations. The additive model yields only 109 distinct sums, −62 to +61. None meets a target. The independence assumption fails even before accounting for the game simulation.

Real WASM composition retained 49 seeds after A. Of 98 trials through B, 30 passed the checkpoint with eight distinct seeds. Of 40 through C, 22 matched the checkpoint before checking coins. They had 54, 55, 56, 57 and 58 coins in counts 1, 8, 7, 4 and 2. Both 58-coin branches reached 0x1237. The new `--min-coins 58` check runs before the final replay layer collapses equal seeds. Mining still retains one representative per distinct exit RNG in the transfer bank. Different object states at the same RNG may behave differently.

The earlier diagnostic census varied only the SL entry seed at 103976, kept GT fixed and replayed to 105400 without early abort. Only the control 0x3f3e passed. All 1001 indices from 48875 through 49875 failed, 998 missing stars and three dying or going out of bounds. Of failures, 83.22% first diverged in coins at 104672 during the shell ride. This result is conditional on the fixed inputs.

## Expanded replay

Combining all three SL windows gave 70 distinct nonzero shifts. The next three banks reused the previous [WDW walks](ASTRA_JP_120STAR_PROP_WR.md) at their original 15-unit tolerance. The castle and upper-town banks still required exact position. The three added banks contain absolute controller replacements mined on the older bridge, so their nominal deltas are estimates. The additive model predicts 19170 combinations of distinct bank shifts but only 154 sums (−74 through +86 with gaps). No sum matches. The odd-input sample added no new upper-town shifts.

The six live checkpoints retained 71, 26, 47, 83, 74 and 6 distinct seeds. The last checkpoint tested 370 branches, 253 matched position, zone, stars and camera, and eight had 58 coins. The six retained seeds were −56, −44, 0, +22, +29 and +47 calls from 0x1237. No checkpoint reached the 256-seed limit. The model does not enumerate every controller combination because it merges equal seeds after each checkpoint.

A focused coin recovery test from 111050 through 111116 evaluated 2808 edits. The best within 25 units had 78 coins at 111130 against 79 at reference 111138. On the reference downtown state, all eleven target seeds passed the suffix census through 129176 at each of GT −8, −7 and −6 (33/33). These are diagnostic RAM probes of the suffix, separate from the controller replays.

### Controller paths from power-on

Each line uses the clean extension plus the listed input replacements from the solver JSON. No RAM edits were made. All six had star 100 at 109527, 58 coins at 110722, 75 at 111094, 76 at 111116 and 100 stars at 111627. Camera bit 4 stayed set from 104650 through 111627. The closest reached seed, 0xe57a, still needs 1890 calls to reach 0x2e8b.

Repeating all six from power-on with one and two neutral polls at 109798 gave the same RNG, coin and star counts at every aligned checkpoint from WDW load through 111627 plus the delay. All 18 replays missed the 100-coin trigger.

| Downtown RNG | Δ calls | WDW load RNG | Inputs changed (first index of each edit) | Coins at 111368 / 111627 |
|---|---:|---|---|---|
| 0x7a0c | −56 | 6963 | 104882, 109801, 110276 | 94 / 95 |
| 0x1292 | −44 | 2011 | 105190, 107627, 109003, 109801, 110528 | 94 / 94 |
| 0x1237 | 0 | 4ca3 | unchanged | 95 / 95 |
| 0x466c | +22 | d000 | 104905, 107624, 109801, 110528 | 95 / 95 |
| 0xb34f | +29 | ffd6 | 104701, 107627, 108384, 109007, 110528 | 94 / 94 |
| 0xe57a | +47 | 41b9 | 104701, 107627, 108384, 109007, 109801 | 94 / 94 |

## Deterministic VI ledger

Rechecked the existing deterministic v136 and clean prefix score files with `jp_prop_audit.splits`. The incumbent total is 268096. V000–V077 were unchanged. V078 changed from 3654 to 3638 (−16), V079 stayed 1530, V080 stayed 2782, V081 stayed 1592, V082 stayed 1330, and V083 changed from 1678 to 1687 (+9). Through V083 the totals are 227719 and 227712. The prefix ends inside V084. The remaining visits have no comparable score.

## Reproduction

Run from `venturi/`. Diagnostics from this run are under `runs/ds_swarm/astra_jp_129168_wr` in the main workspace. The following commands use a fresh directory. All 40 focused tests passed. The three timing variants are diagnostic extensions. The full verify, coin recovery and targeted composition commands are expected to return failure on misses.

```bash
P=/workspaces/sm64-combined/sm64-binds/python/.venv/bin/python
D=/workspaces/sm64-combined/sm64-AI-binds/venturi/runs/ds_swarm
R=$D/astra_jp_120star_prop_wr
T=$D/astra_jp_wdw_downtown_wr/all.json
B=$D/shared_notes/jp_v136_astra_cf4_120star_129176_268096vi.m64
F=$R/jp_v136_sl5_m8_100star_wdw58_110722_nosave_PREFIX.m64
W=$(mktemp -d)
export PYTHONPATH=tools
$P -m pytest -q tools/test_{jp_wdw_banks,jp_wdw_downtown,midlevel_0f,jp_prop_audit,jp_postsl_splice}.py
python3 tools/venturi_cli.py verify "$B" --rom jp --expect-stars 120 --expect-grand-star
python3 tools/venturi_cli.py verify "$F" --rom jp --expect-stars 100
$P tools/jp_wdw_downtown.py "$D" "$W"
A=$W/diagnostic_delay0.m64
$P tools/vi_save_skip.py scan --rom jp --m64 "$A"
python3 tools/venturi_cli.py verify "$A" --rom jp --expect-stars 120 --expect-grand-star
$P -c "from jp_prop_audit import splits; import json; print(*splits(json.load(open('${B%.m64}.composite-score.json')),json.load(open('$R/nosave.score.json'))), sep='\n')"

snow=stick1,wiggle2,btn,walkdust
wdw=stick1,wiggle2,walkdust,btn,cam
mine_window() {
    $P tools/midlevel_0f.py mine "$A" --rom jp --from "$2" --to "$3" --eval-at "$4" \
        --step "$5" --modes "$6" --workers 10 --max-dist 0 --transfer --out "$W/$1.json"
}
mine_window a 105182 105286 105400 1 "$snow"
mine_window b 109790 109840 109892 1 "$wdw"
mine_window c 109892 110722 110722 2 "$wdw"
mine_window odd 109893 110722 110722 2 "$wdw"
mine_window pu 109385 109460 109640 1 "$wdw"
mine_window dupe 104650 104780 105400 1 stick1,wiggle2,walkdust,btn
mine_window early 104780 104953 105400 1 stick1,wiggle2,walkdust,btn
$P - "$W" <<'PY'
from jp_wdw_banks import merge_transfers
from pathlib import Path
import json, sys
w = Path(sys.argv[1])
combined = merge_transfers([json.loads((w / (n + '.json')).read_text()) for n in ['dupe','early','a']])
(w / 'snow.json').write_text(json.dumps(combined))
PY
for banks in "$W/a.json,$W/b.json,$W/c.json" \
    "$W/snow.json,$R/107718.json,$R/108473.json,$R/109096.json,$W/b.json,$W/c.json"; do
    $P tools/midlevel_0f.py solve --compose replay --bank "$banks" --beam 256 \
        --min-coins 58 --target-seeds "$T" --json >"$W/result.json"
    $P tools/jp_wdw_banks.py --census "$T" "$W/result.json"
done
# Reuse the six-bank list to retrieve the controller edits for the observed seeds.
$P tools/midlevel_0f.py solve --compose replay --bank "$banks" --beam 256 --min-coins 58 \
    --target-seeds 0x1237,0x1292,0x466c,0x7a0c,0xb34f,0xe57a --json >"$W/edits.json"
for delay in 0 1 2; do
    $P tools/jp_wdw_banks.py --trace "$A" --delay "$delay" "$W/edits.json"
done
$P tools/midlevel_0f.py absorb "$A" --rom jp --ref "$B" --offset 8 --at 111116 \
    --window 66 --check-to 111130 --wide --coin-first --workers 3 --modes stick1,wiggle2,btn,cam
$P -c 'import midlevel_0f as m;print(*(s for s,i in m.build_rng_index().items() if 48875<=i<=49875 or i==47375))' >"$W/early.seeds"
$P tools/seed_census.py "$A" --rom jp --from 103976 --to 105400 --gt-mods 0 --seeds "$W/early.seeds" --workers 4
python3 tools/venturi_cli.py inspect "$A" --rom jp --frames 104670,104672 --objects --radius 1000
$P -c "from jp_wdw_probe import entry_seeds;import json;print(*entry_seeds(json.load(open('$T'))))" >"$W/targets.seeds"
$P tools/seed_census.py "$B" --rom jp --from 110730 --to 129176 --gt-mods=-8,-7,-6 --seeds "$W/targets.seeds" --workers 5
```
