# Fable: BitFS 0xA fast crossing for the Track-carry squish cancel

Branch `fable/bitfs-0xa-fast-cross-carry` (from `master` `f0f785f`).
Files touched: `objectives/src/inverse/lipsquish.rs`, `objectives/src/extra/tech/bitfs_pyramid.rs`, `objectives/src/extra/tech/squishcancel.rs`, `engine/atlases/bitfs_0xa_jp.json`, `engine/tests/bitfs_0xa_squish.rs`, this file.

**Result: the power-on non-lava Track squish was not achieved.** No `ACT_SQUISHED` occurred, so `fable_poweron_nonlava_track_squish_jp.m64` was not produced and no `.m64` was exported. No timesave or route is claimed. `atlas_search` was not run, port `18099` was not used, and there are no RAM edits and no A presses in any live test.

What did change:

| | before (`opus/bitfs-0xa-track-carry-squish`) | now |
|---|---|---|
| Load normal at departure | `(0.413, 0.849, 0.328)` | `(0.474, 0.846, 0.245)` |
| Crossing, parked → Track | 26 rider frames | **25** |
| Boarding tick | f3516 | **f3515** (first tick the Track top is above the lava) |
| Normal at boarding | `(0.176, 0.799, 0.495)` | **`(0.239, 0.788, 0.445)`** |
| Tilt missing for `Carry::Clean` (`carry_shortfall`) | 0.14 `nx` (and 0.08 too much `nz`) | **0.05 `nx`** (0.04 too much `nz`) |
| Landing distance from the staging point | 26.7 units | 71.4 units (worse) |
| `Tech::SquishCancel` eligible frames | 174 / 205 | 171 / 205 |

The tilt gap shrank by almost two thirds, but Mario now lands on the Track about 70 units east of the staging box. Reaching the box itself costs roughly four more frames, which would give the tilt back.

## 1. Why the crossing cannot be made fast enough (`lipsquish::cross_budget`)

`cross_budget` runs the exact rider recurrence (each normal component moves 0.01 per tick toward `(dx, 500, dz) / |.|`) along a straight ground crossing from a rest load on the lava frontier to the f3515 staging point, and asks for which frame counts the boarding normal has a clean one-tick carry (`staging_box_fast`).

| Frontier load `(nx, nz)` | Rest point (offset from pivot) | Distance | Clean frame counts | Mean speed needed |
|---|---|---:|---|---:|
| `(0.30, 0.455)` | `(179, 271)` | 446 | none | – |
| `(0.35, 0.416)` | `(209, 248)` | 482 | 2–3 | 161 u/f |
| `(0.40, 0.372)` | `(239, 222)` | 519 | 6–7 | 74 u/f |
| `(0.413, 0.328)` (old departure) | – | 535 | 10 only | 53 u/f |
| `(0.45, 0.308)` | `(268, 184)` | 561 | 12–13 | 43 u/f |
| `(0.48, 0.260)` | `(286, 155)` | 590 | 16–17 | 35 u/f |
| `(0.50, 0.218)` | `(298, 130)` | 611 | 19–20 | 30.6 u/f |
| `(0.505, 0.205)` | `(301, 122)` | 618 | 20–21 | **29.4 u/f** (best) |
| `(0.51, 0.192)` and beyond | – | 624+ | none | – |

Three things follow.

- **The window is one to three frames wide for every load.** `nx` falls and `nz` rises by 0.01 on every crossing tick, so the margin `nx - nz` loses 0.02 per tick (the f3515 census minima fit roughly `nx >= nz - 0.15 * ny`).
- **More `+X` buys time, up to `nx ≈ 0.505`.** The old diagonal load allowed exactly 10 frames. The best frontier load allows 21. Beyond that `nz` starts too low to reach 0.41 in time.
- **Later Track ticks do not help.** From the old departure no frame count is clean at f3516–f3522, and for frontier loads the f3516–f3519 windows also need more than the slide-kick bound below.

