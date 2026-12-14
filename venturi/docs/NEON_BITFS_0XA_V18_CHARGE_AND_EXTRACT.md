# BitFS 0xA (JP) `v17 -> v18`: Live OOB Multi-Charge, On-Demand Extraction & Steep-Ceiling Squish/PU-Lift Proofs

**Author:** Native AGY Neon #2 (Cross-Model Rotation: Codex Astra #71 → Native Neon #2)  
**Branch / Worktree:** `neon/bitfs-0xa-v18-charge-and-extract` (`/tmp/squad_wt/wt-neon-bitfs-v18`, branched from `master` `719b19e`)  
**Constraints:** JP ROM, `0` A-presses in BitFS (in fact `0` A-presses across the entire recording), ZERO RAM edits in all exported `.m64` files, speed irrelevant, no Rust edits, no standalone searchers, no `:18099` usage.

---

## 1. Executive Summary (Strict Separation of Power-On vs. Diagnostic Results)

### A. Frame-0 Power-On Verified Milestones (ZERO RAM Edits, `0` A-Presses)

1. **`v18` — 7 Consecutive Live OOB Battery Charges (`46.4658 -> 61.6541 u/f`, `y_B = -3161.0` constant, `HP = 0x280` throughout):**
   - **File (untracked):** `venturi/runs/ds_swarm/shared_notes/v18_bitfs_0xa_oob_multicharge_jp.m64` (`7,074` inputs)
   - **SHA-256:** `31501bddb394c72f3bd044f6a70747c3ddc375216edbd30c736ac7d6f6b00c0b`
   - **Verify:** `python3 tools/venturi_cli.py verify runs/ds_swarm/shared_notes/v18_bitfs_0xa_oob_multicharge_jp.m64 --rom jp --expect-stars 0` → **`RESULT PASS`** (`L19A1`, `ACT_WALKING`, `M = [-1905.491, -2913.795, -712.968]`, `HP = 0x280`, `a_all = 0`, `a_bitfs = 0`).
   - **OOB Battery State at `f=7074`:** Bully 27 at `(-1913.99, -3161.00, -356.55)`, `oForwardVel = 61.6541 u/f`, `oAction = 2`, hitbox top `-3038.00` (`+33.0u` above `-3071` lava). Passes a **60-frame neutral stability check** with exact `0.00` gravity (`y_B = -3161.00`) and exact `0.00` friction (`fv = 61.6541` constant), while Mario stands safely at Pyramid 1's center (`min_hp = 0x280` across all frames `f >= 6000`).

2. **`v18b` — Live On-Demand High-Speed OOB Extraction Above the `-2971` Squish-Release Threshold (`y_B: -3161.0 -> -3083.35 -> -3071.0`, `top = -2948.0`, `fv = 51.5270 u/f`, `HP = 0x280`):**
   - **File (untracked):** `venturi/runs/ds_swarm/shared_notes/v18b_bitfs_0xa_live_extract_jp.m64` (`7,118` inputs, extends `v18` by `+44f`)
   - **SHA-256:** `a5ad0fd8adef8e48c36fc5b60fbc9c9364dba4c165c45c4af2383335210a0393`
   - **Verify:** `python3 tools/venturi_cli.py verify runs/ds_swarm/shared_notes/v18b_bitfs_0xa_live_extract_jp.m64 --rom jp --expect-stars 0` → **`RESULT PASS`** (`L19A1`, `ACT_WALKING`, `M = [-1842.054, -3039.662, -430.683]`, `HP = 0x280`, `a_all = 0`, `a_bitfs = 0`).
   - **Extraction Mechanism:** Standing away from Bully 27's hitbox on Pyramid 1's SE rim (`(-1840, -430)`) dips Pyramid 1 below `-3083.0` directly under Bully's outward `object_step` test point, snapping Bully 27 upward by **`+77.65u` in 1 frame** (`-3161.00 -> -3083.35`, `fv = 56.623`, `act = 2`) and **`+12.35u` on the next frame** (`-3083.35 -> -3071.00`, **`hitbox top = -2948.00`**, `fv = 51.5270`, `act = 100`) while Mario never touches lava (`HP = 0x280`) and recovers uphill cleanly for `25+` frames.

