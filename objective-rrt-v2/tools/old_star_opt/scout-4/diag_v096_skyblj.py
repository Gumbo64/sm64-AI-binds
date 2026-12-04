import os, sys, math, ctypes
sys.path.insert(0, "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port")
import jp_core
from sm64_binds import SM64GameGenerator, GamePad

ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
_, v95_pads = jp_core.load_m64(f"{ROOT}/tools/jp_port/chain/v095.m64")
_, v96_pads = jp_core.load_m64(f"{ROOT}/runs/old_star_opt/coin100-runner/v096_opt.m64")

jp_gen = SM64GameGenerator.from_file(jp_core.JP_ROM)
g = jp_gen.create_game()
sj = jp_core.FastState(g, jp_core.JP)

for i in range(143102): g.step_game(v96_pads[i])
sts = {}
for k in range(551):
    if k in (400, 420, 450, 500, 520, 525, 535, 540, 544, 546, 548, 550):
        sts[k] = jp_gen.copy(g)
    if 415 <= k <= 536 and k % 5 == 0:
        p = sj.pos
        fh = ctypes.c_float.from_address(sj.base + jp_core.JP["gMarioStates"] + 0x70).value
        print(f"k={k:3d} pos=({p[0]:7.1f},{p[1]:7.1f},{p[2]:7.1f}) fh={fh:7.1f} fv={sj.fvel:6.1f} yaw={sj.yaw:6d} act={sj.action:#010x}")
    g.step_game(v95_pads[142044 + k])

# 1. Check if the BLJ slope (-973..-1576, 1888..2058, -12..-70) is STATIC at k=420!!
print("\n=== Floor height at (-973..-1576, z=-15) at k=420 vs k=525 ===")
for tk in (420, 525):
    row = []
    for x in (-973, -1100, -1250, -1400, -1550):
        jp_gen.copy_to(sts[tk], g); sj.refresh_base()
        m = sj.base + jp_core.JP["gMarioStates"]
        ctypes.c_float.from_address(m + 0x3c).value = float(x)
        ctypes.c_float.from_address(m + 0x40).value = 2150.0
        ctypes.c_float.from_address(m + 0x44).value = -15.0
        ctypes.c_float.from_address(m + 0x48).value = 0.0
        ctypes.c_float.from_address(m + 0x4c).value = 0.0
        ctypes.c_float.from_address(m + 0x50).value = 0.0
        ctypes.c_float.from_address(m + 0x54).value = 0.0
        ctypes.c_uint32.from_address(m + 0x0c).value = 0x0100088c
        g.step_game(GamePad(0, 0, 0))
        fh = ctypes.c_float.from_address(m + 0x70).value
        row.append(f"x={x}:fh={fh:.0f}")
    print(f"  k={tk}: " + "  ".join(row))

# 2. Check why V095 waited from k=425..500: what objects are near (-973, 1800, -15) at k=425 vs k=525?
# And test ks=548 idle=5 GP from f=13 + landing on -1116 + jump to RR:S4!
def stick_for_yaw(desired_yaw, lak_yaw, mag=127):
    diff = (desired_yaw - lak_yaw) * math.pi / 32768.0
    return max(-128, min(127, int(round(mag * math.sin(diff))))), max(-128, min(127, int(round(-mag * math.cos(diff)))))

print("\n=== Trace ks=548 idle=0..5 with fy=25260 ===")
for idle_n in (0, 1, 2, 3, 4, 5):
    jp_gen.copy_to(sts[548], g); sj.refresh_base()
    for _ in range(idle_n): g.step_game(GamePad(0, 0, 0))
    info = []
    for f in range(16):
        sx, sy = stick_for_yaw(25260, sj.lakitu_yaw) if sj.action in (0x00000479, 0x04000440) else (0, 0)
        g.step_game(GamePad(0, sx, sy))
        p = sj.pos
        d2d = math.hypot(p[0]+5850, p[2]-4950)
        if f < 6 or d2d < 700:
            info.append(f"f{f}:({p[0]:.0f},{p[1]:.0f},{p[2]:.0f},y={sj.yaw},fv={sj.fvel:.0f},d={d2d:.0f},a={sj.action&0xfff:03x})")
    print(f"  idle={idle_n}: " + " | ".join(info[:8]))
