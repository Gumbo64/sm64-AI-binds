#!/usr/bin/env python3
"""Inspect V052->V053 JP chain state + full 7310M V053 trace (coins, Volcano entry, shell wall-bonk)."""
import sys, math
sys.path.insert(0, '/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port')
import jp_core as C
from sm64_binds import SM64GameGenerator

BASE = '/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2'

# 1. Inspect chain/v052.m64 and chain/v053.m64 on JP
jp_gen = SM64GameGenerator.from_file(C.JP_ROM)
for nm in ('v052.m64', 'v053.m64'):
    hdr, pads = C.load_m64(f'{BASE}/tools/jp_port/chain/{nm}')
    g = jp_gen.create_game()
    sj = C.FastState(g, C.JP)
    for p in pads:
        g.step_game(p)
    p = sj.pos
    print(f'JP chain/{nm}: len={len(pads)} lvl={sj.level}.{sj.area} act={sj.act} stars={sj.stars} coins={sj.coins} pos=({p[0]:.1f},{p[1]:.1f},{p[2]:.1f}) yaw={sj.yaw} gt={sj.gt} rng=0x{sj.rng:04x} act=0x{sj.action:08x} lll_mask=0x{sj.course_stars[6]:02x} sf=0x{sj.save_flags:08x}')

# 2. Trace 7310M US V053 from 65947..68180
us_gen = SM64GameGenerator.from_file(C.US_ROM)
hdr_u, pads_u = C.load_m64(C.US_M64)
gu = us_gen.create_game()
su = C.FastState(gu, C.US)
for i in range(65947):
    gu.step_game(pads_u[i])
p = su.pos
print(f'\nUS 7310M @65947 (end V052): lvl={su.level}.{su.area} stars={su.stars} pos=({p[0]:.1f},{p[1]:.1f},{p[2]:.1f}) yaw={su.yaw} gt={su.gt} rng=0x{su.rng:04x} act=0x{su.action:08x}')

prev_lv = (su.level, su.area)
prev_c = su.coins
prev_st = su.stars
spawn_f = None
for i in range(65947, 68185):
    gu.step_game(pads_u[i])
    cur_lv = (su.level, su.area)
    if cur_lv == (22, 1) and spawn_f is None:
        spawn_f = i
        print(f'  [LLL A1 SPAWN] f={i} gt={su.gt} rng=0x{su.rng:04x} pos=({su.pos[0]:.1f},{su.pos[1]:.1f},{su.pos[2]:.1f}) act=0x{su.action:x}')
    rel = (i - spawn_f) if spawn_f is not None else (i - 65947)
    if cur_lv != prev_lv or su.stars != prev_st or (spawn_f is not None and (rel % 100 == 0 or (265 <= rel <= 345 and rel % 5 == 0))):
        tag = ''
        if cur_lv != prev_lv: tag += f' [ZONE {prev_lv}->{cur_lv}]'
        if su.stars != prev_st: tag += f' [STAR {su.stars}]'
        p = su.pos
        print(f'  f={i:5d} rel={rel:4d} z={su.level}.{su.area} c={su.coins:3d} rc={su.red_coins} st={su.stars} pos=({p[0]:7.1f},{p[1]:6.1f},{p[2]:7.1f}) fv={su.fvel:5.1f} yaw={su.yaw:6d} gt={su.gt} rng=0x{su.rng:04x} act=0x{su.action:08x}{tag}')
    prev_lv, prev_c, prev_st = cur_lv, su.coins, su.stars
