# ABC Trials summit inverse checkpoints

The summit test covers 35 isolated maneuvers across Trials 41–64. From frame 54495 the generated pound reached Y28553 on 54511. Mario's action cleared at Grand Star contact on 54512. Neutral pads advanced the same game to its first L25A1 frame on 54534.

Each row starts from a separate reference prefix. Only the prefix game reads movie inputs. The test resolves an active atlas objective, generates policies with A forbidden (0x8000), checks every prefix and generated pad, and replays the selected policy in a copy. It checks completion, frame, rounded height and mechanical events. These are post-input WASM frames. The Mupen trace includes one extra boot poll. The continuous power-on regression ends at frame 201, Y980. The gaps between checkpoints and autonomous policy selection remain unverified.

## Live results

| Trial | Transition | Start → end | End Y |
|---|---|---|---|
| 41 | Dive to pole base | 13318 → 13320 | 15572 |
| 42 | Fast grab and climb, separate pole-top transition | 13320 → 13367, 13370 → 13379 | 15752, 15852 |
| 43 | Soft bonk to landing | 13410 → 13415 | 15836 |
| 44 | Ledge grab, slow climb and walk | 13539 → 13582 | 16113 |
| 45 | Butt slide into water and B stroke | 13945 → 13956 | 16020 |
| 45 | Surface punch onto shallow step | 14504 → 14509 | 16063 |
| 45 | Water punch, crouch slide, brake and punch uphill | 15130 → 15150 | 17705 |
| 46 | Bob-omb 80 pickup, walk and throw | 15984 → 16017 | 19045 |
| 47 | Dive regrab into held pound | 16840 → 16847 | 19303 |
| 48 | Held transfer from spinner 74 to 73 | 17796 → 17800 | 21235 |
| 49 | Rise on spinner 73 | 17932 → 17936 | 21785 |
| 50 | Held slide and fall to spinner 72 with WhitePuff2 | 19680 → 19692 | 21726 |
| 51 | Held fall over log 69 | 20240 → 20251 | 22113 |
| 52 | Air dive, fast pole grab and climb | 22694 → 22783 | 23445 |
| 53 | Fast grab and climb on next pole | 23416 → 23505 | 23845 |
| 54 | Upper pole ascent | 23490 → 23572 | 24349 |
| 55 | Walk into shell, separate SpeedBuild ramp climb | 23850 → 23871, 23857 → 23884 | 23853, 23926 |
| 55 | Reverse shell launch at −226 speed, separate shell-to-pole climb | 24628 → 24637, 24628 → 24771 | 24331, 24735 |
| 56 | Rollout to box shelf | 25121 → 25125 | 25187 |
| 57 | Ride rising Thwomp 61 holding box 203 | 30350 → 30420 | 25625 |
| 58 | Dive, fast pole grab and climb | 30993 → 31152 | 26533 |
| 59 | Box 203 pickup, carry and throw | 31141 → 31276 | 26541 |
| 60 | Seesaw 53 reaches pitch ≥4096, separate penguin 44 pickup and drop | 32745 → 32773, 33136 → 33165 | 26195, 27129 |
| 61 | Corkbox 40 pickup and drop within 2 units of target HOLP | 35834 → 35850 | 27613 |
| 61 | Punch pickup as box disappears, retain slot 40 | 36748 → 36772 | 27613 |
| 61 | Mist hold on 188, separate box respawn while holding Goomba on 188 | 42027 → 42029, 42591 → 42608 | 27609, 27613 |
| 62 | WhitePuff2 carry on 222 | 52332 → 52334 | 27814 |
| 62 | Rollout, burning jump and 100-coin star | 54170 → 54188 | 28345 |
| 63 | Walk onto donut 33 | 54289 → 54330 | 28345 |
| 64 | Rising freefall over donut 34 into pound, Grand Star, ending | 54495 → 54511 → 54512 → 54534 | 28553 |

## Mechanics and limits

The extracted water box spans X6165–7365 and Z6321–7521 at Y16108. The controller steers in body coordinates, levels off at water level minus 80 and uses B strokes. A shallow step permits Z and C-up followed by braking and a moving punch. The spinner tests use rotating support and held slides. The shell controller reverses ground steering for negative speed. The launch starts with speed already built. The Thwomp test starts aboard during dive pickup.

The box cases isolate parts of the duplication setup. They verify a retained slot after despawn and a fresh box while a reused slot is held. They do not prove a complete duplication cycle or extra coin yield. MIPS is in the earlier Trial 39 test. The flame approach uses the live flame position and exit direction. The trace shows the burning jump immediately precedes the 100-coin star. The final 208-unit rise comes from ground-pound startup over the central donut. The test checks the Grand Star at (1840, 28713, −6752) and the zone change directly.

## Verification

| Check | Result |
|---|---|
| Atlas validation | 0 errors, 0 warnings |
| Full TAS audit, 0–56607 inclusive | 1118 distinct buckets, 0 root frames |
| Controllable loops | 502 / 54172 (0.93%) |
| Non-stage telemetry | 102 lenses, 0 dead, 0 flicker |
| Locked objectives and engine tests | 661 passed, 14 ignored |
| Live ABC WASM suite | 8 passed, 0 ignored |

The configured 1% audit gate exited 0. Its printed zero-loop check says FAIL for any nonzero count. The shell runway uses 16 phase bins across the circuit. Other new lenses each use a single height threshold. Reproduce with the [mid-climb fixture and command sequence](ASTRA_ABC_TRIALS_MID_INVERSE.md#verification), building the audit binary from this checkout with `cargo build --locked -p venturi --bin atlas_audit`.
