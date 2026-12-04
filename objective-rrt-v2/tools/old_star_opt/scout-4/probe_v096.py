import os, sys, math, ctypes
sys.path.insert(0, "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port")
import jp_core
from sm64_binds import SM64GameGenerator, GamePad

ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
V096_M64 = f"{ROOT}/runs/old_star_opt/coin100-runner/v096_opt.m64"

_, jp_pads = jp_core.load_m64(V096_M64)
_, us_pads = jp_core.load_m64(jp_core.US_M64)

gen = SM64GameGenerator.from_file(jp_core.JP_ROM)
g = gen.create_game()
sj = jp_core.FastState(g, jp_core.JP)

for i in range(143102):
    g.step_game(jp_pads[i])
print(f"At 143102: L{sj.level}A{sj.area} pos={sj.pos} act=0x{sj.action:x} stars={sj.stars} gt={sj.gt}")
st_entry = gen.copy(g)

# Replay US k=0..146 (u=116447..116593)
for k in range(147):
    g.step_game(us_pads[116447 + k])
    if k in (120, 125, 130, 135, 137, 140, 143, 145, 146):
        p = sj.pos
        print(f"k={k:3d} pos=({p[0]:7.1f},{p[1]:7.1f},{p[2]:7.1f}) fv={sj.fvel:5.1f} vy={sj.vel[1]:5.1f} yaw={sj.yaw:6d} lakyaw={sj.lakitu_yaw:6d} act=0x{sj.action:x}")
st_k146 = gen.copy(g)

# 1. List active objects in RR around x in [-6500, 1500], z in [2500, 7000]
objs = jp_core.scan_jp_objects(sj)
print(f"\n--- Active objects in RR ({len(objs)} total) ---")
near = []
for o in objs:
    x, y, z = o["pos"]
    if -6500 <= x <= 2000 and 2500 <= z <= 7000 and y >= -3800:
        near.append(o)
near.sort(key=lambda o: (-o["pos"][1], o["pos"][0]))
for o in near[:55]:
    x, y, z = o["pos"]
    print(f"  slot={o['slot']:3d} bhv=0x{o['bhv']:06x} bp=0x{o['beh_params']:08x} pos=({x:7.0f},{y:6.0f},{z:6.0f}) act={o['action']}")

# 2. Physics reach test from (357, -1116, 3929) toward (-1205, -1116, 4619)
# Vector: dx = -1562, dz = +690 -> dist = 1707.6u
# Yaw in SM64: sin(yaw) = dx/d, cos(yaw) = dz/d -> atan2(dx, dz)
target_x, target_y, target_z = -1205.1, -1116.0, 4619.0
dx = target_x - 357.0
dz = target_z - 3929.0
dist = math.hypot(dx, dz)
yaw_rad = math.atan2(dx, dz)
yaw_s16 = int(round(yaw_rad * 32768.0 / math.pi))
if yaw_s16 < -32768: yaw_s16 += 65536
if yaw_s16 > 32767: yaw_s16 -= 65536
print(f"\nTarget dist={dist:.1f}u, yaw_s16={yaw_s16} ({math.degrees(yaw_rad):.1f} deg)")

def stick_for_yaw(desired_yaw, lak_yaw, mag=127):
    # SM64: intendedYaw = atan2(-stickY, stickX) + lakituYaw (actually atan2(stickX, -stickY) + lakituYaw)
    # Specifically: intendedYaw = atan2s(-stickY, stickX) + camYaw -> sin(diff) = stickX/mag, cos(diff) = -stickY/mag
    diff = (desired_yaw - lak_yaw) * math.pi / 32768.0
    sx = int(round(mag * math.sin(diff)))
    sy = int(round(-mag * math.cos(diff)))
    sx = max(-128, min(127, sx))
    sy = max(-128, min(127, sy))
    return sx, sy

