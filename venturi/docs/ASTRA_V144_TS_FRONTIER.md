# v144 empirical frontier selection

## What the v8 log establishes

At 600 s the CPU run had 49,306 cells, 23 lanes, 88,111 trial selections and one seed selection. Both flags parsed correctly. In `8b930e3`, only GPU packing and refill used them. Without a client, `Search::select` delegated to `Archive::select_trial`. Before a goal there was no flat-window mix. The 0.98 frontier bias filtered by group progress and often by maximum subprogress. The lane comparator resampled both operands on each comparison. The winning lane supplied up to k cell draws with replacement, even for tiny lanes. Repeated selection of the same small pools could coexist with 92.9% unvisited cells. The recorded 53.9% is the ten largest **current visit counts** divided by window visits.

The quartiles measure source movie time. With no goal cap or speed end, Q1 covers frames 0–249 and Q4 starts at 750. RunwayEdge at 209 was in Q1. The log gives 56,981 / 30,980 / 62 / 0 counted outcomes across Q1–Q4. It omitted window occupancy on CPU, so it cannot establish how many eligible Q4 cells existed or which RunwayEdge cells were tried. Asynchronous selections and counted results differ because of stale and outstanding jobs.

The CLI targets 95% GA **frames**. GA spent 94% in 12,263 expansions while 19,166 noise and 56,610 fitted expansions added 43,923 cells. The kind filter restricts directives. Disabling automatic speed promotion leaves pellet scheduling intact. The original climb fixture uses 85% GA **batches** and scale 0.25. Its reproduced iteration 44 totals were 559 GA + 161 pellets, exactly 45 batches of 16 Rayon workers.

## Changes

- Both backends use the same 75% explore/trial dispatch and eligibility checks. CPU fallback draws once per candidate lane, alternating probabilistically between uniform coverage and discounted lane Beta draws with rarity. The discovery quota uses smoothed pre-credit improvement rates with a 15–85% range. Within a lane, up to 32 distinct cells compete on 65% posterior sample and 35% mean. Arrivals can select the newest eligible unvisited cell in the lane tail.
- With arrivals enabled, unguided GA can revisit newly admitted successful endpoints separately from pellets. A bounded pool of 64 uses cell Thompson draws divided by one plus prior follow-ups, with at most four follow-ups each. No time, position, motion model or atlas-specific ordering enters the new scores. CPU telemetry now prints window occupancy.
- Op 10 already used two independent score draws, visit quotas, pooled posteriors and observed costs. At 23 active lanes and k=64 it takes 32 global picks, one per lane and nine more global picks. Rust arrival promotion now displaces redundant lane draws first. The Python handler and graph pool are unchanged. CPU and GPU share policy and dispatch, with different sampling implementations and no promise of identical random sequences.

## Checks

The synthetic archive has 49,000 plain cells, 294 cells across 21 other signatures and 12 rare cells placed at frame 800. These are fixed-snapshot draws, not a replay of v8. CPU selected Q4 on 184/4,096 draws (4.49%). In the mixed plain lane, 1,660/2,048 picks were fresh (81.05%) using v8's observed 36% fresh vs 8% heavily visited improvement rates and the two intermediate buckets. Reversing yield favored revisits.

| Power-on run | v0 picks | v16+ picks | Top ten | Q4 picks | Milestone |
|---|---:|---:|---:|---:|---|
| v8 async, 600 s | 5,148 | 55,719 | 53.9% | 0 | RunwayEdge 209 |
| v144 one worker, 358 iterations | 143 | 32 | 38.0% | 1 | Ascent05 452 |
| v144 12 workers, 200 synchronous batches | 789 | 616 | 39.9% | 26 | RunwayEdge 201 |
| v144 12 workers, async diagnostic stopped at 2,400 rollouts plus drain | 896 | 368 | 29.9% | 0 | Stair1 141 |

The short checks have different budgets. The async archive had **zero** Q4 cells at stop. It did not reproduce the single-worker climb. The selector fix does not establish a 12-worker solve, a uniform temporal distribution or a timesave.

- `cargo test --locked -p obrrt-objectives -p venturi --lib` passed 416 + 272 tests, with 2 + 15 ignored.
- `cargo test --locked -p venturi --test abc_climb` passed all 11 with the ABC ROM, WASM and optional reference.
- `cargo test --locked -p venturi --test abc_frontier` passed with the ROM and WASM. Seed 1, no guide, default 95% frame budget, scale 1.5 and per-objective budgets. Ascent05 arrived at iteration 61. Its 452 inputs replayed from power-on with zero A presses. The first Q4 expansion came at iteration 358.
- `pytest -qs tools/test_gpu_sidecar.py` passed in process on RTX 4080. All 200 warm batches covered 23 lanes, with 89.52% fresh and 3.67% Q4. One graph capture survived session switches. With 1,024 dirty rows, handler median/p95 was 706/720 µs in isolation and 795/3,489 µs during concurrent CPU testing. This excludes Rust packing, transport and queue promotion. Under load the measured p95 exceeded 1 ms. No live service access.
