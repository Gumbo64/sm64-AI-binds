# SM64 Enemy/Object RNG (`random_u16`) + `gGlobalTimer` Exploitation Atlas & Glitch Tracker

**Worker:** `pool_v1_slot_opencode_slack_safe_001_01` (async slot lane, Task 1: C-source & Ukikipedia audit)
**Date:** 2026-12-05
**Machine-readable companion:** `rng_gt_catalog.json` (same dir)
**Concrete search proposals:** `ALGO_PROPOSAL.md` (same dir)

**Method — zero hallucinated citations.** Every C file/line below was opened or grep-verified in this session against
`/workspaces/sm64-combined/sm64-binds/sm64-port/src/` (full inventory: 215 direct `random_u16()/random_float()/random_sign()` call
sites + 26 in-behavior `gGlobalTimer` reads + 18 core-file `gGlobalTimer` reads dumped to scratch and reviewed). Ukikipedia claims
come only from the local mirror `/workspaces/sm64-combined/sm64-AI-binds/objective-rrt/ref/ukikipedia/` (+ `ref/techniques/`),
each cited by page. `N64_FRAME(n)` seen throughout this port is a stack-size marker (`include/n64_stack.h:29,43`) — **inert**, no behavior effect.

**Cross-version note (JP incumbent `runs/ds_swarm/master_live_120star_jp.m64` = 134,435f; US ref target 128,808f):**
`VERSION_JP` blocks flagged where they matter (MIPS gravity/fv, moneybag sound, star spawn coords, King Bob-omb star spawn, time stop J1.0).

---

## 1. The RNG engine (exact C)

`src/engine/behavior_script.c`:

| Thing | C anchor | Fact |
|---|---|---|
| Seed state | `behavior_script.c:31` | `static u16 gRandomSeed16;` (one global 16-bit stream for the whole game) |
| Seeding | `behavior_script.c:39-41` | `random_seed_set(u16)` — the only external seed dial |
| Core | `behavior_script.c:44-70` | `random_u16()`: if seed==22026 → 0 (`:47-49`); byte-swap/XOR ladder (`:51-57`); even-parity branch XOR `0x1FF4`/`0x8180` (`:63,66`); 43605 (0xAAAA) → 0 branch trap (`:60-62`); **returns the new seed** (`:69`) |
| Float | `behavior_script.c:73-76` | `random_float() = random_u16()/65536.0` (so 1 RNG call per float) |
| Sign | `behavior_script.c:79-85` | `random_sign()` = 1 RNG call; `>=0x7FFF → +1` else `-1` |

Helper wrappers (each = the RNG calls inside):

| Helper | C anchor | Formula |
|---|---|---|
| `random_linear_offset(base,range)` | `obj_behaviors_2.c:473-475` | `base + range*random_float()` (1 call) |
| `random_mod_offset(base,step,mod)` | `obj_behaviors_2.c:477-479` | `base + step*(random_u16()%mod)` (1 call) |
| `obj_random_fixed_turn(delta)` | `obj_behaviors_2.c:481-483` | `yaw + random_sign()*delta` (1 call) |
| `random_f32_around_zero(d)` | `object_helpers.c:2076-2078` | `random_float()*d - d/2` (1 call) |
| `obj_translate_xz_random(obj,r)` | `object_helpers.c:2091-2094` | 2 calls (X,Z jitter) — **fires even when r==0** |
| `obj_translate_xyz_random` | `object_helpers.c:2085-2089` | 3 calls |

Cycle math (mirror `ukikipedia/RNG.md:160-178`): one 65,534-loop + a 2-value loop (22026↔58704) that leads back in; index 65113 (value 21674) resets to index 0 → **usable cycle = 65,114 indices** (0x0–0xFE39). That is the mask width for the GPU shift-intersection (`tools/gpu_matrix/`, `:18099`).
`RNG.md:182` — **dust alone advances the stream 4 calls/frame (~9 min/full cycle)**; other live objects multiply this.

### 1.1 Coin / loot scatter formulas (the 3-call and 5-call windows)

| Spawner | C anchor | Per-coin RNG budget |
|---|---|---|
| `obj_spawn_yellow_coins(obj,n)` — Goomba/Bob-omb/Piranha/Bully/Snowman kill coins, Moneybag ×5 | `obj_behaviors.c:621-632` | **3 calls**: `oForwardVel=rnd*20` (`:628`), `oVelY=rnd*40+20` (`:629`), `oMoveAngleYaw=random_u16()` (`:630`). (Mirror `RNG.md:196-224` quotes FV×20 / VelY×40 — its "+17" is stale; the C says **+20**.) |
| `obj_spawn_loot_coins(...)` — Chuckya/Whomp/loot (via `obj_spawn_loot_yellow_coins` `object_helpers.c:1649-1652`) | `object_helpers.c:1620-1646` | **2 jitter calls** (`obj_translate_xz_random` at `:1638`, even when `posJitter==0`) + `oCoinUnk110` set at `:1640` |
| `bhv_coin_init` (bhvSingleCoinGetsSpawned) | `coin.inc.c:55-62` | **3 calls**: `oVelY=rnd*10+30+oCoinUnk110` (`:56`), `oForwardVel=rnd*10` (`:57`), `oMoveAngleYaw=random_u16()` (`:58`) → **loot coin total = 5 RNG calls** (2 jitter + 3 init) |
| Water droplets | `object_helpers.c:490-528` | up to 4 calls + angle (`:496`) |
| White-puff explosion particles | `object_helpers.c:2138-2153` | yaw `:2144`, FV `:2149`, VelY `:2150`, scale `:2139` |
| Fuse smoke (per spawn) | `bobomb.inc.c:283-288` | **3 calls** per smoke puff (`:284-286`) |

**Key derived facts for the 65,114-bit GPU mask (`good_k[i]`):**
- Contiguous triple per kill-coin → only 65,114 possible (FV,VelY,yaw) triples, identical stream offset per coin →
  *"coin launches straight along Mario's travel vector"* is a 1-in-~few-hundred index predicate, trivially pre-screened on GPU.
- Chuckya/Whomp death = 5 coins × 5 calls = a **25-call burst**; Moneybag death (`moneybag.inc.c:175-183`, `obj_spawn_yellow_coins(o,5)` at `:178`) = **15-call burst**. These are the heavy Δ levers for shift-intersection.
- **Star spawn freezes the object stream:** `bhv_star_spawn_init` sets `TIME_STOP_ENABLED|TIME_STOP_MARIO_AND_DOORS` (`spawn_star.inc.c:50-52`) — during the spawn cutscene the only RNG consumers are sparkle spawns/cutscene, a clean "anchor frame" to reason about the stream before/after.
- **100-coin star triggers on the exact collect frame** — `interact_coin` `interaction.c:747-765`: `numCoins += oDamageOrCoinValue` (`:749`), star spawns when crossing 100 (`:754-756`). The HUD counter lags 1 coin per 2 frames (odd-`gGlobalTimer` gate, `level_update.c:911`) but **does not gate the star** — it only gates display + the coin sound cadence. Coin-sound spam and star trigger are decoupled; RNG-pinned 100c visits (BoB `0x89a8`, HMC `0x6c64`) should pin coin *positions/streams*, not HUD parity.

---

## 2. The `gGlobalTimer` engine (exact C)

`u32 gGlobalTimer` defined at `game_init.c:69`; incremented every frame **including pause** at `game_init.c:352`, `:414`, `:709`; gfx-pool ping-pong `gGlobalTimer % 2` at `:371`. Pause-buffering is therefore a **parity lever for every GT-keyed object** (mirror `ref/techniques/timing.md:20,41-58`; cost 3-4 real frames per shifted frame).

### 2.1 GT-driven gameplay state (verified reads)

