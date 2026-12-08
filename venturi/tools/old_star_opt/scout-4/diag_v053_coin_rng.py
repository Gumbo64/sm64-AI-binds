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
us_gen = SM64GameGenerator.from_file(jp_core.US_ROM)
gu = us_gen.create_game(); su = jp_core.FastState(gu, jp_core.US)
for i in range(US_L22A1): gu.step_game(pus[i])

# Step to rel=285, inject ONLY for diagnostic coin-object inspection!
for rel in range(286):
    g.step_game(pus[US_L22A1 + rel]); gu.step_game(pus[US_L22A1 + rel])
m = sj.base + jp_core.JP["gMarioStates"]
for idx, off in enumerate((0x3c, 0x40, 0x44)): ctypes.c_float.from_address(m + off).value = su.pos[idx]
for idx, off in enumerate((0x48, 0x4c, 0x50)): ctypes.c_float.from_address(m + off).value = su.vel[idx]
ctypes.c_float.from_address(m + 0x54).value = su.fvel
ctypes.c_int16.from_address(m + 0x2e).value = su.yaw
ctypes.c_uint32.from_address(m + 0x0c).value = su.action

def dump_coins(base, pool_off, mp, tag, r=700):
    pool = base + pool_off
    out = []
    for i in range(240):
        o = pool + i * 0x260
        if not ctypes.c_uint16.from_address(o + 0x74).value: continue
        itype = ctypes.c_uint32.from_address(o + 0x130).value
        if (itype & 0x00000010) == 0: continue # INTERACT_COIN = 0x10!
        ox = ctypes.c_float.from_address(o + 0xa0).value
        oy = ctypes.c_float.from_address(o + 0xa4).value
        oz = ctypes.c_float.from_address(o + 0xa8).value
        d = math.sqrt((ox-mp[0])**2 + (oy-mp[1])**2 + (oz-mp[2])**2)
        if d < r:
            val = ctypes.c_int32.from_address(o + 0x134).value # oDamageOrCoinValue
            bhv = ctypes.c_uint32.from_address(o + 0x20c).value
            out.append((round(d,1), i, f"val={val}", f"{bhv:#x}", (round(ox),round(oy),round(oz))))
    out.sort()
    print(f"  [{tag} COINS] pos={tuple(round(v,1) for v in mp)} count={len(out)}:", out[:6])

st_jp286 = jp_gen.copy(g)
for rel in range(286, 1360):
    pad = pus[US_L22A1 + rel]
    g.step_game(pad); gu.step_game(pad)
    if rel in (632, 637, 1085, 1090, 1091, 1092, 1095):
        print(f"=== rel={rel} JP_c={sj.coins} US_c={su.coins} ===")
        dump_coins(sj.base, jp_core.JP["gObjectPool"], sj.pos, "JP", 900)
        dump_coins(su.base, jp_core.US["gObjectPool"], su.pos, "US", 900)

# Test 10 random RNG seeds on JP rel=286..1360 to see coin distribution!
print("\n=== Coin count across 10 RNG seeds on JP (verbatim US rel=286..1360) ===")
for s in [0x0000, 0x1234, 0x5678, 0x9abc, 0xdef0, 0x4242, 0xdead, 0xbeef, 0x7fff, 0xffff]:
    jp_gen.copy_to(st_jp286, g); sj.refresh_base()
    ctypes.c_uint16.from_address(sj.base + jp_core.JP["gRandomSeed16"]).value = s
    for rel in range(286, 1360):
        g.step_game(pus[US_L22A1 + rel])
    print(f"  seed={s:#06x}: L{sj.level}A{sj.area} coins={sj.coins}")
