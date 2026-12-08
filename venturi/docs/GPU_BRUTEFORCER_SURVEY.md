# SM64 Bruteforcer, High-FPS Engine & GPU Acceleration Survey

Comprehensive technical survey of Super Mario 64 (SM64) brute forcers, headless/decomp engines, CUDA/GPU physics ports, our repository's neural GPU sidecar (`atlas_gpu_bench.rs` / `venturi_gpu_sidecar.py`), and our generalized **`(State Hash × Target Star) -> (frames, end_hash)` GPU-Accelerated Matrix + Exact DP Combinatorial Optimizer** (`tools/gpu_matrix/`).

---

## 1. Taxonomy of SM64 Bruteforcers & High-FPS Engines

Across the SM64 TAS and research ecosystem, brute forcers span **six distinct architectural tiers** trading off **simulation fidelity** against **throughput (frames per second, FPS)**:

| Tier | Representative Tools / Projects | Authors / Ecosystem | Execution Backend | Typical State Size | Typical Throughput | Primary Use Cases |
|---|---|---|---|---|---|---|
| **T1. Emulator + Lua/RAM Scripting** | `Mupen64-RR-Lua`, `SM64LuaRedux`, `MKDasher/SM64Lua`, `MikeXander/SM64Scripts`, `STROOP` (`SM64-TAS-ABC/STROOP`), BizHawk Lua | MKDasher, pannenkoek2012, FramePerfection, MikeXander, SM64-TAS-ABC | Full N64 R4300i emulator + savestate rollback | 4–16 MB full RDRAM savestate | **100 – 2,000 fps** | Manual TAS verification, ghost overlay, micro-angle search (1–15f), RNG observation, exact console/Mupen verification |
| **T2. Decomp Headless Libraries & WASM** | **`Wafel`** (`branpk/wafel`), **`libsm64`** (`libsm64` / `MeltyPlayer/libsm64-sharp`), **`sm64-bruteforce-gui`** (`tjk113/sm64-bruteforce-gui`), **our `sm64-binds` WASM (`wasmtime`)** + **`venturi` (`atlas_search`)** | branpk, Bad Boot, tjk113, Gumbo64, our `obrrt-v2` team | Native compiled SM64 C decomp (`.so`/`.dll`) or AOT-compiled WASM (`wasmtime`), no RSP/RDP video/audio | 2–8 MB raw linear memory (14.8 KB LZ4 page-diff packed in `venturi/store.rs`) | **15k – 60k fps/core** (**100k – 500k fps** multi-core; ~133k–250k fps on 2–4T `venturi`) | Bidirectional timeline scrubbing, simulated annealing (`sm64-bruteforce-gui`), full-course RRT/GA/Scattershot (`venturi`), 100c & 120★ route discovery with bit-exact ROM parity |
| **T3. Multi-Instance Scattershot (CPU Decomp)** | **SM64 Scattershot** (Krithalith / Bad Boot Python/C++ Wafel/libsm64 runners), Alexpalix1 / Kieran / bloopiero / Dackage / TylerKehne IL & 120★ micro-bruteforcers | Krithalith, Alexpalix1, Kieran, bloopiero, Dackage, TylerKehne | Stripped headless SM64 decomp C/C++/Rust instances; dirty-page or partial-RAM memcpy rollback; coarse-to-fine ("low-res -> high-res") spatial hashing | 4 KB – 128 KB (Mario + active objects + surface nodes) | **100k – 10M fps** (multi-core CPU cluster / stripped decomp) | Blind macro-skip discovery (**Carpetless / "Orthogonal Jones"** in RR, SSL pyramid skips, DDD/BitDW/TTC micro-optimizations), TTC `TTC_SPEED_RANDOM` 90-State-Hash matrix searches (`RitC`/`PatP`/`TJoMB`/`100c`/`SoTT`) |
| **T4. Stripped Custom C++/SIMD Physics Ports** | Standalone C++/Rust ports of SM64 Mario + collision + specific level objects (e.g., HSWK, PU/Parallel Universe, 1-2/firsty wall-kick, bully/pendulum, `decomp-permuter`-adjacent SIMD loops) | pannenkoek2012, TylerKehne, SpudY2K, AnthonyC4, SM64 ABC community | Hand-ported SM64 C physics subset (`mario_step.c`, `surface_collision.c`, 1–3 dynamic objects), AVX2/AVX-512 SoA vectorization, zero OS/emulator overhead | **64 – 512 bytes** per simulated timeline | **10M – 500M fps** (8–16 CPU cores with AVX2/AVX-512) | 0xA / ABC challenges, PU/HSWK setup sweeps, BitFS/LLL/DDD platform tilt & sub-pixel sweeps, ledgegrab / ceiling-clip boundary searches |
| **T5. GPU Compute Physics & RNG Kernels (CUDA / Triton / Vulkan)** | **`SpudY2K/sm64-platform-max-tilt-brute-forcer`**, **`TheLonelyPoire/CudaBruteForcerRebuild`** (BitFS platform max-tilt CUDA), **our `tools/gpu_matrix/gpu_kernels.py`** (RTX 4080 Triton kernels), Courtyard plaque GPU search | SpudY2K, AnthonyC4, TheLonelyPoire, our `gpu_matrix` | CUDA / Triton / Vulkan compute shaders; 100% register-resident SoA state; zero VRAM savestates; warp-aligned branch-minimal loops | **32 – 128 bytes** (entirely in GPU registers!) | **1B – 100B+ fps** (**25.97B obj-fps** & **99.81B Mario-fps** measured on our RTX 4080!) | Exhaustive 65,536-seed `gRandomSeed16` / TTC mechanism screening, BitFS platform normal/upwarp sweeps, 100k–1M parallel short-horizon scattershot screening -> top-K WASM/libsm64 exact verification |
| **T6. GPU Neural Policy / Quasimetric Sidecars** | **Our `engine/src/bin/atlas_gpu_bench.rs` + `backbone/venturi_gpu_sidecar.py`** (`ExploreGoalCVAE`, `WRChunkCVAEv2`, `TiedWorldCRL`) | Our `obrrt-v2` / `backbone` repo | Dynamic micro-batched PyTorch CUDA TCP sidecar (`127.0.0.1:18099`) proposing 16-frame action chunks & scoring quasimetric `d*(s,g)` for Rust `venturi` CPU workers | 192 B (`ExploreRec`) / 228 B (`WrRec`) / 10,076 B (`WorldCRL`) | **3.6k – 121k emu fps** (bounded by CPU WASM verification + TCP RTT) | Long-horizon exploration & speedup seed injection (`SeedSource`) when blind pink-noise/brute-force cannot bridge 3D navigation gaps |

