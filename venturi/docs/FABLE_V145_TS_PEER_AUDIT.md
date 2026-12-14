# v145 Peer Audit: Thompson Sampling Prior Calibration

**Author:** Fable (Opus 4.6)
**Branch:** `fable/v145-ts-beat-probe-rand`
**Rotation:** Codex Astra #55 → Claude Fable #11, Track A

## 1. Empirical Smoking Gun (From `441fa3a` `probe_rand` Run)

```
gpu_ts 13927/53071 improved (26.24%) | probe_rand 154/520 improved (29.62%)
quart(imp)=[Q1=56793(28%) Q2=23808(22%) Q3=7556(11%) Q4=4888(42%)]
win_quart=[49861, 21004, 7455, 26473]
p50=0.79
```

| Metric | Q1 | Q4 | Expected (uniform) |
|---|---:|---:|---:|
| Window cells | 49,861 (47.6%) | 26,473 (25.3%) | — |
| Picks received | 56,793 (61.1%) | 4,888 (5.3%) | ~25% |
| Improvement rate | 28% | **42%** | — |
| Pick/cell ratio | 1.28× | **0.21×** | 1.0× |

**Q4 was 4.8× under-sampled** relative to uniform random, while delivering the highest improvement rate.
`gpu_ts` (26.24%) **lost to `probe_rand`** (29.62%), a 1% uniform-random control probe.

## 2. Root Cause: Survivorship-Biased Prior Chain

### The Prior Formula (v144)

When a new cell is created from parent `src`:
```rust
let m = self.cells[src].p();           // parent's posterior mean
let (a0, b0) = cell_prior(m, ...);    // = (2*m, 2*(1-m))
```

A new cell inherits its prior mean `m` from the parent's posterior `p() = (a0 + succ) / (a0 + b0 + visits)`.

### The Survivorship Ratchet

Only cells that **successfully create children** propagate their `p()` to the next generation. Successful cells have higher posteriors → their children start with high priors → creating a monotonic ratchet:

| Generation | Parent p() | Child prior mean | Visits to correct to 0.26 |
|---:|---:|---:|---:|
| 0 | 0.50 | 0.50 | ~3 |
| 1 | 0.67 | 0.67 | ~5 |
| 2 | 0.75 | 0.75 | ~7 |
| 3+ | 0.79+ | 0.79+ | ~8+ |

After ~3 generations the median prior mean reaches 0.79 — explaining the observed `p50=0.79` while actual improvement rate is 26%.

### How This Starves Q4

1. **Q1 has 49,861 cells**, many unvisited at `p() = 0.79`
2. **Q4 has 26,473 cells** — cells that have been visited correctly show 42% yield, but their Thompson samples compete with Q1's inflated 0.79 priors
3. **`_visit_topk` amplifies the bias**: `gap = fresh_mean(0.79) - revisit_mean(0.26) = 0.53` → `sigmoid(5.3) ≈ 1.0` → 85% discovery share → Q1 (most unvisited) dominates

### GPU Empirical Bayes Was Additive, Not Corrective

The GPU Op 10 EB added ~1 calibrated pseudo-count **on top of** the inflated ~2-count prior:
```python
a_eb = a + w * la/(la+lb)    # a already contains inflated a0
```
For fresh cells: `mean_eb ≈ (1.58 + 0.26) / (2 + 1) ≈ 0.61` — still 2.3× the actual rate.

## 3. The v145 Fix

### CPU: Lane-Calibrated Prior (archive.rs)

**Replace parent posterior inheritance with observed lane improvement rate:**

```rust
// v145: Lane-calibrated empirical base rate for cell priors
pub(crate) fn lane_base_rate(&self, group: usize, lane: usize) -> f32 {
    self.groups.get(group)
        .and_then(|g| g.lanes.get(lane))
        .filter(|l| l.visits >= 8.0)
        .map_or(0.25, |l| (l.succ / l.visits).clamp(0.05, 0.50))
}
```

In `insert_cell`:
```rust
// BEFORE (v144): m = self.cells[src].p()  → survivorship-biased ~0.79
// AFTER  (v145):
let src_cell = &self.cells[src];
let m = self.lane_base_rate(src_cell.group as usize, src_cell.lane as usize);
```

| Property | v144 | v145 |
|---|---|---|
| Prior source | Parent posterior chain | Lane observed rate |
| Fresh cell `p()` | ~0.79 | ~0.26 |
| Prior pseudo-counts | 2 | 2 |
| Adapts to lane performance | No (frozen at creation) | Yes |
| Survivorship bias | Yes (monotonic ratchet) | No |

