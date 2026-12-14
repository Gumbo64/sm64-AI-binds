# BitFS 0xA (JP) — Cross-Model Peer Audit of Astra #59–#61 & Fable #4–#6, and Live Power-On Bully 27 Track-End Shelf Bridge (`v15`)

Branch: `neon/bitfs-0xa-v14-shelf-bridge` (worktree `/tmp/squad_wt/wt-neon-bitfs-peer-audit`).
Frame `F` is the state after `F` inputs. All power-on recordings are canonical JP `.m64`, **0 A-presses in BitFS** (indices `2960..end`), **zero RAM edits**, and verified from Frame 0 via `venturi_cli.py verify`.

---

## 1. Executive Verdict & Live Power-On Milestones (`v15`)

**Astra #61's conclusion that Bully 27 cannot cross from the dry ramp complex to the Track-End Shelf in a single clear-air hit is REFUTED.**

Astra #61 calculated only unobstructed fall reach from the upper rim (`929.32u` vs `1,247.44u` gap) and the lower deck (`743.45u` vs `1,024u` gap), omitting **two coupled SM64 engine mechanics**:
1. **Object floor bounce (`obj_behaviors.c::calc_new_obj_vel_and_pos_y:279`):** Whenever Bully 27 impacts a non-lava floor with `oVelY < -17.5`, it bounces upward at `oVelY = -(oVelY / 2)`. Dropping from the **Lower Deck (`y = -2457`)** onto the western slope of **Sinking Platform 81** (`y ≈ -3025..-3046`) imparts **`vy = +34.0 u/f`** (or **`+36.0 u/f`** if grazing `z = -306` on tick 16), adding ~128–150u of vertical lift and ~360–420u of extra horizontal travel — enough to sail clean over the 205u lava gap, clear the Track-End Shelf's east wall (`objY + 61.5 > -2866`), and snap via `find_floor`'s 78u overhead window directly onto the **Track-End Shelf (`y = -2866`)**.
2. **Dynamic collision loading distance (`behavior_data.c:1378`, `bhvBitfsSinkingPlatforms`):** Sinking Platform 81 does not override `oCollisionDistance`, so it uses the engine default **`1000.0` units**. From the Upper Rim (`y = -2149, z <= -1289`), Mario is `> 1,900u` away and Sinking Platform 81 is **completely unloaded** (Bully falls through it into lava). From the SW Lower Deck (`y = -2457`), keeping Mario within `hypot(mx - 1126, mz - 307) < 793.9` (e.g., `(1122, -2457, -349)`, 3D distance `892u < 1000`) keeps Sinking Platform 81 100% solid throughout Bully 27's flight.

We also did **not** need the second dry ramp (`f4286..f4475` of `v14`): branching from `v14` at `f4305` on the Lower Deck, using one **surgical walking body-bump** (`transfer_bully_speed` slides Bully `~55u` from `x = 1106.3` to `1051.9`, vs `354u` for a punch) followed by a `1f-Z` crouch-slide + `1f-B` slide-kick, we landed **both Bully 27 AND Mario alive on the Track-End Shelf from power-on**:

| Milestone `.m64` (in `venturi/runs/ds_swarm/shared_notes/`) | Inputs | BitFS A-presses | SHA-256 | End Bully 27 `(X, Y, Z)` / `act` | End Mario `(X, Y, Z)` / `HP` | Frame-0 `verify` |
|---|---:|---:|---|---|---|---|
| `v15_bitfs_0xa_bully_on_shelf_jp.m64` | 4,601 | **0** | `fad7fb01f772a938e0c96ee8a479587a054f8001f2f6e48b0be424c77abf3300` | `(-165.74, -2866.00, -208.84)` / `act=1` (recovered; confirmed alive +200f neutral through f4801) | `(1122.26, -2457.00, -349.47)` / `0x580` | **PASS** |
| `v15_bitfs_0xa_bully_and_mario_on_shelf_jp.m64` | 4,726 | **0** | `f839f15ac846cbbf4a69ec607b952d22941d1fe842780d037674115fef5b66c1` | `(-26.75, -2866.00, -177.22)` / `act=0` (patrolling on shelf) | `(-252.75, -2866.00, 360.00)` / `0x280` (`WALKING`) | **PASS** |

