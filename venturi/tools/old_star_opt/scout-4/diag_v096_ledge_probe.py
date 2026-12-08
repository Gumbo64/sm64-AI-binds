import sys, math, ctypes
sys.path.insert(0, "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port")
import jp_core
from sm64_binds import SM64GameGenerator, GamePad

ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
_, p96_opt = jp_core.load_m64(f"{ROOT}/runs/old_star_opt/scout-4/v096_opt.m64")
_, pus = jp_core.load_m64(jp_core.US_M64)

jp_gen = SM64GameGenerator.from_file(jp_core.JP_ROM)
gj = jp_gen.create_game(); sj = jp_core.FastState(gj, jp_core.JP)
for i in range(143102): gj.step_game(p96_opt[i])
for r in range(1, 212): gj.step_game(pus[116446 + r])
st211 = jp_gen.copy(gj)

# Test ledge-grab on (-1205, -1116, 4619..4900) at y=-1130..-1270!
print("=== Direct ledge-grab probe on (-1205, -1116, 4650..4900) ===")
for z0 in (4650, 4750, 4850):
    for y0 in (-1130, -1160, -1200, -1240, -1270):
        jp_gen.copy_to(st211, gj); sj.refresh_base()
        mb = sj.base + jp_core.JP["gMarioStates"]
        ctypes.c_float.from_address(mb + 0x3c).value = -1170.0
        ctypes.c_float.from_address(mb + 0x40).value = float(y0)
        ctypes.c_float.from_address(mb + 0x44).value = float(z0)
        ctypes.c_float.from_address(mb + 0x4c).value = -10.0 # vy
        ctypes.c_float.from_address(mb + 0x54).value = 30.0
        ctypes.c_int16.from_address(mb + 0x2e).value = -16384 # straight -x!
        ctypes.c_uint32.from_address(mb + 0x0c).value = 0x0100088c # ACT_FREEFALL
        hit = None
        for k in range(1, 8):
            gj.step_game(GamePad(0, -127, 0))
            if sj.action == 0x08000345 or abs(sj.pos[1] - (-1116.0)) < 1.0:
                hit = (k, f"{sj.action:08x}", round(sj.pos[0],1), round(sj.pos[1],1), round(sj.pos[2],1))
                break
        if hit:
            print(f"  LEDGE GRAB / LAND!! z0={z0} y0={y0} -> +{hit[0]}f act={hit[1]} pos=({hit[2]},{hit[3]},{hit[4]})")
