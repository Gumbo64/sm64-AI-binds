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
# Replay US V099 (u=119044) k=0..132
sts = {}
for k in range(135):
    if k in (75, 80, 82, 85, 88, 90, 118, 125, 130):
        sts[k] = jp_gen.copy(g)
    p = us_pads[119044 + k]
    g.step_game(p)
    if 80 <= k <= 92 or 118 <= k <= 132:
        pos = sj.pos
        fh = ctypes.c_float.from_address(sj.base + jp_core.JP["gMarioStates"] + 0x70).value
        print(f"  k={k:3d} pad=({p.button:04x},{p.stick_x:4d},{p.stick_y:4d}) pos=({pos[0]:7.1f},{pos[1]:7.1f},{pos[2]:7.1f}) fh={fh:7.1f} fv={sj.fvel:7.2f} vy={sj.vel[1]:5.1f} yaw={sj.yaw:6d} act=0x{sj.action:08x}")

# Map floor heights around (4212, -1833, 1800..2350) to see the EXACT BLJ surface!
print("\n=== Floor map around BLJ spot x=3800..4600, z=1700..2500 (probe y=-1400) ===")
for z in range(1700, 2600, 100):
    row = []
    for x in range(3800, 4650, 100):
        jp_gen.copy_to(sts[125], g); sj.refresh_base()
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
        if fh > -3000: row.append(f"{x}:{int(fh)}")
    if row: print(f"  z={z}: " + " ".join(row))

# Test: From sts[125] (at (4210,-1833,2103), fv=-47.5), what if we just aim yaw=+21500..+24500 (backwards toward (-1400, -1729, 6000) or (-1200, -1935, 6400))
# and do BLJ hops?!
print("\n=== Test aiming BLJ from (4212, -1833, 2103) toward (-1400,-1729,6000) / (-1200,-1935,6400)! ===")
# Vector (4212, 2103) -> (-1400, 6000): dx=-5612, dz=+3897 -> travel yaw = atan2(-5612, 3897) = -55.2 deg = -10050
# So MARIO FACE YAW = -10050 + 32768 = +22718!
# Vector (4212, 2103) -> (-1200, 6400): dx=-5412, dz=+4297 -> travel yaw = -9392 -> FACE YAW = +23376!
for tgt_name, tx, ty, tz in [("ramp(-1400,-1729,6000)", -1400, -1729, 6000), ("maze(-1200,-1935,6400)", -1200, -1935, 6400), ("roof(600,-1667,6400)", 600, -1667, 6400)]:
    dx, dz = tx - 4212.0, tz - 2103.0
    trav = math.atan2(dx, dz)
    face_s16 = int(round((trav + math.pi) * 32768.0 / math.pi))
    if face_s16 > 32767: face_s16 -= 65536
    dist = math.hypot(dx, dz)
    print(f"  {tgt_name}: dist={dist:.0f}u face_yaw={face_s16}")
