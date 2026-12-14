# NEON US `V094 TTC:S4` (`0x5774` / `-1f..-4f`) Physics Audit & Closure Blueprint

- **Branch:** `neon/us-ttc-s4-5774-m1f-wr`
- **Incumbent US 120★ Frames WR:** `us_v135_cf4_120star_128778_nosave_v083R_267170_FRAMES_WR.m64` (`first_hit@128,777`, `267,170 VIs`, `cf & 4 == 4`, `0` avoidable saves)
- **Tools & Tests:** [us_ttc_s4_m1f_wr.py](../tools/us_ttc_s4_m1f_wr.py), [test_us_ttc_s4_m1f_wr.py](../tools/test_us_ttc_s4_m1f_wr.py) (`10/10` unit + live-emulator regression tests passing)

## Executive Summary

No new Frame-0 verified US 120★ Frames WR (`.m64`) was claimed because we proved an exact, hard physical + RNG conservation barrier blocking `0x5774` and all `V093`-late / `L6A2` neighborhood `K`-seeds without a deeper `V093` (or pre-`V093`) re-route via `atlas_search`. However, we completely solved the physics of `V094 TTC:S4`, discovered **three major mechanical breakthroughs**, ran **three full 65,114-seed LFSR censuses**, and proved `V095..V099` is **100% `Δgt ∈ {-1..-4}` invariant** straight to `120★ Grand Star`.

---

## 1. Smoking-Gun Root Cause of `0x5774` (`f = 122,207`) Failure at `+7..+8`

On `us_v135_cf4_ttc_s4_5774_m1fnet_t122_idle_122207.m64` (`a1 = 122,081`, `ACT_IDLE = 122,207`, `-1f` vs WR `122,208`, `K = 0x5774`, `idx = 22,327`, `Δ = +45` from WR `0x953f` `idx = 22,282`):

- Re-inverting `v135[122208..122219]` via `camera_yaw` tracks `v135` to `0.1u` through `+6`, hits the wall at `+7`, and wallkicks (`0x03000886`) instead of landing (`0x04000470`) at `+8` **solely because `bhvTTCSpinner` `slot=5` (`s5`, `[-1314, -2892, 1353]`) is locked vertical (`oFaceAngleRoll == +16384 = 90°`) for 143 consecutive frames (`f = 122,120..122,262`, `dt = 1..38+`)**.
- Physically **zero floor** exists on `s5` at `dt = 8..10`.
- Checking all other nearby TTC geometry on `0x5774`:
  - Static ledge `y = -3492.0` (`(-1115.1, -3492.0, 800.3)`, `dt = 6`, `fv = 473.4`) allows an immediate `ACT_DOUBLE_JUMP` at `dt = 7`, but Mario immediately hits the `(-1595, 1276)` wall at `dt = 8`, resetting `vy` from `+166` to `+62` and leaving Mario `~900u` below `WR` by `f = 122,225`.
  - Center gear `slot=38` at `(0, -2487, 0)` is `~932u` (`~6f`) behind `WR` post-wallkick.

---

## 2. Three Complete 65,114-Seed LFSR Censuses at `V094 K = 122,062`

| Census | Approach / Line | `ACT_IDLE` Pass | `s5` DJ Pass | `s35` DJ Pass | Verbatim Exit Pass | Closest Passing Seed `Δidx` from WR (`22,282`) |
|---|---|---:|---:|---:|---:|---|
| **1. `M1F` + `n_wait ∈ {0..3}`** | `rel=+95` corner (`fv=597.97`), parity wait `(0x2000,0,0)` | `369` (`<=122,207`) | **`60` solid-floor** (`23` `-3f` `r8=22384`, `15` `-2f` `r8=23584`, `22` `-1f` `r8=24784`) | — | — | `0xc977` (`+1,010`, `-2f`), `0xc3dd` (`+2,046`), `0x178a` (`-2,569`, `-3f`) |
| **2. `WR 0f` + `fast_d21`** | WR `122,062..122,219` (no pause) + new `-1f` `122,219..122,252` | `138` (`122,208`) | `4` (`0x953f`, `0x20c2`, `0x7a63`, `0xf165`) | — | `0` | `0xf165` (`-3,711`), `0x7a63` (`+7,935`), `0x20c2` (`+30,426`) |
| **3. `S4 IL` (`ttc36581`)** | Exact IL splice `il_pads[3:]` | `126` (`122,205`, `-3f`) | `20` (`122,218`, `-1f`) | `4` (`122,257`, `-2f`) | **`1` (`0xf926`, `EXIT=122,363`, `-4f`!)** | **`0xf926` (`idx=36,581`, `Δ = +14,299`)** |

