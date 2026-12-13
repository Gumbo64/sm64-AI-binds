# ABC Trials inverse movement and atlas audit

## Opening bottleneck

At 491 seconds, the read-only v1 log showed 168 cells, no Ascent03 activation and no zone goal. Both first lenses activated at frame 21, so Ascent02 activation alone cannot establish a climb. Of 62,816 GA attempts, 56,772 went to `Rng::Toggle` for five cells. `Inverse::GoTo` had 135 attempts and one cell.

The Trials stage now defaults unlisted kinds to zero and uses eight altitude rules. The opening prioritizes Arc, GoTo, SpeedBuild and DiveRollout. The spawn lip and 126-unit landing give intermediate targets. Ascent02 covers the run-up through the dive point around Z = 6199. The stage uses 1024-unit vertical cells with local height tiers. Each ascent adds at most two tiers times eight phases, or three tiers without timing. No local spatial or yaw grid is enabled. Compression tracks eight time bins near the Thwomp and binds its live platform. The original squish-only condition never fired.

## Inverse directives under forbidden A

| Directive | Behavior |
|---|---|
| GoTo and Arc | The feedback policy aims at the volume center, updates stick direction with camera yaw and delays a rising ground dive until within an estimated 19 updates of travel. It checks the 29 speed threshold and B release, reacts to dive or stomach slide with B, climbs ledges facing the wall and pulses pole ascent. |
| Shared movement seeds | Add B rollout after a held-B release, crouch slide to B kick at speed 10 or higher, short punch or grab, and Z on a close descending approach. Preserve the downhill slide redirect. Shell and burning states avoid dive and crouch seeds. Wallkick and cannon requests return no A-free seeds. |
| EnemyLure and carry | EnemyLure uses the shared constrained approach and masked hold. While holding, preserve the object or align the horizontal held-object last position (HOLP) with the target and try a B throw. Reject distant offsets over 200 units. Release timing assumes constant speed and offset. |
| SpeedBuild | A shell rider can steer to a ramp even with no pin site at sufficient speed. Feedback updates heading without dismounting. Existing braking release uses B under forbidden A. |
| Wallclip and PusherClip | Existing neutral and directional preimages use the objective mask. Completion still requires the predicted crossing or push. |
| DynGeo | Seesaw pitch requires live contact. The jump-dependent launch returns no seed. Platform bindings also resolve moving floor geometry through GoTo. |
| RngSteer | Runtime targets remain optional. Without supplied targets these bindings are inactive. No reference seeds are embedded. Existing policies apply the controller mask. |

These are proposals. The emulator resolves contact, object identity, throws and action changes. No separate punch-cancel or ground-pound-cancel solver was added.

## Verification

The [port procedure](ASTRA_ABC_TRIALS_PORT.md) provides paths and fixture commands. Using the ABC WASM override and hack ROM, `atlas_audit validate` reported zero errors and warnings. The TAS audit over 0–56607 with `--max-root-frames 0 --max-loop-pct 1` exited 0.

| Measure | Result |
|---|---:|
| Root fallthrough | 0 frames |
| Controllable loops | 539 / 54,172 (0.99% displayed) |
| Distinct buckets | 570 |
| Non-stage lenses | 78 |
| Dead / flickering | 0 / 0 |

The printed `FAIL` on the loop line refers to the stricter zero-loop check. The configured gate passed. The previous atlas had 485 loops. The broader coverage adds 54 and leaves little margin.

`cargo test --locked -p obrrt-objectives -p venturi` ran 646 tests successfully with 14 ignored. Five ABC Python tests passed with the local assets, including exact position and action agreement for 56,607 samples. Synthetic tests cover controller edges, raised geometry, shell travel, HOLP alignment, contact, masks and atlas activation. No search was launched. Independent completion and live cell shares under `--forbid-buttons A --no-auto-speed` remain unverified.

## Reference mechanics

The ROM extraction yielded 184 objects, 1,323 triangles and one water box at Y = 16108. These rows follow the [port milestones](ASTRA_ABC_TRIALS_PORT.md) from the first matching trace poll through the poll before the next milestone. The trace provides no official trial IDs. Action changes and held behavior pointers identify movement and carries. Nearby object names provide context and cannot by themselves prove contact or a successful duplication. Slope checks sampled static triangle heights every third poll within two units of Mario.

