# US TTC `T = 122` (`0+5`) Hub & Preceding-Visit `K`-Seed Bank

Branch `neon/us-ttc-t122-hub-bank-wr` (from `master` `dd65559`), 2026-12-13. US ROM, `cf & 4 == 4`, zero RAM edits in all exported `.m64` files. Live incumbent remains `us_v135_cf4_120star_128778_nosave_v083R_267170_FRAMES_WR.m64` (`first_hit@128,777`, `267,170 VIs`).

## Key Breakthrough & Summary

1. **First Zero-RAM-Edit, Frame-0 Verified `T = 122` (`0+5`) Launch — Net `-1f` Faster than Live WR v135 (`V094 TTC:S4`, `K = 0x5774`):**
   - Combining a **`0f`-cost `V093` wiggle** (`f121411..121412`: `wig2_+0_-2`, `delta_rng = +5`) with a **30-frame `L6A2` hub walk** (`+2f` hub cost burning exactly `60` dust RNG calls) lands on **`K = 0x5774`** (`a1 = 122,081`, `ttc_speed == 2`, `cf == 4`, zero RAM edits).
   - Replaying the unmodified `S4` IL approach from `K = 122,064` draws **`(42, 0)` at `+63` (`f122,144`)**, pins the exact pedro corner `(504, -4407, -720)` at **`+95` (`fv = -1.461`)**, draws **`(13, 5)` at `+99` (`f122,180`, exact `T = 122`)**, and reflects off the pendulum bob into **`+126 ACT_IDLE (0x0C400201, fv = 597.97, pos = (1049.0, -4411.0, -1247.7), cf = 4)` at `f = 122,207` — 1 full frame faster than v135 (`f = 122,208`)!**
   - This eliminates opening-draw, return-draw, corner-pin, and `PedroLaunch` search from `S4`: `atlas_search` can start directly at `f = 122,207` (`ACT_IDLE`, `fv = 597.97`) and search only the 158-frame upper ascent to Star 115 (`<= 122,365`).
2. **Exact Full-Cycle `K`-RNG Screen (65,114 Reachable SM64 LFSR States × All 4 IL Approaches):**
   - Confirmed visit-independence of `K -> (redraws, corner_pin)` across `S4/S1/S2/S5`.
   - **`0+5` (`(42, 0)` at `+63`, `(13, 5)` at `+99`, `T = 122`, corner pin `<= +96`):**
     - `S4 IL`: **126** seeds (`0.194%`)
     - `S1 IL`: **110** seeds (`0.169%`)
     - `S2 IL`: **107** seeds (`0.164%`)
     - `S5 IL`: **117** seeds (`0.180%`)
     - **Union across all 4 ILs: 448 distinct `K` seeds** (`0.688%`, `1 in 145`; only 12 pairwise overlaps across 460 hits).
   - **`5+0` (`(42, 5)` at `+63`, `(13, 0)` at `+104`):** `441` hits across the 4 ILs, **0 / 441 reach the corner `<= +96`** (delayed opening bob knocks Mario off every IL approach). `0+5` is the unique viable `T = 122` draw.
3. **Physical Bound on True `0f`-Hub `K`-Seed Reachability (`6×–8×` Expansion Over `ttc_fastdraw.py`):**
   - **`L6A2` (`a1 - 149 .. a1 - 121`, 28 frames):** zero enemies/coins/snow; every Mario action (`walkdust`, `turnaround`, `dive_slide`, `crouch_slide`, `ground_pound_land +80`) burns an exact **multiple of 4** RNG calls. A 10-frame airborne vertical climb (`+461u`) is geometry-forced. Built a **Universal 11-Level `L6A2` `0f`-Cost Dust Ladder** (`[4, 8, 12, 16, 20, 24, 28, 32, 40, 44, 48]` RNG calls) reusable across all four visits (`exact a1`, `ttc_speed == 2`, `cf & 4 == 4`). Reaching `60` RNG calls (`S4 K=0x5774`) falls `40u` short in Z at `28f` (`z = 7224.9` vs `7265.0`), `5.5u` short at `29f` (`z = 7254.4`), and succeeds cleanly at `30f` (`+2f` hub -> **`-1f` net**).
   - **Preceding-Visit Object-Boundary Flip (`0f` cost, non-mod-4!):** Across **48,000 multi-frame ascent/tail trials (`15,697` star-preserving trajectories)**, every preceding visit exposes a clean 1-bit `oDistanceToMario` threshold flip during ascent/star-dance, doubling every visit's `0f`-cost `K` bank from `11` to **`22` distinct `K` seeds** (`88` total, yielding **56 real `0f`-cost `(42, 0)` + `corner <= +96` pairs** across `S5: 19`, `S4: 13`, `S1: 19`, `S2: 5`, up from `3` total previously):

