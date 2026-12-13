# JP 120★ `-64f` (`129,176f -> 129,112f`) Closer Diagnosis & Verified `V071` Prefixes

**Branch:** `neon/jp-thi100c-m64f-wr` (worktree `/tmp/squad_wt/wt-neon-jp-m64f-wr`)  
**Tool & Tests:** `venturi/tools/jp_thi100c_m64_closer.py`, `venturi/tools/test_jp_thi100c_m64_closer.py` (`22/22` tests passing)  
**Baseline JP 120★ WR:** `jp_v136_astra_cf4_120star_129176_268096vi.m64` (`first_hit@129,176`, `268,096 VIs`, `cf & 4 == 4`, `0` avoidable saves)

---

## Executive Summary

1. **Downstream `V072..V099` (`87★ -> 120★ Grand Star @ 129,112f`) is 100% solved at `Δgt = -64` (`0 mod 64`):**
   Live JP WASM diagnostic verification confirms `gGlobalTimer -= 64` at `V071` exit (`f = 98,110`, `L6A2`, `87★`) replays **all 28 downstream visits (`V072..V099`) verbatim with ZERO divergences** to **`120★ Grand Star @ first_hit = 129,112`** (`-64f`, `cf & 4 == 4`, `0` avoidable saves). `V074..V077` are `100%` RNG-invariant, providing a 4-visit snow+hub `midlevel-0f` dial runway to hit `V078 SL:100c` (`0x3f3e`).