| Trial | Start poll | Mechanic or local setup |
|---:|---:|---|
| 1 | 22 | Punch and walk back off spawn, repeated air dives into short slides, two B rollouts |
| 2 | 143 | Run across the 225 shelf, dive, roll up the 381 lip |
| 3 | 188 | Dive and chained rollouts to high landing |
| 4 | 267 | Brake and redirect between dive slides |
| 5 | 464 | Rollout chain into crouch slide and slide kick |
| 6 | 788 | Slide-kick recovery and punch at Skeeter, dive and roll |
| 7 | 893 | Goomba contact, soft knockbacks, punch and rollout |
| 8 | 2617 | Dive and rollout into Spindrift twirl |
| 9 | 2665 | Twirl landing, punch and turn at Boo, dive and roll |
| 10 | 2879 | Goomba traverse ending in backward air knockback |
| 11 | 3200 | Recover knockback and roll past small Whomp |
| 12 | 3449 | Moving punch into dive slide and rollout by Whomp |
| 13 | 3498 | Soft knockback near Goomba, dive and roll |
| 14 | 3895 | Turn at Scuttlebug, absorb knockback and roll |
| 15 | 4483 | Moving punch and dive chain across Snufit and Goomba spawner |
| 16 | 5366 | Reverse direction and roll away from Snufit |
| 17 | 5768 | Bob-omb pickup, hold walk, dive pickup and ground pound |
| 18 | 6588 | Dive to ledge, slow climb, then grabbed |
| 19 | 6786 | Chuckya throw, heavy pickup, regrab and airborne throw |
| 20 | 7608 | Carry Chuckya through a fall, air throw, Heave-Ho knockback |
| 21 | 8450 | Hard knockback recovery into Bookend dive chain |
| 22 | 8675 | Rollout and dive slide past Bookend and Monty Mole |
| 23 | 8805 | Monty Mole and Swoop traverse, turn near hidden Moneybag |
| 24 | 9545 | Moneybag to moving bar by dive and rollout |
| 25 | 9672 | Moving bar slide and rollout |
| 26 | 9761 | Repeat bar transfer from higher shelf |
| 27 | 9841 | Dive across bar to rotating solid |
| 28 | 9962 | Brake on rotating solid and roll to next face |
| 29 | 10044 | Punch, dive and roll over rotating solid |
| 30 | 10178 | Turn and roll from rotating face |
| 31 | 10232 | Rotating solid to pendulum by dive chain |
| 32 | 10333 | Pendulum ledge grab, slow climb and rollover |
| 33 | 10455 | Turn into first cog rollout |
| 34 | 10501 | Reverse on cog and dive again |
| 35 | 10565 | Short cog dive and rollout |
| 36 | 10602 | Leave cog, ground pound and punch by wooden post |
| 37 | 11224 | Slow ledge climb into crouch slide and slide kick |
| 38 | 11437 | Ledge climb and rollout over tilting seesaw |
| 39 | 11877 | MIPS dive grab, carry and crouch release |
| 40 | 12916 | Slow climb, dive rollout, fast pole grab and climb |
| 41 | 13156 | Pole top transition, soft bonk and dive |
| 42 | 13321 | Dive directly into fast pole grab and ascent |
| 43 | 13377 | Pole top bonk, dive and punch recovery |
| 44 | 13543 | Slow ledge climb into diving traverse down to water section |
| 45 | 13773 | Slope and butt slide into water, water punches, slide kick and high-speed exit |
| 46 | 15736 | Bob-omb carry and throw, white puff hold, knockback near Amp |
| 47 | 16746 | Shock recovery, Bob-omb regrab, ground pound and carry through fall |
| 48 | 17057 | Mist and puff clone holds through falls and butt slide toward spinner |
| 49 | 17867 | Held walk across spinner |
| 50 | 17958 | Mist and puff holds through spinner drops and slides |
| 51 | 19941 | Clone carry past rolling log and fire on sloped floor |
| 52 | 21407 | Held slide, flame and puff holds, burning ground into pole grab |
| 53 | 22767 | Slope approach and dive to pole |
| 54 | 23491 | Sustained pole climb |
| 55 | 23551 | Backward rollout, ground pound at box, shell ride and fall over slope to pole |
| 56 | 24747 | Dive and slide recovery near Pokey and small box |
| 57 | 25126 | Small box and Pokey body holds, throws, ledges and Thwomp timing |
| 58 | 30783 | Dive and knockback on slope into pole ascent |
| 59 | 31114 | Box pickup and throw, Amp shock, pole and rollout |
| 60 | 31948 | Penguin, Bob-omb, box and Goomba holds, switch and cap route over upper seesaw |
| 61 | 35608 | Goomba and clone holds, cork box duplication setup, crouch crawl and coin route |
| 62 | 51204 | Bob-omb and particle holds, coin route, throw, rollout and burning jump to 100-coin star |
| 63 | 54189 | No-exit dance, dive, punch and ground pound onto donut platform |
| 64 | 54512 | Grand Star contact, action clears and L25 loads |

The burning jump starts at poll 54179. The first star registers at 54180. Grand Star contact clears the action at 54513 and the ending level appears at 54535. These are Mupen64Plus trace polls with a neutral boot poll.
