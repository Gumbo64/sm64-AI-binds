#!/usr/bin/env python3
"""Profile RNG tick consumption Delta(r) of each 3F visit (V095..V099 RR, V100 TTC:S3, V106 WMotR)
across 5 entry RNGs to see which visits have constant vs RNG-dependent tick counts (and mod-4 shifts!).
"""
import sys, os, struct
sys.path.insert(0, '/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools')
sys.path.insert(0, '/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port')
import jp_core
def save_snapshot(gen, g): return jp_core.dump_mutable(gen, g)
def load_snapshot(gen, g, snap): jp_core.restore_mutable(gen, g, snap)

ROOT = '/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2'

def rng_step(x):
    if x == 0x560A: x = 0
    s0 = (x & 0xFF) << 8; s0 ^= x
    x = ((s0 & 0xFF) << 8) | ((s0 & 0xFF00) >> 8)
    s0 = ((s0 & 0xFF) << 1) ^ x
    s1 = (s0 >> 1) ^ 0xFF80
    return ((0x1FF4 if s1 == 0xAA55 else (s1 ^ 0x1FF4)) if (s0 & 1) == 0 else (s1 ^ 0x8180)) & 0xFFFF

ridx = {}; c = 0
for i in range(65114): ridx[c] = i; c = rng_step(c)
def rdist(a, b): return (ridx[b] - ridx[a]) % 65114
def write_rng(g, val): g.memory.write(g.store, struct.pack('<H', val & 0xFFFF), jp_core.JP['gRandomSeed16'])

gen_jp = jp_core.SM64GameGenerator.from_file(jp_core.JP_ROM)
_, full106 = jp_core.load_m64(f'{ROOT}/tools/jp_port/chain/v106.m64')

specs = [
    ("V095_RR_S1",   f"{ROOT}/tools/jp_port/chain/v095.m64", 142001),
    ("V096_RR_S2",   f"{ROOT}/runs/old_star_opt/scout-4/v096_opt.m64", 142786),
    ("V097_RR_S3",   f"{ROOT}/tools/jp_port/chain/v097.m64", 142786),
    ("V098_RR_S4",   f"{ROOT}/tools/jp_port/chain/v098.m64", 143647),
    ("V099_RR_S5",   f"{ROOT}/tools/jp_port/chain/v099.m64", 144639),
    ("V100_TTC_S3",  f"{ROOT}/tools/jp_port/chain/v100.m64", 145317),
    ("V106_WMotR",   f"{ROOT}/tools/jp_port/chain/v106.m64", 145950),
]

need_plens = sorted(set(p for _, _, p in specs))
snap_cache = {}
gc = gen_jp.create_game()
for fi, pad in enumerate(full106):
    if fi in need_plens:
        snap_cache[fi] = save_snapshot(gen_jp, gc)
    gc.step_game(pad)
if len(full106) in need_plens:
    snap_cache[len(full106)] = save_snapshot(gen_jp, gc)

TEST_RNGS = [0x1111, 0x2222, 0x3333, 0x4444, 0x5555]
g = gen_jp.create_game(); sj = jp_core.FastState(g, jp_core.JP)

for name, mp, plen in specs:
    _, pads = jp_core.load_m64(mp)
    sl = pads[plen:]
    deltas = []
    for r in TEST_RNGS:
        load_snapshot(gen_jp, g, snap_cache[plen])
        write_rng(g, r)
        for p in sl: g.step_game(p)
        dt = rdist(r, sj.rng)
        deltas.append((dt, dt % 4, f"L{sj.level}A{sj.area}"))
    print(f"{name:14s} (len={len(sl):4d}f): {deltas}")
