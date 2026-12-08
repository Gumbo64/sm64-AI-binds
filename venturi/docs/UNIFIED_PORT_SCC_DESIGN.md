# Unified Projected-Port, STRIPS-Segment & Nested SCC DAG Architecture for Venturi

This design reconciles **Engine Zones**, **Banking Zones**, **Soft Facets (`RngLens`)**, **16★ Cross-Map Star Swaps**, **120★ Visit Reordering**, and **Same-Course Painting-Loop Reordering (`SL`/`CCM`/`JRB`)** into one minimal, leak-free architecture — explicitly fixing all 6 design issues surfaced during the `feat/boundary-segments` (`7c53efb`) prototype.

---

## 1. Core Separation: Category Atlas vs. Route Graph

| Layer | Owns | Must NEVER Own |
|---|---|---|
| **Category Atlas** (`star120_jp.json`, `star16_jp.json`, `abc_0a.json`) | Allowed moveset & directives (BLJ vs no-BLJ, 0xA, etc.), per-course geometry/grids, physics lenses, and `missing_star`-gated `RngLens` choke points. | Hardcoded linear star-count gates (`min_stars: 21, max_stars: 21`), global visit-order `stage_bonus`, or cumulative `max_frames` barriers. |
| **Route Graph** (`route_graph.json` / `RoutePolicy`) | Which macro-paths are legal (pruning `120!` down to floor/course SCCs or candidate 16★ swaps), `GoalMode` (`StarCount` vs `StarBitset`), frontier priority (`route_progress`), and cached `Segment` portfolios. | Course physics, object hitboxes, or movement directives. |

---

## 2. Primitive 1: Abstracted Zone = Projected `Port` (`KeyMask + StitchMode`)

An engine `zone` is just one hardcoded projection `π(K) = (level, area)`. Generalizing it to **any subset of structured state fields** gives one uniform boundary type across the entire hierarchy — **without** littering atlases with `boundary: true` flags:

```rust
/// Structural state dimensions that may participate in a Port projection.
/// Intentionally EXCLUDES noisy kinematics (pos_voxel, vel, yaw_quad, health)
/// unless explicitly carried by a Soft bridge lens.
#[derive(Clone, Copy, Debug, PartialEq, Eq, Hash)]
pub enum PortField {
    CastleFloor,        // Lobby / Basement / Upstairs / Tippy
    CoursePainting,     // Shared painting jump-out/jump-in loop (e.g. SL, CCM, JRB)
    LevelArea,          // Traditional engine zone: (level << 8) | area
    ExitFromLevel,      // Which painting/door Mario exited into the hub (fixes pairwise hub walks!)
    TtcSpeed,           // gTTCSpeedSetting (0..3)
    WaterStep,          // WDW water level height band
    Caps,               // Wing / Metal / Vanish save_flags
    Keys,               // Basement / Upstairs key flags
    StarCount,          // Total stars (used by 16★ StarCount goals & star doors)
    StarBits,           // Exact 26-course bitmask (used by 120★ StarBitset goals)
    GtMod(u8),          // Exact gGlobalTimer % P, P ∈ {1, 2, 4, 8, 32, 64} (replaces lossy gt/15!)
    Rng,                // gRandomSeed16 (canonicalized to 0 when no future edge is RNG-pinned)
    SoftLens(u16),      // Mid-course declarative stitch facet (e.g. THI 95c / RngLens)
}

/// Markov / stitchability contract: what happens to fields NOT in `mask`?
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum StitchMode {
    /// Game engine resets all dropped kinematics/objects (painting/warp transitions).
    /// Raw inputs splice verbatim once Port fields match.
    Hard,
    /// Dropped kinematics/objects persist across the cut (mid-course checkpoints).
    /// Splicing ALWAYS runs `InverseRefFollow` (`try_analytical_rejoin` -> `ReachRoute`).
    Soft { max_bridge_frames: u16 },
}

pub struct PortSpec {
    pub mask: Vec<PortField>,
    pub stitch: StitchMode,
}
```

### Why this solves the 3 prototype pitfalls cleanly
1. **No `boundary: true` boilerplate:** `Hard` ports are inferred automatically at every `Hub <-> Course` warp transition (`LevelArea + ExitFromLevel + Caps + Keys + GtMod + Rng`). Only rare mid-level cuts declare a `SoftLens`.
2. **No spatial voxel leakage:** `PortField` never leaks `Stage`'s 3D `pos_voxel`, `vy_sign`, or `yaw_quad` into a `Hard` port.
3. **Exact `gt_mod64` everywhere:** Replaces `Cell::gt_phase = global_timer / 15` with `gt_mod64 = (global_timer & 63) as u8`. Empirically verified on all 199 transitions of JP 120★: `(entry_gt + duration) % 64 == exit_gt` holds with **0/199 mismatches**.

