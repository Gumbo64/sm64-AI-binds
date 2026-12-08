import os, sys, math, ctypes, json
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
# Save k=127, 128, 129, 130 of US V099 on JP!
sts = {}
for k in range(132):
    if k in (127, 128, 129, 130, 131): sts[k] = jp_gen.copy(g)
    g.step_game(us_pads[119044 + k])

# 1. Check what stick at k=130..136 continues the BLJ in place from fv=-101.95 -> -152 -> -228 -> -342 -> -513!
print("=== Step 1: Build BLJ speed in place from k=130 (pos=(4212,-1833,2191), fv=-101.95) ===")
for sx_h, sy_h in [(0,0), (-127,0), (-80,-100), (-100,-80), (-127,-127), (-127,127), (0,-127), (0,127), (60,-100)]:
    jp_gen.copy_to(sts[130], g); sj.refresh_base()
    # k=130 was (2000,0,0), wait sts[130] is BEFORE k=130! Let's step k=130 first
    g.step_game(us_pads[119044 + 130])
    # Now we are AFTER k=130 (pad was 2000,0,0 -> A=0!). Press Z+A!
    g.step_game(GamePad(0xa000, sx_h, sy_h))
    if sj.action == 0x00000479 and sj.fvel < -130:
        print(f"  HOP HIT! stick=({sx_h:4d},{sy_h:4d}) -> pos=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f}) fv={sj.fvel:.2f} act=0x{sj.action:x}")

# Also test from sts[128] / sts[129] with different stick!
print("\n=== Step 1b: Check why k=129 hopped in place (from sts[129]) ===")
jp_gen.copy_to(sts[129], g); sj.refresh_base()
print("Before k=129:", sj.pos, sj.fvel, hex(sj.action))
g.step_game(us_pads[119044 + 129])
print("After  k=129:", sj.pos, sj.fvel, hex(sj.action))
g.step_game(us_pads[119044 + 130])
print("After  k=130:", sj.pos, sj.fvel, hex(sj.action))

# Wait: on k=130, why did k=131 fly off at (4222,-1803,2342)? Because at k=130 Mario was on y=-1833 (NOT y=-1860)!
# To do ANOTHER hop after k=130, Mario needs to step 1 frame onto y=-1860 (x>4213, like k=128!) OR hit the wall/step!
# Let's check what happens on k=130 if we nudge slightly EAST (+X) onto y=-1860 (like k=126!) then press Z+A (-X) onto y=-1833!
print("\n=== Step 1c: Nudge EAST onto y=-1860 on k=130, then hop WEST onto y=-1833 on k=131! ===")
for sx1, sy1 in [(40,0), (60,0), (80,0), (100,0), (127,0), (80,80), (100,80), (60,100), (127,127), (-60,0), (0,127)]:
    jp_gen.copy_to(sts[130], g); sj.refresh_base()
    g.step_game(GamePad(0x2000, sx1, sy1))
    p1 = sj.pos; fv1 = sj.fvel; a1 = sj.action
    if a1 == 0x00000479 and abs(p1[1] - (-1860.0)) < 1.0:
        # On y=-1860! Now press Z+A with (-100, -80) to land on y=-1833!
        st_e = jp_gen.copy(g)
        for sx2, sy2 in [(-127,0), (-100,-80), (-80,-110), (-127,-127), (0,0)]:
            jp_gen.copy_to(st_e, g); sj.refresh_base()
            g.step_game(GamePad(0xa000, sx2, sy2))
            if sj.action == 0x00000479 and sj.fvel < -130:
                print(f"  CHAINED BLJ!! nudge=({sx1},{sy1})->({p1[0]:.1f},{p1[1]:.0f},{p1[2]:.1f}) hop=({sx2},{sy2})->({sj.pos[0]:.1f},{sj.pos[1]:.0f},{sj.pos[2]:.1f}) fv={sj.fvel:.2f}")
                break
