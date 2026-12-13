# v143 GA cooling and Thompson sampling

Tested against base `1373a57` on an NVIDIA GeForce RTX 4080. All TCP tests used private loopback ports. No live search or service restart was performed.

## Directive cooling

The existing stage and run counters already credit added and improved cells on merge. A directive retains its floors and avoids dead throttling while `added + improved >= tried > 0` in its current context. Only actual tries count toward yield. Completion draws and cross-stage priors are unchanged. The reported BitFS sample of 103 cells in 26 tries (3.96 per try) qualifies.

Two GA tests passed. At zero completions, 4 cells per try and exactly 1 improvement per try retained the 0.55 frontier floor at weight 10 for every try count from 8 through 101. Zero yield and one cell short of the threshold preserved the original behavior across counts 1 through 101, losing the frontier floor at 8, throttling at 20 and losing the explicit floor at 25.

## Session recovery

Op 1 advertises `op10_need_full`. An unknown non-reset Op 10 request returns the 12-byte little-endian tuple `(0xffffffff, 0, 0)` for handler microseconds, pick count and eligible count. The check runs under the session lock before allocation or scoring. Legacy clients see zero picks. New clients send full snapshots to older servers until upgraded, increasing transfer and packing cost.

The private GPU test filled four sessions and inserted a fifth. The evicted delta returned zero picks. A reset and subsequent incremental request each reported 255 eligible cells and 64 picks, with **0 wrong IDs out of 128**. The Rust loopback test verified automatic retry with the same seed, both archive rows and only the eligible ID returned. A second test bounded retries and checked legacy behavior. RPC failure invalidates the drained sync state for the next refill.

## Timing and verification

`thompson:` retains cumulative fields and appends interval means since the last log, e.g. `op10_recent=2calls handler=600us rpc_recent=700us`. Idle intervals report `op10_recent=0calls`. A successful recovery counts as one refill, including both RPCs and the final scoring handler. The interval test excluded a prior 17 ms handler. Direct `diagnose_run` checks preserved the latest active and idle lines. This checkout has no `tools/test_diagnose*.py`.

| Benchmark in ms | v142 median | v143 median | v143 p95 |
|---|---:|---:|---:|
| Steady handler, 100k rows, 65,536 window, 618 lanes, 1,072 dirty | 0.656 | 0.649 | 0.657 |
| Simulated traffic, 145 refills, idle | 0.719 | 0.720 | 0.744 |
| Simulated traffic, 145 refills, 12 Op 9 threads | 0.748 | 0.732 | 0.977 |
| Loopback RTT, 50k rows, 441 dirty, 400 samples, idle | 0.650 | 0.670 | 0.694 |
| Loopback RTT, same workload with Op 9 | 0.638 | 0.631 | 0.735 |

Both `bench_op10.py` and `bench_op10_rpc.py` passed against an archived copy of the base sidecar. Loopback handler medians were 0.590 ms idle and 0.542 ms under load. The first simulated refill took 10.31 ms idle and 17.71 ms under load.

| Suite | Passed | Ignored | Failed |
|---|---:|---:|---:|
| `cargo test --locked -p venturi --lib` | 270 | 15 | 0 |
| `cargo test --locked -p obrrt-objectives` | 415 | 2 | 0 |
| `engine/tools/test_op10.py` | 29 | 0 | 0 |
| `tools/gpu_matrix/test_sidecar_and_jsonl.py` | 3 | 0 | 0 |
