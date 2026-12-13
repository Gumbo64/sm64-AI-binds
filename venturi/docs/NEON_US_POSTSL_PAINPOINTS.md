# Neon US Post-SL Audit & Micro-WR Report (`V083..V099`)

Branch: `neon/us-postsl-micro-wr`  
Baselines audited (`cf & 4 == 4`, Frame-0 PASS, deterministic `libmupen64plus` VI):
- **US Frames WR:** `runs/ds_swarm/shared_notes/us_v135_cf4_120star_128778_nosave_FRAMES_WR.m64` (`first_hit@128,777`, `267,172 VIs`, `lag 9,616`)
- **US VI WR:** `runs/ds_swarm/shared_notes/us_v135_cf4_120star_128779_nosave_VI_WR.m64` (`first_hit@128,778`, `267,163 VIs`, `lag 9,605`)

No `atlas_search` process was launched (`--dry-run` only), no RAM edits appear in any exported `.m64`, and all reported recordings preserve `cf & 4 == 4` and pass Frame-0 verification.

---

## 1. Headlines & Verified Deliverables

1. **New Strictly-Better US 120-Star Frames WR (`128,778f / 267,170 VIs`, `-2 VIs` at `0f` cost):**
   - Root-caused the entire `1f / 9 VI` divergence between `FRAMES_WR` and `VI_WR` to **11 alternating-frame lag spikes inside `V083 WDW:S6`** (`f=109,137..109,167`, `lag 97` vs `86`; every other visit `V081..V099` is `+0f / +0 VI / +0 lag`).
   - Applying a single camera-only `R` toggle at `f=108,947` with exact stick re-inversion (`lag_postprocess.py`, 254 changed pads, `end_dp=0.0`, bit-exact `V083` exit `rng=0xf036` and Grand Star `rng=0xe553`, `0` avoidable EEPROM saves) cuts `V083` from `1,689 -> 1,687 VIs` and full-run deterministic VIs from **`267,172 -> 267,170 VIs`** (`"deterministic": true`, `gt_alignment_ok=True`).
   - Saved in `runs/ds_swarm/shared_notes/`:
     - Canonical: `us_v135_cf4_120star_128778_nosave_v083R_267170_FRAMES_WR.m64` (`516,136` bytes, Frame-0 PASS `first_hit@128,777`)
     - Mupen64Plus `+1f` boot twin: `us_v135_cf4_120star_128778_nosave_v083R_267170_FRAMES_WR-mupen64plus.m64` (`516,140` bytes)
     - Deterministic VI report: `us_v135_cf4_120star_128778_nosave_v083R_267170_FRAMES_WR_vi.json`
2. **Three Frame-0 Verified `0f`-Hub TTC `+117` Fast-Draw `--seed` `.m64` Prefixes + `--dry-run`-Verified Search Commands:**
   - `us_v135_cf4_ttc_s4_9071_0fhub_seed_122118.m64` (`V094 TTC:S4`, `K=0x9071`, 1-frame hub edit `f=121,932 -> (0,-8,67)`, `IL launch +117`, `cf=4`, Frame-0 PASS)
   - `us_v135_cf4_ttc_s4_d218_0fhub_seed_122118.m64` (`V094 TTC:S4`, `K=0xd218`, 3-frame hub walkdust edit `f=121,935..121,938`, `IL launch +117`, `cf=4`, Frame-0 PASS)
   - `us_v135_cf4_ttc_s2_34cf_0fhub_seed_123420.m64` (`V096 TTC:S2`, `K=0x34cf`, 1-frame hub edit `f=123,234 -> (0,-8,63)`, `IL launch +117`, `cf=4`, Frame-0 PASS)
   - Also confirmed fresh-probe `0f`-hub `(42,0)` first-draw seed `0xb050` on zero-stitching `V097 TTC:S5`.
