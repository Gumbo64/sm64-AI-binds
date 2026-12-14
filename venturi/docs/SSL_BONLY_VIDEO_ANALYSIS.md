# Shifting Sand Land B-Button-Only (1-Bit) — Pannenkoek2012 Video Analysis, HUD Audit & Venturi Recreation Blueprint

**Author:** Native AGY Neon (resuming from `e0febf33` extracted HUD timelines, storyboard sheets, keyframes & audio slices)  
**Sources Analyzed:**
- Pannenkoek2012 explanation video: *The One Button Challenge* (`-7VhlsqeeqI.webm`, 57m 56s — full timestamped transcript saved in scratch `pannen_one_button_transcript.md`)
- `SSL:1` TAS (*In the Talons of the Big Bird*, `oLy7W8JncJE.webm`, 382s video -> `s1_hud_timeline.json` + endcheck frames)
- `SSL:2` TAS (*Shining Atop the Pyramid*, `qnQPy0SZF24.webm`, 312s video -> `s2_hud_timeline.json` + endcheck frames)
- `SSL:7` TAS (*100 Coins*, `y9vXR0jy4mI.webm`, 423s video -> `s7_hud_timeline.json` + endcheck frames)
- Cross-checked against Neon #2's first-principles report (`venturi/docs/NEON_SSL_BONLY_PHYSICS_AND_ROUTES.md`), `levels/ssl/script.c`, `klepto.inc.c`, `tweester.inc.c`, and `venturi/engine/atlases/ssl_bonly_us.json`.

---

## 1. Executive Summary — Visually Verified Totals Across All 3 Stars

> **Timer format note:** All three HUD timers display `HH:MM:SS.FF` where `.FF ∈ [00..59]` is **60 Hz VI frames** (verified across all 1,117 extracted rows: max `.FF = 59`). Converting to 30 fps SM64 input frames: `f30 ≈ (HH*3600 + MM*60 + SS)*30 + FF/2`.

| Star | Video ID | Act / Save State | Star Touch (`HH:MM:SS.FF`) | Video End (`HH:MM:SS.FF`) | Est. 30fps Frames | Total `B` Presses | Final Coins | Stars HUD | Signature Mechanism |
|---|---|---|---:|---:|---:|---:|---:|---:|---|
| **`SSL:1`** Big Bird | `oLy7W8JncJE` | **Act 1** (0★ save) | **`00:18:02.13–.43`** | `00:18:05.42` | `~32,475f` | **`1,374`** | `16` | `0 → 1` | Quicksand-punch invincibility → SE Pillar fire climb → Bowser-angle twirl → Oasis turnaround → **Klepto fresh-arrival `573` migration → single Crazy Box #2 hit + star grab** |
| **`SSL:2`** Pyramid Top | `qnQPy0SZF24` | **Act 4/5/6** (3★ save, SSL:2 owned) | **`00:22:21.09`** | `00:22:24.08` | `~40,234f` | **`1,450`** | `11` | `3 → 3` *(owned)* | **Act 4/5/6 Tweester persistent-var priming** → SE Pillar drop → Fly Guy twirl to pyramid → slope-dust RNG manip → **Fire Fly Guy `ACT_BURNING_GROUND` climb** → **2m 31s (`277` B) cubby wall-drift punch** |
| **`SSL:7`** 100 Coins | `y9vXR0jy4mI` | **Act 4/5/6** (3★ save) | **`08:16:06.32–.02`** *(100c @ `08:15:56.01`)* | `08:16:18.01` | `~893,340f` | **`9,048`** *(+1 = **`9,049`** Save)* | `100` | `3 → 4` | `20` natural coins + **`26 × 3 = 78`** Frame-900 Cork Box loop (**sleep-on-sand RNG manip**, pillar-base steep-floor break, Goomba right-of-hill re-aim, Tweester respawn turnaround) + `2` final Goombas → slope backwards-slide `B` rollout |

---

## 2. Verified Phase-by-Phase HUD Timelines

All OCR timelines (`s1_hud_timeline.json`, `s2_hud_timeline.json`, `s7_hud_timeline.json`) were audited for monotonicity and cross-verified visually against `frames/{s1,s2,s7}_clean.png`, `frames/{s1,s2,s7}_endcheck_*.png`, and `sheets/{s1,s2,s7}_sheet_01.png`.

### A. `SSL:1` — In the Talons of the Big Bird (`oLy7W8JncJE`, Act 1)

*Cleaned 1-frame OCR glitches: `v=255s B=9073` (true `~905`, conf `0.46`) and `v=324s C=166` (true `16`, conf `0.71`).*

