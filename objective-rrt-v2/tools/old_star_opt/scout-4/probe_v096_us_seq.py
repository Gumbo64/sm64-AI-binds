import os, sys
sys.path.insert(0, "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port")
import jp_core
from sm64_binds import SM64GameGenerator

US_ROM = "/workspaces/sm64-combined/sm64-AI-binds/baserom.us.z64"
_, us_pads = jp_core.load_m64(jp_core.US_M64)

us_gen = SM64GameGenerator.from_file(US_ROM)
gu = us_gen.create_game()
su = jp_core.FastState(gu, jp_core.US)
for i in range(116447 + 125):
    gu.step_game(us_pads[i])
for k in range(125, 168):
    p = us_pads[116447 + k]
    gu.step_game(p)
    pos = su.pos
    print(f"k={k:3d} pad=({p.button:04x},{p.stick_x:4d},{p.stick_y:4d}) pos=({pos[0]:7.1f},{pos[1]:7.1f},{pos[2]:7.1f}) fv={su.fvel:5.2f} vy={su.vel[1]:6.1f} yaw={su.yaw:6d} act=0x{su.action:08x}")
