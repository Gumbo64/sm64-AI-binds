# Generalized Mid-Stage `RngLens` & `Rng::Toggle` Choke-Point Guide

How to collapse exponential multi-stage RNG search (`m · n -> m + n`, `x · y · z -> x + y + z + c`) anywhere in SM64 — not only at zone borders, but at **any mid-stage choke point** (mid-TTC, mid-100c coin clusters, before Pokey/FlyGuy/Moneybag/Lakitu spawns, or pre-visit Castle hub rooms).

---

## 1. `RngLens` Facet (`scattershot/src/objectives/lens.rs`)

Add an `RngLens` child under any `Stage` (or `Root`) to keep multiple distinct `gRandomSeed16` values (and optional `gGlobalTimer` phases) alive side-by-side at a choke point without overwriting each other:

```json
{
  "kind": "RngLens",
  "name": "TTCMidChokeRng",
  "params": {
    "level": 14,
    "area": 1,
    "min": [-1200, 1400, -1200],
    "max": [1200, 2400, 1200],
    "grid_log2": 0,
    "rng_buckets": 16,
    "target_seeds": [4660, 29182],
    "gt_mod": 0,
    "min_coins": 0,
    "max_coins": 100
  }
}
```

### Fields & Keying Behavior
- **`rng`**: uniform 32-bit FNV-1a hash of `st.rng_seed` mod `rng_buckets` (default `16`; set `65536` for exact 1:1 `gRandomSeed16`). If `st.rng_seed` matches `target_seeds`, emits the **exact** `st.rng_seed` so target hits never collide with non-target buckets.
- **`gt`**: emitted when `gt_mod > 0` as `(st.global_timer / gt_step) % gt_mod` (for `Pure_GT` / `Both_RNG_and_GT` choke points like LLL / HMC / JRB / SL).
- **`hit`**: `1` when `st.rng_seed` is in `target_seeds` (e.g., GPU Op 8's top-90 TTC seeds) — kept as a **Milestone Lane** field so Thompson immediately prioritizes expanding exact target-seed arrivals while `rng`/`gt` stay passive (zero lane explosion!).
- **`pos`**: emitted only when `grid_log2 > 0`; leaving `grid_log2: 0` collapses the entire 3D choke box cleanly onto pure `(rng, gt)` buckets (`<= rng_buckets` cells total!).

---

## 2. `Rng::Toggle` Directive (`objectives/src/extra/tech/rng_grind.rs`)

Enable via `OBRRT_TECH` name `rnggrind` (included in `movement` / `all`), and optionally boost weight inside an RNG stage's `directive_rules`:

```json
"directive_rules": [
  { "weights": { "Rng::Toggle": 10.0 } }
]
```

- **How it works**: keeps Mario moving forward along his heading (`>= 110u` or sustained `fv >= 14`) while injecting universal `0f`–`2f` SM64 micro-toggles (`DustWiggle` stick-angle micro-perturbation, `JumpDust` brief hop dust, `WaterSplash` swim stroke jitter) so GA branches `gRandomSeed16` mid-stage without stalling.
- **Exact target mode**: set `OBRRT_RNG_TARGETS=0x1234,0x71fe` (comma-separated hex or decimal) to reward landing on specific GPU Op-8 / `rng_composer.py` target seeds.

---

## 3. Choke-Point Placement Guidelines

1. **Keep choke boxes narrow (`400–800u`) right BEFORE the RNG-sensitive actor/cluster**:
   - **TTC (`L14 A1`)**: one `RngLens` (`rng_buckets: 16..32`, `grid_log2: 0`) on the entry platform + one mid-climb right before the Thwomp/Pendulum/Spinner split (`y ∈ [1400, 2200]`) so early climb speed decouples from upper-clock RNG (`m · n -> m + n`).
   - **100c coin-scatter courses (`SSL`, `RR`, `SL`, `WDW`, `HMC`, `JRB`)**: place a single `RngLens` (`rng_buckets: 12..16`, `min_coins`/`max_coins` gated) right before the Pokey / FlyGuy / Moneybag / Lakitu cluster, never across the whole course (avoids multiplying all spatial cells by `rng_buckets`).
   - **Pre-visit Castle hub (`L6`)**: place a small `RngLens` sphere (`radius: 400`, `rng_buckets: 24..32`, `target_seeds: [...]`) right in front of the target painting (e.g. RR / TTC / SSL painting) to feed clean multi-seed entry banks directly into `--matrix-seeds` or `rng_composer.py`.
2. **Budget rule**: each `RngLens` multiplies cells *only inside its 3D box/coin gate* by `<= rng_buckets` (typically `+16..32` cells = `< 3 MB` of packed saves).
