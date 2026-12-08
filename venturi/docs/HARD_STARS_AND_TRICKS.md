# Hardest 120-Star Visits, Tricks, RNG Restitching & Verified Battle-Test Catalog

> **See also:** [SUB7310M_AUDIT_NOTES.md](SUB7310M_AUDIT_NOTES.md) for the live WASM + SM64 C-decomp audit of sub-`7310M` double-digit candidates (`RR:S2` Carpet BLJ `PU (-2,0)`, `DDD:S6` 52f north-wall pin, `TTM:100c` `obj[60]` Bob-omb slot-teleport, `BoB:S6`/`TTM:S2` delayed death-warps, `17f` ledge grabs, and `camera.c` `CAM_MOVE_ZOOMED_OUT` cross-camera parity) and their corresponding Lenses/Directives/Atlas entries.

Empirical audit of `tasvideos-7310M-120star.m64` (`128,808f`, `109` visits, `120` stars + Bowser 3 Grand Star Ending), `tools/jp_port/sync_report.json` (`75/109` Stage 1+2 pass, `34` repair bundles), `STAR120-AUDIT.md`, and live SM64 WASM battle-tests across `venturi`, `scattershot`, and `obrrt-objectives` (`tools/tas120_explore/battletest_harness.py`, `32` scenarios, `374/374` Rust unit tests green).

---

## 1. Battle-Test Verification Scoreboard (Route-Free `--mode explore` Capability)

All battle-tests below ran isolated from exact `7310M` entry prefixes (`--mode explore`, zero in-course route inputs, `RAYON_NUM_THREADS=4`, `1.0–2.0 min` bounded runs per scenario) via `tools/tas120_explore/battletest_harness.py`.

### 1.1 Hardest Bosses, Death-Exits, Hub/Clock-Hand, Cap & Endgame Tricks

