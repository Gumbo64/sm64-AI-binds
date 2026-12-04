import sys, math, ctypes
sys.path.insert(0, "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port")
import jp_core
from sm64_binds import SM64GameGenerator, GamePad

ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
_, p96_opt = jp_core.load_m64(f"{ROOT}/runs/old_star_opt/scout-4/v096_opt.m64")
_, pus = jp_core.load_m64(jp_core.US_M64)

jp_gen = SM64GameGenerator.from_file(jp_core.JP_ROM)
gj = jp_gen.create_game(); sj = jp_core.FastState(gj, jp_core.JP)
for i in range(143102): gj.step_game(p96_opt[i])

print("=== Detailed US r=88..130 on JP ===")
for r in range(1, 131):
    p = pus[116446 + r]
    gj.step_game(p)
    if 88 <= r <= 102 or 118 <= r <= 130:
        print(f"  r={r:3d} btn={p.button:04x} s=({p.stick_x:4d},{p.stick_y:4d}) "
              f"pos=({sj.pos[0]:7.1f},{sj.pos[1]:7.1f},{sj.pos[2]:6.1f}) "
              f"vy={sj.vel[1]:6.1f} fv={sj.fvel:5.2f} yaw={sj.yaw:6d} act={sj.action:08x}")
