# US SL k=42 meadow exit and Red #6

**Red #6 at f101808 and a Spindrift yellow four frames after Red #8, ending at 83 coins.** The highest count among the tested on-time approaches was 77 before Red #6, 16 short. Neither diagnostic reaches the 100-coin star. No merged cutscene, L6A2 splice, save scan, boot twin, VI score or new record. US v135 passed Frame-0 verification with Grand Star first_hit 128777.

## Coin budget and measured splits

Frame F follows F inputs. Both v135 and the [previous hop](ASTRA_SL_K42_SPINDRIFT_WR.md) collect five more Moneybag yellows after 88. On v135 those contacts occur at 101785, 101787, 101792, 101793 and 101804. On hop they occur at 101789, 101792, 101801, 101802 and 101807. Neither picks up a yellow between Red #6 and Red #8. For this order, 100 − 6 red value − 1 final yellow = **93 before Red #6**. Leaving at 85 would require eight more yellows before the sixth red or a changed pickup route.

| Event | v135 | Previous hop | Early exit |
|---|---:|---:|---:|
| Coins at 101741 | 62 | 58 | 58 |
| Coins at 101786 | 89 | 88 | 76 |
| XZ distance to Red #6 at 101786 | 1413.5 | 2907.5 | 1161.3 |
| Red #6 | 101813 (93→95) | 101836 (93→95) | 101808 (76→78) |
| Red #7 | 101831 (95→97) | 101853 (95→97) | 101829 (78→80) |
| Eastern Spindrift burst | 101878 | 101902 | 101881 |
| Red #8 | 101939 (97→99) | 101934 (97→99) | 101945 (80→82) |
| Next yellow | 101943 | absent through 101950 | 101949 (82→83) |

The early exit reaches 76 at 101780. At 101786 Mario is at X −1528.817, Z −4738.306. Moving the exit solved the travel distance while losing pickups. The earlier 1078.5-unit comparison used each movie's own 88th coin. The table uses a common frame because the early exit never reaches 88.

The fixed crossing uses the stick1/wiggle2 bank's wig2_+8_+0 at input index 101810. The next two raw sticks are (92,84) and (66,92). Keeping the original sticks through 101882 after this edit preserves the desired scatter. The eastern Spindrift disappears and three age-one drops appear at 101881. At 101948 Mario is at (4428.504, 1053.376, −5350.920) and the yellow at (4297.207, 1049.187, −5377.974), 134.056 XZ units apart. The next state loses that yellow and gains one coin. The contact order works in this replay. A different harvest may change RNG and the scatter.

## RTX 4080 and live US WASM

The existing six-arc planner scores the first projected Red #6 contact with the count before that input. Exact 93 comes first, then the deadline, absolute count error and frame. Each grid had 531441 lanes. WASM replayed the leading 64 per grid, requiring disappearance of the identified red and a two-coin increase. The 158 single steps on hop from 101628 through 101786 matched PyTorch exactly. The forward model uses one floor plane, only the initial coin slots and horizontal red contact. Later spawns, slot reuse and slope changes limit its estimates. These samples give no global bound.

| Grid | Root | Aim after | End | Live by 101813 | Best pre-red count by deadline |
|---|---:|---:|---:|---:|---:|
| Turn | 101714 | 101775 | 101820 | 55/64 | 74 |
| Turn | 101726 | 101782 | 101850 | 54/64 | 77 |
| Turn | 101741 | 101777 | 101850 | 54/64 | 76 |
| Tangent 256 | 101741 | 101805 | 101850 | 0/64 | — |

Twelve tangent replays arrived with 93, earliest 101837. The most promising remaining change is to alter the bag contacts before 101714. At that point hop has 43 coins and its next burst is at 101727. Holding the harvest through 101741 leaves 35 yellows to collect before the sixth red.

## Verified files and reproduction

Both files in the main workspace's venturi/runs/ds_swarm/shared_notes retain all 101628 seed inputs. US CLI checks passed from power-on with zero RAM edits and 89 stars first_hit 100490. The coin events above come from separate live traces. Camera flags stayed in {4,5,7} during the traced segments. The 83-coin probe reproduced byte for byte.

| File | SHA-256 |
|---|---|
| astra_k42_red6_101808_r8plus4_83c_DIAGNOSTIC_cf4.m64 | 9cdc6dadc402c19404127cf6a9e16e41cc7e1c8148bb9912de2510d9596a1a94 |
| astra_k42_red6_101813_79c_DIAGNOSTIC_cf4.m64 | 2358869337398db30d8a2a0aedb6191066b3540ab8e5fd48bb0f2c30dd8a7b73 |

Run from the worktree venturi directory. Use the turn grid rows above to repeat the other roots. For the tangent row replace --turn-from 101741 with --tangent 256.

```bash
w=/workspaces/sm64-combined
v=$w/sm64-AI-binds/venturi
d=$v/runs/ds_swarm/shared_notes
p=$w/sm64-binds/python/.venv/bin/python
g=$v/../backbone/.venv/bin/python
rom=$w/sm64-binds/baserom.us.z64
k=$d/astra_k42_hop_99c_cf4.m64
f=tools/gpu_matrix/sl_shell_inverse_planner.py
o=$(mktemp -d)
$g tools/gpu_matrix/test_sl_shell_inverse_planner.py
$p $f trace $rom $k 101628 101950 $o/k.json
$g $f audit 101628 101786 $o/k.json
for start in 101726 101741; do
  aim=101782
  if [ "$start" = 101741 ]; then aim=101777; fi
  $p $f trace $rom $k $start 101850 $o/free.json --coast $start
  $g $f sweep $o/k.json $o/free.json $o/grid.json --turn-from $start --aim $aim --until 101850
  $p $f play $rom $k $o/k.json $o/grid.json $o/$start.m64 --all
done
$p $f exit-probe $rom $o/101741.m64 $k $o/probe.m64
$p $f trace $rom $o/probe.m64 101628 101950 $o/probe.json
cmp $o/probe.m64 $d/astra_k42_red6_101808_r8plus4_83c_DIAGNOSTIC_cf4.m64
cmp $o/101726.m64 $d/astra_k42_red6_101813_79c_DIAGNOSTIC_cf4.m64
for m in $o/probe.m64 $o/101726.m64; do
  (cd $v && python3 tools/venturi_cli.py verify $m --rom us --expect-stars 89)
done
```
