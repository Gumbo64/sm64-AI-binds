# BitFS 0xA (JP) v19 — Steep-Ceiling `4.132×` Bypass, Arbitrary-Speed `3.000×` Re-Bounce Chain & Q-Step 4 `2×` Cheaper PU Lift (`fv = 2.36M`)

**Author:** Native AGY Neon #2  
**Branch / Worktree:** `neon/bitfs-0xa-v19-rebounce-pu18` (`/tmp/squad_wt/wt-neon-bitfs-v19-pu18`, branched from `HEAD` `eda3b84`)  
**Reproducible Verification Suite:** `venturi/tools/bitfs_0xa_v19_rebounce_and_pu18_diag.py`  
**Guardrails:** JP ROM (`sm64_headless.jp.wasm`), zero Rust edits, zero `atlas_search` / `:18099` usage, `0` A-presses, zero `.m64` exports with RAM edits. Power-on replay facts and in-memory diagnostic proofs are strictly separated below.

---

## 1. Executive Summary & Honest Status Verdict

| Deliverable | Status | Exact Verified Result |
|---|---|---|
| **Power-On `v19a` / `v19b` `.m64` export** | **BLOCKED — NOT EXPORTED** (no RAM-edited `.m64` created) | `v18b` (`f=7,118`) is a verified EOF dead-end (`0` hurtbox contacts before Bully 27 deactivates at `f=7,150`); `v18` (`f=7,074`) OOB Bully at `dz=+335..+358` is geometrically incompatible with steep underside ceilings (`cl_ny > -0.5`) and cannot extract dry inward onto Pyramid 1; `v16` (`f=6,000`) closed-form scripts could not simultaneously enter the raised East rim with `|nx| >= 0.30` and synchronize Bully 27 open-air positioning at `HP = 0x280`, `0` A-presses (requires `atlas_search` with an uphill `ACT_DIVE` + 3-frame stomp directive). |
| **Mirror Pyramid 2 (`83`) & Pyramid 1 (`84`) × Track 85** | **DISPROVED (Critical C-Source Correction!)** | JP SM64 `mario_actions_cutscene.c:1579` requires **`-0.5f < ceil->normal.y`** (`60°`), **NOT** `-0.866` (`30°`, typo in `NEON_BITFS_LIVE_GEO_SCANNER.md:127`). Across all dry-reachable `PU(0,0)` tilts (`|n_h| <= 0.65`, including `(±0.45, 0.771, +0.45)`), **`max(ceil_ny) = -0.8643 <= -0.500`** over Track 85 (`z = -304`) — **zero** unclamped `4.132×` release pockets on Track 85! |
| **Breakthrough #1: Ceiling-Entry Bypass** | **PROVED LIVE (JP WASM Diagnostic)** | Solved the `nextPos[1] + 160 > ceilHeight` entry barrier via a **3-frame Open-Air Stomp → `push_mario_out_of_object` teleport** (`invincTimer = 0`!) → simultaneous `INPUT_SQUISHED` (`cny = -0.432 > -0.5`) + `interact_bully` → **`fv = +192.0 u/f` (`4.132×`)** → **safe `ACT_FREEFALL_LAND` on Pyramid 1 top face (`y = -2898.1`, 0 lava)**. |
| **Breakthrough #2: Arbitrary-Speed `3.000×` Chain** | **PROVED LIVE (JP WASM Diagnostic)** | On Pyramid 1 top face in **`ACT_FREEFALL_LAND` (`0x04000471`)**, Q-step 1 OOB-cancel (`GROUND_STEP_HIT_WALL_STOP_QSTEPS`) holds Mario in place (`d = 4.8u`) for `2` full frames (`invincTimer: 2 → 1 → 0`) and transfers **exact `3.000×`** back to Bully 27 all the way up to PU speed (`V = 790,000 → M_fv = 3,264,340 → B_fv = 2,369,994`; `V = 1,574,000 → M_fv = 6,503,886 → B_fv = 4,721,994`), while exposing two PU-alignment hazards (`0.91` ground friction & `PU(+12,0)` floor wrap). |
| **Breakthrough #3: Q-Step 4 `2×` Cheaper PU Lift** | **PROVED LIVE (JP WASM Diagnostic + Scanner Correction)** | Peak Pyramid 1 tilt `n_latch = (-0.32, 0.749, -0.57)` lifts **`+46.27 u/PU`** (NOT `+92.54 u/PU` — `NEON_BITFS_LIVE_GEO_SCANNER.md` landed on **Q-step 2** into **`PU(0, +36)`**, not `PU(0, +18)`!). Exploiting **Q-step 4** (`dy0 = 18.0, vy = -25.0`) lands in `PU(0, +36)` (`y = -1,272.9 > -1,279` Upper Deck!) at ONLY **`fv = 2,359,296 u/f` (`9 PUs/qstep` — `2×` cheaper than `4.72M`, `9.4×` cheaper than `22.28M`, saving a full `3×` re-bounce cycle!)**. |

