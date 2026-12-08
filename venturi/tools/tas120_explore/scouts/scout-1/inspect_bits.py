#!/usr/bin/env python3
import os, sys, json, struct
sys.path.insert(0, '/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port')
import jp_core as C
from sm64_binds import SM64GameGenerator

BASE = '/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2'
jp_gen = SM64GameGenerator.from_file(C.JP_ROM)

def inspect_m64_end(path):
    if not os.path.exists(path):
        print('MISSING:', path)
        return None
    hdr, pads = C.load_m64(path)
    g = jp_gen.create_game()
    sj = C.FastState(g, C.JP)
    first_bits = None
    first_b3 = None
    max_rc_bits = 0
    max_y_bits = -99999
    for i, pad in enumerate(pads):
        g.step_game(pad)
        lv = sj.level
        if lv == 21:
            if first_bits is None:
                first_bits = i + 1
            if sj.red_coins > max_rc_bits:
                max_rc_bits = sj.red_coins
            if sj.pos[1] > max_y_bits:
                max_y_bits = sj.pos[1]
        elif lv == 34 and first_b3 is None:
            first_b3 = i + 1
    p = sj.pos
    bits_star = (sj.course_stars[20] if len(sj.course_stars) > 20 else -1)
    print(f'{os.path.relpath(path, BASE)}: len={len(pads)} lvl={sj.level}.{sj.area} act={sj.act} stars={sj.stars} coins={sj.coins} rc={sj.red_coins} pos=({p[0]:.0f},{p[1]:.0f},{p[2]:.0f}) act=0x{sj.action:08x} sf=0x{sj.save_flags:08x} bits_mask=0x{bits_star:02x} first_bits={first_bits} first_b3={first_b3} max_rc={max_rc_bits} max_y={max_y_bits:.0f}')
    return g, sj

paths = [
    f'{BASE}/tools/jp_port/chain_v58/stuck_v107_seed.m64',
    f'{BASE}/tools/jp_port/chain_v58/v107.m64',
    f'{BASE}/tools/jp_port/chain_v58/v108.m64',
    f'{BASE}/runs/jp120_pass1_v107_entry/seed.m64',
    f'{BASE}/runs/jp120_pass1_v107_prefix/seed.m64',
    f'{BASE}/runs/jp120_pass1_v107_prefix/best.m64',
    f'{BASE}/runs/jp120_pass1_hub_v108/best.m64',
    f'{BASE}/tools/jp_port/chain/v106.m64',
]
res = {}
for p in paths:
    res[p] = inspect_m64_end(p)

# Also inspect objects inside BitS using rust_v107_entry.bin or v107_entry seed!
g_bits, sj_bits = res[f'{BASE}/runs/jp120_pass1_v107_entry/seed.m64']
print('\n--- BitS Loaded Objects (at entry) ---')
if hasattr(C, 'scan_objects'):
    objs = C.scan_objects(g_bits, C.JP)
    for o in objs:
        print(' ', o)
else:
    print('jp_core attrs:', [a for a in dir(C) if 'obj' in a.lower() or 'scan' in a.lower()])
