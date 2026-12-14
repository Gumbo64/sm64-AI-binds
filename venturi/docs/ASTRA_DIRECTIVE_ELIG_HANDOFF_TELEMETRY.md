# Directive eligibility and handoffs

Run `python3 tools/venturi_cli.py diagnose runs/<name>` from `venturi/`.
The original `directives (kind:tried/met/+cells)` line stays intact. Companion
lines and `run/stats.json` are cumulative snapshots. Use the latest counts.

```text
directives_elig (kind:elig/tried/met): A:120/40/12 B:100/4/1 Inverse::DynGeo:0/0/0
handoffs (kind:done->eligible): A:12->B=3 B:1->
inverse_rejects (kind:reason=count): Inverse::DynGeo:Dist=32,VelOrAction=8
```

| Observation | Interpretation |
| --- | --- |
| At least 20 tries and zero completions | Existing `broken_directives` finding. Inspect the controller, ETA and rollout budget. |
| Zero eligibility with rejections | `WARN precondition_starved`. Check the rejected gates before tuning weights. |
| At least 100 eligible expansions and fewer than 5% tried | `WARN weight_starved`. Inspect competing weights and bandit cooling. |
| A completed 12 times and B appears 3 times | B was eligible on 25% of A's endpoints. DynGeo was eligible on 0 of 12. An empty row means no eligible successors. |

## Counting rules

- `ga.kinds[k].elig` counts one opportunity per kind per GA candidate list before selection and snapping. Multiple targets count once. The existing aggregate `ga.eligible` counts instances. Direct speed-route jobs and forced shell seeds bypass this lottery, so their tries can exceed eligibility. Use the run-wide table for eligibility.
- `ga.handoff_done[A]` counts successful directive endpoints. Divide `ga.handoff_to[A][B]` by it. Missing B means zero only for a sampled A. Several kinds can qualify together. This measures availability at completion, independent of which cell runs next.
- The probe reads the committed winner before harvest, uses a private RNG without bandit sampling and performs no extra WASM steps. Modal endpoints count as empty rows. A zone change uses zero zone age. Random candidate generation makes each endpoint a single sample.
- `ga.inverse_rejects[k][reason]` counts failed active binding attempts and rejected inverse start checks during selection. Multiple bindings can fail on one expansion. Disabled kinds, terminal probes and bindings skipped before resolution are excluded. PedroLaunch reports under `Inverse::DynGeo` and bully contacts under `Inverse::EnemyLure`.
- Reasons are coarse. `Zone`, `Dist`, `VelOrAction` and `PhaseOrRng` identify recognizable gates. `NoSolution` groups unsuccessful resolution paths and `Other` includes missing actors and unclassified start failures. Absence of rejections alone cannot establish that a binding was active.
