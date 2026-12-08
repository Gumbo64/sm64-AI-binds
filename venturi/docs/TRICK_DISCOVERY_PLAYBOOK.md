# SM64 Analytical Trick-Discovery Playbook ("Manifold → Seeded Venturi")

Generalizable 6-stage methodology distilled from our `423c748e` **RNG-free `FAST=1` TTC Pendulum Rocket** breakthrough (`525f` to `y=+5,883`, `-5,900f` vs climb, `20/20` RNG-free) and `0be66a9c` **PSS 0.5xA Butt-Bounce** analysis.

Use this whenever ordinary Go-Explore (`venturi`) or route-stitching stalls — major SM64 tricks live on **thin codimension-1 manifolds** (a `0.05u` corner snap, a 1-frame `fv/4` quarter-step clearance, a specific `vy` bounce or coin-spawn tangent) that random stick mutations have `< 10^-6` odds of stumbling into.

---

## The 6-Stage Discovery Loop

### Stage 1 — Read the Exact C Engine Inequalities First (Never Guess Physics)
Inspect `sm64-binds/sm64-port/src/game/` (`mario_step.c`, `mario_actions_airborne.c`, `mario_actions_moving.c`, `behaviors/*.inc.c`) for the exact thresholds governing the trick:
- Quarter-step horizontal displacement (`dx = vel[0] / 4.0`, `dz = vel[2] / 4.0` — 4 substeps/frame; high `fv` can skip clean *over* a wall or floor triangle, or clip a corner!).
- Exact action transitions (e.g., `ACT_SLIDE_KICK` wall-touch zeroing `fv`, `ACT_BUTT_SLIDE_AIR` bounce `floor->normal.y >= 0.9848077`, `ACT_FALL_AFTER_STAR_GRAB` death-plane skip, `KOOPA_RACE_WON` time-stop overlap).
- Object spawners & timers (exact `gGlobalTimer` modulo cycles, `random_u16()` call sites, coin initial velocity/yaw formulas).

### Stage 2 — Map the Exact 3D Collision & Object Geometry
Dump actual floor/wall/ceiling triangles (`levels/<course>/areas/*/collision.inc.c`) and live object positions/velocities/yaws (`python3 tools/venturi_cli.py inspect FILE --frames F1,F2 --objects --radius 5000`):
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

### Stage 5 — Hand Off to Seeded `venturi` (With Custom `Lens` / `Tech::*` Directive)
Never try to hand-script the entire rest of the star once you're on the manifold!
- Export the exact manifold-entry state via `venturi_cli.py slice` / deterministic script and launch `venturi_cli.py run --seed <manifold.m64> --trial-from <F> --trial-goal ... --threads 4`!
- Add a tight spatial `Lens` / `Stage` (or a new shaped `Tech::*` directive in `obrrt-objectives` via `--worktree`) so `venturi`'s 700k FPS WASM search turns the raw physics breakthrough into a full star grab and tightens every frame around it.

### Stage 6 — Lock In Frame-0 Verification & `#211` Invariance
- Run `python3 tools/venturi_cli.py verify FILE --rom jp --expect-stars N` (zero RAM edits!).
- Run `python3 tools/venturi_cli.py invariance FILE --at <entry_f> --until <exit_f> --trials 20 --mode both`.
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
3. **Verify the Legal Trajectory in WASM (`--seed` + `venturi`):**
   - Re-verify the discovered jackpot seed(s) in clean WASM (zero RAM pokes during the course!), hand off to seeded `venturi` to tighten Mario's movement around the zero-detour coin stream.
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



---

## 5. Impulse Source Discovery Guide (Local, Displaced & Cross-Level)

When geometry/physics inversion identifies a required single-frame position push `Δp_n` (e.g., `push_mario_out_of_object` wall/gate clip) or velocity impulse `Δv` (e.g., knockback, boost, bounce, throw) at target volume `V`, search for impulse sources in **3 concentric tiers** — never stop at Tier 1!

### Tier 1 — Nearby / Local Impulse Sources (Same Area, Within Load Radius `~4000u`)
1. **Position Pushers (`push_mario_out_of_object`, bypasses `fv/4` quarter-steps!):**
   - Bob-ombs (walking/fuse/held/dropped — classic BoB chain-chomp gate clip), MIPS, Chuckya, Bullies, Goombas, Koopas, Whomps, Thwomps, King Bob-omb, Pushable/Cork/Crazy Boxes.
   - Because `push_mario_out_of_object` applies raw `pos += Δp` *outside* Mario's normal wall-collision loop, a single-frame push `|Δp_n| ≥ wall_thickness + r` (`~30–60u`) puts Mario past the wall plane so the next frame's wall check pushes him **through** instead of back out.
