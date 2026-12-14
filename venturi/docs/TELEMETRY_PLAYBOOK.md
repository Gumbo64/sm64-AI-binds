# Venturi telemetry playbook

From `venturi/`, run `python3 tools/venturi_cli.py diagnose runs/NAME` after a 5–15 minute test. Exit 0 means OK, 1 means WARN and 2 means FAIL. Read the first failing layer and fix one cause before retesting. **Stop on `best=-`, 0f saved or lens bloat.** Use `-v` for full tables and `--json` for structured findings. Missing telemetry means unknown.

## Four checks in order

1. **Hygiene and lenses.** Check crashes, ROM, trial goal, replay, camera mode and atlas coverage. Fix these before interpreting search quality.
2. **Search dynamics.** Compare early, mid and late velocity. Check concentration and the sample sizes behind each improvement rate.
3. **Directives.** Trace eligibility → attempts → completions → frame cost → ancestry. **Handoffs and rejects are observational clues.** A successor available at an endpoint may never run. One rejection describes one sampled state.
4. **Physics and seed ceiling.** Use backward diagnostic shooting. Start at the desired contact, inspect its required position, velocity, action and object phase, then step back through earlier reference frames until the candidate can still reach that setup. Branch there using a clean input prefix. Keep RAM untouched.

| Metric | Healthy | Red flag | Exact next action |
|---|---|---|---|
| Replay and lenses | Same ROM and `cf & 4`, target lens active | `cf_flip`, dead/flickering lens, Phase >16 values, RNG >24 or lens >40% of cells | Check the camera track. Run `python3 tools/venturi_cli.py audit-atlas engine/atlases/star120_jp.json REF.m64 --rom jp` (substitute US as needed). Narrow scope and remove non-Stage grids. |
| Velocity | Cells/s, replacements/Mframe or milestones advance | `STAGNATED` means both rates fell below 10% of early or stayed zero, with no late milestone gain | Check the trial window and first stalled stage. Use at least four periodic snapshots. The first excludes preloaded cells from growth. |
| Entropy and `top10` | Picks spread across available cells | Falling entropy with rising top-ten share | Inspect the active frame window and dominant lanes. Entropy uses up to 4,096 recent picks, normalized by log of the smaller of archive size and pick count. |
| `gpu_ts` vs `probe_rand` | GPU improves more often across comparable samples | Uniform picks repeatedly match or beat GPU | Read improved/tried and check `-v` for changed rates. Roughly 1% of GPU draws try uniform eligible cells. Sparse windows can yield fewer probes. Small samples are inconclusive. |
| Eligibility and cost | Eligible, tried and met increase | Zero eligible with rejects, <5% tried after 100 eligible, or `compute_hog` (≥15% of GA frames, zero met) | Inspect the leading reject first. Check stage weights and cooling only if eligible. Frame rows show percent and tried/met. |
| Handoffs and `lineage_top` | Useful successors appear and ancestors recur | Many completions, few useful endpoints | Inspect the source endpoint with `-v`. Compare with GA nodes on the export candidate’s parent chain. Seed and propagation nodes have no directive credit. |
| Seed ceiling | Candidate reaches the required setup | Same miss across healthy runs | Run `python3 tools/venturi_cli.py diff REF.m64 CAND.m64 --rom jp` then `python3 tools/venturi_cli.py inspect CAND.m64 --rom jp --frames F1,F2 --objects --radius 5000` around divergence. Check pre-painting RNG and timer phase. |

**Claim a gain only after Frame-0 verification.** Run `python3 tools/venturi_cli.py verify CAND.m64 --rom jp --expect-stars N` and compare `first_hit@frame` against the incumbent. Add `--expect-grand-star` for full runs.