3. **Complete 16-Visit Post-SL Audit (`V084..V099`) & Zero-Gate Endgame Ceilings:**
   - All 18 painting/clock entries in `V080..V099` are already at the `44f` act-select floor.
   - Confirmed zero un-spliced faster US post-SL segments exist in `runs/` or `runs/gpu_gates/dag_us.sqlite` (`us_v134_endgame`, `us_v135_ttc`, `us_v136_rr`, `us_v137_ttc_s5`, `us_v140_ttc_s5_v2` all tie `v135`).
   - Dissected the exact mechanical ceilings on the two closest `-1f` zero-gate endgame frontiers: **Endless Stairs BLJ into BitS pit (`0.17u` / `0.66 u/f` from `-1f`)** and **Bowser 3 Grand Star grab (`147.3u` single-frame speed-zeroing barrier)**.

---

## 2. Why `FRAMES_WR` (`128,778f / 267,172 VIs`) Lost 9 VIs to `VI_WR` (`128,779f / 267,163 VIs`)

Deterministic `vi_scorer.py` comparison (`"deterministic": true`, `gt_align=True`) across `V081..V099`:
- Every visit except `V083 WDW:S6` has `+0f / +0 VI / +0 lag`.
- `V083 WDW:S6`:
  - `FRAMES_WR` (`128,778f`): `796f / 1,689 VIs (lag 97)` — `sel = 44f` (`f=108,821` deleted)
  - `VI_WR` (`128,779f`): `797f / 1,680 VIs (lag 86)` — `sel = 45f`
  - **New `v083R` (`128,778f`)**: `796f / 1,687 VIs (lag 95)` — **`-2 VIs` at `0f` cost**

Per-frame N64 `vi_delta >= 3` spikes inside `V083`:
- `VI_WR`: **0 gameplay spikes** (only the 5 transition frames `108805, 108821, 108850, 109205, 109350` = `86` lag VIs).
- `FRAMES_WR`: the same 5 transitions (`86` lag VIs) **plus 11 single-VI spikes on alternating odd frames** `109137, 109139, 109141, 109149, 109151, 109153, 109155, 109161, 109163, 109165, 109167` during the WDW elevator BLJ (`act=0x00000479`).
- **Mechanism:** Deleting `f=108,821` flipped `gGlobalTimer % 2` parity inside `V083`. The 2-frame BLJ landing-dust burst aligned with SM64's 2-frame periodic object/water updates, raising active objects from `205/224` (`VI_WR`) to `209/226` (`FRAMES_WR`, confirmed unchanged when restoring `VI_WR`'s `in_rng=0xf0b9`).
- **Camera-only sweep (`lag_postprocess.py` on `V083`, 9 genuine camera-changing exact candidates):**
  - `t=108,947 +R` (`changed=254`, Mario cam, `cy=-17278..-32066 -> +24254` during BLJ): **`1,687 VIs (-2 VIs)`** -> accepted & full-run verified (`267,170 VIs`).
  - `t=109,096 +C_RIGHT` (`+6 VIs`), `t=109,096 +C_DOWN` (`+3 VIs`); all other 6 candidates `+0 VIs`.
  - Turning away via `+C_LEFT` at `109,096` / `109,133` currently misses the Downtown PU BLJ angle during stick re-inversion; a manual PU-BLJ angle recovery after `+C_LEFT` could recover more of the remaining 9 lag VIs at `128,778f`.

---

## 3. Full Post-SL Visit Ledger (`us_v135` `128,778f`)

Measured via `tools/us_postsl_audit.py audit` + deterministic `vi_scorer.py`:

