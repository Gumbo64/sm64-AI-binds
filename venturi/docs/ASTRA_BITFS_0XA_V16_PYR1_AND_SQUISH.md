# BitFS 0xA v16 • Track 85 to Pyramid 1

**Both riders reached slot 84 alive on JP from power-on.** The steep underside released Mario with excess horizontal speed in isolated diagnostics. The link from release to a loaded PU platform remains open. No upper-deck route or timesave is claimed.

## Recordings

Both files are in `runs/ds_swarm/shared_notes/` in this worktree and the shared Venturi workspace. They are excluded from git. Frame F means after F inputs. Both preserve every input of the 4,726-input v15 shelf movie. Their first differing input is index 5815. Each passed `python3 tools/venturi_cli.py verify FILE --rom jp --expect-stars 0` from frame 0, with zero RAM edits. Independently, the high bit of the first controller byte was clear on every input from index 2960 through EOF in each file. The zero-A claim starts at BitFS entry.

| Movie | Inputs | SHA-256 |
|---|---:|---|
| `v16_bitfs_0xa_bully_on_pyr1_jp.m64` | 5954 | `3cea323f99445b5a28734ee26500a6a617a2f3641a36784a36ca4ae64b14b015` |
| `v16_bitfs_0xa_bully_and_mario_on_pyr1_jp.m64` | 6000 | `6390e28477ed13bba815e2b7869c15e052ae74986327e4bc6cb7a65e1b47d121` |

The first line uses a straight rollout. Bully 27 first touches at f5946 and ends at (-1832.77, -2918, -588.04), action 2. Mario is walking on descending Track 85 at (-1789.51, -3030, 11.50), HP 0x280. Continuing straight loses Mario. Use the joint line for further work.

### Joint route

The slot numbers resolve a naming conflict. Pyramid 1 here is slot 84 at (-1945, -2918, -715), named PYRAMID2_PIVOT in the older model. Pyramid 2 is slot 83 at x = -2866.

| Frame | Observation |
|---:|---|
| 5593 | After 867 neutral inputs the track moves east through x = -2713.74. The extra cycle gives time to redirect the patrol. |
| 5753 | Three walking bumps leave Mario near (-221, -2866, 88) and Bully 27 near (-146, -2866, 89). Loop south onto the ramp. |
| 5805–5832 | Graze with a westward dive, B-roll at f5816 with stick (20, -125). East reversal at f5819. Both on Track 85 by f5832, Mario x ≈ -439, bully x ≈ -772. |
| 5842–5899 | Slide kick hits in the air and again on the slide. At track x = -1406.84 the bully is at (-1367.56, -2867, -138.58). |
| 5908–5926 | Punch diagonally with (-85, -94), connecting at f5912. Bully lands at (-1645.545, -2918, -410.049), just 7.55 and 2.05 units inside the southeast corner. The track has already sunk to -2894 at x = -1671.59. |
| 5934–5958 | Z then B takes Mario past the bully on the west. Brake against the bounce. First contact at f5948 near (-1837.54, -2918, -413.5), back down at f5958. |
| 5996–6000 | First objective completion at f5996. At f6000 Mario is panting at (-1843.829, -2937.226, -652.417), HP 0x280, speed 0, yaw -32405. Bully 27 patrols at (-1792.956, -2977.769, -409.164), action 0, speed 4.565. Both survived another 45 neutral ticks in a continuation check. |

The atlas Throw binding uses three physical cues from track position and direction. The fixed policy is calibrated to the v15 patrol and camera yaw -0x4000. It has no general recovery from a mistimed bump. Completion requires Mario stationary on slot 84 and the patrolling bully within 2 units of the modeled tilted top. The live regression reconstructs the joint pads from v15 and compares them to the export. This was manual JP WASM input work followed by directive replay. No search was launched.

## Backward shots • diagnostic RAM edits only

Each trial restores the full joint f6000 JP state. The real platform normal is (0.196848, 0.972843, 0.121766), rider latch 1. No altered state was exported. Placement under the face is synthetic. The game computes the surfaces, bully collision, input bits and action transitions.

For either pivot X place Mario at (X + 125, -2970, -715), walking 0x04000440, forwardVel 0, yaw -32405. Clear his platform pointer. Place patrolling Bully 27 at (X + 75, -2970, -715), yaw 16384, velocity (18.2, 0, 0), forwardVel 18.2. Set raw normal (-0.36, 0.93, 0). After relaxation to (-0.35, 0.94, 0), about 20.42°, the loaded ceiling normal is (0.909101, -0.416575, 0). The floor is lava at -3071, ceiling -2952.21, clearance 118.79.

