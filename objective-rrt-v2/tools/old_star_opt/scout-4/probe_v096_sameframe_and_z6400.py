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

# 1. Test SAME-FRAME A+B (0xc000) from ACT_DOUBLE_JUMP_LAND (TJ+DIVE on frame 0!)
print("=== Same-frame A+B TRIPLE_JUMP+DIVE from (428..450, -1116, 3929) ===")
for fv_djl in (36.0, 38.0, 39.0, 39.5, 40.0, 41.0):
    hit = None; best = None
    for x0 in (425.0, 435.0, 445.0):
        for ys in (-11850, -11900, -11950, -12000):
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
            g.step_game(GamePad(0xc000, sx, sy)) # SAME-FRAME A+B!
            if sj.action != 0x0188088a: continue
            for f in range(1, 42):
                g.step_game(GamePad(0x8000, sx, sy))
                p = sj.pos
                fh = ctypes.c_float.from_address(base + m + 0x70).value
                if p[0] <= -1200 and fh > -1200 and p[1] <= fh + 5:
                    hit = (x0, ys, f, (round(p[0],1), round(p[1],1), round(p[2],1)), round(sj.fvel,1))
                    break
                if p[1] >= -1180 and p[2] >= 4615 and (best is None or p[0] < best[0]):
                    best = (p[0], x0, ys, f, (round(p[0],1), round(p[1],1), round(p[2],1)), round(sj.fvel,1))
                if p[1] < -1280 or sj.action == 0x10208b0: break
            if hit: break
        if hit: break
    print(f"  fv_djl={fv_djl:4.1f}: {'LAND! '+str(hit) if hit else 'best '+str(best)}")

# 2. Test SAME-FRAME A+B from ACT_FREEFALL_LAND (DOUBLE_JUMP+DIVE on frame 0!)
print("\n=== Same-frame A+B DOUBLE_JUMP+DIVE from (420..445, -1116, 3929) ===")
for fv_ffl in (44.0, 48.0, 50.0, 51.2):
    hit = None; best = None
    for x0 in (395.0, 410.0, 425.0, 440.0):
        for ys in (-11850, -11950, -12050):
            jp_gen.copy_to(st134, g); sj.refresh_base()
            base = sj.base; m = jp_core.JP["gMarioStates"]
            yr = ys * math.pi / 32768.0
            ctypes.c_float.from_address(base + m + 0x3c).value = x0
            ctypes.c_float.from_address(base + m + 0x40).value = -1116.0
            ctypes.c_float.from_address(base + m + 0x44).value = 3929.0
            ctypes.c_float.from_address(base + m + 0x48).value = fv_ffl * math.sin(yr)
            ctypes.c_float.from_address(base + m + 0x4c).value = 0.0
            ctypes.c_float.from_address(base + m + 0x50).value = fv_ffl * math.cos(yr)
            ctypes.c_float.from_address(base + m + 0x54).value = fv_ffl
            ctypes.c_int16.from_address(base + m + 0x2e).value = ys
            ctypes.c_uint32.from_address(base + m + 0x0c).value = 0x04000471
            ctypes.c_uint16.from_address(base + m + 0x18).value = 0
            ctypes.c_uint16.from_address(base + m + 0x1a).value = 0
            sx, sy = stick_for_yaw(ys, sj.lakitu_yaw)
            g.step_game(GamePad(0xc000, sx, sy))
            if sj.action != 0x0188088a: continue
            for f in range(1, 42):
                g.step_game(GamePad(0x8000, sx, sy))
                p = sj.pos
                fh = ctypes.c_float.from_address(base + m + 0x70).value
                if p[0] <= -1200 and fh > -1200 and p[1] <= fh + 5:
                    hit = (x0, ys, f, (round(p[0],1), round(p[1],1), round(p[2],1)), round(sj.fvel,1))
                    break
                if p[1] >= -1180 and p[2] >= 4615 and (best is None or p[0] < best[0]):
                    best = (p[0], x0, ys, f, (round(p[0],1), round(p[1],1), round(p[2],1)), round(sj.fvel,1))
                if p[1] < -1280 or sj.action == 0x10208b0: break
            if hit: break
        if hit: break
    print(f"  fv_ffl={fv_ffl:4.1f}: {'LAND! '+str(hit) if hit else 'best '+str(best)}")

# 3. Map z=5000..6800, x=-1800..1200 at y=-1200 to see the EXACT geometry around (500..800, -1526..-1767, 6400) and (-700..-1600, -1935, 6400)!
print("\n=== Detailed map z=5200..6800, x=-1600..1000 (probe y=-1150) ===")
for z in range(5200, 7000, 200):
    row = []
    for x in range(-1600, 1100, 200):
        jp_gen.copy_to(st134, g); sj.refresh_base()
        base = sj.base; m = jp_core.JP["gMarioStates"]
        ctypes.c_float.from_address(base + m + 0x3c).value = float(x)
        ctypes.c_float.from_address(base + m + 0x40).value = -1150.0
        ctypes.c_float.from_address(base + m + 0x44).value = float(z)
        ctypes.c_float.from_address(base + m + 0x48).value = 0.0
        ctypes.c_float.from_address(base + m + 0x4c).value = 0.0
        ctypes.c_float.from_address(base + m + 0x50).value = 0.0
        ctypes.c_float.from_address(base + m + 0x54).value = 0.0
        ctypes.c_uint32.from_address(base + m + 0x0c).value = 0x0100088c
        g.step_game(GamePad(0, 0, 0))
        fh = ctypes.c_float.from_address(base + m + 0x70).value
        if fh > -3800: row.append(f"{x}:{int(fh)}")
    if row: print(f"  z={z:4d}: " + " ".join(row))