| Visit | Course | Frames (`start..end`) | Tot | Hub | Sel | Play | Exit-G | Fall | Idle | Bonk | VIs | Lag | Notes |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|
| V080 | WDW:S1 | `105828..107177` | 1349 | 430 | 44 | 875 | 116 | 2 | 4 | 0 | 2782 | 84 | pre-WDW:100c |
| V081 | WDW:S2 | `107177..107931` | 754 | 251 | 44 | 459 | 117 | 3 | 1 | 0 | 1592 | 84 | low painting |
| V082 | WDW:S3 | `107931..108554` | 623 | 252 | 44 | 327 | 113 | 0 | 1 | 0 | 1330 | 84 | high painting (+1f water) |
| V083 | WDW:S6 | `108554..109350` | 796 | 252 | 44 | 500 | 113 | 0 | 2 | 0 | **1687** | **95** | `-2 VIs` via `R@108947` (was `1689/97`) |
| V084 | WDW:100c+S4 | `109350..111439` | 2089 | 252 | 44 | 1793 | 116 | 4 | 5 | 2 | 4264 | 86 | high painting; pre-RR needle |
| V085 | WDW:S5 | `111439..112209` | 770 | 251 | 44 | 475 | 116 | 2 | 1 | 0 | 1624 | 84 | pre-RR needle |
| V086 | RR:100c+S6+Toad | `112209..115067` | 2858 | 744 | 44 | 2070 | 116 | 4 | 10 | 3 | 5802 | 86 | 1f ledge; RNG needle (`0/32`) |
| V087 | RR:S2 | `115067..116125` | 1058 | 273 | 44 | 741 | 115 | 1 | 1 | 3 | 2201 | 85 | carpet-cycle gated |
| V088 | RR:S4 | `116125..116870` | 745 | 273 | 44 | 428 | **120** | **6** | 1 | 3 | 1575 | 85 | 6f fall (`25.3u` left on final frame) |
| V089 | RR:S1 | `116870..117727` | 857 | 273 | 44 | 540 | 115 | 1 | 1 | 3 | 1799 | 85 | `-4f` banked vs `7310M` |
| V090 | RR:S3 | `117727..118719` | 992 | 273 | 44 | 675 | 117 | 3 | 2 | 3 | 2069 | 85 | `8/8` invariant |
| V091 | RR:S5 | `118719..119397` | 678 | 273 | 44 | 361 | **118** | **4** | 1 | 3 | 1441 | 85 | 4f fall (`23.6u` left); `8/8` invariant |
| V092 | TTC:S3 | `119397..120030` | 633 | 321 | 44 | 268 | 116 | 2 | 1 | 0 | 1347 | 81 | no BLJ ladder |
| V093 | TTC:100c+S6 | `120030..121768` | 1738 | 267 | 44 | 1427 | 113 | 1 | 6 | 1 | 3557 | 81 | opening already `+122` IL-optimal |
| V094 | TTC:S4 | `121768..122481` | 713 | 267 | 44 | 402 | 115 | 1 | 2 | 1 | 1507 | 81 | launch `+125`; **`+117` seeds `9071`,`d218` ready** |
| V095 | TTC:S1 | `122481..123070` | 589 | 267 | 44 | 278 | 117 | 3 | 2 | 1 | 1259 | 81 | launch `+124` (IL `+122`) |
| V096 | TTC:S2 | `123070..123672` | 602 | 267 | 44 | 291 | 113 | 0 | 3 | 1 | 1285 | 81 | launch `+123`; **`+117` seed `34cf` ready** |
| V097 | TTC:S5 | `123672..124303` | 631 | 267 | 44 | 320 | 116 | 2 | 3 | 1 | 1343 | 81 | launch `+123`; **0-stitching**; `(42,0)` seed `b050` |
| V098 | WMotR | `124303..125778` | 1475 | 270 | 0 | 1205 | 116 | 2 | 1 | 0 | 3019 | 69 | `-21f` banked; **0-gate** |
| V099 | BitS+B3 | `125778..128777` | 2999 | 424 | 0 | 2575 | — | 3 | 9 | **3** | 6066 | 66 | **0-gate**; see section 4 |

---

## 4. Zero-Gate Endgame Pain-Point Dissection (`V098 WMotR`, `V099 Hub + BitS + Bowser 3`)

Every single frame saved after `f=124,303` (`V098..V099`) cascades 1:1 directly to Grand Star with **zero RNG/GT gates**.

