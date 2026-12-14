---
name: sm64-engine-physics-jp-us
description: Reference for the SM64 engine mechanics that matter for TAS search and stitching in this repo: quarter-steps and 65536-unit parallel universes, slide velocity carry, landing-stop zeroing, water-punch past the swim clamp, death-plane vs out-of-bounds exits, object-slot and RNG behaviour, TTC clock speeds, camera selection flags, plus every VERSION_JP vs VERSION_US difference verified live in this project. Use when a JP port of a US trick fails, when a replay drifts on one ROM only, or before designing a directive or lens that depends on physics details.
---

# SM64 Engine & JP-vs-US Physics Reference

Facts marked **(verified)** were measured live on the JP/US WASM cores in this repo. Everything else is decomp knowledge; confirm it with `tools/venturi_cli.py inspect` / `diff` before relying on it. The source paths refer to the SM64 decomp (`src/game/...`).

## 1. Time, RNG, boot

- One `.m64` input = one game frame (30 Hz). In our WASM, `gGlobalTimer == frame + 1` from power-on **(verified)**.
- **Boot:** JP takes **1,579** frames to the first controllable frame on the optimal boot, US **1,646** (`jp_core.boot_us_and_jp`) **(verified)**. JP-vs-US diffs therefore start at `--from-a 1646 --from-b 1579`.
- **RNG** is `gRandomSeed16`, a 16-bit LFSR-like sequence with a **cycle of 65,114 values**. Positions are compared as indices on that cycle ("t" in board posts, e.g. `+261t`). Anything that calls `random_u16()` advances it: dust particles, sparkles from coins, Goomba/Fly Guy AI, Bob-omb fuses, TTC `RANDOM` platforms, Pokeys. Mario standing in `ACT_IDLE` with no particles consumes **zero** RNG, which is how timer-only waits ("GT waits") work without touching RNG.
- **Mod-4 parity:** many hub actions advance RNG in multiples of 4. In `L6A2`, dust/GP/dive/slide-kick all advance it by `0 mod 4` **(verified)**, so a target seed with the wrong parity cannot be reached by those dials. The fix is to change the parity *before* the hub (see the stitching skill).
- **`#211` invariance** checks whether a segment cares about RNG or GT. Run `tools/venturi_cli.py invariance --mode rng|gt|both`.

## 2. Movement core

- **Quarter-steps.** Ground and air movement apply `vel/4` four times per frame, with a collision check on each quarter-step. A wall hit on quarter-step k stops only the remaining steps. Two versions with identical pre-frame state can diverge *inside* a frame when one quarter-step meets a boundary the other grazes **(verified on JP vs US in a wall-kick case; the divergence was in the quarter-step collision)**.
- **Parallel universes (PUs).** Collision truncates positions to `s16`, so geometry repeats every **65,536 units** in X/Z. Moving exactly one PU per quarter-step needs `|speed| ≈ 4 × 65,536 = 262,144` ("QPU" speed). Smaller hyperspeeds move between PUs only if a quarter-step lands on a floor in that PU. Lenses that key PU indices must cap them, as the swarm learned: anti-bloat `|pux|,|puz| ≤ 16`, otherwise runaway `(169,169)` PU flights flood the archive.
- **BLJ / hyperspeed** builds negative `forwardVel` by repeated long jumps against a slope or step. A negative speed with the stick held back keeps growing. `Z + C_UP` on flat ground reverses about −400 into +350 in one frame (`ACT_CROUCH_SLIDE → ACT_BRAKING`) (from TAS analysis, `docs/TAS_BUTTONS_AND_TRICKS.md`).
- **Slide velocity carry.** Sliding actions (butt, stomach and dive slide, crouch slide) move by `m->slideVelX/Z` and `slideYaw`. These **persist across level warps** together with `sSelectionFlags` (`docs/JP120_VISIT_MATRIX.md`). A slide-speed exit through a warp keeps its speed, so lenses for such tricks must separate diagonal from pure-axis slide velocity, or an accidental `-Z` fall evicts the real `(+786k,+786k)` exit.
- **Landing-stop zeroing.** `ACT_*_LAND_STOP` (`0x0C00023x`, e.g. `0x0c000232` after a long jump or dive slide) set `forwardVel = 0` on the same frame they start **(observed)**. A directive that expects carried speed after landing must jump *before* the stop action (from the `*_LAND` frame).
- **Forward side-flip.** At `fv ≥ 16`, reverse the stick for 1 frame (`ACT_TURNING_AROUND`), then press A with the stick forward. `ACT_SIDE_FLIP` snaps `faceAngle` to the *current* stick: `vy = 62`, peak about +450u, at a cost of 1 ground frame (`docs/TAS_BUTTONS_AND_TRICKS.md`).
- **Jump height needs A held.** Releasing A while rising cuts vertical speed. A 1-frame-A jump peaks only about +90u, while held A gives far more **(verified: 1-frame jump apex +90u on THI)**. Scripts that "press A once" to reach a ledge will fail.
- **Wall kicks.** Hitting a wall in the air enters `ACT_AIR_HIT_WALL`. Pressing A in its short window wall-kicks. Back-to-back first-frame wall kicks and pause-buffered A resets appear in 7310M (`docs/TAS_BUTTONS_AND_TRICKS.md`).
- **Backward `C_UP` uphill deceleration (`ACT_DECELERATING`).** Moving uphill backwards (`fv <= -16.0`, facing downhill) on a non-slippery slope and pressing `U_CBUTTONS` with neutral stick enters `ACT_DECELERATING (0x0400044A)`, losing an exact **`1.0 u/f`** instead of full uphill slope deceleration **(verified live on `ny=0.943`, `fvs = [-29.0, -28.0, -27.0, ...]`)**.
- **Airborne `ACT_WALKING` via `ACT_FINISH_TURNING_AROUND`.** In `mario_actions_moving.c`, `perform_ground_step` returning `GROUND_STEP_LEFT_GROUND` sets `ACT_FREEFALL`, which is immediately overwritten back to **1 frame of midair `ACT_WALKING (0x04000440)`** if `is_anim_at_end(MARIO_ANIM_TURNING_PART2)` triggers on that exact ledge-exit frame (enables midair door opens / grounded actions off cliffs) **(verified live off WF `X=440` plateau: `y=3584.0`, `floor_y=2560.0`, `fv=19.03`)**.
- **`find_floor` vertex-1 (`v1.y`) overshadowing & 1u misaligned corners.** `find_floor` compares triangles using integer `(x, z)` half-plane tests (creating `1u` seam gaps between steep slopes — **16 verified on live TTM `L36`**) and checks `v1.y` / `s16` floor-height truncation (creating `1×1u` away-from-origin flat-corner snap pockets outside wall collision — **47 corners verified on live TTM `L36`**).

