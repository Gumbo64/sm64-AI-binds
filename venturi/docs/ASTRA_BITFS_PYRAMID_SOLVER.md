# BitFS Pyramid 2 steering and CUDA screening

With the JP reference replayed through f3286, the Rust overlay alone reached **0.5244 at f3334** and peaked at **0.536582**. The live WASM test continued through f3366 with 80 zero-button inputs, checking health, grounded action, platform pointer, floor owner and behavior flag on every frame. This measures a branch from one landing. It establishes neither a full 0xA route nor a timesave.

## Activation

Add this entry to the L19A1 Stage parameters and use `--forbid-buttons A`. Include `pyramidoscillate` if using a restricted tech list. Existing atlases are unchanged.

```json
{"directive_weights":{"BitFS::PyramidOscillate":16.0}}
```

The directive requires a positive atlas weight. It identifies the platform at (-1945, -3225, -715), slot 84 in this replay. A light stick loads the negative-X, positive-Z corner. The controller then swings along the chord and projects velocity against the moving face center and chord endpoints to start braking. Genome axes adjust braking lead and chord offset. ETA uses the remaining horizontal tilt divided by the maximum two-axis step, rounded up. Completion requires 0.52 while still grounded on this pyramid.

## GPU scope and measurements

The decomp in `src/game/behaviors/tilting_inverted_pyramid.inc.c` normalizes (dx, 500, dz) using Mario's object coordinates relative to the pivot. Off-platform it targets (0, 1, 0). Each component approaches its goal by up to 0.01f. The Triton kernel uses rounded square root and division with fused multiply-add disabled.

Starting from f3279, all **963 float32 components** through f3600 matched JP WASM bit for bit, including the approach to first contact. The sequential check feeds predicted normals back into each step with recorded positions and contacts. A second check verifies each transition independently in the batched kernel. The reference peak was 0.554345.

`screen(initial, controls)` accepts CUDA float32 tensors. Each state row contains pivot-relative XYZ, velocity XYZ, normal XYZ and contact. Each time-major control row contains world-space stick X/Z and mode (0 walk, 1 slide, 2 dive impulse, 3 rollout impulse). Results append peak grounded tilt and airborne frames to the final state. Acceleration, sliding, impulses, gravity and the moving square footprint are approximations. The model omits lava, other surfaces, full platform displacement and action legality. Verify candidate motion in WASM.

The RTX 4080 averaged **0.026 ms** per warm batch of 16,387 × 96 frames over 100 calls with resident tensors. This excludes compilation, input generation, transfers and WASM. The benchmark checks walking, sliding, dives, rolls, landing and edge departure.

## Reproduce from venturi/

```bash
export BITFS_JP_MOVIE=/workspaces/sm64-combined/sm64-AI-binds/venturi/runs/bitfs_0xa/seeds/bitfs-osc-final-jp.m64
export CARGO_TARGET_DIR=/workspaces/sm64-combined/sm64-AI-binds/venturi/target_wt
export CARGO_PROFILE_DEV_DEBUG=0 CARGO_PROFILE_TEST_DEBUG=0 RUSTC_WRAPPER= CARGO_BUILD_RUSTC_WRAPPER=
cargo test --workspace bitfs_pyramid -- --nocapture
cargo test --workspace
/workspaces/sm64-combined/sm64-AI-binds/backbone/.venv/bin/python tools/gpu_matrix/bitfs_pyramid_gpu_screen.py --verify "$BITFS_JP_MOVIE"
```

With the fixture enabled, 8 targeted tests passed. The workspace passed 918 tests with 13 ignored and zero failures. No search or sidecar is needed.