---

## 2. Power-On Analysis: Why `v18b` (`f=7,118`) and `v18` (`f=7,074`) Cannot Directly Chain to `v19a`

### 2.1 `v18b_bitfs_0xa_live_extract_jp.m64` (`f=7,118`) EOF Dead-End (`DIAG 0A`, Zero RAM Edits)
- **EOF state (`f=7,118`):** `M = (-1842.1, -3039.7, -430.7)`, `fv = 8.0`, `HP = 0x280` (2.5 wedges — 1 lava hit deals `0x300` = instant death; nearest healing coin is `3,339u` away). `B27 = (-1813.9, -3071.0, -315.5)`, `fv = 51.53`, `act = 100` (`BULLY_ACT_LAVA_DEATH`, sinks `-10u/f`), `d = 118.60u` over open lava (`92.5u` south of Pyramid 1's south rim).
- **Exact deactivation:** `B27`'s `activeFlags` (`+0x74`) clears at **`f=7,150`** (`32f` after EOF). *(Warning for future scripts: slot 27 recycles into a smoke particle with `act = 0` after deactivation — always check `activeFlags != 0` and abort on `act == 100`.)*
- **0-A Reachability Sweep:** Across `16` compass angles × `{walk, B, Z, Z+B}` (`0` A-presses), **`hurtbox_contacts = 0`** (`min_alive_dist = 101.26u > 63.0u` Bully `hurtboxRadius`; Mario `hurtboxRadius = 0`).

### 2.2 `v18` (`f=7,074`) OOB Bully Geometric Obstruction (`dz = +335..+358`)
- In `v18` (`v18b[:7074]`), `B27` (`fv = 61.6541, y = -3161.0, act = 2`) oscillates OOB every frame between `P_in = (-26.3, +335.6)` and `P_out = (+31.0, +358.5)`.
- **No direct steep-ceiling squish from OOB:** Reaching `d < 63u` of `dz = +335` forces Mario to `dz >= +272`. Under Pyramid 1's South underside at `dz >= +272`, `ceilHeight <= -2921` (`INPUT_SQUISHED`) occurs **only** when tilted South (`nz >= +0.15`), which rotates the South underside **flat** (`cl_ny <= -0.78 < -0.5`). Tilting North (`nz <= -0.27`, steep `cl_ny > -0.5`) raises the South underside above `-2800` (or off-footprint `cl = 20000`).
- **No dry inward SW extraction:** Extracting onto `P_in_next = (-83.6, +312.9)` (heading WNW onto Pyramid 1) instead of `P_out_next = (+83.4, +380.0)` (heading ESE into lava) requires `nx < -0.402 * nz`. Live sweeps from `f=7,074` confirmed Mario's SW perch sinks below `-3071` lava before `(-83.6, +312.9)` drops below `-3083` (`-3161 + 78`). *(Side discovery: at `t=107→108` on SW tilt, Mario at `y = -3058.1` took a **dry through-the-floor hurtbox hit** from the `-3161.0` OOB Bully — `y_M - y_B = 102.9 <= 113.0`, `d = 53.8 < 63.0` → `fv = -32.9` — confirming OOB knockback does not require extraction, only a steep ceiling!)*

---

## 3. Critical C-Source Corrections to `NEON_BITFS_LIVE_GEO_SCANNER.md`

### 3.1 Steep-Ceiling Threshold is `-0.500` (`60°`), NOT `-0.866` (`30°`) — Eliminates Track 85 (`DIAG 0B`)
- **JP C Source (`mario_actions_cutscene.c:1579`):** `act_squished` checks **`if (-0.5f < m->ceil->normal.y)`** (`60°`) to set `underSteepSurf = TRUE` and skip `stop_and_set_height_to_floor`.
- **`DIAG 0B` Result:** Sweeping all dry-reachable `PU(0,0)` tilts (`|n_h| <= 0.65`, including the scanner's `(±0.45, 0.771, +0.45)` where `cny = -0.8239`) over Track 85 (`z = -304`) yields **`max(ceil_ny) = -0.8643 <= -0.500`**.
- **Consequence:** **Neither Pyramid 1 (`84`) nor Mirror Pyramid 2 (`83`) × Track 85** provides an unclamped `4.132×` steep-ceiling release pocket. Steep-ceiling release strictly requires the **raised** underside face of Pyramid 1 or 2 (`|n_tilt| >= 0.263`). *(Update `LiveGeoFeatures.ceil_ny` threshold in `core/src/geo.rs` spec from `-0.866` to **`-0.500`**!)*

### 3.2 True Peak Pyramid Lift is `+46.27 u/PU` (`PU(0,+36)`), AND Q-Step 4 Halves Required Speed to `2.36M` (`DIAG 3`)
- At peak tilt `n = (-0.35, 0.719, -0.60)` (`(-0.32, 0.749, -0.57)` after 2-frame latch), `NEON_BITFS_LIVE_GEO_SCANNER.md` tested `fv = 4,718,592` (`18 PUs/qstep`) from `dy0 = 5.0` — which actually landed on **Q-step 2** at **`PU(0, +36)`**, not `PU(0, +18)`.
- **Live JP WASM `DIAG 3` Breakdown (`CLEAR_-1279` = clears `-1279` Upper Deck):**

| Landing Q-Step | Required `fv` (`u/f`) | `T+2` Landed PU | `T+3` Height `y` (`dy`, `u/PU`) | `T+3` World `x` (`PU_z`) | Clears `-1279`? |
|---|---:|---|---:|---|---|
| Q-step 1 (`dy0=1.0`) | `4,718,592` | **`PU(0, +18)`** | `-2,120.7` (`+818.9`, `+45.49 u/PU`) | `+2,511.0` (`PU +90`) | **NO** |
| Q-step 1 (`dy0=1.0`) | `9,437,184` | `PU(0, +36)` | `-1,273.9` (`+1,665.8`, `+46.27 u/PU`) | `+7,035.3` (`PU +180`) | **YES** |
| Q-step 2 (`dy0=5.0`) | `4,718,592` | `PU(0, +36)` | `-1,273.3` (`+1,665.6`, `+46.27 u/PU`) | `+7,035.4` (`PU +108`) | **YES** |
| Q-step 3 (`dy0=12.0`) | `3,145,728` | `PU(0, +36)` | `-1,273.3` (`+1,665.6`, `+46.27 u/PU`) | `+7,035.4` (`PU +84`) | **YES** |
| **Q-step 4 (`dy0=18.0`)** | **`2,359,296`** (`9 PUs/qstep`) | **`PU(0, +36)`** | **`-1,272.9` (`+1,665.6`, `+46.27 u/PU`)** | `+7,035.5` (`PU +72`) | **YES (`2×` CHEAPER!)** |

- **Post-Lift Return Note:** At `T+3`, the diagonal tilt matrix also displaces `x` by `+9,049.5u` (`-2,014 → +7,035.5`), and Mario remains airborne in `PU(0, +72)` with `fv = 2.36M`. Returning to `PU(0, 0)` (required for Bowser Pipe `slot 87` hitbox, though static/dynamic floors including Elevator `75` work in all PUs via `s16` wrap) requires **negative `forwardVel`** (`fv < 0` is unclamped in `ACT_WALKING`, allowing `0x800/f` 180° turns to step back to `PU(0, 0)`).

---

## 4. Verified Physics Breakthroughs (Live JP WASM Diagnostics)

### 4.1 3-Frame Open-Air Stomp → `push_mario_out_of_object` Bypass → `4.132×` Release (`DIAG 1`)
- **The Barrier:** Over `-3071` lava, `INPUT_SQUISHED` requires `ceilHeight <= -2921.0`, while `GROUND_STEP_LEFT_GROUND` requires `y_M > -2971.0`, forcing `y_M + 160 > -2811 > -2921 = ceilHeight` — so `perform_air_quarter_step` / `perform_ground_quarter_step` block horizontal entry into the release pocket.
- **The Bypass:** `push_mario_out_of_object(m, o, 5.0f)` in `interact_bully` teleports Mario horizontally up to `115u` **ignoring `ceilHeight`**, AND the stomp branch (`INT_ATTACK_NOT_FROM_BELOW`) leaves **`m->invincTimer = 0`**!
- **Live JP WASM Trace (`DIAG 1`, `nx0 = -0.38`, starting 100% in open air at `dx=+200, cl=20000`):**
  - `t1`: Stomp teleports Mario WEST to `dx = +145.0, y = -2950.0` (`cl = 20000`, `invincTimer = 0`), knocks Bully WEST at `fv = 46.5 u/f` (`dx = +213.5`).
  - `t2`: Pyramid 1 relaxes `-0.36 → -0.35` (`cl = -2912.8`, `cny = -0.421 > -0.5`); Bully moves into hurtbox (`dx = +167.1`, `d = 22.1 < 63.0`).
  - `t3`: Ceiling drops to `cl = -2922.7 <= -2921` (`cny = -0.432 > -0.5`); `INPUT_SQUISHED` + `interact_bully` fire together → `ACT_IDLE` (`0x0C400201`) with **`fv = +192.0 u/f` (`4.132×`)**!
  - `t4–t5`: Mario snaps safely **onto Pyramid 1's top face (`ACT_FREEFALL_LAND`, `dx = +6.9, y = -2898.1, fv = 190.6 → dx = -171.1, fv = 187.2`, 0 lava!)**.

### 4.2 Arbitrary-Speed `3.000×` Re-Bounce via `ACT_FREEFALL_LAND` OOB-Cancel Hold (`DIAG 2`)
- Verified from `object_collision.c` + `interaction.c`: `bully_knock_back_mario` requires **`d < 63.0`** (`hurtboxRadius = 63`, Mario `0`), **`y_M <= y_B + 113.0`** (`hurtboxHeight = 113`), `invincTimer == 0` (`2f` cooldown), and non-stomp (automatically satisfied while grounded in `ACT_FREEFALL_LAND`!).
- **Live JP WASM `DIAG 2` Results:**

| Input Bully `V` | Squish Release `M_fv` (`×`) | 2f `ACT_FREEFALL_LAND` OOB-Hold | Re-Bounce `B_fv` (`Total ×`) | Physics Insight |
|---:|---:|---|---:|---|
| `51.5` | `212.8` (`4.132×`) | Direct grounded | `140.2` (`2.723×`) | Base `v18b` speed |
| `500.0` | `2,066.0` (`4.132×`) | Direct grounded | `1,495.6` (`2.991×`) | Cycle 2 |
| `50,000.0` | `206,603.8` (`4.132×`) | `d = 4.8u` (in-place!) | `149,994.2` (`3.000×`) | Cycle 6 |
| `786,500.0` | `3,249,877.5` (`4.132×`) | `d = 793,112.7u` (**PU wrap!**) | `1.0` (`0.000×`) | **Hazard #1:** `M_fv/4` landed on `PU(+12,0)` floor! |
| **`790,000.0`** | **`3,264,339.8` (`4.132×`)** | **`d = 4.8u` (in-place!)** | **`2,369,994.0` (`3.000×`)** | **Hits Q-step 4 `PU(0,+36)` speed (`2.36M`)!** |
| `1,572,864.0` | `6,499,192.5` (`4.132×`) | `d = 4.8u` (in-place!) | `4,293,913.0` (`2.730×`) | **Hazard #2:** `72×65536` wraps Bully onto floor (`0.91` friction)! |
| **`1,574,000.0`** | **`6,503,886.0` (`4.132×`)** | **`d = 4.8u` (in-place!)** | **`4,721,993.5` (`3.000×`)** | Non-PU-aligned OOB → exact `3.000×`! |

### 4.3 Uphill Crossing Requirement (`DIAG 4`) & Actionable Spec for `atlas_search`
- Reaching the **raised** East rim (`dx ≈ +180`) with `nx <= -0.30` after tilting West (`nx ≈ -0.50`) is too slow via walking (`nx` decays to `-0.12`) or `Z → B` slide-kick (`dx = +59.5` at `nx = -0.298`), but **`DIAG 4` proves `ACT_DIVE` (`fv = 44.3, vy = +21`)** from `(dx = -230, fv = 32.0, nx = -0.50)` clears the East rim to **`dx = +218.1, y = -2835.5` at `nx = -0.340`** (`dx = +412.0` at `nx = -0.280`).
- **Next Actionable Step (for `atlas_search` / Rust Directive Crew):**
  1. Update `LiveGeoFeatures.ceil_ny` steep-ceiling check from `-0.866` to **`-0.500`** (`mario_actions_cutscene.c:1579`).
  2. Target **`fv = 2,359,296 u/f`** (`9 PUs/qstep`, Q-step 4 into `PU(0, +36)`, avoiding `M_fv/4` and `B_fv` multiples of `65,536` during `ACT_FREEFALL_LAND` OOB-holds!) instead of `4,718,592`.
  3. Seed `atlas_search` from `v18b[:6000]` (`v16`, dry Pyramid 1) with a 2-phase directive: **(a)** curved downhill-to-uphill `ACT_DIVE` (`fv >= 30 → B`) across steep Pyramid 1 (`|n| >= 0.45 → >= 0.34` at raised rim) synchronized with Bully 27 off the raised rim, followed by **(b)** the 3-frame open-air stomp (`DIAG 1`) → `ACT_FREEFALL_LAND` OOB-hold `3.000×` re-bounce (`DIAG 2`).

---

## 5. Exact Reproduction Command

```bash
/workspaces/sm64-combined/sm64-binds/python/.venv/bin/python \
  venturi/tools/bitfs_0xa_v19_rebounce_and_pu18_diag.py
```
