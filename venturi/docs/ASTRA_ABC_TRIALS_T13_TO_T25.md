# ABC Trials 0xA from Ascent13 toward Ascent25

**Continuous frontier — Ascent16, grounded at Y 6079 on frame 7365.**
The climb starts at power-on with no movie, saved state, guide, or RAM edits.
The atlas and the hack put Snufit on the approach to Ascent16. Ascent19 is
the Chuckya section. Ascent17 through Ascent25 remain open from this prefix.

## First grounded arrivals

Frames count consumed inputs from boot. Positions come from the continuous export.

| Atlas milestone | Frame | X | Y | Z | Contact |
| --- | ---: | ---: | ---: | ---: | --- |
| Ascent13 | 3958 | 6048.71 | 5213 | -6243.20 | Whomp exit with buffered dive |
| Ascent14 | 4179 | 7306.98 | 5442 | -3996.30 | Paired Goombas 123 and 124 |
| Ascent15 | 4863 | 7538.26 | 5706 | 4.84 | Scuttlebug 133 |
| Ascent16 | 7365 | 6882.32 | 6079 | 6002.84 | Goomba triplet from 122, then Snufit 132 |

The new EnemyLure policies use live positions, home coordinates, velocity,
damage and action transitions. The paired Goombas extend the chase through
a collision. The Scuttlebug changes home on knockback, so tracking follows
the same slot and behavior across those changes. Mario walks into
`TripletSetup` at f4892. The controller waits for three children on the
spawn ring to line up across the gap, then adjusts the rollout between
bounces. Mario reaches the far runway at f7174.

The Whomp exit uses `Pause::DiveRecover` for the dive at input index 3944
through the rollout at f3949. At f7340, `Pause::GtPhase` uses GT 7341
and the Snufit's 4000-angle-unit step to target the next high point during
descent. START advances one live tick, then 13 frozen ticks advance GT.
The rollout resumes at f7354 and the rebound occurs at f7357. Both pause
events are checked on the autonomous path's fresh replay.

## Verification

- `opening_from_power_on` materializes the bound policies from boot with
  three opening kinds. Its Arc archive cell 1 produced
  `runs/abc_trials/astra_continuous_t16_0xa.m64` in the main Venturi workspace.
  SHA-256 `a12767249b82bcb1126d84bdcc8eab89485cfd3cfd8ddb1ecaafa23deb5b8c22`.
- `tools/abc_trials_export_verify.py` found zero A presses and **7365/7365**
  exact WASM and fresh-EEPROM libmupen64plus frames, zero differences in
  XYZ, action, RNG, global timer, yaw, level, stars and holding. The final
  export reproduced the same bytes. The first 3958 input records match
  the original Ascent13 export byte for byte. This checks emulator parity only.
- CLI `verify --rom us --expect-stars 0` passed from Frame 0 with the
  hack ROM and WASM mapped to the US slot in-process. The header warning
  compares the hack CRC to the retail US CRC. The hack header is intact.
- Separately, `atlas_search_frame0_climbs_past_ascent13` ran Search with
  `seed_boot()`, `--forbid-buttons A` and `--only-kinds Inverse::*,Pause::*`.
  It reached Ascent16 at zero-based iteration 48, with 6904 cells and
  286 GA goals met. The test checks every pad and replays the earliest
  Ascent16 cell from boot.
- `cargo test --locked -p obrrt-objectives -p venturi --lib` passed
  430 and 272 tests respectively, with 21 ignored overall.
- `cargo test --locked -p venturi --test abc_climb` passed all 11 tests with
  `ABC_TRIALS_ROM`, `VENTURI_WASM_OVERRIDE` and `ABC_TRIALS_REFERENCE` set.
  The reference replay checked the 16-value cap for every non-Stage lens.
- `atlas_audit validate` reported 189 lenses, six stages, zero errors and
  zero warnings. The 56607-input reference `tas` audit exited 0 with
  `--max-root-frames 0 --max-loop-pct 1`. It found 0 root frames, 534
  loops in 54172 controllable frames (0.99%), zero dead lenses and zero
  flickering lenses across 182 non-Stage lenses. The display prints
  `FAIL` for any nonzero loop count under its separate strict check.

## Remaining route

The Jongyon movie supplied object and geometry diagnostics and isolated
checkpoint tests only. On the continuous prefix, Goomba 121 starts at
(5096, 6359, 7114). During 30000 neutral frames it never jumped or fell
with X above 5710. A direct approach while it turned at X 5745 crossed
the lower lip into freefall. Braking at X 6059 produced a hop back toward
the upper deck. The reference shows repeated hops near X 5743 and a drop
to Y 6236. The missing step is to induce an outward drop and intercept
it during rollout. The isolated Launch test already handles the final contact.

| Destination | Observed route and remaining setup |
| --- | --- |
| 17 | Time the falling Goomba and reverse direction across the gap |
| 18 | Bob-omb 131 pickup, throw, regrab and ground pound near Goomba 120 and Bob-omb 119 |
| 19 | Dive to ledge, slow climb and Chuckya 130 grab |
| 20 | Heavy throw and airborne Chuckya regrabs |
| 21 | Heave-Ho 129 launch and knockback recovery |
| 22 | Flying Bookends 118 and 128 |
| 23 | Monty Moles 117 and 127 with holes 114–116 and 126 |
| 24 | Swoops 107–109 and hidden Moneybag 106 |
| 25 | Board TTC moving bar 104 before bars 103 and 102 |

Existing Arc, contact and moving-surface tests cover individual transfers.
The observed route gave no evidence that a wallkick or a separate slope
policy was required for these transfers.
