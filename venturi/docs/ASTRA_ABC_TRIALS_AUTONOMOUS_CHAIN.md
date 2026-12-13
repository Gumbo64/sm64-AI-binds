# ABC Trials 0×A continuous chain

The live `opening_from_power_on` regression reaches **Trial 7 at frame 917** on
`sm64_headless_abc_trials.wasm`. Each opening runs from boot in one game with
zero A presses, no reference inputs, no checkpoint reloads and no RAM edits.
Arc, InverseGoTo and SpeedBuild openings produced the same milestones.

| Trial | Frame after input | Y | Event |
|---|---:|---:|---|
| 1 | 73 | 225 | First landing |
| 2 | 109 | 381 | Second landing |
| 3 | 141 | 531 | Stair entry, then Y681 and Y831 at 174 and 185 |
| 4 | 201 | 980 | Upper strip, precision takeoff setup complete at 431 |
| 5 | 452 | 1186 | Pause-buffered dive clears the step |
| 6 | 796 | 2578 | Rising after the slide kick rebounds at Y2555 on frame 795 |
| 7 | 917 | 2809 | Grounded after the Skeeter stomp |
| 8 setup only | 1217 | 2809 | Goomba drawn over 1,000 units from home |

After Trial 4 the test chooses the highest-weight active Arc and executes its
first generated policy. It checks objective completion, the pause, kick,
rebound and stomp. It then selects the Goomba launch binding for a separate
approach check. This measures deterministic policy execution. The last
observed v7 search log at 765 seconds showed `Ascent05:301 Ascent06:-`.
Stage activation can precede landing. No new search or movie timing was measured.

## Handoffs

- **4 → 5.** The atlas separates the strip crossing from the precise edge
  approach. Coasting and backward corrections avoid climbing down. The
  existing pause buffer times the rollout at the lip.
- **5 → 6.** Wall contact redirects the rollout around the raised block.
  Projected coasting and lateral dives preserve ramp clearance. The upper
  turn aligns a dive and rollout with the crouch at the drop.
- **6 → 7.** Braking and reversing lateral steering at Skeeter contact
  convert the stomp into a landing. These geometry heuristics were tuned
  on axis-aligned approaches. Route coordinates live in the atlas.
- **7 → 8 remains open.** The added Goomba approach steers from the actor's
  home toward the exit and adjusts for velocity and Mario's invincibility.
  Contacts at 1099, 1155 and 1212 keep the actor nearby, but it turns home
  before the wall launch. The next missing transition is a stomp within
  reach of Y3038 while preserving access to the recovery hearts. Later
  checkpoint results do not establish continuous coverage.

## Pause atlas and verification

Six grid-free modulo-8 lenses cover the step, Skeeter, Snufit, bats and
numbered Ascent19 and Ascent30 regions. The actor bindings and numbered
regions occupy different locations. Narrowing StepTiming to a 46-unit radius
excludes the approach dwell that pushed loops to 1.07%. RemoteHolp covers
the Trial 58 carry at [5138, 27091, -177] with radius 400 and at most 12
variants. DiveRecover, GtPhase and HolpFreeze have base weights 3, 2 and 4.
The step raises the first two to 14 and 6. The carry raises HolpFreeze to 16.

- `atlas_audit validate` reported 0 errors and 0 warnings.
- `atlas_audit tas` on Jongyon's 56,607-input reference over 0..=56607
  visited 1,177 buckets. Root fallthrough was 0 frames. All 114 audited
  non-Stage lenses fired, with 0 dead and 0 flickering.
- 520 of 54,172 controllable frames looped (0.96%). The requested
  `--max-root-frames 0 --max-loop-pct 1` gate exited 0. The separate
  strict zero-loop summary prints `FAIL` for any nonzero count.
- Locked tests for obrrt-core, objective-scattershot, obrrt-objectives
  and venturi passed (954 passed, 16 ignored). The live ABC run passed
  all 8 abc_climb and 4 pause_tech tests with the ROM, WASM and reference
  configured for the checkpoint cases.