| Object/behavior | C anchor | What GT controls | 120★ relevance |
|---|---|---|---|
| LLL drawbridge | `drawbridge.inc.c:21` (timer captured; movement gated on multiples of 8 per `techniques/timing.md:49,58`) | open/close phase | up to ±7f on the bridge crossing |
| Swoop (HMC/BitS) | `swoop.inc.c:89-93` | yaw wobble `coss(4000*GT)`, roll `coss(20000*GT)` | minor positioning; parity-steerable |
| Snufit (HMC/CotMC) | `snufit.inc.c:158` (comment `:153-156`) | Y bob `8*coss(4000*GT)` — **"can be manipulated using pauses"** per decomp comment | dodge/bounce alignment |
| Pokey body parts | `pokey.inc.c:85-88` | orbit angle `idx*0x4000 + GT*0x800`; decomp comment `:85`: **"Pausing causes jumps in offset angle"** | head-kill blue-coin approach |
| Chain Chomp chain tension sign | `chain_chomp.inc.c:242-244` | `GT%2` flips max-dist sign | release-lunge staging |
| Bowser shockwave opacity | `shock_wave.inc.c:18` | `GT%3` | cosmetic |
| Bowser flame flicker | `bowser_flame.inc.c:73` | `((oFlameSpeedTimerOffset+GT)&0x3F)<<10` | cosmetic |
| Chuckya far-target angle refresh | `chuckya.inc.c:56` | `GT % sp2C == 0` (sp2C=50 in `bhv_chuckya_loop` `:210`) | Chuckya Wrong Throw staging |
| Haunted chair (BBH) | `haunted_chair.inc.c:117` | `GT%4==0` jump frames | chair bounce routing |
| Coffin (BBH) | `coffin.inc.c:135,139` | `GT%4` shake, `GT%2` roll ±200 | coffin corridor timing |
| Ukiki (TTM) | `ukiki.inc.c:508` | `GT%50<7` animation gate | cage-star visit |
| Baby penguin (CCM/SL Tuxie) | `tuxie.inc.c:273,303` | cries `GT%30`, held behavior `GT%50` | race-start alignment (Big Penguin Race) |
| Water splashes/waves | `water_splashes_and_waves.inc.c:122`, `water_objs.inc.c:117`, `water_wave.inc.c:9`, `obj_behaviors.c:398` (`obj_splash`) | `GT&1` parity of wave spawn | RNG-stream burn, cosmetic |
| Strong wind particle (SL/THI) | `strong_wind_particle.inc.c:55` | `GT&1` → large/small particle (`techniques/timing.md:52`) | cosmetic; the *push* is separate (below) |
| Mario invincibility blink | `mario.c:1636-1640` | `(invincTimer>=3)&&(GT&1)` → invisible; comment: **pause-buffered hitstun** → objects don't interact | HOLP-preserving remote throws (ABC) |
| Hoot release/regrab | `interaction.c:340`, `mario_actions_airborne.c:1894`, `interaction.c:1588` | `oHootMarioReleaseTime = GT`; regrab when `GT - release > 30` (comment: pause to regrab early) | indefinite owl flight |
| HUD coin counter | `level_update.c:911` | increments only on odd GT | display/sound only (star trigger is `interaction.c:754`) |
| Wind push on wind floors | `mario_step.c:191-222` | idle-state push = `3.2f + (GT%4)` (`:209`); moving-state push scales with `fv` | **Wind Hyperspeed source**; wind floors exist in `levels/{sl,ttm,ccm,bits,rr,thi}/.../collision.inc.c` (verified grep) |
| Cloud (Lakitu/platforms) | `cloud.inc.c:112,187` | `0x800*GT` phase | cosmetic |
| HUD/dialog/red-coin icon | `hud.c:296`, `ingame_menu.c:1511,2136`, `area.c:112` | blink/animation parity | cosmetic |

**Offensive GT lever summary:** pause-buffer the parity of (a) LLL drawbridge `GT%8`, (b) Snufit/Pokey wobble phase before a bounce-chain, (c) Hoot regrab (save a full owl descent), (d) Chuckya `GT%50` refresh before a Wrong-Throw grab, (e) wind-floor `3.2+GT%4` push (stack GT%4==3 for max idle push).
**Defensive GT hazards:** odd-GT coin-counter display drift (100c *sound* spam changes lag frames on console!), drawbridge closing on you, swoop/snufit wobble into your path.

---

## 3. Master per-enemy / per-object RNG & GT catalog

Legend: **RNG calls** = exact C sites; **OFF** = offensive abuse (frame saves); **DEF** = defensive hazard; **SLOT** = slot-coupling lever (kills/sparing tunes Δ_mid for the 65,114-bit GPU shift-intersection; also per-frame RNG burn rate).

### 3.1 Goomba (`goomba.inc.c`) — RNG: walk brain only
- **RNG:** `:179` chase-reset timer `random_linear_offset(20,30)`; `:202` `random_u16()&3` → 75% turn / 25% jump; `:203` `obj_random_fixed_turn(0x2000)`; `:204` `random_linear_offset(100,100)`; `:207` `obj_random_fixed_turn(0x6000)`. Triplet spawner `:69-108` fully deterministic (500u circle, `:92-97`). Huge Goomba GP → **blue coin** handler `:60`; weak-attack "marks dead" bug `:305-314`.
- **OFF:** bounce-top kill → 3-call coin launch (`obj_behaviors.c:626-631`) aimed along travel vector (GPU mask predicate); **Chase Extension** (`:166-172` decomp comment; `Enemy_Manipulation.md:42`): wall/slope/goomba collision during chase extends pursuit — used in JRB to press the Blue Coin Block with a bounce (ABC); **Goomba Escort** (`Enemy_Manipulation.md:44-48`): two colliding goombas walk arbitrarily far from home — THI mainland without SDC (Dec 2022, −time on most THI stars).
- **DEF:** walk-into damage 1 (huge: 2, `:37-40` table); jump `:130-135` interrupts your line.
- **SLOT:** idle burn ≈2-3 calls per 100-200f per goomba + 3 per kill-coin. Killing goombas early removes their slow drip; triplet spawners churn slots (respawn-flag bits `:142-149`).

### 3.2 Bob-omb (`bobomb.inc.c`) — RNG: blink + fuse smoke = the big stream pump
- **RNG:** blink `curr_obj_random_blink` `:223-240` — 1 call/frame when idle (`:225`, `random_float()*100==0`, ≈0.998% per frame, matches `RNG.md:192`); fuse smoke `:284-286` **3 calls per puff**, puffs at `oBobombFuseTimer%8==0` (`:266-274`) then `%2` after 121 (`:267-273`); buddy blink `:431`. Fuse lit on chase start `:79-82`; fuse→explode at 151 (`:144-145`, held: `:190-195`).
- **OFF:** deliberate fuse-lighting = **RNG pump** (3 calls every 8 frames per bomb) to reach a target index without dust; exploding bomb drops 1 coin (`bobomb_spawn_coin` `:22-29`, 3-call window); launched bombs (kick `:51-57`) as weapons vs. other enemies (`bobomb_check_interactions` `:65-66` chain-explode).
- **DEF:** explosion knockback; chase `fv=20` (`:93`).
- **SLOT:** strongest per-frame civilian consumer in BoB/DDD-lobby contexts — **killing bombs before their fuse lights deletes ~1 call/frame + smoke bursts**; sparing them = free RNG cycling. `create_respawner` (`corkbox.inc.c:53-61`) keeps slots alive.