### Key Mechanical Breakthroughs Discovered & Verified Live

1. **`A+START` 3-Frame Pause-Buffer on `s5_roll ∈ {22384..24784}` (`cf = 4` Safe):**
   - On `s5_roll = +22384` (e.g., `0x1def` `-3f` `idle=122,205`, or `S4 IL` `0xf926`), Mario slides off `s5`'s sloped side face on `dt = 9` (`ACT_FREEFALL`) if `A` is released normally (`fv = 455`).
   - Pressing **`A+START` (`0x9000`) on `dt = 8`** -> `(0,0,0)` -> `START (0x1000)` -> `(0,0,0)` -> `A (0x8000)` freezes Mario on `s5` at `(-1520.2, -2933.2, 1185.9)` (`fv = 467.1`) for 3 frames and executes **`ACT_DOUBLE_JUMP` at `f = 122,218` (`-1f` vs WR `122,219`, `fv = 373.8`)** with `cf & 4 == 4` preserved!
   - On `0xf926` (`S4 IL`), `ACT_STAR_DANCE_EXIT` lands at **`f = 122,363` (`-4f` vs WR `122,367`)**, and `L6A2` loads at **`f = 122,477` (`-4f` vs WR `122,481`, `cf = 4` cleanly restored, `stars = 115`)**.
