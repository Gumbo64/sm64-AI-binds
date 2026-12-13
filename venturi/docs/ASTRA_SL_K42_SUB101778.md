# US SL k=42 meadow and direct eighth red

**88 coins at f101786, eight inputs late. SL:100c at f102032, fifteen inputs ahead of v135. L6A2 at f102514, 133 inputs late.** No full-game improvement. The return missed the splice gate. I did not splice the downstream visits. The v135 control passed US Frame-0 verification with Grand Star first_hit 128777 and one trailing input.

## Measured splits

Frame F follows F inputs. Coin splits use the first counter crossing in an uninterrupted power-on trace. CLI first_hit measures stars. Delta is direct minus v135.

| Event | v135 | Direct | Delta |
|---|---:|---:|---:|
| 88 coins | 101778 | 101786 | +8 |
| 100 coins | 101943 | 101928 | −15 |
| Star 90, SL mask 0x40 | 102047 | 102032 | −15 |
| Star 91, SL mask 0x50 | 102267 | 102391 | +124 |
| Castle L6A2 | 102381 | 102514 | +133 |

The directory `/workspaces/sm64-combined/sm64-AI-binds/venturi/runs/ds_swarm/shared_notes/` holds the following US prefixes and `astra_k42_sub101778_frames.csv`. CSV labels k, r and exit denote the supplied inverse prefix, v135 and the new return. Each has 163 consecutive rows from 101628 through 101790, including live bag and burst counts, position, yaw, speed, RNG, camera and pads. All three retain cf & 4. The direct trace through the castle has flags 4, 5 or 7 throughout the measured interval and ends at 4 with RNG 0x8f29.

| Verified recording | CLI expected stars | first_hit |
|---|---:|---:|
| astra_k42_stick_c88_101789_cf4.m64 | 89 | 100490 |
| astra_k42_tangent_c88_101786_cf4.m64 | 89 | 100490 |
| astra_k42_direct_c100_101928_cf4.m64 | 89 | 100490 |
| astra_k42_direct_sl7_102032_cf4.m64 | 90 | 102032 |
| astra_k42_direct_L6A2_102514_cf4.m64 | 91 | 102391 |

All passed CLI verification with zero RAM edits. The return SHA-256 is `aaebeb7dd286833335e2f46e42431cdc95ee43b91f46016b4958e78e9d6a1cbf`. An earlier, slower experiment in the directory reached 100 at 101964 and missed the star on the intended jump.

## Where the meadow loses time

| Frame | v135 coins | Previous k42 | Direct k42 |
|---|---:|---:|---:|
| 101628 | 10 | 10 | 10 |
| 101678 | 19 | 22 | 22 |
| 101714 | 37 | 43 | 43 |
| 101726 | 47 | 52 | 52 |
| 101741 | 62 | 58 | 58 |
| 101756 | 73 | 64 | 64 |
| 101778 | 88 | 78 | 80 |
| 101786 | 89 | 86 | 88 |

The largest reversal occurs between 101726 and 101756. WR gains 26 coins and k42 gains 12. At 101726 k42 still has seven bags versus two. Its 22nd burst at 101706 precedes a 21-tick gap. Bursts 23–27 occur at 727, 735, 736, 738 and 741 within that thousand. The count sticks at 52 through 732 and at 58 from 741 through 745. WR collects on every tick from 727 through 749. The late sweep recovered four ticks over the supplied 101790 prefix without changing the first 27 burst frames. For further work, measure already collectible coins along the turn at 706–726. Burst count alone overvalues later spawns.

