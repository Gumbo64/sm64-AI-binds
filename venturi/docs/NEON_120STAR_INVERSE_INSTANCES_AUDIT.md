# 120★ `Inverse::` Binding Instances Audit — All 90 US Bindings (`star120_us.json`), All 12 JP Bindings, & Top-15 Validated High-ROI JP Opportunities (`star120_jp.json`)

**Branch:** `neon/120star-inverse-instances-audit` (isolated worktree `/tmp/squad_wt/wt-neon-120star-inv-audit`, branched from `master` `14d8c89`)  
**Reproducible Audit Script:** `venturi/tools/audit_120star_inverse_instances.py`  
**Live WASM Ground Truth:**
- **US WR:** `us_v135_cf4_120star_128778_nosave_v083R_267170_FRAMES_WR.m64` (`128,778` frames, `120★`, replayed Frame-0 on `sm64_headless.us.wasm`, `0` RAM edits)
- **JP WR:** `jp_v136_astra_cf4_120star_129176_268096vi.m64` (`129,176` frames, `120★`, replayed Frame-0 on `sm64_headless.jp.wasm`, `0` RAM edits)
- **Scope Guardrails:** Zero Rust files modified; zero `star120_*.json` modified directly (surgical JSON patch spec provided for Astra/Fable + `atlas_audit`); zero `atlas_search` runs launched; port `:18099` untouched.

---

## 1. Executive Summary & The 5 Systemic Smoking Guns

Live Frame-0 WASM replay across both 120★ WRs proves that **57 of 90 (63.3%) `Inverse::` bindings in `star120_us.json`** and **6 of 12 (50.0%) in `star120_jp.json`** require pruning, spatial scoping, or surgical recalibration:

| Atlas | Total `Inverse::` | `KEEP` | `SCOPE_LENS` | `RECALIBRATE` | `PRUNE` | Needs Fix |
|---|---:|---:|---:|---:|---:|---:|
| **`star120_us.json`** | **90** | **33** (36.7%) | **22** (24.4%) | **14** (15.6%) | **21** (23.3%) | **57 (63.3%)** |
| **`star120_jp.json`** | **12** | **6** (50.0%) | **6** (50.0%) | **0** (0.0%) | **0** (0.0%) | **6 (50.0%)** |

### Five Code- & WASM-Verified Smoking Guns

1. **`Inverse::GoTo` Has ZERO Distance/Height Gate in `resolve.rs:429-451` (Exact Root Cause of `14,482/16,577` binds & `0/204` met!):**
   - `venturi/objectives/src/inverse/resolve.rs:430` applies its post-shapes feasibility horizon gate **strictly to `BoundKind::Wallkick | BoundKind::Arc` — NEVER `BoundKind::InverseGoTo`!**
   - Consequently, every `Stage`-level `GoTo ActiveStar` binds on **100% of controllable frames** even when the star is unreachable across the map:
     * `Course_BBH`: **95.6% far** on US / **95.4% far** on JP (`med_hd = 2,853u`, `p90 = 4,834u`, `med_dy = +1,105u`).
     * `Course_RR`: **96.7% far** on US / **96.8% far** on JP (`med_hd = 4,279u`, `p90 = 5,501u`, `med_dy = +1,218u`).
     * `Course_TTC`: **89.9% far** on US / **89.8% far** on JP (`med_hd = 1,899u`, `p90 = 3,423u`, `med_dy = +1,293u`) → directly explains `us_v147_ttc_s5`: `Inverse::GoTo 16,577/203/0`!
     * `Course_THI_Tiny`: **75.8% far** (`med_hd = 2,351u`, `med_dy = -1,301u`).
2. **ALL 5 `Slab` Bindings (`4 × Wallclip` + `1 × PusherClip`) in `star120_us.json` Are Broken (4 Inverted Normals + 1 Height Mismatch + 1 Wrong Lens!):**
   - `clip.rs:4, 931` requires `normal` pointing **entry → exit** and rejects whenever `barrier.side(st.pos) >= 0.0`.
   - **`#6 BitDW Wallclip`** (`normal=[0,0,1]`): Mario clips `z=+1172.6 → +870.0` (**`fwd=0, rev=1`**) → **inverted normal!** Flip to `[0, 0, -1]`.
   - **`#9 WF Wallclip`** (`normal=[1,0,1]`): Cannonless kicks at `side=+70.7 → -5.0` (**`rev=4` vs `fwd=1`**) → **inverted normal!** Flip to `[-0.7071, 0, -0.7071]`.
   - **`#14 BoB Wallclip`** (`normal=[0,0,1]`): Mario BLJs `z=+4358 → +4249` (**`fwd=0, rev=2`**) → **inverted normal!** Flip to `[0, 0, -1]`.
   - **`#17 BoBKingGrabRelease PusherClip`** (`center=[2015.6,1408,519.8]`, `normal=[0.8433,0,0.5374]`): **DOUBLE BUG!** (a) Attached to `BoBKingGrabRelease` (summit `y=4293`) while the slab is the **Chain Chomp gate Bomb-Clip (`y=1408`)** → 100% dead; (b) **inverted normal** (`side=+14.9 → -68.3`, `fwd=0, rev=1`)! Move to a scoped gate lens & flip normal to `[-0.8433, 0, -0.5374]`.
   - **`#20 BBH Wallclip`** (`center=[-101, 592, 102]`, `half_y=170` → `y ∈ [422, 762]`): Mario pins at `x=-151` (`side=-50`) and clips at **`y=0.0`** (`f=30,654→30,659`, `fv=-454.3`), **`422u` below the slab!** Lower `center_y` to `150` (`half_y=200`).
3. **11 of 13 `Inverse::SpeedBuild` Bindings in `star120_us.json` Are Broken, Misplaced, or Competing With `PedroLaunch` (`0/170` in TTC!):**
   - **`#80 TTCPedroBljLow` (`min_speed=400`, box `[1049,-4411,-1248]` `757u` from PEDRO):** Competes directly with `Inverse::DynGeo PedroLaunch` and burned **6.29M GA frames (6.39%)** for **`0/170` met** in live `us_v147_ttc_s5_2c35_pedrofix_10m_12t`! **PRUNE.**
   - **`#30 HMCBoulderTunnelYaw`:** Copy-paste bug — lens is Boulder Tunnel `[-4200,-3200,-4700]`, but `SpeedBuild` box `[-3533,-1841,-7040]` is the **HMC Elevator** (`2,785u` away, `+1,359u` up → `in_box=0, both=0`)!
   - **`#83 Phase4EndlessStairsBLJ`:** Both lens and box `[-210,3174,3050]` sit at the **bottom** of the Endless Stairs (`max_fv_in_lens=34.4, both=0`), whereas the real BLJ runs at `[-264,3302,2338] → [-359,4019,892]` (`fv=-672.8`)!
   - **`#4 BitDW`, `#25 BitFS`, `#87 BitS`:** All 3 place `min_speed=60` on the **Bowser Pipe** (`both=0`, `max_fv_near=48.9..53.7`), while actual BLJs occur `6,000–9,500u` earlier.
   - **`#11 WF`, `#16 BoBKoopaRace`, `#36 SSL`, `#49 THIKoopaRace`, `#56 SLMeadowHarvest`:** All `both=0` (`in_box=0` on 4 of 5!). In particular, `#49 THIKoopaRace` targets the finish flag `[7157,-1535,-6445]` instead of the real **THI Overhang BLJ pin `[-2406,-511,4726]`** (`fv=-386.3`).
   - **Only 2 of 13 are live-verified:** **`#57 SLMeadowRed6Exit`** (`min_speed=62, both=3`) and **`#73 RRCarpetStart`** (`min_speed=60, both=17`).
