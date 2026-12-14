# US WF:S5 via the double checkerboards

Power-on verification passed at **f20,962**. Mario collects Fall onto the Caged Island with 17 → 18 stars and WF 0x4f → 0x5f. The replay uses controller inputs only. Every state after f20,330 through pickup was checked for ledge grabs. There were zero.

| US route | WF start | First King chase tick | First WF:5 | Chase to pickup | WF total |
|---|---:|---:|---:|---:|---:|
| Original wall kick | 20,330 | 20,628 | 20,875 | 247 | 545 |
| Checkerboard | 20,330 | 20,729 | 20,962 | 233 | 632 |

The detour costs 87 frames overall. The new boss segment saves 14 frames from action 2, timer 0. Both first hits passed the US CLI from power-on. Frames count inputs already applied.

## Approach and boarding

The test starts the route at f20,330 with an Inverse::GoTo target and a jump kick. The lower wall kicks and ramp are guide-assisted. For inputs indexed 20,351–20,382 and 20,406–20,467 it preserves the original button timing and steering intent, retaining the original stick where inverse quantization would change that intent. The dive and rollout between them use a fixed camera-relative heading. From y=2,560 it long jumps north, rounds the corner and double jumps from a freefall landing.

The zero-grid WFDoubleElevatorLaunch lens binds slot 99 of bhvCheckerboardPlatformSub. DynPlatformRide has nine possible values. Moving the Star::Collect override into the WF stage cleared the root warning. Static validation found zero errors and zero warnings.

| Event | US WASM observation |
|---|---|
| f20,561 | Descending double jump. No support yet. |
| f20,562 Q4 | Slot 99 rising +10 u/frame. Feet at (903.1747, 3007, −1114.7548). Signed pre-snap clearance **−0.583984375 u**. Forward speed 20.40206. |
| f20,563 | Triple jump from y=3,007. First airborne y=3,076. |
| f20,580 | Apex y=3,637. |
| f20,585 | Grounded at (487.204, 3584, −1028.129). |

PlatformForecast::coast_board calls plan_bare_clip_board in strict air mode. Repeating the quarter probes against the updated collision partition with the measured horizontal velocity gives the same margin. Negative clearance is the upward correction on landing.

ConditionedForecast::departure now uses the move and speed available on each supported elevator tick. The double-jump landing retains enough speed for an immediate triple. Its 630-unit climb covers the 577-unit height difference. Even granting preparation, single jump, double jump, sideflip, backflip and forward rollout envelopes all fail from this contact. A backflip gains only 512 units. The +10 platform step does not add 10 to jump velocity.

Pressing A one input earlier on the same neutral boarding stick leaves Mario airborne at the time of the press. He peaks at y=3,017 over the trial and falls to y=2,560. The successful input is the first legal one on this approach. This tests support timing. It does not establish a minimum height for different approaches or phases. The general elevator policy also recognizes the tower, HMC, RR, TTC, WDW, mesh, pyramid and generic elevator behavior names. Only the WF checkerboard and tower have live route coverage here.

## King and cage

The controller lures the King east and waits at the arena lip, then jumps over the drop. Ground pound starts at f20,899 during action 4. Health drops to two at f20,916 and the slab starts rising at f20,928. This is the fast-rise path. No independent 90-frame saving was measured.

ACT_BUTT_SLIDE holds on slot 52 from f20,935 through f20,939, peaking at **35.649734 u/frame**. KingRide's DynLaunch policy jumps at f20,940. The dive starts one tick later and crosses x=2,624 at approximately y=4,426.415 by linear interpolation, 54.415 units above the rim. The first new save bit appears at f20,962. Fixed 85-degree neighboring jump trials from the same grind had 17 stars through f20,964 for the earlier input and picked up at f20,964 for the later one. These local tests do not prove a global optimum.

## Reproduce from venturi/

The integration test loads the US ROM and the original us_wf_whomp_king_to_caged_island_20875f_VERIFIED.m64 from the shared workspace. Its counterfactuals restore unmodified emulator snapshots and never enter the export.

```bash
export WF_DOUBLE_ELEV_OUT=/workspaces/sm64-combined/sm64-AI-binds/venturi/runs/ds_swarm/shared_notes/us_wf_double_elevator_whomp_king_caged_island_VERIFIED.m64
CARGO_TARGET_DIR=/workspaces/sm64-combined/sm64-AI-binds/venturi/target_wt CARGO_BUILD_JOBS=4 CARGO_PROFILE_DEV_DEBUG=0 CARGO_PROFILE_TEST_DEBUG=0 RUSTC_WRAPPER= CARGO_BUILD_RUSTC_WRAPPER= cargo test --locked -p obrrt-objectives -p venturi --lib --test wf_double_elevator_whomp_cage --test dyn_platform_launch --test us_dynlaunch_atlas --test wf_tower_elevators_dynlaunch
python3 tools/venturi_cli.py verify "$WF_DOUBLE_ELEV_OUT" --rom us --expect-stars 18
```

The canonical movie SHA-256 is `d06dfea9e94bf2524ad963c2c8617f40bb93a53c0ba5b8558d9911f978ca72ea`. It is outside Git.
