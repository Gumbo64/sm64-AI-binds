# BitFS JP 0xA inverse contact study

**The requested strip is disjoint from the Track. A clean squish cancel exists at its actual lip in synthetic JP states. The deck connects to the elevator by a walkable ramp.** Neither the cancel nor the deck has been reached from power-on in this study. A complete 0xA route to L33A1 remains open.

Frame F means after F inputs. All C paths below are relative to the JP bind's `sm64-port`. The two tools evaluate local transition constraints on an RTX 4080 with PyTorch and check fixed cases in JP WASM. They do not optimize controller sequences. Exact statements below specify the state domain. Arbitrary action chains and the continuous set of reachable platform histories are unsolved.

## Power-on result

The only new movie is `/workspaces/sm64-combined/sm64-AI-binds/venturi/runs/bitfs_0xa/v8_track_aligned_f3544_jp.m64`, outside Git. SHA-256 is `7995ef5ee47c927425b2af58a013aac5f3b5bca49ec6c2cc807c5df9fbc52918`. The canonical JP header and body agree at 3544 inputs. All 584 samples starting at input index 2960 have A clear. Frame-0 CLI verification passed with zero RAM edits, L19A1, 0 stars and 2 coins. There is no speed or VI claim.

Keep 3314 inputs of v5 Track, wait 80 neutral, append inputs [3285,3434) of v7 positive tilt, then one neutral. At f3544, Mario is braking at (−1697.682, −3056.739, −471.810), velocity (−8.821, 0, 14.464), fv 16.9414, yaw −5708, HP 0x880. Pyramid 2 raw normal is (0.446180, 0.823974, 0.180655). Track center is (−1725.058, −3120.772, 0). The loaded top spans x −2031..−1418, z −306..307 at y −2915. Input is 0x20, with the squish bit clear. Another neutral tick leaves nx 0.43618 and z −461.495.

### Wait experiments

The v5 rider starts Track action 2 at f3116. The oscillation prefix leaves too early and the Track remains parked. `src/game/behaviors/platform_on_track.inc.c` requires a rider with timer >20 to start, then moves at speed 10. The grate's 0x0733 flags suppress disappearing and yaw turning, enable return and leave roll turning disabled. Waiting can change relative timing only after activation, and the wait can change Mario's trajectory.

| Prefix and continuation | Neutral waits k | JP outcome |
|---|---|---|
| v5 to 3250, resume to 3286, v7 from 3257 | 0 | nx +0.4632, z −481, Track x −2423 |
| Same pre-boarding wait | 60, 80, 100, 120 | Lava boost at endpoint, nx 0 |
| Oscillation to 3221, v7 from 3221 | 0 | High tilt with Track x −5744 |
| Same pre-boarding wait | 60, 80, 100, 120 | Outside L19A1 at endpoint |
| v5 to 3314 on Pyramid 2, v7 from 3285, one neutral | 0 | nx +0.4634, z −511 |
| Same post-boarding wait | 60, 80, 100, 120 | nx +0.4462, z −472, Track x −1896, −1725, −1534, −1334 respectively |

## Why the strip is empty

All 40 waypoints in `levels/bitfs/areas/1/trajectory.inc.c` have z zero. The grate has two upward faces, eight vertical walls and **no ceiling**. The x-facing walls also require z inside their projected triangles. For z ∈ [−485,−461], the nearest face is at least 155 away. The largest wall radius in `update_mario_geometry_inputs` and `perform_ground_quarter_step` is 50. That leaves at least 105 clearance. Truncation to s16 cannot bridge it. This excludes simultaneous Track contact at the stated collision query for every phase, raw normal, fv and yaw. It permits contact later at another z. In particular, the v3 squish at f3526 is at **z −356**, exactly one wall radius from the lip, with burning support and gap 86.6591796875.

The GPU uses `mtxf_align_terrain_normal`, unit scale, yaw zero, pivot (−1945,−3225,−715), and signed truncation after transforming each vertex. All six x-aligned high-tilt samples matched the six loaded Pyramid triangles exactly. The captured cell probe uses JP list order, integer XZ edge tests, the 78 buffer and ceiling query at floor+80. Static wins equal heights. It evaluates a supplied post-wall position. The stored Mario ceiling can precede the final step. At f3544 the endpoint probe gives 0.130981 versus stored 0.132376, with identical floor. At the v3 control the probe reproduces both heights.

## A different, locally feasible cancel

**Diagnostic RAM edits only.** At v5 f3517 set Mario idle, zero action state, timer, argument, velocity and fv, pos (−1838,−3052,−306), Pyramid raw normal (−0.50,0.70,0.42). Keep the recorded world and face yaw. Apply neutral twice.

| JP tick | Track center X,Y | Mario X,Y,Z | Contact |
|---|---|---|---|
| 3518 | −1943.6484, −3257.7363 | −1838, −3052, −306 | Track 85 under Pyramid 84, nx −0.49, gap 77.339111328125, input 0x60, ACT_SQUISHED, timer 255 |
| 3519 | −1935.6484, −3251.7363 | −1830, −3046, −306 | Track 85, nx −0.48, gap 3046.10447, idle, timer 0 |

