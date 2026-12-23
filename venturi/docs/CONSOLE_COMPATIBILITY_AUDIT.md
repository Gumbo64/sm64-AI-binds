# SM64 N64 Console Compatibility Research & Empirical Replay Audit

**Date:** 2026-12-21  
**Scope:** Full technical audit of Super Mario 64 (SM64) Nintendo 64 console-compatibility rules, emulator-vs-hardware divergences, and empirical verification of all 5 published 120★ `.m64` replays (`7310M` reference + our 4 live US/JP tracks) plus `BitFS 0×A` and `PSS 0×A` research tracks.  
**Automated Checker:** Wired into `venturi/tools/console_check.py` and exposed via `python3 tools/venturi_cli.py console-check <file.m64>` and `python3 tools/venturi_cli.py verify <file.m64> --console-check`.

---

## 1. Executive Summary & Track Readiness Matrix

### Key Empirical Discoveries

1. **Why `7310M` uses Fixed Cam (`cf & 4 == 0`) — Proven 330/330:**
   Across all `128,808` inputs in [TASVideos 7310M](https://tasvideos.org/7310M), Mario spends **330 frames** in Parallel Universes (`|x| > 32,767` or `|z| > 32,767`) across 5 levels: `VCutM` (`23f`), `GROUNDS` (`28f`), `HMC` (`124f`), `WDW` (`103f`), and `RR` (`52f`). **Every single one of those 330 PU frames** in `7310M` executes with **`sSelectionFlags & 4 == 0` (Fixed Cam selected)**, **`sSelectionFlags & 1 == 0` (Mario Cam inactive)**, and **`R_TRIG` held (`330/330`)** inside three pause-menu Fixed-Cam windows (`V029 VCutM→DDD`, `V039..V044 HMC→LLL`, `V083..V089 WDW→RR`).
2. **`US 120★ Console-Safe Fixed-Cam` (`128,787f`, `267,187 VIs`) passes every deterministic console check:**
   Matches `7310M` on **15,203 / 15,203** Fixed-Cam frames, **14/14** Fixed-Cam visits, **15/15** Fixed-Cam stars, **330/330** PU frames (`cf = 0x0`, `R_TRIG` held), zero impossible inputs, zero NaNs/Infs, and `2,334×` float-to-int headroom below the VR4300 `2^31` `trunc.w.s` FPU trap.
3. **`US Frames WR` (`128,714f`) & `US VI WR` (`128,715f`) are Emulator-Only (`0/330` PU frames safe):**
   Removing the 3 pause toggles keeps `cf & 4 == 4` (Mario Cam) through all 330 PU frames (`pu_cf_full = {0x4: 255, 0x5: 75}`, `R_TRIG` held on only `206/330`), activating `CAM_MODE_MARIO_ACTIVE` (`0x5`) inside `VCutM` and `RR` PUs.
4. **CRITICAL NEW FINDING — `JP 120★ Live WR` (`jp120-live-2026-12-13-129176-vi268096.m64`) silently dropped Fixed-Cam Window 3 (`WDW→RR`):**
   - `JP 120★ Live WR` preserves Window 1 (`VCutM→DDD`, `51f` PU) and Window 2 (`HMC→LLL`, `124f` PU) in Fixed Cam (`175/330` PU frames safe), **but never toggles Fixed Cam before `WDW`**, exposing **`155/330` PU frames** (`103f` in `WDW` reaching `z = -919,810.0`, plus `52f` in `RR`) to Mario Cam (`cf & 4 == 4`, with `CAM_MODE_MARIO_ACTIVE` set on `119` frames: `cf = 0x5` on `93f`, `cf = 0x7` on `26f`).
   - Additionally, its `.m64` header has **`fps = 0`** and **empty plugin strings** (unlike all US files which carry `fps = 60` and `TAS * 1.4.0-5`).
5. **Analog stick values `> 85` and `±127`/`-128` are Joybus-wire-legal and used heavily by `7310M` itself:**
   `7310M` itself uses `max|sx| = 128`, `max|sy| = 128`, `max_hypot = 181.02` (`(-128,-128)` on `30` frames), `(±127, ±127)` on `33` frames, and `31.60%` of frames outside an OEM octagonal gate — including `max_axis = 128` during direct `rawStick` actions (`ACT_FLYING`, `ACT_HOLDING_BOWSER`, `ACT_RELEASING_BOWSER`). Our 4 runs match `7310M`'s distribution (`31.41%–32.72%`). Under TASVideos / TASBot replay-device standards, full signed `int8` `[-128, 127]` is wire-valid and therefore classified as **WARN / Informational (OEM-gate)**, not a hard console failure.
6. **Header & Boot-Poll Hygiene Gaps Found:**
   - All 4 Venturi exports store `vi_count = 2 * n_inputs` (placeholder rather than measured VI count) and little-endian `crc1 = 0x635a2bff` (US) / `0x4eaa3d0e` (JP), whereas `7310M` stores byte-swapped `0xff2b5a63` (big-endian ROM bytes `63 5a 2b ff` in the little-endian field). Both are accepted by `venturi_lib/m64.py`, but `fps = 0` in `JP 120★ Live WR` should be fixed to `60`.
   - Mupen64Plus polls `+1` extra neutral frame on boot compared to Mupen64-rr, Ares, and real N64 (`DEFAULT_LEAD = {"mupen": 1, "ares": 0, "ares-gpu": 0}`); shipping paired canonical + `-mupen64plus.m64` twins remains mandatory.
7. **Real N64 Hardware Verification Status:**
   **None** of our new tracks have yet been replayed on physical NTSC N64 hardware (TASBot / N64Replay + EverDrive-64 X7 / N64Drive). Only `7310M` carries physical console verification; our tracks pass deterministic WASM + `libmupen64plus` (HLE RSP, null GFX), while Ares (`vis_ares` + paraLLEl-RDP) and physical N64 hardware testing remain required before claiming full hardware verification.

### Side-by-Side Console Compatibility Checklist

| Check / Category | `7310M` (US Ref) | `US Console-Safe` (`128,787f`) | `US Frames / VI WR` (`128,714f / 128,715f`) | `JP 120★ Live WR` (`129,176f`) | `BitFS 0×A` (JP, `11.81M–48.8M` PU) | `PSS 0×A / 0.5×A` (JP, `280–401 u/f`) |
|---|---|---|---|---|---|---|
| **Frame-0 Power-On & Zero RAM Edits** | **PASS** | **PASS** | **PASS** | **PASS** | **WARN** *(Stage 0/Seam B Frame-0; full pipe chain WIP)* | **WARN** *(no winning Frame-0 export yet)* |
| **M64 v3 Header (`magic`, `v3`, `start_type=2`, `nctrl=1`, `cflags=0x1`, exact length)** | **PASS** *(CRC byte-swapped `0xff2b5a63`, `fps=60`)* | **PASS** *(placeholder `vis=2N`, `fps=60`)* | **PASS** *(placeholder `vis=2N`, `fps=60`)* | **WARN** *(`fps=0`, blank plugin strings, `vis=2N`)* | **PASS** *(on Frame-0 exports)* | **N/A** *(pending export)* |
| **Impossible Inputs (`U+D`, `L+R`, `L+R+Start`, reserved `0x00C0`)** | **PASS** (`0`) | **PASS** (`0`) | **PASS** (`0`) | **PASS** (`0`) | **PASS** *(verify per export)* | **PASS** *(verify per export)* |
| **Fixed Cam in PUs (`cf & 4 == 0`, `cf & 1 == 0`)** | **PASS** (`330/330`) | **PASS** (`330/330`, exact `7310M` parity) | **FAIL** (`0/330`; `75f` `cf=0x5`) | **FAIL** (`175/330`; missing `WDW→RR`, `119f` `cf=0x5/0x7`) | **PASS** *(BitFS exports keep `cf=0x0`)* | **PASS** *(0 PU frames)* |
| **`R_TRIG` Held in PUs** | **PASS** (`330/330`) | **PASS** (`330/330`) | **FAIL** (`206/330`) | **PASS** (`330/330`, *but activates Mario Cam `cf=0x5/0x7` in `WDW/RR` because `cf&4=4`!*) | **WARN** *(must enforce during `48.8M` PU flight)* | **PASS** *(0 PU frames)* |
| **Analog Stick Joybus Wire Validity (`int8 [-128,127]`)** | **PASS** (`max=128`) | **PASS** (`max=128`) | **PASS** (`max=128`) | **PASS** (`max=128`) | **PASS** | **PASS** |
| **OEM Physical Octagonal Gate (`|x|,|y|<=85, |x|+|y|<=140`)** | **WARN** (`31.60%` outside; TASBot-legal) | **WARN** (`31.41%` outside; matches `7310M`) | **WARN** (`32.15–32.18%` outside) | **WARN** (`32.72%` outside) | **WARN** *(check raw sticks)* | **WARN** *(check raw sticks)* |
| **VR4300 FPU Safety (`NaN`/`Inf`, `cvt.w.s`/`trunc.w.s` `< 2^31`)** | **PASS** (`0` NaN; max pos `919.8k` = `0.043%` of `2^31`) | **PASS** (`0` NaN; max pos `919.8k`) | **PASS** (`0` NaN; max pos `919.8k`) | **PASS** (`0` NaN; max pos `919.8k`) | **WARN** *(`48.8M` = `2.27%` of `2^31`; check denormals & RSP Mtx)* | **PASS** *(in-bounds `< 8,192`, `< 401 u/f`)* |
| **Boot Poll Alignment (Mupen64-rr/Ares `0f` + Mupen64Plus `+1f` twin)** | **PASS** (`0f` canonical) | **PASS** *(both twins published)* | **PASS** *(both twins published)* | **PASS** *(both twins published)* | **PASS** *(canonical)* | **N/A** |
| **Cycle-Accurate Ares (`vis_ares` + paraLLEl-RDP) Verification** | **UNKNOWN** *(run locally)* | **UNKNOWN — NEEDS ARES TEST** | **UNKNOWN — NEEDS ARES TEST** | **UNKNOWN — NEEDS ARES TEST** | **UNKNOWN — NEEDS ARES TEST** | **UNKNOWN** |
| **Real N64 Hardware (TASBot / EverDrive / Full RDP Lag Sync)** | **PASS** *(console-verified on TASVideos)* | **UNKNOWN — NEEDS HARDWARE TEST** | **FAIL (EXPECTED)** *(Mario Cam in PUs)* | **FAIL (EXPECTED)** *(Mario Cam in `WDW/RR` PUs)* | **UNKNOWN — NEEDS HARDWARE TEST** | **UNKNOWN — NEEDS HARDWARE TEST** |

---

## 2. Detailed Technical Breakdown of SM64 Console Compatibility Rules

### 2.1 Camera Modes, Parallel Universes (PUs), and Real-N64 Crashes

**SM64 Decomp Semantics (`n64decomp/sm64`, `src/game/camera.h` & `src/game/camera.c`):**
- `sSelectionFlags` (`camera_selection_flags`, abbreviated `cf`) controls the pause-menu `R-CAM` toggle:
  - `CAM_MODE_MARIO_ACTIVE = 0x01` (bit 0): Mario Cam is currently active (transient inside a level; resets on level exit).
  - `CAM_MODE_LAKITU_WAS_ZOOMED_OUT = 0x02` (bit 1): Lakitu zoom state before switching.
  - `CAM_MODE_MARIO_SELECTED = 0x04` (bit 2): Pause-menu setting — **`cf & 4 == 4`** selects **Lakitu ↔ Mario**, whereas **`cf & 4 == 0`** selects **Lakitu ↔ Fixed**.
- `gCameraMovementFlags` (`CAM_MOVE_FIX_IN_PLACE = 0x0040`, `CAM_MOVE_ZOOMED_OUT = 0x0002`, etc.) locks or constrains Lakitu movement when `R_TRIG` is held in Fixed Cam mode.
- References:
  - [n64decomp/sm64 `camera.h` / `camera.c`](https://github.com/n64decomp/sm64)
  - [Super Mario Wiki — Parallel Universes & Fixed Camera Workaround](https://www.mariowiki.com/Glitch#Parallel_Universes)
  - [TASVideos 7310M Publication (SM64 120 Stars)](https://tasvideos.org/7310M)

**Why Mario Cam in PUs Crashes / Diverges on Real N64 Hardware:**
1. **Parallel Universes (`|x| > 32,767` or `|z| > 32,767`):** Mario's position is stored as IEEE-754 `f32`, while SM64's surface collision partition (`find_floor`, `find_ceil`, `find_wall_collisions`) casts coordinates to signed 16-bit integers (`(s16) x`, `(s16) z`), causing collision geometry to tile every `65,536` units.
2. **Camera tracking breakdown:** When Mario enters a PU, active camera tracking (especially Mario Cam `cf & 1 == 1` / `CAM_MODE_MARIO_ACTIVE`) runs look-at matrix construction (`mtxf_lookat` / `guLookAt`), camera-surface collision rays, and vector normalizations (`sqrtf`, inverse-length division) across extreme coordinate deltas. On real N64 VR4300 hardware, zero-length/degenerate look-at vectors, invalid float conversions, or out-of-range camera math raise unhandled FPU exceptions (`NaN` / division-by-zero / `Unimplemented Operation`) or trigger RDP/RSP hangs that crash real consoles while HLE emulators and WASM silently continue.
3. **Additional camera-specific console crashes:**
   - **VCutM Frame-1 Camera Turn:** Rotating the camera on the exact initialization frame of *Vanish Cap Under the Moat* causes a well-documented console crash analyzed by pannenkoek2012.
   - **PU Wall Bonks & Ground Quarter-Step Cancellations:** Head-on wall bonks or abnormal ground quarter-step cancellations inside PUs can trigger hardware crashes on real N64 even when emulators survive.
   - **Frustum & RDP Fill-Rate Coupling:** Even outside PUs, changing `cf & 4` alters camera yaw/zoom and rendered geometry, shifting real-N64 RDP/RSP lag frames.

**How `7310M` stays console-safe across all 330 PU frames:**
`7310M` explicitly opens the pause menu and toggles `R-CAM` from `MARIO (4)` to `FIXED (0)` three times (`15,203` total Fixed-Cam frames across `14` visits / `15` stars):
- **Window 1 (`V029`, `f39,476..42,241`):** `VCutM` (`23` PU frames, max `x = 787,840`) → `GROUNDS` (`28` PU frames, SBLJ/DDD) → switches back to `MARIO (4)` in `DDD` Area 2.
- **Window 2 (`V039..V044`, `f58,980..63,257`):** `HMC` (`124` PU frames, max `fvel = -4,297,142.5`, max `z = -846,489`) → switches back to `MARIO (4)` in `LLL` Area 2.
- **Window 3 (`V083..V089`, `f109,075..117,233`):** `WDW` (`103` PU frames, max `z = -919,810.0`, while `gCamera->pos` stays anchored on-map at `(-3,739, -3,739)`) → `RR` (`52` PU frames) → switches back to `MARIO (4)` in `RR` Area 1.

---

### 2.2 N64 Analog Stick Hardware Limits (OEM Octagonal Gate vs Joybus `int8` & TASBot)

**Hardware & Wire Protocol:**
- Over the N64 **Joybus** serial protocol (`OSContPad` command `0x01`), `stick_x` and `stick_y` are transmitted as **unclamped signed 8-bit integers (`s8` in `[-128, 127]`)** ([n64brew.dev Joybus Protocol](https://n64brew.dev/wiki/Joybus_Protocol), [N64 Squid Controller Reference](https://n64squid.com/homebrew/n64-sdk/textures-and-graphics/controller/)).
- A **physical OEM N64 controller's plastic octagonal gate** mechanically limits optical encoder travel to roughly **±80–85** along cardinal axes and **±68–70** on 45° diagonals (`|x| + |y| ≈ 136–140`), degrading further with mechanical bowl wear.
- **SM64's `adjust_analog_stick()` (`src/game/game_init.c`):**
  - Applies a deadzone `[-7, +7]` → `0.0f`.
  - Subtracts/adds `6` outside the deadzone (`|raw| >= 8`).
  - Computes `stickMag = sqrtf(stickX^2 + stickY^2)` and **clamps `stickMag` to `64.0f`**, scaling `(stickX, stickY)` proportionally. Thus, for standard Mario ground/air movement, any cardinal input `|raw| >= 70` already hits the `64.0f` ceiling.
- **CRITICAL EXCEPTION — Direct `rawStickX` / `rawStickY` Consumers:**
  SM64 bypasses `adjust_analog_stick()`'s `64.0f` clamp in several states where `rawStickX` / `rawStickY` (or unscaled stick deltas) are read directly:
  - `ACT_FLYING` (`0x10880899`, Wing Cap pitch/yaw rate)
  - `ACT_IN_CANNON` (`0x00001371`, cannon aim speed)
  - `ACT_HOLDING_BOWSER` (`0x00000391`) & `ACT_RELEASING_BOWSER` (`0x00000392`, Bowser spin acceleration)
  - `ACT_FIRST_PERSON` (`0x0C000220`, C-Up look speed) and file-select / pause menus.

**TASVideos & Console Verification Ruling (Empirically Confirmed on `7310M`):**
- Replay devices (TASBot, TASLink, N64Replay) speak native Joybus packets directly to an unmodified N64 console and transmit arbitrary `s8` values in `[-128, 127]` without violating protocol or hardware timing ([TASVideos Movie Rules](https://tasvideos.org/MovieRules), [TASVideos Console Verification Guide](https://tasvideos.org/ConsoleVerification/Guide)).
- **Empirical proof:** `7310M` itself sends `|axis| > 85` on **`30.86%`** of all frames (`39,755` frames), **`4,202`** frames with `-128`, **`30`** frames with `(-128, -128)`, **`33`** frames with `(±127, ±127)`, and **`max_axis = 128`** during `ACT_FLYING` (`1,715/3,256` frames `> 85`), `ACT_HOLDING_BOWSER` (`82/138` frames `> 85`), and `ACT_RELEASING_BOWSER` (`20/160` frames `> 85`).
- **Policy:** Full `int8 [-128, 127]` is **console-compatible for TASBot/TASVideos verification** (reported as `WARN / OEM-gate info`, with an optional `--strict-oem-stick` mode if ever building a human-controller-limited run).

---

### 2.3 Controller Protocol, Impossible Inputs & `.m64` Header / Boot-Poll Rules

1. **Joybus 16-bit Button Word (`>H` in `.m64`, `OSContPad.button`):**
   - Byte 0 (high byte): `0x8000` A, `0x4000` B, `0x2000` Z, `0x1000` START, `0x0800` D-Up, `0x0400` D-Down, `0x0200` D-Left, `0x0100` D-Right.
   - Byte 1 (low byte): `0x0080` **RST (Joybus reset bit)**, `0x0040` **Reserved**, `0x0020` L, `0x0010` R, `0x0008` C-Up, `0x0004` C-Down, `0x0002` C-Left, `0x0001` C-Right.
2. **Hard-Invalid / Hardware-Divergent Button States:**
   - **Opposing D-Pad (`D-Up + D-Down` = `0x0C00`, `D-Left + D-Right` = `0x0300`):** Physically impossible on an unmodified N64 rocker D-pad and banned by TASVideos Movie Rules unless platform-exempted.
   - **`L + R + START` (`0x1030`):** On real N64 controllers, pressing `L + R + Start` triggers the controller microcontroller's **analog-stick neutral origin reset**: the controller sets the **`RST` bit (`0x0080`)**, clears **`START` (`0x1000`) to `0`**, and re-zeroes `(stick_x, stick_y)` around the current physical position ([n64brew.dev Joybus Protocol](https://n64brew.dev/wiki/Joybus_Protocol)). An emulator that passes `L + R + START` verbatim diverges from real controller behavior.
   - **Reserved / `RST` Bits (`0x00C0`):** Must remain `0` on every frame.
   - **Unused SM64 Buttons (`D-Pad`, `L_TRIG`):** Retail SM64 ignores D-Pad and `L` in gameplay. All 5 audited movies inherit `2` `D-Up` frames (CCM long jump) and `16` `L_TRIG` frames from `7310M`; harmless on console, logged as informational.
3. **`.m64` Version 3 Header Specification ([Mupen64 `.m64` Format](https://tasvideos.org/EmulatorResources/Mupen/M64)):**
   - Signature `M64\x1a` (`0x00`), version `3` (`0x04`, inputs start at `0x400`), `fps = 60` for NTSC US/JP (`0x14`), `num_controllers = 1` (`0x15`), `input_samples == (filesize - 0x400) / 4` (`0x18`), `start_type = 2` (power-on, NOT `1` savestate; `0x1C`), `controller_flags = 0x00000001` (Port 1 present, no Controller Pak / Rumble Pak; `0x20`), ROM name `SUPER MARIO 64` (`0xC4`), CRC1 (`0xE4`), country code `0x0045` US / `0x004A` JP (`0xE8`).
   - **CRC1 Endianness Note:** Mupen64-rr (`7310M`) wrote raw big-endian ROM bytes `63 5a 2b ff` into `0xE4` (reads as `0xff2b5a63` little-endian), whereas Venturi's `archive.rs` / `venturi_lib/m64.py` writes `0x635a2bff` little-endian (`ff 2b 5a 63`). Both are recognized by `venturi_lib/m64.py`, though strict third-party Mupen64-rr loaders may warn on CRC mismatch.
4. **Boot-Poll Alignment (`+1f` Mupen64Plus Offset):**
   - Mupen64-rr, Ares (`vis_ares`), and real N64 consume input index `0` on the first game poll (`lead = 0`).
   - `libmupen64plus` performs **1 extra neutral controller poll during boot (`lead = 1`)**. Therefore, every published movie must distribute both the canonical Mupen64-rr `.m64` and its `+1f` neutral-boot `-mupen64plus.m64` twin (`0x18 += 1`, `0x0C += 2`, 4 zero bytes prepended at `0x400`).

---

### 2.4 Emulator vs Real N64 Hardware Accuracy

| Subsystem | WASM (`sm64-binds`) | `libmupen64plus` (`vi-score`, HLE RSP + Null GFX) | `vis_ares` (`ares` + paraLLEl-RDP) | Real NTSC N64 Hardware |
|---|---|---|---|---|
| **Game Logic / Physics / RNG** | Native compiled C (x86_64/WASM IEEE-754) | VR4300 dynarec / interpreter | Cycle-counted VR4300 + RSP | Silicon NEC VR4300 + RCP |
| **Main-CPU Lag Frames** | Not modeled (`0` lag) | Modeled (deterministic when `RandomizeInterrupt=False`) | Modeled (cycle-counted + RDRAM/RCP bus stalls) | Exact |
| **RSP Geometry / Audio Lag** | Not modeled | HLE (instantaneous) | LLE cycle-counted RSP | Exact |
| **RDP Fill-Rate / Overdraw Lag** | Not modeled | Not modeled (null GFX) | Not modeled (`SyncFull` fires immediately on parse) | Exact (water, fog, skyboxes, particles, transparent layers) |
| **VR4300 FPU Exceptions (`trunc.w.s` / denormals / NaN)** | **Swallowed** (x86 saturates/wraps) | Partially masked (varies by core) | Strict VR4300 FCSR & exception traps | **Hard crash / freeze** (SM64 has no FPU trap recovery) |
| **Boot Poll Lead** | `0f` | `+1f` neutral poll | `0f` | `0f` (hardware poll-driven via TASBot) |
| **EEPROM / RDRAM Power-On** | Clean zeroed memory | Fresh blank temp `HOME` (required!) | Fresh blank EEPROM | Blank 4Kbit EEPROM; cold-boot RDRAM |

**Key Hardware Divergence Mechanisms:**
1. **VI / Lag-Frame Desyncs:** SM64 runs at `30 fps` (`2 VIs/frame`), dropping to `20 fps` (`3 VIs`) or `15 fps` (`4 VIs`) under heavy CPU, RSP, or RDP load. On real N64, TASBot replays controller inputs on **SI controller polls** (not fixed wall-clock VIs), which automatically absorbs pure render lag *unless* VI timing changes audio/DMA interrupts, `osGetTime()`, or camera/lag-sensitive triggers. Even `libmupen64plus`'s `RandomizeInterrupt=True` default introduces `±1–8 VI` jitter in DDD (`V029/V030/V032`) unless disabled.
2. **VR4300 FPU `trunc.w.s` / `cvt.w.s` Unimplemented Operation Trap:**
   - On the NEC VR4300 (MIPS III COP1), converting a float to a 32-bit integer via `trunc.w.s` or `cvt.w.s` raises an **unmaskable Unimplemented Operation** exception whenever the source operand is **`NaN`**, **`±Inf`**, **denormal**, or **out of signed 32-bit range (`|x| >= 2^31 = 2,147,483,648`, i.e., `>= 32,768` PUs)** ([MIPS R4300i User's Manual / n64brew](https://hack64.net/docs/vr43xx/), [ares VR4300 FPU](https://github.com/ares-emulator/ares)).
   - Every `(s16)` cast in SM64 (`find_floor`, `find_ceil`, `find_wall_collisions`, angle conversions) compiles to `trunc.w.s` followed by `sll 16; sra 16`.
   - **120★ Headroom:** Max position across all 5 movies is **`919,810.3`** (`0.043%` of `2^31`, **`2,334×` safety margin**); max forward velocity is **`4,297,142.5`** (`0.20%` of `2^31`, **`500×` safety margin**); `0` NaNs/Infs.
   - **`BitFS 0×A` Risk Assessment (`11.81M` Bully → `48.8M` Mario PU speed):**
     - `48.8M` is **`2.27%` of `2^31`** (`~44×` below direct `trunc.w.s` coordinate overflow), so single-step `(s16)` floor/wall casts remain well below `2^31`.
     - **HOWEVER**, `BitFS 0×A` still carries **three real-N64 hazards** that WASM does not catch: (a) **Camera must remain Fixed (`cf = 0x0`)** with `R_TRIG` held whenever Mario leaves `[-32768, 32767]` (current BitFS exports already maintain `cf = 0x0`), (b) **Denormal float underflows** during long repeated exponential decay chains (`0.91×` ground friction / pyramid normal relaxation), and (c) **RSP 16.16 fixed-point `Mtx` overflow** or `mtxf_lookat` / object distance math when Mario or Bully 27 sits at `11.81M–48.8M`. Full `vis_ares` + real-N64 verification is mandatory once the BitFS 0×A chain closes from Frame 0.
   - **`PSS 0×A / 0.5×A` Risk Assessment:** All routes stay strictly in-bounds (`|x|, |z| < 8,192`, peak slide speeds `280–401 u/f`) — **zero PU or FPU overflow risk**.
3. **Power-On State, EEPROM, Cache (`osWritebackDCache`), and RNG Determinism:**
   - **Blank 4Kbit EEPROM:** Required for power-on verification; a pre-existing `.eep` file corrupts save-file star counts and title-screen menu state.
   - **RDRAM & `gRandomSeed16` / `gGlobalTimer`:** Retail SM64 initializes BSS and `gRandomSeed16` deterministically from cold boot without reading uninitialized RDRAM. `osWritebackDCache` cache-coherency traps apply to Arbitrary Code Execution (ACE) and custom DMA homebrew, not standard 120★ or 0×A gameplay replays.
4. **Known Console-Banned / Emulator-Only SM64 Tricks (None Used in `US Console-Safe`):**
   - Entering PUs with Mario Cam (`cf & 4 == 4` / `cf & 1 == 1`) or unfixed tracking camera.
   - PU wall bonks or abnormal ground quarter-step cancellations at PU speeds.
   - `VCutM` Frame-1 camera turn crash.
   - Relying on `trunc.w.s` `>= 2^31` saturation/wraparound or `NaN` survival on x86/WASM/Project64.
   - Savestate-start movies (`start_type = 1`), dirty EEPROMs, `+1f` boot-poll mismatch, or emulator-only HLE lag skips.

---

## 3. Empirical Audit of Our 5 `.m64` Replays vs `7310M`

All 5 files in `/workspaces/sm64-combined/sm64-viewer/frontend/public/replays/obrrt2/` were audited in single-process Python (`sm64-binds` WASM + binary `.m64` parser):

### 3.1 `.m64` Header Comparison

| Field | `7310M` (Ref) | `US Frames WR` | `US VI WR` | `US Console-Safe` | `JP 120★ Live WR` |
|---|---:|---:|---:|---:|---:|
| **Filename** | `us120-7310m-128808.m64` | `us-120star-wr-2026-12-16-128714-vi267101.m64` | `us-120star-wr-2026-12-16-128715-vi267094.m64` | `us-120star-console-safe-2026-12-20-128787-vi267187.m64` | `jp120-live-2026-12-13-129176-vi268096.m64` |
| **Version / Start Type** | `v3` / `2` (power-on) | `v3` / `2` (power-on) | `v3` / `2` (power-on) | `v3` / `2` (power-on) | `v3` / `2` (power-on) |
| **Inputs (`0x18`) / Trailing Bytes** | `128,808` / `0` | `128,714` / `0` | `128,715` / `0` | `128,787` / `0` | `129,176` / `0` |
| **Header VIs (`0x0C`)** | `267,917` *(recorded)* | `257,428` *(`2×N` placeholder)* | `257,430` *(`2×N` placeholder)* | `257,574` *(`2×N` placeholder)* | `258,352` *(`2×N` placeholder)* |
| **FPS (`0x14`)** | `60` | `60` | `60` | `60` | **`0` (WARN)** |
| **Controllers / Flags (`0x15`/`0x20`)** | `1` / `0x00000001` | `1` / `0x00000001` | `1` / `0x00000001` | `1` / `0x00000001` | `1` / `0x00000001` |
| **CRC1 (`0xE4`) / Country (`0xE8`)** | `0xff2b5a63` *(BE bytes)* / `0x0045` | `0x635a2bff` / `0x0045` | `0x635a2bff` / `0x0045` | `0x635a2bff` / `0x0045` | `0x4eaa3d0e` / `0x004a` |
| **Plugin Strings (`0x122..0x221`)** | `TAS * 1.4.0-5` | `TAS * 1.4.0-5` | `TAS * 1.4.0-5` | `TAS * 1.4.0-5` | **Empty `""` (WARN)** |
| **First Non-Empty Input** | `f117` (`START`) | `f117` (`START`) | `f117` (`START`) | `f117` (`START`) | `f117` (`START`) |

### 3.2 Controller Protocol & Button Validity

| Metric | `7310M` (Ref) | `US Frames WR` | `US VI WR` | `US Console-Safe` | `JP 120★ Live WR` |
|---|---:|---:|---:|---:|---:|
| **`D-Up + D-Down` (Impossible)** | **0** | **0** | **0** | **0** | **0** |
| **`D-Left + D-Right` (Impossible)** | **0** | **0** | **0** | **0** | **0** |
| **`L + R + START` (Origin Reset)** | **0** | **0** | **0** | **0** | **0** |
| **Reserved / `RST` Bits (`0x00C0`)** | **0** | **0** | **0** | **0** | **0** |
| **`START` Presses (Rising Edges)** | `1,264` | `1,242` | `1,242` | `1,252` | `1,257` |
| **`L_TRIG` Frames (Unused in SM64)** | `16` *(f1804..1811, 98366..98380)* | `16` *(f1804..1811, 98302..98316)* | `16` *(f1804..1811, 98302..98316)* | `16` *(f1804..1811, 98366..98380)* | `16` *(f1737..1744, 100262..100276)* |
| **`D-Pad` Frames (Unused in SM64)** | `2` (`D-Up` f8352–8353) | `2` (`D-Up` f8352–8353) | `2` (`D-Up` f8352–8353) | `2` (`D-Up` f8352–8353) | `2` (`D-Up` f8352–8353) |

### 3.3 Analog Stick Range & Direct `rawStick` Action Distribution

| Metric | `7310M` (Ref) | `US Frames WR` | `US VI WR` | `US Console-Safe` | `JP 120★ Live WR` |
|---|---:|---:|---:|---:|---:|
| **Non-Zero Stick Frames** | `75,818` (`58.86%`) | `75,738` (`58.84%`) | `75,739` (`58.84%`) | `75,661` (`58.75%`) | `75,426` (`58.39%`) |
| **`max(\|sx\|)` / `max(\|sy\|)` / `max(hypot)`** | `128` / `128` / `181.02` | `128` / `128` / `181.02` | `128` / `128` / `181.02` | `128` / `128` / `181.02` | `128` / `128` / `181.02` |
| **Frames `\|axis\| > 80`** | `44,505` (`34.55%`) | `45,076` (`35.02%`) | `45,047` (`35.00%`) | `44,247` (`34.36%`) | `45,604` (`35.30%`) |
| **Frames `\|axis\| > 85`** | `39,755` (`30.86%`) | `40,408` (`31.39%`) | `40,379` (`31.37%`) | `39,469` (`30.65%`) | `40,907` (`31.67%`) |
| **Frames `hypot > 85`** | `47,464` (`36.85%`) | `47,968` (`37.27%`) | `47,937` (`37.24%`) | `47,222` (`36.67%`) | `48,526` (`37.57%`) |
| **Outside OEM Octagon (`\|x\|,\|y\|<=85, \|x\|+\|y\|<=140`)** | `40,706` (`31.60%`) | `41,424` (`32.18%`) | `41,386` (`32.15%`) | `40,452` (`31.41%`) | `42,270` (`32.72%`) |
| **`(±127, ±127)` Corners / `(-128, -128)` / Any `-128`** | `33` / `30` / `4,202` | `42` / `34` / `4,108` | `43` / `34` / `4,117` | `37` / `30` / `4,211` | `42` / `30` / `3,868` |
| **`ACT_FLYING` `>85` / Total (max)** | `1,715 / 3,256` (`128`) | `1,498 / 3,232` (`128`) | `1,498 / 3,232` (`128`) | `1,498 / 3,232` (`128`) | `1,499 / 3,227` (`128`) |
| **`ACT_HOLDING_BOWSER` `>85` / Total (max)** | `82 / 138` (`128`) | `82 / 138` (`128`) | `82 / 138` (`128`) | `82 / 138` (`128`) | `82 / 138` (`128`) |
| **`ACT_RELEASING_BOWSER` `>85` / Total (max)** | `20 / 160` (`128`) | `20 / 160` (`128`) | `20 / 160` (`128`) | `20 / 160` (`128`) | `20 / 160` (`128`) |

### 3.4 Parallel Universes, Camera Mode (`cf & 4`, `cf & 1`, `R_TRIG`), and Float Bounds

| Metric | `7310M` (Ref) | `US Frames WR` | `US VI WR` | `US Console-Safe` | `JP 120★ Live WR` |
|---|---:|---:|---:|---:|---:|
| **Stars / Grand Star** | `120` / `f128,807` | `120` / `f128,713` | `120` / `f128,714` | `120` / `f128,786` | `120` / `f129,175` |
| **Fixed-Cam Windows (`cf & 4 == 0`)** | 3 (`VCutM→DDD`, `HMC→LLL`, `WDW→RR`) | **0 (NONE)** | **0 (NONE)** | 3 (exact `7310M` parity) | **2** (`VCutM→DDD`, `HMC→LLL`; **missing `WDW→RR`**) |
| **Total PU Frames (`\|x\| or \|z\| > 32,767`)** | `330` | `330` | `330` | `330` | `330` |
| **PU Breakdown by Level** | `VCutM:23, GROUNDS:28, HMC:124, WDW:103, RR:52` | Same (`330`) | Same (`330`) | Same (`330`) | Same (`330`) |
| **PU Frames with `cf & 4 == 0` (Fixed)** | **`330 / 330`** | **`0 / 330`** | **`0 / 330`** | **`330 / 330`** | **`175 / 330`** |
| **PU Frames with `cf & 4 == 4` (Mario Selected)** | **`0`** | **`330`** | **`330`** | **`0`** | **`155`** (`WDW:103, RR:52`) |
| **PU Frames with `cf & 1 == 1` (Mario Active)** | **`0`** | **`75`** (`cf=0x5`) | **`75`** (`cf=0x5`) | **`0`** | **`119`** (`cf=0x5:93, cf=0x7:26`) |
| **PU Frames Holding `R_TRIG`** | **`330 / 330`** | `206 / 330` | `206 / 330` | **`330 / 330`** | **`330 / 330`** *(activates `cf=0x5/0x7` in `WDW/RR`)* |
| **Max `\|pos\|` (x / y / z)** | `787,839.8` / `18,774.3` / `919,810.0` | `787,839.8` / `18,774.3` / `919,810.3` | `787,839.8` / `18,774.3` / `919,810.3` | `787,839.8` / `18,774.3` / `919,810.0` | `787,839.8` / `18,774.3` / `919,810.0` |
| **Max `\|fvel\|` / `\|vy\|`** | `4,297,142.5` / `336.2` | `4,297,142.5` / `336.2` | `4,297,142.5` / `336.2` | `4,297,142.5` / `336.2` | `4,297,142.5` / `336.2` |
| **`NaN` / `Inf` Frames** | **0** | **0** | **0** | **0** | **0** |
| **Verdict (`console-check`)** | **PASS** | **FAIL** *(Mario Cam in PUs)* | **FAIL** *(Mario Cam in PUs)* | **PASS** | **FAIL** *(Mario Cam in `WDW/RR` PUs)* |

---

## 4. Prioritized Action Plan

### P0 — Automated Console-Compatibility Checker (Implemented)
- Added [`venturi/tools/console_check.py`](../tools/console_check.py) and wired it into [`venturi/tools/venturi_cli.py`](../tools/venturi_cli.py) as:
  - `python3 tools/venturi_cli.py console-check <file.m64> [--rom jp|us] [--strict] [--strict-oem-stick] [--match-7310m] [--reference-7310m PATH] [--exact-windows] [--json]`
  - `python3 tools/venturi_cli.py verify <file.m64> --console-check [--strict-oem-stick] [--match-7310m]` (runs inline in `verify`'s single Frame-0 replay pass with zero double-replay overhead).
- Enforces: header integrity (`M64\x1a`, `v3`, `start_type=2`, `nctrl=1`, `cflags=0x1`, exact length, `fps=60` warning, boot-poll twin check), protocol validity (`U+D`, `L+R`, `L+R+START`, reserved `0x00C0`), analog-stick distribution & direct `rawStick` telemetry, PU Fixed-Cam safety (`cf & 4 == 0`, `cf & 1 == 0`, `R_TRIG` in PUs), VR4300 FPU safety (`NaN`/`Inf`, `2^31` `trunc.w.s` hard fail, `1e7` extreme-speed warning), and optional `fixed_cam_audit.py` parity against `7310M`.

### P1 — Fix `JP 120★ Live WR` Console Compatibility (High Impact)
1. **Restore Fixed-Cam Window 3 (`WDW→RR`)** in `jp120-live-2026-12-13-129176-vi268096.m64` (using `venturi_cli.py m64 convert-cam -- --inject-pause-toggle ...` before `WDW` PU entry and restoring `cf = 0x4` in `RR`, matching `7310M`'s Window 3 so all `330/330` PU frames run with `cf = 0x0` and `R_TRIG` held).
2. **Fix `fps = 0` header bug** in `venturi/tools/venturi_lib/m64.py:build_header()` (`hdr[0x14] = 60` for NTSC JP/US) and preserve valid template plugin metadata so JP exports pass `--strict` header checks without warnings.

### P2 — Cycle-Accurate Ares (`vis_ares` + paraLLEl-RDP) Screening
- Run our locally built `/home/vscode/.cache/venturi_vis_ares/vis_ares` (`venturi_cli.py vi score --backend ares-gpu`) on `US Console-Safe`, `7310M`, and the fixed `JP 120★` candidate to validate:
  - Zero VR4300 FPU `Unimplemented Operation` / `Invalid Operation` traps across all 330 PU frames and all 120 stars.
  - Exact 0-lead boot synchronization (`DEFAULT_LEAD["ares"] == 0`).
  - Cycle-accurate VR4300 + RSP VI deltas (and later, `BitFS 0×A` at `11.81M–48.8M u/f` once Frame-0 complete).

### P3 — Real NTSC N64 Hardware Verification
- Replay `US Console-Safe` (and the fixed `JP 120★ Console-Safe` track) on an unmodified NTSC Nintendo 64 console via TASBot / N64Replay + EverDrive-64 X7 / N64Drive with a fresh blank 4Kbit EEPROM to measure true RDP fill-rate VIs and achieve full hardware console verification.

---

## 5. References & Citations

1. **TASVideos 7310M — *Super Mario 64* "120 Stars" (US):** https://tasvideos.org/7310M
2. **TASVideos Movie Rules (N64 & Impossible Inputs):** https://tasvideos.org/MovieRules
3. **TASVideos Console Verification Guide:** https://tasvideos.org/ConsoleVerification/Guide
4. **Mupen64 `.m64` v3 File Format Specification:** https://tasvideos.org/EmulatorResources/Mupen/M64
5. **n64decomp/sm64 (`camera.h`, `camera.c`, `game_init.c` `adjust_analog_stick`, `mario_actions_cutscene.c`):** https://github.com/n64decomp/sm64
6. **n64brew Wiki — Joybus Protocol (`OSContPad`, `L+R+Start` & `RST` bit):** https://n64brew.dev/wiki/Joybus_Protocol
7. **NEC VR4300 / R4300i CPU & FPU Architecture (`trunc.w.s` / `cvt.w.s` Unimplemented Operation):** https://hack64.net/docs/vr43xx/
8. **ares Multi-System Emulator (Cycle-Accurate N64 VR4300/RSP/paraLLEl-RDP):** https://github.com/ares-emulator/ares
9. **Super Mario Wiki — Parallel Universes & Console Fixed-Camera Workaround:** https://www.mariowiki.com/Glitch#Parallel_Universes
10. **Local Verification Artifacts:**
    - [`venturi/tools/fixed_cam_audit.py`](../tools/fixed_cam_audit.py)
    - [`venturi/tools/vi_scorer.py`](../tools/vi_scorer.py)
    - [`venturi/tools/convert_camera_mode.py`](../tools/convert_camera_mode.py)
    - `/tmp/w6_out/astra_us_console_safe/fixed_cam_audit.json`
