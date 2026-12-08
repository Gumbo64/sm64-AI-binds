# Sub-`7310M` US 120★ & Version-Invariant Audit Notes

Engineering notes recording every verified mechanical dissection, engine lower bound, and Lens/Directive/Atlas design derived from auditing US `tasvideos-7310M-120star.m64` (`128,808` inputs, `first_hit(grand_star) @ 128,807`) and JP `master_live_120star_jp.m64` (`129,270` inputs) on `Venturi` (`master`, `v75`+).

---

## 1. Summary Table of Audited Double-Digit Candidates & Outcomes

| Candidate | Initial Claimed Upside | Live WASM + SM64 C-Decomp Verdict | Encoded In |
|---|---:|---|---|
| **`RR:S2` (`#107`) Carpet BLJ (`PU (-2,0)`)** | `-8f..-11f` | Landed `-11f` earlier on Big House roof (`f=115,997` vs `116,008`), but blocked by 3 hard physics walls (see §2). | `Tech::RrCarpetBlj` (`objectives/src/extra/tech/rr_carpet_blj.rs`), `Course_RR` in `star120_{us,jp}.json` |
| **`DDD:S6` (`#38`) 52f North-Wall OOB Pin** | `-25f..-33f` | **False slack:** `14f` `ACT_WATER_PLUNGE` + `39f` max underwater yaw turn (`16/f²` ramp / `640/f` cap) + `0.231u` NE corner clip tolerance (`z + vz/4 <= -4095.0`). True theoretical ceiling is `<= 3–4f` via pre-plunge entry yaw (see §3). | `Swim::Breaststroke` pre-plunge yaw shaping (`objectives/src/extra/tech/swim.rs`), `Course_DDD_Sub` |
| **`TTM:100c` (`#77`) 10f Wait (`star 77: +13f`)** | `-10f..-13f` | **Required for glitch:** `7310M` waits `10f` (`89,755..89,764`) to free Bob-omb `obj[60]` on the exact frame Red Coin #8 spawns `TTM:S3`, teleporting the star ~1,900u closer (`[-1603,-1657,-2716]` vs `[-3250,-2500,-3700]`) (see §4). | `ObjSlotLens` (`slot=60, min_red_coins=6`) on `Course_TTM` in `star120_{us,jp}.json` |
| **`BoB:S6` (`#20`) & `TTM:S2` (`#76`) Delayed Death-Warp** | `-4f..-6f` | `star 20` grabbed `-6f` earlier WITH delayed death-warp preserved, but `L6A1` exit frame is gated by the earlier Bob-omb KB delayed-warp trigger (`sDelayedWarpOp != 0`, `f=22,085`), not the star touch frame (see §5). | `key_delayed_warp: true` on `Course_TTM` & `Course_BoB` in `star120_{us,jp}.json` (`v73` + `75aad4d`) |
| **`RR:100c`, `WF` Tower, `RR:S4` `17f` Ledge Grabs & `BitFS`/`LLL`/`SSL`** | `-8f..-18f` | All swept on `v75` (`--load-m64 7310M`): local lines tied `+0f`; `17f` `ACT_LEDGE_GRAB/CLIMB_FAST` beats wall-kick/backflip alternatives unless cleared via air-cancel/ledge-skip at higher entry speed (see §6). | `Tech::LedgeSkip` (`objectives/src/extra/tech/ledgeskip.rs`), `Course_{RR,WF,BitFS,LLL,SSL}` |
| **Paired `cam_bit2` (`0x0004`) `START` Pauses (`V89 RR:S1 -4f` → `128,804f`)** | `-4f..-8f` | **Real WR path!** Only 3 pairs of `cam_bit2` toggles exist in all `128,808f`. `camera.c` proves zero tricks in `V89..V99` require `cf=0x4`; only `CAM_MOVE_ZOOMED_OUT` (`0x0002`) needs clearing before `C-UP` landing cancels (see §7). | `sync_guide_camera_button` `CAM_MOVE_ZOOMED_OUT` lookahead in `engine/src/speed.rs` (`v76`) |
| **`VCutM` Moat PU SBLJ (`V028->V029`)** | `-1f+` | **Verified Frame-0 win (`-1f`, zero cam-flip):** skips `0x0400044a` decel frame at `f=39,778` during `-835k` fvel Moat PU SBLJ (`39,856` vs `39,857`), replaying 15,000f cleanly through `DDD + BitFS + Bowser 2 + CotMC`. | `Tech::VcutmSblj`, `Course_VCutM` / `CastleGrounds` |
| **JP-Only Double-Digit Saves (`THI -164f`, `BBH:S1 -100f`, `BBH:100c -64f`, `CCM -30f`, `BoB Koopa wp9=512`)** | `-30f..-164f` (JP) | Confirmed via full 120★ `ts==0` controllable-frame audit to be **JP catch-ups toward US `7310M`**, not sub-`7310M` US timesaves. High-value JP `/goal` targets once US WR is banked. | `star120_jp.json`, `Tech::ThiBlj` |

