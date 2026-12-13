# US SL k=42 shell sweep

**First true Red #6 at f101,911 (t+283), 99 frames beyond the f101,812 cutoff.** The first gen-0 policy at each bind reaches the split 100 frames earlier than the old policy and 22 frames earlier than the supplied f101,933 search split. No full-run time or WR is established. No movie was promoted to shared notes.

## Live US WASM from power-on

Frame F follows F inputs. Both landings have 10 coins, five reds and 29 awake bags. The counts below use the same offsets for all three traces. The old 13-bag reading was at t+45.

| Measure | Old gen-0 | New gen-0 | v135 |
|---|---:|---:|---:|
| Landing | 101,628 | 101,628 | 101,650 |
| Awake bags at t+50 | 12 | 12 | 9 |
| Awake bags at t+80 | 10 | 3 | 2 |
| Coins at t+50 | 16 | 22 | 32 |
| Coins at t+80 | 29 | 26 | 51 |
| Coins at t+110 | 46 | 48 | 76 |
| Coins at t+130 | 52 | 53 | 88 |
| First 93 → 95, reds 5 → 6 | 102,011 | 101,911 | 101,813 |

The live test checks the transition from f101,910 to f101,911 at (-650, 973, -5367), shell retention, and `cf & 4 == 4` throughout the sweep. Input-only replay reproduced the end state. CLI verification of the temporary recording passed with zero RAM edits and 89 stars. Its star-count `first_hit` is f100,490, separate from the Red #6 event.

## What changed

- v135 is airborne at t+15–32 and t+38–49. The old policy flew only at t+10–27. v135 slows from 14.0 to 8.8 during the first hop, then accelerates through a short second hop and turns back on the ground. At t+50 it is already 328 units from the awake-bag centroid. A tight orbit around that centroid cannot explain the pickup rate.
- The new policy waits for the cluster to rise, leads its median motion by four frames on the ground, and trails by three frames along the facing and five laterally in the air. Tracking continues down to four clustered bags while supply is short. The GA also gets an early-hop, centre-following policy on stacked starts. Neither uses reference inputs or map coordinates.
- The planner allows one contact radius around the observed bounds, shifts weight toward coin density as supply grows and switches from 8/8/8 to 4/8/12-frame turns below four bags. The exit tour charges for pickups still speculative beyond the horizon.
- The remaining loss is visible on the second hop, t+54–66. At t+54 Mario has 24 coins and at t+67 he has 25. By t+80 seven fewer bags remain than before, yet three fewer coins are banked. The next priority is turning back through falling coins sooner while retaining bag contact.

## Reproduction

Both `cargo test --locked -p obrrt-objectives -p venturi` and `cargo test --locked -p venturi --test us_sl_k42_meadow` use the worktree target. Set `K42_OUT` to an existing temporary directory for a per-frame trace and diagnostic recording.

The following dry run passed in the main Venturi directory using its existing binaries and assets. It checks the arguments and atlas. No search ran. Rebuild with the changes before a live run. The wide box alone permits five-red false positives, so check both counters on consecutive frames.

```sh
python3 tools/venturi_cli.py run engine/atlases/star120_us.json 10 \
  --rom us --threads 16 --no-gpu \
  --seed runs/ds_swarm/shared_notes/seed_k42_30bags_101628.m64 \
  --out runs/astra_k42_stackhold_red6 --trial-from 101628 \
  --trial-goal 'coins:95..95@10.1+box:-690,900,-5490,-360,1150,-5160' \
  --expect-stars 89 --dry-run --no-rebuild \
  -- --guide-m64 runs/ds_swarm/shared_notes/us_v135_cf4_120star_128778_nosave_FRAMES_WR.m64 \
  --guide-from 101650 --guide-to 101813 --corridor off \
  --only-kinds Coins::ShellMeadowSweep,Shell::Drive --max-save-mb 256 --ts-frontier
```
