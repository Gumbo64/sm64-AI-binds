# v141 Thompson sampling

**Use `--ts-arrivals` after the wrapper separator to opt in.** Plain `--ts-frontier` keeps v140 scoring. The sidecar improvements apply to both. Loaded loopback mean fell below 1.5 ms in both trials. Live throughput, goal quality and coverage still need paired searches. No search or production sidecar connection was made here.

## What the live runs show

Data come from the main checkout's `venturi/runs/*/search.log`, `cmd.txt` and `run/cells.jsonl`. Meadow uses the final summaries from `ab_v140_meadow_v139` and `ab_v140_meadow_v140`, both five minutes, six workers, seed 160.

| Meadow | Trial best | Rollouts | Frames | fps | Frames/rollout | GA expansions | Replacements/Mf |
|---|---:|---:|---:|---:|---:|---:|---:|
| v139 | 101884 | 13773 | 19602592 | 65059 | 1423 | 2405 | 925.7 |
| v140 | 101878 | 9523 | 17520454 | 58174 | 1840 | 2181 | 872.5 |

The six-frame trial difference has no Frame-0 verification here. Improvement percentages rose from 38/42/53/66 to 40/43/59/67 by visit bucket and from 27 to 31 in Q4. GPU-arm improvement stayed at 37%. Both runs spent 95% of frames on GA, whose share of rollouts rose from 17.5% to 22.9%. Frames per rollout grew 29.3% while fps fell 10.6%, together explaining the 30.9% rollout drop. Total measured pack plus RPC **fell** from 149 × (462 + 2684) µs = 0.469 s to 109 × (525 + 3331) µs = 0.420 s over 301 s. Op 10 cannot explain that loss. Neither the reason for the fps change nor a cost bias specific to SLMeadowHarvest is identifiable from these aggregates.

| ABC log sample | Q1 / Q2 / Q3 / Q4 credited draws | Q3+4 | Calls | Dirty | Pack / handler / RPC µs |
|---|---|---:|---:|---:|---|
| abc_trials_0xa_v5 final | 67759 / 27396 / 392 / 121 | 0.536% | 1119 | 232 | 63 / 2450 / 5590 |
| abc_trials_0xa_v7 line 122 | 6442 / 7135 / 58 / 0 | 0.425% | 160 | 441 | 71 / 4369 / 8170 |
| v7 later snapshot | 61979 / 51271 / 992 / 0 | 0.868% | 1343 | 150 | 47 / 2403 / 5509 |

`Search::count` bins the source's movie frame across **all arms**. The lower bound is max(trial start, speed start). The upper bound is the trial cap, else speed end when set, else start + 1000. Unsolved ABC therefore uses 0–249, 250–499, 500–749 and 750+. This diagnostic never ranks cells. The Trials group held 49,172 of 49,173 cells in the report just before line 122. Ascent lenses do not create separate stage quotas.

Saved v5 rows by bucket were **29559 / 18274 / 50 / 1**. Only 0.107% lay in Q3+4. The 52,813-row v7 snapshot had **34127 / 17993 / 693 / 0**, max frame 642. Its newest 1,024 rows had 398 / 495 / 131 / 0. These snapshots include cells that can fail selection filters and cannot reconstruct historical eligibility. Zero Q4 draws need no selector explanation when Q4 is empty. The actionable risk is that global top-k and the squared lane race offer no floor for new lanes with little reward history.

## RPC diagnosis and fix

Rust uses a thread-local persistent socket. Both endpoints already set TCP_NODELAY. The coordinator refills synchronously every 64 picks per mode, with no shared client refill mutex. Prefetch would complicate dirty deltas and window invalidation for little measured Meadow benefit. The server had one thread per connection, one GPU lock across Ops 8–10 and device-wide waits in 8/9. Op 9 also reconstructed pads in a Python/NumPy frame loop **outside** the lock. Holding that work in the interpreter still produced large tails after stream isolation.

