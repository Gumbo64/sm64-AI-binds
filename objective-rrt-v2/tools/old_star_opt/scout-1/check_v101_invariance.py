#!/usr/bin/env python3
"""1) Check V101_slow0 (v101_100c_s6_slow0_opt.m64) passing rate & RNG delta across 10 entry RNGs.
2) Dial Target 2 (V101 0x7316) live from V094 using RR permutations + <=15f L6A2 dust before V100_TTC_S3!
"""
import sys, os, json, math, struct, itertools
sys.path.insert(0, '/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port')
import jp_core as C
from sm64_binds import SM64GameGenerator, GamePad

ROOT = '/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2'
OUT_DIR = f'{ROOT}/runs/old_star_opt/scout-1/ttc_random2'
A_BTN, Z_BTN = 0x8000, 0x2000
NEUT = GamePad(0, 0, 0)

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
def read_i16(g, addr): return struct.unpack('<h', g.read_memory(addr, 2))[0]
def read_stars_bytes(g): return bytes(g.read_memory(C.JP['gSaveBuffer'] + 0x0C, 25))
def write_rng(g, val): g.memory.write(g.store, struct.pack('<H', val & 0xFFFF), C.JP['gRandomSeed16'])

gen = SM64GameGenerator.from_file(C.JP_ROM)
g = gen.create_game(); sj = C.FastState(g, C.JP)

# 1. Check V101_slow0 passing rate & delta from L14A1 entry!
_, v101s = C.load_m64(f'{ROOT}/runs/old_star_opt/tas120-explorer/ttc_exact/v101_100c_s6_slow0_opt.m64')
# Replay to L14A1 entry (around 145950 + 300..500)
ce_s0 = None
for i, p in enumerate(v101s):
    if i >= 145950 and sj.level == 14 and sj.area == 1 and sj.action == 0x1924 and ce_s0 is None:
        ce_s0 = i
        break
    g.step_game(p)
snap_s0 = C.dump_mutable(gen, g)
orig_r = sj.rng
print(f"V101_slow0 L14A1 entry f={ce_s0} (rel={ce_s0-145950}) spd={read_i16(g, C.JP['gTTCSpeedSetting'])} act={read_i16(g, C.JP['gCurrActNum'])} rng=0x{orig_r:04x}")
sl_s0 = v101s[ce_s0:]
s0_passes = []
for r in (orig_r, 0x1111, 0x2222, 0x3333, 0x4444, 0x5555, 0x6666, 0x7777):
    C.restore_mutable(gen, g, snap_s0)
    write_rng(g, r)
    for p in sl_s0: g.step_game(p)
    ttc = read_stars_bytes(g)[13]
    ok = (sj.level == 6 and sj.area == 2 and (ttc & 0x60) == 0x60)
    dt = rdist(r, sj.rng)
    print(f"  V101_slow0 r=0x{r:04x}: ok={str(ok):5s} st={sj.stars} ttc=0x{ttc:02x} dt={dt:5d}t (mod4={dt%4}) end=L{sj.level}A{sj.area}")
    if ok: s0_passes.append(dt)
print(f"V101_slow0 pass rate: {len(s0_passes)}/8, deltas={s0_passes}")

# Also check V101_fast1 from its L14A1 entry (146283)!
g2 = gen.create_game(); s2 = C.FastState(g2, C.JP)
_, v101f = C.load_m64(f'{ROOT}/runs/old_star_opt/tas120-explorer/ttc_rocket/v101_100c_s6_fast1_rocket_opt.m64')
for i in range(146283): g2.step_game(v101f[i])
snap_f1 = C.dump_mutable(gen, g2)
orig_rf = s2.rng
sl_f1 = v101f[146283:]
f1_passes = []
for r in (orig_rf, 0x1111, 0x2222, 0x3333, 0x4444, 0x5555, 0x6666, 0x7777):
    C.restore_mutable(gen, g2, snap_f1)
    write_rng(g2, r)
    for p in sl_f1: g2.step_game(p)
    ttc = read_stars_bytes(g2)[13]
    ok = (s2.level == 6 and s2.area == 2 and (ttc & 0x60) == 0x60)
    dt = rdist(r, s2.rng)
    print(f"  V101_fast1 r=0x{r:04x}: ok={str(ok):5s} st={s2.stars} ttc=0x{ttc:02x} dt={dt:5d}t (mod4={dt%4}) end=L{s2.level}A{s2.area}")
    if ok: f1_passes.append(dt)
print(f"V101_fast1 pass rate: {len(f1_passes)}/8, deltas={f1_passes}")