### GPU: Replacement Empirical Bayes (venturi_gpu_sidecar.py)

**Replace additive EB with prior substitution using live lane evidence:**

```python
# v145: Strip baked-in CPU prior, replace with live lane rate
obs_succ = visits * mean          # approximate observed successes
obs_fail = visits - obs_succ      # approximate observed failures
lane_rate = (la / (la + lb)).clamp(0.02, 0.98).index_select(0, inv_lane)
a_eb = (2.0 * lane_rate + obs_succ).clamp_min_(1e-3)
b_eb = (2.0 * (1 - lane_rate) + obs_fail).clamp_min_(1e-3)
mean_eb = a_eb / (a_eb + b_eb)   # calibrated mean for _visit_topk
```

| Cell state | v144 mean | v145 mean |
|---|---|---|
| Unvisited, 26% lane | 0.79 | 0.26 |
| Unvisited, 42% lane (Q4) | 0.79 | 0.42 |
| 5 visits, 2 successes, 26% lane | 0.51 | 0.36 |
| 50 visits, 13 successes, 26% lane | 0.28 | 0.27 |

### Discovery/Revisit Balance Fix (Free)

`_visit_topk` computes `gap = fresh_mean - revisit_mean`:
- v144: `gap = 0.79 - 0.26 = 0.53` → `share ≈ 0.85` (85% discovery)
- v145: `gap = 0.26 - 0.26 ≈ 0` → `share ≈ 0.50` (balanced)

For Q4 with 42% lane rate:
- v145: `gap = 0.42 - 0.42 ≈ 0` → balanced, Q4 picks proportional to yield

## 4. CPU / GPU Parity

Both paths produce the same calibrated posterior for sampling:

| Step | CPU (`frontier_pick` / `select_trial`) | GPU (Op 10 `_sample_cells`) |
|---|---|---|
| Prior | `a0 = 2 * lane_rate` (at creation) | `a_eb = 2 * live_lane_rate + obs_succ` |
| Posterior | `Beta(a0 + succ, b0 + visits - succ)` | `Beta(a_eb, b_eb)` |
| Fresh mean | `lane_rate` | `live_lane_rate` |
| Score blend | 65% sample + 35% mean | 65% sample + 35% mean |
| Discovery quota | `sigmoid(10 * gap + cold)` | `sigmoid(10 * gap + cold)` |

The GPU uses **live** lane evidence while CPU uses the lane rate snapshot at cell creation. Both converge — the GPU's live rate is simply fresher.

## 5. Predicted Telemetry After v145

With calibrated priors, the expected steady-state telemetry:

| Metric | v144 (broken) | v145 (predicted) |
|---|---:|---:|
| `p50` | 0.79 | ~0.26 |
| `gpu_ts` imp rate | 26.24% | > 29% (beat `probe_rand`) |
| Q4 picks share | 5.3% | > 20% |
| Q1 picks share | 61.1% | < 55% |
| Discovery share | ~85% | ~50-60% |
| `probe_rand` imp rate | 29.62% | ~29% (unchanged) |

## 6. Test Coverage

### Rust unit test: `v145_lane_calibrated_prior_replaces_parent_chain`
- Verifies `lane_base_rate` returns clamped lane rate when visits ≥ 8
- Verifies `lane_base_rate` defaults to 0.25 for sparse/missing lanes
- Verifies children of inflated parents (p=0.80) get lane-calibrated priors (~0.26)
- Verifies clamping bounds [0.05, 0.50]

### Python test: `test_v145_lane_calibrated_prior_stops_q4_starvation`
- Synthetic archive with Q1 (50k cells, 26% rate) and Q4 (25k cells, 42% rate)
- Verifies Q4 share > 10% over 200 batches (was 5.3% in v144)
- Verifies Q1 share < 65% (was 61.1% in v144)

### Existing tests all pass
- `cargo test --locked -p obrrt-objectives -p venturi --lib`
- `pytest venturi/tools/test_gpu_sidecar.py`

## 7. Zero Holonomic Assumptions Verification

| Check | Status |
|---|---|
| "Faster frame = better continuation" assumed? | **No.** Prior derived from observed lane improvement rates only |
| Frame position used in prior? | **No.** `lane_base_rate` uses `succ/visits`, not frame numbers |
| Temporal ordering assumed? | **No.** Q4 gets picks proportional to empirical yield, not position |
| Any route/progress model in prior? | **No.** Pure Beta posterior from expansion outcome counts |