### B. Diagnostic In-Memory Proofs on Authentic `v17` JP WASM Savestates (NOT Yet Chained From Power-On)

3. **Extracted High-`V` Bully (`y = -3071, act = 100` AND `y = -3030, act = 2`) → Steep-Ceiling `INPUT_SQUISHED` → Unclamped `ACT_IDLE -> ACT_FREEFALL` Release (`4.132 × V`):**
   - Proved live on JP WASM (`bitfs_0xa_v18_extract_and_squish_diag.py`): **even a `y = -3071, act = 100` (`BULLY_ACT_LAVA_DEATH`) Bully** (hitbox top `-2948.0`, `+23.0u` above the `-2971` `GROUND_STEP_LEFT_GROUND` ceiling height!) interacts with Mario under Pyramid 1's steep `-X` ceiling and releases **`4.132 × V` completely unclamped**:
     - `V = 500` (`y = -3071, act = 100` and `y = -3030, act = 2`): `+1f ACT_IDLE fv = 2,066.0` → `+2f ACT_FREEFALL fv = 2,064.7`.
     - `V = 200,000` (`y = -3071, act = 100` and `y = -3030, act = 2`): `+1f ACT_IDLE fv = 826,415.1` → `+2f ACT_FREEFALL`.
   - **This completely eliminates the `56u` vertical OOB extraction gap identified in `v17`!**

4. **PU-Wrapped Extraction Works at Arbitrary High Speeds (`V = 65,536` and `V = 262,144`):**
   - Proved live on JP WASM (`bitfs_0xa_v18_pu_lift_live.py`): because `find_floor` casts `(s16)xPos` / `(s16)zPos`, a `V = 262,144` Bully at `yaw = 0` wraps cleanly modulo `65,536` back onto Pyramid 1's dipped rim, snapping `-3181.0 -> -3164.7` while retaining **`fv = 238,552.1 u/f` (`0.91 × V`)**!

5. **Live 2-Frame PU Pyramid 1 Upward Lift Clears the `y = -1279` Upper Deck by `+715..+1,000u` Over the Upper Deck's `x` Footprint:**
   - Proved live on JP WASM (`bitfs_0xa_v18_pu_lift_live.py` + `bitfs_0xa_v18_track85_and_deck_diag.py`): with a steep Pyramid 1 tilt (`n = (-0.20, 0.72, -0.60)` normalized) and a natural 2-frame `oTiltingPyramidMarioOnPlatform` latch, landing in `PU(0, +2m)` lifts Mario straight above the `-1279` Upper Deck:
     - `m_pu = 85` (`PU(0, +170)`): `dy = +2,399.0u` → `y = -564.2` (`+714.8u` above `-1279`)
     - `m_pu = 90` (`PU(0, +180)`): `dy = +2,542.0u` → `y = -421.2` (`+857.8u` above `-1279`)
     - `m_pu = 95` (`PU(0, +190)`): `y = -278.7` (`+1,000.3u` above `-1279`), **`x_mod = +3,863.3`** (dead center of static Upper Deck `x ∈ [3379..4403]`).

### C. Brutally Honest Status of Remaining Blockers
- **We have NOT yet reached the `y = -1279` Upper Deck or `L33A1` Bowser 2 from power-on.**
- While `v18` proves live power-on multi-charging (`7` consecutive hits, `46.47 -> 61.65 u/f`) and `v18b` proves live on-demand extraction (`y = -3071, top = -2948, fv = 51.53`), scaling a **pure walking-bump** OOB battery to PU speeds (`V ~ 65,536+`) faces a hard `O(V²)` scaling wall (`~7.95M` hits, plus a `1/V` narrowing of the safe knockback angular window). Reaching `V ~ 65k+` cleanly from power-on will almost certainly require either **exponential `3×` squish-bonk-cancel re-bounces** (`4.132 × 0.726 = 3.00×` per cycle, only `~7` cycles from `61.65 -> 135,000 u/f`!) OR a **non-PU vertical unlock** at moderate speed (`V ~ 100..500 u/f`).

---

## 2. Exact C-Source Verification & Correction of `BULLY_ACT_LAVA_DEATH`

Before running experiments, we checked the SM64 decomp C source directly (`bully.inc.c`, `obj_behaviors.c`, `interaction.c`, `mario_step.c`, `mario_actions_cutscene.c`, `surface_collision.c`, `tilting_inverted_pyramid.inc.c`):

