# ABC Trials 0xA Autonomous Archive Exporter & Real-N64 Verifier (`v5` Audit)

## 1. Summary & Ground-Truth Discovery

We built **`venturi/tools/abc_trials_export_verify.py`** (CLI + Python library) and **`venturi/tools/test_abc_trials_export_verify.py`** to inspect any `atlas_search` ABC Trials `run/` archive (`cells.jsonl` + `tree.bin` + `objectives.json`/`schema.json`), rank candidate cells against the 64 exact spatial milestones in `venturi/engine/atlases/abc_trials_0xa.json`, enforce **0 A-presses**, export a canonical power-on single-controller M64 v3 movie, and dual-verify bit-for-bit parity on **both** `sm64_headless_abc_trials.wasm` and **real `abc_trials.z64` inside `libmupen64plus`** (fresh blank EEPROM, zero RAM edits).

Running the verifier live on the read-only autonomous `abc_trials_0xa_v5/run` archive (`47,884` cells, `180,343` tree nodes, run from Frame 0 with zero guide and `--forbid-buttons 0x8000`) established two critical facts:

1. **Autonomous Frame-0 → `Ascent04` (`Y >= 980`, `max_y = 1,108.0`) 0xA Solution Verified Bit-for-Bit on Real N64:**
   - The exported deepest cell (`cell=23800`, `node=160725`, `280` inputs) passes **`280/280` exact float32 XYZ + action + RNG + global timer + yaw + level + stars + holding** parity between `sm64_headless_abc_trials.wasm` and real `abc_trials.z64` in `libmupen64plus`, with **0 A-presses**, **0 RAM edits**, and a **fresh blank EEPROM**.
   - Every reached spatial milestone beats Jongyon's 0xA reference TAS by **66–78 frames** without any guide movie.
2. **Caught a False-Positive `Ascent05` Lens Trigger (`Ascent05:302` in `search.log`):**
   - `search.log` reported `Ascent05:302` (`20c/1v`), which appeared to reach `Ascent05` (`Y >= 1,186`) `-162f` ahead of Jongyon.
   - Exact archive decoding and replay proved **zero cells in `v5` reached `Y >= 1,186`** (global archive `max_qy = 8`, upper bin bound `< 1,152`; true `max_y = 1,108.0`).
   - Instead, `cell=31928`/`37943` (`f302`, verified `302/302` on real N64) dove off the `Y = 980, Z = 2100` cliff edge and grazed the 850-unit 3D sphere of the `Ascent05` **lens** (`center = [-7800, 1186, 738], radius = 850`) while **falling into the void at `(-7674.3, 896.0, 1513.4)` (`vy = -36.0`, `ACT_DIVE = 0x188088a`, distance `837u <= 850u`)**.
   - `abc_trials_export_verify.py` now detects and warns on this automatically (`Archive lens Ascent05 fired ... but NO evaluated cell reached the true spatial milestone Ascent05 (min_y=1186)`).

---

## 2. Live Verification Results (`runs/abc_trials_0xa_v5/run`)

### Primary Export (Deepest 0xA Cell)

- **Archive (read-only):** `/workspaces/sm64-combined/sm64-AI-binds/venturi/runs/abc_trials_0xa_v5/run`
- **Exported `.m64`:** `/home/vscode/.gemini/antigravity-cli/brain/cf4ff078-33d9-486a-be6c-3151a16569a2/scratch/abc_trials/venturi_autonomous_v5_ascent05_0xa.m64`
- **SHA-256:** `272304e31502d75d0a9572feafb0b66de1a67399c9bad1cdd9dd981f768f9d54`
- **Cell / Node / Length:** `cell=23800`, `node=160725`, `280` inputs (`M64 v3`, power-on, 1 controller, CRC1 `0xB84F4FFD`, `0` A-presses)
- **WASM vs Real N64 `libmupen64plus` Parity:** **PASS — `280/280` exact float32 XYZ + action + RNG + GT + yaw + level + stars + holding** (`0` differences; also independently confirmed by `tools/abc_trials_verify.py`)
- **End State (`f280`, Mupen poll `281`):** `L9A1`, `pos=(-7303.712, 1108.000, 2466.999)`, `vel=(-19.55, -2.00, -39.62)`, `fv=44.05`, `yaw=-28800`, `action=0x10008a6` (`ACT_FORWARD_ROLLOUT`), `rng=0x1e2d`, `gt=281`

### Milestone Progress vs Jongyon (0xA)

Poll alignment follows `ASTRA_ABC_TRIALS_PORT.md`: poll `0` is neutral Mupen64Plus boot, poll `1` supplies input `0`, and poll `frame + 1` observes state after `frame` inputs consumed.

