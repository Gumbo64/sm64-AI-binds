# US headless WASM collision benchmark

**NO-GO for universal deployment.** Keep the stock engine. Static pruning from **sm64_us_gfxtest_260125** passed the requested replay gate, but it beat stock in only three of six full replays and one of six SL meadow trials. The median paired change was **+0.32%** for the full game, **−1.19%** in SL and **+0.13%** in TTC.

**Y bands merit a separate TTC experiment.** Adding bands to pruning improved TTC throughput in six of six rounds, with a median paired gain of **8.72%** over pruning alone. The full replay also improved in six of six rounds, by a median **3.32%** over pruning. SL was inconclusive. Before adopting bands, measure snapshot-heavy workloads with the extra 536 KiB and validate remapped state addresses and more replays. This experiment tested bands on top of pruning only.

## Wall-clock results

Values are mean FPS ± sample standard deviation across six trials. The final column compares the combined build with pruning alone.

| Workload | Stock | Pruning | vs stock | Pruning + bands | vs stock | vs pruning |
|---|---:|---:|---:|---:|---:|---:|
| Full replay | 25,903.3 ± 3,389.3 | 26,197.6 ± 2,675.4 | +1.14% | 28,206.7 ± 613.7 | +8.89% | +7.67% |
| SL meadow | 19,761.2 ± 771.4 | 19,450.2 ± 1,001.8 | -1.57% | 19,656.1 ± 1,286.3 | -0.53% | +1.06% |
| TTC | 22,979.6 ± 284.1 | 23,140.0 ± 201.2 | +0.70% | 25,000.4 ± 653.2 | +8.79% | +8.04% |

<details>
<summary>Individual trials in FPS, rounded to the nearest frame per second</summary>

| Workload | Build | 1 | 2 | 3 | 4 | 5 | 6 |
|---|---|---:|---:|---:|---:|---:|---:|
| full | Stock | 25515 | 27416 | 28130 | 28314 | 19306 | 26739 |
| full | Pruning | 26343 | 27669 | 28053 | 27641 | 20912 | 26568 |
| full | Pruning + bands | 27156 | 27811 | 28501 | 28622 | 28789 | 28361 |
| SL | Stock | 20252 | 19812 | 20190 | 20246 | 19826 | 18242 |
| SL | Pruning | 20175 | 19740 | 19788 | 19602 | 19951 | 17445 |
| SL | Pruning + bands | 19666 | 20558 | 20395 | 20335 | 17124 | 19859 |
| TTC | Stock | 23179 | 22550 | 23374 | 22919 | 23015 | 22841 |
| TTC | Pruning | 23248 | 23322 | 23300 | 23186 | 22951 | 22833 |
| TTC | Pruning + bands | 25103 | 25490 | 25393 | 25146 | 25166 | 23704 |

</details>

### How much to trust the averages

Another CPU-intensive job started during round 5. In that round the banded full replay ran first, then stock dropped to 19,306 FPS and pruning to 20,912. All observations remain in the table. The **+8.89%** full-game mean gain for the combined build is sensitive to that slowdown. Taking the median of the six within-round percentage changes gives **+3.75%** versus stock. Across the first four rounds, the ratio of mean FPS gives **+2.48%**. The corresponding TTC figures are **+8.99%** and **+9.90%**. TTC provides the strongest evidence for a gain.

## What passed

I used `us_v135_cf4_120star_128778_nosave_v083R_267170_FRAMES_WR.m64` from the main workspace’s `venturi/runs/ds_swarm/shared_notes/`. The stock check with `python3 tools/venturi_cli.py verify "$M" --rom us --expect-stars 120 --expect-grand-star` passed from power-on. Star 120 first appeared at frame 127,489. Grand Star first appeared at **128,777**, with one trailing input.

I replayed all 128,778 inputs separately on stock, pruning alone and pruning plus Y bands, from power-on without RAM edits. All three traces matched byte for byte on **every frame**. Frame numbers count inputs consumed. At 128,777 all three had 120 stars, 19 coins, position `(+0, 307, +0)`, velocity `(+0, -48, -0)`, action `0x1909`, RNG `0xe553`, timer 128,778 and level 34 area 1.

Each 42-byte record used little-endian `<hh6fIHIhh` in the order coins, stars, XYZ position, XYZ velocity, action, `gRandomSeed16`, `gGlobalTimer`, level and area. I copied the float bytes directly, preserving signed zero. Addresses came from each build’s linker map, with Mario offsets from `tools/jp_port/jp_core.py`. This establishes equality of those fields for this movie. It leaves other inputs, internal object state and JP untested.

## Static partition

I walked the `next` pointers from all 768 list heads at each frame below, using each module’s own `gStaticSurfacePartition`. Counts exclude sentinels and dynamic geometry. A triangle in three cells contributes three nodes. Unlinking saves traversal work without reclaiming pool memory. Allocation counters cannot measure this change.

| Area 1 | Frame | Stock | Pruned | Removed | Reduction | Walls before → after |
|---|---:|---:|---:|---:|---:|---:|
| Castle interior | 3,250 | 4,608 | 4,303 | 305 | 6.6189% | 2,142 → 2,142 |
| BoB | 21,820 | 5,340 | 4,136 | 1,204 | 22.5468% | 1,336 → 1,313 |
| BitFS | 49,740 | 3,649 | 3,060 | 589 | 16.1414% | 1,283 → 1,283 |
| SL | 101,550 | 3,701 | 3,049 | 652 | 17.6169% | 984 → 984 |
| WDW | 106,410 | 2,338 | 2,096 | 242 | 10.3507% | 904 → 904 |
| RR | 113,100 | 4,299 | 3,777 | 522 | 12.1424% | 1,846 → 1,846 |
| TTC | 120,400 | 3,504 | 3,183 | 321 | 9.1610% | 1,777 → 1,777 |

