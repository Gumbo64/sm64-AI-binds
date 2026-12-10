# Generalized Mid-Stage `RngLens` & `Rng::Toggle` Choke-Point Guide

How to collapse exponential multi-stage RNG search (`m · n -> m + n`, `x · y · z -> x + y + z + c`) anywhere in SM64 — not only at zone borders, but at **any mid-stage choke point** (mid-TTC, mid-100c coin clusters, before Pokey/FlyGuy/Moneybag/Lakitu spawns, or pre-visit Castle hub rooms).

---

## 1. `RngLens` Lens (`scattershot/src/objectives/lens.rs`)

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
- **`pos`**: emitted only when `grid_log2 > 0`. At `grid_log2: 0` the lens adds no position field to the enclosing atlas key.
- **Visit scoping**: use inclusive `min_stars` and `max_stars` to restrict both keying and nearby `Rng::Toggle` eligibility to the intended star counts. Set `controllable_only: true` to keep painting fades and menus out of the approach lens.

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
   - **Pre-visit Castle hub (`L6`)**: place a small `RngLens` sphere around a controllable hub checkpoint. Record the seed there on a passing replay, or step backward from the desired course seed by the RNG calls measured along the chosen approach and warp. Put that hub value in `target_seeds`.
2. **Budget rule**: RNG buckets, exact seed hits, and timer phases multiply keys inside the lens's spatial and progress gates. Keep the number of buckets small and scope extra timer phases to the visits that need them.

An exact seed hit compares against the current frame's `gRandomSeed16` inside the lens. The same numeric value can be used at both checkpoints if the passing route leaves RNG unchanged between them. JRB V062's exact RNG package gives an example where they differ. Its early L6A1 requirement is `0x2b47` or `0x87ce` for the two base dial variants, and the course checkpoint is `0x4d55`. Those hub values apply at the package's starting checkpoint. A lens farther along the approach needs the values observed there.

Native `--rng-targets` sets the seeds for `Rng::Toggle`. Configure the atlas lens's `target_seeds` independently for the checkpoint it covers.

## Segment RNG maps

Build a map from exact Frame-0 movie boundaries with
`python tools/build_rng_lut.py route.m64 START END --rom jp --out maps`.
The 20-seed probe writes a two-byte step count when the observed transition
fits the retail RNG. A nonlinear scan requires `--finalized-delta N`, where
`N <= 5` is the finalized visit or hub time relative to its reference. The
scan checks movement and progress throughout every measured replay and writes
the exact 128 KiB forward table plus the reverse index. Each map applies to
the recorded entry context, including non-RNG state that the scan held fixed.

Set `entry_rng_lut` in the pre-painting `RngLens` parameters to a map path
relative to the atlas. With this parameter present, `target_seeds` refers to
downstream seeds and Venturi expands it to the corresponding pre-painting seeds.
The map can be a `.rnglut.bin` or its metadata JSON. In the reorder manifest,
`rng_luts` maps visit IDs to `entry` and `body` metadata files. These maps
predict RNG across the permutation so the live compiler can try hits first.
Full live replay still decides which permutations can be exported.

## Porting archive buckets to an updated prefix

Pass `--transplant-run manifest.json` to `venturi_cli.py run` or supply it after
the shared output argument to `tools/merge_wave_buckets.sh`. Paths in the
manifest are relative to the manifest file. Use the source input-tree node
from the `node` field in `cells.jsonl` and an input frame in the new movie
that reaches the corresponding live state.

```json
{
  "run": "old/run",
  "old_node": 1234,
  "prefix": "faster-prefix.m64",
  "new_frame": 8123
}
```

The optional `rng_gate` object supplies a LUT metadata path in `lut`, its
source `end_node`, and acceptable `exit_seeds` as decimal integers. Use it
when those exit seeds are a requirement for this port. The source and target
anchors must match in movement state. Venturi replays at most the primary and
two cold backup traces when it first touches a pending bucket. The regular
archive compares the resulting verified states. Keep the complete exported
run directory together when resuming it so its disk-backed traces travel with
the live cells.


---

## Turnkey CLI: `venturi_cli.py midlevel-0f` (0f Mid-Level RNG Manip & Class-C Divergence Absorption)

Entry-only RNG pass rates look brutal (`0.01%–1.5%` on `SL:100c`, `WDW:100c`, `WF:100c`, `HMC:100c`, `TTC`) *only* because every independent RNG roll across a `1,400–2,700f` visit multiplies together (`p_1 · p_2 · p_3`). Mid-level manips collapse `x · y · z -> x + y + z` — the exact principle that solved `TTC_SPEED_RANDOM` (`TTCLowerRng -> TTCMidChokeRng -> TTCUpperCogRng`) and erased US `HMC:100c`'s 2,048-frame `gt-1` gate with a single `0f` 1-frame stick micro-nudge (`stick_-8_+0` at `f57,236`, `0.00u` exit drift).

### Measured 0f Mid-Level Perturbation Hierarchy (`runs/gpu_gates/midlevel_0f_survey.json`)
1. **`wiggle2` (2-frame zero-net-impulse stick wiggles, `±2/4/8/16`):** Highest mid-level RNG shift yield on non-snow courses (`22` exit shifts, `11` mid-level shifts) while keeping net velocity/position intact.
2. **`stick1` (1-frame stick micro-nudges, `±1/2/3/8`):** `70%+` trajectory preservation, highest overall yield (`21` exit shifts) in non-snow courses where `A/B/Z/C` buttons produce `0` shifts.
3. **`cam` (1-frame `C-up/C-down/C-left/C-right/R` taps):** High yield in snow courses (`CCM L5A1`, `SL L10A1` via `envfx_snow.c`); `midlevel-0f` enforces `camera_selection_flags` (`cf & 4`) preservation by default.
4. **`btn` (1-frame `A/B/Z` taps):** Useful on specific triggers (e.g. `BitFS` `Z`-tap dust/RNG shifts).

### Subcommands (`tools/midlevel_0f.py`, `spawn`-safe, zero RAM edits)

```bash
# 1. Mine 0f mid-level toggle sites across [F0..F1] into a reusable JSON bank (compatible with gpu_0f_mitm.py)
python3 tools/venturi_cli.py midlevel-0f mine runs/prefix.m64 --rom jp \
    --from 18500 --to 18625 --eval-at 18650 --modes stick1,wiggle2,cam --out runs/bank.json

# 2. Solve exact target RNG seed(s) or a decomposed mid-level passing basin via 1-site & 2-site MITM + live WASM verify
python3 tools/venturi_cli.py midlevel-0f solve --bank runs/bank.json \
    --target-rng 0x3f3e --out runs/midlevel_solved.m64
python3 tools/venturi_cli.py midlevel-0f solve --bank runs/bank.json \
    --target-json runs/gpu_gates/midlevel_decomposed_jp.json --out runs/midlevel_solved.m64

# 3. Class-C mid-level divergence absorber: sweep 0f nudges in [F_DIV - window .. F_DIV] to stay synced with --ref
python3 tools/venturi_cli.py midlevel-0f absorb runs/spliced.m64 \
    --ref runs/ds_swarm/master_live_120star_jp.m64 --rom jp \
    --at 18629 --offset 31 --window 100 --check-to 18900 --out runs/absorbed.m64
```

**Operator rule:** Always try `midlevel-0f absorb` (or chained `mine` + `solve` at mid-level checkpoints before `first_100pct_invariant_rel`) **before** attempting entry-only dialing or throwing away a fast reference coin route to re-derive the whole course from scratch.
