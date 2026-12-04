import os, sys, math, ctypes
sys.path.insert(0, "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port")
import jp_core
from sm64_binds import SM64GameGenerator, GamePad

ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
_, p96_opt = jp_core.load_m64(f"{ROOT}/runs/old_star_opt/scout-4/v096_opt.m64")
_, pus = jp_core.load_m64(jp_core.US_M64)

us_gen = SM64GameGenerator.from_file(jp_core.US_ROM)
gu = us_gen.create_game(); su = jp_core.FastState(gu, jp_core.US)
for i in range(116447): gu.step_game(pus[i])

print("US V096 full action transitions r=1..315:")
prev_a = None
for r in range(1, 315):
    pd = pus[116446 + r]
    gu.step_game(pd)
    if su.action != prev_a or r in (146, 147, 164, 165, 195, 200, 210, 220, 250, 280, 308):
        uvy = ctypes.c_float.from_address(su.base + jp_core.US["gMarioStates"] + 0x4c).value
        print(f"  r={r:3d}: act=0x{su.action:08x} pos=({su.pos[0]:7.1f},{su.pos[1]:7.1f},{su.pos[2]:7.1f}) fv={su.fvel:5.1f} vy={uvy:5.1f} yaw={su.yaw:6d} btn=0x{pd.button:04x}")
        prev_a = su.action
