# US SL finish cleanup

Task 19168 logged 12,280 of 25,929 cells (47%) and 14 values for
`SLPost100cStarApproach`. The old ladder could key a distant anchor or
unrelated star and emit a separate readiness field. The US atlas now uses
one field with five 180-unit tiers per target, no grid and a 900-unit
cutoff. It requires controllable play, at least 100 coins and a tangible,
active spawned target. SL:7 ownership switches the target from the 100-coin
star to SL:5 with eight reds. JP keeps its missing-red and anchor behavior.
The v111/v112 atlas tests now distinguish those contracts.

- `SlHead::Climb` already required a missing SL:1. Its 500-unit corridor
  included the flat spawn path beside the red-star finish. The 43 attempts
  were run totals. The reference position at frame 101930 was outside that
  corridor. Eligibility now starts at the spiral foot and ends at 95 coins.
- `WarpHole::Enter` had no proximity or shell check. SL's hole leads to
  the igloo at (569, 2150, 1336). Its fading teleports use a separate
  directive. Ordinary holes now require an off-shell approach within
  touch radius plus 1,200 units of the object position, even with zero home.
  The global US warp weight stays unchanged.

## Verification

Both requested locked Cargo suites passed with 991 library tests and five
meadow tests passing, 23 ignored and zero failures.

Full US `audit-atlas` on
`us_v135_cf4_120star_128778_nosave_v083R_267170_FRAMES_WR.m64` passed
with both the main release binary and the worktree build containing the
new Rust logic. Both measured 0f root fallthrough, 741 controllable loops
(0.98%), zero dead or flickering RNG lenses and a live, non-flickering
finish lens. The binary labels any nonzero loop count FAIL. The CLI's
1% gate passed. Atlas-wide telemetry still listed 28 dead and 20
flickering non-RNG lenses.

Worktree audit JSON for frames 101930–102395 counted distinct Course_SL
buckets containing the lens.

| Replay | Buckets | Share |
| --- | ---: | ---: |
| US v135 reference | 8 / 47 | 17.0% |
| Task 19168 saved best | 13 / 49 | 26.5% |

Both replay shares meet the 35% target. Live archive occupancy and new
directive attempt counts remain unmeasured. No search was launched.