| Milestone | Min Y | Our Frame | Our Poll | Jongyon Poll | Delta | Crossing XYZ | Action | fv |
|---|---:|---:|---:|---:|---:|---|---|---:|
| `Ascent01` | 0 | 21 | 22 | 22 | **+0f** | `(-7000.00, -0.00, 7750.00)` | `0xc400201` | 0.00 |
| `Ascent02` | 225 | 64 | 65 | 143 | **-78f** | `(-7051.79, 236.00, 7302.80)` | `0x10008a6` | 48.19 |
| `Ascent03` | 381 | 109 | 110 | 188 | **-78f** | `(-7053.99, 381.00, 5299.58)` | `0xc000232` | 50.98 |
| `Ascent04` | 980 | 191 | 192 | 267 | **-75f** | `(-6491.89, 980.00, 3690.00)` | `0x800034b` | 40.01 |

### Additional Verified `v5` Archive Highlights (All 0xA, All 100% Real-N64 Verified)

| Category | Cell | Node | Inputs | True Milestone | Max Y | End Pos | Action | Grounded | N64 Parity |
|---|---:|---:|---:|---|---:|---|---|---|---|
| `deepest` (exported) | `23800` | `160725` | 280 | `Ascent04` | `1108.00` | `(-7303.7, 1108.0, 2467.0)` | `0x10008a6` | `False` | `280/280` exact |
| `fastest_milestone` | `22804` | `117109` | 191 | `Ascent04` | `980.00` | `(-6491.9, 980.0, 3690.0)` | `0x800034b` | `False` (ledge) | prefix of 280 |
| `best_grounded_seed` | `23829` | `105935` | 200 | `Ascent04` | `980.00` | `(-6216.1, 980.0, 3700.1)` | `0xc000232` | **`True`** | `200/200` exact |
| `highest_ascent_lens` | `31928` | `175668` | 302 | `Ascent04` | `1108.00` | `(-7674.3, 896.0, 1513.4)` | `0x188088a` | `False` (void) | `302/302` exact |

Note: `cell=23829` (`--select grounded`, `f200`, `-66f` vs Jongyon) lands cleanly on the Trial 4 `Y = 980` slab (`ACT_FREEFALL_LAND_STOP`, zero 38-frame ledge-climb delay) and is the cleanest `--seed` prefix for continuing past Trial 4.

---

## 3. Why `v5` Stopped Before `Ascent05` & How to Bridge `Ascent04 → Ascent05 → Ascent06` (`Y = 980 → 1,186 → 2,578`)

Inspecting the decoded terrain mesh (`abc_trials_extract.py`) alongside Jongyon's polls `267..788` explains both why `v5` stalled and the exact coordinates/maneuvers required through `Ascent06`:

1. **Trial 4 Near Slab → Far Strip (`854u` gap at `Y = 980`):**
   - **Geometry:** Near slab `X ∈ [-7800, -6200], Z ∈ [2100, 3700], Y = 980`; empty void `Z ∈ [1246, 2100]`; narrow `122u`-deep far strip `X ∈ [-7800, -6200], Z ∈ [1124, 1246], Y = 980`.
   - **Why `v5` missed:** `v5`'s `cell=23800` performed its dive-rollout too early (`Z = 2794 → 2144`, peaking at `Y = 1,108`), landed right before the cliff, and then did a plain `ACT_DIVE` (`vy = 16`, not rollout `vy = 26`) off `Z = 2100`, falling short at `Z = 1513, Y = 896`. Meanwhile, `Ascent04`'s lens (`center = [-6250, 980, 3701], radius = 850`) ends at `Z = 2851`, leaving a `750u` unguided gap to `Z = 2100`, while `Ascent05`'s 850u sphere falsely rewarded diving into the void at `Z = 1513`.
   - **Required maneuver:** Build `fv >= 49.8` running `-Z` along `Y = 980`, initiate `ACT_DIVE_SLIDE → ACT_FORWARD_ROLLOUT` (`vy = 26`) right at the **`Z = 2100`** edge (Jongyon launches at `(-6289.6, 980, 2100.2)`, `fv = 49.8`, landing cleanly at `(-6289.6, 980, 1246.3)` 17 frames later).
