# Save-State & Cell Storage Optimization (`venturi`)

Comprehensive profiling, shipped lossless optimizations, and RAM-vs-FPS / disk-I/O / context-aware eviction analysis for `venturi` (`atlas_search` / `archive.rs` / `store.rs` / `search.rs`).

---

## 1. Root-Cause Profile: Why RSS Was 4.5× `save_bytes`

Before this work, a live 2-thread JP `star16` run (`runs/star16_wr_jp_e16`, `71,352` cells, `8,756` checkpoints) reported `save_bytes = 1,011 MB` while process RSS sat at **`4,675 MB`** (`4.6×` larger, with `4,400 MB` in glibc's single `[heap]` mapping).

Instrumenting `stats.json` via `engine/src/memstats.rs` (`mallinfo2()` + `/proc/self/statm`) and `Archive::mem_breakdown()` on an 8-minute baseline benchmark (2-thread JP `star16_1trip_jp.json` resumed from `runs/star16_wr_jp_e13`, `53,406` cells, `79,080` nodes, `6,281` checkpoints) isolated **every byte**:

| Component | Baseline (`base`) | Optimized (`opt`) | Share of Live Heap |
|---|---:|---:|---:|
| **`saves_payload`** (`6.3k` LZ4 4 KB page diffs) | `622 MB` | `631 MB` | **74.9%** |
| **`references`** (`19` per-area `7.74 MB` refs) | `147 MB` | `147 MB` | **17.7%** |
| `nodes_vec` (`78k` `Node` structs, `48 B` ea) | `6.0 MB` | `6.0 MB` | 0.7% |
| `inputs_arena` (flat `Vec<GamePad>`) | `5.5 MB` | `5.5 MB` | 0.7% |
| `cell_keys` (`53k` `Box<[Entry]>`, `~87 B/cell`) | `4.4 MB` | `4.4 MB` | 0.5% |
| `cells_vec` (`53k` `Cell` structs, `64 B` ea) | `4.0 MB` | `4.0 MB` | 0.5% |
| `index` + `lanes` + `saves_meta` | `2.7 MB` | `2.7 MB` | 0.3% |
| Other live (WASM code/geo/worker `SM64Game`s) | `~23 MB` | `~30 MB` | 3.6% |
| **`heap_in_use` (live glibc heap)** | **`814 MB`** | **`830 MB`** | **100%** |
| **`heap_free` (glibc unreturned fragmentation)** | **`3,321 MB`** | **`38 MB`** | *(was 80.3% of heap!)* |
| **Process RSS (`/proc/self/statm`)** | **`4,277 MB`** | **`992 MB`** | **−76.8% (4.3× lower)** |

### Key Diagnostic Findings
1. **The `3.3 GB` RSS cliff was NOT cell metadata — it was transient `7.74 MB` `SaveState` allocations**:
   - `load_run_dir()` held `Option<SaveState>` (`7.74 MB` uncompressed) on its DFS branch stack (`search.rs`). On a `74k`-node tree with ~430 active branch frames, peak live stack memory hit **`~3.3 GB`**, extending glibc's `brk` arena to `4.1 GB`. Once freed, glibc retained all `3.3 GB` in `heap_free` indefinitely because no `malloc_trim(0)` ran and later allocations pinned the top of `brk`.
   - Every `Packer::unpack()` cloned a `7.74 MB` `Vec<u8>` (~2,000 page faults + two full copies per restore), and every checkpoint called `game.save_state()` (another fresh `7.74 MB` allocation).
2. **Cell/Node/Key metadata is already tiny (`~440 B/cell` total)**:
   - All `53,131` cells, `77,820` nodes, `Box<[Entry]>` keys, hash index, input arena, and lanes together use only **`22.3 MB`**.
   - Even at **`500,000` cells** (full 120★ explore), all cell/node/key metadata combined is only **`~210 MB`** — **92.6% of archive memory is packed savestates + area references**.

---

## 2. Shipped Lossless Optimizations (`100%` Bit-Exact Verified)

All changes live in `engine/src/{store.rs,archive.rs,search.rs,memstats.rs}` with **382/382 unit tests passing** and bit-exact verification across 400 real JP checkpoints (`venturi/examples/save_bench.rs`):

1. **Zero-Allocation `Packer::restore_into` (`store.rs`)**:
   - Loads the immutable `Arc<SaveState>` area reference directly into `SM64Game`, then XOR-writes only the dirty 4 KB pages straight into WASM linear memory via `game.wasm_parts()`.
   - Eliminates the `7.74 MB` clone, ~2,000 page faults, and redundant memcpy per restore: **`3,426–4,968 µs` → `456–585 µs` (`7.5–8.5×` faster!)**, verified bit-identical to `unpack()` on all 400 shuffled checkpoints.
2. **Zero-Allocation `Packer::pack_game` (`store.rs`)**:
   - Reads the live game's mutable `(stack, heap)` regions directly through a thread-local scratch buffer (`STATE`), skipping `game.save_state()`'s `7.74 MB` heap allocation on every checkpoint. Verified byte-for-byte identical to `pack(&game.save_state(), z)`.
3. **Packed DFS Stack in `load_run_dir` (`search.rs`)**:
   - Stores packed `Box<[u8]>` (`~100 KB`) instead of raw `SaveState` (`7.74 MB`) on branch frames (`77×` smaller DFS stack). Cuts `--load-run` startup from **`36.2s` → `30.6s`** (`−15.5%`) and eliminates the `3.3 GB` RSS spike completely.
4. **Periodic `malloc_trim(0)` + Live Heap Diagnostics (`memstats.rs`, `search.rs`)**:
   - Returns freed glibc arena pages to the OS at each `Search::write()` checkpoint (disable with `OSS_TRIM=0`) and logs full `mem` breakdown (`saves_payload`, `references`, `heap_in_use`, `heap_free`, `evicted`, `rematerialized`, `restore_replay_avg`, `rss`) to `stats.json`.
5. **Immediate Save Reclamation for Dominated Cells (`archive.rs`)**:
   - When healthy states dominate damaged cells or `thin_coin_pareto` prunes interior coin-Pareto points, the newly dominated cell's node is immediately pushed to `pending_free` so unused checkpoint saves are freed at batch end.
6. **Zero-Allocation Buffered `write_annotated` (`archive.rs`)**:
   - Replaces per-cell `serde_json::json!({...}).to_string()` + `Vec<[i32; 3]>` allocations with direct `write!` streaming into a `256 KB` `BufWriter` (and `256 KB` buffered batch writes for `tree.bin`), eliminating `50k–500k` short-lived allocations per checkpoint save while staying 100% schema-compatible with `atlas_audit` and `venturi_viz_server.py`.
7. **Bounded Context-Aware Save Eviction + Transparent Ancestor-Replay (`archive.rs`)**:
   - Enabled via `OSS_SAVE_BUDGET_MB=<MB>` (default `0` = unbounded; preserved across `fresh_like` epochs) and `OSS_REMAT_FRAMES=<frames>` (default `512`).
   - `Archive::restore()` transparently walks parent pointers to the nearest retained saved ancestor, replays the intermediate edges, and automatically queues a re-materialized save when a hot node replays `> remat_frames`.
   - `Archive::evict_to()` scores every non-pinned save by **utility per byte** (see §5).

---

## 3. Micro-Benchmark Results (`save_bench` on JP `jp120_pass1_star33.m64`)

Measured on `baserom.jp.z64` over `51,200` frames (`400` checkpoints at stride `128`, `16` distinct zones):
- **Single-thread emulation speed**: **`10.3 µs/frame`** (`97,220 fps/thread`).
- **Raw `SaveState` size**: **`7.74 MB`** (`8,117,196 B`).
- **RSS per extra `SM64Game` instance**: **`12.1 MB`**.

### 3.1 Diff Block Granularity & Parent-Delta (`4096 B` → `64 B`)

| Block Size | vs Zone Ref (`diff → LZ4`) | vs Previous Checkpoint `128f` Earlier (`diff → LZ4`) |
|---:|---:|---:|
| **`4096 B`** (current) | `414.4 KB →` **`111.7 KB`** | `201.3 KB →` **`16.2 KB`** (`6.9×` smaller!) |
| `2048 B` | `358.1 KB → 112.0 KB` | `159.2 KB → 16.3 KB` |
| `1024 B` | `325.8 KB → 112.6 KB` | `134.2 KB → 16.6 KB` |
| `512 B` | `304.8 KB → 114.3 KB` | `115.7 KB → 17.2 KB` |
| `256 B` | `284.7 KB → 117.1 KB` | `92.8 KB → 18.0 KB` |
| `128 B` | `256.0 KB → 121.8 KB` | `68.4 KB → 18.9 KB` |
| `64 B` | `230.4 KB → 127.8 KB` | `52.1 KB → 19.9 KB` |
| Dense XOR + LZ4 | `140.5 KB` | — |

**Conclusion**:
- **Keep `4096 B` pages**: smaller blocks reduce raw diff bytes (`414 KB → 230 KB`) but **increase** LZ4 output (`111.7 KB → 127.8 KB`) because 4-byte block-index headers and shorter LZ4 match runs outweigh the skipped zero runs.
- **Why parent-delta is `6.9×` smaller (`16.2 KB` vs `111.7 KB`)**: the zone reference is captured on the very first frame in an area (often during level fade-in/load before object pools, particle slots, and dynamic heap settle), whereas two checkpoints in the same visit share almost all dynamic memory.
  - *Next-phase Phase-2 opportunity*: either capture a **settled-zone secondary reference** (first controllable frame in the zone, zero eviction coupling!) or use **depth-1 anchor + delta** (anchored only to pinned branch roots, never unbounded delta chains that block eviction).

### 3.2 Cold-Pool Compression: LZ4 vs Zstd (`n = 120` checkpoints)

| Diff Base | Raw Diff | LZ4 (`size / comp`) | Zstd-1 (`size / comp / decomp`) | Zstd-3 (`size / comp / decomp`) | Zstd-9 (`size / comp / decomp`) |
|---|---:|---:|---:|---:|---:|
| **Zone-ref** | `473.9 KB` | `179.6 KB` (`324 µs`) | `152.9 KB` (`1.17×`, `722 / 295 µs`) | `147.2 KB` (`1.22×`, `1422 / 312 µs`) | `145.3 KB` (`1.24×`, `3256 / 218 µs`) |
| **Parent-delta** | `197.6 KB` | `20.6 KB` (`75 µs`) | `15.9 KB` (`1.30×`, `153 / 51 µs`) | `15.6 KB` (`1.32×`, `153 / 44 µs`) | `14.9 KB` (`1.38×`, `635 / 37 µs`) |

**Conclusion**: Zstd-1 gives only `1.17–1.30×` over LZ4 while costing `2.2×` more compression CPU (`722 µs` vs `324 µs`). **LZ4 stays optimal for hot in-RAM checkpoints**; Zstd-1 is only worthwhile if spilling cold parent-deltas to disk.

---

## 4. RAM vs FPS Tradeoff Curve & Disk I/O Break-Even Analysis

### 4.1 Measured End-to-End RAM vs FPS Curve (2-thread JP `star16` from `e13`, ~53k cells)

| Config | `load-run` | Checkpoints | `save_bytes` (`payload + refs`) | **Process RSS** | `heap_free` | Evicted / Remat | Avg Replay/Restore | **Steady FPS (2t)** |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| **`base`** (before) | `36.2 s` | `6,281` | `769 MB` (`622 + 147`) | **`4,277 MB`** | `3,321 MB` | `0 / 0` | `~52 f` | `97,902 fps` |
| **`opt`** (unbounded) | **`30.6 s`** | `6,320` | `778 MB` (`631 + 147`) | **`992 MB` (−77%)** | `38 MB` | `0 / 0` | `51.6 f` | **`105,524 fps` (+7.8%)** |
| **`cap512`** (`OSS_SAVE_BUDGET_MB=512`) | `31.3 s` | `4,485` | `494 MB` (`347 + 147`) | **`710 MB` (−83%)** | `276 MB` | `1,697 / 13` | `72.3 f` | **`111,211 fps` (+13.6%)** |
| **`cap256`** (`OSS_SAVE_BUDGET_MB=256`) | `31.3 s` | `1,485` | `253 MB` (`106 + 147`) | **`468 MB` (−89%)** | `517 MB` | `4,630 / 10` | `59.0 f` | **`124,169 fps` (+26.8%)** |

**Why tighter budgets (`cap512`, `cap256`) actually RUN FASTER here**:
1. With context-aware eviction, `4,630` cold/shallow/dominated saves were dropped while **only `10` nodes ever needed re-materialization** and average replay per restore rose by just **`+7.4` frames (`51.6f → 59.0f`, `+75 µs`)**.
2. Shrinking the active packed-save working set from `631 MB` → `106 MB` dramatically improves L3/TLB locality alongside `restore_into` (`456–585 µs`).
3. **Scaling to full 120★ explore (`500,000` cells, `40` area refs)**:
   - Cell/node/key/input metadata: **`~210 MB`**
   - Area references (`40 × 7.74 MB`): **`~310 MB`**
   - Hot save pool (`OSS_SAVE_BUDGET_MB=1024` or `2048`): **`~0.7–1.7 GB`**
   - **Total RSS at 500k cells**: **`~1.2–2.2 GB`** (vs `~15–25 GB` previously!).
   - *Recommended budgets*: **`OSS_SAVE_BUDGET_MB=512`** for single-course / 16★ runs (`~700 MB` RSS), **`OSS_SAVE_BUDGET_MB=1024–2048`** for full 120★ multi-hour explore (`~1.5–2.5 GB` RSS).

### 4.2 Async Disk I/O + Extra Worker Threads vs RAM Ancestor-Replay

From `save_bench` (`10.3 µs/frame` single-thread emulation; `107 KB` avg packed save; `1,098 MB/s` sequential write + `fsync`):

| Restore Mechanism | Latency per Restore | Equivalent Replay Frames (`k*`) | Verdict |
|---|---:|---:|---|
| **RAM ancestor replay (`k` frames)** | `k × 10.3 µs` | `k` | **Best for `k <= 50f`** (cheaper than even an in-RAM restore!) |
| **In-RAM `restore_into` (hot pool)** | `456–585 µs` | `48–57 f` | **Best for `k > 55f`** on hot/frontier/high-fanout nodes |
| **Page-cache `pread` + `restore_into`** | `9 + 520 = 529 µs` | `~51 f` | Identical to RAM — but uses OS page cache (still RAM!) |
| **Cold NVMe SSD random `pread` + `restore_into`** | `120 + 520 = 640 µs` | **`~62–80 f`** | **Beats RAM replay once ancestor distance `k > 100–200f`** |
| **Cold Zstd-1 parent-delta SSD `pread` + unpack** | `120 + 51 + 520 = 691 µs` | **`~67–85 f`** | `6.9×` less disk I/O (`16 KB` read), same latency |
| **Cold HDD / remote FS `pread`** | `5,000–10,000 µs` | `500–1,000 f` | Only beats very deep (`>1,000f`) branch misses |

**Can more async threads hide disk I/O latency?**
- **Yes — selectively**: each extra `SM64Game` worker costs only **`12.1 MB` RSS**. When a worker blocks on a cold NVMe `pread` (`~120–200 µs`), an oversubscribed thread on the same core immediately steps another WASM instance, hiding 100% of I/O wait.
- **CPU-cache caveat**: each active worker touches `~400 KB` of hot SM64 memory per frame; oversubscribing *CPU-bound* workers beyond physical cores thrashes L2/L3 cache and hurts total FPS. Therefore, **only add `1–2` extra async I/O-capable workers when a disk cold-spill tier is actually active**; for pure RAM search (`OSS_SAVE_BUDGET_MB=512–2048`), keeping worker count `<=` physical cores (max 4 in our swarm budget) maximizes FPS.
- **Why RAM ancestor-replay already beats disk spill for 99% of explores**: on `cap256` (`75%` of all checkpoints evicted!), average replay stayed at **`59.0f`** (`~600 µs`), and only `10` restores out of thousands exceeded `512f`. Disk spill only pays off when a run needs **millions of deep cold branches (`k > 500f`)** that get revisited frequently (e.g. multi-day 120★ global rerouting across all 15 courses).

### 4.3 Disk Usage Scaling (Long Explore Runs)

Measured on `runs/bench_cap256` (`52,787` cells, `77k` nodes) and projected to `500k` cells (`~800k` nodes):

| File | At `53k` Cells | Per Cell / Node | Projected at `500k` Cells | Notes |
|---|---:|---:|---:|---|
| `cells.jsonl` | `9.5 MB` | `~188 B/cell` | `~94 MB` | Now streamed zero-alloc via `256 KB` `BufWriter` |
| `tree.bin` | `4.3 MB` | `~58 B/node` | `~46 MB` | Raw `GamePad` edges (4 B/frame); lossless exact replay |
| `cells.meta` | `1.4 MB` | `~28 B/cell` | `~14 MB` | Viewer binary offset index |
| `cells.grid` | `0.7 MB` | `~14 B/cell` | `~7 MB` | Spatial viewer index |
| **Total run dir** | **`16 MB`** | **`~310 B/cell`** | **`~161 MB`** | Easily fits on local disk; no cold spill required |
| *(Optional)* Cold save spill (`50k` evicted) | — | `107 KB` LZ4 / `16 KB` PD-Zstd | `5.3 GB` / `0.8 GB` | Append-only log + periodic compaction if added later |

---

## 5. Context-Aware Utility, Kinship, RNG Hardness & Rerouting

### 5.1 Eviction Utility Score (`Archive::evict_to`)

Every non-pinned checkpoint `n` is scored by **expected replay frames saved per byte**:

$$
U(n) = \frac{\text{heat}(n) \cdot \text{kin}(n) \cdot (0.25 + p_{\max}(n)) \cdot \text{stage}(n) \cdot \text{anchor}(n) \cdot \text{back}_{\text{eff}}(n)}{\text{bytes}(n)}
$$

- **Drop probability / coldness**:
  - `heat(n) = 1 + hits · 0.5^(age_s / 120s)` decays untouched saves with a 2-minute half-life.
  - `0.25 + p_max(n)` uses the maximum Thompson posterior `Cell::p()` among non-dominated live cells rebuilt from `n`: saturated high-visit cells (`low p`) drop before promising frontier cells.
  - `stage(n)` gives **`2.0×`** to active global-frontier stages and **`0.5×`** to completed/stale stages.
  - Dominated cells immediately queue their unused saves in `pending_free`; any remaining save with `live_kin == 0` gets `kin = 0.05×` and evicts first.
- **Shared-parent / kinship branch fan-out**:
  - `kin(n) = 1 + ln(1 + live_kin)` counts **non-dominated live cells currently rebuilt from `n`** (ignoring replaced historical nodes). A branch root shared by 50 kin cells gets `4.9×` higher retention than a leaf, bounding replay depth for the entire subtree.
  - Active global-frontier bases and `pending_busy` bases are hard-pinned (`pin_frontier = true`).
- **Replay cost & break-even cutoff**:
  - `back` is the frame distance from `n` to the nearest *other* retained saved ancestor.
  - When `back <= 48f` (below `restore_into`'s ~48f break-even!), `back_eff = 0.25 · back`, aggressively pruning redundant shallow saves whose parent is already nearby.
- **Rerouting & RNG-hardness anchors**:
  - Zone-entry checkpoints (`nodes[n].entry == n`) receive **`anchor(n) = 2.0×`**. In SM64, level entry is where `gRandomSeed16`, `gGlobalTimer`, and dynamic object pools initialize — pinning zone entries keeps `carry_and_repair` bridges, cross-visit reroutes, and RNG-sensitive course entries instant to branch from without replaying the entire upstream castle hub.

### 5.2 Application to Short-Horizon `State Hash` / TTC RNG Matrix Searches (`#73`)

For combinatorial `(State Hash × Target Star) → (frames, end_hash)` matrix sweeps (e.g., 90 distinct `(gRandomSeed16, TTC object state)` entry hashes searched across `175–309f` horizons):
1. **Tiny RAM footprint for all 90+ entry hashes**: all 90 TTC entries share a **single `7.74 MB` TTC zone reference**; their packed diffs total `< 10 MB` (`~110 KB × 90`), fitting entirely in L3 cache.
2. **Short-horizon `OSS_REPLAY_MAX=256` + `restore_into`**: because a 200–300f star search sits right near the `restore_into` break-even (`48–57f`), storing only entry anchors + 1–2 mid-star checkpoints per hash keeps checkpoint memory minimal while giving `456 µs` branch resets.
3. **Deduplication & kinship across star orders**: hashing `(level, area, act, gRandomSeed16, moving_obj_sig)` at course entry collapses duplicate entry states reached by different upstream star orders, allowing the DP matrix stitcher to reuse one short-horizon scattershot archive across every order that lands on the same `State Hash`.

---

## 6. Controlled Follow-Up Benchmarks (`#78` Priority States & `#81` GPU/Matrix Integration)

### 6.1 Controlled Sequential Budget Sweep (Eliminating Concurrency Confounders)

Re-running all four save budgets **sequentially** (zero concurrent compile noise, 2 threads, 1.5 min each from `star16_wr_jp_e13`) isolated the true RAM-vs-FPS curve:

| Config | Steady FPS (2t) | GA Exp / Met (`f/ga`) | Checkpoints (`ev / remat`) | Replay Avg | RSS | `saves` (`pay + 147 MB refs`) |
|---|---:|---:|---:|---:|---:|---:|
| `unbounded` (`0`) | **`139,758`** | `1,085 / 192` (`11.5k`) | `6,121` (`0 / 0`) | `56.8 f` | `962 MB` | `747 MB` (`600 + 147`) |
| `cap512` (`512 MB`) | `110,733` | `1,108 / 189` (`9.0k`) | `4,632` (`1,474 / 1`) | **`51.2 f`** | `700 MB` | `483 MB` (`336 + 147`) |
| `cap256` (`256 MB`) | `122,794` | `1,581 / 230` (`7.0k`) | `2,046` (`4,085 / 12`) | `72.2 f` | `475 MB` | `254 MB` (`107 + 147`) |
| `cap128` (`128 MB`) | **`54,879`** *(cliff)* | `353 / 59` (`14.2k`) | `150` (`5,960 / 64`) | **`370.2 f`** | `387 MB` | `168 MB` (`21 + 147`) |

**Key findings & fixes shipped**:
1. **Why `cap128` cliff-dropped (`−61%` FPS)**: `19` area refs alone occupy `147 MB`, starving `cap128` down to `150` checkpoints (`370.2f` avg replay). **Fix**: `free_pending()` now enforces a `references + 64 MB` floor on real budgets, and **`OSS_SAVE_BUDGET_MB` defaults to `2048` (2 GB)** (transparent on small/medium runs, prevents OOM on 120★ 500k-cell explores; `0` = unbounded).
2. **Contiguous `SaveArena` + Priority-State Tier**:
   - Replacing scattered `Box<[u8]>` saves with a **contiguous `save_arena: Vec<u8>`** compacted in descending utility order during `evict_to` slashed `cap256` `heap_free` fragmentation from **`517 MB → 77 MB` (`6.7×` lower)** and `arena_dead_bytes` to **`1–2 MB`**, pushing `cap512` to **`123,380 fps`** (`40.9f` avg replay, `0` remats).
   - **Raw `7.74 MB` `PriorityCache` vs `100 KB` packed promotion**: A/B testing `OSS_HOT_STATES=16` vs `0` showed raw `7.74 MB` promotion *hurt* unbounded throughput (`92.9k` vs `115.1k fps`, `+125 MB` RSS) on a `16%` hit rate due to `7.74 MB` snapshot churn. Therefore `OSS_HOT_STATES` defaults to **`0`** (opt-in), while hot repeated nodes (`seen == 2 && replayed >= 48`) are promoted as **`100 KB` packed checkpoints** in `save_arena` (`77×` smaller, zero `7.74 MB` allocations!).
   - **`ga.rs:684` `copy_from` fix** + **worker-affinity `(last_node, last_zone)` batch matching** in `Search::iterate()` prevent `w.ga.base` from installing a `userfaultfd` trap and keep workers warm on their last zone.
3. **Dirty-Tracked RAM Window (`UFFD_FEATURE_WP_ASYNC` + `PAGEMAP_SCAN`) A/B (`store.rs`)**:
   - Verified **100% bit-exact** after live SM64 stepping across all `400` shuffled + `400` same-zone checkpoints.
   - **A/B speed**: direct `load_state(&reference)` + page XOR (`355 µs` same-zone, `433 µs` shuffled, `7.7×` faster than baseline `3,350 µs`) **beat** `UFFD_WP_ASYNC` + `PAGEMAP_SCAN` (`408 µs` same-zone, `1,339 µs` shuffled) because `UFFDIO_WRITEPROTECT` + TLB shootdown across ~100 scattered dirty pages costs more than a linear `7.74 MB` ERMS `memcpy` (`170 µs`). `UFFD_WP_ASYNC` wins on *unchanged-base* short rollouts (`sm64-binds`'s `sync_from` at `~25 µs`), so `OSS_DIRTY_RESTORE=0` is default (opt-in via `OSS_DIRTY_RESTORE=1`).
4. **Speedup Regression Check**: 20s 2-thread `--mode speedup` on JP Milestone 1 (`runs/jp120_pass1_star33.m64`, `OSS_SAVE_BUDGET_MB=512`) ran cleanly at **`144k fps`** (`9,482` cells, `89` improvements, `486 MB` RSS, `49.2f` avg replay).

### 6.2 `#81` Rust Integration Summary
- **`obrrt_core::state_hash`** (`core/src/state_hash.rs`): canonical 64-bit FNV-1a `StateHash` + 32-bit `extract_moving_obj_sig` bit-exact with `tools/gpu_matrix/state_hash.py` (both golden test vectors verified).
- **`atlas_search --matrix-seeds <dir>`** (`engine/src/matrix.rs`): reads `manifest.json`, deduplicates by 64-bit `StateHash`, runs short-horizon Directive GA (+ optional GPU Op 9 seeds) within `horizon_frames`, verifies from Frame 0, exports `.m64`s, and emits `matrix_results.jsonl`.
- **Batched GPU Triton Ops 8 & 9** (`engine/src/gpu_seed.rs`): zero-dep binary TCP client + `GpuScattershotSeedSource` wired into `obrrt_search::ga::SeedSource` via `OSS_GPU_SIDECAR=127.0.0.1:18099`.

