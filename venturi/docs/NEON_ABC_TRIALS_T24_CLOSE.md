# ABC Trials 0xA — Trial 24A Verified Close, Trial 24B Physics Wall Proof & Trial 25 Blueprint

**Agent:** Native AGY Neon (resuming `eabc9874` on `neon/abc-trials-t23-to-t27-backward-shoot`)  
**Starting Seed:** `neon_continuous_t23_0xa.m64` (`11,604` inputs, `Y = 9,577`, `hp = 640`, `0` A-presses, `11,604/11,604` real-N64 PASS)  
**Hard Constraints Verified:** `0` A-presses, ZERO RAM edits, ZERO reference inputs, fresh-EEPROM real-N64 `libmupen64plus` parity (`first_differences = {}`).

---

## 1. Dual-Verified Frame-0 Milestone: Trial 24A Closed (`Ascent23 North -> Swoop Pit -> Ascent23 South`)

| Milestone | File | Inputs | 0xA | End Pos (`X, Y, Z`) | End Action & HP | Real N64 Parity (`libmupen64plus`) | SHA-256 |
|---|---|---:|---:|---|---|---|---|
| **Ascent23 North** (T23) | `neon_continuous_t23_0xa.m64` | 11,604 | `0` | `(-7085.4, 9577.0, -2040.7)` | `0xc400201`, `hp=640` | **PASS `11,604/11,604`** (`diffs={}`) | `d6750eb7ce01dae78f171c7ea6db0e0d2eb4e4340f141d2be451417e05d687e6` |
| **Ascent23 South** (**T24A**) | `neon_continuous_t24a_0xa.m64` | **12,636** | **`0`** | **`(-6142.98, 9577.0, -5679.28)`** | **`0xc400201`, `hp=640`** | **PASS `12,636/12,636`** (`diffs={}`) | `5e68adeb2866ffac2a03c0a929e0dc043b9bb07bfc7a724377a82b263487c688` |

> Copies exported to both `venturi/runs/abc_trials/neon_continuous_t24a_0xa.m64` and `venturi/runs/ds_swarm/shared_notes/neon_continuous_t24a_0xa.m64`.

### Trial 24A Exact Mechanics (`abc_t24a_solve_forward.py`, `1,032f`, `hp = 640`, `0` damage)
1. **Shot 1 (Ice Ramp Elevation — Swoop `109` -> `Y = 9,144`):** Drop cleanly onto `0x2e` Ice Ramp (`X=[-7944,-7544], Z=[-3899,-3499], Y=9,144`), wake Swoop `109` alone (`dist < 1500` while `107/108` stay asleep). `cur_obj_move_standard(78)` permanently locks `109` at `Y = 9,144.0` once `oVelY == 0`, entering its wall-reflecting billiard orbit (`oForwardVel = 20.0`, `3000 * coss(4000 * gGlobalTimer)` yaw jitter).
2. **Shot 2 (Quicksand Ramp Elevation — Swoop `107` -> `Y = 9,343`):** Dismount Ice Ramp around `0x23` Instant Quicksand (`X=[-6344,-5944], Z=[-3899,-3499], Y=9,343`), wake Swoop `107` alone at `wait_w = 248`, and lure `107` onto `0x23` (`Y = 9,343.0`) so `109` (`Z = -5,339`) and `107` (`Z = -5,449`) align along the south exit corridor (`dt = 7..8f`).
3. **Shot 3 (Smooth 8f U-Turn + 3-Swoop Staircase `108 -> 109 -> 107 -> Ascent23 South`):** Wake Swoop `108` alone at `f12,426`, lock at `f12,510` (`Y = 8,961`), run NW + smooth 8-frame East→South U-turn arc (maintains `fvel >= 29` without triggering `ACT_TURNING_AROUND`), dive SOUTH at `f12,556`, rollout, and PD-steer (`fv = 16.0`) across the 3-Swoop `INTERACT_HIT_FROM_BELOW` staircase (`108 -> 109 -> 107`). Bounce #3 at `f12,599` (`Z = -5,355.3`) + 1-frame brake clears `lowerWall` (`Y + 30 > 9,577` at apex `Y = 9,549..9,551`) and snaps grounded onto `Ascent23 South (Y = 9,577.0, hp = 640)`.

