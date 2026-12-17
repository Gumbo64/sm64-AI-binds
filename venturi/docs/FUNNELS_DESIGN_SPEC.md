# Venturi Precomputed Funnels — Converged Design Spec & Handoff

> **Status (2026-12-16):** Design fully aligned with user; v2 prototype implemented and passing `cargo test` on isolated branch `astra/funnels-v1` in `/tmp/astra43_funnels_wt` (paused briefly while we clean Venturi's Core Engine P0/P1/P2 debt first so Funnels land cleanly on top of a rock-solid core).

---

## 1. Core Concept & Lifecycle: **Reverse Atlas → `funnel_build` → Baked Funnel**

A Funnel has **two distinct lifecycle phases** (analogous to a baked lightmap or compiled navmesh in game engines):

| Phase | Artifact | Role |
|---|---|---|
| **Build Time** | `engine/funnels/<name>.spec.json` (**Reverse Atlas**) | A small reverse-search spec declaring `domain`, `range`, `lenses`, `reverse_directive_weights`, and `free_fields`. Run offline once via `venturi_cli.py funnel build`. |
| **Run Time** | `engine/funnels/<name>.funnel.json` (**Baked Funnel**) | An immutable compiled preimage archive $F^{-1}(\text{range}) \cap \text{domain}$ mounted on a forward `Stage` in `star120_{jp,us}.json` (or `bitfs_0xa.json`), acting as a **Lens + soft Directive bundle** ("Glass Wormhole"). |

### Geometry: One-Way Permeable Tractor Beam
```text
   Forward atlas_search + Analytic::FunnelMatch (multi-mouth matcher)
                     \    |    /
               \      WIDE MOUTH      /   ← -m .. -max_neg_frames (broad capture rim)
                \                    /
                 \      DOMAIN      /     ← entire allowed interior (bounds + free_fields)
                  |      NECK      |      ← -1f .. -m (tight needle / problem area)
                  |________________|
                       [RANGE]            ← 0f goal state set (spout)
```

- **Range (`0f`):** the goal state set (e.g. `ZoneTransition(18, 1)` for Moat Skip, `P84 steep squish` for BitFS `0×A`, `CastleActionable` for Death Exits). Replaces motion-only `"TargetVolume"` / `"goal_set"`.
  - **Anytime Bidirectional Hourglass Loop (Single Loop, No Separate Passes):** whenever `range` is an *intermediate* bottleneck (e.g., BitFS `P84` squish range across all 8 corners + variable fabricated `Bully27` collision states), do **not** split into rigid sequential "forward pass then backward pass." Run ONE unified anytime Thompson loop inside `funnel_build` where each `range` root $R_i$ carries a live **`forward_utility` posterior** (via `venturi::sampling::BetaPosterior` + marketplace `forward_eval`) and a live **backward preimage**:
    1. **Arm 1 — Seed `range` root:** sample a fresh multi-spot `(Mario, P84, B27)` tuple across corners/spots and variable B27 collision parameters `(dx, dz, y/vy, yaw, fv, action)`.
    2. **Arm 2 — Forward step from $R_i$:** step $R_i$ forward in real WASM (measuring real collision + `>= 3.5×/4.13×` cancel gain, B27 window width, Mario hand-back/`L33A1` continuation, and B27 survival) and update $R_i$'s `forward_utility` posterior + best `forward_tail` live (duds like `0.32×` collapse immediately!).
    3. **Arm 3 — Backward step from $R_i$'s preimage:** unwind Mario+`P84` (`TiltUnwind`/`AirArc`, `(nx, nz) → 0`) and coupled B27 trajectories (`ObjectSlot 27`), prioritized by **`forward_utility(R_i) × reachability_ETA`** — so backward compute flows continuously to whichever squish spots are proving useful forward and starves duds automatically. Stop at any moment and you hold both verified forward continuations and matching backward mouths on the same `R_i` roots.
- **Domain:** the hard interior boundary — spatial/velocity/action bounds, `max_neg_frames`, and an explicit typed **`free_fields` whitelist** on top of a real base save state (blocks unreachable "Garden-of-Eden" fabricated states!).
- **Funnel Archive ($F^{-1}(\text{range}) \cap \text{domain}$):** there is **NO** separate "Mouth Lens" vs. "Domain Lens." Every verified state $M_i$ stored at any depth `-k` inside the Funnel Archive is a live entry portal ("mouth" simply refers to the wider outer rim of the same archive).
- **Rule of Thumb on `domain` Breadth:** always make `domain` generously wider than the strictly smallest known mouth (covering multiple actions, broad speed/yaw bands, and a generous spatial envelope) so `funnel_build` discovers faster/wider alternatives rather than locking into a legacy route's quirks.

---

## 2. Build Engine (`funnel_build`): **Pure Reverse Scattershot + Validator Cropping**

Because each verified reverse step costs 100×–1000× more than a forward WASM step (state restore + poke + `dt` step + end-to-end tail replay to `range` + `capture_radius` probing), **`funnel_build` uses pure Reverse Scattershot (no discarding population GA!)**:

1. **Frontier Selection (ETA + 2-Level Thompson):**
   - Either sample a fresh $S_0 \in \text{range}$ (inheriting 99% of world state from the base save state, varying only `domain.free_fields`), **or** pick an achieved Funnel cell $S_k$ via **Lane → Cell Thompson sampling** weighted by **normal Venturi ETA** (steering the preimage toward reachable approach regions: lower BLJ speed, flatter `P84` tilt `(nx, nz) → 0`, wider `capture_radius`, shorter total frames).
2. **Separate `Reverse::*` Directives + Explicit `Forward → Reverse` Mapping Table:**
   - Do **not** force a 2-in-1 forward+backward Directive trait. Forward directives output `pads`; `Reverse::*` directives output candidate `(S_pre, pads[0..dt])` under explicit mechanic assumptions (`can_apply(&S_child, &domain)` + `propose(...)`), checked against `required_free_fields ⊆ domain.free_fields`.
   - Maintain a single explicit `Forward → Reverse` mapping table (`Tech::Blj* → Reverse::BljUnwind`, `Analytic::Arc → Reverse::AirArc`, `Analytic::QuarterStep → Reverse::QuarterStep`, `Tech::WallKick → Reverse::WallKick`, `Platform::Tilt → Reverse::TiltUnwind`, `Mario::PosDist → Reverse::Shoot`; forward-only directives stripped cleanly & logged) for optional `"inherit_stage"` imports.
3. **Forward WASM Validator + Prefix Cropping + End-to-End Tail Replay:**
   - Roll backwards $k = 1 \dots T$ steps (`S_0 ← S_-1 ← … ← S_-T` with `u_-1 … u_-T`).
   - Verify each prefix **end-to-end** in real SM64 WASM (`S_-k` + `[u_-k..u_-1] ++ child.tail` reaches `range` and stays inside `domain`) — **zero drift accumulation!**
   - Crop at `k_valid`: `k_valid == 0` is culled; **every valid step `S_-1 .. S_-k_valid` goes straight into the `Lens` buckets** (zero valid preimages discarded!), keeping `(min neg_frames, max capture_radius)` per bucket.
   - Probe ±axis jitter (`pos`, `fv`, `yaw`) on accepted states to record real `capture_radius`, plus optional RNG/`gt` invariance tags (`rng_invariant`, `gt_mod`).
4. **Cold-Start Proof Discipline vs. Optional `funnel ingest`:**
   - **`--cold-start` (default proof benchmark):** ZERO reference movie inputs replayed — must work strictly from sampled `range` states + `Reverse::*` so Funnels can break genuinely unsolved ground (BitFS `0×A` `P84` steep-squish, novel Death Exits).
   - **`venturi_cli.py funnel ingest <best.m64>` (amplifier only):** feeds verified forward Glass Wormhole wins back into `.funnel.json` as new zero-assumption mouths and seeds for another reverse wave.

---

## 3. Mandatory 5-Layer Telemetry (`funnel_build`, `funnel audit`, `diagnose`)

Every invalid reverse rollout blames the `Reverse::*` directive's model, not the genome. Persist structured telemetry in `.funnel.json` and print a `diagnose`-style summary:

1. **Per-Directive State-Proposal Telemetry:** `proposals_total`, `in_domain`, `plausible`, `reject_domain`, `reject_plausibility`, `reject_precondition`.
2. **Per-Directive Genome / Cropping Telemetry:** `k_valid` (`mean`, `var`, `std`, `p50`, `p90`, `max`, `zero_rate` with `[BROKEN_REVERSE_DIRECTIVE]` if `> 80%`), exact **break-reason Pareto** (`step_mismatch_pos`, `step_mismatch_vel`, `step_mismatch_action`, `tail_missed_range`, `domain_bounds`, `plausibility`, `completed`), `mean_fail_pos_err` / `mean_fail_fv_err`, `wasm_frames_spent`, `valid_states_per_1k_frames`, `new_buckets`, `improved_buckets`, `mean_capture_radius`.
3. **Normal `Lens` & Archive Telemetry:** `lenses_top (name:cells/hits/vals)` + `LENS_BLOAT` checks, `neg_frames` depth histogram, `capture_radius` `p10/p50/p90`, `range` sampling yield (`tried / verified`).
4. **Thompson & Bandit Telemetry:** `thompson` (`cells`, `picks`, `unvis%`, `p50`, `top10%`, `lanes`, ETA `p10/p50/p90`) + `bandit` (`picks`, `entropy`, per-directive `pick_share`, `WEIGHT_STARVED`).
5. **Forward Capture Telemetry (`atlas_search` / `diagnose`):** `funnel_t1_hits`, `funnel_t2_hits`, `funnel_t3_pulls`, fixed `Funnel::Capture` `met` count, per-depth capture histogram, and `audit-atlas` `[DEAD_FUNNEL]` check.

---

## 4. Forward Integration: **3-Zone Soft-Bias "Glass Wormhole"**

When a forward `Stage` in `star120_{jp,us}.json` mounts `"funnels": ["moatwarp_vcutm_jp.funnel.json"]`, it plugs in as a **100% soft, optional bias** (Mario can always walk right past LBLJ or ignore the funnel if a faster outside route exists!):

1. **Outside `domain`:** Funnel `Lens` is silent (`None`) — zero bucket overhead.
2. **Inside `domain`, outside archive `capture_radius`:**
   - Optional coarse `FunnelDepthBand` lens (`<= 8` values, never exploding 100+ raw bucket IDs into the Stage key!).
   - Soft bias toward **`Analytic::FunnelMatch`** — queries the Funnel archive across **all** depths `-k` (permeable!), ranking candidate nodes $\{M_i\}$ by **total arrival time `t_cur + est_bridge_dt(S → M_i) + |M_i.neg_frames|`**, and bridging with existing `Analytic::*` (`GoTo`, `Arc`, `SpeedBuild`, `QuarterStep`).
   - Normal forward directives remain active; UCB bandit cools the Funnel automatically whenever the active goal isn't `range`.
3. **Inside any archive node $M_i$'s `capture_radius` (`Funnel::Follow` — Glass Wormhole):**
   - **Reuses `FollowGuide`'s first-class freewheel engine (`v85`):** plays `M_i.tail` straight through into `range`, **inserting every intermediate frame into the forward Stage archive** so later forward iterations can branch off mid-tail, cut deeper into the permeable wall, and **beat the Funnel's own precomputed tail!**
   - **Camera-yaw-invariant replay:** each tail step records world-space `(intended_yaw, intended_mag)` + `expected_cam_yaw`; if `cur.cam_yaw == expected_cam_yaw`, replay raw `(sx, sy)` bit-exactly; otherwise invert via `stick_for_yaw_and_mag(intended_yaw, cur.cam_yaw, intended_mag)`.
   - **Closed-loop drift recovery:** if drift knocks Mario off `M_i.tail` mid-freewheel, re-query the permeable archive for a nearby sibling $M_j$ before aborting.

---

## 5. Current Prototype Snapshot & Resume Checklist (After Core Engine Cleanup)

- **Worktree & Branch:** `/tmp/astra43_funnels_wt` (`astra/funnels-v1`, cleanly committed at **`9a428df`** — `1,445` Rust tests PASS, `30/30` Python CLI tests PASS, report at `runs/ds_swarm/shared_notes/opus21_funnels_v2_final_report.md`).
- **Cold-Start Proof Already Demonstrated (Opus #19–#21):**
  - `runs/o19/ladder.log` (`1m54s`, **0 replay inputs**): **11,606 verified cells across 15 BLJ speed-rung lanes (`-30f .. -72f`)**, median capture radius `pos=4u / fv=1 / yaw=64`.
  - Opus #21 (`9a428df`) achieved the **first-ever 100% cold-start Funnel capture from `f1680`** (`A1680`: `2` captures, `Tech::MoatWarpBlj` disabled, zero replayed inputs, entered `L18A1` at `f1965`), and tied `jp_v115` (`L18 = f1785`, `ctrl = f1851`, Frame-0 verified) on `P1692` and `L1579`.
  - **Next Moat Skip `-1f+` target after Core cleanup:** incumbent spends `f1760` turning `12803 → 12201`; pre-aiming the ladder at `f1693–1694` toward the `-30` mouths targets `L18 = 1784` (`-1f`), plus fixing `Funnel::Approach`/`Capture` credit attribution (captures fired inside other directives' rollouts).
- **Immediate Resume Steps After Core Engine Cleanup Lands on `master`:**
  1. Rebase `astra/funnels-v1` onto the cleaned `master` (so Funnels inherit clean lexicographic `stage_prog`, declarative `Lens` traits, fixed `Funnel::Capture` + `RolloutRecorder`, and CI core-purity compliance!).
  2. Finish the Moat Skip cold-start WR push (`L18 < 1785` / `ctrl < 1851`) with camera-yaw-invariant `Funnel::Follow` Glass Wormhole.
  3. Add typed `ObjectSlot` `free_fields` (`P84.nx/nz`, `Bully27`) and build the first **unsolved-ground Baked Funnels**:
     - **BitFS `0×A` `P84` steep-squish Funnel** (seeded from Opus #18's exact closed-form `range` in `/tmp/opus18_inverse_p84/p84_funnel_data.json`!),
     - **120★ Death Exit Funnel** (`range = CastleActionable`).
  4. Wire `doctor` staleness checks, `audit-atlas` `[DEAD_FUNNEL]`, `funnel ingest`, and `sm64-viewer` 3D mouth-cloud overlay.
