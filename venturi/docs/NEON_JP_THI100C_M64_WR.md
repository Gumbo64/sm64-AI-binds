# JP 120★ `-64f` (`0 mod 64`) WR Blueprint via `V071 THI:100c+S3` (`cf & 4 == 4`)

**Branch:** `neon/jp-thi100c-m64-wr` (worktree `/tmp/squad_wt/wt-neon-jp-thi64`)  
**Tool & Tests:** `venturi/tools/jp_thi100c_m64.py`, `venturi/tools/test_jp_thi100c_m64.py`  
**Live JP Incumbent:** `jp_v136_astra_cf4_120star_129176_268096vi.m64` (`first_hit@129,176`, `268,096 VIs`)  
**True `cf=4` Carrier Base:** `neon_jp_v136_truecf4_m29f_93star_103580_PREFIX.m64` (`-29f` at `93★`, `cf0_post200 = 0`, bit-identical `V071` cave return `rng=0xab09` at `f=96,607`, `-16f` pre-THI + `-13f` `V074 SL:S1`)

---

## 1. Exact `+121f` Attribution of `V071 THI:100c+S3` (`jp_v136` vs `us_v135`)

`jp_v136` (`2,716f`) and `us_v135` (`2,595f`) are **100% bit-identical in inputs and RNG** through `L13A2 -> L13A1 -> L13A3 -> L13A1` cave return (`jp f=96,623` / `us f=95,529`, `rng=0xab09`) all the way to `rel=206` (`dlg=9`, `rng=0x522a`, `pos=(-1904.6, -511.0, 2775.9)`).

| Sub-segment (rel to cave return) | JP (`jp_v136`) | US (`us_v135`) | Delta | Class |
|---|---:|---:|---:|---|
| `dlg=9` race start (`!BUGFIX_DIALOG_TIME_STOP` +73.2u west slide) | `rel 206..285` (79f) | `rel 206..280` (74f) | **`+5f`** | Non-playable JP ROM floor |
| Race countdown (`rng=0xdae7` identical) | `rel 285..352` (67f) | `rel 280..347` (67f) | `0f` | Tied |
| 2 giant Goombas (`66c -> 76c`) | `rel 352..440` (88f) | `rel 347..419` (72f) | **`+16f`** | Playable slack |
| Goombas → Overhang BLJ launch (`76c -> BLJ`, incl. 17f `ACT_BRAKING_STOP` + 11f `ACT_IDLE`) | `rel 440..580` (140f) | `rel 419..471` (52f) | **`+88f`** | Playable slack |
| Overhang BLJ (`54f` -> bit-identical `c=80` state `fv=-263.26, yaw=3178`) | `rel 580..634` (54f) | `rel 471..525` (54f) | `0f` | Tied |
| Post-BLJ (`c=80 -> dlg=31`) | `rel 634..1049` (415f) | `rel 525..944` (419f) | **`-4f`** | Playable |
| `dlg=31` race win | `70f` | `65f` | **`+5f`** | Non-playable JP ROM floor |
| Shared star-spawn cutscene + 100c grab | `122f` | `122f` | `0f` | Tied |
| `dlg=13` 100c `STAR_DANCE_NO_EXIT` | `32f` | `21f` | **`+11f`** | Non-playable JP ROM floor |
| Exit to `L6` (`rel=1487` JP vs `1366` US) | `115f` | `115f` | `0f` | Tied |
| **Total** | **`2,716f`** | **`2,595f`** | **`+121f`** | **`+21f` ROM floor + `+100f` playable** |

---

## 2. Existing Disk Donor Audit

- **`astra_jp_v136_thi100c_86star_97773_ONLY_s3_late.m64` (`86★@97,773`, `-91f` on Star 86):** **REJECTED (cost-deferral trap).** Skips `dlg=31` before 100c, forcing an unshared second star-spawn cutscene + dialog after 100c (`>= +145f` slower at Star 87).
- **`jp_v104_thi_m64f_sl_entry_0xd627_93star_CANDIDATE.m64` / `jp_thi100c_s3_v82_m40f_98290.m64`:** Identical `2,387f` in-course `V071` already baked into `jp_v136`.
- **`neon_jp_v136_truecf4_m29f_93star_103580_PREFIX.m64`:** **VERIFIED CARRIER.** Saves `-16f` pre-THI + `-13f` in `V074 SL:S1` (`-29f` at `93★`, `cf0_post200 = 0`), reducing the required `V071` savings to **only `-35f`** (`-29f - 35f = -64f`) to hit `0 mod 64` at `V078 SL:100c`!

