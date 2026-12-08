#!/usr/bin/env python3
"""1) Trace 7310M rel=250..420 (first switchback bottleneck)
   2) Trace runs/jp120_pass1_v107_prefix/best.m64 (how JP atlas_search climbed BitS to Bowser 3 pipe!)"""
import sys
sys.path.insert(0, '/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port')
import jp_core as C
from sm64_binds import SM64GameGenerator

BASE = '/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2'

# Part 1: 7310M rel=240..420
us_gen = SM64GameGenerator.from_file(C.US_ROM)
hdr, pads = C.load_m64(C.US_M64)
g = us_gen.create_game()
su = C.FastState(g, C.US)
for i in range(126232 + 240):
    g.step_game(pads[i])
print('=== 7310M US rel=240..425 ===')
for rel in range(240, 425):
    g.step_game(pads[126232 + rel])
    if rel % 10 == 0 or rel in (295, 305, 315, 325, 335, 374, 416):
        p = su.pos
        print(f'  rel={rel:3d} rc={su.red_coins} pos=({p[0]:7.1f},{p[1]:7.1f},{p[2]:7.1f}) fv={su.fvel:5.1f} act=0x{su.action:08x}')

# Part 2: JP runs/jp120_pass1_v107_prefix/best.m64 from 144679..end
jp_gen = SM64GameGenerator.from_file(C.JP_ROM)
hdr2, pads2 = C.load_m64(f'{BASE}/runs/jp120_pass1_v107_prefix/best.m64')
gj = jp_gen.create_game()
sj = C.FastState(gj, C.JP)
for i in range(144679):
    gj.step_game(pads2[i])
print('\n=== JP v107_prefix/best.m64 (144679..end, non-BLJ climb to pipe!) ===')
prev_lv = sj.level
prev_rc = sj.red_coins
for i in range(144679, len(pads2)):
    gj.step_game(pads2[i])
    rel = i - 144679
    p = sj.pos
    if rel % 60 == 0 or sj.level != prev_lv or sj.red_coins != prev_rc:
        print(f'  +{rel:4d} (f={i}) lvl={sj.level} rc={sj.red_coins} pos=({p[0]:7.1f},{p[1]:7.1f},{p[2]:7.1f}) fv={sj.fvel:5.1f} act=0x{sj.action:08x}')
    prev_lv, prev_rc = sj.level, sj.red_coins
