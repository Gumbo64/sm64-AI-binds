# US TTC S5 (`V097`) & S1 (`V095`) `T = 122` + IL-Ascent Analysis & Near-Target Seeds

Branch `neon/us-ttc-s5-s1-0fhub-wr` (from `master` `ea91df7`), 2026-12-13. US ROM, `cf & 4 == 4`, zero RAM edits in all exported `.m64` files, zero Rust edits. Live US 120-star Frames WR incumbent remains `us_v135_cf4_120star_128778_nosave_v083R_267170_FRAMES_WR.m64` (`first_hit@128,777`, `128,778f`, `267,170 VIs`, `cf & 4 == 4`).

## Key Verified Findings

1. **`V098 WMOTR + V099 BitS+B3` Is 100% Downstream-Invariant After `V097 TTC:S5`:**
   - Replaying `v135[124303:]` (`L6A2` exit after Star 118 through WMOTR Star 119, BitS Star 120, and Bowser 3 Grand Star) across `dgt in {0, -1, -2, -3}` × 16 random RNG seeds passes **`64/64` (`16/16` per `dgt`)** with `cf & 4 == 4` and exact `first_hit_rel = 4,474`.
   - Any `-1f` to `-3f` save on `V097 TTC:S5` (exiting `L6A2` at `f <= 124,302` with `cf & 4 == 4`) carries **1:1 automatically to Grand Star (`first_hit <= 128,776`) with zero downstream stitching**.
