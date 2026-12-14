# ABC Trials 0xA — Trials 25–35 Closed (`Ascent24 Y=10,177 -> Ascent36 Y=13,201`)

**Branch:** `neon/abc-trials-t25` (branched off `master` `4036fe1`)  
**Starting Seed:** `neon_continuous_t24b_0xa.m64` (`17,627` inputs, `Y = 10,177.0`, `hp = 640`, `0` A-presses)  
**Progress:** **12 new milestones closed** (`Ascent25 -> Ascent36`, `Y = 10,177.0 -> 13,201.0`, `+3,024.0u` vertical gain in `+1,575` frames)  
**Hard Constraints Verified:** `0` A-presses, ZERO RAM edits, ZERO reference inputs, ZERO damage (`hp = 640`), fresh-EEPROM real-N64 `libmupen64plus` + `sm64_headless_abc_trials.wasm` bit-for-bit parity (`first_differences: {}`).

---

## 1. Dual-Verified Frame-0 Checkpoints

| Checkpoint | File | Inputs | 0xA | Max Y | Trial Reached | End Pos (`X, Y, Z`) | End Action & HP | Real N64 Parity (`libmupen64plus`) | SHA-256 |
|---|---|---:|---:|---:|---:|---|---|---|---|
| **Ascent24 (T24B Base)** | `neon_continuous_t24b_0xa.m64` | 17,627 | `0` | `10,177.0` | `24` | `(-3341.277, 10177.000, -6734.331)` | `0xc400201`, `hp=640` | **PASS `17,627/17,627`** (`diffs={}`) | `2bc0312f902a1e59973201b791aa7e76381068aadf6538e974a42b9f669f6858` |
| **Ascent27 (T25–T26)** | `neon_continuous_t25_0xa.m64` | 18,109 (`+482f`) | `0` | `10,777.0` | `27` | `(-344.178, 10777.000, -6979.288)` | `0xc00023d`, `hp=640` | **PASS `18,109/18,109`** (`diffs={}`) | `476d727608abb0b4c15d91a098b292c5a65fc92fff80ea615ad021b5ed6463f1` |
| **Ascent31 (T27–T30)** | `neon_continuous_t30_0xa.m64` | 18,604 (`+495f`) | `0` | `12,283.0` | `31` | `(1671.993, 12283.000, -7205.561)` | `0xc000232`, `hp=640` | **PASS `18,604/18,604`** (`diffs={}`) | `79ea754262b618b92ee95c7dfb22d08f4aded8dd84e66793a5522d7cdf19a5df` |
| **Ascent36 (T31–T35)** | `neon_continuous_t35_0xa.m64` | **19,202** (`+598f`) | **`0`** | **`13,201.0`** | **`36`** | **`(6803.440, 13201.000, -5190.623)`** | **`0x443`, `hp=640`** | **PASS `19,202/19,202`** (`diffs={}`) | `f40a811b60db7e09c8db1751da371f60566382c67cf6062c9d605202b4151c14` |

> All three checkpoints are exported byte-identically to both:
> - `/workspaces/sm64-combined/sm64-AI-binds/venturi/runs/abc_trials/neon_continuous_t{25,30,35}_0xa.m64`
> - `/workspaces/sm64-combined/sm64-AI-binds/venturi/runs/ds_swarm/shared_notes/neon_continuous_t{25,30,35}_0xa.m64`
>
> Furthest M64 v3 header (`neon_continuous_t35_0xa.m64`): `77,832` bytes, `0x18 = 19,202`, `0x0C = 38,404`, `CRC1 = 0xb84f4ffd`, `ROM = 'SM64 THE ABC TRIALS'`, `a_presses = 0`.

### Milestone Crossings in `neon_continuous_t35_0xa.m64` (Real N64 Mupen64Plus Polls)