Op 10 now has its own lock and high-priority CUDA stream. Ops 8/9 wait on their own current stream. One spawned CPU worker runs the unchanged pad loop for TCP clients. This adds startup and IPC cost and can queue concurrent Op 9 requests. Op 10 still waits for the picks copy. Triton fuses visit masks and quota reductions, with stable 102400-row initial storage and batched dirty uploads. Framing, the 40-byte header, 32-byte rows and v140 gain tag are unchanged.

RTX 4080, two trials, ms, first / second. Separate sidecar processes ran sequentially on ephemeral loopback ports. Each used 50k cells, 33 lanes, 441 dirty rows, 64 picks, 20 warmups and 400 timed requests. A second persistent socket continuously requested Op 9 at 65536 × 64, top 8. The benchmark checks identical Op 9 outputs excluding timing. The ablation forced inline reconstruction on v141.

| Server | Idle RTT mean | Loaded RTT mean | Loaded p50 | Loaded p95 | Loaded p99 | Handler mean | Residual mean |
|---|---|---|---|---|---|---|---|
| v140 | .798 / .768 | 5.124 / 4.324 | 5.805 / 1.827 | 12.859 / 11.903 | 17.159 / 14.471 | 2.964 / 2.563 | 2.160 / 1.761 |
| v141 inline | .755 / .894 | 4.791 / 2.713 | 2.785 / .723 | 12.986 / 10.247 | 18.315 / 12.572 | 2.757 / 1.239 | 2.034 / 1.475 |
| v141 | .753 / .727 | **1.007 / .801** | .712 / .705 | 2.817 / 1.189 | 4.812 / 2.502 | .697 / .649 | .310 / .153 |

Op 6 measured .022 / .021 ms mean lock plus stream entry and .218 / .201 ms host update including CUDA submission under load. Handler time includes update, graph work and synchronizing copy. Residual includes scheduling, queue, socket and framing. Live Rust RPC also includes serialization and parsing. The live 8170 µs and v4's 10171 µs (1028 calls, 3171 µs handler, 37 µs pack) are cumulative means. The ablation implicates interpreter contention but cannot partition the historical pauses. High percentiles can still exceed 1.5 ms.

## Empirical selection and tests

The opt-in gain ceiling falls from 1.4 to 1.15. Against a neutral lane this limits how much extra observed cost the bonus alone can offset from 1.96× to 1.32× before clipping. The inverse square root cost, discount, neutral batches and GPU quotas remain intact. Rust reserves one slot per 16 valid queued draws for unvisited, valid cells among the latest 1,024 archive IDs, newest first across distinct groups then lanes. It promotes existing matches and otherwise drops the lower discounted yield of two shuffled tail draws. There is no spatial or temporal target. Compaction and imports can change ID order. `reserved` counts queued promotions, `recent1024` counts actual GPU-arm selections in that range, `win_quart` counts current non-dominated window rows before other filters, and `ga_f_per_rollout` tracks GA cost.

Paired 1k–100k growth including captures gave **0.614 → 0.560 ms median**, 0.650 → 0.635 ms p95 and three captures each. These are full handler timings. The v140 rotating-lane fixture models the Rust reserve on fixed snapshots. It raised recent coverage from 3.0–3.3% to 9.3% with a small yield tradeoff.

| Groups, productive / stale frames | Frames/draw v140 → v141 | Expected improvements/Mf v139 / v140 / v141 |
|---|---|---|
| 1, 1400 / 800 | 1180.6 → 1163.2 | 122.4 / 287.2 / 280.6 |
| 4, 1400 / 800 | 1124.0 → 1116.3 | 121.6 / 264.8 / 261.5 |
| 4, 800 / 800 | 800 → 800 | 211.8 / 394.7 / 380.6 |

Passed 23 Op 10, three TCP/JSONL integration checks, 59 GPU matrix unittests and 13 additional pytest cases. Rust passed 263 with 14 ignored serially. Parallel testing initially failed the unrelated process-wide heap delta assertion in memstats.