| Visit | Prev-Visit `0f` Flip | Exact Frame Diff | `delta_rng` | `0f`-Cost `K` Seeds | `(42, 0)` + Corner `<= +96` | Closest Direct `0+5` |
|---|---|---|---:|---:|---:|---|
| **V094 S4** (`-3f`) | `V093` `0x953f -> 0x4681` | `f121411..121412` (`wig2_+0_-2`) | `+5` | 22 | 13 | **`K=0x5774` at `L6A2=60` (`+2f` hub = `-1f` net, VERIFIED!)** |
| **V095 S1** (`-2f`) | `V094` `0xea26 -> 0x15c3` | `f122220` (`[32768,55,-81]`) | `-35` | 22 | 19 | None in `L6A2[0..64]` (`K=0x3ffc` opens `(42,0)`, corner `+93`) |
| **V096 S2** (`-1f`) | `V095` `0x9907 -> 0x1246` | `f122942..122943` | `-12` | 22 | 5 | `K=0x1fde` at `L6A2=108` (`+60` over S2 base `48`, unreachable in 28f) |
| **V097 S5** (`-1f`) | `V096` `0x5a07 -> 0xaba1` | `f123535..123536` | `-5` | 22 | 19 | None in `L6A2[0..64]` (`K=0xc792` opens `(42,0)`, corner `+93`) |

4. **In-TTC `+63..+85` Return-Draw Perturbation Audit (`84,000` Trials / `26,874` Valid `ACT_LONG_JUMP` Runs):**
   - Across all 56 real `0f`-cost `(42, 0)` seeds, 1- and 2-site `midlevel_0f` perturbations (`stick1`, `wiggle2`, `btn`, crouch-slide/long-jump timing) found **0** true `0f`-hub `ACT_LONG_JUMP` `(13, 5)` hits (a `0f`-cost `S4 K=0x0406 + S1 IL +77:A` hit drew `(42, 0) + (13, 5)` via `ACT_DOUBLE_JUMP` reaching `15.4u` from the corner, but adding the required 1 frame of `ACT_CROUCH_SLIDE` for `ACT_LONG_JUMP` burned `+4` dust RNG and moved `+99` to `(13, 18)`).
   - Conclusion: For true `0f`-hub `S5` / `S1`, `atlas_search` with `TtcFastDraw` return-draw steering from our new **`+93`-corner `0f`-hub seeds (`S5 K=0xc792`, `S1 K=0x3ffc`)** (3 full spare frames before `+96`!) is the clean path; for **`V094 S4`**, our **already-launched `K=0x5774` `+126 ACT_IDLE (f=122,207)` seed (`-1f` net)** bypasses `TtcFastDraw` and `PedroLaunch` completely!

## Frame-0 Verified Exported Seeds (`runs/ds_swarm/shared_notes/`)

Every exported seed passed `python3 tools/venturi_cli.py verify FILE --rom us --expect-stars N` (`RESULT PASS`, `ZERO RAM edits`, `canonical=True`, `cf & 4 == 4`):

| File | Visit | Stars | `K` RNG | Hub Cost | Live WASM Properties |
|---|---|---:|---|---:|---|
| `us_v135_cf4_ttc_s4_5774_m1fnet_t122_seed_122120.m64` | V094 S4 | 114 | `0x5774` | `+2f` (`-1f` net) | `a1=122,081`, `ttc=2`, `cf=4`, ends `+39` (`IDLE`) |
| `us_v135_cf4_ttc_s4_5774_m1fnet_t122_corner_122181.m64` | V094 S4 | 114 | `0x5774` | `+2f` (`-1f` net) | **`(42,0)@+63`, `(13,5)@+99` (`T=122`), corner `+95` (`fv=-1.461`)** |
| `us_v135_cf4_ttc_s4_5774_m1fnet_t122_idle_122207.m64` | V094 S4 | 114 | `0x5774` | `+2f` (`-1f` net) | **`+126 ACT_IDLE (0x0C400201, fv=597.97, cf=4)` at `f=122,207` (`-1f` vs v135!)** |
| `us_v135_cf4_ttc_s5_c792_0fhub_seed_124022.m64` | V097 S5 | 117 | `0xc792` | `0f` | `a1=123,983`, `ttc=2`, `cf=4`, opens `(42,0)` on S5 IL, **corner `+93`** (+ guide `...124083.m64`) |
| `us_v135_cf4_ttc_s5_beb3_0fhub_seed_124022.m64` | V097 S5 | 117 | `0xbeb3` | `0f` | `a1=123,983`, `ttc=2`, `cf=4`, `L6A2=48` only (zero V096 edits), opens `(42,0)` (+ guide `...124083.m64`) |
| `us_v135_cf4_ttc_s1_3ffc_0fhub_seed_122831.m64` | V095 S1 | 115 | `0x3ffc` | `0f` | `a1=122,792`, `ttc=2`, `cf=4`, first `0f`-hub `(42,0)` S1 seed, **corner `+93`** (+ guide `...122892.m64`) |