| Scenario | Visit | Trick / Mechanic | Status | Best / Key Telemetry | Root Fix Verified |
|---|---|---|---|---|---|
| `v017_bob_s6_death` | V017 | BoB S6 Chain Chomp / Gate Clip + Death-Exit | **PASS** | `20/20@6.1`, `best=23574` (`Post::Pound 30/149`, `BljRun 1/1`) | `OBRRT_GEO=1` + `Bobomb::GateClip` 8x + noise suppression |
| `v018_bob_s1_kbb` | V018 | BoB S1 King Bob-omb Boss | **PASS** | `21/21@6.1`, `best=24557` (`Boss::GrabRelease 133/148`, `Boss::Hit 76/204`) | `OBRRT_GEO=1` + mountain `+Y` progress |
| `v037_bowser2` | V037 | Bowser 2 Boss -> Key 2 (`SAVE_FLAG_HAVE_KEY_2`) | **PASS** | `41/41@6.3`, `best=52742` (`d=+436f`, `GrabTail 71/102`, `ThrowAtBomb 142/196`) | `bosses.rs` `SAVE_FLAG_HAVE_KEY_2` (`0x20`) |
| `v038_mips1` | V038 | Castle Basement 30★ Door -> MIPS 1 Catch | **PASS** | `42@6.3`, `best=54297` (`StarDoor::Enter 874/936`, `Mips::Catch 177/219`) | `OBRRT_GEO=1` + keep `StarDoor::Enter` + `key_save_mask=0x1F10FFCE` |
| `v040_cotmc` | V040 | CotMC Metal Cap Switch Skip + Cap Refresh + 8r | **PASS** | `44/44`, `best=55522` (`RedCoin::Next 466/592`, `Star::Collect 51/51`) | `breakable.rs` cap `!` box wait-until-worn (`0/173` -> `51/51`!) |
| `v043_hmc_s3_death` | V043 | HMC S3 Metal-Head Grate Switch + Death-Exit | **PASS** | `48/48@6.3`, `best=59755` (`Star::Collect 38/162`, `ReachStar 30/131`) | `star.rs` HMC S3 `bhvFloorSwitchGrills` guard + `HMCPurpleSwitch` |
| `v044_hmc_s4_death` | V044 | HMC S4 Toxic Maze + Death-Exit | **PASS** | `49/49@6.3`, `best=60479` (`Star::Collect 44/217`, `ReachStar 25/175`) | `OBRRT_GEO=1` + `HMCPurpleSwitch` |
| `v045_hmc_s5_death` | V045 | HMC S5 Emergency Exit + Death-Exit | **PASS** | `50/50@6.3`, `best=61250` (`Star::Collect 129/444`, `ReachStar 72/285`) | `OBRRT_GEO=1` + `#19` `sub_prog` |
| `v046_hmc_s6_death` | V046 | HMC S6 Rolling Rocks + Death-Exit | **PASS** | `51/51@6.3` (`Star::Collect 265/375`, `ReachStar 19/28`) | Baseline + `fastexit` death-exit unblock |
| `v047_mips2` | V047 | Castle Basement MIPS 2 (`>=50*`) | **PASS** | `52/52@6.3`, `best=62459` (`d=+321f`, `Mips::Catch 106/234`) | `MipsCatch` handles `COLLECTED_MIPS_STAR_2` |
| `v059_ssl_eyerok` + `_arena` | V059 | SSL S4: 4 Pillars -> `TopHole` -> `WarpFloor` -> Eyerok | **PASS** | Full visit reached `8.3` (`TopHole 7/373`, `WarpFloor 26/591`); Arena **PASS** `66/66@6.3`, `best=76435` (`Eyerok::PunchEye 1037/1410`, `Star::Collect 94/94`) | `pyramid.rs` `!has_star(8,3)` + `archive.rs` `ObjectCount`/`Eyerok` `sub_prog` + `bosses.rs` `EyerokWake` gate (`0/247` -> `1037/1410`!) |
| `v069_ttm_s2_death` | V069 | TTM S2 Ukiki Hold + Wind Pit Death-Exit | **PASS** | `76/76@6.2`, `best=87544` (`d=+223f`, `SURFACE_VERTICAL_WIND` doom) | `Course_TTM` `+Y` progress + `fastexit.rs` vertical wind |
| `v080_thi_wiggler` + `_cave` | V080 | THI S6: Tiny Drain -> Huge Hole -> Cave Wiggler | **PASS** | Full visit reached `13.3` (`WarpHole 222/476`, `WIGGLER_SHRINK` `45` cells); Cave **PASS** `89/89@6.2`, `best=100855` (`d=+230f`, `Wiggler::Stomp 1498/1502`, `Star::Collect 874/874`) | `THIDrain` lens + `WigglerStomp` preserves `WIGGLER_SHRINK`/`hp=1` + `archive.rs` boss `sub_prog` (`0` -> `874/874`!) |
| `v100_ttc_clock_entry` | V100 | Upstairs `6.2` -> `ClockHand` + `TtcClock::EnterAt` -> TTC | **PASS** | `zone:14.1`, `best=119852` (`TtcClock::EnterAt 408/441` = `93%`) | `ClockHand` lens + `TtcClock::EnterAt` |
| `v108_bowser3_ending` | V108 | Bowser 3 (`120*`) -> 3 Bomb Throws -> Grand Star -> Ending | **PASS** | `120/120`, `Ending` (`16.1`) reached (`GrabTail 6/7`, `ThrowAtBomb 249/349`, `GrandStar 803/1691`) | Post-`DIALOG_093` entry + `stars:120@16.1` goal |
| `v036_bitfs` | V036 | BitFS 8 Red Coins + Pipe (`bitfs` spline) | **7/8 Reds** | `RedCoin::Next 341/971`, `Mission::BowserCourse 419/1082`, `7/8` reds in 60–120s | `Bowser2` suppressed `<41*` + spline progress; needs longer horizon for 8th red |
| `v009_totwc` | V009 | TotWC Wing Cap Switch Skip + 8 Wing Reds | **Switch + 6/8r** | `CapSwitch::CutsceneSkip 711/737 (96.5%)`, `WingRed::Next 41/593`, `6/8` reds in 120s | `OBRRT_FLY=1` + `WingRed::Next`; last 2 reds need altitude recovery / longer run |
| `v106_wmotr` | V106 | WMotR Wing Cap Box + Sky Flight + Cannon + 8r | **Cap + 4/8r** | `Object::Break 2/4` -> `2,276` Wing Cap cells -> `WingRed::Next 126/897`, `Npc::Talk 38/59`, `Cannon::Enter 14/34`, `4/8` reds | `breakable.rs` fix + `OBRRT_FLY=1` + `wmotr_high` cannon target + `WingRed` high-Y preference |
| `v029_vcutm_sblj` | V029 | VCutM Exit SBLJ (`-1.1M`) -> `L16` PU -> Undrained Moat Door -> `6.3` | **Diagnosed** | Reached `16.1` & moat door `(3350,-511,-2850)` normally, blocked by undrained water (`Door::Enter 0/806`) | Requires conserved `-1.1M` SBLJ PU across `L18 -> L16` (see §3.1) |

