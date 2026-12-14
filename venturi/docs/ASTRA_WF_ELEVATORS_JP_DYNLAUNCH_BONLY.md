# WF tower boarding and departure, JP launch bindings and SSL B-only

## Does the existing TAS ride the elevators?

Neither US replay rides the tower elevator. V135 jumps immediately from a solid step, wall-kicks and grabs the summit. The Whomp King visit goes to the boss arena below the upper tower. The input-only lift experiment reaches the summit cleanly but takes longer than v135.

Frames count inputs already applied. The audit counts transitions into ledge grab and wall kick, and uses grounded support to distinguish riding from passing over a floor. Signed clearance is Mario's foot Y minus the floor Y at the contact quarter, before snapping. A negative number measures the upward correction.

| Observation | v135 V012, f17100–17450 | Whomp King, f20330–20540 |
|---|---|---|
| Wall kick starts | 17198, 17202, 17311, 17369 | 20378, 20382, 20491 |
| Arena floor at y=3584 | f17325 | f20505, then boss dialog at f20532 |
| Solid tower platform | Slot 127, f17350 Q4, y=4085, clearance −77.97265625 u | None |
| Jump off solid step | Triple jump from y=4085, first airborne state f17351 at y=4154 | None |
| Sliding tower steps, vertical lift, rotating wooden platform | Zero rides, no boarding or departure heights | Zero rides, no boarding or departure heights |
| Ledge grabs | One on tower slot 56 at f17385, y=5376. Fast climb f17386–17401, idle f17402 | Zero |

The v135 snap uses nearly the whole 78-unit allowance. It would fail a strict one-unit boarding test. The triple jump reaches the wall at (570.227, 4715, −226.483) on f17368. There is no grab on the approach to that wall. The 17-frame grab and climb occur above it.

The tower group spawns four solid steps, three horizontally sliding steps and **one** vertical lift. In the US trace the collision objects are `bhvWfSolidTowerPlatform`, `bhvWfSlidingTowerPlatform` and `bhvWfElevatorTowerPlatform`. The separate `bhvWfRotatingWoodenPlatform` is down at y=2560. The upper lift waits for contact before rising 5 units per update.

## Live US lift experiment

`engine/tests/wf_tower_elevators_dynlaunch.rs` replays v135 from power-on through f17369. A fixed controller sequence diverts the wall kick around the north and west steps. Two branches use the same unmodified checkpoint. One stays on the lift. The other jumps and re-boards during ascent. The bound DynLaunch policy starts one tick before each tested contact.

| Measurement | Initial boarding | Rising re-boarding |
|---|---|---|
| Lift slot 146 | f17567 Q4, y=4585 | f17610 Q4, y=4795 |
| Pre-snap clearance | −0.4140625 u | −0.4296875 u |
| Lift movement on contact tick | 0 u | +5 u |
| Last supported state | f17624, y=4865 | f17624, y=4865 |
| Departure | f17625, backflip | f17625, backflip |
| Apex and landing | f17640 y=5377, f17641 y=5376 | f17640 y=5377, f17641 y=5376 |
| Grabs | 0 | 0 |

The backflip gains 512 units in 16 ticks. Launching one tick earlier from y=4860 peaks at y=5372 in WASM, four units short. The next tick clears the rim by one unit. This establishes the earliest height for the prepared backflip on this ascent. The approach is a test fixture, and the experiment establishes no global optimum or star timesave.

`PlatformForecast::coast_board` projects neutral jump velocity into the translating lift's collision frame and calls `plan_bare_clip_board` in strict air mode. The controller checks support again in the emulator, faces away, crouches and tests the prepared move with `ConditionedForecast::departure` on each live contact. The full conditioned trace independently selects the same tick. The test checks pre-contact prediction, platform positions and airborne Y to less than one unit. Horizontal steering is checked by landing inside the target box on tower slot 56. No RAM writes, search or movie export were used.

The experiment binds a landing box centered at (−303, 5376, 430) with half-extents (20, 1, 20). The five mirrored JP bindings preserve Fable's slot 127 wall approach. They do not switch the default WF route to the longer lift detour.

## JP and SSL

All five JP children use area 1, grid 0, at most nine phases and a 120-tick horizon. The parity test compares complete child JSON against US, including destinations, slots, gates and distances.

| JP stage | Level | Children | Bound weight | Stage weight |
|---|---|---|---|---|
| Course_RR | 15 | RRTransferLaunch, RRHouseLaunch | 35 each | 35, RrCarpet::Ride disabled |
| Course_WF | 24 | WFTowerLaunch | 35 | 35 at y ≥ 3200 while WF:2 is missing |
| Course_TTC | 14 | TTCElevatorLaunch | 30 | 20 |
| Course_HMC | 7 | HMCElevatorLaunch | 30 | 20 |

JP validation returned zero errors and zero warnings. The parity check verifies configuration only. No JP route was replayed.

SSL PunchAdvance now accepts panting in both the feedback policy and the idle-gap overlay. WaitAndTap already uses elapsed input count independent of action. The regression exercises both actions at HP 0x1b0, including neutral sticks, B spacing and the delayed pulse. BOnlyStateLane stays silent for both actions.

## Verification

Frame-zero US CLI verification passed for both source movies in `runs/ds_swarm/shared_notes`.

- `us_v135_cf4_120star_128778_nosave_FRAMES_WR.m64` reached 120 stars at f127489 and Grand Star at f128777.
- `us_wf_whomp_king_to_caged_island_20875f_VERIFIED.m64` reached 18 stars at f20875.

The locked library suites passed with 478 tests and 6 ignored in obrrt-objectives, plus 287 tests and 16 ignored in venturi. An intermediate parallel run failed the process-wide heap delta assertion in memstats. Both a serialized run and the default repeat passed without changes to memstats.

All 32 integration tests passed across dyn_platform_launch (9), live_dynamic_geometry (1), ssl_bonly (4), ssl_bonly_v2 (10), us_dynlaunch_atlas (6) and wf_tower_elevators_dynlaunch (2).