## 3. Water

- The swim-up clamp keeps a swimming Mario at or below `water_level − 80`. **`ACT_WATER_PUNCH` (B underwater) against a steep bank climbs past that clamp** (e.g. to y ≈ −145 when the clamp is −161 in the Castle moat) **(verified, VCutM basement SBLJ work)**. Follow it with `Z` and the stick aligned to facing → `ACT_CROUCH_SLIDE`, which restores slide velocity.
- Airborne `ACT_WATER_JUMP` must never press Z (a mid-air ground pound breaks the trick).

## 4. Exits, deaths, cutscenes

- `ACT_FALL_AFTER_STAR_GRAB` (`0x1904`) belongs to `ACT_GROUP_CUTSCENE` (intangible), so `check_death_barrier()` **skips `SURFACE_DEATH_PLANE`** during a star grab. Falling onto a death plane while grabbing does *not* death-exit **(verified, `docs/SEGMENT_REORG_TIMESAVES.md`, interaction.c/mario.c refs)**. Legal fast exits instead: `m->floor == NULL` OOB, arming `WARP_OP_DEATH` within about 20 frames *before* the grab, 0 HP, or instant quicksand.
- Star dance actions: `0x1302` exit, `0x1307` no-exit (100-coin and other no-exit stars), `0x1303` water. Grand Star = `ACT_JUMBO_STAR_CUTSCENE 0x1909` in level 34.
- Dialog actions: `0x20001306` NPC dialog, `0x20001305` automatic, `0x1308` sign, `0x130A` waiting.

## 5. Objects, slots, spawns

- 240 object slots at `gObjectPool + i*0x260`. Spawns pop the head of **`gFreeObjectList`** and despawns push slots back (LIFO stack linked via `Object.header.next` at offset `+0x60`; `obrrt_core::read::read_free_object_stack` recovers exact `VS1..VSk` without ROM-specific symbols — **`13/13` live spawn matches verified**). Example: freeing a Bob-omb explosion slot at the right frame restores the exact allocation, so a later star spawns in the same slot as in the reference (TTC `S6`) **(verified)**. Always find objects by behaviour plus position, never by slot.
- **1-Up flicker visibility overwrite (`set_object_visibility(o, 3000)`).** `cur_obj_enable_rendering` / `set_object_visibility` clears `OBJ_RENDER_INVISIBLE` whenever Mario is within `3000u`, which can re-enable visibility of despawning/flickering 1-Up mushrooms across frames (used in ABC/glitch routing).
- **Delayed-grab star cloning** (TTM/TTC, `bhvStarSpawnCoordinates` held about 104-106f) and other clone/dupe glitches are listed in `docs/COIN_ROUTING_ARCHITECTURE.md` §2.
- **`gMarioCurrentRoom` persists across warps.** Leaving HMC from room 4 makes `boulder.inc.c` spawn a **phantom boulder** on the next HMC entry (V041). Running a visit that ends in a different room first (V042, room 6) clears it **(verified)**.
- **100-coin star** spawns at Mario's position when the 100th coin is collected, so hold coin 99 until you stand where you want the star (e.g. next to the next star or the exit).
- **Huge Goomba (THI):** hurtbox radius about 220u, ground-pound shockwave kill radius about 325-340u. Stop at < 325u and press A, A, Z to kill cleanly in 50-77f; walking inside 275u at speed knocks Mario back **(verified)**.
- **`!` boxes** use `INTERACT_BREAKABLE (0x200)`. behParams 2nd byte = contents (`9` = 1-up, `10+` = star). They are not enemies and give no coins unless the contents byte says coins **(verified, THI)**.
- **Koopa the Quick** waits frozen until Mario approaches. His race start is relative to Mario's talk frame, not the global timer **(verified, THI)**. His race lasts about 613-625f, and `flag_won` is decided by who reaches the flag first.

