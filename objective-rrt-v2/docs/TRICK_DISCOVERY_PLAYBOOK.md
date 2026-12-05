# SM64 Analytical Trick-Discovery Playbook ("Manifold → Seeded OSS2")

Generalizable 6-stage methodology distilled from our `423c748e` **RNG-free `FAST=1` TTC Pendulum Rocket** breakthrough (`525f` to `y=+5,883`, `-5,900f` vs climb, `20/20` RNG-free) and `0be66a9c` **PSS 0.5xA Butt-Bounce** analysis.

Use this whenever ordinary Go-Explore (`oss2`) or route-stitching stalls — major SM64 tricks live on **thin codimension-1 manifolds** (a `0.05u` corner snap, a 1-frame `fv/4` quarter-step clearance, a specific `vy` bounce or coin-spawn tangent) that random stick mutations have `< 10^-6` odds of stumbling into.

---

## The 6-Stage Discovery Loop

### Stage 1 — Read the Exact C Engine Inequalities First (Never Guess Physics)
Inspect `sm64-binds/sm64-port/src/game/` (`mario_step.c`, `mario_actions_airborne.c`, `mario_actions_moving.c`, `behaviors/*.inc.c`) for the exact thresholds governing the trick:
- Quarter-step horizontal displacement (`dx = vel[0] / 4.0`, `dz = vel[2] / 4.0` — 4 substeps/frame; high `fv` can skip clean *over* a wall or floor triangle, or clip a corner!).
- Exact action transitions (e.g., `ACT_SLIDE_KICK` wall-touch zeroing `fv`, `ACT_BUTT_SLIDE_AIR` bounce `floor->normal.y >= 0.9848077`, `ACT_FALL_AFTER_STAR_GRAB` death-plane skip, `KOOPA_RACE_WON` time-stop overlap).
- Object spawners & timers (exact `gGlobalTimer` modulo cycles, `random_u16()` call sites, coin initial velocity/yaw formulas).

### Stage 2 — Map the Exact 3D Collision & Object Geometry
Dump actual floor/wall/ceiling triangles (`levels/<course>/areas/*/collision.inc.c`) and live object positions/velocities/yaws (`python3 tools/oss2_cli.py inspect FILE --frames F1,F2 --objects --radius 5000`):
- Identify wall-corner snap intersections, null-floor OOB boundaries (for death exits), non-obvious bounceable slopes, and deterministic moving-object crossing frames (e.g., `FAST=1` giant pendulum crossing `+3860` at `rel=110` vs US `RANDOM=2` `rel=125`).
- Check approach side (`+Z` vs `-Z`, wall normal orientation) — approaching a corner from the wrong side silently hits the adjacent triangle!

### Stage 3 — Work Backward From the Target Manifold (Invariant Bracketing)
Write down the exact state vector `(pos, vel, fv, vy, yaw, action, obj_phase)` required 1–5 frames before the trick succeeds, then bracket the exact transition frame:
- Does Mario's `fv/4` quarter-step overshoot or graze the wall/floor?
- What `(vy0, a_off)` jump-release frame lands at the exact wallkick / ceiling / ledge-grab height?
- What `(spawn_frame, yaw, rng)` bounces a 5-value coin directly into the finish-flag pocket to overlap star spawns?

### Stage 4 — Collapse to a 1D/2D Analytical or GPU Triton Sweep
Turn the 200-frame problem into a tiny 1D/2D deterministic sweep (or RTX 4080 Triton kernel on `:18099`):
- Snap onto the corner/surface manifold to `< 0.1u` precision first (1D pump or 2D stick-angle sweep).
- Tune `A`-release offset (`a_off`), 1-frame early brake (`B`/`Z`), or 65,536-seed GPU coin-scatter / RNG pre-screening in milliseconds to hit the manifold cleanly.
- Verify the manifold entry is **100% controller-input legal** (zero RAM pokes except for initial one-shot diagnosis!).

### Stage 5 — Hand Off to Seeded `oss2` (With Custom `Lens` / `Tech::*` Directive)
Never try to hand-script the entire rest of the star once you're on the manifold!
- Export the exact manifold-entry state via `oss2_cli.py slice` / deterministic script and launch `oss2_cli.py run --seed <manifold.m64> --trial-from <F> --trial-goal ... --threads 4`!
- Add a tight spatial `Lens` / `Stage` (or a new shaped `Tech::*` directive in `obrrt-objectives` via `--worktree`) so `oss2`'s 700k FPS WASM search turns the raw physics breakthrough into a full star grab and tightens every frame around it.

### Stage 6 — Lock In Frame-0 Verification & `#211` Invariance
- Run `python3 tools/oss2_cli.py verify FILE --rom jp --expect-stars N` (zero RAM edits!).
- Run `python3 tools/oss2_cli.py invariance FILE --at <entry_f> --until <exit_f> --trials 20 --mode both`.
- **Prefer RNG-free / wide-basin manifolds** (like `FAST=1` TTC!): an RNG-free strat that ties or beats US is worth 10× more than a 1/65,114 trick because it unpins upstream splices across the whole 120★ run!

---

## Active GPU RNG Abuse & Multi-Object Slot Coupling (Embracing RNG for Crazy Lines!)

