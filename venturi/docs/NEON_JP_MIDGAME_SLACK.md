# JP v136 Midgame Slack Dissection, Donor Splices & `-64f` Bundle Plan

**Branch:** `neon/jp-ccm-wf-lll-slack` · **Date:** 2026-12-13 · **Method:** Pure Python/WASM Frame-0 replay & controller-only splices (no `atlas_search`, no `cargo`, zero RAM edits in any saved `.m64`, `cf & 4 == 4` preserved across all spliced spans).

- **JP WR baseline:** `jp_v136_astra_cf4_120star_129176_268096vi.m64` (`first_hit@129,176`, SHA-256 `51816a60…404f`)
- **US WR reference:** `us_v135_cf4_120star_128778_nosave_FRAMES_WR.m64` (`first_hit@128,777`, SHA-256 `15061939…6fc0`)

---

## 1. Executive Summary & Headline Findings

1. **`V011 WF:S1` (`+23f` raw) is 100% irreducible JP ROM dialog floor — `0f` playable slack.**
   - Frame-by-frame dissection proves every single frame of the `+23f` gap is engine/text floor:
     * Dialog 30 (Lakitu intro): JP 3 pages (`43f`) vs US 4 pages (`48f`) = **`-5f`** (JP faster; optimal mash on every `ds=1` frame).
     * Tower climb (`rel 78..278` JP vs `83..283` US): `200f` vs `200f` = **`0f`**.
     * Dialog 114 (Whomp King intro): JP 4 pages (`54f`) vs US 3 pages (`39f`) = **`+15f`**, plus **`+1f` JP `time_stop=66` pre-frame** before entering `0x20001306` (`!BUGFIX_DIALOG_TIME_STOP`).
     * Whomp King fight (`rel 367..683` JP vs `356..672` US): `316f` vs `316f` = **`0f`**.
     * Dialog 115 (Whomp King defeat): JP 2 pages (`32f`) vs US 1 page (`21f`) = **`+11f`**, plus **`+1f` JP `time_stop=66` pre-frame**.
     * Star spawn & grab (`rel 750..883` JP vs `727..860` US): `133f` vs `133f` = **`0f`**.
     * **Sum:** `-5 + 0 + 16 + 0 + 12 + 0 = +23f` exact. **Do NOT run `atlas_search` on `V011 WF:S1`.**
2. **Universal `VERSION_JP` NPC-dialog `+1f` pre-frame law confirmed across all visits:**
   - Every NPC dialog (`0x20001306`) on JP spends **1 extra frame** with `time_stop=66` while Mario remains in his prior movement action before transitioning to `0x20001306` (`V002` Dialog 55, `V003` Dialog 58, `V011` Dialogs 114 & 115, `V019` Dialogs 5 & 7).
   - Every 100-coin star (`DIALOG_013`) adds an irreducible **`+11f`** (`STAR_DANCE_NO_EXIT` `126f` vs `115f`: `dialog=13` takes `32f` on JP vs `21f` on US).
3. **Three Frame-0 verified faster JP prefixes built & saved to `shared_notes/` (zero RAM edits, `cf & 4 == 4`):**
   - **`jp_v136_neon_m29f_cf4_93star_103580_PREFIX.m64`** — **93★ `first_hit@103,580`** (**`-29f`** vs JP WR `103,609`, **`-13f`** faster than prior best 93★ prefix `103,593`!). Stacks `m16_93` (`V029 DDD -9f cf=4` + `V037 HMC sel -7f`) + `astra_sl13` (`V074 SL:S1 -13f`) cleanly at the bit-identical `f100,876 / f100,892` castle landing (`rng=0x12e6`, `cf=4`). Ends right at `V078 SL:100c` spawn (`f103,991`).
   - **`jp_v136_neon_m24f_lll8_cf4_62star_71201_PREFIX.m64`** — **62★ `first_hit@71,201`** (**`-24f`** vs JP WR `71,225`). Splices the existing verified JP donor `lll_100c_v62b_rebased129270_minus8f_59star_68677.m64` (`V048 LLL:100c` Area 1 **`-8f`**, bit-identical entry `rng=0x3c6b` / `0x11c7`, `gt%8=0`, `cf=4`) onto `m16_93`, clearing `V048..V051` through `62★` and landing at `V052 SSL:100c` load (`f71,561`) with **`gt%32 = 10`** (inside the measured `20/32` passing window!).
   - **`jp_v136_neon_m8f_lll8_cf4_62star_71217_PREFIX.m64`** — **62★ `first_hit@71,217`** (**`-8f`** vs JP WR `71,225`). Clean standalone splice of `V048 LLL:100c -8f` onto `jp_v136`.
