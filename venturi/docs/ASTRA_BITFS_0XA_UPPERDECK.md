# BitFS JP upper deck study

**The deck, elevator and L33A1 remain open.** The best new grounded height on seesaw 73 is −1887, still 608 units below the deck. The supplied handstand reaches −1149 over the shaft with no deck support. A height-only goal would incorrectly accept it.

## Three power-on recordings

All files are in `/workspaces/sm64-combined/sm64-AI-binds/venturi/runs/bitfs_0xa/` outside Git. Each passed `python3 tools/venturi_cli.py verify FILE --rom jp --expect-stars 0` with zero RAM edits. The sample count matched the body length and every byte at `1024 + 4*i` for i ≥ 2960 had bit 7 clear. All end in L19A1 with health 0x880, two coins and camera selection 0. These are input-frame tests. No VI or speed result is claimed.

| Recording | Samples checked | Endpoint and support |
|---|---:|---|
| `v7_positive_tilt_f3434_jp.m64` | 474 | Walking on 84 at (−1682.580, −3066.315, −479.769), fv 21.873, raw nx +0.46234 |
| `v7_seesaw_crest_f3751_jp.m64` | 791 | Walking on 73 at (4006.958, −1887, 159.882), fv 2.321, pitch 7692 |
| `v7_seesaw_rollout_f3656_jp.m64` | 696 | Landed back on 72 at (6023.114, −2200.368, 347.008), fv 30.942 |

Frame F means the state after F inputs. To reproduce, keep the specified prefix and append raw stick (X,Y) holds. All buttons are clear unless marked B.

* **Positive tilt.** Keep 3363 of `seeds/bitfs-osc-final-jp.m64`. Append 11 × (0,80), 48 neutral, 8 × (80,0), 2 × (10,−80), 2 × (70,−45). The final two holds came from the GPU shortlist. Neutral continuation boosts at f3443.
* **Crest.** Keep 3695 of the v6 seesaw walk. Append 10 neutral, then 46 × (−80,0). The ten extra loading frames bring pitch to 6354 at f3705. The crest is five units above v6. A B tap with the uphill stick on the next frame gives moving punch, then stomach slide at f3754.
* **Transfer and rollout.** Keep 3590 of the same v6 walk. Hold (0,80) for 51 frames with B only on frames ending at f3625 and f3641, then 15 neutral. Mario dives from 73, touches 72 in dive slide at f3640, rolls to −2073 at f3648 and lands at f3656.

## What causes a release on Pyramid 2

Source paths below are relative to the JP port's `sm64-port/src/game`. In `behaviors/tilting_inverted_pyramid.inc.c` each raw normal component approaches the corresponding component of normalized (dx,500,dz) by at most 0.01 per tick. Off platform the target is (0,1,0). Consecutive rider ticks apply the difference between rotated positions. The object normal and the normal of an individual underside triangle are different quantities.

1. In `mario.c`, at least one dynamic surface and a ceiling gap in [0,150] set INPUT_SQUISHED. The current action must handle it. Neither nx nor z is an engine trigger.
2. In `mario_actions_cutscene.c::act_squished`, state 0 releases to idle above 160. At 10.1 through 160 the model scales to the gap. Below 10.1 it enters the damage branch, waits for at least 30 clearance and then at least 15 recovery ticks with the hurt counter cleared for normal survival.
3. The separate forced exit needs floor normal Y below 0.5 or ceiling normal Y above −0.5. The ceiling direction wins if both qualify. The action sets horizontal velocity along the projected normal at magnitude 10 and vertical velocity to zero. This does not grant upward launch speed.
4. For instant ground-step release, `mario_step.c` tries four steps of horizontal velocity times floor normal Y divided by four, resolving walls first. A valid next floor must be **more than 100 below** Mario with ceiling **more than 160 above** him for LEFT_GROUND. A missing floor blocks movement. LEFT_GROUND clears the timer and sets idle. A useful outcome still needs to avoid burning contact. On the flat lava at −3071 the same floor cannot supply that drop.

The screener now records the first signed crossing (|nx| > 0.4, |z + 473| ≤ 12), squish gap and ceiling owner, floor types at squish and timer-zero release, and subsequent boosts. It detects the action transition across two observed ticks because multiple action changes within one JP tick can overwrite prevAction.

### RTX 4080 and JP WASM measurements

Each row ranks 262,144 raw two-hold pairs, replays 1,024 in JP and observes up to 60 more neutral ticks. Deadzone and saturation allow duplicate physical inputs. The GPU ranks approximate motion. Only JP determines contact.

| Prefix | Start | Steps | Ranking | Crossings | Squishes | Boosts |
|---|---:|---:|---|---:|---:|---:|
| v7 positive | 3422 | 15 | pinch | 0 | 0 | 31 |
| oscillation final | 3598 | 12 | pinch | 0 | 0 | 0 |
| v7 positive | 3430 | 4 | pinch | 1024 positive | 0 | 1024 |
| oscillation final | 3609 | 2 | pinch | 1024 negative | 0 | 1024 |
| v3 squish | 3520 | 5 | track | 0 | 294 | 1024 |

