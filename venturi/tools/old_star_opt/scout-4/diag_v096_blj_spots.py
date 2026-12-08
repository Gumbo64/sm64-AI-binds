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

# 1) Check ALL walls & floors near top of r=175 slope: x in [2800..4200], y in [-100..+600], z in [-100..+700]
print("=== 1) Surfaces near top of r=175 slope (x=2800..4200, y=-100..600, z=-100..700) ===")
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
    if 2800 <= cx <= 4200 and -100 <= cy <= 600 and -100 <= cz <= 700:
        kind = "FLOOR" if ny > 0.01 else ("CEIL " if ny < -0.01 else "WALL ")
        print(f"  [{i:4d}] {kind} n=({nx:+.2f},{ny:+.2f},{nz:+.2f}) c=({cx:6.1f},{cy:6.1f},{cz:5.1f}) v=({v1x},{v1y},{v1z})-({v2x},{v2y},{v2z})-({v3x},{v3y},{v3z})")

# 2) Find ALL flat-step staircases (clusters of >=4 horizontal floors with ny>0.99 at incrementing heights dy in [8..35]!) in L15A1!
print("\n=== 2) ALL Staircases / stepped floors in L15A1! ===")
floors = []
for i in range(n_found):
    a = sj.base + base_ptr + i * 0x30
    ny = ctypes.c_float.from_address(a + 0x20).value
    if ny > 0.99:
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
        floors.append((cx, cy, cz))

# Group into 600x600 (x,z) cells and find cells with >= 4 distinct heights within 200u vertical span!
from collections import defaultdict
cells = defaultdict(list)
for cx, cy, cz in floors:
    cells[(int(cx//600), int(cz//600))].append((cx, cy, cz))

for (gx, gz), pts in sorted(cells.items()):
    ys = sorted(set(int(round(p[1])) for p in pts))
    # Check if there is a staircase run of >= 4 heights with step size <= 40
    run = 1
    best_run = 1
    best_y = ys[0]
    for j in range(1, len(ys)):
        if 4 <= ys[j] - ys[j-1] <= 45:
            run += 1
            if run > best_run:
                best_run = run
                best_y = ys[j]
        else:
            run = 1
    if best_run >= 4:
        avg_x = sum(p[0] for p in pts)/len(pts)
        avg_z = sum(p[2] for p in pts)/len(pts)
        dist = math.hypot(avg_x - 2645, avg_z - 2071) + abs(best_y - (-1833)) * 1.2
        print(f"  STAIRCASE cell=({gx},{gz}) steps={best_run} top_y={best_y} center=({avg_x:7.0f},{best_y:5d},{avg_z:6.0f}) dist_spawn={dist:.0f}")
