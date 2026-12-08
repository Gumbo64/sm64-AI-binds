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
for r in range(1, 118): gj.step_game(pus[116446 + r])
st117 = jp_gen.copy(gj)
print(f"st117: pos=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f}) fv={sj.fvel:.2f} yaw={sj.yaw} act={sj.action:x}")

# 1) First verify exact landing (x <= -1200, z >= 4600, y == -1116) for yaw in [-12000..-11000], fv in [47..51], x0 in [360..420]!
# Use st117 just to get a valid game state, then test flight from r=164 state? Better: advance to real r=164 ACT_JUMP_LAND first.
for r in range(118, 129): gj.step_game(pus[116446 + r])
for r in range(129, 138): gj.step_game(GamePad(pus[116446 + r].button, -128, -128))
for r in range(138, 154):
    p = pus[116446 + r]
    gj.step_game(GamePad(p.button, -108, -67) if r <= 146 else GamePad(p.button, -128, -128))
gj.step_game(GamePad(0xc000, -48, -29))
for r in range(155, 165): gj.step_game(GamePad(0xc000 if r < 164 else 0x0000, -128, -128))
st164 = jp_gen.copy(gj)

us_dj = [pus[116446 + r] for r in range(165, 218)]
print("\n=== 1) Check exact LANDINGS (y==-1116, x<=-1200, z>=4600) for yaw=-12000..-11000, x0=360..420, fv=47..51 ===")
for yaw0 in (-12000, -11800, -11600, -11400, -11200, -11000):
    for fv0 in (47.0, 48.0, 49.0, 49.5, 50.0, 50.5, 51.0):
        best_l = None
        for dk in (-3, -2, -1, 0, 1):
            for s_shift in (0, -20, -40, 20): # tweak stick_y slightly to adjust z!
                jp_gen.copy_to(st164, gj); sj.refresh_base()
                mb = sj.base + jp_core.JP["gMarioStates"]
                ctypes.c_float.from_address(mb + 0x3c).value = 400.0
                ctypes.c_float.from_address(mb + 0x40).value = -1116.0
                ctypes.c_float.from_address(mb + 0x44).value = 3929.0
                ctypes.c_float.from_address(mb + 0x54).value = float(fv0)
                ctypes.c_int16.from_address(mb + 0x2e).value = int(yaw0)
                k_kick = 31 + dk
                for k in range(len(us_dj)):
                    if k < k_kick:
                        src = us_dj[min(k, 30)]
                        sy = max(-128, min(127, src.stick_y + s_shift))
                        gj.step_game(GamePad(src.button & ~0x4000, src.stick_x, sy))
                    elif k == k_kick:
                        gj.step_game(GamePad(0xc000, us_dj[31].stick_x, us_dj[31].stick_y))
                    else:
                        src = us_dj[min(k - dk, len(us_dj) - 1)]
                        sy = max(-128, min(127, src.stick_y + s_shift))
                        gj.step_game(GamePad(src.button, src.stick_x, sy))
                    if sj.pos[1] <= -1115.5 and k > 20:
                        if abs(sj.pos[1] - (-1116.0)) < 0.6 and sj.pos[0] < -1180.0 and sj.pos[2] >= 4590.0:
                            best_l = (round(sj.pos[0],1), round(sj.pos[2],1), round(sj.fvel,2), k, dk, s_shift)
                        break
                if best_l: break
            if best_l: break
        if best_l:
            print(f"  LANDED!! yaw={yaw0} fv={fv0} x0=400 -> pos=({best_l[0]},-1116,{best_l[1]}) fv={best_l[2]} dur={best_l[3]}f (dk={best_l[4]}, sy+={best_l[5]})")
            break

# 2) Test North Rollout from st117 (ACT_DIVE_SLIDE, fv=49.82, pos=(921,2966), yaw=-2558)!
print("\n=== 2) North Rollout from r=117 ACT_DIVE_SLIDE (fv=49.82) -> r=133 ACT_FORWARD_ROLLOUT_LAND! ===")
jp_gen.copy_to(st117, gj); sj.refresh_base()
# Press A on r=118 to enter ACT_FORWARD_ROLLOUT!
gj.step_game(GamePad(0x8000, 0, -128))
for r in range(119, 136):
    gj.step_game(GamePad(0x0000, 0, -128))
    if r in (118, 125, 132, 133, 134, 135):
        print(f"  r={r:3d} pos=({sj.pos[0]:6.1f},{sj.pos[1]:7.1f},{sj.pos[2]:6.1f}) fv={sj.fvel:5.2f} yaw={sj.yaw:6d} act={sj.action:08x}")

# Also test from r=120 ACT_DIVE_SLIDE (pos=(921.9,3105.2), fv=47.78, yaw=-1534)!
jp_gen.copy_to(st117, gj); sj.refresh_base()
for r in range(118, 121): gj.step_game(pus[116446 + r])
print(f"\nst120: pos=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f}) fv={sj.fvel:.2f} yaw={sj.yaw} act={sj.action:x}")
gj.step_game(GamePad(0x8000, 0, -128))
for r in range(122, 139):
    gj.step_game(GamePad(0x0000, 0, -128))
    if r in (122, 130, 135, 136, 137, 138):
        print(f"  r={r:3d} pos=({sj.pos[0]:6.1f},{sj.pos[1]:7.1f},{sj.pos[2]:6.1f}) fv={sj.fvel:5.2f} yaw={sj.yaw:6d} act={sj.action:08x}")
