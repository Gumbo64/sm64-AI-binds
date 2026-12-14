# SSL Literal B-Button-Only (1-Bit) Physics, Alternate-RNG Seeds & Route Blueprint

**Author:** Native AGY Neon #2 (strict cross-model rotation after Codex Astra #78 `17189cc` / `bb61d17`)  
**Scope:** Pure Python/WASM empirical analysis, verified alternate-RNG + alternate-GT power-on US entry seeds, full 1-bit locomotion/turning/RNG physics map, and concrete route + lens/directive blueprints for `SSL:1`, `SSL:2`, and `SSL:7` (100 Coins).  
**Constraint verified:** From SSL Area 1 entry onward, **only `(0, 0, 0)` and `(0x4000, 0, 0)`** (1-bit B-button only, zero joystick, zero other buttons, zero RAM edits).

---

## 1. Verified Alternate-RNG + Alternate-GT Power-On Seeds (ZERO RAM Edits)

Codex Astra #78's initial seeds (`us_ssl_act1_gt68543.m64`, `us_ssl_act2_gt69341.m64`) shifted `gGlobalTimer` (`+4f` / `+6f`) via Act Select waits, which do **not** advance `gRandomSeed16` (`0x1877` / `0xc010` matched the reference). By inserting a 1-frame neutral tweak in Castle Basement (`L6A3`) right before entering the SSL wall (triggering different landing/walk dust RNG before warp) plus an Act Select wait, `venturi/tools/ssl_bonly_make_alt_seeds.py` generated genuinely alternate-RNG **and** alternate-GT US power-on prefixes, both **Frame-0 verified** via `venturi_cli.py verify --rom us`:

| File under `venturi/runs/ssl_bonly/` | Act | `F` | Stars | SSL mask | `gRandomSeed16` | `gGlobalTimer` | `Δgt` vs Ref | `cf` | Frame-0 Verify |
|---|---:|---:|---:|---|---:|---:|---:|---:|---|
| *(Reference WR `us_v135`)* | 1 | 68,538 | 59 | `0x00` | `0x1877` | 68,539 | `0` | 4 | ref |
| `us_ssl_act1_gt68543.m64` *(Astra)* | 1 | 68,542 | 59 | `0x00` | `0x1877` *(same)* | 68,543 | `+4` | 4 | PASS |
| **`us_ssl_act1_alt_rng_gt.m64`** *(Neon)* | **1** | **68,604** | **59** | **`0x00`** | **`0x3c24`** *(new)* | **68,605** | **`+66`** | **4** | **PASS (`first_hit@68063`)** |
| *(Reference WR `us_v135`)* | 2 | 69,334 | 60 | `0x01` | `0xc010` | 69,335 | `0` | 4 | ref |
| `us_ssl_act2_gt69341.m64` *(Astra)* | 2 | 69,340 | 60 | `0x01` | `0xc010` *(same)* | 69,341 | `+6` | 4 | PASS |
| **`us_ssl_act2_alt_rng_gt.m64`** *(Neon)* | **2** | **69,382** | **60** | **`0x01`** | **`0x3de8`** *(new)* | **69,383** | **`+48`** | **4** | **PASS (`first_hit@68928`)** |

### Bonus Verified 1-Bit B-Only Milestone Replay (ZERO RAM Edits)
- **`runs/ssl_bonly/us_ssl_act1_alt_rng_gt_bonly_corkbox_milestone.m64`** (`F=71,429`, **2,825 consecutive frames** strictly `(0,0,0)` / `(0x4000,0,0)` from `us_ssl_act1_alt_rng_gt.m64`, **Frame-0 `verify` PASS**, `coins=2`, `hp=0x580`, `rng=0x2adf`):
  * Lands on spawn platform (`+39f`), waits `57f`, punches East (`1.933 u/f`) into **Crazy Box #1** `(1120, 38, 6480)`, rockets **2,987u** East to `(4055, 0, 6574)`, steers via **Fly Guy / Bob-omb knockback** to `yaw = +29,786 (+163.6°)` (NNE), crosses ~3,200u North to `(5901.8, 51.0, 3550.1)`, **grabs `bhvBreakableBoxSmall`** (the 3-coin loop box), and throws it!

