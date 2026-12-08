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
for k in range(134):
    g.step_game(us_pads[116447 + k])
st134 = jp_gen.copy(g)

def stick_for_yaw(desired_yaw, lak_yaw, mag=127):
    diff = (desired_yaw - lak_yaw) * math.pi / 32768.0
    return max(-128, min(127, int(round(mag * math.sin(diff))))), max(-128, min(127, int(round(-mag * math.cos(diff)))))

# 1. Check Path A: starting ACT_FORWARD_ROLLOUT from (870, -1116, 3750..3929) at yaw=-11600
# Wait: how far west does 16f of ACT_FORWARD_ROLLOUT + 10f of ACT_JUMP_KICK travel with max +X sideways?
print("=== Path A: Distance test along z=3929 wall at yaw=-11600 ===")
for x_start in (870.0, 950.0, 1050.0, 1150.0):
    jp_gen.copy_to(st134, g); sj.refresh_base()
    base = sj.base; m = jp_core.JP["gMarioStates"]
    ys = -11600; yr = ys * math.pi / 32768.0
    ctypes.c_float.from_address(base + m + 0x3c).value = x_start
    ctypes.c_float.from_address(base + m + 0x40).value = -1116.0
    ctypes.c_float.from_address(base + m + 0x44).value = 3900.0
    ctypes.c_float.from_address(base + m + 0x48).value = 48.2 * math.sin(yr)
    ctypes.c_float.from_address(base + m + 0x4c).value = 0.0
    ctypes.c_float.from_address(base + m + 0x50).value = 48.2 * math.cos(yr)
    ctypes.c_float.from_address(base + m + 0x54).value = 48.2
    ctypes.c_int16.from_address(base + m + 0x2e).value = ys
    ctypes.c_uint32.from_address(base + m + 0x0c).value = 0x010008a6
    ctypes.c_uint16.from_address(base + m + 0x18).value = 0
    ctypes.c_uint16.from_address(base + m + 0x1a).value = 0
    for f in range(20):
        if sj.action != 0x010008a6: break
        sx, sy = stick_for_yaw(ys + 2000, sj.lakitu_yaw) # slight +X sideways while keeping +0.15/f!
        g.step_game(GamePad(0x8000, sx, sy))
    after_ro = (round(sj.pos[0],1), round(sj.pos[2],1), round(sj.fvel,2), hex(sj.action))
    # Do 1 ACT_JUMP_KICK
    sx, sy = stick_for_yaw(ys, sj.lakitu_yaw, mag=55)
    g.step_game(GamePad(0xc000, sx, sy))
    for f in range(15):
        if sj.action != 0x018008ac: break
        sx, sy = stick_for_yaw(ys + 2000, sj.lakitu_yaw)
        g.step_game(GamePad(0, sx, sy))
    after_jk = (round(sj.pos[0],1), round(sj.pos[2],1), round(sj.fvel,2), hex(sj.action))
    print(f"  x_start={x_start:6.1f}: after_rollout={after_ro} -> after_jk={after_jk}")

# 2. Check Path B: At (357, 3929) yaw=-8192, what fv_g is needed to LAND on (-1220, -1116, 4650..5200)?
print("\n=== Path B: Min fv_g at (357, -1116, 3929) yaw=-8192 to LAND ===")
for fv_g in (52.0, 54.0, 56.0, 58.0, 60.0):
    found = None
    best = None
    for djd in (-3000, -4500, -6000, -7500):
        for bat in (25, 27, 29, 31):
            for jkd in (-9000, -11000, -13000):
                jp_gen.copy_to(st134, g); sj.refresh_base()
                base = sj.base; m = jp_core.JP["gMarioStates"]
                ys = -8192; yr = ys * math.pi / 32768.0
                ctypes.c_float.from_address(base + m + 0x3c).value = 357.0
                ctypes.c_float.from_address(base + m + 0x40).value = -1116.0
                ctypes.c_float.from_address(base + m + 0x44).value = 3929.0
                ctypes.c_float.from_address(base + m + 0x48).value = fv_g * math.sin(yr)
                ctypes.c_float.from_address(base + m + 0x4c).value = 0.0
                ctypes.c_float.from_address(base + m + 0x50).value = fv_g * math.cos(yr)
                ctypes.c_float.from_address(base + m + 0x54).value = fv_g
                ctypes.c_int16.from_address(base + m + 0x2e).value = ys
                ctypes.c_uint32.from_address(base + m + 0x0c).value = 0x04000471
                ctypes.c_uint16.from_address(base + m + 0x18).value = 0
                ctypes.c_uint16.from_address(base + m + 0x1a).value = 0
                sx, sy = stick_for_yaw(ys, sj.lakitu_yaw)
                g.step_game(GamePad(0x8000, sx, sy))
                kicked = False
                for f in range(1, 60):
                    if not kicked and f >= bat:
                        if sj.fvel <= 28.5:
                            sx, sy = stick_for_yaw(ys + jkd, sj.lakitu_yaw)
                            btn = 0xc000; kicked = True
                        else:
                            sx, sy = stick_for_yaw(ys + 32768, sj.lakitu_yaw)
                            btn = 0x8000
                    elif kicked:
                        sx, sy = stick_for_yaw(ys + jkd, sj.lakitu_yaw)
                        btn = 0x8000
                    else:
                        sx, sy = stick_for_yaw(ys + djd, sj.lakitu_yaw)
                        btn = 0x8000
                    g.step_game(GamePad(btn, sx, sy))
                    p = sj.pos
                    fh = ctypes.c_float.from_address(base + m + 0x70).value
                    if p[0] <= -1195 and fh > -1200 and p[1] <= fh + 5:
                        found = (djd, bat, jkd, f, (round(p[0],1), round(p[1],1), round(p[2],1)), hex(sj.action), round(sj.fvel,1))
                        break
                    if p[1] >= -1260 and (best is None or p[0] < best[0]):
                        best = (p[0], f, (round(p[0],1), round(p[1],1), round(p[2],1)), round(sj.fvel,1))
                    if p[1] < -1350: break
                if found: break
            if found: break
        if found: break
    print(f"  fv_g={fv_g:.1f}: {'LAND! '+str(found) if found else 'miss '+str(best)}")

# 3. Also check Path C: What floor/platforms exist around x=850..1600, z=2800..4000?
print("\n=== Path C: Eastern platform floor map (x=800..1500, z=2800..4000) ===")
for z in range(2800, 4050, 200):
    row = []
    for x in range(800, 1550, 100):
        jp_gen.copy_to(st134, g); sj.refresh_base()
        base = sj.base; m = jp_core.JP["gMarioStates"]
        ctypes.c_float.from_address(base + m + 0x3c).value = float(x)
        ctypes.c_float.from_address(base + m + 0x40).value = -1000.0
        ctypes.c_float.from_address(base + m + 0x44).value = float(z)
        ctypes.c_float.from_address(base + m + 0x48).value = 0.0
        ctypes.c_float.from_address(base + m + 0x4c).value = 0.0
        ctypes.c_float.from_address(base + m + 0x50).value = 0.0
        ctypes.c_float.from_address(base + m + 0x54).value = 0.0
        ctypes.c_uint32.from_address(base + m + 0x0c).value = 0x0100088c
        g.step_game(GamePad(0, 0, 0))
        fh = ctypes.c_float.from_address(base + m + 0x70).value
        if fh > -3000: row.append(f"{x}:{int(fh)}")
    print(f"  z={z}: " + " ".join(row))
