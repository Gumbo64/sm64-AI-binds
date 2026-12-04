---
name: oss2-directives-eta
description: Guides writing, tuning, debugging, and unit-testing OSS2 Directives (Objective/Generator) and ETA shaping functions, including bandit cooling, stay_in_lane rules, SM64 engine traps inside overlays, and analytical solver vs GA axis design. Activate when creating or fixing a Directive in obrrt-objectives, diagnosing Directive starvation or hijack in oss2/src/ga.rs, or tuning directive_weights and directive_rules.
---

# OSS2 Directives & ETA Engineering

## Mental Model: Directives + ETA + GA

In OSS2 (`oss2/src/ga.rs`), every GA expansion from an archive cell works in 4 steps:

1. **Generate**: `obrrt_objectives::Registry.generate(&st, &mut rng)` (plus optional `--directives` JSON) emits candidate `Objective`s ("Directives").
2. **Filter & Weight**: Keep candidates where `!modal`, `base_criteria(&st)`, `exists_in(&st)`, and `start_eta(obj, &st).is_finite()`. Each eligible Directive gets selection weight:
   ```
   w = obj.obj_weight(st) * m * fm
   ```
   - `raw_m = (met + 0.15 * succ + 1.0) / (tried + 2.0)` (`KindStats::rate()`, bandit learning).
   - `fm` = declarative Atlas weight (`Stage.directive_rules` -> `Stage.directive_weights` -> `Root.directive_weights`), or `frontier_kind_mult` if unset. Setting **`0.0`** cleanly disables a Directive in that Stage!
3. **Optional Closest-Bucket Snap**: With `p = 0.88`, OSS2 snaps to the cell in the Stage/Lane physically closest to `obj.steer_target(&st)` (skipped for momentum-chain Directives!).
4. **Open-Loop GA**: Runs `obrrt_search::ga::Worker::attempt_full` maximizing discounted **ETA decrease** (`eta(s_0) - gamma^t * eta(s_t)`), optionally shaped by the Directive's deterministic `overlay()` controller.

---

## Writing a Directive (`objectives/src/`)

Every Directive implements `obrrt_core::Objective` + `Generator`:

| Method | Contract & Best Practices |
|---|---|
| `generate(s, rng)` | Emit ONLY when physically reachable from `s`. Never emit on impossible states (e.g. drained moat for `VcutmBasementSblj`, or dead `0`-speed PU). Call `obrrt_core::geo::want_static_floors()` if the Directive queries level floor geometry! |
| `base_criteria(s)` | Fast precondition check evaluated before GA starts AND checked during eligibility. Keep identical to `generate()`'s hard gates. |
| `eta(s) -> Eta` | Return `Eta::Done` on goal completion, `Eta::Lost` immediately on unrecoverable states (void death, wrong level, `0`-speed PU, lost cap/hold), and a **strictly decreasing finite `Eta::Eta(f32)`** along every intermediate phase. |
| `steer_target(s)` | 3D `[x, y, z]` target used by closest-bucket snap and steering policies. Return `None` for purely velocity/state-based Directives. |
| `overlay()` / `input_mask()` | Deterministic frame-by-frame control hook that reads `(state, genome)` and outputs a `GamePad` (or overrides buttons/stick while leaving 1–2 GA axes free). |
| `ga_budget()` | Override `(pop, gens, horizon)` when a trick needs shorter/longer rollouts (default: `16 / 5 / 150` with 3× gen scale). |

### ETA Shaping Rules
- **Monotonic phase ladders**: Give each phase a strictly lower ETA floor so the GA never oscillates across phase boundaries (e.g., Phase 1 build speed `1000..400`, Phase 2 align & void exit `399..200`, Phase 3 PU hop `199..50`, Phase 4 door pull `49..0` -> `Eta::Done`).
- **Return `Eta::Lost` aggressively**: A dead state that returns a finite ETA looks "better" than falling slightly backward and wastes entire GA generations. Always return `Eta::Lost` for `in_pu() && |fv| < 200k && stored < STORED_SPEED_MIN`, wrong area, or missed irreversible triggers.
- **Never return `NaN`/`inf` from `eta()` on valid start states**: `start_eta()` silently drops any candidate whose initial ETA is non-finite.

