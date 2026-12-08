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

print("=== US r=1..125 on JP (every 5f + key frames) ===")
for r in range(1, 126):
    gj.step_game(pus[116446 + r])
    if r <= 5 or r % 5 == 0 or r in (110, 112, 114, 116, 117, 120, 124):
        print(f"  r={r:3d} pos=({sj.pos[0]:7.1f},{sj.pos[1]:7.1f},{sj.pos[2]:6.1f}) fv={sj.fvel:5.2f} yaw={sj.yaw:6d} act={sj.action:08x}")

# Also check what US ROM does on r=145..220 and r=220..315 using US ROM!
us_gen = SM64GameGenerator.from_file(jp_core.US_ROM)
gu = us_gen.create_game(); su = jp_core.FastState(gu, jp_core.US)
for i in range(116447): gu.step_game(pus[i])
print("\n=== US ROM r=145..220 (key frames) & r=220..315 (every 10f) ===")
for r in range(1, 315):
    gu.step_game(pus[116446 + r])
    if (145 <= r <= 170) or (194 <= r <= 216) or (r >= 220 and (r % 10 == 0 or su.action == 0x00001904)):
        print(f"  US r={r:3d} pos=({su.pos[0]:7.1f},{su.pos[1]:7.1f},{su.pos[2]:6.1f}) fv={su.fvel:5.2f} yaw={su.yaw:6d} act={su.action:08x}")
        if su.action == 0x00001904: break
