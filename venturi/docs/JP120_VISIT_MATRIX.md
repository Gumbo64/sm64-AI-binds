# JP 120-Star Visit Matrix (`V000..V108` of `tasvideos-7310M-120star.m64`)

Automated 2-axis diagnostic across **all 109 visits (120 stars + Bowser 3 Ending)** comparing US `7310M` against `baserom.jp.z64` under 4 controlled `jp_core.LockstepSession` conditions (`MATCH_ALL`, 3x `SHIFTED` RNG+GT, `MATCH_RNG`, `MATCH_GT`) plus frame-by-frame forensic inspection.

- Raw probe data: `tools/tas120_explore/jp_visit_matrix_109.json`
- Reconciled final JSON: `tools/tas120_explore/jp_visit_matrix_109_final.json`
- Probe script: `tools/tas120_explore/audit_jp_divergence.py`
- Companion per-segment reroutability analysis: `docs/JP120_REROUTABILITY.md` (`tools/tas120_explore/jp120_reroutability_109.json`)

## 1. 2-Axis Cross-Tab Summary (All 109 Visits)

| Axis 1 \ Axis 2 | `0` Identical | `1` Dialog/TS only | `2` Minor JP diff | `3` Major JP diff | **Total** | **Remaining `V014..V108`** |
|---|---:|---:|---:|---:|---:|---:|
| **Trivial** | 56 | 9 | 2 | 0 | **67** | **56** |
| **Almost Trivial** | 7 | 2 | 0 | 0 | **9** | **9** |
| **RNG Manip** | 3 | 5 | 0 | 0 | **8** | **8** |
| **Extreme RNG Manip** | 4 | 4 | 0 | 0 | **8** | **8** |
| **Needs Re-search** | 0 | 0 | 13 | 4 | **17** | **14** |
| **Impossible** | 0 | 0 | 0 | 0 | **0** | **0** |
| **Total** | **70** | **20** | **15** | **4** | **109** | **95** |

## 2. Pass-1 Fast-Stitch Action Lists (`V014..V108` — 95 Remaining Visits)

### A. Blast Straight Through with Lockstep (`65` visits: `56 Trivial` + `9 Almost Trivial`)
- **Trivial (`56`)** — pure `LockstepSession` passes unconditionally (incl. **`V029 VCutM SBLJ`**, **`V037 Bowser 2`**, **`V063 JRB S2`**, **`V108 Bowser 3`**): V015 (WF), V016 (WF), V017 (BoB), V020 (BoB), V021 (BoB), V022 (BoB), V025 (BBH), V028 (BBH), V029 (VCutM), V030 (DDD), V031 (DDD), V032 (DDD), V033 (DDD), V034 (DDD), V035 (DDD), V036 (BitFS), V037 (Bowser2), V039 (HMC), V042 (HMC), V043 (HMC), V044 (HMC), V045 (HMC), V046 (HMC), V054 (SSL), V055 (SSL), V056 (SSL), V058 (SSL), V060 (SSL), V061 (JRB), V063 (JRB), V064 (JRB), V065 (JRB), V066 (JRB), V067 (SA), V068 (TTM), V071 (TTM), V072 (TTM), V073 (TTM), V076 (THI), V078 (THI), V083 (SL), V084 (SL), V085 (SL), V086 (SL), V088 (WDW), V089 (WDW), V090 (WDW), V092 (WDW), V093 (Castle), V095 (RR), V097 (RR), V098 (RR), V099 (RR), V100 (TTC), V106 (WMotR), V108 (Bowser3)
- **Almost Trivial (`9`)** — pure `gGlobalTimer` cycle wait (NO RNG manip!) or `TIME_STOP_DIALOG` wait: V024 (BBH), V040 (CotMC), V048 (LLL), V049 (LLL), V050 (LLL), V051 (LLL), V052 (LLL), V082 (SL), V087 (WDW)
  - **LLL 5-pack (`V048, V049, V050, V051, V052`) + `V024 BBH`**: 100% pure `gGlobalTimer` phase (`gt=True, rng=False`) — just match hub wait frames!
  - **`V040 CotMC`**: `d=0.00u` to Green Cap Switch `DIALOG_130`; JP holds `TIME_STOP_DIALOG` (`0x42`) ~4f longer blocking red coin #4. Holding neutral until `(sj.time_stop & 0x42) == 0` in `LockstepSession` (or 1f switch tweak) makes it pass.

### B. Pure RNG Manip Visits (`8` visits in `V014..V108`)
Matching `gRandomSeed16` via hub/previous-stage dust particles, skids, jumps, or micro-waits makes `LockstepSession` replay the course verbatim:
- **V026 BBH A2** `['BBH:S6']` (`A2=0`, `rng_ticks=741`): Pure entry RNG (rng=True, gt=False): BBH Eye/Boo RNG
- **V057 SSL A2** `['SSL:100c', 'SSL:S6']` (`A2=1`, `rng_ticks=1464`): Pure entry RNG (rng=True, gt=False) + 100c dlg 13: SSL Pokey/FlyGuy coin RNG
- **V070 TTM A3** `['TTM:100c', 'TTM:S3']` (`A2=1`, `rng_ticks=2290`): 100c + dlg 13 (SR ran 2361f exact to 3f before 100c star; warp harness hit TTM Upstairs cam artifact at rel=88)
- **V075 THI A1** `['THI:S2']` (`A2=0`, `rng_ticks=429`): Pure entry RNG (rng=True, gt=False): THI Goomba/Chuckya RNG
- **V079 THI A2** `['THI:S5']` (`A2=0`, `rng_ticks=512`): Mild entry RNG (sh=1/3, rng=True, gt=True; passed stage1 in SR)
- **V081 SL A1** `['SL:100c', 'SL:S5']` (`A2=1`, `rng_ticks=1346`): 100c + dlg 13 (SR ran 1077f exact to 2f before 100c star; SL Snowman/Moneybag coin RNG)
- **V091 WDW A2** `['WDW:100c', 'WDW:S5']` (`A2=1`, `rng_ticks=1145`): Pure entry RNG (rng=True, gt=False) + 100c dlg 13: WDW Skeeter/Heave-Ho coin RNG
- **V094 RR A1** `['RR:100c', 'RR:S6']` (`A2=1`, `rng_ticks=1857`): Pure entry RNG (rng=True, gt=False) + 100c dlg 13: RR FlyGuy/Lakitu coin RNG

