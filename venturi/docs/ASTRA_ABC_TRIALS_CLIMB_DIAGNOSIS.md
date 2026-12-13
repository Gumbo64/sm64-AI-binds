# ABC Trials without A

## What stalled in v3

The read-only archive census grouped cells by encoded level and area. At the snapshot, Trials had 6,175 cells in L9A1 and Boot had one in L1A0. Every Root cell decoded to an exit zone.

| Zone | Unmatched cells |
|---|---:|
| L16A1 | 3,959 |
| L26A1 | 452 |
| L6A1 | 368 |
| L6A3 | 228 |

These keys prove where control went. They do not identify the cause of every warp. The last periodic Root count reached 6,145. The run ended after 161,360,724 frames in 600.1 s with 12,964 cells. Thompson reported trial 21,806 (3% change, 2% improvement) and gpu_ts 66,447 (24%, 22%). Ascent01 had 255 cells / 3 values and OpeningSlide 151 / 4. One Ascent02 cell appeared around 501 s. Its old box began at Y140, so activation alone cannot establish the landing. No Ascent03 appeared.

| Directive | Attempts | Met | Reported gain |
|---|---:|---:|---:|
| GoTo | 9,847 | 3,586 | +172 |
| SpeedBuild | 27 | 0 | +30 |
| DiveRollout | 3,781 | 90 | +1,527 |
| SlideKick | 3,703 | 53 | +1,293 |
| Door | 3,899 | 1,944 | +3,648 |

Arc was absent from the printed totals. GoTo could satisfy the old Y −48..−8 box by falling. A direct heading misses the rear setup, repeated quarter-step dives, sign contact and paused B release. A single local technique can succeed without gaining a floor. The archive also merged rising and falling approaches. The global grid adjustment already reduced horizontal log spacing from 11 to 8 while the explicit Y setting stayed at 10.

Run the new atlas without the old `--grid-add -3`. Trials now uses log spacing 8/7, airborne velocity sign and health. Above Y4700 it inherits Root spacing and retains health. Uniform fine spacing caused 1,361 controllable loop frames over the full route (1,320 at 9/7). Boot uses 14. L16, L26 and L6 have dedicated stages with zero-frame caps. Their pruning requires stage barriers enabled. The reference audit covers the successful route and synthetic regression states cover the four exits. No new search measured occupancy.

## Reference physics

`abc_trials_parity.py` matched XYZ and action on all 56,607 trace samples against the hack WASM. The table uses trace polls P. The corresponding post-input frame is P−1. The route describes observed solutions. Other maneuvers may also work.

### Trial 1 collision

From `abc_trials_extract.py`, the local horizontal surface-0 tops are as follows. For each rectangle let A, B, C, D be (xmin,zmax), (xmax,zmin), (xmin,zmin), (xmax,zmax) at the indicated Y. Top triangles are ABC and ADB. With lowercase letters for the lower corners, the spawn walls are CaA, Cca, BcC, Bbc, DbB, Ddb, AdD and Aad. The underside is bac and bda.

| X | Z | Top Y | Bottom Y |
|---|---|---:|---:|
| −7100..−6900 | 7450..7850 | 0 | −100 |
| −7800..−6200 | 5300..6900 | 225 | 125 |
| −7800..−6200 | 3700..5300 | 381 | 225 |

The death plane is type 10 at Y−8000. The intermediate step comes from live `bhvMessagePanel` (slot 177) at (−7000,0,7550). Wooden sign collision spans local X −44..45, Y −9..126, Z −12..20. Its top uses CAD and CDB under the same convention. Integer truncation keeps X −7044.99 on that edge.

The reference walks at P22, decelerates at 30, stops at 39 and punches at 43 to position near Z7848 by 58. Weak reverse walking sets up freefall at 115. Ground B needs speed ≥29 and strong stick (>48) to dive. Air B bypasses the speed gate. From Y−60 at 121, dives at 122, 124 and 126 recapture the edge in short slides at approximately 18, 32 and 44 speed. A release between attacks allows another B press. The rollout at 128 launches at +30, showing +26 after gravity. Rise after n updates is 30n − 2n(n−1), peaking at 128 after eight. Floor snapping adds reach.

P133 lands on the sign. P134 steps off. B with Start, release in pause and resume during 135–138 permit an immediate rollout at 139. P143 crosses (−7048,236,7303) in air. The landing is Y225 at 152. The new controller can set up the corner without the punch. No ledge grab occurs here. On a grab the policy holds toward the wall for the slow climb after the ten-frame lockout.

### Trials 2–10

