import sys, os, math
sys.path.insert(0, "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port")
import jp_core
from sm64_binds import SM64GameGenerator

ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
jp_gen = SM64GameGenerator.from_file(jp_core.JP_ROM)

for rel in [
    "runs/old_star_opt/coin100-runner/v096_opt.m64",
    "runs/old_star_opt/coin100-runner/v096_opt_raw.m64",
    "runs/old_star_opt/scout-4/v096_opt.m64",
    "runs/pass1_upstairs/05_rr_s4.m64",
]:
    p = f"{ROOT}/{rel}"
    if not os.path.exists(p):
        print(f"MISSING: {rel}")
        continue
    _, pads = jp_core.load_m64(p)
    print(f"=== {rel}: len={len(pads)}f ===")
    gj = jp_gen.create_game(); sj = jp_core.FastState(gj, jp_core.JP)
    # fast forward to last 2000 frames if long
    start = max(0, len(pads) - 2000)
    for i in range(len(pads)):
        gj.step_game(pads[i])
        if i >= start:
            if i == start:
                prev_la = (sj.level, sj.area)
                l15_in = None
                star_f = None
                prev_st = sj.stars
            la = (sj.level, sj.area)
            if la != prev_la:
                print(f"  f={i}: L{prev_la[0]}A{prev_la[1]} -> L{la[0]}A{la[1]} stars={sj.stars} pos=({sj.pos[0]:.0f},{sj.pos[1]:.0f},{sj.pos[2]:.0f})")
                if la == (15, 1) and l15_in is None: l15_in = i
                prev_la = la
            if sj.stars > prev_st:
                star_f = i
                print(f"  f={i}: STAR! stars={sj.stars} (r={i-l15_in if l15_in else -1}f) pos=({sj.pos[0]:.0f},{sj.pos[1]:.0f},{sj.pos[2]:.0f})")
                prev_st = sj.stars
