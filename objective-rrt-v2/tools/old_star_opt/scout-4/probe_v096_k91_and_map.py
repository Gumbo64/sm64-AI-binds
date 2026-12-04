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
print("=== k=87..95 exact trace (how US got fv=48.14 at yaw=-2558!) ===")
for k in range(136):
    p = us_pads[116447 + k]
    g.step_game(p)
    if 87 <= k <= 95:
        pos = sj.pos
        print(f"  k={k:3d} pad=({p.button:04x},{p.stick_x:4d},{p.stick_y:4d}) pos=({pos[0]:7.1f},{pos[1]:7.1f},{pos[2]:7.1f}) fv={sj.fvel:5.2f} vy={sj.vel[1]:5.1f} yaw={sj.yaw:6d} act=0x{sj.action:08x}")
st134 = jp_gen.copy(g)

# Map ALL platforms in x in [-2600..400], z in [3800..6000] at y=-1000 and y=-1300!
print("\n=== Platform map x in [-2600..400], z in [3800..6000] (probe from y=-1000) ===")
for z in range(3800, 6100, 200):
    row = []
    for x in range(-2600, 400, 200):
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
        if fh > -4000:
            row.append(f"{x}:{int(fh)}")
    if row:
        print(f"  z={z:4d}: " + " ".join(row))