### 1.2 100-Coin & Strict 100c-First Paired Companion-Star Verification (`@coin100-runner` + Batch 8)

All **15/15** 100-coin visits in `7310M` collect `100c` (`star_idx=6`, `NO_EXIT`) **FIRST** and a paired companion star **SECOND** in the same visit (9/15 Red Coin stars, 6/15 other stars). Verified via `tools/coin100_verify.py` and `battletest_harness.py` with `Stage.require_100c_first: true` and 3-phase `DirectiveRule` (`has_100c`, `min_coins`, `max_coins`) wired across all 6 `coin100_*.json` atlases and all 27 coin-tracking Stages in `star120_jp.json`:

| Course (Visit / Pair) | Known-Route (`--mode speedup`, scoped) | Route-Free (`--mode explore`, zero in-course inputs) | Key Findings / Remaining Route-Free Frontier |
|---|---|---|---|
| **WF** (`V14`, `100c -> S4`) | **PASS EXACT** (`19,995f`, `100C_FIRST=True`) | **PASS 2-STAR (`100C_FIRST=True`)** (`26,043f` v9 in 41s: `100c` FIRST -> `S6` cannonless grounded `0f` fall SECOND -> Lobby `17*`; v8 `100c + 6/8r`) | Full Route-Free 2-star + Hub Exit verified (`Star::Collect` jumped `1/19 -> 18/42` after `#38` lower-hitbox cylinder + `Busy=6->5` settle!) |
| **BBH** (`V27`, `100c -> S2`) | **PASS EXACT** (`37,558f`, `100c` **-56f** at `37,262f`, `100C_FIRST=True`) | **57c** (`12/14` Boos cleared; `require_100c_first` blocks early S2 exit) | `20hb` Blue Switch & 2F Boos sit behind closed `bhvDoor`s (`BlueCoinSwitch::Press 0/102`) |
| **SSL** (`V57`, `100c -> S6`) | **PASS EXACT** (`73,557f`, archive `105c`, `100C_FIRST=True`) | **84c** (P6 fixed! Wing Cap + `53c` A1 + Pyramid `SSLBlueSwitch`) | Needs `>=57c` in A1 before 1-way Pyramid A2; `RedCoin::Next` skips already-owned S5 reds (`+14c`) |
| **JRB** (`V62`, `100c -> S4`, `+4c` slack) | **PASS EXACT** (`80,004f`, `100C_FIRST=True`) | **PASS 2-STAR (`100C_FIRST=True`)** (`86,140f` v5: `100c` FIRST -> `S6` SECOND -> Lobby `69*`; v4 `94c + 8r`) | Full Route-Free 2-star + Hub Exit verified on SM64's tightest coin-slack course (`30hb` switch + Metal Cap) |
| **SL** (`V81`, `100c -> S5`) | **PASS EXACT** (`102,381f`, archive `102c`, `100C_FIRST=True`) | **63c** (`SLMoneybagDupeLens` triggered; `60c` in 90s Batch 8) | Needs Rapid Moneybag Duplication oscillation or Igloo A2 (`+38c`) without Act Select `area=2` sink |
| **TTC** (`V101`, `100c -> S6`, `ttc_spd=2`) | **PASS EXACT** (`121,777f`, `ttc_spd=[2]`, `100c` **-3f** at `121,544f`, `100C_FIRST=True`) | **30c + 8/8 reds** (Batch 8: `19c + 4r` in 90s) | `BlueCoinSwitch::Press 0/81` over `TTC_SPEED_RANDOM` moving cogs (see §2) |
| **DDD** (`V30`, `100c -> S3`, `+6c` slack) | Reference (`2,757f`, `30hb` switch + A2 poles) | **37c** in 90s (`Coins::ClusterTour 29/85`) | Multi-area A1->A2 underwater + mandatory `30hb` Blue Switch |

---

## 2. Empirical Sensitivity Audit: RNG-Over-Time Restitching & TTC `TTC_SPEED_RANDOM`

Replaying `7310M` with a tiny `d ∈ {1, 2, 3, 5, 10}` frame idle wait at the **first controllable frame inside the course** (`tools/tas120_explore/test_rng_restitch.py`) + `@coin100-runner`'s checkpoint diagnostic (`tools/coin100_ttc_diag.py`):

