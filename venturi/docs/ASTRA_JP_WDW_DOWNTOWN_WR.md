# JP WDW downtown on the SL S5 splice

**No new record.** Frame-zero verification of v136 gave star 120 at 127873 and Grand Star at 129176 with zero trailing inputs. The [previous clean prefix](ASTRA_JP_120STAR_PROP_WR.md) reached star 100 at 109527 and ended at 110722 in L11A2 with 58 coins, GT 110723, camera flags 4 and RNG 0x1237. Its save scan found only Save & Quit at 2791 and 39090 and the forced save at 54635. No full-game replacement or score was published.

Frames count completed polls. Input indices are zero-based. The diagnostic extension joins v136 at input 110730 after the clean 110722-poll prefix. SHA-256 of this failed extension is `3c3afd17b8aea900feef28f9c42c3c96cb43df73d6cb5c3ecd947b49207e691b`. The trace checks camera bit 4 on each poll from 105055 through the WDW checkpoint.

## Where the coins went

Two Skeeters (`0x007fa300`) each spawn three one-coin objects (`0x007f5380`). Tracking parent slots through the entire object pool distinguishes them from static coins and avoids confusing a coin leaving the inspection radius with collection. The first deficit at **111116** is 197 frames after the first pre-spawn checkpoint.

| Event | v136 frame | Trial frame | Coins v136 / trial | RNG v136 / trial |
|---|---:|---:|---:|---|
| WDW load | 109900 | 109892 | 0 / 0 | df76 / 4ca3 |
| Downtown | 110730 | 110722 | 58 / 58 | dc50 / 1237 |
| Before slot 75 scatter | 110919 | 110911 | 58 / 58 | 6afe / e86d |
| Before slot 74 scatter | 111102 | 111094 | 75 / 75 | 7b65 / ff61 |
| First missed pickup | 111124 | 111116 | 77 / 76 | 8e08 / a593 |
| Last slot 75 pickup in v136 | 111315 | 111307 | 95 / 93 | 51c0 / 55be |
| 100-coin trigger in v136 | 111376 | 111368 | 100 / 95 | 4528 / b046 |
| Both stars in v136 | 111635 | 111627 | 100 / 95 | 6526 / 8549 |

* Slot 75 spawned at 110920 / 110912. In v136, coin slots 10, 1 and 123 disappeared with +1 each at 111124, 111314 and 111315. In the trial, slots 1, 10 and 51 all disappeared at 111361 without a coin increment.
* Slot 74 spawned at 111103 / 111095. In v136, slots 37, 21 and 28 disappeared with +1 each at 111340, 111341 and 111376. The trial picked up slot 19 at 111304, two frames before the aligned second pickup from the first group. Slots 15 and 148 were still live at 111368. The trial therefore lost three plus two coins.

## RNG diagnostics

The exhaustive reference census at 110730 with GT −8 replayed all **65536** values to 111635 without early abort. Eleven passed. All eleven are on the 65114-state cycle. Of failures, 97.26% first diverged at 111124. The nearest passing entry is **1937 calls ahead**. Two-site MITM on the upper-town bank produced zero candidate combinations against the full set.

| Entry seed | Cycle index | Calls from 0x1237 |
|---|---:|---:|
| 0x2e8b | 41560 | +1937 |
| 0xebc7 | 41667 | +2044 |
| 0xc1f5 | 41703 | +2080 |
| 0x0c75 | 41719 | +2096 |
| 0xfd59 | 41743 | +2120 |
| 0x27d1 | 41760 | +2137 |
| 0xdc50 | 41785 | +2162 |
| 0xd143 | 41787 | +2164 |
| 0xc1fe | 41788 | +2165 |
| 0xc9f8 | 41827 | +2204 |
| 0xbd57 | 41849 | +2226 |

I replayed the actual trial to 110722 and substituted only the entry RNG for each of the eleven diagnostics. All converged to 0x6afe at 110911 and 0x7b65 at 111094. All had 100 coins at 111368, both stars and 0x6526 at 111627, and the Grand Star action with 120 stars at 129168. Camera bit 4 stayed set throughout the tested suffix. This isolates the controller problem before the first scatter. The RAM substitution disqualifies every one of these traces as a result. The census covers fixed inputs and entry state. It does not exclude a different route or an edit that changes the object state.

The initial 8192 evenly spaced 16-bit values yielded 0xc9f8 and 0xdc50. Two independent censuses started one frame before each scatter on the **reference** state with GT shifted by −8. Both replayed through 111635 without early abort. Only 0x6afe passed in cycle indices 39881–44681 at 110919. Only 0x7b65 passed in indices 41410–46210 at 111102. The second census inherits the already-correct first scatter. Injecting its seed after a failed first scatter cannot retroactively correct those coins.

For 0xc9f8 and 0xdc50 the reference suffix also passed the 120-star and arrival checks at GT shifts −8, −7 and −6, ending at RNG 0xfcfb in all six cases. These are diagnostic RAM probes. No state from them enters a movie.

## Controller tests

The upper-town mine sampled every fourth input from 109527 through 110721 across stick1, wiggle2, walkdust, cam and btn. Of 11723 candidates, 6662 preserved exact position, zone, star count and camera mode at 110722. Ten options changed RNG, by −37 or −5 calls. The bank does not enforce coin count. The unedited trial's cycle index was 39623.

A second mine at stride one over [110722,110911) tested 7406 edits. Of 5787 preserving the checkpoint, zero changed RNG. Replay composition across both windows gave three distinct seeds at 110911, none equal to 0x6afe.

