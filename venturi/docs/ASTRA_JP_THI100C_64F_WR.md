# JP V071 THI 100c and the 64-frame SL gate

**No new full run.** Power-on verification gave Grand Star at 129,176 for JP v136 and 128,777 for US v135. Two independent input-only prefixes passed. Neither completes the proposed 64-frame cut. No VI estimate, save-skip certification or boot twin follows from a partial replay.

| JP first hit | v136 | Trial | Difference |
|---|---:|---:|---:|
| THI 100c, star 86 | 97,864 | 97,773 | −91 |
| Koopa S3, star 87 on that continuation | 97,995 | 98,141 | +146 |
| SL S2, star 93 with original THI | 103,609 | 103,596 | −13 |

The two verified prefixes in the main workspace under `venturi/runs/ds_swarm/shared_notes/` are `astra_jp_v136_thi100c_86star_97773_ONLY_s3_late.m64` and `astra_jp_v136_sl13_93star_103596_ONLY_sl100c_desync.m64`. Both start at power-on with zero RAM edits. The camera mode bit stays set throughout the edited windows. The inherited v136 prefix has earlier clear intervals documented in [the ledger](ASTRA_JP_SLACK_LEDGER_AND_WR.md), so continuous bit 4 from boot cannot be claimed.

## What accounts for 121 frames

Match JP V071 to **US V070** by star bits. All offsets below are states after inputs relative to gameplay spawn at JP 95,767 and US 94,673. Both start with RNG 0xae79. All coin increments through 66 match. The area sequence is huge island → cave → huge island (1 → 3 → 1). There is no tiny-island pipe transfer or Wiggler fight in this visit. Wiggler S6 is JP V072. Koopa's rematch is S3.

| Event | JP | US | JP minus US |
|---|---:|---:|---:|
| 15 / 20 / 25 / 32 coins | 140 / 191 / 338 / 480 | 140 / 191 / 338 / 480 | 0 |
| Cave in / 44 coins | 547 / 704 | 547 / 704 | 0 |
| Two +5 pickups / 56 / cave out | 786, 793 / 803 / 856 | 786, 793 / 803 / 856 | 0 |
| 61 / 66 | 914 / 989 | 914 / 989 | 0 |
| Koopa opening time stop / NPC action | 1062 / 1063 | 1062 / 1062 | 0 / +1 |
| Opening stop clears / idle | 1141 / 1208 | 1136 / 1203 | +5 |
| Goomba pair, 71 / 76 | 1273 / 1294 | 1270 / 1275 | +3 / +19 |
| Overhang BLJ at −386.33 | 1464 | 1355 | +109 |
| 77 / 85 | 1487 / 1534 | 1378 / 1425 | +109 |
| Race endpoint flag / agility 8 | 1594 / 1595 | 1483 / 1484 | +111 |
| 90 / 91 / 95 | 1710 / 1759 / 1818 | 1611 / 1755 / 1761 | +99 / +4 / +57 |
| Koopa actions 4 / 5 / 6 | 1873 / 1885 / 1899 | 1776 / 1784 / 1798 | +97 / +101 / +101 |
| End dialogue time stop / release | 1905 / 1975 | 1800 / 1865 | +105 / +110 |
| Coin 100 / spawn freeze clears | 1992 / 2093 | 1882 / 1983 | +110 |
| Star 86 on JP / equivalent US pickup | 2097 | 1987 | +110 |
| Dance stop starts / clears | 2178 / 2224 | 2068 / 2103 | +110 / +121 |
| S3 / castle return | 2228 / 2343 | 2107 / 2222 | +121 |

At 1062 JP is still sliding (0x04000472) while US enters 0x20001306. The extra movement shifts JP from (−1904.57, 2775.87) to (−1977.75, 2772.05) in XZ. RNG first differs at 1137. The Goomba ground pounds land at (−3262, 2737) versus (−3188, 2762). JP walks west to collect 76 at (−3670, 2730). US jumps toward the overhang and collects 76 at (−3155, 2942). **From 76 to the high-speed BLJ takes 170 versus 80 frames.** JP brakes and repositions before launching. Matching launch speed alone leaves the 109-frame gap intact.

The gap at coin 91 understates the deficit because Koopa is still running. In the US trace a bowling ball is 386 and 383 units from Koopa at 1528 and 1616. Both are followed by race subaction 2 on the next frame. No ball was within 700 at those JP offsets. US carries about 72 units/frame at 1650. JP enters subaction 2 at 1722 at about 54. The race logic in `src/game/behaviors/koopa.inc.c` checks the flag, distance, path and approaching balls. These observations do not isolate a single cause for every frame of Koopa's motion. The end dialogue starts 6 versus 2 frames after action 6 and takes 70 versus 65 to release. Both runs then need 17 frames to coin 100 and 105 more to grab the star. The remaining 11 are in the dance stop (46 versus 35).

## Replays and rejected joins

