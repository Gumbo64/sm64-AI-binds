# US SL k=42 first-hop synchronization

**The fastest verified gen-0 Red #6 remains f101,882.** The short-hop policy reaches 93 coins ten frames earlier but takes 68 frames to reach the red. It finishes 47 frames behind the default. Neither clears f101,835 or f101,812. No shared export or full-run record claim.

## US WASM from power-on

Frame F follows F inputs. Offsets start at each movie's own landing with 10 coins, five reds and 29 awake bags. The default recording is byte-identical to the replay generated at a236370.

| Measure | a236370 | Current first policy | Short hop | v135 |
|---|---:|---:|---:|---:|
| Landing | 101,628 | 101,628 | 101,628 | 101,650 |
| Second flight | 54–66 | 54–66 | 38–49 | 38–49 |
| Forward speed at +50 | 21.0 | 21.0 | 28.2 | 28.2 |
| Awake bags at +50 | 12 | 12 | 13 | 9 |
| Awake bags at +80 | 3 | 3 | 8 | 2 |
| Coins at +50 | 22 | 22 | 22 | 32 |
| Coins at +80 | 26 | 26 | 35 | 51 |
| Coins at +110 | 48 | 48 | 57 | 76 |
| Coins at +130 | 56 | 56 | 60 | 88 |
| Coins at +160 | 78 | 78 | 75 | 93 |
| First 93 | 101,871 | 101,871 | 101,861 | 101,804 |
| First 93 → 95 and reds 5 → 6 | 101,882 | 101,882 | 101,929 | 101,813 |

## What sets the timing

The frame and object dumps show **Mario jumps before the main second wave**. At +38 every awake bag in both original traces is below y=1180. The main group starts rising at +42. In the US behavior code, landing can select a walk and reset the timer. The preparation animation launches the jump.

- The landings differ by about one unit in Z. Both have yaw 3900 and speed 2.1. All 29 bags are in action 2. The v135 timers are 24 at zero, two each at 1 and 2, and one at 34. k42 has 28 at zero and one at 34. The first eleven ground turns match in yaw. By +14 v135 already has three fewer bags and one more coin.
- Both hold A at +15–19 and fly through +32. v135 slows from 14.0 to 8.8, then recovers to 10.0 on landing. k42 starts at 16.3 and lands at 6.3. v135 takes a coin every frame at +23–30. At +33 it leads 21 to 16 with 14 versus 18 bags left.
- At +35 five v135 bags and four k42 bags show timer 1. At +37 v135 has turned to yaw −6367 at 13.6 versus −8733 at 10.1. v135 presses A at +38 and releases at +39, cutting vertical velocity from 41.4 to 10.4. It collects 11 coins over +39–50 versus six for k42. The earlier bank and this flight account for the ten-coin gap. Matching flight timing alone does not reproduce the drops.

## Policy and remaining loss

The alternate genome tracks the moving pack, limits forward speed to a 9–10 target and reserves thrust during descent. It turns across the pack and accelerates through a short jump when 36 nearby drops and contact with a low stack coincide. At speed the ground planner takes over. It rewards another pass through remaining bags when a half-turn covers the cloud radius. All decisions use live state.

The short hop stays grounded from +50 through +160. It has 57 coins at both +110 and +120 while the bag count falls from six to four. The larger loss comes after the quota. At f101,861 the rider is still at XZ (−2324, −3838). It passes west of the red and loops back from Z=−6081 at +280. The first policy spends only 11 frames between 93 and the red.

## Reproduction and checks

Both requested locked Cargo suites passed. Set `K42_OUT` to an existing temporary directory for the meadow test with `--nocapture`. The short-hop test uses the third raw policy on large packs before materialization deduplicates plans. The default uses the first materialized plan. Both check shell retention, camera bit 4, consecutive counters and input-only replay parity. CLI verification with `--rom us --expect-stars 89` passed with zero RAM edits for both outputs. The 89-star first hit is f100,490 in each.

For the ignored `trace` test use `K42_FROM=101627 K42_TO=101705`, set `K42_TRACE` to the comma-separated movies and `K42_DUMP` to the comma-separated frames 101628 through 101705. The dump includes each bag's slot, action, timer and position. No search ran.