The best case therefore needs a mean **29.4 u/f of world speed for 21 ticks from a standing start**. The live crossing measures **21.3 u/f**.

### Measured zero-A speed sources (live JP, `probe_fast_cross`)

| Move | Live result |
|---|---|
| Walk toward the corner (uphill side of the tilt) | stalls at 8–10 u/f (thrust `1.1 - fv/43` against slope `1.7 * 0.53`) |
| Walk along the level contour (downhill side) | gains about 1.8 u/f per tick, but the `+z` side sinks as `nz` grows: lava after 10 ticks at `fv` 25.8 |
| Slide kick (`Z`, then `Z|B`) | 32 u/f at once. It flies for 4–7 ticks only if the top face rises less than about 0.2–0.3 per unit along the heading; otherwise it lands on its first quarter step |
| Ground slide after the kick | loses 6–8 % per tick and is pulled 3.7 u/f² downhill: it curls off the `+z` edge into the lava mid-pyramid |
| Dive | needs walking `fv >= 29`, which only the contour run reaches, and that run ends in the lava first |

Airborne ticks are not free: Mario is off the pyramid, so `nx` **and** `nz` both relax by 0.01 and `ny` rises. The brief assumed the opposite.

The unit test `fast_cross_budget_exceeds_zero_a_ground_speed` checks one idealised bound: three set-up ticks at 10 u/f and then 32 u/f with no friction covers `30 + 32 * (frames - 3)` units, which is less than the distance for every frontier load's latest clean frame count. The margin is small for the best load (606 against 618 units), and that bound ignores both friction and the tilt lost while airborne. It is an estimate, not a proof. I did not find a zero-A sequence that comes close, and a moving start does not seem to fit: by my estimate the region where both tilt components hold is only about 40 units deep before the lava (not measured live).

### The other suggested levers

- **Higher `+X` with lower `nz`:** used, see above. It is the reason the shortfall fell from 0.14 to 0.05.
- **Lower `ny`:** the census minima scale with `ny` (roughly `nx/ny >= 0.36`, `nz/ny >= 0.51` at f3515). `ny` only drops at large radius, where a loaded corner is under the lava. The crossing already ends near `ny = 0.79`.
- **Later or earlier Track cycle, `Pause::GtPhase`:** timing is not the constraint. Mario already waits parked from f3377 to f3490. The Track passes the corner once per lap with the same geometry.

## 2. Code changes

- **`lipsquish.rs`:** `carry_shortfall` (smallest `(d_nx, d_nz)` that opens a staging box: the distance from `Carry::Clean` in rider frames), `cross_normal`, `CrossBudget`, `cross_budget`, `cross_budget_from`, `rest_offset`, `frontier_normal`. `LipTarget::load_local` moves from `(160, 96)` to `(175, 70)`.
- **`bitfs_pyramid.rs`:** departure target `DEPART_NX 0.41 → 0.45`, `DEPART_NZ 0.31 → 0.24`, `DEPART_SUM 0.72 → 0.69`.
- **`squishcancel.rs` (`lip_pad`):**
  - Departure is decided once while parked (`CROSS_FRAMES = 25`) and is then committed. The old per-frame "is the Track early?" check flipped back after departure and braked on the slope into the lava from the new load point.
  - `KICK_MAX_RISE = 0.30`: before the slide kick the heading is rotated toward the `+z` contour until the top face rises at most 0.30 per unit, so the kick leaves the ground.
  - Both remain general, zero-A (`forbid_buttons = 0x8000`), with no hardcoded inputs.

The crossing is sensitive. A 5–10 unit change of load point, or `KICK_MAX_RISE` 0.25 instead of 0.30, loses the boarding (slide into lava or a long flight over the Track). Two of the three load points I tried board with the committed settings.

## 3. Lever B: `BitFSSquishState` lava false positive

