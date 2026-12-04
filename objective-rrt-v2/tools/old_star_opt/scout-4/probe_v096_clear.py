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
for i in range(143102):
    g.step_game(jp_pads[i])
for k in range(140):
    g.step_game(us_pads[116447 + k])
st = jp_gen.copy(g)

# 1. Find exact height & bounds of the wall near (357, 3929) AND exact closest corner of landing platform near (-1205, 4619)!
def probe(x, y, z):
    jp_gen.copy_to(st, g)
    sj.refresh_base()
    base = sj.base
    m = jp_core.JP["gMarioStates"]
    ctypes.c_float.from_address(base + m + 0x3c).value = x
    ctypes.c_float.from_address(base + m + 0x40).value = y
    ctypes.c_float.from_address(base + m + 0x44).value = z
    ctypes.c_float.from_address(base + m + 0x48).value = 0.0
    ctypes.c_float.from_address(base + m + 0x4c).value = 0.0
    ctypes.c_float.from_address(base + m + 0x50).value = 0.0
    ctypes.c_float.from_address(base + m + 0x54).value = 0.0
    ctypes.c_uint32.from_address(base + m + 0x0c).value = 0x0100088c
    g.step_game(GamePad(0, 0, 0))
    fh = ctypes.c_float.from_address(base + m + 0x70).value
    return sj.pos, fh

print("=== Wall height at (340, y, 3929) ===")
for y in (-1110, -1050, -1010, -1000, -995, -990, -980, -950, -900):
    p, fh = probe(340.0, float(y), 3929.0)
    print(f"  y={y}: out=({p[0]:.1f},{p[1]:.1f},{p[2]:.1f}) fh={fh:.1f}")

print("\n=== Exact eastern edge of landing platform around z=4400..5000 ===")
for z in range(4400, 5050, 50):
    # binary search x in [-1400, -1000]
    best_x = None
    for x in range(-1000, -1400, -10):
        _, fh = probe(float(x), -1050.0, float(z))
        if fh > -1200:
            best_x = (x, fh)
            break
    if best_x:
        print(f"  z={z}: easternmost x={best_x[0]} fh={best_x[1]:.1f} (dist from (357,3929)={math.hypot(best_x[0]-357, z-3929):.1f}u)")

print("\n=== Exact western edge of takeoff platform around z=3400..4050 ===")
for z in range(3400, 4100, 50):
    best_x = None
    for x in range(200, 500, 10):
        p, fh = probe(float(x), -1100.0, float(z))
        if fh > -1200 and abs(p[0]-x) < 1 and abs(p[2]-z) < 1:
            best_x = (x, fh)
            break
    if best_x:
        print(f"  z={z}: westernmost free x={best_x[0]} fh={best_x[1]:.1f}")

# 2. Test TRIPLE_JUMP from (420, -1116, 3900) clearing the wall!
def stick_for_yaw(desired_yaw, lak_yaw, mag=127):
    diff = (desired_yaw - lak_yaw) * math.pi / 32768.0
    return max(-128, min(127, int(round(mag * math.sin(diff))))), max(-128, min(127, int(round(-mag * math.cos(diff)))))

def test_tj(fv0, x0, z0, yaw_s16, dive_at=None):
    jp_gen.copy_to(st, g)
    sj.refresh_base()
    base = sj.base
    m = jp_core.JP["gMarioStates"]
    yr = yaw_s16 * math.pi / 32768.0
    ctypes.c_float.from_address(base + m + 0x3c).value = x0
    ctypes.c_float.from_address(base + m + 0x40).value = -1116.0
    ctypes.c_float.from_address(base + m + 0x44).value = z0
    ctypes.c_float.from_address(base + m + 0x48).value = fv0 * math.sin(yr)
    ctypes.c_float.from_address(base + m + 0x4c).value = 69.0
    ctypes.c_float.from_address(base + m + 0x50).value = fv0 * math.cos(yr)
    ctypes.c_float.from_address(base + m + 0x54).value = fv0
    ctypes.c_int16.from_address(base + m + 0x2e).value = yaw_s16
    ctypes.c_uint32.from_address(base + m + 0x0c).value = 0x01000882
    ctypes.c_uint16.from_address(base + m + 0x18).value = 0
    ctypes.c_uint16.from_address(base + m + 0x1a).value = 0
    best = (99999.0, 0, None, None, 0.0)
    for f in range(1, 60):
        sx, sy = stick_for_yaw(yaw_s16, sj.lakitu_yaw)
        btn = 0x4000 if (dive_at is not None and f == dive_at) else 0x8000
        g.step_game(GamePad(btn, sx, sy))
        p = sj.pos
        fh = ctypes.c_float.from_address(base + m + 0x70).value
        if p[1] >= -1260 and p[0] < best[0]:
            best = (p[0], f, (round(p[0],1), round(p[1],1), round(p[2],1)), hex(sj.action), round(sj.fvel,1))
        if p[0] <= -1180 and p[1] >= -1260 and fh > -1200 and (p[1] <= fh + 5 or sj.action in (0x04000471, 0x00800380, 0x0c400201, 0x04000472, 0x04000473, 0x00000470, 0x08000239, 0x01000882, 0x00000479)):
            if p[1] <= fh + 5 or sj.action != 0x01000882:
                return ("LAND!", f, (round(p[0],1), round(p[1],1), round(p[2],1)), hex(sj.action), round(sj.fvel,1))
        if p[1] < -1400:
            break
    return ("MISS", best)

