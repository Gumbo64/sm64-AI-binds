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
sts = {}
for k in range(138):
    if k >= 122: sts[k] = jp_gen.copy(g)
    g.step_game(us_pads[116447 + k])

# 1. Check REAL-GAMEPAD direct jump from k=123..134 straight to (-400..-600, -2959, 6300..6700)!
print("=== Test 1: Direct jump from k=123..134 to Maze Floor (-400..-700, -2959, 6300..6750)! ===")
def stick_for_yaw(desired_yaw, lak_yaw, mag=127):
    diff = (desired_yaw - lak_yaw) * math.pi / 32768.0
    return max(-128, min(127, int(round(mag * math.sin(diff))))), max(-128, min(127, int(round(-mag * math.cos(diff)))))

hits = []
for k0 in (123, 124, 125, 130, 132):
    for ys in (-6000, -7000, -8000, -9000, -10000):
        for w_f in (0, 2, 4, 6):
            jp_gen.copy_to(sts[k0], g); sj.refresh_base()
            seq = []
            for _ in range(w_f):
                sx, sy = stick_for_yaw(ys, sj.lakitu_yaw)
                p = GamePad(0, sx, sy); g.step_game(p); seq.append(p)
            # Launch JUMP / DOUBLE_JUMP + Frame-1 DIVE (or Long Jump!)
            sx, sy = stick_for_yaw(ys, sj.lakitu_yaw)
            p = GamePad(0x8000, sx, sy); g.step_game(p); seq.append(p)
            p = GamePad(0xc000, sx, sy); g.step_game(p); seq.append(p)
            for f in range(85):
                sx, sy = stick_for_yaw(ys, sj.lakitu_yaw)
                p = GamePad(0x8000, sx, sy); g.step_game(p); seq.append(p)
                pos = sj.pos
                fh = ctypes.c_float.from_address(sj.base + jp_core.JP["gMarioStates"] + 0x70).value
                if -900 <= pos[0] <= -380 and 6250 <= pos[2] <= 6800 and fh > -3100 and pos[1] <= fh + 15:
                    hits.append((k0 + len(seq), k0, ys, w_f, (round(pos[0],1), round(pos[1],1), round(pos[2],1)), round(fh,0), hex(sj.action), round(sj.fvel,1)))
                    break
                if pos[1] < -3200: break
hits.sort()
print(f"Direct hits to (-400..-900, -2959, 6300..6750): {len(hits)}")
for h in hits[:6]:
    print(" ", h)

# 2. Check ALL floors between y=-1935 and RR:S4 (-5850, -700, 4950) at z=4800..6400, x=-6800..-3200!
print("\n=== Map x=-6600..-3200, z=4800..6400 (probe y=-900) ===")
for z in range(4800, 6600, 300):
    row = []
    for x in range(-6600, -3000, 400):
        jp_gen.copy_to(sts[134], g); sj.refresh_base()
        base = sj.base; m = jp_core.JP["gMarioStates"]
        ctypes.c_float.from_address(base + m + 0x3c).value = float(x)
        ctypes.c_float.from_address(base + m + 0x40).value = -900.0
        ctypes.c_float.from_address(base + m + 0x44).value = float(z)
        ctypes.c_float.from_address(base + m + 0x48).value = 0.0
        ctypes.c_float.from_address(base + m + 0x4c).value = 0.0
        ctypes.c_float.from_address(base + m + 0x50).value = 0.0
        ctypes.c_float.from_address(base + m + 0x54).value = 0.0
        ctypes.c_uint32.from_address(base + m + 0x0c).value = 0x0100088c
        g.step_game(GamePad(0, 0, 0))
        fh = ctypes.c_float.from_address(base + m + 0x70).value
        if fh > -3800: row.append(f"{x}:{int(fh)}")
    if row: print(f"  z={z}: " + " ".join(row))

# 3. Check walls at x=-3800..-3400 (Blue Coin Maze open shaft!) and x=-4200..-3600 at y=-2400!
print("\n=== Walls in Blue Coin Maze shaft x=-4100..-3300 at y=-2400, z=6468 ===")
for x in range(-4100, -3250, 50):
    jp_gen.copy_to(sts[134], g); sj.refresh_base()
    base = sj.base; m = jp_core.JP["gMarioStates"]
    ctypes.c_float.from_address(base + m + 0x3c).value = float(x)
    ctypes.c_float.from_address(base + m + 0x40).value = -2400.0
    ctypes.c_float.from_address(base + m + 0x44).value = 6468.0
    ctypes.c_float.from_address(base + m + 0x48).value = 0.0
    ctypes.c_float.from_address(base + m + 0x4c).value = 0.0
    ctypes.c_float.from_address(base + m + 0x50).value = 0.0
    ctypes.c_float.from_address(base + m + 0x54).value = 0.0
    ctypes.c_uint32.from_address(base + m + 0x0c).value = 0x0100088c
    g.step_game(GamePad(0, 0, 0))
    fh = ctypes.c_float.from_address(base + m + 0x70).value
    if abs(sj.pos[0] - x) > 1 or abs(sj.pos[2] - 6468.0) > 1:
        print(f"  WALL at x={x}: pushed->({sj.pos[0]:.1f},{sj.pos[2]:.1f}) fh={fh:.0f}")
