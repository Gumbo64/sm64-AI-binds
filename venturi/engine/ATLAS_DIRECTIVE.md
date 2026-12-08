# Atlas-Directive Search (`atlas_search` & `atlas_audit`)

Unified hierarchical state-space compression (**Objective Scattershot**) + goal-directed ETA-GA sampling (**Objective-RRT v2**) in a single native Rust engine (`100k–200k FPS`), sharing **one hierarchical state partition** across both **exploration** and **speedup**.

## Clean Terminology

To eliminate the ambiguity of calling both sides "objectives", we split the architecture into two orthogonal, LLM-authored concepts:

| Concept | Old Name | Role | Artifacts |
| :--- | :--- | :--- | :--- |
| **`Atlas`** | Scattershot Schema | Hierarchical tree of **`Facet`s** that compresses SM64's continuous state space into canonical discrete **`BucketKey`s**. Shared identically by both exploration and speedup for a route (e.g., 16-star). | `atlases/star16.json` |
| **`Facet`** | Key-writing Objective | One node in an `Atlas` (`Root`, `Stage`, `Lens`, `Side`, `Boss`, `Near`, `Star`, `Door`, `Busy`, ...). Evaluates top-down: child `Facet`s run only when their parent gates them on, emitting `(facet_id, field, value)` tuples into the `BucketKey`. | Inside `atlases/*.json` |
| **`Bucket` / `BucketKey`** | Archive Cell / Key | One entry in the archive holding the **fastest verified Frame-0 savestate & input lineage** ever reaching that `BucketKey` (strict first-or-faster DP invariant). | `runs/<run>/cells.jsonl`, `tree.bin` |
| **`Directive`** | RRT Objective / Spec | RRT-style sampling direction operator `(eligibility gate, multi-phase shaped ETA, steering/overlay hints, GA budget, success test)` that drives Mario from one `Bucket` into new or faster `BucketKey`s via multi-gamma regret GA. | `obrrt-objectives` + `directives/*.json` (`OBRRT_SPEC`) |

## Non-Looping Atlas Criterion (Verified on Real TAS Records)

Every `Atlas` MUST be audited against real TAS `.m64` recordings (`atlas_audit tas`) before launching a campaign:
- **Zero loops:** The TAS trajectory must **never** leave a `BucketKey` `K` and later re-enter that exact same `BucketKey` `K`.
- **Consecutive dwell is expected:** Staying in the same `BucketKey` for `N` consecutive frames is normal and controls the **fidelity vs. compression** trade-off (target: massive state-space compression with `0` loops).

## Unified Workflows (Shared `Atlas`)

1. **Audit an `Atlas` on a TAS:**
   ```sh
   atlas_audit tas --atlas atlases/star16.json --m64 ../../../sm64-binds/tas/tasvideos-6943M-16star.m64
   ```
2. **Explore from Power-On (or Resume from ANY `.m64`):**
   ```sh
   atlas_search --atlas atlases/star16.json --mode explore --out runs/star16_exp --export-m64 runs/star16_exp/best.m64
   atlas_search --atlas atlases/star16.json --mode explore --load-m64 partial.m64 --out runs/star16_exp2 --export-m64 runs/star16_exp2/best.m64
   ```
3. **Speed Up ANY `.m64` Run Using the EXACT SAME `Atlas`:**
   ```sh
   atlas_search --atlas atlases/star16.json --mode speedup --load-m64 runs/star16_exp/best.m64 --out runs/star16_fast --export-m64 runs/star16_fast/best.m64
   ```
   Speedup loads every frame of the `.m64` straight into the `Atlas` buckets, registers its `Route` + milestones + `ReachRoute` beat-the-record Directive + **hybrid Directive registry mix** (`OSS_GA_TARGET=hybrid`: 65% `ReachRoute` + 35% full `Directive`s to discover brand-new shortcuts!) + **cascading subtree propagation** (`OSS_PROP`), and exports a Frame-0 verified faster `.m64`.
4. **Audit Any Run & Export Verified `.m64`:**
   ```sh
   atlas_audit run --dir runs/star16_exp --export-m64 runs/star16_exp/best.m64 --verify
   ```
