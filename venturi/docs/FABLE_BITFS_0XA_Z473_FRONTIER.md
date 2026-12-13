# Fable: BitFS 0xA whole-lap squish frontier (`z = -473`, return pass, lava boost)

Branch `fable/bitfs-0xa-z473-nx04-frontier` (from `master` `6198516`).
Files touched: `objectives/src/inverse/lipsquish.rs`, `objectives/src/extra/tech/bitfs_pyramid.rs`, `objectives/src/extra/tech/squishcancel.rs`, `engine/atlases/bitfs_0xa_jp.json`, `engine/tests/bitfs_0xa_squish.rs`, this file.

**Result: the `z = -306` bound was not broken and no power-on non-lava Track squish was produced.** No `ACT_SQUISHED` occurred in any zero-RAM-edit run, so `fable_poweron_nonlava_track_squish_jp.m64` does not exist and no `.m64` was exported. No timesave or route is claimed. `atlas_search` was not run, port `18099` was not used, every live test has zero A presses and zero RAM edits.

What the lap census did find:

| Question | Answer |
|---|---|
| What is at `z = -473`, `nx > 0.4`? | The pyramid's own top face, or the burning sheet under its underside. Nothing else. A non-lava squish there is geometrically impossible. |
| Is there a Track window other than `z = -306`, f3515? | Yes, one: the **return pass**, f3786–f3796, `-x` load, east corner, `(-8, -6)` carry. It was unmapped before. It is now wired into the directives. |
| Does the return pass beat 29.4 u/f? | No. It needs 30.1 u/f for 19–20 ticks. Live crossing: 20.5 u/f. |
| Does a one-hit lava boost beat it? | No. An off-rider crossing has a budget of **zero** ticks; the live flight lasts 54. |

I could not identify from this repository what Tyler Kehne's `z ≈ -473` solutions are. The only thing the collision allows there is a lava-floor squish (section 2), so if those solutions are squishes they are on the burning sheet, which the mission's `y > -3070.5` rule excludes.

## 1. The Track's full lap

Source: `levels/bitfs/areas/1/trajectory.inc.c` (`bitfs_seg7_trajectory_070159AC`), `platform_on_track/collision.inc.c`. The JP and US files have the same content. The model is `lipsquish::track_lap` (the `platform_on_track_update_pos_or_spawn_ball` recurrence from the live f3516 pose).

- **All 40 waypoints have `z = 0`.** The top face is local `-306..=307`, so the Track only ever covers `z ∈ [-306, 307]`. `z = -473` is 167 units north of anything the Track can reach, on every tick of the lap.
- The Track has four walls and a top, **no underside face**: it can never be a ceiling.
- One lap is about 1081 ticks. Behaviour parameter `0x0733` makes it loop forever once started.
- It is above the lava next to Pyramid 2 **twice per lap**:

| Pass | Frames (this lap) | Step per tick | Track top |
|---|---|---|---|
| Outbound | f3515 → | `(+8, +6)` | rises from −3070 |
| Turn at `x = -608` | f3657 (live `x = -611.8`) | | −2867 |
| Return | → f3798 | `(-8, -6)` | sinks to −3069, under the lava on f3799 |
| Next outbound | f4597 → | `(+8, +6)` | rises from −3066 (phase shifted about 2 units) |

It also surfaces beside the west pyramid (`x = -2866`) from f3898 on the return leg. I did not census that pyramid; its geometry mirrors Pyramid 2 with an 11-unit offset.

Live check (`live_track_lap_matches_model_and_stays_on_z0`): `v5_track_full_hp_f3682_jp.m64` plus neutral input to f3830. Live Track position equals the model within 0.02 on all 315 ticks, `z` is exactly 0 throughout, and a rider left on the Track burns on f3799.

## 2. What is at `z = -473`

Static collision near Pyramid 2 (`areas/1/collision.inc.c`, `x ∈ [-2700, -1200]`, `z ∈ [-1300, -150]`): the burning sheet at `y = -3071` and nothing else below `y = 0`. So the only floors at `z < -306` are the sheet and the pyramid's top face.

- **Model** (`print_z473_census`, ignored): 25 million pixel × normal samples on `|z + 473| ≤ 12`, `|nx|, |nz| ≤ 0.6`, `ny` 0.72–0.90. The top face is never under one of the pyramid's own ceilings (0 hits). Lava-floor squishes are common (634k–832k). The unit test `z473_strip_only_squishes_on_the_burning_sheet` asserts the same on a coarser grid.
- **Live** (`live_z473_high_nx_is_top_face_or_burning_sheet`): `v7_positive_tilt_f3434_jp.m64` walks through the strip at `z = -479.8` and `-462.7` with `nx = 0.462` and `0.452`. Floor is the pyramid top, there is no ceiling object, and continuing gives a plain lava boost on f3441 with no `ACT_SQUISHED`.

