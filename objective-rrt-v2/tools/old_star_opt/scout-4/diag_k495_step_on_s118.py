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
for k in range(470): g.step_game(v95_pads[142044 + k])
st470 = jp_gen.copy(g)

def stick_for_yaw(desired_yaw, lak_yaw, mag=127):
    diff = (desired_yaw - lak_yaw) * math.pi / 32768.0
    return max(-128, min(127, int(round(mag * math.sin(diff))))), max(-128, min(127, int(round(-mag * math.cos(diff)))))

# At k=470 Mario is at (-952, 1690, -318). Walk WEST directly off the edge onto s118 at k=495..505!
# Wait: at k=495, s118 is at (-1093, 1565, -160). At k=500, s118 is at (-1132, 1597, -160).
# If Mario simply WALKS WEST off x=-1038 at k=490 onto s118, he stands ON s118 at k=495..504, then at k=505 starts BLJ!
jp_gen.copy_to(st470, g); sj.refresh_base()
for k in range(470, 520):
    p = sj.pos
    if k < 498:
        ang = int(round(math.atan2(-1150.0 - p[0], -160.0 - p[2]) * 32768.0 / math.pi))
        sx, sy = stick_for_yaw(ang, sj.lakitu_yaw)
        g.step_game(GamePad(0, sx, sy))
    else:
        g.step_game(GamePad(0, 0, 0))
    if k % 3 == 0 or (490 <= k <= 512):
        fh = ctypes.c_float.from_address(sj.base + jp_core.JP["gMarioStates"] + 0x70).value
        print(f"  k={k:3d} pos=({p[0]:7.1f},{p[1]:7.1f},{p[2]:7.1f}) fh={fh:7.1f} fv={sj.fvel:5.1f} act={sj.action:#010x}")