Reproduced deterministically (byte-for-byte identical SHA-256) by `venturi/tools/bitfs_0xa_shelf_bridge.py --export`.

### Power-On Event Trace (`v15_bitfs_0xa_bully_on_shelf_jp.m64` & `v15_bitfs_0xa_bully_and_mario_on_shelf_jp.m64`)

| Frame | Bully 27 `(X, Y, Z)` | `vy` | `fv` | `act` | Event |
|---:|---|---:|---:|---:|---|
| 4305 | `(1259.01, -2457.00, -907.80)` | `0.0` | `0.91` | `2` | Branch from `v14_bully_dry_ramp_jp.m64` on Lower Deck |
| 4363 | `(1322.35, -2457.00, -684.68)` | `0.0` | `42.28` | `2` | Strike #1 SSW from Ramp 2 base (`(1377, -855)`), instant `B` dive-rollout |
| 4457 | `(1400.01, -2457.00, -436.92)` | `0.0` | `38.48` | `2` | Strike #2 due west (`-90°`) from east staging `(1625, -475)` |
| 4473 | `(1106.33, -2457.00, -436.54)` | `0.0` | `0.91` | `2` | Settles 82u inside west edge (`x = 1024`) |
| 4503 | `(1051.93, -2457.00, -447.40)` | `0.0` | `0.91` | `2` | **Surgical walking body-bump** (no `B`, `mag=95`) shifts Bully 54.4u west to edge! |
| 4542 | `(979.69, -2469.00, -382.42)` | `-8.0` | `38.48` | `2` | Airborne after `1f-Z` crouch-slide + `1f-B` slide-kick (`yaw = -14917`) |
| 4557 | `(411.52, -3030.09, -302.59)` | **`+34.0`** | `35.06` | `2` | **Dry bounce off Sinking Platform 81 west slope** (Mario at `(1229, -2457, -358)`, `d=904 < 1000`) |
| 4571 | `(15.43, -2861.00, -236.72)` | `+5.0` | `29.07` | `2` | Clears shelf east wall (`y + 61.5 > -2866`) and snaps via `find_floor` |
| 4572 | `(-10.76, -2860.00, -233.04)` | `+1.0` | `26.45` | `2` | **Crosses `x <= 0` onto Track-End Shelf** |
| 4601 | `(-165.74, -2866.00, -208.84)` | `0.0` | `0.91` | `1` | **Recovers alive on Track-End Shelf (`v15_bully_on_shelf` endpoint)** |
| 4726 | `(-26.75, -2866.00, -177.22)` | `0.0` | `4.55` | `0` | **Mario lands alive walking on Track-End Shelf `(-252.75, -2866, 360)` (`hp=0x280`, 1 lava boost)**; Track 85 at `x = -726.7` (12f before east reversal `-609.3` at f4738) |

---

## 2. Independent Peer Audit of Every Mission Question (Live JP WASM)

All measurements below are reproducible via `venturi/tools/bitfs_0xa_v14_peer_audit.py`.

### (1a) Max Bully 27 Horizontal Speed, Multi-Hit, Bounce, and Lava-Death Interrupt

