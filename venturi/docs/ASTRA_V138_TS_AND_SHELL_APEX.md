# v138 growing archives and shell jump timing

Base `5c4fe2a`. Offline tests on an RTX 4080 and one US WASM seed. No search, sidecar connection, RAM edit or timesave claim.

## Op 10

The v137 meadow log ends at 141 calls averaging 10,949 µs. The offline handler reproduces the graph churn at a lower absolute latency. These numbers measure handler wall time through the returned bytes, excluding TCP and request construction.

| Growing archive | Median | p95 |
|---|---:|---:|
| Base handler | 1.534 ms | 2.077 ms |
| v138, same benchmark | 0.565 ms | 0.675 ms |
| v138, unit test | 0.579 ms | 0.687 ms |

The reset installs 1,000 cells. All 198 subsequent requests are timed, including capture calls. Each appends 500 cells and revisits 64 old cells, rotates the three modes, and requests 64 picks. Stages enter progressively up to 16 at 100,000 cells. A separate cProfile run counted 199 calls each to `nonzero`, `_unique2` and Python `_sample_cells` on base. v138 made zero calls to the first two and six to the sampler, one warmup and one capture per mode.

Cell IDs index padded rows directly. The host interns dirty lane hashes incrementally and updates lane counts using the unique dirty IDs from Rust. The GPU masks inactive rows out of both visit budgets, evidence and winners. Empty lanes sort last and empty stages have zero probability. Padding spreads zero contributions across lanes to avoid contention. Guide progress has no scoring weight. The wire format is unchanged.

Initial capacities are 131,072 cells, 4,096 lanes and 64 stages. Crossing a capacity doubles storage as needed and invalidates captures. Window changes and shrinkage refresh membership. Graphs depend on mode, returned count and lane quota. Scoring padded rows costs more on some static workloads. Across nine 150k cases v138 medians were 0.482–0.803 ms, versus 0.420–0.979 ms on base.

All 13 GPU checks passed, including the original 11. Across modes, cold fresh share was 91.5–91.6% and loaded visited share was 70.6–70.9%. The tests cover progress neutrality, graph identity after growth, retired lanes, shrink/regrowth and a capacity crossing. Live search yield and live latency remain unmeasured.

## Shell jump

US `mario.c` launches the shell at `42 + forwardVel / 4`, halved for squish or deep quicksand. The controller reads current vertical velocity. In unobstructed flight Mario advances before gravity, so held rise over t frames is `t(v − 2(t − 1))`. Releasing above 20 moves at full velocity that frame and quarters the next velocity in `mario_step.c`.

In `moneybag.inc.c` and `obj_behaviors.c`, a 40 launch loses 3 before each move. Its first maximum is +247 at frame 13. Consecutive positions of the same awake slot supply the latest step. The remaining rise is `t(v − 1.5(t + 1))` at `t = max(0, ceil(v/3) − 1)`. The overlay compares discrete release times at that frame, aiming Mario's feet 50 units below the bag to align hitbox centres. It caps forward and lateral closing times at the remaining ascent. Stick limits, changes of target and collisions can prevent exact alignment. Without a rising track the controller uses current height.

| k=42, 150 frames | Pops | Coins | Max flat-ground speed error |
|---|---:|---:|---:|
| Base | 25 | 40 | 0.000 u/f over 30 frames |
| v138 | 25 | 38 | 0.000 u/f over 29 frames |
| v138 Full stick band | 12 | 30 | 0.000 u/f over 18 frames |

On the first hop A stayed down through frame 13 instead of 11. At frame 20 Mario reached y=1366 against a bag apex of 1424. At frame 22 the trace counted 20 bags in reach versus zero on base. Pops at 24, 25 and 26 closed the early gap. Later gaps consumed that gain and the final coin count fell by two. Extending A control outside the contact disc scored 23 pops and was discarded.

## Reproduction

Run from `venturi/` with the project backbone Python and the isolated worktree Cargo settings in AGENTS.md.

- `python engine/tools/test_op10.py`
- `python engine/tools/bench_op10.py [trusted-base-sidecar.py]`
- `cargo test -p obrrt-objectives` passed 355/355. No objective warnings. Cargo emitted a future-incompatibility warning for the existing Wasmer dependency `proc-macro-error2 2.0.1`.
- `SHELL_TRACE=1 cargo test -p venturi --lib live_wasm_sl_shell_brake_axis -- --ignored --nocapture` passed with the shared US ROM and k=42 seed.