| Video (`s`) | Game Time (`HH:MM:SS.FF`) | `B × N` | Coins | Phase / Visual Checkpoint |
|---:|---:|---:|---:|---|
| `0–13s` | `00:00:00.29 → 00:00:13.29` | `0 → 13` | `0` | Spawn platform punch → grab **Crazy Box #1** `(1120, 38, 6480)` → bounce East |
| `14–35s` | `00:00:14.29 → 00:00:35.29` | `13 → 36` | `0 → 1` | Land near Fly Guy #1 (`C=1` @ `00:00:30.29`, `B=26`) → Fly Guy knockback turn |
| `36–54s` | `00:00:42.25 → 00:01:47.14` | `49 → 128` | `1 → 2 → 6` | Speedup (`+47s`) to Pokey #1 (`+5c` @ `00:01:41.51`, `B=120`) + stone shelter approach |
| `55–93s` | `00:01:54.14 → 00:03:55.48` | `142 → 326` | `6 → 11` | Goomba redirects → Pokey #2 (`+5c` @ `00:03:52.48`, `B=322`, full HP heal) |
| `94–154s` | `00:04:02.04 → 00:05:13.10` | `339 → 411` | `11` | **Quicksand trap traversal:** punch through quicksand (quicksand action is invincible; timed punch takes Fly Guy knockback toward SE Pillar!) |
| `155–182s` | `00:05:14.10 → 00:06:05.35` | `412 → 478` | `11` | **SE Pillar `(1800, 896, 800)` fire climb** (burned by Fire Fly Guy; Act 1 has NO Act 4/5/6 pillar Tweester!) → stall punches on top → fall off & dive onto Fly Guy → **twirl onto pyramid** |
| `183–219s` | `00:06:06.35 → 00:06:42.54` | `478 → 490` | `11` | **Pyramid landing with Bowser-throw carryover angle** → punch to slope near Fire Fly Guy → **twirl OFF pyramid** toward SW desert |
| `220–245s` | `00:06:51.14 → 00:12:12.00` | `503 → 880` | `11 → 16` | Fast-forward (`~5.5m` game time): **always-present SW Tweester `(-3600, -200, 2940)`** multiple rides + Pokey blue coin (`+5c` → `16` @ `v=232s`, `00:11:13.04`) |
| `246–296s` | `00:12:13.00 → 00:13:04.00` | `881 → 990` | `16` | **Oasis water & slope turnaround (`v=278s`, `00:12:45.29`, `B=945`):** swim in Oasis → slopes → steep-floor fall-off + rollout vertical-speed-storage pop-up backwards facing exact angle |
| `297–358s` | `00:13:19.21 → 00:17:26.25` | `1,008 → 1,364` | `16` | Approach **from West/Oasis side** → Pokey redirects + squeeze past tight pillar/slope gap → keeps Klepto refreshing pathing so orbit does not devolve |
| `359–371s` | `00:17:27.25 → 00:17:55.42` | `1,365 → 1,373` | `16` | Stand immediately next to **Crazy Box #2 `(-5200, 0, 1700)`** inside Klepto's `2,000u` circle → timer reaches **`573/573`** → Klepto begins `497f` migration |
| `372–378s` | `00:17:56.42 → 00:18:02.43` | **`1,374`** | `16` | **1 final B press (`B=1,374`) grabs Crazy Box #2** → bounces up, strikes migrating Klepto mid-air, and **drops straight onto the spawning `SSL:1` star** (`S: 0 → 1` between `00:18:02.13` and `00:18:02.43`, visually verified in `s1_endcheck_378_0.png` & `s1_endcheck_378_5.png`!) |

---

### B. `SSL:2` — Shining Atop the Pyramid (`qnQPy0SZF24`, Act 4/5/6)

*Cleaned OCR glitches: `v=281s S=38` (true `3`), `v=288–291s B=1183..1188` (fire/dust particles occluding orange HUD digits, conf `0.48–0.54`).*

