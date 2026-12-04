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
for k in range(134): g.step_game(us_pads[116447 + k])
st134 = jp_gen.copy(g)

# 1. Inspect the EXACT walls & floors of the Wall-Kick Maze at x in [-900..0], z in [6100..6900], y=-2900..-1900!
print("=== Wall-Kick Maze fine map (probe y=-2200, x=-900..0 step 100, z=6100..6900 step 100) ===")
for z in range(6100, 6950, 100):
    row = []
    for x in range(-900, 100, 100):
        jp_gen.copy_to(st134, g); sj.refresh_base()
        base = sj.base; m = jp_core.JP["gMarioStates"]
        ctypes.c_float.from_address(base + m + 0x3c).value = float(x)
        ctypes.c_float.from_address(base + m + 0x40).value = -2200.0
        ctypes.c_float.from_address(base + m + 0x44).value = float(z)
        ctypes.c_float.from_address(base + m + 0x48).value = 0.0
        ctypes.c_float.from_address(base + m + 0x4c).value = 0.0
        ctypes.c_float.from_address(base + m + 0x50).value = 0.0
        ctypes.c_float.from_address(base + m + 0x54).value = 0.0
        ctypes.c_uint32.from_address(base + m + 0x0c).value = 0x0100088c
        g.step_game(GamePad(0, 0, 0))
        fh = ctypes.c_float.from_address(base + m + 0x70).value
        ch = ctypes.c_float.from_address(base + m + 0x74).value
        dx = sj.pos[0] - x; dz = sj.pos[2] - z
        w = "W" if abs(dx)>1 or abs(dz)>1 else ""
        if fh > -4000: row.append(f"{x}:{int(fh)}/{int(ch) if ch<10000 else 'O'}{w}")
    if row: print(f"  z={z}: " + " ".join(row))

# 2. ALSO check: Is there a way UP from (-400..-600, -2959, 6300..6700) to (-800, -1935, 6500)?
# Notice ch (ceiling height)! If ch == 'O' (open ceiling!), Mario can wall-kick straight up!
print("\n=== Check ceiling & walls at x=-650..-350, z=6300..6700, y=-2400 ===")
for z in (6300, 6400, 6500, 6600, 6700):
    row = []
    for x in range(-750, -250, 50):
        jp_gen.copy_to(st134, g); sj.refresh_base()
        base = sj.base; m = jp_core.JP["gMarioStates"]
        ctypes.c_float.from_address(base + m + 0x3c).value = float(x)
        ctypes.c_float.from_address(base + m + 0x40).value = -2400.0
        ctypes.c_float.from_address(base + m + 0x44).value = float(z)
        ctypes.c_float.from_address(base + m + 0x48).value = 0.0
        ctypes.c_float.from_address(base + m + 0x4c).value = 0.0
        ctypes.c_float.from_address(base + m + 0x50).value = 0.0
        ctypes.c_float.from_address(base + m + 0x54).value = 0.0
        ctypes.c_uint32.from_address(base + m + 0x0c).value = 0x0100088c
        g.step_game(GamePad(0, 0, 0))
        fh = ctypes.c_float.from_address(base + m + 0x70).value
        ch = ctypes.c_float.from_address(base + m + 0x74).value
        pushed = (round(sj.pos[0]-x,0), round(sj.pos[2]-z,0))
        row.append(f"{x}:({int(fh)},{int(ch) if ch<10000 else 'O'},{pushed})")
    print(f"  z={z}: " + " ".join(row[:6]))
    print(f"         " + " ".join(row[6:]))

# 3. ALSO check: At (-400, -1867, 6400) (Big House Roof), is there an OPEN path from Big House Roof -> (-800, -1935, 6400)?
# And check what floor exists at y=-2959..-1867 between x=-400 and x=+400!
print("\n=== Check gap x=-400..+500, z=6300..6700 at y=-1700 ===")
for z in (6300, 6500, 6700):
    row = []
    for x in range(-400, 550, 100):
        jp_gen.copy_to(st134, g); sj.refresh_base()
        base = sj.base; m = jp_core.JP["gMarioStates"]
        ctypes.c_float.from_address(base + m + 0x3c).value = float(x)
        ctypes.c_float.from_address(base + m + 0x40).value = -1700.0
        ctypes.c_float.from_address(base + m + 0x44).value = float(z)
        ctypes.c_float.from_address(base + m + 0x48).value = 0.0
        ctypes.c_float.from_address(base + m + 0x4c).value = 0.0
        ctypes.c_float.from_address(base + m + 0x50).value = 0.0
        ctypes.c_float.from_address(base + m + 0x54).value = 0.0
        ctypes.c_uint32.from_address(base + m + 0x0c).value = 0x0100088c
        g.step_game(GamePad(0, 0, 0))
        fh = ctypes.c_float.from_address(base + m + 0x70).value
        if fh > -4000: row.append(f"{x}:{int(fh)}")
    print(f"  z={z}: " + " ".join(row))
