# US SL k=42 contacts before f101714

**No WR.** The earliest verified 93 → 95 contact in this work was f101834. The best verified approach through f101825 reached Red #6 at f101824 with 86 → 88. That leaves seven coins missing for the proposed three reds and one Spindrift yellow. Neither prefix qualifies for a merged exit, suffix splice, save skip, boot twin or VI score. The US v135 power-on control passed with 120 stars and Grand Star first_hit 128777.

## Measured splits

Frame F follows F inputs. The supplied seed ends at 101628. Hop and both new prefixes match all its inputs. Aligned uses v135 starting at input index 101650 immediately after that seed. The live pool contains 29 active Moneybags at both landings, f101628 on k=42 and f101650 on v135. The seed name alone does not establish the active count.

| Event | v135 | Aligned | Hop | Early turn | Full count |
|---|---:|---:|---:|---:|---:|
| Coins at 101628 | 10 | 10 | 10 | 10 | 10 |
| 101678 | 19 | 22 | 22 | 22 | 22 |
| 101714 | 37 | 43 | 43 | 45 | 43 |
| 101717 | 40 | 46 | 46 | 48 | 46 |
| 101726 | 47 | 52 | 52 | 48 | 52 |
| 101741 | 62 | 57 | 58 | 54 | 58 |
| 101756 | 73 | 63 | 64 | 60 | 64 |
| 101778 | 88 | 65 | 80 | 78 | 80 |
| 101786 | 89 | 65 | 88 | 82 | 88 |
| XZ to Red #6 at 101786 | 1413.5 | 323.5 | 2907.5 | 2225.3 | 2907.5 |
| 101804 | 93 | 67 | 92 | 85 | 92 |
| 101813 | 95 | 67 | 93 | 86 | 93 |
| Red #6 | 101813 | 101791 | 101836 | 101824 | 101834 |
| Coin transition | 93 → 95 | 65 → 67 | 93 → 95 | 86 → 88 | 93 → 95 |
| Bursts through 101813 | 27 | 23 | 28 | 27 | 28 |
| Yellow spawns | 135 | 115 | 140 | 135 | 140 |
| Yellow pickups | 83 | 55 | 83 | 76 | 83 |
| Other yellow disappearances | 1 | 6 | 6 | 7 | 6 |

The pickup order matters. All five v135 yellows after 88 come from the **first four bursts**. In pickup order their birth frames are 101662, 101660, 101657, 101654 and 101654. Hop's corresponding births are 101741, 101749, 101647, 101738 and 101698. Simply steering toward the red earlier abandons the late scatter. The aligned route leaves six bags active at f101741.

Changing input 101654 from (−44,89) to (−36,89) moves one burst from 101706 to 101685. On the early turn, the next gap between bursts runs from 101703 to 101728. The counter stays at 48 from 101717 through 101728 while v135 goes from 40 to 49. By 101741 the early turn is eight behind v135. It takes 32 more yellows by 101806, then none up to the red. The specific remaining problem on this route is collecting along the turn before the 101728 burst. At 101720 the nearest yellow within the planner's vertical band is about 145 XZ units away, outside the 137 radius. Closing that distance alone would collect only one coin.

The full-count prefix keeps hop's harvest. It changes the stick at index 101786 to (−103,60), holds A one additional input at 101811 and continues (6,116) at 101831–101833. At 101833 Mario is at (−639.742,973,−5251.849). The red at (−529,1050,−5329) disappears on the next tick. The earlier contact changes the heading toward Red #7. No downstream gain is established.

## RTX 4080 projections and live WASM

Each grid used the existing six-arc planner with 531441 lanes and replayed the first 64 in US WASM. Counts refer to the state before the two-coin pickup. The last two columns show the best count and earliest frame attaining it in each window. A dash means no observed contact in that window.

| Guide and grid | Start | Aim | End | By 101813 | 101814–101825 |
|---|---:|---:|---:|---:|---:|
| Wiggle at 101639, turn | 101678 | 101780 | 101825 | 55 @ 101807 | 60 @ 101820 |
| Hop, turn | 101690 | 101781 | 101835 | — | 75 @ 101820 |
| Hop, tangent 1024 | 101706 | 101781 | 101825 | — | 78 @ 101824 |
| Stick at 101654, turn | 101712 | 101789 | 101825 | 72 @ 101812 | 83 @ 101824 |
| Turn plus wiggle at 101748, turn | 101703 | 101774 | 101813 | 74 @ 101811 | — |
| Same, tangent 640 | 101712 | 101790 | 101825 | — | 82 @ 101822 |
| Same, tangent 1024 | 101752 | 101802 | 101825 | — | 86 @ 101824 |

The 101639 wiggle used (16,−103), (9,95). It reached 26 at 101678 but only 35 at 101714 before replanning. The hop stick1/wiggle2 bank over [101628,101714) yielded 2610 rows, none reaching the red by 101825. On the 83-coin turn, 4907 variants over [101628,101789) gave 4780 contacts by 101825. The 101748 wiggle reached 86 before contact at 101825. The final tangent brought that count to the red at 101824. A further 2474 edits over [101656,101739) on the wiggle route peaked at 86 by 101825.

