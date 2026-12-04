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
st_entry = jp_gen.copy(g)

# 1. Trace coin100-runner's v096_opt.m64 from L15A1 entry (143102) to star grab!
print("=== coin100-runner v096_opt.m64 trace (every 40f from L15A1 entry) ===")
for k in range(len(jp_pads) - 143102):
    g.step_game(jp_pads[143102 + k])
    if k % 40 == 0 or (sj.stars > 91 and k % 5 == 0):
        p = sj.pos
        print(f"  k={k:4d} L{sj.level}A{sj.area} pos=({p[0]:7.1f},{p[1]:7.1f},{p[2]:7.1f}) fv={sj.fvel:5.1f} act=0x{sj.action:08x} stars={sj.stars}")
    if sj.stars > 91 and sj.action == 0x1302:
        p = sj.pos
        print(f"  STAR DANCE EXIT at k={k:4d} pos=({p[0]:.1f},{p[1]:.1f},{p[2]:.1f})")
        break

# 2. Check US 7310M from k=210 (landing at -1205,-1116,4619) to star grab!
US_ROM = "/workspaces/sm64-combined/sm64-AI-binds/baserom.us.z64"
us_gen = SM64GameGenerator.from_file(US_ROM)
gu = us_gen.create_game()
su = jp_core.FastState(gu, jp_core.US)
for i in range(116447 + 210): gu.step_game(us_pads[i])
print("\n=== US 7310M k=210..360 (from landing at -1205,-1116,4619 to star grab!) ===")
for k in range(210, 365):
    gu.step_game(us_pads[116447 + k])
    if k % 10 == 0 or su.stars > 91 or k in (210, 211, 215, 225, 245, 270, 305, 314):
        p = su.pos
        print(f"  k={k:3d} pos=({p[0]:7.1f},{p[1]:7.1f},{p[2]:7.1f}) fv={su.fvel:5.1f} yaw={su.yaw:6d} act=0x{su.action:08x} stars={su.stars}")
    if su.action == 0x1302:
        break

# 3. Check ALL floors around the RR start platform & swinging platforms (x in [-4000..1500], z in [2800..6800]) at y=-1500 and y=-2600!
jp_gen.copy_to(st_entry, g); sj.refresh_base()
for k in range(130): g.step_game(us_pads[116447 + k])
st130 = jp_gen.copy(g)
print("\n=== Lower floor map (probe y=-1400, x in [-2200..1000], z in [3600..6600]) ===")
for z in range(3600, 6800, 400):
    row = []
    for x in range(-2200, 1100, 300):
        jp_gen.copy_to(st130, g); sj.refresh_base()
        base = sj.base; m = jp_core.JP["gMarioStates"]
        ctypes.c_float.from_address(base + m + 0x3c).value = float(x)
        ctypes.c_float.from_address(base + m + 0x40).value = -1400.0
        ctypes.c_float.from_address(base + m + 0x44).value = float(z)
        ctypes.c_float.from_address(base + m + 0x48).value = 0.0
        ctypes.c_float.from_address(base + m + 0x4c).value = 0.0
        ctypes.c_float.from_address(base + m + 0x50).value = 0.0
        ctypes.c_float.from_address(base + m + 0x54).value = 0.0
        ctypes.c_uint32.from_address(base + m + 0x0c).value = 0x0100088c
        g.step_game(GamePad(0, 0, 0))
        fh = ctypes.c_float.from_address(base + m + 0x70).value
        if fh > -4500: row.append(f"{x}:{int(fh)}")
    if row: print(f"  z={z:4d}: " + " ".join(row))
