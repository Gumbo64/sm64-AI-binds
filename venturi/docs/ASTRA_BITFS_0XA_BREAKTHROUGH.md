# BitFS JP 0xA — full-health track transfer and stable handstand

**The track is reachable from Pyramid 2 with zero damage.** The new ride holds through reversal. The pole route separately gains three units of height from finishing the existing animation. Neither replay crosses the upper barrier. No timed course improvement is claimed.

## Verified movies

Files live under `/workspaces/sm64-combined/sm64-AI-binds/venturi/runs/bitfs_0xa/` outside Git. Both passed `python3 tools/venturi_cli.py verify FILE --rom jp --expect-stars 0` from power-on without RAM edits. Both end in L19A1 with two coins, 0x880 health and camera selection 0. A binary scan checked every controller sample from index 2960 inclusive, using the high bit of byte `1024 + 4*i`. Neither movie contains even a held A in that interval.

| Movie | First observed milestone | End | Samples scanned |
|---|---|---|---:|
| `v5_track_full_hp_f3682_jp.m64` | f3524 grounded on bhvPlatformOnTrack at (−1603.096, −3016, −250.263), fv 28.083 | f3682 idle (−569.214, −2867, −179.137) | 722 |
| `v5_pole_top_f3703_jp.m64` | f3700 y −1151, f3703 ACT_TOP_OF_POLE | f3703 (3890, −1149, 266) | 743 |

The v3 track reference first has non-airborne Mario with Mario object's platform pointer on the track at f3548 with 0x280 HP. The new movie meets this predicate continuously from f3524 through f3682, including x −321.680 at f3656. This leaves six more health wedges available. The supplied pole movie ends at f3699 in ACT_TOP_OF_POLE_TRANSITION (0x00100344). Four neutral frames complete it (0x00100345). Waiting another 496 frames did not move Mario off the pole.

## Reproduce the transfer

From `venturi/`, run the existing Triton screen directly with the backbone interpreter. The JP replay subprocess uses the binds interpreter.

```bash
V=/workspaces/sm64-combined/sm64-AI-binds
"$V/backbone/.venv/bin/python" tools/gpu_matrix/bitfs_pyramid_gpu_screen.py \
  --transfer "$V/venturi/runs/bitfs_0xa/v3_squish_cell85662_jp.m64" --approach
```

The RTX 4080 evaluated 262,144 pairs of raw stick holds over 45 frames. Deadzone and saturation make some pairs physically equivalent. Ranking uses the neutral track prediction at f3525 and the approximate pyramid rollout. JP WASM checked the top 1,024 with 60 additional neutral frames. **92** touched down, **90** remained at full HP without a lava boost, and **zero** entered ACT_SQUISHED. A repeat produced identical JSONL. The separate oscillation parity check matched 963 normal components bit-for-bit over f3279–3600, peak 0.554345. This parity applies only to the normal update with observed inputs. The GPU model omits exact collision and Mario action logic.

To reconstruct the selected movie, keep the first 3314 inputs of the v3 squish movie, then append these button-free raw stick holds in order. Frame numbers denote the state after that many inputs.

| Count | Stick X | Stick Y | End frame |
|---:|---:|---:|---:|
| 145 | 0 | 0 | 3459 |
| 21 | −80 | 0 | 3480 |
| 22 | 50 | 50 | 3502 |
| 23 | 60 | 0 | 3525 |
| 157 | 0 | 0 | 3682 |

## Geometry and remaining routes

Coordinates are from JP replay and the local JP port's `levels/bitfs` collision, script and trajectory data. Slots below identify these traces only.

