---
name: venturi-gpu-tooling
description: Operate, benchmark, and troubleshoot the RTX 4080 Triton GPU compute sidecar (venturi_gpu_sidecar.py on :18099), atlas_gpu_bench, and the tools/gpu_matrix/ batch screening and matrix-DP suite. Activate when accelerating SM64 RNG or kinematic screening on GPU, choosing between GPU compute and CPU WASM search, running GPU benchmarks, or debugging :18099 sidecar timeouts or throughput drops.
---

# Venturi GPU Tooling & `tools/gpu_matrix/` Playbook

Use the RTX 4080 GPU for **batched, register-resident compute screening** (`10^5–10^6` rollouts in `<1 ms`), then hand only the **top-K hits** to exact CPU WASM (`sm64_binds` / `venturi` `atlas_search`) for bit-exact ROM verification.

> **Golden Rule:** Never call a GPU over TCP on every single 16-frame rollout (`neural-pellet` mode drops throughput to `4.7k–6.3k fps` — 20× *slower* than pure CPU `venturi`). Batch `65,536`–`262,144` timelines per GPU launch (`0.44–0.76 ms`), or stay on CPU WASM!

---

## 1. Quick Decision Matrix: GPU Compute vs CPU WASM

| Task | Best Tool | Measured Throughput (RTX 4080 + Ryzen 7800X3D) | Why |
|---|---|---|---|
| Screen all `65,536` `gRandomSeed16` seeds for TTC / RNG-coupled courses | **GPU Sidecar `Op 8`** (`gpu_rng_ttc_screen`) | **`26.73B obj-fps`** (`0.76 ms` for 65,536×310f; **736×** vs NumPy) | Bit-exact 16-bit LFSR (`0/65,536` mismatches) + 6-mech TTC in GPU registers (`~80 B/lane`) |
| Coarse 3D kinematic jump/platform scattershot (`262k × 180f`) | **GPU Sidecar `Op 9`** (`gpu_mario_scattershot`) | **`106.71B Mario-fps`** (`0.44 ms`; **1,017,452×** vs 4T WASM) | `64 B/lane` SoA in registers; returns packed N64 `GamePad` seeds for `SeedSource` |
| Compute hub-bridge cost matrix `B[end_hash, next_start_hash]` | **GPU Kernel** (`gpu_hub_bridge_matrix`) | `<1 ms` for `90 × 90` pairs | Parallel exact `RNG_INDEX` distance + `gGlobalTimer` cycle wait |
| Full-ROM physics, collisions, object pool, `gFreeObjectList` clones, 100c routes | **CPU Rust `venturi` (`atlas_search`)** | **`105k–124k fps`** (2T, `14.8 KB` LZ4 page-diffs) | Full 7.74 MB N64 linear memory cannot live in GPU registers |
| Cross-ROM lockstep porting (`US 7310M -> JP`), single-visit verification | **CPU Python `jp_core.py` (`sm64_binds`)** | **`33.5k fps` (1T) / `104.9k fps` (4T `spawn`)** | Deterministic Frame-0 verification on `baserom.jp.z64` |
| Neural CVAE seed injection (`venturi-gpu-cvae`) | **`atlas_gpu_bench`** (Gen-0 `SeedSource` ONLY) | **`115k–121k fps`** (parity with CPU `venturi`) | Amortizes TCP RTT by calling GPU only on Gen-0, never per pellet |

---

## 2. Operating the Live GPU Compute Sidecar (`:18099`)

Working directory for all commands below:
```bash
cd /workspaces/sm64-combined/sm64-AI-binds/venturi
```

### 2.1 Check Sidecar Health (`Op 1 INFO` & `Op 6 STATS`)
Always check before launching a second server — a daemon is normally already listening on `127.0.0.1:18099`:
```bash
python3 -c '
import socket, struct, json
def rpc(op):
    s = socket.create_connection(("127.0.0.1", 18099), timeout=2.0)
    s.sendall(struct.pack("<II", op, 0))
    (n,) = struct.unpack("<I", s.recv(4))
    data = json.loads(s.recv(n).decode()); s.close(); return data
print("INFO:", rpc(1))
print("STATS:", rpc(6))
'
```
**Healthy output check:** `"service": "venturi_gpu_sidecar_triton"`, `"has_gpu": True`, `"device": "NVIDIA GeForce RTX 4080"`, `"rng_bit_exact_65536": True`, `"ops": [1, 6, 7, 8, 9]`.

### 2.2 Start the Sidecar (Only If `:18099` Is Not Listening)
Use the CUDA/Triton virtualenv (`backbone/.venv/bin/python`), NOT bare system `python3` (which silently falls back to `cpu_numpy_fallback`):
```bash
GPU_PY=/workspaces/sm64-combined/sm64-AI-binds/backbone/.venv/bin/python
"$GPU_PY" engine/tools/venturi_gpu_sidecar.py --host 127.0.0.1 --port 18099
# Pass --no-warmup only for quick unit tests; leave warmup ON in production so
# Triton JIT-compiles Ops 8 & 9 once at startup (<1 ms live calls thereafter).
```
> **Never kill an existing `:18099` daemon** unless you own it or it is unresponsive; other workers or Rust `SeedSource` clients may share it.

