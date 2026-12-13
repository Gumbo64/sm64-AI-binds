# ABC Trials 0xA from Ascent16 toward Ascent22

The continuous power-on climb reached **Ascent17 at frame 7925**. Frames count
consumed controller inputs. The first 7365 inputs match the Ascent16 export
byte for byte. No guide, reference inputs, save state or RAM edits were used
to generate this movie.

| First grounded arrival | Frame | X | Y | Z | Transfer |
| --- | ---: | ---: | ---: | ---: | --- |
| Ascent16 | 7365 | 6882.321 | 6079 | 6002.842 | Snufit 132 |
| Ascent17 | 7925 | 5486.233 | 6359 | 7042.307 | Goomba 121 outward drop |

## Outward drop

The gap runs from X 6044 to X 5744. Even the nearest point of the lower
deck is beyond the Goomba's 1000-unit home leash. At that distance the
Goomba cannot start a proximity chase. Running and braking changes the
dust RNG draws that precede the patrol's random turn.

The Launch policy locates the exposed edge from the upper floor triangles
and measures the patrol and run-up relative to that edge. It waits for
the patrol, brakes on the lower deck, then turns across the runway.
An outward-facing hop near its apex triggers a dive. A live decrease
in actor Y below the upper deck authorizes rollout. The policy uses no
input table, frame trigger, slot-specific branch or target seed.
The approach distances are tuned to this runway. Other patrol phases
may miss the hop.

In the export the Goomba hops at X 5744.27, Z 6929.70. At f7912 Mario
is descending at Y 6207 and the Goomba is at Y 6206. The rebound at
f7913 raises Mario to Y 6311. He crosses Y 6359 in the air at f7915,
peaks at Y 6409 on f7920 and lands ten frames after the crossing.
The Ascent17 lens includes both landing lines on the same upper deck.

## Verification

The Arc opening's archive cell 1 produced
`runs/abc_trials/astra_continuous_t17_0xa.m64` in the main Venturi workspace.
SHA-256 `2f700ca42ec46c776cbf53eb5e076bd5bd256c316aa895f70d71c998164ee998`.
`tools/abc_trials_export_verify.py` reported zero A presses and **7925/7925**
exact frames on WASM and fresh-EEPROM libmupen64plus, with zero differences
in float32 XYZ, action, RNG, global timer, yaw, level, stars or holding.
This verifies emulator parity. CLI `verify --rom us --expect-stars 0`
passed with the hack ROM and WASM mapped to the US slot in memory. The
retail CRC warning is expected for the unmodified hack header.

All three opening kinds reached the same landing. A repeat export from
the final test archive matched byte for byte. Autonomous Search used
`seed_boot()`, `--forbid-buttons A` and `--only-kinds Inverse::*,Pause::*`.
It reached Ascent16 on iteration 48 and Ascent17 on iteration 49
(zero-based, 7039 cells, 299 GA goals met). The test replayed the
earliest Ascent17 path from power-on and checked the falling Goomba,
rollout and grounded finish. The generation-zero policy alone stalled
in Search despite reaching the same Ascent16 state. The existing
`Budget::Policy` interface keeps the live controller active through
the wait for the patrol, for at most 900 inputs.

| Check | Result |
| --- | --- |
| `cargo test --locked -p obrrt-objectives -p venturi --lib` | 433 and 272 passed, 21 ignored overall |
| `cargo test --locked -p venturi --test abc_climb` | 11 passed with ROM, WASM and reference set, including the 16-value cap |
| `atlas_audit validate` | 189 lenses, six stages, zero errors and warnings |
| `atlas_audit tas` on 56607 Jongyon inputs | Zero root frames, 534 loops in 54172 controllable frames (0.99%), zero dead or flickering lenses across 182 non-Stage lenses |

The TAS audit exited 0 with `--max-root-frames 0 --max-loop-pct 1`.
Its separate zero-loop display prints `FAIL` for the nonzero count.

## Next transfer

The Jongyon reference was used for diagnostics and isolated tests only.
Bob-omb 131 starts the next transfer at (3461, 6359, 6836) in the new
movie. The reference takes a different line along the Z 6001 boundary.
It holds 131 through f5982, releases at f5983 without a normal throw
action, then dives and regrabs at f5991. Repeated transitions between
freefall and ground contact with the held bomb displace Mario backward.
He starts a ground pound at f6029 and lands at f6044 beyond the 1278-unit
gap. A later pickup of 119 and a bounce on 120 precede Ascent18.
The isolated Throw and Pound checks do not establish this continuous
transfer. Ascent18, Chuckya (19–20), Heave-Ho (21) and Bookends (22)
remain open from the new prefix.
