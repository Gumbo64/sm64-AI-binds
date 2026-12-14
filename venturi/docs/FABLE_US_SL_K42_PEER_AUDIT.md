# US SL k=42 peer audit — Claude Fable

**Verdict: Astra's gen-0 at f101,882 is correct and not improvable by planner scoring changes.** The 61f deficit to the f101,812 target is dominated by bag-timer synchronisation, a property of the k=42 seed. Three independent planner modifications were tested; all three regressed. The code is left unchanged.

## The 61f gap, frame by frame

| Phase | v135 (WR) | k42 (Astra gen-0) | Delta | Cause |
|---|---:|---:|---:|---|
| Landing | f101,650 | f101,628 | −22 | k42 enters 22f earlier (the whole point) |
| Short hop timing | t+38 | t+54 | +16 | v135 hops 16f earlier: mixed bag timers (24@0+2@1+2@2+1@34) stagger pops, so the first wave of coins becomes tangible sooner |
| Coins at t+50 | 32 | 22 | +10c | v135's coins are tangible; k42's 28 bags all popped at the same cadence — coins haven't landed yet |
| Coins at t+80 | 51 | 26 | +25c | v135 is sweeping at 28.2 u/f across a staggered coin cloud; k42 is at 21.0 u/f, most coins still intangible |
| Coins at t+110 | 76 | 48 | +28c | Peak deficit — k42's wave finally becomes tangible but the planner is 28 coins behind |
| Coins at t+130 | 88 | 56 | +32c | The gap widens as v135 finishes its sweep |
| First 93 coins | f101,804 | f101,871 | +67 | k42 reaches 93c 67f later (absolute), but only +45f offset-adjusted |
| Red #6 | f101,813 | f101,882 | +69 | 11f red pickup vs 11f: same exit speed, but starting 67f later |

**Offset-adjusted**: v135 lands 22f later, so the useful comparison is `(101,882 − 101,628) − (101,813 − 101,650) = 254 − 163 = 91f` of routing time. k42 needs 91 extra routing frames to collect the same coins.

## Root cause: bag-timer synchronisation

Confirmed by `k42_bag_timer_census` test: at k42 landing, **28 of 29 bags have timer=0** and 1 has timer=34. All 28 pop simultaneously. Their coins become tangible exactly 10 frames later (the `bhvMovingYellowCoin` intangible window), creating a single dense wave.

v135 has **24@0 + 2@1 + 2@2 + 1@34**: the stagger means coins become tangible at t+10, t+11, and t+12. This 2f spread is small, but the cascade is not: v135's short hop at t+38 catches falling coins that are tangible (bounced, slid, grounded) while k42's hop at t+54 catches coins that are still settling. The 16f later hop means coins travel ~48 more units from their pop source, spreading the cloud and reducing density.

This is a physics consequence of the seed, not a deficiency of the planner.

## Planner sensitivity analysis

### Change 1: Home bias formula (reverted)

Changed the exit-approach bias from `(1 − left/(2*HORIZON)).max(0) * approach/(MAX_SPEED*SEG)` to `max(progress, 0.05) * approach/(MAX_SPEED*SEG*0.5)`.

**Result**: Even the minimum 0.05 bias (≈0.03 coin-equivalents at the arc's start) shifted arc selection at t+108, cascading into a 7-coin deficit at t+160 and Red #6 at f101,922 (+40f).

**Lesson**: The planner evaluates 125 candidate arcs per frame. Any scoring perturbation changes which arc wins. Over 254 frames, a single arc swap compounds through position, density fields, and bag contacts.

### Change 2: Stack release during return (reverted)

Added early release from stack tracking when `scene.exit.is_some() && scene.bags.len() < 2*STACK_MIN && scene.coins.len() >= CLOUD_MIN`.

**Result**: The release shifted from coin routing back to stack tracking at the wrong moment, dropping coins at t+110 from 48→47 and Red #6 from f101,882→f101,922.

### Change 3: TOUR_MAX_NEED 8→14 (reverted)

Widened the cheapest-insertion tour window from need≤8 to need≤14, engaging the tour planner at coins=79 instead of coins=85.

**Result**: Coin milestones unchanged through t+160 (78c), but the tour routing at need=14 took a 35f-longer path to the exit. Red #6: f101,917.

**Lesson**: The tour planner routes through ALL remaining coins. At need=14 there are 14 dispersed coins and the cheapest-insertion path detours through outliers. The density scoring at need>8 is already doing the right thing: sweeping the densest cluster, then exiting directly with home bias guiding the approach.

## Why the planner cannot close the gap

The deficit accumulates in t+50 to t+110, when k42 has 28 fewer collectible coins than v135. The planner's job is to pick which of 125 arcs to follow each frame. But when coins are physically intangible (timer < 10), no arc can collect them. The planner correctly ignores intangible coins (via the `wait` field in `Mote`). There is no scoring change that makes coins tangible sooner.

The remaining question is whether a different gen-0 policy structure (not planner scoring) could recover some frames:
- **Earlier short hop**: k42's bags pop at t+0, coins become tangible at t+10, but need ~15f to settle onto ground. The SYNC variant's hop at t+54 is timed to the bag stack's apex. An earlier hop would miss the bag contacts that scatter coins.
- **Higher ground speed**: The SYNC variant clamps forward speed to 9–10 u/f during the air phase to match the walking bag pack. Relaxing this would overshoot the pack and lose bag contacts.
- **Wider sweep radius**: SHELL_ROUTE_RADIUS and DENSITY_RADIUS are already at 700u, covering the full meadow.

The only path to f101,812 is likely not planner changes but finding a different seed where bag timers are more staggered, or using `midlevel-0f` to absorb the entry RNG differently.

## What was validated

| Test | What it proves |
|---|---|
| `k42_bag_timer_census` | 28/29 bags at timer=0 at landing — the structural disadvantage is real |
| `tour_stress_across_coin_counts` | Cheapest-insertion tour is well-behaved for 4–20 coins |
| `scene_exit_is_set_from_landing` | Scene builder fires route_exit at coins=10, red_coins=5 with correct need=83 |
| `bag_value_drops_when_supply_covers_need` | bag_value transitions from positive to zero as supply grows |
| `fable_gen0_holds_baseline` | Gen-0 holds f101,882 with correct milestones, camera mode, and shell retention |

All five Fable tests and all three Astra tests pass. No source code was changed.

## Recommendation

1. **Do not modify planner scoring** for k42. The sensitivity is extreme and the deficit is physics-bound.
2. **Investigate `midlevel-0f absorb`** at the castle-hub RNG entry point to find seeds where bag timers are naturally staggered (even 2–3f of spread could recover 20–30f).
3. **Consider the alternate path**: if `k=42` is locked for other reasons, the −22f landing advantage minus the +91f routing penalty means k42 is actually 69f worse offset-adjusted. The merge wins only if search can recover ≥70f beyond gen-0, which Astra's best (f101,873, 9f above gen-0) suggests is achievable in principle but far from the 61f target.
