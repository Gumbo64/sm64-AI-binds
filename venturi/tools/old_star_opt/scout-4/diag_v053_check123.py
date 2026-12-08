import os, sys, math, ctypes, json, time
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

# === CHECK 1: Why does shifting gAreaUpdateCounter by +10f at r=1160 break r=1161..1359?! ===
# Advance cleanly to r=1160, then check what moving platforms exist at r=1161..1359 by comparing +0f vs +10f gAreaUpdateCounter!
for i in range(JP_L22A1 + 1161):
    g.step_game(p53[i] if i < JP_L22A1 else base_l22[i - JP_L22A1])
st1161 = jp_gen.copy(g)
print("=== CHECK 1: TEST PHASE SHIFT AT r=1161 (does gGlobalTimer/gAreaUpdateCounter break r=1161..1359?) ===")
# Test advancing gGlobalTimer & gAreaUpdateCounter? Actually let's check which objects move in r=1161..1359!
# On base_l22 (0f), record Mario pos & floor every 10 frames from r=1161..1359
p0 = []
for r in range(1161, 1360):
    g.step_game(base_l22[r])
    p0.append((r, sj.pos, sj.coins, sj.level, sj.area))
print(f"  +0f end: L{p0[-1][3]}A{p0[-1][4]} c={p0[-1][2]} pos={tuple(round(v,1) for v in p0[-1][1])}")

# Check ALL objects near Mario in r=1161..1359 whose position changes over time!
jp_gen.copy_to(st1161, g); sj.refresh_base()
pool_off = jp_core.JP["gObjectPool"]
pos_1161 = {}
pool = sj.base + pool_off
for i in range(240):
    o = pool + i * 0x260
    if ctypes.c_uint16.from_address(o + 0x74).value:
        pos_1161[i] = (ctypes.c_float.from_address(o+0xa0).value, ctypes.c_float.from_address(o+0xa4).value, ctypes.c_float.from_address(o+0xa8).value, ctypes.c_uint32.from_address(o+0x20c).value)
for r in range(1161, 1265): g.step_game(base_l22[r])
pool = sj.base + pool_off
print("  Objects that moved between r=1161 and r=1265 and came near Mario:")
for i, (x0,y0,z0,bhv) in pos_1161.items():
    o = pool + i * 0x260
    if not ctypes.c_uint16.from_address(o + 0x74).value: continue
    x1 = ctypes.c_float.from_address(o+0xa0).value; y1 = ctypes.c_float.from_address(o+0xa4).value; z1 = ctypes.c_float.from_address(o+0xa8).value
    if math.hypot(x1-x0, z1-z0) + abs(y1-y0) > 5.0:
        dmin = min(math.hypot(x1-p[0], z1-p[2]) for _, p, _, _, _ in p0)
        if dmin < 800:
            print(f"    obj[{i:3d}] bhv={bhv:#010x} dmin={dmin:5.0f} ({x0:.0f},{y0:.0f},{z0:.0f})->({x1:.0f},{y1:.0f},{z1:.0f})")

# === CHECK 2: Check ALL 65,536? No, check how fast we can generate 300+ unique rng@382 via r=264..382! ===
# Wait: earlier we saw r=495..578 had 71 unique rngs, r=980..1086 had 82 unique rngs.
# What about L22A1 r=39..85 (ON FOOT before Koopa Shell!)? Let's print r=50..105!
print("\n=== CHECK 2: L22A1 r=50..105 (ON FOOT -> ! BOX -> KOOPA SHELL) ===")
g2 = jp_gen.create_game(); sj2 = jp_core.FastState(g2, jp_core.JP)
for i in range(JP_L22A1 + 106):
    g2.step_game(p53[i] if i < JP_L22A1 else base_l22[i - JP_L22A1])
    r = i - JP_L22A1
    if 50 <= r <= 105 and (r % 5 == 0 or (sj2.action & 0xfff) == 0x446 and r < 95):
        print(f"  r={r:3d}: act={sj2.action:#10x} pos=({sj2.pos[0]:6.1f},{sj2.pos[1]:5.1f},{sj2.pos[2]:6.1f}) fv={sj2.fvel:4.1f} c={sj2.coins}")
