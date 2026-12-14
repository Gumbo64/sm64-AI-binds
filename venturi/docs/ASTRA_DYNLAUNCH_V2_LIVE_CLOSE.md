# US Whomp King launch and Rainbow Ride carpets

## Live WF result

The US WASM test collected WF:S5 on frame **20,925**. It boots a fresh game, replays the 20,628 inputs in the post-dialog seed, then uses only the first generation-zero policy bound from KingRide. The initial state has 17 stars and lacks WF bit 0x10. The first 18-star state has that bit set. The test writes no RAM and uses no search. The 297 frames measure the controller rollout. No movie was exported and no timesave is claimed.

| Event | Frames after seed | Observation |
| --- | ---: | --- |
| Slam preparation | 155 | King X 1183.53, facing east |
| Board | 238 | Grounded on slot 52 |
| Ground pound registered | 239 | King health drops to 2 |
| First nonzero rise step | 251 | 11 intervening updates after the hit |
| Jump input | 269 | Rise step 19, live floor still belongs to slot 52 |
| Pickup | 297 | Head jump followed by dive, 18 stars |

In the US decomp, king_whomp_chase turns by up to 0x200 per update. After timer 30, facing error below 0x2000 enables the 9-unit chase inside 1500 units and the slam inside 300 units. The controller cancels the initial westward jump with a pound, turns east, regulates the lead, coasts short of the ledge and dodges across the slam line. A second pound on the slab triggers the fast rise.

The launch solver retests live contact over rise steps 5–28 using measured forward speed, the rotating edge displacement, the cage rim and a two-speed jump-dive estimate. The successful replay uses the high arc. The early step-10 launch remains a modeled case. Neither an early launch nor a wall kick was needed or verified in the live pickup. The model does not prove global optimality.

The full 340-frame policy first returns Done on the save-bit update. A separate 140-frame horizon check returns Done for sustained eastward progress. The archive test observes all nine ride values in the live replay and silence at pickup. Before launch range, only platform progress contributes. Phase 7 infers departure from the rise or immediate chase recovery, height, corridor and velocity. A single archive snapshot has no previous floor history. The integration test independently checks actual contact and the subsequent airborne transition.

## Rainbow Ride

The two grid-free, nine-value lenses bind 240-frame launches in L15A1. RRTransferLaunch targets the waiting ship carpet at [1580, 1000, -180] from slot 120 until RR:1. RRHouseLaunch targets the island at [-997, 1690, -117] from slot 118 until RR:2. The replay test checks slot 119's dynamic surface at frame 115650, the island floor, the slot 118 forecast and the atlas-bound policy. It does not demonstrate end-to-end RR star collection.

The US 7310M CLI audit passed with 0 root frames and 744 controllable loops in 75,604 controllable frames (0.98%). The raw binary labels any nonzero loop count FAIL. The CLI applies the requested 1% threshold. No Magic Carpet lens was dead or flickering. The RR-wide zero-warning target remains unmet. RRCannonFire, RRCannonFlight and RRSquish were dead, and RRPoleNear and RRPoles flickered. These five lenses are outside the permitted carpet edits. Across the full atlas, 28 lenses were dead and 17 flickered.

## Reproduction from venturi/

The requested reference filename was absent. The CLI's documented US 7310M guide and full-120star-2026-U have identical input bytes after the 1024-byte header (SHA-256 5a768c473660853029f8290648a19da52d0fc57aaee7b63be89126e96f790519). Frame-zero CLI verification passed for the 17-star seed and for the guide with 120 stars and Grand Star. Cargo identifies the scattershot package as objective-scattershot. The four library suites passed 1,044 tests with 24 ignored. All six integration tests passed.

```bash
export CARGO_PROFILE_DEV_DEBUG=0 CARGO_PROFILE_TEST_DEBUG=0 RUSTC_WRAPPER= CARGO_BUILD_RUSTC_WRAPPER=
export CARGO_TARGET_DIR=/workspaces/sm64-combined/sm64-AI-binds/venturi/target_wt
cargo test --locked -p obrrt-core -p obrrt-objectives -p objective-scattershot -p venturi --lib
cargo test --locked -p venturi --test dyn_platform_launch --test live_dynamic_geometry
cargo test --locked -p venturi --test dyn_platform_launch live_close -- --nocapture
main=/workspaces/sm64-combined/sm64-AI-binds/venturi
guide=/workspaces/sm64-combined/sm64-binds-jp/tas/tasvideos-7310M-120star.m64
python3 "$main/tools/venturi_cli.py" verify "$main/runs/ds_swarm/shared_notes/wf_king_arena_postdialog_us_20628.m64" --rom us --expect-stars 17
python3 "$main/tools/venturi_cli.py" verify "$guide" --rom us --expect-stars 120 --expect-grand-star
python3 "$main/tools/venturi_cli.py" audit-atlas "$PWD/engine/atlases/star120_us.json" "$guide" --rom us
```