### 3.3 Koopa + Koopa the Quick (`koopa.inc.c`) — RNG: two low-rate sites
- **RNG (whole file, verified):** `:125` stopped→walk turn `yaw+0x2000*random_sign()`; `:137` walk countdown `random_linear_offset(30,100)`. Race logic (Koopa the Quick) is **path/distance/timer based, no RNG sites** (verified against the full-file inventory).
- **OFF:** shell-drop coins `koopa_shell.inc.c:22,30-33` (3-call scatter); race manipulation is **time-stop/distance** work (mirror `Time_stop.md:57` — 0.0 race time on all versions via airborne proximity textbox), not RNG.
- **DEF:** unshelled koopa chase steals your shell.
- **SLOT:** negligible burn (1 call per few hundred frames) — pure slot-count object.

### 3.4 Thwomp/Grindel (`thwomp.inc.c`) — RNG: two wait timers per cycle
- **RNG:** ground wait `rnd*10+20` (`:5`), rise wait `rnd*30+10` (`:32`) → **2 calls per cycle**.
- **OFF:** pin the 2-call window so the drop lands while you're already past (TTC "Stomp on the Thwomp" climb, BitFS/BitS/LLL grinders); a Thwomp cycle is a clean **Δ=2** offset tool.
- **DEF:** squish (blocks TTC shortcut shafts).
- **SLOT:** kill = −2 calls/cycle; visually the shake `:22-25` is distance-gated (no RNG).

### 3.5 Whomp / King Whomp (`whomp.inc.c`) — **RNG-FREE boss**
- **RNG:** none (verified 0 sites). King: health 3 (`:29`), dialog-driven `:31-33`, GP-on-toppled → damage `:145-158`; star `(180, 3880, 340)` `:232`. Minion: standing on face + GP → 5 loot coins `:179-181` (**25-call burst**), else 1 coin at Mario `:183`.
- **OFF:** 100% manipulable boss — the only "RNG" is your GP timing; loot burst is a fixed 25-call Δ.
- **DEF:** squish if under during topple (`:203` squish-action check).

### 3.6 Pokey (`pokey.inc.c`) — **RNG-FREE**, GT-driven
- **RNG:** none. **GT:** `:85-88` orbit `idx*0x4000 + GT*0x800` (pause → angle jump, decomp comment `:85`).
- **OFF:** head-kill → `oNumLootCoins=-1` → **blue coin** (`:115-118`); zero-detour head-kill on the run = deterministic blue coin (SSL 100c relevance). Death cascade order top-down `:126-135`.
- **DEF:** 5-part hitbox chain; parts orbit GT-locked into your path.
- **SLOT:** pure GT-phase object; kill order sets blue-coin drop frame exactly.

### 3.7 Fly Guy (`fly_guy.inc.c`) — RNG: branch + per-frame dive call
- **RNG:** idle fidget branch `:43` `(random_u16()&1)+2`; **fire-vs-lunge** `:72` `oBehParams2ndByte!=0 && random_u16()%2`; dive roll target `:104` — **evaluated every frame while diving** (`oVelY<0`) = ~1 call/frame.
- **OFF:** bounce-top → 2 loot coins (3-call scatter, tight); fire spit is deterministic pitch `:152-162` → predictable flame wall for lag/RNG burn (`flame.inc.c:9-13` adds 2 calls/spawn); **Fly Guy Manipulation & Size Manipulation** (`Enemy_Manipulation.md:66-70`) — re-enter angle-of-fire repeatedly to shrink scale arbitrarily (`:166-171` decomp bug comment) — BCA-grade object.
- **DEF:** fireballs on THI tiny/BoB; lunge `:77-81` into your line.
- **SLOT:** killing mid-dive removes the per-frame call; each alive diving Fly Guy is a ~60 calls/sec pump.

### 3.8 Moneybag (`moneybag.inc.c`) — RNG: one branch + big loot burst
- **RNG:** `:120` `(rnd*6)==1` → walk-around instead of re-jump. Death `:175-183`: `obj_spawn_yellow_coins(o,5)` at `:178` = **15-call burst**; JP: no vanish sound (`:153-155` ifdef).
- **OFF:** kill mid-jump for a tight 5-coin cluster (15 contiguous calls = single GPU mask window); bounce-top also works (`:46-49` → death action).
- **DEF:** hidden-disguise coin lures (`:218-238`) cost a detour if bounced.
- **SLOT:** sparing = 1 call per landing; killing = clean 15-call Δ.

### 3.9 Scuttlebug (`scuttlebug.inc.c`) — **RNG-FREE** (the transport king)
- **RNG:** none (verified). Lunge `oVelY=20` `:58`, lunge chase `fv=15` `:62`; death hop-back `fv=-10, vy=30` `:82-84`; spawner `:120-137` distance/timer based (500<d<1500, `oTimer>30`).
- **OFF:** **Scuttlebug Raising** (`Enemy_Manipulation.md:54`): deactivate during lunge → re-lunge from air → arbitrary height (WfRR "Watch for Rolling Rocks" platform reach). **Scuttlebug Transportation** (`:58-60`): hitting Mario makes the interaction point the new home → BBH/HMC ABC transport.
- **DEF:** 3 loot coins only on kill; spawner re-arms when you leave 1500 (`:133-136`).
- **SLOT:** fully deterministic — a pure *slot-count + HOLP-transport* lever, zero RNG cost. Ideal E2 pin partner (its coins still cost 3 calls each via the generic kill path).

### 3.10 Snufit (`snufit.inc.c`) — **RNG-FREE**, GT-bob
- **RNG:** none. **GT:** `:158` `oPosY = homeY + 8*coss(4000*GT)` (decomp comment `:153-156`: pause-manipulable). Bullets: 3-shot fan, `oTimer>=3` cadence `:99-115`, straight-line `obj_compute_vel_from_move_pitch(40)` `:194`.
- **OFF:** bounce-top → 2 coins (3-call scatter); bullet streams are dodgeable with GT parity pre-set.
- **DEF:** HMC/CotMC corridor bullets (`sSnufitBulletHitbox` `:20-30`); metal-bounce bullets `:195-203`.
- **SLOT:** zero RNG burn — the cleanest "civilian" filler object in HMC.

### 3.11 Swoop (`swoop.inc.c`) — **RNG-FREE**, GT-wobble
- **RNG:** none. **GT:** `:89-93` yaw/roll wobble. Dive trigger is pure distance `:82-88`.
- **OFF:** bounce-kill coins fully deterministic; wobble steered by pause parity.
- **DEF:** HMC/BitS ceiling ambushes.
- **SLOT:** zero-burn filler.

### 3.12 Boo / Big Boo / Boo Cage (`boo.inc.c`, `boo_cage.inc.c`) — RNG: spawn yaws + chase personality
- **RNG:** courtyard triplet init `:104` — `boo->oMoveAngleYaw = random_u16()` ×3 (3 calls at spawn, `:93-105`); chase-start personality `:417-419` — `oBooNegatedAggressiveness=-rnd*5`, `oBooTurningSpeed=rnd*128` (**2 calls per chase entry**, act_1 `oTimer==0` `:413-420`). `boo_cage.inc.c`: no RNG (verified).
- **OFF:** bounce chains (Boo Hyperspeed, mirror glitch sidebar `Enemy_Manipulation.md:103`); BBH 100c coin streams ride the generic 3-call scatter; Big Boo star spawns e.g. `boo.inc.c:604` `spawn_default_star(-1600,-2100,205)`.
- **DEF:** look-at intangibility `:144-149`; Big Boo contact damage.
- **SLOT:** 2 calls each time a boo re-enters chase (act_0↔act_1 ping-pong `:395-398`) — sparing boos keeps a periodic 2-call metronome you can model exactly.