---

## 2. Empirical 1-Bit (`B`-Only, Zero Stick) Locomotion & Speed Map

Measured live in US WASM from `us_ssl_act1_alt_rng_gt.m64` (spawn `(655, 1038, 6566)` -> lands to `ACT_IDLE` at `+39f`, `(699.50, 38.00, 6566.00)`, `yaw=+16384` = `+X`):

| Mode / Primitive | Exact Speed (`u/f`) | Vertical Lift | RNG / Frame | Mechanics Notes |
|---|---:|---:|---:|---|
| **Optimal 1st-punch loop** (`B` 1f right on `ACT_IDLE`, ~15f period) | **`1.933 u/f`** (`232u / 120f`) | `0u` | `+0` extra | `10+7+5+3+2+1+1 = 29.0u` over 7f, then 8f wind-down back to `IDLE`. **2.7× faster than B-mashing!** |
| **Rapid B-mash (`1on/1off` .. `tap/10f`)** | `0.725 u/f` (`87u / 120f`) | `0u` | `+0` extra | **TRAP!** Pressing `B` during `ACT_PUNCHING` chains 2nd punch + ground kick with 30+ zero-velocity recovery frames! |
| **Hold `B` continuously** | `0.242 u/f` (`29u / 120f`) | `0u` | `+0` extra | Only fires once on rising edge (`INPUT_B_PRESSED`). |
| **Crazy Box Bounce (`ACT_CRAZY_BOX_BOUNCE`, `0x000008AE`)** | **`27.7 u/f`** (`2,987u / 108f`) | **`+1,250u`** (up to `y=1,726` off SW Pillar!) | Dust on 3 landings | `B` grabs `bhvJumpingBox`. 3 forced bounces: `(vy=45, fv>=32)`, `(vy=60, fv>=36)`, `(vy=100, fv>=48)` -> lands into `ACT_STOMACH_SLIDE` + spawns 5 yellow coins! |
| **Fire Sprint (`ACT_BURNING_GROUND`, `0x00020449`)** | **`25–32 u/f`** (80f duration) | **Climbs `45°` slippery slopes to `y=1,787`!** | Fire particles | **Ignores `mario_floor_is_slippery`!** Triggered by Fire Fly Guys / Fire Spitters; runs straight up `45°` pyramid faces with zero stick and zero buttons! |
| **Tweester Lift (`ACT_TWIRLING`, `0x108008A4`)** | `~0 u/f` lateral | **`y = 1,733.9`** | Sand particles | Entering `bhvTweester` `(-3600, -200, 2940)` lifts Mario vertically past both Star 2 (`y=1200`) and Klepto (`y=1228`). |
| **Hold + Throw (`ACT_HOLD_IDLE` `0x08000207` + `B`)** | Object `fv=40, vy=20` | — | Dust on box slide | Even at `fv=0`, pressing `B` in `ACT_HOLD_IDLE` executes `ACT_THROWING` (`0x80000588`), launching `bhvBreakableBoxSmall` at `fv=40, vy=20`! |