| Visit | Course | Exp Stars | `ttc_spd` | `d=0` | `d=1f` | `d=2f` | `d=3f` | `d=5f` | `d=10f` | Root Failure Class |
|---|---|---:|---:|---|---|---|---|---|---|---|
| **V002** | CCM 100c+S3 | 2★ | 0 | 2★ / 100c | 0★ / 1c | 0★ / 1c | 0★ / 0c | 0★ / 0c | 0★ / 0c | Baby penguin RNG + Slide warp alignment |
| **V014** | WF 100c+S4 | 2★ | 0 | 2★ / 100c | 0★ / 0c | 0★ / 0c | 0★ / 0c | 0★ / 0c | 0★ / 0c | Rotating plank / Piranha / `DIALOG_013` shift |
| **V019** | BoB 100c+S2 | 2★ | 0 | 2★ / 100c | 0★ / 5c | 0★ / 7c | 0★ / 7c | 0★ / 5c | 0★ / 5c | Early BLJ + Wing Cap + Cannon + sky rings |
| **V027** | BBH 100c+S2 | 2★ | 0 | 2★ / 100c | 0★ / 100c | 0★ / 100c | 0★ / 100c | 0★ / 100c | 0★ / 26c | Boo flight RNG + `DIALOG_013` / star dance shift |
| **V030** | DDD 100c+S3 | 2★ | 0 | 2★ / 100c | 0★ / 17c | 0★ / 16c | 0★ / 20c | 0★ / 9c | 0★ / 9c | Sub / A1→A2 instant warp + `+6c` ultra-tight slack |
| **V041** | HMC 100c+S2 | 2★ | 0 | 2★ / 100c | 0★ / 100c | 0★ / 100c | 0★ / 90c | 0★ / 100c | 0★ / 88c | Elevator/switch phase + late companion star grab |
| **V053** | LLL 100c+S5 | 2★ | 0 | 2★ / 100c | 0★ / 77c | 0★ / 84c | 0★ / 92c | 0★ / 75c | 0★ / 29c | Shell-ride / lava-hop / Volcano warp alignment |
| **V057** | SSL 100c+S6 | 2★ | 0 | 2★ / 100c | 0★ / 0c | 0★ / 0c | 0★ / 0c | 0★ / 0c | 0★ / 0c | Wing flight Pokeys + held object + A1→A2 pyramid |
| **V062** | JRB 100c+S4 | 2★ | 0 | 2★ / 100c | 0★ / 0c | 0★ / 0c | 0★ / 0c | 0★ / 0c | 0★ / 2c | Metal Cap BLJ + `30hb` switch + `+4c` tightest slack |
| **V070** | TTM 100c+S3 | 2★ | 0 | 2★ / 100c | 0★ / 0c | 0★ / 0c | 0★ / 0c | 0★ / 0c | 0★ / 1c | 4-area slide + Bob-omb delayed-grab star clone |
| **V077** | THI 100c+S3 | 2★ | 0 | 2★ / 100c | 0★ / 0c | 0★ / 0c | 0★ / 0c | 0★ / 0c | 0★ / 15c | 3-area pipe warps + Big Goombas/Piranhas |
| **V081** | SL 100c+S5 | 2★ | 0 | 2★ / 100c | 0★ / 18c | 0★ / 28c | 0★ / 17c | 0★ / 28c | 0★ / 1c | **Rapid Moneybag Duplication** (`1/50` RNG home-shift) |
| **V091** | WDW 100c+S5 | 2★ | 0 | 2★ / 100c | 0★ / 0c | 0★ / 0c | 0★ / 0c | 0★ / 0c | 0★ / 1c | PU/OOB BLJ (`fv=-2.6M`) -> Downtown warp |
| **V094** | RR 100c+S6 | 2★ | 0 | 2★ / 100c | 0★ / 8c | 0★ / 8c | 0★ / 8c | 0★ / 8c | 0★ / 8c | Carpet `oTimer` phase + Cruiser held obj + PU BLJ |
| **V100** | TTC S3 | 1★ | **1** | 1★ / 0c | **1★ / 0c** | **1★ / 0c** | **1★ / 0c** | **1★ / 0c** | **1★ / 0c** | `TTC_SPEED_FAST` (fixed pit drop, `entry_rng=0x3270`) — 5/5 resilient |
| **V101** | **TTC 100c+S6** | 2★ | **2** | 2★ / 100c | **0★ / 0c** | 0★ / 0c | 0★ / 0c | 0★ / 0c | 0★ / 0c | **`TTC_SPEED_RANDOM`: 1,189 RNG ticks in 1,388 ctrl frames!** |
| **V102–105** | TTC S4/S1/S2/S5 | 1★ | **2** | 1★ / 0c | **0★ / 0c** | 0★ / 0c | 0★ / 0c | 0★ / 0c | 0★ / 0c | `TTC_SPEED_RANDOM`: spawn cog angle desyncs at `rel=115`! |

