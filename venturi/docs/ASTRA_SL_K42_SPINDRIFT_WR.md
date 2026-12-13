# US SL k42 Spindrift intercept

**No merged cutscene or new record.** The hop reaches Red #7 at f101853, the Spindrift burst at f101902 and Red #8 at f101934 with 99 coins. It freezes without coin 100. The v135 control still has Grand Star first_hit 128777 with one trailing input. No changed SL exit qualified for a suffix splice, save scan, VI score or boot twin.

## Where the 18 inputs go

F means the state after F inputs. The table uses US power-on traces. Burst is the first state with the eastern Spindrift gone and three age-one yellows present. The contact test uses the preceding state.

| Event | v135 | Skip | Hop |
|---|---:|---:|---:|
| 88 coins | 101778 | 101786 | 101786 |
| X, Z at 88 | −2065, −4335 | −2445, −3142 | −2445, −3142 |
| 93 coins | 101804 | 101816 | 101807 |
| Red #6 (95) | 101813 | 101839 | 101836 |
| Red #7 (97) | 101831 | 101857 | 101853 |
| Burst | 101878 | 101907 | 101902 |
| Red #8 (99) | 101939 | 101928 | 101934 |
| 100 coins | 101943 | absent through 101932 | absent through 101950 |

From 88 to Red #6 at (−529, 1050, −5329), v135 travels 1910.5 XZ units in 35 inputs and skip travels 3075.7 in 53. Even the starting distances to its center differ by 1078.5 units (1829.0 vs 2907.5). Both then take 18 inputs to Red #7 at (416, 1050, −4522). The enemy is still over 3300 X units east. The proposed f101828–101842 kill predates even the hop's seventh red. Relative to v135, skip loses three more inputs between Red #7 and the burst (50 vs 47), then takes 21 vs 61 from burst to Red #8. It arrives facing east at yaw 17458 and speed 30.6 while v135 faces west at −16323 and speed 59.6.

The hop restores (0, −103, 58) at zero-based index 101786. This gets five meadow yellows by f101807. It jumps over the slope on 101811, jumps again on 101855, rides the wind and holds A on 101882–886. The final arc turns back west. The planner converts the fixed world headings to raw sticks using live Lakitu yaw. Camera buttons match skip throughout their common inputs. RTX 4080 PyTorch matched 36 one-step transitions through 101822 bit for bit. Extending the single-plane model to 101829 predicts a false landing on 101823. All reported trajectories use WASM for the entire interval.

## Collision evidence

Rounded XYZ and velocity after the first movement. The last enemy positions are (3795.081, 1053.462, −5200.080), (3802.063, 1053.803, −5196.195) and (3793.670, 1053.667, −5196.337) respectively.

| Run | First position | Velocity |
|---|---|---|
| v135 | 3804.505, 1104.713, −5198.356 | 9.424, 51.046, 1.723 |
| | 3794.998, 1103.219, −5199.813 | −0.083, 49.553, 0.267 |
| | 3796.189, 1102.470, −5199.977 | 1.108, 48.803, 0.102 |
| Skip | 3801.013, 1100.801, −5199.041 | −1.050, 46.719, −2.846 |
| | 3808.637, 1103.152, −5195.142 | 6.574, 49.070, 1.053 |
| | 3801.795, 1101.989, −5201.463 | −0.268, 47.906, −5.269 |
| Hop | 3795.051, 1101.788, −5194.864 | 1.381, 47.859, 1.473 |
| | 3795.370, 1107.689, −5189.406 | 1.700, 53.761, 6.931 |
| | 3799.042, 1101.273, −5202.637 | 5.372, 47.344, −6.300 |

Red #8 is at (4750, 1061, −5230). For pickup on R+4 the last useful XZ distance is at R+3. It is 136.98 on v135, 808.13 on skip and 697.66 on hop against radius 137. Hop freezes at (4554.88, 1065.07, −5147.25) on R+4. Waiting another two inputs adds no travel. Even with no drag, 10 units per tick from f101902, 65 per tick west for Mario and both 137-unit contact allowances, the hop lacks 62.33 X units at R=101934.

## Conditional timing limit

The planner's budget command projects each leg onto the direction between its centers, starting at 88 coins. Each red can reduce the total by at most 137 times the norm of the change in unit direction. The final enemy contact allows 37 + 90 units. This ignores meadow pickups, turn limits and height. At the hop's observed enemy position, the lower bound is 7155.36 units. Actual travel to the pre-contact state is 7442.23.