4. **Full 32-residue `V052 SSL:100c` phase window measured (`20/32` pass):**
   - Passing residues at `V052` load (`f71,585`, base `gt%32 = 2`): **`gt % 32 ∈ [1..20]`** (`D mod 32 ∈ {-31..-14, -1, 0}`).
   - `D ∈ {-16, -24, -32, -48, -56, -64}` ALL pass `SSL:100c`; `D ≡ -8 (mod 32)` (`gt%32 = 26`) fails.
   - Diagnostic poke of `rng := 0x38ae` at `f71,561` on `m24_lll8` (`-24f`, `gt%32 = 10`) immediately clears `SSL:100c..TTM:S2` to **76★ `@87,457` (`WR - 24f`)**; `0x38ae` is an exact-seed needle (`1/129` in `±64`).
5. **Highest-EV `-64f` path to `< 129,176` JP WR:**
   - Starting from our verified `-29f` 93★ prefix (`m16 -16f` + `V074 SL:S1 -13f`), **only `-35f` inside `V071 THI:100c` (`+110f` playable slack)** is needed to land **`-16 - 35 - 13 = -64f ≡ 0 (mod 64)`** at `V078 SL:100c`, without reopening ANY earlier gate (`WF:100c`, `LLL8`, `SSL32`, `JRB2`, `TTM2`, `THI4` are all already cleared at `D = -16`!).

---

## 2. Exact Frame-by-Frame Dissection (JP v136 vs US v135)

Reproduced by `python3 venturi/tools/jp_midgame_dissect.py <shared_notes>`.

| Visit | Stars | JP | US | Raw Δ | H/S/G/E Δ | Irreducible JP ROM Floor | **Real Playable Slack** | Primary Cause of Playable Slack |
|---|---|---:|---:|---:|---|---:|---:|---|
| **`V048`** | `LLL 100c + S5` | 2262 | 2233 | `+29f` | `0/0/+29/0` | `+11f` (`DIALOG_013` dance) | **`+18f`** | Area 1 (`1378` vs `1360`): `+3f` pre-70c, `+10f` `70c→80c` shell-jump chain (`f67616`), `+5f` volcano approach. **`-8f` already recovered via `lll_v62b` (`1370f`)**; `+10f` remains (`+3f` pre-70c + `+7f` shell chain). Area 2 ties `0f` outside dance. |
| **`V011`** | `WF S1` | 1383 | 1360 | `+23f` | `0/0/+23/0` | **`+23f`** (`-5` Dlg30 + `+16` Dlg114 + `+12` Dlg115) | **`0f`** | **100% ROM dialog floor.** All three playable legs (`200f` climb, `316f` Whomp fight, `133f` star grab) are exact `0f` ties. |
| **`V019`** | `BoB 100c + S2` | 2791 | 2769 | `+22f` | `0/0/+22/0` | `+13f` (`+1` Dlg5 + `+1` Dlg7 + `+11` `DIALOG_013`) | **`+9f`** | `+7f` slower coin route up mountain to Koopa flag (`rel 2069` vs `2061`: JP still airborne at `rel 2050..2060`, lands `rel 2065`); `+2f` post-dance (`5f` vs `3f`: JP grabs 100c `71u` farther from star, forcing 2 extra `WALKING` frames). |
| **`V037`** | `HMC 100c + S2` | 2957 | 2935 | `+22f` | `+1/+9/+12/0` | `+11f` (`DIALOG_013` dance) | **`+11f`** | `+1f` hub (`268` vs `267`), **`+9f` excess selector** (`53` vs `44`; `-7f` already banked in `m16_93`), `+0f` pre-100c (identical `load_rng=0x6c64`, exact `2323f` tie!), `+1f` post-dance (`DOUBLE_JUMP` `+1f` because Mario starts `7.2u` farther in X after dance). |
| **`V002`** | `CCM 100c + S3` | 2606 | 2562 | `+44f` | `+1/+9/+34/0` | `+8f` (`-7` Dlg55 + `+11` Dlg13 + `+2` Dlg142 + `+2` Dlg56) | **`+36f`** | `+1f` hub, `+9f` selector, `+22f` pre-100c (`95c` is `-4f` faster on JP, then `+12f` lost at `95c→100c` + `+7f` to grab), `+4f` post-100c. (`ccm_m31` already recovers `-19f` here.) |
| **`V003`** | `CCM S2` | 909 | 892 | `+17f` | `0/0/+10/+7` | `+3f` (`+2` Dlg58 + `+1` JP `ts=66` pre-frame) | **`+14f`** | `+7f` gameplay (Tuxie delivery approach/drop) + `+7f` exit altitude (`123f` vs `116f`). |
| **`V004`** | `CCM S4` | 1331 | 1327 | `+4f` | `0/+4/0/0` | `0f` | **`+4f`** | **100% excess selector (`48` vs `44`).** Gameplay is bit-identical (`0` pad/pos/act diffs). |
| **`V005`** | `CCM S5` | 1497 | 1464 | `+33f` | `0/0/+33/0` | **`+33f`** (`+22` Dlg110 + `+11` Dlg111) | **`0f`** | **100% ROM dialog floor** (Snowman body `43` vs `21`, head `32` vs `21`; zero non-dialog action diffs). |
| **`V006`** | `CCM S6` | 581 | 573 | `+8f` | `0/+8/0/0` | `0f` | **`+8f`** | **100% excess selector (`52` vs `44`).** Gameplay is bit-identical. |
| **`V074`** | `SL S1` | 740 | 727* | `+13f`* | `+9/+3/+1/0` | `0f` | **`+13f`** | Opening SL hub `+9f`, selector `+3f`, gameplay `+1f`. **Fully recovered in `astra_sl13` and stacked into `m29_93star` (`-29f@93★`).** |