---

## Bandit Cooling, `0.55` Floor Hijack & `stay_in_lane` (`oss2/src/ga.rs`)

### 1. The `0.55` Floor / `90% Star::Collect` Hijack Trap
In `oss2/src/ga.rs:578-597`, frontier-focused Directives with `fm >= 6.0` get a bandit floor `raw_m.max(0.55)` so high-value tricks keep getting tried even before their first success.
- **Failure mode**: If a distant or premature `Star::Collect` (e.g., `eta0 > 200` or before collecting 100 coins) gets `fm >= 6.0` with the `0.55` floor, it fails 100% of the time yet never decays below `0.55` — **hijacking up to ~90% of GA budget!**
- **Engine guardrails already enforced in `ga.rs`**:
  - `dead_kind`: once `tried >= 8 && met == 0`, the `0.55`/`0.15` floor is **disabled** (`floor_ok = false`), letting `KindStats::rate()` cool smoothly toward `0`.
  - `star_far_or_pre100c`: disables the floor for `Star::Collect` whenever `eta0 > 200.0` or `(allow_coins && st.coins < 100 && !is_100c_star)`.
  - **Strict 100c-first**: when a Stage sets `directive_rules` (`has_100c: false, max_coins: 99 -> Star::Collect: 0.0`), OSS2 automatically overrides `0.0 -> 40.0` **only** for the spawned `Star100c` object (`key.starts_with("Star100c ")`) while still blocking regular course-exiting stars!

### 2. `stay_in_lane` & Momentum-Chain Snap Exclusions (`ga.rs:642-680`)
- **Lane-locked Directives** (`RedCoin::Next`, `RedCoin::Chain2`, `Coins::*`, `Secrets::Tour`, `Tech::MipsClip`, `Bowser::ThrowAtBomb`, `Tuxie::ReturnBaby`, any `st.holding`, or pre-100c coin stages) ONLY snap to cells inside the **same Lane** so snapping never drops Mario's coins, red coins, or held object.
- **Momentum-chain Directives** (`Tech::HyperWalk`, `Tech::BljRun`, `Tech::Blj`, `Tech::ThiBlj`, `Tech::VcutmBasementSblj`) are **excluded from closest-bucket snapping** because snapping to a spatially closer `0`-speed cell destroys accumulated BLJ/slide speed! If you add a new speed-building Directive, add its kind to that exclusion list in `oss2/src/ga.rs:643-646`.

---

## Critical SM64 Engine Traps Inside Directives

| Engine Trap | Exact Symptom | Mandatory Fix |
|---|---|---|
| **`ACT_*_LAND_STOP` same-frame zeroing** | SM64's `execute_mario_action` `while (inLoop)` immediately runs `act_*_land_stop` on the **exact frame** `++actionTimer >= numFrames` (`6` for `ACT_LONG_JUMP_LAND`, `4` for `ACT_FREEFALL_LAND`/`ACT_JUMP_LAND`); neutral stick on that frame calls `landing_step()` and zeroes `forwardVel = 0.0`! | Cancel on `s.action_timer >= 5` (LJ land) / `>= 3` (freefall/jump land) **AND** explicitly handle `ACT_JUMP_LAND_STOP (0x0C00_0230)`, `ACT_DOUBLE_JUMP_LAND_STOP (0x0C00_0231)`, `ACT_FREEFALL_LAND_STOP (0x0C00_0232)`, `ACT_LONG_JUMP_LAND_STOP (0x0800_023B)`. |
| **`St.slide_vel` vs `forward_vel`** | `forward_vel` resets across level transitions/water, whereas `slide_vel` (`slideVelX/Z`) persists across `VCutM -> Castle Grounds` void/water warps! | Track `s.stored_speed()` (`hypot(slide_vel[0], slide_vel[1])`) and diagonal symmetry `|slide_vel[0] - slide_vel[1]|` directly on `St.slide_vel`. |
| **`in_dialog()` / `st.modal()` / `Busy=7`** | `eligible_focused()` returns empty on `st.modal()`; cannon aiming runs in `ACT_IN_CANNON` (`Busy=7`). | Never write a non-modal Directive expecting to fire during dialogs/menus; handle `Busy=7` via `Cannon::Fire`. |
| **`OnceLock<Option<Arc<[Tri]>>>` poisoning** | Querying level floor geometry before `L16 A1` loads caches `None` forever! | Use `OnceLock<Arc<[Tri]>>` (only initialize once `Some(tris)` is returned) and call `obrrt_core::geo::want_static_floors()` inside `generate()`. |
| **SM64 Trig LUT truncation** | SM64 truncates `(yaw as u16) >> 4` (floor, not round) — naive `stick_along()` misses `208k`-unit PU hops by `~576u`! | Round targets to LUT bin center `(((raw_yaw + 8) as u16) & !15) + 8` and solve exact integer `(sx, sy)` via grid search (`stick_exact_yaw()`). |