1. **`BULLY_ACT_LAVA_DEATH` (`act = 100`) does NOT bounce upward with `vy = +37.5`:**
   - The `+37.5` lava boost belongs to Mario (`ACT_LAVA_BOOST`), NOT Bully.
   - `bully_act_lava_death()` calls `obj_lava_death()` (`obj_behaviors.c:736-758`), which sets `oPosY -= 10.0f` per frame for 31 frames (`oTimer > 30` marks `ACTIVE_FLAG_DEACTIVATED`), **does NOT zero `oForwardVel`** (it leaves `oForwardVel` frozen at its extraction speed!), and `bhv_bully_loop()` **continues calling `bully_check_mario_collision()` while `oAction == 100`!**
   - Consequently, on the frame Bully 27 extracts to `y = -3071.0` (`act = 100`), its hitbox spans `y ∈ [-3071.0, -2948.0]` (`hitboxHeight = 123u`), which is **`+23.0u` ABOVE** the `-2971.0` `GROUND_STEP_LEFT_GROUND` steep-ceiling release height while retaining full `oForwardVel`!

2. **Why `v17` Self-Extracted (`y = -3181 -> -3105.45 -> -3071.0`) in Astra #71's 42f Sequence:**
   - Reproduced verbatim in `bitfs_0xa_v18_repro_and_diag.py`:
     - `t=37`: Live perpendicular bump `46.466 -> 50.977 u/f` (`+4.511 u/f`), Mario `fv = -27.44, HP = 0x280`.
     - `t=41`: `object_step()` (`obj_behaviors.c:438-455`) evaluates `find_floor(objX + objVelX, objY, objZ + objVelZ, &sObjFloor)`. `find_floor` searches upward to `objY + 78.0f` (`-3181 + 78 = -3103.0`). Because Pyramid 1's SE corner was dipped to `y = -3105.45 <= -3103.0` right at `P_S + V`, `object_step()` snapped Bully UPWARD by **`+75.55u`** (`-3181.0 -> -3105.45`, `fv = 47.060`, `act = 2`)!
     - `t=42`: Next step (`y + 78 = -3027.45`) caught the lava floor at `-3071.0`, snapping Bully up again (`-3105.45 -> -3071.0`, `fv = 42.825`, `act = 100`).
   - **Critical Geometry Insight:** `object_step()` NEVER calls `find_floor` at Bully's two oscillation endpoints (`in`, `out`); it ONLY tests `out + V` and `in - V` up to `y_B + 78.0`.

