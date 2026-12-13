# US SL k42 return crossing

**All seven burst, no WR.** The best result through f101820 was 81 → 83 at Red #6 on f101807. The tight loop reached 85 → 87 on f101824. It needs eight more yellows and four fewer inputs even under the relaxed deadline. No candidate qualified for the single cutscene, L6A2 comparison, suffix splice, save skip, VI score or boot twin. I verified the v135 control from power-on with 120 stars and Grand Star first_hit 128777.

## Live US WASM splits

Frame F follows F inputs. The last two columns count only drops from the seven surviving west-guide bags at f101741. Each burst produced five drops. The first five coin columns are total counts.

| Line | 101715 | 101726 | 101741 | 101760 | 101786 | Red #6 | Before → after | Spawned | Taken |
|---|---:|---:|---:|---:|---:|---:|---|---:|---:|
| [West guide](ASTRA_SL_PAIN_POINTS_CRACKED.md) | 52 | 62 | 70 | 76 | 79 | 101797 | 79 → 81 | 0 | 0 |
| Late | 52 | 62 | 70 | 76 | 79 | 101807 | 81 → 83 | 0 | 0 |
| Outbound | 38 | 47 | 56 | 62 | 68 | 101804 | 69 → 71 | 15 | 5 |
| Coast then turn | 52 | 55 | 55 | 59 | 60 | 101821 | 60 → 62 | 35 | 0 |
| Turn | 52 | 56 | 59 | 67 | 72 | 101807 | 75 → 77 | 35 | 0 |
| Full turn loop | 52 | 56 | 59 | 65 | 79 | 101823 | 79 → 81 | 35 | 13 |
| Tight | 52 | 56 | 59 | 68 | 85 | 101824 | 85 → 87 | 35 | 16 |
| Fast-grid | 52 | 56 | 59 | 65 | 82 | 101827 | 83 → 85 | 35 | 17 |

The west guide has already passed the seven by f101741. Tight branches at input 101715 and has **59** at f101741. It collects 16 of the 35 new drops, but only 69 coins from all other sources before Red #6 versus 79 on West. The net gain is six. On Tight the first pickup from a target was 27 frames after its burst, and the last was at 101781. These are measured pickup times, not a fixed delay. Outbound burst 78, 118 and 89 at 101700, 101703 and 101706. It took five of those drops at 101733, 734, 737, 760 and 764. The early detour had already cost 15 coins at 101726.

## West positions and Tight events

XYZ rounded to units. The last two columns give Tight frames minus 101000. The common pre-burst pool is at f101628.

| Slot | West 101730 | West 101741 | West 101760 | Burst | Pickups |
|---|---|---|---|---:|---|
| Mario | -2350,1135,-3582 | -2463,1169,-4089 | -2298,1203,-4876 | | |
| 76 | -2325,1202,-3068 | -2108,1345,-3096 | -1896,1113,-3206 | 746 | 775,781 |
| 78 | -2345,1174,-2855 | -2363,1291,-3030 | -2290,1139,-3402 | 740 | 767 |
| 84 | -2833,1082,-2880 | -2830,1212,-2800 | -2756,1309,-2559 | 729 | 768,777 |
| 89 | -2603,1159,-2802 | -2621,1276,-2978 | -2533,1124,-3346 | 737 | 764,766,771,774 |
| 90 | -2283,1092,-2953 | -2391,1091,-2946 | -2529,1097,-3047 | 743 | 779,780 |
| 103 | -2729,1098,-2827 | -2736,1213,-2952 | -2619,1175,-3311 | 734 | 770,773,778 |
| 118 | -2715,1090,-2972 | -2931,1117,-3007 | -3235,1293,-3226 | 731 | 769,776 |

## Controls and verification

I used the existing shell inverse planner directly on the RTX 4080. Ten grids of 531441 projections each were checked with 64 live plans per grid. The model reuses observed drops and can miss changes to the burst order. These are sample maxima. The existing stick1 and wiggle2 banks yielded 2829 rows on Late over [101690,101780) and 1961 on Fast-grid over [101715,101777). Late stayed at 81 before red. Fast-grid peaked at 85 before red at 101827.

The full turn loop uses start 101715, cuts [1,11,26,32,40], rates [-1000,0,2048,0,2048,2048], aim 101768. Tight follows it to 101741 then uses tangent offsets [4608,4608,6144,6144,6144,-1536] relative to the loop yaw, cuts [6,12,18,24,30], aim 101777. Late follows West to 101739 then uses rates [0,-2048,-512,0,-1024,512], cuts [9,17,26,35,43], aim 101791. Guide padding after the West endpoint uses the corresponding inputs of astra_k42_hop_99c_cf4.m64. Steering preserves camera buttons.

The four shared diagnostic prefixes passed CLI verification from Frame 0 at 89 stars, first_hit 100490, zero RAM edits. Separate traces confirm Red #6 removal, the two-coin increment and camera bit 4 throughout the measured interval. Full-precision West coordinates, speed and yaw are in astra_return42_map.jsonl. Parent-specific accounting is in astra_return42_events.jsonl in the same directory.

```bash
w=/workspaces/sm64-combined
s=$w/sm64-AI-binds/venturi/runs/ds_swarm/shared_notes
p=$w/sm64-binds/python/.venv/bin/python
d=$(mktemp -d)
for k in west late turn tight fast-grid; do
  m=$s/astra_return42_${k}_DIAGNOSTIC_cf4.m64
  if [ "$k" = west ]; then m=$s/astra_crack_k42_red6_101797_81c_cf4.m64; fi
  python3 tools/venturi_cli.py verify "$m" --rom us --expect-stars 89 || exit 1
  end=$(( $(stat -c%s "$m") / 4 - 256 ))
  "$p" tools/gpu_matrix/sl_shell_inverse_planner.py trace "$w/sm64-binds/baserom.us.z64" "$m" 101628 "$end" "$d/$k.json"
done
"$p" tools/gpu_matrix/sl_return_bags.py "$d"/{west,late,turn,tight,fast-grid}.json --map "$d/map.jsonl"
"$w/sm64-AI-binds/backbone/.venv/bin/python" -m unittest discover -s tools/gpu_matrix -p 'test_sl*.py'
```
