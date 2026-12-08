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

# 1) Check what happens at r_stop=526, 528, 530 when holding (0,0) until r=537 (same as v096_opt!), then (-84,-95)!
SX, SY, SZ = -5739.1, -885.2, 4954.3
for r_stop in (526, 528, 530):
    jp_gen.copy_to(st512, gj); sj.refresh_base()
    for r in range(513, r_stop + 1): gj.step_game(p96_opt[143101 + r])
    for r in range(r_stop + 1, 537): gj.step_game(GamePad(0, 0, 0))
    print(f"\n=== r_stop={r_stop} -> held (0,0) to r=536: pos=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f}) fv={sj.fvel:.1f} act={sj.action:08x} ===")
    for k in range(1, 58):
        if sj.action in (0x00000479, 0x04000440):
            gj.step_game(GamePad(0, -84, -95))
        else:
            gj.step_game(GamePad(0, 0, -127))
        if k <= 8 or (k % 10 == 0) or abs(sj.pos[1] - SY) < 120:
            d = math.sqrt((sj.pos[0]-SX)**2 + (sj.pos[1]-SY)**2 + (sj.pos[2]-SZ)**2)
            print(f"  r={536+k:3d} pos=({sj.pos[0]:7.1f},{sj.pos[1]:7.1f},{sj.pos[2]:6.1f}) fv={sj.fvel:7.2f} yaw={sj.yaw} act={sj.action:08x} d={d:.0f}")
        if sj.pos[1] < -1100: break
