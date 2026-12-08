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
for k in range(145):
    g.step_game(us_pads[116447 + k])
st = jp_gen.copy(g)

# 1. Inspect floor height around takeoff and landing!
def probe_floor(x, y, z):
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
    ctypes.c_uint32.from_address(base + m + 0x0c).value = 0x0100088c # FREEFALL
    g.step_game(GamePad(0, 0, 0))
    fh = ctypes.c_float.from_address(base + m + 0x70).value
    return sj.pos, fh, sj.action

print("=== Takeoff platform edge map (y=-1000) ===")
for z in range(3400, 4200, 100):
    row = []
    for x in range(100, 900, 100):
        p, fh, act = probe_floor(float(x), -1000.0, float(z))
        if fh > -3000:
            row.append(f"{x}:{int(fh)}")
    if row:
        print(f"  z={z}: " + " ".join(row))

print("=== Landing platform edge map (y=-1000) ===")
for z in range(4200, 5200, 100):
    row = []
    for x in range(-1600, -800, 100):
        p, fh, act = probe_floor(float(x), -1000.0, float(z))
        if fh > -3000:
            row.append(f"{x}:{int(fh)}")
    if row:
        print(f"  z={z}: " + " ".join(row))

# 2. Check why (357,-1116,3929) is special!
print("\n=== Fine scan near (357, 3929) at y=-1100 ===")
for z in (3850, 3900, 3920, 3929, 3950, 4000):
    for x in (300, 340, 357, 370, 400):
        p, fh, act = probe_floor(float(x), -1100.0, float(z))
        if abs(p[0]-x) > 1 or abs(p[2]-z) > 1 or fh > -2000:
            print(f"  in=({x},{z}) -> pos=({p[0]:.1f},{p[1]:.1f},{p[2]:.1f}) fh={fh:.1f} act=0x{act:x}")

# 3. Test TRIPLE_JUMP & DOUBLE_JUMP+BRAKE+JUMP_KICK from (357, -1116, 3929) at yaw=-10788!
# NOTE: Why did TRIPLE_JUMP get 0x8a7 earlier? Let's print frame 0..5!
def stick_for_yaw(desired_yaw, lak_yaw, mag=127):
    diff = (desired_yaw - lak_yaw) * math.pi / 32768.0
    return max(-128, min(127, int(round(mag * math.sin(diff))))), max(-128, min(127, int(round(-mag * math.cos(diff)))))

def run_jump(act_id, vy0, fv0, x0, y0, z0, yaw_s16, brake_at=None, kick_at=None, verbose=False):
    jp_gen.copy_to(st, g)
    sj.refresh_base()
    base = sj.base
    m = jp_core.JP["gMarioStates"]
    yr = yaw_s16 * math.pi / 32768.0
    ctypes.c_float.from_address(base + m + 0x3c).value = x0
    ctypes.c_float.from_address(base + m + 0x40).value = y0
    ctypes.c_float.from_address(base + m + 0x44).value = z0
    ctypes.c_float.from_address(base + m + 0x48).value = fv0 * math.sin(yr)
    ctypes.c_float.from_address(base + m + 0x4c).value = vy0
    ctypes.c_float.from_address(base + m + 0x50).value = fv0 * math.cos(yr)
    ctypes.c_float.from_address(base + m + 0x54).value = fv0
    ctypes.c_int16.from_address(base + m + 0x2e).value = yaw_s16
    ctypes.c_uint32.from_address(base + m + 0x0c).value = act_id
    ctypes.c_uint16.from_address(base + m + 0x18).value = 0
    ctypes.c_uint16.from_address(base + m + 0x1a).value = 0
    best = (99999.0, 0, None, None, 0.0)
    for f in range(1, 65):
        if brake_at is not None and f >= brake_at and (kick_at is None or f < kick_at):
            sx, sy = stick_for_yaw(yaw_s16 + 32768, sj.lakitu_yaw)
            btn = 0x8000
        elif kick_at is not None and f == kick_at:
            sx, sy = stick_for_yaw(yaw_s16, sj.lakitu_yaw)
            btn = 0xc000
        else:
            sx, sy = stick_for_yaw(yaw_s16, sj.lakitu_yaw)
            btn = 0x8000
        g.step_game(GamePad(btn, sx, sy))
        p = sj.pos
        fh = ctypes.c_float.from_address(base + m + 0x70).value
        if verbose and f <= 6 or (verbose and f in (30, 35, 40, 45)):
            print(f"    f={f:2d} pos=({p[0]:7.1f},{p[1]:7.1f},{p[2]:7.1f}) fv={sj.fvel:5.1f} vy={sj.vel[1]:5.1f} fh={fh:6.1f} act=0x{sj.action:x}")
        d = math.hypot(p[0] - (-1205.1), p[2] - 4619.0)
        if p[1] >= -1260 and d < best[0]:
            best = (d, f, (round(p[0],1), round(p[1],1), round(p[2],1)), hex(sj.action), round(sj.fvel,1))
        if p[0] <= -1180 and p[1] >= -1260 and fh > -1200 and (p[1] <= fh + 5 or sj.action in (0x04000471, 0x00800380, 0x0c400201, 0x04000472, 0x04000473, 0x00000470, 0x08000239)):
            return ("LAND!", f, (round(p[0],1), round(p[1],1), round(p[2],1)), hex(sj.action), round(sj.fvel,1))
        if p[1] < -1400:
            break
    return ("MISS", best)

print("\n=== Debug TRIPLE_JUMP from (357,-1116,3929) yaw=-10788 ===")
print(run_jump(0x01000882, 69.0, 46.0, 357.0, -1116.0, 3929.0, -10788, verbose=True))

print("\n=== Debug TRIPLE_JUMP from (360,-1116,3920) yaw=-12046 ===")
for fv0 in (40.0, 44.0, 46.0, 48.0):
    print(f"  TJ fv0={fv0}:", run_jump(0x01000882, 69.0, fv0, 360.0, -1116.0, 3920.0, -12046))

print("\n=== DOUBLE_JUMP + BRAKE + JUMP_KICK from (357,-1116,3929) yaw=-10788 ===")
for fv0 in (36.0, 38.4, 39.5, 41.1):
    vy0 = 52.0 + fv0 * 0.25
    best_r = None
    for b_at in (22, 24, 26, 27, 28):
        for k_at in range(b_at+2, b_at+9):
            r = run_jump(0x03000881, vy0, fv0, 357.0, -1116.0, 3929.0, -10788, brake_at=b_at, kick_at=k_at)
            if r[0] == "LAND!":
                best_r = (b_at, k_at, r)
                break
            if best_r is None or r[1][0] < best_r[2][1][0]:
                best_r = (b_at, k_at, r)
        if best_r and best_r[2][0] == "LAND!":
            break
    print(f"  DJ fv0={fv0:4.1f}: brake={best_r[0]} kick={best_r[1]} -> {best_r[2]}")
