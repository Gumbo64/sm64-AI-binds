import os, sys, math, ctypes
sys.path.insert(0, "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port")
import jp_core
from sm64_binds import SM64GameGenerator, GamePad

ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
_, p96_opt = jp_core.load_m64(f"{ROOT}/runs/old_star_opt/scout-4/v096_opt.m64")
_, pus = jp_core.load_m64(jp_core.US_M64)

jp_gen = SM64GameGenerator.from_file(jp_core.JP_ROM)
us_gen = SM64GameGenerator.from_file(jp_core.US_ROM)

gj = jp_gen.create_game(); sj = jp_core.FastState(gj, jp_core.JP)
for i in range(143102): gj.step_game(p96_opt[i])
gu = us_gen.create_game(); su = jp_core.FastState(gu, jp_core.US)
for i in range(116447): gu.step_game(pus[i])

print("r=148..172 JP vs US:")
for r in range(1, 175):
    pd = pus[116446 + r]
    gj.step_game(pd); gu.step_game(pd)
    if r >= 148:
        # Read Mario vel_y (offset 0x4c in MarioState)
        jvy = ctypes.c_float.from_address(sj.base + jp_core.JP["gMarioStates"] + 0x4c).value
        uvy = ctypes.c_float.from_address(su.base + jp_core.US["gMarioStates"] + 0x4c).value
        print(f"  r={r:3d} pad=({pd.button:#06x},{pd.stick_x:4d},{pd.stick_y:4d}) | JP pos=({sj.pos[0]:6.1f},{sj.pos[1]:7.1f},{sj.pos[2]:6.1f}) fv={sj.fvel:5.1f} vy={jvy:5.1f} yaw={sj.yaw:6d} a=0x{sj.action:x} | US pos=({su.pos[0]:6.1f},{su.pos[1]:7.1f},{su.pos[2]:6.1f}) fv={su.fvel:5.1f} vy={uvy:5.1f} yaw={su.yaw:6d} a=0x{su.action:x}")