### C. Extreme RNG Manip Visits (`8` visits in `V014..V108`)
Need **both** `gRandomSeed16` + `gGlobalTimer` alignment, or `TTC_SPEED_RANDOM` (`ttc_speed=2`, 1,189 ticks):
- **V014 WF A1** `['WF:100c', 'WF:S4']` (`A2=1`, `rng_ticks=554`): Needs BOTH entry RNG + gGlobalTimer (all=1, rng=False, gt=False) + 100c dlg 13: WF Piranha/Thwomp/coin scatter
- **V041 HMC A1** `['HMC:100c', 'HMC:S2']` (`A2=1`, `rng_ticks=693`): Needs BOTH entry RNG + gGlobalTimer (all=1, rng=False, gt=False) + 100c dlg 13: HMC rocks/Snufit/Eye coins
- **V062 JRB A2** `['JRB:100c', 'JRB:S4']` (`A2=1`, `rng_ticks=1977`): Needs BOTH entry RNG + gGlobalTimer (all=1, rng=False, gt=False) + 100c dlg 13: JRB Clam/Unagi/ring coins
- **V101 TTC A1** `['TTC:100c', 'TTC:S6']` (`A2=1`, `rng_ticks=1228`): TTC_SPEED_RANDOM (1189 RNG ticks): d=0.00u ALL THE WAY to rel=1358 (100c + 8/8 reds) when RNG matches, then 3u walk into spawned S6! (Pass 1 shortcut: enter STOPPED/SLOW)
- **V102 TTC A1** `['TTC:S4']` (`A2=0`, `rng_ticks=327`): TTC_SPEED_RANDOM: pure entry RNG (all=1, rng=True, gt=False), 0 version diff (Pass 1 shortcut: enter STOPPED/SLOW)
- **V103 TTC A1** `['TTC:S1']` (`A2=0`, `rng_ticks=238`): TTC_SPEED_RANDOM: pure entry RNG (all=1, rng=True, gt=False), 0 version diff (Pass 1 shortcut: enter STOPPED/SLOW)
- **V104 TTC A2** `['TTC:S2']` (`A2=0`, `rng_ticks=247`): TTC_SPEED_RANDOM: pure entry RNG (all=1, rng=True, gt=False), 0 version diff (Pass 1 shortcut: enter STOPPED/SLOW)
- **V105 TTC A1** `['TTC:S5']` (`A2=0`, `rng_ticks=263`): TTC_SPEED_RANDOM: pure entry RNG (all=1, rng=True, gt=False), 0 version diff (Pass 1 shortcut: enter STOPPED/SLOW)
- **Pass 1 Speed Tip**: On `V101..V105 TTC`, enter on `STOPPED` (`ttc_speed=0`, hand at 12) or `SLOW` (`ttc_speed=1`) and use `atlas_search` for Pass 1 instead of fighting `TTC_SPEED_RANDOM` RNG manip!

### D. True JP-vs-US Version Differences (`Axis 2 >= 2` — ONLY `14` Needs Re-search visits left in `V014..V108`, plus `2` Trivial Bowser fights!)
Every genuine JP-vs-US mechanic difference falls into just **4 root-cause families**:

1. **Family A — `mario_ready_to_speak()` +1f JP Auto-Dialog Entry (`ACT_READING_AUTOMATIC_DIALOG` `0x20001306`, `Axis 2 = 2`)**:
   - **Root cause**: On US, `mario_ready_to_speak()` accepts landing/walking actions 1 frame earlier than JP (`#ifdef VERSION_US`), so JP takes 1 extra frame (`+18..73u`) before freezing into `0x20001306`.
   - **Visits**: `V002`, `V003`, `V011` (already done), **`V018 BoB S1`** (already in `chain/v018.m64`), **`V019 BoB 100c+S2`**, **`V023 BBH S1`**, **`V059 SSL Eyerok`** (battletest PASS), **`V069 TTM Ukiki`** (battletest PASS), **`V077 THI 100c+S3`**, **`V080 THI Wiggler`** (battletest PASS). *(Also affects `V037 Bowser 2` & `V108 Bowser 3`, which STILL pass `Trivial`!)*
   - **General Fix / Shortcut**: Releasing stick / braking 1 frame earlier (`u_trigger - 1`) before the NPC dialog trigger makes JP freeze at the exact US coordinate! For full re-search on `V019`/`V077`, add a `KoopaRace` facet/directive in `star120_jp.json`.
2. **Family B — JP Wall-Bonk `fv = 0` & Steep Wall-Kick Bonk (`#ifdef VERSION_JP`, `Axis 2 = 3` — MAJOR PHYSICS DIFF)**:
   - **Root cause**: On JP, wall contact in air (`ACT_RIDING_SHELL_JUMP`, `ACT_SLIDE_KICK`) zeroes `forwardVel -> 0.0` (US preserves `fv`), and steep high-speed wall-kicks bonk (`ACT_BACKWARD_AIR_KB`) instead of entering `ACT_AIR_HIT_WALL` (`0x8a7`).
   - **Visits (ONLY 3 in the entire 120★ TAS!)**: **`V053 LLL 100c+S5`** (`rel=325`, shell jump wall touch `fv: 61.7->0`), **`V096 RR S4`** (`rel=206`, slide-kick wall touch `fv: 50.9->0`, `-12.4` double-jump `vy`), **`V107 BitS`** (`rel=540`, `fv=395` BLJ wall-kick bonks).
   - **General Fix**: Steer 5–15u wider around the wall before `rel_diff`, or solve via Rust `atlas_search` (no US-only wall-slide conservation).
3. **Family C — Castle Hub NPCs (`MIPS1`, `MIPS2`, `Toad2`, `Axis 2 = 2..3`)**:
   - **Visits**: **`V038 Castle MIPS1+Toad1`** (`Axis 2 = 3`, `fv=-269` slide-grab misses MIPS by 1f; battletest PASS), **`V047 Castle MIPS2`** (`Axis 2 = 2`; battletest PASS), **`V074 Castle Toad2`** (`Axis 2 = 2`).
