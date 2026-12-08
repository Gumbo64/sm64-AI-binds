import os, sys, math, ctypes
sys.path.insert(0, "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port")
import jp_core
from sm64_binds import SM64GameGenerator, GamePad

ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
V095_M64 = f"{ROOT}/tools/jp_port/chain/v095.m64"
V096_M64 = f"{ROOT}/runs/old_star_opt/coin100-runner/v096_opt.m64"
_, v95_pads = jp_core.load_m64(V095_M64)
_, v96_pads = jp_core.load_m64(V096_M64)

jp_gen = SM64GameGenerator.from_file(jp_core.JP_ROM)
g = jp_gen.create_game()
sj = jp_core.FastState(g, jp_core.JP)

# Find V095 L15A1 entry inside chain/v095.m64 (near the end, around 142000..142786)
v95_l15 = None
for i in range(len(v95_pads)):
    g.step_game(v95_pads[i])
    if i >= 141900 and sj.level == 15 and sj.area == 1 and v95_l15 is None:
        v95_l15 = i
        print(f"chain/v095.m64 V095 L15A1 entry at f={i}: pos={sj.pos} lakyaw={sj.lakitu_yaw} act=0x{sj.action:x}")
    if v95_l15 is not None:
        k = i - v95_l15
        if k in (400, 420, 440, 460, 480, 500, 520, 525, 535, 540, 550, 560, 585, 595, 600, 615):
            p = sj.pos
            print(f"  v95 k={k:3d} pos=({p[0]:8.1f},{p[1]:6.1f},{p[2]:8.1f}) fv={sj.fvel:9.1f} yaw={sj.yaw:6d} lakyaw={sj.lakitu_yaw:6d} act=0x{sj.action:08x}")

# Now replay those EXACT v95_pads[v95_l15:] on V096 L15A1 entry (143102 in v096_opt.m64)!
g2 = jp_gen.create_game()
sj2 = jp_core.FastState(g2, jp_core.JP)
for i in range(143102): g2.step_game(v96_pads[i])
print(f"\nV096 L15A1 entry at f=143102: pos={sj2.pos} lakyaw={sj2.lakitu_yaw} act=0x{sj2.action:x}")
sts = {}
for k in range(min(620, len(v95_pads) - v95_l15)):
    g2.step_game(v95_pads[v95_l15 + k])
    if k in (425, 525, 540, 545, 550, 555, 560, 585, 600):
        sts[k] = jp_gen.copy(g2)
    if k in (100, 200, 300, 400, 425, 525, 540, 550, 560, 585, 600):
        p = sj2.pos
        print(f"  v96-with-v95 k={k:3d} pos=({p[0]:8.1f},{p[1]:6.1f},{p[2]:8.1f}) fv={sj2.fvel:9.1f} yaw={sj2.yaw:6d} act=0x{sj2.action:08x}")