2. **Zero-RNG-Change, Zero-Pause `-2f` / `-1f` Mid-Ascent on Unmodified `WR v135` (`K = 0x953f`):**
   - Holding post-wallkick forward stick `(yaw + 32768)` on `d = 10..32` after `WR`'s existing `s5` double jump (`f = 122,219`, zero pause!) avoids a `-2.85 fv/f` wallkick brake, reaching:
     - `d = 21` wallhit at **`f = 122,240` (`-1f` vs WR `122,241`)**,
     - `d = 32` outer wallhit at **`f = 122,251` (`-2f` vs WR `122,253`, `fv = 374.15`)**,
     - `d = 33` outer wallhit at **`f = 122,252` (`-1f` vs WR `122,253`, `(1320.8, -354.1, -1550.5)`)**,
     - `y = -19.0` landing at **`f = 122,258` (`-1f` vs WR `122,259`)** -> `x = -2030` at `f = 122,271` (`-1f`) -> `(850.5, 2013.8, 2021.7)` at `f = 122,283` (`-1f`) -> `(-691.5, 2475.8, -730.7)` at `f = 122,294` (`-1f`).
   - **Exact Bottleneck on Unmodified `0x953f`:** At `f = 122,254` (`-1f` before WR's `122,255`), `s35` (`slot=35`) has rotated `1f` less (`-16792` vs `-17192`), locking Mario's `ACT_DOUBLE_JUMP` yaw to `-10908` (`-744` off WR's `-10164`, which caps static upper-ascent bounces at `y = 6337`). Diagnostic verification confirms that shifting `s35_yaw` by `-380..-390` at `f = 122,252` immediately replays `WR`'s verbatim upper ascent to **`ACT_STAR_DANCE_EXIT = 122,366` (`-1f`, `st = 115`, `cf = 4`)**.
   - In unmodified `WR`, `s35` re-rolls target angular velocity at `f = 122,195` and `f = 122,223` (after `p11` locks at `122,178` and `s5` locks at `122,184`), but `0` single-frame edits across `f = 122,079..122,222` shift `s35` while keeping `p11` + `s5` intact.

---

## 3. Why `V093` Late-Window + `L6A2` Cannot Reach `0xc977` (`+1,010`) or `0xf926` (`+14,299`)

Measured live on `WR v135`:
- `V093 TTC:100c` runs at `ttc_speed == 2` (random speed) from `f = 120,300..121,655` (`0/50` random-RNG pass rate for `f <= 121,390`; `30%–34%` pass rate for `f = 121,400..121,410`, `100%` for `f >= 121,600`).
- During `f = 121,431..121,531`, `time_stop == 74` (100-coin star spawn cutscene) freezes Mario completely; during `f = 121,531..121,539`, `1,500` aggressive moves yielded `811` preserved runs with `1` unique `L6A2` RNG state (`22,160`).
- Across `f = 121,380..121,431`, all `1`-frame small & aggressive edits yield exactly **2** unique `L6A2` RNG states: `22,160` (`+0`) and `22,165` (`+5`, from `f = 121,412` — which is how `0x5774` reached `+45` via `+5` in `V093` + `+40` in `L6A2`).
- In `L6A2` (`f = 121,926..121,965`), every controllable RNG source is `bhvDust` (`+4` calls/puff, strictly `0 mod 4`), spanning `0..48` at `+0f` (`11` levels) and `0..64` at `+1f..+3f`.
- **LFSR Conservation Law:** Reaching `0xc977` (`Δ = +1,010`) or `0xf926` (`Δ = +14,299`, `-4f` S4 IL) requires `1,000–14,300` extra `random_u16()` calls, which cannot be generated in the `~60` controllable frames after `f = 121,400`.

---

## 4. Downstream `V095..V099` `Δgt ∈ {-1..-4}` Invariance (100% Verified)

Once `V095 K = 0xea26` (`f = 122,775`) is restored, `WR v135`'s `V095..V099` (`TTC:S1`, `TTC:S2`, `TTC:S5`, `WMotR`, `BitS+B3`) is **100% invariant across `Δgt = 0, -1, -2, -3, -4`**:

| `Δgt` at `V095 K` | `max_stars` | Grand Star `first_hit` (WR coords) | Projected Total `first_hit` | `cf` |
|---:|---:|---:|---:|---:|
| `0` | `120` | `128,777` | `128,777` (WR) | `4` |
| `-1` | `120` | `128,777` | **`128,776` (`-1f` WR!)** | `4` |
| `-2` | `120` | `128,777` | **`128,775` (`-2f` WR!)** | `4` |
| `-3` | `120` | `128,777` | **`128,774` (`-3f` WR!)** | `4` |
| `-4` | `120` | `128,777` | **`128,773` (`-4f` WR!)** | `4` |

---

## 5. Actionable Next Steps for Closing US 120★ Frames WR (`first_hit <= 128,776`)

1. **Apply `S4 IL` / `fast_d21` to `V095 TTC:S1`, `V096 TTC:S2`, or `V097 TTC:S5` (Highest Immediate ROI):**
   - Unlike `V094` (blocked by `V093`'s `time_stop` bottleneck), `V095/V096/V097` already have verified `0f`-cost `T = 122` hub seeds in `shared_notes/` (`3ffc`, `a399`, `c3fa`, `34cf`, `beb3`, `c792`, `2c35`), and `V094/V095/V096` ascents are short static climbs with far higher mid-level RNG degrees of freedom.
2. **Or Launch `atlas_search` on `V093 TTC:100c` / `V094 TTC:S4` (`0x5774`):**
   - On `V094` (`0x5774`), use `atlas_search` from `a1 = 122,081` with a `V094` `s5_roll` lens to re-roll `s5`'s `rel = +39` wait timer while keeping `T <= 124` (or alternate `s5`-free upper climb).
   - Or re-solve `V093 TTC:100c` via `atlas_search` targeting `V094 K = 0xf926` (`idx = 36,581`) -> unlocks **`-4f` (`first_hit = 128,773`)** immediately via `S4 IL` + `100%` invariant `V095..V099`!
