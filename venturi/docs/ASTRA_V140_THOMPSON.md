# v140 · Discounted lane rewards for GPU Thompson sampling

**Opt in with `--ts-frontier` after the wrapper separator.** The default retains v139 scoring. On an RTX 4080, v140 took 0.615 ms median and three captures during archive growth. Synthetic improvements per frame rose in all three layouts. Live v140 yield remains unmeasured.

## What the logs establish

Paths below are under the main checkout's `venturi/runs/`, each ending in `search.log`. Meadow, TTC and BitFS use the final Thompson line. ABC was live, so the table fixes the sample between 341 and 346 seconds. The literal TTC and BitFS paths in the brief were absent.

* Meadow — `ds_swarm/us_v139_costaware_ab_k42_meadow_c88_6t`
* TTC — `fable_ttc/us_v137_ttc_s5_launch122_12t`, a **v137 comparison** in place of `us_ttc_s5_v1`
* BitFS — `bitfs_0xa/jp_bitfs_0xa_v6_hardcore_inverse_10m_12t`
* ABC — `abc_trials_0xa_v1`

Arm entries give draws and improvement %. Visit and temporal quartile columns give improvement % across arms. Top 10 means the ten most visited cells' share of window visits. Lane count includes lanes with positive visits. Op 10 reports cumulative calls and mean handler µs.

| Run | GPU arm | Other main arms | v0 / 1–3 / 4–15 / 16+ | Q1 / Q2 / Q3 / Q4 | Window / unvisited | Top 10 / lanes | Calls / µs / rejection |
|---|---|---|---|---|---|---|---|
| Meadow | 14012 / 37% | route 6752 / 42%, riding 3374 / 38% | 37 / 42 / 51 / 64 | 61 / 53 / 50 / 31 | 52346 / 80.5% | 2.9% / 1224 | 257 / 3309 / 2.6% |
| TTC | 53346 / 24% | route 27421 / 24% | 18 / 28 / 34 / 24 | 48 / 37 / 30 / 13 | 56771 / 27.4% | 4.9% / 81 | 834 / 2721 / 0% |
| BitFS | 25512 / 68% | route 10137 / 76% | 66 / 71 / 77 / 86 | 82 / 66 / 70 / 69 | 631690 / 97.7% | 8.1% / 191 | 400 / 3403 / 0% |
| ABC | none | trial 60797 / 0% | 8 / 7 / 2 / 0 | 0 / 1 / 1 / 0 | 166 / 0% | 33.5% / 9 | none |

* Meadow logged 15,137 v0 draws and 13,004 Q4 draws. SLMeadowHarvest reached 58,600 cells/4 values and SLShell 37,600/2. The run ended at 71,389 fps and 1,000.4 replacements/Mframe. TTC had 51,669 v0 draws and 45,189 Q4 draws, with TTCPendulumOpening at 14,776/18 and TTCAscent at 8,543/8.
* BitFS ended with 632,057 cells and `best=-` despite high replacement yield. BitFSBullyInteraction reached 54,633/5, BitFSPoles 53,315/12 and BitFSSeesawLoad 25,385/12. High local yield alone cannot establish milestone progress.
* ABC stayed below the 256-cell GPU gate. Ascent01/02 had 54/38 cells, Ascent03 was unreached, and Rng::Toggle added five cells in 37,507 tries at 341 s. The 57,328 v16+ draws rounded to 0% improvement. This flag cannot fix that CPU stall.

The logs lack lane age, per-lane cost and joint arm/visit statistics. They cannot establish cheap early-cell bias or stale v0 crowding. The concrete gap is that Rust discounts lane rewards while v139 Op 10 reconstructs yield from lifetime cell posteriors. The active selector is in `engine/src/search.rs`, with credit in `archive.rs` and GPU scoring in `engine/tools/venturi_gpu_sidecar.py`. The separate bandits under `search/src/` do not handle these refills.

## Scoring and compatibility

At each credit, Rust gives a lane 1 for an improvement or advance, 0.25 for other change and 0 otherwise. Once effective visits reach 32, it multiplies successes S and visits V by 0.985 before adding the next observation. The effective half-life is about 46 lane visits. The new multiplier is

```text
r = clamp(sqrt(2 × (S + 4) / (V + 8)), 0.6, 1.4)
gain = clamp(r × sqrt(global observed cost / estimated cost), 0.5, 2)
```

A cold lane starts at 1. Both cell draws and the lane race use this gain. Stage quotas keep v139 cost scoring. One eighth of batches in expectation bypass both multipliers. Fresh/revisit budgets stay unchanged. No coordinate, ETA, frame rank or lens value enters the multiplier. A lane can retain stale evidence while idle, and sudden reversals can lag.

The 40-byte header and 32-byte delta are unchanged. The last word is zero by default or `0x51400000 | round(16384 × r)`. Earlier sidecars ignore it. Untagged words give unit gain. Each dirty source refreshes its entire lane, including untouched fresh cells, through one extra row in the existing lane upload. The lane summary covers the archive's lane history across windows. Existing 16-bit lane IDs still limit disambiguation within a group.

Rust sorts and deduplicates dirty IDs, then fills mode queues of 64. The sidecar rebuilds membership on window changes or re-exposure, otherwise updating dirty rows. The handler timer includes host updates, capture and the synchronizing picks transfer. It excludes lock wait, Rust preparation and TCP. Comparing live means with warm offline medians cannot isolate synchronization cost. New per-refill averages report dirty rows, Rust preparation (`pack`) and serialization through response parsing (`rpc`, includes handler time). Meadow's reported handler time totaled about 0.85 s over 481.1 s.