def test_jump(act_id, vy0, fv0, x0=357.0, y0=-1116.0, z0=3929.0, kick_at=None, dive_at=None, hold_a=True):
    gen.copy_to(st_k146, g)
    sj.refresh_base()
    base = sj.base
    m = jp_core.JP["gMarioStates"]
    # Set pos, vel, forwardVel, faceAngle, action
    ctypes.c_float.from_address(base + m + 0x3c).value = x0
    ctypes.c_float.from_address(base + m + 0x40).value = y0
    ctypes.c_float.from_address(base + m + 0x44).value = z0
    vx0 = fv0 * math.sin(yaw_rad)
    vz0 = fv0 * math.cos(yaw_rad)
    ctypes.c_float.from_address(base + m + 0x48).value = vx0
    ctypes.c_float.from_address(base + m + 0x4c).value = vy0
    ctypes.c_float.from_address(base + m + 0x50).value = vz0
    ctypes.c_float.from_address(base + m + 0x54).value = fv0
    ctypes.c_int16.from_address(base + m + 0x2e).value = yaw_s16 # faceAngle[1]
    ctypes.c_uint32.from_address(base + m + 0x0c).value = act_id
    ctypes.c_uint16.from_address(base + m + 0x18).value = 0 # actionState
    ctypes.c_uint16.from_address(base + m + 0x1a).value = 0 # actionTimer
    best = (99999.0, 0, None, 0, 0.0)
    landed = None
    for f in range(1, 70):
        sx, sy = stick_for_yaw(yaw_s16, sj.lakitu_yaw)
        btn = 0x8000 if hold_a else 0
        if kick_at is not None and f == kick_at:
            btn = 0x4000 # B
        if dive_at is not None and f == dive_at:
            btn = 0x4000
        g.step_game(GamePad(btn, sx, sy))
        p = sj.pos
        d = math.hypot(p[0] - target_x, p[2] - target_z)
        if p[1] >= -1260 and d < best[0]:
            best = (d, f, p, sj.action, sj.fvel)
        if p[0] <= -1195 and p[1] >= -1240 and (sj.action in (0x04000471, 0x00800380, 0x0c400201, 0x04000472, 0x04000473, 0x00000470, 0x08000239) or (sj.action & 0x00000180) == 0):
            landed = (f, p, sj.action, sj.fvel)
            break
        if p[1] < -1400:
            break
    return landed, best

print("\n--- Physics Reach Tests from (357, -1116, 3929) ---")
# ACT_TRIPLE_JUMP = 0x01000882, vy0 = 69.0
for fv0 in (36.0, 40.0, 44.0, 46.0, 48.0, 50.0):
    best_all = None
    for kf in [None, 28, 30, 32, 34, 36, 38]:
        l, b = test_jump(0x01000882, 69.0, fv0, kick_at=kf)
        if l is not None:
            best_all = ("LAND", kf, l)
            break
        if best_all is None or b[0] < best_all[2][0]:
            best_all = ("NEAR", kf, b)
    print(f"  TRIPLE_JUMP fv0={fv0:4.1f}: {best_all}")

# ACT_DOUBLE_JUMP = 0x03000881, vy0 = 52 + fv/4
for fv0 in (38.4, 40.0, 41.1, 44.0, 48.0):
    vy0 = 52.0 + fv0 * 0.25
    best_all = None
    for kf in [None, 22, 24, 26, 28, 30, 32, 34]:
        l, b = test_jump(0x03000881, vy0, fv0, kick_at=kf)
        if l is not None:
            best_all = ("LAND", kf, l)
            break
        if best_all is None or b[0] < best_all[2][0]:
            best_all = ("NEAR", kf, b)
    print(f"  DOUBLE_JUMP fv0={fv0:4.1f} (vy0={vy0:.1f}): {best_all}")

# ACT_LONG_JUMP = 0x03000888, vy0 = 30.0, fv0 = 48.0
l, b = test_jump(0x03000888, 30.0, 48.0, hold_a=True)
print(f"  LONG_JUMP   fv0=48.0: landed={l} best={b}")
