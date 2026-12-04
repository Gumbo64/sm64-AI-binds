import os, sys, math, ctypes
sys.path.insert(0, "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port")
import jp_core
from sm64_binds import SM64GameGenerator, GamePad

ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
_, p96_opt = jp_core.load_m64(f"{ROOT}/runs/old_star_opt/scout-4/v096_opt.m64")
_, pus = jp_core.load_m64(jp_core.US_M64)

jp_gen = SM64GameGenerator.from_file(jp_core.JP_ROM)
gj = jp_gen.create_game(); sj = jp_core.FastState(gj, jp_core.JP)
for i in range(143102): gj.step_game(p96_opt[i])
for r in range(1, 125): gj.step_game(pus[116446 + r])
st124 = jp_gen.copy(gj)

# 1) Check what floor exists at y=-963 (x=280..350, z=3800..4050) AND trace DJ from x=460..520 + DJ from y=-963!
for x0, y0, z0, fv0, act0, label in [
    (460.0, -1116.0, 3860.0, 48.0, 0x04000471, "DJ fv=48 @ x=460,y=-1116"),
    (520.0, -1116.0, 3825.0, 48.0, 0x04000471, "DJ fv=48 @ x=520,y=-1116"),
    (357.0, -1116.0, 3929.0, 48.0, 0x04000471, "DJ fv=48 @ x=357,y=-1116"),
    (300.0,  -963.0, 3970.0, 32.0, 0x04000471, "DJ fv=32 @ x=300,y=-963"),
    (250.0,  -963.0, 3970.0, 48.0, 0x04000471, "DJ fv=48 @ x=250,y=-963"),
]:
    jp_gen.copy_to(st124, gj); sj.refresh_base()
    gj.step_game(GamePad(0, 0, 0))
    mb = sj.base + jp_core.JP["gMarioStates"]
    ctypes.c_float.from_address(mb + 0x3c).value = x0
    ctypes.c_float.from_address(mb + 0x40).value = y0
    ctypes.c_float.from_address(mb + 0x44).value = z0
    ctypes.c_float.from_address(mb + 0x54).value = fv0
    ctypes.c_int16.from_address(mb + 0x2e).value = -10788
    ctypes.c_uint32.from_address(mb + 0x0c).value = act0
    print(f"\n=== {label} ===")
    for k in range(52):
        b = 0x8000 if k < 31 else (0xC000 if k == 31 else 0)
        gj.step_game(GamePad(b, -126, -67))
        if k in (0, 1, 2, 3, 4, 5, 10, 20, 30, 31, 40, 46, 48, 50):
            vy = ctypes.c_float.from_address(mb + 0x4c).value
            fy = ctypes.c_float.from_address(mb + 0x70).value
            print(f"  k={k:2d}: pos=({sj.pos[0]:7.1f},{sj.pos[1]:7.1f},{sj.pos[2]:7.1f}) fy={fy:7.1f} fv={sj.fvel:5.1f} vy={vy:5.1f} a=0x{sj.action:x}")