### Complete 1-Bit Yaw-Turning Taxonomy (Zero Stick)
1. **Mandatory Spawn Crazy Box #1 (`(1120, 38, 6480)`):** `0/20` wait timings bypass it — punching East always grabs Crazy Box #1 at `(1072, 38, 6566)` and launches Mario to `(4055, 0, 6574)`.
2. **Enemy Knockback Steering (Primary 360° Aiming Engine):**
   - Right after Crazy Box #1 lands at `(4207, 0, 6574)`, **Fly Guy #1 `(3500, 149, 5600)`** and **Bob-omb #2 `(3800, 0, 6000)`** chase Mario and trigger `FORWARD_GROUND_KB` / `BACKWARD_GROUND_KB`, setting `mario.yaw` from the exact relative angle `atan2s(mario.z - obj.z, mario.x - obj.x)`.
   - Sweeping just a single initial wait `w ∈ [0..59f]` at spawn unlocks continuous headings from **`-2.6°` through `+170.6°` and `-155.8°`** (e.g., `w=32f -> +138.7°`, `w=35f -> +170.6°`, `w=36f -> -155.8°`, `w=57f -> +163.6°` straight to the Small Cork Box, followed by Goomba knockback to **`-134.5°`** straight NW toward the pyramid!).
   - Downstream, **Goombas `(5535..6068, 51, 2800..3911)`**, **Pokeys (×4)**, **Fly Guys (×3)**, and **Bob-ombs (×2)** provide repeatable mid-course yaw re-aiming stations.
3. **Very-Slippery Sand Dune Sliding (`ACT_BUTT_SLIDE` / `ACT_STOMACH_SLIDE`):**
   - Empirically verified at `(1000, 300, 5400)`: `SURFACE_VERY_SLIPPERY` (`ny <= 0.985`, 90 triangles across SSL) continuously rotates `mario.yaw` every frame (`+90° -> +109.7° -> +55.1° -> +26.9° -> -18.1°`), locking the exit yaw permanently when sliding stops (`ACT_BUTT_SLIDE_STOP`) — or immediately via `B` (`ACT_FORWARD_ROLLOUT`) when in `ACT_STOMACH_SLIDE` / `ACT_DIVE_SLIDE` off steep slopes (`!(input & INPUT_ABOVE_SLIDE)`).
   - Note: `B` does **not** cancel `ACT_BUTT_SLIDE` (only `A` does).
4. **Wall Reflection & Fixed-Yaw Warps:**
   - During `ACT_CRAZY_BOX_BOUNCE`, `AIR_STEP_HIT_WALL` calls `mario_bonk_reflection(m, FALSE)`, reflecting heading off walls/pillars (e.g. SW Pillar bounce!).
   - **Palm Tree Fading Warps** (`(6930, 0, -4871) <-> (-5943, 0, -4903)`) hard-set Mario's yaw to **`49°` (`+8,920`)** or **`159°` (`+28,945`)** and teleport across the entire map!
   - **Pyramid Entrance Warp** (`(-2048, 0, 56)`) enters Area 2 at `(0, 300, 6451)` facing `180°` (confirmed live via `ACT_BURNING_GROUND` South-face entry!).

---

## 3. Exact 1-Bit RNG Control Budget (`gRandomSeed16`) in SSL Area 1

Empirically measured on `us_ssl_act1_alt_rng_gt.m64` via single-behavior ablation over 60 neutral frames:

- **Baseline ambient RNG burn:** **`6.15 calls/frame`** (range `4–9 calls/f`, 369 calls / 60f):
  1. `bhvBobomb` (×2): **`+2.00 calls/f`** (`curr_obj_random_blink`)
  2. `bhvFlyGuy` (×3): **`+1.98 calls/f`** (idle jitter / lunge roll)
  3. `bhvJumpingBox` (×2): **`+1.33 calls/f`** (random hop velocity & wait timer)
  4. `bhvBobombBuddyOpensCannon` (×1): **`+0.92 calls/f`** (`curr_obj_random_blink`)
  5. `bhvGoomba` (×3): **`+0.07 calls/f`** (periodic turn timer)
- **Flat-ground `ACT_PUNCHING` extra RNG cost:** **`0` calls!** (Tested `w=0..15f` single B-tap -> `1/16` distinct RNG states at `+60f`: all hit `0xa146`.)
- **Implication for 1-Bit Inverse-RNG Control:**
  - Every `1` frame of neutral wait before an RNG-dependent event (coin spawn scatter, enemy lunge, Klepto target switch) advances `gRandomSeed16` by **`~6.15` steps**, sweeping fresh pseudo-random states at 1f resolution without changing Mario's position!
  - Additional non-time-aligned RNG shifts come from landing dust (Crazy Box bounces, slope drop-offs), box sliding dust (`small_breakable_box_spawn_dust`, 2 calls/frame while `fv > 20`), and Tweester sand particles (`bhvTweesterSandParticle`).

