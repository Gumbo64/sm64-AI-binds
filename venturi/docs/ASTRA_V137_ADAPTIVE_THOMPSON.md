# v137 adaptive Op 10 Thompson sampling

## Selection

Rust sends a two-count parent prior plus observations. A fresh cell has an estimate but no measured yield. The wire format cannot separate the parent prior from successes after a visit. The sampler therefore uses the cell posterior mean `a/(a+b)` as an estimate, weighted by visits for lane and stage evidence. This prevents a large pool of asymmetric fresh priors from manufacturing lane evidence.

- **Global half.** Compute the difference `d` between the average fresh and visited posterior means. The discovery fraction is `0.15 + 0.70 sigmoid(10d + 2/(1 + sum(visits)/256))`. The cold bonus halves at 256 observations. A 30-point advantage moves the favored arm near its 85% ceiling. Round stochastically, clamp to available cells, and take separate top-k lists. Adding copies of fresh cells with the same mean cannot inflate their budget. The limits apply only to this half when both pools have capacity.
- **Both halves.** Rank independent empirical Bayes Beta draws with 65% weight on the draw and 35% on its mean. This preserves separation near the upper tail. Keep the existing explore and escape off-route weights. Ignore the progress word in every mode because it can include geometric guide proximity.
- **Lens half.** Draw stage quotas from discounted stage posteriors as before. Sample distinct lanes by an exponential race weighted by squared lane Thompson score plus rarity inside the square. This gives weaker lanes a chance even when stronger lanes could fill every slot. Redistribute excess stage slots to remaining lanes. Use the visit split for single-lane windows and remaining slots after exhausting lanes.

The quota and selection operations stay on CUDA. The handler retains dynamic eligibility and lane compaction on window changes and the final reply readback. It compares incoming membership words on the host and uploads all eight words together. CUDA graphs reuse the current tensor shapes for up to three batch/mode pairs per session. Membership changes refresh index buffers even at unchanged sizes. Capacity or shape changes discard captured graphs.

## Offline evidence

All 11 GPU tests passed. Each distribution uses 96 batches of 64 picks. The percentages describe selection shares on synthetic posteriors. No search or live service was used, so cold-start frame performance and actual improvement rates remain unverified.

| Scenario | Measured share |
|---|---|
| Cold, 1,536 fresh at .65 and 512 visited at .35 | 91.5–91.6% fresh across modes |
| Loaded, 140k fresh at .35 and 10k visited at .65 | 70.2–71.1% visited across modes |
| Loaded, neutral fresh prior and 16 visits at .65 | 36.1% visited in main mode |
| Equal yield, 16 vs 2,800 lanes | 23.4% small stage in main mode |
| Q1–Q4 estimates .50 / .48 / .39 / .17 | 55.6 / 29.2 / 12.2 / 3.0% in main mode |

The neutral-prior result shows sensitivity to parent estimates. The wire carries no direct first-visit outcome history. Replay tests also check changing posteriors, fresh randomness, window changes, resets and growth.

### Handler latency in milliseconds

RTX 4080, PyTorch 2.11.0+cu128, all 150,000 cells eligible. Each row rotates all modes and alternates execution order against commit `8be6e64`. Wall time includes the reply copy. Each case has 21 warmup and 99 measured requests.

| Picks / updates | Stages | Baseline median | v137 median | v137 p95 |
|---|---:|---:|---:|---:|
| 512 / none | 1 | 1.227 | .581 | .627 |
| 512 / none | 2 | 1.978 | .481 | .559 |
| 512 / none | 32 | 1.243 | .421 | .444 |
| 64 / 64 posterior | 1 | 1.145 | .454 | .489 |
| 64 / 64 posterior | 2 | 1.625 | .571 | .655 |
| 64 / 64 posterior | 32 | 1.569 | .527 | .650 |
| 64 / 64 posterior and lane | 1 | 1.469 | .841 | .973 |
| 64 / 64 posterior and lane | 2 | 1.362 | .836 | 1.001 |
| 64 / 64 posterior and lane | 32 | 1.393 | .816 | 1.240 |

All warm medians meet 1.2 ms. The 32-stage lane-change p95 exceeded it. The benchmark excludes TCP, initial archive upload, graph capture and continuously changing cell or lane counts.

Run from `venturi/` with the CUDA environment. The benchmark optionally accepts a trusted baseline sidecar Python file as its first argument.

```bash
P=/workspaces/sm64-combined/sm64-AI-binds/backbone/.venv/bin/python
"$P" engine/tools/test_op10.py
"$P" engine/tools/bench_op10.py
```
