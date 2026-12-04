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

def stick_for_yaw(desired_yaw, lak_yaw, mag=127):
    diff = (desired_yaw - lak_yaw) * math.pi / 32768.0
    return max(-128, min(127, int(round(mag * math.sin(diff))))), max(-128, min(127, int(round(-mag * math.cos(diff)))))

# Test 1: TRIPLE_JUMP from (445..465, -1116, 3855..3880) aiming at (-1215, 4635) (south of the z=4569 wall!)
# Note: also test pressing B (dive) near the end, AND test LEDGE_GRAB (0x08000388)!
def sim_tj(fv0, x0, z0, target_z=4640.0, dive_at=None, air_yaw_bias=0):
    jp_gen.copy_to(st, g)
    sj.refresh_base()
    base = sj.base
    m = jp_core.JP["gMarioStates"]
    dx, dz = -1215.0 - x0, target_z - z0
    ys = int(round(math.atan2(dx, dz) * 32768.0 / math.pi))
    yr = ys * math.pi / 32768.0
    ctypes.c_float.from_address(base + m + 0x3c).value = x0
    ctypes.c_float.from_address(base + m + 0x40).value = -1116.0
    ctypes.c_float.from_address(base + m + 0x44).value = z0
    ctypes.c_float.from_address(base + m + 0x48).value = fv0 * math.sin(yr)
    ctypes.c_float.from_address(base + m + 0x4c).value = 69.0
    ctypes.c_float.from_address(base + m + 0x50).value = fv0 * math.cos(yr)
    ctypes.c_float.from_address(base + m + 0x54).value = fv0
    ctypes.c_int16.from_address(base + m + 0x2e).value = ys
    ctypes.c_uint32.from_address(base + m + 0x0c).value = 0x01000882
    ctypes.c_uint16.from_address(base + m + 0x18).value = 0
    ctypes.c_uint16.from_address(base + m + 0x1a).value = 0
    best = None
    for f in range(1, 55):
        sx, sy = stick_for_yaw(ys + air_yaw_bias, sj.lakitu_yaw)
        btn = 0x4000 if (dive_at is not None and f == dive_at) else 0x8000
        g.step_game(GamePad(btn, sx, sy))
        p = sj.pos
        fh = ctypes.c_float.from_address(base + m + 0x70).value
        act = sj.action
        if act in (0x08000388, 0x00800388, 0x04000471, 0x04000472, 0x04000473, 0x00000470, 0x00000478, 0x00000479, 0x00880456, 0x08000239) or (p[0] <= -1200 and fh > -1200 and p[1] <= fh + 5):
            return ("SUCCESS!", f, (round(p[0],1), round(p[1],1), round(p[2],1)), hex(act), round(sj.fvel,1), round(fh,1))
        if p[1] >= -1260:
            if best is None or p[0] < best[0]:
                best = (p[0], f, (round(p[0],1), round(p[1],1), round(p[2],1)), hex(act), round(sj.fvel,1), round(fh,1))
        if p[1] < -1400 or act == 0x10208b0:
            break
    return ("MISS", best)

print("=== TRIPLE_JUMP aiming south of z=4569 (target_z=4640..4700) ===")
for fv0 in (44.0, 45.0, 46.0, 47.0, 48.0):
    found = None
    for x0, z0 in [(430.0, 3880.0), (440.0, 3875.0), (450.0, 3865.0), (460.0, 3860.0)]:
        for tz in (4630.0, 4660.0, 4700.0):
            for da in (None, 32, 34, 35, 36):
                r = sim_tj(fv0, x0, z0, tz, da)
                if r[0] == "SUCCESS!":
                    found = (x0, z0, tz, da, r); break
            if found: break
        if found: break
    if found:
        print(f"  TJ fv0={fv0}: HIT! x0={found[0]} z0={found[1]} tz={found[2]} dive={found[3]} -> {found[4]}")
    else:
        r = sim_tj(fv0, 450.0, 3865.0, 4660.0, None)
        print(f"  TJ fv0={fv0}: miss -> {r}")

