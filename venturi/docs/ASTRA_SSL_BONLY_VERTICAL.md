# US Shifting Sand Land with only B

**Launch status** — The three wrapper dry runs below pass. A real launch is blocked because the native argument parser in `engine/src/run.rs` does not accept `--forbid-stick`. The in-process tests set the configuration directly. The shared controller clamp in `core/src/lib.rs` still needs stick support for arbitrary GA and speed inputs, and direct callers of `engine/src/inputs.rs` still use the ordinary planner.

From the first state in level 8 area 1 onward, the only legal inputs are
`(0, 0, 0)` and `(0x4000, 0, 0)` in buttons, X, Y order. Frame F denotes the
state after F inputs. Input index F starts the constrained suffix.
The wrapper checks the exported suffix before foreground verification and archiving.

## Power-on prefixes

The reference is `runs/ds_swarm/shared_notes/us_v135_cf4_120star_128778_nosave_v083R_267170_FRAMES_WR.m64` under the host Venturi directory.
The first L8 transition at 68,494 still shows the earlier position and a disappeared Mario. Area 1 starts at 68,538 in Act 1. The next visit selects Act 2 but takes star 5. The reference takes the 100-coin star on visit four and star 2 on visit five.

| Reference Area 1 | Selected act | Pickup | First frame with star |
|---:|---:|---|---:|
| 68,538 | 1 | SSL:1 | 68,928 |
| 69,334 | 2 | SSL:5 | 70,183 |
| 71,312 | 2 | SSL:7 | 73,264 |
| 73,848 | 2 | SSL:2 | 74,016 |

Both prefixes use the reference from power-on up to star select. To reproduce, keep the first 68,509 or 69,305 inputs respectively, wait 15 or 17 neutral frames, press A once, then give neutral input through the first L8A1 spawn. Update the v3 header sample and VI counts to F and 2F. No RAM edits or reference inputs in the trial suffix.

| File under `$D` | Act | F | Stars | SSL mask | RNG | Global timer | Change |
|---|---:|---:|---:|---|---|---:|---:|
| `us_ssl_act1_gt68543.m64` | 1 | 68,542 | 59 | 0x00 | 0x1877 | 68,543 | +4 |
| `us_ssl_act2_gt69341.m64` | 2 | 69,340 | 60 | 0x01 | 0xc010 | 69,341 | +6 |

The timer changes are genuine. The RNG values match the respective original entries. Both start with zero coins and camera selection flags 4. The 100-coin trial uses Act 1 so it starts with all seven SSL bits clear. These are single-visit trials from full power-on prefixes.

Both checks passed. The pre-entry star counts first reached 59 at frame 68,063 and 60 at frame 68,928 respectively.

```bash
D=/workspaces/sm64-combined/sm64-AI-binds/venturi/runs/ssl_bonly
python3 tools/venturi_cli.py verify "$D/us_ssl_act1_gt68543.m64" --rom us --expect-stars 59
python3 tools/venturi_cli.py verify "$D/us_ssl_act2_gt69341.m64" --rom us --expect-stars 60
```

## Movement and level geometry

Spawn is **(655, 1038, 6566)** with yaw **16384** facing +X, velocity (2, −4, 0) and action `SPAWN_NO_SPIN_AIRBORNE`. After 60 neutral frames the live Act 1 test measured (699.5, 38, 6566) on a flat floor. Restarting punches at idle reached (873.5, 38, 6566) in 90 more frames. This measures 174 units of movement. It establishes no optimality or star completion.

Coordinates below are XYZ in world units from the US port's `levels/ssl/script.c`, `areas/1/macro.inc.c`, `areas/1/collision.inc.c` and `src/game/behaviors/klepto.inc.c`. Moving objects have spawn coordinates and can move before Mario arrives.

