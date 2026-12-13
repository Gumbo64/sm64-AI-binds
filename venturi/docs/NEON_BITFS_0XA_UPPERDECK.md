# BitFS 0xA (JP) Atlas Upgrade, Audit & Track-Lip Non-Lava Squish Analysis

Branch: `neon/bitfs-0xa-upperdeck-and-atlas`  
Scope: `venturi/engine/atlases/bitfs_0xa_jp.json`, `venturi/tools/gpu_matrix/bitfs_track_squish.py`, `venturi/tools/gpu_matrix/test_bitfs_track_squish.py`.  
Zero Rust files touched; zero RAM edits; `0` A-presses preserved across all BitFS frames (`f2960..end`).

## 1. `bitfs_0xa_jp.json` Upgrade & Audit

### Key Fixes & Wiring
- **Merged duplicate `bound_directives` JSON key** inside `Course_BitFS` (previously the second `bound_directives` silently shadowed the first `ElevatorRide` / `SeesawPitch` / `bhvActivatedBackAndForthPlatform` entries).
- **Wired ABC Trials Pause stack:** `Pause::DiveRecover` (`10.0`, `wrap_b_dive_recover`), `Pause::GtPhase` (`8.0`), and zero-grid `PauseGtLens` (`BitFSPyramidTrackPauseGt`, `center=[-1780,-3000,-220]`, `radius=230`, `gt_mod=16`) on the Pyramid 2 → Track lip transfer threshold (zero dwell-wrap loops).
- **Wired full A-free Inverse + BitFS stack:** `Inverse::GoTo` (`14.0`), `Inverse::Arc` (`14.0`, including upper-deck/elevator boxes), `Inverse::DynGeo` (`16.0`, with `PyramidTilt`, `SeesawPitch`, `ElevatorRide`), `Inverse::SpeedBuild` (`10.0`), `Inverse::PusherClip` (`12.0`), `Inverse::EnemyLure` (`12.0`), `Tech::SquishCancel` (`24.0`), `BitFS::PyramidOscillate` (`18.0`), `BitFS::SeesawCrest` (`24.0`).
- **Explicitly disabled broken/A-only directives:** added `Tech::BljAny` to `exclude_directives` and set `"Tech::BljAny": 0.0` in `Course_BitFS.directive_weights` (alongside `Platform::ApexJump: 0.0`, `WallKick::*`, etc.).
- **Anti-bloat verified:** zero duplicate JSON keys, zero spatial grids/sectors outside `Stage` (`grid_log2=0`, `boss_grid_log2=0`, `yaw_sectors=0`, `sectors=0`), and `<= 16` values on all non-Stage lenses (`PauseGtLens.gt_mod=16`, `PhaseLens.phase_bins=8`, `BitFSPyramid2Tilt <= 16v`, `BitFSSeesawLoad = 12v`).

### `atlas_audit` Results (`venturi_cli.py audit-atlas`, JP ROM)

| Replay | Frames | Root Fallthrough | Controllable Loops | Validation | Key Active Lenses (0-flicker) |
|---|---:|---:|---:|---|---|
| `v9_angled_f3528_jp.m64` | 3,528 | **0f** | **10 (0.63%)** (`<= 1.0%`) | PASS (0 err, 0 warn) | `PauseGtLens`, `BitFSPyramidTilt`, `BitFSTrackTransfer`, `BitFSPyramid2Zone`, `BitFSPyramidSwing` |
| `v9_bully_pole_f4251_jp.m64` | 4,251 | **0f** | **10 (0.43%)** (`<= 1.0%`) | PASS (0 err, 0 warn) | `BitFSBullyNear`, `BitFSBullyInteraction`, `BitFSMovingPlats`, `BitFSPoleNear`, `BitFSPoles`, `BitFSMidPolesPlats` |
| `v7_seesaw_crest_f3751_jp.m64` | 3,751 | **0f** | **10 (0.55%)** (`<= 1.0%`) | PASS (0 err, 0 warn) | `BitFSSeesawLoad`, `BitFSPoleNear`, `BitFSPoles` |
| `v3_squish_cell85662_jp.m64` | 3,526 | **0f** | **10 (0.63%)** (`<= 1.0%`) | PASS (0 err, 0 warn) | `BitFSSquishState`, `PauseGtLens`, `BitFSTrackTransfer` |