---

## Analytical Solvers vs GA Axes

Use deterministic math for what physics fixes uniquely, and reserve GA genes for the 1–2 genuinely sensitive degrees of freedom:
- **Solve analytically inside `overlay()`**: exact PU hop angles (`solve_pu_hop` with physical `k in 0..=3` friction ticks), `0x4000` (`+16384`) cardinal-angle turn dodging so Q-steps don't accidentally land on an intermediate PU, and exact LUT-center stick inversion (`stick_exact_yaw()`).
- **Expose 1–2 orthogonal GA axes**: map `genome.stick_x` and `genome.stick_y` to small, meaningful perturbations around the analytical nominal (e.g., `water_punch_yaw + genome.stick_x * 4` and `z_trig_west_pull + genome.stick_y * 8` in `vcutm_sblj.rs`), instead of asking the GA to discover raw stick trajectories across 60 frames.

---

## Validation & Smoke-Test Workflow

1. **Synthetic Unit Tests** (`objectives/src/...` + `oss2/src/tests.rs`):
   - Test `generate()` returns empty when preconditions fail (and non-empty when valid).
   - Test `eta()` returns `Eta::Lost` on dead states, strictly decreases across phases, and returns `Eta::Done` on the target state.
   - Test analytical helpers (e.g. `solve_pu_hop`, `is_land_stop`, `stick_exact_yaw`) directly.
   ```bash
   cd sm64-AI-binds/objective-rrt-v2
   CARGO_BUILD_JOBS=4 cargo test -j 4 -p obrrt-core -p obrrt-objectives -p objective-scattershot -p oss2 --lib -- --test-threads=4
   ```
2. **Rebuild Release Binaries**:
   ```bash
   CARGO_BUILD_JOBS=4 cargo build --release -j 4 -p oss2 --bin atlas_search --bin atlas_audit
   ```
3. **Targeted Live WASM Smoke Test** (isolate your Directive with `--only-kinds`!):
   ```bash
   ./target/release/atlas_search \
     --atlas oss2/atlases/<atlas>.json 2 \
     --rom ../baserom.jp.z64 --threads 2 \
     --only-kinds "Tech::YourDirective" \
     --seed <prefix.m64> --out /tmp/smoke_dir
   ./target/release/atlas_audit run --dir /tmp/smoke_dir
   ```
4. **Read the `atlas_audit run` Directive Table (`tried | met | succ | +added | ^improved`)**:
   - `tried > 20, met == 0, +added == 0` -> check `eta()` shaping, `base_criteria()`, or SM64 action/timer traps.
   - `tried == 0` -> check `generate()`, `start_eta()` finiteness, `OBRRT_TECH` / `Atlas.config.tech`, or `directive_weights: 0.0` / `exclude_directives`!
   - `met > 0` -> remove `--only-kinds`, verify full run integration, and verify Frame-0 `.m64` export with `atlas_audit run --verify`!