| Feature | Coordinates or extent |
|---|---|
| Spawn platform east lip | At Z 6566, descends from (1216, 38) to (1280, 0) in XY. |
| Very slippery bank toward smaller Z | Triangle through (1280, 205, 5632), (512, 0, 4708), (−1087, 1088, 5170). |
| Klepto | Act 1 starts at (2200, 1174, −2820) carrying the star. Later acts start at (−5963, 573, −4784). |
| Klepto orbit targets | (2200, 1250, −2820), (−6200, 1250, −2800), (−6200, 1250, 1150). Circle radius 1000. |
| Tweester | (−3600, −200, 2940). Only acts 4–6 add (1017, −200, 3832) and (3066, −200, 400). |
| Fly Guy | (3500, 149, 5600). Fire variants at (1440, 800, −960) and (−3400, 1160, −1120). |
| Pokeys | (4602, 40, 4622), (5057, 143, 256), (−6858, 8, −3711), (−5372, 64, 3083). |
| Shell box | (5840, 940, 2500) |
| Shining Atop the Pyramid | (−2050, 1200, −580) |

## Atlas and directives

The exterior and interior stages use 32-unit horizontal and 64-unit vertical cells. Each preserves eight heading bins over the full circle and uses the Stage coin counter in steps of ten while SSL:7 is missing. The counter continues above 109 if Mario avoids collecting the spawned star. The exterior adds four live Klepto distance bands within 2400 units and five height tiers near star 2. Only the stages refine the root position grid.

The explicit weights select `BOnly::PunchAdvance` and `BOnly::WaitAndTap` at 3 to 1 before learning. PunchAdvance scores displacement along the initial yaw, seeds repeated taps and idle or dive-slide recovery, and lets genome B presses set the spacing. WaitAndTap plays one fixed macro per sampled wait (1–60 frames) and pulse (1–8 frames).

Reference audits passed the wrapper's 1% loop threshold with zero root fallthrough and zero flicker. The 100-coin window has 11 controllable loops (0.59%) and fails the stricter zero-loop diagnostic. Interior heading is inactive on exterior-only visits. Klepto is inactive once SSL:1 is owned. Each lens fired on at least one relevant visit. These audits use normal reference movement. Search cell shares remain unmeasured.

```bash
M=/workspaces/sm64-combined/sm64-AI-binds/venturi/runs/ds_swarm/shared_notes/us_v135_cf4_120star_128778_nosave_v083R_267170_FRAMES_WR.m64
for window in '68538 68928' '73848 74016' '71312 73264'
do
  read -r first last <<< "$window"
  python3 tools/venturi_cli.py audit-atlas engine/atlases/ssl_bonly_us.json "$M" --rom us --from "$first" --to "$last"
done
```

## Wrapper dry runs

Run from `venturi/`. These check command construction and atlas validation without starting a search or contacting the GPU sidecar.

```bash
D=/workspaces/sm64-combined/sm64-AI-binds/venturi/runs/ssl_bonly
python3 tools/venturi_cli.py run engine/atlases/ssl_bonly_us.json 5 --rom us --threads 16 --no-gpu \
  --seed "$D/us_ssl_act1_gt68543.m64" --trial-from 68542 --trial-goal stars:60+SSL:1 --expect-stars 60 \
  --forbid-stick --forbid-buttons 0xbfff --out runs/ssl_bonly/s1 --dry-run

python3 tools/venturi_cli.py run engine/atlases/ssl_bonly_us.json 5 --rom us --threads 16 --no-gpu \
  --seed "$D/us_ssl_act2_gt69341.m64" --trial-from 69340 --trial-goal stars:61+SSL:2 --expect-stars 61 \
  --forbid-stick --forbid-buttons 0xbfff --out runs/ssl_bonly/s2 --dry-run

python3 tools/venturi_cli.py run engine/atlases/ssl_bonly_us.json 5 --rom us --threads 16 --no-gpu \
  --seed "$D/us_ssl_act1_gt68543.m64" --trial-from 68542 --trial-goal stars:60+SSL:7 --expect-stars 60 \
  --forbid-stick --forbid-buttons 0xbfff --out runs/ssl_bonly/s7 --dry-run
```