---

## 2. `RR:S2` (`#107`, Big House) Rising-Carpet BLJ & `PU (-2,0)` Physics Walls

From `levels/rr/areas/1/collision.inc.c` (`1,108` verts, `1,541` tris) and live US WASM replay (`f=115,805..116,016`):

- **Carpet (`obj[118]`, `bhvPlatformOnTrack`) & Static Geometry:**
  - Wall corner pin at `x = -1576.0, z = -70.82` (`yaw = 15,784`); wall thickness `410u` (`x ∈ [-2036, -1626]`).
  - `donut_block` (`slot=161`) ceiling at `y = 2211.0` (`x ∈ [-2257, -2054], z ∈ [-393, +220]`).
  - Static ceiling at `y = 2160.0` (`x ∈ [-7189, -2479], z ∈ [-343, +270]`).
  - Big House roof at `y = 6451.0` (`x ∈ [-5324, -3071], z ∈ [-6245, -3993]`), Star `#107` (`obj[86]`) at `(-4200, 6700, -4450)`.
- **Three Exact Physics Gates:**
  1. **Gate 1 (`f=115,893`):** Carpet rise-rate increases from `+6.33 u/f` to `+8.64 u/f` (`> 7.5 u/qstep` = `ACT_LONG_JUMP` `30.0/4`, needed for instant Q1 BLJ landing).
  2. **Gate 2 (`f=115,941`):** Crossing `fv = -2,454` (`dx = 613u > 410u` wall thickness) requires ceiling rejection from `slot=161` (`min mario.y = 2211 - 160 = 2051.0`). Carpet reaches `mario.y = 2058.0 >= 2051.0` on `f=115,941`; `-1f` earlier (`2049.0`) clips through the wall to `x = -2139.8`.
  3. **Gate 3 (`f=115,951`):** Crossing `fv = -18,548` requires `Q1.z = z_pin - 4637 * cos(yaw) >= -343.0`. US `7310M` (`yaw = 15,784`) lands at `Q1.z = -337.4` (`5.6u` margin).
- **Why `PU (-2,0)` Earlier Roof Landings (`f=115,997` `-11f` and `f=116,004` `-4f`) Could Not Beat `f=116,015`:**
  - Global RR death-plane floor `y = -8191` forces Q2 `GROUND_STEP_LEFT_GROUND` (teleporting to `PU (+2,0)`) on 1-step `ACT_WALKING` roof landings.
  - `0.98^n` speed deceleration quantizes X landing coordinates in `~1,310u` (`2%`) steps (`n=(2,2) -> -3696.5`, `n=(2,3) -> -5018`).
  - Landing in `ACT_BUTT_SLIDE` locks out `A` for `10f` while sliding `+630u` east; `ACT_JUMP`/`ACT_DOUBLE_JUMP` compute `vy = 42 + 0.25*fv < 0` (`mario.c:827`), forcing instant ground re-landing.
  - `7310M`'s `A+Z` `GROUND_POUND` at `f=116,008` is the unique 1-frame `fv -> 0` cancel + `+90u` rise + `1f` `FALL_AFTER_STAR_GRAB` finisher.
