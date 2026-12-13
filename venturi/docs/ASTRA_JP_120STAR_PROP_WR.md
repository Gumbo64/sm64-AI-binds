# JP v136 propagation audit

**No new full-game record.** The [clean 58-coin prefix](#save-skip-on-the-58-coin-route) reached downtown with the eight-frame lead intact. The next five missing coins prevent the 100-coin star. Power-on verification of v136 gave 120 stars, all 15 main masks complete, and Grand Star at 129,176 with zero trailing inputs. The canonical header and body both count 129,176 inputs. Its SHA-256 matched the published deterministic 268,096 VI score. The save scan found two Save & Quit warps (2791 and 39090), one forced save (54635), and zero avoidable saves. No replacement pair was published.

## Source checks

The report in ac73e99 is [ASTRA_JP_POSTSL_SPLICE_WR.md](ASTRA_JP_POSTSL_SPLICE_WR.md). A recursive header and hash inventory found 355 JP files, 348 distinct input streams and six header sample-count discrepancies. The CLI checked both full-game goals on 126 files whose names contain "verified" or whose payloads contain at least 125,000 inputs, excluding Mupen64Plus twins. Of those, 43 passed both goals. Five tied 129,176 and none beat it. These counts include repeated source variants. A prefix can fail the full goals and still be useful.

* The two v115 post-SL prefixes ended at 96 stars. The v115 HMC/LLL pair prefixes ended at 54 and 62. The HMC and later 16-frame carriers reached 76 and 93. The v104 THI candidate reached 93.
* Three v112 WDW chunks reached 102 with camera bit 4 clear. Their names encode exit seeds. They do not supply a matching WDW entry for this splice.
* The RR S4 candidate reached Grand Star at 129270. The WMotR 21 candidate tied the older 129249 master and has the same controller input hash. Neither improved v136.
* The v37 and v61b TTC splices both stopped at 114. At the next TTC entry they were 6 and 41 RNG calls ahead. Mining [121900,122360) at stride one tested 18349 and 18347 perturbations. Each bank contained eight options with shifts of −12, −8, −4 or +4. Neither target can be reached by adding these shifts. The v112/v113 fast TTC chunks ending at 128222 and 128164 still had 118 stars.

## Original SL S5 bridge to WDW

Input ranges are zero-based and half-open. Frame F follows F polls. Replace v136 [105055,105295) with v51 [105183,105415), then change stick X at 105190 from 79 to 78. The resulting 100-star prefix passed at **109527** versus 109535. The full trial missed both final goals. At WDW 100c load the clocks read 109893 versus 109901. The eight-frame shift preserves phase modulo eight. RNG was 0x4ad9 (37286) versus 0xdf76 (39328), a deficit of 2042 calls. Camera bit 4 stayed set from the splice onward.

The fresh prefix score used deterministic Mupen HLE, null graphics, one boot poll and blank EEPROM with GT alignment confirmed. V000–V077 had identical durations. RNG is shown at visit start, before course load.

| Visit | Inputs v136 → trial | Entry RNG v136 → trial | VIs v136 → trial | Δ VI |
|---|---|---|---|---|
| V078 SL | 1684 → 1676 | db12 → db12 | 3654 → 3653 | −1 |
| V079 SL | 718 → 718 | 61d9 → 557d | 1530 → 1530 | 0 |
| V080 WDW | 1349 → 1349 | 8ff4 → 6f06 | 2782 → 2782 | 0 |
| V081 WDW | 754 → 754 | a237 → f63a | 1592 → 1592 | 0 |
| V082 WDW | 623 → 623 | 1b97 → e706 | 1330 → 1330 | 0 |
| V083 WDW | 796 → 796 | 8364 → ff0d | 1678 → 1678 | 0 |

Through V083 the totals were 227719 and 227718. V078 lag rose from 286 to 301, consuming 15 of the 16 nominal VIs. The score of 228223 includes 505 VIs in incomplete V084. There is no comparable downstream score.

## Separating the coin groups

A diagnostic census at GT −8 tested RNG indices 37086–37486 plus 39328. It stopped a trial on any coin deficit before reference frame 110730. This filter can exclude recoveries. Only three seeds survived. Independent uncensored replays gave the following counts. These RAM probes never supplied movie states or inputs.

| WDW seed | Index | Coins at reference 110730 | RNG there | Coins at reference 111376 |
|---|---|---|---|---|
| 41b9 | 37225 | 58 | e57a | 94 |
| 4ca3 | 37289 | 58 | 1237 | 95 |
| df76 | 39328 | 58 | dc50 | 100 |

The nearest intermediate target is only **+3 calls**, but still leaves five downtown coins missing. Check coin totals explicitly because the census pass flag alone can accept identical star masks and exit timing with fewer coins.

The unmodified bridge had 56 coins at 110722 and 92 at 111368. Mining [109950,110240) tested 10974 edits. Three preserved position exactly and advanced RNG by 109 calls at 110240 (efd5 → 90c4). The previous bank writer rounded coordinates to three decimals, creating a false 0.0005-unit error. Preserving the WASM coordinates let all three pass solve at zero tolerance. The first, a two-frame X wiggle at 110007, gave 56 and 93 coins at the same checkpoints. Its full replay failed at 100 stars. Further absorb passes over 110240–110387 and 110724–110970 tested 6016 and 4917 changes, respectively. The top-ranked edits still gave 56 and 93.

## Tail checks

The existing ds1017 endgame diagnostic advanced through the prefix twice. Starting its snapshot cursor at F0 fixed the timeline. The corrected diagnostic screened 4494 single deletions from input 124681 through 129174. Six looked shifted at sampled checkpoints (128383, 128386, 128524, 128527, 128670, 128673). Replaying each to the end gave no Grand Star. This screen is heuristic. A separate five-visit deterministic C-left batch cost 268111 VIs. V032 added 15 and V036, V064, V067 and V068 each changed by zero. The batch was discarded.

## Controller solution through the first 58 coins

The five-window WASM composition produced 12, 15, 32, 58 and 47 distinct checkpoint seeds. One combination reached 0x4ca3. Start from the raw v51 splice **without** the old input 105190 edit. Change input 105184 from Z (−8,−93) to Z (−8,−65) and input 109006 from (−30,71) to (−26,61) with buttons clear. These two dust changes are the only additional edits. The continuous replay retained camera bit 4 from the cut onward.

The first verified 58-coin prefix in runs/ds_swarm/astra_jp_120star_prop_wr is named jp_v136_sl5_m8_100star_wdw58_110722_PREFIX.m64. Its SHA-256 is 61b418571086b5aca731e150a4299e9bf83927806636a5778929a93be11d41fc. Power-on CLI verification reached star 100 at 109527 and ended in L11A2 at 110722 with 58 coins, RNG 0x1237, GT 110723 and cf 4. It had 40 coins at 110396 and 58 at 110546. The complete trial stalled at 100 stars with 95 coins. No census data was injected into this replay.

The downtown census used the reference state at 110730, GT −8, RNG indices 39323–39923 and reference index 41785. Requiring both stars at 111635 left only 0xdc50 out of 602. Of the 601 failures, 97.67% first differed in coin count at reference 111124. The controller trial had 76 against 77 at its corresponding frame 111116. A shorter no-deficit filter through reference 111300 left 15 seeds. The nearest was 0x4970 (+21 calls from 0x1237). Mining [110396,110722) tested 12886 changes, of which 4006 retained exact position, zone, camera mode and stars at the checkpoint. The 21 RNG-changing options yielded only −5 and −25 calls. These results cover the tested windows only.

Two more absorb passes targeted 111368. The first sampled inputs 110722–111116 at stride three (5133 trials), and the second tested 111101–111311 at stride one (7978 trials). Both top-ranked edits preserved position but ended at 95 coins. RR and TTC remain untested on this continuous prefix.

A diagnostic replay of the reference to 111635, varying only RNG and GT at the indicated frame, separated two earlier intervals. Each test used GT −8 and the same 16 seeds (0 to 61440 in steps of 4096). Starting at 110800 or 110900 gave 94–95 coins. Starting at 111000, 111050, 111065, 111080 or 111095 gave 97–98. Starting at 111108 gave both stars and 100 coins for all 16. Another 202 seeds at 111108 also passed. These tests point to RNG decisions during 110900–111000 and 111095–111108 on the reference clock, before the visible miss. Changing RNG at 111108 on the reference preserves objects already spawned. It does not repair those objects on the trial.

Mining the clean trial from 110723 to 111100 tested 14369 options. At 111100, the 15 RNG-changing options preserving exact checkpoint position shifted the seed by −38, −6 or +12 calls. None of these measurements establishes a global optimum.

## Save skip on the 58-coin route

The v51 donor suppressed v136’s Right tap in the 100-coin dialog. The scan found an avoidable save at 105162. Applying pattern 4 restored stick (127,0) with B held at input 105157. The second scan found only the three structural saves. The input count, camera, RNG, 100-star first hit and 58-coin endpoint were unchanged. Replaying the adjusted movie with the complete suffix still ended at 95 coins. The preferred partial artifact is `jp_v136_sl5_m8_100star_wdw58_110722_nosave_PREFIX.m64` under `venturi/runs/ds_swarm/astra_jp_120star_prop_wr/` in the main workspace. SHA-256 is `d744b8b3944b184a8ac5ef79b4fd074c4500c6cc21ae2128fc95561ba964dad0`.

Both 58-coin traces had deterministic timing, blank EEPROM and aligned GT. Restoring Right reduced the prefix score from 229939 to 229924 VIs. All 15 VIs came from V078. At the end of V083, the last comparable visit, the clean prefix leads v136 by **8 inputs and 7 VIs** (227712 versus 227719). Earlier visits through V077 were unchanged. Partial V084 starts at 109640 with RNG 0x27ea and accounts for 2212 VIs. The full comparison of completed visits is in cleanledger.txt beside nosave.score.json.

| Visit | Inputs v136 → clean | Entry RNG v136 → clean | VIs v136 → clean | Δ VI |
|---|---|---|---|---|
| V078 SL | 1684 → 1676 | db12 → db12 | 3654 → 3638 | −16 |
| V079 SL | 718 → 718 | 61d9 → 50ec | 1530 → 1530 | 0 |
| V080 WDW | 1349 → 1349 | 8ff4 → f6d2 | 2782 → 2782 | 0 |
| V081 WDW | 754 → 754 | a237 → cdad | 1592 → 1592 | 0 |
| V082 WDW | 623 → 623 | 1b97 → edfa | 1330 → 1330 | 0 |
| V083 WDW | 796 → 796 | 8364 → f96e | 1678 → 1687 | +9 |

## Reproduction

Run from the branch's venturi directory. The full-length WDW diagnostics are expected to fail the full goals. The bank files are needed only to repeat the solver experiment. The fixed splice reproduces directly from shared_notes. The full-game checks in checks.jsonl preserve both passes and failures.

```bash
P=/workspaces/sm64-combined/sm64-binds/python/.venv/bin/python
S=/workspaces/sm64-combined/sm64-AI-binds/venturi/runs/ds_swarm
D=$S/shared_notes
B=$D/jp_v136_astra_cf4_120star_129176_268096vi.m64
R=$S/astra_jp_120star_prop_wr
T=$(mktemp -d)
"$P" -m pytest -q tools/test_jp_prop_audit.py tools/test_jp_postsl_splice.py tools/test_midlevel_0f.py tools/test_vi_composite_mine.py
python3 tools/venturi_cli.py verify "$B" --rom jp --expect-stars 120 --expect-grand-star
"$P" tools/vi_save_skip.py scan --rom jp --m64 "$B"
"$P" tools/jp_prop_audit.py "$D" "$T/audit" --verify --prefix-score "$R/nosave.score.json"
python3 tools/venturi_cli.py verify "$T/audit/wdw58_prefix.m64" --rom jp --expect-stars 100
"$P" tools/vi_save_skip.py apply --rom jp --m64 "$T/audit/wdw58_prefix.m64" --out "$T/clean.m64"
cmp "$T/clean.m64" "$T/audit/wdw58_nosave_prefix.m64"
python3 tools/venturi_cli.py verify "$T/clean.m64" --rom jp --expect-stars 100
"$P" tools/vi_save_skip.py scan --rom jp --m64 "$T/clean.m64"
"$P" tools/vi_scorer.py score --rom jp --m64 "$T/clean.m64" --out "$T/score.json"
"$P" tools/midlevel_0f.py solve --compose replay --beam 64 --m64 "$T/audit/raw.m64" \
  --bank "$S/astra_jp_postsl_inverse_splice/snow.json,$R/107718.json,$R/108473.json,$R/109096.json,$R/whub.json" \
  --target-seeds 0x41b9,0x4ca3,0xdf76 --out "$T/combined.m64"
cmp "$T/combined.m64" "$T/audit/downtown.m64"
"$P" tools/seed_census.py "$B" --rom jp --from 109900 --to 110730 --gt-mods=-8 --early-abort-coins 1 --seeds "$R/near.seeds" --workers 3
"$P" tools/seed_census.py "$B" --rom jp --from 110730 --to 111635 --gt-mods=-8 --seeds "$R/town.seeds" --workers 4
"$P" tools/midlevel_0f.py mine "$T/audit/wdw.m64" --rom jp --from 110007 --to 110010 \
  --eval-at 110240 --modes stick1,wiggle2 --step 1 --max-dist 0 --workers 1 --out "$T/precision.json"
"$P" tools/midlevel_0f.py solve --bank "$T/precision.json" --target-rng 0x90c4
python3 tools/venturi_cli.py verify "$T/audit/downtown_nosave.m64" --rom jp --expect-stars 120 --expect-grand-star
```