### 3.13 Mr. I (`mr_i.inc.c`) — RNG: spin dir + particle cadence
- **RNG:** shared piranha-particle loop `:7-9` (VelY/FV/yaw = 3 calls/spawn); act_2 shoot schedule `:178` `rnd*50+50`, reset `:183`; **act_1 init `:201` `oMrIUnk108=rnd*20` → spin direction `±256` via its parity `:202-205`**; act_1 particle schedule `:220` `rnd*80`.
- **OFF:** small Mr. I death → **blue coin** (`cur_obj_spawn_loot_blue_coin` `:120`); big (BBH secret room) → star `(1370,2000,-320)` `:117`. Spin-direction pin = 1 call at activation.
- **DEF:** homing particles `spawn_mr_i_particle` `:42-51`.
- **SLOT:** particle cadence ≈1 call/80f idle, ≈1/50f active; killing stops the pump + frees the pupil (see Pupil Adoption below).

### 3.14 Enemy Lakitu + Spiny (`enemy_lakitu.inc.c`, `spiny.inc.c`)
- **RNG:** spiny cooldown `:147` `random_linear_offset(100,100)` (1 call per throw cycle); spiny turn `spiny.inc.c:91` `yaw + random_sign()*0x2000`.
- **Placement:** THI huge-island top (per `Object_adoption.md:15`) + held-spiny logic `:96-115`.
- **OFF/ABC:** **Spiny Adoption** (`Object_adoption.md:13-15`): kill Lakitu → new object in his slot adopts the spiny; spiny death decrements field 0x1B → THI giant Goomba becomes punch-killable (size 0); on a RR bob-omb respawner → respawns with butterfly/fish model.
- **DEF:** thrown spinies while crossing THI top.
- **SLOT:** 1 call per ~100-200f; Lakitu slot is a documented adoption target.

### 3.15 Spindrift (`spindrift.inc.c`) — **RNG-FREE**
- Geometric chase `:22-29`, hurt → reverse-hop `:30-38`. Bounce-top → 3 coins (3-call scatter). Zero-burn filler + deterministic bounce platform (SSL).

### 3.16 Heave-Ho (`heave_ho.inc.c`) — **RNG-FREE** thrower
- Throw: `fv=-45, vy=95` (`bhv_heave_ho_throw_mario_loop` `:17-22`) — free launch (LLL volcano, BitS skips). Chase accel profile `:43-60` deterministic; grab → act_3 `:101-105`.
- **DEF:** grab = lost control + throw (can be weaponized).
- **SLOT:** zero-burn; killing only frees a slot (3 loot coins on death).

### 3.17 Chuckya (`chuckya.inc.c`) — RNG: grab-escape fuse; GT: angle refresh
- **RNG:** `:146` `oChuckyaUnkFC = rnd*30+10` (re-grab fuse while holding you). **GT:** `:56` `GT % (s16)sp2C == 0` angle update (sp2C=50 far). Grab→throw: `fv=40, vy=40` (`common_anchor_mario_behavior` `:42`); escape `:150-163` (10 wiggles).
- **OFF:** throw as boost; death on wall/water/land `:185-192` → `obj_spawn_loot_yellow_coins(o,5,20)` `:189` = **25-call burst**. **Chuckya Wrong Throw** (`Chuckya_Wrong_Throw.md:19-27`): anchor point = Chuckya's HOLP (init at level load, updates when rendered); BCA-hide him, get grabbed → thrown at anchor → BitS HOLP teleport (Marbler).
- **DEF:** grabbed mid-line = fuse + throw off route.
- **SLOT:** 1 call per grab-escape; the 25-call death burst is a prime Δ lever before a pinned event.

### 3.18 Amp (`amp.inc.c`) — RNG: ONE init call
- **RNG:** circling amp init `:264` `oMoveAngleYaw = random_u16()` — the circle phase, decided once at spawn. Fixed amps (radius 0) & homing amps: no RNG (verified: only `:264` in file). Oscillation `:288`, `:312` deterministic.
- **OFF:** entry-seed pinning sets all amp phases at once (HMC/RR/LLL cage rings) — **single-call-per-amp mask**.
- **DEF:** shock damage radius while routing past.
- **SLOT:** zero ongoing burn — amp phase is a pure function of spawn-frame seed.

### 3.19 Skeeter (`skeeter.inc.c`) — RNG: turn/wait cadence
- **RNG:** lunge-end target `:85` `obj_random_fixed_turn(random_u16()%0x2000)` (2 calls: mod + sign); wait `:89` `random_linear_offset(0,30)`; far-walk wait `:112` `random_linear_offset(20,30)`; walk branch `:124-130` `random_u16()&3` + `random_linear_offset(100,100)` ×2. **GT:** wave anim `:169` `gGlobalTimer/6` (cosmetic).
- **OFF:** bounce-top → 3 coins; **Transport cloning pusher** (`Transport_cloning.md:15` — Skeeter is one of the 5 pusher objects!).
- **DEF:** lunge `fv=80` `:57` across water paths (DDD/LL water).
- **SLOT:** ≈2-4 calls per lunge cycle; a live skeeter is a steady metronome.

### 3.20 Bully / Chill Bully / Minions (`bully.inc.c`) — RNG: fountain coin yaw only
- **RNG:** `:196` only — minion lava-death coin `yaw = collisionAngle+0x8000 + rnd*1024`, `fv=10, vy=100` (`:193-196`), 1 call per coin. Big Bully → star `(0,950,-6800)` `:212` (+LL tumbling bridge spawn `:213-214`); Chill Bully → star `(130,1600,-4335)` `:210`; Chill death below y=1030 `:177-180`.
- **OFF:** **Bully battery** (`Bully_battery.md:21-45`): OOB bully + squish cancel → knockback speed compounding **3^n** (fast battery transfer ratio 3*73/53) — LLL "Elevator Tour in the Volcano" 0xA, BitFS 0xA theory.
- **DEF:** knockback interrupts (LLP lava platforming).
- **SLOT:** minions respawn → each lava-shove coin = 1 call; battery setups burn none (deterministic collision physics).

### 3.21 Bowser 1/2/3 (`bowser.inc.c`, `bowser_flame.inc.c`, `shock_wave.inc.c`) — RNG: attack selection
- **BitDW** `bowser_bitdw_actions` `:319-357`: `rand=random_float()` `:321`; reacting: <1500 → BREATH_FIRE else QUICK_JUMP (`:324-329`); post-react `rand<0.1` → DANCE (10%) else WALK (`:341-354`; JP branch `:350-354`).
- **BitFS** `:362-391`: reacting near <1300: `rand<0.5` TELEPORT vs SPIT_FIRE_ONTO_FLOOR (`:368-373`); far: CHARGE, but `500<dist<1500 && rand<0.5` → BIG_JUMP (`:374-379`).
- **BitS** `:396-414`: near <1000: `rand<0.4` SPIT_FLOOR / `<0.8` SPIT_SKY / else BREATH (`:399-406`); far `rand<0.5` BIG_JUMP vs CHARGE (`:407-410`).
- **Fire-split duration** `bowser_act_spit_fire_onto_floor` `:839-861`: `oBowserRandSplitFloor = rnd*3+1` (`:845`) — **but health<4 wedges forces 3** (`:842-843`, deterministic override!); flame spawn `:851`.
- Flames: `bowser_flame.inc.c:29,51-53,60,64-65,93,116,143-152,182-188,218-222` — heavy per-flame RNG (yaw/scale/speed), 1-3 calls per spawn.
- **OFF:** pin BitFS far-branch → BIG_JUMP (huge arena repositioning = charge bait you control); keep health ≥4 to keep splits steerable, or deliberately tank to <4 for deterministic split=3; BitDW dance-skip (10%).
- **DEF:** teleport-away wastes your setup frames; flame carpets block the grab approach.
- **SLOT:** 1 call per reaction + flame burn — Bowser phases are the cleanest "1-call decision" pins in the run (native `--trial-goal grandstar` now targets the grab directly).

