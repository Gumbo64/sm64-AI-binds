# Course exits and lens bounds

Base `cdc945e`. No search, sidecar use, movie edits or performance estimates.

## Trial admission

The old zero-slack rule already rejected a direct TTC-to-hub transition at 117 stars with TTC:5 missing. Guided PressThrough tested death alone. A busy castle frame admitted there could become a hub source, losing the original course context. The run log does not identify the first escaping edge.

Both worker and coordinator replay now check the trial before recording guided PressThrough, waits, guide lead-ins, synchronization holds, repair and rejoin frames, cutscene fast-forward and star-fall settlement. Seed imports remain unrestricted. Castle levels count as hubs even with a stale course number. Zoned coin goals retain the target visit across area changes. A new pinned regular star or its exit dance allows the mandatory return between two pinned regular stars. The 100-coin star alone does not.

Unit cases cover frame 124024, the missing bit despite a sufficient total, completed exits to L6A2, hub starts, slack, other-course and zone goals, and zoned coins. A separate US WASM test replayed the recorded TTC:2 dance from frame 123560. Guided PressThrough rejected L6A2 for `stars:118+TTC:5` and admitted it for `stars:117@6.2+TTC:2` and `stars:118+TTC:2+TTC:5`. This exercises the admission path with real inputs. It does not reproduce a particular pause exit from the live run.

## Atlas changes

- Both THI talk lenses use the existing `EnemyHit` object filter for Koopa parameter 3 within 400 units, before THI:3. Actions 0, 2 and 6 are waiting, initial text and post-race. Action 0 is a visible waiting Koopa. Two distance bands and three phases give six tested keys, at most twelve including the held flag. Proximity represents approach, so standing nearby also counts.
- TTC BLJ radii decreased from 300 to 200 units on US and 450 to 300 on JP. TTC loop counts per visit stayed identical. US pendulum slot 11 already requires L14A1, zero coins and distance at most 1200. Spawn is about 1179 units away. The ten-value bound and TtcFastDraw binding remain intact. JP has no corresponding pendulum lens. All other atlas content, including every Course_TTC directive rule, matched the base.
- Cell share in a new search remains unmeasured. A narrow opening can still dominate a short trial.

## Directive cooling

At least one added or improved cell per try bypasses dead cooling. The logged Wallkick and Arc totals (4149/1555 and 4140/1333 cells/tries) fit that exemption, though totals aggregate stages. Only productive, zero-completion `Inverse::Wallkick` and `Inverse::Arc` now scale by `max(0.1, 256 / tried)` after 256 real context tries and lose the explicit share floor. A completion removes the extra penalty. This heuristic can slow a late first success. It leaves low-yield cooling, borrowed counts, FollowGuide, ClusterTour and Thompson sampling unchanged.

## Validation

`cargo test --locked -p obrrt-objectives -p venturi --lib` passed with 434 and 277 tests respectively, 22 ignored in total. The ignored `guided_press_through_rejects_only_the_premature_ttc_exit` also passed separately with the US reference.

| CLI audit-atlas | Root | Controllable loops before → after | Dead / flicker | Verdict |
|---|---:|---:|---:|---|
| US v135 128778 | 0f | 741 → 741 / 75583 (0.98%) | 27 / 21 | PASS |
| JP v136 129176 | 0f | 753 → 754 / 75795 (0.99%) | 39 / 22 | PASS |

The raw audit prints a stricter loop label of FAIL on both baselines and both edits. Both validate and exit successfully under the CLI's 1.0% gate. The extra JP loop is L13A1 at 85 stars. Dead and flicker lists are identical to baseline, including zero RNG warnings.

Audits used the workspace CLI and audit binary with absolute worktree atlas paths and these ROM-matched references from `runs/ds_swarm/shared_notes/`.

- `us_v135_cf4_120star_128778_nosave_v083R_267170_FRAMES_WR.m64`
- `jp_v136_astra_cf4_120star_129176_268096vi.m64`
