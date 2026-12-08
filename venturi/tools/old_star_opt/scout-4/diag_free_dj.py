import os, sys, math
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
for k in range(130): g.step_game(us_pads[116447 + k])
st130 = jp_gen.copy(g)

sx0, sy0 = -114, -56
for t in range(12):
    g.step_game(GamePad(0, sx0, sy0))
    if sj.action == 0x04000471:
        print(f"FFL at t={t}: pos=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f}) yaw={sj.yaw} fv={sj.fvel:.1f}")
        st_ffl = jp_gen.copy(g)
        for mag_dj in (127, 60, 0, -60, -127):
            jp_gen.copy_to(st_ffl, g); sj.refresh_base()
            g.step_game(GamePad(0x8000, sx0, sy0))
            for f in range(25):
                if sj.action != 0x03000881: break
                ax = int(round(sx0 * mag_dj / 127.0)); ay = int(round(sy0 * mag_dj / 127.0))
                g.step_game(GamePad(0, ax, ay))
            print(f"  mag_dj={mag_dj:4d} -> f={f:2d} act=0x{sj.action:x} pos=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f}) fv={sj.fvel:.1f} yaw={sj.yaw}")
        break
