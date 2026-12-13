# v139 cost-aware Thompson sampling

Op 10 now uses simulated frames per expansion to adjust cell, lane and stage draws. On an RTX 4080 the growing-archive handler measured **0.603 ms median**. In four synthetic layouts, expected improvements per million frames increased by 45–99%. Live search yield remains unmeasured.

## Motivation

The final counters from the two k42 Meadow c88 six-thread search logs show the tradeoff. The GPU improvement percentage covers GPU selections. The remaining columns cover the entire run.

| Run under `runs/ds_swarm/` | GPU imp | Rollouts | Simulated frames | Frames/rollout | Replaced/Mframe |
|---|---:|---:|---:|---:|---:|
| `us_v132_eb_gpu_ts_ab_k42_meadow_c88_6t` | 25% | 37,994 | 29,342,198 | 772 | 1,222.2 |
| `us_v138_shellapex_ab_k42_meadow_c88_6t` | 37% | 17,048 | 28,215,376 | 1,655 | 869.8 |

## Estimator and scoring

Rust records positive simulated frame counts per source cell, including failed and stale expansions. A GA expansion contributes its full simulation bill once. Independent propagation work has no selector credit and stays separate. The first 16 observations form a sample mean. Subsequent observations have weight 1/16. The vector costs eight bytes per allocated cell slot when GPU selection is enabled. Rebuilding the archive clears it. Loaded visits carry no invented cost observations.

The header stays at 40 bytes and each dirty delta at 32 bytes. The flags word retains eligibility and off-route in bits 0 and 1. Bits 2–6 hold effective sample count (0–16), bits 7–30 hold rounded mean frames saturated at 16,777,215, and bit 31 stays clear. Legacy clients supply zero observations. The v138 handler ignores the new bits. The legacy progress word is zero. Frame position only filters the eligible window in Op 10. There is no distance or progress term (`p_e = 0`).

The GPU pools effective counts and estimated spend (count × mean) over active rows alongside the original reward evidence. Lane and stage estimates each include four observations at the active global mean. Each cell includes three observations at its lane estimate. Fresh cells therefore inherit observed lane costs. Without observations the multiplier is one. Reward posteriors, off-route bonuses and fresh/revisit quotas retain v138 semantics, including partial credit for discovery.

The multiplier is `clamp(sqrt(global_mean / estimated_cost), 0.5, 2)`. It applies to the blended cell draws and to lane and stage scores before squaring. The upper bound keeps packed signed lane keys safe even with the 0.25 bonus. One in eight batches in expectation uses the original cost-neutral ranking. CUDA graph replay redraws that choice. This preserves opportunities for expensive breakthroughs without guaranteeing a minimum allocation to any particular cell.

## Synthetic throughput

Each arm has 4,096 cells with 16 visits. A improves with probability 0.50 at 1,600 frames and B with probability 0.35 at 500 frames. Each condition draws 96 batches of 64 picks from fixed posteriors. For A share `p`, expected improvements/Mframe are `1e6 × (0.50p + 0.35(1−p)) / (1600p + 500(1−p))`. The control sends no cost evidence to the same handler. This estimates binary improvement throughput. A live expansion can replace multiple cells.

| Layout | A share control | A share v139 | Control imp/Mframe | v139 imp/Mframe |
|---|---:|---:|---:|---:|
| One lane | 100.0% | 12.5% | 312.5 | 578.4 |
| 128 mixed lanes | 99.9% | 7.3% | 312.7 | 622.1 |
| Separate lanes | 83.2% | 26.6% | 335.4 | 491.8 |
| Separate stages | 81.4% | 26.6% | 338.3 | 491.9 |

All 13 existing GPU tests and five new tests passed. Additional checks cover cost reversal on a captured graph, active lane inheritance, equal costs and expensive high-yield cells beating cheap low-yield cells. Cold fresh share was 91.4–91.6% and loaded visited share was 70.6–71.4% across modes. Rust library tests passed 257 with 14 ignored, including two new estimator and packing tests among the passes.

## Offline latency

Handler wall time excludes TCP and request construction. After a 1,000-cell reset each of 198 timed calls adds 500 cells and updates 64 old cells with measured-cost fixtures. Modes rotate, with 64 picks per request. Capture calls are included.

| RTX 4080 growing archive | Median | p95 |
|---|---:|---:|
| Base bd686fe in paired benchmark | 0.557 ms | 0.628 ms |
| v139 in paired benchmark | 0.603 ms | 0.727 ms |
| v139 in unit suite | 0.597 ms | 0.665 ms |

The median met the 0.7 ms target. Tail latency varied with host load. Four additional v139 runs measured 0.615–0.653 ms median and 0.717–0.778 ms p95. An earlier benchmark exceeded the 1 ms p95 guard at 1.138 ms. The final paired benchmark passed all guards. Across nine static 150k cases, medians ranged from 0.487–0.818 ms on base and 0.545–0.856 ms on v139.

## Reproduction from venturi/

```bash
GPU_PY=/workspaces/sm64-combined/sm64-AI-binds/backbone/.venv/bin/python
baseline=$(mktemp --suffix=.py)
git show bd686fe:venturi/engine/tools/venturi_gpu_sidecar.py > "$baseline"
"$GPU_PY" engine/tools/test_op10.py
"$GPU_PY" engine/tools/bench_op10.py "$baseline"
unset OSS_GPU_SIDECAR
RUSTC_WRAPPER= CARGO_BUILD_RUSTC_WRAPPER= \
CARGO_TARGET_DIR=/workspaces/sm64-combined/sm64-AI-binds/venturi/target_wt \
CARGO_PROFILE_DEV_DEBUG=0 CARGO_PROFILE_TEST_DEBUG=0 cargo test --locked -p venturi --lib
```

No live sidecar connection, search, RAM edit or timesave claim.
