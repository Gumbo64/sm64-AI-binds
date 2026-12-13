# Opus: BitFS 0xA Track-lip squish directives (Rust)

Branch `opus/bitfs-0xa-squish-rust`. Changes are confined to `venturi/objectives/src/` and the new live test `venturi/engine/tests/bitfs_0xa_squish.rs`. The atlas (`bitfs_0xa_jp.json`) and `tools/gpu_matrix/` were not touched. No search was run, port 18099 was not used, and no `.m64` was exported. **No timesave or route is claimed.**

## Summary

* `Tech::SquishCancel`, `BitFS::PyramidOscillate` and `Inverse::DynGeo` (`PyramidTilt`) were aiming at the wrong targets. All three now aim at the real Track-lip squish condition. That condition is modelled exactly in the new module `inverse/lipsquish.rs`, which reproduces Astra's JP diagnostic squish gap **bit for bit** (`77.339111328125`) and matches the live JP ceiling on the v3 power-on squish exactly (`86.659180`).
* A new limit, the **lava frontier**, explains why the clean lip cancel is still out of reach. Mario's own loaded corner sinks as the pyramid tilts, and he must stay above the lava sheet (y −3071). That caps the horizontal tilt a standing rider can hold at about 0.545. In live JP WASM the upgraded `PyramidOscillate` parks exactly on this cap: `(0.300, 0.847, 0.438)` at f3501, 10.6 units above the lava, with zero A presses and full HP. The earliest clean lip entry needs about `(0.31, 0.44)` **at the corner where Mario meets the lip**. Walking there costs 0.01 `nx` per frame. In the live closed loop, `nx` had already fallen below the hand-off minimum after 8 frames and 30 units of the roughly 420 units needed.
* Several premises in the mission brief do not hold up (details below). In particular, the squish cancel gives **no upward speed**. The Track never rises above y −3072. The upper deck is at x 3379..4403, more than 5000 units east of the pyramid. The steps "squish cancel → upper deck → elevator → L33A1" are therefore not physically connected.

## Why the v6 run scored `Tech::SquishCancel` 25 tried / 0 met

1. **Wrong eligibility.** Path (b3) needed `fv >= 16` within 750 units of a "squisher". Tilt is built while standing almost still on Pyramid 2, so the directive was almost never eligible (25 tries in 10 minutes).
2. **Wrong steering target.** It aimed at `nearest_squisher().pos`, which is the pyramid **pivot** (−1945, −3225, −715). That point is under the pyramid and over the lava. The Track lip is at z ≈ −306.
3. **No gradient.** Mario never had a dynamic ceiling overhead, so the ETA phases based on ceiling gap were flat (around 22–74 frames, driven only by distance to the pivot).
4. **Lava was scored as success.** The one-wedge BitFS damage allowance let a squish on the burning floor (the v3 kind: boost, then 3 wedges) count as `Done` before the hurt counter landed.

## Why `PyramidOscillate` and `PyramidTilt` missed

* `PyramidOscillate` finished when `hypot(nx, nz) >= 0.52` along the −X/+Z chord. That accepts `nz ≈ 0.2`, and it never requires the **X load to be opposite the corner where Mario meets the lip**. The four v9 lip landings reached `nz 0.447` with `nx ≈ 0.06` and fail for exactly this reason. The live game and the model both find **no pyramid ceiling** there (test 2).
* The atlas `PyramidTilt` pocket `[-1945, -3071, -356]` sits **on the lava sheet** (it is the v3 burning squish). The old `Done` check accepted it.
* The z window is not the problem. A lip landing needs a **raised corner** overhanging the lip by 10.1..150 units, and only a large `|nx|` with Mario on the opposite side raises a corner above the Track top.

## Fixes

| File | Change |
|---|---|
| `inverse/lipsquish.rs` (new) | Exact two-tick model in game order: the Track moves (+8, +6), the off-rider pyramid relaxes 0.01, then Mario's geometry query runs. Uses integer collision and `find_ceil`/`find_floor` list rules, and requires the Track to remain the selected floor (above lava, no pyramid top face above it). Also adds `LipTarget` (signed two-component target, aim point, Track phase window), `LipCtx` (live Pyramid 2 + Track context and next-tick forecast), `on_lava`, `lava_frontier_nz`, and a census scan. |
| `extra/tech/squishcancel.rs` | New **lip mode** (b4): eligible at any speed on Pyramid 2 once `nx >= 0.27`, `nz >= 0.38`, or on the Track near the lip. Aims at the raised corner over the lip (x = pivot − 240, z = −305.5), not the pivot. ETA counts walking distance, tilt shortfall and Track phase, dropping to 1.5 frames when the next-tick forecast is a clean cancel. Lava contact is `Lost`, the damage allowance is removed, and `Done` requires a non-burning floor. The overlay is zero-A and slope-safe: it keeps loading while the Track is early, crosses at local z 150 (the middle of the +z edge is below the lava at this tilt), and stops fully before large turns (only `ACT_IDLE` snaps the facing direction). |
| `extra/tech/bitfs_pyramid.rs` | `PyramidOscillate` now targets `LipTarget` with departure values `nx >= 0.30`, `nz >= 0.42` on the lava frontier. It loads at local (122, 136), with the aim recomputed from the live normal. The stick slows near the aim and coasts instead of reversing (reversing ended in `ACT_FINISH_TURNING_AROUND` heading downhill into the lava). The Python-pipe test that needed `BITFS_JP_MOVIE` is replaced by the pure-Rust live test. |
| `inverse/dynamic.rs` | A `PyramidTilt` pocket squish counts as `Done` only on a non-burning floor with no damage; lava contact or damage is `Lost`. |

