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

# Inject rel=285 just to inspect objects near Mario at rel=633..640 and rel=1085..1105 on BOTH JP and US!
for rel in range(286):
    g.step_game(pus[US_L22A1 + rel]); gu.step_game(pus[US_L22A1 + rel])
m = sj.base + jp_core.JP["gMarioStates"]
for idx, off in enumerate((0x3c, 0x40, 0x44)): ctypes.c_float.from_address(m + off).value = su.pos[idx]
for idx, off in enumerate((0x48, 0x4c, 0x50)): ctypes.c_float.from_address(m + off).value = su.vel[idx]
ctypes.c_float.from_address(m + 0x54).value = su.fvel
ctypes.c_int16.from_address(m + 0x2e).value = su.yaw
ctypes.c_uint32.from_address(m + 0x0c).value = su.action

def dump_near_objs(base, pool_off, mp, tag, r=500):
    pool = base + pool_off
    out = []
    for i in range(240):
        o = pool + i * 0x260
        if not ctypes.c_uint16.from_address(o + 0x74).value: continue
        ox = ctypes.c_float.from_address(o + 0xa0).value
        oy = ctypes.c_float.from_address(o + 0xa4).value
        oz = ctypes.c_float.from_address(o + 0xa8).value
        d = math.sqrt((ox-mp[0])**2 + (oy-mp[1])**2 + (oz-mp[2])**2)
        if d < r:
            bhv = ctypes.c_uint32.from_address(o + 0x20c).value
            act = ctypes.c_int32.from_address(o + 0x14c).value
            dmg = ctypes.c_int32.from_address(o + 0x134).value
            out.append((round(d,1), i, f"{bhv:#x}", act, (round(ox),round(oy),round(oz))))
    out.sort()
    print(f"  [{tag}] pos={tuple(round(v,1) for v in mp)} near({len(out)}):", out[:6])

for rel in range(286, 1120):
    pad = pus[US_L22A1 + rel]
    g.step_game(pad); gu.step_game(pad)
    if rel in (632, 636, 638, 1088, 1091, 1092, 1095, 1100):
        print(f"=== rel={rel} JP_c={sj.coins} US_c={su.coins} ===")
        dump_near_objs(sj.base, jp_core.JP["gObjectPool"], sj.pos, "JP", 450)
        dump_near_objs(su.base, jp_core.US["gObjectPool"], su.pos, "US", 450)
