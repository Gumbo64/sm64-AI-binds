# US TTC `+117` fast-draw seeds: diagnosis and `PedroLaunch` fix

Branch `fable/us-ttc-117-fastdraw-wr`, 2026-12-13. US ROM, `cf & 4 == 4` throughout.

## Outcome

- **No new WR.** The live WR stays `first_hit@128,777` (v135). No `.m64` result is claimed.
- **The three `+117` seeds cannot be cashed as `+117` launches.** The bob passes 4 frames before Mario can be charged. This is a property of the approach and the BLJ ladder, not of the search.
- **`PedroLaunch` was broken and is fixed.** It now launches from every corner frame of all four v135 visits, on v135's frame and at v135's speed. Before: 11 of about 107 frames.
- **What is still on the table:** pass frame `T = 122` instead of 123..125. That is worth S4 `-3f`, S1 `-2f`, S2 `-1f`, S5 `-1f`, and needs the *return* draw steered, which nothing does today.

## Live numbers

Frames are relative to `a1`, the first TTC area frame of a visit (S4 122079, S1 122792, S2 123381, S5 123983). The seeds end at `a1 + 39`.

The pendulum (slot 11) draws at `+63` and again at `+99 + d1`. The pass frame is `T = 117 + d1 + d2`.

| Visit | v135 draws `d1 + d2` | v135 `T` | Star frame |
|---|---|---|---|
| S4 | 0 + 8 | 125 | 122,366 |
| S1 | 0 + 7 | 124 | 122,953 |
| S2 | 6 + 0 | 123 | 123,559 |
| S5 | 6 + 0 | 123 | 124,187 |

The three seeds, replayed with two different input sets:

| Seed | With the IL inputs | With the v135 inputs |
|---|---|---|
| S2 `K=0x34cf` | (42, 0) then (13, 0): pass at `+117` | opening draw (13, delay 22) |
| S4 `K=0x9071` | (42, 0) then (13, 0): pass at `+117` | opening draw (13, delay 0) |
| S4 `K=0xd218` | (42, 0) then (13, 0): pass at `+117` | opening draw (13, delay 18) |

With the IL inputs Mario first stands on the corner at `+95` with speed `-1.46`. The ladder from there to `-629.6` takes 26 frames (13 jumps), so the earliest launch is `+121`. The launch window is one frame:

- A launch one frame early is still knocked back at 598 but is not squished onto the bob, and falls away at `-16`.
- A fast (42) return swing never reflects (9 phases tested by diagnostic poke).
- Landing on the corner floor earlier than `+93` was only found with positive speed (`+14..+29`), which is the wrong sign for a BLJ.

So `+117` is 4 frames short. A return delay of 5 gives `T = 122`, which the ladder can meet.

## Why `us_v142_ttc_s2_34cf_117_debloated_10m_12t` went `PedroLaunch 8/0`

1. **The guide destroyed the fast draw.** The run used `--guide-m64 v135 --guide-from 123420`. The v135 inputs before `+63` turn the seed's opening draw into (13, delay 22). `FollowGuide` took 3,477 picks, so most branches entered a slow swing the guide's own launch then missed, and fell.
2. **Branches that kept the fast draw had no legal launch.** Pass at `+117`, earliest charge at `+121`.
3. **The old solver could not launch anyway.** Measured on v135 itself it reflected from only the last two jumps:
   - a full-back open-loop stick breaks the corner pin;
   - the ladder parity was not checked;
   - a fixed 27-frame setup emitted clamped, infeasible ladders;
   - the `-16` drag kink was missing from the speed model.
4. **Its success test was too weak.** It accepted `BACKWARD_AIR_KB` with speed above 400. Only the squish that follows one frame later keeps the speed.

## The fix (`objectives/src/inverse/dynamic.rs`)

No reference inputs are used. Everything follows from the live state.

