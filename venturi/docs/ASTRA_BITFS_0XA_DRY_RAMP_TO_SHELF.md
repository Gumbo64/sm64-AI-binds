# BitFS JP 0xA — both dry ramps, west rim reached

**Bully 27 reached the first deck at f3977, the upper rim at f4399 and X = 768.9475 at f4457.** It recovered alive on that rim at f4475. The recording never reaches the track, the X ≤ 0 shelf or L33A1. This is a different route from the v13 sinking platform crossing. Its minimum X is farther east.

## Power-on result

`/workspaces/sm64-combined/sm64-AI-binds/venturi/runs/bitfs_0xa/v14_bully_dry_ramp_jp.m64`

SHA-256 `0e2f04d8f65014fc83dd88d1abad7821399071f0755f5e3715a1ac360164f09d`

Canonical JP, 4,475 inputs. Zero RAM edits, zero A holds at indices 2960–4474. Mario ended in L19A1 at (896.9541, −2149, −1408.0762), HP 0x780, 4 coins, 0 stars. Frame F follows F inputs.

| F | Bully 27 (X, Y, Z) | Event |
|---:|---|---|
| 3815 | (2376.8384, −2764, 243.713) | Branch from v13 |
| 3835 | (2329.776, −2764, 354.31616) | Moving punch northeast |
| 3875 | (2628.8386, −2764, 182.94826) | Second punch toward bridge |
| 3920 | (2926.3716, −2764, 67.455124) | Fast crouch slide north |
| 3930 | (2956.4504, −2592.5151, −138.34987) | Slide kick rehit, knockback timer 10 |
| 3938 | (2972.6482, −2462.019, −297.45856) | Two hits fell short |
| 3955 | (2969.7375, −2503.0083, −249.56885) | Recovery on incline |
| 3975 | (2993.9502, −2489.624, −261.65387) | Moving punch during backup |
| 3977 | (2993.9502, −2457, −328.13226) | First deck |
| 4008 | (2993.9678, −2457, −538.08215) | Chase resumes, handoff |
| 4078 | (2435.9478, −2457, −820.11993) | Westward slide kick after f4062 slide |
| 4241 | (1595.764, −2457, −466.65924) | West through the south strip |
| 4286 | (1318.692, −2457, −582.83124) | Slide toward second ramp |
| 4329 | (1273.0535, −2457, −904.1696) | First uphill punch |
| 4362 | (1268.5356, −2323.0872, −1075.2435) | Second punch |
| 4397 | (1236.2068, −2195.0327, −1229.0253) | Third punch, angled west |
| 4399 | (1206.0563, −2149, −1289.0333) | Upper rim |
| 4430 | (1112.8389, −2149, −1480.0629) | Recovery |
| 4441 | (1101.4036, −2149, −1451.7023) | Westward crouch slide |
| 4457 | (768.9475, −2149, −1470.5918) | Minimum X, 0.9475 inside edge |
| 4475 | (783.5089, −2149, −1463.2991) | Chase action 1, timer 0 |

The two uphill Throw objectives use live relative distance, action, speed, object timer and camera-relative steering. Their turns and strike distances are tuned to this approach. Other starts remain unverified. The test checks identity, life, loaded JP floors, both recovery goals and A exclusion.

## Collision and flight

In `levels/bitfs/areas/1/collision.inc.c`, the first ramp rises 307 over 367 at X 2662–3072. The second rises 308 over 368 at X 1024–1434. Both have normal Y ≈ 0.767. The ten intervening deck floor triangles (vertices 806–810 and 817–823) force two bends. Cross X 2662–2253 at Z ≤ −613, then X 1843–1434 at Z ≥ −613. The eight upper ring triangles (812–815 and 825–828) end at X = 768 and Z = −1289 on the southwest corner. No continuous dry floor connects them to the shelf. Its nearest flat corner is (0, −2866, −306). West of X = −306 the extension slopes down toward X = −921 and only exists at Z ≥ 307.

* The closest horizontal separation is √(768² + 983²) = **1247.44**. Even a perfectly westward hit that clears X = 0 misses the shelf along Z.
* `interaction.c::interact_bully` sets speed to 3392/73 ≈ 46.46575. In `obj_behaviors.c::object_step`, the projected XZ selects the floor before final movement. `calc_new_obj_vel_and_pos_y` subtracts gravity 4, clamps to ±75 and updates Y. It applies slope acceleration and 0.91 friction only when integer Y is in [integer floor, integer floor + 37). Clear air retains speed. With zero starting vertical velocity, fall is 2n(n+1) through tick 18, then 75 per tick.
* After 18 ticks the fall is 684, after 19 it is 759 and after 20 it is 834. For a 717 drop, even allowing the floor query 78 units overhead at the **start** of a tick, the last possible sample is tick 20. Its horizontal reach is at most **929.32**. From the lower deck the 409 drop allows 16 samples or **743.45**, short of the 1024 X gap. These bounds cover a single unobstructed hit from rest vertically. They leave open a second impulse or intermediate support.
* The track reverses at waypoint 20, X = −608, Z = 0. Its local positive X limit is 307, so its east edge is at most −301, **506** from the sinking edge at 205. Live f3657 on the v5 diagnostic had center X = −611.76733. The sinking mesh has a 56-unit crest at X = 513. Near its high phase Y ≈ −3009 still leaves a 143-unit rise to the shelf.

**Isolated JP placements, excluded from the movie.** From (768.9, −2149, −1289), yaw −16384 crossed X = 0 on tick 17 at (−21.018, −2761, −1289). Yaw −6916 aimed toward the shelf. Both retained full speed through 20 ticks, then hit lava on tick 22 at (−241.177, −3071, −1289) and (146.150, −3071, −493.740) respectively. A westward hit from (513, −3009, 287) at v13 f4280 reached action 100 at (178.459, −3071, 287) on f4293. No track-assisted landing was demonstrated.

## Verification

* `python3 tools/venturi_cli.py verify FILE --rom jp --expect-stars 0` passed from Frame 0. A separate `trace_dump` replay of the exported inputs reproduced the deck contacts, minimum and recovery.
* `cargo test --locked -p obrrt-objectives -p venturi` passed 748, ignored 27. `cargo test --locked -p venturi --test bitfs_0xa_upper` passed 9, ignored 2. Filter to `live_dry_ramp` with `BITFS_0XA_TRACE=1` and `-- --nocapture` for the trace. Set `BITFS_0XA_EXPORT` to the destination directory for export.
* `atlas_audit validate` returned 0 errors and 0 warnings. Changing only the bully lens speed step from 25 to 8 separated approaches from punch recoil and reduced controllable loops from 31 to 23 of 2,538 (0.91%). TAS passed with zero root fallthrough and exit 0 under `--max-root-frames 0 --max-loop-pct 1.0`. The strict zero-loop display still prints FAIL. Eight lenses were inactive on this partial movie. Busy and BitFSMovingPlats flickered. No search ran.