---

## 4. Concrete B-Only Route Blueprints & Checkpoints

### A. `SSL:1` — In the Talons of the Big Bird (Klepto + Star Drop)
- **Engine facts verified live (`klepto.inc.c` + US WASM):**
  - Act 1 Klepto spawns at `(2200, 1174, -2820)` holding the star (`oAnimState = 2`), orbiting 3 targets at `y ≈ 1,228–1,250` (rising `+400..+800u` during transits): `T0=(2200, 1250, -2820)`, `T1=(-6200, 1250, -2800)`, `T2=(-6200, 1250, 1150)`.
  - `sKleptoHitbox` has `INTERACT_HIT_FROM_BELOW`, `radius=160, height=250`. Live tests confirmed **`FREEFALL`, `JUMP_KICK`, `DIVE`, and `TWIRLING` ALL strike Klepto on frame 1 (`KLEPTO_ACT_STRUCK_BY_MARIO == 6`)** as long as Mario is not in `ACT_SLEEPING` or `(ACT_FLAG_SHORT_HITBOX | ACT_FLAG_BUTT_OR_STOMACH_SLIDE)`.
  - Minimum AGL over solid terrain: **SW Pillar `(-5896, 1024, 773)`** (`AGL = 204.9u`, `klepto_y = 1228.9`), **Pyramid Top `(-2048, 1280, -1024)`** (`AGL = 295.0u`, `klepto_y = 1566`), **NE Pillar `(1805, 896, -2536)`** (`AGL = 306.3u`, `klepto_y = 1202`).
  - **CRITICAL PHASE 2:** When struck, Klepto calls `spawn_default_star(-5550.0f, 300.0f, -930.0f)` — the star spawns at fixed coordinates `(-5550, 300, -930)` over flat `y=0.0` `SURFACE_DEFAULT` sand and settles at collectible ground height (`y ≈ 90`)!
- **B-Only Route Checkpoints (`SSL:1`):**
  1. **Launch & Steer NW:** Crazy Box #1 `(1120, 38, 6480)` -> `(4055, 0, 6574)` -> Fly Guy #1 / Bob-omb #2 knockback to West/NW (or via Goombas at `(5535..6068, 51, 2800..3911)` to `-134.5°`, already demonstrated live!).
  2. **Cross to West Desert & Crazy Box #2 `(-5200, 0, 1700)`:** Aiming Crazy Box #2 at `deg ∈ [-160°, -155°]` or `[-130°, -105°]` bounces Mario to **`y = 1,300..1,726`** directly through Klepto's `T2` / `T1` orbit (`(-6070, 1726, -169)` / `(-6921..-7267, 1300..1563, 252..1145)`) AND lands Mario right at **`(-5500..-5886, 0, -307..+317)`** — immediately adjacent to the star drop `(-5550, 90, -930)`!
     *(Alternative hit spots: Tweester `(-3600, -200, 2940)` lifting to `y=1,734`, or `ACT_BURNING_GROUND` over the pyramid top `y=1,566..1,787`!)*
  3. **Collect Star Drop:** Punch/steer from landing spot straight to `(-5550, 90, -930)` -> collect `SSL:1`!

### B. `SSL:2` — Shining Atop the Pyramid (`(-2050, 1200, -580)`, alcove floor `y = 1103`)
- **Geometry proof (`levels/ssl/areas/1/collision.inc.c`):**
  - **ALL 4 outer pyramid faces are `SURFACE_HARD_SLIPPERY` at `45.0°` (`ny = 0.707`)** (even the North base lip is `36.4°`, `ny = 0.805 < 0.9397`). None of the 4 faces can be punch-walked up!
  - Crazy Box #2 from `(-5200, 0, 1700)` aimed at `deg = +127°` peaks at `(-3325, 1125, 344)` and reaches `(-3004, 681, 87)` (`1,274u` short of Star 2).
