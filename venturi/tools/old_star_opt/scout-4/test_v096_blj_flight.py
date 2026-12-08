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
# Advance along US V099 to k=125
for k in range(125): g.step_game(us_pads[119044 + k])
st125 = jp_gen.copy(g)

# 1. Fine map of floor & ceiling around x=4150..4300, z=1850..2350!
print("=== Fine floor map around (4212, -1833, 1850..2350) ===")
for z in range(1850, 2360, 50):
    row = []
    for x in range(4180, 4260, 10):
        jp_gen.copy_to(st125, g); sj.refresh_base()
        base = sj.base; m = jp_core.JP["gMarioStates"]
        ctypes.c_float.from_address(base + m + 0x3c).value = float(x)
        ctypes.c_float.from_address(base + m + 0x40).value = -1750.0
        ctypes.c_float.from_address(base + m + 0x44).value = float(z)
        ctypes.c_float.from_address(base + m + 0x48).value = 0.0
        ctypes.c_float.from_address(base + m + 0x4c).value = 0.0
        ctypes.c_float.from_address(base + m + 0x50).value = 0.0
        ctypes.c_float.from_address(base + m + 0x54).value = 0.0
        ctypes.c_uint32.from_address(base + m + 0x0c).value = 0x0100088c
        g.step_game(GamePad(0, 0, 0))
        fh = ctypes.c_float.from_address(base + m + 0x70).value
        row.append(f"{x}:{int(fh)}")
    print(f"  z={z}: " + " ".join(row))

# 2. Check flight from (4212, -1833, 2191) with ACT_LONG_JUMP at fv = -200..-400 and face_yaw = +22500..+24500!
# Does Mario clear ALL walls/obstacles in the air and land cleanly on (-1400, -1729, 6000) or (-1200, -1935, 6400) or (600, -1667, 6400)?!
print("\n=== Flight test: ACT_LONG_JUMP from (4212, -1833, 2191) at face_yaw=+22000..+25800, fv=-180..-420 ===")
def stick_for_yaw(desired_yaw, lak_yaw, mag=127):
    diff = (desired_yaw - lak_yaw) * math.pi / 32768.0
    return max(-128, min(127, int(round(mag * math.sin(diff))))), max(-128, min(127, int(round(-mag * math.cos(diff)))))

for fy in (22500, 22715, 23000, 23383, 23800, 24500, 25477):
    hits = []
    for fv0 in (-160.0, -200.0, -240.0, -280.0, -320.0, -360.0, -400.0):
        jp_gen.copy_to(st125, g); sj.refresh_base()
        base = sj.base; m = jp_core.JP["gMarioStates"]
        yr = fy * math.pi / 32768.0
        ctypes.c_float.from_address(base + m + 0x3c).value = 4212.0
        ctypes.c_float.from_address(base + m + 0x40).value = -1833.0
        ctypes.c_float.from_address(base + m + 0x44).value = 2191.0
        ctypes.c_float.from_address(base + m + 0x48).value = fv0 * math.sin(yr)
        ctypes.c_float.from_address(base + m + 0x4c).value = 30.0
        ctypes.c_float.from_address(base + m + 0x50).value = fv0 * math.cos(yr)
        ctypes.c_float.from_address(base + m + 0x54).value = fv0
        ctypes.c_int16.from_address(base + m + 0x2e).value = fy
        ctypes.c_uint32.from_address(base + m + 0x0c).value = 0x03000888 # ACT_LONG_JUMP
        for f in range(1, 45):
            # Hold stick slightly forward (braking negative speed) or neutral
            g.step_game(GamePad(0, 0, 0))
            p = sj.pos
            fh = ctypes.c_float.from_address(base + m + 0x70).value
            if sj.action != 0x03000888:
                if p[0] < 1000 and p[2] > 4500 and p[1] > -2100:
                    hits.append((fv0, f, (round(p[0],0), round(p[1],0), round(p[2],0)), hex(sj.action), round(sj.fvel,1)))
                break
    if hits:
        print(f"  face_yaw={fy}: LANDED!! {hits[:4]}")
    else:
        print(f"  face_yaw={fy}: no direct hit (check neutral)")

# 3. CRITICAL: Can you ACTUALLY BLJ on the x=4213 (-1860 -> -1833) step at face_yaw = +22715 (or on ANY step at (4212, 1900..2250))?!
# Check what happens when Mario stands at (4215, -1860, 2100) facing +22715 with fv=-20 and presses Z+A!
print("\n=== CRITICAL: Test BLJ hop on x=4213 step at face_yaw=+22715 ===")
for x_st in (4213.5, 4215.0, 4220.0, 4230.0):
    jp_gen.copy_to(st125, g); sj.refresh_base()
    base = sj.base; m = jp_core.JP["gMarioStates"]
    fy = 22715; yr = fy * math.pi / 32768.0
    ctypes.c_float.from_address(base + m + 0x3c).value = x_st
    ctypes.c_float.from_address(base + m + 0x40).value = -1860.0
    ctypes.c_float.from_address(base + m + 0x44).value = 2050.0
    ctypes.c_float.from_address(base + m + 0x48).value = -25.0 * math.sin(yr)
    ctypes.c_float.from_address(base + m + 0x4c).value = 0.0
    ctypes.c_float.from_address(base + m + 0x50).value = -25.0 * math.cos(yr)
    ctypes.c_float.from_address(base + m + 0x54).value = -25.0
    ctypes.c_int16.from_address(base + m + 0x2e).value = fy
    ctypes.c_uint32.from_address(base + m + 0x0c).value = 0x00000479 # ACT_LONG_JUMP_LAND
    g.step_game(GamePad(0x2000, 0, 0)) # release A
    g.step_game(GamePad(0xa000, 0, 0)) # press Z+A!
    p = sj.pos
    fh = ctypes.c_float.from_address(base + m + 0x70).value
    print(f"  x_st={x_st}: after Z+A -> pos=({p[0]:.1f},{p[1]:.1f},{p[2]:.1f}) fh={fh:.0f} fv={sj.fvel:.1f} vy={sj.vel[1]:.1f} act=0x{sj.action:x}")
