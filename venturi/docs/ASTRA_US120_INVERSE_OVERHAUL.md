# US 120-star inverse directives

## What happened in us_v140_ttc_s5_v2

The intermediate search log records `Inverse::RngSteer:8/6/+37` (tries, met, cells added or improved). The final line takes only the top 16 kinds plus selected tech. Its last entry had 13 attempts. The log establishes at least eight RNG attempts and leaves the final DynGeo count unknown. The reported 1,373 Star::Collect attempts were 43.0% of 3,195 GA tries. The summary has no per-kind frame denominator for an 83% frame share. The formatter now retains every attempted inverse kind.

Replaying v135 with the original atlas showed 24 controllable TtcFastDraw frames per visit, including 124022–124045 on S5. It uses the live random-speed pendulum before timer 64, independently of CLI targets. The upstairs RuntimeRng binding needs explicit `--rng-targets`. No reference seeds were added.

PedroLaunch originally required both |fv| < 16 and a full 27-frame setup before the predicted return. Only 4, 5, 14 and 16 frames qualified on S4, S1, S2 and S5 respectively. On S5 the last eligible frame was 124079. The old binding rejected restored cells already charging on the spot. The new binding resumes the remaining swing from a nearby backwards-moving cell, preserves A-button edges and times the dive to the return. Fresh setups retain the 27-frame requirement.

The single-star rule matched. A positive Star::Collect weight still admits the root near-star boost. The first rule now sets zero at 114–117 stars with TTC:6 and TTC:7 owned. ActiveStar inverse movement remains available. The 100-coin route keeps its own rules.

## Atlas coverage

Counts are entries in `params.bound_directives`. Grepping the old file gives 23 lines because two are weights. Cannon is included separately from the nine requested families.

| Family | Before | After |
|---|---:|---:|
| GoTo | 12 | 21 |
| Arc | 2 | 15 |
| Wallkick | 2 | 6 |
| SpeedBuild | 0 | 13 |
| DynGeo | 1 | 17 |
| RngSteer | 1 | 2 |
| EnemyLure | 1 | 9 |
| Wallclip | 0 | 4 |
| PusherClip | 0 | 1 |
| Cannon | 2 | 2 |
| **Total** | **21** | **90** |

SL shell movement tracks the nearest live red through the meadow handoff. Actor contacts require both slot and behavior. Clips use replay-observed wall faces. The cruiser itself is static, so its approach uses GoTo while the RR carpet and swing use live boarding. No stages or lenses were added.

## Verification

The full 128,778-input v135 replay passed the US audit with 0 errors, 0 warnings, 350 lenses and 49 stages. Both versions had 0 root frames. Controllable loops went from 744 to 746 of 75,583 (0.987% after). The same 27 dead and 21 flickering lenses were present in both reports. The narrow margin under 1% is worth watching.

The live regression counts full tuples on controllable frames using the archive telemetry exclusions for Root, Stage and Busy. Every measured lens stayed at or below 16 values. This measures the movie only. A search can visit additional states. Disabling Bowser spin exposed a division-by-zero overflow on charged throws in the debug auditor. Zero spin step now emits a constant tier, covered by a unit test.

The live test checks 39 GA-eligible, positive-weight proposals, materializes feedback policies and replays generated inputs from the restored state. It covers all nine requested families across BoB, SSL, SL, WDW, RR, TTC and BitS. The two existing Cannon bindings are outside this check. Individual bindings outside these samples remain unverified.

| TTC star | First draw | Mid-ladder | Last rung |
|---|---:|---:|---:|
| S4 | 122118 | 122195 | 122203 |
| S1 | 122831 | 122905 | 122915 |
| S2 | 123420 | 123494 | 123503 |
| S5 | 124022 | 124097 | 124105 |

The sampled RNG and Pedro weights were 96 and 84 before bandit history. Star::Collect was absent. At the last rung the first generated four-input plan must produce BACKWARD_AIR_KB with forward speed above 400 and complete the objective. Earlier samples establish proposal availability only. No GA firing rate or timesave is claimed.

The locked obrrt-objectives and venturi suites passed 670 tests with 15 ignored and no failures. The isolated US test passed separately. The scattershot library suite passed 255 with one ignored.

## Reproduction

From `venturi/`, use a US ROM path for the Rust auditor. The JSON `pass` field applies the requested thresholds. Human output also displays a stricter zero-loop check.

```bash
export CARGO_PROFILE_DEV_DEBUG=0 CARGO_PROFILE_TEST_DEBUG=0 RUSTC_WRAPPER= CARGO_BUILD_RUSTC_WRAPPER=
export CARGO_TARGET_DIR=/workspaces/sm64-combined/sm64-AI-binds/venturi/target_wt
export US120_ROM=/workspaces/sm64-combined/sm64-AI-binds/baserom.us.z64
export US120_MOVIE=/workspaces/sm64-combined/sm64-AI-binds/venturi/runs/ds_swarm/shared_notes/us_v135_cf4_120star_128778_nosave_FRAMES_WR.m64
cargo test --locked -p obrrt-objectives -p venturi
cargo test --locked -p venturi --lib us120_inverse -- --ignored --nocapture
cargo build --locked -p venturi --bin atlas_audit
audit="$CARGO_TARGET_DIR/debug/atlas_audit"
atlas=engine/atlases/star120_us.json
"$audit" validate --atlas "$atlas"
"$audit" tas --atlas "$atlas" --m64 "$US120_MOVIE" --rom "$US120_ROM" --max-root-frames 0 --max-loop-pct 1.0 --json
```

### Ten-minute firing check

Run one visit at a time from `venturi/` in the normal CLI workspace. Set `visit=4` for S4. The command uses a new output directory and the same v135 movie for the prefix and guide. Check the final directive counts after diagnosis. Neither run was launched during this change.

```bash
visit=5
case "$visit" in
  5) start=124022; end=124200; stars=118 ;;
  4) start=122118; end=122380; stars=115 ;;
esac
movie=/workspaces/sm64-combined/sm64-AI-binds/venturi/runs/ds_swarm/shared_notes/us_v135_cf4_120star_128778_nosave_FRAMES_WR.m64
out="runs/us_inverse_ttc_s${visit}_$(date +%s)"
python3 tools/venturi_cli.py slice "$movie" --rom us --frames "$start" --out "$out-prefix.m64" &&
python3 tools/venturi_cli.py run engine/atlases/star120_us.json 10 \
  --rom us --threads 12 --rng-seed 302 --out "$out" --seed "$out-prefix.m64" \
  --trial-from "$start" --trial-goal "stars:${stars}+TTC:${visit}" --expect-stars "$stars" \
  -- --guide-m64 "$movie" --guide-from "$start" --guide-to "$end" --max-save-mb 256 --ts-frontier
python3 tools/venturi_cli.py diagnose "$out"
grep 'directives (kind:tried' "$out/search.log" | tail -1
```