2. **Velocity / Knockback / Bounce Impulses:**
   - Damage knockback (`fv = -48` / `-32`, lava boost, fire burn, enemy hit, bomb explosion, Amp zap), Spindrift/Fly Guy/Goomba/Koopa bounces, water currents/whirlpools, wind, moving platforms/pendulums/doors/unclamped seesaws.
3. **Low-Speed Quarter-Step Corner/Edge Clips (`|v_n / 4| > effective_overlap`):**
   - Not just `|v_n| > 400u` BLJ/PU slab skips! Exposed triangle seams and sharp corners often have `5–40u` overlap widths, achievable at ordinary `fv ≈ 35–65u` LJ/dive/slide speeds.

### Tier 2 — Non-Nearby / Displaced Enemies (Same Area, Pulled Far From `oHome`)
- Enemies are NOT stuck at their spawn! Check whether any actor in the course can be **transported** to `V`:
  - **Carried:** Bob-ombs, Crazy/Cork Boxes, Small Penguins, MIPS, Koopa Shells, **Chuckyas** (grab from behind -> carry/throw; Chuckyas also grab Mario and throw with huge fixed impulse!).
  - **Repeatedly Lured / Home-Stretched / Pushed:** Scuttlebug transportation (repeatedly aggro/bounce/re-home outside `oHome`), Goombas/Bullies/Boos/Fly Guys lured step-by-step across platforms, Koopa shell riding, Bob-omb chain-luring.
  - **Backward Feasibility Check:** Invert the actor's 5–15 line behavior backwards `t → t-k` while tracking `dist(mario(τ), actor) < load_radius` (`~4000u`) to compute the earliest frame the actor can arrive at `V`.

### Tier 3 — Cross-Area & Cross-Level Persistence (HOLP, Hands-Free, Cloning & Invisible Chuckya)
Whenever no local or displaced source exists in the target zone, check **cross-zone state that survives warps or level loads**:
1. **HOLP (`gMarioBodyState->heldObjLastPosition`, persists across ALL courses/areas!):**
   - Set `(x, y, z)` in Course A (holding a Bob-omb, Chuckya, Box, Penguin, or MIPS — e.g. WDW/Castle/BoB) where those exact coordinates are easy to reach, then enter Course B (e.g. TTC/BitS/HMC).
   - Triggering a **Hands-Free** or **Cloning** release in Course B snaps/spawns the object directly at that saved cross-course `(x, y, z)` — enabling remote pushes, bounces, clips, or star grabs with zero local enemies!
2. **Hands-Free, Cloning & "Invisible / Portable Chuckya" Glitches:**
   - Canceling a hold via warp/water/ledge/damage transition decouples Mario's hold state (**Hands-Free**) or duplicates the object in memory (**Cloning**).
   - **Chuckya Cross-Area / Invisible Chuckya (e.g. WDW downtown / warp transitions):** Carrying or cloning a Chuckya across loading/water/area transitions can render it **invisible** (unloaded/mismatched model or limbo state) or snap it via HOLP/spawn coordinates while preserving physics/grab/push interactions; **Transport Cloning** (releasing a clone while pushed by another entity) teleports both to the midpoint coordinate!
   - **Routing implication for `venturi`:** Cross-level HOLP / Hands-Free setups couple **two zones into one** — the setup visit must carry a `HolpTarget(x, y, z)` post-condition (extra Facet/Stage constraint in Zone A) so Zone B starts with the required persistent HOLP already armed!

### Hook into `venturi` (2-Layer Split)
- **Stage/Facet curried lambda (`bound_directives`):** Declares the *need* + weight — e.g. `(reach_volume(TargetVolume))(state)` or `(cross_wall(slab, need_dp_or_vn))(state)`.
- **Premade Source-Specific Inverse Directives:** Each implements one concrete source (`Inverse::Arc`, `Inverse::Cannon`, `Inverse::Fly`, `Inverse::Wallclip`, `Inverse::PusherClip`, `Inverse::EnemyLure`, `Inverse::DamageBoost`, `Inverse::HolpSetup`) and injects closed-form gen-0 GA / overlay candidates.

---

## 6. Master Venturi Inversion & Engine Toolbox Checklist

Permanent index of every core capability in our Venturi toolbox (implemented or queued across `--worktree` engine cycles):

1. **Curried `bound_directives` + 3-Mode `TargetVolume` (Stage/Facet level, keeping Facets pure):**
   - Dynamic RAM/live-geometry (`Painting`, `NearestDoor`, `Warp`, `ActiveStar`, `NearestCoin`, `Platform`), Guide-derived (`GuideTransition`), and Explicit 3D (`Box`, `Slab`, `Cylinder`) — **always full 3D volumes, never single center points**.
