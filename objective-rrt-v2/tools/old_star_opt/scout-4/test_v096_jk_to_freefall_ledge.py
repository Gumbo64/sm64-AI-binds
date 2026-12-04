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

# First trace when ACT_JUMP_KICK switches to ACT_FREEFALL!
jp_gen.copy_to(st137, gj); sj.refresh_base()
mb = sj.base + jp_core.JP["gMarioStates"]
ctypes.c_float.from_address(mb + 0x3c).value = 420.0
ctypes.c_float.from_address(mb + 0x40).value = -1116.0
ctypes.c_float.from_address(mb + 0x44).value = 3929.0
ctypes.c_float.from_address(mb + 0x54).value = 50.0
ctypes.c_int16.from_address(mb + 0x2e).value = -10788
ctypes.c_uint32.from_address(mb + 0x0c).value = 0x04000471
print("=== Trace k=28..53 for fv0=50.0, yaw=-10788, x0=420 (proper brake to fv<28 -> Jump-Kick!) ===")
kicked = False
for k in range(55):
    if not kicked:
        if k >= 24 and sj.fvel >= 27.9:
            gj.step_game(GamePad(0x8000, 127, 127))
        elif k >= 28 and sj.fvel < 27.9:
            gj.step_game(GamePad(0xc000, us_dj[31].stick_x, us_dj[31].stick_y))
            kicked = True
            k_kick_actual = k
        else:
            src = us_dj[min(k, 28)]
            gj.step_game(GamePad(0x8000, src.stick_x, src.stick_y))
    else:
        idx = min(31 + (k - k_kick_actual), len(us_dj) - 1)
        src = us_dj[idx]
        gj.step_game(GamePad(0x0000, src.stick_x, src.stick_y))
    if k >= 28:
        print(f"  k={k:2d} pos=({sj.pos[0]:7.1f},{sj.pos[1]:7.1f},{sj.pos[2]:6.1f}) fv={sj.fvel:5.2f} act={sj.action:08x}")
        if sj.action == 0x0800034b or sj.pos[1] < -1350: break

# Now scan fv0 in [34..51] with r_b in [18..28] and yaw0 in [-10500..-11600] for LEDGE GRAB (0x0800034b) or LAND!
print("\n=== Scan fv0=34..51 for ACT_JUMP_KICK -> ACT_FREEFALL -> ACT_LEDGE_GRAB (0x0800034b)! ===")
for x0 in (360, 420, 480):
    print(f"--- x0={x0} ---")
    for yaw0 in (-10500, -10788, -11000, -11200, -11500):
        for fv0 in (34.0, 36.0, 38.0, 40.0, 42.0, 44.0, 45.0, 46.0, 47.0, 48.0, 49.0, 50.0, 51.0):
            got = None
            for r_b in (16, 18, 20, 22, 24, 26, 28):
                jp_gen.copy_to(st137, gj); sj.refresh_base()
                mb = sj.base + jp_core.JP["gMarioStates"]
                ctypes.c_float.from_address(mb + 0x3c).value = float(x0)
                ctypes.c_float.from_address(mb + 0x40).value = -1116.0
                ctypes.c_float.from_address(mb + 0x44).value = 3929.0
                ctypes.c_float.from_address(mb + 0x54).value = float(fv0)
                ctypes.c_int16.from_address(mb + 0x2e).value = int(yaw0)
                ctypes.c_uint32.from_address(mb + 0x0c).value = 0x04000471
                kicked = False
                k_kick_actual = 999
                for k in range(56):
                    if not kicked:
                        if k >= r_b and sj.fvel >= 27.9:
                            gj.step_game(GamePad(0x8000, 127, 127))
                        elif k >= r_b and sj.fvel < 27.9:
                            gj.step_game(GamePad(0xc000, us_dj[31].stick_x, us_dj[31].stick_y))
                            kicked = True
                            k_kick_actual = k
                        else:
                            src = us_dj[min(k, 28)]
                            gj.step_game(GamePad(0x8000, src.stick_x, src.stick_y))
                    else:
                        idx = min(31 + (k - k_kick_actual), len(us_dj) - 1)
                        src = us_dj[idx]
                        gj.step_game(GamePad(0x0000, src.stick_x, src.stick_y))
                    if sj.action == 0x0800034b or (sj.pos[0] < -1180.0 and abs(sj.pos[1] - (-1116.0)) < 0.6 and sj.pos[2] >= 4590.0):
                        got = (f"{sj.action:08x}", k, k_kick_actual, round(sj.pos[0],1), round(sj.pos[1],1), round(sj.pos[2],1))
                        break
                    if sj.pos[1] < -1320.0:
                        break
                if got: break
            if got:
                print(f"  *** HIT!! yaw={yaw0:6d} fv0={fv0:4.1f} x0={x0} -> act={got[0]} k={got[1]} k_kick={got[2]} pos=({got[3]},{got[4]},{got[5]}) ***")
                break