---

## 3. Primitive 2: STRIPS `Segment` (Multi-Zone, Phase- & RNG-Exact Edge)

A `Segment` is any verified input slice `Port_in --[inputs, Δf]--> Port_out`. It can span **one zone**, **multiple zones** (e.g. `L6A2 -> L13A1 -> L13A3 -> L13A1 -> L6A2`), a **mid-course sub-trick** (`Soft` port), or a **multi-star combo**:

```rust
pub enum RngAcceptance {
    /// Passes 100% of seeds (verified 32/32).
    Any,
    /// Verified subset of passing seeds (handles both 1/32 pinned & 20/32 partial visits!).
    Seeds(Vec<u16>),
}

pub enum RngTransition {
    /// Exact constant RNG-cycle step (5/68 commutative visits + ref seed).
    ExactBurn(u16),
    /// Measured (entry_rng, entry_gt_mod64) -> exit_rng cache from WASM replay.
    Table(HashMap<(u16, u8), u16>),
    /// Non-commutative RNG burn (63/68 invariant visits): exit seed is unknown without
    /// live replay, forcing any downstream Pinned edge to pay a `HubDial` or live-verify.
    Opaque,
}

pub struct Segment {
    pub id: String,
    pub entry_port: PortValue,
    pub exit_port: PortValue,           // includes `ExitFromLevel` for accurate hub walks
    pub stitch_in: StitchMode,          // Hard (verbatim) vs Soft (InverseRefFollow)

    // Monotonic STRIPS preconditions & effects (stays valid under reorderings & 16★ swaps!)
    pub requires_caps: u8,
    pub requires_keys: u8,
    pub requires_stars: u16,
    pub requires_absent_bits: [u8; 26], // stars collected by this segment (no duplicates)
    pub adds_bits: [u8; 26],
    pub adds_stars: u16,
    pub adds_caps: u8,
    pub adds_keys: u8,

    // Modular time (NEVER caches absolute gGlobalTimer!)
    pub duration: u32,                  // exit_gt = (entry_gt + duration) % 64
    pub gt_pass_mask: u64,              // ABSOLUTE bitmask over entry_gt_mod64 (rotated at ingest!)

    // RNG contract
    pub rng_in: RngAcceptance,
    pub rng_out: RngTransition,

    // Payload
    pub inputs: Vec<GamePad>,           // or file ref into shared_notes/phase_tails/
}
```

### Three First-Class Edge Patterns
1. **Shared Painting-Loop Segments (`PaintingLoop`):**
   - Consecutive visits to the same course (`SL:S1..S6`, `CCM:S1..S6`, `JRB:S1..S6`) share one identical `jump_out -> land -> jump_in` frame sequence; only the 1-frame act-select cursor changes.
   - Reordering `SL:S5+SL:100c` FIRST shifts its entry phase by `-2,729 ≡ -41 (mod 64)` at **0 frame cost** (`14/64` exact phases in `SL`, `30/64` in `CCM`, `24/64` in `JRB`).
2. **2D Pareto `HubDial` Edge:**
   - Dialing a target seed in a castle hub shifts *both* frames and `gt_mod64` simultaneously.
   - Modeled as `dial_pareto(cur_rng, target_rng) -> Vec<(dial_frames, dgt_mod64)>` (backed by `mine_toggle_bank` / `rng_composer` / GPU `:18099` LUT) instead of a single scalar cost.
3. **Floor-Safe `MenuPad` Edge:**
   - Valid only on verified selector/pausable frames, enforcing SM64's **`>= 10f` act-selector minimum dwell** (preventing overcounted slack like the 60-vs-50 JRB trap).

---

## 4. Primitive 3: Nested SCC Condensation DAG (`RouteGraph`)

```mermaid
flowchart LR
    S0["Lobby SCC\n(CCM, WF, BoB, PSS, BitDW, TotWC)"] --> S1["Basement SCC\n(HMC, LLL, SSL, DDD, CotMC, BitFS)"]
    S1 --> S2["JRB/SA SCC\n(JRB S1..S6, SA)"]
    S2 --> S3["Upstairs SCC\n(TTM, THI, SL, WDW)"]
    S3 --> S4["Tippy SCC\n(RR, TTC, WMotR)"]
    S4 --> S5["BitS + Bowser 3"]

    subgraph CourseSCC["Nested Course SCC (e.g. SL)"]
      direction TB
      P["Shared Painting Port\n(SL jump-out / jump-in)"]
      P --> V1["SL:S3 (55 mod 64)"]
      P --> V2["SL:S2 (52 mod 64)"]
      P --> V3["SL:S4 (1 mod 64)"]
      P --> V4["SL:S1 (61 mod 64)"]
      P --> V5["SL:S5+100c (1/64 gate)"]
      P --> V6["SL:S6 (42/64)"]
    end
```

