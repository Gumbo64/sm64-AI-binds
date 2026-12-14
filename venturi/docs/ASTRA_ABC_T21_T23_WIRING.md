# ABC Trials from Ascent20 to Ascent23

The Arc opening in `abc_climb::opening_from_power_on` reaches grounded Y 9,577 at input 11,604. It runs the first policy for each selected binding in a single WASM game from power-on, without a guide, A presses or RAM edits. Health stays at 640 over the four new transfers. This checks the selected controller sequence. The separate archive search regression targets Ascent19.

| Transfer | Binding on Trials Stage | Completion frame | Lens | Observed tuples / cap |
| --- | --- | ---: | --- | ---: |
| Chuckya wall bypass | Ascent20 · AirThrow | 10,607 | ChuckyaWallBypass20C | 4 / 8 |
| Heave-Ho fling | Ascent20C · Launch | 11,158 | HeaveHoLeash21 | 5 / 9 |
| Bookend double bounce | Ascent21 · Launch | 11,415 | BookendChain22 | 3 / 9 |
| Monty Mole ladder | Ascent22 · Launch | 11,604 | MontyMoleLadder23 | 6 / 12 |

The first two objectives hand off at grounded contact. The arena landing precedes the handoff note's 10,675 split. The Bookend controller waits through hit recovery, including the end of the Trial 21 movie at 11,203. The last two objectives settle inside the deck. Ascent23 covers the north landing.

## Reuse

The existing `Trials` Stage owns level 9, area 1 and the 64 height thresholds. Ascent20C shares Y 7,322 with Ascent20. Its arena marker distinguishes the two sides of the wall. The four `AscentLens` nodes emit one bounded phase each within the deck box and actor radius. Hidden actors alone emit nothing. The mole lens uses four RNG buckets only near the holes below Y 9,220. The Z gate starts at −1,500 to exclude the runway and its brief activation before the first jump.

`Inverse::EnemyLure` resolves Contact slot 65535 by behavior. A same-height Chuckya AirThrow targets the east corner of the wall. The policy stages a pause-buffer pickup and pulses during the grab. Heave-Ho steering alternates sides of its 1,000-unit home radius using the yaw bisector. Two sleeping Bookends are ordered by descending Z and tracked through the delayed wake, lip dive and two impacts. Mole steering uses the four-hole centroid, predicted apex and velocity error. Gen-0 alternatives add 10, 20 or 30 frames of movement before the approach. These offsets are options for retries, with no claim of seed invariance. Geometry assumes a southbound climb and east-facing books. Damage or approaching a poison 1-Up within 75 horizontal units and 120 vertical units rejects a transfer.

## Checks

Set `ABC_TRIALS_ROM` to the hack ROM, `ABC_TRIALS_REFERENCE` to the optional Jongyon checkpoint movie and `D` to the local directory containing the ABC WASM and Neon movies. Run from `venturi/`.

```bash
export VENTURI_WASM_OVERRIDE="$D/sm64_headless_abc_trials.wasm"
export CARGO_TARGET_DIR=/workspaces/sm64-combined/sm64-AI-binds/venturi/target_wt
export CARGO_PROFILE_DEV_DEBUG=0 CARGO_PROFILE_TEST_DEBUG=0 RUSTC_WRAPPER= CARGO_BUILD_RUSTC_WRAPPER=
RUST_TEST_THREADS=1 cargo test --locked -p obrrt-objectives -p venturi --lib
cargo test --locked -p venturi --test abc_climb --test abc_frontier --test abc_t21_t23
cargo build --locked -p venturi --bin atlas_audit
P=/workspaces/sm64-combined/sm64-binds/python/.venv/bin/python
PYTHONPATH=tools "$P" -c 'import os,venturi_cli as v
v.ATLAS_AUDIT=os.environ["CARGO_TARGET_DIR"]+"/debug/atlas_audit"
v.ROM_FILE["us"]=os.environ["ABC_TRIALS_ROM"]
raise SystemExit(v.main())' audit-atlas engine/atlases/abc_trials_0xa.json \
  "$D/neon_continuous_t23_0xa.m64" --rom us --from-frame0 --max-root-frames 0 --max-loop-pct 1.0
```

The replay regression checks both shorter movies as exact prefixes and compares every generated pad after input 10,252 to Neon. It counts two Bookend hits and six mole hits. The WASM replay checks are independent of Neon’s earlier Mupen64Plus verification. The hack header produces an expected retail US CRC warning.

Library tests passed (449 objectives, 285 engine, 22 ignored), including shipped atlas validation. All three movies passed Frame-0 verification with zero expected stars. The Trial 23 audit exited 0 with 0 root frames and 107 loops in 11,550 controllable frames (0.93%). Its raw summary labels nonzero loops `FAIL`, while the configured 1% gate passes. All four new lenses activated with zero flicker events. The 108 inactive lenses elsewhere include later trials and optional routes.

The Neon integration passed and 10 of 11 climb tests passed. Two earlier search checks remain red. `atlas_search_frame0_climbs_through_ascent19` reached a maximum Y of 4,104 at iteration 70 and missed Ascent19 by iteration 75. `default_frontier_from_power_on` recorded no Q4 expansion in 500 iterations. Both failures reproduced with the original atlas on this branch. The opening grid, search budgets and milestone assertions are unchanged.
