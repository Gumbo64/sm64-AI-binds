#!/usr/bin/env python3
"""Check exact V094 exit RNG & V101_fast1 RNG delta, then rank ALL 2^8 subsets of
{V095..V099, V100, V106, V101_fast1} by proximity to:
  Target 1: V102 (0x953f) -> unlocks V102->V103->V104->V105 (+0f, -1,362f!)
  Target 2: V101 (0x7316) -> unlocks V101->V102->V103->V104->V105 (~+12f!)
"""
import sys, os, struct
sys.path.insert(0, '/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port')
import jp_core as C
from sm64_binds import SM64GameGenerator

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
def write_rng(g, val): g.memory.write(g.store, struct.pack('<H', val & 0xFFFF), C.JP['gRandomSeed16'])

gen = SM64GameGenerator.from_file(C.JP_ROM)

# 1. Exact V094 exit state (same cut as compile_3f_bits.py:423..436!)
_, v094_pads = C.load_m64(f'{ROOT}/runs/old_star_opt/coin100-runner/v094_0x88bd_polished.m64')
g = gen.create_game(); s = C.FastState(g, C.JP)
cut_v094 = len(v094_pads)
for i, p in enumerate(v094_pads):
    g.step_game(p)
    if i > 143500 and s.level == 6 and s.area == 2 and s.stars >= 92 and s.action == 0x192b and s.action_timer >= 2:
        cut_v094 = i + 1
        break
r94 = s.rng
print(f"V094 cut={cut_v094}f: L{s.level}A{s.area} st={s.stars} act=0x{s.action:x} at={s.action_timer} rng=0x{r94:04x}")
print(f"  rdist(V094, V101 0x7316) = {rdist(r94, 0x7316):5d}t")
print(f"  rdist(V094, V102 0x953f) = {rdist(r94, 0x953f):5d}t")

# 2. Measure V101_fast1 (v101_100c_s6_fast1_rocket_opt.m64) RNG delta across 3 entry RNGs!
_, v101f = C.load_m64(f'{ROOT}/runs/old_star_opt/tas120-explorer/ttc_rocket/v101_100c_s6_fast1_rocket_opt.m64')
_, c100  = C.load_m64(f'{ROOT}/tools/jp_port/chain/v100.m64')
g2 = gen.create_game(); s2 = C.FastState(g2, C.JP)
for p in c100: g2.step_game(p)
snap100 = C.dump_mutable(gen, g2)
sl101 = v101f[len(c100):]
d101 = []
for r in (0x1111, 0x2222, 0x3333):
    C.restore_mutable(gen, g2, snap100)
    write_rng(g2, r)
    for p in sl101: g2.step_game(p)
    dt = rdist(r, s2.rng)
    d101.append((dt, dt % 4, f"L{s2.level}A{s2.area}", s2.stars))
print(f"V101_fast1 (len={len(sl101)}f): {d101}")

# Also measure V101_slow0 delta just for reference!
_, v101s = C.load_m64(f'{ROOT}/runs/old_star_opt/tas120-explorer/ttc_exact/v101_100c_s6_slow0_opt.m64')
sl101s = v101s[len(c100):]
C.restore_mutable(gen, g2, snap100)
write_rng(g2, 0x1111)
for p in sl101s: g2.step_game(p)
dt101s = rdist(0x1111, s2.rng)
print(f"V101_slow0 (len={len(sl101s)}f): dt={dt101s} (mod4={dt101s%4}) end=L{s2.level}A{s2.area} st={s2.stars}")

# 3. Subset-sum ranking!
# Include V095..V099, V100, V106, V101_fast1
items = [
    ("V095_RR_S1",  2515),
    ("V096_RR_S2",  3100),
    ("V097_RR_S3", 11070),
    ("V098_RR_S4",  3480),
    ("V099_RR_S5",  1430),
    ("V100_TTC_S3",  615),
    ("V106_WMotR",  3125),
    ("V101_fast1", d101[0][0]),
]

for tname, trng, allow_v101 in [
    ("V102 (0x953f)", 0x953f, True),
    ("V101 (0x7316)", 0x7316, False),
]:
    want = (rdist(r94, trng) - 130) % 65114  # -130t for our 110..154t L6A2 micro-dial!
    print(f"\n=== Top 12 Subsets for {tname} (target sum ≈ {want}t) ===")
    pool = items if allow_v101 else [x for x in items if x[0] != "V101_fast1"]
    cands = []
    for mask in range(1, 1 << len(pool)):
        names = [pool[i][0] for i in range(len(pool)) if (mask >> i) & 1]
        tot = sum(pool[i][1] for i in range(len(pool)) if (mask >> i) & 1) % 65114
        diff = (tot - want + 32557) % 65114 - 32557
        has_v100 = ("V100_TTC_S3" in names) or ("V101_fast1" in names)
        cands.append((abs(diff), diff, has_v100, tot, names))
    cands.sort()
    for ad, df, hv, tot, names in cands[:12]:
        print(f"  err={df:+6d}t | sum={tot:5d}t | ttc_exit={str(hv):5s} | {names}")
