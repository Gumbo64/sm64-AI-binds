# BitFS 0xA (JP): upper-deck audit and bully speed-transfer milestone

Branch `fable/bitfs-0xa-upper-deck-physics`. Source paths are relative to
`/workspaces/sm64-combined/sm64-binds/sm64-port/`. Frame F is the state after F inputs.

## Verdict

**No zero-A route from the lower level to the `y = -1279` deck, elevator slot 75 or `L33A1` exists yet, and this branch does not find one.**
Every ordinary mechanism is bounded below the deck or stops 112 units short of it (table in "Track 1").
The bully chain is real in the C code, but its speed is clamped in the same frame it is granted, and nothing in the chain adds height.

What this branch does establish:

* A complete map of the static and dynamic collision between the lava and the elevator top, with the exact shortfall of each candidate route.
* The exact bully speed-transfer law, ported to Rust and matched against five live power-on hits.
* A zero-A receiver directive that takes a full-speed bully charge in a chosen direction, proven live from power-on and exported as a verified movie.
* C-level answers to the three "Track 2" questions, including what `ACT_SQUISHED` keeps and what it destroys.

I could not confirm what the community route actually is from anything in this repository.
The decomp itself names "bully battery" in two comments (`mario_step.c:72`, `interaction.c:462`), so the speed mechanism is not folklore. The rest of the "FST + squish cancel + PU" chain below is my derivation from the code, and its last link (height) is missing.

## Newly proven live (JP WASM, power-on, 0 A presses in BitFS, zero RAM edits)

All in `engine/tests/bitfs_0xa_upper.rs`; 4 tests pass.

| Test | Movie | Result |
|---|---|---|
| `live_bully_hits_match_the_transfer_model` | `v9_bully_pole_f4251_jp.m64`, `v6_bully_recovery_f3857_jp.m64` | Model reproduces 4 hits: Mario's end-of-frame speed within 0.01, yaw within 3 units, position within 0.5, and the bully's next step within 0.01 |
| `live_receiver_takes_a_full_charge_toward_the_bridge` | new `v11_bully_fst_f3876_jp.m64` | Receiver directive braces to `fv = 0`, takes a 74.875 u/f transfer toward the bridge at f3876, HP unchanged |
| `live_idle_keeps_vertical_speed_until_walking` | `v9_bully_pole_f4251_jp.m64` | `ACT_IDLE` holds `vel[1] = -34` for over 100 frames; the first walking frame zeroes it |
| `live_pole_top_is_above_the_deck_but_inside_the_shaft` | `v5_pole_top_f3703_jp.m64` | Handstand at `(3890, -1149, 266)`: 130 above the deck floor, 112 from its nearest edge, floor below is `-2042` |