- **Directive:** `Tech::RrCarpetBlj` (`objectives/src/extra/tech/rr_carpet_blj.rs`), wired in `Course_RR`.

---

## 3. `DDD:S6` (`#38`, Collect the Caps / Cage OOB Clip) North-Wall Pin

From live US WASM + collision probes (`f=46,880..47,565`):

- **Exact OOB Corner Clip:** Diagonal pool wall `x + z = -1046.5` is solid up to `z = -4042.7`; OOB clip into `z = -4095.0` requires `z + vel_z / 4 <= -4095.000` (`0.231u` tolerance).
- **Why the 52f "Freeze" (`f=46,948..47,000` US / `47,262..47,314` JP) Is NOT Slack:**
  - `14f` (`13–14f`): `ACT_WATER_PLUNGE` (`vy = -28 -> 0` at `+2/f`, unavoidable from `y = +215.3` ramp).
  - `39f`: `update_swimming_yaw` turning `-28,658 -> -17,098` (`+11,560` yaw units at max `16/f²` accel up to `640/f` cap = `37.6f` theoretical lower bound).
  - `128f`: OOB swim `3,459.9u` at `27.03 u/f` (`125.6f` straight-line lower bound at `27.55 u/f` optimal breaststroke).
  - `8f` inside cage + `113f` star dance.
- **Real Upside (`<= 3–4f` ceiling):** Enter the NE corner from `f=46,880..46,948` at a **less negative yaw** so Mario needs fewer `16/f²` underwater turn frames.
- **Engine/Directive Fixes:**
  - `v75` (`822bd45`): guarded all unarmored swim `turned()` callsites (SM64 swimming uses raw Mario-relative `(stick_x, stick_y)`, NOT camera-relative sticks!) and boosted `Swim::Breaststroke: 14.0` on `Course_DDD`, `Course_DDD_Sub`, `Course_SA`.
  - `v76`: pre-plunge entry-yaw shaping inside `Swim::Breaststroke` when entering water near an OOB wall.

---

## 4. `TTM:100c` (`#77`) `obj[60]` Bob-omb -> Red Coin Star Slot-Teleport Glitch

- **Observed Phenomenon:** `V065 TTM:100c` (`89,550..89,890`) easily grabs Red Coin #8 (`star 77`) **`-12f..-13f` faster** than `7310M` (`89,873` vs `89,886`), yet loses massive time on exit.
- **Root Cause:** `7310M` deliberately waits `10f` at `f=89,755..89,764` so that **Bob-omb `obj[60]` explodes and frees slot 60 on the exact frame Red Coin #8 spawns `TTM:S3`**. Because SM64 allocates the red-coin star in the freed slot without resetting cached position fields, `TTM:S3` teleports from `[-3250, -2500, -3700]` to `[-1603, -1657, -2716]` (~1,900u closer!).
- **Lens Fix (`v76`):** `ObjSlotLens` (`slot: 60`, `min_red_coins: 6`) on `Course_TTM` separates slot-teleport-preserved cells from naive non-teleport red-coin grabs so Go-Explore never evicts the slot-teleport lane.

---

## 5. Delayed Death-Warp Exits (`BoB:S6` & `TTM:S2`)

- **Exact Inventory (Full 120★ Scan):** Only TWO visits in the entire 120★ route exit via a delayed death-warp (`hp = 256, act = 0x00001928, sDelayedWarpOp != 0`):
  1. **`L36 TTM:S2`** (`f=87,322` US) — enabled in `v73` (`c5a5884`).
  2. **`L9 BoB:S6`** (`f=22,110` US) — enabled in `75aad4d`.
- **Key Lesson:** Adding `"key_delayed_warp": true` to `Course_BoB` immediately unlocked `star 20: 22098 (+6f)` WITH death-warp preserved. However, `L6A1` arrival (`22,140f`) is gated by the **earlier Bob-omb knockback frame (`f=22,085`)** that arms `sDelayedWarpTimer`, NOT the star grab frame (`22,098` just spends 6 extra frames in `0x1904` `FALL_AFTER_STAR_GRAB`). To beat `22,140f`, search must accelerate the **pre-KB throw/trigger (`21,790..22,085`)**.

