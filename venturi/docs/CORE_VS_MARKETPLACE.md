# Venturi Engineering Guide: Marketplace vs. Core Engine

Keep this boundary strict. **Fast experimentation belongs in the Marketplace; mathematical soundness and game-agnostic purity belong in the Core Engine.**

---

## 1. The Two Layers

| Layer | Paths | Governance |
|---|---|---|
| **Marketplace** | `engine/atlases/*.json`, `engine/funnels/*.spec.json`, `objectives/` (`Directives`), `scattershot/` (`Lenses`) | **Move fast.** Telemetry (`audit-atlas`, `diagnose`, `lens_bloat`, `broken_directives`, `k_valid`) ruthlessly culls anything weak. No heavy review required. |
| **Core Engine** | `engine/src/{archive,search,ga,speed,validate,directive_bandit,funnel}.rs` | **Strict purity.** Must pass **Layer 1 (`cargo test` core-purity + property tests)** AND a **Layer 2 read-only cross-model reviewer pass** on `git diff`. |

---

## 2. Hard Rules for Core Engine Diffs

1. **Zero game/course/trick knowledge in Core:**
   - Never add SM64 level IDs, world coordinates, `"bhv*"` strings, `save_bits` masks, boss HP tables, or directive string literals (`"::"`) to core files.
   - If core needs a property from a Lens or Directive (milestone mask, `progress_weight`, `snap_policy`, `exempt_from_exit_dominance`, `opt_in_only`), **add a clean trait method** — never `if kind == "..."`.
2. **Never assume monotonicity on non-monotone states:**
   - Lenses define **bucket boundaries** (and stratify into Thompson lanes).
   - Never hardcode additive progress bonuses (`hold * 12`) for cyclic states (pick up → throw / clip). Only genuinely monotone milestones declare an optional per-Lens `progress_weight` (or lexicographic `stage_prog`).
3. **Never assume holonomy (Euclidean proximity ≠ reachability):**
   - Spatial snapping, place dominance, and shortcuts ignore velocity, run-up, yaw, caps, coins, and `gt` phase. Snapping must be **opt-in per Directive** (`Objective::snap_policy()`) and must always credit the Thompson-selected cell (`orig_src`).
4. **One source of truth (no sync/async drift, no ad-hoc pools):**
   - Never duplicate selection, snapping, or rollout recording between sync and async paths.
   - Never add a one-off cell pool (`riding_cells`, `LaneRole::DryExit`) in `archive.rs` — use generic Lens-declared priority pools or traits.

---

## 3. Two-Layer CI Gate

### Layer 1 — Automated in `cargo test` (Always Enforced)
- **Static Core-Purity (`tests/core_purity.rs`):** fails on `rng` inside `.max_by` / `.sort_by`, resurrected legacy 16★/BitFS/non-monotone hacks (`in_bitdw_hall`, `hold * 12`, etc.), `sm64_ai::` external deps, `#[allow(dead_code)]`, and any increase above the ratcheted baseline for `"bhv*"`, directive `"::"` literals, or raw key-entry integer checks (`e.1 ==`) in core files (outside `#[cfg(test)]`).
- **Behavioral Property Tests:**
  - Lexicographic `stage_prog` (`51★` hub always outranks `50★` course regardless of `stage_bonus`),
  - Non-monotone release/throw safety (`(no-hold, HP2) >= (hold, HP3)`),
  - Thompson order-invariance across identical lanes (catches `.max_by` resampling),
  - Credit conservation (`Σ visits(selected) == expansions`) & dead singleton lane decay,
  - Coin-Pareto monotonicity (thinned slots can never accept slower states as `improved`),
  - Compile-time exhaustive destructuring in `Archive::fresh_like`.

### Layer 2 — Cross-Model Reviewer Pass (Core Engine Diffs Only)
Before merging any diff touching `engine/src/{archive,search,ga,speed,validate,directive_bandit,funnel}.rs`, run a read-only reviewer pass checking 4 questions:
1. Does this introduce any **false monotonicity** assumption (penalizing drops/throws/clips/setups)?
2. Does this introduce any **false holonomic** assumption (Euclidean distance or `(zone, stars)` ignoring velocity/state/phase)?
3. Does this duplicate a sync/async path or bypass Thompson credit/cost accounting?
4. Should any new branch live on a **`Lens` / `Objective` trait or `atlas.json`** instead of core?