```bash
# From venturi/
unset OSS_GPU_SIDECAR
gpu=/workspaces/sm64-combined/sm64-AI-binds/backbone/.venv/bin/python
base=$(mktemp -d)
git archive 9973926 engine/tools/venturi_gpu_sidecar.py tools/gpu_matrix | tar -x -C "$base"
old="$base/engine/tools/venturi_gpu_sidecar.py"
sed 's/if self.pad_pool is None:/if True:/' engine/tools/venturi_gpu_sidecar.py > "$base/inline.py"
"$gpu" engine/tools/test_op10.py
"$gpu" tools/gpu_matrix/test_sidecar_and_jsonl.py
"$gpu" engine/tools/bench_op10.py "$old"
"$gpu" engine/tools/bench_op10_rpc.py "$old" "$base/inline.py"
CARGO_PROFILE_DEV_DEBUG=0 CARGO_PROFILE_TEST_DEBUG=0 RUSTC_WRAPPER= CARGO_BUILD_RUSTC_WRAPPER= \
CARGO_TARGET_DIR=/workspaces/sm64-combined/sm64-AI-binds/venturi/target_wt \
RUST_TEST_THREADS=1 cargo test --locked -p venturi --lib
```

## Paired live checks after merge

Use one rebuilt binary and the new sidecar on a free alternate endpoint. Run each arm separately after preflight and atlas audit. Resolve the historical ABC stall before testing both arms on the same corrected setup. Use the v7 custom ROM/WASM directory as `ABC_DIR`. The five-minute ABC test shortens the v7 budget equally.

```bash
export OSS_GPU_SIDECAR=127.0.0.1:18141
run_thompson_arm() {
    local workload=$1 arm=$2
    local -a common extra policy
    case "$arm" in
      v139) policy=() ;;
      v140) policy=(--ts-frontier) ;;
      v141) policy=(--ts-arrivals) ;;
      *) return 2 ;;
    esac
    case "$workload" in
      meadow)
        common=(engine/atlases/star120_us.json 5 --rom us --threads 6 --rng-seed 160
          --seed runs/ds_swarm/shared_notes/seed_k42_30bags_101628.m64
          --trial-from 101628 --trial-goal coins:88@10.1)
        extra=(--guide-m64 runs/ds_swarm/shared_notes/us_v115_cf4_120star_128778_VERIFIED_WR.m64
          --guide-from 101650 --guide-to 101790 --only-kinds Coins::ShellMeadowSweep,Shell::Drive --max-save-mb 256) ;;
      abc)
        common=(engine/atlases/abc_trials_0xa.json 5 --rom us --threads 12 --rng-seed 707
          --rom-file "${ABC_DIR:?}/abc_trials.z64" --wasm-override "$ABC_DIR/sm64_headless_abc_trials.wasm"
          --load-run runs/abc_trials_0xa_v5/run --trial-from 0 --trial-goal zone:25.1 --forbid-buttons 0x8000)
        extra=(--no-auto-speed --max-save-mb 512
          --only-kinds Inverse::GoTo,Inverse::Arc,Inverse::SpeedBuild,Inverse::Wallclip,Inverse::PusherClip,Inverse::EnemyLure,Inverse::DynGeo,Inverse::RngSteer,Pause::DiveRecover,Pause::GtPhase,Pause::HolpFreeze) ;;
      *) return 2 ;;
    esac
    python3 tools/venturi_cli.py run "${common[@]}" --save-budget-mb 2000 \
      --out "runs/astra141_${workload}_${arm}" "${@:3}" -- "${extra[@]}" "${policy[@]}"
}
# Inspect each dry run. Diagnose each arm before continuing.
run_thompson_arm meadow v140 --dry-run
run_thompson_arm meadow v140
python3 tools/venturi_cli.py diagnose runs/astra141_meadow_v140
run_thompson_arm meadow v141 --dry-run
run_thompson_arm meadow v141
python3 tools/venturi_cli.py diagnose runs/astra141_meadow_v141
```

Repeat with `abc` in place of `meadow`. Stop on stalls or lens bloat. Compare against v139 for the 65k Meadow fps target. Track rollouts, GA frames per rollout, trial best, visit yield, recent share, window supply and RPC. Repeat paired seeds with fresh output names because asynchronous ordering and CUDA draws vary. Require Frame-0 first-hit verification for any movie claim.