# Test 2: DOUBLE_JUMP (fv0=38.4, 39.0, 40.0) + BRAKE + JUMP_KICK aiming at target_z=4640..4700!
# Note: in DOUBLE_JUMP, holding stick perpendicular/slightly angled increases air speed!
def sim_dj(fv0, x0, z0, target_z, brake_at, kick_at):
    jp_gen.copy_to(st, g)
    sj.refresh_base()
    base = sj.base
    m = jp_core.JP["gMarioStates"]
    dx, dz = -1215.0 - x0, target_z - z0
    ys = int(round(math.atan2(dx, dz) * 32768.0 / math.pi))
    yr = ys * math.pi / 32768.0
    vy0 = 52.0 + (fv0 / 0.8) * 0.25
    ctypes.c_float.from_address(base + m + 0x3c).value = x0
    ctypes.c_float.from_address(base + m + 0x40).value = -1116.0
    ctypes.c_float.from_address(base + m + 0x44).value = z0
    ctypes.c_float.from_address(base + m + 0x48).value = fv0 * math.sin(yr)
    ctypes.c_float.from_address(base + m + 0x4c).value = vy0
    ctypes.c_float.from_address(base + m + 0x50).value = fv0 * math.cos(yr)
    ctypes.c_float.from_address(base + m + 0x54).value = fv0
    ctypes.c_int16.from_address(base + m + 0x2e).value = ys
    ctypes.c_uint32.from_address(base + m + 0x0c).value = 0x03000881
    ctypes.c_uint16.from_address(base + m + 0x18).value = 0
    ctypes.c_uint16.from_address(base + m + 0x1a).value = 0
    best = None
    for f in range(1, 65):
        if f >= brake_at and f < kick_at:
            sx, sy = stick_for_yaw(ys + 32768, sj.lakitu_yaw)
            btn = 0x8000
        elif f == kick_at:
            sx, sy = stick_for_yaw(ys, sj.lakitu_yaw)
            btn = 0xc000
        else:
            sx, sy = stick_for_yaw(ys, sj.lakitu_yaw)
            btn = 0x8000
        g.step_game(GamePad(btn, sx, sy))
        p = sj.pos
        fh = ctypes.c_float.from_address(base + m + 0x70).value
        act = sj.action
        if act in (0x08000388, 0x00800388, 0x04000471, 0x04000472, 0x04000473, 0x00000470, 0x00000478, 0x00000479, 0x08000239) or (p[0] <= -1200 and fh > -1200 and p[1] <= fh + 5):
            return ("SUCCESS!", f, (round(p[0],1), round(p[1],1), round(p[2],1)), hex(act), round(sj.fvel,1), round(fh,1))
        if p[1] >= -1260:
            if best is None or p[0] < best[0]:
                best = (p[0], f, (round(p[0],1), round(p[1],1), round(p[2],1)), hex(act), round(sj.fvel,1), round(fh,1))
        if p[1] < -1400 or act == 0x10208b0:
            break
    return ("MISS", best)

print("\n=== DOUBLE_JUMP+BRAKE+KICK aiming south of z=4569 ===")
for fv0 in (38.4, 39.2, 40.0, 41.1):
    found = None
    best_m = None
    for tz in (4630.0, 4660.0, 4700.0):
        for b_at in (24, 25, 26, 27, 28):
            for k_at in range(b_at+3, b_at+8):
                r = sim_dj(fv0, 375.0, 3915.0, tz, b_at, k_at)
                if r[0] == "SUCCESS!":
                    found = (tz, b_at, k_at, r); break
                if r[1] is not None and (best_m is None or r[1][0] < best_m[3][1][0]):
                    best_m = (tz, b_at, k_at, r)
            if found: break
        if found: break
    if found:
        print(f"  DJ fv0={fv0}: HIT! tz={found[0]} b={found[1]} k={found[2]} -> {found[3]}")
    else:
        print(f"  DJ fv0={fv0}: miss -> {best_m}")
