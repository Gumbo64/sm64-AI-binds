# US `SL:100c` `k=42` single-cutscene: gap dissection and `Coins::ShellMeadowSweep` route planner

Branch `fable/us-sl-k42-single-cutscene`. Frame F is the state after F inputs, US ROM, live WASM from power-on, zero RAM edits.

## Result

**Not cracked.** No movie reaches `93 -> 95` at Red #6 before the v135 WR's f101,813 from the k42 landing, so nothing was saved to `runs/ds_swarm/shared_notes/` and there is no new verified `.m64`.

What this branch does deliver:

1. **The f102,002 "solve" in `runs/us_k42_2stage_red6_95c_r2/best.m64` is a false goal.** At f102,002 it holds 96 coins with 5 reds: it never touches Red #6 (it crosses the goal box at y=973 with 95+ yellows). The real gap to close is therefore not 189 f from f102,002; the best true Red #6 contact from k42 remains `astra_k42_pre1714_red6_101834_95c_cf4.m64` at **f101,834 (+21 f behind the WR)**.
2. A new exact-count goal, `coins:N..M`, and a tight Red #6 box that together make that false goal impossible.
3. A general receding-horizon shell route planner inside `Coins::ShellMeadowSweep`, used as the directive's first GA individual. With **no search at all** it takes the k42 landing to a true `93 -> 95` at Red #6 at **f102,011** without being knocked off the shell. That is a seed for `atlas_search`, not a timesave.
4. Live tests that pin the WR's splits and the planner's behaviour.

## Corrected premises

| Brief said | Measured |
|---|---|
| Seed has "30 bags / 30 coins banked" at f101,628 | 10 coins, 5 reds, **29 awake Moneybags**, shell at (-2323, 1170, -4075), v=2.1 |
| r2 reaches `coins:95@Red #6` at f102,002 | 96 coins, 5 reds, Red #6 never collected |
| v135 needs a single-cutscene merge | v135 is already single-cutscene: Red #8 at f101,939 (99c), 100th coin 4 f later |
| k42 edge | Same landing spot and speed as v135, **22 f earlier** (f101,628 vs f101,650) |

## Frame-by-frame gap (aligned on shell landing, `t+0`)

| | v135 WR | astra k42 (best true) | r2 `best.m64` | routed gen-0 (no search) |
|---|---|---|---|---|
| Landing frame | 101,650 | 101,628 | 101,628 | 101,628 |
| Coins at t+50 | 32 | 22 | 20 | 16 |
| Coins at t+80 | 51 | 37 | 32 | 29 |
| Coins at t+110 | 76 | 55 | 45 | 46 |
| Coins at t+130/140 | 88 (t+130) | 66 (t+130) | 52 (t+130) | 53 (t+140) |
| Coins at t+160 | 93 | 88 | 69 | — |
| Coins at t+185 | (done) | — | — | 63 |
| Bags left at t+45/50 | 9 (t+50) | — | — | 13 (t+45) |
| Bags left at t+75/80 | 2 (t+80) | — | — | 10 (t+75) |
| Red #6 (`93 -> 95`) | **t+163 = f101,813** | t+206 = f101,834 | never | t+383 = f102,011 |

v135 stage 2 (all asserted live): Red #7 f101,831, Red #8 f101,939 (99c), 100th coin f101,943, out of SL at f102,381 — **568 f after Red #6**.

