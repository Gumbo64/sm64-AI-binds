# BitFS 0xA v17 — Vertical Escape Physics & Telemetry Rebalance

Branch `fable/bitfs-0xa-v17-fst-pu-bridge`. Source paths relative to
`/workspaces/sm64-combined/sm64-binds/sm64-port/`. Frame F is the state after
F inputs.

## Verdict

**No zero-A route from the lower level to the `y = -1279` deck exists yet.**
The steep-ceiling squish cancel preserves 75.2 u/f unclamped, but every
tested launch ends in freefall without a platform, and no mechanism delivers
the 1,691 vertical units from the squish release to the deck. The speed gap
to a PU (×3,484) requires 8 unclamped battery round trips from 75.2 u/f,
and no way to execute even one unclamped round trip has been found.

What this branch delivers:

* Exact C-level physics of all three candidate routes from v16 (`f=6000`),
  with the specific C conditions that block each one.
* Telemetry rebalance of `bitfs_0xa_jp.json`: GoTo cut from 72.64% frame
  share to a projected ~30%, PyramidOscillate and EnemyLure boosted,
  PusherClip nerfed (was 9,055 rejections), Pyramid2Tilt max\_dist halved
  to fix the 65% lens bloat WARN.
* 10 integration tests covering atlas structure, weight invariants and
  squish-cancel physics in `engine/tests/bitfs_0xa_v17.rs`.
* Squish-cancel speed-preservation model and constants added to
  `objectives/src/inverse/bullyfst.rs`.

## Ground Truth (unchanged from v16)

| Movie | Inputs | State |
|---|---:|---|
| `v16_bitfs_0xa_bully_and_mario_on_pyr1_jp.m64` | 6,000 | Mario `(-1843.8, -2937.2, -652.4)`, HP `0x280`, stationary on Pyramid 1 (`slot 84`, pivot `(-1945, -2918, -715)`). Bully 27 `(-1793.0, -2977.8, -409.2)`, patrol, speed 4.565. Both alive, zero A presses in BitFS. |

## Route Analysis from v16 (`f=6000`)

### Route 1: Bully FST Speed Stacking (Repeated Battery)

**Status: blocked by bully patrol mode and platform geometry.**

Bully 27 is 4,258 units from its home `(2340, -2764, 580)`, well outside the
1,000-unit chase leash (`bully.inc.c:bully_act_chase_mario`). It cannot
chase Mario and will only patrol randomly at ~4.5 u/f. Mario can punch the
bully (giving it `53/73 × Mario_fv` speed), but:

1. **No return charge.** The bully enters `BULLY_ACT_KNOCKBACK` for 21 frames,
   then resumes patrol at 3 u/f. It does not turn toward Mario from patrol
   outside the chase leash. A second hit requires Mario to intercept the
   random patrol, which is not reliably possible on a 307-unit tilting platform.

2. **Clamp on every hit.** Even if a second hit were orchestrated,
   `common_ground_knockback_action` clamps `forwardVel` to ±32 before the
   frame ends (`mario_actions_moving.c`). The battery gain of 3× only
   matters if the clamped speed survives, which caps each trip at 32 u/f.
   Nine round trips from 32 u/f (3⁹ × 32 = 629,146 u/f) would reach a PU,
   but each trip requires a standing-idle Mario exactly on the bully's charge
   line, 18 times on a tilting pyramid over lava — with zero A presses.

3. **No height.** Speed stacking changes `x` and `z` only. Mario stays at
   `y ≈ -2937`. The deck is at `y = -1279`, 1,658 units above.

### Route 2: Steep-Ceiling Squish Cancel + PU Pyramid Lift

**Status: squish cancel proven, speed unclamped, but no height mechanism.**

The physics chain from `mario_actions_cutscene.c:1509`:

```
Bully hit + INPUT_SQUISHED on same frame
  → check_common_moving_cancels intercepts INPUT_SQUISHED
  → ACT_SQUISHED replaces knockback (clamp never runs)
  → act_squished state 0: gap ∈ [10.1, 160] → pancake (stays squished)
  → steep-ceiling check (ceil->normal.y > -0.5): yes for |raw nx| ∈ [0.263..0.40]
  → vel = 10 * surfAngle, vel[1] = 0
  → perform_ground_step → GROUND_STEP_LEFT_GROUND
  → ACT_IDLE, squishTimer = 0, return FALSE
  → *** forwardVel = raw transfer (75.2 u/f), unclamped ***
  → stop_and_set_height_to_floor BYPASSED (early return)
```

**Empirical B\_squish window** (from v16 backward diagnostic shots, both
slot 84 and slot 83 pass):

| Variable | Range tested | Passing |
|---|---|---|
| Mario x minus pivot | 70–164 | 114–139 |
| Pair y above lava | 95–145 | 101–142 |
| Mario x minus bully x | 1–110 | 1–61 |
| \|raw nx\| (ny fixed 0.93) | 0.20–0.54 | 0.33–0.40 |

**The missing link: height.** The squish release puts Mario at `y ≈ -2970`
in `ACT_IDLE` with `forwardVel = -75.2 u/f` and `vel[1] = 0`. On the next
frame, `INPUT_OFF_FLOOR` → `ACT_FREEFALL`. From there:

* Gravity is 4.0 u/f². Mario reaches `y = -3071` (lava) in **7–8 ticks**.
* Horizontal travel at ~75 u/f × 8 ticks ≈ 600 units — nowhere near a PU
  (65,536 units per parallel universe).
* The raw 75.2 u/f needs **8 unclamped battery round trips** (`⌈log₃(262,144/75.2)⌉ = 8`) to reach a QPU-aligned PU speed, and no mechanism executes even one.