*\*`V074` US duration uses Astra's visit-order hub reallocation (`+90f` opening walk charged to first SL visit).*

### Key Totals Across All Audited Visits
- **4 Core Midgame Visits (`V048`, `V011`, `V019`, `V037`):** `+96f` raw = **`+58f` irreducible JP ROM floor** + **`+38f` real playable slack** (`V048 +18f`, `V037 +11f`, `V019 +9f`, `V011 0f`).
  - Of those `38f`, **`15f`** are already verified on disk (`V037 -7f` in `m16_93`, `V048 -8f` in `lll_v62b`), leaving **`23f`** still unrecovered (`V048 +10f`, `V019 +9f`, `V037 +4f`).
- **CCM Group (`V002..V006`):** `+106f` raw = **`+44f` irreducible JP ROM floor** (`V002 +8f`, `V003 +3f`, `V005 +33f`) + **`+62f` real playable slack** (`-31f` already verified through `15★` in `jp_v113_ccm_m31f_wf100c_17star_20259_VERIFIED.m64`, blocked by the `V014 WF:100c` single-seed RNG needle `0xd103`).

---

## 3. Direct US→JP Porting & Donor Splice Results (Zero RAM Edits, `cf & 4 == 4`)

### 3.1 Verified Faster JP Prefixes Saved to `shared_notes/`

All three passed Frame-0 `venturi_cli.py verify --rom jp` with `canonical=True`, zero RAM edits, and `cf & 4 == 4` across the entire spliced span:

| Artifact (`runs/ds_swarm/shared_notes/`) | Stars | `first_hit` | JP WR | Saved | End State / Next Gate |
|---|---:|---:|---:|---:|---|
| `jp_v136_neon_m29f_cf4_93star_103580_PREFIX.m64` | 93 | **103,580** | 103,609 | **`-29f`** | `L10A1` `V078 SL:100c` spawn (`f103,991`, `rng=0xfe87`). Beats prior 93★ best (`103,593`) by `-13f`. |
| `jp_v136_neon_m24f_lll8_cf4_62star_71201_PREFIX.m64` | 62 | **71,201** | 71,225 | **`-24f`** | `L8A2` `V052 SSL:100c` load (`f71,561`, `rng=0x6b66`, `gt%32=10` PASS). Needs `rng=0x38ae` (`dd=+1,221`). |
| `jp_v136_neon_m8f_lll8_cf4_62star_71217_PREFIX.m64` | 62 | **71,217** | 71,225 | **`-8f`** | `L8A2` `V052 SSL:100c` load (`f71,577`, `rng=0x6b66`, `gt%32=26` FAIL — needs `-16` partner before `V052`). |