### 3.22 Clam (`clam.inc.c`) — **RNG-FREE**
- Timer cycle: open at anim frame 25 (`:17-23`), close if `oTimer>150 && d<500` → action 1 (`:24-30`), bubble fan `-0x2000..0x2000 step 0x555` `:42-47` deterministic. Coin revealed on open (DDD "Chests in the Current" partner object).
- **SLOT:** zero-burn; a pure phase object.

### 3.23 Eel / Unagi (`unagi.inc.c`) — **RNG-FREE**
- Path/steering: `unagi_act_1_4` `:45-76` (cur_obj_follow_path), emerge cycle `:95-140` (lunge when `oTimer>60 && dist<1000` `:106-108`; approach `+10/f` `:99`).
- **OFF:** tail-touch star "Can the Eel Come Out to Play" — subobject `-4` touch → `spawn_default_star(6833,-3654,2230)` `:192-197`; fully deterministic timing (JRB ring star also pathed).
- **DEF:** body hitbox 150 (`:3-13`) shoves Mario.
- **SLOT:** zero-burn.

### 3.24 Sushi shark (`sushi.inc.c`) — **RNG-FREE**
- Circle `r=1700`, `oAngle += 0x80/frame` `:9-13`; wave trail cosmetic `:14-16`. Pure slot filler (JRB).

### 3.25 Klepto (`klepto.inc.c`) — RNG: dive/target cadence
- **RNG:** dive schedule `:68` `random_linear_offset(60,60)`; **target switch (Mario <2000 away) `:114` `random_u16()%3`**; target time `:135` `random_linear_offset(300,300)`.
- **OFF:** cap-steal at fixed points (`sKleptoTargetPositions`), deterministic circling radius/speed `:127-160`; star-steal form if `oBehParams2ndByte!=0` `:77-78`.
- **DEF:** dive steals your cap mid-line (SH whistle detour).
- **SLOT:** ~1-2 calls per 300-600f — low-burn, but the `%3` target is a discrete 3-way pin.

### 3.26 MIPS (`mips.inc.c`) — **RNG-FREE**, JP/US divergent
- No RNG sites. **JP:** gravity 2.5 (`:38`), fixed `oForwardVel=45` (`:134`); **US:** gravity 15 (`:36`), per-encounter `oMipsForwardVelocity` 40/45 (`:18,26,132`). Star: `bhv_spawn_star_no_level_exit(behParam+3)` `:197-199`.
- **OFF:** MIPS Clip (mirror `MIPS_Clip.md:9-45`): wooden-door clip then 30-star-door clip (Dom Dunc 2004); holdable for cloning/HOLP work.
- **SLOT:** zero-burn; held MIPS = the classic clone anchor (basement).