### 4.1 `V099 Hub (WMotR -> BitS)`: Endless Stairs BLJ Pit-Drop Frontier (`0.17u` from `-1f`!)
- At `f=126,176` (`y=5018.0`), `7310M` jumps into the BitS pit with `fv=-657.1`, producing `vy = 42.0 + fv/4.0 = -122.3` (`f=126,177: y=4895.7`), then `-75.0` terminal velocity (`f=126,178: y=4820.7` — only `7.7u` above the `y=4813.0` warp trigger, delaying `0x1300` to `f=126,179` / `BitS @ f=126,202`).
- **Exact `-1f` threshold (`BitS @ f=126,201` -> `first_hit@128,776`):** `fv <= -688.0` at `f=126,176` (`vy <= -130.0`, `5018 - 130 - 75 = 4813.0`).
- **Measured progress:** Removing 2% `ACT_LONG_JUMP_LAND` stick friction on `f=126,165` and `f=126,173` plus BLJ stick tweaks (`f=126,160/166/168`) achieved **`fv = -689.54` at `f=126,173`** (`y=5018.0`), which decays by `2 x 1.1` in `ACT_WALKING` to **`fv = -687.34` at `f=126,176` (`0.66 u/f` / `0.17u` shy of `-1f`!)**. Above `|-690.0|` at `yaw 1835..1982`, Mario clips the stair step wall.
- **Also measured:** An extra `A+Z` BLJ on `f=126,173` (at `y=5018.0`) launches Mario at `fv=-1031.96`, passing `z=-3192.6` on `f=126,175` (1f early) but misses `x=-266` (`x=-640`). Both lines are ideal `--corridor off` micro-stage targets (`f=126,112..126,202`).
- **Stairs BLJ turnaround (`f=126,112..126,116`):** Confirmed why `7310M` spends 3f (`0x0c000232 -> WALKING(1.1) -> DECELERATING(0.1) -> ACT_IDLE`): `ACT_WALKING` from `0x0c000232` only turns `2048`/frame, whereas `ACT_IDLE` snaps `180°` immediately; no stick magnitude tested skipped `DECELERATING`.

### 4.2 `V099 Bowser 3`: Grand Star Grab Floor & Exact `-1f` Mechanism
- **Grand Star hitbox (`s[101]`):** `pos=(11.4, 507.0, 6.4)`, `hitboxRadius=160.0` (+ Mario `37.0` = `197.0u`), `hitboxHeight=100.0`, `hitboxDownOffset=0.0`, tangible (`int=0`) from `f=128,760` (`14f` before cutscene end `f=128,774`). Mario grabs on the frame after reaching `dist_xz < 197.0` and `y > 347.0`.
- **DIAGNOSTIC WASM proof:** Starting `f=128,774` at `dist_xz < 197.0` with `fv > -8.0` and pressing `A` reaches `y >= 347.1` on `f=128,775` and triggers **`ACT_JUMBO_STAR_CUTSCENE` at `f=128,776` (`-1f`)**.
- **Exact barrier:** Bowser (`obj[0]` at `(-923.4, 307.0, -458.8)`) triggers `sa=10` at `f=128,482` strictly for `R < 700.0` (`695 PASS / 700 FAIL`; `7310M` clips `698.6u`), leaving `>= 344.3u` to `(11.4, 6.4)`. Entering `0x20001306` any later than `f=128,483` delays `out_dlg = in_dlg + 291` 1:1. Reaching `dist_xz < 197.0` on `f=128,483` therefore requires moving `>= 147.3u` on the single frame `f=128,482 -> 128,483` **and** finishing that frame grounded with `fv > -8.0`. No standard negative-speed landing action zeroes `fv` at `|fv| >= 148`, locking `f=128,777` for the current 3rd throw.

