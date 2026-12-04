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
st140 = jp_gen.copy(g)

def stick_for_yaw(desired_yaw, lak_yaw, mag=127):
    diff = (desired_yaw - lak_yaw) * math.pi / 32768.0
    return max(-128, min(127, int(round(mag * math.sin(diff))))), max(-128, min(127, int(round(-mag * math.cos(diff)))))

def run_one(x0, fv_g, ys, brake_f, verbose=False):
    jp_gen.copy_to(st140, g); sj.refresh_base()
    base = sj.base; m = jp_core.JP["gMarioStates"]
    yr = ys * math.pi / 32768.0
    ctypes.c_float.from_address(base + m + 0x3c).value = x0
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
    if verbose:
        print(f"  f0: pos={tuple(round(v,1) for v in sj.pos)} fv={sj.fvel:.2f} vy={sj.vel[1]:.1f} yaw={sj.yaw} act=0x{sj.action:x}")
    kicked = False
    best = None
    for f in range(1, 55):
        if not kicked and f >= brake_f:
            if sj.fvel <= 28.5:
                sx, sy = stick_for_yaw(ys, sj.lakitu_yaw)
                btn = 0xc000
                kicked = True
            else:
                sx, sy = stick_for_yaw(ys + 32768, sj.lakitu_yaw)
                btn = 0x8000
        elif kicked:
            # Steer slightly north-west with max sideways speed!
            sx, sy = stick_for_yaw(ys - 2000, sj.lakitu_yaw)
            btn = 0x8000
        else:
            sx, sy = stick_for_yaw(ys, sj.lakitu_yaw)
            btn = 0x8000
        g.step_game(GamePad(btn, sx, sy))
        p = sj.pos
        fh = ctypes.c_float.from_address(base + m + 0x70).value
        if verbose and (f <= 4 or f in (brake_f, brake_f+5, brake_f+6, 45, 46, 47, 48)):
            print(f"  f={f:2d}: pos=({p[0]:7.1f},{p[1]:7.1f},{p[2]:7.1f}) fv={sj.fvel:5.2f} vy={sj.vel[1]:5.1f} fh={fh:6.0f} act=0x{sj.action:x}")
        if p[0] <= -1195 and fh > -1200 and p[1] <= fh + 5:
            return ("LAND!", f, (round(p[0],1), round(p[1],1), round(p[2],1)), hex(sj.action), round(sj.fvel,1))
        if p[1] >= -1260 and (best is None or p[0] < best[0]):
            best = (p[0], f, (round(p[0],1), round(p[1],1), round(p[2],1)), hex(sj.action), round(sj.fvel,1), round(fh,0))
        if p[1] < -1350:
            break
    return ("MISS", best)

print("=== Verbose x0=395 fv_g=51.8 ys=-12000 ===")
print(run_one(395.0, 51.8, -12000, 26, verbose=True))

print("\n=== Sweep x0, fv_g, ys ===")
for x0 in (392.0, 396.0, 400.0, 410.0, 420.0):
    for fv_g in (51.0, 51.5, 52.0, 52.5, 53.0):
        found = None
        for ys in (-11200, -11600, -12000, -12200, -12400):
            for bf in (23, 24, 25, 26, 27, 28):
                r = run_one(x0, fv_g, ys, bf)
                if r[0] == "LAND!":
                    found = (ys, bf, r); break
            if found: break
        if found:
            print(f"  x0={x0:.0f} fv_g={fv_g:.1f}: LANDED!! ys={found[0]} bf={found[1]} -> {found[2]}")
            break
