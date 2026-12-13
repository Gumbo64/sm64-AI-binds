# SL shell cadence and TTC random decisions

## Evidence and limits

The [earlier SL report](ASTRA_GPU_KERNELS_REPORT.md) records 27 bursts in
72 frames for WR and 109 for k=42. The 37-frame difference concerns the span
between bursts 1 and 27. The projected **coin** cloud in that report cannot
establish initial **bag** spacing. The isolated checkout lacked the three
movies and US ROM. Initial spacing, turn costs, directive involvement and
live WASM parity remain unmeasured here. No search or timesave is reported.

## SL

`sl_pop_cadence_diff.py` validates the prefix and pairs bursts by ordinal.
Each burst requires five newborn coins with a common parent in the previous
frame. JSON includes each frame's bag slots and XYZ/action, shell position,
turn, approximate turn radius, camera mode, RNG and reconstructed old target.
Compare initial horizontal RMS and mean neighbours within 274 units, then
sort `diff` by `extra` and inspect path length, absolute yaw change and
`coin_bias_frames` in those gaps. This last count measures an available
choice of two or more forward bags while the old score prefers a coin.
Only a directive-selection log could establish what drove the inputs.

Two issues were reproducible in code. Loose coins inherited nearby bags'
density score, and moving four bags outside the steering radius could end a
sweep. SL now considers passes up to 900 units through at least two awake
bags before density scoring, through 90 coins. It ranks estimated hits per
distance including a turn cost, using half the existing pickup diameter as
the lateral and vertical tolerance. This straight-line heuristic omits future
hops. ETA counts awake bags across the loaded pool to avoid credit for leaving
range. Despawns and action changes can still affect that proxy.

## TTC

Random speed is **2**, stopped is **3**. The [pendulum](https://github.com/n64decomp/sm64/blob/master/src/game/behaviors/ttc_pendulum.inc.c)
starts at 13 and can select 42 at zero velocity. The even delay gate consumes
an extra draw. The [cog](https://github.com/n64decomp/sm64/blob/master/src/game/behaviors/ttc_cog.inc.c)
chooses a signed target on reaching its old target. The [rotating solid](https://github.com/n64decomp/sm64/blob/master/src/game/behaviors/ttc_rotating_solid.inc.c)
chooses its next dwell after completing a turn.

The screen ranks one decision per family under fixed draw offsets. It
prefers 42, shorter delay, then proximity to configurable cog target and
solid dwell (defaults 0 and 125). These are timing preferences. They do
not predict a landing, visit duration or which seeds are reachable.
The trace tool discovers random entries by level transition, uses 12
same-frame diagnostic probes to locate stable draws, and retains the original
and eight separate entry probes for comparison. The screen exits nonzero
on disagreement. Other RNG consumers can shift the offsets across seeds.
Full alternate-seed simulation and live validation remain open.

### Tests and timing

- `cargo test -p obrrt-objectives` passed 324 tests, including the competing
  18-coin cluster, four-bag pass, cleanup, turn and range regressions.
- Both Python GPU tests passed. All 65,536 RNG transitions and sorted rows
  agreed with the tensor RNG and scalar decision checks at synthetic offsets
  1023, 0, 511. Synthetic calibration accepted a stable draw and rejected
  inconsistent probes. SL spacing and cumulative gap arithmetic passed a
  smoke check.
- RTX 4080 warm median 0.52 ms, maximum 1.54 ms over ten runs after two
  warmups on those offsets. Timing includes GPU jumps, evaluation, sorting
  and transfer of all rows to CPU. It excludes setup, replay, calibration,
  parity checks and JSON output.

### Reproduce from venturi

Stage the US ROM and three named inputs locally. Use the SM64 interpreter
for replay and the backbone interpreter for GPU work.

```bash
w=/workspaces/sm64-combined
replay=$w/sm64-binds/python/.venv/bin/python
gpu=$w/sm64-AI-binds/backbone/.venv/bin/python
tools=tools/gpu_matrix
"$gpu" -B "$tools/test_ttc_random_gpu_screen.py"
"$gpu" -B "$tools/ttc_random_gpu_screen.py" --offsets 1023 0 511
"$replay" -B "$tools/sl_pop_cadence_diff.py" . sl.json
"$replay" -B "$tools/ttc_random_trace.py" baserom.us.z64 \
    us_v115_cf4_120star_128778_VERIFIED_WR.m64 ttc-traces
for trace in ttc-traces/ttc-*.json; do
    "$gpu" -B "$tools/ttc_random_gpu_screen.py" --trace "$trace"
done
```