1. **Attack branch (`interaction.c::interact_bully:1261`):** `INT_ATTACK_NOT_FROM_BELOW` indeed hardcodes `o->oForwardVel = 3392.0f / 73.0f = 46.46575 u/f` regardless of Mario's speed.
2. **Perpendicular body-bump (`interaction.c::bully_knock_back_mario` -> `mario_step.c::transfer_bully_speed`) EXCEEDS `46.47 u/f`:**
   - Because `transfer_bully_speed` only exchanges velocity components **along the center-to-center vector `r`**, a non-attacking Mario bumping a `46.47 u/f` moving Bully perpendicularly preserves Bully's full tangential `46.47 u/f` and adds `(53/73) * v_m` orthogonally: `v_bully = hypot(46.466, 0.726 * v_m)`.
   - **Live JP WASM diagnostic confirmation:**
     - `v_m = 48.0`: post-step `fv = 52.774` -> pre-0.91-friction **`57.994 u/f`** (theory `58.082`).
     - `v_m = 60.0`: post-step `fv = 57.803` -> pre-0.91-friction **`63.520 u/f`** (theory `63.692`).
3. **Dry-bounce reach envelope (Lower Deck -> Sinking Platform 81 -> Track-End Shelf):**
   - Full 256-frame phase sweep (stride 4f, Mario at `(1100, -2457, -320)` so `d = 872 < 1000`): **28 / 65 phases (43.1%, ~104 consecutive frames per 256-frame cycle)** produce direct single-hit dry-bounce landings onto the Track-End Shelf (`x <= 0, y = -2866`) with **34 distinct launch poses** found at peak phase alone (`x ∈ [1030..1120], z ∈ [-400..-308], yaw ∈ [-80°..-64°]`).
   - Grazing the north edge of Sink81 (`z = -306`) on tick 16 (`y = -3069`, 2u above lava) delays floor snap to tick 17 (`vy = -72`), triggering a **`vy = +36.0` super-bounce** (apex `y = -2880`).
4. **JP-only Lava-Death Interrupt (`bully.inc.c:230`, `!VERSION_SH`):**
   - When Bully hits lava (`y = -3071`) from height (`vy = -75`), `calc_new_obj_vel_and_pos_y` sets `oVelY = +37.5` *before* `obj_check_floor_death` sets `oAction = 100` (`BULLY_ACT_LAVA_DEATH`), and `obj_lava_death()` never clears `oVelY`.
   - Because JP does not guard `bully_check_mario_collision()` against `BULLY_ACT_LAVA_DEATH`, colliding with Bully while `act == 100` switches it back to `BULLY_ACT_KNOCKBACK` (`act = 2`) with `oVelY = +37.5` intact.
   - **Live JP WASM confirmation:** Injecting `INT_STATUS_INTERACTED` at `(180, -3071, 0), act=100, vy=+37.5` immediately revived Bully 27 into `act = 2`, launching it airborne for 18 ticks up to apex **`y = -2913.50`** (`+157.5u` above lava, `wall_probe = -2852 > -2866`, `floor_probe = -2835.5 > -2866`). (Not needed for our `v15` shelf bridge, which is 100% dry-bounce!)

### (1b) Complete Collision Map (`x = -1200..+1400`, `z = -2400..+1000`, `y = -3200..-1200`)

From `levels/bitfs/areas/1/collision.inc.c` (829 verts, 1,215 tris) + dynamic collision files:
- **Track-End Shelf (`SURFACE_NOT_SLIPPERY`):**
  - Flat top `y = -2866`: `x ∈ [-306, 0], z ∈ [-306, 922]` (east wall `x = 0`, north wall `z = -306` from `-3071` to `-2866`).
  - West sloped extension `y ∈ [-3020, -2866]`: `x ∈ [-921, -306], z ∈ [307, 922]`.
- **Lower Deck (`y = -2457`, 10 tris):**
  - West block: `x ∈ [1024, 1434], z ∈ [-921, -306]`.
  - South strip: `x ∈ [1434, 2253], z ∈ [-613, -306]` (critical notch at `x > 1434, z < -613`).
  - **Key geometric fact missed by Astra #61's Upper Rim route:** The Lower Deck's SW corner `(1024, -2457, -306)` shares the **exact same `z = -306` line** as Sinking Platform 81 (`z ∈ [-306, 921]`) and the Track-End Shelf (`z ∈ [-306, 922]`), whereas the Upper Rim (`y = -2149`) terminates at `z = -1289` (`983u` further north and `> 1,900u` from Sink81).
