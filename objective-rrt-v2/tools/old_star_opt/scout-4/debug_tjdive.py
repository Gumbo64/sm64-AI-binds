import os, sys, math, ctypes
sys.path.insert(0, "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port")
import jp_core
from sm64_binds import SM64GameGenerator, GamePad

ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
V096_M64 = f"{ROOT}/runs/old_star_opt/coin100-runner/v096_opt.m64"
_, jp_pads = jp_core.load_m64(V096_M64)
_, us_pads = jp_core.load_m64(jp_core.US_M64)

jp_gen = SM64GameGenerator.from_file(jp_core.JP_ROM)
g = jp_gen.create_game()
sj = jp_core.FastState(g, jp_core.JP)
for i in range(143102): g.step_game(jp_pads[i])
for k in range(134): g.step_game(us_pads[116447 + k])
st = jp_gen.copy(g)

def stick_for_yaw(desired_yaw, lak_yaw, mag=127):
    diff = (desired_yaw - lak_yaw) * math.pi / 32768.0
    return max(-128, min(127, int(round(mag * math.sin(diff))))), max(-128, min(127, int(round(-mag * math.cos(diff)))))

x0, z0 = 445.0, 3870.0
dx, dz = -1215.0 - x0, 4630.0 - z0
ys = int(round(math.atan2(dx, dz) * 32768.0 / math.pi))
yr = ys * math.pi / 32768.0

for dive_f in (1, 2, 3, 5, 10, 20, None):
    jp_gen.copy_to(st, g); sj.refresh_base()
    base = sj.base; m = jp_core.JP["gMarioStates"]
    ctypes.c_float.from_address(base + m + 0x3c).value = x0
    ctypes.c_float.from_address(base + m + 0x40).value = -1116.0
    ctypes.c_float.from_address(base + m + 0x44).value = z0
    ctypes.c_float.from_address(base + m + 0x48).value = 33.0 * math.sin(yr)
    ctypes.c_float.from_address(base + m + 0x4c).value = 69.0
    ctypes.c_float.from_address(base + m + 0x50).value = 33.0 * math.cos(yr)
    ctypes.c_float.from_address(base + m + 0x54).value = 33.0
    ctypes.c_int16.from_address(base + m + 0x2e).value = ys
    ctypes.c_uint32.from_address(base + m + 0x0c).value = 0x01000882
    ctypes.c_uint16.from_address(base + m + 0x18).value = 0
    ctypes.c_uint16.from_address(base + m + 0x1a).value = 0
    best = None
    for f in range(1, 45):
        sx, sy = stick_for_yaw(ys, sj.lakitu_yaw)
        btn = 0xc000 if f == dive_f else 0x8000
        g.step_game(GamePad(btn, sx, sy))
        p = sj.pos
        fh = ctypes.c_float.from_address(base + m + 0x70).value
        if dive_f == 1 and f in (1, 2, 3, 20, 34, 35, 36, 37):
            print(f"  df=1 f={f:2d}: pos=({p[0]:7.1f},{p[1]:7.1f},{p[2]:7.1f}) fv={sj.fvel:5.2f} vy={sj.vel[1]:5.1f} fh={fh:.0f} act=0x{sj.action:x}")
        if p[0] <= -1195 and fh > -1200 and p[1] <= fh + 5:
            best = ("LAND!", f, (round(p[0],1), round(p[1],1), round(p[2],1)), hex(sj.action), round(sj.fvel,1))
            break
        if p[1] >= -1250 and (best is None or p[0] < best[0]):
            best = (p[0], f, (round(p[0],1), round(p[1],1), round(p[2],1)), hex(sj.action), round(sj.fvel,1))
        if p[1] < -1300 or sj.action == 0x10208b0: break
    print(f"dive_f={dive_f}: {best}")
