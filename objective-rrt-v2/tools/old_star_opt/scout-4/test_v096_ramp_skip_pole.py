import sys, math
sys.path.insert(0, "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port")
import jp_core
from sm64_binds import SM64GameGenerator, GamePad

ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
_, p96_opt = jp_core.load_m64(f"{ROOT}/runs/old_star_opt/scout-4/v096_opt.m64")

jp_gen = SM64GameGenerator.from_file(jp_core.JP_ROM)
gj = jp_gen.create_game(); sj = jp_core.FastState(gj, jp_core.JP)
for i in range(143102): gj.step_game(p96_opt[i])
for r in range(1, 185): gj.step_game(p96_opt[143101 + r])
st184 = jp_gen.copy(gj)
print(f"st184: pos=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f}) fv={sj.fvel:.2f} yaw={sj.yaw} act={sj.action:x}")

# Keep doing the EXACT z=85.0 edge dive-boost (alternating B=0x4000 on ACT_FREEFALL and 0x0000 on ACT_DIVE_SLIDE!) all the way up to x=3089, y=+214!!
# Notice in v096_opt:
#   r=182 (ACT_DIVE_SLIDE -> ACT_FREEFALL): btn=0, s=(70, 26) -> yaw=17208 (points slightly SOUTH toward z=85 edge so Mario steps over edge into FREEFALL!)
#   r=183 (ACT_FREEFALL -> ACT_DIVE_SLIDE): btn=0x4000, s=(126, -28) -> instant ACT_DIVE_SLIDE with +15 fv!
#   r=184 (ACT_DIVE_SLIDE -> ACT_FREEFALL): btn=0, s=(-128, -29) -> yaw=16696!
print("\n=== Extending the z=85.0 edge dive-boost from st184 ALL THE WAY UP TO y=+214!! ===")
jp_gen.copy_to(st184, gj); sj.refresh_base()
for k in range(1, 20):
    if sj.action == 0x0100088c: # ACT_FREEFALL -> press B to boost +15 fv!
        p = GamePad(0x4000, 126, -28)
    else: # ACT_DIVE_SLIDE -> steer slightly south (-z) so Mario steps onto z=85.0 freefall seam!
        p = GamePad(0x0000, 126, 20)
    gj.step_game(p)
    print(f"  r={184+k:3d} btn={p.button:04x} pos=({sj.pos[0]:6.1f},{sj.pos[1]:6.1f},{sj.pos[2]:5.1f}) vy={sj.vel[1]:5.1f} fv={sj.fvel:5.2f} yaw={sj.yaw:6d} act={sj.action:08x}")
    if sj.pos[0] > 3120 or sj.pos[1] < -200: break