- **Sinking Platform 81 (`bhvBitfsSinkingPlatforms`, home `(1126, -3065, 307)`):**
  - Local footprint: `x ∈ [-921, +922]` -> world `x ∈ [205, 2048]`; `z ∈ [-613, +614]` -> world `z ∈ [-306, 921]`; 3 crests (`+56u`) at `x = 513, 1126, 1740`.
  - Measured vertical oscillation: peak `y = -3065.000` (crest `-3009.000`) at f4280, f4536; trough `y = -3112.261` (crest `-3056.261`) at f4408, f4664; exact period **256 frames**.
  - Default `oCollisionDistance = 1000.0` (verified in `data/behavior_data.c:1378` and live WASM).
- **No other intermediate static surfaces** exist between `x = 0` and `x = 1024` below `y = -1200`.

### (1c) Reverse Question & Full `gObjectPool` / Squish-Spot Audit (Peer Review of Astra & Fable)

1. **All Bullies & Enemies in `gObjectPool` (live JP WASM `L19A1`):**
   - **Slot 27 (`bhvSmallBully`):** home `(2340, -2764, 580)` — the **ONLY** Bully in the lower level.
   - **Slots 32, 34, 35 (`bhvSmallBully`):** homes `(-1720, 1331, -340)`, `(-5340, 410, 20)`, `(-5200, 410, 700)` — all in the upper level (`y >= +410`).
   - **Slots 96, 99, 106 (`bhvGoomba`, spawner slot 48):** `(3660, -2764, 300)` — lower level east, `bounce_off_object = 30`, no FST.
   - **Slot 28 (`bhvCirclingAmp`):** `(6600, -2770, 280)` — lower level far east.
   - **Slots 55, 60, 61, 64–66 (`Bobomb`, `FireSpitter`, `Amp`, `Flamethrowers`):** all upper level (`y >= +307`).
2. **All Squish Spots in the Lower Level (`y <= -1200`):**
   - **Static steep ceilings (`-0.5 < ny < -0.01`) below `y = -1200`: `0`.**
   - **Track 85 (`bitfs_seg7_collision_070157E0`):** 2 horizontal floors (`ny = +1.0`) and 8 vertical walls (`ny = 0.0`), **0 native ceilings**. Because `bp = 0x07330000` sets `0x0200` (roll-follow on inclines), its walls tilt into steep ceilings (`|ny| = sin(pitch) < 0.5`) only while ascending/descending the track slopes (`x ∈ [-3160, -1600]` and `[-4954, -3650]`).
   - **Inverted Pyramids 1 & 2 (slots 84 & 83, `(-1945, -3225, -715)` and `(-2866, -3225, -715)`):** Identical `bitfs_seg7_collision_inverted_pyramid` meshes: 2 horizontal floors (`ny = +1.0`, top `-2918` when level) and **4 underside 45° ceilings (`ny = -0.707`)**. Tilting either pyramid by `>= 15°` pushes the raised underside face past 60° (`ny > -0.5`), unlocking the **`act_squished` steep-surface instant un-squish** that preserves unclamped `forwardVel`!
