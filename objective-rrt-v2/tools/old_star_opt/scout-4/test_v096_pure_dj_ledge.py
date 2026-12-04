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
for r in range(1, 138): gj.step_game(pus[116446 + r])
st137 = jp_gen.copy(gj)

# Test PURE ACT_DOUBLE_JUMP (NO Jump-Kick, ZERO air-brake! Hold A=0x8000 + forward-left stick!) -> ACT_LEDGE_GRAB (0x0800034b)!
print("=== PURE ACT_DOUBLE_JUMP (NO Jump-Kick, FULL SPEED!) -> ACT_LEDGE_GRAB (0x0800034b) on (-1212,-1116,4620..4950) ===")
for x0 in (360, 420):
    print(f"\n--- x0={x0} ---")
    for yaw0 in (-10788, -11000, -11200, -11500, -11800, -12000, -8192):
        for fv0 in (32.0, 36.0, 40.0, 42.0, 44.0, 46.0, 48.0, 50.0, 51.1):
            best = None
            for sx, sy in [(-127, -78), (-128, -50), (-128, -20), (-128, 0), (-128, 40), (-128, 80), (-128, 128)]:
                jp_gen.copy_to(st137, gj); sj.refresh_base()
                mb = sj.base + jp_core.JP["gMarioStates"]
                ctypes.c_float.from_address(mb + 0x3c).value = float(x0)
                ctypes.c_float.from_address(mb + 0x40).value = -1116.0
                ctypes.c_float.from_address(mb + 0x44).value = 3929.0
                ctypes.c_float.from_address(mb + 0x54).value = float(fv0)
                ctypes.c_int16.from_address(mb + 0x2e).value = int(yaw0)
                ctypes.c_uint32.from_address(mb + 0x0c).value = 0x04000471 # ACT_JUMP_LAND
                for k in range(52):
                    gj.step_game(GamePad(0x8000, sx, sy))
                    if sj.action == 0x0800034b or (sj.pos[0] < -1180.0 and abs(sj.pos[1] - (-1116.0)) < 0.6 and sj.pos[2] >= 4590.0):
                        best = (1, k, f"{sj.action:08x}", round(sj.pos[0],1), round(sj.pos[1],1), round(sj.pos[2],1), (sx, sy))
                        break
                    if sj.pos[1] < -1280.0:
                        cand = (0, -sj.pos[0], k, round(sj.pos[0],1), round(sj.pos[1],1), round(sj.pos[2],1), (sx, sy))
                        if best is None or (best[0] == 0 and cand > best):
                            best = cand
                        break
                if best and best[0] == 1:
                    break
            if best and best[0] == 1:
                print(f"  *** LEDGE GRAB!! yaw={yaw0:6d} fv0={fv0:4.1f} x0={x0} -> k={best[1]:2d}f act={best[2]} pos=({best[3]},{best[4]},{best[5]}) s={best[6]} ***")
                break
            elif fv0 in (44.0, 50.0, 51.1) and best:
                print(f"      miss       yaw={yaw0:6d} fv0={fv0:4.1f} x0={x0} -> k={best[2]:2d}f pos=({best[3]},{best[4]},{best[5]}) s={best[6]}")
