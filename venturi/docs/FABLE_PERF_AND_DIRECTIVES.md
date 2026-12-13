# Fable performance and directives

Based on `master` at `a684ccc`. The changes preserve the BitFS pyramid fields, tilt lens and oscillation directive, the SL shell sweep and the existing 0xA button constraints.

## Selection

With GA learning enabled, synchronous and asynchronous workers use the atlas stage group and directive kind as context. Each decision draws one completion probability per kind from `Beta(1 + met, 1 + tried − met)`. Instances of the same kind share the draw. The existing weighted lottery applies the progress bonus, atlas weights, cooling and share floors. Archive progress can coincide with completion, so its bonus stays outside the Beta distribution.

Counts include a prior of up to 16 trials at the pooled rate of the other stages. Greater disagreement between stages reduces borrowing. The sampler uses no geometry, movement model or reachability estimate. `ga.stage_kinds` reports actual counts, borrowed trial mass (`prior_n`), mean multiplier before floors (`ctx_rate`) and throttling (`ctx_dead`).

Separately, `Platform::Board` and `Platform::Ride` seed the GA with a controller that estimates platform motion from consecutive rollout states. Its lead and jump estimates are heuristics. The simulator still evaluates the inputs under the configured button constraints.

## Release microbenchmarks

The reader classifies behavior scripts once per ROM layout and allocates for the live objects. The reference is the single-lookup reader from `a684ccc`. Each measurement is the median of seven batches of 20,000 synthetic pools with 100 active objects.

| Layout | Reference | Cached rules | Time reduction |
| --- | ---: | ---: | ---: |
| US | 4,018 ns | 2,571 ns | 36% |
| JP | 4,012 ns | 2,607 ns | 35% |

On the 357-lens JP atlas, the best of five batches of 50,000 calls across 33 synthetic states gave the following times.

| Operation | Full scan | Indexed subset |
| --- | ---: | ---: |
| `Tree::key` | 2,446.5 ns | 515.3 ns |
| `Tree::busy` | 1,645.2 ns | 3.2 ns |
| `Tree::tracks_coins` | 658.2 ns | 58.0 ns |

The key comparison uses the same key writer with all lens indices versus only busy-capable indices. Its full scan includes index indirection. The two predicate baselines use the original direct iteration. These measurements cover CPU costs only. Search throughput and route outcomes remain unmeasured.

## Verification

From `venturi/` in the isolated worktree, the workspace suite passed 946 tests with 16 ignored and zero workspace warnings. Cargo flagged future compatibility in the transitive dependency `proc-macro-error2 2.0.1`. Both ignored microbenchmarks above ran separately. The reader matched the reference across JP and US scripts with static IDs both off and on.

```bash
export CARGO_TARGET_DIR=/workspaces/sm64-combined/sm64-AI-binds/venturi/target_wt
export CARGO_PROFILE_DEV_DEBUG=0 CARGO_PROFILE_TEST_DEBUG=0 RUSTC_WRAPPER= CARGO_BUILD_RUSTC_WRAPPER=
cargo test --workspace
OBRRT_STATIC_ID=1 cargo test -p obrrt-core --lib rule_table_reader_matches_master
cargo test --release -p obrrt-core --lib bench_object_reader -- --ignored --nocapture
cargo test --release -p venturi --lib bench_lens_scans -- --ignored --nocapture
```