3. **Brutally Honest Assessment of Fable #4/#5/#6's Remaining Blocker:**
   - **Confirmed:** Fable's `transfer_bully_speed` math (`×3` round-trip gain), `act_squished` steep-surface preservation (`vel[1] = 0`, `forwardVel` intact), and direct-route height shortfalls (`647u` short via lava boost, `591u` short via Seesaw 73, `112u` sideways short at pole handstand) all check out against the C source and live JP WASM.
   - **What `v15` unlocks — and what it does NOT yet solve:** `v15` completely solves the **horizontal Bully transport barrier** (getting Bully 27 + Mario to the Track-End Shelf, and Section 2(1d) proves Track 85 -> Pyramid 1 is a single downhill punch!). However, **bringing Bully 27 to Pyramid 1 does NOT by itself supply the missing vertical height (`y = -2918 -> -1279` upper deck / elevator / `L33A1`)**. The next phase after reaching Pyramid 1 must verify whether PU/bully-speed-transfer + BitFS upper-level geometry (or a PU-aligned elevator/slope/ceiling/pyramid-lever trick) can convert horizontal PU speed into `y >= -1279` without pressing `A`.

### (1d) Exact Track 85 Cycle, Bounding Box, and Track 85 -> Pyramid 1 Bypass

- **Important slot correction:** In JP WASM `L19A1`, `bhvPlatformOnTrack` is **`slot 85`** (not slot 76 — slot 76 is an upper-level `bhvBitfsSinkingCagePlatform` at `(3072, 3551.7, 96)`).
- **Behavior params:** `bp = 0x07330000` (`DONT_DISAPPEAR` bit set -> once started in the prefix, Track 85 runs forever without resetting).
- **Exact bounding box:** Local `x ∈ [-306, +307]`, `z ∈ [-306, +307]`, `y ∈ [0, +205]` (`613 × 613 × 205`).
- **Exact live cycle (measured over 2,200f neutral from `v14 f4286`):**
  - Full round-trip period: **`1,081` frames** (speed `10.0 u/f`).
  - **East reversal:** center `x = -609.30` (east edge `-302.30`, top `y = -2867`, `z = 0`) at **f4738, f5819, ...**
  - **West reversal:** center `x = -5739.07` (top `y = -2867`, `z = 0`) at **f5278, f6360, ...**
- **Track 85 -> Pyramid 1 (`slot 84`) bypasses the submerged lava dip (`x = -2000..-2800`)!**
  - Track 85's trajectory dips below lava (`top < -3071`) at Waypoints 11–15 (`x ∈ [-2800, -2000]`), which looked fatal for riding to Pyramid 2 (`x = -2866`).
  - **However, Waypoint 17 (`x = -1600..-1850, top = -2867, north edge z = -306`) is dry AND directly south of Pyramid 1 (`slot 84`, `x ∈ [-2251, -1638], top = -2918, south edge z = -408`) — a gap of only `102` units horizontally and `51` units *downhill*!**
  - **Live JP WASM diagnostic confirmation:** A single northward punch (`yaw = -32768`, `fv = 46.47`) from Track 85 at `(-1850, -2867, -200)` lands Bully 27 cleanly on Pyramid 1 on tick 6 (`(-1850, -2933.93, -466.6)`) and stops alive dead center on Pyramid 1 (`(-1820.5, -2893.12, -748.3)`, `act = 2, fv = 0.94`).
  - Note: A direct level Pyramid 1 -> Pyramid 2 westward hop (`308u` gap) failed on live WASM (clipped tilted edge and died on tick 9), which is irrelevant because **Pyramid 1 (`slot 84`) is geometrically and behaviorally identical to Pyramid 2 (`slot 83`)**.

---

## 3. Concrete Atlas / Directive Blueprint for the Next `atlas_search` Step

To chain `v15_bitfs_0xa_bully_and_mario_on_shelf_jp.m64` (f4726) -> **Track 85 escort (f5819)** -> **Pyramid 1 (`slot 84`, `(-1945, -2918, -715)`)** in `engine/atlases/bitfs_0xa_jp.json` without lens bloat:

