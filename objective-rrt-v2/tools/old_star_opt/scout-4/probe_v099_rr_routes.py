import os, sys
sys.path.insert(0, "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port")
import jp_core
from sm64_binds import SM64GameGenerator

US_ROM = "/workspaces/sm64-combined/sm64-AI-binds/baserom.us.z64"
_, us_pads = jp_core.load_m64(jp_core.US_M64)

us_gen = SM64GameGenerator.from_file(US_ROM)
gu = us_gen.create_game()
su = jp_core.FastState(gu, jp_core.US)

# Advance to V097 (117148), V098 (118009), V099 (119001) and print trajectories!
visits = [
    ("V095 RR:S2", 115345, 116129),
    ("V097 RR:S1", 117148, 117735),
    ("V098 RR:S3", 118009, 118727),
    ("V099 RR:S5", 119001, 119405),
]
f_cur = 0
for name, u0, u1 in visits:
    while f_cur < u0:
        gu.step_game(us_pads[f_cur]); f_cur += 1
    print(f"\n=== {name} ({u0}..{u1}, {u1-u0+1}f) ===")
    l15_start = None
    while f_cur <= u1:
        gu.step_game(us_pads[f_cur])
        if su.level == 15 and su.area == 1:
            if l15_start is None: l15_start = f_cur
            k = f_cur - l15_start
            if k % 25 == 0 or (su.pos[0] < -1100 and su.pos[1] > -1950 and k % 15 == 0):
                p = su.pos
                print(f"  k={k:3d} pos=({p[0]:7.1f},{p[1]:7.1f},{p[2]:7.1f}) fv={su.fvel:5.1f} yaw={su.yaw:6d} act=0x{su.action:08x}")
        f_cur += 1