| Video (`s`) | Game Time (`HH:MM:SS.FF`) | `B × N` | Coins | Phase / Visual Checkpoint |
|---:|---:|---:|---:|---|
| `0–45s` | `00:00:00.29 → 00:01:27.07` | `0 → 116` | `0 → 2 → 7` | Spawn → Crazy Box #1 → Fly Guy #1 (`C=1, 2`) → Pokey #1 (`+5c → 7` @ `00:01:25.07`, `B=113`) |
| `46–106s` | `00:01:28.07 → 00:08:29.11` | `117 → 520` | `7` | Goombas redirect → **First visit to Act 4/5/6 Tweester** (`~6m` fast-forward): **prime persistent `oMoveAngleYaw` & `oTweesterScaleTimer`** across hide/re-emerge cycles |
| `107–145s` | `00:08:46.10 → 00:11:30.57` | `552 → 623` | `7 → 8 → 9 → 10` | Return to stone shelter (`v=115s`, `00:08:53.41`, `B=561`) → Goomba redirects (picking up 3 scattered coins) |
| `146–184s` | `00:11:49.21 → 00:17:22.26` | `658 → 1,006` | `10 → 11` | Fast-forward (`~5.5m`): return to **Act 4/5/6 Tweester `(1017, -200, 3832)` / `(3066, -200, 400)`** → multiple twirls to aim → **primed Tweester drops Mario ON TOP of SE Pillar `(1800, 896, 800)`** (`v=185s`, `00:17:22.57`, `B=1,006`) |
| `185–211s` | `00:17:22.57 → 00:18:05.00` | `1,006 → 1,071` | `11` | Punch onto steep SE Pillar edge (`v=190s`) → fall off → **bounce on Fire Fly Guy #2 `(1440, 800, -960)` → twirl onto East pyramid ledge** |
| `212–281s` | `00:18:05.45 → 00:19:49.12` | `1,071 → 1,173` | `11` | Punch onto pyramid slope to align parallel → Fly Guy knockback toward slope → **slide down slope to spawn dust (RNG manip!)** (`v=235s–275s`) → 2nd knockback aiming straight up toward Star 2 |
| `282s` | **`00:19:49.43`** | **`1,173`** | `11` | **Fire Fly Guy burns Mario (`ACT_BURNING_GROUND`)** → sprints straight up `45°` `SURFACE_HARD_SLIPPERY` pyramid face with zero buttons into the `y=1,103` Star 2 cubby! |
| `283–308s` | `00:19:50.12 → 00:22:21.09` | `1,173 → 1,450` | `11` | **2m 31s (`277` B presses) Cubby Wall-Drift Punch:** repeatedly punching cubby wall shifts Mario slightly North on wall contact until hitting Star 2 hitbox at **`00:22:21.09`, `B × 1,450`** (verified visually in `s2_endcheck_308_5.png`!) |

---

### C. `SSL:7` — 100 Coins (`y9vXR0jy4mI`, Act 4/5/6)

*ZERO OCR outliers across all 423 seconds! Every single cycle verified cleanly.*

#### Opening (Natural 20 Coins) & Finale (Last 2 Goombas + Star Rollout)

| Video (`s`) | Game Time (`HH:MM:SS.FF`) | `B × N` | Coins | Event |
|---:|---:|---:|---:|---|
| `0–13s` | `00:00:00.29 → 00:00:13.29` | `0 → 13` | `0 → 5` | Crazy Box #1 (`+5c` collected immediately on landing!) |
| `14–32s` | `00:00:14.29 → 00:00:32.29` | `14 → 22` | `5 → 7` | Fly Guy #1 knockback + kill (`+2c`) |
| `33–48s` | `00:00:33.29 → 00:01:37.18` | `23 → 125` | `7 → 12` | Pokey #1 killed with `B` only + blue coin manipped to Mario (`+5c`) |
| `49–63s` | `00:01:38.18 → 00:02:10.20` | `126 → 184` | `12 → 13` | **Kill 1 of 3 Goombas (`+1c`)** intentionally leaving only 2 Goombas for the loop |
| `64–76s` | `00:02:11.20 → 00:02:32.49` | `185 → 219` | `13 → 15` | Break brick box containing Red Coin (`+2c`) |
| `77–148s` | `00:02:33.49 → 00:04:21.43` | `220 → 370` | `15 → 20` | Goomba redirect → Act 4/5/6 Tweester turnaround → Pokey #2 re-angle & kill (`+5c` → **`20` natural coins**) |
| `149–359s` | `00:04:22.43 → 08:12:42.57` | `370 → 8,816` | `20 → 98` | **26 complete Frame-900 Cork Box cycles** (`+78c`, **`8,446` B presses**, **`8h 08m 21s`** game time — full table below!) |
| `360–379s` | `08:13:15.18 → 08:14:50.56` | `8,861 → 8,986` | `98 → 99` | Kill Goomba #2 (`+1c`) |
| `380–400s` | `08:14:51.56 → 08:15:56.01` | `8,987 → 9,036` | `99 → 100` | Kill final Goomba #3 behind shelter pillar (`+1c` → **100 Coins Star spawns!**) |
| `401–411s` | `08:15:57.01 → 08:16:07.02` | **`9,048`** | `100` | Punch onto sand slope → backwards slide → **`B` rollout (`B=9,048`) grabs `SSL:7`** (`S: 3 → 4` @ `08:16:06.32–07.02`, verified in `s7_endcheck_411_0.png` & `411_5.png`!) |
| `416s` | `08:16:12.01` | **`9,049`** | `100` | Final `B` press confirms **"Yes"** on the 100-Coin Save dialog (`s7_endcheck_415_0.png` → `418_0.png`) |

