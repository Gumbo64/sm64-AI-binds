# Opus: BitFS 0xA Track-Carry Non-Lava Squish Cancel (Rust)

Branch: `opus/bitfs-0xa-track-carry-squish`  
Scope: `venturi/objectives/src/inverse/lipsquish.rs`, `venturi/objectives/src/extra/tech/bitfs_pyramid.rs`, `venturi/objectives/src/extra/tech/squishcancel.rs`, `venturi/engine/tests/bitfs_0xa_squish.rs`, `venturi/docs/OPUS_BITFS_0XA_TRACK_CARRY.md`.  
No atlas files edited, no standalone searchers added, `atlas_search` was not run, port `18099` was not touched, and no `.m64` was exported or committed. **No timesave or route is claimed.**

## 1. Track-Carry Physics & Census (`lipsquish.rs`)

`lipsquish.rs` now models the full multi-tick **Track-carry** transition (`carry_forecast`, `CarryChain`, `Carry`, `carry_boards`, `StagingBox`, `staging_box_fast`, `LipCtx::carry`, `LipCtx::staging_box`, `LipCtx::carry_aim`, `LipTarget::carry_staging_point`) in SM64's exact `update_objects` order:
1. Tick `0` (boarding tick `f`): Mario lands/stands on the Track (`top > -3071`) **just west of the overhanging Pyramid 2 corner** where `NoCeiling`/`Clear` holds and `find_floor` keeps the Track (avoiding `find_floor`'s 78u Pyramid snap-up).
2. Tick `1` (`f + 1`): Track's `(+8, +6, 0)` platform displacement (`apply_mario_platform_displacement`) carries Mario `+8` east under the overhanging corner **without** a ceiling check, while the off-rider pyramid relaxes by `0.01`; `update_mario_geometry_inputs` finds `pyr_top_y > top + 78` (Track remains floor, non-burning) and `10.1 <= ceil_y - top <= 150`, firing `INPUT_SQUISHED` -> `ACT_SQUISHED` (canceling moving/slide lag actions before they step).
3. Tick `2` (`f + 2`): Track moves `(+8, +6, 0)` again, pyramid relaxes `0.01`, ceiling clears (`> 160` or `NoCeiling`), and `act_squished` state 0 releases straight to `ACT_IDLE` with `squishTimer == 0`, `hp == 0x880`, and `0` A-presses.

### Exact One-Tick Track-Carry Census (`print_carry_census`, `f3515..=f3522`)

| Board tick | Track top | Side `+1` rows | Min `ny=0.72` `(nx, nz)` | Min `ny=0.76` `(nx, nz)` | Min `ny=0.80` `(nx, nz)` | `ny=0.76` StagingBox (`x`, `z`, px) | Side `-1` rows |
|---|---:|---:|---|---|---|---|---:|
| `f3515` | `-3070` | 99 | `(0.26, 0.37)` | `(0.29, 0.40)` | `(0.29, 0.41)` | `x[-2190.5,-2181.5] z[-306.5,-305.5]` (18 px) | **0** |
| `f3516` | `-3064` | 95 | `(0.29, 0.38)` | `(0.31, 0.40)` | `(0.32, 0.42)` | `x[-2184.5,-2177.5] z[-306.5,-306.5]` (8 px) | **0** |
| `f3517` | `-3058` | 95 | `(0.31, 0.38)` | `(0.33, 0.40)` | `(0.34, 0.42)` | `x[-2178.5,-2169.5] z[-306.5,-306.5]` (10 px) | **0** |
| `f3518` | `-3052` | 90 | `(0.34, 0.39)` | `(0.35, 0.41)` | `(0.37, 0.43)` | `x[-2173.5,-2173.5] z[-306.5,-306.5]` (1 px) | **0** |
| `f3519` | `-3046` | 90 | `(0.35, 0.39)` | `(0.38, 0.41)` | `(0.39, 0.43)` | `x[-2164.5,-2158.5] z[-306.5,-306.5]` (7 px) | **0** |
| `f3520` | `-3040` | 82 | `(0.39, 0.40)` | `(0.40, 0.42)` | `(0.43, 0.44)` | `x[-2159.5,-2159.5] z[-306.5,-306.5]` (1 px) | **0** |
| `f3521` | `-3034` | 69 | `(0.41, 0.40)` | `(0.43, 0.42)` | `(0.45, 0.44)` | `x[-2150.5,-2147.5] z[-306.5,-306.5]` (4 px) | **0** |
| `f3522` | `-3028` | 52 | `(0.44, 0.41)` | `(0.46, 0.43)` | `(0.49, 0.45)` | `x[-2143.5,-2142.5] z[-306.5,-306.5]` (2 px) | **0** |

Key physical findings from the census:
- **East corner (`side = -1`) never works via Track carry (`0` rows across `f3515..=f3522`)** because Track moves `+X` (east), away from the raised east corner. Only `+X`-loaded west-corner staging (`side = +1`) carries Mario under the overhang.
- **Lowering `ny` (`0.84 -> 0.72..0.76`) and keeping `nz` near `0.37..0.41` are critical:** at `f3515` (`ny = 0.80`), the frontier obeys `nx >= nz - 0.12` (`0.41:0.29`, `0.42:0.30`, ..., `0.48:0.37`). Every `+0.01` of extra `nz` sinks the west corner and demands `+0.01` more `nx`.
- **`lava_frontier_nz` extended symmetrically across `0.00..=0.545`** and verified against the exact `TiltingPyramid` rider recurrence (`frontier_matches_the_rider_recurrence`).

## 2. Directive Upgrades (`bitfs_pyramid.rs`, `squishcancel.rs`)

Both directives remain 100% general (zero hardcoded inputs) and strictly enforce `ButtonConstraints` (`forbid_buttons = 0x8000` / zero A-presses):

- **`BitFS::PyramidOscillate` (`bitfs_pyramid.rs`):**
  - Updated to `+X`-biased diagonal `(+X, +Z)` loading on the lava frontier (`load_local = (160, 96)`, `DEPART_NX = 0.41`, `DEPART_NZ = 0.31`, `DEPART_SUM = 0.72`).
  - Pre-biasing `+X` accounts for the 1-for-1 trade of `nx` into `nz` during the west-corner traverse while keeping Mario safely above the lava (`y > -3071`).
- **`Tech::SquishCancel` lip mode (`squishcancel.rs`):**
  - **Eliminated `25/0` starvation:** broadened `lip_mode` eligibility across the entire diagonal load -> traverse (including airborne `ACT_SLIDE_KICK` / `ACT_DIVE` over Pyramid 2 via `over_pyramid2`) -> Track-carry staging sequence (`snx >= 0.15, nz >= 0.15, snx + nz >= 0.45`, while still rejecting `nz`-only `v9` landings like `(0.06, 0.447)`).
  - **Track-carry target & ETA gradient (`lip_eta`):**
    * `1.5..2.5` frames when `ctx.carry(s)` forecasts `Carry::Clean` (or `ctx.next_tick(s)` is `clean_cancel`),
    * `3.5..11.5` frames on the Track approaching a live `StagingBox` (`ctx.staging_box()`),
    * `12.5..74.0` frames on Pyramid 2 tracking diagonal sum `nx + nz >= 0.72`, crossing distance to `ctx.carry_aim(&t)`, and Track phase alignment.
  - **Zero-A Track-carry overlay (`lip_pad`):**
    * On Track: holds neutral `(0, 0)` on `Carry::Clean` so Track's `(+8, +6, 0)` carries Mario under the overhang; otherwise brakes/clamps inside the Track footprint so Mario never slides north or west into the lava.
    * On Pyramid 2: parks on `load_aim` while Track is early (or if Track has already passed the west corner, avoiding stepping into empty lava); once inside the crossing window, runs along the level contour `(-side * nz, |nx|)` to build `fv >= 22` without losing elevation (or `>= 29` for a zero-A uphill `ACT_DIVE` when runway permits), then launches a mid-pyramid zero-A slide kick (`Z` -> `Z|B`) toward `carry_aim`.

## 3. Live JP WASM Verification (`bitfs_0xa_squish.rs`)

All live tests start from power-on JP `.m64` movies with zero RAM edits and `forbid_buttons = A_BUTTON`:

1. `live_v3_lava_squish_matches_model_and_is_rejected` — PASS (`v3` f3526 gap `86.659180 == model`, burning floor rejected as `Eta::Lost`).
2. `live_power_on_lip_landings_lack_the_raised_corner` — PASS (all 4 `v9` lip landings lack pyramid ceiling, model agrees `NoCeiling`).
3. `live_closed_loop_two_component_tilt_then_lip` — PASS (`v9_cross` f3440 -> `PyramidOscillate Done` at `f3509`, `N = (0.414, 0.848, 0.331)`, `sum = 0.745`, zero lava, `hp = 0x880`, `0` A-presses).
4. `live_v8_f3314_diagonal_load_and_track_carry_handoff` — PASS (`v8_track_aligned_f3544_jp.m64` at `f3314`: `PyramidOscillate Done` at `f3373` with **`N = (0.413, 0.849, 0.328)`, `nx + nz = 0.7414`**, `y = -3057.6`; `SquishCancel` stays continuously active (`handoff_lost = None`) and boards Track at **`f3516`**, `pos = (-2169.5, -3064.0, -283.7)`, `26.7u` from staging box, zero lava, `hp = 0x880`, `0` A-presses).
5. `live_track_carry_model_and_eligibility_match_jp_wasm` — PASS:
   - `lipsquish::track_center_at(f)` matches live JP `bhvPlatformOnTrack` across `f3515..=3522` within `1e-3`,
   - Reproduces all **4 exact live `gap > 78` Track squish pixels** on `v10_west_corner_gap78_f3522_jp.m64` at `f3515`: `(-2191, 79.0)`, `(-2190, 78.68335)`, `(-2189, 78.366455)`, `(-2188, 78.04956)`,
   - Matches live `f3516 -> f3517` off-rider `relax(n)` bit-for-bit (`< 1e-6`),
   - Confirms `Tech::SquishCancel` is eligible on **`174 / 205` frames** of the `v8 f3314` rollout (`eta_depart = 74.0 -> eta_board = 47.5`), eliminating `v8`'s `25/0` starvation.

### Status of Stretch Goal & Next Steps for `v9` `atlas_search`

The neutral-genome closed loop did **not** yet trigger live `ACT_SQUISHED` on Track (at `f3516` boarding, `N = (0.176, 0.799, 0.495)` had lost too much `nx` over the 26-frame traverse and over-loaded `nz` past the `0.37..0.41` sweet spot). Hitting `Carry::Clean` at `f3515` (`nx >= 0.26..0.29`, `nz ~ 0.37..0.41`, `ny <= 0.78`) requires a faster `< 20`-frame crossing (e.g. a `+Z`-edge run-up into a zero-A uphill `ACT_DIVE` at `fv >= 29` or earlier/higher-`+X` diagonal launch) — exactly the coordinated transient that `atlas_search` (`v9`, starting from `v8_track_aligned_f3544_jp.m64` at `--trial-from 3314`) can now explore with full `Tech::SquishCancel` eligibility (`174/205` frames) and an exact `StagingBox` / `Carry::Clean` ETA gradient.

## 4. Test Commands Verified

```bash
cd venturi
export CARGO_PROFILE_DEV_DEBUG=0 CARGO_PROFILE_TEST_DEBUG=0 RUSTC_WRAPPER= CARGO_BUILD_RUSTC_WRAPPER= \
       CARGO_TARGET_DIR=/workspaces/sm64-combined/sm64-AI-binds/venturi/target_wt
cargo test --locked -p obrrt-objectives -p venturi
cargo test --locked -p venturi --test bitfs_0xa_squish -- --nocapture
cargo test --locked --release -p obrrt-objectives print_carry_census -- --ignored --nocapture
```