### 3.27 Cork Box (`corkbox.inc.c`) — RNG: underwater explosion bubbles only
- **RNG:** `:13-16` — 4 calls per explosion bubble (graphics). Respawner machinery `:42-61`.
- **OFF:** **Breaking-Disappearing Cork Box glitch** (`Breaking-disappearing_Cork_Box_glitch.md:9-25`): break + inactivity-despawn same frame → 3 coins + respawn → infinite coins (SSL 100c ABC; JP WF "Onto Tower 0x" alt; 255/999 coins BoB/WF/SSL).
- **DEF:** none (it's a tool).
- **SLOT:** break = 3 kill-coins + bubble burn when underwater.

### 3.28 Exclamation Box (`exclamation_box.inc.c`) — **RNG-FREE**
- Contents table `:15-31` (caps/shell/coins/1up/star); spawn contents with **Mario's yaw** `:111-117` (`sp1C->oMoveAngleYaw = gMarioObject->oMoveAngleYaw` `:116`) — deterministic cap placement! Contents cycle: box reforms after 300f `:139-142`.

### 3.29 Blue Coins — hidden (`blue_coin.inc.c`) & jumping
- Switch: GP on switch → recede 20/f `:72-83`, tick phase 200f + 40 blink (`:48-52,113-125`), coins expire at 240. **RNG-free**; blue-coin *loot* (Mr. I `:120`, Pokey head `:118`, huge-Goomba GP) uses `obj_spawn_loot_blue_coins` (`object_helpers.c:1644-1647`) → jitter 2 + init 3 = **5 calls**.
- **OFF:** instant GP press + route overlap; blue coin value 2 (`sHiddenBlueCoin` hitbox value 2 via `oDamageOrCoinValue`) — the THI/BBH/SSL/LLL 100c backbone.

### 3.30 Snow (`snow_mound.inc.c`, `sl_snowman_wind.inc.c`, envfx)
- Sliding snow mounds: **RNG-free**, spawn at `oTimer ∈ {64,128,192,224,256}` (`:34-43`), move −40/f `:6-8`, sink phase `:14-22`. SL snowman wind: dialog-gated blower `cur_obj_spawn_strong_wind_particles(12,3,0,0,0)` `:43` — **RNG-free**; the *particles* burn RNG (`wind.inc.c:24,28-29,37-38`) and spawn large on even / small on odd GT (`strong_wind_particle.inc.c:55`).
- **DEF:** the SL bridge wind pushes Mario off ("Snowman's Big Head"); wind-floor push `mario_step.c:209` = `3.2+GT%4` when idle (SL/TTM/CCM/BITS/RR/THI collision floors, verified).

### 3.31 Pendulums — BBH decorative vs TTC real
- **BBH decorative** (`decorative_pendulum.inc.c`): **RNG-free**, constant ±0x08 accel `:16-31` (clock under the TTC painting).
- **TTC** (`ttc_pendulum.inc.c`): RNG **only on RANDOM speed**: accel 13 vs 42 when `random_u16()%3!=0` (`:58-67`, call at `:63`), delay `random_linear_offset(5,30)` when `random_u16()%2==0` (`:70-71`); decomp bug note `:53-57` (fast vel can oscillate forever). **FAST setting = RNG-free** — the `423c748e` FAST=1 Pendulum Rocket (playbook: `−5,900f` vs climb, 20/20 RNG-free).

### 3.32 Seesaws (`seesaw_platform.inc.c`) — **RNG-FREE**
- Mario-driven pitch `:39-52`, spring-back `:53-62`; collision table BoB bridge/BitDW/BitS/RR/vcutm `:9-13`.

### 3.33 Carpets (RR magic carpets = track platforms, `platform_on_track.inc.c`) — **RNG-FREE**
- No `random_*` sites in the file (verified against the full inventory); carpet speed/waypoints deterministic; only the *sparkle/wave* side-objects burn RNG.

### 3.34 Clock / TTC entry (`clock_arm.inc.c`) — **RNG-FREE phase dial**
- Hand roll at painting-touch sets `gTTCSpeedSetting` (`:26-40`): `<0xAAA` STOP, `<0x6aa4` FAST, `<0x954C` RANDOM, `<0xf546` SLOW, else STOP. **Entry frame = phase dial** (no RNG at all).
- Per-setting RNG sites (RANDOM only, unless noted): pendulum `:63,:70`; elevator `ttc_elevator.inc.c:37-38` (`random_sign` + `random_mod_offset(30,30,6)`); 2D rotator `ttc_2d_rotator.inc.c:70-75` (`random_u16()&3` + `random_mod_offset(90,60,4)/(30,30,3)`); moving bar `ttc_moving_bar.inc.c:50,53,124`; treadmill `ttc_treadmill.inc.c:54` (`random_sign`); cog `ttc_cog.inc.c:46` (2 calls: `%7` TAV + sign, per `RNG.md:236-301` table); spinner `ttc_spinner.inc.c:24` (`random_sign`).
- **OFF:** FAST=1 → every machine RNG-free (the single biggest RNG-unpinning lever in the run); STOP for red-coin statics.

### 3.35 Bonus bosses & heavy movers (for completeness)
- **Wiggler** (`wiggler.inc.c`): wall-turn timer `:273` `random_linear_offset(30,30)`; calm-turn `:280-281` `±0x4000*random_sign` + timer `rnd*30..80`; enraged = pure chase `:275-276`. **Wiggler Hyperspeed** (`Wiggler_Hyperspeed.md:14`): low ceiling + repeated bounce. Health-OoB bug `:255-258` (US one-frame 113762.3 speed — fixed on EU).
- **Chain Chomp** (`chain_chomp.inc.c`): released-lunge yaw `oAngleToMario ± random_sign()*0x2000` `:291`; chain-sign GT%2 `:242`; GP stake ×3 → gate star (cutscene `:255-266`, lunge schedule `:272-294`).
- **Eyerok** (`eyerok.inc.c`): which-hand push `random_u16()&1` `:105`; approach type `random_u16()%2` `:224`; die → star `(0,-900,-3700)` `:124`. Rest deterministic.
- **King Bob-omb** (`king_bobomb.inc.c`): **RNG-FREE** (verified 0 sites — throw/escape/recover all timers); star `(2000,4500,-4500)` JP `:188` vs US offset-spawn `:185`.
- **Monty Mole** (`monty_mole.inc.c`): hole choice `:75` `rnd*numAvailableHoles`; emerge branch `:174` `random_sign()<0`. (HMC/CotMC moles.)
- **Others cited from the verified inventory** (exact lines, cosmetic/minor): fish `fish.inc.c:117-123,165-167,223-225`; bub/bubba `bub.inc.c:50-59`, `bubba.inc.c:139`; butterflies `butterfly.inc.c:6-7`, **triplet butterfly loot `%3`** `triplet_butterfly.inc.c:36` (which butterfly becomes the 1up/coins!); bird `bird.inc.c:41-42`; bowling-ball spawn odds `bowling_ball.inc.c:204,225`; boulder yaw `boulder.inc.c:63,68`; LLL volcano water-bomb cannon `water_bomb_cannon.inc.c:68-69`; bomp/sliding-platform phases `bomp.inc.c:6,62`, `sliding_platform.inc.c:22` (`oTimer = rnd*100` → **phase pin at level entry**); crazy box `jumping_box.inc.c:20,25`; tumbling bridge chunk delay `tumbling_bridge.inc.c:21`; bookend side `flying_bookend_switch.inc.c:281`; seaweed/castle-flag anim frames (cosmetic); ukiki taunts `ukiki.inc.c:68,73,225,258,302`; Yoshi roof home `yoshi.inc.c:49` (`rnd*3.99`).

---

## 4. GPU 65,114-bit shift-intersection coupling cheat-sheet

Event candidates ranked by mask cheapness (calls between E1 and E2 = Δ_mid you must dial by killing/sparing objects):

| # | E_k predicate | RNG budget | Best Δ_mid lever (verified above) |
|---|---|---|---|
| 1 | Goomba/Bob-omb/Moneybag kill-coin triple lands on travel vector | 3 calls/coin | spare the bombs (blink = +1/f) vs kill (−1/f); fuse smoke +3 per 8f |
| 2 | Chuckya/Whomp 5-coin loot burst scatter cone | 5 calls/coin (25 total) | pre-burst spare/kill of any bob-omb or diving fly guy |
| 3 | Fly Guy fire-vs-lunge branch | 1 call | kill before branch; dive roll −1/f while alive |
| 4 | Bowser BitFS far-branch BIG_JUMP | 1 call/reaction | flame burn between reactions (1-3/spawn) |
| 5 | TTC RANDOM pendulum 42-accel window | 1-2 calls/stop | dust 4/f outside TTC; inside TTC RANDOM nothing else calls |
| 6 | Amp circle phase (RR/LLL/HMC rings) | 1 call at spawn | pre-painting seed dial (RngLens `target_seeds`, level 6/16/26) |
| 7 | Boo chase personality (BBH 100c stream) | 2 calls/chase-entry | boo ping-pong metronome; kill between entries |
| 8 | Bowser fire-split = 3 (health <4 wedges) | **0 calls (deterministic override)** | no RNG needed — tank damage first |
| 9 | Triplet-butterfly loot pick (SSL) | 1 call (`%3`) | approach-frame pin |
| 10 | Monty mole hole pick (HMC 100c) | 1 call/hole-set | hole cooldown layout is deterministic |

**Stream-freeze anchors:** star spawn cutscene (`spawn_star.inc.c:50-52` time-stop), pause menu, time stop (J1.0). Use them to make Δ_mid piecewise-constant.

---

## 5. Master Glitch & Advanced Tech Tracking Table

Columns: `C Source | Exact RAM Signature | Venturi Facet/Directive Needed | 120★ EV | ABC EV | Status`.
EVs are **estimates** (marked `~`) — verify with `venturi_cli.py diff --rom jp` before banking. Status codes: `REF`=in US 7310M reference (mineable), `JP-OK`=legal on JP incumbent, `JP-ONLY`, `RESEARCH`, `PARITY`=emulator-vs-N64 risk, `N/A`=out of category.

### 5.1 Geometry / Collision

| Glitch | C Source | Exact RAM Signature | Venturi Facet/Directive Needed | 120★ EV | ABC EV | Status |
|---|---|---|---|---|---|---|
| Quarter-step wall clip (speed clip) | `mario_step.c` (4 substeps/frame; `ref/techniques/glitches.md:18-21`) | `fv/4` step > wall thickness+50 in one substep; wall cell-border miss | GA `fv>48` axis + `Tech::WallClip` corner-snap lens | ~0 (route already fast) | high | REF (BLJ spots in 2026 TAS, `timing.md:30-33`) |
| Quantum tunneling (wall seam) | `ref/techniques/glitches.md:28-34` (surface_collision projection seam) | float pos on seam fails both wall inequalities | 1-D position sweep lens (`0.05u` manifold snap) | ~50-200f (BoB gate/TTM wall/CCM seam) | med | RESEARCH |
| Misalignment (corner snap 78u) | `ref/ukikipedia/Misalignment.md:16-22` (int floor-detect vs float walls) | floor hitbox extends 1×1 past wall hitbox at convex corners | `Tech::CornerSnap` directive + ETA shaping for ledge shortcuts | ~10-50f/spot, several spots | high | RESEARCH |
| Pedro Spot (quarter-step cancel) | `Pedro_Spot.md:9-19` (floor≤160 under ceiling, 1-2u apart) | land-in-spot: quarter step cancelled yet "landed" → jump+GP allowed | static catalog facet `BucketPedroSpot`; RLB needs lava-boost action chain | 0 (no 120★ spot practical) | high (RLB BitFS/VCUTM list `Pedro_Spot.md:27-40`) | RESEARCH |
| Water seam (stand underwater) | `Water_seam.md:14-16`; waterbox edge-only collision | float-exact pos between flush waterboxes; no swim state | position-only lens, JRB/CG | ~0 | med | RESEARCH |
| Hangable-ceiling upwarp | `Upwarp.md:16-17` | jump into ceiling edge under higher hangable ceiling → snap to hang | `Tech::CeilingHang` snap lens | ~0-30f | med | RESEARCH |
| Ledge-grab clip | `ref/techniques/glitches.md:37-40` (`check_ledge_grab`, mario_step.c) | air step into wall, vy≤0, wall within 30 not 150 → floor 60 into wall → placed on it | `Tech::LedgeGrab` frame-precise lens | ~10-100f (WF tower alt) | high | REF (used in WF ABC notes) |
| N64 overlap-detection UB | `object_collision.c:22-26` (`sOverlapV0` comment) | after first hit in a pass, a miss can read stale `v0` as hit (N64 only) | **parity guard**: WASM sim must replicate N64 v0 semantics or enemy-contact frames diverge | 0 | 0 | **PARITY** — flag for `#211` invariance runs |
| TTC upwarp (unsolved) | `Upwarp.md:12-13` | unknown | — | unknown | unknown | RESEARCH (unsolved since Dota_Teabag) |

### 5.2 Actions / Movement (hyperspeed family)

| Glitch | C Source | Exact RAM Signature | Venturi Facet/Directive Needed | 120★ EV | ABC EV | Status |
|---|---|---|---|---|---|---|
| BLJ / LBLJ / SBLJ | braking/backward-accel actions (`ref/techniques/glitches.md:21` blj_ok) | negative `forwardVel` compounding per A-press; START every other frame (pause-buffered) | already native: GA `fv` axis + `--guide-m64`; `rephase_master.py` for act-select pads | large (already core) | core | REF (`timing.md:31-33`: 2026 TAS 1264 START edges) |
| Hyperspeed walking / grinding / punch/kick/slide-kick family | `ref/techniques/glitches.md` + `List_of_RTA_tricks.md` | sustained `fv` above action caps via repeated action cancels | `Tech::SpeedKeep` directive (avoid zeroing frames) | ~100-500f combined | high | REF |
| C^ hyperspeed | `C^_Hyperspeed.md:14-18` (slippery slope 0x13 + C-up) | first-person-entry accel while facing ±90° | slope-type lens `SURFACE_0x13` + C-up input directive | ~0-100f (BoB slope) | med | RESEARCH |
| 10k glitch | `10k_glitch.md:19-23` (braking mult `.92+(.01+v/10⁴)cos(dYaw)`) | braking on slippery slope with v≥20k → reflected −speed (−8× at 90k) | needs PU-speed staging facet | ~0 (no 120★ need) | situational | RESEARCH |
| Wind hyperspeed | `mario_step.c:191-222` (push `3.2+GT%4` idle; fv-scaled moving) | wind-floor push accumulates in idle/braking states | `Stage` filter on wind floors (sl/ttm/ccm/thi/bits/rr) + GT%4 parity pin | ~0-200f (THI/RR wind) | med | RESEARCH |
| Bully battery | `bully.inc.c` + `Bully_battery.md:21-45` (ratio 3·73/53, squish-cancel cap bypass) | OOB bully speed ×3^n per exchange; knockback cap bypass via squish state | object-distance facet + `Tech::SquishCancel` action chain | ~0 (LLL volcano alt) | high (LLL Elevator Tour 0xA, BitFS theory) | RESEARCH |
| Wiggler hyperspeed | `wiggler.inc.c:255-294` + `Wiggler_Hyperspeed.md:14` | ceiling-pushed bounce preserves/grows `fv` each frame | ceiling-height zone facet (arena sides) | ~0 | med | RESEARCH |
| Backward/forward shell hyperspeed | `Backward_Shell_Hyperspeed.md:14-24` | shell on steep slope → backward accel unbounded | slope facet + shell-ride action guard | ~0-100f (BoB/SL shell lines) | high (5 stars listed) | REF (SL/BoB shell strats known RTA) |
| Pedro RLB | (see 5.1 Pedro) | lava-boost landing in Pedro spot re-boosts from remote floor | lava-boost action + spot catalog | 0 | high | RESEARCH |
| Star bounce cancel | `spawn_star.inc.c:42-43` (30-frame linear flight → 1-frame overshoot = 1/30 dist), `:64-75` flight arc, `:78-89` bounce (vy 20→-10, below-home check) + `Star_Bounce_Cancel.md:9-24` | spawned star ends >600u below target → first bounce frame fails above-home check → bounce skipped (**41f**), 300-600u → 2f early | **new `StarSpawnHeight` facet**: flag star spawns with ΔY>600 into star-dance-exit overlap planning; pairs with `stars:N+COURSE:BIT` busy-frame goals | ~40-400f (≈10-20 spawnable stars × 41f) | same | JP-OK (deterministic geometry, no RNG) |
| Speed conservation / VSC | `Speed_conservation.md`, `Vertical_Speed_Conservation.md` | action-transition frames that skip the zeroing step | `Tech::SpeedKeep`/`Tech::VSC` directive pair | ~100-500f cumulative | high | REF |

### 5.3 Objects / Pool (HOLP, cloning, adoption, transports)

| Glitch | C Source | Exact RAM Signature | Venturi Facet/Directive Needed | 120★ EV | ABC EV | Status |
|---|---|---|---|---|---|---|
| Cloning (delayed grab) | `Cloning.md:59-123` (2-frame punch-grab window, VS-slot table), object `oHeldState`/slot refs | Mario holds a *slot*, not an object; new spawner loads inherit the grab (`oHeldState==HELD_HELD` + stale slot index) | object-slot-count facet (`BucketSlots`) + grab-frame directive; RngLens unaffected (clones stop updating → **stop burning RNG**) | ~0-100f (dup coins on 100c visits) | core (remote star collection `Cloning.md:181-187`) | JP-OK |
| Transport cloning | `Transport_cloning.md:11-15` (5 pushers: Goomba/Spiny/Wiggler/moving Koopa/Skeeter) | pushee goes to HOLP Y + avg XZ; pusher to avg XZ | HOLP-position facet + pusher proximity directive | ~0 | high (multi-object HOLP economy) | RESEARCH |
| Object adoption | `Object_adoption.md:11-19` (field 0x1B decrement on parent-slot reuse) | spiny death decrements *new* parent's `0x1B` (size/model fields) | slot-churn facet (THI lakitu zone) | ~0 | med (THI punchable giant goomba; RR bob-omb model swap) | RESEARCH |
| Scuttlebug raising | `scuttlebug.inc.c:26-118` (lunge `:53-66`, spawner radius `:124`) + `Enemy_Manipulation.md:54` | deactivation mid-lunge preserves `oVelY`; reactivation re-lunges from air | activation-radius zone facet + iterative-height directive | ~0 | very high (WfRR platform) | RESEARCH |
| Scuttlebug transportation | `scuttlebug.inc.c` + `Enemy_Manipulation.md:58-60` | Mario-hit sets home to interaction point | hit-frame directive + home-field tracking | ~0 | very high (BBH/HMC) | RESEARCH |
| Goomba chase extension / escort | `goomba.inc.c:166-172` (bug comment), `:184-193` | wall/edge/obj collision keeps chase state; target yaw keeps updating | collision-adjacency facet | ~0 | high (JRB blue-coin block; THI mainland `Enemy_Manipulation.md:48`) | RESEARCH |
| Fly Guy size manipulation | `fly_guy.inc.c:166-171` (timer-reset bug comment) | repeated out-of-angle resets shrink scale past regrow | angle-window directive | 0 | med | RESEARCH |
| Chuckya Wrong Throw | `chuckya.inc.c:15-43` (anchor throw `:42`), `Chuckya_Wrong_Throw.md:19-27` | anchor point = Chuckya's render-time position; thrown Mario spawns at anchor | camera-facing facet (BCA staging) + `GT%50` refresh pin (`chuckya.inc.c:56`) | ~0-200f (BitS HOLP skips) | high | RESEARCH |
| Breaking-disappearing Cork Box | `corkbox.inc.c:42-61` (respawner) + page `:9-25` | break frame == inactivity-despawn frame → 3 coins + respawn (no slot bloat) | timer-alignment facet (despawn countdown) | ~0 | high (SSL 100c core) | RESEARCH |
| Hat-in-hand / hands-free | referenced by `Breaking-disappearing_Cork_Box_glitch.md:11` and glitch sidebar `Cloning.md:320` (Action Bugs) | held-object state persists without a held object; Z-drops from anywhere | held-state guard facet | ~0 | high | RESEARCH (sidebar-verified only) |
| HOLP (held-object load position) | `Transport_cloning.md:13`, `Spawning_displacement.md:41` usage | Mario's held-object spawn coordinates latch while unrendered (blink `mario.c:1636-1640` pause-buffer trick) | HOLP-latch facet + pause-parity directive | ~0 | core | JP-OK |
| Time stop movement (J1.0) | `Time_stop.md:33-41` (proximity + holdable textboxes) | queued textbox sets time-stop flags while Mario airborne/free | dialog-object facet; ROM revision check needed | ~0-100f (0.0 Koopa races on all versions: `:57`) | high | **JP-ONLY (J1.0)** — verify our JP ROM revision |
| Spawning displacement | `Spawning_displacement.md:9-29` (JP exclusive) | 1-frame platform displacement at level exit overwrite → displaced spawn | exit-while-standing-on-moving-object facet | ~100-300f (TTC re-entry ×3 in 120★, `:23-29`) | core (3 A-presses saved) | **JP-ONLY** — incumbent advantage vs US ref! |
| Teleport/platform-release displacement | `Spawning_displacement.md:33-41` | cloned teleporter/moving platform moves during warp → displaced arrival | clone-staging facet | ~0 | med (WDW teleport; WF vertical PU `:41`) | RESEARCH |

### 5.4 Warps / Death Exits / Star-Overlap

| Glitch | C Source | Exact RAM Signature | Venturi Facet/Directive Needed | 120★ EV | ABC EV | Status |
|---|---|---|---|---|---|---|
| Star Dance Clip (SDC) | `Star_Dance_Clip.md:9-33` (star-grab → dance action can ledge-grab) | star-dance action inherits ledge-grab capability from dive-recover-adjacent states | dance-ledge proximity facet | ~100-300f (CCM 100c slide chain `:30`) | core | REF |
| Death exits / death-plane skip | playbook `:14` (`ACT_FALL_AFTER_STAR_GRAB` death-plane skip) | star-grab freefall exits past null-floor OOB before death plane | exit-frame facet on star-grab fall | ~0-50f (course-exit shortcuts) | med | JP-OK |
| MIPS Clip (30-star door) | `MIPS_Clip.md:9-45`; `mips.inc.c` (JP gravity 2.5 `:38`, fv 45 `:134`) | held MIPS clips through door hitbox via punch-grab position | door-clip lens (wooden door staging `:27`) | 0 in 120★ (stars already ≥30) | 0/1★ cats | JP-OK |
| Remote star collection (cloned star) | `Cloning.md:181-187` | spawned star cloned via loading zone; collect at HOLP | star-slot facet + `STAR_DANCE_EXIT` busy-frame goal (`stars:N+COURSE:BIT`) | ~0 | high | RESEARCH |
| 100-coin star overlap | `interaction.c:754-756` (star on collect frame) + `spawn_star.inc.c:50-52` (time-stop freeze) | star spawn freezes objects; collect-frame = trigger frame | coin-count facet: pre-collect 99 at door/warp overlap; RngLens pin streams | ~0-200f (skip dance via exit overlap) | med | JP-OK |

### 5.5 Camera / Menus / Audio / System

| Glitch | C Source | Exact RAM Signature | Venturi Facet/Directive Needed | 120★ EV | ABC EV | Status |
|---|---|---|---|---|---|---|
| Pause buffering (GT parity + input insert) | `game_init.c:352,414,709` (GT++ while paused); `techniques/timing.md:15-37` | START-edge inserts non-updating frames; GT parity flips | already modeled (rephase/pad tools); add explicit `GT%N` parity objective where it matters (drawbridge/snufit) | ~50-200f (drawbridge ±7f each LLL visit; Hoot regrab) | med | REF (2026 TAS: 1264 START edges `timing.md:30`) |
| Menu Timer Storage | `Menu_timer_storage.md:9-31` (shared scroll timer, restart-at-8 rule) | scroll timer ≥10 → 2-option scroll in 2f | menu-frame facet (save-screen routing + camera switch) | ~1f/camera-switch + save-screen consistency | same | JP-OK |
| Behind Camera Anywhere (BCA) | staging requirement in `Chuckya_Wrong_Throw.md:21`; `techniques/timing.md` (camera section) | object unrendered while still updating | camera-visibility facet (anchor/Wrong-Throw staging) | ~0 | med | RESEARCH |
| Text redirection | `Text_redirection.md:14` (textbox → idle action, speed conserved, joystick re-aims) | idle-action speed redirect on textbox close | textbox-proximity facet + angle-snapping directive | ~0-100f (Secret Aquarium line; high-speed turns) | med | JP-OK |
| Double red coin sound (JP) | `Double_Red_Coin_Sound_Glitch.md:9-13` | sound-spawner unload on same frame sound ends → restart sound (JP only) | lag-frame alignment facet | 0 (cosmetic) | 0 | JP-ONLY (cosmetic) |
| Camera lakitu phase | `camera_lakitu.inc.c` (no RNG; GT-driven) | camera lag affects `oDistanceToMario` sampling of enemies | camera-phase facet for render-gated behaviors (Wrong Throw) | ~0 | med | RESEARCH |

---

## 6. Venturi tooling cross-map (how to act on this atlas)

| Finding | Tool / flag |
|---|---|
| Pre-painting entry-seed pin (Amp phases, Goomba turn parities, bomp/sliding-platform phases `rnd*100` at init) | `RngLens target_seeds` on a **pre-painting (level 6/16/26)** lens; dial with `tools/rng_reorder.py`, `mine_toggle_bank.py`, `rng_composer.py` |
| 65,114-bit multi-event masks (§4 table) | `tools/gpu_matrix/` + `tools/tas120_explore/rng_toggles/` on `:18099` (start sidecar if down) |
| TTC FAST=1 unpinned route | `--guide-m64` FAST-entry guide; stage filter `gTTCSpeedSetting==TTC_SPEED_FAST` (playbook `423c748e` precedent) |
| Star spawn height → bounce cancel EV | `--trial-goal stars:N+COURSE:BIT` busy-frame form + new `StarSpawnHeight` facet (see `ALGO_PROPOSAL.md`) |
| Bowser 1-call attack pins | native `--trial-goal grandstar` (`fcd2fdc`) — no more 743f overshoot |
| JP-only Spawning Displacement mining vs US ref | `venturi_cli.py diff --rom jp` per-visit on TTC visits; `Route::guide_anchor` phase-aware BBH analog for TTC re-entry |
| N64 v0 overlap UB parity | `venturi_cli.py invariance FILE --at F --until F --trials 20 --mode both --report-coins` around enemy-contact frames |
| Post-run proof | `venturi_cli.py verify FILE --rom jp --expect-stars 120 --expect-grand-star` |

## 7. Open questions (next-slot actions)

1. **TTC spawn-displacement re-entry** (JP-only): measure exact 3-visit EV vs current incumbent route with `status --visit` + `diff`.
2. **Star bounce cancel census**: enumerate incumbent star spawns with ΔY>600 (geometry-only, no RNG) → direct 41f each.
3. **Amp/goomba/bomp init-phase pinning**: one RngLens target_seeds pre-painting may set several course-entry phases at once — GPU mask the joint predicate.
4. **Bowser BitFS BIG_JUMP pin** (1 call) vs BitS `rand<0.5` far-branch: both are single-call dials now that `--trial-goal grandstar` exists.
5. **Chuckya 25-call death burst** as Δ_mid dial before 100c coin-triple pins.
6. **J1.0 time-stop** applicability on our JP ROM (revision check) — 0.0 Koopa races.
7. **`object_collision.c` v0 UB**: confirm WASM sim matches N64 stale-v0 semantics or flag every enemy-contact invariance run.

---

*Audit complete: 215 direct RNG sites + 44 GT sites inventoried; 40+ enemies/objects catalogued; 50+ glitches tracked. All C citations verified this session; all Ukikipedia claims from the local mirror.*