### TTC `TTC_SPEED_RANDOM` (`V101–V105`) Deep Diagnostic (for `@jp120-pace` & `venturi`)
- **Exact entry RNGs in `7310M`**: `V100` (`ttc_spd=1`, `0x3270`), `V101` (`ttc_spd=2`, `0x7316` -> `0x96af` at `first_ctrl=120389`, `rel=83`), `V102` (`0x953f`), `V103` (`0xea26`), `V104` (`0x9907`), `V105` (`0x5a07`).
- **Why micro-waits cannot restitch `TTC_SPEED_RANDOM`**: `V101` executes **`1,189` `gRandomSeed16` ticks across `1,388` controllable frames**. Any `d ∈ {1, 2, 3, 5}f` shift at *any* checkpoint (`first_ctrl`, `post_blj_top`, `mid_blue_sw`, or even `late_reds` at `97c`) loses **both** stars (`0/4` survival): moving cogs/treadmills/spinners integrate different random angular velocities every tick.
- **What works**:
  1. For `jp120-pace`: either align `gRandomSeed16` via a 1–3f hub wait prior to TTC entry so the spawn cog `(761, -4525, -856)` angle matches at `rel=115`, or re-optimize the first `120..180f` landing onto the BLJ step `(505, -4407, -721)` in `jp_visit_opt`.
  2. For `venturi` speedup: GA repair bridges onto **static ledges** survive (never try to replay onto mid-air moving cogs after a time shift); post-100c `-3f` (`TTC`) / `-56f` (`BBH`) improvements must align with the Bob-omb star-clone drop (`rel=1104..1240`) / Big Boo intangibility phase.

---

## 3. Complete `7310M` Hardest Tricks & Exact Coordinate Reference

### 3.1 Critical Multi-Mechanic / Engine-Frontier Tricks
1. **V029 VCutM SBLJ -> Castle Grounds PU -> Undrained Basement Moat Door (`39238..39817`)** — *Verified live in WASM!*
   - **Exact 2-level sequence** (does **NOT** warp directly `L18 -> L6 A3`!):
     - `rel=240..364` (`L18 A1`): BLJ in VCutM SE corner `(1191, -1567, -6296) -> (1288, -824, -6503)` builds `fv = -1,112,360` -> PU `(787840, -774, 780049)` -> falls into VCutM water -> exits to **Castle Grounds `L16 A1`** at `rel=387` `(-3799, -1201, -5804)` with speed conserved across the warp!
     - `rel=477..512` (`L16 A1`): Swims to moat bank `(-5115, -185, -6042)` -> `ACT_WATER_JUMP` (`0x300024e1`) restores `fv = -1,109,068` -> 2-hop PU `(265384, -70, 263734)` -> `(68078, -511, 195520)` -> lands at `(3240, -511, -2945)` in `ACT_DECELERATING` (`0x400044a`) -> triggers 1-frame `ACT_PULLING_DOOR` (`0x1321`) on the **undrained** (`sf=0x0b`) Basement Moat Door `(3229, -510, -2994)` -> arrives in **Basement `L6 A3`** at `rel=579` `(8185, -1586, -511)`!
   - **Why normal `Door::Enter` fails `0/806`**: without `SAVE_FLAG_MOAT_DRAINED` (`0x0200`) or `-1.1M` PU speed storage, Mario is swimming underwater at `(3350, -511, -2850)` and cannot open the door.
   - **Action for `@jp120-pace`**: `029_VCutM_snostar.json` must preserve `-1.1M` speed into `L16` and run through `rel=579` (`L6 A3`) rather than stopping at `L18` exit.