Where the frames go: every line loses them in the **first 80 frames**. The WR bursts 27 of 29 bags by t+80 (about 3 f per bag, the game's limit: one bounce per frame and the dying bag blocks its slot) while staying inside the falling coin stack. The k42 lines lose the stack around t+45 (10–13 bags still alive) and then chase scattered bags and sliding coins one at a time. After t+110 all lines collect at a similar rate; the deficit is already fixed by then.

## Physical feasibility

- One coin per frame at most (confirmed on every frame of the WR trace); spawned coins are intangible for 10 f; the first tangible coin is about t+16.
- 83 yellows after landing ⇒ no line can hold 93 before about t+100; adding the run to Red #6 gives a floor of roughly **t+135–140**.
- The WR does t+163. The k42 budget to tie f101,813 is **t+185**; the WR's own pace from the k42 landing would be f101,791 (−22 f).

So `<= f101,813` from k42 is physically feasible with 22 f of slack against the WR's pace, and there are roughly 25 f between the WR and the floor. It cannot be had by replaying WR inputs: bag walks are RNG-driven (1/6 walk on each landing) and the k42 entry RNG differs. No `k=40..44` variant is needed for feasibility; k42's landing is as good as the WR's.

## `Coins::ShellMeadowSweep` upgrade

New module `objectives/src/extra/collectibles/shell_route.rs` (no reference inputs, no level constants):

- **Model**: shell rider (0x800/frame turn on ground, none in air, exact ground/air speed laws), coins as moving bodies (gravity, half-speed bounce, slide, intangible timer) read from two frames of history, a ground surface sampled from resting coins, contact at 137 u, one coin per frame, bags busy for two frames.
- **Planner**: 125 candidate steering plans (5 turn rates × 3 segments × 8 frames, 24 f horizon) rolled out through the model. Harvest score = discounted pickups + bag value + coin density ahead. When the quota is within 8 coins and an exit (nearest live red coin) is known, it switches to a cheapest-insertion tour scored by frames to the exit, rejecting any plan that would take one coin too many.
- **Hazards**: anything that knocks Mario off the shell (re-hidden Moneybag, sign, Mr. Blizzard, map-edge walls) carries a crash cost.
- **Stack phase**: while 12+ bags fly together the pad matches the stack's median step in the air and hops in phase with it.
- Wired in through `gen0_policies` (one 240-frame closed-loop individual per bind) and the existing overlay. Lens set is untouched: no new lens, no grid, `star120_us.json` not edited.

Model fidelity, live against the WR's own sweep (f101,650..101,813, 90 grounded 24-f windows): forecast 1,203 pickups vs 1,326 made (91%, never over-counts), mean end-position error 16.8 u.

Live result with no search (`routed_sweep_from_k42_landing`): never off the shell, 29 → 13 bags by t+45, exactly 93 coins then Red #6 for 95 at f102,011, inputs replay identically from power-on, 89 stars, `cf & 4` set.

**Why it is still slow**: the planner keeps the stack only until about t+45. After each burst the stack's bags re-hop out of phase and spread; the planner follows the median, drops below the 12-bag threshold with 10–13 bags alive, and falls back to coin chasing. Holding the stack to 2 bags (as the WR does) is the whole remaining gap, and it needs the bag hop/walk RNG to cooperate — which is a search problem, not a steering one.

## `coins:N..M` exact-count goal

`TrialGoal::Coins` gained an upper bound (`engine/src/config.rs`, `tools/venturi_cli.py`); `coins:95` behaves as before. Use with the tight Red #6 box:

```
coins:95..95@10.1+box:-574,900,-5374,-484,1150,-5284
```

Exactly 95 coins inside ±45 u of Red #6 can only be `93 -> 95` by the red. Caveats: with the old wide box a 95-yellow/5-red state still passes, so use the tight one; the WR itself grazes the red at 137–153 u, so the tight box costs a line 1–2 f. Stage 2 from a k42 state is **unverified**; the reference is the WR's 568 f.

## Recommended run (from main `venturi/` after merge; not run here)

```bash
python3 tools/venturi_cli.py doctor --fix
python3 tools/venturi_cli.py run engine/atlases/star120_us.json 10 \
  --rom us --threads 16 \
  --seed runs/ds_swarm/shared_notes/seed_k42_30bags_101628.m64 \
  --out runs/us_k42_routed_red6 \
  --trial-from 101628 \
  --trial-goal 'coins:95..95@10.1+box:-574,900,-5374,-484,1150,-5284' \
  --expect-stars 89 --dry-run \
  -- --guide-m64 runs/ds_swarm/shared_notes/us_v135_cf4_120star_128778_nosave_FRAMES_WR.m64 \
     --guide-from 101650 --guide-to 101815 --corridor off \
     --only-kinds Coins::ShellMeadowSweep,Shell::Drive --max-save-mb 256 --ts-frontier
python3 tools/venturi_cli.py diagnose runs/us_k42_routed_red6
```

Drop `--dry-run` once the flags check out. Success is a best cell at `<= f101,812`; anything above f101,834 is no better than the existing astra line. If the best cell stalls with 10+ bags alive past t+50, the lever is the stack phase (`SHELL_STACK_MIN`, the in-phase hop), not more search time.

## Tests

- `cargo test --locked -p obrrt-objectives -p venturi`
- `cargo test --locked -p venturi --test us_sl_k42_meadow` — `wr_meadow_splits_and_model_fidelity`, `routed_sweep_from_k42_landing` (skip without the ROM/movies); `trace` and `model_audit` are `#[ignore]` diagnostics driven by `K42_*` env vars.
- `pytest tools/test_venturi_cli_v101_trial_goal.py`
