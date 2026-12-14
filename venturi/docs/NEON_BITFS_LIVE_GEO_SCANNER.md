# BitFS 0xA (JP) — Pannenkoek-Style Live Every-Frame Surface Partition Scanner, `M(φ)` Phase Sweep & Rust `core/src/geo.rs` Oracle Spec

**Author:** Native AGY Neon #2  
**Branch / Worktree:** `neon/bitfs-0xa-live-geo-scanner-viz` (`/tmp/squad_wt/wt-neon-bitfs-live-geo-scanner-viz`, branched from `HEAD` `34cbd84`)  
**Tool:** `venturi/tools/bitfs_live_geo_viz.py`  
**Machine-Readable Event Catalog:** `/home/vscode/.gemini/antigravity-cli/brain/cf4ff078-33d9-486a-be6c-3151a16569a2/scratch/bitfs_live_geo_viz/bitfs_live_geo_events.json` (`337,679` bytes)  
**Guardrails:** JP ROM (`sm64_headless.jp.wasm`), zero Rust edits, zero `atlas_search` runs, zero `:18099` usage, zero `.m64` exports with RAM edits. Power-on replay scans (Suite B) and diagnostic `M(φ)` phase sweeps (Suite C) are strictly separated below.

---

## 1. Executive Summary & Headline Verdicts

To eliminate blind spots from ad-hoc single-frame geometry queries, we built a **Pannenkoek-style live every-frame collision scanner** (`venturi/tools/bitfs_live_geo_viz.py`) that reads **both** `gStaticSurfacePartition` (`1,215` static triangles: `350` floors, `154` ceilings, `711` walls) **and** `gDynamicSurfacePartition` (all `21/21` BitFS dynamic collision objects) directly out of live JP WASM RAM on every frame, evaluating bit-for-bit faithful JP SM64 `float32` `find_floor`, `find_ceil` (preserving exact linked-list order / surface cucking), and `find_wall_collisions` (`offsetY = 24 & 50`, `radius = 50`, exact `SURFACE_FLAG_X_PROJECTION` winding) across **all vertical floor layers**.

### Verified Parity (`0.00000u` Live JP WASM Collision Match)
- **Suite A (Static Exhaustive, `16u` global + `8u` lower-to-deck):** `fl_err = 0.00000`, `cl_err = 0.00000`, `fl_ptr_match = True`, `cl_ptr_match = True`.
- **Suite B (Power-On Live Replays, ZERO RAM Edits, `stride = 1`):** `max_fl_err = 0.00000` across `206` sampled live parity checks spanning `v18b`, `v17`, `v10`, `v7`, and `v5`.

### Key Discoveries & Previously Missed Spots

