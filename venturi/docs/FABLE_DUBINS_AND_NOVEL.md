# Dubins shell sweep (v136) and the last JP saves

Branch `fable/dubins-shell-and-novel-strats`. Two deliverables:

1. `Coins::ShellMeadowSweep` gets a speed axis built on the game's exact shell
   kinematics. No search was run (this worktree may not launch `atlas_search`),
   so there is **no timesave to report** for it; there is a unit-tested rule and
   one diagnostic rollout on the real game.
2. `vi_save_skip.py` now removes **67/67** avoidable JP saves instead of 64/67:
   JP 120★ **268,096 VIs** on deterministic mupen, Frame-0 verified, 0 input
   frames added. That is −692 against the unedited movie and −46 against the
   published 268,142.

## 1. Shell sweep

### What the traces show

I replayed both movies frame by frame (`sl_pop_cadence_diff.py` plus a
collision probe) before designing anything. Three findings change the picture
in the brief.

**The two runs do not differ in speed for the first 75 frames.** The `k=42`
movie replays the WR's own inputs there, 22 frames earlier. Both ride at
2 → 15 u/f on the ground and 9 → 11 u/f in the air. `k=42` only reaches
35 → 50 u/f after frame 101,691, when 12 bags are left; its two long gaps
(+20f at burst 23, +7f at burst 18) are in that tail.

**Stick magnitude and a backward stick cannot produce the WR's 14 u/f.**
From `update_shell_speed` and `update_air_without_turn`:

| | Ground (`ACT_RIDING_SHELL_GROUND`) | Air (shell jump / fall) |
|---|---|---|
| Turn | `0x800` a frame towards the stick, at any speed and magnitude | none |
| Speed target | `clamp(stickMag² / 64, 24, 64)` | none |
| Below target | `v += 1.1 − v / 58` | stick adds `1.5 · cos(Δyaw) · mag` |
| Above target | `v −= 1`, only where `floor.normal.y ≥ 0.95` | drag 0.35 towards 0, another 1 above 32 |
| Slowest | **24** (`R_min` 122u); below 24 it always accelerates | no floor (−1.85 a frame with a full back stick) |
| Sideways | none | strafe `10 · sin(Δyaw) · mag` a frame |

So on the ground a small stick brakes at 1 a frame down to 24 and keeps the
full turn rate, and a backward stick is only a U-turn. The WR gets under 24 by
**braking in the air**: it arrives in a shell jump with the stick 160° off its
facing (10.9 → 2.1 u/f in five frames) and lands on the stack at 2 u/f.

**The bags are a moving stack, and contact is 157u wide.** The 29 duplicated
bags sit in a few stacks at identical positions. A bag is hit when the hitbox
cylinders overlap (Mario 37 + bag 120 = 157u horizontally, and vertically).
Mario interacts with one bag a frame and a dying bag keeps its slot for two
more, which gives the 3-frame burst cadence both runs show. The stack hops
about 250u high and travels about 12 u/f while it does. The WR holds a jump to
rise with it and flies at 9 → 11 u/f to stay with it.

That gives three speeds, all from `R_min = v / 0.19635`:

| Speed | Meaning |
|---|---|
| ≤ 15.4 u/f | A full turn back through a stack stays inside its 157u disc (`2 · R_min ≤ 157`). Air brake only. The WR's first 50 frames. |
| ≤ 30.8 u/f | A turn circle still fits in the disc, if centred on the stack. |
| above | The shell crosses the stack once and loops back: at 50 u/f the loop is 509u wide and in contact 8 frames of each 32-frame lap or fewer. This is `k=42`'s tail. |

### What changed

`objectives/src/extra/collectibles/shell_kin.rs` (new) holds the kinematics:
the stick dead zone, target speed, ground and air speed steps, `R_min`, the
exact turning-circle hole test with a contact radius, and stick conversions.

`Coins::ShellMeadowSweep`'s overlay reads the **genome's raw stick magnitude**
as the axis, so the GA explores it with its existing mutations and no engine
change:

| Raw magnitude | Band | Overlay |
|---|---|---|
| ≥ 96 | `Auto` | applies the rule below |
| 72 – 96 | `Full` | never touched; the game already reads it as full throttle |
| < 72 | explicit | played as it is |

Every rewritten stick lands under 96, so replaying played pads through the
overlay changes nothing. Rewritten frames are marked as key frames.

