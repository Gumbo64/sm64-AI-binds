# US SL snow and Moneybag screening

**50/50 changed seeds matched clean WASM through frame 101741.** Starting from
the k42 state at 101628, all 6,470 newborn coins matched by frame and by
the bits of XYZ, vertical velocity and yaw. The baseline added 135 matches.
All 51 timelines also matched every end RNG and the SHA-256 of the ordered
particle XYZ history (65 slots per frame, including inactive slots).

| Seed at 101628 | Pops | Projected RMS78 | Rank |
|---|---:|---:|---:|
| 0x6886 | 26 | 189.48 | 1 |
| 0x0efb | 26 | 195.14 | 2 |
| 0xe0f4 | 26 | 195.14 | 3 |
| 0xbce3 (baseline) | 27 | 238.31 | 1,264 |

RMS78 measures the 78 closest coins to the projected centroid using the
first tick's horizontal velocity out to age 20. Pop counts vary from 18 to
29. The projection ignores bounces, pickup timing and route feasibility.
All changed seeds are diagnostic RAM edits. No movie or timesave is claimed.

## What changed

The fixed schedule in Astra's report failed because non-snow calls, burst
offsets, bag positions and pop frames also change. For example, seed 1
uses 44 object calls at 101630 versus 42 on the baseline. A disposable
US WASM copy now counts non-snow calls and records parent XYZ and offsets
at the first draw of each burst. It also supplies cylinder positions and
active counts. No observed coin values enter the screen. Frame-end RNG
is reserved for validation. The collector checks the US code section hash.

The Triton kernel assigns one warp per seed. A prefix sum of dead flakes
locates each particle's draws. A lookup table follows the actual RNG graph
including off-cycle seeds. The GPU advances from each prior frame boundary
to the current burst, then runs the existing first-tick meadow physics.
Clean checks use an uninstrumented module restored from the same snapshot.

- Both input movies passed US Frame-0 CLI verification at 89 stars,
  first hit 100490. The continuation contains the complete prefix.
- Scalar and GPU XYZ and RNG matched all 628 + 113 transitions from
  101000 through 101628 and 101741. The timer for count growth is the
  pre-increment value. Normal snow had no trailing RNG calls here.
- Both scalar Python and Triton matched all 7,405,568 WASM end RNGs
  across 65,536 seeds × 113 frames.
- RTX 4080 warm runs took 4.1–7.8 ms for snow and 30–44 ms including coin
  physics, ranking and copying ranks. These exclude compilation and setup.
  **Each new input window still requires a WASM pass per seed.** Collecting
  the schedules took 128 s with ten workers before switching worker startup
  to spawn. The GPU timings apply to cached schedules.

## Reproduce from venturi

Use a fresh local output directory. The two environments have different dependencies.

```bash
w=/workspaces/sm64-combined/sm64-binds/python/.venv/bin/python
g=/workspaces/sm64-combined/sm64-AI-binds/backbone/.venv/bin/python
d=tools/gpu_matrix
t=$(mktemp -d "$PWD/snow.XXXXXXXX")
export TMPDIR="$t" TRITON_CACHE_DIR="$t/triton" CUDA_CACHE_PATH="$t/cuda" PYTHONDONTWRITEBYTECODE=1
"$g" "$d/test_snow_rng.py"
"$w" "$d/sl_snow_trace.py" "$t/ref.json"
"$w" "$d/sl_snow_schedule.py" "$t/rows" --workers 10
"$g" "$d/sl_snow_moneybag_screen.py" "$t/ref.json" "$t/rows" "$t/top.json"
"$w" "$d/sl_snow_trace.py" "$t/ref.json" --check "$t/top.json"
"$w" "$d/check_snow_scalar.py" "$t/ref.json" "$t/rows"
```