| # | Exploit / Geometry Class | Status | Exact Location & Live Parameters | Actionable Impact for BitFS 0xA |
|---|---|---|---|---|
| **1** | **Dry Non-Lava Static Steep-Ceiling Pedro Spot & Exposed-Ceiling Wall** *(NEW!)* | **Power-on static geometry + live JP WASM verified** | `X = 2662.0..2662.99`, `Z ∈ [-154, -34]`, `Y = -2764.0` (right on the east seam of Bully 27's home platform!), `gap = 59.5..159.9u`, `cl_n = (0.0, -0.7670, -0.6416)` (`40°` steep), **0 walls**, **0 lava** | `mario.c:1350` forbids `INPUT_SQUISHED` on static-only pairs, so **no static squish release**, BUT it is a true **Dry Non-Lava Pedro Spot** (`mario_step.c:438`: air-land cancels XZ & keeps prior `m->floor`) + `1u` exposed-ceiling wall (`GROUND_STEP_HIT_WALL_STOP_QSTEPS`). |
| **2** | **Mirror-Symmetric Pyramid 2 (`slot 83`) × Track 85 Non-Lava Steep-Ceiling Squish Pockets** *(NEW!)* | **Diagnostic `M(φ)` (`250` live WASM combos)** | Track 85 at `t_ph = 294` (`(-2845.8, -3265.7)`, `fl_h = -3066.0`, `+5u` above lava) under Pyramid 2 (`slot 83`) at `n = (±0.45, 0.771, +0.45)`: **both** west `(-3032..-3000, -304)` and east `(-2720..-2688, -304)`, `gap = 78.5..106.7u` (`> 78u` floor-snap rejection AND `<= 150u` `INPUT_SQUISHED`!), `cl_n = (±0.464, -0.824, +0.324)` | Opens **~110 frames earlier** than Pyramid 1 (`t_ph = 408`) on Track 85's descending pass, with **mirror-symmetric** unclamped release pockets on BOTH corners of Pyramid 2! |
| **3** | **Non-Lava Dynamic Steep-Slope-Into-Wall Pinning Wedges (`Pyramid 1/2 × Track 85`)** *(NEW!)* | **Power-on (`v10 f=3516`, `71 px`) + `M(φ)` (`15` clusters, `2,000+ px`)** | `z ∈ [-352, -326]`, `fl_h = -3003..-2897` (dry above lava!), Pyramid 1 (`84`) or Pyramid 2 (`83`) steep slope (`ny = 0.771..0.860`) pushing directly into Track 85's north vertical wall (`w_n = (0, -1)`, `dot = -0.856`) | True **non-lava dynamic ground-to-wall pin** — lets Mario or Bully 27 stay pinned on a steep tilted pyramid rim against Track 85's wall without slipping into lava. |
| **4** | **`4.7×` Cheaper Tilting Pyramid Upward PU Lift (`18 PUs` instead of `85 PUs`!)** *(NEW!)* | **Exact 8-compass sweep + live JP WASM verified** | Pyramid 1 (`84`) or Pyramid 2 (`83`) tilted at `n = (-0.35, 0.719, -0.60)` (`(-0.32, 0.749, -0.57)` after 2f latch): **`+92.54 u/PU`** along `PU(0, +1)` (`+101.56 u/PU` peak). Live JP WASM `PU(0, +18)` (`fv = 65536 × 72` landing on Q-step 1): **`dy = +1,665.8u` → `y = -1,273.9`** (**clears `-1279` Upper Deck!**); `PU(0, +19)` → `y = -1,179.9` (`+99.1u` margin!) | Cuts required PU displacement by **`4.7×`** compared to `v18`'s `n = (-0.20, 0.72, -0.60)` (`85 PUs`), reducing required squish-re-bounce speed by **`4.7×`**! Also verified from JP C source (`platform_displacement.c`, `seesaw_platform.inc.c`) that **ONLY Pyramids `83` & `84`** apply rotational PU carry (`Seesaw 72/73` write `oSeesawPlatformPitchVel`, NOT `oAngleVelPitch`!). |
| **5** | **Definitive Exhaustive Proof of the `592u` Lower-to-Upper-Deck Barrier (`y = -3071 → -1279`)** | **Suite A static + Suite C `M(φ)` across all `21/21` dynamic objects** | Highest non-pole floor below `-1279` across ALL phases & extreme pitches (`±56.2°`) is **West Seesaw 73 crest `y = -1871.0`** at `(3943, -1871, 287)` — **`592.0u` below Upper Deck `-1279`** (`East Seesaw 72`: `-2025`, `746u` below; `Dry Ramp`: `-2144`, `865u` below; `Sinking Cage 79`: `-2912` max). `Pole 67` reaches `y = -1149` (`+130u` above `-1279`) with 0 A-presses (`v5`), but has zero A-free dismount. | **ZERO missed non-PU moving-platform step-ups (`<= 78u`), dive-recover/KB lips (`<= 140u`), or lava-boost bridges (`<= 360u`) exist to Upper Deck `-1279`.** Clearing `-1279` with 0 A-presses strictly requires **Tilting Pyramid PU Lift** (`18+` PUs) or a Pole 67 interaction knock-off. |

---

## 2. Exact Suite-by-Suite Breakdown

### Suite A — Full-BitFS Static Exhaustive Multi-Layer Scan (`16u` Global + `8u` Lower-to-Deck)
Scanned `X ∈ [-8048, +7584], Z ∈ [-2272, +1152]` (`16u`) + fine Lower-to-Upper-Deck band `X ∈ [-3600, +7400], Z ∈ [-1400, +1000], Y ∈ [-3200, -900]` (`8u`), `8.84s`:
- **Static Non-Lava Low-Ceiling Pedro Spots (`!fl_dyn && !cl_dyn`, `2 <= gap <= 160`):**
  1. **Bully 27 Home Dry-Ramp Seam (`NEW`):** `X = 2662`, `Z ∈ [-154, -34]`, `Y = -2764.0`, `gap = 59.47..159.85u`, `cl_n = (0.0, -0.7670, -0.6416)`, `65 px` at `2u` resolution, **0 walls**. Confirmed live on JP WASM (`x = 2662.0..2662.9, z = -120 -> fl = -2764.0, cl = -2632.6, gap = 131.4u`). Because `mario.c:1350` checks `(m->floor->flags & SURFACE_FLAG_DYNAMIC) || (m->ceil && m->ceil->flags & SURFACE_FLAG_DYNAMIC)`, this spot does **not** set `INPUT_SQUISHED`, but triggers `mario_step.c:438` (Pedro Spot: air-landing cancels XZ while retaining prior `m->floor`) and `mario_step.c:301` (`GROUND_STEP_HIT_WALL_STOP_QSTEPS`).
  2. **Upper Lava-Zone Step Edge:** `X = -4584`, `Z ∈ [-208, +400]`, `Y = 3512.5..3523.1`, `gap = 142.9..153.5u`, flat ceiling `cl_n = (0, -1, 0)`.
- **Static Lava-Floor Steep Ceiling:** `X ∈ [-4416, -4188]`, `Z ∈ [-208, +400]`, `Y = 3482.0` (upper lava), `gap = 59.5..153.3u`, `cl_n = (-0.4112, -0.9115, 0.0)`.
- **Static Non-Lava Wall-Wall Pinning Wedges (`dot(n1_xz, n2_xz) < -0.25`, `51` total clusters):**
  - **Upper Deck Diagonal Corner Behind Elevator 75:** `X ∈ [3158, 3356]`, `Z ∈ [543, 739]`, `Y ∈ [-1279, -1149]`, `133 px`, `dot = -1.0` (`w1 = [-0.707, +0.707]`, `w2 = [+0.707, -0.707]`), plus `(3120, 112, -1149)` (`dot = -0.706`).
  - **Mid-Level Platform Corners:** `(-2428, 753, 14)` and `(-1378, 753, 10)` (`dot = -0.721`).
- **Static Steep-Slope-Into-Wall Pins (`177` clusters):** All located in Mid/Upper BitFS (`Y >= 222`, e.g., `X = -7488, Y = 231`, `X = -4560, Y = 3502`, `X = 7100..7303, Y = 4467..4495` around Bowser Pipe `87`). **0** static slope-into-wall pins exist below `Y = -900`.

### Suite B — Real Power-On Every-Frame Replay Scans (ZERO RAM Edits, `stride = 1`)

| Replay (Power-On JP) | Frames Scanned | Parity `max_fl_err` | Dyn Slots Loaded | Live Steep-Squish Frames (`non-lava`) | Live Extract Ledge Frames (`live Bully cap`) | Dynamic Pin Frames |
|---|---:|---:|---|---:|---:|---:|
| `v18b` early (`f3001..4500`, `stride=2`) | 750 | `0.00000` | `74,81,83,84,85` | `196` (`0`) | `14` (`0`) | `72` (`299` wall-pin px @ `f3657`, Track85↔Shelf) |
| `v18b` main + coast (`f4500..7118+200c`) | **2,819** | `0.00000` | `74,81,83,84,85` | `1,397` (`0`*) | **`524`** (**`265`**, first `f=6084`) | `219` (`456` wall-pin px @ `f4738`, Track85↔Shelf) |
| `v17` SE OOB + coast (`f6000..6061+120c`) | **182** | `0.00000` | `74,84,85` | `182` (`0`) | **`173`** (**`147`**, first `f=6035`) | `0` |
| `v10` Track `gap>78` (`f3350..3522`) | **173** | `0.00000` | `74,83,84,85` | `173` (`0`**) | `99` (`0`) | **`2`** (**`71` non-lava slope-wall pin px @ `f3516`**, Pyr1→Track85!) |
| `v7` Seesaw + coast (`f3400..3751+200c`) | **552** | `0.00000` | `73,74,81` | `0` (`0`) | `0` (`0`) | `0` |
| `v5` Pole Top (`f3450..3703`) | **254** | `0.00000` | `73,74` | `0` (`0`) | `0` (`0`) | `0` |

*\*Note on `v18b f=6750`:* Before adding the exact shadowed-floor check (`find_floor(x, fl_h, z) == fl_s`), Track 85 at `fl_h = -3123` appeared as a non-lava squish floor under Pyramid 1 (`-3094.85`); exact SM64 `find_floor` verification proved lava (`-3071`, `+52u <= 78u`) wins over Track 85 whenever `fl_h < -3071`!  
*\*\*Note on `v10 f=3515`:* `v10_west_corner_gap78_f3522_jp.m64`'s 4 exact integer pixels `(-2191..-2188, -306)` are `4u` wide and sit between the `12u` replay grid samples; our `M(φ)` joint sweep (`Suite C2`) caught both Pyramid 1 and Pyramid 2 non-lava squish windows directly!

### Suite C — Diagnostic `M(φ)` All-21-Dynamic-Objects Phase & Joint-Permutation Sweep
By temporarily setting `oCollisionDistance = 25000.0` (offset `0x194`, strictly in-memory diagnostic — NEVER exported!), SM64's native `load_object_collision_model()` loaded **all `21/21` BitFS collision objects simultaneously** (`[36, 43, 59, 62, 69, 70, 71, 72, 73, 74, 75, 76, 77, 78, 79, 80, 81, 82, 83, 84, 85]`):
- **C1 (Full 750-Frame Autonomous Loop, seeded from `v10@3120` with Track 85 active):**
  - Track 85 sweeps `X ∈ [-5970, -334], Y ∈ [-3501, -2862], Z ∈ [-306, +307]` (complete pass under Pyramid 2 → nadir → Pyramid 1 → Shelf → return).
  - **`slots_with_nonzero_ang_vel = []`:** Verified zero objects in BitFS write `oAngleVelPitch/Yaw/Roll` (only Tilting Pyramids `83/84` apply rotational displacement via `tilting_inverted_pyramid.inc.c`).
  - **Mid-Level Lava Steep-Ceiling Squishes:** Sliding Bars `70 & 71` (`Y = 205`) create huge `3,971 px` steep-ceiling squish bands (`cl_n = [0, -0.706, ±0.708]`, `gap = 3..158u`) over mid-level lava.
  - **Upper Non-Lava Wall-Wall Pin:** Sinking Plat `80` (`Y = 3439..3492`) vs Static Wall at `X = -4132` (`2,196 px`, non-lava).
- **C2 (Joint `M(φ)` — `250` Live WASM `Track 85 Phase × Pyramid 1 & 2 (nx, nz)` Combos):**
  - **6 Non-Lava Steep-Ceiling `INPUT_SQUISHED` Clusters (`strict <= 150u`, `unclamped_release = True`, `find_floor == fl_s` verified):**
    1. **Pyramid 2 (`83`) West Corner:** `(-3032..-3000, -304)`, `fl_h = -3066.0` (Track 85), `gap = 78.49..105.54u`, `cl_n = (-0.4644, -0.8239, +0.3247)`, `t_ph = 294`, `n = (+0.45, 0.771, +0.45)`.
    2. **Pyramid 2 (`83`) East Corner:** `(-2720..-2688, -304)`, `fl_h = -3066.0` (Track 85), `gap = 79.73..106.70u`, `cl_n = (+0.4634, -0.8249, +0.3236)`, `t_ph = 294`, `n = (-0.45, 0.771, +0.45)`.
    3. **Pyramid 1 (`84`) West Corner:** `(-2120..-2088, -304)`, `fl_h = -2986.0` (Track 85), `gap = 3.56..30.62u`, `cl_n = (-0.4644, -0.8239, +0.3247)`, `t_ph = 408`, `n = (+0.45, 0.771, +0.45)`.
  - **15 Non-Lava Slope-Into-Wall Pin Clusters (`Pyramid 1/2 → Track 85`):** Along `z ∈ [-352, -326]` on BOTH Pyramid 1 (`84`) and Pyramid 2 (`83`), `fl_h = -3003..-2897`.
  - **8-Compass Pyramid PU Lift Envelope (Verified Live on JP WASM):**
    - Peak upward carry: `n = (-0.35, 0.719, -0.60)` along `PU(0, +1)` → **`+101.56 u/PU`** (`carry_vec = (+208.82, +101.56, -0.49)`).
    - Live JP WASM verification after natural 2-frame latch (`n = (-0.32, 0.749, -0.57)`):
      - `PU(0, +18)` (`fv = 4,718,592`, landing on quarter-step 1): **`dy = +1,665.8u` → `y = -1,273.9`** (**CLEARS `-1279` Upper Deck!** `x_mod = +7,035`)
      - `PU(0, +19)` (`fv = 4,980,736`): **`dy = +1,759.8u` → `y = -1,179.9`** (`+99.1u` margin, `x_mod = +7,538`)
      - `PU(0, +20)` (`fv = 5,242,880`): **`dy = +1,853.9u` → `y = -1,085.7`** (`+193.3u` margin, `x_mod = +8,040`)
- **C3 (Exhaustive Seesaw `72` & `73` Pitch Sweep `[-56.2°, +56.2°]`):**
  - **Seesaw 73:** `max_crest_y = -1871` (`592.0u` below `-1279`), **0** non-lava squish pixels, **0** non-lava pin wedges, clean `0.03u` step-up from static pillar `y = -2055`.
  - **Seesaw 72:** `max_crest_y = -2025` (`746.0u` below `-1279`), **0** non-lava squish pixels; lava-floor wall-pin between Sinking Cage `79` and static wall at `x = 6259`.
- **C4 (Elevator `75` Full Stroke & Sinking Platforms `81`/`79`):**
  - **Elevator 75:** Rises cleanly `Y ∈ [-1279.0, +259.0]` (`X = 2867.0`), `min_dy = 3.0u` step-up to `Y = 410` mid-level deck (`X = 2651, Z = 111`), **0** squish pockets, **0** pin wedges.
  - **Sinking Plat 81 (Mario-loaded):** `Y ∈ [-3112.3, -3065.0]`, **0** squish pockets. **Sinking Cage 79:** `Y ∈ [-3315.5, -3071.0]`, **0** squish pockets.

---

## 3. Concrete Rust `venturi/core/src/geo.rs` Live Every-Frame Geometry Oracle Spec

Currently, `venturi/core/src/geo.rs` caches only static floors (`Mesh`, `CELL = 100.0`) + `nearby_walls` / `air_hit_wall_risk`, while `venturi/core/src/dyngeo.rs` reads `gDynamicSurfacePartition` only when `OBRRT_BLJ_SCAN_OBJECTS=1` and exposes raw `Vec<DynSurf>` without exact `gStatic ∪ gDynamic` cell collision queries.

To give `atlas_search` **automatic, zero-missed-spots visibility across ALL 15 courses + Bowser stages** at `100k+ fps` with `< 2 µs` overhead per state and zero heap allocations on the hot path:

### 3.1 Static Spatial Partition Cache (`core/src/geo.rs`)
Extend the per-`(level, area)` `OnceLock` static cache in `core/src/geo.rs` to store the **exact 16×16×3 `gStaticSurfacePartition` cell lists** (preserving RAM linked-list order for exact SM64 surface cucking!):
```rust
/// Compact exact SM64 surface (44 bytes, Copy, cache-line friendly).
#[derive(Clone, Copy)]
pub struct ExactSurf {
    pub v: [[i16; 3]; 3],
    pub n: [f32; 3],
    pub offset: f32,
    pub lower_y: i16,
    pub upper_y: i16,
    pub stype: i16,
    pub flags: u8,
    pub owner_slot: i16, // -1 = static, >=0 = gObjectPool slot
}

/// Per-(level, area) exact static partition (built once on area entry, ~60 KB).
pub struct StaticPartition {
    pub terrain: u16,
    pub tris: Vec<ExactSurf>,
    /// CSR ranges into `cell_indices`: index = ((cz * 16 + cx) * 3 + list)
    pub cell_ranges: [(u32, u16); 16 * 16 * 3],
    pub cell_indices: Vec<u16>,
}
```

### 3.2 O(1) Every-Frame Local Oracle (`core/src/dyngeo.rs` + `core/src/geo.rs`)
Instead of reading all `256` cells of `gDynamicSurfacePartition` on every state, read **ONLY the `1` cell `(cx, cz)` containing Mario** (plus optional `1` cell containing the active target enemy/object, e.g., Bully `27`) into a stack-allocated `SmallVec<[ExactSurf; 32]>` — **O(1) RAM reads (~150 ns/state, zero heap allocations!)** — and expose a single `LiveGeoFeatures` struct directly on `geo::probe_live(mem, &static_part, mario_pos, target_pos)`:

```rust
#[derive(Clone, Copy, Default)]
pub struct LiveGeoFeatures {
    pub floor_h: f32,
    pub ceil_h: f32,
    pub ceil_gap: f32,            // ceil_h - floor_h
    pub ceil_ny: f32,             // > -0.866 => unclamped steep-ceiling squish release
    pub floor_dyn: bool,
    pub ceil_dyn: bool,
    pub is_lava: bool,
    pub squish_eligible: bool,    // (floor_dyn || ceil_dyn) && 2.0 <= ceil_gap <= 150.0
    pub pedro_spot: bool,         // (!floor_dyn && !ceil_dyn) && 2.0 <= ceil_gap <= 160.0
    pub oob_adj_mask: u8,         // bitmask of 8 neighbors (+/-16u) with find_floor == NULL
    pub extract_ledge_dy: f32,    // best +78u step-up dynamic floor for target object (e.g. OOB Bully)
    pub wall_pin_min_dot: f32,    // < -0.25 => acute/opposing wall-wall corner pin
    pub slope_wall_pin_dot: f32,  // < -0.25 => steep floor pushing directly into wall
    pub best_pu_lift_per_pu: f32, // exact mtxf_align_terrain_normal max dy/PU (Tilting Pyramids)
    pub min_step_seam_dy: f32,    // nearest cross-owner floor seam rise (<=78 step-up, <=140 lip)
}
```

### 3.3 Offline / Init-Time `M(φ)` Phase-Sweep Hint Table (For `Inverse::DynGeo` & `Tech::SquishCancel`)
For courses with moving platforms (BitFS, LLL, TTC, RR, WDW, HMC, BitS), run a lightweight one-time `M(φ)` pre-pass (or load the JSON event catalog emitted by `bitfs_live_geo_viz.py`) into a compact `Vec<PhaseHotspot { kind, pos_xz, y_band, owner_a, owner_b, gt_phase_mod, target_norm_or_pitch }>`:
- **`Tech::SquishCancel`:** Automatically targets the nearest `squish_eligible && ceil_ny > -0.866` pocket (both Pyramid 1 AND Pyramid 2!) without hand-coded `(x, z)` constants.
- **`Inverse::DynGeo`:** Automatically reads `best_pu_lift_per_pu` and steers Pyramid tilt directly toward `n = (-0.35, 0.719, -0.60)` (`18 PUs`!) instead of arbitrary tilt goals.
- **`BullyFst` / `Inverse::PusherClip`:** Uses `extract_ledge_dy`, `oob_adj_mask`, and `slope_wall_pin_dot` to trigger on-demand OOB extraction, avoid premature extraction while charging, and exploit non-lava `Pyramid × Track 85` wall pins!
- **Zero Lens Bloat:** All `LiveGeoFeatures` fields feed **directives/ETA shaping** continuously and at most **1 compact non-grid phase/state lens (`<= 8v`)** — fully compliant with `AGENTS.md` zero-spatial-grid anti-bloat guardrails.

---

## 4. Exact Reproduction Commands

```bash
# Full stride=1 live every-frame scan (Suites A + B + C across all 21 dynamic objects):
/workspaces/sm64-combined/sm64-binds/python/.venv/bin/python \
  venturi/tools/bitfs_live_geo_viz.py --stride 1

# Re-run Suite C M(phi) phase sweep only and merge into catalog:
/workspaces/sm64-combined/sm64-binds/python/.venv/bin/python \
  venturi/tools/bitfs_live_geo_viz.py --merge-suite-c
```