The rule for `Auto` sticks, while bags are still wanted (`coins + live < 105`):

- **Ground brake-turn.** Cut the magnitude, keep the direction. Applied from
  the latest braking point before a stack too big for one pass
  (`n · 2.7` frames of contact needed against `314 / v` available), and for
  any bag inside a turning circle's hole above 30.8 u/f.
- **Hop.** Inside the disc of a stack of five or more, above 15.4 u/f, press A
  on a rising edge: the ground cannot slow further, the air can.
- **Air station-keeping.** In a shell jump near a stack, the forward part of
  the stick drives speed to the stack's own speed plus the gap over 8 frames,
  and the side part strafes onto it. The stack's step comes from the previous
  frame of the rollout.
- **Jump hold.** Hold A through the ascent while the stack in contact is still
  above the middle of Mario's hitbox.

`densest_inner`'s ad-hoc "inside the turn circle" test is replaced by the exact
hole test with the pickup radius (157u bags, 137u coins).

No lens, atlas or directive weight changed: zero lens bloat by construction.

### Evidence

- `cargo test -p obrrt-objectives`: **338 passed**. New: 5 kinematics tests
  whose speed vectors are read from the real game, and 5 `v136_*` directive
  tests (ground rule, bands and replay idempotence, hop trigger, air
  station-keeping and jump hold, loop geometry).
- `cargo test --release -p venturi --no-fail-fast`: 245 passed, **1 failed**,
  12 ignored. The failure is `memstats::heap_accounts_a_live_allocation_and_trim_is_safe`,
  in a file this branch does not touch; it fails the same way on an untouched
  export of the base commit `a684ccc`. Not fixed here.
- `live_wasm_sl_shell_brake_axis_matches_the_game` (engine, `#[ignore]`, US
  ROM): from the shared `k=42` seed, one reactive rollout of the steering
  controller through the overlay, 150 frames, no search.

| Rollout | Bursts | Coins | Model error |
|---|---|---|---|
| Overlay as shipped | **25** | 40 | 0.000 u/f over 30 flat ground frames |
| Same, every stick in the `Full` band (axis vetoed) | 16 | 32 | 0.000 over 24 |
| WR, for scale | 27 in 72 frames | | |

The model error is the point of the test: `ground_step` is the game's update.
The burst counts are one pair of rollouts from one seed. They show the axis
helps a searchless controller and nothing more; the WR is still twice as fast.

A first version braked the air speed to a fixed dwell speed and scored 15
bursts: the trace showed the shell stopping while the stack hopped away. That
is why the air rule tracks the stack's velocity.

### Not done

- No `atlas_search` run, so the effect on the real SL:100c search is unmeasured.
  Next: a 10-minute bounded run from `seed_k42_30bags_101628.m64` on
  `star120_us.json`, then `diagnose`.
- The jump hold compares current heights. In the rollout it still releases
  about 50u short of the stack's apex (frames 22 → 27 lose contact). Using the
  bags' vertical speed would fix that.
- Slopes: the ground model ignores `apply_slope_accel`, and the rule does not
  brake where `normal.y < 0.95`.

## 2. The last three JP saves

### Cause

All three were `DIALOG_014` prompts: two Toad stars and the BitS red-coin star.
`handle_menu_scrolling` moves the cursor only on an edge against a latch,
`gMenuHoldKeyIndex`, and the latch survives between menus. v135's menu edit put
its second "down" on the menu's closing frame, which leaves the latch at 2.
The act selector normally clears it. These three prompts are each reached from
a course exit with no act selector in between (the castle, a Bowser stage).
An A-mashed prompt has exactly one scrollable frame, and "right" is also
index 2: `(2 ^ 2) & 2 = 0`, no edge, the cursor stays on Yes.

For BitS the latch was not left by our edit but by the movie's own
"Continue, Don't Save" at f126,315 → 126,323, which also ends with "down" on
the closing frame.

### Fix (`tools/vi_save_skip.py`)

- Menu patterns that finish both edges before the closing frame and release
  the stick on it are tried first. This alone fixed both Toad stars.
- `replay` records the latch each prompt meets (`stale_hold`,
  `stale_hold_from`). A failed prompt blames the menu edit that left it, and
  the failure message names the frame.
- New `menu_latch` pseudo-target: when the latch comes from a menu that is not
  one of our edits, that menu is re-entered with the same choice and a released
  stick. This fixed BitS.
