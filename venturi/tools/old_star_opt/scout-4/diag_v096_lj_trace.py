import sys, math
sys.path.insert(0, "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port")
import jp_core
from sm64_binds import SM64GameGenerator, GamePad

ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
_, p96_opt = jp_core.load_m64(f"{ROOT}/runs/old_star_opt/scout-4/v096_opt.m64")
_, pus = jp_core.load_m64(jp_core.US_M64)

jp_gen = SM64GameGenerator.from_file(jp_core.JP_ROM)
gj = jp_gen.create_game(); sj = jp_core.FastState(gj, jp_core.JP)
for i in range(143102): gj.step_game(p96_opt[i])
for r in range(1, 134): gj.step_game(pus[116446 + r])
st133 = jp_gen.copy(gj)

# Trace LJ from r_lj=134 (Z then Z+A) and r_lj=135 (Z then Z+A), h_lj=1, 3, 6, 10!
for r_lj in (134, 135):
    for h_lj in (1, 3, 6, 10):
        jp_gen.copy_to(st133, gj); sj.refresh_base()
        for r in range(134, r_lj): gj.step_game(pus[116446 + r])
        gj.step_game(GamePad(0x2000, -127, -78))
        print(f"\n--- r_lj={r_lj} h_lj={h_lj} after Z: pos=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f}) fv={sj.fvel:.2f} yaw={sj.yaw} act={sj.action:08x} ---")
        gj.step_game(GamePad(0xa000, -127, -78))
        print(f"  +1f (Z+A): pos=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f}) fv={sj.fvel:.2f} yaw={sj.yaw} act={sj.action:08x}")
        for k in range(2, 22):
            btn = 0x8000 if k <= h_lj else 0x0000
            gj.step_game(GamePad(btn, -127, -78))
            if k in (2, 5, 8, 12, 16) or sj.pos[1] <= -1115.5:
                print(f"  +{k:2d}f: pos=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f}) fv={sj.fvel:.2f} yaw={sj.yaw} act={sj.action:08x}")
            if sj.pos[1] <= -1115.5:
                break