Assume 64 units per tick plus 420 total extra units. This is an empirical allowance for wind, collision pushes and high speed. Summing positive XZ step excess over 64 gives 389.24 on v135, 342.11 on skip and 406.84 on hop. With this allowance even the relaxed hop requires 106 travel ticks, then the collision input, giving earliest burst f101893. A 15-input advance over skip would require f101892. The literal f101842 target would require over 3600 extra units.

At R=101935 this allows at most 46 coin moves before the fourth-tick collision. In sm64-port, bhvSingleCoinGetsSpawned sets drag 1000, decoded as 10 in behavior_script.c. object_helpers.c subtracts 0.001 times squared component speed from each magnitude. For speed v up to 10, the new squared speed is at most v² − 0.002v³/√2 + 0.000001v⁴ by the two-component norm inequalities. Rounding the drag down to 0.0007v² on scalar speed gives an optimistic travel estimate of 397.23 units. With the same shell and contact allowances the margin is −25.10 units for hop and −16.70 for skip. This assumes ordinary drag without wall pushes on coins. It does not bound other enemy origins, larger Mario displacements, a changed red order or a different meadow exit.

## Midlevel checks

The existing midlevel-0f stick1 and wiggle2 generator replayed each edit independently, keeping cf & 4 set. No SL camera edits per AGENTS.md. At f101911 the bank records eastern yellow velocities and infers spawn frames from age. Empty signatures mean no fresh eastern drops at that sample.

| Route and zero-based half-open indices | Rows | Earliest inferred burst | Reached 100 by 101950 |
|---|---:|---:|---:|
| Skip [101876, 101907) | 978 | 101907 | 0 |
| Hop [101807, 101876) | 2123 | 101902 | 0 |
| Hop [101876, 101902) | 786 | 101902 | 0 |

Of the late hop edits, 767 reached 97 → 99 on 101934 and eight on 101935. Across the late hop bank the largest sampled east velocity was 5.506. The 839 earlier edits with a measured burst and exactly 95 → 97 → 99 after 93 had 820 bursts at 101902 and 19 at 101903. The strongest reason to branch before f101786 is the start position relative to Red #6.

## Reproduction

The diagnostic astra_k42_hop_99c_cf4.m64 in shared_notes has SHA-256 4192c37811f4f39c29f3874008dcd92e627ecd71201d543fa6ec16d41b7693c6. Two generations matched byte for byte. Power-on verification with zero RAM edits gave 89 stars first_hit 100490, end L10A1, 99 coins, RNG 0x760c. Camera flags were 4 or 5 throughout the traced approach. Skip is extended with neutral inputs only in the bank to cover delayed pickups.

Run from the worktree venturi directory.

```bash
w=/workspaces/sm64-combined
v=$w/sm64-AI-binds/venturi
d=$v/runs/ds_swarm/shared_notes
p=$w/sm64-binds/python/.venv/bin/python
g=$v/../backbone/.venv/bin/python
rom=$w/sm64-binds/baserom.us.z64
r=$d/us_v135_cf4_120star_128778_nosave_FRAMES_WR.m64
s=$d/seed_k42_c88_101786_cf4.m64
k=$d/astra_k42_skip_99c_cf4.m64
f=tools/gpu_matrix/sl_shell_inverse_planner.py
o=$(mktemp -d)
$g tools/gpu_matrix/test_sl_shell_inverse_planner.py
$p $f intercept $rom $s $k $o/hop.m64
$p $f trace $rom $r 101778 101950 $o/wr.json
$p $f trace $rom $k 101786 101932 $o/skip.json
$p $f trace $rom $o/hop.m64 101786 101950 $o/hop.json
$g $f audit 101786 101822 $o/hop.json
for n in wr skip hop; do $p $f budget $o/$n.json; done
$p $f pickups $rom $k 101876 101907 $o/skipbank.jsonl --merge
$p $f pickups $rom $o/hop.m64 101807 101876 $o/early.jsonl --merge
$p $f pickups $rom $o/hop.m64 101876 101902 $o/hopbank.jsonl --merge
(
  cd $v
  for m in $s $k $o/hop.m64; do
    python3 tools/venturi_cli.py verify $m --rom us --expect-stars 89
  done
  python3 tools/venturi_cli.py verify $r --rom us --expect-stars 120 --expect-grand-star
)
```