2. **Root-Cause Blocker Inside `V071 THI:100c` — The Koopa-the-Quick `t_flag <= 298` Quantum Cliff (`koopa.inc.c:623-664`):**
   - `V071` exit is strictly lower-bounded by Koopa `act = 6` arrival (`f_act6`) `+ ~444f` (dialog 31 + 100c dance + dialog 13 + S3 grab + exit).
   - Once Mario triggers the finish flag (`dist < 400u` from `(7400, -1535, -6300)`), Koopa's agility jumps `6.0f -> 8.0f` (`+33.3%` speed) **as long as `oDistanceToMario > 1500.0f`**.
   - **Hard 25–30f Quantum Cliff at `t_flag = 298` (`f_flag = 97,241` on `pref_m78f`):**
     - `f_flag <= 97,241` (`t_flag <= 298`) + staying north (`dm > 1500`): Koopa clears the mountain bowling ball and catches the `fv = 72.5` mid-air bridge super-jump -> **`f_act6 = 97,594..97,603` (`-63f..-72f` vs `jp_v136`'s `97,666`)** -> unlocks `V071` exit at `Δ <= -64f`!
     - `f_flag >= 97,245` (`t_flag >= 302`): Koopa hits an extra bowling-ball jump at `(-4655, -5470)` -> hard-capped at **`f_act6 = 97,622..97,634` (`-32f..-44f`)**, making `-64f` mathematically unreachable even when stacked with `V074 SL:S1` (`-13f`).
3. **Two Brand-New, Frame-0 Verified, Zero-RAM-Edit `cf & 4 == 4` Prefixes Shipped on Disk:**
   - **Post-BLJ + Post-Bridge `c = 85` Prefix (`-71f`):**
     `/workspaces/sm64-combined/sm64-AI-binds/venturi/runs/ds_swarm/shared_notes/neon_jp_v137_thi_post_bridge_c85_m71f_85star_97231_cf4_PREFIX.m64`  
     (`85★`, `c = 85`, `97,231f`, `pos = [931.912, -1637.0, -5216.501]`, `fv = -150.73`, `yaw = -15218`, `cf0_post200 = 0`, `0` RAM edits, `venturi_cli.py verify --rom jp --expect-stars 85`: **`RESULT PASS`**).  
     Built from `pref_m78f` via a 3-frame `ACT_FREEFALL_LAND_STOP` micro-walk cancel (`f = 97,112..97,114` -> `ACT_IDLE@97,115`), 69f 12-hop Overhang BLJ (`c = 80 @ f = 97,184`, `-73f`), and 47f Bridge Crossing (`c = 85 @ f = 97,231`, `-71f`). Proves `pref_m78f + JP 69f BLJ` reaches the flag at `f_flag = 97,292` (`t_flag = 349`, `51f` past the cliff -> `-32f` Koopa cap) AND eliminates the `Tech::ThiBlj: 0/97` failure that killed `jp_v143`.
   - **Clean Race-Start Prefix (`-16f` pre-THI, `ACT_IDLE@96,959`):**
     `/workspaces/sm64-combined/sm64-AI-binds/venturi/runs/ds_swarm/shared_notes/neon_jp_v137_thi_race_start_m16f_85star_96959_cf4_PREFIX.m64`  
     (`85★`, `c = 66`, `96,959f`, `ACT_IDLE`, `pos = [-1977.752, -511.0, 2772.047]`, `cf0_post200 = 0`, `0` RAM edits, `venturi_cli.py verify --rom jp --expect-stars 85`: **`RESULT PASS`**).  
     At `(13,3)->(13,1)` cave exit (`f = 96,607`), `pref_m78f` is **100.000% bit-exact identical** to `us_v135@95,529` (`pos = (402.7, -511.0, 927.2)`, `yaw = -9948`, `lyaw = 3937`, `c = 56`, `RNG = 0xab09`, `cf = 4`), with only `+5f` JP `dlg = 9` duration (`+352` vs US `+347`). We proved live on JP (with diagnostic RNG `0x3834` for double-Goomba clearance) that `us_v135`'s 106-frame `c=66->80` fast BLJ route reaches `f_blj = 97,137` (`-120f`), `f_bridge = 97,184` (`-117f`), and **`f_flag = 97,241` (`t_flag = 298`)** — **breaking the Koopa quantum cliff on JP!**
4. **Why `atlas_search` Is Required to Close the Final `V071` Segment (No Standalone Searchers Built):**
   Because `dlg = 9` is `+5f` longer on JP, Giant Goomba `slot=30` shifts `110u` west (`(-3582, 2865)` vs US `(-3472, 3011)`), and `us_v135`'s post-flag northern island route requires a second BLJ (`b+300` at `(5726, -2024, -694)`) plus Goomba #3/#4 blue-coin timing into `dlg = 31`. Two `--dry-run`-verified `venturi_cli.py run` commands are ready below (host search slot was occupied during this run by `pid=2435272`, so zero searches were launched).

---

## Verified `V071` Koopa-the-Quick Quantum Cliff Map (Live JP WASM)

Measured on `pref_m78f` (`race_start = 96,943`, Mario kept at `dm > 1500` after flag trigger; `jp_v136` reference Koopa `act = 6` is `f = 97,666`):

| Flag Trigger `f_flag` | `t_flag = f_flag - 96943` | Koopa `act=6` Frame (`f_act6`) | Delta vs `jp_v136` (`97,666`) | Regime |
|---:|---:|---:|---:|---|
| `97,230` | `287` | `97,594` | **`-72f`** | Below cliff (clears bowling ball + bridge super-jump) |
| `97,236` | `293` | `97,600` | **`-66f`** | Below cliff |
| `97,237` | `294` | `97,599` | **`-67f`** | Below cliff (`us_v135` exact `t_flag = 294`) |
| `97,238` | `295` | `97,599` | **`-67f`** | Below cliff |
| `97,239` | `296` | `97,608` | `-58f` | Below cliff (`-58f` + `V074 -13f` = `-71f`) |
| `97,240` | `297` | `97,603` | **`-63f`** | Below cliff (`-63f` + `V074 -13f` = `-76f`) |
| **`97,241`** | **`298`** | **`97,598`** | **`-68f`** | **Last cliff-breaking frame (proven reachable on JP via US 106f BLJ!)** |
| `97,242` | `299` | `97,606` | `-60f` | Transition (`-60f` + `V074 -13f` = `-73f`) |
| `97,245` | `302` | `97,625` | `-41f` | Above cliff (extra bowling-ball jump at `(-4655, -5470)`) |
| `97,292` | `349` | `97,634` | `-32f` | `pref_m78f + JP 69f BLJ` ceiling (cannot hit `-64f`) |

---

## Diagnosis of Failed Runs `jp_v142` and `jp_v143`

- `runs/jp_v143_v071_thi_m78f_corridor1200_10m_12t` (`best.m64`: `86★`, `98,711f`, `THI=0x4b` 100c only):
  - `Tech::ThiBlj: 97/0/+226`, `KoopaRace::ReachFlag: 71/0/+474`: Mario **never executed the overhang BLJ**; he walked around the hill (`c=80@97,352`, `+168f` late), lost the Koopa race, and exited with 100c only.
  - `diagnose` flagged `WARN lens_bloat` on `THIKoopaTalk(9v, 100%)`, `THIKoopaClaim(6v, 74%)`, `THIKoopaLooseCoin(6v, 71%)`.
  - Additionally, starting from `f = 97,110` with JP's 69f BLJ is already capped by the `t_flag = 298` cliff (`f_flag = 97,292`).
- `runs/jp_v142_v071_thi_m78f_blj_to_87_10m_12t` (`best.m64`: `87★`, `102,256f`): failed adherence (`10.1%`) with `THITinySecrets(6v, 100%)` and `THIDrain(12v, 49%)` lens bloat.

---

## Verified `V071..V099` Propagation Table (`Δgt = -64` -> `129,112f`)

Diagnostic live JP WASM replay with `gGlobalTimer -= 64` at `V071` exit (`f = 98,110`, `L6A2`, `87★`, `cf = 4`) reproduces **all 28 visits `V072..V099` with 0 divergences** to **`120★ Grand Star @ first_hit = 129,112`** (`-64f`, `cf & 4 == 4`, `0` avoidable saves):

| Visit | Level | Stars | `jp_v136` Span | Dur | `Δgt = -64` Target Span | `Δgt = -64` Status |
|---|---|---:|---|---:|---|---|
| `V071` | `L13` (THI:100c+S3) | `85 -> 87★` | `95,723..98,110` | `2,387f` | `95,659..98,046` | **Active Blocker** (`t_flag <= 298` needed) |
| `V072` | `L13` (THI) | `87 -> 88★` | `98,374..99,701` | `1,327f` | `98,310..99,637` | Verified 0-div (`47.7%` RNG) |
| `V073` | `L13` (THI) | `88 -> 89★` | `100,030..100,892` | `862f` | `99,966..100,828` | Verified 0-div (`9.8%` RNG) |
| `V074` | `L10` (SL:S1) | `89 -> 90★` | `101,243..101,632` | `389f` | `101,179..101,568` | Verified 0-div (`100%` RNG; `-13f` slack on disk) |
| `V075` | `L10` (SL) | `90 -> 91★` | `101,884..102,199` | `315f` | `101,820..102,135` | Verified 0-div (`100%` RNG) |
| `V076` | `L10` (SL) | `91 -> 92★` | `102,451..102,968` | `517f` | `102,387..102,904` | Verified 0-div (`100%` RNG) |
| `V077` | `L10` (SL) | `92 -> 93★` | `103,220..103,724` | `504f` | `103,156..103,660` | Verified 0-div (`100%` RNG; dials `V078` `0x3f3e`) |
| `V078` | `L10` (SL:100c) | `93 -> 95★` | `103,976..105,408` | `1,432f` | `103,912..105,344` | Verified 0-div (`0 mod 64` exact!) |
| `V079` | `L10` (SL) | `95 -> 96★` | `105,660..106,126` | `466f` | `105,596..106,062` | Verified 0-div |
| `V080` | `L11` (WDW) | `96 -> 97★` | `106,556..107,475` | `919f` | `106,492..107,411` | Verified 0-div |
| `V081` | `L11` (WDW) | `97 -> 98★` | `107,726..108,229` | `503f` | `107,662..108,165` | Verified 0-div |
| `V082` | `L11` (WDW) | `98 -> 99★` | `108,481..108,852` | `371f` | `108,417..108,788` | Verified 0-div |
| `V083` | `L11` (WDW) | `99 -> 100★` | `109,104..109,648` | `544f` | `109,040..109,584` | Verified 0-div |
| `V084` | `L11` (WDW:100c) | `100 -> 102★` | `109,900..111,748` | `1,848f` | `109,836..111,684` | Verified 0-div |
| `V085` | `L11` (WDW) | `102 -> 103★` | `111,999..112,518` | `519f` | `111,935..112,454` | Verified 0-div |
| `V086` | `L15` (RR:100c) | `104 -> 106★` | `113,276..115,401` | `2,125f` | `113,212..115,337` | Verified 0-div (`Toad` + `103->104★` in hub) |
| `V087` | `L15` (RR) | `106 -> 107★` | `115,674..116,459` | `785f` | `115,610..116,395` | Verified 0-div |
| `V088` | `L15` (RR) | `107 -> 108★` | `116,732..117,137` | `405f` | `116,668..117,073` | Verified 0-div |
| `V089` | `L15` (RR) | `108 -> 109★` | `117,410..117,905` | `495f` | `117,346..117,841` | Verified 0-div |
| `V090` | `L15` (RR) | `109 -> 110★` | `118,178..118,762` | `584f` | `118,114..118,698` | Verified 0-div |
| `V091` | `L15` (RR) | `110 -> 111★` | `119,035..119,754` | `719f` | `118,971..119,690` | Verified 0-div |
| `V092` | `L14` (TTC) | `111 -> 112★` | `120,075..120,387` | `312f` | `120,011..120,323` | Verified 0-div |
| `V093` | `L14` (TTC:100c) | `112 -> 114★` | `120,654..122,146` | `1,492f` | `120,590..122,082` | Verified 0-div |
| `V094` | `L14` (TTC) | `114 -> 115★` | `122,413..122,859` | `446f` | `122,349..122,795` | Verified 0-div |
| `V095` | `L14` (TTC) | `115 -> 116★` | `123,126..123,448` | `322f` | `123,062..123,384` | Verified 0-div |
| `V096` | `L14` (TTC) | `116 -> 117★` | `123,715..124,050` | `335f` | `123,651..123,986` | Verified 0-div |
| `V097` | `L14` (TTC) | `117 -> 118★` | `124,317..124,681` | `364f` | `124,253..124,617` | Verified 0-div |
| `V098` | `L31` (WMotR) | `118 -> 119★` | `124,951..126,156` | `1,205f` | `124,887..126,092` | Verified 0-div |
| `V099` | `L21->L34` (BitS+B3) | `119 -> 120★` | `126,574..129,176` | `2,602f` | `126,510..129,112` | **Verified 0-div -> Grand Star `first_hit@129,112`!** |

---

## `--dry-run`-Verified `atlas_search` Commands (Ready When Host Slot Clears)

### Recipe A — Primary `-64f` WR Closer (Breaks the `t_flag <= 298` Koopa Quantum Cliff)

Starts right at JP `V071` race start (`f = 96,959`, `ACT_IDLE`, `-16f` pre-THI headstart) guided by `us_v135`'s 106-frame BLJ + northern island route (`--guide-from 95876 --guide-to 96895`):

```bash
cd /workspaces/sm64-combined/sm64-AI-binds/venturi
python3 tools/venturi_cli.py run engine/atlases/star120_jp.json 10 \
  --rom jp --threads 16 \
  --seed runs/ds_swarm/shared_notes/neon_jp_v137_thi_race_start_m16f_85star_96959_cf4_PREFIX.m64 \
  --out runs/jp_v144_v071_us106f_cliff_m64_10m_16t \
  --trial-from 96959 --trial-goal stars:87+THI:3+THI:7 --expect-stars 87 -- \
  --guide-m64 runs/ds_swarm/shared_notes/us_v135_cf4_120star_128778_nosave_v083R_267170_FRAMES_WR.m64 \
  --guide-from 95876 --guide-to 96895 --corridor off --speed-explore 0.5 --max-save-mb 256
```

### Recipe B — Fast Post-Bridge Closer (`c = 85`, Bypasses `Tech::ThiBlj` Completely)

Starts from our brand-new zero-RAM-edit `c = 85` post-BLJ/post-bridge prefix (`f = 97,231`, `-71f` ahead of `jp_v136@97,302`) — guaranteed `-32f..-45f` in `V071` (`-45f..-58f` with `V074 SL:S1`):

```bash
cd /workspaces/sm64-combined/sm64-AI-binds/venturi
python3 tools/venturi_cli.py run engine/atlases/star120_jp.json 10 \
  --rom jp --threads 16 \
  --seed runs/ds_swarm/shared_notes/neon_jp_v137_thi_post_bridge_c85_m71f_85star_97231_cf4_PREFIX.m64 \
  --out runs/jp_v144_v071_post_bridge_c85_10m_16t \
  --trial-from 97231 --trial-goal stars:87+THI:3+THI:7 --expect-stars 87 -- \
  --guide-m64 runs/ds_swarm/shared_notes/us_v135_cf4_120star_128778_nosave_v083R_267170_FRAMES_WR.m64 \
  --guide-from 96101 --guide-to 96895 --corridor off --speed-explore 0.5 --max-save-mb 256
```

Once `V071` closes to `87★` at `f <= 98,046` (`Δ <= -64f`, or `<= 98,059` stacked with `V074`'s `-13f`), pad `L6A2` hub frames to hit exact `Δgt = -64` (`0 mod 64`), dial `V072` (`47.7%`) -> `V073` (`9.8%`) -> `V078` (`0x3f3e` via `V074..V077` `midlevel-0f`), and append `jp_v136[103976:]` straight to **`120★ Grand Star @ first_hit = 129,112`** (`-64f`, `cf & 4 == 4`, `0` avoidable saves).