What `nx > 0.4` does change: the raised side face becomes a steep ceiling (`normal.y > -0.5`), and `act_squished` then pushes Mario 10 u/f along it. In every sample the unit test checks, that push has a westward component; with `nz < 0` it points mainly `+z`, toward the Track's line (census example: normal `(0.42, 0.72, -0.18)`, ceiling normal `(-0.27, -0.47, +0.84)` at `(-1757, -485)`). It does not reach the Track: the quarter steps are blocked while the next point still has a gap of 160 or less, so Mario only moves on the step that leaves the overhang, and he is then released on open lava some 180 units short of the lip.

## 3. The return pass (new)

`print_lap_census` (ignored, `LAP_FRONTIER=1`) scans every low Track tick of two laps for boarding normals with a clean one-tick carry, both load signs.

| Tick | Step | Top | Smallest clean load found (`ny` 0.74) | Board |
|---|---|---|---|---|
| f3516 | `(+8,+6)` | −3064 | `(+0.32, 0.40)` | `(-2180.5, -305.5)` |
| f3520 | `(+8,+6)` | −3040 | `(+0.42, 0.42)` | `(-2152.5, -305.5)` |
| f3526 | `(+8,+6)` | −3004 | `(+0.60, 0.46)` | last outbound tick with any |
| f3786 | `(-8,-6)` | −2997 | `(-0.58, 0.46)` | first return tick with any |
| f3792 | `(-8,-6)` | −3033 | `(-0.40, 0.42)` | `(-1739.5, -306.5)` |
| f3796 | `(-8,-6)` | −3057 | `(-0.30, 0.40)` | `(-1711.5, -305.5)`, gap 77.8, release next tick |
| f3797, f3798 | `(-8,-6)` | −3063, −3069 | none | the release tick would be under the lava |

- `+x` loads never work on the return pass and `-x` loads never on the outbound one (0 rows each).
- The return pass is the time-mirror of the outbound one: its **last** clean ticks need the least tilt.

**Crossing budget** (`cross_budget_tick`, straight ground crossing from the best lava-frontier rest load):

| Board tick | Best load `(nx, nz)` | Distance | Clean frame counts | Mean speed needed |
|---|---|---:|---|---:|
| f3515 (from the previous report) | `(+0.505, 0.205)` | 618 | 20–21 | 29.4 u/f |
| f3516 | `(+0.505, 0.205)` | 611 | 20 | 30.6 u/f |
| f3517 | `(+0.47, 0.276)` | 567 | 14 | 40.5 u/f |
| f3794 | `(-0.44, 0.322)` | 531 | 10 | 53.1 u/f |
| f3795 | `(-0.505, 0.205)` | 603 | 20 | 30.1 u/f |
| f3796 | `(-0.50, 0.218)` | 602 | 19–20 | **30.1 u/f** |
| f4597 (next lap) | `(+0.505, 0.205)` | 613 | 20 | 30.6 u/f |

The reason is the same on both passes: `nx` has to fall from about 0.50 to 0.29 and `nz` has to rise from about 0.21 to 0.41, both at 0.01 per rider tick, so the crossing is pinned near 20 ticks whatever Mario's speed, and the distance is 600 units.

**Live** (`live_v8_return_pass_mirrored_load_and_crossing`, from `v8[:3314]`, neutral until f3530, then the directives):

| | Outbound (previous report, still passing) | Return (new) |
|---|---|---|
| Parked load | `(0.474, 0.846, 0.245)` | `(-0.475, 0.847, 0.240)` |
| Boarding tick | f3515 | f3795 (Track top −3051) |
| Rider frames | 25 | 27 |
| Mean speed | 21.3 u/f | 20.5 u/f |
| Boarding normal | `(0.239, 0.788, 0.445)` | `(-0.222, 0.797, 0.440)` |
| `carry_shortfall` | 0.05 `nx` | 0.10 `nx` |
| Squish | none | none |

HP stays `0x880` until the Track itself sinks on f3799. The return crossing is two frames slower than the outbound one; I did not tune it further.

## 4. One-hit lava boost

`live_one_hit_lava_boost_cannot_keep_the_tilt`: park on the `+X` load, walk off the east edge on f3462, steer the boost toward the west staging point.

| | Live JP |
|---|---|
| Normal on leaving the load | `(0.474, 0.846, 0.245)` |
| `ACT_LAVA_BOOST` | f3467, normal already `(0.454, 0.871, 0.211)` |
| Peak `fv` in flight | 31.5 (starts from 0) |
| Reaches `x ≤ pivot - 200` | 35 ticks after the boost, at `y = -2063` (1000 units up), normal `(0.104, 1.0, 0.0)` |
| Flight ends | 54 ticks, on the lava at `(-2470, -3071, -32)`, normal level, HP `0x540` and a second hit starting |

While Mario is off the pyramid **both** components relax by 0.01 per tick. `airborne_cross_frames` gives the budget: from any frontier load, one off-rider tick already closes every staging box on f3516, f3795 and f3796. A boost cannot carry tilt across, at either `z`.

