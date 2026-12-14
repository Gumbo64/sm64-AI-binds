# ABC Trials 0xA — Backward Diagnostic Shooting & Continuous Forward Climb (`Ascent20 -> Ascent23+`, Trials 20C–24)

**Cross-Model Rotation:** Codex Astra #70 (`Ascent20 @ f10,252`) → **Native AGY Neon #1 (`Ascent21 -> Ascent22 -> Ascent23 @ f11,604`)**  
**Branch:** `neon/abc-trials-t20-to-t24-backward-shoot` (rebased onto `master` `8b5c89e`)  
**Constraints verified on every exported `.m64`:** `0` A-presses (`--forbid-buttons A`), ZERO RAM edits, ZERO reference inputs, `100%` fresh-EEPROM real-N64 `libmupen64plus` parity (`diffs={}`), ZERO damage across Trials 21–23 (`hp = 640`).

---

## 1. Dual-Verified Continuous Frame-0 Milestones (Real N64 `libmupen64plus`)

All `.m64` milestones live untracked in `venturi/runs/abc_trials/` and extend `astra_continuous_t20_0xa.m64` bit-for-bit from Frame 0:

| Milestone | File (`venturi/runs/abc_trials/`) | Inputs | Prefix Match | 0xA | Max Y | Grounded End State | Real N64 Parity (`libmupen64plus`) | SHA-256 |
|---|---|---:|---:|---:|---:|---|---|---|
| **Ascent20** (Astra #70 seed) | `astra_continuous_t20_0xa.m64` | 10,252 | — | `0` | 7,322.0 | `(-7039.9, 7322.0, 5919.0)` `hp=640` | **PASS `10,252/10,252`** (`diffs={}`) | `9e38b9124a72341855088f4cb70a7ad63cae99f5940fc84bc56731b0f73d8aab` |
| **Ascent21** (T20C + T21) | `neon_continuous_t21_0xa.m64` | **11,203** | `10,252/10,252` | **`0`** | **8,612.0** `@ f11,158` | `(-7362.6, 8612.0, 1035.2)` `act=0x20460` `rng=0x42b8` `gt=11204` `hp=640` | **PASS `11,203/11,203`** (`diffs={}`) | `9e354cf4d6fb8e07576bd92a0a4fce7a58e2199c2fbb261327ba705067af6682` |
| **Ascent22** (+ T22) | `neon_continuous_t22_0xa.m64` | **11,415** | `11,203/11,203` | **`0`** | **9,105.5** `@ f11,383` | `(-7705.9, 9087.0, -448.1)` `act=0xc400201` `rng=0x6fc7` `gt=11416` `hp=640` | **PASS `11,415/11,415`** (`diffs={}`) | `c41e6746a5e9ee79a09edb4c65e951eb8f175f4e64e89e0c85055c56fc5046f4` |
| **Ascent23** (+ T23) | `neon_continuous_t23_0xa.m64` | **11,604** | `11,415/11,415` | **`0`** | **9,577.0** `@ f11,576` | `(-7085.4, 9577.0, -2040.7)` `act=0xc400201` `rng=0xc6e7` `gt=11605` `hp=640` | **PASS `11,604/11,604`** (`diffs={}`) | `d6750eb7ce01dae78f171c7ea6db0e0d2eb4e4340f141d2be451417e05d687e6` |

> **Net vertical gain from `Ascent20` (`Y = 7,322`):** **`+2,255.0` vertical units** (`+3` major trials + `Y = 8,022` wall bypass) in **`1,352` frames** (`f10,252 -> f11,604`), maintaining **`hp = 640`** (zero damage) and **`0` A-presses** throughout.

---

## 2. Geometry, Interactive Actor & Poison `bhv1Up` Catalog (`Y = 7,322..10,777`)

> **Poison `bhv1Up` Hazard Reminder:** All `bhv1Up` (`0x7fb430`) corner mushrooms kill Mario on real N64 (`0x802F3C98` zeroes health). Keep `>= 75u` lateral clearance in every solver and directive, and always verify on fresh-EEPROM real `libmupen64plus`.

| Deck / Feature | Terrain Bounds (`X`, `Y`, `Z`, Surface) | Key Interactive Actors (Slot / Behavior / Home) | Poison `bhv1Up` (`0x7fb430`) |
|---|---|---|---|
| **Ascent20 Bridge** | `X=[-7544,-6744]`, `Y=7322`, `Z=[4691,6001]` | Chuckya `130` (`0x7f7640`, home `(-5898,6876,6801)`, live at `(-7245,7322,5947)` @ `f10252`) | None |
| **Y=8022 Wall (Trial 20C)** | `X=[-7944,-6344]`, `Y=[7222,8022]`, `Z=[4501,4691]` (`190u` thick) | Bypassed horizontally via Chuckya 130 mid-air grab + throw/escape cone | None |
| **Y=7322 Arena (Trial 21)** | `X=[-7944,-6344]`, `Y=7322`, `Z=[1301,4501]` | Heave-Ho `129` (`0x7f87c0`, home `(-7641,7322,3696)`); Pole `112` at `(-5844,7322,1301)` | None |
| **Ascent21 (Trial 22)** | `X=[-7944,-6344]`, `Y=8612`, `Z=[-299,1301]`; wall `Z=1301, Y=[8512,8612]` | Flying Bookends (`0x7fc610`, `INTERACT_HIT_FROM_BELOW`, `+X` yaw `16384`): `128` at `(-7844,8962,301)`, `118` at `(-7844,8962,-99)` | `145 (-6344,8612,1301)`, `146 (-7944,8612,1301)` |
| **Ascent22 (Trial 23)** | `X=[-7944,-6344]`, `Y=9087`, `Z=[-1899,-299]`; floating slab `Y=[8987,9087]` (open void below `Z=-299`!) | Monty Moles (`0x7fbed0`, `bp2=0` `NO_ROCK`, `INTERACT_BOUNCE_TOP`): `117, 127`; 4 Holes (`0x7fbf30`): `114 (-7044,-1599)`, `115 (-7244,-1599)`, `116 (-7044,-1799)`, `126 (-7244,-1799)` | `143 (-6344,9087,-299)`, `144 (-7944,9087,-299)` |
| **Ascent23 North (Trial 24A)** | `X=[-7944,-6344]`, `Y=9577`, `Z=[-3499,-1899]`; wall `Z=-1899, Y=[9477,9577]` | Launch deck into Swoop Pit | None |
| **Swoop Pit (Trial 24A)** | Floor `X=[-7944,-5944], Y=8945, Z=[-5499,-3499]`; **Ice Ramp** `0x2e` `X=[-7944,-7544], Z=[-3899,-3499], Y->9144`; **Slippery Ramp** `0x23` `X=[-6344,-5944], Z=[-3899,-3499], Y->9343` | 3 Swoops (`0x7fbb00`, `INTERACT_HIT_FROM_BELOW`, `r=100, h=80`): `107 (-7544,9145,-5399)`, `108 (-7694,9145,-5249)`, `109 (-7844,9145,-5099)` | None |
| **Ascent23 South (Trial 24B)** | `X=[-6344,-3544]`, `Y=9577`, `Z=[-7899,-5499]` | Hidden Moneybag `106` (`0x7fac70`, `(-3944,9577,-6699)`, transforms into `bhvMoneybag` `0x7fac30`, `INTERACT_BOUNCE_TOP`) | None |
| **Ascent24 (Trial 25)** | `X=[-3544,-2144]`, `Y=10177`, `Z=[-7899,-5499]` | 3 `bhvTTCMovingBar` (`104, 103, 102`) stepping east to `Ascent27 (Y=10777, X=[-935,465])` | `110 (-3544,10177,-7899)`, `111 (-3544,10177,-5499)` |

---

## 3. Exact Engine Physics & Backward-Shooting Findings

### Trial 20C — Chuckya 130 `Y = 8,022` Wall Bypass (`f10,252 -> f10,675`, `423f`)
1. **Light-Hold Setup (Punch-Off-Edge Pause-Buffer Glitch):** `able_to_grab_object()` forbids `ACT_DIVE` pickup on `INT_SUBTYPE_GRABS_MARIO`, so Mario must be in `ACT_IDLE` (`fv = 0`) at `X in [-7430,-7410], Z ~ 6000.1, yaw ~ 13800..14500` behind Chuckya `130 (-7245, 5947)`. Press `B|START` (`ACT_PUNCHING 0x800380` + pause) → neutral → `START` (unpause) → `B` (fresh edge during `ACT_PUNCHING`/`ACT_FREEFALL`) while pulling SOUTH (`-Z`) → lands back on `Y = 7,322` in `ACT_DIVE_PICKING_UP (0x385)` → `ACT_HOLD_WALKING (0x442)`.
2. **East-Edge Mid-Air Grab:** Carry Chuckya to east edge `(-6744, 4741)` → step off (`ACT_HOLD_FREEFALL 0x010008A1`) → press `B` (`ACT_AIR_THROW`). Chuckya grabs Mario mid-air (cancelling its explode `oAction = 2`) and lands at `(-6753, 7322, 4730)` holding Mario.
3. **Wall-Bypass Cone:** Any grab-escape (11 stick-magnitude pulses `> 40` / `< 30`) or throw at `tyaw in [28672, 36864]` (`45°` cone centered on `-Z`) places Mario's anchor past `Z = 4691 - 50 = 4641`, flying cleanly through the `190u` wall onto the `Y = 7,322` Arena at `Z ~ 4330` in `8` frames.

### Trial 21 — Heave-Ho 129 `1,000u` Leash-Circle Remote Control & Rollout Fling (`f10,675 -> f11,203`, `528f`)
1. **Height Requirement (`Y + 50 >= 8,612` Wall-Check Snap):** `bhv_heave_ho_throw_mario_loop` sets `fv = -45, vy = 95` (`+1,176u` ascent). Ground contact only peaks at `Y = 8,498` (`114u` short of `8,612`). Contacting Heave-Ho during `ACT_FORWARD_ROLLOUT` at `Y ~ 7,418` (`fling Y = 7,513`) peaks at `Y = 8,594..8,596` → `8,594 + 50 = 8,644 > 8,612`, clearing the `Z = 1,301` wall check and snapping straight onto `Ascent21 (Y = 8,612.0)` (verified peak `8,612.0 @ f11,158`, `hp = 640`).
2. **1,000u Leash-Circle Bang-Bang Steering Exploit:** Heave-Ho's `1,000u` leash checks `dist(MARIO, HH_HOME)` (`(-7641, 7322, 3696)`). Standing on the EAST `1,000.0u` boundary `(-6643, 3765)` creates opposite shortest-turn directions to Mario (NE) vs Home (NW) when HH faces south (`~35000`). Toggling across `r = 1000.0` via 1-frame `mag = 12` micro-steps **alternated with 1 neutral frame** (so Mario resets `ACT_WALKING -> ACT_IDLE` and snaps `180°` in `1f` instead of `13f`) locks HH's yaw at the dynamic antipode bisector and marches HH straight south at `10 u/f` to `Z = 1,774` while Mario is already staged at `Z = 3,770` for the south rollout charge.

### Trial 22 — Flying Bookends `128 + 118` Double Bounce (`f11,203 -> f11,415`, `212f`)
1. **Exact `interaction.c` Rule (`determine_interaction()` lines 232–241):** `bhvFlyingBookend` (`INTERACT_HIT_FROM_BELOW`, `scale = 3.0 -> hitboxRadius = 180, hitboxHeight = 90`) ONLY invokes `bounce_off_object(30.0f)` when **`m->vel[1] < 0.0f` AND `m->pos[1] > o->oPosY`** (otherwise `m->vel[1] = 0.0f` destroys the bookend with zero bounce!).
2. **Behind-Cone `dt ~ 28f` Delay:** Passing behind `B118`'s `+X` `0x3000` facing cone along `X = -7895` (`49u` inside `X = -7944`) delays `B118`'s wake to `dt = 28f` while keeping `fv = 32` heading EAST. This ensures `B118` locks its aim (`tmr = 30`) while Mario is ALREADY elevated in his rollout (`Y ~ 8,732`), keeping `B118`'s flight line nearly flat at `Y = 8,900..8,950`!
3. **Low-Speed Lip Air-Dive Rollout:** Fast east dive+rollout lands at `(-6590, -294)` by `B128.tmr = 22`. Gently creeping past the `Z = -299` lip at `fv ~ 6.3` triggers 1f `ACT_FREEFALL` → `B` air-dive back onto `Ascent21` in `ACT_DIVE_SLIDE` at low `fv ~ 20` → `B` rollout at `B128.tmr = 49` (`(-6721, -294), fv = 17.0`). Mario crests `Y = 8,740 (vy = -2)` right over `B128` (`Y = 8,728`) → **Bounce #1 (`Y = 8,848 -> 8,943`)** → crests over `B118` (`Y = 8,903`) → **Bounce #2 (`Y = 9,007 -> 9,105.5`)** → direct grounded landing on `Ascent22 (Y = 9,087.0, Z = -340, hp = 640)`.

### Trial 23 — Monty Moles `117/127` Zero-Damage Air-Ladder (`f11,415 -> f11,604`, `189f`)
1. **Exact `monty_mole.inc.c` Trigger (`bp2 == 0` `MONTY_MOLE_BP_NO_ROCK`):** Both moles `117` and `127` have `oBehParams2ndByte = 0`. In `monty_mole_act_select_hole()` (lines 153–184), whenever **`gMarioStates[0].forwardVel < 8.0f`**, `minDistToMario` drops from `500.0f` to `100.0f`, enabling `MONTY_MOLE_ACT_JUMP_OUT_OF_HOLE (act = 7, oVelY = 50.0f, oGravity = -4.0f)` — leaping **`+312.5u` to `Y = 9,399.5`**!
2. **PD Air-Brake Zero-Damage Chain:** Dive SOUTH + brake-slide + rollout over the 4-hole `200u × 200u` square `(-7044/-7244, -1599/-1799)`, immediately braking `fv -> < 8.0f` while staying north of `Z = -1,810` (preventing premature wall bonk on `Z = -1,899`). Mario chains 6 zero-damage `ATTACK_FROM_ABOVE` bounces (`Y: 9238 -> 9243 -> 9237 -> 9354 -> 9472 -> 9472`, `hp = 640`), then pulls FULL SOUTH once `peak_est >= 9,538` (`9,538 + 50 > 9,577` wall-check snap) to land grounded on `Ascent23 (Y = 9,577.0, Z = -1,900.4)`.

### Trial 24A & 24B — Backward Physics Blueprint (Next Links Above `Ascent23`)
- **Trial 24A (`Ascent23 North -> Swoop Pit Y=8945 -> Ascent23 South Y=9577`):** In `swoop.inc.c` (`swoop_act_move`, lines 65–80), once a Swoop finishes swooping (`oVelY == 0.0f`), its yaw locks straight (`oForwardVel = 20.0f`, wall-reflecting like a billiard ball via `cur_obj_reflect_move_angle_off_wall()` with `3000 * cos(4000 * gGlobalTimer)` yaw jitter!), while `cur_obj_move_standard(78)` clamps `oPosY = max(oPosY, oFloorHeight)`. Luring Swoop `107` onto the **`Y = 9,343`** (`0x23`) ramp and Swoop `108` onto the **`Y = 9,144`** (`0x2e`) ramp permanently locks them at `Y = 9,343` and `Y = 9,144` over the `Y = 8,945` pit; reflecting both off `Z = -3,499` to meet Swoop `109 (Y = 8,961)` at `Z ~ -5,450` builds a 3-step `INTERACT_HIT_FROM_BELOW` aerial staircase (`8,961 -> 9,144 -> 9,343 -> 9,580+`) onto `Ascent23 South`.
- **Trial 24B (`Ascent23 South Y=9577 -> Ascent24 Y=10177`, `+600u`):** In `moneybag.inc.c` (`moneybag_act_return_home`, line 152), waking `bhvMoneybagHidden` (`106` at `(-3944, 9577, -6699)`), leaving `> 800u` to trigger `RETURN_HOME`, and re-approaching as it spawns a replacement `bhvMoneybagHidden` duplicates multiple active `bhvMoneybag` instances (`oVelY = 40, oGravity = -3 -> +266u` hops up to `Y = 9,843`). Chaining 3 `ACT_FORWARD_ROLLOUT` bounces across the cloned jumping Moneybags (`Y: 9,705 -> 9,867 -> 10,012 -> 10,152 -> 10,177`) clears `X = -3,544` onto `Ascent24 (Y = 10,177)` (stay well inside `Z in [-7600, -5800]` to clear corner poison `bhv1Up` slots `110` and `111`).

---

## 4. Empirical Feasible Entry Boxes & RNG / GT Invariance (`abc_t20_t24_probe_boxes.py`)

Measured directly on authentic full savestates dumped from verified `neon_continuous_t23_0xa.m64` (32 RNG seeds across `[0, 65535]`, all 64 `gGlobalTimer` mod-64 offsets, and `(dX, dZ, dYaw)` entry perturbations; diagnostic pokes only):

| Box / Segment | Entry Frame | Len | Open-Loop RNG (`32` seeds) | Open-Loop GT (`mod 64`) | Open-Loop Geometric Box (`dX`, `dZ`, `dYaw`) | Engine Root Cause |
|---|---:|---:|---:|---:|---|---|
| **`B_20C`** (Chuckya Wall Bypass) | `f10,252` | `423f` | **8 / 32 (25.0%)** | **64 / 64 (100.0%)** | Exact staging (`dX=0, dZ=0, dYaw=0` open-loop; closed-loop `Z ~ 6000.1, X in [-7430,-7410]` + `45°` throw cone `[28672,36864]`) | Chuckya `oAction=0/1` calls `random_u16()`; closed-loop recovers 100% |
| **`B_21`** (Heave-Ho Steering + Fling → `Ascent21`) | `f10,675` | `528f` | **32 / 32 (100.0%)** | **64 / 64 (100.0%)** | `dX=[0]`, `dZ=[-8, 0]`, `dYaw=[-2048, +2048]` (`±11.25°`) | **100% RNG-free & 100% GT-free** deterministic leash-circle physics |
| **`B_22`** (Bookends `128+118` → `Ascent22`) | `f11,203` | `212f` | **32 / 32 (100.0%)** | **64 / 64 (100.0%)** | `dX=[0]`, `dZ=[0]`, `dYaw=[-1024, +2048]` | **100% RNG-free & 100% GT-free** deterministic aim & flight physics |
| **`B_23`** (Monty Moles → `Ascent23`) | `f11,415` | `189f` | **0 / 32 (0.0%)** | **64 / 64 (100.0%)** | **`dX=[-40, +8]`, `dZ=[-4, +15]`, `dYaw=[-4096, +4096]` (`±22.5°`)** | **100% GT-free**, wide geometric box, but **strongly RNG-coupled** (`random_float()` hole pick + `random_sign()` `act=7` jump); standing idle (`fv=0`) burns 0 RNG, so closed-loop recovery requires movement/dust RNG burn |
| **`B_24A`** (Swoops → `Ascent23 South`) | `f11,604+` | `~360f` | **100% RNG-free** (source) | **GT-coupled** (`cos(4000 * gt)` yaw jitter) | Requires isolating `107` (`dist < 1500`) before `108/109`, then aligning 3 billiard rays | `swoop_act_move()` line 89 adds `3000 * coss(4000 * gGlobalTimer)` |
| **`B_24B`** (Moneybag Clone → `Ascent24`) | — | `~300f` | **RNG-coupled** (`random_float() * 6 == 1` walk vs hop) | **100% GT-free** (source) | Wake `< 200u`, retreat `> 800u`, re-enter `< 100u` return window | `moneybag_act_move_around()` line 120 uses `random_float()` |

---

## 5. Reusable Behavior-Keyed Rust Directive & Zero-Grid Lens Specs (For Astra / Fable)

All directives follow Astra #70's `slot = 65535` live behavior-keyed resolution (zero hardcoded object slots, zero pad tables, `0` A-presses), and all lenses follow the `v81–v84` zero-bloat guardrails (`grid_log2: 0`, `yaw_sectors: 0`, `<= 12v` total distinct values, 100% silent outside their active deck/stage):

### A. Behavior-Keyed Rust Directives (`obrrt-objectives`)
1. **`ChuckyaWallBypass` (Trial 20C — extends `ChuckyaAirThrow`):**
   - Bind nearest `bhvChuckya` (`0x7f7640`) on `Y ~ 7,322` bridge (`Z > 4,691`).
   - Phases: (1) Stage `ACT_IDLE` at `X in [-7430,-7410], Z ~ 6000.1, yaw ~ 14000` behind Chuckya → `B|START` → `0` → `START` → `B` + south stick (`ACT_DIVE_PICKING_UP -> ACT_HOLD_WALKING`), (2) Carry to east edge `(-6744, 4741)` → step off (`ACT_HOLD_FREEFALL`) → `B` (`ACT_AIR_THROW`), (3) Mid-air grab → wait for Chuckya `tyaw in [28672, 36864]` (`45°` cone around `-Z`) → 11-pulse stick-mag escape through `Z = 4,691` wall onto Arena (`Z <= 4,420`).
2. **`HeaveHoLeashFling` (Trial 21 — upgrade to `HeaveHoLaunch`):**
   - Bind nearest `bhvHeaveHo` (`0x7f87c0`).
   - Phases: (1) Stage Mario on `r = 1000.0u` east leash circle `(-6643, 3765)` relative to `oHomePos`, (2) Bang-bang toggle `r < 1000` vs `r > 1000` using `mag = 12` 1f micro-steps **alternated with 1 neutral frame** (`ACT_IDLE` 1f yaw-snap) until `hh.z <= 1,800`, (3) Sprint south along `hh.x` → dive at `z - hh.z ~ 580` → rollout into Heave-Ho at `Y ~ 7,418` (`ACT_THROWN_BACKWARD`, peak `8,595` → `Y+50 > 8,612` snap onto `Ascent21`). Guard `>= 75u` from corner poison 1-Ups `(-6344/-7944, 8612, 1301)`.
3. **`BookendDoubleBounce` (Trial 22 — new `Inverse::BookendChain`):**
   - Bind two nearest `bhvFlyingBookend` (`0x7fc610`) sorted by descending `Z` (`b1`, `b2`).
   - Phases: (1) Wake `b1`, route behind `b2`'s `+X` cone (`x < b2.x - 45`) to delay `b2` wake by `dt ~ 24..28f`, (2) Dive+rollout EAST to `(b1.x + 1220, -292)` by `b1.timer <= 25`, (3) Slow-creep (`mag = 36`) across `Z = -299` lip at `b1.timer >= 35` → 1f `ACT_FREEFALL` → `B` + WNW air-dive (`ACT_DIVE_SLIDE`, `fv ~ 20`) → `B` rollout at `b1.timer == 49`, (4) Steer WEST with `vy < 0 && m.y > o.y` over `b1` → `b2` → south onto `Ascent22 (Y = 9,087)` clear of corner poison 1-Ups `(-6344/-7944, 9087, -299)`.
4. **`MontyMoleAirLadder` (Trial 23 — new `Inverse::MontyMoleLadder`):**
   - Bind active `bhvMontyMole` (`0x7fbed0`) + `bhvMontyMoleHole` (`0x7fbf30`) centroid.
   - Phases: (1) Dive SOUTH + brake-slide + rollout over hole centroid, (2) PD velocity air-brake (`fv < 8.0f`, `z > wall_z + 85`) to trigger `MONTY_MOLE_ACT_JUMP_OUT_OF_HOLE (act=7, oVelY=50)` while targeting highest tangible mole strictly below `peak_est - 6` (zero damage!), (3) Once `peak_est >= target_y - 39` (`Y+50` wall-check snap), hold full stick toward target deck (`Ascent23 Y = 9,577`).
   - **Important:** Because `B_23` is `0/32` open-loop RNG, add a 0–30f moving/dust RNG-jitter parameter on retry before the dive!
5. **`SwoopRampHerder` (Trial 24A) & `MoneybagCloner` (Trial 24B):**
   - `SwoopRampHerder`: Bind 3 `bhvSwoop` (`0x7fbb00`), wake sequentially from east (`dist < 1500` to `107` only), aim `107` onto `Y = 9,343` ramp and `108` onto `Y = 9,144` ramp, wait for `Z = -3,499` wall reflection, wake `109`, then rollout-chain `109 -> 108 -> 107 -> Ascent23 South`.
   - `MoneybagCloner`: Bind `bhvMoneybagHidden` / `bhvMoneybag` (`0x7fac70/0x7fac30`), oscillate `< 200u` ↔ `> 800u` to duplicate 3–4 active Moneybags, then rollout-chain 3 `INTERACT_BOUNCE_TOP` hops onto `Ascent24 (Y = 10,177)` keeping `Z in [-7600, -5800]` clear of poison 1-Ups `110/111`.

### B. Zero-Grid Anti-Bloat Lens Specs (`engine/atlases/abc_trials_0xa.json`)

Every lens uses `grid_log2: 0`, `yaw_sectors: 0`, `<= 12v`, and strict deck/Y-band gating (`0` emission elsewhere):

| Lens Name | Active Stage / Y-Band | Key Features (Zero Spatial Grid!) | Max Values (`<= 12v`) |
|---|---|---|---:|
| **`ChuckyaWallBypass20C`** | `Y in [7250, 7500], Z in [4300, 6050]` | `(chuckya_held_state: 0..3) × (mario_z < 4691 ? 2 : mario_x > -6820 ? 1 : 0)` | **`<= 8v`** |
| **`HeaveHoLeash21`** | `Y in [7280, 8620], Z in [1280, 4520]` | `(hh_z_tier: >3000 / 2200..3000 / <=2200) × (mario_thrown_y_tier: ground / <8000 / >=8000)` | **`<= 9v`** |
| **`BookendChain22`** | `Y in [8580, 9120], Z in [-320, 1300]` | `(woke_count: 0..2) × (alive_count: 2/1/0) × (mario_y_tier: <8760 / 8760..8960 / >=8960)` | **`<= 10v`** |
| **`MontyMoleLadder23`** | `Y in [9060, 9600], Z in [-1920, -280]` | `(any_mole_act7: 0/1) × (mario_y_tier: <9220 / 9220..9350 / 9350..9480 / >=9480)` + lightweight `rng_buckets <= 4` ONLY when `y < 9220` | **`<= 12v`** |
| **`SwoopElevator24A`** | `Y in [8920, 9600], Z in [-5550, -3480]` | `(num_swoops_elevated: 0/1/2) × (mario_y_tier: <9120 / 9120..9340 / >=9340)` | **`<= 9v`** |
| **`MoneybagClone24B`** | `Y in [9550, 10200], X in [-6350, -3500]` | `(active_moneybag_count: 0/1/2/3+) × (mario_y_tier: <9780 / 9780..10000 / >=10000)` | **`<= 12v`** |

---

## 6. Deterministic Reproduction Commands

All scripts live in `venturi/tools/` and use `/workspaces/sm64-combined/sm64-binds/python/.venv/bin/python`:

```bash
P=/workspaces/sm64-combined/sm64-binds/python/.venv/bin/python

# 1. Inspect Ascent20..Ascent28 geometry, actors, and poison 1-Up hazards
"$P" venturi/tools/abc_t20_inspect.py

# 2. Solve & dual-verify Trial 20C + Trial 21 (Ascent20 -> Ascent21 Y=8612, 11,203f, 100% N64 parity)
"$P" venturi/tools/abc_t21_solve_forward.py

# 3. Solve & dual-verify Trial 22 (Ascent21 -> Ascent22 Y=9087, 11,415f, 100% N64 parity)
"$P" venturi/tools/abc_t22_solve_forward.py

# 4. Solve & dual-verify Trial 23 (Ascent22 -> Ascent23 Y=9577, 11,604f, 100% N64 parity)
"$P" venturi/tools/abc_t23_solve_forward.py

# 5. Measure empirical feasible entry boxes + RNG/GT invariance across T20C..T23
"$P" venturi/tools/abc_t20_t24_probe_boxes.py
```
