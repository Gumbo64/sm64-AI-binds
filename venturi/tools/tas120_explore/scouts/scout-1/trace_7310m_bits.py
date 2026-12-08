#!/usr/bin/env python3
"""Trace 7310M BitS trajectory (US) + JP divergence around rel=540, and inspect where v107_entry stalled."""
import sys, json, math
sys.path.insert(0, '/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port')
import jp_core as C
from sm64_binds import SM64GameGenerator

BASE = '/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2'

# 1. Inspect 7310M US trajectory in BitS (126232..127700)
us_gen = SM64GameGenerator.from_file(C.US_ROM)
hdr, pads = C.load_m64(C.US_M64)
g = us_gen.create_game()
su = C.FastState(g, C.US)

# Fast-forward to 126232
for i in range(126232):
    g.step_game(pads[i])

print(f'US at 126232: lvl={su.level}.{su.area} stars={su.stars} rc={su.red_coins} pos={su.pos} act=0x{su.action:x}')

prev_rc = su.red_coins
prev_stars = su.stars
prev_lv = su.level
prev_act = su.action
milestones = []
traj = []
for rel in range(1500):
    fidx = 126232 + rel
    if fidx >= len(pads): break
    g.step_game(pads[fidx])
    p = su.pos
    rc = su.red_coins
    st = su.stars
    lv = su.level
    act = su.action
    fv = su.fvel
    if rel % 50 == 0 or rc != prev_rc or st != prev_stars or lv != prev_lv or abs(fv) > 100 or (515 <= rel <= 565):
        tag = ''
        if rc != prev_rc: tag += f' [RED#{rc}]'
        if st != prev_stars: tag += f' [STAR {st}]'
        if lv != prev_lv: tag += f' [LVL {lv}]'
        if abs(fv) > 100: tag += f' [HYPERSPEED fv={fv:.1f}]'
        if rel % 50 == 0 or tag or (525 <= rel <= 555):
            print(f'  rel={rel:4d} f={fidx} lvl={lv} rc={rc} st={st} pos=({p[0]:7.1f},{p[1]:7.1f},{p[2]:7.1f}) fv={fv:6.1f} act=0x{act:08x}{tag}')
    prev_rc, prev_stars, prev_lv, prev_act = rc, st, lv, act
    if lv == 34 and rel > 1400:
        break