#### Complete 26-Cycle Frame-900 Cork Box Loop Breakdown (`C = 20 → 98`)

| Cycle | Coins | Video (`s`) | Game Time (`HH:MM:SS.FF`) | Cycle Δ Time | Cumulative `B` | Cycle `ΔB` |
|---:|---:|---:|---:|---:|---:|---:|
| *Start* | `20` | `148s` | `00:04:21.43` | — | `370` | — |
| 1 | `23` | `247s` | `00:21:20.33` | `16m 58.8s` | `586` | `216` |
| 2 | `26` | `274s` | `00:41:25.53` | `20m 05.3s` | `910` | `324` |
| 3 | `29` | `278s` | `01:00:30.37` | `19m 04.7s` | `1,240` | `330` |
| 4 | `32` | `281s` | `01:17:51.41` | `17m 21.1s` | `1,608` | `368` |
| 5 | `35` | `285s` | `01:37:58.57` | `20m 07.3s` | `1,899` | `291` |
| 6 | `38` | `288s` | `01:56:06.17` | `18m 07.3s` | `2,215` | `316` |
| 7 | `41` | `292s` | `02:14:14.21` | `18m 08.1s` | `2,544` | `329` |
| 8 | `44` | `295s` | `02:31:58.49` | `17m 44.5s` | `2,940` | `396` |
| 9 | `47` | `299s` | `02:51:07.01` | `19m 08.2s` | `3,268` | `328` |
| 10 | `50` | `302s` | `03:08:33.21` | `17m 26.3s` | `3,611` | `343` |
| 11 | `53` | `306s` | `03:28:35.25` | `20m 02.1s` | `3,922` | `311` |
| 12 | `56` | `309s` | `03:48:42.41` | `20m 07.3s` | `4,245` | `323` |
| 13 | `59` | `313s` | `04:07:00.57` | `18m 18.3s` | `4,602` | `357` |
| 14 | `62` | `317s` | `04:24:37.01` | `17m 36.1s` | `4,966` | `364` |
| 15 | `65` | `320s` | `04:43:44.05` | `19m 07.1s` | `5,297` | `331` |
| 16 | `68` | `324s` | `05:02:54.13` | `19m 10.1s` | `5,602` | `305` |
| 17 | `71` | `327s` | `05:22:13.33` | `19m 19.3s` | `5,905` | `303` |
| 18 | `74` | `331s` | `05:41:31.17` | `19m 17.7s` | `6,213` | `308` |
| 19 | `77` | `334s` | `06:00:48.29` | `19m 17.2s` | `6,526` | `313` |
| 20 | `80` | `338s` | `06:20:50.57` | `20m 02.5s` | `6,814` | `288` |
| 21 | `83` | `341s` | `06:38:57.33` | `18m 06.6s` | `7,145` | `331` |
| 22 | `86` | `345s` | `06:57:28.17` | `18m 30.7s` | `7,502` | `357` |
| 23 | `89` | `349s` | `07:17:38.41` | `20m 10.4s` | `7,818` | `316` |
| 24 | `92` | `352s` | `07:36:48.53` | `19m 10.2s` | `8,141` | `323` |
| 25 | `95` | `356s` | `07:54:20.45` | `17m 31.9s` | `8,486` | `345` |
| 26 | `98` | `359s` | `08:12:42.57` | `18m 22.2s` | `8,816` | `330` |
| **Summary** | **`+78c`** | **26 cycles** | **`8h 08m 21s`** | **Avg `18.78m` (`17.0–20.2m`)** | **`+8,446` B** | **Avg `324.8` (`216–396`)** |

*Why ~19 minutes per cycle?* SM64's `gRandomSeed16` cycle length is **`65,114`**, which wraps roughly once every **~10 minutes** of ambient SSL RNG burn. Each cycle spends ~10 min manipulating Goomba #1 outside its home range via **sleeping on sand**, plus ~8–10 min aligning the ultra-rare coin-trajectory RNG pattern + Tweester respawn trip!

---

## 3. Pannenkoek's Key Mechanics Discoveries (`-7VhlsqeeqI.webm` Highlights)

