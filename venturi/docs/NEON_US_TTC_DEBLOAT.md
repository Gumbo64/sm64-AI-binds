# US `star120_us.json` `Course_TTC` Lens Debloat (`v142`)

## Root Cause (`runs/us_v142_ttc_s2_34cf_117_10m_12t`)

In `runs/us_v142_ttc_s2_34cf_117_10m_12t` (`V096 TTC:S2`, `116★`, `0f`-hub `+117` fast-draw seed `K=0x34cf`), `diagnose` flagged severe lower-TTC archive starvation:

- `TTCLowerRng`: **`115,272c / 0h / 10v`** (**60.6%** of `190,335` archive cells; **100%** of `Course_TTC` cells)
- `TTCPendulumOpening`: **`70,773c / 16v`** (**37.2%** of archive cells)
- `TTCBLJLens`: **`27,474c / 4v`** (14.4%)
- `TTCPedroBljLow`: **`3,525c / 13v`** (1.9%)

**Why it happened:** `v98`/`v99` set `rng_max_stars: 116` on `TTCLowerRng` and `TTCMidChokeRng` to silence slow-RNG bloat only on `V097` (`TTC:S5`, `117★`). That left the other three post-100c single-star visits — **`V094 TTC:S4` (`114★`)**, **`V095 TTC:S1` (`115★`)**, and **`V096 TTC:S2` (`116★`)** — still multiplying every lower-TTC spatial cell by `10` blind RNG hash buckets (`TTCLowerRng`) × `16` pendulum states (`TTCPendulumOpening`) = **`160×`** multiplicative explosion before Mario even launched off the pedro spot.

---

## Exact Lens Changes (`venturi/engine/atlases/star120_us.json`)

| Lens | Parameter | Before | After | Why |
|---|---|---:|---:|---|
| **`TTCLowerRng`** | `rng_max_stars` | `116` | **`113`** | Silences slow RNG (`|fv| <= max_fv`) on **all four** post-100c single-star visits (`V094..V097`, `114..117★`), keeping `V093 TTC:100c+S6` (`112..113★`, `max_coins: 85`) live. |
| **`TTCLowerRng`** | `rng_buckets` | `10` | **`4`** | Cuts slow RNG multiplication by `2.5×` during `V093 TTC:100c+S6` (`112..113★`). |
| **`TTCLowerRng`** | `max_fv` / `fv_step` | `150.0` / `100.0` | **`55.0` / `75.0`** | Keeps normal movement (`|fv| <= 48`) silent while extending the seed-independent BLJ speed ladder (`<= 6v`) down to `-60` so there is zero gap between `TTCBLJLens` and `TTCLowerRng`. |
| **`TTCMidChokeRng`** | `rng_max_stars` | `116` | **`113`** | Prevents the `v99` domino effect (`45%` cell absorption during hyperspeed ascent) on `V094..V096` (`114..116★`); keeps `V093` (`112..113★`, 8 buckets) live. |
| **`TTCUpperCogRng`** | `rng_max_stars` | *(none)* | **`113`** | Silences upper-ascent blind RNG splitting on `V094` (`TTC:S4`) and `V097` (`TTC:S5`) while keeping `V093` (`112..113★`, 8 buckets + slot-6 `Inverse::DynGeo`) live. |
| **`TTCPendulumOpening`** | `launch_step` / `launch_base` / `launch_max_tier` / `launch_max_timer` | `1` / `118` / `6` / `140` (default) | **`2` / `117` / `3` / `130`** | Compresses `7` launch tiers (`16v`) to **`4` tiers (`<= 10v`)**: tier 0 `<= +118` (`+117` fast-draw seeds `34cf`/`9071`/`d218`), tier 1 `+119..+120`, tier 2 `+121..+122` (2026 IL speed), tier 3 `>= +123` (WR). Stops `launch` keying 10f earlier (`oTimer > 130`). Keeps `max_dist: 1200.0` so spawn (`d=1178.8u`) retains `Inverse::RngSteer` (`TtcFastDraw`). |
| **`TTCBLJLens`** | `radius` / `speed_step` / `max_speed_bucket` | `450` / `40.0` / `3` | **`300` / `32.0` / `5`** | Tightens sphere (`300u`) and eliminates the `-30..-150` pedro-spot BLJ rungs gap across all 4 visits (`<= 13v` worst-case). |
| **`TTCPedroBljLow`** | `speed_step` / `max_speed_bucket` | `8.0` / `6` | **`4.0` / `7`** | Tight `120u` pedro-spot sphere (`<= 15v` worst-case) resolves the `-1.4..-30.6` early BLJ rungs without 2-frame A/B oscillation loops once `TTCLowerRng` slow RNG is silenced. |

---

## Expected Cell-Share Drop on Single-Star TTC Visits (`114..117★`)