| Milestone | Object / Deck | Mupen Poll | Pos (`X, Y, Z`) |
|---|---|---:|---|
| **Ascent25** | `bhvTTCMovingBar` `s104` | `18,014` | `(-1992.4, 10327.0, -6906.3)` |
| **Ascent26** | `bhvTTCMovingBar` `s103` | `18,037` | `(-1636.8, 10477.0, -6896.7)` |
| **Ascent27** | Flat deck (`Y=10,777.0`) via `s102` | `18,080` | `(-933.1, 10777.0, -6983.9)` |
| **Ascent28** | `bhvTTCRotatingSolid` `s101` | `18,277` | `(871.4, 11319.3, -6122.0)` |
| **Ascent29** | `bhvTTCRotatingSolid` `s100` | `18,422` | `(891.2, 11716.4, -7329.3)` |
| **Ascent30** | `bhvTTCRotatingSolid` `s99` | `18,580` | `(1423.8, 12073.7, -7201.3)` |
| **Ascent31** | Flat deck (`Y=12,283.0`) | `18,595` | `(1672.0, 12283.0, -7205.6)` |
| **Ascent32** | Flat deck (`Y=12,533.0`) via `s98` | `18,850` | `(5975.0, 12533.0, -7041.3)` |
| **Ascent33** | `bhvTTCCog` `s97` (`Y=12,739.0`) | `19,035` | `(6750.5, 12739.0, -6494.7)` |
| **Ascent34** | `bhvTTCCog` `s96` (`Y=12,893.0`) | `19,087` | `(6532.2, 12893.0, -5966.8)` |
| **Ascent35** | `bhvTTCCog` `s95` (`Y=13,047.0`) | `19,134` | `(6869.5, 13047.0, -5732.1)` |
| **Ascent36** | Flat deck (`Y=13,201.0`) | `19,191` | `(6754.2, 13201.0, -5497.3)` |

---

## 2. Exact SM64 Mechanics Used

### Trials 25–26 (`venturi/tools/abc_t25_solve.py`): `bhvTTCMovingBar` Staircase (`+600u`)
1. **Air-Braked Dive + Rollout onto `s104` (`Y=10,327`):** Clears `lowerWall` (`Y + 30 > 10,327` at apex `10,305`) during `s104`'s `act==2` extension window.
2. **1-Frame Moving-Edge Freefall Air-Dive Recapture (0 pauses):** Stepping off a moving bar's south edge (`Z_front = oPosZ + 10`) right as the bar accelerates south (`dZ >= +14 u/f`) enters `ACT_FREEFALL (vel[1] == 0)`; pressing `B` air-dives (`vel[1]: 0 -> -4`) and the southward-moving bar catches Mario on the very next frame in `ACT_DIVE_SLIDE` with zero runway required.
3. **North-Curved Dive-Slide + Rollout Chain:** Chains cleanly across `s104 (10,327) -> s103 (10,477) -> s102 (10,627) -> Ascent27 (10,777.0)` (`+150u` per step).

### Trials 27–30 (`venturi/tools/abc_t30_solve.py`): `bhvTTCRotatingSolid` Gauntlet (`+1,506u`)
1. **Diagonal NE Dive + Rollout onto `s101` (`Y=11,316`):** Bypasses `s101`'s vertical `X=531` west wall and snaps onto its rising south tilted face (`+78u` `find_floor` snap at `r101=2400`).
2. **Side-Edge Freefall Air-Dive Recapture + 1-Frame Pause-Buffered Rollout (`s101 -> s100 -> s99`):** Grazing off `s101`'s east edge (`X=930.2`) into `ACT_FREEFALL`, pressing `B|START` with full inward stick (`-X`) recaptures `s101` in `ACT_DIVE_SLIDE` (`fv=44.7`); releasing `B` while paused unlocks a frame-0 rollout snapping onto `s100`'s rising south face (`Y=11,367 -> 11,715`), then repeats along `s100`'s south edge to ledge-climb onto `s99 (Y=12,062)`.
3. **Crest Sprint + Air-Braked Rollout onto `Ascent31` (`Y=12,283`):** Orbiting `s99` to `fv=32` and sprinting east onto its rotating crest (`Y=12,127.5`) enables a 1-frame uphill dive-slide + pause-buffered air-braked rollout (`peak Y=12,263.6`, `Y+30 > 12,283`) landing directly on `Ascent31`.

### Trials 31–35 (`venturi/tools/abc_t35_solve.py`): Pendulum Squish-Cancel + TTC Cog Seam & Rotating Recaptures (`+918u`)
1. **Trial 31 — `bhvTTCPendulum` `s98` Midair Squish-Cancel (`Ascent31 -> Ascent32`, `+250u`):**
   `update_mario_geometry_inputs` (`mario.c:1354`) sets `INPUT_SQUISHED` whenever dynamic `0.0f <= ceilHeight - floorHeight <= 150.0f`. Flying over `s98` in `ACT_FORWARD_ROLLOUT` at `Y=12,409` on the rising swing (`roll=-1534`) triggers `INPUT_SQUISHED` in midair (`mario_actions_airborne.c:2098`) -> `act_squished` (`mario_actions_cutscene.c:1590`) instantly un-squishes to `ACT_IDLE (0xc400201)` preserving `fv=47.3, yaw=16384` -> next frame `INPUT_OFF_FLOOR -> ACT_FREEFALL` at `Y=12,409` -> grabs `Ascent32` ledge (`Y=12,533`) 2 frames later -> 0xA slow climb (`0x54c`/`0x54d`), `hp=640`.