---

## 2. Deep-Dive on Notable SM64 Bruteforcers & Community Milestones

### 2.1 Krithalith's **Scattershot** & **Wafel (`branpk/wafel`)**
- **Origin & Core Insight**: Traditional Mupen64 Lua bruteforcers ran at ~200–1,000 fps because every rollback copied megabytes of N64 RDRAM and re-executed MIPS emulation + audio/video stubs. **Wafel** (`branpk/wafel`) eliminated the N64 emulator completely by compiling SM64 decomp into a native library (`libsm64`/DLL) with programmatic state save/restore and Python/Rust bindings.
- **Scattershot's Two-Resolution Method**:
  - *Low-Resolution Blind Exploration*: Instead of searching a strict exponential tree of frame-by-frame inputs, Scattershot buckets Mario's state space (`(pos_bucket, vel/action_bucket)`) and fires randomized/pink-noise bursts from frontier cells ("empirical machine gun"). Because spatial state-space volume grows polynomially in a level sector rather than exponentially in frames, it discovered completely non-human geometry routes — most famously **Carpetless ("Orthogonal Jones")** in Rainbow Ride, plus multi-frame saves in SSL (*Shining Atop the Pyramid*), DDD, and 100-coin routes.
  - *High-Resolution Refinement*: Once a macro-corridor is found, Scattershot tightens spatial buckets and perturbs individual frame inputs to shave 1–12+ frames on wall-kicks, ledgegrabs, and slide-kicks.