### 3.2 Direct US→JP Input Porting Outcomes (All Cleanly Measured)

| Target | Test Variants | Outcome | Root Cause |
|---|---|---|---|
| `V048 LLL:100c` Area 1 | Verbatim, `cam_yaw` rotated `(±)`, spawn-aligned | `max_c=5`, fails (`0★`) | Deterministic JP shell-jump 1f landing offset (`f67339`) + `bhvCoinFormation` RNG coin scatter (`rel~657`). **Solved partially (`-8f`) via JP-native donor `lll_v62b`.** |
| `V019 BoB:100c` full | Verbatim, `cam_yaw` rotated `(±)`, Dialog 5/7 `+1f` pre-frame shift | `max_c=4`, fails (`0★`) | Early movement/camera divergence at `rel=56` before Dialog 5 + distinct entry RNG (`0x00a3` vs `0x88a4`). |
| `V019` post-dance (`-2f`) | US post-dance `f26056..26063` onto JP `f26136` | Misses star (`(3121, 4425, -4519)`) | JP grabs 100c `71u` farther from Koopa's star (`(3129.6,-4513.8)` vs `(3058.3,-4492.6)`). Must optimize 100c grab position. |
| `V037 HMC:100c` full | US gameplay (`load_rng=0x6c64` identical!) + JP 100c dance + US post-dance | Diverges at `rel=1295`, fails (`0★`) | `gt` phase difference (`spawn_gt%64 = 62` JP vs `44` US) shifts moving platform/camera cycle at `rel=1294`. |
| `V037` post-dance (`-1f`) | Verbatim & `cam_yaw` rotated `(±)` onto JP `f57819` | `cam-rot(+)` reaches `(4130.9, 192.6, 5104.7)` (`35u` short) | JP starts `7.2u` farther in X after dance; needs minor stick re-tune (1f prize only). |

### 3.3 `m24_lll8` → `V052 SSL:100c` `0f` Walk-Dust RNG Bridge Diagnostic
- Base entry RNG at `f71,561`: `0x6b66` (`idx 38,169`). Target needle: `0x38ae` (`idx 39,390`, `dd = +1,221`, width `1/129` in `±64`).
- `midlevel_0f.py mine` across `V049..V051` (`f68,480..71,561`) found 11 zero-drift `walkdust` sites (`f68630 +621`, `f69493..95 +819`, `f69667..68 +93`, `f70007 -47/+85`, `f70748..50 +38`, `f71471..72 +4`) plus Hub 1 `stk1/wig2` (`f68628/68629 +146`).
- Real-replay enumeration of **2,160** Hub-1 + walk-dust subsets across `V049..V051` produced **518 distinct preserved seeds** (`0` exact hits on `0x38ae`), reducing the gap from **`+1,221` → `+93` (`0xc465`)**. Because `0x38ae` is a single-seed needle, closing `m24_lll8` cleanly past `SSL:100c` without RAM edits requires either an upstream RNG shift inside `V048` itself or searching `V052 SSL:100c` directly on `m24_lll8`'s natural RNG.

---

## 4. `0 mod 64` Multi-Visit Bundling Plan (Before `V078 SL:100c`)

Reproduced by `python3 venturi/tools/jp_mod64_bundler.py`. Every bundle enforces:
- `V043..V047 LLL_1..5`: `D ≡ 0 (mod 8)`
- `V048 LLL:100c`: `D ≡ 0 (mod 2)`
- `V052 SSL:100c`: `(2 - saved) % 32 ∈ [1..20]` (empirically verified `20/32` window)
- `V056 JRB:100c` & `V064 TTM:100c`: `D ≡ 0 (mod 2)`
- `V071 THI:100c`: `D ≡ 0 (mod 4)` (strict mode)
- `V078 SL:100c`: **`D = -64 ≡ 0 (mod 64)`**

### Ranked Feasible `-64f` Bundles