2. **Trial 4 Far Strip (`Y = 980`) → `Ascent05` (`Y = 1,186`) via 78-Unit Corner Upwarp:**
   - **Geometry:** First `Ascent05` slab is `X ∈ [-7800, -6200], Z ∈ [-863, 737], Y = 1186` — `387u` across `-Z` and `+206u` higher than `Y = 980` (higher than a normal 0xA rollout peak of `980 + 128 = 1108`).
   - **Required maneuver:** Walk west on the `Z ∈ [1124, 1246]` strip to **`X = -7801.0`** (just past the slab's west wall boundary `X = -7800`), build `fv ≈ 48.1` facing `-Z`, and launch `ACT_FORWARD_ROLLOUT` from `(-7801.0, 980, 1124.2)`. At apex `(-7800.3, 1106, 783.6)` → `(-7800.4, 1186, 737.8)`, flying just outside `X = -7800` avoids the front wall collision so `find_floor(x, y + 78, z)` snaps Mario **+78 units up** (`1108 + 78 = 1186`) onto the `Y = 1,186` slab.
3. **`Ascent05` (`Y = 1,186`) → `Ascent06` (`Y = 2,578, X >= -4,556`):**
   - **Barrier skirt (`Z ∈ [-1441, -863]`):** Skirt west around `X ≈ -7850` past the raised `Y = 1,426` block onto the second `Y = 1,186` slab (`Z ∈ [-3041, -1441]`).
   - **Steep Slope 1 (`Z ∈ [-3399, -3041]`, `Y: 1186 → 2365`, `ny = 0.291`, `surf = 0`):** Climb at `X ≈ -7801` using fast walk-cancel micro-steps (`0x4000440`/`0x400044a`) onto the `Y = 2,365` slab (`Z ∈ [-4999, -3399]`).
   - **Slippery Slope 2 (`X ∈ [-7800, -7400], Z ∈ [-5599, -4999]`, `Y: 2365 → 2965`, `ny = 0.707`, `surf = 46`):** Climb via dive/rollout speed bursts onto the `Y = 2,965` launchpad (`X ∈ [-7800, -6000], Z ∈ [-7199, -5599]`).
   - **Lateral Gap Launch (`X: -6000 → -4509`, `1,491u`):** Turn `+X` at `(-7801, 2965, -6672)`, build speed to `X = -6000`, and slide-kick (`0x18008aa`, `fv = 49 → 52.2`) across the gap to land at **`(-4509.2, 2578.0, -6671.7)` (`Ascent06`)**.
4. **Actionable Atlas Improvements for Next Run:**
   - Replace `Ascent05`'s 850u sphere with an AABB (`min: [-7900, 1170, -900], max: [-6150, 1300, 760]`) so void dives at `Y = 896` cannot trigger it.
   - Add two intermediate Trial 4 lenses/targets: (a) `Trial4GapEdge` (`Z ∈ [2050, 2600], Y >= 975`) targeting the `Z ∈ [1124, 1246]` far strip, and (b) `Trial4FarStrip` (`Z ∈ [1100, 1260], Y >= 975`) guiding west to `X = -7801` and launching into `(-7800, 1186, 738)`.

---

## 4. Reproduce & Next-Stage `--seed` Commands

```bash
S=/home/vscode/.gemini/antigravity-cli/brain/cf4ff078-33d9-486a-be6c-3151a16569a2/scratch/abc_trials
P=/workspaces/sm64-combined/sm64-binds/python/.venv/bin/python
V5=/workspaces/sm64-combined/sm64-AI-binds/venturi/runs/abc_trials_0xa_v5/run

# 1. Export & dual-verify deepest cell from v5 (WASM + real N64 libmupen64plus)
"$P" venturi/tools/abc_trials_export_verify.py \
  --run-dir "$V5" \
  --rom "$S/abc_trials.z64" \
  --wasm "$S/sm64_headless_abc_trials.wasm" \
  --out "$S/venturi_autonomous_v5_ascent05_0xa.m64"

# 2. Export grounded Ascent04 seed (cell 23829, f200, -66f vs Jongyon)
"$P" venturi/tools/abc_trials_export_verify.py \
  --run-dir "$V5" \
  --rom "$S/abc_trials.z64" \
  --wasm "$S/sm64_headless_abc_trials.wasm" \
  --select grounded \
  --out "$S/venturi_autonomous_v5_ascent04_grounded_0xa.m64"

# 3. Run all ABC Trials unit + live-parity tests
ABC_TRIALS_DIR="$S" ABC_TRIALS_V5_RUN="$V5" \
  "$P" -m unittest discover -s venturi/tools -p "test_abc_trials*.py" -v
```

### Ready-to-Paste Next-Stage `--seed` Command (from `venturi/`)

```bash
python3 tools/venturi_cli.py run engine/atlases/abc_trials_0xa.json 10 \
  --rom us \
  --rom-file /home/vscode/.gemini/antigravity-cli/brain/cf4ff078-33d9-486a-be6c-3151a16569a2/scratch/abc_trials/abc_trials.z64 \
  --wasm-override /home/vscode/.gemini/antigravity-cli/brain/cf4ff078-33d9-486a-be6c-3151a16569a2/scratch/abc_trials/sm64_headless_abc_trials.wasm \
  --threads 16 \
  --forbid-buttons A \
  --seed /home/vscode/.gemini/antigravity-cli/brain/cf4ff078-33d9-486a-be6c-3151a16569a2/scratch/abc_trials/venturi_autonomous_v5_ascent05_0xa.m64 \
  --trial-from 280 \
  --trial-goal zone:25.1 \
  --out runs/abc_trials_0xa_stage_next \
  -- --no-auto-speed --max-save-mb 256 --ts-frontier
```