2. **V101 TTC 100c + S6 (`dur=1471f`, `TTC_SPEED_RANDOM=2`)**: Step BLJ `(505, -4407, -721)` (`fv=-631`) -> vertical climb -> `35hb` Blue Switch -> 8 reds -> **Bob-omb Delayed-Grab Star Clone** (`held=180f`, `rel=1104..1240`).
3. **V081 SL 100c + S5 (`dur=1413f`, Rapid Moneybag Duplication)**: Skips Igloo A2 completely! Shell + Rapid Moneybag Duplication around `(-2553, 1154, -3882)` (`800u` wake / `100u` home, `1/50` RNG home-shift, `2 -> 58` Moneybags in `90f`, `+80c` in `150f`).
4. **Death-Exit Stars (7 visits: `V017 BoB S6`, `V043–V046 HMC S3–S6`, `V047 MIPS2`, `V069 TTM S2`)**:
   - `V017 BoB S6`: Bob-omb Gate Clip OOB `[1550, 1150, 500]` (`48f` `WARP_OP_DEATH`).
   - `V043–V046 HMC S3–S6`: All four PU-BLJ from **`(-4553, -4853, 3947)`** (`fv = -1.57M..-4.30M`) across the HMC pit death-plane (`20f` `WARP_OP_WARP_FLOOR`).
   - `V069 TTM S2`: Ukiki (`held=153f`) + `SURFACE_VERTICAL_WIND` pit `[2545, -4000, 890]` (`20f` doom) -> cage star `[2535, -1157, 1184]`.
5. **V070 TTM 100c + S3 (`dur=2594f`)**: 4-area slide (`A1:36 -> A2:47 -> A3:84 -> A4:97 -> A1:100`) + Bob-omb delayed-grab star clone (`held=234f`) at slide exit `[-1597, -1696, -2658]`.

### 3.2 Exact Hyperspeed / BLJ `Lens` Coordinates Across All 109 Visits (`|fv| > 500`)
- **HMC S3–S6 PU BLJ** (`V043–V046`, `1.57M–4.30M`): `(-4553, -4853, 3947)`
- **JRB Metal-Cap Slope BLJ** (`V061–V064, V066`, `1,856`): `(-5119, 951, 1239)`
- **TTC Step BLJ** (`V101–V105`, `630`): `(505, -4407, -721)`
- **WDW PU BLJ** (`V090, V091`, `2.62M–3.69M`): `(-517, 907, 1486)` (S6) & `(1330, 1488, -1297)` (100c+S5)
- **RR PU BLJ** (`V094, V095`, `0.99M–1.01M`): `(4211, -1833, 2086)` & `(-1306, 1928, -16)`
- **Upstairs Stairs BLJ** (`V074, V093`, `826–2,767`): `(-300, 1357, 2005)`
- **VCutM SE Corner SBLJ** (`V029`, `1.11M`): `(1191, -1567, -6296) -> (1288, -824, -6503)`
- **All 7 Flying Visits** (`OBRRT_FLY=1`): `V009 TotWC` (`565f`), `V019 BoB 100c` (`671f`), `V021 BoB 8r` (`251f`), `V022 BoB S5` (`300f`), `V055 SSL 8r` (`215f`), `V057 SSL 100c` (`500f`), `V106 WMotR` (`754f`).

---

## 4. Verified Engine, Lens, Directive & Atlas Changes Landed

Every bug below was empirically caught by battle-tests / peer runs, implemented by `@venturi-engine`, unit-tested (`378/378` green), and re-verified live in WASM:

1. **Geodesic & Flight Defaults (`engine/src/run.rs`)**: Added `OBRRT_GEO=1`, `OBRRT_GEO_STEER=1`, `OBRRT_FLY=1` to `atlas_search` defaults — immediately unlocked `v017`, `v018` (`Boss::GrabRelease 133/148`), `v038` (`Mips::Catch 177/219`), `v043–v045`, `v059`, `v080`, `v106`.
2. **Cap `!` Box Wait-Until-Worn (`objectives/src/breakable.rs`)**: Fixed archive domination bug where breaking a Wing/Metal/Vanish Cap `!` box returned `Eta::Done` at `o.action >= 5` *before* Mario wore the cap (`CapState=0` discarded by pre-break cell). Now steers to spawned cap and finishes only on `(s.mario_flags & cap_flag) != 0` (`v040_cotmc` `Star::Collect`: `0/173` -> **`51/51` PASS**; `v106_wmotr` Wing Cap cells: `0` -> **`2,276`**).
3. **Boss Dying-Cutscene Preservation & Countdown `sub_prog` (`scattershot/src/objectives/bosses.rs`, `engine/src/archive.rs`)**:
   - `WigglerStomp` preserves `WIGGLER_SHRINK` / `hp==1` as `(0, 1), (1, 2)` until star spawn (`v080_thi_wiggler_cave`: `0` -> **`Star::Collect 874/874` PASS**!).
   - `EyerokPunchEye` keys `total_hp` across both `bhvEyerokHand`s + preserves `EYEROK_HAND_DIE`, plus `EyerokPunchEye` is gated on `!bhvEyerokBoss.action < 3` and `EyerokWake` bumped `5.0 -> 25.0` (`v059_ssl_eyerok_arena`: `Eyerok::PunchEye` `0/247` -> **`1,037/1,410`**, `Star::Collect 94/94` **PASS**!).
   - `WhompKingPound` & `BigBooHit` preserve dying states (`WHOMP_DIE`, `BIG_BOO_DEAD`).
   - `archive.rs` adds `(max_count - count) * 10` `sub_prog` for `ObjectCount` (`SSLPillars`, `BBHBoos`, `THIPiranhas`, `WDWBoxes`) and `(max_hp - hp) * 10` for non-Bowser bosses.
