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
for r in range(1, 138):
    pad = pus[116446 + r]
    if r >= 129: pad = GamePad(pad.button, -128, -128)
    gj.step_game(pad)
for r in range(138, 154):
    pad_us = pus[116446 + r]
    gj.step_game(GamePad(pad_us.button, -108, -67) if r <= 146 else GamePad(pad_us.button, -128, -128))
gj.step_game(GamePad(0xc000, -48, -29))
for r in range(155, 165):
    gj.step_game(GamePad(0xc000 if r < 164 else 0x0000, -128, -128))
st164 = jp_gen.copy(gj)

# Find what stick direction points straight along yaw=-12100 (and -10788) in this camera!
# Remember: stick=(-128,-128) -> intendedYaw=-8192; stick=(-127,-78) -> intendedYaw=-10788!
# Check intendedYaw for sticks on the circle:
print("=== Camera stick -> yaw calibration ===")
# At st164 we can test in air or just inspect US r=165..210!
# US r=165..192 held roughly (-126, -65) -> forward along -10788!
# Let's test ACT_DOUBLE_JUMP from (x0, -1116, 3929) for yaw0 in [-12500, -12000, -11500, -10788, -8192] and fv0 in [44..56]!
print("\n=== Min fv0 to cross gap onto x<=-1200, z>=4600, y=-1116 ===")
us_dj = [pus[116446 + r] for r in range(165, 218)]

def test_flight(x0, z0, yaw0, fv0):
    # Try US DJ stick AND shifted brake/kick timing, plus custom straight-forward/brake/kick!
    best = None
    for s_fwd in ((-127, -78), (-128, -50), (-128, -30), (-128, -100)):
        for r_b in (25, 27, 29, 31):
            jp_gen.copy_to(st164, gj); sj.refresh_base()
            mb = sj.base + jp_core.JP["gMarioStates"]
            ctypes.c_float.from_address(mb + 0x3c).value = float(x0)
            ctypes.c_float.from_address(mb + 0x40).value = -1116.0
            ctypes.c_float.from_address(mb + 0x44).value = float(z0)
            ctypes.c_float.from_address(mb + 0x54).value = float(fv0)
            ctypes.c_int16.from_address(mb + 0x2e).value = int(yaw0)
            # Launch DJ!
            for k in range(r_b):
                gj.step_game(GamePad(0x8000, s_fwd[0], s_fwd[1]))
            # Brake until fv < 28.0
            k_cur = r_b
            while sj.fvel >= 28.0 and k_cur < 42:
                gj.step_game(GamePad(0x8000, -s_fwd[0], -s_fwd[1]))
                k_cur += 1
            if sj.fvel >= 28.0 or sj.pos[1] < -1115.0:
                continue
            # Jump-Kick!
            gj.step_game(GamePad(0xc000, s_fwd[0], s_fwd[1]))
            if sj.action != 0x018008ac:
                continue
            for k2 in range(1, 22):
                gj.step_game(GamePad(0xc000, s_fwd[0], s_fwd[1]))
                if sj.pos[1] <= -1115.5:
                    landed = (abs(sj.pos[1] - (-1116.0)) < 0.6 and sj.pos[0] < -1150.0)
                    cand = (1 if landed else 0, -sj.pos[0], sj.pos[0], sj.pos[2], sj.fvel, k_cur + k2)
                    if best is None or cand > best:
                        best = cand
                    break
    return best

for yaw0 in (-12500, -12000, -11500, -10788, -8192):
    for x0 in (357, 420):
        line = []
        for fv0 in (44, 46, 48, 50, 51, 52, 54, 56):
            res = test_flight(x0, 3929, yaw0, fv0)
            if res is None:
                line.append("  -- ")
            elif res[0] == 1:
                line.append(f"OK{int(res[2]):5d}")
            else:
                line.append(f"{int(res[2]):5d}")
        print(f"  yaw={yaw0:6d} x0={x0:3d} | fv=[44,46,48,50,51,52,54,56] -> {' '.join(line)}")
