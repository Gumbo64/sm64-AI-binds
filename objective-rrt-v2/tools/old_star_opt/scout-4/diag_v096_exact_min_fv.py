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
for r in range(1, 129): gj.step_game(pus[116446 + r])
for r in range(129, 138): gj.step_game(GamePad(pus[116446 + r].button, -128, -128))
for r in range(138, 154):
    p = pus[116446 + r]
    gj.step_game(GamePad(p.button, -108, -67) if r <= 146 else GamePad(p.button, -128, -128))
gj.step_game(GamePad(0xc000, -48, -29))
for r in range(155, 165): gj.step_game(GamePad(0xc000 if r < 164 else 0x0000, -128, -128))
st164 = jp_gen.copy(gj)

us_dj = [pus[116446 + r] for r in range(165, 218)]

print("=== 1) Check exact landing (x, y, z) using us_dj for yaw0 in [-12500..-10500], fv0 in [48..52], x0=365, 420 ===")
for yaw0 in (-12500, -12000, -11500, -11200, -10788):
    for x0 in (365, 420):
        for fv0 in (48.0, 49.0, 50.0, 51.0, 51.2, 52.0):
            best = None
            for dk in (-2, -1, 0, 1):
                jp_gen.copy_to(st164, gj); sj.refresh_base()
                mb = sj.base + jp_core.JP["gMarioStates"]
                ctypes.c_float.from_address(mb + 0x3c).value = float(x0)
                ctypes.c_float.from_address(mb + 0x40).value = -1116.0
                ctypes.c_float.from_address(mb + 0x44).value = 3925.0
                ctypes.c_float.from_address(mb + 0x54).value = float(fv0)
                ctypes.c_int16.from_address(mb + 0x2e).value = int(yaw0)
                k_kick = 31 + dk
                for k in range(len(us_dj)):
                    if k < k_kick:
                        src = us_dj[min(k, 30)]
                        gj.step_game(GamePad(src.button & ~0x4000, src.stick_x, src.stick_y))
                    elif k == k_kick:
                        gj.step_game(GamePad(0xc000, us_dj[31].stick_x, us_dj[31].stick_y))
                    else:
                        src = us_dj[min(k - dk, len(us_dj) - 1)]
                        gj.step_game(src)
                    if sj.pos[1] <= -1115.5 and k > 25:
                        landed = (abs(sj.pos[1] - (-1116.0)) < 0.6 and sj.action in (0x04000471, 0x0c000230, 0x04000440))
                        cand = (1 if landed else 0, -sj.pos[0], round(sj.pos[0],1), round(sj.pos[1],1), round(sj.pos[2],1), round(sj.fvel,2), k, dk, sj.action)
                        if best is None or cand > best:
                            best = cand
                        break
            if best and (best[0] == 1 or best[2] < -1180):
                print(f"  yaw={yaw0:6d} x0={x0} fv={fv0:4.1f} -> land={best[0]} pos=({best[2]:7.1f},{best[3]:7.1f},{best[4]:6.1f}) fv={best[5]:5.2f} k={best[6]} dk={best[7]} act={best[8]:x}")

# 2) Check ALL actions in st164 (ACT_JUMP_LAND) for 1..6 frames holding stick=(-127,-78) — when does yaw turn, and what happens to action/fv?
print("\n=== 2) Trace holding stick=(-127,-78) from st164 (ACT_JUMP_LAND) at x=357 and at x=500 ===")
for x0 in (357.0, 500.0):
    jp_gen.copy_to(st164, gj); sj.refresh_base()
    mb = sj.base + jp_core.JP["gMarioStates"]
    ctypes.c_float.from_address(mb + 0x3c).value = x0
    print(f"  x0={x0}:")
    for k in range(1, 9):
        gj.step_game(GamePad(0x0000, -127, -78))
        print(f"    +{k}f: pos=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f}) fv={sj.fvel:.2f} yaw={sj.yaw} act={sj.action:x}")