### Hierarchical Exact Solver (Zero `120!` Blowup, `< 5 ms` Total)
1. **Level 1 — Course SCC Subset-DP (`2^k × 64`, `k ≤ 6` visits):**
   - For each course sharing a painting loop, run exact Held-Karp DP over `(visited_mask, gt_mod64)` (`≤ 64 × 64 = 4,096` states, **< 0.5 ms**).
   - Automatically finds the optimal internal star permutation (e.g. `SL:S5+100c` FIRST for `-41f`, or `['SL:S4']` before `SL:100c` for `-40f`) and emits a **Course Super-Edge Pareto Table**:
     `(entry_gt_mod64) -> (min_duration, best_star_order, exit_gt_mod64, dial_requirements)`.
2. **Level 2 — Floor SCC Subset-DP (`2^m × m × 64`, `m ≤ 5` courses/floor):**
   - Composes Course Super-Edges using pairwise hub connectors `Hub(prev_exit_level -> next_entry_level)` and 2D `HubDial` Pareto edges.
   - Supports **both** `GoalMode::StarBitset` (120★: must visit all courses in the SCC) and `GoalMode::StarCount(target)` (16★: pick any subset reaching `target` stars, freely swapping `WF:S1 -> BOB:S1` across maps!).
3. **Level 3 — Macro Condensation DAG (Topological Shortest Path):**
   - Chains Floor SCCs across irreversible gates (Keys, Cap switches, Star doors).
   - **RNG canonicalization:** whenever no remaining segment in the downstream DAG is RNG-pinned, canonicalizes `rng_seed = 0` so Dijkstra never multiplies states by unreachable RNG noise.

---

## 5. Primitive 4: Live Coupling Into `venturi` & `InverseRefFollow`

1. **`Archive` `RoutePolicy` Hook (kills the legacy 16★ landmine in `archive.rs:2031-2094`):**
   - `Archive` takes `Option<Arc<dyn RoutePolicy>>`:
     - `policy.admits(&port)` replaces hardcoded `min_stars`/`max_stars` atlas gates.
     - `policy.route_progress(&port)` replaces static `stage_bonus` (and prevents silent fallback to 16★ `stars.min(15)` clamping!).
   - Shipped `Pre*PaintingRng` lenses switch from `min_stars: 21, max_stars: 21` to `missing_star: (course, 6)` so they fire identically under every reordering.
2. **Closed-Loop Search ↔ Portfolio Loop:**
   - **Forward:** Whenever `atlas_search` + `InverseRefFollow` improves ANY `Segment` (or solves a `Soft`-port bridge like `THI 95c -> Koopa`), it registers the verified `Segment` into the `RouteGraph`.
   - **Re-plan (`< 5 ms`):** The Nested SCC DP immediately recomputes the global optimum — surfacing instant banks via same-course reordering (`SL`/`CCM`/`JRB`) without waiting for `mod 64` multiples.
   - **Demand-Driven Guidance:** The DP also reports the **highest-EV missing edge** `(Segment, target_gt_mod64, target_rng)` — telling the next worker wave the exact single segment variant whose discovery unlocks the biggest global Grand-Star drop.

---

## 6. Clean Implementation Roadmap (Zero Disruption to Live Pools)

1. **Step 1 (Engine hygiene — already 80% done on `feat/boundary-segments`):**
   - Drop `boundary: true` from `Spec`; keep exact `gt_mod64: u8` (`global_timer & 63`) across `archive.rs` / `speed.rs` / `search.rs`.
   - Fix `Pre*PaintingRng` in `star120_jp.json` to use `missing_star` instead of single-star `min_stars == max_stars`.
2. **Step 2 (`engine/src/segment.rs` v2):**
   - Upgrade prototype with `PortField` + `StitchMode::{Hard, Soft}`, `RngTransition::Opaque`, `ExitFromLevel`, 2D Pareto `HubDial`, and the 3-level **Nested SCC Condensation DAG** solver (`Course SCC -> Floor SCC -> Macro DAG`).
3. **Step 3 (`Archive` `RoutePolicy` hook + CLI `plan-route`):**
   - Wire `RoutePolicy` into `Archive::add_cell` (removing the legacy 16★ fallback trap) and expose `venturi_cli.py plan-route` so workers can query the SCC DAG directly to bank any segment win in milliseconds.
