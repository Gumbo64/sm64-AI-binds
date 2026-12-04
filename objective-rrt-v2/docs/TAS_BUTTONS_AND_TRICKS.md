# Human TAS Analysis: Non-Core Buttons (`C`, `START`, `L`, `R`) & Forward Sideflips

Empirical analysis of 6 full human TAS replays (`7310M-120star`, `2208M-120star`, `6943M-16star`, `2016M-0star`, `full-70star-U`, `full-1key-J`; 383,254 total frames) replayed frame-by-frame in the headless SM64 engine with counterfactual verification against decomp source (`camera.c`, `mario_actions_moving.c`, `mario_actions_airborne.c`).

---

## 1. Non-Core Button Findings

| Button | Raw Presses (6 TASes) | Primary Gameplay Mechanics | Action Taken in `obrrt-objectives` |
|---|---|---|---|
| `L_TRIG` | 27 total (0 in 16★/0★/1-key) | **Zero gameplay effect** — SM64 never reads `L_TRIG` in `game/` (counterfactual strip on `7310M` is bit-identical). Only appears as lag-RNG noise or Star Dance button mashing. | **Permanently excluded** from genomes and policies. |
| `C_LEFT` / `C_RIGHT` | 6,916 total (`7310M`: 3,953) | **~91.8% are 2-frame bursts for N64 hardware lag reduction** (setting `sCButtonsPressed` / `gLakituState.nextYaw` to cut triangle draw load — **zero benefit** in headless WASM). The remaining ~8% are isolated 45°/60° Lakitu snaps for camera-relative stick angle quantization. | **Excluded from open-loop GA genomes** to avoid diluting search budget. |
| `C_DOWN` | 1,141 total | Almost exclusively Lakitu zoom-out (`sStatusFlags |= CAM_FLAG_CAMERA_MANUAL_ZOOM_OUT`) or exiting `ACT_FIRST_PERSON`. Does not alter Mario physics directly. | **Not needed** as a standalone movement directive. |
| `C_UP` | 714 total | 1) **Slope braking HSG** (`ACT_CROUCH_SLIDE -> ACT_BRAKING` via `INPUT_FIRST_PERSON`, already in `cupbraking.rs`).<br>2) **Flat-ground `Z + C_UP` speed reversal**: reverses negative hyperspeed (`-400..-458` → `+350..+400` in 1 frame via `ACT_IDLE/WALKING -> ACT_CROUCH_SLIDE (Z+C_UP) -> ACT_BRAKING -> MOVE_PUNCHING/JUMP_KICK`), seen in `6943M` (f21148), `2016M`, `1key-J`, and `7310M` (f22609).<br>3) Camera unzoom (`C_DOWN` cancel) & underwater pitch. | **Added flat-ground C-Up speed reversal** to `extra/tech/cupbraking.rs` alongside slope HSG. |
| `START` | 1,535 total | 1) Menus (`act_select`, save menu, Exit Course).<br>2) **BLJ pause-buffering** (`pausebuf.rs`).<br>3) **Non-BLJ pause-buffered consecutive-`A` resets**: 2–4f pause on hyperspeed `ACT_AIR_HIT_WALL` / `ACT_SOFT_BONK` → same-frame `ACT_JUMP_LAND` → `ACT_DOUBLE_JUMP` or back-to-back first-frame wallkicks (`7310M` WDW f110015/f110654, TTC f120485; `6943M` Castle 2F f21166; `2016M` f6705; `1key-J` f5521).<br>4) 5-frame pause menu toggle to `CAM_SELECTION_FIXED` (`7310M` VCutM f39472). | **Added `wrap_wallkick`** non-BLJ pause-buffer helper in `extra/tech/pausebuf.rs`. |
| `R_TRIG` | 1,623 total | 1) **Lakitu ↔ Mario Cam snap** (used at Castle Grounds spawn in 5/6 TASes to align `cam_yaw` before Lakitu Skip).<br>2) **`CAM_SELECTION_FIXED` hold** (up to 327f) during PU/hyperspeed travel & swimming to freeze camera whip. | Documented; camera-relative steering already reads live `cam_yaw` every frame, so raw `R_TRIG` is only needed if a dedicated fixed-cam PU-travel policy is added later. |

---

## 2. Forward Sideflips (`ACT_SIDE_FLIP`)

Across all 6 TASes, **251 `ACT_SIDE_FLIP` launches** occur:
- **87 / 251 (34.7%)** displace **forward** (`≤ 45°` of pre-flip travel direction): 53 with forward launch yaw (`≤ 45°`) and 34 with backward/oblique launch yaw steered forward in air.
- **213 / 251 (84.9%)** spend **exactly 1 frame** in `ACT_TURNING_AROUND` (only 1/251 used a tiny stick `rawMag ≤ 30` — the trick is **1-frame stick reversal**, not tiny stick magnitude!).

### Exact SM64 Decomp Mechanic (`mario_actions_moving.c`)
1. **Frame `t` (Trigger `ACT_TURNING_AROUND`)**: While `ACT_WALKING` with `forward_vel >= 16.0`, `analog_stick_held_back(m)` checks `abs(intendedDYaw) > 0x471C` (~100.0°) with **any** nonzero adjusted stick (`rawMag >= 8`). Mario enters `ACT_TURNING_AROUND` and **continues sliding forward** at `forward_vel - 2.0` (`-4.0` after deceleration) with `faceAngle.y` unchanged.
2. **Frame `t + 1` (Forward `ACT_SIDE_FLIP`)**: Inside `act_turning_around()`, SM64 checks **`INPUT_A_PRESSED` BEFORE `!analog_stick_held_back(m)`**:
   ```c
   if (m->input & INPUT_A_PRESSED) {
       return set_mario_action(m, ACT_SIDE_FLIP, 0);
   }
   ```
   And `set_mario_action` for `ACT_SIDE_FLIP` immediately executes:
   ```c
   m->vel[1] = 62.0f;
   m->forwardVel = 8.0f;
   m->faceAngle[1] = m->intendedYaw; // snaps to CURRENT frame's stick yaw!
   ```
   Because the stick is snapped **back forward** on frame `t + 1` alongside `A`, Mario launches straight forward in his original travel direction with full sideflip height (`vy = 62.0`, peak `+450u`, accelerating from `8.0 -> 9.15 -> ...` forward in air) at a cost of just **1 ground frame**.

### Implementation
- Added **`Extra::ForwardSideFlip`** (`Policy::ForwardSideFlip`, `"fwd-sideflip"`) in `objectives/src/moves/extra.rs` and `objectives/src/moves/policies.rs`:
  - Runs at full speed until `forward_vel >= 16.0`,
  - Reverses stick 180° for **1 frame** to enter `ACT_TURNING_AROUND`,
  - Snaps stick back to the goal + presses `A` on the very next frame to launch a forward `ACT_SIDE_FLIP` (with optional wallkick/dive follow-through).
