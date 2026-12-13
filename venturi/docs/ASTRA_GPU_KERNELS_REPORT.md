# RTX 4080 results for SL and Op 10

## SL Moneybag screen

**The WR has a tighter projected cluster. The data do not establish that RNG alone explains the 36-frame gap.** Both US replays had 29 active Moneybags at the specified start and 27 staggered five-coin pops through 88 coins. The span from first to last pop differed by 37 frames. The WR's coins actually traveled slightly farther relative to their own parents in the projection.

| US replay | Start RNG | First–last pop | GPU sweep | RMS78 | Parent RMS | Sweep length | Rank |
|---|---|---|---:|---:|---:|---:|---:|
| k=42 | 0xbce3 | 101632–101741 | 68.80 ms | 238.31 | 221.73 | 697.19 | 187 |
| WR | 0xa83d | 101653–101725 | 23.98 ms | 192.34 | 226.46 | 632.14 | 46 |

Each timed sweep includes 65,536 seeds, 135 coins per seed, scoring, sorting and copying ranks to CPU. It excludes replay, geometry preparation, CUDA initialization and parity tests. Distances are game units. RMS78 uses the 78 coins nearest the full projected centroid at age 20, extrapolating first-step velocity. Sweep length connects the centers of eight successive Z bands of those coins. These estimates omit bounces, pickup timing and shell physics.

### Exactness and limits

- Frame-0 CLI verification passed for the 101628 prefix and 101792 continuation (89 stars at 100490) and WR (120 at 127489, Grand Star at 128777). The continuation matches every prefix input. No movie was modified.
- US headless WASM from the US ROM supplied trig tables, static floors and pre-death bag origins. The first coin's vertical kick locates each burst within the observed frame RNG interval. The GPU models three draws per coin in `obj_spawn_yellow_coins`, then the dry meadow first `object_step`, including slope acceleration and yaw quantization. All 270 newborn XYZ, vertical velocity and yaw records matched bitwise, including both requested windows. Both direct per-pop table lookup and replay-relative jumps passed. All 15 draws matched the CPU RNG table for every seed at offsets 0, 1, 493 and 12000.
- **The ranking holds bag positions and intervening RNG consumption fixed.** In separate diagnostic WASM copies with only the initial seed changed, 43 of 50 predictions diverged at the first pop and seven at the second. No complete alternate cloud was verified. For known per-bag RNG values use `Meadow.direct_table()`, indexed by seed immediately before the first draw and by bag. Predicting full alternate replays requires modeling intervening game updates, including snow. No timesave is claimed.

### Top 50 under the k=42 schedule

Lower RMS78 first, hexadecimal seeds at frame 101628.

```
92fd 8a0e eb93 6d21 8591 06d7 413c b06f 978d 7a28
27b4 fb15 7f3c 9a19 36cc fc7e 9124 b5d8 a2d3 fd62
08fb 69b0 86bf ed4c 5f04 1478 28ed ea90 157b edb2
6aaf b6a4 6f6c e142 2017 a330 5ed5 ed80 236d c086
8020 57a1 3b2d 013c 7ad5 6fc6 d227 0032 ec66 52ee
```

## Op 10

Sorted lanes give contiguous groups. Consecutive unique IDs, fixed-size quota scatter and stable grouping replace the second general sort for unique IDs, host quota copy and per-group masks. One compaction remains for the exact fallback size. The blocking response copy makes the final device-wide synchronization unnecessary.

Median warm handler latency in ms for 512 picks, 50 paired iterations after 10 warmups, resident synthetic archives, no deltas or TCP. All 360 seeded reply pairs matched byte-for-byte excluding elapsed time. Separate tests covered ties, empty quotas and quota overflow. The live sidecar was untouched.

| Cells | Groups | Before | After | Speedup |
|---:|---:|---:|---:|---:|
| 20k | 1 | 1.102 | 1.060 | 1.04× |
| 20k | 2 | 1.362 | 1.345 | 1.01× |
| 20k | 32 | 1.952 | 1.060 | 1.84× |
| 150k | 1 | 1.025 | 0.973 | 1.05× |
| 150k | 2 | 1.237 | 1.164 | 1.06× |
| 150k | 32 | 1.915 | 1.080 | 1.77× |

## Reproduce from venturi

```bash
w=/workspaces/sm64-combined
replay=$w/sm64-binds/python/.venv/bin/python
gpu=$w/sm64-AI-binds/backbone/.venv/bin/python
tmp=$(mktemp -d ./astra.XXXXXX)
"$replay" tools/gpu_matrix/sl_moneybag_trace.py "$tmp/sl.json"
"$gpu" tools/gpu_matrix/sl_moneybag_gpu_screen.py "$tmp/sl.json" --check-draws --predictions "$tmp/top.json"
"$replay" tools/gpu_matrix/sl_moneybag_trace.py "$tmp/check.json" --check "$tmp/top.json"
git show d7db0e7:venturi/engine/tools/venturi_gpu_sidecar.py > "$tmp/before.py"
"$gpu" engine/tools/bench_op10.py "$tmp/before.py"
```