### 2.3 Binary TCP Wire Protocol (`engine/tools/venturi_gpu_sidecar.py`)
Framing: Request `<II (op, payload_len) + payload` -> Response `<I (reply_len) + reply` (`TCP_NODELAY=1`).

| Op | Name | Request Payload | Reply Payload |
|---:|---|---|---|
| `1` | `INFO` | empty (`0 B`) | UTF-8 JSON (device, `has_gpu`, `rng_bit_exact_65536`, wire spec) |
| `6` | `STATS` | empty (`0 B`) | UTF-8 JSON (per-op call counts, total frames, GPU ms) |
| `7` | `SHUTDOWN` | empty (`0 B`) | `b"OK"` (graceful stop) |
| `8` | `GPU_RNG_SCREEN` | `<IIII (course_id, horizon, top_k, n_seeds)` + `[u32; n_seeds]` (`n_seeds=0` sweeps all `65,536` seeds) | `<II (gpu_us, m_out)` + `m_out * <III5f (start_rng, end_rng, obj_sig, scores[5])` |
| `9` | `GPU_MARIO_SCATTERSHOT` | `<13f4I` (`init_pos[3], init_vel[3], goal_pos[3], floor_y, wall_lim, cam_yaw_rad, goal_radius, n_traj, horizon, top_k, seed`) | `<III (gpu_us, k_out, horizon)` + `k_out * (<fII (best_dist, best_frame, prng_seed) + pads[H])` |

Each packed pad `u32` in `Op 9` is `(button:u16 << 16) | ((sx:i8 & 0xFF) << 8) | (sy:i8 & 0xFF)` — ready to step directly in Rust `sm64_binds::GamePad` or Python `reconstruct_mario_pads()`.

---

## 3. `tools/gpu_matrix/` Suite Reference

| Script | Purpose | Copy-Paste Command |
|---|---|---|
| `tools/gpu_matrix/test_sidecar_and_jsonl.py` | Full integration smoke test: FNV-1a `StateHash` vectors + live TCP Ops `1/6/7/8/9` + `atlas_search` JSONL -> `ExactMatrixDP` | `nice -n 10 python3 tools/gpu_matrix/test_sidecar_and_jsonl.py` |
| `tools/gpu_matrix/demo_e2e.py` | GPU vs NumPy vs WASM throughput benchmark (`bench_results.json`) + LLL GT matrix + TTC 90-hash GPU matrix + BBH DP exactness proof | `nice -n 10 python3 tools/gpu_matrix/demo_e2e.py` |
| `tools/gpu_matrix/gpu_kernels.py` | Triton kernels (`gpu_rng_ttc_screen`, `gpu_mario_scattershot`, `gpu_hub_bridge_matrix`, `verify_gpu_rng_bit_exact`) with automatic NumPy CPU fallback | `python3 -c 'import sys; sys.path.insert(0,"tools"); from gpu_matrix.gpu_kernels import verify_gpu_rng_bit_exact; print(verify_gpu_rng_bit_exact())'` |
| `tools/gpu_matrix/state_hash.py` | Canonical 64-bit FNV-1a `StateHash` + `COURSE_PROFILES` for all 10 coupled courses (`TTC, LLL, BBH, WF, HMC, JRB, SSL, SL, WDW, RR`) + 128 KB `RNG_NEXT`/`RNG_INDEX` LUT (`65,114` cycle) | Imported by `matrix_runner.py`, `dp_stitcher.py`, compilers |
| `tools/gpu_matrix/matrix_runner.py` | Batched `(StateHash × Target) -> (frames, end_hash, m64)` evaluator (GPU screen -> CPU WASM verify) + `atlas_search --matrix-seeds` manifest/JSONL bridge | Imported by `demo_e2e.py` & `test_sidecar_and_jsonl.py` |
| `tools/gpu_matrix/dp_stitcher.py` | Exact bitmask DP (`ExactMatrixDP`, `MultiSolutionPortfolioDP`, `solve_from_atlas_jsonl`) | See `venturi-stitching-reordering` skill |
| `tools/gpu_matrix/build_visit_portfolio.py` | Rebuilds `visit_portfolio.json` and runs 3 `MultiSolutionPortfolioDP` verification benchmarks | `nice -n 10 python3 tools/gpu_matrix/build_visit_portfolio.py` |

### Calling Triton Kernels Directly in Python
```python
import sys, numpy as np
sys.path.insert(0, "/workspaces/sm64-combined/sm64-AI-binds/venturi/tools")
from gpu_matrix.gpu_kernels import gpu_rng_ttc_screen, gpu_mario_scattershot

# 1) Screen all 65,536 gRandomSeed16 seeds in ~0.76 ms on RTX 4080
res = gpu_rng_ttc_screen(np.arange(65536, dtype=np.int32), horizon=310)
# res["scores"]: (65536, 5) float32; res["end_rng"], res["obj_sig"]

# 2) Fire 262,144 64-byte kinematic trajectories in ~0.44 ms -> top 16 N64 pad sequences
hits = gpu_mario_scattershot(
    init_pos=(0.0, 0.0, 0.0), init_vel=(0.0, 0.0, 0.0), goal_pos=(800.0, 200.0, -400.0),
    n_trajectories=262144, horizon=180, top_k=16, seed=42,
)
```