- **Speed model.** Exact `update_air_without_turn` rung, including the `+2` drag below `-16`. The ladder solves the constant stick share that lands on `-629.6` in `n` frames, and rejects a wrong parity.
- **Schedule.** The last landing must be on the pass frame. While the return draw is pending the plan targets the earliest delay it can still meet (0 or 5..=12) and re-plans when the draw happens.
- **Corner pin.** Mario stays pinned iff the first quarter-step endpoint truncates to a lattice cell on the anti-diagonal through the tip `(504, -720)`. Each frame's stick is chosen from that rule with a margin.
- **Walk-in.** A cell that landed short backs up with a held or a neutral stick, whichever quarter-steps onto the pin point. Neutral below speed 16 repeats the previous frame's velocity, about 2% longer.
- **Dive.** The reflection keeps its speed only when the dive ends in the lattice cell `(1049, -1247)` with `x < 1049.02`. Lower `x` falls at `-16`; higher `x` is a real squish at speed 0. The dive endpoint is predicted to 0.002 units and the stick is picked to land in that cell.
- **Contact frame.** The stick share trims the reflected speed to 598.0.
- **Done** is now the speed-keeping idle (`0x0C400201`, speed above 400), one frame after the knockback.
- The open-loop launch seeds are gone. Only the feedback policies can track the live camera.

## Results

`engine/tests/us_ttc_fastdraw.rs`, live on the US ROM:

- **`pedro_launch_reflects_from_every_corner_frame_of_v135`**: all 112 corner frames of S4, S1, S2 and S5 bind, and both policies of each reach the idle at `T + 4` with speed 598.0 ± 0.1 and `cf & 4 == 4`. For S4, S2 and S5 the launch is then spliced in front of v135's own tail: the star arrives on v135's frame and the run ends with 120 stars in the Grand Star cutscene.
- **`fast_draw_seeds_pass_before_the_ladder_can_finish`**: the draws and frames in the tables above, and the directive refuses to bind from `+99` to `+117` on all three seeds.

The S1 tail is not spliced: v135's open-loop S1 ascent only follows from its own contact point (`z = -1247.75`).

Checks run, all passing:

```
cargo test --locked -p obrrt-objectives -p venturi      # 400 + 264 unit, all integration
cargo test --locked -p venturi --test us_ttc_fastdraw   # 2 passed
cargo test --locked -p venturi --lib us120_inverse -- --ignored   # with US120_ROM / US120_MOVIE
```

One edit is outside the requested file list: `engine/src/tests/us120_inverse.rs` asserted the old knockback end state at the four final rungs. It now asserts the idle. It is an ignored live test and passes.

## Not done

- No search was launched. The only search-shaped work left is finding inputs between `+62` and `+98` that move the return draw to delay 5 while still reaching the corner by about `+95`.
- `midlevel-0f mine` finds no movement-preserving edit that moves the return draw (0 options at `--max-dist 0.05`; 1 at 2.0). Gross single-frame edits do reach 12 distinct draws, so the lever exists but costs position.
- `RngSteer` / `TtcFastDraw` (`rng_inv.rs`, out of scope here) only steers the opening draw (`timer < 64`). Extending it to the return draw is the structural unlock.

## Recommended bounded test

Dry-run checked (`--dry-run --no-rebuild --no-gpu`) in the main workspace. Run after this branch is merged and `doctor --fix` has rebuilt the binaries.

```bash
cd venturi
python3 tools/venturi_cli.py run engine/atlases/star120_us.json 10 \
  --rom us --threads 16 \
  --seed runs/ds_swarm/shared_notes/us_v135_cf4_ttc_s4_9071_0fhub_seed_122118.m64 \
  --out runs/us_v143_ttc_s4_9071_pedro_fix_10m \
  --trial-from 122118 --trial-goal stars:115+TTC:4 --expect-stars 115 \
  -- --guide-m64 runs/ds_swarm/shared_notes/us_v135_cf4_ttc_s4_9071_il_approach_GUIDE_ONLY_not_a_result_122179.m64 \
  --guide-from 122118 --guide-to 122174 --max-save-mb 256
```

- The guide is the `9071` seed plus the S4 IL inputs up to `+100`. It keeps the (42, 0) draw and reaches the corner at `+95`. It is a guide only: continued as is, it passes at `+117` and dies.
- S4 `9071` is the pick because it has the largest gain (`-3f` at `T = 122`).
- Expect `best=-` unless a branch draws a return delay of 5..=8. If `diagnose` shows `PedroLaunch` binding but never launching, that is the return draw, and the next step is the `rng_inv.rs` extension above, not a longer run.
- A star before `122,366` is only a WR candidate after the downstream chain to the Grand Star is re-closed and `venturi_cli.py verify --rom us --expect-stars 120 --expect-grand-star` passes.
