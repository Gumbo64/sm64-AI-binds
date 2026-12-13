# BitFS tilt, 0xA movement and SL coin clouds

## Object layout

Both the JP and US ports define the following fields in `sm64-port/include/object_fields.h`. The behavior in `src/game/behaviors/tilting_inverted_pyramid.inc.c` reads and writes the named platform flag.

| Obj field | Type | Object offsets |
| --- | --- | --- |
| `pyramid_normal` | three f32 components | `0x0F4`, `0x0F8`, `0x0FC` |
| `pyramid_mario_on_platform` | i32 | `0x10C` |

The supplied `0x100` flag offset conflicts with both headers. A synthetic slot-84 test for each layout writes different values at `0x100` and `0x10C` to guard against aliasing. Other behaviors use an upright normal and a cleared flag.

## Lens configuration

These examples are opt-in. Existing atlas files are unchanged.

```json
{"kind":"BitFSPyramidTilt","params":{"max_dist":800,"slot":84}}
```

In L19A1, omit `slot` to use the nearest loaded pyramid. The default range is 800 units in 3D. Horizontal normal magnitudes below 0.05 are silent. Four magnitude tiers at 0.12 intervals and four sign quadrants yield at most 16 values.

```json
{"kind":"SLMeadowHarvest","params":{"min_coins":10,"pop_tiers":true,"cloud_tightness":true}}
```

With at least four moving yellow coins inside the meadow, mean horizontal distance from their centroid splits each harvest tier at 100 and 250 units. These are heuristic cutoffs. Cloud spread replaces the optional 60-coin split, giving at most 12 values. Omitting or disabling the option preserves existing keys. Neither lens adds a grid or references RNG seeds.

## Movement

Both GA paths pass button constraints into initial plans and reactive overlays. With A forbidden, Arc proposes B dives and rollouts, downhill Z slides and airborne redirects using current vertical speed, including lava-boost gravity. SquishCancel recognizes pyramids and track platforms and uses directional escape with legal B or Z taps. Only L19A1 allows one cumulative wedge of damage. Death, crush recovery and pancake checks remain active.

## Verification

| Suite | Passed | Failed | Ignored |
| --- | ---: | ---: | ---: |
| Targeted Rust tests | 13 | 0 | 0 |
| `cargo test` | 361 | 0 | 0 |
| `cargo test --workspace` | 913 | 0 | 13 |

A separate cleanup commit aligns stale assertions with the current 40-frame route allowance, faster-replacement credit and JP/US last-coin tiers (8/15). Workspace code emitted no warnings. Cargo reports a future-compatibility warning in Wasmer's transitive dependency `proc-macro-error2 2.0.1`. No live search or timesave verification was performed.
