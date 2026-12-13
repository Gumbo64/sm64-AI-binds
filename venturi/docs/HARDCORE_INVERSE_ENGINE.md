# Hardcore inverse engine

The inverse directives propose controller inputs from a restored cell. Venturi replays them in the emulator and scores live state. These changes add no search process, lens fields, seed lists or RAM writes.

## Motion and button constraints

Use `--forbid-buttons A` for a 0xA search. The atlas name alone does not set the mask. The GA requests constrained seeds and constrained policy callbacks. The final input mask stays in place for mutations and playback. Unconstrained solver APIs remain available for ordinary runs.

- GoTo, Arc and EnemyLure can walk off an edge, dive or roll with B, redirect a slide with Z or steer airborne without A. Cannon firing, wallkick seeds and the Pedro ladder require A and are omitted when it is forbidden.
- Clips retain radial and drift steering. SpeedBuild can release a braking charge with a directional B input or pure stick. The mask covers waiting frames and the hold at the end of a lure.
- BitFS uses slot 27 for both the Small Bully chase and the radial push at the x = 2662 lip. The lure pose and slab are candidate geometry. The Bully is too far from pyramid 2 to assume it pushes Mario at the earlier lava pinch. The pyramid exit also offers SpeedBuild and track boarding. WF and TTC use Arc and Wallkick toward a live star. LLL uses the Big Bully chase branch.

## Moving surfaces

`inverse/dyngeo.rs` implements the step functions and inversions. `dynamic.rs` scores the `Inverse::DynGeo` targets. `resolve.rs` reads surface state from the restored object pool. Each forecast assumes surface objects update before Mario.

| Target | Proposal and completion |
| --- | --- |
| PyramidTilt | Invert the component rate limit and normalized 500-unit lever. Reproject the local stand point as the face rotates. Slot 84 has a negative X target of −0.41 and a separate +Z squish setup. The latter checks transformed integer faces and requires a live squish under that slot with 0–150 units of clearance. |
| SeesawPitch | Integrate old truncated velocity, apply torque with double braking, then clamp to ±50. Solve for the signed lever and duration. Confirm the pitch crossing with Mario on slot 73. |
| Platform | Arc boarding uses the live track waypoint, residual motion around corners and first feasible arrival. Forecasts stop at unsupported phase changes. Vertical platform boarding assumes no rider until arrival. |
| ElevatorRide | Once aboard slot 75, solve from the current countdown, offset and velocity. From rest, motion begins on update 22 and the 1538-unit top is reached on update 175. Losing contact fails the ride. |
| PedroLaunch | Slot 11 uses the live roll, speed, acceleration and delay. With 42 then 13 acceleration the opening launch is at relative frame `117 + delay1 + delay2`, or object timer one higher. The 27-frame ladder is timed to the descending return swing. The objective updates the forecast after a redraw and checks actual backward air knockback. |

The tilt lower bound assumes full-rate control. A stationary rider plan assumes the chosen lever can be held. Unknown future random draws make an intercept conditional. The reflection test checks the phase model and scoring on reference inputs. It does not establish that a generated ladder reproduces the reference.

## RNG feedback

`Inverse::RngSteer` shares the core `random_u16` cycle table. It compares the two nearest sorted target indices around the 65,114-call cycle, wrapping in both directions and preferring forward on ties. Off-cycle seeds have no signed cycle distance. A negative delta requests fewer calls relative to an alternative trajectory. The game always advances forward.

`--rng-targets` makes the runtime objective available automatically. An explicit `RuntimeRng` binding controls its weight. The US TTC opening instead uses `TtcFastDraw` on slot 11, in random mode before timer 64 and before any coins. The basin consists of every cycle seed whose next pendulum draw gives acceleration 42 and zero delay. Only the actual first redraw completes this objective. Other objects can consume calls between the observation and the draw.

The policy recomputes the delta from live state. Walking taps seek a dust threshold crossing within eight stick units. Two-frame wiggles cancel raw stick impulse. Hubs also offer a kick, skid and crouch slide. Snow exteriors allow C or R taps only with camera bit 4 set. A camera-mode flip loses the attempt. These perturbations replace existing inputs without inserting frames. Keeping the same route time and downstream state still requires replay verification.

## Verification

Run from `venturi/` with the worktree Cargo settings.

```sh
export RUSTC_WRAPPER= CARGO_BUILD_RUSTC_WRAPPER=
export CARGO_TARGET_DIR=/workspaces/sm64-combined/sm64-AI-binds/venturi/target_wt
export CARGO_PROFILE_DEV_DEBUG=0 CARGO_PROFILE_TEST_DEBUG=0
cargo test
cargo test -p venturi --lib --bin atlas_audit --test inverse_ttc
export VENTURI_INVERSE_ASSETS=/workspaces/sm64-combined
VENTURI_INVERSE_ROM=jp cargo test -p venturi --test inverse_live
VENTURI_INVERSE_ROM=us cargo test -p venturi --test inverse_live
cargo build -p venturi --bin atlas_audit
```

The asset-backed checks run each ROM in a separate process. JP produced masked tilt, squish and track proposals at frame 3515. US bound the draw at 122127 and the launch at 122172. The reference reached roll 4573 at 122213 and reflected at 122216.

Both atlases passed `atlas_audit validate` with zero errors and warnings. The table uses `atlas_audit tas --max-root-frames 0 --max-loop-pct 1.0 --json`. The plain text report separately marks any nonzero loop count as failing its strict zero-loop test.

| Atlas and replay | Controllable loops | Root fallthrough | Lenses |
| --- | ---: | ---: | ---: |
| BitFS JP, v6 Bully recovery through frame 3857 | 9 / 1920 (0.47%) | 0f | 22 |
| Star120 US, full 7310M | 737 / 75604 (0.97%) | 0f | 349 |

The before and after text audits were byte-identical, including the existing dead and flickering lens diagnostics. Replay coverage cannot measure the share of search cells occupied by each lens. No search was launched and no timesave is claimed. Cargo reported a future compatibility notice for Wasmer's transitive dependency `proc-macro-error2` 2.0.1.