4. **Family D — BBH Platform/Collision (`Axis 2 = 2`)**:
   - **Visit**: **`V027 BBH 100c+S2`** (`rel=1461`, after 1,460 frames of `0.00u` sync, JP lands `0x4000470` at `(2868.5, 782.9, 2093.6)` where US stays airborne).

## 3. Proposals for `@venturi-engine` & `jp_core.LockstepSession`

1. **`jp_core.LockstepSession` (2 quick wins for `@jp120-pace`)**:
   - **Post-dialog `TIME_STOP_DIALOG` (`0x42`) flush**: fixes **`V040 CotMC`** (`d=0.00u` through switch press).
   - **1-frame `ACT_READING_AUTOMATIC_DIALOG` (`0x20001306`) brake lookahead**: when US is about to enter `0x20001306` on frame `u+1`, test neutral/opposite stick on JP frame `j` to eliminate the `+18..73u` JP overshoot across **Family A** (`V018`, `V019`, `V023`, `V059`, `V077`, `V080`)!
   - **Carry-over state awareness**: remember `m->slideYaw` / `m->slideVelX/Z` and `sSelectionFlags` persist across level warps in SM64.
2. **Rust `star120_jp.json` / `objectives` (for `@venturi-engine` Pass 1 & Pass 2)**:
   - **`KoopaRace` facet/directive (`Course_BoB` `V019` + `Course_THI_Huge` `V077`)**: the ONLY missing course-mechanic facet among all 15 remaining `Needs Re-search` visits! Tracks `bhvKoopa` race phase (`waiting -> racing -> at_flag -> post_race_dialog -> star_spawned`) + `bhvKoopaRaceEndpoint` flag proximity.
   - **Optional `KoopaShell` ride helper (`Course_LLL` `V053`)**: if `V053` needs full re-search around the JP shell wall-bonk (`rel=325`), a shell-mount/ride preference speeds up LLL 100c.
   - *(All other `Needs Re-search` visits — `V018`, `V023`, `V027`, `V038`, `V047`, `V059`, `V069`, `V074`, `V080`, `V096`, `V107` — ALREADY have full facet/directive coverage in `star120_jp.json`!)*

## 4. Full 109-Visit 2-Axis Table (`V000..V108`)

