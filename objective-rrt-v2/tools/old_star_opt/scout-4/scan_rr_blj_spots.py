import os, sys, math, ctypes
sys.path.insert(0, "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port")
import jp_core
from sm64_binds import SM64GameGenerator, GamePad

ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
V096_M64 = f"{ROOT}/runs/old_star_opt/coin100-runner/v096_opt.m64"
_, jp_pads = jp_core.load_m64(V096_M64)
_, us_pads = jp_core.load_m64(jp_core.US_M64)

jp_gen = SM64GameGenerator.from_file(jp_core.JP_ROM)
g = jp_gen.create_game()
sj = jp_core.FastState(g, jp_core.JP)
for i in range(143102): g.step_game(jp_pads[i])
for k in range(125): g.step_game(us_pads[119044 + k])
st = jp_gen.copy(g)

# Scan floor heights across x in [1800..5200] step 100, z in [1500..2700] step 100!
print("=== Floor map x=1800..5200, z=1500..2700 (probe y=-1000) ===")
grid = {}
for z in range(1500, 2750, 100):
    row = []
    for x in range(1800, 5300, 100):
        jp_gen.copy_to(st, g); sj.refresh_base()
        base = sj.base; m = jp_core.JP["gMarioStates"]
        ctypes.c_float.from_address(base + m + 0x3c).value = float(x)
        ctypes.c_float.from_address(base + m + 0x40).value = -1000.0
        ctypes.c_float.from_address(base + m + 0x44).value = float(z)
        ctypes.c_float.from_address(base + m + 0x48).value = 0.0
        ctypes.c_float.from_address(base + m + 0x4c).value = 0.0
        ctypes.c_float.from_address(base + m + 0x50).value = 0.0
        ctypes.c_float.from_address(base + m + 0x54).value = 0.0
        ctypes.c_uint32.from_address(base + m + 0x0c).value = 0x0100088c
        g.step_game(GamePad(0, 0, 0))
        fh = ctypes.c_float.from_address(base + m + 0x70).value
        if fh > -3000:
            grid[(x, z)] = int(fh)
            row.append(f"{x}:{int(fh)}")
    if row:
        print(f"  z={z:4d}: " + " ".join(row))

# Find ALL adjacent height differences of 10..80 units (BLJ steps or slopes!)
print("\n=== ALL BLJ-capable steps/slopes (10 <= |dh| <= 80) in start area ===")
for (x, z), h in sorted(grid.items()):
    for dx, dz, dname in [(100,0,"+X"), (-100,0,"-X"), (0,100,"+Z"), (0,-100,"-Z")]:
        h2 = grid.get((x+dx, z+dz))
        if h2 is not None and 10 <= (h2 - h) <= 80:
            print(f"  ({x},{z}) h={h} --[{dname}]--> ({x+dx},{z+dz}) h={h2} (step UP +{h2-h}u!)")