## Census of the clean-cancel region (`lipsquish::tests::print_lip_window_census`)

These are pre-update raw normals on a 0.01 grid with ny in {0.70..0.90}. Mario is scanned along the Track lip, and the Track phase follows the v9 timeline.

| Phase | Track top | Rows | Smallest normal (ny 0.80) | Smallest normal (ny 0.85) | Mario x |
|---|---:|---:|---|---|---:|
| f3514 | −3076 (below lava) | 0 | – | – | – |
| f3516 | −3064 | 2151 | (0.29, 0.41) | (0.31, 0.44) | −2185 |
| f3518 | −3052 | 1662 | (0.34, 0.42) | (0.36, 0.45) | −2170 |
| f3520 | −3040 | 1154 | (0.39, 0.43) | (−0.42, 0.46) | −2157 / −1733 |
| f3522 | −3028 | 623 | (0.45, 0.44) | (0.48, 0.47) | −2141 |
| f3526 | −3004 | 37 | (0.60, 0.48) | – | −2105 |
| f3528 | −2992 | 0 | – | – | – |

**Lava frontier** (stationary rider at rest, top-face height ≥ −3071): the largest holdable `nz` is 0.545 / 0.504 / 0.455 / 0.438 / 0.416 / 0.372 at `|nx|` = 0 / 0.20 / 0.30 / 0.32 / 0.35 / 0.40. The entry point (0.31, 0.44) lies on the frontier, so any decay during the walk to the corner pushes it outside. A stationary-load-then-walk plan is short by roughly 0.1–0.15 `nx`. This matches Astra's conditional support bound (S ≥ 0.839 unreachable).

## Live JP WASM results (`cargo test --locked -p venturi --test bitfs_0xa_squish`)

All runs start from power-on with zero RAM edits.

1. `live_v3_lava_squish_matches_model_and_is_rejected`: at f3526 the live ceiling equals the model exactly (gap 86.659180). The floor type is burning, so `SquishCancel` returns `Lost`.
2. `live_power_on_lip_landings_lack_the_raised_corner`: for angled f3520, early f3521, track_lip f3523 and cross f3523, all reach the lip with nz 0.447–0.457, 0x880 HP and 0 A presses. The live game has no pyramid ceiling, the model agrees (`NoCeiling`), and none meets the new departure target or the opposite-side rule.
3. `live_closed_loop_two_component_tilt_then_lip`: from the v9 cross prefix at f3440 (residual −x load −0.26), the zero-A `PyramidOscillate` overlay reloads +x and is `Done` at **f3501 with (0.300, 0.847, 0.438)**. v9 cross reached (0.283, 0.444) and v9 angled (0.104, 0.467). No lava contact and 0x880 HP throughout. Lip mode then crosses toward the −x corner, but `nx` decays to 0.267 by f3509 (30 units travelled) and the hand-off drops out. Result: no Track boarding at the corner, no squish, no lava.

Full suites: `cargo test --locked -p obrrt-objectives -p venturi` passes (394 objectives lib tests, 264 engine lib tests, all integration tests). `squish_cancel_ttc` and `proactive_tech_live_jp` also pass when run against the real ROM and the `master_live` movie. `inverse_live` passes with `VENTURI_INVERSE_ROM=jp`. The engine test `memstats::heap_accounts_a_live_allocation_and_trim_is_safe` failed once when run in parallel and passed on rerun and on its own; it measures the process-wide heap and is unrelated to this change.

## Corrections to the mission brief

* The "13,858 / 13,858" releases are **synthetic**: RAM-edited Mario state and pyramid normal, with a grid of `|nx|` ∈ {0.42, 0.45, 0.50}. The condition is not just `z ∈ [−306, −294], nz ≥ 0.40`; it also needs the raised-corner X load (Astra: "a freely assigned normal is insufficient evidence").
* v9 angled is not "about 1 Z unit shy". It lacks the raised corner, a shortfall of more than 0.2 in `nx`.
* `act_squished` releases Mario to `ACT_IDLE` with no vertical speed. Nothing connects the squish cancel to y > −1279. Deck → elevator walking has only been demonstrated from a RAM-edited deck state (Astra). The climb from the elevator to L33A1 is still unverified, so test 3 of the brief ("deck → slot 75 → L33A1") cannot be run from power-on.

## Suggested next steps

* Use these directives in `atlas_search` (the atlas owner can raise the `BitFS::PyramidOscillate` / `Tech::SquishCancel` weights). The GA now has a correct gradient. It is only likely to find the cancel through a **transient** that beats the stationary frontier, for example a moving rider whose raw `ny` lags.
* Treat the Track-lip cancel as a frame-saving trick rather than a deck route. Look for deck height elsewhere (pole / seesaw / Bully, per `ASTRA_BITFS_0XA_UPPERDECK.md`).

## Reproduce (from `venturi/`)

```bash
export CARGO_PROFILE_DEV_DEBUG=0 CARGO_PROFILE_TEST_DEBUG=0 RUSTC_WRAPPER= CARGO_BUILD_RUSTC_WRAPPER= \
       CARGO_TARGET_DIR=/workspaces/sm64-combined/sm64-AI-binds/venturi/target_wt
cargo test --locked -p obrrt-objectives -p venturi
cargo test --locked -p venturi --test bitfs_0xa_squish -- --nocapture
BITFS_LOOP_TRACE=1 cargo test --locked -p venturi --test bitfs_0xa_squish -- --nocapture live_closed_loop
cargo test --locked -p obrrt-objectives print_lip_window_census -- --ignored --nocapture
```