---

## 6. `17f` Ledge Grabs & `0x1904` Star-Grab Falls

- **`fall_y_bin` (`v74`, `16bcf49`):** Buckets `ACT_FALL_AFTER_STAR_GRAB` (`0x1904`) by remaining vertical height above floor (fixing void-fall `floor_y <= -10000` previously aliasing `fall_frames = 0` grounded landings). High-value targets in `7310M`: `#92 SL:S6` (`7f`), `#108 RR:S4` (`6f`), `#111 RR:S5` (`4f`), `#116 TTC:S1` (`3f`), `#120 BitS` (`3f`).
- **Ledge Grabs (`17f` `ACT_LEDGE_GRAB` + `ACT_LEDGE_CLIMB_FAST`):** Audited on `#105 RR:100c`, `#14 WF` Tower (`y=5376, vy=-6.0`), `#109 RR:S4`, `BitFS`, `LLL`, `SSL`. Local `--load-m64` sweeps tied `+0f`; clearing a ledge directly requires an explicit air-cancel / wall-kick / dive-rollout / jump-kick sequence (`Tech::LedgeSkip`, `v76`).

---

## 7. Cross-Camera Parity (`cf=0x0` vs `cf=0x4`) & `CAM_MOVE_ZOOMED_OUT` (`0x0002`)

- **All `CAM_SELECTION_MARIO` (`bit 2 = 0x0004`) Toggle Pairs in US `7310M`:**
  1. `f=39,476` `VCutM` (`1->0`) ↔ `f=42,242` `DDD:100c` (`0->1`) — `2,766f`, 0 stars in between.
  2. `f=58,980` `HMC:S3` (`1->0`) ↔ `f=63,258` `LLL:S6` (`0->1`) — `4,278f`, 6 stars in between (`V44 LLL:S6 -4f` verified skipping `63,258`).
  3. `f=109,075` `WDW:S6` (`1->0`) ↔ `f=117,234` `RR:S1` (`0->1`) — `8,159f` (`V89 RR:S1 -4f` verified skipping `117,234`!).
- **Exact `camera.c` Mechanism (`src/game/camera.c:4977-5040` + `mario.c:1392`):**
  - Under `cf=0x4` (Mario Cam), pressing `C-UP` (`U_CBUTTONS = 0x0008`) enters `CAM_MOVE_C_UP_MODE` (`0x2000`), which sets `INPUT_FIRST_PERSON` in `update_mario_inputs()` and cancels `ACT_JUMP_LAND` (`0x04000470`) into `endAction` (`ACT_JUMP` instead of `ACT_DOUBLE_JUMP`, `mario_actions_moving.c:1810`).
  - Under `cf=0x0` (Lakitu Cam), `handle_c_button_movement()` checks `if (gCameraMovementFlags & CAM_MOVE_ZOOMED_OUT)` (`0x0002` — NOT `0x0008`!). If zoomed out, the first `C-UP` only clears `0x0002` instead of entering `CAM_MOVE_C_UP_MODE`.
  - **Fix (`v76` `sync_guide_camera_button` in `engine/src/speed.rs`):** When `guide_mode` has `((cur.cam_selection ^ ref_cam_selection) & 0x0004) != 0` and `U_CBUTTONS` appears in `route.inputs[j+1..=j+15]`, if `(cur.cam_movement_flags & 0x0002) != 0` and Mario is not in an `ACT_FLAG_ALLOW_FIRST_PERSON` action, inject `U_CBUTTONS` once to clear `CAM_MOVE_ZOOMED_OUT`. With this fix + stick rotation by `Δcam_yaw`, **9 of 11 endgame visits (`V89..V92`, `V95..V99` including `BitS + Bowser 3 + Grand Star`) pass at `+0f` with `0.0–0.2u` error under `cf=0x0`**.
