import os, sys, math
sys.path.insert(0, "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port")
import jp_core
from sm64_binds import SM64GameGenerator, GamePad

ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
V096_M64 = f"{ROOT}/runs/old_star_opt/coin100-runner/v096_opt.m64"
_, jp_pads = jp_core.load_m64(V096_M64)
_, us_pads = jp_core.load_m64(jp_core.US_M64)

# First find exact L15A1 entry frame of V099 in US_M64!
US_ROM = "/workspaces/sm64-combined/sm64-AI-binds/baserom.us.z64"
us_gen = SM64GameGenerator.from_file(US_ROM)
gu = us_gen.create_game()
su = jp_core.FastState(gu, jp_core.US)
v099_entry = None
for i in range(119001, 119100):
    pass
for i in range(119100):
    gu.step_game(us_pads[i])
    if i >= 119001 and su.level == 15 and su.area == 1 and v099_entry is None:
        v099_entry = i
        print(f"US V099 L15A1 entry at u={i}: pos={su.pos} act=0x{su.action:x}")
        break

# Now replay V099 inputs on JP WASM starting from V096 L15A1 entry (143102)!!
jp_gen = SM64GameGenerator.from_file(jp_core.JP_ROM)
g = jp_gen.create_game()
sj = jp_core.FastState(g, jp_core.JP)
for i in range(143102): g.step_game(jp_pads[i])
print(f"JP V096 L15A1 entry at f=143102: pos={sj.pos} act=0x{sj.action:x}")

print("\n=== Replaying US V099 inputs on JP V096 (k=0..160) ===")
for k in range(160):
    p = us_pads[v099_entry + k]
    g.step_game(p)
    if k in (0, 25, 50, 75, 90, 95, 98, 100, 105, 110, 115, 118, 120, 122, 124, 125, 126, 128, 130, 135, 140, 145, 150):
        pos = sj.pos
        print(f"  k={k:3d} pad=({p.button:04x},{p.stick_x:4d},{p.stick_y:4d}) pos=({pos[0]:7.1f},{pos[1]:7.1f},{pos[2]:7.1f}) fv={sj.fvel:7.2f} vy={sj.vel[1]:5.1f} yaw={sj.yaw:6d} act=0x{sj.action:08x}")