---

## 4. Running `atlas_gpu_bench` (Rust A/B Harness)

`engine/src/bin/atlas_gpu_bench.rs` benchmarks `pure-pink`, `neural-pellet`, pure CPU `venturi`, and `venturi-gpu-cvae` (`SeedSource`) against `:18099`.

```bash
# Check binary exists (only @venturi-engine should rebuild Rust crates via cargo!)
ls -la /tmp/target-gpu-bench/release/atlas_gpu_bench venturi/target/release/atlas_gpu_bench 2>/dev/null

# 1. Measure raw TCP + GPU round-trip latency
./venturi/target/release/atlas_gpu_bench latency --addr 127.0.0.1:18099

# 2. A/B Explore comparison (pure CPU venturi vs Gen-0 GPU seed injection)
./venturi/target/release/atlas_gpu_bench explore --mode venturi --atlas engine/atlases/star16.json --frames 400000 --seed 101 --out runs/gpu_bench_tmp
./venturi/target/release/atlas_gpu_bench explore --mode venturi-gpu-cvae --addr 127.0.0.1:18099 --atlas engine/atlases/star16.json --frames 400000 --seed 101 --out runs/gpu_bench_tmp

# 3. Speedup benchmark on a window of an existing .m64
./venturi/target/release/atlas_gpu_bench speedup --mode venturi-gpu-cvae --addr 127.0.0.1:18099 --m64 runs/v6_strict16_credits_v1.m64 --from 19800 --to 22760 --frames 400000 --out runs/gpu_bench_tmp
```

> **Note:** `atlas_gpu_bench` neural modes (`venturi-gpu-cvae`, `neural-pellet`) expect `backbone/venturi_gpu_sidecar.py` (Ops 2–5 neural CVAE/WorldCRL), whereas `engine/tools/venturi_gpu_sidecar.py` serves Triton compute Ops `8` & `9`. Check `Op 1 INFO`'s `"ops"` array before launching!

---

## 5. Common Traps & Troubleshooting

| Symptom | Root Cause | Fix |
|---|---|---|
| `ConnectionRefusedError` on `:18099` | Sidecar daemon not running | Start `python3 engine/tools/venturi_gpu_sidecar.py --host 127.0.0.1 --port 18099` |
| First GPU call takes `1–3 s`, subsequent calls `<1 ms` | Triton JIT kernel compilation on first launch for a new `horizon` | Keep default warmup ON (omit `--no-warmup`) and reuse fixed horizons (`64, 180, 310`) |
| GPU mode runs at `4k–6k fps` (20× slower than CPU) | Calling GPU per 16f pellet over TCP (`neural-pellet`) | Switch to batched screening (`>= 16,384` trajectories/call) or Gen-0-only `SeedSource` |
| `HAS_GPU == False` / `cpu_numpy_fallback` | Launched with bare system `python3` instead of the CUDA/Triton venv | Use `/workspaces/sm64-combined/sm64-AI-binds/backbone/.venv/bin/python` and verify with `nvidia-smi` + `"$GPU_PY" -c 'import torch, triton; print(torch.cuda.is_available(), triton.__version__)'` |
| GPU kernel hit fails exact WASM replay | Surrogate kernel (`Op 9`) omits full level triangle mesh / object collisions | Always run top-K (`K=16..64`) through exact `sm64_binds` WASM (`jp_core.py`) or `venturi` before keeping any `.m64`! |
| High CPU contention / slow WASM verification | Launching too many Python `multiprocessing` workers | Use `nice -n 10` and cap to `1–4` CPU threads (`spawn` context for `wasmtime`, never `fork` after loading WASM!) |

---

## 6. Validation Checklist

Run this 2-command sanity check whenever modifying GPU tooling or after a host restart:
```bash
cd /workspaces/sm64-combined/sm64-AI-binds/venturi
GPU_PY=/workspaces/sm64-combined/sm64-AI-binds/backbone/.venv/bin/python
nvidia-smi --query-gpu=name,memory.used,memory.total,utilization.gpu --format=csv,noheader
nice -n 10 "$GPU_PY" tools/gpu_matrix/test_sidecar_and_jsonl.py
```
**Pass criteria:**
- `nvidia-smi` reports `NVIDIA GeForce RTX 4080` with ample free VRAM.
- `test_sidecar_and_jsonl.py` exits `0` with `rng_bit_exact_65536: True`, `0` StateHash mismatches, Ops `1/8/9/6/7` all passing, and `solve_from_atlas_jsonl` exact DP verified.

**See also:** `docs/GPU_BRUTEFORCER_SURVEY.md`, sibling skills `venturi-stitching-reordering`, `venturi-framework-intuition`, `venturi-atlas-design`, `venturi-replay-analysis`.