* The midlevel-0f stick1 and wiggle2 bank covered indices [101600,101714) with 3,497 replayed options. Three reached 88 at 101789. The selected input index 101698 changes X from −127 to −119 with Y −49. The later [101714,101778) bank of 2,010 options on the original prefix never beat 101790. With aligned WR inputs after 101714, 2,198 options starting in [101610,101680) peaked at 66 coins by 101778.
* The RTX 4080 fixed six-arc grids each contained 531,441 lanes. The f101714 turn-rate grid estimated at most 76 by 101778. The top 64 reached at most 79 in live WASM. Starting tangent offsets at 101736 gave 101788 at best across the top 64 for each spacing 256, 640 and 1152. Root-only coin projections miss new spawns and pool reuse. The model also omits interaction conflicts and forecasts ideal headings before pad quantization.
* Starting at 101741 with spacing 128, plan 5 uses offsets −128, −128, +384, −128, 0, −512 at relative indices 0, 6, 11, 14, 19, 29. Estimated 101788 became 101786 live. The 158 individual shell steps from 101628 through 101786 matched the GPU audit. The selected sweep and direct star reproduced byte for byte.

## The cutscene cost

Playing v135 from input 101778 immediately after the 101786 prefix ended the SL window with only 90 coins and 89 stars. The new route instead aims across the loose yellows to 94 at 101815. The next reds give 96 at 101839 and 98 at 101858. It uses the WR intended yaw relative to the live camera for the crossing, then holds a 17400 heading with a braking jump at 101911. The counter reaches 100 on the last red at 101928 during a fresh shell jump. Mario reaches the star 104 inputs later.

The early grab leaves Mario in FALL_AFTER_STAR_GRAB at (4720, 1210, −5198). His position stays fixed from 102033 through 102148 in the second cutscene. Star dance starts at 102160. WR takes the last red at 101939 for 99 and a separate yellow at 101943. Its star dance starts at 102048. My earlier reverse approach reached 99 but missed the separate yellow. In that replay the three moving coins near the approach were around X 3625–3811 at 101971. WR had one at X 4276 at 101942. A useful next test is to preserve 97 until red 8 and manipulate the nearby three-coin scatter for a fourth-tick pickup.

Control resumes at 102275. I steered a rollout, dive, rollout and slide down the slope. Of 1,056 exit bank variants at [102289,102322), 532 hit star 91 by 102397. The selected +8 X at index 102289 hit at 102391. The v135 post-grab inputs then reached L6A2 after 123 ticks versus 114 for WR. Even matching the WR post-grab duration would leave the route late.

## Reproduction from venturi/

Use the shared verified 101789 prefix for the tangent grid. The CLI verification commands run from the main Venturi directory for its ROM and Python paths. No sidecar or Rust build is required.

```bash
w=/workspaces/sm64-combined
v=$w/sm64-AI-binds/venturi
d=$v/runs/ds_swarm/shared_notes
p=$w/sm64-binds/python/.venv/bin/python
t=$w/sm64-AI-binds/backbone/.venv/bin/python
rom=$w/sm64-binds/baserom.us.z64
f=tools/gpu_matrix/sl_shell_inverse_planner.py
k=$d/astra_k42_inverse_c88_101790_cf4.m64
r=$d/us_v135_cf4_120star_128778_nosave_FRAMES_WR.m64
s=$d/astra_k42_stick_c88_101789_cf4.m64
o=$(mktemp -d)
$t tools/gpu_matrix/test_sl_shell_inverse_planner.py
$p $f pickups $rom $k 101600 101714 $o/bank.jsonl
$p $f trace $rom $r 101628 102390 $o/wr.json
$p $f trace $rom $s 101741 101789 $o/s.json
$p $f trace $rom $s 101741 101789 $o/c.json --coast 101741
$t $f sweep $o/s.json $o/c.json $o/grid.json --tangent 128 --until 101789
$p $f play $rom $s $o/s.json $o/grid.json $o/88.m64 --all
$p $f direct $rom $o/88.m64 $o/wr.json $o/90.m64
cmp $o/90.m64 $d/astra_k42_direct_sl7_102032_cf4.m64
exit_movie=$d/astra_k42_direct_L6A2_102514_cf4.m64
$p $f trace $rom $exit_movie 101628 102514 $o/exit.json
$t $f audit 101628 101786 $o/exit.json
(cd $v && python3 tools/venturi_cli.py verify $o/90.m64 --rom us --expect-stars 90)
(cd $v && python3 tools/venturi_cli.py verify $exit_movie --rom us --expect-stars 91)
```