4. **SSL `Pyramid::TopHole` & WMotR Wing/Cannon (`pyramid.rs`, `warps/table.rs`, `coins.rs`)**:
   - `Pyramid::TopHole` now checks `!has_star(8, 3)` (Eyerok S4) in addition to `!has_star(8, 5)` (S6), unblocking `7310M`'s S6-before-S4 order (`TopHole 7/373` -> `WarpFloor 26/591` -> `8.3`).
   - Added `("wmotr_high", [-2700, 4800, -4400], (23, 0))` to `CANNON_TARGETS`, high-Y coin preference in `WingRed::target_coin` for `LEVEL_WMOTR`, and wing-cap guard on `RedCoin::Chain2` in `LEVEL_WMOTR`/`LEVEL_TOTWC`.
5. **HMC S3 Grate Guard & Missing Atlas Lenses/Door Bits (`star.rs`, `ga.rs`, `star120_jp.json`)**:
   - `star_blocked` guards HMC S3 `(6, 2)` while underwater `bhvFloorSwitchGrills` is unpressed (`v043_hmc_s3_death` `0/158` -> **`38/162` PASS**!).
   - Added `HMCPurpleSwitch`, `THIDrain`, `Bobomb::GateClip` (`8x`), `Cap::Collect`/`Fly::Start` (`4.5x`), and updated `star120_jp.json` `key_save_mask` from `520094478` (`0x1F00030E`) -> **`521207758` (`0x1F10FFCE`)** to include all `SAVE_FLAG_UNLOCKED_*` door bits (from `@star16-runner` catch!).
6. **100-Coin Route-Free Chaining & Strict 100c-First Ordering (`coin_clusters.rs`, `ga.rs`, `archive.rs`, `coins.rs`, `progress.rs`, `search.rs`, `star120_jp.json`)**:
   - Fixed `P6` Act Select fade-in `is_coin_feasible` pruning (`transition != 0` guard).
   - Fixed `ga.rs` `stay_in_lane` + `c.coins >= cell.coins` snap bug, `archive.rs` 5c Pareto lane `coins_bonus` (`0..120`), and `Coins::ClusterTour::eta` cluster-switch penalty.
   - Added `DirectiveRule` (`has_100c`, `min_coins`, `max_coins`) + `Stage.require_100c_first: true` across all 27 coin-tracking Stages in `star120_jp.json` and all 6 `coin100_*.json` atlases.
7. **Optimal No-Bounce / Lower-Hitbox Cylinder Star Grabs & `Coins::Spawn100NearStar` (`objectives/src/star.rs`, `coins.rs`, `scattershot/src/objectives/busy.rs`, `engine/src/search.rs`, `star120_jp.json`)**:
   - `OBRRT_GP_CATCH=1` (on by default) + `Coins::Spawn100NearStar` (`90..=99c`, weight `36.0`) spawn 100c star right next to the companion star.
   - `Collect` evaluates 9 cylinder touch candidates (`r=105u`, `low_y=star_y-150u` clamped to `geo::static_floors`) picking `argmin(travel + fall_est)` on dry air/ground (center when underwater).
   - Separated `ACT_FALL_AFTER_STAR_GRAB` (`Busy=6`) from `ACT_STAR_DANCE_*` (`Busy=5`) and settled neutral frames in `play_on_loaded` so grounded/GP-catch grabs beat earlier high-altitude grabs (immediately yielded WF Route-Free **PASS 2-STAR** in 41s with `0f` grounded fall!).