| Priority | Bundle Composition | Disk / Search | Gate Trace (`V043 / V052 / V071 / V078`) | Why This Rank |
|---:|---|---|---|----|
| **#1 (Best EV)** | **`m29_93star` (`m16 -16f` + `V074 SL:S1 -13f`) + `V071 THI:100c (-35f)`** | `29f` verified / **1 search (`-35f` of `+110f` slack)** | `-16 / -16 / -16 / -64` (**ALL PASS!**) | **Zero pre-THI RNG gates to re-solve!** `m16` already clears `V043..V070` cleanly; only needs 32% of `V071 THI:100c`'s `+110f` playable slack, then `V074 SL:S1 -13f` (already verified!) lands exact `-64f` at `V078`. |
| **#2 (Zero Earlier Edits)** | **`V071 THI:100c (-64f)` alone** | `0f` / **1 search (`-64f` of `+110f` slack)** | `0 / 0 / 0 / -64` (**ALL PASS!**) | Single-visit self-contained `0 mod 64` block; touches zero visits before `V071`. |
| **#3 (100% On-Disk Donors!)** | **`v002_ccm_m31 (-31f)` + `sel_v029 (-1f)` + `m16 (-16f)` + `v048_lll_v62b (-8f)` + `v074_sl_s1 (-13f)` + `pad (+5f@V074)`** | **`68f` on disk / 0 searches** | `-48 / -56 / -56 / -64` (**ALL PASS!**) | **Every frame already exists on disk!** Only blocked by RNG needles at `V014 WF:100c (0xd103)` and `V052 SSL:100c (0x38ae)`. |
| **#4 (Midgame + BBH)** | **`m16 (-16f)` + `v048_lll_v62b (-8f)` + `sel_v006 (-8f)` + `V023 BBH:S1 (-32f)`** | `24f` disk + `8f` sel / 1 search | `-56 / -64 / -64 / -64` (**ALL PASS!**) | Hits `-64f` before `SSL:100c`; requires `WF:100c` + `SSL:100c` RNG bridges. |
| **#5 (Midgame Micro-Stack)** | **`v002_ccm_m31 (-31f)` + `m16 (-16f)` + `v048_lll_v62b (-8f)` + `V019 BoB:100c (-9f)`** *(or `HMC→LLL cf4 -9f`)* | `55f` disk / 1 search (`-9f`) | `-56 / -64 / -64 / -64` (**ALL PASS!**) | Exact `0f` pad, uses `V019`'s full `+9f` playable slack. |

---

## 5. Actionable `atlas_search` Micro-Stage Battle Plan (For Next Search-Authorized Session)

Do **NOT** run `atlas_search` on `V011 WF:S1` (`0f` playable) or `V005 CCM:S5` (`0f` playable). Always run `doctor --fix` and `audit-atlas` first, start with 10-minute bounded runs (`--threads 16`), and check `diagnose`.

1. **Stage 1 (HIGHEST EV — directly unlocks `-64f` WR from our banked `-29f` prefix!):**
   - **Target:** `V071 THI:100c + THI:S3` on `jp_v136_neon_m29f_cf4_93star_103580_PREFIX.m64` (truncate at `V071` spawn `f95,751`, which is `95,767 - 16`). Need **≥ `-35f`** (`≤ 2,193f` gameplay vs US `2,107f`; `+110f` pre-100c slack!).
   ```bash
   S=/workspaces/sm64-combined/sm64-AI-binds/venturi/runs/ds_swarm/shared_notes
   python3 tools/venturi_cli.py slice "$S/jp_v136_neon_m29f_cf4_93star_103580_PREFIX.m64" --rom jp --frames 95751 --out /tmp/seed_m16_v071.m64
   python3 tools/venturi_cli.py run engine/atlases/star120_jp.json 10 \
     --rom jp --threads 16 --seed /tmp/seed_m16_v071.m64 --out runs/neon_m16_v071_thi100c \
     --trial-from 95751 --trial-goal stars:87+THI:7+THI:3 --expect-stars 87 --dry-run \
     -- --guide-m64 "$S/us_v135_cf4_120star_128778_nosave_FRAMES_WR.m64" --guide-from 94673 --guide-to 96780 --max-save-mb 256
   ```
   - Once `THI:100c+S3` saves `k ≥ 35f` (with `k = 35` or `35 + pad`), splice `V072..V077` from `jp_v136_neon_m29f_cf4_93star_103580_PREFIX.m64` (`-16 - 35 - 13 = -64f` at `V078 SL:100c`!), dial `V078` entry RNG, verify 120★ Grand Star `< 129,176`, run `vi_save_skip.py`, build `+1f` twin, and score deterministic VIs.

