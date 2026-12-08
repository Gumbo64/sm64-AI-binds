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

pool_off = jp_core.JP["gObjectPool"]
# Record Mario's path on r=0..1350
mpos = []
for r in range(1352):
    g.step_game(jp_l22[r])
    mpos.append(sj.pos)

# Now inspect ALL remaining active coin objects (INTERACT_COIN = 0x10) AND Red Coins AND Coin Blocks in L22A1 at r=1351!
pool = sj.base + pool_off
rem = []
for i in range(240):
    o = pool + i * 0x260
    if not ctypes.c_uint16.from_address(o + 0x74).value: continue
    it = ctypes.c_uint32.from_address(o + 0x130).value
    if (it & 0x10) == 0: continue
    ox = ctypes.c_float.from_address(o + 0xa0).value
    oy = ctypes.c_float.from_address(o + 0xa4).value
    oz = ctypes.c_float.from_address(o + 0xa8).value
    bhv = ctypes.c_uint32.from_address(o + 0x20c).value
    # Closest Mario frame along our +0f L22A1 path!
    best_d = 99999.0; best_r = -1
    for r, mp in enumerate(mpos):
        d = math.sqrt((ox-mp[0])**2 + (oy-mp[1])**2 + (oz-mp[2])**2)
        if d < best_d: best_d = d; best_r = r
    rem.append((best_d, best_r, i, (round(ox), round(oy), round(oz)), hex(bhv)))

rem.sort()
print(f"=== UNCOLLECTED COINS IN L22A1 AT r=1351 (total={len(rem)}), sorted by distance to our +0f path ===")
for x in rem[:45]:
    print(f"  min_d={x[0]:6.1f} at r={x[1]:4d} obj[{x[2]:3d}] pos={x[3]} bhv={x[4]}")

# Also check total coins in L22A2 Volcano near US's 579f Volcano climb!
g2 = jp_gen.create_game(); sj2 = jp_core.FastState(g2, jp_core.JP)
for i in range(96391): g2.step_game(p53[i]) # scout-1 enters L22A2 at 96391
vpos = []
for f in range(580):
    if 96391 + f >= len(p53): break
    g2.step_game(p53[96391 + f])
    if sj2.level != 22 or sj2.area != 2: break
    vpos.append(sj2.pos)
# Inspect uncollected coins in L22A2 right before star grab (at f=470 of L22A2!)
g2 = jp_gen.create_game(); sj2 = jp_core.FastState(g2, jp_core.JP)
for i in range(96391 + 470): g2.step_game(p53[i])
pool2 = sj2.base + pool_off
vrem = []
for i in range(240):
    o = pool2 + i * 0x260
    if not ctypes.c_uint16.from_address(o + 0x74).value: continue
    if (ctypes.c_uint32.from_address(o + 0x130).value & 0x10) == 0: continue
    ox = ctypes.c_float.from_address(o + 0xa0).value
    oy = ctypes.c_float.from_address(o + 0xa4).value
    oz = ctypes.c_float.from_address(o + 0xa8).value
    best_d = 99999.0; best_r = -1
    for r, mp in enumerate(vpos):
        d = math.sqrt((ox-mp[0])**2 + (oy-mp[1])**2 + (oz-mp[2])**2)
        if d < best_d: best_d = d; best_r = r
    vrem.append((best_d, best_r, i, (round(ox), round(oy), round(oz))))
vrem.sort()
print(f"\n=== UNCOLLECTED STATIC COINS IN L22A2 VOLCANO (total={len(vrem)}), sorted by distance to US 579f climb ===")
for x in vrem:
    print(f"  min_d={x[0]:6.1f} at vf={x[1]:3d} obj[{x[2]:3d}] pos={x[3]}")
