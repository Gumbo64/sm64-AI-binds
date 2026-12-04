import os, sys, math, ctypes
sys.path.insert(0, "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port")
import jp_core
from sm64_binds import SM64GameGenerator, GamePad

ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
V053_BASE = f"{ROOT}/runs/old_star_opt/scout-1/v053_opt.m64"
_, p53 = jp_core.load_m64(V053_BASE)
_, pus = jp_core.load_m64(jp_core.US_M64)

JP_L22A1 = 94659; US_L22A1 = 66235

jp_gen = SM64GameGenerator.from_file(jp_core.JP_ROM)
g = jp_gen.create_game(); sj = jp_core.FastState(g, jp_core.JP)
for i in range(JP_L22A1): g.step_game(p53[i])
st_entry = jp_gen.copy(g)

# 1. Check how scout-1's v053_opt.m64 handles RNG (10 seeds at f=94371!)
g_s1 = jp_gen.create_game(); sj_s1 = jp_core.FastState(g_s1, jp_core.JP)
for i in range(94371): g_s1.step_game(p53[i])
st_s1 = jp_gen.copy(g_s1)
s1_pass = 0
for s in [0x0000, 0x1234, 0x5678, 0x9abc, 0xdef0, 0x4242, 0xdead, 0xbeef, 0x7fff, 0xffff]:
    jp_gen.copy_to(st_s1, g_s1); sj_s1.refresh_base()
    ctypes.c_uint16.from_address(sj_s1.base + jp_core.JP["gRandomSeed16"]).value = s
    for p in p53[94371:]: g_s1.step_game(p)
    if sj_s1.level == 6 and sj_s1.area == 3 and sj_s1.stars == 58: s1_pass += 1
print(f"scout-1 v053_opt.m64 RNG invariance: {s1_pass}/10")

# 2. Check ALL coins in L22A2 (Volcano) at Volcano entry!
g_v = jp_gen.create_game(); sj_v = jp_core.FastState(g_v, jp_core.JP)
for i in range(96392): g_v.step_game(p53[i])
pool = sj_v.base + jp_core.JP["gObjectPool"]
vcoins = []
for i in range(240):
    o = pool + i * 0x260
    if not ctypes.c_uint16.from_address(o + 0x74).value: continue
    itype = ctypes.c_uint32.from_address(o + 0x130).value
    if itype & 0x10:
        ox = ctypes.c_float.from_address(o + 0xa0).value
        oy = ctypes.c_float.from_address(o + 0xa4).value
        oz = ctypes.c_float.from_address(o + 0xa8).value
        vcoins.append((i, (round(ox), round(oy), round(oz))))
print(f"\nL22A2 Volcano active coins at entry: {len(vcoins)}")
for c in vcoins[:25]: print(" ", c)

# 3. Check ALL coins in L22A1 at entry + check where US collects all 92 coins in L22A1!
us_gen = SM64GameGenerator.from_file(jp_core.US_ROM)
gu = us_gen.create_game(); su = jp_core.FastState(gu, jp_core.US)
for i in range(US_L22A1): gu.step_game(pus[i])
print("\n=== US L22A1 coin timeline ===")
pc = 0
for rel in range(1360):
    gu.step_game(pus[US_L22A1 + rel])
    if su.coins != pc:
        print(f"  rel={rel:4d}: {pc:2d}->{su.coins:2d} (+{su.coins-pc}) pos=({su.pos[0]:6.0f},{su.pos[1]:4.0f},{su.pos[2]:6.0f})")
        pc = su.coins