4. **Wrong Object Slots & Unboarded `DynGeo` Targets Generate Massive `NoSolution` Spam (100% Slot Parity Verified Between US & JP!):**
   - **`#3 BitDW SeesawPitch` (`slot=88`, `board=0f`)** vs real boarded **`slot=89`** (`[1491,1273,512]`, **`board=32f`** on both US & JP!).
   - **`#86 BitS SeesawPitch` (`slot=86`, `board=0f`)** vs real boarded **`slot=85`** (`[-306,-4300,0]`, **`board=35f`** on both US & JP!).
   - **`#79 TTC bhvTTCCog` (`slot=33`, `board=0f`)**: Directly drives **`16,218 NoSolution` rejects** in `us_v147_ttc_s5`! Real boarded cogs are `slot=31` (`board=5f`), `32` (`2f`), `94` (`3f`).
   - **`#82 TTCUpperCogRng bhvTTCRotatingSolid` (`slot=6`, `board=0f, min_d=1264u`)**: Never approached! Real boarded rotating solid is `slot=5` (`[-1314,-2892,1353]`, `board=16f`).
   - **`#34 LLL_Volcano` (`slot=84`, `board=0f, min_d=875u`)** & **`#88 BitS` (`slot=87`, `board=0f, min_d=1030u`)**: Never boarded on WR routes.
5. **`Inverse::EnemyLure` `Contact/Launch` Is Structurally Incompatible With `bhvSpindrift` / `bhvHeaveHo` / `bhvSkeeter` (Exact Root Cause of `5,124..5,229 NoSolution` in SL!):**
   - `contact.rs:964` only recognizes `ACT_FORWARD_ROLLOUT | ACT_BACKWARD_AIR_KB | ACT_FORWARD_AIR_KB | ACT_GRABBED` — **NOT** `ACT_TWIRLING` (`0x108008A4` from `bhvSpindrift`) or `ACT_THROWN_BACKWARD` (`0x010208BE` from `bhvHeaveHo`)!
   - **`#54 Course_SL` (`slot=34 bhvSpindrift Launch`)** sits globally on `Course_SL`, never comes within `587u` of Mario (`0` interactions), and rejects `dist > 1600` on `96.2%` of frames → **`5,124..5,229 NoSolution` rejects** in live 5-min SL runs (`us_v147_sl_k42_after_red6_5m_12t`, `Inverse::EnemyLure: 220/0/0`)!
   - **`#60 SLMeadowLastCoin` (`slot=29 bhvSpindrift Launch`)** has Mario riding the Koopa Shell (`0x281089a`) past it (`0` launches). Same for global `#63` (`WDW bhvSkeeter`), `#64` (`WDW bhvHeaveHo`), `#65` (`WDW bhvChuckya`, `held=0, min_d=564u`).
   - Meanwhile, **`#47 Course_THI_Huge Cannon`** & **`#67 Course_RR Cannon`** see **`0` `ACT_IN_CANNON` frames across the entire US & JP 120★ WRs** and log `VelOrAction` rejects on 100% of course expansions — move both under `THICannonFire` / `RRCannonFire`.

---

## 2. Exact `venturi/objectives/src/inverse/resolve.rs` Recommendation (`Inverse::GoTo` Horizon Gate)

### Root Cause (Confirmed Line-by-Line)
In `venturi/objectives/src/inverse/resolve.rs:429-451`:
```rust
    // Feasibility gate: reject Wallkick / Arc when the target is unreachable.
    if matches!(binding.kind, BoundKind::Wallkick | BoundKind::Arc) {
        if let Some(shape) = shapes.first() {
            ...
        }
    }
```
`BoundKind::InverseGoTo` has **no distance or height gate**, identical to the BitFS 72.64% `GoTo` flood bug. On 120★, this causes `Course_BBH`, `Course_RR`, `Course_TTC`, `Course_THI_Tiny`, and boss/red-coin `GoTo` bindings to bind on **100% of controllable frames** (`16,577/16,577` in `us_v147_ttc_s5`, `0/203` met; `14,482/14,482` in `us_v146_ttc_s1`, `0/204` met).