1. **Zero-Stick B-Only RNG Manipulation Toolkit (3 Sand/Dust Techniques):**
   - **Sleeping on Sand (`31:20–32:40`):** Waiting until Mario sits down and then **lies down on sand** spawns sand particles that call `random_u16()` **with zero Mario displacement!** Pressing `B` wakes Mario up to repeat on exact target frames — unlocking arbitrary RNG phase steering while stationary outside Goomba home ranges!
   - **Punch-Punch-Kick (`B, B, B`) on Sand (`31:20`):** The 3rd-hit ground kick spawns sand particles (advances RNG), but translates Mario forward.
   - **Pyramid Slope-Slide Dust (`38:30`):** Punching onto the pyramid slope and sliding down spawns dust particles to manipulate Fire Fly Guy RNG without leaving the pyramid ledge.
2. **Goomba Home-Range Stationary Aiming (`30:40–31:20`):** Standing just outside both Goombas' home radii prevents them from chasing Mario on sight, while RNG can still make a Goomba wander across the boundary into Mario at an **exact angle** (critical because the Frame-900 Cork Box throw requires sub-degree precision).
3. **Tweester Persistent-State Priming (`37:40`, `tweester.inc.c`):** `bhvTweester` preserves its moving angle (`oMoveAngleYaw`) and size oscillation timer (`oTweesterScaleTimer += 0x200`) across hide/re-emerge cycles, allowing Mario to prime the Act 4/5/6 Tweester to drop him directly on top of the SE Pillar `(1800, 896, 800)`.
4. **Quicksand Action Invincibility (`42:40`):** Punching traverses quicksand with zero sink-drag; moreover, Mario's quicksand-sinking action has the invincible flag so enemies only knock Mario back **during the punch frames** — letting you pick the exact knockback timing/heading inside quicksand!
5. **Wall-Contact Lateral Drift (`38:50–39:50`):** Repeatedly punching into an angled wall (like the `SSL:2` cubby wall) has zero lateral drift during punch/recoil, **but** shifts Mario slightly along the wall normal/tangent on the contact frame (`~2 minutes / 277 B presses` to slide North into `SSL:2`).
6. **Star-Spawn 1-Frame Overshoot Bug (`45:10–46:15`):** When Klepto spawns the star (`spawn_default_star(-5550, 300, -930)`), a bug moves the star **1 frame past its destination** along its approach vector! Spawning from the East/Oasis pillar shifts the resting star slightly West — causing Crazy Box #2 to overshoot it!
7. **Klepto `oDistanceToMario <= 2000` Orbit Devolution & Migration (`46:40–49:55`, `klepto.inc.c:131-136`):** Klepto switches targets when `(oTimer > 60 && oDistanceToMario > 2000.0f) || oTimer >= oKleptoTimeUntilTargetChange` (`random_linear_offset(300, 300)`, rolled `573` in Pannen's run). Over time Klepto's orbit around `T2 (-6200, 1250, 1150)` drifts so Crazy Box #2 `(-5200, 0, 1700)` periodically falls outside `2,000u`. Approaching from the West/Oasis side refreshes Klepto's arrival so Mario stays 100% inside `2,000u` until migration triggers (`573/573`), enabling **one Crazy Box #2 ride** to strike Klepto mid-air AND land straight into the star!

---

## 4. Cross-Check: Pannenkoek Actual Routes vs Neon #2's First-Principles Report

Comparing `venturi/docs/NEON_SSL_BONLY_PHYSICS_AND_ROUTES.md` (derived purely from first-principles WASM probing before watching the videos) against Pannenkoek's actual TASes reveals remarkable confirmations **and** 8 critical surprises:

| Aspect | Neon #2 First-Principles Report | Pannenkoek2012 Actual TAS | Verdict |
|---|---|---|---|
| **Spawn Crazy Box #1 mandatory** | `0/20` timings bypass; always launches East to Fly Guy #1 | Identical in all 3 stars (`B=13`, `00:00:13`) | **EXACT MATCH** |
| **Primary 360° aiming engine** | Enemy knockback (Fly Guy #1, Goombas, Pokeys) + slippery slopes | Identical! Fly Guy #1 → Pokey #1 → Goombas is the universal opening | **EXACT MATCH** |
| **`SSL:2` climb engine** | `ACT_BURNING_GROUND` (`0x00020449`) ignores `mario_floor_is_slippery`, climbs `45°` pyramid face | Identical! Fire Fly Guy burns Mario straight up the `45°` face | **EXACT MATCH** |
| **`SSL:7` infinite coin mechanism** | `bhvBreakableBoxSmall` at `(5900, 51, 3440)` Frame-900 double-trigger (`3` coins + `bhvRespawner`, `3,000u` min dist) | Identical! Exact Frame-900 double-trigger on the SSL Small Cork Box | **EXACT MATCH** |
| **`SSL:1` single Crazy Box #2 hit + star** | Predicted Crazy Box #2 `(-5200, 0, 1700)` bounces through Klepto's `T2` orbit AND lands right next to star drop | **EVEN BETTER IN REALITY:** Single Crazy Box #2 ride hits migrating Klepto AND lands directly into the floating star! | **EXACT MATCH (UPGRADED!)** |
| **Act 4/5/6 Extra Tweesters (`levels/ssl/script.c:28-29`)** | Only probed Act 1/2 (`(-3600, -200, 2940)` Tweester only) | **`SSL:2` and `SSL:7` BOTH rely on Act 4/5/6-only Tweesters `(1017, -200, 3832)` & `(3066, -200, 400)`!** | **SURPRISE #1 (CRITICAL!)** |
| **Stationary RNG Manipulation** | Relied on ambient `6.15 calls/f` wait before event (single phase line) | **Sleeping on sand** (`lie down` spawns sand particles = extra RNG calls at `0u` movement!) + slope-slide dust + 3rd-hit kick sand | **SURPRISE #2 (HUGE!)** |
| **`SSL:7` Coin Break & Collection Geometry** | Proposed throwing along wall boundary and punching straight to coins (`~33` cycles) | Box slides down hill into **steep bottom floor of brick pillar**; NO RNG sends all 3 coins over the hill → **must take immediate 3rd Goomba hit to re-aim around right of hill** + hit exact `1/65,114` RNG! **26 cycles** (`20` natural + `26×3` + `2` Goombas), exact **3-hit / 3-coin HP equilibrium**! | **SURPRISE #3 (HUGE!)** |
| **`SSL:7` Floating 100c Star Grab** | Not explicitly solved | Star spawns above Mario → punch onto sand slope → backwards slide → **`B` rollout into star!** | **SURPRISE #4** |
| **`SSL:2` Pyramid Access & Final Cubby Grab** | Assumed direct ground-base `ACT_BURNING_GROUND` climb (`NorthBase`/`EastSlope`) straight into Star 2 | Uses primed Act 4/5/6 Tweester → SE Pillar → **Fly Guy bounce-twirl onto pyramid** → Fire Fly Guy climb into cubby → **2m 31s (`277` B) wall-drift punch** to slide North into star! *(Note: Neon #2's direct `EastSlope`/`NorthBase` fire-climb MAY actually be simpler/faster on Act 1/2 if Mario can reach the base with fire!)* | **SURPRISE #5** |
| **`SSL:1` Dropped Star Height & Overshoot Bug** | Assumed Klepto star settles at collectible ground height `y≈90` on flat sand | Pannen states ground punching **cannot** reach Klepto's star AND documents the **1-frame star-spawn overshoot bug** that broke the Oasis-pillar + Crazy Box #2 two-step route! *(Verify exact resting `y` vs `mario.y` in US WASM before choosing 1-step vs 2-step!)* | **SURPRISE #6 (CRITICAL!)** |
| **`SSL:1` Bowser-Throw Angle Carryover** | Strictly power-on alternate-RNG/GT seeds with zero cross-level setup tricks | Pannen held Bowser at an exact yaw **before entering SSL** so an uncleared variable steered Mario's twirl landing on the pyramid! | **SURPRISE #7 (MUST REPLACE!)** |
| **`SSL:1` Quicksand Invincibility & Klepto Orbit Devolution** | Treated quicksand as lethal hazard; didn't model `oDistanceToMario <= 2000` drift | Quicksand is **traversable by punching** AND grants **invincibility between punches**; Klepto's orbit devolves over time so you must approach Crazy Box #2 right after a fresh arrival! | **SURPRISE #8** |

---

## 5. Concrete Venturi Blueprint: Recreating All 3 Stars from Alternate `rng`/`gt` Seeds

### Rule Compliance & Clean Power-On Constraints
- **Zero RAM edits**, **zero Bowser-throw cross-level carryover cheats**, **100% Frame-0 verified** US power-on seeds with genuinely alternate `gRandomSeed16` AND `gGlobalTimer`.
- **Seed inventory action item:** We already have verified Act 1 (`us_ssl_act1_alt_rng_gt.m64`) and Act 2 (`us_ssl_act2_alt_rng_gt.m64`). To unlock Pannen's **Act 4/5/6 Tweesters `(1017, -200, 3832)` & `(3066, -200, 400)`** for `SSL:7` (and optionally `SSL:2`), extend `tools/ssl_bonly_make_alt_seeds.py` to export a verified **`us_ssl_act4_alt_rng_gt.m64`** (Act 4, `SSL` stars 1–3 owned or any ≥3 SSL stars, alternate `rng` + `gt`).
  - *Alternative for `SSL:2` on Act 2:* Test Neon #2's direct `NorthBase`/`EastSlope` fire-climb or SE-Pillar fire-climb (`SSL:1`-style, zero Act-4 Tweester needed!) — which could beat Pannen's 22-minute route by an order of magnitude!

### A. Required `BOnly::*` Directive Upgrades (`engine/src/directives/`)

1. **`BOnly::PunchAdvance` (Fix 2.7× Speed Trap + Wall-Drift + Quicksand):**
   - Emit 1-frame `B` tap strictly on `ACT_IDLE` / `ACT_STOMACH_SLIDE` / `ACT_DIVE_SLIDE` (`1.933 u/f`, avoiding the 2nd-punch/ground-kick trap!).
   - Genome-controlled idle gap `0..16f` between punches (simultaneously tunes RNG phase at `~6.15 calls/f`).
   - Explicit boolean genes for: (a) `ACT_HOLD_IDLE → B` (throw), (b) **quicksand-punch mode** (tap `B` when `action == ACT_IN_QUICKSAND` to cross quicksand OR pause `1..60f` invincible waiting for Fly Guy alignment), (c) **cubby wall-drift burst** (rapid optimal single-punches when `dist(Star2) < 400u` and `y > 1050`).
2. **`BOnly::SleepSandRng` (NEW — Pannen's Stationary RNG Engine!):**
   - When standing stationary on sand (near Goomba home-range boundary or awaiting Klepto/Fly Guy RNG), allow genome-controlled **sleep-wake cycles**: wait until Mario enters `ACT_SLEEPING` (lying down spawns sand particles -> shifts RNG at `0u` movement!), then press `B` after `k ∈ [0..30f]` to wake and re-trigger!
   - Also allow optional **`B, B, B` punch-punch-kick** when a small forward step + sand RNG burst is acceptable.
3. **`BOnly::KnockbackSteer` (Enemy Aiming + Fire-Climb + Slope-Dust Manip):**
   - Active within `1,200u` of `bhvFlyGuy`, `bhvBobomb`, `bhvGoomba`, `bhvPokey`, `bhvFireSpitter`, or on pyramid/dune slopes: sample neutral wait `0..180f` (1f steps) + optional slope-slide dust pass before engaging enemy knockback / fire burn (`ACT_BURNING_GROUND`).
4. **`BOnly::CorkBoxCycle` (NEW — Micro-Policy for `SSL:7`):**
   - When `heldObj == bhvBreakableBoxSmall`: sample `0..60f` pre-throw wait → throw `B` → immediately accept Goomba knockback toward right side of hill → sprint optimal `1.933 u/f` single-punches toward pillar-right coin intercept zone!

### B. Zero-Tolerance Bloat-Compliant Lens Specs (`engine/atlases/ssl_bonly_us.json`)

Every lens below keeps `grid_log2: 0`, `yaw_sectors: 0`, **`<= 24v`**, and stays **100% silent** outside its active regime:

1. **`YawHeading` (`16v`):** Upgrade `yaw_fine_sectors: 8 → 16` (`22.5°` bins; separates narrow aiming corridors like Cork Box `+163.6°` vs quicksand `+138.7°`).
2. **`BOnlyStateLane` (`6v`, silent on normal `IDLE`/`PUNCHING`):**
   - `1 = CRAZY_BOX_BOUNCE`, `2 = BURNING_GROUND/FALL`, `3 = TWIRLING` (Tweester/Fly Guy bounce), `4 = HOLD_IDLE/PICKING_UP`, `5 = KNOCKBACK` (enemy turn), `6 = IN_QUICKSAND` (only when `x ∈ [1500..4500]` near SE Pillar!).
3. **`SSL1_KleptoMigration` (`<= 10v`, silent if `SSL:1` owned):**
   - Replaces/augments `KleptoHit` when `dist(CrazyBox2) < 2500u` or `Klepto.oAction == 6`:
     * `1..4`: `oDistanceToMario <= 2000` proximity timer tiers (`oTimer / 150`, capping at `4` for `oTimer >= 450` approaching `oKleptoTimeUntilTargetChange`) while near Crazy Box #2!
     * `5`: Klepto actively migrating (`oAction == KLEPTO_ACT_APPROACH_TARGET_HOLDING` toward/from `T2`) while Mario within `400u` of Crazy Box #2!
     * `6..9`: Post-strike `Klepto.oAction == 6` (or `bhvSpawnedStar` exists) distance bands to star (`step: 800`, `max_dist: 3200`).
4. **`SSL2_PyramidAscent` (`<= 8v`, silent if `SSL:2` owned):**
   - Preserves high-leverage milestones: `1 = on SE Pillar (y > 850)`, `2 = TWIRLING toward pyramid`, `3 = on pyramid ledge (y ∈ [300..900])`, `4 = BURNING_GROUND on pyramid slope`, `5..8 = inside Star 2 cubby (y > 1050, dist < 500u)` keyed by fine `50u` distance steps to `(-2050, 1200, -580)` so Venturi rewards the wall-drift punch incrementally!
5. **`SSL7_CorkBoxLoop` (`<= 8v`, silent if `SSL:7` owned) + `coin_step: 3`:**
   - Set `Stage.Course_SSL.coin_step = 3` (rewards every single 3-coin cycle!).
   - Phase values: `1 = Goomba home-edge staging`, `2 = holding CorkBox`, `3 = released < 850f` (with post-throw Goomba heading toward right of hill), `4 = Frame-900 window (850..905f)`, `5 = 3 coins spawned & approaching Mario`, `6 = bhvRespawner active & dist < 3000u`, `7 = dist >= 3000u (respawned!)`, `8 = 100 coins spawned (slope rollout to star)`.

### C. Recommended Segmented Micro-Stage Checkpoints (10–15 min Venturi Runs)

Instead of searching full 20-minute / 8-hour runs end-to-end, chain short bounded micro-stages (`--seed <prev_milestone.m64>`, NO `--load-m64` corridor trap):

- **`SSL:1` (Act 1, from `us_ssl_act1_alt_rng_gt.m64` — NO Bowser Carryover!):**
  1. **Stage 1A:** Spawn → Crazy Box #1 → Fly Guy #1 → Pokey #1 → Goombas → reach SW desert / Oasis (`(-3600, *, 2940)` Tweester or Pokey-chain West) — *note: crossing West via Goombas/Pokeys/Tweester avoids Pannen's Bowser-angle pyramid twirl completely!*
  2. **Stage 1B:** Oasis/SW Tweester & Pokey redirects → align straight toward Crazy Box #2 `(-5200, 0, 1700)` right as Klepto refreshes `T2`.
  3. **Stage 1C:** Wait inside `2,000u` circle until `oTimer >= oKleptoTimeUntilTargetChange` → grab Crazy Box #2 during migration → strike Klepto + land directly into `SSL:1`!
- **`SSL:2` (Act 4/5/6 OR Act 2 direct fire-climb):**
  1. **Fast Route Test (Act 2, `us_ssl_act2_alt_rng_gt.m64`):** Spawn → Crazy Box #1 → Goombas → cross directly to East/North pyramid base Fire Fly Guy / Fire Spitter → `ACT_BURNING_GROUND` straight up `45°` face into cubby → wall-drift punch to `SSL:2`!
  2. **Pannen Fallback Route (Act 4, new `us_ssl_act4_alt_rng_gt.m64`):** Spawn → prime Act 4 Tweester → SE Pillar drop → Fly Guy bounce-twirl onto pyramid → slope-dust RNG manip → Fire Fly Guy burn into cubby → wall-drift punch (`SSL2_PyramidAscent` fine `50u` cubby steps) → `SSL:2`!
- **`SSL:7` (Act 4, new `us_ssl_act4_alt_rng_gt.m64`):**
  1. **Stage 7A (Opening):** Collect `20` natural coins (`Crazy Box #1` `5c` + `Fly Guy #1` `2c` + `Pokey #1` `5c` + `1 Goomba` `1c` + `Red Coin Box` `2c` + `Pokey #2` `5c`), leaving 2 Goombas alive.
  2. **Stage 7B (Repeatable Single-Cycle Solver × 26):** Use **offline Python/GPU RNG screening** (`65,114` states!) to pre-compute the exact `(throw_x, throw_z, throw_yaw)` that hits the pillar base at `FramesSinceReleased == 900` AND the set `S_coins` of RNG seeds that send all 3 coins around the right of the hill to Mario's intercept line. Then for each cycle `k = 1..26`, run a short Venturi stage (using `BOnly::SleepSandRng` + `BOnly::CorkBoxCycle`) to hit Goomba #1 → Goomba #2 throw pose → Goomba #3 right-of-hill intercept on `rng ∈ S_coins` → Tweester `(1017, -200, 3832)` turnaround (`>3,000u` respawn)!
  3. **Stage 7C (Finale):** At `98` coins, kill the final 2 Goombas (`99 → 100`) → punch onto adjacent sand slope → backwards slide → `B` rollout into `SSL:7`!