| Trial | Reference sequence |
|---|---|
| 2 | P169 ground dive (+20, gravity 4), 179 slide, 180 rollout, 188 floor snap to Y381. |
| 3 | P200 dive, 211 roll, 220 Y531. Edge dives and rolls at 233, 244, 258 reach Y681, 831, 980 at 240, 251, 267. The first three pads occupy Z3700..3850 with X ranges −7500..−7300, −7100..−6900, −6700..−6500. |
| 4 | Redive along X−6200 at P285/287/289. Dive 313 and roll 324 reach the Y980 strip at Z1124..1246 by 340. Cross to X≈−7801, freefall 445, dive 449/451/453, pause-buffer the release and roll 457. The eighth update snaps to Y1186 at 464. |
| 5 | Roll 500 outside X−7850 past the Y1426 obstacle at Z−1441..−863. Roll 538 to the normal ramp at 547 (rise 1179 over 358 toward −Z). Alternate neutral at low speed to reach Y2365 at 619. Roll 658 onto surface 46 at 663 (X−7800..−7400, Z−4999 to −5599). Edge dives from 675 reach Y2965 by 696. Z at 758 at speed 49, slide kick 759 (+12, gravity 2), cross X−6000 to −4556. Contact at 787 gives +23 on Y2555, then Y2578 at 788 and kick slide at 811. |
| 6 | Roll 872, Skeeter bounce 885 at Y2685 with +26 remaining, land 893 at Y2809. |
| 7 | Goomba damage at 1044 followed by 26 more soft knockback entries through 2481, passing recovery hearts at X−1256, −1056, −856 and −656. Roll 2596, Goomba bounce 2610 at Y2914 (+26), land 2617 at Y3038. |
| 8 | Roll 2631, Spindrift twirl 2644 at Y3198 (+76), land 2665 at Y3984. |
| 9 | Roll 2864, Boo bounce 2872 at Y4156 (+26), land 2879 at Y4279. |
| 10 | Roll 3183, airborne Goomba knockback 3186 at speed −16, second impulse 3191 at Y4511 (+26), backward ground knockback 3200 at Y4629. No Whomp was needed. |

## Reproduction and limits

Set `S` to the supplied scratch directory. From `venturi/`, use the worktree Cargo environment and run

```bash
export ABC_TRIALS_ROM="$S/abc_trials.z64"
export VENTURI_WASM_OVERRIDE="$S/sm64_headless_abc_trials.wasm"
export ABC_TRIALS_REFERENCE="$S/jongyon_iCantTurnBackTime61b_3rdEra_2.m64"
cargo test --locked -p venturi --test abc_climb -- --nocapture
a="$CARGO_TARGET_DIR/debug/atlas_audit"
at=engine/atlases/abc_trials_0xa.json
"$a" validate --atlas "$at"
"$a" tas --atlas "$at" --m64 "$ABC_TRIALS_REFERENCE" --rom "$ABC_TRIALS_ROM" \
  --from 0 --to 56607 --max-root-frames 0 --max-loop-pct 1
```

Validation returned zero errors and warnings. The TAS gate exited 0 with zero Root frames, 531/54,172 controllable loop frames (0.98%), and zero dead or flickering lenses among 85. The summary prints `FAIL` for nonzero loops even when the configured threshold succeeds.

The live test forbids 0x8000. Starting from neutral boot, it selects the nearest rising atlas target for each requested directive and plays its first generated policy. Starting with Arc, GoTo or SpeedBuild, then GoTo and four Arc segments, each reached Y126 at frame 54, crossed Y236 at 64, landed on Y225 at 73 and hit Y381/531/681/831/980 at 109/141/174/185/201. This checks actual WASM states, including support on an object at Y126. No replay data enters this test.

Later tests replay only the specified prefix, then use the first Arc policy with A forbidden. The following start → contact frames were observed.

| Mechanic | Frame pair | Y |
|---|---|---:|
| Narrow gap, three dives and buffered rollout | 447 → 463 | 1186 |
| Steep walk | 546 → 618 | 2365 |
| Slippery edge | 662 → 700 | 2965 |
| Crouch, slide kick and bounce | 756 → 786 | 2555 |
| Skeeter | 880 → 892 | 2809 |
| Goomba | 2605 → 2616 | 3038 |
| Spindrift | 2636 → 2664 | 3984 |
| Boo | 2868 → 2878 | 4279 |
| Air knockback | 3183 → 3199 | 4629 |

The narrow gap landed at Z737.70. Neutral for the last two updates stopped at Z738.14 and missed. The controller uses low forward pressure near the apex. Its edge heuristics assume nearly axis-aligned rectangular collision and available B and Start. Enemy targeting estimates contact from current object positions. The checkpoint tests establish floor contacts and a positive kick rebound. They leave the intervening traversal, damage management and autonomous directive selection unverified. No continuous ten-trial completion or timesave is claimed.
