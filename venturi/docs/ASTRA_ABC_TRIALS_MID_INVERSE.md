# ABC Trials mid-climb inverse checkpoints

The live tests cover 45 isolated maneuvers across Trials 11–40. Each row starts from a fresh copy of the US-layout ABC WASM after the indicated number of reference inputs. Only the prefix game reads the movie. The test resolves an active atlas binding and materializes its controller in a separate game with A forbidden (0x8000). It checks every prefix and generated pad, replays the selected policy, and asserts the completion frame, rounded Y and mechanical events. The Bookend, Swoop and Moneybag cases select the braking variant. All other cases select the first policy.

The table gives post-input frames and rounded completion heights. Trial numbers follow the port milestones. Several maneuvers share a trial. These checks leave the intervening movement and policy selection unverified. The continuous power-on regression still ends at Y980 on frame 201.

| Trial | Live transition | Start → end | Y |
|---|---|---|---|
| 11 | Roll onto small Whomp | 3367 → 3379 | 4729 |
| 12 | Roll off upright Whomp | 3487 → 3497 | 5213 |
| 13 | Soft knockback recovery, Goomba bounce | 3758 → 3805, 3882 → 3894 | 5213, 5442 |
| 14 | Soft knockback recovery, Scuttlebug bounce | 4267 → 4316, 4470 → 4482 | 5442, 5706 |
| 15 | Snufit bounce | 5357 → 5365 | 6079 |
| 16 | Goomba bounce | 5761 → 5777 | 6359 |
| 17 | Bob-omb pickup, hold walk and throw | 5879 → 5926 | 6359 |
| 17 | Dive pickup into held ground pound | 5988 → 5996 | 6359 |
| 18 | Freefall to ledge grab and slow climb | 6627 → 6681 | 6588 |
| 19 | Chuckya heavy pickup, walk and heavy throw | 6969 → 7087 | 6876 |
| 19 | Dive regrab, walk, fall and air throw | 7440 → 7546 | 6852 |
| 19–20 | Carry over each lip and air throw | 7554 → 7562, 7852 → 7857 | 6852, 7298 |
| 20 | Heave-Ho grab, backward launch and hard landing | 8411 → 8449 | 8612 |
| 21 | Hard knockback recovery, Bookend bounce | 8449 → 8546, 8667 → 8682 | 8612, 9087 |
| 22 | Monty Mole bounce | 8791 → 8803 | 9577 |
| 23 | Swoop and Moneybag bounces | 9168 → 9180, 9529 → 9546 | 9577, 10177 |
| 24 | Run, dive, roll onto moving bar 104 | 9652 → 9671 | 10327 |
| 25 | Transfer to bar 103 | 9752 → 9760 | 10477 |
| 26 | Turn on the slide or roll immediately to bar 102, then test the shelf exit | 9811 → 9825, 9815 → 9825, 9831 → 9840 | 10627, 10627, 10777 |
| 27 | Dive and roll onto rotating solid 101 | 9927 → 9949 | 10972 |
| 28 | Long rollout onto solid 100 | 10017 → 10033 | 11396 |
| 29 | Roll onto solid 99 | 10163 → 10169 | 11955 |
| 30 | Exit rotating solid | 10221 → 10231 | 12283 |
| 31–32 | Pendulum contact, ledge grab at 10332, slow climb and walk | 10322 → 10373 | 12533 |
| 32 | Independent Arc from the swing | 10329 → 10376 | 12533 |
| 32–34 | Cog landings on slots 97, 96 and 95 | 10446 → 10454, 10490 → 10499, 10555 → 10565 | 12739, 12893, 13047 |
| 35 | Roll off last cog | 10592 → 10600 | 13201 |
| 36 | Wooden post landing, later ledge climb | 10616 → 10624, 11216 → 11267 | 13406, 13448 |
| 37 | Side correction into ledge climb | 11435 → 11483 | 13656 |
| 38 | Board seesaw 93, tilt to −8192, uphill dive and rollout | 11526 → 11534, 11680 → 11700, 11868 → 11879 | 13862, 13879, 14720 |
| 39 | MIPS dive pickup and crouch release, later ledge climb | 11918 → 11967, 12908 → 12958 | 14720, 14937 |
| 40 | Air dive, fast pole grab and ascent | 13079 → 13172 | 15387 |

## Controller limits

The Contact target binds a slot and behavior. Its world position guides an approach or exit. Board checks grounded support on the live object. Cross also requires a subsequent walking exit. Launch checks proximity, an observed impulse or grab, and a landing near the exit. Multiple overlapping actors can make the source of an impulse ambiguous. Throw, AirThrow, Drop and Pound check held identity and action transitions. The pound case ends on initiation. Box and baby penguin coverage is synthetic.

DynGeo extrapolates translation and wrapped angular motion from consecutive poses for up to 12 frames. Both bar 102 approaches enter rollout at frame 9816. The earlier one waits on the slide until predicted lateral drift is reachable. The controller limits steering corrections on high steps, where the floor snap may last one quarter-step. This is local feedback at the tested phases. It cannot predict a future random reversal or guarantee transfer from an arbitrary phase. The pendulum briefly reports idle above its floor. Cross follows that state through the far ledge instead of accepting the low pendulum landing. The observed Trial 18 grab starts in freefall. The controller suppresses B during that approach and holds toward the wall through the climb lockout.

## Verification

| Check | Result |
|---|---|
| Atlas validation | 0 errors, 0 warnings |
| Full TAS audit | frames 0–56607, 1016 distinct buckets |
| Root fallthrough | 0 frames |
| Controllable loops | 539 / 54172 (0.995% rounded to three decimals) |
| Dead / flickering | 0 / 0 across 93 non-stage lenses |
| Locked objectives and engine tests | 659 passed, 14 ignored |
| Live ABC integration suite | 7 passed, 0 ignored |

The audit exited 0 under the configured 1% threshold. Its zero-loop summary prints FAIL for any nonzero count. The ordinary package run includes the asset-gated tests, which return early without fixtures. The separate live run exercises all seven.

From `venturi/`, use the scratch directory and fixture variables from [the port notes](ASTRA_ABC_TRIALS_PORT.md). Set the worktree toolchain variables before running the commands.

```bash
export CARGO_PROFILE_DEV_DEBUG=0 CARGO_PROFILE_TEST_DEBUG=0 RUSTC_WRAPPER= CARGO_BUILD_RUSTC_WRAPPER=
export CARGO_TARGET_DIR=/workspaces/sm64-combined/sm64-AI-binds/venturi/target_wt
cargo test --locked -p obrrt-objectives -p venturi
export VENTURI_WASM_OVERRIDE="$S/sm64_headless_abc_trials.wasm"
export ABC_TRIALS_ROM="$S/abc_trials.z64"
export ABC_TRIALS_REFERENCE="$S/jongyon_iCantTurnBackTime61b_3rdEra_2.m64"
cargo test --locked -p venturi --test abc_climb -- --nocapture
a="$CARGO_TARGET_DIR/debug/atlas_audit"
at=engine/atlases/abc_trials_0xa.json
"$a" validate --atlas "$at"
"$a" tas --atlas "$at" --m64 "$ABC_TRIALS_REFERENCE" --rom "$ABC_TRIALS_ROM" \
  --from 0 --to 56607 --max-root-frames 0 --max-loop-pct 1
```