One neutral tick produces input 0x64 including INPUT_SQUISHED, previous action 0x20339 and current idle 0x0c400201. Mario moves to (X + 192.5, -2970, -715), yaw -16384, velocity (10, 0, 0), forwardVel -75.203766. Next tick is freefall at -72.85377 with no platform. Both shots peak at -2970 before lava contact at +8. Slot 83 sends Mario toward 84 but he reaches (-2198.77, -3071, -715) underneath it. Both reach HP 0xff by +15. Even the subsequent slot 84 lava bounce peaks at only -1926.20 at +35 with HP 0xff.

### Empirical B_squish

Success here requires the squish bit, immediate release to idle from squished and absolute forwardVel above 32. These are independent inclusive slices with other fields fixed. They do not establish a joint reachable box or a successful lift.

| Variable | Sweep | Passing samples |
|---|---|---|
| Mario x minus pivot, bully follows | 70–164 by 1 | 114–139 |
| Pair y above lava | 95–145 by 1 | 101–142 |
| Mario x minus bully x | 1–110 by 1 | 1–61 |
| Magnitude of negative raw normal x, y fixed at 0.93 | 0.20–0.54 by 0.01 | 0.33–0.40 |

Both slots pass those regression slices. At x offset 160, raw 0.262 gives ny = -0.500584 and 0.263 gives -0.498860. Both trigger squish. Only the second releases. On slot 84 the passing x range shifts from 148–172 at 0.27 to 114–139 at 0.36 and 81–110 at 0.45.

Additional slot 84 probes passed for shared z -926 through -503 (tested -1000 through -430), bully y offset -113 through +160 (tested -130 through +170), all 16 yaw samples spaced 4096 apart and scalar forwardVel -48 through 48 by 1. Changing the scalar alone leaves the velocity vector unchanged. Bully speeds 8, 10, 18.2, 32 and 46.47 passed, 0 and 4 failed. Panting, walking and freefall passed, slide kick failed.

### PU and lift controls

Rotating the shot south gives normal (0, -0.416575, 0.909101). The test supplies **artificial bully speed** (65536k + 2.35) × 53 / 219 for PU (0,k). At k = 1, 2, 3 Mario stops at z = -522.5. At k = 4 he reaches z = 261621.53 in freefall at y = -2970. Neither pyramid provides the platform contact needed for a vertical carry.

A separate control preserves the original f6000 slot 84 pointer and latch, adds 65536k to rider and object z, and leaves graphics position unchanged. With the original normal or (-0.35, 0.94, 0), y remains -2937.226. With extreme injected normal (0.7, 0.1, 0.7) and matching old matrix, the one-step heights for k = 1 through 4 are -2473.144, -2006.471, -1539.798 and -1073.124. Only k = 4 clears -1279. It ends at x = -4924.95, z = 258684.47, in freefall without a platform. This isolates the vertical lever. No tested launch connects it to a walkable ramp, elevator 75 or the deck. The missing condition is arrival with a loaded platform and usable rider transform.

## Validation and scope

The atlas now focuses on this lower route. BullyTrackEscort uses four action groups plus fallback within the near-bully region, with no spatial grid. The directive checks slot 27. The atlas replaces the flickering track transfer lens, localizes busy handling and drops inactive save menu, squish-only, pole, seesaw, mid-platform and pipe lenses. The squish directives remain. Future upper-route work may need those distinctions restored. The configured tilt and pause lenses top out at 16 values. Search-time cell shares were not measured.

JP atlas validation passed with zero errors and warnings. Default post-menu TAS audit with `--max-loop-pct 1 --max-root-frames 0 --json` returned pass=true for both, zero root frames and zero dead or flickering lenses among 13 non-Stage entries. Joint had 22/4063 controllable loops (0.54%), bully-only 23/4017 (0.57%). The text renderer labels nonzero loops FAIL even when the configured JSON gate passes.

- `cargo test --locked -p obrrt-objectives -p venturi --lib` passed 434 + 277 tests, 6 + 16 ignored.
- `cargo test --locked -p venturi --test bitfs_0xa_upper` passed 11 tests, 2 ignored. The v16 live checks ran with the shared JP ROM and movies. Missing fixtures cause early returns on other machines.
