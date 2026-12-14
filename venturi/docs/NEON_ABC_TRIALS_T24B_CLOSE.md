# ABC Trials 0xA — Trial 24B Closed (`Ascent23 South Y=9,577 -> Ascent24 Y=10,177`)

**Branch:** `neon/abc-trials-t24b-moneybag-close`  
**Starting Seed:** `neon_continuous_t24a_0xa.m64` (`12,636` inputs, `Y = 9,577`, `hp = 640`, `0` A-presses)  
**Hard Constraints Verified:** `0` A-presses, ZERO RAM edits, ZERO reference inputs, ZERO damage (`hp = 640`), fresh-EEPROM real-N64 `libmupen64plus` + WASM bit-for-bit parity (`first_differences: {}`).

---

## 1. Dual-Verified Frame-0 Milestone

| Milestone | File | Inputs | 0xA | Max Y | End Pos (`X, Y, Z`) | End Action & HP | Real N64 Parity (`libmupen64plus`) | SHA-256 |
|---|---|---:|---:|---:|---|---|---|---|
| **Ascent23 South (T24A)** | `neon_continuous_t24a_0xa.m64` | 12,636 | `0` | `9,577.0` | `(-6142.98, 9577.0, -5679.28)` | `0xc400201`, `hp=640` | **PASS `12,636/12,636`** (`diffs={}`) | `5e68adeb2866ffac2a03c0a929e0dc043b9bb07bfc7a724377a82b263487c688` |
| **Ascent24 (T24B)** | `neon_continuous_t24b_0xa.m64` | **17,627** (`+4,991f`) | **`0`** | **`10,177.0`** | **`(-3341.277, 10177.000, -6734.331)`** | **`0xc400201`, `hp=640`** | **PASS `17,627/17,627`** (`diffs={}`) | `2bc0312f902a1e59973201b791aa7e76381068aadf6538e974a42b9f669f6858` |

> Exported byte-identically to:
> - `/workspaces/sm64-combined/sm64-AI-binds/venturi/runs/ds_swarm/shared_notes/neon_continuous_t24b_0xa.m64`
> - `/workspaces/sm64-combined/sm64-AI-binds/venturi/runs/abc_trials/neon_continuous_t24b_0xa.m64`
> - M64 v3 header verified: `71,532` bytes, `0x18 = 17,627`, `0x0C = 35,254`, `CRC1 = 0xb84f4ffd`, `ROM = 'SM64 THE ABC TRIALS'`, `a_presses = 0`.
> - First grounded `Ascent24` arrival: input `17,598` (Mupen64Plus poll `17,600`) at `(-3541.612, 10177.000, -6719.071)` in `ACT_FREEFALL_LAND_STOP (0xc000232)`, settling grounded in `ACT_IDLE (0xc400201)` dead-center (`Z = -6,734.33`, `> 1,100u` clear of both corner poison 1-Ups `110`/`111`).

---

## 2. Exact SM64 Mechanics Used (`venturi/tools/abc_t24b_solve.py`)

1. **1-Frame Euclidean Moneybag Cloning (`moneybag.inc.c:151-164`, `+4,515f`, `0` damage):**
   Oscillating across the `d3(Mario, home) = 800u` boundary on the exact frame a returning `bhvMoneybag` (`act == 3`) enters `d3(mb, home) < 100u` duplicates the Moneybag (`1 -> 11` total, `6` on-deck clustered along `X = [-4052, -3863]`).
2. **Exact Wall Clearance at `X = -3,544` (`mario_step.c:408`):**
   In `ACT_FORWARD_ROLLOUT`, `lowerWall` checks `Y + 30.0f > 10,177.0` (`Y >= 10,147.1`). A single `bounce_off_object(30.0f)` peaks at `Y_mb + 188.0`, requiring a final bounce at `Y_mb >= 9,960.0` within eastern-hitbox + horizontal flight reach of `X = -3,544` (Note: earlier `10,065` poke readings were from `ACT_FORWARD_ROLLOUT actionState == 0`, which adds `+128u` via `vel[1] = 30.0f` on frame 0).
3. **`animFrame == 5` Moneybag Double-Jump (`moneybag.inc.c:56-62`, `0` damage):**
   `moneybag_jump()` caches `animFrame` **before** `cur_obj_init_animation(1)` resets it to `0`. Waking a returning Moneybag (`act == 3, js in {4, 5}`) across `d3(Mario, home) < 800u` when `animFrame == 4` fires `oVelY = 40.0f` on frame 0 and a second `oVelY = 40.0f` 5 frames later in midair, reaching **`Y = 10,001.0`** (`+424u` above `9,577`).
4. **Rollout-Before-Wake Stagger & 3-Bounce Rollout Staircase (`f17,566 -> f17,598`):**
   Because a 3-bounce rollout chain needs `>= 23f` (`fa >= 7, dt_a >= 8, dt_b >= 8` for `INT_HIT_FROM_ABOVE` `m->vel[1] < 0`) while a double-jump peaks `19..22f` after wake, Mario backs up (`bf=36`), smooth-U-turns (`10f`, preserving `ACT_WALKING`), dives (`df=12`), and enters `ACT_FORWARD_ROLLOUT` at `f17,566` (`X = -4,559.33`) before crossing `< 800u` for the eastern double-jumper:
   - **`f17,566` (Rollout):** `(-4559.33, 9607.0, -6137.34)`
   - **`f17,575` (Bounce #1 — `slot106` at `Y = 9,679`):** `(-4201.24, 9769.0, -6367.77)` -> peaks `9,867`
   - **`f17,583` (Bounce #2 — `slot228` at `Y = 9,819`):** `(-3943.80, 9909.0, -6492.40)` -> peaks `10,007`
   - **`f17,591` (Bounce #3 — `slot124` double-jumping at `Y = 9,975`, `X = -3,778`):** `(-3755.91, 10065.0, -6643.61)` -> clears `X = -3,544` at `Y >= 10,147.1`
   - **`f17,598` (Grounded on `Ascent24`):** `(-3541.612, 10177.000, -6719.071)`, `ACT_FREEFALL_LAND_STOP` -> walks east to `(-3341.277, 10177.000, -6734.331)` `ACT_IDLE (0xc400201)`.

---

## 3. Reproduction & Verification Commands

```bash
P=/workspaces/sm64-combined/sm64-binds/python/.venv/bin/python
S=/home/vscode/.gemini/antigravity-cli/brain/cf4ff078-33d9-486a-be6c-3151a16569a2/scratch/abc_trials
M=/workspaces/sm64-combined/sm64-AI-binds/venturi/runs/ds_swarm/shared_notes/neon_continuous_t24b_0xa.m64
W=/workspaces/sm64-combined/sm64-AI-binds/venturi/runs/abc_trials/sm64_headless_abc_trials.wasm

# 1. Reproduce neon_continuous_t24b_0xa.m64 (~33s, byte-identical SHA-256 2bc0312f...)
"$P" venturi/tools/abc_t24b_solve.py

# 2. Fresh-EEPROM real-N64 libmupen64plus + WASM bit-for-bit parity check (17,627/17,627 PASS)
D=$(mktemp -d)
"$P" venturi/tools/abc_trials_verify.py "$M" --rom "$S/abc_trials.z64" --trace "$D/t24b.bin"
"$P" venturi/tools/abc_trials_parity.py "$W" "$M" "$D/t24b.bin"
rm -rf "$D"
```