2. **Premade Source-Specific Inverse Directives (Overlay / GA Gen-0 Candidates):**
   - `Inverse::Arc` (free-flight LJ/TJ/DJ/Dive + stick-drift cones),
   - `Inverse::Wallkick` (parameterized `(fv_in, θ_in, q, prev_action)` pre-images),
   - `Inverse::Fly` & `Inverse::Cannon` (exact `ACT_FLYING` Wing Cap + hybrid ballistic→Wing-Cap vs regular Cannon),
   - `Inverse::Wallclip` (both high-speed BLJ/`±65,536u` PU slab skips `|v_n/4| > 2r + thickness` AND low-speed `fv ≈ 35–65u` corner/exposed-triangle-edge/seam clips),
   - `Inverse::PusherClip` (`push_mario_out_of_object` single-frame `Δp_n` clips: Bob-ombs, MIPS, Chuckya, Bullies, Whomps, boxes),
   - `Inverse::EnemyLure` (backward 15–90f enemy/coin state-machine inversion + `dist < 4000u` load-radius constraint discharge + Tier-2 displaced/home-stretched enemy transport),
   - `Inverse::DamageBoost` (knockback/lava/fire/explosion/Amp/wind/water-current impulses),
   - `Inverse::HolpSetup` (cross-zone HOLP / Hands-Free / Cloning / Transport Cloning / Invisible Chuckya setups).
3. **4D Live Collision & Slope Geometry (`tools/live_geom_analyzer.py` + `tools/ram_anomaly_diff.py`):**
   - Mario cylinder sweep (`r=50u, h=160u, step=78u, fv/4`), unclamped `oFaceAnglePitch` seesaws, moving pendulums/elevators/carpets, braking/sliding hyperspeed/hyperwalk slopes, and 0-bias seam/underside/0xA vertical-gain scanner (for PSS 0xA & novel skips).
4. **Visit-Scoped Cross-Zone Lenses:**
   - `RngLens` (pre-painting hub seed pinning + automatic backward seed propagation via `RngLut`),
   - `HolpLens` (visit-scoped `heldObjLastPosition` target-box carryover linking Zone A setup → Zone B release).
5. **Segment `RngLut` Hashmap (`2-byte` affine + `128 KB` `u16[65536]` nonlinear + `f⁻¹`):**
   - Hooked into `Archive::transplant_subtree`, `tools/rng_reorder.py`, and backward `RngLens` propagation (built strictly on finalized `<= +5f` visits/hubs).
6. **Cold On-Disk `K=3` Lazy Bucket Porting (`engine/src/archive.rs`):**
   - Normal `venturi` search sees ONLY 1 live champion per bucket (zero sampling dilution / RAM bloat).
   - Cold sidecar stores up to `K=3` diverse traces (Champion + RNG-diverse + Action-diverse, ~48 B/bucket).
   - Mass star reorders / faster prefixes attach O(1) `Unported(pending_root)`; first touch or dominance check lazily replays `#1` (waterfalling to `#2 → #3` only on failure/drift, re-inserting drifted-but-alive cells into their actual bucket, and never letting an unmaterialized ghost bucket reject a live verified cell).
7. **Precision Sub-Angles, Pause-Buffering, 3-Way Braking HSG & Convex-Corner Boosts:**
   - **Discrete N64 Stick Sub-Angles + Pre-Camera-Shift:** N64 `(stick_x, stick_y)` yields discrete `intendedYaw` angles relative to `gLakituState.yaw`; inverse solvers must check discrete stick reachability and allow pre-rotating the camera (`C-Left`/`C-Right`/`R`) 1–2f earlier to snap unreachable sub-angles onto the grid.
   - **Pause Buffering (`START` `0x1000`):** Include pause-buffer transitions in inverse physics for frame-1 unpause button holds/releases and buffered camera/action setups.
   - **3-Way `act_braking` HSG Slopes (not just C-Up!):** `act_braking` builds speed whenever slope gravity > braking friction and `should_start_sliding()` is skipped or false — classify ALL THREE legal triggers in `live_geom_analyzer.py`: (a) `C-Up` (`INPUT_FIRST_PERSON`, skips `should_start_sliding()`), (b) **shallow water** (`should_start_sliding()` returns false with neutral stick!), and (c) **sub-slip-threshold steep slopes** (steep enough to overpower braking friction with neutral stick, just under the surface class's slide threshold!).
   - **Convex-Corner Wall-Push Boosts:** Extend `Inverse::Wallclip` with convex-corner push preimages targeting 1-frame wall-push speed bursts (e.g., TTC:S3 alcove `45°` wall push moving `+144u` in 1 frame!).
