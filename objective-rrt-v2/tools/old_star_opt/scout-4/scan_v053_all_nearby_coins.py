import os, sys, math, ctypes, json
sys.path.insert(0, "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port")
import jp_core
from sm64_binds import SM64GameGenerator, GamePad

ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
_, p53 = jp_core.load_m64(f"{ROOT}/runs/old_star_opt/scout-1/v053_opt.m64")
_, pus = jp_core.load_m64(jp_core.US_M64)
lk = json.load(open(f"{ROOT}/tools/old_star_opt/scout-4/v053_lock_r382_e0.json"))
JP_L22A1 = 94659; US_L22A1 = 66235

jp_l22 = [GamePad(*lk["pads"][r-264]) if 264<=r<=382 else (GamePad(pus[US_L22A1+r].button, pus[US_L22A1+r].stick_x+1, pus[US_L22A1+r].stick_y) if r==731 else pus[US_L22A1+r]) for r in range(1360)]

jp_gen = SM64GameGenerator.from_file(jp_core.JP_ROM)
g = jp_gen.create_game(); sj = jp_core.FastState(g, jp_core.JP)
for i in range(JP_L22A1): g.step_game(p53[i])

# Track EVERY coin object that ever becomes active during r=0..1355 and is NOT collected before despawning!
pool_off = jp_core.JP["gObjectPool"]
seen_coins = {} # (round(ox/10), round(oz/10)) -> (min_d, best_r, (ox,oy,oz), bhv, still_uncollected)
mpos = []
for r in range(1355):
    g.step_game(jp_l22[r])
    mp = sj.pos; mpos.append(mp)
    if r % 4 != 0: continue
    pool = sj.base + pool_off
    for i in range(240):
        o = pool + i * 0x260
        if not ctypes.c_uint16.from_address(o + 0x74).value: continue
        if (ctypes.c_uint32.from_address(o + 0x130).value & 0x10) == 0: continue
        ox = ctypes.c_float.from_address(o + 0xa0).value
        oy = ctypes.c_float.from_address(o + 0xa4).value
        oz = ctypes.c_float.from_address(o + 0xa8).value
        d = math.sqrt((ox-mp[0])**2 + (oy-mp[1])**2 + (oz-mp[2])**2)
        if d < 1200:
            key = (i, round(ox/50), round(oz/50))
            if key not in seen_coins or d < seen_coins[key][0]:
                seen_coins[key] = (d, r, (round(ox), round(oy), round(oz)), hex(ctypes.c_uint32.from_address(o+0x20c).value), r)
            else:
                # update last seen frame
                prev = seen_coins[key]
                seen_coins[key] = (prev[0], prev[1], prev[2], prev[3], r)

# Filter to coins whose min_d > 70 (i.e. NOT collected!) and sort by (min_d)
missed = [v for v in seen_coins.values() if v[0] > 85]
missed.sort(key=lambda x: (x[1] // 40, x[0]))
# Group into spatial clusters!
print(f"=== UNCOLLECTED COINS WITHIN 1200u OF OUR +0f L22A1 SHELL PATH ({len(missed)} coins) ===")
for d, r, pos, bhv, last_r in sorted(missed, key=lambda x: x[0])[:45]:
    print(f"  min_d={d:6.1f} at r={r:4d} (last={last_r:4d}) pos={pos} bhv={bhv}")
