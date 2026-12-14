# BitFS 0xA (JP) — Cross-Model Peer Review (Fable #10 -> Neon #2), Live Power-On OOB Bully Battery (`v17`), & 30-Instance `Inverse::` Atlas Audit

Branch: `neon/bitfs-0xa-inverse-instances-and-pole67` (from `master` `7c2fca8`, cross-comparing Fable #10's `cdc022a` / `v17` rebalance).  
Scope: Python diagnostic/audit/export scripts (`venturi/tools/`), this report (`venturi/docs/NEON_BITFS_0XA_INVERSE_INSTANCES_AUDIT.md`), and untracked Frame-0 verified recording (`venturi/runs/ds_swarm/shared_notes/v17_bitfs_0xa_oob_bully_battery_jp.m64`).  
Zero Rust files touched; zero `atlas_search` runs launched; port `:18099` untouched; zero RAM edits in any exported `.m64`; `0` A-presses in BitFS (`f2960..EOF`).

---

## 1. Executive Verdict & Live Power-On `v17` Milestone

1. **Unlocked LIVE from power-on (`v17_bitfs_0xa_oob_bully_battery_jp.m64`, 6,061 inputs, Frame-0 `RESULT PASS`, `0` A-presses in BitFS, ZERO RAM edits):**
   - Starting from Astra's `v16` (`f=6000`), Mario tilts Pyramid 1's south-east rim without taking knockback invulnerability until Bully 27 dips into lava (`f=6034`, `BULLY_ACT_LAVA_DEATH`, sinking `-10 u/f`), then **punches (`BTN_B`) Bully 27 once it passes `oPosY <= -3150` (`< -3071 - 78`, where `find_floor` returns `NULL`)**.
   - **Result:** Bully 27 (`slot 27`) enters **`BULLY_ACT_KNOCKBACK` (`oAction = 2`) OOB directly underneath Pyramid 1's south-east corner** at `(-1710.663, -3181.000, -378.964) <-> (-1710.520, -3181.000, -425.429)` with **`oForwardVel = 46.4658 u/f`** (`3392 / 73`, **2.55×** its home chase speed!), **exact zero gravity (`y = -3181.000` constant)**, and **exact zero friction (`fv = 46.4658` constant)** oscillating in place forever!
   - Simultaneously, `bounce_back_from_attack` (`interaction.c:661`, `fv = -48`) bounces Mario **uphill back to safety on Pyramid 1** (`(-1692.407, -3029.057, -594.850)`, `ACT_PANTING` `0x0c400205`, `HP 0x280`, surviving `60+` neutral continuation frames).
   - **Frame-0 verification:** `python3 tools/venturi_cli.py verify runs/ds_swarm/shared_notes/v17_bitfs_0xa_oob_bully_battery_jp.m64 --rom jp --expect-stars 0` → **`RESULT PASS`**, `0` A-presses in `[2960..6061)`, SHA-256 `0ec6f466b6c4ec5c14979be5d9463c914a8de230a742ae804134f203c953afe7`.
2. **Peer Review of Fable #10 (`v17`):**
   - **Refuted on Route 1 (Bully Battery):** Fable #10 missed the **OOB Bully Battery** (`bully.inc.c:226-230` + `obj_behaviors.c:181-188, 736-758`), which requires **zero chase leash** and **zero squish during charging** (Pythagorean addition `V_new = sqrt(V^2 + (0.726 * v_m)^2)` verified to 3 decimals live on JP WASM). Fable #10 also misread `bully_act_knockback` (`bully.inc.c:103`), which turns Bully 27 toward Mario for 18+1 frames (`149°`) even outside the 1,000u leash.
   - **Refuted on PU Pyramid Lift Sign:** Exact `mtxf_align_terrain_normal` recurrence disproves *"always downward"*: even reachable Pyramid 1 normals (`ny = 0.74, nx = -0.30, nz = -0.50` → `+4.03 u/PU`; `ny = 0.72, nx = ±0.20, nz = -0.60` → `+97.06 u/PU`, clearing `-1279` at `k = 17`) produce **positive upward `carry_y`**, and the `-1279` deck is static geometry present in every PU.
   - **Confirmed & Tightened on Pole 67 & Slopes/HSW:** Pole 67 cannot exit `ACT_TOP_OF_POLE` (`y = -1149`) without A; `Z`-drop from `ACT_HOLDING_POLE` (`y = -1323`) enters `ACT_SOFT_BONK` (ignores `B` and stick), reaching at most **`71.26u`** lateral radius while `y >= -1357` (`40.74u` short of the `112.0u` north rim). Slope/HSW speed building on lower BitFS `SURFACE_DEFAULT` is capped (`1.7 * 0.6157 = 1.0466 < 1.1`; slides capped at `100.0 u/f`).
   - **New Brutally Honest Blocker Identified (OOB Extraction Vertical Gap):** Because the lower BitFS `SURFACE_BURNING` sheet (`y = -3071`) spans all `[-8191, +8192]^2` (`collision.inc.c` tris 0–1), an OOB Bully has `oPosY <= -3150` → hitbox top `<= -3027`, whereas steep-ceiling squish cancel (`GROUND_STEP_LEFT_GROUND`, `mario_step.c:290`) over `-3071` lava requires `m->pos[1] > -2971` — a **`56u` vertical gap** (`-3027` vs `-2971`)! No upper-deck arrival or `L33A1` completion is claimed.
3. **30-Instance `Inverse::` Audit (`bitfs_0xa_jp.json`):**
   - **27 of 30 instances** are either unscoped globally (`Course_BitFS`), backwards/upstream (`BitFSBullyInteraction`), miscalibrated to lava (`y = -3450` / `-3071`), or structurally broken (`SpeedBuild min_speed=48` → `0/1,745`, `PusherClip` → `0/0` & `9,055 NoSolution`).
   - Every single reject counter in `runs/bitfs_0xa_v16_pyr1_squish_elig_10m_12t` reconciles to the exact integer (`8 × 9,055 = 72,440` `EnemyLure` attempts; `77,562` `DynGeo` rejects from global `ElevatorRide`/`SeesawPitch`; `61,283` `GoTo` tries because `resolve.rs:430` has no distance gate for `GoTo`).
   - Fable #10's `v17` rebalance reduced `GoTo` weight but **left all 8 global `GoTo` boxes unscoped**, left `PusherClip` at `w=1` (still evaluating & rejecting `9,055` times), and **counterproductively boosted broken `SpeedBuild` (`10 -> 12`) and backwards `EnemyLure` (`12 -> 16`)**.

---

## 2. Live JP WASM Peer Review of Fable #10's `v17` Physics Claims

All tests ran on `sm64_headless.jp.wasm` via:
- `venturi/tools/bitfs_0xa_neon_physics_audit.py`
- `venturi/tools/bitfs_0xa_oob_battery_v17_export.py`
- `venturi/tools/bitfs_0xa_z473_and_charge2_audit.py`

### 2.1 Challenge #1a — OOB Bully Battery & Slope/HSW Speed Building

| Mechanism | C Source Truth | Live JP WASM Measurement | Verdict vs Fable #10 |
|---|---|---|---|
| **OOB Bully 27 Battery Activation** | `bully.inc.c:226-230`: `bully_check_mario_collision()` runs during `BULLY_ACT_LAVA_DEATH` (`act=100`). `obj_lava_death()` (`obj_behaviors.c:745`) sinks `oPosY -= 10/f`. Once `oPosY <= -3150` (`< -3071 - 78`), `find_floor` returns `NULL`; `turn_obj_away_from_steep_floor` (`obj_behaviors.c:184-187`) reverses `oMoveAngleYaw += 32768` and returns `FALSE`, **skipping `calc_new_obj_vel_and_pos_y` (0 gravity, 0 friction!)**. | **LIVE POWER-ON (`v17`, f=6061, 0 RAM edits, 0-A):** Bully 27 at `(-1710.66, -3181.00, -378.96) <-> (-1710.52, -3181.00, -425.43)`, `act=2`, `fv=46.4658` constant across `60+` neutral ticks (`min=max=46.4658`, `y=-3181.00` constant). | **REFUTES Fable #10 Route 1.** No chase leash needed; instant `46.47 u/f` battery right under Pyramid 1! |
| **OOB Pythagorean Speed Charging** | `transfer_bully_speed` (`mario_step.c:55-72`) replaces only radial velocity and preserves 100% of perpendicular velocity. With 0 friction, perpendicular non-attack bumps (`ACT_WALKING` at `v_m = 32`) grow `V_new = sqrt(V^2 + (0.726 * v_m)^2)`. | **LIVE DIAGNOSTIC JP WASM (`Test 1B`, 6 bumps from `20.0`):** `20.000 -> 30.653 -> 38.463 -> 44.935 -> 50.586 -> 55.666 -> 60.320` (exact 3-decimal match to theory!). | **REFUTES Fable #10 Route 1.** Unbounded speed charging with **zero squish needed during charging**! |
| **Grounded Bully 27 Knockback Turn** | `bully_act_knockback` (`bully.inc.c:97-111`): `obj_turn_toward_object(o, gMarioObject, 16, 1280)` runs for 18 frames, then sets `BULLY_ACT_CHASE_MARIO` (+4096 yaw on frame 19 before leash check) = up to `149°` turn toward Mario! | Confirmed in C (`bully.inc.c:103, 108`); punch gives `46.47 u/f` (`3392/73`), not `4.5 u/f`. | **REFUTES Fable #10's** claim that Bully cannot turn toward Mario outside 1,000u. |
| **Slope / HSW / Sliding on Pyramid 1/2** | `tilting_square_platform/collision.inc.c`: `SURFACE_DEFAULT` (`slopeAccel=1.7`, `mario_floor_is_slippery` at `ny <= 0.78801`, `s >= 0.6157`). `1.7 * 0.6157 = 1.0466 < 1.1` walking recovery; `should_begin_sliding` fires at `fv <= -1.0`. All 80 `SURFACE_VERY_SLIPPERY` tris are at `Y:[2899, 5120]` (pipe funnel). `update_sliding_angle` (`mario_actions_moving.c:212-215`) caps `slideVel` at `100.0`. | **LIVE JP WASM (`Test 2`):** Peak non-Bully speed on Pyramid 1 from `v16` across walk/crouch-slide/slide-kick/dive = `+25.541 u/f`. Diagnostic steep slide (`n=(0.55,0.70,0)`) from `fv=95` decays `87.72 -> 86.44 -> 83.29 -> 80.44`. | **CONFIRMS Fable #10:** Pure slope/slide speed build cannot exceed `100 u/f` in lower BitFS. |

### 2.2 Challenge #1b — Pole 67 (`y = -1149`) Zero-A Exit Audit

Tested live on `v5_pole_top_f3703_jp.m64` (`f=3703`, Mario at `(3890.00, -1149.00, 266.00)`, `ACT_TOP_OF_POLE` `0x00100345`, `HP 0x880`):
- **From `ACT_TOP_OF_POLE` (`y = -1149`):** All 40 non-A button/stick combinations (`{0, B, Z, B|Z, START, R, C_UP, C_DOWN} × 5 stick dirs`) produce only 2 states: stay in `0x00100345` (`y = -1149.0`) or enter `ACT_TOP_OF_POLE_TRANSITION` (`0x00100344`, `y = -1150.0`). Both `act_top_of_pole` and `act_top_of_pole_transition` ignore `B` and `Z` (`mario_actions_automatic.c:269-306`).
- **Descent + `Z`-drop sweep (`drop_f = 1..25 × {Z, B, Z|B} × follow {0, B, Z} × sy {0, ±80}`):**
  - `Z` only exits once Mario finishes returning to `ACT_HOLDING_POLE` (`oMarioPolePos <= 720` → `y = -1323`, already **44u below** the `-1279` deck!).
  - `ACT_HOLDING_POLE` `Z`-drop sets `ACT_SOFT_BONK` (`0x010208B6`, `fv = -2.0`). `act_soft_bonk` (`mario_actions_airborne.c:1277-1291`) calls `common_air_knockback_step(..., -2.0f)`, which **never checks `INPUT_B_PRESSED`** (no dive/kick!), **never calls `update_air_without_turn`** (no stick drift!), and passes `stepArg = 0` (no `AIR_STEP_CHECK_LEDGE_GRAB`!).
  - **Best lateral radius while `y >= -1357` (deck `-1279 - 78u` snap cutoff):** **`71.26u`** (`(3961.26, -1357.0, 266.0)`, aided by the pole's radial push) — still **`40.74u` short** of the nearest shaft edge (`z = 154`, `112.0u`)!
  - Full `script.c` + `macro.inc.c` object audit confirms zero enemies, flames, or damaging hitboxes anywhere near `(3890, -1149, 266)` (closest enemies are Goombas & Bully 27 at `y = -2764`, 1,615u below).
- **Verdict:** **CONFIRMS Fable #10 on Pole 67.** Pole 67 is mathematically closed without A unless an external knockback hitbox is delivered to `y ≈ -1149`.

### 2.3 Challenge #1c — Steep-Ceiling Squish Cancel at `z = -473, nx > 0.4`, OOB Extraction Gap, & PU Pyramid Lift

- **`z = -473, |nx| > 0.4` (`Test 4A` & `Audit 2`):**
  - Across all swept `(nx, nz, dx, y, z)` around `z = -473` on Pyramid 1 (`slot 84`), **`0` unclamped Pyramid-top snaps** occurred (20 Pyramid-top landings occurred, all with `forwardVel` zeroed!).
  - **Exact C proof (`mario_actions_cutscene.c:1584-1608`):** Inside `act_squished`, `GROUND_STEP_NONE` (landing on a floor within `[y-100, y+78]`) falls through to line 1607 `stop_and_set_height_to_floor(m)`, **zeroing `forwardVel`**. Only `GROUND_STEP_LEFT_GROUND` (`nextPos[1] > floorHeight + 100.0f`, `mario_step.c:290`) returns early at line 1594 and preserves `forwardVel` unclamped (`ACT_IDLE` → `ACT_FREEFALL`).
  - Furthermore, at `z = -473` (`dz = +242` south of Pyramid 1 pivot `-715`), the inverted pyramid's underside at `y = -2970` (`h = 255`) is dominated by the **south (`+Z`) underside face**, not the `±X` faces (`Astra v16` confirmed shared `z ∈ [-926, -503]` for `±X` steep-ceiling release).
- **Critical New Physics Constraint — OOB Bully Extraction Gap (`56u`):**
  - Static collision audit of `levels/bitfs/areas/1/collision.inc.c` proves the lower `SURFACE_BURNING` lava sheet (`tris 0, 1`, `y = -3071`) spans the entire `[-8191, +8192]^2` level (no lower OOB holes).
  - Therefore any OOB Bully (`objFloor == NULL`) has `oPosY <= -3071 - 79 = -3150`, capping its hitbox top at **`-3150 + 123 = -3027`**.
  - Meanwhile, `GROUND_STEP_LEFT_GROUND` over `-3071` lava requires `m->pos[1] > -3071 + 100 = -2971` — **`56u` above** the OOB Bully's maximum hitbox top (`-3027`)!
  - **Implication:** While `v17` unlocks unlimited zero-friction speed storage in Bully 27 OOB right under Pyramid 1, actually extracting that speed unclamped via `ACT_SQUISHED -> GROUND_STEP_LEFT_GROUND` requires either:
    1. **Re-catching the charged OOB Bully on a sub-lava dynamic floor** (`Track 85` rises from top `-3270` through `-3150` to `-2866` at `+6 u/f`, or a deeply tilted Pyramid 1 corner dipping below `-3150`) to lift `oPosY` above `-3094` (note: once grounded, Bully decays `0.91/f` and moves by `oForwardVel` on that tick!), **OR**
    2. **Using a non-OOB Bully** (`y >= -3071`) for the `y >= -2971` steep-ceiling squish cancel (where punching gives `46.47 u/f` → `192.0 u/f` transfer).
- **PU Pyramid Lift (`Test 4B` & `Check 1`):**
  - Exact `mtxf_align_terrain_normal` recurrence **refutes** Fable #10's claim that PU pyramid carry is always downward:
    - Strictly reachable Pyramid 1 corner normal `n = (-0.30, 0.74, -0.50)` at `PU(0, +1)` yields **`carry_y = +4.031 u/PU` UPWARD**!
    - At `n = (±0.20, 0.72, -0.60)`, `PU(0, +1)` yields **`carry_y = +97.06 u/PU` UPWARD** (clears the `-1279` upper deck in 1 tick at `k = 17`!).
    - And the `-1279` deck (`x ∈ [3379..4403], z ∈ [-204..819]`) is static geometry, so `find_floor` (`s16` cast) resolves it in **every** PU (returning to PU(0, 0) is only needed for objects: Elevator `slot 75` and `bhvWarp`).

---

## 3. Complete Audit of All 30 `Inverse::` Binding Instances in `bitfs_0xa_jp.json`

### 3.1 Exact Telemetry Reconciliation (`runs/bitfs_0xa_v16_pyr1_squish_elig_10m_12t`, 77,562 expansions)

| Directive | Live `v16` Elig / Tried / Met | Live `inverse_rejects` | Exact Root Cause (Code-Verified in `resolve.rs` & Submodules) |
|---|---:|---|---|
| `Inverse::GoTo` | `77,562 / 61,283 / 2,145` (**72.64%** frame share!) | `Other=8,460` | `resolve.rs:430` applies a feasibility gate (`dy > 800 \|\| hd > 3000`) **only to `Wallkick` and `Arc` — NOT `GoTo`!** All 8 global `Course_BitFS` `GoTo` boxes (including the Pipe `8,577u` away & `+6,687u` up!) bind on 100% of expansions, plus 2 more in `BitFSPyramid2Zone` = **10 simultaneous `GoTo` bindings**. |
| `Inverse::DynGeo` | `20,995 / 3,219 / 240` | `VelOrAction=77,562`, `NoSolution=77,562`, `Other=10,466` | **#1 (`ElevatorRide`)** rejects `floor_obj != Some(75)` on all `77,562` expansions (`77,562 VelOrAction`). **#2 (`SeesawPitch`)** rejects `dist >= 1500` on all `77,562` expansions (`77,562 NoSolution`). **#16 (`PyramidTilt squish=[-1945,-3071,-356]`)** causes the `10,466 Other` rejects inside `BitFSPyramid2Zone`. |
| `Inverse::Arc` | `77,562 / 4,761 / 75` | `NoSolution=98,287` | **#3, #8, #10** (global `Course_BitFS` upper-deck/elevator `Arc`s) trip `resolve.rs:444` (`dy > 800 \|\| hd > 3000`) on 100% of lower cells. |
| `Inverse::SpeedBuild` | `20,995 / 1,745 / 0` (**0.00%!**) | `0` (binds then fails!) | **#14 (`min_speed=48`)** triggers `EdgeRun::detect` (`speedbuild.rs:1182`) on `SURFACE_DEFAULT` Pyramid 1 where 0-A walking caps at 32 and non-Bully speed never hits 48 inside the box. **Fable #10 `v17` wrongly boosted its weight `10 -> 12`!** |
| `Inverse::EnemyLure` | `2,288 / 272 / 0` (**0.00%!**) | `VelOrAction=46,389`, `Other=11,440`, `NoSolution=9,055`, `Dist=3,268` | **Exact sum:** `46,389 + 11,440 + 9,055 + 3,268 + 2,288 = 72,440 = 8 × 9,055` (`8` bindings × `9,055` `BitFSBullyNear` cells!). **#29 (`EnemyPose`)** fails all `9,055` (`NoSolution`). **#28 (`Launch`)** fails `hdist(home) > 1000` (`3,268 Dist`). **#22 (`Pyr1 Throw`)** only binds on shelf/Track (`Other`). **#23–#27 (`5 × upstream Throw`)** pull Bully 27 **BACK EAST (`+2,214..+4,835u`)** off Pyramid 1! **Fable #10 `v17` wrongly boosted `EnemyLure` `12 -> 16` without fixing a single one!** |
| `Inverse::PusherClip` | `0 / 0 / 0` (**DEAD**) | `NoSolution=9,055` | **#30 (`Slab [2662,-2720,266]`)** is `4,598u` east of Pyramid 1; rejects all `9,055 / 9,055` `BitFSBullyNear` cells. Fable #10 `v17` kept `w=1`, so it STILL evaluates & rejects on every cell. |

### 3.2 Instance-by-Instance Action Table (All 30 `Inverse::` Bindings)

Generated programmatically by `venturi/tools/bitfs_0xa_inverse_instances_audit.py`. Distances (`hd16`, `dy16`) are measured from `v16` `f=6000` Mario `(-1843.8, -2937.2, -652.4)`.

| # | Lens | Kind | Target Summary | `w` (`v16→v17`) | `hd16` / `dy16` | Action | Exact `v18` Calibration / Precondition Recommendation |
|---:|---|---|---|---:|---:|---|---|
| 1 | `Course_BitFS` | `Inverse::DynGeo` | `ElevatorRide slot=75` | `5→3` | `4808 / +1658` | **SCOPE_LENS** | Move under new `BitFSUpperDeck` Lens (`y >= -1350`, `x ∈ [2500..4500]`); stops `77,562` `VelOrAction` rejects (`w=5`). |
| 2 | `Course_BitFS` | `Inverse::DynGeo` | `SeesawPitch slot=73 pitch=1600` | `4→2` | `6364 / +711` | **SCOPE_LENS** | Move under a `BitFSSeesaw73` Lens (`x ∈ [3800..5200], y ∈ [-2600..-1700]`); stops `77,562` `NoSolution` rejects. |
| 3 | `Course_BitFS` | `Inverse::Arc` | `Platform bhvActivatedBackAndForthPlatform` | `4→2` | `4808 / +1658` | **SCOPE_LENS** | Move under `BitFSUpperDeck` Lens (`y >= -1350`); stops lower-level `NoSolution` spam (`w=4`). |
| 4 | `Course_BitFS` | `Inverse::GoTo` | `Box [-2400,-3450,-280]..[-1100,-2500,280]` | `5→5` | `659 / -38` | **RECALIBRATE** | Redundant with #20 and extends to `y=-3450` (lava!). Restrict to `y ∈ [-3065..-2850]` or prune when using Pyr1 route (`w=1.5`). |
| 5 | `Course_BitFS` | `Inverse::GoTo` | `Box [800,-3150,-200]..[2600,-2400,1000]` | `3→2` | `3697 / +162` | **PRUNE_OR_SCOPE** | Bully platform box; globally eligible from Pyr1 (feeds 72.64% `GoTo` flood!). Move under `BitFSBullyHome` Lens (`x ∈ [0..3200]`). |
| 6 | `Course_BitFS` | `Inverse::GoTo` | `Box [4100,-2500,0]..[6100,-1950,550]` | `5→2` | `7006 / +712` | **PRUNE_OR_SCOPE** | Seesaw/cage box; globally eligible from Pyr1. Move under `BitFSSeesawZone` Lens (`x >= 3200, y <= -1400`). |
| 7 | `Course_BitFS` | `Inverse::GoTo` | `Box [3380,-1280,-200]..[3730,-1278,815]` | `6→2` | `5484 / +1658` | **SCOPE_LENS** | West Upper Deck floor; globally eligible from Pyr1! Move under `BitFSUpperDeck` Lens (`y >= -1450`, `w=5`). |
| 8 | `Course_BitFS` | `Inverse::Arc` | `Box [3380,-1280,-200]..[3730,-1278,815]` | `6→2` | `5484 / +1658` | **SCOPE_LENS** | Move under `BitFSUpperDeck` Lens (`y >= -1900, x >= 2600`). |
| 9 | `Course_BitFS` | `Inverse::GoTo` | `Box [2663,-1126,103]..[3072,-1124,512]` | `6→2` | `4808 / +1812` | **SCOPE_LENS** | Elevator 75 top; globally eligible from Pyr1! Move under `BitFSUpperDeck` Lens (`y >= -1350`, `w=6`). |
| 10 | `Course_BitFS` | `Inverse::Arc` | `Box [2663,-1126,103]..[3072,-1124,512]` | `5→2` | `4808 / +1812` | **SCOPE_LENS** | Move under `BitFSUpperDeck` Lens (`y >= -1350`, `w=4`). |
| 11 | `Course_BitFS` | `Inverse::GoTo` | `Box [2750,-650,0]..[3500,-200,600]` | `5→1` | `5059 / +2512` | **SCOPE_LENS** | Mid-elevator upper landing; move under `BitFSUpperLevel` Lens (`y >= -1150`, `w=4`). |
| 12 | `Course_BitFS` | `Inverse::GoTo` | `Box [1750,50,0]..[2450,450,600]` | `4→1` | `4057 / +3187` | **SCOPE_LENS** | Post-elevator sliding platform; move under `BitFSUpperLevel` Lens (`y >= -300`, `w=4`). |
| 13 | `Course_BitFS` | `Inverse::GoTo` | `Box [6400,3500,-200]..[7000,4000,400]` | `4→1` | `8577 / +6687` | **SCOPE_LENS** | Bowser 2 Pipe (`(6735,3681,99)`); move under `BitFSPipeApproach` Lens (`y >= 2500`, `w=6`). |
| 14 | `BitFSPyramid2Zone` | `Inverse::SpeedBuild` | `Box [-2300,-3100,-280]..[-1400,-2700,280], min_speed=48` | `3→3` | `652 / +37` | **PRUNE_OR_FIX** | **0/1,745 met!** `min_speed=48` is unreachable via `EdgeRun` on `SURFACE_DEFAULT` Pyr1 with 0-A. Prune (set `w=0`) until `SpeedBuild` supports OOB Bully Battery charging! |
| 15 | `BitFSPyramid2Zone` | `Inverse::DynGeo` | `PyramidTilt slot=84 nx=-0.41 nz=0` | `4→4` | `119 / +19` | **KEEP** | Valid steep `-X` tilt raising `+X` underside into `B_squish` (`|nx| ∈ [0.33..0.40]`). Keep (`w=5`). |
| 16 | `BitFSPyramid2Zone` | `Inverse::DynGeo` | `PyramidTilt slot=84 nx=0 nz=0.19 squish=[-1945,-3071,-356]` | `4→4` | `313 / -134` | **RECALIBRATE** | Hardcodes v3's burning-lava squish (`y=-3071`) & causes `10,466 Other` rejects. Replace with **OOB-rim SE tilt `(nx=+0.38, nz=+0.38)`** (no lava squish point) or **PU-upward pre-tilt `(nx=-0.30, nz=-0.50)`** (`w=5`). |
| 17 | `BitFSPyramid2Zone` | `Inverse::DynGeo` | `PyramidTilt slot=84 nx=0.34 nz=0.42` | `4→4` | `119 / +19` | **RECALIBRATE** | Diagonal Track-lip non-lava squish tilt (`v10` `z=-306`); useful only when Track 85 is near `x ∈ [-2400..-1500]`. Keep at `w=3` (boosted SE tilt `(+0.38,+0.38)` replaces it for OOB Battery). |
| 18 | `BitFSPyramid2Zone` | `Inverse::Arc` | `Platform bhvPlatformOnTrack` | `2→2` | `660 / -133` | **KEEP_LOW** | Track 85 boarding/carry recovery; keep at `w=1.5`. |
| 19 | `BitFSPyramid2Zone` | `Inverse::Arc` | `Box [-2400,-3450,-280]..[-1100,-2000,280]` | `3→3` | `659 / +212` | **RECALIBRATE** | Tighten Y from `[-3450,-2000]` to `[-3065,-2860]` (actual Track top above lava) and lower `w=1.5`. |
| 20 | `BitFSPyramid2Zone` | `Inverse::GoTo` | `Box [-2250,-3450,-280]..[-1550,-3000,280]` | `6→6` | `655 / -288` | **RECALIBRATE** | **Dangerous:** `y_min=-3450` pulls Mario off Pyr1 straight into `-3071` lava! Tighten to `y ∈ [-3065..-2980], z ∈ [-310..-280]` (lip only) and cut `w: 6 -> 1.5`. |
| 21 | `BitFSPyramid2Zone` | `Inverse::GoTo` | `Box [-2300,-3050,-520]..[-2000,-2200,-350]` | `4→4` | `376 / +312` | **KEEP_LOW** | Pyr1 west lip; trim `y_max: -2200 -> -2850` and cut `w: 4 -> 1.5`. |
| 22 | `BitFSBullyInteraction` | `Inverse::EnemyLure` | `Contact/Throw slot=27 pos=[-1945,-2918,-715]` | `6→6` | `119 / +19` | **SCOPE_LENS** | `bullyfst::escort(Route::Pyramid)` only binds on Shelf `[-230,-2866,333]` or Track 85 handoff! Move under `BullyShelfTrackEscort` Lens (`x ∈ [-1800..0]`); already done in `v16`. |
| 23 | `BitFSBullyInteraction` | `Inverse::EnemyLure` | `Contact/Throw slot=27 pos=[2990,-2457,-540]` | `6→6` | `4835 / +480` | **PRUNE_OR_SCOPE** | Upstream dry-ramp Bridge escort (`+4,783u` east of Pyr1!). On `v16` pulls Bully **back east** (`0/272` met). Scope to `x ∈ [1800..3200]` or prune. |
| 24 | `BitFSBullyInteraction` | `Inverse::EnemyLure` | `Contact/Throw slot=27 pos=[768,-2149,-1470]` | `6→6` | `2737 / +788` | **PRUNE_OR_SCOPE** | Upstream upper-west Rim escort (`+2,561u` east!). Scope to `x ∈ [600..3100], y >= -2500` or prune. |
| 25 | `BitFSBullyInteraction` | `Inverse::EnemyLure` | `Contact/Throw slot=27 pos=[1740,-3009,100]` | `6→6` | `3662 / -72` | **PRUNE_OR_SCOPE** | Upstream Sinking Ridge 1 escort (`+3,533u` east!). Scope to `x ∈ [1500..2700]` or prune. |
| 26 | `BitFSBullyInteraction` | `Inverse::EnemyLure` | `Contact/Throw slot=27 pos=[320,-3055,280]` | `6→6` | `2356 / -118` | **PRUNE_OR_SCOPE** | Upstream Sinking Ridge 2 escort (`+2,113u` east!). Scope to `x ∈ [100..1800]` or prune. |
| 27 | `BitFSBullyInteraction` | `Inverse::EnemyLure` | `Contact/Throw slot=27 pos=[206,-3065,185]` | `6→6` | `2214 / -128` | **PRUNE_OR_SCOPE** | Upstream West Sinking edge (`+1,999u` east!). Scope to `x ∈ [-300..500]` or prune. |
| 28 | `BitFSBullyInteraction` | `Inverse::EnemyLure` | `Contact/Launch slot=27 pos=[3072,-2764,266]` | `6→6` | `5001 / +173` | **SCOPE_LENS** | `bullyfst::bind` hard-gates `hdist(home=(2340,580)) <= 1000` (`3,268 Dist` rejects on Pyr1!). Move under `BitFSBullyHome` Lens (`x ∈ [1340..3340]`). |
| 29 | `BitFSBullyInteraction` | `Inverse::EnemyLure` | `EnemyPose slot=27 pos=[2590,-2764,266] yaw=16384` | `4→2` | `4528 / +173` | **SCOPE_LENS** | Fails all `9,055 / 9,055` on Pyr1 (`NoSolution`). Move under `BitFSBullyHome` Lens (`x ∈ [1340..3340]`). |
| 30 | `BitFSBullyInteraction` | `Inverse::PusherClip` | `Slab center=[2662,-2720,266] normal=[1,0,0]` | `4→1` | `4598 / +217` | **SCOPE_LENS_OR_PRUNE** | `0/0/0`, `9,055/9,055 NoSolution`. Move under `BitFSBullyHome` Lens (`x ∈ [2000..3100]`) or prune (`w=0`). |

### 3.3 Recommended New `v18` `Inverse::` Bindings & Lens Additions (Grounded in Live `v17` Physics)

For the next Rust/Atlas PR (replacing the pruned/scoped upstream clutter on Pyramid 1):
1. **Zero-Grid Spatial Scoping Lenses** (all `grid_log2: 0, yaw_sectors: 0`, zero bloat!):
   - `BitFSBullyHome` (`min: [1300, -3100, -500], max: [3350, -2400, 1100]`): hosts #5, #28, #29, #30.
   - `BitFSUpperDeck` (`min: [2400, -1400, -300], max: [4500, 500, 900]`): hosts #1, #3, #7, #8, #9, #10, #11, #12.
   - `BitFSPipeApproach` (`min: [5000, 2500, -800], max: [7500, 5200, 900]`): hosts #13.
   - `BitFSBullyOobBattery` (`min: [-2400, -3070, -1050], max: [-1500, -2800, -300]` inside `BitFSBullyNear`): zero-grid lens distinguishing **Bully `oAction == 100` (sinking)**, **Bully `oAction == 2 && oPosY <= -3150` (active OOB battery!)**, and **Bully `oForwardVel` logarithmic tier (`<20`, `20..50`, `50..200`, `200..2k`, `2k..20k`, `>20k`, `<= 8v` total!)**.
2. **New `Inverse::` Targets on Pyramid 1 (`BitFSPyramid2Zone` / `BitFSBullyOobBattery`):**
   - `Inverse::DynGeo` (`PyramidTilt slot=84 nx=+0.38 nz=+0.38`, `w=5`): tilts SE rim to `y ≈ -3040..-3060` to sink Bully 27 cleanly and reach its OOB hitbox (`y + 123`).
   - `Inverse::DynGeo` (`PyramidTilt slot=84 nx=-0.30 nz=-0.50`, `w=4`): pre-tilts Pyramid 1 into the **proven upward `carry_y > 0` PU-lift regime**.
   - **New Rust `bullyfst.rs` mode (`ContactMode::BatteryCharge` / `OobActivate`):**
     * **Activate:** When Bully 27 is in `BULLY_ACT_LAVA_DEATH` (`act == 100`, `oPosY <= -3150`), punch (`BTN_B`) from Pyramid 1's rim to activate `46.47 u/f` OOB battery while bouncing Mario safely uphill (`-48 u/f`).
     * **Charge:** When Bully 27 is already OOB (`act == 2 && oPosY <= -3150`), steer Mario perpendicularly across Bully's oscillation axis in `ACT_WALKING` (non-attack) so `transfer_bully_speed` grows `oForwardVel` via `sqrt(V^2 + (0.726 * v_m)^2)`.
   - **Global `resolve.rs` Engine Fix Recommendation:** Add a distance/height feasibility guard to `Inverse::GoTo` (or require explicit spatial `Lens` scoping) so distant `GoTo` boxes (`hd > 2500` or `dy > 600`) cannot monopolize `72.64%` of search rollouts when Mario is on a disconnected floor.

---

## 4. Verification & Reproducibility

```bash
P=/workspaces/sm64-combined/sm64-binds/python/.venv/bin/python

# 1. Live JP WASM peer-review physics suite (OOB Battery + Pythagorean charging + Slope + Pole 67 + z=-473 + PU lift)
"$P" venturi/tools/bitfs_0xa_neon_physics_audit.py

# 2. Reproducibly export v17_bitfs_0xa_oob_bully_battery_jp.m64 (6,061 inputs, 0-A, ZERO RAM edits)
"$P" venturi/tools/bitfs_0xa_oob_battery_v17_export.py

# 3. Frame-0 verify v17 milestone
cd /workspaces/sm64-combined/sm64-AI-binds/venturi
python3 tools/venturi_cli.py verify runs/ds_swarm/shared_notes/v17_bitfs_0xa_oob_bully_battery_jp.m64 --rom jp --expect-stars 0

# 4. Programmatic audit of all 30 Inverse:: instances (v16 vs v17)
"$P" /tmp/squad_wt/wt-neon-bitfs-inv-instances/venturi/tools/bitfs_0xa_inverse_instances_audit.py
```

| Artifact / Recording | Verification |
|---|---|
| `v17_bitfs_0xa_oob_bully_battery_jp.m64` (untracked, `runs/ds_swarm/shared_notes/`) | `venturi_cli.py verify --rom jp --expect-stars 0`: **`RESULT PASS`**, 6,061 inputs, **0 A-presses** in `[2960..6061)`, ZERO RAM edits, SHA-256 `0ec6f466b6c4ec5c14979be5d9463c914a8de230a742ae804134f203c953afe7`. |
| `bitfs_0xa_neon_physics_audit.py` | Exited 0; live OOB Battery 0-friction/0-gravity + 6-hit Pythagorean charging + Pole 67 `71.26u` bound + `z=-473` & PU lift checks all reproduced cleanly. |
| `bitfs_0xa_z473_and_charge2_audit.py` | Exited 0; confirmed `v17` OOB oscillation endpoints `(-1710.66,-378.96)<->(-1710.52,-425.43)` and `56u` vertical extraction gap (`-3027` vs `-2971`). |
| `bitfs_0xa_inverse_instances_audit.py` | Exited 0; audited all 30 `Inverse::` instances (`v16` vs `v17`) with 100% telemetry reconciliation. |
