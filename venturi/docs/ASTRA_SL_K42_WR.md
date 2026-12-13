# US k42 single-cutscene attempt

**Red 8 reached at 99 coins on f101928. No 100th coin during the window, no new castle splice and no verified record.** The v135 control passed US power-on verification with 120 stars at 127489 and Grand Star first_hit at 128777. Its last input trails the goal.

## Splits

F is the state after F inputs. The two probes end four inputs after red 8. Dashes indicate events absent through the endpoint. Numbers in parentheses are the resulting coin counts.

| Event | v135 | Direct | Skip | Reverse |
|---|---:|---:|---:|---:|
| 88 coins | 101778 | 101786 | 101786 | 101786 |
| Yellow pickups through 93 | 101785, 787, 792, 793, 804 | 101789, 792, 801, 802, 807 | 101789, 793, 802, 807, 816 | same as skip |
| 94 coins | — | 101815 | — | — |
| Red 6 | 101813 (95) | 101839 (96) | 101839 (95) | 101839 (95) |
| Red 7 | 101831 (97) | 101858 (98) | 101857 (97) | 101857 (97) |
| First three Spindrift yellows | 101878 | 101908 | 101907 | 101907 |
| Red 8 | 101939 (99) | 101928 (100) | 101928 (99) | 101937 (99) |
| Separate yellow | 101943 (100) | — | — | — |
| SL 7, star 90 | 102047 | 102032 | — | — |
| No-exit dance | 102048 | 102160 | — | — |
| Control resumes | 102163 | 102275 | — | — |
| SL 5, star 91 | 102267 | 102391 | — | — |
| L6A2 | 102381 | 102514 | — | — |

The direct line takes 128 inputs from star 90 to dance versus one on v135. It then takes 116 inputs from control to star 91 versus 104, and 123 to the castle versus 114. The 15-input lead at star 90 becomes a 133-input deficit. Removing the extra 127 inputs alone would still leave six to recover.

## Controller change and collision evidence

The existing midlevel-0f stick1 and wiggle2 bank produced 917 camera-preserving rows for indices [101786, 101816). Fifteen reached 95 → 97 → 99, fourteen with red 7 at 101857 and one at 101858. All fifteen reached red 8 at 101928 and stayed below 100 through 101950.

At zero-based index 101786 change (buttons, X, Y) from (0, −103, 58) to (0, −95, 58). At f101800 the moving yellow at (−2151, 1160, −3916) is 138.970 horizontal units away versus 133.292 on direct. The combined radius is 137. The yellow stays behind on the skip. The next pickup is still at 101802. The skip keeps the direct braking jump and faces yaw 17458 at red 8. The reverse probe branches after f101906, releases A and steers toward 26900, subtracting 2048 per tick from f101920 down to −16384. Both retain the original camera buttons.

US headless objects use bhvMovingYellowCoin in the meadow (0x7fa2f0), bhvSpindrift (0x7f84c0), bhvYellowCoin for its drops (0x7f7ad0) and bhvRedCoin (0x7fb210). The previous trace only recorded the meadow type. The extended trace records the other three separately. Slots can be reused. The final red is at (4750, 1061, −5230).

| Nearest yellow XZ distance relative to red frame R | v135 | Skip | Reverse |
|---|---:|---:|---:|
| R − 1 | 396.9 | 710.8 | 710.2 |
| R | 331.2 | 735.6 | 646.1 |
| R + 1 | 265.7 | 760.1 | 578.7 |
| R + 2 | 200.9 | 784.3 | 509.8 |
| R + 3 | 136.979 | 808.1 | 441.7 |
| R + 4 | collected | 831.7 | 374.6 |

