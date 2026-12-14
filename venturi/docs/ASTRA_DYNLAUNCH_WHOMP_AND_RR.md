# Dynamic platform launches in US WF and RR

## WF King to Caged Island

Run from `venturi/`. The verified 17-star prefix ends at frame 20329 in WF Act 1 with WF mask `0x4f`. Its earlier WF:S1 visit supplies just the climb through the King dialog trigger. The guide stops before the old fight. The atlas disables plain star collection and targets the WF:S5 cylinder explicitly because Act 1 also contains WF:S6.

```bash
seed=/workspaces/sm64-combined/sm64-AI-binds/venturi/runs/ds_swarm/shared_notes/wf_thwomp_cage_seed_us.m64
python3 tools/venturi_cli.py run engine/atlases/wf_whomp_cage_us.json 10 \
  --rom us --no-gpu --threads 16 --seed "$seed" --out runs/wf_king_cage_us \
  --trial-from 20329 --trial-goal stars:18+WF:5 --expect-stars 18 \
  -- --guide-m64 "$seed" --guide-from 15920 --guide-to 16121 --max-save-mb 256
```

Use `--dry-run` before the bare `--` to check the command. After a run, use `python3 tools/venturi_cli.py diagnose runs/wf_king_cage_us`. Verify any export from frame 0 and check WF bit 5. The trial goal alone cannot establish that Mario rode the King.

## Evidence and limits

- **RR** — US full-120star-2026-U, frame 115711, slot 118. The live ROM waypoint forecast matched every position and velocity for 240 frames within 1 unit. For the static island at `[-997, 1690, -117]`, the solver rejected an obstructed sideflip and selected a jump-dive at +165, yaw 7019, 22 air frames. The optimized solver averaged about 27 µs over 100 calls on this fixture, excluding forecast construction. The sweep borrows the forecast and allocates no plans on the heap.
- **WF** — On the earlier visit in the same seed, the forecast matched the actual King position and mesh top throughout frames 16282–16325, including the 11 updates after a pound and all 32 rise steps. The rising edge peaks at Y 4466. For a modeled lure to X 1158.8, Z 168.1, yaw 15875, the direct plan at rise step 10 clears the X 2624, Y 4372 rim and reaches the star cylinder in 23 air frames at yaw 15879.
- **Scope** — These are minimum times within sampled launch edges and ballistic envelopes. The controller emits launch inputs for refinement. The B follow-up in the long-jump family does not guarantee a dive transition. Other moving surfaces use their current collision snapshot during flight. Generic linear and angular motion extrapolates live rates, and tilt assumes a fixed rider offset. Rebind after changes in contact, motion or randomness. No search, end-to-end star grab or timesave is claimed.
- **Atlas** — The focused US v135 WF:S5 audit over 20329–20554 had 0 root frames, 2 controllable loops in 224 frames (0.89%), 0 dead lenses and 0 flickers. This reference uses the existing route. Separate phase tests cover all nine values and silence after WF:S5.
