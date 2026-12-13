# v142: Op 10 handler latency (17.6 ms) and SLShell bloat (42%)

Branch `opus/v142-op10-17ms-and-slshell`, two commits on `833493e`. They merge cleanly with `master` `2e91f21`, which already has `astra/us120-inverse-overhaul`.

| Commit | What |
|---|---|
| `9f73555` | Op 10: the sidecar now keeps one CUDA graph per buffer shape, shared by all sessions and all three modes. Each refill is a single graph launch, and the standard graph is captured during sidecar warmup. Also updates the bench and adds 4 tests. |
| `a128269` | Adds an opt-in `ShellRide.silent_empty_ride` parameter and sets it on `SLShell` only. Includes a Rust test and an updated v113 test. |

No `atlas_search` was run and port `:18099` was never touched. All benchmarks ran either in-process or on private ephemeral loopback ports.

## 1. What the 17,637 µs figure actually is

`search.rs:7382` logs `gpu_ts_us / gpu_ts_calls`. That is a **cumulative mean over every refill since the run started**, not the latency of recent calls. Differencing consecutive log lines in `runs/us_k42_2stage_red6_95c/search.log` gives the real per-call cost for each interval:

| Refills | t | Per-call handler | Per-call RPC | Mean dirty | Cause |
|---|---|---:|---:|---:|---|
| 0 → 22 | 27 s | **26.3 ms** | 27.6 ms | 1293 | Cold start (see below) |
| 22 → 58 | 62–123 s | 1.1–1.4 ms | 1.3–1.8 ms | 1032–1368 | Steady state |
| 58 → 104 | 155–380 s | **2.5–220.6 ms** | 3.7–235 ms | 765–1126 | External bursts; RPC rises by the same amount |
| 104 → 145 | 416–599 s | 1.3–1.8 ms | 1.5–2.6 ms | 934–1364 | Steady state |

The run made only 145 refills in 10 minutes. That is 64 picks per refill, plus `reserve_arrivals` on top. With so few calls, a handful of slow ones dominate the mean:

* **Cold start.** The live sidecar started at 13:12:30, and this run was its first Op 10 client. On a fresh process the first Op 10 call costs 220–390 ms: Triton `_visit_blocks` loads, plus lazy cuRAND/gamma modules. In v141, every session then paid six slow calls: one eager call per mode, then one capture per mode, at 2–8 ms each. Run `_r2` reproduced this pattern on an already-warm process: its first 3 calls averaged 120 ms.
* **External bursts.** In refills 58–104 the RPC time rises exactly in step with the handler time, so the cost is not in our code path. It comes from GPU/CPU contention from other agents' work on the host. Several worktrees were building and testing at the time. Runs in the main checkout show no second sidecar client, so I can't name the source. A matmul loop in a foreign CUDA context reproduces the mechanism (§3).
* **What is not the cause:**
  * `--ts-arrivals` runs entirely in Rust (`reserve_arrivals` in `search.rs`); the sidecar never sees it.
  * `--ts-frontier` only changes the `prog` word in each row.
  * `dirty=1,072` is vectorised NumPy. The only per-row Python is about 1k dict lookups, roughly 50 µs.
  * Steady state does no re-capture and no per-lane sync.

v141 steady-state breakdown on the live-shaped stream (`win` 54–61k, 618 lanes, ~1,072 dirty):

* `_update_ts`: **0.547 ms**, which includes two pageable H2D copies, `index_copy_` and the sync.
* Graph launch: 0.018 ms.
* Graph GPU wait: 0.411 ms.
* An eager call at this shape costs 1.42 ms; a capture costs 2.53 ms.

## 2. The fix (`venturi_gpu_sidecar.py`)

