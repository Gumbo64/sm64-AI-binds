# US TTC T=122 peer review

**No WR or segment export.** Both power-on approaches pinned by +96, but neither drew (13,5) at +99 or entered high-speed idle at +126. The ascent, exit and v135 suffix therefore remain untested on a new line. Neon's reported 64/64 suffix sample supports trying a splice. It cannot guarantee success for every exit state.

## US WASM evidence

Frames are relative to area 1. Both seeds matched the guide through +39, had the stated K at −17, drew (42,0) at +63 and retained camera bit 4 during the tested approach and launch. The new test uses only inputs and copies of power-on states. It feeds the supplied IL guide through the inverse overlay, then replays from +63 with feedback and runs PedroLaunch from +99.

| Visit | Area 1 | First pin | RNG at +98 | Calls before bob | Fixed-stream ds within ±8 | Actual +99 | +126 action |
|---|---:|---:|---|---:|---:|---|---|
| S5 2c35 | 123985 | +93 | e205 | 2 | +1 | (13,26) | long jump |
| S1 a399 | 122792 | +96 | 4046 | 3 | +4 | (13,25) | long jump land |

The offset depends on where the draw starts. The unique draws matching each observed update place the bob two and three calls after the respective +98 states. The target lies three and seven calls after those raw states. On S1 a +5 shift with three intervening calls gives (42,0). A different call schedule would be needed to substantiate +5. These are arithmetic offsets, not proof that a feasible input produces them.

The calibrated stick change at +75 and landing correction preserved both pins but left both draws unchanged. At +96 the respective speeds were −6.247 and −1.400. The existing zero-drift miner also found zero nonzero shifts within 0.75u on either guide over +63 to +98 with stick1 and wiggle2 enabled.

Frame-0 CLI verification passed for both original prefixes (117 stars first hit 123559 and 115 stars first hit 122366) and the v135 267170-VI incumbent (120 stars and Grand Star first hit **128777**). No VI measurement was made here.

## Diagnosis and changes

- The v144 10-minute log aggregates all stages and targets. Wallkick and Arc gained 4149 and 4140 cells in 1555 and 1333 attempts with zero completions. In `engine/src/ga.rs`, at least one added or improved cell per attempt exempts a context from dead throttling. The totals are consistent with that mechanism. They cannot attribute every attempt to TTC. Likewise 41/37 DynGeo includes other geometry bindings, and 128/28 RngSteer combines opening and return attempts.
- RngSteer depends on the emitting pendulum lens, random speed, zero coins, a pending compatible draw and late ladder feasibility. PedroLaunch previously needed long jump or landing within 24u and 1u vertically. ActiveStar Arc and Wallkick have much wider eligibility. The US rule doubles RngSteer/DynGeo to 48/56 and zeros Arc/Wallkick only at Y ≤ −4300 with 114–117 stars, TTC 6 and 7 owned and zero coins. Ascent weights remain available above this band.
- The original implementation in `rng_inv.rs` scored the current stream against a draw basin and rejected late pin misses. The US immediate-return wrapper in `rng_steer.rs` learns remaining call counts from a pinned rollout within one binding, infers unambiguous pre-bob calls, and evaluates signed offsets jointly with corner distance and speed. It proposes rollout or slide timing edits. Calibration needs an initial pin, and particle burns can change the forecast. Only the live draw can succeed.
- Both directives can now propose the last airborne input by inverting quarter steps and checking ladder feasibility. They share the T=122 ladder before the return. Automatically replacing every airborne landing broke the S4 diagnostic, so the overlay preserves the calibration approach and corrects airborne landings on measured misses.
- The trial goal checks completion. `config::premature_course_exit` already rejects a no-slack TTC departure on covered paths. It depends on start course and trial frame, and some replay paths gate it on death checking and prefix status. Secret courses are exempt from the unrelated main-course entry check. The log does not identify the first leaking transition or establish a death. TTC weights cease to apply outside the stage. A global L14A1 admission guard is outside this change.

## Validation and follow-up

Both locked library suites passed (434 objectives, 272 engine, 21 ignored). The new live integration test passed on both fixtures, as did the three existing `us_ttc_fastdraw` tests and isolated `us120_inverse`. The existing handoff diagnostic uses counterfactual RNG and is excluded from result evidence.

Baseline and edited US atlas audits on v135 both returned CLI PASS with 0 root frames and 741/75583 controllable loops (0.98%, raw audit label FAIL). Both reported 27 dead and 21 flickering lenses globally, none flagged in TTC or among RNG lenses. No lens changes were authorized. The prior run's TTCPendulumOpening 100% and TTCBLJLens 48% cell-share warnings remain unresolved. No new search or sidecar connection was made.

This dry run passed from the worktree's `venturi/` directory using the main checkout's existing CLI binaries and assets. It validates arguments and the edited atlas only. A live run needs the patched build and resolution of the prior lens warnings.

```bash
A=$PWD/engine/atlases/star120_us.json
cd /workspaces/sm64-combined/sm64-AI-binds/venturi
N=$PWD/runs/ds_swarm/shared_notes
python3 tools/venturi_cli.py run "$A" 10 --dry-run --no-gpu --no-rebuild \
  --rom us --threads 16 --seed "$N/us_v135_cf4_ttc_s5_2c35_m1fnet_ds1_seed_124024.m64" \
  --out runs/astra_us_ttc_s5_t122_10m --trial-from 124024 \
  --trial-goal stars:118+TTC:5 --expect-stars 118 -- \
  --guide-m64 "$N/us_v135_cf4_ttc_s5_2c35_m1fnet_ds1_il_GUIDE_ONLY_not_a_result_124085.m64" \
  --guide-from 124024 --guide-to 124085 --max-save-mb 256
```