* **Pyramid 2 and track.** The pivot is (−1945, −3225, −715). Its local top is y 307 with x/z bounds −306..307. The track has the same horizontal bounds, a 205-unit top and z 0 along its path. At f3525 the track origin is (−1887.648, −3215.736, 0). The successful crossing approaches from negative z, falls clear of the lip and lands near the forward corner. The track turns at x −608. Its level top at −2867 cannot lift Mario to the upper floor.
* **Squish and edge release.** In v3 squish, f3524 has floor 84. At f3525 Mario falls to lava y −3071 at z −349.48. At f3526 he is at z −356, consistent with the track wall at −306 and 50-unit clearance. The ceiling surface owner is **84**, with ceiling y −2984.3 and about 87 units of space. The track is not the ceiling. Neutral input clears the squish timer at f3527 with fv 0. The f3528 rise is ACT_LAVA_BOOST and health reaches 255 by f3535. In the oscillation reference, f3611 at z −472.765 is also ACT_LAVA_BOOST, fv 0, vy 80.8. Neither establishes an ARE or NUT launch.
* **Lava and rollout.** The lava action starts at vy 84 and clears forward speed for argument zero. At 3.2 gravity the unobstructed rise from −3071 is about 1145 units, short of −1663. A fresh boost requires another contact. The v3 prefix already demonstrates dive, dive slide and rollout at f3287, f3298 and f3299. JP `act_dive_slide` accepts a fresh B press off steep slides. Carrying speed into a higher contact is the open problem.
* **Bully and seesaws.** At f3526 slot 27 is at (2633, −2764, 517), over 4300 units from the pinch. A push there requires a different lure or contact location. Seesaws 73 and 72 pivot at (4454, −2226, 266) and (5786, −2380, 266). Their level top faces are 179 units above the pivots, near the pole base. Tip motion could change the approach. No Bully push-cancel, pendulum speed accumulation or 10k-speed state was demonstrated.
* **Pole and upper floor.** Pole 67 stands at (3890, −2043, 266). The opening in the y −1279 deck spans x 3738..4045 and z 154..461. The closest edge is 112 units away horizontally. JP `act_top_of_pole` permits rotation and descent without A. Z from holding gives a soft bonk at fv −2. B does not initiate a top-of-pole dive. The nearby slot 7 origin (4659, −1663, 307) alone proves no walkable surface. A useful next test is an external displacement across the opening while still above the deck.
* **Elevator.** Slot 75 starts at (2867, −1279, 307). Its collision top is y −1125, x 2663..3072 and z 103..512. The nearest x edge is 818 units from the pole. In `activated_bf_plat.inc.c` rider contact starts the countdown and the vertical offset limit is 50 × 31 − 12 = 1538. The reachable top would be y 413. No elevator contact occurred.

## Atlas evidence

The atlas now declares JP through the supported wrapper. The stage tracks health, vertical motion and facing. The former broad phase region uses a five-value live transfer lens. The exit box emits at most seven signed speed values. Extreme tilt starts at 0.30, separates 0.40, 0.48 and 0.52, and gates an eight-phase swing lens. Non-stage yaw sectors are zero. Previously ignored stage exclusions moved to the root.

All six full replays passed CLI `audit-atlas` with 0f root fallthrough. The raw auditor labels any repeated controllable bucket FAIL under its strict zero-loop diagnostic. The CLI gate allows up to 1%. The validator reported JP, zero errors and zero warnings. The new `atlas_audit tas --json` field `per_stage.Course_BitFS.lens_bucket_counts` counts each lens once per distinct replay bucket.

| Replay | Loops | BitFS buckets | Track share | Exit share |
|---|---:|---:|---:|---:|
| v1 pole | 0.51% | 361 | 0% | 0% |
| v3 squish | 0.63% | 269 | 4.8% | 6.3% |
| v3 track | 0.80% | 325 | 13.2% | 2.5% |
| v5 pole | 0.51% | 362 | 0% | 0% |
| v5 track | 0.74% | 224 | 15.6% | 2.2% |
| oscillation final | 0.95% | 317 | 0% | 18.0% |

No non-stage lens exceeded 40% of these BitFS replay buckets. The highest was tilt at 36.3%. Busy flickered in the full movies and unvisited interactions such as the pipe remained inactive. **Live archive occupancy is unmeasured** because no search was launched. Replay shares cannot establish a live zero-bloat verdict. Workspace tests passed with 922 passed and 13 ignored.