| Visit | Level | Act | US Frames | Stars | Axis 1 (Stitching) | Axis 2 (JP Diff) | Shifted | RNG / GT | RNG Ticks | Notes / Root Cause |
|---|---|---:|---:|---|---|---:|---|---|---:|---|
| V000 | VCutM | 0 | 1852..2683 (832f) | VCutM:S1 | **Trivial** | `1` | 3/3 | R:- G:- | 249 | Lockstep passes 3/3 shifted RNG & GT (dlgs=[129]) |
| V001 | CCM | 1 | 3393..4235 (843f) | CCM:S1 | **Trivial** | `1` | 3/3 | R:- G:- | 777 | Lockstep passes 3/3 shifted RNG & GT (dlgs=[48]) |
| V002 | CCM | 2 | 4488..6797 (2310f) | CCM:100c, CCM:S3 | **Needs Re-search** | `2` | 0/3 | R:- G:- | 1982 | Family A: JP mario_ready_to_speak() +1f (+41.5u) entering Tuxie Mother 0x20001306 (rel=575) + 100c; DONE in pace33 |
| V003 | CCM | 1 | 7050..7689 (640f) | CCM:S2 | **Needs Re-search** | `2` | 0/3 | R:- G:- | 563 | Family A: JP mario_ready_to_speak() +1f (+47.4u) entering Racing Penguin 0x20001306 (rel=322); DONE in pace33 |
| V004 | CCM | 1 | 7942..9016 (1075f) | CCM:S4 | **Trivial** | `0` | 3/3 | R:- G:- | 1027 | Bit-exact Lockstep across 3/3 shifted RNG & GT |
| V005 | CCM | 5 | 9269..10480 (1212f) | CCM:S5 | **Trivial** | `1` | 3/3 | R:- G:- | 1122 | Lockstep passes 3/3 shifted RNG & GT (dlgs=[110, 111]) |
| V006 | CCM | 1 | 10733..11053 (321f) | CCM:S6 | **Trivial** | `0` | 3/3 | R:- G:- | 275 | Bit-exact Lockstep across 3/3 shifted RNG & GT |
| V007 | PSS | 1 | 11450..12287 (838f) | PSS:S1 | **Trivial** | `0` | 3/3 | R:- G:- | 774 | Bit-exact Lockstep across 3/3 shifted RNG & GT |
| V008 | BitDW | 1 | 12587..13697 (1111f) | BitDW:S1 | **Trivial** | `1` | 3/3 | R:- G:- | 436 | Lockstep passes 3/3 shifted RNG & GT (dlgs=[90, 14]) |
| V009 | TotWC | 1 | 13759..14441 (683f) | TotWC:S1 | **Trivial** | `1` | 3/3 | R:- G:- | 186 | Lockstep passes 3/3 shifted RNG & GT (dlgs=[131]) |
| V010 | PSS | 1 | 14743..15454 (712f) | PSS:S2 | **Trivial** | `0` | 3/3 | R:- G:- | 671 | Bit-exact Lockstep across 3/3 shifted RNG & GT |
| V011 | WF | 1 | 15795..16814 (1020f) | WF:S1 | **Needs Re-search** | `2` | 0/3 | R:- G:- | 142 | Family A: JP mario_ready_to_speak() +1f (+33.0u) entering Whomp King 0x20001306 (rel=327); DONE in pace33 |
| V012 | WF | 2 | 17067..17528 (462f) | WF:S2 | **Trivial** | `0` | 3/3 | R:- G:- | 90 | Bit-exact Lockstep across 3/3 shifted RNG & GT |
| V013 | WF | 1 | 17781..18159 (379f) | WF:S3 | **Trivial** | `0` | 3/3 | R:- G:- | 76 | Bit-exact Lockstep across 3/3 shifted RNG & GT |
| V014 | WF | 1 | 18412..19994 (1583f) | WF:100c, WF:S4 | **Extreme RNG Manip** | `1` | 0/3 | R:N G:N | 554 | Needs BOTH entry RNG + gGlobalTimer (all=1, rng=False, gt=False) + 100c dlg 13: WF Piranha/Thwomp/coin scatter |
| V015 | WF | 1 | 20247..20668 (422f) | WF:S5 | **Trivial** | `0` | 3/3 | R:- G:- | 32 | Bit-exact Lockstep across 3/3 shifted RNG & GT |
| V016 | WF | 1 | 20921..21239 (319f) | WF:S6 | **Trivial** | `0` | 3/3 | R:- G:- | 49 | Bit-exact Lockstep across 3/3 shifted RNG & GT |
| V017 | BoB | 1 | 21672..22109 (438f) | BoB:S6 | **Trivial** | `1` | 3/3 | R:- G:- | 358 | Upgraded Lockstep passes 3/3 shifted RNG (formerly stage2_recovered) |
| V018 | BoB | 1 | 22314..23404 (1091f) | BoB:S1 | **Needs Re-search** | `2` | 0/3 | R:- G:- | 821 | Family A: JP mario_ready_to_speak() +1f (+47.0u) entering King Bob-omb 0x20001306 (rel=362); solved in chain/v018.m64 + battletest PASS |
| V019 | BoB | 2 | 23657..26173 (2517f) | BoB:100c, BoB:S2 | **Needs Re-search** | `2` | 0/3 | R:- G:- | 2271 | Family A: JP mario_ready_to_speak() +1f (+49.7u) entering Koopa the Quick 0x20001306 (rel=146) + 100c; needs KoopaRace facet/splice |
| V020 | BoB | 3 | 26426..27007 (582f) | BoB:S3 | **Trivial** | `0` | 3/3 | R:- G:- | 504 | Upgraded Lockstep passes 3/3 shifted RNG (formerly stage2_recovered) |
| V021 | BoB | 1 | 27260..28266 (1007f) | BoB:S4 | **Trivial** | `0` | 3/3 | R:- G:- | 917 | Bit-exact Lockstep across 3/3 shifted RNG & GT |
| V022 | BoB | 3 | 28519..29314 (796f) | BoB:S5 | **Trivial** | `0` | 3/3 | R:- G:- | 710 | Bit-exact Lockstep across 3/3 shifted RNG & GT |
| V023 | BBH | 1 | 29904..31156 (1253f) | BBH:S1 | **Needs Re-search** | `2` | 0/3 | R:- G:- | 193 | Family A: JP mario_ready_to_speak() / Big Boo dialog 0x20001306 (rel=475, 2.9u) |
| V024 | BBH | 2 | 31532..32544 (1013f) | BBH:S4 | **Almost Trivial** | `0` | 0/3 | R:N G:Y | 845 | Pure gGlobalTimer phase (gt=True, rng=False): BBH moving platform cycle |
| V025 | BBH | 2 | 32920..33394 (475f) | BBH:S3 | **Trivial** | `0` | 3/3 | R:- G:- | 40 | Bit-exact Lockstep across 3/3 shifted RNG & GT |
| V026 | BBH | 2 | 33770..34683 (914f) | BBH:S6 | **RNG Manip** | `0` | 0/3 | R:Y G:N | 741 | Pure entry RNG (rng=True, gt=False): BBH Eye/Boo RNG |
| V027 | BBH | 2 | 35123..37557 (2435f) | BBH:100c, BBH:S2 | **Needs Re-search** | `2` | 0/3 | R:- G:- | 459 | Family D: After 1460f exact 0.00u sync, JP lands 0x4000470 at (2868.5,782.9,2093.6) vs US airborne 0x3000880 (rel=1461) |
| V028 | BBH | 2 | 37933..38750 (818f) | BBH:S5 | **Trivial** | `0` | 3/3 | R:- G:- | 155 | Bit-exact Lockstep across 3/3 shifted RNG & GT |
| V029 | VCutM | 2 | 39238..39624 (387f) | *(none/key/setup)* | **Trivial** | `0` | 3/3 | R:- G:- | 32 | VCutM SBLJ -> Grounds -> Basement Moat Door: upgraded Lockstep pause-menu guard passes 3/3 shifted RNG! |
| V030 | DDD | 1 | 40393..43149 (2757f) | DDD:100c, DDD:S3 | **Trivial** | `1` | 0/3 | R:- G:- | 2431 | stage1_pass in SR (0.0u end_dist, 100c dlg 13); warp harness had minor 2.5u sub drift at rel=1955 |
| V031 | DDD | 1 | 43408..44353 (946f) | DDD:S2 | **Trivial** | `0` | 3/3 | R:- G:- | 855 | Bit-exact Lockstep across 3/3 shifted RNG & GT |
| V032 | DDD | 1 | 44612..45745 (1134f) | DDD:S4 | **Trivial** | `0` | 3/3 | R:- G:- | 1034 | Bit-exact Lockstep across 3/3 shifted RNG & GT |
| V033 | DDD | 1 | 46004..47250 (1247f) | DDD:S6 | **Trivial** | `0` | 3/3 | R:- G:- | 1137 | Bit-exact Lockstep across 3/3 shifted RNG & GT |
| V034 | DDD | 1 | 47509..48545 (1037f) | DDD:S1 | **Trivial** | `0` | 3/3 | R:- G:- | 921 | Bit-exact Lockstep across 3/3 shifted RNG & GT |
| V035 | DDD | 5 | 48846..49416 (571f) | DDD:S5 | **Trivial** | `0` | 3/3 | R:- G:- | 482 | Bit-exact Lockstep across 3/3 shifted RNG & GT |
| V036 | BitFS | 5 | 49640..51250 (1611f) | BitFS:S1 | **Trivial** | `1` | 3/3 | R:- G:- | 1577 | Lockstep passes 3/3 shifted RNG & GT (dlgs=[14]) |
| V037 | Bowser2 | 5 | 51251..52306 (1056f) | *(none/key/setup)* | **Trivial** | `2` | 3/3 | R:- G:- | 973 | JP mario_ready_to_speak() 9.8u offset at Bowser 2 0x20001306 (rel=671), but Lockstep still passes 3/3 shifted RNG |
| V038 | Castle | 5 | 52307..53589 (1283f) | Castle:MIPS1, Castle:Toad1 | **Needs Re-search** | `3` | 0/3 | R:- G:- | 278 | Family C: fv=-269 slide-grab ACT_PICKING_UP misses MIPS1 by 1f on JP (rel=348); battletest PASS in atlas_search |
| V039 | HMC | 1 | 53590..54069 (480f) | *(none/key/setup)* | **Trivial** | `0` | 3/3 | R:- G:- | 127 | Bit-exact Lockstep across 3/3 shifted RNG & GT |
| V040 | CotMC | 1 | 54070..54771 (702f) | CotMC:S1 | **Almost Trivial** | `1` | 0/3 | R:- G:- | 242 | Exact d=0.00u to Green Cap Switch DIALOG_130; JP TIME_STOP_DIALOG 0x42 stays active ~4f longer blocking red coin #4 (rel=325..329). Lockstep ts&0x42 wait or battletest PASS |
| V041 | HMC | 1 | 55039..57706 (2668f) | HMC:100c, HMC:S2 | **Extreme RNG Manip** | `1` | 0/3 | R:N G:N | 693 | Needs BOTH entry RNG + gGlobalTimer (all=1, rng=False, gt=False) + 100c dlg 13: HMC rocks/Snufit/Eye coins |
| V042 | HMC | 1 | 57974..58419 (446f) | HMC:S1 | **Trivial** | `0` | 3/3 | R:- G:- | 87 | Bit-exact Lockstep across 3/3 shifted RNG & GT |
| V043 | HMC | 3 | 58687..59203 (517f) | HMC:S3 | **Trivial** | `0` | 0/3 | R:- G:- | 101 | stage1_pass in SR (0.0u end_dist, HMC S3 death-exit PU BLJ); warp harness sensitive to prior-room float |
| V044 | HMC | 4 | 59427..59935 (509f) | HMC:S4 | **Trivial** | `0` | 3/3 | R:- G:- | 99 | Bit-exact Lockstep across 3/3 shifted RNG & GT |
| V045 | HMC | 5 | 60159..60667 (509f) | HMC:S5 | **Trivial** | `0` | 3/3 | R:- G:- | 99 | Bit-exact Lockstep across 3/3 shifted RNG & GT |
| V046 | HMC | 6 | 60891..61399 (509f) | HMC:S6 | **Trivial** | `0` | 3/3 | R:- G:- | 108 | Bit-exact Lockstep across 3/3 shifted RNG & GT |
| V047 | Castle | 6 | 61400..62138 (739f) | Castle:MIPS2 | **Needs Re-search** | `2` | 0/3 | R:- G:- | 116 | Family C: Basement MIPS2 approach/grab diff (rel=122..135); battletest PASS in atlas_search |
| V048 | LLL | 1 | 62139..62698 (560f) | LLL:S3 | **Almost Trivial** | `1` | 0/3 | R:N G:Y | 498 | Pure gGlobalTimer phase (gt=True, rng=False) + dlg 97: LLL platform/bully cycle |
| V049 | LLL | 1 | 62944..63585 (642f) | LLL:S6 | **Almost Trivial** | `0` | 0/3 | R:N G:Y | 263 | Pure gGlobalTimer phase (gt=True, rng=False): LLL platform cycle |
| V050 | LLL | 1 | 63831..64200 (370f) | LLL:S4 | **Almost Trivial** | `0` | 0/3 | R:N G:Y | 315 | Pure gGlobalTimer phase (gt=True, rng=False): LLL platform cycle |
| V051 | LLL | 1 | 64446..65014 (569f) | LLL:S1 | **Almost Trivial** | `0` | 0/3 | R:N G:Y | 499 | Pure gGlobalTimer phase (gt=True, rng=False): LLL platform cycle |
| V052 | LLL | 2 | 65260..65945 (686f) | LLL:S2 | **Almost Trivial** | `0` | 0/3 | R:N G:Y | 625 | Pure gGlobalTimer phase (gt=True, rng=False): LLL platform cycle |
| V053 | LLL | 5 | 66191..68178 (1988f) | LLL:100c, LLL:S5 | **Needs Re-search** | `3` | 0/3 | R:- G:- | 1519 | Family B (MAJOR JP PHYSICS): ACT_RIDING_SHELL_JUMP wall touch zeroes fv (61.7->0.0) on JP at rel=325; route slightly wider / atlas_search |
| V054 | SSL | 1 | 68494..69042 (549f) | SSL:S1 | **Trivial** | `0` | 3/3 | R:- G:- | 463 | Bit-exact Lockstep across 3/3 shifted RNG & GT |
| V055 | SSL | 2 | 69290..70297 (1008f) | SSL:S5 | **Trivial** | `0` | 3/3 | R:- G:- | 919 | Bit-exact Lockstep across 3/3 shifted RNG & GT |
| V056 | SSL | 2 | 70545..71020 (476f) | SSL:S3 | **Trivial** | `0` | 3/3 | R:- G:- | 284 | Bit-exact Lockstep across 3/3 shifted RNG & GT |
| V057 | SSL | 2 | 71268..73556 (2289f) | SSL:100c, SSL:S6 | **RNG Manip** | `1` | 0/3 | R:Y G:N | 1464 | Pure entry RNG (rng=True, gt=False) + 100c dlg 13: SSL Pokey/FlyGuy coin RNG |
| V058 | SSL | 2 | 73804..74128 (325f) | SSL:S2 | **Trivial** | `0` | 3/3 | R:- G:- | 279 | Bit-exact Lockstep across 3/3 shifted RNG & GT |
| V059 | SSL | 2 | 74376..75884 (1509f) | SSL:S4 | **Needs Re-search** | `2` | 0/3 | R:- G:- | 412 | Family A: JP mario_ready_to_speak() +1f (+19.3u) entering Eyerok 0x20001306 (rel=577); battletest PASS in atlas_search |
| V060 | SSL | 2 | 76132..76250 (119f) | *(none/key/setup)* | **Trivial** | `0` | 3/3 | R:- G:- | 40 | Bit-exact Lockstep across 3/3 shifted RNG & GT |
| V061 | JRB | 1 | 76432..77470 (1039f) | JRB:S1 | **Trivial** | `0` | 3/3 | R:- G:- | 674 | Bit-exact Lockstep across 3/3 shifted RNG & GT |
| V062 | JRB | 2 | 77723..80003 (2281f) | JRB:100c, JRB:S4 | **Extreme RNG Manip** | `1` | 0/3 | R:N G:N | 1977 | Needs BOTH entry RNG + gGlobalTimer (all=1, rng=False, gt=False) + 100c dlg 13: JRB Clam/Unagi/ring coins |
| V063 | JRB | 2 | 80256..81133 (878f) | JRB:S2 | **Trivial** | `0` | 3/3 | R:- G:- | 762 | JRB S2: upgraded Lockstep passes 3/3 shifted RNG (formerly needs_repair) |
| V064 | JRB | 1 | 81432..82115 (684f) | JRB:S3 | **Trivial** | `0` | 3/3 | R:- G:- | 230 | Bit-exact Lockstep across 3/3 shifted RNG & GT |
| V065 | JRB | 1 | 82368..82832 (465f) | JRB:S5 | **Trivial** | `0` | 0/3 | R:- G:- | 137 | stage1_pass in SR (JRB S5); minor 1f star-grab timing |
| V066 | JRB | 2 | 83085..83497 (413f) | JRB:S6 | **Trivial** | `0` | 3/3 | R:- G:- | 349 | Bit-exact Lockstep across 3/3 shifted RNG & GT |
| V067 | SA | 2 | 83745..85045 (1301f) | SA:S1 | **Trivial** | `0` | 0/3 | R:- G:- | 1262 | stage1_pass in SR (0.0u end_dist, Secret Aquarium); warp harness missed water entry vel (ed=2.04) |
| V068 | TTM | 1 | 85675..86140 (466f) | TTM:S1 | **Trivial** | `0` | 3/3 | R:- G:- | 420 | Bit-exact Lockstep across 3/3 shifted RNG & GT |
| V069 | TTM | 2 | 86389..87321 (933f) | TTM:S2 | **Needs Re-search** | `2` | 0/3 | R:- G:- | 787 | Family A: Post-Ukiki dialog (dlgs=[79,80]) 3u drift (rel=425) + death-exit; battletest PASS in atlas_search |
| V070 | TTM | 3 | 87522..90115 (2594f) | TTM:100c, TTM:S3 | **RNG Manip** | `1` | 0/3 | R:- G:- | 2290 | 100c + dlg 13 (SR ran 2361f exact to 3f before 100c star; warp harness hit TTM Upstairs cam artifact at rel=88) |
| V071 | TTM | 4 | 90364..90680 (317f) | TTM:S4 | **Trivial** | `0` | 3/3 | R:- G:- | 271 | Bit-exact Lockstep across 3/3 shifted RNG & GT |
| V072 | TTM | 5 | 90929..91362 (434f) | TTM:S5 | **Trivial** | `0` | 3/3 | R:- G:- | 388 | Bit-exact Lockstep across 3/3 shifted RNG & GT |
| V073 | TTM | 6 | 91611..91923 (313f) | TTM:S6 | **Trivial** | `0` | 0/3 | R:- G:- | 267 | stage1_pass in SR (0.0u end_dist, TTM S6); warp harness hit TTM Upstairs cam-init artifact at rel=88 |
| V074 | Castle | 6 | 91924..92659 (736f) | Castle:Toad2 | **Needs Re-search** | `2` | 0/3 | R:- G:- | 117 | Family C: Upstairs Toad2 approach/A->B talk diff (rel=158) |
| V075 | THI | 1 | 92660..93180 (521f) | THI:S2 | **RNG Manip** | `0` | 0/3 | R:Y G:N | 429 | Pure entry RNG (rng=True, gt=False): THI Goomba/Chuckya RNG |
| V076 | THI | 1 | 93445..94299 (855f) | THI:S1 | **Trivial** | `0` | 3/3 | R:- G:- | 741 | Bit-exact Lockstep across 3/3 shifted RNG & GT |
| V077 | THI | 3 | 94629..96894 (2266f) | THI:100c, THI:S3 | **Needs Re-search** | `2` | 0/3 | R:- G:- | 1805 | Family A: JP mario_ready_to_speak() +1f (+73.3u) entering Koopa the Quick 0x20001306 (rel=1107) + 100c; needs KoopaRace facet/splice |
| V078 | THI | 2 | 97159..97804 (646f) | THI:S4 | **Trivial** | `0` | 3/3 | R:- G:- | 550 | Bit-exact Lockstep across 3/3 shifted RNG & GT |
| V079 | THI | 2 | 98134..98995 (862f) | THI:S5 | **RNG Manip** | `0` | 1/3 | R:Y G:Y | 512 | Mild entry RNG (sh=1/3, rng=True, gt=True; passed stage1 in SR) |
| V080 | THI | 2 | 99260..100625 (1366f) | THI:S6 | **Needs Re-search** | `2` | 0/3 | R:- G:- | 639 | Family A: JP mario_ready_to_speak() +1f (+18.5u) entering Wiggler 0x20001306 (rel=625); battletest PASS in atlas_search |
| V081 | SL | 1 | 100968..102380 (1413f) | SL:100c, SL:S5 | **RNG Manip** | `1` | 0/3 | R:- G:- | 1346 | 100c + dlg 13 (SR ran 1077f exact to 2f before 100c star; SL Snowman/Moneybag coin RNG) |
| V082 | SL | 1 | 102633..103098 (466f) | SL:S6 | **Almost Trivial** | `0` | 1/3 | R:- G:- | 391 | stage1_pass in SR; sh=1/3, rng=True, gt=True in probe (mild SL Igloo/Bully phase) |
| V083 | SL | 1 | 103351..103735 (385f) | SL:S1 | **Trivial** | `0` | 3/3 | R:- G:- | 339 | Bit-exact Lockstep across 3/3 shifted RNG & GT |
| V084 | SL | 2 | 103988..104491 (504f) | SL:S2 | **Trivial** | `0` | 3/3 | R:- G:- | 458 | Bit-exact Lockstep across 3/3 shifted RNG & GT |
| V085 | SL | 3 | 104744..105058 (315f) | SL:S3 | **Trivial** | `0` | 3/3 | R:- G:- | 269 | Bit-exact Lockstep across 3/3 shifted RNG & GT |
| V086 | SL | 4 | 105311..105827 (517f) | SL:S4 | **Trivial** | `0` | 3/3 | R:- G:- | 471 | Bit-exact Lockstep across 3/3 shifted RNG & GT |
| V087 | WDW | 1 | 106258..107176 (919f) | WDW:S3 | **Almost Trivial** | `0` | 2/3 | R:Y G:Y | 788 | stage1_pass in SR; sh=2/3, rng=True, gt=True in probe (mild WDW Heave-Ho/elevator phase) |
| V088 | WDW | 1 | 107428..107930 (503f) | WDW:S1 | **Trivial** | `0` | 3/3 | R:- G:- | 390 | Bit-exact Lockstep across 3/3 shifted RNG & GT |
| V089 | WDW | 2 | 108183..108553 (371f) | WDW:S4 | **Trivial** | `0` | 3/3 | R:- G:- | 282 | Bit-exact Lockstep across 3/3 shifted RNG & GT |
| V090 | WDW | 2 | 108806..109354 (549f) | WDW:S6 | **Trivial** | `0` | 0/3 | R:- G:- | 365 | stage1_pass in SR (0.0u end_dist, WDW S6 PU BLJ); warp harness sensitive to prior-room float |
| V091 | WDW | 2 | 109607..111443 (1837f) | WDW:100c, WDW:S5 | **RNG Manip** | `1` | 0/3 | R:Y G:N | 1145 | Pure entry RNG (rng=True, gt=False) + 100c dlg 13: WDW Skeeter/Heave-Ho coin RNG |
| V092 | WDW | 2 | 111695..112213 (519f) | WDW:S2 | **Trivial** | `0` | 3/3 | R:- G:- | 406 | Bit-exact Lockstep across 3/3 shifted RNG & GT |
| V093 | Castle | 2 | 112214..112957 (744f) | Castle:Toad3 | **Trivial** | `1` | 3/3 | R:- G:- | 128 | Lockstep passes 3/3 shifted RNG & GT (dlgs=[83, 14]) |
| V094 | RR | 1 | 112958..115071 (2114f) | RR:100c, RR:S6 | **RNG Manip** | `1` | 0/3 | R:Y G:N | 1857 | Pure entry RNG (rng=True, gt=False) + 100c dlg 13: RR FlyGuy/Lakitu coin RNG |
| V095 | RR | 1 | 115345..116129 (785f) | RR:S2 | **Trivial** | `0` | 3/3 | R:- G:- | 726 | Bit-exact Lockstep across 3/3 shifted RNG & GT |
| V096 | RR | 1 | 116403..116874 (472f) | RR:S4 | **Needs Re-search** | `3` | 0/3 | R:- G:- | 421 | Family B (MAJOR JP PHYSICS): ACT_SLIDE_KICK wall touch zeroes fv (50.9->0.0) on JP at rel=206, losing 12.4 vy on double jump |
| V097 | RR | 1 | 117148..117735 (588f) | RR:S1 | **Trivial** | `0` | 0/3 | R:- G:- | 519 | stage1_pass in SR (0.0u end_dist, RR S1); warp harness hit Upstairs cam-init artifact at rel=88 |
| V098 | RR | 3 | 118009..118727 (719f) | RR:S3 | **Trivial** | `0` | 3/3 | R:- G:- | 633 | Bit-exact Lockstep across 3/3 shifted RNG & GT |
| V099 | RR | 5 | 119001..119405 (405f) | RR:S5 | **Trivial** | `0` | 3/3 | R:- G:- | 354 | Bit-exact Lockstep across 3/3 shifted RNG & GT |
| V100 | TTC | 1 | 119727..120038 (312f) | TTC:S3 | **Trivial** | `0` | 3/3 | R:- G:- | 263 | Bit-exact Lockstep across 3/3 shifted RNG & GT |
| V101 | TTC | 1 | 120306..121776 (1471f) | TTC:100c, TTC:S6 | **Extreme RNG Manip** | `1` | 0/3 | R:- G:- | 1228 | TTC_SPEED_RANDOM (1189 RNG ticks): d=0.00u ALL THE WAY to rel=1358 (100c + 8/8 reds) when RNG matches, then 3u walk into spawned S6! (Pass 1 shortcut: enter STOPPED/SLOW) |
| V102 | TTC | 1 | 122044..122489 (446f) | TTC:S4 | **Extreme RNG Manip** | `0` | 0/3 | R:Y G:N | 327 | TTC_SPEED_RANDOM: pure entry RNG (all=1, rng=True, gt=False), 0 version diff (Pass 1 shortcut: enter STOPPED/SLOW) |
| V103 | TTC | 1 | 122757..123078 (322f) | TTC:S1 | **Extreme RNG Manip** | `0` | 0/3 | R:Y G:N | 238 | TTC_SPEED_RANDOM: pure entry RNG (all=1, rng=True, gt=False), 0 version diff (Pass 1 shortcut: enter STOPPED/SLOW) |
| V104 | TTC | 2 | 123346..123680 (335f) | TTC:S2 | **Extreme RNG Manip** | `0` | 0/3 | R:Y G:N | 247 | TTC_SPEED_RANDOM: pure entry RNG (all=1, rng=True, gt=False), 0 version diff (Pass 1 shortcut: enter STOPPED/SLOW) |
| V105 | TTC | 1 | 123948..124311 (364f) | TTC:S5 | **Extreme RNG Manip** | `0` | 0/3 | R:Y G:N | 263 | TTC_SPEED_RANDOM: pure entry RNG (all=1, rng=True, gt=False), 0 version diff (Pass 1 shortcut: enter STOPPED/SLOW) |
| V106 | WMotR | 1 | 124582..125807 (1226f) | WMotR:S1 | **Trivial** | `0` | 3/3 | R:- G:- | 1042 | Bit-exact Lockstep across 3/3 shifted RNG & GT |
| V107 | BitS | 1 | 126232..127699 (1468f) | BitS:S1 | **Needs Re-search** | `3` | 0/3 | R:- G:- | 769 | Family B (MAJOR JP PHYSICS): fv=395 BLJ wall-kick triggers ACT_BACKWARD_AIR_KB bonk on JP vs ACT_AIR_HIT_WALL (0x8a7) on US at rel=540 |
| V108 | Bowser3 | 1 | 127700..128808 (1109f) | *(none/key/setup)* | **Trivial** | `2` | 3/3 | R:- G:- | 353 | JP mario_ready_to_speak() 87u offset at Bowser 3 0x20001306 (rel=814), but Lockstep still passes 3/3 shifted RNG |