- `self-test` replays `handle_menu_scrolling` over every pattern, including the
  v135 failure and the movie's own BitS menu.

### Result

Base `jp_v115_cf4_120star_129176_VERIFIED_WR.m64`, one command:

```bash
python tools/vi_save_skip.py apply --rom jp --score \
  --m64 runs/ds_swarm/shared_notes/jp_v115_cf4_120star_129176_VERIFIED_WR.m64 \
  --out runs/fable_dubins/jp_saveskip67.m64 --json runs/fable_dubins/jp_saveskip67.json
```

| | Published (v135) | This branch |
|---|---|---|
| Avoidable saves removed | 64 / 67 | **67 / 67** (+1 latch release) |
| Stick frames rewritten | 113 | 124 |
| Buttons changed / frames added | 0 / 0 | 0 / 0 |
| VIs (deterministic mupen) | 268,142 | **268,096** |
| vs unedited 268,788 | −646 | **−692** |

- Frame-0 verify: `RESULT PASS`, 120 stars `first_hit@127,873`, Grand Star
  `first_hit@129,176` (unchanged: this is a VI result, not an input-frame one).
- WASM gameplay bit-exact on every frame outside the edit windows; end state
  identical (`rng 64763`, `gt 129177`).
- `"deterministic": true`, `gt_alignment_ok: true`, base and result traced in
  one pool.
- The three new saves, exact per frame: V068:THI f92,610 `11 → 2`,
  V086:RR f113,109 `11 → 2`, V099:BitS f127,982 `12 → 2` = **−28 VIs**.
- A re-scan of the output finds 0 avoidable saves; 3 structural remain (two
  Save & Quit warps, one forced cutscene save).
- US: both published movies already scan as 0 avoidable. No US change.

Against the published movie, traced together in one pool
(`deterministic: true`, `gt_alignment_ok: true`): 268,142 → 268,096, and the
only frames whose cost differs are the three saves.

| Frame | Visit | Published | This branch | Δ |
|---|---|---|---|---|
| f92,610 | V068:THI | 17 | 2 | −15 |
| f113,109 | V086:RR | 17 | 2 | −15 |
| f127,982 | V099:BitS | 18 | 2 | −16 |
| | | | | **−46** |

They cost 17 – 18 in the published movie, not the 11 – 12 of the unedited one,
which is why the gain over published (−46) is larger than the same three
frames' gain over the unedited movie (−28).

Per-visit deltas against the unedited movie (58 visits, sum −692):

| Δ VIs | Visits |
|---|---|
| −33 | V086:RR |
| −25 | V037:HMC, V056:JRB, V093:TTC |
| −24 | V048:LLL, V078:SL |
| −20 | V068:THI |
| −19 | V027:BBH |
| −16 | V002:CCM |
| −15 | V014:WF, V019:BoB, V024:BBH, V050:SSL, V064:TTM, V070:THI, V082:WDW |
| −11 | V036:HMC |
| −10 | V008:BitDW, V035:BitFS, V038:HMC, V062:TTM, V065:TTM, V087:RR, V099:BitS |
| −9 | V004–V006:CCM, V016:WF, V020–V022:BoB, V043:LLL, V051–V052:SSL, V059–V060:JRB, V061:SA, V066–V067:TTM, V069:THI, V072–V073:THI, V074–V077:SL, V079:SL, V083–V085:WDW, V088–V091:RR, V092:TTC, V098:WMotR |
| −8 | V029:DDD |
| +1 | V030:DDD |

Fourteen frames that are not removed saves also change cost. The two that
matter are the structural Save & Quit saves at f39,090 and f54,635, each
`11 → 17` (+6). I did not trace the cause; the likely one is that the main-menu
block, which an earlier save used to flush, is now written there. The other
twelve are ±1 shifts that net +2. So the 67 removed saves are worth −706 and
the movie nets −692.

The movie is `runs/fable_dubins/jp_saveskip67.m64` in this worktree
(`sha256 10b47b1f…`, ignored by git). The command above produced it. It has
not been published or ingested into the DAG: both write to the main workspace,
which this branch was told not to touch.

## Build note

`cargo` in this `/tmp` worktree does not see the main workspace's
`[patch.crates-io] sm64-binds` path override, so the Rust tests here ran
against `sm64-binds 2.4.0` from crates.io. `Cargo.lock` picked up a registry
source for it; that change is deliberately not committed. The Python tools use
the shared venv and are unaffected.
