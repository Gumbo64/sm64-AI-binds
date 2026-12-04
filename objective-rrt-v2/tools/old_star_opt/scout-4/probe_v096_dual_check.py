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
st134 = jp_gen.copy(g)

def stick_for_yaw(desired_yaw, lak_yaw, mag=127):
    diff = (desired_yaw - lak_yaw) * math.pi / 32768.0
    return max(-128, min(127, int(round(mag * math.sin(diff))))), max(-128, min(127, int(round(-mag * math.cos(diff)))))

# 1. Check x0=395..420 for TJ -> Frame-1 DIVE with fv_djl=37..40.5!
print("=== Check x0=395..420 TJ -> Frame-1 DIVE min fv_djl ===")
for fv_djl in (37.0, 38.0, 39.0, 39.5, 40.0):
    hit = None
    for x0 in (396.0, 400.0, 404.0, 408.0, 412.0, 416.0, 420.0):
        for ys in range(-11700, -12100, -50):
            jp_gen.copy_to(st134, g); sj.refresh_base()
            base = sj.base; m = jp_core.JP["gMarioStates"]
            yr = ys * math.pi / 32768.0
            ctypes.c_float.from_address(base + m + 0x3c).value = x0
            ctypes.c_float.from_address(base + m + 0x40).value = -1116.0
            ctypes.c_float.from_address(base + m + 0x44).value = 3929.0
            ctypes.c_float.from_address(base + m + 0x48).value = fv_djl * math.sin(yr)
            ctypes.c_float.from_address(base + m + 0x4c).value = 0.0
            ctypes.c_float.from_address(base + m + 0x50).value = fv_djl * math.cos(yr)
            ctypes.c_float.from_address(base + m + 0x54).value = fv_djl
            ctypes.c_int16.from_address(base + m + 0x2e).value = ys
            ctypes.c_uint32.from_address(base + m + 0x0c).value = 0x04000472
            ctypes.c_uint16.from_address(base + m + 0x18).value = 0
            ctypes.c_uint16.from_address(base + m + 0x1a).value = 0
            sx, sy = stick_for_yaw(ys, sj.lakitu_yaw)
            g.step_game(GamePad(0x8000, sx, sy))
            if sj.action != 0x01000882: continue
            g.step_game(GamePad(0xc000, sx, sy))
            for f in range(2, 40):
                g.step_game(GamePad(0x8000, sx, sy))
                p = sj.pos
                fh = ctypes.c_float.from_address(base + m + 0x70).value
                if p[0] <= -1200 and fh > -1200 and p[1] <= fh + 5:
                    hit = (x0, ys, f, (round(p[0],1), round(p[1],1), round(p[2],1)), round(sj.fvel,1))
                    break
                if p[1] < -1250 or sj.action == 0x10208b0: break
            if hit: break
        if hit: break
    print(f"  fv_djl={fv_djl:4.1f}: {hit}")

# 2. Check eastern boundary of y=-1116 platform for z=3200..3950!
print("\n=== Eastern edge of y=-1116 platform (z=3200..3950) ===")
for z in range(3200, 4000, 100):
    ok = []
    for x in range(840, 1000, 20):
        jp_gen.copy_to(st134, g); sj.refresh_base()
        base = sj.base; m = jp_core.JP["gMarioStates"]
        ctypes.c_float.from_address(base + m + 0x3c).value = float(x)
        ctypes.c_float.from_address(base + m + 0x40).value = -1100.0
        ctypes.c_float.from_address(base + m + 0x44).value = float(z)
        ctypes.c_float.from_address(base + m + 0x48).value = 0.0
        ctypes.c_float.from_address(base + m + 0x4c).value = 0.0
        ctypes.c_float.from_address(base + m + 0x50).value = 0.0
        ctypes.c_float.from_address(base + m + 0x54).value = 0.0
        ctypes.c_uint32.from_address(base + m + 0x0c).value = 0x0100088c
        g.step_game(GamePad(0, 0, 0))
        fh = ctypes.c_float.from_address(base + m + 0x70).value
        if fh > -1200 and abs(sj.pos[0] - x) < 1: ok.append(x)
    print(f"  z={z}: free x up to {max(ok) if ok else None}")

# 3. Check Wall-Kick Maze / Big House shortcut around (-543, -2959, 6561) -> (-1200, -1935, 6400)!
print("\n=== Check RR Wall-Kick Maze / Big House area (x=-1000..1000, z=6200..6800, probe y=-1800 and y=-2500) ===")
for py in (-1800.0, -2500.0):
    print(f"  -- probe y={py:.0f} --")
    for z in (6300, 6500, 6700):
        row = []
        for x in range(-1000, 1050, 200):
            jp_gen.copy_to(st134, g); sj.refresh_base()
            base = sj.base; m = jp_core.JP["gMarioStates"]
            ctypes.c_float.from_address(base + m + 0x3c).value = float(x)
            ctypes.c_float.from_address(base + m + 0x40).value = py
            ctypes.c_float.from_address(base + m + 0x44).value = float(z)
            ctypes.c_float.from_address(base + m + 0x48).value = 0.0
            ctypes.c_float.from_address(base + m + 0x4c).value = 0.0
            ctypes.c_float.from_address(base + m + 0x50).value = 0.0
            ctypes.c_float.from_address(base + m + 0x54).value = 0.0
            ctypes.c_uint32.from_address(base + m + 0x0c).value = 0x0100088c
            g.step_game(GamePad(0, 0, 0))
            fh = ctypes.c_float.from_address(base + m + 0x70).value
            if fh > -4000: row.append(f"{x}:{int(fh)}")
        print(f"    z={z}: " + " ".join(row))