All `[DEAD]` counts on any single replay are exclusively downstream/conditional lenses not visited by that prefix; across the four replays every BitFS lens is live with 0 flicker.

## 2. Live JP WASM Track-Lip Non-Lava Squish Gap Findings

All experiments ran on live headless JP WASM (`sm64_headless.jp.wasm`) from power-on with `0` A-presses (`f2960..end`), `cf & 4 == 0`, full HP `0x880`, and zero RAM edits.

### Four Exact Conditions for Non-Lava Track `ACT_SQUISHED` (`surface_collision.c` + `mario.c:550`)
For Mario to trigger `INPUT_SQUISHED` on Track (`fl=[85,0]`, `SURFACE_DEFAULT`, zero lava) under Pyramid 2 (`ce=[84,0]`):
1. **Track above lava:** `trk_y > -3071` (starts at **`f=3515`**, `trk_y = -3070`, rising `+6/f`).
2. **Inside Pyramid 2 ceiling triangle on Track:** `int(z) in [-306, z_edge]` and `int(x) >= x_west_corner`.
3. **Floor rejection (`find_floor` 78u snap rule):** `pyr_top_y(x, z) > y_mario + 78.0f`, otherwise `find_floor` selects Pyramid 2's top floor (`fl=84`) instead of Track (`fl=85`).
4. **Ceiling hit & squish range:** `2.0f <= pyr_ceil_y(x, z) - trk_y <= 150.0f` (`vec3f_find_ceil` passes `floorHeight + 80` and skips ceilings with `y - (h + 78) > 0`).

### Exact Verified Distance-to-Window Across All Tested Families
- **`v9_angled_f3528_jp.m64` (`wrap_b_dive_recover` + late micro-tweaks `f3495..3521`):**
  - 216 `B|START, 0, START, 0, B` trials + 1,000+ late-approach stick/kick micro-tweaks yielded `0` non-lava squishes and `0` `ACT_FORWARD_ROLLOUT` triggers from `v9_angled`'s slow walk (`fv = 9.6..16.1 < 29.0`; `can_dive` requires `ACT_WALKING` with `fv >= 29` or `ACT_FREEFALL`). Pausing froze Mario, Track, and Pyramid together (`Pause::GtPhase` cleanly shifts `gt` phase without disturbing alignment).
- **`west_lip_overlap` (`v10_west_lip_overlap_f3523_jp.m64`, `wait=-56`, Frame-0 verified):**
  - At `f=3515`, Mario is on Track (`fl=[85,0]`, `hp=0x880`) at `(-2212.49, -3070.0, -305.34)` with `n=(0.2035, 0.7522, 0.4203)` and Pyramid front edge `z_edge = -299`. Z is **inside `[-306, -299]`**, missing Pyramid's west edge (`x_min = -2203.2`) by `9.3` X-units, and `gap = 46 < 78` (`0` live `gap > 78` pixels).
  - Fine braking near `west_lip_overlap` (`wait=-54, x2=10, y2=-72, d2=15`, `f=3515`) reached `(-2110.52, -3070.0, -302.51)` against `z_edge = -303` (**`0.49` Z-units outside**, edge cross-product `+589`), where braking `-0.5u` in Z immediately snapped Mario back onto Pyramid top (`fl=84`, `y=-3033.13`) because `gap = 37.2 < 78.0`.
- **`west_corner_gap78` (`v10_west_corner_gap78_f3522_jp.m64`, `wait=-52`, Frame-0 verified):**
  - **First live power-on proof that non-lava Track `gap > 78` squish pixels exist without RAM edits:** at `f=3515` (`trk_y=-3070`, `n=[0.2462, 0.7765, 0.3803]`, `nx+nz=0.6265`), `gap78_squish_pixels()` finds **4 exact integer Track squish pixels**: `(-2191,-306)`, `(-2190,-306)`, `(-2189,-306)`, `(-2188,-306)` with `gap = 78.05..79.0` (`pyr_top_y = -2991 > -3070 + 78`).
  - At `f=3515`, Mario is still on Pyramid at `(-2157.93, -2997.86, -314.82)` (`8.8u` north, `30u` east), landing on Track 1f later at `f=3516` (`(-2174.89, -3064.0, -298.99)`, `gap=65 < 78`).