Health stays 0x880 and fv stays zero through four additional neutral ticks. The world-space tilt relaxes, the Track moves Mario 8 in x, and the ceiling disappears. This uses the state-0 gap >160 exit in `src/game/mario_actions_cutscene.c::act_squished`. The separate steep-normal branch overwrites horizontal velocity with magnitude 10 and sets vy zero. LEFT_GROUND there requires a valid floor strictly below y−100 and ceiling strictly above y+160 after wall corrections. A flat lava landing cannot supply a safe exit. Neither branch by itself explains a launch to deck height.

### Inverse domain and parity

For each v5 phase f3518..3534 take the intersection of Track support, non-damaging gap [10.1,150] under a gentle Pyramid ceiling, and the next Track-supported gap >160 after displacement and two off-Pyramid normal updates. The GPU excludes Pyramid walls, steep exits and ambiguous higher Pyramid floors. Missing Pyramid ceiling is represented by a large sentinel. The actual static ceiling is checked by replay. This subset uses idle, fv zero, neutral input, inherited yaw, initial y equal to the current Track top. X is measured after initial displacement. The JP harness compensates for prior Track riding when necessary.

* Pre-update nx ∈ ±{0.42,0.45,0.50}, ny ∈ {0.70,0.75,0.80,0.85}, nz ∈ {0.38,0.40,…,0.50}.
* Integer x within ±250 of truncated Track x, z −306..−280. Total 38,633,112 tuples, 31,182 entry candidates.
* The 13,858 release candidates split by phase f3518..3525 as 5200, 3727, 2440, 1461, 686, 259, 75, 10. Later tested phases gave zero. **Every candidate passed the two-tick JP diagnostic**, including exact entry gap, action, timer, owners, squish bit, health and next idle support. This validates positives only.
* The passing projections cover x −2164..−1724 and z −306..−294 with pre-update nz ≥0.40. These extrema are correlated. Use the JSON rows for valid combinations. The v8 crossing has nz only 0.181. The missing step is a legal rider history that produces the simultaneous tilt and reaches the raised underside without burning. A freely assigned normal is insufficient evidence.

## Deck and elevator

The integer triangle union gives 955,964 deck points and 168,100 elevator points. All match the masks in `target_mask`. The shaft **interior** is excluded, with its boundary included. Actual floor selection, wall resolution and support still matter.

For a post-wall air quarter on a selected horizontal target H, require trunc(y) ≥ H−78, y ≤ H and ceiling > H+160. For a normal ground quarter require trunc(y) ≥ H−78, y ≤ H+100 and ceiling > H+160. Use the actual intended position after adding floor-normal-Y times velocity/4 on ground, velocity/4 in air. These follow `src/engine/surface_collision.c` and `src/game/mario_step.c`. They exclude missing-floor fallbacks and cancelled low-clearance landings. At negative H the lower real endpoint H−79 is open.

| Target H | Minimum rollout launch y | Minimum lava launch y |
|---|---:|---:|
| Deck −1279 | −1485.996094 | −2502.796875 |
| Elevator −1125 | −1331.996094 | −2348.796875 |

These are necessary vertical windows on a 1/256 launch grid from −3300 through H. Four binary32 adds per frame use (vy, gravity, terminal magnitude) of (30,4,75) for 20 frames and (84,3.2,65) for 56. Intermediate surfaces, XZ control and additional impulses are excluded. First and last qualifying quarters can enclose an invalid interval above the floor. Lava from −3071 peaks at −1926.200684, and rollout from −1871 peaks at −1743. Both direct transfers are closed. A deck rollout has elevator-height queries from quarter 12 through 52. The earlier 26-unit apex deficit alone cannot exclude landing.

**The simpler transfer is walking.** Two SURFACE_NOT_SLIPPERY triangles join (3379,−1279,−204..819) to (3072,−1125,102..512). At z 307 their plane is y = −1279 + (3379−x)·154/307 before float rounding. The elevator starts beside the ramp. In a synthetic JP diagnostic based on v5 pole f3703, set idle at (3500,−1279,307), yaw −16384, zero velocity, fv and action state. Apply 25 × (0,−80) then neutral with camera yaw −16384. Tick 26 reaches (3068.691,−1125,307), braking fv 19.477, floor owner 75. Tick 48 reaches −1115 and tick 201 reaches (3022,413,307) idle on 75. No jump or gap crossing is required. The initial deck state was edited.

## Speed and other mechanisms