2. **All Four TTC Stars Save `-3f` to `-4f` Gross at `T = 122` (`+126 ACT_IDLE`) — Unlocking `+1f`/`+2f` Hub Walks on `S5`!**
   - At `T = 122` (`+126` launch, 1f earlier than `v135`'s `+127` on `S5`/`S2` and 2f earlier than `v135`'s `+128` on `S1`), rotating platform `slot=5` has exact **`oFaceAngle = (0, 24576, 21184)`** (`1,200` units = 1 frame earlier than `v135`'s `22384`), aligning bit-for-bit with all four 2026 ILs:
     - **`V097 TTC:S5`**: `-1f` launch (`+127 -> +126`) + `-2f` `IL-S5` ascent (`77f -> 75f`, **`17/20 = 85%` RNG-invariant**) = **`-3f` gross** (`rel=+201` vs `v135`'s `+204`).
     - **`V096 TTC:S2`**: `-1f` launch (`+127 -> +126`) + `-3f` `IL-S2` ascent (`51f -> 48f`) = **`-4f` gross**.
     - **`V095 TTC:S1`**: `-2f` launch (`+128 -> +126`) + `-2f` `IL-S1` ascent (`33f -> 31f`, **`14/20 = 70%` RNG-invariant**) = **`-4f` gross**.
     - **`V094 TTC:S4`**: `-3f` launch (`+129 -> +126`) + `-1f` `IL-S4` ascent (`158f -> 157f`) = **`-4f` gross**.
   - **Critical consequence for `V097 TTC:S5`:** Because `S5` at `T = 122` saves **`-3f` gross** (not `-1f`), a **`30f` (`+2f` hub) `L6A2` walk** still delivers a **net `-1f` (`first_hit = 128,776`) US 120-star Frames WR** with zero `V094..V096` edits and zero downstream stitching!
3. **Exact `+98 -> +99` Return-Draw Distance Census (`ds` to `(13, 5)`) Across All `S5` & `S1` `(42, 0)` Seeds:**
   - The previous `0f`-hub `S5` seeds (`K=0xc792` at `ds = +72`, `K=0xbeb3` at `ds = +27`) sit far from `(13, 5)` at `+98`.
   - Expanding `S5` to `L6A2 in [4..64]` (`0f..+2f` hub) and screening all `0f`-hub `S1` `(42, 0)` seeds exposed **much closer `(13, 5)` targets** (zero preceding-visit edits!):

| Visit | Seed File (`runs/ds_swarm/shared_notes/`) | `K` RNG | `L6A2` Cost | Gross / Net Save | Matched IL | Corner Pin | Exact `ds` to `(13, 5)` at `+98` |
|---|---|---|---:|---:|---|---:|---:|
| **V097 S5** | `us_v135_cf4_ttc_s5_2c35_m1fnet_ds1_seed_124024.m64` | `0x2c35` | `+2f` (`30f`, 52 calls) | `-3f` / **`-1f`** | `S5` | **`+93`** (`3f` spare) | **`+1`** (was `+72` on `0xc792`!) |
| **V095 S1** | `us_v135_cf4_ttc_s1_a399_0fhub_ds4_seed_122831.m64` | `0xa399` | **`0f`** (`28f`, 4 calls) | `-4f` / **`-4f`** | `S1` | `+96` | **`+4 / +5`** (was `-16` on `0x3ffc`!) |
| **V095 S1** | `us_v135_cf4_ttc_s1_c3fa_0fhub_dsm8_seed_122831.m64` | `0xc3fa` | **`0f`** (`28f`, 8 calls) | `-4f` / **`-4f`** | `S4` | `+95` (`1f` spare) | **`-8`** |

4. **Analytical `PedroLaunch` Port + Return-Draw Perturbation Audit (`>130,000` Trials, No Input-Only `T = 122` Launch Yet):**
   - Ported `objectives/src/inverse/dynamic.rs`'s exact `PedroLaunch` solver (including SM64's 4096-entry `(a & 0xFFFF) >> 4` sine table quantization) to `venturi/tools/us_ttc_s5_s1_wr.py`; verified live on `v135` `S2` and `S5` (`+127 ACT_IDLE`, `fv = 597.99`, `cf & 4 == 4`).
   - Direct `0+5` scan across `L6A2[0..240 step 4]` for `S5` (`base 0x5a07`, `flip 0xaba1`) and `S1` (`base 0xea26`, `flip 0x15c3`): `0` unmodified direct hits.
   - Targeted `+63..+96` perturbation mining on `S5 K=0x2c35` (`40,000` trials, `5,549` pinned), `S5 K=0x8e73` (`32,000` trials, `4,435` pinned), `S1 K=0xa399` (`24,000` trials, `3,289` pinned), and `S1 K=0xc3fa` (`24,000` trials, `1,184` pinned):
     - **`S1 K=0xa399` hit `(99, 13, 5)` 6 times** (closest `10.77u` from the pedro corner via `+4` `ACT_LONG_JUMP_LAND` dust at `+93` with `fv = 16.58`), proving the `+4` basin is live in-level, though landing at `fv > 16` carried Mario past the `1u × 1u` corner cell without an alternate earlier approach.
     - **`S5 K=0x2c35` hit `cum = +1` at `+93`** (combining `+75 (-3)` + `+84 (+4)`), confirming `ds = +1` is reachable inside TTC; closing `(99, 13, 5)` *and* pinning `(504, -4407, -720)` by `+96` requires full `atlas_search` exploration with `TtcFastDraw` + `PedroLaunch`.
   - Also verified `V096 S2 K=0x9907` + `IL-S4` opens `(42, 0) + (42, 14)` (`launch_rel = 123`), but fast-swing `accel = 42` passes the bob at `vel = -420` (`roll = 4486`), missing reflection at `+125` (`accel = 13`, `roll = 4573`, `vel = -234` is required).

## Frame-0 Verification of All Exported Seeds

All three exported seeds passed `python3 tools/venturi_cli.py verify FILE --rom us --expect-stars N` (`RESULT PASS`, `ZERO RAM edits`, `canonical=True`, `cf & 4 == 4`):
- `us_v135_cf4_ttc_s5_2c35_m1fnet_ds1_seed_124024.m64` — `117★`, `first_hit@123559`, `RESULT PASS` (+ guide `...124085.m64`)
- `us_v135_cf4_ttc_s1_a399_0fhub_ds4_seed_122831.m64` — `115★`, `first_hit@122366`, `RESULT PASS` (+ guide `...122892.m64`)
- `us_v135_cf4_ttc_s1_c3fa_0fhub_dsm8_seed_122831.m64` — `115★`, `first_hit@122366`, `RESULT PASS` (+ guide `...122892.m64`)

## Dry-Run Verified `atlas_search` Launch Commands

All three commands passed `venturi_cli.py run ... --dry-run --no-gpu --no-rebuild` in `venturi/`. Omit `--dry-run --no-gpu --no-rebuild` (after `doctor --fix`) for a 10-minute live search when the host slot is free:

```bash
cd /workspaces/sm64-combined/sm64-AI-binds/venturi
N=runs/ds_swarm/shared_notes

# 1. PRIORITY #1 — S5 K=0x2c35 (+2f hub -> NET -1f WR = first_hit 128,776, ds=+1, corner +93, ZERO downstream stitching!)
python3 tools/venturi_cli.py run engine/atlases/star120_us.json 10 \
  --rom us --threads 16 \
  --seed "$N/us_v135_cf4_ttc_s5_2c35_m1fnet_ds1_seed_124024.m64" \
  --out runs/us_ttc_s5_2c35_m1fnet_ds1_10m \
  --trial-from 124024 --trial-goal stars:118+TTC:5 --expect-stars 118 -- \
  --guide-m64 "$N/us_v135_cf4_ttc_s5_2c35_m1fnet_ds1_il_GUIDE_ONLY_not_a_result_124085.m64" \
  --guide-from 124024 --guide-to 124080 --max-save-mb 256

# 2. S1 K=0xa399 (0f hub -> -4f gross on V095 S1, ds=+4/+5, live (99,13,5) hits already 10.77u from corner!)
python3 tools/venturi_cli.py run engine/atlases/star120_us.json 10 \
  --rom us --threads 16 \
  --seed "$N/us_v135_cf4_ttc_s1_a399_0fhub_ds4_seed_122831.m64" \
  --out runs/us_ttc_s1_a399_0fhub_ds4_10m \
  --trial-from 122831 --trial-goal stars:116+TTC:1 --expect-stars 116 -- \
  --guide-m64 "$N/us_v135_cf4_ttc_s1_a399_0fhub_ds4_il_GUIDE_ONLY_not_a_result_122892.m64" \
  --guide-from 122831 --guide-to 122887 --max-save-mb 256

# 3. S1 K=0xc3fa (0f hub -> -4f gross on V095 S1, ds=-8, corner +95!)
python3 tools/venturi_cli.py run engine/atlases/star120_us.json 10 \
  --rom us --threads 16 \
  --seed "$N/us_v135_cf4_ttc_s1_c3fa_0fhub_dsm8_seed_122831.m64" \
  --out runs/us_ttc_s1_c3fa_0fhub_dsm8_10m \
  --trial-from 122831 --trial-goal stars:116+TTC:1 --expect-stars 116 -- \
  --guide-m64 "$N/us_v135_cf4_ttc_s1_c3fa_0fhub_dsm8_il_GUIDE_ONLY_not_a_result_122892.m64" \
  --guide-from 122831 --guide-to 122887 --max-save-mb 256
```

## Tooling & Unit Tests

- Tool: `venturi/tools/us_ttc_s5_s1_wr.py` (`test-pedro`, `mine-s2-to-s5`, `mine-s5-target`, `export-seeds`).
- Tests: `venturi/tools/test_us_ttc_s5_s1_wr.py` (`4/4` passing, including live US WASM `PedroLaunch` and `S5 K=0x2c35` verification):
  ```bash
  /workspaces/sm64-combined/sm64-binds/python/.venv/bin/python -m unittest discover -s venturi/tools -p "test_us_ttc_s5_s1_wr.py" -v
  ```