The meadow option tracks subsequent guide spawns separately from coasting root coins, including slots reused after disappearance. Later origins and scatter depend on the inputs. The single-plane prediction can also miss slope transitions and interaction conflicts. The early turn matched all 158 one-step shell predictions through 101786. Neither that audit nor the samples establish a global limit.

## Files and reproduction

Both recordings below passed the US CLI from power-on with zero RAM edits, 89 stars first_hit 100490 and camera flags in {4,5,7} over the traced interval. The separate traces establish the red contacts. Files are in the main workspace's venturi/runs/ds_swarm/shared_notes directory.

| Recording | SHA-256 |
|---|---|
| astra_k42_pre1714_red6_101834_95c_cf4.m64 | 5309adc69adfb3e42e45b59b4ed9654b7bdba3936c2a15a869ddba86cd7cbea5 |
| astra_k42_pre1714_red6_101824_88c_DIAGNOSTIC_cf4.m64 | 6bbd8a8decd79b05e6c3e60a9673a9ae60792b08c0362ec907bfd2463a303fef |

The five CSVs share the prefix `astra_k42_pre1714_` and suffixes `v135.csv`, `aligned.csv`, `hop.csv`, `86c.csv` and `93c.csv`. The first three end at 101813 and the last two at their respective red contacts. Burst XYZ uses the parent immediately before removal. Spawn XYZ uses the first observed coin state. Pickup and loss XYZ use the final observed state. Pair a coin slot with its birth frame to distinguish reuse.

Run from the worktree venturi directory.

```bash
w=/workspaces/sm64-combined
v=$w/sm64-AI-binds/venturi
d=$v/runs/ds_swarm/shared_notes
p=$w/sm64-binds/python/.venv/bin/python
g=$v/../backbone/.venv/bin/python
rom=$w/sm64-binds/baserom.us.z64
r=$d/us_v135_cf4_120star_128778_nosave_FRAMES_WR.m64
k=$d/astra_k42_hop_99c_cf4.m64
s=$d/seed_k42_30bags_101628.m64
f=tools/gpu_matrix/sl_shell_inverse_planner.py
o=$(mktemp -d)
$g tools/gpu_matrix/test_sl_shell_inverse_planner.py
$p $f red6-prefix $k $o/full.m64
cmp $o/full.m64 $d/astra_k42_pre1714_red6_101834_95c_cf4.m64
$p $f trace $rom $r 101628 101813 $o/v135.json
$p $f trace $rom $s 101628 101813 $o/aligned.json --guide $r
$p $f trace $rom $k 101628 101850 $o/hop.json
for n in v135 aligned hop; do
  $p tools/gpu_matrix/sl_meadow_events.py $o/$n.json $o/$n.csv
  cmp $o/$n.csv $d/astra_k42_pre1714_$n.csv
done
$p $f pickups $rom $k 101628 101714 $o/bank.jsonl --red6
```

To reproduce the early turn, apply the fixed stick at 101654 to hop. The first play exports through contact. Restore hop's remaining inputs for the second trace and apply the two-stick wiggle. All indices below are zero-based.

```bash
$p - "$k" "$o/mid.m64" <<'PY'
import pathlib, struct, sys
a = bytearray(pathlib.Path(sys.argv[1]).read_bytes())
struct.pack_into("bb", a, 1026 + 4*101654, -36, 89)
pathlib.Path(sys.argv[2]).write_bytes(a)
PY
$p $f trace $rom $o/mid.m64 101628 101850 $o/mid.json
$p $f trace $rom $o/mid.m64 101712 101850 $o/free.json --coast 101712
$g $f sweep $o/mid.json $o/free.json $o/grid.json --turn-from 101712 --aim 101789 --until 101825 --deadline 101825 --meadow
$p $f play $rom $o/mid.m64 $o/mid.json $o/grid.json $o/turn.m64 --all
$p - "$k" "$o/turn.m64" "$o/fast.m64" <<'PY'
import pathlib, struct, sys
a = bytearray(pathlib.Path(sys.argv[1]).read_bytes())
turn = pathlib.Path(sys.argv[2]).read_bytes()
a[1024:len(turn)] = turn[1024:]
for i, pair in enumerate([(103,-81), (78,-72)], 101748):
    struct.pack_into("bb", a, 1026 + 4*i, *pair)
pathlib.Path(sys.argv[3]).write_bytes(a)
PY
$p $f trace $rom $o/fast.m64 101628 101850 $o/fast.json
$p $f trace $rom $o/fast.m64 101752 101850 $o/coast.json --coast 101752
$g $f sweep $o/fast.json $o/coast.json $o/last.json --tangent-from 101752 --tangent 1024 --aim 101802 --until 101825 --deadline 101825 --meadow
$p $f play $rom $o/fast.m64 $o/fast.json $o/last.json $o/early.m64 --all
cmp $o/early.m64 $d/astra_k42_pre1714_red6_101824_88c_DIAGNOSTIC_cf4.m64
$p $f trace $rom $o/early.m64 101628 101824 $o/early.json
$g $f audit 101628 101786 $o/early.json
for m in $o/early.m64 $o/full.m64; do
  (cd $v && python3 tools/venturi_cli.py verify $m --rom us --expect-stars 89)
done
```