- **`TTCLowerRng`:** drops from **`10v` everywhere in lower TTC (`115,272c`, 60.6% of archive)** to **0 slow-RNG cells** (emits only `<= 6v` fast BLJ tiers for `|fv| > 55` during the ~19-frame pedro-spot charge + launch) — expected archive share **`< 5%`** (down from **61%**).
- **`TTCPendulumOpening`:** joint multiplier with `TTCLowerRng` drops from **`10 × 16 = 160×`** to **`1 × 10 = 10×`** (**16× reduction**), dropping expected `TTCPendulumOpening` share from **37.2% (`70.8k` cells)** to **`< 10%`**.
- **`TTCMidChokeRng` & `TTCUpperCogRng`:** **`0%`** cell share on `V094..V097` (`114..117★`), freeing the full archive budget for the post-`PedroLaunch` ascent on `S4`, `S1`, `S2`, and `S5`.

---

## Verification Results

### 1. `audit-atlas` vs Full 128,778f US 120★ Frames WR (`us_v135_cf4_120star_128778_nosave_v083R_267170_FRAMES_WR.m64`)

| Metric | Baseline (`606905e`) | After (`neon/us-ttc-lower-rng-debloat`) | Status |
|---|---:|---:|---|
| Static Validation (`errors` / `warnings`) | `0` / `0` | **`0` / `0`** | PASS |
| Root Fallthrough | `0f` | **`0f`** | PASS |
| Controllable Loops (`75,583` ctrl frames) | `746` (`0.9870%`) | **`741` (`0.9804%`, `-5`)** | PASS |
| TTC Loops (`112*` / `114*` / `115*` / `116*` / `117*`) | `26 / 0 / 2 / 3 / 9` (`40`) | **`24 / 4 / 4 / 1 / 2` (`35`, `-5`)** | PASS |
| `Course_TTC` Compression | `2.03x` (`1,602` buckets) | **`2.14x` (`1,519` buckets)** | PASS |
| Dead / Flicker Lenses (all) | `27` / `21` | **`27` / `21`** (`0` new) | PASS |
| Dead / Flicker `RngLens` | `0` / `0` | **`0` / `0`** (`TTCLowerRng`, `TTCMidChokeRng`, `TTCUpperCogRng` all `[OK]`) | PASS |

### 2. Rust Unit Tests & Live US ROM Inverse Regression

- `cargo test --locked -p venturi --lib`: **264 passed, 0 failed** (including `v112_sl_red_leg_chill_bully_coin_gate_wf_blue_switch_and_ttc_lower_rng`, `us_meadow_handoff_keys_the_live_red_approach`, `validate_atlas_lints_real_and_broken_schemas`, `validate_all_shipped_atlases_have_zero_errors`).
- `cargo test --locked -p venturi --lib us120_inverse -- --ignored --nocapture` (full 128,778f live US ROM replay): **PASS** (`<= 16v` verified on every non-Stage lens across all controllable frames; all 39 `Inverse::*` proposals including `S4`/`S1`/`S2`/`S5` `RngSteer`, `DynGeo`, `SpeedBuild`, `Wallkick`, `GoTo`, `Arc` and reflected launch `0x0102_08B0` verified).

### 3. `--dry-run` Verified Search Commands

All three commands passed `venturi_cli.py run ... --dry-run` (`DRY RUN (all checks passed; nothing launched)`):

```bash
cd venturi
SHARED=runs/ds_swarm/shared_notes
WR=$SHARED/us_v135_cf4_120star_128778_nosave_v083R_267170_FRAMES_WR.m64

# 1. V096 TTC:S2 on 0f-hub +117 fast-draw seed K=0x34cf (WR grab f123559)
python3 tools/venturi_cli.py run engine/atlases/star120_us.json 10 --rom us --threads 16 \
  --seed "$SHARED/us_v135_cf4_ttc_s2_34cf_0fhub_seed_123420.m64" \
  --out runs/us_v142_ttc_s2_34cf_debloat_10m \
  --trial-from 123420 --trial-goal stars:117+TTC:2 --expect-stars 117 \
  -- --guide-m64 "$WR" --guide-from 123420 --guide-to 123559 --max-save-mb 256 --ts-frontier --ts-arrivals

# 2. V094 TTC:S4 on 0f-hub +117 fast-draw seed K=0x9071 (WR grab f122366)
python3 tools/venturi_cli.py run engine/atlases/star120_us.json 10 --rom us --threads 16 \
  --seed "$SHARED/us_v135_cf4_ttc_s4_9071_0fhub_seed_122118.m64" \
  --out runs/us_v142_ttc_s4_9071_debloat_10m \
  --trial-from 122118 --trial-goal stars:115+TTC:4 --expect-stars 115 \
  -- --guide-m64 "$WR" --guide-from 122118 --guide-to 122366 --max-save-mb 256 --ts-frontier --ts-arrivals

# 3. V094 TTC:S4 on 0f-hub +117 fast-draw seed K=0xd218 (alternate ascent RNG)
python3 tools/venturi_cli.py run engine/atlases/star120_us.json 10 --rom us --threads 16 \
  --seed "$SHARED/us_v135_cf4_ttc_s4_d218_0fhub_seed_122118.m64" \
  --out runs/us_v142_ttc_s4_d218_debloat_10m \
  --trial-from 122118 --trial-goal stars:115+TTC:4 --expect-stars 115 \
  -- --guide-m64 "$WR" --guide-from 122118 --guide-to 122366 --max-save-mb 256 --ts-frontier --ts-arrivals
```
