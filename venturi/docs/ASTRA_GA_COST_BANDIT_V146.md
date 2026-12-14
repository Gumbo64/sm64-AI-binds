# v146 GA frame allocation and v145 audit

## Why the JP TTC run spent 65.74% on one directive

The final log of `jp_v145_v094_5774_m7f_idle122579_10m_12t` records 1,381 of 3,956 GA attempts (34.91%) and 42,635,891 of 64,854,396 frames for `Star::Collect`. That is 30,873 frames per attempt across genomes and harvest replays. Its 7,724 additions plus replacements amount to 5.59 per attempt or 181 per million frames. `Inverse::FollowGuide` produced 596 in 252,351 frames, or 2,362 per million. The reported 0.35× diagnostic compares **replacements only**. The log's combined counts cannot reconstruct that comparison independently.

The old draw was `Beta(1 + met, 1 + tried − met) + 0.15 × succ / (tried + 2)`, including contextual pseudo-counts. A success here means any change to another cell. One changed cell per attempt on average exempted a kind from dead cooling. A star's object weight of 40, frontier and atlas floors, and multiple eligible instances could then persist without a completion. No term charged frames. Also, the async stale-result shortcut counted frames globally but omitted them from the kind tables.

## Allocation

For each eligible kind with local attempts N and simulated frames F, let W sum its previous pick weights after all floors. Use real stage counts, falling back to the global table only outside stage context.

- Cost C = F/N. Yield R = (improved + 0.35 × added)/F, using the cell credit discount. A completion affects the sampled prior. It earns no additional archive credit by itself.
- Target T = ΣW × R/ΣR over measured eligible kinds. If all yields vanish, T = W.
- Frame budget B = (4W + NT)/(4 + N). Four trials use the existing weak-prior strength. This replaces the special Wallkick/Arc decay.
- Multiply each instance by (B/W) × (pooled cost/C). The expected frames are proportional to B because each pick consumes C frames. Instances retain their relative weights. Cold or zero-frame kinds keep W, equivalent to estimating their cost at ΣF/ΣN. Borrowed counts never invent cost. Dropped async attempts now contribute actual cost and zero archive changes.

The table uses 256 attempts per kind, all additions, zero completions and a 25-frame, +2 competitor. Both kinds qualify for explicit floors. The seeded test draws 100,000 picks per row.

| Long arm | Prior pick share after floors | Old expected frames | New expected picks | New expected frames |
|---|---:|---:|---:|---:|
| 500 frames, +5 | 85% | 99.13% | 0.69% | 12.25% |
| 200 frames, +40 | 15% | 58.54% | 23.05% | 70.56% |

These are conditional shares for co-eligible arms with fixed observations. Eligibility, cold starts and changing yields preclude a global cap. The tests also exercise the sampled star path, stage isolation, multiple instances and cold priors. No live v146 search or GPU benchmark was run.

## Star horizon

The registry scans loaded objects within 5,000 units of the current or resting position by default. Wide goals can extend this. Spawn cutscenes intentionally permit pre-positioning. Collection checks presence, zone, ownership and blocking before launch. The 24 × 6 budget specifies horizons of 240 frames or 360 during spawn. Distance alone does not establish a failed approach. The recorded JP TTC pickup remains eligible through touch. After checking success first, the ETA now returns Lost on another star's exit dance, preserving no-exit grabs. The log does not identify how often that case occurred.

## Track A

Commit `471bfcd` has no `select.rs`. Selection lives in `archive.rs` and `search.rs`. CPU insertion uses the **source** lane, default 0.25 before eight effective visits, then discounted success/visits clamped to [0.05, 0.50], with prior strength two and the existing riding adjustment. The eighth visit can move the prior discontinuously. No evidence justified tuning that threshold.

GPU Op 10 pools live active cell means. An empty lane starts at 0.50. Its estimate of observed successes is v × (2m + s)/(2 + v), differing from actual s by 2(vm − s)/(2 + v). With one failure and m = 0.25 this still contributes 1/6 success. CPU and GPU therefore differ at low counts. No wire or sidecar changes.

The CPU frontier comparator resampled its incumbent on every comparison. Four identical continuous draws then won with probabilities (1/8, 1/8, 1/4, 1/2) in lane order. Scoring each lane once restores 1/4 each, matching the draw structure of `search.rs::frontier_pick`. A seeded 10,000-pick regression requires each share within 22.5–27.5%. Both v145 calibration regressions pass.

## Verification

`cargo test --locked -p obrrt-objectives -p venturi --lib` passed 441 objective and 285 engine tests, with 22 ignored. Retail checks used `VENTURI_INVERSE_ASSETS=/workspaces/sm64-combined` and separate US and JP processes. The US launch regression now materializes the controller policies and checks the speed-preserving landing one frame after reflection. The ABC checks used the local hack ROM and WASM override.

| Integration coverage | Result |
|---|---|
| `bitfs_0xa_v17`, `us_inverse_handoff`, `us_inverse_instances` | 10 + 12 + 5 passed |
| `inverse_live` (US and JP), `us_ttc_fastdraw` v135 launch | 3 passed |
| `abc_climb` opening, checkpoint bounds and summit including star and Grand Star contact | 3 passed |
| `inverse_ttc` recorded Star::Collect approach | Passed |
| `inverse_ttc` analytical seeds | Failed at the pre-existing Wallkick binding |

The JP stopped-clock test now finds the shared assets from a worktree. At frame 121276 Mario is in AIR_HIT_WALL with timer zero, speed 30.604 and about 943 units of horizontal separation. The inverse resolver rejects the active-star center beyond 16 × 30.604 + 200 ≈ 690 units, before producing any seeds. The recorded approach from that state succeeds. This separate inverse horizon is outside the requested Star::Collect objective edits. The existing analytical regression remains enabled and unchanged in its assertions.
