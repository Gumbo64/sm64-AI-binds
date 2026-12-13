# US SL k=42 second hop and coin sweep

**The first gen-0 policy reaches Red #6 at f101,882 (t+254), 29 frames earlier than 8b930e3.** It misses f101,850 by 32 frames and the f101,812 cutoff by 70. The t+50–110 pickup gap remains. No shared movie was promoted and no full-run improvement is claimed.

## US WASM from power-on

Frame F follows F inputs. Each column starts with 10 coins, five reds and 29 awake bags. Offsets use each movie's own landing.

| Measure | 8b930e3 | New gen-0 | v135 |
|---|---:|---:|---:|
| Landing | 101,628 | 101,628 | 101,650 |
| Awake bags at t+50 | 12 | 12 | 9 |
| Awake bags at t+80 | 3 | 3 | 2 |
| Coins at t+50 | 22 | 22 | 32 |
| Coins at t+80 | 26 | 26 | 51 |
| Coins at t+110 | 48 | 48 | 76 |
| Coins at t+130 | 53 | 56 | 88 |
| Coins at t+160 | 70 | 78 | 93 |
| First 93 coins | 101,892 | 101,871 | 101,804 |
| First 93 → 95, reds 5 → 6 | 101,911 | 101,882 | 101,813 |

## What the trace shows

Both routes fly at t+15–32. The second flight is t+38–49 for v135 and t+54–66 for both k42 policies. At t+38 the k42 pack is still on the snow. At t+46 several bags are at y=1301 while others remain at y=1138. Mario takes only one coin during the second flight, at t+62.

v135 stays grounded from t+50 through the red. At t+50 it is moving at 28.2 units/frame versus k42's 21.0. It turns through the bags and picks up coins at t+52, 56, 58–59, 62, 65–69 and every frame from 72 through 99. The t+56 and 58 pickups are 43 and 40 frames old, while the t+65 and 66 pickups are just 11 and 12 frames old. The turn catches both older drops and fresh bursts.

At t+80 v135 is at (−2594, 1155, −3892) with velocity (−41.4, 0, −10.2). k42 is at (−2311, 1112, −3244) moving (+24.9, 0, −22.7). v135 is crossing the cloud faster, with no evidence of sustained ground braking. Its input strategy cannot be inferred from the pickups alone.

## Controller and verification

The existing gravity, bounce, slide and tangibility model now counts distinct coins entering ground pickup range over eight frames. The default keeps tracking the stack while supply is short. A third GA policy can release early for 25 nearby predicted pickups. An experimental early turn reached 41 coins at t+80 but left ten bags awake. The default retains the later hop.

The joint score keeps full bag credit until supply covers the quota. As the quota approaches, it rewards progress toward the red and budgets eight frames per pickup beyond the prediction horizon. The route reaches 93 coins 21 frames earlier, then spends 11 frames reaching the red instead of 19.

Both requested Cargo suites passed. Run `cargo test --locked -p venturi --test us_sl_k42_meadow -- --nocapture` with `K42_OUT` set to an existing temporary directory to capture the route. The ignored `trace` test accepts `K42_TRACE`, `K42_FROM` and `K42_TO` for position, velocity, action and pickup rows.

The live test checked the shell and `cf & 4 == 4` from landing through f101,882, the consecutive-frame counter change and input-only replay parity. The red ended at (−499.534, 973, −5197.134). CLI verification with `--rom us --expect-stars 89` passed for both k42 recordings with zero RAM edits. The 89th star's `first_hit` was f100,490 in both.