## Dry-Run Verified `atlas_search` Commands

All four commands passed `venturi_cli.py run ... --dry-run --no-gpu --no-rebuild` in `venturi/`. Omit `--dry-run --no-gpu --no-rebuild` (after `doctor --fix`) for a live 10-minute bounded run:

```bash
cd /workspaces/sm64-combined/sm64-AI-binds/venturi
N=runs/ds_swarm/shared_notes

# 1. PRIORITY #1 — S4 K=0x5774 directly from +126 ACT_IDLE (f=122,207, -1f net faster than v135!) -> Star 115 <= 122,365
python3 tools/venturi_cli.py run engine/atlases/star120_us.json 10 \
  --rom us --threads 16 \
  --seed "$N/us_v135_cf4_ttc_s4_5774_m1fnet_t122_idle_122207.m64" \
  --out runs/us_ttc_s4_5774_m1fnet_idle122207_10m \
  --trial-from 122207 --trial-goal stars:115+TTC:4 --expect-stars 115 -- \
  --guide-m64 "$N/us_v135_cf4_120star_128778_nosave_v083R_267170_FRAMES_WR.m64" \
  --guide-from 122208 --guide-to 122366 --corridor off --speed-explore 0.5 --max-save-mb 256

# 2. S4 K=0x5774 from +100 corner (f=122,181, PedroLaunch -> alternate camera yaw / contact point) -> Star 115
python3 tools/venturi_cli.py run engine/atlases/star120_us.json 10 \
  --rom us --threads 16 \
  --seed "$N/us_v135_cf4_ttc_s4_5774_m1fnet_t122_corner_122181.m64" \
  --out runs/us_ttc_s4_5774_m1fnet_corner122181_10m \
  --trial-from 122181 --trial-goal stars:115+TTC:4 --expect-stars 115 -- \
  --guide-m64 "$N/us_v135_cf4_120star_128778_nosave_v083R_267170_FRAMES_WR.m64" \
  --guide-from 122184 --guide-to 122366 --corridor off --speed-explore 0.5 --max-save-mb 256

# 3. S5 K=0xc792 true 0f-hub (zero downstream stitching, corner +93 -> 3f spare margin for TtcFastDraw) -> Star 118
python3 tools/venturi_cli.py run engine/atlases/star120_us.json 10 \
  --rom us --threads 16 \
  --seed "$N/us_v135_cf4_ttc_s5_c792_0fhub_seed_124022.m64" \
  --out runs/us_ttc_s5_c792_0fhub_t122_10m \
  --trial-from 124022 --trial-goal stars:118+TTC:5 --expect-stars 118 -- \
  --guide-m64 "$N/us_v135_cf4_ttc_s5_c792_il_approach_GUIDE_ONLY_not_a_result_124083.m64" \
  --guide-from 124022 --guide-to 124078 --max-save-mb 256

# 4. S1 K=0x3ffc true 0f-hub (corner +93 -> 3f spare margin for TtcFastDraw) -> Star 116
python3 tools/venturi_cli.py run engine/atlases/star120_us.json 10 \
  --rom us --threads 16 \
  --seed "$N/us_v135_cf4_ttc_s1_3ffc_0fhub_seed_122831.m64" \
  --out runs/us_ttc_s1_3ffc_0fhub_t122_10m \
  --trial-from 122831 --trial-goal stars:116+TTC:1 --expect-stars 116 -- \
  --guide-m64 "$N/us_v135_cf4_ttc_s1_3ffc_il_approach_GUIDE_ONLY_not_a_result_122892.m64" \
  --guide-from 122831 --guide-to 122887 --max-save-mb 256
```

## Tooling & Tests

- Tool: `venturi/tools/us_ttc_t122_hub_bank.py` (`screen-k`, `l6a2-ladder`, `mine-ascent`, `mine-t122-approach`, `export-s4-5774`, `export-0fhub`).
- Tests: `venturi/tools/test_us_ttc_t122_hub_bank.py` — run via:
  ```bash
  /workspaces/sm64-combined/sm64-binds/python/.venv/bin/python -m unittest discover -s venturi/tools -p "test_us_ttc_t122_hub_bank.py" -v
  ```
