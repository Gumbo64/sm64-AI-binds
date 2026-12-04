import os, sys, math, ctypes, json
sys.path.insert(0, "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port")
import jp_core
from sm64_binds import SM64GameGenerator, GamePad

ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
_, p53 = jp_core.load_m64(f"{ROOT}/runs/old_star_opt/scout-1/v053_opt.m64")
_, pus = jp_core.load_m64(jp_core.US_M64)
lk = json.load(open(f"{ROOT}/tools/old_star_opt/scout-4/v053_lock_r382_mri1_red2.json"))
pab = json.load(open(f"{ROOT}/tools/old_star_opt/scout-4/v053_patch_a2b.json"))
JP_L22A1 = 94659; US_L22A1 = 66235

base_l22 = []
for r in range(1360):
    if 264 <= r <= 382: base_l22.append(GamePad(*lk["pads"][r - 264]))
    elif 685 <= r <= 708: base_l22.append(GamePad(*pab["pads_b"][r - 685]))
    else: base_l22.append(pus[US_L22A1 + r])

jp_gen = SM64GameGenerator.from_file(jp_core.JP_ROM)
g = jp_gen.create_game(); sj = jp_core.FastState(g, jp_core.JP)

for i in range(JP_L22A1): g.step_game(p53[i])
for r in range(1096): g.step_game(base_l22[r])

# Track EVERY INTERACT_COIN object in L22A1 during r=1096..1350 and see which remain ACTIVE (uncollected!) at r=1340!
min_d = {}
for r in range(1096, 1345):
    g.step_game(base_l22[r])
    mp = sj.pos
    pool = sj.base + jp_core.JP["gObjectPool"]
    for slot in range(240):
        ob = pool + slot * 0x260
        active = ctypes.c_int16.from_address(ob + 0x74).value
        if not (active & 1): continue
        itype = ctypes.c_uint32.from_address(ob + 0x130).value
        if itype == 0x10:
            ox = ctypes.c_float.from_address(ob + 0xa0).value
            oy = ctypes.c_float.from_address(ob + 0xa4).value
            oz = ctypes.c_float.from_address(ob + 0xa8).value
            d = math.dist(mp, (ox, oy, oz))
            if slot not in min_d or d < min_d[slot][0]:
                min_d[slot] = (d, r, (ox, oy, oz))

# Filter to slots STILL active at r=1344 (genuinely UNCOLLECTED!)
still_active = set()
pool = sj.base + jp_core.JP["gObjectPool"]
for slot in range(240):
    ob = pool + slot * 0x260
    if (ctypes.c_int16.from_address(ob + 0x74).value & 1) and ctypes.c_uint32.from_address(ob + 0x130).value == 0x10:
        still_active.add(slot)

print("Closest UNCOLLECTED INTERACT_COIN objects in L22A1 during r=1096..1344:")
for slot, (d, r, pos) in sorted([(s, min_d[s]) for s in still_active if s in min_d], key=lambda kv: kv[1][0])[:15]:
    print(f"  slot={slot:3d} min_d={d:6.1f} at r={r:4d} coin_pos=({pos[0]:.1f},{pos[1]:.1f},{pos[2]:.1f})")