The lens kind only has `level`, `area`, `center`, `radius`, so the fix is a sphere: centre `(-2150, -2470, -300)`, radius `600.5`. Its lowest point is `y = -3070.5`, so every squish on the burning sheet (`y = -3071`) is outside, including v12's `(-1666.9, -3071.0, -974.2)` (distance 1024) and v3's `(-1945, -3071, -356)` (637). Track-carry squish and release frames are inside (f3516 entry 594.7, f3517 release 588.4, f3522 entry 558.2).

- `atlas_audit validate`: PASS, 0 errors, 0 warnings.
- `atlas_audit tas` on `v8_track_aligned_f3544_jp.m64` with `--max-root-frames 0 --max-loop-pct 1.0`: exit 0, root fallthrough 0f, controllable loops 10 (0.62 %), identical to the atlas before the edit.
- On `v3_squish_cell85662_jp.m64` (the lava squish) the lens was active with the old atlas and is silent with the new one.
- The lens shows `[DEAD]` on the v8 reference, as it did before: that movie contains no squish. There is no power-on non-lava squish movie to confirm the positive case, so that side rests on the distances above.

## 4. Tests

```bash
cd venturi
export CARGO_PROFILE_DEV_DEBUG=0 CARGO_PROFILE_TEST_DEBUG=0 RUSTC_WRAPPER= CARGO_BUILD_RUSTC_WRAPPER= \
       CARGO_TARGET_DIR=/workspaces/sm64-combined/sm64-AI-binds/venturi/target_wt
cargo test --locked -p obrrt-objectives -p venturi             # 717 passed, 0 failed, 22 ignored
cargo test --locked -p venturi --test bitfs_0xa_squish -- --nocapture   # 5 passed, 2 ignored
cargo test --locked --release -p obrrt-objectives print_cross_budget -- --ignored --nocapture
```

`target_wt` is shared by several worktrees and their artifacts collide: cargo can treat another worktree's `obrrt-objectives` build as fresh, which shows up as `cannot find function carry_shortfall`. `touch core/src/lib.rs search/src/lib.rs objectives/src/lib.rs spec/src/lib.rs engine/src/lib.rs` before the command forces this worktree's sources to be rebuilt.

New or changed tests:

- `lipsquish::tests::fast_cross_budget_exceeds_zero_a_ground_speed` and `carry_shortfall_measures_the_distance_to_a_clean_carry`.
- `live_v8_f3314_diagonal_load_and_track_carry_handoff` now asserts boarding on f3515 on the Track top, at most 25 rider frames, shortfall at most 0.06, no lava, HP `0x880`, zero A presses, and that the measured speed is below the best budget. Its landing-distance bound was loosened from 40 to 80 units to match the measured 71.4.
- `probe_fast_cross` (ignored): scripted crossing probe used for the table in section 1.

## 5. v13 command (`--dry-run` verified: "all checks passed; nothing launched")

```bash
cd venturi
python3 tools/venturi_cli.py run engine/atlases/bitfs_0xa_jp.json 10 --rom jp --threads 12 \
  --rng-seed 1313 --forbid-buttons 0x8000 \
  --seed runs/bitfs_0xa/v8_track_aligned_f3544_jp.m64 \
  --out runs/bitfs_0xa/jp_bitfs_0xa_v13_fast_cross_10m_12t \
  --trial-from 3314 --trial-goal zone:33.1 \
  -- --no-auto-speed --max-save-mb 256 --ts-frontier --ts-arrivals
```

I verified it from the worktree with `--no-gpu` added and the seed given by absolute path. `--forbid-buttons` must come before the bare `--`.

Given section 1, I would not expect v13 to find the cancel through the Track carry: the search starts 0.05 of tilt and 70 units away, and closing either costs the other. If it is run, the useful signal is whether `BitFSSquishState` stays at zero cells (no more lava hits) and how close `Tech::SquishCancel` gets.
