import sys, math, ctypes
sys.path.insert(0, "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port")
import jp_core
from sm64_binds import SM64GameGenerator, GamePad

ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
_, p96_opt = jp_core.load_m64(f"{ROOT}/runs/old_star_opt/scout-4/v096_opt.m64")

jp_gen = SM64GameGenerator.from_file(jp_core.JP_ROM)
gj = jp_gen.create_game(); sj = jp_core.FastState(gj, jp_core.JP)
for i in range(143102): gj.step_game(p96_opt[i])
for r in range(1, 35): gj.step_game(p96_opt[143101 + r])

base_ptr = 0x00ca54d0
n_found = 1019
floors = []
ceils = []
for i in range(n_found):
    a = sj.base + base_ptr + i * 0x30
    nx = ctypes.c_float.from_address(a + 0x1c).value
    ny = ctypes.c_float.from_address(a + 0x20).value
    nz = ctypes.c_float.from_address(a + 0x24).value
    v1x = ctypes.c_int16.from_address(a + 0x0a).value
    v1y = ctypes.c_int16.from_address(a + 0x0c).value
    v1z = ctypes.c_int16.from_address(a + 0x0e).value
    v2x = ctypes.c_int16.from_address(a + 0x10).value
    v2y = ctypes.c_int16.from_address(a + 0x12).value
    v2z = ctypes.c_int16.from_address(a + 0x14).value
    v3x = ctypes.c_int16.from_address(a + 0x16).value
    v3y = ctypes.c_int16.from_address(a + 0x18).value
    v3z = ctypes.c_int16.from_address(a + 0x1a).value
    cx = (v1x + v2x + v3x) / 3.0
    cy = (v1y + v2y + v3y) / 3.0
    cz = (v1z + v2z + v3z) / 3.0
    if ny > 0.5:
        floors.append((cx, cy, cz, min(v1x,v2x,v3x), max(v1x,v2x,v3x), min(v1z,v2z,v3z), max(v1z,v2z,v3z), ny))
    elif ny < -0.5:
        ceils.append((cx, cy, cz, min(v1x,v2x,v3x), max(v1x,v2x,v3x), min(v1z,v2z,v3z), max(v1z,v2z,v3z), ny))

print(f"Total static floors={len(floors)}, ceils={len(ceils)}")
low_c = []
for c in ceils:
    for f in floors:
        gap = c[1] - f[1]
        if 100 <= gap <= 320:
            # Check bbox overlap in x and z
            if c[3] <= f[4] and c[4] >= f[3] and c[5] <= f[6] and c[6] >= f[5]:
                dist_spawn = math.hypot(c[0] - 2645, c[2] - 2071) + abs(f[1] - (-1833))
                low_c.append((dist_spawn, gap, f[0], f[1], f[2], c[1]))
low_c.sort()
print(f"Low ceiling spots (100 <= ceil-floor <= 320): {len(low_c)}")
seen = set()
for lc in low_c:
    k = (int(lc[2]//250), int(lc[3]//250), int(lc[4]//250))
    if k in seen: continue
    seen.add(k)
    print(f"  dist={lc[0]:6.0f} gap={lc[1]:5.1f} floor=({lc[2]:7.1f},{lc[3]:7.1f},{lc[4]:6.1f}) ceil_y={lc[5]:7.1f}")