**Moving start / pendulum.** Not tested live in this pass. The budget argument above says speed is not the only limit: the tick count is fixed near 20 by the two tilt rates, so a faster entry helps only if the mean over those 20 ticks reaches 30 u/f across a 600-unit climb. The previous report's ideal slide-kick bound (606 units) sits just under that.

## 5. Code changes

- **`lipsquish.rs`**
  - Track lap: `BITFS_TRACK_PATH`, `bitfs_track_f3516`, `bitfs_track_from`, `track_lap`, `TrackTick`, `track_pyramid2_window`, `frames_until_return_x`.
  - `TrackPass { Outbound, Return }`, `LipTarget::returning`, `LipTarget::for_ctx`, a `pass` field on `LipTarget`; `carry_staging_point` and `track_window` have return-pass values.
  - `LipCtx::track_dir` (read from the Track's `oHome`, which trails it), `track_step`, `pass`, `frames_until_return_x`. `next_tick`, `carry` and `staging_box` now use the live step.
  - `staging_box_fast` and `carry_shortfall` take the side from the step direction.
  - Census helpers: `lap_carry_frontier`, `pixel_squish`, `cross_budget_tick`, `airborne_cross_frames`.
- **`bitfs_pyramid.rs`**: `target_for` and `load_aim_for`. `PyramidOscillate` loads `-x` once the Track is past the outbound window.
- **`squishcancel.rs`**: lip mode uses `LipTarget::for_ctx`; the departure is timed from the exact return path (`RETURN_BOARD_LEAD = 28`, boards f3795); mirrored brake on the Track. Still zero-A, no hardcoded inputs.
- **`bitfs_0xa_jp.json`**: new `BitFSSquishStateReturn` lens, sphere centre `(-1740, -2470, -300)`, radius 600.5. The existing west sphere is 730 units from the return squish points and would not have seen them. Both spheres bottom out at `y = -3070.5`.

Known limit: `track_dir` is stale for up to 30 ticks right after the turn (`x > -1000`). The timing self-corrects once `oHome` is re-seated, 390+ units before any Pyramid 2 pose.

## 6. Tests and audits

```bash
cd venturi
export CARGO_PROFILE_DEV_DEBUG=0 CARGO_PROFILE_TEST_DEBUG=0 RUSTC_WRAPPER= CARGO_BUILD_RUSTC_WRAPPER= \
       CARGO_TARGET_DIR=/workspaces/sm64-combined/sm64-AI-binds/venturi/target_wt
touch core/src/lib.rs search/src/lib.rs objectives/src/lib.rs spec/src/lib.rs engine/src/lib.rs
cargo test --locked -p obrrt-objectives -p venturi                      # 730 passed, 0 failed, 25 ignored
cargo test --locked -p venturi --test bitfs_0xa_squish -- --nocapture   # 9 passed, 2 ignored
LAP_FRONTIER=1 cargo test --locked --release -p obrrt-objectives print_lap_census -- --ignored --nocapture
cargo test --locked --release -p obrrt-objectives print_lap_cross_budget -- --ignored --nocapture
cargo test --locked --release -p obrrt-objectives print_z473_census -- --ignored --nocapture
```

- `atlas_audit validate`: PASS, 25 lenses, 0 errors, 0 warnings.
- `atlas_audit tas --max-root-frames 0 --max-loop-pct 1.0`: exit 0 on `v8_track_aligned_f3544_jp.m64` (root fallthrough 0f, controllable loops 10, 0.62 %) and on `v3_squish_cell85662_jp.m64` (0f, 0.63 %).
- Both squish lenses are silent on the v3 lava squish. Both show `[DEAD]` on v8, which contains no squish. There is still no non-lava squish movie, so the positive side of either lens is untested live.

New tests: `track_lap_is_a_z0_line_with_two_passes_per_lap`, `return_pass_has_a_mirrored_clean_carry`, `z473_strip_only_squishes_on_the_burning_sheet`, `both_passes_keep_the_crossing_wall_and_lava_boost_has_no_budget`, `bitfs_return_pass_lip_mode`, and the four live tests named above.

## 7. v14 command (`--dry-run` verified: "all checks passed; nothing launched")

```bash
cd venturi
python3 tools/venturi_cli.py run engine/atlases/bitfs_0xa_jp.json 10 --rom jp --threads 12 \
  --rng-seed 1414 --forbid-buttons 0x8000 \
  --seed runs/bitfs_0xa/v8_track_aligned_f3544_jp.m64 \
  --out runs/bitfs_0xa/jp_bitfs_0xa_v14_two_pass_10m_12t \
  --trial-from 3314 --trial-goal zone:33.1 \
  -- --no-auto-speed --max-save-mb 256 --ts-frontier --ts-arrivals
```

Verified from the worktree with `--no-gpu` added and the seed given by absolute path.

I would not expect v14 to find the cancel. It now gets two attempts per lap instead of one, but each starts 0.05–0.10 of tilt short for the reason in section 3. The signals worth reading are whether either `BitFSSquishState*` lens gets a cell, and how low `Tech::SquishCancel`'s ETA gets on the return pass.