* Direct US spawn inputs left JP at 85 stars and 66 coins. Rejoining at idle (JP 1208, US 1203) ended with 67, and after the stomp (1259, 1253) with 76. Both built-in lockstep modes tested, plain and proportional tracking, ended at 66. The existing midlevel absorber evaluated 2,767 and 2,771 edits against US 1275, with the star count adjusted for order. Best within 100 units had 66 instead of 76 in each case. This tests one local edit per trial.
* The read-only JP DAG has a 1,967-frame chunk with tails of 789, 751 and 749. The shortest combination equals 2,716. The recursive archive pass matched 3,535 J-labelled files of 375,000–650,000 bytes with a unique 64-input anchor at relative 200 and enough remaining input. Of 139 distinct 2,343-input segments replayed from JP spawn, 19 reached 87 by the cutoff. Earliest was 2228, tying v136. Different anchors, shorter files and other orders remain outside this comparison.
* The early pickup uses `ds_swarm/jp_z12/thi_c29014_close87_v77/best.m64` from donor spawn 95,799. First changed input is 97,543. Coin 100 triggers a freeze at 97,667, the pickup at 97,773 sets THI 0x0b → 0x4b, and the dance releases at 97,912. Koopa dialogue begins 97,931. A **second** freeze runs 98,016–98,131, then S3 sets 0x4f at 98,141. This loses 237 between grabs relative to v136. For a true −64 with unchanged exit, S3 must hit by **97,931**, when this line is only starting dialogue.

## Net accounting and propagation

| JP | US by star | JP duration | US raw | Raw Δ | JP spawn | RNG | GT mod 64 |
|---|---|---:|---:|---:|---:|---|---:|
| 071 | 070 | 2716 | 2595 | +121 | 95767 | ae79 | 24 |
| 072 | 073 | 1591 | 1630 | −39 | 98418 | d5fc | 51 |
| 073 | 072 | 1191 | 1191 | 0 | 100074 | b77f | 43 |
| 074 | 076 | 740 | 637 | +103 | 101290 | 0873 | 43 |
| 075 | 078 | 567 | 567 | 0 | 101928 | 24a0 | 41 |
| 076 | 079 | 769 | 769 | 0 | 102495 | 9b10 | 32 |
| 077 | 077 | 756 | 756 | 0 | 103264 | 2193 | 33 |
| 078 | 074 | 1684 | 1755 | −71 | 104020 | 8ffb | 21 |

Matched totals are **10,014 vs 9,900 (+114)**. THI contributes +82 including the preserved 39-frame S6 lead. US opens SL with 100c. Assigning its 90 extra approach frames to the opener by order gives +13 S1 and +19 100c, still +32. The verified S1 cut uses US [100626,100968), removes JP selector inputs [101269,101272), and uses the v45 JP S1 donor [103624,103852) with v136 camera buttons preserved by offset. US gameplay alone failed. The hub and selector alone verified star 93 at 103,597. The complete cut reaches SL 100c spawn at 104,007 with RNG 0xb886 and phase 8. The original gameplay leaves 26 coins at the expected return.

**Timer experiments are RAM diagnostics only.** At the original 87-star castle return (98,110, RNG 0x4928), shifting only GT by −64 preserved the suffix through Grand Star action 0x1909 with 120 stars and RNG 0xfcfb. This still consumed 129,176 inputs. The hypothetical −51 combined with the verified −13 reached phase 21 but RNG 0xe8dd and missed SL with 43 coins. A viable join must also reproduce compatible object and RNG state. At V078 the original load is 103,976 (0x3f3e, phase 41) and spawn is 104,020 (0x8ffb, phase 21). At −64, 0/1,024 evenly sampled spawn seeds passed, with 81.05% first diverging at 104,672. Separate probes of 0x8ffa, 0x8ffb, 0x8ffc passed only 0x8ffb, exiting at 95 stars with 0x61d9. This is a tested target, not an exhaustive seed set.

## Reproduce from venturi

The first tool writes frame-by-frame CSVs including Mario, Koopa, camera, RNG, timer and time stop. The optional archive scan depends on local files. The timer probe and census cannot export movies.

```bash
P=/workspaces/sm64-combined/sm64-binds/python/.venv/bin/python
N=/workspaces/sm64-combined/sm64-AI-binds/venturi/runs/ds_swarm/shared_notes
J=$N/jp_v136_astra_cf4_120star_129176_268096vi.m64
U=$N/us_v135_cf4_120star_128778_nosave_FRAMES_WR.m64
D=runs/astra_jp_thi100c_64f
"$P" tools/jp_thi100c.py "$N" "$D" --archive --absorb --sl-prefix
"$P" tools/jp_thi_prefix.py "$N" "$D"
python3 tools/venturi_cli.py verify "$J" --rom jp --expect-stars 120 --expect-grand-star
python3 tools/venturi_cli.py verify "$U" --rom us --expect-stars 120 --expect-grand-star
for stars in 86 87 93; do
  python3 tools/venturi_cli.py verify "$J" --rom jp --expect-stars "$stars"
done
python3 tools/venturi_cli.py verify "$D/thi86.m64" --rom jp --expect-stars 86 --events
python3 tools/venturi_cli.py verify "$D/follow.m64" --rom jp --expect-stars 87 --events
python3 tools/venturi_cli.py verify "$D/hub-selector.m64" --rom jp --expect-stars 93
python3 tools/venturi_cli.py verify "$D/jp-play.m64" --rom jp --expect-stars 93 --events
"$P" tools/jp_thi_timer_probe.py "$J" "$D/jp-play.m64"
for seeds in 1024 list:0x8ffb,0x8ffa,0x8ffc; do
  "$P" tools/seed_census.py "$J" --rom jp --from 104020 --to 105408 \
    --gt-mods=-64 --seeds "$seeds" --workers 4
done
"$P" -m unittest discover -s tools -p 'test_jp_thi*.py'
```

The exported THI and SL prefix SHA-256 digests are respectively
`2d64d9c4aa8f7d8a6bd636c9cbb6f158995393c3ffaeba4d7a4ca211c6b1d4cc` and
`d109c04519c65b9f85006701a5fa3b08c60644e963e4487fd63b788e445e1ef0`.