At 101942 the three v135 drops round to (4276, 1066, −5112), (3790, 1055, −5183) and (3865, 1055, −5194). The first disappears on the next input. At 101932 the skip drops are (3776, 1079, −5268), (3961, 1059, −5171) and (3796, 1045, −5325). Mario is at (4791, 1269, −5222). The reverse line ends at (4372, 1059, −5259). Direct freezes immediately on the 98 → 100 transition. Skip advances four more ticks before its position and the three drops stop changing.

## Necessary travel for the fourth-tick pickup

The last pre-burst Spindrift X is 3802.06 on skip. The first moving drops appear at 101907. US bhv_coin_init in sm64-port/src/game/behaviors/coin.inc.c initializes forward speed below 10. The normal movement applies drag. For a generous estimate allow 10 units per tick along +X, ignore Z, height and tangibility, and allow Mario 65 units per tick toward −X. Collision checks for R and R+4 use R−1 and R+3. Allow 137 units at both contacts from bhvMario and the two coin hitboxes.

    margin = 3802.06 + 10 × (R + 4 − 101907) + 4 × 65 + 2 × 137 − 4750

The margin is −163.94 at R=101928, −103.94 at 101934 and −73.94 at 101937. Under these assumptions even perfect scatter yaw misses. For R=101934 the first drop would need to appear by 101896 at the same origin, before accounting for drag. This is conditional on the burst origin, ordinary motion and four-tick window. It does not rule out changing the earlier meadow exit, a different source of coins or a faster displacement. The measured 26-input deficit at red 7 matters more here than the early red 8 split.

## Verification and reproduction

The shared directory contains two diagnostic US prefixes, astra_k42_skip_99c_cf4.m64 and astra_k42_reverse_99c_cf4.m64. Both passed CLI verification with zero RAM edits, 89 stars first_hit 100490, end L10A1 with 99 coins and flags 4 or 5 throughout the measured approach. The skip ends at 101932 with RNG 0x8cef and reverse at 101941 with RNG 0xe1d6. The direct control passed with 91 stars first_hit 102391 and SL mask 0x50. Regenerating the original direct star 90 from the tangent prefix matched the supplied bytes.

The v135 save scan found zero avoidable saves and two structural Save & Quit events at 2856 and 38924. Neither probe produced star 90, so there is no candidate suffix replay, Grand Star result, deterministic VI score or boot twin. The timer-only checks in ASTRA_SL_AND_GATES_CRACKER.md preserve reference RNG at each boundary. They do not establish a continuous suffix from a changed SL exit.

Run from the worktree venturi directory.

```bash
w=/workspaces/sm64-combined
v=$w/sm64-AI-binds/venturi
d=$v/runs/ds_swarm/shared_notes
p=$w/sm64-binds/python/.venv/bin/python
rom=$w/sm64-binds/baserom.us.z64
f=tools/gpu_matrix/sl_shell_inverse_planner.py
r=$d/us_v135_cf4_120star_128778_nosave_FRAMES_WR.m64
k=$d/astra_k42_direct_L6A2_102514_cf4.m64
o=$(mktemp -d)
$v/../backbone/.venv/bin/python tools/gpu_matrix/test_sl_shell_inverse_planner.py
$p $f trace $rom $r 101778 102381 $o/wr.json
$p $f trace $rom $k 101786 102514 $o/direct.json
$p $f pickups $rom $k 101786 101816 $o/bank.jsonl --merge
$p $f skip $rom $k $o/skip.m64
$p $f skip $rom $k $o/reverse.m64 --reverse
$p $f trace $rom $o/skip.m64 101786 101932 $o/skip.json
$p $f trace $rom $o/reverse.m64 101786 101941 $o/reverse.json
(
  cd $v
  python3 tools/venturi_cli.py verify $r --rom us --expect-stars 120 --expect-grand-star
  python3 tools/venturi_cli.py verify $k --rom us --expect-stars 91
  for a in skip reverse; do
    python3 tools/venturi_cli.py verify $o/$a.m64 --rom us --expect-stars 89
  done
  $p tools/vi_save_skip.py scan --rom us --m64 $r
)
```
