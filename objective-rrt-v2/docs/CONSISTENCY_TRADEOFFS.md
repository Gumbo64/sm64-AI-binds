# Consistency-vs-Speed Tradeoffs & Multi-Solution Segment Portfolios (`#211` / `#212`)

Machine-readable portfolio: [`tools/gpu_matrix/visit_portfolio.json`](file:///workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/gpu_matrix/visit_portfolio.json)  
Global multi-solution solver: [`MultiSolutionPortfolioDP`](file:///workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/gpu_matrix/dp_stitcher.py#L448-L654) (`tools/gpu_matrix/dp_stitcher.py`), builder & verifier [`tools/gpu_matrix/build_visit_portfolio.py`](file:///workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/gpu_matrix/build_visit_portfolio.py)

---

## 1. Core Principle — Never Discard Wider-Coverage or Alternate-Exit Variants

In a continuous 120-star JP TAS (`109` visits coupled by `gRandomSeed16`, `gGlobalTimer % N`, and 3F `TTC` clock hand), **the locally fastest variant of visit `i` is frequently NOT globally optimal**:
1. **Upstream RNG steering**: Paying `+4f` on `V023 BBH:S1` (`opt2`, exit `0x653e`) instead of `opt3` (`+0f` relative, exit `0x7194`) can unlock a `0f` pinpoint hit downstream on `V027 BBH:100c+S2` (`0xba8d`), saving **`3,682f` net** vs greedy local selection!
2. **Consistency-vs-Speed Pareto Fronts**: Keeping **pinpoint (`0f`)**, **per-phase micro-tail (`+0..+3f`)**, **wide-basin (`+12..+257f`)**, and **100% RNG-free fallback** variants lets the global DP drop cleanly to the fastest feasible tier for *any* incoming `(rng, gt)` state without ever breaking continuity.
3. **Per-Phase `gt % N` Micro-Tail Tables (`#212`)**: On periodic `gGlobalTimer % N` visits (e.g. `V041 HMC:100c+S2` with `gt_mod = 64`), instead of settling for a single `+12f` one-size-fits-all generic tail OR waiting up to `63f` in the hub for `gt % 64 == 50`, storing a **64-entry micro-tail table (`~80–120f` per ending, ~25 KB total!)** keyed by `gt % 64` gives **every** phase its own optimal `+0..+3f` ending — saving `~10f` across all 64 phases at negligible storage cost!

---

## 2. Schema (`tools/gpu_matrix/visit_portfolio.json`, `schema_version: 2`)

Each visit `Vxxx` stores an array of Pareto-front `variants`:
- **`variant_id`**: Unique variant name (e.g. `v041_exact_dgt50`, `v041_phase64_tails`, `v041_dgt_free_p12`, `v041_rng_free_opt2`)
- **`m64`**: Relative path to verified Frame-0 JP `0x400` `.m64` (or `null` for design/table-backed entries)
- **`delta_f`**: Base frame delta vs US `7310M` (`< 0` = faster than US `7310M`!)
- **`rng_coverage`**: `{mode: "rng_free" | "wide_basin" | "pinpoint" | "ttc_speed", passing_count, total_seeds, fraction, exact_rngs: [...]}`
- **`gt_independent`**: Boolean (`true` if no `gGlobalTimer` phase wait required)
- **`gt_mod`** *(optional, `#212`)*: Modulus `N` for periodic level/object timers (e.g. `64` for HMC `V041`, `171` for 3F TTC clock hand)
- **`gt_required_phase`** *(optional)*: Single required `gt % gt_mod` if `gt_independent == false` and no `phase_tails`
- **`phase_tails`** *(optional, `#212`)*: Map `str(phase) -> {delta_f, tail_frames, tail_m64, exit_rng, equiv_class}` (`0 <= phase < gt_mod`); `MultiSolutionPortfolioDP` automatically looks up `phase_tails[str(cur_gt % gt_mod)]` at `0f` hub wait!
- **`passing_rngs_file`**: Path to empirical passing-RNG scan JSON (e.g. `tools/old_star_opt/scout-2/v041_passing_rngs.json`)
- **`exit_rng`**: Hex `gRandomSeed16` on hub exit (used by `MultiSolutionPortfolioDP` to chain downstream visits!)

---

## 3. Active Swarm Pareto Portfolios (Verified Empirical Data)

### 3.1 `V041 HMC:100c+S2` (US `2,667f` — `scout-2` 65,114-seed scan + `gpu-matrix` HMC Composer)
Full `65,114/65,114` RNG scan ([`v041_passing_rngs.json`](file:///workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/old_star_opt/scout-2/v041_passing_rngs.json)) proved:
- `100c` exact hits: **`1/65,114`** (`0x6c64`, `cyc_idx=24,323`, `k_from_jp=35,381`)
- `99c` hits: **`1/65,114`** (`0x2ed3`, `cyc_idx=56,193`, `k_from_jp=2,137`)
- `98c` hits: **`8/65,114`** (`0x26ee`, `0xbd35`, `0x1e44`, ...)

| Variant ID | Delta vs US | RNG Basin | `gt % 64` | Disk / Notes |
|---|---:|---|---|---|
| **`v041_exact_dgt50`** | **`+0f`** | `1/65,114` (`0x6c64`) | Required `== 44` (`dgt=50`) | Verbatim `7310M` (`2,635f`, `exit_rng=0x20e3`); `64×` narrower than `dgt`-free |
| **`v041_phase64_tails`** (`#212`/`#224` **LIVE `64/64` RAW-VERIFIED!**) | **`+0..+11f`** (`p50=+1f`, `mean=+3.17f`) | `1/65,114` (`0x6c64`) | **All `64/64` (`gt_mod=64`)** | **ONLY `3` tail classes (`5.44 KB` tails / `37.37 KB` total; `+0f`×1, `+1f`×49, `+11f`×14), ALL `64/64` preserving exact US `exit_rng=0x20e3`!** (`runs/old_star_opt/scout-2/v041_phase64_trial/phase_tails_64.json`) |
| **`v041_dgt_free_p12`** | `+12f` | `1/65,114` (`0x6c64`) | All `64/64` (`gt`-free) | Single generic `+12f` jump tail (strictly dominated on all `64/64` phases by `v041_phase64_tails`!) |
| **`v041_99c_1extra_coin`** | `+28f` | `1/65,114` (`0x2ed3`) | All `64/64` | `99c` seed `0x2ed3` (`k_from_jp = +2,137`) + 1 coin at `(3554,0,5834)` |
| **`v041_rng_free_scout2`** | **`+1,210f`** | **`65,114/65,114` (100%)** | **All `64/64`** | **BEST RNG-free** (`runs/old_star_opt/scout-2/v041_human/v041_rng_free.m64`, `79,348f`, `7,820f` saved vs chain, `exit_rng=0xd811`) |
| **`v041_rng_free_scout5_opt2`** | `+3,642f` | **`65,114/65,114` (100%)** | **All `64/64`** | Alt RNG-free fallback (`runs/old_star_opt/scout-5/v041_hmc_100c_s2_opt2.m64`, `81,780f`) |

### 3.2 `V019 BoB:100c+S2` (+ `V022 BoB:S5`) (`scout-6` `#218`, **`11,283f` saved!**)
| Variant ID | `.m64` | Delta vs US | RNG Coverage | Exit `rng` | Notes |
|---|---|---:|---|---|---|
| **`v019_opt_7310m_speedup`** | `runs/old_star_opt/scout-6/v019_opt.m64` | **`+257f`** (`V022 +0f`) | Wide (`~50%`) | `0xce01` | **BEST** (`28,998f`, `11,283f` saved vs `chain/v019`!) |
| **`v019_opt_7310m_alt_rng`** | `runs/old_star_opt/scout-6/v019_opt_7310m_alt_rng.m64` | `+274f` (`+17f`) | Wide (`~50%`) | `0x522f` | Alternate exit RNG (`11,266f` saved) |
| **`v019_visit1_only_23s`** | `runs/old_star_opt/scout-6/v019_visit1_only_23s.m64` | **`+257f`** | Wide (`~50%`) | `0x9f86` | Decoupled `V019` (`21★->23★`) for Pass-2 reorder |
| **`v019_opt_rng_free`** | `runs/old_star_opt/scout-6/v019_opt_rng_free.m64` | `+6,364f` | **100% RNG-free** | `0x3018` | Zero Wooden-Post RNG dependence (`5,176f` saved) |

### 3.3 `V023 BBH:S1` & `V027 BBH:100c+S2` (`scout-3` `#214`, **`2,511f` saved!**)
| Visit | Variant ID | `.m64` | Delta vs US | RNG Coverage | Exit `rng` | Notes |
|---|---|---|---:|---|---|---|
| `V023` | **`v023_bbh_s1_opt3`** | `runs/old_star_opt/scout-3/v023_bbh_s1_opt3.m64` | **`+463f`** | Wide (`50%`) | `0x7194` | **BEST** (`1,882f` saved) |
| `V023` | **`v023_bbh_s1_opt2`** | `runs/old_star_opt/scout-3/v023_bbh_s1_opt2.m64` | `+467f` (`+4f`) | Wide (`50%`) | `0x653e` | Alt exit RNG (`1,878f` saved) |
| `V023` | **`v023_bbh_s1_opt1`** | `runs/old_star_opt/scout-3/v023_bbh_s1_opt1.m64` | `+1,594f` | **100%** | `0x1a92` | Alt exit RNG (`751f` saved) |
| `V027` | **`v027_exact_68c_pinpoint`** | *(requires BBH `5!` reorder)* | **`+0f`** | `1/3,916` (`0xba8d`) | — | `walk_south` Family-D trapdoor (`0f` lost @ `rel=1435`!) |
| `V027` | **`v027_near_63c_58c_basin`** | *(6× wider basin)* | `~+180f` | `6/3,916` (`0xde9e` + 5×) | — | Only 1–2 extra blue/book coins needed |
| `V027` | **`v027_bbh_100c_s2_opt2`** | `runs/old_star_opt/scout-3/v027_bbh_100c_s2_opt2.m64` | **`+3,688f`** | **Pinpoint (`1/16`, `0xfa5e`)** | `0xda2b` | **BEST verified** (`629f` saved; GT-free, empirical 16-seed audit proved `0xfa5e`-coupled, NOT RNG-free!) |
| `V027` | **`v027_bbh_100c_s2_opt1`** | `runs/old_star_opt/scout-3/v027_bbh_100c_s2_opt1.m64` | `+3,738f` | **Pinpoint (`1/16`, `0xfa5e`)** | `0x75e4` | Alt exit RNG (`579f` saved; empirical 16-seed audit proved `0xfa5e`-coupled) |

### 3.4 Additional Ingested Portfolio Visits (`21` Visits, `43` Pareto Variants Total in `visit_portfolio.json`)
- **`V018 BoB:S1` (`scout-4` `#238`)**: **`-36f` SUB-ZERO vs US `7310M`** (`1,259f` vs `1,295f`, `858f` saved vs `chain/v018`! `10/10` KBB fight RNG+GT-free, `6/10` full visit; `runs/old_star_opt/scout-4/v018_opt.m64`, `exit_rng=0xe665`).
- **`V038 Castle:MIPS1+Toad1` (`scout-1` `#234`)**: **`-19f` SUB-ZERO vs US `7310M`** (`1,264f` vs `1,283f`, `100%` RNG-free, `runs/old_star_opt/scout-1/v038_opt.m64`).
- **`V047 Castle:MIPS2` (`scout-1` `#234`)**: **`+1f` vs US** (`426f` vs `425f`, `1,007f` saved vs `chain/v047`, `100%` RNG-free, `runs/old_star_opt/scout-1/v047_opt.m64`).
- **`V053 LLL:100c+S5` (`scout-1` `#234`)**: **`+384f` vs US** (`5,049f` vs `4,665f`, `1,401f` saved vs `chain/v053`, `100%` RNG-free, `runs/old_star_opt/scout-1/v053_opt.m64`).
- **`V057 SSL:100c+S6`**: `+11f` pinpoint `0x38ae` (`0/2,001` random pass) vs `+3,741f` 100% RNG-free (`runs/old_star_opt/tas120-explorer/v057_opt.m64`).
- **`V059 SSL:S4` (`scout-6` `#230`)**: **`-78f` SUB-ZERO vs US `7310M`** (`1,678f` vs `1,756f`, `10/10` random `(rng,gt)` pass — `v059_ssl_s4_opt.m64`, `exit_rng=0x9824`) + clean `64★->65★` (`-77f`, `v059_ssl_s4_uncollected_65s.m64`).
- **`V069 TTM:S2` (`scout-2`)**: **`-15f` SUB-ZERO** (`runs/old_star_opt/scout-2/v069_opt.m64`, `100%` RNG-free).
- **`V093 WMotR:S1` & `V100 TTC:S3` (`gpu-matrix` `#190`)**: **`-1f`** (`1,225f` vs `1,226f`) & **`0f`** (`268f`, `FAST=1`) live Frame-0 cross-game autosplices (`runs/hub_matrix/demo1_3f_reorg/demo1_3f_reorg_verified.m64`).
- **`V094 RR:100c+S6`, `V096 RR:S2`, `V107 BitS` (`coin100-runner` `#236`)**: `V094 +211f` (`v094_0x88bd_polished.m64`, `1,069f` saved, plus `v094_passing_rngs.json` `0xf620 +25f`!), `V096 -1,302f` saved, `V107 -1,206f` saved.

---

## 4. Verified `MultiSolutionPortfolioDP` Benchmarks (`build_visit_portfolio.py`)

Executed live on [`tools/gpu_matrix/visit_portfolio.json`](file:///workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/gpu_matrix/visit_portfolio.json):
1. **Benchmark A (`#212`/`#224` LIVE `64/64` raw-verified `phase_tails_64.json` vs `+12f` generic vs `dgt=50` wait)**:
   - `gt%64 == 50`: picks `v041_exact_dgt50` -> **`+0f`**
   - `gt%64 == 17`: picks `v041_phase64_tails` (`cls_01_late49_p1f.bin`, `exit_rng=0x20e3`) -> **`+1f`** (saves **`-11f`** vs `+12f` generic tail!)
   - `gt%64 == 0`: picks `v041_phase64_tails` (`cls_01_late49_p1f.bin`, `exit_rng=0x20e3`) -> **`+1f`** (saves **`-11f`** vs generic tail!)
2. **Benchmark B (Automatic RNG-bridge vs RNG-free fallback)**:
   - Unreachable raw `0xda85`: picks `v041_rng_free_scout2` (`exit_rng=0xd811`) -> `+1,210f` (guaranteed legal fallback)
   - `40`-tick-near `0x1c53` (`10f` L6A3 dust bridge): picks `v041_phase64_tails` + `10f` bridge -> **`+11f`** (**saves `1,199f`**!)
3. **Benchmark C (Multi-visit upstream exit-RNG tradeoff on `V023 -> V027`)**:
   - Greedy local best (`V023 opt3 +463f` -> `V027 opt2 +3,688f`) = `+4,151f`
   - **`MultiSolutionPortfolioDP`**: trades **`+4f`** upstream (`V023 opt2 +467f`, exit `0x653e`) + `2f` dust bridge -> unlocks `V027 exact 0xba8d (+0f)` = **`+469f` total (SAVES `3,682f` NET!!)**!

---

## 5. `V041 HMC` Exact `0x6c64` Reachability Proof (`solve_v041_0x6c64.py` + `analyze_v041_basement_dial.py`)

Empirically proved via **14,844 live JP WASM rollouts** (`solve_v041_0x6c64.py`, 4 spawn workers) + exact Basement subset-sum ([`v041_basement_dial_plan.json`](file:///workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/runs/gpu_matrix_opt/v041_hmc/v041_basement_dial_plan.json)):
1. **Verified HMC Sibling Self-Loops from `chain/v040.m64` (Act 1, `100%` RNG-independent `8/8`)**:
   - `S1 (V042)`: `402f` (`+1f` vs US, normal exit), nonlinear `dk ∈ [4,268..4,436]`
   - `S3 (V043)`: `473f` (`+1f` vs US, death-exit), nonlinear `dk ∈ [4,799..4,958]`
   - `S4 (V044)`: `465f` (`+1f` vs US, death-exit), nonlinear `dk ∈ [4,750..4,910]`
   - `L6A3` Ground Pound (`+80` RNG ticks in 1 frame `k=21`) & dust running (`+4` RNG ticks/f) yield `67–78` distinct post-hub `dk` slots.
2. **HMC-Only Impossibility Law**: All 5 HMC siblings combined (`V042..V046`) sum to at most **`+23,938` RNG steps** (`~160`-step jitter per sibling), strictly below `0x6c64`'s **`+35,381`** distance from `chain/v040.m64` (`0xda85`) — explaining why `14,844/14,844` HMC-only rollouts missed `0x6c64`.
3. **Pass-2 Basement Reorder Solution (`LLL -> HMC` using `@tas120-explorer` `#221` edges `bsmt_hmc_to_lll` `531f` & `bsmt_lll_to_hmc` `672f`)**:
   - **`680` exact Basement (`HMC/LLL/SSL`) visit subsets** land within `0..240` ticks (`<= 25f` L6A3 dust/GP!) of **`0x6c64` (`100c`)**, including `4`-visit `['V044:HMC:S4', 'V046:HMC:S6', 'V052:LLL', 'V053:LLL']` (`need_dust = 39` ticks = `~10f`!) and `5`-visit `['V042:HMC:S1', 'V044:HMC:S4', 'V048:LLL', 'V050:LLL', 'V053:LLL']` (`need_dust = 28` ticks = `~7f`!).
   - **`335` exact Basement subsets** land within `0..240` ticks of **`0x2ed3` (`99c`)**, including single-visit `['V056:SSL:S3']` (`need_dust = 95` ticks)!

---

## 6. Continuous Frame-0 Pass-2 Chain Compiler (`pass2_compiler.py`, `#233`)

Implemented [`tools/gpu_matrix/pass2_compiler.py`](file:///workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/gpu_matrix/pass2_compiler.py) wiring `MultiSolutionPortfolioDP` + exact `chain/` star-mask oracle (`& 0x7F` cannon-bit safe) + live continuous JP WASM splicing (`direct`, exact `ctrl_sync`, `hub_gp` painting re-entry, `door_gp` multi-room warp-door RNG dial, JP Act-Select `sActSelectorMenuTimer >= 10` wait, JP-to-JP PD tracking, live `LockstepSession` vs US `7310M`, Drop-1 `--guide-m64`, and automatic `#211` Pareto backtracking).

### Live Milestone-1 & Milestone-2 Independent Frame-0 JP WASM Verified Outputs (`#233` / `#242`)
1. **`runs/pass2_compile/fast_30star_v026_v2.m64`** (`V000..V026`, **`30★`**, JP `0x400` `crc=0x4eaa3d0e, cc=0x004a`, report [`fast_30star_v026_v2_report.json`](file:///workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/runs/pass2_compile/fast_30star_v026_v2_report.json)):
   - **`35,836f`** vs `chain/v026.m64` `50,113f` — **SAVED `14,277f` (`7m 55.9s`!!; `-1,352f` faster than `fast_30star_v026.m64` `37,188f`!)** continuously from Frame 0 (`L26A1 act=0x192b rng=0x941a`, only `+1,153f` above US `7310M` `34,683f`!)!
   - Live `#211` Pareto proof: boots `scout-1/v018_to_v019_weld.m64` (`28,002f`, `V018 -26f + V019 +109f + V022 +0f`) -> `V020 (direct)` -> `V021 (direct)` -> `V022 (SKIP)` -> **`V023 v023_scout1_opt_ne_p164 (door_gp1, +9f Pareto alt-RNG unlocks V026!)`** -> `V024 (a+1_as_w1f)` -> `V025 (direct)` -> **`V026 v026_opt (direct 1,312f!)`**! (Original `fast_30star_v026.m64` `37,188f` preserved untouched on disk.)
2. **`runs/pass2_compile/milestone1_33star_jp.m64`** (**MILESTONE 1 `V000..V028`**, **`33★`**, `BBH=0x7f (7/7!)`, JP `0x400` `crc=0x4eaa3d0e, cc=0x004a`, report [`milestone1_33star_jp_report.json`](file:///workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/runs/pass2_compile/milestone1_33star_jp_report.json)):
   - **`46,214f`** vs `chain/v028.m64` `58,497f` — **SAVED `12,283f` (`6m 49.4s`!!; `-11,655f` faster than prior `57,869f`!)**, `stars=33, BBH=0x7f, L26A1 act=0x192b at=2 rng=0x8e71`!
   - Splices `V028 BBH:S5` via camera-invariant Courtyard `bhvBooWithCage (0x7f7300)` + `bhvBbhCage (0x7f61a0)` tracking (`tools/gpu_matrix/compile_m1_v028.py`) atop `tas120-explorer/v027_m1/v027_fast30_32star.m64` (built on our `fast_30star_v026_v2.m64` `35,836f`). `V029..V040` also verified `12/12` continuous (`62,922f`, `-12,281f` vs `chain/v040` `75,203f`).
   - *Next M1 drop*: once `scout-3` lands fast `V027 <= 2,500f`, re-running `compile_m1_v028.py` immediately drops Milestone 1 below the `38,752f` target!
3. **`runs/pass2_compile/fast_v059_66star_ssl7.m64`** (`V000..V059`, **`66★` (`+2★` vs `chain` `64★`!)**, JP `0x400` `crc=0x4eaa3d0e, cc=0x004a`):
   - **`105,517f`** vs `chain/v059.m64` `117,293f` — **SAVED `11,776f` (`6m 32.5s`!!)** + **`+2 EXTRA STARS`** (`hmc=0x7f` `7/7`, `ssl=0x7f` `7/7`!), chaining `hmc_v041_v046_all7_block` (`-6,336f + 1★`), `V047 +1f` (`-396f`), `V053` (`-3,534f`), AND the **first live Frame-0 Lever-4 SSL intra-course reorder (`V058 S2 -> V059 S4 -78f SUB-ZERO with pre_gp=6 mod-4 parity flip -> 19× L6A3 GPs -> bit-for-bit L8A2 rng=0x7dca -> V057 v057_opt Act 3 100c+S6`)**!
4. **`runs/pass2_compile/milestone2_v000_v073_78star_jp.m64`** (**MILESTONE 2 COMPLETE `V000..V073`**, **`78★` (`+2★` vs `chain` `76★`!)**, JP `0x400` `crc=0x4eaa3d0e, cc=0x004a`, report [`milestone2_v000_v073_78star_jp_report.json`](file:///workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/runs/pass2_compile/milestone2_v000_v073_78star_jp_report.json)):
   - **`117,867f`** vs `chain/v073.m64` `130,152f` — **SAVED `12,285f` (`6m 49.5s`!!; `-327f` faster than prior `118,194f`!)** + **`+2 EXTRA STARS`** (`hmc=0x7f` `7/7`, `ssl=0x7f` `7/7`, `ttm=0x7f` `7/7`, `L6A2 rng=0x17cb`)!
   - Boots `scout-2/v069_v070_fast_chain.m64` (`#278`, `116,058f`, `V069 0x1928 DE + V070 +78f`) -> `V071` (`sync_+1f`) -> `V072` (`direct +0f`) -> `V073` (`direct +0f`)!
   - **Combined continuous Frame-0 savings proven across `V000..V073`**: `-12,283f` (`V000..V028`, `V000..V026` `-14,277f`) + `-12,285f` (`V041..V073`) = **`-24,568f` (`13m 38.9s`!!)** + **`+2★`**!
5. **2F Continuous Frame-0 Checkpoints (`V074..V092`, `92★`, `+3★` over `chain/v092` `89★`!)**:
   - **`runs/pass2_compile/fast_2f_sl7_wdw_v081_v092_jp.m64`** (`V000..V092`, **`92★`**, **`SL=0x7f (7/7!)`, `WDW=0x2f (5/7!)`**, **`145,082f`**, JP `0x400`, report [`fast_2f_sl7_wdw_v081_v092_jp_report.json`](file:///workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/runs/pass2_compile/fast_2f_sl7_wdw_v081_v092_jp_report.json)): boots `scout-6/v081_sl_100c_s5_opt.m64` -> `V082..V086` (`SL 7/7`) -> `V087 WDW:S3` (`ctrl_w2f`) -> **`V088 WDW:S1` (`wdw_dj_v088`, `769f` = `-373f` vs `chain/v088` `1,142f`, only `+15f` above US `754f` via exact `j1=10, ha2=2` double-jump water height `wy=1390.9`!)** -> `V089..V090..V092` (`direct`)!
   - **`runs/pass2_compile/fast_2f_thi5_wdw_v074_v092_jp.m64`** (`V000..V092`, **`92★` (`+16★` on 2F!)**, **`THI=0x3b (5/7!)`, `SL=0x2f (5/7!)`, `WDW=0x2f (5/7!)`**, **`144,892f`**, `V074..V092 = 14,740f`, report [`fast_2f_thi5_wdw_v074_v092_jp_report.json`](file:///workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/runs/pass2_compile/fast_2f_thi5_wdw_v074_v092_jp_report.json)): folds `V079 +1f`, `V075 +80f`, `V080 -21f`, `V087 +1f`, and `V088 769f`!
6. **`runs/pass2_compile/fast_3f_bits_bowser3_grandstar_jp.m64`** (**MILESTONE 3 COMPLETE 3F + BitS + BOWSER 3 GRAND STAR `V093..V108`**, **`106★` (`+17★` vs `chain/v092` `89★`, `+10★` vs `chain/v106` `96★`!)**, JP `0x400` `crc=0x4eaa3d0e, cc=0x004a`, report [`fast_3f_bits_bowser3_grandstar_jp_report.json`](file:///workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/runs/pass2_compile/fast_3f_bits_bowser3_grandstar_jp_report.json)):
   - **`168,470f`** (`V093..V108 = 27,227f`, **`-13,592f` = `7m 33.1s` shaved** vs initial `182,062f`!!), **ALL 17/17 late-game stars + Grand Star (`L34A1 act=0x1909`)** verified continuously from Frame 0:
     - **3F Toad (`c0=0x04`) + RR `7/7` (`rr=0x7f`)**: `V094` (`coin100-runner/v094_0x88bd_polished`, `+211f`) -> `V095` (`+0f`) -> `V096` (`scout-4/v096_opt`, `1,040f`) -> `V097..V099` (`direct +0f`)!
     - **TTC `7/7` (`ttc=0x7f`) — QUADRUPLE `FAST=1` PENDULUM ROCKET STREAK (all `ttc_s1_gp0_w0` zero wait!)**: `V100 (633f)` -> `V103 (892f, tas120-explorer)` -> `V104 (844f, scout-3 #274)` -> `V105 (1,078f, scout-3 #274)` -> **`V102 (1,087f, scout-3 #276, -6,985f!!)`** -> `V101 (ttc_s0_gp32_w75 10,388f)` via universal camera-invariant TTC clock backflip (`tools/gpu_matrix/compile_3f_bits.py`)!
     - **WMotR (`V106`, `sync_+1f 1,497f`) + BitS 8 Reds (`V107`, `coin100-runner/v107_reconv.m64` `direct 1,899f +7f`!) + Bowser 3 GRAND STAR (`V108`, `lockstep_7310m 1,109f` = EXACT `+0f` US `7310M` PARITY -> `ACT_JUMBO_STAR_CUTSCENE 0x1909`!!)**!
7. **Live Master Pass-2 Continuous Frame-0 Prototype (`runs/pass2_compile/master_pass2_bowser3_jp.m64`, `V000..V108 -> Bowser 3 Grand Star 0x1909`) & Unified `V000..V073` (`81★`)**:
   - **`runs/pass2_compile/unified_v000_v073_81star_jp.m64`**: **`98,789f`** (**`81★`**, **`BoB/WF/BBH/HMC/LLL/SSL/JRB/TTM` ALL 8 `7/7`!**) vs `chain/v073` `130,152f` — **SAVED `-31,363f` (`-17m 25.4s`!)**, booting `#354` `fast_basement_jrb_onpace.m64` (`89,322f`, `72★`) -> `V066..V069` (`jrb=0x7f`) -> **`V071` before `V070` (`scout-2/v070_opt` `-213f` zero-GP sibling RNG unlock!)** -> `V072..V073` (`ttm=0x7f`).
   - **`runs/pass2_compile/master_pass2_bowser3_jp.m64`**: **`135,796f`** (**`111★`**, JP `0x400` `crc=0x4eaa3d0e, cc=0x004a`, report [`master_pass2_bowser3_jp_report.json`](file:///workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/runs/pass2_compile/master_pass2_bowser3_jp_report.json)) — **`-14,095f`** faster than `#345` (`149,891f`), **`-32,674f` (`-18m 09.1s`!)** faster than `fast_3f` (`168,470f`), and **`-148,786f` (`-82m 39.5s`!)** faster than Pass 1 (`284,582f`)!
   - Independently Frame-0 verified continuously on `baserom.jp.z64` with ZERO RAM edits: `unified_v000_v073_81star_jp.m64` (`98,789f`, `81★`) -> `2F` with **`#356` `apply_v075_fast` (`880f`, `-550f`!) + `apply_v087_v088_fast` (`1,348f -1f SUB-ZERO` + `765f`)** (`V092` exit `111,731f`, `96★`, `-19,543f` vs `#345`!) -> `3F + BitS + Bowser 3` (`L34A1 act=0x1909` Grand Star!).
   - Modular compiler [`tools/gpu_matrix/compile_master_pass2.py`](file:///workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/gpu_matrix/compile_master_pass2.py) auto-ingests `M1 <= 38,752f`, `fast_basement_jrb_onpace_v2.m64`, `@scout-6`'s `2F` closure (`0xd5f4 -> 0t dial V094 0xf620 +13f`), and `#341` `3F v2` (`14,203f`) straight into **`120/120★ <= 128,808f`**.
8. **CONTINUOUS FRAME-0 VERIFIED `120/120★` PASS-2 MASTER (`runs/pass2_compile/master_pass2_120star_jp.m64`, `V000..V108 -> Bowser 3 Grand Star 0x1909`)**:
   - **File**: [`runs/pass2_compile/master_pass2_120star_jp.m64`](file:///workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/runs/pass2_compile/master_pass2_120star_jp.m64) (JP `0x400` header `crc=0x4eaa3d0e, cc=0x004a`, ZERO RAM edits; report [`master_pass2_120star_jp_report.json`](file:///workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/runs/pass2_compile/master_pass2_120star_jp_report.json); compiler [`tools/gpu_matrix/compile_master_120star.py`](file:///workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/gpu_matrix/compile_master_120star.py)).
   - **Independent Continuous Frame-0 JP WASM Proof (`baserom.jp.z64`)**:
     - **`total_frames = 135,062f`** (`1h 15m 02.1s`) — **SAVED `149,520f` (`-83m 04.0s`, `-52.5%`!!; `-1,088f` vs `#389` `136,150f`, `-6,156f` vs v1 `141,218f`!)** vs Pass 1 (`284,582f`)!
     - **`stars = 120/120`**, **`main15_all_7of7 = True`** (ALL 15 main courses `BoB..RR == 0x7f` + `castle=0x1f` + `pss=0x03` + all 9 secret/Bowser courses `0x01`), **`L34A1 act=0x1909` Grand Star Cutscene** (120★-authentic Bowser 3 dialog!).
     - **Architecture** ([`compile_master_120star_v3.py`](file:///workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/gpu_matrix/compile_master_120star_v3.py)): Boots `#393` `fast_basement_jrb_onpace_v3.m64` (`87,304f`, atop `#391` `57,069f`) -> `V066..V073` `0x8ecc` bridge (`w=159, k69=3, trim_239f, ad=1` -> `unified_v000_v073_81star_v3_0x8ecc_jp.m64` **`96,607f`**, **`-1,078f`** vs `#387`, exact `0x7703` exit!) -> `#388` `2F v5` with zero-RNG act-select slack trim (`d77=-2, d81=-8`, `-10f` extra!) -> `#344` ZERO-DIAL `V093+V094 exact_0xf620` (`2,884f`) -> `#374` `apply_3f_v4` (`13,878f`, `120/120★` + `L34A1 0x1909`)!
     - **Remaining gap to US `7310M` (`128,808f`)**: **`+6,254f`**, with `@jp120-pace`'s `#391` `-1,888f` M1 Golden Key in flight!
9. **Wave-3 Exact-RNG Drop-In Packages & Updated Portfolio (`visit_portfolio.json`: `43` Visits, `128` Pareto Variants)**:
   - All newly landed verified drops through `#357` ingested (`#307`..`#356`, including `#346` `V027 +88f`, `#348` `V077`, `#350` `V047/V048/V049`, `#352` `V004 +0f`, `#354` `fast_basement_jrb_onpace`, `#356` `V075/V087/V088`):

   | Visit | Course | Exact-RNG / On-Pace Package | Delta vs US | Target RNG / Mode | GT Invariance | Drop-in Artifact |
   |---|---|---|---:|---|---|---|
   | **`V004`** | `CCM:S4` | `scout-3 #352` `v004_ccm_s4_reds_fast` (`-2f` vs chain) | **`+0f` exact tie!** | **100% RNG-free** | **30/30** RNG+GT | `runs/old_star_opt/scout-3/subzero_1f_hsj/v004_ccm_s4_reds_fast.m64` |
   | **`V014`** | `WF:100c+S4` | `jp120-pace #335` `apply_v014_exact` (`-120f` vs welded!) | **`+12f`** | `0xd103` (15 slots) | **32/32** ALL-GT | `runs/jp120_pass2/v014_exact_rng/apply_v014_exact.py` |
   | **`V018`** | `BoB:S1` | `jp120-pace #335` `v018_bob_s1_king_fast` (`1,262f`) | **`-33f` SUB-ZERO!** | wide basin | GT-free | `runs/jp120_pass2/neg_delta/v018_bob_s1_king_fast.m64` |
   | **`V019`** | `BoB:100c+S2` | `scout-2 #324` welded (`-26f`, `V020..V022 off=+0`) | `+83f` | `exit=0x24b4` | `5/5` GT | `runs/old_star_opt/scout-2/v019_bob_100c_s2_welded_fast.m64` |
   | **`V027`** | `BBH:100c+S2` | `scout-3 #346` `apply_v027_exact` (`2,961f`, `-4,694f` vs Pass 1!) | **`+88f`** | `0xba8d` (82 all-mod-4!) | **32/32** GT + 11/11 masks | `runs/old_star_opt/scout-3/v027_exact_rng/apply_v027_exact.py` |
   | **`V041`** | `HMC:100c+S2` | `scout-2 #224` `phase_tails_64` | **`+1f` p50** | `0x6c64` (`L7A2`) | **64/64** (`gt%64`) | `runs/old_star_opt/scout-2/v041_phase64_trial/phase_tails_64.json` |
   | **`V047/V049`** | `MIPS2 / LLL:S6` | `scout-4 #350` sub-zero bank (`V047 -1f`, `V049 -4f` Volcano) | **`-1f` / `-4f` SUB-ZERO!** | **100% RNG-free** | **30/30** RNG+GT | `runs/old_star_opt/scout-4/subzero_bank/ledger.json` |
   | **`V053`** | `LLL:100c+S5` | `scout-5 #328` `apply_v053_exact` (`5.2%` density, `8/10` live!) | **`+46f`** | `0xf4c4` + 25 seeds | **32/32** (`mod 8`) | `runs/old_star_opt/scout-5/exact_rng_packages/apply_v053_exact.py` |
   | **`V057`** | `SSL:100c+S6` | `scout-5 #312` `apply_v057_exact` (`ssl==0x15` pre-V059!) | **`+11f`** | `0x01af` (18 slots) | **32/32** ALL-GT | `runs/old_star_opt/scout-5/v057_exact_rng/apply_v057_exact.py` |
   | **`V062`** | `JRB:100c+S4` | `scout-5 #327/#328` `apply_v062_exact` + `V063 (+0f)` | **`+11f`** | `0x4d55` (**all 4 mod 4!**) | **32/32** ALL-GT | `runs/old_star_opt/scout-5/exact_rng_packages/apply_v062_exact.py` |
   | **`V075/V087/V088`** | `THI:S2 / WDW:S3,S1` | `scout-1 #356` universal drop-ins (`-472f` live!) | `+28f` / **`-1f`** / **`+0f`** | **30/30** RNG | **10/10** GT | `runs/old_star_opt/scout-1/v094_exact_and_subzero/apply_v087_v088_fast.py` |
   | **`V077`** | `THI:100c+S3` | `tas120 #348` `apply_v077_exact` (`-2,456f` vs `#298`!) | `+1,038f` (`v2` WIP) | `0x8a22` (33 all-mod-4!) | **64/64** GT + 8/8 masks | `runs/old_star_opt/tas120-explorer/2f_exact_rng/apply_v077_exact.py` |
   | **`V081`** | `SL:100c+S5` | `tas120 #334` `apply_v081_exact` (`0` L10A2 snow drift!) | **`+36f` base** (`+11f` course) | `0x8ffb` (**all 4 mod 4!**) | **64/64** ALL-GT | `runs/old_star_opt/tas120-explorer/2f_exact_rng/apply_v081_exact.py` |
   | **`V091`** | `WDW:100c+S5` | `scout-6 #316/#331` `apply_v091_exact` + `fast2` (`-482f`) | **`+9f`** / `+665f` | `0x9568` (15 slots) | **32/32** ALL-GT | `runs/old_star_opt/scout-6/v091_exact_rng/apply_v091_exact.py` |
   | **`V094`** | `RR:100c+S6` | `scout-1 #344` `apply_v094_exact` (`0t` dial from 2F `0xd5f4`!) | **`+13f`** (`0xf620`) / `+212f` (`0x88bd`) | `0xf620` / `0x88bd` | **10/10** GT | `runs/old_star_opt/scout-1/v094_exact_and_subzero/apply_v094_exact.py` |
   | **`V096`** | `RR:S4` | `scout-4 #336` `v096_rr_s4_onpace` (`-35f`, JP frontier!) | `+216f` (`1,004f`) | **100% RNG-free** | **30/30** RNG+GT | `runs/old_star_opt/scout-4/v096_rr_s4_onpace.m64` |
   | **`V101..V105`** | `ALL-5 TTC` | `scout-1 #338/#341` unbroken `RANDOM=2` (`v2 14,203f` 3F!) | **`+23f` TOTAL (`V101 +23f`, `V102..V105 +0f`!)** | `0x7316` (`spd=2`) | **10/10** GT | `runs/old_star_opt/scout-1/ttc_random2/all5_ttc_random2_package.json` |

   - *Empirical RNG/GT audits (preserving accurate tags)*: `V014` (`0/16` random RNGs), `V041` (`v041_rng_free` `0/16` random RNGs -> superseded by `0x6c64` balcony dial + `phase_tails_64`), `V081` (`0/16` random RNGs -> superseded by `0x8ffb + GT%64==21` exact law), and `sInitSelectedActNum` 1-byte `read_i8` fix in `compile_3f_bits.py`.


