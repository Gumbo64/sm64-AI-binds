import os, sys, math, ctypes
sys.path.insert(0, "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port")
import jp_core
from sm64_binds import SM64GameGenerator, GamePad

ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
V096_M64 = f"{ROOT}/runs/old_star_opt/coin100-runner/v096_opt.m64"
US_ROM = "/workspaces/sm64-combined/sm64-AI-binds/baserom.us.z64"
_, jp_pads = jp_core.load_m64(V096_M64)
_, us_pads = jp_core.load_m64(jp_core.US_M64)

# 1. Inspect US 7310M exact trajectory & inputs from k=145..215
us_gen = SM64GameGenerator.from_file(US_ROM)
gu = us_gen.create_game()
su = jp_core.FastState(gu, jp_core.US)
for i in range(116447 + 145):
    gu.step_game(us_pads[i])
print("=== US 7310M k=145..215 ===")
for k in range(145, 216):
    p = us_pads[116447 + k]
    gu.step_game(p)
    pos = su.pos
    if k in (145,146,147,163,164,165,166,170,180,190,194,195,196,197,198,200,205,209,210,211,212):
        print(f"k={k:3d} pad=({p.button:04x},{p.stick_x:4d},{p.stick_y:4d}) pos=({pos[0]:7.1f},{pos[1]:7.1f},{pos[2]:7.1f}) fv={su.fvel:5.1f} vy={su.vel[1]:5.1f} yaw={su.yaw:6d} act=0x{su.action:08x}")

# 2. Check JP physics from (380, -1116, 3900) - cleanly ON the platform!
jp_gen = SM64GameGenerator.from_file(jp_core.JP_ROM)
g = jp_gen.create_game()
sj = jp_core.FastState(g, jp_core.JP)
for i in range(143102):
    g.step_game(jp_pads[i])
for k in range(140):
    g.step_game(us_pads[116447 + k])
st = jp_gen.copy(g)

# Check exact floor heights around the takeoff corner (357..900, 3400..4000) and landing (-1205, 4619)
# Also test TRIPLE JUMP (0x01000882) and DOUBLE JUMP (0x03000881) + JUMP KICK from (375, -1116, 3915)!
target_x, target_y, target_z = -1205.1, -1116.0, 4619.0
x0, y0, z0 = 375.0, -1116.0, 3915.0
dx, dz = target_x - x0, target_z - z0
yaw_rad = math.atan2(dx, dz)
yaw_s16 = int(round(yaw_rad * 32768.0 / math.pi))
if yaw_s16 < -32768: yaw_s16 += 65536
if yaw_s16 > 32767: yaw_s16 -= 65536

def stick_for_yaw(desired_yaw, lak_yaw, mag=127):
    diff = (desired_yaw - lak_yaw) * math.pi / 32768.0
    return max(-128, min(127, int(round(mag * math.sin(diff))))), max(-128, min(127, int(round(-mag * math.cos(diff)))))

def test_clean(act_id, vy0, fv0, kick_at=None, kick_no_stick=True, hold_a=True, yaw_off=0):
    jp_gen.copy_to(st, g)
    sj.refresh_base()
    base = sj.base
    m = jp_core.JP["gMarioStates"]
    yr = (yaw_s16 + yaw_off) * math.pi / 32768.0
    ys = yaw_s16 + yaw_off
    ctypes.c_float.from_address(base + m + 0x3c).value = x0
    ctypes.c_float.from_address(base + m + 0x40).value = y0
    ctypes.c_float.from_address(base + m + 0x44).value = z0
    ctypes.c_float.from_address(base + m + 0x48).value = fv0 * math.sin(yr)
    ctypes.c_float.from_address(base + m + 0x4c).value = vy0
    ctypes.c_float.from_address(base + m + 0x50).value = fv0 * math.cos(yr)
    ctypes.c_float.from_address(base + m + 0x54).value = fv0
    ctypes.c_int16.from_address(base + m + 0x2e).value = ys
    ctypes.c_uint32.from_address(base + m + 0x0c).value = act_id
    ctypes.c_uint16.from_address(base + m + 0x18).value = 0
    ctypes.c_uint16.from_address(base + m + 0x1a).value = 0
    best_x = (99999.0, 0, None, 0, 0.0)
    for f in range(1, 70):
        sx, sy = stick_for_yaw(ys, sj.lakitu_yaw)
        btn = 0x8000 if hold_a else 0
        if kick_at is not None and f == kick_at:
            btn = 0x4000
            if kick_no_stick:
                sx, sy = 0, 0
        g.step_game(GamePad(btn, sx, sy))
        p = sj.pos
        d = math.hypot(p[0] - target_x, p[2] - target_z)
        if p[1] >= -1220 and d < best_x[0]:
            best_x = (d, f, (round(p[0],1), round(p[1],1), round(p[2],1)), hex(sj.action), round(sj.fvel,1))
        if p[0] <= -1195 and p[1] >= -1220 and sj.action in (0x04000471, 0x00800380, 0x0c400201, 0x04000472, 0x04000473, 0x00000470, 0x08000239, 0x00000478, 0x00000479):
            return ("LAND!", f, (round(p[0],1), round(p[1],1), round(p[2],1)), hex(sj.action), round(sj.fvel,1))
        if p[1] < -1400:
            break
    return ("MISS", best_x)

print("\n=== JP Clean Physics Tests from (375, -1116, 3915) ===")
for fv0 in (36.0, 40.0, 42.0, 44.0, 46.0, 48.0):
    res = test_clean(0x01000882, 69.0, fv0)
    print(f"  TRIPLE_JUMP (no kick) fv0={fv0:4.1f}: {res}")

for fv0 in (36.0, 38.4, 40.0, 42.0, 44.0, 46.0, 48.0):
    vy0 = 52.0 + fv0 * 0.25
    best_r = None
    for kf in (26, 28, 30, 31, 32, 33, 34):
        r = test_clean(0x03000881, vy0, fv0, kick_at=kf, kick_no_stick=True)
        if r[0] == "LAND!":
            best_r = (kf, r)
            break
        if best_r is None or r[1][0] < best_r[1][1][0]:
            best_r = (kf, r)
    print(f"  DOUBLE_JUMP+KICK(stick=0) fv0={fv0:4.1f} (vy0={vy0:.1f}): kf={best_r[0]} -> {best_r[1]}")