The short windows isolate the signed strip missed by the longer predictions. In both tilt tests the neutral track prediction is parked at (−5744,−3072,0). In the track batch all 294 squishes have Pyramid 2 overhead, gap 86.659, nx 0, burning floor type 1 on entry and release, fv 0 on release and a boost one tick later. **No non-lava cancel was observed.** The next discriminating test is simultaneous high tilt and a moving track lip over a support discontinuity. These batches tested those conditions separately.

From `venturi/`, substitute the table's start and step count. Omit `--pinch` for the moving track case.

```bash
V=/workspaces/sm64-combined/sm64-AI-binds
R=$V/venturi/runs/bitfs_0xa
"$V/backbone/.venv/bin/python" tools/gpu_matrix/bitfs_pyramid_gpu_screen.py \
  --transfer "$R/v7_positive_tilt_f3434_jp.m64" --start 3430 --steps 4 --pinch --top 1024
```

## Remaining height barriers

* **Track and lava.** From v5 track f3682, 185 × (0,80) reaches lava at f3710, peaks at −1926.2 at f3737, recovers on 81 and boosts again at f3820. JP sets vy 84, clears fv for argument zero and applies 3.2 gravity. The 27 positive increments sum to 1144.8. A burning landing resets vy to 84 and adds 12 hurt ticks with cap. Two such charges take 0x880 to 0x280 without healing. Non-burning landings can rebound twice at 40% of incoming vertical speed with half forward speed. Repeated equal-height contacts do not accumulate altitude. The next static burning sheet around the elevator is near +205.
* **Bully 27.** In v6 f3812→3813 Mario moves from (2058,−2764,169.7) to (2008.4,−2764,142.5), backward air knockback at fv −10.2 and vy 0. In `interaction.c` the collision transfer operates on XZ. The two speed conversion factors multiply to three, but amplification would require repeated controlled contacts and bonk cancellation. This hit loses support and gives no lift.
* **Seesaws, slopes and rollout.** In `behaviors/seesaw_platform.inc.c` pitch advances by truncated angular velocity. The rider adds projected load times 0.02, doubled when opposing motion, clamped to ±50. Unloaded motion returns toward zero. No TTC pendulum is placed here. With yaw zero, local Y 179 and |Z| ≤ 307, the ideal top corner rises at most hypot(179,307) ≈ 355.4 above its pivot, before collision rounding. This gives about −1871 on 73 and −2025 on 72. Ground B requires fv ≥ 29 and stick magnitude > 48 to dive. Fresh B in dive slide requires INPUT_ABOVE_SLIDE clear. The measured 30 vy rollout gains 128, insufficient even from the ideal tip. Slot 7 at −1663 is `special_level_geo_08` mapped to `bhvStaticObject` in `include/special_presets.h`. It loads graphics without a collision model.
* **Pole 67.** `mario_actions_automatic.c` resets XZ to the pole each tick before wall correction. B and Z alone at the top leave Mario on the pole. From v5 f3703, 15 × (−80,0), 19 × (0,−80), then Z with centered stick aims the soft bonk toward the closest edge. Release at f3738 starts at −1324 with fv −2. By f3743 z is 203.3 and y is −1384, already 105 below deck and still 49.3 short of z 154. The deck spans x 3379..4403, z −204..819 with the shaft x 3738..4045, z 154..461. Success needs support outside the opening.
* **Elevator and warp.** The west deck edge is 307 horizontally from the elevator top and 154 lower. A level rollout alone falls 26 short vertically. Confirm slot 75 support at y −1125, x 2663..3072, z 103..512. Rider contact starts a 20-count wait with motion after 22 ticks, speed 10 and maximum offset 1538, giving y 413. The remaining ascent is unverified. The script places bhvWarp at (6735,3681,99), parameter 0x140B0000, radius 200 and height 50. Node 0x0B leads to Bowser 2. Require actual L33A1.

## Venturi checks

`BitFS::SeesawCrest` requires explicit atlas weight and current grounded support on the same seesaw. It uses pitch to time the uphill stick and targets 339 above the pivot. The 12-value lens splits three loaded pitch bands by sign and raised half, with no spatial grid. The seesaw behavior loads collision while action is zero, so floor owner, live object, distance and contact gate it. The atlas now aims at solid west deck and the actual elevator top. These boxes guide motion and cannot certify support.

Validation returned JP, zero errors, zero warnings. All nine full CLI audits had 0f root fallthrough. Controllable loops were 0.60% positive, 0.55% crest, 0.58% rollout, 0.56% v6 seesaw, 0.47% v6 Bully, 0.51% v5 pole, 0.74% v5 track, 0.63% v3 squish and 0.95% oscillation. The raw zero-loop diagnostic flags repeats. All passed the CLI ≤1% gate. SeesawLoad occupied 16/354 BitFS buckets on the crest and 15/353 on v6 seesaw. Busy flickered and unreached lenses remained inactive. Live archive occupancy and search efficacy are unmeasured. No search or sidecar call was made.

Default Cargo tests passed. The final core, objectives, scattershot and engine library suites with the local binds patch passed 853 tests with 12 ignored, including steering, contact, cardinality and opt-in eligibility.
