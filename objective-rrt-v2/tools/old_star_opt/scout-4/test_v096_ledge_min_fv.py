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

us_dj = [pus[116446 + r] for r in range(165, 225)]

# Test exact min fv0 to LEDGE GRAB (0x0800034b) or LAND (y==-1116) on (-1212,-1116,4619..4950) from x0=360, 420!
print("=== Exact min fv0 to LEDGE-GRAB (0x0800034b) or LAND on target platform! ===")
for x0 in (360, 420):
    print(f"\n--- x0={x0} ---")
    for yaw0 in (-10788, -11000, -11200, -11500, -11800):
        for fv0 in (32.0, 34.0, 36.0, 38.0, 40.0, 42.0, 44.0, 46.0, 48.0, 50.0):
            got = None
            for dk in (-12, -10, -8, -6, -4, -2, 0, 2):
                jp_gen.copy_to(st137, gj); sj.refresh_base()
                mb = sj.base + jp_core.JP["gMarioStates"]
                ctypes.c_float.from_address(mb + 0x3c).value = float(x0)
                ctypes.c_float.from_address(mb + 0x40).value = -1116.0
                ctypes.c_float.from_address(mb + 0x44).value = 3929.0
                ctypes.c_float.from_address(mb + 0x54).value = float(fv0)
                ctypes.c_int16.from_address(mb + 0x2e).value = int(yaw0)
                ctypes.c_uint32.from_address(mb + 0x0c).value = 0x04000471 # ACT_JUMP_LAND
                k_kick = 31 + dk
                for k in range(60):
                    if k == 0:
                        gj.step_game(GamePad(0x8000, -127, -78))
                    elif k < k_kick:
                        if sj.fvel >= 28.0 and k >= k_kick - 8:
                            gj.step_game(GamePad(0x8000, 127, 78))
                        else:
                            src = us_dj[min(k, 30)]
                            gj.step_game(GamePad(0x8000, src.stick_x, src.stick_y))
                    elif k == k_kick:
                        gj.step_game(GamePad(0xc000, us_dj[31].stick_x, us_dj[31].stick_y))
                    else:
                        # After Jump-Kick, hold forward-left (-127, -78) or US stick!
                        src = us_dj[min(k - dk, len(us_dj) - 1)]
                        gj.step_game(GamePad(0x0000, src.stick_x, src.stick_y))
                    if sj.action == 0x0800034b or (sj.pos[0] < -1180.0 and abs(sj.pos[1] - (-1116.0)) < 0.6 and sj.pos[2] >= 4590.0):
                        got = (f"{sj.action:08x}", k, dk, round(sj.pos[0],1), round(sj.pos[1],1), round(sj.pos[2],1))
                        break
                    if sj.pos[1] < -1350.0:
                        break
                if got: break
            if got:
                print(f"  *** HIT!! yaw={yaw0} fv0={fv0:4.1f} x0={x0} -> act={got[0]} k={got[1]} dk={got[2]} pos=({got[3]},{got[4]},{got[5]}) ***")
                break
