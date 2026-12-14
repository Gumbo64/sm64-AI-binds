# Quarter-step inverse motion and JP Moat Warp

Both fresh JP WASM boots first reached **VCutM L18A1 at input frame 1785**. The atlas-bound policy took over at f1690 on the east bank. Every subsequent input, including two pause buffers, came from the policy. The test made no RAM edits.

| Live case | Bank X, Z at f1690 | Bank yaw | Walk fv at f1760 | Release yaw | Jump fv at f1761 | Q4 position at f1761 |
|---|---|---:|---:|---:|---:|---|
| Canonical | 3442.322, 786.535 | 26816 | −6095.4565 | 11962 | −4874.015 | (−3482, −765.00525, −2080.0789) |
| Perturbed | 3442.380, 786.581 | 24913 | −6095.446 | 11945 | −4874.007 | (−3482, −765.00256, −2086.885) |

Frames count inputs since power-on. The JP boot supplies 1579 inputs. The US approach supplies indices 1646 through 1755 inclusive, followed by its setup tap or a replacement stick (0, 11). The test asserts different initial positions, initial yaws, generated inputs and release yaws. Both cases observed the remaining pump counts 4, 3, 2, 1. The final predicted position agreed with WASM within 0.005 units and speed within 0.002 units/frame. These are two bank setups, with a measured vertical clearance of less than 0.006 units at the warp top. Broader recovery from other approaches remains unverified.

## Inverse calculation

For quarter k in 1 through 4, let t = k/4. Before contact, the analytical position is p₀ + t v. The solver checks the actual path with four successive single-precision additions of v/4. Horizontal motion uses d = (sin θ, cos θ) indexed by the unsigned yaw shifted right four bits. Negative motion reverses facing by 0x8000.

- At the candidate height, intersect the ray with the box slabs or cylinder. For a cylinder with horizontal offset Δ and radius r, the distance interval is Δ·d ± √(r² − (Δ×d)²). Divide by t and intersect with the speed range.
- Collision geometry can repeat at offsets 65536 (i, j). Floor cells use truncation toward zero followed by signed 16-bit wrap. Both horizontal cells must be in [−8192, 8191]. Object triggers such as VCutM stay in world space.
- Check each intermediate position through the hit. The clip solver checks both wall probes, the crossing between samples and floor availability through the end of a straight skip. Ground carries scale horizontal speed by the floor normal's Y component.
- The geometric BLJ solver tries the current rung first, then successive ×1.5 rungs. A full-stick lookup accounts for the dead zone, quantized angle, live camera and turn cap. Continuous speed intervals use their midpoint and endpoints. A custom obstacle predicate that accepts only a narrow interior subinterval can therefore produce a false negative.

## Live controller

The zero-star, zero-key Grounds stage binds Inverse::SpeedBuild to the cylinder centered at (−3379, −815, −2025), radius 600 and half-height 50. The controller aims for the north side of the stall, corrects the third slope landing from live X and inverts the speed recurrence between the narrow floor transitions. The bank, side input angles and wall tuck are specific to this route.

At the stall each pump multiplies signed fv by 1.5. Each full-stick air update adds 0.35 + 1.5 cos(stick yaw − facing) + 2 at these negative speeds. The controller recomputes the remaining rungs and aim from live state, waits through landing timer 5 and turns by at most 0x800. With walk speed w = fv + 1.1, neutral A gives horizontal fv = 0.8 w + 0.35 + 2 and vertical velocity 42 + 0.25 w. The fourth quarter resolves the west wall push to X = −3482 before checking the floor. Completion requires the observed zone change.

## Reproduction from venturi/

The integration test requires local assets under `$VENTURI_INVERSE_ASSETS/sm64-AI-binds` (default root `/workspaces/sm64-combined`). It reads the JP baserom, the JP master boot in `venturi/runs/ds_swarm` and the 2026 US approach in `venturi/ref/tas`. Missing assets fail the live test.

```sh
export CARGO_PROFILE_DEV_DEBUG=0 CARGO_PROFILE_TEST_DEBUG=0
export RUSTC_WRAPPER= CARGO_BUILD_RUSTC_WRAPPER=
export CARGO_TARGET_DIR=/workspaces/sm64-combined/sm64-AI-binds/venturi/target_wt
cargo test --locked -p obrrt-objectives -p venturi --lib
cargo test --locked -p venturi --test inverse_quarter_step_moatwarp -- --nocapture
```

Library results were 456 objectives and 285 engine tests passed, 22 ignored, zero failures. Both integration tests passed. Static atlas validation reported 24 stages, 78 lenses, zero errors and zero warnings. The three moat lenses retain only signed speed buckets −5 through 5. The atlas overrides inherited spatial lenses and excludes the Door 30, MIPS and elevator tricks in stages outside their intended visits.

The following dry run passed. It checks the launcher and atlas only. No search ran and no movie or timesave is claimed.

```sh
CARGO_TARGET_DIR="$PWD/target" CARGO_PROFILE_RELEASE_DEBUG=0 \
CARGO_PROFILE_RELEASE_LTO=false CARGO_PROFILE_RELEASE_CODEGEN_UNITS=16 \
python3 tools/venturi_cli.py run engine/atlases/star16_moatwarp_jp_v2.json 5 \
  --rom jp --rom-file /workspaces/sm64-combined/sm64-AI-binds/baserom.jp.z64 \
  --no-gpu --threads 16 --trial-goal zone:18.1 --out runs/astra_moat --dry-run
```