- **Live-Verified B-Only Climb Engine — `ACT_BURNING_GROUND` (`0x00020449`):**
  - Because `act_burning_ground()` (`mario_actions_moving.c:1316-1368`) never checks `mario_floor_is_slippery`, getting set on fire by **Fire Fly Guy #3 `(-3400, 1160, -1120)`**, **Fire Fly Guy #2 `(1440, 800, -960)`**, or **Fire Spitter `(-386, 512, -2228)`** causes Mario to sprint at `25–32 u/f` straight up the `45°` pyramid face for 80 frames with zero stick and zero buttons!
  - Live US WASM verification of `ACT_BURNING_GROUND` climbs:
    * `NorthBase(-2050, -2300) -> S`: **`max_y = 1,787.0`, `min_d_Star2 = 108.9u`**
    * `EastSlope(-800, -580) -> W`: **`max_y = 1,349.9`, `min_d_Star2 = 150.0u`**
    * `SouthEastOffDoor(-1800, 600) -> N`: **`max_y = 1,545.5`, `min_d_Star2 = 271.4u`**
- **B-Only Route Checkpoints (`SSL:2`):**
  1. Crazy Box #1 -> knockback turn toward the Pyramid's North, East, or West fire source (`(-386, 512, -2228)` Fire Spitter, `(1440, 800, -960)` or `(-3400, 1160, -1120)` Fire Fly Guy).
  2. Align heading toward the pyramid center `(-2050, -580)` (using enemy knockback / dune slide) and catch fire -> `ACT_BURNING_GROUND` sprints straight up the `45°` pyramid face onto the `y=1,280` crown / `y=1,103` alcove -> collect `SSL:2` at `(-2050, 1200, -580)`!

### C. `SSL:7` — 100 Coins (The 3-Coin Respawning Cork Box Loop + 1-Bit RNG Manip)
- **Full `gObjectPool` & C-Source Proof (`breakable_box_small.inc.c` lines 46–95):**
  - Total fixed coins in SSL: **74** in Area 1 (`2` Crazy Boxes `10c`, `4` Pokeys `20c`, `8` Red Coins `16c`, `2` coin lines `10c`, `3` Fly Guys `6c`, `4` pillar coins `4c`, `3` Goombas `3c`, `1` Small Cork Box `3c`, `2` Bob-ombs `2c`) + **62** in Area 2 = `136`, but most Area 1 red/pillar coins and Area 2 upper coins are unreachable or extremely hard under B-only, and Area 2 has no return warp to Area 1.
  - Exhaustive grep of all SM64 behaviors + SSL Area 1's 71 active objects proves **`bhvBreakableBoxSmall` at `(5900, 51, 3440)`** is the **ONLY 3-coin + `create_respawner` object in SSL**:
    * `bhvGoomba` (`1c`), `bhvFlyGuy` (`2c`), `bhvPokey` (`5c` blue coin on head, `0c` on regrown body parts), `bhvJumpingBox` (`5c`) never respawn.
    * `bhvBobomb` respawns, but `bobomb_spawn_coin()` sets `oBehParams = 0x100` (copied to `bhvRespawner`), preventing any coin after the 1st.
    * **`bhvBreakableBoxSmall` (`breakable_box_small.inc.c:46-95`)**:
      - When thrown (`B` in `ACT_HOLD_IDLE`), `oBreakableBoxSmallReleased = 1`, `oBreakableBoxSmallFramesSinceReleased = 0`, `oForwardVel = 40`, `oFriction = 0.99`.
      - On any frame where `object_step()` returns `sp1E & 2` (wall hit OR steep floor), `small_breakable_box_act_move()` calls **`obj_spawn_yellow_coins(o, 3)`** (`9` RNG rolls: `oForwardVel`, `oVelY`, `oMoveAngleYaw` × 3 coins) and sets `o->activeFlags = ACTIVE_FLAG_DEACTIVATED`.
      - Immediately afterward in the **same** `breakable_box_small_idle_loop()` call, line 93 runs `breakable_box_small_released_loop()`: if `oBreakableBoxSmallFramesSinceReleased == 900`, it increments to `901 > 900` and calls **`create_respawner(MODEL_BREAKABLE_BOX_SMALL, bhvBreakableBoxSmall, 3000)`**!
      - **Result:** Breaking the box on exact frame `+907f` after throw (`FramesSinceReleased == 900`) triggers **BOTH 3 yellow coins AND a `bhvRespawner`** (`minSpawnDist = 3000`)!
      - Live boundary confirmed in US WASM: throwing along `deg = -60.033°` breaks at `+887f` (`3` coins) while `deg = -60.0348°` (or `+2u` shift) despawns at `+907f` (`respawner = True`), pinpointing the exact sub-unit / angle boundary for the simultaneous double-trigger!