---

## 5. US Control-Group Cross-Verification (`baserom.us.z64`, `#75`)

To rigorously separate **pure game RNG/`gGlobalTimer` sensitivity**, **true isolated JP-vs-US version diffs**, and **warp/cam-init harness artifacts**, `tools/tas120_explore/audit_us_control.py` ran TWO US-vs-US controls across all 109 visits (`tools/tas120_explore/us_control_109.json`, `27.3s`):
1. **`US_WARP` Control**: exact mirror of `audit_jp_divergence.py`'s `sWarpDest` harness on `baserom.us.z64` (`95/109` pass `MATCH_ALL`, exposing exact warp/cam-init harness artifacts!).
2. **`US_INPLACE` Control**: restores real continuous US `entry_frame` snapshots (zero warp artifacts, `109/109` `MATCH_ALL`) and perturbs `gRandomSeed16` / `gGlobalTimer` (`3x SHIFTED`, `MATCH_RNG`, `MATCH_GT`) — unmasking true underlying RNG/GT sensitivity even on the 17 `A2 >= 2` visits!

### 5.1 Pure ROM-Independent RNG / `gGlobalTimer` Sensitivity (All 109 Visits on US)

| US In-Place Class | Count | Visits | Cross-Check vs JP Probe |
|---|---:|---|---|
| **`RNG_GT_Insensitive` (`3/3`)** | **74** | All `Trivial` visits + `V011, V038, V040, V047, V059, V069, V074, V107` | Confirms **7/17 `Needs Re-search`** + `V040` are **100% pure JP-vs-US diffs (zero RNG/GT sensitivity)**! |
| **`Pure_RNG` (`R=1, G=0`)** | **19** | `V002, V014, V018, V019, V023, V026, V027, V057, V070, V077, V079, V082, V091, V094, V101, V102, V103, V104, V105` | Confirms **all 5 TTC visits (`V101..V105`)** and `V014 WF 100c` are pure RNG on US! |
| **`Pure_GT` (`R=0, G=1`)** | **6** | **`V024 BBH`, `V048, V049, V050, V051, V052 LLL`** | **Exact 6/6 match** with JP probe (`Almost Trivial`, pure `gGlobalTimer` cycle wait)! |
| **`Both_RNG_and_GT` (`R=0, G=0`)** | **5** | **`V003 CCM`, `V041 HMC 100c`, `V053 LLL 100c`, `V062 JRB 100c`, `V081 SL 100c`** | Reclassifies **`V081 SL 100c`** from `RNG Manip` -> **`Extreme RNG Manip` (`Both_RNG_and_GT`, `A2=1`)**! |
| **`Mild_RNG_or_GT` (`1-2/3, R=1, G=1`)** | **5** | `V036 BitFS`, `V075 THI`, `V080 THI`, `V087 WDW`, `V096 RR` | Mild sensitivity (`V036` passes `2/3` shifted; `V080`/`V096` mild compound with JP diff). |

