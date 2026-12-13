# Neon ABC Trials `v6_paused` Frame-0 `0 met` Diagnosis & Fix

## Root Cause Summary

In `runs/abc_trials_0xa_v6_paused`, `atlas_search` ran 113,510 iterations (7,795 GA attempts across `Inverse::SpeedBuild`, `Inverse::Arc`, `Inverse::GoTo`, and `Pause::DiveRecover`) and achieved **`0` met**, stalling at `Max Y = 110`, whereas `cargo test --test abc_climb opening_from_power_on` climbed to Trial 13 (`Y = 5,213 @ f3,958`) on gen-0 of the exact same directives.

Reproducing `run.rs` step-by-step against `abc_trials.z64` + `sm64_headless_abc_trials.wasm` exposed a 3-part root cause chain:

### 1. Primary Smoking Gun: Unfiltered `skip_menu_pads()` Seeding in `run.rs` (`810`, `864`)
- When `atlas_search` launched from Frame 0 without `--seed` / `--load-m64`, `venturi/engine/src/run.rs` unconditionally called `search.seed(skip_menu_pads())`.
- `skip_menu_pads()` (`rust/src/util.rs`) is 1,680 frames long and presses **`A_BUTTON` (`0x8000`) on every even frame (`i % 2 == 0`)**, plus `START_BUTTON` on `f150..160` and `f200..300`, completely bypassing `--forbid-buttons 0x8000`.
- On ABC Trials, Mario spawns into `Trials` (`L9 A1`) on frame 20→21:
  - `skip_menu_pads()[20]` held **`A_BUTTON`**, causing Mario to spawn directly into **`ACT_JUMP` (`0x03000880`, `pos = [-7000, 42, 7750]`)** instead of **`ACT_IDLE` (`0x0c400201`, `pos = [-7000, 0, 7750]`)**, and injected **11 forbidden A-presses** into every cell's `f0..f20` prefix (verified directly in `runs/abc_trials_0xa_v6_paused/best.m64`).
  - None of the 23 seeded cells (`c1@f21..c23@f1680`) were `ACT_IDLE`: `c3@f32` (`ACT_JUMP_LAND`, `Y = 0`) and `f21` walking cells occupied the `Ascent01` bucket.
  - Before commit `fd53958` (`v5`), `Ascent01` had `"actions": ["idle", "freefall", "dive"]`, so a later `ACT_IDLE` cell could still enter its own bucket and trigger `EdgeRun`. After `fd53958` (`v6_paused`), `Ascent01` narrowed to `"actions": []`, so `ACT_JUMP_LAND` / `ACT_WALKING` permanently locked `ACT_IDLE` out of `Ascent01`.
  - Because `EdgeRun::detect` (`objectives/src/inverse/edge.rs:51`) requires `ACT_IDLE`, all three opening directives (`Inverse::GoTo`, `Inverse::Arc`, `Inverse::SpeedBuild`) dropped their `EdgeRun` gen-0 policy, producing `0 / 7,795` met.
  - Meanwhile, `pending_trial_seed` pointed to the terminal frame `c23@f1680` instead of `c1@f21`.

### 2. Secondary Bucket Shadowing & Cliff-Edge Target in `abc_trials_0xa.json`
- **`Traverse02` `y_tiers`**: With `"y_tiers": [365]`, frame `f63` (`Y = 222`, mid-rollout below the 236u ledge) and frame `f64` (`Y = 236`, the `met` landing on top of the ledge) collided in the same `(Stage voxel (-28,1,28), Traverse02 action=0, y_tier=0)` bucket, silently dropping the `Y = 236` winning endpoint on iteration 0.
- **`Ascent03 -> Stair1` target box**: Extending `max_x` to `-7300` (the literal cliff edge of the `[-7500..-7300]` `Stair1` platform) let GA shorten `Ascent03 -> Stair1` landings to `x = -7300.4..-7330.8`, where `step_policy` (`edge.rs:270`, requiring `>= 20u` runway) could not build speed to reach `Stair2`. `Stair1 -> Stair2`, `Stair2 -> Stair3`, and `Stair3 -> Ascent04` already used `100u` interior launch boxes.

### 3. GA-Fallback Lane Inflation in `archive.rs` / `search.rs`
- With `Ascent01..64` narrowed to `<= 2u` height slabs in `fd53958`, open-floor/air cells with `lenses = []` share `sub_prog = 3` (`min_y: 381`) with `Ascent03` and `Stair1..3`.
- When a GA batch selected a `lenses = []` cell (0 eligible directives under `--only-kinds 'Inverse::*,Pause::*'`), the fallback pellet discovered empty-space cells and credited `lane.succ += 1`, causing the 0-directive lane to hijack Thompson Sampling (observed `fallback: 11 -> 1,021` in 200 iterations, starving `Stair1`).

## Fix Applied