print("\n=== Clean TRIPLE_JUMP from (420, -1116, 3900) clearing wall ===")
for x0, z0 in [(420.0, 3890.0), (460.0, 3860.0), (357.0, 3800.0)]:
    for fv0 in (40.0, 44.0, 46.0, 48.0):
        dx, dz = -1205.0 - x0, 4619.0 - z0
        ys = int(round(math.atan2(dx, dz) * 32768.0 / math.pi))
        r = test_tj(fv0, x0, z0, ys)
        print(f"  pos=({x0:.0f},{z0:.0f}) yaw={ys} fv0={fv0}: {r}")

# 3. Also test DOUBLE_JUMP + BRAKE + JUMP_KICK from (357, -1116, 3800) / (410, -1116, 3890) at yaw=-12046!
def test_dj(fv0, x0, z0, yaw_s16, brake_at, kick_at):
    jp_gen.copy_to(st, g)
    sj.refresh_base()
    base = sj.base
    m = jp_core.JP["gMarioStates"]
    yr = yaw_s16 * math.pi / 32768.0
    vy0 = 52.0 + fv0 * 0.25 / 0.8 # note: double jump vy0 = 52 + pre_fv/4, pre_fv = fv0/0.8!
    ctypes.c_float.from_address(base + m + 0x3c).value = x0
    ctypes.c_float.from_address(base + m + 0x40).value = -1116.0
    ctypes.c_float.from_address(base + m + 0x44).value = z0
    ctypes.c_float.from_address(base + m + 0x48).value = fv0 * math.sin(yr)
    ctypes.c_float.from_address(base + m + 0x4c).value = vy0
    ctypes.c_float.from_address(base + m + 0x50).value = fv0 * math.cos(yr)
    ctypes.c_float.from_address(base + m + 0x54).value = fv0
    ctypes.c_int16.from_address(base + m + 0x2e).value = yaw_s16
    ctypes.c_uint32.from_address(base + m + 0x0c).value = 0x03000881
    ctypes.c_uint16.from_address(base + m + 0x18).value = 0
    ctypes.c_uint16.from_address(base + m + 0x1a).value = 0
    best = (99999.0, 0, None, None, 0.0)
    for f in range(1, 65):
        if f >= brake_at and f < kick_at:
            sx, sy = stick_for_yaw(yaw_s16 + 32768, sj.lakitu_yaw)
            btn = 0x8000
        elif f == kick_at:
            sx, sy = stick_for_yaw(yaw_s16, sj.lakitu_yaw)
            btn = 0xc000
        else:
            sx, sy = stick_for_yaw(yaw_s16, sj.lakitu_yaw)
            btn = 0x8000
        g.step_game(GamePad(btn, sx, sy))
        p = sj.pos
        fh = ctypes.c_float.from_address(base + m + 0x70).value
        if p[1] >= -1260 and p[0] < best[0]:
            best = (p[0], f, (round(p[0],1), round(p[1],1), round(p[2],1)), hex(sj.action), round(sj.fvel,1))
        if p[0] <= -1180 and p[1] >= -1260 and fh > -1200 and (p[1] <= fh + 5 or sj.action in (0x04000471, 0x00800380, 0x0c400201, 0x04000472, 0x04000473, 0x00000470, 0x08000239)):
            return ("LAND!", f, (round(p[0],1), round(p[1],1), round(p[2],1)), hex(sj.action), round(sj.fvel,1))
        if p[1] < -1400:
            break
    return ("MISS", best)

print("\n=== Clean DOUBLE_JUMP+BRAKE+KICK from (375, -1116, 3915) / (410, -1116, 3900) ===")
for x0, z0 in [(375.0, 3915.0), (410.0, 3900.0)]:
    dx, dz = -1205.0 - x0, 4619.0 - z0
    ys = int(round(math.atan2(dx, dz) * 32768.0 / math.pi))
    for fv0 in (36.0, 38.4, 40.0, 41.1):
        best_r = None
        for b_at in (24, 25, 26, 27, 28, 29):
            for k_at in range(b_at+3, b_at+8):
                r = test_dj(fv0, x0, z0, ys, b_at, k_at)
                if r[0] == "LAND!":
                    best_r = (b_at, k_at, r); break
                if best_r is None or r[1][0] < best_r[2][1][0]:
                    best_r = (b_at, k_at, r)
            if best_r and best_r[2][0] == "LAND!": break
        print(f"  pos=({x0:.0f},{z0:.0f}) fv0={fv0}: b={best_r[0]} k={best_r[1]} -> {best_r[2]}")