### Recommended Surgical Fix (for Astra/Fable to apply + unit-test)
1. **Extend `resolve.rs:430` to gate `BoundKind::InverseGoTo`** (exempting `TargetVolume::Painting { .. }` and `TargetVolume::GuideTransition { .. }`, which are already horizon-bounded by `RngLens` / `lookahead_max`), using `shape.project(st.pos)` (nearest point on volume, not center, so wide boxes aren't penalized):
   ```rust
   BoundKind::InverseGoTo
       if !matches!(target, TargetVolume::Painting { .. } | TargetVolume::GuideTransition { .. }) =>
   {
       let near = shape.project(st.pos);
       let dy = near[1] - st.pos[1];
       let hdist = st.hdist(near);
       if hdist > 1500. || dy > 600. || dy < -900. {
           return None;
       }
   }
   ```
   *Impact measured on `us_v135` & `jp_v136`:* Cuts useless `Inverse::GoTo` binds by **89.8%–96.8%** in `BBH`, `RR`, and `TTC`, **80.8%** in `SLMeadowRed6Exit`, and **84.6%–97.2%** in `WFWhompKing` / `SSLKlepto`, while keeping **100%** of local star grabs (`hd <= 1500, dy ∈ [-900, 600]`) and **78%** of `BBH NearestDoor` binds intact!
2. **Update `resolve.rs:281` `reason()` classifier** so `GoTo` horizon rejections report `RejectReason::Dist` (matching `PedroLaunch`/`Bully`) instead of `Other`.
3. **(Optional follow-up in `contact.rs:964`):** If `bhvSpindrift` or `bhvHeaveHo` `Launch` is ever desired later, add `ACT_TWIRLING (0x1080_08A4)` and `ACT_THROWN_BACKWARD (0x0102_08BE)` to `contact.rs:964`; until then, prune `#54, #60, #63, #64`.

---

## 3. Complete Instance-by-Instance Audit of All 90 `star120_us.json` `Inverse::` Bindings

Generated deterministically by `venturi/tools/audit_120star_inverse_instances.py` against `us_v135` (`128,778` frames, `120★`).  
*Columns:* `Ctrl` = controllable frames matching node scope; `Elig` = frames passing live solver preconditions (`resolve.rs`/`contact.rs`/`dynamic.rs`/`clip.rs`/`enemy.rs`/`speedbuild.rs`).

| # | Node | Kind | Target Summary | `w` | `Ctrl` | `Elig` | Live `us_v135` Metric | Verdict | Surgical Patch Action |
|---:|---|---|---|---:|---:|---:|---|---|---|
| 1 | `Course_BitDW` | `Inverse::Arc` | `Box [6636,2687,18]..[6996,3047,378]` (pipe) | 2 | 772 | 54 | `in_box=8f, min_d=60u` | **SCOPE_LENS** | Move under new `BitDWPipe` Lens (`center=[6816,2867,198], r=700, grid_log2=0`). |
| 2 | `Course_BitDW` | `Inverse::Wallkick` | `Box [6636,2687,18]..[6996,3047,378]` (pipe) | 2 | 772 | 21 | Identical box to #1 (`in_box=8f`) | **PRUNE** | Redundant duplicate pipe box; pipe entry doesn't use wallkick solver. |
| 3 | `Course_BitDW` | `Inverse::DynGeo` | `SeesawPitch slot=88 pitch=2048` | 2 | 772 | 96 | **`board=0f`, `min_d=594u`** | **RECALIBRATE** | Wrong seesaw! Change `slot: 88 -> 89` (`[1491,1273,512]`, **`board=32f`**) & scope under `Near(bhvSeesawPlatform, r=1200)`. |
| 4 | `Course_BitDW` | `Inverse::SpeedBuild` | `Box [6696,2747,78]..[6936,2987,318] min=60` | 2 | 772 | 172 | **`both=0`**, `max_fv_near=52.9` | **PRUNE** | Pipe speed target unreachable; actual BLJ is `8,769u` earlier at `[184,-1550,3858]`. |
| 5 | `Course_BitDW` | `Inverse::DynGeo` | `Contact slot=87 bhvSlidingPlatform2 Board` | 2 | 772 | 19 | `board=5f, min_d=840u` | **SCOPE_LENS** | Move under `BitDWMovingPlats` / `Near(bhvSlidingPlatform2, r=1200)`. |
| 6 | `Course_BitDW` | `Inverse::Wallclip` | `Slab [-2244,-837,920] n=[0,0,1]` | 2 | 772 | 2 | **`fwd=0, rev=1`** (`z=1173→870`) | **RECALIBRATE** | **INVERTED NORMAL!** Flip `normal: [0,0,1] -> [0,0,-1]`. |
| 7 | `Course_WF` | `Inverse::Arc` | `ActiveStar` | 2 | 2462 | 1032 | `med_hd=2001u`, gated by `resolve.rs:444` | **KEEP** | Keep (`resolve.rs:444` horizon-gated). |
| 8 | `Course_WF` | `Inverse::Wallkick` | `ActiveStar` | 2 | 2462 | 132 | `elig=5.4%`, two-phase gated | **KEEP** | Keep (`resolve.rs:331+436` gated). |
| 9 | `Course_WF` | `Inverse::Wallclip` | `Slab [3172.6,997.4,3893.4] n=[1,0,1]` | 2 | 2462 | 50 | **`rev=4` vs `fwd=1`** (Cannonless!) | **RECALIBRATE** | **INVERTED NORMAL for Cannonless!** Flip `normal -> [-0.7071, 0, -0.7071]`. |
| 10 | `Course_WF` | `Inverse::DynGeo` | `Contact slot=73 bhvRotatingPlatform Board` | 2 | 2462 | 297 | **`board=40f`**, `min_d=81u` | **SCOPE_LENS** | Real boarded platform; move under `Near(bhvRotatingPlatform, r=1100)` to stop far `NoSolution` rejects. |
| 11 | `Course_WF` | `Inverse::SpeedBuild` | `Box [155,3561,-113]..[395,3801,127] min=48` | 2 | 2462 | 1080 | **`both=0`**, `max_fv_near=47.0` | **PRUNE** | Whomp King arena never hits `fv>=48` inside box (`both=0`). |
| 12 | `WFWhompKing` | `Inverse::GoTo` | `Box [155,3561,-113]..[395,3801,127]` | 2 | 2196 | 2196 | `in_box=46f`, `far=84.6%` (in act 1) | **RECALIBRATE** | Rely on `WFWhompKing(max_dist=1500)` + add `resolve.rs` `GoTo` horizon gate. |
| 13 | `Course_BoB` | `Inverse::Arc` | `ActiveStar` | 2 | 4199 | 242 | `med_hd=5183u`, `p90=9448u` | **SCOPE_LENS** | Move under `BoBStar(max_dist=1200)` to eliminate 94% `NoSolution` rejects. |
| 14 | `Course_BoB` | `Inverse::Wallclip` | `Slab [2261,848,4352] n=[0,0,1]` | 2 | 4199 | 25 | **`fwd=0, rev=2`** (`z=4358→4249`) | **RECALIBRATE** | **INVERTED NORMAL!** Flip `normal: [0,0,1] -> [0,0,-1]`. |
| 15 | `BoBKingBobomb` | `Inverse::EnemyLure` | `Contact slot=113 bhvKingBobomb Throw` | 2 | 4199 | 290 | **`held=52f`**, `min_d=5u` | **KEEP** | Scoped by `BossHit(max_dist=1400)` & live-verified! |
| 16 | `BoBKoopaRace` | `Inverse::SpeedBuild` | `Box [3252,4173,-4489]..[3492,4413,-4249] min=48` | 2 | 4199 | 2337 | **`in_box=0, both=0`**, `min_d=261u` | **PRUNE** | Flag box never entered at `fv>=48`. |
| 17 | `BoBKingGrabRelease` | `Inverse::PusherClip` | `Slab [2015.6,1408,519.8] n=[0.843,0,0.537]` | 2 | 4199 | 12 | **DOUBLE BUG: wrong lens + `fwd=0, rev=1`** | **RECALIBRATE** | Move from summit lens `BoBKingGrabRelease` to new `BoBBombClipGate` (`center=[2016,1408,520], r=500`) & flip `normal -> [-0.8433, 0, -0.5374]`. |
| 18 | `Course_BBH` | `Inverse::GoTo` | `ActiveStar` | 3.0 | 3850 | 3850 | **`far=95.6%`**, `med_hd=2853u, dy=+1105u` | **SCOPE_LENS** | Global `GoTo` flood! Move under `BBHStar(max_dist=1200)` + gate `resolve.rs`. |
| 19 | `Course_BBH` | `Inverse::GoTo` | `NearestDoor` | 2.0 | 3850 | 3850 | `med_hd=714u`, `far=22.2%` | **KEEP** | Local door navigation; clean once `resolve.rs` adds `GoTo` horizon gate. |
| 20 | `Course_BBH` | `Inverse::Wallclip` | `Slab [-101,592,102] n=[1,0,0]` | 2 | 3850 | 153 | **`fwd=0, rev=0`** (clips at `y=0`, `422u` below slab!) | **RECALIBRATE** | Lower `center` to `[-101, 150, 102]` with `half_extents: [180, 200, 1]` to cover actual `y=0` stair BLJ clip. |
| 21 | `BBHGhostHuntBigBooFlight` | `Inverse::EnemyLure` | `EnemyPose bhvGhostHuntBigBoo [1469,216,799]` | 2 | 647 | 19 | **`obj_to_tgt=0.8u`**, `slot=80` | **KEEP** | Scoped (`max_dist=1500, star=[5,0]`) & sub-1u accurate! |
| 22 | `Course_BitFS` | `Inverse::Arc` | `Box [6555,3501,-81]..[6915,3861,279]` (pipe) | 2 | 1309 | 95 | `in_box=3f, min_d=129u` | **SCOPE_LENS** | Move under new `BitFSPipe` Lens (`center=[6735,3681,99], r=700, grid_log2=0`). |
| 23 | `Course_BitFS` | `Inverse::Wallkick` | `Box [6555,3501,-81]..[6915,3861,279]` (pipe) | 2 | 1309 | 30 | Identical box to #22 | **PRUNE** | Redundant duplicate pipe box. |
| 24 | `Course_BitFS` | `Inverse::DynGeo` | `SeesawPitch slot=73 pitch=2048` | 2 | 1309 | 204 | **`board=13f`**, `min_d=224u` | **SCOPE_LENS** | Real boarded seesaw, but global on `Course_BitFS`; move under `Near(bhvSeesawPlatform, r=1200)`. |
| 25 | `Course_BitFS` | `Inverse::SpeedBuild` | `Box [6615,3561,-21]..[6855,3801,219] min=60` | 2 | 1309 | 412 | **`both=0`**, `max_fv_near=53.7` | **PRUNE** | Pipe speed target unreachable; actual BLJ is `5,913u` earlier at `[3045,-925,462]`. |
| 26 | `Course_BitFS` | `Inverse::DynGeo` | `Contact slot=85 bhvPlatformOnTrack Board` | 2 | 1309 | 73 | `board=4f, min_d=367u` | **SCOPE_LENS** | Move under `Near(bhvPlatformOnTrack, r=1200)`. |
| 27 | `Course_CotMC` | `Inverse::GoTo` | `ActiveStar` | 3.0 | 410 | 14 | **`far=0.0%`**, `med_hd=305u` | **KEEP** | Star only spawns after 8th red coin right beside Mario; 0% spam. |
| 28 | `Course_HMC` | `Inverse::Arc` | `ActiveStar` | 2 | 4341 | 1214 | `elig=28.0%`, gated by `resolve.rs:444` | **KEEP** | Keep (`resolve.rs:444` gated). |
| 29 | `HMCElevatorNear` | `Inverse::DynGeo` | `Contact slot=109 bhvHmcElevatorPlatform Board` | 2 | 4341 | 445 | **`board=339f`**, `min_d=122u` | **KEEP** | Scoped (`Near r=1100`) & highest-boarded platform in the entire game! |
| 30 | `HMCBoulderTunnelYaw` | `Inverse::SpeedBuild` | `Box [-3653,-1961,-7160]..[-3413,-1721,-6920] min=48` | 2 | 27 | 27 | **COPY-PASTE BUG: `in_box=0, both=0` (`2,785u` away!)** | **RECALIBRATE** | Box is HMC Elevator, not Boulder Tunnel `[-4200,-3200,-4700]`! Recalibrate to `[-4400,-3350,-5300]..[-4000,-3050,-4600]` (`fv=-416` in tunnel) or prune. |
| 31 | `Course_LLL` | `Inverse::EnemyLure` | `EnemyPose bhvBigBully [0,307,-4500]` | 2 | 2435 | 2368 | `obj_to_tgt=33.0u`, `slots={67,68}` | **SCOPE_LENS** | Accurate pose, but global on `Course_LLL`; move under `LLLBullies`. |
| 32 | `LLLBullies` | `Inverse::EnemyLure` | `EnemyPose bhvSmallBully [4199,307,-5476]` | 2 | 2435 | 1872 | **`obj_to_tgt=1.2u`** | **KEEP** | Scoped (`BullyPushOff max_dist=1100`) & 1.2u verified! |
| 33 | `Course_LLL_Volcano` | `Inverse::Arc` | `ActiveStar` | 2 | 424 | 101 | `elig=23.8%`, gated by `resolve.rs:444` | **KEEP** | Keep. |
| 34 | `Course_LLL_Volcano` | `Inverse::DynGeo` | `Contact slot=84 bhvPlatformOnTrack Board` | 2 | 424 | 103 | **`board=0f`**, `min_d=875u` | **PRUNE** | Volcano track is skipped on WR route (`board=0f`). |
| 35 | `Course_SSL` | `Inverse::Arc` | `ActiveStar` | 2 | 2497 | 329 | `med_hd=4988u, p90=8172u` | **SCOPE_LENS** | Move under `SSLStar(max_dist=1200)` to stop 87% `NoSolution` rejects. |
| 36 | `Course_SSL` | `Inverse::SpeedBuild` | `Box [1669,904,644]..[1909,1144,884] min=80` | 2 | 2497 | 1200 | **`in_box=0, both=0`**, `min_d=223u` | **PRUNE** | Box never entered in `us_v135`. |
| 37 | `SSLKlepto` | `Inverse::GoTo` | `Box [1669,1108,-2699]..[1909,1348,-2459]` | 2 | 2497 | 2497 | `in_box=0`, `min_d=167u` | **RECALIBRATE** | Recalibrate box to Klepto intercept `[1300,1150,-2600]..[1650,1450,-2250]` (`mpos=[1456,1377,-2353]`) + `resolve.rs` `GoTo` gate. |
| 38 | `Course_SSL_Pyramid` | `Inverse::DynGeo` | `Contact slot=19 bhvPyramidElevator Board` | 2 | 952 | 90 | **`board=118f`**, `min_d=0u` | **SCOPE_LENS** | Real boarded elevator; move under `Near(bhvPyramidElevator, r=1100)`. |
| 39 | `Course_SSL_Eyerok` | `Inverse::Arc` | `ActiveStar` | 2 | 592 | 4 | `med_hd=181u` | **KEEP** | Compact arena, short-lived star. |
| 40 | `SSLEyerokBoss` | `Inverse::GoTo` | `Box [380,-1654,-3513]..[620,-1414,-3273]` | 2 | 592 | 592 | `far=3.2%`, `med_hd=635u` | **KEEP** | Compact Eyerok arena (`96.8%` local). |
| 41 | `PreRRPaintingRng` | `Inverse::GoTo` | `Painting course=15` | 3.0 | 8 | 8 | Scoped `RngLens(r=450)` | **KEEP** | Clean hub painting guide. |
| 42 | `PreTTCPaintingRng` | `Inverse::GoTo` | `Painting course=14` | 3.0 | 13 | 13 | Scoped `RngLens(r=450)` | **KEEP** | Clean hub painting guide. |
| 43 | `PreTTCSingleStarRng` | `Inverse::GoTo` | `Painting course=14` | 3.0 | 52 | 52 | Scoped `RngLens(r=450)` | **KEEP** | Clean hub painting guide. |
| 44 | `PreTTCSingleStarRng` | `Inverse::RngSteer` | `RuntimeRng` | 4 | 52 | 52 | Scoped `RngLens(r=450)` | **KEEP** | Drives TTC hub 0f fast-draw RNG dialing. |
| 45 | `PreSLPaintingRng` | `Inverse::GoTo` | `Painting course=10` | 4.0 | 8 | 8 | Scoped `RngLens(r=450)` | **KEEP** | Clean hub painting guide. |
| 46 | `Course_THI_Huge` | `Inverse::GoTo` | `ActiveStar` | 3.0 | 2247 | 10 | **`far=0.0%`**, `med_hd=48u` | **KEEP** | Star only tangible right at grab (`10f`). |
| 47 | `Course_THI_Huge` | `Inverse::Cannon` | `ActiveStar` | 4.0 | 2247 | 0 | **`0` `ACT_IN_CANNON` frames in 120★ WR!** | **SCOPE_LENS** | Move under `THICannonFire` to stop 100% `VelOrAction` reject noise. |
| 48 | `Course_THI_Huge` | `Inverse::Arc` | `ActiveStar` | 2 | 2247 | 10 | `med_hd=48u` | **KEEP** | Clean (`10f` only). |
| 49 | `THIKoopaRace` | `Inverse::SpeedBuild` | `Box [7037,-1655,-6565]..[7277,-1415,-6325] min=48` | 2 | 2247 | 879 | **`in_box=0, both=0`**, `min_d=173u` | **PRUNE** | Flag box missed; replace with overhang BLJ `SpeedBuild` under `THIBljSites` (`[-2650,-560,4520]..[-2220,-400,4880]`, `min_speed=180`). |
| 50 | `Course_THI_Tiny` | `Inverse::GoTo` | `ActiveStar` | 3.0 | 539 | 66 | **`far=75.8%`**, `med_hd=2351u, dy=-1301u` | **SCOPE_LENS** | Move under `THITinyStar(max_dist=1200)` + gate `resolve.rs`. |
| 51 | `Course_THI_Cave` | `Inverse::GoTo` | `ActiveStar` | 3.0 | 918 | 12 | **`far=0.0%`**, `med_hd=299u` | **KEEP** | Star only spawns after 8th red / Wiggler (`12f`). |
| 52 | `Course_THI_Cave` | `Inverse::Arc` | `ActiveStar` | 2 | 918 | 12 | `med_hd=299u` | **KEEP** | Clean (`12f` only). |
| 53 | `THIWiggler` | `Inverse::GoTo` | `Box [144,1929,-1733]..[384,2169,-1493]` | 2 | 918 | 918 | `in_box=0`, `far=79.7%`, `med_hd=1950u` | **RECALIBRATE** | Gate in `resolve.rs` + tighten `THIWiggler` lens/box to Wiggler arena. |
| 54 | `Course_SL` | `Inverse::EnemyLure` | `Contact slot=34 bhvSpindrift Launch` | 2 | 1834 | 69 | **`5,124–5,229 NoSolution`! `min_d=587u`, `TWIRLING` unsupported** | **PRUNE** | Global `Course_SL` dead binding; `contact.rs:964` rejects `ACT_TWIRLING` & 96.2% `dist>1600`. |
| 55 | `SLStar` | `Inverse::GoTo` | `ActiveStar` | 4 | 1834 | 1834 | Scoped by `StarCollect(max_dist=1200)` | **KEEP** | Properly scoped in Rust (`max_dist=1200`); model template for other courses! |
| 56 | `SLMeadowHarvest` | `Inverse::SpeedBuild` | `Box [-1920,1000,-4020]..[-1680,1240,-3780] min=60` | 2 | 111 | 111 | **`in_box=0, both=0`**, `max_fv_near=55.1` | **PRUNE** | Never reaches `fv>=60` in box inside `SLMeadowHarvest`. |
| 57 | `SLMeadowRed6Exit` | `Inverse::SpeedBuild` | `Box [3223,1160,-5124]..[3463,1400,-4884] min=62` | 2 | 1834 | 977 | **`in_box=3f, both=3f`**, `max_fv_near=66.3` | **KEEP** | One of only 2 live-verified `SpeedBuild` boxes! |
| 58 | `SLMeadowRed6Exit` | `Inverse::GoTo` | `NearestRedCoin` | 5 | 1834 | 1723 | `far=80.8%`, `med_hd=3487u` | **RECALIBRATE** | Fixed automatically by `resolve.rs` `GoTo` horizon gate (`hd<=1500, dy∈[-900,600]`). |
| 59 | `SLMeadowLastCoin` | `Inverse::GoTo` | `NearestRedCoin` | 5 | 169 | 165 | `far=30.3%`, `med_hd=935u` | **RECALIBRATE** | Mostly local (`69.7%`); clean once `resolve.rs` adds `GoTo` horizon gate. |
| 60 | `SLMeadowLastCoin` | `Inverse::EnemyLure` | `Contact slot=29 bhvSpindrift Launch` | 2 | 169 | 23 | **Shell-riding `0x281089a` + `TWIRLING` unsupported** | **PRUNE** | `0/220` met in live SL; `contact.rs:964` cannot recognize Spindrift bounce. |
| 61 | `Course_WDW` | `Inverse::Arc` | `ActiveStar` | 2 | 2086 | 315 | `med_hd=3249u, p90=6807u` | **SCOPE_LENS** | Move under `WDWStar(max_dist=1200)` to stop 85% `NoSolution` rejects. |
| 62 | `Course_WDW` | `Inverse::DynGeo` | `Contact slot=67 bhvWdwExpressElevatorPlatform Board` | 2 | 2086 | 325 | **`board=120f`**, `min_d=87u` | **SCOPE_LENS** | Real boarded elevator; move under `Near(bhvWdwExpressElevatorPlatform, r=1100)`. |
| 63 | `Course_WDW` | `Inverse::EnemyLure` | `Contact slot=62 bhvSkeeter Launch` | 2 | 2086 | 301 | `min_d=178u`, `contact.rs:964` mismatch | **PRUNE** | Global `Course_WDW` `NoSolution` spam (`85.6%` reject). |
| 64 | `Course_WDW` | `Inverse::EnemyLure` | `Contact slot=20 bhvHeaveHo Launch` | 2 | 2086 | 137 | `min_d=278u`, `ACT_THROWN_BACKWARD` unsupported | **PRUNE** | Global `Course_WDW` `NoSolution` spam (`93.4%` reject) + action mismatch. |
| 65 | `Course_WDW` | `Inverse::EnemyLure` | `Contact slot=19 bhvChuckya Throw` | 2 | 2086 | 26 | **`held=0f`**, `min_d=564u` | **PRUNE** | Never grabbed in WDW (`98.8%` reject). |
| 66 | `Course_RR` | `Inverse::GoTo` | `ActiveStar` | 3.0 | 3548 | 3548 | **`far=96.7%`**, `med_hd=4279u, dy=+1218u` | **SCOPE_LENS** | Global `GoTo` flood! Move under `RRStar(max_dist=1200)` + gate `resolve.rs`. |
| 67 | `Course_RR` | `Inverse::Cannon` | `ActiveStar` | 4.0 | 3548 | 0 | **`0` `ACT_IN_CANNON` frames in 120★ WR!** | **SCOPE_LENS** | Move under `RRCannonFire` to stop 100% `VelOrAction` reject noise. |
| 68 | `Course_RR` | `Inverse::Arc` | `ActiveStar` | 2 | 3548 | 213 | `med_hd=4279u, p90=5501u` | **SCOPE_LENS** | Move under `RRStar(max_dist=1200)` to stop 94% `NoSolution` rejects. |
| 69 | `Course_RR` | `Inverse::Wallkick` | `ActiveStar` | 2 | 3548 | 58 | Two-phase gated (`elig=1.6%`) | **KEEP** | Clean (or move under `RRStar` with #66/#68). |
| 70 | `Course_RR` | `Inverse::DynGeo` | `Contact slot=118 bhvPlatformOnTrack Board` | 2 | 3548 | 412 | **`board=103f`**, `min_d=64u` | **SCOPE_LENS** | Real boarded carpet; move under `RRCarpetNear(r=900)`. |
| 71 | `Course_RR` | `Inverse::DynGeo` | `Contact slot=103 bhvSwingPlatform Board` | 2 | 3548 | 146 | **`board=69f`**, `min_d=102u` | **SCOPE_LENS** | Real boarded swing; move under `RRCarpetNear(r=900)`. |
| 72 | `RRCarpetStart` | `Inverse::DynGeo` | `Contact slot=121 bhvPlatformOnTrack Board` | 2 | 157 | 157 | **`board=39f`**, `in_lens=157f` | **KEEP** | Scoped (`PhaseLens r=700`) & live-verified! |
| 73 | `RRCarpetStart` | `Inverse::SpeedBuild` | `Box [4090,-1953,1984]..[4330,-1713,2224] min=60` | 2 | 157 | 157 | **`in_box=34f, both=17f`**, `max_fv_near=195.3` | **KEEP** | Scoped & live-verified carpet BLJ! |
| 74 | `RRCruiser` | `Inverse::GoTo` | `ActiveStar` | 2 | 120 | 120 | Scoped `PhaseLens(r=700)` (`120f`) | **KEEP** | Keep once #66 moves to `RRStar` + `resolve.rs` adds `GoTo` gate. |
| 75 | `Course_TTC` | `Inverse::DynGeo` | `PedroLaunch slot=11` | 3 | 1830 | 178 | **`lineage_top=14`!** `slot=11` exact (`board=35f`) | **KEEP** | Crown jewel TTC solver (keep `w=3`–`4`). |
| 76 | `Course_TTC` | `Inverse::Wallkick` | `ActiveStar` | 2 | 1830 | 342 | Two-phase gated (`elig=18.7%`) | **KEEP** | Productive after Fable #9's `7895734` gate (`1/6` met in S1). |
| 77 | `Course_TTC` | `Inverse::Arc` | `ActiveStar` | 2 | 1830 | 758 | Horizon-gated (`9/129` met in S1!) | **KEEP** | Productive after Fable #9's `7895734` gate. |
| 78 | `Course_TTC` | `Inverse::GoTo` | `ActiveStar` | 3.0 | 1830 | 1830 | **`far=89.9%` (`16,577/203/0` in live S5!)** | **SCOPE_LENS** | Global `GoTo` flood! Move under `TTCStar(max_dist=1200)` + gate `resolve.rs`. |
| 79 | `Course_TTC` | `Inverse::DynGeo` | `Contact slot=33 bhvTTCCog Board` | 2 | 1830 | 88 | **`board=0f`, `16,218 NoSolution` in live S5!** | **PRUNE** | Wrong/unboarded cog (`min_d=349u`); replace with `slot=31` (`board=5f`) scoped locally or prune. |
| 80 | `TTCPedroBljLow` | `Inverse::SpeedBuild` | `Box [929,-4531,-1368]..[1169,-4291,-1128] min=400` | 2 | 200 | 200 | **`0/170` met (6.29M GA frames wasted in S5!)** | **PRUNE** | Box is `757u` from PEDRO & competes directly with `PedroLaunch`. |
| 81 | `TTCPendulumOpening` | `Inverse::RngSteer` | `TtcFastDraw slot=11` | 4 | 1023 | 169 | **`slot=11` exact**, `10/69` met in live S1 | **KEEP** | Core TTC fast-draw RNG steerer! |
| 82 | `TTCUpperCogRng` | `Inverse::DynGeo` | `Contact slot=6 bhvTTCRotatingSolid Board` | 2 | 526 | 59 | **`board=0f`, `min_d=1264u`** | **PRUNE** | Never boarded or approached (`slot=5` is the boarded rotating solid, `board=16f`). |
| 83 | `Phase4EndlessStairsBLJ` | `Inverse::SpeedBuild` | `Box [-330,3054,2930]..[-90,3294,3170] min=100` | 2 | 53 | 53 | **`both=0, max_fv_in_lens=34.4`** (stairs bottom!) | **RECALIBRATE** | Move lens & box up the stairs to `[-420,3280,850]..[-180,4050,2400]` (`fv=-672.8`!). |
| 84 | `Course_BitS` | `Inverse::Arc` | `Box [171,6472,-6210]..[531,6832,-5850]` (pipe) | 2 | 1134 | 105 | `in_box=28f, min_d=23u` | **SCOPE_LENS** | Move under existing `BitSPipe` Lens (`center=[351,6652,-6030], r=600`). |
| 85 | `Course_BitS` | `Inverse::Wallkick` | `Box [171,6472,-6210]..[531,6832,-5850]` (pipe) | 2 | 1134 | 48 | Identical box to #84 | **PRUNE** | Redundant duplicate pipe box. |
| 86 | `Course_BitS` | `Inverse::DynGeo` | `SeesawPitch slot=86 pitch=2048` | 2 | 1134 | 84 | **`board=0f`, `min_d=949u`** | **RECALIBRATE** | Wrong seesaw! Change `slot: 86 -> 85` (`[-306,-4300,0]`, **`board=35f`** on US & JP!) & scope locally. |
| 87 | `Course_BitS` | `Inverse::SpeedBuild` | `Box [231,6532,-6150]..[471,6772,-5910] min=60` | 2 | 1134 | 259 | **`both=0`**, `max_fv_near=48.9` | **PRUNE** | Pipe speed target unreachable; actual BLJ is `9,519u` earlier at `[-1350,-1030,-671]`. |
| 88 | `Course_BitS` | `Inverse::DynGeo` | `Contact slot=87 bhvActivatedBackAndForthPlatform Board` | 2 | 1134 | 16 | **`board=0f`, `min_d=1030u`** | **PRUNE** | Never boarded in 120★ WR route. |
| 89 | `Bowser3` | `Inverse::Arc` | `ActiveStar` | 2 | 580 | 3 | Grand Star grab only (`3f`) | **KEEP** | Clean. |
| 90 | `Bowser3GrandStar` | `Inverse::GoTo` | `ActiveStar` | 2 | 580 | 3 | `far=0.0%`, scoped `StarCollect(max_dist=3000)` | **KEEP** | Clean. |

---

## 4. Audit of All 12 Existing `star120_jp.json` Bindings & US↔JP Slot Parity Proof

### 4.1 All 12 Existing JP Bindings (Live `jp_v136` Replay)

| # | Node | Kind | Target | `w` | `Ctrl` | `Elig` | Live `jp_v136` Metric | Verdict | Action |
|---:|---|---|---|---:|---:|---:|---|---|---|
| 1 | `Course_BBH` | `Inverse::GoTo` | `ActiveStar` | 3.0 | 3908 | 3908 | **`far=95.4%`**, `med_hd=2850u` | **SCOPE_LENS** | Move under existing `BBHStar(max_dist=1200)` + gate `resolve.rs`. |
| 2 | `Course_BBH` | `Inverse::GoTo` | `NearestDoor` | 2.0 | 3908 | 3908 | `med_hd=742u, far=21.9%` | **KEEP** | Local door nav; clean once `resolve.rs` adds `GoTo` gate. |
| 3 | `Course_CotMC` | `Inverse::GoTo` | `ActiveStar` | 3.0 | 426 | 15 | `far=0.0%, med_hd=297u` | **KEEP** | Clean (`15f`). |
| 4 | `PreRRPaintingRng` | `Inverse::GoTo` | `Painting course=15` | 3.0 | 8 | 8 | Scoped `RngLens(r=450)` | **KEEP** | Clean. |
| 5 | `PreTTCPaintingRng` | `Inverse::GoTo` | `Painting course=14` | 3.0 | 13 | 13 | Scoped `RngLens(r=450)` | **KEEP** | Clean. |
| 6 | `Course_THI_Huge` | `Inverse::GoTo` | `ActiveStar` | 3.0 | 2349 | 10 | `far=0.0%, med_hd=110u` | **KEEP** | Clean (`10f`). |
| 7 | `Course_THI_Huge` | `Inverse::Cannon` | `ActiveStar` | 4.0 | 2349 | 0 | **`0` cannon frames in JP WR!** | **SCOPE_LENS** | Move under existing `THICannonFire`. |
| 8 | `Course_THI_Tiny` | `Inverse::GoTo` | `ActiveStar` | 3.0 | 539 | 66 | **`far=75.8%`**, `med_hd=2222u` | **SCOPE_LENS** | Move under existing `THITinyStar(max_dist=1200)` + gate `resolve.rs`. |
| 9 | `Course_THI_Cave` | `Inverse::GoTo` | `ActiveStar` | 3.0 | 921 | 12 | `far=0.0%, med_hd=299u` | **KEEP** | Clean (`12f`). |
| 10 | `Course_RR` | `Inverse::GoTo` | `ActiveStar` | 3.0 | 3571 | 3571 | **`far=96.8%`**, `med_hd=4314u` | **SCOPE_LENS** | Move under existing `RRStar(max_dist=1200)` + gate `resolve.rs`. |
| 11 | `Course_RR` | `Inverse::Cannon` | `ActiveStar` | 4.0 | 3571 | 0 | **`0` cannon frames in JP WR!** | **SCOPE_LENS** | Move under existing `RRCannonFire`. |
| 12 | `Course_TTC` | `Inverse::GoTo` | `ActiveStar` | 3.0 | 1839 | 1839 | **`far=89.8%`**, `med_hd=1901u` | **SCOPE_LENS** | Move under existing `TTCStar(max_dist=1200)` + gate `resolve.rs`. |

### 4.2 US ↔ JP Object Slot Parity Proof (Live WASM)
Every static level-load dynamic object audited across both `sm64_headless.us.wasm` and `sm64_headless.jp.wasm` shares **100% identical slot IDs** on US and JP (`bhvTTCPendulum slot=11`, `bhvHmcElevatorPlatform slot=109`, `bhvKingBobomb slot=113`, `bhvGhostHuntBigBoo slot=80`, `bhvWdwExpressElevatorPlatform slot=67`, `bhvPyramidElevator slot=19`, `bhvPlatformOnTrack slots=118/121` & `bhvSwingPlatform slot=103` & `bhvChuckya slot=62` in RR, `bhvRotatingPlatform slot=73` in WF, `bhvSeesawPlatform slot=85` in BitS, `slot=89` in BitDW, `slot=73` in BitFS, `bhvActivatedBackAndForthPlatform slot=75` in BitFS).

---

## 5. Top 15 Validated High-ROI `Inverse::` Additions for `star120_jp.json`

Guided by Codex Astra's guardrail (**"validated JP opportunities, not blind US parity"**), every candidate below is (a) tied directly to a live-measured JP slack visit or proven JP WR mechanic, (b) verified on `jp_v136` via live JP WASM for exact slot, coordinates, and Mario interaction, (c) pre-fixed for every US bug found in Section 3, and (d) strictly scoped with zero lens bloat (`grid_log2: 0`, `sectors: 0`):

| Rank | Target JP Visit / Slack | Parent Lens in `star120_jp.json` | `Inverse::` Kind | Exact JP-Verified Target & Params | `w` | Live `jp_v136` Proof & ROI |
|---:|---|---|---|---|---:|---|
| **1** | **`V093–V097 TTC`** (`ttc_speed=2`) | `Course_TTC` *(exists)* | `Inverse::DynGeo` | `{"kind":"PedroLaunch","slot":11}` | `3.0` | `bhvTTCPendulum slot=11` (`board=35f`), PEDRO `[504.9,-4407.0,-721.0]`, `fv=-630.5` across all 5 random TTC visits; `lineage_top=14` on US! |
| **2** | **`V094–V097 TTC`** (fast-draw) | `TTCPendulumOpening` *(new `TTCPendulumAccel` under `Course_TTC`, `slot:11, max_dist:1200, max_coins:0`)* | `Inverse::RngSteer` | `{"kind":"TtcFastDraw","slot":11}` | `4.0` | Unlocks `117f` / `109f` fast-draw pendulum cycles on JP TTC (`10/69` met on US). |
| **3** | **`V094–V097 TTC`** (hub 0f dial) | `PreTTCSingleStarRng` *(new `RngLens` under `Upstairs_103to117`, `center:[-359,2611,7282], r:450, min_stars:114, max_stars:117`)* | `Inverse::RngSteer` | `{"kind":"RuntimeRng"}` (+ `GoTo Painting course:14` `w=3.0`) | `4.0` | Mirrors `PreTTCPaintingRng` coords for single-star TTC hub fast-draw RNG dialing. |
| **4** | **`V071 THI:100c+S3`** (**#1 `-64f` JP WR closer!**) | `THIBljSites` *(exists under `Course_THI_Huge`)* | `Inverse::SpeedBuild` | `{"kind":"Box","min":[-2650,-560,4520],"max":[-2220,-400,4880]}`, `min_speed: 180` | `3.0` | **Exact live overhang BLJ pin** `[-2405.8,-511.0,4725.9]→[-2468.2,-511.0,4707.9]` (`fv=-57.7→-386.3` in 10f!) — fixes US `#49` & unlocks the `t_flag <= 298` Koopa quantum cliff! |
| **5** | **`V023 BBH:S1`** (non-CCM slack) | `BBHGhostHuntBigBooFlight` *(exists, `star:[5,0], max_dist:1500`)* | `Inverse::EnemyLure` | `{"kind":"EnemyPose","behavior":"bhvGhostHuntBigBoo","pos":[1469,216,799],"yaw":32768,"frames":6}` | `2.5` | `slot=80`, `min_d=52.6u` on JP (`0.8u` pose accuracy), zero bloat (`silent_when_absent: true`). |
| **6** | **`V023 BBH:S1`** (2F stair BLJ) | `BBHStairBljZone` *(new `Lens` under `Course_BBH`, `center:[-151,250,102], r:500, grid_log2:0`)* | `Inverse::Wallclip` | `{"kind":"Slab","center":[-101,150,102],"normal":[1,0,0],"half_extents":[180,200,1]}` | `2.0` | **Recalibrated from US `#20`!** Covers real `y=0` stair BLJ clip (`[-151,0,204]→[1863,0,273]`, `fv=-454.3`, `blj_f=104`). |
| **7** | **`V048 LLL:100c`** (`+18f` playable Area 1 slack) & LLL Bullies | `LLLBullies` *(exists, `BullyPushOff max_dist:1100`)* | `Inverse::EnemyLure` | (a) `EnemyPose bhvSmallBully [4199,307,-5476] yaw=32768 f=6` + (b) `EnemyPose bhvBigBully [0,307,-4500] yaw=32768 f=8` | `2.0` ea | Scopes BOTH Bully poses inside `LLLBullies` (fixing US `#31` global leak); JP slots `{67,68}` & `{122,123,124}` verified (`1.2u`). |
| **8** | **`V019 BoB:100c` / `BoB:S1`** (`+9f` playable slack) | `BoBKingBobomb` *(exists, `BossHit max_dist:1400`)* | `Inverse::EnemyLure` | `{"kind":"Contact","slot":113,"behavior":"bhvKingBobomb","mode":"Throw","pos":[1310,4293,-5250]}` | `2.5` | Live-verified on JP (`slot=113`, **`held=53f`**, `min_d=37.9u`). |
| **9** | **`BoB`** (Chain Chomp gate Bomb-Clip) | `BoBBombClipGate` *(new `Lens` under `Course_BoB`, `center:[2016,1408,520], r:500, grid_log2:0`)* | `Inverse::PusherClip` | `{"kind":"Slab","center":[2015.6,1408,519.8],"normal":[-0.8433,0,-0.5374],"half_extents":[180,170,1]}` | `2.0` | **Fixes BOTH US `#17` bugs** (correct gate lens + flipped normal); `bhvBobomb slot=63` **`held=68f`** on JP! |
| **10** | **`V037 HMC:100c`** (`+11f` playable slack) | `HMCElevatorNear` *(exists, `Near r:1100`)* | `Inverse::DynGeo` | `{"kind":"Contact","slot":109,"behavior":"bhvHmcElevatorPlatform","mode":"Board","pos":[-3533,-1841,-7040]}` | `2.5` | Single most-boarded object in JP 120★ WR (**`board=339f`**, `slot=109`). |
| **11** | **`V014 WF:100c` / `WF:S5`** (Cannonless + top) | `Course_WF` + `WFRotatingPlatNear` *(new `Near(bhvRotatingPlatform, r:1100)`)* | `Inverse::Wallclip` + `Inverse::DynGeo` | (a) `Slab [3172.6,997.4,3893.4] n=[-0.7071,0,-0.7071]` + (b) `Contact slot=73 bhvRotatingPlatform Board [2688,3584,-895]` | `2.0` ea | Fixes US `#9` inverted Cannonless normal & scopes `slot=73` (**`board=40f`** on JP). |
| **12** | **`V086–V091 RR`** (carpet BLJ + track/swing) | `RRCarpetStart` *(exists)* + `RRCarpetNear` *(exists, `r:900`)* | `Inverse::DynGeo` + `Inverse::SpeedBuild` | `RRCarpetStart`: `Contact(slot=121, Board)` + `SpeedBuild([4090,-1953,1984]..[4330,-1713,2224], min=60)`; `RRCarpetNear`: `Contact(slot=118, Board)` + `Contact(slot=103, Board)` | `2.0` ea | All 4 live-verified on JP (**`board=39f / 103f / 69f`**, carpet BLJ `fv=-195.3`!). |
| **13** | **`V086 RR:100c`** (Cruiser Chuckya — **NEW, NOT in US!**) | `RRCruiser` *(exists, `PhaseLens r:700`)* | `Inverse::EnemyLure` | `{"kind":"Contact","slot":62,"behavior":"bhvChuckya","mode":"Throw","pos":[5284,3819,3964]}` | `2.0` | **Brand-new JP-mined opportunity!** Mario holds **`bhvChuckya slot=62` for `50f`** right at `[5284,3819,3964]` (`min_d=68.6u`, `f=114,996`). |
| **14** | **`V078 SL:100c`** & **`V084 WDW:100c`** | `SLMeadowRed6Exit` *(new `SLMeadowRed6Exit`)* + `WDWExpressNear` *(new `Near r:1100`)* | `Inverse::SpeedBuild` + `Inverse::DynGeo` | (a) `SpeedBuild [3223,1160,-5124]..[3463,1400,-4884] min=62` + (b) `Contact slot=67 bhvWdwExpressElevatorPlatform Board [1024,3277,-2112]` | `2.0` ea | Both live-verified (`SL` shell exit `both=3f`; `WDW` elevator **`board=120f`**). Zero Spindrift/HeaveHo spam! |
| **15** | **`V099 BitS+B3` & `TTC` Star Grabs** | `BitSSeesaw85Near` *(new `Near r:1200`)* + `Course_TTC` + `BitSPipe` *(exists)* | `Inverse::DynGeo` + `Inverse::Arc`/`Wallkick` | (a) `SeesawPitch slot=85 pitch=2048` (`[-306,-4300,0]`) + (b) `Course_TTC`: `Arc(ActiveStar)` + `Wallkick(ActiveStar)` + (c) `BitSPipe`: `Arc(Box [171,6472,-6210]..[531,6832,-5850])` | `2.0` ea | Fixes US `#86` wrong seesaw (`slot=85` **`board=35f`** vs dead `86`), ports TTC's proven horizon-gated `Arc` (`9/129` met) & scopes BitS pipe `Arc` cleanly! |

*(Bonus #16 for `SSL_Pyramid` & `Upstairs_118to120`: `SSLPyramidElevNear` → `Contact slot=19 bhvPyramidElevator Board [0,4856,256]` (`board=118f` on JP) + recalibrated `Phase4EndlessStairsBLJ` `SpeedBuild [-420,3280,850]..[-180,4050,2400], min_speed=100` (`fv=-672.8` on JP)!)*

---

## 6. Reproducibility

```bash
cd /tmp/squad_wt/wt-neon-120star-inv-audit/venturi
/workspaces/sm64-combined/sm64-binds/python/.venv/bin/python \
  tools/audit_120star_inverse_instances.py
```

Runs full Frame-0 WASM verification on both `us_v135` (`128,778f → 120★`, ~31s) and `jp_v136` (`129,176f → 120★`, ~21s) with zero RAM edits and emits the exact 90-US + 12-JP verdict tables above.