---

## 3. Physics Findings Inside `V071` (Why Direct Replay Cannot Close `c=80 -> 87★` Without `atlas_search`)

1. **Direct US `rel=347..944` copy fails at Goomba `slot=30`:** JP `!BUGFIX_DIALOG_TIME_STOP` slides Mario `73.2u` west during `dlg=9` (`rel 206->207`), and the `+5f` longer dialog moves giant Goomba `slot=30` `145u` west / `183u` south (`[-3557, 2784]` vs US `[-3412, 2967]`), causing the US ground-pound shockwave to miss.
2. **Three coupled post-BLJ dynamical windows (`K` = frames saved at BLJ launch):**
   - **`K = 24..35`:** Mario collides with **Koopa-the-Quick** on the hill slope (`(-4948, -1310)`) at `BLJ+65`, deflecting Mario `62u`.
   - **`K = 1..50`:** **Bowling ball 85** (`bhv 0x007f8590`) hits Mario on the bridge at `c80+22`. Only **`K = 0`** and **`K = 52..72`** clear every bowling ball cleanly and reach `c=85` exactly `K` frames early.
   - **`K = 52..72`:** Early BLJ places Mario `> 10,000u` ahead of Koopa, activating **Koopa rubber-banding** up to `fv = 73` across the bridge and advancing Koopa's flag arrival from `rel=1043` (`jp_v136`) to `rel=960` (`-83f`, Mario at flag) or `rel=942` (`-101f`, Mario collecting coins `90..95` `> 1500u` away). However, **giant Goomba `slot=136`** (`[7077, -1535, -4623]`) is in a shifted patrol phase and intercepts verbatim `jp_pads[97257:]` at `c80+232`, so the post-`c85` island route (`c=85 -> 95 -> dlg=31 -> 87★`) requires `atlas_search` (we strictly obeyed `AGENTS.md`: zero standalone searchers, zero `atlas_search` execution by this worker).
3. **Zero-RAM-edit analytical Goomba→BLJ dash (`rel=438..503`):** A 4-frame U-turn arc (`|dyaw| < 16384`, avoiding `ACT_TURNING_AROUND`) + `dive1 -> rollout1 -> dive2 -> rollout2` with air-braking + `R` (`cf=4`) covers the `2,274u` flat-ground approach in **65 frames** (`-62f` inside `V071`, **`-78f` cumulative** stacked on `neon_m29f`, `cf0_post200 = 0`), and we verified zero-RAM-edit execution of all 12 overhang BLJ hops (`fv = -386.3 -> -263.20`).

---

## 4. Downstream `V072..V078` Census at `Δgt = -64` (`jp_v136`, 256 seeds, `exit-tol=0f`)

| Visit | Pass Rate | Notes |
|---|---:|---|
| `V072 THI:S6` | `122/256 (47.66%)` | Easy 0f manip in `V071` exit / hub |
| `V073 THI:S5` | `25/256 (9.77%)` | Easy 0f manip in `V072` / hub |
| `V074 SL:S1` | **`256/256 (100.00%)`** | Snow course — 100% seed-invariant! |
| `V075 SL:S3` | **`256/256 (100.00%)`** | Snow course — 100% seed-invariant! |
| `V076 SL:S4` | **`256/256 (100.00%)`** | Snow course — 100% seed-invariant! |
| `V077 SL:S2` | **`256/256 (100.00%)`** | Snow course — 100% seed-invariant! |
| `V078 SL:100c` | `0/256 (0.00%)` | Needle `0x3f3e` (`L10A2`) / `0x8ffb` (`L10A1`); 84.38% diverge at `f104,672`. Dial at `0f` via `midlevel-0f` (`stick1`/`wiggle2`/hub) across the 4 100%-invariant snow visits `V074..V077`! |

---

## 5. Frame-0 Verified `cf=4` Prefixes Saved in `shared_notes/`

Both prefixes passed `python3 tools/venturi_cli.py verify FILE --rom jp --expect-stars 85` (`RESULT PASS`, `ZERO RAM edits`, `canonical=True`, `cf0_post200 = 0`):