---

## 2. Trial 24B (`Ascent23 South Y = 9,577 -> Ascent24 Y = 10,177`) — Exact Physics Audit & Proven Blocker

Geometry & actor census (`abc_t24_inspect.py`, `abc_t24b_physics_audit.py`):
- **Floors:** `Ascent23 South` flat `Y = 9,577.0` (`X=[-6344,-3544], Z=[-7899,-5499]`); `Ascent24` flat `Y = 10,177.0` (`X=[-3544,-2144], Z=[-7899,-5499]`); vertical gap **`+600.0u`**. No slopes or intermediate floors exist.
- **Wall:** `X = -3,544`, `Y = [9,577, 10,177]`, `Z = [-7,899, -5,499]`, normal `(-1, 0)`.
- **Objects on `Ascent23 South`:** ONLY `slot=106` `bhvMoneybagHidden` (`0x7fac70`, `acts=0x1f`, at `(-3944, 9577, -6699)`). The 4 co-located `bhvOneCoin` placements have `acts=0x0` (disabled). Poison `bhv1Up` guards sit on `Ascent24` corners `110 (-3544, 10177, -7899)` and `111 (-3544, 10177, -5499)`.
- **Behavior diff check:** All 74 segment-13 diffs in `abc_trials.z64` were decoded; `bhvMoneybag` / `bhvMoneybagHidden` are **100% vanilla US SM64** (`moneybag.inc.c`).

### Verified Mechanics & Exact Quantitative Shortfall (`abc_t24b_physics_audit.py`)
1. **1-Frame Euclidean Moneybag Cloning (Verified Live in WASM):** Standing at `d3(Mario, home) = 801.9u` and stepping into `< 800u` on the exact frame a returning `bhvMoneybag` enters `d3(mb, home) < 100u` (`moneybag.inc.c:151-164`) spawns a new `bhvMoneybagHidden` while restoring `MONEYBAG_ACT_MOVE_AROUND` (verified at `t = 243`: `total_hiddens=1, total_actives=1 -> 2` active Moneybags).
2. **Exact Wall-Clearance Thresholds at `X = -3,544` (Verified Live in WASM):**
   - **`ACT_FORWARD_ROLLOUT` (`lowerWall` `Y + 30 > 10,177`):** `Y = 10,147.0` **BLOCKS** (`X = -3,594.0`); `Y = 10,147.1` **SNAPS** onto `Y = 10,177.0`.
   - **`ACT_FREEFALL` (`upperWall == NULL`, `Y + 150 > 10,177`, `check_ledge_grab`):** `Y = 10,027.1` **BLOCKS**; `Y = 10,028.0` **LEDGE-GRABS** onto `(-3534.0, 10177.0)` (`0` A-presses climb with forward stick).
3. **Exact `bounce_off_object(30.0f)` Gain (Verified Live in WASM):** `m->pos[1] = o->oPosY + 60.0f`, `m->vel[1] = 30.0f`, gravity `-4.0f` (`+30+26+22+18+14+10+6+2 = +128u`) -> exact peak **`o->oPosY + 188.0`** (measured `MB.y = 9,823.0 -> M.y_peak = 10,011.00`).
4. **Exact `moneybag.inc.c` Exhaustive BFS (`min_hit_cd` = cooldown between `INT_STATUS_ATTACKED_MARIO` `oVelY = 30.0f` impulses):**