- **GUI & Scripting Ecosystem**: `tjk113/sm64-bruteforce-gui` wraps Wafel with simulated annealing + custom Python fitness predicates exporting `.bruteforced.m64`; `MikeXander/SM64Scripts` provides Wafel-based TTC RNG bruteforcers and camera/input perturbation loops.

### 2.2 CUDA Physics Bruteforcers (**BitFS Platform Max-Tilt** — `SpudY2K`, `AnthonyC4`, `TheLonelyPoire`)
- **Problem**: In *Bowser in the Fire Sea* (BitFS), tilting the floating pyramid platform to an exact normal vector compatible with an upwarp or PU/HSWK entry requires searching millions of `(pos_x, pos_z, angle, frame_offset)` combinations.
- **Architecture (`SpudY2K/sm64-platform-max-tilt-brute-forcer`, `TheLonelyPoire/CudaBruteForcerRebuild`)**:
  - Extracts *only* the tilting platform's normal-update math (`bhv_tilting_inverted_pyramid_loop` + `mtxf_align_terrain_normal` + Mario footing geometry) into a self-contained CUDA C++ kernel.
  - Zero full-game object pool, zero audio/graphics, zero heap allocation inside the kernel: every CUDA thread tests one coordinate/input trajectory completely inside registers and writes out only hits satisfying the upwarp normal predicate.
  - Hits are then replayed in Mupen64 / Wafel / STROOP for bit-exact N64 verification.

### 2.3 The **TTC `TTC_SPEED_RANDOM` State-Hash Matrix Strategy** (Board `#73`, Alexpalix1 / Kieran / bloopiero / 120★ TAS Workflow)
- **Problem**: Entering Tick Tock Clock at 6 o'clock (`TTC_SPEED_RANDOM`, `gTTCSpeedSetting == 2`) is vastly faster than `STOPPED`/`SLOW` because cogs, pendulums, elevators, moving bars, and pit blocks can align favorably — *if* you have the right entry `(gRandomSeed16, TTC moving-object state)`. However, optimizing 5+ TTC stars sequentially (`RitC`, `PatP`, `TJoMB`, `100c`, `SoTT`) against a single fixed upstream RNG seed is brittle and suboptimal because:
  1. Changing a hub frame or earlier star changes `gRandomSeed16`, invalidating downstream TTC RNG (1,189 RNG ticks in `V101 TTC 100c+S6` alone; `0/5` survival on a 1-frame shift in `docs/JP120_VISIT_MATRIX.md`).
  2. Different star orders land on **overlapping** `(gRandomSeed16, TTC obj state)` configurations!
- **Three-Stage Combinatorial Architecture**:
  1. **Harvest & Deduplicate by `State Hash`**: Collect reachable entry `(RNG, object state)` snapshots across hub waits/dust manipulations and star-order transitions, collapsing duplicates into a compact bank (e.g., **90 unique `State Hash`es**).
  2. **Matrix Fill at 1–10M+ fps**: Distribute short-horizon (175–310f) scattershot searches over `(start_hash, target_star)` to populate the matrix `(start_hash, target) -> (frames, end_hash)`.
  3. **Exact Start/End + Star-Order Combinatorial Optimization**: Solve for the globally optimal `(star_order, start_hash_i -> target_i -> end_hash_i)` chain minimizing total visit + hub-bridge frames.

### 2.4 Our Own Repository: `atlas_gpu_bench.rs` + `venturi_gpu_sidecar.py` + `venturi/store.rs`
Inspecting `engine/src/bin/atlas_gpu_bench.rs`, `backbone/venturi_gpu_sidecar.py`, `runs/gpu_bench_summary.json`, and `engine/src/store.rs` reveals critical engineering lessons:

1. **Neural GPU Sidecar Bottleneck (Measured in `runs/gpu_bench_summary.json`)**:
   - **`neural-pellet` mode** (calling GPU `ExploreGoalCVAE` on every 16f pellet): `4,717 – 6,307 fps` (`24,799` GPU TCP calls -> `188.7s` GPU + `237.0s` RTT for 400k frames!) — **15–20× slower than CPU `venturi`** because per-pellet TCP round-trips + neural inference overwhelm WASM stepping!
   - **`venturi-gpu-cvae` mode** (injecting neural chunks *only* as Gen-0 `SeedSource` seeds, keeping CPU GA + pink noise hot): **`115,138 – 121,289 fps`** (on par with pure CPU `venturi`'s `93k–127k fps`!), while `venturi-gpu` on `BitS` saved `76f` (`seed 302`) vs `90f` pure `venturi`.
   - **Key takeaway**: Calling a GPU over TCP for tiny 16-frame neural queries cannot reach 1M–100M fps; to get **100×–10,000× GPU speedups**, the GPU must run **batched stateless/SoA physics & RNG rollouts directly in compute kernels** (hundreds of thousands of trajectories per kernel launch, amortizing PCIe transfer to <0.5 ms!), and send *only* the top-K hits back to exact WASM/libsm64 for bit-exact verification!
2. **Savestate Footprint (`engine/src/store.rs`, updated with `#77` optimizations)**:
   - Full WASM savestate = **7.74 MB**; `store.rs`'s 4 KB XOR page-diff + LZ4 + zero-alloc `Packer::pack_game` / `Packer::restore_into` (landed in `#77`) slashes restore latency `7.5–8.5×` (`3.4–5.0 ms -> 0.46–0.59 ms`) and drops RSS `4.3–9.1×` (`4,277 MB -> 468–992 MB`, hitting **`124.2k fps`** on 2 threads with `OSS_SAVE_BUDGET_MB=256`).
   - Even with 4 KB page-diffing, restoring into a 7.74 MB linear memory limits WASM rollback + step to **~33k–62k fps/core**. By contrast, a GPU minimal-state kernel uses **64 bytes/agent** (**120,000× smaller** than 7.74 MB, **230× smaller** than 14.8 KB) living 100% in GPU registers!
   - Also note `venturi`'s `#77` observation fits `#73` directly: 90 TTC `State Hash` entry snapshots share 1 zone reference in **<10 MB L3-resident RAM**!

---

## 3. Core Architectural Techniques Behind 1M – 100B+ FPS

| Technique | Naive Emulator / Full WASM | High-FPS CPU / GPU Bruteforcer | Speedup Factor |
|---|---|---|---|
| **1. Minimal / Stripped State Structs** | 7.7 MB WASM linear memory (stack + heap + gfx/audio buffers) | **64–256 B** struct (`pos`, `vel`, `fv`, `yaw`, `act`, `timers`, `rng`, `gt`, active obj subset) | **30,000× – 120,000× less state bandwidth** |
| **2. Two-Tier Surrogate -> Exact Verify** | Run full ROM/WASM on every dead-end trajectory | Screen **10⁵–10⁶** trajectories in stripped GPU/SIMD physics or exact RNG/object kernel -> verify top **10–100** candidates in exact `sm64_binds` WASM / `libsm64` | **100× – 10,000× effective search throughput** |
| **3. Structure-of-Arrays (SoA) & Register Residency** | Array-of-Structs (`Vec<MarioState>`), cache misses & uncoalesced GPU loads | SoA lanes (`x[i], y[i], z[i], ...`), 100% in AVX-512 YMM/ZMM or CUDA/Triton registers for the entire 180–310f rollout (zero per-frame VRAM traffic!) | **10× – 50× memory bandwidth win** |
| **4. Warp-Aligned Branch Minimization** | Giant `switch(m->action)` state machines causing GPU warp divergence | Predicated `tl.where` arithmetic, grouped action cohorts (ground/air/jump/wall-kick), per-thread Xorshift32 input generation (zero input-buffer reads) | **4× – 16× warp utilization** |
| **5. Exact SM64 PRNG Table Precomputation** | Re-running full object pool to discover reachable `gRandomSeed16` values | Exact 16-bit LFSR (`random_u16`, period **65,114**) precomputed into a **128 KB LUT** (`RNG_NEXT`, `RNG_INDEX`, `RNG_FROM_INDEX`) fitting in L1/L2 cache + 10-instruction branchless GPU `_sm64_rng_step_dev` | **O(1) RNG distance & 25B+ ticks/sec on GPU** |
| **6. Canonical `StateHash` Deduplication** | Re-searching identical `(RNG, GT mod P, obj_sig)` entry states across `6! = 720` star orders | Hash `(level, area, act, ttc_speed, rng_seed, gt % P, moving_obj_sig)` -> search each `(start_hash, target)` cell **once** and stitch via exact bitmask DP | **5× – 100× combinatorial reduction** |

---

## 4. Generalizing TTC's `(State Hash × Target)` Matrix to ALL 10 Coupled SM64 Courses

Using our empirical 109-visit 2-axis audit (`docs/JP120_VISIT_MATRIX.md`) and reroutability analysis (`docs/JP120_REROUTABILITY.md`), **every** RNG- or `gGlobalTimer`-coupled course batch in SM64 maps cleanly onto our generalized `CourseCouplingProfile` (`tools/gpu_matrix/state_hash.py`):

| Course | Level ID | Coupled Visits in `7310M` | Coupling Mode | Canonical `StateHash` Fields | Intra-Course Star Prereqs | Legal `100c` Companion Pairings (Strict `100c`-First) |
|---|---:|---|---|---|---|---|
| **TTC** | 14 | `V101..V105` (5 Extreme RNG) | `ttc_random` | `ttc_speed`, `gRandomSeed16`, TTC 6-mech `obj_sig` | None (all 6 freely reorder!) | `S6` (Reds), `S5` (Thwomp), `S4` (Bars), `S3` (Hand) |
| **LLL** | 22 | `V048..V052` (5 pure GT) + `V053` | `gt_phase` | `gGlobalTimer % 360`, LLL platform `obj_sig` | None (all 6 freely reorder!) | `S5` (Volcano), **`S3` (8 Reds — dodges JP shell wall-bonk!)**, `S6`, `S1` |
| **BBH** | 4 | `V024` (pure GT), `V026` (pure RNG), `V027` | `rng_and_gt` | `gRandomSeed16`, `gGlobalTimer % 256`, Boo/plat `obj_sig` | **`S1 -> S2..S6`** | `S2` (MGR), **`S4` (8 Reds)**, `S3`, `S5` |
| **WF** | 24 | `V014` (`100c+S4`, RNG+GT) | `rng_and_gt` | `gRandomSeed16`, `gGlobalTimer % 180`, Thwomp/plat `obj_sig` | **`S1 -> S2`** (raises tower) | `S4`, **`S6` (Wall-blast, proven 41s)**, `S2`, `S3` |
| **HMC** | 7 | `V041` (`100c+S2`, RNG+GT) | `rng_and_gt` | `gRandomSeed16`, `gGlobalTimer % 240`, Rock/Dorrie `obj_sig` | None | `S2`, **`S1` (Dorrie — proven JP PASS)**, `S4`, `S5` |
| **JRB** | 12 | `V062` (`100c+S4`, RNG+GT) | `rng_and_gt` | `gRandomSeed16`, `gGlobalTimer % 256`, Clam/Eel `obj_sig` | **`S1 -> S2, S4, S6`** (raises ship) | `S4`, **`S6` (Jet Stream)**, `S2`, `S3` |
| **SSL** | 8 | `V057` (`100c+S6`, pure RNG) | `rng_only` | `gRandomSeed16`, Pokey/FlyGuy `obj_sig` | None | `S6` (Pyramid), `S3`, `S5` (Reds), `S4` |
| **SL** | 10 | `V081` (`100c+S5`, RNG), `V082` (GT) | `rng_and_gt` | `gRandomSeed16`, `gGlobalTimer % 180`, Moneybag/Bully `obj_sig` | None | `S5`, **`S6` (Igloo 38c — no Moneybag dupe!)**, `S2`, `S3` |
| **WDW** | 11 | `V091` (`100c+S5`, RNG), `V087` (GT) | `rng_and_gt` | `gRandomSeed16`, `gGlobalTimer % 240`, entry Y water height | None | `S5` (Downtown Reds), `S6`, `S3`, `S4` |
| **RR** | 15 | `V094` (`100c+S6`, pure RNG) | `rng_only` | `gRandomSeed16`, FlyGuy/Lakitu/Carpet `obj_sig` | None | `S6`, **`S3` (Maze 8 Reds + 20hb Blue Switch)**, `S2`, `S5` |

### Exact Bitmask DP + Hub-Bridge Combinatorial Solver (`tools/gpu_matrix/dp_stitcher.py`)
Given a deduplicated matrix $M[(h_{\text{start}}, t)] = (f, h_{\text{end}})$ and GPU-computed hub-bridge matrix $B[h_{\text{end}}, h_{\text{next}}]$ (accounting for `gGlobalTimer` cycle wait and `gRandomSeed16` hub-dust reachability on the 65,114 cycle), we solve:
$$\text{DP}[S, h_{\text{end}}] = \min_{\substack{t:\; \text{gain}(t) \subseteq S,\; \text{prereqs}(t) \subseteq S \setminus \text{gain}(t) \\ (h_{\text{start}}, t) \to (f, h_{\text{end}})}} \Big( \min_{h_{\text{prev}}} \big(\text{DP}[S \setminus \text{gain}(t), h_{\text{prev}}] + B[h_{\text{prev}}, h_{\text{start}}]\big) + f \Big)$$
- **Automatic `100c` Companion Optimization**: Putting multiple competing 2-star targets (e.g. `100c+S2` *and* `100c+S3` in BBH, or `100c+S6` *and* `100c+S5` in TTC) into the same matrix lets the DP automatically pick the globally fastest companion pairing + star order + start/end `StateHash` chain in **<5 ms**!

---

## 5. Measured Hardware Benchmarks & End-to-End Verification (`tools/gpu_matrix/demo_e2e.py`)

Measured on this machine (**NVIDIA GeForce RTX 4080 16 GB**, CUDA 12.8 / Triton 3.6.0 + **AMD Ryzen 7 7800X3D**, budget `<= 4` CPU cores, raw JSON in `tools/gpu_matrix/bench_results.json`, total wall time **8.76 s**):

### 5.1 GPU vs CPU Throughput Benchmark

| Workload / Backend | State Size | Hardware | Total Frames | Elapsed | Throughput (FPS) | Speedup vs CPU / WASM |
|---|---:|---|---:|---:|---:|---:|
| **GPU Triton `random_u16` + 6-Mech TTC** (`gpu_rng_ttc_screen`) | ~80 B (regs) | RTX 4080 | 20,316,160 (65,536 × 310f) | **0.76 ms** | **26,725.56 M fps (26.73B)** | **735.7×** vs NumPy CPU |
| **CPU NumPy Vectorized TTC + RNG** | ~80 B (SoA) | Ryzen 7800X3D | 1,269,760 (4,096 × 310f) | 34.95 ms | 36.33 M fps | 1.0× baseline |
| **GPU Triton 64B SoA Mario Scattershot** (`gpu_mario_scattershot`) | **64 B** (regs) | RTX 4080 | 47,185,920 (262,144 × 180f) | **0.44 ms** | **106,708.88 M fps (106.71B)** | **2,425.2×** vs NumPy / **1,017,452×** vs 4T WASM |
| **CPU NumPy Vectorized 64B Mario** | 64 B (SoA) | Ryzen 7800X3D | 1,474,560 (8,192 × 180f) | 33.51 ms | 44.00 M fps | 1.0× baseline |
| **Exact `sm64_binds` WASM (1 core)** | 7.74 MB | Ryzen 7800X3D | 6,000 | 179.2 ms | **33.48 k fps** | Full ROM bit-exact |
| **Exact `sm64_binds` WASM (4 cores, `spawn`)** | 4 × 7.74 MB | Ryzen 7800X3D | 24,000 | 228.8 ms | **104.88 k fps** | Full ROM bit-exact (3.13× scaling) |
| **Rust `venturi` (`atlas_search`, `#77` opt, 2T)** | 14.8 KB LZ4 | Ryzen 7800X3D | — | — | **105.5k – 124.2k fps** | Full ROM bit-exact + archive |

- **Bit-Exact GPU PRNG Verification**: Triton GPU `_sm64_rng_step_dev` matched SM64's `random_u16()` C reference across **all 65,536 seeds with `0` mismatches**, and matched live `sm64_binds` WASM `gRandomSeed16` cycle membership (`RNG_CYCLE_LEN = 65,114`).

### 5.2 End-to-End Generalized Matrix + Exact DP Verification

1. **Slice A — Real JP `LLL` `gGlobalTimer` 5-Star Batch (`V048..V052` from `tools/jp_port/chain/v047..v052.m64`)**:
   - Extracted all 5 live JP LLL visits (`S3 569f`, `S6 642f`, `S4 370f`, `S1 569f`, `S2 686f`) from `chain/v047..v052.m64` and swept shifted `gGlobalTimer` entry phases (`56` attempts -> `32` unique `StateHash`es, **`1.75×` dedup overlap**).
   - Exact JP WASM matrix evaluation (`6/51` verified across GT shifts) empirically confirmed `#76`'s `Pure_GT` finding: `7310M`'s LLL star slices are 1-frame-tight on `gGlobalTimer`, so `ExactMatrixDP` recovered the zero-extra-wait **`3,816f`** chain (`2,836f` visit + `980f` = 4×245f hub re-entry) in 43 DP states!
2. **Slice B — Generalized `#73` `TTC_SPEED_RANDOM` 90-State-Hash × 5-Target GPU Matrix**:
   - RTX 4080 screened **all 65,536 `gRandomSeed16` seeds in `0.76 ms` (`26.87B obj-fps`)** to pick the top **90 canonical `(RNG, TTC obj state)` `StateHash`es** (`2.48×` cross-order overlap across `223` raw hub entries).
   - Populated all **450 cells** (`90 × 5` targets: `RitC`, `PatP`, `TJoMB`, `100c+S6`, `SoTT`; `438` distinct exit hashes) and solved the global combinatorial optimum in **`211.6 ms`** (`9,457` DP states):
     - Fixed `7310M` order `['100c+S6', 'TJoMB', 'RitC', 'PatP', 'SoTT']`: `1,164f` (`1,150f` visit + `2f` init + `12f` hub bridge).
     - **Exact DP Global Optimum `['SoTT', '100c+S6', 'TJoMB', 'PatP', 'RitC']`**: **`1,162f`** (`1,149f` visit + `7f` init + `6f` hub bridge — cutting hub-bridge waste in half!).
3. **Exactness Unit Test (`BBH` Prereqs + `100c` Companion Selection)**:
   - Verified `ExactMatrixDP` enforces `BBH:S1 -> S2..S6` and automatically picks between competing `100c+S2` vs `100c+S3` targets, matching exhaustive brute-force permutation search (**`732f == 732f`**).

---

## 6. Concrete Rust / GPU Integration Recommendations for `@venturi-engine`

Based on our inspection of `engine/src/store.rs`, `engine/src/bin/atlas_gpu_bench.rs`, `backbone/venturi_gpu_sidecar.py`, and our measured RTX 4080 Triton kernel results:

1. **Expose Canonical `StateHash` in `venturi` (`obrrt_core::St` + `archive.rs`)**:
   - Add a lightweight 64-bit `state_hash(level, area, act, ttc_speed, rng_seed, gt % P, obj_sig)` helper reading directly from `SM64Game` memory alongside `read_state()`.
   - Enables **cross-visit / cross-order deduplication** of RNG/GT-coupled entry cells in `venturi` without storing duplicate 14.8 KB savestates for phase-equivalent states.
2. **Short-Horizon Batch Matrix Mode in `atlas_search` (`--matrix-seeds <dir>`)**:
   - Currently `atlas_search` starts from one `--seed` `.m64`. Adding a multi-seed batch flag (loading $N$ deduplicated `StateHash` `.m64`/`.sav` entry snapshots against one course atlas, with a short horizon cap e.g. `400f` and recording `(start_hash, star_collected, frames, end_hash)` to JSONL) turns `venturi`'s proven 130k–250k fps Rust engine into a **generalized `(StateHash × Target)` matrix filler** for all 10 coupled courses!
   - Ties directly into `@venturi-engine`'s `#72` savestate optimization: in short-horizon matrix mode (`<= 350f`), all cells share a single per-area reference (`Packer` ref 0) and shallow ancestor-replay depth (`<= 30f`), slashing RAM by >80%.
3. **Replace Per-Pellet Neural TCP Calls with Batched GPU Compute Screening**:
   - `runs/gpu_bench_summary.json` shows per-pellet TCP (`neural-pellet`) drops throughput to **4.7k–6.3k fps** (237s RTT for 400k frames), whereas our Triton compute kernels on the **same RTX 4080** achieve **25.97B obj-fps** (`TTC_SPEED_RANDOM` 6-mechanism + exact RNG) and **99.81B Mario-fps** (64-byte SoA kinematic scattershot) in **<0.8 ms per launch**!
   - Note from `#76` (US Control-Group Cross-Verification): `V081 SL 100c` is also **`Both_RNG_and_GT`** (joining `V041 HMC`, `V053 LLL`, `V062 JRB`), while `V014 WF 100c` and all 5 `TTC` visits (`V101..V105`) are **`Pure_RNG`** on US — our `CourseCouplingProfile` registry already captures all 10 coupled courses cleanly!
   - **Recommended hybrid pipeline** (zero `Cargo.toml` CUDA dependency needed!):
     - Add two lightweight ops to `backbone/venturi_gpu_sidecar.py` (or call `tools/gpu_matrix/gpu_kernels.py` via the same binary TCP protocol):
       - **`Op 8 GPU_RNG_SCREEN`**: Given `(course_id, seeds[N], horizon)`, screen 65,536 RNG/GT seeds in **0.76 ms** on RTX 4080 (`26.73B obj-fps`) and return top-K favorable `(seed, obj_sig, star_scores)` for `venturi` to verify & expand.
       - **`Op 9 GPU_MARIO_SCATTERSHOT`**: Given `(start_pos, start_vel, goal_pos, platform_aabb_list)`, fire 262k 64-byte SoA kinematic trajectories in **0.44 ms** on RTX 4080 (`106.71B Mario-fps`) and return top-K seed trajectories as `SeedSource` candidates into `venturi` GA (matching `atlas_gpu_bench.rs`'s existing `SeedSource` trait!).
4. **Native Rust `libsm64` / Stripped Snapshot Fast-Path (Medium-Term 5–10× CPU Boost)**:
   - Right now `sm64_binds` runs SM64 inside `wasmtime` (`33.5k fps` 1-core / `104.9k fps` 4-core Python; `~52–62k fps/core` Rust `#77`) with 7.74 MB linear memory. Compiling a native `cdylib` (`sm64_native`) or dirty-page-tracked small RAM window (only `.bss`/object pool/Mario struct = ~192 KB) directly into `venturi` would push single-node 4–8T CPU exact verification from **~200k fps -> 1M–3M fps**, matching top community scattershot runners while retaining 100% bit-exact ROM parity.
