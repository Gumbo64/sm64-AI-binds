# Pause buffering in Venturi

## Measured timing

The ABC Trials WASM trace uses zero-based input indices in
`jongyon_iCantTurnBackTime61b_3rdEra_2.m64`. Input f133 advances the state
from frame 133 to 134. The trace covered f128–142, f440–458 and f31460–31555.

| Input | Buttons | Mode after | GT after | Effect |
|---|---|---|---|---|
| 133 | B + START | 2 | 135 | Freefall becomes dive slide |
| 134 | release | 2 | 136 | Menu opens, B and START rearm |
| 135 | START | 2 | 137 | Continue selected |
| 136 | release | 0 | 138 | Resume with slide position unchanged |
| 137 | B | 0 | 139 | Forward rollout on the next game tick |

The two START presses are two polls apart. **Entry runs a gameplay update.**
The three subsequent polls freeze gameplay, producing an odd GT shift. A
single frozen poll cannot be requested from normal play. At f443 B + START
steps off the edge into freefall, then B at f447 dives. The later f451–455
cycle reproduces the f133–137 slide and rollout.

Both US and JP declare signed `MarioState.invincTimer` at +0x26. The generated
WASM addresses are US 0xb0a036 and JP 0xa9ed76. `St.holding` already tests
`heldObj != NULL`. Both ports' mario.c hide Mario when the timer after
interaction processing is at least 3 and the pre-step GT is odd. With the
usual decrement, start a pulse at timer 4 or higher. An even update already
in progress cannot be hidden retroactively.

Trial 58 has 18 cycles starting at f31468, four polls apart. The last START
is f31538. Pickup occurs on the first pulse with GT 31469 before the step
and timer 24 afterwards. Mario stands still, already about 1,450 units from
HOLP. Z drops the object at f31516. The remaining recorded pauses continue
after release. The overlay finishes the open tail, then stops buffering.

## Overlays and directives

The `pause` movement technique registers the following objectives. Ordinary
button constraints still apply to the final controller input.

- `Pause::DiveRecover` uses `wrap_b_dive_recover(inner)` to initiate B + START
  and press B again on the first resumed slide tick. It strips A.
  `maybe_b_dive_recover` follows `OBRRT_PAUSE_BUF` and uses genome B in auto
  mode. With A forbidden, Inverse::GoTo and Inverse::Arc retain their original
  policies and add a buffered climb when B and START are available.
- `wrap_edge_reset(inner, mask)` buffers fresh A, B or Z edges and repeats
  selected buttons after the pause. Use `wrap_edge_reset_with_buttons` with
  a constraints mask to exclude forbidden or held buttons before triggering.
- `Pause::GtPhase` uses `wrap_gt_pause(inner, gt_mod, target_rem)` once per
  rollout. An active PauseGtLens offers each other residue. The overlay waits
  until GT + 2 will match before dismissing the menu. Already aligned costs
  zero polls. Otherwise the minimum total is four polls including entry.
  Use a stationary entry for fixed XYZ. Moving Mario and objects can advance
  on entry.
- `Pause::HolpFreeze` uses `wrap_holp_freeze(inner)` on odd updates while
  carrying or picking up. The odd-length frozen tail keeps subsequent updates
  odd. Inner steering and release inputs remain live. The objective rewards
  increasing separation, accepts a 200-unit gain or a remote release at least
  200 units away, and rejects changed HOLP.

## Atlas examples

Add these objects to the appropriate Stage's `children` array. Adapt each
sphere to the local mechanic. Both inherit the Stage grid.

```json
[
  {
    "kind": "PauseGtLens",
    "name": "HazardTiming",
    "params": {"level": 9, "area": 1, "center": [-7801, 980, 1179], "radius": 150, "gt_mod": 8}
  },
  {
    "kind": "HolpFreezeLens",
    "name": "RemoteCarry",
    "params": {"level": 9, "area": 1, "center": [5138, 27091, -177], "radius": 400}
  }
]
```

Area is optional. PauseGtLens emits only GT modulo 2–16. HolpFreezeLens
allows omitting both center and radius. It is silent without a held object
or positive timer. The three active holding/flashing combinations times
four horizontal distance tiers (thresholds 80, 250 and 600) yield at most
12 values. The validator rejects grids and sectors even with spatial opt-in.

## Regression evidence

Run `cargo test --locked -p venturi --test pause_tech` with
`VENTURI_WASM_OVERRIDE` pointing to the ABC Trials WASM. The ROM and movie
default to siblings of the module. Override with `ABC_TRIALS_ROM` and
`ABC_TRIALS_REFERENCE`. Without the WASM variable the live cases skip.

- Input-only tests measured 12.05 versus 23.37 units before the second B,
  with no A. All eight GT residues preserved XYZ from idle at f443.
- Starting at f16794, Mario walked 78.61 units and crossed the 80-unit tier.
  At f31468 a steering branch walked 91.69 units. A separate replay removed
  the recorded STARTs and regenerated every pulse through remote release.
- **Diagnostic only.** A separate WASM instance extended the f16794 timer
  from 12 to 27. Mario walked 269.61 units with unchanged HOLP and crossed
  both 80 and 250. This establishes long-window behavior. A 200-unit walk
  with the original timer remains unverified. No movie is exported.