| Scenario | Max `Y_mb` | Rollout Bounce Peak (`+188`) | Gap vs `ACT_FORWARD_ROLLOUT` (`10,147.1`) | Gap vs `ACT_FREEFALL` Ledge-Grab (`10,028.0`) |
|---|---:|---:|---:|---:|
| Normal Moneybag jump (`oVelY=40, g=3`) | `9,824.0` (`+247`) | `10,012.0` | `-135.1u` (blocks) | `-16.0u` (blocks) |
| 1× `INT_STATUS_ATTACKED_MARIO` (`cd >= 30`) | `9,959.0` (`+382`) | `10,147.0` | **`-0.1u` (exact boundary block!)** | `+119.0u` (but damage sets `ACT_AIR_KB`, not `ACT_FREEFALL`) |
| 2× `INT_STATUS_ATTACKED_MARIO` (`cd <= 20`) | `10,049.0+` (`+472+`) | `10,237.0+` | **`+89.9u` (clears easily!)** | `+209.0u` |

### Exact Next Diagnostic Question for Rotation
Because `abc_climb.rs:758` passes `(9529, Contact(106, Launch), 9546, 10177)` in `ACT_FORWARD_ROLLOUT` (`X = -3543.375`), there is an engine interaction not yet captured by the single-bag flat-floor `cd >= 30` model that yields `Y_mb >= 9,960` (or `Y_mario >= 10,147.1`) at `slot=106`. The two sharpest hypotheses to test next are:
1. **Airborne `sObjFloor == NULL` OOB gravity-skip (`obj_behaviors.c:184,439`)** or wall-corner pause keeping `oPosY = 9,824` frozen until `invincTimer` expires so a second `INT_STATUS_ATTACKED_MARIO` (`oVelY = 30.0f`) triggers (`Y_mb -> 9,959 -> 10,094`).
2. **Non-`MONEYBAG` or multi-object interaction** (e.g. `o->hitboxHeight` / `bhvMoneybagHidden` / `oVelY` carryover / `ACT_FORWARD_ROLLOUT` `actionState == 0` frame-order) that supplies the missing `>= 0.1u..135.1u` height gain.

---

## 3. Trial 25 Preview (`Ascent24 Y = 10,177 -> Ascent25..27 Y = 10,777`)

Measured live in `sm64_headless_abc_trials.wasm` over 240 frames (`gTTCSpeedSetting = 2`, `TTC_SPEED_RANDOM` per `abc_trials_build.py:278`):
- **3 `bhvTTCMovingBar` stepping blocks (`0x7fc1c0`, `myaw = 16384`, oscillating along `Z in [-7319.9, -6863.2]`):**
  - `slot=104`: `home = (-1893.0, 10225.0, -7272.0)` -> top `Y = 10,327.0` (**`Ascent25`**)
  - `slot=103`: `home = (-1540.0, 10375.0, -7272.0)` -> top `Y = 10,477.0` (**`Ascent26`**)
  - `slot=102`: `home = (-1187.0, 10525.0, -7272.0)` -> top `Y = 10,627.0` -> shelf exit onto **`Ascent27 (Y = 10,777.0, X = [-935, 465])`**
- **Static overhang ceiling** at `Y = 10,077` / floor `Y = 10,987` spans `X = [-2144, -935], Z = [-7899, -7299]` (bars retract into this north-south wall at `Z = -7299`!).
- **Hazards:** Keep `Z in [-7780, -5620]` when entering `Ascent24` (`X = -3,544`) to stay `>= 120u` clear of corner poison `bhv1Up` slots `110` and `111`.

---

## 4. Reusable Behavior-Keyed Rust Directives & Zero-Grid Lenses (`<= 12v`)

All directives resolve live objects by behavior (`slot = 65535`, zero hardcoded slots, `0` A-presses); all lenses use `grid_log2: 0`, `yaw_sectors: 0`, strict Y/deck gating (`0` emission elsewhere):

