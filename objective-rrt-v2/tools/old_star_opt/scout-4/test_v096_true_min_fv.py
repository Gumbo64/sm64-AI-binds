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

us_dj = [pus[116446 + r] for r in range(165, 218)]
# Note: in us_dj, b_idx = 31 (r=196)
b_idx = 31

def test_us_dj(x0, z0, yaw0, fv0):
    best = None
    for dk in (-3, -2, -1, 0, 1, 2):
        jp_gen.copy_to(st164, gj); sj.refresh_base()
        mb = sj.base + jp_core.JP["gMarioStates"]
        ctypes.c_float.from_address(mb + 0x3c).value = float(x0)
        ctypes.c_float.from_address(mb + 0x40).value = -1116.0
        ctypes.c_float.from_address(mb + 0x44).value = float(z0)
        ctypes.c_float.from_address(mb + 0x54).value = float(fv0)
        ctypes.c_int16.from_address(mb + 0x2e).value = int(yaw0)
        k_kick = b_idx + dk
        for k in range(len(us_dj)):
            if k < k_kick:
                src = us_dj[min(k, b_idx - 1)]
                gj.step_game(GamePad(src.button & ~0x4000, src.stick_x, src.stick_y))
            elif k == k_kick:
                gj.step_game(GamePad(0xc000, us_dj[b_idx].stick_x, us_dj[b_idx].stick_y))
            else:
                src = us_dj[min(k - dk, len(us_dj) - 1)]
                gj.step_game(src)
            if sj.pos[1] <= -1115.5 and k > 20:
                landed = (abs(sj.pos[1] - (-1116.0)) < 0.6 and sj.pos[0] < -1180.0 and sj.pos[2] >= 4590.0)
                cand = (1 if landed else 0, -sj.pos[0], sj.pos[0], sj.pos[2], sj.fvel, k)
                if best is None or cand > best:
                    best = cand
                break
    return best

print("=== True min fv0 using US-style DJ+JK air-steering! ===")
for yaw0 in (-13000, -12500, -12000, -11500, -10788):
    for x0 in (360, 400, 440, 480):
        line = []
        for fv0 in (44, 45, 46, 47, 48, 49, 50, 51, 52):
            res = test_us_dj(x0, 3929, yaw0, fv0)
            if res is None:
                line.append("   -- ")
            elif res[0] == 1:
                line.append(f"OK{int(res[2]):5d}")
            else:
                line.append(f" {int(res[2]):5d}")
        print(f"  yaw={yaw0:6d} x0={x0:3d} | fv=[44..52] -> {' '.join(line)}")