3. **2-Frame Latch Required for PU Pyramid 1 Upward Lift (`tilting_inverted_pyramid.inc.c:110-135`):**
   - `bhv_tilting_inverted_pyramid_loop()` only computes `posAfterRotation - posBeforeRotation` when `oTiltingPyramidMarioOnPlatform` is **already `TRUE`** at the start of the frame (set on the *previous* frame's `gMarioObject->platform == o`).
   - Therefore a single-frame PU teleport onto Pyramid 1 yields `dy = 0` (`-29u` gravity); Mario MUST step onto Pyramid 1 on frame `T+1` (latching `oTiltingPyramidMarioOnPlatform = 1` naturally in `PU(0,0)`) and then quarter-step onto Pyramid 1 in `PU(0, +k)` on frame `T+2` while Pyramid 1's collision mesh is still loaded (`dist < oCollisionDistance`), so frame `T+3` executes the `mat4` rotation displacement with `pos = (x, y, z + 65536*k)`!

---

## 3. Critical Question #1: Live Power-On Multi-Charge Loop (`v18`, 7 Consecutive Hits)

### Why `v17`'s SE Corner Extracted on Hit #1 & How South-Midpoint + Goldilocks Band Solved It
1. **South-Midpoint Shallow OOB Activation (`y_B = -3161.0`):** Starting from `v16` (`f=6000`), tilting Pyramid 1 at its South Midpoint `(-2030, -490)` and punching Bully 27 at `f=6093` activates the OOB battery at **`y_B = -3161.0`** (`hitbox top = -3038.0`, **`+33.0u` above lava** vs. only `+13.0u` in `v17`) with an E-W oscillation axis along `z ≈ -335..-358`. Both `object_step` test points stay outside Pyramid 1's dipped rim during gentle non-slippery south tilts.
2. **The Goldilocks Knockback Band (`hit_mfv ∈ [-22, -9] u/f`):**
   - `bitfs_0xa_v18_safe_window_map.py` mapped the exact safe contact window: `ACT_SOFT_BACKWARD_GROUND_KB` (`0x20464`) disables stick steering for `~25–35` frames.
   - If `|hit_mfv| > 24 u/f`, Mario slides `> 600u` straight across Pyramid 1 (width `614u`) and falls into lava off the far north edge (`z = -1112`).
   - If `|hit_mfv| < 8 u/f`, Mario lingers on the south rim, dipping Pyramid 1 below `-3083` until Bully prematurely extracts.
   - Inside **`hit_mfv ∈ [-22, -9] u/f`**, Bully gains `~75–99%` of its theoretical Pythagorean speed (`V' = sqrt(V² + (0.726 · v_M)²)`) AND Mario glides `250–400u` uphill to stop safely near Pyramid 1's center (`HP = 0x280`, zero lava, zero extraction).
3. **Wall-Pinned Stationary OOB Battery (Discovered Live at Hit #5, `f=6750`):**
   - At `f=6750` (`fv = 57.9997`), Bully's underside step struck Pyramid 1's south underside wall (`obj_find_wall` reflected `z`) while `turn_obj_away_from_steep_floor` (`NULL`) flipped `oMoveAngleYaw += 0x8000`, pinning Bully in place near `(-1913, -3161, -357)` with **zero gravity and zero friction**! Reading `oMoveAngleYaw` directly (`get_endpoints_exact`) allowed `bitfs_0xa_v18_multicharge_extend.py` to keep charging cleanly to Hit #6 (`59.8313`) and Hit #7 (`61.6541`).

### Exact Frame-0 Verified Live Progression (`v18` + `v18b`, ZERO RAM Edits, `0` A-Presses, `min_hp = 0x280`)

| Event | Frame | `y_B` | Bully `fv` (`u/f`) | `Δfv` | Mario `hit_mfv` | Bully `(x, z)` | `act` | Mario `HP` |
|---|---:|---:|---:|---:|---:|---|---:|---:|
| OOB Activation (South-Mid) | `6093` | `-3161.00` | `4.5500 → 46.4658` | `+41.9158` | `-39.11` | `(-1900.6, -337.1)` | `2` | `0x280` |
| **Live Charge #1** | `6188` | `-3161.00` | `46.4658 → 48.9365` | `+2.4707` | `-12.48` | `(-1854.4, -320.6)` | `2` | `0x280` |
| **Live Charge #2** | `6320` | `-3161.00` | `48.9365 → 51.4024` | `+2.4660` | `-25.04` | `(-1848.9, -342.8)` | `2` | `0x280` |
| **Live Charge #3** | `6428` | `-3161.00` | `51.4024 → 53.1647` | `+1.7623` | `-11.80` | `(-1851.1, -358.9)` | `2` | `0x280` |
| **Live Charge #4** | `6595` | `-3161.00` | `53.1647 → 55.6220` | `+2.4573` | `-11.33` | `(-1906.3, -356.3)` | `2` | `0x280` |
| **Live Charge #5** *(wall-pinned)* | `6750` | `-3161.00` | `55.6220 → 57.9997` | `+2.3777` | `-12.64` | `(-1852.3, -377.3)` | `2` | `0x280` |
| **Live Charge #6** | `6851` | `-3161.00` | `57.9997 → 59.8313` | `+1.8315` | `-6.38` | `(-1913.2, -373.6)` | `2` | `0x280` |
| **Live Charge #7** | `7024` | `-3161.00` | `59.8313 → 61.6541` | `+1.8228` | `-13.87` | `(-1913.3, -356.5)` | `2` | `0x280` |
| **`v18` Milestone End** *(60f stable)* | `7074` | `-3161.00` | `61.6541` | — | `WALKING` | `(-1914.0, -356.5)` | `2` | `0x280` |
| **`v18b` Live Extract Step 1** | `7117` | **`-3083.35`** | `61.6541 → 56.623` | `-5.031` | `WALKING` | `(-1861.6, -335.0)` | `2` | `0x280` |
| **`v18b` Live Extract Step 2** | `7118` | **`-3071.00`** *(top `-2948.0`)* | `56.623 → 51.5270` | `-5.096` | `WALKING` | `(-1813.9, -315.5)` | `100` | `0x280` |

---

## 4. Critical Question #2: Diagnostic Proofs for Extraction, Squish Release & Upper Deck Lift

### A. Steep-Ceiling `INPUT_SQUISHED` Unclamped Release (`bitfs_0xa_v18_extract_and_squish_diag.py`)
Tested on authentic `v17` JP WASM savestates with Pyramid 1 tilted steeply (`n = (-0.70, 0.71, 0.0)`, underside ceiling `ny > -0.5` at `y = -2971`):

| Diagnostic Case | Bully `(y, act, fv)` | Mario `+1f` Action & `fv` | Mario `+2f` Action & `fv` | Result |
|---|---:|---:|---:|---|
| Extracted Lava-Death (`V=500`) | `(-3071.0, 100, 500)` | `ACT_IDLE` **`fv = 2,066.0`** | `ACT_FREEFALL` **`fv = 2,064.7`** | **PASS (`4.132×`)** |
| Extracted Platform (`V=500`) | `(-3030.0, 2, 500)` | `ACT_IDLE` **`fv = 2,066.0`** | `ACT_FREEFALL` **`fv = 2,064.7`** | **PASS (`4.132×`)** |
| Extracted Lava-Death (`V=200k`) | `(-3071.0, 100, 200,000)` | `ACT_IDLE` **`fv = 826,415.1`** | `ACT_FREEFALL` *(unclamped)* | **PASS (`4.132×`)** |
| Extracted Platform (`V=200k`) | `(-3030.0, 2, 200,000)` | `ACT_IDLE` **`fv = 826,415.1`** | `ACT_FREEFALL` *(unclamped)* | **PASS (`4.132×`)** |

### B. PU-Wrapped Extraction & Track 85 Catch Geometry (`bitfs_0xa_v18_pu_lift_live.py`, `bitfs_0xa_v18_track85_and_deck_diag.py`)
- **Pyramid 1 PU-Wrapped Extraction at `V = 262,144`:** Confirmed live — at `yaw = 0`, `(s16)(z + 262144) == (s16)z`, snapping Bully 27 from `-3181.0 -> -3164.7` while preserving **`fv = 238,552.1 u/f` (`0.91 × V`)**.
- **Track 85 Catch Window:** At `T85.y = -3168` (`v17` `+18f`), Track 85's collision top is `oPosY + 128 = -3040 > -3103`, so it did **not** catch a `-3181` Bully. Catching a `-3181` OOB Bully on Track 85 requires `T85.y ∈ [-3270, -3231]` (its lowest `~10f` nadir) AND Mario within `oCollisionDistance`. Pyramid 1's tilted rim is strictly easier and already proved live in `v18b`!

### C. Live 2-Frame PU Pyramid 1 Upward Lift Clearing the `-1279` Upper Deck (`bitfs_0xa_v18_track85_and_deck_diag.py`)
With Pyramid 1 tilted at `n = (-0.20, 0.72, -0.60)` (normalized `(-0.21, 0.75, -0.63)`) and a natural 2-frame `oTiltingPyramidMarioOnPlatform` latch:
- `m_pu = 25..65` (`PU(0, +50..+130)`): Failed (`dy = -29u`) because lateral PU carry (`dx ≈ +376 u/PU`) wrapped `x mod 65536` into the void `[+8192, +57344]`.
- `m_pu = 85` (`PU(0, +170)`): **`dy = +2,399.0u`**, Mario reaches **`y = -564.2`** (`+714.8u` above `-1279`).
- `m_pu = 90` (`PU(0, +180)`): **`dy = +2,542.0u`**, Mario reaches **`y = -421.2`** (`+857.8u` above `-1279`).
- `m_pu = 95` (`PU(0, +190)`): Mario reaches **`y = -278.7`** (`+1,000.3u` above `-1279`) at **`x_mod = +3,863.3`** — directly over the static Upper Deck (`x ∈ [3379..4403]`).
- *Honest Caveat:* Pure `nx = 0` tilt yields `dy = 0`; a nonzero `nx` tilt component is required to generate upward `dy` in `PU(0, +k)`.

---

## 5. Brutally Honest Scaling Analysis & Next Steps for Astra #72+

1. **Quadratic `O(V²)` Walking-Bump Ceiling:**
   - Perpendicular walking bumps obey $V_n = \sqrt{V_0^2 + n \cdot (0.726 \cdot 32)^2} \approx \sqrt{V_0^2 + 540 n}$.
   - Reaching `V = 100` takes `~15` hits; `V = 1,000` takes `~1,850` hits; reaching PU speed `V = 65,536` takes **`~7.95 million` walking hits** — and the safe Goldilocks knockback angle $\theta \approx \arcsin(5.3 / V)$ narrows as $1/V$, falling below single-stick-unit precision past `V ~ 500`.
2. **How to Break the `O(V²)` Wall (Top Priorities for Next Agent):**
   - **Priority 1 — Exponential `3×` Steep-Ceiling Squish-Release Recharge Loop:** Once Mario gets a `4.132 × V` unclamped steep-ceiling squish release (`ACT_IDLE -> ACT_FREEFALL`), hitting Bully 27 back delivers `0.726 × 4.132 × V = 3.00 × V` per cycle! Starting from `v18`'s live `61.65 u/f`, **`61.65 × 3⁷ ≈ 134,800 u/f`** in just **7 cycles** instead of 8 million!
   - **Priority 2 — First Live Power-On Steep-Ceiling Squish Release from `v18b` (`fv > 75..200+ u/f`):** Chain `v18b`'s live `y = -3071, top = -2948, fv = 51.53` extraction directly into a live under-Pyramid-1 steep-ceiling `INPUT_SQUISHED` hit (`51.53 × 4.132 ≈ 212.9 u/f` unclamped!) from power-on.
   - **Priority 3 — Non-PU vs. PU Upper Deck Landing:** Verify whether returning from `PU(+1, +190)` (`y = -278.7`) to `PU(0, 0)` cleanly lands Mario on the static Upper Deck (`y = -1279`) or Elevator 75 toward `L33A1` without A-presses.

---

## 6. Scripts Committed & Exact Verification Commands

All 8 self-contained diagnostic/export scripts committed under `venturi/tools/`:
- `bitfs_0xa_v18_repro_and_diag.py` — Reproduces Astra #71's `t=37` hit & `t=41..42` extraction from `v17`.
- `bitfs_0xa_v18_safe_window_map.py` — Inverse-geometry map proving the Goldilocks knockback window & South-Midpoint `y_B = -3161` clearance.
- `bitfs_0xa_v18_multicharge_chain.py` — Reproduces South-Midpoint OOB base + consecutive live charges (`v18`).
- `bitfs_0xa_v18_multicharge_extend.py` — Extends `v18` across wall-pinned stationary OOB oscillation (`Hit #5 -> #7`, `61.6541 u/f`) using `oMoveAngleYaw`.
- `bitfs_0xa_v18_live_extract_test.py` — 60-frame neutral stability check on `v18` + live on-demand extraction exporter (`v18b`).
- `bitfs_0xa_v18_extract_and_squish_diag.py` — Diagnostic proof of extracted `y = -3071 act = 100` & `y = -3030 act = 2` → steep-ceiling squish release (`4.132×` unclamped at `V = 500, 200,000`).
- `bitfs_0xa_v18_pu_lift_live.py` — Diagnostic proof of PU-wrapped extraction (`V = 65536, 262144`) & 2-frame PU Pyramid 1 upward lift.
- `bitfs_0xa_v18_track85_and_deck_diag.py` — Diagnostic Track 85 catch check & live PU lift clearing `y = -1279` over Upper Deck (`x_mod = 3863.3`).

### Exact Frame-0 Verification Commands
```bash
cd /workspaces/sm64-combined/sm64-AI-binds/venturi
python3 tools/venturi_cli.py verify runs/ds_swarm/shared_notes/v18_bitfs_0xa_oob_multicharge_jp.m64 --rom jp --expect-stars 0
python3 tools/venturi_cli.py verify runs/ds_swarm/shared_notes/v18b_bitfs_0xa_live_extract_jp.m64 --rom jp --expect-stars 0
```
