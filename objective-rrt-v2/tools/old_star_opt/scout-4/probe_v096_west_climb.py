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

# Check walls and exact floor heights around x=-5800, z=5300..6350, y=-1800..-1100!
print("=== Walls at x=-5800, z=5300..5700 for y=-1700..-1150 ===")
for y in (-1700, -1500, -1300, -1200, -1150):
    ws = []
    for z in range(5300, 5750, 25):
        jp_gen.copy_to(st640, g); sj.refresh_base()
        base = sj.base; m = jp_core.JP["gMarioStates"]
        ctypes.c_float.from_address(base + m + 0x3c).value = -5800.0
        ctypes.c_float.from_address(base + m + 0x40).value = float(y)
        ctypes.c_float.from_address(base + m + 0x44).value = float(z)
        ctypes.c_float.from_address(base + m + 0x48).value = 0.0
        ctypes.c_float.from_address(base + m + 0x4c).value = 0.0
        ctypes.c_float.from_address(base + m + 0x50).value = 0.0
        ctypes.c_float.from_address(base + m + 0x54).value = 0.0
        ctypes.c_uint32.from_address(base + m + 0x0c).value = 0x0100088c
        g.step_game(GamePad(0, 0, 0))
        if abs(sj.pos[2] - z) > 1 or abs(sj.pos[0] - (-5800.0)) > 1:
            ws.append((z, round(sj.pos[2], 1)))
    print(f"  y={y}: {ws}")

# Also check if we can jump from (-5800, -1935, 6300) onto (-5800, -1731, 5650) -> TRIPLE_JUMP / WALL_KICK onto (-5800, -1116, 5350)!
print("\n=== Test Triple Jump from (-5800, -1731, 5660) north (yaw=-32768) toward (-5800, -1116, 5350) ===")
for z0 in (5620.0, 5660.0, 5700.0):
    for fv0 in (24.0, 32.0, 38.0):
        jp_gen.copy_to(st640, g); sj.refresh_base()
        base = sj.base; m = jp_core.JP["gMarioStates"]
        ctypes.c_float.from_address(base + m + 0x3c).value = -5800.0
        ctypes.c_float.from_address(base + m + 0x40).value = -1720.0
        ctypes.c_float.from_address(base + m + 0x44).value = z0
        ctypes.c_float.from_address(base + m + 0x48).value = 0.0
        ctypes.c_float.from_address(base + m + 0x4c).value = 69.0
        ctypes.c_float.from_address(base + m + 0x50).value = -fv0
        ctypes.c_float.from_address(base + m + 0x54).value = fv0
        ctypes.c_int16.from_address(base + m + 0x2e).value = -32768
        ctypes.c_uint32.from_address(base + m + 0x0c).value = 0x01000882
        max_y = -9999
        hit = None
        for f in range(1, 35):
            # hold stick north (sy=+127 when lakyaw=0? check lakyaw!)
            diff = (-32768 - sj.lakitu_yaw) * math.pi / 32768.0
            sx = max(-128, min(127, int(round(127 * math.sin(diff)))))
            sy = max(-128, min(127, int(round(-127 * math.cos(diff)))))
            g.step_game(GamePad(0x8000, sx, sy))
            p = sj.pos
            if p[1] > max_y: max_y = p[1]
            fh = ctypes.c_float.from_address(base + m + 0x70).value
            if p[2] <= 5450 and fh > -1200 and p[1] >= -1240:
                hit = (f, (round(p[0],1), round(p[1],1), round(p[2],1)), hex(sj.action), round(fh,0))
                if p[1] <= fh + 5 or sj.action in (0x08000388, 0x00800388, 0x000008a7): break
        print(f"  z0={z0:.0f} fv0={fv0:.0f}: max_y={max_y:.1f} hit={hit}")