The five measured hits (the fifth is the receiver's own):

| Frame | Mario before | Raw transfer | Live `fv` after | Discarded by clamp |
|---|---|---:|---:|---:|
| v6 f3813 | ledge climb, `fv 0`, bully in its 3 u/f turn | -11.280 | -10.152 | 0 |
| v9 f3794 | walking at 32.25 | 41.014 | 28.800 | 9.014 |
| v9 f3873 | idle | 75.198 | 28.800 | 43.198 |
| v9 f3918 | idle | 75.204 | 28.800 | 43.204 |
| v11 f3876 | idle (receiver) | 74.875 | 28.800 | 42.875 |

`v11_bully_fst_f3876_jp.m64` is in `/workspaces/sm64-combined/sm64-AI-binds/venturi/runs/bitfs_0xa/` (outside Git).
`venturi_cli.py verify ... --rom jp --expect-stars 0` returns `RESULT PASS`: ends `L19A1`, `action 0x00020465`, `pos (2651.578, -2764, 434.01)`, 2 coins.
3,876 samples, 0 A presses from sample 2960, SHA-256 `9405999a7bc66ddd556787278b63ea1501c61d2902a2bdc88bfc49ce94250805`.
It is the first 3,822 inputs of `v9_bully_pole` followed by 54 frames played by the directive. HP is `0x580`, inherited from that prefix's one lava boost.

## Geometry between the lava and the elevator top

From `levels/bitfs/areas/1/collision.inc.c` (829 vertices, 1,215 triangles) and `levels/bitfs/script.c`.

**Lower level.** Lava is one `SURFACE_BURNING` sheet at `y = -3071`. The static walkable floors, west to east:

| Floor | `y` | `x` | `z` |
|---|---|---|---|
| Start | -2764 | -7986..-7065 | -511..512 |
| Start ramp | -3071..-2764 | -7065..-6041 | -306..322 |
| West block and slopes | -3071..-2661 | -4607..-3993 | -613..307 |
| Track-end shelf | -3020..-2866 | -921..0 | -306..922 |
| Ramp complex | -2764..-2149 | 768..3072 | -2211..471 |
| Bully platform | -2764 | 2048..2662 | -347..881 |
| Bridge (under the elevator) | -2764 | 2662..3072 | 61..471 |
| Goomba platform | -2917..-2764 | 3072..6298 | -347..881 |
| Pole base | -2042 | 3839..3941 | 164..369 |
| Seesaw rests | -2042 / -2196 | 4967..5273, 6299..6401 | 164..369 |
| East platform | -2149 | 6912..7526 | -40..573 |

The highest static floor in the lower level is `-2042`. Every low floor edge has a full-height wall down to the lava; none is open.
A roof at `y = 0` covers `x -7525..4915`, under the upper lava sheet at `y = 205`.

**Dynamic objects in the lower level.**

| Object | Home | Reach |
|---|---|---|
| Track platform (`bhvPlatformOnTrack`) | path `x -5744..-608`, `z 0` | top about `-2866` (model is 205 tall) |
| Tilting pyramids ×2 | `(-1945, -3225, -715)`, `(-2866, -3225, -715)` | top `-2918` level; no side walls |
| Sinking platforms | `(1126, -3065, 307)` | ridges `-3009`, sink 47.3; floors only |
| Seesaw 73 | `(4454, -2226, 266)` | box `x ±512, y 26..179, z ±307`, pitches about X; corner at most 355.4 above the pivot, `-1870.6` |
| Seesaw 72 | `(5786, -2380, 266)` | corner at most `-2024.6` |
| Cage platform + pole | `(6605, -3071, 266)` | top `-2917`, sinks 244 |
| Pole 67 (`bhvPoleGrabbing`, param `0x52`) | `(3890, -2043, 266)` | hitbox 820 tall; hold tops out at `-1323`, handstand `-1149` |
| Bully 27 (`bhvSmallBully`) | `(2340, -2764, 580)` | chases only while Mario is within 1,000 of its home |

**The deck is a closed room.** Floor `y = -1279` over `x 3379..4403, z -204..819`, 51 thick (ceiling `-1330` underneath).
Walls rise to `-665` on all sides; a `SURFACE_HANGABLE` mesh ceiling at `-665` covers it.
Its only openings are the pole shaft (`x 3738..4045, z 154..461`) and the west ramp, which climbs to `-1125` at `x = 3072`.

**Elevator slot 75** (`bhvActivatedBackAndForthPlatform`, param `0x029F`) has its home at `(2867, -1279, 307)`: top `-1125`, `x 2663..3072`, `z 103..512`.
`activated_bf_plat.inc.c` clamps its offset to `[0, 50 × 31 − 12 = 1538]`, so it only ever moves up from home, to a top of `+413`. It starts when Mario stands on it.
Its four side faces overhang (bottom ±183, top ±204), so they classify as ceilings: it has no walls.

**Warp.** `bhvWarp` at `(6735, 3681, 99)`, node `0x0B` → `LEVEL_BOWSER_2`. The death warp node `0x0C` at `(5886, 5000, 99)` is unreachable by dying: every BitFS warp node is `WARP_NO_CHECKPOINT`, so `check_warp_checkpoint` never redirects.

## Track 1: every direct route, and where it stops

| Route | Best case | Needed | Short by | Deciding C condition |
|---|---:|---:|---:|---|
| Lava boost | apex `-1926.2` | `-1279` | 647 | `act_lava_boost`: `vel[1] = 84`, gravity 3.2; a second burning landing resets to 84, it does not add |
| Seesaw 73 crest | `-1870.6` ideal, `-1887` live | `-1279` | 591 | corner rise is `hypot(179, 307)` |
| Rollout from the crest | `+128` | — | 463 | rollout `vel[1] = 30` |
| Goomba bounce | `vel[1] = 30` from `-2764` | — | >1,300 | `bounce_off_object(m, o, 30)` |
| Pole top, Z soft bonk | 16 units sideways | 112 | 96 | `act_holding_pole` / `set_pole_position`: `forwardVel = -2`, about 8 frames to fall 130 |
| Pole top, knockback | −16 u/f × 8 f ≈ 128 would clear | a damaging hitbox at `y ≈ -1149` | none exists | goombas and bully 27 live at `-2764`; no flame, bob-omb or amp within reach |
| Ledge grab on the shaft rim | wall probe needs `y ∈ [-1365, -1304]` | floor more than 100 above: `y < -1379` | 14 | `check_ledge_grab`, wall `lowerY/upperY ± 5` |
| Pole-floor snap | a floor within 78 above Mario at the pole's XZ | none | — | seesaw 73 ends at `x = 3943`, 53 east of the pole |
| Elevator from below | underside is a ceiling at `-1279` | — | 647 | never descends |
| Death warp | — | — | — | no checkpoint flag |

The pole solves the height: the handstand is 130 above the deck floor. It cannot solve the 112 units sideways.
`act_top_of_pole` (JP) leaves only by `INPUT_A_PRESSED` or by stick-down back to holding. Holding leaves by A, by Z (soft bonk), or off the bottom.

## Track 2: the bully / squish-cancel chain, link by link

### 1. Which bully

`macro.inc.c` places four bullies. Only one is in the lower level.

| Bully | Position | Reachable before the deck |
|---|---|---|
| slot 27 | `(2340, -2764, 580)` | yes: 0-A contact is recorded in v6, v9 and v11 |
| — | `(-1720, 1320, -340)` | no (upper level) |
| — | `(-5340, 410, 20)` | no (upper level) |
| — | `(-5200, 410, 700)` | no (upper level) |

Bully 27 can be lured (it turns toward Mario for 10 frames at 3 u/f, then runs 21 frames at 20 u/f on a locked yaw), punched (`o->oForwardVel = 3392 / 73 = 46.5` along Mario's facing), and used as a pusher.
`bully_act_chase_mario` drops back to patrol once Mario is 1,000 units from its home.

### 2. How the speed transfer works on JP

`transfer_bully_speed` (`mario_step.c:55`) exchanges the two bodies' velocity components along the line of centres:

* Mario receives `radius × 3 / 53` of the bully's component: **4.132** for a small bully.
* The bully receives `53 / radius` of Mario's: **0.726**.
* The product is exactly **3** for any radius. One Mario → bully → Mario round trip triples the centre-line speed.

A bully stores `20 × 0.91 = 18.2` u/f between updates while running, so a head-on charge into a standing Mario hands him **75.2 u/f**. That is live-confirmed three times.

Then the speed is destroyed in the same frame. `execute_mario_action` runs `mario_process_interactions` and the action loop in one call, and `bully_knock_back_mario` always sets a knockback action:

* Grounded: `common_ground_knockback_action` clamps `forwardVel` to ±32, then `apply_landing_accel(0.9)`. Live: 28.800 at the end of every clamped hit frame, 25.92 the frame after.
* Airborne: `common_air_knockback_step` overwrites it with ∓16 every frame.

Reaching a quarter-step-aligned parallel universe needs about 262,144 u/f. From 32 u/f that is 9 unclamped round trips (`bullyfst::round_trips`). No clamped trip keeps more than 32.

### 3. Where the pyramid squish fits

`check_common_moving_cancels` tests `INPUT_SQUISHED` before the knockback action runs, and `update_mario_inputs` computed that flag before the interaction. So on a frame where Mario is both hit and squished, `ACT_SQUISHED` replaces the knockback and the clamp never executes.

Inside `act_squished` (`mario_actions_cutscene.c:1509`):

* **Normal exit** ends in `stop_and_set_height_to_floor`: `forwardVel = 0`, `vel[1] = 0`. Everything is lost.
* **Steep-surface exit** (`floor->normal.y < 0.5` or `ceil->normal.y > -0.5`): sets `vel` to 10 u/f along the surface normal, `vel[1] = 0`, takes a ground step. If that step returns `GROUND_STEP_LEFT_GROUND` it sets `ACT_IDLE` and returns early. **`forwardVel` is untouched on this path.**

The next frame `ACT_IDLE` sees `INPUT_OFF_FLOOR` and becomes `ACT_FREEFALL`, where the only losses are the 0.35 drag and −1 above the drag threshold (`update_air_without_turn`).

So the answers to the three sub-questions are:

* It **can preserve** a bully transfer above 32, but only through the steep-surface instant un-squish, and only if the hit and the squish land on the same frame.
* It gives **no upward speed**: `vel[1] = 0` on every path.
* It gives no HOLP, cloning or PU speed of its own. The 10 u/f push is all it adds.

None of this has been run live. Two things stand in the way:

* **Location.** `INPUT_SQUISHED` needs a dynamic floor or ceiling and a gap of 0..150. In the lower level only the pyramids and the track produce that. Bully 27's home is **4,285 units east** of the Pyramid 2 strip, across the sinking platforms and two lava gaps, and it stops chasing 1,000 units from home. Under the seesaws the smallest gap is about 285; under the elevator 1,485.
* **Height.** A Mario leaving the pyramid at any horizontal speed is still at `y ≈ -2900`. Speed changes `x` and `z` only.

### 4. What I examined for the missing height

**Vertical speed conservation.** `stationary_ground_step` never writes `vel[1]`, so `ACT_LAVA_BOOST_LAND`, `ACT_IDLE` and `ACT_PUNCHING` keep whatever Mario landed with, and `ACT_FREEFALL` starts with it. The live test shows the negative case.
A positive value needs a lava boost that "lands" while still rising, which means drifting over a floor edge with no wall under it. The only such edges are the pyramids' rims.
It does not close the gap: relaunching uses gravity 4 instead of 3.2, so from the same height it is always worse than the boost alone.

| Landed in boost frame | at or below `y` | stored `vel[1]` | later rise |
|---:|---:|---:|---:|
| 1 | -2987.0 | 80.8 | 856.8 |
| 2 | -2906.2 | 77.6 | 792.0 |
| 4 | -2754.2 | 71.2 | 669.6 |
| 8 | -2488.6 | 58.4 | 456.0 |

Entering the shaft from the seesaw 73 crest needs about 583 of rise (stored ≥ 66.5), which means storing at `y ≤ -2683` and then being carried 800 units up without walking. Walking, sliding, ground knockback and pole grabs all zero `vel[1]`. No such carrier exists.

**Tilting-pyramid lever.** `bhv_tilting_inverted_pyramid_loop` moves Mario by the rotation of his offset from the pivot, and `find_floor` casts positions to `s16`. A Mario standing on a pyramid one parallel universe away would be moved about 655 units per tick. The platform always tilts toward its rider, so the move is always downward. I worked this out on paper only; it is not tested and I am not claiming it as a route.

## The milestone: bully speed-transfer model and receiver

**`objectives/src/inverse/bullyfst.rs`** (new, 5 unit tests):

* `transfer`, `Body::new`, `push_out`, `knock_back`: ports of `transfer_bully_speed`, `init_bully_collision_data`, `push_mario_out_of_object` (without wall queries) and `bully_knock_back_mario`.
* `Hit::frame_fv`, `Hit::frame_pos`, `Hit::clamped_away`: the same-frame knockback clamp. The hit-frame step uses the clamped speed before the 0.9 factor; the live positions confirmed that.
* `full_charge_fst()` = 75.20, `round_trips(from, to)`, `BATTERY_GAIN` = 3.
* The receiver objective: wait 260 units from the bully's home on the target side, brace to an exact `forwardVel = 0`, and count only a clamped, grounded hit that launches Mario toward the target.

**Binding.** No new directive kind and no change outside `inverse/`. `resolve.rs` routes `Inverse::EnemyLure` + `Contact { mode: Launch }` on `bhvSmallBully` / `bhvBigBully` to the receiver. It is opt-in per atlas, so no other atlas changes behaviour.
`engine/atlases/bitfs_0xa_jp.json` binds it in `BitFSBullyInteraction` with weight 6, slot 27, target `(3072, -2764, 266)`.

**Checks.**

* `atlas_audit validate`: JP, 25 lenses, **0 errors, 0 warnings**.
* `venturi_cli.py audit-atlas` (built from this worktree), all `RESULT PASS` with 0f root fallthrough:

| Replay | Controllable loops |
|---|---:|
| `v11_bully_fst_f3876_jp.m64` | 9 (0.46%) |
| `v9_bully_pole_f4251_jp.m64` | 10 (0.43%) |
| `v5_pole_top_f3703_jp.m64` | 9 (0.51%) |

The raw auditor prints `FAIL` for any nonzero loop count; the CLI gate is ≤ 1.0%.

Model limits worth knowing: the bully's stored speed and move yaw are recovered from its last displacement (the `Obj` snapshot has no `oForwardVel`), and trig is `f32`, not the game's tables. That is where the 3..18 unit yaw differences come from.

## Launch command (`--dry-run` passed; I do not recommend launching it)

```bash
cd /workspaces/sm64-combined/sm64-AI-binds/venturi
python3 tools/venturi_cli.py run engine/atlases/bitfs_0xa_jp.json 10 \
  --rom jp --threads 16 \
  --seed runs/bitfs_0xa/v11_bully_fst_f3876_jp.m64 \
  --out runs/bitfs_0xa/jp_bitfs_0xa_v13_bully_fst_10m_16t \
  --trial-from 3822 --trial-goal zone:33.1 \
  --forbid-buttons A -- --max-save-mb 256
```

The dry run reported "all checks passed; nothing launched", against this branch's atlas file.
Nothing was launched and port 18099 was not touched. A search toward `zone:33.1` has no mechanism to find: it would spend its 10 minutes on a goal the audit says is unreachable with the directives that exist.

## What would have to be true for 0xA

Either of these, and neither is in hand:

1. **112 units sideways at the pole top.** Any source of about 14 u/f of horizontal speed at `(3890, -1149, 266)` without A.
2. **647 units of height beyond a lava boost**, from somewhere a bully transfer or a squish cancel can then be used.

If the bully chain is pursued anyway, the first measurable step is moving bully 27 west off its platform onto the sinking platforms alive. Its ridges stay above the lava (`-3009` to `-3056`); its valleys do not.