1. **General Engine Boot Seeding (`venturi/engine/src/search.rs`, `venturi/engine/src/run.rs`)**:
   - Added `Search::boot_seed_pads()` and `Search::seed_boot()`, called at both `run.rs` default-boot sites (`run.rs:810` and `run.rs:864`).
   - Strictly applies `cfg.buttons` (`--forbid-buttons` / `--require-buttons`) from Frame 0.
   - Probes up to 60 neutral (constraint-filtered) frames from power-on: ROM hacks that boot directly into gameplay (such as ABC Trials at `f21`) stop cleanly at the first controllable non-boot frame (`level != 1 && controllable() && !tree.busy(&st)`), landing in `ACT_IDLE` with zero forbidden buttons and pinning `pending_trial_seed` to `f21`.
   - Standard SM64 (US/JP) stays in boot/logo past 60 neutral frames and falls back to constraint-filtered `skip_menu_pads()` (identical 1,680-frame behavior under default buttons, while honoring `--forbid-buttons`).
2. **GA-Fallback Lane Credit Guard (`venturi/engine/src/archive.rs`, `venturi/engine/src/search.rs`)**:
   - Added `Archive::merge_batch_fallback()` and wired it into both sync `merge_ga` and async `AsyncDoneKind::Pellet { ga_fallback: true }`.
   - Fallback pellets still admit all discovered/improved cells and still earn lane credit on real milestone advances (`m.advanced`), but empty-space fallback novelty no longer inflates `lane.succ` above directive-bearing Lens lanes (cut fallback sprawl 13× in benchmark).
3. **Surgical Atlas Tightening (`venturi/engine/atlases/abc_trials_0xa.json`)**:
   - `Traverse02`: `"y_tiers": [365]` → `"y_tiers": [235, 365]` (preserves `f64 Y = 236` on `iter = 0`; `<= 8v`).
   - `Ascent03 -> Stair1` `Inverse::Arc` target box: `min: [-7500, 531, 3830], max: [-7300, 560, 3850]` → `min: [-7450, 531, 3830], max: [-7350, 560, 3850]` (same center `[-7400, 545.5, 3840]`, `100u` interior launch runway matching `Stair1..3`).
4. **Tests Added**:
   - Integration test `atlas_search_frame0_climbs_past_ascent04` in `venturi/engine/tests/abc_climb.rs`: runs actual `Search` + `seed_boot()` + `ga::expand` from Frame 0 with `forbid_buttons = A_BUTTON` and `only_kinds = Inverse::*,Pause::*`, asserting `ga.met > 0` on `iter = 0`, climbing cleanly through `Ascent01 -> Ascent02 -> Ascent03 -> Stair1 -> Stair2 -> Stair3 -> Ascent04`, and verifying zero `A_BUTTON` presses on every frame from Frame 0.
   - Unit test `ga_fallback_does_not_inflate_lane_succ` in `venturi/engine/src/archive.rs`.

## Verification Results

- **Default `Search` (`by_frames = true`, `scale = 1.5`, release)**:
  - `iter = 0`: **`16 / 16` (100%) GA met** (`Inverse::GoTo: 8/8`, `Inverse::Arc: 4/4`, `Inverse::SpeedBuild: 4/4`), `max_y = 236`, `0` A-presses.
  - `iter = 689`: **`151 / 724` (20.9%) GA met**, climbed **`Ascent01:21 -> Ascent02:73 -> Ascent03:109 -> Stair1:141 -> Stair2:172 -> Stair3:183 -> Ascent04:198`** (beating gen-0 `opening_from_power_on` `Ascent04:201` by `-3f`!).
- **Debug integration test (`atlas_search_frame0_climbs_past_ascent04`)**: Passed in **8.61s** (`iter = 0: 16/16 met`, `iter = 5: 70/87 met`, `Ascent04` reached at `Y = 980`, `0` A-presses).
- **Full Rust test suites**:
  - `cargo test --locked -p obrrt-objectives -p venturi --lib`: **410 + 265 passed, 0 failed**.
  - `cargo test --locked -p venturi --test abc_climb`: **11 / 11 passed** (23.57s).
- **Atlas audits**:
  - `atlas_audit validate --atlas engine/atlases/abc_trials_0xa.json`: **PASS** (`181` lenses, `6` stages, `0` errors, `0` warnings).
  - `atlas_audit tas --atlas engine/atlases/abc_trials_0xa.json --m64 jongyon_iCantTurnBackTime61b_3rdEra_2.m64 --rom abc_trials.z64 --from-frame0 --max-root-frames 0 --max-loop-pct 1.0`: **PASS** (`0f` root fallthrough, `527` / `0.97%` controllable loops, `0` `[DEAD]` lenses, `0` `[FLICKER]` lenses).

## Verified `v7_paused` Launch Command (`--dry-run` Passed)

```bash
python3 tools/venturi_cli.py run engine/atlases/abc_trials_0xa.json 10 \
  --rom us \
  --rom-file /home/vscode/.gemini/antigravity-cli/brain/cf4ff078-33d9-486a-be6c-3151a16569a2/scratch/abc_trials/abc_trials.z64 \
  --wasm-override /home/vscode/.gemini/antigravity-cli/brain/cf4ff078-33d9-486a-be6c-3151a16569a2/scratch/abc_trials/sm64_headless_abc_trials.wasm \
  --threads 12 --out runs/abc_trials_0xa_v7_paused \
  --trial-from 0 --trial-goal zone:25.1 --forbid-buttons 0x8000 \
  -- --only-kinds 'Inverse::*,Pause::*' --no-auto-speed --max-save-mb 256 --ts-frontier --ts-arrivals
```
