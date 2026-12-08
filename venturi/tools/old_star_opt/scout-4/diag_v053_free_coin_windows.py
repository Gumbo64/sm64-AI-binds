import os, sys, math, ctypes, json
sys.path.insert(0, "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port")
import jp_core
from sm64_binds import SM64GameGenerator, GamePad

ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
_, p53 = jp_core.load_m64(f"{ROOT}/runs/old_star_opt/scout-1/v053_opt.m64")
_, pus = jp_core.load_m64(jp_core.US_M64)
lk = json.load(open(f"{ROOT}/tools/old_star_opt/scout-4/v053_lock_r382_e0.json"))
JP_L22A1 = 94659; US_L22A1 = 66235

jp_l22 = []
for r in range(1360):
    if 264 <= r <= 382:
        b, sx, sy = lk["pads"][r - 264]
        jp_l22.append(GamePad(b, sx, sy))
    elif r == 731:
        o = pus[US_L22A1 + r]
        jp_l22.append(GamePad(o.button, o.stick_x + 1, o.stick_y))
    else:
        jp_l22.append(pus[US_L22A1 + r])

jp_gen = SM64GameGenerator.from_file(jp_core.JP_ROM)
g = jp_gen.create_game(); sj = jp_core.FastState(g, jp_core.JP)
for i in range(JP_L22A1): g.step_game(p53[i])

# Print exact Mario trajectory near each static free coin + Mr. I #1 and #2!
windows = [
    ("obj[5] RED (-5100,220,1750)", 373, 382, (-5100, 220, 1750)),
    ("obj[1] RED (-5100,220,250)",  394, 402, (-5100, 220, 250)),
    ("obj[42] YEL (-6033,70,4973)", 550, 558, (-6033, 70, 4973)),
    ("obj[37] YEL (-2440,67,-2286)",691, 698, (-2440, 67, -2286)),
    ("obj[30] CF0 (6300,755,-6580)",877, 885, (6300, 755, -6580)),
]
log = []
for r in range(1360):
    g.step_game(jp_l22[r])
    log.append((r, sj.pos, sj.vel, sj.action, sj.coins, sj.yaw, sj.fvel))

for name, r0, r1, t in windows:
    print(f"\n=== {name} ===")
    for r in range(r0, r1 + 1):
        _, p, v, act, c, y, fv = log[r]
        d2 = math.hypot(p[0]-t[0], p[2]-t[2])
        print(f"  r={r:4d}: pos=({p[0]:7.1f},{p[1]:5.1f},{p[2]:7.1f}) dy={p[1]-t[1]:+6.1f} d2={d2:5.1f} act={act:#x} fv={fv:5.1f} c={c}")