1. **`SwoopRampHerder` (`obrrt-objectives`, Trial 24A):**
   - Bind 3 nearest `bhvSwoop` (`0x7fbb00`) in pit `Y in [8940, 9600]`.
   - Phases: (1) Drop to `0x2e` Ice Ramp (`Y = 9,144`), wake nearest west Swoop (`dist < 1500`) alone until `oVelY == 0 && oPosY >= 9,143`, (2) Dismount around `0x23` quicksand, wake east Swoop alone and herd onto `0x23` (`Y = 9,343`) timed for exit corridor alignment, (3) Wake third Swoop (`Y = 8,961`), smooth 8f U-turn arc (`fvel >= 29`, no `ACT_TURNING_AROUND`), dive + rollout + PD `fv = 16` 3-Swoop staircase + 1f apex brake onto `Ascent23 South (Y = 9,577)`.
   - **Zero-grid lens `SwoopElevator24A` (`<= 9v`):** `Y in [8920, 9600], Z in [-5550, -3480]` -> `(num_swoops_at_9144_or_9343: 0/1/2) × (mario_y_tier: <9120 / 9120..9340 / >=9340)`.
2. **`MoneybagCloner24B` (`obrrt-objectives`, Trial 24B):**
   - Bind `bhvMoneybagHidden` (`0x7fac70`) / `bhvMoneybag` (`0x7fac30`).
   - Clone phase: stand at `d3(Mario, home) ~ 804u`, dash `< 800u` on the exact frame `act == 3 && d3(mb, home) < 105u`, then wake spawned `bhvMoneybagHidden` (`d3 < 400u`). Guard `Z in [-7780, -5620]` against corner poison 1-Ups `110/111`.
   - **Zero-grid lens `MoneybagClone24B` (`<= 12v`):** `Y in [9550, 10200], X in [-6350, -3500]` -> `(active_moneybags: 0/1/2/3+) × (mario_y_tier: <9780 / 9780..10000 / >=10000)`.
3. **`TtcMovingBarStepper25` (`obrrt-objectives`, Trial 25):**
   - Bind 3 nearest `bhvTTCMovingBar` (`0x7fc1c0`) sorted by ascending `oHomeX`.
   - Phase-gated dive+rollout onto each extended bar (`oPosZ >= oHomeZ + 180` / `oAction == RETRACT && oTimer <= 20`), chaining `bar0 (10327) -> bar1 (10477) -> bar2 (10627) -> Ascent27 (10777)`.
   - **Zero-grid lens `MovingBarSteps25` (`<= 8v`):** `Y in [10170, 10790], X in [-2200, -900]` -> `(bar_tier: <10320 / 10320..10470 / 10470..10620 / >=10620) × (bar_extended_flag: 0/1)`.

---

## 5. Reproduction Commands

```bash
P=/workspaces/sm64-combined/sm64-binds/python/.venv/bin/python
S=/home/vscode/.gemini/antigravity-cli/brain/cf4ff078-33d9-486a-be6c-3151a16569a2/scratch/abc_trials

# 1. Rebuild & dual-verify Trial 24A (Ascent23 North -> Ascent23 South, 12,636f, 0xA, hp=640)
"$P" venturi/tools/abc_t24a_solve_forward.py

# 2. Independent real-N64 + WASM parity check on neon_continuous_t24a_0xa.m64
D=$(mktemp -d)
"$P" venturi/tools/abc_trials_verify.py /workspaces/sm64-combined/sm64-AI-binds/venturi/runs/abc_trials/neon_continuous_t24a_0xa.m64 --rom "$S/abc_trials.z64" --trace "$D/t24a.bin"
"$P" venturi/tools/abc_trials_parity.py /workspaces/sm64-combined/sm64-AI-binds/venturi/runs/abc_trials/sm64_headless_abc_trials.wasm /workspaces/sm64-combined/sm64-AI-binds/venturi/runs/abc_trials/neon_continuous_t24a_0xa.m64 "$D/t24a.bin"
rm -rf "$D"

# 3. Reproduce Trial 24B exact wall-clearance thresholds & moneybag.inc.c BFS audit
"$P" venturi/tools/abc_t24b_physics_audit.py
```