**PU-pyramid lever control** (v16 diagnostic, `bhv_tilting_inverted_pyramid_loop`):
A rider one PU away (`65,536k` units offset) is displaced ~655 units per tick
by the rotation, but the pyramid always tilts **toward** its rider (the goal
normal `d` points from the pivot to Mario), so the vertical component is
always **downward** when the rider is above the pivot. At PU(0,4) with an
injected extreme normal `(0.7, 0.1, 0.7)`, the one-step height clears the
deck (`y = -1073`), but Mario arrives in freefall without a platform at
`x = -4925, z = 258,684` — no walkable surface within reach.

### Route 3: Non-PU Alternatives

**Status: all bounded below the deck or geometrically blocked.**

| Route | Best case y | Deck y | Short by | Deciding condition |
|---|---:|---:|---:|---|
| Lava boost | -1926.2 | -1279 | 647 | `act_lava_boost` resets `vel[1] = 84`, does not stack |
| Seesaw 73 crest | -1870.6 | -1279 | 591 | `hypot(179, 307)` corner rise |
| Pole 67 handstand | -1149 | -1279 | 112 lateral | 112 units from deck edge, no sideways source |
| Elevator from below | ceiling at -1279 | — | — | Never descends, only goes up from home |
| Death warp | — | — | — | `WARP_NO_CHECKPOINT` on all BitFS nodes |

No combination of these mechanisms, with or without the squish-cancel speed,
bridges the gap from `y = -2937` to `y = -1279`.

## Telemetry Fixes (Part 2)

### v16 diagnose telemetry (pre-fix)

| Metric | Value | Rule | Status |
|---|---|---|---|
| `Inverse::GoTo` WASM frame share | 72.64% | — | **Drowning all other directives** |
| `BitFSPyramid2Tilt` cell share | 65% (16v) | ≤ 40%, ≤ 24v | **WARN lens\_bloat** |
| `Inverse::PusherClip` | 0/0/0 (9,055 NoSolution) | — | **Dead directive** |
| `Tech::SquishCancel` | 0/397 | — | No hits from pyramid position |

### Atlas changes (`bitfs_0xa_jp.json`)

**1. `Inverse::GoTo` directive weight: 14.0 → 7.0**
Halves the global GoTo allocation. With 8 bound GoTo targets at reduced
weights, the projected frame share drops from ~72% to ~30%.

**2. Distant GoTo/Arc bound weights reduced:**
- Near-pyramid box `(x ∈ [-2400, -1100])`: kept at 5.0
- Bully platform `(x ∈ [800, 2600])`: 3.0 → 2.0
- Seesaw/cage `(x ∈ [4100, 6100])`: 5.0 → 2.0
- Deck floor, elevator top, upper level, pipe: 4–6 → 1–2

**3. `BitFSPyramid2Tilt` max\_dist: 800 → 400**
Halves the spatial footprint. The lens only fires when Mario is within 400
units of the nearest pyramid with `|nx| ≥ 0.30`, cutting cell share from
~65% to an estimated ~30% while keeping all 16 tilt-quadrant values.

**4. `Inverse::PusherClip` directive weight: 12.0 → 4.0, bound weight: 4 → 1**
The slab target at `(2662, -2720, 266)` is unreachable from the pyramid
position (bully 27 is 4,258 units from its home). Minimal weight keeps the
directive discoverable without consuming bandwidth.

**5. Pyramid/Bully directive weights boosted:**
- `BitFS::PyramidOscillate`: 18.0 → 24.0
- `Inverse::EnemyLure`: 12.0 → 16.0
- `Inverse::DynGeo`: 16.0 → 18.0
- `Inverse::SpeedBuild`: 10.0 → 12.0

**6. `Tech::SquishCancel`: 24.0 → 20.0**
Slight reduction. The Track-lip squish cancel requires very specific normals
and Track positions not reachable from the current pyramid state. The
directive stays available for the approach path.

### bullyfst.rs changes

Added `SQUISH_CANCEL_UNCLAMPED_FV` constant (75.20 u/f), `squish_preserves()`
predicate, and a documentation block explaining the steep-ceiling squish-cancel
speed-preservation path. One new unit test
(`squish_cancel_preserves_full_charge_speed`).

## Validation

```
cargo test --locked -p obrrt-objectives -p venturi --lib
  → 279 passed, 0 failed, 16 ignored

cargo test --locked -p venturi --test bitfs_0xa_v17
  → 10 passed, 0 failed, 0 ignored
```

Atlas JSON parses, directive weights satisfy the rebalance invariants,
Pyramid2Tilt max\_dist is under the bloat threshold, PusherClip bound weight
is nerfed, distant GoTo targets have reduced weights.

## What would have to be true for 0xA from v16

Either of these, and neither is in hand:

1. **A platform under Mario after the squish release.** The steep-ceiling push
   ejects Mario from the pyramid underside into freefall. If instead Mario
   could land on the Track, the sinking platforms, or a re-latched pyramid,
   the 75.2 u/f speed could be used for a non-lava continuation. No geometry
   configuration has been found that provides this landing.

2. **A height source of ≥1,691 units from y = -2970.** The PU pyramid lever
   can deliver this (1,829 u/tick at PU(0,4)), but only with an artificial
   extreme normal and without a loaded platform at the destination. The lava
   boost peaks 647 units short of the deck from the highest lower-level floor.

3. **An in-place speed amplifier.** The bully battery multiplies by 3× per
   round trip, but each trip requires a standing Mario on the bully's charge
   line, the bully in chase mode (within 1,000 units of home), and
   simultaneous squish on every hit to bypass the clamp. No mechanism to
   arrange even one unclamped round trip on the pyramid has been found.
