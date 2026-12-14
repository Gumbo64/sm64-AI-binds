# US SL meadow supply and Red #6 arrival

Credit for all three ideas goes to the **community SL 100c meadow brute-forcer
(`sm64_us_gfxtest_260125`)**. Venturi uses live objects and mutable controller
inputs. No reference seeds or RAM edits are involved.

## Supply before pickup

`shell_route::coins_potential` adds banked coins to active
`bhvMovingYellowCoin` objects in the US west harvest box, including the first
ten intangible frames. It requires a shell in SL area 1, 10–69 coins, at least
four moving yellows in the box and an uncollected SL 100-coin star.
`Coins::ShellMeadowSweep` gives a six-frame ETA credit per threshold crossed
at 60 and 140. The k42 input-only test reaches all three tiers before 30 banked
coins. At landing +80 it observed 27 banked and 113 moving.

**Scope limitation.** The archive implementation of `SLMeadowHarvest` lives in
`scattershot/src/objectives/lenses120.rs`, outside the authorized file list.
The supply tiers affect sweep scoring only. The shipped US archive key still
starts at 30 coins and uses four loose-supply tiers. It cannot retain separate
early states on the basis of potential alone.

## Returning to Red #6

The community projection is `horizontal_distance / 56 + abs(wrapped_yaw_error) / 2048`.
Venturi aims at the live red. A half-turn costs 16 frames. Fable's 25-coin
funnel now rewards reductions in projected time while the longer-range ramp
keeps its distance weight. The finish-pass ETA uses the projection alone at
93 coins. Before quota it also charges up to one pickup interval for shell
speed below 56. The existing exit lens splits each of three coin milestones
by positive forward motion within 60 degrees of the red.

## Snow controller genes

The sweep uses two existing mutable button genes on SL and CCM shell rides
with `cf & 4 == 4`. Z requests a one-frame C tap in the dominant stick
direction, with at least 24 frames between taps in the played history.
B selects full acceleration along facing yaw relative to camera yaw.
The overlay removes R and raw C inputs. The ordinary planner requests neither
gene. The paired k42 test checks all four taps for camera safety and verifies
that C-right changes the RNG trace over 24 frames.

## Verification

The objectives and engine library suites passed, including v109, v113,
the US meadow handoff and shipped-atlas validation. The k42 exit-funnel,
Fable and meadow potential integration suites passed.

The main workspace CLI audit of the v135 v083R US reference passed its 1%
gate with 744 controllable loops (0.98%), zero root frames and zero dead or
flickering RNG lenses. The binary prints its own stricter loop verdict.
All three meadow lenses were active without flicker.

| Lens | Possible values | Observed values | Distinct SL reference keys carrying lens |
| --- | ---: | ---: | ---: |
| SLMeadowHarvest | 4 | 2 | 43 / 785 |
| SLMeadowRed6Exit | 6 | 3 | 13 / 785 |
| SLMeadowLastCoin | 15 | 4 | 53 / 785 |

Harvest appeared on 5.48% of distinct SL reference keys. Search archive
occupancy remains unmeasured. No search was launched or timesave claimed.