On 100-coin courses (`BBH`, `THI`, `HMC`, `JRB`, `SSL`, `BoB`, `WDW`, `SL`) and boss/enemy visits, don't only *avoid* RNG — **actively weaponize `gRandomSeed16`** on the RTX 4080 (`:18099`) to discover crazy no-detour coin launches and multi-enemy chains!

### The 4-Step GPU RNG-Abuse Pipeline (RAM Pokes for Discovery ONLY; Final `.m64` = Zero RAM Edits!)
1. **Per-Event 65,114-Bit Good-Seed Mask (`good_k[idx]`):**
   - For each target RNG event $E_k$ (e.g., *"5-value blue coin in THI bounces directly into Koopa's finish pocket"*, *"Goomba/Boo/FlyGuy/Box shoots coins straight along Mario's travel vector"*, *"Pokey/Moneybag drops coins tightly clustered"*):
   - Either evaluate SM64's exact C `random_u16()` coin-velocity/yaw formula across all `65,114` RNG indices on GPU in `< 1 ms`, **OR** run a fast **diagnostic-only WASM RAM-poke probe** (teleport Mario / trigger the kill / poke `gRandomSeed16`) to empirically map which RNG indices produce the jackpot outcome!
2. **Object-Slot Interleaving & GPU Shift-Intersection (`O(65114 × Δ)` in `< 2 ms`):**
   - SM64 executes objects in deterministic slot order (`gObjectPool` list order). If Event $E_1$ fires at RNG index $i$, intermediate objects/dust/particles consume $\Delta_{12}$ calls, and Event $E_2$ fires at $(i + \Delta_{12}) \bmod 65114$:
   - Run a GPU Triton shift-intersection across all $i \in [0, 65113]$ and feasible intermediate call counts $\Delta_{12} \in [\Delta_{\min}, \Delta_{\max}]$:
     $$\text{good}_1[i] \;\land\; \text{good}_2[(i + \Delta_{12}) \bmod 65114] \;\land\; \dots$$
   - This immediately outputs **both** the exact jackpot starting seed `i` **and** the exact required intermediate RNG count $\Delta_{12}$ (telling you whether to keep/kill an intermediate object in slot 2/3, or inject `k` dust puffs between $E_1$ and $E_2$!).
3. **Verify the Legal Trajectory in WASM (`--seed` + `oss2`):**
   - Re-verify the discovered jackpot seed(s) in clean WASM (zero RAM pokes during the course!), hand off to seeded `oss2` to tighten Mario's movement around the zero-detour coin stream.
4. **Legally Dial the Entry Seed From Frame 0:**
   - Use our merged `tools/rng_reorder.py`, `mine_toggle_bank.py`, nonlinear `rng_composer.py`, and pre-painting hub `RngLens` facets to hit the jackpot entry seed (or any seed in its GPU-discovered passing set!) with **100% Frame-0 legal controller inputs and zero RAM edits**.

---

## Per-Frame Reference Replay Reverse-Engineering Checklist (Mining US `7310M` with `gpt-6.2-astra`)

When reverse-engineering *why* a reference replay (like US `7310M`) beats JP on a visit without an accompanying human writeup, run a fast per-frame anomaly extractor over the visit (`jp_core` / `inspect --objects`) and flag EVERY frame matching any of these 6 signatures before designing the JP strat:

1. **Speed & Velocity Outliers:** `|fv| > 48` (BLJ, slide-kick carry, hyperspeed braking/swimming), `|vy| > 65` (butt-bounce, pendulum rocket, cannon), or sudden `Δpos > 100u/f` (clip, corner-snap, upwarp, warp).
2. **1-Frame Action & Cancel Signatures:** `actionTimer == 0` transitions, `ACT_SLIDE_KICK`, `ACT_WALL_KICK_AIR` (firsties), `ACT_LEDGE_GRAB` / glitchy ledge grab, `ACT_BUTT_SLIDE_AIR`, `ACT_WATER_PUNCH`, `ACT_BRAKING` on slippery slopes, `A+B` slope kicks, `C-Up`/pause buffers.
3. **Quarter-Step & Collision Boundaries:** Frames near walls/ceilings/ledges where `fv` is preserved instead of zeroed (compare `fv/4` quarter-step offset vs JP!), floor-normal discontinuities, null-floor OOB proximity (death-exit setups).
4. **Coin, Object & Time-Stop Overlaps:** Every frame where `coins` increments (`+1`/`+2`/`+5`), which object spawned the coin (slot, behavior, initial yaw/speed), distance to next star/flag, and whether Mario overlapped two cutscenes/spawns via `time_stop_flags` (like `THI V077`!).
5. **RNG Spikes & `gGlobalTimer` Alignment:** Frames where `Δrng_idx` jumps or where enemy movement/coin-launch depends on `gRandomSeed16`, plus exact `gGlobalTimer % N` phases of platforms, elevators, clocks, waves, and pendulums.
6. **JP vs US Delta Attribution:** Split the total visit delta strictly into: **(a) Hub/Act-Select/Dialog floor**, **(b) Missed movement/trick manifold**, and **(c) Missed RNG/coin-scatter abuse** — then attack (b) via the 6-Stage Manifold Loop and (c) via the 65,114-bit GPU Shift-Intersection solver!


