# ABC Trials 0xA (`Ascent17 -> Ascent19`, Trials 18–22) — Backward Diagnostic Shooting, Real-N64 Parity Audit & Rust Directive Blueprint

**Agent:** Native AGY Neon #2 (Cross-Model Rotation: Codex Astra #62 -> Native Neon #2)  
**Branch:** `neon/abc-trials-t18-bobomb-backward-shoot`  
**Rules:** `0` A-presses, ZERO RAM edits in any exported `.m64`, ZERO reference inputs, dual-verified on BOTH `sm64_headless_abc_trials.wasm` and real `abc_trials.z64` via `libmupen64plus` (fresh blank EEPROM).

---

## 1. Executive Summary & Dual-Verified Frame-0 Milestones

Starting directly from Astra #62's continuous verified prefix (`astra_continuous_t17_0xa.m64`, `7,925` inputs, grounded on `Ascent17 Y = 6359`), Backward Diagnostic Shooting unlocked **two full consecutive trials** — **Trial 18** (`Bob-omb 131` 1,278u gap clear + `Goomba 120`/`Bob-omb 119` bulldoze & bounce -> `Ascent18 Y = 6588`) AND **Trial 19** (`Chuckya 130` void-dip wake-up + ledge-grab + 1f lip air-dive rollout grab -> throw onto `Ascent19 Y = 6876`) — with **100% bit-for-bit WASM + real `libmupen64plus` parity** and `0` A-presses:

| Artifact (untracked in `venturi/runs/abc_trials/`) | Inputs | Prefix Match (`T17`) | A-Presses (WASM / N64) | Milestone Reached | Max Y | End Grounded State (`L9A1`) | Real N64 `libmupen64plus` Parity | SHA-256 |
|---|---:|---:|---:|---|---:|---|---|---|
| `neon_continuous_t18_0xa.m64` | **8,819** | `7,925 / 7,925` exact | `0 / 0` | **`Ascent18`** (`Y = 6588`) | `6588.000` @ `f8787` | `(-2719.868, 6588.000, 6361.762)` `ACT_IDLE (0xc400201)` `fv=0.00` `rng=0x8d4c` `gt=8820` | **PASS `8,819 / 8,819`** (`diffs={}`) | `1cfa2b15a1a74c0655a022d33bffa550f6a77898285dafebeb61c1efb7f35351` |
| `neon_continuous_t19_0xa.m64` | **9,127** | `7,925 / 7,925` exact | `0 / 0` | **`Ascent19`** (`Y = 6876`) | `7249.771` @ `f9081` | `(-4035.369, 6876.000, 6299.455)` `ACT_IDLE (0xc400201)` `fv=0.10` `rng=0x6078` `gt=9128` | **PASS `9,127 / 9,127`** (`diffs={}`) | `ea0b418f5aadec87b1816e937cfa907583bc6980f2da106636f32aad6c09b4b7` |

**Honest status:**
- **Trial 18 (`Ascent18 Y = 6588`)** and **Trial 19 (`Ascent19 Y = 6876`)** are **100% solved from power-on and dual-verified on real N64**.
- **Trials 20–22 (`Ascent20 Y = 7322` through `Ascent23 Y = 9577`)** have complete geometry, object-slot, and mechanic analysis documented below (Sections 4–5), ready for immediate follow-on continuation from `neon_continuous_t19_0xa.m64` (`f9,127`).

---

## 2. CRITICAL REAL-N64 SIMULATOR PARITY BUG DISCOVERED (`0x802F3C98`: Poison 1-Up Mushrooms)

During initial dual verification of Trial 18A, our first landing at `(1255.8, 6359.0, 6057.0)` passed WASM cleanly (`hp = 640`), but **instantly killed Mario on real `libmupen64plus` at `poll 8197 -> 8198` (`hp: 640 -> 0`, `ACT_STANDING_DEATH = 0x00021311`)**.

### Root Cause (Verified by MIPS Binary Diff vs Retail US ROM)
Comparing `abc_trials.z64` against `baserom.us.z64` in the main MIPS segment revealed an unported 3-word patch inside `bhv_1up_interact()` at **RAM `0x802F3C7C..0x802F3CA4`**:

