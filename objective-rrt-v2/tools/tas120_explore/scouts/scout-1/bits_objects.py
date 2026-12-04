#!/usr/bin/env python3
"""Dump all BitS objects on JP ROM with exact behavior names + compare against BITS_PATH & star120_jp.json."""
import sys, re, math
sys.path.insert(0, '/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port')
import jp_core as C
from sm64_binds import SM64GameGenerator

BASE = '/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2'

# Parse JP behavior names from core/src/layout/jp.rs
bhv_map = {}
with open(f'{BASE}/core/src/layout/jp.rs') as f:
    for line in f:
        m = re.search(r'\(0x([0-9a-fA-F_]+),\s*"([^"]+)"\)', line)
        if m:
            bhv_map[int(m.group(1).replace('_', ''), 16)] = m.group(2)
print(f'Loaded {len(bhv_map)} JP behavior names')

jp_gen = SM64GameGenerator.from_file(C.JP_ROM)
g = jp_gen.create_game()
hdr, pads = C.load_m64(f'{BASE}/tools/jp_port/chain_v58/stuck_v107_seed.m64')
for p in pads:
    g.step_game(p)
# Step 30 neutral frames so Mario lands / objects initialize cleanly
from sm64_binds import GamePad
for _ in range(30):
    g.step_game(GamePad(0, 0, 0))
sj = C.FastState(g, C.JP)
print(f'BitS settled: lvl={sj.level}.{sj.area} stars={sj.stars} rc={sj.red_coins} pos=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f}) act=0x{sj.action:x} BitS_star=0x{sj.course_stars[17]:02x}')

objs = C.scan_jp_objects(sj)
print(f'Total objects: {len(objs)}')

from collections import Counter
cnt = Counter(bhv_map.get(o['bhv'], hex(o['bhv'])) for o in objs)
print('\n=== ALL OBJECT TYPES IN BitS ===')
for k, v in sorted(cnt.items()):
    print(f'  {k:40s}: {v}')

print('\n=== 8 RED COINS (sorted by Y) ===')
reds = [o for o in objs if bhv_map.get(o['bhv'], '') == 'bhvRedCoin']
for i, o in enumerate(sorted(reds, key=lambda x: x['pos'][1])):
    p = o['pos']
    print(f'  Red#{i+1}: pos=({p[0]:7.1f}, {p[1]:7.1f}, {p[2]:7.1f}) bp=0x{o["beh_params"]:08x}')

print('\n=== SWITCHES, STAR MARKER, PIPE, PLATFORMS, POLES, SEESAWS, WHOMP, BOXES ===')
for o in sorted(objs, key=lambda x: x['pos'][1]):
    nm = bhv_map.get(o['bhv'], hex(o['bhv']))
    if any(k in nm.lower() for k in ['switch', 'star', 'warp', 'pipe', 'pole', 'plat', 'seesaw', 'ferris', 'tilt', 'rotat', 'tumbl', 'arrow', 'octag', 'check', 'push', 'stair', 'elev', 'whomp', 'bowser', 'hidden', 'oscillat', 'drawbridge']):
        p = o['pos']
        print(f'  {nm:38s} pos=({p[0]:7.1f}, {p[1]:7.1f}, {p[2]:7.1f}) act={o["action"]} bp=0x{o["beh_params"]:08x}')
