# US SL Moneybag timing and Red #6

**No WR merge.** The verified k=42 export reaches orange 6 at f101834 with 95 coins, 22 frames late. It ties the [archived harvest](ASTRA_SL_K42_PRE1714_WR.md). The two new exit inputs leave Mario 34.2 units closer in XZ to the next red. No downstream timesave is established. The two new naturally staggered landings both missed the deadline. I left the planner unchanged.

## What the timer census measures

[Fable's census](FABLE_US_SL_K42_PEER_AUDIT.md) reproduces. Its simultaneous pop explanation fails two controls. Changing only four action timers gave the identical 254 gen-0 pads and f101882. Running the same gen-0 policy from the actual v135 landing reached only 88 coins by +350. The recorded v135 controls already had 95 at +163.

The US source under `sm64-binds/sm64-port/src/game` explains the distinction.

* In `behaviors/moneybag.inc.c`, the 800-unit home check switches movement and return actions. Returning within 100 units of home can spawn a hidden copy. The subsequent Mario proximity check can immediately restore movement. Repeated boundary crossings produce the stack.
* The hidden copy spawns a visible bag strictly inside 400 units. `obj_behaviors.c` uses Mario's **graphics position** in three dimensions. At k=42 f101605 the shell raises graphics Y from 1243.69 to 1285.69. Using MarioState would put the nearest copy at 392.2 instead of 401.47 and predict a false wake.
* The appearance loop adds 12 opacity per tick. After 22 ticks action 2 begins with timer zero. A successful attack sends a bag to action 5. Its **death** timer at 1 releases five yellows. Changing a movement timer cannot replay the earlier position, collision state or RNG history. The new action-2 bags still had negative intangible timers at landing, 24 on v135 and 28 on k=42.

The live US trace starts at L10A1 f101012 on v135 and f100990 on k=42, RNG 36859 and 23928 respectively. The shell passes almost the same coordinates. At 41 frames before landing the original bag's jump state is 4 (walk) on v135 and 1 (prepare) on k=42. The landed movement branch samples `random_float()` to make this choice. One tick later the nearest hidden distances are 793.51 and 797.56. The hidden objects have different positions before the final approach. The two replays alone cannot separate the upstream contribution of entry RNG, snow calls and global timer phase.

| Frames before landing | v135 new bags | k=42 new bags | Relevant distances |
|---|---:|---:|---|
| 24 | 2 | 0 | v135 377.50, 392.08, then 409.63. k=42 minimum 438.87 |
| 23 | 2 | 0 | v135 next two 372.61 and 391.70, then 401.48. k=42 minimum 401.47 |
| 22 | 24 | 28 | Both remaining groups inside 400 |
| Landing | 24×0, 2×1, 2×2, 1×34 | 28×0, 1×34 | Action timers |

## Interventions and live measurements

The diagnostic copy of the power-on k=42 state changes only `oTimer` on the first four zero-timer bags in pool order to 1, 1, 2, 2. The test checks the resulting histogram and compares every controller input to the unmodified baseline. No diagnostic state feeds the exporter. This tests the proposed histogram, with no claim about every assignment.

For each real variant only stick X/Y at zero-based input 101604 changed from (−106,107). A stays held. Centering yields 27 distances of 399.29–399.75 and one of 407.78 at f101605. The smaller turn (−30,28) puts six inside. The remaining bags activate at f101606. Both keep the original entry and landing frame.

| Landing and controls | +50 | +80 | +110 | +130 | +184 | First 93 | Orange 6 |
|---|---:|---:|---:|---:|---:|---:|---:|
| v135 recording | 32 | 51 | 76 | 88 | — | 101804 | 101813 |
| v135 gen-0 | 20 | 40 | 49 | 52 | 65 | — | — |
| k=42 gen-0 | 22 | 26 | 48 | 56 | 80 | 101871 | 101882 |
| k=42 diagnostic timers | 22 | 26 | 48 | 56 | 80 | 101871 | 101882 |
| k=42 centered, 27 early | 20 | 27 | 46 | 57 | 73 | — | — |
| k=42 (−30,28), 6 early | 22 | 33 | 56 | 63 | 76 | — | — |
| k=42 archived hop with new turn | 22 | 37 | 55 | 66 | 93 | 101807 | 101834 |

Offsets use each landing. Traces stop at the sixth red or +350. The k=42 deadline is +184. Gen-0 uses the first materialized ShellMeadowSweep policy at each decision.

The first five k=42 gen-0 moving-yellow birth frames are 101632, 101635, 101638, 101639 and 101642. At +80 **99** moving yellows have intangible timer zero versus **84** on the v135 recording. This pool count says nothing about reachability. It rules out most loose coins still being intangible. The k=42 hop collects 11 more coins by +80 from exactly the same landing. The route through the scatter and the position at the end of the harvest both matter.

The hop recovers 64 frames to 93 versus default gen-0, then takes 27 frames to reach the red versus 11. On v135 that leg takes 9. At f101807 the hop is still at XZ (−1835,−4205), roughly 1723 units from the red (−529,−5329). Five frames remain. An earlier exit needs a different collection line that brings the last yellows toward the red. These controls do not establish a global optimum.

## Export and reproduction

The file in the main workspace's `venturi/runs/ds_swarm/shared_notes` is `astra_us_sl_staggered_red6_101834_cf4.m64`. SHA-256 is `adc840ac94d7e3ffeb33e2ded5f751224617003d1355df2d2bfbdc1fb72564b8`. Despite the requested filename it uses the synchronous landing. Only indices 101832 and 101833 differ from `astra_k42_pre1714_red6_101834_95c_cf4.m64`. Both use (85,84). Distance to (416,−4522) falls from 1269.22 to 1234.99.

Power-on US CLI checks passed for the seed, archived hop and export with 89 stars first_hit 100490. The v135 control passed 120 stars and Grand Star first_hit 128777. The separate live replay checks the shell, camera bit throughout SL, target disappearance, 93→95, 5→6 and `bhvOrangeNumber` params 0x00060000. Frame F follows F inputs. No RAM edits in any movie.

From this worktree's `venturi/` the library suites passed 436 and 279 tests with 6 and 16 ignored. The live integration test passed with fixtures present. The Python replay writes only with `--export` and refuses to overwrite.

```bash
export CARGO_PROFILE_DEV_DEBUG=0 CARGO_PROFILE_TEST_DEBUG=0 RUSTC_WRAPPER= CARGO_BUILD_RUSTC_WRAPPER= CARGO_TARGET_DIR=/workspaces/sm64-combined/sm64-AI-binds/venturi/target_wt
cargo test --locked -p obrrt-objectives -p venturi --lib
cargo test --locked -p venturi --test us_sl_staggered_seed -- --nocapture
/workspaces/sm64-combined/sm64-binds/python/.venv/bin/python tools/us_sl_staggered_seed.py
python3 tools/venturi_cli.py verify /workspaces/sm64-combined/sm64-AI-binds/venturi/runs/ds_swarm/shared_notes/astra_us_sl_staggered_red6_101834_cf4.m64 --rom us --expect-stars 89
```

The following follow-up passed CLI dry-run checks. It would test the continuation to SL bit 7. Another search was active. Nothing launched and the GPU sidecar was excluded.

```bash
cd /workspaces/sm64-combined/sm64-AI-binds/venturi
d=runs/ds_swarm/shared_notes
python3 tools/venturi_cli.py run engine/atlases/star120_us.json 5 \
 --dry-run --no-gpu --no-rebuild --rom us --threads 16 --rng-seed 69 \
 --seed "$d/astra_us_sl_staggered_red6_101834_cf4.m64" --trial-from 101834 \
 --trial-goal 'stars:90+SL:7' --expect-stars 90 --out runs/astra_sl_after_red6_69 -- \
 --guide-m64 "$d/us_v135_cf4_120star_128778_nosave_v083R_267170_FRAMES_WR.m64" \
 --guide-from 101813 --guide-to 102048 --corridor off --max-save-mb 256
```