```text
802f3c7c: base=3c043058  abc=3c042420   # play_sound: 1-Up jingle -> death sound
802f3c90:      3c0e8033                 # lui $t6, 0x8033
802f3c94:      8dced93c                 # lw  $t6, gMarioState
802f3c98: base=81cf00ad  abc=a5c000ae   # lb $t7, 0xAD($t6) [numLives]  -->  sh $zero, 0x00AE($t6) [gMarioState->health = 0]
802f3c9c: base=25f80001  abc=00000000   # addiu $t8, $t7, 1             -->  nop
802f3ca0: base=a1d800ad  abc=00000000   # sb $t8, 0xAD($t6)             -->  nop
```

- **Impact:** ABC Trials places **54 `bhv1Up` (`0x7fb430`) poison mushrooms** at major platform corners as anti-cheese insta-death guards — including **`slot=149` at `(1266.0, 6359.0, 6001.0)`** (`hitboxRadius = 30`, lethal touch radius `30 + 37 = 67u`) right on the Trial 18A landing corner, **`slot=147/148`** at `(-2334.0, 6588.0, 6001/7601)`, **`slot=145/146`** at `(-6344/-7944, 8612.0, 1301.0)`, and **`slot=143/144`** at `(-6344/-7944, 9087.0, -299.0)`.
- **Simulator Gap:** `venturi/tools/abc_trials_build.py` never patched `bhv_1up_interact()` in `src/game/obj_behaviors.c`. Thus `sm64_headless_abc_trials.wasm` silently awards `+1` life on contact while real `abc_trials.z64` sets `gMarioState->health = 0`.
- **Action Required for Next Rust/WASM Maintainer:** Patch `src/game/obj_behaviors.c` inside `abc_trials_build.py`:
  ```c
  // Replace gMarioState->numLives++ inside bhv_1up_interact() when gCurrLevelNum == LEVEL_BOB:
  if (gCurrLevelNum == LEVEL_BOB) {
      gMarioState->health = 0;
  } else {
      gMarioState->numLives++;
  }
  ```
- **Our Fix for `neon_continuous_t18_0xa.m64` & `t19`:** Pulled `+Z` earlier on cliff exit so Mario lands at `(1260.8, 6359.0, 6068.4)` — **`67.6u > 67.0u` clear** of `slot=149` (verified untouched in WASM AND `8,819/8,819` / `9,127/9,127` exact real-N64 parity!).

---

## 3. Empirical Feasible Entry Boxes (Backward Diagnostic Shooting)

All diagnostic RAM-poke perturbation sweeps were performed exclusively inside `abc_t18_backward_shoot.py` and `abc_t18_probe_boxes.py` (never exported). Forward continuous replays (`abc_t18_solve_forward.py`, `abc_t19_solve_forward.py`) use **100% real controller inputs, zero RAM edits, zero A-presses**.

### 3.1 Sub-Maneuver 18A — Hands-Free `1.8x` Exploding Bob-omb Push Across `1,278u` Gap (`X: 2544 -> 1266`)