2. **Stage 2 (`V048 LLL:100c` remaining `+10f` Area 1 slack on top of `lll_v62b -8f`):**
   - **Target:** `V048` Area 1 volcano entry (`rel 1031..1370`, `jp_v136_neon_m24f_lll8_cf4_62star_71201_PREFIX.m64` sliced at `f67,538` = `66,507 + 1031`, or `f66,507 + 1080` right before the `70c→80c` shell-jump chain). Must enter Area 2 with **92 coins / 7 red coins** (use `--trial-goal stars:59+LLL:7+LLL:5` with `Inverse::FollowGuide` weight `24` in `Course_LLL`, per `REPORT_v106_jp_lll100c_m18f_follow_guide.md`).
   ```bash
   python3 tools/venturi_cli.py slice "$S/jp_v136_neon_m24f_lll8_cf4_62star_71201_PREFIX.m64" --rom jp --frames 67538 --out /tmp/seed_m24_v048_c70.m64
   python3 tools/venturi_cli.py run engine/atlases/star120_jp.json 10 \
     --rom jp --threads 16 --seed /tmp/seed_m24_v048_c70.m64 --out runs/neon_m24_v048_lll100c \
     --trial-from 67538 --trial-goal stars:59+LLL:7+LLL:5 --expect-stars 59 --dry-run \
     -- --guide-m64 "$S/us_v135_cf4_120star_128778_nosave_FRAMES_WR.m64" --guide-from 67266 --guide-to 68063 --max-save-mb 256
   ```

3. **Stage 3 (`V019 BoB:100c` `+9f` playable slack: `+7f` race + `+2f` post-dance):**
   - **Target:** `V019` from spawn (`f23,761`) or post-Dialog-5 (`f23,964`) through `23★ (BOB:7+BOB:2)`. Keep the 41f Koopa race constraint intact; target earlier 99c summit arrival (`rel ≤ 2061`) AND closer 100c grab position (`x ≈ 3058`, saving the `+2f` post-dance walk).
   ```bash
   python3 tools/venturi_cli.py slice "$S/jp_v136_astra_cf4_120star_129176_268096vi.m64" --rom jp --frames 23964 --out /tmp/seed_v019_postdlg5.m64
   python3 tools/venturi_cli.py run engine/atlases/star120_jp.json 10 \
     --rom jp --threads 16 --seed /tmp/seed_v019_postdlg5.m64 --out runs/neon_v019_bob100c \
     --trial-from 23964 --trial-goal stars:23+BOB:7+BOB:2 --expect-stars 23 --dry-run \
     -- --guide-m64 "$S/us_v135_cf4_120star_128778_nosave_FRAMES_WR.m64" --guide-from 23903 --guide-to 26059 --max-save-mb 256
   ```

---

## 6. Reproduction Commands

```bash
P=/workspaces/sm64-combined/sm64-binds/python/.venv/bin/python
S=/workspaces/sm64-combined/sm64-AI-binds/venturi/runs/ds_swarm/shared_notes

# 1. Unit tests (16 tests: jp_midgame + jp_slack)
"$P" -m unittest -v venturi/tools/test_jp_midgame.py venturi/tools/test_jp_slack.py

# 2. Full frame-by-frame dissection of V002..V006, V011, V019, V037, V048, V074
"$P" venturi/tools/jp_midgame_dissect.py "$S"

# 3. Rebuild & Frame-0 verify all 3 faster JP prefixes (zero RAM edits, cf&4==4)
"$P" venturi/tools/jp_midgame_splices.py "$S" --out-dir /tmp/opencode/repro_prefixes --verify

# 4. Enumerate all gate-valid -64f bundles (strict THI mod 4 & disk-only with pad)
"$P" venturi/tools/jp_mod64_bundler.py --strict-thi
"$P" venturi/tools/jp_mod64_bundler.py --disk-only --max-pad 8 --strict-thi
```