### 5.2 Isolated True JP-vs-US Diffs: Compound (`RNG/GT + JP-Diff`) vs Pure (`JP-Diff` Only)

Cross-comparing `US_WARP` vs `JP_WARP` + `US_INPLACE` cleanly splits all **17 `Needs Re-search`** visits (plus `V040`, `V065`, `V101`):

- **10 Compound `RNG/GT + JP-Diff` visits** (need BOTH JP diff handling AND RNG/GT alignment if splicing):
  - **`V053 LLL 100c+S5`**: **`Both_RNG_and_GT` (`0/3`) + MAJOR JP Family B (`A2=3`, shell wall-bonk `fv: 61.7->0`)** — hardest compound visit in 120★!
  - **`V003 CCM S2`**: **`Both_RNG_and_GT` (`0/3`) + JP Family A (`A2=2`)** *(already solved in `pace33`)*
  - **`V002 CCM 100c+S3`** (`Pure_RNG 1/3` + `A2=2`), **`V018 BoB S1`** (`Pure_RNG 1/3` + `A2=2`), **`V019 BoB 100c+S2`** (`Pure_RNG 0/3` + `A2=2`), **`V023 BBH S1`** (`Pure_RNG 0/3` + `A2=2`), **`V027 BBH 100c+S2`** (`Pure_RNG 0/3` + `A2=2`), **`V077 THI 100c+S3`** (`Pure_RNG 0/3` + `A2=2`)
  - **`V080 THI S6`** (`Mild 2/3` + `A2=2`), **`V096 RR S4`** (`Mild 2/3` + **MAJOR JP Family B `A2=3`**)