**Exact C-Level Mechanics (`bobomb.inc.c` + `interaction.c`):**
1. Held Bob-omb (`slot=131`, `oBobombFuseTimer = +0xFC`, `hitboxRadius = +0x1F8`): at `fuse >= 151`, sets `INT_STATUS_MARIO_DROP_OBJECT` and `oAction = 3 (EXPLODE)`.
2. Drop (`s=0`) resets `oAction = 0`; on `s=1`, `generic_bobomb_free_loop` sees `fuse >= 151` -> re-enters `oAction = 3` and pushes Mario `(-45.4, -15.3)` away from dropped Bob-omb.
3. For `oTimer = 0..4` (`s=2..6`), `bobomb_act_explode` scales `1.0 -> 1.2 -> 1.4 -> 1.6 -> 1.8` (`hitboxRadius = 65 * 1.8 = 117.0` at `s=6`; explodes on `s=7` if not regrabbed).
4. Walking `+X` with minimal non-deadzone `-Z` offset (`sy = -8` at `cam_yaw=0` -> exact **`yaw = 16211`**; note SM64's `±7` N64 stick deadzone clamps `|sy| <= 7` to `yaw = 16384` which gives `0` Z-drift and fails!) lets the expanding bomb push Mario cleanly south off `Z = 6001` into `ACT_FREEFALL` without ledge-grabbing. Pressing `B` on `s=6` (`r = 117.0`) dive-regrabs `b131` on `s=7` into `ACT_DIVE_PICKING_UP (0x00000385)`.
5. Because `bobomb_held_loop` places `b131` `100u` ahead while `push_mario_out_of_object(m, o, -5.0f)` enforces `minDist = 117 + 37 - 5 = 149.0u`, Mario receives **`-49.0 u/f`** push opposite `faceAngle[1]` every frame (`-48.99 u/f` in `-X`, `-0.83 u/f` in `-Z` at `yaw = 16211`). That `-0.83 u/f` Z-drift slips Mario off `Z = 6001` out of `ACT_DIVE_PICKING_UP` into **Hands-Free** (`ACT_FREEFALL <-> ACT_FREEFALL_LAND`), accelerating `fv -> -16.0` (total **`-65.0 u/f`**).
6. Exiting `X = 2544` grounded (`vy = 0`, Neutral on final grounded frame `X <= 2620` to preserve `+Z` velocity): 8 frames freefall (`-520u`, `Y -> 6247`) + `Z` Ground Pound (`0x008008a9`, 15 startup frames: `+110u` Y to `6357` while `-49 * 15 = -735u` X -> total `~1,280..1,320u > 1,278u` gap!).
7. **Post-landing survival (`hp = 640`, explosion is fatal):** Land at `Z >= 6068` (clears poison `slot=149` at `(1266, 6359, 6001)` AND survives `-47u` drop-push staying `> 6001`), tap `+Z` on `ACT_BUTT_SLIDE_STOP` to drop `b131`, brake 2 frames to `ACT_IDLE` for instant yaw-snap west, sprint straight west `8+` frames past the 3-frame `bhvExplosion` hitbox (check `o["bhv"] == "0x7fa410"`, since coins/respawners reuse slot 131!).

**Empirical Feasible Entry Boxes (`B_18A`):**
- **`B_18A_cliff` (at `X = 2544` exit):**
  - `b131.scale`: **`1.8` strictly required** (`1.0..1.6` all fail)
  - `X_exit`: `[2319, 2579]` (grounded `Y = 6359, vy = 0`)
  - `fv_exit`: `[-16.0, -5.0]`
  - `yaw_exit`: `[16211, 19211]` (`16.5°` window; must be `!= 16384` to enter Hands-Free)
  - `Z_land` (with poison `slot=149` active): **`Z >= 6068.0`** (or `dist((X, Z), (1266, 6001)) >= 67.5u`)
  - `gp_delay`: `8` frames (`Y <= 6248`)
  - **GT invariance:** **`64 / 64`** (`100%`) | **RNG invariance:** **`32 / 32`** (`100%`)
- **`B_18A_post_regrab` (immediately after dive-regrab):**
  - `X_start`: `[3600, 5400]` (phase-matched to grounded exit at `X = 2544`; verified `9/9` real-walk drops across `[4000, 4350]`)
  - `Z_start`: `[6001.0, 6010.0]`
- **`B_18A_drop` (at `fuse = 151` auto-drop):**
  - `Z_drop`: **`[6016.0, 6017.5]`** (exact `-15.3u` drop-push places Mario at `Z ~ 6001.1`)
  - `yaw_drop`: **`[15000, 17500]`** (`25/26` pass)
  - `dive_step`: **`s = 6` strictly** (1-frame window matching `oTimer = 5, r = 117.0`)
  - **GT invariance:** **`64 / 64`** | **RNG invariance:** **`32 / 32`**

### 3.2 Sub-Maneuver 18B — Goomba 120 + Bob-omb 119 Bulldoze, `1.8x` Boost & Bounce (`Y: 6359 -> 6588`)

**Empirical Feasible Entry Box (`B_18B`):**
- **Goomba 120 (`slot=120`, home `(666, 6359, 6801)`, `1000u` leash -> stops chasing around `X = -460`):**
  - Feasible bounce window `B_18B_bounce`: **`g120.x in [-2040, -1840]`** (`294..494u` east of `X = -2334` wall), with Mario aligned in Z and diving from **`dive_dist in [1075, 1250]`** east of `g120` at **`fv >= 29.1`** (SM64 requires `forwardVel >= 29.0` for `ACT_DIVE`; `28.8` punches instead!).
  - Rollout clears the `X = -2334` wall (`Y = [6488, 6588]`) cleanly when bounce peak hits `Y >= 6558.1`.
- **Bob-omb 119 (`slot=119`, home `(-834, 6359, 6801)`, figure-8 patrol `X in [-960, -699]`, period `~200f`):**
  - Mario's `ACT_HOLD_WALKING` speed is `~12.6 u/f` (`151f` fuse = `~1,900u` max total carry). Therefore `b119` MUST be grabbed while patrolling on its eastern half (`bx >= -740`) right as `g120` reaches `X <= -455`, and Mario must align behind `g120` (`yaw = 49152`, `|z - gz| <= 24`) by **`fuse <= 52`** -> `100f` pure `-X` bulldoze (`~1,280u`) pushes `g120` to **`X = -1,934..-1,955`**.
  - **Zero-Damage `1.8x` East Boost (`f8706..f8727`):** At `fuse = 151`, pressing `B` + `-X` on `b119.act == 3 && b119.timer == 0` performs an `ACT_MOVE_PUNCHING` regrab of the `1.8x` exploding `b119` while facing `-X`, riding **`+49.0 u/f` EAST** during `ACT_PICKING_UP` (`+627u` in `21` frames, **0 damage**, `g120` only walks back east `+20u` at `1.4 u/f`!).
  - Follow with a **smooth no-brake U-turn** (`+10,000` u16 yaw lead per frame -> never triggers `ACT_TURNING_AROUND` skid!) so Mario hits `fv >= 29.1` while `g120` is still at `X = -1,876`, dives at `dx = 1,077u`, rollouts off `g120`, and lands grounded on **`Ascent18 (Y = 6588.0, X = -2344.6)`**.

### 3.3 Trial 19 — Chuckya 130 Void-Dip Wake-Up & Lip Air-Dive Rollout Grab (`Y: 6588 -> 6876`)

**Exact C-Level Mechanics (`chuckya.inc.c`):**
- Chuckya 130 (`slot=130`) spawns at `(-5898.0, 6876.0, 6801.0)` in `sub = 3` (idle/returning home) until **`cur_obj_lateral_dist_from_mario_to_home() < 1900.0f`** (`X < -3998.0` at `Z = 6801`). Once awake (`sub = 0 -> 1`), it stays awake as long as `lateral_dist < 2000.0f`.
- Because `Ascent18` ends at `X = -3934` (`1,964u` from Chuckya home), Mario MUST slip off `X = -3934` into the void underneath (`X < -3998` -> wakes `c130`), immediately pull `+X` to grab the `X = -3934` ledge (`ACT_LEDGE_GRAB`), and hold **Neutral** during `ACT_LEDGE_CLIMB_SLOW_2 (0x0000054d)` so Mario stands up at **`X = -3910.0`** (`lateral_dist = 1,988 < 2,000`!). Holding `+X` through `SLOW_2` pushes Mario to `X = -3865.8` (`2,032 > 2,000`), putting Chuckya right back to sleep!
- **Critical Quantized Yaw Threshold (`Z_ledge <= 6785`):** In `sub = 0`, Chuckya rotates `+0x400` (`1024`) per frame from `53248` and enters `sub = 1` as soon as `|yaw - oAngleToMario| < 0x1000 (4096)`:
  - **`Z_ledge >= 6795`:** Chuckya locks at **`yaw = 12288 (0x3000)`** (slope `+0.414`) -> hits the north edge `Z = 7601` at `X = -4130` (`196u` west of the lip — **unreachable!**).
  - **`Z_ledge <= 6785`:** Chuckya takes one extra tick to **`yaw = 13312 (0x3400)`** (slope `+0.309`) -> charges straight to the east lip **`(-3936.4, 6876.0, 7408.0)`**!
- **1-Frame Lip Air-Dive -> East-Face Rollout:** Hugging `X = -3934` north, stepping `1u` off `X = -3934` at `cz - z <= 480` (`ACT_FREEFALL`), pressing `B` (`ACT_DIVE` with `vy = -4`, NOT `+16`!) and pulling `+X` lands in `1` frame (`ACT_DIVE_SLIDE`), then `B` with mild `+X` launches `ACT_FORWARD_ROLLOUT` up the east face (`X = -3884`, peak `Y = 6716`) directly into Chuckya's grab cylinder (`ACT_GRABBED = 0x00020370`).
- **Auto-Floor-Seeking Throw (`B_19` Invariance):** Holding Neutral in `ACT_GRABBED` lets `chuckya_act_1` spin `oMoveAngleYaw += 0x800` until `check_if_moving_over_floor(50.0, 150.0)` returns true (pointing onto `Ascent19`!).
  - **Empirical RNG invariance:** **`47 / 64` (`73.4%`)** pass across uniformly sampled seeds (landing via 5 throw yaws `[33792, 37888, 39936, 41984, 44032]`).
  - **Empirical GT invariance:** **`64 / 64` (`100%`)**.

---

## 4. Trials 18–22 Geometry, Objects & Mechanics Catalog (`Y = 6359..9577`)

| Deck / Milestone | Floor `Y` | `X` Bounds | `Z` Bounds | Key Objects (`slot`, `bhv`, home) | Corner Poison `bhv1Up` (`0x7fb430`) | Exact 0xA Clearing Mechanism |
|---|---:|---|---|---|---|---|
| **Ascent17** | `6359` | `[2544, 5744]` | `[6001, 7601]` | Bob-omb `131` (`0x7fa410`, `(3544, 6359, 6801)`) | `151, 152` (`X=5744`) | Lure `b131` south -> `fuse=151` drop at `Z=6016.5` -> `s=6` dive-regrab `1.8x` -> Hands-Free edge skim (`-65 u/f`) -> `8f` freefall + `Z` GP across `1,278u` gap (**SOLVED & N64-VERIFIED**) |
| **Deck 17B** | `6359` | `[-2334, 1266]` | `[6001, 7601]` | Goomba `120` (`0x7fbba0`, `(666, 6359, 6801)`); Bob-omb `119` (`0x7fa410`, `(-834, 6359, 6801)`) | `149, 150` (`X=1266`) | Lure `g120` to `X=-455` timed with `b119` east (`bx>=-740`) -> bulldoze `g120` to `X=-1934` -> `1.8x` punch-regrab boost east -> smooth U-turn -> dive+rollout bounce -> `Y=6588` (**SOLVED & N64-VERIFIED**) |
| **Ascent18** | `6588` | `[-3934, -2334]` | `[6001, 7601]` | Wall `X=-3934, Y=[6588, 6876]` (void underneath!) | `147, 148` (`X=-2334`) | Slip off `X=-3934` -> dip `< 1900u` from `c130` -> ledge-grab at `Z<=6785` (`c130.yaw=0x3400`) -> Neutral `SLOW_2` (`X=-3910`) -> 1f lip air-dive + rollout into `c130` grab -> Neutral throw -> `Y=6876` (**SOLVED & N64-VERIFIED**) |
| **Ascent19 (East & West)** | `6876` | East `[-5934, -3934]`; `424u` gap; West `[-7930, -6358]` | `[6001, 7601]` | Chuckya `130` (`0x7f7640`, `(-5898, 6876, 6801)`) | None on `Y=6876` | **Trial 20A (424u gap):** Pick up `c130` (`ACT_HOLD_HEAVY_WALKING`) -> heavy-throw (`0x80000589`) from `X=-5934.6` across gap onto `(-6358, 6876, 7558)` -> dive/fall to get grabbed across gap & thrown onto West deck. **Trial 20B (`+446u` up-clip):** Dive-pickup `c130` (light-hold `0x00000442`) -> walk off `Z=6001` south lip (`ACT_HOLD_FREEFALL 0x010008a1`) -> `B` (`ACT_AIR_THROW 0x830008ab`) at `Z=5985..5938` -> `c130` clips UP onto `Y=7322` while grabbing Mario (`0x00020370`) -> throws Mario onto `Ascent20 (Y=7322)`! |
| **Ascent20** | `7322` | Bridge `[-7544, -6744], Z=[4691, 6001]`; Wall `Y=8022, Z=[4501, 4691]`; Arena `[-7944, -6344], Z=[1301, 4501]` | `[1301, 6001]` | Chuckya `130` (carried up); Heave-Ho `129` (`(-7641, 7322, 3696)`) | None on `Y=7322` | **Trial 20C (Wall bypass):** Carry `c130` to `(-6738.6, 7318, 4741)` -> `ACT_AIR_THROW` around `Y=8022` wall into Arena. **Trial 21 (`+1,290u` fling):** Lure Heave-Ho `129` south to `(-7250, 7322, 2004)` -> sprint south from `Z=3485` -> dive+rollout into `hh129` -> `ACT_THROWN_BACKWARD (0x010208be)` (`fv=-44.1`) flings Mario directly onto `Ascent21 (Y=8612, Z<=1301)`! |
| **Ascent21** | `8612` | `[-7944, -6344]` | `[-299, 1301]` | Bookends `118, 128` at `(-7844, 8962, -99)` and `(-7844, 8962, 301)` | `145, 146` (`Z=1301`) | **Trial 22 (`+475u` + `+490u`):** Trigger `bhvFlyingBookend` projectiles -> chain `ACT_FORWARD_ROLLOUT (0x010008a6)` bounces off flying books onto `Ascent22 (Y=9087, Z<=-299)`, then repeat multi-book rollout bounce chain onto `Ascent23 (Y=9577, Z<=-1899)`. |
| **Ascent22** | `9087` | `[-7944, -6344]` | `[-1899, -299]` | Bookends `118, 128` (continuous spawns) | `143, 144` (`Z=-299`) | Continues into `Ascent23 (Y=9577)` -> `Ascent24 (Y=10177)`. |

---

## 5. Reusable Rust Inverse / Lens / Pause Directive Blueprint (for `obrrt-objectives` + `abc_trials_0xa.json`)

To make Trials 18–21 autonomously discoverable by `atlas_search` without hardcoding frame counts, object slot numbers, or verbatim reference seeds (and obeying `AGENTS.md` zero-bloat lens rules: **`<= 16v` per non-Stage lens, zero spatial grids outside `Stage`, 100% silent outside target state**):

### 5.1 Four Reusable Behavior-Keyed Directives (`obrrt-objectives`)

1. **`BombExplodePushCross` (Generalizes Trial 18A & any Bob-omb gap/clip):**
   - **Inputs (geometry + behavior only):** `edge_axis` (`-Z`), `edge_coord` (`6001.0`), `cross_axis` (`-X`), `cliff_x` (`2544.0`), `target_x` (`1266.0`), `safe_z_min` (`6068.0`). Queries nearest active `bhvBobomb` dynamically (no hardcoded slot!).
   - **State Machine:**
     - `LURE_GRAB`: step into Bob-omb's forward cone (`oMoveAngleYaw`) -> grab via `B` when `dist < 130 && fv < 22`.
     - `STAGE_DROP`: cardinal-walk to `Z = edge_coord + 15.5`, `X = cliff_x + 1450`, `yaw` opposite `cross_axis` (`16384`), wait for `oAction == 3 (fuse == 151)`.
     - `REGRAB_18X`: `s=0..1` neutral; `s=2..4` walk opposite `cross_axis` with minimal non-deadzone offset (`±8` stick -> `yaw = 16211`); `s=5` steer into edge; `s=6` (`hitboxRadius >= 116.0`) press `B` (`ACT_DIVE`).
     - `SKIM_AND_GP`: hold Hands-Free along `edge_coord` (`ACT_FREEFALL <-> ACT_FREEFALL_LAND`), neutral on final grounded frame before `cliff_x`, pull `+Z` past `safe_z_min`, press `Z` (`ACT_GROUND_POUND`) at `Y <= floor_y - 111`.
     - `DROP_ESCAPE`: tap `+Z` on `ACT_BUTT_SLIDE_STOP`, 2f neutral -> instant snap away from bomb until `bhvExplosion` clears.

2. **`ObjectBulldozeBounce` (Generalizes Trial 18B & any enemy-reposition + rollout bounce):**
   - **Inputs:** `pusher_bhv` (`bhvBobomb`), `target_bhv` (`bhvGoomba`), `target_x_goal` (`-1950.0`), `wall_x` (`-2334.0`), `push_dir` (`-X`).
   - **State Machine:**
     - `SYNC_LURE`: lure `target` to leash edge while waiting for `pusher` to patrol to the near half of its home circle.
     - `GRAB_AND_ALIGN`: grab `pusher`, one-way `SWING_BEHIND` -> `ALIGN_AXIS` (strictly hysteresis-free: face `push_dir` and `|z - gz| <= 24` BEFORE contact).
     - `BULLDOZE`: pure `push_dir` with gentle `z_err = gz - mario.z` feedback (NOT `gz - obj.z`, avoiding yaw-whip oscillation!).
     - `BOOST_OR_CLEAR`: if `pusher` hits `oAction == 3` (`fuse = 151`), execute `timer == 0` `B` punch-regrab boost opposite `push_dir` (`+49 u/f` for `11f`, 0 damage); else throw away.
     - `SMOOTH_UTURN_BOUNCE`: offset Z by `+160u`, smooth no-brake U-turn (`+10,000` u16 yaw lead/frame), press `B` at `fv >= 29.1` and `dx in [1050, 1200]`, press `B` on `ACT_DIVE_SLIDE` -> `ACT_FORWARD_ROLLOUT` bounce over `wall_x`.

3. **`ChuckyaWallLureGrab` (Generalizes Trial 19 & any Chuckya cliff-throw ascent):**
   - **Inputs:** `lip_x` (`-3934.0`), `chuckya_home` (read dynamically from nearest `bhvChuckya`'s `oHomeX/Z`), `target_y` (`6876.0`), `grab_z_range`.
   - **State Machine:**
     - `VOID_DIP_WAKE`: slip off `lip_x` at `fv ~ 20` (so `Z_ledge <= home_z - 15` -> Chuckya locks `0x3400` instead of `0x3000`!), dip until `lateral_dist(M, home) < 1900.0`, pull back to `ACT_LEDGE_GRAB`, hold **Neutral** through `ACT_LEDGE_CLIMB_SLOW_2`.
     - `LIP_AIRDIVE_ROLLOUT`: wait neutral (`lateral_dist < 2000`) until Chuckya nears `lip_x`, hug `lip_x` running toward Chuckya, step `1u` off lip (`ACT_FREEFALL`), press `B` (`ACT_DIVE`, `vy = -4`) + pull inward (`1f` land `ACT_DIVE_SLIDE`), press `B` with inward bias -> `ACT_FORWARD_ROLLOUT` up east face into `ACT_GRABBED`.
     - `NEUTRAL_THROW`: hold Neutral (`0, 0, 0`) in `ACT_GRABBED` (`73.4%` RNG pass rate automatically via `check_if_moving_over_floor`).

4. **`ChuckyaCarryGapAndUpClip` (For Trial 20A/20B/20C):**
   - **Sub-mode A (Gap throw):** `ACT_HOLD_HEAVY_WALKING` to cliff -> `ACT_HEAVY_THROW` across gap -> immediately cross/dive into far-side `ACT_GRABBED`.
   - **Sub-mode B (Light-hold up-clip):** `ACT_DIVE` pickup on `bhvChuckya` (`ACT_HOLD_WALKING 0x00000442`) -> walk off wall lip (`ACT_HOLD_FREEFALL`) -> press `B` (`ACT_AIR_THROW 0x830008ab`) adjacent to upper-deck wall so Chuckya snaps onto `target_y` and grabs Mario -> Neutral throw!

### 5.2 Anti-Bloat Atlas Lens Blueprint (`abc_trials_0xa.json`, all `<= 12v`)

Every lens below is **100% silent** outside its exact `Y` band / object state and has **zero spatial grids**:

| Lens Name | Active Gate (Silent Otherwise) | Discrete Bucket Key (`<= 12v` total) | Purpose |
|---|---|---|---|
| `BombPush18A` | `Y in [6200, 6450] && X in [1200, 5744]` AND `bhvBobomb` held OR `act == 3` | `(held_bomb_scale_tier: 0..2, hands_free_flag: 0..1, gp_active: 0..1)` (`<= 8v`) | Preserves `1.8x` regrab, Hands-Free skim, and mid-gap GP without grid bloat |
| `GoombaBulldoze18B` | `Y in [6300, 6600] && X in [-2400, 1266]` AND `bhvGoomba` active & `gX < -400` | `(gX_tier: [-400..-900, -900..-1400, -1400..-1850, <=-1850], holding_bobomb: 0..1)` (`<= 8v`) | Monotonically rewards pushing Goomba 120 into `B_18B_bounce` (`X <= -1840`) |
| `ChuckyaLure19` | `Y in [6450, 7250] && X in [-4200, -3700]` AND `bhvChuckya` `sub != 3 || act != 0` | `(c130_x_tier: 0..3, mario_grabbed_or_thrown: 0..2)` (`<= 12v`) | Bridges void-dip wake-up -> lip arrival -> `ACT_GRABBED` -> `ACT_THROWN_FORWARD` |
| `ChuckyaClip20` | `Y in [6800, 7600] && X in [-7950, -5800]` AND (`holding_chuckya` OR `c130.y > 7000` OR `mario_grabbed`) | `(deck_side: E/W/Upper, hold_mode: none/heavy/light, grabbed_or_thrown: 0..1)` (`<= 12v`) | Bridges 424u gap heavy-throw + light-hold `ACT_AIR_THROW` up-clip onto `Y=7322` |

---

## 6. Scripts & Reproducibility

All Python analysis, backward-shooting, and zero-reference forward-solve scripts are committed on `neon/abc-trials-t18-bobomb-backward-shoot`:

- `venturi/tools/abc_t18_inspect.py` — Full geometry, object-slot, and reference-mechanic inspector (`Y = 6000..9600`).
- `venturi/tools/abc_t18_backward_shoot.py` — Backward Diagnostic Shooting harness + `B_18A_cliff` & `B_18B_bounce` perturbation sweeps (diagnostic RAM pokes only, never exported).
- `venturi/tools/abc_t18_probe_boxes.py` — Empirical `B_18A_post_regrab` & `B_18A_drop` feasible entry box + `GT`/`RNG` invariance sweeps.
- `venturi/tools/abc_t18_solve_forward.py` — Zero-reference, zero-RAM-edit, 0-A-press forward solver for Trial 18 (`18A + 18B`) -> exports & dual-verifies `neon_continuous_t18_0xa.m64` (`8,819 / 8,819` exact N64 parity).
- `venturi/tools/abc_t19_solve_forward.py` — Zero-reference, zero-RAM-edit, 0-A-press forward solver for Trial 19 (`Chuckya 130` -> `Ascent19 Y = 6876`) -> exports & dual-verifies `neon_continuous_t19_0xa.m64` (`9,127 / 9,127` exact N64 parity).

Reproduce both verified Frame-0 movies from scratch:
```bash
P=/workspaces/sm64-combined/sm64-binds/python/.venv/bin/python
"$P" venturi/tools/abc_t18_solve_forward.py
"$P" venturi/tools/abc_t19_solve_forward.py
```