2. **Trial 32 — `bhvTTCCog` `s97` `+206u` SE Integer-Truncation Vertex Seam (`Ascent32 -> Ascent33`):**
   `Ascent32 (12,533) -> s97 (12,739)` is an exact `+206u` snap (`12,533 + 128 rollout = 12,661.0`, `+78.0 find_floor = 12,739.0`) where `lowerWall` (`y+30 = 12,691`, radius `50u`) blocks the entire hexagon perimeter except a `1u x 1u` float-vs-truncation seam `(Vx, Vx+1) x (Vz-1, Vz)` at the SE vertex (where NE face is `X_PROJ` `z >= Vz` and SW face is `Z_PROJ` `x <= Vx`). Float `find_wall` at `(6750.49, -6494.65)` misses both walls while integer-truncated `find_floor` `(6750, -6494)` hits the floor vertex, snapping `+78u` cleanly onto `s97 (Y=12,739.0)` on quarter-step 4 of rollout peak frame 8.
3. **Trials 33–35 — Live-Tracking Rotating Hexagon Edge Recaptures (`s97 -> s96 -> s95 -> Ascent36`, `+154u` each):**
   `+154u` clears `lowerWall` cleanly on rollout peak frames 6–8 (`+126..128 + 30 > 154`). Computing the live outward/inward normal of the rotating hexagon edge each frame (`s97` `dyaw=-100`, `s96` `dyaw=+250`, `s95`) executes a side-edge `ACT_FREEFALL -> B|START` inward air-dive recapture + clean unpause + `B` rollout across all three cogs onto `Ascent36 (Y=13,201.0)`, `hp=640`.

---

## 3. Next Frontier Inspected (Trial 36+)

- **`Ascent36`:** Flat deck `Y=13,201`, `X=[6065, 7465]`, `Z=[-5499, -3899]`.
- **`s94` (`bhvWoodenPost`):** `(6765, 13201, -4699)`, `scale=0.5`, top `Y=13,406` (`+205u`), radius `~48u`, `col=0x157a60`.
- **`Ascent37`:** Flat deck `Y=13,448` (`+247u` above `Ascent36`, `120u` north gap across `Z=-3899..-3779`), `X=[6065, 7465]`, `Z=[-3779, -2379]`.
- **`Ascent38`:** Flat deck `Y=13,656` (`+208u` vertical step at `Z=-2379`), `X=[6065, 7465]`, `Z=[-2379, -779]`, leading to `s93` (`bhvSeesawPlatform` at `(6765, 13760, -423)`) -> `Y=14,720` / `s92` MIPS `(6765, 14690, 635)`.

---

## 4. Reproduction & Verification Commands

```bash
P=/workspaces/sm64-combined/sm64-binds/python/.venv/bin/python
S=/home/vscode/.gemini/antigravity-cli/brain/cf4ff078-33d9-486a-be6c-3151a16569a2/scratch/abc_trials
W=/workspaces/sm64-combined/sm64-AI-binds/venturi/runs/abc_trials/sm64_headless_abc_trials.wasm
M=/workspaces/sm64-combined/sm64-AI-binds/venturi/runs/abc_trials/neon_continuous_t35_0xa.m64

# 1. Reproduce full chain T24B -> T25 -> T30 -> T35 (byte-identical SHA-256 f40a811b...)
"$P" venturi/tools/abc_t25_solve.py
"$P" venturi/tools/abc_t30_solve.py
"$P" venturi/tools/abc_t35_solve.py

# 2. Fresh-EEPROM real-N64 libmupen64plus + WASM bit-for-bit parity check (19,202/19,202 PASS)
D=$(mktemp -d)
"$P" venturi/tools/abc_trials_verify.py "$M" --rom "$S/abc_trials.z64" --trace "$D/t35.bin"
"$P" venturi/tools/abc_trials_parity.py "$W" "$M" "$D/t35.bin"
rm -rf "$D"
```