1. **Shared graph pools.** Graphs and static device buffers are keyed by `(cap, lane_cap, group_cap)` and shared by every session. The mode bonus (0 / .15 / .25) is staged as a device scalar, so a single capture serves modes 0, 1 and 2. A new session, or one recreated after eviction, replays the existing graph. Pools track their owner by token, and binding a session to a pool is one async DMA from its pinned host mirror.
2. **Warmup.** `serve()` (`warmup=True`) compiles and captures the standard `(102400, 2048, 64)` graph with signature `(64, 32)` before any client connects. The warmup's stats entries are cleared afterwards.
3. **One launch, one sync per refill.** Dirty rows, the lane snapshot and the mode bonus are written into one pinned buffer and sent with a single async H2D copy. The scatter, the sampler and a pinned D2H copy all run inside the graph, followed by one `stream.synchronize()`.
   * The H2D copy is deliberately kept outside the graph. As a graph memcpy node it costs an extra GPU time slice whenever another CUDA context is busy: 5.1 ms vs 2.8 ms under a foreign matmul loop, and 0.44 vs 0.41 ms with the GPU idle.
4. **Wire format unchanged:** same 40-byte header, 32-byte rows, `<III` reply and v140 gain tag. `info()` only gains a new key, `op10_graph_pool: true`.

v142 steady-state breakdown on the same stream:

* `_update_ts`: 0.112 ms.
* Graph launch: 0.018 ms.
* Graph plus single sync: 0.430 ms.
* **Total median: 0.587 ms.**

## 3. Before → after (RTX 4080, `bench_op10.py <v141 sidecar>`)

| Scenario | v141 | v142 |
|---|---:|---:|
| **live**, fresh process, 145 refills, 6k → 98.5k cells, 618 lanes, ~1,072 dirty, 3 trial-cap rebuilds — **Rust-visible mean** | **2.336 ms** (first call 218.9 ms, 3 captures) | **0.724 ms** (first call 1.6 ms, 0 captures) |
| live, median / p95 | 0.692 / 1.861 ms | 0.711 / 0.882 ms |
| live + 12 Op 9 GA threads — mean | 2.524 ms | **0.691 ms** |
| live + 12 Op 9 threads, median / p95 / max | 0.793 / 3.145 / 221 ms | 0.665 / 0.892 / 1.78 ms |
| **steady** n=100k, `win=65,536`, 618 lanes, dirty 1,072, frontier/arrivals words — median | 0.607 ms | **0.553 ms** (p95 0.571) |
| growth 1k → 100k, median / p95 | 0.549 / 0.571 ms | 0.506 / 0.526 ms |
| foreign CUDA matmul loop (`live_repro`), mean / median | 5.02 / 2.91 ms | **2.92** / 2.90 ms |
| TCP loopback 50k cells, idle RTT mean (`bench_op10_rpc.py`) | 0.605 ms | 0.592 ms |
| TCP loopback, Op 9 saturated: RTT mean / handler mean / `total_update_ms` | 0.627 / 0.553 / 0.133 ms | 0.561 / 0.504 / 0.060 ms |

Op 9 outputs are byte-identical between the two sidecars (asserted by `bench_op10_rpc.py`). The `frontier` yield fixtures are unchanged.

What to expect live:

* Once the restarted `:18099` sidecar picks up this file, the mean that Rust logs should sit at about 0.6–0.8 ms plus whatever external contention the host is under.
* External contention still adds whatever time slice the foreign CUDA context takes. The v142 path now costs a single slice per refill.

## 4. SLShell debloat (`star120_us.json`, SLShell only)

* `diagnose` on the run reported `SLShell 41,378c / 2v`, 42% of 98,536 cells.
* `us_k42_2stage_red6_95c_r2` uses the same config and kept its `cells.jsonl`. There, SLShell held **50,335 of 114,804 `Course_SL` cells (43.8%)**:
  * **34,211** were empty-neighbourhood rides, the collapsed `(1, -1, 0)` key with no live yellow coin within 600u.
  * **16,124** were harvest-capable rides, `(1, -1, 1)`.
* Only 5,301 of the SLShell cells overlapped `SLMeadowRed6Exit`.

The change is a new `silent_empty_ride: true` parameter on `ShellRide` (`interact.rs`, default `false`), set on SLShell only:

* With it set, a ride with no live coin nearby emits nothing.
* Rides with coins nearby keep a key byte-identical to the v115 2v key.
* **Tradeoff:** silent empty rides now share their `Stage` cell with walking states, which `only_while_riding` already silences. The faster ride normally wins that cell.