## Offline results

Each layout uses four snapshots rotating the productive quarter of 256 lanes × 128 cells, 75% fresh. Each lane has 256 productive and 256 exhausted outcomes in opposite orders. Improvement and discovery-only probabilities are 50% and 25% while productive, 6% and 2% while exhausted. Each variant draws 48 batches × 64 per snapshot across all modes. Rates are expectations over actual picks, assuming recent regimes persist. Frontier discoveries count only productive-lane discoveries. Both rates divide by all selected frames. These fixed snapshots test recency under a known change, without closed-loop search.

| Stages | Productive / stale frames | Productive picks v139 → v140 | Frontier discoveries/Mframe | Improvements/Mframe |
|---|---|---|---|---|
| 1 | 1400 / 800 | 9.5% → 62.8% | 27.6 → 133.4 | 118.6 → 285.7 |
| 4 | 1400 / 800 | 10.3% → 52.8% | 29.8 → 118.2 | 122.0 → 261.7 |
| 4 | 800 / 800 | 25.0% → 57.2% | 78.0 → 178.8 | 212.3 → 389.7 |

Paired growth from 1k to 100k timed 198 appends of 500 rows plus 64 changes, 64 picks, rotating modes, including captures. Median/p95 were 0.601/0.753 ms on e7f7adc and 0.615/0.661 ms on v140 with three captures. The separate 150k single-group 512-pick case took 0.886 ms median.

All 22 Op 10 tests passed. The additional GPU matrix and proxy suites passed 48 unittest and 30 pytest cases, plus three integration checks including both wire variants on an ephemeral TCP port. Rust passed 259 with 14 ignored.

```bash
# From venturi/
unset OSS_GPU_SIDECAR
gpu=/workspaces/sm64-combined/sm64-AI-binds/backbone/.venv/bin/python
base=$(mktemp --suffix=.py)
git show e7f7adc:venturi/engine/tools/venturi_gpu_sidecar.py > "$base"
"$gpu" engine/tools/test_op10.py
"$gpu" engine/tools/bench_op10.py "$base"
"$gpu" tools/gpu_matrix/test_sidecar_and_jsonl.py
CARGO_PROFILE_DEV_DEBUG=0 CARGO_PROFILE_TEST_DEBUG=0 RUSTC_WRAPPER= CARGO_BUILD_RUSTC_WRAPPER= \
CARGO_TARGET_DIR=/workspaces/sm64-combined/sm64-AI-binds/venturi/target_wt \
cargo test --locked -p venturi --lib
```

## After merge · live A/B

From the main checkout's `venturi/`, use the same rebuilt binary and a free alternate endpoint for both arms. The wrapper starts the merged sidecar. Confirm `supports_frontier=true` at startup and `ts_frontier=false/true` in the respective Thompson lines. Run individually after repository preflight and atlas audit. Inspect each dry run and diagnose each result before continuing. Stop on stalls or lens bloat. BitFS is a historical stalled workload, so resolve any audit issues identically for both arms first.

```bash
export OSS_GPU_SIDECAR=127.0.0.1:18140
run_thompson_pair_arm() {
    local workload=$1 arm=$2 out="runs/astra_v140_${1}_${2}"
    local -a opts=() common=() extra=()
    case "$arm" in v139) ;; v140) opts=(--ts-frontier) ;; *) return 2 ;; esac
    case "$workload" in
      meadow)
        common=(engine/atlases/star120_us.json 8 --rom us --threads 6 --rng-seed 160
          --seed runs/ds_swarm/shared_notes/seed_k42_30bags_101628.m64
          --trial-from 101628 --trial-goal coins:88@10.1)
        extra=(--guide-m64 runs/ds_swarm/shared_notes/us_v115_cf4_120star_128778_VERIFIED_WR.m64
          --guide-from 101650 --guide-to 101790 --only-kinds Coins::ShellMeadowSweep,Shell::Drive) ;;
      bitfs)
        common=(engine/atlases/bitfs_0xa_jp.json 10 --rom jp --threads 12 --rng-seed 602
          --load-m64 runs/bitfs_0xa/v9_bully_pole_f4251_jp.m64
          --trial-from 3314 --trial-goal zone:33.1 --forbid-buttons 0x8000)
        extra=(--no-auto-speed --corridor off) ;;
      *) return 2 ;;
    esac
    python3 tools/venturi_cli.py run "${common[@]}" --save-budget-mb 2000 --out "$out" "${@:3}" \
      -- "${extra[@]}" --max-save-mb 256 "${opts[@]}"
}
# Execute separately. Repeat the dry run and diagnosis for each arm.
run_thompson_pair_arm meadow v139 --dry-run
run_thompson_pair_arm meadow v139
python3 tools/venturi_cli.py diagnose runs/astra_v140_meadow_v139
run_thompson_pair_arm meadow v140 --dry-run
run_thompson_pair_arm meadow v140
python3 tools/venturi_cli.py diagnose runs/astra_v140_meadow_v140
run_thompson_pair_arm bitfs v139 --dry-run
run_thompson_pair_arm bitfs v139
python3 tools/venturi_cli.py diagnose runs/astra_v140_bitfs_v139
run_thompson_pair_arm bitfs v140 --dry-run
run_thompson_pair_arm bitfs v140
python3 tools/venturi_cli.py diagnose runs/astra_v140_bitfs_v140
```

Compare milestone attainment, replacements/Mframe, rollouts, fps, GPU yield and refill costs. Matching the Rust seed does not fix CUDA draws or asynchronous worker ordering. Repeat with paired seeds before adopting a new default. Verify any claimed movie gain from Frame 0.