### 4.3 `V099 BitS` (`f=126,202..127,670`) & `V098 WMotR` (`f=124,573..125,778`)
- **`BitS` top approach (`f=127,415..127,433`):** 18f on static geometry after Star 120 spawns (`STAR[134]` already tangible at `f=127,400`), including `6f` `ACT_LONG_JUMP_LAND`, `1f` `ACT_IDLE` (`f=127,422`), and `10f` slow walking before the sideflip wall-clip (`x=47.9 -> -8.0`) up to `y=6419`.
- **`BitS` Star 120 -> Pipe (`f=127,616..127,647`):** 31f from Star 120 dance end `(350.4, 6447.0, -6683.3)` to pipe `obj[98]` `(351.0, 6652.0, -6030.0, hr=50, hh=50)`, ending with a 3-frame wall bonk (`0x010208b0` at `f=127,644..127,646`). Simple release/dive/GP tweaks kept `f=127,647`; a full route rewrite (`--corridor off`) is needed to beat 31f.
- **`WMotR` (`V098`):** Star 119 sits at `(-160, 1950, -470)` (`281u` above floor `1669`), forcing the jump + 1f ground-pound grab (`f=125,661`) + 2f `0x1904` fall (`125,662..125,663`). Zero idle/bonk fat.

---

## 5. Ready-to-Launch `atlas_search` Commands (`--dry-run` Verified)

All commands below were validated with `venturi_cli.py run ... --dry-run` (`DRY RUN (all checks passed; nothing launched)`). Run from `venturi/` (remove `--dry-run`, omit `--no-gpu` on host to auto-link `:18099`):

```bash
SHARED=runs/ds_swarm/shared_notes
WR=$SHARED/us_v135_cf4_120star_128778_nosave_v083R_267170_FRAMES_WR.m64

# 1. V094 TTC:S4 on 0f-hub +117 fast-draw seed K=0x9071 (WR grab f122366 -> target <= f122358, -6..-8f)
python3 tools/venturi_cli.py run engine/atlases/star120_us.json 10 --rom us --threads 16 \
  --seed $SHARED/us_v135_cf4_ttc_s4_9071_0fhub_seed_122118.m64 \
  --out runs/neon_ttc_s4_9071_117 \
  --trial-from 122118 --trial-goal stars:115+TTC:4 --expect-stars 115 \
  -- --guide-m64 $WR --guide-from 122118 --guide-to 122366 --max-save-mb 256

# 2. V094 TTC:S4 on 0f-hub +117 fast-draw seed K=0xd218 (alternate ascent RNG)
python3 tools/venturi_cli.py run engine/atlases/star120_us.json 10 --rom us --threads 16 \
  --seed $SHARED/us_v135_cf4_ttc_s4_d218_0fhub_seed_122118.m64 \
  --out runs/neon_ttc_s4_d218_117 \
  --trial-from 122118 --trial-goal stars:115+TTC:4 --expect-stars 115 \
  -- --guide-m64 $WR --guide-from 122118 --guide-to 122366 --max-save-mb 256

# 3. V096 TTC:S2 on 0f-hub +117 fast-draw seed K=0x34cf (WR grab f123559 -> target <= f123551, -6..-8f)
python3 tools/venturi_cli.py run engine/atlases/star120_us.json 10 --rom us --threads 16 \
  --seed $SHARED/us_v135_cf4_ttc_s2_34cf_0fhub_seed_123420.m64 \
  --out runs/neon_ttc_s2_34cf_117 \
  --trial-from 123420 --trial-goal stars:117+TTC:2 --expect-stars 117 \
  -- --guide-m64 $WR --guide-from 123420 --guide-to 123559 --max-save-mb 256
```

### Reproduce Audit, Seeds & Unit Tests
```bash
PY=/workspaces/sm64-combined/sm64-binds/python/.venv/bin/python
$PY -m unittest -v tools/test_us_postsl_audit.py
$PY tools/us_postsl_audit.py audit runs/ds_swarm/shared_notes/us_v135_cf4_120star_128778_nosave_v083R_267170_FRAMES_WR.m64
$PY tools/us_postsl_audit.py build-ttc-seeds runs/ds_swarm/shared_notes/us_v135_cf4_120star_128778_nosave_FRAMES_WR.m64 --out-dir /tmp/ttc_seeds
```