- **B-Only 100-Coin Loop Checkpoints (`SSL:7`):**
  1. **Reach Small Cork Box `(5900, 51, 3440)`:** Already achieved in `2,825f` with zero RAM edits (`us_ssl_act1_alt_rng_gt_bonly_corkbox_milestone.m64`)!
  2. **Frame-900 Double-Trigger Break + 1-Bit RNG Coin Scatter:** Throw the box along the boundary angle/distance so it breaks at `oBreakableBoxSmallFramesSinceReleased == 900`, timing `Wait` frames (`6.15` RNG calls/f) so the 3 `bhvMovingYellowCoin` objects (`9` RNG rolls) land directly along Mario's B-only line.
  3. **Respawn Excursion (`> 3,000u` from `(5900, 51, 3440)`):** Punch West/SW past `d > 3,000u` (e.g. near Fly Guy #1 `(3500, 149, 5600)` at `3,228u` or Bob-omb #2 `(3800, 0, 6000)` at `3,310u`, using enemy knockback or sand-dune slide to U-turn back toward `(5900, 51, 3440)`) -> `bhvRespawner` spawns a fresh `bhvBreakableBoxSmall`.
  4. **Repeat `~33×`** (or `~25–30×` combined with Crazy Box #1 `5c`, 3 Goombas `3c`, Fly Guy `2c`, Pokey `5c`) -> **100 coins -> `SSL:7`**!

---

## 5. Concrete Recommendations for Next Rust Rotation (`BOnly::*` Directives & `ssl_bonly_us.json`)

### Directive Upgrades (`engine/src/directives/`)
1. **Fix `BOnly::PunchAdvance` (HIGHEST IMPACT — 2.7× speed gain!):**
   - Current genome B-spacing wastes 60%+ of frames in the 2nd-punch/ground-kick recovery trap (`0.72 u/f`).
   - Make `BOnly::PunchAdvance` emit a **1-frame B tap strictly when `action == ACT_IDLE` or `action ∈ {ACT_DIVE_SLIDE, ACT_STOMACH_SLIDE}`** (yielding **`1.933 u/f`**), with genome-controlled **optional idle wait `0..16f`** between punches (which simultaneously preserves 1-bit RNG control at `6.15 calls/f`!) and an explicit toggle for **`ACT_HOLD_IDLE` -> press `B` (throw)** vs wait!
2. **Add `BOnly::KnockbackSteer` (or extend `BOnly::WaitAndTap`):**
   - When within `1,200u` of a turning enemy (`bhvFlyGuy`, `bhvBobomb`, `bhvGoomba`, `bhvPokey`, `bhvFireSpitter`), allow variable neutral waits (`0..120f` in 1f steps) followed by punch-advance so Venturi systematically populates **all yaw sectors** and discovers `ACT_BURNING_GROUND` fire-climb entries!
3. **Add `BOnly::CorkBoxThrow` micro-policy for `SSL:7`:**
   - When `heldObj` is `bhvBreakableBoxSmall`, sample wait-before-throw (`0..40f`, shifting `gRandomSeed16` by `~6.15/f` for the 9 coin-scatter RNG rolls) + throw, then hold neutral/advance until `FramesSinceReleased >= 900` or respawn excursion.

### Atlas & Lens Upgrades (`engine/atlases/ssl_bonly_us.json` — Zero-Tolerance Bloat Compliant!)
All new lenses MUST keep `grid_log2: 0`, `<= 24v`, and stay 100% silent outside their target regime:
1. **Upgrade `YawHeading` resolution (`8 -> 16` sectors, `22.5°` bins, `16v`):** `45°` bins alias critical knockback headings (e.g., `+163.6°` to Small Cork Box vs `+138.7°` into quicksand). `16` sectors stays strictly within the `<= 16v` guardrail while separating aiming corridors cleanly.
2. **Add `BOnlyStateLane` (action-class preservation lens, `<= 6v`, silent on normal `IDLE`/`PUNCHING`):**
   - Emit distinct non-zero lane values ONLY for rare high-leverage B-only states: `1=CRAZY_BOX_BOUNCE`, `2=BURNING_GROUND/FALL`, `3=TWIRLING`, `4=HOLD_IDLE/PICKING_UP`, `5=KNOCKBACK_TURN`. Prevents fast flat-ground cells from overwriting Crazy Box, Fire Climb, or Cork Box grab states!
3. **Add `KleptoStarDrop` Phase-2 Lens for `SSL:1` (`<= 6v`, silent until Klepto is struck!):**
   - Currently `KleptoHit` stops guiding once `Klepto.oAction == 6` (`dead_actions: [0, 6]`). Add a companion lens active ONLY when `SSL:1` is unowned AND `Klepto` is struck (`oAction ∈ {5, 6, 7}` or `bhvSpawnedStar` exists near `(-5550, *, -930)`), keying distance bands (`step: 1000, max_dist: 6000`) to `(-5550, 90, -930)`.
4. **Add `CorkBoxLoop` Lens + `coin_step: 3` for `SSL:7` (`<= 7v`, silent when `SSL:7` owned!):**
   - Change `Stage.Course_SSL.coin_step` from `10` to **`3`** (so EVERY 3-coin Small Cork Box cycle opens a fresh coin bucket instead of stalling for 4 consecutive cycles!).
   - Add a `CorkBoxLoop` phase lens (`0=silent/far`, `1=near_box <600u`, `2=holding_box`, `3=released <850f`, `4=frame900_window 850..905f`, `5=respawner_near <3000u`, `6=respawner_far >=3000u`).

---

## 6. Reusable Tools Added on Branch `neon/ssl-bonly-physics-and-alt-rng`
- `venturi/tools/ssl_bonly_make_alt_seeds.py` — Generates & checks true alternate-RNG + alternate-GT US power-on SSL Act 1 & Act 2 entry prefixes.
- `venturi/tools/ssl_bonly_physics_scout.py` — Parses SSL Area 1 collision geometry (`normal.y`, pyramid faces, pillars, water), dumps full decoded `gObjectPool`, benchmarks 1-bit B-only locomotion speeds & RNG sensitivity, probes eastward B cadences, and profiles Klepto's orbit.
- `venturi/tools/ssl_bonly_mechanics_probe.py` — Maps the 1-bit knockback yaw spectrum, Crazy Box #1 bypass test, slope slide yaw drift, Tweester max height, Crazy Box #2 arcs, Small Cork Box throw physics, and Klepto low-AGL windows.
- `venturi/tools/ssl_bonly_route_verify.py` & `venturi/tools/ssl_bonly_proofs.py` & `venturi/tools/ssl_bonly_milestone_and_corkbox.py` — Live-verify `ACT_BURNING_GROUND` pyramid climbs, Klepto hitbox interactions (`KLEPTO_ACT_STRUCK_BY_MARIO == 6`), Small Cork Box Frame-900 double-trigger boundary, exact ambient RNG caller attribution (`6.15 calls/f`), and export the Frame-0 verified 2,825f pure 1-bit B-only Cork Box milestone `.m64`.