1. **Seed:** `runs/ds_swarm/shared_notes/v15_bitfs_0xa_bully_and_mario_on_shelf_jp.m64` (`--trial-from 4726 --forbid-buttons A --no-auto-speed`).
2. **Stage Decomposition (3 lightweight stages, zero spatial grids outside `Stage`):**
   - **`ShelfToTrack85` (f4726..f5830):**
     - Guard: Bully 27 on Track-End Shelf (`x ∈ [-306, 0], y ∈ [-2870, -2860]`).
     - Objective: Stage Bully 27 at `(-265, -2866, 0)` (east of west edge `x = -306`, centered at `z = 0`), wait for Track 85 east arrival (`slot 85 x > -720`, arrives `-609.3` at `f5819`), punch Bully 27 due west (`yaw = -16384`) onto Track 85, and dive/run Mario onto Track 85 (`floor_obj == 85`).
   - **`Track85WestEscort` (Track 85 `x ∈ [-1850, -609]`):**
     - Guard: Bully 27 alive on Track 85 (`y ∈ [-2875, -2855], z ∈ [-306, 307], x ∈ [-1900, -300]`).
     - Physics requirement: Bully 27 does **not** receive `apply_mario_platform_displacement` from `bhvPlatformOnTrack`, so while Track 85 moves west at `10 u/f`, Bully stays stationary in world X and drifts toward Track 85's east edge (`track_x + 307`).
     - Directive: Every ~30 frames (whenever `bully_x > track_x - 50`), Mario (standing on Track 85 east of Bully) punches/crouch-slides Bully 27 west along Track 85 (`~340u` slide, staying inside `[track_x - 280, track_x + 280]`). Needs ~4 punches to escort Bully from `x = -610` to `x = -1850` (~125 frames, well before the submerged dip at `x = -2000`!).
   - **`Track85ToPyramid1` (`track_x ∈ [-1900, -1620]`):**
     - Guard: Bully 27 on Track 85 with `x ∈ [-2100, -1650]`.
     - Objective: Position Mario south of Bully 27 (`z > bully_z + 100`) on Track 85 and punch due north (`yaw = -32768`, `46.47 u/f`) across the 102u downhill gap directly onto **Pyramid 1 (`slot 84`, `x ∈ [-2251, -1638], z ∈ [-1021, -408], y ≈ -2918`)**, then dive/lava-boost Mario onto Pyramid 1 (`floor_obj == 84`).
3. **Anti-Bloat Lens Rules (strictly obeying `v81–v84` guardrails):**
   - Keep `grid_log2: 0, yaw_sectors: 0, sectors: 0` on all non-`Stage` lenses.
   - Add ONE compact `BullyTrackEscort` milestone lens (`<= 8` values: `0=shelf_wait`, `1=shelf_staged`, `2=on_track_east`, `3=on_track_mid`, `4=on_track_wp17`, `5=on_pyr1_alive`, `6=mario_and_bully_on_pyr1`), silent whenever `bully_x > 10` or `bully_act == 100`.
   - Reuse existing `BitFSBullyInteraction` (`speed_step: 8`) only when `bully_x <= 0`.

---

## 4. Verification Summary

- `python3 tools/venturi_cli.py verify runs/ds_swarm/shared_notes/v15_bitfs_0xa_bully_on_shelf_jp.m64 --rom jp --expect-stars 0`: **`RESULT PASS`** (`L19A1`, `4601` inputs, `0` A-presses in BitFS, `0` RAM edits).
- `python3 tools/venturi_cli.py verify runs/ds_swarm/shared_notes/v15_bitfs_0xa_bully_and_mario_on_shelf_jp.m64 --rom jp --expect-stars 0`: **`RESULT PASS`** (`L19A1`, `4726` inputs, `0` A-presses in BitFS, `0` RAM edits).
- `venturi/tools/bitfs_0xa_shelf_bridge.py --export`: deterministically regenerates both `.m64` files with exact matching SHA-256 hashes.
- `venturi/tools/bitfs_0xa_v14_peer_audit.py`: reproduces all static/dynamic collision bounds, `gObjectPool` inventory, Track 85 cycle, and isolated diagnostics on live JP WASM.