---

## 5. Full 109-Visit 2-Axis JP-vs-US Matrix (`docs/JP120_VISIT_MATRIX.md`)

See **`docs/JP120_VISIT_MATRIX.md`** (and `tools/tas120_explore/jp_visit_matrix_109_final.json`, generated by `audit_jp_divergence.py` + `build_visit_matrix.py`) for the complete 2-axis classification across all 109 visits (`V000..V108`):
- **Axis 1 (Stitching Difficulty)**: `67 Trivial` (`56` left in `V014..V108`, incl. `V029 VCutM SBLJ`, `V037 Bowser 2`, `V063 JRB S2`, `V108 Bowser 3`), `9 Almost Trivial` (`V024 BBH`, `V048..V052 LLL` pure `gGlobalTimer`, `V040 CotMC` `TIME_STOP_DIALOG` `0x42`, `V082 SL`, `V087 WDW`), `8 RNG Manip` (`V026`, `V057`, `V070`, `V075`, `V079`, `V081`, `V091`, `V094`), `8 Extreme RNG Manip` (`V014`, `V041`, `V062` RNG+GT; `V101..V105` `TTC_SPEED_RANDOM`), **`17 Needs Re-search`** (**ONLY `14` left in `V014..V108`**), `0 Impossible`.
- **Axis 2 (JP-vs-US Version Diff)**: `70` identical (`0`), `20` dialog/TimeStop only (`1`), `15` minor JP diff (`2`), **`4` major JP physics/mechanic diff (`3`)**: `V038` (`fv=-269` MIPS1 slide-grab), `V053` (`ACT_RIDING_SHELL_JUMP` wall touch zeroes `fv: 61.7->0`), `V096` (`ACT_SLIDE_KICK` wall touch zeroes `fv: 50.9->0`), `V107` (`fv=395` BLJ wall-kick bonks `ACT_BACKWARD_AIR_KB` vs US `ACT_AIR_HIT_WALL`).
- **4 Root-Cause Families for all `Needs Re-search` visits**:
  - **Family A** (`mario_ready_to_speak()` +1f JP auto-dialog entry `0x20001306`, `Axis 2=2`): `V002, V003, V011` (done), `V018, V019, V023, V059, V069, V077, V080` (+ `V037, V108` which still pass `Trivial`). Missing lens in `star120_jp.json`: **`KoopaRace`** for `V019 BoB` & `V077 THI`.
  - **Family B** (JP wall-bonk `fv=0` & steep wall-kick bonk, `Axis 2=3`): `V053 LLL 100c`, `V096 RR S4`, `V107 BitS`.
  - **Family C** (Castle Hub NPCs, `Axis 2=2..3`): `V038 MIPS1+Toad1`, `V047 MIPS2`, `V074 Toad2`.
  - **Family D** (BBH platform/collision, `Axis 2=2`): `V027 BBH 100c+S2` (`rel=1461`).

---

## 6. Remaining Future Engine Frontiers (Optional Longer-Horizon / Specialized Tricks)

1. **V029 VCutM -> Castle Grounds PU-SBLJ (`Tech::VcutmBasementSblj`)**: Dedicated speed-conservation PU directive across `L18 -> L16` moat water-jump into the undrained Basement Moat Door (for `venturi` full-run Bowser 1 skip; `jp120-pace` handles via `jp_visit_opt`).
2. **SL Rapid Moneybag Duplication Oscillation Directive**: `SLMoneybagDupeLens` already keys the `(-2550, 1150, -3900)` sphere; a dedicated `800u`-boundary oscillation micro-directive would let Route-Free SL skip Igloo A2 like `7310M`.
3. **BBH Closed-Door Coin Routing & WF Hoot Ride**: In Route-Free 100c, BBH needs door-opening transitions to reach `20hb` Blue Switch & 2F Boos (`BlueCoinSwitch::Press 0/102`), and WF's last 2 reds on the Floating Isle need `Hoot::Ride` / plank knockdown.
4. **Wing-Cap Altitude Recovery (`TotWC` / `WMotR`)**: `v009_totwc` (`6/8` reds) and `v106_wmotr` (`4/8` reds + cannon) work reliably in 1–2 min; adding a dive-swoop height-gain fallback when all remaining red coins have `E(s, p) < 0` will close out 8/8 reds even faster.
