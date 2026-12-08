import os, sys, math, ctypes
sys.path.insert(0, "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port")
import jp_core
from sm64_binds import SM64GameGenerator, GamePad

ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
V096_M64 = f"{ROOT}/runs/old_star_opt/coin100-runner/v096_opt.m64"
_, jp_pads = jp_core.load_m64(V096_M64)

jp_gen = SM64GameGenerator.from_file(jp_core.JP_ROM)
g = jp_gen.create_game()
sj = jp_core.FastState(g, jp_core.JP)
for i in range(143102 + 640): g.step_game(jp_pads[i])
st640 = jp_gen.copy(g)
print(f"At coin100-runner k=640: pos={tuple(round(v,1) for v in sj.pos)} act=0x{sj.action:x}")

# 1. Inspect floor & walls along x=-5800 (and -6200..-5400), z=4900..6500 from y=-900 and y=-1500!
print("\n=== North-South cross section at x=-6000..-5600, z=4900..6500 (probe y=-900) ===")
for z in range(4900, 6600, 100):
    row = []
    for x in (-6100, -5950, -5800, -5650, -5500):
        jp_gen.copy_to(st640, g); sj.refresh_base()
        base = sj.base; m = jp_core.JP["gMarioStates"]
        ctypes.c_float.from_address(base + m + 0x3c).value = float(x)
        ctypes.c_float.from_address(base + m + 0x40).value = -900.0
        ctypes.c_float.from_address(base + m + 0x44).value = float(z)
        ctypes.c_float.from_address(base + m + 0x48).value = 0.0
        ctypes.c_float.from_address(base + m + 0x4c).value = 0.0
        ctypes.c_float.from_address(base + m + 0x50).value = 0.0
        ctypes.c_float.from_address(base + m + 0x54).value = 0.0
        ctypes.c_uint32.from_address(base + m + 0x0c).value = 0x0100088c
        g.step_game(GamePad(0, 0, 0))
        fh = ctypes.c_float.from_address(base + m + 0x70).value
        if fh > -3000: row.append(f"{x}:{int(fh)}")
    if row: print(f"  z={z}: " + " ".join(row))

# 2. Check ALL objects near (-5800, -1834, 5719) — wait: what is bhv 0x7f5b90? Let's check sm64.map or move Mario onto (-5809,-1738,5719)!
print("\n=== Test standing on (-5809, -1738, 5719) for 60 frames ===")
jp_gen.copy_to(st640, g); sj.refresh_base()
base = sj.base; m = jp_core.JP["gMarioStates"]
ctypes.c_float.from_address(base + m + 0x3c).value = -5809.0
ctypes.c_float.from_address(base + m + 0x40).value = -1700.0
ctypes.c_float.from_address(base + m + 0x44).value = 5719.0
ctypes.c_float.from_address(base + m + 0x48).value = 0.0
ctypes.c_float.from_address(base + m + 0x4c).value = 0.0
ctypes.c_float.from_address(base + m + 0x50).value = 0.0
ctypes.c_float.from_address(base + m + 0x54).value = 0.0
ctypes.c_uint32.from_address(base + m + 0x0c).value = 0x0100088c
for f in range(65):
    g.step_game(GamePad(0, 0, 0))
    if f in (0, 5, 10, 20, 30, 40, 50, 60):
        print(f"  f={f:2d}: pos=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f}) act=0x{sj.action:x}")
