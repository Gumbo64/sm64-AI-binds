import os, sys, math, ctypes, json
sys.path.insert(0, "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port")
import jp_core
from sm64_binds import SM64GameGenerator, GamePad

ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
_, p53 = jp_core.load_m64(f"{ROOT}/runs/old_star_opt/scout-1/v053_opt.m64")
_, pus = jp_core.load_m64(jp_core.US_M64)
lk = json.load(open(f"{ROOT}/tools/old_star_opt/scout-4/v053_lock_r382_e0.json"))
JP_L22A1 = 94659; US_L22A1 = 66235

jp_l22 = []
for r in range(1360):
    if 264 <= r <= 382:
        b, sx, sy = lk["pads"][r - 264]
        jp_l22.append(GamePad(b, sx, sy))
    elif r == 731:
        o = pus[US_L22A1 + r]
        jp_l22.append(GamePad(o.button, o.stick_x + 1, o.stick_y))
    else:
        jp_l22.append(pus[US_L22A1 + r])

jp_gen = SM64GameGenerator.from_file(jp_core.JP_ROM)
g = jp_gen.create_game(); sj = jp_core.FastState(g, jp_core.JP)
for i in range(JP_L22A1): g.step_game(p53[i])
st_a1 = jp_gen.copy(g)

# 1. Trace full path and also check US vs JP at r=638, 695, 880, 916..980, 1085..1095!
us_gen = SM64GameGenerator.from_file(jp_core.US_ROM)
gu = us_gen.create_game(); su = jp_core.FastState(gu, jp_core.US)
for i in range(US_L22A1): gu.step_game(pus[i])

path = []
for r in range(1360):
    g.step_game(jp_l22[r]); gu.step_game(pus[US_L22A1 + r])
    path.append((r, sj.pos, sj.coins))
    if r in (635, 638, 642, 690, 694, 696, 876, 880, 884, 916, 932, 950, 973, 1088, 1092):
        d = math.sqrt(sum((a-b)**2 for a,b in zip(sj.pos, su.pos)))
        print(f"r={r:4d}: JP c={sj.coins:2d} pos=({sj.pos[0]:7.1f},{sj.pos[1]:5.1f},{sj.pos[2]:7.1f}) | US c={su.coins:2d} pos=({su.pos[0]:7.1f},{su.pos[1]:5.1f},{su.pos[2]:7.1f}) | d={d:5.2f}")

# 2. Check ALL objects in gObjectPool at r=1358 to see which bhvCoinFormation / spawners still have uncollected coins (oCoinUnkF4 bitmask != 0x1f / etc.)
print("\n=== CHECK ALL OBJECTS AT r=1358 WITH COIN-FORMATION OR RED-COIN OR BULLY OR BOX OR MR-I BEHAVIORS ===")
# First find which objects existed at r=1 and their state at r=1358!
jp_gen.copy_to(st_a1, g); sj.refresh_base()
g.step_game(jp_l22[0])
pool = sj.base + jp_core.JP["gObjectPool"]
r1_objs = {}
for i in range(240):
    o = pool + i * 0x260
    if not ctypes.c_uint16.from_address(o + 0x74).value: continue
    bhv = ctypes.c_uint32.from_address(o + 0x20c).value
    ox = ctypes.c_float.from_address(o + 0xa0).value
    oy = ctypes.c_float.from_address(o + 0xa4).value
    oz = ctypes.c_float.from_address(o + 0xa8).value
    bp = ctypes.c_uint32.from_address(o + 0x144).value
    it = ctypes.c_uint32.from_address(o + 0x130).value
    f4 = ctypes.c_uint32.from_address(o + 0xf4).value
    r1_objs[i] = (bhv, (round(ox), round(oy), round(oz)), bp, it, f4)

for r in range(1, 1359): g.step_game(jp_l22[r])
pool = sj.base + jp_core.JP["gObjectPool"]
print(f"Total active objects at r=1: {len(r1_objs)}")
# Group by bhv at r=1 and show those with uncollected coins / spawners / bullies
from collections import Counter
bhv_counts = Counter(v[0] for v in r1_objs.values())
print("Top behaviors at r=1:", [(f"{k:#010x}", c) for k, c in bhv_counts.most_common(15)])

# Print all objects that are coin formations (f4 bitmask tracks collected coins), yellow coins, red coins, exclamation boxes, bullies, Mr. I!
print("\n=== SPAWNERS / COINS / BULLIES / MR.I AT r=1 -> r=1358 ===")
cand = []
for i, (bhv, pos1, bp, it, f4_1) in r1_objs.items():
    o = pool + i * 0x260
    act_now = ctypes.c_uint16.from_address(o + 0x74).value
    f4_now = ctypes.c_uint32.from_address(o + 0xf4).value if act_now else 0
    action_now = ctypes.c_int32.from_address(o + 0x14c).value if act_now else -1
    # Distance to Mario's path
    d_all, r_all = min((math.hypot(pos1[0]-p[0], pos1[2]-p[2]), r) for r, p, _ in path)
    d_late, r_late = min((math.hypot(pos1[0]-p[0], pos1[2]-p[2]), r) for r, p, _ in path[1260:])
    # Filter interesting: coin formations (f4 changed or small count?), coins, bullies, MrI, boxes (bp or it)
    if (it & 0x10) or (it & 0x2000) or bhv in (0x007f5380, 0x007f8a90, 0x007f5180, 0x007f51b0) or f4_now != f4_1 or (act_now and d_all < 700 and pos1 != (0,0,0)):
        cand.append((d_all, r_all, d_late, i, bhv, bp, it, act_now, f4_now, action_now, pos1))
cand.sort()
for da, ra, dl, i, bhv, bp, it, an, f4n, actn, pos1 in cand:
    if da < 1500 or (it & 0x10) or f4n:
        print(f"  d={da:5.0f}@r={ra:4d} dl={dl:5.0f} obj[{i:3d}] bhv={bhv:#010x} bp={bp:#010x} it={it:#x} alive={an} f4={f4n:#x} act={actn} pos={pos1}")
