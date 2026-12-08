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
st145 = jp_gen.copy(g)

def stick_for_yaw(desired_yaw, lak_yaw, mag=127):
    diff = (desired_yaw - lak_yaw) * math.pi / 32768.0
    return max(-128, min(127, int(round(mag * math.sin(diff))))), max(-128, min(127, int(round(-mag * math.cos(diff)))))

# 1. Check landing platform southern extent (z=4600..6000)
print("=== Landing platform eastern edge z=4600..5800 ===")
for z in range(4600, 5850, 100):
    best_x = None
    for x in range(-1000, -1600, -20):
        jp_gen.copy_to(st145, g); sj.refresh_base()
        base = sj.base; m = jp_core.JP["gMarioStates"]
        ctypes.c_float.from_address(base + m + 0x3c).value = float(x)
        ctypes.c_float.from_address(base + m + 0x40).value = -1050.0
        ctypes.c_float.from_address(base + m + 0x44).value = float(z)
        ctypes.c_float.from_address(base + m + 0x48).value = 0.0
        ctypes.c_float.from_address(base + m + 0x4c).value = 0.0
        ctypes.c_float.from_address(base + m + 0x50).value = 0.0
        ctypes.c_float.from_address(base + m + 0x54).value = 0.0
        ctypes.c_uint32.from_address(base + m + 0x0c).value = 0x0100088c
        g.step_game(GamePad(0, 0, 0))
        fh = ctypes.c_float.from_address(base + m + 0x70).value
        if fh > -1200:
            best_x = (x, fh); break
    if best_x:
        print(f"  z={z}: x={best_x[0]} fh={best_x[1]:.0f} (dist from (357,3929)={math.hypot(best_x[0]-357, z-3929):.0f}u)")

# 2. Test full corner speed build (ACT_FORWARD_ROLLOUT -> N x ACT_JUMP_KICK -> ACT_DOUBLE_JUMP -> BRAKE -> ACT_JUMP_KICK)
# ALL with yaw=-8192 on JP!
def test_full_corner(n_kicks=1, dj_dyaw=-4000, brake_at=26, kick_at=32, jk_dyaw=-10000):
    jp_gen.copy_to(st145, g); sj.refresh_base()
    base = sj.base; m = jp_core.JP["gMarioStates"]
    yaw = -8192
    yr = yaw * math.pi / 32768.0
    ctypes.c_float.from_address(base + m + 0x3c).value = 357.0
    ctypes.c_float.from_address(base + m + 0x40).value = -996.0
    ctypes.c_float.from_address(base + m + 0x44).value = 3929.0
    ctypes.c_float.from_address(base + m + 0x48).value = 49.3 * math.sin(yr)
    ctypes.c_float.from_address(base + m + 0x4c).value = -10.0
    ctypes.c_float.from_address(base + m + 0x50).value = 49.3 * math.cos(yr)
    ctypes.c_float.from_address(base + m + 0x54).value = 49.3
    ctypes.c_int16.from_address(base + m + 0x2e).value = yaw
    ctypes.c_uint32.from_address(base + m + 0x0c).value = 0x010008a6

    # Fall to ACT_FREEFALL_LAND_STOP (0xc000232)
    f_tot = 0
    while sj.action == 0x010008a6 and f_tot < 20:
        sx, sy = stick_for_yaw(yaw, sj.lakitu_yaw)
        g.step_game(GamePad(0, sx, sy))
        f_tot += 1

    # Do n_kicks of ACT_JUMP_KICK at corner to charge fv and get ACT_FREEFALL_LAND!
    for ki in range(n_kicks):
        # Press A+B (0xc000) with small stick to stay at yaw=-8192
        sx, sy = stick_for_yaw(yaw, sj.lakitu_yaw, mag=55)
        g.step_game(GamePad(0xc000, sx, sy))
        f_tot += 1
        while sj.action == 0x018008ac and f_tot < 120:
            sx, sy = stick_for_yaw(yaw, sj.lakitu_yaw, mag=127)
            g.step_game(GamePad(0, sx, sy))
            f_tot += 1

    launch_state = (f_tot, round(sj.fvel,2), hex(sj.action), sj.yaw)
    # Launch ACT_DOUBLE_JUMP! Press A with stick at yaw=-8192 on launch frame so faceAngle stays -8192!
    sx, sy = stick_for_yaw(yaw, sj.lakitu_yaw, mag=127)
    g.step_game(GamePad(0x8000, sx, sy))
    f_tot += 1
    dj_f1 = (round(sj.pos[0],1), round(sj.pos[1],1), round(sj.pos[2],1), round(sj.fvel,2), hex(sj.action), sj.yaw)

    best = None
    for f in range(1, 65):
        if f >= brake_at and f < kick_at:
            sx, sy = stick_for_yaw(sj.yaw + 32768, sj.lakitu_yaw, mag=127)
            btn = 0x8000
        elif f == kick_at:
            sx, sy = stick_for_yaw(sj.yaw + jk_dyaw, sj.lakitu_yaw, mag=127)
            btn = 0xc000
        elif f > kick_at:
            sx, sy = stick_for_yaw(sj.yaw + jk_dyaw, sj.lakitu_yaw, mag=127)
            btn = 0x8000
        else:
            sx, sy = stick_for_yaw(sj.yaw + dj_dyaw, sj.lakitu_yaw, mag=127)
            btn = 0x8000
        g.step_game(GamePad(btn, sx, sy))
        f_tot += 1
        p = sj.pos
        fh = ctypes.c_float.from_address(base + m + 0x70).value
        act = sj.action
        if p[0] <= -1195 and fh > -1200 and p[1] <= fh + 5:
            return ("LAND!", f_tot, launch_state, dj_f1, (round(p[0],1), round(p[1],1), round(p[2],1)), hex(act), round(sj.fvel,1))
        if p[1] >= -1260:
            if best is None or p[0] < best[0]:
                best = (p[0], f, (round(p[0],1), round(p[1],1), round(p[2],1)), hex(act), round(sj.fvel,1), round(fh,1))
        if p[1] < -1400:
            break
    return ("MISS", f_tot, launch_state, dj_f1, best)

print("\n=== Testing 100% JP-Legal Corner Jump (yaw=-8192) ===")
for nk in (1, 2, 3, 4):
    found = None
    best_m = None
    for djd in (-2500, -4000, -5500, -7000):
        for bat in (24, 26, 28, 30):
            for kat in (bat+4, bat+5, bat+6):
                for jkd in (-6000, -9000, -11000):
                    r = test_full_corner(nk, djd, bat, kat, jkd)
                    if r[0] == "LAND!":
                        found = (djd, bat, kat, jkd, r); break
                    if r[4] is not None and (best_m is None or r[4][0] < best_m[4][4][0]):
                        best_m = (djd, bat, kat, jkd, r)
                if found: break
            if found: break
        if found: break
    if found:
        print(f"  n_kicks={nk}: LANDED!! params={found[:4]} -> {found[4]}")
    else:
        print(f"  n_kicks={nk}: miss -> params={best_m[:4]} -> {best_m[4]}")
