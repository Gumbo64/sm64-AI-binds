# US `SL:100c+S5` `k=42` Single-Cutscene Mystery & Full-Game Downstream Propagation Audit

Branch: `neon/us-sl-k42-m14f-close` (worktree `/tmp/squad_wt/wt-neon-us-sl-k42-m14f`, base `ece9564`).  
Baseline: `runs/ds_swarm/shared_notes/us_v135_cf4_120star_128778_nosave_v083R_267170_FRAMES_WR.m64` (US ROM, `cf & 4 == 4`, Frame-0 verified `128,778f`).  
No `atlas_search` was launched (`--dry-run --no-gpu` only), port `18099` was untouched, no tracked Rust files were modified, and no RAM-edited `.m64` was exported.

---

## 1. Executive Summary

1. **Exact Root Cause Solved — Why `101,930 -> SL:7` Took `+248f` (`f102,178`) Instead of `v135`'s `+103f` (`f102,047`):**
   - **`us_v125b_k42_c100_rc8_single_cutscene_101930_VERIFIED.m64` is NOT a single-cutscene merge.** All four even-parity `98c -> 100c` Red #8 seeds (`seed_k42_c98_rc7_101920.m64`, `us_v125b_k42_c100_rc8_single_cutscene_101930_VERIFIED.m64`, `us_v125b_k42_c100_rc8_jump_101930_VERIFIED.m64`, `us_v125b_m22f_k42_sl7_rc8_102076_VERIFIED.m64`, plus `astra_k42_direct_sl7_102032_cf4.m64`) trigger **TWO serial star-spawn cutscenes totaling `216f`** (`101f` for `100cStar` + **`115f` for `RedStar`**) vs `v135`'s **single `101f` merged cutscene** (`+115f` unavoidable penalty).
   - **Exact SM64 Engine Law (`dt = F_100c - F_red8`):**
     * Collecting Red #8 on frame $F_{\text{red8}}$ sets `RedStarCtrl` (`s62`, `beh=0x7fb1f0`, `oActiveFlags = 0x0101` — **no** `ACTIVE_FLAG_INITIATED_TIME_STOP` bit `0x20`) to `oAction = 1, oTimer = 0`. It must tick **4 un-stopped frames** (`t=0,1,2,3`) before spawning `RedStar` (`beh=0x7fb1c0`, `af=0x0121`) on frame $F_{\text{red8}} + 4$.
     * Collecting coin #100 on frame $F_{100}$ immediately spawns `100cStar` (`beh=0x7f79a0`, `af=0x0121`) and sets `gTimeStopState = 0x4a` (`TIME_STOP_ENABLED | TIME_STOP_MARIO_AND_DOORS | TIME_STOP_ALL_OBJECTS`, `cs=173`) for **101 frames**.
     * **If $\Delta t \in \{0, 1, 2, 3\}$ (including `98c -> 100c` on Red #8, $\Delta t = 0$):** `100cStar` freezes `RedStarCtrl[s62]` at `a=1, t=0` for the entire `101f` cutscene. When `ts` clears (`f=102,031`), `RedStarCtrl` resumes, ticks `t=1,2,3` (`f=102,032..102,034`), and spawns `RedStar` on `f=102,035` (`ts=0x4a, cs=176`), imposing a **mandatory second `115f` freeze (`f=102,035..102,149`)**. Total freeze = **`216f` (`+115f` tax)**.
     * **ONLY $\Delta t = +4$ (`97c -> 99c` on Red #8 at $F_{\text{red8}}$, then `99c -> 100c` on a separate yellow coin at EXACTLY $F_{\text{red8}} + 4$, as `v135` does at `f=101,939 -> f=101,943`):** `RedStar` (`af=0x0121`) and `100cStar` (`af=0x0121`) both spawn on the exact same frame and run **in parallel inside one `101f` `ts=0x4a` window**.
     * **If $\Delta t \ge +5$:** `RedStar` plays first (`115f`), then `100cStar` plays second (`77f`), totaling **`192f` (`+91f` tax)**.
   - **No Loophole Exists from `seed_k42_c98_rc7_101920.m64`:**
     * Coin count is monotonic (`c=98, rc=7` at `f=101,920`), so $\Delta t = +4$ is unreachable.
     * Pressing `A` on `f=102,031..102,034` grabs `SL:7` at `f=102,034` (`+104f`) on both `single_101930` and `jump_101930`, yet `RedStar` STILL triggers `ts=0x4a, cs=176` (`115f`) on `f=102,035..102,149`, delaying `ACT_STAR_DANCE_NO_EXIT` start to `f=102,179..102,182` (`+131f..+134f` behind `v135`'s `f=102,048`).
     * Even under a diagnostic teleport placing Mario into `ACT_STAR_DANCE_NO_EXIT` (`0x00001307, cs=175`) on `f=102,034` **before** `RedStar` spawns on `f=102,035`, `RedStar`'s `ts=0x4a` (`TIME_STOP_MARIO_AND_DOORS`) still freezes `action_timer=1` inside the star dance for all `115f` (`f=102,035..102,149`).
     * Secondary cause of host 5m run's `+248f` (`f=102,178`): on `single_101930`, Mario is grounded at `fv=59.4, y=1062.2` while `100cStar` sits `+245u` above at `(4704, 1307, -5220)`. During the 3 playable frames (`f=102,032..102,034`) before `RedStar` freezes the game, Mario overshoots to `x=4923` and must turn back after `f=102,150`, adding `+28f` on top of the unavoidable `+115f` second cutscene (`L6A2 @ f102,584`, `+203f` behind `v135`).
     * **Verdict:** Stop all searches from `seed_k42_c98_rc7_101920.m64` / `single_101930` / `jump_101930` / `sl7_102076`. Physical `L6A2` floor from any `c=98, rc=7` seed at `f=101,920` is `>= f102,481` (`>= +100f` behind `v135`'s `f=102,381`).

2. **How `k=42` Actually Wins `-14f..-22f` (`L6A2 <= f102,367`):**
   - `k=42` (`seed_k42_30bags_101628.m64`) lands `22f` earlier than `v135` (`f=101,628` vs `f=101,650`).
   - All 240 SL objects were audited within `3,200u` of Red #8 `(4750, 1061, -5230)`: eastern Spindrift `s29` (`beh=0x7f84c0`, `911.4u` west at `(3840, 1228, -5277)`) is the **only** coin-dropping object within `2,500u` (`s66` at `738u` is the Bob-omb Buddy, `s0/s4/s2/s3` are snow trees).
   - Therefore, winning with `k=42` requires reaching Red #6 with **odd parity (`93 -> 95`, `coins:95..95`) at `<= f101,812`** (WR `f=101,813`, `k=42` WR-pace `f=101,791`, current best odd-parity `k=42` is `astra_k42_pre1714_red6_101834_95c_cf4.m64` at `f=101,834`, `+21f`), then executing `v135`'s **odd-parity $\Delta t = +4$ Spindrift-coin single-cutscene merge** (`+568f` from Red #6 to `L6A2`).

3. **Downstream Propagation Verdict (`SL_S6_igloo` -> `V099 BitS+B3`, ALL 25 Post-`SL:100c+S5` Visits at $\Delta gt \in [-22..-1]$): GREEN LIGHT — ZERO `gt` MODULO BLOCKERS TO GRAND STAR!**
   - **24 / 25 visits (`SL_post2..V099_BitS_B3`) are `22/22` `gGlobalTimer`-invariant** across every single $\Delta gt \in [-22..-1]$.
   - **Continuous `V084_WDW_100c (f=109,350)` -> `V099_BitS_B3` Grand Star (`f=128,778`) passes `20/20` (`100%`) BIT-EXACTLY (`end_rng=0xe553`, `cf=0x4`) for EVERY $\Delta gt \in [0, -1..-22]$** when `V084` entry `rng == 0xf036` (painting-entry `rng == 0xdf76`) is preserved!
   - The **only** visit whose exit RNG shifts with $\Delta gt$ is snow-course `SL` (`SL_S6_igloo..SL_post5`), where `SL_S6_igloo` passes `72%` (`23/32`) at `-14f` / `69%` (`22/32`) at `-22f` and **`SL_post2, SL_post3, SL_post4, SL_post5, V082_WDW_S3, V083_WDW_S6` are all `100%` (`32/32`) RNG + `gt` invariant**!
   - **Stitching recipe for ANY `-1f..-22f` `SL:100c+S5` win:** splice `SL_S6_igloo..V083_WDW_S6` (9 castle hubs, 6 of them `100%` RNG-invariant, plus `V081` `97%` and `V080` `72%`) and dial `V084` painting-entry `rng == 0xdf76` (or `L6A2` `0xf036`) at **`0f` cost** in the `V082/V083/V084` castle hubs. From `V084_WDW_100c` onward, **all 16 remaining visits — including `WDW:100c`, `RR:100c`, all 6 `TTC` visits, `WMotR`, and `BitS+B3` — cascade straight to Grand Star at `0f` cost** (e.g. `-14f` -> **`128,764f`**, `-22f` -> **`128,756f`**)!

---

## 2. Measured Evidence Tables

### 2.1 SM64 Double-Star Cutscene Law (`dt = F_100c - F_red8`, Diagnostic WASM on `v135`)

| `dt` (`F_100c - F_red8`) | `F_red8` | `F_100c` | `time_stop != 0` Spans | Total Freeze | Delta vs `dt=+4` |
|---:|---:|---:|---|---:|---:|
| `0` (`98->100` on Red #8) | `101,939` | `101,939` | `(101939..102039, 101f)`, `(102044..102158, 115f)` | **216f** | `+115f` |
| `+1` | `101,939` | `101,940` | `(101940..102040, 101f)`, `(102044..102158, 115f)` | **216f** | `+115f` |
| `+2` | `101,939` | `101,941` | `(101941..102041, 101f)`, `(102044..102158, 115f)` | **216f** | `+115f` |
| `+3` | `101,939` | `101,942` | `(101942..102042, 101f)`, `(102044..102158, 115f)` | **216f** | `+115f` |
| **`+4` (`v135 WR`)** | **`101,939`** | **`101,943`** | **`(101943..102043, 101f)`** | **`101f`** | **`0f`** |
| `+5` | `101,939` | `102,059` | `(101943..102057, 115f)`, `(102059..102135, 77f)` | **192f** | `+91f` |
| `+6` | `101,939` | `102,059` | `(101943..102057, 115f)`, `(102059..102135, 77f)` | **192f** | `+91f` |

### 2.2 Trace Comparison: `v135 WR` vs Even-Parity `k=42` Seeds (Zero RAM Edits)

| Movie / Probe | Parity at Red #8 | Red #6 | Red #7 | `c=100` | Spawn Freeze | `SL:7` Grab | `SL:7` Dance Start..End | `SL:5` Grab | `L6A2` | Delta vs `v135` |
|---|---|---:|---:|---:|---:|---:|---|---:|---:|---:|
| `v135 WR` | Odd (`97->99->100`, `dt=+4`) | `101,813` | `101,831` | `101,943` | **101f** | `102,047` | `102,048..102,163` | `102,267` | **`102,381`** | `0f` |
| `host 5m best` (`single_101930`) | Even (`98->100`, `dt=0`) | `101,843` | `101,861` | `101,930` | **216f** | `102,178` | `102,192..102,307` | `102,470` | `102,584` | `+203f` |
| `single_101930` + `A@102031..34` | Even (`98->100`, `dt=0`) | `101,843` | `101,861` | `101,930` | **216f** | `102,034` | `102,182..102,297` | — | `>=102,515` | `>=+134f` |
| `jump_101930` + `A@102031..34` | Even (`98->100`, `dt=0`) | `101,843` | `101,861` | `101,930` | **216f** | `102,034` | `102,179..102,294` | — | `>=102,512` | `>=+131f` |
| `astra_k42_direct_L6A2` | Even (`98->100`, `dt=0`) | `101,839` | `101,858` | `101,928` | **216f** | `102,032` | `102,160..102,275` | `102,391` | `102,514` | `+133f` |
| `sl7_102076` | Even (`98->100`, `dt=0`) | — | — | `101,972` | **216f** | `102,076` | `102,204..102,319` | — | `>=102,537` | `>=+156f` |

### 2.3 Full 25-Visit Post-`SL:100c+S5` Downstream Propagation Table (`v135`, `f=102,381..128,778`)

| Visit | Frames (`v135`) | Pure `Δgt ∈ [-22..-1]` (ref RNG) | RNG Pass `Δgt=0` | RNG Pass `Δgt=-14` | RNG Pass `Δgt=-22` | Role in Propagation |
|---|---|---:|---:|---:|---:|---|
| `SL_S6_igloo` | `102,381..103,099` | `16/22` | `17/32` (53%) | `23/32` (72%) | `22/32` (69%) | Snow RNG shifts with `gt`; passes directly or 1f hub tweak |
| `SL_post2` | `103,099..103,736` | `22/22` | `32/32` (100%) | `32/32` (100%) | `32/32` (100%) | **100% invariant hub buffer** |
| `SL_post3` | `103,736..104,492` | `22/22` | `32/32` (100%) | `32/32` (100%) | `32/32` (100%) | **100% invariant hub buffer** |
| `SL_post4` | `104,492..105,059` | `22/22` | `32/32` (100%) | `32/32` (100%) | `32/32` (100%) | **100% invariant hub buffer** |
| `SL_post5` | `105,059..105,828` | `22/22` | `32/32` (100%) | `32/32` (100%) | `32/32` (100%) | **100% invariant hub buffer** |
| `V080_WDW_S1` | `105,828..107,177` | `22/22` | `23/32` (72%) | `23/32` (72%) | `23/32` (72%) | High-pass WDW buffer |
| `V081_WDW_S2` | `107,177..107,931` | `22/22` | `31/32` (97%) | `31/32` (97%) | `31/32` (97%) | Near-100% WDW buffer |
| `V082_WDW_S3` | `107,931..108,554` | `22/22` | `32/32` (100%) | `32/32` (100%) | `32/32` (100%) | **100% invariant (hub dial site)** |
| `V083_WDW_S6` | `108,554..109,350` | `22/22` | `32/32` (100%) | `32/32` (100%) | `32/32` (100%) | **100% invariant (hub dial site before `V084`)** |
| `V084_WDW_100c` | `109,350..111,439` | **`22/22`** | `0/32` (needle) | `0/32` (needle) | `0/32` (needle) | **Dial `in_rng=0xf036` / paint `0xdf76` here -> unlocks ALL 16 remaining visits!** |
| `V085_WDW_S5` | `111,439..112,209` | `22/22` | `32/32` (100%) | `32/32` (100%) | `32/32` (100%) | Cascades bit-exact from `V084` |
| `V086_RR_100c` | `112,209..115,067` | **`22/22`** | `0/32` (needle) | `0/32` (needle) | `0/32` (needle) | Cascades bit-exact from `V084` (`20/20`) |
| `V087_RR_S2` | `115,067..116,125` | `22/22` | `32/32` (100%) | `32/32` (100%) | `32/32` (100%) | Cascades bit-exact |
| `V088_RR_S4` | `116,125..116,870` | `22/22` | `8/32` (25%) | `8/32` (25%) | `8/32` (25%) | Cascades bit-exact |
| `V089..V092` | `116,870..120,030` | `22/22` | `32/32` (100%) | `32/32` (100%) | `32/32` (100%) | Cascades bit-exact |
| `V093..V097 TTC` | `120,030..124,303` | **`22/22`** | `0/32` (needles) | `0/32` (needles) | `0/32` (needles) | Cascades bit-exact from `V084` (`20/20`) |
| `V098_WMotR` | `124,303..125,778` | `22/22` | `32/32` (100%) | `32/32` (100%) | `32/32` (100%) | Cascades bit-exact |
| `V099_BitS_B3` | `125,778..128,778` | **`22/22`** | `32/32` (100%) | `32/32` (100%) | `32/32` (100%) | **Grand Star bit-exact (`end_rng=0xe553`, `20/20` continuous from `V084`)** |

---

## 3. Ready-to-Launch `atlas_search` Commands (`--dry-run --no-gpu` Verified)

Run from `sm64-AI-binds/venturi/` (remove `--dry-run --no-gpu` on host to auto-link `:18099`):

```bash
SHARED=runs/ds_swarm/shared_notes
WR=$SHARED/us_v135_cf4_120star_128778_nosave_v083R_267170_FRAMES_WR.m64

# 1. Stage 1 (PRIMARY -22f TARGET): Odd-parity k=42 meadow -> Red #6 (93->95) <= f101,812 (WR f101,813, k42 pace f101,791)
python3 tools/venturi_cli.py run engine/atlases/star120_us.json 10 \
  --rom us --threads 16 \
  --seed $SHARED/seed_k42_30bags_101628.m64 \
  --out runs/neon_k42_odd_red6 \
  --trial-from 101628 \
  --trial-goal 'coins:95..95@10.1+box:-574,900,-5374,-484,1150,-5284' \
  --expect-stars 89 \
  -- --guide-m64 $WR --guide-from 101650 --guide-to 101815 --corridor off \
     --only-kinds Coins::ShellMeadowSweep,Shell::Drive --max-save-mb 256 --ts-frontier

# 2. Stage 2 (Run once Stage 1 produces odd-parity 95c Red #6 <= f101,812; validated here on astra's f101,834 template)
python3 tools/venturi_cli.py run engine/atlases/star120_us.json 10 \
  --rom us --threads 16 \
  --seed <STAGE1_ODD_RED6_LE_101812.m64> \
  --out runs/neon_k42_odd_stage2 \
  --trial-from <STAGE1_LEN> \
  --trial-goal 'stars:91@6.2+SL:5+SL:7' \
  --expect-stars 91 \
  -- --guide-m64 $WR --guide-from 101813 --guide-to 102385 \
     --max-save-mb 256 --ts-frontier --ts-arrivals

# 3. Optional In-Place Polish on v135 East Turnaround (tests -1..-3f Spindrift scatter vx=9.42->10.00)
python3 tools/venturi_cli.py run engine/atlases/star120_us.json 10 \
  --rom us --threads 16 \
  --load-m64 $WR \
  --out runs/neon_v135_sl_east_polish \
  --speed-from 101831 \
  --trial-goal 'stars:91@6.2+SL:5+SL:7' \
  --expect-stars 91 \
  -- --speed-to 102385 --corridor off --speed-explore 0.5 \
     --max-save-mb 256 --ts-frontier --ts-arrivals
```

---

## 4. Reproducible Scripts Added

- `venturi/tools/sl_k42_m14f_diag.py` — frame-by-frame US WASM comparison of `v135`, host 5m `best.m64`, `single_101930`, `jump_101930`, `sl7_102076`, and `astra_k42_direct_L6A2`.
- `venturi/tools/us_sl_k42_m14f_audit.py` — reproducible CLI for Experiment 0 (`--cutscene-law`), Experiment 1 (zero-RAM-edit `seed_k42_c98_rc7_101920` / `jump_101930` jump sweep), Experiment 2A/2B/2C (full 25-visit post-SL propagation audit), and Experiment 2D (`--v084-chain`, `20/20` bit-exact `V084..V099` Grand Star verification).
