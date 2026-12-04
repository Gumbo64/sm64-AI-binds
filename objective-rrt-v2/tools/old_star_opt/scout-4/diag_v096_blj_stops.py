import sys, math
sys.path.insert(0, "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port")
import jp_core
from sm64_binds import SM64GameGenerator, GamePad

ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
_, p96_opt = jp_core.load_m64(f"{ROOT}/runs/old_star_opt/scout-4/v096_opt.m64")

jp_gen = SM64GameGenerator.from_file(jp_core.JP_ROM)
gj = jp_gen.create_game(); sj = jp_core.FastState(gj, jp_core.JP)
for i in range(143102): gj.step_game(p96_opt[i])
for r in range(1, 513): gj.step_game(p96_opt[143101 + r])
st512 = jp_gen.copy(gj)

SX, SY, SZ = -5739.1, -885.2, 4954.3

for r_stop in (524, 526, 528, 530, 532):
    jp_gen.copy_to(st512, gj); sj.refresh_base()
    for r in range(513, r_stop + 1): gj.step_game(p96_opt[143101 + r])
    print(f"\n=== r_stop={r_stop} (fv={sj.fvel:.1f}, pos=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f})) ===")
    # Hold (-84,-95) until airborne, then (0,-127)!
    for k in range(1, 60):
        if sj.action in (0x00000479, 0x04000440):
            gj.step_game(GamePad(0, -84, -95))
        else:
            gj.step_game(GamePad(0, 0, -127))
        if k <= 12 or sj.pos[0] < -5000 or k % 10 == 0:
            print(f"  r={r_stop+k:3d} pos=({sj.pos[0]:7.1f},{sj.pos[1]:7.1f},{sj.pos[2]:6.1f}) vy={sj.vel[1]:5.1f} fv={sj.fvel:7.2f} yaw={sj.yaw} act={sj.action:08x}")
        if sj.pos[1] < -1100 or sj.pos[0] < -6500:
            break