The default absorber prioritizes matching position. It wrote a 95-coin result after 7953 trials because its final position error was zero. The new optional `--coin-first` ranking considers coin count within tracking tolerance before truncating worker results and again after merging. Success requires at least the reference coins and stars in the same zone within tolerance. The wide tests covered 16564 edits starting at 110722–111116 and 10049 at 111117–111367. Both returned failure with 95 coins as the best count within 25 units at 111368. These are single-site edits, including two-poll wiggles. The extension ended at 100 stars in L11A2 with 95 coins, failing both full-game checks.

Delaying the first walking input at 109798 by one or two neutral polls kept 58 coins and 0x1237 at 110723 or 110724. Both still reached 95 with 0xb046 at 111369 or 111370. This tests a particular timing change, without ruling out different movement.

## Deterministic VI comparison

Rechecked the existing v136 composite score and clean prefix score with `jp_prop_audit.splits`. Both use a blank EEPROM, one boot poll, aligned GT, deterministic timing and disabled interrupt randomization. V000–V077 have zero VI delta. The comparable totals through V083 are 227719 and 227712. The clean score of 229924 includes 2212 VIs of incomplete V084. There is no full-game VI measurement for the splice.

| Visit | Inputs v136 / clean | Entry RNG v136 / clean | VIs v136 / clean | Δ VI |
|---|---|---|---|---:|
| V078 SL | 1684 / 1676 | db12 / db12 | 3654 / 3638 | −16 |
| V079 SL | 718 / 718 | 61d9 / 50ec | 1530 / 1530 | 0 |
| V080 WDW | 1349 / 1349 | 8ff4 / f6d2 | 2782 / 2782 | 0 |
| V081 WDW | 754 / 754 | a237 / cdad | 1592 / 1592 | 0 |
| V082 WDW | 623 / 623 | 1b97 / edfa | 1330 / 1330 | 0 |
| V083 WDW | 796 / 796 | 8364 / f96e | 1678 / 1687 | +9 |

## Reproduction

The 34 focused tests passed. Logs, banks and diagnostic JSON are in the main workspace under `venturi/runs/ds_swarm/astra_jp_wdw_downtown_wr/`.

Run from the worktree's `venturi` directory. The full extension fails verification. The diagnostic probe changes RNG in memory only and cannot write a recording. The census commands use reference movie frame numbers. All other controller tests use the shifted clock.

```bash
P=/workspaces/sm64-combined/sm64-binds/python/.venv/bin/python
D=/workspaces/sm64-combined/sm64-AI-binds/venturi/runs/ds_swarm
B=$D/shared_notes/jp_v136_astra_cf4_120star_129176_268096vi.m64
F=$D/astra_jp_120star_prop_wr/jp_v136_sl5_m8_100star_wdw58_110722_nosave_PREFIX.m64
W=$(mktemp -d)
"$P" -m pytest -q tools/test_jp_wdw_downtown.py tools/test_midlevel_0f.py tools/test_jp_prop_audit.py tools/test_jp_postsl_splice.py
python3 tools/venturi_cli.py verify "$B" --rom jp --expect-stars 120 --expect-grand-star
python3 tools/venturi_cli.py verify "$F" --rom jp --expect-stars 100
"$P" tools/vi_save_skip.py scan --rom jp --m64 "$F"
"$P" tools/jp_wdw_downtown.py "$D" "$W"
A=$W/diagnostic_delay0.m64
python3 tools/venturi_cli.py verify "$A" --rom jp --expect-stars 120 --expect-grand-star
"$P" tools/seed_census.py "$B" --rom jp --from 110730 --to 111635 --gt-mods=-8 --seeds all --workers 14 --out "$W/all.json"
"$P" tools/jp_wdw_probe.py "$A" "$W/all.json"
for f in 110919 111102; do
    PYTHONPATH=tools "$P" -c "import midlevel_0f as m; print(*(s for s,i in m.build_rng_index().items() if abs(i-(42281 if $f==110919 else 43810))<=2400))" >"$W/$f.seeds"
    "$P" tools/seed_census.py "$B" --rom jp --from "$f" --to 111635 --gt-mods=-8 --seeds "$W/$f.seeds" --workers 11 --out "$W/$f.json"
done
"$P" tools/seed_census.py "$B" --rom jp --from 110730 --to 129176 --gt-mods=-8,-7,-6 --seeds list:0xc9f8,0xdc50 --workers 2
"$P" tools/midlevel_0f.py mine "$A" --rom jp --from 109527 --to 110722 --step 4 --modes stick1,wiggle2,walkdust,cam,btn --max-dist 0 --transfer --workers 4 --out "$W/upper.json"
"$P" tools/midlevel_0f.py solve --bank "$W/upper.json" --target-seeds "$W/all.json"
"$P" tools/midlevel_0f.py mine "$A" --rom jp --from 110722 --to 110911 --step 1 --modes stick1,wiggle2,walkdust,cam,btn --max-dist 0 --transfer --workers 3 --out "$W/pre.json"
"$P" tools/midlevel_0f.py solve --compose replay --bank "$W/upper.json,$W/pre.json" --m64 "$A" --target-seeds 0x6afe
for at in 111116 111367; do
    window=394
    if [ "$at" = 111367 ]; then window=250; fi
    "$P" tools/midlevel_0f.py absorb "$A" --ref "$B" --rom jp --offset 8 --at "$at" --window "$window" --wide --check-to 111368 --modes stick1,wiggle2,btn,cam --workers 4 --coin-first
done
```
