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

# Note: earlier ch was garbage because ceilHeight offset is NOT +0x74! Let's check MARIO_ceilHeight in jp_core or sm64!
# In struct MarioState: floorHeight = +0x70, ceilHeight = +0x74? No, let's check via floor probe at y=-1700 vs y=-2400!
# If at y=-1700 floor is -1935 AND at y=-2400 floor is -2959, there is a SOLID CEILING/FLOOR at y=-1935!
# If at y=-1700 floor is -2959 (same as y=-2400), then IT'S AN OPEN SHAFT ALL THE WAY UP!!
print("=== Open shafts from y=-2959 to y=-1935 along z=6200..6800, x=-6800..+1000 ===")
for x in range(-6800, 1100, 200):
    open_zs = []
    upper_zs = []
    for z in range(6200, 6900, 100):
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
        if -3500 < fh < -2300: open_zs.append((z, int(fh)))
        elif -2300 <= fh <= -1400: upper_zs.append((z, int(fh)))
    if open_zs:
        print(f"  x={x:5d}: OPEN_SHAFT={open_zs[:4]}  UPPER={upper_zs[:2]}")

# ALSO: Check if there is a DIRECT wall-kick / pole / ledge climb from (-543, -2959, 6561) UP to (-800, -1935, 6500)
# OR from (631, -3472, 6493) UP to Big House roof (400..800, -1526..-1867, 6400)!
print("\n=== Check walls around (-500, y, 6500) for y=-2900..-1900 ===")
for y in (-2800, -2500, -2200, -2000):
    walls = []
    for x in range(-750, -350, 25):
        jp_gen.copy_to(st134, g); sj.refresh_base()
        base = sj.base; m = jp_core.JP["gMarioStates"]
        ctypes.c_float.from_address(base + m + 0x3c).value = float(x)
        ctypes.c_float.from_address(base + m + 0x40).value = float(y)
        ctypes.c_float.from_address(base + m + 0x44).value = 6500.0
        ctypes.c_float.from_address(base + m + 0x48).value = 0.0
        ctypes.c_float.from_address(base + m + 0x4c).value = 0.0
        ctypes.c_float.from_address(base + m + 0x50).value = 0.0
        ctypes.c_float.from_address(base + m + 0x54).value = 0.0
        ctypes.c_uint32.from_address(base + m + 0x0c).value = 0x0100088c
        g.step_game(GamePad(0, 0, 0))
        if abs(sj.pos[0] - x) > 1:
            walls.append((x, round(sj.pos[0], 1)))
    print(f"  y={y}: walls at {walls}")
