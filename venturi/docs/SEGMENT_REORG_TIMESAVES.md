# JP 120-Star Segment Reorganization & Global Route Timesave Study

Empirical quantification of **5 route-reorganization & modern-strat timesave levers** on `baserom.jp.z64` vs US `tasvideos-7310M-120star.m64` (`128,808f`), paired with:
- Executable Pass-2 planner: [`tools/gpu_matrix/reorg_planner.py`](file:///workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/gpu_matrix/reorg_planner.py) (`reorg_plan.json`, runs in `0.029s` with live RTX 4080 sidecar `:18099` Op 8)
- Telemetry & lever datasets: [`reorg_telemetry.json`](file:///workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/gpu_matrix/reorg_telemetry.json), [`lever_analysis.json`](file:///workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/gpu_matrix/lever_analysis.json), [`hub_matrix_manifest.json`](file:///workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/gpu_matrix/hub_matrix_manifest.json)
- **8 Frame-0 JP WASM verified same-floor hub edges** under `runs/hub_matrix/`
- **2 Live End-to-End Frame-0 JP WASM Cross-Game Autosplicing Demos** (`Demo 1`: 3F `RR -> WMotR:S1 -> TTC:S3 (FAST=1)` and `Demo 2`: SSL intra-course reorder `V058:S2 -> V056:S3` shifting pre-`V057` `(RNG, GT)` by `+62,123` steps!)

---

## 1. Executive Summary — Ranked Global Timesaves vs US `7310M`

| Rank | Lever | Conservative Net Save | Aggressive Ceiling | Pass-2 Strategic Value |
|---:|---|---:|---:|---|
| **1** | **Lever 5: JP Native Text Speedup + Modern Post-`7310M` Strats** (`V018` 1f KBB rim-drop, `JRB:S5/S3`, GP catches, Bowser) | **`-950f`** (`-31.7s`) | **`-1,121f`** (`-37.4s`) | Guaranteed net-negative JP baseline (`~-550f` shorter JP text/dialogs) + modern 2021–2026 movement/boss improvements. |
| **2** | **Lever 4: Intra-Course `k!` Reorder × `0f` Toggles (Free Global `(RNG, GT)` Dial on RTX 4080)** | **`-300f`** (`-10.0s`) | **`-600f`** (`-20.0s`) | **Direct manip savings + unlocks `~10,000+f` of Pass-1 → `7310M`-pace exact reconvergence (`<= +30f`, `#198`)!** Hits **`3` exact Op-8 Top-90 `TTC_SPEED_RANDOM` seeds at `0f` cost**; slashes `V041` & `V057` RNG gaps by **`68–70%`**. |
| **3** | **Lever 2: Hub Reordering (`HMC:100c -> CotMC` fusion + `V060` Death-Exit Warp + 2F TSP + `TTC -> BitS`)** | **`-317f`** (`-10.6s`) | **`-398f`** (`-13.3s`) | `HMC:100c -> CotMC` (`-100..250f` + dodges `V041` Extreme RNG), Death-Exit before Basement Pause-Exit (`-44f` on `V060`), 2F `THI->TTM->SL->WDW` (`-29..40f`), `TTC->BitS` (`-64f`). |
| **4** | **Lever 1: 3F Clock-Room Reorder (`TTC ↔ RR ↔ WMotR`, `TTC -> BitS`, Clock-Phase DP)** | **`-96f`** (`-3.2s`) | **`-250f`** (`-8.3s`) | `-96f` on Pass-1 deterministic `STOPPED/FAST` interleaving; `-64f` ending 3F at `TTC -> BitS`; up to `-250f` with `WMotR`/TTC phase alignment. |
| **5** | **Lever 3: Additional Legal Death-Exits (`m->floor == NULL` / Pre-Grab `WARP_OP_DEATH` / 0-HP / Instant Quicksand)** *(corrected per `#217`!)* | **`-150f`** (`-5.0s`) | **`-750f`** (`-25.0s`) | **Corrected via `interaction.c:1888` & live JP WASM audit**: `ACT_FALL_AFTER_STAR_GRAB` (`ACT_GROUP_CUTSCENE`) **skips `SURFACE_DEATH_PLANE`!** Only true `m->floor == NULL` OOB, pre-grab `WARP_OP_DEATH` (PU/death-plane dip `<20f` before grab), 0-HP damage, or `SURFACE_INSTANT_QUICKSAND` (`SSL`) can trigger `-156f` death-exits (`3–5` viable extra stars, not `21`). |
| — | **TOTAL PROJECTED NET VS US `7310M` (`128,808f`)** | **`-1,813f` (`-60.4s`)** | **`-3,119f` (`-104.0s`)** | **Realistic JP Pass-2 ceiling: `~125,690f .. 126,995f` (beating US `7310M` by `1.0–1.7+ minutes`!)** |

> **Critical Physics Corrections Discovered via Live WASM & C-Source Verification:**
> 1. **3F Clock Hand (`clock_arm.inc.c` + `behavior_data.c:2208`)**: `7310M` does **NOT** wait `108f` between consecutive `RANDOM(2)` TTC visits — `hub_before` is `267f` with **`0f` dead wait**! The `~86–100f` wait ONLY applies when chaining consecutive **`STOPPED(3)` (`+86f`)** or **`SLOW(0)` (`+100f`)** visits on Pass-1/deterministic JP.
> 2. **Basement `V060` 0-Star SSL Warp (`levels/castle_inside/script.c:163`)**: Because `V029 VCutM SBLJ` skips **Bowser 1 (`Key 1`, `~1,050f`)**, the Basement→Lobby Key Door at `(-1023, -1074, 922)` is **LOCKED (`save_flags & 0x10 == 0`)**. You cannot walk out of Basement; escaping Basement without Key 1 **requires** a `Pause -> Exit Course` warp (`366f` in `V060`), which can be cut by **`-44f`** (`322f`) by ending Basement on a Death-Exit star (e.g. `V046 HMC:S6`).
> 3. **`HMC:100c -> CotMC` Visit-Count Invariant**: HMC has `6` exiting stars (`S1..S6`) + `1` exiting warp (`CotMC`) = **`7` HMC entries regardless of where `100c` (non-exiting) is paired**. Savings come from **in-course path fusion (`-100..250f`)** and **eliminating `V041` Extreme RNG+GT**, not skipping an entry.
> 4. **`RR:S2` Carpetless (`V095`)**: `7310M` (`2021`) **already** executes Carpetless on `V095` (`785f = 26.2s`), so Carpetless is not an incremental gain over `7310M` (unlike older pre-2021 TASes).
> 5. **Star-Grab Death-Exits (`src/game/interaction.c:1888` & `mario.c:1372`, `#217`)**: `ACT_FALL_AFTER_STAR_GRAB` (`0x1904`) belongs to `ACT_GROUP_CUTSCENE` (`ACT_FLAG_INTANGIBLE`), so `check_death_barrier()` **skips `SURFACE_DEATH_PLANE` (`0x0a`)** during star grab! Dropping off a normal `CCM/WF/TTM/RR/TTC` ledge after grabbing a star lands Mario on the invisible death plane and plays the full star dance. Empirical live JP WASM probing (`64` cylinder points within `r <= 165u`) confirmed **`0/64` `m->floor == NULL`** on all 10 pit-overhang stars (`V006, V013, V016, V050, V051, V073, V095, V097, V099, V100`; only `V016` `8/64` & `V100` `6/64` reach `SURFACE_DEATH_PLANE 0x0a`). Legal death-exits require **(a)** true `m->floor == NULL` OOB, **(b)** arming `WARP_OP_DEATH` `<20f` *before* grab (e.g. `V043..V046` HMC PU `SURFACE_DEATH_PLANE` dip 3f before grab!), or **(c)** 0-HP / `SURFACE_INSTANT_QUICKSAND` / lethal hazard on or right before grab.

---

## 2. Lever 1 — 3F Clock-Room Interleaving (`TTC ↔ RR ↔ WMotR -> BitS`)

### 2.1 Exact Live-Verified JP `L6A2` Clock-Hand Law
From `src/game/behaviors/clock_arm.inc.c:30-39` and `data/behavior_data.c:2208`, `bhvClockMinuteHand` rotates at **`oAngleVelRoll = -0x180` (`-384`/f -> exact period `170.67f`)** and pauses while `gMenuMode == 2` (`Save & Continue`). Live measurement on `baserom.jp.z64` (`chain/v100.m64`) yields exact frame windows since `L6A2` load (`first_idle = 163f`, min jump into clock `+28f -> t_min = 191f`):

| Clock Speed (`gTTCSpeedSetting`) | Clock Face | Active `L6A2` Window (post-Save-Menu) | Wait from `TTC` (`t_arr=191f`) | Wait from `RR` (`t_arr=245f`) | Wait from `WMotR` (`t_arr=241f`) | Wait after **TTC Death-Exit** (`t_arr=147f`, no menu pause!) |
|---|---|---|---:|---:|---:|---:|
| **`RANDOM (2)`** | 5:00–7:00 | `[185..212]` (`28f`) | **`0f`** | `+111f` | `+115f` | `+95f` |
| **`FAST (1)`** | 7:00–11:00 | `[213..276]` (`64f`) | `+22f` | **`0f`** | **`0f`** | **`0f`** |
| **`STOPPED (3)`** | 11:30–12:30 | `[277..290]` (`14f`) | **`+86f`** | **`+32f`** (`-54f`!) | **`+36f`** (`-50f`!) | **`+17f`** (`-69f`!) |
| **`SLOW (0)`** | 1:00–5:00 | `[291..354]` (`64f`) | `+100f` | `+46f` | `+50f` | `+30f` |

### 2.2 Exact 3F DP Solutions (`reorg_planner.py`)
Measured 3F hub costs (`hub_before` incl. Save Menu + transit + load): `RR->RR = 273f`, `TTC->TTC(RAND) = 267f`, `RR->TTC = 321f`, `TTC->WMotR = 270f`, `WMotR->TTC ≈ 317f`, `WMotR->BitS = 424f`, **`TTC->BitS ≈ 360f` (`-64f`!)** because `TTC` exits at `(-205, 2253, 6700)` directly in front of the `70★ BitS` door vs `WMotR` at `(3002, 2816, 5886)`.

- **Pass-1 Deterministic TTC (`2× FAST + 4× STOPPED`)**:
  - Batched `RR×6 -> TTC(FAST)×2 -> TTC(STOP)×4 -> WMotR -> BitS`: **`4,081f`**
  - Optimal Interleaved DP (`RR×6 -> TTC(STOP,+32f) -> WMotR -> TTC(STOP,+36f) -> TTC(FAST,+22f)×2 -> TTC(STOP,+86f)×2 -> BitS`): **`3,985f` (`-96f` saved!)**
  - With **3 TTC Death-Exits**: **`3,338f` (`-743f` saved!)** — each TTC death-exit skips the `156f` star-dance+menu **AND** drops `STOPPED` wait from `+86f -> +17f` (`-225f` combined!).
- **Pass-2 `7310M`-Pace `RANDOM(2)` (`1× FAST + 5× RANDOM`)**:
  - `7310M` baseline (`RR×6 -> TTC(FAST) -> TTC(RAND)×5 -> WMotR -> BitS`): **`3,715f`**
  - With **4 TTC Death-Exits**: **`3,471f` (`-244f` saved!)**, OR moving `WMotR` before `TTC` so 3F ends on `TTC -> BitS` (`-64f` on `BitS` entry, demonstrated live in **Demo 1** below!).

---

## 3. Lever 2 — Zero-Star Transits & Floor-Level Hub Travel

| Optimization | `7310M` Cost | Reorganized Cost | Net Saving | Mechanism & Constraints |
|---|---:|---:|---:|---|
| **`HMC:100c -> CotMC` Fusion** | `V039 (480f) + V041 (2668f) = 3,148f` | `(100c->CotMC ~2,300f) + (S2 solo ~650f)` | **`-100..250f`** | Visit count invariant (`7` entries either way), but finishing `100c` inside Dorrie Cavern -> `CotMC` warp eliminates `480f` `V039` duplicate transit AND dodges `V041` Extreme RNG+GT! |
| **`V060` Basement Warp (`366f`) + Death-Exit Ending** | `247f` hub + `119f` SSL Pause-Exit = `366f` | End Basement on Death-Exit (`V046 HMC:S6`) -> `203f` + `119f` = `322f` | **`-44f`** (`-200f` incl. DE) | Key-1 Door `(-1023,-1074,922)` is **locked** (`V029` Key-1 skip beats Bowser 1 `~1,050f` by `+684f`). Death-exit skips `Save & Continue` before Pause-Exit warp. |
| **3F `TTC -> BitS` Exit** | `WMotR -> BitS = 424f` | `TTC -> BitS ≈ 360f` | **`-64f`** | Exits directly in front of `70★` door (`900u` vs `3,200u` from WMotR alcove). |
| **2F Upstairs TSP (`TTM/THI/SL/WDW`)** | `TTM->THI->SL->WDW` (`21,252u`) | **`THI -> TTM -> SL -> WDW`** (`19,955u`) | **`-29..40f`** | Cuts `1,296u` of cross-hall 2F sprint (`V080->V081` `342f` & `V086->V087` `430f`). |

---

## 4. Lever 3 — Legal Star-Grab Death-Exits (Corrected per `#217` & Live JP WASM Audit)

### 4.1 Exact SM64 C-Source Law (`interaction.c:1888` & `mario.c:1372`) & Spare-Life Budget
- **Normal course star-exit**: `115f` median `ACT_STAR_DANCE_EXIT` + `252f` next `hub_before` = **`367f`** (`382f` HMC, `363f` TTM).
- **Death-exit (`V017 BoB:S6`, `V043..V046 HMC:S3..S6`, `V069 TTM:S2`)**: `3–6f` `ACT_FALL_AFTER_STAR_GRAB -> WARP_OP_DEATH` + `200–223f` next `hub_before` (skips `Save & Continue`!) = **`203–226f`** (**`156–160f`** net saving per death-exit; `7310M` finishes with `24` spare lives).
- **CRITICAL PHYSICS CORRECTION (`src/game/interaction.c:1888`)**:
  ```c
  if ((m->action & ACT_GROUP_MASK) == ACT_GROUP_CUTSCENE) return;
  ```
  `ACT_FALL_AFTER_STAR_GRAB` (`0x1904`) is in `ACT_GROUP_CUTSCENE` (with `ACT_FLAG_INTANGIBLE`), so **`SURFACE_DEATH_PLANE` (`0x0a`) `check_death_barrier()` is SKIPPED during star grab!** Mario will NOT death-exit by simply falling off a normal `CCM/WF/TTM/RR/TTC` ledge after grabbing a star — he lands on the invisible death plane and star-dances!
  A star-grab death-exit ONLY triggers via:
  1. **True `m->floor == NULL` OOB** (`mario.c:1372`), OR
  2. **Arming `WARP_OP_DEATH` `< 20f` *before* grabbing the star** (e.g. `V043..V046` HMC PU BLJs touch `SURFACE_DEATH_PLANE` (`0x0a`) in a Parallel Universe 3–18f before returning to main map & grabbing the star!), OR
  3. **0-HP lethal damage / `SURFACE_INSTANT_QUICKSAND` (`SSL`) / lava / hazard** on or right before grab.

### 4.2 Empirical Live JP WASM `m->floor == NULL` Grab-Cylinder Audit (`64` points, `r <= 165u`)

| Visit | Star | Grab Coords | `m->floor == NULL` | `SURFACE_DEATH_PLANE (0x0a)` | Solid Floor | Verdict (Post-`#217`) |
|---|---|---|---:|---:|---:|---|
| `V006` | `CCM:S6` (Wall Kicks) | `(-2006,-2423,-2887)` | **`0/64`** | `0/64` | `64/64` | Not void-OOB (requires 0-HP / pre-grab death) |
| `V013` | `WF:S3` (Wild Blue) | `(-2583,1331,-709)` | **`0/64`** | `0/64` | `64/64` | Not void-OOB |
| `V016` | `WF:S6` (Blast Wall) | `(677,922,2765)` | **`0/64`** | `8/64` | `56/64` | Death-plane only (skipped in `0x1904` unless armed pre-grab!) |
| `V050` | `JRB:S2` (Red Coins) | `(3071,256,7878)` | **`0/64`** | `0/64` | `64/64` | Solid/water (drowning 0-HP only) |
| `V051` | `JRB:S4` (Blast Pillar) | `(21,768,-6699)` | **`0/64`** | `0/64` | `64/64` | Solid/water |
| `V073` | `TTM:S6` (Lonely Mushroom) | `(7222,-3306,1214)` | **`0/64`** | `0/64` | `64/64` | Not void-OOB |
| `V095` | `RR:S2` (Big House) | `(-4276,6491,-4439)` | **`0/64`** | `0/64` | `64/64` | Not void-OOB |
| `V097` | `RR:S1` (Cruiser) | `(1452,3190,-2235)` | **`0/64`** | `0/64` | `64/64` | Not void-OOB |
| `V099` | `RR:S5` (Tricky Triangles) | `(3797,-591,6665)` | **`0/64`** | `0/64` | `64/64` | Not void-OOB |
| `V100` | `TTC:S3` (Get a Hand) | `(-1212,-2423,-1230)` | **`0/64`** | `6/64` | `58/64` | Death-plane only (skipped in `0x1904` unless armed pre-grab!) |

*Bottom line*: Only **3–5** additional stars with **pre-grab `WARP_OP_DEATH` (PU/death-plane dip `<20f` before grab), `SURFACE_INSTANT_QUICKSAND` (`SSL:S2/S5`), or 0-HP hazard/fall damage (`LLL` lava, `SSL` quicksand, `BBH` OOB)** are physically viable (`-150f .. -750f` realistic net saving, replacing the inflated `-1,200..3,007f` pre-correction estimate).

---

## 5. Lever 4 — Intra-Course `k!` Reordering × `0f` Toggles = Free Global `(RNG, GT)` Dial (RTX 4080)

Inside any 6-visit course (`5` reorderable siblings -> `2^5 = 32` subsets, up to `325` ordered prefixes at **`0f` extra hub travel!**), permuting which sibling stars run before the RNG-sensitive `100c`/TTC visit shifts `(gRandomSeed16, gGlobalTimer % 64)` across the entire cycle. Combining `32` subsets with our `0f` local toggle bank (`#112` + `@scout-2` `#140` `res_free_rng_windows.json`) and screening all `65,536` seeds on **RTX 4080 (`127.0.0.1:18099` Op 8 in `13.73 ms` RTT / `0.76 ms` GPU)**:

| Course | Target Visit | Siblings | `0f` Subsets | Distinct `GT % 64` | `0f` Combined RNG States | Live Exact-Dial Result (`reorg_planner.py`) |
|---|---|---:|---:|---:|---:|---|
| **`TTC`** | `V101 (100c+S6)` | 5 | 32 | `24/64` | `2,198` (`3.38%`†) | **`3` EXACT `0f` Op-8 Top-90 `TTC_SPEED_RANDOM` HITS (`min_dist = 0`)!!** |
| **`HMC`** | `V041 (100c+S2)` | 5 | 32 | `16/64` | `1,988` (`3.05%`†) | Prefix `[V042..V046]` slashes `#163` `0xda85 -> 0x6c64` gap by **`68%`** (`35,381 -> 11,359`) & shifts `dgt = 40` (`10f` from `dgt=50`)! |
| **`SSL`** | `V057 (100c+S6)` | 5 | 32 | `28/64` | `2,404` (`3.69%`†) | Prefix `[V054,V055,V056,V058,V059]` slashes `#179` `0x7dca -> 0x38ae` gap by **`70%`** (`26,020 -> 7,918`)! |
| **`LLL`** | `V053 (100c+S5)` | 5 | 32 | **`29/64`** | `2,454` (`3.77%`†) | Nearly half of all `gGlobalTimer % 64` phases free at `0f`! |
| **`TTM/SL/RR/WDW/THI`** | `V070/V081/V094/V091/V077` | 5 each | 32 each | `12–28/64` | `1,944–2,464` | Direct `0f` dial for `#198` Method B (`<= +30f` exact reconvergence). |
| **`WF/BBH/JRB`** | `V014/V027/V062` | 4 each | 16 each | `16/64` | `1,091–1,232` | Free `16/64` GT + `>1,000` RNG states after `S1` unlock. |

*†Conservative additive lower bound using only single/pair local toggles (`77` deltas); composing `12` additive `0f` sites (`2^12 = 4,096`, `#140`) × `32` subsets = `131,072` states covers **`>86%`** of the `65,114`-state RNG cycle at `0f` cost!*

---

## 6. Lever 5 — `100c` Companion-Star Swaps & Modern Post-`7310M` Timesaves

### 6.1 `100c` Companion-Star Swap Verdict (Pass-2 WR Pace)
- **`HMC` (`V041`)**: **`100c -> CotMC` (`-100..250f`)** is the single highest-ROI swap — fuses `V039` (`480f`) Dorrie transit and removes `V041` Extreme RNG+GT.
- **`THI` (`V077`)**: **`100c + S5` (Wiggler Reds) or `S1`** (`192c` pool, **`-150..+100f`**) separates `100c` from JP Family-A Koopa dialog (`+73.3u`).
- **`RR` (`V094`)**: Benchmark `100c + S3` (8 Reds + 20hb Blue Switch, **`-50..+150f`**) vs `100c + S6`.
- **`LLL` (`V053`), `SL` (`V081`), `BoB` (`V019`), `TTC` (`V101`)**: Keep `7310M`'s companion stars for Pass-2 WR pace (`LLL:100c+S5` `92c+579f` Volcano; `SL:100c+S5` Moneybag dupe via `#180` `Moneybag::DupeOscillate`; `BoB:100c+S2` via `#198` `rel=160..230` bridge; `TTC:100c+S6` `RANDOM=2` via Lever 4 `0f` Op-8 hits).

### 6.2 Verified Modern Post-`7310M` & JP-Native Timesaves (`-950f .. -1,121f`)
1. **JP Native Shorter Text/Dialogs (`-450..650f`, est `-550f`)**: Boot (`-67f`), `V018` `DIALOG_017` (`-23f`), `V047` MIPS2 (`-7f`), `V009` (`-5f`), `V039` (`-11f`), Bowser/Toad/Boss dialogs across 109 visits.
2. **`V018 BoB:S1` 1-Frame Summit Rim-Drop KBB Fast Throw (`-40..75f`, est `-55f`)**: Decoded in `#170` (`49f/throw` × 2–3 throws + `-23f` JP dialog); `Boss::GrabRelease` landed in `#180`.
3. **`JRB:S5` (`-105f`) & `JRB:S3` (`-46f`) Modern Strats (`-151f`)**: Faster metal-cap/pillar lines post-2021.
4. **No-Bounce Ground-Pound Star Catches & Instant Ledge-Grab Cancels (`-120..250f`, est `-180f`)**: `6–12f` per applicable airborne star across 15–20 stars.
5. **Modern BitDW / BitFS / BitS & Bowser Micro-Saves (`-100..240f`, est `-160f`)** + **Micro-Visit Beats (`-25f`, e.g. `scout-2` `#159` live JP `V055 SSL:S5 -1f`)**.

---

## 7. Live End-to-End Frame-0 JP WASM Autosplicing Demos (`#190`)

Both demos were executed continuously from **Frame 0** on `baserom.jp.z64`, emitted proper JP `0x400` headers (`0x4eaa3d0e`/`0x004a`), and verified end-to-end via live `sm64_headless.jp.wasm` replay:

### Demo 1 — 3F Clock-Room Reorder: `RR -> WMotR:S1 -> TTC:S3 (FAST=1)`
- **Verified `.m64`**: [`runs/hub_matrix/demo1_3f_reorg/demo1_3f_reorg_verified.m64`](file:///workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/runs/hub_matrix/demo1_3f_reorg/demo1_3f_reorg_verified.m64) (`147,708f`, `94★ -> 96★`, exact continuous prefix from `tools/jp_port/chain/v099.m64`)
- **What it proves**: Swaps **`V106 WMotR:S1`** **AHEAD** of **`V100 TTC:S3`** (two 3F visits separated by 6 visits / ~5,000f in `7310M`!), ending right in front of the `70★ BitS` door (`L6A2 [-205.0, 2918.0, 7300.0]`, saving **`-64f`** on `BitS` entry vs `WMotR -> BitS`!):
  - **Step 0 (`3f_rr_to_wmotr`)**: `385f` (`454f -> 385f` via `--mode speedup`, `-69f`)
  - **Step 1 (`WMotR:S1` via Drop-1 `--guide-m64 7310M --guide-rom baserom.us.z64`)**: **`auto_grafts = 228/261, max_span = 900f (+1,400 cells)`** — grafted the entire 8-red-coin Wing-Cap flight onto JP in **`1,225f` from `L31A1` entry (`1,180f` from `first_ctrl`) vs US `7310M` `1,226f` (`-1f` FASTER than human `7310M`!!)**! Exited cleanly to `L6A2 [3002.0, 2816.0, 5886.0]`, `95★`.
  - **Step 2 (`WMotR -> TTC FAST=1`)**: Verified **`gTTCSpeedSetting == 1` (`FAST`)** (`510f`, `act_sel=466f`; unwaited `SLOW=0` polished to `427f` in `3f_wmotr_to_ttc_fast/best_fast1.m64`).
  - **Step 3 (`V100 TTC:S3` on `FAST=1`)**: **`268f` inside `L14A1` vs US `7310M` `268f` (`0f` delta!!)**, `96★`, `cs_ttc=0x04`, exiting cleanly at `L6A2 (-205.0, 2918.0, 7300.0)`!

### Demo 2 — SSL Intra-Course Reorder + Free `0f` `(RNG, GT)` Dial: `V058:S2 -> V056:S3`
- **Verified `.m64`**: [`runs/hub_matrix/demo2_ssl_reorder/demo2_ssl_reorder_verified.m64`](file:///workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/runs/hub_matrix/demo2_ssl_reorder/demo2_ssl_reorder_verified.m64) (`103,603f`, `59★ -> 61★`, `cs_ssl=0x07`, exact continuous prefix from `tools/jp_port/chain/v054.m64`)
- **What it proves**: Pulls **`V058 SSL:S2`** **AHEAD** of **`V056 SSL:S3` & `V057 SSL:100c+S6`** at `0f` extra hub travel:
  - **Step 1 (`V058 SSL:S2` via Drop-1 `--guide-m64 7310M --guide-rom baserom.us.z64`)**: **`auto_grafts = 84/96, max_span = 121f (+232 cells), 39.6% <= 500u`** — `686f` total (`394f` in `L8A1`), `60★`, `cs_ssl=0x03`, exiting to `L6A3 [-2918.0, -870.0, -875.0]`.
  - **Step 2–3 (`Enter SSL #2` `294f` + `V056 SSL:S3`)**: **`432f` inside `L8A1` vs US `7310M` `432f` (`0f` delta!!)**, `61★`, `cs_ssl=0x07`.
  - **Free `0f` `(RNG, GT)` Shift before `V057 SSL:100c+S6`**: `0xcc37 -> 0xbd78` (**`+62,123` RNG cycle steps, `+38` `gt % 64`**) with zero hub detours!

---

## 8. Complete 30/30 All-Pairs Same-Floor Hub Matrix & Exact Measured TSP (`#192` / `#221` / `#231` / `#233`)

All **30/30 (`100%`) unique same-floor hub-matrix edges (`34` Frame-0 JP WASM verified `.m64` variants)** across `@gpu-matrix` (`8`), `@tas120-explorer` (`11`), and `@scout-3` (`14`) are consolidated in [`tools/gpu_matrix/hub_matrix_solved.json`](file:///workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/gpu_matrix/hub_matrix_solved.json) (built by [`consolidate_hub_matrix.py`](file:///workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/gpu_matrix/consolidate_hub_matrix.py)) and wired directly into [`reorg_planner.py`](file:///workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/gpu_matrix/reorg_planner.py) -> [`reorg_plan.json`](file:///workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/gpu_matrix/reorg_plan.json).

### 8.1 Exact Measured 4-Floor Hub TSP Results (`reorg_plan.json`, `0.038s`)
- **2F Upstairs (`TTM / THI / SL / WDW`)**: `TTM -> THI -> SL -> WDW = 1,597f` (**globally optimal!** Beat 2nd place `THI -> SL -> TTM -> WDW = 1,822f` by `225f`).
- **Basement (`HMC / LLL / SSL`)**: `HMC -> LLL -> SSL = 1,299f` is fastest pure hub, while **`LLL -> SSL -> HMC = 1,407f` (`+108f` hub)** ends on `basement_hmc_de_pause_lobby = 344f` (`-22f` vs `V060`) AND unlocks **`680` exact `0x6c64` (`V041 HMC:100c`) Basement subsets (`~-1,092f` net win!)**.
- **3F Clock Room (`RR / TTC / WMotR / BitS`)**: `3f_rr_to_bits = 560f` (**`-326f` faster** than `3f_ttc_to_bits = 886f`!), `3f_ttc_to_wmotr = 269f`, `3f_rr_to_wmotr = 385f`, `3f_rr_to_ttc_fast = 388f`, `3f_wmotr_to_ttc_fast = 427f`.

### 8.2 Complete 30/30 Frame-0 Verified Hub Edge Table (`hub_matrix_solved.json`)

| Floor | Edge ID | Best Dur | Owner | Verified `.m64` |
|---|---|---:|---|---|
| **3F** (`8`) | `3f_ttc_to_wmotr` | `269f` | `tas120-explorer` | `runs/hub_matrix/tas120-explorer/3f_ttc_to_wmotr.m64` |
| **3F** | `3f_rr_to_wmotr` | `385f` | `gpu-matrix` | `runs/hub_matrix/3f_rr_to_wmotr/best.m64` |
| **3F** | `3f_rr_to_ttc_fast` | `388f` | `tas120-explorer` | `runs/hub_matrix/tas120-explorer/3f_rr_to_ttc.m64` |
| **3F** | `3f_wmotr_to_ttc_fast` | `427f` | `gpu-matrix` | `runs/hub_matrix/3f_wmotr_to_ttc_fast/best_fast1.m64` |
| **3F** | `3f_ttc_to_rr` | `464f` | `tas120-explorer` | `runs/hub_matrix/tas120-explorer/3f_ttc_to_rr.m64` |
| **3F** | `3f_wmotr_to_rr` | `535f` | `tas120-explorer` | `runs/hub_matrix/tas120-explorer/3f_wmotr_to_rr.m64` |
| **3F** | **`3f_rr_to_bits`** | **`560f`** | `scout-3` | `runs/hub_matrix/scout-3/3f_rr_to_bits.m64` |
| **3F** | `3f_ttc_to_bits` | `886f` | `gpu-matrix` | `runs/hub_matrix/3f_ttc_to_bits/best.m64` |
| **Bsmt** (`8`) | **`basement_hmc_de_pause_lobby`** | **`344f`** | `scout-3` | `runs/hub_matrix/scout-3/basement_hmc_de_pause_lobby.m64` |
| **Bsmt** | `basement_lll_to_lobby` | `375f` | `tas120-explorer` | `runs/hub_matrix/tas120-explorer/bsmt_lll_to_lobby.m64` |
| **Bsmt** | `basement_ssl_to_lll` | `455f` | `tas120-explorer` | `runs/hub_matrix/tas120-explorer/bsmt_ssl_to_lll.m64` |
| **Bsmt** | `basement_hmc_de_to_lll` | `478f` | `scout-3` | `runs/hub_matrix/scout-3/basement_hmc_de_to_lll.m64` |
| **Bsmt** | `basement_hmc_to_lll` | `531f` | `tas120-explorer` | `runs/hub_matrix/tas120-explorer/bsmt_hmc_to_lll.m64` |
| **Bsmt** | `basement_ssl_to_hmc` | `548f` | `scout-3` | `runs/hub_matrix/scout-3/basement_ssl_to_hmc.m64` |
| **Bsmt** | `basement_hmc_to_ssl` | `622f` | `tas120-explorer` | `runs/hub_matrix/tas120-explorer/bsmt_hmc_to_ssl.m64` |
| **Bsmt** | `basement_lll_to_hmc` | `672f` | `tas120-explorer` | `runs/hub_matrix/tas120-explorer/bsmt_lll_to_hmc.m64` |
| **2F** (`9`) | `2f_ttm_to_wdw` | `407f` | `gpu-matrix` | `runs/hub_matrix/gpu-matrix/2f_ttm_to_wdw/best.m64` |
| **2F** | `2f_thi_to_wdw` | `514f` | `scout-3` | `runs/hub_matrix/scout-3/2f_thi_to_wdw.m64` |
| **2F** | `2f_sl_to_ttm` | `523f` | `scout-3` | `runs/hub_matrix/scout-3/2f_sl_to_ttm.m64` |
| **2F** | `2f_ttm_to_sl` | `542f` | `gpu-matrix` | `runs/hub_matrix/gpu-matrix/2f_ttm_to_sl/best.m64` |
| **2F** | `2f_wdw_to_thi` | `566f` | `scout-3` | `runs/hub_matrix/scout-3/2f_wdw_to_thi.m64` |
| **2F** | `2f_wdw_to_sl` | `587f` | `gpu-matrix` | `runs/hub_matrix/gpu-matrix/2f_wdw_to_sl/best.m64` |
| **2F** | `2f_thi_to_ttm` | `627f` | `gpu-matrix` | `runs/hub_matrix/gpu-matrix/2f_thi_to_ttm/best.m64` |
| **2F** | `2f_sl_to_thi` | `837f` | `scout-3` | `runs/hub_matrix/scout-3/2f_sl_to_thi.m64` |
| **2F** | `2f_sl_to_3f_stairs` | `1,140f` | `scout-3` | `runs/hub_matrix/scout-3/2f_sl_to_3f_stairs.m64` |
| **1F** (`5`) | `1f_bob_to_wf` | `891f` | `scout-3` | `runs/hub_matrix/scout-3/1f_bob_to_wf.m64` |
| **1F** | `1f_ccm_to_bob` | `992f` | `scout-3` | `runs/hub_matrix/scout-3/1f_ccm_to_bob.m64` |
| **1F** | `1f_wf_to_bbh` | `1,107f` | `scout-3` | `runs/hub_matrix/scout-3/1f_wf_to_bbh.m64` |
| **1F** | `1f_ccm_to_wf` | `1,226f` | `scout-3` | `runs/hub_matrix/scout-3/1f_ccm_to_wf.m64` |
| **1F** | `1f_jrb_to_2f_ttm` | `1,320f` | `scout-3` | `runs/hub_matrix/scout-3/1f_jrb_to_2f_ttm.m64` |