1. **`runs/ds_swarm/shared_notes/neon_jp_v137_thi_pregoomba_m16f_85star_96959_cf4_PREFIX.m64`**
   - `96,959f` (`-16f` vs `jp_v136` `f=96,975`), `85★` (`first_hit@95,264`), `66c`, `L13A1`, `rng=0xdae7`, `cf=4`, `cf0_post200=0`.
   - Positioned right after the `dlg=9` countdown (`rel=352`) so `atlas_search` guided by `us_v135` can capture the full `+100f` playable slack (`+16f` Goombas + `+88f` dash/BLJ).
2. **`runs/ds_swarm/shared_notes/neon_jp_v137_thi_goomba_dash_m78f_85star_97110_cf4_PREFIX.m64`**
   - `97,110f` (**`-78f` cumulative** vs `jp_v136` `f=97,188` = `-16f` pre-THI + `-62f` inside `V071`), `85★` (`first_hit@95,264`), `76c`, `L13A1`, `pos=(-2470.408, -511.0, 4637.004)`, `cf=4`, `cf0_post200=0`.
   - Already past both giant Goombas and the 2,274u dash, landed right at the overhang BLJ staging zone.

---

## 6. Exact `--dry-run`-Verified `atlas_search` Handoff Commands (Atlas Audited: `0f` root fallthrough, `0` dead/flicker `RngLens`, all 5 THI `RngLens` `[OK]`)

Run from `sm64-AI-binds/venturi/` (both passed `venturi_cli.py run ... --dry-run` with auto `--guide-rom baserom.us.z64` and `OSS_GPU_SIDECAR=127.0.0.1:18099`):

```bash
# Option A (Recommended — captures full +100f playable slack -> up to -116f cumulative):
python3 tools/venturi_cli.py run engine/atlases/star120_jp.json 10 \
  --rom jp --threads 16 \
  --seed runs/ds_swarm/shared_notes/neon_jp_v137_thi_pregoomba_m16f_85star_96959_cf4_PREFIX.m64 \
  --out runs/neon_v071_us_guided_full \
  --trial-from 96959 --trial-goal stars:87+THI:3+THI:7 --expect-stars 87 -- \
  --guide-m64 runs/ds_swarm/shared_notes/us_v135_cf4_120star_128778_nosave_FRAMES_WR.m64 \
  --guide-from 95876 --guide-to 96900 --max-save-mb 256

# Option B (Starts at -78f right at the BLJ overhang):
python3 tools/venturi_cli.py run engine/atlases/star120_jp.json 10 \
  --rom jp --threads 16 \
  --seed runs/ds_swarm/shared_notes/neon_jp_v137_thi_goomba_dash_m78f_85star_97110_cf4_PREFIX.m64 \
  --out runs/neon_v071_m78f_blj_to_87 \
  --trial-from 97110 --trial-goal stars:87+THI:3+THI:7 --expect-stars 87 -- \
  --guide-m64 runs/ds_swarm/shared_notes/us_v135_cf4_120star_128778_nosave_FRAMES_WR.m64 \
  --guide-from 95995 --guide-to 96900 --max-save-mb 256
```

**Closing sequence once `87★` exports at `<= 97,944f` (`<= -51f` vs `jp_v136` `97,995`, i.e., `<= -64f` after `neon_m29f`'s `-13f` `V074 SL:S1`!):**
1. Pad `V071..V073` castle hub / selector frames so `V078 SL:100c` entry lands at exact **`Δ = -64f` (`0 mod 64`)** (`f=103,848` `L10A2`, `cf & 4 == 4`).
2. Run `venturi_cli.py midlevel-0f` (`stick1`/`wiggle2` across `V074..V077` 100%-invariant snow visits + hubs) to hit `V078 SL:100c` needle `0x3f3e` (`L10A2`) / `0x8ffb` (`L10A1`).
3. Append `jp_v136[103976:]` (`V078..V099` through Grand Star at **`129,112f`**, `-64f` vs `jp_v136` `129,176f`), verify with `venturi_cli.py verify --rom jp --expect-stars 120 --expect-grand-star`, and score with deterministic `vi_scorer.py` (`"deterministic": true`, blank EEPROM).