- **7 Pure `JP-Diff` visits (`RNG_GT_Insensitive` `3/3` — ZERO RNG/GT sensitivity!)**:
  - **`V107 BitS`** (**MAJOR JP Family B `A2=3`** — 100% deterministic wall-kick bonk diff!), **`V038 Castle MIPS1+Toad1`** (`A2=3`), **`V011 WF S1`** (`A2=2`), **`V047 Castle MIPS2`** (`A2=2`), **`V059 SSL Eyerok`** (`A2=2`), **`V069 TTM Ukiki`** (`A2=2`), **`V074 Castle Toad2`** (`A2=2`)
  - *(Also isolated on `US_WARP=True, JP_WARP=False`: **`V040 CotMC`** `A2=1` `TIME_STOP_DIALOG 0x42` (`3/3` zero RNG), **`V065 JRB S5`** minor 1f star-grab timing (`3/3`, passes `stage1_pass`), and **`V101 TTC 100c`** post-`DIALOG_013` 3u S6 walk (`Pure_RNG 0/3`).)*

### 5.3 Confirmed Warp/Cam-Init Harness Artifacts (`US_WARP = False`)

`US_WARP` failed `MATCH_ALL` on **14 visits** (`12` `HARNESS_ARTIFACT_BOTH_FAIL`: `V019, V030, V043, V047, V067, V070, V073, V074, V081, V082, V090, V097` + `2` `US_WARP_FAIL_JP_PASS`: `V029, V049`), confirming:
- All `stage1_pass` false negatives (`V030, V043, V067, V073, V082, V090, V097`) AND **`V070 TTM 100c`** + **`V081 SL 100c`** were Castle-Grounds-warp camera/state artifacts (NOT JP physics diffs!).
- `V019, V047, V074` are confirmed real JP diffs independently via continuous `sync_report.json` (`rel=146 / 122 / 158`) with `US_INPLACE` unmasking `V019` (`Pure_RNG`) vs `V047`/`V074` (`0 RNG`).