- **Convexity / Track-carry mechanism & Diagonal-Load Breakthrough (`nx + nz = 0.7582`):**
  - Because a straight ground quarter-step cannot exit and re-enter a convex triangle in 1 frame, entering a `gap > 78` pixel at `y = trk_y` requires landing on Track (`y=-3070`) at `f=3515` just west of the Pyramid corner (`x < x_west_corner`) so **Track's `(+8, +6, 0)` displacement carries Mario `+8` east under the corner on `f=3516`** (surviving 1f of off-rider relaxation, which requires `nx + nz >= 0.65..0.67` at `f=3515`).
  - Starting from `v8`'s sequential `+X` load (`f3531`: `nx=0.485, nz=0.061`) caps `nx + nz <= 0.6392`.
  - **Diagonal `(+X, +Z)` loading from level `(0, 1, 0)`** (`v8[:3314]` → center → diagonal `(+X, +Z)`) achieved **`nx + nz = 0.7582`** live on JP WASM (`f=3498`, `n=[0.3643, 0.8438, 0.3939]`, `y=-3059.4`, `hp=0x880`, `0` A-presses — within `0.0018` of the `0.7600` safe-riding envelope), proving multi-frame `f=3516` `gap > 78` squish windows (`gap=84..92`, `z in [-306..-304]`) are physically reachable above lava. Crossing from `(-1733, -484)` to the west corner while keeping `ny <= 0.78` and `fv > 12` requires a coordinated curved arc well-suited to `atlas_search` (`v8`) with `bitfs_0xa_jp.json` (`PyramidTilt (0.34, 0.42)` + `Tech::SquishCancel`).

### Frame-0 Verified `v10` Checkpoints (Outside Git, `runs/bitfs_0xa/`)

| File | Samples | A-presses (`f2960..end`) | End State | SHA-256 |
|---|---:|---:|---|---|
| `v10_west_lip_overlap_f3523_jp.m64` | 3,523 | `0` (563f clear) | `L19A1` Track `hp=0x880`, `f3515` lip `z=-305.34, nz=0.4203` | `a30087e908e0ae8cae3d2957e304cc04c2212811d40bd2a77080a36f35d6c039` |
| `v10_west_corner_gap78_f3522_jp.m64` | 3,522 | `0` (562f clear) | `L19A1` Track `hp=0x880`, `f3515` 4 live `gap>78` squish pixels | `05ad0a07c570382bd3531e8a5084a3c1040846ee3bad701339752483ca7f4781` |

## 3. Recommended `v8` `venturi_cli.py run` Command (After Opus #2 Rust Merge)

Verified via `--dry-run` (all flag checks pass; nothing launched):

```bash
cd /workspaces/sm64-combined/sm64-AI-binds/venturi
python3 tools/venturi_cli.py run engine/atlases/bitfs_0xa_jp.json 10 \
  --rom jp --threads 16 \
  --seed runs/bitfs_0xa/v8_track_aligned_f3544_jp.m64 \
  --out runs/bitfs_0xa/jp_bitfs_0xa_v8_squish_10m_16t \
  --trial-from 3314 --trial-goal zone:33.1 \
  --forbid-buttons A -- --max-save-mb 256
```

- Starts branching at `f=3314` (level `(0, 1, 0)` on Pyramid 2) so `Inverse::DynGeo(PyramidTilt 0.34, 0.42)` + `BitFS::PyramidOscillate` + `Tech::SquishCancel` + `Pause::DiveRecover` can discover the diagonal load (`sum ~ 0.76`) → `f=3515/3516` Track-carry non-lava squish cancel → `y > -1279` upper deck → Elevator `slot 75` → `L33A1`.

## 4. Verification Summary

- `unittest`: `tools.gpu_matrix.test_bitfs_track_squish` — **7/7 OK** (includes `AtlasTests` verifying zero duplicate keys, zero non-Stage grids, `<= 16v` lens caps, Pause + Inverse + BitFS wiring, `Tech::BljAny` disabled, and `PowerOnTests` verifying `west_lip_overlap` and `west_corner_gap78` + 4 live `gap > 78` pixels).
- `unittest`: `tools.gpu_matrix.test_bitfs_inverse` — **11/11 OK**.
- `venturi_cli.py audit-atlas`: PASS (0 errors, 0 warnings, 0f root fallthrough, 0.63% controllable loops on `v9_angled_f3528_jp.m64`).
- `venturi_cli.py verify --rom jp --expect-stars 0`: PASS on both `v10_west_lip_overlap_f3523_jp.m64` and `v10_west_corner_gap78_f3522_jp.m64`.