* **Pole.** From centered release (3890,−1324,266), vy 0, ACT_SOFT_BONK fv −2, the pole push adds (1−r/70) times the radial vector inside radius 70. All 4096 JP table directions give radius ≤44.607 through tick five with no other interactions. Even the nearest shaft wall is 112 away. At tick five y = −1364, past the landing buffer. Direct release is closed for this state. At the same position a hypothetical flat single ground quarter needs at least 445 integer speed to enter the deck mask before wall tests. At 444, z reaches 155, still inside. Handstand height alone leaves XZ in the shaft.
* **Bully.** In `interaction.c` and `mario_step.c`, tangential velocities survive and radial components exchange with factors 219/53 into Mario and 53/73 into the small Bully. Their product three applies over a round trip. The inverse inverts that linear exchange before yaw rounding. A direct move between different s16 copies needs horizontal displacement greater than 65536−2·8192 = 49152 in at least one component, hence >196608 speed for a flat quarter. Pure radial transfer at that bound needs Bully speed about 47580.93. Ordinary soft ground KB clamps to ±32 before landing acceleration, air KB sets ±16, and attacking sets Mario fv −16 before bounce handling. No unbounded multiplication follows through ordinary knockback. Bonk cancellation and repeated corner transfers remain open.
* **Pins.** All 1215 static triangles produced 248,850 floor/wall pairs. For both (radius,offset) = (50,60),(24,30), intersect the floor plane with the offset wall plane and clip the line against all six projected triangle edges. This continuous calculation produced 1011 intervals including point contacts and seam duplicates. Of 240 midpoints below deck, 228 passed the static height test 51 units behind the wall. This probe omits additional wall resolution and action changes. It cannot certify a clip. JSON interval columns are floor index, wall index, radius, XYZ endpoints. Breakout rows give destination XZ, speed for this exit distance, floor, ceiling, clearance, walking and braking acceleration flags.
* **Walking, crawling, braking, dive slide.** Only five lower midpoints permit slope acceleration >1.1 opposing walking's negative-speed recovery. All are default faces 564 and 572 near x −7015 or −7041, z 307..322. Both are below the default slippery normal threshold 0.7880108. At fv ≤−1, `should_begin_sliding` exits walking or crawling. The crawling class override needs normal Y >0.5, absent on both. Positive walking caps at 48 before slope acceleration. No lower midpoint has braking slope acceleration exceeding deceleration. Dive sliding caps stored slide velocity at 100 **after** copying this tick's motion, so a large incoming transient is still possible. These checks leave multi-action speed storage open.
* **Moving geometry.** All ten object meshes were also checked in local coordinates. Eight JP world snapshots added 18, 0, 0, 21, 20, 13, 24, 0 intervals involving dynamic faces at v5 Track f3100/3250/3518/3544/3682, v6 Bully f3812, v7 crest f3751 and v5 pole f3703 respectively. These sample loaded objects only. In two consecutive 256-tick periods the lower sinking platform at x 1126 repeated y and timer exactly, with y −3112.261..−3065. The cage at 6605 repeated −3315.452..−3071. Their top offsets are at most 56 and 154. The JP cycles provide no accumulated lift in this test. Seesaw 73's ideal top reaches at most −2226 + hypot(179,307) before integer rounding for the top edge, far below rollout range.
* **Other routes.** The script and macro list contain flamethrowers and a fire spitter, no rotating firebar or TTC pendulum. The six hangable triangles are near y 732 and −665. Only jump and double jump request AIR_STEP_CHECK_HANG in the airborne dispatcher. Rollout and lava boost cannot directly use that stale-ceiling grab. No usable lower-floor held-object transfer was demonstrated. HOLP, other ceiling or wall warps, mixed slope and boost chains, and unobserved dynamic configurations remain unresolved. No global impossibility follows from the midpoint scan or the finite tilt grid.

## Reproduction

Run from `venturi/`. The two diagnostic commands edit only private WASM instances and never export movies. Capture replays fixed input sequences from power-on. Its optional `--export` refuses to overwrite the existing movie.

```bash
W=/workspaces/sm64-combined
P=$W/sm64-binds/python/.venv/bin/python
G=$W/sm64-AI-binds/backbone/.venv/bin/python
R=$W/sm64-AI-binds/venturi/runs/bitfs_0xa
S=tools/gpu_matrix/bitfs_inverse_squish.py
U=tools/gpu_matrix/bitfs_inverse_upperdeck.py
D=$(mktemp -d)
"$P" "$S" capture "$D/cells.json"
"$G" "$S" solve "$D/cells.json" --batch "$D/release.json"
"$P" "$S" diagnostic --batch "$D/release.json"
"$P" "$S" diagnostic
"$P" "$U" --capture "$D/dynamic.json"
"$G" "$U" --live "$D/dynamic.json" --out "$D/pins.json"
"$P" "$U" --diagnostic
"$G" -m unittest tools.gpu_matrix.test_bitfs_inverse
python3 tools/venturi_cli.py verify "$R/v8_track_aligned_f3544_jp.m64" --rom jp --expect-stars 0
```

Release JSON maps the entry frame to rows [pre-update nx, ny, nz, query x, query z, entry gap]. Live interval indices append the corresponding dynamic JSON triangles after static index 1214. Eleven tests passed. Repeated capture and release JSON were byte-identical. No search engine or GPU sidecar was invoked.