Only BoB lost wall nodes. The inherited test skips edge separation when the opposite vertex is collinear in XZ, as happens for vertical walls. Whole-level counts also give equal weight to rarely visited cells and the cells where Mario spends most of the replay.

## Prototypes and wall audit

The inherited `src/engine/tri_opt.inc.c` credits **sm64_us_gfxtest_260125**, the community January 2026 SL 100-coin brute-forcer. I tested that local adaptation. I included it from `surface_load.c` and called `optimizeSurfacePartition(gStaticSurfacePartition, TRUE, TRUE)` in `load_area_terrain()` immediately before recording the static allocation counts. It retains camera boundaries, uses 1 unit of floor and ceiling padding, preserves list order and leaves dynamic lists alone. I raised the swim branch from 110 to **300 units**.

- Mario’s movement and interaction paths use up to 50, with 110 in `mario_actions_submerged.c`. Hoot and the controllable platform use 50. Camera probes include 50, 80 and 100, with coarse and fine sweeps reaching 250 and 200 in `rotate_camera_around_walls`.
- `object_helpers.c` reads `oWallHitboxRadius`. In `data/behavior_data.c`, King Bob-omb and Koopa Shell use 30. Bowser has a 400 interaction radius and a zero wall radius. Heave Ho and Bubba use 200 and the racing penguin requests 300. Direct writes include Chain Chomp at 200. The separate `obj_behaviors.c` path uses object hitboxes, including base Bully radii 73 and 115.
- All these paths share the 200-unit clamp in `find_wall_collisions_from_list`. Padding beyond that allows for the projected wall test. A dynamic wall can displace the query before the static pass while the cell index stays fixed. A radius audit alone cannot prove universal equivalence.

The inherited file contained no `buildHeightSpecificSurfaceLists()`. I implemented an experimental version on top of pruning. Eight 2,048-unit Y bands cover [−8,192, 8,192). Each cell has ordered copies of eligible list nodes. Floors require lower Y ≤ band top + 80, ceilings require upper Y ≥ band bottom − 80, and walls overlap the band with 2 units of slack. Wall selection includes the query’s Y offset. Out-of-range queries and pool exhaustion fall back to the ordinary pruned lists. The band index was active at all seven samples. The 65,536-node pool and 6,144 heads reserve **536 KiB** of additional linear memory, plus a validity flag. The change also shifts global addresses and adds work on area loads and state copies.

## Timing method

I used the project venv with CPython 3.14.4, Wasmtime 40.0.0 and `sm64_binds.SM64GameGenerator` on an AMD Ryzen 7 7800X3D. The timing thread was pinned to logical CPU 6. The host was shared. Each module had an untimed replay through frame 120,400 before timing. Six rounds covered all six permutations of stock, pruning and bands, in the order S-P-B, S-B-P, P-S-B, P-B-S, B-S-P, B-P-S (S = stock, P = pruning, B = pruning plus bands). Each round ran full game, SL, then TTC using the same variant order.

- Full trials timed all 128,778 calls to `game.step_game(pad)` in a fresh game, including in-game loads. Module compilation, game creation, input decoding and trace collection were outside the clock.
- SL replayed inputs 101,551–101,750 on the west meadow shell ride 100 times. TTC replayed inputs 120,401–121,400 during the 100-coin visit 20 times. Each trial covered exactly 20,000 inputs. I restored each build’s own snapshot before each repetition and checked both endpoints against the stock trace outside the timer.
- FPS is frames divided by summed `perf_counter_ns` wall time. Each timed interval includes Python iteration and the Wasmtime call. Speedup is 100 × (mean variant FPS / mean baseline FPS − 1). These measurements exclude snapshot overhead and cannot predict Rust search throughput.

## Build identity

The source was the inherited copy under `/tmp/tri_opt_bench/sm64-port`. The read-only binds checkout was at `cac3984870d558d1002d863e34065ba483c0b6f9`. I used its headless recipe `make -j4 TARGET_WEB=1 VERSION=us HEADLESS_VERSION=1` with emcc 6.0.13. Recompiling the unchanged loader and relinking produced a byte-identical control for `WASM/sm64_headless.us.wasm`.

| Input or output | SHA-256 |
|---|---|
| Movie | `d1a8a95cc1ee68fc29cc6ecb653d92ae779c4e6cc0e2fa2b38d1968fe1f63835` |
| Inherited C include | `9f0b3fc57a8fbf9181300d608f05d510fb695e518c067fec2b17e96ac46e1c28` |
| Stock and control | `36013b021a2275953e5da5ea3c37071770943a8177a03fde1d246f31692092f0` |
| Pruning | `3b3559fae6f562c2b3922410ba98813e8cc4be325f3702ef919034b273157fc6` |
| Pruning plus bands | `44dfcada70dfc7448845ee79bde4a4056075519cb5424cdf8f4c6c7edcfe281c` |
| All three traces | `72c5e1559dadf30b23dd7ff508ead177ef3cfd845e20ef151f449a5f9f345ab0` |
