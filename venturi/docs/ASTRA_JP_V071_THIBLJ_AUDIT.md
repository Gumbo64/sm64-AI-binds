# JP V071 THI 100c audit

**The 97,241 target remains open.** The continuous controller got both blue coins and the first ceiling contact. It lost the chain on descent. A separate guided probe won at **97,295** (t = 352, 54 frames late), with 84 coins. No prefix exported, no search launched, no new record.

## What the replays establish

- Frame-0 CLI verification passed for both Neon prefixes (85 stars first reached at 95,264) and the v136 incumbent (120 stars, Grand Star first hit at 129,176).
- I replayed v136 to 98,110 and compared its remaining 31,066 inputs to a diagnostic copy with only the global timer reduced by 64. Zero differences in position, yaw, forward speed, action, zone, coins, stars, RNG or camera flags. The adjusted copy finished with timer 129,113 and still consumed 129,176 inputs. A real 98,046 exit must supply compatible state, including RNG. No verified 129,112 movie exists from this work.
- JP 96,959 vs US 95,876 already differ in Mario X (-1977.8 vs -1904.6), speed (71.82 vs 73.28), yaw (32226 vs 32646) and camera yaw (4164 vs 4353). Giant slot 30 moved from US (-3472.5, 3011.9) to JP (-3581.9, 2864.8) in XZ. The ground pound and blue drops depend on both giants' positions. After 72 identical US inputs JP had 66 coins and US had 76. The longer dialogue alone is not isolated as the cause. US 96,155 is still ~449 units away. The next frame is ~398 units away.
- JP koopa.inc.c checks distance below 400. The boost to agility 8 also requires a nonzero outcome, Mario farther than 1500, the running subaction and previous waypoint index below 28. The closer script checks a stored table. It does not reproduce the timing experiment.
- **I could not reproduce a universal t = 298 threshold.** In a diagnostic copy of Neon's 97,231 bridge state, placing Mario at the endpoint for one update then holding him at XZ (5000, 2000) latched the win at 97,241 and gave action 6 at 97,633. With the same procedure a 97,245 latch gave 97,627. These RAM-only probes have different movement and object histories from Neon's experiment. They cannot validate a playable line or refute the timing for his particular trajectory. His own table gives 97,608 at t = 296, only 58 frames earlier than 97,666.

## Directive evidence

| Archived run | ThiBlj met/tried | ReachFlag | CoinRun |
|---|---:|---:|---:|
| v143 corridor1200 | 0/97 | 0/71 | 43/1232 |
| v144 us106f corridor1600 | 0/27 | 0/210 | 0/1326 |
| v144 flag cliff micro | 0/21 | 30/316 | 0/805 |

These are kind totals across bases. They cannot identify every failed site. The old 900-unit gate excluded the race start roughly 2,007 units away. The 90-frame local budget could not cover the approach. At 97,151 the neutral overlay slid at -82.88 instead of re-jumping. The old handoff already succeeded from 97,157 (peak -386.44). No evidence of a JP-specific broken Done predicate.

The new rematch gate checks the live racer, endpoint, missing stars and camera mode. A 210-frame approach uses the giant positions and dropped coins, then brakes into the local setup. The first slide no longer earns a near-launch ETA. The controller projects quarter-steps into the narrow overlap between the ledge and underside. Neutral now re-jumps, with a B mutation available to slide. A generation-zero policy exposes the feedback controller to the existing GA. No new pad sequence, seed target or relaxed success predicate.

**Live JP WASM** in engine/tests/jp_v071_thiblj.rs starts from power-on, checks camera bit 4 after boot and uses no RAM edits. The two probes share the 96,959 prefix.

- Continuous neutral policy reached 76 coins at 97,044, crouched at 97,122, bonked at 97,123 and fell at 97,128 without negative speed. The next problem is shedding the remaining +19.52 forward speed on descent. Even matching the reference duration from crouch to flag would be too slow.
- Independent resumes from Neon's bridge recording at 97,151 / 153 / 155 / 157 all reached the original Done at 97,159. The 97,151 branch generated eight inputs, peaked at -385.8944, then replayed the recorded bridge inputs. At 97,231 it reached X 933.58 with 84 coins. The test steered via the ramp crest towards ReachFlag's target. At 97,295 distance was 384.14, ReachFlag returned Done and the endpoint latched KOOPA_RACE_WON. This measures four related resumes, not an atlas success rate.

ReachFlag lives in objectives/src/extra/npcs.rs outside the edit scope. Its walking waypoint and 390-unit success radius can miss the first valid frame. CoinRun asks for ten more coins within 360 frames, capped at 100. The four uphill and five bridge coins alone fall one short. JP weights for 20–99 coins are 32 for CoinRun and 14 for ThiBlj. THIBljSites already covers this seam with grid_log2 zero. THIKoopaRace requires THI:7, so it is silent before 100c. I left the full atlas unchanged pending evidence that more weight helps.

## Reproduction

The two requested Cargo commands passed with RUST_TEST_THREADS=1 and the specified worktree build environment. Library totals were 431 + 272 passed and 21 ignored. The live test passed. One parallel rerun failed the unrelated process-wide heap delta assertion in memstats while other tests freed memory. No test was disabled.

The CLI dry run passed with the worktree target linked to the shared target_wt during validation. This fallback starts from the verified race prefix because there is no qualifying flag prefix. Guide frames belong to US v135.

```bash
D=/workspaces/sm64-combined/sm64-AI-binds/venturi/runs/ds_swarm/shared_notes
python3 tools/venturi_cli.py run engine/atlases/star120_jp.json 10 \
  --rom jp --no-gpu --threads 16 \
  --seed "$D/neon_jp_v137_thi_race_start_m16f_85star_96959_cf4_PREFIX.m64" \
  --out runs/astra_v071_race --trial-from 96959 \
  --trial-goal stars:87+THI:3+THI:7 --expect-stars 87 --dry-run -- \
  --guide-m64 "$D/us_v135_cf4_120star_128778_nosave_v083R_267170_FRAMES_WR.m64" \
  --guide-from 95876 --guide-to 96895 --corridor off --speed-explore 0.5 --max-save-mb 256
```
