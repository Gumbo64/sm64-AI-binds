# BitFS 0xA JP — Pyramid 2 lift and Bully 27 escort

**Power-on result.** Bully 27 went from home x = 2340 to **x = 1696.0895** alive and resumed chasing on sinking platform 81. The movie ends in L19A1. Pyramid 2, the upper deck and L33A1 remain unproven destinations for this escort.

**Diagnostic result.** Two-axis tilt can lift Mario. In the largest of five injected examples he gained **1829.3008 units** in one tick. The platform pointer cleared in that tick. No power-on PU setup or sustained lift was demonstrated.

## Power-on recording

`/workspaces/sm64-combined/sm64-AI-binds/venturi/runs/bitfs_0xa/v12_bully_escort_west_jp.m64`

SHA-256 `214228f1f63c01ac0380d38504a58dbd8009be098397a8a921d62a359ee36fc8`

Frame F follows F inputs. `live_escort` plays the first 3867 inputs of v9, then the atlas policy supplies 102 inputs. It checks object identity and survival, and samples the live dynamic floor triangles. Zero RAM edits. Zero inputs holding A from index 2960 through the end.

| F | Slot 27 (x, y, z) | Event |
|---:|---|---|
| 3872 | (2362.2988, −2764, 508.88712) | Moving punch connects |
| 3920 | (2167.0713, −2764, 666.82336) | Fast crouch slide connects |
| 3926 | (2041.1924, −2768, 528.3647) | First x < 2048, still falling |
| 3937 | (1847.5859, −3064.091, 315.35532) | First bounce on sinking slope, 6.909 above lava |
| 3951 | (1696.0895, −3046.2085, 146.13606) | Westernmost in recording, knockback |
| 3969 | (1707.1952, −3033.0195, 139.3622) | Chase resumes, floor y = −3033.0195 |

`Inverse::EnemyLure` with small-bully `Contact/Throw` targets (1740, −3009, 100). The controller first punches toward the edge, circles behind the bully to build speed, then turns through the target and presses Z. It follows so the sinking collision stays loaded. Success requires chase inside the target tolerance. A westward crossing in midair alone can lead to death on the next bounce.

In `interaction.c`, a qualifying attack sends the bully along Mario's facing at 3392/73 before friction. A moving punch, a fast attacking dive or crouch slide (speed magnitude ≥26), and a slide kick can qualify. Ordinary body contact exchanges velocity components instead. The recording uses the punch and crouch slide. In `bully.inc.c` the small bully turns at speed 3 for timer <10 and charges at 20 thereafter, resetting at ≥31. Chase checks Mario against (home X, bully Y, home Z) within 1000, patrol re-engages within 800. Normally a step lacking flag 8 (integer vertical speed zero) restores XZ and triggers backup. Knockback bypasses that check. Recovery counts 18 updates with speed <10 and integer vertical speed zero. In `obj_behaviors.c`, a grounded burning-floor hit sets action 100 even in knockback. Floor sampling precedes friction and final XZ movement, explaining sub-unit differences at landing.

### Which floor leads west?

The triangles in `levels/bitfs/areas/1/collision.inc.c` give a continuous dry detour. Go east to the bridge, climb north at x = 2662..3072 from z = 61 to −306, cross west at z ≈ −750 on y = −2457, then climb at x = 1024..1434 from z = −921 to −1289. The y = −2149 rim reaches x = 768. Both ramp normals have y ≈ 0.767, above the 0.5 steep-floor rejection threshold. The route leaves the chase radius before the west traverse. Geometry permits it, but getting the bully all the way to x = 768 remains unverified.

Directly west at the recorded crossing is the sinking mesh (x = 205..2048, z = −306..921). Its local ridges rise 56 above the moving base at world x = 513, 1126 and 1740. The valleys can drop below the −3071 burning sheet.

## PU diagnostic only

`diagnostic_pu_lift` starts a separate JP game at v9 f3400. It preserves the real platform pointer and latch, sets both Mario positions, the raw normal and matching old matrix, and steps neutral. It never writes a movie. Starting Y comes from the modeled tilted floor at local top coordinates (−250, −250), mirrored in X for negative PU X.

`lipsquish::pyramid_carry` passes the unwrapped object offset to `dyngeo::TiltingPyramid::step`. The C loop approaches normalize(dx, 500, dz) by 0.01 per component. At yaw zero, for **raw** n, `math_util.c` gives

```text
forward.y = −ny nz / (sqrt(nx² + ny²) |n|)
carry.y = Δleft.y dx + Δup.y dy + Δforward.y dz
```

For (0.7, 0.1, 0.7) → (0.69, 0.09, 0.71), forward.y changes from −0.09949368 to −0.0923728. At offset (0, 307, 65536) the Z term is +466.67432 and total carry is +463.6128. The floor fixtures below have different offsets. The test matches all three final coordinates including Mario's inherited −34 vertical velocity.

| PU | Raw normal | Carry Y | Live ΔY | End Y |
|---|---|---:|---:|---:|
| (0, 1) | (0.7, 0.1, 0.7) | 463.27637 | 429.27637 | −2486.3794 |
| (0, −1) | (0.7, 0.1, −0.7) | 466.92383 | 432.92383 | −2537.0796 |
| (1, 1) | (0.7, 0.1, 0.7) | 580.1875 | 546.1875 | −2362.4922 |
| (−1, 1) | (−0.7, 0.1, 0.7) | 580.2578 | 546.2578 | −2368.397 |
| (0, 4) | (0.7, 0.1, 0.7) | 1863.3008 | 1829.3008 | −1086.355 |

The last case ends at (−4674.3525, −1086.355, 258660.69), above deck height elsewhere. This is a sample maximum. No PU range was specified and the lever grows with offset. Reachability of the injected normals remains open.

* `tilting_inverted_pyramid.inc.c` requires both the platform pointer and the previous-contact latch for carry. First contact only tilts. `surface_load.c` requires full Mario distance <1000 for this pyramid. Its dynamic floors disappeared in every injected case.
* `find_floor` casts XYZ to signed 16-bit, checks horizontal bounds and rejects floors above cast Y + 78. `update_mario_platform` requires absolute height error <4 and a supporting object. Moving only MarioState Z by one PU as a control retained attachment at f3401 while the object was still near during loading. The pointer cleared at f3402 and the latch at f3403.
* Carry directly updates position before Mario acts. `vec3f_find_ceil` queries from floor + 80. The air quarter-step tests next Y + 160 > ceiling. None of these examples clipped a ceiling. The largest case returned the no-ceiling value 20000.

## Checks
Both locked Cargo runs passed. The combined objectives and engine suite had 745 passes and 27 ignored tests. The dedicated upper-deck run had six passes and two ignored trace tools.

Frame-0 `python3 tools/venturi_cli.py verify FILE --rom jp --expect-stars 0` passed. Canonical JP power-on, 3969 samples, 0 stars, 2 coins, Mario (1727.39, −3029.371, −57.853), HP 0x580. The object milestone is checked separately by the live test.

Atlas validation returned 0 errors and 0 warnings. TAS audit returned 0 root frames and 9 loops in 2032 controllable frames (0.44%). The raw display labels any loops FAIL. The ≤1% gate and CLI passed. Eight lenses were inactive on this partial replay and Busy flickered. No search was run.

To reproduce the export, set `BITFS_0XA_EXPORT` to the runs directory and run `cargo test --locked -p venturi --test bitfs_0xa_upper live_escort` with the JP ROM and v9 fixture available.