## 6. Level-specific timers

- **TTC clock:** `bhvClockMinuteHand` rotates `-0x180`/frame, a period of exactly **170.67 frames**, and pauses while `gMenuMode == 2` (Save & Continue) **(verified)**. The minute-hand position at entry picks `gTTCSpeedSetting`: `0` slow, `1` fast, `2` random, `3` stopped. `RANDOM` makes cog/platform angles RNG-dependent from entry, which breaks restitching unless the RNG is matched. `FAST`/`STOPPED` runs are RNG-free (`Stage.key_ttc_speed` keys it).
- **LLL/HMC/JRB/SL timing stars** often depend only on the global timer phase (pure GT waits, no RNG).

## 7. Camera & stick

- The stick is **camera-relative**: the same `(sx, sy)` moves Mario in a different world direction when the camera yaw differs. Splices across different camera states need stick remapping. `solve_v077_fast.exact_remap_pad` remaps a pad to the live camera yaw.
- **`sSelectionFlags`** (`sf`, camera mode: Lakitu vs Mario cam, `sf=0` vs `sf=4`) persists across warps and changes camera behaviour, and therefore input meaning. A segment recorded with `sf=4` replays differently after a prefix that leaves `sf=0`. Check it at every splice. `R_TRIG` snaps between Lakitu and Mario cam, and human TASes also hold it to freeze the camera during PU travel.
- **Raw stick deadzone:** values within ±7 count as 0, and the magnitude saturates at an adjusted 64. `L` has no gameplay effect. C-button 2-frame bursts in human TASes are N64 lag reduction and do nothing headless (`docs/TAS_BUTTONS_AND_TRICKS.md`).

## 8. VERSION_JP vs VERSION_US (verified in this project unless the row says "reported")

| Area | JP behaviour | Impact / workaround |
|---|---|---|
| Boot | 1,579f vs US 1,646f | Align diffs and grafts at these frames |
| Dialog time-stop | JP lacks the US dialog-time-stop fix; `TIME_STOP_DIALOG (0x42)` stays set about 4f longer after a dialog (V040 CotMC red coin #4) | Hold neutral until `(time_stop & 0x42) == 0`, then continue the US inputs |
| Dialog length | JP `DIALOG_13` (seen right after a no-exit star such as the 100-coin star, in BBH MGR and TTC) costs about **+11..13f** vs US (BBH MGR +11f entirely from it) | Budget the frames; no way to skip it |
| BBH tilting trap platform (V027 East Tilter) | `#ifdef VERSION_JP` `bhv_bbh_tilting_trap_platform_loop` reverses pitch when Mario jumps off (y differs 787.2 vs 782.9 one frame later) | A JP-specific 101f bridge replaces the US route there |
| Wall collision / quarter-steps | Same pre-frame state can stop at a boundary on JP that US grazes and wall-kicks off (verified on one wall-kick case; V096's x≈307 wall forced a lower JP route, as reported on the board) | Re-solve locally on JP; don't expect the US inputs to carry over |
| Star spawns (reported, V065) | A JP star appeared "bare" (different spawn/cutscene timing than US), as reported on the board; not re-verified here | Locate the star live (`jc.scan_jp_objects`) instead of hard-coding the US position or timing |
| RNG | Same generator and cycle on both; values diverge as soon as any RNG consumer differs | Dial JP RNG to the US target seed at choke points (see stitching skill) |
| `numCoins` `999` cap bug | JP copy-paste bug writes `gMarioState->numLives = 999` instead of capping `numCoins` at 999 (fixed in US) | On JP, coin count can exceed 999 and wrap `s16` at 32,768 / 65,536 |

When you find a new difference, add a row here with the visit ID, the frame, and how you verified it (`venturi_cli.py diff --rom-a us --rom-b jp ...` output).

## 9. Quick verification snippets

```bash
# compare JP vs US around a suspected physics difference
python3 tools/venturi_cli.py diff us.m64 jp.m64 --rom-a us --rom-b jp --from-a 94628 --from-b 133074 --max-frames 400 --fields pos,action,fvel
# state + nearby objects at a frame
python3 tools/venturi_cli.py inspect jp.m64 --frames 133500 --objects --radius 1500
```
RAM addresses for JP/US are in `../venturi-replay-analysis/references/ram_map.md`.
