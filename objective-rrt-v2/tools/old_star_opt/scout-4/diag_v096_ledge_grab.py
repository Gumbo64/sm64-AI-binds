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

# 1) Dump ALL walls & floors on the east edge of the (-1205,-1116,4619) target platform!
base_ptr = 0x00ca54d0
n_found = 1019
print("=== 1) Target platform edge surfaces (x in [-1500..-1050], y in [-1600..-900], z in [4400..5300]) ===")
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
    if -1500 <= cx <= -1050 and -1600 <= cy <= -900 and 4400 <= cz <= 5300:
        kind = "FLOOR" if ny > 0.01 else ("CEIL " if ny < -0.01 else "WALL ")
        print(f"  [{i:4d}] {kind} n=({nx:+.2f},{ny:+.2f},{nz:+.2f}) c=({cx:7.1f},{cy:7.1f},{cz:6.1f}) v=({v1x},{v1y},{v1z})-({v2x},{v2y},{v2z})-({v3x},{v3y},{v3z})")

# 2) Test ACT_DOUBLE_JUMP + early ACT_JUMP_KICK -> ACT_FREEFALL LEDGE GRAB on (-1205,-1116,4619) for fv0 = 36..50 from x0 = 400..500!!
print("\n=== 2) Test LEDGE GRAB on (-1205,-1116,4619) from x0=420, z0=3929, yaw=-10788..-11600, fv0=36..50 ===")
us_dj = [pus[116446 + r] for r in range(165, 225)]
for yaw0 in (-10788, -11000, -11200, -11500):
    for fv0 in (36.0, 38.0, 40.0, 42.0, 44.0, 46.0, 48.0, 50.0):
        got = None
        for dk in (-8, -6, -4, -3, -2, -1, 0):
            jp_gen.copy_to(st137, gj); sj.refresh_base()
            mb = sj.base + jp_core.JP["gMarioStates"]
            ctypes.c_float.from_address(mb + 0x3c).value = 420.0
            ctypes.c_float.from_address(mb + 0x40).value = -1116.0
            ctypes.c_float.from_address(mb + 0x44).value = 3929.0
            ctypes.c_float.from_address(mb + 0x54).value = float(fv0)
            ctypes.c_int16.from_address(mb + 0x2e).value = int(yaw0)
            ctypes.c_uint32.from_address(mb + 0x0c).value = 0x04000471 # ACT_JUMP_LAND
            k_kick = 31 + dk
            for k in range(58):
                if k == 0:
                    gj.step_game(GamePad(0x8000, -127, -78))
                elif k < k_kick:
                    # If fv >= 28 and approaching k_kick, brake!
                    if sj.fvel >= 28.0 and k >= k_kick - 6:
                        gj.step_game(GamePad(0x8000, 127, 78))
                    else:
                        src = us_dj[min(k, 30)]
                        gj.step_game(GamePad(0x8000, src.stick_x, src.stick_y))
                elif k == k_kick:
                    gj.step_game(GamePad(0xc000, us_dj[31].stick_x, us_dj[31].stick_y))
                else:
                    src = us_dj[min(k - dk, len(us_dj) - 1)]
                    gj.step_game(GamePad(src.button, src.stick_x, src.stick_y))
                if sj.action == 0x08000345 or (sj.pos[0] < -1180.0 and abs(sj.pos[1] - (-1116.0)) < 0.6 and sj.pos[2] >= 4590.0):
                    got = (f"{sj.action:08x}", k, dk, round(sj.pos[0],1), round(sj.pos[1],1), round(sj.pos[2],1))
                    break
                if sj.pos[1] < -1400.0:
                    break
            if got: break
        if got:
            print(f"  HIT!! yaw={yaw0} fv0={fv0:4.1f} x0=420 -> act={got[0]} k={got[1]} dk={got[2]} pos=({got[3]},{got[4]},{got[5]})")
            break