Expected share: **43.8% → 14.0%** of `Course_SL` cells, counterfactual on the `_r2` archive. Applying the same 32% productive fraction to the diagnosed run gives about 13.5%.

> [!WARNING]
> The 14.0% figure is computed from an existing archive, not measured in a new search (running searches was out of scope). The margin under 15% is small, so a bounded 10-minute `venturi_cli.py run` of the same `us_k42` command, followed by `diagnose`, is the confirming step.

## 5. Verification

| Check | Result |
|---|---|
| `test_op10.py` | 27/27 OK, including 4 new v142 tests: shared graph across sessions and modes, interleaved sessions, empty window plus oversized delta, warmup |
| `tools/gpu_matrix/test_sidecar_and_jsonl.py` | ALL INTEGRATION TESTS PASSED |
| `bench_op10.py <v141>` | All assertions pass, including steady median < 1.0 ms and live mean/median < 1.0 ms with 0 and 12 Op 9 threads |
| `bench_op10_rpc.py <v141>` | Pass; Op 9 output identical |
| `atlas_audit validate star120_us.json` (worktree build) | PASS, 0 errors, 0 warnings |
| `atlas_audit tas` on `us_v135_cf4_120star_128778_nosave_FRAMES_WR.m64` | ROOT FALLTHROUGH 0f; CONTROLLABLE LOOPS 744 (0.98%); 27 DEAD / 21 FLICKER, identical to the baseline (no new dead or flickering lens). `Course_SL` 714 buckets, 4.34x |
| `cargo test --locked -p venturi --lib` | 264 passed, 0 failed, 14 ignored |
| `cargo test --locked -p objective-scattershot --lib` | 257 passed, 0 failed, 1 ignored |

Commands, run from `venturi/` (`$base` is a `git archive 833493e` copy of the sidecar and `tools/gpu_matrix`):

```bash
gpu=/workspaces/sm64-combined/sm64-AI-binds/backbone/.venv/bin/python
(cd engine/tools && "$gpu" test_op10.py && "$gpu" bench_op10.py "$base/venturi/engine/tools/venturi_gpu_sidecar.py" \
  && "$gpu" bench_op10_rpc.py "$base/venturi/engine/tools/venturi_gpu_sidecar.py")
"$gpu" tools/gpu_matrix/test_sidecar_and_jsonl.py
export CARGO_PROFILE_DEV_DEBUG=0 CARGO_PROFILE_TEST_DEBUG=0 RUSTC_WRAPPER= CARGO_BUILD_RUSTC_WRAPPER= \
  CARGO_TARGET_DIR=/workspaces/sm64-combined/sm64-AI-binds/venturi/target_wt
cargo test --locked -p venturi --lib && cargo test --locked -p objective-scattershot --lib
cargo build --release --locked -p venturi --bin atlas_audit
$CARGO_TARGET_DIR/release/atlas_audit validate --atlas engine/atlases/star120_us.json
$CARGO_TARGET_DIR/release/atlas_audit tas --atlas engine/atlases/star120_us.json \
  --m64 runs/ds_swarm/shared_notes/us_v135_cf4_120star_128778_nosave_FRAMES_WR.m64 \
  --rom ../baserom.us.z64 --max-root-frames 0 --max-loop-pct 1.0
```

## 6. Follow-ups (not in this branch)

* The `:18099` sidecar must be restarted to load v142; I did not touch it. The main checkout's binaries need `doctor --fix` after merge so that `atlas_audit` and `atlas_search` know `silent_empty_ride`. Older binaries silently ignore the parameter.
* The sidecar keeps at most 4 sessions. A 5th concurrent search silently evicts the oldest one, and when that search's next delta-only request arrives it rebuilds a mostly empty session. This was already the case in v141; v142 makes the rebuild cheap but it is still not correct. A fix needs a wire-visible "resend full archive" signal, which also requires a Rust change.
* Think about logging a windowed or median Op 10 latency alongside the cumulative mean in `search.rs`, so a few cold-start calls no longer read as a 17 ms handler.
